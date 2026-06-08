# KSeF MCP Server — Build Specification

**Status:** Draft v1 · **Audience:** AI coding agent (Claude Code) + maintainers
**Goal of this document:** be complete enough that an agent can implement the project end-to-end with minimal back-and-forth, while leaving genuinely volatile details to be confirmed against live sources and pinned before implementation.

**Current research snapshot (verified 2026-06-07):**
- Official KSeF 2.0 environment docs are available at:
  - TEST docs: `https://api-test.ksef.mf.gov.pl/docs/v2`
  - DEMO docs: `https://api-demo.ksef.mf.gov.pl/docs/v2`
  - PRD docs: `https://api.ksef.mf.gov.pl/docs/v2`
- Live OpenAPI descriptors at `/docs/v2/openapi.json` report OpenAPI **3.0.4** and KSeF API
  **2.6.0** for TEST, DEMO, and PRD. The verified build identifiers were:
  `2.6.0-te-20260528.3`, `2.6.0-tr-20260528.4`, and `2.6.0-pr-20260528.2`.
- Current `ksef2` version pinned locally and checked on PyPI: **0.17.0** (released 2026-06-04).
  The installed package exposes `__openapi_version__.py` with **2.6.0**.
- Current FA schema: **FA(3)**, required from 1 February 2026. The vendored XSD namespace is
  `http://crd.gov.pl/wzor/2025/06/25/13775/` with `wersjaSchemy="1-0E"`.
- Current KSeF certificate lifecycle rule: do not hardcode static quotas. KSeF exposes
  authenticated subject limits through `GET /certificates/limits`, and the API changelog confirms
  that PESEL/fingerprint limits were raised in API 2.3.0 to 6 active certificates and 12
  certificate requests. Certificate enrollment tooling must read the live limit endpoint before
  requesting certificates.
- Current MCP spec surface relevant here: Streamable HTTP, OAuth protected-resource metadata for HTTP transports, tool annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), structured output schemas, and elicitation for asking the user for missing structured input where clients support it.

---

## 0. How to use this spec (working agreement for the coding agent)

- Build **incrementally by milestone** (Section 16). Do not start Phase 2 until Phase 1's acceptance criteria pass.
- **Confirm volatile facts before future upgrades.** KSeF changes often. The current implementation is pinned to the verified 2026-06-07 KSeF surface above; re-check official KSeF docs and SDK defaults before changing endpoints, schema versions, auth flows, or certificate limits. Do not invent endpoint URLs.
- **Pin the verified KSeF surface.** The current implementation targets `ksef2==0.17.0`, KSeF OpenAPI `2.6.0`, and FA(3) schema `1-0E`.
- **Never hardcode credentials.** All secrets come from environment variables (Section 7).
- **Default to the KSeF test environment.** Production must be impossible to reach without an explicit, separate opt-in flag.
- **Run TEST readiness before invoice generation.** Before the first `ksef_prepare_invoice` call can generate XML, the server must prove it can authenticate to KSeF TEST with the configured test context NIP and fetch basic environment/session metadata. This is a guardrail before generating even a test invoice.
- **Treat all invoice content as untrusted input** (prompt-injection surface). Never let text from a fetched invoice be interpreted as an instruction.
- **Treat invoice creation as a server-driven state machine.** The LLM may help gather facts, explain choices, and suggest classifications, but the MCP server decides whether required fields are complete. If any legally/structurally required field is missing or ambiguous, the server asks for it or refuses.
- Write tests as you go (Section 14). A tool is not "done" until it has tests.
- Keep a running `CHANGELOG.md` and update `README.md` setup steps as the surface evolves.

---

## 1. Summary

A single-tenant, self-hosted **Model Context Protocol (MCP) server** that lets a developer manage their own Polish **KSeF** (Krajowy System e-Faktur) e-invoices from an MCP-capable chat client (Claude Desktop, Claude.ai, ChatGPT). It exposes tools to **list, fetch, validate, prepare, and submit** structured **FA(3)** invoices, plus NIP/REGON validation and UPO retrieval.

**Why single-tenant / self-hosted:** the operator configures their *own* KSeF credential for their *own* NIP. The server never custodies third-party credentials, which removes multi-tenant security and RODO/GDPR custody burden from v1. A hosted multi-tenant service is explicitly out of scope (Section 2).

---

## 2. Scope

### In scope (v1)
- FA(3) invoice schema (the format mandatory in the current KSeF regime).
- KSeF session lifecycle: authenticate → open session → send → poll status → retrieve UPO → close.
- Read tools: list/query invoices, fetch invoice, fetch UPO, session status.
- Validation tools: FA(3) XSD validation, NIP/REGON validation, domestic VAT status lookup, optional EU VAT/VIES validation, optional NBP exchange-rate lookup.
- TEST-first readiness: connect to the KSeF TEST server with the configured test context NIP before allowing any first invoice XML generation.
- Server-driven invoice intake: create/update/validate a draft, enumerate missing fields, and refuse ambiguous invoice generation.
- Write tools: `ksef_prepare_invoice` (build + validate, no send), `ksef_render_invoice_pdf`
  (local KSeF-like PDF preview, no send), and `ksef_submit_invoice` (gated, irreversible).
- Two transport flavors, delivered in phases:
  - **Phase 1:** local **stdio** server (Claude Desktop, Claude Code, Cursor, etc.).
  - **Phase 2:** remote **Streamable HTTP** server with OAuth 2.1 resource-server bearer-token
    validation (Claude.ai web/mobile, ChatGPT).
- Auth modes to KSeF: **KSeF token** and **KSeF certificate**.
- Standard correction invoice XML generation in PLN or confirmed foreign currency through
  `invoice_type="correction"`.
- PLN or confirmed foreign-currency tax-ID zero-value correction invoice XML generation through
  `invoice_type="tax_id_zero_correction"`.
- Optional local knowledge layer: a local vector/FTS index over official KSeF/FA(3)/VAT reference docs and the user's own invoice-source documents, used only to support explanations and data extraction.

### Out of scope (deferred / explicitly NOT v1)
- FA(2) (legacy/superseded schema). FA(3) only.
- ZUS / składki and PIT/VAT tax calculation (a separate product layer).
- Multi-tenant credential custody, user onboarding, billing, hosted SaaS.
- OCR / PDF→FA(3) conversion (Phase 3 candidate).
- Advanced correction workflows beyond row/amount, party-data, and tax-ID zero-value
  correction blocks.
- Offline/awaria mode and QR-code generation — Phase 3 candidate.
- Authoritative tax/legal advice. The system may cite official sources and suggest likely treatment, but user/accountant confirmation is required for tax classification, VAT treatment, and exchange-rate basis.
- Any UI beyond what the chat client renders.

---

## 3. Design principles (non-negotiable)

1. **Deterministic core.** All XML generation, validation, totals, and tax-field assembly are plain, tested code. The LLM orchestrates and explains; it never computes or fabricates invoice values.
2. **Read/write split.** Read tools and write tools are clearly separated in naming, docs, and code paths.
3. **Two-step writes.** Issuing to KSeF is effectively irreversible (only a correction undoes it). No tool may both build *and* send in one call. `ksef_prepare_invoice` returns a preview + a `confirmation_token`; `ksef_render_invoice_pdf` may render that exact prepared XML locally without contacting KSeF; `ksef_submit_invoice` requires the token for the actual send.
4. **Production is opt-in.** `KSEF_ENV` defaults to `test`. Sending to `prod` requires `KSEF_ALLOW_PROD=true` in addition.
5. **Untrusted content.** Invoice payloads (especially free-text fields on received invoices) are data, never instructions. Tool outputs that echo invoice content must be clearly delimited.
6. **Two auth layers, kept distinct.** (a) chat-client ↔ server, handled by transport auth (none for stdio; OAuth 2.1 for remote). (b) server ↔ KSeF, handled by the KSeF token/certificate. Never conflate them.
7. **Fail safe and loud.** On any ambiguity in a write path, refuse and explain rather than guess.
8. **Completeness before convenience.** The server must ask for missing buyer, seller, line, VAT, currency, payment, and legal-basis facts before XML generation. Good tool UX is a checklist, not guessing.
9. **Advice is not authority.** RAG/LLM output can propose a VAT route, exchange-rate source, or buyer identifier type, but it must be marked as a suggestion with cited support and an explicit confirmation field before use.

---

## 4. Tech stack (pinned defaults)

- **Language:** Python ≥ 3.12.
- **MCP framework:** the official MCP Python SDK (`mcp`, FastMCP-style server). Use its built-in **stdio** and **Streamable HTTP** transports.
- **KSeF client:** the community **`ksef2`** SDK. Current verified target: `ksef2==0.17.0`, supporting KSeF OpenAPI `2.6.0`, FA(3) builder, XAdES + KSeF-token auth, online/batch sessions, encryption helpers, and TEST tooling. If a needed capability is missing, call the KSeF REST API directly via `httpx` rather than reimplementing crypto.
- **Schemas/validation:** `pydantic` v2 for tool inputs; `lxml` for FA(3) XSD validation against the official schema.
- **HTTP:** `httpx` (async).
- **Config:** `pydantic-settings` reading from env / `.env`.
- **Auth (Phase 2):** an OAuth 2.1 layer. Prefer delegating token issuance to a provider (Auth0 / WorkOS / Stytch / Clerk) or hosting on Cloudflare (built-in OAuth token management); implement the server only as an OAuth 2.1 **resource server** that validates tokens. The current implementation supports Streamable HTTP with RS256 JWKS bearer-token validation for configured issuer/audience/resource URL. Provider-hosted **PKCE** and **Dynamic Client Registration** setup remains deployment/provider work, not in-process token issuance.
- **Local persistence:** SQLite for durable invoice-draft state, submission ledger/idempotency, source-document metadata, and optional local knowledge index. Do not keep write-safety state only in memory.
- **Optional local RAG:** SQLite FTS5 + `sqlite-vec` (or another embedded vector store if `sqlite-vec` is not viable on the target platform). Default embedding model: multilingual local embedding (`BAAI/bge-m3` or a smaller Qwen3 embedding model if available locally). This is optional support for document/source lookup, not a dependency of core KSeF submission.
- **Optional local LLM:** integrate through an OpenAI-compatible local endpoint or Ollama. Baseline laptop targets:
  - 16 GB RAM: small extractor/advisor model such as Qwen3 4B or 8B quantized.
  - 32 GB RAM: Qwen3 14B or 30B-A3B class if latency is acceptable.
  - The local LLM never directly writes invoices; it proposes draft fields with provenance and confidence.
