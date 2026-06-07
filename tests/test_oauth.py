from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import Response

from ksef_mcp.auth.oauth import JwksTokenVerifier


def _rsa_key_pair() -> tuple[object, dict[str, object]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(
        jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key())
    )
    public_jwk["kid"] = "test-key"
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_key, public_jwk


@pytest.mark.asyncio
async def test_jwks_token_verifier_accepts_valid_rs256_token() -> None:
    private_key, public_jwk = _rsa_key_pair()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "https://issuer.example.test/",
            "aud": "https://mcp.example.test",
            "sub": "user-1",
            "azp": "client-1",
            "scope": "ksef.read ksef.write",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )

    with respx.mock(assert_all_called=True) as router:
        router.get("https://issuer.example.test/.well-known/jwks.json").mock(
            return_value=Response(200, json={"keys": [public_jwk]})
        )
        verifier = JwksTokenVerifier(
            issuer="https://issuer.example.test/",
            audience="https://mcp.example.test",
            jwks_url="https://issuer.example.test/.well-known/jwks.json",
        )

        access = await verifier.verify_token(token)

    assert access is not None
    assert access.client_id == "client-1"
    assert access.subject == "user-1"
    assert access.scopes == ["ksef.read", "ksef.write"]
    assert access.claims is not None
    assert access.claims["iss"] == "https://issuer.example.test/"


@pytest.mark.asyncio
async def test_jwks_token_verifier_rejects_wrong_audience() -> None:
    private_key, public_jwk = _rsa_key_pair()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "https://issuer.example.test/",
            "aud": "https://other.example.test",
            "sub": "user-1",
            "azp": "client-1",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )

    with respx.mock(assert_all_called=True) as router:
        router.get("https://issuer.example.test/.well-known/jwks.json").mock(
            return_value=Response(200, json={"keys": [public_jwk]})
        )
        verifier = JwksTokenVerifier(
            issuer="https://issuer.example.test/",
            audience="https://mcp.example.test",
            jwks_url="https://issuer.example.test/.well-known/jwks.json",
        )

        access = await verifier.verify_token(token)

    assert access is None


@pytest.mark.asyncio
async def test_jwks_token_verifier_rejects_wrong_issuer() -> None:
    private_key, public_jwk = _rsa_key_pair()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "https://wrong-issuer.example.test/",
            "aud": "https://mcp.example.test",
            "sub": "user-1",
            "azp": "client-1",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )

    with respx.mock(assert_all_called=True) as router:
        router.get("https://issuer.example.test/.well-known/jwks.json").mock(
            return_value=Response(200, json={"keys": [public_jwk]})
        )
        verifier = JwksTokenVerifier(
            issuer="https://issuer.example.test/",
            audience="https://mcp.example.test",
            jwks_url="https://issuer.example.test/.well-known/jwks.json",
        )

        access = await verifier.verify_token(token)

    assert access is None


@pytest.mark.asyncio
async def test_jwks_token_verifier_requires_client_id_claim() -> None:
    private_key, public_jwk = _rsa_key_pair()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "https://issuer.example.test/",
            "aud": "https://mcp.example.test",
            "sub": "user-1",
            "scp": ["ksef.mcp"],
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )

    with respx.mock(assert_all_called=True) as router:
        router.get("https://issuer.example.test/.well-known/jwks.json").mock(
            return_value=Response(200, json={"keys": [public_jwk]})
        )
        verifier = JwksTokenVerifier(
            issuer="https://issuer.example.test/",
            audience="https://mcp.example.test",
            jwks_url="https://issuer.example.test/.well-known/jwks.json",
        )

        access = await verifier.verify_token(token)

    assert access is None


@pytest.mark.asyncio
async def test_jwks_token_verifier_parses_list_scopes() -> None:
    private_key, public_jwk = _rsa_key_pair()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "https://issuer.example.test/",
            "aud": "https://mcp.example.test",
            "sub": "user-1",
            "client_id": "client-1",
            "scp": ["ksef.mcp", "ksef.write"],
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )

    with respx.mock(assert_all_called=True) as router:
        router.get("https://issuer.example.test/.well-known/jwks.json").mock(
            return_value=Response(200, json={"keys": [public_jwk]})
        )
        verifier = JwksTokenVerifier(
            issuer="https://issuer.example.test/",
            audience="https://mcp.example.test",
            jwks_url="https://issuer.example.test/.well-known/jwks.json",
        )

        access = await verifier.verify_token(token)

    assert access is not None
    assert access.scopes == ["ksef.mcp", "ksef.write"]
