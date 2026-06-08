# Implementation Plan

This plan translates `docs/main_spec.md` into implementation slices. Development follows red-green:
write failing tests for each slice, implement the minimum aligned code, then run verification.

## Verified Baseline

Checked on 2026-06-07:

- KSeF API changelog latest visible version: 2.6.0.
- Public KSeF docs URLs:
  - TEST: `https://api-test.ksef.mf.gov.pl/docs/v2`
  - DEMO: `https://api-demo.ksef.mf.gov.pl/docs/v2`
  - PRD: `https://api.ksef.mf.gov.pl/docs/v2`
- Live OpenAPI descriptors at `/docs/v2/openapi.json` report OpenAPI 3.0.4 and KSeF API
  2.6.0. Verified build identifiers:
  `2.6.0-te-20260528.3`, `2.6.0-tr-20260528.4`, and `2.6.0-pr-20260528.2`.
- KSeF API bases:
  - TEST: `https://api-test.ksef.mf.gov.pl/v2`
  - DEMO: `https://api-demo.ksef.mf.gov.pl/v2`
  - PRD: `https://api.ksef.mf.gov.pl/v2`
- `ksef2` pinned/local/PyPI version: 0.17.0; installed `__openapi_version__.py` reports 2.6.0.
- `mcp` pinned/local version: 1.27.2.
- FA(3) vendored schema path: `src/ksef_mcp/schemas/fa3/1-0E/definitions/schemat.xsd`;
  namespace `http://crd.gov.pl/wzor/2025/06/25/13775/`; `wersjaSchemy="1-0E"`.
- Certificate lifecycle tooling must read authenticated quotas from `GET /certificates/limits`.
  Static docs/changelog notes are only planning context.
- ChatGPT custom MCP apps: current OpenAI Help Center guidance says full MCP write/modify support
  is a Business and Enterprise/Edu beta on ChatGPT web; Pro custom MCP usage is read/fetch only.
- Runtime target: Python `>=3.12,<3.14`; local `uv` selected CPython 3.13 for dependency support.
- Official MCP Python SDK exposes `FastMCP.tool(..., annotations=...)` and
  `FastMCP.run(transport="stdio"|"streamable-http")`.

## Milestone 1: Skeleton And Safety Gates

Deliver:

- Python package scaffold with `uv`/`pyproject.toml`.
- Settings model with TEST defaults and production opt-in.
- SQLite migrations for TEST readiness, invoice drafts, confirmation tokens, and submission ledger.
- Dockerfile.
- `docker-compose.yml` for containerized Streamable HTTP deployment with persistent SQLite state and
  read-only seller profile mount.
- MCP server factory registering the public tool names and safety annotations.
- Stubbed tools that enforce safety gates before live KSeF calls exist.
- Automated stdio MCP subprocess smoke, executable `ksef-mcp-stdio-smoke`, and a Claude Desktop
  setup guide.

Acceptance:

- `pytest`, `ruff check .`, and `mypy src/ksef_mcp` pass.
- `ksef_session_status` reports env/NIP/auth/prod-send state without secrets.
- `ksef_test_connection_check` refuses real-NIP TEST use unless acknowledged.
- TEST readiness is trusted only when it matches the current NIP/auth/API context.
- `ksef_prepare_invoice` refuses while TEST readiness is missing.
- Automated stdio smoke initializes the server and verifies core tools, resources, prompts, and
  `ksef_session_status`.
- Manual Claude Desktop connection remains a separate smoke check before calling M1 fully complete.

## Milestone 2: KSeF TEST Read Path

Deliver:

- Real `ksef2` gateway for token auth and certificate/XAdES auth.
- Harmless TEST readiness call (`authentication.with_token` followed by authenticated
  `sessions.query(page_size=1)`, or certificate/XAdES equivalent).
- Read tools for session status, invoice listing, invoice download, and UPO.
- Local validation tools for NIP checksum and FA(3) XML using vendored XSDs.
- Mocked KSeF gateway tests.

Acceptance:

- Mocked integration tests cover auth failure, success, and persisted readiness.
- Mocked tests cover token auth, TEST generated-certificate auth, configured PKCS#12 certificate
  auth, and missing-certificate refusal outside TEST generated-certificate mode.
