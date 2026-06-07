# Manual Smoke Runbook

This runbook covers the remaining external gates that cannot be completed by local automated tests.
Keep `KSEF_ENV=test` and `KSEF_ALLOW_PROD=false` unless a later production rollout is explicitly
approved.

Do not commit real KSeF tokens, certificate material, UPO XML, invoice XML, OAuth bearer token
values, or customer data. Record only pass/fail status, dates, environment names, and redacted
reference numbers in private notes. Do not paste raw smoke JSON into the evidence file; summarize
the required booleans/statuses and redact identifiers, paths, errors, references, and tokens.

## Expected JSON fields by command

- `ksef-mcp-config-check`: `ok`, `env`, `auth_mode`, `nip`, `test_nip`,
  `seller_profile_path`, `errors`, `warnings`, and `next_steps`.
- `ksef-mcp-claude-config-preview`: `ok`, `server_name`, `project_dir`,
  `env_file_present`, `config`, `omitted_secret_env`, `omitted_sensitive_env`,
  `dotenv_required_env`, `secrets_included`, `writes_files`, `network_used`, `ksef_touched`,
  `strict_config_check`, `errors`, `warnings`, and `next_steps`.
- `ksef-mcp-manual-smoke-template`: `ok`, `template_format`, `suggested_output_path`,
  `sections`, `redaction_rules`, `template`, `writes_files`, `network_used`, `ksef_touched`,
  `secrets_included`, and `next_steps`.
- `ksef-mcp-manual-smoke-evidence-check`: `ok`, `path`, `violations`, `scanned_lines`,
  `violation_count`, `patterns_checked`, `sensitive_patterns_found`, `writes_files`,
  `network_used`, `ksef_touched`, `secrets_included`, and `next_steps`.
- `ksef-mcp-stdio-smoke`: `ok`, `server_name`, `tool_names`, `resource_uris`,
  `prompt_names`, `session_status`, `child_stderr`, `error_code`, `message`, and `next_steps`.
- `ksef-mcp-local-preflight`: `ok`, `network_used`, `ksef_touched`,
  `live_submit_attempted`, `test_readiness_attempted`,
  `configured_ledger_may_be_touched_by_stdio`, `config_check`, `stdio_smoke`,
  `first_draft_dry_run`, `stopped_after`, `errors`, `warnings`, and `next_steps`.
- `ksef-mcp-test-readiness-smoke`: `ok`, `session_status_before`, `test_connection`,
  `session_status_after`, and `next_steps`.
- `ksef-mcp-first-draft-dry-run`: `ok`, `ready_for_prepare`, `missing_fields`,
  `blocking_errors`, `computed_preview`, `real_ledger_touched`, `network_used`, `ksef_touched`,
  `generated_xml`, and `confirmation_token_created`.
- `ksef-mcp-test-submit-smoke`: `ok`, `readiness_ok`, `draft_created`, `ready_for_prepare`,
  `prepare_ok`, `confirmation_token_created`, `confirmation_token_consumed`, `submitted`,
  `gateway_called`, `idempotent_replay`, and `submit_result`.
- `ksef-mcp-remote-preflight`: `ok`, `transport`, `env`, `prod_sends_enabled`,
  `auth_configured`, `remote_oauth_configured`, `public_url`, `oauth_issuer`,
  `oauth_audience`, `oauth_jwks_url`, `oauth_required_scopes`, `http_transport_errors`,
  `local_config_check`, `server_started`, `network_used`, `oauth_network_used`,
  `ksef_touched`, `writes_files`, `secrets_included`, `errors`, `warnings`, and `next_steps`.

## Claude Desktop stdio smoke

Purpose: prove Claude Desktop can launch the same local stdio server that automated subprocess
tests already verify.

Preflight:

```bash
mkdir -p data
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-template --format markdown \
  > data/manual_smoke_evidence.md
cp seller_profile.example.yaml seller_profile.yaml
# Edit seller_profile.yaml and replace every REPLACE_WITH_* placeholder before preflight.
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-config-check
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-claude-config-preview
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-local-preflight \
  --seed docs/examples/first_standard_invoice_seed.example.json
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-stdio-smoke \
  --command uv \
  --arg=--directory \
  --arg /home/oleg/projects/personal_projects/ksef_mcp \
  --arg run \
  --arg ksef-mcp
```

Pass evidence from terminal:

- Config preview returns `ok=true`, `secrets_included=false`, `writes_files=false`,
  `network_used=false`, and does not include real KSeF tokens, NIPs, or REGON API keys.
- `seller_profile.yaml` has no copied `REPLACE_WITH_*` placeholders before local preflight.
- Local preflight returns `ok=true`, `network_used=false`, `ksef_touched=false`,
  `live_submit_attempted=false`, and `test_readiness_attempted=false`.
- `ok=true`
- `server_name="ksef-mcp"`
- `tool_names` contains `ksef_session_status`, `ksef_start_invoice_draft`,
  `ksef_prepare_invoice`, and `ksef_submit_invoice`
- `resource_uris` contains `ksef://fa3-schema`

After filling private notes, run:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-manual-smoke-evidence-check \
  --path data/manual_smoke_evidence.md