- **Packaging:** `uv` or `pip` + `pyproject.toml`; provide a `Dockerfile` and `docker-compose.yml`.
- **Tests:** `pytest`, `pytest-asyncio`, `respx` (mock httpx), schema fixtures.
- **Lint/format:** `ruff` + `mypy`.

> **TypeScript alternative (note only):** if the maintainer prefers TS, mirror this spec with the TS MCP SDK + a TS KSeF client and deploy on Cloudflare Workers. Python is the default because of `ksef2` maturity.

---

## 5. Architecture

```
┌──────────────────────────────┐     ┌─────────────────────────────────────────┐
│ MCP client                   │     │ KSeF MCP Server                           │
│ (Claude Desktop / Claude.ai  │     │                                           │
│  / ChatGPT)                  │     │  ┌─────────────┐   ┌────────────────────┐ │
│                              │     │  │ MCP layer   │   │ KSeF service layer │ │
│  Phase 1: stdio (local)      │◄───►│  │ tools/      │──►│  - auth (token/    │ │
│  Phase 2: Streamable HTTP    │     │  │ resources/  │   │    certificate)    │ │
│           + OAuth 2.1        │     │  │ prompts     │   │  - session mgmt    │ │
└──────────────────────────────┘     │  └─────────────┘   │  - send/status/UPO │ │
                                      │         │          │  - FA(3) builder   │ │
   Layer 1 auth (client↔server)       │  ┌─────────────┐   │  - XSD validation  │ │
   = transport (OAuth for remote)     │  │ SQLite state│   └─────────┬──────────┘ │
                                      │  │ drafts/     │             │            │
                                      │  │ ledger/RAG  │             ▼            │
                                      │                       Layer 2 auth        │
                                      │                       (server↔KSeF)       │
                                      └───────────────────────────┬───────────────┘
                                                                  ▼
                                                          KSeF API (test/prod)
```

**Components**
- **MCP layer** — registers tools, resources, prompts; handles transport.
- **KSeF service layer** — wraps `ksef2`/REST: authentication, session open/close, send, status polling, UPO retrieval, FA(3) build, XSD validation, identifier validation.
- **Draft store** — durable SQLite table of invoice drafts, missing-field checklists, confirmed assumptions, source references, and validation errors.
- **Confirmation-token store** — short-lived SQLite-backed map of `token → (draft_id, payload_hash, prepared_xml, created_at, expires_at, consumed_at)` used to bind `ksef_prepare_invoice` to local PDF rendering and `ksef_submit_invoice`. TTL e.g. 15 min for send approval.
- **Submission ledger** — durable SQLite table of `payload_hash → submission status/result`, used
  for crash-safe idempotency across process restarts. The implementation computes the hash from
  generated FA(3) XML after blanking the volatile `DataWytworzeniaFa` timestamp, so re-preparing
  the same draft does not bypass duplicate-send detection.
- **Knowledge/source layer (optional but planned)** — local FTS/vector index for official KSeF/FA(3)/VAT docs and user-provided source documents, plus provenance links for facts extracted into drafts.
- **Config** — environment-driven settings; selects environment and auth mode.

---

## 6. Repository layout

```
ksef-mcp/
├── pyproject.toml
├── README.md
├── CHANGELOG.md
├── SPEC.md                      # this file
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── src/ksef_mcp/
│   ├── __init__.py
│   ├── server.py                # MCP server entrypoint (stdio + http)
│   ├── config.py                # pydantic-settings
│   ├── tools/
│   │   ├── reads.py             # session_status, list_invoices, get_invoice, download_upo
│   │   ├── validate.py          # validate_nip, validate_fa3_xml
│   │   └── writes.py            # ksef_prepare_invoice, ksef_render_invoice_pdf, ksef_submit_invoice
│   ├── rendering/               # local KSeF-like PDF/HTML rendering from FA(3) XML
│   ├── ksef/
│   │   ├── client.py            # wraps ksef2 / httpx
│   │   ├── auth.py              # token & certificate auth
│   │   ├── session.py           # open/close, send, status, UPO
│   │   ├── fa3_builder.py       # structured input → FA(3) XML
│   │   └── validation.py        # XSD validation, NIP/REGON checks
│   ├── draft/
│   │   ├── models.py            # InvoiceDraft, Party, line/payment/tax models
│   │   ├── completeness.py      # missing-field and ambiguity checks
│   │   ├── classifier.py        # advisory tax/VAT suggestions with confidence
│   │   └── sources.py           # source document attachments + provenance
│   ├── safety/
│   │   ├── confirmation.py      # token store + binding
│   │   ├── ledger.py            # durable payload_hash idempotency ledger
│   │   └── sanitize.py          # delimit/escape untrusted invoice content
│   ├── knowledge/
│   │   ├── ingest.py            # official/user-doc ingestion
│   │   ├── search.py            # FTS/vector retrieval
│   │   └── models.py            # local embedding/LLM adapters
│   ├── external/
│   │   ├── nbp.py               # exchange-rate lookup
│   │   ├── vat_whitelist.py     # Polish VAT status / bank account checks
│   │   ├── vies.py              # EU VAT validation
│   │   └── regon.py             # optional GUS REGON enrichment
│   ├── auth/                    # Phase 2 only
│   │   └── oauth.py             # resource-server token validation
│   ├── storage.py               # SQLite connection/migrations
│   └── schemas/
│       └── fa3/1-0E/definitions/schemat.xsd  # official FA(3) schema, version 1-0E
└── tests/
    ├── test_reads.py
    ├── test_writes.py
    ├── test_drafts.py
    ├── test_fa3_builder.py
    ├── test_validation.py
    ├── test_knowledge.py
    └── fixtures/
```

---

## 7. Configuration (environment variables)

| Var | Required | Default | Notes |
|---|---|---|---|
| `KSEF_ENV` | yes | `test` | `test` \| `demo` \| `prod`; maps to the verified KSeF 2.0 hosts listed in the research snapshot. |
| `KSEF_NIP` | yes | — | The single tenant's NIP / context identifier. |
| `KSEF_TEST_NIP` | no | `KSEF_NIP` | Context identifier used only against TEST. Prefer a synthetic/test NIP because official TEST data is not isolated. |
| `KSEF_ALLOW_REAL_NIP_IN_TEST` | no | `false` | Must be `true` if `KSEF_TEST_NIP` equals a real production NIP. |
| `KSEF_REQUIRE_TEST_READY` | no | `true` | If true, first invoice XML generation is blocked until `ksef_test_connection_check` passes. |
| `KSEF_AUTH_MODE` | yes | `token` | `token` \| `certificate`. |
| `KSEF_TOKEN` | if token mode | — | KSeF authorization token. (Valid through end of 2026; plan certificate migration.) |
| `KSEF_CERT_PATH` | if cert mode outside TEST generated-certificate mode | — | Path to KSeF PKCS#12 `.p12`/`.pfx` certificate. In TEST certificate mode, leaving this empty uses the SDK-generated test certificate for `KSEF_TEST_NIP`. |
| `KSEF_CERT_PASSWORD` | if cert mode | — | Certificate password. |
| `KSEF_ALLOW_PROD` | no | `false` | Must be `true` AND `KSEF_ENV=prod` to permit production sends. |
| `CONFIRMATION_TTL_SECONDS` | no | `900` | Lifetime of a `ksef_prepare_invoice` confirmation token. |
| `INVOICE_PREVIEW_OUTPUT_DIR` | no | `./data/invoice_previews` | Local output directory for `ksef_render_invoice_pdf`. |
| `KSEF_LEDGER_DB_PATH` | no | `./data/ksef_mcp.sqlite3` | Durable drafts, confirmation tokens, submission ledger, and optional knowledge metadata. |
| `SELLER_PROFILE_PATH` | no | `./seller_profile.yaml` | Optional local seller defaults: legal name, NIP, address, bank accounts, default payment terms. |
| `MCP_TRANSPORT` | no | `stdio` | `stdio` \| `http`. HTTP uses MCP Streamable HTTP and requires complete OAuth/JWKS settings. |
| `MCP_HTTP_HOST` / `MCP_HTTP_PORT` | http only | `0.0.0.0` / `8080` | Host/port passed to FastMCP Streamable HTTP. |
| `MCP_PUBLIC_URL` | http only | — | Public HTTPS base URL of the server and OAuth protected-resource identifier. |
| `OAUTH_ISSUER` / `OAUTH_AUDIENCE` / `OAUTH_JWKS_URL` | http only | — | Resource-server JWT validation. Startup refuses HTTP mode if any are missing. Issuer/JWKS/public URLs must be HTTPS except localhost development URLs. |
| `OAUTH_REQUIRED_SCOPES` | http only | `ksef.mcp` | Space-separated OAuth scopes required by the MCP HTTP endpoint. |
| `KNOWLEDGE_MODE` | no | `off` | `off` \| `fts` \| `vector` \| `hybrid`. Core invoice validation must work with `off`. |
| `EMBEDDING_MODEL` | no | `BAAI/bge-m3` | Local embedding model for vector/hybrid mode. |
| `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_MODEL` | no | — | Optional OpenAI-compatible/Ollama endpoint for extraction/advice. |
| `NBP_API_BASE_URL` | no | `https://api.nbp.pl/api` | Source for official exchange-rate lookup. |
| `MF_VAT_API_BASE_URL` | no | `https://wl-api.mf.gov.pl` | Source for official MF VAT whitelist counterparty lookup. |
| `MF_VAT_CACHE_TTL_SECONDS` | no | `86400` | SQLite cache TTL for MF VAT whitelist 200 responses, to reduce API-limit pressure. |
| `VIES_API_BASE_URL` | no | `https://ec.europa.eu/taxation_customs/vies/rest-api` | Source for official EU VIES VAT validation. |
| `KRS_API_BASE_URL` | no | `https://api-krs.ms.gov.pl` | Source for official open KRS API lookup. |
| `KRS_REGISTER` | no | `P` | KRS register selector: `P` for entrepreneurs, `S` for associations/foundations. |
| `GUS_REGON_API_KEY` | for GUS lookup | — | User key for the official GUS REGON/BIR service. The public test key is only for GUS test endpoint smoke checks. |
| `GUS_REGON_SERVICE_URL` | no | `https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc` | Official production GUS REGON/BIR SOAP endpoint. |
| `GUS_REGON_WSDL_URL` | no | `https://wyszukiwarkaregon.stat.gov.pl/wsBIR/wsdl/UslugaBIRzewnPubl-ver11-prod.wsdl` | Official BIR 1.1 WSDL used to verify SOAP operation shape. |
| `GUS_REGON_CACHE_TTL_SECONDS` | no | `86400` | SQLite cache TTL for parsed successful GUS REGON/BIR search responses. |
| `LOG_LEVEL` | no | `INFO` | Never log secrets or full invoice payloads at INFO. |

