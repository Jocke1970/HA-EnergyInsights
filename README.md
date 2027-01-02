# HA-EnergyInsights

Home Assistant integration for advanced electricity usage, cost and historical energy insights.

> **Development version** `2027.1.0b6` (unreleased)<br>
> **HACS beta** `2027.1.0b5`<br>
> **Latest stable:** **2026.10.0 / v2026.10.0**

## Continuous energy and meter health

The parallel `sensor.energy_insights_continuous_energy` starts with the first valid reading. Compare changes since that point in **Meter & calibration**. Keep the existing energy source everywhere. The shadow has no long-term statistics class or billing role. Physical sync stays blocked.

Enable the optional diagnostics `binary_sensor.energy_insights_low_battery` and `binary_sensor.energy_insights_check_meter` in the entity registry if needed. Both are unavailable without fresh evidence. Prefer verified electric Metering reports. An optional [daily Toolkit automation](examples/meter_health.yaml) and [read-only inventory](examples/inspect_meter.js) are provided separately. Review the [setup, limitations and migration plan](docs/METER_SYNC.md#b6) first.

## Meter and calibration

The raw and calibrated readings now follow the same live HA state, including startup recovery. The panel separates physical readings, display offset and recovered energy. An optional administrator action `energy_insights.report_meter_status` accepts a recent, explicitly uncached electric Metering report. Status expires after 24 hours. No automatic device reads or writes are performed.

Open **Meter & calibration** to inspect the raw counter, calibrated display, calibration history and energy adjustments. A changed display offset never adds consumption. The statistics entity retains measured energy. The card shows the corrected quantity when an approved adjustment applies.

Administrators can use **Developer Tools → Actions** to run `energy_insights.preview_energy_correction` and review the local interval, reason, quantity and daily split. Enter missing kWh, average W or an explicitly confirmed pair of consecutive calibration offsets. Use the returned token with `energy_insights.confirm_energy_correction` within ten minutes. Preview again with the same correction ID to replace it, or send only the ID and `revoke: true` to revoke it. [Examples and safeguards in Swedish](docs/METER_SYNC.md).

The estimated split affects eligible CE calculations. External legacy costs, Recorder, peak readings and CSV remain independent. **Physical counter synchronization is blocked** because other consumers would treat a technical step as consumption. No ZHA Toolkit dependency or Zigbee write is included.

## Partial archive and data quality

When daily records or peak evidence are incomplete, an enabled archive can preserve a closed month after independent checks against all three previous-period utility readings. The separate versioned supplement shares the archive's atomic HA Store. Only complete months enter the existing CSV. Keep the legacy automation and script off and retain the tracker.

Select a saved month to see the legacy totals in **Contracts & data quality**. The card marks tracker observations and shows a dash for unknown records. The history chart uses one legacy row per month and keeps its existing Cost Engine precedence. See [December checks](docs/ARCHIVE.md#8-partiellt-bokslut-i-202710b2).

## Archive recovery and meter calibration

The enabled archive retries incomplete months automatically. Check `sensor.energy_insights_statistik` → `archive.recovery` for evidence and blockers. Keep legacy writers off. [Recovery and CSV checks](docs/ARCHIVE.md).

For optional display calibration, open Developer Tools → Actions and run `energy_insights.calibrate_meter`. Enter the physical meter reading in kWh as `reference_kwh` while the configured raw sensor is current. The integration subtracts the raw reading at that instant. An unavailable or incompatible reading blocks calibration. Check the source timestamp yourself if updates have stopped.

After calibration, `sensor.energy_insights_calibrated_meter` shows the raw reading plus the signed offset. Attributes include `raw_kwh`, `last_calibration` (UTC timestamp, source, reference, raw reading and offset) and `history_count`. Repeat to recalibrate. Run `energy_insights.reset_calibration` to return to raw display and retain the history in HA Store. A different source requires fresh calibration. Both actions require administrator rights.

Keep the original energy entity configured for statistics and billing. The display has no state class. HA may retain ordinary display state history under its own recording settings. The integration never writes Recorder statistics or applies offsets to consumption, costs or CSV.

## Goal

Energy Insights combines Home Assistant energy statistics with a Python backend and a bundled dashboard card.

## Versioning

Calendar versions use `YYYY.MM.PATCHbN` for prereleases and `YYYY.MM.PATCH` for stable releases. Git tags add a leading `v`.

## Branch workflow

- `dev` — active development
- `beta` — HACS beta / release candidate
- `main` — stable only
- beta releases — GitHub prereleases
- stable releases — GitHub releases

## Current backend

The Python integration currently provides:

- UI config flow and reconfiguration
- device-class filtering for energy and power sources
- live-state entity picker for the Nord Pool price source
- configurable history start
- dynamic month/year period selector
- Recorder long-term statistics queries
- selected-period energy, gross/net cost and weighted prices
- average daily use and high/low consumption day
- incomplete current-day buckets are excluded from daily averages/extremes
- peak power normalized to kW
- current-month live utility-meter overrides
- Nord Pool price records for month and year/history start
- exact quarter-hour Nord Pool history with persistent daily-extrema cache when the selected source is the Nord Pool custom integration
- today's price records only include elapsed quarter-hours; future published quarter-hours are excluded
- startup-safe Nord Pool ordering via optional `after_dependencies`, with persistent quarter-hour cache retained if the Nord Pool action is temporarily unavailable
- Recorder `state` handling for Nord Pool total-class statistics
- Recorder `mean`/`min`/`max` fallback for measurement-class price sensors
- Recorder-side power conversion to kW
- 15-minute coordinator refresh
- Swedish and English translations

## Optional cost engine

Enable **Cost engine** in setup or reconfiguration to calculate supplier charges, grid charges, energy tax, VAT and the agreed share of costs. Results appear separately under `calculated_cost` on the statistics sensor. By default the card uses your existing gross and net sensors. After opt-in, a complete or estimated result replaces those amounts in the overview. An incomplete result keeps the original costs with a source label and a notice.

**Automatic monthly average spot price** estimates the area price from elapsed intervals. It supports a separate variable fee and optional monthly invoice inputs. Existing contracts keep their pricing model. Annual subscriptions and time-dependent grid and demand rates are optional. A submeter cannot establish a property peak.

Select **Energy tax** to choose ordinary, reduced or manual rates. For monthly variable contracts, record a preliminary or invoiced monthly rate separately. Missing data prevents a complete total. See [Cost engine](docs/COST_ENGINE.md) for units, billing rules, the source inventory, tax references, quality and correction steps.

Open **Contracts & data quality** for separate Recorder and Cost Engine status, price and meter coverage, and local gap times. [Energy gap recovery](docs/COST_ENGINE.md#energy-gap-recovery) can verify a missing cumulative difference and mark its timing as estimated when a common tariff applies. A sparse history tooltip shows the number of saved days. Select the historical month to load available evidence.

## Price and cost sensors

Enabling the cost engine adds five sensors to the Energy Insights device. They follow the current local month even when the dashboard shows a different month or year.

| Default entity ID | Value |
|---|---|
| `sensor.energy_insights_current_gross_price` | Current variable price including VAT, SEK/kWh |
| `sensor.energy_insights_monthly_gross_price` | Month-to-date variable price including VAT, SEK/kWh |
| `sensor.energy_insights_monthly_net_price` | Month-to-date variable price excluding VAT, SEK/kWh |
| `sensor.energy_insights_monthly_cost` | Accrued gross cost including allocated fees, SEK |
| `sensor.energy_insights_monthly_forecast` | Projected gross cost for the full month, SEK |

The three prices exclude subscriptions and demand charges. They already include the contracted share of metered energy. Multiply watts divided by 1000 by the current gross price for SEK per hour. Multiply an external meter's month-to-date kWh by the monthly gross price for an updated estimate in SEK. For an individual spot or time-window tariff the result depends on the load profile.

See [sensor calculations and examples](docs/COST_ENGINE.md#price-and-cost-sensors) for the price basis, missing inputs and safe use in templates.

## Contract history

During setup use **Add contract terms**. Use **Reconfigure → Add new contract version** to select electricity supply, grid, billing agreement or any combination. Leave the selection empty to keep the current setup. Existing installations require no migration. Recording terms leaves external totals unchanged and does not enable the cost engine.

Each selected section requires only a local start date. Enter all known terms for that date. Blank values remain unknown, including VAT, fuse rating, demand charges and the billing mode. Enter `0` for an agreed zero amount. Amounts use the units shown on each field, with a decimal point or comma. For each fixed fee use either 0–100% or an agreed monthly amount. A measured energy share is independent of the fixed fees.

To register a change, select only the affected sections and give each a new date. The form lists saved dates. The latest start date on or before the day in question applies, including that date. Before the first record the agreement is unknown. A new record stands on its own. Blank fields do not inherit earlier values. For a saved date use **Reconfigure → Complete or correct an existing contract version**. Select one section and date, edit the prefilled values and review the affected months. Confirmation retains earlier terms and calculations.

For both spot models, select an active spot price sensor without markup or energy tax. The picker includes custom sensors with or without a registry entry. The optional sensor VAT basis can differ from the VAT basis of manual contract inputs. Existing configurations follow the contract until you choose a separate sensor basis. See [VAT and corrections](docs/COST_ENGINE.md#contract-and-sensor-vat) before changing historical terms.

The final step saves all sections and source changes together in Home Assistant's config entry. Cancelling beforehand leaves the previous configuration intact. Include the Home Assistant configuration in backups. Removing the integration entry also removes its contract history.

## Monthly CSV archive

Monthly CSV archiving is opt-in. Before switching from the legacy writer, follow the [Swedish HA OS migration and rollback guide](docs/ARCHIVE.md). Stop all legacy writers before running `energy_insights.migrate_archive`. It validates the 19-column live file, keeps the original and places SHA-256 backups under `/config/energy_insights/backups/`. Verify the copy before running `energy_insights.enable_archive`. The `disable_archive` action preserves all files.

The backend appends missing closed months using Recorder. Inspect `archive` on `sensor.energy_insights_statistik` for progress, data sources and discrepancies. Historical rows and CE revisions are preserved. No dashboard changes are required.

## Integration icon

The integration bundles a turquoise lightning and chart icon under `custom_components/energy_insights/brand/`. [Home Assistant](https://developers.home-assistant.io/docs/core/integration/brand_images/) supports local branding from 2026.3 and [HACS](https://www.hacs.xyz/docs/publish/integration/#brand-assets) distributes these files with the integration.

## Runtime testing

Develop on `dev`, validate with CI, then promote to `beta`. Use only HACS prereleases for Home Assistant runtime testing. See [the development handoff](docs/HANDOFF.md) for local tests and remaining checks.

## Reference configuration

| Field | Entity |
|---|---|
| Cumulative energy | `sensor.develco_zhemi101_summering_av_leverans` |
| Current power | `sensor.develco_zhemi101_momentan_efterfragan` |
| Nord Pool net price | `sensor.nordpool_kwh_se3_sek_2_10_025` |
| Cumulative gross cost | `sensor.elkostnad_total_brutto` |
| Cumulative net cost | `sensor.elkostnad_total_netto` |
| Current month energy | `sensor.hushallsel_denna_manad` |
| Current month gross cost | `sensor.elkostnad_denna_manad` |
| Current month net cost | `sensor.elkostnad_denna_manad_netto` |
| History start | `2026-09-01` |

See [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) for the ownership/migration map and verified reference values.

## First-party dashboard card

The Energy Insights card is bundled with the integration and auto-loaded by Home Assistant. No manual Lovelace resource or Mushroom dependency is required.

```yaml
type: custom:energy-insights-card
```

The layout adapts to the width of the card. From 390 px, consumption and cost share a row, and the supplier and grid details appear side by side. Sections start collapsed by default and keep their state on sensor updates. The card follows Home Assistant's language (Swedish or English) and theme.

With the cost engine enabled, **Cost breakdown** shows supplier and grid charges, energy tax, VAT, fixed and variable costs and rates per billed kWh. Switch between inclusive and exclusive VAT inside the breakdown. The overview always uses the VAT-inclusive engine total. A forecast in SEK requires a current-month selection and sufficient data.

**Price records** follow the current calendar month and year in Home Assistant's time zone. The year label shows the first observed price date and the number of days with data. Selecting a different energy period leaves those records unchanged.

**Monthly history** shows consumption, cost and average price. Shared status appears once per chart. Select a month in a chart for details. A calculated or estimated stack uses VAT-inclusive retail, grid and tax amounts. Long charts open at the latest month and retain their scroll positions on sensor updates. **Contracts & data quality** shows applied terms, coverage, missing inputs and measurement cutoffs. Edit contracts through the integration's configuration flow.

The standalone `custom:energy-insights-history-card` remains available for backwards compatibility, but new dashboards should use the main card only. The main card auto-discovers `select.energy_insights_period` and `sensor.energy_insights_statistik`, with fallback support for legacy entity IDs during migration.

### Current-month forecast

For the active month, the consumption hero shows a projected full-month usage based on the average of completed days. The current incomplete day is excluded from the average, so the estimate is not artificially depressed earlier in the day.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md) for the planned full electricity cost engine, contract and tariff history, tenant/submeter support, archive migration and release gates. Existing cost sensors remain supported during the transition.

## License

MIT
