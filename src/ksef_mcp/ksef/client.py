from __future__ import annotations

import importlib.metadata
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from typing import Any, Literal, Protocol, cast

import httpx
from ksef2 import AsyncClient, Environment, FormSchema
from ksef2.core.xades import load_certificate_and_key_from_p12
from ksef2.domain.models.invoices import InvoicesFilter
from ksef2.domain.models.pagination import InvoiceMetadataParams
from pydantic import BaseModel, Field

from ksef_mcp.config import AuthMode, Settings

KSEF_API_VERSION = "2.6.0"
INVOICE_UPO_BY_KSEF_PATH = "/sessions/{referenceNumber}/invoices/ksef/{ksefNumber}/upo"
INVOICE_UPO_BY_REFERENCE_PATH = "/sessions/{referenceNumber}/invoices/{invoiceReferenceNumber}/upo"
SESSION_UPO_PATH = "/sessions/{referenceNumber}/upo/{upoReferenceNumber}"
InvoiceListRole = Literal["sales", "purchase", "third_subject", "authorized_subject"]
KsefMetadataRole = Literal["seller", "buyer", "third_subject", "authorized_subject"]
KSEF_METADATA_ROLE_BY_REQUEST: dict[InvoiceListRole, KsefMetadataRole] = {
    "sales": "seller",
    "purchase": "buyer",
    "third_subject": "third_subject",
    "authorized_subject": "authorized_subject",
}


def current_ksef_sdk_version() -> str:
    return importlib.metadata.version("ksef2")


class KsefTestConnectionResult(BaseModel):
    ok: bool
    env: str = "test"
    test_nip: str
    authenticated: bool = False
    sdk_version: str
    api_version: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None


class KsefInvoiceSummary(BaseModel):
    ksef_reference_number: str
    invoice_number: str | None = None
    issue_date: str | None = None
    invoicing_date: str | None = None
    counterparty_nip: str | None = None
    counterparty_name: str | None = None
    gross_amount: float | None = None
    currency: str | None = None
    status: str = "metadata"


class KsefListInvoicesResult(BaseModel):
    ok: bool
    invoices: list[KsefInvoiceSummary] = Field(default_factory=list)
    page: int = 1
    page_size: int = 25
    has_more: bool = False
    is_truncated: bool = False
    error_code: str | None = None
    message: str | None = None


class KsefInvoiceDownloadResult(BaseModel):
    ok: bool
    ksef_reference_number: str
    include_xml: bool
    xml: str | None = None
    xml_is_untrusted: bool = False
    untrusted_xml_block: str | None = None
    content_length: int | None = None
    error_code: str | None = None
    message: str | None = None


class KsefUpoDownloadResult(BaseModel):
    ok: bool
    session_reference: str | None = None
    mode: Literal["invoice_ksef", "invoice_reference", "session_upo"] | None = None
    ksef_reference_number: str | None = None
    invoice_reference_number: str | None = None
    upo_reference_number: str | None = None
    xml: str | None = None
    xml_is_untrusted: bool = False
    untrusted_xml_block: str | None = None
    content_length: int | None = None
    error_code: str | None = None
    message: str | None = None


class KsefAttachmentPermissionResult(BaseModel):
    ok: bool
    is_attachment_allowed: bool | None = None
    revoked_at: str | None = None
    error_code: str | None = None
    message: str | None = None


class KsefSubmitInvoiceResult(BaseModel):
    ok: bool
    session_reference: str | None = None
    invoice_reference_number: str | None = None
    ksef_reference_number: str | None = None
    status: str | None = None
    upo_reference: str | None = None
    upo_xml: str | None = None
    upo_xml_is_untrusted: bool = False
    untrusted_upo_xml_block: str | None = None
    upo_content_length: int | None = None
    error_code: str | None = None
    message: str | None = None


class KsefAuthFailure(BaseModel):
    error_code: str
    message: str


