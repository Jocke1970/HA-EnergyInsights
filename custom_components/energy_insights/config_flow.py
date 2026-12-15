"""Config flow for Energy Insights."""

from __future__ import annotations

from typing import Any, override

import probatio
from homeassistant import data_entry_flow
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import Platform
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONTRACT_CORRECTIONS,
    CONF_CONTRACT_HISTORY,
    CONF_COST_ENGINE,
    CONF_COST_GROSS_TOTAL,
    CONF_COST_NET_TOTAL,
    CONF_COST_REVISIONS,
    CONF_CURRENT_MONTH_COST_GROSS,
    CONF_CURRENT_MONTH_COST_NET,
    CONF_CURRENT_MONTH_ENERGY,
    CONF_ENERGY_TOTAL,
    CONF_HISTORY_START,
    CONF_POWER,
    CONF_PRICE_NET,
    DEFAULT_HISTORY_START,
    DOMAIN,
    NAME,
)
from .contract_changes import affected_months, merge_fields
from .contracts import (
    ALLOCATIONS,
    SCHEDULES,
    BillingMode,
    ContractHistory,
    DuplicateEffectiveDate,
    PriceModel,
    TaxMode,
    VariableMode,
    VatBasis,
    record_from_form,
)

_ADD_CONTRACTS = "add_contracts"
_CORRECT = "correct_contract"