- Mocked tests cover metadata query, invoice download call shape, and explicit untrusted XML
  delimiting for `include_xml=true`.
- UPO download requires a `session_reference` plus exactly one of
  `ksef_reference_number`, `invoice_reference_number`, or `upo_reference_number`;
  tests cover validation, gateway delegation, the official REST route, and explicit untrusted XML
  delimiting for every selector mode.
- Submission-ledger idempotency is tested across a storage reopen; the payload hash ignores the
  volatile FA(3) `DataWytworzeniaFa` timestamp while preserving the actual XML for submission.
- FA(3) validation compiles the vendored XSD with no network access and reports schema errors.
- Optional live smoke authenticates against TEST only when credentials are provided.

## Milestone 3: Draft And Write Path

Deliver:

- Draft models and completeness engine.
- FA(3) builder and XSD validation.
- Confirmation-token store and durable idempotency ledger.

Current implementation status:

- Standard FA(3) draft prepare is implemented and validates against the vendored XSD for PLN and
  confirmed foreign-currency invoices. Non-PLN drafts require rate, source, effective date, and a
  confirmed exchange-rate basis before prepare; the generated XML includes `KursWalutyZ` and PLN VAT
  summary amounts.
- Simplified FA(3) invoices are supported with `invoice_type="simplified"` and emit
  `RodzajFaktury=UPR`, reusing the standard row/payment/totals path. Simplified invoices may use
  an identifier-only buyer for NIP, EU VAT, or no-ID branches; standard invoices remain strict, and
  simplified `Other` buyer IDs still require buyer country and address line 1.
- Standard FA(3) draft prepare preserves payment facts: `payment.split_payment=true` emits `P_18A=1`,
  `payment.settlement_status="paid"` with `payment.payment_date` emits `Zaplacono`/`DataZaplaty`,
  and does not require a payment method or due date. Partial statuses emit
  `ZnacznikZaplatyCzesciowej` and `ZaplataCzesciowa`, and rich bank-account and skonto details emit
  `RachunekBankowy`, `RachunekBankowyFaktora`, and `Skonto`. The payment path also supports FA(3)
  `PlatnoscInna`/`OpisPlatnosci` and descriptive `TerminOpis` deadlines when the source does not
  provide a standard method or concrete due date. Draft validation accepts only the supported FA(3)
  method enum (`cash`, `card`, `voucher`, `check`, `credit`, `bank_transfer`, `mobile`) plus
  `transfer` as a `bank_transfer` alias unless `other_method=true` carries the description.
  Confirmed
  `payment.payment_link` and `payment.ipksef` emit `LinkDoPlatnosci` and `IPKSeF` after the MCP
  validates the FA(3) identifier pattern and any link/identifier mismatch.
- Generic FA(3) settlement adjustments are supported on standard, simplified, advance, correction,
  tax-ID zero-value correction, advance-correction, final, and final-correction invoices.
  `settlement.charges` and `settlement.deductions` emit `Rozliczenie/Obciazenia` and
  `Rozliczenie/Odliczenia`; totals and `DoZaplaty`/`DoRozliczenia` are deterministic. Optional
  explicit balance fields are accepted only when they match the computed balance.
- FA(3) footer output is supported through `footer.additional_informations` and
  `footer.registries`, emitting `Stopka/Informacje` and `Stopka/Rejestry` with validation for
  KRS, REGON, BDO length, and empty registry rows.
- Domestic consumer/no-identifier buyers are supported with `buyer.identifier_type="None"` and no
  `buyer.identifier_value`; generated XML emits `BrakID=1`, and contradictory no-ID drafts that
  include an identifier value are blocked before prepare.
- Seller/buyer party metadata is supported for confirmed source/profile fields. Seller metadata
  emits address `GLN`, `PrefiksPodatnika`, `NrEORI`, and contact blocks. Buyer metadata emits
  address `GLN`, `NrEORI`, `NrKlienta`, `IDNabywcy`, and contact blocks. Seller metadata can be
  defaulted from `SELLER_PROFILE_PATH`.
