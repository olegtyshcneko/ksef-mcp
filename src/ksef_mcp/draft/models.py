from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, StringConstraints, field_validator

InvoiceType = Literal[
    "standard",
    "simplified",
    "advance",
    "final",
    "correction",
    "tax_id_zero_correction",
    "advance_correction",
    "final_correction",
]
IdentifierType = Literal["Nip", "VatUe", "Other", "None"]
ThirdPartyIdentifierType = Literal["Nip", "Internal", "VatUe", "Other", "None"]
ThirdPartyRole = Literal[
    "factor",
    "recipient",
    "original_subject",
    "additional_buyer",
    "issuer",
    "payer",
    "jst_issuer",
    "jst_recipient",
    "vat_group_issuer",
    "vat_group_recipient",
    "employee",
]
AuthorizedSubjectRole = Literal[
    "enforcement_authority",
    "court_bailiff",
    "tax_representative",
]
CorrectionEffectType = Literal["original_entry_date", "correction_issue_date", "other_date"]
MarginProcedure = Literal[
    "travel_agency",
    "used_goods",
    "artworks",
    "collectibles_and_antiques",
]
LineVatTreatment = Literal[
    "zero_domestic",
    "zero_wdt",
    "zero_export",
    "exempt",
    "reverse_charge",
    "out_of_scope_outside_territory",
    "out_of_scope_article_100",
]
LineSaleCategory = Literal[
    "rate_23",
    "rate_22",
    "rate_8",
    "rate_7",
    "rate_5",
    "rate_4",
    "rate_3",
    "zero_domestic",
    "zero_wdt",
    "zero_export",
    "exempt",
    "reverse_charge",
    "out_of_scope_outside_territory",
    "out_of_scope_article_100",
]
LineProcedure = Literal[
    "WSTO_EE",
    "IED",
    "TT_D",
    "I_42",
    "I_63",
    "B_SPV",
    "B_SPV_DOSTAWA",
    "B_MPV_PROWIZJA",
]
LineTaxRegime = Literal["standard", "margin", "taxi_flat_rate", "special_xii"]
TransactionTransportType = Literal[
    "sea",
    "rail",
    "road",
    "air",
    "postal",
    "pipeline",
    "inland_waterway",
]
TransactionCargoType = Literal[
    "demijohn",
    "barrel",
    "cylinder",
    "carton",
    "canister",
    "crate",
    "container",
    "basket",
    "punnet",
    "bulk_package",
    "parcel",
    "bundle",
    "pallet",
    "bin",
    "dry_bulk_container",
    "liquid_bulk_container",
    "box",
    "can",
    "chest",
    "bag",
]
AttachmentColumnType = Literal["date", "datetime", "decimal", "integer", "time", "txt"]
PaymentSettlementStatus = Literal["unpaid", "paid", "partial", "final_partial"]
PaymentBankOwnAccountType = Literal[
    "purchased_receivables",
    "factor_collection",
    "internal_treasury",
]
SellerTaxpayerStatus = Literal[
    "liquidation",
    "restructuring",
    "bankruptcy",
    "inherited_enterprise",
]
LINE_SALE_CATEGORY_RATES: dict[LineSaleCategory, Decimal | None] = {
    "rate_23": Decimal("23"),
    "rate_22": Decimal("22"),
    "rate_8": Decimal("8"),
    "rate_7": Decimal("7"),
    "rate_5": Decimal("5"),
    "rate_4": Decimal("4"),
    "rate_3": Decimal("3"),
    "zero_domestic": Decimal("0"),
    "zero_wdt": Decimal("0"),
    "zero_export": Decimal("0"),
    "exempt": None,
    "reverse_charge": None,
    "out_of_scope_outside_territory": None,
    "out_of_scope_article_100": None,
}
LINE_SALE_CATEGORY_TREATMENTS: dict[LineSaleCategory, LineVatTreatment | None] = {
    "rate_23": None,
    "rate_22": None,
    "rate_8": None,
    "rate_7": None,
    "rate_5": None,
    "rate_4": None,
    "rate_3": None,
    "zero_domestic": "zero_domestic",
    "zero_wdt": "zero_wdt",
    "zero_export": "zero_export",
    "exempt": "exempt",
    "reverse_charge": "reverse_charge",
    "out_of_scope_outside_territory": "out_of_scope_outside_territory",
    "out_of_scope_article_100": "out_of_scope_article_100",
}
LineDetailText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
]
LineDetailGtin = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
]
AddressText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=512),
]
CountryCodeText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=2,
        max_length=2,
        pattern=r"^[A-Za-z]{2}$",
    ),
]
GlnText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=13),
]
IdentifierValueText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
]
ReferenceText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=256),
]
PaymentLinkText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=512),
]
FooterInformationText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=3500),
]
NewTransportText = ReferenceText


