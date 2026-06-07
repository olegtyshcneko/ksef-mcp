from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Any, cast
from xml.sax.saxutils import escape

import httpx
from lxml import etree
from pydantic import BaseModel, Field, ValidationError

from ksef_mcp.config import Settings
from ksef_mcp.identifiers import normalize_nip
from ksef_mcp.storage import Storage
from ksef_mcp.tools.validate import is_valid_nip

MF_VAT_SOURCE = "MF_VAT_WHITELIST"
MF_VAT_CACHE_NAMESPACE = "mf_vat_whitelist"
EU_VIES_SOURCE = "EU_VIES"
KRS_SOURCE = "KRS_OPEN_API"
GUS_BIR_SOURCE = "GUS_BIR_REGON"
GUS_BIR_CACHE_NAMESPACE = "gus_bir_regon"
GUS_BIR_SOAP_NAMESPACE = "http://CIS/BIR/PUBL/2014/07"
GUS_BIR_DATA_NAMESPACE = "http://CIS/BIR/PUBL/2014/07/DataContract"
GUS_BIR_ACTION_PREFIX = f"{GUS_BIR_SOAP_NAMESPACE}/IUslugaBIRzewnPubl"
VIES_RETRYABLE_ERRORS = {
    "GLOBAL_MAX_CONCURRENT_REQ",
    "MS_MAX_CONCURRENT_REQ",
    "SERVICE_UNAVAILABLE",
    "MS_UNAVAILABLE",
    "TIMEOUT",
}
VIES_SUPPORTED_COUNTRY_CODES = {
    "AT",
    "BE",
    "BG",
    "CY",
    "CZ",
    "DE",
    "DK",
    "EE",
    "EL",
    "ES",
    "FI",
    "FR",
    "HR",
    "HU",
    "IE",
    "IT",
    "LT",
    "LU",
    "LV",
    "MT",
    "NL",
    "PL",
    "PT",
    "RO",
    "SE",
    "SI",
    "SK",
    "XI",
}


class LookupCounterpartyInput(BaseModel):
    identifier_type: str
    identifier_value: str
    country_code: str | None = None
    as_of_date: date | None = None
    bank_account: str | None = None


class CounterpartyCandidate(BaseModel):
    name: str | None = None
    nip: str | None = None
    vat_ue: str | None = None
    country_code: str | None = None
    regon: str | None = None
    krs: str | None = None
    pesel: str | None = None
    status_vat: str | None = None
    valid: bool | None = None
    legal_form: str | None = None
    krs_status: str | None = None
    registration_date: str | None = None
    address: str | None = None
    residence_address: str | None = None
    working_address: str | None = None
    account_numbers: list[str] = Field(default_factory=list)
    has_virtual_accounts: bool | None = None
    source: str = MF_VAT_SOURCE


class CounterpartySource(BaseModel):
    source: str
    source_url: str | None = None
    lookup_key: str
    lookup_value: str
    lookup_date: date
    request_id: str | None = None
    request_date_time: str | None = None


class BankAccountVerification(BaseModel):
    bank_account: str
    account_assigned: str | None = None
    assigned: bool | None = None
    source: str = MF_VAT_SOURCE
    source_url: str | None = None
    request_id: str | None = None
    request_date_time: str | None = None


class EuVatVerification(BaseModel):
    country_code: str
    vat_number: str
    vat_ue: str
    valid: bool
    source: str = EU_VIES_SOURCE
    source_url: str | None = None
    request_identifier: str | None = None
    request_date_time: str | None = None
    name: str | None = None
    address: str | None = None


class LookupCounterpartyOutput(BaseModel):
    ok: bool
    candidates: list[CounterpartyCandidate] = Field(default_factory=list)
    sources: list[CounterpartySource] = Field(default_factory=list)
    confidence: float = 0.0
    requires_user_confirmation: bool = True
    bank_account_verification: BankAccountVerification | None = None
    eu_vat_verification: EuVatVerification | None = None
    error_code: str | None = None
    message: str | None = None


