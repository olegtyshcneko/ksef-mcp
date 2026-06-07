from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from ksef_mcp.config import Settings
from ksef_mcp.ksef.client import (
    InvoiceListRole,
    Ksef2Gateway,
    KsefAttachmentPermissionResult,
    KsefGateway,
    KsefInvoiceDownloadResult,
    KsefListInvoicesResult,
    KsefUpoDownloadResult,
)
from ksef_mcp.storage import Storage
from ksef_mcp.tools.readiness import check_readiness_context


class SessionStatusOutput(BaseModel):
    env: str
    nip: str
    auth_mode: str
    authenticated: bool
    prod_sends_enabled: bool
    test_ready: bool


class KsefTestConnectionInput(BaseModel):
    use_real_nip_ack: bool = False


class KsefTestConnectionOutput(BaseModel):
    ok: bool
    env: str = "test"
    test_nip: str
    authenticated: bool = False
    sdk_version: str | None = None
    api_version: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None


class KsefListInvoicesInput(BaseModel):
    date_from: date
    date_to: date
    role: InvoiceListRole
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=10, le=250)


class KsefGetInvoiceInput(BaseModel):
    ksef_reference_number: str
    include_xml: bool = False


class KsefDownloadUpoInput(BaseModel):
    session_reference: str | None = None
    ksef_reference_number: str | None = None
    invoice_reference_number: str | None = None
    upo_reference_number: str | None = None


async def ksef_session_status(*, settings: Settings, storage: Storage) -> SessionStatusOutput:
    readiness = storage.get_test_readiness()
    readiness_check = check_readiness_context(readiness, settings)
    return SessionStatusOutput(
        env=settings.ksef_env.value,
        nip=settings.ksef_nip,
        auth_mode=settings.ksef_auth_mode.value,
        authenticated=readiness_check.ok,
        prod_sends_enabled=settings.prod_sends_enabled,
        test_ready=readiness_check.ok,
    )


async def ksef_test_connection_check(
    *,
    input: KsefTestConnectionInput,
    settings: Settings,
    storage: Storage,
    gateway: KsefGateway | None = None,
) -> KsefTestConnectionOutput:
    if (
        settings.real_nip_used_for_test
        and not settings.ksef_allow_real_nip_in_test
        and not input.use_real_nip_ack
    ):
        return KsefTestConnectionOutput(
            ok=False,
            test_nip=settings.test_nip,
            authenticated=False,
            error_code="real_nip_in_test_requires_ack",
            message=(
                "KSEF_TEST_NIP equals KSEF_NIP. Official TEST data is not isolated; "
                "set KSEF_ALLOW_REAL_NIP_IN_TEST=true or pass use_real_nip_ack=true."
            ),
        )

    gateway = gateway or Ksef2Gateway()
    result = await gateway.check_test_connection(settings)

    if result.ok and not result.authenticated:
        return KsefTestConnectionOutput(
            **{
                **result.model_dump(),
                "ok": False,
                "error_code": "test_authentication_required",
                "message": "KSeF TEST readiness requires a successful authenticated call.",
            }
        )

    if result.ok:
        storage.mark_test_ready(
            test_nip=result.test_nip,
            auth_mode=settings.ksef_auth_mode.value,
            sdk_version=result.sdk_version,
            api_version=result.api_version,
            warnings=result.warnings,
        )

    return KsefTestConnectionOutput(**result.model_dump())


async def ksef_list_invoices(
    *,
    input: KsefListInvoicesInput,
    settings: Settings,
    gateway: KsefGateway | None = None,
) -> KsefListInvoicesResult:
    gateway = gateway or Ksef2Gateway()
    return await gateway.list_invoices(
        settings=settings,
        date_from=input.date_from,
        date_to=input.date_to,
        role=input.role,
        page=input.page,
        page_size=input.page_size,
    )


async def ksef_get_invoice(
    *,
    input: KsefGetInvoiceInput,
    settings: Settings,
    gateway: KsefGateway | None = None,
) -> KsefInvoiceDownloadResult:
    gateway = gateway or Ksef2Gateway()
    result = await gateway.get_invoice(
        settings=settings,
        ksef_reference_number=input.ksef_reference_number,
        include_xml=input.include_xml,
    )
    if result.xml is not None and not result.xml_is_untrusted:
        return result.model_copy(
            update={
                "xml_is_untrusted": True,
                "untrusted_xml_block": _untrusted_xml_block(
                    marker="UNTRUSTED_KSEF_INVOICE_XML",
                    xml=result.xml,
                ),
            }
        )
    return result


async def ksef_download_upo(
    *,
    input: KsefDownloadUpoInput,
    settings: Settings,
    gateway: KsefGateway | None = None,
) -> KsefUpoDownloadResult:
    gateway = gateway or Ksef2Gateway()
    result = await gateway.download_upo(
        settings=settings,
        session_reference=input.session_reference,
        ksef_reference_number=input.ksef_reference_number,
        invoice_reference_number=input.invoice_reference_number,
        upo_reference_number=input.upo_reference_number,
    )
    if result.xml is not None and not result.xml_is_untrusted:
        return result.model_copy(
            update={
                "xml_is_untrusted": True,
                "untrusted_xml_block": _untrusted_xml_block(
                    marker="UNTRUSTED_KSEF_UPO_XML",
                    xml=result.xml,
                ),
            }
        )
    return result


async def ksef_check_attachment_permission(
    *,
    settings: Settings,
    gateway: KsefGateway | None = None,
) -> KsefAttachmentPermissionResult:
    gateway = gateway or Ksef2Gateway()
    return await gateway.check_attachment_permission(settings=settings)


def _untrusted_xml_block(*, marker: str, xml: str) -> str:
    return f"<<<{marker}\n{xml}\n{marker}"
