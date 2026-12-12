"""Contract model tests without importing Home Assistant."""
import importlib.util
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "custom_components/energy_insights/contracts.py"
spec = importlib.util.spec_from_file_location("ei_contracts", path)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class ContractTests(unittest.TestCase):
    def test_unknown_and_zero(self):
        self.assertIsNone(m.FixedFeeAllocation().percent)
        self.assertEqual(m.FixedFeeAllocation(percent=Decimal("0")).percent, 0)

    def test_invalid_allocation(self):
        for value in ("-1", "101", "NaN", "Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.FixedFeeAllocation(percent=Decimal(value))
        with self.assertRaises(ValueError):
            m.FixedFeeAllocation(Decimal("50"), Decimal("10"))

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
            m.RetailContract(date.today(), fixed_price_sek_kwh=Decimal("1"))
        with self.assertRaises(ValueError):
            m.ContractHistory(schema_version=2)
