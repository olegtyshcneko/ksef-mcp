from __future__ import annotations

import re

IPKSEF_PATTERN = re.compile(r"^[0-9]{3}[A-Za-z0-9]{10}$")
PAYMENT_LINK_PATTERN = re.compile(
    r"^(https?)://([a-zA-Z0-9][a-zA-Z0-9-]*\.)+[a-zA-Z]{2,}"
    r"(:[0-9]{1,5})?(/[^\s?#]*)?\?([^#\s]*&)?"
    r"IPKSeF=(?P<ipksef>[0-9]{3}[A-Za-z0-9]{10})(&[^#\s]*)?(#.*)?$"
)


def is_valid_ipksef(value: str) -> bool:
    return IPKSEF_PATTERN.fullmatch(value) is not None


def payment_link_ipksef(value: str) -> str | None:
    match = PAYMENT_LINK_PATTERN.fullmatch(value)
    if match is None:
        return None
    return match.group("ipksef")