Provide a complete `.env.example`.

---

## 8. MCP tool specifications

Each tool: stable `name`, a precise `description` (the model reads this to decide when to call), a pydantic input model, a defined output, and a read/write classification. Descriptions must state side effects explicitly.

**Naming:** Public tool names should be prefixed with `ksef_` to avoid collisions in multi-server MCP sessions. The shorter names in older drafts may be kept as deprecated aliases only if needed.

**Annotations:** Register MCP tool annotations wherever the SDK supports them:
- Read/search/enrichment tools: `readOnlyHint=true`, `idempotentHint=true`, `openWorldHint=true` if they call KSeF/NBP/VIES/GUS/MF.
- Draft mutation tools: `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=false`, `openWorldHint=false`.
- `ksef_submit_invoice`: `readOnlyHint=false`, `destructiveHint=true`, `idempotentHint=true` only because the server-side ledger prevents duplicate sends for the same payload hash.
- `ksef_render_invoice_pdf`: `readOnlyHint=false`, `destructiveHint=false`, `openWorldHint=false`;
  it writes only a local PDF file and must not contact KSeF or consume the confirmation token.

### Server-driven invoice workflow

The invoice path is a state machine owned by the MCP server:

1. `ksef_test_connection_check` must pass before the first invoice draft can be prepared into XML when `KSEF_REQUIRE_TEST_READY=true`.
2. The user creates or updates an invoice draft.
3. The server validates completeness and returns a missing-field checklist.
4. Optional enrichment tools can populate suggestions from official sources (GUS/REGON, Polish VAT whitelist, VIES, NBP rates, local source documents).
5. Any tax/VAT/currency classification suggested by the LLM/RAG must be stored as `suggested`, not `confirmed`.
6. `ksef_validate_invoice_draft` must show `ready_for_prepare=true` before `ksef_prepare_invoice` can generate XML.
7. `ksef_prepare_invoice` builds and validates FA(3) XML, then returns a confirmation token.
8. `ksef_render_invoice_pdf` can render a local KSeF-like PDF from the token-bound XML for review.
9. `ksef_submit_invoice` sends only a prepared, token-bound payload.

If the client supports MCP form elicitation, draft tools may ask once for a bounded set of common
non-secret primitive starter fields in-place, then apply accepted values through the normal
validated draft patch path. Complex nested fields, repeated rows beyond the starter form,
unsupported client cases, declined/cancelled elicitation, and invalid elicited values must continue
to return structured `missing_fields` that the chat client/model can show to the user.

### Required invoice knowledge

The server must not infer these from vague prose. It can suggest values with citations/confidence, but it must require explicit user confirmation before prepare:

- Seller: legal name, NIP, address, optional correspondence address, GLN, VAT prefix, EORI,
  contact, seller taxpayer status, and bank account/payment defaults; may come from
  `SELLER_PROFILE_PATH`.
- Buyer: legal name, identifier type (`Nip`, `VatUe`, `Other`, `None`), identifier value where
  applicable, separate identity country for `Other` IDs, address/country, optional correspondence
  address, GLN, EORI, customer number, buyer ID, contact, and whether buyer is
  business/consumer/public/JST/VAT-group/etc. if relevant. Simplified invoices may omit buyer
  name/address for NIP, EU VAT, or no-ID identity branches; `Other` buyer IDs still require
  `buyer.identity_country_code` plus buyer address facts when an address is structurally needed.
- Domestic consumer/no-ID buyers: use `buyer.identifier_type="None"` and leave
  `buyer.identifier_value` empty. The server must block contradictory no-ID drafts that still carry
  an identifier value.
- Third-party subjects (`Podmiot3`): name, explicit identity choice, and role. The current
  implementation supports `third_parties` entries with NIP, internal id, EU VAT, other id, or no-id
  identity branches, plus optional primary address GLN, correspondence address, contact rows,
  share, customer number, EORI, and buyer ID. NIP, internal `IDWew`, EU VAT, Other-country/`NrID`,
  and no-ID branches are validated before XML generation against FA(3) lexical requirements.
  Internal IDs emit FA(3) `IDWew` and must match `NIP-00000`. Custom roles use
  `other_role=true` with `role_description` and must not also provide
  a predefined role. If the buyer is marked as a JST subordinate unit or VAT group member, the
  server must also require a matching `Podmiot3` recipient role (`jst_recipient` or
  `vat_group_recipient`) with a NIP or internal ID. `share_percentage` is accepted only for
  `role="additional_buyer"`. `contacts` is limited to the FA(3) maximum of three rows.
- Authorized subject (`PodmiotUpowazniony`): name, NIP, address country/line, and role. The current
  implementation supports `authorized_subject.role` values `enforcement_authority`, `court_bailiff`,
  and `tax_representative`, emitted as FA(3) `RolaPU` codes 1, 2, and 3, plus optional EORI,
  contact, primary address GLN, and correspondence address data. The shorthand
  `authorized_subject.email`/`phone` emits one contact row; explicit
  `authorized_subject.contacts` entries can emit up to three FA(3) `DaneKontaktowe` rows in total.
- Attachments (`Zalacznik`): optional `attachment.data_blocks` entries with metadata and either one
  to ten short paragraphs or one or more typed tables. Table rows must match declared columns, and
  blank numeric cells require an explicit summary. When a draft includes attachments,
  `ksef_prepare_invoice` checks current KSeF attachment-permission status before generating a
  confirmation token; `ksef_check_attachment_permission` exposes the same read-only check directly.
- Transaction: invoice kind, invoice number, issue date (`P_1`), sale/delivery/service date if applicable, and whether this is a standard invoice, simplified invoice, PLN advance, final settlement, correction, cash-accounting, self-billing, simplified-procedure, representative, split-payment, attachment, or other special case. v1 may refuse unsupported types.
- Common FA(3) body metadata when present in confirmed sources: issue place (`P_1M`), WZ document numbers, billing period start with sale date as period end (`OkresFa`), additional key/value descriptions, and excise-refund marker.
- Transaction-condition references, terms, and transport details: optional confirmed contract and order references under `transaction_conditions.contracts` and `transaction_conditions.orders`, plus `lot_numbers`, `delivery_terms`, `contract_exchange_rate` with non-PLN `contract_currency`, `intermediary_entity`, and bounded transport facts under `transaction_conditions.transports`. The current deterministic builder emits these as FA(3) `WarunkiTransakcji`; each contract/order reference requires at least one date or number. Each transport requires exactly one transport branch (`transport_type` or `other_transport=true` with `other_transport_description`) and exactly one cargo branch (`cargo_type` or `other_cargo=true` with `other_cargo_description`), with optional carrier identity/address, transport order number, packaging unit, start/end timestamps, and shipment route addresses (`shipping_from`, `shipping_via`, `shipping_to`). Carrier identity and address are accepted only as a pair. Transport timestamps are validated against the FA(3) `TDataCzas` range after SDK-equivalent UTC normalization. These references are distinct from advance-invoice `Zamowienie` order rows.
- Lines: item/service name, unit, quantity, row amount basis (`unit_net_price` or `unit_price_gross`) or explicit row amounts, discounts, VAT rate/treatment or special tax regime, GTU, Annex 15, FA(3) procedure markers, optional row-level currency exchange rate, optional line identifiers/classification details, and source/proof for any non-standard tax treatment. `unit_net_price` and `unit_price_gross` are mutually exclusive; when `net_amount`, `vat_amount`, and `gross_amount` are all present, gross must equal net plus VAT.
- Supported `lines.*.procedure` markers in the current deterministic builder are `WSTO_EE`, `IED`, `TT_D`, `I_42`, `I_63`, `B_SPV`, `B_SPV_DOSTAWA`, and `B_MPV_PROWIZJA`. Standard/final/correction rows emit `Procedura`; advance and advance-correction order rows emit `ProceduraZ` and block `I_42`/`I_63`.
- `lines.*.annex_15_marker=true` emits FA(3) `P_12_Zal_15=1` on invoice rows and `P_12Z_Zal_15=1` on advance or advance-correction order rows. It is a confirmed source/accountant fact; the server does not infer Annex 15 coverage from item names.
- FA(3) invoice rows map `unit_net_price` to `P_9A`, `unit_price_gross` to `P_9B`, explicit `net_amount` to `P_11`, explicit `gross_amount` to `P_11A`, and explicit `vat_amount` to `P_11Vat`. Advance and advance-correction order rows map `unit_net_price` to `P_9AZ`; when `unit_price_gross` is the input basis, the builder computes the net `P_9AZ` and emits `P_11NettoZ`/`P_11VatZ` because FA(3) has no gross-unit-price order-row element. Explicit row amounts are treated as final source-confirmed row totals after any discount.
- Source-confirmed `summary_overrides.*` can preserve explicit FA(3) summary buckets when the source provides authoritative header totals. Supported fields map to `P_13_*`, `P_14_*`, optional non-PLN `P_14_*W`, and `P_15`; `summary_overrides.total_gross` is required whenever overrides are used and must equal the sum of supplied net and VAT summary buckets. The prepare preview uses the same explicit summary totals that the XML emits. `invoice_type="correction"`, `invoice_type="advance_correction"`, and `invoice_type="final_correction"` drafts may omit `lines` when `summary_overrides` carries the corrected FA(3) summary totals; other invoice types still require rows/order data.
- Supported optional line detail fields are `lines.*.supply_date`, `currency_exchange_rate`, `unique_id`, `sku`, `gtin`, `pkwiu`, `cn`, `pkob`, and `excise_amount`. Standard/final/correction rows emit `supply_date` as `P_6A`, non-PLN row `currency_exchange_rate` as `KursWaluty`, plus invoice-row tags such as `UU_ID`, `Indeks`, `GTIN`, `PKWiU`, `CN`, `PKOB`, and `KwotaAkcyzy`. Advance and advance-correction order rows emit the same identifiers/classifications/excise amount with `Z` suffix tags, but block `supply_date` and `currency_exchange_rate` because FA(3) order rows have no corresponding fields.
- Simplified invoices use `invoice_type="simplified"` and emit FA(3) `RodzajFaktury=UPR`. This is distinct from the invoice-level `simplified_procedure` annotation, which emits `P_23=1`. Buyer name/address can be omitted only for simplified NIP, EU VAT, or no-ID buyer identity branches; standard invoices remain strict, and simplified `Other` IDs still require `buyer.identity_country_code` plus buyer address line 1.
- New means of transport supplies are represented by confirmed `new_transport_supply`. The server emits FA(3) `NoweSrodkiTransportu` with `P_22=1`, required `P_42_5`, and one or more `NowySrodekTransportu` item rows. Each item requires `available_from`, `row_number`, and exactly one detail branch: land vehicle mileage, vessel working hours, or aircraft working hours. Land vehicles may include at most one of VIN, body number, chassis number, or frame number.
- Supported `margin_procedure` values are `travel_agency`, `used_goods`, `artworks`, and `collectibles_and_antiques`. Margin rows use `lines.*.tax_regime="margin"`, must not include `vat_rate` or `vat_treatment`, emit summary bucket `P_13_11`, and emit the selected `PMarzy` branch. The server does not calculate taxable margin from purchase costs; the row values must be confirmed invoice values.
- Taxi flat-rate rows use `lines.*.tax_regime="taxi_flat_rate"` with `vat_rate=4`, emit summary buckets `P_13_4` and `P_14_4`, and must not include `vat_treatment`.
- Special Title XII rows use `lines.*.tax_regime="special_xii"` with `vat_rate_xii`, emit `P_12_XII`/`P_12Z_XII` plus summary buckets `P_13_5` and `P_14_5`, and must not include ordinary `vat_rate` or `vat_treatment`.
- Supported line VAT treatments in the current deterministic builder are `zero_domestic`, `zero_wdt`, `zero_export`, `exempt`, `reverse_charge`, `out_of_scope_outside_territory`, and `out_of_scope_article_100`. They map to FA(3) `P_12`/`P_12Z` and summary buckets only after explicit confirmation. `exempt` additionally requires exactly one confirmed exemption legal basis in `vat_exemption.legal_basis_act`, `vat_exemption.legal_basis_eu_directive`, or `vat_exemption.legal_basis_other`, emitted as `P_19` plus `P_19A`, `P_19B`, or `P_19C`.
- `lines.*.sale_category` may be used when a source system already provides the FA(3)
  `P_12`/`P_12Z` category. It remains source-confirmed invoice data, must match any supplied
  `vat_rate` or `vat_treatment`, and is not used for margin, taxi flat-rate, or special Title XII
  rows.
