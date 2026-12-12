"""Synthetic formats and hourly statistics, no HA installation required."""

import sys
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from zoneinfo import ZoneInfo

package = ModuleType("ei_archive")
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components/energy_insights")
]
sys.modules[package.__name__] = package

from ei_archive.archive_csv import Layout, parse
from ei_archive.archive_files import ArchiveError
from ei_archive.archive_month import boundaries, missing_months, monthly_values

LAYOUT = Layout(
    ("M", "E", "C"), ("month", "energy_kwh", "cost_net_sek"), (None, 3, 2), ";", ","
)
HEADER = b"\xef\xbb\xbfM;E;C\r\n"
ROW = b"2026-03;31,235;-1,25"
TZ = ZoneInfo("Europe/Stockholm")
MARCH = datetime(2026, 3, 1, tzinfo=TZ)
SOURCE = {"energy_kwh": "meter", "cost_net_sek": "net"}


def stats(month):
    start, end = (int(t.timestamp()) for t in boundaries(month))
    return {
        "meter": [
            {"start": t, "sum": i} for i, t in enumerate(range(start, end, 3600))
        ],
        "net": [{"start": t, "sum": -i} for i, t in enumerate(range(start, end, 3600))],
    }


class MonthTests(unittest.TestCase):
    def test_calendar_holes_across_year_and_exclusion_of_current(self):
        first = datetime(2025, 11, 1, tzinfo=TZ)
        self.assertEqual(
            [key for key, _ in missing_months(first, MARCH, {"2025-12", "2026-02"})],
            ["2025-11", "2026-01"],
        )

    def test_adjacent_hours_across_dst_leap_day_and_new_year(self):
        for month, hours in [
            (MARCH, 743),
            (MARCH.replace(month=10), 745),
            (MARCH.replace(month=2, year=2024), 696),
            (MARCH.replace(month=12), 744),
        ]:
            row = monthly_values(month, stats(month), SOURCE)
            self.assertEqual(row["energy_kwh"], hours)
            self.assertEqual(row["cost_net_sek"], -hours)

    def test_missing_partial_duplicate_invalid_or_reset(self):
        for pos in (0, 1, 100, -1):
            data = stats(MARCH)
            data["net"].pop(pos)
            with self.assertRaises(ArchiveError):
                monthly_values(MARCH, data, SOURCE)
        for value in (None, float("nan"), float("inf"), -10):
            data = stats(MARCH)
            data["meter"][1]["sum"] = value
            with self.assertRaises(ArchiveError):
                monthly_values(MARCH, data, SOURCE)
        data = stats(MARCH)
        data["meter"].append(data["meter"][0])
        with self.assertRaises(ArchiveError):
            monthly_values(MARCH, data, SOURCE)

    def test_preserve_bom_history_and_newlines_with_or_without_final_break(self):
        values = {
            "month": "2026-04",
            "energy_kwh": Decimal(0),
            "cost_net_sek": Decimal("-3.12"),
        }
        for raw in (HEADER + ROW, HEADER + ROW + b"\r\n"):
            ledger = parse(raw, LAYOUT)
            self.assertEqual(
                ledger.append(raw, values),
                HEADER + ROW + b"\r\n2026-04;0,000;-3,12\r\n",
            )
            with self.assertRaisesRegex(ArchiveError, "duplicate_month"):
                ledger.append(raw, dict(values, month="2026-03"))
            with self.assertRaisesRegex(ArchiveError, "incomplete"):
                ledger.append(raw, dict(values, energy_kwh=None))

    def test_reject_ambiguous_unreadable_or_duplicate_rows(self):
        for raw in (
            b"",
            ROW,
            b"\xff",
            HEADER + ROW + b"\r\n" + ROW,
            HEADER + b"2026-13;1;2",
            HEADER + ROW + b";",
            HEADER + ROW + b"\n",
            HEADER + b"2026-10;NaN;5",
            HEADER + b'2026-10;"2;3',
            HEADER + b"2026-02;;5",
        ):
            with self.subTest(raw=raw), self.assertRaises(ArchiveError):
                parse(raw, LAYOUT)
