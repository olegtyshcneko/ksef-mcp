from __future__ import annotations

import time
from typing import Any, cast

import httpx
import jwt
from jwt import InvalidTokenError
from mcp.server.auth.provider import AccessToken


class JwksTokenVerifier:
    """MCP TokenVerifier that validates RS256 JWTs against an OAuth JWKS endpoint."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str,
        allowed_algorithms: tuple[str, ...] = ("RS256",),
        cache_ttl_seconds: int = 300,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._jwks_url = jwks_url
        self._allowed_algorithms = allowed_algorithms
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cached_keys: list[dict[str, Any]] | None = None
        self._cached_at: float = 0.0

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            header = jwt.get_unverified_header(token)
            algorithm = str(header.get("alg", ""))
            if algorithm not in self._allowed_algorithms:
                return None
            jwk = await self._find_key(header)
            if jwk is None:
                return None
            key = jwt.PyJWK(jwk, algorithm=algorithm).key
            claims = jwt.decode(
                token,
                key=key,
                algorithms=[algorithm],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "iat", "iss", "aud"]},
            )
        except (httpx.HTTPError, InvalidTokenError, ValueError, TypeError):
            return None

        client_id = _client_id_from_claims(claims)
        if not client_id:
            return None

        return AccessToken(
            token=token,
            client_id=client_id,
            scopes=_scopes_from_claims(claims),
            expires_at=_int_claim(claims.get("exp")),
            resource=_audience_resource(claims.get("aud")),
            subject=_str_claim(claims.get("sub")),
            claims=claims,
        )

    async def _find_key(self, header: dict[str, Any]) -> dict[str, Any] | None:
        kid = _str_claim(header.get("kid"))
        keys = await self._get_jwks_keys()
        if kid:
            return next((key for key in keys if key.get("kid") == kid), None)
        if len(keys) == 1:
            return keys[0]
        return None

    async def _get_jwks_keys(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        if self._cached_keys is not None and now - self._cached_at < self._cache_ttl_seconds:
            return self._cached_keys

        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(self._jwks_url)
            response.raise_for_status()
            data = response.json()

        raw_keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(raw_keys, list):
            raise ValueError("JWKS response must contain a keys list.")

        self._cached_keys = [cast(dict[str, Any], key) for key in raw_keys if isinstance(key, dict)]
        self._cached_at = now
        return self._cached_keys


def _client_id_from_claims(claims: dict[str, Any]) -> str | None:
    for key in ("azp", "client_id", "cid"):
        value = _str_claim(claims.get(key))
        if value:
            return value
    return None


def _scopes_from_claims(claims: dict[str, Any]) -> list[str]:
    scope = claims.get("scope")
    if isinstance(scope, str):
        return [item for item in scope.split() if item]

    scp = claims.get("scp")
    if isinstance(scp, list):
        return [str(item) for item in scp if item]
    if isinstance(scp, str):
        return [item for item in scp.split() if item]

    return []


def _audience_resource(audience: object) -> str | None:
    if isinstance(audience, str):
        return audience
    if isinstance(audience, list) and audience:
        return str(audience[0])
    return None


def _str_claim(value: object) -> str | None:
    return str(value) if value is not None else None


def _int_claim(value: object) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None
