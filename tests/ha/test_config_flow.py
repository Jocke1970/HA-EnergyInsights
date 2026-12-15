"""Exercise Home Assistant's forms and config entry storage without loading platforms."""

import json
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import HomeAssistant

from custom_components.energy_insights import config_flow as cf
from custom_components.energy_insights.contracts import ContractHistory
from custom_components.energy_insights.coordinator import EnergyInsightsCoordinator

SOURCES = {
    "energy_total": "sensor.energy",
    "power": "sensor.power",
    "history_start": "2026-09-01",
}
DATE = {"effective_from": "2026-12-01"}


class ConfigFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config_entries.async_initialize()
        self.entries = self.hass.config_entries
        self.reload = patch.object(self.entries, "async_schedule_reload").start()
        self.addCleanup(patch.stopall)

    def flow(self, entry=None):
        flow = cf.EnergyInsightsConfigFlow()
        flow.hass = self.hass
        flow.handler = cf.DOMAIN
        flow.context = (
            {"source": "reconfigure", "entry_id": entry.entry_id}
            if entry
            else {"source": "user"}
        )
        return flow

    async def add_entry(self, data):
        entry = ConfigEntry(
            data=data,
            domain=cf.DOMAIN,
            discovery_keys={},
            version=1,
            minor_version=1,
            options={"selected_period": "2026-12"},
            title=cf.NAME,
            source="user",
            unique_id=None,
            subentries_data=None,
        )
        with patch.object(self.entries, "async_setup"):
            await self.entries.async_add(entry)
        return entry

    async def test_legacy_and_single_instance(self):
        flow = self.flow()
        form = await flow.async_step_user()
        result = await flow.async_step_user(form["data_schema"](SOURCES))
        self.assertEqual(result["data"], SOURCES)
        entry = await self.add_entry(result["data"])
        self.assertEqual(
            (await self.flow().async_step_user())["reason"], "single_instance_allowed"
        )
        flow = self.flow(entry)
        form = await flow.async_step_reconfigure()
        result = await flow.async_step_reconfigure(
            form["data_schema"](dict(SOURCES, power="sensor.w"))
        )
        self.assertEqual(result["reason"], "reconfigure_successful")
        self.assertEqual(entry.data, dict(SOURCES, power="sensor.w"))

    async def test_creation_errors_and_retry(self):
        flow = self.flow()
        form = await flow.async_step_user()
        form = await flow.async_step_user(
            form["data_schema"](
                dict(SOURCES, add_contracts=["retail", "grid", "billing"])
            )
        )
        self.assertEqual(form["step_id"], "retail")
        form = await flow.async_step_retail(
            form["data_schema"](dict(DATE, fixed_price_sek_kwh="1"))
        )
        self.assertEqual(form["errors"]["base"], "invalid_retail")
        form = await flow.async_step_retail(
            form["data_schema"](
                dict(
                    DATE,
                    price_model="fixed",
                    fixed_price_sek_kwh="1,002",
                    price_entity="sensor.price",
                )
            )
        )
        self.assertEqual(form["step_id"], "grid")
        form = await flow.async_step_grid(
            form["data_schema"](dict(DATE, fuse_ampere="0"))
        )
        self.assertEqual(form["errors"]["base"], "invalid_grid")
        form = await flow.async_step_grid(
            form["data_schema"](dict(DATE, demand_charge_applies="no"))
        )
        self.assertTrue(form["last_step"])
        form = await flow.async_step_billing(
            form["data_schema"](
                dict(DATE, grid_fixed_percent="0", grid_fixed_monthly_sek="5")
            )
        )
        self.assertEqual(form["errors"]["base"], "invalid_billing")
        result = await flow.async_step_billing(form["data_schema"](DATE))
        self.assertNotIn("add_contracts", result["data"])
        history = ContractHistory.from_dict(result["data"]["contract_history"])
        self.assertEqual(str(history.retail[0].fixed_price_sek_kwh), "1.002")
        self.assertIs(history.grid[0].demand_charge_applies, False)
        self.assertIsNone(history.billing[0].mode)

    async def test_reconfigure_and_reload_from_disk(self):
        original = dict(SOURCES, cost_gross_total="sensor.cost", other="preserve")
        entry = await self.add_entry(original)
        flow = self.flow(entry)
        await flow.async_step_reconfigure(
            dict(SOURCES, add_contracts=["retail", "grid"])
        )
        form = await flow.async_step_retail(dict(DATE, monthly_fee_sek="0"))
        self.assertEqual(entry.data, original)
        self.reload.assert_not_called()
        await flow.async_step_grid(
            form["data_schema"]({"effective_from": "2027-01-01"})
        )
        self.reload.assert_called_once_with(entry.entry_id)
        flow = self.flow(entry)
        form = await flow.async_step_reconfigure(
            dict(SOURCES, add_contracts=["retail"])
        )
        self.assertEqual(
            form["description_placeholders"]["dates"], DATE["effective_from"]
        )
        form = await flow.async_step_retail(DATE)
        self.assertEqual(form["errors"]["base"], "duplicate_date")
        self.assertEqual(self.reload.call_count, 1)
        await flow.async_step_retail(
            {"effective_from": "2027-02-01", "provider": "Example"}
        )
        await self.flow(entry).async_step_reconfigure(dict(SOURCES, power="sensor.new"))
        self.hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await self.hass.async_block_till_done()
        fresh = ConfigEntries(self.hass, {})
        await fresh.async_initialize()
        restored = fresh.async_get_known_entry(entry.entry_id)
        self.assertEqual(restored.data, entry.data)
        self.assertEqual(restored.options["selected_period"], "2026-12")
        self.assertEqual(restored.data["cost_gross_total"], "sensor.cost")
        self.assertEqual(restored.data["power"], "sensor.new")
        self.assertEqual(restored.data["other"], "preserve")
        history = ContractHistory.from_dict(restored.data["contract_history"])
        self.assertEqual(len(history.retail), 2)
        self.assertEqual(history.retail[0].monthly_fee_sek, 0)
        self.assertIsNone(history.retail[1].monthly_fee_sek)
        self.assertEqual(history.grid[0].effective_from.isoformat(), "2027-01-01")

    async def test_protect_unknown_schema_and_concurrent_changes(self):
        original = dict(SOURCES, contract_history={"schema_version": 3})
        entry = await self.add_entry(original)
        selected = dict(SOURCES, add_contracts=["billing"])
        result = await self.flow(entry).async_step_reconfigure(selected)
        self.assertEqual(result["reason"], "invalid_contract_history")
        self.assertEqual(entry.data, original)
        await self.flow(entry).async_step_reconfigure(SOURCES)
        self.assertEqual(entry.data, original)
        self.entries.async_update_entry(entry, data=SOURCES)
        first, second = self.flow(entry), self.flow(entry)
        await first.async_step_reconfigure(selected)
        await second.async_step_reconfigure(selected)
        await first.async_step_billing(dict(DATE, mode="direct"))
        result = await second.async_step_billing(dict(DATE, mode="submeter"))
        self.assertEqual(result["reason"], "configuration_changed")
        self.assertEqual(entry.data["contract_history"]["billing"][0]["mode"], "direct")

    async def test_no_change_to_legacy_costs_or_december_forecast(self):
        sources = dict(
            SOURCES,
            current_month_cost_gross="sensor.gross",
            current_month_cost_net="sensor.net",
        )
        entry = await self.add_entry(sources)
        self.hass.states.async_set("sensor.gross", "75")
        self.hass.states.async_set("sensor.net", "60")
        now = datetime(2026, 12, 3, 10, tzinfo=UTC)
        days = {
            "sensor.energy": [
                {"start": now.replace(day=day, hour=0).timestamp(), "change": change}
                for day, change in [(1, 10), (2, 20), (3, 1)]
            ]
        }

        async def sample():
            coordinator = EnergyInsightsCoordinator(self.hass, entry)
            coordinator._statistics = AsyncMock(side_effect=[{}, {}, days, {}])
            return await coordinator._async_update_data()

        with patch("homeassistant.util.dt.now", return_value=now):
            before = await sample()
            flow = self.flow(entry)
            await flow.async_step_reconfigure(dict(sources, add_contracts=["grid"]))
            await flow.async_step_grid(dict(DATE, monthly_fee_sek="99"))
            after = await sample()
        self.assertEqual((before.cost_gross, before.cost_net), (75, 60))
        self.assertEqual(before.forecast_month_kwh, 15 * 31)
        self.assertEqual(before, after)

    async def test_translations_match_forms(self):
        forms = {
            "user": cf._schema(self.hass),
            "reconfigure": cf._schema(self.hass, reconfigure=True),
        }
        forms.update({key: cf._contract_schema(key) for key in cf.SCHEDULES})
        for lang in ("sv", "en"):
            root = json.loads(
                (Path(cf.__file__).parent / "translations" / f"{lang}.json").read_text()
            )
            for key, schema in forms.items():
                with self.subTest(lang=lang, step=key):
                    step = root["config"]["step"][key]
                    self.assertEqual(set(schema.schema), set(step["data"]))
                    for field in schema.schema.values():
                        if isinstance(field, cf.selector.SelectSelector):
                            labels = root["selector"][field.config["translation_key"]][
                                "options"
                            ]
                            self.assertEqual(set(labels), set(field.config["options"]))

    async def test_v1_opt_in_invoice_and_disable(self):
        old = {"schema_version": 1, "retail": [], "billing": [], "grid": []}
        entry = await self.add_entry(dict(SOURCES, contract_history=old))
        flow = self.flow(entry)
        form = await flow.async_step_reconfigure()
        form = await flow.async_step_reconfigure(
            form["data_schema"](
                dict(SOURCES, cost_engine=True, add_contracts=["monthly", "tax"])
            )
        )
        self.assertEqual(form["step_id"], "monthly")
        form = await flow.async_step_monthly(
            form["data_schema"](dict(DATE, preliminary_sek_kwh="0,32"))
        )
        self.assertEqual(entry.data["contract_history"], old)
        self.assertEqual(form["step_id"], "tax")
        form = await flow.async_step_tax(
            form["data_schema"](dict(DATE, tax_mode="manual", tax_sek_kwh="-1"))
        )
        self.assertEqual(form["errors"]["base"], "invalid_tax")
        await flow.async_step_tax(
            form["data_schema"](dict(DATE, tax_mode="manual", tax_sek_kwh="0"))
        )
        self.assertTrue(entry.data["cost_engine"])
        self.assertEqual(entry.data["contract_history"]["schema_version"], 2)
        flow = self.flow(entry)
        await flow.async_step_reconfigure(
            dict(
                SOURCES,
                cost_engine=True,
                add_contracts=["monthly"],
                recalculate_month="2026-12-07",
            )
        )
        await flow.async_step_monthly(dict(DATE, invoiced_sek_kwh="0.5"))
        self.assertEqual(entry.data["cost_revisions"], {"2026-12": 1})
        self.assertNotIn("recalculate_month", entry.data)
        before = entry.data["contract_history"]
        self.assertEqual(before["monthly"][0]["invoiced_sek_kwh"], "0.5")
        self.assertEqual(before["monthly"][0]["preliminary_sek_kwh"], "0.32")
        await self.flow(entry).async_step_reconfigure(dict(SOURCES, cost_engine=False))
        self.assertFalse(entry.data["cost_engine"])
        self.assertEqual(entry.data["contract_history"], before)

    async def test_monthly_components_create_one_revision_per_submission(self):
        entry = await self.add_entry(dict(SOURCES, cost_engine=True))
        for index, fields in enumerate(
            [
                {"preliminary_variable_sek_kwh": "-0,02"},
                {"invoiced_variable_sek_kwh": "0", "site_demand_gross_sek": "0"},
            ],
            1,
        ):
            flow = self.flow(entry)
            form = await flow.async_step_reconfigure(
                dict(SOURCES, cost_engine=True, add_contracts=["monthly"])
            )
            await flow.async_step_monthly(form["data_schema"](DATE | fields))
            self.assertEqual(entry.data["cost_revisions"], {"2026-12": index})
        rows = entry.data["contract_history"]["monthly"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["preliminary_variable_sek_kwh"], "-0.02")
        self.assertEqual(rows[0]["invoiced_variable_sek_kwh"], "0")

    async def test_area_sensor_and_tariff_fields_round_trip(self):
        from homeassistant import data_entry_flow

        terms = ContractHistory()
        for name, fields in [
            (
                "retail",
                {
                    "price_model": "monthly_average_spot",
                    "price_entity": "sensor.area",
                    "variable_mode": "latest",
                },
            ),
            (
                "grid",
                {
                    "demand_charge_applies": "yes",
                    "peak_count": "3",
                    "one_peak_per_day": "yes",
                    "interval_minutes": "15",
                    "weekdays_only": "no",
                    "active_months": "10,11,12",
                    "window_start": "0",
                    "window_end": "24",
                    "annual_fee_sek": "365",
                },
            ),
        ]:
            schema, values = data_entry_flow._strip_hidden_fields(
                cf._contract_schema(name), DATE | fields
            )
            terms = terms.append(cf.record_from_form(name, schema(values)))
        self.assertEqual(terms.retail[0].price_entity, "sensor.area")
        self.assertEqual(terms.grid[0].interval_minutes, 15)
        self.assertIs(terms.grid[0].weekdays_only, False)
        self.assertEqual(ContractHistory.from_dict(terms.to_dict()), terms)
