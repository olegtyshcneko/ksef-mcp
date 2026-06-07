from datetime import date
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from ksef2 import Environment, FormSchema

from ksef_mcp.config import Settings
from ksef_mcp.ksef.client import HttpKsefUpoClient, Ksef2Gateway


class FakeSessions:
    def __init__(self) -> None:
        self.query_calls: list[dict[str, Any]] = []

    async def query(self, *, page_size: int | None = None) -> object:
        self.query_calls.append({"page_size": page_size})
        return object()


class FakeAuthenticated:
    def __init__(self) -> None:
        self.sessions = FakeSessions()
        self.invoices = FakeInvoices()
        self.permissions = FakePermissions()
        self.access_token = "access-token"
        self.online_session_calls: list[dict[str, Any]] = []
        self.online_session_client = FakeOnlineSession()

    async def online_session(self, *, form_code: FormSchema) -> "FakeOnlineSession":
        self.online_session_calls.append({"form_code": form_code})
        return self.online_session_client


class FakeInvoices:
    def __init__(self) -> None:
        self.query_metadata_calls: list[dict[str, Any]] = []
        self.download_invoice_calls: list[dict[str, Any]] = []

    async def query_metadata(
        self,
        *,
        filters: object,
        params: object | None = None,
    ) -> dict[str, Any]:
        self.query_metadata_calls.append({"filters": filters, "params": params})
        return {
            "has_more": False,
            "is_truncated": False,
            "invoices": [
                {
                    "ksef_number": "123-KSEF",
                    "invoice_number": "FV/1/2026",
                    "issue_date": "2026-06-06",
                    "invoicing_date": "2026-06-06T12:00:00+00:00",
                    "buyer": {
                        "identifier": {"type": "nip", "value": "1112223344"},
                        "name": "Buyer Sp. z o.o.",
                    },
                    "seller": {"nip": "9999999999", "name": "Seller Sp. z o.o."},
                    "third_subjects": [
                        {
                            "identifier": {"type": "nip", "value": "2223334455"},
                            "name": "Warehouse Recipient Sp. z o.o.",
                            "role": 2,
                        }
                    ],
                    "authorized_subject": {
                        "nip": "3334445566",
                        "name": "Tax Representative Sp. z o.o.",
                        "role": 3,
                    },
                    "gross_amount": 123.45,
                    "currency": "PLN",
                    "invoice_type": "vat",
                }
            ],
        }

    async def download_invoice(self, *, ksef_number: str) -> bytes:
        self.download_invoice_calls.append({"ksef_number": ksef_number})
        return b"<Faktura><P_2>FV/1/2026</P_2></Faktura>"


class FakePermissions:
    def __init__(self) -> None:
        self.get_attachment_permission_status_calls = 0
        self.allowed = True
        self.revoked_date: str | None = None

    async def get_attachment_permission_status(self) -> dict[str, Any]:
        self.get_attachment_permission_status_calls += 1
        return {
            "is_attachment_allowed": self.allowed,
            "revoked_date": self.revoked_date,
        }


