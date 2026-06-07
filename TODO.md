# TODO

## Active: Milestone 1

- [x] Create Python package scaffold.
- [x] Implement settings with safe TEST defaults.
- [x] Implement SQLite readiness state.
- [x] Add SQLite migrations for drafts, confirmation tokens, submission ledger, and readiness.
- [x] Add Dockerfile.
- [x] Add docker-compose.yml for containerized Streamable HTTP deployment.
- [x] Register initial MCP tools with annotations.
- [x] Make `ksef_test_connection_check` enforce real-NIP TEST acknowledgment.
- [x] Make TEST readiness bind to current NIP/auth/API context.
- [x] Make `ksef_prepare_invoice` refuse before TEST readiness.
- [x] Add automated stdio MCP smoke test and Claude Desktop setup doc.
- [x] Add executable stdio self-check command before manual desktop-client setup.
- [x] Add local seller-profile template and keep the real seller profile ignored.
- [x] Add local configuration check command for env, NIP, auth, seller-profile placeholders, and
      seller-profile NIP consistency.
- [x] Add validated first standard-invoice seed example for the personal draft flow.
- [x] Add no-network first-draft dry-run command using temporary SQLite storage.
- [x] Add combined local preflight command for config, stdio, and first-draft checks.
- [x] Add readiness/completion audit doc for personal flow and remaining manual gates.
- [x] Add manual smoke runbook for external gates and pass evidence.
- [x] Add redacted Claude Desktop config preview command.
- [x] Add redaction-safe manual smoke evidence template command.
- [x] Add manual smoke evidence redaction-check command.
- [x] Run tests red, then green.
- [ ] Manually connect the stdio server in Claude Desktop.

## Active: Milestone 2 Preparation

- [x] Write failing tests for real `ksef2` TEST gateway behavior behind a fake/mocked SDK boundary.
- [x] Wire real `ksef2` token authentication for TEST behind an injectable client factory.
- [x] Wire KSeF certificate/XAdES authentication behind the same gateway boundary.
- [x] Implement harmless authenticated TEST readiness query in code.
- [x] Add executable pre-invoice TEST readiness smoke command.
- [x] Add guarded executable TEST submit smoke command for optional live credential runs.
- [ ] Run optional live TEST readiness smoke with real credentials.
- [x] Implement read tools: session status, list invoices, get invoice.
- [x] Support KSeF invoice metadata roles for sales, purchase, third subject, and authorized subject.
- [x] Implement UPO read tool.
- [x] Verify current KSeF base URLs, OpenAPI 2.6.0 builds, FA(3) 1-0E schema,
      `ksef2==0.17.0`, and certificate-limit source rules against current sources.
- [x] Implement local NIP checksum validation.
- [x] Vendor FA(3) XSD files for offline validation.
- [x] Implement FA(3) XML validation.
- [x] Add mocked KSeF gateway tests for readiness/list/get.
- [x] Add mocked UPO integration tests.

## Active: Milestone 3 Draft/Write Path

- [x] Draft completeness engine.
- [x] Draft start/update/validate tools backed by SQLite.
- [x] Apply missing seller/payment defaults from `SELLER_PROFILE_PATH` when starting drafts.
- [x] Make `ksef_prepare_invoice` use draft validation before XML building.
- [x] FA(3) builder and deterministic totals for standard/final PLN and confirmed foreign-currency invoices.
- [x] Add simplified FA(3) invoice generation with `RodzajFaktury=UPR`.
- [x] Add minimal buyer support for simplified FA(3) invoices.
- [x] Preserve line discounts and GTU markers in standard FA(3) invoices.
- [x] Preserve split-payment marker in standard FA(3) invoices.
- [x] Add tested domestic B2C/no-ID buyer support with `BrakID`.
- [x] Add FA(3) seller/buyer party metadata for GLN, EORI, seller VAT prefix, contacts,
      customer number, and buyer ID.
