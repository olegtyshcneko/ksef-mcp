from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol, cast
from zoneinfo import ZoneInfo

from ksef2.domain.models.fa3 import InvoiceAddress
from ksef2.domain.models.fa3 import (
    NewTransportMeansItem as KsefNewTransportMeansItem,
)
from ksef2.domain.models.fa3.body import (
    InvoiceSummaryOverrides as KsefInvoiceSummaryOverrides,
)
from ksef2.domain.models.fa3.body.order import InvoiceOrderLine
from ksef2.domain.models.fa3.body.row import GtuCode, InvoiceRow
from ksef2.domain.models.fa3.body.tax import SaleCategory as KsefSaleCategory
from ksef2.domain.models.fa3.body.tax import TaxRegime, VatClassification
from ksef2.domain.models.fa3.body.transaction import (
    TransactionAddress as KsefTransactionAddress,
)
from ksef2.domain.models.fa3.body.transaction import (
    TransactionIdentity as KsefTransactionIdentity,
)
from ksef2.domain.models.fa3.party import ContactInfoTuple
from ksef2.fa3 import FA3InvoiceBuilder, VatRate
from ksef2.infra.mappers.invoices.fa3.domain.subject import to_spec as address_to_spec
from ksef2.infra.schema.fa3.models.elementarne_typy_danych_v10_0_e import Twybor1
from ksef2.infra.schema.fa3.models.kody_krajow_v10_0_e import TkodKraju
from ksef2.infra.schema.fa3.models.schemat import (
    __NAMESPACE__,
    Faktura,
    FakturaFaFakturaZaliczkowa,
    FakturaFaRozliczenie,
    FakturaFaRozliczenieObciazenia,
    FakturaFaRozliczenieOdliczenia,
    FakturaFaZaliczkaCzesciowa,
    FakturaPodmiot1AdresKoresp,
    FakturaPodmiotUpowazniony,
    FakturaPodmiotUpowaznionyDaneKontaktowe,
    Tpodmiot1,
    TrodzajFaktury,
    TrolaPodmiotuUpowaznionego,
    TstatusInfoPodatnika,
)
from xsdata.formats.dataclass.serializers import XmlSerializer
from xsdata.formats.dataclass.serializers.config import SerializerConfig