class KsefGateway(Protocol):
    async def check_test_connection(self, settings: Settings) -> KsefTestConnectionResult:
        """Authenticate to KSeF TEST and run a harmless metadata/status call."""

    async def list_invoices(
        self,
        *,
        settings: Settings,
        date_from: date,
        date_to: date,
        role: InvoiceListRole,
        page: int,
        page_size: int,
    ) -> KsefListInvoicesResult:
        """List invoice metadata from KSeF."""

    async def get_invoice(
        self,
        *,
        settings: Settings,
        ksef_reference_number: str,
        include_xml: bool,
    ) -> KsefInvoiceDownloadResult:
        """Download an invoice from KSeF."""

    async def download_upo(
        self,
        *,
        settings: Settings,
        session_reference: str | None,
        ksef_reference_number: str | None,
        invoice_reference_number: str | None,
        upo_reference_number: str | None,
    ) -> KsefUpoDownloadResult:
        """Download invoice/session UPO from KSeF."""

    async def check_attachment_permission(
        self,
        *,
        settings: Settings,
    ) -> KsefAttachmentPermissionResult:
        """Check whether the current KSeF context may issue FA(3) attachments."""

    async def submit_invoice(
        self,
        *,
        settings: Settings,
        invoice_xml: str,
    ) -> KsefSubmitInvoiceResult:
        """Submit prepared FA(3) XML to KSeF through an online session."""


class AsyncKsefSessions(Protocol):
    async def query(self, *, page_size: int | None = None) -> object: ...


class AsyncKsefInvoices(Protocol):
    async def query_metadata(self, *, filters: object, params: object | None = None) -> object: ...

    async def download_invoice(self, *, ksef_number: str) -> bytes: ...


class AsyncKsefPermissions(Protocol):
    async def get_attachment_permission_status(self) -> object: ...


class AsyncKsefAuthenticated(Protocol):
    sessions: AsyncKsefSessions
    invoices: AsyncKsefInvoices
    permissions: AsyncKsefPermissions

    @property
    def access_token(self) -> str: ...

    async def online_session(self, *, form_code: FormSchema) -> AsyncKsefOnlineSession: ...


class AsyncKsefOnlineSession(Protocol):
    async def send_invoice_and_wait(
        self,
        *,
        invoice_xml: bytes,
        timeout: float = 60.0,
        poll_interval: float = 2.0,
    ) -> object: ...

    async def get_invoice_upo_by_reference(
        self,
        *,
        invoice_reference_number: str,
    ) -> bytes: ...

    async def aclose(self) -> None: ...

    def get_state(self) -> object: ...


class AsyncKsefAuthentication(Protocol):
    async def with_token(self, *, ksef_token: str, nip: str) -> AsyncKsefAuthenticated: ...

    async def with_test_certificate(
        self,
        *,
        nip: str,
        verify_chain: bool = False,
    ) -> AsyncKsefAuthenticated: ...

    async def with_xades(
        self,
        *,
        nip: str,
        cert: Any,
        private_key: Any,
        verify_chain: bool = False,
    ) -> AsyncKsefAuthenticated: ...


class AsyncKsefClient(Protocol):
    @property
    def authentication(self) -> AsyncKsefAuthentication: ...

    async def aclose(self) -> None: ...


ClientFactory = Callable[[Environment], AsyncKsefClient]
UpoClientFactory = Callable[[Environment, str], "AsyncKsefUpoClient"]


def _default_client_factory(environment: Environment) -> AsyncKsefClient:
    return cast(AsyncKsefClient, AsyncClient(environment))


class AsyncKsefUpoClient(Protocol):
    async def download_invoice_upo_by_ksef_number(
        self,
        *,
        session_reference: str,
        ksef_reference_number: str,
    ) -> bytes: ...

    async def download_invoice_upo_by_reference(
        self,
        *,
        session_reference: str,
        invoice_reference_number: str,
    ) -> bytes: ...

    async def download_session_upo(
        self,
        *,
        session_reference: str,
        upo_reference_number: str,
    ) -> bytes: ...


