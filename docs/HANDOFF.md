# Development handoff — 2026-12-12

Development target `2026.12.0b3` on `dev`. Baseline `5dad570` is the published HACS prerelease `v2026.12.0b2`. No approval to promote b3 or change main.

## b2 runtime observations

The maintainer tested matching b2 frontend and backend versions on Home Assistant on a Raspberry Pi with 4 GB of RAM. External cost sensors and monthly history worked. The cost engine was enabled, Recorder reported OK, and missing contract terms produced `incomplete` with null unknown costs. No blockers were reported.

| Observation | Result |
|---|---|
| CE month / energy coverage | 110.24 kWh / 99.94% |
| CE year / energy coverage | 1,214.27 kWh / 99.83% |
| Legacy year | 1,216.63 kWh |
| Instantaneous CPU after one hour / in year view | 3% / 11% |
| Stable RAM use | approximately 2.1 of 4 GB |

The 2.36 kWh annual difference and coverage gaps remain unexplained. CPU snapshots do not establish computation time or Recorder load. Live restart persistence and invoice reconciliation are still open.

## Backend

- [Cost engine](COST_ENGINE.md) documents the configuration, source inventory, external tax verification, sensor attributes, assumptions and correction procedure.
- `contracts.py` reads b1 histories and adds independent monthly and tax schedules. `config_flow.py` stages updates until the last step. Only explicit opt-in activates `CostHistory`.
- `cost_intervals.py` handles Recorder sums, price normalization and matching. `energy_tax.py` covers 2026 and 2027. `cost_engine.py` calculates local days and aggregates unrounded components. `cost_history.py` owns the HA Store and revisions.
- `dashboard.py` selects dated terms and summarizes active revisions. `cost_history.py` caches archived summaries and supplies the open month when the selected period covers it. The sensor omits the new `cost_history` series from Recorder writes.
- The bundled cards consume Python amounts for each VAT basis, label external fallback and expose coverage and cutoffs. The VAT switch affects the specification only. No configuration migration or additional Lovelace resource is needed.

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

Local checks passed for 29 model and calculation tests, 20 HA tests and 10 card tests, plus compilation, JSON, JavaScript syntax and version synchronization. HA tests use real config entry storage in a temporary directory, with platform setup and scheduled reload mocked. Recorder statistics, prices and meter readings are synthetic. Reload tests use fresh Store instances. Card tests use simulated entity states and events.

A synthetic ten-year UTC archive (3,652 daily records) produced 120 months. The isolated aggregation took 18.1 ms median over 11 uncached runs on the cloud executor with Python 3.13, excluding disk reads, Recorder and interval matching. After a temporary Store reload the automated test reused the same result for 20 reads without statistics queries or writes. Headless Chromium smoke checks covered 300–880 px containers, light and dark styling and simulated HA states. The mock used placeholder icons.

## Remaining checks and scope

- After approval, use a HACS prerelease for live b3 checks. Verify loader caching, both languages, mobile and desktop themes, VAT switching, month and year selection, current-month forecasts, quarter-hour price records and standalone history. Test both migrated and old IDs. Canonical IDs are `sensor.energy_insights_statistik` and `select.energy_insights_period`.
- On the Pi compare the same local period, meter, cutoffs, missing buckets and live overrides for both energy readings. Measure duration, Recorder queries and writes for month and year refreshes. Verify config and archived amounts after an actual restart and month rollover. Reconcile fees, VAT and allocations with real invoices. Keep peak-based tariffs for b5. Verify tax rates before extending automatic coverage beyond 2027.
- The tenant meter includes a pool without separate measurement. Do not infer a pool deduction or property-wide demand charge. Providers, tariffs, fuse and allocations remain unknown until confirmed.
- The live HA_Garaget CSV migration is unverified. Keep the live archive authoritative. See [ROADMAP.md](ROADMAP.md) for later milestones.