- FA(3) `Podmiot3` third-party subjects are supported through `third_parties`. Each entry requires
  a name, explicit identity choice, and role; generated XML emits the matching `Rola` code, optional
  address GLN, `AdresKoresp`, `DaneKontaktowe`, share, customer number, EORI, and buyer ID.
  NIP, internal `IDWew`, EU VAT, Other-country/`NrID`, and no-ID branches are validated against
  FA(3) lexical requirements before XML generation. Custom roles are mutually exclusive with
  predefined roles. Buyer `JST=1`/`GV=1` markers require a matching
  `Podmiot3` recipient role (`jst_recipient`/`vat_group_recipient`) with NIP or internal ID so KSeF
  can make the invoice available to the actual unit/member. `share_percentage` is accepted only for
  `additional_buyer` rows, and `contacts` is limited to the FA(3) maximum of three rows.
- FA(3) `PodmiotUpowazniony` authorized subjects are supported through `authorized_subject`, with
  required name/NIP/address/role completeness and role-code output for enforcement authority, court
  bailiff, and tax representative. Optional EORI/contact data, primary address GLN, and
  correspondence address data are preserved in generated XML. `authorized_subject.email`/`phone`
  emits one shorthand contact row; explicit `authorized_subject.contacts` entries are supported up
  to the FA(3) maximum of three contact rows in total.
- Primary seller/buyer party extensions are now preserved where FA(3) supports them. Seller and
  buyer correspondence address fields emit `Podmiot1/AdresKoresp` and `Podmiot2/AdresKoresp`,
  seller-only `taxpayer_status` emits `StatusInfoPodatnika`, and `buyer.identity_country_code`
  keeps the `Other` buyer `KodKraju` separate from the buyer address country. Buyer NIP, EU VAT,
  Other-ID, identity-country, and no-ID contradictions are validated before XML generation.
- FA(3) advance and standard correction invoices support confirmed foreign currency. Non-PLN drafts
  keep the normal `exchange_rate.*` confirmation gate; non-PLN advance payments additionally require
  `advance_payments.*.currency_exchange_rate` so `KursWalutyZW` is emitted.
- FA(3) `Zalacznik` attachments are supported through `attachment.data_blocks`. Each block requires
  metadata and either one to ten short paragraphs or one or more typed tables. Table rows must match
  declared columns, and blank numeric cells require an explicit summary. Drafts that contain
  attachments now trigger the KSeF attachment-permission status check before
  `ksef_prepare_invoice` can issue a confirmation token; the same check is exposed as
  `ksef_check_attachment_permission`.
- Standard FA(3) draft prepare preserves `buyer.jst_subordinate_unit`,
  `buyer.vat_group_member`, `fp_invoice`, and `related_party_transaction` by emitting `JST`, `GV`,
  `FP`, and `TP`.
- Common FA(3) body metadata is supported through `issue_place`, `warehouse_documents`,
  `billing_period_start`, `additional_descriptions`, and `return_of_excise`. These emit `P_1M`,
  repeated `WZ`, `OkresFa` using `sale_date` as the period end, repeated `DodatkowyOpis`, and
  `ZwrotAkcyzy`.
- Special invoice annotations are supported as explicit draft flags: `cash_accounting` emits
  `P_16=1`, `self_billing` emits `P_17=1`, and `simplified_procedure` emits `P_23=1`.
- FA(3) new-means-of-transport annotations are supported through `new_transport_supply`, emitting
  `NoweSrodkiTransportu`, `P_22`, `P_42_5`, and one or more land/vessel/aircraft item rows.
- FA(3) `WarunkiTransakcji` contract and order references are supported through
  `transaction_conditions.contracts` and `transaction_conditions.orders`. Each reference requires
  at least one date or number and is emitted separately from advance-invoice `Zamowienie` rows.
- FA(3) `WarunkiTransakcji` transaction terms are supported through
  `transaction_conditions.lot_numbers`, `delivery_terms`, `contract_exchange_rate` with non-PLN
  `contract_currency`, and `intermediary_entity`.
