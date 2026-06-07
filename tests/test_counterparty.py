from datetime import date
from pathlib import Path

import pytest
import respx
from httpx import Response

from ksef_mcp.config import Settings
from ksef_mcp.storage import Storage
from ksef_mcp.tools.counterparty import (
    LookupCounterpartyInput,
    ksef_lookup_counterparty,
)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "ksef_nip": "5260250274",
        "ksef_token": "secret",
        "ksef_ledger_db_path": tmp_path / "state.sqlite3",
    }
    values.update(overrides)
    return Settings(**values)


def _gus_login_response(sid: str) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">
  <s:Body>
    <ZalogujResponse xmlns="http://CIS/BIR/PUBL/2014/07">
      <ZalogujResult>{sid}</ZalogujResult>
    </ZalogujResponse>
  </s:Body>
</s:Envelope>"""


def _gus_search_response(result_xml: str) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">
  <s:Body>
    <DaneSzukajPodmiotyResponse xmlns="http://CIS/BIR/PUBL/2014/07">
      <DaneSzukajPodmiotyResult><![CDATA[{result_xml}]]></DaneSzukajPodmiotyResult>
    </DaneSzukajPodmiotyResponse>
  </s:Body>
</s:Envelope>"""


def _gus_logout_response() -> str:
    return """<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">
  <s:Body>
    <WylogujResponse xmlns="http://CIS/BIR/PUBL/2014/07">
      <WylogujResult>true</WylogujResult>
    </WylogujResponse>
  </s:Body>
</s:Envelope>"""


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_mf_vat_subject_by_nip(tmp_path: Path) -> None:
    route = respx.get("https://wl-api.mf.gov.pl/api/search/nip/5260250274").mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "subject": {
                        "name": "MINISTERSTWO FINANSOW",
                        "nip": "5260250274",
                        "regon": "000002217",
                        "krs": "0000000000",
                        "statusVat": "Czynny",
                        "residenceAddress": "ul. Swietokrzyska 12, 00-916 Warszawa",
                        "workingAddress": "ul. Swietokrzyska 12, 00-916 Warszawa",
                        "accountNumbers": ["10101010101010101010101010"],
                        "hasVirtualAccounts": False,
                    },
                    "requestDateTime": "2026-06-05T12:00:00",
                    "requestId": "abc-123",
                }
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="526-025-02-74",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.requires_user_confirmation is True
    assert result.confidence == 0.95
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.name == "MINISTERSTWO FINANSOW"
    assert candidate.nip == "5260250274"
    assert candidate.status_vat == "Czynny"
    assert candidate.account_numbers == ["10101010101010101010101010"]
    assert candidate.source == "MF_VAT_WHITELIST"
    assert result.sources[0].request_id == "abc-123"
    assert result.sources[0].source_url == str(route.calls[0].request.url)


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_verifies_bank_account_by_nip(tmp_path: Path) -> None:
    respx.get("https://wl-api.mf.gov.pl/api/search/nip/5260250274").mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "subject": {
                        "name": "MINISTERSTWO FINANSOW",
                        "nip": "5260250274",
                        "statusVat": "Czynny",
                    },
                    "requestDateTime": "2026-06-05T12:00:00",
                    "requestId": "subject-123",
                }
            },
        )
    )
    check_route = respx.get(
        "https://wl-api.mf.gov.pl/api/check/nip/5260250274/bank-account/"
        "10101010101010101010101010"
    ).mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "accountAssigned": "TAK",
                    "requestDateTime": "2026-06-05T12:00:01",
                    "requestId": "account-123",
                }
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="5260250274",
            bank_account="10 1010 1010 1010 1010 1010 1010",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.bank_account_verification is not None
    assert result.bank_account_verification.account_assigned == "TAK"
    assert result.bank_account_verification.assigned is True
    assert result.bank_account_verification.bank_account == "10101010101010101010101010"
    assert result.bank_account_verification.request_id == "account-123"
    assert result.bank_account_verification.source_url == str(check_route.calls[0].request.url)
    assert len(result.sources) == 2
    assert result.sources[1].lookup_key == "bank_account"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_invalid_bank_account_before_http(
    tmp_path: Path,
) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="5260250274",
            bank_account="123",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "invalid_bank_account"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reports_bank_account_check_error(tmp_path: Path) -> None:
    respx.get("https://wl-api.mf.gov.pl/api/search/nip/5260250274").mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "subject": {"name": "MINISTERSTWO FINANSOW", "nip": "5260250274"},
                    "requestDateTime": "2026-06-05T12:00:00",
                    "requestId": "subject-123",
                }
            },
        )
    )
    respx.get(
        "https://wl-api.mf.gov.pl/api/check/nip/5260250274/bank-account/"
        "10101010101010101010101010"
    ).mock(
        return_value=Response(
            400,
            json={"code": "WL-120", "message": "Niepoprawny rachunek"},
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="5260250274",
            bank_account="10101010101010101010101010",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "mf_vat_bank_account_check_failed"
    assert "WL-120" in (result.message or "")


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_mf_vat_subject_by_regon(tmp_path: Path) -> None:
    respx.get("https://wl-api.mf.gov.pl/api/search/regon/000002217").mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "subject": {
                        "name": "MINISTERSTWO FINANSOW",
                        "nip": "5260250274",
                        "regon": "000002217",
                        "statusVat": "Czynny",
                    },
                    "requestDateTime": "2026-06-05T12:00:00",
                    "requestId": "regon-123",
                }
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="REGON",
            identifier_value="000002217",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.candidates[0].regon == "000002217"
    assert result.sources[0].lookup_key == "regon"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_krs_open_api_subject(tmp_path: Path) -> None:
    route = respx.get(
        "https://api-krs.ms.gov.pl/api/krs/OdpisAktualny/0000402267"
    ).mock(
        return_value=Response(
            200,
            json={
                "odpis": {
                    "naglowekA": {
                        "numerKRS": "0000402267",
                        "dataCzasOdpisu": "06.06.2026 19:26:21",
                        "stanZDnia": "20.11.2025",
                        "dataRejestracjiWKRS": "17.11.2011",
                        "stanPozycji": 1,
                    },
                    "dane": {
                        "dzial1": {
                            "danePodmiotu": {
                                "formaPrawna": "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ",
                                "identyfikatory": {
                                    "regon": "14588316800000",
                                    "nip": "7010324630",
                                },
                                "nazwa": (
                                    "AUDIOTEKA GROUP SPÓŁKA Z OGRANICZONĄ "
                                    "ODPOWIEDZIALNOŚCIĄ"
                                ),
                            },
                            "siedzibaIAdres": {
                                "adres": {
                                    "ulica": "UL. ŻWIRKI I WIGURY",
                                    "nrDomu": "16",
                                    "miejscowosc": "WARSZAWA",
                                    "kodPocztowy": "02-092",
                                    "poczta": "WARSZAWA",
                                    "kraj": "POLSKA",
                                }
                            },
                        }
                    },
                }
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="KRS",
            identifier_value="40-2267",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.requires_user_confirmation is True
    assert result.confidence == 0.9
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.name == "AUDIOTEKA GROUP SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ"
    assert candidate.krs == "0000402267"
    assert candidate.nip == "7010324630"
    assert candidate.regon == "14588316800000"
    assert candidate.legal_form == "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ"
    assert candidate.krs_status == "1"
    assert candidate.address == "UL. ŻWIRKI I WIGURY 16, 02-092 WARSZAWA, POLSKA"
    assert candidate.source == "KRS_OPEN_API"
    assert result.sources[0].source == "KRS_OPEN_API"
    assert result.sources[0].lookup_key == "krs"
    assert result.sources[0].lookup_value == "0000402267"
    assert result.sources[0].request_date_time == "06.06.2026 19:26:21"
    assert route.calls[0].request.url.params["rejestr"] == "P"
    assert route.calls[0].request.url.params["format"] == "json"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_invalid_krs_before_http(tmp_path: Path) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="KRS",
            identifier_value="12345678901",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "invalid_krs"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_krs_bank_account_check(tmp_path: Path) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="KRS",
            identifier_value="0000402267",
            bank_account="10101010101010101010101010",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "krs_bank_account_check_unsupported"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reports_krs_not_found(tmp_path: Path) -> None:
    respx.get("https://api-krs.ms.gov.pl/api/krs/OdpisAktualny/0000402267").mock(
        return_value=Response(404, json={"message": "not found"})
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="KRS",
            identifier_value="0000402267",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.candidates == []
    assert result.error_code == "krs_not_found"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reports_krs_service_error(tmp_path: Path) -> None:
    respx.get("https://api-krs.ms.gov.pl/api/krs/OdpisAktualny/0000402267").mock(
        return_value=Response(503, text="Service unavailable")
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="KRS",
            identifier_value="0000402267",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "krs_lookup_failed"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_gus_lookup_without_api_key(
    tmp_path: Path,
) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_REGON",
            identifier_value="000331501",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "gus_bir_api_key_missing"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_gus_bir_subject_by_regon(
    tmp_path: Path,
) -> None:
    route = respx.post(
        "https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc"
    ).mock(
        side_effect=[
            Response(200, text=_gus_login_response("12345678901234567890")),
            Response(
                200,
                text=_gus_search_response(
                    """<root>
  <dane>
    <Regon>000331501</Regon>
    <Nip>5261040828</Nip>
    <StatusNip/>
    <Nazwa>GŁÓWNY URZĄD STATYSTYCZNY</Nazwa>
    <Wojewodztwo>MAZOWIECKIE</Wojewodztwo>
    <Powiat>WARSZAWA</Powiat>
    <Gmina>ŚRÓDMIEŚCIE</Gmina>
    <Miejscowosc>WARSZAWA</Miejscowosc>
    <KodPocztowy>00-925</KodPocztowy>
    <Ulica>AL. NIEPODLEGŁOŚCI</Ulica>
    <NrNieruchomosci>208</NrNieruchomosci>
    <NrLokalu/>
    <Typ>P</Typ>
    <SilosID>6</SilosID>
    <DataZakonczeniaDzialalnosci/>
    <MiejscowoscPoczty>WARSZAWA</MiejscowoscPoczty>
  </dane>
</root>"""
                ),
            ),
            Response(200, text=_gus_logout_response()),
        ]
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_REGON",
            identifier_value="000331501",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(
            tmp_path,
            gus_regon_api_key="abcde12345abcde12345",
        ),
    )

    assert result.ok is True
    assert result.requires_user_confirmation is True
    assert result.confidence == 0.9
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.name == "GŁÓWNY URZĄD STATYSTYCZNY"
    assert candidate.nip == "5261040828"
    assert candidate.regon == "000331501"
    assert candidate.address == "AL. NIEPODLEGŁOŚCI 208, 00-925 WARSZAWA, POLSKA"
    assert candidate.legal_form == "P"
    assert candidate.source == "GUS_BIR_REGON"
    assert result.sources[0].source == "GUS_BIR_REGON"
    assert result.sources[0].lookup_key == "regon"
    assert result.sources[0].lookup_value == "000331501"
    assert result.sources[0].source_url == str(route.calls[1].request.url)
    assert len(route.calls) == 3
    assert route.calls[1].request.headers["sid"] == "12345678901234567890"
    assert b"<dat:Regon>000331501</dat:Regon>" in route.calls[1].request.content


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_gus_bir_subject_by_nip(
    tmp_path: Path,
) -> None:
    route = respx.post(
        "https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc"
    ).mock(
        side_effect=[
            Response(200, text=_gus_login_response("12345678901234567890")),
            Response(
                200,
                text=_gus_search_response(
                    """<root>
  <dane>
    <Regon>000331501</Regon>
    <Nip>5261040828</Nip>
    <Nazwa>GŁÓWNY URZĄD STATYSTYCZNY</Nazwa>
    <Miejscowosc>WARSZAWA</Miejscowosc>
  </dane>
</root>"""
                ),
            ),
            Response(200, text=_gus_logout_response()),
        ]
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_NIP",
            identifier_value="5261040828",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(
            tmp_path,
            gus_regon_api_key="abcde12345abcde12345",
        ),
    )

    assert result.ok is True
    assert result.candidates[0].regon == "000331501"
    assert result.sources[0].lookup_key == "nip"
    assert b"<dat:Nip>5261040828</dat:Nip>" in route.calls[1].request.content


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_uses_durable_cache_for_same_gus_lookup(
    tmp_path: Path,
) -> None:
    storage = Storage(tmp_path / "state.sqlite3")
    route = respx.post(
        "https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc"
    ).mock(
        side_effect=[
            Response(200, text=_gus_login_response("12345678901234567890")),
            Response(
                200,
                text=_gus_search_response(
                    """<root>
  <dane>
    <Regon>000331501</Regon>
    <Nip>5261040828</Nip>
    <Nazwa>GŁÓWNY URZĄD STATYSTYCZNY</Nazwa>
  </dane>
</root>"""
                ),
            ),
            Response(200, text=_gus_logout_response()),
        ]
    )
    input_data = LookupCounterpartyInput(
        identifier_type="GUS_REGON",
        identifier_value="000331501",
        as_of_date=date(2026, 6, 6),
    )
    settings = make_settings(
        tmp_path,
        gus_regon_api_key="abcde12345abcde12345",
    )

    first = await ksef_lookup_counterparty(
        input=input_data,
        settings=settings,
        storage=storage,
    )
    second = await ksef_lookup_counterparty(
        input=input_data,
        settings=settings,
        storage=Storage(tmp_path / "state.sqlite3"),
    )

    assert first.ok is True
    assert second.ok is True
    assert second.candidates[0].name == "GŁÓWNY URZĄD STATYSTYCZNY"
    assert len(route.calls) == 3


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reports_gus_bir_not_found(
    tmp_path: Path,
) -> None:
    respx.post("https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc").mock(
        side_effect=[
            Response(200, text=_gus_login_response("12345678901234567890")),
            Response(
                200,
                text=_gus_search_response(
                    "<root><dane><ErrorCode>4</ErrorCode>"
                    "<ErrorMessageBrakDanych>No data found</ErrorMessageBrakDanych></dane></root>"
                ),
            ),
            Response(200, text=_gus_logout_response()),
        ]
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_REGON",
            identifier_value="000331501",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(
            tmp_path,
            gus_regon_api_key="abcde12345abcde12345",
        ),
    )

    assert result.ok is True
    assert result.candidates == []
    assert result.error_code == "gus_counterparty_not_found"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reports_gus_bir_auth_failure(
    tmp_path: Path,
) -> None:
    respx.post("https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc").mock(
        return_value=Response(200, text=_gus_login_response(""))
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_REGON",
            identifier_value="000331501",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(
            tmp_path,
            gus_regon_api_key="abcde12345abcde12345",
        ),
    )

    assert result.ok is False
    assert result.error_code == "gus_bir_auth_failed"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_invalid_gus_regon_before_http(
    tmp_path: Path,
) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_REGON",
            identifier_value="123",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(
            tmp_path,
            gus_regon_api_key="abcde12345abcde12345",
        ),
    )

    assert result.ok is False
    assert result.error_code == "invalid_regon"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_gus_bank_account_check(tmp_path: Path) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="GUS_REGON",
            identifier_value="000331501",
            bank_account="10101010101010101010101010",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(
            tmp_path,
            gus_regon_api_key="abcde12345abcde12345",
        ),
    )

    assert result.ok is False
    assert result.error_code == "gus_bank_account_check_unsupported"


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_invalid_nip_before_http(tmp_path: Path) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="1234567890",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "invalid_nip"
    assert result.candidates == []


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_unsupported_identifier_type(tmp_path: Path) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="Other",
            identifier_value="ABC123",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "counterparty_lookup_unsupported_identifier"


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_vies_eu_vat_by_prefixed_value(
    tmp_path: Path,
) -> None:
    route = respx.post(
        "https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number"
    ).mock(
        return_value=Response(
            200,
            json={
                "countryCode": "IE",
                "vatNumber": "6388047V",
                "requestDate": "2026-06-06T17:04:13.954Z",
                "valid": True,
                "requestIdentifier": "WAPIAAAAZ6d5G4eT",
                "name": "GOOGLE IRELAND LIMITED",
                "address": "3RD FLOOR, GORDON HOUSE, BARROW STREET, DUBLIN 4",
                "traderNameMatch": "NOT_PROCESSED",
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="VatUe",
            identifier_value="IE 6388047V",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.requires_user_confirmation is True
    assert result.eu_vat_verification is not None
    assert result.eu_vat_verification.valid is True
    assert result.eu_vat_verification.request_identifier == "WAPIAAAAZ6d5G4eT"
    assert result.eu_vat_verification.source_url == str(route.calls[0].request.url)
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.name == "GOOGLE IRELAND LIMITED"
    assert candidate.country_code == "IE"
    assert candidate.vat_ue == "IE6388047V"
    assert candidate.address == "3RD FLOOR, GORDON HOUSE, BARROW STREET, DUBLIN 4"
    assert candidate.source == "EU_VIES"
    assert result.sources[0].lookup_key == "vat_ue"
    assert result.sources[0].lookup_value == "IE6388047V"
    assert result.sources[0].request_id == "WAPIAAAAZ6d5G4eT"
    assert route.calls[0].request.content
    assert b'"requesterMemberStateCode":"PL"' in route.calls[0].request.content
    assert b'"requesterNumber":"5260250274"' in route.calls[0].request.content


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_fetches_vies_eu_vat_by_split_country(
    tmp_path: Path,
) -> None:
    route = respx.post(
        "https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number"
    ).mock(
        return_value=Response(
            200,
            json={
                "countryCode": "DE",
                "vatNumber": "123456789",
                "requestDate": "2026-06-06T17:04:13.954Z",
                "valid": False,
                "requestIdentifier": "WAPIAAAAZ6d5Invalid",
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="VatUe",
            country_code="DE",
            identifier_value="123456789",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.candidates == []
    assert result.confidence == 0.0
    assert result.error_code == "eu_vat_not_valid"
    assert result.eu_vat_verification is not None
    assert result.eu_vat_verification.valid is False
    assert result.eu_vat_verification.vat_number == "123456789"
    assert result.eu_vat_verification.request_identifier == "WAPIAAAAZ6d5Invalid"
    assert route.calls[0].request.content


@pytest.mark.asyncio
async def test_lookup_counterparty_rejects_gb_vies_lookup_before_http(
    tmp_path: Path,
) -> None:
    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="VatUe",
            identifier_value="GB999999973",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "vies_country_not_supported"
    assert result.message is not None
    assert "outside this server's current supported lookup surface" in result.message
    assert "later slice" not in result.message


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_accepts_xi_vies_country(tmp_path: Path) -> None:
    route = respx.post(
        "https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number"
    ).mock(
        return_value=Response(
            200,
            json={
                "countryCode": "XI",
                "vatNumber": "123456789",
                "requestDate": "2026-06-06T17:04:13.954Z",
                "valid": True,
                "requestIdentifier": "XI-request",
                "name": "NORTHERN IRELAND BUYER",
                "address": "BELFAST",
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="VatUe",
            country_code="XI",
            identifier_value="123456789",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is True
    assert result.candidates[0].vat_ue == "XI123456789"
    assert result.eu_vat_verification is not None
    assert result.eu_vat_verification.country_code == "XI"
    assert len(route.calls) == 1


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_maps_vies_invalid_input_error(
    tmp_path: Path,
) -> None:
    respx.post(
        "https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number"
    ).mock(
        return_value=Response(
            400,
            json={
                "actionSucceed": False,
                "errorWrappers": [{"error": "INVALID_INPUT"}],
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="VatUe",
            country_code="DE",
            identifier_value="12",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "vies_invalid_input"
    assert "INVALID_INPUT" in (result.message or "")


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_maps_vies_retryable_fault(
    tmp_path: Path,
) -> None:
    respx.post(
        "https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number"
    ).mock(
        return_value=Response(
            503,
            json={
                "actionSucceed": False,
                "errorWrappers": [{"error": "MS_UNAVAILABLE"}],
            },
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="VatUe",
            country_code="DE",
            identifier_value="123456789",
            as_of_date=date(2026, 6, 6),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "vies_retryable_failure"
    assert "MS_UNAVAILABLE" in (result.message or "")


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reports_mf_http_error(tmp_path: Path) -> None:
    respx.get("https://wl-api.mf.gov.pl/api/search/nip/5260250274").mock(
        return_value=Response(
            400,
            json={"code": "WL-101", "message": "Niepoprawny parametr"},
        )
    )

    result = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="5260250274",
            as_of_date=date(2026, 6, 5),
        ),
        settings=make_settings(tmp_path),
    )

    assert result.ok is False
    assert result.error_code == "mf_vat_lookup_failed"
    assert "WL-101" in (result.message or "")


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_uses_durable_cache_for_same_lookup(
    tmp_path: Path,
) -> None:
    storage = Storage(tmp_path / "state.sqlite3")
    route = respx.get("https://wl-api.mf.gov.pl/api/search/nip/5260250274").mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "subject": {
                        "name": "MINISTERSTWO FINANSOW",
                        "nip": "5260250274",
                        "statusVat": "Czynny",
                    },
                    "requestDateTime": "2026-06-05T12:00:00",
                    "requestId": "cached-123",
                }
            },
        )
    )
    input_data = LookupCounterpartyInput(
        identifier_type="nip",
        identifier_value="5260250274",
        as_of_date=date(2026, 6, 5),
    )
    settings = make_settings(tmp_path)

    first = await ksef_lookup_counterparty(
        input=input_data,
        settings=settings,
        storage=storage,
    )
    second = await ksef_lookup_counterparty(
        input=input_data,
        settings=settings,
        storage=Storage(tmp_path / "state.sqlite3"),
    )

    assert first.ok is True
    assert second.ok is True
    assert second.candidates[0].name == "MINISTERSTWO FINANSOW"
    assert second.sources[0].request_id == "cached-123"
    assert len(route.calls) == 1


@respx.mock
@pytest.mark.asyncio
async def test_lookup_counterparty_reuses_cached_subject_for_new_bank_account(
    tmp_path: Path,
) -> None:
    storage = Storage(tmp_path / "state.sqlite3")
    subject_route = respx.get("https://wl-api.mf.gov.pl/api/search/nip/5260250274").mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "subject": {
                        "name": "MINISTERSTWO FINANSOW",
                        "nip": "5260250274",
                        "statusVat": "Czynny",
                    },
                    "requestDateTime": "2026-06-05T12:00:00",
                    "requestId": "cached-subject",
                }
            },
        )
    )
    account_route = respx.get(
        "https://wl-api.mf.gov.pl/api/check/nip/5260250274/bank-account/"
        "10101010101010101010101010"
    ).mock(
        return_value=Response(
            200,
            json={
                "result": {
                    "accountAssigned": "NIE",
                    "requestDateTime": "2026-06-05T12:00:01",
                    "requestId": "account-check",
                }
            },
        )
    )
    settings = make_settings(tmp_path)

    await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="5260250274",
            as_of_date=date(2026, 6, 5),
        ),
        settings=settings,
        storage=storage,
    )
    with_account = await ksef_lookup_counterparty(
        input=LookupCounterpartyInput(
            identifier_type="nip",
            identifier_value="5260250274",
            bank_account="10101010101010101010101010",
            as_of_date=date(2026, 6, 5),
        ),
        settings=settings,
        storage=Storage(tmp_path / "state.sqlite3"),
    )

    assert with_account.ok is True
    assert with_account.bank_account_verification is not None
    assert with_account.bank_account_verification.assigned is False
    assert len(subject_route.calls) == 1
    assert len(account_route.calls) == 1
