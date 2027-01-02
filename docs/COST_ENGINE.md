# Electricity costs in 2027.1.0b6

## Enabling the calculation

Use **Reconfigure → Enable cost engine**. The switch is off for both new and existing entries until explicitly enabled. Selecting a contract section alone never enables the calculation. The dashboard uses calculated or estimated totals when enabled and retains the external sources for fallback. To inspect the calculation, open Developer Tools → States and expand `calculated_cost` on `sensor.energy_insights_statistik`. The period selector controls the month or year.

Select **Add contract terms** during setup or **Add new contract version** in Reconfigure. Each record is a complete snapshot effective from a local date, including that day. Unfilled values remain unknown. Enter zero explicitly when there is no fee or markup. Terms can be added later. Missing terms produce an incomplete result. A provider name and fuse rating are optional metadata.

- **Electricity supply** supports a fixed rate, consumption-weighted spot, a supplier monthly rate or automatic monthly average spot. Enter a signed markup or discount separately. The contract VAT basis applies to manual rates, markup, separate variable fees and subscriptions. The spot sensor can have its own VAT setting. For spot, select a price without energy tax, grid fees or the separately entered markup. Check the sensor's VAT basis and units before using it.
- **Monthly variable rate** uses the VAT basis of the corresponding retail contract. The price applies from the given date within that month only. A change of supplier requires a new rate. Enter a preliminary price for an estimate. To settle it, correct the saved monthly version and add the invoiced price. Both values are retained and the invoiced value takes precedence, including zero. A missing monthly rate never falls back to spot.
- **Grid** has its own VAT basis, transfer charge, monthly fee and demand flag. Set demand to **No** only when known. A demand tariff without a known payable amount prevents a complete total. A submeter agreement may specify a fixed demand payment or an explicit zero share. Direct subscriptions can use the manual peak rules below.
- **Billing agreement** in direct mode assigns all measured energy and fees. In submeter mode specify the payable share of measured kWh and each fixed fee independently. Each fixed fee accepts either a percentage of the supplier amount or the agreed payment including VAT. An agreed amount replaces that fee. A zero share requires no supplier fee. No property-wide energy or peak is inferred. The meter reading is used without deductions for individual loads.
- **Energy tax** requires an explicit selection. Standard and regional rates follow the local calendar year. Manual tax is the net amount after any deduction in SEK/kWh, valid from the chosen date through December 31 unless superseded. No deduction is applied to an override. Add another dated record for subsequent years.

## Contract and sensor VAT

| Input | VAT basis |
| --- | --- |
| Recorder spot readings and legacy sensor-basis area prices | Retail `price_vat_basis` for the external sensor |
| Raw Nord Pool daily and interval service prices | Excluding VAT, independent of the sensor setting |
| Fixed prices, markup or discount, dated or monthly variable fees, retail subscriptions | Retail `vat_basis` |
| Preliminary and invoiced energy prices, including an override of the automatic monthly model | Retail `vat_basis` |
| Grid tariff and grid subscription | Grid `vat_basis` |
| Agreed gross monthly payments and external site demand invoice | Including VAT |
| Energy tax | Excluding VAT |

Select **Including VAT** or **Excluding VAT** according to the sensor's actual readings. Blank or **Use contract VAT basis** inherits the retail setting, preserving b6 behavior. If both are unknown and a sensor rate is needed, the result is incomplete. Names and entity IDs never determine the VAT basis. A manually entered monthly price takes precedence over the area estimate and follows the contract setting.

For example, consider 10 billed kWh, a gross sensor rate of 1.25 SEK/kWh, a net markup of 0.02 and a net variable fee of 0.08. The energy component is 10 SEK net. The two fees add 1 SEK net. This retail subtotal is 11 SEK before VAT and 13.75 SEK including VAT. Grid fees and energy tax are separate. Calculation uses Decimal and applies VAT once after normalization.

**Contracts & data quality** shows both settings for a spot agreement and indicates inheritance. The sensor's `agreement` contains `vat_basis`, effective `price_vat_basis` and `price_vat_inherited` for the last selected day. Newly computed spot days include VAT references in `calculated_cost.tariff_versions`. A historical period can span multiple versions. The card's VAT display switch only changes presentation.

### Complete or correct a saved date

1. Open **Reconfigure**. Leave **Add new contract version** and **Recalculate an archived month** empty. Choose **Complete or correct an existing contract version** for supply, grid, billing, tax or monthly inputs.
2. Select the saved start date. The correction form shows the saved effective date. The date is locked. Review the prefilled values, including any explicit zeros and No settings.
3. For a missing spot source, choose its sensor and the sensor VAT basis. Leave other rates and allocations intact. A new effective date belongs under **Add new contract version**.
4. Review the listed months and confirm. Cancelling beforehand leaves the entry and calculations intact. A changed month list needs renewed confirmation. A concurrent entry change requires a fresh flow.
5. Open the affected periods to rebuild from available data. Earlier calculations remain stored. A new revision may be incomplete while evidence is missing. This operation never updates legacy costs or the CSV archive.

