# Electricity costs in 2026.12.0b4

## Enabling the calculation

Use **Reconfigure → Enable cost engine**. The switch is off for both new and existing entries until explicitly enabled. Selecting a contract section alone never enables the calculation. The dashboard uses calculated or estimated totals when enabled and retains the external sources for fallback. To inspect the calculation, open Developer Tools → States and expand `calculated_cost` on `sensor.energy_insights_statistik`. The period selector controls the month or year.

Select the relevant sections in **Add contract terms**. Each record is a complete snapshot effective from a local date, including that day. Unfilled values remain unknown. Enter zero explicitly when there is no fee or markup. Terms can be added later. Missing terms produce an incomplete result. A provider name and fuse rating are optional metadata.

- **Electricity supply** supports a fixed rate, a spot sensor or a monthly variable price. Enter a signed markup or discount separately. The selected VAT basis applies to the rate, markup and monthly fee. For spot, select a price without energy tax, grid fees or the separately entered markup. Check the sensor's VAT basis and units before using it.
- **Monthly variable rate** uses the VAT basis of the corresponding retail contract. The price applies from the given date within that month only. A change of supplier requires a new rate. Enter a preliminary price for an estimate. To settle it, submit the same date and just the invoiced price. Both values are retained and the invoiced value takes precedence, including zero. A missing monthly rate never falls back to spot.
- **Grid** has its own VAT basis, transfer charge, monthly fee and demand flag. Set demand to **No** only when known. A demand tariff without a known payable amount prevents a complete total. A submeter agreement may specify a fixed demand payment or an explicit zero share. Site peak calculations are deferred to b6.
- **Billing agreement** in direct mode assigns all measured energy and fees. In submeter mode specify the payable share of measured kWh and each fixed fee independently. Each fixed fee accepts either a percentage of the supplier amount or the agreed payment including VAT. An agreed amount replaces that fee. A zero share requires no supplier fee. No property-wide energy or peak is inferred. The meter reading is used without deductions for individual loads.
- **Energy tax** requires an explicit selection. Standard and regional rates follow the local calendar year. Manual tax is the net amount after any deduction in SEK/kWh, valid from the chosen date through December 31 unless superseded. No deduction is applied to an override. Add another dated record for subsequent years.

## Swedish energy tax and VAT

