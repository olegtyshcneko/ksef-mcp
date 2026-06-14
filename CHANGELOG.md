# Changelog

## Unreleased

## 0.1.0 - 2026-06-14

- Fixed the KSeF TEST readiness probe to use the current API minimum `pageSize` of 10 for session
  queries.
- Verified the live KSeF TEST readiness, guarded TEST submit, invoice readback, and UPO readback
  path with real TEST credentials.
- Added a local KSeF-like PDF preview renderer and `ksef_render_invoice_pdf` tool that renders from
  token-bound prepared FA(3) XML without contacting KSeF or consuming the confirmation token.
- Reworked the README into a user-facing setup and deployment guide for local stdio, Claude
  Desktop, and remote HTTP/OAuth service deployments.

## 0.0.1 - 2026-06-07

- Started implementation scaffold from `docs/main_spec.md`.
- Added remote deployment notes for Streamable HTTP, external OAuth/JWKS, ChatGPT Apps,
  Claude.ai, Cloudflare, Auth0, Clerk, Stytch, WorkOS, Client ID Metadata Documents, Dynamic
  Client Registration, and live HTTP OAuth smoke expectations.
- Updated the spec and implementation plan with the 2026-06-07 KSeF/OpenAI verification snapshot:
  KSeF OpenAPI 2.6.0 build IDs, FA(3) `1-0E`, `ksef2==0.17.0`, current ChatGPT custom MCP
  entitlement boundaries, and a rule to read certificate quotas from `/certificates/limits`.
- Added FA(3) common body metadata output for issue place, WZ documents, billing periods,
  additional descriptions, and excise-refund marker.
- Added red-green milestone-1 tests for configuration, readiness state, MCP tool surface, and write gating.
- Added context-bound TEST readiness checks, normalized NIP comparison, Dockerfile, and SQLite draft/ledger migrations.
- Added `ksef-mcp-test-readiness-smoke`, an executable pre-invoice TEST readiness smoke that calls
  the same harmless authentication path as the MCP tool and emits JSON next steps, including for
  missing required settings such as `KSEF_NIP`.
- Added `ksef-mcp-stdio-smoke`, an executable local stdio self-check that starts the MCP server,
  initializes a client session, lists tools/resources/prompts, and returns JSON before a manual
  desktop-client connection.
- Added `seller_profile.example.yaml` and documented copying it to ignored `seller_profile.yaml`
  for local seller/payment defaults.
- Added `docs/examples/first_standard_invoice_seed.example.json`, a validated minimal standard
  invoice seed for the personal draft flow after seller-profile defaults are configured.
- Added `ksef-mcp-config-check`, a local no-network setup check for env, placeholder NIPs, NIP
  checksums, auth material, real-NIP TEST acknowledgment, seller-profile placeholders, and
  `seller_profile.yaml` seller NIP consistency with `KSEF_NIP`.
- Added `ksef-mcp-first-draft-dry-run`, a no-network first-invoice seed validator that applies
  `seller_profile.yaml` defaults in temporary SQLite storage and reports draft readiness, totals,
  and explicit no-ledger/no-KSeF safety flags.
- Added `ksef-mcp-local-preflight`, a local orchestration command that runs strict config check,
  stdio MCP handshake, and first-draft dry-run without KSeF network calls or live submit attempts.
- Added `ksef-mcp-remote-preflight`, a no-network HTTP/OAuth setup check that refuses stdio,
  incomplete OAuth settings, empty scopes, and production-enabled settings before hosted smokes.
- Fixed `Settings.remote_oauth_configured` so stdio mode no longer reports remote OAuth as
  configured just because HTTP validation is not applicable.
- Added `ksef-mcp-test-submit-smoke`, a guarded optional live KSeF TEST submit smoke requiring
  explicit `--confirm-submit-to-ksef-test`, current persisted TEST readiness, TEST-only env, and
  real-NIP acknowledgement before it creates a draft, prepares XML, or calls KSeF.
- Added `docs/READINESS_AUDIT.md` to summarize the current local implementation status, personal
  first-use command sequence, validation commands, and remaining manual/external gates.