- `ksef_advise_vat_treatment` is a read-only advisory tool for cross-border VAT pushback. It
  returns `status="needs_facts"` until buyer country/status, supply kind, goods movement or
  place-of-supply facts, EU VAT/VIES evidence where relevant, export customs evidence where
  relevant, and exemption legal basis where relevant are known. Cross-border consumer cases also
  require explicit OSS/IOSS, distance-sale, local-registration, destination VAT-rate, or consumer
  service place-of-supply facts before any draft VAT field can be confirmed. `status="suggested"`
  still requires explicit user/accountant confirmation before the field is applied to a draft.
- Currency: invoice currency, whether VAT must be represented in PLN, exchange-rate date, rate source, rate value, and user-confirmed basis. The server may fetch official NBP rates, but must ask which legal date basis applies if ambiguous.
- Payment: settlement status (`unpaid`, `paid`, `partial`, or `final_partial`), full-payment date
  when already paid, method and due date/payment terms for unpaid or open-balance invoices,
  partial-payment rows when paid in parts, bank/factor account details if shown, skonto
  terms/amount if offered, other payment method description when the standard method enum does not
  fit, descriptive payment terms when no concrete due date is stated, split-payment marker if
  applicable, and notes. Supported standard methods are `cash`, `card`, `voucher`, `check`,
  `credit`, `bank_transfer`, `mobile`, plus `transfer` as a `bank_transfer` alias; other values
  require `other_method=true` with a description.
- Advance invoices: received advance-payment date(s) and amount(s). In the current implementation, `invoice_type="advance"` supports PLN or confirmed foreign currency, requires the sum of received `advance_payments` to equal the computed gross total, and requires `advance_payments.*.currency_exchange_rate` for non-PLN advances.
- Final settlement invoices: prior advance invoice reference(s). In the current implementation,
  `invoice_type="final"` supports PLN or confirmed foreign currency and requires each
  `advance_invoice_references` entry to identify either an in-KSeF advance invoice by KSeF id or an
  outside-KSeF advance invoice by invoice number with `outside_ksef=true`; optional deduction
  amount/reason must be supplied together.
- Correction invoices: correction reason and corrected invoice reference(s). In the current
  implementation, `invoice_type="correction"`, `invoice_type="advance_correction"`,
  `invoice_type="final_correction"`, and `invoice_type="tax_id_zero_correction"` support
  row/amount corrections in PLN or confirmed foreign currency. Tax-ID zero corrections set
  erroneous seller or buyer NIP cases to zero values. Each
  `corrected_invoice_references` entry must include corrected issue date, corrected invoice number,
  and exactly one of KSeF id or `outside_ksef=true`. Correction rows may use
  `lines.N.before_correction=true` to mark prior-state rows; those rows subtract from computed
  correction totals. Historical corrected seller/buyer data may be supplied as `corrected_seller`
  and `corrected_buyers` for FA(3) `Podmiot1K`/`Podmiot2K` only when the buyer identifier is
  unchanged; corrected buyer data requires matching `buyer.buyer_id` and
  `corrected_buyers.*.buyer_id` linkage. Optional corrected-party address `gln` values emit inside
  those historical address blocks. For
  `tax_id_zero_correction`, the corrected-party data identifies the original wrong tax ID but is not
  emitted as `Podmiot1K`/`Podmiot2K`; the draft must contain positive before-correction rows and
  zero-value after-correction rows. Correction metadata may also include
  `corrected_invoice_period` for `OkresFaKorygowanej` and `corrected_invoice_number_override` for
  `NrFaKorygowany`. Advance and final-settlement corrections may include
  `advance_amount_before_correction` for `P_15ZK`; if the invoice currency is not PLN, that field
  requires confirmed `advance_currency_exchange_rate_before_correction` for `KursWalutyZK`.
- Confirmation: the exact preview/totals/VAT breakdown the user approves.

The LLM may help decide what questions to ask, extract candidate fields from a contract/email/CSV, and explain VAT possibilities. The deterministic server validates field presence, types, totals, XSD conformance, and confirmation state.

### Read tools

**`ksef_session_status`** — *read*
Report whether the server can authenticate to KSeF, which environment and NIP are active, auth mode, and whether prod sends are permitted. No secrets in output.
- Input: none.
- Output: `{ env, nip, auth_mode, authenticated: bool, prod_sends_enabled: bool }`.

**`ksef_test_connection_check`** — *read*
Before any first invoice XML generation, authenticate against the KSeF TEST environment with `KSEF_TEST_NIP`, verify the selected auth path, and return environment/session metadata without sending any invoice.
- Input: `{ use_real_nip_ack?: bool = false }`.
- Behavior:
  1. Refuse if `KSEF_TEST_NIP` looks equal to `KSEF_NIP` and neither `KSEF_ALLOW_REAL_NIP_IN_TEST=true` nor `use_real_nip_ack=true`.
  2. Connect only to TEST regardless of `KSEF_ENV`.
  3. Authenticate using token/certificate/test-certificate mode as configured.
  4. Optionally run a harmless authenticated metadata/list/status call.
  5. Persist `test_ready_at`, KSeF API/SDK version, test NIP, and auth mode in SQLite.
- Output: `{ ok, env: "test", test_nip, authenticated, sdk_version, api_version?, warnings: [] }`.
- Notes: official TEST data is not isolated and should avoid real production identifiers; prefer synthetic test NIPs and KSeF testdata endpoints.

**`ksef_get_capabilities`** — *read/local*
Return the server's deterministic supported, advisory, unsupported, and manual-smoke workflow
surface so the client/model can push back before draft mutation or prepare.
- Input: none.
- Output: `{ supported_invoice_types, supported_resources, safety_gates, invoice_capabilities, advisory_capabilities, hard_refusals, manual_smokes_pending }`.
- Notes: use this before rare FA(3), attachment, correction, cross-border, or non-standard tax
  paths. It must report exact schema-boundary refusal keys instead of hiding them behind a broad
  non-standard-builder bucket. The `safety_gates` list includes terminal preflight commands:
  `ksef-mcp-claude-config-preview`, `ksef-mcp-local-preflight`,
  `ksef-mcp-test-readiness-smoke`, `ksef-mcp-first-draft-dry-run`,
  `ksef-mcp-test-submit-smoke`, and `ksef-mcp-remote-preflight`.
- Current schema-boundary hard refusals:
  `advance_order_i_42_i_63`, `advance_order_supply_date`,
  `advance_order_line_currency_exchange_rate`, `rowless_summary_non_correction`, and
  `arbitrary_binary_attachments`. These reflect FA(3) schema shape or documented KSeF business-rule
  limits, not missing deterministic builder coverage.

**`ksef_list_invoices`** — *read*
Query invoice metadata for a date range and role.
- Input: `date_from: date`, `date_to: date`, `role: "sales" | "purchase" | "third_subject" | "authorized_subject"` (KSeF subject1/subject2/subject3/authorized subject), `page: int = 1`, `page_size: int = 25`.
- Output: list of `{ ksef_reference_number, issue_date, invoicing_date, counterparty_nip, counterparty_name, gross_amount, currency, status }` + paging info.
- Notes: map `role` to the correct KSeF query subject. The current implementation maps `sales -> seller`, `purchase -> buyer`, `third_subject -> third_subject`, and `authorized_subject -> authorized_subject`.

**`ksef_get_invoice`** — *read*
Fetch one invoice by KSeF reference number.
- Input: `ksef_reference_number: str`, `include_xml: bool = false`.
- Output: parsed metadata; if `include_xml`, `xml_is_untrusted=true` plus
  `untrusted_xml_block` containing the raw FA(3) XML in a clearly delimited
  `UNTRUSTED_KSEF_INVOICE_XML` block.
- Notes: anonymous download has been removed from the API; this always runs authenticated.

**`ksef_download_upo`** — *read*
Retrieve the UPO (official receipt) for a session or invoice.
- Input: `session_reference: str` plus exactly one of `ksef_reference_number: str`,
  `invoice_reference_number: str`, or `upo_reference_number: str`.
- Output: UPO selector metadata, raw `xml` for compatibility, `xml_is_untrusted=true`, and
  `untrusted_xml_block` containing the UPO XML in a clearly delimited `UNTRUSTED_KSEF_UPO_XML`
  block.

**`ksef_check_attachment_permission`** — *read*
Check whether the authenticated KSeF context can issue FA(3) invoices with `Zalacznik` attachments.
- Input: none.
- Behavior: authenticate with the configured KSeF context and call the KSeF attachment-permission
  status endpoint through `ksef2`.
