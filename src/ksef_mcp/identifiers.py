from __future__ import annotations

import re

from ksef2.infra.schema.fa3.models.kody_krajow_v10_0_e import TkodKraju
from ksef2.infra.schema.fa3.models.schemat import TkodyKrajowUe

FA3_EU_VAT_NUMBER_PATTERN = re.compile(r"^[0-9A-Z+*]{1,12}$")
FA3_INTERNAL_ID_PATTERN = re.compile(r"^[1-9]((\d[1-9])|([1-9]\d))\d{7}-\d{5}$")
FA3_NIP_PATTERN = re.compile(r"^[1-9]((\d[1-9])|([1-9]\d))\d{7}$")
FA3_OTHER_ID_MAX_LENGTH = 50


def normalize_nip(nip: str) -> str:
    return "".join(char for char in nip if char.isdigit())


def is_valid_fa3_internal_id(value: str) -> bool:
    """Return whether value matches FA(3) Podmiot3 IDWew lexical shape."""
    return bool(FA3_INTERNAL_ID_PATTERN.fullmatch(value))


def is_valid_fa3_nip(value: str) -> bool:
    """Return whether value matches FA(3) NIP lexical shape after normalization."""
    return bool(FA3_NIP_PATTERN.fullmatch(normalize_nip(value)))


def is_valid_fa3_country_code(value: str) -> bool:
    """Return whether value is a country code accepted by the FA(3) schema."""
    return value.upper() in TkodKraju.__members__


def is_valid_fa3_eu_vat_id(value: str) -> bool:
    """Return whether value matches FA(3) Podmiot3 KodUE/NrVatUE shape."""
    if len(value) < 3:
        return False
    prefix = value[:2].upper()
    number = value[2:]
    return (
        prefix in TkodyKrajowUe.__members__
        and FA3_EU_VAT_NUMBER_PATTERN.fullmatch(number) is not None
    )


def is_valid_fa3_other_id(value: str) -> bool:
    """Return whether value matches FA(3) Podmiot3 NrID length."""
    return 1 <= len(value) <= FA3_OTHER_ID_MAX_LENGTH
