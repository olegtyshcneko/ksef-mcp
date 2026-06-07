import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from ksef_mcp.config import Settings
from ksef_mcp.draft.models import FieldProvenance, InvoiceDraft, InvoiceDraftPatch
from ksef_mcp.storage import Storage
from ksef_mcp.tools.drafts import (
    DraftStartInput,
    DraftUpdateInput,
    DraftValidateInput,
    ksef_start_invoice_draft,
    ksef_update_invoice_draft,
    ksef_validate_invoice_draft,
)
from ksef_mcp.tools.sources import AddSourceDocumentInput, ksef_add_source_document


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


def complete_explicit_line_amounts_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["quantity"] = "1"
    patch_data["lines"][0].pop("unit_net_price")
    patch_data["lines"][0]["net_amount"] = "100.00"
    patch_data["lines"][0]["vat_amount"] = "23.00"
    patch_data["lines"][0]["gross_amount"] = "123.00"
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


def complete_paid_without_terms_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"] = {
        "settlement_status": "paid",
        "payment_date": "2026-06-07",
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


def complete_advance_order_total_override_patch() -> InvoiceDraftPatch:
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["advance_order_total"] = "1000.00"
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


def complete_common_body_metadata_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data.update(
        {
            "issue_place": "Warszawa",
            "warehouse_documents": ["WZ/2026/06/001"],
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


def complete_billing_period_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["sale_date"] = "2026-06-30"
    patch_data["billing_period_start"] = "2026-06-01"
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
                "color": "black",
                "registration_number": "WX12345",
                "production_year": "2026",
                "land_vehicle_mileage": "1200",
                "vin": "5YJYGDEE0MF123456",
                "land_vehicle_type": "passenger car",
            }
        ],
    }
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


def complete_buyer_jst_vat_group_patch() -> InvoiceDraftPatch:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"]["jst_subordinate_unit"] = True
    patch_data["buyer"]["vat_group_member"] = True
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_buyer_jst_vat_group_with_third_parties_patch() -> InvoiceDraftPatch:
    patch_data = complete_buyer_jst_vat_group_patch().model_dump(mode="json")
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


def complete_correction_settlement_adjustments_patch() -> InvoiceDraftPatch:
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["settlement"] = {
        "charges": [
            {"amount": "10.00", "reason": "Correction surcharge"},
        ],
        "deductions": [
            {"amount": "5.00", "reason": "Correction credit"},
        ],
    }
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


def complete_foreign_currency_tax_id_zero_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_tax_id_zero_correction_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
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


def complete_rowless_summary_final_correction_patch() -> InvoiceDraftPatch:
    patch_data = complete_final_correction_patch().model_dump(mode="json")
    patch_data["lines"] = []
    patch_data["summary_overrides"] = {
        "base_rate_net_total": "-10.00",
        "base_rate_vat_total": "-2.30",
        "total_gross": "-12.30",
    }
    return InvoiceDraftPatch.model_validate(patch_data)


def complete_foreign_currency_final_correction_metadata_patch() -> InvoiceDraftPatch:
    patch_data = complete_final_correction_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    patch_data["advance_amount_before_correction"] = "246.00"
    patch_data["advance_currency_exchange_rate_before_correction"] = "4.25"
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
        "lot_numbers": ["LOT-2026-05-A", "LOT-2026-05-B"],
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


def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "state.sqlite3")


async def test_start_invoice_draft_persists_empty_incomplete_draft(tmp_path: Path) -> None:
    store = storage(tmp_path)

    result = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    assert result.status == "incomplete"
    assert result.draft_id
    assert "seller.name" in result.missing_fields
    assert "buyer.name" in result.missing_fields
    assert store.get_invoice_draft(result.draft_id) is not None


async def test_start_invoice_draft_applies_seller_profile_defaults(tmp_path: Path) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 1234567890",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
                "  gln: 5901234123457",
                "  vat_prefix: PL",
                "  eori_number: PL123456789000000",
                "  email: billing@example.com",
                "  phone: +48123456789",
                "payment:",
                "  method: transfer",
                "  bank_account: 10101010101010101010101010",
                "  due_days: 14",
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=profile,
    )
    store = Storage(settings.ksef_ledger_db_path)

    result = await ksef_start_invoice_draft(
        input=DraftStartInput(
            seed=InvoiceDraftPatch.model_validate({"issue_date": "2026-06-06"})
        ),
        storage=store,
        settings=settings,
    )

    draft = store.require_invoice_draft(result.draft_id)
    assert draft.seller is not None
    assert draft.seller.name == "Profile Seller Sp. z o.o."
    assert draft.seller.nip == "1234567890"
    assert draft.seller.country_code == "PL"
    assert draft.seller.address_line_1 == "ul. Profilowa 1"
    assert draft.seller.address_line_2 == "00-001 Warszawa"
    assert draft.seller.gln == "5901234123457"
    assert draft.seller.vat_prefix == "PL"
    assert draft.seller.eori_number == "PL123456789000000"
    assert draft.seller.email == "billing@example.com"
    assert draft.seller.phone == "+48123456789"
    assert draft.payment is not None
    assert draft.payment.method == "transfer"
    assert draft.payment.bank_account == "10101010101010101010101010"
    assert draft.payment.due_date.isoformat() == "2026-06-20"
    assert "seller.name" not in result.missing_fields
    assert "payment.method" not in result.missing_fields
    assert "payment.due_date" not in result.missing_fields


async def test_first_standard_invoice_seed_example_is_ready_with_profile_defaults(
    tmp_path: Path,
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 5260250274",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
                "  address_line_2: 00-001 Warszawa",
                "payment:",
                "  method: transfer",
                "  bank_account: 10101010101010101010101010",
                "  due_days: 14",
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="5260250274",
        ksef_test_nip="5260250274",
        ksef_allow_real_nip_in_test=True,
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=profile,
    )
    store = Storage(settings.ksef_ledger_db_path)
    seed_data = json.loads(
        Path("docs/examples/first_standard_invoice_seed.example.json").read_text(
            encoding="utf-8"
        )
    )

    started = await ksef_start_invoice_draft(
        input=DraftStartInput(seed=InvoiceDraftPatch.model_validate(seed_data)),
        storage=store,
        settings=settings,
    )
    validation = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert started.status == "ready"
    assert started.missing_fields == []
    assert validation.ready_for_prepare is True
    assert validation.computed_preview is not None
    assert validation.computed_preview.net_total == Decimal("200.00")
    assert validation.computed_preview.vat_total == Decimal("46.00")
    assert validation.computed_preview.gross_total == Decimal("246.00")