class FakeOnlineSession:
    def __init__(self) -> None:
        self.send_invoice_and_wait_calls: list[dict[str, Any]] = []
        self.get_invoice_upo_by_reference_calls: list[dict[str, str]] = []
        self.closed = False

    def get_state(self) -> dict[str, str]:
        return {"reference_number": "SESSION-1"}

    async def send_invoice_and_wait(
        self,
        *,
        invoice_xml: bytes,
        timeout: float = 60.0,
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        self.send_invoice_and_wait_calls.append(
            {
                "invoice_xml": invoice_xml,
                "timeout": timeout,
                "poll_interval": poll_interval,
            }
        )
        return {
            "reference_number": "ELEMENT-1",
            "ksef_number": "KSEF-1",
            "status": {"description": "accepted"},
            "upo_download_url": "https://example.test/upo",
        }

    async def get_invoice_upo_by_reference(
        self,
        *,
        invoice_reference_number: str,
    ) -> bytes:
        self.get_invoice_upo_by_reference_calls.append(
            {"invoice_reference_number": invoice_reference_number}
        )
        return b"<UPO />"

    async def aclose(self) -> None:
        self.closed = True


class FakeUpoClient:
    def __init__(self) -> None:
        self.invoice_ksef_calls: list[dict[str, str]] = []
        self.invoice_reference_calls: list[dict[str, str]] = []
        self.session_upo_calls: list[dict[str, str]] = []

    async def download_invoice_upo_by_ksef_number(
        self,
        *,
        session_reference: str,
        ksef_reference_number: str,
    ) -> bytes:
        self.invoice_ksef_calls.append(
            {
                "session_reference": session_reference,
                "ksef_reference_number": ksef_reference_number,
            }
        )
        return b"<UPO>invoice-ksef</UPO>"

    async def download_invoice_upo_by_reference(
        self,
        *,
        session_reference: str,
        invoice_reference_number: str,
    ) -> bytes:
        self.invoice_reference_calls.append(
            {
                "session_reference": session_reference,
                "invoice_reference_number": invoice_reference_number,
            }
        )
        return b"<UPO>invoice-reference</UPO>"

    async def download_session_upo(
        self,
        *,
        session_reference: str,
        upo_reference_number: str,
    ) -> bytes:
        self.session_upo_calls.append(
            {
                "session_reference": session_reference,
                "upo_reference_number": upo_reference_number,
            }
        )
        return b"<UPO>session</UPO>"


class FakeAuthentication:
    def __init__(self, authenticated: FakeAuthenticated, *, fail: bool = False) -> None:
        self.authenticated = authenticated
        self.fail = fail
        self.with_token_calls: list[dict[str, Any]] = []
        self.with_test_certificate_calls: list[dict[str, Any]] = []
        self.with_xades_calls: list[dict[str, Any]] = []

    async def with_token(self, **kwargs: Any) -> FakeAuthenticated:
        self.with_token_calls.append(kwargs)
        if self.fail:
            raise RuntimeError("auth failed")
        return self.authenticated

    async def with_test_certificate(self, **kwargs: Any) -> FakeAuthenticated:
        self.with_test_certificate_calls.append(kwargs)
        if self.fail:
            raise RuntimeError("auth failed")
        return self.authenticated

    async def with_xades(self, **kwargs: Any) -> FakeAuthenticated:
        self.with_xades_calls.append(kwargs)
        if self.fail:
            raise RuntimeError("auth failed")
        return self.authenticated


class FakeAsyncClient:
    def __init__(self, *, fail_auth: bool = False) -> None:
        self.authenticated = FakeAuthenticated()
        self.authentication = FakeAuthentication(self.authenticated, fail=fail_auth)
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "ksef_nip": "1234567890",
        "ksef_test_nip": "9999999999",
        "ksef_token": "secret-token",
        "ksef_ledger_db_path": tmp_path / "state.sqlite3",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.asyncio
async def test_ksef2_gateway_uses_test_environment_token_auth_and_harmless_query(
    tmp_path: Path,
) -> None:
    fake_client = FakeAsyncClient()
    seen_envs: list[Environment] = []

    def factory(env: Environment) -> FakeAsyncClient:
        seen_envs.append(env)
        return fake_client

    gateway = Ksef2Gateway(client_factory=factory)

    result = await gateway.check_test_connection(make_settings(tmp_path))

    assert result.ok is True
    assert result.authenticated is True
    assert result.env == "test"
    assert result.test_nip == "9999999999"
    assert seen_envs == [Environment.TEST]
    assert fake_client.authentication.with_token_calls == [
        {
            "ksef_token": "secret-token",
            "nip": "9999999999",
        }
    ]
    assert fake_client.authenticated.sessions.query_calls == [{"page_size": 10}]
    assert fake_client.closed is True


@pytest.mark.asyncio
async def test_ksef2_gateway_uses_test_certificate_auth_for_test_readiness(
    tmp_path: Path,
) -> None:
    fake_client = FakeAsyncClient()
    seen_envs: list[Environment] = []

    def factory(env: Environment) -> FakeAsyncClient:
        seen_envs.append(env)
        return fake_client

    gateway = Ksef2Gateway(client_factory=factory)

    result = await gateway.check_test_connection(
        make_settings(tmp_path, ksef_auth_mode="certificate", ksef_token=None)
    )

    assert result.ok is True
    assert result.authenticated is True
    assert seen_envs == [Environment.TEST]
    assert fake_client.authentication.with_token_calls == []
    assert fake_client.authentication.with_test_certificate_calls == [
        {"nip": "9999999999", "verify_chain": False}
    ]
    assert fake_client.authenticated.sessions.query_calls == [{"page_size": 10}]
    assert fake_client.closed is True


@pytest.mark.asyncio
async def test_ksef2_gateway_requires_certificate_file_outside_test(tmp_path: Path) -> None:
    factory_calls = 0

    def factory(env: Environment) -> FakeAsyncClient:
        nonlocal factory_calls
        factory_calls += 1
        return FakeAsyncClient()

    gateway = Ksef2Gateway(client_factory=factory)

    result = await gateway.list_invoices(
        settings=make_settings(
            tmp_path,
            ksef_env="demo",
            ksef_auth_mode="certificate",
            ksef_token=None,
        ),
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 30),
        role="sales",
        page=1,
        page_size=25,
    )

    assert result.ok is False
    assert result.error_code == "missing_ksef_certificate"
    assert factory_calls == 0


