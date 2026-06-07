from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ksef_mcp.config import Settings
from ksef_mcp.draft.completeness import validate_draft
from ksef_mcp.draft.models import (
    BlockingError,
    DraftValidationResult,
    InvoiceDraft,
    InvoiceDraftPatch,
    InvoicePreview,
    Party,
    Payment,
)
from ksef_mcp.storage import Storage
from ksef_mcp.tools.sources import _supported_source_field_path


class DraftStartInput(BaseModel):
    seed: InvoiceDraftPatch | None = None
    source_document_ids: list[str] = Field(default_factory=list)


class DraftStartOutput(BaseModel):
    draft_id: str
    status: str
    missing_fields: list[str]
    suggested_fields: dict[str, bool] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class DraftUpdateInput(BaseModel):
    draft_id: str
    patch: InvoiceDraftPatch
    confirmations: dict[str, bool] = Field(default_factory=dict)


class DraftUpdateOutput(BaseModel):
    draft_id: str
    missing_fields: list[str]
    ambiguities: list[str]
    ready_for_prepare: bool
    computed_preview: InvoicePreview | None = None
    blocking_errors: list[BlockingError] = Field(default_factory=list)


class DraftValidateInput(BaseModel):
    draft_id: str


USER_PATCH_EXCLUDED_FIELDS = {"advisory_fields", "field_provenance"}


@dataclass(frozen=True)
class _SellerProfileDefaults:
    patch: InvoiceDraftPatch | None
    payment_due_days: int | None
    warnings: list[str]


async def ksef_start_invoice_draft(
    *,
    input: DraftStartInput,
    storage: Storage,
    settings: Settings | None = None,
) -> DraftStartOutput:
    draft = InvoiceDraft()
    if input.seed is not None:
        _apply_user_patch(draft, input.seed)
    profile_defaults = _load_seller_profile_defaults(settings)
    if profile_defaults.patch is not None:
        _apply_profile_defaults(draft, profile_defaults.patch)
    if profile_defaults.payment_due_days is not None:
        _apply_profile_payment_due_days(draft, profile_defaults.payment_due_days)
    source_link_warnings = _attach_source_document_links(
        draft,
        input.source_document_ids,
        storage,
    )
    validation = validate_draft(draft)
    draft.status = "ready" if validation.ready_for_prepare else "incomplete"
    storage.save_invoice_draft(draft)
    return DraftStartOutput(
        draft_id=draft.draft_id,
        status=draft.status,
        missing_fields=validation.missing_fields,
        suggested_fields=draft.advisory_fields,
        warnings=profile_defaults.warnings + source_link_warnings,
    )


async def ksef_update_invoice_draft(
    *,
    input: DraftUpdateInput,
    storage: Storage,
) -> DraftUpdateOutput:
    draft = storage.require_invoice_draft(input.draft_id)
    _apply_user_patch(draft, input.patch)
    confirmations = _supported_existing_confirmations(draft, input.confirmations)
    draft.advisory_fields.update(confirmations)
    now = datetime.now(UTC)
    for field_path, confirmed in confirmations.items():
        if confirmed:
            for provenance in draft.field_provenance.get(field_path, []):
                provenance.confirmed_at = now
    validation = validate_draft(draft)
    draft.status = "ready" if validation.ready_for_prepare else "incomplete"
    storage.save_invoice_draft(draft)
    return _update_output(validation)


def _apply_user_patch(draft: InvoiceDraft, patch: InvoiceDraftPatch) -> None:
    for key in patch.model_fields_set:
        if key in USER_PATCH_EXCLUDED_FIELDS:
            continue
        setattr(draft, key, getattr(patch, key))


def _supported_existing_confirmations(
    draft: InvoiceDraft,
    confirmations: dict[str, bool],
) -> dict[str, bool]:
    return {
        field_path: confirmed
        for field_path, confirmed in confirmations.items()
        if field_path in draft.advisory_fields and _supported_source_field_path(field_path)
    }


def _attach_source_document_links(
    draft: InvoiceDraft,
    source_document_ids: list[str],
    storage: Storage,
) -> list[str]:
    warnings: list[str] = []
    seen = set(draft.source_document_ids)
    for source_document_id in source_document_ids:
        source_document_id = source_document_id.strip()
        if not source_document_id:
            continue
        try:
            storage.require_source_document(source_document_id)
        except KeyError:
            warnings.append(f"source_document_not_found:{source_document_id}")
            continue
        if source_document_id in seen:
            continue
        draft.source_document_ids.append(source_document_id)
        seen.add(source_document_id)
    return warnings


