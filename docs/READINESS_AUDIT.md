# Readiness Audit

This file records the current local implementation status and the remaining gates that cannot be
proved from automated local tests alone.

## Current local implementation status

The local KSeF MCP implementation has the main single-tenant workflow in place:

- Stdio and Streamable HTTP server startup.
- External OAuth/JWKS validation for HTTP transport.
- TEST readiness state bound to NIP, auth mode, SDK version, and API version.
- Draft start/update/validate backed by SQLite.
- Seller/payment defaults from ignored `seller_profile.yaml`.
- FA(3) XML generation and offline XSD validation for the implemented invoice branches.
- Confirmation-token prepare gate and durable submission ledger idempotency.
- KSeF TEST/read/list/get/UPO gateway paths behind injectable gateway tests.
- External advisory lookups for NBP, MF VAT whitelist, VIES, KRS, GUS REGON, source documents,
  optional vector retrieval, and optional local LLM extraction.
- Optional local knowledge setup guidance in `docs/LOCAL_KNOWLEDGE.md`, with FTS-first 16 GB and
  optional hybrid/local-LLM 32 GB laptop profiles.
- MCP resources and guided prompts for schema, glossary, checklist, capabilities, seller profile,
  knowledge sources, invoice issue, monthly review, VAT explanation, and source extraction.
- MCP first-use checklist resource and setup prompt for the TEST-first personal onboarding flow.
- Bounded MCP form elicitation for common primitive draft starter fields, with structured
  `missing_fields` fallback for complex, unsupported, declined, or unavailable form cases.
- Redacted Claude Desktop config preview that omits KSeF secrets and NIP values from the desktop
  config block.
- Redaction-safe manual smoke evidence template for private notes during external gates.
- Local manual smoke evidence checker for obvious unredacted secrets, raw XML, and NIP values.
- No-network remote HTTP/OAuth preflight that validates TEST-first remote settings before a hosted
  live OAuth smoke without starting the server or touching KSeF.
- Live KSeF TEST readiness verified on 2026-06-08 with real TEST credentials; the readiness smoke
  authenticated and persisted `test_ready=true`.
- Guarded live KSeF TEST invoice send verified on 2026-06-08 with real TEST credentials. The
  submission ledger recorded `status=Sukces`, `ksef_get_invoice(include_xml=true)` fetched an
  FA(3) `Faktura` from TEST, and `ksef_download_upo` fetched the matching UPO. Raw XML and
  reference values were not copied into this audit.

The current local command sequence for a personal first-use preflight is:

```bash
mkdir -p data
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-template --format markdown \
  > data/manual_smoke_evidence.md
cp seller_profile.example.yaml seller_profile.yaml
# Edit seller_profile.yaml and replace every REPLACE_WITH_* placeholder before preflight.
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-claude-config-preview
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-local-preflight \
  --seed docs/examples/first_standard_invoice_seed.example.json
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-evidence-check \
  --path data/manual_smoke_evidence.md
```

The template command prints to stdout and the `data/` directory is git-ignored. The config preview
reports `secrets_included=false`, `writes_files=false`, and `network_used=false`. The local
preflight includes `ksef-mcp-config-check`, `ksef-mcp-stdio-smoke`, and
`ksef-mcp-first-draft-dry-run`. Copied seller-profile placeholders must be replaced before this
step; otherwise the config check must fail. The preflight does not run
`ksef-mcp-test-readiness-smoke`, call KSeF, or submit invoices. The evidence checker scans only the
private notes file and should return `ok=true` before any notes are shared.

The live TEST readiness smoke is:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-readiness-smoke
```

The optional live KSeF TEST submit smoke is:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-submit-smoke \
  --seed docs/examples/first_standard_invoice_seed.example.json \
  --confirm-submit-to-ksef-test
```

`ksef-mcp-test-submit-smoke` is a live KSeF TEST write command. It still requires real credentials,
persisted TEST readiness, `KSEF_ENV=test`, explicit confirmation, and real-NIP acknowledgement if
`KSEF_TEST_NIP` equals `KSEF_NIP`.

The remote HTTP/OAuth preflight is:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-remote-preflight
```

It requires `MCP_TRANSPORT=http`, complete OAuth/JWKS settings, at least one required scope,
`KSEF_ENV=test`, and `KSEF_ALLOW_PROD=false`. It reports `server_started=false`,
`network_used=false`, `oauth_network_used=false`, `ksef_touched=false`, `writes_files=false`, and
`secrets_included=false`. It does not prove the hosted URL, provider token issuance, or remote
client login.

## Verification Commands

Run these before treating a local change as ready:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ruff check .
UV_CACHE_DIR=/tmp/uv-cache uv run mypy src/ksef_mcp
UV_CACHE_DIR=/tmp/uv-cache uv run pytest
UV_CACHE_DIR=/tmp/uv-cache uv lock --check
UV_CACHE_DIR=/tmp/uv-cache uv build
```

`uv build` creates `dist/`; remove generated build artifacts before closing a local work session.

## Verified Live Gates

- Live TEST readiness smoke with real credentials: passed.
- Optional live TEST invoice send smoke with real credentials: passed.
- Live TEST invoice readback by KSeF reference: passed.
- Live TEST UPO download by session plus KSeF reference: passed.

## Remaining Manual Or External Gates

These items remain unchecked in `TODO.md` because they require user-controlled external state:

- Manually connect the stdio server in Claude Desktop.
- Run live HTTP OAuth smoke with a real hosted URL and OAuth provider.
- Evaluate future FA(3) schema-backed branches only as concrete user flows arise.

Use `docs/MANUAL_SMOKE_RUNBOOK.md` for the exact commands, pass criteria, and evidence to capture
for these gates.

Do not mark the whole goal complete until these manual gates are either run successfully in the
target environment or deliberately re-scoped by the user.

## Completion Boundary

Automated tests provide evidence for the local implementation surface, mocked gateway behavior,
schema validation, write gates, idempotency, documentation presence, and packaging. They cannot
prove that:

- Claude Desktop has loaded the local stdio server on this machine.
- A hosted HTTP deployment is reachable through the intended OAuth provider.
- Future rare FA(3) branches are needed for a concrete business flow.

Live TEST credentials were proven during the 2026-06-08 smoke, but that evidence is time-bound:
future credential expiry, KSeF TEST availability, or API changes still require rerunning the live
smoke before relying on a new session.

Those facts must be checked against the real target environment.
