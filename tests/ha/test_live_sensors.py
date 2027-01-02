"""Sensor integration and b10 financial references with synthetic interval data."""

import json
import logging
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from homeassistant import loader
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers import entity_platform, translation
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from test_price_recovery import (
    DEC,
    METER,
    NOV,
    PRICE,
    TZ,
    RecoveryFixture,
    daily,
    hourly,
    meter,
)

import custom_components
from custom_components.energy_insights import sensor
from custom_components.energy_insights.coordinator import EnergyInsightsCoordinator

NOW = DEC.replace(day=15, hour=23, minute=15)


class LiveSensorTests(RecoveryFixture):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(patch.object(dt_util, "DEFAULT_TIME_ZONE", TZ))
        self.clock = self.enterContext(patch.object(dt_util, "now", return_value=NOW))
        self.entry.options = {}
        self.entry.pref_disable_polling = False
        self.entry.async_on_unload = lambda cb: None
        self.entry.data.update(
            power="sensor.power",
            history_start="2026-11-01",
            cost_revisions={"2026-11": 2, "2026-12": 1},
        )
        self.entry.data.pop("price_net")
        self.config = self.entry.data["contract_history"]
        self.config["retail"][0].update(variable_mode="latest", variable_sek_kwh=None)
        self.config["monthly"] = [
            {"effective_from": "2026-11-01", "invoiced_variable_sek_kwh": "0.0445"}
        ]
        self.config["billing"] = [
            {
                "effective_from": "2026-01-01",
                "mode": "submeter",
                "measured_energy_share_percent": "100",
                "retail_fixed": {"percent": "0"},
                "grid_fixed": {"percent": "0"},
                "demand_fixed": {"percent": "0"},
            }
        ]
        self.responses["daily"] = daily(NOV, [1850] * 29 + [1889.82] + [1818.224] * 14)
        self.responses["hourly"] = hourly(DEC.replace(day=15), [1818.224] * 96)
        # Reconstruct the two reported totals, cutoff and ten-minute gap.
        rows = meter(NOV, DEC)
        boundary = int(DEC.replace(day=10).timestamp())
        for t in range(int(DEC.timestamp()), int(NOW.timestamp()), 300):
            if t + 300 == boundary:
                continue
            value = D("144.41") if t < boundary else D("144.620000000006")
            if t >= DEC.replace(day=15).timestamp():
                value = D("158.29")
            rows.append(
                {"start": t, "sum": str(D("274.13") + value), "state": str(value)}
            )
        self.stats[METER] = rows

    def coordinator(self, period):
        coordinator = EnergyInsightsCoordinator(self.hass, self.entry)
        coordinator.selected_period = period
        coordinator._statistics = AsyncMock(return_value={})
        coordinator.archive.async_refresh = AsyncMock()
        coordinator.archive.state = {}
        if self.entry.data["cost_engine"]:
            coordinator._costs = self.ledger
        self.entry.runtime_data = coordinator
        return coordinator

    async def entities(self, period="2026-12"):
        coordinator = self.coordinator(period)
        coordinator.data = await coordinator._async_update_data()
        entities = []
        await sensor.async_setup_entry(self.hass, self.entry, entities.extend)
        by_key = {e.translation_key: e for e in entities}
        self.continuous = by_key.pop("continuous_energy")
        self.assertEqual(self.continuous.unique_id, "energy_insights_continuous_energy")
        self.addAsyncCleanup(coordinator.shadow.stop)
        return coordinator, by_key

    async def test_b10_economic_references_and_period_independence(self):
        coordinator, entities = await self.entities("2026-11")
        november = coordinator.data.calculated_cost
        self.assertEqual(november["as_of"], DEC.isoformat())
        self.assertEqual(november["revisions"], {"2026-11": 2})
        self.assertEqual(november["variable_cost_sources"], ["invoiced"])
        self.assertEqual(november["estimates"], ["monthly_average_spot"])
        self.assertIsNone(november["forecast_month_sek"])
        self.assertEqual(
            november["monthly_average_net_sek_kwh"]["2026-11:" + PRICE], 1.851327
        )
        self.assertEqual(november["measured_kwh"], 274.13)
        self.assertEqual(november["billed_kwh"], 274.13)
        self.assertEqual(november["total_sek"], 918.96)
        self.assertEqual(november["breakdown"]["net"]["total"], 735.17)
        self.assertEqual(november["vat_sek"], 183.79)
        self.assertEqual(november["average_sek_kwh"], 3.352284)
        self.assertEqual(november["marginal_sek_kwh"], 3.352284)
        self.assertEqual(november["breakdown"]["net"]["marginal"], 2.681827)
        self.assertEqual(coordinator.data.price_recovery["energy_recovery"]["count"], 0)
        expected = {
            "current_gross_price": D("3.310905"),
            "monthly_gross_price": D("3.310905"),
            "monthly_net_price": D("2.648724"),
            "monthly_cost": 524.08,
            "monthly_forecast": 1060.25,
        }

        def check_values():
            self.assertEqual(
                {k: e.native_value for k, e in entities.items() if k != "statistics"},
                expected,
            )
            for k in expected:
                attrs = entities[k].extra_state_attributes
                self.assertEqual(attrs["month"], "2026-12")
                self.assertEqual(attrs["revision"], 1)
                if k != "current_gross_price":
                    self.assertEqual(D(attrs["recovered_kwh"]), D(".210000000006"))
                    self.assertEqual(attrs["price_coverage_percent"][PRICE], 100)
                self.assertEqual(attrs["status"], "estimated")
                self.assertEqual(attrs["as_of"], "2026-12-15T23:10:00+01:00")
                json.dumps(attrs)

        check_values()
        self.assertEqual(len(self.calls), 2)
        before = self.ledger.statistics.await_count
        coordinator.selected_period = "2026-12"
        coordinator.data = await coordinator._async_update_data()
        december = coordinator.data.calculated_cost
        for key in expected:
            entities[key]._refresh_value()
        check_values()
        self.assertEqual(before, self.ledger.statistics.await_count)
        self.assertEqual(december["revisions"], {"2026-12": 1})
        self.assertEqual(
            december["monthly_average_net_sek_kwh"]["2026-12:" + PRICE], 1.818224
        )
        self.assertEqual(december["measured_kwh"], 158.29)
        self.assertEqual(december["billed_kwh"], 158.29)
        self.assertEqual(december["average_sek_kwh"], 3.310905)
        self.assertEqual(december["marginal_sek_kwh"], 3.310905)
        self.assertEqual(december["breakdown"]["net"]["marginal"], 2.648724)
        self.assertEqual(december["total_sek"], 524.08)
        self.assertEqual(december["breakdown"]["net"]["total"], 419.27)
        self.assertEqual(december["vat_sek"], 104.81)
        self.assertEqual(december["forecast_month_sek"], 1060.25)
        self.assertEqual(december["forecast_completed_days"], 14)
        self.assertEqual(december["forecast_status"], "estimated")
        self.assertEqual(december["variable_cost_sources"], ["carried_invoiced"])
        self.assertEqual(
            december["estimates"],
            ["energy_split", "monthly_average_spot", "variable_carried"],
        )
        for report in (november, december):
            self.assertEqual(report["status"], "estimated")
            self.assertEqual(report["missing"], [])
            self.assertEqual(report["issues"], [])
            self.assertEqual(report["finalized_days"], 0)
            self.assertEqual(report["energy_coverage_percent"], 100)
            self.assertEqual(report["coverage_percent"], 100)
        diag = coordinator.data.price_recovery
        self.assertEqual(
            D(diag["energy_recovery"]["recovered_kwh"]), D(".210000000006")
        )
        self.assertEqual(diag["sources"][PRICE]["price_coverage_percent"], 100)
        coordinator.selected_period = "2026"
        coordinator.data = await coordinator._async_update_data()
        self.assertNotEqual(coordinator.data.calculated_cost["total_sek"], 524.08)
        for key in expected:
            entities[key]._refresh_value()
        check_values()
        self.assertEqual(len(self.calls), 2)
        self.ledger = self.new_ledger()
        coordinator, entities = await self.entities()
        check_values()
        self.assertEqual(coordinator.data.calculated_cost, december)

    async def test_stable_ids_metadata_translations_and_opt_in(self):
        coordinator, entities = await self.entities()
        keys = {
            "current_gross_price",
            "monthly_net_price",
            "monthly_gross_price",
            "monthly_cost",
            "monthly_forecast",
        }
        self.assertEqual(set(entities), keys | {"statistics"})
        self.assertEqual(self.ledger.statistics.await_count, 2)
        self.assertEqual(len(self.calls), 2)
        for key in keys:
            e = entities[key]
            self.assertEqual(e.entity_id, "sensor.energy_insights_" + key)
            self.assertEqual(e.unique_id, "energy_insights_" + key)
            self.assertEqual(e.device_info, entities["statistics"].device_info)
            self.assertTrue(e.available)
            if key.endswith("price"):
                self.assertEqual(e.native_unit_of_measurement, "SEK/kWh")
                self.assertEqual(e.state_class, "measurement")
            else:
                self.assertEqual(e.native_unit_of_measurement, "SEK")
                self.assertEqual(e.device_class, "monetary")
        self.assertEqual(entities["monthly_cost"].last_reset, DEC)
        self.assertEqual(entities["monthly_cost"].state_class, "total")
        self.assertIsNone(entities["monthly_forecast"].state_class)
        coordinator.last_update_success = False
        self.assertFalse(entities["monthly_cost"].available)
        for lang in ("sv", "en"):
            file = Path(sensor.__file__).parent / "translations" / (lang + ".json")
            names = json.loads(file.read_text())["entity"]["sensor"]
            self.assertEqual(len({names[k]["name"] for k in keys}), 5)
        self.entry.data["cost_engine"] = False
        legacy, entities = await self.entities()
        self.assertEqual(set(entities), {"statistics"})
        self.assertIsNone(legacy.data.live_month)

    async def test_rollover_invalidates_cache_and_forecast(self):
        coordinator, entities = await self.entities()
        self.clock.return_value = DEC.replace(year=2027, month=1)
        for name, e in entities.items():
            if name != "statistics":
                e._refresh_value()
                self.assertIsNone(e.native_value)
                self.assertEqual(e.extra_state_attributes["month"], "2027-01")
        self.assertEqual(entities["monthly_cost"].last_reset, self.clock.return_value)
        coordinator.data = await coordinator._async_update_data()
        self.assertIsNone(coordinator.data.live_month)

    async def test_spot_change_reprices_without_recorder(self):
        self.config["retail"][0].update(price_model="spot")
        self.hass.states.async_set(PRICE, "-2500", {"unit_of_measurement": "SEK/MWh"})
        _, entities = await self.entities()
        current = entities["current_gross_price"]
        self.assertEqual(current.native_value, D("-1.461875"))
        reads = self.ledger.statistics.await_count
        current.hass = self.hass
        current.async_write_ha_state = Mock()
        await current.async_added_to_hass()
        try:
            self.hass.states.async_set(PRICE, "125", {"unit_of_measurement": "öre/kWh"})
            await self.hass.async_block_till_done()
            self.assertEqual(current.native_value, D("2.288125"))
            self.hass.states.async_set(PRICE, "unavailable")
            await self.hass.async_block_till_done()
            self.assertIsNone(current.native_value)
            self.assertEqual(
                current.extra_state_attributes["issues"], ["spot_unavailable"]
            )
            self.assertEqual(self.ledger.statistics.await_count, reads)
            self.assertEqual(self.calls, [])
        finally:
            await current.async_internal_will_remove_from_hass()

    async def check_meter_api(self, eid):
        """Use HA's real state-list serializer and a local authenticated request."""
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        from homeassistant.components.api import APIStatesView
        from homeassistant.components.http import KEY_HASS, KEY_HASS_USER

        view = APIStatesView()

        async def states(request):
            request[KEY_HASS_USER] = Mock(is_admin=True)
            return view.get(request)

        app = web.Application()
        app[KEY_HASS] = self.hass
        app.router.add_get(view.url, states)
        async with TestClient(TestServer(app)) as client:
            for raw, expected in (("43.125", 43.125), ("0", 0), ("unavailable", None)):
                self.hass.states.async_set(METER, raw, {"unit_of_measurement": "kWh"})
                await self.hass.async_block_till_done()
                async with client.get("/api/states") as response:
                    self.assertEqual(response.status, 200)
                    data = await response.json()
                meter = next(item for item in data if item["entity_id"] == eid)
                self.assertEqual(meter["attributes"]["raw_kwh"], expected)
                self.assertEqual(meter["attributes"]["history_count"], 1)
                shadow = next(
                    row for row in data if row["entity_id"] == self.continuous.entity_id
                )
                self.assertEqual(
                    shadow["state"], "43.125" if expected else "unavailable"
                )
                self.assertIn(
                    b"continuous_energy",
                    self.hass.states.get(
                        self.continuous.entity_id
                    ).as_compressed_state_json,
                )
                stats = next(row for row in data if "meter" in row["attributes"])
                self.assertEqual(stats["attributes"]["meter"]["raw_kwh"], expected)
                self.assertIn(
                    b"raw_kwh",
                    self.hass.states.get(stats["entity_id"]).as_compressed_state_json,
                )
                compressed = self.hass.states.get(eid).as_compressed_state_json
                self.assertIn(eid, json.loads(b"{" + compressed + b"}"))

    async def test_real_ha_platform_registers_stable_ids_and_localized_names(self):
        loader.async_setup(self.hass)
        integration = await self.hass.async_add_executor_job(
            loader.Integration.resolve_from_root,
            self.hass,
            custom_components,
            sensor.DOMAIN,
        )
        self.entry = ConfigEntry(
            data=self.entry.data,
            domain=sensor.DOMAIN,
            discovery_keys={},
            version=1,
            minor_version=1,
            options={},
            title="Energy Insights",
            source="user",
            unique_id=None,
            subentries_data=None,
        )
        with patch.object(self.hass.config_entries, "async_setup"):
            await self.hass.config_entries.async_add(self.entry)
        self.ledger = self.new_ledger()
        registry = er.async_get(self.hass)
        for lang in ("sv", "en"):
            coordinator, entities = await self.entities()
            platform = entity_platform.EntityPlatform(
                hass=self.hass,
                logger=logging.getLogger(__name__),
                domain="sensor",
                platform_name=sensor.DOMAIN,
                platform=sensor,
                scan_interval=timedelta(minutes=15),
                entity_namespace=None,
            )
            platform.config_entry = self.entry
            with patch.object(
                translation,
                "async_get_integrations",
                return_value={sensor.DOMAIN: integration},
            ):
                labels = await translation.async_get_translations(
                    self.hass, lang, "entity", [sensor.DOMAIN]
                )
            platform.platform_data.platform_translations = labels
            await platform.async_add_entities(
                [e for k, e in entities.items() if k != "statistics"]
            )
            try:
                self.assertEqual(len(platform.entities), 5)
                for key, entity in entities.items():
                    if key == "statistics":
                        continue
                    eid = "sensor.energy_insights_" + key
                    self.assertEqual(
                        registry.async_get_entity_id(
                            "sensor", sensor.DOMAIN, entity.unique_id
                        ),
                        eid,
                    )
                    state = self.hass.states.get(eid)
                    self.assertEqual(D(state.state), D(str(entity.native_value)))
                    self.assertIn(
                        labels[f"component.energy_insights.entity.sensor.{key}.name"],
                        state.name,
                    )
                    self.assertEqual(state.attributes["status"], "estimated")
                if lang == "en":
                    self.hass.states.async_set(
                        METER, "42", {"unit_of_measurement": "kWh"}
                    )
                    cal = coordinator.calibration
                    await cal.apply(45)
                    await platform.async_add_entities([cal.sensor])
                    eid = "sensor.energy_insights_calibrated_meter"
                    self.assertEqual(D(self.hass.states.get(eid).state), 45)
                    self.hass.states.async_set(
                        METER, "43", {"unit_of_measurement": "kWh"}
                    )
                    await self.hass.async_block_till_done()
                    self.assertEqual(D(self.hass.states.get(eid).state), 46)
                    await platform.async_add_entities(
                        [entities["statistics"], self.continuous]
                    )
                    self.assertEqual(
                        self.hass.states.get(self.continuous.entity_id).state, "43"
                    )
                    await self.check_meter_api(eid)
                coordinator.last_update_success = False
                coordinator.async_update_listeners()
                self.assertEqual(
                    self.hass.states.get("sensor.energy_insights_monthly_cost").state,
                    "unavailable",
                )
            finally:
                await platform.async_reset()

    async def test_calibration_leaves_settlement_and_five_sensors_unchanged(self):
        coordinator, entities = await self.entities()
        self.hass.states.async_set(METER, "100", {"unit_of_measurement": "kWh"})

        def snapshot():
            return (
                coordinator.data.calculated_cost["measured_kwh"],
                coordinator.data.calculated_cost["total_sek"],
                {k: e.native_value for k, e in entities.items() if k != "statistics"},
            )

        before = snapshot()
        self.assertEqual(len(before[-1]), 5)
        for ref in (105, 97, None):
            await coordinator.calibration.apply(ref)
            coordinator.data = await coordinator._async_update_data()
            self.assertEqual(snapshot(), before)

    async def test_cold_year_requires_only_one_ledger_read_and_no_prior_month_fallback(
        self,
    ):
        coordinator, entities = await self.entities("2026")
        self.assertEqual(self.ledger.statistics.await_count, 2)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(entities["monthly_cost"].native_value, 524.08)
        self.assertEqual(entities["monthly_forecast"].native_value, 1060.25)
        self.assertNotEqual(coordinator.data.calculated_cost["total_sek"], 524.08)

    async def test_incomplete_meter_retains_price_and_never_uses_legacy_totals(self):
        self.stats[METER] = []
        self.entry.data["current_month_cost_gross"] = "sensor.private_total"
        self.hass.states.async_set("sensor.private_total", "999")
        coordinator, entities = await self.entities()
        self.assertEqual(coordinator.data.cost_gross, 999)
        self.assertEqual(entities["current_gross_price"].native_value, D("3.310905"))
        for key in (
            "monthly_cost",
            "monthly_forecast",
            "monthly_gross_price",
            "monthly_net_price",
        ):
            self.assertIsNone(entities[key].native_value)
            self.assertEqual(
                entities[key].extra_state_attributes["status"], "incomplete"
            )
            self.assertIn("energy_gap", entities[key].extra_state_attributes["issues"])

    async def test_archived_month_replaces_legacy_only_and_survives_calibration(self):
        coordinator, entities = await self.entities("2026-11")
        row = dict(
            month="2026-11",
            archive_status="partial",
            energy_kwh=275,
            cost_gross_sek=444,
            cost_net_sek=333,
            avg_kwh_day=275 / 30,
            max_day_kwh=16,
            max_day_date="2026-11-15",
            min_day_kwh=None,
            min_day_date=None,
            peak_power_kw=3.15,
            peak_power_time="2026-11-21 17:00",
            min_net_price_sek_kwh=None,
            min_net_price_hour=None,
            max_net_price_sek_kwh=None,
            max_net_price_hour=None,
        )
        coordinator.archive.history = Mock(return_value={row["month"]: row})
        self.hass.states.async_set(METER, "100", {"unit_of_measurement": "kWh"})
        await coordinator.calibration.apply(103)
        data = await coordinator._async_update_data()
        self.assertEqual(
            [x for x in data.monthly_history if x["month"] == row["month"]], [row]
        )
        self.assertEqual(
            (data.energy_kwh, data.cost_gross, data.cost_net), (275, 444, 333)
        )
        self.assertIsNone(data.lowest_day_kwh)
        self.assertEqual(data.peak_power_kw, 3.15)
        self.assertEqual(data.calculated_cost["total_sek"], 918.96)
        self.assertEqual(entities["monthly_cost"].native_value, 524.08)

    async def test_manual_recovery_in_live_costs_history_and_json(self):
        coordinator, entities = await self.entities()
        self.hass.states.async_set(METER, "345", {"unit_of_measurement": "kWh"})
        await coordinator.calibration.apply(344)
        await coordinator.calibration.apply(346)
        data = dict(
            start="2026-12-05 13:15",
            end="2026-12-05 15:15",
            reason="pulse",
            offset_pair=2,
            confirm_offset=True,
        )
        preview = await coordinator.manual.preview(coordinator, data, None)
        self.assertEqual(D(preview["proposal"]["kwh"]), 2)
        await coordinator.manual.confirm(preview["token"], None)
        original = coordinator.data.calculated_cost
        calls = len(self.calls)
        coordinator.data = await coordinator._async_update_data()
        report = coordinator.data.calculated_cost
        self.assertEqual(report["manual_kwh"], 2)
        self.assertEqual(report["measured_kwh"], original["measured_kwh"])
        self.assertAlmostEqual(report["corrected_kwh"], original["measured_kwh"] + 2)
        self.assertEqual(report["correction_gross_sek"], 6.62)
        self.assertGreater(report["forecast_month_sek"], original["forecast_month_sek"])
        self.assertEqual(len(self.calls), calls)
        attrs = entities["statistics"].extra_state_attributes
        self.assertEqual(attrs["meter"]["physical_sync"], "blocked")
        self.assertEqual(attrs["meter"]["offset_kwh"], 1)
        self.assertEqual(attrs["meter"]["raw_kwh"], 345)
        self.assertEqual(attrs["manual_energy"]["added_kwh"], 2)
        self.hass.states.async_set("sensor.fixture", "1", attrs)
        state = self.hass.states.get("sensor.fixture")
        self.assertIn(b"manual_energy", state.as_dict_json)
        self.assertIn(b"manual_energy", state.as_compressed_state_json)
        self.assertEqual(self.hass.states.get(METER).state, "345")

    async def test_daily_month_year_correction_no_legacy_or_peak_change(self):
        coordinator = self.coordinator("2026-12")
        coordinator._costs = None
        coordinator.calibration = Mock(history=[])
        start = int(DEC.timestamp())

        async def stats(ids, left, right, period, types, *rest):
            if period == "hour":
                return {"sensor.power": [{"start": start, "max": 3.0}]}
            if period == "day":
                return {
                    METER: [
                        {"start": start + i * 86400, "change": 1} for i in range(14)
                    ]
                }
            return {
                METER: [{"start": start, "change": 14}],
                "sensor.gross": [{"start": start, "change": 70}],
            }

        coordinator._statistics = AsyncMock(side_effect=stats)
        self.entry.data["cost_gross_total"] = "sensor.gross"
        preview = await coordinator.manual.preview(
            coordinator,
            dict(
                start="2026-12-01 23:30",
                end="2026-12-02 01:30",
                energy_kwh=4,
                reason="pulse",
            ),
            None,
        )
        await coordinator.manual.confirm(preview["token"], None)
        for period in ("2026-12", "2026"):
            coordinator.selected_period = period
            coordinator._statistics.reset_mock()
            data = await coordinator._async_update_data()
            self.assertEqual(data.manual_energy["corrected_kwh"], 18)
            self.assertEqual(
                data.manual_energy["days"]["2026-12-01"]["corrected_kwh"], 2
            )
            self.assertEqual(
                data.manual_energy["days"]["2026-12-02"]["corrected_kwh"], 4
            )
            self.assertEqual(data.energy_kwh, 14)
            self.assertEqual(data.cost_gross, 70)
            self.assertEqual(data.average_price_gross, 5)
            self.assertEqual(data.peak_power_kw, 3)
            self.assertEqual(data.monthly_history[-1]["corrected_kwh"], 18)
            self.assertEqual(coordinator._statistics.await_count, 4)
            if period == "2026-12":
                self.assertEqual(data.average_kwh_per_day, 1.29)
                self.assertEqual(data.forecast_month_kwh, 39.9)

    async def test_meter_updates_without_coordinator_refresh(self):
        coordinator, entities = await self.entities()
        stats = entities["statistics"]
        stats.hass = self.hass
        self.hass.states.async_set(METER, "10", {"unit_of_measurement": "kWh"})
        await coordinator.calibration.apply(8)
        self.hass.states.async_set(METER, "unknown")
        await self.hass.async_block_till_done()
        stats.async_write_ha_state = Mock(
            side_effect=lambda: self.hass.states.async_set(
                "sensor.fixture", "1", stats.extra_state_attributes
            )
        )
        reads = self.ledger.statistics.await_count
        await stats.async_added_to_hass()
        try:
            for raw, attrs, expected in (
                ("11", {}, 9),
                ("11", {"restored": True}, None),
                ("12", {}, 10),
                ("unavailable", {}, None),
                ("13", {}, 11),
                ("unknown", {}, None),
            ):
                self.hass.states.async_set(
                    METER, raw, {"unit_of_measurement": "kWh", **attrs}
                )
                await self.hass.async_block_till_done()
                state = self.hass.states.get("sensor.fixture")
                meter = state.attributes["meter"]
                self.assertEqual(meter["calibrated_kwh"], expected)
                self.assertEqual(
                    meter["raw_kwh"], float(raw) if expected is not None else None
                )
                self.assertEqual(
                    meter["calibrated_kwh"], coordinator.calibration.sensor.native_value
                )
                self.assertIn(b"raw_kwh", state.as_dict_json)
                self.assertIn(b"raw_kwh", state.as_compressed_state_json)
            self.assertEqual(self.ledger.statistics.await_count, reads)
        finally:
            await stats.async_internal_will_remove_from_hass()

    async def test_shadow_continuity_health_and_restart(self):
        from custom_components.energy_insights.continuous import Shadow

        self.hass.states.async_set(METER, "10", {"unit_of_measurement": "kWh"})
        coordinator, entities = await self.entities()
        counter = self.continuous
        self.assertEqual(counter.native_value, 10)
        before = coordinator.data.calculated_cost.copy()
        reads = self.ledger.statistics.await_count
        await coordinator.calibration.apply(15)
        self.assertEqual(counter.native_value, 10)
        for raw, attrs, expected in [
            ("unknown", {}, None),
            ("11", {"restored": True}, None),
            ("unavailable", {}, None),
            ("10.2", {}, D("10.2")),
        ]:
            self.hass.states.async_set(
                METER, raw, {"unit_of_measurement": "kWh", **attrs}
            )
            await self.hass.async_block_till_done()
            self.assertEqual(counter.native_value, expected)
        diag = entities["statistics"].extra_state_attributes["meter"]["continuous"]
        self.assertEqual(
            (diag["increments"], diag["raw_delta"], diag["deviation"]), (1, 0.2, 0)
        )
        self.assertEqual(coordinator.data.calculated_cost, before)
        self.assertEqual(self.ledger.statistics.await_count, reads)
        await coordinator.shadow.store.async_save(coordinator.shadow.checkpoint())
        new = Shadow(self.hass, self.entry, coordinator.calibration)
        await new.start()
        self.addAsyncCleanup(new.stop)
        self.assertTrue(new.resumed)
        self.assertEqual(new.diagnostics()["start"], diag["start"])
        self.hass.states.async_set(METER, "2", {"unit_of_measurement": "kWh"})
        await self.hass.async_block_till_done()
        self.assertFalse(counter.available)
        self.assertEqual(new.diagnostics()["jumps"], 1)

    async def test_shadow_signed_technical_adjustments(self):
        self.hass.states.async_set(METER, "10", {"unit_of_measurement": "kWh"})
        coordinator, _ = await self.entities()
        journal = []
        coordinator.archive.state["meter_journal"] = journal
        for index, (raw, jump, expected) in enumerate(
            [("15.1", "5", "10.1"), ("7.2", "-8", "10.2")]
        ):
            journal.append(dict(id=str(index), jump=jump, phase="uncertain"))
            self.hass.states.async_set(METER, raw, {"unit_of_measurement": "kWh"})
            await self.hass.async_block_till_done()
            self.assertFalse(self.continuous.available)
            journal[-1]["phase"] = "verified"
            coordinator.shadow.sample()
            self.assertEqual(self.continuous.native_value, D(expected))
        self.hass.states.async_set(METER, "31", {"unit_of_measurement": "kWh"})
        await self.hass.async_block_till_done()
        self.assertEqual(coordinator.shadow.status, "jump")

    async def test_shadow_rollover_manual_isolation_and_batched_events(self):
        from homeassistant.util import dt as dt_util
        from datetime import UTC, datetime

        start = datetime(2026, 12, 31, 22, 59, 59, tzinfo=UTC)
        self.hass.states.async_set(METER, "100", {"unit_of_measurement": "kWh"})
        coordinator, entities = await self.entities()
        counter = self.continuous
        self.assertIsNone(counter.state_class)
        preview = await coordinator.manual.preview(
            coordinator,
            dict(
                start="2026-12-05 13:15",
                end="2026-12-05 15:15",
                reason="pulse",
                energy_kwh="1.25",
            ),
            None,
        )
        await coordinator.manual.confirm(preview["token"], None)
        with patch.object(dt_util, "utcnow", return_value=start):
            self.hass.states.async_set(METER, "100.1", {"unit_of_measurement": "kWh"})
            await self.hass.async_block_till_done()
        with patch.object(dt_util, "utcnow", return_value=start + timedelta(seconds=2)):
            for value in ("100.2", "100.3", "100.3"):
                self.hass.states.async_set(METER, value, {"unit_of_measurement": "kWh"})
            await self.hass.async_block_till_done()
        diag = entities["statistics"].extra_state_attributes["meter"]["continuous"]
        self.assertEqual(diag["increments"], 3)
        self.assertEqual(diag["continuous_delta"], 0.3)
        self.assertEqual(diag["raw_delta"], 0.3)
        self.assertEqual(counter.native_value, D("100.3"))

    async def test_shadow_jump_persists_without_rebasing_on_restart(self):
        from custom_components.energy_insights.continuous import Shadow

        self.hass.states.async_set(METER, "20", {"unit_of_measurement": "kWh"})
        coordinator, _ = await self.entities()
        self.hass.states.async_set(METER, "30", {"unit_of_measurement": "kWh"})
        await self.hass.async_block_till_done()
        await coordinator.shadow.stop()
        new = Shadow(self.hass, self.entry, coordinator.calibration)
        await new.start()
        self.addAsyncCleanup(new.stop)
        self.assertEqual(new.status, "jump")
        self.assertEqual(new.diagnostics()["raw_delta"], 0)
        self.assertIsNone(new.diagnostics()["kwh"])
