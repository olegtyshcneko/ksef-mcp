from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html import escape
from importlib import import_module
from pathlib import Path
from typing import Any

from lxml import etree
from lxml.etree import _Element as Element


@dataclass(frozen=True)
class KsefLikePdfResult:
    pdf_bytes: bytes
    html: str
    stylesheet: str


@dataclass(frozen=True)
class Party:
    name: str | None
    nip: str | None
    vat_prefix: str | None
    other_country_code: str | None
    other_identifier: str | None
    no_identifier: bool
    country_code: str | None
    address_line_1: str | None
    address_line_2: str | None
    email: str | None
    phone: str | None
    jst: str | None
    gv: str | None


@dataclass(frozen=True)
class InvoiceRow:
    number: str
    name: str
    unit: str | None
    quantity: str | None
    unit_net_price: Decimal | None
    net_value: Decimal | None
    gross_value: Decimal | None
    vat_rate: str | None


@dataclass(frozen=True)
class TaxSummaryRow:
    number: int
    vat_rate: str
    net_value: Decimal
    tax_value: Decimal
    gross_value: Decimal


@dataclass(frozen=True)
class PaymentInfo:
    status: str
    method: str | None
    due_dates: tuple[str, ...]
    bank_account: str | None
    swift: str | None
    bank_name: str | None
    account_description: str | None


@dataclass(frozen=True)
class InvoiceViewModel:
    form_code: str | None
    created_at: str | None
    system_info: str | None
    invoice_number: str | None
    invoice_type: str
    currency: str | None
    issue_date: str | None
    sale_date: str | None
    exchange_rate: Decimal | None
    seller: Party
    buyer: Party
    rows: tuple[InvoiceRow, ...]
    tax_summary: tuple[TaxSummaryRow, ...]
    total_due: Decimal | None
    payment: PaymentInfo


COUNTRY_NAMES = {
    "PL": "Polska",
    "US": "Stany Zjednoczone Ameryki",
}

PAYMENT_METHODS = {
    "1": "Gotówka",
    "2": "Karta",
    "3": "Bon",
    "4": "Czek",
    "5": "Kredyt",
    "6": "Przelew",
    "7": "Płatność mobilna",
}

KSEF_LIKE_CSS = """
@page {
  size: A4 portrait;
  margin: 14mm 16mm 15mm 16mm;
  @bottom-right {
    content: counter(page) " z " counter(pages);
    font-size: 10px;
    color: #111;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  color: #343a40;
  font-family: Roboto, Arial, Helvetica, sans-serif;
  font-size: 9.4px;
  line-height: 1.22;
}
.top {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
  align-items: start;
  margin-top: 8px;
  margin-bottom: 22px;
}
.brand {
  color: #030303;
  font-size: 22px;
  font-weight: 400;
  letter-spacing: 0;
}
.brand strong { font-weight: 700; }
.brand .red { color: #e30613; font-weight: 700; }
.invoice-id {
  text-align: right;
  font-size: 11px;
}
.invoice-id .label { margin-bottom: 2px; }
.invoice-id .number {
  color: #050505;
  font-size: 19px;
  font-weight: 700;
  line-height: 1.14;
}
.invoice-id .kind {
  margin-top: 8px;
  font-size: 12px;
}
.invoice-id .ksef {
  margin-top: 3px;
  font-size: 10px;
}
.section {
  border-top: 1px solid #b7b7b7;
  padding-top: 10px;
  margin-top: 14px;
}
h2 {
  margin: 0 0 9px;
  color: #3a3f45;
  font-size: 13.2px;
  font-weight: 700;
}
h3 {
  margin: 0 0 5px;
  color: #3a3f45;
  font-size: 10.4px;
  font-weight: 700;
}
p { margin: 0 0 3px; }
.split {
  display: grid;
  grid-template-columns: 1fr 1fr;
  column-gap: 34px;
}
.block { margin-bottom: 10px; }
.line strong, .cell-label {
  color: #30363c;
  font-weight: 700;
}
.muted { color: #5f6870; }
table {
  width: 100%;
  border-collapse: collapse;
  page-break-inside: avoid;
}
th, td {
  border: 1px solid #b5b5b5;
  padding: 4px 6px;
  vertical-align: top;
}
th {
  background: #f3f4f6;
  color: #111;
  font-weight: 700;
  text-align: left;
}
.items th, .items td {
  font-size: 9px;
}
.num {
  text-align: right;
  white-space: nowrap;
}
.center { text-align: center; }
.total {
  margin-top: 14px;
  text-align: right;
  color: #3a3f45;
  font-size: 13.4px;
  font-weight: 700;
}
.summary { margin-top: 16px; }
.payment-table {
  margin-top: 5px;
  width: 48%;
}
.page-break {
  break-before: page;
  padding-top: 4mm;
}
.bank-table {
  width: 48%;
}
.bank-table th {
  width: 34%;
}
.verify {
  display: grid;
  grid-template-columns: 220px 1fr;
  column-gap: 28px;
  align-items: start;
}
.qr-placeholder {
  width: 176px;
  height: 176px;
  border: 10px solid #111;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #333;
  font-size: 11px;
  font-weight: 700;
  text-align: center;
  padding: 12px;
}
.verification-number {
  margin-top: 10px;
  color: #111;
}
.link {
  color: #0645ff;
  word-break: break-word;
}
.footnote {
  margin-top: 32px;
  font-size: 10.2px;
}
"""


