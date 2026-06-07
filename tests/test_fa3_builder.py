from datetime import date, datetime
from decimal import Decimal
from xml.etree import ElementTree as ET

import pytest

from ksef_mcp.draft.models import AuthorizedSubjectContact, InvoiceDraft, InvoiceDraftPatch
from ksef_mcp.ksef.fa3_builder import build_fa3_xml
from ksef_mcp.tools.validate import ksef_validate_fa3_xml


def buyer_identity_children(xml: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    identity = root.find(".//{*}Podmiot2/{*}DaneIdentyfikacyjne")
    assert identity is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(identity)}


def party_address_children(xml: str, party_name: str, address_name: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    address = root.find(f".//{{*}}{party_name}/{{*}}{address_name}")
    assert address is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(address)}


def third_party_identity_children(xml: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    identity = root.find(".//{*}Podmiot3/{*}DaneIdentyfikacyjne")
    assert identity is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(identity)}


def third_party_role(xml: str) -> str | None:
    root = ET.fromstring(xml)
    role = root.find(".//{*}Podmiot3/{*}Rola")
    assert role is not None
    return role.text


def authorized_subject_identity_children(xml: str) -> dict[str, str | None]:
    root = ET.fromstring(xml)
    identity = root.find(".//{*}PodmiotUpowazniony/{*}DaneIdentyfikacyjne")
    assert identity is not None
    return {child.tag.rsplit("}", 1)[-1]: child.text for child in list(identity)}


def authorized_subject_role(xml: str) -> str | None:
    root = ET.fromstring(xml)
    role = root.find(".//{*}PodmiotUpowazniony/{*}RolaPU")
    assert role is not None
    return role.text


def authorized_subject_contacts(xml: str) -> list[dict[str, str | None]]:
    root = ET.fromstring(xml)
    return [
        {child.tag.rsplit("}", 1)[-1]: child.text for child in list(contact)}
        for contact in root.findall(".//{*}PodmiotUpowazniony/{*}DaneKontaktowe")
    ]


def ready_draft() -> InvoiceDraft:
    draft = InvoiceDraft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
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
    )
    return draft


def ready_simplified_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.invoice_type = "simplified"
    return draft


def ready_minimal_buyer_simplified_draft() -> InvoiceDraft:
    draft = ready_simplified_draft()
    draft.buyer.name = None
    draft.buyer.country_code = None
    draft.buyer.address_line_1 = None
    draft.buyer.address_line_2 = None
    return draft


def ready_eur_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
            }
        )
    )
    return draft


def ready_eur_line_exchange_rate_draft() -> InvoiceDraft:
    draft = ready_eur_draft()
    draft.lines[0].currency_exchange_rate = Decimal("4.30")
    return draft


def ready_gross_unit_price_draft() -> InvoiceDraft:
    draft = ready_draft()
    line = draft.lines[0]
    line.quantity = Decimal("1")
    line.unit_net_price = None
    line.unit_price_gross = Decimal("123.00")
    return draft


def ready_explicit_line_amounts_draft() -> InvoiceDraft:
    draft = ready_draft()
    line = draft.lines[0]
    line.quantity = Decimal("1")
    line.unit_net_price = None
    line.net_amount = Decimal("100.00")
    line.vat_amount = Decimal("23.00")
    line.gross_amount = Decimal("123.00")
    return draft


def ready_summary_overrides_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "summary_overrides": {
                    "base_rate_net_total": "190.00",
                    "base_rate_vat_total": "43.70",
                    "zero_rate_wdt_total": "20.00",
                    "total_gross": "253.70",
                }
            }
        )
    )
    return draft


def ready_advance_explicit_line_amounts_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    line = draft.lines[0]
    line.quantity = Decimal("1")
    line.unit_net_price = None
    line.net_amount = Decimal("100.00")
    line.vat_amount = Decimal("23.00")
    line.gross_amount = Decimal("123.00")
    draft.advance_payments[0].amount = Decimal("123.00")
    return draft


def ready_advance_gross_unit_input_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    line = draft.lines[0]
    line.quantity = Decimal("1")
    line.unit_net_price = None
    line.unit_price_gross = Decimal("123.00")
    draft.advance_payments[0].amount = Decimal("123.00")
    return draft


def ready_split_payment_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.payment.split_payment = True
    return draft


def ready_rich_payment_details_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "payment": {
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
            }
        )
    )
    return draft


def ready_paid_without_terms_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "payment": {
                    "settlement_status": "paid",
                    "payment_date": "2026-06-07",
                }
            }
        )
    )
    return draft


def ready_party_correspondence_and_other_buyer_identity_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "seller": {
                    "name": "Seller Sp. z o.o.",
                    "nip": "1234567890",
                    "country_code": "PL",
                    "address_line_1": "ul. Testowa 1",
                    "address_line_2": "00-001 Warszawa",
                    "taxpayer_status": "liquidation",
                    "correspondence_country_code": "PL",
                    "correspondence_address_line_1": "ul. Korespondencyjna 3",
                    "correspondence_address_line_2": "00-003 Warszawa",
                    "correspondence_gln": "5901234123457",
                },
                "buyer": {
                    "name": "Buyer Branch Sp. z o.o.",
                    "identifier_type": "Other",
                    "identifier_value": "US-TAX-123",
                    "identity_country_code": "US",
                    "country_code": "PL",
                    "address_line_1": "ul. Lokalna 4",
                    "address_line_2": "00-004 Warszawa",
                    "correspondence_country_code": "DE",
                    "correspondence_address_line_1": "Postfach 123",
                    "correspondence_address_line_2": "10115 Berlin",
                    "correspondence_gln": "5901234123464",
                },
            }
        )
    )
    return draft


def ready_payment_link_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "payment": {
                    "method": "transfer",
                    "due_date": "2026-06-20",
                    "payment_link": (
                        "https://payments.example.com/pay?invoice=FV1"
                        "&IPKSeF=123ABCDEFGHIJ"
                    ),
                    "ipksef": "123ABCDEFGHIJ",
                }
            }
        )
    )
    return draft


def ready_settlement_adjustments_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "settlement": {
                    "charges": [
                        {"amount": "10.00", "reason": "Delivery surcharge"},
                    ],
                    "deductions": [
                        {"amount": "5.00", "reason": "Promotional credit"},
                    ],
                }
            }
        )
    )
    return draft


def ready_correction_settlement_adjustments_draft() -> InvoiceDraft:
    draft = ready_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "settlement": {
                    "charges": [
                        {"amount": "10.00", "reason": "Correction surcharge"},
                    ],
                    "deductions": [
                        {"amount": "5.00", "reason": "Correction credit"},
                    ],
                }
            }
        )
    )
    return draft


def ready_advance_settlement_adjustments_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "settlement": {
                    "charges": [
                        {"amount": "10.00", "reason": "Advance surcharge"},
                    ],
                    "deductions": [
                        {"amount": "5.00", "reason": "Advance credit"},
                    ],
                }
            }
        )
    )
    return draft


def ready_advance_correction_settlement_adjustments_draft() -> InvoiceDraft:
    draft = ready_advance_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "settlement": {
                    "charges": [
                        {"amount": "10.00", "reason": "Advance correction surcharge"},
                    ],
                    "deductions": [
                        {"amount": "5.00", "reason": "Advance correction credit"},
                    ],
                }
            }
        )
    )
    return draft


def ready_footer_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "footer": {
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
            }
        )
    )
    return draft


def ready_partial_payment_details_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "payment": {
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
            }
        )
    )
    return draft


def ready_other_payment_method_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "payment": {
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
            }
        )
    )
    return draft


def ready_party_metadata_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "seller": {
                    "name": "Seller Sp. z o.o.",
                    "nip": "1234567890",
                    "country_code": "PL",
                    "address_line_1": "ul. Testowa 1",
                    "address_line_2": "00-001 Warszawa",
                    "gln": "5901234123457",
                    "vat_prefix": "PL",
                    "eori_number": "PL123456789000000",
                    "email": "billing@example.com",
                    "phone": "+48123456789",
                },
                "buyer": {
                    "name": "Buyer Sp. z o.o.",
                    "identifier_type": "Nip",
                    "identifier_value": "9876543210",
                    "country_code": "PL",
                    "address_line_1": "ul. Kupujaca 2",
                    "address_line_2": "00-002 Warszawa",
                    "gln": "5901234123458",
                    "eori_number": "PL987654321000000",
                    "customer_number": "BUY-001",
                    "buyer_id": "BUYER-ID-001",
                    "email": "ap@example.com",
                    "phone": "+48987654321",
                },
            }
        )
    )
    return draft


def ready_discount_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.lines[0].discount = Decimal("10.00")
    return draft


def ready_gtu_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.lines[0].gtu_code = "GTU_12"
    return draft


def ready_line_procedure_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.lines[0].procedure = "I_42"
    return draft


def ready_line_details_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [
                    {
                        "name": "Detailed item",
                        "unit": "piece",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_rate": "23",
                        "supply_date": "2026-06-05",
                        "unique_id": "LINE-1",
                        "sku": "SKU-001",
                        "gtin": "05901234123457",
                        "pkwiu": "62.02.30.0",
                        "cn": "84713000",
                        "pkob": "1122",
                        "excise_amount": "12.30",
                    }
                ]
            }
        )
    )
    return draft


def ready_common_body_metadata_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "issue_place": "Warszawa",
                "warehouse_documents": ["WZ/2026/06/001", "WZ/2026/06/002"],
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
    )
    return draft