async def ksef_lookup_counterparty(
    *,
    input: LookupCounterpartyInput,
    settings: Settings,
    storage: Storage | None = None,
) -> LookupCounterpartyOutput:
    identifier_type = input.identifier_type.strip().lower()
    if identifier_type in {"vatue", "vat_ue", "eu_vat", "vies"}:
        if input.bank_account is not None:
            return LookupCounterpartyOutput(
                ok=False,
                error_code="vies_bank_account_check_unsupported",
                message="Bank-account verification is only available through Polish MF lookup.",
            )
        return await _lookup_vies(input=input, settings=settings)
    if identifier_type == "krs":
        if input.bank_account is not None:
            return LookupCounterpartyOutput(
                ok=False,
                error_code="krs_bank_account_check_unsupported",
                message="Bank-account verification is only available through Polish MF lookup.",
            )
        return await _lookup_krs(input=input, settings=settings)
    if identifier_type in {
        "gus_regon",
        "gus_nip",
        "gus_krs",
        "regon_gus",
        "nip_gus",
        "krs_gus",
        "bir_regon",
        "bir_nip",
        "bir_krs",
    }:
        if input.bank_account is not None:
            return LookupCounterpartyOutput(
                ok=False,
                error_code="gus_bank_account_check_unsupported",
                message="Bank-account verification is only available through Polish MF lookup.",
            )
        return await _lookup_gus_bir(input=input, settings=settings, storage=storage)

    country_code = (input.country_code or "PL").strip().upper()
    lookup_date = input.as_of_date or date.today()

    if country_code != "PL":
        return _unsupported_identifier_output(
            "Only Polish domestic MF VAT whitelist lookup is implemented in this slice."
        )

    normalized = _normalize_identifier(identifier_type, input.identifier_value)
    if normalized.error_code is not None:
        return LookupCounterpartyOutput(
            ok=False,
            error_code=normalized.error_code,
            message=normalized.message,
        )

    assert normalized.lookup_key is not None
    assert normalized.lookup_value is not None
    normalized_bank_account = _normalize_bank_account(input.bank_account)
    if isinstance(normalized_bank_account, LookupCounterpartyOutput):
        return normalized_bank_account

    path = f"/api/search/{normalized.lookup_key}/{normalized.lookup_value}"
    base_url = settings.mf_vat_api_base_url.rstrip("/")
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        search = await _get_or_fetch_mf_json(
            client=client,
            path=path,
            params={"date": lookup_date.isoformat()},
            storage=storage,
            cache_key=_cache_key(
                base_url=base_url,
                operation="search",
                lookup_key=normalized.lookup_key,
                lookup_value=normalized.lookup_value,
                lookup_date=lookup_date,
                bank_account="",
            ),
            ttl_seconds=settings.mf_vat_cache_ttl_seconds,
        )
        account_check = None
        if normalized_bank_account is not None:
            account_check = await _get_or_fetch_mf_json(
                client=client,
                path=(
                    f"/api/check/{normalized.lookup_key}/{normalized.lookup_value}"
                    f"/bank-account/{normalized_bank_account}"
                ),
                params={"date": lookup_date.isoformat()},
                storage=storage,
                cache_key=_cache_key(
                    base_url=base_url,
                    operation="bank_account_check",
                    lookup_key=normalized.lookup_key,
                    lookup_value=normalized.lookup_value,
                    lookup_date=lookup_date,
                    bank_account=normalized_bank_account,
                ),
                ttl_seconds=settings.mf_vat_cache_ttl_seconds,
            )

    if search.status_code != 200:
        return _http_error_output(search)
    if account_check is not None and account_check.status_code != 200:
        return _http_error_output(
            account_check,
            error_code="mf_vat_bank_account_check_failed",
        )

    result = search.payload.get("result")
    result_data = result if isinstance(result, dict) else {}
    sources = [
        CounterpartySource(
            source=MF_VAT_SOURCE,
            source_url=search.source_url,
            lookup_key=normalized.lookup_key,
            lookup_value=normalized.lookup_value,
            lookup_date=lookup_date,
            request_id=_optional_str(result_data.get("requestId")),
            request_date_time=_optional_str(result_data.get("requestDateTime")),
        )
    ]
    bank_account_verification = None
    if account_check is not None:
        assert normalized_bank_account is not None
        bank_account_verification = _bank_account_verification_from_payload(
            account_check,
            bank_account=normalized_bank_account,
        )
        sources.append(
            CounterpartySource(
                source=MF_VAT_SOURCE,
                source_url=account_check.source_url,
                lookup_key="bank_account",
                lookup_value=normalized_bank_account,
                lookup_date=lookup_date,
                request_id=bank_account_verification.request_id,
                request_date_time=bank_account_verification.request_date_time,
            )
        )

    subject = result_data.get("subject")
    if not isinstance(subject, dict):
        return LookupCounterpartyOutput(
            ok=True,
            candidates=[],
            sources=sources,
            confidence=0.0,
            requires_user_confirmation=True,
            bank_account_verification=bank_account_verification,
            error_code="counterparty_not_found",
            message="MF VAT whitelist returned no subject for this identifier/date.",
        )

    return LookupCounterpartyOutput(
        ok=True,
        candidates=[_candidate_from_subject(subject)],
        sources=sources,
        confidence=0.95,
        requires_user_confirmation=True,
        bank_account_verification=bank_account_verification,
    )


class _NormalizedViesIdentifier(BaseModel):
    country_code: str | None = None
    vat_number: str | None = None
    vat_ue: str | None = None
    error_code: str | None = None
    message: str | None = None


class _ViesHttpResult(BaseModel):
    status_code: int
    payload: dict[str, Any]
    source_url: str
    text: str = ""


class _NormalizedKrsIdentifier(BaseModel):
    krs: str | None = None
    error_code: str | None = None
    message: str | None = None


class _KrsHttpResult(BaseModel):
    status_code: int
    payload: dict[str, Any]
    source_url: str
    text: str = ""


class _NormalizedGusIdentifier(BaseModel):
    lookup_key: str | None = None
    lookup_value: str | None = None
    xml_field: str | None = None
    error_code: str | None = None
    message: str | None = None


