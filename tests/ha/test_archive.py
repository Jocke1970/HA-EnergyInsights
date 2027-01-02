"""HA service, Store, interrupted commit and Recorder scheduling with temporary CSVs."""

import asyncio
import unittest
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.energy_insights.archive import MonthlyArchive
from custom_components.energy_insights.archive_csv import HEADER, parse
from custom_components.energy_insights.archive_files import ArchiveError
from custom_components.energy_insights.archive_month import boundaries
from custom_components.energy_insights.archive_services import register_archive_services

FIRST = datetime(2026, 11, 1, tzinfo=ZoneInfo("Europe/Stockholm"))
NOW = FIRST.replace(year=2027, month=1, day=1, hour=1)
AUTOMATION = "automation.test_archive"
ORIGINAL = (
    HEADER.encode()
    + b"\n2026-11;5.5;500;300;90.9091;54.5455;0.183;2;2026-11-02;0;2026-11-01;3;2026-11-02 12:15;;;;;94.5;100\n"
)
CONFIRM = {"confirm_stopped": True, "legacy_automation": AUTOMATION}
MIGRATE = CONFIRM


def readings(ids, start, end, period, types, units):
    if period == "5minute":
        return {}
    return {
        key: [
            {"start": t, "sum": i * factor, "state": 100 + factor * i, "max": 3.55}
            for i, t in enumerate(
                range(int(start.timestamp()), int(end.timestamp()), 3600)
            )
        ]
        for key, factor in [
            ("sensor.meter", 2),
            ("sensor.power", 0),
            ("sensor.gross", -1),
            ("sensor.net", 0),
        ]
    }


class ArchiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.entry = SimpleNamespace(
            entry_id="fixture",
            data={
                "energy_total": "sensor.meter",
                "power": "sensor.power",
                "cost_gross_total": "sensor.gross",
                "cost_net_total": "sensor.net",
            },
            state=ConfigEntryState.LOADED,
        )
        self.stats = AsyncMock(side_effect=readings)
        self.archive = self.restart()
        self.source = self.archive.files.source
        self.target = self.archive.files.destination
        self.source.write_bytes(ORIGINAL)
        self.hass.states.async_set(AUTOMATION, "off", {"current": 0})
        self.metadata = AsyncMock(
            return_value={
                key: (
                    i,
                    {
                        "unit_of_measurement": {
                            "sensor.meter": "kWh",
                            "sensor.power": "kW",
                        }.get(key, "SEK")
                    },
                )
                for i, key in enumerate(self.entry.data.values())
            }
        )
        patcher = patch(
            "custom_components.energy_insights.archive.get_instance",
            return_value=SimpleNamespace(async_add_executor_job=self.metadata),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def restart(self):
        return MonthlyArchive(self.hass, self.entry, self.stats, FIRST)

    async def enable(self):
        await self.archive.async_action("migrate_archive", MIGRATE)
        await self.archive.async_action("enable_archive", CONFIRM)

    async def test_admin_services_opt_in_and_explicit_disable(self):
        self.entry.runtime_data = SimpleNamespace(
            archive=self.archive, async_update_listeners=Mock()
        )
        self.hass.config_entries = SimpleNamespace(async_entries=lambda _: [self.entry])
        register_archive_services(self.hass)

        async def call(name, params):
            await self.hass.services.async_call(
                "energy_insights", name, params, blocking=True
            )

        await self.archive.async_refresh(NOW)
        self.assertFalse(self.target.parent.exists())
        self.assertEqual(self.archive.diagnostics["status"], "disabled")
        with self.assertRaises(ServiceValidationError):
            await call("enable_archive", CONFIRM)
        await call("migrate_archive", MIGRATE)
        await call("migrate_archive", MIGRATE)
        await self.archive.async_refresh(NOW)
        self.stats.assert_not_awaited()
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.assertFalse(self.archive.diagnostics["enabled"])
        await call("enable_archive", CONFIRM)
        await call("disable_archive", {})
        await self.restart().async_refresh(NOW)
        self.stats.assert_not_awaited()
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    async def test_legacy_must_be_stopped_and_guard_rechecked(self):
        for state, current in [
            ("off", 1),
            ("on", 0),
            ("unavailable", 0),
            ("off", None),
        ]:
            self.hass.states.async_set(AUTOMATION, state, {"current": current})
            with self.assertRaisesRegex(ArchiveError, "legacy_not_stopped"):
                await self.archive.async_action("migrate_archive", MIGRATE)
        self.assertFalse(self.target.parent.exists())
        self.hass.states.async_set(AUTOMATION, "off", {"current": 0})
        await self.archive.async_action("migrate_archive", MIGRATE)
        with self.assertRaisesRegex(ArchiveError, "legacy_automation_changed"):
            await self.archive.async_action(
                "enable_archive", {"confirm_stopped": True, "retired": True}
            )
        await self.archive.async_action("enable_archive", CONFIRM)
        self.hass.states.async_set(AUTOMATION, "on", {"current": 0})
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["error"], "legacy_not_stopped")
        self.stats.assert_not_awaited()
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_guard_during_statistics(self):
        await self.enable()

        def reenable(*args):
            self.hass.states.async_set(AUTOMATION, "on", {"current": 0})
            return readings(*args)

        self.stats.side_effect = reenable
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["error"], "legacy_not_stopped")
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_restart_rollover_concurrency_and_idle_cost(self):
        await self.enable()
        a = self.restart()
        await a.async_refresh(NOW.replace(hour=0, minute=15))
        self.stats.assert_not_awaited()
        await asyncio.gather(a.async_refresh(NOW), a.async_refresh(NOW))
        expected = (
            ORIGINAL
            + b"2026-12;1488.000;-744.00;0.00;-0.5000;0.0000;48.000;48.000;2026-12-01;48.000;2026-12-01;3.550;2026-12-01 00:00;;;;;100.000;1588.000\n"
        )
        self.assertEqual(parse(self.target.read_bytes()).months, {"2026-11", "2026-12"})
        self.assertEqual(self.target.read_bytes(), expected)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)
        self.assertEqual(
            self.stats.await_args.args[3:],
            (
                "hour",
                {"sum", "state", "mean", "max", "min", "last_reset"},
                {"energy": "kWh", "power": "kW"},
            ),
        )
        self.assertEqual(a.diagnostics["last_month"], "2026-12")
        self.assertEqual(a.diagnostics["last_success"], NOW.isoformat())
        a = self.restart()
        await a.async_refresh(NOW)
        self.assertEqual(a.diagnostics["month_count"], 2)
        with (
            patch.object(a.files, "inspect", side_effect=AssertionError),
            patch.object(a.store, "async_save", side_effect=AssertionError),
        ):
            for _ in range(50):
                await a.async_refresh(NOW)
        self.stats.assert_awaited_once()
        self.assertEqual(self.target.read_bytes(), expected)
        self.assertEqual(a.diagnostics["status"], "active")

    async def test_gap_does_not_block_recovery_of_other_months(self):
        await self.enable()
        now = NOW.replace(month=2)
        self.stats.side_effect = [
            {},
            readings(None, *boundaries(NOW.replace(hour=0)), None, None, None),
        ]
        for _ in range(10):
            await self.archive.async_refresh(now)
        self.assertEqual(self.stats.await_count, 2)
        self.assertEqual(
            self.archive.diagnostics["incomplete"], {"2026-12": "incomplete_statistics"}
        )
        self.assertEqual(self.archive.diagnostics["last_month"], "2027-01")
        self.stats.side_effect = readings
        await self.archive.async_refresh(now + timedelta(days=1))
        self.assertEqual(self.archive.diagnostics["last_month"], "2027-01")
        self.assertEqual(self.archive.diagnostics["status"], "active")

    async def test_interruption_after_file_commit_recovers_once(self):
        await self.enable()
        save = self.archive._save

        async def fail_final(**kw):
            if "digest" in kw:
                raise OSError
            await save(**kw)

        with patch.object(self.archive, "_save", side_effect=fail_final):
            await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["status"], "error")
        self.assertEqual(self.target.read_bytes().count(b"\n2026-12;"), 1)
        restarted = self.restart()
        await restarted.async_refresh(NOW)
        self.stats.assert_awaited_once()
        self.assertEqual(restarted.diagnostics["last_success"], NOW.isoformat())
        self.assertEqual(restarted.diagnostics["month_count"], 2)
        self.assertEqual(self.target.read_bytes().count(b"\n2026-12;"), 1)

    async def test_interruption_before_commit_retries_without_loss(self):
        await self.enable()
        with patch.object(self.archive.files, "append", side_effect=OSError):
            await self.archive.async_refresh(NOW)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        restarted = self.restart()
        await restarted.async_refresh(NOW)
        self.assertEqual(restarted.diagnostics["month_count"], 2)
        self.assertEqual(self.target.read_bytes().count(b"\n2026-12;"), 1)

    async def test_foreign_changes_or_unknown_units_do_not_write(self):
        await self.enable()
        self.metadata.return_value = {}
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["status"], "incomplete")
        self.stats.assert_not_awaited()
        for file in (self.source, self.target):
            file.write_bytes(ORIGINAL + b"\n")
            a = self.restart()
            await a.async_refresh(NOW)
            self.assertEqual(a.diagnostics["status"], "error")
            self.assertEqual(a.diagnostics["migration"], "conflict")
            self.assertEqual(file.read_bytes(), ORIGINAL + b"\n")
            file.write_bytes(ORIGINAL)
        self.stats.assert_not_awaited()

    async def test_bad_layout_duplicate_and_no_silent_store_failure(self):
        self.source.write_bytes(b"unexpected;header\n")
        with self.assertRaisesRegex(ArchiveError, "unknown_header"):
            await self.archive.async_action("migrate_archive", MIGRATE)
        self.source.write_bytes(ORIGINAL + ORIGINAL.splitlines(keepends=True)[1])
        with self.assertRaisesRegex(ArchiveError, "duplicate_month"):
            await self.archive.async_action("migrate_archive", MIGRATE)
        self.assertFalse(self.target.exists())
        self.source.write_bytes(ORIGINAL)
        await self.enable()
        with patch.object(self.archive.store, "async_save", return_value=None):
            await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["error"], "store_failed")
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_unavailable_recorder_backoff_and_changed_sources(self):
        await self.enable()
        self.stats.side_effect = TimeoutError
        for _ in range(10):
            await self.archive.async_refresh(NOW)
        self.stats.assert_awaited_once()
        self.assertEqual(self.archive.diagnostics["error"], "TimeoutError")
        self.entry.data["energy_total"] = "sensor.other"
        await self.archive.async_refresh(NOW + timedelta(days=1))
        self.assertEqual(self.archive.diagnostics["error"], "configuration_changed")
        self.stats.assert_awaited_once()
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_missing_automation_is_not_retired_by_default(self):
        self.hass.states.async_remove(AUTOMATION)
        for args in (
            {"confirm_stopped": True},
            CONFIRM,
            CONFIRM | {"retired": True},
            {"confirm_stopped": False, "retired": True},
        ):
            with self.assertRaises(ArchiveError):
                await self.archive.async_action("migrate_archive", args)
        self.assertFalse(self.target.exists())
        args = {"confirm_stopped": True, "retired": True}
        await self.archive.async_action("migrate_archive", args)
        await self.archive.async_action("enable_archive", args)
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["month_count"], 2)

    def set_utilities(self, gross="-744", reset=None):
        reset = reset or NOW.replace(hour=0)
        for field, value, unit in (
            ("current_month_energy", "1488", "kWh"),
            ("current_month_cost_gross", gross, "SEK"),
            ("current_month_cost_net", "0", "SEK"),
        ):
            entity = f"sensor.{field}"
            self.entry.data[field] = entity
            self.hass.states.async_set(
                entity,
                "30",
                {
                    "last_period": value,
                    "last_reset": reset.isoformat(),
                    "unit_of_measurement": unit,
                },
            )

    async def test_checked_last_period_minute_peak_and_negative_price(self):
        self.set_utilities()
        self.entry.data["price_net"] = "sensor.price"
        self.metadata.return_value["sensor.price"] = (
            5,
            {"unit_of_measurement": "öre/kWh"},
        )
        from custom_components.energy_insights.partial_archive import POWER

        self.entry.data["power"] = POWER
        self.metadata.return_value[POWER] = (
            1,
            {"unit_of_measurement": "W", "unit_class": "power"},
        )
        self.hass.states.async_set(
            "sensor.el_toppeffekt_manadsarkiv",
            "110",
            {
                "last_period_month": "2026-12",
                "unit_of_measurement": "W",
                "last_period_w": 3550,
                "last_period_tidpunkt": "2026-12-01 00:17",
            },
        )

        def hourly(*args):
            data = readings(*args)
            data["sensor.price"] = [
                {"start": row["start"], "state": 12 if i > 1 else -5}
                for i, row in enumerate(data["sensor.power"])
            ]
            data[POWER] = data.pop("sensor.power")
            return data

        self.stats.side_effect = hourly
        await self.enable()
        await self.archive.async_refresh(NOW)
        fields = self.target.read_text().splitlines()[-1].split(";")
        self.assertEqual(len(fields), 19)
        self.assertEqual(
            fields[12:17],
            [
                "2026-12-01 00:17",
                "-0.0500",
                "2026-12-01 00:00",
                "0.1200",
                "2026-12-01 01:00",
            ],
        )
        self.assertEqual(
            self.archive.diagnostics["last_write"],
            {
                "month": "2026-12",
                "peak": "tracker",
                "price": "recorder_hour",
                "totals": "utility_checked",
            },
        )

    async def test_price_cache_complete_month_and_no_stale_utility(self):
        self.set_utilities(gross="111", reset=FIRST)
        self.entry.data["price_net"] = "sensor.price"
        self.metadata.return_value["sensor.price"] = (
            5,
            {"unit_of_measurement": "SEK/kWh"},
        )
        cache = {
            f"2026-12-{day:02d}": {
                "low": -day,
                "high": day,
                "low_time": f"2026-12-{day:02d} 01:15",
                "high_time": f"2026-12-{day:02d} 21:45",
            }
            for day in range(1, 32)
        }
        await self.enable()
        await self.archive.async_refresh(NOW, cache)
        self.assertIn(
            b";-31.0000;2026-12-31 01:15;31.0000;2026-12-31 21:45;",
            self.target.read_bytes(),
        )
        self.assertEqual(self.archive.diagnostics["last_write"]["totals"], "recorder")
        self.assertEqual(self.archive.diagnostics["last_write"]["price"], "price_cache")

    async def test_disagreeing_totals_are_quarantined_across_restarts(self):
        self.set_utilities(gross="999")
        await self.enable()
        await self.archive.async_refresh(NOW)
        self.assertEqual(
            self.archive.diagnostics["incomplete"], {"2026-12": "utility_mismatch"}
        )
        later = self.restart()
        await later.async_refresh(NOW.replace(month=2))
        self.assertEqual(later.diagnostics["review_months"], ["2026-12"])
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.set_utilities()
        fixed = self.restart()
        await fixed.async_refresh(NOW + timedelta(days=1))
        self.assertEqual(fixed.diagnostics["review_months"], [])
        self.assertEqual(fixed.diagnostics["month_count"], 2)

    async def test_running_manual_script_and_renamed_automation_stop_copy(self):
        script = "script.el_manadsarkiv_spara_foregaende_manad"
        self.hass.states.async_set(script, "on", {"current": 1})
        with self.assertRaisesRegex(ArchiveError, "legacy_not_stopped"):
            await self.archive.async_action("migrate_archive", MIGRATE)
        self.hass.states.async_set(script, "off", {"current": 0})
        with self.assertRaisesRegex(ArchiveError, "legacy_not_retired"):
            await self.archive.async_action(
                "migrate_archive", {"confirm_stopped": True, "retired": True}
            )
        self.hass.states.async_set(
            "automation.renamed",
            "on",
            {"id": "el_manadsarkiv_automatisk", "current": 0},
        )
        with self.assertRaisesRegex(ArchiveError, "legacy_automation_changed"):
            await self.archive.async_action("migrate_archive", MIGRATE)
        self.assertFalse(self.target.exists())

    async def test_legacy_boundary_and_missing_price_time_preserved_exactly(self):
        data = ORIGINAL.replace(b"2026-11-01;3;", b"2026-12-01;3;").replace(
            b";;;;;94.5", b";0.0;;0.0;;94.5"
        )
        self.source.write_bytes(data)
        await self.enable()
        a = self.restart()
        await a.async_refresh(NOW)
        self.assertEqual(a.diagnostics["historical_boundary_months"], ["2026-11"])
        self.assertTrue(self.target.read_bytes().startswith(data))
        self.assertEqual(a.diagnostics["last_write"]["price"], "missing")
        self.assertEqual(a.diagnostics["month_count"], 2)

    async def test_missing_power_inconsistent_meter_and_zero_usage(self):
        await self.enable()
        for kind, expected in [
            ("power", "incomplete_statistics"),
            ("meter", "meter_mismatch"),
            ("zero", "undefined_average"),
        ]:

            def bad_data(*args, case=kind):
                data = readings(*args)
                if args[3] == "5minute":
                    return data
                if case == "power":
                    data["sensor.power"].pop(4)
                elif case == "meter":
                    data["sensor.meter"][-1]["state"] = 1
                else:
                    for row in data["sensor.meter"]:
                        row.update(sum=0, state=100)
                return data

            self.stats.side_effect = bad_data
            a = self.restart()
            await a.async_refresh(NOW)
            self.assertEqual(a.diagnostics["incomplete"], {"2026-12": expected})
            self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_partial_utility_conflict_not_masked_by_unavailable_other_meter(self):
        self.set_utilities(gross="111")
        self.hass.states.async_remove("sensor.current_month_energy")
        await self.enable()
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["review_months"], ["2026-12"])
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_service_schema_and_translated_action_fields(self):
        import json
        from pathlib import Path

        import yaml
        from homeassistant.helpers.service import _SERVICES_SCHEMA

        base = (
            Path(__file__).resolve().parents[2]
            / "custom_components"
            / "energy_insights"
        )
        services = _SERVICES_SCHEMA(
            yaml.safe_load((base / "services.yaml").read_text())
        )
        for lang in ("sv", "en"):
            translated = json.loads(
                (base / "translations" / f"{lang}.json").read_text()
            )["services"]
            self.assertEqual(services.keys(), translated.keys())
            for key, action in services.items():
                self.assertEqual(
                    action.get("fields", {}).keys(),
                    translated[key].get("fields", {}).keys(),
                )

    async def test_december_gap_retry_fine_data_and_interruption(self):
        await self.enable()
        month = FIRST.replace(month=12)
        gap = int(month.replace(day=9, hour=23).timestamp())
        data = readings(None, *boundaries(month), "hour", None, None)
        fine = {}
        for entity, rows in data.items():
            row = rows.pop(216)
            self.assertEqual(row["start"], gap)
            fine[entity] = [dict(row, start=gap + i * 300) for i in range(12)]
        fine["sensor.power"][7]["max"] = 6
        self.stats.side_effect = [data, {}]
        await self.archive.async_refresh(NOW)
        report = self.archive.diagnostics["recovery"]["series"]
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        for key, info in report.items():
            self.assertEqual(info["expected"], 744 if key == "power" else 745)
            self.assertEqual(info["available"], info["expected"] - 1)
            self.assertEqual(
                info["gaps"],
                [["2026-12-09T23:00:00+01:00", "2026-12-10T00:00:00+01:00"]],
            )
        self.assertEqual(report["energy_kwh"]["difference"], "1488")
        self.assertEqual(report["cost_gross_sek"]["difference"], "-744")
        self.assertEqual(report["energy_kwh"]["max_day"], "unknown")
        self.assertEqual(report["power"]["status"], "unknown")
        self.stats.side_effect = [data, fine, data, fine]
        with patch.object(self.archive.files, "append", side_effect=OSError):
            await self.archive.async_refresh(NOW + timedelta(days=1))
        self.assertEqual(self.archive.diagnostics["status"], "error")
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        archive = self.restart()
        await archive.async_refresh(NOW + timedelta(days=1))
        raw = self.target.read_bytes()
        self.assertTrue(raw.startswith(ORIGINAL + b"2026-12;1488.000;-744.00;"))
        self.assertIn(b";6.000;2026-12-09 23:00;", raw)
        self.assertEqual(len(raw.splitlines()[-1].split(b";")), 19)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)
        self.assertEqual(
            archive.diagnostics["last_write"]["recovery"]["power"]["method"], "5minute"
        )
        await self.restart().async_refresh(NOW + timedelta(days=2))
        self.assertEqual(self.target.read_bytes(), raw)

    async def test_calibration_actions_history_and_isolation(self):
        from custom_components.energy_insights.calibration import (
            Calibration,
            register_calibration,
        )

        added = []
        self.hass.config_entries = SimpleNamespace(async_entries=lambda _: [self.entry])
        register_calibration(self.hass)
        cal = Calibration(self.hass, self.entry, added.extend, None)
        self.entry.runtime_data = SimpleNamespace(calibration=cal)

        async def set_meter(value):
            await self.hass.services.async_call(
                "energy_insights",
                "calibrate_meter",
                {"reference_kwh": value},
                blocking=True,
            )

        with self.assertRaises(ServiceValidationError):
            await set_meter(12)
        self.hass.states.async_set(
            "sensor.meter", "10000", {"unit_of_measurement": "Wh"}
        )
        await set_meter(13.5)
        sensor = added[0]
        self.assertEqual(sensor.native_value, 13.5)
        self.assertIsNone(sensor.state_class)
        self.assertEqual(sensor.entity_id, "sensor.energy_insights_calibrated_meter")
        self.assertEqual(self.hass.states.get("sensor.meter").state, "10000")
        await set_meter(8)
        self.hass.states.async_set("sensor.meter", "11", {"unit_of_measurement": "kWh"})
        self.assertEqual(sensor.native_value, 9)
        new = Calibration(self.hass, self.entry, added.extend, None)
        await new.load()
        self.assertEqual(new.history, cal.history)
        self.assertEqual(new.sensor.native_value, 9)
        self.assertEqual(len(new.history), 2)
        self.entry.runtime_data.calibration = new
        await self.hass.services.async_call(
            "energy_insights", "reset_calibration", {}, blocking=True
        )
        self.assertEqual(new.sensor.native_value, 11)
        self.assertEqual(len(new.history), 3)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)
        self.stats.assert_not_awaited()

    async def december(self):
        """Replay the gap with public synthetic totals or private local reference deltas."""
        import os
        from decimal import Decimal as D
        from custom_components.energy_insights.partial_archive import POWER, TRACKER

        totals = os.getenv("EI_REFERENCE_DELTAS", "331.51,706.27312,559.49510").split(
            ","
        )
        self.entry.data["power"] = POWER
        self.metadata.return_value[POWER] = self.metadata.return_value.pop(
            "sensor.power"
        )
        self.set_utilities()
        for key, value, unit in zip(
            (
                "current_month_energy",
                "current_month_cost_gross",
                "current_month_cost_net",
            ),
            totals,
            ("kWh", "SEK", "SEK"),
            strict=True,
        ):
            self.hass.states.async_set(
                self.entry.data[key],
                "1",
                dict(
                    last_period=value,
                    last_reset="2026-12-31T23:00:00Z",
                    unit_of_measurement=unit,
                ),
            )
        self.hass.states.async_set(
            TRACKER,
            "20",
            dict(
                last_period_month="2026-12",
                last_period_w=3150.0,
                last_period_tidpunkt="2026-12-31 18:00",
                unit_of_measurement="W",
            ),
        )
        self.gap = True

        def fetch(*args):
            data = readings(*args)
            if not data:
                return {}
            data[POWER] = data.pop("sensor.power")
            if args[1] != boundaries(FIRST.replace(month=12))[0]:
                return data
            usage = D(0)
            for i, row in enumerate(data["sensor.meter"]):
                day = (i - 1) // 24 + 1
                if i:
                    daily = {9: D(8), 10: D(8), 13: D("15.38")}.get(
                        day, (D(totals[0]) - D("31.38")) / 28
                    )
                    usage += daily / 24
                row.update(sum=str(usage), state=str(usage + 100))
                for key, amount in zip(
                    ("sensor.gross", "sensor.net"), totals[1:], strict=True
                ):
                    value = D(amount) * i / 744
                    data[key][i].update(sum=str(value), state=str(value + 100))
                data[POWER][i]["max"] = 3.15 if i == 739 else 1
            if self.gap:
                for rows in data.values():
                    rows.pop(216)
            return data

        self.stats.side_effect = fetch
        await self.enable()
        return list(map(float, totals))

    async def test_partial_december_verified_totals_unknown_min_and_observed_peak(self):
        totals = await self.december()
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["partial_months"], ["2026-12"])
        self.assertEqual(self.archive.diagnostics["blocked_months"], {})
        self.assertEqual(self.archive.diagnostics["pending_months"], 0)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        row = self.archive.history()["2026-12"]
        self.assertEqual(
            [row[k] for k in ("energy_kwh", "cost_gross_sek", "cost_net_sek")], totals
        )
        self.assertEqual(row["max_day_kwh"], 15.38)
        self.assertEqual(row["max_day_date"], "2026-12-13")
        self.assertIsNone(row["min_day_kwh"])
        self.assertIsNone(row["min_net_price_sek_kwh"])
        self.assertEqual(row["peak_power_kw"], 3.15)
        self.assertEqual(row["field_quality"]["peak_power_kw"], "observed")
        self.assertEqual(row["field_quality"]["cost_net_sek"], "verified")
        self.assertEqual(len(row["field_quality"]), 19)
        other = self.restart()
        await other.async_refresh(NOW.replace(month=2))
        self.assertEqual(other.history()["2026-12"], row)
        self.assertEqual(other.diagnostics["complete_months"], ["2026-11", "2027-01"])
        self.assertTrue(self.target.read_bytes().startswith(ORIGINAL + b"2027-01;"))
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    async def test_partial_promotion_interrupted_before_and_after_csv(self):
        await self.december()
        await self.archive.async_refresh(NOW)
        backups = {p: p.read_bytes() for p in self.archive.files.backups.iterdir()}
        self.gap = False
        before = self.restart()
        with patch.object(before.files, "append", side_effect=OSError):
            await before.async_refresh(NOW)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        after = self.restart()
        save = after._save

        async def fail(**changes):
            if changes.get("supplement"):
                raise OSError
            await save(**changes)

        with patch.object(after, "_save", side_effect=fail):
            await after.async_refresh(NOW)
        self.assertEqual(after.diagnostics["status"], "error")
        for _ in range(2):
            archive = self.restart()
            await archive.async_refresh(NOW)
            self.assertEqual(archive.diagnostics["partial_months"], [])
            self.assertEqual(archive.history()["2026-12"]["archive_status"], "complete")
            self.assertEqual(archive.history()["2026-12"]["min_day_kwh"], 8)
            self.assertEqual(self.target.read_bytes().count(b"2026-12;"), 1)
            self.assertTrue(self.target.read_bytes().startswith(ORIGINAL))
            self.assertEqual({p: p.read_bytes() for p in backups}, backups)

    async def test_partial_requires_three_independent_checks(self):
        await self.december()
        entity = "sensor.current_month_cost_net"
        self.hass.states.async_remove(entity)
        await self.archive.async_refresh(NOW)
        self.assertFalse(self.archive.records)
        self.assertIn("2026-12", self.archive.diagnostics["blocked_months"])
        self.hass.states.async_set(
            entity,
            "0",
            dict(
                last_period="1",
                last_reset="2026-12-31T23:00:00Z",
                unit_of_measurement="SEK",
            ),
        )
        other = self.restart()
        await other.async_refresh(NOW)
        self.assertEqual(
            other.diagnostics["blocked_months"], {"2026-12": "utility_mismatch"}
        )
        self.assertFalse(other.records)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_saved_totals_cannot_drift_after_utility_rollover(self):
        await self.december()
        await self.archive.async_refresh(NOW)
        original = self.archive.history()
        self.gap = False
        fetch = self.stats.side_effect

        def conflict(*args):
            data = fetch(*args)
            for row in data["sensor.meter"]:
                row["state"] = str(float(row["state"]) + 10)
            return data

        self.stats.side_effect = conflict
        restarted = self.restart()
        for key in (
            "current_month_energy",
            "current_month_cost_net",
            "current_month_cost_gross",
        ):
            self.hass.states.async_remove(self.entry.data[key])
        await restarted.async_refresh(NOW)
        self.assertEqual(
            restarted.diagnostics["blocked_months"],
            {"2026-12": "archive_total_conflict"},
        )
        self.assertEqual(restarted.history(), original)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_partial_tracker_rollover_and_late_recorder_conflict(self):
        from custom_components.energy_insights.partial_archive import POWER, TRACKER

        await self.december()
        await self.archive.async_refresh(NOW)
        self.hass.states.async_remove(TRACKER)
        other = self.restart()
        await other.async_refresh(NOW)
        self.assertEqual(other.history()["2026-12"]["peak_power_kw"], 3.15)
        fetch = self.stats.side_effect

        def changed(*args):
            data = fetch(*args)
            if data:
                data[POWER][3]["max"] = 4
            return data

        self.stats.side_effect = changed
        latest = self.restart()
        await latest.async_refresh(NOW)
        self.assertIsNone(latest.history()["2026-12"]["peak_power_kw"])
        self.assertEqual(
            latest.diagnostics["partial_quality"]["2026-12"]["peak_power_kw"], "unknown"
        )

    async def test_missing_power_metadata_never_supplies_csv_peak(self):
        from custom_components.energy_insights.partial_archive import POWER, TRACKER

        await self.december()
        self.metadata.return_value.pop(POWER)
        self.hass.states.async_remove(TRACKER)
        fetch = self.stats.side_effect

        def no_power(*args):
            data = fetch(*args)
            data.pop(POWER, None)
            return data

        self.stats.side_effect = no_power
        await self.archive.async_refresh(NOW)
        row = self.archive.history()["2026-12"]
        self.assertIsNone(row["peak_power_kw"])
        self.assertEqual(row["field_quality"]["peak_power_kw"], "unknown")
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    async def test_manual_admin_preview_confirm_revise_revoke_restart(self):
        import json
        from custom_components.energy_insights.manual_services import (
            register_manual,
            ManualLedger,
        )
        from homeassistant.util import dt as dt_util

        ledger = ManualLedger(self.hass, self.entry)
        coordinator = self.entry.runtime_data = SimpleNamespace(
            manual=ledger,
            calibration=SimpleNamespace(history=[]),
            history_start=FIRST,
            _costs=None,
            async_request_refresh=AsyncMock(),
        )
        self.hass.config_entries = SimpleNamespace(async_entries=lambda _: [self.entry])
        register_manual(self.hass)
        self.enterContext(patch.object(dt_util, "now", return_value=NOW))

        async def preview(**kw):
            return await self.hass.services.async_call(
                "energy_insights",
                "preview_energy_correction",
                kw,
                blocking=True,
                return_response=True,
            )

        async def confirm(token):
            await self.hass.services.async_call(
                "energy_insights",
                "confirm_energy_correction",
                {"token": token},
                blocking=True,
            )

        params = dict(
            start="2026-12-20 23:00",
            end="2026-12-21 01:00",
            reason="battery",
            average_w=500,
            comment="test",
        )
        first = await preview(**params)
        json.dumps(first)
        self.assertEqual(first["daily_kwh"], {"2026-12-20": "0.5", "2026-12-21": "0.5"})
        self.assertEqual(first["physical_sync"], "blocked")
        self.assertFalse(ledger.current())
        with self.assertRaises(ServiceValidationError):
            await confirm("wrong")
        await confirm(first["token"])
        with self.assertRaises(ServiceValidationError):
            await confirm(first["token"])
        for start in ("2026-12-20 23:00", "2026-12-20 23:30"):
            with self.assertRaises(ServiceValidationError):
                await preview(**dict(params, start=start))
        cid = first["proposal"]["id"]
        second = await preview(**dict(params, average_w=750, correction_id=cid))
        await confirm(second["token"])
        coordinator.manual = ledger = ManualLedger(self.hass, self.entry)
        await ledger.load()
        self.assertEqual(len(ledger.events), 2)
        self.assertEqual([e["kwh"] for e in ledger.current()], ["1.5"])
        third = await preview(correction_id=cid, revoke=True)
        with patch.object(ledger.store, "async_save", side_effect=OSError):
            with self.assertRaises(OSError):
                await ledger.confirm(third["token"], None)
        self.assertEqual(len(ledger.current()), 1)
        await confirm((await preview(correction_id=cid, revoke=True))["token"])
        restarted = ManualLedger(self.hass, self.entry)
        await restarted.load()
        self.assertEqual(len(restarted.events), 3)
        self.assertFalse(restarted.current())
        self.assertEqual(self.source.read_bytes(), ORIGINAL)
        self.stats.assert_not_awaited()
        self.assertFalse(
            self.hass.services.has_service("energy_insights", "sync_meter")
        )

    async def test_interrupted_preview_cannot_commit_or_reset_calibration(self):
        from custom_components.energy_insights.manual_services import ManualLedger
        from custom_components.energy_insights.calibration import Calibration
        from homeassistant.util import dt as dt_util

        self.enterContext(patch.object(dt_util, "now", return_value=NOW))
        self.hass.states.async_set(
            "sensor.meter", "100", {"unit_of_measurement": "kWh"}
        )
        cal = Calibration(self.hass, self.entry, Mock(), None)
        await cal.apply(105)
        coordinator = SimpleNamespace(calibration=cal, history_start=FIRST, _costs=None)
        ledger = ManualLedger(self.hass, self.entry)
        params = dict(
            start="2026-12-01 12:00",
            end="2026-12-01 12:45",
            reason="pulse",
            energy_kwh="1",
        )
        preview = await ledger.preview(coordinator, params, "admin")
        restarted = ManualLedger(self.hass, self.entry)
        with self.assertRaises(ValueError):
            await restarted.confirm(preview["token"], "admin")
        with self.assertRaises(ValueError):
            await ledger.confirm(preview["token"], "someone_else")
        with patch(
            "custom_components.energy_insights.manual_services.monotonic",
            return_value=float("inf"),
        ):
            with self.assertRaises(ValueError):
                await ledger.confirm(preview["token"], "admin")
        self.assertEqual(cal.sensor.native_value, 105)
        self.assertFalse(ledger.current())
        self.assertEqual(len(cal.history), 1)

    async def test_unresolved_sync_blocks_close_after_restart(self):
        from custom_components.energy_insights import meter_sync as model

        await self.enable()
        before = self.target.read_bytes()
        stamp = NOW - timedelta(hours=2)
        proposal = model.preview("admin", 12, 10, stamp, stamp, uncached=True)
        stamp += timedelta(seconds=1)
        journal = model.confirm(
            [], proposal, "admin", 12, stamp, stamp, admin=True, uncached=True
        )
        await self.archive._journal_transition(
            model.confirm,
            proposal,
            "admin",
            12,
            stamp,
            stamp,
            admin=True,
            uncached=True,
        )
        with self.assertRaises(ValueError):
            await self.archive._journal_transition(
                model.confirm,
                proposal,
                "admin",
                12,
                stamp,
                stamp,
                admin=True,
                uncached=True,
            )
        restarted = self.restart()
        await restarted.async_refresh(NOW)
        self.assertEqual(restarted.error, "meter_sync_unreconciled")
        self.assertEqual(restarted.state["meter_journal"], journal)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    async def test_status_admin_reporting_restart_and_expiry(self):
        from homeassistant.util import dt as dt_util
        from custom_components.energy_insights.calibration import (
            Calibration,
            register_calibration,
        )

        self.hass.config_entries = SimpleNamespace(async_entries=lambda _: [self.entry])
        register_calibration(self.hass)
        cal = Calibration(self.hass, self.entry, Mock(), None)
        self.entry.runtime_data = SimpleNamespace(calibration=cal)
        self.assertEqual(cal.diagnostics()["state"], "unknown")
        now = dt_util.utcnow()
        for bits, state in enumerate(("ok", "meter", "battery", "both", "unknown")):
            data = dict(
                source=cal.source,
                status=bits,
                observed_at=(now - timedelta(seconds=10 - bits)).isoformat(),
                uncached=True,
            )
            await self.hass.services.async_call(
                "energy_insights", "report_meter_status", data, blocking=True
            )
            self.assertEqual(cal.diagnostics()["state"], state)
        for override in (
            dict(uncached=False),
            dict(source="sensor.other"),
            dict(status=256),
            dict(observed_at=(now - timedelta(days=1)).isoformat()),
        ):
            with self.assertRaises(ServiceValidationError):
                await cal.report(**(dict(data, observed_at=now.isoformat()) | override))
        new = Calibration(self.hass, self.entry, Mock(), None)
        await new.load()
        self.assertEqual(new.status, cal.status)
        with patch.object(dt_util, "utcnow", return_value=now + timedelta(days=1)):
            self.assertEqual(new.diagnostics()["state"], "stale")

    async def test_daily_toolkit_response_script(self):
        from pathlib import Path
        import yaml
        from homeassistant.components.automation.config import PLATFORM_SCHEMA
        from homeassistant.core import SupportsResponse, Context
        from homeassistant.helpers.script import Script
        from custom_components.energy_insights.calibration import (
            Calibration,
            register_calibration,
        )

        self.hass.config_entries = SimpleNamespace(async_entries=lambda _: [self.entry])
        register_calibration(self.hass)
        cal = Calibration(self.hass, self.entry, Mock(), None)
        self.entry.runtime_data = SimpleNamespace(calibration=cal)
        config = yaml.safe_load(Path("examples/meter_health.yaml").read_text())
        config["actions"][0]["variables"]["source"] = cal.source
        from homeassistant.components.homeassistant.triggers.time import TRIGGER_SCHEMA

        validated = PLATFORM_SCHEMA(config)
        TRIGGER_SCHEMA(validated["triggers"][0])
        actions = validated["actions"]
        calls = []

        async def toolkit(call):
            calls.append(call.data)
            return dict(
                ieee=call.data["ieee"],
                errors=[],
                success=success,
                result_read=result,
            )

        self.hass.services.async_register(
            "zha_toolkit", "attr_read", toolkit, supports_response=SupportsResponse.ONLY
        )
        for success, result, expected in (
            (True, ({512: 3}, ()), "both"),
            (False, ({512: 0}, ()), "both"),
            (True, ({512: 0}, {512: 1}), "both"),
            (True, ({513: 0}, ()), "both"),
            (True, ({"512": 0}, {}), "ok"),
        ):
            before = len(calls)
            script = Script(self.hass, actions, "meter health", "automation")
            await script.async_run(context=Context())
            self.assertEqual(len(calls), before + 1)
            self.assertEqual(calls[-1]["tries"], 1)
            self.assertIs(calls[-1]["use_cache"], False)
            self.assertEqual(cal.diagnostics()["state"], expected)

    async def test_binary_meter_health(self):
        from homeassistant.util import dt as dt_util
        from custom_components.energy_insights.calibration import Calibration
        from custom_components.energy_insights.binary_sensor import async_setup_entry

        cal = Calibration(self.hass, self.entry, Mock(), None)
        self.entry.runtime_data = SimpleNamespace(calibration=cal)
        entities = []
        await async_setup_entry(self.hass, self.entry, entities.extend)
        self.assertEqual([e.device_class for e in entities], ["battery", "problem"])
        self.assertFalse(any(e.available for e in entities))
        now = dt_util.utcnow()
        for bits in range(4):
            await cal.report(
                cal.source, bits, (now - timedelta(seconds=4 - bits)).isoformat(), True
            )
            self.assertEqual(
                [e.is_on for e in entities], [bool(bits & 2), bool(bits & 1)]
            )
        with patch.object(dt_util, "utcnow", return_value=now + timedelta(days=1)):
            self.assertFalse(any(e.available for e in entities))
            self.assertEqual([e.is_on for e in entities], [None, None])