def render_ksef_like_invoice_pdf(
    invoice_xml: str | bytes,
    *,
    ksef_reference_number: str | None = None,
    verification_url: str | None = None,
) -> KsefLikePdfResult:
    weasyprint = _load_weasyprint()
    html = render_ksef_like_invoice_html(
        invoice_xml,
        ksef_reference_number=ksef_reference_number,
        verification_url=verification_url,
    )
    pdf_bytes = weasyprint.HTML(string=html, base_url=str(Path.cwd())).write_pdf()
    if pdf_bytes is None:
        raise RuntimeError("Failed to render KSeF-like invoice PDF.")
    return KsefLikePdfResult(
        pdf_bytes=pdf_bytes,
        html=html,
        stylesheet="ksef_mcp.rendering.ksef_like_pdf",
    )


def render_ksef_like_invoice_html(
    invoice_xml: str | bytes,
    *,
    ksef_reference_number: str | None = None,
    verification_url: str | None = None,
) -> str:
    invoice = parse_fa3_invoice(invoice_xml)
    return _invoice_html(
        invoice,
        ksef_reference_number=ksef_reference_number,
        verification_url=verification_url,
    )


def parse_fa3_invoice(invoice_xml: str | bytes) -> InvoiceViewModel:
    xml_bytes = invoice_xml.encode("utf-8") if isinstance(invoice_xml, str) else invoice_xml
    root = etree.fromstring(xml_bytes)
    header = _child(root, "Naglowek")
    seller_element = _required_child(root, "Podmiot1")
    buyer_element = _required_child(root, "Podmiot2")
    fa = _required_child(root, "Fa")

    row_elements = _children(fa, "FaWiersz")
    rows = tuple(
        _parse_invoice_row(row, index)
        for index, row in enumerate(row_elements, 1)
    )
    total_due = _decimal(_text(fa, "P_15"))
    tax_summary = _tax_summary(rows)
    payment = _parse_payment(_child(fa, "Platnosc"))

    return InvoiceViewModel(
        form_code=_text(header, "KodFormularza") if header is not None else None,
        created_at=_text(header, "DataWytworzeniaFa") if header is not None else None,
        system_info=_text(header, "SystemInfo") if header is not None else None,
        invoice_number=_text(fa, "P_2"),
        invoice_type=_invoice_type_label(_text(fa, "RodzajFaktury")),
        currency=_text(fa, "KodWaluty"),
        issue_date=_text(fa, "P_1"),
        sale_date=_text(fa, "P_6"),
        exchange_rate=_decimal(_text(fa, "KursWalutyZ")),
        seller=_parse_party(seller_element),
        buyer=_parse_party(buyer_element),
        rows=rows,
        tax_summary=tax_summary,
        total_due=total_due,
        payment=payment,
    )


