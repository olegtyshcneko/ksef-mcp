from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from json import JSONDecodeError
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mcp import ClientSession, StdioServerParameters, stdio_client
from pydantic import BaseModel, ValidationError

from ksef_mcp.config import AuthMode, KsefEnvironment, McpTransport, Settings
from ksef_mcp.draft.models import InvoiceDraftPatch
from ksef_mcp.identifiers import normalize_nip
from ksef_mcp.ksef.client import Ksef2Gateway, KsefGateway
from ksef_mcp.storage import Storage
from ksef_mcp.tools.drafts import (
    DraftStartInput,
    DraftValidateInput,
    _profile_payment_data,
    _profile_payment_due_days,
    _profile_seller_data,
    _read_profile_mapping,
    ksef_start_invoice_draft,
    ksef_validate_invoice_draft,
)
from ksef_mcp.tools.readiness import check_readiness_context
from ksef_mcp.tools.reads import (
    KsefTestConnectionInput,
    KsefTestConnectionOutput,
    SessionStatusOutput,
    ksef_session_status,
    ksef_test_connection_check,
)
from ksef_mcp.tools.validate import is_valid_nip
from ksef_mcp.tools.writes import (
    PrepareInvoiceInput,
    SubmitInvoiceInput,
    ksef_prepare_invoice,
    ksef_submit_invoice,
)


class TestReadinessSmokeOutput(BaseModel):
    ok: bool
    session_status_before: SessionStatusOutput
    test_connection: KsefTestConnectionOutput
    session_status_after: SessionStatusOutput
    next_steps: list[str]


class TestReadinessSmokeConfigErrorOutput(BaseModel):
    ok: bool = False
    error_code: str = "invalid_configuration"
    missing_settings: list[str]
    configuration_errors: list[str]
    next_steps: list[str]


class LocalConfigCheckOutput(BaseModel):
    ok: bool
    env: str | None = None
    auth_mode: str | None = None
    nip: str | None = None
    test_nip: str | None = None
    seller_profile_path: str | None = None
    errors: list[str]
    warnings: list[str]
    next_steps: list[str]


class ClaudeConfigPreviewOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    server_name: str | None = None
    project_dir: str | None = None
    env_file_path: str | None = None
    config: dict[str, Any] | None = None
    env_file_present: bool = False
    dotenv_required_env: list[str] = []
    omitted_secret_env: list[str] = []
    omitted_sensitive_env: list[str] = []
    secrets_included: bool = False
    writes_files: bool = False
    network_used: bool = False
    ksef_touched: bool = False
    config_check: dict[str, Any] | None = None
    strict_config_check: dict[str, Any] | None = None
    errors: list[str] = []
    warnings: list[str] = []
    next_steps: list[str]


class ManualSmokeTemplateOutput(BaseModel):
    ok: bool = True
    template_format: str = "markdown"
    suggested_output_path: str = "data/manual_smoke_evidence.md"
    sections: list[str]
    redaction_rules: list[str]
    template: str
    writes_files: bool = False
    network_used: bool = False
    ksef_touched: bool = False
    secrets_included: bool = False
    next_steps: list[str]


class ManualSmokeEvidenceViolation(BaseModel):
    pattern_id: str
    line: int
    message: str
    excerpt: str


class ManualSmokeEvidenceCheckOutput(BaseModel):
    ok: bool
    path: str
    error_code: str | None = None
    message: str | None = None
    violations: list[ManualSmokeEvidenceViolation] = []
    violation_count: int = 0
    patterns_checked: list[str] = []
    sensitive_patterns_found: bool = False
    scanned_lines: int = 0
    writes_files: bool = False
    network_used: bool = False
    ksef_touched: bool = False
    secrets_included: bool = False
    next_steps: list[str]


class FirstDraftDryRunOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    seed_path: str | None = None
    env: str | None = None
    nip: str | None = None
    seller_profile_path: str | None = None
    seller_profile_exists: bool | None = None
    storage_mode: str = "temporary_sqlite"
    real_ledger_touched: bool = False
    network_used: bool = False
    ksef_touched: bool = False
    generated_xml: bool = False
    confirmation_token_created: bool = False
    draft_id: str | None = None
    draft_id_is_ephemeral: bool = True
    status: str | None = None
    missing_fields: list[str] = []
    suggested_fields: dict[str, bool] = {}
    warnings: list[str] = []
    ready_for_prepare: bool | None = None
    ambiguities: list[str] = []
    blocking_errors: list[dict[str, Any]] = []
    computed_preview: dict[str, Any] | None = None
    applied_defaults: dict[str, bool] = {}
    errors: list[str] = []
    next_steps: list[str]


class TestSubmitSmokeOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    seed_path: str | None = None
    env: str | None = None
    nip: str | None = None
    test_nip: str | None = None
    seller_profile_path: str | None = None
    ledger_db_path: str | None = None
    confirmation_received: bool = False
    real_nip_ack_source: str | None = None
    storage_mode: str = "configured_sqlite"
    readiness_ok: bool | None = None
    readiness_errors: list[str] = []
    draft_created: bool = False
    draft_id: str | None = None
    status: str | None = None
    ready_for_prepare: bool | None = None
    missing_fields: list[str] = []
    ambiguities: list[str] = []
    blocking_errors: list[dict[str, Any]] = []
    prepare_ok: bool = False
    prepare_error_code: str | None = None
    prepare_preview: dict[str, Any] | None = None
    confirmation_token_created: bool = False
    confirmation_token_consumed: bool = False
    submitted: bool = False
    gateway_called: bool = False
    idempotent_replay: bool = False
    submit_result: dict[str, Any] | None = None
    warnings: list[str] = []
    errors: list[str] = []
    next_steps: list[str]


class LocalPreflightOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    seed_path: str | None = None
    env: str | None = None
    nip: str | None = None
    test_nip: str | None = None
    real_ledger_db_path: str | None = None
    network_used: bool = False
    ksef_touched: bool = False
    live_submit_attempted: bool = False
    test_readiness_attempted: bool = False
    configured_ledger_may_be_touched_by_stdio: bool = False
    stopped_after: str | None = None
    config_check: dict[str, Any] | None = None
    stdio_smoke: dict[str, Any] | None = None
    first_draft_dry_run: dict[str, Any] | None = None
    errors: list[str] = []
    warnings: list[str] = []
    next_steps: list[str]


class RemotePreflightOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    transport: str | None = None
    env: str | None = None
    prod_sends_enabled: bool = False
    auth_configured: bool = False
    ksef_auth_configured: bool = False
    remote_oauth_configured: bool = False
    public_url: str | None = None
    oauth_issuer: str | None = None
    oauth_audience: str | None = None
    oauth_jwks_url: str | None = None
    oauth_required_scopes: list[str] = []
    http_transport_errors: list[str] = []
    configuration_errors: list[str] = []
    local_config_check: dict[str, Any] | None = None
    errors: list[str] = []
    warnings: list[str] = []
    writes_files: bool = False
    network_used: bool = False
    server_started: bool = False
    oauth_network_used: bool = False
    ksef_touched: bool = False
    secrets_included: bool = False
    next_steps: list[str]


class StdioSmokeOutput(BaseModel):
    ok: bool
    server_name: str | None = None
    tool_names: list[str] = []
    resource_uris: list[str] = []
    prompt_names: list[str] = []
    session_status: dict[str, Any] | None = None
    child_stderr: str | None = None
    error_code: str | None = None
    message: str | None = None
    next_steps: list[str]


async def run_test_readiness_smoke(
    *,
    settings: Settings,
    storage: Storage,
    use_real_nip_ack: bool = False,
    gateway: KsefGateway | None = None,
) -> TestReadinessSmokeOutput:
    """Run the harmless TEST readiness path used by the MCP before invoice generation."""
    status_before = await ksef_session_status(settings=settings, storage=storage)
    connection = await ksef_test_connection_check(
        input=KsefTestConnectionInput(use_real_nip_ack=use_real_nip_ack),
        settings=settings,
        storage=storage,
        gateway=gateway or Ksef2Gateway(),
    )
    status_after = await ksef_session_status(settings=settings, storage=storage)
    return TestReadinessSmokeOutput(
        ok=connection.ok and status_after.test_ready,
        session_status_before=status_before,
        test_connection=connection,
        session_status_after=status_after,
        next_steps=_next_steps(connection, status_after),
    )


def run_local_config_check(
    settings: Settings,
    *,
    require_auth_material: bool = True,
) -> LocalConfigCheckOutput:
    """Validate local environment and file setup before stdio or live KSeF checks."""
    errors: list[str] = []
    warnings: list[str] = []
    normalized_nip = normalize_nip(settings.ksef_nip)
    normalized_test_nip = normalize_nip(settings.test_nip)

    if _is_replace_with_placeholder(settings.ksef_nip):
        errors.append("KSEF_NIP must be replaced; REPLACE_WITH placeholders are not valid.")
    elif _is_zero_placeholder_nip(normalized_nip):
        errors.append("KSEF_NIP must be replaced; 0000000000 is a placeholder.")
    elif not is_valid_nip(normalized_nip):
        errors.append("KSEF_NIP must be a valid Polish NIP checksum.")
    if _is_replace_with_placeholder(settings.test_nip):
        errors.append("KSEF_TEST_NIP must be replaced; REPLACE_WITH placeholders are not valid.")
    elif _is_zero_placeholder_nip(normalized_test_nip):
        errors.append("KSEF_TEST_NIP must be replaced; 0000000000 is a placeholder.")
    elif not is_valid_nip(normalized_test_nip):
        errors.append("KSEF_TEST_NIP must be a valid Polish NIP checksum.")
    if (
        settings.ksef_env is KsefEnvironment.TEST
        and normalized_test_nip == normalized_nip
        and not settings.ksef_allow_real_nip_in_test
    ):
        errors.append(
            "KSEF_TEST_NIP equals KSEF_NIP; use a synthetic TEST NIP or set "
            "KSEF_ALLOW_REAL_NIP_IN_TEST=true after accepting TEST data is not isolated."
        )

    if require_auth_material:
        if settings.ksef_auth_mode is AuthMode.TOKEN and not settings.ksef_token:
            errors.append("KSEF_TOKEN is required when KSEF_AUTH_MODE=token.")
        if settings.ksef_auth_mode is AuthMode.CERTIFICATE:
            if settings.ksef_cert_path is None and settings.ksef_env is not KsefEnvironment.TEST:
                errors.append("KSEF_CERT_PATH is required for certificate auth outside TEST.")
            if settings.ksef_cert_path is not None and not settings.ksef_cert_path.exists():
                errors.append(f"KSEF_CERT_PATH does not exist: {settings.ksef_cert_path}")

    _check_seller_profile(settings.seller_profile_path, normalized_nip, errors, warnings)

    return LocalConfigCheckOutput(
        ok=not errors,
        env=settings.ksef_env.value,
        auth_mode=settings.ksef_auth_mode.value,
        nip=normalized_nip,
        test_nip=normalized_test_nip,
        seller_profile_path=str(settings.seller_profile_path),
        errors=errors,
        warnings=warnings,
        next_steps=_config_check_next_steps(errors, warnings),
    )


