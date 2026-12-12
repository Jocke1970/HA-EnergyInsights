# Development handoff — 2026-12-12

Development version `2026.12.0b1` is unreleased. The starting revision on `dev` was `ac3260d` (`2026.10.1b4`, GitHub Validate succeeded). Release approval and green CI for the new revision are still required before promotion. Use only a HACS prerelease for live testing.

## Contract configuration

Setup and reconfiguration can append one record per selected section. Only the local effective date is required. Each record describes all known terms at that date. The form lists existing dates and rejects duplicates within the same section. Changes stay in the flow until the last step. Concurrent updates to the entry during the contract steps abort the stale flow.

- Config entry version stays at 1. Missing `entry.data["contract_history"]` means legacy mode. The first explicit addition creates the history. Source-only updates preserve the existing history, unrelated data and options.
- The nested object has `schema_version` 1 and three arrays, `retail`, `grid` and `billing`. `ContractHistory.to_dict()` and `from_dict()` convert ISO dates, decimal strings, enum values, integer fuse ratings, booleans and nulls. Billing allocations are nested per fee. Unsupported or corrupt history blocks contract edits without overwriting the payload.
- One Home Assistant config entry update saves the validated changes together. Home Assistant manages disk writes and backups under its configuration directory. No separate file is written in the integration directory. Removing the entry deletes its history.
- Use `active_on(history.retail, local_day)` and the corresponding grid and billing schedules independently. Records can be entered out of order. Never apply future terms to an earlier date. There is no same-date replacement or finalized-cost correction UI in b1.

## Verification

Run the following from the repository root. The model tests use Python 3.13 without Home Assistant. The separate HA tests use Python 3.14 with `homeassistant==2026.12.2` in an isolated environment. The Node tests use Node 24.

```sh
python -m compileall -q custom_components/energy_insights
python -m unittest discover -s tests -v
python -m unittest discover -s tests/ha -v
node --check custom_components/energy_insights/frontend/energy-insights-loader.js
node --check custom_components/energy_insights/frontend/energy-insights-card.js
node --test tests/test_card.mjs
```

Local checks passed for 10 model tests, 6 HA tests and 3 card tests, plus compilation, JSON, JavaScript syntax and version synchronization. HA tests use real config entry storage in a temporary directory, with platform setup and scheduled reload mocked. The December forecast test uses synthetic Recorder data. Card tests use simulated entity states and events.

## Remaining checks and scope

- After approval, verify both languages, restart persistence, legacy gross/net sources, month selection, forecast, monthly history and quarter-hour price extrema on a HACS prerelease. Check loader caching and the main and standalone history cards with old and current IDs. Canonical IDs are `sensor.energy_insights_statistik` and `select.energy_insights_period`.
- b2 will introduce opt-in calculations. Audit source composition first to avoid double counting. Verify tax rates against official sources and preserve finalized costs. Existing external cost sensors remain authoritative.
- The tenant meter includes a pool without separate measurement. Do not infer a pool deduction or property-wide demand charge. Providers, tariffs, fuse and allocations remain unknown until confirmed.
- The live HA_Garaget CSV migration is unverified. Keep the live archive authoritative. See [ROADMAP.md](ROADMAP.md) for later milestones.
