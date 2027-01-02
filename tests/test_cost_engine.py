"""Pure cost and interval regression tests, no Home Assistant dependencies."""

import json
import sys
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import ModuleType
from zoneinfo import ZoneInfo

package = ModuleType("ei_backend")
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components/energy_insights")
]
sys.modules[package.__name__] = package

from ei_backend import contracts as c
from ei_backend import cost_engine as engine
from ei_backend import dashboard
from ei_backend.contract_changes import affected_months
from ei_backend.cost_intervals import (
    Interval,
    preferred_intervals,
    price_factor,
    recorder_intervals,
)
from ei_backend.energy_recovery import recover_energy
from ei_backend.energy_tax import tax_rate
from ei_backend.live_prices import LiveMonth, current_price

TZ = ZoneInfo("Europe/Stockholm")
DAY = date(2026, 12, 1)
START, END = engine.bounds(DAY, TZ)
NET = c.VatBasis.EXCLUDED
GROSS = c.VatBasis.INCLUDED
DIRECT = c.BillingAgreement(DAY, c.BillingMode.DIRECT)
RETAIL = c.RetailContract(
    DAY,
    price_model=c.PriceModel.FIXED,
    vat_basis=NET,
    fixed_price_sek_kwh=D(1),
    markup_sek_kwh=D("0.1"),
    monthly_fee_sek=D(31),
)
GRID = c.GridContract(
    DAY,
    vat_basis=GROSS,
    transfer_sek_kwh=D("0.25"),
    monthly_fee_sek=D("77.5"),
    demand_charge_applies=False,
)
STANDARD = c.TaxTerms(DAY, c.TaxMode.STANDARD)
BASE = c.ContractHistory(
    retail=(RETAIL,), grid=(GRID,), billing=(DIRECT,), tax=(STANDARD,)
)
SPOT = replace(
    RETAIL,
    price_model=c.PriceModel.SPOT,
    fixed_price_sek_kwh=None,
    price_entity="sensor.spot",
)
MONTHLY = replace(SPOT, price_model=c.PriceModel.MONTHLY_VARIABLE)


def dayrow(history=BASE, day=DAY, kwh=10, **kwargs):
    start, end = engine.bounds(day, TZ)
    return engine.calculate_day(
        history, day, TZ, [Interval(start, end, D(kwh))], {}, **kwargs
    )


def result(history=BASE, **kwargs):
    return engine.summarize([dayrow(history, **kwargs)])


class TaxTests(unittest.TestCase):
    def test_calendar_boundaries(self):
        for day, regular, reduced in [
            (date(2026, 1, 1), "0.360", "0.264"),
            (date(2026, 12, 31), "0.360", "0.264"),
            (date(2027, 1, 1), "0.362", "0.266"),
            (date(2027, 12, 31), "0.362", "0.266"),
        ]:
            for mode, value in [
                (c.TaxMode.STANDARD, regular),
                (c.TaxMode.REGIONAL, reduced),
            ]:
                terms = c.TaxTerms(date(2026, 1, 1), mode)
                self.assertEqual(tax_rate(day, terms), D(value))
        self.assertIsNone(tax_rate(date(2028, 1, 1), STANDARD))
        self.assertIsNone(tax_rate(DAY, None))
        self.assertIsNone(tax_rate(date(2026, 11, 30), STANDARD))

    def test_manual_and_tax_change(self):
        manual = c.TaxTerms(DAY, c.TaxMode.MANUAL, D(0))
        self.assertEqual(tax_rate(DAY, manual), 0)
        self.assertIsNone(tax_rate(date(2027, 1, 1), manual))
        data = BASE.append(replace(manual, effective_from=DAY + timedelta(days=1)))
        self.assertEqual(result(data)["energy_tax_sek"], 3.6)
        self.assertEqual(result(data, day=DAY + timedelta(days=1))["energy_tax_sek"], 0)
        with self.assertRaises(ValueError):
            replace(manual, tax_sek_kwh=D(-1))

    def test_year_rollover(self):
        rows = [dayrow(day=d) for d in (date(2026, 12, 31), date(2027, 1, 1))]
        summary = engine.summarize(rows)
        self.assertEqual(summary["energy_tax_sek"], 7.22)
        self.assertIn("tax_rate:standard:2027:0.362", summary["tariff_versions"])