- [x] Preserve FA(3) seller/buyer correspondence addresses and seller taxpayer status.
- [x] Keep `buyer.identity_country_code` separate from buyer address country for FA(3) Other IDs.
- [x] Validate buyer NIP, EU VAT, Other ID, identity-country, and no-ID branches before prepare.
- [x] Add basic FA(3) `Podmiot3` third-party role support.
- [x] Add stricter `Podmiot3` role validation for custom roles and buyer JST/GV recipients.
- [x] Limit FA(3) `Podmiot3` share percentage to additional-buyer rows.
- [x] Validate FA(3) `Podmiot3` internal IDs against the `IDWew` pattern.
- [x] Validate FA(3) `Podmiot3` NIP, EU VAT, Other country/ID, and no-ID identity branches.
- [x] Add FA(3) `Podmiot3` correspondence address and contact output.
- [x] Align FA(3) `Podmiot3` contact rows with the schema maximum of 3.
- [x] Add text FA(3) `Zalacznik` attachment block support.
- [x] Add FA(3) `Zalacznik` attachment table support.
- [x] Add KSeF attachment-permission check before preparing attachment invoices.
- [x] Add FA(3) `PodmiotUpowazniony` authorized-subject support.
- [x] Add FA(3) `PodmiotUpowazniony` address GLN and correspondence address support.
- [x] Add explicit FA(3) `PodmiotUpowazniony` contact rows up to the schema maximum of 3.
- [x] Preserve JST/GV buyer markers and FP/TP invoice markers in standard FA(3) invoices.
- [x] Add explicit cash-accounting, self-billing, and simplified-procedure FA(3) annotations.
- [x] Add FA(3) new-means-of-transport annotations.
- [x] Add FA(3) `WarunkiTransakcji` contract/order references.
- [x] Add FA(3) `WarunkiTransakcji` transaction terms.
- [x] Add FA(3) `WarunkiTransakcji` transport details.
- [x] Add FA(3) `WarunkiTransakcji` transport carrier and route addresses.
- [x] Preserve FA(3) line/order procedure markers.
- [x] Preserve FA(3) Annex 15 line/order markers.
- [x] Preserve FA(3) line/order detail metadata for supply dates, identifiers, classifications, and
      excise amounts.
- [x] Preserve source-confirmed FA(3) line/order sale categories (`P_12`/`P_12Z`).
- [x] Add FA(3) row-level `KursWaluty` output for confirmed non-PLN invoice rows.
- [x] Add FA(3) invoice-row gross unit price and explicit net/VAT/gross amount support.
- [x] Add FA(3) advance-order explicit net/VAT/gross amount support.
- [x] Accept FA(3) advance-order gross unit price input by converting it to net `P_9AZ` output.
- [x] Add source-confirmed FA(3) advance order total override support.
- [x] Add FA(3) explicit summary override support.
- [x] Add FA(3) rowless summary correction support.
- [x] Add FA(3) rowless advance-correction summary support.
- [x] Add FA(3) rowless final-correction summary support.
- [x] Add FA(3) margin-procedure output for confirmed margin lines.
- [x] Add FA(3) taxi flat-rate line output.
- [x] Add FA(3) special Title XII line output.
- [x] Add PLN advance-invoice FA(3) generation with received-payment completeness checks.
- [x] Add confirmed foreign-currency advance-invoice FA(3) generation.
- [x] Map non-standard line VAT treatments to FA(3) `P_12`/`P_12Z` and summary buckets.
- [x] Require and emit VAT-exemption legal basis for `vat_treatment="exempt"`.
- [x] Add read-only advisory VAT-treatment pushback before cross-border draft updates.
- [x] Make cross-border consumer VAT advisory return missing OSS/IOSS/local-registration facts
      instead of a hard unsupported response.
- [x] Add PLN final settlement FA(3) generation with advance-invoice references.
- [x] Add confirmed foreign-currency final settlement FA(3) generation.
- [x] Add standard correction FA(3) generation with corrected-invoice references and prior-state rows.
- [x] Add confirmed foreign-currency standard correction FA(3) generation.
- [x] Add advance-correction FA(3) generation with `RodzajFaktury=KOR_ZAL`.
- [x] Add final-correction FA(3) generation with `RodzajFaktury=KOR_ROZ`.
- [x] Add final-correction `P_15ZK`/`KursWalutyZK` before-correction amount metadata.
- [x] Add corrected-party FA(3) `Podmiot1K`/`Podmiot2K` support.
- [x] Preserve corrected-party address GLN in FA(3) `Podmiot1K`/`Podmiot2K`.
- [x] Enforce FA(3) corrected-buyer identifier equality and `IDNabywcy` linkage for `Podmiot2K`.
- [x] Add tax-ID zero-value correction workflow with before/zero rows.
- [x] Add confirmed foreign-currency tax-ID zero-value correction support.
- [x] Add FA(3) correction metadata for corrected periods, corrected-number override, and
      advance-correction before amounts.
