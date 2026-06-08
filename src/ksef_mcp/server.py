from __future__ import annotations

import json
from typing import Any, Literal, cast
from urllib.parse import urlparse

from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from ksef_mcp.auth.oauth import JwksTokenVerifier
from ksef_mcp.config import McpTransport, Settings
from ksef_mcp.draft.models import InvoiceDraftPatch
from ksef_mcp.knowledge.embeddings import build_embedding_client
from ksef_mcp.knowledge.llm import build_local_llm_client
from ksef_mcp.ksef.client import KsefGateway
from ksef_mcp.storage import Storage
from ksef_mcp.tools.capabilities import ksef_get_capabilities
from ksef_mcp.tools.counterparty import LookupCounterpartyInput, ksef_lookup_counterparty
from ksef_mcp.tools.drafts import (
    DraftStartInput,
    DraftUpdateInput,
    DraftValidateInput,
    ksef_start_invoice_draft,
    ksef_update_invoice_draft,
    ksef_validate_invoice_draft,
)
from ksef_mcp.tools.exchange import (
    ExchangeRateBasisInput,
    LookupExchangeRateInput,
    ksef_advise_exchange_rate_basis,
    ksef_lookup_exchange_rate,
)
from ksef_mcp.tools.reads import (
    KsefDownloadUpoInput,
    KsefGetInvoiceInput,
    KsefListInvoicesInput,
    KsefTestConnectionInput,
    ksef_check_attachment_permission,
    ksef_download_upo,
    ksef_get_invoice,
    ksef_list_invoices,
    ksef_session_status,
    ksef_test_connection_check,
)
from ksef_mcp.tools.sources import (
    AddSourceDocumentInput,
    AttachFieldProvenanceInput,
    ExtractInvoiceSourceInput,
    SearchSourceDocumentsInput,
    ksef_add_source_document,
    ksef_attach_field_provenance,
    ksef_extract_invoice_source,
    ksef_search_source_documents,
)
from ksef_mcp.tools.validate import fa3_schema_path, ksef_validate_fa3_xml, ksef_validate_nip
from ksef_mcp.tools.vat import VatTreatmentAdvisoryInput, ksef_advise_vat_treatment
from ksef_mcp.tools.writes import (
    PrepareInvoiceInput,
    RenderInvoicePdfInput,
    SubmitInvoiceInput,
    ksef_prepare_invoice,
    ksef_render_invoice_pdf,
    ksef_submit_invoice,
)

EXPECTED_TOOL_NAMES = {
    "ksef_session_status",
    "ksef_test_connection_check",
    "ksef_get_capabilities",
    "ksef_list_invoices",
    "ksef_get_invoice",
    "ksef_download_upo",
    "ksef_check_attachment_permission",
    "ksef_validate_nip",
    "ksef_validate_fa3_xml",
    "ksef_lookup_counterparty",
    "ksef_lookup_exchange_rate",
    "ksef_advise_exchange_rate_basis",
    "ksef_advise_vat_treatment",
    "ksef_add_source_document",
    "ksef_search_source_documents",
    "ksef_extract_invoice_source",
    "ksef_attach_field_provenance",
    "ksef_start_invoice_draft",
    "ksef_update_invoice_draft",
    "ksef_validate_invoice_draft",
    "ksef_prepare_invoice",
    "ksef_render_invoice_pdf",
    "ksef_submit_invoice",
}


class DraftStarterElicitation(BaseModel):
    seller_name: str | None = Field(default=None, description="Seller legal name.")
    seller_nip: str | None = Field(default=None, description="Seller Polish NIP for the invoice.")
    seller_country_code: str | None = Field(
        default=None,
        description="Seller country code, e.g. PL.",
    )
    seller_address_line_1: str | None = Field(
        default=None,
        description="Seller street/address line.",
    )
    seller_address_line_2: str | None = Field(
        default=None,
        description="Seller postal code and city.",
    )
    buyer_name: str | None = Field(default=None, description="Buyer legal or consumer name.")
    buyer_identifier_type: str | None = Field(
        default=None,
        description="Buyer identifier type: Nip, VatUe, Other, or None.",
    )
    buyer_identifier_value: str | None = Field(default=None, description="Buyer identifier value.")
    buyer_country_code: str | None = Field(default=None, description="Buyer country code, e.g. PL.")
    buyer_address_line_1: str | None = Field(default=None, description="Buyer street/address line.")
    buyer_address_line_2: str | None = Field(
        default=None,
        description="Buyer postal code and city.",
    )
    invoice_number: str | None = Field(default=None, description="Invoice number.")
    issue_date: str | None = Field(default=None, description="Issue date as YYYY-MM-DD.")
    sale_date: str | None = Field(default=None, description="Sale/service date as YYYY-MM-DD.")
    currency: str | None = Field(default=None, description="Invoice currency code, e.g. PLN.")
    payment_method: str | None = Field(default=None, description="Payment method, e.g. transfer.")
    payment_due_date: str | None = Field(
        default=None,
        description="Payment due date as YYYY-MM-DD.",
    )
    line_name: str | None = Field(default=None, description="First invoice line description.")
    line_unit: str | None = Field(default=None, description="First invoice line unit, e.g. szt.")
    line_quantity: float | None = Field(default=None, description="First invoice line quantity.")
    line_unit_net_price: float | None = Field(
        default=None,
        description="First invoice line net unit price.",
    )
    line_vat_rate: float | None = Field(default=None, description="First invoice line VAT rate.")

READ_EXTERNAL = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
READ_LOCAL = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
DRAFT_MUTATION = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)
PREPARE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)
SUBMIT = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=True,
)


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


