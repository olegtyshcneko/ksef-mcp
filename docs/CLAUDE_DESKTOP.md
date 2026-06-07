# Claude Desktop Stdio Setup

This is the personal/local path for using the MCP from Claude Desktop. It runs over stdio, so it
does not need remote OAuth or a public URL. Keep `KSEF_ENV=test` until the TEST readiness and first
invoice flow are proven for your configured NIP.

Generate a redacted config preview first:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-claude-config-preview
```

The preview prints JSON with `secrets_included=false`, `writes_files=false`,
`network_used=false`, and `ksef_touched=false`. It intentionally omits `KSEF_TOKEN`,
`KSEF_CERT_PASSWORD`, `GUS_REGON_API_KEY`, `KSEF_NIP`, and `KSEF_TEST_NIP` from the Claude Desktop
env block. Keep those values in the project `.env`; Claude Desktop will launch the server through
`uv --directory ... run ksef-mcp`, so the project `.env` is loaded by the server process.

The generated `config.mcpServers` block should look like this:

```json
{
  "mcpServers": {
    "ksef-mcp": {
      "command": "uv",
      "args": [
        "--directory",
        "/home/oleg/projects/personal_projects/ksef_mcp",
        "run",
        "ksef-mcp"
      ],
      "env": {
        "UV_CACHE_DIR": "/tmp/uv-cache",
        "MCP_TRANSPORT": "stdio",
        "KSEF_ENV": "test",
        "KSEF_ALLOW_PROD": "false",
        "KSEF_LEDGER_DB_PATH": "/home/oleg/projects/personal_projects/ksef_mcp/data/ksef_mcp.sqlite3",
        "SELLER_PROFILE_PATH": "/home/oleg/projects/personal_projects/ksef_mcp/seller_profile.yaml"
      }
    }
  }
}
```

Paste only the generated `mcpServers` object into `claude_desktop_config.json`. Do not paste real
KSeF tokens, certificate passwords, REGON API keys, NIPs, or customer data into the desktop config.
Use a synthetic TEST identifier when possible. If you intentionally test with your real NIP in the
KSeF TEST environment, set `KSEF_ALLOW_REAL_NIP_IN_TEST=true` in `.env` only after accepting that
this is a TEST-environment run with a real identifier.

If you want seller and payment defaults loaded automatically, create the local profile file
referenced in the config and replace every placeholder value:

```bash
cp seller_profile.example.yaml seller_profile.yaml
# Then edit seller_profile.yaml and replace every REPLACE_WITH_* placeholder.
```

`seller_profile.yaml` is ignored by git because it can contain personal/company data. A copied
profile with placeholders is intentionally rejected by `ksef-mcp-config-check` and
`ksef-mcp-local-preflight`.

Check local configuration before opening Claude Desktop. This validates required env,
placeholder NIPs, NIP checksums, auth material, real-NIP TEST acknowledgment, and seller-profile
placeholders, including that `seller_profile.yaml` seller NIP matches `KSEF_NIP`, without network
access:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-config-check
```

For the combined local preflight, run:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-local-preflight \
  --seed docs/examples/first_standard_invoice_seed.example.json
```

This runs strict config check, stdio MCP handshake, and first-draft dry-run. It does not call KSeF
or submit invoices. It may initialize the configured SQLite ledger through the stdio server; the
JSON reports this as `configured_ledger_may_be_touched_by_stdio=true`.

Before opening Claude Desktop, verify that the server can start and answer a desktop-client stdio
handshake:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-stdio-smoke
```

The command starts the MCP server as a subprocess, initializes an MCP client session, lists the
registered tools/resources/prompts, calls `ksef_session_status`, and prints JSON.

To test the exact command shape from the `claude_desktop_config.json` snippet, run:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-stdio-smoke \
  --command uv \
  --arg=--directory \
  --arg /home/oleg/projects/personal_projects/ksef_mcp \
  --arg run \
  --arg ksef-mcp