class HttpKsefUpoClient:
    def __init__(self, *, environment: Environment, access_token: str) -> None:
        self._base_url = environment.value
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def download_invoice_upo_by_ksef_number(
        self,
        *,
        session_reference: str,
        ksef_reference_number: str,
    ) -> bytes:
        return await self._get(
            INVOICE_UPO_BY_KSEF_PATH.format(
                referenceNumber=session_reference,
                ksefNumber=ksef_reference_number,
            )
        )

    async def download_invoice_upo_by_reference(
        self,
        *,
        session_reference: str,
        invoice_reference_number: str,
    ) -> bytes:
        return await self._get(
            INVOICE_UPO_BY_REFERENCE_PATH.format(
                referenceNumber=session_reference,
                invoiceReferenceNumber=invoice_reference_number,
            )
        )

    async def download_session_upo(
        self,
        *,
        session_reference: str,
        upo_reference_number: str,
    ) -> bytes:
        return await self._get(
            SESSION_UPO_PATH.format(
                referenceNumber=session_reference,
                upoReferenceNumber=upo_reference_number,
            )
        )

    async def _get(self, path: str) -> bytes:
        async with httpx.AsyncClient(base_url=self._base_url, headers=self._headers) as client:
            response = await client.get(path)
            response.raise_for_status()
            return response.content


def _default_upo_client_factory(
    environment: Environment,
    access_token: str,
) -> AsyncKsefUpoClient:
    return HttpKsefUpoClient(environment=environment, access_token=access_token)