- Added `docs/MANUAL_SMOKE_RUNBOOK.md` with step-by-step manual smoke commands, pass criteria, and
  evidence fields for Claude Desktop, live KSeF TEST, remote HTTP OAuth, and future FA(3) branches.
- Added `ksef-mcp-claude-config-preview`, a read-only redacted Claude Desktop config preview that
  omits KSeF secrets and NIP values from the generated desktop config block.
- Added `ksef-mcp-manual-smoke-template`, a no-side-effect manual smoke evidence template generator
  for redacted private notes during Claude Desktop, live TEST, and OAuth gates.
- Added `ksef-mcp-manual-smoke-evidence-check`, a local scanner for obvious unredacted secrets,
  bearer tokens, private-key material, raw FA/UPO XML, and valid-looking Polish NIP values in
  manual smoke notes.
- Added MCP `ksef://first-use-checklist` and `first-use-setup` prompt so connected clients can
  follow the TEST-first personal onboarding flow and source-data pushback rules.
- Updated `ksef_get_capabilities` to list the first-use checklist resource and terminal preflight
  commands, including `ksef-mcp-remote-preflight`, in its safety-gate surface.
- Added bounded MCP form elicitation support in draft start/update wrappers for common primitive
  starter invoice fields, with fallback to structured `missing_fields` for complex or unsupported
  cases.
- Added `docs/LOCAL_KNOWLEDGE.md` with current optional FTS/vector/local-LLM guidance for 16-32 GB
  laptops, including Ollama model-name notes and the advisory-only safety boundary.
- Updated `.env.example` and Claude Desktop setup to use explicit `REPLACE_WITH_*` placeholders,
  with config-check diagnostics for unreplaced NIP placeholders.
- Added `docker-compose.yml` for containerized Streamable HTTP runs with persistent SQLite data and
  read-only seller-profile mounting.
- Replaced the readiness gateway stub with a mockable `ksef2` token-auth TEST probe.
- Added gateway-backed KSeF invoice listing/download tools with mocked SDK tests.
- Added explicit untrusted XML labeling/delimiting for `ksef_get_invoice(include_xml=true)` output.
- Added `ksef_list_invoices` support for `third_subject` and `authorized_subject` metadata roles
  alongside existing `sales` and `purchase` views.
- Vendored FA(3) XSD files and added offline `lxml` schema validation.
- Added `ksef_download_upo` support for session-scoped invoice/session UPO retrieval.
- Added explicit untrusted XML labeling/delimiting for UPO XML returned by download and submit
  flows while preserving raw XML fields for compatibility.
- Added SQLite-backed invoice draft start/update/validate workflow and prepare-time draft gating.
- Added seller-profile draft defaults: `ksef_start_invoice_draft` now fills missing seller and
  payment fields from `SELLER_PROFILE_PATH` without overriding explicit seed fields.
- Added FA(3) XML generation for standard invoice drafts, including PLN and confirmed
  foreign-currency VAT exchange-rate output, with XSD validation before token issue.
- Added simplified FA(3) invoice output through `invoice_type="simplified"`, emitting
  `RodzajFaktury=UPR`.
- Added simplified-invoice minimal buyer support: NIP, EU VAT, and no-ID buyer branches may omit
  buyer name/address on `invoice_type="simplified"`, while standard invoices remain strict and
  simplified `Other` IDs still require buyer country/address context.
- Added `ksef_submit_invoice` write-safety flow: confirmation-token lookup/expiry, production
  opt-in, payload-hash ledger idempotency, token consumption, mocked online-session send, and UPO
  retrieval.
- Fixed the MCP `ksef_submit_invoice` wrapper to honor the injected gateway, matching the direct
  tool path used by mocked integration tests.
- Hardened submission-ledger idempotency across process restarts by hashing generated FA(3) XML
  with the volatile `DataWytworzeniaFa` timestamp blanked, plus a restart-specific duplicate-send
  regression test.
- Added structured refusal for foreign-currency drafts until rate, source, effective date, and
  confirmed exchange-rate basis are present.
- Added FA(3) split-payment annotation output: `payment.split_payment=true` now emits `P_18A=1`.
- Added tested domestic B2C/no-ID buyer support: `buyer.identifier_type="None"` emits `BrakID=1`,
  and drafts that also provide `buyer.identifier_value` are blocked before prepare.
