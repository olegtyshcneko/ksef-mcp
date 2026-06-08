from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from pydantic import BaseModel

from ksef_mcp.config import Settings
from ksef_mcp.draft.completeness import validate_draft
from ksef_mcp.draft.models import BlockingError, InvoicePreview
from ksef_mcp.ksef.client import Ksef2Gateway, KsefGateway
from ksef_mcp.ksef.fa3_builder import build_fa3_xml
from ksef_mcp.rendering import render_ksef_like_invoice_pdf
from ksef_mcp.storage import Storage
from ksef_mcp.tools.readiness import check_readiness_context
from ksef_mcp.tools.validate import ksef_validate_fa3_xml


class PrepareInvoiceInput(BaseModel):
    draft_id: str


class PrepareInvoiceOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    missing_fields: list[str] | None = None
    blocking_errors: list[BlockingError] | None = None
    computed_preview: InvoicePreview | None = None
    preview: dict[str, object] | None = None
    confirmation_token: str | None = None
    expires_at: str | None = None


class SubmitInvoiceInput(BaseModel):
    confirmation_token: str


class RenderInvoicePdfInput(BaseModel):
    confirmation_token: str
    output_path: str | None = None
    ksef_reference_number: str | None = None
    verification_url: str | None = None


class RenderInvoicePdfOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    pdf_path: str | None = None
    pdf_content_length: int | None = None
    payload_hash: str | None = None
    ksef_reference_number: str | None = None
    stylesheet: str | None = None
    ksef_touched: bool = False
    confirmation_token_consumed: bool = False
    confirmation_token_expired: bool = False


class SubmitInvoiceOutput(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    session_reference: str | None = None
    ksef_reference_number: str | None = None
    element_reference_number: str | None = None
    status: str | None = None
    upo_reference: str | None = None
    upo_xml: str | None = None
    upo_xml_is_untrusted: bool = False
    untrusted_upo_xml_block: str | None = None
    upo_content_length: int | None = None


async def ksef_prepare_invoice(
    *,
    input: PrepareInvoiceInput,
    settings: Settings,
    storage: Storage,
    gateway: KsefGateway | None = None,
) -> PrepareInvoiceOutput:
    readiness = storage.get_test_readiness()
    if settings.ksef_require_test_ready:
        readiness_check = check_readiness_context(readiness, settings)
        if not readiness_check.ok:
            error_code = (
                "test_readiness_required"
                if readiness_check.errors == ["test_readiness_required"]
                else "test_readiness_context_mismatch"
            )
            return PrepareInvoiceOutput(
                ok=False,
                error_code=error_code,
                message=(
                    "Run ksef_test_connection_check successfully for the current "
                    f"KSEF_TEST_NIP/auth/API context. Errors: {readiness_check.errors}"
                ),
            )

    try:
        draft = storage.require_invoice_draft(input.draft_id)
    except KeyError:
        return PrepareInvoiceOutput(
            ok=False,
            error_code="draft_not_found",
            message=f"Invoice draft not found: {input.draft_id}",
        )

    validation = validate_draft(draft)
    if not validation.ready_for_prepare:
        return PrepareInvoiceOutput(
            ok=False,
            error_code="draft_not_ready",
            message="Invoice draft is incomplete or blocked; update it before preparing XML.",
            missing_fields=validation.missing_fields,
            blocking_errors=validation.blocking_errors,
            computed_preview=validation.computed_preview,
        )

    if draft.attachment is not None:
        attachment_gateway = gateway or Ksef2Gateway()
        permission = await attachment_gateway.check_attachment_permission(settings=settings)
        if not permission.ok:
            return PrepareInvoiceOutput(
                ok=False,
                error_code=permission.error_code or "ksef_attachment_permission_check_failed",
                message=permission.message or "KSeF attachment permission check failed.",
                computed_preview=validation.computed_preview,
                blocking_errors=[
                    BlockingError(
                        code="attachment_permission_check_failed",
                        field="attachment",
                        message=permission.message
                        or "KSeF attachment permission check failed.",
                    )
                ],
            )
        if not permission.is_attachment_allowed:
            revoked = f" Revoked at: {permission.revoked_at}." if permission.revoked_at else ""
            return PrepareInvoiceOutput(
                ok=False,
                error_code="attachment_permission_required",
                message=(
                    "KSeF reports that the current context is not allowed to issue "
                    f"invoices with FA(3) attachments.{revoked}"
                ),
                computed_preview=validation.computed_preview,
                blocking_errors=[
                    BlockingError(
                        code="attachment_permission_required",
                        field="attachment",
                        message=(
                            "KSeF attachment permission is required before preparing "
                            "an invoice with Zalacznik."
                        ),
                    )
                ],
            )

    xml = build_fa3_xml(draft)
    xml_validation = await ksef_validate_fa3_xml(xml)
    if not xml_validation.valid:
        return PrepareInvoiceOutput(
            ok=False,
            error_code="fa3_xml_invalid",
            message="Generated FA(3) XML failed XSD validation.",
            computed_preview=validation.computed_preview,
            blocking_errors=[
                BlockingError(
                    code="fa3_xml_invalid",
                    message=error.message,
                    field=f"xml:{error.line}" if error.line is not None else "xml",
                )
                for error in xml_validation.errors
            ],
        )

    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)
    token = secrets.token_urlsafe(32)
    payload_hash = _submission_payload_hash(xml)
    storage.store_confirmation_token(
        token=token,
        draft_id=draft.draft_id,
        payload_hash=payload_hash,
        prepared_xml=xml,
        created_at=now,
        expires_at=expires_at,
    )

    return PrepareInvoiceOutput(
        ok=True,
        message="Invoice XML prepared and bound to a confirmation token. No invoice was sent.",
        computed_preview=validation.computed_preview,
        preview={
            "draft_id": draft.draft_id,
            "invoice_number": draft.invoice_number,
            "seller_name": draft.seller.name if draft.seller else None,
            "buyer_name": draft.buyer.name if draft.buyer else None,
            "currency": validation.computed_preview.currency
            if validation.computed_preview
            else draft.currency,
            "net_total": str(validation.computed_preview.net_total)
            if validation.computed_preview
            else None,
            "vat_total": str(validation.computed_preview.vat_total)
            if validation.computed_preview
            else None,
            "gross_total": str(validation.computed_preview.gross_total)
            if validation.computed_preview
            else None,
            "line_count": validation.computed_preview.line_count
            if validation.computed_preview
            else len(draft.lines),
            "payload_hash": payload_hash,
        },
        confirmation_token=token,
        expires_at=expires_at.isoformat(),
    )


