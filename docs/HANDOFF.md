# Development handoff — 2027.1.0b6

Development only on dev. [b5](https://github.com/Jocke1970/HA-EnergyInsights/releases/tag/v2027.1.0b5) at 98c9ecb remains the HACS prerelease.

The maintainer verified b5 on the Pi. Raw and calibrated statistics are populated, the offset and three calibration entries survived, one active recovery remains without visible duplication, both coverages are 100% and CE reports no errors. December remains partial with no pending months or archive errors. Physical sync is blocked by `external_consumers`, legacy automation remains off. The expanded panel passed visual review. A successful fresh uncached Toolkit read reported byte zero with both warnings false.

Open b5 checks remain status persistence after another restart, live REST and WebSocket responses, Pi load and the January close. Preserve older billing, backup, archive and manufacturer checks.

After separate approval install b6 via HACS only. Compare the first shadow cutoff and restart diagnostics, normal increments, CE and legacy isolation. Check unknown and expired status, enabled diagnostic entities, actual Toolkit response and Device Maintenance linking. Keep the manual recovery and offset unchanged. No source migration, automatic Toolkit installation or physical adjustment. See [b6 operating notes](METER_SYNC.md#b6).

## Historical b5 notes

Development only. [b4](https://github.com/Jocke1970/HA-EnergyInsights/releases/tag/v2027.1.0b4) at 0148ac5 remains the HACS prerelease. The maintainer verified b4 on Raspberry Pi including restart. Calibration offset and history persisted, one recovery remained active without visible duplication, corrected consumption and CE cost matched, both coverages reached 100%. The partial December archive survived with no pending settlements or archive errors. Legacy automation stayed off. Do not repeat the adjustment or reset calibration.

The statistics entity could retain a startup null until coordinator refresh while the calibrated sensor subscribed to source events. Both now share a reading keyed by HA state and calibration history. Check cold start, restored/unavailable transitions, both JSON endpoints, aligned readings and Pi load. Verify the panel in both languages and actual status age. See [safety procedure](METER_SYNC.md). No physical synchronization or device polls. The PDF returned HTTP 403. Only ZHA Electric flags were independently checked.

After separate approval install via HACS only. Recheck CE at its cutoff, historical revisions, invoices, backups, partial December and January settlement from 2027-02-01 01:00 local. Retain all earlier outstanding checks unless verified above.

## Historical b4 development notes

Development only on dev. [b3](https://github.com/Jocke1970/HA-EnergyInsights/releases/tag/v2027.1.0b3) at e100c5a remains the published prerelease. The maintainer reports working JSON serialization, retained calibration history and December partial archive, and disabled legacy writers. The optical pickup detached on January 1. No live adjustment was entered. Keep the existing display offset and check for delayed pulses before counting any loss.

## b4 manual energy recovery

- See [the operating procedure](METER_SYNC.md). Preview and confirmation use separate administrator actions. No Zigbee writes, physical reset or automatic offset-to-energy conversion exist. The manual ledger is independent of the calibration, CE and archive stores.
- Local tests cover 97 standalone tests, 115 HA tests and 20 card tests plus 252 layout cases. The private offset difference and average power were checked separately outside Git. Tests use synthetic readings, temporary stores and simulated devices.
- After separate HACS approval, verify both languages, narrow screens, the preview result, cancellation, one confirmed event after restart, REST and WebSocket responses, corrected daily and monthly values, CE price basis, monthly sensors and forecast. Compare the raw source, offset and history, utility readings, legacy amounts, December supplement and CSV bytes before and after. Check Pi latency and query counts. Keep previous verification items open, including the first complete January close, backup checks and independent billing review.
- Inspect actual ZHA status attributes and age before proposing any external maintenance integration. The live device manual could not be independently retrieved. Future physical synchronization requires external continuity controls and separate approval.

## 2027.1.0b3 calibrated meter API fix

The Pi reported HTTP 500 on GET `/api/states` and WebSocket serialization errors. A local HTTP test using the HA states view and a simulated admin reproduced the Decimal failure. Only the exposed `raw_kwh` attribute now converts to a JSON number or null. Arithmetic and stored calibration events are unchanged. After HACS installation and restart, check the full state list, WebSocket logs and existing calibration without recalibrating. All earlier runtime checks remain open.

## December recovery

The maintainer verified b1 on the Pi. December energy, gross and net cumulative differences matched all three utility readings at the January 1 local reset. The December 9 23:00 hour has no surviving five-minute records. The maximum day was December 13 at 15.38 kWh. The minimum remains uncertain. The separate tracker observed 3150 W at December 31 18:00. Recorder power coverage was incomplete. No complete CSV row was established.

The first complete CSV append remains open. See [b2 runtime verification](#202710b2-runtime-verification) and the [partial archive diagnostics](ARCHIVE.md#8-partiellt-bokslut-i-202710b2).

Local validation passed with 92 standalone, 110 HA and 19 card tests, plus 216 Chromium combinations, compilation, JSON, JavaScript and four matching versions. Tests use synthetic time series. A separate local run supplied the observed three deltas through EI_REFERENCE_DELTAS in energy, gross, net order. Keep private amounts out of Git. The tests exercise interrupted promotion on both sides of the CSV commit. They do not establish b2 runtime behavior on the Pi; see the subsequent live checks below.

## 2027.1.0b2 runtime verification

On 2027-01-01 the maintainer installed the published HACS beta on the Pi and restarted HA. The first refresh reported `legacy_not_stopped`. Both legacy writers were subsequently confirmed off with zero running instances. A manual `homeassistant.update_entity` refresh of `sensor.energy_insights_statistik` succeeded without enabling either writer. Startup ordering is a plausible explanation, not a proven cause.

- Archive status became `partial`, with exactly one partial month (2026-12), three complete CSV months (2026-09 through 2026-11), zero pending months, no blocked months and no error. Migration remained verified. The same diagnostics were observed after another HA restart.
- All three cumulative differences matched the previous utility-meter readings; energy, legacy gross/net and meter endpoints were verified. The highest day was established by the bounds check; the lowest day and price extrema remained unknown. Available hourly coverage was 744/745 cumulative points and 743/744 power points. The existing tracker passed the Recorder cross-check and its peak was explicitly marked observed, not a proven full-coverage maximum. No missing statistics were fabricated.
- A read-only `cmp -s` check confirmed the original and active CSVs were byte-identical and each remained 756 bytes. The full baseline SHA-256 and backup files were not rechecked during this b2 session. No new CSV row was written; `last_month` remained November and `month_count` remained 3.
- Live meter calibration was reported successful using the physical meter reference: a positive offset was applied in `sensor.energy_insights_calibrated_meter`, with the original entity retained. The calibration history had one record. After restart the offset and single record persisted, and subsequent raw and calibrated readings increased by the same increment. Exact private meter readings and settlement amounts remain outside Git. Negative correction, reset, and independent verification of unchanged consumption/cost totals remain open.

Keep the legacy automation and script off; retain the tracker, utility meters, CSVs and backups. Next scheduled close: January 2027 on **2027-02-01, no earlier than 01:00 HA local time**. Verify the first complete append if the evidence qualifies and confirm December's partial record does not block January. Visual checks (including unknown values, tracker label and both languages), backup verification, external writer audit, cost/price sensor behavior, invoice reconciliation and Pi/Recorder load remain open. No legacy retirement or stable promotion yet.

## b11 price and cost sensors

- [Five opt-in entities](COST_ENGINE.md#price-and-cost-sensors) use one current-month settlement. A historical selection reads current evidence first, then restores the selected dashboard view. Check the current gross price on live spot updates and local tariff changes. Check the same five IDs after a restart and when switching periods.
- On a separately approved HACS build, compare monthly cost and forecast to the current-period CE report at the same cutoff. Check zero usage, a negative price, a missing input, the local month reset and repricing. Measure Pi processing time, Recorder queries and writes with current, historical and year selections. Verify the archive remains active and revisions survive.
- Keep the live icon, both languages, mobile layout, quality details and area tooltip checks open. Preserve the [first live monthly close](#first-live-monthly-close), backup, external writers, invoice reconciliation and all other outstanding work.

## b10 runtime verification

The maintainer supplied these observations from the published b10 installation. Both periods had 100% energy, price and matched coverage, equal measured and billed usage, no missing terms or issues, and zero finalized days. Both costs were estimated under the tenant agreement. Invoice reconciliation remains open.

| Observation | November 2026 | December 2026 to date |
|---|---:|---:|
| Exclusive cutoff, local UTC+01:00 | Dec 1 00:00 | Dec 15 23:10 |
| Revision | 2 | 1 |
| Measured and billed kWh | 274.13 | 158.29 |
| Net area price, SEK/kWh | 1.851327 | 1.818224 |
| Gross average and marginal, SEK/kWh | 3.352284 | 3.310905 |
| Net marginal, SEK/kWh | 2.681827 | 2.648724 |
| Net, VAT, gross in SEK | 735.17 + 183.79 = 918.96 | 419.27 + 104.81 = 524.08 |
| Gross forecast in SEK | None | 1060.25 from 14 completed days |
| Variable fee | `invoiced` | `carried_invoiced` |
| Recovered energy in kWh | 0 | 0.210000000006 |

The [read-only Recorder check](COST_ENGINE.md#read-only-recorder-check) confirmed that both the five-minute and hourly rows ending at midnight on December 10 were absent. This removed both adjacent increments. The cumulative differences agreed within tolerance with unchanged reset markers. b10 recovered the 23:55–00:05 span once via `recorder_sum_delta`, with estimated timing. November had only `monthly_average_spot` as an estimate reason. December also had `energy_split` and `variable_carried`.

The earlier 3.33% November display is reproducible with a single saved rollover day. The full November result is now verified. The exact contents of the earlier sparse ledger remain unknown. The regression suite reconstructs the observed financial results using synthetic statistics and prices. It stores no raw household meter series.

## b9 runtime verification

The maintainer approved price recovery for the current December period. Two service calls provided 100% price coverage (93.79% daily, 6.21% hourly). The net monthly average was 1.81974 SEK/kWh. Contracts and VAT settings were preserved. Archiving was active without errors. No required terms were missing. The only reported issue was `energy_gap` at 99.95% energy coverage.

The reported gap runs from 2026-12-09 23:55 through 2026-12-10 00:05 local time (UTC+01:00). In a synthetic replay, omitting the five-minute and hourly cumulative sums ending at midnight reproduced this exact ten-minute gap. Restoring the hourly sum alone restored coverage without duplicate energy. The maintainer subsequently confirmed the missing Recorder rows in b10.

## b8 runtime verification

The maintainer verified the price picker, translations, saved-version correction and separate sensor VAT in real HA. No contract edit is needed. The engine reported `missing: []`, `incomplete`, 57.51% matched coverage and 99.95% energy coverage. Both `price_gap` and `energy_gap` were present. Only Recorder contributed area prices and no monthly mean was available.

The maintainer obtained HTTP 200 from `nordpool.daily` and `nordpool.monthly` for SE3, SEK and year `"2026"`. An integer year returned HTTP 400. Both responses included the daily through yearly arrays. The daily series contained 350 dates from January 1 through December 16. The December 1 `nordpool.hourly` response contained 96 quarter-hour deliveries with UTC timestamps.

## b9 recovery and live checks

Reproduction on unmodified b8 showed zero CE service calls with a separate retail sensor and partial Recorder history. The coordinator populated extrema only for `price_net`. Registry and config entry lookup were mandatory there. The ledger required the same entity and a compatible full-day integral, including the selected sensor VAT basis when explicit. No direct recovery existed for the contract sensor. The specific registry binding and contents of the live cache have not been inspected.

- On an approved HACS build, open November and December without changing the agreements. Inspect `calculated_cost` and [`price_recovery`](COST_ENGINE.md#historical-price-recovery). Check daily source coverage, elapsed intervals, VAT once and the Recorder cutoff. Compare amounts to the private bill only if energy coverage is complete.
- Inspect `energy_gaps.periods` independently. Missing one cumulative reading in a synthetic five-minute series removed two adjacent increments when no complete hourly replacement existed. This reproduces a failure mode. The b10 evidence above resolves this specific 0.05 percentage-point shortfall.
- Reopen after restart. Check ledger reuse, previous revisions, unchanged fee inputs, archive diagnostics, time spent and Recorder load. Keep the [first live monthly close](#first-live-monthly-close), external backup, other writers and earlier technical debt open.

## b7 runtime verification

The maintainer installed b7 and verified backward compatibility, saved terms, archive diagnostics and prefilled retail terms. Financial verification stopped at the external price picker. Searching by full entity ID, object ID or `nordpool` returned no match for an active sensor. It reports SEK/kWh including VAT without markup, 96 intervals on a normal day, `raw_today`, `raw_tomorrow`, device class `monetary` and state class `total`.

The UI displayed raw keys `correct_contract` and `price_vat_basis`. It also said contract VAT applied to the sensor and requested terms for a new date during correction. These symptoms match the b6 translations. The b7 tag contains both labels and separate VAT guidance. The live translation source and any browser caching remain unconfirmed.

## b8 configuration fixes

- HA 2026.12.2 serialized an explicit `device_class=None` as an empty list. Replaying the serialized retail selector through the [HA frontend filter](https://github.com/home-assistant/frontend/blob/20261125.5/src/data/selector.ts) and [entity picker](https://github.com/home-assistant/frontend/blob/20261125.5/src/data/entity/entity_picker.ts) returned zero of three sample sensors on b7. With the optional filter omitted, all three qualified, including a state-only Nord Pool example, a registered sensor and an unclassified sensor. A switch stayed excluded.
- HA reads current sensor states directly. The retail field avoids a fixed list of IDs captured when the form opened. Previously selected IDs remain prefilled even if a state is temporarily missing. Explicit energy and power filters remain in place. No sensor changes, template workaround, migration or recalculation are required for the update.
- New terms and corrections have separate English and Swedish step descriptions. The five `edit_*` steps share their original validation and confirmation paths. Tests check the serialized forms and the labels loaded by HA, including `reconfigure`, `retail` and `edit_retail`.
- The maintainer subsequently completed the [VAT and correction](COST_ENGINE.md#contract-and-sensor-vat) workflow in b8. Verify the saved sensor, VAT, original fees, dates and history again after a live restart. Retain the full language and search matrix for regression checks.

- In an approved HACS build, verify the missing source warning clears with sufficient price history. Check measured and billed kWh, fee provenance, both VAT bases, VAT charged once, prior revisions, restart and cache behavior. An automatic monthly estimate or carried fee remains estimated. Verify the original archive diagnostics and the [first live monthly close](#first-live-monthly-close).
- The automated correction tests use synthetic schedules, HA config entries, temporary Store files and simulated Recorder reads. No private invoices or installation settings were imported. The open performance, live restart and financial checks below still apply.

## b6 runtime verification

The maintainer installed b6 in live Home Assistant, saved the contract inputs successfully and confirmed the existing archive diagnostics were retained. Economic verification is blocked. The retail version lacks a price sensor, and the supplier's entered amounts and available sensor have different VAT bases. The only reported missing term was `retail.price_entity`. The last known invoiced fee was reused with `variable_carried` and `carried_invoiced`. The b6 forms could neither complete that saved date nor represent the two VAT settings independently.

- See [Cost engine](COST_ENGINE.md) for the new monthly area model, variable fee policies, optional invoices, annual fees and grid rules. The backend retains daily price integrals and candidate peaks. Month and year summaries resolve the active revision without rewriting days when today's average changes.
- In a future approved HACS build, compare an elapsed monthly area rate to the actual sensor's currency, units, VAT and interval history. Check a gap, a negative price and a change of terms. Verify the dates and reasons for any carried estimate. Check that submitting monthly amounts preserves the prior calculation and that a restart retains the new inputs.
- Test direct demand only on the correct meter. Verify local time windows, excluded dates, distinct peak days and the provider's handling of changes during a month. For submeter tests use synthetic or private external billing inputs. Never commit household bills.
- Real bill reconciliation and Pi load measurement remain outstanding. The [first live monthly close](#first-live-monthly-close) remains outstanding regardless of b6 test results.

## b5 runtime verification

On 2026-12-12 the maintainer reported that HACS installation and HA Core Check passed in live Home Assistant. The legacy automation was disabled and stayed off after restart. The maintainer migrated the live CSV and enabled Python archiving. After restart, Python archiving remained enabled and the three months of history were unchanged.

The original `/config/el_manadsarkiv.csv`, the destination `/config/energy_insights/el_manadsarkiv.csv` and both CSV backups were byte-identical. Each file was **756 bytes** with SHA-256 `8824c18114ad7627ce4ff506aed59b588a3d9e7675604f1cf1764f5ce4e17c1a`. This is the baseline before the first append.

After restart, `sensor.energy_insights_statistik` reported the following `archive` attributes.

```json
{
  "status": "active",
  "enabled": true,
  "migration": "verified",
  "last_month": "2026-11",
  "month_count": 3,
  "pending_months": 0,
  "historical_boundary_months": ["2026-09"],
  "review_months": [],
  "error": null,
  "incomplete": {}
}
```

The September boundary flag remains in the historical data. No months were pending, so this run did not exercise a new monthly write.

### First live monthly close

December's first scheduled close on 2027-01-01 was blocked by incomplete Recorder statistics; the published b2 then saved it as a partial record. See [live verification](#202710b2-runtime-verification). The next ordinary attempt is for January 2027 on **2027-02-01, no earlier than 01:00 HA local time**. If the evidence qualifies for a complete append and December remains partial, expect exactly one new `2027-01` CSV row, `last_month` of `2027-01`, `month_count` of 4 and matching `last_write` and `last_success` diagnostics. Compare the first 756 bytes of the destination with the original and reconcile the new row against the meters and legacy calculation without running the old writer. Verify the December record survives and subsequent refreshes and a restart create no duplicates. If evidence is insufficient, retain explicit partial/blocked diagnostics rather than forcing a write.

A full external Home Assistant backup, the status of other external writers and Recorder load on the Pi remain unconfirmed. Keep the original and all legacy files through verification of the first close. Review dependencies before considering any retirement.

## b5 — CSV Migration & Legacy Cleanup

The b5 release builds on archive groundwork `ee566ea`. See [the Swedish HA OS guide](ARCHIVE.md) for the read-only review of HA_Garaget/dev at `6ea0fc8`, exact paths, dependent entities, switch, rollback and retirement criteria. The supplied specification ended during section 8. All 66 b4 tests are retained. The b5 implementation follows the existing dev workflow.

- The original and staged append scripts share a 19-column header. Both can replace an existing row. The proposed shell migration can remove the source or leave a root backup. None of those scripts runs from the integration. Both repository CSV copies were parsed in memory with one historic next-month day warning each. No repository data is shipped or imported as live history.
- `archive_services.py` registers separate admin migration, enable and disable actions. All external writers must stop first. HA checks the selected automation, the known package automation ID and the manual script. Check other processes manually. Directory locks only coordinate participating writers.
- `archive_files.py` uses fixed paths, SHA-256 backups, fsync, no-clobber publication for the first copy and atomic replacement for validated appends. `archive_csv.py` validates the fixed header and appends without reserializing earlier rows. Unknown headers, duplicates or file drift block writing.
- `archive.py` owns the opt-in flag, sources, fingerprint journal and outstanding utility conflicts in a separate atomic HA Store. Restart accepts only the previous or intended image. On a missing month the coordinator requests metadata and one bounded hourly query, with CSV and numerical processing in an executor. Once caught up, the daily integrity check requires no new statistics queries or writes.
- `archive_month.py` calculates local days from adjacent hourly sums and checks physical meter endpoints. Where available, previous utility readings must agree at the exported precision. Confirmed mismatches remain on hold across restarts. Earlier gaps may be filled after newer rows. Readers must key by month.
- The latest `archive.last_write` reports utility checks, price and peak provenance. Recorder hour records may miss intra-hour price peaks. Missing optional price records stay blank. The existing price cache can supply a full month of daily records. CE totals never substitute for legacy totals.
- Monitor archive diagnostics, CPU, Recorder, disk, boot, next month and year rollover on the Pi. Check for remaining consumers of legacy snapshots before retirement. Keep all required sources, CE, the existing cost fallback and the independent untracked energy package.

## b4 runtime observations

The maintainer installed [v2026.12.0b4](https://github.com/Jocke1970/HA-EnergyInsights/releases/tag/v2026.12.0b4) at `98831fb` and approved the restored two-column layout, monthly graphs without unnecessary scrolling and the price record start date. Keep the UI frozen.

## b3 runtime observations

The maintainer visually reviewed matching frontend and backend version 2026.12.0b3 in live HA. External cost fallback worked and unknown CE amounts showed dashes. Month and year selection worked. The monthly forecast was approximately 286 kWh at 9.21 kWh/day and was hidden in the year view. Recorder reported OK. Key figures, price records and monthly history appeared. Contracts and data quality separated the cutoffs correctly.

| Observed measurement | Value |
|---|---|
| Consumption tile / period end | 111.03 kWh / 16:11 |
| CE measured energy / cutoff | 110.73 kWh / 16:05 |
| Energy coverage / cost coverage | 99.94% / 0% |
| CE status | `incomplete` |

At about 500 px the tiles and summaries stacked and four months required scrolling. December selection labelled annual price data as starting December 1, despite a low of −0.07 SEK/kWh on October 5 at 22:00, a configured September 1 start and 103 cache days. The b3 label used the selected consumption period. The price queries were already scoped to the current year and configured history. The b4 sensor reports actual observed price dates independently for both sources. See [price record dates](COST_ENGINE.md#price-record-dates).

**Still open** — Reconcile actual invoices, verify CE persistence across a live restart and investigate energy gaps and performance. The observed cutoffs alone cannot explain the entire energy difference.

## b2 runtime observations

The maintainer tested matching b2 frontend and backend versions on Home Assistant on a Raspberry Pi with 4 GB of RAM. External cost sensors and monthly history worked. The cost engine was enabled, Recorder reported OK, and missing contract terms produced `incomplete` with null unknown costs. No blockers were reported.

| Observation | Result |
|---|---|
| CE month / energy coverage | 110.24 kWh / 99.94% |
| CE year / energy coverage | 1,214.27 kWh / 99.83% |
| Legacy year | 1,216.63 kWh |
| Instantaneous CPU after one hour / in year view | 3% / 11% |
| Stable RAM use | approximately 2.1 of 4 GB |

The 2.36 kWh annual difference and coverage gaps remain unexplained. CPU snapshots do not establish computation time or Recorder load. Live CE restart persistence and invoice reconciliation are still open.

## Backend

- [Cost engine](COST_ENGINE.md) documents the configuration, source inventory, external tax verification, sensor attributes, assumptions and correction procedure.
- `contracts.py` reads b1 histories and adds independent monthly and tax schedules. `config_flow.py` stages updates until the last step. `contract_changes.py` handles form values and period dependencies. Only explicit opt-in activates `CostHistory`.
- `cost_intervals.py` handles Recorder sums, price normalization and matching. `energy_tax.py` covers 2026 and 2027. `cost_engine.py` calculates local days and aggregates unrounded components. `cost_history.py` owns the HA Store and revisions.
- `price_recovery.py` validates the custom Nord Pool services and exposes bounded diagnostics outside Recorder. `tariffs.py` combines sensor and net service prices by elapsed seconds.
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

Local checks passed for 87 standalone Python tests, 100 HA tests and 18 card tests (191 existing and 14 new), plus compilation, JSON, JavaScript syntax and version synchronization. HA tests use real config entry storage in a temporary directory, with scheduled reload mocked. The sensor tests also add all five entities to the HA entity platform and registry in both languages. Recorder statistics, prices and meter readings are synthetic. Reload tests use fresh Store instances. Card tests use simulated entity states and events.

The separate browser job runs `python tests/browser/check_layout.py <screenshot-directory>` with Playwright and local Chrome or Chromium. It exercises 300, 360, 400, 450, 480, 500, 520, 600 and 880 px in light and dark themes for all four modes. It retains 72 baseline and 36 advanced combinations covering both languages, themes and all nine widths. Advanced fixtures also exercise the two VAT labels. Another 72 b10 combinations cover incomplete and recovered data in both languages and themes. It checks sizing, four visible months from 480 px, 18-month scrolling, independent offsets after a sensor refresh, keyboard interaction and open sections. The CI artifact `card-screenshots` contains 500 px examples from synthetic states and mock icons. This dependency is for tests only.

The b3 benchmark with a synthetic ten-year UTC archive (3,652 daily records) produced 120 months. The isolated aggregation took 18.1 ms median over 11 uncached runs on the cloud executor with Python 3.13, excluding disk reads, Recorder and interval matching. After a temporary Store reload the automated test reused the same result for 20 reads without statistics queries or writes. Headless Chromium smoke checks covered 300–880 px containers, light and dark styling and simulated HA states. The mock used placeholder icons.

## Remaining checks and scope

- Review the existing CI warning about older action versions targeting Node 20. The workflow runner currently uses Node 24 for them.

- Use approved HACS prereleases for future regression checks. Verify loader caching, both languages, mobile and desktop themes, VAT switching, month and year selection, current-month forecasts, quarter-hour price records and standalone history. Test both migrated and old IDs. Canonical IDs are `sensor.energy_insights_statistik` and `select.energy_insights_period`.
- On the Pi compare the same local period, meter, cutoffs, missing buckets and live overrides for both energy readings. Measure duration, Recorder queries and writes for month and year refreshes. Verify contract configuration and archived CE amounts after an actual restart and month rollover. Reconcile fees, VAT and allocations with real invoices. Verify b6 peak-based tariffs against documented contract terms. Verify tax rates before extending automatic coverage beyond 2027.
- The tenant meter includes a pool without separate measurement. Do not infer a pool deduction or property-wide demand charge. Reconcile the saved terms and allocations privately.
- Keep the live archive authoritative. Follow the [first live monthly close](#first-live-monthly-close) checks. See [ROADMAP.md](ROADMAP.md) for later milestones.