def _load_weasyprint() -> Any:
    try:
        return import_module("weasyprint")
    except ModuleNotFoundError as exc:
        if exc.name == "weasyprint":
            raise ImportError(
                "KSeF-like PDF rendering requires the optional PDF dependencies. "
                "Install them with `uv sync` after keeping `ksef2[pdf]` in dependencies."
            ) from exc
        raise


def _invoice_html(
    invoice: InvoiceViewModel,
    *,
    ksef_reference_number: str | None,
    verification_url: str | None,
) -> str:
    currency = invoice.currency or ""
    issue_date_line = _line(
        "Data wystawienia, z zastrzeżeniem art. 106na ust. 1 ustawy",
        _format_date(invoice.issue_date),
    )
    sale_date_line = _line(
        "Data dokonania lub zakończenia dostawy towarów lub wykonania usługi",
        _format_date(invoice.sale_date),
    )
    total_due = f"{_h(_format_money(invoice.total_due))} {_h(currency)}"
    html = f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>e-FAKTURA KSeF</title>
<style>{KSEF_LIKE_CSS}</style>
</head>
<body>
  <header class="top">
    <div class="brand">Krajowy System <span class="red">e</span><strong>-Faktur</strong></div>
    <div class="invoice-id">
      <div class="label">Numer Faktury:</div>
      <div class="number">{_h(invoice.invoice_number)}</div>
      <div class="kind">{_h(invoice.invoice_type)}</div>
      {_ksef_header(ksef_reference_number)}
    </div>
  </header>
  <section class="section split">
    {_party_html("Sprzedawca", invoice.seller, is_seller=True)}
    {_party_html("Nabywca", invoice.buyer, is_seller=False)}
  </section>
  <section class="section">
    <h2>Szczegóły</h2>
    <div class="split">
      <div>
        {issue_date_line}
        {_line("Kod waluty", currency)}
        {_line("Kurs waluty", _format_decimal(invoice.exchange_rate, places=6))}
      </div>
      <div>
        {sale_date_line}
        <p><strong>Kurs waluty wspólny dla wszystkich wierszy faktury</strong></p>
      </div>
    </div>
  </section>
  <section class="section">
    <h2>Pozycje</h2>
    <p>Faktura wystawiona w walucie {_h(currency)}</p>
    {_items_table(invoice.rows)}
    <div class="total">Kwota należności ogółem: {total_due}</div>
    <div class="summary">
      <h2>Podsumowanie stawek podatku</h2>
      {_tax_summary_table(invoice.tax_summary)}
    </div>
  </section>
  <section class="section">
    <h2>Płatność</h2>
    {_line("Informacja o płatności", invoice.payment.status)}
    {_line("Forma płatności", invoice.payment.method)}
    {_payment_terms_table(invoice.payment.due_dates)}
  </section>
  <section class="page-break">
    <h2>Numer rachunku bankowego</h2>
    {_bank_table(invoice.payment)}
  </section>
  <section class="section">
    <h2>Sprawdź, czy Twoja faktura znajduje się w KSeF!</h2>
    {_verification_html(ksef_reference_number, verification_url)}
    <p class="footnote">Wytworzona w: ksef-mcp lokalny renderer KSeF-like</p>
    {_system_html(invoice)}
  </section>