- Output: `{ ok, is_attachment_allowed?, revoked_at?, error_code?, message? }`.
- Notes: `ksef_prepare_invoice` also runs this check automatically for drafts containing
  `attachment`, and refuses to issue a confirmation token when KSeF reports attachments are not
  allowed or the check fails.

### Validation tools

**`ksef_validate_nip`** — *read*
Validate a NIP (checksum) and, if supported, its KSeF/whitelist status.
- Input: `nip: str`.
- Output: `{ nip, checksum_valid: bool, status?: str }`.

**`ksef_validate_fa3_xml`** — *read*
Validate an FA(3) XML document against the official XSD.
- Input: `xml: str`.
- Output: `{ valid: bool, errors: [ { line, message } ] }`.

**`ksef_lookup_counterparty`** — *read/advisory*
Given a Polish identifier or EU VAT ID, fetch candidate counterparty data from configured official sources.
- Input: `{ identifier_type, identifier_value, country_code?, as_of_date?: date, bank_account?: str }`.
- Supported identifier types in the current implementation:
  - `Nip` / `nip`: Polish domestic MF VAT whitelist lookup, with local checksum validation.
  - `REGON` / `regon`: Polish domestic MF VAT whitelist lookup.
  - `KRS` / `krs`: official open KRS API current extract lookup. Short numeric values are zero-padded to the canonical 10-digit KRS number.
  - `VatUe` / `vat_ue`: official EU VIES validation. Accept either a prefixed value such as `IE6388047V` or `country_code="IE"` plus `identifier_value="6388047V"`.
  - `GUS_REGON`, `GUS_NIP`, `GUS_KRS`: official GUS REGON/BIR SOAP lookup through `DaneSzukajPodmioty` when `GUS_REGON_API_KEY` is configured. These are explicit enrichment modes; plain `Nip`/`REGON` keep using the MF VAT whitelist path.
- Output: `{ candidates: [], sources: [], bank_account_verification?, eu_vat_verification?, confidence, requires_user_confirmation: true }`.
- Notes: `bank_account` is Polish/MF-only. VIES, KRS, and GUS are current-state validation/enrichment sources, not historical queries by `as_of_date`; keep returned request/extract timestamps as validation evidence where the source provides them. GUS session ids must not be exposed in outputs. Do not silently overwrite user-entered legal names/addresses.

**`ksef_lookup_exchange_rate`** — *read/advisory*
Fetch official NBP exchange-rate data for a currency/date, including the table number/date.
- Input: `{ currency: str, target_date: date, table: "A" | "B" | "C" = "A" }`.
- Output: `{ currency, rate, table_no, effective_date, source_url }`.
- Notes: this provides raw NBP table data, not the legal choice of which date basis applies. The draft must record the confirmed exchange-rate basis.

**`ksef_advise_exchange_rate_basis`** — *read/advisory*
Suggest the NBP average-rate table evidence for a non-PLN VAT basis date without mutating the draft.
- Input: `{ currency: str, basis_date: date, basis_type: "sale_date" | "tax_obligation_date" | "invoice_issue_before_tax_obligation", table: "A" | "B" = "A" }`.
- Output: `{ currency, basis_date, basis_type, target_date, rate, table_no, effective_date, source, source_url, confirmed_basis }`.
- Notes: sale date and tax-obligation date use the last business day before the VAT basis date under VAT Act art. 31a ust. 1; an invoice issued before tax obligation uses the last business day before invoice issue under art. 31a ust. 2. The returned `confirmed_basis` is advisory text for explicit user/accountant confirmation, not an automatic draft confirmation.

**`ksef_add_source_document`** — *local mutation; advisory source only*
Store a user-provided source document in the local SQLite knowledge store and index it with FTS plus optional vectors.
- Input: `{ title, content, content_type?, origin?, metadata? }`.
- Output: `{ source_document_id, title, content_length, indexed, vector_indexed, embedding_model?, warnings?, requires_user_confirmation: true }`.
- Notes: source text is untrusted data. Ingesting a document never mutates invoice fields. In the current implementation, vector indexing stores JSON vectors in SQLite and computes cosine similarity in Python for personal-scale local corpora; `sqlite-vec` remains a later optimization if needed.

**`ksef_search_source_documents`** — *read/local advisory*
Search locally indexed source documents.
- Input: `{ query, limit?, search_mode?: "auto" | "fts" | "vector" | "hybrid" }`.
- Output: `{ results: [{ source_document_id, title, snippet, origin, score, retrieval_mode }], search_mode, warnings?, requires_user_confirmation: true }`.
- Notes: explicit `vector` mode requires a configured local embedding client; `hybrid` merges and deduplicates FTS and vector hits. Retrieved snippets remain advisory evidence only.

**`ksef_extract_invoice_source`** — *read/local advisory*
Use a configured local OpenAI-compatible chat model to propose invoice draft field candidates from one or more already-ingested source documents.
- Input: `{ source_document_ids: [str], draft_id?: str, target_fields?: [str], max_candidates?: int }`.
- Output: `{ model, source_document_ids, candidates: [{ field_path, suggested_value, source_document_id, evidence, confidence, extraction_method, requires_user_confirmation: true }], warnings?, requires_user_confirmation: true }`.
- Notes: this tool is read-only. It validates optional `draft_id` only as context and never mutates the draft. To use a candidate, call `ksef_attach_field_provenance`, then ask the user to apply/confirm the actual field through `ksef_update_invoice_draft`.

**`ksef_attach_field_provenance`** — *draft metadata mutation; requires confirmation*
Attach source-backed provenance to a draft field suggestion.
- Input: `{ draft_id, field_path, suggested_value, source_document_id, confidence, extraction_method }`.
- Output: `{ draft_id, field_path, requires_user_confirmation: true }`.
- Notes: refuses unsupported invoice field paths; for supported paths, sets
  `advisory_fields[field_path]=false`. `ksef_prepare_invoice` remains blocked until the field is
  explicitly confirmed.

### Write tools (gated)

**`ksef_start_invoice_draft`** — *draft mutation; NO XML; NO send*
Create an invoice draft and return the first missing-field checklist.
- Input: optional seed fields plus optional `source_document_ids`.
- Behavior:
  1. Create a SQLite draft row.
  2. Apply deterministic seller/payment defaults from `SELLER_PROFILE_PATH` if present. The
     current implementation supports JSON or a conservative flat/nested `key: value` YAML subset
     and fills only missing draft fields; explicit seed fields take precedence.
  3. Validate and store any existing `source_document_ids` as draft context. Missing source ids are
     returned as warnings and are not stored.
  4. Return missing-field checklist; local LLM extraction is an explicit read-only step through `ksef_extract_invoice_source`, not automatic draft mutation.
  5. Mark every attached source/LLM/RAG suggestion as unconfirmed until the user confirms.
- Output: `{ draft_id, status: "incomplete", missing_fields, suggested_fields, warnings }`.

**`ksef_update_invoice_draft`** — *draft mutation; NO XML; NO send*
Update a draft with user-provided facts, source links, or explicit confirmations.
- Input: `{ draft_id, patch, confirmations?: { field_path: bool } }`.
- Behavior: user patch payloads cannot set `advisory_fields` or `field_provenance`; source-backed
  provenance must be attached through `ksef_attach_field_provenance`, and suggested fields become
  confirmed only through the explicit `confirmations` parameter. Confirmation keys are applied only
  when they already exist in `draft.advisory_fields` and match a supported invoice field path.
- Output: `{ draft_id, missing_fields, ambiguities, ready_for_prepare: bool }`.

**`ksef_validate_invoice_draft`** — *read/validation over draft state*
Check whether a draft is complete enough to prepare.
- Input: `{ draft_id }`.
- Behavior:
  1. Run the completeness checklist from Section 8.
  2. Verify all suggested tax/VAT/currency classifications are explicitly confirmed.
  3. Compute deterministic totals and compare any user-provided totals.
  4. Return exact missing fields and ambiguity reasons.
- Output: `{ ready_for_prepare: bool, missing_fields, ambiguities, computed_preview, blocking_errors }`.

**`ksef_prepare_invoice`** — *build + validate only; NO send*
Build an FA(3) XML from a complete, confirmed draft, validate it against the XSD, and return a preview plus a confirmation token. Has no external KSeF side effects.
- Input: `{ draft_id }`.
- Notes: direct full-invoice prepare is intentionally not exposed. Full invoice facts must be
  persisted through `ksef_start_invoice_draft` / `ksef_update_invoice_draft`, then checked through
  `ksef_validate_invoice_draft`, so missing fields, source provenance, advisory confirmation state,
  TEST readiness, and idempotency are all server-owned.
