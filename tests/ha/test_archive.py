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
from custom_components.energy_insights.archive_files import ArchiveError
from custom_components.energy_insights.archive_month import boundaries
from custom_components.energy_insights.archive_services import register_archive_services

FIRST = datetime(2026, 11, 1, tzinfo=ZoneInfo("Europe/Stockholm"))
NOW = FIRST.replace(year=2027, month=1, day=1, hour=1)
AUTOMATION = "automation.test_archive"
ORIGINAL = b"Month;Usage;Gross;Net;Mean\n2026-11;5.500;500.00;300.00;90.9091\n"
LAYOUT = {
    "header": ["Month", "Usage", "Gross", "Net", "Mean"],
    "fields": [
        "month",
        "energy_kwh",
        "cost_gross_sek",
        "cost_net_sek",
        "avg_price_gross_sek_kwh",
    ],
    "places": [None, 3, 2, 2, 4],
    "delimiter": ";",
    "decimal": ".",
}
CONFIRM = {"confirm_stopped": True, "legacy_automation": AUTOMATION}
MIGRATE = CONFIRM | {"layout": LAYOUT}


def readings(ids, start, end, period, types, units):
    return {
        key: [
            {"start": t, "sum": i * factor}
            for i, t in enumerate(
                range(int(start.timestamp()), int(end.timestamp()), 3600)
            )
        ]
        for key, factor in [
            ("sensor.meter", 2),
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
                key: (i, {"unit_of_measurement": "kWh" if i == 0 else "SEK"})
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
        expected = ORIGINAL + b"2026-12;1488.000;-744.00;0.00;-0.5000\n"
        self.assertEqual(self.target.read_bytes(), expected)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)
        self.assertEqual(
            self.stats.await_args.args[3:], ("hour", {"sum"}, {"energy": "kWh"})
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
        self.assertEqual(self.target.read_bytes().count(b"2026-12"), 1)
        restarted = self.restart()
        await restarted.async_refresh(NOW)
        self.stats.assert_awaited_once()
        self.assertEqual(restarted.diagnostics["last_success"], NOW.isoformat())
        self.assertEqual(restarted.diagnostics["month_count"], 2)
        self.assertEqual(self.target.read_bytes().count(b"2026-12"), 1)

    async def test_interruption_before_commit_retries_without_loss(self):
        await self.enable()
        with patch.object(self.archive.files, "append", side_effect=OSError):
            await self.archive.async_refresh(NOW)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        restarted = self.restart()
        await restarted.async_refresh(NOW)
        self.assertEqual(restarted.diagnostics["month_count"], 2)
        self.assertEqual(self.target.read_bytes().count(b"2026-12"), 1)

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
        with self.assertRaises(ArchiveError):
            await self.archive.async_action("migrate_archive", MIGRATE | {"layout": {}})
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
                await self.archive.async_action(
                    "migrate_archive", args | {"layout": LAYOUT}
                )
        self.assertFalse(self.target.exists())
        args = {"confirm_stopped": True, "retired": True}
        await self.archive.async_action("migrate_archive", args | {"layout": LAYOUT})
        await self.archive.async_action("enable_archive", args)
        await self.archive.async_refresh(NOW)
        self.assertEqual(self.archive.diagnostics["month_count"], 2)