The maintainer supplied the following figures and official references after external verification via ChatGPT on 2026-12-12. The development environment could not access the official sites directly. The statutory wording was also checked in a [mirror of the consolidated law](https://github.com/nab-collab/legalize-se/blob/f22c4e90535a9877947e3adb1c30e4eb8ea7e0d9/md/SFS_1994_1776.md) and [the 2027 ordinance](https://github.com/nab-collab/legalize-se/blob/f22c4e90535a9877947e3adb1c30e4eb8ea7e0d9/md/SFS_2026_1859.md).

| Local effective date | Standard SEK/kWh | Eligible deduction | Reduced SEK/kWh |
|---|---:|---:|---:|
| 2026-01-01 | 0.360 | 0.096 | 0.264 |
| 2027-01-01 | 0.362 | 0.096 | 0.266 |

All table amounts exclude VAT. The reduction applies only to eligible consumers in specified municipalities. It is never inferred from an electricity price area. Years outside this table require manual input. The calculation does not extrapolate the last known rate.

- [Skatteverket, 2026 legal guidance](https://www4.skatteverket.se/rattsligvagledning/edition/2026.14/323428.html)
- [SFS 2026:1859, section 1, 2027 annual rate](https://www.svenskforfattningssamling.se/sites/default/files/sfs/2026-11/SFS2026-1859.pdf)
- [Skatteverket, electricity tax](https://www.skatteverket.se/elskatt)
- [Lag (1994:1776) om skatt på energi, chapter 11, sections 3, 4 and 9](https://www.riksdagen.se/sv/dokument-och-lagar/dokument/svensk-forfattningssamling/lag-19941776-om-skatt-pa-energi_sfs-1994-1776/)

## Source inventory and measurement

| Existing input | How the legacy backend uses it | Use in CE calculations |
|---|---|---|
| Cumulative energy | Recorder monthly and daily changes | Adjacent Recorder sums converted to kWh |
| Power | Peak demand display | None |
| Net Nord Pool price | Price records and extrema | Only when explicitly chosen as the retail spot source |
| Cumulative gross and net cost | Separate monthly changes from external templates | None |
| Current month gross and net cost | Separate live overrides for current month | None |
| Live monthly energy | Current month override | None |

### Legacy formulas and archive boundary

Read-only review of HA_Garaget/dev `6ea0fc8` confirmed that both template totals use `round(previous_cost + delta_kWh * current_price, 6)` for a numeric price and meter readings with `0 < delta_kWh < 100`. Otherwise the previous total is retained. The energy baseline advances on valid energy and price, including rejected large deltas. A price outage can move consumption to a later price. Negative prices can reduce both totals. Utility meters allow net consumption.

The net template uses `sensor.nordpool_kwh_se3_sek_2_10_025`. The gross template uses `sensor.nordpool_kwh_se3_sek_3_10_025`. YAML comments describe tax and VAT as excluded and included respectively. Neither calculation explicitly adds VAT, energy tax, markup, grid, fixed fees or a tenant allocation. Check actual upstream VAT and additional-cost settings and compare invoices before assuming the economic meaning of either value. Never add CE components to either series.

The [b5 monthly archive](ARCHIVE.md) retains the externally derived gross and net columns. For each closed month it requires complete hourly sums and meter endpoints, compares valid monthly utility `last_period` readings and holds discrepancies. Cost per kWh requires positive energy. Preserved history is independent of dashboard selection and CE corrections. A future CE export requires its own versioned schema.

Recorder supplies five-minute short-term and hourly long-term statistics. Within each UTC hour the engine uses complete fine data when available, otherwise one full hourly bucket, never both. Energy uses adjacent reset-adjusted sums, with a preceding reading requested across the period boundary. Gaps and decreasing sums cannot establish a valid increment. The active period ends at the last five-minute boundary minus one bucket for Recorder to finish writing.

A spot sensor must report SEK, kr or öre per Wh, kWh or MWh. Matching uses the actual overlap of UTC intervals. Five-minute prices can resolve quarter-hour changes. Splitting a coarser energy increment uniformly across prices, hourly prices, varying bucket prices or state-only price records yield an estimate. Missing prices never use today's price for a past interval. Local dates select contracts and tax, so repeated autumn hours remain distinct and spring days have 23 hours.

## Amounts and quality

All calculation amounts are Decimal. VAT-inclusive inputs are divided by 1.25. Apply household VAT of 25% once to the net sum including energy tax. Round only for sensor output. The original net retail and grid subtotals exclude tax and VAT. The fixed and variable breakdown is an alternative grouping of the same charges.

Fixed fees accrue once for each local calendar day included, including an in-progress day, divided by that month's actual length. A mid-month change applies the corresponding daily rate on each side. The provisional forecast multiplies average variable cost for completed days by the number of days in the month and adds scheduled full-month fixed payments once. It does not predict future spot prices or future consumption changes.

| `calculated_cost` keys | Meaning |
|---|---|
| `status`, `total_sek` | `calculated`, `estimated` or `incomplete`. Incomplete totals are null. |
| `retail_net_sek`, `grid_net_sek`, `energy_tax_sek`, `vat_sek` | Components of the gross total |
| `components_net_sek` | Supply, markup, transfer, tax, fixed retail and grid fees, explicit demand amount |
| `fixed_gross_sek`, `variable_gross_sek`, `full_month_fixed_gross_sek` | Accrued totals and full-month fixed amount |
| `measured_kwh`, `billed_kwh` | Recorded increments and allocated usage |
| `average_sek_kwh`, `marginal_sek_kwh` | Gross all-in and gross variable-only averages per billed kWh. Null at zero billed usage. |
| `coverage_percent`, `energy_coverage_percent`, `as_of` | Matched and metered seconds as a percentage of the period through the exclusive cutoff. Full interval coverage alone does not guarantee complete contract terms. |
| `issues`, `missing`, `estimates`, `monthly_rate_status` | Measurement gaps, missing terms, estimate reasons and monthly price provenance |
| `tariff_versions`, `finalized_days`, `revisions` | Applied start dates, rate and source references, immutable days and correction revisions |
| `forecast_month_sek`, `forecast_status`, `forecast_completed_days` | Provisional current-month projection and sample size |

## Dashboard data contract

The overview uses `total_sek` only with a finite amount and `calculated` or `estimated` status. Missing engine attributes preserve the original panel. Incomplete inputs keep the external source label and suppress the CE total. The backend's `current_month` (HA local YYYY-MM) gates monthly forecasts. The card waits for the selected period to match the statistics before presenting a new result.

`calculated_cost.breakdown.gross` and `.net` have identical structure. Each contains `items` (supply, markup, retail_fixed, transfer, grid_fixed, tax, demand), `retail`, `grid`, `grid_with_tax`, `fixed`, `variable`, `total`, `average` and `marginal`. Amounts are SEK, rates are SEK per billed kWh. The overview and specification use grid including tax. The chart uses grid excluding tax plus a separate tax segment. The demand item covers explicit terms only.

For each basis Python rounds the full Decimal total to öre using half-up rounding. It distributes residual öre to items by signed rounding error and derives subtotals from those items. This keeps both groupings additive for negative prices and discounts. Display VAT equals rounded gross minus rounded net. Rates use unrounded amounts. Daily records remain unchanged. A missing component leaves its subtotal unknown. A known zero remains visible.

`agreement` describes configured terms on the last local day of the selected period. Applied tariff versions in the result identify actual historical inputs, including earlier changes. `energy_kwh` is the consumption tile, `energy_as_of` is the last live override update when available, and `period_end` is the exclusive query boundary. That boundary does not guarantee a reading at that instant. Compare these with CE `measured_kwh`, `billed_kwh` and `as_of` when investigating differences.

### Price record dates

The consumption selector controls `period_start` and `period_end`. The two price panels always use the current HA-local month and year. The lower bound for annual records, `price_window_start`, is the later of January 1 and the configured `history_start` normalized to the first day of its month.

`price_history_start` is the earliest local day that contributes to the annual extrema. `price_record_days` counts distinct days with usable prices, including days with partial data. Neither attribute establishes continuous interval coverage. The quarter-hour source uses saved daily records and elapsed readings from today. The hourly source counts finite Recorder candidates in the existing query, including zero and negative prices. Empty sources have no observed start. Older backends omit the attribute, so the card omits the date rather than inferring it from the energy period.

### Monthly charts and performance

The independent `cost_history` series is joined by month with the original `monthly_history`. CE rows contain status and energy and cost coverage. Complete and estimated rows include VAT-inclusive `retail`, `grid`, `tax`, `total` and `average`. Missing calendar days reduce coverage and withhold the CE total, including on 23/25-hour days. The charts use one cost source per month, keep the consumption series independent and break price lines at gaps or source changes. The JavaScript only scales the signed stacks for drawing.

The card uses a minimum readable label width and scales each SVG to the available space. Long histories start at the latest month. Each graph restores its own horizontal offset on refresh. Shared status and coverage appear below the graph, while mixed sources use month labels and a key. Hover, tap or press Enter on a month for details. The CE VAT label appears only when the chart contains a usable CE series. The cost specification displays SEK amounts with two decimals and per-kWh rates with up to three. The underlying calculations and storage are unchanged in b4.

Only saved closed days in the active revision contribute to previous months. Selecting the current month or year also supplies a transient month-to-date row through the same cutoff. A different selection omits that transient row. No bulk backfill runs when opening the graphs. Select a historical period to populate it from available statistics. Summaries are cached in memory by ledger snapshot, month, history start, time zone and revisions. The first aggregation runs in an executor. The new series is excluded from Recorder storage. No new Store format or Recorder query is required.

## Storage and corrections

The config entry stays at version 1. The nested contract schema moves from v1 to v2 in memory and is written only on an explicit contract edit. It adds monthly and tax schedules. Existing v1 records remain valid.

A separate atomic HA Store named `energy_insights.costs.<entry_id>` holds closed local days keyed by date and revision. It stores unrounded net components as strings, measured and billed energy, the matched spot amount before allocation, provenance and quality. Repeated refreshes replace drafts by key. Past days with complete, unestimated data are frozen after the month ends. Incomplete and preliminary days can be filled from historical data. Keep Home Assistant storage in backups.

For an intentional correction, add the appropriate dated terms and select **Recalculate an archived month** in Reconfigure. Choose any date in that month. Select that period to calculate from retained Recorder data. A new revision preserves the prior version in storage. If the original readings are unavailable, the new revision may be incomplete or estimated. There is no direct edit of a finalized record. No live CSV files are involved.
