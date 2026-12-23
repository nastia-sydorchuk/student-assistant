import base64
import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.auth import get_jwks_client

from .conftest import JWKS_URL, KID

# The client fixture (conftest.py) sends a valid token; these tests replace or drop it.


def _post(client, token=None, headers=None):
    if headers is None:
        headers = {"Authorization": f"Bearer {token}"}
    client.headers.pop("Authorization", None)
    return client.post("/rag-query", json={"query": "Hi", "session_id": str(uuid4())}, headers=headers)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _with_header(token, header, sign=lambda signing_input: b""):
    """Swaps a valid token's header and re-signs it: how an attacker would forge one."""
    payload = token.split(".")[1]
    signing_input = f"{_b64(json.dumps(header).encode())}.{payload}"
    return f"{signing_input}.{_b64(sign(signing_input.encode()))}"


def _change_signature_character(token):
    # Middle of the signature: the last base64 character partly encodes padding, so changing it may not
    # change the signature bytes
    header, payload, signature = token.split(".")
    middle = len(signature) // 2
    replacement = "A" if signature[middle] != "A" else "B"
    return f"{header}.{payload}.{signature[:middle]}{replacement}{signature[middle + 1:]}"


@pytest.fixture(scope="module")
def other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


# --- accepted ----------------------------------------------------------------


def test_accepts_a_valid_token(client, fake_chain, make_token):
    response = _post(client, make_token())

    assert response.status_code == 200
    assert len(fake_chain.calls) == 1


def test_accepts_a_token_just_expired_within_the_clock_leeway(client, make_token):
    assert _post(client, make_token(exp=int(time.time()) - 10)).status_code == 200


def test_accepts_an_audience_list_that_includes_this_service(client, make_token):
    assert _post(client, make_token(aud=["account", "rag-service"])).status_code == 200


def test_accepts_the_scope_among_others(client, make_token):
    assert _post(client, make_token(scope="openid rag.query profile")).status_code == 200


# --- no credentials: 401 with a bare challenge -------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic cG9ydGFsLWJhY2tlbmQ6c2VjcmV0"},
        # The old static key is no longer accepted
        {"X-API-Key": "e2e-test-key"},
    ],
    ids=["no header", "empty bearer", "basic auth", "old api key"],
)
def test_rejects_requests_without_a_bearer_token(client, fake_chain, headers):
    response = _post(client, headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert fake_chain.calls == []


# --- bad tokens: 401 invalid_token -------------------------------------------

BAD_TOKENS = {
    "expired": lambda make, key, other: make(exp=int(time.time()) - 60),
    "not yet valid": lambda make, key, other: make(nbf=int(time.time()) + 60),
    "wrong audience": lambda make, key, other: make(aud="other-service"),
    "wrong issuer": lambda make, key, other: make(iss="http://evil.test/realms/student-portal"),
    "no expiry": lambda make, key, other: make(remove=["exp"]),
    "no issuer": lambda make, key, other: make(remove=["iss"]),
    "no audience": lambda make, key, other: make(remove=["aud"]),
    # Signed by someone else's private key, claiming the identity provider's key id
    "forged signature": lambda make, key, other: make(key=other),
    "unknown key id": lambda make, key, other: make(kid="rotated-away"),
    # Asks for no signature check at all
    "alg none": lambda make, key, other: _with_header(make(), {"alg": "none", "typ": "JWT", "kid": KID}),
    # HS256 with the public key as the HMAC secret: anyone can compute it, since the key is public
    "alg confusion": lambda make, key, other: _with_header(
        make(),
        {"alg": "HS256", "typ": "JWT", "kid": KID},
        sign=lambda signing_input: hmac.new(
            key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo),
            signing_input,
            hashlib.sha256,
        ).digest(),
    ),
    "tampered signature": lambda make, key, other: _change_signature_character(make()),
    "not a jwt": lambda make, key, other: "not-a-jwt",
    "garbage segments": lambda make, key, other: "a.b.c",
}


@pytest.mark.parametrize("build", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_rejects_invalid_tokens(client, fake_chain, make_token, signing_key, other_key, build):
    response = _post(client, build(make_token, signing_key, other_key))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    assert fake_chain.calls == []


def test_tampered_claims_break_the_signature(client, fake_chain, make_token):
    # Take a valid token and change its scope without re-signing
    header, payload, signature = make_token(scope="openid").split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    tampered = _b64(json.dumps({**claims, "scope": "rag.query"}).encode())

    response = _post(client, f"{header}.{tampered}.{signature}")

    assert response.status_code == 401
    assert fake_chain.calls == []


# --- valid token, wrong permission: 403 insufficient_scope -------------------


@pytest.mark.parametrize(
    "scope",
    [None, "", "openid profile", "rag.query.admin", "RAG.QUERY", ["rag.query"]],
    ids=["no scope", "empty", "other scopes", "longer name", "wrong case", "not a string"],
)
def test_rejects_tokens_without_the_rag_query_scope(client, fake_chain, make_token, scope):
    token = make_token(remove=["scope"]) if scope is None else make_token(scope=scope)

    response = _post(client, token)

    assert response.status_code == 403
    assert response.headers["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="rag.query"'
    assert fake_chain.calls == []


# --- identity provider unreachable: 503 --------------------------------------


def test_returns_503_when_the_signing_keys_cannot_be_fetched(client, fake_chain, jwks_client, make_token):
    # The token may be fine, so this must not be a 401 telling the client its token is bad
    jwks_client.unreachable = True

    response = _post(client, make_token())

    assert response.status_code == 503
    assert fake_chain.calls == []


# --- other -------------------------------------------------------------------


def test_logs_why_a_token_was_rejected_but_never_the_token(client, make_token, caplog):
    token = make_token(exp=int(time.time()) - 60)

    _post(client, token)

    assert "Rejected access token: Signature has expired" in caplog.text
    assert token not in caplog.text
    assert token.split(".")[2] not in caplog.text


def test_health_does_not_require_a_token(client):
    client.headers.pop("Authorization")

    assert client.get("/health").status_code == 200


def test_jwks_client_fetches_keys_from_the_configured_url():
    get_jwks_client.cache_clear()
    try:
        assert get_jwks_client().uri == JWKS_URL
    finally:
        get_jwks_client.cache_clear()