@pytest.mark.asyncio
async def test_ksef2_gateway_uses_xades_auth_with_configured_pkcs12_certificate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_client = FakeAsyncClient()
    cert_path = tmp_path / "cert.p12"
    cert_path.write_bytes(b"fake-p12")

    def fake_load_certificate(source: object, *, password: bytes | None) -> tuple[object, object]:
        assert source == cert_path
        assert password == b"secret"
        return object(), object()

    monkeypatch.setattr(
        "ksef_mcp.ksef.client.load_certificate_and_key_from_p12",
        fake_load_certificate,
    )
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.list_invoices(
        settings=make_settings(
            tmp_path,
            ksef_env="demo",
            ksef_auth_mode="certificate",
            ksef_token=None,
            ksef_cert_path=cert_path,
            ksef_cert_password="secret",
        ),
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 30),
        role="sales",
        page=1,
        page_size=25,
    )

    assert result.ok is True
    assert fake_client.authentication.with_token_calls == []
    assert fake_client.authentication.with_xades_calls
    call = fake_client.authentication.with_xades_calls[0]
    assert call["nip"] == "1234567890"
    assert call["verify_chain"] is True


@pytest.mark.asyncio
async def test_ksef2_gateway_lists_invoice_metadata_with_sales_role(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.list_invoices(
        settings=make_settings(tmp_path),
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 30),
        role="sales",
        page=2,
        page_size=25,
    )

    assert result.ok is True
    assert result.page == 2
    assert result.page_size == 25
    assert result.invoices[0].ksef_reference_number == "123-KSEF"
    assert result.invoices[0].counterparty_nip == "1112223344"
    assert result.invoices[0].counterparty_name == "Buyer Sp. z o.o."
    assert result.invoices[0].gross_amount == 123.45

    call = fake_client.authenticated.invoices.query_metadata_calls[0]
    assert call["filters"].model_dump(mode="json")["role"] == "seller"
    assert call["filters"].invoice_schema is FormSchema.FA3
    assert call["params"].page_offset == 25
    assert call["params"].page_size == 25