class _GusSearchResult(BaseModel):
    records: list[dict[str, str]]
    source_url: str


async def _lookup_vies(
    *,
    input: LookupCounterpartyInput,
    settings: Settings,
) -> LookupCounterpartyOutput:
    normalized = _normalize_vies_identifier(
        country_code=input.country_code,
        identifier_value=input.identifier_value,
    )
    if normalized.error_code is not None:
        return LookupCounterpartyOutput(
            ok=False,
            error_code=normalized.error_code,
            message=normalized.message,
        )

    assert normalized.country_code is not None
    assert normalized.vat_number is not None
    assert normalized.vat_ue is not None

    request_payload: dict[str, str] = {
        "countryCode": normalized.country_code,
        "vatNumber": normalized.vat_number,
    }
    requester = _vies_requester_payload(settings)
    request_payload.update(requester)

    base_url = settings.vies_api_base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{base_url}/check-vat-number", json=request_payload)

    try:
        payload = response.json()
    except ValueError:
        payload = {}
    result = _ViesHttpResult(
        status_code=response.status_code,
        payload=payload if isinstance(payload, dict) else {},
        source_url=str(response.request.url),
        text=response.text,
    )
    errors = _vies_payload_errors(result.payload)
    if result.status_code != 200 or errors:
        return _vies_error_output(result, errors=errors)

    return _vies_success_output(
        result,
        normalized=normalized,
        lookup_date=input.as_of_date or date.today(),
    )


async def _lookup_krs(
    *,
    input: LookupCounterpartyInput,
    settings: Settings,
) -> LookupCounterpartyOutput:
    normalized = _normalize_krs_identifier(input.identifier_value)
    if normalized.error_code is not None:
        return LookupCounterpartyOutput(
            ok=False,
            error_code=normalized.error_code,
            message=normalized.message,
        )

    assert normalized.krs is not None
    base_url = settings.krs_api_base_url.rstrip("/")
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        response = await client.get(
            f"/api/krs/OdpisAktualny/{normalized.krs}",
            params={"rejestr": settings.krs_register, "format": "json"},
        )

    try:
        payload = response.json()
    except ValueError:
        payload = {}
    result = _KrsHttpResult(
        status_code=response.status_code,
        payload=payload if isinstance(payload, dict) else {},
        source_url=str(response.request.url),
        text=response.text,
    )
    if result.status_code in {400, 404}:
        return LookupCounterpartyOutput(
            ok=True,
            candidates=[],
            sources=[
                CounterpartySource(
                    source=KRS_SOURCE,
                    source_url=result.source_url,
                    lookup_key="krs",
                    lookup_value=normalized.krs,
                    lookup_date=input.as_of_date or date.today(),
                )
            ],
            confidence=0.0,
            requires_user_confirmation=True,
            error_code="krs_not_found",
            message="KRS Open API returned no active subject for this KRS number.",
        )
    if result.status_code != 200:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="krs_lookup_failed",
            message=f"KRS Open API lookup failed with HTTP {result.status_code}: {result.text}",
        )

    return _krs_success_output(
        result,
        krs=normalized.krs,
        lookup_date=input.as_of_date or date.today(),
    )


async def _lookup_gus_bir(
    *,
    input: LookupCounterpartyInput,
    settings: Settings,
    storage: Storage | None,
) -> LookupCounterpartyOutput:
    normalized = _normalize_gus_identifier(input.identifier_type, input.identifier_value)
    if normalized.error_code is not None:
        return LookupCounterpartyOutput(
            ok=False,
            error_code=normalized.error_code,
            message=normalized.message,
        )
    if not settings.gus_regon_api_key:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="gus_bir_api_key_missing",
            message="GUS REGON/BIR lookup requires GUS_REGON_API_KEY.",
        )

    assert normalized.lookup_key is not None
    assert normalized.lookup_value is not None
    assert normalized.xml_field is not None
    lookup_date = input.as_of_date or date.today()
    service_url = settings.gus_regon_service_url.rstrip("/")
    cache_key = _gus_cache_key(
        service_url=service_url,
        lookup_key=normalized.lookup_key,
        lookup_value=normalized.lookup_value,
    )
    cached = _cached_gus_result(
        storage=storage,
        cache_key=cache_key,
        ttl_seconds=settings.gus_regon_cache_ttl_seconds,
    )
    if cached is not None:
        return _gus_success_output(
            cached,
            normalized=normalized,
            lookup_date=lookup_date,
        )

    try:
        result = await _fetch_gus_bir_search(
            api_key=settings.gus_regon_api_key,
            service_url=service_url,
            xml_field=normalized.xml_field,
            lookup_value=normalized.lookup_value,
        )
    except httpx.HTTPError as exc:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="gus_bir_lookup_failed",
            message=f"GUS REGON/BIR lookup failed: {exc}",
        )

    if isinstance(result, LookupCounterpartyOutput):
        return result
    if storage is not None and settings.gus_regon_cache_ttl_seconds > 0:
        storage.upsert_external_lookup_cache(
            namespace=GUS_BIR_CACHE_NAMESPACE,
            cache_key=cache_key,
            payload=result.model_dump(mode="json"),
        )
    return _gus_success_output(
        result,
        normalized=normalized,
        lookup_date=lookup_date,
    )


