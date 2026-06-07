from ksef_mcp.tools.capabilities import ksef_get_capabilities


async def test_ksef_get_capabilities_reports_supported_invoice_types() -> None:
    result = await ksef_get_capabilities()

    assert result.ok is True
    assert result.capability_schema_version == "1"
    assert set(result.supported_invoice_types) == {
        "standard",
        "simplified",
        "advance",
        "final",
        "correction",
        "tax_id_zero_correction",
        "advance_correction",
        "final_correction",
    }


async def test_ksef_get_capabilities_surfaces_hard_refusals() -> None:
    result = await ksef_get_capabilities()
    refusal_keys = {case.key for case in result.hard_refusals}

    assert {
        "advance_order_i_42_i_63",
        "advance_order_supply_date",
        "advance_order_line_currency_exchange_rate",
        "rowless_summary_non_correction",
        "arbitrary_binary_attachments",
    } <= refusal_keys
    assert "advance_order_gross_unit_price" not in refusal_keys
    assert "cross_border_consumer_vat_scheme" not in refusal_keys
    assert "settlement_adjustments_other_invoice_types" not in refusal_keys
    assert "settlement_adjustments_tax_id_zero_correction" not in refusal_keys
    assert "tax_id_zero_correction_non_pln" not in refusal_keys
    assert all(case.status == "unsupported" for case in result.hard_refusals)


async def test_ksef_get_capabilities_marks_advisory_sources_as_unconfirmed() -> None:
    result = await ksef_get_capabilities()
    advisory_keys = {case.key for case in result.advisory_capabilities}

    assert {
        "vat_treatment_advisory",
        "exchange_rate_lookup",
        "counterparty_lookup",
        "source_document_extraction",
    } <= advisory_keys
    exchange_advisory = next(
        case for case in result.advisory_capabilities if case.key == "exchange_rate_lookup"
    )
    assert "ksef_advise_exchange_rate_basis" in exchange_advisory.related_tools
    assert any("tax-obligation date" in fact for fact in exchange_advisory.required_facts)
    vat_advisory = next(
        case for case in result.advisory_capabilities if case.key == "vat_treatment_advisory"
    )
    assert any("OSS/IOSS" in fact for fact in vat_advisory.required_facts)
    assert "never auto-confirmed" in result.advisory_state_rule


async def test_ksef_get_capabilities_surfaces_first_use_and_preflight_commands() -> None:
    result = await ksef_get_capabilities()
    safety_gates = {case.key: case for case in result.safety_gates}

    assert "ksef://first-use-checklist" in result.supported_resources
    assert "ksef://knowledge-sources" in result.supported_resources
    assert "first_use_preflight_commands" in safety_gates
    preflight = safety_gates["first_use_preflight_commands"]
    assert preflight.status == "supported"
    assert {
        "ksef-mcp-claude-config-preview",
        "ksef-mcp-local-preflight",
        "ksef-mcp-test-readiness-smoke",
        "ksef-mcp-first-draft-dry-run",
        "ksef-mcp-test-submit-smoke",
        "ksef-mcp-remote-preflight",
    } <= set(preflight.related_tools)
    assert any("TEST" in fact for fact in preflight.required_facts)
    assert any("OAuth" in fact for fact in preflight.required_facts)
    elicitation = safety_gates["mcp_form_elicitation_starter_fields"]
    assert elicitation.status == "supported"
    assert "ksef_start_invoice_draft" in elicitation.related_tools
    assert "ksef_update_invoice_draft" in elicitation.related_tools
    assert any("structured missing_fields" in limit for limit in elicitation.limits)