class Party(BaseModel):
    name: str | None = None
    nip: str | None = None
    identifier_type: IdentifierType | None = None
    identifier_value: str | None = None
    identity_country_code: CountryCodeText | None = None
    country_code: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    gln: GlnText | None = None
    correspondence_country_code: CountryCodeText | None = None
    correspondence_address_line_1: AddressText | None = None
    correspondence_address_line_2: AddressText | None = None
    correspondence_gln: GlnText | None = None
    vat_prefix: CountryCodeText | None = None
    eori_number: ReferenceText | None = None
    customer_number: ReferenceText | None = None
    buyer_id: ReferenceText | None = None
    email: ReferenceText | None = None
    phone: ReferenceText | None = None
    jst_subordinate_unit: bool = False
    vat_group_member: bool = False
    taxpayer_status: SellerTaxpayerStatus | None = None

    @field_validator(
        "country_code",
        "identity_country_code",
        "correspondence_country_code",
        "vat_prefix",
    )
    @classmethod
    def normalize_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.upper()


class ThirdPartyContact(BaseModel):
    email: ReferenceText | None = None
    phone: ReferenceText | None = None


class AuthorizedSubjectContact(BaseModel):
    email: ReferenceText | None = None
    phone: ReferenceText | None = None


class ThirdParty(BaseModel):
    name: str | None = None
    identifier_type: ThirdPartyIdentifierType | None = None
    identifier_value: str | None = None
    identity_country_code: str | None = None
    address_country_code: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    gln: GlnText | None = None
    correspondence_country_code: CountryCodeText | None = None
    correspondence_address_line_1: AddressText | None = None
    correspondence_address_line_2: AddressText | None = None
    correspondence_gln: GlnText | None = None
    contacts: list[ThirdPartyContact] = Field(default_factory=list, max_length=3)
    role: ThirdPartyRole | None = None
    other_role: bool = False
    role_description: str | None = None
    share_percentage: Decimal | None = None
    customer_number: str | None = None
    eori_number: str | None = None
    buyer_id: str | None = None

    @field_validator("identity_country_code")
    @classmethod
    def normalize_identity_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.upper()


class AuthorizedSubject(BaseModel):
    name: str | None = None
    nip: str | None = None
    country_code: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    gln: GlnText | None = None
    correspondence_country_code: CountryCodeText | None = None
    correspondence_address_line_1: AddressText | None = None
    correspondence_address_line_2: AddressText | None = None
    correspondence_gln: GlnText | None = None
    role: AuthorizedSubjectRole | None = None
    eori_number: str | None = None
    email: str | None = None
    phone: str | None = None
    contacts: list[AuthorizedSubjectContact] = Field(default_factory=list, max_length=3)


class AttachmentDataBlock(BaseModel):
    header: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    paragraphs: list[str] = Field(default_factory=list)
    tables: list[AttachmentTable] = Field(default_factory=list)


class AttachmentTable(BaseModel):
    description: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    column_types: list[AttachmentColumnType] = Field(default_factory=list)
    column_names: list[str] | None = None
    rows: list[list[str]] = Field(default_factory=list)
    summary: list[str] | None = None


class InvoiceAttachment(BaseModel):
    data_blocks: list[AttachmentDataBlock] = Field(default_factory=list)


class Payment(BaseModel):
    method: str | None = None
    due_date: date | None = None
    other_method: bool = False
    description: ReferenceText | None = None
    settlement_status: PaymentSettlementStatus = "unpaid"
    payment_date: date | None = None
    bank_account: str | None = None
    bank_accounts: list[PaymentBankAccount] = Field(default_factory=list, max_length=100)
    factor_bank_accounts: list[PaymentBankAccount] = Field(default_factory=list, max_length=20)
    partial_payments: list[PaymentPartialPayment] = Field(default_factory=list, max_length=100)
    payment_terms: list[PaymentTerm] = Field(default_factory=list, max_length=100)
    discount_terms: ReferenceText | None = None
    discount_amount: ReferenceText | None = None
    payment_link: PaymentLinkText | None = None
    ipksef: ReferenceText | None = None
    split_payment: bool = False


