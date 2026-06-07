from __future__ import annotations

import json
from pathlib import Path

import pytest

from ksef_mcp.config import Settings
from ksef_mcp.ksef.client import (
    KSEF_API_VERSION,
    KsefSubmitInvoiceResult,
    KsefTestConnectionResult,
    current_ksef_sdk_version,
)
from ksef_mcp.smoke import (
    claude_config_preview_cli,
    config_check_cli,
    first_draft_dry_run_cli,
    local_preflight_cli,
    manual_smoke_evidence_check_cli,
    manual_smoke_template_cli,
    readiness_smoke_cli,
    remote_preflight_cli,
    run_local_preflight,
    run_test_readiness_smoke,
    run_test_submit_smoke,
    stdio_smoke_cli,
)
from ksef_mcp.smoke import (
    test_submit_smoke_cli as submit_smoke_cli,
)
from ksef_mcp.storage import Storage


class FakeReadinessGateway:
    async def check_test_connection(self, settings: Settings) -> KsefTestConnectionResult:
        return KsefTestConnectionResult(
            ok=True,
            test_nip=settings.test_nip,
            authenticated=True,
            sdk_version=current_ksef_sdk_version(),
            api_version=KSEF_API_VERSION,
        )


class FailingIfCalledGateway:
    async def check_test_connection(self, settings: Settings) -> KsefTestConnectionResult:
        raise AssertionError("gateway should not be called")


class FakeSubmitSmokeGateway:
    def __init__(self) -> None:
        self.submit_invoice_calls: list[dict[str, object]] = []

    async def submit_invoice(
        self,
        *,
        settings: Settings,
        invoice_xml: str,
    ) -> KsefSubmitInvoiceResult:
        self.submit_invoice_calls.append(
            {
                "settings": settings,
                "invoice_xml": invoice_xml,
            }
        )
        return KsefSubmitInvoiceResult(
            ok=True,
            session_reference="SESSION-SMOKE",
            invoice_reference_number="ELEMENT-SMOKE",
            ksef_reference_number="KSEF-SMOKE",
            status="accepted",
            upo_reference="UPO-SMOKE",
            upo_xml="<UPO />",
            upo_content_length=7,
        )


def test_claude_config_preview_cli_outputs_redacted_pasteable_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("KSEF_TOKEN=secret-token\n", encoding="utf-8")
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_CERT_PASSWORD", "cert-secret")
    monkeypatch.setenv("GUS_REGON_API_KEY", "regon-secret")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))
    monkeypatch.setenv("UV_CACHE_DIR", "/tmp/uv-cache")

    exit_code = claude_config_preview_cli(["--project-dir", str(tmp_path)])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["server_name"] == "ksef-mcp"
    assert payload["project_dir"] == str(tmp_path)
    assert payload["config"]["mcpServers"]["ksef-mcp"]["command"] == "uv"
    assert payload["config"]["mcpServers"]["ksef-mcp"]["args"] == [
        "--directory",
        str(tmp_path),
        "run",
        "ksef-mcp",
    ]
    env = payload["config"]["mcpServers"]["ksef-mcp"]["env"]
    assert env["UV_CACHE_DIR"] == "/tmp/uv-cache"
    assert env["MCP_TRANSPORT"] == "stdio"
    assert env["KSEF_ENV"] == "test"
    assert env["KSEF_ALLOW_PROD"] == "false"
    assert env["KSEF_LEDGER_DB_PATH"] == str(tmp_path / "state.sqlite3")
    assert env["SELLER_PROFILE_PATH"] == str(profile)
    assert "KSEF_TOKEN" not in env
    assert "KSEF_CERT_PASSWORD" not in env
    assert "GUS_REGON_API_KEY" not in env
    assert "KSEF_NIP" not in env
    assert "KSEF_TEST_NIP" not in env
    assert "secret-token" not in serialized
    assert "cert-secret" not in serialized
    assert "regon-secret" not in serialized
    assert "5260250274" not in serialized
    assert "KSEF_TOKEN" in payload["omitted_secret_env"]
    assert "KSEF_NIP" in payload["omitted_sensitive_env"]
    assert "KSEF_NIP" in payload["dotenv_required_env"]
    assert payload["env_file_present"] is True
    assert payload["secrets_included"] is False
    assert payload["writes_files"] is False
    assert payload["network_used"] is False
    assert payload["ksef_touched"] is False
    assert captured.err == ""


