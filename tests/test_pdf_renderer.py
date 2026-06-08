from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ksef_mcp.config import Settings
from ksef_mcp.rendering import (
    render_ksef_like_invoice_html,
    render_ksef_like_invoice_pdf,
)
from ksef_mcp.storage import Storage
from ksef_mcp.tools.writes import (
    RenderInvoicePdfInput,
    ksef_render_invoice_pdf,
)

SAMPLE_FA3_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Faktura xmlns="http://crd.gov.pl/wzor/2025/06/25/13775/">
  <Naglowek>
    <KodFormularza kodSystemowy="FA (3)" wersjaSchemy="1-0E">FA</KodFormularza>
    <WariantFormularza>3</WariantFormularza>
    <DataWytworzeniaFa>2026-06-07T22:23:50.447120Z</DataWytworzeniaFa>
    <SystemInfo>ksef-mcp</SystemInfo>
  </Naglowek>
  <Podmiot1>
    <PrefiksPodatnika>PL</PrefiksPodatnika>
    <DaneIdentyfikacyjne>
      <NIP>9512613911</NIP>
      <Nazwa>Oleg Tyshchenko</Nazwa>
    </DaneIdentyfikacyjne>
    <Adres>
      <KodKraju>PL</KodKraju>
      <AdresL1>ul. Pulawska 270 lok. 80</AdresL1>
      <AdresL2>02-819 Warszawa</AdresL2>
    </Adres>
    <DaneKontaktowe>
      <Email>billing@example.test</Email>
      <Telefon>+48123456789</Telefon>
    </DaneKontaktowe>
  </Podmiot1>
  <Podmiot2>
    <DaneIdentyfikacyjne>
      <KodKraju>US</KodKraju>
      <NrID>38-4129207</NrID>
      <Nazwa>TRINETIX INC.</Nazwa>
    </DaneIdentyfikacyjne>
    <Adres>
      <KodKraju>US</KodKraju>
      <AdresL1>30 N Gould St Ste 4722</AdresL1>
      <AdresL2>Sheridan, WY 82801</AdresL2>
    </Adres>
    <JST>2</JST>
    <GV>2</GV>
  </Podmiot2>
  <Fa>
    <KodWaluty>USD</KodWaluty>
    <P_1>2026-06-08</P_1>
    <P_2>TEST-CASELLA-2026-06-08</P_2>
    <P_6>2026-06-08</P_6>
    <P_15>8150.00</P_15>
    <KursWalutyZ>3.6392</KursWalutyZ>
    <RodzajFaktury>VAT</RodzajFaktury>
    <FaWiersz>
      <NrWierszaFa>1</NrWierszaFa>
      <P_7>Software development services on Casella project</P_7>
      <P_8A>service</P_8A>
      <P_8B>1</P_8B>
      <P_9A>8150.00</P_9A>
      <P_11>8150.00</P_11>
      <P_11A>8150.00</P_11A>
      <P_12>np I</P_12>
    </FaWiersz>
    <Platnosc>
      <TerminPlatnosci><Termin>2026-06-22</Termin></TerminPlatnosci>
      <FormaPlatnosci>6</FormaPlatnosci>
      <RachunekBankowy><NrRB>10101010101010101010101010</NrRB></RachunekBankowy>
    </Platnosc>
  </Fa>
</Faktura>
"""


def test_ksef_like_renderer_outputs_compact_ksef_style_html() -> None:
    html = render_ksef_like_invoice_html(
        SAMPLE_FA3_XML,
        ksef_reference_number="9512613911-20260608-02CC46400000-91",
    )

    assert "Krajowy System" in html
    assert "Numer Faktury" in html
    assert "TEST-CASELLA-2026-06-08" in html
    assert "Faktura podstawowa" in html
    assert "8 150,00" in html
    assert "Stany Zjednoczone Ameryki" in html
    assert "Podgląd lokalny przed wysłaniem" not in html
    assert "size: A4 portrait" in html


def test_ksef_like_renderer_outputs_pdf_bytes() -> None:
    rendered = render_ksef_like_invoice_pdf(SAMPLE_FA3_XML)

    assert rendered.pdf_bytes.startswith(b"%PDF")
    assert rendered.stylesheet == "ksef_mcp.rendering.ksef_like_pdf"
    assert "Podgląd lokalny przed wysłaniem" in rendered.html


@pytest.mark.asyncio
async def test_render_invoice_pdf_tool_writes_ksef_like_pdf_without_ksef_call(
    tmp_path: Path,
) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        invoice_preview_output_dir=tmp_path / "previews",
    )
    storage = Storage(settings.ksef_ledger_db_path)
    now = datetime.now(UTC)
    storage.store_confirmation_token(
        token="TOKEN-1",
        draft_id="DRAFT-1",
        payload_hash="HASH-1",
        prepared_xml=SAMPLE_FA3_XML,
        created_at=now,
        expires_at=now + timedelta(minutes=15),
    )
    storage.upsert_submission_ledger(
        payload_hash="HASH-1",
        status="Sukces",
        result={
            "ok": True,
            "ksef_reference_number": "9512613911-20260608-02CC46400000-91",
        },
    )

    result = await ksef_render_invoice_pdf(
        input=RenderInvoicePdfInput(confirmation_token="TOKEN-1"),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.ksef_touched is False
    assert result.ksef_reference_number == "9512613911-20260608-02CC46400000-91"
    assert result.pdf_path is not None
    output_path = Path(result.pdf_path)
    assert output_path.name == "9512613911-20260608-02CC46400000-91.pdf"
    assert output_path.read_bytes().startswith(b"%PDF")
    token_record = storage.get_confirmation_token("TOKEN-1")
    assert token_record is not None
    assert token_record.consumed_at is None


@pytest.mark.asyncio
async def test_render_invoice_pdf_tool_reports_missing_token(tmp_path: Path) -> None:
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
    )
    storage = Storage(settings.ksef_ledger_db_path)

    result = await ksef_render_invoice_pdf(
        input=RenderInvoicePdfInput(confirmation_token="missing"),
        settings=settings,
        storage=storage,
    )

    assert result.ok is False
    assert result.error_code == "confirmation_token_not_found"