- Added FA(3) seller/buyer party metadata output for GLN, seller VAT prefix, EORI, contact blocks,
  buyer customer number, and buyer ID.
- Added primary seller/buyer correspondence address output plus seller `StatusInfoPodatnika`
  support, including source-extraction allowlisting and seller-profile defaults.
- Added separate `buyer.identity_country_code` handling for FA(3) `Other` buyer identifiers, so
  identity `KodKraju` no longer has to be overloaded onto the buyer address country.
- Added buyer identifier readiness validation for FA(3) NIP, EU VAT, Other ID/country, and no-ID
  contradictions before prepare.
- Added basic FA(3) `Podmiot3` third-party support through `third_parties`, including explicit
  role and identity completeness checks plus source-extraction allowlisting.
- Added stricter `Podmiot3` validation: custom `other_role=true` is mutually exclusive with
  predefined roles, and buyer `JST=1`/`GV=1` markers now require matching recipient `Podmiot3`
  rows with NIP or internal ID. `share_percentage` is now limited to additional-buyer rows, and
  NIP, internal `IDWew`, EU VAT, Other country/ID, and no-ID identity branches are validated
  against FA(3) lexical requirements before XML generation.
- Added richer FA(3) `Podmiot3` output for third-party address GLN, correspondence address, and
  contact rows, with completeness checks, source-extraction allowlisting, and prepare preservation.
- Aligned FA(3) `Podmiot3` contact rows with the schema maximum of three rows, including draft
  model validation and a defensive XML-builder guard.
- Added FA(3) `PodmiotUpowazniony` authorized-subject support through `authorized_subject`,
  including required party/address/role completeness, source-extraction allowlisting, and `RolaPU`
  role-code XML output.
- Added richer FA(3) `PodmiotUpowazniony` address support for primary address GLN and
  correspondence address fields, including completeness checks, source-extraction allowlisting, and
  prepare preservation.
- Added explicit FA(3) `PodmiotUpowazniony` contact rows through `authorized_subject.contacts`,
  preserving the existing `email`/`phone` shorthand while enforcing the combined schema maximum of
  three rows.
- Added text FA(3) `Zalacznik` attachment support through `attachment.data_blocks`, including
  metadata/paragraph completeness checks and source-extraction allowlisting.
- Added FA(3) attachment table support for `attachment.data_blocks.*.tables`, including column,
  row, strict typed-cell, explicit-summary, XML, prepare-token, and source-extraction coverage.
- Added `ksef_check_attachment_permission` and a prepare-time KSeF permission gate for drafts that
  contain FA(3) attachments.
- Added FA(3) line discount and GTU output so generated XML totals match discounted draft previews
  and `InvoiceLine.gtu_code` is preserved.
- Added standard-invoice marker output for `buyer.jst_subordinate_unit`, `buyer.vat_group_member`,
  `fp_invoice`, and `related_party_transaction`, emitting `JST`, `GV`, `FP`, and `TP`.
- Added explicit special-annotation output for `cash_accounting` (`P_16=1`), `self_billing`
  (`P_17=1`), and `simplified_procedure` (`P_23=1`).
- Added FA(3) new-means-of-transport annotation output through `new_transport_supply`, including
  `P_22`, `P_42_5`, item detail validation, prepare preservation, and source-extraction
  allowlisting.
- Added FA(3) row-level `KursWaluty` output through `lines.*.currency_exchange_rate` for confirmed
  non-PLN invoice rows, including validation, prepare preservation, and source-extraction
  allowlisting.
- Added source-confirmed `lines.*.sale_category` support for preserving imported FA(3)
  `P_12`/`P_12Z` classifications, with consistency checks against `vat_rate`/`vat_treatment` and
  source-extraction allowlisting.
- Added FA(3) invoice-row gross unit price and explicit row amount support through
  `lines.*.unit_price_gross`, `net_amount`, `vat_amount`, and `gross_amount`, including validation,
  preview math, prepare preservation, and source-extraction allowlisting.
- Added FA(3) advance-order explicit row amount support through `lines.*.net_amount`,
  `vat_amount`, and `gross_amount`, emitting `P_11NettoZ`/`P_11VatZ`.
