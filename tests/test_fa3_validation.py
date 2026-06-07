from ksef_mcp.tools.validate import fa3_schema_path, ksef_validate_fa3_xml


def test_fa3_schema_is_vendored() -> None:
    path = fa3_schema_path()

    assert path.name == "schemat.xsd"
    assert path.is_file()


async def test_fa3_validation_rejects_schema_invalid_xml() -> None:
    result = await ksef_validate_fa3_xml("<NotFaktura />")

    assert result.valid is False
    assert result.errors
    assert "No matching global declaration" in result.errors[0].message


async def test_fa3_validation_rejects_malformed_xml() -> None:
    result = await ksef_validate_fa3_xml("<Faktura>")

    assert result.valid is False
    assert result.errors
    assert result.errors[0].line == 1
    assert "Premature end of data" in result.errors[0].message

