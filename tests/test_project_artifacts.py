from pathlib import Path


def test_dockerfile_exists_for_milestone_one_packaging() -> None:
    assert Path("Dockerfile").is_file()


def test_docker_compose_exists_for_remote_http_packaging() -> None:
    compose = Path("docker-compose.yml")

    assert compose.is_file()
    text = compose.read_text(encoding="utf-8")
    assert "ksef-mcp:" in text
    assert "build:" in text
    assert "env_file:" in text
    assert ".env" in text
    assert "MCP_TRANSPORT: http" in text
    assert "${MCP_HTTP_PORT:-8080}:8080" in text
    assert "./data:/app/data" in text
    assert "./seller_profile.yaml:/app/seller_profile.yaml:ro" in text


def test_seller_profile_example_exists_and_local_profile_is_ignored() -> None:
    example = Path("seller_profile.example.yaml")
    gitignore = Path(".gitignore").read_text(encoding="utf-8")
    readme = Path("README.md").read_text(encoding="utf-8")
    claude_doc = Path("docs/CLAUDE_DESKTOP.md").read_text(encoding="utf-8")

    assert example.is_file()
    text = example.read_text(encoding="utf-8")
    assert "seller:" in text
    assert "payment:" in text
    assert "REPLACE_WITH_YOUR_NIP" in text
    assert "seller_profile.yaml" in gitignore
    assert "cp seller_profile.example.yaml seller_profile.yaml" in readme
    assert "cp seller_profile.example.yaml seller_profile.yaml" in claude_doc


def test_first_standard_invoice_seed_example_is_documented() -> None:
    example = Path("docs/examples/first_standard_invoice_seed.example.json")
    readme = Path("README.md").read_text(encoding="utf-8")
    claude_doc = Path("docs/CLAUDE_DESKTOP.md").read_text(encoding="utf-8")

    assert example.is_file()
    text = example.read_text(encoding="utf-8")
    assert '"invoice_type": "standard"' in text
    assert '"identifier_type": "None"' in text
    assert "first_standard_invoice_seed.example.json" in readme
    assert "first_standard_invoice_seed.example.json" in claude_doc
    for doc_text in (readme, claude_doc):
        assert '"seed"' in doc_text
        assert '"draft_id"' in doc_text
        assert '"patch"' in doc_text
        assert "missing_fields" in doc_text
        assert "ready_for_prepare=true" in doc_text
        assert "blocking_errors=[]" in doc_text
        assert "ksef_update_invoice_draft" in doc_text
        assert "ksef_validate_invoice_draft" in doc_text


def test_claude_desktop_stdio_setup_doc_exists() -> None:
    doc = Path("docs/CLAUDE_DESKTOP.md")

    assert doc.is_file()
    text = doc.read_text(encoding="utf-8")
    assert "claude_desktop_config.json" in text
    assert '"ksef-mcp"' in text
    assert "UV_CACHE_DIR" in text
    assert "KSEF_ENV" in text
    assert "ksef_session_status" in text
    assert "ksef-mcp-claude-config-preview" in text
    assert "ksef-mcp-manual-smoke-template" in text
    assert "ksef-mcp-manual-smoke-evidence-check" in text
    assert "secrets_included=false" in text
    assert "omits `KSEF_TOKEN`" in text
    assert "ksef-mcp-test-readiness-smoke" in text
    assert '"KSEF_NIP": "REPLACE_WITH_YOUR_NIP"' not in text
    assert '"KSEF_TEST_NIP": "REPLACE_WITH_TEST_NIP"' not in text
    assert '"KSEF_TOKEN":' not in text
    assert '"KSEF_NIP": "1234567890"' not in text


def test_env_example_uses_explicit_placeholders_and_config_check() -> None:
    text = Path(".env.example").read_text(encoding="utf-8")

    assert "ksef-mcp-config-check" in text
    assert "KSEF_NIP=REPLACE_WITH_YOUR_NIP" in text
    assert "KSEF_TEST_NIP=REPLACE_WITH_TEST_NIP" in text
    assert "KSEF_NIP=0000000000" not in text
    assert "KSEF_TEST_NIP=0000000000" not in text


