from __future__ import annotations

import re
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from ksef_mcp.draft.models import (
    LINE_SALE_CATEGORY_RATES,
    LINE_SALE_CATEGORY_TREATMENTS,
    AdditionalDescription,
    AttachmentDataBlock,
    AttachmentTable,
    AuthorizedSubject,
    BlockingError,
    CorrectedBuyer,
    CorrectedSeller,
    DraftValidationResult,
    FooterRegistryEntry,
    InvoiceDraft,
    InvoiceFooter,
    InvoiceLine,
    InvoicePreview,
    InvoiceSummaryOverrides,
    NewTransportMeansItem,
    Party,
    Payment,
    PaymentBankAccount,
    PaymentPartialPayment,
    PaymentTerm,
    SettlementEntry,
    ThirdParty,
    TransactionAddress,
    TransactionCarrierIdentity,
    TransactionConditions,
    TransactionTransportDetails,
    VatExemption,
    money,
)
from ksef_mcp.draft.payment_identifiers import is_valid_ipksef, payment_link_ipksef
from ksef_mcp.identifiers import (
    is_valid_fa3_country_code,
    is_valid_fa3_eu_vat_id,
    is_valid_fa3_internal_id,
    is_valid_fa3_nip,
    is_valid_fa3_other_id,
    normalize_nip,
)

ZERO_VAT_TREATMENTS = {"zero_domestic", "zero_wdt", "zero_export"}
NON_NUMERIC_VAT_TREATMENTS = {
    "exempt",
    "reverse_charge",
    "out_of_scope_outside_territory",
    "out_of_scope_article_100",
}
CORRECTION_INVOICE_TYPES = {
    "correction",
    "tax_id_zero_correction",
    "advance_correction",
    "final_correction",
}
TAX_ID_ZERO_CORRECTION_TYPES = {"tax_id_zero_correction"}
SETTLEMENT_ADJUSTMENT_INVOICE_TYPES = {
    "standard",
    "simplified",
    "advance",
    "correction",
    "tax_id_zero_correction",
    "advance_correction",
    "final",
    "final_correction",
}
FA3_PAYMENT_METHODS = {
    "cash",
    "card",
    "voucher",
    "check",
    "credit",
    "bank_transfer",
    "mobile",
}
PAYMENT_METHOD_ALIASES = {
    "transfer": "bank_transfer",
    "bank_transfer": "bank_transfer",
}
PUBLIC_BUYER_MARKER_THIRD_PARTY_ROLES = (
    ("jst_subordinate_unit", "jst_recipient"),
    ("vat_group_member", "vat_group_recipient"),
)
PUBLIC_BUYER_MARKER_IDENTIFIER_TYPES = {"Nip", "Internal"}
ORDER_LINE_INVOICE_TYPES = {"advance", "advance_correction"}
ORDER_UNSUPPORTED_LINE_PROCEDURES = {"I_42", "I_63"}
LINE_DETAIL_MIN_DATE = date(2006, 1, 1)
LINE_DETAIL_MAX_DATE = date(2050, 1, 1)
LINE_DETAIL_MAX_LENGTH = 50
LINE_DETAIL_GTIN_MAX_LENGTH = 20
TRANSACTION_TRANSPORT_MIN_UTC = datetime(2021, 10, 1, 0, 0, 0, tzinfo=UTC)
TRANSACTION_TRANSPORT_MAX_UTC = datetime(2050, 1, 1, 23, 59, 59, tzinfo=UTC)
WARSAW_TIMEZONE = ZoneInfo("Europe/Warsaw")
KRS_PATTERN = re.compile(r"^\d{10}$")
REGON_PATTERN = re.compile(r"^(\d{9}|\d{14})$")
SUMMARY_NET_TOTAL_FIELDS = (
    "base_rate_net_total",
    "first_reduced_rate_net_total",
    "second_reduced_rate_net_total",
    "taxi_flat_rate_net_total",
    "special_procedure_xii_net_total",
    "zero_rate_domestic_total",
    "zero_rate_wdt_total",
    "zero_rate_export_total",
    "exempt_total",
    "out_of_territory_total",
    "article_100_services_total",
    "reverse_charge_total",
    "margin_total",
)
SUMMARY_VAT_TOTAL_FIELDS = (
    "base_rate_vat_total",
    "first_reduced_rate_vat_total",
    "second_reduced_rate_vat_total",
    "taxi_flat_rate_vat_total",
    "special_procedure_xii_vat_total",
)
SUMMARY_VAT_TOTAL_PLN_FIELDS = (
    "base_rate_vat_total_pln",
    "first_reduced_rate_vat_total_pln",
    "second_reduced_rate_vat_total_pln",
    "taxi_flat_rate_vat_total_pln",
)
SUMMARY_TOTAL_FIELDS = (
    *SUMMARY_NET_TOTAL_FIELDS,
    *SUMMARY_VAT_TOTAL_FIELDS,
    *SUMMARY_VAT_TOTAL_PLN_FIELDS,
    "total_gross",
)


def validate_draft(draft: InvoiceDraft) -> DraftValidationResult:
    missing: list[str] = []
    blocking: list[BlockingError] = []

    _require_party("seller", draft.seller, missing, require_identifier=False)
    _require_party(
        "buyer",
        draft.buyer,
        missing,
        require_identifier=True,
        require_name_address=draft.invoice_type != "simplified",
    )
    if draft.invoice_type == "simplified" and draft.buyer is not None:
        _require_simplified_other_buyer_address(draft.buyer, missing)
    _validate_seller_party(draft.seller, missing, blocking)
    _validate_buyer_party(draft.buyer, missing, blocking)
    if (
        draft.buyer is not None
        and draft.buyer.identifier_type == "None"
        and draft.buyer.identifier_value
    ):
        blocking.append(
            BlockingError(
                code="invalid_buyer_identifier",
                field="buyer.identifier_value",
                message=(
                    "buyer.identifier_value must be empty when buyer.identifier_type is None."
                ),
            )
        )

    if not draft.invoice_number:
        missing.append("invoice_number")
    if draft.issue_date is None:
        missing.append("issue_date")
    if draft.sale_date is None:
        missing.append("sale_date")
    if not draft.lines and not _is_rowless_summary_correction(draft):
        missing.append("lines")
    if draft.payment is None:
        missing.append("payment")
    else:
        if (
            draft.payment.settlement_status != "paid"
            and not draft.payment.method
            and not draft.payment.other_method
        ):
            missing.append("payment.method")
        if (
            draft.payment.settlement_status != "paid"
            and draft.payment.due_date is None
            and not draft.payment.payment_terms
        ):
            missing.append("payment.due_date")

    for index, line in enumerate(draft.lines):
        prefix = f"lines.{index}"
        if not line.name:
            missing.append(f"{prefix}.name")
        if not line.unit:
            missing.append(f"{prefix}.unit")
        if line.quantity is None:
            missing.append(f"{prefix}.quantity")
        if (
            line.vat_rate is None
            and not line.vat_treatment
            and not line.sale_category
            and line.tax_regime not in {"margin", "special_xii"}
        ):
            missing.append(f"{prefix}.vat_rate")
        _validate_line_amount_shape(draft, prefix, line, missing, blocking)
        _validate_line_vat_treatment(prefix, line, blocking)
        _validate_line_sale_category(prefix, line, blocking)
        _validate_line_procedure(draft, prefix, line, blocking)
        _validate_line_details(draft, prefix, line, blocking)
        _validate_line_currency_exchange_rate(draft, prefix, line, blocking)
        _validate_line_tax_regime(prefix, line, missing, blocking)
        _validate_line_margin(draft, prefix, line, missing, blocking)
        if line.before_correction and draft.invoice_type not in CORRECTION_INVOICE_TYPES:
            blocking.append(
                BlockingError(
                    code="invalid_correction_line",
                    field=f"{prefix}.before_correction",
                    message="before_correction rows are supported only for correction invoices.",
                )
            )

    _validate_vat_exemption(draft, missing, blocking)
    _validate_margin_procedure(draft, blocking)

    for index, third_party in enumerate(draft.third_parties):
        _validate_third_party(f"third_parties.{index}", third_party, missing, blocking)
    _validate_public_buyer_marker_third_parties(draft, missing)

    if (draft.corrected_seller is not None or draft.corrected_buyers) and (
        draft.invoice_type not in CORRECTION_INVOICE_TYPES
    ):
        blocking.append(
            BlockingError(
                code="invalid_corrected_party",
                field="invoice_type",
                message="corrected party data is supported only on correction invoices.",
            )
        )
    _validate_correction_metadata(draft, blocking)
    _validate_advance_correction_metadata(draft, blocking)

    if draft.authorized_subject is not None:
        _validate_authorized_subject(
            "authorized_subject",
            draft.authorized_subject,
            missing,
            blocking,
        )

    if draft.attachment is not None:
        _validate_attachment(draft, missing, blocking)

    _validate_transaction_conditions(draft, blocking)
    _validate_new_transport_supply(draft, blocking)
    _validate_common_body_metadata(draft, missing, blocking)
    _validate_summary_overrides(draft, missing, blocking)
    _validate_footer(draft.footer, blocking)

    if draft.currency.upper() != "PLN":
        if draft.exchange_rate is None:
            missing.extend(
                [
                    "exchange_rate.rate",
                    "exchange_rate.source",
                    "exchange_rate.effective_date",
                    "exchange_rate.confirmed_basis",
                ]
            )
        else:
            if draft.exchange_rate.rate is None:
                missing.append("exchange_rate.rate")
            if not draft.exchange_rate.source:
                missing.append("exchange_rate.source")
            if draft.exchange_rate.effective_date is None:
                missing.append("exchange_rate.effective_date")
            if not draft.exchange_rate.confirmed_basis:
                missing.append("exchange_rate.confirmed_basis")

    preview = compute_preview(draft) if draft.lines or draft.summary_overrides is not None else None
    _validate_payment(draft.payment, preview, missing, blocking)
    _validate_settlement_adjustments(draft, preview, missing, blocking)

    if draft.invoice_type == "advance":
        _validate_advance_invoice(draft, missing, blocking, preview)
    elif draft.invoice_type == "final":
        _validate_final_settlement_invoice(draft, missing, blocking)
    elif draft.invoice_type == "correction":
        _validate_correction_invoice(draft, missing, blocking)
    elif draft.invoice_type == "tax_id_zero_correction":
        _validate_correction_invoice(draft, missing, blocking)
        _validate_tax_id_zero_correction(draft, missing, blocking, preview)
    elif draft.invoice_type == "advance_correction":
        _validate_advance_invoice(draft, missing, blocking, preview)
        _validate_correction_invoice(draft, missing, blocking)
    elif draft.invoice_type == "final_correction":
        _validate_final_settlement_invoice(draft, missing, blocking)
        _validate_correction_invoice(draft, missing, blocking)
    elif draft.invoice_type not in {"standard", "simplified"}:
        blocking.append(
            BlockingError(
                code="unsupported_invoice_type",
                field="invoice_type",
                message=f"Invoice type '{draft.invoice_type}' is not supported in v1.",
            )
        )
    _validate_advance_order_total(draft, blocking)

    for field, confirmed in sorted(draft.advisory_fields.items()):
        if not confirmed:
            blocking.append(
                BlockingError(
                    code="unconfirmed_suggestion",
                    field=field,
                    message=f"Advisory field '{field}' must be explicitly confirmed.",
                )
            )

    ready = not missing and not blocking
    return DraftValidationResult(
        draft_id=draft.draft_id,
        ready_for_prepare=ready,
        missing_fields=sorted(set(missing)),
        blocking_errors=blocking,
        computed_preview=preview,
    )