```

Before opening the first invoice draft in Claude Desktop, run the same TEST readiness path from a
terminal:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-readiness-smoke
```

If `KSEF_TEST_NIP` intentionally equals `KSEF_NIP`, rerun with `--use-real-nip-ack` or keep
`KSEF_ALLOW_REAL_NIP_IN_TEST=true` in the Claude Desktop env block.

Also validate the first draft seed locally before creating a real MCP draft. This command uses
`seller_profile.yaml`, writes only temporary SQLite state, and should return `ready_for_prepare=true`
with `network_used=false`, `real_ledger_touched=false`, `generated_xml=false`, and
`confirmation_token_created=false`:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-first-draft-dry-run \
  --seed docs/examples/first_standard_invoice_seed.example.json
```

For an explicit live TEST send smoke outside Claude Desktop, run the guarded submit command only
after readiness and dry-run pass. It uses the configured SQLite ledger, creates a draft and
confirmation token, and sends to KSeF TEST only when `--confirm-submit-to-ksef-test` is present:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-submit-smoke \
  --seed docs/examples/first_standard_invoice_seed.example.json \
  --confirm-submit-to-ksef-test
```

If `KSEF_TEST_NIP` equals `KSEF_NIP`, also pass `--use-real-nip-ack` or keep
`KSEF_ALLOW_REAL_NIP_IN_TEST=true`. The JSON should report `readiness_ok=true`,
`confirmation_token_consumed=true`, and `submitted=true` on success.

## First Checks

Use `docs/MANUAL_SMOKE_RUNBOOK.md` for the evidence to capture before marking the Claude Desktop
manual gate complete.

To create a private local notes template first, run:

```bash
mkdir -p data
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-template --format markdown \
  > data/manual_smoke_evidence.md
```

The command prints a redaction-safe template and does not write files unless you redirect stdout.
The `data/` directory is ignored by git.

Before sharing or committing the filled notes, scan them locally:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-evidence-check \
  --path data/manual_smoke_evidence.md
```

1. Restart Claude Desktop after editing `claude_desktop_config.json`.
2. Call `ksef_session_status` and verify `env=test`, the expected NIP, token auth, and production
   sends disabled.
3. Call `ksef_test_connection_check`. This must pass before the server treats TEST as ready for the
   configured NIP, auth mode, and API base.
4. Confirm the local dry-run command above returned `ready_for_prepare=true`,
   `missing_fields=[]`, `blocking_errors=[]`, and `network_used=false`.
5. For a minimal standard invoice, use
   `docs/examples/first_standard_invoice_seed.example.json` as the `seed` argument to
   `ksef_start_invoice_draft`; it assumes `seller_profile.yaml` has already supplied seller and
   payment defaults.
   The first call envelope is:

   ```json
   {
     "seed": {
       "...": "contents of docs/examples/first_standard_invoice_seed.example.json"
     }
   }
   ```

6. If the response has `missing_fields`, each value is a field path to provide before prepare. Patch
   the returned draft with `ksef_update_invoice_draft`:

   ```json
   {
     "draft_id": "returned-draft-id",
     "patch": {
       "buyer": {
         "name": "Corrected buyer name"
       }
     }
   }
   ```

7. Call `ksef_validate_invoice_draft` with `{"draft_id": "returned-draft-id"}`. Only call
   `ksef_prepare_invoice` when `ready_for_prepare=true`, `missing_fields=[]`, and
   `blocking_errors=[]`.
8. Only then continue the write flow: `ksef_prepare_invoice`, and, for an explicit TEST send smoke,
   either use `ksef-mcp-test-submit-smoke` from a terminal or call `ksef_submit_invoice` after
   explicit user approval.

`ksef_prepare_invoice` refuses to generate a confirmation token before TEST readiness is current.
Drafts with source-derived fields also remain blocked until every advisory value is explicitly
confirmed. Production sends require both `KSEF_ENV=prod` and `KSEF_ALLOW_PROD=true`.