def ready_billing_period_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "sale_date": "2026-06-30",
                "billing_period_start": "2026-06-01",
            }
        )
    )
    return draft


def ready_annex_15_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.lines[0].annex_15_marker = True
    return draft


def ready_transaction_references_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "transaction_conditions": {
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
                },
            }
        )
    )
    return draft


def ready_transaction_terms_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "transaction_conditions": {
                    "lot_numbers": ["LOT-2026-05-A", "LOT-2026-05-B"],
                    "delivery_terms": "DAP Berlin",
                    "contract_exchange_rate": "4.2512",
                    "contract_currency": "EUR",
                    "intermediary_entity": True,
                },
            }
        )
    )
    return draft


def ready_transaction_transport_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "transaction_conditions": {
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
                },
            }
        )
    )
    return draft


def ready_transaction_other_transport_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "transaction_conditions": {
                    "transports": [
                        {
                            "other_transport": True,
                            "other_transport_description": "courier relay",
                            "transport_order_number": "TRN/OTHER/1",
                            "other_cargo": True,
                            "other_cargo_description": "mixed lab samples",
                            "packaging_unit": "sealed box",
                        }
                    ],
                },
            }
        )
    )
    return draft


def ready_transaction_carrier_shipping_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "transaction_conditions": {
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
                },
            }
        )
    )
    return draft


def ready_margin_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "margin_procedure": "used_goods",
                "lines": [
                    {
                        "name": "Used goods",
                        "unit": "piece",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "tax_regime": "margin",
                    }
                ],
            }
        )
    )
    return draft


def ready_taxi_flat_rate_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [
                    {
                        "name": "Taxi ride",
                        "unit": "service",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_rate": "4",
                        "tax_regime": "taxi_flat_rate",
                    }
                ],
            }
        )
    )
    return draft


def ready_special_xii_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [
                    {
                        "name": "Title XII service",
                        "unit": "service",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "tax_regime": "special_xii",
                        "vat_rate_xii": "8.5",
                    }
                ],
            }
        )
    )
    return draft


def ready_jst_gv_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.buyer.jst_subordinate_unit = True
    draft.buyer.vat_group_member = True
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "third_parties": [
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
            }
        )
    )
    return draft


def ready_jst_gv_without_third_parties_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.buyer.jst_subordinate_unit = True
    draft.buyer.vat_group_member = True
    return draft


def ready_fp_tp_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.fp_invoice = True
    draft.related_party_transaction = True
    return draft


def ready_special_annotations_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "cash_accounting": True,
                "self_billing": True,
                "simplified_procedure": True,
            }
        )
    )
    return draft


def ready_new_transport_supply_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "new_transport_supply": {
                    "article_42_5_required": True,
                    "items": [
                        {
                            "available_from": "2026-06-01",
                            "row_number": 1,
                            "brand": "Tesla",
                            "model": "Model Y",
                            "color": "black",
                            "registration_number": "WX12345",
                            "production_year": "2026",
                            "land_vehicle_mileage": "1200",
                            "vin": "5YJYGDEE0MF123456",
                            "land_vehicle_type": "passenger car",
                        }
                    ],
                },
            }
        )
    )
    return draft


def ready_third_party_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "third_parties": [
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
            }
        )
    )
    return draft


def ready_third_party_correspondence_contacts_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "third_parties": [
                    {
                        "name": "Warehouse Recipient Sp. z o.o.",
                        "identifier_type": "Nip",
                        "identifier_value": "1111111111",
                        "address_country_code": "PL",
                        "address_line_1": "ul. Magazynowa 4",
                        "address_line_2": "00-004 Warszawa",
                        "role": "recipient",
                        "correspondence_country_code": "PL",
                        "correspondence_address_line_1": "ul. Korespondencyjna 7",
                        "correspondence_address_line_2": "00-120 Warszawa",
                        "correspondence_gln": "5901234123457",
                        "contacts": [
                            {
                                "email": "warehouse@example.test",
                                "phone": "+48111222333",
                            }
                        ],
                    }
                ]
            }
        )
    )
    return draft


def ready_authorized_subject_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "authorized_subject": {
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
            }
        )
    )
    return draft


def ready_attachment_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "attachment": {
                    "data_blocks": [
                        {
                            "header": "Delivery notes",
                            "metadata": {"source": "delivery-note"},
                            "paragraphs": [
                                "Goods were delivered in two sealed packages.",
                            ],
                        }
                    ]
                }
            }
        )
    )
    return draft


def ready_attachment_table_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "attachment": {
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
            }
        )
    )
    return draft


def ready_advance_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "ZAL/1/2026",
                "invoice_type": "advance",
                "advance_payments": [
                    {
                        "payment_date": "2026-06-05",
                        "amount": "246.00",
                    }
                ],
            }
        )
    )
    return draft


def ready_advance_annex_15_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.lines[0].annex_15_marker = True
    return draft


def ready_advance_order_total_override_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.advance_order_total = Decimal("1000.00")
    return draft


def ready_advance_transaction_references_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "transaction_conditions": {
                    "orders": [
                        {
                            "order_date": "2026-05-02",
                            "order_number": "ORD/2026/05/02",
                        }
                    ],
                },
            }
        )
    )
    return draft


def ready_foreign_currency_advance_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
                "advance_payments": [
                    {
                        "payment_date": "2026-06-05",
                        "amount": "246.00",
                        "currency_exchange_rate": "4.25",
                    }
                ],
            }
        )
    )
    return draft


def ready_advance_correction_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "KOR-ZAL/1/2026",
                "invoice_type": "advance_correction",
                "correction_reason": "Post-sale discount",
                "corrected_invoice_references": [
                    {
                        "issue_date": "2026-05-31",
                        "invoice_number": "ZAL/1/2026",
                        "outside_ksef": True,
                    }
                ],
                "advance_payments": [
                    {
                        "payment_date": "2026-06-05",
                        "amount": "-12.30",
                    }
                ],
                "lines": [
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
                ],
            }
        )
    )
    return draft


def ready_foreign_currency_advance_correction_before_amount_draft() -> InvoiceDraft:
    draft = ready_advance_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
                "advance_payments": [
                    {
                        "payment_date": "2026-06-05",
                        "amount": "-12.30",
                        "currency_exchange_rate": "4.25",
                    }
                ],
                "advance_amount_before_correction": "246.00",
                "advance_currency_exchange_rate_before_correction": "4.25",
            }
        )
    )
    return draft


def ready_rowless_summary_advance_correction_draft() -> InvoiceDraft:
    draft = ready_advance_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [],
                "summary_overrides": {
                    "base_rate_net_total": "-10.00",
                    "base_rate_vat_total": "-2.30",
                    "total_gross": "-12.30",
                },
            }
        )
    )
    return draft


def ready_b2c_no_id_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "buyer": {
                    "name": "Retail Customer",
                    "identifier_type": "None",
                    "country_code": "PL",
                    "address_line_1": "ul. Konsumencka 3",
                    "address_line_2": "00-003 Warszawa",
                }
            }
        )
    )
    return draft


def ready_final_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "ROZ/1/2026",
                "invoice_type": "final",
                "advance_invoice_references": [
                    {
                        "invoice_number": "ZAL/1/2026",
                        "outside_ksef": True,
                        "deduction_amount": "123.00",
                        "deduction_reason": "Advance invoice ZAL/1/2026",
                    }
                ],
            }
        )
    )
    return draft


def ready_foreign_currency_final_draft() -> InvoiceDraft:
    draft = ready_final_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
            }
        )
    )
    return draft


def ready_correction_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "KOR/1/2026",
                "invoice_type": "correction",
                "correction_reason": "Post-sale discount",
                "corrected_invoice_references": [
                    {
                        "issue_date": "2026-05-31",
                        "invoice_number": "FV/1/2026",
                        "outside_ksef": True,
                    }
                ],
                "lines": [
                    {
                        "name": "Correction - consulting discount",
                        "unit": "hour",
                        "quantity": "1",
                        "unit_net_price": "-10.00",
                        "vat_rate": "23",
                    }
                ],
            }
        )
    )
    return draft


def ready_correction_metadata_draft() -> InvoiceDraft:
    draft = ready_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "corrected_invoice_period": "2026-05",
                "corrected_invoice_number_override": "FV/CORRECTED/2026/05",
            }
        )
    )
    return draft


def ready_rowless_summary_correction_draft() -> InvoiceDraft:
    draft = ready_correction_metadata_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [],
                "summary_overrides": {
                    "base_rate_net_total": "-10.00",
                    "base_rate_vat_total": "-2.30",
                    "total_gross": "-12.30",
                },
            }
        )
    )
    return draft


def ready_foreign_currency_correction_draft() -> InvoiceDraft:
    draft = ready_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
            }
        )
    )
    return draft


def ready_party_correction_draft() -> InvoiceDraft:
    draft = ready_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "KOR-PARTY/1/2026",
                "correction_reason": "Correct seller and buyer details",
                "corrected_seller": {
                    "name": "Old Seller Sp. z o.o.",
                    "nip": "1234567890",
                    "country_code": "PL",
                    "address_line_1": "ul. Stara 1",
                    "address_line_2": "00-000 Warszawa",
                    "gln": "5901234123459",
                },
                "corrected_buyers": [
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
                ],
            }
        )
    )
    assert draft.buyer is not None
    draft.buyer.buyer_id = "BUYER-CORR-001"
    return draft