def _validate_payment(
    payment: Payment | None,
    preview: InvoicePreview | None,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if payment is None:
        return

    if payment.other_method:
        if payment.method:
            blocking.append(
                BlockingError(
                    code="invalid_payment_method",
                    field="payment.method",
                    message=(
                        "payment.method must be empty when payment.other_method is true."
                    ),
                )
            )
        if not payment.description:
            missing.append("payment.description")
    else:
        if payment.method and not _is_supported_payment_method(payment.method):
            blocking.append(
                BlockingError(
                    code="unsupported_payment_method",
                    field="payment.method",
                    message=(
                        "payment.method must be one of cash, card, voucher, check, "
                        "credit, bank_transfer, mobile, or transfer alias; use "
                        "payment.other_method=true with payment.description for other "
                        "methods."
                    ),
                )
            )
        if payment.description is not None:
            blocking.append(
                BlockingError(
                    code="invalid_payment_method",
                    field="payment.description",
                    message=(
                        "payment.description is supported only when "
                        "payment.other_method is true."
                    ),
                )
            )

    if payment.settlement_status == "paid":
        if payment.payment_date is None:
            missing.append("payment.payment_date")
        if payment.partial_payments:
            blocking.append(
                BlockingError(
                    code="invalid_payment_state",
                    field="payment.partial_payments",
                    message=(
                        "payment.partial_payments must be empty when "
                        "payment.settlement_status is paid."
                    ),
                )
            )
    elif payment.payment_date is not None:
        blocking.append(
            BlockingError(
                code="invalid_payment_state",
                field="payment.payment_date",
                message=(
                    "payment.payment_date is supported only when "
                    "payment.settlement_status is paid."
                ),
            )
        )

    if payment.settlement_status in {"partial", "final_partial"}:
        if not payment.partial_payments:
            missing.append("payment.partial_payments")
    elif payment.partial_payments:
        blocking.append(
            BlockingError(
                code="invalid_payment_state",
                field="payment.settlement_status",
                message=(
                    "payment.settlement_status must be partial or final_partial when "
                    "payment.partial_payments are provided."
                ),
            )
        )

    partial_total = Decimal("0.00")
    for index, partial_payment in enumerate(payment.partial_payments):
        partial_total += _validate_partial_payment(
            f"payment.partial_payments.{index}",
            partial_payment,
            missing,
            blocking,
        )

    for index, term in enumerate(payment.payment_terms):
        _validate_payment_term(f"payment.payment_terms.{index}", term, missing, blocking)

    if preview is not None and payment.partial_payments:
        if payment.settlement_status == "partial" and partial_total >= preview.gross_total:
            blocking.append(
                BlockingError(
                    code="partial_payment_total_mismatch",
                    field="payment.partial_payments",
                    message=(
                        "Partial payment total must be below the invoice gross total when "
                        "payment.settlement_status is partial."
                    ),
                )
            )
        if payment.settlement_status == "final_partial" and partial_total != preview.gross_total:
            blocking.append(
                BlockingError(
                    code="partial_payment_total_mismatch",
                    field="payment.partial_payments",
                    message=(
                        "Final partial-payment total must equal the invoice gross total when "
                        "payment.settlement_status is final_partial."
                    ),
                )
            )

    if (payment.discount_terms is None) != (payment.discount_amount is None):
        blocking.append(
            BlockingError(
                code="invalid_payment_discount",
                field=(
                    "payment.discount_amount"
                    if payment.discount_amount is None
                    else "payment.discount_terms"
                ),
                message=(
                    "payment.discount_terms and payment.discount_amount must be provided "
                    "together."
                ),
            )
        )

    _validate_payment_identifiers(payment, blocking)

    for index, account in enumerate(payment.bank_accounts):
        _validate_payment_bank_account(
            f"payment.bank_accounts.{index}",
            account,
            missing,
        )
    for index, account in enumerate(payment.factor_bank_accounts):
        _validate_payment_bank_account(
            f"payment.factor_bank_accounts.{index}",
            account,
            missing,
        )


def _validate_payment_identifiers(
    payment: Payment,
    blocking: list[BlockingError],
) -> None:
    if payment.ipksef is not None and not is_valid_ipksef(payment.ipksef):
        blocking.append(
            BlockingError(
                code="invalid_payment_ipksef",
                field="payment.ipksef",
                message="payment.ipksef must match the FA(3) IPKSeF pattern.",
            )
        )

    link_ipksef = None
    if payment.payment_link is not None:
        link_ipksef = payment_link_ipksef(payment.payment_link)
        if link_ipksef is None:
            blocking.append(
                BlockingError(
                    code="invalid_payment_link",
                    field="payment.payment_link",
                    message=(
                        "payment.payment_link must be an http(s) URL with a valid "
                        "IPKSeF query parameter."
                    ),
                )
            )

    if (
        payment.ipksef is not None
        and is_valid_ipksef(payment.ipksef)
        and link_ipksef is not None
        and payment.ipksef != link_ipksef
    ):
        blocking.append(
            BlockingError(
                code="payment_link_ipksef_mismatch",
                field="payment.payment_link",
                message="payment.payment_link IPKSeF must match payment.ipksef.",
            )
        )


def _validate_settlement_adjustments(
    draft: InvoiceDraft,
    preview: InvoicePreview | None,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    settlement = draft.settlement
    if settlement is None:
        return

    if draft.invoice_type not in SETTLEMENT_ADJUSTMENT_INVOICE_TYPES:
        blocking.append(
            BlockingError(
                code="unsupported_settlement_adjustments",
                field="settlement",
                message=(
                    "settlement adjustments are supported only on standard, simplified, "
                    "advance, correction, tax_id_zero_correction, advance_correction, "
                    "final, and final_correction invoices."
                ),
            )
        )

    if (
        not settlement.charges
        and not settlement.deductions
        and settlement.amount_due is None
        and settlement.amount_to_settle is None
    ):
        blocking.append(
            BlockingError(
                code="empty_settlement_adjustments",
                field="settlement",
                message="settlement must contain charges, deductions, or a balance field.",
            )
        )

    charges_total = _validate_settlement_entries(
        "settlement.charges",
        settlement.charges,
        missing,
        blocking,
    )
    deductions_total = _validate_settlement_entries(
        "settlement.deductions",
        settlement.deductions,
        missing,
        blocking,
    )

    if settlement.amount_due is not None and settlement.amount_due < Decimal("0"):
        blocking.append(
            BlockingError(
                code="invalid_settlement_amount",
                field="settlement.amount_due",
                message="settlement.amount_due must be non-negative.",
            )
        )
    if (
        settlement.amount_to_settle is not None
        and settlement.amount_to_settle < Decimal("0")
    ):
        blocking.append(
            BlockingError(
                code="invalid_settlement_amount",
                field="settlement.amount_to_settle",
                message="settlement.amount_to_settle must be non-negative.",
            )
        )
    if settlement.amount_due is not None and settlement.amount_to_settle is not None:
        blocking.append(
            BlockingError(
                code="invalid_settlement_choice",
                field="settlement",
                message="Use settlement.amount_due or settlement.amount_to_settle, not both.",
            )
        )
        return

    if preview is None:
        return

    balance = money(
        preview.gross_total
        + charges_total
        - deductions_total
        - _advance_reference_deductions_total(draft)
    )
    if settlement.amount_due is not None:
        expected_due = balance if balance >= Decimal("0.00") else None
        if expected_due is None or money(settlement.amount_due) != expected_due:
            blocking.append(
                BlockingError(
                    code="settlement_balance_mismatch",
                    field="settlement.amount_due",
                    message="settlement.amount_due must match the computed invoice balance.",
                )
            )
    if settlement.amount_to_settle is not None:
        expected_to_settle = -balance if balance < Decimal("0.00") else None
        if (
            expected_to_settle is None
            or money(settlement.amount_to_settle) != expected_to_settle
        ):
            blocking.append(
                BlockingError(
                    code="settlement_balance_mismatch",
                    field="settlement.amount_to_settle",
                    message=(
                        "settlement.amount_to_settle must match the computed "
                        "overpayment balance."
                    ),
                )
            )


def _validate_settlement_entries(
    prefix: str,
    entries: list[SettlementEntry],
    missing: list[str],
    blocking: list[BlockingError],
) -> Decimal:
    total = Decimal("0.00")
    for index, entry in enumerate(entries):
        field_prefix = f"{prefix}.{index}"
        if entry.amount is None:
            missing.append(f"{field_prefix}.amount")
        elif entry.amount < Decimal("0"):
            blocking.append(
                BlockingError(
                    code="invalid_settlement_entry",
                    field=f"{field_prefix}.amount",
                    message="settlement entry amount must be non-negative.",
                )
            )
        else:
            total += money(entry.amount)
        if entry.reason is None:
            missing.append(f"{field_prefix}.reason")
    return money(total)


def _advance_reference_deductions_total(draft: InvoiceDraft) -> Decimal:
    return money(
        sum(
            (
                reference.deduction_amount
                for reference in draft.advance_invoice_references
                if reference.deduction_amount is not None
            ),
            Decimal("0.00"),
        )
    )


def _validate_partial_payment(
    prefix: str,
    partial_payment: PaymentPartialPayment,
    missing: list[str],
    blocking: list[BlockingError],
) -> Decimal:
    amount = partial_payment.amount
    if amount is None:
        missing.append(f"{prefix}.amount")
        total = Decimal("0.00")
    elif amount <= Decimal("0"):
        blocking.append(
            BlockingError(
                code="invalid_payment_partial",
                field=f"{prefix}.amount",
                message="Partial payment amount must be positive.",
            )
        )
        total = Decimal("0.00")
    else:
        total = money(amount)

    if partial_payment.payment_date is None:
        missing.append(f"{prefix}.payment_date")

    if partial_payment.other_method:
        if partial_payment.method:
            blocking.append(
                BlockingError(
                    code="invalid_payment_partial",
                    field=f"{prefix}.method",
                    message=(
                        "Partial payment method must be empty when other_method is true."
                    ),
                )
            )
        if not partial_payment.description:
            missing.append(f"{prefix}.description")
    elif partial_payment.method and not _is_supported_payment_method(
        partial_payment.method
    ):
        blocking.append(
            BlockingError(
                code="unsupported_payment_method",
                field=f"{prefix}.method",
                message=(
                    "Partial payment method must be one of cash, card, voucher, check, "
                    "credit, bank_transfer, mobile, or transfer alias; use "
                    "other_method=true with description for other methods."
                ),
            )
        )

    return total


def _is_supported_payment_method(method: str) -> bool:
    normalized = PAYMENT_METHOD_ALIASES.get(method, method)
    return normalized in FA3_PAYMENT_METHODS


def _validate_payment_bank_account(
    prefix: str,
    account: PaymentBankAccount,
    missing: list[str],
) -> None:
    if not account.account_number:
        missing.append(f"{prefix}.account_number")


def _validate_payment_term(
    prefix: str,
    term: PaymentTerm,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    has_description = (
        term.quantity is not None
        or term.unit is not None
        or term.starting_event is not None
    )
    if term.due_date is None and not has_description:
        missing.append(f"{prefix}.due_date")
        return
    if not has_description:
        return
    if term.quantity is None:
        missing.append(f"{prefix}.quantity")
    if term.unit is None:
        missing.append(f"{prefix}.unit")
    if term.starting_event is None:
        missing.append(f"{prefix}.starting_event")
    if term.quantity is not None and term.quantity <= 0:
        blocking.append(
            BlockingError(
                code="invalid_payment_term",
                field=f"{prefix}.quantity",
                message="Payment term quantity must be positive.",
            )
        )


def _validate_common_body_metadata(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if draft.billing_period_start is not None:
        if draft.sale_date is None:
            missing.append("sale_date")
        elif draft.billing_period_start > draft.sale_date:
            blocking.append(
                BlockingError(
                    code="invalid_billing_period",
                    field="billing_period_start",
                    message="billing_period_start must not be after sale_date.",
                )
            )

    for index, description in enumerate(draft.additional_descriptions):
        _validate_additional_description(
            f"additional_descriptions.{index}",
            description,
            missing,
        )


def _validate_footer(
    footer: InvoiceFooter | None,
    blocking: list[BlockingError],
) -> None:
    if footer is None:
        return
    if not footer.additional_informations and not footer.registries:
        blocking.append(
            BlockingError(
                code="empty_footer",
                field="footer",
                message="footer must contain at least one information line or registry row.",
            )
        )
    for index, registry in enumerate(footer.registries):
        _validate_footer_registry(f"footer.registries.{index}", registry, blocking)


def _validate_footer_registry(
    prefix: str,
    registry: FooterRegistryEntry,
    blocking: list[BlockingError],
) -> None:
    if (
        registry.full_name is None
        and registry.krs is None
        and registry.regon is None
        and registry.bdo is None
    ):
        blocking.append(
            BlockingError(
                code="empty_footer_registry",
                field=prefix,
                message="footer registry row must contain at least one registry field.",
            )
        )
        return
    if registry.krs is not None and KRS_PATTERN.fullmatch(registry.krs) is None:
        blocking.append(
            BlockingError(
                code="invalid_footer_registry",
                field=f"{prefix}.krs",
                message="footer registry KRS must contain exactly 10 digits.",
            )
        )
    if registry.regon is not None and REGON_PATTERN.fullmatch(registry.regon) is None:
        blocking.append(
            BlockingError(
                code="invalid_footer_registry",
                field=f"{prefix}.regon",
                message="footer registry REGON must contain 9 or 14 digits.",
            )
        )
    if registry.bdo is not None and len(registry.bdo) > 9:
        blocking.append(
            BlockingError(
                code="invalid_footer_registry",
                field=f"{prefix}.bdo",
                message="footer registry BDO must be at most 9 characters.",
            )
        )


def _validate_additional_description(
    prefix: str,
    description: AdditionalDescription,
    missing: list[str],
) -> None:
    if description.key is None:
        missing.append(f"{prefix}.key")
    if description.value is None:
        missing.append(f"{prefix}.value")


def _validate_correction_metadata(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    metadata_fields = {
        "corrected_invoice_period": draft.corrected_invoice_period,
        "corrected_invoice_number_override": draft.corrected_invoice_number_override,
    }
    if draft.invoice_type in CORRECTION_INVOICE_TYPES:
        return
    for field, value in metadata_fields.items():
        if value is not None:
            blocking.append(
                BlockingError(
                    code="invalid_correction_metadata",
                    field=field,
                    message="Correction metadata is supported only on correction invoices.",
                )
            )


def _validate_advance_correction_metadata(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    amount = draft.advance_amount_before_correction
    rate = draft.advance_currency_exchange_rate_before_correction
    if amount is None and rate is None:
        return
    if draft.invoice_type not in {"advance_correction", "final_correction"}:
        blocking.append(
            BlockingError(
                code="invalid_advance_correction_metadata",
                field="invoice_type",
                message=(
                    "Advance before-correction payment metadata is supported only on "
                    "advance_correction or final_correction invoices."
                ),
            )
        )
        return
    if amount is None:
        blocking.append(
            BlockingError(
                code="invalid_advance_correction_metadata",
                field="advance_amount_before_correction",
                message=(
                    "advance_amount_before_correction is required when "
                    "advance_currency_exchange_rate_before_correction is provided."
                ),
            )
        )
        return
    if amount <= Decimal("0"):
        blocking.append(
            BlockingError(
                code="invalid_advance_correction_metadata",
                field="advance_amount_before_correction",
                message="advance_amount_before_correction must be positive.",
            )
        )
    if draft.currency.upper() == "PLN":
        if rate is not None:
            blocking.append(
                BlockingError(
                    code="invalid_advance_correction_metadata",
                    field="advance_currency_exchange_rate_before_correction",
                    message=(
                        "advance_currency_exchange_rate_before_correction is used only "
                        "for non-PLN advance/final corrections."
                    ),
                )
            )
    elif rate is None:
        blocking.append(
            BlockingError(
                code="missing_advance_correction_exchange_rate",
                field="advance_currency_exchange_rate_before_correction",
                message=(
                    "Foreign-currency advance/final corrections with "
                    "advance_amount_before_correction require the before-correction "
                    "exchange rate."
                ),
            )
        )


def _validate_line_vat_treatment(
    prefix: str,
    line: InvoiceLine,
    blocking: list[BlockingError],
) -> None:
    if line.vat_treatment is None or line.vat_rate is None:
        return

    if line.vat_treatment in ZERO_VAT_TREATMENTS and line.vat_rate != Decimal("0"):
        blocking.append(
            BlockingError(
                code="vat_treatment_rate_mismatch",
                field=f"{prefix}.vat_rate",
                message=(
                    f"VAT treatment '{line.vat_treatment}' can only be combined with "
                    "a 0% VAT rate."
                ),
            )
        )
    elif line.vat_treatment in NON_NUMERIC_VAT_TREATMENTS:
        blocking.append(
            BlockingError(
                code="vat_treatment_rate_mismatch",
                field=f"{prefix}.vat_rate",
                message=f"VAT treatment '{line.vat_treatment}' must not include a VAT rate.",
            )
        )


def _validate_line_sale_category(
    prefix: str,
    line: InvoiceLine,
    blocking: list[BlockingError],
) -> None:
    if line.sale_category is None:
        return

    expected_rate = LINE_SALE_CATEGORY_RATES[line.sale_category]
    expected_treatment = LINE_SALE_CATEGORY_TREATMENTS[line.sale_category]
    if expected_rate is None:
        if line.vat_rate is not None:
            blocking.append(
                BlockingError(
                    code="sale_category_mismatch",
                    field=f"{prefix}.sale_category",
                    message=(
                        f"sale_category '{line.sale_category}' must not include a "
                        "numeric VAT rate."
                    ),
                )
            )
    elif line.vat_rate is not None and line.vat_rate != expected_rate:
        blocking.append(
            BlockingError(
                code="sale_category_mismatch",
                field=f"{prefix}.sale_category",
                message=(
                    f"sale_category '{line.sale_category}' requires vat_rate="
                    f"{expected_rate}."
                ),
            )
        )

    if line.vat_treatment is None:
        return
    if line.vat_treatment != expected_treatment:
        blocking.append(
            BlockingError(
                code="sale_category_mismatch",
                field=f"{prefix}.sale_category",
                message=(
                    f"sale_category '{line.sale_category}' is inconsistent with "
                    f"vat_treatment '{line.vat_treatment}'."
                ),
            )
        )


def _validate_vat_exemption(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    has_exempt_line = any(
        line.vat_treatment == "exempt" or line.sale_category == "exempt"
        for line in draft.lines
    )
    if not has_exempt_line:
        if draft.vat_exemption is not None:
            blocking.append(
                BlockingError(
                    code="invalid_vat_exemption_basis",
                    field="vat_exemption",
                    message=(
                        "VAT exemption basis is allowed only when a line uses "
                        "vat_treatment='exempt'."
                    ),
                )
            )
        return

    if draft.vat_exemption is None:
        missing.append("vat_exemption.legal_basis")
        return

    basis_values = _vat_exemption_basis_values(draft.vat_exemption)
    if not basis_values:
        missing.append("vat_exemption.legal_basis")
        return

    if len(basis_values) > 1:
        blocking.append(
            BlockingError(
                code="invalid_vat_exemption_basis",
                field="vat_exemption",
                message=(
                    "Provide exactly one VAT exemption legal basis: legal_basis_act, "
                    "legal_basis_eu_directive, or legal_basis_other."
                ),
            )
        )
        return

    field, value = basis_values[0]
    if len(value) > 256:
        blocking.append(
            BlockingError(
                code="invalid_vat_exemption_basis",
                field=f"vat_exemption.{field}",
                message="VAT exemption legal basis must be 1 to 256 characters long.",
            )
        )


def _vat_exemption_basis_values(exemption: VatExemption) -> list[tuple[str, str]]:
    return [
        (field, stripped)
        for field, value in (
            ("legal_basis_act", exemption.legal_basis_act),
            ("legal_basis_eu_directive", exemption.legal_basis_eu_directive),
            ("legal_basis_other", exemption.legal_basis_other),
        )
        if value is not None and (stripped := value.strip())
    ]


def _validate_line_procedure(
    draft: InvoiceDraft,
    prefix: str,
    line: InvoiceLine,
    blocking: list[BlockingError],
) -> None:
    if (
        draft.invoice_type in ORDER_LINE_INVOICE_TYPES
        and line.procedure in ORDER_UNSUPPORTED_LINE_PROCEDURES
    ):
        blocking.append(
            BlockingError(
                code="unsupported_order_line_procedure",
                field=f"{prefix}.procedure",
                message=(
                    f"Procedure '{line.procedure}' is not supported on advance order rows."
                ),
            )
        )


def _validate_line_currency_exchange_rate(
    draft: InvoiceDraft,
    prefix: str,
    line: InvoiceLine,
    blocking: list[BlockingError],
) -> None:
    rate = line.currency_exchange_rate
    if rate is None:
        return
    if rate <= 0:
        blocking.append(
            BlockingError(
                code="invalid_line_currency_exchange_rate",
                field=f"{prefix}.currency_exchange_rate",
                message="line currency_exchange_rate must be positive.",
            )
        )
    if draft.currency.upper() == "PLN":
        blocking.append(
            BlockingError(
                code="invalid_line_currency_exchange_rate",
                field=f"{prefix}.currency_exchange_rate",
                message=(
                    "line currency_exchange_rate is supported only when invoice "
                    "currency is not PLN."
                ),
            )
        )
    if draft.invoice_type in ORDER_LINE_INVOICE_TYPES:
        blocking.append(
            BlockingError(
                code="unsupported_order_line_currency_exchange_rate",
                field=f"{prefix}.currency_exchange_rate",
                message=(
                    "line currency_exchange_rate is supported only on FA(3) invoice "
                    "rows, not advance order rows."
                ),
            )
        )


def _validate_line_amount_shape(
    draft: InvoiceDraft,
    prefix: str,
    line: InvoiceLine,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    has_amount_basis = any(
        value is not None
        for value in (
            line.unit_net_price,
            line.unit_price_gross,
            line.net_amount,
            line.gross_amount,
        )
    )
    if not has_amount_basis:
        missing.append(f"{prefix}.amount_basis")

    if line.unit_net_price is not None and line.unit_price_gross is not None:
        blocking.append(
            BlockingError(
                code="invalid_line_amount_shape",
                field=f"{prefix}.unit_price_gross",
                message=(
                    "unit_price_gross and unit_net_price are mutually exclusive."
                ),
            )
        )

    if line.gross_amount is None:
        return

    expected_gross = money(line.net_total() + line.vat_total())
    if money(line.gross_amount) != expected_gross:
        blocking.append(
            BlockingError(
                code="invalid_line_amount_totals",
                field=f"{prefix}.gross_amount",
                message=(
                    "gross_amount must equal the computed net_amount plus vat_amount "
                    f"({expected_gross})."
                ),
            )
        )


def _validate_line_details(
    draft: InvoiceDraft,
    prefix: str,
    line: InvoiceLine,
    blocking: list[BlockingError],
) -> None:
    if draft.invoice_type in ORDER_LINE_INVOICE_TYPES and line.supply_date is not None:
        blocking.append(
            BlockingError(
                code="unsupported_order_line_supply_date",
                field=f"{prefix}.supply_date",
                message="supply_date is supported only on standard FA(3) rows.",
            )
        )

    if line.supply_date is not None and not (
        LINE_DETAIL_MIN_DATE <= line.supply_date <= LINE_DETAIL_MAX_DATE
    ):
        blocking.append(
            BlockingError(
                code="invalid_line_detail",
                field=f"{prefix}.supply_date",
                message="supply_date must be between 2006-01-01 and 2050-01-01.",
            )
        )

    for field_name, max_length in (
        ("unique_id", LINE_DETAIL_MAX_LENGTH),
        ("sku", LINE_DETAIL_MAX_LENGTH),
        ("gtin", LINE_DETAIL_GTIN_MAX_LENGTH),
        ("pkwiu", LINE_DETAIL_MAX_LENGTH),
        ("cn", LINE_DETAIL_MAX_LENGTH),
        ("pkob", LINE_DETAIL_MAX_LENGTH),
    ):
        value = getattr(line, field_name)
        if value is None:
            continue
        stripped = value.strip()
        if not stripped or len(stripped) > max_length:
            blocking.append(
                BlockingError(
                    code="invalid_line_detail",
                    field=f"{prefix}.{field_name}",
                    message=(
                        f"{field_name} must be nonblank and at most {max_length} "
                        "characters."
                    ),
                )
            )

    if line.excise_amount is not None and not _is_valid_line_detail_amount(
        line.excise_amount
    ):
        blocking.append(
            BlockingError(
                code="invalid_line_detail",
                field=f"{prefix}.excise_amount",
                message="excise_amount must have at most 18 digits and 2 decimal places.",
            )
        )


def _validate_line_tax_regime(
    prefix: str,
    line: InvoiceLine,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if line.tax_regime == "special_xii":
        if line.vat_rate_xii is None:
            missing.append(f"{prefix}.vat_rate_xii")
        if (
            line.vat_rate is not None
            or line.vat_treatment is not None
            or line.sale_category is not None
        ):
            blocking.append(
                BlockingError(
                    code="invalid_special_xii",
                    field=f"{prefix}.vat_rate",
                    message=(
                        "special_xii lines must not include vat_rate, "
                        "vat_treatment, or sale_category."
                    ),
                )
            )
        return

    if line.vat_rate_xii is not None:
        blocking.append(
            BlockingError(
                code="invalid_special_xii",
                field=f"{prefix}.vat_rate_xii",
                message="vat_rate_xii is allowed only when tax_regime is special_xii.",
            )
        )

    if line.tax_regime != "taxi_flat_rate":
        return
    if line.vat_rate != Decimal("4"):
        blocking.append(
            BlockingError(
                code="invalid_taxi_flat_rate",
                field=f"{prefix}.vat_rate",
                message="taxi_flat_rate lines require vat_rate=4.",
            )
        )
    if line.vat_treatment is not None:
        blocking.append(
            BlockingError(
                code="invalid_taxi_flat_rate",
                field=f"{prefix}.vat_treatment",
                message="taxi_flat_rate lines must not include vat_treatment.",
            )
        )
    if line.sale_category is not None:
        blocking.append(
            BlockingError(
                code="invalid_taxi_flat_rate",
                field=f"{prefix}.sale_category",
                message="taxi_flat_rate lines must not include sale_category.",
            )
        )


def _validate_line_margin(
    draft: InvoiceDraft,
    prefix: str,
    line: InvoiceLine,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if line.tax_regime != "margin":
        return
    if draft.margin_procedure is None:
        missing.append("margin_procedure")
    if (
        line.vat_rate is not None
        or line.vat_treatment is not None
        or line.sale_category is not None
    ):
        blocking.append(
            BlockingError(
                code="invalid_margin_line",
                field=f"{prefix}.vat_rate",
                message=(
                    "Margin lines must not include VAT rate, VAT treatment, "
                    "or sale_category."
                ),
            )
        )


def _validate_transaction_conditions(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    conditions = draft.transaction_conditions
    if conditions is None:
        return

    if not _has_transaction_condition_value(conditions):
        blocking.append(
            BlockingError(
                code="invalid_transaction_conditions",
                field="transaction_conditions",
                message=(
                    "Transaction conditions require at least one supported field."
                ),
            )
        )

    if (conditions.contract_exchange_rate is None) != (
        conditions.contract_currency is None
    ):
        missing_field = (
            "transaction_conditions.contract_currency"
            if conditions.contract_currency is None
            else "transaction_conditions.contract_exchange_rate"
        )
        blocking.append(
            BlockingError(
                code="invalid_transaction_conditions",
                field=missing_field,
                message=(
                    "Transaction contract_exchange_rate and contract_currency must "
                    "be provided together."
                ),
            )
        )

    if conditions.contract_currency is not None and not _is_contract_currency_code(
        conditions.contract_currency
    ):
        blocking.append(
            BlockingError(
                code="invalid_transaction_conditions",
                field="transaction_conditions.contract_currency",
                message="Transaction contract_currency must be a 3-letter ISO code.",
            )
        )
    elif conditions.contract_currency == "PLN":
        blocking.append(
            BlockingError(
                code="invalid_transaction_conditions",
                field="transaction_conditions.contract_currency",
                message="Transaction contract_currency cannot be PLN.",
            )
        )

    for index, contract in enumerate(conditions.contracts):
        if contract.contract_date is not None or contract.contract_number:
            continue
        blocking.append(
            BlockingError(
                code="invalid_transaction_conditions",
                field=f"transaction_conditions.contracts.{index}",
                message=(
                    "Transaction contract references require contract_date or "
                    "contract_number."
                ),
            )
        )

    for index, order in enumerate(conditions.orders):
        if order.order_date is not None or order.order_number:
            continue
        blocking.append(
            BlockingError(
                code="invalid_transaction_conditions",
                field=f"transaction_conditions.orders.{index}",
                message=(
                    "Transaction order references require order_date or order_number."
                ),
            )
        )

    for index, transport in enumerate(conditions.transports):
        _validate_transaction_transport(
            f"transaction_conditions.transports.{index}",
            transport,
            blocking,
        )


def _has_transaction_condition_value(conditions: TransactionConditions) -> bool:
    return bool(
        conditions.contracts
        or conditions.orders
        or conditions.lot_numbers
        or conditions.delivery_terms
        or conditions.contract_exchange_rate
        or conditions.contract_currency
        or conditions.transports
        or conditions.intermediary_entity
    )


def _validate_transaction_transport(
    prefix: str,
    transport: TransactionTransportDetails,
    blocking: list[BlockingError],
) -> None:
    has_standard_transport = transport.transport_type is not None
    has_other_transport = transport.other_transport
    if has_standard_transport == has_other_transport:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.transport_type",
                message=(
                    "Transaction transport requires exactly one of transport_type "
                    "or other_transport with description."
                ),
            )
        )
    if has_other_transport and not transport.other_transport_description:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.other_transport_description",
                message=(
                    "Transaction transport requires other_transport_description "
                    "when other_transport is true."
                ),
            )
        )
    if not has_other_transport and transport.other_transport_description:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.other_transport",
                message=(
                    "Transaction other_transport_description requires "
                    "other_transport=true."
                ),
            )
        )
    carrier_identity = transport.carrier_identity
    carrier_address = transport.carrier_address
    if carrier_identity is not None and carrier_address is None:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_carrier",
                field=f"{prefix}.carrier_address",
                message=(
                    "Transaction transport carrier_address is required when "
                    "carrier_identity is provided."
                ),
            )
        )
    if carrier_identity is None and carrier_address is not None:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_carrier",
                field=f"{prefix}.carrier_identity",
                message=(
                    "Transaction transport carrier_identity is required when "
                    "carrier_address is provided."
                ),
            )
        )
    if carrier_identity is not None:
        _validate_transaction_carrier_identity(
            f"{prefix}.carrier_identity",
            carrier_identity,
            blocking,
        )
    if carrier_address is not None:
        _validate_transaction_address(
            f"{prefix}.carrier_address",
            carrier_address,
            blocking,
        )

    has_standard_cargo = transport.cargo_type is not None
    has_other_cargo = transport.other_cargo
    if has_standard_cargo == has_other_cargo:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.cargo_type",
                message=(
                    "Transaction transport requires exactly one of cargo_type or "
                    "other_cargo with description."
                ),
            )
        )
    if has_other_cargo and not transport.other_cargo_description:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.other_cargo_description",
                message=(
                    "Transaction transport requires other_cargo_description when "
                    "other_cargo is true."
                ),
            )
        )
    if not has_other_cargo and transport.other_cargo_description:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.other_cargo",
                message="Transaction other_cargo_description requires other_cargo=true.",
            )
        )

    transport_start = transport.transport_start
    transport_end = transport.transport_end
    transport_start_utc = (
        _transaction_transport_datetime_to_utc(transport_start)
        if transport_start is not None
        else None
    )
    transport_end_utc = (
        _transaction_transport_datetime_to_utc(transport_end)
        if transport_end is not None
        else None
    )
    if (
        transport_start_utc is not None
        and transport_end_utc is not None
        and transport_start_utc > transport_end_utc
    ):
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport",
                field=f"{prefix}.transport_end",
                message="Transaction transport_end must not be before transport_start.",
            )
        )
    for field_name, timestamp in (
        ("transport_start", transport_start),
        ("transport_end", transport_end),
    ):
        if timestamp is not None and not _is_transaction_transport_datetime_in_range(
            timestamp
        ):
            blocking.append(
                BlockingError(
                    code="invalid_transaction_transport",
                    field=f"{prefix}.{field_name}",
                    message=(
                        "Transaction transport timestamp must emit within FA(3) "
                        "range 2021-10-01T00:00:00Z to 2050-01-01T23:59:59Z."
                    ),
            )
        )
    if transport.shipping_from is not None:
        _validate_transaction_address(
            f"{prefix}.shipping_from",
            transport.shipping_from,
            blocking,
        )
    for index, address in enumerate(transport.shipping_via):
        _validate_transaction_address(
            f"{prefix}.shipping_via.{index}",
            address,
            blocking,
        )
    if transport.shipping_to is not None:
        _validate_transaction_address(
            f"{prefix}.shipping_to",
            transport.shipping_to,
            blocking,
        )


