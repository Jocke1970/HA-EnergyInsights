"""Synthetic Nord Pool responses through HA's service registry and the CE ledger."""

import json
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.energy_insights import price_recovery as recovery
from custom_components.energy_insights.contracts import (
    ContractHistory,
    record_from_form,
)
from custom_components.energy_insights.cost_history import CostHistory
from custom_components.energy_insights.sensor import EnergyInsightsStatisticsSensor

TZ = ZoneInfo("Europe/Stockholm")
DEC = datetime(2026, 12, 1, tzinfo=TZ)
NOV = DEC.replace(month=11)
NOW = datetime(2027, 1, 4, tzinfo=TZ)
METER = "sensor.test_meter"
PRICE = "sensor.test_area"
ATTRS = {
    "region": "SE3",
    "currency": "SEK",
    "raw_today": [],
    "unit_of_measurement": "SEK/kWh",
    "additional_costs_current_hour": 0,
    "device_class": "monetary",
    "state_class": "total",
}


def daily(start, rates):
    rows = []
    for index, value in enumerate(rates):
        stamp = (start.date() + timedelta(days=index)).isoformat()
        rows.append(
            {
                "deliveryStart": stamp,
                "deliveryEnd": stamp,
                "averagePerArea": {"SE3": value},
            }
        )
    return {
        "currency": "SEK",
        "multiAreaDailyAggregates": rows,
        "multiAreaMonthlyAggregates": [{"averagePerArea": {"SE3": 999999}}],
    }


def hourly(start, rates):
    def instant(i):
        return (start.astimezone(UTC) + timedelta(minutes=i * 15)).isoformat()

    return {
        "multiAreaEntries": [
            {
                "deliveryStart": instant(i),
                "deliveryEnd": instant(i + 1),
                "entryPerArea": {"SE3": rate},
            }
            for i, rate in enumerate(rates)
        ]
    }


def meter(start, end, total="274.13"):
    # Synthetic adjacent sums with a single load, including the preceding baseline.
    return [
        {"start": t, "sum": total if t >= start.timestamp() else 0}
        for t in range(int(start.timestamp()) - 300, int(end.timestamp()), 300)
    ]


def terms():
    history = ContractHistory()
    for name, data in (
        (
            "retail",
            {
                "price_model": "monthly_average_spot",
                "price_entity": PRICE,
                "vat_basis": "excluded",
                "price_vat_basis": "included",
                "markup_sek_kwh": ".07",
                "variable_mode": "dated",
                "variable_sek_kwh": ".0445",
                "monthly_fee_sek": "0",
            },
        ),
        (
            "grid",
            {
                "transfer_sek_kwh": ".356",
                "monthly_fee_sek": "0",
                "vat_basis": "excluded",
                "demand_charge_applies": "no",
            },
        ),
        ("billing", {"mode": "direct"}),
        ("tax", {"tax_mode": "standard"}),
    ):
        history = history.append(
            record_from_form(name, dict(data, effective_from="2026-01-01"))
        )
    return history.to_dict()


class RecoveryFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config_entries.async_initialize()
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        await er.async_load(self.hass, load_empty=True)
        self.hass.states.async_set(PRICE, "1.86", ATTRS)
        self.entry = SimpleNamespace(
            entry_id="fixture",
            data={
                "contract_history": terms(),
                "energy_total": METER,
                "cost_engine": True,
                "price_net": "sensor.other_net",
            },
        )
        self.calls = []
        self.responses = {}

        async def service(call):
            self.calls.append((call.service, dict(call.data)))
            result = self.responses[call.service]
            if isinstance(result, Exception):
                raise result
            return result

        for action in ("daily", "monthly", "hourly"):
            self.hass.services.async_register(
                "nordpool", action, service, supports_response=SupportsResponse.ONLY
            )
        self.stats = {}
        self.ledger = self.new_ledger()

    def new_ledger(self):
        async def read(sources, start, end, period, *args):
            if period != "5minute":
                return {}
            return {k: v for k, v in self.stats.items() if k in sources}

        ledger = CostHistory(self.hass, self.entry, AsyncMock(side_effect=read))
        ledger._units = AsyncMock(
            side_effect=lambda sources: {
                k: "kWh" if k == METER else "SEK/kWh" for k in sources
            }
        )
        return ledger


