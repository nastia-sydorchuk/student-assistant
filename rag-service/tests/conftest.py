import os
import time

# app.config builds Settings at import time and GOOGLE_API_KEY is required.
# Tests never call Gemini, so any value will do.
os.environ.setdefault("GOOGLE_API_KEY", "test-key")

import jwt  # noqa: E402
import pytest  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from jwt import PyJWKClient  # noqa: E402
from jwt.algorithms import RSAAlgorithm  # noqa: E402
from jwt.exceptions import PyJWKClientConnectionError  # noqa: E402

from app.auth import get_jwks_client  # noqa: E402
from app.chains import RagAnswer  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app, get_chain, get_session_store  # noqa: E402
from app.sessions import TTLSessionStore  # noqa: E402

ISSUER = "http://keycloak.test/realms/student-portal"
JWKS_URL = f"{ISSUER}/protocol/openid-connect/certs"
AUDIENCE = "rag-service"
KID = "test-key-1"


class FakeChain:
    def __init__(self):
        self.calls = []
        self.response = {"result": RagAnswer(outcome="answered", answer="Hello", source_ids=[]), "context": []}
        self.error = None

    async def ainvoke(self, inputs, config):
        self.calls.append((inputs, config))
        if self.error:
            raise self.error
        return self.response


class StubJwksClient(PyJWKClient):
    """The real PyJWT client, with the HTTP fetch replaced by a fixed key set.

    Key matching by kid and filtering to signing keys are PyJWT's own code, as in production.
    """

    def __init__(self, public_keys):
        super().__init__(JWKS_URL)
        self.jwks = {"keys": [_jwk(public_key, kid) for kid, public_key in public_keys.items()]}
        self.unreachable = False

    def fetch_data(self):
        if self.unreachable:
            raise PyJWKClientConnectionError("Fail to fetch data from the url")
        return self.jwks


def _jwk(public_key, kid):
    return {**RSAAlgorithm.to_jwk(public_key, as_dict=True), "kid": kid, "use": "sig", "alg": "RS256"}


@pytest.fixture(scope="session")
def signing_key():
    # The identity provider's private key; tests sign tokens with it
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def make_token(signing_key):
    def make(*, remove=(), key=None, kid=KID, **overrides):
        """A token as Keycloak issues it for the backend. Override or remove claims to break it."""
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "azp": "portal-backend",
            "sub": "service-account-portal-backend",
            "scope": "rag.query",
            "iat": now,
            "exp": now + 300,
            **overrides,
        }
        for name in remove:
            claims.pop(name)
        return jwt.encode(claims, key or signing_key, algorithm="RS256", headers={"kid": kid})

    return make


@pytest.fixture(autouse=True)
def oidc_settings(monkeypatch):
    monkeypatch.setattr(settings, "oidc_issuer", ISSUER)
    monkeypatch.setattr(settings, "oidc_jwks_url", JWKS_URL)
    monkeypatch.setattr(settings, "oidc_audience", AUDIENCE)


@pytest.fixture
def jwks_client(signing_key):
    return StubJwksClient({KID: signing_key.public_key()})


@pytest.fixture
def fake_chain():
    return FakeChain()


@pytest.fixture
def session_store():
    return TTLSessionStore(ttl_seconds=60, max_messages=10)


@pytest.fixture
def client(fake_chain, session_store, jwks_client, make_token):
    # Without "with", TestClient skips the lifespan, so no vector store or LLM is loaded.
    # Sends a valid token by default; the auth tests override or drop it.
    app.dependency_overrides[get_chain] = lambda: fake_chain
    app.dependency_overrides[get_session_store] = lambda: session_store
    app.dependency_overrides[get_jwks_client] = lambda: jwks_client
    yield TestClient(app, headers={"Authorization": f"Bearer {make_token()}"})
    app.dependency_overrides.clear()