class PaymentBankAccount(BaseModel):
    account_number: ReferenceText | None = None
    swift: ReferenceText | None = None
    bank_name: ReferenceText | None = None
    account_description: ReferenceText | None = None
    own_bank_account_type: PaymentBankOwnAccountType | None = None


class PaymentPartialPayment(BaseModel):
    amount: Decimal | None = None
    payment_date: date | None = None
    method: str | None = None
    other_method: bool = False
    description: ReferenceText | None = None


class PaymentTerm(BaseModel):
    due_date: date | None = None
    quantity: int | None = Field(default=None, gt=0)
    unit: ReferenceText | None = None
    starting_event: ReferenceText | None = None


class SettlementEntry(BaseModel):
    amount: Decimal | None = None
    reason: ReferenceText | None = None


class SettlementAdjustments(BaseModel):
    charges: list[SettlementEntry] = Field(default_factory=list, max_length=100)
    deductions: list[SettlementEntry] = Field(default_factory=list, max_length=100)
    amount_due: Decimal | None = None
    amount_to_settle: Decimal | None = None


class InvoiceSummaryOverrides(BaseModel):
    base_rate_net_total: Decimal | None = None
    base_rate_vat_total: Decimal | None = None
    base_rate_vat_total_pln: Decimal | None = None
    first_reduced_rate_net_total: Decimal | None = None
    first_reduced_rate_vat_total: Decimal | None = None
    first_reduced_rate_vat_total_pln: Decimal | None = None
    second_reduced_rate_net_total: Decimal | None = None
    second_reduced_rate_vat_total: Decimal | None = None
    second_reduced_rate_vat_total_pln: Decimal | None = None
    taxi_flat_rate_net_total: Decimal | None = None
    taxi_flat_rate_vat_total: Decimal | None = None
    taxi_flat_rate_vat_total_pln: Decimal | None = None
    special_procedure_xii_net_total: Decimal | None = None
    special_procedure_xii_vat_total: Decimal | None = None
    zero_rate_domestic_total: Decimal | None = None
    zero_rate_wdt_total: Decimal | None = None
    zero_rate_export_total: Decimal | None = None
    exempt_total: Decimal | None = None
    out_of_territory_total: Decimal | None = None
    article_100_services_total: Decimal | None = None
    reverse_charge_total: Decimal | None = None
    margin_total: Decimal | None = None
    total_gross: Decimal | None = None


class FooterRegistryEntry(BaseModel):
    full_name: ReferenceText | None = None
    krs: ReferenceText | None = None
    regon: ReferenceText | None = None
    bdo: ReferenceText | None = None


class InvoiceFooter(BaseModel):
    additional_informations: list[FooterInformationText] = Field(
        default_factory=list,
        max_length=3,
    )
    registries: list[FooterRegistryEntry] = Field(default_factory=list, max_length=100)


class VatExemption(BaseModel):
    legal_basis_act: str | None = None
    legal_basis_eu_directive: str | None = None
    legal_basis_other: str | None = None


class NewTransportMeansItem(BaseModel):
    available_from: date | None = Field(
        default=None,
        ge=date(2006, 1, 1),
        le=date(2050, 1, 1),
    )
    row_number: int | None = Field(default=None, gt=0, le=99_999_999_999_999)
    brand: NewTransportText | None = None
    model: NewTransportText | None = None
    color: NewTransportText | None = None
    registration_number: NewTransportText | None = None
    production_year: NewTransportText | None = None
    land_vehicle_mileage: NewTransportText | None = None
    vin: NewTransportText | None = None
    body_number: NewTransportText | None = None
    chassis_number: NewTransportText | None = None
    frame_number: NewTransportText | None = None
    land_vehicle_type: NewTransportText | None = None
    vessel_working_hours: NewTransportText | None = None
    hull_number: NewTransportText | None = None
    aircraft_working_hours: NewTransportText | None = None
    aircraft_serial_number: NewTransportText | None = None


class NewTransportSupply(BaseModel):
    article_42_5_required: bool | None = None
    items: list[NewTransportMeansItem] = Field(default_factory=list, max_length=10000)


class AdditionalDescription(BaseModel):
    row_number: int | None = Field(default=None, gt=0, le=99_999_999_999_999)
    key: ReferenceText | None = None
    value: ReferenceText | None = None


class ExchangeRate(BaseModel):
    rate: Decimal | None = None
    source: str | None = None
    table_no: str | None = None
    effective_date: date | None = None
    confirmed_basis: str | None = None