class Ksef2Gateway:
    def __init__(
        self,
        *,
        client_factory: ClientFactory | None = None,
        upo_client_factory: UpoClientFactory | None = None,
    ) -> None:
        self._client_factory = client_factory or _default_client_factory
        self._upo_client_factory = upo_client_factory or _default_upo_client_factory

    async def check_test_connection(self, settings: Settings) -> KsefTestConnectionResult:
        sdk_version = current_ksef_sdk_version()

        early_failure = _pre_auth_failure(settings=settings, environment=Environment.TEST)
        if early_failure is not None:
            return KsefTestConnectionResult(
                ok=False,
                env="test",
                test_nip=settings.test_nip,
                authenticated=False,
                sdk_version=sdk_version,
                api_version=KSEF_API_VERSION,
                error_code=early_failure.error_code,
                message=early_failure.message,
            )

        client = self._client_factory(Environment.TEST)
        try:
            auth_result = await _authenticate_client(
                client=client,
                settings=settings,
                environment=Environment.TEST,
            )
            if isinstance(auth_result, KsefAuthFailure):
                return KsefTestConnectionResult(
                    ok=False,
                    env="test",
                    test_nip=settings.test_nip,
                    authenticated=False,
                    sdk_version=sdk_version,
                    api_version=KSEF_API_VERSION,
                    error_code=auth_result.error_code,
                    message=auth_result.message,
                )
            authenticated = auth_result
            await authenticated.sessions.query(page_size=10)
        except Exception as exc:
            return KsefTestConnectionResult(
                ok=False,
                env="test",
                test_nip=settings.test_nip,
                authenticated=False,
                sdk_version=sdk_version,
                api_version=KSEF_API_VERSION,
                error_code="ksef_test_connection_failed",
                message=f"{type(exc).__name__}: {exc}",
            )
        finally:
            await client.aclose()

        return KsefTestConnectionResult(
            ok=True,
            env="test",
            test_nip=settings.test_nip,
            authenticated=True,
            sdk_version=sdk_version,
            api_version=KSEF_API_VERSION,
            warnings=[],
        )

    async def list_invoices(
        self,
        *,
        settings: Settings,
        date_from: date,
        date_to: date,
        role: InvoiceListRole,
        page: int,
        page_size: int,
    ) -> KsefListInvoicesResult:
        auth_result = await self._with_authenticated(settings)
        if isinstance(auth_result, KsefAuthFailure):
            return KsefListInvoicesResult(
                ok=False,
                page=page,
                page_size=page_size,
                error_code=auth_result.error_code,
                message=auth_result.message,
            )
        client, authenticated = auth_result
        try:
            filters = InvoicesFilter(
                role=KSEF_METADATA_ROLE_BY_REQUEST[role],
                date_type="issue_date",
                date_from=date_from.isoformat(),
                date_to=date_to.isoformat(),
                amount_type="brutto",
                invoice_schema=FormSchema.FA3,
            )
            response = await authenticated.invoices.query_metadata(
                filters=filters,
                params=InvoiceMetadataParams(
                    page_offset=max(page - 1, 0) * page_size,
                    page_size=page_size,
                ),
            )
            response_data = _dump_model(response)
            invoices = [
                _invoice_summary_from_metadata(item, requested_role=role)
                for item in response_data.get("invoices", [])
            ]
            return KsefListInvoicesResult(
                ok=True,
                invoices=invoices,
                page=page,
                page_size=page_size,
                has_more=bool(response_data.get("has_more", False)),
                is_truncated=bool(response_data.get("is_truncated", False)),
            )
        except Exception as exc:
            return KsefListInvoicesResult(
                ok=False,
                page=page,
                page_size=page_size,
                error_code="ksef_list_invoices_failed",
                message=f"{type(exc).__name__}: {exc}",
            )
        finally:
            await client.aclose()

    async def get_invoice(
        self,
        *,
        settings: Settings,
        ksef_reference_number: str,
        include_xml: bool,
    ) -> KsefInvoiceDownloadResult:
        auth_result = await self._with_authenticated(settings)
        if isinstance(auth_result, KsefAuthFailure):
            return KsefInvoiceDownloadResult(
                ok=False,
                ksef_reference_number=ksef_reference_number,
                include_xml=include_xml,
                error_code=auth_result.error_code,
                message=auth_result.message,
            )
        client, authenticated = auth_result
        try:
            xml_bytes = await authenticated.invoices.download_invoice(
                ksef_number=ksef_reference_number
            )
            xml = xml_bytes.decode("utf-8", errors="replace")
            return KsefInvoiceDownloadResult(
                ok=True,
                ksef_reference_number=ksef_reference_number,
                include_xml=include_xml,
                xml=xml if include_xml else None,
                xml_is_untrusted=include_xml,
                untrusted_xml_block=_untrusted_invoice_xml_block(xml)
                if include_xml
                else None,
                content_length=len(xml_bytes),
            )
        except Exception as exc:
            return KsefInvoiceDownloadResult(
                ok=False,
                ksef_reference_number=ksef_reference_number,
                include_xml=include_xml,
                error_code="ksef_get_invoice_failed",
                message=f"{type(exc).__name__}: {exc}",
            )
        finally:
            await client.aclose()

    async def download_upo(
        self,
        *,
        settings: Settings,
        session_reference: str | None,
        ksef_reference_number: str | None,
        invoice_reference_number: str | None,
        upo_reference_number: str | None,
    ) -> KsefUpoDownloadResult:
        selector_count = sum(
            bool(value)
            for value in (ksef_reference_number, invoice_reference_number, upo_reference_number)
        )
        if not session_reference:
            return KsefUpoDownloadResult(
                ok=False,
                ksef_reference_number=ksef_reference_number,
                invoice_reference_number=invoice_reference_number,
                upo_reference_number=upo_reference_number,
                error_code="session_reference_required",
                message="UPO download requires a KSeF session_reference.",
            )
        if selector_count != 1:
            return KsefUpoDownloadResult(
                ok=False,
                session_reference=session_reference,
                ksef_reference_number=ksef_reference_number,
                invoice_reference_number=invoice_reference_number,
                upo_reference_number=upo_reference_number,
                error_code="upo_selector_required",
                message=(
                    "Pass exactly one of ksef_reference_number, invoice_reference_number, "
                    "or upo_reference_number."
                ),
            )

        auth_result = await self._with_authenticated(settings)
        if isinstance(auth_result, KsefAuthFailure):
            return KsefUpoDownloadResult(
                ok=False,
                session_reference=session_reference,
                ksef_reference_number=ksef_reference_number,
                invoice_reference_number=invoice_reference_number,
                upo_reference_number=upo_reference_number,
                error_code=auth_result.error_code,
                message=auth_result.message,
            )

        client, authenticated = auth_result
        try:
            upo_client = self._upo_client_factory(
                _environment_for_settings(settings),
                authenticated.access_token,
            )
            if ksef_reference_number:
                content = await upo_client.download_invoice_upo_by_ksef_number(
                    session_reference=session_reference,
                    ksef_reference_number=ksef_reference_number,
                )
                mode: Literal["invoice_ksef", "invoice_reference", "session_upo"] = "invoice_ksef"
            elif invoice_reference_number:
                content = await upo_client.download_invoice_upo_by_reference(
                    session_reference=session_reference,
                    invoice_reference_number=invoice_reference_number,
                )
                mode = "invoice_reference"
            else:
                assert upo_reference_number is not None
                content = await upo_client.download_session_upo(
                    session_reference=session_reference,
                    upo_reference_number=upo_reference_number,
                )
                mode = "session_upo"

            xml = content.decode("utf-8", errors="replace")
            return KsefUpoDownloadResult(
                ok=True,
                session_reference=session_reference,
                mode=mode,
                ksef_reference_number=ksef_reference_number,
                invoice_reference_number=invoice_reference_number,
                upo_reference_number=upo_reference_number,
                xml=xml,
                xml_is_untrusted=True,
                untrusted_xml_block=_untrusted_upo_xml_block(xml),
                content_length=len(content),
            )
        except Exception as exc:
            return KsefUpoDownloadResult(
                ok=False,
                session_reference=session_reference,
                ksef_reference_number=ksef_reference_number,
                invoice_reference_number=invoice_reference_number,
                upo_reference_number=upo_reference_number,
                error_code="ksef_download_upo_failed",
                message=f"{type(exc).__name__}: {exc}",
            )
        finally:
            await client.aclose()

    async def check_attachment_permission(
        self,
        *,
        settings: Settings,
    ) -> KsefAttachmentPermissionResult:
        auth_result = await self._with_authenticated(settings)
        if isinstance(auth_result, KsefAuthFailure):
            return KsefAttachmentPermissionResult(
                ok=False,
                error_code=auth_result.error_code,
                message=auth_result.message,
            )

        client, authenticated = auth_result
        try:
            status = await authenticated.permissions.get_attachment_permission_status()
            data = _dump_model(status)
            return KsefAttachmentPermissionResult(
                ok=True,
                is_attachment_allowed=bool(data.get("is_attachment_allowed", False)),
                revoked_at=_optional_str(data.get("revoked_date")),
            )
        except Exception as exc:
            return KsefAttachmentPermissionResult(
                ok=False,
                error_code="ksef_attachment_permission_check_failed",
                message=f"{type(exc).__name__}: {exc}",
            )
        finally:
            await client.aclose()

    async def submit_invoice(
        self,
        *,
        settings: Settings,
        invoice_xml: str,
    ) -> KsefSubmitInvoiceResult:
        auth_result = await self._with_authenticated(settings)
        if isinstance(auth_result, KsefAuthFailure):
            return KsefSubmitInvoiceResult(
                ok=False,
                error_code=auth_result.error_code,
                message=auth_result.message,
            )

        client, authenticated = auth_result
        session: AsyncKsefOnlineSession | None = None
        try:
            session = await authenticated.online_session(form_code=FormSchema.FA3)
            state = session.get_state()
            session_reference = _optional_str(_value_at(state, "reference_number"))
            status = await session.send_invoice_and_wait(
                invoice_xml=invoice_xml.encode("utf-8")
            )
            invoice_reference_number = _optional_str(_value_at(status, "reference_number"))
            ksef_reference_number = _optional_str(_value_at(status, "ksef_number"))
            upo_xml: str | None = None
            untrusted_upo_xml_block: str | None = None
            upo_content_length: int | None = None

            if invoice_reference_number:
                upo_bytes = await session.get_invoice_upo_by_reference(
                    invoice_reference_number=invoice_reference_number
                )
                upo_xml = upo_bytes.decode("utf-8", errors="replace")
                untrusted_upo_xml_block = _untrusted_upo_xml_block(upo_xml)
                upo_content_length = len(upo_bytes)

            status_info = _value_at(status, "status")
            status_text = (
                _optional_str(_value_at(status_info, "description"))
                or ("accepted" if ksef_reference_number else "submitted")
            )
            upo_reference = _optional_str(_value_at(status, "upo_download_url"))

            return KsefSubmitInvoiceResult(
                ok=True,
                session_reference=session_reference,
                invoice_reference_number=invoice_reference_number,
                ksef_reference_number=ksef_reference_number,
                status=status_text,
                upo_reference=upo_reference,
                upo_xml=upo_xml,
                upo_xml_is_untrusted=upo_xml is not None,
                untrusted_upo_xml_block=untrusted_upo_xml_block,
                upo_content_length=upo_content_length,
            )
        except Exception as exc:
            return KsefSubmitInvoiceResult(
                ok=False,
                error_code="ksef_submit_invoice_failed",
                message=f"{type(exc).__name__}: {exc}",
            )
        finally:
            if session is not None:
                with suppress(Exception):
                    await session.aclose()
            await client.aclose()

    async def _with_authenticated(
        self,
        settings: Settings,
    ) -> tuple[AsyncKsefClient, AsyncKsefAuthenticated] | KsefAuthFailure:
        environment = _environment_for_settings(settings)
        early_failure = _pre_auth_failure(settings=settings, environment=environment)
        if early_failure is not None:
            return early_failure

        client = self._client_factory(environment)
        try:
            authenticated = await _authenticate_client(
                client=client,
                settings=settings,
                environment=environment,
            )
            if isinstance(authenticated, KsefAuthFailure):
                await client.aclose()
                return authenticated
            return client, authenticated
        except Exception as exc:
            await client.aclose()
            return KsefAuthFailure(
                error_code="ksef_authentication_failed",
                message=f"{type(exc).__name__}: {exc}",
            )