```

The evidence check should return `ok=true` and `violations=[]`. It is a conservative local scan for
obvious secret assignments, bearer tokens, private-key material, raw FA/UPO XML, and valid-looking
Polish NIP values; it does not replace manual review.

Manual client steps:

1. Add the generated redacted `config.mcpServers` block from `ksef-mcp-claude-config-preview` to
   `claude_desktop_config.json`.
2. Restart Claude Desktop.
3. Call `ksef_session_status`.
4. Confirm the response shows the intended TEST NIP, `env=test`, expected auth mode, and production
   sends disabled.

Do not mark the Claude Desktop stdio gate complete until the call from inside Claude Desktop
returns successfully.

## Live TEST readiness smoke

Purpose: prove the configured KSeF TEST token or certificate can authenticate against the current
official TEST environment and persist readiness for the same NIP/auth/API context used by prepare.

Command:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-readiness-smoke
```

If `KSEF_TEST_NIP` intentionally equals `KSEF_NIP`, use one of:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-readiness-smoke --use-real-nip-ack
```

or keep `KSEF_ALLOW_REAL_NIP_IN_TEST=true` in the environment.

Pass evidence:

- `ok=true`
- `test_connection.ok=true`
- `test_connection.authenticated=true`
- `session_status_after.test_ready=true`
- `session_status_after.env="test"`
- `session_status_after.prod_sends_enabled=false`

Capture any `warnings`, `sdk_version`, and `api_version` in private notes. If the command fails,
do not call `ksef_prepare_invoice`.

## Optional live TEST invoice send smoke

Purpose: prove the full TEST write path with real credentials: seed, draft, validation, prepare,
confirmation-token consumption, submit, ledger idempotency, and UPO metadata.

Preflight:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-first-draft-dry-run \
  --seed docs/examples/first_standard_invoice_seed.example.json
```

Required dry-run evidence:

- `ok=true`
- `ready_for_prepare=true`
- `missing_fields=[]`
- `blocking_errors=[]`
- `network_used=false`
- `real_ledger_touched=false`

Live TEST submit command:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-test-submit-smoke \
  --seed docs/examples/first_standard_invoice_seed.example.json \
  --confirm-submit-to-ksef-test
```

If `KSEF_TEST_NIP` equals `KSEF_NIP`, also pass `--use-real-nip-ack` or keep
`KSEF_ALLOW_REAL_NIP_IN_TEST=true`.

Pass evidence:

- `ok=true`
- `readiness_ok=true`
- `draft_created=true`
- `ready_for_prepare=true`
- `prepare_ok=true`
- `confirmation_token_created=true`
- `confirmation_token_consumed=true`
- `submitted=true`
- `gateway_called=true` unless `idempotent_replay=true`
- `submit_result.status` is accepted/submitted according to KSeF TEST response
- `submit_result.ksef_reference_number` or related TEST reference number is present
- `submit_result.upo_xml_is_untrusted=true` when UPO XML is returned

Record only redacted TEST reference numbers. Before retrying after a partial failure, inspect the
submission ledger so duplicate sends are avoided.

## Live HTTP OAuth smoke

Purpose: prove a hosted Streamable HTTP deployment is reachable through the chosen OAuth provider
and validates the client access token as a resource server.

Preflight:

1. Deploy with `MCP_TRANSPORT=http`.
2. Set `MCP_PUBLIC_URL`, `OAUTH_ISSUER`, `OAUTH_AUDIENCE`, `OAUTH_JWKS_URL`, and
   `OAUTH_REQUIRED_SCOPES`.
3. Keep `KSEF_ENV=test` and `KSEF_ALLOW_PROD=false`.
4. Before starting the hosted smoke, run the local no-network preflight:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-remote-preflight
```

Pass evidence:

- Remote preflight returns `ok=true`, `transport="http"`, `env="test"`,
  `remote_oauth_configured=true`, `server_started=false`, `network_used=false`,
  `oauth_network_used=false`, `ksef_touched=false`, `writes_files=false`, and
  `secrets_included=false`.
- Public HTTPS MCP endpoint is reachable at the configured URL.
- OAuth provider issues an OAuth bearer token whose `iss`, `aud`, signing key, expiry, issued-at,
  and scope satisfy the server settings.
- MCP client can complete OAuth login.
- `ksef_session_status` works remotely and does not expose secrets.
- `ksef_test_connection_check` succeeds remotely in TEST.
- A small TEST draft can be prepared only after readiness succeeds.

Do not expose this MCP server without OAuth. Authless remote mode is not appropriate for invoice
tools.

## Future FA(3) branch evaluation

Purpose: keep rare invoice branches schema-backed instead of guessing from partial examples.

Start a future branch only when there is a concrete user flow with source data and expected invoice
shape. Required implementation evidence:

- The field model represents the needed FA(3) branch without ad hoc string XML patches.
- Draft validation pushes back for every required fact, including currency, exchange rate,
  VAT basis, counterparty identity, dates, references, and branch-specific legal basis.
- The XML builder emits deterministic output.
- XSD-valid tests cover the branch.
- At least one negative test proves unsupported or ambiguous inputs are refused.

Do not mark a future FA(3) branch done from documentation alone; it needs draft validation,
deterministic builder output, and XSD-valid tests.