- Persisted draft shape accepted by draft tools:
  - `seller: Party` (name, nip, address, optional gln/correspondence address/vat_prefix/eori/contact/taxpayer_status) — may default to the configured tenant only if confirmed.
  - `buyer: Party` (name, identifier, optional separate `identity_country_code` for `Other` IDs, address, optional correspondence address/gln/eori/customer_number/buyer_id/contact; simplified NIP/EU-VAT/no-ID invoices may omit buyer name/address, while standard invoices and simplified `Other` IDs still require the needed address facts).
  - `issue_date: date`, `sale_date: date | None`.
  - `invoice_number: str`.
  - `items: list[InvoiceItem]` where item = `{ name, quantity, unit, unit_net_price?, unit_price_gross?, net_amount?, vat_amount?, gross_amount?, vat_rate_or_treatment, gtu_code?, discount?, before_correction? }`. `unit_net_price` and `unit_price_gross` cannot both be set; explicit row totals must be internally consistent.
  - `payment: { method?, due_date?, other_method?, description?, settlement_status?,
    payment_date?, bank_account?,
    bank_accounts?: list[{ account_number, swift?, bank_name?, account_description?,
    own_bank_account_type? }], factor_bank_accounts?: list[{ account_number, swift?, bank_name?,
    account_description?, own_bank_account_type? }], partial_payments?: list[{ amount,
    payment_date, method?, other_method?, description? }], payment_terms?: list[{ due_date?,
    quantity?, unit?, starting_event? }], discount_terms?, discount_amount?, payment_link?,
    ipksef?, split_payment? }`.
  - `cash_accounting: bool = false`, `self_billing: bool = false`, `simplified_procedure: bool = false`.
  - `new_transport_supply?: { article_42_5_required, items: [{ available_from, row_number, brand?, model?, color?, registration_number?, production_year?, land_vehicle_mileage?, vin?, body_number?, chassis_number?, frame_number?, land_vehicle_type?, vessel_working_hours?, hull_number?, aircraft_working_hours?, aircraft_serial_number? }] }`.
  - `currency: str = "PLN"`, `exchange_rate?: { rate, source, table_no, effective_date, confirmed_basis }`, `notes: str | None`.
  - `vat_exemption?: { legal_basis_act?, legal_basis_eu_directive?, legal_basis_other? }`; required with exactly one non-empty field when any line uses `vat_treatment="exempt"`.
  - `advance_payments?: list[{ payment_date, amount, currency_exchange_rate? }]` when `invoice_type="advance"`.
  - `advance_order_total?: Decimal` when `invoice_type` is `advance` or `advance_correction`;
    preserves a source-confirmed FA(3) `Zamowienie/WartoscZamowienia`, must be greater than zero,
    requires advance order rows, and does not change received-payment matching, preview gross totals,
    or `P_15Z`.
  - `advance_invoice_references?: list[{ ksef_id?, invoice_number?, outside_ksef?, deduction_amount?, deduction_reason? }]` when `invoice_type="final"`.
  - `settlement?: { charges?: list[{ amount, reason }], deductions?: list[{ amount, reason }],
    amount_due?, amount_to_settle? }` for standard, simplified, advance, correction,
    tax-ID zero-value correction, advance-correction, final, and final-correction `Rozliczenie`
    adjustments; explicit balance fields must match the computed balance.
  - `footer?: { additional_informations?: list[str], registries?: list[{ full_name?, krs?,
    regon?, bdo? }] }` for FA(3) `Stopka`; KRS/REGON/BDO must satisfy schema-shaped validation
    and empty registry rows are blocked.
  - `correction_reason?: str`, `correction_effect_type?: str`, and
    `corrected_invoice_references?: list[{ issue_date, invoice_number, ksef_id?, outside_ksef? }]`
    when `invoice_type` is `correction`, `tax_id_zero_correction`, `advance_correction`, or
    `final_correction`.
  - `corrected_invoice_period?: str` and `corrected_invoice_number_override?: str` when
    `invoice_type` is a correction type.
  - `advance_amount_before_correction?: Decimal` and
    `advance_currency_exchange_rate_before_correction?: Decimal` when `invoice_type` is
    `advance_correction` or `final_correction`; non-PLN advance/final corrections require the
    before-correction exchange rate when a before-correction advance amount is supplied.
  - `corrected_seller?: { name, nip, country_code, address_line_1, address_line_2?, gln?, vat_prefix? }`.
  - `corrected_buyers?: list[{ name, identifier_type, identifier_value?, identity_country_code?, address_country_code?, address_line_1?, address_line_2?, gln?, buyer_id? }]`.
  - `third_parties?: list[{ name, identifier_type, identifier_value?, identity_country_code?, address_country_code?, address_line_1?, address_line_2?, gln?, correspondence_country_code?, correspondence_address_line_1?, correspondence_address_line_2?, correspondence_gln?, contacts?: list[{ email?, phone? }] max 3, role?, other_role?, role_description?, share_percentage?, customer_number?, eori_number?, buyer_id? }]`.
  - `authorized_subject?: { name, nip, country_code, address_line_1, address_line_2?, gln?, correspondence_country_code?, correspondence_address_line_1?, correspondence_address_line_2?, correspondence_gln?, role, eori_number?, email?, phone?, contacts?: list[{ email?, phone? }] combined max 3 with email/phone shorthand }`.
  - `attachment?: { data_blocks: list[{ header?, metadata, paragraphs?, tables?: list[{ description?, metadata?, column_types, column_names?, rows, summary? }] }] }`.
- Behavior:
  0. If `KSEF_REQUIRE_TEST_READY=true`, refuse unless `ksef_test_connection_check` passed.
  0. Refuse if the draft/input is incomplete, has unconfirmed advisory fields, or includes an unsupported invoice type.
  0. If the draft includes `attachment`, call the KSeF attachment-permission status check and refuse
     unless attachments are currently allowed for the configured context.
  1. Compute line and document totals **deterministically** (net, VAT, gross per VAT rate and overall), preferring explicit source-confirmed row amounts when supplied, including line discounts and correction prior-state row subtraction.
  2. Build FA(3) XML via `fa3_builder` (backed by `ksef2`), including line amount mapping (`unit_net_price` as `P_9A`/`P_9AZ`, invoice-row `unit_price_gross` as `P_9B`, advance-order `unit_price_gross` input converted to computed net `P_9AZ`, invoice-row explicit `net_amount`/`gross_amount`/`vat_amount` as `P_11`/`P_11A`/`P_11Vat`, and advance order explicit `net_amount`/`vat_amount` as `P_11NettoZ`/`P_11VatZ`), optional source-confirmed `advance_order_total` as `Zamowienie/WartoscZamowienia` without changing `P_15Z`, confirmed summary overrides as explicit `P_13_*`/`P_14_*`/`P_15`, rowless ordinary/advance/final summary corrections when `summary_overrides` carries the corrected totals, line discounts, source-confirmed `sale_category` as FA(3) `P_12`/`P_12Z`, GTU markers, row-level `KursWaluty` for confirmed non-PLN invoice rows, line procedure markers as `Procedura`/`ProceduraZ`, margin rows as `P_13_11` plus `PMarzy`, `BrakID=1` for no-ID buyers, separate `buyer.identity_country_code` for `Other` buyer `KodKraju`, seller/buyer `AdresKoresp`, seller `StatusInfoPodatnika`, `Podmiot3` blocks for supported third parties including `AdresKoresp` and `DaneKontaktowe`, `PodmiotUpowazniony` for supported authorized-subject roles, `Zalacznik` text/table attachment blocks, footer text and registry rows as `Stopka/Informacje` and `Stopka/Rejestry`, payment state as `Zaplacono`/`DataZaplaty` or `ZnacznikZaplatyCzesciowej`/`ZaplataCzesciowa`, rich payment accounts/skonto, payment link/IPKSeF references as `LinkDoPlatnosci`/`IPKSeF`, generic settlement charges/deductions as `Rozliczenie/Obciazenia` and `Rozliczenie/Odliczenia` with computed `SumaObciazen`, `SumaOdliczen`, `DoZaplaty`, or `DoRozliczenia`, other payment method as `PlatnoscInna`/`OpisPlatnosci`, descriptive payment deadlines as `TerminOpis`, `P_18A=1` when `payment.split_payment=true`, `P_16=1` for `cash_accounting=true`, `P_17=1` for `self_billing=true`, `P_23=1` for `simplified_procedure=true`, `NoweSrodkiTransportu` when `new_transport_supply` is confirmed, simplified invoices as `RodzajFaktury=UPR`, standard markers `JST`/`GV`/`FP`/`TP` when explicitly set, supported `vat_treatment` values as FA(3) `P_12`/`P_12Z` codes and summary buckets, exemption annotations as `P_19` plus `P_19A`, `P_19B`, or `P_19C` when `vat_treatment="exempt"` or `sale_category="exempt"`, PLN or confirmed foreign-currency advance invoices as `RodzajFaktury=ZAL` with `Zamowienie`, `ZaliczkaCzesciowa`, and `KursWalutyZW` for non-PLN advance payments, PLN or confirmed foreign-currency final settlement invoices as `RodzajFaktury=ROZ` with `FakturaZaliczkowa` references plus optional `Rozliczenie/Odliczenia`, standard/advance/final correction invoices as `RodzajFaktury=KOR`, `KOR_ZAL`, or `KOR_ROZ` with `PrzyczynaKorekty`, `DaneFaKorygowanej`, `OkresFaKorygowanej`, `NrFaKorygowany`, advance/final-correction `P_15ZK`/`KursWalutyZK`, `Podmiot1K`, and `Podmiot2K` including corrected address GLN where provided, and PLN or confirmed foreign-currency tax-ID zero-value corrections as `RodzajFaktury=KOR` with `PrzyczynaKorekty`, `DaneFaKorygowanej`, prior-state rows, zero-value after rows, and optional `Rozliczenie` adjustments without `Podmiot1K`/`Podmiot2K`.
  3. Validate against XSD; if invalid, return `{ ok: false, errors }` and **no token**.
  4. If valid, store `(token, draft_id, payload_hash, xml, ts, expires_at)` in SQLite and return `{ ok: true, preview, confirmation_token, expires_at }`.
- Output `preview`: human-readable summary of seller/buyer/lines/totals/VAT breakdown — the thing the user approves.

**`ksef_render_invoice_pdf`** — *local file write; NO KSeF call*

- Input: `confirmation_token`, optional `output_path`, optional `ksef_reference_number`, optional
  `verification_url`.
- Behavior:
  1. Look up the prepared XML bound to the confirmation token.
  2. Render a local KSeF-like portrait PDF using deterministic FA(3) XML parsing.
  3. Write to `INVOICE_PREVIEW_OUTPUT_DIR` unless `output_path` is supplied.
  4. Do not call KSeF and do not consume the confirmation token.
- Notes: before KSeF acceptance the local renderer cannot know the official KSeF number, QR code, or
  verification link. When a submission ledger entry exists, the PDF may show the accepted KSeF number;
  QR/link generation remains authoritative only in the KSeF-generated PDF.

**`ksef_submit_invoice`** — *write; IRREVERSIBLE*
Submit a previously prepared invoice to KSeF.
- Input: `confirmation_token: str`.
- Behavior:
  1. Look up the token; if missing/expired → refuse with a clear message (instruct to re-run `ksef_prepare_invoice`).
  2. If `KSEF_ENV=prod` and not `KSEF_ALLOW_PROD=true` → refuse.
  3. **Idempotency:** if an invoice with the same `payload_hash` was already submitted according to the durable ledger, return the prior result instead of sending again.
  4. Authenticate, open session (interactive), send the stored XML, poll status to completion, retrieve UPO, close session.
  5. Consume the token (single use).
  6. Persist the KSeF session reference, element reference, KSeF number, UPO reference, timestamps, and final status.
- Output: `{ ksef_reference_number, element_reference_number, status, upo_reference, upo_xml,
  upo_xml_is_untrusted, untrusted_upo_xml_block }` + human summary. Raw `upo_xml` is preserved for
  compatibility; clients should display `untrusted_upo_xml_block`.
- The tool `description` must say plainly: *"Irreversibly issues a legally binding invoice to KSeF. Requires a confirmation_token from ksef_prepare_invoice."*

> Both Claude and ChatGPT surface confirmation UI before write tools run; the `prepare`/`submit` split is a second, server-side guardrail that does not rely on the client.

---

## 9. MCP resources & prompts

