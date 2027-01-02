# Roadmap — full electricity cost engine

HACS b10 reached 100% energy, price and matched coverage for November and December to date. b11 added independent sensors. The first December close was blocked by a shared Recorder gap; the published 2027.1.0b2 saved December as a partial archive and the maintainer verified meter calibration and restart persistence. The first complete append remains open; next ordinary close is February 1.

## Scope and principles

- Separate electricity retail and grid contracts; provider names are optional metadata, not a source of assumed tariffs. Manual/custom providers and charges first.
- Support direct subscriptions and tenant/submeter installations. The measured branch is the energy boundary, not necessarily the billing boundary.
- The reference installation has a separate meter for a rented part of a property. A pool also passes through that meter but has no separate measurement. Do not model or estimate pool consumption separately or deduct it. Optional future residual consumption label "Other / Pool" is unverified and outside the initial scope.
- Unknown provider, fuse rating, tariff and allocation remain unknown, not zero. Explicit zero is permitted. No requirement to know these before development.
- Retain current external cost sensors as a legacy mode; new engine is opt-in. Never add calculated charges to existing totals without knowing their scope.
- Preserve historical costs and provenance; distinguish measured, calculated, estimated and incomplete amounts. No retroactive application of current tariffs.
- English internal keys, Swedish/English UI; all calculation in Python, JS presentation only.

## Milestones

### b1 — contract model and configuration
- [x] Independent retail, grid and billing histories with inclusive local dates and duplicate protection.
- [x] Retail provider, spot/fixed/monthly variable price model, markup, fixed price, monthly fee, VAT basis and optional external price source.
- [x] Grid provider, optional fuse rating, transfer charge, monthly subscription, VAT basis and optional demand charge flag. See b6 for time windows.
- [x] Optional direct/submeter agreement, measured energy share and independent retail/grid/demand fee allocations by percentage or monthly amount.
- [x] Setup and reconfiguration in Swedish and English. Unknown values stay blank. Legacy sources work without a contract.
- [x] Versioned config entry data, one update after validation, lazy initialization and disk reload test. See [HANDOFF.md](HANDOFF.md) for storage details.
- [x] Maintainer installed b1 through HACS and visually reviewed all three contract forms without blockers.
- [ ] Verify persistence after a live HA restart.

