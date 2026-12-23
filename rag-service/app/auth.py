"""Checks the OAuth 2.0 access token the backend sends with each request.

The backend gets the token from the identity provider (Keycloak) with the client credentials grant.
This service never sees a shared secret: it checks the token's signature against the identity
provider's public keys (JWKS), then its issuer, audience, expiry and scope.
"""

import logging
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientConnectionError, PyJWKClientError

from .config import settings

logger = logging.getLogger(__name__)

REQUIRED_SCOPE = "rag.query"
# Only the algorithm the identity provider signs with. A token whose header asks for "none",
# or for HS256 (which would treat the public key as a shared secret), is rejected.
ALGORITHMS = ["RS256"]
# Allowed clock difference between this service and the identity provider
LEEWAY_SECONDS = 30
JWKS_TIMEOUT_SECONDS = 5

# auto_error=False: a missing header is answered below with 401 and an RFC 6750 challenge
bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache
def get_jwks_client() -> PyJWKClient:
    # Keys are fetched on the first request, not at startup, so a slow identity provider doesn't
    # stop this service from starting. The key set is cached for 5 minutes. A token signed with a
    # key not in the cache (after a key rotation) triggers a fresh fetch, at most once every 30 s.
    return PyJWKClient(settings.oidc_jwks_url, timeout=JWKS_TIMEOUT_SECONDS)


def _unauthorized(error: str | None = None) -> HTTPException:
    # RFC 6750: no error code when no credentials were sent, invalid_token when they were
    challenge = f'Bearer error="{error}"' if error else "Bearer"
    return HTTPException(
        status_code=401, detail="Invalid or missing access token", headers={"WWW-Authenticate": challenge}
    )


def verify_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    jwks_client: Annotated[PyJWKClient, Depends(get_jwks_client)],
) -> dict:
    """Returns the token's claims, or rejects the request.

    A plain def, so FastAPI runs it in a worker thread: fetching the keys is a blocking HTTP call.
    """
    if credentials is None:
        raise _unauthorized()
    token = credentials.credentials

    try:
        signing_key = jwks_client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=ALGORITHMS,
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iss", "aud"]},
        )
    except PyJWKClientConnectionError:
        # The token may be fine: this service just can't check it right now. Not a 401, which
        # would tell the client its token is bad.
        logger.exception("Could not fetch the identity provider's signing keys")
        raise HTTPException(status_code=503, detail="Cannot verify the access token right now")
    except (PyJWKClientError, InvalidTokenError) as e:
        # The reason goes to the log for debugging, not to the client. The token itself is never logged.
        logger.warning("Rejected access token: %s", e)
        raise _unauthorized("invalid_token")

    scope = claims.get("scope")
    if not isinstance(scope, str) or REQUIRED_SCOPE not in scope.split():
        logger.warning("Rejected access token for client %s: missing scope %s", claims.get("azp"), REQUIRED_SCOPE)
        raise HTTPException(
            status_code=403,
            detail="Access token lacks the required scope",
            headers={"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{REQUIRED_SCOPE}"'},
        )
    return claims