class _MfHttpResult(BaseModel):
    status_code: int
    payload: dict[str, Any]
    source_url: str
    text: str = ""


async def _get_or_fetch_mf_json(
    *,
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, str],
    storage: Storage | None,
    cache_key: str,
    ttl_seconds: int,
) -> _MfHttpResult:
    if storage is not None and ttl_seconds > 0:
        cached = storage.get_external_lookup_cache(
            namespace=MF_VAT_CACHE_NAMESPACE,
            cache_key=cache_key,
        )
        if cached is not None and _cache_is_fresh(cached.updated_at, ttl_seconds):
            payload = cached.payload
            data = payload.get("payload")
            return _MfHttpResult(
                status_code=_cached_status_code(payload.get("status_code")),
                payload=data if isinstance(data, dict) else {},
                source_url=str(payload.get("source_url", "")),
                text=str(payload.get("text", "")),
            )

    response = await client.get(path, params=params)
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    result = _MfHttpResult(
        status_code=response.status_code,
        payload=payload if isinstance(payload, dict) else {},
        source_url=str(response.request.url),
        text=response.text,
    )
    if storage is not None and ttl_seconds > 0 and result.status_code == 200:
        storage.upsert_external_lookup_cache(
            namespace=MF_VAT_CACHE_NAMESPACE,
            cache_key=cache_key,
            payload=result.model_dump(mode="json"),
        )
    return result


async def _fetch_gus_bir_search(
    *,
    api_key: str,
    service_url: str,
    xml_field: str,
    lookup_value: str,
) -> _GusSearchResult | LookupCounterpartyOutput:
    async with httpx.AsyncClient(timeout=10.0) as client:
        login_response = await _post_gus_soap(
            client=client,
            service_url=service_url,
            operation="Zaloguj",
            body=(
                "<tem:Zaloguj>"
                f"<tem:pKluczUzytkownika>{escape(api_key)}</tem:pKluczUzytkownika>"
                "</tem:Zaloguj>"
            ),
        )
        if login_response.status_code != 200:
            return LookupCounterpartyOutput(
                ok=False,
                error_code="gus_bir_auth_failed",
                message=(
                    "GUS REGON/BIR login failed with HTTP "
                    f"{login_response.status_code}: {login_response.text}"
                ),
            )
        sid = _extract_soap_text(login_response.text, "ZalogujResult")
        if not sid:
            return LookupCounterpartyOutput(
                ok=False,
                error_code="gus_bir_auth_failed",
                message="GUS REGON/BIR login did not return a session id.",
            )

        try:
            search_response = await _post_gus_soap(
                client=client,
                service_url=service_url,
                operation="DaneSzukajPodmioty",
                body=(
                    "<tem:DaneSzukajPodmioty>"
                    "<tem:pParametryWyszukiwania>"
                    f"<dat:{xml_field}>{escape(lookup_value)}</dat:{xml_field}>"
                    "</tem:pParametryWyszukiwania>"
                    "</tem:DaneSzukajPodmioty>"
                ),
                sid=sid,
            )
        finally:
            await _logout_gus_bir(client=client, service_url=service_url, sid=sid)

    if search_response.status_code != 200:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="gus_bir_lookup_failed",
            message=(
                "GUS REGON/BIR search failed with HTTP "
                f"{search_response.status_code}: {search_response.text}"
            ),
        )

    result_xml = _extract_soap_text(search_response.text, "DaneSzukajPodmiotyResult")
    if result_xml is None:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="gus_bir_parse_failed",
            message="GUS REGON/BIR response did not contain DaneSzukajPodmiotyResult.",
        )
    records = _parse_gus_search_records(result_xml)
    if isinstance(records, LookupCounterpartyOutput):
        return records
    return _GusSearchResult(records=records, source_url=str(search_response.request.url))


async def _post_gus_soap(
    *,
    client: httpx.AsyncClient,
    service_url: str,
    operation: str,
    body: str,
    sid: str | None = None,
) -> httpx.Response:
    action = f"{GUS_BIR_ACTION_PREFIX}/{operation}"
    headers = {
        "Content-Type": f'application/soap+xml; charset=utf-8; action="{action}"',
    }
    if sid is not None:
        headers["sid"] = sid
    return await client.post(
        service_url,
        content=_gus_envelope(body).encode("utf-8"),
        headers=headers,
    )


async def _logout_gus_bir(
    *,
    client: httpx.AsyncClient,
    service_url: str,
    sid: str,
) -> None:
    try:
        await _post_gus_soap(
            client=client,
            service_url=service_url,
            operation="Wyloguj",
            body=(
                "<tem:Wyloguj>"
                f"<tem:pIdentyfikatorSesji>{escape(sid)}</tem:pIdentyfikatorSesji>"
                "</tem:Wyloguj>"
            ),
            sid=sid,
        )
    except httpx.HTTPError:
        return