class Costs(unittest.TestCase):
    def test_vat_and_averages(self):
        out = result()
        self.assertEqual(out["total_sek"], 24.5)
        self.assertEqual(out["retail_net_sek"], 12)
        self.assertEqual(out["grid_net_sek"], 4)
        self.assertEqual(out["vat_sek"], 4.9)
        self.assertEqual(out["average_sek_kwh"], 2.45)
        self.assertEqual(out["marginal_sek_kwh"], 2.075)
        self.assertEqual(out["status"], "calculated")
        gross = replace(
            RETAIL,
            vat_basis=GROSS,
            fixed_price_sek_kwh=D("1.25"),
            markup_sek_kwh=D("0.125"),
            monthly_fee_sek=D("38.75"),
        )
        self.assertEqual(result(replace(BASE, retail=(gross,))), out)

    def test_unknown_not_zero(self):
        for unknown in (
            replace(BASE, billing=()),
            replace(BASE, tax=()),
            replace(BASE, retail=(replace(RETAIL, vat_basis=None),)),
            replace(BASE, grid=(replace(GRID, demand_charge_applies=None),)),
            replace(BASE, grid=(replace(GRID, transfer_sek_kwh=None),)),
            c.ContractHistory(),
        ):
            out = result(unknown)
            self.assertIsNone(out["total_sek"])
            self.assertTrue(out["missing"])
            self.assertEqual(out["status"], "incomplete")
        out = result(kwh=0)
        self.assertEqual(out["total_sek"], 3.75)
        self.assertIsNone(out["average_sek_kwh"])
        self.assertIsNone(out["marginal_sek_kwh"])

    def test_submeter(self):
        tenant = c.BillingAgreement(
            DAY,
            c.BillingMode.SUBMETER,
            retail_fixed=c.FixedFeeAllocation(percent=D(50)),
            grid_fixed=c.FixedFeeAllocation(monthly_sek=D(31)),
            measured_energy_share_percent=D(25),
        )
        history = replace(BASE, billing=(tenant,))
        out = result(history, kwh=40)
        self.assertEqual(out["measured_kwh"], 40)
        self.assertEqual(out["billed_kwh"], 10)
        self.assertEqual(out["fixed_gross_sek"], 1.63)
        self.assertEqual(out["total_sek"], 22.38)
        self.assertIsNone(
            result(
                replace(
                    BASE, billing=(c.BillingAgreement(DAY, c.BillingMode.SUBMETER),)
                )
            )["total_sek"]
        )
        zero = c.FixedFeeAllocation(percent=D(0))
        no_charge = replace(
            tenant,
            retail_fixed=zero,
            grid_fixed=zero,
            measured_energy_share_percent=D(0),
        )
        self.assertEqual(result(replace(BASE, billing=(no_charge,)))["total_sek"], 0)

    def test_demand_requires_explicit_agreement(self):
        data = replace(BASE, grid=(replace(GRID, demand_charge_applies=True),))
        self.assertIsNone(result(data)["total_sek"])
        zero = c.FixedFeeAllocation(percent=D(0))
        tenant = c.BillingAgreement(
            DAY,
            c.BillingMode.SUBMETER,
            zero,
            zero,
            c.FixedFeeAllocation(monthly_sek=D(62)),
            D(100),
        )
        self.assertEqual(result(replace(data, billing=(tenant,)))["fixed_gross_sek"], 2)

    def test_monthly_preliminary_invoice_and_expiry(self):
        data = replace(BASE, retail=(MONTHLY,))
        self.assertIsNone(result(data)["total_sek"])
        data = data.append(c.MonthlyRate(DAY, D("0.50")))
        out = result(data)
        self.assertEqual(out["status"], "estimated")
        self.assertEqual(out["components_net_sek"]["supply"], 5)
        data = data.append(c.MonthlyRate(DAY, invoiced_sek_kwh=D(0)))
        self.assertEqual(data.monthly[0].preliminary_sek_kwh, D("0.50"))
        out = result(data)
        self.assertEqual(out["monthly_rate_status"], ["invoiced"])
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["components_net_sek"]["supply"], 0)
        self.assertIsNone(result(data, day=date(2027, 1, 1))["total_sek"])
        with self.assertRaises(c.DuplicateEffectiveDate):
            data.append(c.MonthlyRate(DAY, invoiced_sek_kwh=D(1)))

    def test_change_midmonth_and_projection(self):
        changed = BASE.append(
            replace(
                RETAIL,
                effective_from=date(2026, 12, 16),
                monthly_fee_sek=D(62),
                fixed_price_sek_kwh=D(2),
            )
        )
        self.assertEqual(engine.month_fees(changed, DAY), D("136.25"))
        rows = [dayrow(changed, day=DAY + timedelta(days=i)) for i in range(16)]
        out = engine.summarize(rows)
        self.assertEqual(out["components_net_sek"]["supply"], 170)
        self.assertEqual(out["components_net_sek"]["retail_fixed"], 17)
        part = engine.calculate_day(
            changed,
            date(2026, 12, 2),
            TZ,
            [Interval(END, END + 300, D(3))],
            {},
            until=END + 300,
        )
        partial = engine.summarize(
            [rows[0], part],
            full_month_fixed=engine.month_fees(changed, DAY),
            forecast_days=31,
        )
        self.assertEqual(partial["forecast_month_sek"], 779.5)
        self.assertEqual(partial["fixed_gross_sek"], 7.5)

    def test_leap_year_and_dst(self):
        for day, hours in [
            (date(2026, 3, 29), 23),
            (date(2026, 10, 25), 25),
            (date(2028, 2, 29), 24),
        ]:
            data = c.ContractHistory(
                retail=(replace(RETAIL, effective_from=day),),
                grid=(replace(GRID, effective_from=day),),
                billing=(replace(DIRECT, effective_from=day),),
                tax=(c.TaxTerms(day, c.TaxMode.MANUAL, D("0.1")),),
            )
            row = dayrow(data, day)
            self.assertEqual(row["seconds"], hours * 3600)
            self.assertEqual(engine.summarize([row])["coverage_percent"], 100)
            if day.month == 2:
                self.assertEqual(D(row["net"]["retail_fixed"]), D(31) / 29)

    def test_partial_coverage_and_duplicates(self):
        item = Interval(START, START + 900, D(1))
        row = engine.calculate_day(BASE, DAY, TZ, [item, item], {}, until=START + 1800)
        out = engine.summarize([row])
        self.assertEqual(out["energy_coverage_percent"], 50)
        self.assertEqual(out["measured_kwh"], 1)
        self.assertIsNone(out["total_sek"])
        self.assertIsNone(out["variable_gross_sek"])
        with self.assertRaises(ValueError):
            engine.summarize([row, row])
        with self.assertRaises(ValueError):
            engine.calculate_day(BASE, DAY, TZ, [item, replace(item, value=D(2))], {})

    def test_b1_migration(self):
        old = BASE.to_dict()
        del old["tax"], old["monthly"]
        old["schema_version"] = 1
        imported = c.ContractHistory.from_dict(old)
        self.assertEqual(imported.retail, BASE.retail)
        self.assertEqual(imported.tax, ())
        self.assertEqual(old["schema_version"], 1)
        saved = BASE.append(c.MonthlyRate(DAY, D("0.123456789123")))
        self.assertEqual(
            c.ContractHistory.from_dict(json.loads(json.dumps(saved.to_dict()))), saved
        )


class CumulativeGapTests(unittest.TestCase):
    def bridge(
        self, history=BASE, first=DAY, before=300, after=300, step=300, change=None
    ):
        boundary = engine.bounds(first, TZ)[1]
        left, right = boundary - before, boundary + after
        rows = [
            {"start": left - step, "sum": "1", "state": "101"},
            {"start": right - step, "sum": "1.21", "state": "101.21"},
        ]
        if change:
            change(rows)
        dates = [first, first + timedelta(days=1)]
        fine, hours = (rows, []) if step == 300 else ([], rows)
        items = [Interval(engine.bounds(first, TZ)[0], left, D("2.1"))]
        return recover_energy(history, dates, TZ, right, items, fine, hours)

    def test_midnight_preserves_total_and_marks_timing(self):
        items, notes = self.bridge(before=600)
        self.assertEqual([i.value for i in items], [D("2.1"), D(".14"), D(".07")])
        self.assertEqual([i.estimated for i in items], [False, True, True])
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[DAY][0]["verified_kwh"], "0.21")
        self.assertEqual(
            sum(D(n[0]["allocated_kwh"]) for n in notes.values()), D(".21")
        )

    def test_hourly_only_and_no_unbounded_interpolation(self):
        items, notes = self.bridge(before=3600, after=3600, step=3600)
        self.assertEqual(len(notes), 2)
        self.assertEqual(sum(i.value for i in items), D("2.31"))
        self.assertFalse(self.bridge(before=3600, after=7200, step=3600)[1])

    def test_reset_inconsistency_invalid_and_conflicting_rows(self):
        for change in (
            lambda r: r[1].update(last_reset=END),
            lambda r: r[1].update(state="0.21"),
            lambda r: r[1].update(sum="0.21"),
            lambda r: r[1].update(state="101.20"),
            lambda r: r[1].update(state=None),
            lambda r: r.append(dict(r[0], sum="1.01")),
            lambda r: r.append({"start": END - 300, "sum": 1.1, "state": 5}),
        ):
            items, notes = self.bridge(change=change)
            self.assertFalse(notes)
            self.assertEqual(len(items), 1)

    def test_verified_zero_and_missing_zero_are_distinct(self):
        items, notes = self.bridge(change=lambda r: r[1].update(sum=1, state=101))
        self.assertEqual(len(notes), 2)
        self.assertEqual([i.value for i in items[1:]], [0, 0])
        self.assertFalse(
            self.bridge(change=lambda r: r[1].update(sum=None, state=101))[1]
        )

    def test_midnight_change_and_month_boundaries_need_independent_totals(self):
        tomorrow = DAY + timedelta(days=1)
        for key, changed in (
            (
                "retail",
                replace(RETAIL, effective_from=tomorrow, fixed_price_sek_kwh=D(2)),
            ),
            (
                "billing",
                replace(DIRECT, effective_from=tomorrow, mode=c.BillingMode.SUBMETER),
            ),
            ("grid", replace(GRID, effective_from=tomorrow, transfer_sek_kwh=D(1))),
            ("tax", c.TaxTerms(tomorrow, c.TaxMode.REGIONAL)),
        ):
            history = replace(BASE, **{key: (*getattr(BASE, key), changed)})
            self.assertFalse(self.bridge(history)[1])
        self.assertFalse(self.bridge(first=date(2026, 12, 31))[1])
        self.assertFalse(self.bridge(first=date(2027, 1, 31))[1])

    def test_no_invented_spot_window_or_demand_profile(self):
        for history in (
            replace(BASE, retail=(SPOT,)),
            replace(BASE, grid=(replace(GRID, demand_charge_applies=True),)),
            replace(BASE, grid=(replace(GRID, window_transfer_sek_kwh=D(".20")),)),
        ):
            self.assertFalse(self.bridge(history)[1])

    def test_known_boundary_allows_recovery_within_one_month(self):
        start = engine.bounds(date(2027, 1, 1), TZ)[0]
        rows = [
            {"start": start - 300, "sum": 1, "state": 21},
            {"start": start + 300, "sum": 1.3, "state": 21.3},
        ]
        items, notes = recover_energy(
            BASE, [date(2027, 1, 1)], TZ, start + 600, [], rows, []
        )
        self.assertEqual(len(notes), 1)
        self.assertEqual(items[0].value, D(".3"))
        self.assertFalse(
            recover_energy(BASE, [date(2027, 1, 1)], TZ, start + 300, [], rows, [])[0]
        )