class AdvancePaymentReceived(BaseModel):
    payment_date: date | None = None
    amount: Decimal | None = None
    currency_exchange_rate: Decimal | None = None


class AdvanceInvoiceReference(BaseModel):
    ksef_id: str | None = None
    invoice_number: str | None = None
    outside_ksef: bool = False
    deduction_amount: Decimal | None = None
    deduction_reason: str | None = None


class CorrectedInvoiceReference(BaseModel):
    issue_date: date | None = None
    invoice_number: str | None = None
    ksef_id: str | None = None
    outside_ksef: bool = False


class CorrectedSeller(BaseModel):
    name: str | None = None
    nip: str | None = None
    country_code: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    gln: GlnText | None = None
    vat_prefix: str | None = None


class CorrectedBuyer(BaseModel):
    name: str | None = None
    identifier_type: IdentifierType | None = None
    identifier_value: str | None = None
    identity_country_code: str | None = None
    address_country_code: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    gln: GlnText | None = None
    buyer_id: str | None = None


class TransactionContractReference(BaseModel):
    contract_date: date | None = Field(
        default=None,
        ge=date(1990, 1, 1),
        le=date(2050, 1, 1),
    )
    contract_number: ReferenceText | None = None


class TransactionOrderReference(BaseModel):
    order_date: date | None = Field(
        default=None,
        ge=date(1990, 1, 1),
        le=date(2050, 1, 1),
    )
    order_number: ReferenceText | None = None


class TransactionCarrierIdentity(BaseModel):
    name: AddressText | None = None
    identifier_type: IdentifierType | None = None
    identifier_value: IdentifierValueText | None = None
    identity_country_code: CountryCodeText | None = None

    @field_validator("identity_country_code")
    @classmethod
    def normalize_identity_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.upper()


class TransactionAddress(BaseModel):
    country_code: CountryCodeText | None = None
    address_line_1: AddressText | None = None
    address_line_2: AddressText | None = None
    gln: GlnText | None = None

    @field_validator("country_code")
    @classmethod
    def normalize_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.upper()


class TransactionTransportDetails(BaseModel):
    transport_type: TransactionTransportType | None = None
    other_transport: bool = False
    other_transport_description: LineDetailText | None = None
    carrier_identity: TransactionCarrierIdentity | None = None
    carrier_address: TransactionAddress | None = None
    transport_order_number: ReferenceText | None = None
    cargo_type: TransactionCargoType | None = None
    other_cargo: bool = False
    other_cargo_description: LineDetailText | None = None
    packaging_unit: ReferenceText | None = None
    transport_start: datetime | None = None
    transport_end: datetime | None = None
    shipping_from: TransactionAddress | None = None
    shipping_via: list[TransactionAddress] = Field(default_factory=list, max_length=20)
    shipping_to: TransactionAddress | None = None


class TransactionConditions(BaseModel):
    contracts: list[TransactionContractReference] = Field(default_factory=list, max_length=100)
    orders: list[TransactionOrderReference] = Field(default_factory=list, max_length=100)
    lot_numbers: list[ReferenceText] = Field(default_factory=list, max_length=1000)
    delivery_terms: ReferenceText | None = None
    contract_exchange_rate: Decimal | None = Field(default=None, gt=Decimal("0"))
    contract_currency: ReferenceText | None = None
    transports: list[TransactionTransportDetails] = Field(default_factory=list, max_length=20)
    intermediary_entity: bool = False

    @field_validator("contract_currency")
    @classmethod
    def normalize_contract_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.upper()


