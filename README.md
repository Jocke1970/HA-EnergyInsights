# HA-EnergyInsights

Home Assistant integration for advanced electricity usage, cost and historical energy insights.

> **Development version** `2026.12.0b2` (unreleased)<br>
> **HACS beta** `2026.12.0b1`<br>
> **Latest stable:** **2026.10.0 / v2026.10.0**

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

## Optional cost engine in 2026.12.0b2

Enable **Cost engine** in setup or reconfiguration to calculate supplier charges, grid charges, energy tax, VAT and the agreed share of costs. Results appear separately under `calculated_cost` on the statistics sensor. The card still uses the original external cost sensors. The new calculation is off by default.

Select **Energy tax** to choose ordinary, reduced or manual rates. For monthly variable contracts, record a preliminary or invoiced monthly rate separately. Missing data prevents a complete total. See [Cost engine](docs/COST_ENGINE.md) for units, billing rules, the source inventory, tax references, quality and correction steps.

## Contract history

During setup or **Reconfigure**, use **Add contract terms** to select electricity supply, grid, billing agreement or any combination. Leave the selection empty to keep the current setup. Existing installations require no migration. External cost sensors still supply the totals. Recording terms leaves those external totals unchanged.

Each selected section requires only a local start date. Enter all known terms for that date. Blank values remain unknown, including VAT, fuse rating, demand charges and the billing mode. Enter `0` for an agreed zero amount. Amounts use SEK/month or SEK/kWh as labelled, with a decimal point or comma. For each fixed fee use either 0–100% or an agreed monthly amount. A measured energy share is independent of the fixed fees.

To register a change, select only the affected sections and give each a new date. The form lists saved dates. The latest start date on or before the day in question applies, including that date. Before the first record the agreement is unknown. A new record stands on its own. Blank fields do not inherit earlier values. Duplicate dates are rejected except when settling a preliminary monthly price with an invoice. Archived calculations can be revised explicitly.

The final step saves all sections and source changes together in Home Assistant's config entry. Cancelling beforehand leaves the previous configuration intact. Include the Home Assistant configuration in backups. Removing the integration entry also removes its contract history.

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

The bundled card uses a responsive premium layout with a consumption hero, stacked gross/net cost rows, collapsible detail accordions for consumption KPIs and Nord Pool records, with a compact consumption summary showing daily average and top power, source/status badges and a high-contrast diagnostic footer with red version emphasis.

Monthly history is integrated into the main Energy Insights card as the final collapsible section. It renders consumption, gross/net cost and weighted average price directly from the Python backend and replaces the legacy monthly `statistics-graph` cards.

The standalone `custom:energy-insights-history-card` remains available for backwards compatibility, but new dashboards should use the main card only. The main card auto-discovers `select.energy_insights_period` and `sensor.energy_insights_statistik`, with fallback support for legacy entity IDs during migration.

### Current-month forecast

For the active month, the consumption hero shows a projected full-month usage based on the average of completed days. The current incomplete day is excluded from the average, so the estimate is not artificially depressed earlier in the day.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md) for the planned full electricity cost engine, contract and tariff history, tenant/submeter support, archive migration and release gates. Existing cost sensors remain supported during the transition.

## License

MIT
