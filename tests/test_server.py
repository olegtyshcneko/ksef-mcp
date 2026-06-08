from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.types import ClientCapabilities, ElicitationCapability, FormElicitationCapability

from ksef_mcp.auth.oauth import JwksTokenVerifier
from ksef_mcp.config import Settings
from ksef_mcp.ksef.client import KsefSubmitInvoiceResult
from ksef_mcp.server import (
    EXPECTED_TOOL_NAMES,
    DraftStarterElicitation,
    _maybe_elicit_missing_draft_fields,
    create_mcp,
    validate_runtime_settings,
)
from ksef_mcp.storage import Storage
from ksef_mcp.tools.drafts import DraftStartInput, ksef_start_invoice_draft
from ksef_mcp.tools.sources import AddSourceDocumentInput, ksef_add_source_document


class FakeSubmitGateway:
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
            session_reference="SESSION-1",
            invoice_reference_number="ELEMENT-1",
            ksef_reference_number="KSEF-1",
            status="accepted",
            upo_reference="UPO-1",
            upo_xml="<UPO />",
            upo_content_length=7,
        )


class FailingKsef2Gateway:
    def __init__(self) -> None:
        raise AssertionError("server wrapper did not pass injected gateway to submit")


class FakeElicitationContext:
    def __init__(self, data: DraftStarterElicitation) -> None:
        self.data = data
        self.messages: list[str] = []
        self.session = SimpleNamespace(
            _client_params=SimpleNamespace(
                capabilities=ClientCapabilities(
                    elicitation=ElicitationCapability(
                        form=FormElicitationCapability(),
                    )
                )
            )
        )

    async def elicit(
        self,
        message: str,
        schema: type[DraftStarterElicitation],
    ) -> SimpleNamespace:
        self.messages.append(message)
        assert schema is DraftStarterElicitation
        json_schema = schema.model_json_schema()
        assert "properties" in json_schema
        assert all("properties" not in field for field in json_schema["properties"].values())
        return SimpleNamespace(action="accept", data=self.data)


async def test_server_registers_expected_tools_with_safety_annotations(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )

    mcp = create_mcp(settings=settings, storage=Storage(settings.ksef_ledger_db_path))
    tools = {tool.name: tool for tool in await mcp.list_tools()}

    assert set(tools) >= EXPECTED_TOOL_NAMES
    assert tools["ksef_test_connection_check"].annotations is not None
    assert tools["ksef_test_connection_check"].annotations.readOnlyHint is True
    assert tools["ksef_get_capabilities"].annotations is not None
    assert tools["ksef_get_capabilities"].annotations.readOnlyHint is True
    assert tools["ksef_advise_exchange_rate_basis"].annotations is not None
    assert tools["ksef_advise_exchange_rate_basis"].annotations.readOnlyHint is True
    assert tools["ksef_advise_vat_treatment"].annotations is not None
    assert tools["ksef_advise_vat_treatment"].annotations.readOnlyHint is True
    assert tools["ksef_check_attachment_permission"].annotations is not None
    assert tools["ksef_check_attachment_permission"].annotations.readOnlyHint is True
    assert tools["ksef_prepare_invoice"].annotations is not None
    assert tools["ksef_prepare_invoice"].annotations.destructiveHint is False
    assert tools["ksef_render_invoice_pdf"].annotations is not None
    assert tools["ksef_render_invoice_pdf"].annotations.destructiveHint is False
    assert tools["ksef_render_invoice_pdf"].annotations.openWorldHint is False
    assert tools["ksef_submit_invoice"].annotations is not None
    assert tools["ksef_submit_invoice"].annotations.destructiveHint is True
    assert tools["ksef_submit_invoice"].description is not None
    assert "Irreversibly issues a legally binding invoice" in tools[
        "ksef_submit_invoice"
    ].description
    assert "confirmation_token" in tools["ksef_submit_invoice"].description
    assert "ksef_prepare_invoice" in tools["ksef_submit_invoice"].description
    assert tools["ksef_start_invoice_draft"].inputSchema is not None
    assert "source_document_ids" in tools["ksef_start_invoice_draft"].inputSchema[
        "properties"
    ]
    assert tools["ksef_advise_exchange_rate_basis"].inputSchema is not None
    assert "basis_type" in tools["ksef_advise_exchange_rate_basis"].inputSchema[
        "properties"
    ]