def _is_contract_currency_code(value: str) -> bool:
    return len(value) == 3 and value.isalpha()


def _validate_new_transport_supply(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    supply = draft.new_transport_supply
    if supply is None:
        return
    if supply.article_42_5_required is None:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field="new_transport_supply.article_42_5_required",
                message=(
                    "new_transport_supply.article_42_5_required is required for "
                    "FA(3) P_42_5."
                ),
            )
        )
    if not supply.items:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field="new_transport_supply.items",
                message="new_transport_supply requires at least one item.",
            )
        )
        return
    for index, item in enumerate(supply.items):
        _validate_new_transport_item(f"new_transport_supply.items.{index}", item, blocking)


def _validate_new_transport_item(
    prefix: str,
    item: NewTransportMeansItem,
    blocking: list[BlockingError],
) -> None:
    if item.available_from is None:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field=f"{prefix}.available_from",
                message="New transport item available_from is required.",
            )
        )
    if item.row_number is None:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field=f"{prefix}.row_number",
                message="New transport item row_number is required.",
            )
        )
    vehicle_kinds = [
        item.land_vehicle_mileage is not None,
        item.vessel_working_hours is not None,
        item.aircraft_working_hours is not None,
    ]
    if sum(vehicle_kinds) != 1:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field=prefix,
                message=(
                    "New transport item requires exactly one of land_vehicle_mileage, "
                    "vessel_working_hours, or aircraft_working_hours."
                ),
            )
        )
    if item.land_vehicle_mileage is None:
        for field_name, value in (
            ("vin", item.vin),
            ("body_number", item.body_number),
            ("chassis_number", item.chassis_number),
            ("frame_number", item.frame_number),
            ("land_vehicle_type", item.land_vehicle_type),
        ):
            if value is not None:
                blocking.append(
                    BlockingError(
                        code="invalid_new_transport_supply",
                        field=f"{prefix}.{field_name}",
                        message=(
                            f"New transport item {field_name} is allowed only "
                            "with land_vehicle_mileage."
                        ),
                    )
                )
    elif (
        sum(
            value is not None
            for value in (
                item.vin,
                item.body_number,
                item.chassis_number,
                item.frame_number,
            )
        )
        > 1
    ):
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field=prefix,
                message=(
                    "New land transport item allows at most one of vin, "
                    "body_number, chassis_number, or frame_number."
                ),
            )
        )
    if item.vessel_working_hours is None and item.hull_number is not None:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field=f"{prefix}.hull_number",
                message=(
                    "New transport item hull_number is allowed only with "
                    "vessel_working_hours."
                ),
            )
        )
    if item.aircraft_working_hours is None and item.aircraft_serial_number is not None:
        blocking.append(
            BlockingError(
                code="invalid_new_transport_supply",
                field=f"{prefix}.aircraft_serial_number",
                message=(
                    "New transport item aircraft_serial_number is allowed only "
                    "with aircraft_working_hours."
                ),
            )
        )


