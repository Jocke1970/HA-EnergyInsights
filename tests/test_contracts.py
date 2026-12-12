"""Contract model tests without importing Home Assistant."""

import importlib.util
import json
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

path = (
    Path(__file__).resolve().parents[1]
    / "custom_components/energy_insights/contracts.py"
)
spec = importlib.util.spec_from_file_location("ei_contracts", path)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class ContractTests(unittest.TestCase):
    def test_unknown_and_zero(self):
        self.assertIsNone(m.FixedFeeAllocation().percent)
        self.assertEqual(m.FixedFeeAllocation(percent=Decimal(0)).percent, 0)

    def test_invalid_allocation(self):
        for value in ("-1", "101", "NaN", "Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.FixedFeeAllocation(percent=Decimal(value))
        with self.assertRaises(ValueError):
            m.FixedFeeAllocation(Decimal(50), Decimal(10))

    def test_date_selection(self):
        first = m.RetailContract(date(2026, 12, 1))
        second = m.RetailContract(date(2027, 1, 1))
        self.assertIsNone(m.active_on((second, first), date(2026, 11, 30)))
        self.assertIs(m.active_on((second, first), date(2026, 12, 31)), first)
        self.assertIs(m.active_on((second, first), date(2027, 1, 1)), second)
        with self.assertRaises(ValueError):
            m.ContractHistory(retail=(first, first))

    def test_independent_histories(self):
        retail = m.RetailContract(date(2026, 12, 1))
        grid = m.GridContract(date(2027, 1, 1))
        history = m.ContractHistory(retail=(retail,), grid=(grid,))
        self.assertIsNone(m.active_on(history.grid, retail.effective_from))
        self.assertIs(m.active_on(history.retail, grid.effective_from), retail)

    def test_invalid_fuse_and_price(self):
        with self.assertRaises(ValueError):
            m.GridContract(date.today(), fuse_ampere=0)
        with self.assertRaises(ValueError):
            m.RetailContract(date.today(), fixed_price_sek_kwh=Decimal(1))
        with self.assertRaises(ValueError):
            m.ContractHistory(schema_version=3)


class ContractPersistenceTests(unittest.TestCase):
    def test_round_trip_all_fields(self):
        day = date(2028, 2, 29)
        retail = m.RetailContract(
            day,
            "A",
            m.PriceModel.FIXED,
            m.VatBasis.EXCLUDED,
            Decimal("1.234567890123456789"),
            Decimal("-0.020"),
            Decimal(0),
            "sensor.rate",
        )
        grid = m.GridContract(
            day, "B", m.VatBasis.INCLUDED, 16, Decimal("0.12"), Decimal(4), False
        )
        billing = m.BillingAgreement(
            day,
            m.BillingMode.SUBMETER,
            m.FixedFeeAllocation(Decimal(0)),
            m.FixedFeeAllocation(monthly_sek=Decimal("3.70")),
            measured_energy_share_percent=Decimal(100),
        )
        original = m.ContractHistory(retail=(retail,), grid=(grid,), billing=(billing,))
        payload = json.loads(json.dumps(original.to_dict(), allow_nan=False))
        self.assertEqual(
            payload["retail"][0]["fixed_price_sek_kwh"], "1.234567890123456789"
        )
        self.assertEqual(payload["retail"][0]["markup_sek_kwh"], "-0.020")
        self.assertEqual(payload["retail"][0]["effective_from"], "2028-02-29")
        self.assertEqual(payload["billing"][0]["mode"], "submeter")
        self.assertIs(payload["grid"][0]["demand_charge_applies"], False)
        restored = m.ContractHistory.from_dict(payload)
        self.assertEqual(restored, original)
        self.assertIs(restored.retail[0].price_model, m.PriceModel.FIXED)
        self.assertIs(restored.grid[0].vat_basis, m.VatBasis.INCLUDED)
        self.assertIs(restored.billing[0].mode, m.BillingMode.SUBMETER)

    def test_restarts_and_out_of_order_changes(self):
        first = m.RetailContract(date(2026, 12, 1), "A")
        last = m.RetailContract(date(2027, 1, 1), "B")
        grid = m.GridContract(first.effective_from)
        billing = m.BillingAgreement(date(2026, 12, 3))
        history = m.ContractHistory()
        for row in (last, grid, first, billing):
            history = m.ContractHistory.from_dict(history.append(row).to_dict())
        self.assertEqual(m.active_on(history.retail, billing.effective_from), first)
        self.assertEqual(m.active_on(history.retail, last.effective_from), last)
        self.assertIsNone(m.active_on(history.billing, first.effective_from))
        self.assertEqual(m.active_on(history.grid, last.effective_from), grid)
        with self.assertRaises(ValueError):
            history.append(m.RetailContract(first.effective_from, "Replacement"))
        self.assertEqual(history.retail, (last, first))

    def test_empty_fields_and_explicit_zero(self):
        data = {"effective_from": "2027-01-01"}
        history = m.ContractHistory()
        for key in m.SCHEDULES:
            history = history.append(m.record_from_form(key, data))
        restored = m.ContractHistory.from_dict(history.to_dict())
        self.assertIsNone(restored.grid[0].demand_charge_applies)
        self.assertIsNone(restored.billing[0].mode)
        self.assertIsNone(restored.billing[0].grid_fixed.percent)
        row = m.record_from_form(
            "grid",
            dict(
                data,
                provider=" ",
                fuse_ampere="",
                transfer_sek_kwh=" 0,00 ",
                demand_charge_applies="no",
            ),
        )
        self.assertIsNone(row.provider)
        self.assertIsNone(row.fuse_ampere)
        self.assertIs(row.demand_charge_applies, False)
        self.assertEqual(row.transfer_sek_kwh, Decimal(0))
        row = m.record_from_form("retail", dict(data, markup_sek_kwh="-,01"))
        self.assertEqual(row.markup_sek_kwh, Decimal("-0.01"))
        row = m.record_from_form(
            "billing",
            dict(
                data,
                retail_fixed_percent="0",
                grid_fixed_monthly_sek="14,50",
                measured_energy_share_percent="0",
            ),
        )
        self.assertEqual(row.retail_fixed.percent, 0)
        self.assertEqual(row.grid_fixed.monthly_sek, Decimal("14.50"))
        self.assertEqual(row.measured_energy_share_percent, 0)

    def test_invalid_form_fields(self):
        for key, fields in [
            ("grid", {"effective_from": "2027-02-29"}),
            ("grid", {"transfer_sek_kwh": "NaN"}),
            ("grid", {"fuse_ampere": "16.2"}),
            ("grid", {"demand_charge_applies": "maybe"}),
            ("retail", {"price_model": "spot", "fixed_price_sek_kwh": "0"}),
            ("retail", {"monthly_fee_sek": "-1"}),
            ("retail", {"markup_sek_kwh": "1,23.4"}),
            ("retail", {"vat_basis": "guess"}),
            ("billing", {"measured_energy_share_percent": "100.01"}),
            ("billing", {"demand_fixed_monthly_sek": "0", "demand_fixed_percent": "0"}),
        ]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                m.record_from_form(key, {"effective_from": "2026-12-01", **fields})

    def test_reject_corrupt_history(self):
        data = m.ContractHistory().to_dict()
        row = {"effective_from": "2026-12-01"}
        for update in [
            {"schema_version": 3},
            {"schema_version": True},
            {"extra": []},
            {"retail": {}},
            {"retail": [None]},
            {"grid": [row, row]},
            {"grid": [dict(row, demand_charge_applies=1)]},
            {"retail": [dict(row, monthly_fee_sek=1.5)]},
            {"retail": [dict(row, extra="unknown")]},
            {"billing": [dict(row, grid_fixed=None)]},
            {"billing": [dict(row, retail_fixed={"percent": "101"})]},
        ]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                m.ContractHistory.from_dict(data | update)