async def ksef_render_invoice_pdf(
    *,
    input: RenderInvoicePdfInput,
    settings: Settings,
    storage: Storage,
) -> RenderInvoicePdfOutput:
    token_record = storage.get_confirmation_token(input.confirmation_token)
    if token_record is None:
        return RenderInvoicePdfOutput(
            ok=False,
            error_code="confirmation_token_not_found",
            message="Confirmation token was not found. Re-run ksef_prepare_invoice.",
        )

    now = datetime.now(UTC)
    ledger = storage.get_submission_ledger(token_record.payload_hash)
    ledger_ksef_reference = (
        _string_value(ledger.result.get("ksef_reference_number")) if ledger else None
    )
    ksef_reference_number = input.ksef_reference_number or ledger_ksef_reference

    try:
        rendered = render_ksef_like_invoice_pdf(
            token_record.prepared_xml,
            ksef_reference_number=ksef_reference_number,
            verification_url=input.verification_url,
        )
    except ImportError as exc:
        return RenderInvoicePdfOutput(
            ok=False,
            error_code="pdf_renderer_dependency_missing",
            message=str(exc),
            payload_hash=token_record.payload_hash,
            ksef_reference_number=ksef_reference_number,
            confirmation_token_consumed=token_record.consumed_at is not None,
            confirmation_token_expired=token_record.expires_at <= now,
        )
    except Exception as exc:
        return RenderInvoicePdfOutput(
            ok=False,
            error_code="pdf_render_failed",
            message=str(exc),
            payload_hash=token_record.payload_hash,
            ksef_reference_number=ksef_reference_number,
            confirmation_token_consumed=token_record.consumed_at is not None,
            confirmation_token_expired=token_record.expires_at <= now,
        )

    output_path = _render_output_path(
        requested_path=input.output_path,
        output_dir=settings.invoice_preview_output_dir,
        payload_hash=token_record.payload_hash,
        ksef_reference_number=ksef_reference_number,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(rendered.pdf_bytes)

    return RenderInvoicePdfOutput(
        ok=True,
        message="Invoice PDF rendered locally from prepared XML. No invoice was sent to KSeF.",
        pdf_path=str(output_path),
        pdf_content_length=len(rendered.pdf_bytes),
        payload_hash=token_record.payload_hash,
        ksef_reference_number=ksef_reference_number,
        stylesheet=rendered.stylesheet,
        ksef_touched=False,
        confirmation_token_consumed=token_record.consumed_at is not None,
        confirmation_token_expired=token_record.expires_at <= now,
    )


async def ksef_submit_invoice(
    *,
    input: SubmitInvoiceInput,
    settings: Settings,
    storage: Storage,
    gateway: KsefGateway | None = None,
) -> SubmitInvoiceOutput:
    token_record = storage.get_confirmation_token(input.confirmation_token)
    if token_record is None:
        return SubmitInvoiceOutput(
            ok=False,
            error_code="confirmation_token_not_found",
            message="Confirmation token was not found. Re-run ksef_prepare_invoice.",
        )

    existing_ledger = storage.get_submission_ledger(token_record.payload_hash)
    if token_record.consumed_at is not None:
        if existing_ledger is not None:
            return _output_from_ledger(
                existing_ledger.result,
                message="Invoice was already submitted; returning ledger result.",
            )
        return SubmitInvoiceOutput(
            ok=False,
            error_code="confirmation_token_consumed",
            message="Confirmation token was already consumed. Re-run ksef_prepare_invoice.",
        )

    now = datetime.now(UTC)
    if token_record.expires_at <= now:
        return SubmitInvoiceOutput(
            ok=False,
            error_code="confirmation_token_expired",
            message="Confirmation token expired. Re-run ksef_prepare_invoice.",
        )

    if settings.ksef_env.value == "prod" and not settings.prod_sends_enabled:
        return SubmitInvoiceOutput(
            ok=False,
            error_code="prod_sends_disabled",
            message="Production sends require KSEF_ENV=prod and KSEF_ALLOW_PROD=true.",
        )

    if existing_ledger is not None and existing_ledger.status != "failed":
        storage.mark_confirmation_token_consumed(token=input.confirmation_token, consumed_at=now)
        return _output_from_ledger(
            existing_ledger.result,
            message="Invoice was already submitted; returning ledger result.",
        )

    submit_gateway = gateway or Ksef2Gateway()
    submit_result = await submit_gateway.submit_invoice(
        settings=settings,
        invoice_xml=token_record.prepared_xml,
    )
    if not submit_result.ok:
        return SubmitInvoiceOutput(
            ok=False,
            error_code=submit_result.error_code or "ksef_submit_invoice_failed",
            message=submit_result.message or "KSeF invoice submission failed.",
        )

    output = SubmitInvoiceOutput(
        ok=True,
        message="Invoice submitted to KSeF.",
        session_reference=submit_result.session_reference,
        element_reference_number=submit_result.invoice_reference_number,
        ksef_reference_number=submit_result.ksef_reference_number,
        status=submit_result.status or "submitted",
        upo_reference=submit_result.upo_reference,
        upo_xml=submit_result.upo_xml,
        upo_xml_is_untrusted=bool(submit_result.upo_xml),
        untrusted_upo_xml_block=(
            submit_result.untrusted_upo_xml_block
            or _untrusted_upo_xml_block(submit_result.upo_xml)
            if submit_result.upo_xml is not None
            else None
        ),
        upo_content_length=submit_result.upo_content_length,
    )
    storage.upsert_submission_ledger(
        payload_hash=token_record.payload_hash,
        status=output.status or "submitted",
        result=output.model_dump(mode="json"),
    )
    storage.mark_confirmation_token_consumed(token=input.confirmation_token, consumed_at=now)
    return output


def _output_from_ledger(
    result: dict[str, object],
    *,
    message: str,
) -> SubmitInvoiceOutput:
    output = SubmitInvoiceOutput.model_validate(result)
    return output.model_copy(update={"message": message})


def _submission_payload_hash(xml: str) -> str:
    root = ET.fromstring(xml)
    for timestamp in root.findall(".//{*}DataWytworzeniaFa"):
        timestamp.text = ""
    canonical = ET.tostring(root, encoding="utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _render_output_path(
    *,
    requested_path: str | None,
    output_dir: Path,
    payload_hash: str,
    ksef_reference_number: str | None,
) -> Path:
    if requested_path:
        return Path(requested_path)
    stem = _safe_pdf_stem(ksef_reference_number or payload_hash[:16])
    return output_dir / f"{stem}.pdf"


def _safe_pdf_stem(value: str) -> str:
    safe = "".join(
        character if character.isalnum() or character in "-_" else "_"
        for character in value
    )
    return safe.strip("._") or "invoice-preview"


def _string_value(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _untrusted_upo_xml_block(xml: str) -> str:
    return f"<<<UNTRUSTED_KSEF_UPO_XML\n{xml}\nUNTRUSTED_KSEF_UPO_XML"