- FA(3) `WarunkiTransakcji` transport details are supported through
  `transaction_conditions.transports`. This bounded slice includes transport/cargo choice fields,
  carrier identity/address, transport order number, packaging unit, start/end timestamps, and
  shipping route addresses.
- Standard FA(3) line generation preserves discounts, gross/net amount basis, explicit row totals,
  GTU markers, FA(3) procedure markers, and optional line detail metadata. Discounted draft
  previews and generated XML totals now use the same line amounts. Invoice rows emit
  `unit_net_price` as `P_9A`, `unit_price_gross` as `P_9B`, and source-confirmed explicit
  `net_amount`/`gross_amount`/`vat_amount` as `P_11`/`P_11A`/`P_11Vat`; `unit_net_price` and
  `unit_price_gross` are mutually exclusive, and explicit totals must be internally consistent.
  Advance and advance-correction `Zamowienie` order rows emit `unit_net_price` as `P_9AZ` and
  source-confirmed explicit `net_amount`/`vat_amount` as `P_11NettoZ`/`P_11VatZ`; when
  `unit_price_gross` is the input basis, the builder converts it to the computed net `P_9AZ`
  because FA(3) has no gross-unit order-row element. `gross_amount` drives
  `WartoscZamowienia`; optional source-confirmed `advance_order_total` can override
  `Zamowienie/WartoscZamowienia` on advance and advance-correction invoices without changing
  received-payment matching, preview gross totals, or `P_15Z`, but it is blocked for rowless
  summary corrections because those omit `Zamowienie`.
  Source-confirmed `summary_overrides` preserve explicit FA(3) summary buckets and `P_15`; draft
  validation requires `total_gross` to equal the supplied summary net and VAT buckets, and prepare
  previews use the same explicit totals emitted in XML. Ordinary, advance, and final corrections
  may omit `lines` when `summary_overrides` carries the corrected summary totals; other invoice
  types still require rows or order data.
  `lines.*.procedure` emits `Procedura` for invoice rows and `ProceduraZ` for advance order rows;
  `I_42` and `I_63` are blocked on advance order rows. Confirmed `annex_15_marker=true` emits
  `P_12_Zal_15` or `P_12Z_Zal_15`. Confirmed `unique_id`, `sku`, `gtin`, `pkwiu`, `cn`, `pkob`,
  and `excise_amount` emit invoice-row tags and advance-order `Z` variants.
  `lines.*.supply_date` emits standard-row `P_6A` and is blocked for advance order rows. Confirmed
  `lines.*.currency_exchange_rate` emits row-level `KursWaluty` on non-PLN
  standard/final/correction rows and is blocked for PLN invoices and advance order rows.
  Source-confirmed `lines.*.sale_category` can preserve an imported FA(3) `P_12`/`P_12Z`
  classification directly when it matches any supplied `vat_rate` or `vat_treatment`; it is
  blocked on margin, taxi flat-rate, and special Title XII rows.
- Margin procedure output is supported for explicitly marked margin lines. `lines.*.tax_regime`
  set to `margin` requires invoice-level `margin_procedure`, blocks `vat_rate` and
  `vat_treatment` on those lines, emits summary bucket `P_13_11`, and emits the selected `PMarzy`
  branch. The MCP does not calculate taxable margin from purchase costs.
- Taxi flat-rate output is supported for explicitly marked lines. `lines.*.tax_regime` set to
  `taxi_flat_rate` requires `vat_rate=4`, blocks `vat_treatment`, and emits summary buckets
  `P_13_4` and `P_14_4`.
- Special Title XII output is supported for explicitly marked lines. `lines.*.tax_regime` set to
  `special_xii` requires `vat_rate_xii`, blocks ordinary `vat_rate` and `vat_treatment`, and emits
  `P_12_XII`/`P_12Z_XII` plus summary buckets `P_13_5` and `P_14_5`.
- Standard and PLN advance line generation maps confirmed `vat_treatment` values to FA(3)
  `P_12`/`P_12Z` schema codes and summary buckets: domestic zero rate, WDT, export, exempt,
  reverse charge, outside-territory, and article-100 services. Reverse-charge treatment also emits
  the invoice-level `P_18=1` annotation. Exempt treatment requires exactly one confirmed
  `vat_exemption` legal basis and emits `P_19` plus `P_19A`, `P_19B`, or `P_19C`. Contradictory
  numeric rates are blocked before prepare.