from ksef_mcp.draft.models import (
    LINE_SALE_CATEGORY_RATES,
    LINE_SALE_CATEGORY_TREATMENTS,
    AdditionalDescription,
    AdvanceInvoiceReference,
    AdvancePaymentReceived,
    AuthorizedSubject,
    AuthorizedSubjectRole,
    CorrectedBuyer,
    FooterRegistryEntry,
    InvoiceDraft,
    InvoiceLine,
    InvoiceSummaryOverrides,
    LineVatTreatment,
    NewTransportMeansItem,
    Party,
    Payment,
    PaymentBankAccount,
    PaymentPartialPayment,
    PaymentTerm,
    SellerTaxpayerStatus,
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

SYSTEM_INFO = "ksef-mcp"
PaymentMethod = Literal["cash", "card", "voucher", "check", "credit", "bank_transfer", "mobile"]
PAYMENT_METHOD_MAP = {
    "transfer": "bank_transfer",
    "bank_transfer": "bank_transfer",
}
AUTHORIZED_SUBJECT_ROLE_MAP: dict[AuthorizedSubjectRole, TrolaPodmiotuUpowaznionego] = {
    "enforcement_authority": TrolaPodmiotuUpowaznionego.VALUE_1,
    "court_bailiff": TrolaPodmiotuUpowaznionego.VALUE_2,
    "tax_representative": TrolaPodmiotuUpowaznionego.VALUE_3,
}
SELLER_TAXPAYER_STATUS_MAP: dict[SellerTaxpayerStatus, TstatusInfoPodatnika] = {
    "liquidation": TstatusInfoPodatnika.VALUE_1,
    "restructuring": TstatusInfoPodatnika.VALUE_2,
    "bankruptcy": TstatusInfoPodatnika.VALUE_3,
    "inherited_enterprise": TstatusInfoPodatnika.VALUE_4,
}
TRANSACTION_TRANSPORT_MIN_UTC = datetime(2021, 10, 1, 0, 0, 0, tzinfo=UTC)
TRANSACTION_TRANSPORT_MAX_UTC = datetime(2050, 1, 1, 23, 59, 59, tzinfo=UTC)
WARSAW_TIMEZONE = ZoneInfo("Europe/Warsaw")
KRS_PATTERN = re.compile(r"^\d{10}$")
REGON_PATTERN = re.compile(r"^(\d{9}|\d{14})$")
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
PUBLIC_BUYER_MARKER_THIRD_PARTY_ROLES = (
    ("jst_subordinate_unit", "jst_recipient"),
    ("vat_group_member", "vat_group_recipient"),
)
PUBLIC_BUYER_MARKER_IDENTIFIER_TYPES = {"Nip", "Internal"}


class RowsBuilder(Protocol):
    def add_line_model(self, line: InvoiceRow) -> object: ...

    def add_line(
        self,
        *,
        name: str,
        quantity: Decimal,
        unit_price_net: Decimal | None = None,
        unit_price_gross: Decimal | None = None,
        net_amount: Decimal | None = None,
        vat_amount: Decimal | None = None,
        gross_amount: Decimal | None = None,
        vat_rate: VatRate | None = None,
        vat_classification: VatClassification | None = None,
        unit_of_measure: str,
        discount_amount: Decimal | None = None,
        tax_regime: str = "standard",
        sale_category: str | None = None,
        vat_rate_xii: Decimal | None = None,
        annex_15_marker: bool | None = None,
        gtu_code: GtuCode | None = None,
        procedure: str | None = None,
        supply_date: date | None = None,
        excise_amount: Decimal | None = None,
        currency_exchange_rate: Decimal | None = None,
        unique_id: str | None = None,
        sku: str | None = None,
        gtin: str | None = None,
        pkwiu: str | None = None,
        cn: str | None = None,
        pkob: str | None = None,
        before_correction: bool = False,
    ) -> object: ...


class OrderBuilder(Protocol):
    def add_line_model(self, line: InvoiceOrderLine) -> object: ...

    def add_line(
        self,
        *,
        gross_amount: Decimal,
        vat_rate: VatRate | None = None,
        vat_classification: VatClassification | None = None,
        name: str | None = None,
        quantity: Decimal | None = None,
        unit_of_measure: str | None = None,
        unit_price_net: Decimal | None = None,
        tax_regime: str = "standard",
        sale_category: str | None = None,
        vat_rate_xii: Decimal | None = None,
        annex_15_marker: bool | None = None,
        gtu_code: str | None = None,
        procedure: str | None = None,
        excise_amount: Decimal | None = None,
        unique_id: str | None = None,
        sku: str | None = None,
        gtin: str | None = None,
        pkwiu: str | None = None,
        cn: str | None = None,
        pkob: str | None = None,
        before_correction: bool = False,
    ) -> object: ...


class AdvanceDetailsBuilder(Protocol):
    def add_partial_payment(
        self,
        *,
        payment_date: date,
        amount: Decimal,
        currency_exchange_rate: Decimal | None = None,
    ) -> object: ...

    def add_invoice_reference(
        self,
        *,
        ksef_id: str | None = None,
        invoice_number: str | None = None,
        outside_ksef: bool = False,
        deduction_amount: Decimal | None = None,
        deduction_reason: str | None = None,
    ) -> object: ...


class CorrectionDetailsBuilder(Protocol):
    def reason(self, value: str | None) -> object: ...

    def effect_type(self, value: str | None) -> object: ...

    def add_corrected_invoice(
        self,
        *,
        issue_date: date,
        invoice_number: str,
        ksef_id: str | None = None,
        outside_ksef: bool = False,
    ) -> object: ...

    def corrected_seller(
        self,
        *,
        name: str,
        tax_id: str,
        country_code: str,
        address_line_1: str,
        address_line_2: str | None = None,
        vat_prefix: str | None = None,
    ) -> object: ...

    def add_corrected_buyer(
        self,
        *,
        name: str,
        tax_id: str | None = None,
        eu_vat_id: str | None = None,
        country_code: str | None = None,
        address_country_code: str | None = None,
        other_id: str | None = None,
        no_id: bool = False,
        address_line_1: str | None = None,
        address_line_2: str | None = None,
        buyer_id: str | None = None,
    ) -> object: ...


def build_fa3_xml(draft: InvoiceDraft) -> str:
    _require_ready_shape(draft)
    assert draft.seller is not None
    assert draft.buyer is not None
    assert draft.issue_date is not None
    assert draft.sale_date is not None
    assert draft.invoice_number is not None
    assert draft.payment is not None

    builder = FA3InvoiceBuilder()
    builder.header(system_info=SYSTEM_INFO)
    _add_seller(builder, draft.seller)
    _add_buyer(builder, draft.buyer)
    _add_third_parties(builder, draft)
    _add_attachment(builder, draft)
    _add_footer(builder, draft)

    body: Any
    if draft.invoice_type == "advance":
        body = builder.advance()
        _add_advance_body(body, draft)
    elif draft.invoice_type == "final":
        body = builder.settlement()
        _add_final_settlement_body(body, draft)
    elif draft.invoice_type == "simplified":
        body = builder.simplified()
        _add_standard_rows(body, draft)
    elif draft.invoice_type in {"correction", "tax_id_zero_correction"}:
        body = builder.correction()
        _add_correction_body(body, draft)
    elif _is_rowless_advance_correction(draft):
        # ksef2 0.17.0 rejects rowless KOR_ZAL bodies before mapping, although
        # FA(3) permits omitted FaWiersz/Zamowienie for source-summary corrections.
        body = builder.correction()
        _add_correction_body(body, draft)
    elif draft.invoice_type == "advance_correction":
        body = builder.correction_advance()
        _add_advance_body(body, draft)
        _add_correction_details(body, draft)
    elif _is_rowless_final_correction(draft):
        # ksef2 0.17.0 rejects rowless KOR_ROZ bodies before mapping, although
        # FA(3) permits omitted FaWiersz. Build an accepted correction body and
        # patch the generated schema back to KOR_ROZ below.
        body = builder.correction()
        _add_correction_body(body, draft)
    elif draft.invoice_type == "final_correction":
        body = builder.correction_settlement()
        _add_final_settlement_body(body, draft)
        _add_correction_details(body, draft)
    else:
        body = builder.standard()
        _add_standard_rows(body, draft)

    _add_common_body_fields(body, draft)
    _add_transaction_conditions(body, draft)
    _add_settlement_adjustments(body, draft)
    _add_payment_and_annotations(body, draft)

    body.done()
    spec = builder.to_spec()
    _patch_primary_party_overrides(spec, draft)
    _patch_advance_order_total(spec, draft)
    _patch_rowless_advance_correction(spec, draft)
    _patch_rowless_final_correction(spec, draft)
    _patch_settlement_adjustments(spec, draft)
    if draft.return_of_excise:
        # ksef2 0.17.0 reads ZwrotAkcyzy but does not map return_of_excise on write.
        spec.fa.zwrot_akcyzy = Twybor1.VALUE_1
    if draft.authorized_subject is not None:
        spec.podmiot_upowazniony = _authorized_subject_to_spec(draft.authorized_subject)
    return _serialize_fa3_spec(spec)


def _is_rowless_final_correction(draft: InvoiceDraft) -> bool:
    return (
        draft.invoice_type == "final_correction"
        and draft.summary_overrides is not None
        and not draft.lines
    )


def _is_rowless_advance_correction(draft: InvoiceDraft) -> bool:
    return (
        draft.invoice_type == "advance_correction"
        and draft.summary_overrides is not None
        and not draft.lines
    )


def _add_common_body_fields(body: Any, draft: InvoiceDraft) -> None:
    assert draft.issue_date is not None
    assert draft.sale_date is not None
    assert draft.invoice_number is not None

    if draft.fp_invoice:
        body.mark_fp()
    if draft.related_party_transaction:
        body.related_party_transaction()
    body.currency(draft.currency.upper())
    if draft.currency.upper() != "PLN":
        assert draft.exchange_rate is not None
        assert draft.exchange_rate.rate is not None
        body.vat_currency_exchange_rate(draft.exchange_rate.rate)
    if draft.summary_overrides is not None:
        body.summary_overrides(_summary_overrides_to_ksef(draft.summary_overrides))
    body.issue_date(draft.issue_date)
    if draft.issue_place is not None:
        body.issue_place(draft.issue_place)
    body.invoice_number(draft.invoice_number)
    for document_number in draft.warehouse_documents:
        body.add_warehouse_document(document_number)
    if draft.billing_period_start is not None:
        body.billing_period(
            period_start=draft.billing_period_start,
            period_end=draft.sale_date,
        )
    else:
        body.date_of_supply(draft.sale_date)
    for description in draft.additional_descriptions:
        assert description.key is not None
        assert description.value is not None
        body.add_description(
            key=description.key,
            value=description.value,
            row_number=description.row_number,
        )
    if draft.return_of_excise:
        body.return_of_excise(True)


def _summary_overrides_to_ksef(
    summary: InvoiceSummaryOverrides,
) -> KsefInvoiceSummaryOverrides:
    return KsefInvoiceSummaryOverrides(**summary.model_dump())


def _add_standard_rows(body: Any, draft: InvoiceDraft) -> None:
    rows = body.rows()
    for line in draft.lines:
        _add_line(rows, line)
    rows.done()


def _add_advance_body(body: Any, draft: InvoiceDraft) -> None:
    order = body.order()
    for line in draft.lines:
        _add_order_line(order, line)
    order.done()

    advance = body.advance()
    if draft.advance_amount_before_correction is not None:
        advance.amount_before_correction(draft.advance_amount_before_correction)
        advance.currency_exchange_rate_before_correction(
            draft.advance_currency_exchange_rate_before_correction
        )
    for payment in draft.advance_payments:
        assert payment.payment_date is not None
        assert payment.amount is not None
        advance.add_partial_payment(
            payment_date=payment.payment_date,
            amount=payment.amount,
            currency_exchange_rate=payment.currency_exchange_rate,
        )
    advance.done()


def _add_final_settlement_body(body: Any, draft: InvoiceDraft) -> None:
    if draft.lines:
        _add_standard_rows(body, draft)

    advance = body.advance()
    if draft.advance_amount_before_correction is not None:
        advance.amount_before_correction(draft.advance_amount_before_correction)
        advance.currency_exchange_rate_before_correction(
            draft.advance_currency_exchange_rate_before_correction
        )
    for reference in draft.advance_invoice_references:
        advance.add_invoice_reference(
            ksef_id=reference.ksef_id,
            invoice_number=reference.invoice_number,
            outside_ksef=reference.outside_ksef,
            deduction_amount=reference.deduction_amount,
            deduction_reason=reference.deduction_reason,
        )
    advance.done()


def _add_correction_body(body: Any, draft: InvoiceDraft) -> None:
    if draft.lines:
        _add_standard_rows(body, draft)
    _add_correction_details(body, draft)


def _add_correction_details(body: Any, draft: InvoiceDraft) -> None:
    correction = body.correction()
    correction.reason(draft.correction_reason)
    if draft.correction_effect_type is not None:
        correction.effect_type(draft.correction_effect_type)
    if draft.corrected_invoice_period is not None:
        correction.corrected_invoice_period(draft.corrected_invoice_period)
    if draft.corrected_invoice_number_override is not None:
        correction.corrected_invoice_number_override(
            draft.corrected_invoice_number_override
        )
    for reference in draft.corrected_invoice_references:
        assert reference.issue_date is not None
        assert reference.invoice_number is not None
        correction.add_corrected_invoice(
            issue_date=reference.issue_date,
            invoice_number=reference.invoice_number,
            ksef_id=reference.ksef_id,
            outside_ksef=reference.outside_ksef,
        )
    if draft.corrected_seller is not None and draft.invoice_type != "tax_id_zero_correction":
        assert draft.corrected_seller.name is not None
        assert draft.corrected_seller.nip is not None
        assert draft.corrected_seller.country_code is not None
        assert draft.corrected_seller.address_line_1 is not None
        correction.corrected_seller(
            name=draft.corrected_seller.name,
            tax_id=normalize_nip(draft.corrected_seller.nip),
            country_code=draft.corrected_seller.country_code,
            address_line_1=draft.corrected_seller.address_line_1,
            address_line_2=draft.corrected_seller.address_line_2,
            gln=draft.corrected_seller.gln,
            vat_prefix=draft.corrected_seller.vat_prefix,
        )
    if draft.invoice_type == "tax_id_zero_correction":
        correction.done()
        return

    for buyer in draft.corrected_buyers:
        assert buyer.name is not None
        correction.add_corrected_buyer(
            name=buyer.name,
            tax_id=normalize_nip(buyer.identifier_value or "")
            if buyer.identifier_type == "Nip"
            else None,
            eu_vat_id=buyer.identifier_value if buyer.identifier_type == "VatUe" else None,
            country_code=buyer.identity_country_code if buyer.identifier_type == "Other" else None,
            address_country_code=buyer.address_country_code,
            other_id=buyer.identifier_value if buyer.identifier_type == "Other" else None,
            no_id=buyer.identifier_type == "None",
            address_line_1=buyer.address_line_1,
            address_line_2=buyer.address_line_2,
            gln=buyer.gln,
            buyer_id=buyer.buyer_id,
        )
    correction.done()


def _add_payment_and_annotations(body: Any, draft: InvoiceDraft) -> None:
    assert draft.payment is not None
    annotations = body.annotations()
    has_annotations = False
    if draft.payment.split_payment:
        annotations.split_payment()
        has_annotations = True
    if draft.cash_accounting:
        annotations.cash_accounting()
        has_annotations = True
    if draft.self_billing:
        annotations.self_billing()
        has_annotations = True
    if any(line.vat_treatment == "reverse_charge" for line in draft.lines):
        annotations.reverse_charge_annotation()
        has_annotations = True
    if any(line.vat_treatment == "exempt" for line in draft.lines):
        assert draft.vat_exemption is not None
        annotations.tax_exemption(**_vat_exemption_kwargs(draft.vat_exemption))
        has_annotations = True
    if draft.simplified_procedure:
        annotations.simplified_procedure()
        has_annotations = True
    if draft.margin_procedure is not None:
        annotations.margin_procedure(draft.margin_procedure)
        has_annotations = True
    if draft.new_transport_supply is not None:
        annotations.new_transport_supply(
            article_42_5_required=draft.new_transport_supply.article_42_5_required
        )
        for item in draft.new_transport_supply.items:
            annotations.add_new_transport_item_model(_new_transport_item_to_ksef(item))
        has_annotations = True
    if has_annotations:
        # ksef2 0.17.0's done() empty check ignores new-transport state, so commit the
        # built annotation context directly.
        body._set_annotations(annotations.build())

    _add_payment_details(body, draft.payment)


def _add_payment_details(body: Any, payment_model: Payment) -> None:
    payment = body.payment()
    if payment_model.settlement_status == "paid":
        payment.already_paid(payment_model.payment_date)
    else:
        payment.unpaid()
        if payment_model.settlement_status in {"partial", "final_partial"}:
            payment.partial_payment_status(
                "partial"
                if payment_model.settlement_status == "partial"
                else "final"
            )
            for partial_payment in payment_model.partial_payments:
                _add_partial_payment(payment, partial_payment)

    if payment_model.other_method:
        assert payment_model.description is not None
        payment.other_form()
        payment.description(payment_model.description)
    else:
        payment_method = PAYMENT_METHOD_MAP.get(
            payment_model.method or "",
            payment_model.method,
        )
        if payment_method:
            payment.via(_payment_method(payment_method))
    if payment_model.due_date is not None:
        payment.due_on(payment_model.due_date)
    for term in payment_model.payment_terms:
        _add_payment_term(payment, term)
    if payment_model.bank_account:
        payment.bank_account(payment_model.bank_account)
    for account in payment_model.bank_accounts:
        _add_payment_bank_account(payment, account)
    for account in payment_model.factor_bank_accounts:
        _add_factor_payment_bank_account(payment, account)
    if (
        payment_model.discount_terms is not None
        and payment_model.discount_amount is not None
    ):
        payment.skonto(
            terms=payment_model.discount_terms,
            amount=payment_model.discount_amount,
        )
    if payment_model.payment_link is not None:
        payment.payment_link(payment_model.payment_link)
    if payment_model.ipksef is not None:
        payment.ipksef(payment_model.ipksef)
    payment.done()


def _add_partial_payment(payment: Any, partial_payment: PaymentPartialPayment) -> None:
    assert partial_payment.amount is not None
    assert partial_payment.payment_date is not None
    payment_method = PAYMENT_METHOD_MAP.get(
        partial_payment.method or "",
        partial_payment.method,
    )
    payment.add_partial_payment(
        amount=partial_payment.amount,
        payment_date=partial_payment.payment_date,
        payment_form=_payment_method(payment_method) if payment_method else None,
        other_payment_form=partial_payment.other_method,
        payment_description=partial_payment.description,
    )


def _add_payment_term(payment: Any, term: PaymentTerm) -> None:
    if (
        term.quantity is not None
        and term.unit is not None
        and term.starting_event is not None
    ):
        payment.due_with_description(
            quantity=term.quantity,
            unit=term.unit,
            starting_event=term.starting_event,
            due_date=term.due_date,
        )
        return
    assert term.due_date is not None
    payment.due_on(term.due_date)


def _add_payment_bank_account(payment: Any, account: PaymentBankAccount) -> None:
    assert account.account_number is not None
    payment.bank_account(
        account.account_number,
        swift=account.swift,
        bank_name=account.bank_name,
        account_description=account.account_description,
        own_bank_account_type=account.own_bank_account_type,
    )


def _add_factor_payment_bank_account(payment: Any, account: PaymentBankAccount) -> None:
    assert account.account_number is not None
    payment.factor_bank_account(
        account.account_number,
        swift=account.swift,
        bank_name=account.bank_name,
        account_description=account.account_description,
        own_bank_account_type=account.own_bank_account_type,
    )


def _add_transaction_conditions(body: Any, draft: InvoiceDraft) -> None:
    if draft.transaction_conditions is None:
        return

    transaction = body.transaction()
    if draft.transaction_conditions.delivery_terms is not None:
        transaction.delivery_terms(draft.transaction_conditions.delivery_terms)
    for lot_number in draft.transaction_conditions.lot_numbers:
        transaction.add_lot_number(lot_number)
    if (
        draft.transaction_conditions.contract_exchange_rate is not None
        or draft.transaction_conditions.contract_currency is not None
    ):
        transaction.contract_exchange(
            rate=draft.transaction_conditions.contract_exchange_rate,
            currency=draft.transaction_conditions.contract_currency,
        )
    if draft.transaction_conditions.intermediary_entity:
        transaction.intermediary_entity()
    for contract in draft.transaction_conditions.contracts:
        transaction.add_contract(
            contract_date=contract.contract_date,
            contract_number=contract.contract_number,
        )
    for order in draft.transaction_conditions.orders:
        transaction.add_order(
            order_date=order.order_date,
            order_number=order.order_number,
        )
    for transport in draft.transaction_conditions.transports:
        transaction.add_transport(
            transport_type=transport.transport_type,
            other_transport=transport.other_transport,
            other_transport_description=transport.other_transport_description,
            carrier_identity=_transaction_carrier_identity_to_ksef(
                transport.carrier_identity
            ),
            carrier_address=_transaction_address_to_ksef(transport.carrier_address),
            transport_order_number=transport.transport_order_number,
            cargo_type=transport.cargo_type,
            other_cargo=transport.other_cargo,
            other_cargo_description=transport.other_cargo_description,
            packaging_unit=transport.packaging_unit,
            transport_start=transport.transport_start,
            transport_end=transport.transport_end,
            shipping_from=_transaction_address_to_ksef(transport.shipping_from),
            shipping_via=[
                _required_transaction_address_to_ksef(address)
                for address in transport.shipping_via
            ],
            shipping_to=_transaction_address_to_ksef(transport.shipping_to),
        )
    transaction.done()


def _add_settlement_adjustments(body: Any, draft: InvoiceDraft) -> None:
    if draft.settlement is None:
        return
    if not hasattr(body, "settlement"):
        return
    settlement = body.settlement()
    for charge in draft.settlement.charges:
        assert charge.amount is not None
        assert charge.reason is not None
        settlement.add_charge(amount=charge.amount, reason=charge.reason)
    for deduction in draft.settlement.deductions:
        assert deduction.amount is not None
        assert deduction.reason is not None
        settlement.add_deduction(amount=deduction.amount, reason=deduction.reason)
    if draft.settlement.amount_due is not None:
        settlement.amount_due(draft.settlement.amount_due)
    if draft.settlement.amount_to_settle is not None:
        settlement.amount_to_settle(draft.settlement.amount_to_settle)
    settlement.done()


def _add_seller(builder: FA3InvoiceBuilder, seller: Party) -> None:
    assert seller.name is not None
    assert seller.country_code is not None
    assert seller.address_line_1 is not None
    assert seller.address_line_2 is not None
    assert seller.nip is not None
    builder.seller(
        name=seller.name,
        country_code=seller.country_code,
        address_line_1=seller.address_line_1,
        address_line_2=seller.address_line_2,
        tax_id=normalize_nip(seller.nip),
        gln=seller.gln,
        vat_prefix=seller.vat_prefix,
        eori_number=seller.eori_number,
        email=seller.email,
        phone=seller.phone,
    )


def _add_buyer(builder: FA3InvoiceBuilder, buyer: Party) -> None:
    builder.buyer(
        name=buyer.name,
        country_code=buyer.country_code,
        address_line_1=buyer.address_line_1,
        address_line_2=buyer.address_line_2,
        tax_id=(
            normalize_nip(buyer.identifier_value or "") if buyer.identifier_type == "Nip" else None
        ),
        eu_vat_id=buyer.identifier_value if buyer.identifier_type == "VatUe" else None,
        other_id=buyer.identifier_value if buyer.identifier_type == "Other" else None,
        gln=buyer.gln,
        eori_number=buyer.eori_number,
        customer_number=buyer.customer_number,
        buyer_id=buyer.buyer_id,
        jst_subordinate_unit=buyer.jst_subordinate_unit,
        vat_group_member=buyer.vat_group_member,
        email=buyer.email,
        phone=buyer.phone,
    )


def _patch_primary_party_overrides(spec: Faktura, draft: InvoiceDraft) -> None:
    assert draft.seller is not None
    assert draft.buyer is not None

    seller_correspondence = _seller_correspondence_address_to_spec(draft.seller)
    if seller_correspondence is not None:
        spec.podmiot1.adres_koresp = seller_correspondence
    if draft.seller.taxpayer_status is not None:
        spec.podmiot1.status_info_podatnika = SELLER_TAXPAYER_STATUS_MAP[
            draft.seller.taxpayer_status
        ]

    buyer_correspondence = _party_correspondence_address_to_spec(draft.buyer)
    if buyer_correspondence is not None:
        spec.podmiot2.adres_koresp = buyer_correspondence
    if draft.buyer.identifier_type == "Other":
        assert draft.buyer.identity_country_code is not None
        spec.podmiot2.dane_identyfikacyjne.kod_kraju = _fa3_country_code(
            draft.buyer.identity_country_code
        )


def _patch_advance_order_total(spec: Faktura, draft: InvoiceDraft) -> None:
    if draft.advance_order_total is None:
        return
    assert spec.fa.zamowienie is not None
    spec.fa.zamowienie.wartosc_zamowienia = format(money(draft.advance_order_total), "f")


def _patch_settlement_adjustments(spec: Faktura, draft: InvoiceDraft) -> None:
    if draft.settlement is None:
        return
    if spec.fa.rozliczenie is not None:
        return
    spec.fa.rozliczenie = _settlement_adjustments_to_spec(draft)


def _settlement_adjustments_to_spec(draft: InvoiceDraft) -> FakturaFaRozliczenie:
    settlement = draft.settlement
    settlement_charges = settlement.charges if settlement is not None else []
    settlement_deductions = settlement.deductions if settlement is not None else []

    charges = []
    charges_total = Decimal("0.00")
    for charge in settlement_charges:
        assert charge.amount is not None
        assert charge.reason is not None
        charge_amount = money(charge.amount)
        charges_total += charge_amount
        charges.append(
            FakturaFaRozliczenieObciazenia(
                kwota=format(charge_amount, "f"),
                powod=charge.reason,
            )
        )

    deductions = []
    deductions_total = Decimal("0.00")
    for deduction in settlement_deductions:
        assert deduction.amount is not None
        assert deduction.reason is not None
        deduction_amount = money(deduction.amount)
        deductions_total += deduction_amount
        deductions.append(
            FakturaFaRozliczenieOdliczenia(
                kwota=format(deduction_amount, "f"),
                powod=deduction.reason,
            )
        )
    for reference in draft.advance_invoice_references:
        if reference.deduction_amount is None:
            continue
        assert reference.deduction_reason is not None
        deduction_amount = money(reference.deduction_amount)
        deductions_total += deduction_amount
        deductions.append(
            FakturaFaRozliczenieOdliczenia(
                kwota=format(deduction_amount, "f"),
                powod=reference.deduction_reason,
            )
        )

    balance = money(
        _draft_gross_total(draft)
        + money(charges_total)
        - money(deductions_total)
    )
    amount_due = (
        money(settlement.amount_due)
        if settlement is not None and settlement.amount_due is not None
        else balance
        if balance >= Decimal("0.00")
        else None
    )
    amount_to_settle = (
        money(settlement.amount_to_settle)
        if settlement is not None and settlement.amount_to_settle is not None
        else -balance
        if balance < Decimal("0.00")
        else None
    )

    return FakturaFaRozliczenie(
        obciazenia=charges,
        suma_obciazen=format(charges_total, "f") if charges else None,
        odliczenia=deductions,
        suma_odliczen=format(deductions_total, "f") if deductions else None,
        do_zaplaty=format(amount_due, "f") if amount_due is not None else None,
        do_rozliczenia=format(amount_to_settle, "f")
        if amount_to_settle is not None
        else None,
    )


def _patch_rowless_advance_correction(spec: Faktura, draft: InvoiceDraft) -> None:
    if not _is_rowless_advance_correction(draft):
        return
    spec.fa.rodzaj_faktury = TrodzajFaktury.KOR_ZAL
    spec.fa.zaliczka_czesciowa = [
        _advance_payment_to_spec(payment)
        for payment in draft.advance_payments
    ]
    if draft.advance_amount_before_correction is not None:
        spec.fa.p_15_zk = format(money(draft.advance_amount_before_correction), "f")
    if draft.advance_currency_exchange_rate_before_correction is not None:
        spec.fa.kurs_waluty_zk = format(
            draft.advance_currency_exchange_rate_before_correction,
            "f",
        )


def _advance_payment_to_spec(
    payment: AdvancePaymentReceived,
) -> FakturaFaZaliczkaCzesciowa:
    assert payment.payment_date is not None
    assert payment.amount is not None
    return FakturaFaZaliczkaCzesciowa(
        p_6_z=payment.payment_date.isoformat(),
        p_15_z=format(money(payment.amount), "f"),
        kurs_waluty_zw=format(payment.currency_exchange_rate, "f")
        if payment.currency_exchange_rate is not None
        else None,
    )


def _patch_rowless_final_correction(spec: Faktura, draft: InvoiceDraft) -> None:
    if not _is_rowless_final_correction(draft):
        return
    spec.fa.rodzaj_faktury = TrodzajFaktury.KOR_ROZ
    spec.fa.faktura_zaliczkowa = [
        _advance_invoice_reference_to_spec(reference)
        for reference in draft.advance_invoice_references
    ]
    if draft.advance_amount_before_correction is not None:
        spec.fa.p_15_zk = format(money(draft.advance_amount_before_correction), "f")
    if draft.advance_currency_exchange_rate_before_correction is not None:
        spec.fa.kurs_waluty_zk = format(
            draft.advance_currency_exchange_rate_before_correction,
            "f",
        )
    if draft.settlement is not None or any(
        reference.deduction_amount is not None
        for reference in draft.advance_invoice_references
    ):
        spec.fa.rozliczenie = _settlement_adjustments_to_spec(draft)


def _advance_invoice_reference_to_spec(
    reference: AdvanceInvoiceReference,
) -> FakturaFaFakturaZaliczkowa:
    return FakturaFaFakturaZaliczkowa(
        nr_kse_fzn=Twybor1.VALUE_1 if reference.outside_ksef else None,
        nr_fa_zaliczkowej=reference.invoice_number,
        nr_kse_ffa_zaliczkowej=reference.ksef_id,
    )


def _seller_correspondence_address_to_spec(
    party: Party,
) -> FakturaPodmiot1AdresKoresp | None:
    address = _party_correspondence_address_to_spec(party)
    if address is None:
        return None
    return FakturaPodmiot1AdresKoresp(
        kod_kraju=address.kod_kraju,
        adres_l1=address.adres_l1,
        adres_l2=address.adres_l2,
        gln=address.gln,
    )


def _party_correspondence_address_to_spec(party: Party) -> Any | None:
    if party.correspondence_address_line_1 is None:
        return None
    assert party.correspondence_country_code is not None
    return address_to_spec(
        InvoiceAddress(
            country_code=party.correspondence_country_code,
            address_line_1=party.correspondence_address_line_1,
            address_line_2=party.correspondence_address_line_2,
            gln=party.correspondence_gln,
        )
    )


def _fa3_country_code(value: str) -> TkodKraju:
    try:
        return TkodKraju[value.upper()]
    except KeyError:
        raise ValueError(f"Unsupported FA(3) country code: {value}") from None


def _add_third_parties(builder: FA3InvoiceBuilder, draft: InvoiceDraft) -> None:
    for third_party in draft.third_parties:
        _add_third_party(builder, third_party)


def _add_third_party(builder: FA3InvoiceBuilder, third_party: ThirdParty) -> None:
    assert third_party.name is not None
    builder.third_party(
        name=third_party.name,
        tax_id=(
            normalize_nip(third_party.identifier_value or "")
            if third_party.identifier_type == "Nip"
            else None
        ),
        internal_id=(
            third_party.identifier_value if third_party.identifier_type == "Internal" else None
        ),
        eu_vat_id=third_party.identifier_value
        if third_party.identifier_type == "VatUe"
        else None,
        identity_country_code=third_party.identity_country_code
        if third_party.identifier_type == "Other"
        else None,
        other_id=third_party.identifier_value if third_party.identifier_type == "Other" else None,
        no_id=third_party.identifier_type == "None",
        address_country_code=third_party.address_country_code,
        address_line_1=third_party.address_line_1,
        address_line_2=third_party.address_line_2,
        gln=third_party.gln,
        correspondence_country_code=third_party.correspondence_country_code,
        correspondence_address_line_1=third_party.correspondence_address_line_1,
        correspondence_address_line_2=third_party.correspondence_address_line_2,
        correspondence_gln=third_party.correspondence_gln,
        contacts=_third_party_contact_tuples(third_party),
        role=third_party.role,
        other_role=third_party.other_role,
        role_description=third_party.role_description,
        share_percentage=third_party.share_percentage,
        customer_number=third_party.customer_number,
        eori_number=third_party.eori_number,
        buyer_id=third_party.buyer_id,
    )


def _third_party_contact_tuples(
    third_party: ThirdParty,
) -> list[ContactInfoTuple] | None:
    if not third_party.contacts:
        return None
    if len(third_party.contacts) > 3:
        raise ValueError("FA(3) Podmiot3 supports at most 3 contacts.")
    return [
        ContactInfoTuple(
            email=cast(str, contact.email),
            phone=cast(str, contact.phone),
        )
        for contact in third_party.contacts
    ]


def _authorized_subject_to_spec(subject: AuthorizedSubject) -> FakturaPodmiotUpowazniony:
    assert subject.name is not None
    assert subject.nip is not None
    assert subject.country_code is not None
    assert subject.address_line_1 is not None
    assert subject.role is not None

    correspondence_address = None
    if subject.correspondence_address_line_1 is not None:
        assert subject.correspondence_country_code is not None
        correspondence_address = address_to_spec(
            InvoiceAddress(
                country_code=subject.correspondence_country_code,
                address_line_1=subject.correspondence_address_line_1,
                address_line_2=subject.correspondence_address_line_2,
                gln=subject.correspondence_gln,
            )
        )

    return FakturaPodmiotUpowazniony(
        nr_eori=subject.eori_number,
        dane_identyfikacyjne=Tpodmiot1(
            nip=normalize_nip(subject.nip),
            nazwa=subject.name,
        ),
        adres=address_to_spec(
            InvoiceAddress(
                country_code=subject.country_code,
                address_line_1=subject.address_line_1,
                address_line_2=subject.address_line_2,
                gln=subject.gln,
            )
        ),
        adres_koresp=correspondence_address,
        dane_kontaktowe=_authorized_subject_contacts_to_spec(subject),
        rola_pu=AUTHORIZED_SUBJECT_ROLE_MAP[subject.role],
    )


def _authorized_subject_contacts_to_spec(
    subject: AuthorizedSubject,
) -> list[FakturaPodmiotUpowaznionyDaneKontaktowe]:
    contacts: list[FakturaPodmiotUpowaznionyDaneKontaktowe] = []
    if subject.email is not None or subject.phone is not None:
        contacts.append(
            FakturaPodmiotUpowaznionyDaneKontaktowe(
                email_pu=subject.email,
                telefon_pu=subject.phone,
            )
        )
    contacts.extend(
        FakturaPodmiotUpowaznionyDaneKontaktowe(
            email_pu=contact.email,
            telefon_pu=contact.phone,
        )
        for contact in subject.contacts
    )
    if len(contacts) > 3:
        raise ValueError("FA(3) PodmiotUpowazniony supports at most 3 contacts.")
    return contacts


def _add_attachment(builder: FA3InvoiceBuilder, draft: InvoiceDraft) -> None:
    if draft.attachment is None:
        return
    attachment = builder.attachment()
    for data_block in draft.attachment.data_blocks:
        block = attachment.build_data_block()
        if data_block.header is not None:
            block.set_header(data_block.header)
        for key, value in data_block.metadata.items():
            block.add_meta_data(key, value)
        for paragraph in data_block.paragraphs:
            block.add_paragraph(paragraph)
        for data_table in data_block.tables:
            table = block.build_table()
            if data_table.description is not None:
                table.set_description(data_table.description)
            for key, value in data_table.metadata.items():
                table.add_meta_data(key, value)
            table.set_columns(
                formats=data_table.column_types,
                names=data_table.column_names,
            )
            for row in data_table.rows:
                table.add_row(row)
            if data_table.summary is not None:
                table.set_summary(data_table.summary)
            table.done()
        block.done()
    attachment.done()


def _add_footer(builder: FA3InvoiceBuilder, draft: InvoiceDraft) -> None:
    if draft.footer is None:
        return
    footer = builder.footer()
    for information in draft.footer.additional_informations:
        footer.add_information(information)
    for registry in draft.footer.registries:
        footer.add_registry(
            full_name=registry.full_name,
            krs=registry.krs,
            regon=registry.regon,
            bdo=registry.bdo,
        )
    footer.done()


def _add_line(rows: RowsBuilder, line: InvoiceLine) -> None:
    assert line.name is not None
    assert line.quantity is not None
    assert line.unit is not None
    if line.unit_net_price is None and line.unit_price_gross is None:
        rows.add_line_model(
            InvoiceRow(
                name=line.name,
                quantity=line.quantity,
                unit_of_measure=line.unit,
                vat_rate=_line_vat_rate(line),
                vat_classification=_line_vat_classification(line),
                sale_category=_line_sale_category(line),
                discount_amount=line.discount,
                tax_regime=TaxRegime(line.tax_regime),
                net_amount=line.net_amount,
                vat_amount=line.vat_amount,
                gross_amount=line.gross_amount,
                vat_rate_xii=line.vat_rate_xii,
                annex_15_marker=line.annex_15_marker,
                gtu_code=cast(GtuCode | None, line.gtu_code),
                procedure=line.procedure,
                supply_date=line.supply_date,
                excise_amount=line.excise_amount,
                currency_exchange_rate=line.currency_exchange_rate,
                unique_id=line.unique_id,
                sku=line.sku,
                gtin=line.gtin,
                pkwiu=line.pkwiu,
                cn=line.cn,
                pkob=line.pkob,
                before_correction=line.before_correction,
            )
        )
        return
    rows.add_line(
        name=line.name,
        quantity=line.quantity,
        unit_price_net=line.unit_net_price,
        unit_price_gross=line.unit_price_gross,
        net_amount=line.net_amount,
        vat_amount=line.vat_amount,
        gross_amount=line.gross_amount,
        vat_rate=_line_vat_rate(line),
        vat_classification=_line_vat_classification(line),
        sale_category=line.sale_category,
        unit_of_measure=line.unit,
        discount_amount=line.discount,
        tax_regime=line.tax_regime,
        vat_rate_xii=line.vat_rate_xii,
        annex_15_marker=line.annex_15_marker,
        gtu_code=cast(GtuCode | None, line.gtu_code),
        procedure=line.procedure,
        supply_date=line.supply_date,
        excise_amount=line.excise_amount,
        currency_exchange_rate=line.currency_exchange_rate,
        unique_id=line.unique_id,
        sku=line.sku,
        gtin=line.gtin,
        pkwiu=line.pkwiu,
        cn=line.cn,
        pkob=line.pkob,
        before_correction=line.before_correction,
    )


def _add_order_line(order: OrderBuilder, line: InvoiceLine) -> None:
    assert line.name is not None
    assert line.quantity is not None
    assert line.unit is not None
    if (
        line.unit_net_price is None
        or line.net_amount is not None
        or line.vat_amount is not None
        or line.gross_amount is not None
    ):
        order.add_line_model(
            InvoiceOrderLine(
                gross_amount=money(line.net_total() + line.vat_total()),
                vat_rate=_line_vat_rate(line),
                vat_classification=_line_vat_classification(line),
                sale_category=_line_sale_category(line),
                name=line.name,
                quantity=line.quantity,
                unit_of_measure=line.unit,
                unit_price_net=line.unit_net_price,
                net_amount=line.net_amount,
                vat_amount=line.vat_amount,
                tax_regime=TaxRegime(line.tax_regime),
                vat_rate_xii=line.vat_rate_xii,
                annex_15_marker=line.annex_15_marker,
                gtu_code=line.gtu_code,
                procedure=line.procedure,
                excise_amount=line.excise_amount,
                unique_id=line.unique_id,
                sku=line.sku,
                gtin=line.gtin,
                pkwiu=line.pkwiu,
                cn=line.cn,
                pkob=line.pkob,
                before_correction=line.before_correction,
            )
        )
        return
    assert line.unit_net_price is not None
    order.add_line(
        gross_amount=money(line.net_total() + line.vat_total()),
        vat_rate=_line_vat_rate(line),
        vat_classification=_line_vat_classification(line),
        sale_category=line.sale_category,
        name=line.name,
        quantity=line.quantity,
        unit_of_measure=line.unit,
        unit_price_net=_order_unit_net_price(line),
        tax_regime=line.tax_regime,
        vat_rate_xii=line.vat_rate_xii,
        annex_15_marker=line.annex_15_marker,
        gtu_code=line.gtu_code,
        procedure=line.procedure,
        excise_amount=line.excise_amount,
        unique_id=line.unique_id,
        sku=line.sku,
        gtin=line.gtin,
        pkwiu=line.pkwiu,
        cn=line.cn,
        pkob=line.pkob,
        before_correction=line.before_correction,
    )


def _line_vat_rate(line: InvoiceLine) -> VatRate | None:
    if line.tax_regime in {"margin", "special_xii"}:
        return None
    if line.sale_category is not None:
        rate = LINE_SALE_CATEGORY_RATES[line.sale_category]
        return _vat_rate(rate) if rate is not None else None
    if line.vat_treatment is not None:
        return None
    assert line.vat_rate is not None
    return _vat_rate(line.vat_rate)


def _line_vat_classification(line: InvoiceLine) -> VatClassification | None:
    if line.tax_regime in {"margin", "special_xii"}:
        return None
    if line.sale_category is not None:
        return None
    if line.vat_treatment is None:
        return None
    rate = _vat_treatment_rate(line.vat_treatment)
    return VatClassification.model_validate(
        {"treatment": line.vat_treatment, "rate": rate}
    )


def _line_sale_category(line: InvoiceLine) -> KsefSaleCategory | None:
    if line.sale_category is None:
        return None
    return KsefSaleCategory(line.sale_category)


def _vat_treatment_rate(treatment: LineVatTreatment) -> Decimal | None:
    if treatment in {"zero_domestic", "zero_wdt", "zero_export"}:
        return Decimal("0")
    return None


def _order_unit_net_price(line: InvoiceLine) -> Decimal:
    assert line.quantity is not None
    assert line.unit_net_price is not None
    if line.discount == Decimal("0"):
        return line.unit_net_price
    if line.quantity == Decimal("0"):
        return line.unit_net_price
    return money(line.net_total() / line.quantity)


def _vat_rate(rate: Decimal) -> VatRate:
    normalized = str(rate.normalize())
    if normalized.endswith(".0"):
        normalized = normalized[:-2]
    return VatRate(normalized)


def _payment_method(method: str) -> PaymentMethod:
    allowed: set[PaymentMethod] = {
        "cash",
        "card",
        "voucher",
        "check",
        "credit",
        "bank_transfer",
        "mobile",
    }
    if method not in allowed:
        raise ValueError(f"Unsupported payment method for FA(3) builder: {method}")
    return method


def _serialize_fa3_spec(spec: Faktura) -> str:
    serializer = XmlSerializer(
        config=SerializerConfig(
            pretty_print=False,
            xml_declaration=True,
            encoding="UTF-8",
        )
    )
    return serializer.render(spec, ns_map={None: __NAMESPACE__})


def _require_ready_shape(draft: InvoiceDraft) -> None:
    if draft.invoice_type not in {
        "standard",
        "simplified",
        "advance",
        "final",
        "correction",
        "tax_id_zero_correction",
        "advance_correction",
        "final_correction",
    }:
        raise ValueError(
            "Only standard, advance, final settlement, and correction invoices "
            "can be built in the current FA(3) adapter."
        )
    _require_party_shape(draft)
    _require_vat_exemption_shape(draft)
    _require_line_amount_shape(draft)
    _require_line_sale_category_shape(draft)
    _require_line_procedure_shape(draft)
    _require_line_details_shape(draft)
    _require_line_currency_exchange_rate_shape(draft)
    _require_line_tax_regime_shape(draft)
    _require_margin_shape(draft)
    _require_common_body_metadata_shape(draft)
    _require_advance_order_total_shape(draft)
    _require_payment_shape(draft)
    _require_settlement_adjustment_shape(draft)
    _require_advance_correction_metadata_shape(draft)
    _require_correction_metadata_shape(draft)
    _require_transaction_conditions_shape(draft)
    _require_new_transport_supply_shape(draft)
    _require_footer_shape(draft)
    if draft.invoice_type in {"advance", "advance_correction"}:
        if not draft.advance_payments:
            raise ValueError("Advance invoices require at least one received advance payment.")
        for payment in draft.advance_payments:
            if payment.payment_date is None or payment.amount is None:
                raise ValueError("Advance payment date and amount are required.")
            if draft.currency.upper() != "PLN":
                if payment.currency_exchange_rate is None:
                    raise ValueError(
                        "Foreign-currency advance payments require currency_exchange_rate."
                    )
                if payment.currency_exchange_rate <= 0:
                    raise ValueError("Advance payment currency_exchange_rate must be positive.")
    if draft.invoice_type in {"final", "final_correction"} and not draft.advance_invoice_references:
        raise ValueError("Final settlement invoices require an advance invoice reference.")
    if draft.invoice_type in {
        "correction",
        "tax_id_zero_correction",
        "advance_correction",
        "final_correction",
    }:
        if not draft.correction_reason:
            raise ValueError("Correction invoices require a correction reason.")
        if not draft.corrected_invoice_references:
            raise ValueError("Correction invoices require a corrected invoice reference.")
        for reference in draft.corrected_invoice_references:
            if reference.issue_date is None or reference.invoice_number is None:
                raise ValueError("Corrected invoice issue date and number are required.")
        if draft.corrected_seller is not None:
            if draft.corrected_seller.name is None:
                raise ValueError("Corrected seller name is required.")
            if draft.corrected_seller.nip is None:
                raise ValueError("Corrected seller NIP is required.")
            if draft.corrected_seller.country_code is None:
                raise ValueError("Corrected seller country_code is required.")
            if draft.corrected_seller.address_line_1 is None:
                raise ValueError("Corrected seller address_line_1 is required.")
        for buyer in draft.corrected_buyers:
            if buyer.name is None:
                raise ValueError("Corrected buyer name is required.")
            if buyer.identifier_type is None:
                raise ValueError("Corrected buyer identifier_type is required.")
            if buyer.identifier_type != "None" and not buyer.identifier_value:
                raise ValueError("Corrected buyer identifier_value is required.")
            if buyer.identifier_type == "Other" and not buyer.identity_country_code:
                raise ValueError("Corrected buyer identity_country_code is required.")
        if draft.invoice_type == "tax_id_zero_correction":
            _require_tax_id_zero_correction_shape(draft)
        else:
            _require_no_corrected_party_tax_id_change(draft)
    for third_party in draft.third_parties:
        if third_party.name is None:
            raise ValueError("Third-party name is required.")
        if third_party.identifier_type is None:
            raise ValueError("Third-party identifier_type is required.")
        if third_party.identifier_type != "None" and not third_party.identifier_value:
            raise ValueError("Third-party identifier_value is required.")
        if (
            third_party.identifier_type == "Nip"
            and third_party.identifier_value is not None
            and not is_valid_fa3_nip(third_party.identifier_value)
        ):
            raise ValueError("Third-party Nip identifier_value must match FA(3) NIP shape.")
        if (
            third_party.identifier_type == "Internal"
            and third_party.identifier_value is not None
            and not is_valid_fa3_internal_id(third_party.identifier_value)
        ):
            raise ValueError(
                "Third-party Internal identifier_value must match FA(3) IDWew pattern "
                "NIP-00000."
            )
        if (
            third_party.identifier_type == "VatUe"
            and third_party.identifier_value is not None
            and not is_valid_fa3_eu_vat_id(third_party.identifier_value)
        ):
            raise ValueError(
                "Third-party VatUe identifier_value must match FA(3) EU VAT shape."
            )
        if third_party.identifier_type == "None" and third_party.identifier_value:
            raise ValueError(
                "Third-party identifier_value must be empty when identifier_type is None."
            )
        if third_party.identifier_type == "None" and third_party.identity_country_code:
            raise ValueError(
                "Third-party identity_country_code must be empty when identifier_type is None."
            )
        if third_party.identifier_type == "Other" and not third_party.identity_country_code:
            raise ValueError("Third-party identity_country_code is required for other_id.")
        if (
            third_party.identifier_type == "Other"
            and third_party.identity_country_code is not None
            and not is_valid_fa3_country_code(third_party.identity_country_code)
        ):
            raise ValueError(
                "Third-party Other identity_country_code must be a valid FA(3) country code."
            )
        if (
            third_party.identifier_type == "Other"
            and third_party.identifier_value is not None
            and not is_valid_fa3_other_id(third_party.identifier_value)
        ):
            raise ValueError(
                "Third-party Other identifier_value must be 1 to 50 characters."
            )
        if third_party.address_line_1 and not third_party.address_country_code:
            raise ValueError("Third-party address_country_code is required.")
        if (
            third_party.address_country_code or third_party.address_line_2 or third_party.gln
        ) and not third_party.address_line_1:
            raise ValueError("Third-party address_line_1 is required.")
        if (
            third_party.correspondence_address_line_1
            and not third_party.correspondence_country_code
        ):
            raise ValueError("Third-party correspondence_country_code is required.")
        if (
            third_party.correspondence_country_code
            or third_party.correspondence_address_line_2
            or third_party.correspondence_gln
        ) and not third_party.correspondence_address_line_1:
            raise ValueError("Third-party correspondence_address_line_1 is required.")
        for contact in third_party.contacts:
            if contact.email is None and contact.phone is None:
                raise ValueError("Third-party contact requires email or phone.")
        if not third_party.role and not third_party.other_role:
            raise ValueError("Third-party role is required.")
        if third_party.other_role and not third_party.role_description:
            raise ValueError("Third-party role_description is required for custom roles.")
        if third_party.role and third_party.other_role:
            raise ValueError("Use either third-party role or other_role=true, not both.")
        if (
            third_party.share_percentage is not None
            and third_party.role != "additional_buyer"
        ):
            raise ValueError(
                "Third-party share_percentage is supported only for additional_buyer."
            )
    _require_public_buyer_marker_third_parties(draft)
    if draft.authorized_subject is not None:
        subject = draft.authorized_subject
        if subject.name is None:
            raise ValueError("Authorized-subject name is required.")
        if subject.nip is None:
            raise ValueError("Authorized-subject NIP is required.")
        if subject.country_code is None:
            raise ValueError("Authorized-subject country_code is required.")
        if subject.address_line_1 is None:
            raise ValueError("Authorized-subject address_line_1 is required.")
        if subject.role is None:
            raise ValueError("Authorized-subject role is required.")
        if (
            subject.correspondence_address_line_1
            and not subject.correspondence_country_code
        ):
            raise ValueError("Authorized-subject correspondence_country_code is required.")
        if (
            subject.correspondence_country_code
            or subject.correspondence_address_line_2
            or subject.correspondence_gln
        ) and not subject.correspondence_address_line_1:
            raise ValueError("Authorized-subject correspondence_address_line_1 is required.")
        if subject.email is not None and ("@" not in subject.email or len(subject.email) < 3):
            raise ValueError("Authorized-subject email must be a valid email address.")
        if subject.phone is not None and not (1 <= len(subject.phone) <= 16):
            raise ValueError("Authorized-subject phone must be 1 to 16 characters long.")
    if draft.attachment is not None:
        if not draft.attachment.data_blocks:
            raise ValueError("Attachment requires at least one data block.")
        for data_block in draft.attachment.data_blocks:
            if not data_block.metadata:
                raise ValueError("Attachment data blocks require metadata.")
            if not data_block.paragraphs and not data_block.tables:
                raise ValueError("Attachment data blocks require paragraphs or tables.")
            for data_table in data_block.tables:
                if not data_table.column_types:
                    raise ValueError("Attachment tables require column types.")
                if data_table.column_names is not None and len(
                    data_table.column_names
                ) != len(data_table.column_types):
                    raise ValueError("Attachment table column_names must match column types.")
                if not data_table.rows:
                    raise ValueError("Attachment tables require rows.")
                if data_table.summary is not None and len(data_table.summary) != len(
                    data_table.column_types
                ):
                    raise ValueError("Attachment table summary must match column types.")
                for row in data_table.rows:
                    if len(row) != len(data_table.column_types):
                        raise ValueError(
                            "Attachment table rows must have exactly one cell per column type."
                        )
                    for value, column_type in zip(row, data_table.column_types, strict=True):
                        if column_type not in {"decimal", "integer"}:
                            continue
                        if value in {"", "-"}:
                            if data_table.summary is None:
                                raise ValueError(
                                    "Blank numeric attachment table cells require a summary."
                                )
                            continue
                        try:
                            parsed = Decimal(value)
                        except InvalidOperation as exc:
                            raise ValueError(
                                "Numeric attachment table cells must parse as decimals."
                            ) from exc
                        if column_type == "integer" and parsed != parsed.to_integral_value():
                            raise ValueError(
                                "Integer attachment table cells must be whole numbers."
                            )
    if draft.currency.upper() != "PLN" and (
        draft.exchange_rate is None
        or draft.exchange_rate.rate is None
        or not draft.exchange_rate.source
        or draft.exchange_rate.effective_date is None
        or not draft.exchange_rate.confirmed_basis
    ):
        raise ValueError("Foreign-currency invoices require a confirmed exchange-rate basis.")


def _require_public_buyer_marker_third_parties(draft: InvoiceDraft) -> None:
    assert draft.buyer is not None
    for buyer_marker, required_role in PUBLIC_BUYER_MARKER_THIRD_PARTY_ROLES:
        if not getattr(draft.buyer, buyer_marker):
            continue
        if not _has_public_buyer_marker_third_party(draft, required_role):
            raise ValueError(
                f"Buyer {buyer_marker} requires a Podmiot3 third party with role "
                f"{required_role} and Nip or Internal identifier."
            )


def _has_public_buyer_marker_third_party(
    draft: InvoiceDraft,
    required_role: str,
) -> bool:
    return any(
        third_party.role == required_role
        and third_party.identifier_type in PUBLIC_BUYER_MARKER_IDENTIFIER_TYPES
        for third_party in draft.third_parties
    )


def _require_party_shape(draft: InvoiceDraft) -> None:
    if draft.seller is None:
        raise ValueError("Seller is required.")
    if draft.buyer is None:
        raise ValueError("Buyer is required.")
    _require_seller_shape(draft.seller)
    _require_buyer_shape(draft)


def _require_seller_shape(seller: Party) -> None:
    if seller.name is None:
        raise ValueError("Seller name is required.")
    if seller.nip is None:
        raise ValueError("Seller NIP is required.")
    if not is_valid_fa3_nip(seller.nip):
        raise ValueError("Seller NIP must match the FA(3) NIP shape.")
    if seller.identity_country_code:
        raise ValueError("seller.identity_country_code is not used for FA(3) Podmiot1.")
    if seller.country_code is None:
        raise ValueError("Seller country_code is required.")
    if not is_valid_fa3_country_code(seller.country_code):
        raise ValueError("Seller country_code must be a valid FA(3) country code.")
    if seller.address_line_1 is None:
        raise ValueError("Seller address_line_1 is required.")
    if seller.address_line_2 is None:
        raise ValueError("Seller address_line_2 is required.")
    _require_party_correspondence_shape("Seller", seller)


def _require_buyer_shape(draft: InvoiceDraft) -> None:
    assert draft.buyer is not None
    buyer = draft.buyer
    if buyer.identifier_type is None:
        raise ValueError("Buyer identifier_type is required.")
    if buyer.identifier_type != "None" and not buyer.identifier_value:
        raise ValueError("Buyer identifier_value is required.")
    if buyer.taxpayer_status is not None:
        raise ValueError("buyer.taxpayer_status is supported only for FA(3) Podmiot1.")
    if buyer.country_code is not None and not is_valid_fa3_country_code(buyer.country_code):
        raise ValueError("Buyer country_code must be a valid FA(3) country code.")
    if (
        buyer.identifier_type == "Nip"
        and buyer.identifier_value is not None
        and not is_valid_fa3_nip(buyer.identifier_value)
    ):
        raise ValueError("Buyer identifier_value must match the FA(3) NIP shape.")
    if (
        buyer.identifier_type == "VatUe"
        and buyer.identifier_value is not None
        and not is_valid_fa3_eu_vat_id(buyer.identifier_value)
    ):
        raise ValueError("Buyer identifier_value must match the FA(3) EU VAT shape.")
    if buyer.identifier_type == "Other":
        if buyer.identity_country_code is None:
            raise ValueError("Buyer identity_country_code is required for other_id.")
        if not is_valid_fa3_country_code(buyer.identity_country_code):
            raise ValueError("Buyer identity_country_code must be a valid FA(3) country code.")
        if buyer.identifier_value is not None and not is_valid_fa3_other_id(
            buyer.identifier_value
        ):
            raise ValueError(
                "Buyer identifier_value must be 1 to 50 characters for other_id."
            )
        if buyer.address_line_1 is None:
            raise ValueError("Buyer address_line_1 is required for other_id.")
    elif buyer.identity_country_code:
        raise ValueError(
            "Buyer identity_country_code is supported only when identifier_type is Other."
        )
    _require_party_correspondence_shape("Buyer", buyer)
    if draft.invoice_type == "simplified":
        return
    if buyer.name is None:
        raise ValueError("Buyer name is required.")
    if buyer.country_code is None:
        raise ValueError("Buyer country_code is required.")
    if buyer.address_line_1 is None:
        raise ValueError("Buyer address_line_1 is required.")
    if buyer.address_line_2 is None:
        raise ValueError("Buyer address_line_2 is required.")


def _require_party_correspondence_shape(label: str, party: Party) -> None:
    if party.correspondence_address_line_1 and not party.correspondence_country_code:
        raise ValueError(f"{label} correspondence_country_code is required.")
    if (
        party.correspondence_country_code
        or party.correspondence_address_line_2
        or party.correspondence_gln
    ) and not party.correspondence_address_line_1:
        raise ValueError(f"{label} correspondence_address_line_1 is required.")
    if (
        party.correspondence_country_code is not None
        and not is_valid_fa3_country_code(party.correspondence_country_code)
    ):
        raise ValueError(
            f"{label} correspondence_country_code must be a valid FA(3) country code."
        )


def _require_vat_exemption_shape(draft: InvoiceDraft) -> None:
    has_exempt_line = any(
        line.vat_treatment == "exempt" or line.sale_category == "exempt"
        for line in draft.lines
    )
    if not has_exempt_line:
        if draft.vat_exemption is not None:
            raise ValueError("VAT exemption legal basis requires an exempt VAT line.")
        return
    if draft.vat_exemption is None:
        raise ValueError("VAT exemption legal basis is required for exempt VAT lines.")

    basis_values = _vat_exemption_basis_values(draft.vat_exemption)
    if not basis_values:
        raise ValueError("VAT exemption legal basis is required for exempt VAT lines.")
    if len(basis_values) > 1:
        raise ValueError("Provide exactly one VAT exemption legal basis.")
    if len(basis_values[0][1]) > 256:
        raise ValueError("VAT exemption legal basis must be 1 to 256 characters long.")


def _require_line_sale_category_shape(draft: InvoiceDraft) -> None:
    for line in draft.lines:
        if line.sale_category is None:
            continue
        expected_rate = LINE_SALE_CATEGORY_RATES[line.sale_category]
        if expected_rate is None:
            if line.vat_rate is not None:
                raise ValueError(
                    f"sale_category '{line.sale_category}' must not include a "
                    "numeric VAT rate."
                )
        elif line.vat_rate is not None and line.vat_rate != expected_rate:
            raise ValueError(
                f"sale_category '{line.sale_category}' requires vat_rate={expected_rate}."
            )

        expected_treatment = LINE_SALE_CATEGORY_TREATMENTS[line.sale_category]
        if line.vat_treatment is not None and line.vat_treatment != expected_treatment:
            raise ValueError(
                f"sale_category '{line.sale_category}' is inconsistent with "
                f"vat_treatment '{line.vat_treatment}'."
            )


def _require_line_procedure_shape(draft: InvoiceDraft) -> None:
    if draft.invoice_type not in {"advance", "advance_correction"}:
        return
    for line in draft.lines:
        if line.procedure in {"I_42", "I_63"}:
            raise ValueError(
                f"Procedure '{line.procedure}' is not supported on advance order rows."
            )


def _require_line_amount_shape(draft: InvoiceDraft) -> None:
    for line in draft.lines:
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
            raise ValueError(
                "Invoice rows require unit_net_price, unit_price_gross, "
                "net_amount, or gross_amount."
            )
        if line.unit_net_price is not None and line.unit_price_gross is not None:
            raise ValueError("unit_net_price and unit_price_gross are mutually exclusive.")
        if line.gross_amount is not None:
            expected_gross = money(line.net_total() + line.vat_total())
            if money(line.gross_amount) != expected_gross:
                raise ValueError(
                    "gross_amount must equal net_amount plus vat_amount "
                    f"({expected_gross})."
                )


def _require_line_details_shape(draft: InvoiceDraft) -> None:
    if draft.invoice_type not in {"advance", "advance_correction"}:
        return
    for line in draft.lines:
        if line.supply_date is not None:
            raise ValueError("supply_date is not supported on advance order rows.")


def _require_line_currency_exchange_rate_shape(draft: InvoiceDraft) -> None:
    for line in draft.lines:
        rate = line.currency_exchange_rate
        if rate is None:
            continue
        if rate <= 0:
            raise ValueError("line currency_exchange_rate must be positive.")
        if draft.currency.upper() == "PLN":
            raise ValueError(
                "line currency_exchange_rate is supported only for non-PLN invoices."
            )
        if draft.invoice_type in {"advance", "advance_correction"}:
            raise ValueError(
                "line currency_exchange_rate is not supported on advance order rows."
            )


def _require_line_tax_regime_shape(draft: InvoiceDraft) -> None:
    for line in draft.lines:
        if line.tax_regime == "special_xii":
            if line.vat_rate_xii is None:
                raise ValueError("vat_rate_xii is required for special_xii lines.")
            if line.vat_rate is not None or line.vat_treatment is not None:
                raise ValueError(
                    "special_xii lines must not include vat_rate or vat_treatment."
                )
            continue
        if line.vat_rate_xii is not None:
            raise ValueError("vat_rate_xii is allowed only for special_xii lines.")
        if line.tax_regime != "taxi_flat_rate":
            continue
        if line.vat_rate != Decimal("4"):
            raise ValueError("taxi_flat_rate lines require vat_rate=4.")
        if line.vat_treatment is not None:
            raise ValueError("taxi_flat_rate lines must not include vat_treatment.")


def _require_common_body_metadata_shape(draft: InvoiceDraft) -> None:
    if draft.billing_period_start is not None:
        if draft.sale_date is None:
            raise ValueError("billing_period_start requires sale_date as period end.")
        if draft.billing_period_start > draft.sale_date:
            raise ValueError("billing_period_start must not be after sale_date.")
    for description in draft.additional_descriptions:
        _require_additional_description_shape(description)


def _require_advance_order_total_shape(draft: InvoiceDraft) -> None:
    if draft.advance_order_total is None:
        return
    if draft.invoice_type not in {"advance", "advance_correction"}:
        raise ValueError(
            "advance_order_total is supported only for advance and "
            "advance_correction invoices."
        )
    if _is_rowless_advance_correction(draft):
        raise ValueError(
            "advance_order_total requires advance order rows and cannot be used "
            "with rowless summary corrections."
        )
    if money(draft.advance_order_total) <= Decimal("0.00"):
        raise ValueError("advance_order_total must be greater than zero.")


def _require_footer_shape(draft: InvoiceDraft) -> None:
    if draft.footer is None:
        return
    if not draft.footer.additional_informations and not draft.footer.registries:
        raise ValueError("Footer must contain information or registry rows.")
    for index, registry in enumerate(draft.footer.registries):
        _require_footer_registry_shape(f"footer.registries.{index}", registry)


def _require_footer_registry_shape(prefix: str, registry: FooterRegistryEntry) -> None:
    if (
        registry.full_name is None
        and registry.krs is None
        and registry.regon is None
        and registry.bdo is None
    ):
        raise ValueError(f"{prefix} must contain at least one registry field.")
    if registry.krs is not None and KRS_PATTERN.fullmatch(registry.krs) is None:
        raise ValueError(f"{prefix}.krs must contain exactly 10 digits.")
    if registry.regon is not None and REGON_PATTERN.fullmatch(registry.regon) is None:
        raise ValueError(f"{prefix}.regon must contain 9 or 14 digits.")
    if registry.bdo is not None and len(registry.bdo) > 9:
        raise ValueError(f"{prefix}.bdo must be at most 9 characters.")


def _require_payment_shape(draft: InvoiceDraft) -> None:
    assert draft.payment is not None
    payment = draft.payment
    if (
        payment.settlement_status != "paid"
        and not payment.method
        and not payment.other_method
    ):
        raise ValueError("payment.method is required.")
    if payment.other_method:
        if payment.method:
            raise ValueError("payment.method must be empty for other payment method.")
        if not payment.description:
            raise ValueError("payment.description is required for other payment method.")
    elif payment.description is not None:
        raise ValueError("payment.description is supported only for other payment method.")
    if (
        payment.settlement_status != "paid"
        and payment.due_date is None
        and not payment.payment_terms
    ):
        raise ValueError("payment.due_date is required.")
    if payment.settlement_status == "paid":
        if payment.payment_date is None:
            raise ValueError("payment.payment_date is required when payment is paid.")
        if payment.partial_payments:
            raise ValueError("Paid invoices must not include partial payments.")
    elif payment.payment_date is not None:
        raise ValueError("payment.payment_date is supported only for paid invoices.")

    if payment.settlement_status in {"partial", "final_partial"}:
        if not payment.partial_payments:
            raise ValueError("Partial payment status requires partial payments.")
    elif payment.partial_payments:
        raise ValueError("Partial payments require partial or final_partial status.")

    partial_total = Decimal("0.00")
    for partial_payment in payment.partial_payments:
        partial_total += _require_partial_payment_shape(partial_payment)

    for term in payment.payment_terms:
        _require_payment_term_shape(term)

    if payment.partial_payments:
        gross_total = _draft_gross_total(draft)
        if payment.settlement_status == "partial" and partial_total >= gross_total:
            raise ValueError("Partial payment total must be below invoice gross total.")
        if (
            payment.settlement_status == "final_partial"
            and partial_total != gross_total
        ):
            raise ValueError("Final partial-payment total must equal invoice gross total.")

    if (payment.discount_terms is None) != (payment.discount_amount is None):
        raise ValueError("payment.discount_terms and payment.discount_amount must match.")
    _require_payment_identifier_shape(payment)
    for account in payment.bank_accounts:
        _require_payment_bank_account_shape(account)
    for account in payment.factor_bank_accounts:
        _require_payment_bank_account_shape(account)


def _require_payment_identifier_shape(payment: Payment) -> None:
    if payment.ipksef is not None and not is_valid_ipksef(payment.ipksef):
        raise ValueError("payment.ipksef must match the FA(3) IPKSeF pattern.")
    link_ipksef = None
    if payment.payment_link is not None:
        link_ipksef = payment_link_ipksef(payment.payment_link)
        if link_ipksef is None:
            raise ValueError(
                "payment.payment_link must contain a valid IPKSeF query parameter."
            )
    if (
        payment.ipksef is not None
        and is_valid_ipksef(payment.ipksef)
        and link_ipksef is not None
        and payment.ipksef != link_ipksef
    ):
        raise ValueError("payment.payment_link IPKSeF must match payment.ipksef.")


def _require_settlement_adjustment_shape(draft: InvoiceDraft) -> None:
    settlement = draft.settlement
    if settlement is None:
        return
    if draft.invoice_type not in SETTLEMENT_ADJUSTMENT_INVOICE_TYPES:
        raise ValueError(
            "settlement adjustments are supported only on standard, simplified, advance, "
            "correction, tax_id_zero_correction, advance_correction, final, and "
            "final_correction invoices."
        )
    if (
        not settlement.charges
        and not settlement.deductions
        and settlement.amount_due is None
        and settlement.amount_to_settle is None
    ):
        raise ValueError("Settlement adjustments are empty.")
    charges_total = _require_settlement_entries_shape(
        "settlement.charges",
        settlement.charges,
    )
    deductions_total = _require_settlement_entries_shape(
        "settlement.deductions",
        settlement.deductions,
    )
    if settlement.amount_due is not None and settlement.amount_due < Decimal("0"):
        raise ValueError("settlement.amount_due must be non-negative.")
    if (
        settlement.amount_to_settle is not None
        and settlement.amount_to_settle < Decimal("0")
    ):
        raise ValueError("settlement.amount_to_settle must be non-negative.")
    if settlement.amount_due is not None and settlement.amount_to_settle is not None:
        raise ValueError("Use settlement.amount_due or amount_to_settle, not both.")
    balance = money(
        _draft_gross_total(draft)
        + charges_total
        - deductions_total
        - _advance_reference_deductions_total(draft)
    )
    if settlement.amount_due is not None:
        expected_due = balance if balance >= Decimal("0.00") else None
        if expected_due is None or money(settlement.amount_due) != expected_due:
            raise ValueError("settlement.amount_due must match the computed balance.")
    if settlement.amount_to_settle is not None:
        expected_to_settle = -balance if balance < Decimal("0.00") else None
        if (
            expected_to_settle is None
            or money(settlement.amount_to_settle) != expected_to_settle
        ):
            raise ValueError(
                "settlement.amount_to_settle must match the computed overpayment."
            )


def _require_settlement_entries_shape(
    prefix: str,
    entries: list[SettlementEntry],
) -> Decimal:
    total = Decimal("0.00")
    for index, entry in enumerate(entries):
        if entry.amount is None:
            raise ValueError(f"{prefix}.{index}.amount is required.")
        if entry.amount < Decimal("0"):
            raise ValueError(f"{prefix}.{index}.amount must be non-negative.")
        if entry.reason is None:
            raise ValueError(f"{prefix}.{index}.reason is required.")
        total += money(entry.amount)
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


def _require_partial_payment_shape(partial_payment: PaymentPartialPayment) -> Decimal:
    if partial_payment.amount is None:
        raise ValueError("Partial payment amount is required.")
    if partial_payment.amount <= Decimal("0"):
        raise ValueError("Partial payment amount must be positive.")
    if partial_payment.payment_date is None:
        raise ValueError("Partial payment date is required.")
    if partial_payment.other_method:
        if partial_payment.method:
            raise ValueError("Partial payment method must be empty for other_method.")
        if not partial_payment.description:
            raise ValueError("Partial payment description is required for other_method.")
    return money(partial_payment.amount)


def _require_payment_bank_account_shape(account: PaymentBankAccount) -> None:
    if not account.account_number:
        raise ValueError("Payment bank account number is required.")


def _require_payment_term_shape(term: PaymentTerm) -> None:
    has_description = (
        term.quantity is not None
        or term.unit is not None
        or term.starting_event is not None
    )
    if term.due_date is None and not has_description:
        raise ValueError("Payment term requires due_date or description.")
    if not has_description:
        return
    if term.quantity is None or term.unit is None or term.starting_event is None:
        raise ValueError("Payment term description requires quantity, unit, and starting_event.")


def _draft_gross_total(draft: InvoiceDraft) -> Decimal:
    if (
        draft.summary_overrides is not None
        and draft.summary_overrides.total_gross is not None
    ):
        return money(draft.summary_overrides.total_gross)
    return money(
        sum(
            (
                (Decimal("-1") if line.before_correction else Decimal("1"))
                * (line.net_total() + line.vat_total())
                for line in draft.lines
            ),
            Decimal("0.00"),
        )
    )


def _require_additional_description_shape(description: AdditionalDescription) -> None:
    if description.key is None:
        raise ValueError("Additional description key is required.")
    if description.value is None:
        raise ValueError("Additional description value is required.")


def _require_correction_metadata_shape(draft: InvoiceDraft) -> None:
    if draft.invoice_type in {
        "correction",
        "tax_id_zero_correction",
        "advance_correction",
        "final_correction",
    }:
        return
    if (
        draft.corrected_invoice_period is not None
        or draft.corrected_invoice_number_override is not None
    ):
        raise ValueError("Correction metadata is supported only on correction invoices.")


def _require_advance_correction_metadata_shape(draft: InvoiceDraft) -> None:
    amount = draft.advance_amount_before_correction
    rate = draft.advance_currency_exchange_rate_before_correction
    if amount is None and rate is None:
        return
    if draft.invoice_type not in {"advance_correction", "final_correction"}:
        raise ValueError(
            "Advance before-correction payment metadata is supported only on "
            "advance_correction or final_correction invoices."
        )
    if amount is None:
        raise ValueError(
            "advance_amount_before_correction is required when "
            "advance_currency_exchange_rate_before_correction is provided."
        )
    if amount <= Decimal("0"):
        raise ValueError("advance_amount_before_correction must be positive.")
    if draft.currency.upper() == "PLN":
        if rate is not None:
            raise ValueError(
                "advance_currency_exchange_rate_before_correction is used only for "
                "non-PLN advance/final corrections."
            )
    elif rate is None:
        raise ValueError(
            "Foreign-currency advance/final corrections with advance_amount_before_correction "
            "require the before-correction exchange rate."
        )


def _require_margin_shape(draft: InvoiceDraft) -> None:
    margin_lines = [line for line in draft.lines if line.tax_regime == "margin"]
    if not margin_lines:
        if draft.margin_procedure is not None:
            raise ValueError(
                "margin_procedure requires at least one line with tax_regime='margin'."
            )
        return
    if draft.margin_procedure is None:
        raise ValueError("margin_procedure is required for margin lines.")
    if any(line.vat_rate is not None or line.vat_treatment is not None for line in margin_lines):
        raise ValueError("Margin lines must not include VAT rate or VAT treatment.")


def _require_transaction_conditions_shape(draft: InvoiceDraft) -> None:
    conditions = draft.transaction_conditions
    if conditions is None:
        return
    if not _has_transaction_condition_value(conditions):
        raise ValueError("Transaction conditions require at least one supported field.")
    if (conditions.contract_exchange_rate is None) != (
        conditions.contract_currency is None
    ):
        raise ValueError(
            "Transaction contract_exchange_rate and contract_currency must be provided together."
        )
    if conditions.contract_currency is not None and not _is_contract_currency_code(
        conditions.contract_currency
    ):
        raise ValueError("Transaction contract_currency must be a 3-letter ISO code.")
    if conditions.contract_currency == "PLN":
        raise ValueError("Transaction contract_currency cannot be PLN.")
    for contract in conditions.contracts:
        if contract.contract_date is None and not contract.contract_number:
            raise ValueError(
                "Transaction contract references require contract_date or contract_number."
            )
    for order in conditions.orders:
        if order.order_date is None and not order.order_number:
            raise ValueError(
                "Transaction order references require order_date or order_number."
            )
    for transport in conditions.transports:
        _require_transaction_transport_shape(transport)


def _require_new_transport_supply_shape(draft: InvoiceDraft) -> None:
    supply = draft.new_transport_supply
    if supply is None:
        return
    if supply.article_42_5_required is None:
        raise ValueError(
            "new_transport_supply.article_42_5_required is required for FA(3) P_42_5."
        )
    if not supply.items:
        raise ValueError("new_transport_supply requires at least one item.")
    for item in supply.items:
        _require_new_transport_item_shape(item)


def _require_new_transport_item_shape(item: NewTransportMeansItem) -> None:
    if item.available_from is None:
        raise ValueError("New transport item available_from is required.")
    if item.row_number is None:
        raise ValueError("New transport item row_number is required.")
    vehicle_kinds = [
        item.land_vehicle_mileage is not None,
        item.vessel_working_hours is not None,
        item.aircraft_working_hours is not None,
    ]
    if sum(vehicle_kinds) != 1:
        raise ValueError(
            "New transport item requires exactly one of land_vehicle_mileage, "
            "vessel_working_hours, or aircraft_working_hours."
        )
    if item.land_vehicle_mileage is None and any(
        value is not None
        for value in (
            item.vin,
            item.body_number,
            item.chassis_number,
            item.frame_number,
            item.land_vehicle_type,
        )
    ):
        raise ValueError(
            "New transport land-vehicle identifiers require land_vehicle_mileage."
        )
    if item.land_vehicle_mileage is not None and (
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
        raise ValueError(
            "New land transport item allows at most one of vin, body_number, "
            "chassis_number, or frame_number."
        )
    if item.vessel_working_hours is None and item.hull_number is not None:
        raise ValueError("New transport hull_number requires vessel_working_hours.")
    if (
        item.aircraft_working_hours is None
        and item.aircraft_serial_number is not None
    ):
        raise ValueError(
            "New transport aircraft_serial_number requires aircraft_working_hours."
        )


def _new_transport_item_to_ksef(
    item: NewTransportMeansItem,
) -> KsefNewTransportMeansItem:
    assert item.available_from is not None
    assert item.row_number is not None
    return KsefNewTransportMeansItem(
        available_from=item.available_from,
        row_number=item.row_number,
        brand=item.brand,
        model=item.model,
        color=item.color,
        registration_number=item.registration_number,
        production_year=item.production_year,
        land_vehicle_mileage=item.land_vehicle_mileage,
        vin=item.vin,
        body_number=item.body_number,
        chassis_number=item.chassis_number,
        frame_number=item.frame_number,
        land_vehicle_type=item.land_vehicle_type,
        vessel_working_hours=item.vessel_working_hours,
        hull_number=item.hull_number,
        aircraft_working_hours=item.aircraft_working_hours,
        aircraft_serial_number=item.aircraft_serial_number,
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


def _require_transaction_transport_shape(transport: TransactionTransportDetails) -> None:
    has_standard_transport = transport.transport_type is not None
    has_other_transport = transport.other_transport
    if has_standard_transport == has_other_transport:
        raise ValueError(
            "Transaction transport requires exactly one of transport_type "
            "or other_transport with description."
        )
    if has_other_transport and not transport.other_transport_description:
        raise ValueError(
            "Transaction transport requires other_transport_description when "
            "other_transport is true."
        )
    if not has_other_transport and transport.other_transport_description:
        raise ValueError(
            "Transaction other_transport_description requires other_transport=true."
        )
    carrier_identity = transport.carrier_identity
    carrier_address = transport.carrier_address
    if carrier_identity is not None and carrier_address is None:
        raise ValueError(
            "Transaction transport carrier_address is required when "
            "carrier_identity is provided."
        )
    if carrier_identity is None and carrier_address is not None:
        raise ValueError(
            "Transaction transport carrier_identity is required when "
            "carrier_address is provided."
        )
    if carrier_identity is not None:
        _require_transaction_carrier_identity_shape(carrier_identity)
    if carrier_address is not None:
        _require_transaction_address_shape(carrier_address)

    has_standard_cargo = transport.cargo_type is not None
    has_other_cargo = transport.other_cargo
    if has_standard_cargo == has_other_cargo:
        raise ValueError(
            "Transaction transport requires exactly one of cargo_type or "
            "other_cargo with description."
        )
    if has_other_cargo and not transport.other_cargo_description:
        raise ValueError(
            "Transaction transport requires other_cargo_description when "
            "other_cargo is true."
        )
    if not has_other_cargo and transport.other_cargo_description:
        raise ValueError(
            "Transaction other_cargo_description requires other_cargo=true."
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
        raise ValueError(
            "Transaction transport_end must not be before transport_start."
        )
    for timestamp in (transport_start, transport_end):
        if timestamp is not None and not _is_transaction_transport_datetime_in_range(
            timestamp
        ):
            raise ValueError(
                "Transaction transport timestamps must emit within FA(3) range "
                "2021-10-01T00:00:00Z to 2050-01-01T23:59:59Z."
            )
    if transport.shipping_from is not None:
        _require_transaction_address_shape(transport.shipping_from)
    for address in transport.shipping_via:
        _require_transaction_address_shape(address)
    if transport.shipping_to is not None:
        _require_transaction_address_shape(transport.shipping_to)


def _is_contract_currency_code(value: str) -> bool:
    return len(value) == 3 and value.isalpha()


def _require_transaction_carrier_identity_shape(
    identity: TransactionCarrierIdentity,
) -> None:
    if identity.identifier_type is None:
        raise ValueError("Transaction transport carrier identifier_type is required.")
    if identity.identifier_type == "None":
        if identity.identifier_value:
            raise ValueError(
                "Transaction transport carrier identifier_value must be empty when "
                "identifier_type is None."
            )
        if identity.identity_country_code:
            raise ValueError(
                "Transaction transport carrier identity_country_code is not used "
                "when identifier_type is None."
            )
        return
    if not identity.identifier_value:
        raise ValueError("Transaction transport carrier identifier_value is required.")
    if identity.identifier_type == "Other":
        if not identity.identity_country_code:
            raise ValueError(
                "Transaction transport carrier identity_country_code is required "
                "when identifier_type is Other."
            )
    elif identity.identity_country_code:
        raise ValueError(
            "Transaction transport carrier identity_country_code is supported only "
            'with identifier_type="Other".'
        )


def _require_transaction_address_shape(address: TransactionAddress) -> None:
    if not address.country_code:
        raise ValueError("Transaction transport address country_code is required.")
    if not address.address_line_1:
        raise ValueError("Transaction transport address address_line_1 is required.")


def _transaction_carrier_identity_to_ksef(
    identity: TransactionCarrierIdentity | None,
) -> KsefTransactionIdentity | None:
    if identity is None:
        return None
    return KsefTransactionIdentity(
        tax_id=normalize_nip(identity.identifier_value or "")
        if identity.identifier_type == "Nip"
        else None,
        eu_vat_id=identity.identifier_value if identity.identifier_type == "VatUe" else None,
        country_code=identity.identity_country_code
        if identity.identifier_type == "Other"
        else None,
        other_id=identity.identifier_value if identity.identifier_type == "Other" else None,
        no_id=identity.identifier_type == "None",
        name=identity.name,
    )


def _transaction_address_to_ksef(
    address: TransactionAddress | None,
) -> KsefTransactionAddress | None:
    if address is None:
        return None
    return _required_transaction_address_to_ksef(address)


def _required_transaction_address_to_ksef(
    address: TransactionAddress,
) -> KsefTransactionAddress:
    assert address.country_code is not None
    assert address.address_line_1 is not None
    return KsefTransactionAddress(
        country_code=address.country_code,
        address_line_1=address.address_line_1,
        address_line_2=address.address_line_2,
        gln=address.gln,
    )


def _is_transaction_transport_datetime_in_range(value: datetime) -> bool:
    emitted_utc = _transaction_transport_datetime_to_utc(value)
    return TRANSACTION_TRANSPORT_MIN_UTC <= emitted_utc <= TRANSACTION_TRANSPORT_MAX_UTC


def _transaction_transport_datetime_to_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        value = value.replace(tzinfo=WARSAW_TIMEZONE)
    return value.astimezone(UTC)


def _vat_exemption_kwargs(exemption: VatExemption) -> dict[str, str | None]:
    values = {
        "legal_basis_act": _stripped_or_none(exemption.legal_basis_act),
        "legal_basis_eu_directive": _stripped_or_none(
            exemption.legal_basis_eu_directive
        ),
        "legal_basis_other": _stripped_or_none(exemption.legal_basis_other),
    }
    return values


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


def _stripped_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _require_no_corrected_party_tax_id_change(draft: InvoiceDraft) -> None:
    if (
        draft.corrected_seller is not None
        and draft.corrected_seller.nip
        and draft.seller is not None
        and draft.seller.nip
        and normalize_nip(draft.corrected_seller.nip) != normalize_nip(draft.seller.nip)
    ):
        raise ValueError(
            "Seller tax-ID corrections require tax_id_zero_correction, not Podmiot1K."
        )

    if draft.buyer is None:
        return
    current_buyer_identity = _current_buyer_identity_key(draft.buyer)
    if current_buyer_identity is None:
        return
    for buyer in draft.corrected_buyers:
        corrected_buyer_identity = _corrected_buyer_identity_key(buyer)
        if corrected_buyer_identity is None:
            continue
        if corrected_buyer_identity != current_buyer_identity:
            raise ValueError(
                "Corrected buyer identifiers in Podmiot2K must match current buyer "
                "identifiers; wrong buyer NIP corrections require tax_id_zero_correction."
            )
        _require_corrected_buyer_linkage(draft, buyer)


def _require_corrected_buyer_linkage(
    draft: InvoiceDraft,
    buyer: CorrectedBuyer,
) -> None:
    if draft.buyer is None or not draft.buyer.buyer_id or not buyer.buyer_id:
        raise ValueError(
            "Corrected buyer data through Podmiot2K requires matching buyer_id "
            "on buyer and corrected_buyers."
        )
    if buyer.buyer_id != draft.buyer.buyer_id:
        raise ValueError(
            "Corrected buyer data through Podmiot2K requires matching buyer_id "
            "on buyer and corrected_buyers."
        )


def _require_tax_id_zero_correction_shape(draft: InvoiceDraft) -> None:
    if not (draft.corrected_seller is not None or draft.corrected_buyers):
        raise ValueError("tax_id_zero_correction requires original corrected-party data.")
    if not _has_tax_id_change_for_zero_correction(draft):
        raise ValueError("tax_id_zero_correction requires an actual seller or buyer tax-ID change.")

    before_lines = [line for line in draft.lines if line.before_correction]
    after_lines = [line for line in draft.lines if not line.before_correction]
    if not before_lines:
        raise ValueError("tax_id_zero_correction requires before-correction rows.")
    if not after_lines:
        raise ValueError("tax_id_zero_correction requires zero after-correction rows.")
    if not any(line.net_total() > Decimal("0.00") for line in before_lines):
        raise ValueError("tax_id_zero_correction requires positive before-correction rows.")
    if any(
        line.net_total() != Decimal("0.00") or line.vat_total() != Decimal("0.00")
        for line in after_lines
    ):
        raise ValueError("tax_id_zero_correction after-correction rows must be zero.")

    gross_total = money(
        sum(
            (
                (Decimal("-1") if line.before_correction else Decimal("1"))
                * (line.net_total() + line.vat_total())
                for line in draft.lines
            ),
            Decimal("0.00"),
        )
    )
    if gross_total >= Decimal("0.00"):
        raise ValueError("tax_id_zero_correction must reduce the corrected invoice gross total.")


def _has_tax_id_change_for_zero_correction(draft: InvoiceDraft) -> bool:
    if (
        draft.corrected_seller is not None
        and draft.corrected_seller.nip
        and draft.seller is not None
        and draft.seller.nip
        and normalize_nip(draft.corrected_seller.nip) != normalize_nip(draft.seller.nip)
    ):
        return True

    current_buyer_nip = _current_buyer_nip(draft)
    if current_buyer_nip is None:
        return False
    return any(
        _corrected_buyer_nip_changed(buyer, current_buyer_nip)
        for buyer in draft.corrected_buyers
    )


def _current_buyer_nip(draft: InvoiceDraft) -> str | None:
    if (
        draft.buyer is not None
        and draft.buyer.identifier_type == "Nip"
        and draft.buyer.identifier_value
    ):
        return normalize_nip(draft.buyer.identifier_value)
    return None


def _corrected_buyer_nip_changed(buyer: CorrectedBuyer, current_buyer_nip: str) -> bool:
    return (
        buyer.identifier_type == "Nip"
        and buyer.identifier_value is not None
        and normalize_nip(buyer.identifier_value) != current_buyer_nip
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