def create_mcp(
    *,
    settings: Settings | None = None,
    storage: Storage | None = None,
    gateway: KsefGateway | None = None,
) -> FastMCP:
    settings = settings or load_settings()
    storage = storage or Storage(settings.ksef_ledger_db_path)
    embedding_client = build_embedding_client(settings)
    llm_client = build_local_llm_client(settings)
    auth_settings, token_verifier, transport_security = _http_auth_for_settings(settings)
    mcp = FastMCP(
        "ksef-mcp",
        instructions="Single-tenant KSeF MCP server.",
        host=settings.mcp_http_host,
        port=settings.mcp_http_port,
        log_level=cast(
            Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
            settings.log_level.upper(),
        ),
        auth=auth_settings,
        token_verifier=token_verifier,
        transport_security=transport_security,
    )

    @mcp.resource(
        "ksef://fa3-schema",
        name="fa3-schema",
        title="FA(3) Schema",
        description="Vendored FA(3) XSD schema used for local validation.",
        mime_type="application/xml",
    )
    def fa3_schema_resource() -> str:
        return fa3_schema_path().read_text(encoding="utf-8")

    @mcp.resource(
        "ksef://ksef-glossary",
        name="ksef-glossary",
        title="KSeF Glossary",
        description="Short definitions for KSeF invoice workflow terms.",
        mime_type="text/markdown",
    )
    def ksef_glossary_resource() -> str:
        return _ksef_glossary()

    @mcp.resource(
        "ksef://invoice-field-checklist",
        name="invoice-field-checklist",
        title="Invoice Field Checklist",
        description="Current deterministic required and conditional fields for draft preparation.",
        mime_type="text/markdown",
    )
    def invoice_field_checklist_resource() -> str:
        return _invoice_field_checklist()

    @mcp.resource(
        "ksef://capabilities",
        name="capabilities",
        title="KSeF MCP Capabilities",
        description="Machine-readable supported, advisory, and unsupported workflow surface.",
        mime_type="application/json",
    )
    async def capabilities_resource() -> str:
        result = await ksef_get_capabilities()
        return result.model_dump_json(indent=2)

    @mcp.resource(
        "ksef://seller-profile",
        name="seller-profile",
        title="Seller Profile",
        description="Sanitized local seller profile, if configured.",
        mime_type="text/plain",
    )
    def seller_profile_resource() -> str:
        return _seller_profile(settings)

    @mcp.resource(
        "ksef://knowledge-sources",
        name="knowledge-sources",
        title="Knowledge Sources",
        description="Local source documents indexed for advisory retrieval.",
        mime_type="application/json",
    )
    def knowledge_sources_resource() -> str:
        return _knowledge_sources(storage)

    @mcp.resource(
        "ksef://first-use-checklist",
        name="first-use-checklist",
        title="Personal First-Use Checklist",
        description="TEST-first local and manual gates before the first invoice.",
        mime_type="text/markdown",
    )
    def first_use_checklist_resource() -> str:
        return _first_use_checklist()

    @mcp.prompt(
        name="first-use-setup",
        title="First Use Setup",
        description="Guide the local TEST-first setup and first safe invoice flow.",
    )
    def first_use_setup_prompt() -> str:
        return _first_use_setup_prompt()

    @mcp.prompt(
        name="issue-invoice",
        title="Issue Invoice",
        description=(
            "Guide an invoice draft through source gathering, validation, prepare, and submit."
        ),
    )
    def issue_invoice_prompt(seller_hint: str = "", buyer_hint: str = "") -> str:
        return _issue_invoice_prompt(seller_hint=seller_hint, buyer_hint=buyer_hint)

    @mcp.prompt(
        name="monthly-review",
        title="Monthly Review",
        description="Review KSeF invoices for a month using read-only tools.",
    )
    def monthly_review_prompt(month: int, year: int, role: str = "sales") -> str:
        return _monthly_review_prompt(month=month, year=year, role=role)

    @mcp.prompt(
        name="explain-vat-treatment",
        title="Explain VAT Treatment",
        description=(
            "Explain possible VAT treatment using advisory sources and ask for confirmation."
        ),
    )
    def explain_vat_treatment_prompt(transaction_summary: str) -> str:
        return _explain_vat_treatment_prompt(transaction_summary)

    @mcp.prompt(
        name="extract-invoice-source",
        title="Extract Invoice Source",
        description="Use local source search to propose draft fields with provenance.",
    )
    def extract_invoice_source_prompt(source_document_id: str | None = None) -> str:
        return _extract_invoice_source_prompt(source_document_id)

    @mcp.tool(
        name="ksef_session_status",
        annotations=READ_LOCAL,
        structured_output=True,
    )
    async def session_status() -> dict[str, Any]:
        """Report configured KSeF environment and auth state without exposing secrets."""
        result = await ksef_session_status(settings=settings, storage=storage)
        return result.model_dump()

    @mcp.tool(
        name="ksef_test_connection_check",
        annotations=READ_EXTERNAL,
        structured_output=True,
    )
    async def test_connection_check(use_real_nip_ack: bool = False) -> dict[str, Any]:
        """Authenticate to KSeF TEST and persist readiness before invoice XML generation."""
        result = await ksef_test_connection_check(
            input=KsefTestConnectionInput(use_real_nip_ack=use_real_nip_ack),
            settings=settings,
            storage=storage,
            gateway=gateway,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_get_capabilities", annotations=READ_LOCAL, structured_output=True)
    async def get_capabilities() -> dict[str, Any]:
        """Report supported, advisory, unsupported, and manual-smoke workflow capabilities."""
        result = await ksef_get_capabilities()
        return result.model_dump()

    @mcp.tool(name="ksef_list_invoices", annotations=READ_EXTERNAL, structured_output=True)
    async def list_invoices(
        date_from: str,
        date_to: str,
        role: str,
        page: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        """Query KSeF invoice metadata for a date range and role."""
        result = await ksef_list_invoices(
            input=KsefListInvoicesInput.model_validate(
                {
                    "date_from": date_from,
                    "date_to": date_to,
                    "role": role,
                    "page": page,
                    "page_size": page_size,
                }
            ),
            settings=settings,
            gateway=gateway,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_get_invoice", annotations=READ_EXTERNAL, structured_output=True)
    async def get_invoice(ksef_reference_number: str, include_xml: bool = False) -> dict[str, Any]:
        """Fetch a KSeF invoice by reference number."""
        result = await ksef_get_invoice(
            input=KsefGetInvoiceInput(
                ksef_reference_number=ksef_reference_number,
                include_xml=include_xml,
            ),
            settings=settings,
            gateway=gateway,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_download_upo", annotations=READ_EXTERNAL, structured_output=True)
    async def download_upo(
        session_reference: str | None = None,
        ksef_reference_number: str | None = None,
        invoice_reference_number: str | None = None,
        upo_reference_number: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve invoice or session UPO for a known KSeF session."""
        result = await ksef_download_upo(
            input=KsefDownloadUpoInput(
                session_reference=session_reference,
                ksef_reference_number=ksef_reference_number,
                invoice_reference_number=invoice_reference_number,
                upo_reference_number=upo_reference_number,
            ),
            settings=settings,
            gateway=gateway,
        )
        return result.model_dump()

    @mcp.tool(
        name="ksef_check_attachment_permission",
        annotations=READ_EXTERNAL,
        structured_output=True,
    )
    async def check_attachment_permission() -> dict[str, Any]:
        """Check whether the current KSeF context may issue invoices with FA(3) attachments."""
        result = await ksef_check_attachment_permission(settings=settings, gateway=gateway)
        return result.model_dump()

    @mcp.tool(name="ksef_validate_nip", annotations=READ_LOCAL, structured_output=True)
    async def validate_nip(nip: str) -> dict[str, Any]:
        """Validate a Polish NIP checksum."""
        result = await ksef_validate_nip(nip)
        return result.model_dump()

    @mcp.tool(name="ksef_validate_fa3_xml", annotations=READ_LOCAL, structured_output=True)
    async def validate_fa3_xml(xml: str) -> dict[str, Any]:
        """Validate FA(3) XML against the vendored official XSD."""
        result = await ksef_validate_fa3_xml(xml)
        return result.model_dump()

    @mcp.tool(name="ksef_lookup_counterparty", annotations=READ_EXTERNAL, structured_output=True)
    async def lookup_counterparty(
        identifier_type: str,
        identifier_value: str,
        country_code: str | None = None,
        as_of_date: str | None = None,
        bank_account: str | None = None,
    ) -> dict[str, Any]:
        """Look up advisory counterparty data from MF, VIES, KRS, or GUS sources."""
        result = await ksef_lookup_counterparty(
            input=LookupCounterpartyInput.model_validate(
                {
                    "identifier_type": identifier_type,
                    "identifier_value": identifier_value,
                    "country_code": country_code,
                    "as_of_date": as_of_date,
                    "bank_account": bank_account,
                }
            ),
            settings=settings,
            storage=storage,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_lookup_exchange_rate", annotations=READ_EXTERNAL, structured_output=True)
    async def lookup_exchange_rate(
        currency: str,
        target_date: str,
        table: str = "A",
    ) -> dict[str, Any]:
        """Fetch official NBP exchange-rate data; advisory and requires basis confirmation."""
        result = await ksef_lookup_exchange_rate(
            input=LookupExchangeRateInput.model_validate(
                {
                    "currency": currency,
                    "target_date": target_date,
                    "table": table,
                }
            ),
            settings=settings,
        )
        return result.model_dump()

    @mcp.tool(
        name="ksef_advise_exchange_rate_basis",
        annotations=READ_EXTERNAL,
        structured_output=True,
    )
    async def advise_exchange_rate_basis(
        currency: str,
        basis_date: str,
        basis_type: str,
        table: str = "A",
    ) -> dict[str, Any]:
        """Suggest the advisory NBP average rate for a VAT exchange-rate basis date."""
        result = await ksef_advise_exchange_rate_basis(
            input=ExchangeRateBasisInput.model_validate(
                {
                    "currency": currency,
                    "basis_date": basis_date,
                    "basis_type": basis_type,
                    "table": table,
                }
            ),
            settings=settings,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_advise_vat_treatment", annotations=READ_LOCAL, structured_output=True)
    async def advise_vat_treatment(
        draft_id: str | None = None,
        line_index: int | None = None,
        transaction_type: str = "unknown",
        seller_country_code: str = "PL",
        buyer_country_code: str | None = None,
        buyer_is_business: bool | None = None,
        buyer_vat_id_validated: bool | None = None,
        dispatch_country_code: str | None = None,
        destination_country_code: str | None = None,
        export_customs_confirmation: bool | None = None,
        service_subject_to_general_b2b_rule: bool | None = None,
        candidate_treatment: str | None = None,
        exemption_legal_basis: str | None = None,
    ) -> dict[str, Any]:
        """Suggest advisory VAT treatment candidates and missing facts; never mutates drafts."""
        result = await ksef_advise_vat_treatment(
            input=VatTreatmentAdvisoryInput.model_validate(
                {
                    "draft_id": draft_id,
                    "line_index": line_index,
                    "transaction_type": transaction_type,
                    "seller_country_code": seller_country_code,
                    "buyer_country_code": buyer_country_code,
                    "buyer_is_business": buyer_is_business,
                    "buyer_vat_id_validated": buyer_vat_id_validated,
                    "dispatch_country_code": dispatch_country_code,
                    "destination_country_code": destination_country_code,
                    "export_customs_confirmation": export_customs_confirmation,
                    "service_subject_to_general_b2b_rule": service_subject_to_general_b2b_rule,
                    "candidate_treatment": candidate_treatment,
                    "exemption_legal_basis": exemption_legal_basis,
                }
            )
        )
        return result.model_dump()

    @mcp.tool(name="ksef_add_source_document", annotations=DRAFT_MUTATION, structured_output=True)
    async def add_source_document(
        title: str,
        content: str,
        content_type: str = "text/plain",
        origin: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store a local source document and index it for advisory retrieval."""
        result = await ksef_add_source_document(
            input=AddSourceDocumentInput(
                title=title,
                content=content,
                content_type=content_type,
                origin=origin,
                metadata=metadata or {},
            ),
            storage=storage,
            settings=settings,
            embedding_client=embedding_client,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_search_source_documents", annotations=READ_LOCAL, structured_output=True)
    async def search_source_documents(
        query: str,
        limit: int = 5,
        search_mode: Literal["auto", "fts", "vector", "hybrid"] = "auto",
    ) -> dict[str, Any]:
        """Search local source documents; returned matches are advisory provenance only."""
        result = await ksef_search_source_documents(
            input=SearchSourceDocumentsInput(query=query, limit=limit, search_mode=search_mode),
            storage=storage,
            settings=settings,
            embedding_client=embedding_client,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_extract_invoice_source", annotations=READ_LOCAL, structured_output=True)
    async def extract_invoice_source(
        source_document_ids: list[str],
        draft_id: str | None = None,
        target_fields: list[str] | None = None,
        max_candidates: int = 20,
    ) -> dict[str, Any]:
        """Use a local LLM to propose source-backed invoice fields without mutating drafts."""
        result = await ksef_extract_invoice_source(
            input=ExtractInvoiceSourceInput(
                source_document_ids=source_document_ids,
                draft_id=draft_id,
                target_fields=target_fields or [],
                max_candidates=max_candidates,
            ),
            storage=storage,
            settings=settings,
            llm_client=llm_client,
        )
        return result.model_dump()

    @mcp.tool(
        name="ksef_attach_field_provenance",
        annotations=DRAFT_MUTATION,
        structured_output=True,
    )
    async def attach_field_provenance(
        draft_id: str,
        field_path: str,
        suggested_value: Any,
        source_document_id: str,
        confidence: float,
        extraction_method: str,
    ) -> dict[str, Any]:
        """Attach source-backed field provenance to a draft and require confirmation."""
        result = await ksef_attach_field_provenance(
            input=AttachFieldProvenanceInput(
                draft_id=draft_id,
                field_path=field_path,
                suggested_value=suggested_value,
                source_document_id=source_document_id,
                confidence=confidence,
                extraction_method=extraction_method,
            ),
            storage=storage,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_start_invoice_draft", annotations=DRAFT_MUTATION, structured_output=True)
    async def start_invoice_draft(
        seed: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        ctx: Context[Any, Any, Any] | None = None,
    ) -> dict[str, Any]:
        """Create an invoice draft and return the missing-field checklist."""
        result = await ksef_start_invoice_draft(
            input=DraftStartInput(
                seed=InvoiceDraftPatch.model_validate(seed) if seed is not None else None,
                source_document_ids=source_document_ids or [],
            ),
            storage=storage,
            settings=settings,
        )
        data = result.model_dump(mode="json")
        elicited = await _maybe_elicit_missing_draft_fields(
            ctx=ctx,
            draft_id=result.draft_id,
            missing_fields=result.missing_fields,
            storage=storage,
        )
        if elicited is None:
            return data
        if elicited.get("elicitation_applied") is True:
            data.update(
                {
                    "status": "ready" if elicited.get("ready_for_prepare") else "incomplete",
                    "missing_fields": elicited.get("missing_fields", result.missing_fields),
                    "ready_for_prepare": elicited.get("ready_for_prepare"),
                    "ambiguities": elicited.get("ambiguities", []),
                    "blocking_errors": elicited.get("blocking_errors", []),
                    "computed_preview": elicited.get("computed_preview"),
                }
            )
        data.update(_elicitation_metadata(elicited))
        return data

    @mcp.tool(name="ksef_update_invoice_draft", annotations=DRAFT_MUTATION, structured_output=True)
    async def update_invoice_draft(
        draft_id: str,
        patch: dict[str, Any],
        confirmations: dict[str, bool] | None = None,
        ctx: Context[Any, Any, Any] | None = None,
    ) -> dict[str, Any]:
        """Update an invoice draft with user-provided facts or confirmations."""
        result = await ksef_update_invoice_draft(
            input=DraftUpdateInput(
                draft_id=draft_id,
                patch=InvoiceDraftPatch.model_validate(patch),
                confirmations=confirmations or {},
            ),
            storage=storage,
        )
        data = result.model_dump(mode="json")
        elicited = await _maybe_elicit_missing_draft_fields(
            ctx=ctx,
            draft_id=draft_id,
            missing_fields=result.missing_fields,
            storage=storage,
        )
        if elicited is None:
            return data
        if elicited.get("elicitation_applied") is True:
            return elicited
        data.update(_elicitation_metadata(elicited))
        return data

    @mcp.tool(name="ksef_validate_invoice_draft", annotations=READ_LOCAL, structured_output=True)
    async def validate_invoice_draft(draft_id: str) -> dict[str, Any]:
        """Validate invoice draft completeness before XML preparation."""
        result = await ksef_validate_invoice_draft(
            input=DraftValidateInput(draft_id=draft_id),
            storage=storage,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_prepare_invoice", annotations=PREPARE, structured_output=True)
    async def prepare_invoice(draft_id: str) -> dict[str, Any]:
        """Build and validate invoice XML without sending; refuses until TEST readiness passes."""
        result = await ksef_prepare_invoice(
            input=PrepareInvoiceInput(draft_id=draft_id),
            settings=settings,
            storage=storage,
            gateway=gateway,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_render_invoice_pdf", annotations=DRAFT_MUTATION, structured_output=True)
    async def render_invoice_pdf(
        confirmation_token: str,
        output_path: str | None = None,
        ksef_reference_number: str | None = None,
        verification_url: str | None = None,
    ) -> dict[str, Any]:
        """Render a local KSeF-like PDF from prepared FA(3) XML without sending to KSeF."""
        result = await ksef_render_invoice_pdf(
            input=RenderInvoicePdfInput(
                confirmation_token=confirmation_token,
                output_path=output_path,
                ksef_reference_number=ksef_reference_number,
                verification_url=verification_url,
            ),
            settings=settings,
            storage=storage,
        )
        return result.model_dump()

    @mcp.tool(name="ksef_submit_invoice", annotations=SUBMIT, structured_output=True)
    async def submit_invoice(confirmation_token: str) -> dict[str, Any]:
        """
        Irreversibly issues a legally binding invoice to KSeF.
        Requires a confirmation_token from ksef_prepare_invoice.
        """
        result = await ksef_submit_invoice(
            input=SubmitInvoiceInput(confirmation_token=confirmation_token),
            settings=settings,
            storage=storage,
            gateway=gateway,
        )
        return result.model_dump()

    return mcp


def main() -> None:
    settings = load_settings()
    validate_runtime_settings(settings)
    storage = Storage(settings.ksef_ledger_db_path)
    mcp = create_mcp(settings=settings, storage=storage)
    transport: Literal["stdio", "streamable-http"] = (
        "streamable-http" if settings.mcp_transport is McpTransport.HTTP else "stdio"
    )
    mcp.run(transport=transport)


async def _maybe_elicit_missing_draft_fields(
    *,
    ctx: Context[Any, Any, Any] | None,
    draft_id: str,
    missing_fields: list[str],
    storage: Storage,
) -> dict[str, Any] | None:
    if not missing_fields or not _client_supports_form_elicitation(ctx):
        return None

    assert ctx is not None
    try:
        elicitation = await ctx.elicit(
            message=(
                "The invoice draft is missing required fields. Provide any common starter "
                "invoice facts you can confirm. Leave unknown or complex fields empty. "
                "Missing fields: " + ", ".join(missing_fields[:12])
            ),
            schema=DraftStarterElicitation,
        )
    except Exception as exc:
        return {
            "elicitation_supported": True,
            "elicitation_action": "error",
            "elicitation_applied": False,
            "elicitation_error": f"{type(exc).__name__}: {exc}",
        }

    if elicitation.action != "accept":
        return {
            "elicitation_supported": True,
            "elicitation_action": elicitation.action,
            "elicitation_applied": False,
        }

    try:
        patch_data = _elicited_starter_patch(elicitation.data)
        if not patch_data:
            return {
                "elicitation_supported": True,
                "elicitation_action": "accept",
                "elicitation_applied": False,
                "elicitation_error": "Elicitation did not include any supported starter fields.",
            }
        updated = await ksef_update_invoice_draft(
            input=DraftUpdateInput(
                draft_id=draft_id,
                patch=InvoiceDraftPatch.model_validate(patch_data),
                confirmations={},
            ),
            storage=storage,
        )
    except (ValueError, ValidationError) as exc:
        return {
            "elicitation_supported": True,
            "elicitation_action": "accept",
            "elicitation_applied": False,
            "elicitation_error": str(exc),
        }

    data = updated.model_dump(mode="json")
    data.update(
        {
            "elicitation_supported": True,
            "elicitation_action": "accept",
            "elicitation_applied": True,
            "elicitation_requested_fields": missing_fields[:12],
        }
    )
    return data


def _client_supports_form_elicitation(ctx: Context[Any, Any, Any] | None) -> bool:
    if ctx is None:
        return False
    try:
        session = ctx.session
    except Exception:
        return False
    client_params = getattr(session, "_client_params", None)
    capabilities = getattr(client_params, "capabilities", None)
    elicitation = getattr(capabilities, "elicitation", None)
    return getattr(elicitation, "form", None) is not None


def _elicited_starter_patch(data: DraftStarterElicitation) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    seller = _compact_mapping(
        {
            "name": data.seller_name,
            "nip": data.seller_nip,
            "country_code": data.seller_country_code,
            "address_line_1": data.seller_address_line_1,
            "address_line_2": data.seller_address_line_2,
        }
    )
    if seller:
        patch["seller"] = seller
    buyer = _compact_mapping(
        {
            "name": data.buyer_name,
            "identifier_type": data.buyer_identifier_type,
            "identifier_value": data.buyer_identifier_value,
            "country_code": data.buyer_country_code,
            "address_line_1": data.buyer_address_line_1,
            "address_line_2": data.buyer_address_line_2,
        }
    )
    if buyer:
        patch["buyer"] = buyer
    payment = _compact_mapping(
        {
            "method": data.payment_method,
            "due_date": data.payment_due_date,
        }
    )
    if payment:
        patch["payment"] = payment
    line = _compact_mapping(
        {
            "name": data.line_name,
            "unit": data.line_unit,
            "quantity": data.line_quantity,
            "unit_net_price": data.line_unit_net_price,
            "vat_rate": data.line_vat_rate,
        }
    )
    if line:
        patch["lines"] = [line]
    for field_name in ("invoice_number", "issue_date", "sale_date", "currency"):
        value = _clean_elicited_value(getattr(data, field_name))
        if value is not None:
            patch[field_name] = value
    return patch


def _compact_mapping(values: dict[str, Any]) -> dict[str, Any]:
    return {
        key: cleaned
        for key, value in values.items()
        if (cleaned := _clean_elicited_value(value)) is not None
    }


def _clean_elicited_value(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _elicitation_metadata(elicited: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in elicited.items()
        if key.startswith("elicitation_")
    }


def validate_runtime_settings(settings: Settings) -> None:
    errors = settings.http_transport_errors
    if errors:
        raise RuntimeError("Invalid KSeF MCP runtime settings: " + " ".join(errors))


def _http_auth_for_settings(
    settings: Settings,
) -> tuple[AuthSettings | None, JwksTokenVerifier | None, TransportSecuritySettings | None]:
    if settings.mcp_transport is not McpTransport.HTTP:
        return None, None, None

    validate_runtime_settings(settings)
    assert settings.oauth_issuer is not None
    assert settings.oauth_audience is not None
    assert settings.oauth_jwks_url is not None
    assert settings.mcp_public_url is not None

    return (
        AuthSettings.model_validate(
            {
                "issuer_url": settings.oauth_issuer,
                "resource_server_url": settings.mcp_public_url,
                "required_scopes": settings.oauth_required_scope_list,
            }
        ),
        JwksTokenVerifier(
            issuer=settings.oauth_issuer,
            audience=settings.oauth_audience,
            jwks_url=settings.oauth_jwks_url,
        ),
        TransportSecuritySettings(
            allowed_hosts=_http_allowed_hosts(settings),
            allowed_origins=[settings.mcp_public_url],
        ),
    )


def _http_allowed_hosts(settings: Settings) -> list[str]:
    hosts = {settings.mcp_http_host}
    if settings.mcp_public_url:
        parsed = urlparse(settings.mcp_public_url)
        if parsed.hostname:
            hosts.add(parsed.hostname)
    return sorted(host for host in hosts if host)


def _ksef_glossary() -> str:
    return """# KSeF Glossary

- KSeF: Polish National e-Invoice System.
- FA(3): Current structured invoice schema targeted by this server.
- UPO: Official receipt confirming KSeF processing.
- Session reference: KSeF online/batch session identifier.
- Element reference: Per-invoice reference returned during session submission.
- NIP: Polish tax identification number.
- REGON: Polish statistical business identifier.
- VAT whitelist: Official MF/KAS registry for domestic VAT status and bank-account checks.
- Advisory field: Suggested data that must be explicitly confirmed before prepare/submit.
"""


def _invoice_field_checklist() -> str:
    return """# Invoice Field Checklist

Required parties:
- seller.name
- seller.nip
- seller.country_code
- seller.address_line_1
- seller.address_line_2
- optional seller.gln for FA(3) seller address GLN
- optional seller.correspondence_address_line_1 with seller.correspondence_country_code for
  Podmiot1 AdresKoresp
- optional seller.correspondence_gln for the Podmiot1 correspondence address
- optional seller.vat_prefix for FA(3) PrefiksPodatnika
- optional seller.eori_number for FA(3) seller NrEORI
- optional seller.email and seller.phone for FA(3) seller DaneKontaktowe
- optional seller.taxpayer_status = liquidation, restructuring, bankruptcy, or inherited_enterprise
  for FA(3) StatusInfoPodatnika
- buyer.name except identifier-only simplified invoices
- buyer.identifier_type
- buyer.identifier_value unless identifier_type is None
- buyer.identifier_value must be empty when buyer.identifier_type is None
- buyer.identity_country_code when identifier_type is Other
- buyer.identity_country_code must be a supported FA(3) country code when identifier_type is Other
- buyer.country_code except identifier-only simplified invoices; still required for Other IDs
- buyer.address_line_1 except identifier-only simplified invoices; still required for Other IDs
- buyer.address_line_2 except identifier-only simplified invoices
- simplified invoices may omit buyer name/address only for Nip, VatUe, or None identity branches
- optional buyer.gln for FA(3) buyer address GLN
- optional buyer.correspondence_address_line_1 with buyer.correspondence_country_code for
  Podmiot2 AdresKoresp
- optional buyer.correspondence_gln for the Podmiot2 correspondence address
- optional buyer.eori_number for FA(3) buyer NrEORI
- optional buyer.customer_number for FA(3) NrKlienta
- optional buyer.buyer_id for FA(3) IDNabywcy
- optional buyer.email and buyer.phone for FA(3) buyer DaneKontaktowe
- buyer.jst_subordinate_unit when the buyer is a JST subordinate unit
- buyer.vat_group_member when the buyer belongs to a VAT group
- buyer.jst_subordinate_unit=true requires a Podmiot3 third party with role jst_recipient and
  identifier_type Nip or Internal
- buyer.vat_group_member=true requires a Podmiot3 third party with role vat_group_recipient and
  identifier_type Nip or Internal
- third_parties.*.name when Podmiot3 should appear
- third_parties.*.identifier_type when Podmiot3 should appear
- third_parties.*.identifier_value unless identifier_type is None
- third_parties.*.identifier_value must match FA(3) NIP shape when identifier_type is Nip
- third_parties.*.identifier_value must match NIP-00000 when identifier_type is Internal
- third_parties.*.identifier_value must match FA(3) EU VAT shape when identifier_type is VatUe
- third_parties.*.identity_country_code when identifier_type is Other
- third_parties.*.identity_country_code must be a supported FA(3) country code when identifier_type
  is Other
- third_parties.*.identifier_value must be 1 to 50 characters when identifier_type is Other
- third_parties.*.identifier_value and identity_country_code must be empty when identifier_type
  is None
- third_parties.*.role or other_role=true when Podmiot3 should appear
- third_parties.*.role_description when other_role=true
- third_parties.*.role and other_role=true are mutually exclusive
- third_parties.*.share_percentage only when role is additional_buyer
- optional third_parties.*.gln for the Podmiot3 address GLN when an address is present
- optional third_parties.*.correspondence_address_line_1 / correspondence_country_code for
  Podmiot3 AdresKoresp; line_1 and country_code must be provided together
- optional third_parties.*.contacts.*.email and phone for Podmiot3 DaneKontaktowe; at most 3
  contact rows, and each row needs at least one channel
- authorized_subject.name when PodmiotUpowazniony should appear
- authorized_subject.nip when PodmiotUpowazniony should appear
- authorized_subject.country_code when PodmiotUpowazniony should appear
- authorized_subject.address_line_1 when PodmiotUpowazniony should appear
- authorized_subject.role = enforcement_authority, court_bailiff, or tax_representative when
  PodmiotUpowazniony should appear
- optional authorized_subject.gln for the PodmiotUpowazniony primary address
- optional authorized_subject.correspondence_address_line_1 with
  authorized_subject.correspondence_country_code for PodmiotUpowazniony AdresKoresp
- optional authorized_subject.correspondence_gln for the PodmiotUpowazniony correspondence address
- optional authorized_subject.email / authorized_subject.phone shorthand contact row
- optional authorized_subject.contacts.*.email and phone for explicit PodmiotUpowazniony
  DaneKontaktowe rows; at most 3 contact rows in total, and each explicit row needs at least one
  channel
- corrected_seller.name when Podmiot1K should appear
- corrected_seller.nip when Podmiot1K should appear
- corrected_seller.country_code when Podmiot1K should appear
- corrected_seller.address_line_1 when Podmiot1K should appear
- optional corrected_seller.gln for FA(3) Podmiot1K address GLN
- corrected_buyers.*.name when Podmiot2K should appear
- corrected_buyers.*.identifier_type when Podmiot2K should appear
- corrected_buyers.*.identifier_value unless identifier_type is None
- corrected_buyers.*.identity_country_code when identifier_type is Other
- corrected_buyers.*.buyer_id matching buyer.buyer_id when Podmiot2K should appear; corrected
  buyer identifiers must match current buyer identifiers
- optional corrected_buyers.*.gln for FA(3) Podmiot2K address GLN; address line/country must be
  provided with it
- attachment requires current KSeF attachment permission before prepare
- attachment.data_blocks.*.metadata when a text Zalacznik should appear
- attachment.data_blocks.*.paragraphs when a text Zalacznik block should appear
- attachment.data_blocks.*.tables.*.column_types when a table Zalacznik block should appear
- attachment.data_blocks.*.tables.*.rows when a table Zalacznik block should appear
- attachment.data_blocks.*.tables.*.rows cells must match column_types length
- attachment.data_blocks.*.tables.*.summary when numeric table cells are blank or "-"

Required invoice facts:
- invoice_number
- issue_date
- sale_date
- optional issue_place for FA(3) P_1M when the source states the invoice issue place
- optional billing_period_start when the invoice covers a period; sale_date remains required and
  becomes the period end, emitting OkresFa instead of P_6
- invoice_type = standard, simplified, advance, final, correction, tax_id_zero_correction,
  advance_correction, or final_correction for the current builder slice
- currency
- optional warehouse_documents.* for WZ document numbers linked to the invoice
- optional additional_descriptions.*.key/value/row_number for FA(3) DodatkowyOpis entries
- optional return_of_excise=true for FA(3) ZwrotAkcyzy when confirmed by source/user
- fp_invoice when this is an FP invoice
- related_party_transaction when TP applies
- cash_accounting when the invoice uses the cash-accounting procedure
- self_billing when the invoice uses self-billing
- simplified_procedure when the invoice uses the simplified procedure
- new_transport_supply.article_42_5_required and new_transport_supply.items.* when the invoice
  documents an intra-Community supply of a new means of transport. Each item requires
  available_from, row_number, and exactly one of land_vehicle_mileage, vessel_working_hours, or
  aircraft_working_hours; land vehicle items may include at most one of vin, body_number,
  chassis_number, or frame_number.
- optional transaction_conditions.contracts.*.contract_date / contract_number and
  transaction_conditions.orders.*.order_date / order_number when confirmed source documents list
  contract or order references; these emit WarunkiTransakcji and are not advance order rows
- optional transaction_conditions.lot_numbers.*, delivery_terms, contract_exchange_rate plus
  non-PLN contract_currency, and intermediary_entity when confirmed source documents list these
  transaction terms
- optional transaction_conditions.transports.* transport facts when confirmed source documents list
  shipment details: exactly one of transport_type or other_transport with
  other_transport_description, exactly one of cargo_type or other_cargo with
  other_cargo_description, and optional transport_order_number, packaging_unit,
  transport_start, transport_end, carrier_identity plus carrier_address, shipping_from,
  shipping_via, and shipping_to. These are source-confirmed facts, not inferred invoice
  requirements. Carrier identity and carrier address must be provided together.

Required lines:
- lines.*.name
- lines.*.unit
- lines.*.quantity
- one FA(3) row amount basis: lines.*.unit_net_price or lines.*.unit_price_gross, or
  explicit lines.*.net_amount, lines.*.vat_amount, and lines.*.gross_amount when the
  source gives final row totals
- lines.*.unit_net_price and lines.*.unit_price_gross are mutually exclusive
- lines.*.gross_amount must equal net_amount plus vat_amount when explicit totals are supplied
- advance order rows accept unit_price_gross as an input basis, converted to FA(3) net P_9AZ
  plus P_11NettoZ/P_11VatZ because the schema has no gross-unit order-row element
- optional summary_overrides.* for source-confirmed P_13/P_14/P_15 totals; total_gross must equal
  supplied summary net plus VAT buckets
- invoice_type=correction, advance_correction, or final_correction may use summary_overrides
  without lines for corrected summary totals; other invoice types still require rows or order data
- lines.*.vat_rate or lines.*.vat_treatment for ordinary VAT rows
- optional lines.*.sale_category for source-confirmed FA(3) P_12/P_12Z classification; it must
  match any supplied vat_rate or vat_treatment and is not used for margin, taxi_flat_rate, or
  special_xii rows
- use ksef_advise_vat_treatment for cross-border VAT pushback before setting
  lines.*.vat_treatment; suggestions are advisory and require user/accountant confirmation
- cross-border VAT facts: buyer country/status, supply kind, movement/place-of-supply facts,
  VIES validation for EU B2B where relevant, and export customs evidence for exports
- cross-border consumer VAT facts: OSS/IOSS, distance-sale, local-registration, destination
  VAT-rate, or consumer service place-of-supply evidence before draft mutation
- lines.*.tax_regime = margin when the line is invoiced under margin procedure
- lines.*.tax_regime = taxi_flat_rate with lines.*.vat_rate = 4 for taxi flat-rate rows
- lines.*.tax_regime = special_xii with lines.*.vat_rate_xii for special Title XII rows
- margin_procedure = travel_agency, used_goods, artworks, or collectibles_and_antiques when any
  line uses tax_regime=margin
- margin lines must not include lines.*.vat_rate or lines.*.vat_treatment
- special_xii lines must not include lines.*.vat_rate or lines.*.vat_treatment
- lines.*.vat_rate_xii is allowed only when tax_regime=special_xii
- supported lines.*.vat_treatment values: zero_domestic, zero_wdt, zero_export, exempt,
  reverse_charge, out_of_scope_outside_territory, out_of_scope_article_100
- supported lines.*.procedure values: WSTO_EE, IED, TT_D, I_42, I_63, B_SPV,
  B_SPV_DOSTAWA, B_MPV_PROWIZJA
- lines.*.procedure values I_42 and I_63 are not supported when invoice_type is advance or
  advance_correction
- lines.*.annex_15_marker=true when a confirmed source says the item/service is listed in Annex 15
- optional lines.*.supply_date when the standard/final/correction invoice row needs row-specific
  delivery/service date P_6A; do not use it for advance or advance_correction order rows
- optional lines.*.currency_exchange_rate for non-PLN standard/final/correction FA(3) rows that
  need row-level KursWaluty; do not use it for PLN invoices or advance order rows
- optional lines.*.unique_id, sku, gtin, pkwiu, cn, pkob, and excise_amount when these identifiers,
  classifications, or excise amounts should appear on the invoice/order row
- exactly one of vat_exemption.legal_basis_act, vat_exemption.legal_basis_eu_directive, or
  vat_exemption.legal_basis_other when any line uses vat_treatment=exempt
- lines.*.before_correction when a correction line represents state before correction
- lines.*.before_correction plus zero-value after rows when invoice_type is
  tax_id_zero_correction

Required payment:
- payment.method unless payment.settlement_status is paid or payment.other_method=true
- supported payment.method values are cash, card, voucher, check, credit, bank_transfer, mobile,
  or transfer as a bank_transfer alias
- payment.other_method=true plus payment.description when the payment method is outside the FA(3)
  standard method enum
- payment.due_date or payment.payment_terms.* with due_date or complete quantity/unit/
  starting_event description unless payment.settlement_status is paid
- payment.settlement_status = unpaid, paid, partial, or final_partial
- payment.payment_date when payment.settlement_status is paid
- payment.partial_payments.*.amount and payment_date when payment.settlement_status is partial or
  final_partial
- payment.partial_payments.*.method unless other_method=true; description is required when
  other_method=true
- payment.partial_payments.*.method uses the same supported method enum and transfer alias
- payment.bank_account when it should appear on the invoice or be verified
- optional payment.bank_accounts.* account_number/SWIFT/bank_name/account_description/
  own_bank_account_type for rich RachunekBankowy entries
- optional payment.factor_bank_accounts.* account_number/SWIFT/bank_name/account_description/
  own_bank_account_type for RachunekBankowyFaktora entries
- payment.discount_terms and payment.discount_amount together when skonto should appear
- optional payment.payment_link with IPKSeF query parameter for FA(3) LinkDoPlatnosci
- optional payment.ipksef matching the FA(3) IPKSeF identifier pattern
- payment.split_payment when the invoice should use split payment

Optional settlement adjustments:
- supported on standard, simplified, advance, correction, advance_correction, final, and
  final_correction invoices, plus tax_id_zero_correction zero-value corrections
- settlement.charges.*.amount and reason for FA(3) Rozliczenie/Obciazenia
- settlement.deductions.*.amount and reason for FA(3) Rozliczenie/Odliczenia
- settlement.amount_due or settlement.amount_to_settle only when explicitly confirmed and equal to
  the computed gross total plus charges minus deductions

Optional footer:
- footer.additional_informations.* for FA(3) Stopka/Informacje footer text
- footer.registries.*.full_name/KRS/REGON/BDO for FA(3) Stopka/Rejestry registry rows

Conditional fields:
- exchange_rate.rate when currency is not PLN
- exchange_rate.source when currency is not PLN
- exchange_rate.table_no when available
- exchange_rate.effective_date when currency is not PLN
- exchange_rate.confirmed_basis when currency is not PLN
- advance_payments.*.payment_date when invoice_type is advance
- advance_payments.*.amount when invoice_type is advance
- advance_payments.*.currency_exchange_rate when invoice_type is advance and currency is not PLN
- sum(advance_payments.*.amount) must match the draft gross total when invoice_type is advance
- optional advance_order_total for source-confirmed FA(3) Zamowienie/WartoscZamowienia on
  advance or advance_correction invoices with order rows; it must be greater than zero, is blocked
  for rowless summary corrections, and does not change P_15Z
- advance_invoice_references.*.ksef_id or outside_ksef=true plus invoice_number when
  invoice_type is final
- advance_invoice_references.*.deduction_amount and deduction_reason together when a prior advance
  should reduce the final settlement amount
- correction_reason when invoice_type is a correction type
- corrected_invoice_references.*.issue_date when invoice_type is a correction type
- corrected_invoice_references.*.invoice_number when invoice_type is a correction type
- corrected_invoice_references.*.ksef_id or outside_ksef=true when invoice_type is a correction
  type
- corrected_invoice_period when invoice_type is a correction type and the corrected invoice period
  should appear
- corrected_invoice_number_override when invoice_type is a correction type and the corrected
  invoice number override should appear
- advance_amount_before_correction when invoice_type is advance_correction or final_correction and
  the source provides the advance/final-settlement amount before correction
- advance_currency_exchange_rate_before_correction when invoice_type is advance_correction or
  final_correction,
  currency is not PLN, and advance_amount_before_correction is supplied
- corrected_seller or corrected_buyers with an original wrong NIP when invoice_type is
  tax_id_zero_correction

Safety:
- Before rare or non-standard invoice paths, call ksef_get_capabilities and refuse unsupported
  cases instead of trying to produce partial FA(3) XML.
- Any advisory field from source search, official lookup, RAG, or LLM extraction blocks prepare
  until explicitly confirmed through ksef_update_invoice_draft(confirmations={field: true}).
"""


def _seller_profile(settings: Settings) -> str:
    path = settings.seller_profile_path
    if not path.exists():
        return f"Seller profile not found at {path}."
    lines = path.read_text(encoding="utf-8").splitlines()
    redacted = []
    sensitive_markers = ("account", "bank", "iban", "token", "password", "secret", "key")
    for line in lines:
        key = line.split(":", 1)[0].strip().lower()
        if any(marker in key for marker in sensitive_markers):
            redacted.append(f"{line.split(':', 1)[0]}: [redacted]")
        else:
            redacted.append(line)
    return "\n".join(redacted)


def _knowledge_sources(storage: Storage) -> str:
    documents = [
        {
            "source_document_id": document.source_document_id,
            "title": document.title,
            "content_type": document.content_type,
            "origin": document.origin,
            "metadata": document.metadata,
            "created_at": document.created_at.isoformat(),
            "updated_at": document.updated_at.isoformat(),
        }
        for document in storage.list_source_documents()
    ]
    return json.dumps({"sources": documents}, ensure_ascii=False, indent=2)


def _first_use_checklist() -> str:
    return """# First Use Checklist

Use this sequence for a personal/local first run. Keep `KSEF_ENV=test` and
`KSEF_ALLOW_PROD=false` until the TEST readiness and first invoice flow are proven. Claude Desktop
uses stdio, so it does not need remote OAuth or a public URL.

Terminal preflight before opening Claude Desktop:

```bash
mkdir -p data
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-template --format markdown \
  > data/manual_smoke_evidence.md
cp seller_profile.example.yaml seller_profile.yaml
# Edit seller_profile.yaml now and replace every REPLACE_WITH_* placeholder before preflight.
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-claude-config-preview
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-local-preflight \
  --seed docs/examples/first_standard_invoice_seed.example.json
```

The config preview must report `secrets_included=false`, `writes_files=false`,
`network_used=false`, and `ksef_touched=false`. The local preflight must report
`network_used=false`, `ksef_touched=false`, `live_submit_attempted=false`, and
`test_readiness_attempted=false`. If `seller_profile.yaml` still contains copied placeholders,
`ksef-mcp-config-check` and `ksef-mcp-local-preflight` must fail. Edit `seller_profile.yaml`
locally; it can contain private seller and payment data and must not be committed. Do not paste
real tokens, certificate passwords, REGON API keys, NIPs, or customer data into Claude Desktop
config; keep `KSEF_TOKEN` in the project `.env` file.

Optional terminal checks before the first real MCP draft:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-readiness-smoke
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-first-draft-dry-run \
  --seed docs/examples/first_standard_invoice_seed.example.json
```

If `KSEF_TEST_NIP` equals `KSEF_NIP`, pass `--use-real-nip-ack` or set
`KSEF_ALLOW_REAL_NIP_IN_TEST=true` only after accepting that TEST data uses a real identifier. The
first-draft dry-run should return `ready_for_prepare=true`, `missing_fields=[]`,
`blocking_errors=[]`, and `network_used=false`.

Inside Claude Desktop after the server is connected:

1. Call `ksef_session_status` and verify `env=test`, the intended NIP, selected auth mode, and
   production sends disabled.
2. Call `ksef_test_connection_check`. This is the readiness gate for the configured TEST NIP,
   auth mode, SDK version, and KSeF API version.
   The same live TEST readiness path can also be run from a terminal with
   `ksef-mcp-test-readiness-smoke`.
3. Start a draft with `ksef_start_invoice_draft` only after you know the source data: seller,
   buyer, invoice number, dates, line amounts, currency, payment terms, and any special VAT or
   legal basis facts.
4. Use `ksef_validate_invoice_draft` until `ready_for_prepare=true`, `missing_fields=[]`, and
   `blocking_errors=[]`.
5. Only then call `ksef_prepare_invoice`. It builds XML and creates a confirmation token but does
   not submit the invoice.
6. Do not call `ksef_submit_invoice` until you explicitly intend a TEST or production send and
   have reviewed the prepared preview and confirmation token.

Evidence hygiene:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-evidence-check \
  --path data/manual_smoke_evidence.md
```

Do not paste raw smoke JSON, KSeF tokens, certificate material, OAuth bearer tokens, real NIPs,
invoice XML, UPO XML, or customer data into notes. Record summarized pass/fail booleans and
redacted references only.
"""


def _issue_invoice_prompt(*, seller_hint: str, buyer_hint: str) -> str:
    return f"""Use the KSeF MCP tools to issue an invoice safely.

1. Start with ksef_session_status and ksef_test_connection_check if TEST readiness is missing.
2. Call ksef_get_capabilities when the requested invoice has any rare FA(3), attachment,
   correction, cross-border, or non-standard tax shape; refuse unsupported cases explicitly.
3. Gather seller, buyer, line, payment, VAT, currency, and source facts.
4. Use ksef_lookup_counterparty, ksef_lookup_exchange_rate, and source-document tools only as
   advisory inputs; attach provenance where useful.
5. For every non-PLN draft, call ksef_advise_exchange_rate_basis before setting exchange_rate.
   Use basis_type=invoice_issue_before_tax_obligation only when the invoice is issued before
   the VAT obligation date; otherwise use tax_obligation_date, or sale_date only when the sale
   date is confirmed to be the VAT obligation date under the general rule. Copy the returned
   rate, table_no, effective_date, source, and confirmed_basis into the draft only after explicit
   user/accountant confirmation.
6. Create or update a draft with ksef_start_invoice_draft and ksef_update_invoice_draft.
7. Run ksef_validate_invoice_draft and ask the user for every missing or unconfirmed field.
8. Call ksef_prepare_invoice only when ready; show the preview and confirmation_token.
9. Call ksef_submit_invoice only after explicit user approval.

Seller hint: {seller_hint or "none"}
Buyer hint: {buyer_hint or "none"}
"""


def _first_use_setup_prompt() -> str:
    return """You are guiding the first personal use of this KSeF MCP server.

First, read `ksef://first-use-checklist` and follow its order. Keep the workflow TEST-first until
readiness is proven. Use `ksef_session_status` to inspect the current environment and production
send state, then use `ksef_test_connection_check` to establish TEST readiness before any prepare.
If the TEST NIP equals the configured real NIP, require explicit real-NIP acknowledgment before the
readiness check.

For the first invoice, push back for source data instead of guessing. Ask for the seller profile,
buyer/counterparty identity, invoice number, issue/sale dates, line names, quantities, units,
amount basis, currency, exchange rate, VAT treatment, payment terms, and any special legal basis or
procedure facts. For cross-border or non-PLN cases, require explicit currency, exchange rate, VAT
treatment, VIES/export/OSS/IOSS/place-of-supply facts as applicable, and user/accountant
confirmation.

Use local/source tools in this order:
1. `ksef_get_capabilities` to explain supported and refused invoice branches.
2. `ksef_add_source_document`, `ksef_search_source_documents`, and
   `ksef_extract_invoice_source` when source documents are available.
3. `ksef_start_invoice_draft` with only known facts. For the first standard-invoice walkthrough,
   use `docs/examples/first_standard_invoice_seed.example.json` as the source shape.
4. `ksef_update_invoice_draft` to add missing facts or confirmations.
5. `ksef_validate_invoice_draft` until ready.

Do not call `ksef_prepare_invoice` until `ready_for_prepare=true`, `missing_fields=[]`, and
`blocking_errors=[]`, and do not call ksef_submit_invoice unless the user explicitly approves a
send after reviewing the prepared invoice and confirmation token.
"""


def _monthly_review_prompt(*, month: int, year: int, role: str) -> str:
    return f"""Review KSeF invoices for {year:04d}-{month:02d}.

Use ksef_list_invoices with role={role!r}. Stay read-only. Summarize totals, counterparties,
missing UPO/status follow-ups, unusual currencies, and anomalies. Fetch invoice XML only when the
user asks for detail or when metadata is insufficient. Supported roles are sales, purchase,
third_subject, and authorized_subject.
"""


def _explain_vat_treatment_prompt(transaction_summary: str) -> str:
    return f"""Explain possible VAT treatment for this transaction:

{transaction_summary}

Start with ksef_advise_vat_treatment to identify missing facts or advisory candidate fields. Use
ksef_search_source_documents and official lookup tools where relevant. Treat the result as advisory,
cite source document ids or official source URLs, and ask the user/accountant to confirm the
selected VAT treatment before it is attached to a draft.

Supported draft vat_treatment values are zero_domestic, zero_wdt, zero_export, exempt,
reverse_charge, out_of_scope_outside_territory, and out_of_scope_article_100. If the selected
treatment is exempt, also ask for exactly one confirmed exemption legal basis for
vat_exemption.legal_basis_act, vat_exemption.legal_basis_eu_directive, or
vat_exemption.legal_basis_other.
"""


def _extract_invoice_source_prompt(source_document_id: str | None) -> str:
    scope = (
        f"source_document_id={source_document_id}"
        if source_document_id
        else "the relevant source documents"
    )
    return f"""Extract candidate invoice facts from {scope}.

Use ksef_search_source_documents to find evidence. If a local LLM is configured, use
ksef_extract_invoice_source to propose seller, buyer, line, payment, VAT, currency, and due-date
fields with confidence and provenance. Do not mark suggestions confirmed. Use
ksef_attach_field_provenance for source-backed suggestions, then ask the user to confirm before
preparation.
"""