def _gus_envelope(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        f'xmlns:tem="{GUS_BIR_SOAP_NAMESPACE}" '
        f'xmlns:dat="{GUS_BIR_DATA_NAMESPACE}">'
        f"<s:Body>{body}</s:Body>"
        "</s:Envelope>"
    )


def _extract_soap_text(xml: str, element_name: str) -> str | None:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        document = etree.fromstring(xml.encode("utf-8"), parser)
    except etree.XMLSyntaxError:
        return None
    values = cast(list[Any], document.xpath(f"//*[local-name()='{element_name}']/text()"))
    if not values:
        return None
    return str(values[0])


def _parse_gus_search_records(result_xml: str) -> list[dict[str, str]] | LookupCounterpartyOutput:
    if not result_xml.strip():
        return []
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        document = etree.fromstring(result_xml.encode("utf-8"), parser)
    except etree.XMLSyntaxError as exc:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="gus_bir_parse_failed",
            message=f"GUS REGON/BIR result XML could not be parsed: {exc}",
        )

    records: list[dict[str, str]] = []
    data_nodes = cast(list[etree._Element], document.xpath("//*[local-name()='dane']"))
    for node in data_nodes:
        record: dict[str, str] = {}
        for child in node:
            if not isinstance(child.tag, str):
                continue
            text = (child.text or "").strip()
            if text:
                record[_xml_local_name(child.tag)] = text
        error_code = record.get("ErrorCode")
        if error_code == "4":
            continue
        if error_code:
            message = (
                record.get("ErrorMessage")
                or record.get("ErrorMessageBrakDanych")
                or record.get("ErrorMessagePl")
                or "Unknown GUS REGON/BIR error."
            )
            return LookupCounterpartyOutput(
                ok=False,
                error_code="gus_bir_lookup_failed",
                message=f"GUS REGON/BIR returned error {error_code}: {message}",
            )
        if record:
            records.append(record)
    return records


def _cached_gus_result(
    *,
    storage: Storage | None,
    cache_key: str,
    ttl_seconds: int,
) -> _GusSearchResult | None:
    if storage is None or ttl_seconds <= 0:
        return None
    cached = storage.get_external_lookup_cache(
        namespace=GUS_BIR_CACHE_NAMESPACE,
        cache_key=cache_key,
    )
    if cached is None or not _cache_is_fresh(cached.updated_at, ttl_seconds):
        return None
    try:
        return _GusSearchResult.model_validate(cached.payload)
    except ValidationError:
        return None


