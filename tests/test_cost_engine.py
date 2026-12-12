"""Pure cost and interval regression tests, no Home Assistant dependencies."""

import json
import sys
import unittest
from dataclasses import replace
from datetime import date, timedelta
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
from ei_backend.cost_intervals import (
    Interval,
    preferred_intervals,
    price_factor,
    recorder_intervals,
)
from ei_backend.energy_tax import tax_rate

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