async def ksef_validate_invoice_draft(
    *,
    input: DraftValidateInput,
    storage: Storage,
) -> DraftValidationResult:
    draft = storage.require_invoice_draft(input.draft_id)
    return validate_draft(draft)


def _update_output(validation: DraftValidationResult) -> DraftUpdateOutput:
    return DraftUpdateOutput(
        draft_id=validation.draft_id,
        missing_fields=validation.missing_fields,
        ambiguities=validation.ambiguities,
        ready_for_prepare=validation.ready_for_prepare,
        computed_preview=validation.computed_preview,
        blocking_errors=validation.blocking_errors,
    )


def _load_seller_profile_defaults(settings: Settings | None) -> _SellerProfileDefaults:
    if settings is None:
        return _SellerProfileDefaults(patch=None, payment_due_days=None, warnings=[])
    path = settings.seller_profile_path
    if not path.exists():
        return _SellerProfileDefaults(patch=None, payment_due_days=None, warnings=[])
    warnings: list[str] = []
    try:
        data = _read_profile_mapping(path)
    except OSError as exc:
        return _SellerProfileDefaults(
            patch=None,
            payment_due_days=None,
            warnings=[f"seller_profile_unreadable:{exc}"],
        )
    except ValueError as exc:
        return _SellerProfileDefaults(
            patch=None,
            payment_due_days=None,
            warnings=[f"seller_profile_ignored:{exc}"],
        )

    patch_data: dict[str, Any] = {}
    seller_data = _profile_seller_data(data)
    if seller_data and _section_valid("seller", seller_data, warnings):
        patch_data["seller"] = seller_data
    payment_data = _profile_payment_data(data)
    if payment_data and _section_valid("payment", payment_data, warnings):
        patch_data["payment"] = payment_data

    payment_due_days = _profile_payment_due_days(data, warnings)
    patch = InvoiceDraftPatch.model_validate(patch_data) if patch_data else None
    return _SellerProfileDefaults(
        patch=patch,
        payment_due_days=payment_due_days,
        warnings=warnings,
    )


def _section_valid(section: str, data: dict[str, Any], warnings: list[str]) -> bool:
    try:
        InvoiceDraftPatch.model_validate({section: data})
    except ValidationError as exc:
        warnings.append(f"seller_profile_{section}_ignored:{exc.errors()[0]['type']}")
        return False
    return True


def _apply_profile_defaults(draft: InvoiceDraft, patch: InvoiceDraftPatch) -> None:
    if patch.seller is not None:
        if draft.seller is None:
            draft.seller = Party()
        _fill_party_defaults(draft.seller, patch.seller)
    if patch.payment is not None:
        if draft.payment is None:
            draft.payment = Payment()
        _fill_payment_defaults(draft.payment, patch.payment)


def _fill_party_defaults(target: Party, defaults: Party) -> None:
    for field_name in (
        "name",
        "nip",
        "country_code",
        "address_line_1",
        "address_line_2",
        "gln",
        "correspondence_country_code",
        "correspondence_address_line_1",
        "correspondence_address_line_2",
        "correspondence_gln",
        "vat_prefix",
        "eori_number",
        "email",
        "phone",
        "taxpayer_status",
    ):
        if not getattr(target, field_name):
            setattr(target, field_name, getattr(defaults, field_name))


def _fill_payment_defaults(target: Payment, defaults: Payment) -> None:
    if not target.method:
        target.method = defaults.method
    if target.due_date is None:
        target.due_date = defaults.due_date
    if not target.bank_account:
        target.bank_account = defaults.bank_account
    if defaults.split_payment:
        target.split_payment = True


def _apply_profile_payment_due_days(draft: InvoiceDraft, payment_due_days: int) -> None:
    if draft.issue_date is None:
        return
    if draft.payment is None:
        draft.payment = Payment()
    if draft.payment.due_date is None:
        draft.payment.due_date = draft.issue_date + timedelta(days=payment_due_days)


