from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ksef_mcp.draft.models import LineVatTreatment

TransactionType = Literal["goods", "services", "unknown"]
VatConfidence = Literal["medium", "needs_more_facts"]
VatAdvisoryStatus = Literal["needs_facts", "suggested", "unsupported"]

EU_VAT_COUNTRY_CODES = {
    "AT",
    "BE",
    "BG",
    "CY",
    "CZ",
    "DE",
    "DK",
    "EE",
    "EL",
    "ES",
    "FI",
    "FR",
    "HR",
    "HU",
    "IE",
    "IT",
    "LT",
    "LU",
    "LV",
    "MT",
    "NL",
    "PL",
    "PT",
    "RO",
    "SE",
    "SI",
    "SK",
    "XI",
}
OFFICIAL_VAT_SOURCE_URLS = [
    "https://europa.eu/youreurope/business/taxation/vat/cross-border-vat/index_en.htm",
    "https://europa.eu/youreurope/business/taxation/vat/one-stop-shop/index_en.htm",
    "https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/place-taxation_en",
    "https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/taxable-transactions_en",
    "https://www.podatki.gov.pl/pozostale/tax-free-vat-refund-vap-oss-i-ioss/punkt-kompleksowej-obslugi-oss-i-ioss/",
    "https://www.podatki.gov.pl/podatki-firmowe/vat/poradniki-i-informatory/wewnatrzwspolnotowa-dostawa-towarow-wdt/",
    "https://www.podatki.gov.pl/podatki-firmowe/vat/poradniki-i-informatory/miejsce-swiadczenia-opodatkowania/",
]


class VatTreatmentAdvisoryInput(BaseModel):
    draft_id: str | None = None
    line_index: int | None = Field(default=None, ge=0)
    transaction_type: TransactionType = "unknown"
    seller_country_code: str = "PL"
    buyer_country_code: str | None = None
    buyer_is_business: bool | None = None
    buyer_vat_id_validated: bool | None = None
    dispatch_country_code: str | None = None
    destination_country_code: str | None = None
    export_customs_confirmation: bool | None = None
    service_subject_to_general_b2b_rule: bool | None = None
    candidate_treatment: LineVatTreatment | None = None
    exemption_legal_basis: str | None = None


class VatTreatmentCandidate(BaseModel):
    vat_treatment: LineVatTreatment | None = None
    vat_rate: str | None = None
    confidence: VatConfidence
    reason: str
    draft_fields: dict[str, str | None]
    required_evidence: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class VatTreatmentAdvisoryOutput(BaseModel):
    ok: bool = True
    status: VatAdvisoryStatus
    draft_id: str | None = None
    line_field_path: str
    ready_for_confirmation: bool
    requires_user_confirmation: bool = True
    candidates: list[VatTreatmentCandidate] = Field(default_factory=list)
    missing_facts: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    official_source_urls: list[str] = Field(default_factory=lambda: OFFICIAL_VAT_SOURCE_URLS)


async def ksef_advise_vat_treatment(
    *,
    input: VatTreatmentAdvisoryInput,
) -> VatTreatmentAdvisoryOutput:
    seller_country = _country(input.seller_country_code)
    buyer_country = _country(input.buyer_country_code)
    dispatch_country = _country(input.dispatch_country_code)
    destination_country = _country(input.destination_country_code)
    missing = _base_missing_facts(input, buyer_country=buyer_country)
    warnings: list[str] = []

    if seller_country != "PL":
        warnings.append(
            "This advisory helper is calibrated for a Polish seller issuing FA(3); "
            "confirm local VAT rules for non-PL sellers."
        )

    if input.candidate_treatment == "exempt":
        return _advise_candidate_exemption(input=input, warnings=warnings)

    if missing:
        return _needs_more_facts(input=input, missing=missing, warnings=warnings)

    assert buyer_country is not None
    assert input.buyer_is_business is not None

    if buyer_country == "PL":
        return VatTreatmentAdvisoryOutput(
            status="needs_facts",
            draft_id=input.draft_id,
            line_field_path=_line_field_path(input),
            ready_for_confirmation=False,
            candidates=[_domestic_rate_candidate(input.transaction_type)],
            missing_facts=["lines.*.vat_rate"],
            next_actions=[
                "Confirm the domestic VAT rate or a specific exemption basis before "
                "updating draft lines."
            ],
            warnings=warnings,
        )

    if input.transaction_type == "goods":
        return _suggest_goods_treatment(
            input=input,
            buyer_country=buyer_country,
            dispatch_country=dispatch_country,
            destination_country=destination_country,
            warnings=warnings,
        )

    if input.transaction_type == "services":
        return _suggest_services_treatment(
            input=input,
            buyer_country=buyer_country,
            warnings=warnings,
        )

    return _needs_more_facts(input=input, missing=["transaction_type"], warnings=warnings)