def test_live_readiness_smoke_console_script_is_documented() -> None:
    pyproject = Path("pyproject.toml").read_text(encoding="utf-8")
    readme = Path("README.md").read_text(encoding="utf-8")
    claude_doc = Path("docs/CLAUDE_DESKTOP.md").read_text(encoding="utf-8")

    assert "ksef-mcp-config-check" in pyproject
    assert "ksef-mcp-config-check" in readme
    assert "ksef-mcp-config-check" in claude_doc
    assert "ksef-mcp-claude-config-preview" in pyproject
    assert "ksef-mcp-claude-config-preview" in readme
    assert "ksef-mcp-claude-config-preview" in claude_doc
    assert "secrets_included=false" in readme
    assert "writes_files=false" in claude_doc
    assert "ksef-mcp-manual-smoke-template" in pyproject
    assert "ksef-mcp-manual-smoke-template" in readme
    assert "ksef-mcp-manual-smoke-template" in claude_doc
    assert "ksef-mcp-manual-smoke-evidence-check" in pyproject
    assert "ksef-mcp-manual-smoke-evidence-check" in readme
    assert "ksef-mcp-manual-smoke-evidence-check" in claude_doc
    assert "data/manual_smoke_evidence.md" in readme
    assert "data/manual_smoke_evidence.md" in claude_doc
    assert "mkdir -p data" in readme
    assert "mkdir -p data" in claude_doc
    assert "ksef-mcp-local-preflight" in pyproject
    assert "ksef-mcp-local-preflight" in readme
    assert "ksef-mcp-local-preflight" in claude_doc
    assert "configured_ledger_may_be_touched_by_stdio" in readme
    assert "ksef-mcp-remote-preflight" in pyproject
    assert "ksef-mcp-remote-preflight" in readme
    assert "oauth_network_used=false" in readme
    assert "ksef-mcp-first-draft-dry-run" in pyproject
    assert "ksef-mcp-first-draft-dry-run" in readme
    assert "ksef-mcp-first-draft-dry-run" in claude_doc
    assert "real_ledger_touched=false" in readme
    assert "network_used=false" in claude_doc
    assert "ksef-mcp-test-readiness-smoke" in pyproject
    assert "ksef-mcp-test-readiness-smoke" in readme
    assert "ksef-mcp-test-readiness-smoke" in claude_doc
    assert "ksef-mcp-test-submit-smoke" in pyproject
    assert "ksef-mcp-test-submit-smoke" in readme
    assert "ksef-mcp-test-submit-smoke" in claude_doc
    assert "--confirm-submit-to-ksef-test" in readme
    assert "--confirm-submit-to-ksef-test" in claude_doc
    assert "ksef-mcp-stdio-smoke" in pyproject
    assert "ksef-mcp-stdio-smoke" in readme
    assert "ksef-mcp-stdio-smoke" in claude_doc
    assert "--command uv" in claude_doc
    assert "--arg=--directory" in claude_doc


def test_remote_deployment_notes_exist_and_cover_oauth_providers() -> None:
    doc = Path("docs/REMOTE_DEPLOYMENT.md")

    assert doc.is_file()
    text = doc.read_text(encoding="utf-8")
    assert "Streamable HTTP" in text
    assert "OAuth 2.1 resource server" in text
    assert "Client ID Metadata Documents" in text
    assert "Dynamic Client Registration" in text
    assert "ChatGPT Apps" in text
    assert "Claude.ai" in text
    assert "Cloudflare" in text
    assert "Auth0" in text
    assert "Clerk" in text
    assert "Stytch" in text
    assert "WorkOS" in text
    assert "KSEF_ALLOW_PROD=false" in text
    assert "live smoke" in text
    assert "ksef-mcp-remote-preflight" in text
    assert "server_started=false" in text
    assert "oauth_network_used=false" in text

    readme = Path("README.md").read_text(encoding="utf-8")
    assert "docs/REMOTE_DEPLOYMENT.md" in readme