## Automatic monthly average spot price

Select `monthly_average_spot` and a clean Nord Pool area sensor. Check whether it includes VAT. Remove any embedded supplier fee before using a separate fee. Historical coverage can come from saved facts, the custom integration’s services and Recorder. No supplier credential or monthly invoice entry is required.

| Model | Energy charge before separate fees |
| --- | --- |
| Spot | Sum each increment of billed kWh times its matching interval price |
| Automatic monthly average spot | Sum price × elapsed seconds, divide by elapsed seconds, then multiply by billed kWh |
| Monthly variable | Apply the supplied monthly price. A missing rate leaves the result incomplete |
| Fixed | Apply the dated rate per billed kWh |

For example, two equal intervals at −1 and 3 SEK/kWh give an area rate of 1. With 1 and 3 billed kWh respectively, the area model costs 4 SEK and the individual spot model costs 8 SEK before fees and VAT. The area model is always `estimated` while it approximates the biller's individual weighted price.

Each source uses the full local calendar month through the Recorder cutoff, including periods with no consumption. UTC durations handle 15-minute and hourly prices and both clock changes. No future intervals enter the amount. A year is settled month by month. Changing contracts changes which billed kWh use each price. A missing price interval blocks the automatic total. The card can still show the independent legacy fallback.

### Historical price recovery

Only `monthly_average_spot` uses this recovery path. It reads the selected retail entity. A linked registry entry must belong to Nord Pool and agree with the state about the area. A state-only sensor needs Nord Pool attributes including `raw_today` and an explicit region. Supported service recovery covers SE1–SE4 in SEK with local day boundaries matching Europe/Stockholm. Incompatible currency, unit, platform, area or extra costs prevent service use. The adapter never derives the region or VAT from an entity name or price level.

1. Reuse compatible complete local days from the revisioned ledger or matching extrema cache. High and low records alone cannot establish an average.
2. For missing **closed days**, request `nordpool.daily` with `{"currency":"SEK","area":"SE3","year":"2026"}` for the applicable area and year. Match the exact date in both delivery fields and read `multiAreaDailyAggregates[].averagePerArea[area]`. Multiply by the actual elapsed seconds of that local day. A 23-hour or 25-hour day has the corresponding weight. Future dates and the monthly array never enter the calculation.
3. For an **open day**, request `nordpool.hourly` with `{"currency":"SEK","area":"SE3","date":"2026-12-01"}` for the applicable date. Use timestamped `multiAreaEntries[].entryPerArea[area]`. Require non-overlapping 15- or 60-minute deliveries covering the elapsed period. Clip the last interval to the Recorder cutoff, which reserves one completed five-minute bucket for flushing.
4. On failure, use Recorder for the affected sensor and day. A partial service reply cannot be added to overlapping Recorder intervals. Any outstanding gap in the required area price series blocks the automatic total. Consumption-weighted spot continues to require matching interval evidence.

The adapter groups calls by service, area and year or date. It keeps up to 12 responses in memory for one hour, invalidates them on local date change, limits each call to eight seconds and backs off for 15 minutes on service errors or invalid response envelopes. Missing dates in a valid annual reply use Recorder while that reply is cached. Completed facts persist in the existing CE Store. Open-day intervals stay in memory. Previous calculation revisions remain available.

#### Source verification and VAT

The custom integration's [service handlers](https://github.com/custom-components/nordpool/blob/1eaa2490943bb41a2e322e9349ba2d7c6746a94b/custom_components/nordpool/services.py) require a string year. Its [API client](https://github.com/custom-components/nordpool/blob/1eaa2490943bb41a2e322e9349ba2d7c6746a94b/custom_components/nordpool/aio_price.py#L282-L300) returns raw DayAhead responses for these calls. The [sensor](https://github.com/custom-components/nordpool/blob/1eaa2490943bb41a2e322e9349ba2d7c6746a94b/custom_components/nordpool/sensor.py#L268-L305) separately converts units, applies VAT and rounds using [the configured factors](https://github.com/custom-components/nordpool/blob/1eaa2490943bb41a2e322e9349ba2d7c6746a94b/custom_components/nordpool/const.py#L102-L117). The installed custom integration revision has not been independently identified.

Raw SEK/MWh divided by 1000 gives net SEK/kWh. An explicit contradictory unit or VAT flag rejects the reply. The December 15 reference of 1490.04 gives 1.49004 net and 1.86255 gross. Averaging rounded gross sensor readings yielded 1.8627083333. The engine retains Decimal precision and applies the sensor VAT divisor only to sensor-basis evidence. VAT on the net bill is added once.