def _choice(key: str, options, *, multiple: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(options),
            translation_key=key,
            multiple=multiple,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _when(key, field, value):
    """Older HA versions still validate through the contract model."""
    marker = getattr(data_entry_flow, "Optional", None)
    if marker is None:
        return probatio.Optional(key)
    return marker(
        key,
        visible={
            "field": field,
            "value": value,
            "operator": "in" if isinstance(value, list) else "eq",
        },
    )


def _contract_schema(name: str, locked_date: str | None = None) -> probatio.Schema:
    """Use text inputs for exact decimal amounts, including decimal commas."""
    fields: dict[Any, Any] = {
        probatio.Required("effective_from"): selector.DateSelector()
    }
    if locked_date:
        fields = {
            probatio.Required(
                "effective_from", default=locked_date
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[locked_date], mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        }
    if name in ("retail", "grid"):
        fields[probatio.Optional("provider")] = selector.TextSelector()
        fields[probatio.Optional("vat_basis")] = _choice("vat_basis", VatBasis)
        fields[probatio.Optional("monthly_fee_sek")] = selector.TextSelector()
        fields[probatio.Optional("annual_fee_sek")] = selector.TextSelector()
    if name == "retail":
        fields[probatio.Optional("price_model")] = _choice("price_model", PriceModel)
        fields[_when("fixed_price_sek_kwh", "price_model", "fixed")] = (
            selector.TextSelector()
        )
        fields[probatio.Optional("markup_sek_kwh")] = selector.TextSelector()
        fields[
            _when("price_entity", "price_model", ["spot", "monthly_average_spot"])
        ] = _sensor_selector()
        fields[
            _when("price_vat_basis", "price_model", ["spot", "monthly_average_spot"])
        ] = _choice("price_vat_basis", ["contract", *VatBasis])
        fields[probatio.Optional("variable_mode")] = _choice(
            "variable_mode", VariableMode
        )
        fields[_when("variable_sek_kwh", "variable_mode", "dated")] = (
            selector.TextSelector()
        )
    elif name == "grid":
        fields[probatio.Optional("fuse_ampere")] = selector.TextSelector()
        fields[probatio.Optional("transfer_sek_kwh")] = selector.TextSelector()
        fields[probatio.Optional("demand_charge_applies")] = _choice(
            "demand_charge_applies", ("yes", "no")
        )
        for key in ("demand_sek_kw", "peak_count"):
            fields[_when(key, "demand_charge_applies", "yes")] = selector.TextSelector()
        fields[_when("interval_minutes", "demand_charge_applies", "yes")] = _choice(
            "interval_minutes", ("15", "30", "60")
        )
        fields[_when("one_peak_per_day", "demand_charge_applies", "yes")] = _choice(
            "yes_no", ("yes", "no")
        )
        for key in (
            "window_transfer_sek_kwh",
            "window_start",
            "window_end",
            "active_months",
            "excluded_dates",
        ):
            fields[probatio.Optional(key)] = selector.TextSelector()
        fields[probatio.Optional("weekdays_only")] = _choice("yes_no", ("yes", "no"))
    elif name == "monthly":
        fields[probatio.Optional("preliminary_sek_kwh")] = selector.TextSelector()
        fields[probatio.Optional("invoiced_sek_kwh")] = selector.TextSelector()
        for key in (
            "preliminary_variable_sek_kwh",
            "invoiced_variable_sek_kwh",
            "site_demand_gross_sek",
        ):
            fields[probatio.Optional(key)] = selector.TextSelector()
    elif name == "tax":
        fields[probatio.Optional("tax_mode")] = _choice("tax_mode", TaxMode)
        fields[_when("tax_sek_kwh", "tax_mode", "manual")] = selector.TextSelector()
    else:
        fields[probatio.Optional("mode")] = _choice("mode", BillingMode)
        fields[_when("measured_energy_share_percent", "mode", "submeter")] = (
            selector.TextSelector()
        )
        for key in ALLOCATIONS:
            fields[_when(f"{key}_percent", "mode", "submeter")] = (
                selector.TextSelector()
            )
            fields[_when(f"{key}_monthly_sek", "mode", "submeter")] = (
                selector.TextSelector()
            )
    return probatio.Schema(fields)


def _sensor_selector(
    device_class: SensorDeviceClass | None = None,
) -> selector.EntitySelector:
    """Let HA list live sensors, with a class filter only when requested."""
    config = selector.EntitySelectorConfig(domain=Platform.SENSOR)
    # HA serializes an explicit None as [], which matches no device class.
    if device_class is not None:
        config["device_class"] = device_class
    return selector.EntitySelector(config)


def _price_selector(hass) -> selector.EntitySelector:
    """Return a sensor selector backed by the live state machine."""
    sensor_entities = sorted(
        state.entity_id for state in hass.states.async_all("sensor")
    )
    return selector.EntitySelector(
        selector.EntitySelectorConfig(
            domain=Platform.SENSOR,
            include_entities=sensor_entities,
        )
    )


def _schema(hass, *, reconfigure=False) -> probatio.Schema:
    """Return the Energy Insights source schema."""
    return probatio.Schema(
        {
            probatio.Required(CONF_ENERGY_TOTAL): _sensor_selector(
                SensorDeviceClass.ENERGY
            ),
            probatio.Required(CONF_POWER): _sensor_selector(SensorDeviceClass.POWER),
            probatio.Optional(CONF_PRICE_NET): _price_selector(hass),
            probatio.Optional(CONF_COST_GROSS_TOTAL): _sensor_selector(),
            probatio.Optional(CONF_COST_NET_TOTAL): _sensor_selector(),
            probatio.Optional(CONF_CURRENT_MONTH_ENERGY): _sensor_selector(
                SensorDeviceClass.ENERGY
            ),
            probatio.Optional(CONF_CURRENT_MONTH_COST_GROSS): _sensor_selector(),
            probatio.Optional(CONF_CURRENT_MONTH_COST_NET): _sensor_selector(),
            probatio.Required(
                CONF_HISTORY_START, default=DEFAULT_HISTORY_START
            ): selector.DateSelector(),
            probatio.Optional(CONF_COST_ENGINE): selector.BooleanSelector(),
            **(
                {
                    probatio.Optional(_CORRECT): _choice(_ADD_CONTRACTS, SCHEDULES),
                    _when(
                        "recalculate_month", CONF_COST_ENGINE, True
                    ): selector.DateSelector(),
                }
                if reconfigure
                else {}
            ),
            probatio.Optional(_ADD_CONTRACTS): _choice(
                _ADD_CONTRACTS, SCHEDULES, multiple=True
            ),
        }
    )


class EnergyInsightsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Energy Insights."""

    VERSION = 1

    _original: dict[str, Any] | None = None
    _sources: dict[str, Any]
    _pending: list[str]
    _history: ContractHistory
    _editing = None
    _corrected: ContractHistory
    _affected: list[str]

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure Energy Insights source entities."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            return self._start(user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(self.hass),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure Energy Insights source entities."""
        entry = self._get_reconfigure_entry()

        if user_input is not None:
            if self._original is not None and entry.data != self._original:
                return self.async_abort(reason="configuration_changed")
            if user_input.get(_CORRECT) and (
                user_input.get(_ADD_CONTRACTS) or user_input.get("recalculate_month")
            ):
                return self.async_show_form(
                    step_id="reconfigure",
                    data_schema=self.add_suggested_values_to_schema(
                        _schema(self.hass, reconfigure=True), user_input
                    ),
                    errors={"base": "choose_one_action"},
                )
            return self._start(user_input, dict(entry.data))

        self._original = dict(entry.data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema(self.hass, reconfigure=True),
                dict(entry.data),
            ),
        )

    def _start(self, user_input, original=None) -> ConfigFlowResult:
        """Stage edits locally. Only load contracts when explicitly requested."""
        self._original = original
        self._sources = dict(user_input)
        correction = self._sources.pop("recalculate_month", None)
        if original and correction and self._sources.get(CONF_COST_ENGINE):
            self._revise([correction[:7]])
        edit = self._sources.pop(_CORRECT, None)
        selected = self._sources.pop(_ADD_CONTRACTS, [])
        if edit:
            selected = [edit]
        self._pending = [key for key in SCHEDULES if key in selected]
        if self._pending:
            try:
                self._history = (
                    ContractHistory.from_dict(original[CONF_CONTRACT_HISTORY])
                    if original and CONF_CONTRACT_HISTORY in original
                    else ContractHistory()
                )
            except ValueError:
                return self.async_abort(reason="invalid_contract_history")
        if edit:
            if edit not in SCHEDULES or not getattr(self._history, edit):
                return self.async_abort(reason="no_versions")
            return self._version_form()
        return self._next_step()

    def _version_form(self, error=None):
        rows = getattr(self._history, self._pending[0])
        dates = sorted((r.effective_from.isoformat() for r in rows), reverse=True)
        return self.async_show_form(
            step_id="select_version",
            data_schema=probatio.Schema(
                {
                    probatio.Required("schedule", default=self._pending[0]): _choice(
                        _ADD_CONTRACTS, [self._pending[0]]
                    ),
                    probatio.Required("effective_from"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=dates, mode=selector.SelectSelectorMode.DROPDOWN
                        )
                    ),
                }
            ),
            errors={"base": error} if error else {},
        )

    async def async_step_select_version(self, user_input=None):
        if user_input is None:
            return self._version_form()
        rows = getattr(self._history, self._pending[0])
        self._editing = next(
            (
                r
                for r in rows
                if r.effective_from.isoformat() == user_input.get("effective_from")
            ),
            None,
        )
        if self._editing is None:
            return self._version_form("invalid_version")
        return self._contract_form()

    def _months(self):
        return affected_months(
            self._history,
            self._corrected,
            self._pending[0],
            self._editing.effective_from,
            dt_util.now().date(),
        )

    def _review(self, error=None):
        self._affected = self._months()
        return self.async_show_form(
            step_id="confirm_correction",
            data_schema=probatio.Schema(
                {
                    probatio.Required("schedule", default=self._pending[0]): _choice(
                        _ADD_CONTRACTS, [self._pending[0]]
                    ),
                    probatio.Required(
                        "confirm", default=False
                    ): selector.BooleanSelector(),
                }
            ),
            description_placeholders={
                "date": self._editing.effective_from.isoformat(),
                "months": ", ".join(self._affected) or "—",
            },
            errors={"base": error} if error else {},
            last_step=True,
        )

    def _revise(self, months):
        prior = self._original.get(CONF_COST_REVISIONS, {})
        revisions = dict(self._sources.get(CONF_COST_REVISIONS, prior))
        for month in months:
            revisions[month] = prior.get(month, 0) + 1
        self._sources[CONF_COST_REVISIONS] = revisions

    async def async_step_confirm_correction(self, user_input=None):
        """One config entry update publishes history, audit and revision pointers."""
        if user_input is None:
            return self._review()
        if user_input.get("confirm") is not True:
            return self._review("confirmation_required")
        if self._months() != self._affected:
            return self._review("periods_changed")
        name = self._pending[0]
        stamp = self._editing.effective_from.isoformat()
        old = next(
            r
            for r in self._original[CONF_CONTRACT_HISTORY][name]
            if r["effective_from"] == stamp
        )
        prior = self._original.get(CONF_COST_REVISIONS, {})
        audit = {
            "schedule": name,
            "previous": old,
            "corrected_at": dt_util.utcnow().isoformat(),
            "previous_revisions": {
                month: prior.get(month, 0) for month in self._affected
            },
        }
        self._sources[CONF_CONTRACT_CORRECTIONS] = [
            *self._original.get(CONF_CONTRACT_CORRECTIONS, []),
            audit,
        ]
        self._sources[CONF_CONTRACT_HISTORY] = self._corrected.to_dict()
        self._revise(self._affected)
        self._pending.pop(0)
        return self._next_step()

    def _next_step(self) -> ConfigFlowResult:
        """Commit all schedules together, or leave the entry untouched on cancel."""
        if self._pending:
            return self._contract_form()
        if self._original is None:
            if self._async_current_entries():
                return self.async_abort(reason="single_instance_allowed")
            return self.async_create_entry(title=NAME, data=self._sources)

        entry = self._get_reconfigure_entry()
        if entry.data != self._original:
            return self.async_abort(reason="configuration_changed")
        return self.async_update_reload_and_abort(entry, data_updates=self._sources)

    def _contract_form(self, user_input=None, error=None) -> ConfigFlowResult:
        name = self._pending[0]
        history = getattr(self._history, name)
        dates = sorted(row.effective_from.isoformat() for row in history)
        locked = None
        if self._editing:
            locked = self._editing.effective_from.isoformat()
            dates = [locked]
            user_input = merge_fields(self._editing, user_input or {}) | {
                "effective_from": locked
            }
        return self.async_show_form(
            step_id=f"edit_{name}" if self._editing else name,
            data_schema=self.add_suggested_values_to_schema(
                _contract_schema(name, locked), user_input
            ),
            description_placeholders={"dates": ", ".join(dates) or "—"},
            errors={"base": error} if error else {},
            last_step=self._editing is None and len(self._pending) == 1,
        )

    def _add_record(self, user_input) -> ConfigFlowResult:
        if user_input is None:
            return self._contract_form()
        name = self._pending[0]
        try:
            if self._editing:
                stamp = self._editing.effective_from.isoformat()
                if user_input.get("effective_from", stamp) != stamp:
                    return self._contract_form(user_input, "invalid_version")
                record = record_from_form(name, merge_fields(self._editing, user_input))
                if record == self._editing:
                    return self._contract_form(user_input, "no_changes")
                self._corrected = self._history.correct(
                    name, self._editing.effective_from, record
                )
                return self._review()
            before = self._history
            record = record_from_form(name, user_input)
            if (
                name == "monthly"
                and self._original
                and before.retail
                and any(
                    r.effective_from == record.effective_from for r in before.monthly
                )
            ):
                # Once retail terms exist, route even an additive invoice
                # through review, including any downstream carried rates.
                return self._contract_form(user_input, "use_correction")
            self._history = self._history.append(record)
        except DuplicateEffectiveDate:
            return self._contract_form(user_input, "duplicate_date")
        except ValueError:
            return self._contract_form(user_input, f"invalid_{name}")
        if (
            name == "monthly"
            and self._original
            and (
                self._original.get(CONF_COST_ENGINE)
                or self._original.get(CONF_CONTRACT_HISTORY, {}).get("retail")
            )
            and any(v for k, v in user_input.items() if k != "effective_from")
        ):
            # Preserve the old day records even when settling an earlier estimate.
            months = affected_months(
                before, self._history, name, record.effective_from, dt_util.now().date()
            )
            self._revise(months or [record.effective_from.isoformat()[:7]])
        self._pending.pop(0)
        if not self._pending:
            self._sources[CONF_CONTRACT_HISTORY] = self._history.to_dict()
        return self._next_step()

    async def async_step_retail(self, user_input=None) -> ConfigFlowResult:
        """Add a retail snapshot."""
        return self._add_record(user_input)

    async def async_step_grid(self, user_input=None) -> ConfigFlowResult:
        """Add a grid snapshot."""
        return self._add_record(user_input)

    async def async_step_billing(self, user_input=None) -> ConfigFlowResult:
        """Add a billing agreement."""
        return self._add_record(user_input)

    async def async_step_monthly(self, user_input=None) -> ConfigFlowResult:
        """Record a preliminary or invoiced monthly rate."""
        return self._add_record(user_input)

    async def async_step_tax(self, user_input=None) -> ConfigFlowResult:
        """Add a dated tax rule."""
        return self._add_record(user_input)

    # Separate translation keys for corrections, with the same validation and review.
    async_step_edit_retail = async_step_retail
    async_step_edit_grid = async_step_grid
    async_step_edit_billing = async_step_billing
    async_step_edit_monthly = async_step_monthly
    async_step_edit_tax = async_step_tax
