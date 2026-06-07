from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from ksef_mcp.config import Settings

SUPPORTED_NBP_TABLES = {"A", "B", "C"}
SUPPORTED_AVERAGE_NBP_TABLES = {"A", "B"}
ExchangeRateBasisType = Literal[
    "sale_date",
    "tax_obligation_date",
    "invoice_issue_before_tax_obligation",
]

BASIS_LEGAL_CONTEXT: dict[ExchangeRateBasisType, str] = {
    "sale_date": (
        "Art. 19a ustawy o VAT generally ties the tax obligation to delivery of "
        "goods or performance of services; art. 31a ust. 1 then uses the NBP "
        "average rate from the last business day before that obligation date. "
        "Confirm that no special VAT obligation rule applies."
    ),
    "tax_obligation_date": (
        "Art. 31a ust. 1 ustawy o VAT uses the NBP average rate from the last "
        "business day before the VAT obligation date."
    ),
    "invoice_issue_before_tax_obligation": (
        "Art. 31a ust. 2 ustawy o VAT uses the NBP average rate from the last "
        "business day before the invoice issue date when the invoice is issued "
        "before the VAT obligation arises."
    ),
}


class LookupExchangeRateInput(BaseModel):
    currency: str
    target_date: date
    table: str = "A"
    max_lookback_days: int = Field(default=7, ge=1, le=93)


class LookupExchangeRateOutput(BaseModel):
    ok: bool
    currency: str
    target_date: date
    table: str | None = None
    rate: str | None = None
    rate_kind: str | None = None
    bid_rate: str | None = None
    ask_rate: str | None = None
    table_no: str | None = None
    effective_date: date | None = None
    source: str = "NBP"
    source_url: str | None = None
    lookup_mode: str | None = None
    requires_user_confirmation: bool = True
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None


class ExchangeRateBasisInput(BaseModel):
    currency: str
    basis_date: date
    basis_type: ExchangeRateBasisType
    table: str = "A"
    max_lookback_days: int = Field(default=7, ge=1, le=93)


class ExchangeRateBasisOutput(BaseModel):
    ok: bool
    currency: str
    basis_date: date
    basis_type: ExchangeRateBasisType
    target_date: date
    table: str | None = None
    rate: str | None = None
    rate_kind: str | None = None
    table_no: str | None = None
    effective_date: date | None = None
    source: str = "NBP"
    source_url: str | None = None
    lookup_mode: str | None = None
    confirmed_basis: str | None = None
    legal_basis: str
    requires_user_confirmation: bool = True
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None


async def ksef_lookup_exchange_rate(
    *,
    input: LookupExchangeRateInput,
    settings: Settings,
) -> LookupExchangeRateOutput:
    currency = input.currency.strip().upper()
    table = input.table.strip().upper()

    if currency == "PLN":
        return LookupExchangeRateOutput(
            ok=True,
            currency="PLN",
            target_date=input.target_date,
            rate="1",
            rate_kind="identity",
            source="local",
            lookup_mode="identity",
            requires_user_confirmation=False,
        )

    if table not in SUPPORTED_NBP_TABLES:
        return LookupExchangeRateOutput(
            ok=False,
            currency=currency,
            target_date=input.target_date,
            table=table,
            error_code="unsupported_nbp_table",
            message="NBP table must be one of A, B, or C.",
        )

    base_url = settings.nbp_api_base_url.rstrip("/")
    exact_path = f"/exchangerates/rates/{table}/{currency}/{input.target_date.isoformat()}/"
    start_date = input.target_date - timedelta(days=input.max_lookback_days)
    fallback_path = (
        f"/exchangerates/rates/{table}/{currency}/"
        f"{start_date.isoformat()}/{input.target_date.isoformat()}/"
    )

    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        exact_response = await client.get(exact_path, params={"format": "json"})
        source_url = str(exact_response.request.url)
        if exact_response.status_code == 200:
            return _output_from_nbp_payload(
                exact_response.json(),
                currency=currency,
                target_date=input.target_date,
                source_url=source_url,
                lookup_mode="exact_date",
                warnings=[],
            )
        if exact_response.status_code != 404:
            return _http_error_output(
                response=exact_response,
                currency=currency,
                target_date=input.target_date,
                table=table,
            )

        fallback_response = await client.get(fallback_path, params={"format": "json"})
        fallback_source_url = str(fallback_response.request.url)
        if fallback_response.status_code != 200:
            return _http_error_output(
                response=fallback_response,
                currency=currency,
                target_date=input.target_date,
                table=table,
            )
        return _latest_on_or_before_output(
            fallback_response.json(),
            currency=currency,
            target_date=input.target_date,
            source_url=fallback_source_url,
        )


