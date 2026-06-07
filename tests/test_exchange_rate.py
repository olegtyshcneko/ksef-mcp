from datetime import date
from pathlib import Path

import pytest
import respx
from httpx import Response

from ksef_mcp.config import Settings
from ksef_mcp.tools.exchange import (
    ExchangeRateBasisInput,
    LookupExchangeRateInput,
    ksef_advise_exchange_rate_basis,
    ksef_lookup_exchange_rate,
)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "ksef_nip": "1234567890",
        "ksef_token": "secret",
        "ksef_ledger_db_path": tmp_path / "state.sqlite3",
    }
    values.update(overrides)
    return Settings(**values)


@respx.mock
@pytest.mark.asyncio
async def test_lookup_exchange_rate_fetches_exact_nbp_table_rate(tmp_path: Path) -> None:
    route = respx.get(
        "https://api.nbp.pl/api/exchangerates/rates/A/EUR/2026-06-05/"
    ).mock(
        return_value=Response(
            200,
            json={
                "table": "A",
                "currency": "euro",
                "code": "EUR",
                "rates": [
                    {
                        "no": "107/A/NBP/2026",
                        "effectiveDate": "2026-06-05",
                        "mid": 4.2534,
                    }
                ],
            },
        )
    )

    result = await ksef_lookup_exchange_rate(
        input=LookupExchangeRateInput(currency="eur", target_date=date(2026, 6, 5)),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.currency == "EUR"
    assert result.table == "A"
    assert result.rate == "4.2534"
    assert result.rate_kind == "mid"
    assert result.table_no == "107/A/NBP/2026"
    assert result.effective_date == date(2026, 6, 5)
    assert result.source_url == str(route.calls[0].request.url)
    assert result.requires_user_confirmation is True


@respx.mock
@pytest.mark.asyncio
async def test_lookup_exchange_rate_falls_back_to_latest_prior_table(
    tmp_path: Path,
) -> None:
    exact = respx.get(
        "https://api.nbp.pl/api/exchangerates/rates/A/USD/2026-06-06/"
    ).mock(return_value=Response(404, text="404 NotFound"))
    range_lookup = respx.get(
        "https://api.nbp.pl/api/exchangerates/rates/A/USD/2026-05-30/2026-06-06/"
    ).mock(
        return_value=Response(
            200,
            json={
                "table": "A",
                "currency": "dolar amerykanski",
                "code": "USD",
                "rates": [
                    {
                        "no": "107/A/NBP/2026",
                        "effectiveDate": "2026-06-05",
                        "mid": 3.7142,
                    },
                    {
                        "no": "106/A/NBP/2026",
                        "effectiveDate": "2026-06-04",
                        "mid": 3.7001,
                    },
                ],
            },
        )
    )

    result = await ksef_lookup_exchange_rate(
        input=LookupExchangeRateInput(currency="USD", target_date=date(2026, 6, 6)),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.rate == "3.7142"
    assert result.effective_date == date(2026, 6, 5)
    assert result.lookup_mode == "latest_on_or_before"
    assert exact.called
    assert range_lookup.called
    assert result.warnings == [
        "NBP had no table for target_date; returned latest table on or before target_date."
    ]


@pytest.mark.asyncio
async def test_lookup_exchange_rate_short_circuits_pln(tmp_path: Path) -> None:
    result = await ksef_lookup_exchange_rate(
        input=LookupExchangeRateInput(currency="PLN", target_date=date(2026, 6, 5)),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.currency == "PLN"
    assert result.rate == "1"
    assert result.source == "local"
    assert result.requires_user_confirmation is False


@pytest.mark.asyncio
async def test_lookup_exchange_rate_rejects_invalid_table(tmp_path: Path) -> None:
    result = await ksef_lookup_exchange_rate(
        input=LookupExchangeRateInput.model_validate(
            {"currency": "EUR", "target_date": "2026-06-05", "table": "D"}
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "unsupported_nbp_table"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_exchange_rate_reports_nbp_http_errors(tmp_path: Path) -> None:
    respx.get("https://api.nbp.pl/api/exchangerates/rates/A/EUR/2026-06-05/").mock(
        return_value=Response(500, text="server error")
    )

    result = await ksef_lookup_exchange_rate(
        input=LookupExchangeRateInput(currency="EUR", target_date=date(2026, 6, 5)),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "nbp_lookup_failed"
    assert "500" in (result.message or "")


@pytest.mark.asyncio
async def test_advise_exchange_rate_basis_uses_prior_table_not_same_day(
    tmp_path: Path,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        same_day = router.get(
            "https://api.nbp.pl/api/exchangerates/rates/A/EUR/2026-06-05/"
        ).mock(
            return_value=Response(
                200,
                json={
                    "table": "A",
                    "currency": "euro",
                    "code": "EUR",
                    "rates": [
                        {
                            "no": "108/A/NBP/2026",
                            "effectiveDate": "2026-06-05",
                            "mid": 9.9999,
                        }
                    ],
                },
            )
        )
        prior_day = router.get(
            "https://api.nbp.pl/api/exchangerates/rates/A/EUR/2026-06-04/"
        ).mock(
            return_value=Response(
                200,
                json={
                    "table": "A",
                    "currency": "euro",
                    "code": "EUR",
                    "rates": [
                        {
                            "no": "107/A/NBP/2026",
                            "effectiveDate": "2026-06-04",
                            "mid": 4.2534,
                        }
                    ],
                },
            )
        )

        result = await ksef_advise_exchange_rate_basis(
            input=ExchangeRateBasisInput(
                currency="EUR",
                basis_date=date(2026, 6, 5),
                basis_type="tax_obligation_date",
            ),
            settings=make_settings(tmp_path),
        )

    assert result.ok is True
    assert result.target_date == date(2026, 6, 4)
    assert result.rate == "4.2534"
    assert result.table_no == "107/A/NBP/2026"
    assert result.effective_date == date(2026, 6, 4)
    assert result.source == "NBP"
    assert result.confirmed_basis is not None
    assert "tax obligation date 2026-06-05" in result.confirmed_basis
    assert prior_day.called
    assert not same_day.called


@respx.mock
@pytest.mark.asyncio
async def test_advise_exchange_rate_basis_falls_back_when_prior_business_day_has_no_table(
    tmp_path: Path,
) -> None:
    exact = respx.get(
        "https://api.nbp.pl/api/exchangerates/rates/A/USD/2026-05-01/"
    ).mock(return_value=Response(404, text="404 NotFound"))
    range_lookup = respx.get(
        "https://api.nbp.pl/api/exchangerates/rates/A/USD/2026-04-24/2026-05-01/"
    ).mock(
        return_value=Response(
            200,
            json={
                "table": "A",
                "currency": "dolar amerykanski",
                "code": "USD",
                "rates": [
                    {
                        "no": "084/A/NBP/2026",
                        "effectiveDate": "2026-04-30",
                        "mid": 3.7142,
                    }
                ],
            },
        )
    )

    result = await ksef_advise_exchange_rate_basis(
        input=ExchangeRateBasisInput(
            currency="USD",
            basis_date=date(2026, 5, 4),
            basis_type="invoice_issue_before_tax_obligation",
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.target_date == date(2026, 5, 1)
    assert result.effective_date == date(2026, 4, 30)
    assert result.rate == "3.7142"
    assert result.confirmed_basis is not None
    assert "invoice issue before tax obligation 2026-05-04" in result.confirmed_basis
    assert any("latest NBP average-rate table" in warning for warning in result.warnings)
    assert exact.called
    assert range_lookup.called