def _validate_transaction_carrier_identity(
    prefix: str,
    identity: TransactionCarrierIdentity,
    blocking: list[BlockingError],
) -> None:
    if identity.identifier_type is None:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_carrier",
                field=f"{prefix}.identifier_type",
                message="Transaction transport carrier identifier_type is required.",
            )
        )
        return
    if identity.identifier_type == "None":
        if identity.identifier_value:
            blocking.append(
                BlockingError(
                    code="invalid_transaction_transport_carrier",
                    field=f"{prefix}.identifier_value",
                    message=(
                        "Transaction transport carrier identifier_value must be "
                        "empty when identifier_type is None."
                    ),
                )
            )
        if identity.identity_country_code:
            blocking.append(
                BlockingError(
                    code="invalid_transaction_transport_carrier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "Transaction transport carrier identity_country_code is "
                        "not used when identifier_type is None."
                    ),
                )
            )
        return
    if not identity.identifier_value:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_carrier",
                field=f"{prefix}.identifier_value",
                message="Transaction transport carrier identifier_value is required.",
            )
        )
    if identity.identifier_type == "Other":
        if not identity.identity_country_code:
            blocking.append(
                BlockingError(
                    code="invalid_transaction_transport_carrier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "Transaction transport carrier identity_country_code is "
                        "required when identifier_type is Other."
                    ),
                )
            )
    elif identity.identity_country_code:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_carrier",
                field=f"{prefix}.identity_country_code",
                message=(
                    "Transaction transport carrier identity_country_code is "
                    'supported only with identifier_type="Other".'
                ),
            )
        )