def ready_tax_id_zero_correction_draft() -> InvoiceDraft:
    draft = ready_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "KOR-ZERO-NIP/1/2026",
                "invoice_type": "tax_id_zero_correction",
                "correction_reason": (
                    "Correct invoice to zero because the original seller NIP was wrong"
                ),
                "corrected_seller": {
                    "name": "Wrong Seller Sp. z o.o.",
                    "nip": "1111111111",
                    "country_code": "PL",
                    "address_line_1": "ul. Bledna 1",
                    "address_line_2": "00-999 Warszawa",
                },
                "lines": [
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
                ],
            }
        )
    )
    return draft


def ready_tax_id_zero_correction_settlement_draft() -> InvoiceDraft:
    draft = ready_tax_id_zero_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "settlement": {
                    "charges": [{"amount": "10.00", "reason": "Administrative fee"}],
                    "deductions": [{"amount": "5.00", "reason": "Offset against prior credit"}],
                    "amount_to_settle": "118.00",
                },
            }
        )
    )
    return draft


def ready_foreign_currency_tax_id_zero_correction_draft() -> InvoiceDraft:
    draft = ready_tax_id_zero_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
            }
        )
    )
    return draft


def ready_final_correction_draft() -> InvoiceDraft:
    draft = ready_final_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "invoice_number": "KOR-ROZ/1/2026",
                "invoice_type": "final_correction",
                "correction_reason": "Post-sale discount",
                "corrected_invoice_references": [
                    {
                        "issue_date": "2026-05-31",
                        "invoice_number": "ROZ/1/2026",
                        "outside_ksef": True,
                    }
                ],
                "lines": [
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
                ],
            }
        )
    )
    return draft


def ready_foreign_currency_final_correction_before_amount_draft() -> InvoiceDraft:
    draft = ready_final_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "currency": "EUR",
                "exchange_rate": {
                    "rate": "4.25",
                    "source": "NBP",
                    "table_no": "123/A/NBP/2026",
                    "effective_date": "2026-06-05",
                    "confirmed_basis": "Confirmed NBP table from the prior business day.",
                },
                "advance_amount_before_correction": "246.00",
                "advance_currency_exchange_rate_before_correction": "4.25",
            }
        )
    )
    return draft


def ready_rowless_summary_final_correction_draft() -> InvoiceDraft:
    draft = ready_final_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [],
                "summary_overrides": {
                    "base_rate_net_total": "-10.00",
                    "base_rate_vat_total": "-2.30",
                    "total_gross": "-12.30",
                },
            }
        )
    )
    return draft


def ready_correction_before_after_draft() -> InvoiceDraft:
    draft = ready_correction_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "corrected_invoice_references": [
                    {
                        "issue_date": "2026-05-31",
                        "invoice_number": "FV/1/2026",
                        "ksef_id": "1234567890-20260601-ABCDEF-123456-AB",
                    }
                ],
                "lines": [
                    {
                        "name": "Consulting before correction",
                        "unit": "hour",
                        "quantity": "1",
                        "unit_net_price": "100.00",
                        "vat_rate": "23",
                        "before_correction": True,
                    },
                    {
                        "name": "Consulting after correction",
                        "unit": "hour",
                        "quantity": "1",
                        "unit_net_price": "90.00",
                        "vat_rate": "23",
                    },
                ],
            }
        )
    )
    return draft


def ready_wdt_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "buyer": {
                    "name": "Buyer GmbH",
                    "identifier_type": "VatUe",
                    "identifier_value": "DE123456789",
                    "country_code": "DE",
                    "address_line_1": "Unter den Linden 1",
                    "address_line_2": "10117 Berlin",
                },
                "lines": [
                    {
                        "name": "Intra-EU goods",
                        "unit": "piece",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_treatment": "zero_wdt",
                    }
                ],
            }
        )
    )
    return draft


def ready_reverse_charge_draft() -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "buyer": {
                    "name": "Buyer GmbH",
                    "identifier_type": "VatUe",
                    "identifier_value": "DE123456789",
                    "country_code": "DE",
                    "address_line_1": "Unter den Linden 1",
                    "address_line_2": "10117 Berlin",
                },
                "lines": [
                    {
                        "name": "B2B service",
                        "unit": "hour",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_treatment": "reverse_charge",
                    }
                ],
            }
        )
    )
    return draft


def ready_vat_treatment_draft(treatment: str) -> InvoiceDraft:
    draft = ready_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [
                    {
                        "name": "Non-standard VAT service",
                        "unit": "hour",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_treatment": treatment,
                    }
                ],
            }
        )
    )
    return draft


def ready_exempt_draft() -> InvoiceDraft:
    draft = ready_vat_treatment_draft("exempt")
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "vat_exemption": {
                    "legal_basis_act": "art. 43 ust. 1 pkt 10 ustawy o VAT",
                }
            }
        )
    )
    return draft


def ready_advance_wdt_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "advance_payments": [
                    {
                        "payment_date": "2026-06-05",
                        "amount": "200.00",
                    }
                ],
                "lines": [
                    {
                        "name": "Advance for intra-EU goods",
                        "unit": "piece",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_treatment": "zero_wdt",
                    }
                ],
            }
        )
    )
    return draft


def ready_advance_procedure_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.lines[0].procedure = "TT_D"
    return draft


def ready_advance_special_xii_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "advance_payments": [
                    {
                        "payment_date": "2026-06-05",
                        "amount": "217.00",
                    }
                ],
                "lines": [
                    {
                        "name": "Advance for Title XII service",
                        "unit": "service",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "tax_regime": "special_xii",
                        "vat_rate_xii": "8.5",
                    }
                ],
            }
        )
    )
    return draft


def ready_advance_line_details_draft() -> InvoiceDraft:
    draft = ready_advance_draft()
    draft.apply_patch(
        InvoiceDraftPatch.model_validate(
            {
                "lines": [
                    {
                        "name": "Detailed advance item",
                        "unit": "piece",
                        "quantity": "2",
                        "unit_net_price": "100.00",
                        "vat_rate": "23",
                        "unique_id": "ORDER-1",
                        "sku": "SKU-Z-001",
                        "gtin": "05901234123457",
                        "pkwiu": "62.02.30.0",
                        "cn": "84713000",
                        "pkob": "1122",
                        "excise_amount": "12.30",
                    }
                ],
            }
        )
    )
    return draft