Synthetic fixtures reproduce the November 30-day mean of 1.8513273333 SEK/kWh (1.85133 rounded), 1.8400207143 for December 1–14 and 1.4095989583 over 96 intervals on December 1 (1.40960 rounded). At 274.13 kWh with net per-kWh charges of 0.07, 0.0445, 0.356 and 0.36, zero fixed charges and 25% VAT, the November example totals 918.96 SEK. These are regression checks. Actual bill reconciliation remains open.

#### Reading the diagnostics

In Developer Tools → States inspect `price_recovery` on the statistics sensor alongside `calculated_cost`. HA excludes the detailed attribute from Recorder writes.

- `sources` groups covered seconds, expected seconds, percentages, missing periods, areas, Recorder units and configured sensor VAT by retail sensor. Origins include `nordpool_daily`, `nordpool_hourly`, `recorder` and the older `nordpool` integral.
- `calls`, `cache_hits` and `rejected` describe the latest refresh. Reasons distinguish timeouts, missing dates, incompatible settings, overlapping intervals and other invalid responses. `service_input`, `service_divisor` and `output` describe normalization.
- `energy_gaps` lists meter gaps independently. Gap lists show a count and the first 20 contiguous periods, using local timestamps with offsets and exclusive ends. A missing cumulative reading can break both adjacent increments. Coverage excludes the union of missing energy and price periods. A complete area mean may be visible while energy is incomplete and the total remains unavailable.

### Energy gap recovery

Recorder timestamps identify bucket starts. The cumulative `sum` and meter `state` belong to the end of the bucket. Losing a sum at local midnight can invalidate **both** adjacent differences, even with raw sensor updates on both sides. A full hourly replacement may still resolve the problem. The day split happens after interval selection.

1. Find uncovered spans after selecting one resolution per hour. Use the same Recorder reads as before, requesting `last_reset` too. Only consider spans with two endpoints at the same resolution. The limits are one hour for five-minute data and two hours for hourly data. These conservative limits restrict the time distribution estimate.
2. Require finite, nondecreasing endpoint sums and states in kWh. Verify their differences agree within 0.00000001 kWh for floating-point noise. Reject changed reset markers, conflicting rows and inconsistent intermediate evidence. A missing interior sum can be crossed when its state is consistent. Zero consumption requires affirmative evidence.
3. Accept the measured difference once. An independent complete saved meter day takes priority over an estimated split. The active retail, grid, billing, tax and monthly records must agree across midnight. A gap crossing a month or year needs a separate boundary reading. Individual spot, time-window transfer and direct demand tariffs cannot use this recovery. The engine retains `energy_gap` when evidence or eligibility fails.
4. For a common monthly rate, allocate the verified kWh over the affected days by elapsed UTC seconds, giving the last part the Decimal remainder. The total is measured. The timing is estimated (`energy_split`). The result stays `estimated` even with 100% coverage. Linked days remain retryable until closed together. A correction cannot reuse an old allocation as an independent meter reading. Finalized days and older revisions stay intact.

Open **Contracts & data quality** to compare Recorder and CE status, energy, price and matched cost coverage. The notice uses the reported causes. Missing terms are listed only when present. Area prices show month and bidding area with the source entity in the tooltip. The first three gaps per group use HA local time.

In the unrecorded `price_recovery` attribute, each area source has an independent `price_coverage_percent`. Individual spot has `spot_coverage_percent` and `spot_gaps` when interval evidence is available. These percentages describe price time, independent of the meter. `energy_recovery` reports a count, `recovered_kwh` allocated to the selection, and up to 20 unique spans with local boundaries, `verified_kwh`, `method: recorder_sum_delta` and `timing_estimated`. The two sides of a midnight gap count once. Unresolved intervals stay in `energy_gaps`.

#### Read-only Recorder check

In the browser console of an authenticated HA dashboard, run the following to inspect the December example. Adjust the statistics sensor ID if renamed. The two tables show UTC bucket boundaries. Local midnight in this example is 23:00 UTC on December 9. Check the rows **ending** at the boundaries and the surrounding hours before drawing conclusions. Short-term statistics may already have expired. Keep private meter values local.

```js
(async () => {
  const ha = document.querySelector("home-assistant").hass
  const sensor = ha.states["sensor.energy_insights_statistik"] ?? ha.states["sensor.statistik"]
  const id = sensor?.attributes.source_energy_total
  if (!id) throw new Error("Check the statistics sensor ID and source_energy_total")
  for (const period of ["5minute", "hour"]) {
    const rows = await ha.callWS({
      type: "recorder/statistics_during_period",
      statistic_ids: [id], period,
      start_time: "2026-12-09T22:00:00+01:00",
      end_time: "2026-12-10T02:00:00+01:00",
      units: {energy: "kWh"}, types: ["sum", "state", "last_reset"]
    })
    console.table((rows[id] || []).map(r => ({
      period, ...r, start: new Date(r.start).toISOString(),
      end: new Date(r.end).toISOString()
    })))
  }
})()
```