- [x] Add FA(3) common body metadata for issue place, WZ, billing periods, additional descriptions,
      and excise-refund marker.
- [x] Add richer FA(3) payment state, partial-payment, bank/factor-account, and skonto output.
- [x] Allow already-paid invoices with payment date and no method/due-date terms.
- [x] Add FA(3) other-payment-method and descriptive payment-term output.
- [x] Validate standard and partial payment methods against the supported FA(3) enum before prepare.
- [x] Add FA(3) payment link/IPKSeF output.
- [x] Add generic FA(3) settlement charges/deductions output.
- [x] Extend generic FA(3) settlement charges/deductions to ordinary correction invoices.
- [x] Extend generic FA(3) settlement charges/deductions to advance and advance-correction invoices.
- [x] Extend generic FA(3) settlement charges/deductions to tax-ID zero-value corrections.
- [x] Add FA(3) footer text and registry output.
- [x] Durable confirmation-token store and submission ledger.
- [x] `ksef_submit_invoice` token, prod-gate, ledger-idempotency, mocked send/UPO path.
- [x] Implement NBP exchange-rate lookup tool.
- [x] Implement MF VAT whitelist counterparty lookup for domestic NIP/REGON.
- [x] Add MF VAT bank-account verification to counterparty lookup.
- [x] Add SQLite cache for MF VAT lookup API limits.
- [x] Add SQLite FTS source-document ingest/search.
- [x] Persist validated `source_document_ids` as draft context on draft start.
- [x] Add draft field provenance attachment with confirmation blocking.
- [x] Prevent draft start/update patches from directly mutating advisory confirmation state.
- [x] Reject unsupported provenance field paths and ignore unsupported/non-existing confirmation keys.
- [x] Add read-only capability/refusal surface for supported, advisory, and unsupported invoice
      paths.
- [x] Audit remaining FA(3) hard-refusal cases against FA(3) schema:
      `advance_order_i_42_i_63`, `advance_order_supply_date`,
      `advance_order_line_currency_exchange_rate`, `rowless_summary_non_correction`, and
      `arbitrary_binary_attachments` are intentional schema/business-rule boundaries, not local
      builder backlog.
- [ ] Optional live TEST invoice send smoke with real credentials.
- [x] Add EU VIES counterparty validation.
- [x] Add optional KRS enrichment.
- [x] Add optional GUS REGON enrichment.
- [x] Add vector/embedding source-document retrieval.
- [x] Add local LLM extraction adapter for source documents.
- [x] Add local knowledge/LLM setup guide for 16-32 GB laptops.

## Active: Milestone 4 MCP Resources/Prompts

- [x] Add FA(3) schema, glossary, invoice checklist, capabilities, seller profile, and
      knowledge-source resources.
- [x] Add guided prompts: issue invoice, monthly review, VAT explanation, source extraction.
- [x] Add first-use checklist resource and setup prompt for TEST-first personal onboarding.
- [x] Keep capabilities output aligned with first-use resources and terminal preflight commands.
- [x] Add bounded MCP form elicitation for common primitive starter draft fields.
 
## Later

- [x] Add Streamable HTTP transport startup with external OAuth/JWKS bearer-token validation.
- [x] Add provider-specific remote deployment notes and client-registration guidance.
- [x] Add no-network remote HTTP/OAuth preflight command before the hosted live smoke.
- [ ] Run live HTTP OAuth smoke with a real hosted URL and OAuth provider.
- [ ] Evaluate future FA(3) schema-backed branches only as concrete user flows arise, with draft
      validation, deterministic builder output, and XSD-valid tests.
