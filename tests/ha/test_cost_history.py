"""HA configuration, coordinator and durable ledger checks with synthetic statistics."""

import unittest
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant import data_entry_flow
from homeassistant.core import HomeAssistant

from custom_components.energy_insights import config_flow as cf
from custom_components.energy_insights.contracts import (
    ContractHistory,
    record_from_form,
)
from custom_components.energy_insights.coordinator import EnergyInsightsCoordinator
from custom_components.energy_insights.cost_history import CostHistory
from custom_components.energy_insights.sensor import EnergyInsightsStatisticsSensor

START = datetime(2026, 12, 1, tzinfo=UTC)
END = START + timedelta(days=1)
NOW = datetime(2027, 1, 2, tzinfo=UTC)
METER = "sensor.kwh"
SPOT = "sensor.rate"
DATE = {"effective_from": "2026-12-01"}


def history():
    data = ContractHistory()
    for name, fields in [
        (
            "retail",
            {
                "price_model": "spot",
                "price_entity": SPOT,
                "vat_basis": "excluded",
                "monthly_fee_sek": "0",
                "markup_sek_kwh": "0",
            },
        ),
        (
            "grid",
            {
                "vat_basis": "included",
                "monthly_fee_sek": "0",
                "transfer_sek_kwh": "0",
                "demand_charge_applies": "no",
            },
        ),
        ("billing", {"mode": "direct"}),
        ("tax", {"tax_mode": "standard"}),
    ]:
        data = data.append(record_from_form(name, DATE | fields))
    return data


def readings(price=100):
    start = int(START.timestamp())
    return {
        METER: [{"start": start + 300 * i, "sum": i + 1} for i in range(-1, 288)],
        SPOT: [
            {"start": start + 300 * i, "mean": price, "max": price, "min": price}
            for i in range(288)
        ],
    }


class LedgerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.entry = SimpleNamespace(
            entry_id="fixture",
            async_on_unload=lambda callback: None,
            data={
                "energy_total": METER,
                "contract_history": history().to_dict(),
                "cost_engine": True,
                "power": "sensor.w",
            },
            options={},
        )

    def ledger(self, price=100):
        stats = AsyncMock(side_effect=[readings(price), {}])
        ledger = CostHistory(self.hass, self.entry, stats)
        ledger._units = AsyncMock(return_value={METER: "kWh", SPOT: "öre/kWh"})
        return ledger

    async def test_restart_finalization_and_explicit_revision(self):
        ledger = self.ledger()
        result = await ledger.async_period(START, END, NOW)
        self.assertEqual(result["status"], "calculated")
        self.assertEqual(result["total_sek"], 489.6)
        self.assertEqual(result["finalized_days"], 1)
        self.assertEqual(ledger.statistics.await_args_list[0].args[3], "5minute")
        self.assertEqual(
            ledger.statistics.await_args_list[0].args[-1], {"energy": "kWh"}
        )
        restarted = self.ledger(200)
        again = await restarted.async_period(START, END, NOW)
        self.assertEqual(result, again)
        restarted.statistics.assert_not_awaited()
        self.entry.data["cost_revisions"] = {"2026-12": 1}
        new = await restarted.async_period(START, END, NOW)
        self.assertEqual(new["total_sek"], 849.6)
        self.assertEqual(set(restarted.records), {"2026-12-01@0", "2026-12-01@1"})
        self.assertEqual(restarted.records["2026-12-01@0"]["net"]["supply"], "288.00")

    async def test_retained_day_after_statistics_purge(self):
        ledger = self.ledger()
        first = await ledger.async_period(START, END, END + timedelta(hours=1))
        self.assertEqual(first["finalized_days"], 0)
        restored = self.ledger()
        restored.statistics = AsyncMock(return_value={})
        closed = await restored.async_period(START, END, NOW)
        self.assertEqual(closed["total_sek"], first["total_sek"])
        self.assertEqual(closed["finalized_days"], 1)

    async def test_no_current_value_or_legacy_fallback(self):
        ledger = self.ledger()
        ledger.statistics = AsyncMock(return_value={})
        self.hass.states.async_set(SPOT, "10")
        self.entry.data["cost_gross_total"] = "sensor.total"
        self.hass.states.async_set("sensor.total", "999")
        result = await ledger.async_period(START, END, NOW)
        self.assertIsNone(result["total_sek"])
        self.assertEqual(result["energy_coverage_percent"], 0)
        self.assertFalse(ledger.records)
        for call in ledger.statistics.await_args_list:
            self.assertEqual(call.args[0], {METER, SPOT})

    async def test_coordinator_opt_in_is_independent(self):
        self.entry.data["current_month_cost_gross"] = "sensor.gross"
        self.hass.states.async_set("sensor.gross", "111")
        now = START + timedelta(minutes=20)
        with (
            patch("homeassistant.util.dt.now", return_value=now),
            patch.object(
                EnergyInsightsCoordinator,
                "_statistics",
                new_callable=AsyncMock,
                return_value={},
            ),
        ):
            self.entry.data["cost_engine"] = False
            legacy = EnergyInsightsCoordinator(self.hass, self.entry)
            self.assertIsNone(legacy._costs)
            legacy.data = await legacy._async_update_data()

            def attributes(coordinator):
                return EnergyInsightsStatisticsSensor.extra_state_attributes.fget(
                    SimpleNamespace(coordinator=coordinator)
                )

            self.assertNotIn("calculated_cost", attributes(legacy))
            self.assertNotIn("cost_history", attributes(legacy))
            self.assertIsNone(attributes(legacy)["energy_kwh"])
            self.entry.data["cost_engine"] = True
            coordinator = EnergyInsightsCoordinator(self.hass, self.entry)
            coordinator._costs = self.ledger()
            coordinator.data = await coordinator._async_update_data()
            attrs = attributes(coordinator)
            self.assertEqual(attrs["cost_gross_sek"], 111)
            self.assertEqual(attrs["calculated_cost"]["total_sek"], 5.1)
            self.assertEqual(attrs["cost_history"][0]["total"], 5.1)
            self.assertEqual(attrs["agreement"]["price_model"], "spot")
            self.assertEqual(attrs["current_month"], "2026-12")
            json_value = attrs["calculated_cost"]["as_of"]
            self.assertEqual(
                datetime.fromisoformat(json_value), START + timedelta(minutes=15)
            )
            self.assertEqual(
                coordinator.data.monthly_history, legacy.data.monthly_history
            )

    async def test_missing_units_are_incomplete(self):
        ledger = self.ledger()
        ledger._units = AsyncMock(return_value={METER: "W", SPOT: "EUR/MWh"})
        data = await ledger.async_period(START, END, NOW)
        self.assertIsNone(data["total_sek"])
        self.assertIn("energy_unit", data["issues"])
        self.assertIn("price_unit", data["issues"])

    async def test_ha_conditionally_hides_fields(self):
        for name, input_data, hidden in [
            (
                "retail",
                {
                    "price_model": "spot",
                    "price_entity": SPOT,
                    "fixed_price_sek_kwh": "3",
                },
                "fixed_price_sek_kwh",
            ),
            ("retail", {"price_model": "fixed", "price_entity": SPOT}, "price_entity"),
            (
                "billing",
                {"mode": "direct", "retail_fixed_percent": "20"},
                "retail_fixed_percent",
            ),
            ("tax", {"tax_mode": "regional", "tax_sek_kwh": "5"}, "tax_sek_kwh"),
        ]:
            schema, values = data_entry_flow._strip_hidden_fields(
                cf._contract_schema(name), DATE | input_data
            )
            self.assertNotIn(hidden, schema(values))

    async def test_daily_capture_with_historical_period_selected(self):
        ledger = self.ledger()
        now = END + timedelta(minutes=15)
        await ledger.async_capture_yesterday(now)
        await ledger.async_capture_yesterday(now)
        self.assertIn("2026-12-01@0", ledger.records)
        self.assertEqual(ledger.statistics.await_count, 2)

    async def test_missing_price_backfill_and_ledger_reuse(self):
        first = self.ledger()
        usage = readings()
        del usage[SPOT]
        first.statistics = AsyncMock(side_effect=[usage, {}])
        data = await first.async_period(START, END, NOW)
        self.assertIsNone(data["total_sek"])
        self.assertFalse(first.records["2026-12-01@0"]["finalized"])
        recovered = self.ledger()
        result = await recovered.async_period(START, END, NOW)
        self.assertEqual(result["total_sek"], 489.6)
        self.assertEqual(len(recovered.records), 1)
        self.assertTrue(recovered.records["2026-12-01@0"]["finalized"])

    async def test_estimated_hourly_prices_and_interrupted_recorder(self):
        ledger = self.ledger()
        hours = [
            {"start": int(START.timestamp()) + 3600 * i, "mean": 100} for i in range(24)
        ]
        fine = readings()
        del fine[SPOT]
        ledger.statistics = AsyncMock(side_effect=[fine, {SPOT: hours}])
        data = await ledger.async_period(START, END, NOW)
        self.assertEqual(data["status"], "estimated")
        self.assertEqual(data["finalized_days"], 0)
        self.assertEqual(data["total_sek"], 489.6)
        restored = self.ledger()
        restored.statistics = AsyncMock(return_value={})
        cached = await restored.async_period(START, END, NOW)
        self.assertEqual(cached["total_sek"], data["total_sek"])
        self.assertEqual(cached["status"], "estimated")

    async def test_bad_history_does_not_break_legacy(self):
        ledger = self.ledger()
        self.entry.data["contract_history"] = {"schema_version": 999}
        with self.assertLogs(
            "custom_components.energy_insights.cost_history", level="ERROR"
        ):
            result = await ledger.async_period(START, END, NOW)
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["total_sek"])
        ledger.statistics.assert_not_awaited()

    async def test_month_cache_after_restart_and_ten_years_without_queries(self):
        ledger = self.ledger()
        await ledger.async_period(START, END, NOW)
        row = ledger.records["2026-12-01@0"]
        # Replicate a synthetic UTC day to exercise grouping and cache invalidation.
        days = {}
        stamp = datetime(2017, 1, 1, tzinfo=UTC)
        while stamp < datetime(2027, 1, 1, tzinfo=UTC):
            day = stamp.date().isoformat()
            days[day + "@0"] = dict(row, day=day)
            stamp += timedelta(days=1)
        await ledger.store.async_save({"days": days})
        restarted = self.ledger()
        await restarted.async_period(START, END, NOW)
        with patch.object(
            restarted.store, "async_save", new_callable=AsyncMock
        ) as save:
            first = await restarted.async_months(NOW, "2017-01")
            self.assertEqual(len(first), 120)
            self.assertEqual(first[13]["total"], 13708.8)
            self.assertEqual(first[37]["total"], 14198.4)
            for _ in range(20):
                self.assertIs(first, await restarted.async_months(NOW, "2017-01"))
            self.entry.data["cost_revisions"] = {"2026-12": 1}
            updated = await restarted.async_months(NOW, "2017-01")
            self.assertNotIn(first[-1], updated)
            save.assert_not_awaited()
        restarted.statistics.assert_not_awaited()
        self.assertIn(
            "cost_history", EnergyInsightsStatisticsSensor._unrecorded_attributes
        )

    async def test_open_month_is_transient_and_uses_same_cutoff(self):
        ledger = self.ledger()
        now = START + timedelta(minutes=20)
        data = await ledger.async_period(START, now, now)
        months = await ledger.async_months(now, "2026-12")
        self.assertEqual(months[0]["total"], data["total_sek"])
        self.assertEqual(months[0]["average"], data["average_sek_kwh"])
        self.assertFalse(ledger.records)
        self.assertEqual(ledger.statistics.await_count, 2)

    async def test_unavailable_month_summary_preserves_meter_and_period(self):
        self.entry.data["current_month_energy"] = "sensor.month"
        self.hass.states.async_set("sensor.month", "0")
        with (
            patch(
                "homeassistant.util.dt.now", return_value=START + timedelta(minutes=20)
            ),
            patch.object(
                EnergyInsightsCoordinator,
                "_statistics",
                new_callable=AsyncMock,
                return_value={},
            ),
            self.assertLogs(
                "custom_components.energy_insights.coordinator", level="ERROR"
            ),
        ):
            coordinator = EnergyInsightsCoordinator(self.hass, self.entry)
            coordinator._costs = self.ledger()
            coordinator._costs.async_months = AsyncMock(
                side_effect=ValueError("Invalid archive")
            )
            data = await coordinator._async_update_data()
        self.assertEqual(data.energy_kwh, 0)
        self.assertEqual(
            data.energy_as_of,
            self.hass.states.get("sensor.month").last_updated.isoformat(),
        )
        self.assertIsNone(data.cost_history)
        self.assertTrue(data.calculated_cost["history_error"])
        self.assertEqual(data.calculated_cost["total_sek"], 5.1)

    def automatic(self):
        self.entry.data["contract_history"]["retail"][0].update(
            price_model="monthly_average_spot",
            variable_mode="dated",
            variable_sek_kwh="0",
        )

    async def test_monthly_restart_revision_and_purged_recorder(self):
        self.automatic()
        ledger = self.ledger()
        out = await ledger.async_period(START, END, NOW)
        self.assertEqual(out["status"], "estimated")
        self.assertEqual(out["total_sek"], 489.6)
        again = self.ledger()
        self.assertEqual(await again.async_period(START, END, NOW), out)
        again.statistics.assert_not_awaited()
        self.entry.data["cost_revisions"] = {"2026-12": 1}
        self.entry.data["contract_history"]["monthly"] = [
            dict(DATE, invoiced_sek_kwh=".50", invoiced_variable_sek_kwh="0.14")
        ]
        again.statistics = AsyncMock(return_value={})
        settled = await again.async_period(START, END, NOW)
        self.assertEqual(settled["status"], "calculated")
        self.assertEqual(settled["total_sek"], 360)
        self.assertEqual(settled["monthly_rate_status"], ["invoiced"])
        self.assertEqual(again.records["2026-12-01@0"]["average_source"], SPOT)
        self.assertEqual(
            again.records["2026-12-01@1"]["variable_cost_source"], "invoiced"
        )

    async def test_area_cache_exact_source_and_time_only(self):
        self.automatic()
        ledger = self.ledger()
        integral = {
            "start": int(START.timestamp()),
            "seconds": 86400,
            "weighted": "-43200",
            "origin": "nordpool",
        }
        ledger.price_cache = (SPOT, {"2026-12-01": {"integral": integral}})
        ledger.statistics = AsyncMock(side_effect=[{METER: readings()[METER]}, {}])
        out = await ledger.async_period(START, END, NOW)
        self.assertEqual(
            out["monthly_average_net_sek_kwh"], {"2026-12:sensor.rate": -0.5}
        )
        self.assertEqual(ledger.statistics.await_args_list[0].args[0], {METER})
        self.assertEqual(out["total_sek"], -50.4)
        self.assertEqual(
            ledger.records["2026-12-01@0"]["areas"][SPOT]["origin"], "nordpool"
        )

    async def test_nordpool_cache_rejects_missing_delivery(self):
        config = {
            "currency": "SEK",
            "area": "SE3",
            "divisor": 1000,
            "precision": 3,
            "price_in_cents": False,
            "vat_rate": 0.25,
        }
        source = SimpleNamespace(
            hass=self.hass,
            _parse_price_time=EnergyInsightsCoordinator._parse_price_time,
            _convert_nordpool_price=EnergyInsightsCoordinator._convert_nordpool_price,
        )
        entries = [
            {
                "deliveryStart": START + timedelta(minutes=i * 15),
                "deliveryEnd": START + timedelta(minutes=(i + 1) * 15),
                "entryPerArea": {"SE3": "-1000"},
            }
            for i in range(96)
        ]
        with patch.object(
            type(self.hass.services),
            "async_call",
            new=AsyncMock(return_value={"multiAreaEntries": entries}),
        ):
            _, day, _ = await EnergyInsightsCoordinator._fetch_nordpool_day(
                source, START.date(), config
            )
            self.assertEqual(float(day["integral"]["weighted"]), -108000)
            entries.pop(42)
            _, day, _ = await EnergyInsightsCoordinator._fetch_nordpool_day(
                source, START.date(), config
            )
            self.assertNotIn("integral", day)

    async def test_daily_peak_candidates_survive_restart(self):
        self.entry.data["contract_history"]["grid"][0].update(
            demand_charge_applies=True,
            interval_minutes=15,
            peak_count=1,
            demand_sek_kw="31",
            one_peak_per_day=True,
        )
        ledger = self.ledger()
        out = await ledger.async_period(START, END, NOW)
        self.assertEqual(out["demand_kw"], {"2026-12:2026-12-01": 12})
        self.assertEqual(out["total_sek"], 501.6)
        again = self.ledger()
        self.assertEqual(await again.async_period(START, END, NOW), out)
        again.statistics.assert_not_awaited()

    async def test_same_open_bucket_reused_but_new_bucket_is_read(self):
        self.automatic()
        ledger = self.ledger()
        ledger.statistics = AsyncMock(side_effect=[readings(), {}, readings(), {}])
        now = START + timedelta(minutes=30)
        a = await ledger.async_period(START, now, now)
        b = await ledger.async_period(START, now, now)
        self.assertEqual(a, b)
        self.assertEqual(ledger.statistics.await_count, 2)
        self.assertEqual(a["measured_kwh"], 5)
        later = now + timedelta(minutes=5)
        c = await ledger.async_period(START, later, later)
        self.assertEqual(c["measured_kwh"], 6)
        self.assertEqual(ledger.statistics.await_count, 4)
        self.assertFalse(ledger.records)

    async def test_retain_exact_grid_facts_when_settling_after_purge(self):
        self.automatic()
        self.entry.data["contract_history"]["grid"][0].update(
            demand_charge_applies=True,
            interval_minutes=15,
            peak_count=1,
            demand_sek_kw="31",
            one_peak_per_day=True,
            window_start=8,
            window_end=10,
            window_transfer_sek_kwh="1.25",
        )
        ledger = self.ledger()
        first = await ledger.async_period(START, END, NOW)
        self.assertEqual(first["components_net_sek"]["transfer"], 24)
        # Two updates before the period is opened, so there is no @1 day.
        self.entry.data["cost_revisions"] = {"2026-12": 2}
        self.entry.data["contract_history"]["monthly"] = [
            dict(DATE, invoiced_sek_kwh="0.5")
        ]
        again = self.ledger()
        again.statistics = AsyncMock(return_value={})
        out = await again.async_period(START, END, NOW)
        self.assertEqual(out["demand_kw"], first["demand_kw"])
        self.assertEqual(out["components_net_sek"]["transfer"], 24)
        self.assertEqual(out["total_sek"], 351.6)

    async def test_vat_correction_reprices_frozen_spot_from_raw_after_restart(self):
        ledger = self.ledger(125)
        initial = await ledger.async_period(START, END, NOW)
        self.assertEqual(initial["finalized_days"], 1)
        self.assertEqual(initial["components_net_sek"]["supply"], 360)
        old = ledger.records["2026-12-01@0"]
        self.entry.data["cost_revisions"] = {"2026-12": 1}
        self.entry.data["contract_history"]["retail"][0]["price_vat_basis"] = "included"
        restored = self.ledger()
        restored.statistics = AsyncMock(return_value={})
        adjusted = await restored.async_period(START, END, NOW)
        self.assertEqual(adjusted["components_net_sek"]["supply"], 288)
        self.assertEqual(adjusted["total_sek"], 489.6)
        self.assertEqual(adjusted["revisions"], {"2026-12": 1})
        self.assertEqual(restored.records["2026-12-01@0"], old)
        restarted = self.ledger()
        self.assertEqual(await restarted.async_period(START, END, NOW), adjusted)
        restarted.statistics.assert_not_awaited()

    async def test_service_cache_incompatible_vat_requires_recorder(self):
        self.automatic()
        self.entry.data["contract_history"]["retail"][0]["price_vat_basis"] = "included"
        integral = {
            "start": int(START.timestamp()),
            "seconds": 86400,
            "weighted": "-43200",
            "origin": "nordpool",
        }
        for rev, basis in enumerate((None, "excluded", "included")):
            with self.subTest(basis=basis):
                ledger = self.ledger(125)
                self.entry.data["cost_revisions"] = {"2026-12": rev}
                ledger.price_cache = (
                    SPOT,
                    {"2026-12-01": {"integral": integral | {"vat_basis": basis}}},
                )
                result = await ledger.async_period(START, END, NOW)
                if basis == "included":
                    self.assertEqual(result["components_net_sek"]["supply"], -115.2)
                    self.assertEqual(result["area_price_sources"], ["nordpool"])
                    self.assertEqual(
                        ledger.statistics.await_args_list[0].args[0], {METER}
                    )
                else:
                    self.assertEqual(result["components_net_sek"]["supply"], 288)
                    self.assertEqual(result["area_price_sources"], ["recorder"])
                    self.assertIn(SPOT, ledger.statistics.await_args_list[0].args[0])

    async def test_incompatible_retained_service_integral_after_purge_blocks_total(
        self,
    ):
        self.automatic()
        ledger = self.ledger()
        item = {
            "start": int(START.timestamp()),
            "seconds": 86400,
            "weighted": "86400",
            "origin": "nordpool",
            "vat_basis": "excluded",
        }
        ledger.price_cache = (SPOT, {"2026-12-01": {"integral": item}})
        self.assertEqual(
            (await ledger.async_period(START, END, NOW))["total_sek"], 489.6
        )
        self.entry.data["contract_history"]["retail"][0]["price_vat_basis"] = "included"
        self.entry.data["cost_revisions"] = {"2026-12": 1}
        ledger.statistics = AsyncMock(return_value={})
        out = await ledger.async_period(START, END, NOW)
        self.assertIsNone(out["total_sek"])
        self.assertIn("price_gap", out["issues"])
        self.assertEqual(ledger.records["2026-12-01@0"]["areas"][SPOT], item)

    async def test_same_open_bucket_repriced_after_correction(self):
        self.automatic()
        ledger = self.ledger()
        ledger.statistics = AsyncMock(
            side_effect=[readings(125), {}, readings(125), {}]
        )
        now = START + timedelta(minutes=30)
        initial = await ledger.async_period(START, now, now)
        self.assertEqual(initial["components_net_sek"]["supply"], 6.25)
        self.entry.data["contract_history"]["retail"][0]["price_vat_basis"] = "included"
        self.entry.data["cost_revisions"] = {"2026-12": 1}
        corrected = await ledger.async_period(START, now, now)
        self.assertEqual(corrected["components_net_sek"]["supply"], 5)
        self.assertEqual(ledger.statistics.await_count, 4)
        self.assertFalse(ledger.records)

    async def test_b6_grid_evidence_blocked_for_same_date_tariff_correction(self):
        grid = self.entry.data["contract_history"]["grid"][0]
        grid.update(window_start=8, window_end=9, window_transfer_sek_kwh="1.25")
        first = self.ledger()
        out = await first.async_period(START, END, NOW)
        self.assertEqual(out["components_net_sek"]["transfer"], 12)
        # b6 retained measured window energy without an explicit profile.
        saved = first.records["2026-12-01@0"].copy()
        saved.pop("grid_profile")
        await first.store.async_save({"days": {"2026-12-01@0": saved}})
        self.entry.data["cost_revisions"] = {"2026-12": 2}
        self.entry.data["contract_corrections"] = [
            {"schedule": "grid", "previous": grid.copy()}
        ]
        grid["window_end"] = 10
        corrected = self.ledger()
        corrected.statistics = AsyncMock(return_value={})
        blocked = await corrected.async_period(START, END, NOW)
        self.assertIsNone(blocked["total_sek"])
        self.assertIn("transfer_interval", blocked["issues"])
        self.assertEqual(corrected.records["2026-12-01@0"], saved)

    async def test_correction_overlay_preserves_frozen_spot_day_without_recorder_reads(
        self,
    ):
        from copy import deepcopy
        from custom_components.energy_insights.manual_services import spot_snapshot

        ledger = self.ledger()
        raw = await ledger.async_period(START, END, NOW)
        original = deepcopy(ledger.records)
        overlay = dict(
            id="id",
            revision=1,
            start=int(START.timestamp()),
            end=int(START.timestamp()) + 3600,
            kwh="2",
            timezone="UTC",
        )
        coordinator = SimpleNamespace(
            config_entry=self.entry,
            _costs=ledger,
            _statistics=AsyncMock(side_effect=[readings(-100), {}]),
        )
        overlay["prices"] = await spot_snapshot(coordinator, overlay, ["2026-12-01"])
        self.assertEqual(coordinator._statistics.await_count, 2)
        restarted = self.ledger()
        restarted.corrections = [overlay]
        for _ in range(2):
            report = await restarted.async_period(START, END, NOW)
            self.assertEqual(report["correction_gross_sek"], -1.6)
            self.assertEqual(report["total_sek"], 488)
            self.assertEqual(report["status"], "estimated")
            self.assertEqual(restarted.records, original)
        restarted.corrections = []
        self.assertEqual(await restarted.async_period(START, END, NOW), raw)
        restarted.statistics.assert_not_awaited()
