from pathlib import Path

from ksef_mcp.config import AuthMode, KsefEnvironment, McpTransport, Settings


def test_settings_default_to_test_token_and_require_readiness(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )

    assert settings.ksef_env is KsefEnvironment.TEST
    assert settings.ksef_auth_mode is AuthMode.TOKEN
    assert settings.test_nip == "1234567890"
    assert settings.ksef_require_test_ready is True
    assert settings.prod_sends_enabled is False
    assert settings.gus_regon_api_key is None
    assert (
        settings.gus_regon_service_url
        == "https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc"
    )
    assert settings.gus_regon_cache_ttl_seconds == 86_400


def test_production_sends_require_environment_and_explicit_flag(tmp_path: Path) -> None:
    prod_without_flag = Settings(
        ksef_env="prod",
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    prod_with_flag = Settings(
        ksef_env="prod",
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_allow_prod=True,
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    test_with_flag = Settings(
        ksef_env="test",
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_allow_prod=True,
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )

    assert prod_without_flag.prod_sends_enabled is False
    assert prod_with_flag.prod_sends_enabled is True
    assert test_with_flag.prod_sends_enabled is False


def test_settings_accept_certificate_auth_paths(tmp_path: Path) -> None:
    cert_path = tmp_path / "tenant.p12"
    settings = Settings(
        ksef_nip="1234567890",
        ksef_auth_mode="certificate",
        ksef_cert_path=cert_path,
        ksef_cert_password="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )

    assert settings.ksef_auth_mode is AuthMode.CERTIFICATE
    assert settings.ksef_cert_path == cert_path
    assert settings.ksef_cert_password == "secret"


def test_http_transport_requires_oauth_resource_server_settings(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        mcp_transport="http",
    )

    assert settings.mcp_transport is McpTransport.HTTP
    assert settings.remote_oauth_configured is False
    assert settings.http_transport_errors == [
        "MCP_PUBLIC_URL is required for MCP_TRANSPORT=http.",
        "OAUTH_ISSUER is required for MCP_TRANSPORT=http.",
        "OAUTH_AUDIENCE is required for MCP_TRANSPORT=http.",
        "OAUTH_JWKS_URL is required for MCP_TRANSPORT=http.",
    ]


def test_stdio_transport_does_not_report_remote_oauth_configured(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        mcp_transport="stdio",
    )

    assert settings.mcp_transport is McpTransport.STDIO
    assert settings.http_transport_errors == []
    assert settings.remote_oauth_configured is False


def test_http_transport_accepts_complete_oauth_resource_server_settings(
    tmp_path: Path,
) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        mcp_transport="http",
        mcp_public_url="https://mcp.example.test",
        oauth_issuer="https://issuer.example.test/",
        oauth_audience="https://mcp.example.test",
        oauth_jwks_url="https://issuer.example.test/.well-known/jwks.json",
    )

    assert settings.remote_oauth_configured is True
    assert settings.http_transport_errors == []
    assert settings.oauth_required_scope_list == ["ksef.mcp"]


def test_http_transport_rejects_non_https_remote_oauth_urls(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        mcp_transport="http",
        mcp_public_url="http://mcp.example.test",
        oauth_issuer="http://issuer.example.test/",
        oauth_audience="https://mcp.example.test",
        oauth_jwks_url="http://issuer.example.test/.well-known/jwks.json",
    )

    assert settings.http_transport_errors == [
        "MCP_PUBLIC_URL must be an HTTPS URL for MCP_TRANSPORT=http.",
        "OAUTH_ISSUER must be an HTTPS URL for MCP_TRANSPORT=http.",
        "OAUTH_JWKS_URL must be an HTTPS URL for MCP_TRANSPORT=http.",
    ]