- Added FA(3) advance-order gross unit price input support: `lines.*.unit_price_gross` is accepted
  on advance and advance-correction order rows, converted to computed net `P_9AZ` plus
  `P_11NettoZ`/`P_11VatZ` because the FA(3) schema has no gross-unit order-row field.
- Added source-confirmed FA(3) advance order total override support through `advance_order_total`,
  preserving `Zamowienie/WartoscZamowienia` on advance and advance-correction invoices without
  changing received-payment matching, preview gross totals, or `P_15Z`.
- Added FA(3) summary override support through `summary_overrides.*`, preserving explicit
  `P_13_*`/`P_14_*`/`P_15` totals with preview alignment and summary-total validation.
- Added rowless ordinary correction support for source-confirmed `summary_overrides`, emitting
  `KOR` with corrected references and summary totals without `FaWiersz`.
- Added rowless advance-correction support for source-confirmed `summary_overrides`, emitting
  `KOR_ZAL` with corrected references, `ZaliczkaCzesciowa`, and summary totals without
  `FaWiersz` or `Zamowienie`.
- Blocked `advance_order_total` on rowless summary corrections because that field targets
  `Zamowienie/WartoscZamowienia`, which rowless mode intentionally omits.
- Added rowless final-correction support for source-confirmed `summary_overrides`, emitting
  `KOR_ROZ` with final-settlement advance references and summary totals without `FaWiersz`.
- Enforced FA(3) corrected-buyer business rules for `Podmiot2K`: corrected buyer identifiers must
  match current buyer identifiers, and corrected buyer data requires matching `IDNabywcy` linkage.
- Added FA(3) `WarunkiTransakcji` contract/order reference output through
  `transaction_conditions.contracts` and `transaction_conditions.orders`.
- Added FA(3) `WarunkiTransakcji` transaction term output for lot numbers, delivery terms,
  contract exchange rate/currency, and intermediary entity marker.
- Added FA(3) `WarunkiTransakcji` transport-detail output through
  `transaction_conditions.transports`, including transport/cargo choices, order number, packaging
  unit, timestamp validation, XML output, prepare preservation, and source-extraction allowlisting.
- Added FA(3) transaction transport carrier and route-address output through
  `transaction_conditions.transports.*.{carrier_identity,carrier_address,shipping_from,shipping_via,shipping_to}`,
  including completeness checks and nested source-extraction allowlisting.
- Added FA(3) line/order procedure marker output through `lines.*.procedure`, including
  `ProceduraZ` output for advance order rows and validation that blocks `I_42`/`I_63` there.
- Added FA(3) Annex 15 line/order marker output through `lines.*.annex_15_marker=true`, emitting
  `P_12_Zal_15` or `P_12Z_Zal_15`.
- Added FA(3) line/order detail metadata output for `lines.*.supply_date`, `unique_id`, `sku`,
  `gtin`, `pkwiu`, `cn`, `pkob`, and `excise_amount`, including order-row `Z` variants and a guard
  that blocks unsupported advance/order-row `supply_date`.
- Added FA(3) margin-procedure output for confirmed margin rows, including `P_13_11` totals and
  selected `PMarzy` annotations.
- Added FA(3) taxi flat-rate line output through `lines.*.tax_regime="taxi_flat_rate"`, requiring
  `vat_rate=4` and emitting `P_13_4`/`P_14_4`.
- Added FA(3) special Title XII line output through `lines.*.tax_regime="special_xii"`, requiring
  `vat_rate_xii` and emitting `P_12_XII`/`P_12Z_XII` plus `P_13_5`/`P_14_5`.
- Added PLN advance-invoice output for `invoice_type="advance"`: draft lines are emitted as
  `Zamowienie`, received `advance_payments` are emitted as `ZaliczkaCzesciowa`, and prepare is
  blocked unless the received-payment sum matches the draft gross total.
- Added confirmed foreign-currency advance-invoice output: non-PLN `advance` drafts use the existing
  exchange-rate confirmation gate, require `advance_payments.*.currency_exchange_rate`, and emit
  `KursWalutyZ`, `P_14_*W`, and `KursWalutyZW`.