def test_claude_config_preview_cli_reports_invalid_config_without_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KSEF_NIP", raising=False)

    exit_code = claude_config_preview_cli(["--project-dir", str(tmp_path)])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "invalid_settings"
    assert payload["config"] is None
    assert payload["errors"] == ["ksef_nip: Field required"]
    assert captured.err == ""


def test_claude_config_preview_cli_loads_project_env_and_resolves_relative_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "KSEF_NIP=5260250274",
                "KSEF_TEST_NIP=5260250274",
                "KSEF_ALLOW_REAL_NIP_IN_TEST=true",
                "KSEF_TOKEN=test-token",
                "KSEF_LEDGER_DB_PATH=data/state.sqlite3",
                "SELLER_PROFILE_PATH=seller_profile.yaml",
            ]
        ),
        encoding="utf-8",
    )
    for env_name in {
        "KSEF_NIP",
        "KSEF_TEST_NIP",
        "KSEF_ALLOW_REAL_NIP_IN_TEST",
        "KSEF_TOKEN",
        "KSEF_LEDGER_DB_PATH",
        "SELLER_PROFILE_PATH",
    }:
        monkeypatch.delenv(env_name, raising=False)

    exit_code = claude_config_preview_cli(["--project-dir", str(tmp_path)])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    env = payload["config"]["mcpServers"]["ksef-mcp"]["env"]
    assert exit_code == 0
    assert payload["ok"] is True
    assert env["KSEF_LEDGER_DB_PATH"] == str(tmp_path / "data/state.sqlite3")
    assert env["SELLER_PROFILE_PATH"] == str(profile)
    assert payload["strict_config_check"]["seller_profile_path"] == str(profile)
    assert "5260250274" not in json.dumps(payload)
    assert captured.err == ""