def _read_profile_mapping(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    stripped = text.strip()
    if not stripped:
        return {}
    if stripped.startswith("{"):
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError("profile root must be an object")
        return parsed
    return _parse_simple_yaml_mapping(text)


def _parse_simple_yaml_mapping(text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    current_section: str | None = None
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()
        if ":" not in stripped:
            raise ValueError(f"unsupported seller profile line {line_no}")
        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        value = raw_value.strip()
        if not key:
            raise ValueError(f"empty seller profile key on line {line_no}")
        if not value:
            if indent == 0:
                data[key] = {}
                current_section = key
                continue
            raise ValueError(f"nested seller profile sections are not supported on line {line_no}")
        if indent > 0:
            if current_section is None or not isinstance(data.get(current_section), dict):
                raise ValueError(f"indented seller profile value without section on line {line_no}")
            data[current_section][key] = _parse_profile_scalar(value)
        else:
            data[key] = _parse_profile_scalar(value)
            current_section = None
    return data


def _parse_profile_scalar(value: str) -> str | bool:
    if (
        (value.startswith('"') and value.endswith('"'))
        or (value.startswith("'") and value.endswith("'"))
    ):
        return value[1:-1]
    lowered = value.lower()
    if lowered in {"true", "yes"}:
        return True
    if lowered in {"false", "no"}:
        return False
    return value


def _profile_seller_data(data: dict[str, Any]) -> dict[str, Any]:
    seller = _mapping_section(data, "seller")
    fields = {
        "name": _profile_value(data, seller, "name", "seller_name"),
        "nip": _profile_value(data, seller, "nip", "seller_nip"),
        "country_code": _profile_value(data, seller, "country_code", "seller_country_code"),
        "address_line_1": _profile_value(
            data,
            seller,
            "address_line_1",
            "seller_address_line_1",
        ),
        "address_line_2": _profile_value(
            data,
            seller,
            "address_line_2",
            "seller_address_line_2",
        ),
        "gln": _profile_value(data, seller, "gln", "seller_gln"),
        "correspondence_country_code": _profile_value(
            data,
            seller,
            "correspondence_country_code",
            "seller_correspondence_country_code",
        ),
        "correspondence_address_line_1": _profile_value(
            data,
            seller,
            "correspondence_address_line_1",
            "seller_correspondence_address_line_1",
        ),
        "correspondence_address_line_2": _profile_value(
            data,
            seller,
            "correspondence_address_line_2",
            "seller_correspondence_address_line_2",
        ),
        "correspondence_gln": _profile_value(
            data,
            seller,
            "correspondence_gln",
            "seller_correspondence_gln",
        ),
        "vat_prefix": _profile_value(data, seller, "vat_prefix", "seller_vat_prefix"),
        "eori_number": _profile_value(data, seller, "eori_number", "seller_eori_number"),
        "email": _profile_value(data, seller, "email", "seller_email"),
        "phone": _profile_value(data, seller, "phone", "seller_phone"),
        "taxpayer_status": _profile_value(
            data,
            seller,
            "taxpayer_status",
            "seller_taxpayer_status",
        ),
    }
    return {key: value for key, value in fields.items() if value is not None}


def _profile_payment_data(data: dict[str, Any]) -> dict[str, Any]:
    payment = _mapping_section(data, "payment")
    fields = {
        "method": _profile_value(data, payment, "method", "payment_method"),
        "due_date": _profile_value(data, payment, "due_date", "payment_due_date"),
        "bank_account": _profile_value(data, payment, "bank_account"),
        "split_payment": _profile_value(data, payment, "split_payment"),
    }
    return {key: value for key, value in fields.items() if value is not None}


def _profile_payment_due_days(data: dict[str, Any], warnings: list[str]) -> int | None:
    payment = _mapping_section(data, "payment")
    value = _profile_value(
        data,
        payment,
        "due_days",
        "payment_due_days",
        "default_payment_terms_days",
    )
    if value is None:
        return None
    try:
        days = int(value)
    except (TypeError, ValueError):
        warnings.append("seller_profile_payment_due_days_ignored:invalid_integer")
        return None
    if days < 0:
        warnings.append("seller_profile_payment_due_days_ignored:negative")
        return None
    return days


def _mapping_section(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    if isinstance(value, dict):
        return value
    return {}


def _profile_value(
    data: dict[str, Any],
    section: dict[str, Any],
    *keys: str,
) -> Any | None:
    for key in keys:
        if key in section:
            return section[key]
        if key in data:
            return data[key]
    return None
