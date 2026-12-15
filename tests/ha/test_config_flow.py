"""Exercise Home Assistant's forms and config entry storage without loading platforms."""

import json
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import probatio
from homeassistant import data_entry_flow, loader
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import translation

import custom_components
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
            for name in cf.SCHEDULES:
                steps = root["config"]["step"]
                for key in ("data", "data_description"):
                    self.assertEqual(
                        steps[name].get(key), steps[f"edit_{name}"].get(key)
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

    async def correction_entry(self):
        h = ContractHistory()
        for name, fields in [
            (
                "retail",
                {
                    "provider": "Example",
                    "price_model": "monthly_average_spot",
                    "vat_basis": "excluded",
                    "markup_sek_kwh": "-0.010",
                    "annual_fee_sek": "32.50",
                    "variable_mode": "latest",
                },
            ),
            (
                "grid",
                {
                    "demand_charge_applies": "yes",
                    "interval_minutes": "15",
                    "peak_count": "3",
                    "one_peak_per_day": "no",
                    "window_start": "0",
                    "weekdays_only": "yes",
                    "window_end": "8",
                    "fuse_ampere": "16",
                },
            ),
            (
                "billing",
                {
                    "mode": "submeter",
                    "measured_energy_share_percent": "100",
                    "retail_fixed_percent": "0",
                    "grid_fixed_percent": "0",
                    "demand_fixed_percent": "0",
                },
            ),
            (
                "monthly",
                {
                    "invoiced_variable_sek_kwh": "0.043",
                    "preliminary_variable_sek_kwh": "0.038",
                },
            ),
            ("tax", {"tax_mode": "manual", "tax_sek_kwh": "0.30"}),
        ]:
            h = h.append(cf.record_from_form(name, DATE | fields))
        h = h.append(
            cf.record_from_form(
                "retail", {"effective_from": "2027-03-01", "price_model": "fixed"}
            )
        )
        data = h.to_dict()
        for row in data["retail"]:
            row.pop("price_vat_basis")
        return await self.add_entry(
            dict(
                SOURCES,
                cost_engine=True,
                contract_history=data,
                cost_revisions={"2026-12": 2, "2027-03": 5},
                cost_net_total="sensor.legacy",
            )
        )

    async def start_correction(self, entry, name):
        flow = self.flow(entry)
        form = await flow.async_step_reconfigure()
        version = await flow.async_step_reconfigure(
            form["data_schema"](dict(SOURCES, cost_engine=True, correct_contract=name))
        )
        self.assertEqual(version["step_id"], "select_version")
        if name == "retail" and len(entry.data["contract_history"]["retail"]) > 1:
            self.assertEqual(
                version["data_schema"].schema["effective_from"].config["options"],
                ["2027-03-01", "2026-12-01"],
            )
        form = await flow.async_step_select_version(version["data_schema"](DATE))
        self.assertEqual(form["step_id"], f"edit_{name}")
        self.assertIn("2026-12-01", form["description_placeholders"]["dates"])
        self.assertFalse(form["last_step"])
        return flow, form

    @staticmethod
    def suggested(form):
        return {
            key.schema: key.description["suggested_value"]
            for key in form["data_schema"].schema
            if key.description and "suggested_value" in key.description
        }

    @staticmethod
    def serialized(form):
        """Inspect the selector payload sent to the HA frontend."""
        schema = form["data_schema"]
        fields = probatio.to_field_list(schema, custom_serializer=cv.custom_serializer)
        data_entry_flow.add_visible_conditions_to_serialized_schema(schema, fields)
        return {field["name"]: field for field in fields}

    def check_price_picker(self, form):
        fields = self.serialized(form)
        config = fields["price_entity"]["selector"]["entity"]
        # An empty device_class array filters out every candidate in HA's picker.
        self.assertEqual(config["domain"], ["sensor"])
        self.assertLessEqual(set(config), {"domain", "multiple", "reorder"})
        for key in ("price_entity", "price_vat_basis"):
            self.assertEqual(
                fields[key]["visible"],
                {
                    "field": "price_model",
                    "operator": "in",
                    "value": ["spot", "monthly_average_spot"],
                },
            )

    async def test_state_only_spot_sensor_on_new_contract(self):
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        await er.async_load(self.hass, load_empty=True)
        price = "sensor.nordpool_area"
        self.hass.states.async_set(
            price,
            "1.25",
            {
                "device_class": "monetary",
                "state_class": "total",
                "unit_of_measurement": "SEK/kWh",
                "raw_today": [{"value": 1.25}] * 96,
                "raw_tomorrow": [],
            },
        )
        self.assertIsNone(er.async_get(self.hass).async_get(price))
        flow = self.flow()
        setup = await flow.async_step_user()
        form = await flow.async_step_user(
            setup["data_schema"](dict(SOURCES, add_contracts=["retail"]))
        )
        self.assertEqual(form["step_id"], "retail")
        self.check_price_picker(form)
        schema, values = data_entry_flow._strip_hidden_fields(
            form["data_schema"],
            dict(
                DATE,
                price_model="spot",
                price_entity=price,
                price_vat_basis="included",
                vat_basis="excluded",
            ),
        )
        result = await flow.async_step_retail(schema(values))
        row = result["data"]["contract_history"]["retail"][0]
        self.assertEqual(row["price_entity"], price)
        self.assertEqual(row["price_vat_basis"], "included")
        self.assertEqual(row["vat_basis"], "excluded")

    async def test_add_retail_version_to_existing_entry_with_spot_sensor(self):
        entry = await self.correction_entry()
        original = entry.data["contract_history"]["retail"]
        price = "sensor.custom_spot"
        self.hass.states.async_set(price, "0.70")
        flow = self.flow(entry)
        setup = await flow.async_step_reconfigure()
        form = await flow.async_step_reconfigure(
            setup["data_schema"](
                dict(SOURCES, cost_engine=True, add_contracts=["retail"])
            )
        )
        self.assertEqual(form["step_id"], "retail")
        self.check_price_picker(form)
        await flow.async_step_retail(
            form["data_schema"](
                {
                    "effective_from": "2027-04-01",
                    "price_model": "spot",
                    "price_entity": price,
                    "price_vat_basis": "excluded",
                    "vat_basis": "included",
                }
            )
        )
        rows = entry.data["contract_history"]["retail"]
        self.assertEqual(
            [r["effective_from"] for r in rows[:-1]],
            [r["effective_from"] for r in original],
        )
        self.assertEqual(rows[-1]["price_entity"], price)
        self.assertEqual(rows[-1]["price_vat_basis"], "excluded")
        self.assertEqual(rows[-1]["vat_basis"], "included")
        self.assertNotIn("contract_corrections", entry.data)

    async def test_registered_price_on_correction_and_prefill_after_state_loss(self):
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        await er.async_load(self.hass, load_empty=True)
        price = (
            er.async_get(self.hass)
            .async_get_or_create(
                "sensor",
                "nordpool",
                "example",
                suggested_object_id="nordpool_registered",
            )
            .entity_id
        )
        self.hass.states.async_set(price, "0.85", {"unit_of_measurement": "SEK/kWh"})
        entry = await self.correction_entry()
        flow, form = await self.start_correction(entry, "retail")
        self.check_price_picker(form)
        values = dict(
            self.suggested(form), price_entity=price, price_vat_basis="included"
        )
        schema, visible = data_entry_flow._strip_hidden_fields(
            form["data_schema"], values
        )
        review = await flow.async_step_edit_retail(schema(visible))
        await flow.async_step_confirm_correction(
            review["data_schema"]({"confirm": True})
        )
        self.hass.states.async_remove(price)
        _, reopened = await self.start_correction(entry, "retail")
        self.check_price_picker(reopened)
        saved = self.suggested(reopened)
        self.assertEqual(saved["price_entity"], price)
        self.assertEqual(saved["price_vat_basis"], "included")
        self.assertEqual(saved["vat_basis"], "excluded")
        self.assertEqual(saved["annual_fee_sek"], "32.50")

    async def test_unregistered_price_added_after_opening_correction(self):
        entry = await self.correction_entry()
        flow, form = await self.start_correction(entry, "retail")
        self.check_price_picker(form)
        price = "sensor.nordpool_late"
        self.hass.states.async_set(price, "1.25", {"device_class": "monetary"})
        data = dict(
            self.suggested(form), price_entity=price, price_vat_basis="included"
        )
        review = await flow.async_step_edit_retail(form["data_schema"](data))
        self.assertEqual(review["step_id"], "confirm_correction")
        await flow.async_step_confirm_correction(
            review["data_schema"]({"confirm": True})
        )
        _, reopened = await self.start_correction(entry, "retail")
        self.assertEqual(self.suggested(reopened)["price_entity"], price)

    async def test_explicit_meter_classes_still_filter(self):
        fields = self.serialized(await self.flow().async_step_user())
        for key, expected in (("energy_total", "energy"), ("power", "power")):
            self.assertEqual(
                fields[key]["selector"]["entity"]["device_class"], [expected]
            )

    async def test_ha_loads_labels_and_help_for_real_form_steps(self):
        loader.async_setup(self.hass)
        integration = await self.hass.async_add_executor_job(
            loader.Integration.resolve_from_root,
            self.hass,
            custom_components,
            cf.DOMAIN,
        )
        entry = await self.correction_entry()
        setup = await self.flow(entry).async_step_reconfigure()
        new = await self.flow(entry).async_step_reconfigure(
            dict(SOURCES, add_contracts=["retail"])
        )
        _, retail = await self.start_correction(entry, "retail")
        with patch.object(
            translation, "async_get_integrations", return_value={cf.DOMAIN: integration}
        ):
            for lang in ("sv", "en"):
                labels = await translation.async_get_translations(
                    self.hass, lang, "config", [cf.DOMAIN]
                )
                options = await translation.async_get_translations(
                    self.hass, lang, "selector", [cf.DOMAIN]
                )
                base = f"component.{cf.DOMAIN}.config.step."
                for form in (setup, new, retail):
                    fields = self.serialized(form)
                    prefix = (
                        f"component.{form['handler']}.config.step.{form['step_id']}"
                    )
                    for field in fields:
                        self.assertNotEqual(labels[f"{prefix}.data.{field}"], field)
                    if form is setup:
                        self.assertEqual(
                            labels[f"{prefix}.data.correct_contract"],
                            "Komplettera eller korrigera befintlig avtalsversion"
                            if lang == "sv"
                            else "Complete or correct an existing contract version",
                        )
                        self.assertTrue(
                            labels[f"{prefix}.data_description.correct_contract"]
                        )
                        continue
                    self.assertEqual(
                        labels[f"{prefix}.data.price_vat_basis"],
                        "Moms för spotpriskällan"
                        if lang == "sv"
                        else "VAT for the spot price source",
                    )
                    for field in ("price_entity", "price_vat_basis"):
                        self.assertTrue(labels[f"{prefix}.data_description.{field}"])
                    selector = fields["price_vat_basis"]["selector"]["select"]
                    for choice in selector["options"]:
                        self.assertTrue(
                            options[
                                f"component.{cf.DOMAIN}.selector.{selector['translation_key']}.options.{choice}"
                            ]
                        )
                for name in cf.SCHEDULES:
                    add = labels[f"{base}{name}.description"]
                    edit = labels[f"{base}edit_{name}.description"]
                    new_date = "nytt startdatum" if lang == "sv" else "new start date"
                    self.assertIn(new_date, add)
                    self.assertNotIn(new_date, edit)
                    self.assertIn("låst" if lang == "sv" else "locked", edit)
                    self.assertIn("{dates}", edit)

    async def test_complete_retail_atomically_and_reload_audit(self):
        entry = await self.correction_entry()
        original = dict(entry.data)
        old = original["contract_history"]["retail"][0].copy()
        flow, form = await self.start_correction(entry, "retail")
        data = self.suggested(form)
        self.assertEqual(data["markup_sek_kwh"], "-0.010")
        self.assertNotIn("price_entity", data)
        data.update(price_entity="sensor.example_area", price_vat_basis="included")
        schema, visible = data_entry_flow._strip_hidden_fields(
            form["data_schema"], data
        )
        with patch(
            "homeassistant.util.dt.now", return_value=datetime(2027, 4, 3, tzinfo=UTC)
        ):
            review = await flow.async_step_edit_retail(schema(visible))
            self.assertEqual(review["step_id"], "confirm_correction")
            self.assertEqual(
                review["description_placeholders"]["months"],
                "2026-12, 2027-01, 2027-02",
            )
            self.assertEqual(entry.data, original)
            self.reload.assert_not_called()
            result = await flow.async_step_confirm_correction(
                review["data_schema"]({"confirm": True})
            )
        self.assertEqual(result["reason"], "reconfigure_successful")
        self.reload.assert_called_once_with(entry.entry_id)
        self.assertEqual(
            entry.data["cost_revisions"],
            {"2026-12": 3, "2027-01": 1, "2027-02": 1, "2027-03": 5},
        )
        self.assertEqual(entry.data["contract_corrections"][0]["previous"], old)
        self.assertEqual(
            entry.data["contract_corrections"][0]["previous_revisions"],
            {"2026-12": 2, "2027-01": 0, "2027-02": 0},
        )
        self.assertEqual(
            entry.data["contract_history"]["retail"][0],
            old
            | {"price_entity": "sensor.example_area", "price_vat_basis": "included"},
        )
        self.assertEqual(original["contract_history"]["retail"][0], old)
        self.assertEqual(entry.data["cost_net_total"], "sensor.legacy")
        for key in ("correct_contract", "confirm", "schedule", "add_contracts"):
            self.assertNotIn(key, entry.data)
        self.hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await self.hass.async_block_till_done()
        fresh = ConfigEntries(self.hass, {})
        await fresh.async_initialize()
        restored = fresh.async_get_known_entry(entry.entry_id)
        self.assertEqual(restored.data, entry.data)
        self.assertEqual(restored.options["selected_period"], "2026-12")

    async def test_all_prefilled_and_corrected_without_losing_omitted_values(self):
        entry = await self.correction_entry()
        cases = [
            (
                "grid",
                {
                    "one_peak_per_day": "no",
                    "weekdays_only": "yes",
                    "window_start": "0",
                    "interval_minutes": "15",
                },
                {"fuse_ampere": "20"},
            ),
            (
                "tax",
                {"tax_mode": "manual", "tax_sek_kwh": "0.30"},
                {"tax_sek_kwh": "0.25"},
            ),
            (
                "billing",
                {
                    "mode": "submeter",
                    "grid_fixed_percent": "0",
                    "retail_fixed_percent": "0",
                    "demand_fixed_percent": "0",
                },
                {"measured_energy_share_percent": "95"},
            ),
            (
                "monthly",
                {
                    "preliminary_variable_sek_kwh": "0.038",
                    "invoiced_variable_sek_kwh": "0.043",
                },
                {"invoiced_variable_sek_kwh": "0"},
            ),
        ]
        for name, expected, changes in cases:
            with (
                self.subTest(name=name),
                patch(
                    "homeassistant.util.dt.now",
                    return_value=datetime(2027, 2, 7, tzinfo=UTC),
                ),
            ):
                flow, form = await self.start_correction(entry, name)
                old = self.suggested(form)
                self.assertEqual(old | expected, old)
                review = await getattr(flow, "async_step_" + form["step_id"])(
                    form["data_schema"](changes)
                )
                self.assertEqual(
                    review["description_placeholders"]["months"],
                    "2026-12" if name == "tax" else "2026-12, 2027-01, 2027-02",
                )
                await flow.async_step_confirm_correction({"confirm": True})
                _, updated = await self.start_correction(entry, name)
                self.assertEqual(self.suggested(updated), old | changes)
        self.assertEqual(len(entry.data["contract_corrections"]), 4)
        self.assertEqual(entry.data["cost_revisions"]["2027-01"], 3)

    async def test_abandoned_or_unconfirmed_correction_does_not_save(self):
        entry = await self.correction_entry()
        original = json.dumps(dict(entry.data), sort_keys=True)
        flow, form = await self.start_correction(entry, "retail")
        error = await flow.async_step_edit_retail({"effective_from": "2027-03-01"})
        self.assertEqual(error["errors"]["base"], "invalid_version")
        error = await flow.async_step_edit_retail(self.suggested(form))
        self.assertEqual(error["errors"]["base"], "no_changes")
        error = await flow.async_step_edit_retail({"price_vat_basis": "invalid"})
        self.assertEqual(error["errors"]["base"], "invalid_retail")
        review = await flow.async_step_edit_retail({"price_vat_basis": "included"})
        error = await flow.async_step_confirm_correction(review["data_schema"]({}))
        self.assertEqual(error["errors"]["base"], "confirmation_required")
        del flow
        self.reload.assert_not_called()
        self.assertEqual(json.dumps(dict(entry.data), sort_keys=True), original)

    async def test_concurrent_corrections_never_clobber_new_version(self):
        entry = await self.correction_entry()
        first, _ = await self.start_correction(entry, "monthly")
        second, _ = await self.start_correction(entry, "monthly")
        for flow, value in [(first, "0.012"), (second, "0.017")]:
            await flow.async_step_edit_monthly({"invoiced_variable_sek_kwh": value})
        await first.async_step_confirm_correction({"confirm": True})
        result = await second.async_step_confirm_correction({"confirm": True})
        self.assertEqual(result["reason"], "configuration_changed")
        self.assertEqual(len(entry.data["contract_corrections"]), 1)
        self.assertEqual(
            entry.data["contract_history"]["monthly"][0]["invoiced_variable_sek_kwh"],
            "0.012",
        )

    async def test_correction_crossing_month_boundary_requires_updated_review(self):
        entry = await self.correction_entry()
        flow, _ = await self.start_correction(entry, "monthly")
        with patch(
            "homeassistant.util.dt.now", return_value=datetime(2026, 12, 30, tzinfo=UTC)
        ):
            await flow.async_step_edit_monthly({"invoiced_variable_sek_kwh": "0.01"})
        with patch(
            "homeassistant.util.dt.now", return_value=datetime(2027, 1, 1, tzinfo=UTC)
        ):
            updated = await flow.async_step_confirm_correction({"confirm": True})
        self.assertEqual(updated["errors"]["base"], "periods_changed")
        self.assertEqual(
            updated["description_placeholders"]["months"], "2026-12, 2027-01"
        )
        self.reload.assert_not_called()

    async def test_separate_new_and_existing_actions(self):
        entry = await self.correction_entry()
        flow = self.flow(entry)
        form = await flow.async_step_reconfigure(
            dict(SOURCES, correct_contract="tax", add_contracts=["monthly"])
        )
        self.assertEqual(form["errors"]["base"], "choose_one_action")
        await flow.async_step_reconfigure(dict(SOURCES, add_contracts=["monthly"]))
        form = await flow.async_step_monthly(dict(DATE, invoiced_sek_kwh="1.5"))
        self.assertEqual(form["errors"]["base"], "use_correction")
        self.reload.assert_not_called()

    async def test_edit_translations_and_real_newlines(self):
        for lang in ("sv", "en"):
            root = json.loads(
                (Path(cf.__file__).parent / "translations" / f"{lang}.json").read_text()
            )
            steps = root["config"]["step"]
            for name in (*cf.SCHEDULES, "confirm_correction"):
                desc = steps[name]["description"]
                self.assertNotIn(r"\n", desc)
                self.assertIn("\n\n", desc)
            self.assertIn("price_vat_basis", steps["retail"]["data_description"])
            self.assertIn("{months}", steps["confirm_correction"]["description"])

    async def test_toggle_price_inheritance_and_allocation_units(self):
        entry = await self.correction_entry()
        for basis in ("included", "contract"):
            flow, form = await self.start_correction(entry, "retail")
            review = await flow.async_step_edit_retail(
                form["data_schema"]({"price_vat_basis": basis})
            )
            await flow.async_step_confirm_correction(
                review["data_schema"]({"confirm": True})
            )
        retail = ContractHistory.from_dict(entry.data["contract_history"]).retail[0]
        self.assertIsNone(retail.price_vat_basis)
        self.assertEqual(retail.sensor_basis, "excluded")
        self.assertEqual(
            entry.data["contract_corrections"][-1]["previous"]["price_vat_basis"],
            "included",
        )
        flow, form = await self.start_correction(entry, "billing")
        review = await flow.async_step_edit_billing(
            form["data_schema"]({"retail_fixed_monthly_sek": "35"})
        )
        await flow.async_step_confirm_correction(
            review["data_schema"]({"confirm": True})
        )
        billing = ContractHistory.from_dict(entry.data["contract_history"]).billing[0]
        self.assertIsNone(billing.retail_fixed.percent)
        self.assertEqual(billing.retail_fixed.monthly_sek, 35)
        self.assertEqual(billing.grid_fixed.percent, 0)

    async def test_correction_updates_cost_store_after_reload(self):
        from custom_components.energy_insights.cost_history import CostHistory

        h = ContractHistory()
        for name, fields in [
            (
                "retail",
                {
                    "price_model": "monthly_average_spot",
                    "vat_basis": "excluded",
                    "variable_mode": "latest",
                    "markup_sek_kwh": "0.02",
                },
            ),
            ("grid", {"transfer_sek_kwh": "0", "demand_charge_applies": "yes"}),
            (
                "billing",
                {
                    "mode": "submeter",
                    "measured_energy_share_percent": "100",
                    "retail_fixed_percent": "0",
                    "grid_fixed_percent": "0",
                    "demand_fixed_percent": "0",
                },
            ),
            ("tax", {"tax_mode": "standard"}),
            ("monthly", {"invoiced_variable_sek_kwh": "0.08"}),
        ]:
            h = h.append(cf.record_from_form(name, DATE | fields))
        entry = await self.add_entry(
            dict(SOURCES, cost_engine=True, contract_history=h.to_dict())
        )
        start = datetime(2027, 1, 1, tzinfo=UTC)
        end = datetime(2027, 1, 2, tzinfo=UTC)
        now = datetime(2027, 2, 2, tzinfo=UTC)
        stamp = int(start.timestamp())
        price = "sensor.area"
        meter = SOURCES["energy_total"]
        rows = {
            meter: [{"start": stamp + i * 300, "sum": i + 1} for i in range(-1, 288)],
            price: [
                {"start": stamp + i * 300, "mean": 1.25, "min": 1.25, "max": 1.25}
                for i in range(288)
            ],
        }

        async def sample():
            ledger = CostHistory(self.hass, entry, AsyncMock(side_effect=[rows, {}]))
            ledger._units = AsyncMock(
                side_effect=lambda sources: {
                    k: ("kWh" if k == meter else "SEK/kWh") for k in sources
                }
            )
            out = await ledger.async_period(start, end, now)
            return out, ledger

        before, first = await sample()
        self.assertEqual(before["missing"], ["retail.price_entity"])
        self.assertEqual(before["variable_cost_sources"], ["carried_invoiced"])
        with patch("homeassistant.util.dt.now", return_value=now):
            flow, form = await self.start_correction(entry, "retail")
            review = await flow.async_step_edit_retail(
                form["data_schema"](
                    {"price_entity": price, "price_vat_basis": "included"}
                )
            )
            await flow.async_step_confirm_correction(
                review["data_schema"]({"confirm": True})
            )
            priced, second = await sample()
            self.assertEqual(priced["status"], "estimated")
            self.assertEqual(priced["total_sek"], 526.32)
            self.assertEqual(priced["components_net_sek"]["supply"], 288)
            self.assertEqual(priced["fixed_gross_sek"], 0)
            flow, form = await self.start_correction(entry, "monthly")
            review = await flow.async_step_edit_monthly(
                form["data_schema"]({"invoiced_variable_sek_kwh": "0.03"})
            )
            await flow.async_step_confirm_correction(
                review["data_schema"]({"confirm": True})
            )
        corrected, third = await sample()
        self.assertEqual(corrected["total_sek"], 508.32)
        self.assertEqual(corrected["revisions"], {"2027-01": 2})
        self.assertEqual(third.records["2027-01-01@0"], first.records["2027-01-01@0"])
        self.assertEqual(third.records["2027-01-01@1"], second.records["2027-01-01@1"])
        self.assertIn("2027-01-01@2", third.records)
