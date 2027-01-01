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

from ei_archive.archive_csv import HEADER as TITLE
from ei_archive.archive_csv import parse
from ei_archive.archive_files import ArchiveError
from ei_archive.archive_month import boundaries, missing_months, monthly_values

HEADER = b"\xef\xbb\xbf" + TITLE.encode() + b"\r\n"
ROW = b"2026-03;31.235;-1.25;0.00;-0.04;0;1;2;2026-03-01;0;2026-03-02;5;2026-03-02 18:25;0.0;;0.0;;100;131.235"
TZ = ZoneInfo("Europe/Stockholm")
MARCH = datetime(2026, 3, 1, tzinfo=TZ)
SOURCE = {"energy_kwh": "meter", "cost_net_sek": "net", "cost_gross_sek": "gross"}


def stats(month):
    start, end = (int(t.timestamp()) for t in boundaries(month))
    return {
        "meter": [
            {"start": t, "sum": i, "state": 10 + i}
            for i, t in enumerate(range(start, end, 3600))
        ],
        "gross": [{"start": t, "sum": 0} for t in range(start, end, 3600)],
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
        values = monthly_values(MARCH, stats(MARCH), SOURCE)
        values.update(
            peak_power_kw=Decimal("3.55"),
            peak_power_time="2026-03-01 01:15",
            avg_kwh_day=Decimal("23.968"),
            avg_price_gross_sek_kwh=0,
            avg_price_net_sek_kwh=-1,
        )
        old = ROW.replace(b"2026-03", b"2026-02")
        for raw in (HEADER + old, HEADER + old + b"\r\n"):
            ledger = parse(raw)
            updated = ledger.append(raw, values)
            self.assertTrue(
                updated.startswith(
                    HEADER + old + b"\r\n2026-03;743.000;0.00;-743.00;0.0000;-1.0000;"
                )
            )
            self.assertTrue(
                updated.endswith(b";3.550;2026-03-01 01:15;;;;;10.000;753.000\r\n")
            )
            with self.assertRaisesRegex(ArchiveError, "duplicate_month"):
                ledger.append(raw, dict(values, month="2026-02"))
            with self.assertRaisesRegex(ArchiveError, "incomplete"):
                ledger.append(raw, dict(values, energy_kwh=None))

    def test_reject_ambiguous_unreadable_or_duplicate_rows(self):
        for raw in (
            b"",
            ROW,
            b"\xff",
            HEADER + ROW + b"\r\n" + ROW,
            HEADER + ROW.replace(b"2026-03", b"2026-13"),
            HEADER + ROW.replace(b"31.235", b"NaN"),
            HEADER + ROW.replace(b"2026-03-02", b"2026-04-02"),
            HEADER + ROW.replace(b"18:25", b"28:25"),
            HEADER + ROW + b";",
            HEADER + ROW + b"\n",
            HEADER + b"2026-10;NaN;5",
            HEADER + b'2026-10;"2;3',
            HEADER + b"2026-02;;5",
        ):
            with self.subTest(raw=raw), self.assertRaises(ArchiveError):
                parse(raw)

    def test_calendar_extrema_and_next_month_bucket_exclusion(self):
        for month, day, hours, kind in [
            (MARCH, "2026-03-29", 23, "min"),
            (MARCH.replace(month=10), "2026-10-25", 25, "max"),
        ]:
            data = stats(month)
            for series in data.values():
                series.append(
                    {"start": int(boundaries(month)[1].timestamp()), "sum": 999999}
                )
            result = monthly_values(month, data, SOURCE)
            self.assertEqual(result[f"{kind}_day_kwh"], hours)
            self.assertEqual(result[f"{kind}_day_date"], day)
            self.assertEqual(
                result["meter_end_kwh"] - result["meter_start_kwh"],
                result["energy_kwh"],
            )

    def test_no_new_boundary_error(self):
        values = monthly_values(MARCH, stats(MARCH), SOURCE)
        values.update(
            min_day_date="2026-04-01",
            peak_power_kw=1,
            peak_power_time="2026-03-02 12:00",
            avg_price_gross_sek_kwh=0,
            avg_price_net_sek_kwh=-1,
            avg_kwh_day=24,
        )
        with self.assertRaisesRegex(ArchiveError, "verification_failed"):
            parse(HEADER).append(HEADER, values)


class RecoveryTests(unittest.TestCase):
    def recover(self, month, data, fine=None):
        from ei_archive.archive_month import recover_month

        if "power" not in data:
            data["power"] = [
                {"start": r["start"], "max": 5} for r in stats(month)["meter"][1:]
            ]
        for key in ("net", "gross"):
            for row in data[key]:
                row.setdefault("state", row["sum"])
        self.report = {}
        return recover_month(
            month, data, dict(SOURCE, power="power"), fine or {}, self.report
        )[0]

    def test_intraday_dst_no_double_count(self):
        for month, hours in ((MARCH, 743), (MARCH.replace(month=10), 745)):
            data = stats(month)
            for rows in data.values():
                rows.pop(24 * 27 + 3)
            result = self.recover(month, data)
            self.assertEqual(result["energy_kwh"], hours)
            self.assertEqual(result["cost_net_sek"], -hours)
            self.assertEqual(
                self.report["energy_kwh"]["hourly_distribution"], "unknown"
            )

    def test_extrema_proven_despite_uncertain_midnight_split(self):
        data = stats(MARCH)
        for row in data["meter"][24:]:
            row["sum"] += 5
            row["state"] += 5
        for row in data["meter"][25:]:
            row["sum"] -= 1
            row["state"] -= 1
        for row in data["meter"][26:]:
            row["sum"] -= 1
            row["state"] -= 1
        data["meter"].pop(216)
        result = self.recover(MARCH, data)
        self.assertEqual(result["min_day_kwh"], 22)
        self.assertEqual(result["max_day_kwh"], 29)

    def test_no_bridge_over_year_and_month_edges(self):
        for pos in (0, -1):
            month = MARCH.replace(month=12)
            data = stats(month)
            row = data["meter"].pop(pos)
            with self.assertRaises(ArchiveError):
                self.recover(month, data)
            result = self.recover(
                month, data, {"meter": [dict(row, start=row["start"] + 3300)]}
            )
            self.assertEqual(result["energy_kwh"], 744)

    def test_reset_conflict_and_missing_power(self):
        for entity, field in (
            ("meter", "state"),
            ("net", "last_reset"),
            ("gross", "state"),
        ):
            data = stats(MARCH)
            data[entity][42][field] = 5000
            with self.assertRaises(ArchiveError):
                self.recover(MARCH, data)
        data = stats(MARCH)
        self.recover(MARCH, data)
        row = data["power"].pop(45)
        partial = [dict(row, start=row["start"] + 300 * i) for i in range(11)]
        for fine in (partial, partial + [partial[0]]):
            with self.assertRaises(ArchiveError):
                self.recover(MARCH, data, {"power": fine})

    def test_tracker_month_unit_time_source_and_recorder_conflicts(self):
        from ei_archive.partial_archive import observed_peak, POWER

        month = MARCH.replace(month=12)
        attrs = dict(
            last_period_month="2026-12",
            last_period_w=3150,
            last_period_tidpunkt="2026-12-31 18:00",
            unit_of_measurement="W",
        )
        peak = int(month.replace(day=31, hour=18).timestamp())
        for patch, entity, stamp, value in [
            ({"last_period_month": "2027-01"}, POWER, peak, 3.15),
            ({"unit_of_measurement": "kW"}, POWER, peak, 3.15),
            ({"last_period_tidpunkt": "2027-01-01 00:00"}, POWER, peak, 3.15),
            ({"last_period_tidpunkt": "2026-12-31 25:00"}, POWER, peak, 3.15),
            ({"last_period_w": "nan"}, POWER, peak, 3.15),
            ({"last_period_w": 0}, POWER, peak, 0),
            ({}, "sensor.other", peak, 3.15),
            ({}, POWER, peak, 3),
            ({}, POWER, peak - 3600, 3.2),
        ]:
            self.assertEqual(
                observed_peak(
                    month,
                    attrs | patch,
                    entity,
                    [{"start": stamp, "max": value}],
                    [],
                    {},
                ),
                (None, None, "unknown"),
            )
