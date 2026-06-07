from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from lxml import etree
from pydantic import BaseModel

from ksef_mcp.identifiers import normalize_nip


class NipValidationOutput(BaseModel):
    nip: str
    checksum_valid: bool
    status: str | None = None


class XmlValidationError(BaseModel):
    line: int | None
    message: str


class Fa3XmlValidationOutput(BaseModel):
    valid: bool
    errors: list[XmlValidationError]


def fa3_schema_path() -> Path:
    return (
        Path(__file__).resolve().parents[1]
        / "schemas"
        / "fa3"
        / "1-0E"
        / "definitions"
        / "schemat.xsd"
    )


@lru_cache(maxsize=1)
def _fa3_schema() -> etree.XMLSchema:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    schema_doc = etree.parse(str(fa3_schema_path()), parser)
    return etree.XMLSchema(schema_doc)


def is_valid_nip(nip: str) -> bool:
    digits = normalize_nip(nip)
    if len(digits) != 10:
        return False
    weights = [6, 5, 7, 2, 3, 4, 5, 6, 7]
    checksum = (
        sum(int(digit) * weight for digit, weight in zip(digits[:9], weights, strict=True)) % 11
    )
    return checksum != 10 and checksum == int(digits[9])


async def ksef_validate_nip(nip: str) -> NipValidationOutput:
    normalized = normalize_nip(nip)
    return NipValidationOutput(nip=normalized, checksum_valid=is_valid_nip(normalized))


async def ksef_validate_fa3_xml(xml: str) -> Fa3XmlValidationOutput:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        doc = etree.fromstring(xml.encode("utf-8"), parser)
    except etree.XMLSyntaxError as exc:
        return Fa3XmlValidationOutput(
            valid=False,
            errors=[
                XmlValidationError(
                    line=exc.position[0] if exc.position else None,
                    message=str(exc),
                )
            ],
        )

    schema = _fa3_schema()
    valid = schema.validate(doc)
    if valid:
        return Fa3XmlValidationOutput(valid=True, errors=[])

    error_log = cast(Iterable[Any], schema.error_log)
    return Fa3XmlValidationOutput(
        valid=False,
        errors=[
            XmlValidationError(line=entry.line or None, message=entry.message)
            for entry in error_log
        ],
    )