def test_runtime_validation_rejects_http_without_oauth(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        mcp_transport="http",
    )

    with pytest.raises(RuntimeError, match="MCP_PUBLIC_URL"):
        validate_runtime_settings(settings)


async def test_create_mcp_http_transport_configures_host_port_and_oauth(
    tmp_path: Path,
) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        mcp_transport="http",
        mcp_http_host="127.0.0.2",
        mcp_http_port=8181,
        mcp_public_url="https://mcp.example.test",
        oauth_issuer="https://issuer.example.test/",
        oauth_audience="https://mcp.example.test",
        oauth_jwks_url="https://issuer.example.test/.well-known/jwks.json",
    )

    mcp = create_mcp(settings=settings, storage=Storage(settings.ksef_ledger_db_path))

    assert mcp.settings.host == "127.0.0.2"
    assert mcp.settings.port == 8181
    assert mcp.settings.auth is not None
    assert str(mcp.settings.auth.issuer_url) == "https://issuer.example.test/"
    assert str(mcp.settings.auth.resource_server_url) == "https://mcp.example.test/"
    assert mcp.settings.auth.required_scopes == ["ksef.mcp"]
    assert mcp.settings.transport_security is not None
    assert mcp.settings.transport_security.allowed_hosts == [
        "127.0.0.2",
        "mcp.example.test",
    ]
    assert mcp.settings.transport_security.allowed_origins == ["https://mcp.example.test"]
    assert isinstance(mcp._token_verifier, JwksTokenVerifier)


async def test_draft_elicitation_is_skipped_without_client_support(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "state.sqlite3")
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=storage)

    result = await _maybe_elicit_missing_draft_fields(
        ctx=None,
        draft_id=started.draft_id,
        missing_fields=started.missing_fields,
        storage=storage,
    )

    assert result is None


async def test_draft_elicitation_applies_common_primitive_starter_fields(
    tmp_path: Path,
) -> None:
    storage = Storage(tmp_path / "state.sqlite3")
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=storage)
    ctx = FakeElicitationContext(
        DraftStarterElicitation(
            seller_name="Seller Sp. z o.o.",
            seller_nip="5260250274",
            seller_country_code="PL",
            seller_address_line_1="ul. Prosta 1",
            seller_address_line_2="00-001 Warszawa",
            buyer_name="Consumer Buyer",
            buyer_identifier_type="None",
            buyer_country_code="PL",
            buyer_address_line_1="ul. Kupujaca 2",
            buyer_address_line_2="00-002 Warszawa",
            invoice_number="FV/1/2026",
            issue_date="2026-06-07",
            sale_date="2026-06-07",
            currency="PLN",
            payment_method="transfer",
            payment_due_date="2026-06-21",
            line_name="Consulting service",
            line_unit="szt.",
            line_quantity=1,
            line_unit_net_price=100,
            line_vat_rate=23,
        )
    )

    result = await _maybe_elicit_missing_draft_fields(
        ctx=ctx,  # type: ignore[arg-type]
        draft_id=started.draft_id,
        missing_fields=started.missing_fields,
        storage=storage,
    )

    assert result is not None
    assert result["elicitation_supported"] is True
    assert result["elicitation_action"] == "accept"
    assert result["elicitation_applied"] is True
    assert result["missing_fields"] == []
    assert ctx.messages
    draft = storage.require_invoice_draft(started.draft_id)
    assert draft.seller is not None
    assert draft.seller.name == "Seller Sp. z o.o."
    assert draft.buyer is not None
    assert draft.buyer.identifier_type == "None"
    assert draft.lines is not None
    assert draft.lines[0].name == "Consulting service"