- Added FA(3) line VAT-treatment output for `zero_domestic`, `zero_wdt`, `zero_export`, `exempt`,
  `reverse_charge`, `out_of_scope_outside_territory`, and `out_of_scope_article_100`, including
  standard-row and advance-order-row schema codes plus reverse-charge `P_18=1`.
- Added VAT-exemption legal-basis gating for `vat_treatment="exempt"` and FA(3) `P_19` plus
  `P_19A`/`P_19B`/`P_19C` output.
- Added read-only `ksef_advise_vat_treatment` for VAT pushback before draft mutation. It reports
  missing cross-border facts or advisory candidate fields, and all suggestions require
  user/accountant confirmation.
- Changed cross-border consumer VAT advisory from a hard unsupported response to `needs_facts`
  pushback for OSS/IOSS, distance-sale, local-registration, destination VAT-rate, or consumer
  service place-of-supply evidence.
- Added PLN final settlement invoice output for `invoice_type="final"`: normal draft lines are
  emitted as `FaWiersz`, `advance_invoice_references` are emitted as `FakturaZaliczkowa`, and
  optional reference deductions are emitted in `Rozliczenie/Odliczenia`.
- Added confirmed foreign-currency final settlement invoice output: non-PLN `final` drafts now use
  the existing exchange-rate confirmation gate and emit `KodWaluty`, `P_14_*W`, and `KursWalutyZ`.
- Added standard correction invoice output for `invoice_type="correction"` in PLN or confirmed
  foreign currency: normal draft lines are emitted as correction `FaWiersz` rows,
  `correction_reason` is emitted as `PrzyczynaKorekty`, `corrected_invoice_references` are emitted
  as `DaneFaKorygowanej`, and `lines.*.before_correction=true` emits prior-state rows that subtract
  from correction totals.
- Added advance and final correction invoice output through `invoice_type="advance_correction"` and
  `invoice_type="final_correction"`, emitting FA(3) `RodzajFaktury=KOR_ZAL` and `KOR_ROZ` with
  before/after correction rows and corrected-invoice references.
- Added final-correction before-amount metadata output: `advance_amount_before_correction` and
  `advance_currency_exchange_rate_before_correction` now emit `P_15ZK` and `KursWalutyZK` on
  `invoice_type="final_correction"` as well as advance corrections.
- Added corrected-party correction blocks: `corrected_seller` emits FA(3) `Podmiot1K` and
  `corrected_buyers` emits `Podmiot2K`, with completeness checks, source-extraction allowlisting,
  prepare-token coverage, and a guard that blocks tax-ID changes requiring zero-value corrections.
- Added corrected-party address GLN output for `Podmiot1K`/`Podmiot2K`, with source-extraction
  allowlisting and a corrected-buyer address guard so GLN is not silently dropped.
- Added correction metadata output for `OkresFaKorygowanej`, `NrFaKorygowany`, `P_15ZK`, and
  `KursWalutyZK`.
- Added richer FA(3) payment output for paid status, partial payments, bank/factor accounts, and
  skonto terms.
- Relaxed paid-invoice payment completeness: `payment.settlement_status="paid"` with
  `payment.payment_date` no longer requires a payment method or due-date terms.
- Added FA(3) other-payment-method and descriptive payment-term output for `PlatnoscInna`,
  `OpisPlatnosci`, and `TerminOpis`.
- Added draft validation for standard and partial payment methods, accepting only the FA(3) method
  enum plus `transfer` as a `bank_transfer` alias unless `other_method=true` supplies a
  description.
- Added FA(3) payment link/IPKSeF output for `LinkDoPlatnosci` and `IPKSeF`, with draft validation
  for schema-shaped identifiers and link/identifier mismatches.
- Added generic FA(3) `Rozliczenie` settlement adjustments through `settlement.charges` and
  `settlement.deductions`, including computed totals, amount-due/overpayment guards, prepare
  preservation, and source-extraction allowlisting.
- Extended generic FA(3) `Rozliczenie` settlement adjustments to ordinary correction invoices,
  preserving correction balances as `DoZaplaty` or `DoRozliczenia`.