def _latest_on_or_before_output(
    payload: dict[str, Any],
    *,
    currency: str,
    target_date: date,
    source_url: str,
) -> LookupExchangeRateOutput:
    rates = _rates(payload)
    candidates: list[tuple[date, dict[str, Any]]] = []
    for rate in rates:
        effective_date = _effective_date(rate)
        if effective_date is not None and effective_date <= target_date:
            candidates.append((effective_date, rate))
    if not candidates:
        return LookupExchangeRateOutput(
            ok=False,
            currency=currency,
            target_date=target_date,
            table=_optional_str(payload.get("table")),
            source_url=source_url,
            error_code="nbp_rate_not_found",
            message="NBP returned no rate on or before target_date within the configured lookback.",
        )

    selected = max(candidates, key=lambda item: item[0])[1]
    return _output_from_nbp_payload(
        {**payload, "rates": [selected]},
        currency=currency,
        target_date=target_date,
        source_url=source_url,
        lookup_mode="latest_on_or_before",
        warnings=[
            "NBP had no table for target_date; returned latest table on or before target_date."
        ],
    )


def _output_from_nbp_payload(
    payload: dict[str, Any],
    *,
    currency: str,
    target_date: date,
    source_url: str,
    lookup_mode: str,
    warnings: list[str],
) -> LookupExchangeRateOutput:
    rates = _rates(payload)
    if not rates:
        return LookupExchangeRateOutput(
            ok=False,
            currency=currency,
            target_date=target_date,
            table=_optional_str(payload.get("table")),
            source_url=source_url,
            error_code="nbp_rate_not_found",
            message="NBP response did not include any rates.",
        )

    rate = rates[0]
    table = _optional_str(payload.get("table"))
    mid = _decimal_str(rate.get("mid"))
    bid = _decimal_str(rate.get("bid"))
    ask = _decimal_str(rate.get("ask"))
    return LookupExchangeRateOutput(
        ok=True,
        currency=currency,
        target_date=target_date,
        table=table,
        rate=mid,
        rate_kind="mid" if mid is not None else "bid_ask",
        bid_rate=bid,
        ask_rate=ask,
        table_no=_optional_str(rate.get("no")),
        effective_date=_effective_date(rate),
        source="NBP",
        source_url=source_url,
        lookup_mode=lookup_mode,
        requires_user_confirmation=True,
        warnings=warnings,
    )


def _http_error_output(
    *,
    response: httpx.Response,
    currency: str,
    target_date: date,
    table: str,
) -> LookupExchangeRateOutput:
    return LookupExchangeRateOutput(
        ok=False,
        currency=currency,
        target_date=target_date,
        table=table,
        source_url=str(response.request.url),
        error_code="nbp_lookup_failed",
        message=f"NBP lookup failed with HTTP {response.status_code}: {response.text}",
    )