class IntervalTests(unittest.TestCase):
    def test_unit_conversion_and_resets(self):
        self.assertEqual(price_factor("öre/kWh"), D("0.01"))
        self.assertEqual(price_factor("SEK / MWh"), D("0.001"))
        self.assertIsNone(price_factor("EUR/kWh"))
        rows = [
            {"start": i * 300, "sum": value}
            for i, value in enumerate([20, 21, 0, 1, None, 4, 5])
        ]
        self.assertEqual(
            [x.start for x in recorder_intervals(rows, 300, energy=True)],
            [300, 900, 1800],
        )
        self.assertEqual(recorder_intervals([rows[0], rows[-1]], 300, energy=True), [])
        price = recorder_intervals(
            [{"start": 0, "state": -50}], 900, price_unit="öre/kWh"
        )[0]
        self.assertEqual(price.value, D("-0.5"))
        self.assertTrue(price.estimated)

    def test_resolution_fallback(self):
        fine = [Interval(i, i + 300, D(1)) for i in range(0, 3600, 300)]
        hourly = [Interval(0, 3600, D(12))]
        self.assertEqual(preferred_intervals(fine, hourly, 0, 3600), fine)
        self.assertEqual(preferred_intervals(fine[:-1], hourly, 0, 3600), hourly)
        self.assertEqual(preferred_intervals(fine, hourly, 0, 300), fine[:1])

    def test_negative_spot_discount_and_estimates(self):
        history = replace(BASE, retail=(replace(SPOT, markup_sek_kwh=D("-0.05")),))
        energy = [
            Interval(START, START + 900, D(3)),
            Interval(START + 900, START + 1800, D(1)),
        ]
        prices = [replace(energy[0], value=D(-2)), replace(energy[1], value=D(1))]

        def calculate(usage, rates):
            return engine.summarize(
                [
                    engine.calculate_day(
                        history,
                        DAY,
                        TZ,
                        usage,
                        {"sensor.spot": rates},
                        until=START + 1800,
                    )
                ]
            )

        exact = calculate(energy, prices)
        self.assertEqual(exact["status"], "calculated")
        self.assertEqual(exact["components_net_sek"]["supply"], -5)
        self.assertEqual(exact["components_net_sek"]["markup"], -0.2)
        approximate = calculate([Interval(START, START + 1800, D(4))], prices)
        self.assertEqual(approximate["status"], "estimated")
        self.assertEqual(approximate["components_net_sek"]["supply"], -2)
        missing = calculate(energy, prices[:1])
        self.assertEqual(missing["coverage_percent"], 50)
        self.assertIsNone(missing["total_sek"])
        self.assertIn("price_gap", missing["issues"])


class DashboardTests(unittest.TestCase):
    def test_signed_cent_reconciliation_for_both_vat_bases(self):
        for supply in ("-35.008", "-1.005", "-0.013", "0", "0.007", "1.005", "12.123"):
            row = dayrow()
            row["net"].update(
                supply=supply,
                markup="-0.125",
                grid_fixed="0.015",
                retail_fixed="0.015",
                tax="0.015",
                transfer="0.015",
            )
            data = engine.summarize([row])
            for basis, factor in (("net", D(1)), ("gross", D("1.25"))):
                view = data["breakdown"][basis]

                def money(key, view=view):
                    return D(str(view[key]))

                expected = sum(map(D, row["net"].values())) * factor
                self.assertEqual(
                    money("total"),
                    expected.quantize(D(".01"), rounding="ROUND_HALF_UP"),
                )
                amounts = {key: D(str(v)) for key, v in view["items"].items()}
                self.assertEqual(sum(amounts.values()), money("total"))
                self.assertEqual(money("fixed") + money("variable"), money("total"))
                self.assertEqual(
                    money("retail") + money("grid_with_tax"), money("total")
                )
                self.assertEqual(money("grid_with_tax"), money("grid") + amounts["tax"])
                self.assertEqual(amounts["demand"], 0)
                self.assertLess(amounts["markup"], 0)
            self.assertEqual(
                D(str(data["breakdown"]["net"]["total"])) + D(str(data["vat_sek"])),
                D(str(data["total_sek"])),
            )

    def test_partial_and_zero_billing(self):
        history = replace(BASE, grid=(replace(GRID, transfer_sek_kwh=None),))
        partial = result(history)
        for basis in ("gross", "net"):
            view = partial["breakdown"][basis]
            self.assertIsNone(view["total"])
            self.assertIsNone(view["grid_with_tax"])
            self.assertIsNone(view["items"]["transfer"])
            self.assertIsNotNone(view["retail"])
            zero = result(kwh=0)["breakdown"][basis]
            self.assertEqual(zero["variable"], 0)
            self.assertIsNone(zero["average"])
            self.assertIsNone(zero["marginal"])
        self.assertIsNone(partial["vat_sek"])
        self.assertEqual(result()["breakdown"]["net"]["marginal"], 1.66)

    def test_active_revision_only_and_full_local_month_across_dst(self):
        for start in [date(2027, 3, 1), date(2027, 10, 1)]:
            month = start.isoformat()[:7]
            records = {}
            for offset in range(31):
                day = start + timedelta(days=offset)
                records[f"{day}@0"] = dayrow(day=day)
                records[f"{day}@1"] = dayrow(day=day, kwh=1)

            def summary(rev, records=records, month=month):
                return dashboard.archived_months(
                    records, {month: rev}, TZ, "2027-12", month
                )[0]

            current = summary(1)
            self.assertEqual(current["status"], "calculated")
            self.assertEqual(current["coverage_percent"], 100)
            self.assertGreater(summary(0)["total"], current["total"])
            self.assertAlmostEqual(
                current["retail"] + current["grid"] + current["tax"], current["total"]
            )
            records[f"{start}@1"]["estimates"] = ["spot_interval"]
            self.assertEqual(summary(1)["status"], "estimated")
            records.pop(f"{start}@1")
            self.assertEqual(summary(1)["status"], "incomplete")
            self.assertLess(summary(1)["energy_coverage_percent"], 100)
            self.assertNotIn("total", summary(1))
            self.assertEqual(
                dashboard.archived_months(records, {}, TZ, month, month), []
            )

    def test_metadata_uses_selected_day(self):
        future = replace(
            RETAIL, effective_from=DAY + timedelta(days=14), provider="Next"
        )
        history = replace(BASE, retail=(RETAIL, future))
        self.assertIsNone(dashboard.contract_details(history, DAY)["retail_provider"])
        self.assertEqual(
            dashboard.contract_details(history, future.effective_from)[
                "retail_provider"
            ],
            "Next",
        )
        self.assertIsNone(dashboard.contract_details(history, DAY - timedelta(days=1)))


AUTO = replace(
    SPOT,
    price_model=c.PriceModel.MONTHLY_AVERAGE_SPOT,
    variable_mode=c.VariableMode.DATED,
    variable_sek_kwh=D("0.02"),
)
ZERO = c.FixedFeeAllocation(percent=D(0))
TENANT = c.BillingAgreement(DAY, c.BillingMode.SUBMETER, ZERO, ZERO, ZERO, D(100))
AUTO_HISTORY = replace(BASE, retail=(AUTO,), billing=(TENANT,))
PEAK = replace(
    GRID,
    demand_charge_applies=True,
    interval_minutes=60,
    peak_count=2,
    demand_sek_kw=D("38.75"),
    one_peak_per_day=True,
)


