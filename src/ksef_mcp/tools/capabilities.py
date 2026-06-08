from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CapabilityStatus = Literal["supported", "advisory", "unsupported", "manual_required"]


class CapabilityEntry(BaseModel):
    key: str
    status: CapabilityStatus
    title: str
    summary: str
    related_tools: list[str] = Field(default_factory=list)
    required_facts: list[str] = Field(default_factory=list)
    limits: list[str] = Field(default_factory=list)


class KsefCapabilitiesOutput(BaseModel):
    ok: bool = True
    capability_schema_version: str = "1"
    server_scope: str
    supported_invoice_types: list[str]
    supported_transports: list[str]
    supported_read_tools: list[str]
    supported_write_tools: list[str]
    supported_resources: list[str]
    safety_gates: list[CapabilityEntry]
    invoice_capabilities: list[CapabilityEntry]
    advisory_capabilities: list[CapabilityEntry]
    hard_refusals: list[CapabilityEntry]
    manual_smokes_pending: list[str]
    advisory_state_rule: str


async def ksef_get_capabilities() -> KsefCapabilitiesOutput:
    """Return deterministic server capabilities for model-side planning."""
    return KsefCapabilitiesOutput(
        server_scope=(
            "Single-tenant Polish KSeF MCP server for FA(3) TEST-first invoice "
            "read, draft, prepare, and explicitly confirmed submit workflows."
        ),
        supported_invoice_types=[
            "standard",
            "simplified",
            "advance",
            "final",
            "correction",
            "tax_id_zero_correction",
            "advance_correction",
            "final_correction",
        ],
        supported_transports=["stdio", "streamable-http-with-external-oauth"],
        supported_read_tools=[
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
            "ksef_search_source_documents",
            "ksef_extract_invoice_source",
        ],
        supported_write_tools=[
            "ksef_add_source_document",
            "ksef_attach_field_provenance",
            "ksef_start_invoice_draft",
            "ksef_update_invoice_draft",
            "ksef_prepare_invoice",
            "ksef_render_invoice_pdf",
            "ksef_submit_invoice",
        ],
        supported_resources=[
            "ksef://fa3-schema",
            "ksef://ksef-glossary",
            "ksef://invoice-field-checklist",
            "ksef://capabilities",
            "ksef://seller-profile",
            "ksef://knowledge-sources",
            "ksef://first-use-checklist",
        ],
        safety_gates=[
            CapabilityEntry(
                key="first_use_preflight_commands",
                status="supported",
                title="TEST-first preflight commands",
                summary=(
                    "Local terminal commands cover redacted desktop config preview, local stdio "
                    "preflight, TEST readiness, first-draft dry-run, optional guarded TEST submit, "
                    "and no-network remote HTTP/OAuth preflight before manual external gates."
                ),
                related_tools=[
                    "ksef-mcp-claude-config-preview",
                    "ksef-mcp-local-preflight",
                    "ksef-mcp-test-readiness-smoke",
                    "ksef-mcp-first-draft-dry-run",
                    "ksef-mcp-test-submit-smoke",
                    "ksef-mcp-remote-preflight",
                ],
                required_facts=[
                    "TEST NIP and KSeF auth material for live TEST readiness",
                    "seller_profile.yaml before first draft defaults are expected",
                    "OAuth issuer, audience, JWKS URL, and scope before remote HTTP smoke",
                ],
                limits=[
                    "local and remote preflight commands do not prove Claude Desktop, hosted URL, "
                    "OAuth provider login, or live KSeF credentials",
                ],
            ),
            CapabilityEntry(
                key="test_readiness_gate",
                status="supported",
                title="TEST readiness before prepare",
                summary=(
                    "When enabled, ksef_prepare_invoice refuses to build XML until "
                    "ksef_test_connection_check has succeeded for the current NIP, auth mode, "
                    "and API context."
                ),
                related_tools=["ksef_session_status", "ksef_test_connection_check"],
                required_facts=["configured TEST NIP", "token or certificate auth context"],
            ),
            CapabilityEntry(
                key="mcp_form_elicitation_starter_fields",
                status="supported",
                title="MCP form elicitation for starter draft fields",
                summary=(
                    "When the MCP client advertises form elicitation, start/update draft tools "
                    "can ask once for a bounded set of common non-secret primitive starter "
                    "invoice fields and apply accepted values through the normal draft patch path."
                ),
                related_tools=[
                    "ksef_start_invoice_draft",
                    "ksef_update_invoice_draft",
                ],
                required_facts=[
                    "client supports MCP form elicitation",
                    "common seller, buyer, invoice, payment, and one-line starter facts",
                ],
                limits=[
                    "complex nested fields and repeated rows beyond the starter form continue "
                    "through structured missing_fields",
                ],
            ),
            CapabilityEntry(
                key="prepare_submit_split",
                status="supported",
                title="Prepare and submit are separate",
                summary=(
                    "ksef_prepare_invoice creates a short-lived confirmation token. "
                    "ksef_render_invoice_pdf can render that prepared XML locally without "
                    "contacting KSeF. ksef_submit_invoice is the only tool that sends to "
                    "KSeF and consumes that token."
                ),
                related_tools=[
                    "ksef_prepare_invoice",
                    "ksef_render_invoice_pdf",
                    "ksef_submit_invoice",
                ],
                required_facts=["explicit user approval before submit"],
            ),
            CapabilityEntry(
                key="prod_send_gate",
                status="supported",
                title="Production send opt-in",
                summary=(
                    "Production sends require KSEF_ENV=prod plus KSEF_ALLOW_PROD=true; "
                    "TEST remains the safe default."
                ),
                related_tools=["ksef_submit_invoice"],
            ),
            CapabilityEntry(
                key="advisory_confirmation_gate",
                status="supported",
                title="Advisory facts block prepare until confirmed",
                summary=(
                    "Source extraction, official lookups, RAG, local LLM output, exchange "
                    "rates, and VAT treatment suggestions stay unconfirmed until the user "
                    "confirms the field."
                ),
                related_tools=[
                    "ksef_attach_field_provenance",
                    "ksef_update_invoice_draft",
                    "ksef_validate_invoice_draft",
                ],
            ),
        ],
        invoice_capabilities=[
            CapabilityEntry(
                key="standard_and_simplified_invoices",
                status="supported",
                title="Standard and simplified FA(3) invoices",
                summary=(
                    "Standard invoices and UPR simplified invoices are supported, including "
                    "identifier-only simplified buyer branches for NIP, EU VAT, and no-ID."
                ),
                related_tools=["ksef_start_invoice_draft", "ksef_prepare_invoice"],
            ),
            CapabilityEntry(
                key="advance_final_and_corrections",
                status="supported",
                title="Advance, final, and correction invoices",
                summary=(
                    "PLN and confirmed foreign-currency advance, final settlement, ordinary "
                    "correction, tax-ID zero correction, advance-correction, and "
                    "final-correction invoices are supported, including generic settlement "
                    "charges/deductions where FA(3) exposes Rozliczenie."
                ),
                related_tools=["ksef_validate_invoice_draft", "ksef_prepare_invoice"],
                limits=[
                    "rowless summary correction requires invoice_type=correction "
                    "or advance_correction or final_correction",
                ],
            ),
            CapabilityEntry(
                key="party_variants",
                status="supported",
                title="Buyer, Podmiot3, and authorized-subject variants",
                summary=(
                    "The draft model supports domestic no-ID buyers, seller/buyer metadata, "
                    "Podmiot3 role and identity branches, and PodmiotUpowazniony roles for "
                    "enforcement authority, court bailiff, and tax representative."
                ),
                related_tools=["ksef_validate_invoice_draft", "ksef_prepare_invoice"],
                limits=[
                    "corrected_buyers through Podmiot2K must keep the same buyer identifier "
                    "and use matching buyer_id linkage",
                    "third_parties contacts are limited to the FA(3) maximum of 3 rows",
                    "authorized_subject email/phone shorthand plus contacts are limited to "
                    "the FA(3) maximum of 3 rows",
                ],
            ),
            CapabilityEntry(
                key="fa3_line_tax_variants",
                status="supported",
                title="FA(3) line tax variants",
                summary=(
                    "Numeric VAT rates, zero/WDT/export/exempt/reverse-charge/out-of-scope "
                    "treatments, source-confirmed sale categories, margin, taxi flat-rate, "
                    "special Title XII, GTU, Annex 15, and supported procedure markers are "
                    "mapped deterministically."
                ),
                related_tools=["ksef_advise_vat_treatment", "ksef_prepare_invoice"],
            ),
            CapabilityEntry(
                key="attachments_text_tables",
                status="supported",
                title="FA(3) text/table attachments",
                summary=(
                    "Zalacznik data blocks with metadata, paragraphs, and typed tables are "
                    "supported after the KSeF attachment-permission check passes."
                ),
                related_tools=["ksef_check_attachment_permission", "ksef_prepare_invoice"],
                limits=["arbitrary binary attachments are not supported"],
            ),
        ],
        advisory_capabilities=[
            CapabilityEntry(
                key="vat_treatment_advisory",
                status="advisory",
                title="VAT treatment pushback",
                summary=(
                    "The server can ask for cross-border VAT facts and suggest supported "
                    "draft vat_treatment values, but the result requires user/accountant "
                    "confirmation."
                ),
                related_tools=["ksef_advise_vat_treatment", "ksef_lookup_counterparty"],
                required_facts=[
                    "buyer country and business/consumer status",
                    "goods movement or service place-of-supply facts",
                    "VIES validation where relevant",
                    "export customs evidence where relevant",
                    "exemption legal basis where relevant",
                    "OSS/IOSS, destination VAT rate, or local-registration facts for "
                    "cross-border consumer transactions",
                ],
            ),
            CapabilityEntry(
                key="exchange_rate_lookup",
                status="advisory",
                title="NBP exchange-rate lookup",
                summary=(
                    "Official NBP rates can be fetched for raw table dates. A separate "
                    "basis helper can suggest the VAT art. 31a prior-table date for "
                    "sale date, tax-obligation date, or pre-obligation invoice issue date, "
                    "but the selected basis must still be confirmed before non-PLN draft use."
                ),
                related_tools=[
                    "ksef_lookup_exchange_rate",
                    "ksef_advise_exchange_rate_basis",
                ],
                required_facts=[
                    "currency",
                    "basis date",
                    "whether the date is sale date, tax-obligation date, or invoice issue "
                    "before tax obligation",
                ],
            ),
            CapabilityEntry(
                key="counterparty_lookup",
                status="advisory",
                title="Counterparty enrichment",
                summary=(
                    "MF whitelist, VIES, KRS, and optional GUS REGON lookups return current "
                    "register candidates and provenance without mutating drafts."
                ),
                related_tools=["ksef_lookup_counterparty"],
            ),
            CapabilityEntry(
                key="source_document_extraction",
                status="advisory",
                title="Source-document extraction",
                summary=(
                    "SQLite FTS/vector search and optional local LLM extraction can propose "
                    "source-backed invoice fields; suggestions are never auto-confirmed."
                ),
                related_tools=[
                    "ksef_add_source_document",
                    "ksef_search_source_documents",
                    "ksef_extract_invoice_source",
                    "ksef_attach_field_provenance",
                ],
            ),
        ],
        hard_refusals=[
            CapabilityEntry(
                key="advance_order_i_42_i_63",
                status="unsupported",
                title="I_42/I_63 on advance order rows",
                summary=(
                    "FA(3) advance and advance-correction order rows do not support the "
                    "I_42/I_63 procedure markers in the current deterministic builder."
                ),
                related_tools=["ksef_validate_invoice_draft", "ksef_prepare_invoice"],
            ),
            CapabilityEntry(
                key="advance_order_supply_date",
                status="unsupported",
                title="Supply date on advance order rows",
                summary=(
                    "lines.*.supply_date maps to standard/final/correction invoice rows only; "
                    "advance order rows have no corresponding field."
                ),
                related_tools=["ksef_validate_invoice_draft", "ksef_prepare_invoice"],
            ),
            CapabilityEntry(
                key="advance_order_line_currency_exchange_rate",
                status="unsupported",
                title="Line exchange rate on advance order rows",
                summary=(
                    "Row-level KursWaluty is supported on non-PLN standard/final/correction "
                    "invoice rows only, not advance order rows."
                ),
                related_tools=["ksef_validate_invoice_draft", "ksef_prepare_invoice"],
            ),
            CapabilityEntry(
                key="rowless_summary_non_correction",
                status="unsupported",
                title="Rowless summary outside supported correction types",
                summary=(
                    "summary_overrides can replace lines only for invoice_type=correction "
                    "or advance_correction or final_correction. Other invoice types still "
                    "require invoice rows or order rows."
                ),
                related_tools=["ksef_validate_invoice_draft", "ksef_prepare_invoice"],
            ),
            CapabilityEntry(
                key="arbitrary_binary_attachments",
                status="unsupported",
                title="Arbitrary binary attachments",
                summary=(
                    "The current attachment slice supports FA(3) structured text/table "
                    "data blocks, not arbitrary binary payloads or external file uploads."
                ),
                related_tools=["ksef_check_attachment_permission", "ksef_prepare_invoice"],
            ),
        ],
        manual_smokes_pending=[
            "Claude Desktop stdio connection",
            "live TEST readiness smoke with real credentials",
            "live TEST invoice send smoke with real credentials",
            "live HTTP OAuth smoke with hosted URL and OAuth provider",
        ],
        advisory_state_rule=(
            "Official lookup, RAG, local LLM, VAT, and exchange-rate outputs are advisory and "
            "never auto-confirmed; a user confirmation is required before prepare."
        ),
    )
