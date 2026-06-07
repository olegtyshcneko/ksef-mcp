import pytest

from ksef_mcp.tools.vat import VatTreatmentAdvisoryInput, ksef_advise_vat_treatment


@pytest.mark.asyncio
async def test_suggest_vat_treatment_identifies_confirmed_wdt_goods() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            line_index=0,
            transaction_type="goods",
            buyer_country_code="DE",
            buyer_is_business=True,
            buyer_vat_id_validated=True,
            dispatch_country_code="PL",
            destination_country_code="DE",
        )
    )

    assert result.status == "suggested"
    assert result.line_field_path == "lines.0.vat_treatment"
    assert result.ready_for_confirmation is True
    assert result.missing_facts == []
    assert result.candidates
    assert result.candidates[0].vat_treatment == "zero_wdt"
    assert result.candidates[0].draft_fields == {
        "lines.*.vat_treatment": "zero_wdt",
        "lines.*.vat_rate": None,
    }
    assert result.requires_user_confirmation is True
    assert any("VIES" in item for item in result.candidates[0].required_evidence)


@pytest.mark.asyncio
async def test_suggest_vat_treatment_pushes_back_without_vies_confirmation() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="goods",
            buyer_country_code="DE",
            buyer_is_business=True,
            buyer_vat_id_validated=False,
            dispatch_country_code="PL",
            destination_country_code="DE",
        )
    )

    assert result.status == "needs_facts"
    assert result.ready_for_confirmation is False
    assert "buyer_vat_id_validated" in result.missing_facts
    assert result.candidates == []
    assert "ksef_lookup_counterparty" in result.next_actions[0]


@pytest.mark.asyncio
async def test_suggest_vat_treatment_requires_export_customs_evidence() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="goods",
            buyer_country_code="US",
            buyer_is_business=True,
            dispatch_country_code="PL",
            destination_country_code="US",
        )
    )

    assert result.status == "needs_facts"
    assert result.ready_for_confirmation is False
    assert "export_customs_confirmation" in result.missing_facts
    assert result.candidates == []


@pytest.mark.asyncio
async def test_suggest_vat_treatment_identifies_export_goods_with_customs_evidence() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="goods",
            buyer_country_code="US",
            buyer_is_business=True,
            dispatch_country_code="PL",
            destination_country_code="US",
            export_customs_confirmation=True,
        )
    )

    assert result.status == "suggested"
    assert result.ready_for_confirmation is True
    assert result.candidates[0].vat_treatment == "zero_export"
    assert "export customs evidence" in result.candidates[0].required_evidence


@pytest.mark.asyncio
async def test_suggest_vat_treatment_domestic_requires_specific_rate() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="services",
            buyer_country_code="PL",
            buyer_is_business=True,
        )
    )

    assert result.status == "needs_facts"
    assert result.ready_for_confirmation is False
    assert result.candidates[0].vat_treatment is None
    assert result.candidates[0].vat_rate == "confirm_domestic_rate"
    assert "lines.*.vat_rate" in result.candidates[0].draft_fields


@pytest.mark.asyncio
async def test_suggest_vat_treatment_general_b2b_service_outside_poland() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="services",
            buyer_country_code="DE",
            buyer_is_business=True,
            buyer_vat_id_validated=True,
            service_subject_to_general_b2b_rule=True,
        )
    )

    assert result.status == "suggested"
    assert result.ready_for_confirmation is True
    assert result.candidates[0].vat_treatment == "out_of_scope_outside_territory"
    assert any("place of supply" in item for item in result.candidates[0].required_evidence)


@pytest.mark.asyncio
async def test_advise_vat_treatment_b2c_cross_border_goods_requires_scheme_facts() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="goods",
            buyer_country_code="DE",
            buyer_is_business=False,
            dispatch_country_code="PL",
            destination_country_code="DE",
        )
    )

    assert result.status == "needs_facts"
    assert result.ready_for_confirmation is False
    assert result.candidates == []
    assert "consumer_cross_border_vat_scheme" in result.missing_facts
    assert "destination_vat_rate_or_local_registration_evidence" in result.missing_facts
    assert any("OSS/IOSS" in action for action in result.next_actions)
    assert any("destination" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_advise_vat_treatment_b2c_cross_border_services_requires_scheme_facts() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="services",
            buyer_country_code="DE",
            buyer_is_business=False,
        )
    )

    assert result.status == "needs_facts"
    assert result.ready_for_confirmation is False
    assert result.candidates == []
    assert "consumer_cross_border_vat_scheme" in result.missing_facts
    assert "service_place_of_supply_for_consumer" in result.missing_facts
    assert any("service place-of-supply" in action for action in result.next_actions)


@pytest.mark.asyncio
async def test_advise_vat_treatment_requires_exemption_legal_basis() -> None:
    result = await ksef_advise_vat_treatment(
        input=VatTreatmentAdvisoryInput(
            transaction_type="services",
            buyer_country_code="PL",
            buyer_is_business=True,
            candidate_treatment="exempt",
        )
    )

    assert result.status == "needs_facts"
    assert result.ready_for_confirmation is False
    assert "exemption_legal_basis" in result.missing_facts
    assert result.candidates == []
