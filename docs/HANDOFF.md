# Development handoff — 2026-12-12

Baseline manifest on dev: 2026.10.1b4. Stable previously published 2026.10.0. December series planned, not released.

## Current task
Implement b1 contract configuration and persistence. contracts.py and tests/test_contracts.py are committed; CI now includes unittest discovery. Check CI and inspect model before extending. Model is not yet wired into HA. Next: JSON-safe serialization (Decimal as strings, ISO dates, enum values), round-trip tests, HA config flow/reconfigure and persistent dated history. Keep existing installations in legacy mode by default. Validate unknown versus explicit zero. Do not enable cost calculations until b2.

## Current behavior to preserve
Recorder-backed energy/cost statistics, current month overrides, completed-day averages, forecast, monthly history and quarter-hour price extrema. Bundled card uses type: custom:energy-insights-card. Canonical entities sensor.energy_insights_statistik and select.energy_insights_period. Verify migration/fallback edge cases rather than assume they work. Hard browser reload may be required after updates; preserve loader versioning.

## Open inputs and risks
Reference user rents separately metered part of property; pool shares meter, no separate measurement. Supplier, tariff, fuse and billing allocation unknown. Do not guess. Verify 2027 tax with official source before coding rate; audit gross/net source composition. Existing CSV migration staged in HA_Garaget/dev; live migration not verified. Do not deploy stale sample CSV.
Existing CI syntax checks do not prove HA runtime behavior. Check coordinator forecast for runtime variable definitions and legacy explicit entity IDs before release. See roadmap for later milestones.

## Acceptance for b1
Contract serialization/persistence and UI configuration with Swedish/English labels; independent effective dates and history retention; legacy installs unchanged; unit tests green; beta promotion only after review. No price calculation or provider scraping required yet.
