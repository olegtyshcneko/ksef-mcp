import pytest

from ksef_mcp.identifiers import (
    is_valid_fa3_country_code,
    is_valid_fa3_eu_vat_id,
    is_valid_fa3_internal_id,
    is_valid_fa3_nip,
    is_valid_fa3_other_id,
    normalize_nip,
)


def test_normalize_nip_keeps_digits_only() -> None:
    assert normalize_nip("123-456-78-90") == "1234567890"


@pytest.mark.parametrize(
    "value",
    [
        "1234567890-00001",
        "1111111111-99999",
    ],
)
def test_is_valid_fa3_internal_id_accepts_idwew_shape(value: str) -> None:
    assert is_valid_fa3_internal_id(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "0000000000-00001",
        "123456789000001",
        "1234567890-0001",
        "1234567890-000001",
        "1234567890-ABCDE",
        "123456789-00001",
    ],
)
def test_is_valid_fa3_internal_id_rejects_invalid_idwew_shape(value: str) -> None:
    assert is_valid_fa3_internal_id(value) is False


@pytest.mark.parametrize(
    "value",
    [
        "1234567890",
        "123-456-78-90",
    ],
)
def test_is_valid_fa3_nip_accepts_lexical_shape(value: str) -> None:
    assert is_valid_fa3_nip(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "0000000000",
        "12345",
        "12345678901",
        "ABCDEFGHIJ",
    ],
)
def test_is_valid_fa3_nip_rejects_invalid_lexical_shape(value: str) -> None:
    assert is_valid_fa3_nip(value) is False


@pytest.mark.parametrize(
    "value",
    [
        "DE123456789",
        "PL1234567890",
        "XIABC+*123",
    ],
)
def test_is_valid_fa3_eu_vat_id_accepts_schema_shape(value: str) -> None:
    assert is_valid_fa3_eu_vat_id(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "US123456789",
        "DE1234567890123",
        "DEabc123",
        "D",
    ],
)
def test_is_valid_fa3_eu_vat_id_rejects_invalid_schema_shape(value: str) -> None:
    assert is_valid_fa3_eu_vat_id(value) is False


@pytest.mark.parametrize("value", ["PL", "DE", "US"])
def test_is_valid_fa3_country_code_accepts_schema_country(value: str) -> None:
    assert is_valid_fa3_country_code(value) is True


@pytest.mark.parametrize("value", ["XX", ""])
def test_is_valid_fa3_country_code_rejects_invalid_country(value: str) -> None:
    assert is_valid_fa3_country_code(value) is False


@pytest.mark.parametrize("value", ["ALT-7788", "X" * 50])
def test_is_valid_fa3_other_id_accepts_schema_length(value: str) -> None:
    assert is_valid_fa3_other_id(value) is True


@pytest.mark.parametrize("value", ["", "X" * 51])
def test_is_valid_fa3_other_id_rejects_invalid_schema_length(value: str) -> None:
    assert is_valid_fa3_other_id(value) is False