- `ksef_advise_vat_treatment` provides read-only VAT pushback before draft mutation. It returns
  missing cross-border facts when buyer status/country, supply kind, movement/place-of-supply,
  VIES, export customs evidence, or exemption legal basis are not confirmed; suggested draft fields
  remain advisory and require explicit user/accountant confirmation before update. Cross-border
  consumer sales return `needs_facts` for OSS/IOSS, distance-sale, local-registration, destination
  VAT-rate, or consumer service place-of-supply evidence rather than an automatic treatment.
- Advance invoices are supported with `invoice_type="advance"` in PLN or confirmed foreign
  currency. Draft lines are emitted as FA(3) `Zamowienie` order rows, `advance_payments` are emitted
  as `ZaliczkaCzesciowa`, and draft completeness blocks prepare when the received-payment sum does
  not match the computed gross total. Non-PLN advance payments also require
  `currency_exchange_rate` for `KursWalutyZW`. Source-confirmed `advance_order_total` can preserve
  an authoritative FA(3) order total when it differs from the received advance amount, but it is
  allowed only on advance and advance-correction invoices with order rows and must be greater than
  zero.
- Final settlement invoices are supported with `invoice_type="final"` in PLN or confirmed foreign
  currency. Draft lines are emitted as normal FA(3) `FaWiersz` rows,
  `advance_invoice_references` are emitted as `FakturaZaliczkowa`, and optional reference
  deductions are emitted in `Rozliczenie/Odliczenia`.
- Correction invoices are supported with `invoice_type="correction"`,
  `invoice_type="advance_correction"`, and `invoice_type="final_correction"` in PLN or confirmed
  foreign currency. `invoice_type="tax_id_zero_correction"` supports PLN or confirmed
  foreign-currency zero-value corrections for erroneous seller or buyer NIP cases. Draft lines are
  emitted as FA(3) `FaWiersz` rows, or `Zamowienie` rows for advance corrections.
  `correction_reason` is emitted as
  `PrzyczynaKorekty`, `corrected_invoice_references` are emitted as `DaneFaKorygowanej`, and
  `lines.*.before_correction=true` emits prior-state rows that subtract from correction totals.
  Historical corrected party blocks are supported with `corrected_seller`/`corrected_buyers`,
  emitted as `Podmiot1K`/`Podmiot2K` only when the buyer identifier is unchanged; corrected buyer
  data requires matching `buyer.buyer_id` and `corrected_buyers.*.buyer_id` linkage. Optional
  corrected address GLN values emit inside those blocks; tax-ID zero corrections use corrected-party
  data for validation but omit those blocks. Correction metadata fields
  `corrected_invoice_period` and `corrected_invoice_number_override` emit `OkresFaKorygowanej` and
  `NrFaKorygowany`; `advance_amount_before_correction` and
  `advance_currency_exchange_rate_before_correction` emit `P_15ZK` and `KursWalutyZK` on advance
  and final-settlement corrections. Attachment-heavy invoice cases beyond current text/table blocks
  remain future slices.
- `ksef_submit_invoice` implements token lookup, expiry, production opt-in, durable ledger
  idempotency, token consumption, and the online-session send/UPO gateway behind mocked tests.
- `ksef_render_invoice_pdf` renders a local KSeF-like portrait PDF from the exact prepared FA(3)
  XML bound to a confirmation token, writes only to local disk, does not contact KSeF, and does not
  consume the token. Accepted KSeF numbers can be inferred from the submission ledger, while QR/link
  generation remains authoritative only in PDFs downloaded from KSeF.
- KSeF server authentication supports token mode and certificate/XAdES mode behind the same
  `ksef2` gateway boundary. In TEST certificate mode, the gateway can use the SDK-generated test
  certificate when no certificate path is configured. Configured certificate mode currently supports
  PKCS#12 `.p12`/`.pfx` files and uses XAdES auth for readiness, reads, UPO, attachment checks, and
  submit paths.