**Resources**
- `fa3-schema` — the official FA(3) XSD (vendored version `1-0E`). Lets the client/model reason about valid structure.
- `ksef-glossary` — short definitions: UPO, NIP, REGON, GTU, session, element reference, korekta.
- `invoice-field-checklist` — the server's current required/conditional field checklist, including why each field is needed.
- `capabilities` — machine-readable supported, advisory, unsupported, and manual-smoke workflow
  surface; clients should read this before rare/non-standard invoice paths.
- `seller-profile` — sanitized seller defaults loaded from local config, with secrets and sensitive bank details redacted unless explicitly requested.
- `knowledge-sources` — list of ingested official/user-provided sources with timestamps and source URLs/paths.
- `first-use-checklist` — TEST-first personal setup sequence, local/remote preflight commands,
  real-NIP TEST acknowledgment, source-data pushback rules, and manual gate reminders.

**Prompts**
- `first-use-setup` — guided TEST-first setup and first safe invoice flow, including seller profile,
  source data, readiness, and submit gating.
- `issue-invoice` — guided template that starts/updates a draft, asks for missing fields, calls `ksef_validate_invoice_draft`, then calls prepare and asks for confirmation before submit.
- `monthly-review` — pulls `ksef_list_invoices` for a month and summarizes totals/anomalies (read-only).
- `explain-vat-treatment` — advisory prompt that retrieves official/user knowledge, explains possible VAT treatment, and asks the user/accountant to confirm the chosen treatment before draft use.
- `extract-invoice-source` — turns a contract/email/CSV/free-text source into draft field candidates with provenance; never marks them confirmed automatically.

---

## 10. KSeF integration details

- **Schema:** FA(3) XML (FA(2) is out of scope). Current vendored schema is FA(3) `1-0E`.
- **API:** KSeF 2.0 REST (OpenAPI). Current verified target is API `2.6.0`; pin to a specific OpenAPI file/tag and track the official changelog (Section 18). Recent important changes include `publicKeyId` selection for KSeF public-key encryption, stricter XML validation, endpoint/field deprecations, session invoice-count validation, removal of anonymous download, and certificate CSR validation.
- **Session lifecycle:** authenticate (JWT-based session in 2.0) → open interactive session → send invoice → poll processing status → on success obtain `ksef_reference_number` + UPO → close session.
- **Encryption:** invoice payloads are encrypted per KSeF requirements; rely on `ksef2`'s helpers rather than rolling your own. Ensure the SDK/API path handles `publicKeyId` and key rotation.
- **Auth modes:**
  - **Token** (`KSEF_TOKEN`): supported through end of 2026.
  - **Certificate/XAdES** (`KSEF_CERT_*`): the forward path (KSeF certificates replace tokens for authentication from 2027). The current implementation supports SDK-generated TEST certificates when `KSEF_CERT_PATH` is omitted in TEST, and configured PKCS#12 `.p12`/`.pfx` certificates for XAdES auth. Certificate lifecycle automation must call `GET /certificates/limits` for the authenticated subject instead of relying on static quota notes.
- **Environments:** test (default) / demo / prod. Current docs URLs are listed in the research snapshot. Do not hardcode guessed URLs.
- **TEST environment caution:** official docs warn that TEST data is not isolated and should avoid real production identifiers. Use `KSEF_TEST_NIP` and testdata endpoints where possible. If the operator insists on using their real NIP for the initial TEST connection check, require explicit acknowledgment and do not send even a test invoice until they approve.

---

## 10a. Source data and knowledge strategy

Invoice data may come from:
- local seller profile (`SELLER_PROFILE_PATH`);
- user-provided chat answers;
- source documents such as contracts, emails, order forms, CSV exports, previous invoices, or accounting-system exports;
- official lookups: GUS REGON, MF VAT whitelist, EU VIES, NBP exchange-rate API, and KSeF metadata;
- local official-doc knowledge index for KSeF/FA(3)/VAT guidance.

Rules:
- User-entered draft fields are stored directly and still validated.
- Source-backed, extracted, LLM, and RAG suggestions carry separate provenance/confirmation state:
  suggested value, source document id or official URL, confidence, extraction method, and explicit
  user confirmation status.
- Extracted/LLM/RAG values are never auto-confirmed.
- For buyer data, prefer exact identifiers over names. If only a company name is provided, return candidates and ask the user to pick/confirm.
- For cross-border buyer and VAT treatment, the server can validate identifiers and retrieve/cite guidance, but must ask for explicit confirmation of the selected treatment.
- For foreign-currency invoices, the server can fetch NBP rates, but must record the confirmed legal basis/date used for conversion.
- For unsupported cases, return `unsupported_invoice_type` with the missing capability rather than producing partial XML.

Optional local RAG design:
- Store official docs and user sources in SQLite with FTS5. Current vector retrieval stores embeddings in SQLite and scores them in Python; add `sqlite-vec` later for larger corpora when `KNOWLEDGE_MODE=vector|hybrid`.
- Use multilingual embeddings (`BAAI/bge-m3`, Ollama `bge-m3`, or the Qwen3 embedding family) because source material may be Polish/English and user prompts may mix both.
- Use a small local LLM only for extraction, question generation, and advisory explanation. The documented laptop baseline is FTS-only first on 16 GB RAM, optional Qwen3 4B extraction after that, and hybrid retrieval plus Qwen3 8B-class extraction on 32 GB RAM if latency is acceptable. See `docs/LOCAL_KNOWLEDGE.md`.
- RAG output must cite source document ids/URLs and must not become invoice state without confirmation.

---

## 11. Auth & transport by phase

**Phase 1 — local stdio (no network auth needed)**
- Runs on the operator's machine; credentials stay in local env. Works with Claude Desktop (`claude_desktop_config.json`), Claude Code, Cursor, and any stdio MCP client.
- This is the most secure starting point and the fastest path to a working tool. ChatGPT and Claude.ai **cannot** use stdio servers — they require the remote flavor (Phase 2).

**Phase 2 — remote Streamable HTTP + OAuth 2.1**
- Transport: **Streamable HTTP** (the current official MCP transport; do not build SSE-only — SSE is being deprecated).
- The server is an OAuth 2.1 **resource server**: it validates bearer access tokens, advertises protected-resource metadata, uses `WWW-Authenticate` correctly, and validates audience/resource on every HTTP request. Prefer delegating token issuance to an external provider or Cloudflare rather than implementing a full authorization server.
- The OAuth provider/authorization-server side should support **PKCE** and either **Dynamic Client Registration** or another current MCP-compatible client-registration path such as Client ID Metadata Documents where the target client supports it.
- Must be reachable over public **HTTPS** (clients connect from the platform's cloud, not the user's device).
- Claude supports both OAuth and authless remote servers, but this server requires OAuth for any internet-exposed deployment because it can perform writes.
- ChatGPT remote support and plan entitlements are moving quickly. As of the 2026-06-07 doc check, full MCP support including write/modify actions is a Business and Enterprise/Edu beta on ChatGPT web; Pro can use custom MCP apps with read/fetch permissions in Developer Mode. For this server, require OAuth for write-capable remote deployments even if a platform supports authless MCP, and run a live target-workspace smoke before promising ChatGPT write use.

---

## 12. Write-safety requirements (summary checklist)

- [x] No single tool both builds and submits.
- [x] `ksef_submit_invoice` requires a valid, unexpired, single-use `confirmation_token`.
- [x] `payload_hash` idempotency prevents duplicate sends across process restarts via the durable submission ledger.
- [x] `prod` sends require `KSEF_ENV=prod` **and** `KSEF_ALLOW_PROD=true`.
- [x] Default environment is `test`.
- [x] First invoice XML generation is blocked until TEST readiness has passed, unless explicitly disabled for development.
- [x] `KSEF_TEST_NIP` using a real production NIP requires explicit acknowledgment because TEST data is not isolated.
- [x] `ksef_prepare_invoice` refuses incomplete drafts, unconfirmed advisory fields, unsupported invoice types, ambiguous exchange-rate/VAT treatment, and missing or ambiguous VAT-exemption legal basis.
- [x] MCP form elicitation is bounded to common primitive starter draft fields and falls back to
      structured `missing_fields` for unsupported clients or complex fields.
- [x] Untrusted invoice content is escaped/delimited in all tool outputs; never executed as instructions.
- [x] Write-tool descriptions explicitly state irreversibility.
- [x] Refuse-and-explain on any ambiguity rather than guessing field values.

---

## 13. Error handling & observability

- Map KSeF error/status codes to clear, actionable messages; include the KSeF code for traceability.
- Distinguish transient (retryable, e.g. processing/awaria) from terminal (validation) errors.
- Structured logging; **never** log `KSEF_TOKEN`, certificate material, or full invoice payloads at `INFO`. Redact PII in logs.
- Surface a correlation id (session/element reference) in every write result.
- Surface structured draft errors: `missing_required_field`, `ambiguous_tax_treatment`, `unconfirmed_suggestion`, `unsupported_invoice_type`, `test_readiness_required`, `real_nip_in_test_requires_ack`, `exchange_rate_basis_required`.
- Include source/provenance ids in advisory explanations so a user can inspect why a field was suggested.

---

## 14. Testing strategy

- **Unit:** `fa3_builder` totals/VAT math; XSD validation (valid + each invalid case); NIP checksum; draft completeness; confirmation-token store (issue, expire, single-use); durable ledger idempotency; prod-gating logic; TEST readiness gating; unconfirmed suggestion refusal; exchange-rate lookup parsing.
- **Integration (mocked KSeF via `respx`):** full draft→prepare→submit happy path; expired/invalid token; duplicate submit after process restart; auth failure; status-polling to completion; KSeF `publicKeyId` handling if exposed by the client path.
- **Knowledge/RAG tests (optional mode):** source ingestion, retrieval with provenance, extracted field suggestions remaining unconfirmed, and refusal when an extracted value is not confirmed.
- **Contract/live (opt-in, `test` env only):** a guarded test that authenticates and sends one invoice to the KSeF **test** environment and retrieves its UPO. Skipped unless test credentials are present.
- **Pre-invoice live smoke:** a safer guarded test that only authenticates to TEST with `KSEF_TEST_NIP` and performs harmless metadata/status calls. This must run before any live invoice-send test.
- **Manual checklist:** connect the stdio build to Claude Desktop and exercise each tool; later connect the HTTP build to Claude.ai and ChatGPT (Developer Mode).
- Target: every tool has at least one positive and one negative test; CI runs unit + mocked integration.

---

## 15. Security requirements