</body>
</html>"""
    return html


def _party_html(title: str, party: Party, *, is_seller: bool) -> str:
    identity_lines: list[str] = []
    if is_seller:
        if party.vat_prefix:
            identity_lines.append(_line("Prefiks VAT", party.vat_prefix))
        if party.nip:
            identity_lines.append(_line("NIP", party.nip))
        identity_lines.append(_line("Nazwa", party.name))
    else:
        if party.nip:
            identity_lines.append(_line("NIP", party.nip))
        elif party.other_identifier:
            country = f"{party.other_country_code} " if party.other_country_code else ""
            identity_lines.append(
                _line("Identyfikator podatkowy inny", f"{country}{party.other_identifier}")
            )
        elif party.no_identifier:
            identity_lines.append(_line("Brak identyfikatora podatkowego", "TAK"))
        identity_lines.append(_line("Nazwa", party.name))

    contacts = ""
    if is_seller and (party.email or party.phone):
        contacts = f"""
        <div class="block">
          <h3>Dane kontaktowe</h3>
          {_line("E-mail", party.email)}
          {_line("Tel.", party.phone)}
        </div>"""

    flags = ""
    if not is_seller:
        flags = f"""
        <div class="block">
          {_line("Faktura dotyczy jednostki podrzędnej JST", _yes_no(party.jst))}
          {_line("Faktura dotyczy członka grupy GV", _yes_no(party.gv))}
        </div>"""

    return f"""
    <div>
      <h2>{_h(title)}</h2>
      <div class="block">{''.join(identity_lines)}</div>
      <div class="block">
        <h3>Adres</h3>
        {_address_lines(party)}
      </div>
      {contacts}
      {flags}
    </div>"""


def _address_lines(party: Party) -> str:
    country = COUNTRY_NAMES.get(party.country_code or "", party.country_code)
    values = [party.address_line_1, party.address_line_2, country]
    return "".join(f"<p>{_h(value)}</p>" for value in values if value)


def _items_table(rows: tuple[InvoiceRow, ...]) -> str:
    body = "\n".join(
        f"""<tr>
  <td>{_h(row.number)}</td>
  <td>{_h(row.name)}</td>
  <td class="num">{_h(_format_money(row.unit_net_price))}</td>
  <td class="num">{_h(row.quantity)}</td>
  <td>{_h(row.unit)}</td>
  <td>{_h(row.vat_rate)}</td>
  <td class="num">{_h(_format_money(row.net_value))}</td>
  <td class="num">{_h(_format_money(row.gross_value))}</td>
</tr>"""
        for row in rows
    )
    return f"""
    <table class="items">
      <colgroup>
        <col style="width:4%">
        <col style="width:42%">
        <col style="width:9%">
        <col style="width:5%">
        <col style="width:6%">
        <col style="width:9%">
        <col style="width:12%">
        <col style="width:13%">
      </colgroup>
      <thead>
        <tr>
          <th>Lp.</th>
          <th>Nazwa towaru lub usługi</th>
          <th>Cena jedn. netto</th>
          <th>Ilość</th>
          <th>Miara</th>
          <th>Stawka podatku</th>
          <th>Wartość sprzedaży netto</th>
          <th>Wartość sprzedaży brutto</th>
        </tr>
      </thead>
      <tbody>{body}</tbody>
    </table>"""


def _tax_summary_table(rows: tuple[TaxSummaryRow, ...]) -> str:
    body = "\n".join(
        f"""<tr>
  <td>{row.number}</td>
  <td>{_h(_tax_rate_summary_label(row.vat_rate))}</td>
  <td class="num">{_h(_format_money(row.net_value))}</td>
  <td class="num">{_h(_format_money(row.tax_value))}</td>
  <td class="num">{_h(_format_money(row.gross_value))}</td>