def run_manual_smoke_evidence_check(path: Path) -> ManualSmokeEvidenceCheckOutput:
    """Scan manual smoke notes for obvious unredacted secrets or raw payloads."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ManualSmokeEvidenceCheckOutput(
            ok=False,
            path=str(path),
            error_code="file_not_found",
            message=f"Evidence file not found: {path}",
            patterns_checked=_manual_smoke_pattern_ids(),
            next_steps=[
                "Generate a template with ksef-mcp-manual-smoke-template --format markdown.",
                "Rerun this check after creating the private evidence file.",
            ],
        )
    except OSError as exc:
        return ManualSmokeEvidenceCheckOutput(
            ok=False,
            path=str(path),
            error_code="file_unreadable",
            message=f"Evidence file is unreadable: {exc}",
            patterns_checked=_manual_smoke_pattern_ids(),
            next_steps=[
                "Fix local file permissions or path, then rerun the evidence check.",
            ],
        )

    violations: list[ManualSmokeEvidenceViolation] = []
    lines = text.splitlines()
    for line_number, line in enumerate(lines, start=1):
        violations.extend(_manual_smoke_line_violations(line, line_number))

    return ManualSmokeEvidenceCheckOutput(
        ok=not violations,
        path=str(path),
        violations=violations,
        violation_count=len(violations),
        patterns_checked=_manual_smoke_pattern_ids(),
        sensitive_patterns_found=bool(violations),
        scanned_lines=len(lines),
        next_steps=_manual_smoke_evidence_next_steps(not violations),
    )


def run_manual_smoke_template() -> ManualSmokeTemplateOutput:
    """Return a redaction-safe evidence template for manual/external smoke gates."""
    sections = _manual_smoke_template_sections()
    return ManualSmokeTemplateOutput(
        sections=sections,
        redaction_rules=[
            "Do not record KSeF tokens, certificate passwords, private keys, or OAuth tokens.",
            "Do not record real NIP values, customer data, invoice XML, UPO XML, or bearer tokens.",
            (
                "Record only pass/fail state, environment, dates, command names, and redacted "
                "references."
            ),
        ],
        template=_manual_smoke_template_markdown(sections),
        next_steps=[
            (
                "Redirect the markdown output to data/manual_smoke_evidence.md if you want a "
                "local private notes file."
            ),
            "Fill the template only after running the manual/external smoke gates.",
            "Run ksef-mcp-manual-smoke-evidence-check before sharing or committing notes.",
            "Keep the evidence file out of git; the data/ directory is ignored.",
        ],
    )


def run_claude_config_preview(
    *,
    settings: Settings,
    project_dir: Path,
    server_name: str = "ksef-mcp",
    uv_cache_dir: str | None = None,
) -> ClaudeConfigPreviewOutput:
    """Build a redacted Claude Desktop stdio config block without side effects."""
    settings = _settings_with_project_paths(settings, project_dir)
    config_check = run_local_config_check(settings)
    env_file_present = (project_dir / ".env").is_file()
    safe_config_check = _claude_config_safe_config_check(settings, config_check)
    extra_warnings = _claude_config_safety_warnings(settings, env_file_present)
    errors = _redact_sensitive_values(settings, config_check.errors)
    warnings = _redact_sensitive_values(settings, config_check.warnings) + extra_warnings
    env = {
        "UV_CACHE_DIR": uv_cache_dir or os.environ.get("UV_CACHE_DIR", "/tmp/uv-cache"),
        "MCP_TRANSPORT": "stdio",
        "KSEF_ENV": settings.ksef_env.value,
        "KSEF_ALLOW_PROD": "false",
        "KSEF_LEDGER_DB_PATH": str(settings.ksef_ledger_db_path),
        "SELLER_PROFILE_PATH": str(settings.seller_profile_path),
    }
    config = {
        "mcpServers": {
            server_name: {
                "command": "uv",
                "args": ["--directory", str(project_dir), "run", "ksef-mcp"],
                "env": env,
            }
        }
    }
    return ClaudeConfigPreviewOutput(
        ok=config_check.ok,
        error_code=None if config_check.ok else "invalid_configuration",
        server_name=server_name,
        project_dir=str(project_dir),
        env_file_path=str(project_dir / ".env"),
        config=config,
        env_file_present=env_file_present,
        dotenv_required_env=_claude_config_dotenv_required_env(settings),
        omitted_secret_env=_claude_config_omitted_secret_env(),
        omitted_sensitive_env=_claude_config_omitted_sensitive_env(),
        config_check=safe_config_check,
        strict_config_check=safe_config_check,
        errors=errors,
        warnings=warnings,
        next_steps=_claude_config_next_steps(config_check, env_file_present),
    )


async def run_first_draft_dry_run(
    *,
    settings: Settings,
    seed_path: Path,
) -> FirstDraftDryRunOutput:
    """Validate a first invoice seed locally, without KSeF network calls or real ledger writes."""
    config = run_local_config_check(settings, require_auth_material=False)
    if not config.ok:
        return FirstDraftDryRunOutput(
            ok=False,
            seed_path=str(seed_path),
            env=config.env,
            nip=config.nip,
            seller_profile_path=config.seller_profile_path,
            seller_profile_exists=settings.seller_profile_path.exists(),
            warnings=config.warnings,
            errors=config.errors,
            error_code="invalid_configuration",
            message="Local configuration is not ready for a first draft dry-run.",
            next_steps=[
                "Fix local NIP and seller_profile.yaml errors, then rerun "
                "ksef-mcp-first-draft-dry-run.",
                "This dry-run does not require KSEF_TOKEN, but TEST readiness does.",
            ],
        )

    try:
        raw_seed = json.loads(seed_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _first_draft_seed_error(
            settings,
            seed_path,
            "seed_file_not_found",
            f"Seed file not found: {seed_path}",
        )
    except OSError as exc:
        return _first_draft_seed_error(
            settings,
            seed_path,
            "seed_file_unreadable",
            f"Seed file is unreadable: {exc}",
        )
    except JSONDecodeError as exc:
        return _first_draft_seed_error(
            settings,
            seed_path,
            "invalid_seed_json",
            f"Seed file is not valid JSON: {exc}",
        )
    if not isinstance(raw_seed, dict):
        return _first_draft_seed_error(
            settings,
            seed_path,
            "invalid_seed",
            "Seed JSON root must be an object accepted by InvoiceDraftPatch.",
        )

    try:
        seed = InvoiceDraftPatch.model_validate(raw_seed)
    except ValidationError as exc:
        return _first_draft_seed_error(
            settings,
            seed_path,
            "invalid_seed_schema",
            "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors()
            ),
        )

    with tempfile.TemporaryDirectory(prefix="ksef-mcp-first-draft-") as tmpdir:
        storage = Storage(Path(tmpdir) / "dry_run.sqlite3")
        started = await ksef_start_invoice_draft(
            input=DraftStartInput(seed=seed),
            storage=storage,
            settings=settings,
        )
        validation = await ksef_validate_invoice_draft(
            input=DraftValidateInput(draft_id=started.draft_id),
            storage=storage,
        )

    ready = validation.ready_for_prepare and not validation.blocking_errors
    return FirstDraftDryRunOutput(
        ok=ready,
        seed_path=str(seed_path),
        env=settings.ksef_env.value,
        nip=normalize_nip(settings.ksef_nip),
        seller_profile_path=str(settings.seller_profile_path),
        seller_profile_exists=settings.seller_profile_path.exists(),
        draft_id=started.draft_id,
        status=started.status,
        missing_fields=validation.missing_fields,
        suggested_fields=started.suggested_fields,
        warnings=config.warnings + started.warnings,
        ready_for_prepare=validation.ready_for_prepare,
        ambiguities=validation.ambiguities,
        blocking_errors=[
            error.model_dump(mode="json") for error in validation.blocking_errors
        ],
        computed_preview=(
            validation.computed_preview.model_dump(mode="json")
            if validation.computed_preview is not None
            else None
        ),
        applied_defaults=_seller_profile_applied_defaults(settings.seller_profile_path),
        errors=[] if ready else ["Draft is not ready for prepare."],
        error_code=None if ready else "draft_not_ready",
        next_steps=_first_draft_next_steps(ready),
    )


async def run_test_submit_smoke(
    *,
    settings: Settings,
    storage: Storage,
    seed_path: Path,
    confirm_submit_to_ksef_test: bool = False,
    use_real_nip_ack: bool = False,
    gateway: KsefGateway | None = None,
) -> TestSubmitSmokeOutput:
    """Run the optional live TEST submit path behind explicit safety gates."""
    real_nip_ack_source = _real_nip_ack_source(settings, use_real_nip_ack)
    if not confirm_submit_to_ksef_test:
        return _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="submit_confirmation_required",
            message=(
                "Refusing TEST submit smoke without --confirm-submit-to-ksef-test. "
                "No draft, confirmation token, ledger write, or gateway call was made."
            ),
            real_nip_ack_source=real_nip_ack_source,
            next_steps=[
                "Run ksef-mcp-test-readiness-smoke first.",
                "Run ksef-mcp-first-draft-dry-run and review the preview.",
                (
                    "Rerun with --confirm-submit-to-ksef-test only when you intend "
                    "to submit to KSeF TEST."
                ),
            ],
        )

    if settings.ksef_env is not KsefEnvironment.TEST:
        return _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="test_environment_required",
            message="The TEST submit smoke only runs when KSEF_ENV=test.",
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            next_steps=[
                "Set KSEF_ENV=test for this smoke.",
                "Use the normal MCP write path only after reviewing production safeguards.",
            ],
        )

    if settings.real_nip_used_for_test and use_real_nip_ack:
        settings = settings.model_copy(update={"ksef_allow_real_nip_in_test": True})
    if settings.real_nip_used_for_test and not settings.ksef_allow_real_nip_in_test:
        return _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="real_nip_in_test_requires_ack",
            message=(
                "KSEF_TEST_NIP equals KSEF_NIP. Acknowledge that TEST data is not isolated "
                "before running a live TEST submit smoke."
            ),
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            next_steps=[
                "Prefer a synthetic KSEF_TEST_NIP when possible.",
                (
                    "If you intentionally use the real NIP in TEST, rerun with "
                    "--use-real-nip-ack or set KSEF_ALLOW_REAL_NIP_IN_TEST=true."
                ),
            ],
        )

    config = run_local_config_check(settings)
    if not config.ok:
        return _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="invalid_configuration",
            message="Local configuration is not ready for a live TEST submit smoke.",
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            warnings=config.warnings,
            errors=config.errors,
            next_steps=[
                "Fix local configuration errors, then rerun ksef-mcp-config-check.",
                "Run ksef-mcp-test-readiness-smoke before retrying the TEST submit smoke.",
            ],
        )

    readiness = storage.get_test_readiness()
    readiness_check = check_readiness_context(readiness, settings)
    if not readiness_check.ok:
        return _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="test_readiness_required"
            if readiness_check.errors == ["test_readiness_required"]
            else "test_readiness_context_mismatch",
            message=(
                "Persisted TEST readiness is missing or does not match the current NIP/auth/API "
                f"context. Errors: {readiness_check.errors}"
            ),
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            warnings=config.warnings,
            errors=readiness_check.errors,
            next_steps=[
                "Run ksef-mcp-test-readiness-smoke successfully for the current env.",
                "Retry the TEST submit smoke only after readiness is current.",
            ],
            readiness_ok=False,
            readiness_errors=readiness_check.errors,
        )

    try:
        raw_seed = json.loads(seed_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _test_submit_seed_error(
            settings,
            seed_path,
            "seed_file_not_found",
            f"Seed file not found: {seed_path}",
            real_nip_ack_source=real_nip_ack_source,
        )
    except OSError as exc:
        return _test_submit_seed_error(
            settings,
            seed_path,
            "seed_file_unreadable",
            f"Seed file is unreadable: {exc}",
            real_nip_ack_source=real_nip_ack_source,
        )
    except JSONDecodeError as exc:
        return _test_submit_seed_error(
            settings,
            seed_path,
            "invalid_seed_json",
            f"Seed file is not valid JSON: {exc}",
            real_nip_ack_source=real_nip_ack_source,
        )
    if not isinstance(raw_seed, dict):
        return _test_submit_seed_error(
            settings,
            seed_path,
            "invalid_seed",
            "Seed JSON root must be an object accepted by InvoiceDraftPatch.",
            real_nip_ack_source=real_nip_ack_source,
        )
    try:
        seed = InvoiceDraftPatch.model_validate(raw_seed)
    except ValidationError as exc:
        return _test_submit_seed_error(
            settings,
            seed_path,
            "invalid_seed_schema",
            "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors()
            ),
            real_nip_ack_source=real_nip_ack_source,
        )

    if seed.attachment is not None:
        return _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="attachment_seed_not_supported",
            message=(
                "The TEST submit smoke is limited to non-attachment first-invoice seeds; "
                "no draft, XML, or gateway call was made."
            ),
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            warnings=config.warnings,
            next_steps=[
                "Use the normal MCP draft/prepare path for attachment invoices.",
                "Run ksef_check_attachment_permission before preparing an attachment invoice.",
            ],
            readiness_ok=True,
            readiness_errors=[],
        )

    started = await ksef_start_invoice_draft(
        input=DraftStartInput(seed=seed),
        storage=storage,
        settings=settings,
    )
    validation = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=storage,
    )
    blocking_errors = [
        error.model_dump(mode="json") for error in validation.blocking_errors
    ]
    base = _test_submit_base(
        settings=settings,
        seed_path=seed_path,
        confirmation_received=True,
        real_nip_ack_source=real_nip_ack_source,
        warnings=config.warnings + started.warnings,
    )
    base.update(
        {
            "readiness_ok": True,
            "readiness_errors": [],
            "draft_created": True,
            "draft_id": started.draft_id,
            "status": started.status,
            "ready_for_prepare": validation.ready_for_prepare,
            "missing_fields": validation.missing_fields,
            "ambiguities": validation.ambiguities,
            "blocking_errors": blocking_errors,
        }
    )
    if not validation.ready_for_prepare or validation.blocking_errors:
        return TestSubmitSmokeOutput(
            **base,
            ok=False,
            error_code="draft_not_ready",
            message="Draft is not ready for prepare; no XML or submit call was made.",
            errors=["Draft is not ready for prepare."],
            next_steps=[
                "Patch every missing field or blocking error.",
                "Rerun ksef-mcp-first-draft-dry-run before retrying this TEST submit smoke.",
            ],
        )

    prepared = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=started.draft_id),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )
    if not prepared.ok or prepared.confirmation_token is None:
        return TestSubmitSmokeOutput(
            **base,
            ok=False,
            error_code=prepared.error_code or "prepare_failed",
            message=prepared.message or "Invoice prepare failed; no submit call was made.",
            prepare_ok=prepared.ok,
            prepare_error_code=prepared.error_code,
            prepare_preview=prepared.preview,
            confirmation_token_created=prepared.confirmation_token is not None,
            errors=[prepared.message or "Invoice prepare failed."],
            next_steps=[
                "Fix the prepare error before any TEST submit.",
                "Review blocking_errors and FA(3) validation output.",
            ],
        )

    submitted = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=prepared.confirmation_token),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )
    token_record = storage.get_confirmation_token(prepared.confirmation_token)
    idempotent_replay = (
        submitted.message == "Invoice was already submitted; returning ledger result."
    )
    confirmation_token_consumed = (
        token_record is not None and token_record.consumed_at is not None
    )
    return TestSubmitSmokeOutput(
        **base,
        ok=submitted.ok,
        error_code=None if submitted.ok else submitted.error_code or "submit_failed",
        message=submitted.message,
        prepare_ok=True,
        prepare_preview=prepared.preview,
        confirmation_token_created=True,
        confirmation_token_consumed=confirmation_token_consumed,
        submitted=submitted.ok,
        gateway_called=not idempotent_replay,
        idempotent_replay=idempotent_replay,
        submit_result=submitted.model_dump(mode="json"),
        errors=[] if submitted.ok else [submitted.message or "KSeF TEST submit failed."],
        next_steps=_test_submit_next_steps(submitted.ok),
    )


async def run_local_preflight(
    *,
    settings: Settings,
    seed_path: Path,
    command: str = sys.executable,
    args: Sequence[str] | None = None,
    cwd: Path | None = None,
) -> LocalPreflightOutput:
    """Run local-only preflight checks before manual desktop or live KSeF smokes."""
    config = run_local_config_check(settings)
    config_data = config.model_dump(mode="json")
    if not config.ok:
        return LocalPreflightOutput(
            ok=False,
            error_code="invalid_configuration",
            message="Local configuration is not ready for the local preflight.",
            seed_path=str(seed_path),
            env=settings.ksef_env.value,
            nip=normalize_nip(settings.ksef_nip),
            test_nip=normalize_nip(settings.test_nip),
            real_ledger_db_path=str(settings.ksef_ledger_db_path),
            stopped_after="config_check",
            config_check=config_data,
            errors=config.errors,
            warnings=config.warnings,
            next_steps=[
                "Fix local configuration errors, then rerun ksef-mcp-local-preflight.",
                "No stdio server, KSeF network, draft, or submit step was run.",
            ],
        )

    command_args = list(args or ["-c", "from ksef_mcp.server import main; main()"])
    stdio = await run_stdio_smoke(
        command=command,
        args=command_args,
        cwd=cwd or Path.cwd(),
    )
    stdio_data = stdio.model_dump(mode="json")
    if not stdio.ok:
        return LocalPreflightOutput(
            ok=False,
            error_code=stdio.error_code or "stdio_smoke_failed",
            message=stdio.message or "Stdio smoke failed.",
            seed_path=str(seed_path),
            env=settings.ksef_env.value,
            nip=normalize_nip(settings.ksef_nip),
            test_nip=normalize_nip(settings.test_nip),
            real_ledger_db_path=str(settings.ksef_ledger_db_path),
            configured_ledger_may_be_touched_by_stdio=True,
            stopped_after="stdio_smoke",
            config_check=config_data,
            stdio_smoke=stdio_data,
            errors=[stdio.message or "Stdio smoke failed."],
            warnings=config.warnings,
            next_steps=[
                "Fix stdio startup or MCP initialization before opening Claude Desktop.",
                "No first-draft dry-run, KSeF network, or submit step was run.",
            ],
        )

    dry_run = await run_first_draft_dry_run(settings=settings, seed_path=seed_path)
    dry_run_data = dry_run.model_dump(mode="json")
    if not dry_run.ok:
        return LocalPreflightOutput(
            ok=False,
            error_code=dry_run.error_code or "first_draft_dry_run_failed",
            message=dry_run.message or "First-draft dry-run failed.",
            seed_path=str(seed_path),
            env=settings.ksef_env.value,
            nip=normalize_nip(settings.ksef_nip),
            test_nip=normalize_nip(settings.test_nip),
            real_ledger_db_path=str(settings.ksef_ledger_db_path),
            configured_ledger_may_be_touched_by_stdio=True,
            stopped_after="first_draft_dry_run",
            config_check=config_data,
            stdio_smoke=stdio_data,
            first_draft_dry_run=dry_run_data,
            errors=dry_run.errors,
            warnings=config.warnings + dry_run.warnings,
            next_steps=[
                "Fix the first-draft seed or seller_profile.yaml defaults.",
                "Do not run live TEST readiness or submit smokes until the local preflight passes.",
            ],
        )

    return LocalPreflightOutput(
        ok=True,
        seed_path=str(seed_path),
        env=settings.ksef_env.value,
        nip=normalize_nip(settings.ksef_nip),
        test_nip=normalize_nip(settings.test_nip),
        real_ledger_db_path=str(settings.ksef_ledger_db_path),
        configured_ledger_may_be_touched_by_stdio=True,
        config_check=config_data,
        stdio_smoke=stdio_data,
        first_draft_dry_run=dry_run_data,
        warnings=config.warnings + dry_run.warnings,
        next_steps=[
            "Run ksef-mcp-test-readiness-smoke with real TEST credentials.",
            "Connect Claude Desktop using docs/CLAUDE_DESKTOP.md and call ksef_session_status.",
            "Use docs/MANUAL_SMOKE_RUNBOOK.md for the remaining manual gates.",
        ],
    )


def run_remote_preflight(*, settings: Settings) -> RemotePreflightOutput:
    """Validate remote HTTP/OAuth settings locally, without starting HTTP or using network."""
    config = run_local_config_check(settings)
    safe_config = _claude_config_safe_config_check(settings, config)
    warnings = _redact_sensitive_values(settings, config.warnings)
    http_errors = _redact_sensitive_values(settings, settings.http_transport_errors)
    remote_oauth_configured = (
        settings.mcp_transport is McpTransport.HTTP
        and not http_errors
        and bool(settings.oauth_required_scope_list)
    )
    ksef_auth_configured = _ksef_auth_material_configured(settings)
    base = _remote_preflight_base(
        settings=settings,
        config_check=safe_config,
        warnings=warnings,
        http_errors=http_errors,
        remote_oauth_configured=remote_oauth_configured,
        ksef_auth_configured=ksef_auth_configured,
    )

    if settings.mcp_transport is not McpTransport.HTTP:
        return RemotePreflightOutput(
            **base,
            ok=False,
            error_code="http_transport_required",
            message="Remote preflight requires MCP_TRANSPORT=http.",
            errors=["Set MCP_TRANSPORT=http before remote HTTP/OAuth preflight."],
            next_steps=[
                "Keep stdio for personal local use, or set MCP_TRANSPORT=http for remote mode.",
                "Configure MCP_PUBLIC_URL and OAuth issuer, audience, JWKS, and scopes.",
            ],
        )

    if settings.ksef_env is not KsefEnvironment.TEST or settings.prod_sends_enabled:
        return RemotePreflightOutput(
            **base,
            ok=False,
            error_code="test_environment_required",
            message="Remote preflight is TEST-first and refuses prod/prod-enabled settings.",
            errors=[
                "Set KSEF_ENV=test and keep KSEF_ALLOW_PROD=false before remote preflight.",
            ],
            next_steps=[
                "Prove the remote HTTP/OAuth path in TEST before any production review.",
                "Use KSEF_ALLOW_PROD=false for remote smoke evidence.",
            ],
        )

    if http_errors:
        return RemotePreflightOutput(
            **base,
            ok=False,
            error_code="invalid_http_transport_settings",
            message="Remote HTTP/OAuth settings are incomplete or unsafe.",
            errors=http_errors,
            next_steps=[
                "Configure MCP_PUBLIC_URL, OAUTH_ISSUER, OAUTH_AUDIENCE, and OAUTH_JWKS_URL.",
                "Use HTTPS public URLs except for local development.",
                "Rerun ksef-mcp-remote-preflight before hosting the MCP endpoint.",
            ],
        )

    if not settings.oauth_required_scope_list:
        return RemotePreflightOutput(
            **base,
            ok=False,
            error_code="oauth_scope_required",
            message="Remote HTTP/OAuth preflight requires at least one OAuth scope.",
            errors=["OAUTH_REQUIRED_SCOPES must contain at least one scope."],
            next_steps=[
                "Set OAUTH_REQUIRED_SCOPES=ksef.mcp or a provider-specific equivalent.",
                "Rerun ksef-mcp-remote-preflight before the live HTTP OAuth smoke.",
            ],
        )

    if not config.ok:
        return RemotePreflightOutput(
            **base,
            ok=False,
            error_code="invalid_configuration",
            message="Local KSeF configuration is not ready for remote preflight.",
            errors=_redact_sensitive_values(settings, config.errors),
            configuration_errors=_redact_sensitive_values(settings, config.errors),
            next_steps=[
                "Fix local KSeF configuration errors before hosting the remote MCP server.",
                "Rerun ksef-mcp-config-check for narrower local diagnostics.",
            ],
        )

    extra_warnings = _remote_preflight_safety_warnings(settings)
    return RemotePreflightOutput(
        **(base | {"warnings": warnings + extra_warnings}),
        ok=True,
        next_steps=[
            "This preflight used no network and did not start the MCP HTTP server.",
            "Deploy the server with the same HTTP/OAuth environment.",
            "Run the live HTTP OAuth smoke from docs/MANUAL_SMOKE_RUNBOOK.md.",
        ],
    )


async def run_stdio_smoke(
    *,
    command: str,
    args: Sequence[str],
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> StdioSmokeOutput:
    """Start the MCP over stdio and verify the first desktop-client handshake."""
    server = StdioServerParameters(
        command=command,
        args=list(args),
        env=dict(env or os.environ),
        cwd=cwd or Path.cwd(),
    )
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as child_stderr:
        try:
            async with stdio_client(
                server,
                errlog=child_stderr,
            ) as streams, ClientSession(*streams) as session:
                initialized = await session.initialize()
                tools = await session.list_tools()
                resources = await session.list_resources()
                prompts = await session.list_prompts()
                status = await session.call_tool("ksef_session_status")
        except Exception as exc:
            child_stderr.seek(0)
            return StdioSmokeOutput(
                ok=False,
                error_code="stdio_smoke_failed",
                message=str(exc),
                child_stderr=child_stderr.read().strip() or None,
                next_steps=[
                    "Fix the reported stdio startup or MCP initialization error.",
                    "Run ksef-mcp-test-readiness-smoke after stdio initializes.",
                    "Do not call ksef_prepare_invoice until TEST readiness reports ok=true.",
                ],
            )

    return StdioSmokeOutput(
        ok=True,
        server_name=initialized.serverInfo.name,
        tool_names=sorted(tool.name for tool in tools.tools),
        resource_uris=sorted(str(resource.uri) for resource in resources.resources),
        prompt_names=sorted(prompt.name for prompt in prompts.prompts),
        session_status=(
            dict(status.structuredContent) if status.structuredContent is not None else None
        ),
        next_steps=[
            "Stdio MCP initialization works with the current environment.",
            "Run ksef-mcp-test-readiness-smoke before preparing the first invoice.",
            "Use the same environment block in Claude Desktop or another stdio MCP client.",
        ],
    )


def config_check_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate local KSeF MCP configuration without network access."
    )
    parser.parse_args(argv)
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        error_output = _settings_error_output(exc)
        result = LocalConfigCheckOutput(
            ok=False,
            errors=error_output.configuration_errors,
            warnings=[],
            next_steps=_config_error_next_steps(error_output.missing_settings),
        )
        print(result.model_dump_json(indent=2))
        return 1

    result = run_local_config_check(settings)
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def config_check_main() -> None:
    raise SystemExit(config_check_cli(sys.argv[1:]))


def claude_config_preview_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Print a redacted Claude Desktop stdio config preview. This does not write files, "
            "start the MCP server, call KSeF, or include KSeF secrets in the JSON config block."
        )
    )
    parser.add_argument(
        "--project-dir",
        default=str(Path.cwd()),
        help="Project directory used by `uv --directory` and for the local .env file.",
    )
    parser.add_argument(
        "--server-name",
        default="ksef-mcp",
        help="Claude Desktop MCP server name to place under mcpServers.",
    )
    parser.add_argument(
        "--uv-cache-dir",
        default=None,
        help="Optional UV_CACHE_DIR value. Defaults to current env or /tmp/uv-cache.",
    )
    parsed = parser.parse_args(argv)
    project_dir = Path(parsed.project_dir)
    env_file = project_dir / ".env"

    try:
        settings = Settings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as exc:
        error_output = _settings_error_output(exc)
        result = ClaudeConfigPreviewOutput(
            ok=False,
            error_code="invalid_settings",
            config=None,
            env_file_path=str(env_file),
            env_file_present=env_file.is_file(),
            omitted_secret_env=_claude_config_omitted_secret_env(),
            omitted_sensitive_env=_claude_config_omitted_sensitive_env(),
            errors=error_output.configuration_errors,
            warnings=[],
            next_steps=_claude_config_settings_error_next_steps(
                error_output.missing_settings
            ),
        )
        print(result.model_dump_json(indent=2))
        return 1

    result = run_claude_config_preview(
        settings=settings,
        project_dir=project_dir,
        server_name=parsed.server_name,
        uv_cache_dir=parsed.uv_cache_dir,
    )
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def claude_config_preview_main() -> None:
    raise SystemExit(claude_config_preview_cli(sys.argv[1:]))


def manual_smoke_template_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Print a redaction-safe manual smoke evidence template. This does not load settings, "
            "write files, start the MCP server, or call KSeF."
        )
    )
    parser.add_argument(
        "--format",
        choices=["json", "markdown"],
        default="json",
        help="Output JSON metadata or only the markdown template.",
    )
    args = parser.parse_args(argv)
    result = run_manual_smoke_template()
    if args.format == "markdown":
        print(result.template)
    else:
        print(result.model_dump_json(indent=2))
    return 0


def manual_smoke_template_main() -> None:
    raise SystemExit(manual_smoke_template_cli(sys.argv[1:]))


def manual_smoke_evidence_check_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Scan manual smoke evidence notes for obvious unredacted secrets, identifiers, "
            "or raw XML. This does not load settings, write files, start the MCP server, "
            "or call KSeF."
        )
    )
    parser.add_argument(
        "--path",
        default="data/manual_smoke_evidence.md",
        help="Manual smoke evidence file to scan.",
    )
    args = parser.parse_args(argv)
    result = run_manual_smoke_evidence_check(Path(args.path))
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def manual_smoke_evidence_check_main() -> None:
    raise SystemExit(manual_smoke_evidence_check_cli(sys.argv[1:]))


def first_draft_dry_run_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Validate a first invoice seed locally using seller_profile.yaml defaults, "
            "without KSeF network calls or writes to the real ledger."
        )
    )
    parser.add_argument(
        "--seed",
        default="docs/examples/first_standard_invoice_seed.example.json",
        help="JSON InvoiceDraftPatch seed to validate.",
    )
    args = parser.parse_args(argv)

    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        error_output = _settings_error_output(exc)
        result = FirstDraftDryRunOutput(
            ok=False,
            error_code="invalid_configuration",
            errors=error_output.configuration_errors,
            warnings=[],
            next_steps=_first_draft_config_error_next_steps(error_output.missing_settings),
        )
        print(result.model_dump_json(indent=2))
        return 1

    result = asyncio.run(
        run_first_draft_dry_run(
            settings=settings,
            seed_path=Path(args.seed),
        )
    )
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def first_draft_dry_run_main() -> None:
    raise SystemExit(first_draft_dry_run_cli(sys.argv[1:]))


def test_submit_smoke_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Submit the first-invoice seed to KSeF TEST through the real guarded write path. "
            "This is a live TEST write and requires explicit confirmation."
        )
    )
    parser.add_argument(
        "--seed",
        default="docs/examples/first_standard_invoice_seed.example.json",
        help="JSON InvoiceDraftPatch seed to submit to KSeF TEST.",
    )
    parser.add_argument(
        "--confirm-submit-to-ksef-test",
        action="store_true",
        help="Required acknowledgement that this command submits an invoice to KSeF TEST.",
    )
    parser.add_argument(
        "--use-real-nip-ack",
        action="store_true",
        help=(
            "Acknowledge that KSEF_TEST_NIP equals KSEF_NIP and TEST data is not isolated."
        ),
    )
    args = parser.parse_args(argv)
    seed_path = Path(args.seed)

    if not args.confirm_submit_to_ksef_test:
        result = TestSubmitSmokeOutput(
            ok=False,
            error_code="submit_confirmation_required",
            message=(
                "Refusing TEST submit smoke without --confirm-submit-to-ksef-test. "
                "No draft, confirmation token, ledger write, or gateway call was made."
            ),
            seed_path=str(seed_path),
            next_steps=[
                "Run ksef-mcp-test-readiness-smoke first.",
                "Run ksef-mcp-first-draft-dry-run and review the preview.",
                (
                    "Rerun with --confirm-submit-to-ksef-test only when you intend "
                    "to submit to KSeF TEST."
                ),
            ],
        )
        print(result.model_dump_json(indent=2))
        return 1

    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        error_output = _settings_error_output(exc)
        result = TestSubmitSmokeOutput(
            ok=False,
            error_code="invalid_configuration",
            errors=error_output.configuration_errors,
            seed_path=str(seed_path),
            confirmation_received=True,
            next_steps=_test_submit_config_error_next_steps(error_output.missing_settings),
        )
        print(result.model_dump_json(indent=2))
        return 1

    real_nip_ack_source = _real_nip_ack_source(settings, args.use_real_nip_ack)
    if settings.real_nip_used_for_test and args.use_real_nip_ack:
        settings = settings.model_copy(update={"ksef_allow_real_nip_in_test": True})
    if settings.ksef_env is not KsefEnvironment.TEST:
        result = _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="test_environment_required",
            message="The TEST submit smoke only runs when KSEF_ENV=test.",
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            next_steps=[
                "Set KSEF_ENV=test for this smoke.",
                "Use the normal MCP write path only after reviewing production safeguards.",
            ],
        )
        print(result.model_dump_json(indent=2))
        return 1
    if settings.real_nip_used_for_test and not settings.ksef_allow_real_nip_in_test:
        result = _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="real_nip_in_test_requires_ack",
            message=(
                "KSEF_TEST_NIP equals KSEF_NIP. Acknowledge that TEST data is not isolated "
                "before running a live TEST submit smoke."
            ),
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            next_steps=[
                "Prefer a synthetic KSEF_TEST_NIP when possible.",
                (
                    "If you intentionally use the real NIP in TEST, rerun with "
                    "--use-real-nip-ack or set KSEF_ALLOW_REAL_NIP_IN_TEST=true."
                ),
            ],
        )
        print(result.model_dump_json(indent=2))
        return 1
    config = run_local_config_check(settings)
    if not config.ok:
        result = _test_submit_error(
            settings=settings,
            seed_path=seed_path,
            error_code="invalid_configuration",
            message="Local configuration is not ready for a live TEST submit smoke.",
            confirmation_received=True,
            real_nip_ack_source=real_nip_ack_source,
            warnings=config.warnings,
            errors=config.errors,
            next_steps=[
                "Fix local configuration errors, then rerun ksef-mcp-config-check.",
                "Run ksef-mcp-test-readiness-smoke before retrying the TEST submit smoke.",
            ],
        )
        print(result.model_dump_json(indent=2))
        return 1

    storage = Storage(settings.ksef_ledger_db_path)
    result = asyncio.run(
        run_test_submit_smoke(
            settings=settings,
            storage=storage,
            seed_path=seed_path,
            confirm_submit_to_ksef_test=True,
            use_real_nip_ack=args.use_real_nip_ack,
        )
    )
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def test_submit_smoke_main() -> None:
    raise SystemExit(test_submit_smoke_cli(sys.argv[1:]))


def local_preflight_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run local-only KSeF MCP preflight: strict config check, stdio MCP handshake, "
            "and first-draft dry-run. Does not call KSeF or submit invoices."
        )
    )
    parser.add_argument(
        "--seed",
        default="docs/examples/first_standard_invoice_seed.example.json",
        help="JSON InvoiceDraftPatch seed to validate in the first-draft dry-run.",
    )
    parser.add_argument(
        "--command",
        default=sys.executable,
        help="Command used for the stdio smoke. Defaults to the current Python executable.",
    )
    parser.add_argument(
        "--arg",
        action="append",
        dest="args",
        help=(
            "Argument for the stdio server command. Repeat for multiple args. "
            "Defaults to starting ksef_mcp.server.main in-process."
        ),
    )
    parser.add_argument(
        "--cwd",
        default=str(Path.cwd()),
        help="Working directory for the stdio server process.",
    )
    parsed = parser.parse_args(argv)
    seed_path = Path(parsed.seed)

    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        error_output = _settings_error_output(exc)
        result = LocalPreflightOutput(
            ok=False,
            error_code="invalid_settings",
            message="Settings could not be loaded for local preflight.",
            seed_path=str(seed_path),
            stopped_after="settings",
            errors=error_output.configuration_errors,
            next_steps=_local_preflight_settings_error_next_steps(
                error_output.missing_settings
            ),
        )
        print(result.model_dump_json(indent=2))
        return 1

    result = asyncio.run(
        run_local_preflight(
            settings=settings,
            seed_path=seed_path,
            command=parsed.command,
            args=parsed.args,
            cwd=Path(parsed.cwd),
        )
    )
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def local_preflight_main() -> None:
    raise SystemExit(local_preflight_cli(sys.argv[1:]))


def remote_preflight_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Validate remote Streamable HTTP/OAuth configuration locally. This does not "
            "start the MCP HTTP server, fetch JWKS, call OAuth, call KSeF, or write files."
        )
    )
    parser.parse_args(argv)

    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        error_output = _settings_error_output(exc)
        result = RemotePreflightOutput(
            ok=False,
            error_code="invalid_settings",
            message="Settings could not be loaded for remote preflight.",
            configuration_errors=error_output.configuration_errors,
            errors=error_output.configuration_errors,
            next_steps=_remote_preflight_settings_error_next_steps(
                error_output.missing_settings
            ),
        )
        print(result.model_dump_json(indent=2))
        return 1

    result = run_remote_preflight(settings=settings)
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def remote_preflight_main() -> None:
    raise SystemExit(remote_preflight_cli(sys.argv[1:]))


def readiness_smoke_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Authenticate to KSeF TEST and persist MCP TEST readiness before preparing "
            "the first invoice."
        )
    )
    parser.add_argument(
        "--use-real-nip-ack",
        action="store_true",
        help=(
            "Acknowledge that KSEF_TEST_NIP equals KSEF_NIP and TEST data is not isolated."
        ),
    )
    args = parser.parse_args(argv)

    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        print(_settings_error_output(exc).model_dump_json(indent=2))
        return 1

    storage = Storage(settings.ksef_ledger_db_path)
    result = asyncio.run(
        run_test_readiness_smoke(
            settings=settings,
            storage=storage,
            use_real_nip_ack=args.use_real_nip_ack,
        )
    )
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def test_readiness_smoke_main() -> None:
    raise SystemExit(readiness_smoke_cli(sys.argv[1:]))


def stdio_smoke_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Start KSeF MCP over stdio and verify the desktop-client handshake."
    )
    parser.add_argument(
        "--command",
        default=sys.executable,
        help="Command used to start the MCP server. Defaults to the current Python executable.",
    )
    parser.add_argument(
        "--arg",
        action="append",
        dest="args",
        help=(
            "Argument for the server command. Repeat for multiple args. Defaults to starting "
            "ksef_mcp.server.main in-process."
        ),
    )
    parser.add_argument(
        "--cwd",
        default=str(Path.cwd()),
        help="Working directory for the stdio server process.",
    )
    parsed = parser.parse_args(argv)
    command_args = parsed.args or ["-c", "from ksef_mcp.server import main; main()"]
    result = asyncio.run(
        run_stdio_smoke(
            command=parsed.command,
            args=command_args,
            cwd=Path(parsed.cwd),
        )
    )
    print(result.model_dump_json(indent=2))
    return 0 if result.ok else 1


def stdio_smoke_main() -> None:
    raise SystemExit(stdio_smoke_cli(sys.argv[1:]))


def _next_steps(
    connection: KsefTestConnectionOutput,
    status_after: SessionStatusOutput,
) -> list[str]:
    if connection.ok and status_after.test_ready:
        return [
            "TEST readiness is current for this NIP/auth/API context.",
            "You can now start or validate a draft before ksef_prepare_invoice.",
            "Review prepared XML and confirmation token before any explicit TEST submit.",
        ]
    if connection.error_code == "real_nip_in_test_requires_ack":
        return [
            "Prefer a synthetic KSEF_TEST_NIP when possible.",
            (
                "If you intentionally use the real NIP in TEST, rerun with "
                "--use-real-nip-ack or set KSEF_ALLOW_REAL_NIP_IN_TEST=true."
            ),
        ]
    if connection.error_code in {"missing_ksef_token", "missing_ksef_certificate"}:
        return [
            "Configure the selected TEST authentication material.",
            (
                "Token mode requires KSEF_TOKEN; certificate mode uses KSEF_CERT_PATH "
                "or TEST generated certificate mode."
            ),
        ]
    return [
        "Fix the reported TEST connection error.",
        "Do not call ksef_prepare_invoice until this smoke reports ok=true.",
    ]


def _settings_error_output(exc: ValidationError) -> TestReadinessSmokeConfigErrorOutput:
    missing_settings = sorted(
        {
            _env_name_from_error_location(error["loc"])
            for error in exc.errors()
            if error["type"] == "missing" and error.get("loc")
        }
    )
    configuration_errors = [
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    ]
    return TestReadinessSmokeConfigErrorOutput(
        missing_settings=missing_settings,
        configuration_errors=configuration_errors,
        next_steps=_settings_error_next_steps(missing_settings),
    )


def _settings_error_next_steps(missing_settings: list[str]) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing} before running the TEST readiness smoke.",
            "Keep KSEF_ENV=test and KSEF_ALLOW_PROD=false for the first invoice flow.",
            "Do not call ksef_prepare_invoice until this smoke reports ok=true.",
        ]
    return [
        "Fix the reported configuration errors before running the TEST readiness smoke.",
        "Do not call ksef_prepare_invoice until this smoke reports ok=true.",
    ]


def _first_draft_config_error_next_steps(missing_settings: list[str]) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing}, then rerun ksef-mcp-first-draft-dry-run.",
            "Copy seller_profile.example.yaml to seller_profile.yaml and replace placeholders.",
            "This dry-run does not require KSEF_TOKEN; TEST readiness still does.",
        ]
    return [
        "Fix the reported configuration errors, then rerun ksef-mcp-first-draft-dry-run.",
        "Run ksef-mcp-config-check before connecting the server to Claude Desktop.",
    ]


def _first_draft_seed_error(
    settings: Settings,
    seed_path: Path,
    error_code: str,
    message: str,
) -> FirstDraftDryRunOutput:
    return FirstDraftDryRunOutput(
        ok=False,
        error_code=error_code,
        message=message,
        seed_path=str(seed_path),
        env=settings.ksef_env.value,
        nip=normalize_nip(settings.ksef_nip),
        seller_profile_path=str(settings.seller_profile_path),
        seller_profile_exists=settings.seller_profile_path.exists(),
        errors=[message],
        applied_defaults=_seller_profile_applied_defaults(settings.seller_profile_path),
        next_steps=[
            "Fix the seed JSON, then rerun ksef-mcp-first-draft-dry-run.",
            "Use docs/examples/first_standard_invoice_seed.example.json as the minimal shape.",
        ],
    )


def _first_draft_next_steps(ready: bool) -> list[str]:
    if ready:
        return [
            "This was a local dry-run with no KSeF network calls and no real ledger writes.",
            "Run ksef-mcp-test-readiness-smoke before preparing or submitting any invoice.",
            "Use the same seed with ksef_start_invoice_draft inside the MCP client.",
        ]
    return [
        "Patch every missing field or blocking error, then rerun the dry-run.",
        "Do not call ksef_prepare_invoice until ready_for_prepare=true.",
    ]


def _test_submit_config_error_next_steps(missing_settings: list[str]) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing}, then rerun ksef-mcp-test-submit-smoke.",
            "Run ksef-mcp-config-check before any live TEST submit smoke.",
        ]
    return [
        "Fix the reported configuration errors, then rerun ksef-mcp-test-submit-smoke.",
        "Run ksef-mcp-test-readiness-smoke before retrying the TEST submit smoke.",
    ]


def _local_preflight_settings_error_next_steps(missing_settings: list[str]) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing}, then rerun ksef-mcp-local-preflight.",
            "Copy .env.example to .env and replace every REPLACE_WITH placeholder.",
        ]
    return [
        "Fix the reported settings errors, then rerun ksef-mcp-local-preflight.",
        "Run ksef-mcp-config-check for narrower configuration diagnostics.",
    ]


def _remote_preflight_settings_error_next_steps(
    missing_settings: list[str],
) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing}, then rerun ksef-mcp-remote-preflight.",
            "Keep KSEF_ENV=test and KSEF_ALLOW_PROD=false for remote smoke setup.",
        ]
    return [
        "Fix the reported settings errors, then rerun ksef-mcp-remote-preflight.",
        "Run ksef-mcp-config-check for narrower local diagnostics.",
    ]


def _remote_preflight_base(
    *,
    settings: Settings,
    config_check: dict[str, Any],
    warnings: list[str],
    http_errors: list[str],
    remote_oauth_configured: bool,
    ksef_auth_configured: bool,
) -> dict[str, Any]:
    configuration_errors = list(config_check.get("errors", [])) + http_errors
    return {
        "transport": settings.mcp_transport.value,
        "env": settings.ksef_env.value,
        "prod_sends_enabled": settings.prod_sends_enabled,
        "auth_configured": ksef_auth_configured,
        "ksef_auth_configured": ksef_auth_configured,
        "remote_oauth_configured": remote_oauth_configured,
        "public_url": settings.mcp_public_url,
        "oauth_issuer": settings.oauth_issuer,
        "oauth_audience": settings.oauth_audience,
        "oauth_jwks_url": settings.oauth_jwks_url,
        "oauth_required_scopes": settings.oauth_required_scope_list,
        "http_transport_errors": http_errors,
        "configuration_errors": configuration_errors,
        "local_config_check": config_check,
        "warnings": warnings,
    }


def _ksef_auth_material_configured(settings: Settings) -> bool:
    if settings.ksef_auth_mode is AuthMode.TOKEN:
        return bool(settings.ksef_token)
    if settings.ksef_env is KsefEnvironment.TEST and settings.ksef_cert_path is None:
        return True
    return settings.ksef_cert_path is not None and settings.ksef_cert_path.exists()


def _remote_preflight_safety_warnings(settings: Settings) -> list[str]:
    warnings: list[str] = []
    public_url = settings.mcp_public_url
    if public_url and _is_local_or_private_url(public_url):
        warnings.append(
            "MCP_PUBLIC_URL is local or private; a cloud MCP client needs a public HTTPS URL."
        )
    if (
        settings.mcp_public_url
        and settings.oauth_audience
        and settings.oauth_audience != settings.mcp_public_url
    ):
        warnings.append(
            "OAUTH_AUDIENCE differs from MCP_PUBLIC_URL; verify this matches the provider API "
            "identifier."
        )
    return warnings


def _is_local_or_private_url(url: str) -> bool:
    parsed = urlparse(url)
    hostname = parsed.hostname
    if hostname is None:
        return False
    if hostname in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return hostname.endswith(".local")
    return address.is_private or address.is_loopback


def _claude_config_settings_error_next_steps(missing_settings: list[str]) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing} in the project .env file, then rerun "
            "ksef-mcp-claude-config-preview.",
            "Do not paste real KSeF tokens or NIPs into Claude Desktop config; keep them in .env.",
        ]
    return [
        "Fix the reported settings errors, then rerun ksef-mcp-claude-config-preview.",
        "Run ksef-mcp-config-check for narrower configuration diagnostics.",
    ]


def _claude_config_dotenv_required_env(settings: Settings) -> list[str]:
    required = [
        "KSEF_NIP",
        "KSEF_TEST_NIP",
        "KSEF_ALLOW_REAL_NIP_IN_TEST",
        "KSEF_AUTH_MODE",
    ]
    if settings.ksef_auth_mode is AuthMode.TOKEN:
        required.append("KSEF_TOKEN")
    else:
        required.extend(["KSEF_CERT_PATH", "KSEF_CERT_PASSWORD"])
    return required


def _claude_config_omitted_secret_env() -> list[str]:
    return [
        "KSEF_TOKEN",
        "KSEF_CERT_PASSWORD",
        "GUS_REGON_API_KEY",
    ]


def _claude_config_omitted_sensitive_env() -> list[str]:
    return [
        "KSEF_NIP",
        "KSEF_TEST_NIP",
    ]


def _manual_smoke_template_sections() -> list[str]:
    return [
        "Claude Desktop stdio smoke",
        "Live TEST readiness smoke",
        "Optional live TEST invoice send smoke",
        "Live HTTP OAuth smoke",
        "Future FA(3) branch evaluation",
    ]


def _manual_smoke_line_violations(
    line: str,
    line_number: int,
) -> list[ManualSmokeEvidenceViolation]:
    findings: list[ManualSmokeEvidenceViolation] = []
    for pattern_id, pattern, message in _manual_smoke_text_patterns():
        if pattern.search(line):
            findings.append(
                ManualSmokeEvidenceViolation(
                    pattern_id=pattern_id,
                    line=line_number,
                    message=message,
                    excerpt=_redact_manual_smoke_excerpt(line),
                )
            )
    for match in re.finditer(r"\b\d{10}\b", line):
        candidate = match.group(0)
        if is_valid_nip(candidate):
            findings.append(
                ManualSmokeEvidenceViolation(
                    pattern_id="possible_polish_nip",
                    line=line_number,
                    message="Line contains a valid-looking Polish NIP; use <redacted-nip>.",
                    excerpt=_redact_manual_smoke_excerpt(line),
                )
            )
            break
    if not any(finding.pattern_id == "possible_polish_nip" for finding in findings):
        for match in re.finditer(r"\b(?:\d[\s-]?){10}\b", line):
            candidate = re.sub(r"\D", "", match.group(0))
            if len(candidate) == 10 and is_valid_nip(candidate):
                findings.append(
                    ManualSmokeEvidenceViolation(
                        pattern_id="possible_polish_nip",
                        line=line_number,
                        message="Line contains a valid-looking Polish NIP; use <redacted-nip>.",
                        excerpt=_redact_manual_smoke_excerpt(line),
                    )
                )
                break
    return findings


def _manual_smoke_text_patterns() -> list[tuple[str, re.Pattern[str], str]]:
    flags = re.IGNORECASE
    return [
        (
            "secret_env_assignment",
            re.compile(r"\b(KSEF_TOKEN|KSEF_CERT_PASSWORD|GUS_REGON_API_KEY)\s*=", flags),
            "Line appears to contain a secret environment assignment.",
        ),
        (
            "generic_sensitive_assignment",
            re.compile(
                r"\b(?:[A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY)|access_token|"
                r"refresh_token|id_token)\b\s*[:=]\s*['\"]?[^\s'\"]+",
                flags,
            ),
            "Line appears to contain a sensitive key or token assignment.",
        ),
        (
            "jwt_like_token",
            re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"),
            "Line appears to contain a JWT-like token value.",
        ),
        (
            "bearer_token",
            re.compile(
                r"\bBearer\s+(?!(?:token\s+redacted|redacted)\b)[A-Za-z0-9._~+/=-]+",
                flags,
            ),
            "Line appears to contain an OAuth bearer token.",
        ),
        (
            "private_key_material",
            re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", flags),
            "Line appears to contain private key material.",
        ),
        (
            "certificate_material",
            re.compile(r"-----BEGIN CERTIFICATE-----", flags),
            "Line appears to contain certificate material.",
        ),
        (
            "raw_fa_xml",
            re.compile(r"<\s*(Faktura|Fa)\b", flags),
            "Line appears to contain raw invoice XML.",
        ),
        (
            "raw_upo_xml",
            re.compile(r"<\s*UPO\b", flags),
            "Line appears to contain raw UPO XML.",
        ),
        (
            "raw_smoke_json_key",
            re.compile(
                r'"(?:submit_result|computed_preview|upo_xml|invoice_xml|child_stderr)"\s*:',
                flags,
            ),
            "Line appears to contain raw smoke JSON output; summarize booleans/statuses instead.",
        ),
        (
            "confirmation_token_value",
            re.compile(
                r'["\']?confirmation_token["\']?\s*[:=]\s*["\']?(?!<redacted>)[A-Za-z0-9._~+/=-]{8,}',
                flags,
            ),
            "Line appears to contain a raw confirmation token value.",
        ),
        (
            "raw_reference_value",
            re.compile(
                r"['\"]?\b(?:ksef_reference_number|session_reference|upo_reference(?:_number)?|"
                r"invoice_reference_number)\b['\"]?\s*[:=]\s*['\"]?(?!<redacted)[A-Za-z0-9][A-Za-z0-9._/-]{3,}",
                flags,
            ),
            "Line appears to contain a raw KSeF/session/UPO reference value.",
        ),
    ]


def _manual_smoke_pattern_ids() -> list[str]:
    return [pattern_id for pattern_id, _, _ in _manual_smoke_text_patterns()] + [
        "possible_polish_nip"
    ]


def _redact_manual_smoke_excerpt(line: str) -> str:
    redacted = line.strip()
    redacted = re.sub(
        r"\b(KSEF_TOKEN|KSEF_CERT_PASSWORD|GUS_REGON_API_KEY)\s*=\s*\S+",
        r"\1=<redacted>",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        r"\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY)|access_token|refresh_token|"
        r"id_token)\b\s*[:=]\s*['\"]?[^\s'\"]+",
        r"\1=<redacted>",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        r"\bBearer\s+[A-Za-z0-9._~+/=-]+",
        "Bearer <redacted>",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b",
        "<redacted-jwt>",
        redacted,
    )
    redacted = _redact_nip_like_values(redacted)
    redacted = re.sub(r"<\s*(Faktura|Fa)\b[^>]*>.*", r"<\1>...redacted...</\1>", redacted)
    redacted = re.sub(r"<\s*UPO\b[^>]*>.*", "<UPO>...redacted...</UPO>", redacted)
    redacted = re.sub(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        "-----BEGIN <redacted private key>-----",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        r"-----BEGIN CERTIFICATE-----",
        "-----BEGIN <redacted certificate>-----",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        r'(["\']?confirmation_token["\']?\s*[:=]\s*)["\']?[A-Za-z0-9._~+/=-]{8,}',
        r"\1<redacted-confirmation-token>",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        r"(['\"]?\b(?:ksef_reference_number|session_reference|upo_reference(?:_number)?|"
        r"invoice_reference_number)\b['\"]?\s*[:=]\s*['\"]?)[A-Za-z0-9][A-Za-z0-9._/-]{3,}",
        r"\1<redacted-reference>",
        redacted,
        flags=re.IGNORECASE,
    )
    return redacted[:200]


def _redact_nip_like_values(value: str) -> str:
    def replace_if_nip(match: re.Match[str]) -> str:
        candidate = re.sub(r"\D", "", match.group(0))
        if len(candidate) == 10 and is_valid_nip(candidate):
            return "<redacted-nip>"
        return match.group(0)

    return re.sub(r"\b(?:\d[\s-]?){10}\b", replace_if_nip, value)


def _manual_smoke_evidence_next_steps(ok: bool) -> list[str]:
    if ok:
        return [
            "Manual evidence notes look free of the known high-risk patterns.",
            "Still review notes manually before sharing; this checker is conservative.",
        ]
    return [
        "Replace flagged values with redaction placeholders before sharing or committing notes.",
        "Do not paste raw smoke JSON; copy only summarized booleans/statuses from the runbook.",
        "Rerun ksef-mcp-manual-smoke-evidence-check after redaction.",
    ]


def _manual_smoke_template_markdown(sections: Sequence[str]) -> str:
    lines = [
        "# Manual Smoke Evidence",
        "",
        "Generated from `ksef-mcp-manual-smoke-template`.",
        "",
        "Safety flags: `writes_files=false`, `network_used=false`, `ksef_touched=false`, "
        "`secrets_included=false`.",
        "",
        "Redaction rules:",
        "- Do not record KSeF authorization material, certificate material, private keys, "
        "OAuth bearer token values, real NIPs, customer data, invoice XML, or UPO XML.",
        "- Record only pass/fail state, dates, environment names, command names, and redacted "
        "reference numbers.",
        "- Use placeholders such as `<redacted-nip>`, `<redacted-ksef-reference>`, and "
        "`OAuth bearer token redacted`.",
        "",
    ]
    for section in sections:
        lines.extend(
            [
                f"## {section}",
                "",
                "- Date: YYYY-MM-DD",
                "- Operator: local user",
                "- Environment: TEST/DEMO/PROD",
                "- Result: pending/pass/fail",
                "- Commands run:",
            ]
        )
        lines.extend(_manual_smoke_template_commands(section))
        lines.extend(
            [
                "- Required evidence:",
            ]
        )
        lines.extend(_manual_smoke_template_evidence(section))
        lines.extend(
            [
                "- Redacted references captured: none",
                "- Notes: none",
                "",
            ]
        )
    return "\n".join(lines)


def _manual_smoke_template_commands(section: str) -> list[str]:
    if section == "Claude Desktop stdio smoke":
        return [
            "  - `cp seller_profile.example.yaml seller_profile.yaml`",
            "  - Edit `seller_profile.yaml` and replace every `REPLACE_WITH_*` placeholder.",
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-claude-config-preview`",
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-local-preflight --seed "
            "docs/examples/first_standard_invoice_seed.example.json`",
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-stdio-smoke --command uv "
            "--arg=--directory --arg /home/oleg/projects/personal_projects/ksef_mcp --arg run "
            "--arg ksef-mcp`",
            "  - Claude Desktop: call `ksef_session_status`",
        ]
    if section == "Live TEST readiness smoke":
        return [
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-readiness-smoke`",
        ]
    if section == "Optional live TEST invoice send smoke":
        return [
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-first-draft-dry-run --seed "
            "docs/examples/first_standard_invoice_seed.example.json`",
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-submit-smoke --seed "
            "docs/examples/first_standard_invoice_seed.example.json "
            "--confirm-submit-to-ksef-test`",
        ]
    if section == "Live HTTP OAuth smoke":
        return [
            "  - `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-remote-preflight`",
            "  - Hosted MCP endpoint check with OAuth bearer token redacted",
            "  - Remote MCP client call: `ksef_session_status`",
            "  - Remote MCP client call: `ksef_test_connection_check`",
        ]
    return [
        "  - Branch-specific draft validation and XSD-valid tests",
    ]


def _manual_smoke_template_evidence(section: str) -> list[str]:
    if section == "Claude Desktop stdio smoke":
        return [
            "  - Seller profile placeholders replaced before preflight",
            "  - Config preview: `ok=true`, `secrets_included=false`, `writes_files=false`",
            "  - Local preflight: `ok=true`, `network_used=false`, `ksef_touched=false`",
            "  - Stdio smoke: `server_name=ksef-mcp` and expected write tools listed",
            "  - Claude Desktop response: `env=test`, production sends disabled",
        ]
    if section == "Live TEST readiness smoke":
        return [
            "  - `test_connection.ok=true`",
            "  - `test_connection.authenticated=true`",
            "  - `session_status_after.test_ready=true`",
            "  - `session_status_after.prod_sends_enabled=false`",
        ]
    if section == "Optional live TEST invoice send smoke":
        return [
            "  - Dry-run: `ready_for_prepare=true`, `missing_fields=[]`, `blocking_errors=[]`",
            "  - Submit smoke: `readiness_ok=true`, `prepare_ok=true`, `submitted=true`",
            "  - Confirmation token consumed and references recorded only as redacted values",
        ]
    if section == "Live HTTP OAuth smoke":
        return [
            "  - Remote preflight: `ok=true`, `server_started=false`, `network_used=false`",
            "  - Public HTTPS endpoint reachable",
            "  - OAuth issuer/audience/scope accepted; OAuth bearer token redacted",
            "  - Remote `ksef_session_status` does not expose secrets",
        ]
    return [
        "  - Draft validation pushes back for every required fact",
        "  - Deterministic XML builder output",
        "  - XSD-valid positive tests and at least one negative refusal test",
    ]


def _settings_with_project_paths(settings: Settings, project_dir: Path) -> Settings:
    updates: dict[str, Path] = {}
    if not settings.ksef_ledger_db_path.is_absolute():
        updates["ksef_ledger_db_path"] = project_dir / settings.ksef_ledger_db_path
    if not settings.seller_profile_path.is_absolute():
        updates["seller_profile_path"] = project_dir / settings.seller_profile_path
    if settings.ksef_cert_path is not None and not settings.ksef_cert_path.is_absolute():
        updates["ksef_cert_path"] = project_dir / settings.ksef_cert_path
    if not updates:
        return settings
    return settings.model_copy(update=updates)


def _claude_config_safe_config_check(
    settings: Settings,
    config_check: LocalConfigCheckOutput,
) -> dict[str, Any]:
    return {
        "ok": config_check.ok,
        "env": config_check.env,
        "auth_mode": config_check.auth_mode,
        "seller_profile_path": config_check.seller_profile_path,
        "errors": _redact_sensitive_values(settings, config_check.errors),
        "warnings": _redact_sensitive_values(settings, config_check.warnings),
        "next_steps": config_check.next_steps,
    }


def _claude_config_safety_warnings(
    settings: Settings,
    env_file_present: bool,
) -> list[str]:
    warnings: list[str] = []
    if not env_file_present:
        warnings.append(
            "Project .env file is missing; Claude Desktop will not receive omitted values."
        )
    if settings.ksef_env is not KsefEnvironment.TEST:
        warnings.append("KSEF_ENV is not test; keep TEST until the first invoice flow is proven.")
    if settings.ksef_allow_prod:
        warnings.append(
            "Preview forces KSEF_ALLOW_PROD=false even though current settings allow PROD."
        )
    return warnings


def _redact_sensitive_values(settings: Settings, values: Sequence[str]) -> list[str]:
    replacements = {
        normalize_nip(settings.ksef_nip),
        normalize_nip(settings.test_nip),
    }
    redacted: list[str] = []
    for value in values:
        safe_value = value
        for replacement in replacements:
            if replacement:
                safe_value = safe_value.replace(replacement, "<redacted-nip>")
        redacted.append(safe_value)
    return redacted


def _claude_config_next_steps(
    config_check: LocalConfigCheckOutput,
    env_file_present: bool,
) -> list[str]:
    if not config_check.ok:
        return [
            "Fix local configuration errors before pasting the config into Claude Desktop.",
            "Keep KSeF secrets and NIP values in the project .env file, not in the config block.",
        ]
    if not env_file_present:
        return [
            "Create the project .env file before launching Claude Desktop.",
            "Paste the redacted config into claude_desktop_config.json after .env is ready.",
            "Run ksef-mcp-local-preflight before the manual Claude Desktop smoke.",
        ]
    return [
        "Paste config.mcpServers into claude_desktop_config.json.",
        "Run ksef-mcp-local-preflight before restarting Claude Desktop.",
        "After restart, call ksef_session_status from Claude Desktop.",
    ]


def _test_submit_base(
    *,
    settings: Settings,
    seed_path: Path,
    confirmation_received: bool = False,
    real_nip_ack_source: str | None = None,
    readiness_ok: bool | None = None,
    readiness_errors: list[str] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "seed_path": str(seed_path),
        "env": settings.ksef_env.value,
        "nip": normalize_nip(settings.ksef_nip),
        "test_nip": normalize_nip(settings.test_nip),
        "seller_profile_path": str(settings.seller_profile_path),
        "ledger_db_path": str(settings.ksef_ledger_db_path),
        "confirmation_received": confirmation_received,
        "real_nip_ack_source": real_nip_ack_source
        or _real_nip_ack_source(settings, use_real_nip_ack=False),
        "readiness_ok": readiness_ok,
        "readiness_errors": readiness_errors or [],
        "warnings": warnings or [],
    }


def _test_submit_error(
    *,
    settings: Settings,
    seed_path: Path,
    error_code: str,
    message: str,
    confirmation_received: bool = False,
    real_nip_ack_source: str | None = None,
    readiness_ok: bool | None = None,
    readiness_errors: list[str] | None = None,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    next_steps: list[str],
) -> TestSubmitSmokeOutput:
    return TestSubmitSmokeOutput(
        **_test_submit_base(
            settings=settings,
            seed_path=seed_path,
            confirmation_received=confirmation_received,
            real_nip_ack_source=real_nip_ack_source,
            readiness_ok=readiness_ok,
            readiness_errors=readiness_errors,
            warnings=warnings,
        ),
        ok=False,
        error_code=error_code,
        message=message,
        errors=errors or [message],
        next_steps=next_steps,
    )


def _test_submit_seed_error(
    settings: Settings,
    seed_path: Path,
    error_code: str,
    message: str,
    *,
    real_nip_ack_source: str | None = None,
) -> TestSubmitSmokeOutput:
    return _test_submit_error(
        settings=settings,
        seed_path=seed_path,
        error_code=error_code,
        message=message,
        confirmation_received=True,
        real_nip_ack_source=real_nip_ack_source,
        next_steps=[
            "Fix the seed JSON, then rerun ksef-mcp-test-submit-smoke.",
            "Use docs/examples/first_standard_invoice_seed.example.json as the minimal shape.",
        ],
    )


def _test_submit_next_steps(ok: bool) -> list[str]:
    if ok:
        return [
            "The invoice was submitted to KSeF TEST and the confirmation token was consumed.",
            "Review the returned KSeF reference numbers and untrusted UPO XML block.",
            (
                "Do not switch to PROD without setting KSEF_ENV=prod and "
                "KSEF_ALLOW_PROD=true intentionally."
            ),
        ]
    return [
        "Fix the reported KSeF TEST submit error.",
        "Check the submission ledger before retrying to avoid duplicate sends.",
    ]


def _real_nip_ack_source(settings: Settings, use_real_nip_ack: bool) -> str:
    if not settings.real_nip_used_for_test:
        return "not_needed"
    if use_real_nip_ack:
        return "cli"
    if settings.ksef_allow_real_nip_in_test:
        return "env"
    return "missing"


def _seller_profile_applied_defaults(path: Path) -> dict[str, bool]:
    exists = path.exists()
    defaults = {
        "seller_profile": exists,
        "seller": False,
        "payment": False,
        "payment_due_days": False,
    }
    if not exists:
        return defaults
    try:
        data = _read_profile_mapping(path)
    except (OSError, ValueError):
        return defaults
    warnings: list[str] = []
    payment_due_days = _profile_payment_due_days(data, warnings)
    defaults["seller"] = bool(_profile_seller_data(data))
    defaults["payment"] = bool(_profile_payment_data(data))
    defaults["payment_due_days"] = payment_due_days is not None
    return defaults


def _env_name_from_error_location(location: tuple[int | str, ...]) -> str:
    field_name = str(location[0])
    return field_name.upper()


def _check_seller_profile(
    path: Path,
    expected_seller_nip: str,
    errors: list[str],
    warnings: list[str],
) -> None:
    if not path.exists():
        warnings.append("Copy seller_profile.example.yaml to seller_profile.yaml")
        return
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"SELLER_PROFILE_PATH is unreadable: {exc}")
        return
    if "REPLACE_WITH" in text:
        errors.append("SELLER_PROFILE_PATH still contains REPLACE_WITH placeholders.")
        return
    try:
        data = _read_profile_mapping(path)
    except (OSError, ValueError) as exc:
        errors.append(f"SELLER_PROFILE_PATH is invalid: {exc}")
        return
    seller_nip = _profile_seller_data(data).get("nip")
    if seller_nip is None:
        return
    normalized_seller_nip = normalize_nip(str(seller_nip))
    if not is_valid_nip(normalized_seller_nip):
        errors.append("SELLER_PROFILE_PATH seller.nip must be a valid Polish NIP checksum.")
    elif normalized_seller_nip != expected_seller_nip:
        errors.append(
            "SELLER_PROFILE_PATH seller.nip must match KSEF_NIP "
            f"({normalized_seller_nip} != {expected_seller_nip})."
        )


def _config_check_next_steps(errors: list[str], warnings: list[str]) -> list[str]:
    if errors:
        return [
            "Fix local configuration errors before running stdio or TEST readiness smoke.",
            "Run ksef-mcp-config-check again after editing .env and seller_profile.yaml.",
        ]
    if warnings:
        return [
            "Review warnings before the first invoice flow.",
            "Run ksef-mcp-stdio-smoke, then ksef-mcp-test-readiness-smoke.",
        ]
    return [
        "Local configuration looks ready for stdio startup.",
        "Run ksef-mcp-stdio-smoke, then ksef-mcp-test-readiness-smoke.",
    ]


def _is_zero_placeholder_nip(normalized_nip: str) -> bool:
    return normalized_nip == "0000000000"


def _is_replace_with_placeholder(value: str) -> bool:
    return "REPLACE_WITH" in value.upper()


def _config_error_next_steps(missing_settings: list[str]) -> list[str]:
    if missing_settings:
        missing = ", ".join(missing_settings)
        return [
            f"Configure {missing} in .env, then rerun ksef-mcp-config-check.",
            "Keep KSEF_ENV=test and KSEF_ALLOW_PROD=false for the first invoice flow.",
        ]
    return [
        "Fix the reported configuration errors, then rerun ksef-mcp-config-check.",
        "Run ksef-mcp-stdio-smoke only after this command reports ok=true.",
    ]