def profile(history, day=DAY, values=(1, 3), prices=(-2, 2), seconds=900):
    start = engine.bounds(day, TZ)[0]

    def series(data):
        return [
            Interval(start + i * seconds, start + (i + 1) * seconds, D(v))
            for i, v in enumerate(data)
        ]

    return engine.calculate_day(
        history,
        day,
        TZ,
        series(values),
        {SPOT.price_entity: series(prices)},
        until=start + seconds * len(values),
    )


class MonthlyPricingTests(unittest.TestCase):
    def test_area_versus_personal_and_future(self):
        for contract, expected in [(AUTO, 0), (SPOT, 4)]:
            row = profile(
                replace(AUTO_HISTORY, retail=(contract,)), prices=(-2, 2, 100)
            )
            out = engine.summarize([row])
            self.assertEqual(out["components_net_sek"]["supply"], expected)
            self.assertEqual(out["billed_kwh"], 4)
            self.assertEqual(out["fixed_gross_sek"], 0)
        out = engine.summarize([profile(AUTO_HISTORY)])
        self.assertEqual(out["status"], "estimated")
        self.assertEqual(out["components_net_sek"]["variable_cost"], 0.08)
        self.assertEqual(out["total_sek"], 3.4)

    def test_duration_not_average_of_daily_averages(self):
        first = profile(AUTO_HISTORY, values=[0] * 24, prices=[-1] * 24, seconds=3600)
        second = profile(
            AUTO_HISTORY, DAY.replace(day=2), values=[5] * 4, prices=[4] * 4
        )
        before = json.dumps(first)
        result = engine.summarize([second, first])
        self.assertEqual(
            result["monthly_average_net_sek_kwh"], {"2026-12:sensor.spot": -0.8}
        )
        self.assertEqual(result["components_net_sek"]["supply"], -16)
        self.assertEqual(json.dumps(first), before)

    def test_mixed_intervals_midmonth_model_change_and_allocation(self):
        later = DAY.replace(day=2)
        h = replace(
            AUTO_HISTORY,
            retail=(RETAIL, replace(AUTO, effective_from=later)),
            billing=(replace(TENANT, measured_energy_share_percent=D(50)),),
        )
        first = profile(h, values=[1] * 24, prices=[1] * 24, seconds=3600)
        start = engine.bounds(later, TZ)[0]
        second = engine.calculate_day(
            h,
            later,
            TZ,
            [Interval(start, start + 4500, D(10))],
            {
                SPOT.price_entity: [
                    Interval(start, start + 900, D(-1)),
                    Interval(start + 900, start + 4500, D(2)),
                ]
            },
            until=start + 4500,
        )
        out = engine.summarize([first, second])
        self.assertEqual(out["measured_kwh"], 34)
        self.assertEqual(out["billed_kwh"], 17)
        self.assertEqual(out["components_net_sek"]["supply"], 17.1)
        self.assertEqual(out["components_net_sek"]["variable_cost"], 0.1)
        self.assertEqual(
            out["monthly_average_net_sek_kwh"],
            {"2026-12:sensor.spot": round(103 / 101, 6)},
        )

    def test_dst_months_and_year_boundary(self):
        rows = []
        for first, count, hours in [
            (date(2027, 3, 1), 31, 743),
            (date(2027, 10, 1), 31, 745),
        ]:
            month = []
            for n in range(count):
                day = first + timedelta(days=n)
                start, end = engine.bounds(day, TZ)
                price = D(1) if end - start == 86400 else D(0)
                month.append(
                    engine.calculate_day(
                        AUTO_HISTORY,
                        day,
                        TZ,
                        [Interval(start, end, D(1))],
                        {SPOT.price_entity: [Interval(start, end, price)]},
                    )
                )
            self.assertEqual(sum(r["seconds"] for r in month), hours * 3600)
            rate = engine.summarize(month)["monthly_average_net_sek_kwh"]
            self.assertEqual(next(iter(rate.values())), round(720 / hours, 6))
            rows.extend(month)
        self.assertEqual(len(engine.summarize(rows)["monthly_average_net_sek_kwh"]), 2)
        out = engine.summarize(
            [
                profile(AUTO_HISTORY, prices=(1, 1)),
                profile(AUTO_HISTORY, date(2027, 1, 1), prices=(2, 2)),
            ]
        )
        self.assertEqual(out["components_net_sek"]["supply"], 12)

    def test_area_price_gaps_block_total_even_without_usage_in_gap(self):
        out = engine.summarize([profile(AUTO_HISTORY, values=(1, 0), prices=(1,))])
        self.assertEqual(out["status"], "incomplete")
        self.assertIn("price_gap", out["issues"])
        self.assertEqual(out["coverage_percent"], 50)
        self.assertIsNone(out["total_sek"])
        self.assertIsNone(
            engine.summarize([profile(AUTO_HISTORY, DAY.replace(day=2))])["total_sek"]
        )

    def test_optional_invoice_components_and_vat(self):
        gross = replace(
            AUTO,
            vat_basis=GROSS,
            variable_mode=c.VariableMode.MONTHLY,
            variable_sek_kwh=None,
        )
        h = replace(AUTO_HISTORY, retail=(gross,))
        self.assertIn("retail.variable_sek_kwh", result(h)["missing"])
        h = h.append(
            c.MonthlyRate(DAY, D("1.25"), preliminary_variable_sek_kwh=D("0.125"))
        )
        self.assertEqual(result(h)["status"], "estimated")
        h = h.append(c.MonthlyRate(DAY, invoiced_sek_kwh=D("-1.25")))
        self.assertEqual(result(h)["status"], "estimated")
        h = h.append(c.MonthlyRate(DAY, invoiced_variable_sek_kwh=D(0)))
        out = result(h)
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["variable_cost_sources"], ["invoiced"])
        self.assertEqual(out["components_net_sek"]["supply"], -10)
        self.assertEqual(out["components_net_sek"]["variable_cost"], 0)
        self.assertEqual(out["total_sek"], -4.5)
        self.assertEqual(out["vat_sek"], -0.90)
        with self.assertRaises(c.DuplicateEffectiveDate):
            h.append(c.MonthlyRate(DAY, invoiced_variable_sek_kwh=D(1)))

    def test_carried_fee_is_explicit_scoped_and_never_looks_forward(self):
        terms = replace(RETAIL, variable_mode=c.VariableMode.LATEST)
        jan = date(2027, 1, 1)
        h = replace(BASE, retail=(terms,)).append(
            c.MonthlyRate(DAY, invoiced_variable_sek_kwh=D(".1275"))
        )
        h = h.append(c.MonthlyRate(jan.replace(day=2), invoiced_variable_sek_kwh=D(8)))
        out = result(h, day=jan)
        self.assertEqual(out["variable_cost_sources"], ["carried_invoiced"])
        self.assertIn("variable_carried", out["estimates"])
        self.assertIn("variable_cost:2026-12-01", out["tariff_versions"])
        self.assertEqual(out["components_net_sek"]["variable_cost"], 1.28)
        self.assertIsNone(
            result(h.append(replace(terms, effective_from=jan)), day=jan)["total_sek"]
        )
        self.assertIsNone(
            result(
                replace(
                    h, retail=(replace(terms, variable_mode=c.VariableMode.MONTHLY),)
                ),
                day=jan,
            )["total_sek"]
        )

    def test_b5_ledger_and_optional_fields(self):
        old = dayrow()
        old["net"].pop("variable_cost")
        self.assertEqual(engine.summarize([old]), result())
        wire = BASE.to_dict()
        for key in ("annual_fee_sek", "variable_mode", "variable_sek_kwh"):
            wire["retail"][0].pop(key, None)
        self.assertEqual(c.ContractHistory.from_dict(wire), BASE)

    def test_annual_fees_leap_days_changes_and_allocation(self):
        for d, length in [(DAY, 365), (date(2028, 2, 29), 366)]:
            h = replace(
                BASE,
                retail=(
                    replace(RETAIL, monthly_fee_sek=None, annual_fee_sek=D(length)),
                ),
                grid=(
                    replace(
                        GRID, monthly_fee_sek=None, annual_fee_sek=D(length) * D("1.25")
                    ),
                ),
                billing=(
                    replace(
                        TENANT,
                        retail_fixed=c.FixedFeeAllocation(percent=D(50)),
                        grid_fixed=c.FixedFeeAllocation(percent=D(100)),
                    ),
                ),
            )
            self.assertEqual(result(h, day=d)["fixed_gross_sek"], 1.88)
            self.assertEqual(
                engine.month_fees(h, d), D("1.875") * (31 if d == DAY else 29)
            )
            changed = replace(
                h.retail[0],
                effective_from=d + timedelta(days=1),
                annual_fee_sek=D(length) * 2,
            )
            self.assertEqual(
                result(h.append(changed), day=changed.effective_from)[
                    "fixed_gross_sek"
                ],
                2.5,
            )
        with self.assertRaises(ValueError):
            replace(GRID, annual_fee_sek=D(0))


