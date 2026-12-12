# Roadmap — full electricity cost engine

2026-12-12 — b1 implemented for development and local validation. Baseline `2026.10.1b4`. Development version `2026.12.0b1` awaits review and release approval.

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
- [x] Grid provider, optional fuse rating, transfer charge, monthly subscription, VAT basis and optional demand charge flag. Time windows remain in b5.
- [x] Optional direct/submeter agreement, measured energy share and independent retail/grid/demand fee allocations by percentage or monthly amount.
- [x] Setup and reconfiguration in Swedish and English. Unknown values stay blank. Legacy sources work without a contract.
- [x] Versioned config entry data, one update after validation, lazy initialization and disk reload test. See [HANDOFF.md](HANDOFF.md) for storage details.
- [ ] Review CI for the new revision. After approval, smoke-test the HACS prerelease with a legacy installation and a new entry.

### b2 — cost engine and tariff history
- [ ] Pure calculation functions with unit normalization, explicit VAT treatment and cost breakdown.
- [ ] Verify Swedish 2026/2027 energy tax against official sources before implementing dated rates; allow applicable regional exceptions and explicit overrides.
- [ ] Align energy increments with price intervals (15-minute when supported); distinguish estimates from exact interval data. Handle gaps, counter resets, negative prices, timezone and DST.
- [ ] Monthly variable contracts require actual supplier monthly rate or provisional estimate; do not treat as spot contracts.
- [ ] Fixed fees accrue by local calendar day for MTD, with full monthly fee shown separately; document proration on contract changes and agreed billing exceptions.
- [ ] Persist interval/period cost data with tariff version, avoid duplicate processing, restart-safe backfill only with valid historical inputs.
- [ ] No automatic rewrites of finalized historic costs; explicit correction workflow.
- [ ] Expose total and component costs, average all-in price and variable marginal price; unknown components prevent an unqualified complete total.

### b3 — dashboard
- [ ] Compact existing hero, MTD cost and full-month cost forecast with fixed fees counted once; provisional status.
- [ ] Collapsed cost breakdown (retail/grid/tax/VAT), contract/source status, monthly history.
- [ ] Preserve old configuration and legacy view; synchronized backend/card/loader/manifest versions.
- [ ] Compare costs to actual bills once available; tenant allocation is not the whole-property invoice.

### b4 — archive and legacy cleanup
- [ ] Coordinate prepared HA_Garaget/dev migration to /config/energy_insights/el_manadsarkiv.csv.
- [ ] Use actual live CSV as source, not stale repository copy; stop writer during migration, back up, compare checksums and verify months; do not overwrite differing files.
- [ ] Preserve existing CSV schema/history; design optional versioned cost-component exports separately.
- [ ] Verify next archive write, then retire old package/script only after Python parity and dependency audit.
- [ ] Review year rollover, period selection and forecast; keep persistent files outside HACS-managed integration.

### b5 — advanced tariffs and release hardening
- [ ] Modular optional demand-charge engine (peak count, time windows, seasons, exclusions, interval duration).
- [ ] Tenant meter cannot establish property-wide demand charge; use explicit agreed allocation or external invoice/input, otherwise unknown.
- [ ] Time-dependent transfer tariffs and provider presets only with verified tariff documents; manual overrides.
- [ ] Unit tests for leap years, DST, boundary dates, missing data, negative prices, partial months, VAT, allocations and restarts.
- [ ] Reconcile full billing periods against reference invoices; verify legacy September baseline and UI/mobile/cache behavior.

## Release gates

Develop on dev; CI before promotion to beta; install only HACS prereleases for runtime testing. Main remains stable until accepted. No manifest bump for planning-only commits. Each beta has synchronized versions and explicit acceptance checks. Multi-site and automatic provider tariff retrieval deferred; keep model extensible without changing existing single-entry behavior.

## Reference installation — open inputs

- Retail provider/contract and price basis: unknown.
- Grid owner, main fuse, transfer and fixed fees, demand tariff: unknown.
- Tenant allocation agreement, including responsibility for pool energy: unknown.
- Meter boundary: rented branch including pool, not whole property.
- Existing gross/net cost sensor component inventory: pending.
- Required evidence: retail/grid invoices or tariff sheets and agreed tenant allocation, when available. Do not block b1 design on these inputs.