async def _authenticate_client(
    *,
    client: AsyncKsefClient,
    settings: Settings,
    environment: Environment,
) -> AsyncKsefAuthenticated | KsefAuthFailure:
    nip = settings.test_nip if environment is Environment.TEST else settings.ksef_nip

    if settings.ksef_auth_mode is AuthMode.TOKEN:
        if not settings.ksef_token:
            return KsefAuthFailure(
                error_code="missing_ksef_token",
                message="KSEF_TOKEN is required for token-mode KSeF authentication.",
            )
        return await client.authentication.with_token(
            ksef_token=settings.ksef_token,
            nip=nip,
        )

    if environment is Environment.TEST and settings.ksef_cert_path is None:
        return await client.authentication.with_test_certificate(
            nip=nip,
            verify_chain=False,
        )

    cert_failure = _pre_auth_failure(settings=settings, environment=environment)
    if cert_failure is not None:
        return cert_failure

    assert settings.ksef_cert_path is not None
    try:
        cert, private_key = _load_pkcs12_certificate(settings)
    except Exception as exc:
        return KsefAuthFailure(
            error_code="ksef_certificate_load_failed",
            message=f"Could not load KSEF_CERT_PATH certificate: {type(exc).__name__}: {exc}",
        )
    return await client.authentication.with_xades(
        nip=nip,
        cert=cert,
        private_key=private_key,
        verify_chain=environment is not Environment.TEST,
    )