Raw state history alone cannot verify the energy in the exact 23:55–00:05 interval. No interpolation from nearby raw samples or replacement with a live consumption override occurs.

## Variable retail fees and optional invoices

The retail sum includes energy, signed markup, a separate signed variable amount per billed kWh and the fixed subscription. Manually entered energy and variable amounts follow the retail VAT setting. Existing b5 contracts without a separate component retain their previous total. For automatic monthly average pricing, explicitly configure the fee or enter a dated zero if the agreement has none.

| Variable fee choice | When the month has no fee entry |
| --- | --- |
| Dated | Use the amount on this retail snapshot |
| Monthly | Show an incomplete calculation |
| Monthly with last known estimate | Use the most recent earlier amount within the same retail terms and flag `variable_carried`. Without an earlier amount the result is incomplete |

In **Monthly rates and invoice inputs**, enter the first applicable date in the month. For a full month use day one. A price entered on a later day applies from that day. A new retail snapshot needs its own inputs. The energy price for either monthly model and the separate variable fee can each be preliminary or invoiced. They are selected independently. A monthly fee entry takes priority over a dated variable rate. For the same date the invoiced amount takes precedence over the preliminary amount, including zero. To complete or amend a saved date select the existing monthly version. Exclude components that are already charged separately.

Updating a monthly amount creates new revisions for affected months, including later months that use a carried fee. Selecting explicit recalculation for the same month in that submission creates just one revision. Open the period to compute it. Superseded records stay in the CE Store. If detailed statistics have expired the engine can reuse retained energy and compatible price or window facts. Unavailable evidence can leave a correction incomplete. This does not revise external costs or CSV history.

`monthly_rate_status` and `variable_cost_sources` describe individual inputs. `tariff_versions` gives their dates. `monthly_average_net_sek_kwh` is keyed by month and sensor, `area_price_sources` lists the origins and `demand_kw` is keyed by month and grid start date. An invoiced price alone does not verify a household bill. The overall status stays `estimated` for any estimate, `incomplete` for missing required data and `calculated` for complete inputs. There is no invoice-verified status.

### Supplier interfaces reviewed