def _validate_transaction_address(
    prefix: str,
    address: TransactionAddress,
    blocking: list[BlockingError],
) -> None:
    if not address.country_code:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_address",
                field=f"{prefix}.country_code",
                message="Transaction transport address country_code is required.",
            )
        )
    if not address.address_line_1:
        blocking.append(
            BlockingError(
                code="invalid_transaction_transport_address",
                field=f"{prefix}.address_line_1",
                message="Transaction transport address address_line_1 is required.",
            )
        )


def _is_transaction_transport_datetime_in_range(value: datetime) -> bool:
    emitted_utc = _transaction_transport_datetime_to_utc(value)
    return TRANSACTION_TRANSPORT_MIN_UTC <= emitted_utc <= TRANSACTION_TRANSPORT_MAX_UTC


def _transaction_transport_datetime_to_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        value = value.replace(tzinfo=WARSAW_TIMEZONE)
    return value.astimezone(UTC)


def _validate_margin_procedure(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    if draft.margin_procedure is None:
        return
    if any(line.tax_regime == "margin" for line in draft.lines):
        return
    blocking.append(
        BlockingError(
            code="invalid_margin_procedure",
            field="margin_procedure",
            message=(
                "margin_procedure is allowed only when at least one line uses "
                "tax_regime='margin'."
            ),
        )
    )


def _is_valid_line_detail_amount(value: Decimal) -> bool:
    if not value.is_finite():
        return False
    digits = value.as_tuple().digits
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):
        return False
    decimal_places = abs(exponent) if exponent < 0 else 0
    total_digits = len(digits) + max(exponent, 0)
    return decimal_places <= 2 and total_digits <= 18


def _validate_advance_invoice(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
    preview: InvoicePreview | None,
) -> None:
    if not draft.advance_payments:
        missing.append("advance_payments")
        return

    complete_amounts = True
    is_foreign_currency = draft.currency.upper() != "PLN"
    total_received = Decimal("0.00")
    for index, payment in enumerate(draft.advance_payments):
        prefix = f"advance_payments.{index}"
        if payment.payment_date is None:
            missing.append(f"{prefix}.payment_date")
        if payment.amount is None:
            missing.append(f"{prefix}.amount")
            complete_amounts = False
        else:
            total_received += money(payment.amount)
        if is_foreign_currency and payment.currency_exchange_rate is None:
            missing.append(f"{prefix}.currency_exchange_rate")
        elif payment.currency_exchange_rate is not None and payment.currency_exchange_rate <= 0:
            blocking.append(
                BlockingError(
                    code="invalid_advance_payment_exchange_rate",
                    field=f"{prefix}.currency_exchange_rate",
                    message="advance payment currency_exchange_rate must be positive.",
                )
            )

    if complete_amounts and preview is not None and money(total_received) != preview.gross_total:
        blocking.append(
            BlockingError(
                code="advance_payment_total_mismatch",
                field="advance_payments",
                message=(
                    "The sum of received advance payments must equal the invoice "
                    f"gross total ({preview.gross_total})."
                ),
            )
        )


