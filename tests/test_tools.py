from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from ksef_mcp.config import Settings
from ksef_mcp.draft.models import InvoiceDraft, InvoiceDraftPatch
from ksef_mcp.ksef.client import (
    KSEF_API_VERSION,
    KsefAttachmentPermissionResult,
    KsefInvoiceDownloadResult,
    KsefSubmitInvoiceResult,
    KsefTestConnectionResult,
    KsefUpoDownloadResult,
)
from ksef_mcp.storage import Storage
from ksef_mcp.tools.reads import (
    KsefDownloadUpoInput,
    KsefGetInvoiceInput,
    KsefListInvoicesInput,
    KsefTestConnectionInput,
    ksef_check_attachment_permission,
    ksef_download_upo,
    ksef_get_invoice,
    ksef_session_status,
    ksef_test_connection_check,
)
from ksef_mcp.tools.writes import (
    PrepareInvoiceInput,
    SubmitInvoiceInput,
    ksef_prepare_invoice,
    ksef_submit_invoice,
)


def buyer_identity_children(xml: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    identity = root.find(".//{*}Podmiot2/{*}DaneIdentyfikacyjne")
    assert identity is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(identity)}


def third_party_identity_children(xml: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    identity = root.find(".//{*}Podmiot3/{*}DaneIdentyfikacyjne")
    assert identity is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(identity)}


def authorized_subject_identity_children(xml: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    identity = root.find(".//{*}PodmiotUpowazniony/{*}DaneIdentyfikacyjne")
    assert identity is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(identity)}


def authorized_subject_contacts(xml: str) -> list[dict[str, str | None]]:
    root = ET.fromstring(xml)
    return [
        {child.tag.rsplit("}", 1)[-1]: child.text for child in list(contact)}
        for contact in root.findall(".//{*}PodmiotUpowazniony/{*}DaneKontaktowe")
    ]


class FakeGateway:
    def __init__(self, *, authenticated: bool = True) -> None:
        self.calls = 0
        self.authenticated = authenticated

    async def check_test_connection(self, settings: Settings) -> KsefTestConnectionResult:
        self.calls += 1
        return KsefTestConnectionResult(
            ok=True,
            authenticated=self.authenticated,
            env="test",
            test_nip=settings.test_nip,
            sdk_version="0.17.0",
            api_version="2.6.0",
            warnings=[],
        )


class FakeUpoGateway:
    def __init__(self) -> None:
        self.download_upo_calls: list[dict[str, object]] = []

    async def download_upo(
        self,
        *,
        settings: Settings,
        session_reference: str | None,
        ksef_reference_number: str | None,
        invoice_reference_number: str | None,
        upo_reference_number: str | None,
    ) -> KsefUpoDownloadResult:
        self.download_upo_calls.append(
            {
                "settings": settings,
                "session_reference": session_reference,
                "ksef_reference_number": ksef_reference_number,
                "invoice_reference_number": invoice_reference_number,
                "upo_reference_number": upo_reference_number,
            }
        )
        return KsefUpoDownloadResult(
            ok=True,
            session_reference=session_reference,
            mode="invoice_ksef",
            ksef_reference_number=ksef_reference_number,
            xml="<UPO />",
            content_length=7,
        )


class FakeInvoiceGateway:
    def __init__(self) -> None:
        self.get_invoice_calls: list[dict[str, object]] = []

    async def get_invoice(
        self,
        *,
        settings: Settings,
        ksef_reference_number: str,
        include_xml: bool,
    ) -> KsefInvoiceDownloadResult:
        self.get_invoice_calls.append(
            {
                "settings": settings,
                "ksef_reference_number": ksef_reference_number,
                "include_xml": include_xml,
            }
        )
        return KsefInvoiceDownloadResult(
            ok=True,
            ksef_reference_number=ksef_reference_number,
            include_xml=include_xml,
            xml="<Faktura />" if include_xml else None,
            content_length=11,
        )


class FakeSubmitGateway:
    def __init__(self) -> None:
        self.submit_invoice_calls: list[dict[str, object]] = []

    async def submit_invoice(
        self,
        *,
        settings: Settings,
        invoice_xml: str,
    ) -> KsefSubmitInvoiceResult:
        self.submit_invoice_calls.append(
            {
                "settings": settings,
                "invoice_xml": invoice_xml,
            }
        )
        return KsefSubmitInvoiceResult(
            ok=True,
            session_reference="SESSION-1",
            invoice_reference_number="ELEMENT-1",
            ksef_reference_number="KSEF-1",
            status="accepted",
            upo_reference="UPO-1",
            upo_xml="<UPO />",
            upo_content_length=7,
        )


class FakeAttachmentGateway:
    def __init__(self, *, allowed: bool = True, ok: bool = True) -> None:
        self.allowed = allowed
        self.ok = ok
        self.check_attachment_permission_calls: list[Settings] = []

    async def check_attachment_permission(
        self,
        settings: Settings,
    ) -> KsefAttachmentPermissionResult:
        self.check_attachment_permission_calls.append(settings)
        return KsefAttachmentPermissionResult(
            ok=self.ok,
            is_attachment_allowed=self.allowed if self.ok else None,
            revoked_at=None,
            error_code=None if self.ok else "ksef_attachment_permission_check_failed",
            message=None if self.ok else "KSeF attachment permission check failed.",
        )


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "ksef_nip": "1234567890",
        "ksef_token": "secret",
        "ksef_ledger_db_path": tmp_path / "state.sqlite3",
    }
    values.update(overrides)
    return Settings(**values)


def complete_standard_patch() -> InvoiceDraftPatch:
    return InvoiceDraftPatch.model_validate(
        {
            "seller": {
                "name": "Seller Sp. z o.o.",
                "nip": "1234567890",
                "country_code": "PL",
                "address_line_1": "ul. Testowa 1",
                "address_line_2": "00-001 Warszawa",
            },
            "buyer": {
                "name": "Buyer Sp. z o.o.",
                "identifier_type": "Nip",
                "identifier_value": "9876543210",
                "country_code": "PL",
                "address_line_1": "ul. Kupujaca 2",
                "address_line_2": "00-002 Warszawa",
            },
            "invoice_number": "FV/1/2026",
            "issue_date": "2026-06-06",
            "sale_date": "2026-06-06",
            "invoice_type": "standard",
            "currency": "PLN",
            "payment": {"method": "transfer", "due_date": "2026-06-20"},
            "lines": [
                {
                    "name": "Consulting",
                    "unit": "hour",
                    "quantity": "2",
                    "unit_net_price": "100.00",
                    "vat_rate": "23",
                }
            ],
        }
    )