- Extended generic FA(3) `Rozliczenie` settlement adjustments to advance and advance-correction
  invoices, preserving user-supplied charges/deductions and computed `DoZaplaty`/`DoRozliczenia`
  balances.
- Extended generic FA(3) `Rozliczenie` settlement adjustments to tax-ID zero-value corrections,
  preserving computed `DoRozliczenia` balances while keeping `Podmiot1K`/`Podmiot2K` omitted.
- Added FA(3) `Stopka` footer support through `footer.additional_informations` and
  `footer.registries`, including registry validation, XML output, prepare preservation, and
  source-extraction allowlisting.
- Added `ksef_lookup_exchange_rate` backed by the official NBP Web API, including exact-date lookup,
  bounded prior-table fallback, PLN short-circuit, and advisory confirmation metadata.
- Added `ksef_lookup_counterparty` backed by the official MF VAT whitelist for domestic NIP/REGON
  lookups, including NIP checksum validation, provenance fields, and advisory confirmation metadata.
- Added optional MF VAT whitelist bank-account verification to `ksef_lookup_counterparty`, returning
  a separate advisory verification block with request provenance.
- Added a generic SQLite external lookup cache and wired MF VAT whitelist 200 responses through it
  with a 24-hour default TTL to reduce daily API-limit pressure.
- Added EU VAT/VIES validation to `ksef_lookup_counterparty` for `VatUe` identifiers, returning a
  separate advisory `eu_vat_verification` block with request provenance.
- Added official open KRS API enrichment to `ksef_lookup_counterparty` for `KRS` identifiers,
  returning advisory current-register candidate data and source provenance.
- Added optional GUS REGON/BIR SOAP enrichment to `ksef_lookup_counterparty` for explicit
  `GUS_REGON`, `GUS_NIP`, and `GUS_KRS` identifiers, including session login/logout, parsed
  advisory candidate data, and SQLite cache support.
- Added local source-document ingestion/search with SQLite FTS and draft field provenance attachment
  that blocks prepare until source-backed suggestions are explicitly confirmed.
- Added draft-start source links: `ksef_start_invoice_draft` now validates and stores existing
  `source_document_ids` as draft context while warning on missing ids.
- Hardened advisory confirmation state: draft start/update patch payloads now ignore internal
  `advisory_fields` and `field_provenance`; provenance and confirmation must use their dedicated
  tool paths. Direct provenance attachment rejects unsupported field paths, and confirmations only
  apply to existing supported advisory fields.
- Added optional vector/hybrid source-document retrieval using SQLite-stored embeddings and an
  OpenAI-compatible local embedding endpoint; retrieval remains advisory and does not mutate drafts.
- Added read-only local LLM source extraction through `ksef_extract_invoice_source`, returning
  source-backed field candidates that still require explicit provenance attachment and confirmation.
- Added MCP resources for FA(3) schema, glossary, invoice checklist, capabilities, sanitized
  seller profile, and knowledge-source catalog, plus guided prompts for issue/review/VAT/source
  workflows.
- Added `ksef_get_capabilities` and `ksef://capabilities`, a read-only machine-readable surface for
  supported invoice types, safety gates, advisory-source behavior, hard refusals, and pending
  manual/live smokes.
- Documented the remaining FA(3) hard-refusal cases as schema-boundary/business-rule limits rather
  than unfinished local builder work.
- Added Streamable HTTP startup support with FastMCP host/port settings, transport host/origin
  allowlists, and external OAuth/JWKS bearer-token validation; HTTP mode refuses startup unless
  resource-server settings are complete and bearer tokens include the configured required scope.
- Added automated stdio MCP subprocess smoke coverage and a Claude Desktop stdio setup guide for
  the local TEST-first path.
- Added tax-ID zero-value correction workflow through `invoice_type="tax_id_zero_correction"`,
  requiring before-correction rows plus zero-value after rows and avoiding `Podmiot1K`/`Podmiot2K`
  for erroneous NIP cases.
- Added confirmed foreign-currency tax-ID zero-value correction support through the existing
  non-PLN exchange-rate confirmation gate.
- Added KSeF certificate/XAdES authentication behind the existing gateway boundary, including TEST
  generated-certificate auth and configured PKCS#12 `.p12`/`.pfx` XAdES auth for read/write paths.