async def ksef_advise_exchange_rate_basis(
    *,
    input: ExchangeRateBasisInput,
    settings: Settings,
) -> ExchangeRateBasisOutput:
    currency = input.currency.strip().upper()
    table = input.table.strip().upper()
    target_date = _prior_business_day(input.basis_date)
    legal_basis = BASIS_LEGAL_CONTEXT[input.basis_type]

    if currency == "PLN":
        return ExchangeRateBasisOutput(
            ok=True,
            currency="PLN",
            basis_date=input.basis_date,
            basis_type=input.basis_type,
            target_date=target_date,
            rate="1",
            rate_kind="identity",
            source="local",
            lookup_mode="identity",
            confirmed_basis="PLN invoice; no foreign-currency exchange-rate basis is required.",
            legal_basis=legal_basis,
            requires_user_confirmation=False,
        )

    if table not in SUPPORTED_AVERAGE_NBP_TABLES:
        return ExchangeRateBasisOutput(
            ok=False,
            currency=currency,
            basis_date=input.basis_date,
            basis_type=input.basis_type,
            target_date=target_date,
            table=table,
            legal_basis=legal_basis,
            error_code="unsupported_nbp_average_table",
            message="VAT exchange-rate basis suggestions use NBP average-rate tables A or B.",
        )

    lookup = await ksef_lookup_exchange_rate(
        input=LookupExchangeRateInput(
            currency=currency,
            target_date=target_date,
            table=table,
            max_lookback_days=input.max_lookback_days,
        ),
        settings=settings,
    )

    if not lookup.ok:
        return ExchangeRateBasisOutput(
            ok=False,
            currency=lookup.currency,
            basis_date=input.basis_date,
            basis_type=input.basis_type,
            target_date=target_date,
            table=lookup.table or table,
            source=lookup.source,
            source_url=lookup.source_url,
            lookup_mode=lookup.lookup_mode,
            legal_basis=legal_basis,
            warnings=lookup.warnings,
            error_code=lookup.error_code,
            message=lookup.message,
        )

    return ExchangeRateBasisOutput(
        ok=True,
        currency=lookup.currency,
        basis_date=input.basis_date,
        basis_type=input.basis_type,
        target_date=target_date,
        table=lookup.table,
        rate=lookup.rate,
        rate_kind=lookup.rate_kind,
        table_no=lookup.table_no,
        effective_date=lookup.effective_date,
        source=lookup.source,
        source_url=lookup.source_url,
        lookup_mode=lookup.lookup_mode,
        confirmed_basis=_confirmed_basis(
            basis_type=input.basis_type,
            basis_date=input.basis_date,
            target_date=target_date,
            effective_date=lookup.effective_date,
            table_no=lookup.table_no,
        ),
        legal_basis=legal_basis,
        requires_user_confirmation=True,
        warnings=_basis_warnings(
            basis_type=input.basis_type,
            target_date=target_date,
            effective_date=lookup.effective_date,
            lookup_warnings=lookup.warnings,
        ),
    )


def _prior_business_day(value: date) -> date:
    candidate = value - timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate -= timedelta(days=1)
    return candidate


def _confirmed_basis(
    *,
    basis_type: ExchangeRateBasisType,
    basis_date: date,
    target_date: date,
    effective_date: date | None,
    table_no: str | None,
) -> str:
    basis_label = basis_type.replace("_", " ")
    table_label = f" table {table_no}" if table_no else ""
    effective_label = (
        f"NBP average-rate{table_label} effective {effective_date.isoformat()}"
        if effective_date is not None
        else f"NBP average-rate table targeted for {target_date.isoformat()}"
    )
    return (
        f"Confirmed {effective_label}; selected for {basis_label} "
        f"{basis_date.isoformat()} under VAT Act art. 31a, using the last business "
        f"day before the basis date ({target_date.isoformat()})."
    )


def _basis_warnings(
    *,
    basis_type: ExchangeRateBasisType,
    target_date: date,
    effective_date: date | None,
    lookup_warnings: list[str],
) -> list[str]:
    warnings = list(lookup_warnings)
    if basis_type == "sale_date":
        warnings.append(
            "sale_date is treated as the VAT obligation date only under the general rule; "
            "confirm that no special tax-obligation rule applies."
        )
    if effective_date is not None and effective_date != target_date:
        warnings.append(
            "The computed prior business day had no NBP table; using the latest NBP "
            "average-rate table on or before that date."
        )
    return warnings


def _rates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rates = payload.get("rates")
    return [rate for rate in rates if isinstance(rate, dict)] if isinstance(rates, list) else []


def _effective_date(rate: dict[str, Any]) -> date | None:
    value = rate.get("effectiveDate")
    if not isinstance(value, str):
        return None
    return date.fromisoformat(value)


def _decimal_str(value: object) -> str | None:
    if value is None:
        return None
    return str(Decimal(str(value)))


def _optional_str(value: object) -> str | None:
    return str(value) if value is not None else None
