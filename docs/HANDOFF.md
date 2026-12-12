# Development handoff — 2026-12-12

Baseline `98831fb` is the published HACS prerelease [v2026.12.0b4](https://github.com/Jocke1970/HA-EnergyInsights/releases/tag/v2026.12.0b4). The maintainer installed and approved the restored two-column layout, monthly graphs without unnecessary scrolling and the price record start date. Freeze the UI. No b5 release or main promotion is approved.

## b5 — CSV Migration & Legacy Cleanup

Development version `2026.12.0b5` continues local archive groundwork `ee566ea`. See [the Swedish HA OS guide](ARCHIVE.md) for the read-only review of HA_Garaget/dev at `6ea0fc8`, exact paths, dependent entities, switch, rollback and retirement criteria. The supplied specification ended during section 8. All 66 b4 tests are retained. The b5 implementation follows the existing dev workflow.

- The original and staged append scripts share a 19-column header. Both can replace an existing row. The proposed shell migration can remove the source or leave a root backup. None of those scripts runs from the integration. Both repository CSV copies were parsed in memory with one historic next-month day warning each. No repository data is shipped or imported as live history.
- `archive_services.py` registers separate admin migration, enable and disable actions. All external writers must stop first. HA checks the selected automation, the known package automation ID and the manual script. Check other processes manually. Directory locks only coordinate participating writers.
- `archive_files.py` uses fixed paths, SHA-256 backups, fsync, no-clobber publication for the first copy and atomic replacement for validated appends. `archive_csv.py` validates the fixed header and appends without reserializing earlier rows. Unknown headers, duplicates or file drift block writing.
- `archive.py` owns the opt-in flag, sources, fingerprint journal and outstanding utility conflicts in a separate atomic HA Store. Restart accepts only the previous or intended image. On a missing month the coordinator requests metadata and one bounded hourly query, with CSV and numerical processing in an executor. Once caught up, the daily integrity check requires no new statistics queries or writes.
- `archive_month.py` calculates local days from adjacent hourly sums and checks physical meter endpoints. Where available, previous utility readings must agree at the exported precision. Confirmed mismatches remain on hold across restarts. Earlier gaps may be filled after newer rows. Readers must key by month.
- The latest `archive.last_write` reports utility checks, price and peak provenance. Recorder hour records may miss intra-hour price peaks. Missing optional price records stay blank. The existing price cache can supply a full month of daily records. CE totals never substitute for legacy totals.
- Monitor archive diagnostics, CPU, Recorder, disk, boot, next month and year rollover on the Pi. Confirm external snapshots have no remaining consumers before switching. Keep all required sources, CE, the existing cost fallback and the independent untracked energy package.

## b3 runtime observations

The maintainer visually reviewed matching frontend and backend version 2026.12.0b3 in live HA. External cost fallback worked and unknown CE amounts showed dashes. Month and year selection worked. The monthly forecast was approximately 286 kWh at 9.21 kWh/day and was hidden in the year view. Recorder reported OK. Key figures, price records and monthly history appeared. Contracts and data quality separated the cutoffs correctly.

| Observed measurement | Value |
|---|---|
| Consumption tile / period end | 111.03 kWh / 16:11 |
| CE measured energy / cutoff | 110.73 kWh / 16:05 |
| Energy coverage / cost coverage | 99.94% / 0% |
| CE status | `incomplete` |

At about 500 px the tiles and summaries stacked and four months required scrolling. December selection labelled annual price data as starting December 1, despite a low of −0.07 SEK/kWh on October 5 at 22:00, a configured September 1 start and 103 cache days. The b3 label used the selected consumption period. The price queries were already scoped to the current year and configured history. The b4 sensor reports actual observed price dates independently for both sources. See [price record dates](COST_ENGINE.md#price-record-dates).

**Still open** — Reconcile actual invoices, test a real restart and investigate energy gaps and performance. The observed cutoffs alone cannot explain the entire energy difference.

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

Local checks passed for 47 standalone Python tests, 42 HA tests and 14 card tests (66 existing and 37 new), plus compilation, JSON, JavaScript syntax and version synchronization. HA tests use real config entry storage in a temporary directory, with platform setup and scheduled reload mocked. Recorder statistics, prices and meter readings are synthetic. Reload tests use fresh Store instances. Card tests use simulated entity states and events.

The separate browser job runs `python tests/browser/check_layout.py <screenshot-directory>` with Playwright and local Chrome or Chromium. It exercises 300, 360, 400, 450, 480, 500, 520, 600 and 880 px in light and dark themes for all four modes. It checks sizing, four visible months from 480 px, 18-month scrolling, independent offsets after a sensor refresh, keyboard interaction and open sections. The CI artifact `card-screenshots` contains 500 px examples from synthetic states and mock icons. This dependency is for tests only.

The b3 benchmark with a synthetic ten-year UTC archive (3,652 daily records) produced 120 months. The isolated aggregation took 18.1 ms median over 11 uncached runs on the cloud executor with Python 3.13, excluding disk reads, Recorder and interval matching. After a temporary Store reload the automated test reused the same result for 20 reads without statistics queries or writes. Headless Chromium smoke checks covered 300–880 px containers, light and dark styling and simulated HA states. The mock used placeholder icons.

## Remaining checks and scope

- Review the existing CI warning about older action versions targeting Node 20. The workflow runner currently uses Node 24 for them.

- Use approved HACS prereleases for future regression checks. Verify loader caching, both languages, mobile and desktop themes, VAT switching, month and year selection, current-month forecasts, quarter-hour price records and standalone history. Test both migrated and old IDs. Canonical IDs are `sensor.energy_insights_statistik` and `select.energy_insights_period`.
- On the Pi compare the same local period, meter, cutoffs, missing buckets and live overrides for both energy readings. Measure duration, Recorder queries and writes for month and year refreshes. Verify config and archived amounts after an actual restart and month rollover. Reconcile fees, VAT and allocations with real invoices. Keep peak-based tariffs for b6. Verify tax rates before extending automatic coverage beyond 2027.
- The tenant meter includes a pool without separate measurement. Do not infer a pool deduction or property-wide demand charge. Providers, tariffs, fuse and allocations remain unknown until confirmed.
- Live HA_Garaget migration remains unverified. Keep the live archive authoritative. See [ROADMAP.md](ROADMAP.md) for later milestones.