async def test_submit_invoice_wrapper_uses_injected_gateway(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    storage = Storage(settings.ksef_ledger_db_path)
    now = datetime.now(UTC)
    storage.store_confirmation_token(
        token="TOKEN-1",
        draft_id="DRAFT-1",
        payload_hash="HASH-1",
        prepared_xml="<Faktura />",
        created_at=now,
        expires_at=now + timedelta(minutes=15),
    )
    fake_gateway = FakeSubmitGateway()
    monkeypatch.setattr("ksef_mcp.tools.writes.Ksef2Gateway", FailingKsef2Gateway)
    mcp = create_mcp(settings=settings, storage=storage, gateway=fake_gateway)

    _, structured = await mcp.call_tool(
        "ksef_submit_invoice",
        {"confirmation_token": "TOKEN-1"},
    )

    assert structured["ok"] is True
    assert structured["ksef_reference_number"] == "KSEF-1"
    assert len(fake_gateway.submit_invoice_calls) == 1
    assert fake_gateway.submit_invoice_calls[0]["invoice_xml"] == "<Faktura />"


async def test_server_registers_spec_resources(tmp_path: Path) -> None:
    seller_profile = tmp_path / "seller_profile.yaml"
    seller_profile.write_text(
        "name: Seller Sp. z o.o.\nbank_account: 10101010101010101010101010\n",
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=seller_profile,
    )
    storage = Storage(settings.ksef_ledger_db_path)
    await ksef_add_source_document(
        input=AddSourceDocumentInput(
            title="Contract A",
            content="Buyer is Acme Sp. z o.o.",
            origin="contract-a.txt",
        ),
        storage=storage,
    )

    mcp = create_mcp(settings=settings, storage=storage)
    resources = {str(resource.uri): resource for resource in await mcp.list_resources()}

    assert resources.keys() >= {
        "ksef://fa3-schema",
        "ksef://ksef-glossary",
        "ksef://invoice-field-checklist",
        "ksef://capabilities",
        "ksef://seller-profile",
        "ksef://knowledge-sources",
        "ksef://first-use-checklist",
    }

    schema = list(await mcp.read_resource("ksef://fa3-schema"))[0].content
    assert "<xsd:schema" in schema

    checklist = list(await mcp.read_resource("ksef://invoice-field-checklist"))[0].content
    assert "buyer.identifier_value" in checklist
    assert "buyer.identifier_value must be empty when buyer.identifier_type is None" in checklist
    assert "identifier-only simplified invoices" in checklist
    assert "still required for Other IDs" in checklist
    assert "optional seller.gln" in checklist
    assert "optional seller.vat_prefix" in checklist
    assert "optional seller.eori_number" in checklist
    assert "optional seller.email and seller.phone" in checklist
    assert "optional seller.correspondence_address_line_1" in checklist
    assert "optional buyer.gln" in checklist
    assert "optional buyer.eori_number" in checklist
    assert "optional buyer.customer_number" in checklist
    assert "optional buyer.buyer_id" in checklist
    assert "optional buyer.email and buyer.phone" in checklist
    assert "buyer.identity_country_code when identifier_type is Other" in checklist
    assert "optional buyer.correspondence_address_line_1" in checklist
    assert "role jst_recipient" in checklist
    assert "role vat_group_recipient" in checklist
    assert "identifier_value must match FA(3) NIP shape" in checklist
    assert "identifier_value must match NIP-00000" in checklist
    assert "identifier_value must match FA(3) EU VAT shape" in checklist
    assert "identity_country_code must be a supported FA(3) country code" in checklist
    assert "identifier_value must be 1 to 50 characters" in checklist
    assert "identifier_value and identity_country_code must be empty" in checklist
    assert "third_parties.*.role or other_role=true" in checklist
    assert "third_parties.*.role and other_role=true are mutually exclusive" in checklist
    assert "third_parties.*.share_percentage only when role is additional_buyer" in checklist
    assert "optional third_parties.*.correspondence_address_line_1" in checklist
    assert "optional third_parties.*.contacts.*.email and phone" in checklist
    assert "at most 3" in checklist
    assert "contact rows" in checklist
    assert "authorized_subject.name" in checklist
    assert (
        "authorized_subject.role = enforcement_authority, court_bailiff, or tax_representative"
        in checklist
    )
    assert "optional authorized_subject.gln" in checklist
    assert "authorized_subject.email / authorized_subject.phone shorthand contact row" in checklist
    assert "authorized_subject.contacts.*.email and phone" in checklist
    assert "optional authorized_subject.correspondence_address_line_1" in checklist
    assert "optional issue_place for FA(3) P_1M" in checklist
    assert "optional billing_period_start" in checklist
    assert "optional warehouse_documents.*" in checklist
    assert "optional additional_descriptions.*.key/value/row_number" in checklist
    assert "optional return_of_excise=true" in checklist
    assert "corrected_seller.name" in checklist
    assert "optional corrected_seller.gln" in checklist
    assert "corrected_buyers.*.identifier_type" in checklist
    assert "corrected_buyers.*.buyer_id matching buyer.buyer_id" in checklist
    assert "buyer identifiers must match current buyer identifiers" in checklist
    assert "optional corrected_buyers.*.gln" in checklist
    assert "corrected_invoice_period" in checklist
    assert "corrected_invoice_number_override" in checklist
    assert "advance_order_total" in checklist
    assert "advance_amount_before_correction" in checklist
    assert "advance_currency_exchange_rate_before_correction" in checklist
    assert "advance_correction or final_correction" in checklist
    assert "lines.*.unit_net_price or lines.*.unit_price_gross" in checklist
    assert "lines.*.net_amount, lines.*.vat_amount, and lines.*.gross_amount" in checklist
    assert "lines.*.gross_amount must equal net_amount plus vat_amount" in checklist
    assert "optional lines.*.sale_category" in checklist
    assert "advance order rows accept unit_price_gross as an input basis" in checklist
    assert "schema has no gross-unit order-row element" in checklist
    assert "optional summary_overrides.*" in checklist
    assert (
        "invoice_type=correction, advance_correction, or final_correction "
        "may use summary_overrides"
    ) in checklist
    assert "without lines for corrected summary totals" in checklist
    assert "optional lines.*.currency_exchange_rate" in checklist
    assert "use ksef_advise_vat_treatment" in checklist
    assert "cross-border VAT facts" in checklist
    assert "cross-border consumer VAT facts" in checklist
    assert "OSS/IOSS" in checklist
    assert "payment.settlement_status = unpaid, paid, partial, or final_partial" in checklist
    assert "payment.method unless payment.settlement_status is paid" in checklist
    assert "supported payment.method values are cash, card, voucher" in checklist
    assert "transfer as a bank_transfer alias" in checklist
    assert "payment.other_method=true plus payment.description" in checklist
    assert "payment.due_date or payment.payment_terms.*" in checklist
    assert "unless payment.settlement_status is paid" in checklist
    assert "payment.payment_date" in checklist
    assert "payment.partial_payments.*.amount" in checklist
    assert "payment.partial_payments.*.method uses the same supported method enum" in checklist
    assert "payment.bank_accounts.*" in checklist
    assert "payment.factor_bank_accounts.*" in checklist
    assert "payment.discount_terms and payment.discount_amount together" in checklist
    assert "payment.payment_link with IPKSeF query parameter" in checklist
    assert "payment.ipksef" in checklist
    assert "supported on standard, simplified, advance, correction" in checklist
    assert "tax_id_zero_correction zero-value corrections" in checklist
    assert "settlement.charges.*.amount and reason" in checklist
    assert "settlement.deductions.*.amount and reason" in checklist
    assert "settlement.amount_due or settlement.amount_to_settle" in checklist
    assert "footer.additional_informations.*" in checklist
    assert "footer.registries.*.full_name/KRS/REGON/BDO" in checklist
    assert "attachment.data_blocks.*.paragraphs" in checklist
    assert "attachment requires current KSeF attachment permission" in checklist
    assert "attachment.data_blocks.*.tables.*.column_types" in checklist
    assert "payment.due_date" in checklist
    assert "ksef_get_capabilities" in checklist

    capabilities = list(await mcp.read_resource("ksef://capabilities"))[0].content
    assert '"supported_invoice_types"' in capabilities
    assert '"tax_id_zero_correction"' in capabilities
    assert '"ksef://first-use-checklist"' in capabilities
    assert '"first_use_preflight_commands"' in capabilities
    assert '"mcp_form_elicitation_starter_fields"' in capabilities
    assert '"ksef-mcp-remote-preflight"' in capabilities
    assert '"advance_order_gross_unit_price"' not in capabilities
    assert '"arbitrary_binary_attachments"' in capabilities

    seller = list(await mcp.read_resource("ksef://seller-profile"))[0].content
    assert "Seller Sp. z o.o." in seller
    assert "10101010101010101010101010" not in seller

    sources = list(await mcp.read_resource("ksef://knowledge-sources"))[0].content
    assert "Contract A" in sources
    assert "contract-a.txt" in sources

    first_use = list(await mcp.read_resource("ksef://first-use-checklist"))[0].content
    assert "KSEF_ENV=test" in first_use
    assert "KSEF_ALLOW_PROD=false" in first_use
    assert "does not need remote OAuth or a public URL" in first_use
    assert "seller_profile.example.yaml" in first_use
    assert "seller_profile.yaml" in first_use
    assert "ksef-mcp-claude-config-preview" in first_use
    assert "ksef-mcp-local-preflight" in first_use
    assert "ksef-mcp-test-readiness-smoke" in first_use
    assert "--use-real-nip-ack" in first_use
    assert "ksef-mcp-first-draft-dry-run" in first_use
    assert "ksef-mcp-manual-smoke-evidence-check" in first_use
    assert "ksef_session_status" in first_use
    assert "ksef_test_connection_check" in first_use
    assert "ksef_prepare_invoice" in first_use
    assert "ksef_submit_invoice" in first_use
    assert "ready_for_prepare=true" in first_use
    assert "missing_fields=[]" in first_use
    assert "blocking_errors=[]" in first_use
    assert "Do not paste raw smoke JSON" in first_use
    assert "KSEF_TOKEN=" not in first_use
    assert "KSEF_TOKEN" in first_use


async def test_server_registers_guided_prompts(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )

    mcp = create_mcp(settings=settings, storage=Storage(settings.ksef_ledger_db_path))
    prompts = {prompt.name: prompt for prompt in await mcp.list_prompts()}

    assert prompts.keys() >= {
        "issue-invoice",
        "monthly-review",
        "explain-vat-treatment",
        "extract-invoice-source",
        "first-use-setup",
    }
    assert {arg.name for arg in prompts["monthly-review"].arguments} >= {"month", "year"}

    prompt = await mcp.get_prompt(
        "issue-invoice",
        {"seller_hint": "Seller", "buyer_hint": "Buyer"},
    )
    text = prompt.messages[0].content.text

    assert "ksef_start_invoice_draft" in text
    assert "ksef_get_capabilities" in text
    assert "ksef_advise_exchange_rate_basis" in text
    assert "basis_type=invoice_issue_before_tax_obligation" in text
    assert "tax_obligation_date" in text
    assert "sale_date" in text
    assert "explicit" in text
    assert "user/accountant confirmation" in text
    assert "ksef_prepare_invoice" in text
    assert "confirmation_token" in text

    first_use_prompt = await mcp.get_prompt("first-use-setup", {})
    first_use_text = first_use_prompt.messages[0].content.text
    assert "ksef://first-use-checklist" in first_use_text
    assert "ksef_session_status" in first_use_text
    assert "ksef_test_connection_check" in first_use_text
    assert "ksef_start_invoice_draft" in first_use_text
    assert "ksef_validate_invoice_draft" in first_use_text
    assert "ksef_prepare_invoice" in first_use_text
    assert "do not call ksef_submit_invoice" in first_use_text
    assert "push back" in first_use_text
    assert "source data" in first_use_text
    assert "currency, exchange rate, VAT treatment" in first_use_text
    assert "real-NIP acknowledgment" in first_use_text
    assert "docs/examples/first_standard_invoice_seed.example.json" in first_use_text