def test_verified_ksef_surface_is_documented_without_stale_verify_markers() -> None:
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")
    plan = Path("docs/IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
    todo = Path("TODO.md").read_text(encoding="utf-8")
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")

    assert "verified 2026-06-07" in main_spec
    assert "Checked on 2026-06-07" in plan
    assert "OpenAPI **3.0.4**" in main_spec
    assert "KSeF API\n  **2.6.0**" in main_spec
    assert "2.6.0-te-20260528.3" in main_spec
    assert "2.6.0-tr-20260528.4" in main_spec
    assert "2.6.0-pr-20260528.2" in main_spec
    assert "https://api-test.ksef.mf.gov.pl/v2" in plan
    assert "https://api-demo.ksef.mf.gov.pl/v2" in plan
    assert "https://api.ksef.mf.gov.pl/v2" in plan
    assert "ksef2==0.17.0" in main_spec
    assert "ksef2` pinned/local/PyPI version: 0.17.0" in plan
    assert 'wersjaSchemy="1-0E"' in main_spec
    assert "src/ksef_mcp/schemas/fa3/1-0E/definitions/schemat.xsd" in plan
    assert "GET /certificates/limits" in main_spec
    assert "certificate quotas from `/certificates/limits`" in changelog
    assert "Business and Enterprise/Edu beta" in main_spec
    assert "Pro can use custom MCP apps with read/fetch permissions only" in main_spec
    assert "Verify current KSeF base URLs" in todo
    assert "⚠ VERIFY" not in main_spec


def test_write_safety_checklist_is_marked_complete() -> None:
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")
    section = main_spec.split("## 12. Write-safety requirements", 1)[1].split(
        "## 13. Error handling",
        1,
    )[0]

    assert "- [ ]" not in section
    assert "- [x] No single tool both builds and submits." in section
    assert "- [x] Refuse-and-explain on any ambiguity rather than guessing field values." in section


def test_spec_documents_current_first_use_and_capabilities_surface() -> None:
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")
    readme = Path("README.md").read_text(encoding="utf-8")
    todo = Path("TODO.md").read_text(encoding="utf-8")
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")

    assert "`first-use-checklist`" in main_spec
    assert "`first-use-setup`" in main_spec
    assert "supported_resources" in main_spec
    assert "ksef-mcp-remote-preflight" in main_spec
    assert "MCP form elicitation is bounded" in main_spec
    assert "common primitive starter fields" in readme
    assert "terminal preflight commands" in readme
    assert "Keep capabilities output aligned with first-use resources" in todo
    assert "Add bounded MCP form elicitation" in todo
    assert "Updated `ksef_get_capabilities`" in changelog
    assert "bounded MCP form elicitation" in changelog


def test_spec_documents_actual_advisory_provenance_boundary() -> None:
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")

    assert "Every field in a draft has `value`, `source`, `confidence`" not in main_spec
    assert "User-entered draft fields are stored directly and still validated" in main_spec
    assert "Source-backed, extracted, LLM, and RAG suggestions carry separate" in main_spec
    assert "extraction method, and explicit" in main_spec
    assert "Extracted/LLM/RAG values are never auto-confirmed" in main_spec


def test_local_knowledge_guide_is_documented_and_safety_bounded() -> None:
    guide_path = Path("docs/LOCAL_KNOWLEDGE.md")
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")
    readme = Path("README.md").read_text(encoding="utf-8")
    todo = Path("TODO.md").read_text(encoding="utf-8")
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
    env_example = Path(".env.example").read_text(encoding="utf-8")

    assert guide_path.is_file()
    guide = guide_path.read_text(encoding="utf-8")

    assert "docs/LOCAL_KNOWLEDGE.md" in main_spec
    assert "[docs/LOCAL_KNOWLEDGE.md](docs/LOCAL_KNOWLEDGE.md)" in readme
    assert "Add local knowledge/LLM setup guide for 16-32 GB laptops" in todo
    assert "docs/LOCAL_KNOWLEDGE.md" in changelog
    assert "For Ollama, override this to bge-m3 or qwen3-embedding:*" in env_example

    for expected in {
        "Checked on 2026-06-07",
        "KNOWLEDGE_MODE=off",
        "KNOWLEDGE_MODE=fts",
        "KNOWLEDGE_MODE=hybrid",
        "16 GB RAM Laptop",
        "32 GB RAM Laptop",
        "BAAI/bge-m3",
        "EMBEDDING_MODEL=bge-m3",
        "qwen3:4b",
        "qwen3:8b",
        "LOCAL_LLM_BASE_URL=http://localhost:11434/v1",
        "OpenAI-compatible",
        "advisory",
        "https://docs.ollama.com/api/openai-compatibility",
        "https://ollama.com/library",
        "https://huggingface.co/BAAI/bge-m3",
        "https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md",
    }:
        assert expected in guide


def test_remaining_hard_refusals_are_documented_as_schema_boundaries() -> None:
    todo = Path("TODO.md").read_text(encoding="utf-8")
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")
    plan = Path("docs/IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")

    assert "Extend FA(3) builder to other non-standard invoice cases" not in todo
    assert "Audit remaining FA(3) hard-refusal cases against FA(3) schema" in todo
    assert "schema-boundary" in main_spec

    for refusal_key in {
        "advance_order_i_42_i_63",
        "advance_order_supply_date",
        "advance_order_line_currency_exchange_rate",
        "rowless_summary_non_correction",
        "arbitrary_binary_attachments",
    }:
        assert refusal_key in main_spec
        assert refusal_key in plan


def test_remote_auth_spec_keeps_provider_work_out_of_local_server_scope() -> None:
    main_spec = Path("docs/main_spec.md").read_text(encoding="utf-8")
    remote_doc = Path("docs/REMOTE_DEPLOYMENT.md").read_text(encoding="utf-8")

    assert "PKCE + DCR" not in main_spec
    assert "OAuth 2.1 resource-server validation" in main_spec
    assert "provider-hosted PKCE" in main_spec
    assert "not in-process token issuance" in main_spec
    assert "It does not issue tokens" in remote_doc


def test_readiness_audit_documents_personal_flow_and_remaining_manual_gates() -> None:
    audit = Path("docs/READINESS_AUDIT.md")
    readme = Path("README.md").read_text(encoding="utf-8")
    todo = Path("TODO.md").read_text(encoding="utf-8")
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
    plan = Path("docs/IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")

    assert audit.is_file()
    text = audit.read_text(encoding="utf-8")
    assert "docs/READINESS_AUDIT.md" in readme
    assert "Add readiness/completion audit doc" in todo
    assert "ksef://first-use-checklist" in readme
    assert "first-use-setup" in readme
    assert "Add first-use checklist resource and setup prompt" in todo
    assert "Add no-network remote HTTP/OAuth preflight command" in todo
    assert "ksef://first-use-checklist" in changelog
    assert "first-use-setup" in changelog
    assert "ksef-mcp-remote-preflight" in changelog
    assert "Live KSeF TEST readiness, guarded TEST submit" in readme
    assert "Verified the live KSeF TEST readiness" in changelog
    assert "[x] Run optional live TEST readiness smoke with real credentials." in todo
    assert "[x] Optional live TEST invoice send smoke with real credentials." in todo
    assert "MCP first-use checklist resource and setup prompt" in text
    assert "docs/LOCAL_KNOWLEDGE.md" in text
    assert "Bounded MCP form elicitation" in text
    assert "Verified Live Gates" in text
    assert "Live TEST readiness smoke with real credentials: passed." in text
    assert "Live TEST invoice readback by KSeF reference: passed." in text
    assert "Live TEST UPO download by session plus KSeF reference: passed." in text
    assert "docs/LOCAL_KNOWLEDGE.md" in plan
    assert "Bounded MCP form elicitation" in plan
    assert "Live KSeF TEST readiness passed on 2026-06-08" in plan
    assert "The resulting TEST invoice was fetched back" in plan
    assert "first-use checklist" in plan
    assert "first-use setup" in plan
    for command in {
        "ksef-mcp-config-check",
        "ksef-mcp-claude-config-preview",
        "ksef-mcp-manual-smoke-evidence-check",
        "ksef-mcp-manual-smoke-template",
        "ksef-mcp-stdio-smoke",
        "ksef-mcp-local-preflight",
        "ksef-mcp-remote-preflight",
        "ksef-mcp-test-readiness-smoke",
        "ksef-mcp-first-draft-dry-run",
        "ksef-mcp-test-submit-smoke",
    }:
        assert command in text
    for manual_gate in {
        "Manually connect the stdio server in Claude Desktop",
        "Run live HTTP OAuth smoke with a real hosted URL and OAuth provider",
        "Evaluate future FA(3) schema-backed branches",
    }:
        assert manual_gate in text
    remaining_section = text.split("## Remaining Manual Or External Gates", 1)[1].split(
        "Use `docs/MANUAL_SMOKE_RUNBOOK.md`",
        1,
    )[0]
    assert "Run optional live TEST readiness smoke with real credentials" not in remaining_section
    assert "Optional live TEST invoice send smoke with real credentials" not in remaining_section
    assert "Current local implementation status" in text
    assert "Do not mark the whole goal complete" in text


def test_first_use_docs_require_replacing_seller_profile_placeholders() -> None:
    readme_resource_source = Path("src/ksef_mcp/server.py").read_text(encoding="utf-8")
    audit = Path("docs/READINESS_AUDIT.md").read_text(encoding="utf-8")
    claude_doc = Path("docs/CLAUDE_DESKTOP.md").read_text(encoding="utf-8")
    runbook = Path("docs/MANUAL_SMOKE_RUNBOOK.md").read_text(encoding="utf-8")
    smoke_source = Path("src/ksef_mcp/smoke.py").read_text(encoding="utf-8")

    for text in {readme_resource_source, audit, claude_doc, runbook}:
        assert "cp seller_profile.example.yaml seller_profile.yaml" in text
        assert "replace every REPLACE_WITH_* placeholder" in text
    assert "cp seller_profile.example.yaml seller_profile.yaml" in smoke_source
    assert "replace every `REPLACE_WITH_*` placeholder" in smoke_source
    assert "before preflight" in readme_resource_source
    assert "before preflight" in audit
    assert "before preflight" in runbook
    assert "Seller profile placeholders replaced before preflight" in smoke_source
    assert "intentionally rejected" in claude_doc


def test_manual_smoke_runbook_covers_remaining_external_gates() -> None:
    runbook = Path("docs/MANUAL_SMOKE_RUNBOOK.md")
    readme = Path("README.md").read_text(encoding="utf-8")
    audit = Path("docs/READINESS_AUDIT.md").read_text(encoding="utf-8")
    claude_doc = Path("docs/CLAUDE_DESKTOP.md").read_text(encoding="utf-8")
    remote_doc = Path("docs/REMOTE_DEPLOYMENT.md").read_text(encoding="utf-8")
    todo = Path("TODO.md").read_text(encoding="utf-8")

    assert runbook.is_file()
    text = runbook.read_text(encoding="utf-8")
    assert "docs/MANUAL_SMOKE_RUNBOOK.md" in readme
    assert "docs/MANUAL_SMOKE_RUNBOOK.md" in audit
    assert "docs/MANUAL_SMOKE_RUNBOOK.md" in claude_doc
    assert "docs/MANUAL_SMOKE_RUNBOOK.md" in remote_doc
    assert "Add manual smoke runbook" in todo
    assert "Do not paste raw smoke JSON" in text
    assert "mkdir -p data" in text
    for section in {
        "Claude Desktop stdio smoke",
        "Live TEST readiness smoke",
        "Optional live TEST invoice send smoke",
        "Live HTTP OAuth smoke",
        "Future FA(3) branch evaluation",
    }:
        assert section in text
    for command in {
        "ksef-mcp-config-check",
        "ksef-mcp-claude-config-preview",
        "ksef-mcp-manual-smoke-evidence-check",
        "ksef-mcp-manual-smoke-template",
        "ksef-mcp-stdio-smoke",
        "ksef-mcp-local-preflight",
        "ksef-mcp-remote-preflight",
        "ksef-mcp-test-readiness-smoke",
        "ksef-mcp-first-draft-dry-run",
        "ksef-mcp-test-submit-smoke",
    }:
        assert command in text
    for evidence in {
        "secrets_included",
        "omitted_sensitive_env",
        "redaction_rules",
        "violations",
        "server_name",
        "child_stderr",
        "test_ready",
        "readiness_ok",
        "confirmation_token_consumed",
        "submitted",
        "OAuth bearer token",
        "oauth_network_used",
        "server_started",
        "XSD-valid tests",
    }:
        assert evidence in text