def _pre_auth_failure(
    *,
    settings: Settings,
    environment: Environment,
) -> KsefAuthFailure | None:
    if settings.ksef_auth_mode is AuthMode.TOKEN:
        if settings.ksef_token:
            return None
        return KsefAuthFailure(
            error_code="missing_ksef_token",
            message="KSEF_TOKEN is required for token-mode KSeF authentication.",
        )

    if environment is Environment.TEST and settings.ksef_cert_path is None:
        return None
    if settings.ksef_cert_path is None:
        return KsefAuthFailure(
            error_code="missing_ksef_certificate",
            message=(
                "KSEF_CERT_PATH is required for certificate-mode KSeF authentication "
                "outside TEST generated-certificate mode."
            ),
        )
    suffix = settings.ksef_cert_path.suffix.lower()
    if suffix not in {".p12", ".pfx"}:
        return KsefAuthFailure(
            error_code="unsupported_ksef_certificate_format",
            message="KSEF_CERT_PATH currently supports PKCS#12 .p12/.pfx files.",
        )
    return None


def _load_pkcs12_certificate(settings: Settings) -> tuple[Any, Any]:
    assert settings.ksef_cert_path is not None
    password = (
        settings.ksef_cert_password.encode("utf-8")
        if settings.ksef_cert_password is not None
        else None
    )
    return load_certificate_and_key_from_p12(settings.ksef_cert_path, password=password)