class RecoveryTests(RecoveryFixture):
    async def test_november_full_recovery_and_persistent_revision(self):
        self.responses["daily"] = daily(NOV, [1850] * 29 + [1889.82])
        self.responses["daily"]["multiAreaMonthlyAggregates"][0]["averagePerArea"][
            "SE3"
        ] = 1851.33
        self.stats[METER] = meter(NOV, DEC)
        result = await self.ledger.async_period(NOV, DEC, NOW)
        self.assertEqual(
            self.calls, [("daily", {"year": "2026", "area": "SE3", "currency": "SEK"})]
        )
        self.assertEqual(self.ledger.statistics.await_args_list[0].args[0], {METER})
        self.assertEqual(result["status"], "estimated")
        self.assertEqual(result["total_sek"], 918.96)
        self.assertEqual(result["coverage_percent"], 100)
        self.assertEqual(result["area_price_sources"], ["nordpool_daily"])
        self.assertEqual(
            result["monthly_average_net_sek_kwh"]["2026-11:" + PRICE], 1.851327
        )
        facts = [row["areas"][PRICE] for row in self.ledger.records.values()]
        price = sum(D(f["weighted"]) for f in facts) / sum(f["seconds"] for f in facts)
        self.assertEqual(round(price, 10), D("1.8513273333"))
        self.assertEqual(round(price, 5), D("1.85133"))
        self.assertEqual(
            self.ledger.diagnostics["sources"][PRICE]["coverage_percent"],
            {"nordpool_daily": 100},
        )
        self.assertIn(
            "price_recovery", EnergyInsightsStatisticsSensor._unrecorded_attributes
        )
        json.dumps(self.ledger.diagnostics)
        self.stats.clear()
        restarted = self.new_ledger()
        self.assertEqual(await restarted.async_period(NOV, DEC, NOW), result)
        restarted.statistics.assert_not_awaited()
        self.assertEqual(restarted.diagnostics["cache_hits"]["ledger"], 30)
        self.entry.data["cost_revisions"] = {"2026-11": 1}
        self.entry.data["contract_history"]["retail"][0]["price_vat_basis"] = "excluded"
        updated = await restarted.async_period(NOV, DEC, NOW)
        self.assertEqual(updated["total_sek"], 918.96)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(restarted.records), 60)
        for key, row in self.ledger.records.items():
            self.assertEqual(restarted.records[key], row)

    async def test_december_closed_days_and_open_cutoff(self):
        self.responses["daily"] = daily(DEC, [1850] * 13 + [1710.29, 1490.04, 99999])
        day = DEC.replace(day=15)
        self.stats[METER] = meter(DEC, day + timedelta(hours=1))
        first = await self.ledger.async_period(DEC, day, day + timedelta(minutes=26))
        self.assertEqual(
            first["monthly_average_net_sek_kwh"]["2026-12:" + PRICE], 1.840021
        )
        facts = [r["areas"][PRICE] for r in self.ledger.records.values()]
        self.assertEqual(
            round(sum(D(f["weighted"]) for f in facts) / (14 * 86400), 10),
            D("1.8400207143"),
        )
        self.responses["hourly"] = hourly(day, [-1000, 2000] + [99999] * 94)
        now = day + timedelta(minutes=26)
        result = await self.ledger.async_period(DEC, DEC.replace(day=31), now)
        # 15 minutes at -1, then only five minutes of the next price.
        self.assertEqual(result["as_of"], (day + timedelta(minutes=20)).isoformat())
        self.assertEqual(
            result["monthly_average_net_sek_kwh"]["2026-12:" + PRICE],
            round(
                (1.840020714285714 * 14 * 86400 - 900 + 600) / (14 * 86400 + 1200), 6
            ),
        )
        self.assertEqual(
            self.ledger.diagnostics["sources"][PRICE]["seconds"],
            {"nordpool_daily": 14 * 86400, "nordpool_hourly": 1200},
        )
        self.assertEqual(
            self.calls[-1],
            ("hourly", {"area": "SE3", "date": "2026-12-15", "currency": "SEK"}),
        )
        await self.ledger.async_period(
            DEC, DEC.replace(day=31), now + timedelta(minutes=5)
        )
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.ledger.diagnostics["cache_hits"]["hourly"], 1)

    async def test_december_quarters_and_daily_rounding(self):
        periods = recovery._parse(
            hourly(DEC, [1400] * 95 + [2321.5]), "hourly", "SE3", "2026-12-01"
        )
        self.assertEqual(len(periods), 96)
        mean = sum(p.value for p in periods) / 96
        self.assertEqual(round(mean, 10), D("1.4095989583"))
        self.assertEqual(round(mean, 5), D("1.40960"))
        self.assertEqual(
            recovery._parse(daily(DEC, [1409.60]), "daily", "SE3", "2026")[
                "2026-12-01"
            ],
            round(mean, 5),
        )

    async def test_mixed_recorder_gross_and_net_service_without_overlap(self):
        end = DEC + timedelta(days=2)
        self.stats[METER] = meter(DEC, end)
        self.stats[PRICE] = [
            {"start": r["start"], "state": "1.25"} for r in self.stats[METER]
        ]
        self.responses["daily"] = daily(DEC, [1490.04])
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(
            result["monthly_average_net_sek_kwh"]["2026-12:" + PRICE], 1.24502
        )
        self.assertEqual(result["area_price_sources"], ["nordpool_daily", "recorder"])
        diag = self.ledger.diagnostics
        self.assertEqual(
            diag["sources"][PRICE]["coverage_percent"],
            {"recorder": 50, "nordpool_daily": 50},
        )
        self.assertEqual(diag["sources"][PRICE]["sensor_vat"], ["included"])
        self.assertEqual(diag["service_input"]["vat_basis"], "excluded")
        self.assertEqual(diag["rejected"], {"daily.missing_date": 1})
        self.assertEqual(
            D(self.ledger.records["2026-12-01@0"]["areas"][PRICE]["weighted"])
            / 86400
            * D("1.25"),
            D("1.86255"),
        )

    async def test_registered_source_and_conflicting_region(self):
        item = SimpleNamespace(platform="nordpool", config_entry_id="retail")
        self.hass.config_entries = SimpleNamespace(
            async_get_entry=lambda key: SimpleNamespace(
                domain="nordpool",
                data={
                    "region": "SE3",
                    "currency": "SEK",
                    "VAT": True,
                    "additional_costs": "{{ 0.0 | float }}",
                },
            )
        )
        with patch.object(er.async_get(self.hass), "async_get", return_value=item):
            self.assertEqual(recovery.sensor_area(self.hass, PRICE), "SE3")
            self.hass.states.async_set(PRICE, "1", dict(ATTRS, region="SE4"))
            with self.assertRaisesRegex(ValueError, "sensor_area"):
                recovery.sensor_area(self.hass, PRICE)
            item.platform = "other"
            with self.assertRaisesRegex(ValueError, "other_platform"):
                recovery.sensor_area(self.hass, PRICE)

    async def test_yearly_cache_and_market_day_lengths(self):
        adapter = self.ledger.recovery
        for month, day, hours in [(3, 29, 23), (10, 25, 25)]:
            first = DEC.replace(month=month, day=day)
            if month == 3:
                response = daily(first, [1000])
                response["multiAreaDailyAggregates"] += daily(
                    DEC.replace(month=10, day=25), [2000]
                )["multiAreaDailyAggregates"]
                self.responses["daily"] = response
            adapter.reset()
            fact = await adapter.integral(
                PRICE, first.date(), TZ, int(NOW.timestamp()), NOW.date()
            )
            self.assertEqual(fact["seconds"], hours * 3600)
            self.assertEqual(
                D(fact["weighted"]), hours * 3600 * (1 if month == 3 else 2)
            )
        self.assertEqual(len(self.calls), 1)
        self.responses["daily"] = daily(NOW.replace(day=1), [0])
        zero = await adapter.integral(
            PRICE, date(2027, 1, 1), TZ, int(NOW.timestamp()), NOW.date()
        )
        self.assertEqual(D(zero["weighted"]), 0)
        self.assertEqual([d["year"] for _, d in self.calls], ["2026", "2027"])
        self.assertIsNone(
            await adapter.integral(
                PRICE, date(2027, 1, 1), UTC, int(NOW.timestamp()), NOW.date()
            )
        )

    async def test_gap_diagnostics_and_retry(self):
        end = DEC + timedelta(days=1)
        self.stats[METER] = meter(DEC, end)
        del self.stats[METER][1]
        self.responses["daily"] = daily(DEC, [1490.04])
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertIsNone(result["total_sek"])
        self.assertEqual(result["issues"], ["energy_gap"])
        self.assertEqual(
            result["monthly_average_net_sek_kwh"]["2026-12:" + PRICE], 1.49004
        )
        self.assertEqual(
            self.ledger.diagnostics["energy_gaps"]["periods"],
            [[DEC.isoformat(), (DEC + timedelta(minutes=10)).isoformat()]],
        )
        self.stats[METER] = meter(DEC, end)
        restored = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(restored["energy_coverage_percent"], 100)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNotNone(restored["total_sek"])

    async def test_midnight_meter_gap_with_full_area_prices(self):
        """One missing boundary sum invalidates the increments on both sides."""
        midnight = DEC.replace(day=10)
        boundary = int(midnight.timestamp())
        now = DEC.replace(day=15, hour=22, minute=20)
        end = DEC.replace(day=31)
        self.responses["daily"] = daily(DEC, [1819.74] * 14)
        self.responses["hourly"] = hourly(DEC.replace(day=15), [1819.74] * 96)
        restore_hour = False

        async def read(sources, start, stop, period, *args):
            step = 300 if period == "5minute" else 3600
            # A synthetic meter gains 0.01 kWh every five minutes.
            return {
                METER: [
                    {"start": t, "sum": 100 + (t + step - int(DEC.timestamp())) / 30000}
                    for t in range(int(start.timestamp()), int(stop.timestamp()), step)
                    if t + step != boundary or (restore_hour and step == 3600)
                ]
            }

        self.ledger.statistics = read
        result = await self.ledger.async_period(DEC, end, now)
        diag = self.ledger.diagnostics
        self.assertEqual(result["issues"], ["energy_gap"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["energy_coverage_percent"], 99.95)
        self.assertIsNone(result["total_sek"])
        self.assertEqual(
            diag["energy_gaps"]["periods"],
            [["2026-12-09T23:55:00+01:00", "2026-12-10T00:05:00+01:00"]],
        )
        self.assertEqual(
            diag["sources"][PRICE]["coverage_percent"],
            {"nordpool_daily": 93.79, "nordpool_hourly": 6.21},
        )
        self.assertEqual(diag["calls"], {"daily": 1, "hourly": 1})

        # Restoring only the hourly sum must replace both partial hours once.
        restore_hour = True
        restored = await self.ledger.async_period(DEC, end, now)
        self.assertEqual(restored["energy_coverage_percent"], 100)
        self.assertEqual(restored["measured_kwh"], 42.99)
        self.assertEqual(restored["issues"], [])
        self.assertEqual(restored["total_sek"], 142.42)
        self.assertEqual(self.ledger.diagnostics["energy_gaps"]["count"], 0)

    async def test_midnight_recovery_restart_and_changed_revision(self):
        end = DEC.replace(day=4)
        boundary = int(DEC.replace(day=2).timestamp())
        self.responses["daily"] = daily(DEC, [1500] * 3)
        rows = self.stats[METER] = []
        for i, t in enumerate(
            range(int(DEC.timestamp()) - 300, int(end.timestamp()), 300)
        ):
            if t + 300 != boundary:
                rows.append({"start": t, "sum": i / 100, "state": 100 + i / 100})
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertIn("last_reset", self.ledger.statistics.await_args_list[0].args[4])
        self.assertEqual(result["measured_kwh"], 8.64)
        self.assertEqual(result["status"], "estimated")
        self.assertIn("energy_split", result["estimates"])
        self.assertEqual(result["energy_coverage_percent"], 100)
        self.assertEqual(result["issues"], [])
        self.assertIsNotNone(result["total_sek"])
        diag = self.ledger.diagnostics
        self.assertEqual(diag["sources"][PRICE]["price_coverage_percent"], 100)
        self.assertEqual(diag["energy_gaps"]["count"], 0)
        repair = diag["energy_recovery"]
        self.assertEqual(repair["count"], 1)
        self.assertEqual(D(repair["recovered_kwh"]), D(".02"))
        self.assertEqual(repair["periods"][0]["method"], "recorder_sum_delta")
        self.assertTrue(repair["periods"][0]["timing_estimated"])
        self.stats.clear()
        restarted = self.new_ledger()
        self.assertEqual(await restarted.async_period(DEC, end, NOW), result)
        restarted.statistics.assert_not_awaited()
        self.assertEqual(restarted.diagnostics["energy_recovery"], repair)
        self.entry.data["cost_revisions"] = {"2026-12": 1}
        grid = self.entry.data["contract_history"]["grid"]
        grid.append(dict(grid[0], effective_from="2026-12-02", transfer_sek_kwh="0.7"))
        self.stats[METER] = rows
        changed = await restarted.async_period(DEC, end, NOW)
        self.assertIsNone(changed["total_sek"])
        self.assertIn("energy_gap", changed["issues"])
        self.assertEqual(restarted.diagnostics["energy_recovery"]["count"], 0)
        for key, row in self.ledger.records.items():
            self.assertEqual(restarted.records[key], row)

    async def test_november_rollover_is_sparse_until_selected(self):
        now = DEC + timedelta(hours=1)
        self.stats[METER] = meter(NOV, now)
        self.responses["daily"] = daily(NOV, [1500] * 30)
        self.responses["hourly"] = hourly(DEC, [1500] * 96)
        await self.ledger.async_period(DEC, now, now)
        november = (await self.ledger.async_months(now, "2026-11"))[0]
        self.assertEqual(november["month"], "2026-11")
        self.assertEqual(november["stored_days"], 1)
        self.assertEqual(november["expected_days"], 30)
        self.assertEqual(november["coverage_percent"], 3.33)
        original = self.ledger.records["2026-11-30@0"].copy()
        result = await self.ledger.async_period(NOV, DEC, now)
        self.assertEqual(result["coverage_percent"], 100)
        self.assertEqual(self.ledger.records["2026-11-30@0"], original)
        self.assertEqual(len(self.ledger.records), 30)
        self.assertEqual(
            (await self.ledger.async_months(now, "2026-11"))[0]["coverage_percent"], 100
        )
        previous = dict(self.ledger.records)
        self.entry.data["cost_revisions"] = {"2026-11": 1}
        await self.ledger.async_period(NOV, DEC, now)
        self.assertEqual(len(self.ledger.records), 60)
        for key, value in previous.items():
            self.assertEqual(self.ledger.records[key], value)

    async def test_open_day_keeps_midnight_pair_retryable_until_closed(self):
        midnight = DEC + timedelta(days=1)
        end = midnight + timedelta(days=1)
        self.responses["daily"] = daily(DEC, [1500] * 2)
        self.responses["hourly"] = hourly(midnight, [1500] * 96)
        self.stats[METER] = [
            {
                "start": t,
                "sum": None if t + 300 == midnight.timestamp() else i / 100,
                "state": 100 + i / 100,
            }
            for i, t in enumerate(
                range(int(DEC.timestamp()) - 300, int(end.timestamp()), 300)
            )
        ]
        for minutes in (10, 15):
            result = await self.ledger.async_period(
                DEC, end, midnight + timedelta(minutes=minutes)
            )
            self.assertEqual(result["measured_kwh"], (287 + minutes // 5) / 100)
            self.assertEqual(result["energy_coverage_percent"], 100)
            self.assertIn("energy_split", result["estimates"])
            self.assertNotIn("2026-12-01@0", self.ledger.records)
        final = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(final["measured_kwh"], 5.76)
        self.assertEqual(len(self.ledger.records), 2)

    async def test_spot_coverage_is_independent_of_meter_gaps(self):
        end = DEC + timedelta(days=1)
        self.entry.data["contract_history"]["retail"][0]["price_model"] = "spot"
        self.stats[METER] = meter(DEC, end)
        self.stats[PRICE] = [
            {"start": row["start"], "mean": "1.0", "min": 1, "max": 1}
            for row in self.stats[METER][1:145]
        ]
        del self.stats[METER][-10]
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(self.ledger.diagnostics["spot_coverage_percent"], 50)
        self.assertEqual(self.ledger.diagnostics["spot_gaps"]["count"], 1)
        self.assertGreater(result["energy_coverage_percent"], 99)
        self.assertIn("energy_gap", result["issues"])
        self.assertEqual(self.ledger.diagnostics["energy_recovery"]["count"], 0)

    async def test_timeout_backoff_and_retry(self):
        end = DEC + timedelta(days=1)
        self.stats[METER] = meter(DEC, end)
        self.responses["daily"] = TimeoutError()
        with patch.object(recovery, "monotonic", return_value=10):
            result = await self.ledger.async_period(DEC, end, NOW)
            self.assertEqual(result["issues"], ["price_gap"])
            self.assertEqual(self.ledger.diagnostics["rejected"], {"daily.timeout": 1})
            self.assertEqual(
                self.ledger.diagnostics["sources"][PRICE]["missing"]["periods"],
                [[DEC.isoformat(), end.isoformat()]],
            )
            await self.ledger.async_period(DEC, end, NOW)
            self.assertEqual(self.ledger.diagnostics["cache_hits"]["backoff"], 1)
            self.assertEqual(len(self.calls), 1)
        self.responses["daily"] = daily(DEC, [1000])
        with patch.object(recovery, "monotonic", return_value=1000):
            result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(result["coverage_percent"], 100)

    async def test_spot_never_uses_daily_aggregates(self):
        self.entry.data["contract_history"]["retail"][0].update(
            price_model="spot", variable_mode=None, variable_sek_kwh=None
        )
        end = DEC + timedelta(days=1)
        self.stats[METER] = meter(DEC, end)
        self.responses["daily"] = daily(DEC, [1000])
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(self.calls, [])
        self.assertIn("price_gap", result["issues"])
        self.assertIsNone(result["total_sek"])

    async def test_invalid_responses_reject_without_guessing(self):
        for meta, reason in [
            ({"currency": "EUR"}, "currency"),
            ({"unit": "SEK/kWh"}, "unit"),
            ({"vatIncluded": True}, "vat_basis"),
            ({"area": "SE1"}, "area"),
            ({"multiAreaDailyAggregates": []}, "response_shape"),
        ]:
            with self.subTest(meta=meta), self.assertRaisesRegex(ValueError, reason):
                recovery._parse(daily(DEC, [1490.04]) | meta, "daily", "SE3", "2026")
        rows = daily(DEC, [1, 2, "NaN"])
        entries = rows["multiAreaDailyAggregates"]
        entries[0]["averagePerArea"] = {"SE1": 1}
        entries[1]["deliveryEnd"] = "2026-12-03"
        entries.extend(daily(DEC.replace(day=4), [2])["multiAreaDailyAggregates"])
        entries.extend(daily(DEC.replace(day=4), [3])["multiAreaDailyAggregates"])
        self.assertEqual(
            recovery._parse(rows, "daily", "SE3", "2026"),
            {
                "2026-12-01": "area",
                "2026-12-02": "delivery_date",
                "2026-12-03": "invalid_price",
                "2026-12-04": "conflicting_dates",
            },
        )
        payload = hourly(DEC, [0])
        payload["multiAreaEntries"] += hourly(DEC, [1])["multiAreaEntries"]
        with self.assertRaisesRegex(ValueError, "overlap"):
            recovery._parse(payload, "hourly", "SE3", "2026-12-01")

    async def test_daily_malformed_with_complete_recorder(self):
        end = DEC + timedelta(days=1)
        self.stats[METER] = meter(DEC, end)
        self.stats[PRICE] = [
            {"start": r["start"], "state": "1.25"} for r in self.stats[METER]
        ]
        self.responses["daily"] = daily(DEC, [1000]) | {"currency": "EUR"}
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(result["monthly_average_net_sek_kwh"], {"2026-12:" + PRICE: 1})
        self.assertEqual(result["area_price_sources"], ["recorder"])
        self.assertEqual(self.ledger.diagnostics["rejected"], {"daily.currency": 1})

    async def test_incomplete_intervals_reject_then_use_recorder(self):
        now = DEC + timedelta(minutes=36)
        end = DEC + timedelta(days=1)
        self.entry.data["contract_history"]["retail"][0]["effective_from"] = (
            "2026-12-01"
        )
        self.responses["hourly"] = hourly(DEC, [10000])
        self.stats[METER] = meter(DEC, now)
        self.stats[PRICE] = [
            {"start": r["start"], "state": "-1.25"} for r in self.stats[METER]
        ]
        result = await self.ledger.async_period(DEC, end, now)
        self.assertEqual(
            result["monthly_average_net_sek_kwh"], {"2026-12:" + PRICE: -1}
        )
        self.assertEqual(self.ledger.diagnostics["rejected"], {"hourly.coverage": 1})
        self.assertEqual(
            self.ledger.diagnostics["sources"][PRICE]["seconds"], {"recorder": 1800}
        )
        self.assertFalse(self.ledger.records)

    async def test_recover_partial_recorder_day_after_restart(self):
        self.hass.services.async_remove("nordpool", "daily")
        end = DEC + timedelta(days=1)
        self.stats[METER] = meter(DEC, end)
        self.stats[PRICE] = [
            {"start": r["start"], "state": "1.25"} for r in self.stats[METER][1:145]
        ]
        first = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(first["coverage_percent"], 50)
        self.assertEqual(first["issues"], ["price_gap"])
        self.assertEqual(
            self.ledger.diagnostics["rejected"], {"daily.service_unavailable": 1}
        )
        self.stats.clear()
        restarted = self.new_ledger()

        async def service(call):
            return daily(DEC, [1490.04])

        self.hass.services.async_register(
            "nordpool", "daily", service, supports_response=SupportsResponse.ONLY
        )
        result = await restarted.async_period(DEC, end, NOW)
        self.assertEqual(result["coverage_percent"], 100)
        self.assertEqual(result["measured_kwh"], 274.13)
        self.assertEqual(
            result["monthly_average_net_sek_kwh"], {"2026-12:" + PRICE: 1.49004}
        )
        self.assertIsNotNone(result["total_sek"])

    async def test_non_overlapping_gaps_are_both_counted(self):
        end = DEC + timedelta(days=1)
        rows = meter(DEC, end)
        self.stats[PRICE] = [
            {"start": r["start"], "state": "1.25"} for r in rows[1:145]
        ]
        self.stats[METER] = rows[145:]
        self.responses["daily"] = {
            "multiAreaMonthlyAggregates": [{"averagePerArea": {"SE3": 1000}}]
        }
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(result["coverage_percent"], 0)
        self.assertCountEqual(result["issues"], ["energy_gap", "price_gap"])
        self.assertIsNone(result["total_sek"])

    async def test_bad_sensor_metadata_does_not_trigger_service(self):
        for attrs, reason in [
            ({"currency": "EUR"}, "sensor_currency"),
            ({"unit_of_measurement": "USD/MWh"}, "sensor_unit"),
            ({"additional_costs_current_hour": 0.1}, "sensor_additions"),
            ({"region": None}, "sensor_area"),
        ]:
            with self.subTest(attrs=attrs):
                self.hass.states.async_set(PRICE, "1.23", ATTRS | attrs)
                with self.assertRaisesRegex(ValueError, reason):
                    recovery.sensor_area(self.hass, PRICE)
        self.assertFalse(self.calls)

    async def test_changed_region_invalidates_stored_price(self):
        end = DEC + timedelta(days=1)
        self.stats[METER] = meter(DEC, end)
        self.responses["daily"] = daily(DEC, [1000])
        await self.ledger.async_period(DEC, end, NOW)
        self.hass.states.async_set(PRICE, "1.23", dict(ATTRS, region="SE4"))
        self.responses["daily"]["multiAreaDailyAggregates"][0]["averagePerArea"] = {
            "SE4": 2000
        }
        self.stats.clear()
        result = await self.new_ledger().async_period(DEC, end, NOW)
        self.assertEqual(self.calls[-1][1]["area"], "SE4")
        self.assertEqual(result["monthly_average_net_sek_kwh"], {"2026-12:" + PRICE: 2})

    async def test_conflicting_legacy_vat_allows_raw_daily(self):
        end = DEC + timedelta(days=1)
        self.ledger.price_cache = (
            PRICE,
            {
                "2026-12-01": {
                    "integral": {
                        "start": int(DEC.timestamp()),
                        "seconds": 86400,
                        "weighted": "864000",
                        "origin": "nordpool",
                        "vat_basis": "excluded",
                    }
                }
            },
        )
        self.stats[METER] = meter(DEC, end)
        self.responses["daily"] = daily(DEC, [1490.04])
        result = await self.ledger.async_period(DEC, end, NOW)
        self.assertEqual(
            result["monthly_average_net_sek_kwh"], {"2026-12:" + PRICE: 1.49004}
        )
        self.assertEqual(
            self.ledger.diagnostics["rejected"], {"incompatible_extrema": 1}
        )