def _suggest_goods_treatment(
    *,
    input: VatTreatmentAdvisoryInput,
    buyer_country: str,
    dispatch_country: str | None,
    destination_country: str | None,
    warnings: list[str],
) -> VatTreatmentAdvisoryOutput:
    missing: list[str] = []
    if dispatch_country is None:
        missing.append("dispatch_country_code")
    if destination_country is None:
        missing.append("destination_country_code")
    if missing:
        return _needs_more_facts(input=input, missing=missing, warnings=warnings)

    assert destination_country is not None
    if destination_country in EU_VAT_COUNTRY_CODES and destination_country != "PL":
        if not input.buyer_is_business:
            return _consumer_cross_border_needs_facts(input=input, warnings=warnings)
        if input.buyer_vat_id_validated is not True:
            return _needs_more_facts(
                input=input,
                missing=["buyer_vat_id_validated"],
                warnings=warnings,
                next_actions=[
                    "Run ksef_lookup_counterparty with identifier_type=VatUe and "
                    "confirm the VIES result."
                ],
            )
        if dispatch_country != "PL":
            return _needs_more_facts(
                input=input,
                missing=["dispatch_country_code=PL"],
                warnings=warnings,
            )
        return VatTreatmentAdvisoryOutput(
            status="suggested",
            draft_id=input.draft_id,
            line_field_path=_line_field_path(input),
            ready_for_confirmation=True,
            candidates=[
                VatTreatmentCandidate(
                    vat_treatment="zero_wdt",
                    confidence="medium",
                    reason=(
                        "Goods appear to be dispatched from Poland to a VAT-identified "
                        "business in another EU VAT jurisdiction."
                    ),
                    draft_fields={
                        "lines.*.vat_treatment": "zero_wdt",
                        "lines.*.vat_rate": None,
                    },
                    required_evidence=[
                        "confirmed VIES/VAT-UE buyer validation",
                        "transport/dispatch evidence from Poland to another EU VAT jurisdiction",
                        "user/accountant confirmation of WDT 0% conditions",
                    ],
                )
            ],
            next_actions=[
                "Attach source provenance for buyer VAT-UE validation and transport "
                "evidence before confirming the draft field."
            ],
            warnings=warnings,
        )

    if destination_country not in EU_VAT_COUNTRY_CODES:
        if input.export_customs_confirmation is not True:
            return _needs_more_facts(
                input=input,
                missing=["export_customs_confirmation"],
                warnings=warnings,
                next_actions=[
                    "Confirm export customs evidence before using zero_export on draft lines."
                ],
            )
        return VatTreatmentAdvisoryOutput(
            status="suggested",
            draft_id=input.draft_id,
            line_field_path=_line_field_path(input),
            ready_for_confirmation=True,
            candidates=[
                VatTreatmentCandidate(
                    vat_treatment="zero_export",
                    confidence="medium",
                    reason="Goods appear to be exported from Poland outside the EU VAT area.",
                    draft_fields={
                        "lines.*.vat_treatment": "zero_export",
                        "lines.*.vat_rate": None,
                    },
                    required_evidence=[
                        "export customs evidence",
                        "transport/export evidence tying the goods to the invoice",
                        "user/accountant confirmation of export 0% conditions",
                    ],
                )
            ],
            next_actions=[
                "Attach source provenance for export customs evidence before "
                "confirming the draft field."
            ],
            warnings=warnings,
        )

    return _needs_more_facts(
        input=input,
        missing=["destination_country_code"],
        warnings=warnings,
    )


def _suggest_services_treatment(
    *,
    input: VatTreatmentAdvisoryInput,
    buyer_country: str,
    warnings: list[str],
) -> VatTreatmentAdvisoryOutput:
    if not input.buyer_is_business:
        return _consumer_cross_border_needs_facts(input=input, warnings=warnings)
    if buyer_country in EU_VAT_COUNTRY_CODES and input.buyer_vat_id_validated is not True:
        return _needs_more_facts(
            input=input,
            missing=["buyer_vat_id_validated"],
            warnings=warnings,
            next_actions=[
                "Run ksef_lookup_counterparty with identifier_type=VatUe and "
                "confirm the VIES result."
            ],
        )
    if input.service_subject_to_general_b2b_rule is not True:
        return _needs_more_facts(
            input=input,
            missing=["service_subject_to_general_b2b_rule"],
            warnings=warnings,
            next_actions=[
                "Confirm the service place-of-supply rule and whether an exception applies."
            ],
        )

    return VatTreatmentAdvisoryOutput(
        status="suggested",
        draft_id=input.draft_id,
        line_field_path=_line_field_path(input),
        ready_for_confirmation=True,
        candidates=[
            VatTreatmentCandidate(
                vat_treatment="out_of_scope_outside_territory",
                confidence="medium",
                reason=(
                    "The service appears to follow the general B2B place-of-supply rule "
                    "with the customer outside Poland."
                ),
                draft_fields={
                    "lines.*.vat_treatment": "out_of_scope_outside_territory",
                    "lines.*.vat_rate": None,
                },
                required_evidence=[
                    "confirmed buyer business/VAT status",
                    "confirmed service place of supply outside Poland",
                    "user/accountant confirmation of the FA(3) treatment code",
                ],
                warnings=[
                    "Some service cases have special place-of-supply rules; confirm "
                    "no exception applies."
                ],
            )
        ],
        next_actions=[
            "Attach source provenance for buyer status and place-of-supply facts "
            "before confirming the draft field."
        ],
        warnings=warnings,
    )