def _validate_advance_order_total(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    if draft.advance_order_total is None:
        return
    if draft.invoice_type not in ORDER_LINE_INVOICE_TYPES:
        blocking.append(
            BlockingError(
                code="invalid_advance_order_total",
                field="advance_order_total",
                message=(
                    "advance_order_total is supported only for advance and "
                    "advance_correction invoices."
                ),
            )
        )
        return
    if _is_rowless_summary_correction(draft):
        blocking.append(
            BlockingError(
                code="invalid_advance_order_total",
                field="advance_order_total",
                message=(
                    "advance_order_total requires advance order rows and cannot be "
                    "used with rowless summary corrections."
                ),
            )
        )
        return
    if money(draft.advance_order_total) <= Decimal("0.00"):
        blocking.append(
            BlockingError(
                code="invalid_advance_order_total",
                field="advance_order_total",
                message="advance_order_total must be greater than zero.",
            )
        )


def _validate_final_settlement_invoice(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if not draft.advance_invoice_references:
        missing.append("advance_invoice_references")
        return

    for index, reference in enumerate(draft.advance_invoice_references):
        prefix = f"advance_invoice_references.{index}"
        if reference.ksef_id and (reference.invoice_number or reference.outside_ksef):
            blocking.append(
                BlockingError(
                    code="invalid_advance_invoice_reference",
                    field=prefix,
                    message=(
                        "Use either ksef_id for a KSeF advance invoice reference or "
                        "outside_ksef=true with invoice_number, not both."
                    ),
                )
            )
        elif reference.ksef_id is None:
            if not reference.outside_ksef:
                missing.append(f"{prefix}.ksef_id_or_outside_ksef")
            if reference.outside_ksef and not reference.invoice_number:
                missing.append(f"{prefix}.invoice_number")

        if (reference.deduction_amount is None) != (reference.deduction_reason is None):
            blocking.append(
                BlockingError(
                    code="invalid_advance_invoice_reference",
                    field=prefix,
                    message=(
                        "deduction_amount and deduction_reason must be provided together "
                        "for final settlement advance references."
                    ),
                )
            )
        if reference.deduction_amount is not None and reference.deduction_amount < Decimal("0"):
            blocking.append(
                BlockingError(
                    code="invalid_advance_invoice_reference",
                    field=f"{prefix}.deduction_amount",
                    message="deduction_amount must be non-negative.",
                )
            )


def _validate_correction_invoice(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if not draft.correction_reason:
        missing.append("correction_reason")
    if not draft.corrected_invoice_references:
        missing.append("corrected_invoice_references")
        return

    for index, reference in enumerate(draft.corrected_invoice_references):
        prefix = f"corrected_invoice_references.{index}"
        if reference.issue_date is None:
            missing.append(f"{prefix}.issue_date")
        if not reference.invoice_number:
            missing.append(f"{prefix}.invoice_number")
        if reference.ksef_id and reference.outside_ksef:
            blocking.append(
                BlockingError(
                    code="invalid_corrected_invoice_reference",
                    field=prefix,
                    message=(
                        "Use either ksef_id for a KSeF corrected invoice reference or "
                        "outside_ksef=true, not both."
                    ),
                )
            )
        elif reference.ksef_id is None and not reference.outside_ksef:
            missing.append(f"{prefix}.ksef_id_or_outside_ksef")

    if draft.corrected_seller is not None:
        _validate_corrected_seller("corrected_seller", draft.corrected_seller, missing)
    for index, buyer in enumerate(draft.corrected_buyers):
        _validate_corrected_buyer(f"corrected_buyers.{index}", buyer, missing, blocking)
    _validate_corrected_party_tax_ids(draft, blocking)


def _validate_third_party(
    prefix: str,
    third_party: ThirdParty,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if not third_party.name:
        missing.append(f"{prefix}.name")
    if not third_party.role and not third_party.other_role:
        missing.append(f"{prefix}.role")
    if third_party.other_role and not third_party.role_description:
        missing.append(f"{prefix}.role_description")
    if third_party.role_description and not third_party.other_role:
        blocking.append(
            BlockingError(
                code="invalid_third_party_role",
                field=f"{prefix}.role_description",
                message="third-party role_description requires other_role=true.",
            )
        )
    if third_party.role and third_party.other_role:
        blocking.append(
            BlockingError(
                code="invalid_third_party_role",
                field=f"{prefix}.other_role",
                message="Use either third-party role or other_role=true, not both.",
            )
        )
    if not third_party.identifier_type:
        missing.append(f"{prefix}.identifier_type")
    elif third_party.identifier_type == "None":
        if third_party.identifier_value:
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identifier_value",
                    message=(
                        "third-party identifier_value must be empty when identifier_type is None."
                    ),
                )
            )
        if third_party.identity_country_code:
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "third-party identity_country_code is not used when "
                        "identifier_type is None."
                    ),
                )
            )
    else:
        if not third_party.identifier_value:
            missing.append(f"{prefix}.identifier_value")
        elif third_party.identifier_type == "Nip" and not is_valid_fa3_nip(
            third_party.identifier_value
        ):
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identifier_value",
                    message="third-party Nip identifier_value must match FA(3) NIP shape.",
                )
            )
        elif (
            third_party.identifier_type == "Internal"
            and not is_valid_fa3_internal_id(third_party.identifier_value)
        ):
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identifier_value",
                    message=(
                        "third-party Internal identifier_value must match FA(3) "
                        "IDWew pattern NIP-00000."
                    ),
                )
            )
        elif third_party.identifier_type == "VatUe" and not is_valid_fa3_eu_vat_id(
            third_party.identifier_value
        ):
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identifier_value",
                    message=(
                        "third-party VatUe identifier_value must match FA(3) EU VAT shape."
                    ),
                )
            )
        if third_party.identifier_type == "Other" and not third_party.identity_country_code:
            missing.append(f"{prefix}.identity_country_code")
        elif (
            third_party.identifier_type == "Other"
            and third_party.identity_country_code
            and not is_valid_fa3_country_code(third_party.identity_country_code)
        ):
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "third-party Other identity_country_code must be a valid FA(3) "
                        "country code."
                    ),
                )
            )
        elif (
            third_party.identifier_type == "Other"
            and third_party.identifier_value is not None
            and not is_valid_fa3_other_id(third_party.identifier_value)
        ):
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identifier_value",
                    message=(
                        "third-party Other identifier_value must be 1 to 50 characters."
                    ),
                )
            )
        if third_party.identifier_type != "Other" and third_party.identity_country_code:
            blocking.append(
                BlockingError(
                    code="invalid_third_party_identifier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "third-party identity_country_code is supported only with "
                        'identifier_type="Other".'
                    ),
                )
            )

    if third_party.address_line_1 and not third_party.address_country_code:
        missing.append(f"{prefix}.address_country_code")
    if (
        third_party.address_country_code or third_party.address_line_2 or third_party.gln
    ) and not third_party.address_line_1:
        missing.append(f"{prefix}.address_line_1")
    if (
        third_party.correspondence_address_line_1
        and not third_party.correspondence_country_code
    ):
        missing.append(f"{prefix}.correspondence_country_code")
    if (
        third_party.correspondence_country_code
        or third_party.correspondence_address_line_2
        or third_party.correspondence_gln
    ) and not third_party.correspondence_address_line_1:
        missing.append(f"{prefix}.correspondence_address_line_1")
    for contact_index, contact in enumerate(third_party.contacts):
        if contact.email is None and contact.phone is None:
            blocking.append(
                BlockingError(
                    code="empty_third_party_contact",
                    field=f"{prefix}.contacts.{contact_index}",
                    message="third-party contact requires email or phone.",
                )
            )
    if third_party.share_percentage is not None and not (
        Decimal("0") <= third_party.share_percentage <= Decimal("100")
    ):
        blocking.append(
            BlockingError(
                code="invalid_third_party_share",
                field=f"{prefix}.share_percentage",
                message="third-party share_percentage must be between 0 and 100.",
            )
        )
    if third_party.share_percentage is not None and third_party.role != "additional_buyer":
        blocking.append(
            BlockingError(
                code="invalid_third_party_share",
                field=f"{prefix}.share_percentage",
                message=(
                    "third-party share_percentage is supported only for "
                    'role="additional_buyer".'
                ),
            )
        )


def _validate_public_buyer_marker_third_parties(
    draft: InvoiceDraft,
    missing: list[str],
) -> None:
    if draft.buyer is None:
        return
    for buyer_marker, required_role in PUBLIC_BUYER_MARKER_THIRD_PARTY_ROLES:
        if not getattr(draft.buyer, buyer_marker):
            continue
        if not _has_public_buyer_marker_third_party(draft, required_role):
            missing.append(f"third_parties.role:{required_role}")


def _has_public_buyer_marker_third_party(
    draft: InvoiceDraft,
    required_role: str,
) -> bool:
    return any(
        third_party.role == required_role
        and third_party.identifier_type in PUBLIC_BUYER_MARKER_IDENTIFIER_TYPES
        for third_party in draft.third_parties
    )