def _gus_cache_key(
    *,
    service_url: str,
    lookup_key: str,
    lookup_value: str,
) -> str:
    raw = json.dumps(
        {
            "source": GUS_BIR_SOURCE,
            "service_url": service_url,
            "lookup_key": lookup_key,
            "lookup_value": lookup_value,
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _bank_account_verification_from_payload(
    result: _MfHttpResult,
    *,
    bank_account: str,
) -> BankAccountVerification:
    payload = result.payload.get("result")
    result_data = payload if isinstance(payload, dict) else {}
    account_assigned = _optional_str(result_data.get("accountAssigned"))
    return BankAccountVerification(
        bank_account=bank_account,
        account_assigned=account_assigned,
        assigned=_account_assigned_bool(account_assigned),
        source=MF_VAT_SOURCE,
        source_url=result.source_url,
        request_id=_optional_str(result_data.get("requestId")),
        request_date_time=_optional_str(result_data.get("requestDateTime")),
    )


class _NormalizedIdentifier(BaseModel):
    lookup_key: str | None = None
    lookup_value: str | None = None
    error_code: str | None = None
    message: str | None = None


def _normalize_identifier(identifier_type: str, identifier_value: str) -> _NormalizedIdentifier:
    if identifier_type == "nip":
        nip = normalize_nip(identifier_value)
        if not is_valid_nip(nip):
            return _NormalizedIdentifier(
                error_code="invalid_nip",
                message="NIP must have 10 digits and a valid checksum.",
            )
        return _NormalizedIdentifier(lookup_key="nip", lookup_value=nip)

    if identifier_type == "regon":
        regon = "".join(char for char in identifier_value if char.isdigit())
        if len(regon) not in {9, 14}:
            return _NormalizedIdentifier(
                error_code="invalid_regon",
                message="REGON must have 9 or 14 digits.",
            )
        return _NormalizedIdentifier(lookup_key="regon", lookup_value=regon)

    return _NormalizedIdentifier(
        error_code="counterparty_lookup_unsupported_identifier",
        message=(
            "Only NIP/REGON lookup through the MF VAT whitelist and VatUe lookup through "
            "EU VIES are implemented."
        ),
    )


def _normalize_krs_identifier(identifier_value: str) -> _NormalizedKrsIdentifier:
    digits = "".join(char for char in identifier_value if char.isdigit())
    if not 1 <= len(digits) <= 10:
        return _NormalizedKrsIdentifier(
            error_code="invalid_krs",
            message="KRS number must contain 1-10 digits.",
        )
    return _NormalizedKrsIdentifier(krs=digits.zfill(10))


def _normalize_gus_identifier(
    identifier_type: str,
    identifier_value: str,
) -> _NormalizedGusIdentifier:
    identifier = identifier_type.strip().lower()
    if identifier in {"gus_nip", "nip_gus", "bir_nip"}:
        nip = normalize_nip(identifier_value)
        if not is_valid_nip(nip):
            return _NormalizedGusIdentifier(
                error_code="invalid_nip",
                message="NIP must have 10 digits and a valid checksum.",
            )
        return _NormalizedGusIdentifier(lookup_key="nip", lookup_value=nip, xml_field="Nip")

    if identifier in {"gus_regon", "regon_gus", "bir_regon"}:
        regon = "".join(char for char in identifier_value if char.isdigit())
        if len(regon) not in {9, 14}:
            return _NormalizedGusIdentifier(
                error_code="invalid_regon",
                message="REGON must have 9 or 14 digits.",
            )
        return _NormalizedGusIdentifier(
            lookup_key="regon",
            lookup_value=regon,
            xml_field="Regon",
        )

    if identifier in {"gus_krs", "krs_gus", "bir_krs"}:
        normalized = _normalize_krs_identifier(identifier_value)
        if normalized.error_code is not None:
            return _NormalizedGusIdentifier(
                error_code=normalized.error_code,
                message=normalized.message,
            )
        assert normalized.krs is not None
        return _NormalizedGusIdentifier(
            lookup_key="krs",
            lookup_value=normalized.krs,
            xml_field="Krs",
        )

    return _NormalizedGusIdentifier(
        error_code="counterparty_lookup_unsupported_identifier",
        message="Only GUS_NIP, GUS_REGON, and GUS_KRS are supported by GUS BIR lookup.",
    )


def _normalize_vies_identifier(
    *,
    country_code: str | None,
    identifier_value: str,
) -> _NormalizedViesIdentifier:
    value = _compact_vat_value(identifier_value)
    country = country_code.strip().upper() if country_code is not None else None
    if country is not None and country == "":
        country = None

    if country is None:
        if len(value) < 4:
            return _NormalizedViesIdentifier(
                error_code="invalid_vat_ue",
                message="VatUe lookup requires a country-prefixed value such as IE6388047V.",
            )
        country = value[:2]
        vat_number = value[2:]
    else:
        vat_number = value
        if value.startswith(country) and len(value) > 2:
            vat_number = value[2:]

    if len(country) != 2 or not country.isalpha():
        return _NormalizedViesIdentifier(
            error_code="invalid_vat_ue_country_code",
            message="VIES country code must have two letters.",
        )
    if country == "GB":
        return _NormalizedViesIdentifier(
            error_code="vies_country_not_supported",
            message=(
                "GB VAT numbers are not validated by EU VIES; HMRC VAT validation is outside "
                "this server's current supported lookup surface."
            ),
        )
    if country not in VIES_SUPPORTED_COUNTRY_CODES:
        return _NormalizedViesIdentifier(
            error_code="vies_country_not_supported",
            message=f"{country} is not supported by EU VIES.",
        )
    if not _valid_vies_vat_number(vat_number):
        return _NormalizedViesIdentifier(
            error_code="invalid_vat_ue",
            message=(
                "VIES VAT number must be 2-12 characters using letters, digits, plus, "
                "asterisk, or dot."
            ),
        )

    return _NormalizedViesIdentifier(
        country_code=country,
        vat_number=vat_number,
        vat_ue=f"{country}{vat_number}",
    )


def _compact_vat_value(identifier_value: str) -> str:
    return "".join(
        char
        for char in identifier_value.strip().upper()
        if not char.isspace() and char != "-"
    )


def _valid_vies_vat_number(vat_number: str) -> bool:
    if not 2 <= len(vat_number) <= 12:
        return False
    return all(char.isalnum() or char in "+*." for char in vat_number)


def _vies_requester_payload(settings: Settings) -> dict[str, str]:
    requester_nip = normalize_nip(settings.ksef_nip)
    if not is_valid_nip(requester_nip):
        return {}
    return {
        "requesterMemberStateCode": "PL",
        "requesterNumber": requester_nip,
    }


def _normalize_bank_account(bank_account: str | None) -> str | LookupCounterpartyOutput | None:
    if bank_account is None:
        return None
    value = bank_account.strip().upper()
    if value.startswith("PL"):
        value = value[2:]
    digits = "".join(char for char in value if char.isdigit())
    if len(digits) != 26:
        return LookupCounterpartyOutput(
            ok=False,
            error_code="invalid_bank_account",
            message="Polish bank account must have 26 digits, optionally prefixed with PL.",
        )
    return digits


def _cache_key(
    *,
    base_url: str,
    operation: str,
    lookup_key: str,
    lookup_value: str,
    lookup_date: date,
    bank_account: str,
) -> str:
    raw = json.dumps(
        {
            "source": MF_VAT_SOURCE,
            "base_url": base_url,
            "operation": operation,
            "lookup_key": lookup_key,
            "lookup_value": lookup_value,
            "lookup_date": lookup_date.isoformat(),
            "bank_account": bank_account,
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_is_fresh(updated_at: datetime, ttl_seconds: int) -> bool:
    now = datetime.now(UTC)
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    return (now - updated_at).total_seconds() < ttl_seconds


def _cached_status_code(value: object) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return 200


def _candidate_from_subject(subject: dict[str, Any]) -> CounterpartyCandidate:
    account_numbers = subject.get("accountNumbers")
    return CounterpartyCandidate(
        name=_optional_str(subject.get("name")),
        nip=_optional_str(subject.get("nip")),
        regon=_optional_str(subject.get("regon")),
        krs=_optional_str(subject.get("krs")),
        pesel=_optional_str(subject.get("pesel")),
        status_vat=_optional_str(subject.get("statusVat")),
        residence_address=_optional_str(subject.get("residenceAddress")),
        working_address=_optional_str(subject.get("workingAddress")),
        account_numbers=[
            str(account_number)
            for account_number in account_numbers
            if isinstance(account_number, str)
        ]
        if isinstance(account_numbers, list)
        else [],
        has_virtual_accounts=(
            bool(subject.get("hasVirtualAccounts"))
            if subject.get("hasVirtualAccounts") is not None
            else None
        ),
    )


def _vies_success_output(
    response: _ViesHttpResult,
    *,
    normalized: _NormalizedViesIdentifier,
    lookup_date: date,
) -> LookupCounterpartyOutput:
    assert normalized.country_code is not None
    assert normalized.vat_number is not None
    assert normalized.vat_ue is not None

    valid = bool(response.payload.get("valid"))
    verification = EuVatVerification(
        country_code=_optional_str(response.payload.get("countryCode")) or normalized.country_code,
        vat_number=_optional_str(response.payload.get("vatNumber")) or normalized.vat_number,
        vat_ue=normalized.vat_ue,
        valid=valid,
        source_url=response.source_url,
        request_identifier=_optional_str(response.payload.get("requestIdentifier")),
        request_date_time=_optional_str(response.payload.get("requestDate")),
        name=_optional_str(response.payload.get("name")),
        address=_optional_str(response.payload.get("address")),
    )
    source = CounterpartySource(
        source=EU_VIES_SOURCE,
        source_url=response.source_url,
        lookup_key="vat_ue",
        lookup_value=normalized.vat_ue,
        lookup_date=lookup_date,
        request_id=verification.request_identifier,
        request_date_time=verification.request_date_time,
    )

    if not valid:
        return LookupCounterpartyOutput(
            ok=True,
            candidates=[],
            sources=[source],
            confidence=0.0,
            requires_user_confirmation=True,
            eu_vat_verification=verification,
            error_code="eu_vat_not_valid",
            message="EU VIES reports this VAT identifier as invalid for cross-border EU use.",
        )

    return LookupCounterpartyOutput(
        ok=True,
        candidates=[
            CounterpartyCandidate(
                name=verification.name,
                vat_ue=normalized.vat_ue,
                country_code=normalized.country_code,
                status_vat="valid_eu_vat",
                valid=True,
                address=verification.address,
                source=EU_VIES_SOURCE,
            )
        ],
        sources=[source],
        confidence=0.85,
        requires_user_confirmation=True,
        eu_vat_verification=verification,
    )


def _krs_success_output(
    response: _KrsHttpResult,
    *,
    krs: str,
    lookup_date: date,
) -> LookupCounterpartyOutput:
    odpis = response.payload.get("odpis")
    odpis_data = odpis if isinstance(odpis, dict) else {}
    header = _dict_at(odpis_data, "naglowekA")
    section_1 = _dict_at(odpis_data, "dane", "dzial1")
    subject = _dict_at(section_1, "danePodmiotu")
    identifiers = _dict_at(subject, "identyfikatory")
    address = _dict_at(section_1, "siedzibaIAdres", "adres")

    candidate = CounterpartyCandidate(
        name=_optional_str(subject.get("nazwa")),
        nip=_optional_str(identifiers.get("nip")),
        regon=_optional_str(identifiers.get("regon")),
        krs=_optional_str(header.get("numerKRS")) or krs,
        legal_form=_optional_str(subject.get("formaPrawna")),
        krs_status=_optional_str(header.get("stanPozycji")),
        registration_date=_optional_str(header.get("dataRejestracjiWKRS")),
        address=_format_krs_address(address),
        source=KRS_SOURCE,
    )
    source = CounterpartySource(
        source=KRS_SOURCE,
        source_url=response.source_url,
        lookup_key="krs",
        lookup_value=krs,
        lookup_date=lookup_date,
        request_date_time=_optional_str(header.get("dataCzasOdpisu")),
    )
    return LookupCounterpartyOutput(
        ok=True,
        candidates=[candidate],
        sources=[source],
        confidence=0.9,
        requires_user_confirmation=True,
    )


def _gus_success_output(
    result: _GusSearchResult,
    *,
    normalized: _NormalizedGusIdentifier,
    lookup_date: date,
) -> LookupCounterpartyOutput:
    assert normalized.lookup_key is not None
    assert normalized.lookup_value is not None
    source = CounterpartySource(
        source=GUS_BIR_SOURCE,
        source_url=result.source_url,
        lookup_key=normalized.lookup_key,
        lookup_value=normalized.lookup_value,
        lookup_date=lookup_date,
    )
    candidates = [
        _candidate_from_gus_record(record, normalized=normalized) for record in result.records
    ]
    if not candidates:
        return LookupCounterpartyOutput(
            ok=True,
            candidates=[],
            sources=[source],
            confidence=0.0,
            requires_user_confirmation=True,
            error_code="gus_counterparty_not_found",
            message="GUS REGON/BIR returned no subject for this identifier.",
        )
    return LookupCounterpartyOutput(
        ok=True,
        candidates=candidates,
        sources=[source],
        confidence=0.9,
        requires_user_confirmation=True,
    )


def _candidate_from_gus_record(
    record: dict[str, str],
    *,
    normalized: _NormalizedGusIdentifier,
) -> CounterpartyCandidate:
    assert normalized.lookup_key is not None
    assert normalized.lookup_value is not None
    return CounterpartyCandidate(
        name=_record_value(record, "Nazwa"),
        nip=_record_value(record, "Nip"),
        regon=_record_value(record, "Regon")
        or (normalized.lookup_value if normalized.lookup_key == "regon" else None),
        krs=_record_value(record, "Krs")
        or (normalized.lookup_value if normalized.lookup_key == "krs" else None),
        status_vat=_record_value(record, "StatusNip"),
        legal_form=_record_value(record, "Typ"),
        address=_format_gus_address(record),
        source=GUS_BIR_SOURCE,
    )


def _dict_at(value: dict[str, Any], *keys: str) -> dict[str, Any]:
    current: object = value
    for key in keys:
        if not isinstance(current, dict):
            return {}
        current = current.get(key)
    return current if isinstance(current, dict) else {}


def _format_krs_address(address: dict[str, Any]) -> str | None:
    if not address:
        return None
    street_parts = [
        _optional_str(address.get("ulica")),
        _optional_str(address.get("nrDomu")),
    ]
    street = " ".join(part for part in street_parts if part)
    city_parts = [
        _optional_str(address.get("kodPocztowy")),
        _optional_str(address.get("miejscowosc")) or _optional_str(address.get("poczta")),
    ]
    city = " ".join(part for part in city_parts if part)
    parts = [street, city, _optional_str(address.get("kraj"))]
    formatted = ", ".join(part for part in parts if part)
    return formatted or None


def _format_gus_address(record: dict[str, str]) -> str | None:
    street_parts = [
        _record_value(record, "Ulica"),
        _record_value(record, "NrNieruchomosci"),
    ]
    street = " ".join(part for part in street_parts if part)
    apartment = _record_value(record, "NrLokalu")
    if street and apartment:
        street = f"{street}/{apartment}"
    city_parts = [
        _record_value(record, "KodPocztowy"),
        _record_value(record, "Miejscowosc") or _record_value(record, "MiejscowoscPoczty"),
    ]
    city = " ".join(part for part in city_parts if part)
    parts = [street, city, "POLSKA"]
    formatted = ", ".join(part for part in parts if part)
    return formatted or None


def _http_error_output(
    response: _MfHttpResult,
    *,
    error_code: str = "mf_vat_lookup_failed",
) -> LookupCounterpartyOutput:
    data = response.payload
    code = data.get("code") if isinstance(data, dict) else None
    message = data.get("message") if isinstance(data, dict) else None
    details = f"{code}: {message}" if code or message else response.text
    return LookupCounterpartyOutput(
        ok=False,
        error_code=error_code,
        message=f"MF VAT whitelist lookup failed with HTTP {response.status_code}: {details}",
    )


def _vies_error_output(
    response: _ViesHttpResult,
    *,
    errors: list[str],
) -> LookupCounterpartyOutput:
    error_code = "vies_lookup_failed"
    if "INVALID_INPUT" in errors:
        error_code = "vies_invalid_input"
    elif any(error in VIES_RETRYABLE_ERRORS for error in errors):
        error_code = "vies_retryable_failure"

    details = ", ".join(errors) if errors else response.text
    return LookupCounterpartyOutput(
        ok=False,
        error_code=error_code,
        message=f"EU VIES lookup failed with HTTP {response.status_code}: {details}",
    )


def _vies_payload_errors(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    wrappers = payload.get("errorWrappers")
    if isinstance(wrappers, list):
        for wrapper in wrappers:
            if not isinstance(wrapper, dict):
                continue
            error = wrapper.get("error") or wrapper.get("code") or wrapper.get("message")
            if error is not None:
                errors.append(str(error))
    single_error = payload.get("error")
    if single_error is not None:
        errors.append(str(single_error))
    return errors


def _unsupported_identifier_output(message: str) -> LookupCounterpartyOutput:
    return LookupCounterpartyOutput(
        ok=False,
        error_code="counterparty_lookup_unsupported_identifier",
        message=message,
    )


def _record_value(record: dict[str, str], key: str) -> str | None:
    value = record.get(key)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _optional_str(value: object) -> str | None:
    return str(value) if value is not None else None


def _account_assigned_bool(value: str | None) -> bool | None:
    if value == "TAK":
        return True
    if value == "NIE":
        return False
    return None
