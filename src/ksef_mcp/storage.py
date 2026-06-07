from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel

from ksef_mcp.draft.models import InvoiceDraft


class TestReadinessState(BaseModel):
    ok: bool
    test_nip: str
    auth_mode: str
    sdk_version: str
    api_version: str | None = None
    warnings: list[str] = []
    ready_at: datetime


class ConfirmationTokenRecord(BaseModel):
    token: str
    draft_id: str
    payload_hash: str
    prepared_xml: str
    created_at: datetime
    expires_at: datetime
    consumed_at: datetime | None = None


class SubmissionLedgerRecord(BaseModel):
    payload_hash: str
    status: str
    result: dict[str, object]
    created_at: datetime
    updated_at: datetime


class ExternalLookupCacheRecord(BaseModel):
    namespace: str
    cache_key: str
    payload: dict[str, object]
    created_at: datetime
    updated_at: datetime


class SourceDocumentRecord(BaseModel):
    source_document_id: str
    title: str
    content: str
    content_type: str
    origin: str | None = None
    metadata: dict[str, object]
    created_at: datetime
    updated_at: datetime


class SourceSearchResult(BaseModel):
    source_document_id: str
    title: str
    snippet: str
    origin: str | None = None
    score: float
    retrieval_mode: str = "fts"


class SourceDocumentEmbeddingRecord(BaseModel):
    source_document_id: str
    provider: str
    model: str
    dimensions: int
    vector: list[float]
    content_hash: str
    created_at: datetime
    updated_at: datetime


