# Development handoff — 2026-12-12

Development target `2026.12.0b2` on `dev`. Baseline `0a61378` is the published b1 prerelease. The maintainer installed b1 through HACS and visually reviewed the three forms without blockers. Live restart persistence is still unverified. No approval to promote b2 or change main.

## Backend

- [Cost engine](COST_ENGINE.md) documents the configuration, source inventory, external tax verification, sensor attributes, assumptions and correction procedure.
- `contracts.py` reads b1 histories and adds independent monthly and tax schedules. `config_flow.py` stages updates until the last step. Only explicit opt-in activates `CostHistory`.
- `cost_intervals.py` handles Recorder sums, price normalization and matching. `energy_tax.py` covers 2026 and 2027. `cost_engine.py` calculates local days and aggregates unrounded components. `cost_history.py` owns the HA Store and revisions.
- Read `calculated_cost` for b3. Check status and coverage before rendering any totals. External gross/net sensors, selected period, monthly history, current month overrides, forecast and price extrema remain independent. Keep both legacy entity aliases and version diagnostics.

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

Local checks passed for 25 model and calculation tests, 17 HA tests and 3 card tests, plus compilation, JSON, JavaScript syntax and version synchronization. HA tests use real config entry storage in a temporary directory, with platform setup and scheduled reload mocked. Recorder statistics, prices and meter readings are synthetic. Reload tests use fresh Store instances. Card tests use simulated entity states and events.

## Remaining checks and scope

- Verify both languages, restart persistence, legacy gross/net sources, month selection, forecast, monthly history and quarter-hour price extrema on a HACS prerelease. Check loader caching and the main and standalone history cards with old and current IDs. Canonical IDs are `sensor.energy_insights_statistik` and `select.energy_insights_period`.
- On an approved b2 prerelease, enable and disable the engine, check local dates and Recorder metadata, and compare the results with actual billing components. Verify live HA restart and a month rollover. Keep peak-based tariffs for b5. Add verified tax rates before extending automatic coverage beyond 2027.
- The tenant meter includes a pool without separate measurement. Do not infer a pool deduction or property-wide demand charge. Providers, tariffs, fuse and allocations remain unknown until confirmed.
- The live HA_Garaget CSV migration is unverified. Keep the live archive authoritative. See [ROADMAP.md](ROADMAP.md) for later milestones.