def _advise_candidate_exemption(
    *,
    input: VatTreatmentAdvisoryInput,
    warnings: list[str],
) -> VatTreatmentAdvisoryOutput:
    if not input.exemption_legal_basis or not input.exemption_legal_basis.strip():
        return _needs_more_facts(
            input=input,
            missing=["exemption_legal_basis"],
            warnings=warnings,
            next_actions=[
                "Confirm exactly one VAT exemption legal basis before using vat_treatment=exempt."
            ],
        )
    return VatTreatmentAdvisoryOutput(
        status="suggested",
        draft_id=input.draft_id,
        line_field_path=_line_field_path(input),
        ready_for_confirmation=True,
        candidates=[
            VatTreatmentCandidate(
                vat_treatment="exempt",
                confidence="medium",
                reason="The user supplied an exemption candidate with a legal basis.",
                draft_fields={
                    "lines.*.vat_treatment": "exempt",
                    "lines.*.vat_rate": None,
                    "vat_exemption.*": "confirm_exactly_one_basis",
                },
                required_evidence=[
                    "confirmed VAT exemption legal basis",
                    "user/accountant confirmation before draft update",
                ],
            )
        ],
        warnings=warnings,
    )


def _base_missing_facts(
    input: VatTreatmentAdvisoryInput,
    *,
    buyer_country: str | None,
) -> list[str]:
    missing: list[str] = []
    if input.transaction_type == "unknown":
        missing.append("transaction_type")
    if buyer_country is None:
        missing.append("buyer_country_code")
    if input.buyer_is_business is None:
        missing.append("buyer_is_business")
    return missing


def _domestic_rate_candidate(transaction_type: TransactionType) -> VatTreatmentCandidate:
    return VatTreatmentCandidate(
        vat_rate="confirm_domestic_rate",
        confidence="needs_more_facts",
        reason=(
            f"Domestic Polish {transaction_type} normally needs a confirmed numeric VAT rate "
            "or a specific exemption basis."
        ),
        draft_fields={
            "lines.*.vat_rate": "confirm_domestic_rate",
            "lines.*.vat_treatment": None,
        },
        required_evidence=[
            "confirmed Polish VAT rate or exemption basis",
            "user/accountant confirmation before draft update",
        ],
    )


def _consumer_cross_border_needs_facts(
    *,
    input: VatTreatmentAdvisoryInput,
    warnings: list[str],
) -> VatTreatmentAdvisoryOutput:
    missing_facts = ["consumer_cross_border_vat_scheme"]
    next_actions = [
        "Confirm OSS/IOSS, distance-sale, or local-registration treatment before "
        "updating draft VAT fields."
    ]
    if input.transaction_type == "services":
        missing_facts.append("service_place_of_supply_for_consumer")
        next_actions.append(
            "Confirm the consumer service place-of-supply rule and whether a special "
            "service rule applies."
        )
    else:
        missing_facts.append("destination_vat_rate_or_local_registration_evidence")
        next_actions.append(
            "Confirm the destination VAT rate, OSS/IOSS registration/use, or local "
            "registration evidence before setting the draft VAT rate."
        )

    return VatTreatmentAdvisoryOutput(
        status="needs_facts",
        draft_id=input.draft_id,
        line_field_path=_line_field_path(input),
        ready_for_confirmation=False,
        missing_facts=missing_facts,
        next_actions=next_actions,
        warnings=[
            *warnings,
            "Cross-border consumer sales often depend on OSS/IOSS or local destination "
            "rules and are not inferred automatically.",
        ],
    )


def _needs_more_facts(
    *,
    input: VatTreatmentAdvisoryInput,
    missing: list[str],
    warnings: list[str],
    next_actions: list[str] | None = None,
) -> VatTreatmentAdvisoryOutput:
    return VatTreatmentAdvisoryOutput(
        status="needs_facts",
        draft_id=input.draft_id,
        line_field_path=_line_field_path(input),
        ready_for_confirmation=False,
        missing_facts=missing,
        next_actions=next_actions
        or ["Provide the missing facts before confirming VAT fields on a draft."],
        warnings=warnings,
    )


def _country(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip().upper()
    return stripped or None


def _line_field_path(input: VatTreatmentAdvisoryInput) -> str:
    if input.line_index is None:
        return "lines.*.vat_treatment"
    return f"lines.{input.line_index}.vat_treatment"