class Storage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _migrate(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS test_readiness (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    ok INTEGER NOT NULL,
                    test_nip TEXT NOT NULL,
                    auth_mode TEXT NOT NULL,
                    sdk_version TEXT NOT NULL,
                    api_version TEXT,
                    warnings_json TEXT NOT NULL,
                    ready_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS invoice_drafts (
                    draft_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS confirmation_tokens (
                    token TEXT PRIMARY KEY,
                    draft_id TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    prepared_xml TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS submission_ledger (
                    payload_hash TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS external_lookup_cache (
                    namespace TEXT NOT NULL,
                    cache_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (namespace, cache_key)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS source_documents (
                    source_document_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    origin TEXT,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS source_documents_fts
                USING fts5(
                    source_document_id UNINDEXED,
                    title,
                    content
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS source_document_embeddings (
                    source_document_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    dimensions INTEGER NOT NULL,
                    vector_json TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (source_document_id, provider, model)
                )
                """
            )

    def table_names(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                """
            ).fetchall()
        return {str(row["name"]) for row in rows}

    def get_test_readiness(self) -> TestReadinessState | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT ok, test_nip, auth_mode, sdk_version, api_version, warnings_json, ready_at
                FROM test_readiness
                WHERE id = 1
                """
            ).fetchone()

        if row is None:
            return None

        return TestReadinessState(
            ok=bool(row["ok"]),
            test_nip=str(row["test_nip"]),
            auth_mode=str(row["auth_mode"]),
            sdk_version=str(row["sdk_version"]),
            api_version=row["api_version"],
            warnings=json.loads(str(row["warnings_json"])),
            ready_at=datetime.fromisoformat(str(row["ready_at"])),
        )

    def mark_test_ready(
        self,
        *,
        test_nip: str,
        auth_mode: str,
        sdk_version: str,
        api_version: str | None,
        warnings: list[str],
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO test_readiness (
                    id, ok, test_nip, auth_mode, sdk_version, api_version, warnings_json, ready_at
                )
                VALUES (1, 1, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    ok = excluded.ok,
                    test_nip = excluded.test_nip,
                    auth_mode = excluded.auth_mode,
                    sdk_version = excluded.sdk_version,
                    api_version = excluded.api_version,
                    warnings_json = excluded.warnings_json,
                    ready_at = excluded.ready_at
                """,
                (
                    test_nip,
                    auth_mode,
                    sdk_version,
                    api_version,
                    json.dumps(warnings),
                    now,
                ),
            )

    def save_invoice_draft(self, draft: InvoiceDraft) -> None:
        now = datetime.now(UTC).isoformat()
        existing = self.get_invoice_draft(draft.draft_id)
        created_at = now
        if existing is not None:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT created_at FROM invoice_drafts WHERE draft_id = ?",
                    (draft.draft_id,),
                ).fetchone()
                if row is not None:
                    created_at = str(row["created_at"])

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO invoice_drafts (draft_id, status, data_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(draft_id) DO UPDATE SET
                    status = excluded.status,
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                (
                    draft.draft_id,
                    draft.status,
                    draft.model_dump_json(),
                    created_at,
                    now,
                ),
            )

    def get_invoice_draft(self, draft_id: str) -> InvoiceDraft | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM invoice_drafts WHERE draft_id = ?",
                (draft_id,),
            ).fetchone()
        if row is None:
            return None
        return InvoiceDraft.model_validate_json(str(row["data_json"]))

    def require_invoice_draft(self, draft_id: str) -> InvoiceDraft:
        draft = self.get_invoice_draft(draft_id)
        if draft is None:
            raise KeyError(f"Invoice draft not found: {draft_id}")
        return draft

    def store_confirmation_token(
        self,
        *,
        token: str,
        draft_id: str,
        payload_hash: str,
        prepared_xml: str,
        created_at: datetime,
        expires_at: datetime,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO confirmation_tokens (
                    token, draft_id, payload_hash, prepared_xml, created_at, expires_at, consumed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    token,
                    draft_id,
                    payload_hash,
                    prepared_xml,
                    created_at.isoformat(),
                    expires_at.isoformat(),
                ),
            )

    def get_confirmation_token(self, token: str) -> ConfirmationTokenRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    token, draft_id, payload_hash, prepared_xml,
                    created_at, expires_at, consumed_at
                FROM confirmation_tokens
                WHERE token = ?
                """,
                (token,),
            ).fetchone()
        if row is None:
            return None
        return ConfirmationTokenRecord(
            token=str(row["token"]),
            draft_id=str(row["draft_id"]),
            payload_hash=str(row["payload_hash"]),
            prepared_xml=str(row["prepared_xml"]),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            expires_at=datetime.fromisoformat(str(row["expires_at"])),
            consumed_at=(
                datetime.fromisoformat(str(row["consumed_at"]))
                if row["consumed_at"] is not None
                else None
            ),
        )

    def mark_confirmation_token_consumed(
        self,
        *,
        token: str,
        consumed_at: datetime,
    ) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE confirmation_tokens
                SET consumed_at = ?
                WHERE token = ? AND consumed_at IS NULL
                """,
                (consumed_at.isoformat(), token),
            )
            return cursor.rowcount == 1

    def get_submission_ledger(self, payload_hash: str) -> SubmissionLedgerRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT payload_hash, status, result_json, created_at, updated_at
                FROM submission_ledger
                WHERE payload_hash = ?
                """,
                (payload_hash,),
            ).fetchone()
        if row is None:
            return None
        return SubmissionLedgerRecord(
            payload_hash=str(row["payload_hash"]),
            status=str(row["status"]),
            result=json.loads(str(row["result_json"])),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )

    def upsert_submission_ledger(
        self,
        *,
        payload_hash: str,
        status: str,
        result: dict[str, object],
    ) -> None:
        now = datetime.now(UTC).isoformat()
        existing = self.get_submission_ledger(payload_hash)
        created_at = existing.created_at.isoformat() if existing else now
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO submission_ledger (
                    payload_hash, status, result_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(payload_hash) DO UPDATE SET
                    status = excluded.status,
                    result_json = excluded.result_json,
                    updated_at = excluded.updated_at
                """,
                (
                    payload_hash,
                    status,
                    json.dumps(result, default=str),
                    created_at,
                    now,
                ),
            )

    def get_external_lookup_cache(
        self,
        *,
        namespace: str,
        cache_key: str,
    ) -> ExternalLookupCacheRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT namespace, cache_key, payload_json, created_at, updated_at
                FROM external_lookup_cache
                WHERE namespace = ? AND cache_key = ?
                """,
                (namespace, cache_key),
            ).fetchone()
        if row is None:
            return None
        return ExternalLookupCacheRecord(
            namespace=str(row["namespace"]),
            cache_key=str(row["cache_key"]),
            payload=json.loads(str(row["payload_json"])),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )

    def upsert_external_lookup_cache(
        self,
        *,
        namespace: str,
        cache_key: str,
        payload: dict[str, object],
    ) -> None:
        now = datetime.now(UTC).isoformat()
        existing = self.get_external_lookup_cache(namespace=namespace, cache_key=cache_key)
        created_at = existing.created_at.isoformat() if existing else now
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO external_lookup_cache (
                    namespace, cache_key, payload_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(namespace, cache_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    namespace,
                    cache_key,
                    json.dumps(payload, default=str),
                    created_at,
                    now,
                ),
            )

    def add_source_document(
        self,
        *,
        title: str,
        content: str,
        content_type: str,
        origin: str | None,
        metadata: dict[str, object],
    ) -> SourceDocumentRecord:
        source_document_id = f"src_{uuid4().hex}"
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO source_documents (
                    source_document_id, title, content, content_type,
                    origin, metadata_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_document_id,
                    title,
                    content,
                    content_type,
                    origin,
                    json.dumps(metadata, default=str),
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO source_documents_fts (source_document_id, title, content)
                VALUES (?, ?, ?)
                """,
                (source_document_id, title, content),
            )
        return self.require_source_document(source_document_id)

    def get_source_document(self, source_document_id: str) -> SourceDocumentRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    source_document_id, title, content, content_type,
                    origin, metadata_json, created_at, updated_at
                FROM source_documents
                WHERE source_document_id = ?
                """,
                (source_document_id,),
            ).fetchone()
        if row is None:
            return None
        return SourceDocumentRecord(
            source_document_id=str(row["source_document_id"]),
            title=str(row["title"]),
            content=str(row["content"]),
            content_type=str(row["content_type"]),
            origin=str(row["origin"]) if row["origin"] is not None else None,
            metadata=json.loads(str(row["metadata_json"])),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )

    def require_source_document(self, source_document_id: str) -> SourceDocumentRecord:
        document = self.get_source_document(source_document_id)
        if document is None:
            raise KeyError(f"Source document not found: {source_document_id}")
        return document

    def list_source_documents(self) -> list[SourceDocumentRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    source_document_id, title, content, content_type,
                    origin, metadata_json, created_at, updated_at
                FROM source_documents
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [
            SourceDocumentRecord(
                source_document_id=str(row["source_document_id"]),
                title=str(row["title"]),
                content=str(row["content"]),
                content_type=str(row["content_type"]),
                origin=str(row["origin"]) if row["origin"] is not None else None,
                metadata=json.loads(str(row["metadata_json"])),
                created_at=datetime.fromisoformat(str(row["created_at"])),
                updated_at=datetime.fromisoformat(str(row["updated_at"])),
            )
            for row in rows
        ]

    def search_source_documents(
        self,
        *,
        query: str,
        limit: int,
    ) -> list[SourceSearchResult]:
        fts_query = _fts_query(query)
        if not fts_query:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    f.source_document_id,
                    d.title,
                    snippet(source_documents_fts, 2, '', '', ' ... ', 12) AS snippet,
                    d.origin,
                    bm25(source_documents_fts) AS score
                FROM source_documents_fts AS f
                JOIN source_documents AS d
                    ON d.source_document_id = f.source_document_id
                WHERE source_documents_fts MATCH ?
                ORDER BY score
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        return [
            SourceSearchResult(
                source_document_id=str(row["source_document_id"]),
                title=str(row["title"]),
                snippet=str(row["snippet"]),
                origin=str(row["origin"]) if row["origin"] is not None else None,
                score=float(row["score"]),
                retrieval_mode="fts",
            )
            for row in rows
        ]

    def upsert_source_document_embedding(
        self,
        *,
        source_document_id: str,
        provider: str,
        model: str,
        vector: list[float],
        content_hash: str,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        existing = self.get_source_document_embedding(
            source_document_id=source_document_id,
            provider=provider,
            model=model,
        )
        created_at = existing.created_at.isoformat() if existing else now
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO source_document_embeddings (
                    source_document_id, provider, model, dimensions, vector_json,
                    content_hash, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_document_id, provider, model) DO UPDATE SET
                    dimensions = excluded.dimensions,
                    vector_json = excluded.vector_json,
                    content_hash = excluded.content_hash,
                    updated_at = excluded.updated_at
                """,
                (
                    source_document_id,
                    provider,
                    model,
                    len(vector),
                    json.dumps(vector),
                    content_hash,
                    created_at,
                    now,
                ),
            )

    def get_source_document_embedding(
        self,
        *,
        source_document_id: str,
        provider: str,
        model: str,
    ) -> SourceDocumentEmbeddingRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    source_document_id, provider, model, dimensions, vector_json,
                    content_hash, created_at, updated_at
                FROM source_document_embeddings
                WHERE source_document_id = ? AND provider = ? AND model = ?
                """,
                (source_document_id, provider, model),
            ).fetchone()
        if row is None:
            return None
        return _embedding_record_from_row(row)

    def list_source_document_embeddings(
        self,
        *,
        provider: str,
        model: str,
    ) -> list[SourceDocumentEmbeddingRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    source_document_id, provider, model, dimensions, vector_json,
                    content_hash, created_at, updated_at
                FROM source_document_embeddings
                WHERE provider = ? AND model = ?
                """,
                (provider, model),
            ).fetchall()
        return [_embedding_record_from_row(row) for row in rows]

    def search_source_document_embeddings(
        self,
        *,
        query_vector: list[float],
        provider: str,
        model: str,
        limit: int,
    ) -> list[SourceSearchResult]:
        records = self.list_source_document_embeddings(provider=provider, model=model)
        scored: list[tuple[float, SourceDocumentRecord]] = []
        for record in records:
            score = _cosine_similarity(query_vector, record.vector)
            if score <= 0:
                continue
            document = self.get_source_document(record.source_document_id)
            if document is not None:
                scored.append((score, document))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            SourceSearchResult(
                source_document_id=document.source_document_id,
                title=document.title,
                snippet=_source_snippet(document.content),
                origin=document.origin,
                score=score,
                retrieval_mode="vector",
            )
            for score, document in scored[:limit]
        ]


def _fts_query(query: str) -> str:
    tokens = []
    current = []
    for char in query:
        if char.isalnum():
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return " OR ".join(tokens)


def _embedding_record_from_row(row: sqlite3.Row) -> SourceDocumentEmbeddingRecord:
    vector = json.loads(str(row["vector_json"]))
    return SourceDocumentEmbeddingRecord(
        source_document_id=str(row["source_document_id"]),
        provider=str(row["provider"]),
        model=str(row["model"]),
        dimensions=int(row["dimensions"]),
        vector=[float(value) for value in vector] if isinstance(vector, list) else [],
        content_hash=str(row["content_hash"]),
        created_at=datetime.fromisoformat(str(row["created_at"])),
        updated_at=datetime.fromisoformat(str(row["updated_at"])),
    )


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot: float = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm: float = sum(value * value for value in left) ** 0.5
    right_norm: float = sum(value * value for value in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return float(dot / (left_norm * right_norm))


def _source_snippet(content: str) -> str:
    compact = " ".join(content.split())
    if len(compact) <= 160:
        return compact
    return f"{compact[:157]}..."
