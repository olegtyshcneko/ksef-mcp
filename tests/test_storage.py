from pathlib import Path

from ksef_mcp.storage import Storage


def test_readiness_state_persists_across_storage_instances(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    storage = Storage(db_path)

    assert storage.get_test_readiness() is None

    storage.mark_test_ready(
        test_nip="5555555555",
        auth_mode="token",
        sdk_version="0.17.0",
        api_version="2.6.0",
        warnings=["synthetic test nip"],
    )

    reopened = Storage(db_path)
    state = reopened.get_test_readiness()

    assert state is not None
    assert state.ok is True
    assert state.test_nip == "5555555555"
    assert state.auth_mode == "token"
    assert state.sdk_version == "0.17.0"
    assert state.api_version == "2.6.0"
    assert state.warnings == ["synthetic test nip"]


def test_storage_migration_creates_milestone_one_tables(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "state.sqlite3")

    assert storage.table_names() >= {
        "test_readiness",
        "invoice_drafts",
        "confirmation_tokens",
        "submission_ledger",
        "external_lookup_cache",
        "source_documents",
        "source_documents_fts",
        "source_document_embeddings",
    }


def test_external_lookup_cache_persists_across_storage_instances(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    storage = Storage(db_path)

    storage.upsert_external_lookup_cache(
        namespace="mf_vat_whitelist",
        cache_key="cache-key",
        payload={"status_code": 200, "payload": {"result": {"subject": None}}},
    )

    reopened = Storage(db_path)
    cached = reopened.get_external_lookup_cache(
        namespace="mf_vat_whitelist",
        cache_key="cache-key",
    )

    assert cached is not None
    assert cached.payload["status_code"] == 200
    assert cached.created_at == cached.updated_at