class InvoiceLine(BaseModel):
    name: str | None = None
    unit: str | None = None
    quantity: Decimal | None = None
    unit_net_price: Decimal | None = None
    unit_price_gross: Decimal | None = None
    net_amount: Decimal | None = None
    vat_amount: Decimal | None = None
    gross_amount: Decimal | None = None
    vat_rate: Decimal | None = None
    vat_rate_xii: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("100"),
        max_digits=9,
        decimal_places=6,
    )
    vat_treatment: LineVatTreatment | None = None
    sale_category: LineSaleCategory | None = None
    tax_regime: LineTaxRegime = "standard"
    currency_exchange_rate: Decimal | None = None
    discount: Decimal = Decimal("0")
    gtu_code: str | None = None
    procedure: LineProcedure | None = None
    annex_15_marker: bool = False
    supply_date: date | None = Field(default=None, ge=date(2006, 1, 1), le=date(2050, 1, 1))
    excise_amount: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    unique_id: LineDetailText | None = None
    sku: LineDetailText | None = None
    gtin: LineDetailGtin | None = None
    pkwiu: LineDetailText | None = None
    cn: LineDetailText | None = None
    pkob: LineDetailText | None = None
    before_correction: bool = False

    def net_total(self) -> Decimal:
        net_amount, _, _ = self._computed_amounts()
        return net_amount

    def vat_total(self) -> Decimal:
        _, vat_amount, _ = self._computed_amounts()
        return vat_amount

    def _computed_amounts(self) -> tuple[Decimal, Decimal, Decimal]:
        rate = self._vat_fraction()
        gross_amount = money(self.gross_amount) if self.gross_amount is not None else None
        net_amount = money(self.net_amount) if self.net_amount is not None else None
        vat_amount = money(self.vat_amount) if self.vat_amount is not None else None

        if (
            gross_amount is None
            and net_amount is None
            and self.unit_net_price is None
            and self.unit_price_gross is not None
            and self.quantity is not None
        ):
            gross_amount = money(
                (self.unit_price_gross * self.quantity) - self.discount
            )

        if gross_amount is not None:
            if net_amount is None:
                if rate is None:
                    net_amount = gross_amount
                else:
                    net_amount = money(gross_amount / (Decimal("1.00") + rate))
            if vat_amount is None:
                vat_amount = money(gross_amount - net_amount)

        if (
            net_amount is None
            and self.unit_net_price is not None
            and self.quantity is not None
        ):
            net_amount = money((self.unit_net_price * self.quantity) - self.discount)

        if vat_amount is None and net_amount is not None:
            vat_amount = Decimal("0.00") if rate is None else money(net_amount * rate)

        if gross_amount is None and net_amount is not None and vat_amount is not None:
            gross_amount = money(net_amount + vat_amount)

        return (
            net_amount or Decimal("0.00"),
            vat_amount or Decimal("0.00"),
            gross_amount or Decimal("0.00"),
        )

    def _vat_fraction(self) -> Decimal | None:
        if self.tax_regime == "special_xii":
            if self.vat_rate_xii is None:
                return None
            return self.vat_rate_xii / Decimal("100")
        if self.tax_regime == "margin":
            return None
        if self.sale_category is not None:
            rate = LINE_SALE_CATEGORY_RATES[self.sale_category]
            return None if rate is None else rate / Decimal("100")
        if self.vat_treatment in {"zero_domestic", "zero_wdt", "zero_export"}:
            return Decimal("0")
        if self.vat_treatment is not None:
            return None
        if self.vat_rate is None:
            return None
        return self.vat_rate / Decimal("100")


class InvoicePreview(BaseModel):
    net_total: Decimal
    vat_total: Decimal
    gross_total: Decimal
    currency: str
    line_count: int


class BlockingError(BaseModel):
    code: str
    message: str
    field: str | None = None


class FieldProvenance(BaseModel):
    source_document_id: str
    suggested_value: Any
    confidence: float
    extraction_method: str
    created_at: datetime
    confirmed_at: datetime | None = None


class InvoiceDraftPatch(BaseModel):
    seller: Party | None = None
    buyer: Party | None = None
    invoice_number: str | None = None
    issue_date: date | None = None
    issue_place: ReferenceText | None = None
    sale_date: date | None = None
    billing_period_start: date | None = Field(
        default=None,
        ge=date(2006, 1, 1),
        le=date(2050, 1, 1),
    )
    invoice_type: InvoiceType | None = None
    fp_invoice: bool = False
    related_party_transaction: bool = False
    cash_accounting: bool = False
    self_billing: bool = False
    simplified_procedure: bool = False
    margin_procedure: MarginProcedure | None = None
    new_transport_supply: NewTransportSupply | None = None
    warehouse_documents: list[ReferenceText] = Field(default_factory=list, max_length=1000)
    additional_descriptions: list[AdditionalDescription] = Field(
        default_factory=list,
        max_length=10000,
    )
    return_of_excise: bool = False
    currency: str | None = None
    exchange_rate: ExchangeRate | None = None
    advance_payments: list[AdvancePaymentReceived] = Field(default_factory=list)
    advance_order_total: Decimal | None = None
    advance_amount_before_correction: Decimal | None = None
    advance_currency_exchange_rate_before_correction: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )
    advance_invoice_references: list[AdvanceInvoiceReference] = Field(default_factory=list)
    correction_reason: str | None = None
    correction_effect_type: CorrectionEffectType | None = None
    corrected_invoice_period: ReferenceText | None = None
    corrected_invoice_number_override: ReferenceText | None = None
    corrected_invoice_references: list[CorrectedInvoiceReference] = Field(default_factory=list)
    corrected_seller: CorrectedSeller | None = None
    corrected_buyers: list[CorrectedBuyer] = Field(default_factory=list)
    transaction_conditions: TransactionConditions | None = None
    summary_overrides: InvoiceSummaryOverrides | None = None
    settlement: SettlementAdjustments | None = None
    footer: InvoiceFooter | None = None
    third_parties: list[ThirdParty] = Field(default_factory=list)
    authorized_subject: AuthorizedSubject | None = None
    attachment: InvoiceAttachment | None = None
    vat_exemption: VatExemption | None = None
    payment: Payment | None = None
    lines: list[InvoiceLine] | None = None
    advisory_fields: dict[str, bool] = Field(default_factory=dict)
    field_provenance: dict[str, list[FieldProvenance]] = Field(default_factory=dict)