- `ksef_list_invoices` supports KSeF metadata roles for seller/sales, buyer/purchase,
  third-subject, and authorized-subject views, mapping them to the SDK roles `seller`, `buyer`,
  `third_subject`, and `authorized_subject`.
- `ksef_lookup_exchange_rate` calls the official NBP Web API over HTTPS. It first queries the exact
  requested date and, if NBP has no table for that date, queries a bounded historical range and
  returns the latest table on or before the requested date. The output remains advisory and requires
  explicit confirmation before draft use.
- `ksef_lookup_counterparty` calls the official MF VAT whitelist API for domestic NIP/REGON lookup.
  It returns legal/VAT candidates, account-number metadata, request provenance, and
  `requires_user_confirmation=true`; it does not mutate drafts.
- For `identifier_type=VatUe`, `ksef_lookup_counterparty` calls the official European Commission
  VIES REST API. It accepts a country-prefixed value or split `country_code` plus VAT number,
  returns `eu_vat_verification`, and treats source-provided name/address as advisory only. VIES is
  current-state validation; `as_of_date` is not used as a historical query date.
- For `identifier_type=KRS`, `ksef_lookup_counterparty` calls the official open KRS API
  `OdpisAktualny` endpoint. It returns legal name, KRS, NIP, REGON, legal form, status,
  registration date, address, and source provenance as advisory current-register data.
- For explicit `identifier_type=GUS_REGON`, `GUS_NIP`, or `GUS_KRS`,
  `ksef_lookup_counterparty` calls the official GUS REGON/BIR SOAP service when
  `GUS_REGON_API_KEY` is configured. It logs in, sends the returned session id only in the
  required `sid` HTTP header, searches `DaneSzukajPodmioty`, logs out best-effort, maps GUS name,
  NIP, REGON/KRS, legal-form hint, and address into advisory candidates, and caches parsed search
  results in SQLite with a 24-hour default TTL.
- When `bank_account` is provided, `ksef_lookup_counterparty` also calls the MF whitelist
  `/api/check/{nip|regon}/.../bank-account/...` endpoint and returns a separate
  `bank_account_verification` block. This bank-account check remains Polish/MF-only.
- MF VAT whitelist HTTP 200 payloads are cached in SQLite under `external_lookup_cache`; subject
  search and bank-account check calls use separate cache keys, with a 24-hour default TTL.
- Local source-document support is implemented with SQLite FTS plus optional SQLite-stored vectors.
  `KNOWLEDGE_MODE=vector|hybrid` uses a configured OpenAI-compatible local embedding endpoint to
  index source-document embeddings, and `ksef_search_source_documents` supports
  `search_mode=fts|vector|hybrid`. Source snippets are advisory only, and
  `ksef_extract_invoice_source` can use a configured local OpenAI-compatible chat model to propose
  source-backed invoice field candidates without mutating drafts. `ksef_attach_field_provenance`
  marks source-backed field suggestions unconfirmed until the user explicitly confirms them.
- `ksef_start_invoice_draft` accepts `source_document_ids`, validates them against local storage,
  persists existing ids as draft context, and returns warnings for missing ids without extracting or
  mutating invoice fields.
- Draft start/update patch payloads ignore internal `advisory_fields` and `field_provenance`; only
  `ksef_attach_field_provenance` can add provenance and only the explicit `confirmations` argument
  can mark a suggestion confirmed. Direct provenance attachment refuses unsupported field paths, and
  confirmations apply only to existing supported advisory fields.
- `ksef_start_invoice_draft` fills missing seller and payment defaults from `SELLER_PROFILE_PATH`
  when present. The supported profile format is JSON or a conservative `key: value` YAML subset;
  explicit seed fields take precedence over profile defaults.
- `ksef-mcp-test-readiness-smoke` is available as an executable pre-invoice smoke command. It
  calls the same harmless `ksef_test_connection_check` path used by MCP tools, persists TEST
  readiness only on successful authentication, and emits JSON next steps for real-NIP TEST
  acknowledgment and credential/config failures.
- Live KSeF TEST readiness passed on 2026-06-08 with real TEST credentials and persisted
  `test_ready=true`.