</tr>"""
        for row in rows
    )
    return f"""
    <table>
      <thead>
        <tr>
          <th>Lp.</th>
          <th>Stawka podatku</th>
          <th>Kwota netto</th>
          <th>Kwota podatku</th>
          <th>Kwota brutto</th>
        </tr>
      </thead>
      <tbody>{body}</tbody>
    </table>"""


def _payment_terms_table(due_dates: tuple[str, ...]) -> str:
    rows = "".join(f"<tr><td>{_h(_format_date(date_value))}</td></tr>" for date_value in due_dates)
    if not rows:
        rows = "<tr><td></td></tr>"
    return f"""
    <table class="payment-table">
      <thead><tr><th>Termin płatności</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>"""


def _bank_table(payment: PaymentInfo) -> str:
    account = _h(_format_bank_account(payment.bank_account))
    return f"""
    <table class="bank-table">
      <tbody>
        <tr><th>Pełny numer rachunku</th><td>{account}</td></tr>
        <tr><th>Kod SWIFT</th><td>{_h(payment.swift)}</td></tr>
        <tr><th>Rachunek własny banku</th><td></td></tr>
        <tr><th>Nazwa banku</th><td>{_h(payment.bank_name)}</td></tr>
        <tr><th>Opis rachunku</th><td>{_h(payment.account_description)}</td></tr>
      </tbody>
    </table>"""


def _verification_html(ksef_reference_number: str | None, verification_url: str | None) -> str:
    if ksef_reference_number:
        link = verification_url or "Link weryfikacyjny jest dostępny w PDF pobranym z KSeF."
        return f"""
        <div class="verify">
          <div>
            <div class="qr-placeholder">Kod QR<br>dostępny w PDF<br>pobranym z KSeF</div>
            <p class="verification-number">{_h(ksef_reference_number)}</p>
          </div>
          <div>
            <p><strong>Nie możesz zeskanować kodu z obrazka? Kliknij w link
            weryfikacyjny i przejdź do weryfikacji faktury!</strong></p>
            <p class="link">{_h(link)}</p>
          </div>
        </div>"""

    return """
    <div class="verify">
      <div class="qr-placeholder">Podgląd<br>przed wysłaniem<br>do KSeF</div>
      <div>
        <p><strong>Ten PDF został wygenerowany lokalnie z przygotowanego XML.</strong></p>
        <p>Numer KSeF, kod QR i link weryfikacyjny pojawią się dopiero po
        akceptacji faktury w KSeF.</p>
      </div>
    </div>"""


def _system_html(invoice: InvoiceViewModel) -> str:
    values = [
        _line("Data i czas wytworzenia faktury", invoice.created_at),
        _line(
            "Nazwa systemu teleinformatycznego, z którego korzysta podatnik",
            invoice.system_info,
        ),
    ]
    content = "".join(values)
    if not content:
        return ""
    return f'<div class="footnote muted">{content}</div>'


def _parse_party(element: Element) -> Party:
    identity = _child(element, "DaneIdentyfikacyjne")
    address = _child(element, "Adres")
    contact = _child(element, "DaneKontaktowe")
    return Party(
        name=_text(identity, "Nazwa"),
        nip=_text(identity, "NIP"),
        vat_prefix=_text(element, "PrefiksPodatnika"),
        other_country_code=_text(identity, "KodKraju"),
        other_identifier=_text(identity, "NrID"),
        no_identifier=_text(identity, "BrakID") == "1",
        country_code=_text(address, "KodKraju"),
        address_line_1=_text(address, "AdresL1"),
        address_line_2=_text(address, "AdresL2"),
        email=_text(contact, "Email"),
        phone=_text(contact, "Telefon"),
        jst=_text(element, "JST"),
        gv=_text(element, "GV"),
    )


def _parse_invoice_row(element: Element, fallback_index: int) -> InvoiceRow:
    number = _text(element, "NrWierszaFa") or str(fallback_index)
    return InvoiceRow(
        number=number,
        name=_text(element, "P_7") or "",
        unit=_text(element, "P_8A"),
        quantity=_format_quantity(_decimal(_text(element, "P_8B"))),
        unit_net_price=_decimal(_text(element, "P_9A")),
        net_value=_decimal(_text(element, "P_11")),
        gross_value=_decimal(_text(element, "P_11A")) or _decimal(_text(element, "P_11")),
        vat_rate=_text(element, "P_12"),
    )


def _parse_payment(element: Element | None) -> PaymentInfo:
    if element is None:
        return PaymentInfo(
            status="Brak zapłaty",
            method=None,
            due_dates=(),
            bank_account=None,
            swift=None,
            bank_name=None,
            account_description=None,
        )
    paid = _text(element, "Zaplacono") == "1"
    account = _child(element, "RachunekBankowy")
    method_code = _text(element, "FormaPlatnosci")
    return PaymentInfo(
        status="Zapłacono" if paid else "Brak zapłaty",
        method=PAYMENT_METHODS.get(method_code or "", method_code),
        due_dates=tuple(_descendant_texts(element, "Termin")),
        bank_account=_text(account, "NrRB"),
        swift=_text(account, "SWIFT"),
        bank_name=_text(account, "NazwaBanku"),
        account_description=_text(account, "OpisRachunku"),
    )


def _tax_summary(rows: tuple[InvoiceRow, ...]) -> tuple[TaxSummaryRow, ...]:
    grouped: dict[str, tuple[Decimal, Decimal]] = {}
    for row in rows:
        rate = row.vat_rate or ""
        net = row.net_value or Decimal("0")
        gross = row.gross_value or net
        current_net, current_gross = grouped.get(rate, (Decimal("0"), Decimal("0")))
        grouped[rate] = (current_net + net, current_gross + gross)
    return tuple(
        TaxSummaryRow(
            number=index,
            vat_rate=rate,
            net_value=values[0],
            tax_value=values[1] - values[0],
            gross_value=values[1],
        )
        for index, (rate, values) in enumerate(grouped.items(), 1)
    )


def _invoice_type_label(value: str | None) -> str:
    if value == "KOR":
        return "Faktura korygująca"
    if value == "ZAL":
        return "Faktura zaliczkowa"
    if value == "ROZ":
        return "Faktura rozliczeniowa"
    return "Faktura podstawowa"


def _tax_rate_summary_label(value: str | None) -> str:
    if value == "np I":
        return "np z wyłączeniem art. 100 ust 1 pkt 4 ustawy"
    if value == "np":
        return "niepodlegające opodatkowaniu"
    return value or ""


def _child(element: Element | None, local_name: str) -> Element | None:
    if element is None:
        return None
    for child in element:
        if isinstance(child.tag, str) and etree.QName(child).localname == local_name:
            return child
    return None


def _required_child(element: Element, local_name: str) -> Element:
    child = _child(element, local_name)
    if child is None:
        raise ValueError(f"Expected FA(3) element is missing: {local_name}")
    return child


def _children(element: Element, local_name: str) -> list[Element]:
    return [
        child
        for child in element
        if isinstance(child.tag, str) and etree.QName(child).localname == local_name
    ]


def _descendant_texts(element: Element, local_name: str) -> list[str]:
    values: list[str] = []
    for child in element.iter():
        if isinstance(child.tag, str) and etree.QName(child).localname == local_name:
            text = _clean_text(child.text)
            if text:
                values.append(text)
    return values


def _text(element: Element | None, local_name: str) -> str | None:
    child = _child(element, local_name)
    if child is None:
        return None
    return _clean_text(child.text)


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _format_date(value: str | None) -> str:
    if value is None:
        return ""
    parts = value.split("T", 1)[0].split("-")
    if len(parts) != 3:
        return value
    return f"{parts[2]}.{parts[1]}.{parts[0]}"


def _format_money(value: Decimal | None) -> str:
    return _format_decimal(value, places=2)


def _format_decimal(value: Decimal | None, *, places: int) -> str:
    if value is None:
        return ""
    quantized = value.quantize(Decimal(10) ** -places)
    integer, fraction = f"{quantized:.{places}f}".split(".")
    grouped = _group_digits(integer)
    return f"{grouped},{fraction}"


def _format_quantity(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == value.to_integral():
        return str(value.to_integral())
    return str(value.normalize()).replace(".", ",")


def _group_digits(value: str) -> str:
    sign = ""
    if value.startswith("-"):
        sign = "-"
        value = value[1:]
    groups: list[str] = []
    while value:
        groups.append(value[-3:])
        value = value[:-3]
    return sign + " ".join(reversed(groups))


def _format_bank_account(value: str | None) -> str:
    if not value:
        return ""
    digits = "".join(character for character in value if character.isdigit())
    if len(digits) <= 2:
        return value
    return f"{digits[:2]} {' '.join(digits[index:index + 4] for index in range(2, len(digits), 4))}"


def _yes_no(value: str | None) -> str:
    return "TAK" if value == "1" else "NIE"


def _line(label: str, value: str | None) -> str:
    if not value:
        return ""
    return f'<p class="line"><strong>{_h(label)}:</strong> {_h(value)}</p>'


def _ksef_header(ksef_reference_number: str | None) -> str:
    if ksef_reference_number:
        return f'<div class="ksef"><strong>Numer KSEF:</strong>{_h(ksef_reference_number)}</div>'
    return '<div class="ksef muted">Podgląd lokalny przed wysłaniem do KSeF</div>'


def _h(value: object | None) -> str:
    return escape("" if value is None else str(value), quote=True)