- The [Tibber SDK price and subscription types](https://github.com/tibber/Tibber.SDK.NET/blob/b9c2d4a4d8df3bf58417154192785d3f1871da09/src/Tibber.Sdk/GeneratedEntities.cs#L4084-L4138) expose total, energy and tax. The [pyTibber historical query](https://github.com/Danielhiversen/pyTibber/blob/6c6fb50c923f34eafecf2b24b010a7bd84195ae3/tibber/gql_queries.py#L41-L60) requests a subscription total. Neither establishes the separately billed historical variable component for a particular contract.
- [HA Nord Pool actions](https://github.com/home-assistant/core/blob/946a3bcf11af37ec9f171c6697bf95b418ae39ab/homeassistant/components/nordpool/services.yaml) cover area prices and indices. They cannot establish a supplier's retail adjustments.
- Direct access to the Vattenfall, Fortum, Skellefteå Kraft, GodEl and Ei pages was blocked in the development environment. Coverage remains unverified. Automatic import requires documented historical access, contract identity, units, VAT basis, fee scope and revision semantics. No scraping, inferred difference or provider preset is used.

## Subscription and grid rules

Choose one subscription unit per contract. A monthly amount accrues over that month's local calendar days. An annual amount accrues at 1/365 or 1/366 per day. Each change applies on its effective date. Agreed gross monthly payments replace the allocated subscription. A zero share requires no underlying fee.

For a **direct** meter with demand enabled, enter SEK/kW per month, interval length (15, 30 or 60 minutes), peak count (1–31) and whether only one peak per local day is eligible. The engine converts complete, non-overlapping kWh increments to average kW in each clock interval. Repeated autumn hours are distinct. Coarse readings cannot establish shorter peaks. The arithmetic mean of the highest eligible N peaks is multiplied by the applicable price. Only daily candidates are retained. Too few observations or insufficient resolution prevent a total.

One optional local window controls both demand and the alternate transfer rate. Enter whole hours with an exclusive end, including 24 for midnight. Overnight windows are supported. Restrict by calendar month numbers, Monday–Friday and explicit excluded ISO dates. Each local date uses its own restrictions. With no restrictions all hours apply. Outside the window transfer uses the regular rate. A closed season has no direct peak charge. A partly entered window is incomplete. Check the calendar against the provider's tariff before enabling it.

Each grid version has its own monthly peak selection. The fee accrues for applicable days divided by calendar days in the month. Current-month peaks remain estimates. The forecast is withheld when a future demand amount is unknown. Other billing conventions, automatic holiday calendars and provider-specific presets require verification.

For a **submeter**, set the energy share and three fee allocations independently. A zero demand share or an agreed gross monthly payment needs no peak calculation. A positive percentage requires the externally billed gross site amount for the month and applicable grid terms. No tenant peak is used. A possible agreement charges all metered energy with the agreed variable rates and excludes fixed and demand fees. These choices must be entered explicitly. No special treatment applies to individual loads.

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
| Cumulative energy | Recorder monthly and daily changes | Adjacent Recorder sums and verified cumulative differences in kWh |
| Power | Peak demand display | None |
| Net Nord Pool price | Price records and extrema | Only when explicitly chosen as the retail spot source |
| Cumulative gross and net cost | Separate monthly changes from external templates | None |
| Current month gross and net cost | Separate live overrides for current month | None |
| Live monthly energy | Current month override | None |

### Legacy formulas and archive boundary

Read-only review of HA_Garaget/dev `6ea0fc8` confirmed that both template totals use `round(previous_cost + delta_kWh * current_price, 6)` for a numeric price and meter readings with `0 < delta_kWh < 100`. Otherwise the previous total is retained. The energy baseline advances on valid energy and price, including rejected large deltas. A price outage can move consumption to a later price. Negative prices can reduce both totals. Utility meters allow net consumption.

The net template uses `sensor.nordpool_kwh_se3_sek_2_10_025`. The gross template uses `sensor.nordpool_kwh_se3_sek_3_10_025`. YAML comments describe tax and VAT as excluded and included respectively. Neither calculation explicitly adds VAT, energy tax, markup, grid, fixed fees or a tenant allocation. Check actual upstream VAT and additional-cost settings and compare invoices before assuming the economic meaning of either value. Never add CE components to either series.

The [b5 monthly archive](ARCHIVE.md) retains the externally derived gross and net columns. For each closed month it requires complete hourly sums and meter endpoints, compares valid monthly utility `last_period` readings and holds discrepancies. Cost per kWh requires positive energy. Preserved history is independent of dashboard selection and CE corrections. A future CE export requires its own versioned schema.

Recorder supplies five-minute short-term and hourly long-term statistics. Within each UTC hour the engine uses complete fine data when available, otherwise one full hourly bucket, never both. Energy uses adjacent reset-adjusted sums, with a preceding reading requested across the period boundary. Decreasing sums block an increment. Nonadjacent values require the separate checks in [energy gap recovery](#energy-gap-recovery). The active period ends at the last five-minute boundary minus one bucket for Recorder to finish writing.

A spot sensor must report SEK, kr or öre per Wh, kWh or MWh. Matching uses the actual overlap of UTC intervals. Five-minute prices can resolve quarter-hour changes. Splitting a coarser energy increment uniformly across prices, hourly prices, varying bucket prices or state-only price records yield an estimate. Missing prices never use today's price for a past interval. Local dates select contracts and tax, so repeated autumn hours remain distinct and spring days have 23 hours.

## Amounts and quality

All calculation amounts are Decimal. VAT-inclusive inputs are divided by 1.25. Apply household VAT of 25% once to the net sum including energy tax. Round only for sensor output. The original net retail and grid subtotals exclude tax and VAT. The fixed and variable breakdown is an alternative grouping of the same charges.

Monthly fees accrue once for each local calendar day included, including an in-progress day, divided by that month's actual length. A mid-month change applies the corresponding daily rate on each side. The provisional forecast multiplies average variable cost for completed days by the number of days in the month and adds scheduled full-month fixed payments once. It does not predict future spot prices or future consumption changes.

| `calculated_cost` keys | Meaning |
|---|---|
| `status`, `total_sek` | `calculated`, `estimated` or `incomplete`. Incomplete totals are null. |
| `retail_net_sek`, `grid_net_sek`, `energy_tax_sek`, `vat_sek` | Components of the gross total |
| `components_net_sek` | Supply, markup, separate variable fee, transfer, tax, subscriptions and demand |
| `fixed_gross_sek`, `variable_gross_sek`, `full_month_fixed_gross_sek` | Accrued totals and full-month fixed amount |
| `measured_kwh`, `billed_kwh` | Recorded increments and allocated usage |
| `average_sek_kwh`, `marginal_sek_kwh` | Gross all-in and gross variable-only averages per billed kWh. Null at zero billed usage. |
| `coverage_percent`, `energy_coverage_percent`, `as_of` | Matched and metered seconds as a percentage of the period through the exclusive cutoff. Full interval coverage alone does not guarantee complete contract terms. |
| `issues`, `missing`, `estimates`, `monthly_rate_status` | Measurement gaps, missing terms, estimate reasons and monthly price provenance |
| `tariff_versions`, `finalized_days`, `revisions` | Applied start dates, rate and source references, immutable days and correction revisions |
| `forecast_month_sek`, `forecast_status`, `forecast_completed_days` | Provisional current-month projection and sample size |

## Price and cost sensors

These entities are registered with **Cost engine** enabled. Their default IDs use the prefix `sensor.energy_insights_`. The device, language-independent unique IDs and entity registry preserve user renames across reloads. Changing the dashboard period leaves the sensor period on the current local month.

| ID suffix | Unit | HA state class | Calculation |
|---|---|---|---|
| `current_gross_price` | SEK/kWh | `measurement` | Gross charge for one additional measured kWh at the current local time |
| `monthly_gross_price` | SEK/kWh | `measurement` | Accrued variable cost including VAT divided by measured kWh |
| `monthly_net_price` | SEK/kWh | `measurement` | The same variable cost excluding VAT divided by measured kWh |
| `monthly_cost` | SEK | `total` | CE gross total through the Recorder cutoff, including accrued fixed and demand charges |
| `monthly_forecast` | SEK | None | CE full-month gross forecast from completed days and scheduled fees |

The monetary total can decrease with negative prices and corrections. Its `last_reset` is local midnight on the first day of the month. A forecast is a changing projection. Assigning a cumulative state class to it would let consumers sum changes in a prediction. HA permits only `total` for monetary statistics.

### Current and average prices

All three prices exclude fixed and demand charges. The net components are supply, signed markup, separate variable retail charges, transfer and energy tax. Apply the agreed energy share once to the metered consumption and household VAT once to the net sum. Use the unrounded Decimal amounts before displaying rates to six decimals. For a 50% share and a gross tariff of 2 SEK per billed kWh, one additional metered kWh costs 1 SEK. The card retains its existing amounts per **billed** kWh.

- **Individual spot** uses the live state of the contract price entity for the current rate, including its unit and separate sensor VAT basis. State changes trigger a local update. The monthly price uses the ledger's matched consumption and prices.
- **Fixed price** uses the active contract. **Monthly variable** requires a preliminary or invoiced monthly rate. Either monthly model respects applicable invoice overrides. The automatic monthly spot model otherwise uses the elapsed, time-weighted area mean, with service data already net. A change to this mean revalues earlier usage under that price in the month.
- The current price uses the active transfer window, calendar exclusions, tax and billing agreement. Hourly local updates cover tariff boundaries. The monthly prices use the actual variable amounts accrued under each dated agreement and time window. They follow the reference meter's consumption profile, which can differ from an appliance's profile.

A missing price input produces `unknown`. An explicit zero or a negative price is valid. Without positive measured kWh there is no monthly unit price. An energy gap can leave the current tariff usable while the monthly amounts are unknown. Missing fixed fees may block a total without blocking the variable price. A forecast needs at least one completed day and known scheduled fees. Failed coordinator refreshes make the entities unavailable. No legacy cost is substituted.

### Shared data and diagnostics

The coordinator reuses the current month or the current year's month-to-date rows. For historical selections it calculates one shared current month before loading the selected period, preserving dashboard diagnostics. The same ledger, price cache, revisions and Recorder cutoff apply. No entity reads Recorder or calls a Nord Pool service. The spot listener reads the HA state machine. At rollover the previous month's values expire while new Recorder evidence is pending.

Inspect `status`, `month`, `calculated_at`, `price_basis`, `vat_included`, `tariff_versions`, `issues`, `missing` and `estimates`. Where applicable, `as_of` identifies the Recorder cutoff or live spot observation. Monthly entities include `cost_status`, `revision`, measured and billed kWh, recovered kWh, energy and matched coverage, price coverage by source, variable fee provenance and price models. The forecast adds `forecast_completed_days`. The current automatic price reports coverage for its own area source. Detailed diagnostics are excluded from Recorder attributes to limit writes.

### External calculations

Use the following expressions in separate Home Assistant template sensors. Replace the example input IDs with your own. For a running cost in SEK/h use this availability condition and state expression.

```yaml
availability: "{{ is_number(states('sensor.load_power_w')) and is_number(states('sensor.energy_insights_current_gross_price')) }}"
state: >-
  {{ (states('sensor.load_power_w') | float / 1000
      * (states('sensor.energy_insights_current_gross_price') | float)) | round(4) }}
```

For an estimated month-to-date cost in SEK, use a local calendar-month energy meter. Recompute the whole product whenever either input changes. This reprices earlier consumption when the monthly price changes.

```yaml
availability: "{{ is_number(states('sensor.load_month_kwh')) and is_number(states('sensor.energy_insights_monthly_gross_price')) }}"
state: >-
  {{ (states('sensor.load_month_kwh') | float
      * (states('sensor.energy_insights_monthly_gross_price') | float)) | round(2) }}
```

These estimates allocate usage already included in the reference meter. Adding them to the monthly bill would count that consumption twice.

See the [b10 runtime reference values](HANDOFF.md#b10-runtime-verification) for the two observed periods.

## Dashboard data contract

The overview uses `total_sek` only with a finite amount and `calculated` or `estimated` status. Missing engine attributes preserve the original panel. Incomplete inputs keep the external source label and suppress the CE total. The backend's `current_month` (HA local YYYY-MM) gates monthly forecasts. The card waits for the selected period to match the statistics before presenting a new result.

`calculated_cost.breakdown.gross` and `.net` have identical structure. Each contains `items` (supply, markup, variable_cost, retail_fixed, transfer, grid_fixed, tax, demand), `retail`, `grid`, `grid_with_tax`, `fixed`, `variable`, `total`, `average` and `marginal`. Amounts are SEK, rates are SEK per billed kWh. The overview and specification use grid including tax. The chart uses grid excluding tax plus a separate tax segment. The demand item follows the selected billing agreement.

For each basis Python rounds the full Decimal total to öre using half-up rounding. It distributes residual öre to items by signed rounding error and derives subtotals from those items. This keeps both groupings additive for negative prices and discounts. Display VAT equals rounded gross minus rounded net. Rates use unrounded amounts. Daily records remain unchanged. A missing component leaves its subtotal unknown. A known zero remains visible.

`agreement` describes configured terms on the last local day of the selected period. Applied tariff versions in the result identify actual historical inputs, including earlier changes. `energy_kwh` is the consumption tile, `energy_as_of` is the last live override update when available, and `period_end` is the exclusive query boundary. That boundary does not guarantee a reading at that instant. Compare these with CE `measured_kwh`, `billed_kwh` and `as_of` when investigating differences.

### Price record dates

The consumption selector controls `period_start` and `period_end`. The two price panels always use the current HA-local month and year. The lower bound for annual records, `price_window_start`, is the later of January 1 and the configured `history_start` normalized to the first day of its month.

`price_history_start` is the earliest local day that contributes to the annual extrema. `price_record_days` counts distinct days with usable prices, including days with partial data. Neither attribute establishes continuous interval coverage. The quarter-hour source uses saved daily records and elapsed readings from today. The hourly source counts finite Recorder candidates in the existing query, including zero and negative prices. Empty sources have no observed start. Older backends omit the attribute, so the card omits the date rather than inferring it from the energy period.

### Monthly charts and performance

The independent `cost_history` series is joined by month with the original `monthly_history`. CE rows contain status and energy and cost coverage. Complete and estimated rows include VAT-inclusive `retail`, `grid`, `tax`, `total` and `average`. Missing calendar days reduce coverage and withhold the CE total, including on 23/25-hour days. The charts use one cost source per month, keep the consumption series independent and break price lines at gaps or source changes. The JavaScript only scales the signed stacks for drawing.

The card uses a minimum readable label width and scales each SVG to the available space. Long histories start at the latest month. Each graph restores its own horizontal offset on refresh. Shared status and coverage appear below the graph, while mixed sources use month labels and a key. Hover, tap or press Enter on a month for details. The CE VAT label appears only when the chart contains a usable CE series. The cost specification displays SEK amounts with two decimals and per-kWh rates with up to three. The underlying calculations and storage are unchanged in b4.

Only saved closed days in the active revision contribute to previous months. Selecting the current month or year also supplies a transient month-to-date row through the same cutoff. A different selection omits that transient row. No bulk backfill runs when opening the graphs. Select a historical period to populate it from available statistics. Summaries are cached in memory by ledger snapshot, month, history start, time zone and revisions. The first aggregation runs in an executor. The new series is excluded from Recorder storage. No new Store format or Recorder query is required.

At rollover, selecting December also closes November 30. If this is the only saved November day, one full day out of 30 yields 3.33% matched coverage. This percentage alone says nothing about Recorder retention. Sparse history rows expose `stored_days` and `expected_days` in the cost chart details. Select November to fetch missing days. If coverage stays low, inspect the gaps in the selected month and its active revision. Use the explicit recalculation action below to create another revision.

## Storage and corrections

The config entry stays at version 1. The nested contract schema moves from v1 to v2 in memory and is written only on an explicit contract edit. It adds monthly and tax schedules. Existing v1 records remain valid.

A separate atomic HA Store named `energy_insights.costs.<entry_id>` holds closed local days keyed by date and revision. It stores unrounded net components as strings, measured and billed energy, the matched spot amount before allocation, provenance and quality. Repeated refreshes replace drafts by key. Past days with complete, unestimated data are frozen after the month ends. Incomplete and preliminary days can be filled from historical data. Keep Home Assistant storage in backups.

The retail field `price_vat_basis` is optional. No migration runs at startup. On confirmation, one entry update commits the active terms, a `contract_corrections` record with the previous snapshot, timestamp and prior revision numbers, and the new `cost_revisions` pointers. Only the active revision contributes to charts and totals. No original Store day is replaced by a correction.

A correction covers each elapsed local month from the selected date through the day before the next version, including partial months. An amount-only change to manual tax stops at year-end. Monthly inputs normally affect just that month. For last-known fees the engine compares the old and new selected fee, date and source at each later month boundary. A replacement halfway through a month leaves the earlier days affected. A new retail snapshot prevents further carry. Future days use the corrected schedule when they occur.

The engine can reuse raw Recorder price evidence for the same source and normalize it under the corrected VAT selection. It recomputes the weighted cost or monthly divisor from the active terms. An incompatible legacy sensor-basis integral can be replaced by validated net service evidence or Recorder. Missing compatible evidence leaves a gap. A change to the grid window, season or peak selection invalidates incompatible daily facts, even on the same effective date.

For a separate manual recalculation without changing a saved version, choose **Recalculate an archived month** and any date in that month. Select that period to calculate from retained data. Backdated new terms do not silently replace finalized costs.

## Calendar rollover and archive isolation

The existing tax tests cover 31 December 2026 and 1 January 2027. Standard rates remain 0.360 and 0.362 SEK/kWh before VAT. Regional rates remain 0.264 and 0.266. Manual terms expire at year end.

Archive recovery shares the counter consistency check with energy recovery. It consumes only legacy cost counters. It never uses estimated CE allocations or changes finalized revisions. Display calibration stores signed offsets separately and leaves the five independent price and cost sensors on their original inputs. See [calibration](../README.md#archive-recovery-and-meter-calibration).

## Manual energy adjustments in b4

The atomic HA Store `energy_insights.manual_energy.<entry_id>` holds append-only changes with stable ID, revision, source, UTC interval, local timestamps, method, input evidence, decimal quantity, quality, reason, optional comment and registration time. A new preview replaces the previous pending token. Restart invalidates tokens. Confirmation checks the user context, expiry and previous store image, then reads the saved result back. Only the latest active revision for the configured meter contributes. A different meter never inherits a correction.

Intervals are half-open. Cumulative decimal shares use elapsed UTC seconds, including short and long local days. The local date selects the contract, billing share and tax. Hour boundaries split transfer windows. For a spot agreement the preview requests price metadata and two bounded statistics series, five-minute and hourly, across the affected hours only. Spot previews spanning over 366 rounded days are refused. Saved price evidence is clipped to the correction interval. Missing evidence leaves the variable amount incomplete. Re-preview the same ID if more spot evidence is available. Monthly area contracts use the existing settlement facts. No recurring Recorder or Zigbee read was added.

The raw CE daily ledger and revision pointers remain unchanged. After the ordinary meter calculation, the projection prices extra variable usage on a copy, preserving original coverage, fixed charges and demand candidates. A second settlement of the original facts supplies the comparison for `correction_gross_sek`. Negative variable prices can reduce the gross total. An incompatible tariff basis or incomplete required inputs withhold a complete cost. CE applies the existing five-minute cutoff, so the latest part of a correction can appear later. The forecast continues to use completed days.

`measured_kwh` is unchanged. The report adds `manual_kwh` and `corrected_kwh` for affected days or periods. Billed energy follows the agreement. The two average-price sensors divide variable charges by corrected metered usage. Current instantaneous price is independent. Legacy totals and their original price denominators remain unchanged. The statistics entity exposes `manual_energy` with affected local days and `meter` with display and revision history. Neither attribute is recorded. Missing raw readings remain unknown. The chart chooses one energy value per month and retains separate CE and legacy cost sources.

## Meter boundaries in b5

The maintainer verified b4 on Raspberry Pi after restart with one active recovery, full energy and cost coverage and the expected corrected gross cost. Compare measured and corrected quantities at the same CE cutoff. The dashboard can include newer pulses. Never enter the recovery again to remove that timing difference. No private readings are stored in these examples.

Display calibration, Metering status and the offline continuity model never enter CE. Source identity, historical agreements, revisions, prices, demand peaks and the legacy cost path are unchanged. Before any future migration, validate a continuous counter against independent pulse increments and replay CE off-device on both sides of the boundary. Apply the existing manual ledger only once after normalizing measured intervals.

## Shadow comparison in b6

B5 runtime reported full energy and cost coverage and no CE errors. B6 compares raw and continuous changes at one common cutoff. It does not feed the shadow, display offset or warning bits into pricing. Leave existing meter IDs, agreements, historical revisions, tariff boundaries and the single manual correction intact. Compare measured quantities before applying manual estimates. Follow the [migration gates](METER_SYNC.md#b6) before considering any future CE source change.