def _validate_authorized_subject(
    prefix: str,
    subject: AuthorizedSubject,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if not subject.name:
        missing.append(f"{prefix}.name")
    if not subject.nip:
        missing.append(f"{prefix}.nip")
    if not subject.country_code:
        missing.append(f"{prefix}.country_code")
    if not subject.address_line_1:
        missing.append(f"{prefix}.address_line_1")
    if not subject.role:
        missing.append(f"{prefix}.role")
    if subject.address_line_2 and not subject.address_line_1:
        missing.append(f"{prefix}.address_line_1")
    if subject.correspondence_address_line_1 and not subject.correspondence_country_code:
        missing.append(f"{prefix}.correspondence_country_code")
    if (
        subject.correspondence_country_code
        or subject.correspondence_address_line_2
        or subject.correspondence_gln
    ) and not subject.correspondence_address_line_1:
        missing.append(f"{prefix}.correspondence_address_line_1")
    if subject.email is not None and ("@" not in subject.email or len(subject.email) < 3):
        blocking.append(
            BlockingError(
                code="invalid_authorized_subject_contact",
                field=f"{prefix}.email",
                message="authorized_subject.email must be a valid email address.",
            )
        )
    if subject.phone is not None and not (1 <= len(subject.phone) <= 16):
        blocking.append(
            BlockingError(
                code="invalid_authorized_subject_contact",
                field=f"{prefix}.phone",
                message="authorized_subject.phone must be 1 to 16 characters long.",
            )
        )
    legacy_contact_count = 1 if subject.email is not None or subject.phone is not None else 0
    if legacy_contact_count + len(subject.contacts) > 3:
        blocking.append(
            BlockingError(
                code="too_many_authorized_subject_contacts",
                field=f"{prefix}.contacts",
                message="FA(3) PodmiotUpowazniony supports at most 3 contacts.",
            )
        )
    for contact_index, contact in enumerate(subject.contacts):
        if contact.email is None and contact.phone is None:
            blocking.append(
                BlockingError(
                    code="empty_authorized_subject_contact",
                    field=f"{prefix}.contacts.{contact_index}",
                    message="authorized_subject contact requires email or phone.",
                )
            )
        if contact.email is not None and ("@" not in contact.email or len(contact.email) < 3):
            blocking.append(
                BlockingError(
                    code="invalid_authorized_subject_contact",
                    field=f"{prefix}.contacts.{contact_index}.email",
                    message="authorized_subject contact email must be a valid email address.",
                )
            )
        if contact.phone is not None and not (1 <= len(contact.phone) <= 16):
            blocking.append(
                BlockingError(
                    code="invalid_authorized_subject_contact",
                    field=f"{prefix}.contacts.{contact_index}.phone",
                    message="authorized_subject contact phone must be 1 to 16 characters long.",
                )
            )


def _validate_corrected_seller(
    prefix: str,
    seller: CorrectedSeller,
    missing: list[str],
) -> None:
    if not seller.name:
        missing.append(f"{prefix}.name")
    if not seller.nip:
        missing.append(f"{prefix}.nip")
    if not seller.country_code:
        missing.append(f"{prefix}.country_code")
    if not seller.address_line_1:
        missing.append(f"{prefix}.address_line_1")


def _validate_corrected_buyer(
    prefix: str,
    buyer: CorrectedBuyer,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if not buyer.name:
        missing.append(f"{prefix}.name")
    if not buyer.identifier_type:
        missing.append(f"{prefix}.identifier_type")
    elif buyer.identifier_type == "None":
        if buyer.identifier_value:
            blocking.append(
                BlockingError(
                    code="invalid_corrected_buyer_identifier",
                    field=f"{prefix}.identifier_value",
                    message=(
                        "corrected buyer identifier_value must be empty when "
                        "identifier_type is None."
                    ),
                )
            )
        if buyer.identity_country_code:
            blocking.append(
                BlockingError(
                    code="invalid_corrected_buyer_identifier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "corrected buyer identity_country_code is not used when "
                        "identifier_type is None."
                    ),
                )
            )
    else:
        if not buyer.identifier_value:
            missing.append(f"{prefix}.identifier_value")
        if buyer.identifier_type == "Other" and not buyer.identity_country_code:
            missing.append(f"{prefix}.identity_country_code")
        if buyer.identifier_type != "Other" and buyer.identity_country_code:
            blocking.append(
                BlockingError(
                    code="invalid_corrected_buyer_identifier",
                    field=f"{prefix}.identity_country_code",
                    message=(
                        "corrected buyer identity_country_code is supported only with "
                        'identifier_type="Other".'
                    ),
                )
            )

    if buyer.address_line_1 and not buyer.address_country_code:
        missing.append(f"{prefix}.address_country_code")
    if (
        buyer.address_country_code or buyer.address_line_2 or buyer.gln
    ) and not buyer.address_line_1:
        missing.append(f"{prefix}.address_line_1")


def _validate_corrected_party_tax_ids(
    draft: InvoiceDraft,
    blocking: list[BlockingError],
) -> None:
    if draft.invoice_type in TAX_ID_ZERO_CORRECTION_TYPES:
        return

    if (
        draft.corrected_seller is not None
        and draft.corrected_seller.nip
        and draft.seller is not None
        and draft.seller.nip
        and normalize_nip(draft.corrected_seller.nip) != normalize_nip(draft.seller.nip)
    ):
        blocking.append(
            BlockingError(
                code="unsupported_corrected_party_tax_id_change",
                field="corrected_seller.nip",
                message=(
                    "Seller tax-ID corrections are not emitted through Podmiot1K; use a "
                    "zero-value correction workflow instead."
                ),
            )
        )

    if draft.buyer is None:
        return

    current_buyer_identity = _current_buyer_identity_key(draft.buyer)
    if current_buyer_identity is None:
        return
    for index, buyer in enumerate(draft.corrected_buyers):
        corrected_buyer_identity = _corrected_buyer_identity_key(buyer)
        if corrected_buyer_identity is None:
            continue
        if corrected_buyer_identity != current_buyer_identity:
            blocking.append(
                BlockingError(
                    code="unsupported_corrected_party_tax_id_change",
                    field=f"corrected_buyers.{index}.identifier_value",
                    message=(
                        "Corrected buyer identifiers in Podmiot2K must match current "
                        "buyer identifiers; wrong buyer NIP corrections require a "
                        "zero-value correction workflow."
                    ),
                )
            )
            continue
        if not draft.buyer.buyer_id or not buyer.buyer_id:
            blocking.append(
                BlockingError(
                    code="missing_corrected_buyer_linkage",
                    field=f"corrected_buyers.{index}.buyer_id",
                    message=(
                        "Corrected buyer data through Podmiot2K requires matching "
                        "buyer.buyer_id and corrected_buyers.*.buyer_id linkage."
                    ),
                )
            )
            continue
        if buyer.buyer_id != draft.buyer.buyer_id:
            blocking.append(
                BlockingError(
                    code="invalid_corrected_buyer_linkage",
                    field=f"corrected_buyers.{index}.buyer_id",
                    message=(
                        "corrected_buyers.*.buyer_id must match buyer.buyer_id "
                        "when emitting corrected buyer data through Podmiot2K."
                    ),
                )
            )


def _current_buyer_identity_key(buyer: Party) -> tuple[str, str, str | None] | None:
    if buyer.identifier_type == "Nip" and buyer.identifier_value:
        return ("Nip", normalize_nip(buyer.identifier_value), None)
    if buyer.identifier_type == "VatUe" and buyer.identifier_value:
        return ("VatUe", buyer.identifier_value.upper(), None)
    if (
        buyer.identifier_type == "Other"
        and buyer.identity_country_code
        and buyer.identifier_value
    ):
        return (
            "Other",
            buyer.identifier_value,
            buyer.identity_country_code.upper(),
        )
    if buyer.identifier_type == "None":
        return ("None", "", None)
    return None


def _corrected_buyer_identity_key(
    buyer: CorrectedBuyer,
) -> tuple[str, str, str | None] | None:
    if buyer.identifier_type == "Nip" and buyer.identifier_value:
        return ("Nip", normalize_nip(buyer.identifier_value), None)
    if buyer.identifier_type == "VatUe" and buyer.identifier_value:
        return ("VatUe", buyer.identifier_value.upper(), None)
    if (
        buyer.identifier_type == "Other"
        and buyer.identity_country_code
        and buyer.identifier_value
    ):
        return (
            "Other",
            buyer.identifier_value,
            buyer.identity_country_code.upper(),
        )
    if buyer.identifier_type == "None":
        return ("None", "", None)
    return None


def _validate_tax_id_zero_correction(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
    preview: InvoicePreview | None,
) -> None:
    if not (draft.corrected_seller is not None or draft.corrected_buyers):
        missing.append("corrected_seller_or_corrected_buyers")
    elif not _has_tax_id_change_for_zero_correction(draft):
        blocking.append(
            BlockingError(
                code="missing_tax_id_change",
                field="corrected_seller.nip",
                message=(
                    "tax_id_zero_correction requires corrected_seller or corrected_buyers "
                    "to identify an original tax ID that differs from the current party tax ID."
                ),
            )
        )

    before_lines = [line for line in draft.lines if line.before_correction]
    after_lines = [line for line in draft.lines if not line.before_correction]
    if not before_lines:
        missing.append("lines.before_correction")
    if not after_lines:
        missing.append("lines.after_zero_correction")

    for index, line in enumerate(draft.lines):
        if line.before_correction:
            continue
        if line.net_total() != Decimal("0.00") or line.vat_total() != Decimal("0.00"):
            blocking.append(
                BlockingError(
                    code="invalid_tax_id_zero_correction",
                    field=f"lines.{index}",
                    message=(
                        "tax_id_zero_correction after-correction rows must zero the invoice "
                        "value; use unit_net_price=0.00 or equivalent zero totals."
                    ),
                )
            )
            break

    if before_lines and not any(line.net_total() > Decimal("0.00") for line in before_lines):
        blocking.append(
            BlockingError(
                code="invalid_tax_id_zero_correction",
                field="lines.before_correction",
                message="tax_id_zero_correction requires positive original before-correction rows.",
            )
        )

    if preview is not None and preview.gross_total >= Decimal("0.00"):
        blocking.append(
            BlockingError(
                code="invalid_tax_id_zero_correction",
                field="lines",
                message="tax_id_zero_correction must reduce the corrected invoice gross total.",
            )
        )


def _has_tax_id_change_for_zero_correction(draft: InvoiceDraft) -> bool:
    if (
        draft.corrected_seller is not None
        and draft.corrected_seller.nip
        and draft.seller is not None
        and draft.seller.nip
        and normalize_nip(draft.corrected_seller.nip) != normalize_nip(draft.seller.nip)
    ):
        return True

    current_buyer_nip = None
    if (
        draft.buyer is not None
        and draft.buyer.identifier_type == "Nip"
        and draft.buyer.identifier_value
    ):
        current_buyer_nip = normalize_nip(draft.buyer.identifier_value)

    if current_buyer_nip is None:
        return False

    return any(
        buyer.identifier_type == "Nip"
        and buyer.identifier_value
        and normalize_nip(buyer.identifier_value) != current_buyer_nip
        for buyer in draft.corrected_buyers
    )


def _validate_attachment(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    assert draft.attachment is not None
    if not draft.attachment.data_blocks:
        missing.append("attachment.data_blocks")
        return

    for index, block in enumerate(draft.attachment.data_blocks):
        _validate_attachment_data_block(
            f"attachment.data_blocks.{index}",
            block,
            missing,
            blocking,
        )


def _validate_attachment_data_block(
    prefix: str,
    block: AttachmentDataBlock,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if block.header is not None and len(block.header) > 512:
        blocking.append(
            BlockingError(
                code="invalid_attachment_block",
                field=f"{prefix}.header",
                message="attachment data-block header must be at most 512 characters.",
            )
        )
    if not block.metadata:
        missing.append(f"{prefix}.metadata")
    for key, value in block.metadata.items():
        if not key or not value:
            blocking.append(
                BlockingError(
                    code="invalid_attachment_block",
                    field=f"{prefix}.metadata",
                    message="attachment metadata keys and values must be non-empty strings.",
                )
            )
            break
    if not block.paragraphs and not block.tables:
        missing.append(f"{prefix}.paragraphs_or_tables")
    elif len(block.paragraphs) > 10:
        blocking.append(
            BlockingError(
                code="invalid_attachment_block",
                field=f"{prefix}.paragraphs",
                message="attachment text blocks can contain at most 10 paragraphs.",
            )
        )
    for paragraph_index, paragraph in enumerate(block.paragraphs):
        if not paragraph or len(paragraph) > 512:
            blocking.append(
                BlockingError(
                    code="invalid_attachment_block",
                    field=f"{prefix}.paragraphs.{paragraph_index}",
                    message="attachment paragraphs must be 1 to 512 characters long.",
                )
            )
            break
    for table_index, table in enumerate(block.tables):
        _validate_attachment_table(f"{prefix}.tables.{table_index}", table, missing, blocking)


def _validate_attachment_table(
    prefix: str,
    table: AttachmentTable,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if table.description is not None and len(table.description) > 512:
        blocking.append(
            BlockingError(
                code="invalid_attachment_table",
                field=f"{prefix}.description",
                message="attachment table description must be at most 512 characters.",
            )
        )
    for key, value in table.metadata.items():
        if not key or not value:
            blocking.append(
                BlockingError(
                    code="invalid_attachment_table",
                    field=f"{prefix}.metadata",
                    message="attachment table metadata keys and values must be non-empty strings.",
                )
            )
            break
    if not table.column_types:
        missing.append(f"{prefix}.column_types")
    if table.column_names is not None and len(table.column_names) != len(table.column_types):
        blocking.append(
            BlockingError(
                code="invalid_attachment_table",
                field=f"{prefix}.column_names",
                message="attachment table column_names must match column_types length.",
            )
        )
    if not table.rows:
        missing.append(f"{prefix}.rows")
        return
    if len(table.rows) > 1000:
        blocking.append(
            BlockingError(
                code="invalid_attachment_table",
                field=f"{prefix}.rows",
                message="attachment table can contain at most 1000 rows.",
            )
        )
    for row_index, row in enumerate(table.rows):
        if len(row) != len(table.column_types):
            blocking.append(
                BlockingError(
                    code="invalid_attachment_table",
                    field=f"{prefix}.rows.{row_index}",
                    message="attachment table rows must have exactly one cell per column_type.",
                )
            )
            break
        for column_index, value in enumerate(row):
            _validate_attachment_table_cell(
                f"{prefix}.rows.{row_index}.{column_index}",
                value,
                table.column_types[column_index],
                table.summary is not None,
                blocking,
            )
    if table.summary is not None and len(table.summary) != len(table.column_types):
        blocking.append(
            BlockingError(
                code="invalid_attachment_table",
                field=f"{prefix}.summary",
                message="attachment table summary must match column_types length.",
            )
        )


def _validate_attachment_table_cell(
    field: str,
    value: str,
    column_type: str,
    has_explicit_summary: bool,
    blocking: list[BlockingError],
) -> None:
    if value in {"", "-"}:
        if column_type in {"decimal", "integer"} and not has_explicit_summary:
            blocking.append(
                BlockingError(
                    code="invalid_attachment_table",
                    field=field,
                    message=(
                        "blank numeric attachment table cells require an explicit summary."
                    ),
                )
            )
        return
    try:
        if column_type in {"decimal", "integer"}:
            parsed = Decimal(value)
            if column_type == "integer" and parsed != parsed.to_integral_value():
                raise ValueError("integer column requires an integer value")
        elif column_type == "date":
            _ = date.fromisoformat(value)
        elif column_type == "datetime":
            _ = datetime.fromisoformat(value)
        elif column_type == "time":
            _ = time.fromisoformat(value)
    except (InvalidOperation, ValueError):
        blocking.append(
            BlockingError(
                code="invalid_attachment_table",
                field=field,
                message=f"attachment table cell value is not valid for {column_type}.",
            )
        )
        return


def compute_preview(draft: InvoiceDraft) -> InvoicePreview:
    if draft.summary_overrides is not None:
        net_total = _summary_net_total(draft.summary_overrides)
        vat_total = _summary_vat_total(draft.summary_overrides)
        return InvoicePreview(
            net_total=net_total,
            vat_total=vat_total,
            gross_total=money(draft.summary_overrides.total_gross or net_total + vat_total),
            currency=draft.currency,
            line_count=len(draft.lines),
        )

    net_total = money(
        sum(
            (_correction_line_multiplier(draft, line) * line.net_total() for line in draft.lines),
            Decimal("0.00"),
        )
    )
    vat_total = money(
        sum(
            (_correction_line_multiplier(draft, line) * line.vat_total() for line in draft.lines),
            Decimal("0.00"),
        )
    )
    return InvoicePreview(
        net_total=net_total,
        vat_total=vat_total,
        gross_total=money(net_total + vat_total),
        currency=draft.currency,
        line_count=len(draft.lines),
    )


def _correction_line_multiplier(draft: InvoiceDraft, line: InvoiceLine) -> Decimal:
    if draft.invoice_type in CORRECTION_INVOICE_TYPES and line.before_correction:
        return Decimal("-1")
    return Decimal("1")


def _validate_summary_overrides(
    draft: InvoiceDraft,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    summary = draft.summary_overrides
    if summary is None:
        return

    if not _summary_has_any_value(summary):
        blocking.append(
            BlockingError(
                code="invalid_summary_overrides",
                field="summary_overrides",
                message="summary_overrides requires at least one explicit summary amount.",
            )
        )
        return

    if summary.total_gross is None:
        missing.append("summary_overrides.total_gross")

    if draft.currency.upper() == "PLN":
        for field_name in SUMMARY_VAT_TOTAL_PLN_FIELDS:
            if getattr(summary, field_name) is not None:
                blocking.append(
                    BlockingError(
                        code="invalid_summary_override_currency",
                        field=f"summary_overrides.{field_name}",
                        message=(
                            "summary_overrides PLN VAT-conversion totals are valid only "
                            "for non-PLN invoices."
                ),
            )
        )

    if not draft.lines and not _is_rowless_summary_correction(draft):
        blocking.append(
            BlockingError(
                code="unsupported_rowless_summary_invoice",
                field="summary_overrides",
                message=(
                    "Rowless summary_overrides are supported only for ordinary, "
                    "advance_correction, and final_correction invoices."
                ),
            )
        )

    if summary.total_gross is None:
        return

    expected_gross = money(_summary_net_total(summary) + _summary_vat_total(summary))
    if money(summary.total_gross) != expected_gross:
        blocking.append(
            BlockingError(
                code="invalid_summary_override_totals",
                field="summary_overrides.total_gross",
                message=(
                    "summary_overrides.total_gross must equal the sum of supplied "
                    "summary net and VAT buckets."
                ),
            )
        )


def _summary_has_any_value(summary: InvoiceSummaryOverrides) -> bool:
    return any(getattr(summary, field_name) is not None for field_name in SUMMARY_TOTAL_FIELDS)


def _summary_net_total(summary: InvoiceSummaryOverrides) -> Decimal:
    return money(
        sum(
            (
                getattr(summary, field_name) or Decimal("0.00")
                for field_name in SUMMARY_NET_TOTAL_FIELDS
            ),
            Decimal("0.00"),
        )
    )


def _summary_vat_total(summary: InvoiceSummaryOverrides) -> Decimal:
    return money(
        sum(
            (
                getattr(summary, field_name) or Decimal("0.00")
                for field_name in SUMMARY_VAT_TOTAL_FIELDS
            ),
            Decimal("0.00"),
        )
    )


def _is_rowless_summary_correction(draft: InvoiceDraft) -> bool:
    return (
        draft.invoice_type in {"correction", "advance_correction", "final_correction"}
        and draft.summary_overrides is not None
        and not draft.lines
    )


def _require_party(
    prefix: str,
    party: Party | None,
    missing: list[str],
    *,
    require_identifier: bool,
    require_name_address: bool = True,
) -> None:
    if party is None:
        if require_name_address:
            missing.extend(
                [
                    f"{prefix}.name",
                    f"{prefix}.country_code",
                    f"{prefix}.address_line_1",
                    f"{prefix}.address_line_2",
                ]
            )
        if require_identifier:
            missing.extend([f"{prefix}.identifier_type", f"{prefix}.identifier_value"])
        else:
            missing.append(f"{prefix}.nip")
        return

    if require_name_address and not party.name:
        missing.append(f"{prefix}.name")
    if require_name_address and not party.country_code:
        missing.append(f"{prefix}.country_code")
    if require_name_address and not party.address_line_1:
        missing.append(f"{prefix}.address_line_1")
    if require_name_address and not party.address_line_2:
        missing.append(f"{prefix}.address_line_2")

    if require_identifier:
        if not party.identifier_type:
            missing.append(f"{prefix}.identifier_type")
        if party.identifier_type != "None" and not party.identifier_value:
            missing.append(f"{prefix}.identifier_value")
    elif not party.nip:
        missing.append(f"{prefix}.nip")


def _validate_seller_party(
    seller: Party | None,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if seller is None:
        return
    if seller.nip and not is_valid_fa3_nip(seller.nip):
        blocking.append(
            BlockingError(
                code="invalid_seller_identifier",
                field="seller.nip",
                message="seller.nip must match the FA(3) NIP shape.",
            )
        )
    if seller.identity_country_code:
        blocking.append(
            BlockingError(
                code="unsupported_seller_identity_country",
                field="seller.identity_country_code",
                message="seller.identity_country_code is not used for FA(3) Podmiot1.",
            )
        )
    if seller.country_code and not is_valid_fa3_country_code(seller.country_code):
        blocking.append(
            BlockingError(
                code="invalid_seller_address_country",
                field="seller.country_code",
                message="seller.country_code must be a supported FA(3) country code.",
            )
        )
    _validate_party_correspondence("seller", seller, missing, blocking)


def _validate_buyer_party(
    buyer: Party | None,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if buyer is None:
        return
    if buyer.taxpayer_status is not None:
        blocking.append(
            BlockingError(
                code="unsupported_buyer_taxpayer_status",
                field="buyer.taxpayer_status",
                message="buyer.taxpayer_status is supported only for FA(3) Podmiot1.",
            )
        )
    if buyer.country_code and not is_valid_fa3_country_code(buyer.country_code):
        blocking.append(
            BlockingError(
                code="invalid_buyer_address_country",
                field="buyer.country_code",
                message="buyer.country_code must be a supported FA(3) country code.",
            )
        )
    if buyer.identifier_type == "Nip" and buyer.identifier_value:
        if not is_valid_fa3_nip(buyer.identifier_value):
            blocking.append(
                BlockingError(
                    code="invalid_buyer_identifier",
                    field="buyer.identifier_value",
                    message="buyer.identifier_value must match the FA(3) NIP shape.",
                )
            )
    elif buyer.identifier_type == "VatUe" and buyer.identifier_value:
        if not is_valid_fa3_eu_vat_id(buyer.identifier_value):
            blocking.append(
                BlockingError(
                    code="invalid_buyer_identifier",
                    field="buyer.identifier_value",
                    message="buyer.identifier_value must match the FA(3) EU VAT shape.",
                )
            )
    elif buyer.identifier_type == "Other":
        if not buyer.identity_country_code:
            missing.append("buyer.identity_country_code")
        elif not is_valid_fa3_country_code(buyer.identity_country_code):
            blocking.append(
                BlockingError(
                    code="invalid_buyer_identity_country",
                    field="buyer.identity_country_code",
                    message=(
                        "buyer.identity_country_code must be a supported FA(3) "
                        "country code when identifier_type is Other."
                    ),
                )
            )
        if buyer.identifier_value and not is_valid_fa3_other_id(buyer.identifier_value):
            blocking.append(
                BlockingError(
                    code="invalid_buyer_identifier",
                    field="buyer.identifier_value",
                    message=(
                        "buyer.identifier_value must be 1 to 50 characters when "
                        "identifier_type is Other."
                    ),
                )
            )
    if buyer.identifier_type != "Other" and buyer.identity_country_code:
        blocking.append(
            BlockingError(
                code="unsupported_buyer_identity_country",
                field="buyer.identity_country_code",
                message=(
                    "buyer.identity_country_code is supported only when "
                    "buyer.identifier_type is Other."
                ),
            )
        )
    _validate_party_correspondence("buyer", buyer, missing, blocking)


def _validate_party_correspondence(
    prefix: str,
    party: Party,
    missing: list[str],
    blocking: list[BlockingError],
) -> None:
    if party.correspondence_address_line_1 and not party.correspondence_country_code:
        missing.append(f"{prefix}.correspondence_country_code")
    if (
        party.correspondence_country_code
        or party.correspondence_address_line_2
        or party.correspondence_gln
    ) and not party.correspondence_address_line_1:
        missing.append(f"{prefix}.correspondence_address_line_1")
    if (
        party.correspondence_country_code
        and not is_valid_fa3_country_code(party.correspondence_country_code)
    ):
        blocking.append(
            BlockingError(
                code=f"invalid_{prefix}_correspondence_country",
                field=f"{prefix}.correspondence_country_code",
                message=(
                    f"{prefix}.correspondence_country_code must be a supported "
                    "FA(3) country code."
                ),
            )
        )


def _require_simplified_other_buyer_address(
    buyer: Party,
    missing: list[str],
) -> None:
    if buyer.identifier_type != "Other":
        return
    if not buyer.identity_country_code:
        missing.append("buyer.identity_country_code")
    if not buyer.country_code:
        missing.append("buyer.country_code")
    if not buyer.address_line_1:
        missing.append("buyer.address_line_1")