def test_manual_smoke_template_cli_outputs_redacted_json_template(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_CERT_PASSWORD", "cert-secret")
    monkeypatch.setenv("GUS_REGON_API_KEY", "regon-secret")
    monkeypatch.setenv("OAUTH_BEARER_TOKEN", "oauth-secret")
    exit_code = manual_smoke_template_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["template_format"] == "markdown"
    assert payload["suggested_output_path"] == "data/manual_smoke_evidence.md"
    assert payload["writes_files"] is False
    assert payload["network_used"] is False
    assert payload["ksef_touched"] is False
    assert payload["secrets_included"] is False
    assert "Claude Desktop stdio smoke" in payload["sections"]
    assert "Live TEST readiness smoke" in payload["sections"]
    assert "Optional live TEST invoice send smoke" in payload["sections"]
    assert "Live HTTP OAuth smoke" in payload["sections"]
    template = payload["template"]
    assert "ksef-mcp-claude-config-preview" in template
    assert "ksef-mcp-local-preflight" in template
    assert "ksef-mcp-test-readiness-smoke" in template
    assert "ksef-mcp-test-submit-smoke" in template
    assert "OAuth bearer token redacted" in template
    assert "KSeF token value" not in template
    assert "KSEF_TOKEN=" not in serialized
    assert "5260250274" not in serialized
    assert "secret-token" not in serialized
    assert "cert-secret" not in serialized
    assert "regon-secret" not in serialized
    assert "oauth-secret" not in serialized
    assert captured.err == ""


def test_manual_smoke_template_cli_can_print_markdown_without_json_wrapper(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    exit_code = manual_smoke_template_cli(["--format", "markdown"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out.startswith("# Manual Smoke Evidence")
    assert "ksef-mcp-manual-smoke-template" in captured.out
    assert "writes_files=false" in captured.out
    assert "KSEF_TOKEN=" not in captured.out
    assert "5260250274" not in captured.out
    assert "secret-token" not in captured.out
    assert captured.err == ""


def test_manual_smoke_evidence_check_cli_accepts_clean_template(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    evidence = tmp_path / "manual_smoke_evidence.md"
    evidence.write_text(
        "\n".join(
            [
                "# Manual Smoke Evidence",
                "Result: pass",
                "Redacted references captured: <redacted-ksef-reference>",
                "OAuth bearer token redacted",
                "NIP: <redacted-nip>",
            ]
        ),
        encoding="utf-8",
    )

    exit_code = manual_smoke_evidence_check_cli(["--path", str(evidence)])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["path"] == str(evidence)
    assert payload["violations"] == []
    assert payload["violation_count"] == 0
    assert payload["sensitive_patterns_found"] is False
    assert "secret_env_assignment" in payload["patterns_checked"]
    assert payload["writes_files"] is False
    assert payload["network_used"] is False
    assert payload["ksef_touched"] is False
    assert captured.err == ""


def test_manual_smoke_evidence_check_cli_reports_risky_content_with_redacted_excerpt(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    evidence = tmp_path / "manual_smoke_evidence.md"
    evidence.write_text(
        "\n".join(
            [
                "KSEF_TOKEN=super-secret-token",
                "Authorization: Bearer oauth-secret",
                "-----BEGIN PRIVATE KEY-----",
                "<Faktura>raw invoice xml</Faktura>",
                "<UPO>raw upo xml</UPO>",
                "Real NIP: 5260250274",
                "Formatted NIP: 526-025-02-74",
                "MY_API_KEY=api-key-secret",
                "access_token: access-token-secret",
                "JWT: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signature",
                "-----BEGIN CERTIFICATE-----",
                '"submit_result": {"status": "accepted"}',
                '"upo_xml": "<UPO>raw</UPO>"',
                '"confirmation_token": "confirm-secret-token"',
                '"ksef_reference_number": "KSEF-RAW-REFERENCE"',
            ]
        ),
        encoding="utf-8",
    )

    exit_code = manual_smoke_evidence_check_cli(["--path", str(evidence)])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    pattern_ids = {violation["pattern_id"] for violation in payload["violations"]}
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["violation_count"] == len(payload["violations"])
    assert payload["sensitive_patterns_found"] is True
    assert {
        "secret_env_assignment",
        "bearer_token",
        "private_key_material",
        "certificate_material",
        "raw_fa_xml",
        "raw_upo_xml",
        "possible_polish_nip",
        "generic_sensitive_assignment",
        "jwt_like_token",
        "raw_smoke_json_key",
        "confirmation_token_value",
        "raw_reference_value",
    }.issubset(pattern_ids)
    assert "jwt_like_token" in payload["patterns_checked"]
    assert all(violation["line"] >= 1 for violation in payload["violations"])
    assert "super-secret-token" not in serialized
    assert "oauth-secret" not in serialized
    assert "5260250274" not in serialized
    assert "526-025-02-74" not in serialized
    assert "api-key-secret" not in serialized
    assert "access-token-secret" not in serialized
    assert "eyJhbGci" not in serialized
    assert "raw invoice xml" not in serialized
    assert "raw upo xml" not in serialized
    assert "confirm-secret-token" not in serialized
    assert "KSEF-RAW-REFERENCE" not in serialized
    assert captured.err == ""


def test_manual_smoke_evidence_check_cli_reports_missing_file_without_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "missing.md"

    exit_code = manual_smoke_evidence_check_cli(["--path", str(missing)])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "file_not_found"
    assert payload["violations"] == []
    assert payload["violation_count"] == 0
    assert captured.err == ""


def test_remote_preflight_cli_accepts_safe_http_oauth_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://ksef-mcp.example.test/mcp")
    monkeypatch.setenv("OAUTH_ISSUER", "https://issuer.example.test/")
    monkeypatch.setenv("OAUTH_AUDIENCE", "https://ksef-mcp.example.test/mcp")
    monkeypatch.setenv(
        "OAUTH_JWKS_URL",
        "https://issuer.example.test/.well-known/jwks.json",
    )
    monkeypatch.setenv("OAUTH_REQUIRED_SCOPES", "ksef.mcp")

    exit_code = remote_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["transport"] == "http"
    assert payload["env"] == "test"
    assert payload["prod_sends_enabled"] is False
    assert payload["auth_configured"] is True
    assert payload["remote_oauth_configured"] is True
    assert payload["public_url"] == "https://ksef-mcp.example.test/mcp"
    assert payload["oauth_issuer"] == "https://issuer.example.test/"
    assert payload["oauth_audience"] == "https://ksef-mcp.example.test/mcp"
    assert payload["oauth_jwks_url"] == "https://issuer.example.test/.well-known/jwks.json"
    assert payload["oauth_required_scopes"] == ["ksef.mcp"]
    assert payload["server_started"] is False
    assert payload["network_used"] is False
    assert payload["oauth_network_used"] is False
    assert payload["ksef_touched"] is False
    assert payload["writes_files"] is False
    assert payload["secrets_included"] is False
    assert "secret-token" not in serialized
    assert "5260250274" not in serialized
    assert captured.err == ""


def test_remote_preflight_cli_requires_http_transport(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")

    exit_code = remote_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "http_transport_required"
    assert "MCP_TRANSPORT=http" in payload["errors"][0]
    assert payload["server_started"] is False
    assert captured.err == ""


def test_remote_preflight_cli_reports_missing_oauth_settings_without_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.delenv("MCP_PUBLIC_URL", raising=False)
    monkeypatch.delenv("OAUTH_ISSUER", raising=False)
    monkeypatch.delenv("OAUTH_AUDIENCE", raising=False)
    monkeypatch.delenv("OAUTH_JWKS_URL", raising=False)

    exit_code = remote_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "invalid_http_transport_settings"
    assert "MCP_PUBLIC_URL is required for MCP_TRANSPORT=http." in payload["errors"]
    assert "OAUTH_ISSUER is required for MCP_TRANSPORT=http." in payload["errors"]
    assert "OAUTH_AUDIENCE is required for MCP_TRANSPORT=http." in payload["errors"]
    assert "OAUTH_JWKS_URL is required for MCP_TRANSPORT=http." in payload["errors"]
    assert "secret-token" not in serialized
    assert "5260250274" not in serialized
    assert captured.err == ""


def test_remote_preflight_cli_rejects_empty_oauth_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://ksef-mcp.example.test/mcp")
    monkeypatch.setenv("OAUTH_ISSUER", "https://issuer.example.test/")
    monkeypatch.setenv("OAUTH_AUDIENCE", "https://ksef-mcp.example.test/mcp")
    monkeypatch.setenv(
        "OAUTH_JWKS_URL",
        "https://issuer.example.test/.well-known/jwks.json",
    )
    monkeypatch.setenv("OAUTH_REQUIRED_SCOPES", " ")

    exit_code = remote_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "oauth_scope_required"
    assert payload["oauth_required_scopes"] == []
    assert payload["remote_oauth_configured"] is False
    assert payload["server_started"] is False
    assert payload["network_used"] is False
    assert "secret-token" not in serialized
    assert "5260250274" not in serialized
    assert captured.err == ""


def test_remote_preflight_cli_refuses_prod_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_ENV", "prod")
    monkeypatch.setenv("KSEF_ALLOW_PROD", "true")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://ksef-mcp.example.test/mcp")
    monkeypatch.setenv("OAUTH_ISSUER", "https://issuer.example.test/")
    monkeypatch.setenv("OAUTH_AUDIENCE", "https://ksef-mcp.example.test/mcp")
    monkeypatch.setenv(
        "OAUTH_JWKS_URL",
        "https://issuer.example.test/.well-known/jwks.json",
    )
    monkeypatch.setenv("OAUTH_REQUIRED_SCOPES", "ksef.mcp")

    exit_code = remote_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "test_environment_required"
    assert payload["env"] == "prod"
    assert payload["prod_sends_enabled"] is True
    assert payload["server_started"] is False
    assert payload["oauth_network_used"] is False
    assert "secret-token" not in serialized
    assert "5260250274" not in serialized
    assert captured.err == ""


def test_remote_preflight_cli_warns_for_localhost_public_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "secret-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PUBLIC_URL", "http://localhost:8080/mcp")
    monkeypatch.setenv("OAUTH_ISSUER", "http://localhost:9000/")
    monkeypatch.setenv("OAUTH_AUDIENCE", "http://localhost:8080/mcp")
    monkeypatch.setenv(
        "OAUTH_JWKS_URL",
        "http://localhost:9000/.well-known/jwks.json",
    )
    monkeypatch.setenv("OAUTH_REQUIRED_SCOPES", "ksef.mcp")

    exit_code = remote_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    serialized = json.dumps(payload)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["remote_oauth_configured"] is True
    assert payload["server_started"] is False
    assert payload["network_used"] is False
    assert payload["oauth_network_used"] is False
    assert any("cloud MCP client needs a public HTTPS URL" in w for w in payload["warnings"])
    assert "secret-token" not in serialized
    assert "5260250274" not in serialized
    assert captured.err == ""


def test_config_check_cli_reports_local_setup_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "0000000000")
    monkeypatch.setenv("KSEF_TEST_NIP", "0000000000")
    monkeypatch.setenv("KSEF_TOKEN", "")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert "KSEF_NIP must be replaced; 0000000000 is a placeholder." in payload["errors"]
    assert "KSEF_TEST_NIP must be replaced; 0000000000 is a placeholder." in payload["errors"]
    assert "KSEF_TOKEN is required when KSEF_AUTH_MODE=token." in payload["errors"]
    assert any("KSEF_TEST_NIP equals KSEF_NIP" in error for error in payload["errors"])
    assert "Copy seller_profile.example.yaml to seller_profile.yaml" in payload["warnings"]
    assert captured.err == ""


def test_config_check_cli_reports_replace_with_nip_placeholders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "REPLACE_WITH_YOUR_NIP")
    monkeypatch.setenv("KSEF_TEST_NIP", "REPLACE_WITH_TEST_NIP")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert "KSEF_NIP must be replaced; REPLACE_WITH placeholders are not valid." in payload[
        "errors"
    ]
    assert "KSEF_TEST_NIP must be replaced; REPLACE_WITH placeholders are not valid." in payload[
        "errors"
    ]
    assert "KSEF_NIP must be a valid Polish NIP checksum." not in payload["errors"]
    assert captured.err == ""


def test_config_check_cli_outputs_json_for_missing_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KSEF_NIP", raising=False)

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["errors"] == ["ksef_nip: Field required"]
    assert "ksef-mcp-config-check" in payload["next_steps"][0]
    assert captured.err == ""


def test_config_check_cli_accepts_complete_local_test_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
                "payment:",
                "  method: transfer",
                "  bank_account: 10101010101010101010101010",
                "  due_days: 14",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["nip"] == "5260250274"
    assert payload["test_nip"] == "5260250274"
    assert payload["errors"] == []
    assert captured.err == ""


def test_config_check_cli_rejects_seller_profile_nip_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Other Seller Sp. z o.o.",
                "  nip: 5250008198",
                "  country_code: PL",
                "  address_line_1: ul. Inna 1",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert (
        "SELLER_PROFILE_PATH seller.nip must match KSEF_NIP "
        "(5250008198 != 5260250274)."
    ) in payload["errors"]
    assert captured.err == ""


def test_config_check_cli_rejects_invalid_seller_profile_nip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "seller:\n  nip: 1234567890\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert "SELLER_PROFILE_PATH seller.nip must be a valid Polish NIP checksum." in payload[
        "errors"
    ]
    assert captured.err == ""


def test_config_check_cli_rejects_seller_profile_placeholders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "seller:\n  nip: REPLACE_WITH_YOUR_NIP\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))

    exit_code = config_check_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert "SELLER_PROFILE_PATH still contains REPLACE_WITH placeholders." in payload["errors"]


def test_first_draft_dry_run_cli_validates_example_seed_without_network_or_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
                "payment:",
                "  method: transfer",
                "  bank_account: 10101010101010101010101010",
                "  due_days: 14",
            ]
        ),
        encoding="utf-8",
    )
    real_ledger = tmp_path / "state.sqlite3"
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.delenv("KSEF_TOKEN", raising=False)
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(real_ledger))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))

    exit_code = first_draft_dry_run_cli(
        ["--seed", "docs/examples/first_standard_invoice_seed.example.json"]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["seed_path"].endswith("docs/examples/first_standard_invoice_seed.example.json")
    assert payload["status"] == "ready"
    assert payload["ready_for_prepare"] is True
    assert payload["missing_fields"] == []
    assert payload["blocking_errors"] == []
    assert payload["computed_preview"] == {
        "net_total": "200.00",
        "vat_total": "46.00",
        "gross_total": "246.00",
        "currency": "PLN",
        "line_count": 1,
    }
    assert any("no KSeF network calls" in step for step in payload["next_steps"])
    assert not real_ledger.exists()
    assert captured.err == ""


def test_first_draft_dry_run_cli_outputs_json_for_missing_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KSEF_NIP", raising=False)

    exit_code = first_draft_dry_run_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "invalid_configuration"
    assert payload["errors"] == ["ksef_nip: Field required"]
    assert "ksef-mcp-first-draft-dry-run" in payload["next_steps"][0]
    assert captured.err == ""


def test_local_preflight_cli_runs_config_stdio_and_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
                "payment:",
                "  method: transfer",
                "  bank_account: 10101010101010101010101010",
                "  due_days: 14",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("SELLER_PROFILE_PATH", str(profile))
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("UV_CACHE_DIR", "/tmp/uv-cache")

    exit_code = local_preflight_cli(
        ["--seed", "docs/examples/first_standard_invoice_seed.example.json"]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["env"] == "test"
    assert payload["nip"] == "5260250274"
    assert payload["test_nip"] == "5260250274"
    assert payload["network_used"] is False
    assert payload["ksef_touched"] is False
    assert payload["live_submit_attempted"] is False
    assert payload["test_readiness_attempted"] is False
    assert payload["configured_ledger_may_be_touched_by_stdio"] is True
    assert payload["stopped_after"] is None
    assert payload["config_check"]["ok"] is True
    assert payload["stdio_smoke"]["ok"] is True
    assert payload["stdio_smoke"]["server_name"] == "ksef-mcp"
    assert payload["first_draft_dry_run"]["ok"] is True
    assert payload["first_draft_dry_run"]["ready_for_prepare"] is True
    assert "ksef-mcp-test-readiness-smoke" in payload["next_steps"][0]
    assert captured.err == ""


def test_local_preflight_cli_stops_before_stdio_on_invalid_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ledger = tmp_path / "state.sqlite3"
    monkeypatch.setenv("KSEF_NIP", "REPLACE_WITH_YOUR_NIP")
    monkeypatch.setenv("KSEF_TEST_NIP", "REPLACE_WITH_TEST_NIP")
    monkeypatch.setenv("KSEF_TOKEN", "")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(ledger))

    exit_code = local_preflight_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "invalid_configuration"
    assert payload["stopped_after"] == "config_check"
    assert payload["config_check"]["ok"] is False
    assert payload["stdio_smoke"] is None
    assert payload["first_draft_dry_run"] is None
    assert payload["network_used"] is False
    assert payload["live_submit_attempted"] is False
    assert payload["test_readiness_attempted"] is False
    assert payload["configured_ledger_may_be_touched_by_stdio"] is False
    assert not ledger.exists()
    assert captured.err == ""


@pytest.mark.asyncio
async def test_run_local_preflight_reports_stdio_failure_before_dry_run(
    tmp_path: Path,
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="5260250274",
        ksef_test_nip="5250008198",
        ksef_token="test-token",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=profile,
    )

    result = await run_local_preflight(
        settings=settings,
        seed_path=Path("docs/examples/first_standard_invoice_seed.example.json"),
        command="python",
        args=["-c", "raise SystemExit(7)"],
        cwd=Path.cwd(),
    )

    assert result.ok is False
    assert result.error_code == "stdio_smoke_failed"
    assert result.stopped_after == "stdio_smoke"
    assert result.configured_ledger_may_be_touched_by_stdio is True
    assert result.test_readiness_attempted is False
    assert result.config_check is not None
    assert result.config_check["ok"] is True
    assert result.stdio_smoke is not None
    assert result.stdio_smoke["ok"] is False
    assert result.first_draft_dry_run is None


def test_test_submit_smoke_cli_requires_confirmation_before_ledger_or_gateway(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ledger = tmp_path / "state.sqlite3"
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5260250274")
    monkeypatch.setenv("KSEF_ALLOW_REAL_NIP_IN_TEST", "true")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(ledger))

    exit_code = submit_smoke_cli(
        ["--seed", "docs/examples/first_standard_invoice_seed.example.json"]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "submit_confirmation_required"
    assert payload["draft_created"] is False
    assert payload["confirmation_token_created"] is False
    assert payload["submitted"] is False
    assert payload["gateway_called"] is False
    assert payload["readiness_ok"] is None
    assert not ledger.exists()
    assert captured.err == ""


def test_test_submit_smoke_cli_refuses_non_test_env_before_ledger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ledger = tmp_path / "state.sqlite3"
    monkeypatch.setenv("KSEF_ENV", "demo")
    monkeypatch.setenv("KSEF_NIP", "5260250274")
    monkeypatch.setenv("KSEF_TEST_NIP", "5250008198")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(ledger))

    exit_code = submit_smoke_cli(
        [
            "--seed",
            "docs/examples/first_standard_invoice_seed.example.json",
            "--confirm-submit-to-ksef-test",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "test_environment_required"
    assert payload["confirmation_received"] is True
    assert payload["draft_created"] is False
    assert payload["gateway_called"] is False
    assert not ledger.exists()
    assert captured.err == ""


@pytest.mark.asyncio
async def test_run_test_submit_smoke_refuses_real_nip_without_ack_before_draft(
    tmp_path: Path,
) -> None:
    settings = Settings(
        ksef_nip="5260250274",
        ksef_test_nip="5260250274",
        ksef_token="test-token",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeSubmitSmokeGateway()

    result = await run_test_submit_smoke(
        settings=settings,
        storage=storage,
        seed_path=Path("docs/examples/first_standard_invoice_seed.example.json"),
        confirm_submit_to_ksef_test=True,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "real_nip_in_test_requires_ack"
    assert result.real_nip_ack_source == "missing"
    assert result.draft_created is False
    assert result.confirmation_token_created is False
    assert result.gateway_called is False
    assert gateway.submit_invoice_calls == []


@pytest.mark.asyncio
async def test_run_test_submit_smoke_refuses_missing_readiness_before_draft(
    tmp_path: Path,
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="5260250274",
        ksef_test_nip="5250008198",
        ksef_token="test-token",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=profile,
    )
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeSubmitSmokeGateway()

    result = await run_test_submit_smoke(
        settings=settings,
        storage=storage,
        seed_path=Path("docs/examples/first_standard_invoice_seed.example.json"),
        confirm_submit_to_ksef_test=True,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "test_readiness_required"
    assert result.readiness_ok is False
    assert result.readiness_errors == ["test_readiness_required"]
    assert result.draft_created is False
    assert result.confirmation_token_created is False
    assert result.gateway_called is False
    assert gateway.submit_invoice_calls == []


@pytest.mark.asyncio
async def test_run_test_submit_smoke_uses_ready_ledger_and_fake_gateway(
    tmp_path: Path,
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
                "payment:",
                "  method: transfer",
                "  bank_account: 10101010101010101010101010",
                "  due_days: 14",
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="5260250274",
        ksef_test_nip="5260250274",
        ksef_allow_real_nip_in_test=True,
        ksef_token="test-token",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=profile,
    )
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="5260250274",
        auth_mode="token",
        sdk_version=current_ksef_sdk_version(),
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    gateway = FakeSubmitSmokeGateway()

    result = await run_test_submit_smoke(
        settings=settings,
        storage=storage,
        seed_path=Path("docs/examples/first_standard_invoice_seed.example.json"),
        confirm_submit_to_ksef_test=True,
        gateway=gateway,
    )

    assert result.ok is True
    assert result.env == "test"
    assert result.real_nip_ack_source == "env"
    assert result.readiness_ok is True
    assert result.readiness_errors == []
    assert result.draft_created is True
    assert result.ready_for_prepare is True
    assert result.confirmation_token_created is True
    assert result.submitted is True
    assert result.gateway_called is True
    assert result.idempotent_replay is False
    assert result.prepare_preview is not None
    assert result.prepare_preview["gross_total"] == "246.00"
    assert result.submit_result is not None
    assert result.submit_result["ksef_reference_number"] == "KSEF-SMOKE"
    assert len(gateway.submit_invoice_calls) == 1
    assert "<Faktura" in str(gateway.submit_invoice_calls[0]["invoice_xml"])


@pytest.mark.asyncio
async def test_run_test_readiness_smoke_persists_successful_readiness(
    tmp_path: Path,
) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_test_nip="9999999999",
        ksef_token="test-token",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    storage = Storage(settings.ksef_ledger_db_path)

    result = await run_test_readiness_smoke(
        settings=settings,
        storage=storage,
        gateway=FakeReadinessGateway(),
    )

    assert result.ok is True
    assert result.session_status_before.test_ready is False
    assert result.test_connection.authenticated is True
    assert result.session_status_after.test_ready is True
    assert "TEST readiness is current" in result.next_steps[0]


@pytest.mark.asyncio
async def test_run_test_readiness_smoke_refuses_real_nip_without_ack(
    tmp_path: Path,
) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_test_nip="1234567890",
        ksef_token="test-token",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    storage = Storage(settings.ksef_ledger_db_path)

    result = await run_test_readiness_smoke(
        settings=settings,
        storage=storage,
        gateway=FailingIfCalledGateway(),
    )

    assert result.ok is False
    assert result.test_connection.error_code == "real_nip_in_test_requires_ack"
    assert result.session_status_after.test_ready is False
    assert "--use-real-nip-ack" in result.next_steps[1]


def test_readiness_smoke_cli_outputs_json_failure_without_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "1234567890")
    monkeypatch.setenv("KSEF_TEST_NIP", "1234567890")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))

    exit_code = readiness_smoke_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["test_connection"]["error_code"] == "real_nip_in_test_requires_ack"


def test_readiness_smoke_cli_outputs_json_failure_for_missing_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    for env_name in {
        "KSEF_NIP",
        "KSEF_TEST_NIP",
        "KSEF_TOKEN",
        "KSEF_LEDGER_DB_PATH",
    }:
        monkeypatch.delenv(env_name, raising=False)

    exit_code = readiness_smoke_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "invalid_configuration"
    assert "KSEF_NIP" in payload["missing_settings"]
    assert "Configure KSEF_NIP" in payload["next_steps"][0]
    assert captured.err == ""


def test_stdio_smoke_cli_outputs_json_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "1234567890")
    monkeypatch.setenv("KSEF_TEST_NIP", "9999999999")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("UV_CACHE_DIR", "/tmp/uv-cache")

    exit_code = stdio_smoke_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["server_name"] == "ksef-mcp"
    assert "ksef_session_status" in payload["tool_names"]
    assert "ksef_prepare_invoice" in payload["tool_names"]
    assert "ksef://fa3-schema" in payload["resource_uris"]
    assert "issue-invoice" in payload["prompt_names"]
    assert payload["session_status"]["env"] == "test"
    assert payload["session_status"]["nip"] == "1234567890"
    assert captured.err == ""


def test_stdio_smoke_cli_can_run_claude_desktop_uv_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KSEF_NIP", "1234567890")
    monkeypatch.setenv("KSEF_TEST_NIP", "9999999999")
    monkeypatch.setenv("KSEF_TOKEN", "test-token")
    monkeypatch.setenv("KSEF_LEDGER_DB_PATH", str(tmp_path / "state.sqlite3"))
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("UV_CACHE_DIR", "/tmp/uv-cache")

    exit_code = stdio_smoke_cli(
        [
            "--command",
            "uv",
            "--arg=--directory",
            "--arg",
            str(Path.cwd()),
            "--arg",
            "run",
            "--arg",
            "ksef-mcp",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["server_name"] == "ksef-mcp"
    assert "ksef_session_status" in payload["tool_names"]
    assert payload["session_status"]["env"] == "test"
    assert captured.err == ""


def test_stdio_smoke_cli_outputs_json_failure_without_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    for env_name in {
        "KSEF_NIP",
        "KSEF_TEST_NIP",
        "KSEF_TOKEN",
        "KSEF_LEDGER_DB_PATH",
        "MCP_TRANSPORT",
    }:
        monkeypatch.delenv(env_name, raising=False)

    exit_code = stdio_smoke_cli([])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error_code"] == "stdio_smoke_failed"
    assert "ksef_nip" in payload["child_stderr"]
    assert captured.err == ""