async def test_start_invoice_draft_seed_overrides_seller_profile_defaults(
    tmp_path: Path,
) -> None:
    profile = tmp_path / "seller_profile.yaml"
    profile.write_text(
        "\n".join(
            [
                "seller:",
                "  name: Profile Seller Sp. z o.o.",
                "  nip: 1234567890",
                "  country_code: PL",
                "  address_line_1: ul. Profilowa 1",
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(
        ksef_nip="1234567890",
        ksef_token="secret",
        ksef_ledger_db_path=tmp_path / "state.sqlite3",
        seller_profile_path=profile,
    )
    store = Storage(settings.ksef_ledger_db_path)

    result = await ksef_start_invoice_draft(
        input=DraftStartInput(
            seed=InvoiceDraftPatch.model_validate(
                {
                    "seller": {
                        "name": "Seed Seller",
                        "nip": "1111111111",
                        "country_code": "DE",
                        "address_line_1": "Seed address",
                    }
                }
            )
        ),
        storage=store,
        settings=settings,
    )

    draft = store.require_invoice_draft(result.draft_id)
    assert draft.seller is not None
    assert draft.seller.name == "Seed Seller"
    assert draft.seller.nip == "1111111111"
    assert draft.seller.country_code == "DE"
    assert draft.seller.address_line_1 == "Seed address"


async def test_start_invoice_draft_persists_source_document_links(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    source = await ksef_add_source_document(
        input=AddSourceDocumentInput(
            title="Source contract",
            content="Buyer and line facts live here.",
            origin="contract.txt",
        ),
        storage=store,
    )
    assert source.source_document_id is not None

    result = await ksef_start_invoice_draft(
        input=DraftStartInput(source_document_ids=[source.source_document_id]),
        storage=store,
    )

    draft = store.require_invoice_draft(result.draft_id)
    assert draft.source_document_ids == [source.source_document_id]
    assert draft.advisory_fields == {}
    assert draft.field_provenance == {}
    assert result.warnings == []


async def test_start_invoice_draft_warns_on_missing_source_document_links(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)

    result = await ksef_start_invoice_draft(
        input=DraftStartInput(source_document_ids=["src_missing"]),
        storage=store,
    )

    draft = store.require_invoice_draft(result.draft_id)
    assert draft.source_document_ids == []
    assert result.warnings == ["source_document_not_found:src_missing"]


async def test_update_invoice_draft_reaches_ready_state_for_complete_standard_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_standard_patch(),
        ),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("200.00")
    assert result.computed_preview.vat_total == Decimal("46.00")
    assert result.computed_preview.gross_total == Decimal("246.00")


async def test_validate_invoice_draft_accepts_rich_payment_details(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_rich_payment_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.payment is not None
    assert draft.payment.settlement_status == "paid"
    assert draft.payment.payment_date is not None
    assert draft.payment.bank_accounts[0].swift == "BREXPLPW"
    assert draft.payment.factor_bank_accounts[0].own_bank_account_type == "factor_collection"
    assert draft.payment.discount_terms == "2% if paid within 7 days"


async def test_validate_invoice_draft_accepts_paid_without_method_or_due_date(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_paid_without_terms_patch(),
        ),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert "payment.method" not in result.missing_fields
    assert "payment.due_date" not in result.missing_fields
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_payment_link_and_ipksef(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_payment_link_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.payment is not None
    assert draft.payment.payment_link is not None
    assert draft.payment.ipksef == "123ABCDEFGHIJ"


async def test_validate_invoice_draft_accepts_settlement_adjustments(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_settlement_adjustments_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.settlement is not None
    assert draft.settlement.charges[0].amount == Decimal("10.00")
    assert draft.settlement.deductions[0].reason == "Promotional credit"


async def test_validate_invoice_draft_accepts_correction_settlement_adjustments(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_correction_settlement_adjustments_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.settlement is not None
    assert draft.settlement.charges[0].reason == "Correction surcharge"
    assert draft.settlement.deductions[0].amount == Decimal("5.00")


async def test_validate_invoice_draft_accepts_footer_information_and_registry(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_footer_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.footer is not None
    assert draft.footer.additional_informations == ["Invoice generated electronically."]
    assert draft.footer.registries[0].krs == "0000123456"


async def test_validate_invoice_draft_blocks_invalid_footer_registry(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_footer_patch().model_dump(mode="json")
    patch_data["footer"]["registries"][0]["krs"] = "123"
    patch_data["footer"]["registries"][0]["regon"] = "ABC"
    patch_data["footer"]["registries"][0]["bdo"] = "1234567890"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert {
        (error.code, error.field)
        for error in result.blocking_errors
        if error.field is not None
    } >= {
        ("invalid_footer_registry", "footer.registries.0.krs"),
        ("invalid_footer_registry", "footer.registries.0.regon"),
        ("invalid_footer_registry", "footer.registries.0.bdo"),
    }


async def test_validate_invoice_draft_blocks_empty_footer_registry(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_footer_patch().model_dump(mode="json")
    patch_data["footer"]["registries"][0] = {}
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "empty_footer_registry"
        and error.field == "footer.registries.0"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_incomplete_settlement_entry(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_settlement_adjustments_patch().model_dump(mode="json")
    patch_data["settlement"]["charges"][0].pop("reason")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "settlement.charges.0.reason" in result.missing_fields


async def test_validate_invoice_draft_blocks_negative_settlement_amount(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_settlement_adjustments_patch().model_dump(mode="json")
    patch_data["settlement"]["deductions"][0]["amount"] = "-1.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_settlement_entry"
        and error.field == "settlement.deductions.0.amount"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_settlement_amount_due_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_settlement_adjustments_patch().model_dump(mode="json")
    patch_data["settlement"]["amount_due"] = "999.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "settlement_balance_mismatch"
        and error.field == "settlement.amount_due"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_settlement_choice_conflict(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_settlement_adjustments_patch().model_dump(mode="json")
    patch_data["settlement"]["amount_due"] = "251.00"
    patch_data["settlement"]["amount_to_settle"] = "1.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_settlement_choice"
        and error.field == "settlement"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_settlement_on_advance_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["settlement"] = complete_settlement_adjustments_patch().model_dump(
        mode="json"
    )["settlement"]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("246.00")


async def test_validate_invoice_draft_accepts_settlement_on_advance_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_correction_patch().model_dump(mode="json")
    patch_data["settlement"] = complete_correction_settlement_adjustments_patch().model_dump(
        mode="json"
    )["settlement"]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_blocks_invalid_ipksef(tmp_path: Path) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_payment_link_patch().model_dump(mode="json")
    patch_data["payment"]["ipksef"] = "IPKSEF-123"
    patch_data["payment"]["payment_link"] = (
        "https://payments.example.com/pay?IPKSeF=123ABCDEFGHIJ"
    )
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_payment_ipksef"
        and error.field == "payment.ipksef"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_invalid_payment_link(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_payment_link_patch().model_dump(mode="json")
    patch_data["payment"]["payment_link"] = "https://payments.example.com/pay?invoice=FV1"
    patch_data["payment"].pop("ipksef")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_payment_link"
        and error.field == "payment.payment_link"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_payment_link_ipksef_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_payment_link_patch().model_dump(mode="json")
    patch_data["payment"]["ipksef"] = "999ABCDEFGHIJ"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "payment_link_ipksef_mismatch"
        and error.field == "payment.payment_link"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_partial_payment_details(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_partial_payment_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.payment is not None
    assert draft.payment.settlement_status == "partial"
    assert draft.payment.partial_payments[0].amount == Decimal("50.00")
    assert draft.payment.partial_payments[0].method == "card"


async def test_validate_invoice_draft_blocks_unsupported_partial_payment_method(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_partial_payment_patch().model_dump(mode="json")
    patch_data["payment"]["partial_payments"][0]["method"] = "crypto"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "unsupported_payment_method"
        and error.field == "payment.partial_payments.0.method"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_paid_status_with_partial_payments(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_partial_payment_patch().model_dump(mode="json")
    patch_data["payment"]["settlement_status"] = "paid"
    patch_data["payment"]["payment_date"] = "2026-06-09"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_payment_state"
        and error.field == "payment.partial_payments"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_partial_payment_without_status(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_partial_payment_patch().model_dump(mode="json")
    patch_data["payment"]["settlement_status"] = "unpaid"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_payment_state"
        and error.field == "payment.settlement_status"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_final_partial_sum_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_partial_payment_patch().model_dump(mode="json")
    patch_data["payment"]["settlement_status"] = "final_partial"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "partial_payment_total_mismatch"
        and error.field == "payment.partial_payments"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_incomplete_skonto(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_rich_payment_patch().model_dump(mode="json")
    patch_data["payment"].pop("discount_amount")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_payment_discount"
        and error.field == "payment.discount_amount"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_other_payment_method_and_described_term(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_other_payment_method_patch(),
        ),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.payment is not None
    assert draft.payment.other_method is True
    assert draft.payment.method is None
    assert draft.payment.payment_terms[0].quantity == 14


async def test_validate_invoice_draft_blocks_other_payment_method_without_description(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_other_payment_method_patch().model_dump(mode="json")
    patch_data["payment"].pop("description")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "payment.description" in result.missing_fields


async def test_validate_invoice_draft_blocks_method_with_other_payment_method(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_other_payment_method_patch().model_dump(mode="json")
    patch_data["payment"]["method"] = "transfer"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_payment_method"
        and error.field == "payment.method"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_unsupported_payment_method(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["payment"]["method"] = "crypto"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "unsupported_payment_method"
        and error.field == "payment.method"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_incomplete_described_payment_term(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_other_payment_method_patch().model_dump(mode="json")
    patch_data["payment"]["payment_terms"][0].pop("unit")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "payment.payment_terms.0.unit" in result.missing_fields


async def test_validate_invoice_draft_accepts_simplified_invoice_type(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_type"] = "simplified"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("246.00")


async def test_validate_invoice_draft_accepts_minimal_buyer_on_simplified_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_type"] = "simplified"
    patch_data["buyer"] = {
        "identifier_type": "Nip",
        "identifier_value": "9876543210",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_requires_address_for_simplified_other_buyer(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["invoice_type"] = "simplified"
    patch_data["buyer"] = {
        "identifier_type": "Other",
        "identifier_value": "BUYER-EXT-1",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "buyer.country_code" in result.missing_fields
    assert "buyer.address_line_1" in result.missing_fields


async def test_validate_invoice_draft_requires_identity_country_for_other_buyer(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"] = {
        "name": "Buyer Branch Sp. z o.o.",
        "identifier_type": "Other",
        "identifier_value": "US-TAX-123",
        "country_code": "PL",
        "address_line_1": "ul. Lokalna 4",
        "address_line_2": "00-004 Warszawa",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "buyer.identity_country_code" in result.missing_fields


async def test_validate_invoice_draft_blocks_invalid_buyer_nip_shape(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"]["identifier_value"] = "0000000000"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].field == "buyer.identifier_value"


async def test_validate_invoice_draft_blocks_invalid_buyer_eu_vat_shape(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"]["identifier_type"] = "VatUe"
    patch_data["buyer"]["identifier_value"] = "ZZ123"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].field == "buyer.identifier_value"


async def test_validate_invoice_draft_blocks_invalid_buyer_other_identity_country(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"] = {
        "name": "Buyer Branch Sp. z o.o.",
        "identifier_type": "Other",
        "identifier_value": "US-TAX-123",
        "identity_country_code": "XX",
        "country_code": "PL",
        "address_line_1": "ul. Lokalna 4",
        "address_line_2": "00-004 Warszawa",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].field == "buyer.identity_country_code"


async def test_validate_invoice_draft_blocks_buyer_identity_country_without_other_id(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"]["identity_country_code"] = "US"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].field == "buyer.identity_country_code"


async def test_validate_invoice_draft_blocks_buyer_taxpayer_status(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"]["taxpayer_status"] = "liquidation"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].field == "buyer.taxpayer_status"


async def test_validate_invoice_draft_requires_party_correspondence_pairs(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["seller"]["correspondence_address_line_1"] = "ul. Korespondencyjna 3"
    patch_data["buyer"]["correspondence_country_code"] = "DE"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "seller.correspondence_country_code" in result.missing_fields
    assert "buyer.correspondence_address_line_1" in result.missing_fields


async def test_validate_invoice_draft_accepts_party_correspondence_and_other_identity(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["seller"].update(
        {
            "taxpayer_status": "liquidation",
            "correspondence_country_code": "PL",
            "correspondence_address_line_1": "ul. Korespondencyjna 3",
            "correspondence_address_line_2": "00-003 Warszawa",
            "correspondence_gln": "5901234123457",
        }
    )
    patch_data["buyer"] = {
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
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_still_requires_buyer_address_on_standard_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["buyer"] = {
        "identifier_type": "Nip",
        "identifier_value": "9876543210",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "buyer.name" in result.missing_fields
    assert "buyer.country_code" in result.missing_fields
    assert "buyer.address_line_1" in result.missing_fields
    assert "buyer.address_line_2" in result.missing_fields


async def test_validate_invoice_draft_accepts_gross_unit_price_line(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_gross_unit_price_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("100.00")
    assert result.computed_preview.vat_total == Decimal("23.00")
    assert result.computed_preview.gross_total == Decimal("123.00")


async def test_validate_invoice_draft_accepts_explicit_line_amounts(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_explicit_line_amounts_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("100.00")
    assert result.computed_preview.vat_total == Decimal("23.00")
    assert result.computed_preview.gross_total == Decimal("123.00")


async def test_validate_invoice_draft_accepts_summary_overrides(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_summary_overrides_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("210.00")
    assert result.computed_preview.vat_total == Decimal("43.70")
    assert result.computed_preview.gross_total == Decimal("253.70")


async def test_validate_invoice_draft_blocks_both_unit_price_bases(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["unit_price_gross"] = "123.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_line_amount_shape"
        and error.field == "lines.0.unit_price_gross"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_explicit_line_amount_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_explicit_line_amounts_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_amount"] = "20.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_line_amount_totals"
        and error.field == "lines.0.gross_amount"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_summary_override_total_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["summary_overrides"] = {
        "base_rate_net_total": "190.00",
        "base_rate_vat_total": "43.70",
        "zero_rate_wdt_total": "20.00",
        "total_gross": "253.69",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_summary_override_totals"
        and error.field == "summary_overrides.total_gross"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_reports_missing_foreign_currency_exchange_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch = complete_standard_patch()
    patch.currency = "EUR"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=patch),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "exchange_rate.rate" in result.missing_fields
    assert "exchange_rate.confirmed_basis" in result.missing_fields


async def test_validate_invoice_draft_accepts_confirmed_foreign_currency_exchange_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.currency == "EUR"


async def test_validate_invoice_draft_requires_confirmed_exchange_rate_basis(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "exchange_rate.confirmed_basis" in result.missing_fields
    assert "exchange_rate.rate" not in result.missing_fields
    assert "exchange_rate.source" not in result.missing_fields
    assert "exchange_rate.effective_date" not in result.missing_fields


async def test_validate_invoice_draft_accepts_foreign_currency_line_exchange_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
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
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []


async def test_validate_invoice_draft_blocks_invalid_line_currency_exchange_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["currency"] = "EUR"
    patch_data["exchange_rate"] = {
        "rate": "4.25",
        "source": "NBP",
        "table_no": "123/A/NBP/2026",
        "effective_date": "2026-06-05",
        "confirmed_basis": "Confirmed NBP table from the prior business day.",
    }
    patch_data["lines"][0]["currency_exchange_rate"] = "0"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_line_currency_exchange_rate"
        and error.field == "lines.0.currency_exchange_rate"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_pln_line_currency_exchange_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["currency_exchange_rate"] = "4.30"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_line_currency_exchange_rate"
        and error.field == "lines.0.currency_exchange_rate"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_special_invoice_annotations(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["cash_accounting"] = True
    patch_data["self_billing"] = True
    patch_data["simplified_procedure"] = True
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_common_body_metadata(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_common_body_metadata_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.issue_place == "Warszawa"
    assert draft.warehouse_documents == ["WZ/2026/06/001"]
    assert draft.additional_descriptions[0].key == "project"
    assert draft.return_of_excise is True


async def test_validate_invoice_draft_accepts_billing_period_start(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_billing_period_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_blocks_billing_period_start_after_sale_date(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_billing_period_patch().model_dump(mode="json")
    patch_data["billing_period_start"] = "2026-07-01"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_billing_period"
        and error.field == "billing_period_start"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_new_transport_supply(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_new_transport_supply_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.new_transport_supply is not None
    assert draft.new_transport_supply.article_42_5_required is True
    assert draft.new_transport_supply.items[0].land_vehicle_mileage == "1200"


async def test_validate_invoice_draft_blocks_new_transport_without_items(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["new_transport_supply"] = {"article_42_5_required": True}
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_new_transport_supply"
        and error.field == "new_transport_supply.items"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_new_transport_ambiguous_vehicle_kind(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_new_transport_supply_patch().model_dump(mode="json")
    patch_data["new_transport_supply"]["items"][0][
        "vessel_working_hours"
    ] = "20"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_new_transport_supply"
        and error.field == "new_transport_supply.items.0"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_new_transport_multiple_land_ids(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_new_transport_supply_patch().model_dump(mode="json")
    patch_data["new_transport_supply"]["items"][0]["body_number"] = "BODY-123"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_new_transport_supply"
        and error.field == "new_transport_supply.items.0"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_nonstandard_vat_treatment_without_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_wdt_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("200.00")
    assert result.computed_preview.vat_total == Decimal("0.00")
    assert result.computed_preview.gross_total == Decimal("200.00")


async def test_validate_invoice_draft_blocks_unsupported_advance_line_procedure(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["lines"][0]["procedure"] = "I_42"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "unsupported_order_line_procedure"


async def test_validate_invoice_draft_accepts_line_details(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_line_details_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_blocks_advance_line_supply_date(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["lines"][0]["supply_date"] = "2026-06-05"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "unsupported_order_line_supply_date"
    assert result.blocking_errors[0].field == "lines.0.supply_date"


def test_invoice_line_detail_fields_reject_invalid_shape() -> None:
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["unique_id"] = "x" * 51

    with pytest.raises(ValidationError):
        InvoiceDraftPatch.model_validate(patch_data)

    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["gtin"] = "1" * 21

    with pytest.raises(ValidationError):
        InvoiceDraftPatch.model_validate(patch_data)

    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["excise_amount"] = "12.345"

    with pytest.raises(ValidationError):
        InvoiceDraftPatch.model_validate(patch_data)


async def test_validate_invoice_draft_accepts_margin_procedure(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_margin_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("200.00")


async def test_validate_invoice_draft_accepts_taxi_flat_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_taxi_flat_rate_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("200.00")
    assert result.computed_preview.vat_total == Decimal("8.00")
    assert result.computed_preview.gross_total == Decimal("208.00")


async def test_validate_invoice_draft_requires_four_percent_taxi_flat_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_taxi_flat_rate_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "8"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_taxi_flat_rate"
    assert result.blocking_errors[0].field == "lines.0.vat_rate"


async def test_validate_invoice_draft_blocks_vat_treatment_on_taxi_flat_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_taxi_flat_rate_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["vat_treatment"] = "zero_domestic"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(error.code == "invalid_taxi_flat_rate" for error in result.blocking_errors)


async def test_validate_invoice_draft_accepts_special_xii(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_special_xii_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("200.00")
    assert result.computed_preview.vat_total == Decimal("17.00")
    assert result.computed_preview.gross_total == Decimal("217.00")


async def test_validate_invoice_draft_requires_vat_rate_xii_for_special_xii(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_special_xii_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate_xii")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "lines.0.vat_rate_xii" in result.missing_fields


async def test_validate_invoice_draft_blocks_vat_rate_on_special_xii(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_special_xii_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "23"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(error.code == "invalid_special_xii" for error in result.blocking_errors)


async def test_validate_invoice_draft_blocks_vat_rate_xii_on_standard_line(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate_xii"] = "8.5"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(error.code == "invalid_special_xii" for error in result.blocking_errors)


async def test_validate_invoice_draft_accepts_transaction_references(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_transaction_references_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.transaction_conditions is not None
    assert draft.transaction_conditions.contracts[0].contract_number == "CTR/2026/05/01"
    assert draft.transaction_conditions.orders[0].order_number == "ORD/2026/05/02"


async def test_validate_invoice_draft_blocks_empty_transaction_references(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "contracts": [{}],
        "orders": [{}],
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_conditions"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_transaction_terms(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_transaction_terms_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.transaction_conditions is not None
    assert draft.transaction_conditions.lot_numbers == [
        "LOT-2026-05-A",
        "LOT-2026-05-B",
    ]
    assert draft.transaction_conditions.delivery_terms == "DAP Berlin"
    assert draft.transaction_conditions.contract_exchange_rate == Decimal("4.2512")
    assert draft.transaction_conditions.contract_currency == "EUR"
    assert draft.transaction_conditions.intermediary_entity is True


async def test_validate_invoice_draft_blocks_incomplete_transaction_exchange_pair(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "contract_exchange_rate": "4.2512",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_conditions"
        and error.field == "transaction_conditions.contract_currency"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_pln_transaction_contract_currency(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "contract_exchange_rate": "4.2512",
        "contract_currency": "PLN",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_conditions"
        and error.field == "transaction_conditions.contract_currency"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_transaction_transport(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_transaction_transport_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.transaction_conditions is not None
    assert draft.transaction_conditions.transports[0].transport_type == "road"
    assert draft.transaction_conditions.transports[0].cargo_type == "parcel"


async def test_validate_invoice_draft_accepts_transaction_carrier_shipping(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_transaction_carrier_shipping_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert draft.transaction_conditions is not None
    transport = draft.transaction_conditions.transports[0]
    assert transport.carrier_identity is not None
    assert transport.carrier_identity.identifier_type == "Nip"
    assert transport.carrier_address is not None
    assert transport.carrier_address.country_code == "PL"
    assert transport.shipping_from is not None
    assert transport.shipping_from.gln == "5901234123457"
    assert transport.shipping_via[0].country_code == "DE"
    assert transport.shipping_to is not None
    assert transport.shipping_to.address_line_1 == "Kunde GmbH"


async def test_validate_invoice_draft_blocks_transaction_transport_without_cargo(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["transaction_conditions"] = {
        "transports": [
            {
                "transport_type": "road",
                "transport_order_number": "TRN/2026/05/01",
            }
        ],
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_transport"
        and error.field == "transaction_conditions.transports.0.cargo_type"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_transaction_carrier_without_address(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_transaction_carrier_shipping_patch().model_dump(mode="json")
    patch_data["transaction_conditions"]["transports"][0].pop("carrier_address")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_transport_carrier"
        and error.field == "transaction_conditions.transports.0.carrier_address"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_transaction_transport_end_before_start(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_transaction_transport_patch().model_dump(mode="json")
    patch_data["transaction_conditions"]["transports"][0][
        "transport_start"
    ] = "2026-05-03T14:00:00+02:00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_transport"
        and error.field == "transaction_conditions.transports.0.transport_end"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_transaction_transport_timestamp_outside_xsd_range(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_transaction_transport_patch().model_dump(mode="json")
    patch_data["transaction_conditions"]["transports"][0][
        "transport_start"
    ] = "2021-09-30T23:59:59Z"
    patch_data["transaction_conditions"]["transports"][0][
        "transport_end"
    ] = "2021-10-01T00:00:00Z"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_transaction_transport"
        and error.field == "transaction_conditions.transports.0.transport_start"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_requires_margin_procedure_for_margin_line(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["tax_regime"] = "margin"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "margin_procedure" in result.missing_fields


async def test_validate_invoice_draft_blocks_vat_rate_on_margin_line(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_margin_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "23"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_margin_line"


async def test_validate_invoice_draft_requires_exemption_legal_basis(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["vat_treatment"] = "exempt"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "vat_exemption.legal_basis" in result.missing_fields


async def test_validate_invoice_draft_accepts_exemption_legal_basis(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_exempt_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_blocks_ambiguous_exemption_legal_basis(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_exempt_patch().model_dump(mode="json")
    patch_data["vat_exemption"]["legal_basis_other"] = "other legal basis"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_vat_exemption_basis"


async def test_validate_invoice_draft_blocks_exemption_basis_without_exempt_line(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["vat_exemption"] = {
        "legal_basis_act": "art. 43 ust. 1 pkt 10 ustawy o VAT",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_vat_exemption_basis"


async def test_validate_invoice_draft_blocks_nonzero_rate_for_zero_treatment(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "23"
    patch_data["lines"][0]["vat_treatment"] = "zero_wdt"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "vat_treatment_rate_mismatch"


async def test_validate_invoice_draft_accepts_confirmed_line_sale_category(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["sale_category"] = "zero_wdt"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("200.00")


async def test_validate_invoice_draft_blocks_sale_category_rate_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "23"
    patch_data["lines"][0]["sale_category"] = "zero_wdt"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "sale_category_mismatch"
    assert result.blocking_errors[0].field == "lines.0.sale_category"


async def test_validate_invoice_draft_blocks_sale_category_treatment_mismatch(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("vat_rate")
    patch_data["lines"][0]["vat_treatment"] = "zero_export"
    patch_data["lines"][0]["sale_category"] = "zero_wdt"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "sale_category_mismatch"
    assert result.blocking_errors[0].field == "lines.0.sale_category"


async def test_validate_invoice_draft_blocks_numeric_rate_for_reverse_charge(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["vat_rate"] = "23"
    patch_data["lines"][0]["vat_treatment"] = "reverse_charge"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "vat_treatment_rate_mismatch"


async def test_validate_invoice_draft_blocks_unconfirmed_advisory_fields(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    draft = InvoiceDraft()
    draft.apply_patch(complete_standard_patch())
    draft.advisory_fields["lines.0.vat_rate"] = False
    store.save_invoice_draft(draft)

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=draft.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "unconfirmed_suggestion"


async def test_start_invoice_draft_ignores_seed_advisory_state(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    patch_data = complete_standard_patch().model_dump()
    patch_data["advisory_fields"] = {"buyer.name": True}
    patch_data["field_provenance"] = {
        "buyer.name": [
            FieldProvenance(
                source_document_id="source_1",
                suggested_value="Buyer Sp. z o.o.",
                confidence=0.8,
                extraction_method="seed",
                created_at=datetime.now(UTC),
            )
        ]
    }

    started = await ksef_start_invoice_draft(
        input=DraftStartInput(seed=InvoiceDraftPatch.model_validate(patch_data)),
        storage=store,
    )

    draft = store.require_invoice_draft(started.draft_id)
    assert draft.advisory_fields == {}
    assert draft.field_provenance == {}


async def test_update_invoice_draft_ignores_patch_advisory_confirmation(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    draft = InvoiceDraft()
    draft.apply_patch(complete_standard_patch())
    draft.advisory_fields["buyer.name"] = False
    store.save_invoice_draft(draft)

    patch = InvoiceDraftPatch(
        advisory_fields={"buyer.name": True},
        field_provenance={
            "buyer.name": [
                FieldProvenance(
                    source_document_id="source_1",
                    suggested_value="Buyer Sp. z o.o.",
                    confidence=0.8,
                    extraction_method="patch",
                    created_at=datetime.now(UTC),
                )
            ]
        },
    )

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=draft.draft_id, patch=patch),
        storage=store,
    )

    stored = store.require_invoice_draft(draft.draft_id)
    assert result.ready_for_prepare is False
    assert stored.advisory_fields == {"buyer.name": False}
    assert stored.field_provenance == {}


async def test_update_invoice_draft_ignores_unsupported_confirmation_keys(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    draft = InvoiceDraft()
    draft.apply_patch(complete_standard_patch())
    draft.advisory_fields["payload_hash"] = False
    store.save_invoice_draft(draft)

    result = await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=draft.draft_id,
            patch=InvoiceDraftPatch(),
            confirmations={"payload_hash": True, "buyer.name": True},
        ),
        storage=store,
    )

    stored = store.require_invoice_draft(draft.draft_id)
    assert stored.advisory_fields == {"payload_hash": False}
    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].field == "payload_hash"


async def test_validate_invoice_draft_accepts_complete_pln_advance_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_advance_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("246.00")


async def test_validate_invoice_draft_accepts_advance_explicit_line_amounts(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_advance_explicit_line_amounts_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("100.00")
    assert result.computed_preview.vat_total == Decimal("23.00")
    assert result.computed_preview.gross_total == Decimal("123.00")


async def test_validate_invoice_draft_requires_advance_payment_fx_rate_for_foreign_currency(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_foreign_currency_advance_patch().model_dump(mode="json")
    patch_data["advance_payments"][0].pop("currency_exchange_rate")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "advance_payments.0.currency_exchange_rate" in result.missing_fields


async def test_validate_invoice_draft_accepts_complete_foreign_currency_advance_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_foreign_currency_advance_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_blocks_line_exchange_rate_on_advance_rows(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_foreign_currency_advance_patch().model_dump(mode="json")
    patch_data["lines"][0]["currency_exchange_rate"] = "4.30"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "unsupported_order_line_currency_exchange_rate"
        and error.field == "lines.0.currency_exchange_rate"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_gross_unit_price_input_on_advance_rows(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["lines"][0].pop("unit_net_price")
    patch_data["lines"][0]["quantity"] = "1"
    patch_data["lines"][0]["unit_price_gross"] = "123.00"
    patch_data["advance_payments"][0]["amount"] = "123.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("123.00")


async def test_validate_invoice_draft_accepts_complete_advance_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_advance_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_accepts_foreign_currency_advance_correction_metadata(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_foreign_currency_advance_correction_metadata_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.advance_amount_before_correction == Decimal("246.00")
    assert draft.advance_currency_exchange_rate_before_correction == Decimal("4.25")


async def test_validate_invoice_draft_accepts_rowless_summary_advance_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_rowless_summary_advance_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("-10.00")
    assert result.computed_preview.vat_total == Decimal("-2.30")
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_accepts_foreign_currency_final_correction_metadata(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_foreign_currency_final_correction_metadata_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.advance_amount_before_correction == Decimal("246.00")
    assert draft.advance_currency_exchange_rate_before_correction == Decimal("4.25")


async def test_validate_invoice_draft_blocks_advance_correction_rate_without_amount(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_correction_patch().model_dump(mode="json")
    patch_data["advance_currency_exchange_rate_before_correction"] = "4.25"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_advance_correction_metadata"
        and error.field == "advance_amount_before_correction"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_foreign_advance_correction_amount_without_rate(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_foreign_currency_advance_correction_metadata_patch().model_dump(
        mode="json"
    )
    patch_data.pop("advance_currency_exchange_rate_before_correction")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "missing_advance_correction_exchange_rate"
        and error.field == "advance_currency_exchange_rate_before_correction"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_accepts_b2c_buyer_without_identifier(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_b2c_no_id_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_blocks_no_id_buyer_with_identifier_value(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_b2c_no_id_patch().model_dump(mode="json")
    patch_data["buyer"]["identifier_value"] = "9876543210"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_buyer_identifier"


async def test_validate_invoice_draft_accepts_third_party_recipient(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_third_party_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_third_party_correspondence_and_contacts(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_third_party_correspondence_contacts_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_requires_third_party_correspondence_pair(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0][
        "correspondence_address_line_1"
    ] = "ul. Korespondencyjna 7"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "third_parties.0.correspondence_country_code" in result.missing_fields


async def test_validate_invoice_draft_accepts_authorized_subject(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_authorized_subject_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_reports_missing_authorized_subject_context(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["authorized_subject"] = {"name": "Tax Representative Sp. z o.o."}
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "authorized_subject.nip" in result.missing_fields
    assert "authorized_subject.country_code" in result.missing_fields
    assert "authorized_subject.address_line_1" in result.missing_fields
    assert "authorized_subject.role" in result.missing_fields


async def test_validate_invoice_draft_requires_authorized_subject_correspondence_address(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_authorized_subject_patch().model_dump(mode="json")
    assert patch_data["authorized_subject"] is not None
    patch_data["authorized_subject"].pop("correspondence_address_line_1")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "authorized_subject.correspondence_address_line_1" in result.missing_fields


async def test_validate_invoice_draft_requires_authorized_subject_correspondence_country(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_authorized_subject_patch().model_dump(mode="json")
    assert patch_data["authorized_subject"] is not None
    patch_data["authorized_subject"].pop("correspondence_country_code")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "authorized_subject.correspondence_country_code" in result.missing_fields


def test_authorized_subject_contacts_reject_fa3_schema_limit() -> None:
    patch_data = complete_authorized_subject_patch().model_dump(mode="json")
    assert patch_data["authorized_subject"] is not None
    patch_data["authorized_subject"]["contacts"] = [
        {"email": f"tax-rep-{index}@example.test"} for index in range(4)
    ]

    with pytest.raises(ValidationError):
        InvoiceDraftPatch.model_validate(patch_data)


async def test_validate_invoice_draft_blocks_too_many_authorized_subject_contacts(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_authorized_subject_patch().model_dump(mode="json")
    assert patch_data["authorized_subject"] is not None
    patch_data["authorized_subject"]["contacts"] = [
        {"email": f"tax-rep-{index}@example.test"} for index in range(3)
    ]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "too_many_authorized_subject_contacts"
    assert result.blocking_errors[0].field == "authorized_subject.contacts"


async def test_validate_invoice_draft_reports_missing_third_party_context(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["third_parties"] = [{"name": "Warehouse Recipient Sp. z o.o."}]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "third_parties.0.identifier_type" in result.missing_fields
    assert "third_parties.0.role" in result.missing_fields


async def test_validate_invoice_draft_blocks_empty_third_party_contact(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["contacts"] = [{}]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "empty_third_party_contact"
    assert result.blocking_errors[0].field == "third_parties.0.contacts.0"


def test_third_party_contacts_reject_fa3_schema_limit() -> None:
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["contacts"] = [
        {"email": f"warehouse-{index}@example.test"} for index in range(4)
    ]

    with pytest.raises(ValidationError):
        InvoiceDraftPatch.model_validate(patch_data)


async def test_validate_invoice_draft_blocks_invalid_third_party_identifier(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_type"] = "None"
    patch_data["third_parties"][0]["identity_country_code"] = "PL"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_identifier"


async def test_validate_invoice_draft_blocks_invalid_third_party_nip(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_value"] = "12345"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_identifier"
    assert result.blocking_errors[0].field == "third_parties.0.identifier_value"


async def test_validate_invoice_draft_blocks_invalid_third_party_eu_vat(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_type"] = "VatUe"
    patch_data["third_parties"][0]["identifier_value"] = "DE1234567890123"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_identifier"
    assert result.blocking_errors[0].field == "third_parties.0.identifier_value"


async def test_validate_invoice_draft_requires_country_for_other_third_party_id(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_type"] = "Other"
    patch_data["third_parties"][0].pop("identity_country_code", None)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "third_parties.0.identity_country_code" in result.missing_fields


async def test_validate_invoice_draft_blocks_invalid_other_third_party_country(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_type"] = "Other"
    patch_data["third_parties"][0]["identity_country_code"] = "XX"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_identifier"
    assert result.blocking_errors[0].field == "third_parties.0.identity_country_code"


async def test_validate_invoice_draft_blocks_too_long_other_third_party_id(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_type"] = "Other"
    patch_data["third_parties"][0]["identifier_value"] = "X" * 51
    patch_data["third_parties"][0]["identity_country_code"] = "PL"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_identifier"
    assert result.blocking_errors[0].field == "third_parties.0.identifier_value"


async def test_validate_invoice_draft_blocks_invalid_internal_third_party_id(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["identifier_type"] = "Internal"
    patch_data["third_parties"][0]["identifier_value"] = "1234567890-JST"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_identifier"
    assert result.blocking_errors[0].field == "third_parties.0.identifier_value"


async def test_validate_invoice_draft_blocks_role_description_without_other_role(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["role_description"] = "Custom logistics role"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_role"


async def test_validate_invoice_draft_blocks_role_together_with_other_role(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["other_role"] = True
    patch_data["third_parties"][0]["role_description"] = "Custom logistics role"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_role"
    assert result.blocking_errors[0].field == "third_parties.0.other_role"


async def test_validate_invoice_draft_blocks_share_percentage_for_non_additional_buyer(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["share_percentage"] = "50.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_third_party_share"
    assert result.blocking_errors[0].field == "third_parties.0.share_percentage"


async def test_validate_invoice_draft_accepts_share_percentage_for_additional_buyer(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_third_party_patch().model_dump(mode="json")
    patch_data["third_parties"][0]["role"] = "additional_buyer"
    patch_data["third_parties"][0]["share_percentage"] = "50.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_requires_public_buyer_marker_third_party_roles(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_buyer_jst_vat_group_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "third_parties.role:jst_recipient" in result.missing_fields
    assert "third_parties.role:vat_group_recipient" in result.missing_fields


async def test_validate_invoice_draft_accepts_public_buyer_marker_third_party_roles(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_buyer_jst_vat_group_with_third_parties_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_text_attachment(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_attachment_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_attachment_table(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_attachment_table_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_reports_missing_attachment_block_context(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["attachment"] = {"data_blocks": [{"header": "Delivery notes"}]}
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "attachment.data_blocks.0.metadata" in result.missing_fields
    assert "attachment.data_blocks.0.paragraphs_or_tables" in result.missing_fields


async def test_validate_invoice_draft_blocks_invalid_attachment_paragraph(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_patch().model_dump(mode="json")
    patch_data["attachment"]["data_blocks"][0]["paragraphs"] = [""]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_attachment_block"


async def test_validate_invoice_draft_blocks_invalid_attachment_table_cell(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_table_patch().model_dump(mode="json")
    patch_data["attachment"]["data_blocks"][0]["tables"][0]["rows"][0][1] = "two"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_attachment_table"


async def test_validate_invoice_draft_blocks_fractional_integer_attachment_table_cell(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_table_patch().model_dump(mode="json")
    patch_data["attachment"]["data_blocks"][0]["tables"][0]["rows"][0][1] = "1.5"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_attachment_table"


async def test_validate_invoice_draft_blocks_ragged_attachment_table_row(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_table_patch().model_dump(mode="json")
    patch_data["attachment"]["data_blocks"][0]["tables"][0]["rows"][0] = ["Box A", "2"]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_attachment_table"


async def test_validate_invoice_draft_blocks_blank_numeric_attachment_table_cell_without_summary(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_table_patch().model_dump(mode="json")
    patch_data["attachment"]["data_blocks"][0]["tables"][0]["rows"][0][2] = "-"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_attachment_table"


async def test_validate_invoice_draft_accepts_blank_numeric_attachment_table_cell_with_summary(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_table_patch().model_dump(mode="json")
    table = patch_data["attachment"]["data_blocks"][0]["tables"][0]
    table["rows"][0][2] = "-"
    table["summary"] = ["-", "3", "50.00"]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.blocking_errors == []


async def test_validate_invoice_draft_reports_missing_attachment_table_columns(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_attachment_table_patch().model_dump(mode="json")
    patch_data["attachment"]["data_blocks"][0]["tables"][0]["column_types"] = []
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "attachment.data_blocks.0.tables.0.column_types" in result.missing_fields


async def test_validate_invoice_draft_reports_missing_advance_payment(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch = complete_standard_patch()
    patch.invoice_type = "advance"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=patch),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "advance_payments" in result.missing_fields


async def test_validate_invoice_draft_blocks_mismatched_advance_payment_total(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["advance_payments"][0]["amount"] = "100.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "advance_payment_total_mismatch"


async def test_validate_invoice_draft_accepts_advance_order_total_override(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_advance_order_total_override_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("246.00")
    stored = store.require_invoice_draft(started.draft_id)
    assert stored.advance_order_total == Decimal("1000.00")


async def test_validate_invoice_draft_blocks_nonpositive_advance_order_total(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_advance_patch().model_dump(mode="json")
    patch_data["advance_order_total"] = "0.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].code == "invalid_advance_order_total"
    assert result.blocking_errors[0].field == "advance_order_total"


async def test_validate_invoice_draft_blocks_advance_order_total_outside_order_invoices(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["advance_order_total"] = "1000.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].code == "invalid_advance_order_total"
    assert result.blocking_errors[0].field == "advance_order_total"


async def test_validate_invoice_draft_blocks_advance_order_total_on_rowless_advance_correction(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_rowless_summary_advance_correction_patch().model_dump(mode="json")
    patch_data["advance_order_total"] = "1000.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors[0].code == "invalid_advance_order_total"
    assert result.blocking_errors[0].field == "advance_order_total"
    assert "requires advance order rows" in result.blocking_errors[0].message


async def test_validate_invoice_draft_accepts_complete_foreign_currency_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_foreign_currency_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_complete_party_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_party_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []


async def test_validate_invoice_draft_accepts_correction_metadata(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_correction_metadata_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert draft.corrected_invoice_period == "2026-05"
    assert draft.corrected_invoice_number_override == "FV/CORRECTED/2026/05"


async def test_validate_invoice_draft_preserves_corrected_party_gln(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_party_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )
    draft = store.require_invoice_draft(started.draft_id)

    assert result.ready_for_prepare is True
    assert draft.corrected_seller is not None
    assert draft.corrected_seller.gln == "5901234123459"
    assert draft.corrected_buyers[0].gln == "5901234123460"


async def test_validate_invoice_draft_requires_corrected_buyer_address_for_gln(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_party_correction_patch().model_dump(mode="json")
    patch_data["corrected_buyers"][0].pop("address_country_code", None)
    patch_data["corrected_buyers"][0].pop("address_line_1", None)
    patch_data["corrected_buyers"][0]["gln"] = "5901234123460"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "corrected_buyers.0.address_line_1" in result.missing_fields


async def test_validate_invoice_draft_reports_missing_corrected_party_context(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["corrected_seller"] = {"name": "Old Seller Sp. z o.o."}
    patch_data["corrected_buyers"] = [{"name": "Old Buyer Sp. z o.o."}]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "corrected_seller.nip" in result.missing_fields
    assert "corrected_seller.country_code" in result.missing_fields
    assert "corrected_seller.address_line_1" in result.missing_fields
    assert "corrected_buyers.0.identifier_type" in result.missing_fields


async def test_validate_invoice_draft_blocks_corrected_party_data_on_standard_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["corrected_seller"] = {
        "name": "Old Seller Sp. z o.o.",
        "nip": "1234567890",
        "country_code": "PL",
        "address_line_1": "ul. Stara 1",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_corrected_party"


async def test_validate_invoice_draft_blocks_correction_metadata_on_standard_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["corrected_invoice_period"] = "2026-05"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert any(
        error.code == "invalid_correction_metadata"
        and error.field == "corrected_invoice_period"
        for error in result.blocking_errors
    )


async def test_validate_invoice_draft_blocks_party_tax_id_correction_ambiguity(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_party_correction_patch().model_dump(mode="json")
    patch_data["corrected_seller"]["nip"] = "1111111111"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "unsupported_corrected_party_tax_id_change"


async def test_validate_invoice_draft_blocks_corrected_buyer_tax_id_change_with_linkage(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_party_correction_patch().model_dump(mode="json")
    patch_data["buyer"]["identifier_value"] = "2222222222"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "unsupported_corrected_party_tax_id_change"


async def test_validate_invoice_draft_blocks_unlinked_corrected_buyer_data(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_party_correction_patch().model_dump(mode="json")
    patch_data["buyer"].pop("buyer_id")
    patch_data["corrected_buyers"][0].pop("buyer_id")
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "missing_corrected_buyer_linkage"
    assert result.blocking_errors[0].field == "corrected_buyers.0.buyer_id"


async def test_validate_invoice_draft_accepts_tax_id_zero_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_tax_id_zero_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-123.00")


async def test_validate_invoice_draft_accepts_tax_id_zero_correction_settlement(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_tax_id_zero_correction_patch().model_dump(mode="json")
    patch_data["settlement"] = {
        "charges": [{"amount": "10.00", "reason": "Administrative fee"}],
        "deductions": [{"amount": "5.00", "reason": "Offset against prior credit"}],
        "amount_to_settle": "118.00",
    }
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-123.00")


async def test_validate_invoice_draft_accepts_foreign_currency_tax_id_zero_correction(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_foreign_currency_tax_id_zero_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-123.00")


async def test_validate_invoice_draft_blocks_tax_id_zero_correction_without_zero_after_row(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_tax_id_zero_correction_patch().model_dump(mode="json")
    patch_data["lines"][1]["unit_net_price"] = "10.00"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_tax_id_zero_correction"


async def test_validate_invoice_draft_accepts_complete_final_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_final_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_accepts_complete_pln_final_settlement_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_final_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("246.00")


async def test_validate_invoice_draft_accepts_complete_foreign_currency_final_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_foreign_currency_final_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.currency == "EUR"
    assert result.computed_preview.gross_total == Decimal("246.00")


async def test_validate_invoice_draft_reports_missing_final_advance_reference(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch = complete_standard_patch()
    patch.invoice_type = "final"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=patch),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "advance_invoice_references" in result.missing_fields


async def test_validate_invoice_draft_blocks_invalid_final_advance_reference(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_final_patch().model_dump(mode="json")
    patch_data["advance_invoice_references"][0]["ksef_id"] = "20260606-1234567890-ABCDEF"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_advance_invoice_reference"


async def test_validate_invoice_draft_accepts_complete_pln_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=complete_correction_patch()),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_accepts_rowless_summary_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_rowless_summary_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("-10.00")
    assert result.computed_preview.vat_total == Decimal("-2.30")
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_accepts_rowless_summary_final_correction_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=complete_rowless_summary_final_correction_patch(),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.missing_fields == []
    assert result.blocking_errors == []
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("-10.00")
    assert result.computed_preview.vat_total == Decimal("-2.30")
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_uses_before_correction_rows_for_correction_totals(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["lines"] = [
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
    ]
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is True
    assert result.computed_preview is not None
    assert result.computed_preview.net_total == Decimal("-10.00")
    assert result.computed_preview.vat_total == Decimal("-2.30")
    assert result.computed_preview.gross_total == Decimal("-12.30")


async def test_validate_invoice_draft_blocks_before_correction_rows_on_standard_invoice(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_standard_patch().model_dump(mode="json")
    patch_data["lines"][0]["before_correction"] = True
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_correction_line"


async def test_validate_invoice_draft_reports_missing_correction_context(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch = complete_standard_patch()
    patch.invoice_type = "correction"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(draft_id=started.draft_id, patch=patch),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert "correction_reason" in result.missing_fields
    assert "corrected_invoice_references" in result.missing_fields


async def test_validate_invoice_draft_blocks_invalid_corrected_invoice_reference(
    tmp_path: Path,
) -> None:
    store = storage(tmp_path)
    started = await ksef_start_invoice_draft(input=DraftStartInput(), storage=store)
    patch_data = complete_correction_patch().model_dump(mode="json")
    patch_data["corrected_invoice_references"][0]["ksef_id"] = "20260606-1234567890-ABCDEF"
    await ksef_update_invoice_draft(
        input=DraftUpdateInput(
            draft_id=started.draft_id,
            patch=InvoiceDraftPatch.model_validate(patch_data),
        ),
        storage=store,
    )

    result = await ksef_validate_invoice_draft(
        input=DraftValidateInput(draft_id=started.draft_id),
        storage=store,
    )

    assert result.ready_for_prepare is False
    assert result.blocking_errors
    assert result.blocking_errors[0].code == "invalid_corrected_invoice_reference"