def complete_gross_unit_price_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["quantity"] = "1"
    patch_data["lines"][0].pop("unit_net_price")
    patch_data["lines"][0]["unit_price_gross"] = "123.00"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_summary_overrides_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["summary_overrides"] = {
        "base_rate_net_total": "190.00",
        "base_rate_vat_total": "43.70",
        "zero_rate_wdt_total": "20.00",
        "total_gross": "253.70",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_rich_payment_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"] = {
        "method": "transfer",
        "due_date": "2026-06-20",
        "settlement_status": "paid",
        "payment_date": "2026-06-07",
        "bank_account": "10101010101010101010101010",
        "bank_accounts": [
            {
                "account_number": "20202020202020202020202020",
                "swift": "BREXPLPW",
                "bank_name": "mBank",
                "account_description": "Main settlement account",
                "own_bank_account_type": "internal_treasury",
            }
        ],
        "factor_bank_accounts": [
            {
                "account_number": "30303030303030303030303030",
                "swift": "PKOPPLPW",
                "bank_name": "PKO BP",
                "account_description": "Factoring account",
                "own_bank_account_type": "factor_collection",
            }
        ],
        "discount_terms": "2% if paid within 7 days",
        "discount_amount": "20.00",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_payment_link_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"] = {
        "method": "transfer",
        "due_date": "2026-06-20",
        "payment_link": (
            "https://payments.example.com/pay?invoice=FV1&IPKSeF=123ABCDEFGHIJ"
        ),
        "ipksef": "123ABCDEFGHIJ",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_settlement_adjustments_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["settlement"] = {
        "charges": [
            {"amount": "10.00", "reason": "Delivery surcharge"},
        ],
        "deductions": [
            {"amount": "5.00", "reason": "Promotional credit"},
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_footer_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["footer"] = {
        "additional_informations": [
            "Invoice generated electronically.",
        ],
        "registries": [
            {
                "full_name": "District Court in Warsaw",
                "krs": "0000123456",
                "regon": "123456789",
                "bdo": "000123456",
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_partial_payment_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"] = {
        "method": "transfer",
        "due_date": "2026-06-20",
        "settlement_status": "partial",
        "partial_payments": [
            {
                "amount": "50.00",
                "payment_date": "2026-06-08",
                "method": "card",
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_other_payment_method_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"] = {
        "other_method": True,
        "description": "Barter settlement",
        "payment_terms": [
            {
                "quantity": 14,
                "unit": "days",
                "starting_event": "delivery acceptance",
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_party_metadata_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["seller"].update(
        {
            "gln": "5901234123457",
            "vat_prefix": "PL",
            "eori_number": "PL123456789000000",
            "email": "billing@example.com",
            "phone": "+48123456789",
        }
    )
    patch_data["buyer"].update(
        {
            "gln": "5901234123458",
            "eori_number": "PL987654321000000",
            "customer_number": "BUY-001",
            "buyer_id": "BUYER-ID-001",
            "email": "ap@example.com",
            "phone": "+48987654321",
        }
    )
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_simplified_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_type"] = "simplified"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_minimal_buyer_simplified_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_type"] = "simplified"
    patch_data["buyer"] = {
        "identifier_type": "Nip",
        "identifier_value": "9876543210",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_special_annotations_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["cash_accounting"] = True
    patch_data["self_billing"] = True
    patch_data["simplified_procedure"] = True
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_common_body_metadata_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data.update(
        {
            "issue_place": "Warszawa",
            "warehouse_documents": ["WZ/2026/06/001"],
            "billing_period_start": "2026-06-01",
            "sale_date": "2026-06-30",
            "additional_descriptions": [
                {
                    "row_number": 1,
                    "key": "project",
                    "value": "KSeF integration",
                }
            ],
            "return_of_excise": True,
        }
    )
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_new_transport_supply_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["new_transport_supply"] = {
        "article_42_5_required": True,
        "items": [
            {
                "available_from": "2026-06-01",
                "row_number": 1,
                "brand": "Tesla",
                "model": "Model Y",
                "land_vehicle_mileage": "1200",
                "vin": "5YJYGDEE0MF123456",
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_line_procedure_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["procedure"] = "I_42"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_line_details_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].update(
        {
            "supply_date": "2026-06-05",
            "unique_id": "LINE-1",
            "sku": "SKU-001",
            "gtin": "05901234123457",
            "pkwiu": "62.02.30.0",
            "cn": "84713000",
            "pkob": "1122",
            "excise_amount": "12.30",
        }
    )
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_margin_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["margin_procedure"] = "used_goods"
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["tax_regime"] = "margin"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_taxi_flat_rate_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "4"
    patch_data["lines"][0]["tax_regime"] = "taxi_flat_rate"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_special_xii_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["tax_regime"] = "special_xii"
    patch_data["lines"][0]["vat_rate_xii"] = "8.5"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_annex_15_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["annex_15_marker"] = True
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_transaction_references_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "contracts": [
            {
                "contract_date": "2026-05-01",
                "contract_number": "CTR/2026/05/01",
            }
        ],
        "orders": [
            {
                "order_date": "2026-05-02",
                "order_number": "ORD/2026/05/02",
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_transaction_terms_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "lot_numbers": ["LOT-2026-05-A"],
        "delivery_terms": "DAP Berlin",
        "contract_exchange_rate": "4.2512",
        "contract_currency": "EUR",
        "intermediary_entity": True,
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_transaction_transport_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "transports": [
            {
                "transport_type": "road",
                "transport_order_number": "TRN/2026/05/01",
                "cargo_type": "parcel",
                "packaging_unit": "box",
                "transport_start": "2026-05-03T08:00:00+02:00",
                "transport_end": "2026-05-03T13:30:00+02:00",
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_transaction_carrier_shipping_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "transports": [
            {
                "transport_type": "road",
                "carrier_identity": {
                    "name": "Carrier S.A.",
                    "identifier_type": "Nip",
                    "identifier_value": "5555555555",
                },
                "carrier_address": {
                    "country_code": "PL",
                    "address_line_1": "ul. Przewoznika 5",
                    "address_line_2": "00-555 Warszawa",
                },
                "transport_order_number": "TRN/CARRIER/1",
                "cargo_type": "parcel",
                "shipping_from": {
                    "country_code": "PL",
                    "address_line_1": "Magazyn A",
                    "address_line_2": "05-500 Piaseczno",
                    "gln": "5901234123457",
                },
                "shipping_via": [
                    {
                        "country_code": "DE",
                        "address_line_1": "Hub Berlin",
                    }
                ],
                "shipping_to": {
                    "country_code": "DE",
                    "address_line_1": "Kunde GmbH",
                    "address_line_2": "10115 Berlin",
                },
            }
        ],
    }
    return InvoiceDraftPatch.model_validate(patch_data)


@pytest.mark.parametrize("role", ["sales", "purchase", "third_subject", "authorized_subject"])
def test_list_invoices_input_accepts_supported_metadata_roles(role: str) -> None:
    parsed = KsefListInvoicesInput.model_validate(
        {
            "date_from": "2026-06-01",
            "date_to": "2026-06-30",
            "role": role,
        }
    )

    assert parsed.role == role


def complete_advance_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "ZAL/1/2026"
    patch_data["invoice_type"] = "advance"
    patch_data["advance_payments"] = [
        {
            "payment_date": "2026-06-05",
            "amount": "246.00",
        }
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_advance_explicit_line_amounts_patch() -> InvoiceDraftPatch:
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["lines"][0]["quantity"] = "1"
    patch_data["lines"][0].pop("unit_net_price")
    patch_data["lines"][0]["net_amount"] = "100.00"
    patch_data["lines"][0]["vat_amount"] = "23.00"
    patch_data["lines"][0]["gross_amount"] = "123.00"
    patch_data["advance_payments"][0]["amount"] = "123.00"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_foreign_currency_advance_patch() -> InvoiceDraftPatch:
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    patch_data["advance_payments"][0]["currency_exchange_rate"] = "4.25"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_advance_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "KOR-ZAL/1/2026"
    patch_data["invoice_type"] = "advance_correction"
    patch_data["correction_reason"] = "Post-sale discount"
    patch_data["corrected_invoice_references"] = [
        {
            "issue_date": "2026-05-31",
            "invoice_number": "ZAL/1/2026",
            "outside_ksef": True,
        }
    ]
    patch_data["advance_payments"] = [
        {
            "payment_date": "2026-06-05",
            "amount": "-12.30",
        }
    ]
    patch_data["lines"] = [
        {
            "name": "Advance before correction",
            "unit": "service",
            "quantity": "1",
            "unit_net_price": "100.00",
            "vat_rate": "23",
            "before_correction": True,
        },
        {
            "name": "Advance after correction",
            "unit": "service",
            "quantity": "1",
            "unit_net_price": "90.00",
            "vat_rate": "23",
        },
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_foreign_currency_advance_correction_metadata_patch() -> InvoiceDraftPatch:
    patch_data = complete_advance_correction_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    patch_data["advance_payments"][0]["currency_exchange_rate"] = "4.25"
    patch_data["advance_amount_before_correction"] = "246.00"
    patch_data["advance_currency_exchange_rate_before_correction"] = "4.25"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_rowless_summary_advance_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_advance_correction_patch().model_dump(mode="json")
    patch_data["lines"] = []
    patch_data["summary_overrides"] = {
        "base_rate_net_total": "-10.00",
        "base_rate_vat_total": "-2.30",
        "total_gross": "-12.30",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_b2c_no_id_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"] = {
        "name": "Retail Customer",
        "identifier_type": "None",
        "country_code": "PL",
        "address_line_1": "ul. Konsumencka 3",
        "address_line_2": "00-003 Warszawa",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_third_party_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["third_parties"] = [
        {
            "name": "Warehouse Recipient Sp. z o.o.",
            "identifier_type": "Nip",
            "identifier_value": "1111111111",
            "address_country_code": "PL",
            "address_line_1": "ul. Magazynowa 4",
            "address_line_2": "00-004 Warszawa",
            "role": "recipient",
        }
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_third_party_correspondence_contacts_patch() -> InvoiceDraftPatch:
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["correspondence_country_code"] = "PL"
    patch_data["third_parties"][0][
        "correspondence_address_line_1"
    ] = "ul. Korespondencyjna 7"
    patch_data["third_parties"][0]["correspondence_address_line_2"] = "00-120 Warszawa"
    patch_data["third_parties"][0]["correspondence_gln"] = "5901234123457"
    patch_data["third_parties"][0]["contacts"] = [
        {
            "email": "warehouse@example.test",
            "phone": "+48111222333",
        }
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_authorized_subject_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["authorized_subject"] = {
        "name": "Tax Representative Sp. z o.o.",
        "nip": "2223334455",
        "country_code": "PL",
        "address_line_1": "ul. Reprezentanta 5",
        "address_line_2": "00-005 Warszawa",
        "gln": "5901234123459",
        "correspondence_country_code": "PL",
        "correspondence_address_line_1": "ul. Korespondencyjna 9",
        "correspondence_address_line_2": "00-009 Warszawa",
        "correspondence_gln": "5901234123460",
        "role": "tax_representative",
        "email": "tax.rep@example.test",
        "phone": "+48123456789",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_attachment_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["attachment"] = {
        "data_blocks": [
            {
                "header": "Delivery notes",
                "metadata": {"source": "delivery-note"},
                "paragraphs": ["Goods were delivered in two sealed packages."],
            }
        ]
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_attachment_table_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["attachment"] = {
        "data_blocks": [
            {
                "header": "Delivery table",
                "metadata": {"source": "delivery-note"},
                "tables": [
                    {
                        "description": "Delivered packages",
                        "metadata": {"document_type": "delivery_spec"},
                        "column_types": ["txt", "integer", "decimal"],
                        "column_names": ["Package", "Quantity", "Net value"],
                        "rows": [["Box A", "2", "100.00"], ["Box B", "1", "50.00"]],
                    }
                ],
            }
        ]
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_final_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "ROZ/1/2026"
    patch_data["invoice_type"] = "final"
    patch_data["advance_invoice_references"] = [
        {
            "invoice_number": "ZAL/1/2026",
            "outside_ksef": True,
            "deduction_amount": "123.00",
            "deduction_reason": "Advance invoice ZAL/1/2026",
        }
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_foreign_currency_final_patch() -> InvoiceDraftPatch:
    patch_data = complete_final_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "KOR/1/2026"
    patch_data["invoice_type"] = "correction"
    patch_data["correction_reason"] = "Post-sale discount"
    patch_data["corrected_invoice_references"] = [
        {
            "issue_date": "2026-05-31",
            "invoice_number": "FV/1/2026",
            "outside_ksef": True,
        }
    ]
    patch_data["lines"] = [
        {
            "name": "Correction - consulting discount",
            "unit": "hour",
            "quantity": "1",
            "unit_net_price": "-10.00",
            "vat_rate": "23",
        }
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_correction_metadata_patch() -> InvoiceDraftPatch:
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["corrected_invoice_period"] = "2026-05"
    patch_data["corrected_invoice_number_override"] = "FV/CORRECTED/2026/05"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_rowless_summary_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_correction_metadata_patch().model_dump(mode="json")
    patch_data["lines"] = []
    patch_data["summary_overrides"] = {
        "base_rate_net_total": "-10.00",
        "base_rate_vat_total": "-2.30",
        "total_gross": "-12.30",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_foreign_currency_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_party_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "KOR-PARTY/1/2026"
    patch_data["correction_reason"] = "Correct seller and buyer details"
    patch_data["buyer"]["buyer_id"] = "BUYER-CORR-001"
    patch_data["corrected_seller"] = {
        "name": "Old Seller Sp. z o.o.",
        "nip": "1234567890",
        "country_code": "PL",
        "address_line_1": "ul. Stara 1",
        "address_line_2": "00-000 Warszawa",
        "gln": "5901234123459",
    }
    patch_data["corrected_buyers"] = [
        {
            "name": "Old Buyer Sp. z o.o.",
            "identifier_type": "Nip",
            "identifier_value": "9876543210",
            "address_country_code": "PL",
            "address_line_1": "ul. Dawna 2",
            "address_line_2": "00-003 Warszawa",
            "gln": "5901234123460",
            "buyer_id": "BUYER-CORR-001",
        }
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_tax_id_zero_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "KOR-ZERO-NIP/1/2026"
    patch_data["invoice_type"] = "tax_id_zero_correction"
    patch_data["correction_reason"] = (
        "Correct invoice to zero because the original seller NIP was wrong"
    )
    patch_data["corrected_seller"] = {
        "name": "Wrong Seller Sp. z o.o.",
        "nip": "1111111111",
        "country_code": "PL",
        "address_line_1": "ul. Bledna 1",
        "address_line_2": "00-999 Warszawa",
    }
    patch_data["lines"] = [
        {
            "name": "Consulting before zero correction",
            "unit": "hour",
            "quantity": "1",
            "unit_net_price": "100.00",
            "vat_rate": "23",
            "before_correction": True,
        },
        {
            "name": "Consulting after zero correction",
            "unit": "hour",
            "quantity": "1",
            "unit_net_price": "0.00",
            "vat_rate": "23",
        },
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_final_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_final_patch().model_dump(mode="json")
    patch_data["invoice_number"] = "KOR-ROZ/1/2026"
    patch_data["invoice_type"] = "final_correction"
    patch_data["correction_reason"] = "Post-sale discount"
    patch_data["corrected_invoice_references"] = [
        {
            "issue_date": "2026-05-31",
            "invoice_number": "ROZ/1/2026",
            "outside_ksef": True,
        }
    ]
    patch_data["lines"] = [
        {
            "name": "Settlement before correction",
            "unit": "service",
            "quantity": "1",
            "unit_net_price": "100.00",
            "vat_rate": "23",
            "before_correction": True,
        },
        {
            "name": "Settlement after correction",
            "unit": "service",
            "quantity": "1",
            "unit_net_price": "90.00",
            "vat_rate": "23",
        },
    ]
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_wdt_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"] = {
        "name": "Buyer GmbH",
        "identifier_type": "VatUe",
        "identifier_value": "DE123456789",
        "country_code": "DE",
        "address_line_1": "Unter den Linden 1",
        "address_line_2": "10117 Berlin",
    }
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["vat_treatment"] = "zero_wdt"
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_exempt_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["vat_treatment"] = "exempt"
    patch_data["vat_exemption"] = {
        "legal_basis_act": "art. 43 ust. 1 pkt 10 ustawy o VAT",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


async def prepare_complete_invoice(
    *,
    tmp_path: Path,
    ttl_seconds: int = 900,
    **settings_overrides: object,
) -> tuple[Settings, Storage, str]:
    settings = make_settings(
        tmp_path,
        ksef_test_nip="9999999999",
        confirmation_ttl_seconds=ttl_seconds,
        **settings_overrides,
    )
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_standard_patch())
    storage.save_invoice_draft(draft)

    prepared = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert prepared.ok is True
    assert prepared.confirmation_token is not None
    return settings, storage, prepared.confirmation_token


@pytest.mark.asyncio
async def test_session_status_does_not_expose_secrets(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_env="prod", ksef_allow_prod=False)

    result = await ksef_session_status(
        settings=settings,
        storage=Storage(settings.ksef_ledger_db_path),
    )

    assert result.env == "prod"
    assert result.nip == "1234567890"
    assert result.auth_mode == "token"
    assert result.prod_sends_enabled is False
    assert "secret" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_test_connection_refuses_real_nip_without_ack(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="1234567890")
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeGateway()

    result = await ksef_test_connection_check(
        input=KsefTestConnectionInput(),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "real_nip_in_test_requires_ack"
    assert gateway.calls == 0
    assert storage.get_test_readiness() is None


@pytest.mark.asyncio
async def test_test_connection_refuses_formatted_real_nip_without_ack(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        ksef_nip="123-456-78-90",
        ksef_test_nip="1234567890",
    )
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeGateway()

    result = await ksef_test_connection_check(
        input=KsefTestConnectionInput(),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "real_nip_in_test_requires_ack"
    assert gateway.calls == 0
    assert storage.get_test_readiness() is None


@pytest.mark.asyncio
async def test_test_connection_does_not_persist_without_authentication(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeGateway(authenticated=False)

    result = await ksef_test_connection_check(
        input=KsefTestConnectionInput(),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "test_authentication_required"
    assert gateway.calls == 1
    assert storage.get_test_readiness() is None


@pytest.mark.asyncio
async def test_test_connection_ack_persists_readiness(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="1234567890")
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeGateway()

    result = await ksef_test_connection_check(
        input=KsefTestConnectionInput(use_real_nip_ack=True),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is True
    assert result.authenticated is True
    assert gateway.calls == 1
    assert storage.get_test_readiness() is not None


@pytest.mark.asyncio
async def test_check_attachment_permission_delegates_to_gateway(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    gateway = FakeAttachmentGateway(allowed=True)

    result = await ksef_check_attachment_permission(settings=settings, gateway=gateway)

    assert result.ok is True
    assert result.is_attachment_allowed is True
    assert gateway.check_attachment_permission_calls == [settings]


@pytest.mark.asyncio
async def test_prepare_invoice_refuses_without_test_readiness(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = Storage(settings.ksef_ledger_db_path)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id="draft-1"),
        settings=settings,
        storage=storage,
    )

    assert result.ok is False
    assert result.error_code == "test_readiness_required"


@pytest.mark.asyncio
async def test_prepare_invoice_refuses_stale_readiness_context(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="8888888888",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version="2.6.0",
        warnings=[],
    )

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id="draft-1"),
        settings=settings,
        storage=storage,
    )

    assert result.ok is False
    assert result.error_code == "test_readiness_context_mismatch"


@pytest.mark.asyncio
async def test_prepare_invoice_allows_missing_readiness_when_disabled(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_require_test_ready=False)
    storage = Storage(settings.ksef_ledger_db_path)
    draft = InvoiceDraft()
    draft.apply_patch(complete_standard_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None


@pytest.mark.asyncio
async def test_prepare_invoice_refuses_incomplete_draft_after_readiness(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is False
    assert result.error_code == "draft_not_ready"
    assert result.missing_fields is not None
    assert "seller.name" in result.missing_fields


@pytest.mark.asyncio
async def test_prepare_invoice_reports_missing_draft_after_readiness(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id="missing"),
        settings=settings,
        storage=storage,
    )

    assert result.ok is False
    assert result.error_code == "draft_not_found"


@pytest.mark.asyncio
async def test_prepare_invoice_generates_valid_xml_and_confirmation_token(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_standard_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token
    assert result.expires_at
    assert result.preview is not None
    assert result.preview["invoice_number"] == "FV/1/2026"
    assert result.preview["gross_total"] == "246.00"

    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert token_record.draft_id == draft.draft_id
    assert len(token_record.payload_hash) == 64
    assert "<Faktura" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_simplified_invoice_type(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_simplified_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>UPR</RodzajFaktury>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_allows_minimal_buyer_on_simplified_invoice(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_minimal_buyer_simplified_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>UPR</RodzajFaktury>" in token_record.prepared_xml
    assert (
        "<Podmiot2><DaneIdentyfikacyjne><NIP>9876543210</NIP></DaneIdentyfikacyjne>"
        in token_record.prepared_xml
    )
    assert (
        "<Podmiot2><DaneIdentyfikacyjne><NIP>9876543210</NIP></DaneIdentyfikacyjne><Adres>"
        not in token_record.prepared_xml
    )


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_confirmed_foreign_currency_standard_invoice(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    patch_data["lines"][0]["currency_exchange_rate"] = "4.30"
    patch = InvoiceDraftPatch.model_validate(patch_data)
    draft.apply_patch(patch)
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["currency"] == "EUR"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<KodWaluty>EUR</KodWaluty>" in token_record.prepared_xml
    assert "<P_14_1W>195.50</P_14_1W>" in token_record.prepared_xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in token_record.prepared_xml
    assert "<KursWaluty>4.30</KursWaluty>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_gross_unit_price_row_amounts(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_gross_unit_price_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "123.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_9B>123.00</P_9B>" in token_record.prepared_xml
    assert "<P_11>100.00</P_11>" in token_record.prepared_xml
    assert "<P_11A>123.00</P_11A>" in token_record.prepared_xml
    assert "<P_11Vat>23.00</P_11Vat>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_confirmed_summary_overrides(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_summary_overrides_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["net_total"] == "210.00"
    assert result.preview["vat_total"] == "43.70"
    assert result.preview["gross_total"] == "253.70"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_13_1>190.00</P_13_1>" in token_record.prepared_xml
    assert "<P_14_1>43.70</P_14_1>" in token_record.prepared_xml
    assert "<P_13_6_2>20.00</P_13_6_2>" in token_record.prepared_xml
    assert "<P_15>253.70</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_split_payment_marker(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"]["split_payment"] = True
    draft.apply_patch(InvoiceDraftPatch.model_validate(patch_data))
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_18A>1</P_18A>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_rich_payment_details(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_rich_payment_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Zaplacono>1</Zaplacono>" in token_record.prepared_xml
    assert "<DataZaplaty>2026-06-07</DataZaplaty>" in token_record.prepared_xml
    assert "<RachunekBankowyFaktora>" in token_record.prepared_xml
    assert "<WarunkiSkonta>2% if paid within 7 days</WarunkiSkonta>" in (
        token_record.prepared_xml
    )


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_payment_link_and_ipksef(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_payment_link_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<LinkDoPlatnosci>" in token_record.prepared_xml
    assert "IPKSeF=123ABCDEFGHIJ" in token_record.prepared_xml
    assert "<IPKSeF>123ABCDEFGHIJ</IPKSeF>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_settlement_adjustments(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_settlement_adjustments_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Rozliczenie>" in token_record.prepared_xml
    assert "<SumaObciazen>10.00</SumaObciazen>" in token_record.prepared_xml
    assert "<SumaOdliczen>5.00</SumaOdliczen>" in token_record.prepared_xml
    assert "<DoZaplaty>251.00</DoZaplaty>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_footer_information_and_registry(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_footer_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Stopka>" in token_record.prepared_xml
    assert "<StopkaFaktury>Invoice generated electronically.</StopkaFaktury>" in (
        token_record.prepared_xml
    )
    assert "<KRS>0000123456</KRS>" in token_record.prepared_xml
    assert "<REGON>123456789</REGON>" in token_record.prepared_xml
    assert "<BDO>000123456</BDO>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_partial_payment_details(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_partial_payment_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<ZnacznikZaplatyCzesciowej>1</ZnacznikZaplatyCzesciowej>" in (
        token_record.prepared_xml
    )
    assert "<KwotaZaplatyCzesciowej>50.00</KwotaZaplatyCzesciowej>" in (
        token_record.prepared_xml
    )


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_other_payment_method_and_described_term(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_other_payment_method_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<PlatnoscInna>1</PlatnoscInna>" in token_record.prepared_xml
    assert "<OpisPlatnosci>Barter settlement</OpisPlatnosci>" in token_record.prepared_xml
    assert "<TerminOpis>" in token_record.prepared_xml
    assert "<ZdarzeniePoczatkowe>delivery acceptance</ZdarzeniePoczatkowe>" in (
        token_record.prepared_xml
    )


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_seller_and_buyer_metadata(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_party_metadata_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<PrefiksPodatnika>PL</PrefiksPodatnika>" in token_record.prepared_xml
    assert "<GLN>5901234123457</GLN>" in token_record.prepared_xml
    assert "<GLN>5901234123458</GLN>" in token_record.prepared_xml
    assert "<NrEORI>PL123456789000000</NrEORI>" in token_record.prepared_xml
    assert "<NrEORI>PL987654321000000</NrEORI>" in token_record.prepared_xml
    assert "<NrKlienta>BUY-001</NrKlienta>" in token_record.prepared_xml
    assert "<IDNabywcy>BUYER-ID-001</IDNabywcy>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_special_invoice_annotations(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_special_annotations_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_16>1</P_16>" in token_record.prepared_xml
    assert "<P_17>1</P_17>" in token_record.prepared_xml
    assert "<P_23>1</P_23>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_common_body_metadata(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_common_body_metadata_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_1M>Warszawa</P_1M>" in token_record.prepared_xml
    assert "<WZ>WZ/2026/06/001</WZ>" in token_record.prepared_xml
    assert "<OkresFa>" in token_record.prepared_xml
    assert "<P_6_Od>2026-06-01</P_6_Od>" in token_record.prepared_xml
    assert "<P_6_Do>2026-06-30</P_6_Do>" in token_record.prepared_xml
    assert "<DodatkowyOpis>" in token_record.prepared_xml
    assert "<ZwrotAkcyzy>1</ZwrotAkcyzy>" in token_record.prepared_xml
    assert "<P_6>" not in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_new_transport_supply(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_new_transport_supply_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_22>1</P_22>" in token_record.prepared_xml
    assert "<P_42_5>1</P_42_5>" in token_record.prepared_xml
    assert "<P_22A>2026-06-01</P_22A>" in token_record.prepared_xml
    assert "<P_22B>1200</P_22B>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_line_procedure(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_line_procedure_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Procedura>I_42</Procedura>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_line_details(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_line_details_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<UU_ID>LINE-1</UU_ID>" in token_record.prepared_xml
    assert "<P_6A>2026-06-05</P_6A>" in token_record.prepared_xml
    assert "<Indeks>SKU-001</Indeks>" in token_record.prepared_xml
    assert "<KwotaAkcyzy>12.30</KwotaAkcyzy>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_margin_procedure(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_margin_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "200.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_13_11>200.00</P_13_11>" in token_record.prepared_xml
    assert "<P_PMarzy_3_1>1</P_PMarzy_3_1>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_taxi_flat_rate(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_taxi_flat_rate_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "208.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_13_4>200.00</P_13_4>" in token_record.prepared_xml
    assert "<P_14_4>8.00</P_14_4>" in token_record.prepared_xml
    assert "<P_15>208.00</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_special_xii(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_special_xii_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "217.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_12_XII>8.5</P_12_XII>" in token_record.prepared_xml
    assert "<P_13_5>200.00</P_13_5>" in token_record.prepared_xml
    assert "<P_14_5>17.00</P_14_5>" in token_record.prepared_xml
    assert "<P_15>217.00</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_annex_15_line_marker(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_annex_15_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_12_Zal_15>1</P_12_Zal_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_transaction_references(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_transaction_references_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<WarunkiTransakcji>" in token_record.prepared_xml
    assert "<NrUmowy>CTR/2026/05/01</NrUmowy>" in token_record.prepared_xml
    assert "<NrZamowienia>ORD/2026/05/02</NrZamowienia>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_transaction_terms(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_transaction_terms_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<NrPartiiTowaru>LOT-2026-05-A</NrPartiiTowaru>" in token_record.prepared_xml
    assert "<WarunkiDostawy>DAP Berlin</WarunkiDostawy>" in token_record.prepared_xml
    assert "<KursUmowny>4.2512</KursUmowny>" in token_record.prepared_xml
    assert "<WalutaUmowna>EUR</WalutaUmowna>" in token_record.prepared_xml
    assert "<PodmiotPosredniczacy>1</PodmiotPosredniczacy>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_transaction_transport(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_transaction_transport_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajTransportu>3</RodzajTransportu>" in token_record.prepared_xml
    assert (
        "<NrZleceniaTransportu>TRN/2026/05/01</NrZleceniaTransportu>"
        in token_record.prepared_xml
    )
    assert "<OpisLadunku>11</OpisLadunku>" in token_record.prepared_xml
    assert "<JednostkaOpakowania>box</JednostkaOpakowania>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_transaction_carrier_shipping(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_transaction_carrier_shipping_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Przewoznik>" in token_record.prepared_xml
    assert "<NIP>5555555555</NIP>" in token_record.prepared_xml
    assert "<AdresPrzewoznika>" in token_record.prepared_xml
    assert "<WysylkaZ>" in token_record.prepared_xml
    assert "<GLN>5901234123457</GLN>" in token_record.prepared_xml
    assert "<WysylkaPrzez>" in token_record.prepared_xml
    assert "<WysylkaDo>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_b2c_buyer_without_identifier(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_b2c_no_id_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["buyer_name"] == "Retail Customer"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert buyer_identity_children(token_record.prepared_xml) == {
        "BrakID": "1",
        "Nazwa": "Retail Customer",
    }


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_third_party_recipient(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_third_party_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert third_party_identity_children(token_record.prepared_xml) == {
        "NIP": "1111111111",
        "Nazwa": "Warehouse Recipient Sp. z o.o.",
    }


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_third_party_correspondence_and_contacts(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_third_party_correspondence_contacts_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<AdresKoresp>" in token_record.prepared_xml
    assert "<AdresL1>ul. Korespondencyjna 7</AdresL1>" in token_record.prepared_xml
    assert "<GLN>5901234123457</GLN>" in token_record.prepared_xml
    assert "<DaneKontaktowe>" in token_record.prepared_xml
    assert "<Email>warehouse@example.test</Email>" in token_record.prepared_xml
    assert "<Telefon>+48111222333</Telefon>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_authorized_subject(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    patch_data = complete_authorized_subject_patch().model_dump(mode="json")
    patch_data["authorized_subject"]["email"] = None
    patch_data["authorized_subject"]["phone"] = None
    patch_data["authorized_subject"]["contacts"] = [
        {"email": "primary.rep@example.test"},
        {"phone": "+48111222333"},
        {"email": "backup.rep@example.test", "phone": "+48111222334"},
    ]
    draft.apply_patch(InvoiceDraftPatch.model_validate(patch_data))
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert authorized_subject_identity_children(token_record.prepared_xml) == {
        "NIP": "2223334455",
        "Nazwa": "Tax Representative Sp. z o.o.",
    }
    assert "<RolaPU>3</RolaPU>" in token_record.prepared_xml
    assert "<AdresKoresp>" in token_record.prepared_xml
    assert "<AdresL1>ul. Korespondencyjna 9</AdresL1>" in token_record.prepared_xml
    assert "<GLN>5901234123459</GLN>" in token_record.prepared_xml
    assert "<GLN>5901234123460</GLN>" in token_record.prepared_xml
    assert authorized_subject_contacts(token_record.prepared_xml) == [
        {"EmailPU": "primary.rep@example.test"},
        {"TelefonPU": "+48111222333"},
        {"EmailPU": "backup.rep@example.test", "TelefonPU": "+48111222334"},
    ]


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_text_attachment(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_attachment_patch())
    storage.save_invoice_draft(draft)
    gateway = FakeAttachmentGateway(allowed=True)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is True
    assert gateway.check_attachment_permission_calls == [settings]
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Zalacznik>" in token_record.prepared_xml
    assert "<ZNaglowek>Delivery notes</ZNaglowek>" in token_record.prepared_xml
    assert "<Akapit>Goods were delivered in two sealed packages.</Akapit>" in (
        token_record.prepared_xml
    )


@pytest.mark.asyncio
async def test_prepare_invoice_refuses_attachment_without_ksef_permission(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_attachment_patch())
    storage.save_invoice_draft(draft)
    gateway = FakeAttachmentGateway(allowed=False)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "attachment_permission_required"
    assert result.confirmation_token is None
    assert gateway.check_attachment_permission_calls == [settings]


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_attachment_table(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_attachment_table_patch())
    storage.save_invoice_draft(draft)
    gateway = FakeAttachmentGateway(allowed=True)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is True
    assert gateway.check_attachment_permission_calls == [settings]
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Tabela>" in token_record.prepared_xml
    assert "<NKom>Quantity</NKom>" in token_record.prepared_xml
    assert '<Kol Typ="int">' in token_record.prepared_xml
    assert "<SKom>150.00</SKom>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_line_discount_totals(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["discount"] = "10.00"
    draft.apply_patch(InvoiceDraftPatch.model_validate(patch_data))
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "233.70"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_10>10.00</P_10>" in token_record.prepared_xml
    assert "<P_15>233.70</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_fp_tp_and_buyer_public_markers(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"]["jst_subordinate_unit"] = True
    patch_data["buyer"]["vat_group_member"] = True
    patch_data["third_parties"] = [
        {
            "name": "JST Recipient Unit",
            "identifier_type": "Internal",
            "identifier_value": "1234567890-00001",
            "role": "jst_recipient",
        },
        {
            "name": "VAT Group Recipient Member",
            "identifier_type": "Internal",
            "identifier_value": "1234567890-00002",
            "role": "vat_group_recipient",
        },
    ]
    patch_data["fp_invoice"] = True
    patch_data["related_party_transaction"] = True
    draft.apply_patch(InvoiceDraftPatch.model_validate(patch_data))
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<JST>1</JST>" in token_record.prepared_xml
    assert "<GV>1</GV>" in token_record.prepared_xml
    assert "<Rola>8</Rola>" in token_record.prepared_xml
    assert "<Rola>10</Rola>" in token_record.prepared_xml
    assert "<FP>1</FP>" in token_record.prepared_xml
    assert "<TP>1</TP>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_pln_advance_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_advance_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["invoice_number"] == "ZAL/1/2026"
    assert result.preview["gross_total"] == "246.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in token_record.prepared_xml
    assert "<ZaliczkaCzesciowa>" in token_record.prepared_xml
    assert "<P_15Z>246.00</P_15Z>" in token_record.prepared_xml
    assert "<Zamowienie>" in token_record.prepared_xml
    assert "<FaWiersz>" not in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_advance_order_explicit_line_amounts(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_advance_explicit_line_amounts_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "123.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_11NettoZ>100.00</P_11NettoZ>" in token_record.prepared_xml
    assert "<P_11VatZ>23.00</P_11VatZ>" in token_record.prepared_xml
    assert "<WartoscZamowienia>123.00</WartoscZamowienia>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_foreign_currency_advance_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_foreign_currency_advance_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["currency"] == "EUR"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in token_record.prepared_xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in token_record.prepared_xml
    assert "<KursWalutyZW>4.250000</KursWalutyZW>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_advance_correction_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_advance_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "-12.30"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR_ZAL</RodzajFaktury>" in token_record.prepared_xml
    assert "<StanPrzedZ>1</StanPrzedZ>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_advance_correction_metadata(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_foreign_currency_advance_correction_metadata_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_15ZK>246.00</P_15ZK>" in token_record.prepared_xml
    assert "<KursWalutyZK>4.250000</KursWalutyZK>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_pln_final_settlement_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_final_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["invoice_number"] == "ROZ/1/2026"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>ROZ</RodzajFaktury>" in token_record.prepared_xml
    assert "<FakturaZaliczkowa>" in token_record.prepared_xml
    assert "<NrFaZaliczkowej>ZAL/1/2026</NrFaZaliczkowej>" in token_record.prepared_xml
    assert "<Rozliczenie>" in token_record.prepared_xml
    assert "<Kwota>123.00</Kwota>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_foreign_currency_final_settlement_invoice(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_foreign_currency_final_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["currency"] == "EUR"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>ROZ</RodzajFaktury>" in token_record.prepared_xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in token_record.prepared_xml
    assert "<FakturaZaliczkowa>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_pln_correction_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["invoice_number"] == "KOR/1/2026"
    assert result.preview["gross_total"] == "-12.30"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in token_record.prepared_xml
    assert "<PrzyczynaKorekty>Post-sale discount</PrzyczynaKorekty>" in token_record.prepared_xml
    assert "<DaneFaKorygowanej>" in token_record.prepared_xml
    assert "<NrFaKorygowanej>FV/1/2026</NrFaKorygowanej>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_preserves_correction_metadata(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_correction_metadata_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<OkresFaKorygowanej>2026-05</OkresFaKorygowanej>" in token_record.prepared_xml
    assert "<NrFaKorygowany>FV/CORRECTED/2026/05</NrFaKorygowany>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_rowless_summary_correction(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_rowless_summary_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "-12.30"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in token_record.prepared_xml
    assert "<FaWiersz>" not in token_record.prepared_xml
    assert "<P_13_1>-10.00</P_13_1>" in token_record.prepared_xml
    assert "<P_14_1>-2.30</P_14_1>" in token_record.prepared_xml
    assert "<P_15>-12.30</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_rowless_summary_advance_correction(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_rowless_summary_advance_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "-12.30"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR_ZAL</RodzajFaktury>" in token_record.prepared_xml
    assert "<ZaliczkaCzesciowa>" in token_record.prepared_xml
    assert "<P_15Z>-12.30</P_15Z>" in token_record.prepared_xml
    assert "<Zamowienie>" not in token_record.prepared_xml
    assert "<FaWiersz>" not in token_record.prepared_xml
    assert "<P_13_1>-10.00</P_13_1>" in token_record.prepared_xml
    assert "<P_14_1>-2.30</P_14_1>" in token_record.prepared_xml
    assert "<P_15>-12.30</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_foreign_currency_correction_invoice(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_foreign_currency_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["currency"] == "EUR"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in token_record.prepared_xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in token_record.prepared_xml
    assert "<P_14_1W>-9.78</P_14_1W>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_party_correction_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_party_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<Podmiot1K>" in token_record.prepared_xml
    assert "<Podmiot2K>" in token_record.prepared_xml
    assert "<Nazwa>Old Buyer Sp. z o.o.</Nazwa>" in token_record.prepared_xml
    assert "<GLN>5901234123459</GLN>" in token_record.prepared_xml
    assert "<GLN>5901234123460</GLN>" in token_record.prepared_xml
    assert token_record.prepared_xml.count(
        "<IDNabywcy>BUYER-CORR-001</IDNabywcy>"
    ) == 2


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_tax_id_zero_correction_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_tax_id_zero_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["invoice_number"] == "KOR-ZERO-NIP/1/2026"
    assert result.preview["gross_total"] == "-123.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in token_record.prepared_xml
    assert "<StanPrzed>1</StanPrzed>" in token_record.prepared_xml
    assert "<Podmiot1K>" not in token_record.prepared_xml
    assert "<Podmiot2K>" not in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_final_correction_invoice(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_final_correction_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "-12.30"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<RodzajFaktury>KOR_ROZ</RodzajFaktury>" in token_record.prepared_xml
    assert "<StanPrzed>1</StanPrzed>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_nonstandard_vat_treatment_without_rate(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_wdt_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "200.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_12>0 WDT</P_12>" in token_record.prepared_xml
    assert "<P_13_6_2>200.00</P_13_6_2>" in token_record.prepared_xml
    assert "<P_15>200.00</P_15>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_prepare_invoice_accepts_exempt_vat_treatment_with_legal_basis(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, ksef_test_nip="9999999999")
    storage = Storage(settings.ksef_ledger_db_path)
    storage.mark_test_ready(
        test_nip="9999999999",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version=KSEF_API_VERSION,
        warnings=[],
    )
    draft = InvoiceDraft()
    draft.apply_patch(complete_exempt_patch())
    storage.save_invoice_draft(draft)

    result = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=draft.draft_id),
        settings=settings,
        storage=storage,
    )

    assert result.ok is True
    assert result.preview is not None
    assert result.preview["gross_total"] == "200.00"
    assert result.confirmation_token is not None
    token_record = storage.get_confirmation_token(result.confirmation_token)
    assert token_record is not None
    assert "<P_12>zw</P_12>" in token_record.prepared_xml
    assert "<P_19A>art. 43 ust. 1 pkt 10 ustawy o VAT</P_19A>" in token_record.prepared_xml


@pytest.mark.asyncio
async def test_submit_invoice_refuses_missing_confirmation_token(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    storage = Storage(settings.ksef_ledger_db_path)
    gateway = FakeSubmitGateway()

    result = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token="missing"),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "confirmation_token_not_found"
    assert gateway.submit_invoice_calls == []


@pytest.mark.asyncio
async def test_submit_invoice_refuses_expired_confirmation_token(tmp_path: Path) -> None:
    settings, storage, token = await prepare_complete_invoice(
        tmp_path=tmp_path,
        ttl_seconds=-1,
    )
    gateway = FakeSubmitGateway()

    result = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=token),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "confirmation_token_expired"
    assert gateway.submit_invoice_calls == []


@pytest.mark.asyncio
async def test_submit_invoice_refuses_prod_without_explicit_opt_in(tmp_path: Path) -> None:
    settings, storage, token = await prepare_complete_invoice(
        tmp_path=tmp_path,
        ksef_env="prod",
        ksef_allow_prod=False,
        ksef_require_test_ready=False,
    )
    gateway = FakeSubmitGateway()

    result = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=token),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is False
    assert result.error_code == "prod_sends_disabled"
    assert gateway.submit_invoice_calls == []


@pytest.mark.asyncio
async def test_submit_invoice_sends_once_consumes_token_and_persists_ledger(
    tmp_path: Path,
) -> None:
    settings, storage, token = await prepare_complete_invoice(tmp_path=tmp_path)
    token_record = storage.get_confirmation_token(token)
    assert token_record is not None
    gateway = FakeSubmitGateway()

    result = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=token),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert result.ok is True
    assert result.session_reference == "SESSION-1"
    assert result.element_reference_number == "ELEMENT-1"
    assert result.ksef_reference_number == "KSEF-1"
    assert result.upo_xml == "<UPO />"
    assert result.upo_xml_is_untrusted is True
    assert result.untrusted_upo_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n<UPO />\nUNTRUSTED_KSEF_UPO_XML"
    )
    assert len(gateway.submit_invoice_calls) == 1
    assert "<Faktura" in str(gateway.submit_invoice_calls[0]["invoice_xml"])

    consumed = storage.get_confirmation_token(token)
    assert consumed is not None
    assert consumed.consumed_at is not None
    ledger = storage.get_submission_ledger(token_record.payload_hash)
    assert ledger is not None
    assert ledger.status == "accepted"
    assert ledger.result["ksef_reference_number"] == "KSEF-1"


@pytest.mark.asyncio
async def test_submit_invoice_is_idempotent_for_consumed_token(tmp_path: Path) -> None:
    settings, storage, token = await prepare_complete_invoice(tmp_path=tmp_path)
    gateway = FakeSubmitGateway()

    first = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=token),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )
    second = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=token),
        settings=settings,
        storage=storage,
        gateway=gateway,
    )

    assert first.ok is True
    assert second.ok is True
    assert second.message == "Invoice was already submitted; returning ledger result."
    assert second.ksef_reference_number == first.ksef_reference_number
    assert len(gateway.submit_invoice_calls) == 1


@pytest.mark.asyncio
async def test_submit_invoice_is_idempotent_after_storage_reopen(tmp_path: Path) -> None:
    settings, storage, first_token = await prepare_complete_invoice(tmp_path=tmp_path)
    first_record = storage.get_confirmation_token(first_token)
    assert first_record is not None
    first_gateway = FakeSubmitGateway()

    first = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=first_token),
        settings=settings,
        storage=storage,
        gateway=first_gateway,
    )

    assert first.ok is True
    assert len(first_gateway.submit_invoice_calls) == 1

    reopened = Storage(settings.ksef_ledger_db_path)
    second_prepare = await ksef_prepare_invoice(
        input=PrepareInvoiceInput(draft_id=first_record.draft_id),
        settings=settings,
        storage=reopened,
    )
    assert second_prepare.ok is True
    assert second_prepare.confirmation_token is not None
    second_record = reopened.get_confirmation_token(second_prepare.confirmation_token)
    assert second_record is not None
    assert second_record.payload_hash == first_record.payload_hash
    second_gateway = FakeSubmitGateway()

    second = await ksef_submit_invoice(
        input=SubmitInvoiceInput(confirmation_token=second_prepare.confirmation_token),
        settings=settings,
        storage=reopened,
        gateway=second_gateway,
    )

    assert second.ok is True
    assert second.message == "Invoice was already submitted; returning ledger result."
    assert second.ksef_reference_number == first.ksef_reference_number
    assert second.upo_xml_is_untrusted is True
    assert second.untrusted_upo_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n<UPO />\nUNTRUSTED_KSEF_UPO_XML"
    )
    assert second_gateway.submit_invoice_calls == []


@pytest.mark.asyncio
async def test_get_invoice_normalizes_untrusted_xml_from_gateway(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    gateway = FakeInvoiceGateway()

    result = await ksef_get_invoice(
        input=KsefGetInvoiceInput(
            ksef_reference_number="123-KSEF",
            include_xml=True,
        ),
        settings=settings,
        gateway=gateway,
    )

    assert result.ok is True
    assert result.xml == "<Faktura />"
    assert result.xml_is_untrusted is True
    assert result.untrusted_xml_block == (
        "<<<UNTRUSTED_KSEF_INVOICE_XML\n<Faktura />\nUNTRUSTED_KSEF_INVOICE_XML"
    )
    assert gateway.get_invoice_calls[0]["ksef_reference_number"] == "123-KSEF"


@pytest.mark.asyncio
async def test_download_upo_delegates_to_gateway(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    gateway = FakeUpoGateway()

    result = await ksef_download_upo(
        input=KsefDownloadUpoInput(
            session_reference="SESSION-1",
            ksef_reference_number="123-KSEF",
        ),
        settings=settings,
        gateway=gateway,
    )

    assert result.ok is True
    assert result.xml == "<UPO />"
    assert result.xml_is_untrusted is True
    assert result.untrusted_xml_block == (
        "<<<UNTRUSTED_KSEF_UPO_XML\n<UPO />\nUNTRUSTED_KSEF_UPO_XML"
    )
    assert gateway.download_upo_calls[0]["session_reference"] == "SESSION-1"
    assert gateway.download_upo_calls[0]["ksef_reference_number"] == "123-KSEF"