class InvoiceDraft(BaseModel):
    draft_id: str = Field(default_factory=lambda: f"draft_{uuid4().hex}")
    status: Literal["incomplete", "ready"] = "incomplete"
    seller: Party | None = None
    buyer: Party | None = None
    invoice_number: str | None = None
    issue_date: date | None = None
    issue_place: ReferenceText | None = None
    sale_date: date | None = None
    billing_period_start: date | None = Field(
        default=None,
        ge=date(2006, 1, 1),
        le=date(2050, 1, 1),
    )
    invoice_type: InvoiceType = "standard"
    fp_invoice: bool = False
    related_party_transaction: bool = False
    cash_accounting: bool = False
    self_billing: bool = False
    simplified_procedure: bool = False
    margin_procedure: MarginProcedure | None = None
    new_transport_supply: NewTransportSupply | None = None
    warehouse_documents: list[ReferenceText] = Field(default_factory=list, max_length=1000)
    additional_descriptions: list[AdditionalDescription] = Field(
        default_factory=list,
        max_length=10000,
    )
    return_of_excise: bool = False
    currency: str = "PLN"
    exchange_rate: ExchangeRate | None = None
    advance_payments: list[AdvancePaymentReceived] = Field(default_factory=list)
    advance_order_total: Decimal | None = None
    advance_amount_before_correction: Decimal | None = None
    advance_currency_exchange_rate_before_correction: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )
    advance_invoice_references: list[AdvanceInvoiceReference] = Field(default_factory=list)
    correction_reason: str | None = None
    correction_effect_type: CorrectionEffectType | None = None
    corrected_invoice_period: ReferenceText | None = None
    corrected_invoice_number_override: ReferenceText | None = None
    corrected_invoice_references: list[CorrectedInvoiceReference] = Field(default_factory=list)
    corrected_seller: CorrectedSeller | None = None
    corrected_buyers: list[CorrectedBuyer] = Field(default_factory=list)
    transaction_conditions: TransactionConditions | None = None
    summary_overrides: InvoiceSummaryOverrides | None = None
    settlement: SettlementAdjustments | None = None
    footer: InvoiceFooter | None = None
    third_parties: list[ThirdParty] = Field(default_factory=list)
    authorized_subject: AuthorizedSubject | None = None
    attachment: InvoiceAttachment | None = None
    vat_exemption: VatExemption | None = None
    payment: Payment | None = None
    lines: list[InvoiceLine] = Field(default_factory=list)
    source_document_ids: list[str] = Field(default_factory=list)
    advisory_fields: dict[str, bool] = Field(default_factory=dict)
    field_provenance: dict[str, list[FieldProvenance]] = Field(default_factory=dict)

    def apply_patch(self, patch: InvoiceDraftPatch) -> None:
        for key in patch.model_fields_set:
            value = getattr(patch, key)
            if key == "advisory_fields":
                self.advisory_fields.update(value)
            elif key == "field_provenance":
                for field_path, provenance in value.items():
                    self.field_provenance.setdefault(field_path, []).extend(provenance)
            else:
                setattr(self, key, value)


class DraftValidationResult(BaseModel):
    draft_id: str
    ready_for_prepare: bool
    missing_fields: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    blocking_errors: list[BlockingError] = Field(default_factory=list)
    computed_preview: InvoicePreview | None = None


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