@pytest.mark.asyncio
async def test_ksef2_gateway_checks_attachment_permission_status(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.check_attachment_permission(settings=make_settings(tmp_path))

    assert result.ok is True
    assert result.is_attachment_allowed is True
    assert result.revoked_at is None
    assert fake_client.authenticated.permissions.get_attachment_permission_status_calls == 1
    assert fake_client.closed is True


@pytest.mark.asyncio
async def test_ksef2_gateway_reports_denied_attachment_permission(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    fake_client.authenticated.permissions.allowed = False
    fake_client.authenticated.permissions.revoked_date = "2026-06-01T12:00:00+00:00"
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.check_attachment_permission(settings=make_settings(tmp_path))

    assert result.ok is True
    assert result.is_attachment_allowed is False
    assert result.revoked_at == "2026-06-01T12:00:00+00:00"


@pytest.mark.parametrize(
    ("requested_role", "ksef_role", "expected_nip", "expected_name"),
    [
        ("purchase", "buyer", "9999999999", "Seller Sp. z o.o."),
        (
            "third_subject",
            "third_subject",
            "2223334455",
            "Warehouse Recipient Sp. z o.o.",
        ),
        (
            "authorized_subject",
            "authorized_subject",
            "3334445566",
            "Tax Representative Sp. z o.o.",
        ),
    ],
)
@pytest.mark.asyncio
async def test_ksef2_gateway_lists_invoice_metadata_with_non_sales_roles(
    tmp_path: Path,
    requested_role: str,
    ksef_role: str,
    expected_nip: str,
    expected_name: str,
) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.list_invoices(
        settings=make_settings(tmp_path),
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 30),
        role=requested_role,
        page=1,
        page_size=25,
    )

    assert result.ok is True
    assert result.invoices[0].counterparty_nip == expected_nip
    assert result.invoices[0].counterparty_name == expected_name

    call = fake_client.authenticated.invoices.query_metadata_calls[0]
    assert call["filters"].model_dump(mode="json")["role"] == ksef_role


@pytest.mark.asyncio
async def test_ksef2_gateway_downloads_invoice_and_hides_xml_when_not_requested(
    tmp_path: Path,
) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.get_invoice(
        settings=make_settings(tmp_path),
        ksef_reference_number="123-KSEF",
        include_xml=False,
    )

    assert result.ok is True
    assert result.content_length == 39
    assert result.xml is None
    assert result.xml_is_untrusted is False
    assert result.untrusted_xml_block is None
    assert fake_client.authenticated.invoices.download_invoice_calls == [
        {"ksef_number": "123-KSEF"}
    ]


@pytest.mark.asyncio
async def test_ksef2_gateway_downloads_invoice_xml_when_requested(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.get_invoice(
        settings=make_settings(tmp_path),
        ksef_reference_number="123-KSEF",
        include_xml=True,
    )

    assert result.ok is True
    assert result.xml == "<Faktura><P_2>FV/1/2026</P_2></Faktura>"
    assert result.xml_is_untrusted is True
    assert result.untrusted_xml_block == (
        "<<<UNTRUSTED_KSEF_INVOICE_XML\n"
        "<Faktura><P_2>FV/1/2026</P_2></Faktura>\n"
        "UNTRUSTED_KSEF_INVOICE_XML"
    )


@pytest.mark.asyncio
async def test_ksef2_gateway_submits_invoice_in_fa3_online_session(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.submit_invoice(
        settings=make_settings(tmp_path),
        invoice_xml="<Faktura />",
    )

    assert result.ok is True
    assert result.session_reference == "SESSION-1"
    assert result.invoice_reference_number == "ELEMENT-1"
    assert result.ksef_reference_number == "KSEF-1"
    assert result.status == "accepted"
    assert result.upo_reference == "https://example.test/upo"
    assert result.upo_xml == "<UPO />"
    assert result.upo_xml_is_untrusted is True
    assert result.untrusted_upo_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n<UPO />\nUNTRUSTED_KSEF_UPO_XML"
    )
    assert fake_client.authenticated.online_session_calls == [{"form_code": FormSchema.FA3}]
    session = fake_client.authenticated.online_session_client
    assert session.send_invoice_and_wait_calls[0]["invoice_xml"] == b"<Faktura />"
    assert session.get_invoice_upo_by_reference_calls == [
        {"invoice_reference_number": "ELEMENT-1"}
    ]
    assert session.closed is True
    assert fake_client.closed is True


@pytest.mark.asyncio
async def test_ksef2_gateway_downloads_invoice_upo_by_ksef_number(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    fake_upo = FakeUpoClient()
    gateway = Ksef2Gateway(
        client_factory=lambda _env: fake_client,
        upo_client_factory=lambda _env, _access_token: fake_upo,
    )

    result = await gateway.download_upo(
        settings=make_settings(tmp_path),
        session_reference="SESSION-1",
        ksef_reference_number="123-KSEF",
        invoice_reference_number=None,
        upo_reference_number=None,
    )

    assert result.ok is True
    assert result.mode == "invoice_ksef"
    assert result.xml == "<UPO>invoice-ksef</UPO>"
    assert result.xml_is_untrusted is True
    assert result.untrusted_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n"
        "<UPO>invoice-ksef</UPO>\n"
        "UNTRUSTED_KSEF_UPO_XML"
    )
    assert fake_upo.invoice_ksef_calls == [
        {"session_reference": "SESSION-1", "ksef_reference_number": "123-KSEF"}
    ]
    assert fake_client.closed is True


@respx.mock
@pytest.mark.asyncio
async def test_http_upo_client_uses_official_route_and_bearer_token() -> None:
    route = respx.get(
        "https://api-test.ksef.mf.gov.pl/v2/sessions/SESSION-1/invoices/ksef/123-KSEF/upo"
    ).mock(return_value=Response(200, content=b"<UPO />"))
    client = HttpKsefUpoClient(environment=Environment.TEST, access_token="access-token")

    content = await client.download_invoice_upo_by_ksef_number(
        session_reference="SESSION-1",
        ksef_reference_number="123-KSEF",
    )

    assert content == b"<UPO />"
    assert route.called
    assert route.calls[0].request.headers["Authorization"] == "Bearer access-token"


@pytest.mark.asyncio
async def test_ksef2_gateway_downloads_session_upo_by_upo_reference(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    fake_upo = FakeUpoClient()
    gateway = Ksef2Gateway(
        client_factory=lambda _env: fake_client,
        upo_client_factory=lambda _env, _access_token: fake_upo,
    )

    result = await gateway.download_upo(
        settings=make_settings(tmp_path),
        session_reference="SESSION-1",
        ksef_reference_number=None,
        invoice_reference_number=None,
        upo_reference_number="UPO-1",
    )

    assert result.ok is True
    assert result.mode == "session_upo"
    assert result.xml == "<UPO>session</UPO>"
    assert result.xml_is_untrusted is True
    assert result.untrusted_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n<UPO>session</UPO>\nUNTRUSTED_KSEF_UPO_XML"
    )
    assert fake_upo.session_upo_calls == [
        {"session_reference": "SESSION-1", "upo_reference_number": "UPO-1"}
    ]


@pytest.mark.asyncio
async def test_ksef2_gateway_downloads_invoice_upo_by_invoice_reference(
    tmp_path: Path,
) -> None:
    fake_client = FakeAsyncClient()
    fake_upo = FakeUpoClient()
    gateway = Ksef2Gateway(
        client_factory=lambda _env: fake_client,
        upo_client_factory=lambda _env, _access_token: fake_upo,
    )

    result = await gateway.download_upo(
        settings=make_settings(tmp_path),
        session_reference="SESSION-1",
        ksef_reference_number=None,
        invoice_reference_number="INV-1",
        upo_reference_number=None,
    )

    assert result.ok is True
    assert result.mode == "invoice_reference"
    assert result.xml == "<UPO>invoice-reference</UPO>"
    assert result.xml_is_untrusted is True
    assert result.untrusted_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n"
        "<UPO>invoice-reference</UPO>\n"
        "UNTRUSTED_KSEF_UPO_XML"
    )
    assert fake_upo.invoice_reference_calls == [
        {"session_reference": "SESSION-1", "invoice_reference_number": "INV-1"}
    ]


@pytest.mark.asyncio
async def test_ksef2_gateway_rejects_ambiguous_upo_selector(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.download_upo(
        settings=make_settings(tmp_path),
        session_reference="SESSION-1",
        ksef_reference_number="123-KSEF",
        invoice_reference_number="INV-1",
        upo_reference_number=None,
    )

    assert result.ok is False
    assert result.error_code == "upo_selector_required"
    assert fake_client.authentication.with_token_calls == []
    assert fake_client.closed is False


@pytest.mark.asyncio
async def test_ksef2_gateway_rejects_upo_without_session_reference(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient()
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.download_upo(
        settings=make_settings(tmp_path),
        session_reference=None,
        ksef_reference_number="123-KSEF",
        invoice_reference_number=None,
        upo_reference_number=None,
    )

    assert result.ok is False
    assert result.error_code == "session_reference_required"
    assert fake_client.authentication.with_token_calls == []


@pytest.mark.asyncio
async def test_ksef2_gateway_refuses_missing_token_without_client_call(tmp_path: Path) -> None:
    factory_calls = 0

    def factory(env: Environment) -> FakeAsyncClient:
        nonlocal factory_calls
        factory_calls += 1
        return FakeAsyncClient()

    gateway = Ksef2Gateway(client_factory=factory)

    result = await gateway.check_test_connection(make_settings(tmp_path, ksef_token=None))

    assert result.ok is False
    assert result.authenticated is False
    assert result.error_code == "missing_ksef_token"
    assert factory_calls == 0


@pytest.mark.asyncio
async def test_ksef2_gateway_maps_auth_failure_and_closes_client(tmp_path: Path) -> None:
    fake_client = FakeAsyncClient(fail_auth=True)
    gateway = Ksef2Gateway(client_factory=lambda _env: fake_client)

    result = await gateway.check_test_connection(make_settings(tmp_path))

    assert result.ok is False
    assert result.authenticated is False
    assert result.error_code == "ksef_test_connection_failed"
    assert "auth failed" in (result.message or "")
    assert fake_client.closed is True
