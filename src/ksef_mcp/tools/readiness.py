from pydantic import BaseModel, Field

from ksef_mcp.config import Settings
from ksef_mcp.identifiers import normalize_nip
from ksef_mcp.ksef.client import KSEF_API_VERSION, current_ksef_sdk_version
from ksef_mcp.storage import TestReadinessState


class ReadinessContextCheck(BaseModel):
    ok: bool
    errors: list[str] = Field(default_factory=list)


def check_readiness_context(
    readiness: TestReadinessState | None,
    settings: Settings,
) -> ReadinessContextCheck:
    if readiness is None or not readiness.ok:
        return ReadinessContextCheck(ok=False, errors=["test_readiness_required"])

    errors: list[str] = []
    if normalize_nip(readiness.test_nip) != normalize_nip(settings.test_nip):
        errors.append("test_nip_mismatch")
    if readiness.auth_mode != settings.ksef_auth_mode.value:
        errors.append("auth_mode_mismatch")
    if readiness.sdk_version != current_ksef_sdk_version():
        errors.append("ksef_sdk_version_mismatch")
    if readiness.api_version != KSEF_API_VERSION:
        errors.append("ksef_api_version_mismatch")

    return ReadinessContextCheck(ok=not errors, errors=errors)