### b2 — cost engine and tariff history
- [x] Opt-in Python calculation, Decimal normalization, explicit VAT and independent billing allocations. External totals stay separate.
- [x] Dated 2026/2027 energy tax, regional reduction and manual rate. See [external verification and official references](COST_ENGINE.md#swedish-energy-tax-and-vat).
- [x] Align Recorder energy increments and historical prices, including quarter-hour changes. Handle missing data, resets, negative rates and DST.
- [x] Separate provisional and invoiced monthly rates. Accrue fixed fees per local calendar day and project full-month charges.
- [x] Versioned daily costs with provenance, restart recovery, historical backfill and explicit recalculation revisions.
- [x] Expose costs, averages, quality, coverage and forecast inputs as statistics sensor attributes. Clarify billing labels and conditionally display relevant fields.
- [x] Maintainer reviewed b2 on Raspberry Pi with CE enabled, incomplete terms, Recorder, external sensors and monthly history. See [runtime observations](HANDOFF.md#b2-runtime-observations).
- [ ] Investigate coverage gaps and differing energy readings, verify a live restart, measure computation time and Recorder load, and check live price settings before any future combination.

### b3 — dashboard
- [x] Preserve the compact card, automatic IDs, original sources when disabled and labelled fallback on incomplete input. Distinguish estimated and calculated totals. Limit projections to the current month.
- [x] Provide balanced VAT-inclusive and exclusive breakdowns, contract details and quality diagnostics in Swedish and English.
- [x] Render three monthly charts with signed stacks from cached daily history, separate cost sources and explicit coverage. Preserve expansion and VAT state on sensor refresh.
- [x] Exercise rounding, gaps, revisions, long histories and frontend modes. Synchronize backend, card, loader and manifest versions.
- [x] Maintainer visually reviewed b3 on live HA. See [b3 observations](HANDOFF.md#b3-runtime-observations) for verified features, layout regressions and the price label discrepancy.
- [ ] Check mobile layout, cache refresh, actual bills and tenant allocation.

### b4 — UI Polish & Corrections
- [x] Restore compact consumption, cost, accordion and specification layouts using card width. Format specification charges to two decimals and group missing terms and tariff references.
- [x] Fit four months at 480–500 px. Keep individual scroll offsets and show shared status once per chart. Keep legacy and CE presentation separate.
- [x] Derive the first observed price date from the same data used for annual extrema. Test both price sources, gaps and local year rollover.
- [x] Exercise the four cost modes across nine widths and two themes in Chromium with simulated HA data.
- [x] Maintainer approved HACS b4 in HA, including the two-column layout, history scrolling and price history start.

### b5 — archive and legacy cleanup
- [x] Implement separate admin migration, enable and disable actions. Keep files outside HACS. Test interrupted writes, missing months, restart and diagnostics on synthetic data.
- [x] Document the [dependency inventory, safety checks and rollback](ARCHIVE.md) from the Energy Insights side.
- [x] Review HA_Garaget/dev at `6ea0fc8`, both archive scripts, the staged migration, templates, utility meters, period and untracked packages and exported dashboard dependencies. Verify both CSV headers and parse both Git samples in memory.
- [x] Preserve legacy columns, historical bytes and missing price fields. Flag old day-boundary anomalies. Keep CE exports separate.
- [x] Verify local calendar calculations, DST, rollover, power, price units, utility conflicts and interrupted Store recovery with automated tests.
- [x] Install b5 via HACS and pass HA Core Check. Confirm the legacy automation stays off after restart.
- [x] Migrate the live CSV. The original, destination and both CSV backups were byte-identical at 756 bytes each. See [b5 runtime verification](HANDOFF.md#b5-runtime-verification) for the shared SHA-256 and diagnostics.
- [x] Confirm Python archiving remains active after restart with unchanged history, three months through November 2026, zero pending months and no errors. The September boundary flag remains.
- [ ] Confirm a full external HA backup, check for other external writers and measure Recorder load on the Pi.
- [x] Verify the December partial close on 2027-01-01 and unchanged CSVs after b2 installation; see [runtime verification](HANDOFF.md#202710b2-runtime-verification).
- [ ] Verify the [first complete live monthly close](HANDOFF.md#first-live-monthly-close) at the next eligible close (January on 2027-02-01, no earlier than 01:00 HA local time). Confirm a single new row if eligible, unchanged historical bytes and no duplicates after restart.
- [ ] Verify actual Nord Pool settings, live writer IDs, external consumers, year rollover, period selection and forecasts. Compare the new row with the original method.
- [ ] Keep all legacy files and the original CSV. Leave the legacy automation off. Defer retirement until the monthly close, Python parity and dependency audit have been verified.

### b6 — monthly area pricing and advanced tariffs

HACS b6 was published at `b3b6b73` after the b5 restart checks. See [Cost engine](COST_ENGINE.md) for calculation rules and [handoff](HANDOFF.md) for verification.

- [x] Add an elapsed, time-weighted monthly area price, separate from metered spot and the supplier's monthly rate. Preserve negative intervals, DST and gap diagnostics.
- [x] Separate signed variable fees, markup and energy. Support dated rates, monthly inputs and explicitly selected last-known estimates. Keep invoice entries optional and retain earlier revisions.
- [x] Allocate annual fees over calendar days and preserve independent billing shares. Leave b5 contracts and archived CSV amounts intact.
- [x] Add optional manual demand tariffs with interval length, peak count, distinct days, windows, seasons and exclusions. Apply the alternate transfer rate in its window.
- [x] Require external site billing data for a positive demand share on a submeter. Support zero and agreed payments.
- [x] Reuse compact price and peak data, localize the existing forms and details, and test DST, partial periods, VAT, allocations, reloads and b5 compatibility.
- [x] Review available supplier interfaces. No independently itemized historic fee source was verified.
- [ ] Verify provider documents and API terms before adding any presets or automatic supplier fee retrieval.
- [ ] Reconcile full billing periods privately, including the September baseline. Check the actual tariff's calendar, peak and proration rules, mobile UI, loader cache, persistence, runtime and Recorder load on the Pi.
- [ ] Complete every outstanding b5 check above, especially the first live monthly close.

### b7 — Contract Management & VAT Handling

Released through HACS at `7dc496c`. See [b7 runtime verification](HANDOFF.md#b7-runtime-verification).

- [x] Record the b6 runtime outcome and missing sensor limitation in [the handoff](HANDOFF.md#b6-runtime-verification).
- [x] Separate the optional spot sensor VAT basis from contract amounts for individual spot and automatic monthly averages. Preserve b6 inheritance and show the two bases in diagnostics.
- [x] Separate new versions from corrections in all five schedules. Lock the selected date, prefill saved terms, confirm historical impact and publish the update atomically.
- [x] Preserve superseded inputs and calculation revisions. Include downstream carried fees and partial boundary months. Recheck cache compatibility when a correction keeps the same date.
- [x] Localize forms and diagnostics, fix literal newline escapes and test the complete correction path with synthetic data.
- [x] Verify existing installation compatibility, saved terms, archive diagnostics and prefilled retail data.
- [ ] Complete the missing price source and verify prices, VAT, carried fees and billing allocation against private evidence. Recheck persistence and archive diagnostics after a live restart.
- [ ] Retain every open b5 and b6 check, including the first complete CSV append after the December partial close.

### b8 — Price Entity Selector & Configuration Fixes

Released through HACS at `debf1f7`. See [b8 runtime verification](HANDOFF.md#b8-runtime-verification).

- [x] Reproduce the empty price picker in the HA frontend filter and omit the empty device class constraint. Cover active registered and state-only sensors, new terms, corrections, prefill and independent sensor VAT.
- [x] Address raw field names and outdated VAT and new-date guidance. Load Swedish and English translations for the actual form steps, including distinct correction instructions.
- [x] Verify sensor selection, translations, contract correction and independent VAT in live HA.
- [ ] Finish the open financial, persistence, Pi performance and monthly close checks above.

### b9 — Historical Price Recovery & Source Normalization

Released through HACS at `46bc236`. See [b9 runtime verification](HANDOFF.md#b9-runtime-verification).

- [x] Reproduce the b8 Recorder-only path. Check the custom Nord Pool service and sensor code, year type, units, VAT, source matching and cache compatibility.
- [x] Recover missing area prices for completed local days and elapsed intervals. Reuse compatible ledger data, bound service calls and fall back to Recorder. Keep individually weighted spot separate.
- [x] Report price coverage, rejected inputs, cache hits and missing time ranges. Keep energy gaps independent and preserve prior revisions.
- [x] Test the anonymized November and December benchmarks, partial intervals, DST, year rollover, outages, restart and VAT.
- [x] Verify [recovery diagnostics](COST_ENGINE.md#historical-price-recovery) on the live December period. Price coverage reached 100% with two calls. Verify retained agreements, VAT and active archiving.
- [ ] Check restart, prior revisions and Pi load. November coverage was confirmed in b10. Keep the first monthly close and all earlier outstanding checks open.

### b10 — Energy Gap Recovery & UI Diagnostics

- [x] Reproduce the reported December 9–10 midnight gap with synthetic data and verify the hourly fallback without double counting.
- [x] Verify cumulative sums against meter states and reset markers before day splitting. Conserve kWh and identify estimated timing. Block ambiguous month, tariff, spot and demand allocations.
- [x] Reproduce November rollover coverage of 3.33% with one stored day. Test selection, revision retention and restart.
- [x] Separate Recorder, price, energy and CE diagnostics in both languages. Add the supported local integration icon and test 72 additional browser combinations.
- [x] Confirm missing statistics and recovery of 0.210 kWh at midnight. Record [November and December runtime results](HANDOFF.md#b10-runtime-verification), including the carried variable fee and forecast.
- [ ] Verify persistence, icon and diagnostics on the live installation. Keep Pi load, billing and all earlier outstanding checks open.

### b11 — Price & Cost Sensors

- [x] Add [five opt-in price and cost sensors](COST_ENGINE.md#price-and-cost-sensors) with stable IDs and localized names.
- [x] Share the current local month across period selections and use the active contract and transfer window for the current price. Keep subscription and demand fees out of all three kWh prices.
- [x] Verify the b10 financial references, negative prices, repricing, allocation, rollover, restart, missing data and HA registry behavior.
- [ ] On an approved HACS build verify live spot updates, period independence, external calculations and restart. Measure Pi load and Recorder writes. Preserve the December partial archive and verify the next eligible complete close.

### 2027.1.0b1 — Archive Recovery & Meter Calibration

- [x] Recover missing intervals from Recorder, verify cumulative readings and daily bounds, require peak evidence and preserve the CSV journal.
- [x] Add administrator calibration and reset with separate history and a display-only sensor.
- [x] b1 runtime confirmed December differences and independent January reset readings. Five-minute evidence expired. The highest day was established, the lowest day and full peak coverage were not.

### 2027.1.0b2 — Partial Archive & Data Quality

- [x] Inventory the separate Develco tracker in HA_Garaget at 6ea0fc8. Preserve field-level evidence, verified legacy totals and unknown values in a versioned supplement. Keep the strict CSV journal and CE ledger independent.
- [x] Exercise later closes, interrupted completion, both languages, tracker conflicts and archive isolation.
- [x] Publish b2 via HACS at `f24c433`; verify December partial status, no pending/blocked months, verified cumulative totals, tracker provenance and unknown secondary fields in live HA.
- [x] Verify identical original and active 756-byte CSV files, and persistence of the December partial record after restart.
- [x] Verify positive meter calibration, raw/calibrated increments, retained offset and one history entry after restart.
- [ ] Recheck baseline SHA-256 and backup files; verify first complete CSV append at the next eligible close, including that December does not block January.
- [ ] Check visual presentation, negative calibration and reset, unchanged consumption/cost totals, raw meter freshness, isolation and Pi load. Keep all earlier runtime checks open.

### 2027.1.0b3 — Calibrated meter serialization

- [x] Reproduce the states endpoint failure locally and verify HTTP 200 with fractional, zero and unavailable readings.
- [ ] Verify REST and WebSocket updates on the Pi after the HACS upgrade.

### 2027.1.0b4 — Meter Synchronization & Energy Recovery

- [x] Add administrator preview and confirmation, signed calibration comparison with positive loss only, immutable event revisions, elapsed-time allocation and separate estimated CE presentation.
- [x] Add the collapsed bilingual meter panel and synthetic layout, restart and period tests. Inspect HA_Garaget, ZHA and Toolkit and document [external dependencies](METER_SYNC.md).
- [x] Pi restart verified persistent offset, history, one active adjustment, corrected consumption and CE, full coverage, preserved December partial close and no pending closes or errors. Legacy automation remains disabled.

### 2027.1.0b5 — Meter Synchronization & Diagnostics

- [x] Share live readings, handle unavailable and restored states, show the sync blocker, optional electric Metering warnings and expiry. Exercise signed jumps and interrupted transactions offline.
- [x] Pi verified live raw and calibrated statistics, history, single recovery, full coverage, healthy CE, partial December, idle archive, disabled legacy, panel and uncached healthy status. See HANDOFF.
- [ ] Verify persisted observation after restart, live REST and WebSocket, Pi load, CE revisions and January close. Confirm manufacturer documentation and Energy Dashboard sources separately.

### 2027.1.0b6 — Continuous Energy & Meter Health

- [x] Introduce an isolated forward-only comparison, optional diagnostic entities, daily automation example and read-only inventory.
- [ ] Validate the [shadow and health procedure](METER_SYNC.md#b6) on the Pi. Reconcile reset handling, power loss, gaps, ambiguous jumps and storage durability before considering a statistics class or migration.
- [ ] Keep direct device synchronization blocked until every downstream consumer can exclude a technical jump and an independent physical readback is verified. No changes to HA_Garaget or Device Maintenance are included.

### Stable — after verification
- [ ] Obtain maintainer approval after runtime, persistence, performance, billing and migration checks.

## Release gates

Develop on dev; CI before promotion to beta; install only HACS prereleases for runtime testing. Main remains stable until accepted. No manifest bump for planning-only commits. Each beta has synchronized versions and explicit acceptance checks. Multi-site and automatic provider tariff retrieval deferred; keep model extensible without changing existing single-entry behavior.

## Reference installation — open inputs

- Retail terms were completed in b8. Compare normalized prices with the actual sensor and billing evidence. Keep private contract amounts outside Git.
- Verify the saved grid, subscription and demand terms against provider documentation.
- Verify tenant allocation privately. No separate pool measurement or deduction is available.
- Meter boundary: rented branch including pool, not whole property.
- Gross/net inputs inventoried in [COST_ENGINE.md](COST_ENGINE.md). Template formulas were verified in HA_Garaget. Upstream price settings and invoice scope remain unverified.
- Required evidence: retail/grid invoices or tariff sheets and agreed tenant allocation, when available.