class PeakTests(unittest.TestCase):
    def test_top_distinct_days_and_daily_proration(self):
        h = replace(BASE, grid=(PEAK,))
        a = profile(h, values=[4, 5] + [0] * 22, seconds=3600)
        b = profile(h, DAY.replace(day=2), values=[1] * 24, seconds=3600)
        self.assertIn("demand_coverage", engine.summarize([a])["issues"])
        out = engine.summarize([a, b])
        self.assertEqual(out["components_net_sek"]["demand"], 6)
        self.assertIn("demand_pending", out["estimates"])
        self.assertIsNone(engine.month_fees(h, DAY))
        h = replace(BASE, grid=(replace(PEAK, one_peak_per_day=False),))
        out = engine.summarize([profile(h, values=[4, 5] + [0] * 22, seconds=3600)])
        self.assertEqual(out["components_net_sek"]["demand"], 4.5)

    def test_demand_whole_month_and_change(self):
        grid = replace(PEAK, peak_count=1)
        h = replace(
            BASE,
            grid=(
                grid,
                replace(
                    grid, effective_from=DAY.replace(day=16), demand_sek_kw=D("77.5")
                ),
            ),
        )
        out = engine.summarize(
            [
                profile(h, DAY.replace(day=i), values=[2] * 24, seconds=3600)
                for i in range(1, 32)
            ]
        )
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["components_net_sek"]["demand"], 94)
        self.assertEqual(len(out["demand_kw"]), 2)

    def test_clock_window_weekends_seasons_and_exceptions(self):
        grid = replace(
            GRID,
            window_transfer_sek_kwh=D("1.25"),
            window_start=22,
            window_end=2,
            weekdays_only=True,
            active_months="11,12,1",
            excluded_dates="2026-12-02",
        )
        h = replace(BASE, grid=(grid,))
        for day, amount in [
            (DAY, 8),
            (DAY.replace(day=2), 4.8),
            (DAY.replace(day=5), 4.8),
            (date(2027, 3, 1), 4.8),
        ]:
            row = profile(h, day, values=[1] * 24, seconds=3600)
            self.assertEqual(
                engine.summarize([row])["components_net_sek"]["transfer"], amount
            )
        self.assertIn("transfer_interval", result(h)["issues"])

    def test_submeter_never_sets_site_peaks(self):
        tenant = replace(TENANT, demand_fixed=c.FixedFeeAllocation(percent=D(20)))
        h = replace(BASE, grid=(PEAK,), billing=(tenant,))
        self.assertIsNone(result(h)["total_sek"])
        self.assertEqual(result(h)["demand_kw"], {})
        h = h.append(c.MonthlyRate(DAY, site_demand_gross_sek=D("387.5")))
        self.assertEqual(result(h)["components_net_sek"]["demand"], 2)
        self.assertEqual(result(h, kwh=500)["components_net_sek"]["demand"], 2)
        self.assertEqual(result(replace(h, billing=(TENANT,)))["fixed_gross_sek"], 0)
        self.assertIsNone(result(h, day=date(2027, 1, 1))["total_sek"])

    def test_no_invented_quarter_peaks(self):
        grid = replace(PEAK, interval_minutes=15, peak_count=1)
        h = replace(BASE, grid=(grid,))
        out = engine.summarize([profile(h, values=[1], seconds=3600)])
        self.assertIsNone(out["total_sek"])
        self.assertIn("demand_interval", out["issues"])
        out = engine.summarize([profile(h, values=[1, 2], seconds=900)])
        self.assertEqual(out["components_net_sek"]["demand"], 8)
        out = engine.summarize([profile(h, values=[1, 2], seconds=300)])
        self.assertIsNone(out["total_sek"])

    def test_dst_repeated_hour_is_two_real_intervals(self):
        day = date(2027, 10, 31)
        grid = replace(PEAK, one_peak_per_day=False, window_start=2, window_end=3)
        h = replace(BASE, grid=(grid,))
        rows = [
            profile(h, day.replace(day=i), values=[0] * 24, seconds=3600)
            for i in range(1, 31)
        ]
        rows.append(profile(h, day, values=[0, 0, 3, 7] + [0] * 21, seconds=3600))
        out = engine.summarize(rows)
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["demand_kw"], {"2027-10:2026-12-01": 5})
        self.assertEqual(out["components_net_sek"]["demand"], 155)

    def test_invalid_tariffs_and_annual_monthly_exclusion(self):
        for fields in (
            {"peak_count": 0},
            {"interval_minutes": 20},
            {"window_end": 25},
            {"window_start": 2, "window_end": 2},
            {"active_months": "1,13"},
            {"excluded_dates": "2027-02-29"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(PEAK, **fields)
        with self.assertRaises(ValueError):
            replace(RETAIL, annual_fee_sek=D(365))


class SensorBasisTests(unittest.TestCase):
    def test_separate_contract_and_sensor_basis_for_both_models(self):
        for model in (c.PriceModel.SPOT, c.PriceModel.MONTHLY_AVERAGE_SPOT):
            for contract_basis in (NET, GROSS):
                for sensor_basis in (NET, GROSS):
                    with self.subTest(
                        model=model, contract=contract_basis, sensor=sensor_basis
                    ):
                        f = D("1.25") if contract_basis == GROSS else D(1)
                        p = D("1.25") if sensor_basis == GROSS else D(1)
                        retail = replace(
                            AUTO,
                            price_model=model,
                            vat_basis=contract_basis,
                            price_vat_basis=sensor_basis,
                            markup_sek_kwh=D(".10") * f,
                            variable_sek_kwh=D(".05") * f,
                            monthly_fee_sek=D(31) * f,
                        )
                        history = replace(BASE, retail=(retail,))
                        out = engine.summarize([profile(history, prices=(-p, 3 * p))])
                        items = out["components_net_sek"]
                        supply = 8 if model == c.PriceModel.SPOT else 4
                        self.assertEqual(items["supply"], supply)
                        self.assertEqual(
                            (
                                items["markup"],
                                items["variable_cost"],
                                items["retail_fixed"],
                            ),
                            (0.40, 0.20, 1),
                        )
                        # Net fees: .40 markup + .20 variable + 1 subscription
                        # + .80 transfer + 2 grid subscription + 1.44 tax.
                        self.assertEqual(out["total_sek"], supply * 1.25 + 7.30)
                        self.assertEqual(out["vat_sek"], supply * 0.25 + 1.46)
                        self.assertIn(
                            f"price_vat_basis:{sensor_basis}", out["tariff_versions"]
                        )
                        details = dashboard.contract_details(history, DAY)
                        self.assertEqual(details["price_vat_basis"], sensor_basis)
                        self.assertEqual(details["vat_basis"], contract_basis)
                        self.assertFalse(details["price_vat_inherited"])

    def test_manual_monthly_inputs_only_follow_contract(self):
        for model in (c.PriceModel.MONTHLY_AVERAGE_SPOT, c.PriceModel.MONTHLY_VARIABLE):
            for basis, other, rate in [(GROSS, NET, D("1.25")), (NET, GROSS, D(1))]:
                retail = replace(
                    AUTO, price_model=model, vat_basis=basis, price_vat_basis=other
                )
                history = replace(BASE, retail=(retail,)).append(
                    c.MonthlyRate(
                        DAY,
                        preliminary_sek_kwh=rate,
                        preliminary_variable_sek_kwh=rate / 10,
                    )
                )
                out = result(history)
                self.assertEqual(out["components_net_sek"]["supply"], 10)
                self.assertEqual(out["components_net_sek"]["variable_cost"], 1)
                self.assertEqual(out["status"], "estimated")
                out = result(
                    history.append(
                        c.MonthlyRate(
                            DAY,
                            invoiced_sek_kwh=-rate,
                            invoiced_variable_sek_kwh=rate / 5,
                        )
                    )
                )
                self.assertEqual(out["components_net_sek"]["supply"], -10)
                self.assertEqual(out["components_net_sek"]["variable_cost"], 2)
                self.assertEqual(out["status"], "calculated")

    def test_b6_inherits_without_guessing_from_entity_or_provider(self):
        for base in (SPOT, AUTO):
            for basis in (NET, GROSS):
                retail = replace(base, vat_basis=basis, provider="Example incl VAT")
                wire = replace(BASE, retail=(retail,)).to_dict()
                wire["retail"][0].pop("price_vat_basis")
                history = c.ContractHistory.from_dict(wire)
                self.assertTrue(
                    dashboard.contract_details(history, DAY)["price_vat_inherited"]
                )
                explicit = replace(
                    history, retail=(replace(retail, price_vat_basis=basis),)
                )
                self.assertEqual(
                    engine.summarize([profile(history, prices=(1, 2))]),
                    engine.summarize([profile(explicit, prices=(1, 2))]),
                )
            unknown = replace(BASE, retail=(replace(base, vat_basis=None),))
            out = engine.summarize([profile(unknown)])
            self.assertIn("retail.price_vat_basis", out["missing"])
            self.assertIsNone(out["total_sek"])

    def test_missing_source_then_tenant_completion_with_carried_fee(self):
        previous = DAY - timedelta(days=20)
        contract = replace(
            AUTO,
            effective_from=previous,
            price_entity=None,
            variable_mode=c.VariableMode.LATEST,
            variable_sek_kwh=None,
        )
        before = replace(AUTO_HISTORY, retail=(contract,)).append(
            c.MonthlyRate(previous, invoiced_variable_sek_kwh=D("0.075"))
        )
        self.assertEqual(result(before)["missing"], ["retail.price_entity"])
        after = before.correct(
            "retail",
            previous,
            replace(contract, price_entity=SPOT.price_entity, price_vat_basis=GROSS),
        )
        out = engine.summarize([profile(after, prices=("1.25", "2.50"))])
        self.assertEqual(out["status"], "estimated")
        self.assertEqual(out["missing"], [])
        self.assertEqual(out["billed_kwh"], out["measured_kwh"])
        self.assertEqual(out["components_net_sek"]["supply"], 6)
        self.assertEqual(out["components_net_sek"]["variable_cost"], 0.3)
        self.assertEqual(out["fixed_gross_sek"], 0)
        self.assertIn("variable_carried", out["estimates"])
        self.assertEqual(out["variable_cost_sources"], ["carried_invoiced"])
        self.assertIsNone(before.retail[0].price_entity)

    def test_raw_recorder_evidence_repriced_after_purge(self):
        for contract in (AUTO, SPOT):
            h = replace(BASE, retail=(contract,))
            saved = profile(h, values=[1] * 24, prices=["1.25"] * 24, seconds=3600)
            self.assertEqual(
                engine.summarize([saved])["components_net_sek"]["supply"], 30
            )
            revised = h.correct("retail", DAY, replace(contract, price_vat_basis=GROSS))
            row = engine.calculate_day(revised, DAY, TZ, [], {}, saved=saved)
            self.assertEqual(
                engine.summarize([row])["components_net_sek"]["supply"], 24
            )
            changed = h.correct(
                "retail", DAY, replace(contract, price_entity="sensor.different")
            )
            out = engine.summarize(
                [engine.calculate_day(changed, DAY, TZ, [], {}, saved=saved)]
            )
            self.assertIn("price_gap", out["issues"])
            self.assertIsNone(out["total_sek"])

    def test_same_date_grid_correction_cannot_reuse_wrong_peak_window(self):
        grid = replace(
            PEAK,
            peak_count=1,
            window_start=7,
            window_end=9,
            window_transfer_sek_kwh=D(1),
        )
        history = replace(BASE, grid=(grid,))
        saved = profile(history, values=[1] * 24, seconds=3600)
        updated = history.correct("grid", DAY, replace(grid, window_end=11))
        out = engine.summarize(
            [engine.calculate_day(updated, DAY, TZ, [], {}, saved=saved)]
        )
        self.assertIn("demand_interval", out["issues"])
        self.assertIn("transfer_interval", out["issues"])
        self.assertIsNone(out["total_sek"])

    def test_correction_requires_matching_date_and_kind(self):
        for key, day, record in [
            ("retail", DAY, GRID),
            ("billing", DAY.replace(day=2), DIRECT),
            (
                "tax",
                DAY.replace(day=2),
                replace(STANDARD, effective_from=DAY.replace(day=2)),
            ),
        ]:
            with self.assertRaises(ValueError):
                BASE.correct(key, day, record)


class CorrectionPeriodsTests(unittest.TestCase):
    def test_schedule_boundary_dates(self):
        for end, expected in [
            (date(2027, 2, 1), ["2026-12", "2027-01"]),
            (date(2027, 2, 2), ["2026-12", "2027-01", "2027-02"]),
        ]:
            for name in ("retail", "grid", "billing", "tax"):
                row = getattr(BASE, name)[0]
                h = BASE.append(replace(row, effective_from=end))
                self.assertEqual(
                    affected_months(BASE, h, name, DAY, date(2027, 5, 1)), expected
                )
        self.assertEqual(
            affected_months(BASE, BASE, "retail", DAY, DAY - timedelta(days=1)), []
        )

    def test_carries_through_other_components_and_stops_at_next_fee(self):
        base = replace(RETAIL, variable_mode=c.VariableMode.LATEST)
        jan = date(2027, 1, 1)
        old = c.MonthlyRate(DAY, invoiced_variable_sek_kwh=D(".08"))
        before = replace(
            BASE,
            retail=(base,),
            monthly=(old, c.MonthlyRate(jan, invoiced_sek_kwh=D(1))),
        )
        through = date(2027, 3, 14)
        for day, months in [
            (1, ["2026-12", "2027-01"]),
            (2, ["2026-12", "2027-01", "2027-02"]),
        ]:
            h = before.append(
                c.MonthlyRate(date(2027, 2, day), preliminary_variable_sek_kwh=D(0))
            )
            after = h.correct(
                "monthly", DAY, replace(old, invoiced_variable_sek_kwh=D(0))
            )
            self.assertEqual(affected_months(h, after, "monthly", DAY, through), months)
        for later in (
            replace(base, effective_from=jan),
            replace(base, effective_from=jan, variable_mode=c.VariableMode.MONTHLY),
        ):
            h = before.append(later)
            after = h.correct(
                "monthly", DAY, replace(old, invoiced_variable_sek_kwh=D(".5"))
            )
            self.assertEqual(
                affected_months(h, after, "monthly", DAY, through), ["2026-12"]
            )

    def test_energy_invoice_change_does_not_invalidate_carried_fee(self):
        old = c.MonthlyRate(DAY, invoiced_variable_sek_kwh=D(".05"))
        before = replace(
            BASE,
            retail=(replace(RETAIL, variable_mode=c.VariableMode.LATEST),),
            monthly=(old,),
        )
        after = before.correct("monthly", DAY, replace(old, invoiced_sek_kwh=D(2)))
        self.assertEqual(
            affected_months(before, after, "monthly", DAY, date(2027, 3, 1)),
            ["2026-12"],
        )


class LiveRateTests(unittest.TestCase):
    now = datetime(2026, 12, 1, 10, tzinfo=TZ)

    def settle(self, history, *days):
        end = (
            engine.bounds(date.fromisoformat(days[-1]["day"]), TZ)[0]
            + days[-1]["seconds"]
        )
        return LiveMonth.from_days(history, list(days), self.now, end)

    def test_submeter_and_dated_changes_use_measured_kwh_once(self):
        second = DAY + timedelta(days=1)
        half = replace(TENANT, measured_energy_share_percent=D(50))
        change = replace(RETAIL, effective_from=second, fixed_price_sek_kwh=D(2))
        h = replace(
            BASE,
            billing=(half, replace(TENANT, effective_from=second)),
            retail=(RETAIL, change),
        )
        month = self.settle(h, dayrow(h, kwh=2), dayrow(h, second, kwh=6))
        # 2 measured kWh at half share and 6 at full share.
        net = (D("1.66") + 6 * D("2.66")) / 8
        self.assertEqual(month.reading("monthly_net_price").value, net)
        self.assertEqual(month.reading("monthly_gross_price").value, net * D("1.25"))
        self.assertEqual(month.report["billed_kwh"], 7)
        self.assertEqual(current_price(h, self.now, month, None).value, D("1.0375"))
        self.assertEqual(
            current_price(h, self.now.replace(day=2), month, None).value, D("3.325")
        )

    def test_fixed_fees_and_demand_do_not_enter_prices(self):
        h = replace(BASE, grid=(PEAK,))
        a = profile(h, values=[4, 5] + [0] * 22, seconds=3600)
        b = profile(h, DAY.replace(day=2), values=[1] * 24, seconds=3600)
        month = self.settle(h, a, b)
        self.assertGreater(month.report["fixed_gross_sek"], 0)
        self.assertGreater(month.report["components_net_sek"]["demand"], 0)
        self.assertEqual(month.reading("monthly_cost").value, month.report["total_sek"])
        self.assertIsNone(month.reading("monthly_forecast").value)
        for key in ("current", "monthly_gross_price"):
            quote = (
                current_price(h, self.now, month, None)
                if key == "current"
                else month.reading(key)
            )
            self.assertEqual(quote.value, D("2.075"))
        # Missing subscriptions block the total but leave a known tariff usable.
        h = replace(BASE, retail=(replace(RETAIL, monthly_fee_sek=None),))
        month = self.settle(h, dayrow(h))
        self.assertIsNone(month.reading("monthly_cost").value)
        self.assertEqual(month.reading("monthly_gross_price").value, D("2.075"))

    def test_current_and_monthly_window_tariff(self):
        grid = replace(
            GRID,
            window_transfer_sek_kwh=D("1.25"),
            window_start=22,
            window_end=2,
            weekdays_only=True,
            active_months="12",
            excluded_dates="2026-12-03",
        )
        h = replace(BASE, grid=(grid,))
        row = profile(h, values=[1] * 24, seconds=3600)
        month = self.settle(h, row)
        self.assertEqual(month.reading("monthly_net_price").value, D("1.793333"))
        for day, hour, expected in [
            (1, 22, "3.075"),
            (2, 1, "3.075"),
            (2, 2, "2.075"),
            (3, 1, "2.075"),
            (5, 22, "2.075"),
        ]:
            price = current_price(h, self.now.replace(day=day, hour=hour), month, None)
            self.assertEqual(price.value, D(expected))
        broken = replace(h, grid=(replace(grid, window_end=None),))
        self.assertIsNone(current_price(broken, self.now, month, None).value)
        self.assertIsNone(
            self.settle(broken, dayrow(broken)).reading("monthly_net_price").value
        )

    def test_monthly_invoice_revalues_prior_usage_and_handles_negative_vat(self):
        h = replace(
            BASE,
            retail=(
                replace(
                    MONTHLY,
                    vat_basis=GROSS,
                    markup_sek_kwh=D(".125"),
                    variable_sek_kwh=D(".05"),
                ),
            ),
        )
        self.assertIsNone(current_price(h, self.now, None, None).value)
        preliminary = h.append(c.MonthlyRate(DAY, preliminary_sek_kwh=D("1.25")))
        invoiced = preliminary.append(c.MonthlyRate(DAY, invoiced_sek_kwh=D("-1.25")))
        for history, expected, status in [
            (preliminary, "2.125", "estimated"),
            (invoiced, "-0.375", "calculated"),
        ]:
            month = self.settle(history, dayrow(history, kwh=8))
            now = current_price(history, self.now, month, None)
            self.assertEqual(now.value, D(expected))
            self.assertEqual(now.attributes["status"], status)
            self.assertEqual(month.reading("monthly_gross_price").value, D(expected))
            self.assertEqual(
                month.reading("monthly_net_price").value, D(expected) / D("1.25")
            )

    def test_automatic_price_revalues_the_whole_month_and_survives_energy_gap(self):
        a = profile(AUTO_HISTORY, values=[10] * 24, prices=[1] * 24, seconds=3600)
        b = profile(
            AUTO_HISTORY,
            DAY.replace(day=2),
            values=[1] * 24,
            prices=[3] * 24,
            seconds=3600,
        )
        first = self.settle(AUTO_HISTORY, a)
        second = self.settle(AUTO_HISTORY, a, b)
        self.assertEqual(first.reading("monthly_net_price").value, D("1.68"))
        self.assertEqual(second.reading("monthly_net_price").value, D("2.68"))
        self.assertEqual(
            current_price(AUTO_HISTORY, self.now, second, None).value, D("3.35")
        )
        self.assertIsNone(a["net"]["supply"])
        partial = engine.calculate_day(
            AUTO_HISTORY, DAY, TZ, [], {SPOT.price_entity: [Interval(START, END, D(1))]}
        )
        month = self.settle(AUTO_HISTORY, partial)
        self.assertIsNone(month.reading("monthly_net_price").value)
        self.assertEqual(
            current_price(AUTO_HISTORY, self.now, month, None).value, D("2.10")
        )
        self.assertIsNone(current_price(AUTO_HISTORY, self.now, None, None).value)

    def test_no_data_is_not_zero_and_zero_is_not_missing(self):
        self.assertIsNone(
            current_price(c.ContractHistory(), self.now, None, None).value
        )
        month = self.settle(BASE, dayrow(BASE, kwh=0))
        self.assertIsNone(month.reading("monthly_gross_price").value)
        self.assertEqual(current_price(BASE, self.now, month, None).value, D("2.075"))
        for share, expected in ((D(0), D(0)), (None, None)):
            h = replace(
                BASE, billing=(replace(TENANT, measured_energy_share_percent=share),)
            )
            result = self.settle(h, dayrow(h))
            self.assertEqual(current_price(h, self.now, result, None).value, expected)
            self.assertEqual(result.reading("monthly_net_price").value, expected)
        h = replace(BASE, retail=(replace(RETAIL, markup_sek_kwh=None),))
        self.assertIsNone(current_price(h, self.now, None, None).value)
        self.assertIsNone(self.settle(h, dayrow(h)).reading("monthly_net_price").value)

    def test_spot_uses_consumption_weights_and_temporal_tax(self):
        h = replace(BASE, retail=(SPOT,))
        month = self.settle(h, profile(h))
        self.assertEqual(month.reading("monthly_gross_price").value, D("2.075"))
        self.assertIsNone(current_price(h, self.now, month, None).value)
        self.assertEqual(
            current_price(BASE, self.now.replace(year=2027, month=1), None, None).value,
            D("2.0775"),
        )


class ManualEnergyTests(unittest.TestCase):
    def event(self, a=START, b=END, value="2"):
        return dict(start=a, end=b, kwh=value, timezone=str(TZ))

    def test_calendar_splits_and_dst(self):
        from ei_backend.manual_energy import daily, instant, amount

        for day, hours in [(date(2027, 3, 28), 23), (date(2027, 10, 31), 25)]:
            a, b = engine.bounds(day, TZ)
            self.assertEqual(b - a, hours * 3600)
            events = [self.event(a, b, str(hours))]
            self.assertEqual(amount(events, a, a + 3600), 1)
            self.assertEqual(daily(events, TZ)[day.isoformat()], hours)
            with self.assertRaises(ValueError):
                instant(day.isoformat() + " 02:15", TZ)
        self.assertEqual(
            instant("2027-10-31T02:15:00+01:00", TZ)
            - instant("2027-10-31T02:15:00+02:00", TZ),
            3600,
        )

    def test_midnight_tax_and_retail_change(self):
        from ei_backend.manual_energy import daily, corrected_day

        jan = date(2027, 1, 1)
        boundary = engine.bounds(jan, TZ)[0]
        events = [self.event(boundary - 3600, boundary + 3600)]
        self.assertEqual(daily(events, TZ), {"2026-12-31": 1, "2027-01-01": 1})
        history = BASE.append(
            replace(RETAIL, effective_from=jan, fixed_price_sek_kwh=D(2))
        )
        raw = [dayrow(history, day=d) for d in (date(2026, 12, 31), jan)]
        rows = [corrected_day(row, events, history, TZ) for row in raw]
        report = engine.summarize(rows)
        self.assertEqual(report["status"], "estimated")
        self.assertEqual(report["corrected_kwh"], 22)
        self.assertEqual(report["measured_kwh"], 20)
        self.assertEqual(report["correction_gross_sek"], 5.4)
        self.assertEqual(
            report["fixed_gross_sek"], engine.summarize(raw)["fixed_gross_sek"]
        )
        self.assertEqual(
            engine.summarize(rows, full_month_fixed=D(0), forecast_days=31)[
                "forecast_completed_days"
            ],
            2,
        )

    def test_negative_spot_missing_price_and_no_peak(self):
        from ei_backend.manual_energy import corrected_day

        history = replace(BASE, retail=(SPOT,))
        row = profile(history, prices=(-2, -2))
        e = self.event(START + 10, START + 600)
        self.assertEqual(
            engine.summarize([corrected_day(row, [e], history, TZ)])["status"],
            "incomplete",
        )
        e["prices"] = {SPOT.price_entity: [[START, START + 900, "-2"]]}
        report = engine.summarize([corrected_day(row, [e], history, TZ)])
        self.assertEqual(report["correction_gross_sek"], -3.35)
        history = replace(BASE, grid=(replace(PEAK, peak_count=1),))
        raw = profile(history, seconds=3600)
        adjusted = corrected_day(
            raw, [self.event(START, START + 3600, "100")], history, TZ
        )
        self.assertEqual(raw["grid_facts"], adjusted["grid_facts"])
        self.assertEqual(
            engine.summarize([raw])["demand_kw"],
            engine.summarize([adjusted])["demand_kw"],
        )

    def test_offset_requires_explicit_confirmation(self):
        from ei_backend.manual_energy import proposal, active

        history = [
            dict(source="m", reference_kwh="10", offset_kwh=v) for v in ("-1.1", "0.9")
        ]
        args = (
            [],
            history,
            "m",
            TZ,
            datetime.fromtimestamp(END, TZ),
            datetime.fromtimestamp(START, TZ),
            "test",
        )
        data = dict(
            start="2026-12-01 01:00",
            end="2026-12-01 05:00",
            reason="pulse",
            offset_pair=2,
        )
        with self.assertRaises(ValueError):
            proposal(data, *args)
        event = proposal(dict(data, confirm_offset=True), *args)
        self.assertEqual(D(event["kwh"]), 2)
        self.assertEqual(active([event, event], "m"), [event])
        with self.assertRaises(ValueError):
            proposal(
                dict(
                    data,
                    confirm_offset=True,
                    start="2026-12-01 08:00",
                    end="2026-12-01 09:00",
                ),
                [event],
                *args[1:],
            )
        history[-1]["reference_kwh"] = None
        with self.assertRaises(ValueError):
            proposal(dict(data, confirm_offset=True), *args)

    def test_partial_hour_transfer_window_and_tenant_share(self):
        from ei_backend.manual_energy import corrected_day

        grid = replace(
            GRID, window_transfer_sek_kwh=D("1.25"), window_start=1, window_end=2
        )
        billing = replace(TENANT, measured_energy_share_percent=D(50))
        history = replace(BASE, grid=(grid,), billing=(billing,))
        row = profile(history, values=[0] * 3, seconds=3600)
        event = self.event(START + 1800, START + 5400, "2")
        report = engine.summarize([corrected_day(row, [event], history, TZ)])
        self.assertEqual(report["components_net_sek"]["transfer"], 0.6)
        self.assertEqual(report["billed_kwh"], 1)
        self.assertEqual(report["corrected_kwh"], 2)
        self.assertEqual(report["measured_kwh"], 0)


class MeterContinuityTests(unittest.TestCase):
    def setUp(self):
        from ei_backend import meter_sync

        self.model = meter_sync
        self.now = datetime(
            2026, 12, 31, 23, 59, 57, tzinfo=ZoneInfo("Europe/Stockholm")
        )

    def step(self, seconds):
        stamp = self.now + timedelta(seconds=seconds)
        return stamp, stamp

    def intent(self, target):
        m = self.model
        self.proposal = m.preview("user", 100, target, *self.step(0), uncached=True)
        return m.confirm(
            [], self.proposal, "user", 100, *self.step(1), admin=True, uncached=True
        )

    def test_signed_jumps_across_month_boundary(self):
        m = self.model
        for target in (93, 107):
            journal = self.intent(target)
            op = self.proposal["id"]
            self.assertEqual(journal[0]["month"], "2026-12")
            journal = m.observe(
                journal, op, target, *self.step(2), uncached=True, independent=True
            )
            with self.assertRaises(ValueError):
                m.continuous(target, journal)
            journal = m.observe(
                json.loads(json.dumps(journal)),
                op,
                target + 1,
                *self.step(4),
                uncached=True,
                independent=True,
                expected_increment=1,
            )
            self.assertEqual(m.continuous(target + 1, journal), 101)
            self.assertEqual(
                m.continuous(target + 2, journal) - 100 + D("0.75"), D("2.75")
            )
            with self.assertRaises(ValueError):
                m.observe(
                    journal,
                    op,
                    target + 2,
                    *self.step(5),
                    uncached=True,
                    independent=True,
                    expected_increment=1,
                )

    def test_timeout_restart_and_duplicate_confirmation(self):
        m = self.model
        pending = json.loads(json.dumps(self.intent(110)))
        with self.assertRaises(ValueError):
            m.continuous(110, pending)
        for previous, user, admin, raw, delay in (
            (pending, "user", True, 100, 2),
            ([], "other", True, 100, 2),
            ([], "user", False, 100, 2),
            ([], "user", True, 101, 2),
            ([], "user", True, 100, 130),
        ):
            with self.assertRaises(ValueError):
                m.confirm(
                    previous,
                    self.proposal,
                    user,
                    raw,
                    *self.step(delay),
                    admin=admin,
                    uncached=True,
                )

    def test_cached_or_wrong_readback_never_accepted(self):
        pending = self.intent(110)
        for raw, fresh, independent in (
            (110, False, True),
            (110, True, False),
            (109, True, True),
        ):
            with self.assertRaises(ValueError):
                self.model.observe(
                    pending,
                    self.proposal["id"],
                    raw,
                    *self.step(2),
                    uncached=fresh,
                    independent=independent,
                )