- MCP resources and prompts are registered for the FA(3) schema, glossary, field checklist,
  capabilities, sanitized seller profile, knowledge-source catalog, first-use checklist,
  issue-invoice workflow, first-use setup, monthly review, VAT explanation, and source extraction.
- Bounded MCP form elicitation is implemented for common primitive draft starter fields; complex,
  nested, unsupported, declined, or unavailable form cases continue through structured
  `missing_fields`.
- `ksef_get_capabilities` and `ksef://capabilities` expose supported invoice types, safety gates,
  advisory source behavior, hard refusals, and pending manual/live smokes so clients can push back
  before draft mutation or prepare. The hard-refusal surface includes unsupported advance order-row
  fields, rowless summaries outside supported correction types, and arbitrary binary attachments.
  A 2026-06-07 schema-boundary audit keeps `advance_order_i_42_i_63`,
  `advance_order_supply_date`, `advance_order_line_currency_exchange_rate`,
  `rowless_summary_non_correction`, and `arbitrary_binary_attachments` as intentional refusals
  rather than local builder backlog. Cross-border consumer VAT scheme handling remains advisory
  pushback: it requires explicit OSS/IOSS, destination-rate, local-registration, or consumer
  place-of-supply facts before draft mutation.
- Future FA(3) expansion should start from a concrete schema-backed user flow and add the same three
  layers: draft validation, deterministic builder output, and XSD-valid tests.
- Guarded live KSeF TEST invoice submission is available through `ksef-mcp-test-submit-smoke`;
  the guarded smoke passed on 2026-06-08 with real TEST credentials and explicit confirmation.
  The resulting TEST invoice was fetched back with `ksef_get_invoice`, and the matching UPO was
  fetched with `ksef_download_upo`.

Acceptance:

- Draft start/update/validate tools persist to SQLite and return missing-field checklists.
- Completeness blocks unsupported invoice types, unconfirmed advisory fields, missing payment,
  missing party/line fields, and foreign-currency drafts without confirmed exchange-rate basis.
- `ksef_prepare_invoice` checks TEST readiness and draft readiness before XML generation.
- Prepare never sends.
- Submit requires token and is idempotent by payload hash.
- TEST invoice send is opt-in and retrieves UPO.

## Milestone 4: Resources, Prompts, And Remote Transport

Current implementation status:

- MCP resources and prompts are registered for the FA(3) schema, glossary, invoice checklist,
  capabilities, sanitized seller profile, knowledge-source catalog, first-use checklist,
  issue-invoice workflow, first-use setup, monthly review, VAT explanation, and source extraction.
- The optional local knowledge setup guide in `docs/LOCAL_KNOWLEDGE.md` documents FTS-first
  source search plus optional vector/local-LLM profiles for 16-32 GB laptops.
- Draft start/update wrappers use bounded MCP form elicitation for common primitive starter fields
  when the client supports it, without changing the core draft API or bypassing validation.
- Streamable HTTP transport is wired through FastMCP. `MCP_TRANSPORT=http` uses
  `MCP_HTTP_HOST`/`MCP_HTTP_PORT` and refuses startup unless `MCP_PUBLIC_URL`, `OAUTH_ISSUER`,
  `OAUTH_AUDIENCE`, and `OAUTH_JWKS_URL` are configured.
- HTTP bearer tokens are validated as JWTs against the configured JWKS with issuer, audience,
  signature, expiry, issued-at, required-scope, and stable client-id checks. HTTP mode also configures
  FastMCP transport-security host/origin allowlists from the public URL. The server is a resource
  server only; token issuance, PKCE, Dynamic Client Registration, and user login stay with the
  external OAuth provider/host.
- Provider-specific deployment notes are documented in `docs/REMOTE_DEPLOYMENT.md`, including
  ChatGPT Apps, Claude.ai, Cloudflare, Auth0, Clerk, Stytch, WorkOS, Client ID Metadata Documents,
  Dynamic Client Registration, and the required live smoke path.

Remaining:

- Live Streamable HTTP/OAuth smoke with a real hosted URL and OAuth provider.
- Manual Claude Desktop stdio smoke.
- Future FA(3) expansion only when a concrete schema-backed user flow requires it.