def _environment_for_settings(settings: Settings) -> Environment:
    match settings.ksef_env.value:
        case "test":
            return Environment.TEST
        case "demo":
            return Environment.DEMO
        case "prod":
            return Environment.PRODUCTION
        case _:
            return Environment.TEST


def _dump_model(value: object) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="json")
        return cast(dict[str, Any], dumped)
    if isinstance(value, dict):
        return value
    return {}


def _party_identifier_value(party: dict[str, Any]) -> str | None:
    identifier = party.get("identifier")
    if isinstance(identifier, dict):
        value = identifier.get("value")
        return str(value) if value is not None else None
    nip = party.get("nip")
    return str(nip) if nip is not None else None


def _invoice_summary_from_metadata(
    metadata: object,
    *,
    requested_role: InvoiceListRole,
) -> KsefInvoiceSummary:
    data = _dump_model(metadata)
    counterparty_data = _counterparty_for_requested_role(data, requested_role)
    return KsefInvoiceSummary(
        ksef_reference_number=str(data.get("ksef_number", "")),
        invoice_number=_optional_str(data.get("invoice_number")),
        issue_date=_optional_str(data.get("issue_date")),
        invoicing_date=_optional_str(data.get("invoicing_date")),
        counterparty_nip=_party_identifier_value(counterparty_data),
        counterparty_name=_optional_str(counterparty_data.get("name")),
        gross_amount=_optional_float(data.get("gross_amount")),
        currency=_optional_str(data.get("currency")),
        status=_optional_str(data.get("invoice_type")) or "metadata",
    )


def _counterparty_for_requested_role(
    data: dict[str, Any],
    requested_role: InvoiceListRole,
) -> dict[str, Any]:
    if requested_role == "sales":
        counterparty = data.get("buyer")
    elif requested_role == "purchase":
        counterparty = data.get("seller")
    elif requested_role == "third_subject":
        third_subjects = data.get("third_subjects")
        counterparty = (
            third_subjects[0]
            if isinstance(third_subjects, list) and third_subjects
            else None
        )
    else:
        counterparty = data.get("authorized_subject")
    return counterparty if isinstance(counterparty, dict) else {}


def _optional_str(value: object) -> str | None:
    return str(value) if value is not None else None


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, int | float | str):
        return float(value)
    return None


def _value_at(value: object, key: str) -> object:
    if isinstance(value, dict):
        return value.get(key)
    return getattr(value, key, None)


def _untrusted_invoice_xml_block(xml: str) -> str:
    return f"<<<UNTRUSTED_KSEF_INVOICE_XML\n{xml}\nUNTRUSTED_KSEF_INVOICE_XML"


def _untrusted_upo_xml_block(xml: str) -> str:
    return f"<<<UNTRUSTED_KSEF_UPO_XML\n{xml}\nUNTRUSTED_KSEF_UPO_XML"