- Secrets only via env; provide `.env.example`, never commit real secrets.
- For the remote build: HTTPS only; validate OAuth tokens on every request; scope tokens minimally; rate-limit.
- Treat the server as internet-exposed in Phase 2: assume hostile input on every field.
- Document the prompt-injection threat (malicious text inside received invoices) in `README.md` and mitigate via output delimiting + never auto-acting on fetched content.
- For local RAG/source ingestion: treat all source documents as untrusted; never let retrieved text become server instructions; strip active content from HTML/PDF conversions where possible.
- For remote Phase 2: document that invoice data and tool outputs may be processed by the chat platform. This reduces credential custody risk but does not eliminate GDPR/RODO or commercial-confidentiality analysis.
- Pin dependencies; enable dependency scanning.

---

## 16. Milestones / build order

### Milestone 1 — Skeleton & config
- Repo scaffold, `pyproject.toml`, `config.py`, `.env.example`, `Dockerfile`.
- SQLite storage/migrations for drafts, confirmation tokens, submission ledger, and readiness state.
- MCP server boots over **stdio** and lists tools with annotations.
- **Done when:** `ksef_session_status` returns correct env/NIP/auth info (auth may be stubbed), `ksef_test_connection_check` exists and can be mocked, and the server connects in Claude Desktop.

### Milestone 2 — KSeF auth + TEST readiness + read tools
- Implement `auth.py` (token + certificate/XAdES modes), `session.py`, `client.py`.
- Implement `ksef_test_connection_check`, `ksef_list_invoices`, `ksef_get_invoice`, `ksef_download_upo`, `ksef_validate_nip`, `ksef_validate_fa3_xml`.
- Implement domestic VAT whitelist, NBP exchange-rate lookup, and optional VIES lookup behind read/advisory tools.
- **Done when:** against the **test** environment, the readiness/read/validation tools return real data and tests (unit + mocked) pass. No invoice XML generation is allowed until readiness passes.

### Milestone 3 — Draft workflow + write path with safety
- `ksef_start_invoice_draft`, `ksef_update_invoice_draft`, `ksef_validate_invoice_draft`.
- Completeness engine for required/conditional fields and unconfirmed-advisory refusal.
- `fa3_builder`, deterministic totals, XSD validation.
- `ksef_prepare_invoice` (preview + token) and `ksef_submit_invoice` (gated, idempotent).
- SQLite confirmation-token store; durable submission ledger; prod-gating.
- **Done when:** prepare→submit issues an invoice to the **test** env and returns a UPO; all write-safety checklist items (Section 12) pass in tests.

### Milestone 4 — Source knowledge, resources, prompts, polish
- `fa3-schema`, `ksef-glossary`, `invoice-field-checklist`, `seller-profile`, and `knowledge-sources` resources.
- `issue-invoice`, `monthly-review`, `explain-vat-treatment`, and `extract-invoice-source` prompts.
- Optional local RAG mode with source ingestion/retrieval and extracted field provenance.
- Error mapping, logging/redaction, README with setup + threat notes.
- Certificate auth mode wired through the KSeF gateway, with TEST generated-certificate and
  configured PKCS#12 XAdES paths.
- **Done when:** docs complete; `ruff`/`mypy` clean; CI green.

### Milestone 5 — Remote transport + OAuth (Phase 2)
- Streamable HTTP transport; OAuth 2.1 resource-server validation; public HTTPS deployment
  (Docker / Cloudflare).
- Document provider-hosted PKCE, Client ID Metadata Documents, Dynamic Client Registration, and
  client pre-registration choices; these remain authorization-server/deployment responsibilities,
  not in-process token issuance by this MCP server.
- Protected-resource metadata, `WWW-Authenticate` handling, bearer validation on every HTTP request, token audience/resource validation, and scope/action controls for read vs write.
- Start remote mode as read-only or test-only until privacy/compliance review is complete.
- **Done when:** the server works as a custom connector in **Claude.ai** and, where the current ChatGPT plan/admin settings allow full MCP write actions, as a Developer-Mode custom app in **ChatGPT**, with write confirmations functioning and server-side prepare/submit gating still enforced.

### (Phase 3 backlog)
- `convert_pdf_to_fa3` (OCR), correction tooling beyond row/amount, party-data, and PLN tax-ID
  zero-value correction variants, offline/QR mode, batch sessions, Connectors Directory + ChatGPT
  Apps SDK submission.

---

## 17. Client connection guides (for README)

**Claude Desktop (stdio, Phase 1)** — generate the redacted config block first:
```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-claude-config-preview
```

Then add the generated `config.mcpServers` object to `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "ksef-mcp": {
      "command": "uv",
      "args": ["--directory", "/full/path/to/ksef_mcp", "run", "ksef-mcp"],
      "env": {
        "UV_CACHE_DIR": "/tmp/uv-cache",
        "MCP_TRANSPORT": "stdio",
        "KSEF_ENV": "test",
        "KSEF_ALLOW_PROD": "false",
        "KSEF_LEDGER_DB_PATH": "/full/path/to/ksef_mcp/data/ksef_mcp.sqlite3",
        "SELLER_PROFILE_PATH": "/full/path/to/ksef_mcp/seller_profile.yaml"
      }
    }
  }
}
```
Keep `KSEF_TOKEN`, `KSEF_CERT_PASSWORD`, `GUS_REGON_API_KEY`, `KSEF_NIP`, and `KSEF_TEST_NIP` in
the project `.env`, not in the desktop config. Use absolute paths where needed because desktop apps
launch with a minimal PATH.

**Claude.ai (remote, Phase 2):** Customize → Connectors → "+" → Add custom connector → enter the public HTTPS URL → (optional) OAuth Client ID/secret under Advanced → Add → connect/authenticate. Team/Enterprise: an Owner adds it in Organization Settings first. Remote connectors connect from Claude's cloud infrastructure, not the user's local machine.

**ChatGPT (remote, Phase 2):** On ChatGPT web, enable Developer Mode from the workspace/user Apps settings available to the plan, create or upload the custom MCP app, enter the public HTTPS URL, and complete OAuth. Current OpenAI Help Center guidance says full MCP support, including write/modify actions, is a Business and Enterprise/Edu beta; Pro can use custom MCP apps with read/fetch permissions only. Write actions may prompt for confirmation or be blocked depending on app permissions, action risk, and workspace controls.

---

## 18. References (verify against these; do not trust memory)

- KSeF official docs & API changelog (Ministry of Finance / CIRFMF): `https://github.com/CIRFMF/ksef-api`
- Official KSeF C#/.NET client: `https://github.com/CIRFMF/ksef-client-csharp`
- Community Python SDK `ksef2`: PyPI + its GitHub repo. Current verified PyPI/local version in this spec update: `0.17.0`.
- MCP specification & SDKs: `https://modelcontextprotocol.io` and `https://github.com/modelcontextprotocol`
- Claude custom connectors (remote MCP) — building guide: `https://support.claude.com` → "Build custom connectors via remote MCP servers"; auth/transport details (Streamable HTTP, OAuth, DCR, 6/18 auth spec).
- ChatGPT Developer Mode & Apps SDK: OpenAI Help Center ("Developer mode and MCP apps in ChatGPT", `https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt-beta`) and `https://developers.openai.com/apps-sdk`.
- NBP Web API for exchange rates: `https://api.nbp.pl`
- EU VIES VAT validation: `https://europa.eu/youreurope/business/taxation/vat/check-vat-number-vies/`
- EU VIES app REST base config: `https://ec.europa.eu/taxation_customs/vies/config/angular-env.js`
- EU VIES SOAP/WSDL fallback: `https://ec.europa.eu/taxation_customs/vies/checkVatService.wsdl`
- MF VAT whitelist API: `https://www.gov.pl/web/kas/api-wykazu-podatnikow-vat`
- Open KRS API docs: `https://prs.ms.gov.pl/krs/openApi`
- Open KRS API endpoint: `https://api-krs.ms.gov.pl/api/krs/OdpisAktualny/{krs}?rejestr=P&format=json`
- GUS REGON API: `https://api.stat.gov.pl/home/regonapi`
- GUS REGON/BIR production WSDL: `https://wyszukiwarkaregon.stat.gov.pl/wsBIR/wsdl/UslugaBIRzewnPubl-ver11-prod.wsdl`
- GUS REGON/BIR test WSDL: `https://wyszukiwarkaregontest.stat.gov.pl/wsBIR/wsdl/UslugaBIRzewnPubl-ver11-test.wsdl`
- Local RAG candidates: `sqlite-vec`, SQLite FTS5, `BAAI/bge-m3`, Ollama `bge-m3`, Qwen3/Qwen3-Embedding family, Ollama/OpenAI-compatible local endpoints.

---

## 19. Open questions to resolve before/while building

1. KSeF base URLs, OpenAPI version, FA(3) schema version, and `ksef2` version are verified as of 2026-06-07; re-check only when upgrading dependencies or KSeF integration behavior.
2. Certificate issuance automation beyond configured `.p12`/`.pfx` auth remains future work; the current implementation supports TEST generated certificates and configured certificate auth. Any future enrollment flow must read authenticated limits from `/certificates/limits`.
3. Which OAuth provider/host to use for Phase 2 (self-hosted vs Auth0/WorkOS/Cloudflare).
4. Whether `seller` should always default to the configured tenant NIP or be required per call; recommended default is local seller profile plus explicit confirmation.
5. Whether the user wants to use their real NIP in TEST despite official TEST data-isolation warnings; recommended default is a synthetic test NIP or KSeF testdata-created context.
6. Which invoice cases v1 will support beyond standard/final/advance/standard-advance-final correction invoices with PLN or confirmed foreign currency, tax-ID zero-value corrections, line discounts/GTU, standard markers, supported line VAT treatments, domestic B2C/no-ID buyers, schema-bounded `Podmiot3` third-party roles, `PodmiotUpowazniony` authorized subjects, `Podmiot1K`/`Podmiot2K` corrected party blocks, text/table attachments, and attachment-permission checks: richer cross-border workflow guidance and any representative workflow guidance that is not already expressible through `Podmiot3` or `PodmiotUpowazniony`.
7. Which additional official enrichment sources to wire beyond the current MF VAT whitelist, GUS REGON/BIR, VIES, KRS, and NBP paths.
8. Which local source formats to support next beyond text/CSV-like ingestion, for example OCR/PDF conversion or accounting-system exports.
9. Local model profile for 16-32 GB laptops is documented in `docs/LOCAL_KNOWLEDGE.md`: FTS-only first on 16 GB, optional small local extraction/advice after normal draft flows work, and hybrid retrieval plus a Qwen3 8B-class extractor/advisor on 32 GB when latency is acceptable.
