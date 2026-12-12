"""Price records follow the current local year, independent of the energy period."""

import unittest
from datetime import datetime
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.energy_insights.coordinator import EnergyInsightsCoordinator
from custom_components.energy_insights.sensor import EnergyInsightsStatisticsSensor

TZ = ZoneInfo("Europe/Stockholm")
DEC = datetime(2026, 12, 12, 16, 11, tzinfo=TZ)
SOURCE = "sensor.prices"


def reading(stamp, **data):
    return {
        "start": datetime.fromisoformat(stamp).replace(tzinfo=TZ).timestamp(),
        **data,
    }


def cache_day(day, value):
    return {
        "low": value,
        "high": value,
        "low_time": day + " 22:00",
        "high_time": day + " 22:00",
    }


class PriceHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.entry = SimpleNamespace(
            entry_id="test",
            options={},
            async_on_unload=lambda callback: None,
            data={
                "energy_total": "sensor.energy",
                "power": "sensor.power",
                "price_net": SOURCE,
                "history_start": "2026-09-01",
            },
        )

    async def attributes(self, period, *, now=DEC, rows=(), cache=None):
        with (
            patch.object(dt_util, "DEFAULT_TIME_ZONE", TZ),
            patch.object(dt_util, "now", return_value=now),
        ):
            coordinator = EnergyInsightsCoordinator(self.hass, self.entry)
            coordinator.selected_period = period
            coordinator._statistics = AsyncMock(return_value={SOURCE: rows})
            config = {
                "area": "SE3",
                "currency": "SEK",
                "vat_rate": 0.25,
                "divisor": 1000,
                "price_in_cents": False,
                "precision": 3,
            }
            coordinator._price_days = cache or {}
            coordinator._ensure_price_cache = AsyncMock()
            with patch.object(
                coordinator,
                "_nordpool_config",
                return_value=config if cache is not None else None,
            ):
                coordinator.data = await coordinator._async_update_data()
            return EnergyInsightsStatisticsSensor.extra_state_attributes.fget(
                SimpleNamespace(coordinator=coordinator)
            )

    async def test_december_and_year_share_real_cache_start(self):
        days = {
            "2026-08-31": -9,
            "2026-09-01": 0,
            "2026-10-05": -0.07,
            "2026-12-01": 0.2,
            "2026-12-13": -10,
        }
        cache = {k: cache_day(k, v) for k, v in days.items()}
        for period in ("2026-12", "2026", "2026-09"):
            data = await self.attributes(period, cache=cache)
            self.assertEqual(data["price_records_source"], "nordpool_quarter_hour")
            self.assertEqual(data["price_history_start"], "2026-09-01")
            self.assertEqual(data["price_record_days"], 3)
            self.assertEqual(data["price_low_year_time"], "2026-10-05 22:00")
            self.assertEqual(data["price_low_year_sek_kwh"], -0.07)
            self.assertEqual(data["price_low_month_sek_kwh"], 0.2)

    async def test_recorder_gaps_and_empty_buckets(self):
        rows = [
            reading("2026-12-12T17:00", state=-2),
            reading("2026-12-01", mean=0.1),
            reading("2026-10-05T22:00", min=-0.07, max=0.4),
            reading("2026-10-05T23:00", state=0),
            reading("2026-09-01", state=None),
            reading("2026-09-02", mean=float("nan")),
            reading("2026-08-31", state=-3),
        ]
        data = await self.attributes("2026-12", rows=rows)
        self.assertEqual(data["price_window_start"], "2026-09-01")
        self.assertEqual(data["price_history_start"], "2026-10-05")
        self.assertEqual(data["price_record_days"], 2)
        self.assertEqual(data["price_low_month_sek_kwh"], 0.1)
        self.assertEqual(data["price_low_year_time"], "2026-10-05 22:00")
        self.assertIsNone(
            (await self.attributes("2026", rows=[]))["price_history_start"]
        )

    async def test_local_year_rollover_with_previous_energy_period(self):
        now = datetime(2027, 1, 1, 0, 20, tzinfo=TZ)
        self.hass.states.async_set(
            SOURCE,
            "0",
            {
                "raw_today": [
                    {"start": "2026-12-31T23:45:00+01:00", "value": -99},
                    {"start": "2026-12-31T23:00:00Z", "value": 0},
                    {"start": "2027-01-01T00:30:00+01:00", "value": -88},
                ]
            },
        )
        for inputs in [
            {"cache": {"2026-12-31": cache_day("2026-12-31", -5)}},
            {
                "rows": [
                    reading("2026-12-31T23:00", state=-3),
                    reading("2027-01-01", state=0),
                ]
            },
        ]:
            data = await self.attributes("2026-12", now=now, **inputs)
            self.assertEqual(data["history_start"], "2026-09-01")
            self.assertEqual(data["price_window_start"], "2027-01-01")
            self.assertEqual(data["price_history_start"], "2027-01-01")
            self.assertEqual(data["price_record_days"], 1)
            self.assertEqual(data["price_low_year_sek_kwh"], 0)