async def test_build_fa3_xml_from_ready_standard_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_draft())

    assert "<Faktura" in xml
    assert "<P_2>FV/1/2026</P_2>" in xml
    assert "<P_15>246.00</P_15>" in xml
    assert "<PodmiotUpowazniony>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_simplified_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_simplified_draft())

    assert "<RodzajFaktury>UPR</RodzajFaktury>" in xml
    assert "<P_2>FV/1/2026</P_2>" in xml
    assert "<P_15>246.00</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_allows_minimal_buyer_on_simplified_invoice() -> None:
    xml = build_fa3_xml(ready_minimal_buyer_simplified_draft())

    buyer_identity = buyer_identity_children(xml)
    assert buyer_identity == {"NIP": "9876543210"}
    assert "<RodzajFaktury>UPR</RodzajFaktury>" in xml
    assert "<Podmiot2><DaneIdentyfikacyjne><NIP>9876543210</NIP></DaneIdentyfikacyjne>" in xml
    assert (
        "<Podmiot2><DaneIdentyfikacyjne><NIP>9876543210</NIP></DaneIdentyfikacyjne>"
        "<Adres>"
        not in xml
    )

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_requires_address_for_simplified_other_buyer_id() -> None:
    draft = ready_minimal_buyer_simplified_draft()
    assert draft.buyer is not None
    draft.buyer.identifier_type = "Other"
    draft.buyer.identifier_value = "BUYER-EXT-1"

    with pytest.raises(ValueError, match="Buyer identity_country_code is required"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_preserves_party_correspondence_and_other_identity() -> None:
    xml = build_fa3_xml(ready_party_correspondence_and_other_buyer_identity_draft())

    assert buyer_identity_children(xml) == {
        "KodKraju": "US",
        "NrID": "US-TAX-123",
        "Nazwa": "Buyer Branch Sp. z o.o.",
    }
    assert party_address_children(xml, "Podmiot1", "AdresKoresp") == {
        "KodKraju": "PL",
        "AdresL1": "ul. Korespondencyjna 3",
        "AdresL2": "00-003 Warszawa",
        "GLN": "5901234123457",
    }
    assert party_address_children(xml, "Podmiot2", "Adres") == {
        "KodKraju": "PL",
        "AdresL1": "ul. Lokalna 4",
        "AdresL2": "00-004 Warszawa",
    }
    assert party_address_children(xml, "Podmiot2", "AdresKoresp") == {
        "KodKraju": "DE",
        "AdresL1": "Postfach 123",
        "AdresL2": "10115 Berlin",
        "GLN": "5901234123464",
    }
    assert "<StatusInfoPodatnika>1</StatusInfoPodatnika>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_marks_split_payment_when_requested() -> None:
    xml = build_fa3_xml(ready_split_payment_draft())

    assert "<P_18A>1</P_18A>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_rich_payment_details() -> None:
    xml = build_fa3_xml(ready_rich_payment_details_draft())

    assert "<Zaplacono>1</Zaplacono>" in xml
    assert "<DataZaplaty>2026-06-07</DataZaplaty>" in xml
    assert "<Termin>2026-06-20</Termin>" in xml
    assert "<FormaPlatnosci>6</FormaPlatnosci>" in xml
    assert "<NrRB>10101010101010101010101010</NrRB>" in xml
    assert "<NrRB>20202020202020202020202020</NrRB>" in xml
    assert "<SWIFT>BREXPLPW</SWIFT>" in xml
    assert "<RachunekWlasnyBanku>3</RachunekWlasnyBanku>" in xml
    assert "<NazwaBanku>mBank</NazwaBanku>" in xml
    assert "<OpisRachunku>Main settlement account</OpisRachunku>" in xml
    assert "<RachunekBankowyFaktora>" in xml
    assert "<NrRB>30303030303030303030303030</NrRB>" in xml
    assert "<WarunkiSkonta>2% if paid within 7 days</WarunkiSkonta>" in xml
    assert "<WysokoscSkonta>20.00</WysokoscSkonta>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_paid_without_method_or_due_date() -> None:
    xml = build_fa3_xml(ready_paid_without_terms_draft())

    assert "<Zaplacono>1</Zaplacono>" in xml
    assert "<DataZaplaty>2026-06-07</DataZaplaty>" in xml
    assert "<TerminPlatnosci>" not in xml
    assert "<FormaPlatnosci>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_payment_link_and_ipksef() -> None:
    xml = build_fa3_xml(ready_payment_link_draft())

    assert (
        "<LinkDoPlatnosci>https://payments.example.com/pay?invoice=FV1"
        "&amp;IPKSeF=123ABCDEFGHIJ</LinkDoPlatnosci>"
    ) in xml
    assert "<IPKSeF>123ABCDEFGHIJ</IPKSeF>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_settlement_adjustments() -> None:
    xml = build_fa3_xml(ready_settlement_adjustments_draft())

    assert "<Rozliczenie>" in xml
    assert "<Obciazenia>" in xml
    assert "<Kwota>10.00</Kwota>" in xml
    assert "<Powod>Delivery surcharge</Powod>" in xml
    assert "<SumaObciazen>10.00</SumaObciazen>" in xml
    assert "<Odliczenia>" in xml
    assert "<Kwota>5.00</Kwota>" in xml
    assert "<Powod>Promotional credit</Powod>" in xml
    assert "<SumaOdliczen>5.00</SumaOdliczen>" in xml
    assert "<DoZaplaty>251.00</DoZaplaty>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_correction_settlement_adjustments() -> None:
    xml = build_fa3_xml(ready_correction_settlement_adjustments_draft())

    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<Rozliczenie>" in xml
    assert "<Obciazenia>" in xml
    assert "<Kwota>10.00</Kwota>" in xml
    assert "<Powod>Correction surcharge</Powod>" in xml
    assert "<SumaObciazen>10.00</SumaObciazen>" in xml
    assert "<Odliczenia>" in xml
    assert "<Kwota>5.00</Kwota>" in xml
    assert "<Powod>Correction credit</Powod>" in xml
    assert "<SumaOdliczen>5.00</SumaOdliczen>" in xml
    assert "<DoRozliczenia>7.30</DoRozliczenia>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_advance_settlement_adjustments() -> None:
    xml = build_fa3_xml(ready_advance_settlement_adjustments_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<Rozliczenie>" in xml
    assert "<Obciazenia>" in xml
    assert "<Kwota>10.00</Kwota>" in xml
    assert "<Powod>Advance surcharge</Powod>" in xml
    assert "<SumaObciazen>10.00</SumaObciazen>" in xml
    assert "<Odliczenia>" in xml
    assert "<Kwota>5.00</Kwota>" in xml
    assert "<Powod>Advance credit</Powod>" in xml
    assert "<SumaOdliczen>5.00</SumaOdliczen>" in xml
    assert "<DoZaplaty>251.00</DoZaplaty>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_advance_correction_settlement_adjustments() -> None:
    xml = build_fa3_xml(ready_advance_correction_settlement_adjustments_draft())

    assert "<RodzajFaktury>KOR_ZAL</RodzajFaktury>" in xml
    assert "<Rozliczenie>" in xml
    assert "<Obciazenia>" in xml
    assert "<Kwota>10.00</Kwota>" in xml
    assert "<Powod>Advance correction surcharge</Powod>" in xml
    assert "<SumaObciazen>10.00</SumaObciazen>" in xml
    assert "<Odliczenia>" in xml
    assert "<Kwota>5.00</Kwota>" in xml
    assert "<Powod>Advance correction credit</Powod>" in xml
    assert "<SumaOdliczen>5.00</SumaOdliczen>" in xml
    assert "<DoRozliczenia>7.30</DoRozliczenia>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_footer_information_and_registry() -> None:
    xml = build_fa3_xml(ready_footer_draft())

    assert "<Stopka>" in xml
    assert "<StopkaFaktury>Invoice generated electronically.</StopkaFaktury>" in xml
    assert "<Rejestry>" in xml
    assert "<PelnaNazwa>District Court in Warsaw</PelnaNazwa>" in xml
    assert "<KRS>0000123456</KRS>" in xml
    assert "<REGON>123456789</REGON>" in xml
    assert "<BDO>000123456</BDO>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_partial_payment_details() -> None:
    xml = build_fa3_xml(ready_partial_payment_details_draft())

    assert "<ZnacznikZaplatyCzesciowej>1</ZnacznikZaplatyCzesciowej>" in xml
    assert "<KwotaZaplatyCzesciowej>50.00</KwotaZaplatyCzesciowej>" in xml
    assert "<DataZaplatyCzesciowej>2026-06-08</DataZaplatyCzesciowej>" in xml
    assert "<FormaPlatnosci>2</FormaPlatnosci>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_other_payment_method_and_described_term() -> None:
    xml = build_fa3_xml(ready_other_payment_method_draft())

    assert "<PlatnoscInna>1</PlatnoscInna>" in xml
    assert "<OpisPlatnosci>Barter settlement</OpisPlatnosci>" in xml
    assert "<TerminOpis>" in xml
    assert "<Ilosc>14</Ilosc>" in xml
    assert "<Jednostka>days</Jednostka>" in xml
    assert "<ZdarzeniePoczatkowe>delivery acceptance</ZdarzeniePoczatkowe>" in xml
    assert "<FormaPlatnosci>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_seller_and_buyer_metadata() -> None:
    xml = build_fa3_xml(ready_party_metadata_draft())

    assert "<PrefiksPodatnika>PL</PrefiksPodatnika>" in xml
    assert "<GLN>5901234123457</GLN>" in xml
    assert "<GLN>5901234123458</GLN>" in xml
    assert "<NrEORI>PL123456789000000</NrEORI>" in xml
    assert "<NrEORI>PL987654321000000</NrEORI>" in xml
    assert "<Email>billing@example.com</Email>" in xml
    assert "<Telefon>+48123456789</Telefon>" in xml
    assert "<Email>ap@example.com</Email>" in xml
    assert "<Telefon>+48987654321</Telefon>" in xml
    assert "<NrKlienta>BUY-001</NrKlienta>" in xml
    assert "<IDNabywcy>BUYER-ID-001</IDNabywcy>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_line_discount_in_totals() -> None:
    xml = build_fa3_xml(ready_discount_draft())

    assert "<P_10>10.00</P_10>" in xml
    assert "<P_11>190.00</P_11>" in xml
    assert "<P_13_1>190.00</P_13_1>" in xml
    assert "<P_14_1>43.70</P_14_1>" in xml
    assert "<P_15>233.70</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_gtu_code() -> None:
    xml = build_fa3_xml(ready_gtu_draft())

    assert "<GTU>GTU_12</GTU>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_standard_line_procedure() -> None:
    xml = build_fa3_xml(ready_line_procedure_draft())

    assert "<Procedura>I_42</Procedura>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_common_body_metadata() -> None:
    xml = build_fa3_xml(ready_common_body_metadata_draft())

    assert "<P_1M>Warszawa</P_1M>" in xml
    assert "<WZ>WZ/2026/06/001</WZ>" in xml
    assert "<WZ>WZ/2026/06/002</WZ>" in xml
    assert "<DodatkowyOpis>" in xml
    assert "<NrWiersza>1</NrWiersza>" in xml
    assert "<Klucz>project</Klucz>" in xml
    assert "<Wartosc>KSeF integration</Wartosc>" in xml
    assert "<ZwrotAkcyzy>1</ZwrotAkcyzy>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_billing_period_instead_of_sale_date_choice() -> None:
    xml = build_fa3_xml(ready_billing_period_draft())

    assert "<OkresFa>" in xml
    assert "<P_6_Od>2026-06-01</P_6_Od>" in xml
    assert "<P_6_Do>2026-06-30</P_6_Do>" in xml
    assert "<P_6>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_annex_15_line_marker() -> None:
    xml = build_fa3_xml(ready_annex_15_draft())

    assert "<P_12_Zal_15>1</P_12_Zal_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_transaction_contract_and_order_references() -> None:
    xml = build_fa3_xml(ready_transaction_references_draft())

    assert "<WarunkiTransakcji>" in xml
    assert "<Umowy>" in xml
    assert "<DataUmowy>2026-05-01</DataUmowy>" in xml
    assert "<NrUmowy>CTR/2026/05/01</NrUmowy>" in xml
    assert "<Zamowienia>" in xml
    assert "<DataZamowienia>2026-05-02</DataZamowienia>" in xml
    assert "<NrZamowienia>ORD/2026/05/02</NrZamowienia>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_transaction_terms() -> None:
    xml = build_fa3_xml(ready_transaction_terms_draft())

    assert "<WarunkiTransakcji>" in xml
    assert "<NrPartiiTowaru>LOT-2026-05-A</NrPartiiTowaru>" in xml
    assert "<NrPartiiTowaru>LOT-2026-05-B</NrPartiiTowaru>" in xml
    assert "<WarunkiDostawy>DAP Berlin</WarunkiDostawy>" in xml
    assert "<KursUmowny>4.2512</KursUmowny>" in xml
    assert "<WalutaUmowna>EUR</WalutaUmowna>" in xml
    assert "<PodmiotPosredniczacy>1</PodmiotPosredniczacy>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_transaction_transport_details() -> None:
    xml = build_fa3_xml(ready_transaction_transport_draft())

    assert "<WarunkiTransakcji>" in xml
    assert "<Transport>" in xml
    assert "<RodzajTransportu>3</RodzajTransportu>" in xml
    assert "<NrZleceniaTransportu>TRN/2026/05/01</NrZleceniaTransportu>" in xml
    assert "<OpisLadunku>11</OpisLadunku>" in xml
    assert "<JednostkaOpakowania>box</JednostkaOpakowania>" in xml
    assert "<DataGodzRozpTransportu>2026-05-03T06:00:00Z</DataGodzRozpTransportu>" in xml
    assert "<DataGodzZakTransportu>2026-05-03T11:30:00Z</DataGodzZakTransportu>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_other_transaction_transport_details() -> None:
    xml = build_fa3_xml(ready_transaction_other_transport_draft())

    assert "<Transport>" in xml
    assert "<TransportInny>1</TransportInny>" in xml
    assert "<OpisInnegoTransportu>courier relay</OpisInnegoTransportu>" in xml
    assert "<NrZleceniaTransportu>TRN/OTHER/1</NrZleceniaTransportu>" in xml
    assert "<LadunekInny>1</LadunekInny>" in xml
    assert "<OpisInnegoLadunku>mixed lab samples</OpisInnegoLadunku>" in xml
    assert "<JednostkaOpakowania>sealed box</JednostkaOpakowania>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_transaction_carrier_and_shipping_details() -> None:
    xml = build_fa3_xml(ready_transaction_carrier_shipping_draft())

    assert "<Przewoznik>" in xml
    assert "<NIP>5555555555</NIP>" in xml
    assert "<Nazwa>Carrier S.A.</Nazwa>" in xml
    assert "<AdresPrzewoznika>" in xml
    assert "<AdresL1>ul. Przewoznika 5</AdresL1>" in xml
    assert "<WysylkaZ>" in xml
    assert "<AdresL1>Magazyn A</AdresL1>" in xml
    assert "<GLN>5901234123457</GLN>" in xml
    assert "<WysylkaPrzez>" in xml
    assert "<AdresL1>Hub Berlin</AdresL1>" in xml
    assert "<WysylkaDo>" in xml
    assert "<AdresL1>Kunde GmbH</AdresL1>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_transaction_transport_timestamp_outside_xsd_range() -> None:
    draft = ready_transaction_transport_draft()
    assert draft.transaction_conditions is not None
    draft.transaction_conditions.transports[0].transport_start = datetime(
        2021,
        10,
        1,
        1,
        0,
        0,
    )
    draft.transaction_conditions.transports[0].transport_end = datetime(
        2021,
        10,
        1,
        2,
        0,
        0,
    )

    with pytest.raises(ValueError, match="FA\\(3\\) range"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_preserves_standard_line_details() -> None:
    xml = build_fa3_xml(ready_line_details_draft())

    assert "<UU_ID>LINE-1</UU_ID>" in xml
    assert "<P_6A>2026-06-05</P_6A>" in xml
    assert "<Indeks>SKU-001</Indeks>" in xml
    assert "<GTIN>05901234123457</GTIN>" in xml
    assert "<PKWiU>62.02.30.0</PKWiU>" in xml
    assert "<CN>84713000</CN>" in xml
    assert "<PKOB>1122</PKOB>" in xml
    assert "<KwotaAkcyzy>12.30</KwotaAkcyzy>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_margin_procedure() -> None:
    xml = build_fa3_xml(ready_margin_draft())

    assert "<P_13_11>200.00</P_13_11>" in xml
    assert "<P_15>200.00</P_15>" in xml
    assert "<PMarzy>" in xml
    assert "<P_PMarzy>1</P_PMarzy>" in xml
    assert "<P_PMarzy_3_1>1</P_PMarzy_3_1>" in xml
    assert "<P_PMarzyN>" not in xml
    assert "<P_12>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_taxi_flat_rate_summary() -> None:
    xml = build_fa3_xml(ready_taxi_flat_rate_draft())

    assert "<P_12>4</P_12>" in xml
    assert "<P_13_4>200.00</P_13_4>" in xml
    assert "<P_14_4>8.00</P_14_4>" in xml
    assert "<P_15>208.00</P_15>" in xml
    assert "<P_13_11>" not in xml
    assert "<P_PMarzy_3_1>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_special_xii_summary() -> None:
    xml = build_fa3_xml(ready_special_xii_draft())

    assert "<P_12_XII>8.5</P_12_XII>" in xml
    assert "<P_12>" not in xml
    assert "<P_13_5>200.00</P_13_5>" in xml
    assert "<P_14_5>17.00</P_14_5>" in xml
    assert "<P_15>217.00</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_requires_four_percent_rate_for_taxi_flat_rate() -> None:
    draft = ready_taxi_flat_rate_draft()
    draft.lines[0].vat_rate = Decimal("8")

    with pytest.raises(ValueError, match="taxi_flat_rate"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_vat_treatment_on_taxi_flat_rate() -> None:
    draft = ready_taxi_flat_rate_draft()
    draft.lines[0].vat_rate = None
    draft.lines[0].vat_treatment = "zero_domestic"

    with pytest.raises(ValueError, match="taxi_flat_rate"):
        build_fa3_xml(draft)


def test_build_fa3_xml_requires_vat_rate_xii_for_special_xii() -> None:
    draft = ready_special_xii_draft()
    draft.lines[0].vat_rate_xii = None

    with pytest.raises(ValueError, match="vat_rate_xii"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_vat_rate_on_special_xii() -> None:
    draft = ready_special_xii_draft()
    draft.lines[0].vat_rate = Decimal("23")

    with pytest.raises(ValueError, match="special_xii"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_vat_rate_xii_on_standard_lines() -> None:
    draft = ready_draft()
    draft.lines[0].vat_rate_xii = Decimal("8.5")

    with pytest.raises(ValueError, match="vat_rate_xii"):
        build_fa3_xml(draft)


def test_build_fa3_xml_requires_margin_procedure_for_margin_lines() -> None:
    draft = ready_margin_draft()
    draft.margin_procedure = None

    with pytest.raises(ValueError, match="margin_procedure"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_vat_rate_on_margin_lines() -> None:
    draft = ready_margin_draft()
    draft.lines[0].vat_rate = Decimal("23")

    with pytest.raises(ValueError, match="Margin lines must not include VAT"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_marks_buyer_jst_and_vat_group() -> None:
    xml = build_fa3_xml(ready_jst_gv_draft())

    assert "<JST>1</JST>" in xml
    assert "<GV>1</GV>" in xml
    assert "<Rola>8</Rola>" in xml
    assert "<Rola>10</Rola>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_requires_podmiot3_for_public_buyer_markers() -> None:
    with pytest.raises(ValueError, match="jst_recipient"):
        build_fa3_xml(ready_jst_gv_without_third_parties_draft())


def test_build_fa3_xml_blocks_third_party_role_together_with_other_role() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].other_role = True
    draft.third_parties[0].role_description = "Custom logistics role"

    with pytest.raises(ValueError, match="role or other_role"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_invalid_internal_third_party_id() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "Internal"
    draft.third_parties[0].identifier_value = "1234567890-JST"

    with pytest.raises(ValueError, match="IDWew"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_invalid_third_party_nip() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_value = "12345"

    with pytest.raises(ValueError, match="NIP"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_invalid_third_party_eu_vat() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "VatUe"
    draft.third_parties[0].identifier_value = "DE1234567890123"

    with pytest.raises(ValueError, match="EU VAT"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_no_id_third_party_with_identifier_value() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "None"
    draft.third_parties[0].identifier_value = "SHOULD-NOT-DROP"

    with pytest.raises(ValueError, match="identifier_value"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_no_id_third_party_with_identity_country_code() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "None"
    draft.third_parties[0].identifier_value = None
    draft.third_parties[0].identity_country_code = "PL"

    with pytest.raises(ValueError, match="identity_country_code"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_invalid_other_third_party_country() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "Other"
    draft.third_parties[0].identifier_value = "ALT-7788"
    draft.third_parties[0].identity_country_code = "XX"

    with pytest.raises(ValueError, match="country code"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_too_long_other_third_party_id() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "Other"
    draft.third_parties[0].identifier_value = "X" * 51
    draft.third_parties[0].identity_country_code = "PL"

    with pytest.raises(ValueError, match="1 to 50"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_emits_internal_third_party_id() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].identifier_type = "Internal"
    draft.third_parties[0].identifier_value = "1234567890-00001"

    xml = build_fa3_xml(draft)

    assert "<IDWew>1234567890-00001</IDWew>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_share_percentage_for_non_additional_buyer() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].share_percentage = Decimal("50.00")

    with pytest.raises(ValueError, match="share_percentage"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_emits_additional_buyer_share_percentage() -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].role = "additional_buyer"
    draft.third_parties[0].share_percentage = Decimal("50.00")

    xml = build_fa3_xml(draft)

    assert "<Rola>4</Rola>" in xml
    assert "<Udzial>50.00</Udzial>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_marks_b2c_buyer_without_identifier() -> None:
    xml = build_fa3_xml(ready_b2c_no_id_draft())
    buyer_identity = buyer_identity_children(xml)

    assert buyer_identity == {"BrakID": "1", "Nazwa": "Retail Customer"}

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_marks_fp_and_related_party_transaction() -> None:
    xml = build_fa3_xml(ready_fp_tp_draft())

    assert "<FP>1</FP>" in xml
    assert "<TP>1</TP>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_marks_special_invoice_annotations() -> None:
    xml = build_fa3_xml(ready_special_annotations_draft())

    assert "<P_16>1</P_16>" in xml
    assert "<P_17>1</P_17>" in xml
    assert "<P_23>1</P_23>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_marks_new_transport_supply() -> None:
    xml = build_fa3_xml(ready_new_transport_supply_draft())

    assert "<NoweSrodkiTransportu>" in xml
    assert "<P_22>1</P_22>" in xml
    assert "<P_42_5>1</P_42_5>" in xml
    assert "<NowySrodekTransportu>" in xml
    assert "<P_22A>2026-06-01</P_22A>" in xml
    assert "<P_NrWierszaNST>1</P_NrWierszaNST>" in xml
    assert "<P_22BMK>Tesla</P_22BMK>" in xml
    assert "<P_22BMD>Model Y</P_22BMD>" in xml
    assert "<P_22B>1200</P_22B>" in xml
    assert "<P_22B1>5YJYGDEE0MF123456</P_22B1>" in xml
    assert "<P_22BT>passenger car</P_22BT>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_third_party_recipient() -> None:
    xml = build_fa3_xml(ready_third_party_draft())

    assert third_party_identity_children(xml) == {
        "NIP": "1111111111",
        "Nazwa": "Warehouse Recipient Sp. z o.o.",
    }
    assert third_party_role(xml) == "2"
    assert "<Podmiot3>" in xml
    assert "<Adres>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_third_party_correspondence_and_contacts() -> None:
    xml = build_fa3_xml(ready_third_party_correspondence_contacts_draft())

    assert "<AdresKoresp>" in xml
    assert "<AdresL1>ul. Korespondencyjna 7</AdresL1>" in xml
    assert "<AdresL2>00-120 Warszawa</AdresL2>" in xml
    assert "<GLN>5901234123457</GLN>" in xml
    assert "<DaneKontaktowe>" in xml
    assert "<Email>warehouse@example.test</Email>" in xml
    assert "<Telefon>+48111222333</Telefon>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_too_many_third_party_contacts() -> None:
    draft = ready_third_party_correspondence_contacts_draft()
    contact = draft.third_parties[0].contacts[0]
    draft.third_parties[0].contacts = [contact, contact, contact, contact]

    with pytest.raises(ValueError, match="at most 3 contacts"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_emits_authorized_subject() -> None:
    xml = build_fa3_xml(ready_authorized_subject_draft())

    assert authorized_subject_identity_children(xml) == {
        "NIP": "2223334455",
        "Nazwa": "Tax Representative Sp. z o.o.",
    }
    assert authorized_subject_role(xml) == "3"
    assert "<PodmiotUpowazniony>" in xml
    assert "<AdresKoresp>" in xml
    assert "<AdresL1>ul. Korespondencyjna 9</AdresL1>" in xml
    assert "<AdresL2>00-009 Warszawa</AdresL2>" in xml
    assert "<GLN>5901234123459</GLN>" in xml
    assert "<GLN>5901234123460</GLN>" in xml
    assert "<EmailPU>tax.rep@example.test</EmailPU>" in xml
    assert "<TelefonPU>+48123456789</TelefonPU>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_multiple_authorized_subject_contacts() -> None:
    draft = ready_authorized_subject_draft()
    assert draft.authorized_subject is not None
    draft.authorized_subject.email = None
    draft.authorized_subject.phone = None
    draft.authorized_subject.contacts = [
        AuthorizedSubjectContact(email="primary.rep@example.test"),
        AuthorizedSubjectContact(phone="+48111222333"),
        AuthorizedSubjectContact(email="backup.rep@example.test", phone="+48111222334"),
    ]

    xml = build_fa3_xml(draft)

    assert authorized_subject_contacts(xml) == [
        {"EmailPU": "primary.rep@example.test"},
        {"TelefonPU": "+48111222333"},
        {"EmailPU": "backup.rep@example.test", "TelefonPU": "+48111222334"},
    ]

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_too_many_authorized_subject_contacts() -> None:
    draft = ready_authorized_subject_draft()
    assert draft.authorized_subject is not None
    draft.authorized_subject.contacts = [
        AuthorizedSubjectContact(email=f"tax-rep-{index}@example.test") for index in range(3)
    ]

    with pytest.raises(ValueError, match="at most 3 contacts"):
        build_fa3_xml(draft)


@pytest.mark.parametrize(
    ("role", "xml_code"),
    [
        ("enforcement_authority", "1"),
        ("court_bailiff", "2"),
        ("tax_representative", "3"),
    ],
)
async def test_build_fa3_xml_maps_authorized_subject_roles(
    role: str,
    xml_code: str,
) -> None:
    draft = ready_authorized_subject_draft()
    assert draft.authorized_subject is not None
    draft.authorized_subject.role = role

    xml = build_fa3_xml(draft)

    assert authorized_subject_role(xml) == xml_code


async def test_build_fa3_xml_emits_text_attachment() -> None:
    xml = build_fa3_xml(ready_attachment_draft())

    assert "<Zalacznik>" in xml
    assert "<BlokDanych>" in xml
    assert "<ZNaglowek>Delivery notes</ZNaglowek>" in xml
    assert "<ZKlucz>source</ZKlucz>" in xml
    assert "<ZWartosc>delivery-note</ZWartosc>" in xml
    assert "<Tekst>" in xml
    assert "<Akapit>Goods were delivered in two sealed packages.</Akapit>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_attachment_table() -> None:
    xml = build_fa3_xml(ready_attachment_table_draft())

    assert "<Zalacznik>" in xml
    assert "<ZNaglowek>Delivery table</ZNaglowek>" in xml
    assert "<Tabela>" in xml
    assert "<Opis>Delivered packages</Opis>" in xml
    assert "<NKom>Package</NKom>" in xml
    assert '<Kol Typ="txt">' in xml
    assert '<Kol Typ="int">' in xml
    assert '<Kol Typ="dec">' in xml
    assert "<WKom>Box A</WKom>" in xml
    assert "<WKom>100.00</WKom>" in xml
    assert "<Suma>" in xml
    assert "<SKom>150.00</SKom>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_text_and_table_in_one_attachment_block() -> None:
    draft = ready_attachment_table_draft()
    assert draft.attachment is not None
    draft.attachment.data_blocks[0].paragraphs = [
        "Delivery table and note share one data block.",
    ]

    xml = build_fa3_xml(draft)

    assert "<Tekst>" in xml
    assert "<Akapit>Delivery table and note share one data block.</Akapit>" in xml
    assert "<Tabela>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


@pytest.mark.parametrize(
    ("role", "xml_code"),
    [
        ("factor", "1"),
        ("recipient", "2"),
        ("original_subject", "3"),
        ("additional_buyer", "4"),
        ("issuer", "5"),
        ("payer", "6"),
        ("jst_issuer", "7"),
        ("jst_recipient", "8"),
        ("vat_group_issuer", "9"),
        ("vat_group_recipient", "10"),
        ("employee", "11"),
    ],
)
async def test_build_fa3_xml_maps_third_party_roles(role: str, xml_code: str) -> None:
    draft = ready_third_party_draft()
    draft.third_parties[0].role = role

    xml = build_fa3_xml(draft)

    assert third_party_role(xml) == xml_code


async def test_build_fa3_xml_from_ready_foreign_currency_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_eur_draft())

    assert "<KodWaluty>EUR</KodWaluty>" in xml
    assert "<P_14_1W>195.50</P_14_1W>" in xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_selected_exchange_rate_as_kurs_waluty_z() -> None:
    draft = ready_eur_draft()
    assert draft.exchange_rate is not None
    draft.exchange_rate.rate = Decimal("4.2719")
    draft.exchange_rate.confirmed_basis = (
        "Confirmed NBP table from the prior business day before tax obligation."
    )

    xml = build_fa3_xml(draft)

    assert "<KursWalutyZ>4.2719</KursWalutyZ>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_row_currency_exchange_rate() -> None:
    xml = build_fa3_xml(ready_eur_line_exchange_rate_draft())

    assert "<KursWalutyZ>4.25</KursWalutyZ>" in xml
    assert "<KursWaluty>4.30</KursWaluty>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_gross_unit_price_row_amounts() -> None:
    xml = build_fa3_xml(ready_gross_unit_price_draft())

    assert "<P_9B>123.00</P_9B>" in xml
    assert "<P_11>100.00</P_11>" in xml
    assert "<P_11A>123.00</P_11A>" in xml
    assert "<P_11Vat>23.00</P_11Vat>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_explicit_line_amounts() -> None:
    xml = build_fa3_xml(ready_explicit_line_amounts_draft())

    assert "<P_11>100.00</P_11>" in xml
    assert "<P_11A>123.00</P_11A>" in xml
    assert "<P_11Vat>23.00</P_11Vat>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_confirmed_summary_overrides() -> None:
    xml = build_fa3_xml(ready_summary_overrides_draft())

    assert "<P_13_1>190.00</P_13_1>" in xml
    assert "<P_14_1>43.70</P_14_1>" in xml
    assert "<P_13_6_2>20.00</P_13_6_2>" in xml
    assert "<P_15>253.70</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_advance_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_advance_draft())

    assert "<P_2>ZAL/1/2026</P_2>" in xml
    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<ZaliczkaCzesciowa>" in xml
    assert "<P_6Z>2026-06-05</P_6Z>" in xml
    assert "<P_15Z>246.00</P_15Z>" in xml
    assert "<Zamowienie>" in xml
    assert "<WartoscZamowienia>246.00</WartoscZamowienia>" in xml
    assert "<FaWiersz>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_advance_order_total_override() -> None:
    xml = build_fa3_xml(ready_advance_order_total_override_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<WartoscZamowienia>1000.00</WartoscZamowienia>" in xml
    assert "<P_15Z>246.00</P_15Z>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_advance_order_total_on_rowless_advance_correction() -> None:
    draft = ready_rowless_summary_advance_correction_draft()
    draft.advance_order_total = Decimal("1000.00")

    with pytest.raises(ValueError, match="requires advance order rows"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_emits_advance_order_explicit_line_amounts() -> None:
    xml = build_fa3_xml(ready_advance_explicit_line_amounts_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<P_9AZ>100.00</P_9AZ>" in xml
    assert "<P_11NettoZ>100.00</P_11NettoZ>" in xml
    assert "<P_11VatZ>23.00</P_11VatZ>" in xml
    assert "<WartoscZamowienia>123.00</WartoscZamowienia>" in xml
    assert "<P_15Z>123.00</P_15Z>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_accepts_advance_order_gross_unit_input() -> None:
    xml = build_fa3_xml(ready_advance_gross_unit_input_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<P_9AZ>100.00</P_9AZ>" in xml
    assert "<P_11NettoZ>100.00</P_11NettoZ>" in xml
    assert "<P_11VatZ>23.00</P_11VatZ>" in xml
    assert "<WartoscZamowienia>123.00</WartoscZamowienia>" in xml
    assert "<P_15Z>123.00</P_15Z>" in xml
    assert "<P_9BZ>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_foreign_currency_advance_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_foreign_currency_advance_draft())

    assert "<KodWaluty>EUR</KodWaluty>" in xml
    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<P_14_1W>195.50</P_14_1W>" in xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in xml
    assert "<KursWalutyZW>4.250000</KursWalutyZW>" in xml
    assert "<ZaliczkaCzesciowa>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_advance_correction_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_advance_correction_draft())

    assert "<P_2>KOR-ZAL/1/2026</P_2>" in xml
    assert "<RodzajFaktury>KOR_ZAL</RodzajFaktury>" in xml
    assert "<PrzyczynaKorekty>Post-sale discount</PrzyczynaKorekty>" in xml
    assert "<ZaliczkaCzesciowa>" in xml
    assert "<P_15Z>-12.30</P_15Z>" in xml
    assert "<Zamowienie>" in xml
    assert "<StanPrzedZ>1</StanPrzedZ>" in xml
    assert "<P_15>-12.30</P_15>" in xml
    assert "<FaWiersz>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_advance_correction_before_amounts() -> None:
    xml = build_fa3_xml(ready_foreign_currency_advance_correction_before_amount_draft())

    assert "<RodzajFaktury>KOR_ZAL</RodzajFaktury>" in xml
    assert "<P_15ZK>246.00</P_15ZK>" in xml
    assert "<KursWalutyZK>4.250000</KursWalutyZK>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_rowless_summary_advance_correction() -> None:
    xml = build_fa3_xml(ready_rowless_summary_advance_correction_draft())

    assert "<RodzajFaktury>KOR_ZAL</RodzajFaktury>" in xml
    assert "<PrzyczynaKorekty>Post-sale discount</PrzyczynaKorekty>" in xml
    assert "<ZaliczkaCzesciowa>" in xml
    assert "<P_15Z>-12.30</P_15Z>" in xml
    assert "<Zamowienie>" not in xml
    assert "<FaWiersz>" not in xml
    assert "<P_13_1>-10.00</P_13_1>" in xml
    assert "<P_14_1>-2.30</P_14_1>" in xml
    assert "<P_15>-12.30</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_final_correction_before_amounts() -> None:
    xml = build_fa3_xml(ready_foreign_currency_final_correction_before_amount_draft())

    assert "<RodzajFaktury>KOR_ROZ</RodzajFaktury>" in xml
    assert "<P_15ZK>246.00</P_15ZK>" in xml
    assert "<KursWalutyZK>4.250000</KursWalutyZK>" in xml
    assert "<FakturaZaliczkowa>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_final_settlement_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_final_draft())

    assert "<P_2>ROZ/1/2026</P_2>" in xml
    assert "<RodzajFaktury>ROZ</RodzajFaktury>" in xml
    assert "<FakturaZaliczkowa>" in xml
    assert "<NrKSeFZN>1</NrKSeFZN>" in xml
    assert "<NrFaZaliczkowej>ZAL/1/2026</NrFaZaliczkowej>" in xml
    assert "<Rozliczenie>" in xml
    assert "<Kwota>123.00</Kwota>" in xml
    assert "<Powod>Advance invoice ZAL/1/2026</Powod>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_foreign_currency_final_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_foreign_currency_final_draft())

    assert "<KodWaluty>EUR</KodWaluty>" in xml
    assert "<RodzajFaktury>ROZ</RodzajFaktury>" in xml
    assert "<P_14_1W>195.50</P_14_1W>" in xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in xml
    assert "<FakturaZaliczkowa>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_correction_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_correction_draft())

    assert "<P_2>KOR/1/2026</P_2>" in xml
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<PrzyczynaKorekty>Post-sale discount</PrzyczynaKorekty>" in xml
    assert "<DaneFaKorygowanej>" in xml
    assert "<DataWystFaKorygowanej>2026-05-31</DataWystFaKorygowanej>" in xml
    assert "<NrFaKorygowanej>FV/1/2026</NrFaKorygowanej>" in xml
    assert "<NrKSeFN>1</NrKSeFN>" in xml
    assert "<P_15>-12.30</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_correction_metadata() -> None:
    xml = build_fa3_xml(ready_correction_metadata_draft())

    assert "<OkresFaKorygowanej>2026-05</OkresFaKorygowanej>" in xml
    assert "<NrFaKorygowany>FV/CORRECTED/2026/05</NrFaKorygowany>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_rowless_summary_correction() -> None:
    xml = build_fa3_xml(ready_rowless_summary_correction_draft())

    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<OkresFaKorygowanej>2026-05</OkresFaKorygowanej>" in xml
    assert "<FaWiersz>" not in xml
    assert "<P_13_1>-10.00</P_13_1>" in xml
    assert "<P_14_1>-2.30</P_14_1>" in xml
    assert "<P_15>-12.30</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_rowless_summary_final_correction() -> None:
    xml = build_fa3_xml(ready_rowless_summary_final_correction_draft())

    assert "<RodzajFaktury>KOR_ROZ</RodzajFaktury>" in xml
    assert "<FakturaZaliczkowa>" in xml
    assert "<FaWiersz>" not in xml
    assert "<P_13_1>-10.00</P_13_1>" in xml
    assert "<P_14_1>-2.30</P_14_1>" in xml
    assert "<P_15>-12.30</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_foreign_currency_correction_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_foreign_currency_correction_draft())

    assert "<KodWaluty>EUR</KodWaluty>" in xml
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<P_14_1W>-9.78</P_14_1W>" in xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_party_correction_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_party_correction_draft())

    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<Podmiot1K>" in xml
    assert "<Nazwa>Old Seller Sp. z o.o.</Nazwa>" in xml
    assert "<Podmiot2K>" in xml
    assert "<Nazwa>Old Buyer Sp. z o.o.</Nazwa>" in xml
    assert "<AdresL1>ul. Dawna 2</AdresL1>" in xml
    assert "<GLN>5901234123459</GLN>" in xml
    assert "<GLN>5901234123460</GLN>" in xml
    assert xml.count("<IDNabywcy>BUYER-CORR-001</IDNabywcy>") == 2

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_ready_tax_id_zero_correction_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_tax_id_zero_correction_draft())

    assert "<P_2>KOR-ZERO-NIP/1/2026</P_2>" in xml
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert (
        "<PrzyczynaKorekty>Correct invoice to zero because the original seller NIP was wrong"
        "</PrzyczynaKorekty>"
    ) in xml
    assert "<StanPrzed>1</StanPrzed>" in xml
    assert "<P_11>0.00</P_11>" in xml
    assert "<P_15>-123.00</P_15>" in xml
    assert "<Podmiot1K>" not in xml
    assert "<Podmiot2K>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_tax_id_zero_correction_settlement_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_tax_id_zero_correction_settlement_draft())

    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<P_15>-123.00</P_15>" in xml
    assert "<Rozliczenie>" in xml
    assert "<Obciazenia><Kwota>10.00</Kwota><Powod>Administrative fee</Powod></Obciazenia>" in xml
    assert "<SumaObciazen>10.00</SumaObciazen>" in xml
    assert (
        "<Odliczenia><Kwota>5.00</Kwota><Powod>Offset against prior credit</Powod>"
        "</Odliczenia>"
    ) in xml
    assert "<SumaOdliczen>5.00</SumaOdliczen>" in xml
    assert "<DoRozliczenia>118.00</DoRozliczenia>" in xml
    assert "<Podmiot1K>" not in xml
    assert "<Podmiot2K>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_from_foreign_currency_tax_id_zero_correction_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_foreign_currency_tax_id_zero_correction_draft())

    assert "<KodWaluty>EUR</KodWaluty>" in xml
    assert "<KursWalutyZ>4.25</KursWalutyZ>" in xml
    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<StanPrzed>1</StanPrzed>" in xml
    assert "<P_15>-123.00</P_15>" in xml
    assert "<Podmiot1K>" not in xml
    assert "<Podmiot2K>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_tax_id_changes_through_corrected_party_blocks() -> None:
    draft = ready_party_correction_draft()
    assert draft.corrected_seller is not None
    draft.corrected_seller.nip = "1111111111"

    with pytest.raises(ValueError, match="tax-ID corrections require tax_id_zero_correction"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_changed_buyer_nip_through_podmiot2k() -> None:
    draft = ready_party_correction_draft()
    assert draft.buyer is not None
    draft.buyer.identifier_value = "2222222222"

    with pytest.raises(ValueError, match="wrong buyer NIP corrections require"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_unlinked_corrected_buyer_data() -> None:
    draft = ready_party_correction_draft()
    assert draft.buyer is not None
    draft.buyer.buyer_id = None
    draft.corrected_buyers[0].buyer_id = None

    with pytest.raises(ValueError, match="requires matching buyer_id"):
        build_fa3_xml(draft)


async def test_build_fa3_xml_from_ready_final_correction_draft_is_xsd_valid() -> None:
    xml = build_fa3_xml(ready_final_correction_draft())

    assert "<P_2>KOR-ROZ/1/2026</P_2>" in xml
    assert "<RodzajFaktury>KOR_ROZ</RodzajFaktury>" in xml
    assert "<PrzyczynaKorekty>Post-sale discount</PrzyczynaKorekty>" in xml
    assert "<FakturaZaliczkowa>" in xml
    assert "<NrFaZaliczkowej>ZAL/1/2026</NrFaZaliczkowej>" in xml
    assert "<Rozliczenie>" in xml
    assert "<StanPrzed>1</StanPrzed>" in xml
    assert "<P_15>-12.30</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_correction_supports_ksef_reference_and_before_rows() -> None:
    xml = build_fa3_xml(ready_correction_before_after_draft())

    assert "<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert "<NrKSeF>1</NrKSeF>" in xml
    assert (
        "<NrKSeFFaKorygowanej>1234567890-20260601-ABCDEF-123456-AB</NrKSeFFaKorygowanej>"
        in xml
    )
    assert "<NrKSeFN>" not in xml
    assert "<StanPrzed>1</StanPrzed>" in xml
    assert "<P_13_1>-10.00</P_13_1>" in xml
    assert "<P_14_1>-2.30</P_14_1>" in xml
    assert "<P_15>-12.30</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_maps_wdt_vat_treatment_without_numeric_rate() -> None:
    xml = build_fa3_xml(ready_wdt_draft())

    assert "<P_12>0 WDT</P_12>" in xml
    assert "<P_13_6_2>200.00</P_13_6_2>" in xml
    assert "<P_15>200.00</P_15>" in xml
    assert "<P_14_1>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_maps_confirmed_line_sale_category() -> None:
    draft = ready_draft()
    draft.lines[0].vat_rate = None
    draft.lines[0].sale_category = "zero_wdt"

    xml = build_fa3_xml(draft)

    assert "<P_12>0 WDT</P_12>" in xml
    assert "<P_13_6_2>200.00</P_13_6_2>" in xml
    assert "<P_15>200.00</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_maps_reverse_charge_treatment_without_numeric_rate() -> None:
    xml = build_fa3_xml(ready_reverse_charge_draft())

    assert "<P_12>oo</P_12>" in xml
    assert "<P_13_10>200.00</P_13_10>" in xml
    assert "<P_15>200.00</P_15>" in xml
    assert "<P_18>1</P_18>" in xml
    assert "<P_14_1>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


@pytest.mark.parametrize(
    ("treatment", "schema_code", "summary_bucket"),
    [
        ("zero_domestic", "0 KR", "P_13_6_1"),
        ("zero_wdt", "0 WDT", "P_13_6_2"),
        ("zero_export", "0 EX", "P_13_6_3"),
        ("reverse_charge", "oo", "P_13_10"),
        ("out_of_scope_outside_territory", "np I", "P_13_8"),
        ("out_of_scope_article_100", "np II", "P_13_9"),
    ],
)
async def test_build_fa3_xml_maps_supported_vat_treatments(
    treatment: str,
    schema_code: str,
    summary_bucket: str,
) -> None:
    xml = build_fa3_xml(ready_vat_treatment_draft(treatment))

    assert f"<P_12>{schema_code}</P_12>" in xml
    assert f"<{summary_bucket}>200.00</{summary_bucket}>" in xml
    assert "<P_15>200.00</P_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_maps_exempt_vat_treatment_with_legal_basis() -> None:
    xml = build_fa3_xml(ready_exempt_draft())

    assert "<P_12>zw</P_12>" in xml
    assert "<P_13_7>200.00</P_13_7>" in xml
    assert "<Zwolnienie>" in xml
    assert "<P_19>1</P_19>" in xml
    assert "<P_19A>art. 43 ust. 1 pkt 10 ustawy o VAT</P_19A>" in xml
    assert "<P_19N>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_requires_exemption_legal_basis_for_exempt_lines() -> None:
    with pytest.raises(ValueError, match="VAT exemption legal basis"):
        build_fa3_xml(ready_vat_treatment_draft("exempt"))


async def test_build_fa3_xml_maps_advance_order_line_vat_treatment() -> None:
    xml = build_fa3_xml(ready_advance_wdt_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<P_12Z>0 WDT</P_12Z>" in xml
    assert "<P_13_6_2>200.00</P_13_6_2>" in xml
    assert "<P_15Z>200.00</P_15Z>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_advance_order_line_procedure() -> None:
    xml = build_fa3_xml(ready_advance_procedure_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<ProceduraZ>TT_D</ProceduraZ>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_advance_order_annex_15_marker() -> None:
    xml = build_fa3_xml(ready_advance_annex_15_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<P_12Z_Zal_15>1</P_12Z_Zal_15>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_transaction_order_refs_on_advance_invoice() -> None:
    xml = build_fa3_xml(ready_advance_transaction_references_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<Zamowienie>" in xml
    assert "<WartoscZamowienia>246.00</WartoscZamowienia>" in xml
    assert "<WarunkiTransakcji>" in xml
    assert "<Zamowienia>" in xml
    assert "<NrZamowienia>ORD/2026/05/02</NrZamowienia>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_emits_advance_order_special_xii() -> None:
    xml = build_fa3_xml(ready_advance_special_xii_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<P_12Z_XII>8.5</P_12Z_XII>" in xml
    assert "<P_12Z>" not in xml
    assert "<P_13_5>200.00</P_13_5>" in xml
    assert "<P_14_5>17.00</P_14_5>" in xml
    assert "<P_15Z>217.00</P_15Z>" in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


async def test_build_fa3_xml_preserves_advance_order_line_details() -> None:
    xml = build_fa3_xml(ready_advance_line_details_draft())

    assert "<RodzajFaktury>ZAL</RodzajFaktury>" in xml
    assert "<UU_IDZ>ORDER-1</UU_IDZ>" in xml
    assert "<IndeksZ>SKU-Z-001</IndeksZ>" in xml
    assert "<GTINZ>05901234123457</GTINZ>" in xml
    assert "<PKWiUZ>62.02.30.0</PKWiUZ>" in xml
    assert "<CNZ>84713000</CNZ>" in xml
    assert "<PKOBZ>1122</PKOBZ>" in xml
    assert "<KwotaAkcyzyZ>12.30</KwotaAkcyzyZ>" in xml
    assert "<P_6A>" not in xml

    validation = await ksef_validate_fa3_xml(xml)
    assert validation.valid is True


def test_build_fa3_xml_blocks_advance_order_line_supply_date() -> None:
    draft = ready_advance_line_details_draft()
    draft.lines[0].supply_date = date(2026, 6, 5)

    with pytest.raises(ValueError, match="supply_date"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_ambiguous_advance_order_unit_price_basis() -> None:
    draft = ready_advance_draft()
    draft.lines[0].unit_price_gross = Decimal("123.00")

    with pytest.raises(ValueError, match="mutually exclusive"):
        build_fa3_xml(draft)


def test_build_fa3_xml_blocks_unsupported_advance_order_line_procedure() -> None:
    draft = ready_advance_procedure_draft()
    draft.lines[0].procedure = "I_42"

    with pytest.raises(ValueError, match="not supported on advance order rows"):
        build_fa3_xml(draft)
