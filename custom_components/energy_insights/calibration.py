"""Display-only meter correction. No statistics or settlement inputs."""

import asyncio
from decimal import Decimal

import probatio
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .const import CONF_ENERGY_TOTAL, DOMAIN
from .cost_intervals import number


def register_calibration(hass):
    async def handle(call):
        entries = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state is ConfigEntryState.LOADED
        ]
        if len(entries) != 1:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="calibration_failed"
            )
        coordinator = entries[0].runtime_data
        await coordinator.calibration.apply(call.data.get("reference_kwh"))
        if hasattr(coordinator, "async_update_listeners"):
            coordinator.async_update_listeners()

    for action, fields in (
        (
            "calibrate_meter",
            {probatio.Required("reference_kwh"): probatio.Coerce(float)},
        ),
        ("reset_calibration", {}),
    ):
        async_register_admin_service(
            hass, DOMAIN, action, handle, probatio.Schema(fields)
        )


class Calibration:
    def __init__(self, hass, entry, add, device):
        self.hass = hass
        self.source = entry.data[CONF_ENERGY_TOTAL]
        self.store = Store(
            hass, 1, f"{DOMAIN}.calibration.{entry.entry_id}", atomic_writes=True
        )
        self.lock = asyncio.Lock()
        self.history = []
        self.sensor = None
        self.add = add
        self.device = device

    async def load(self):
        self.history = await self.store.async_load() or []
        if self.history and self.history[-1]["source"] == self.source:
            self.publish()

    def raw(self):
        state = self.hass.states.get(self.source)
        if not state or state.attributes.get("restored"):
            return None
        unit = state.attributes.get("unit_of_measurement")
        value = number(state.state)
        if unit not in EnergyConverter.VALID_UNITS or value is None or value < 0:
            return None
        return value * Decimal(str(EnergyConverter.convert(1, unit, "kWh")))

    async def apply(self, reference):
        async with self.lock:
            raw = self.raw()
            target = number(reference)
            if reference is not None and (raw is None or target is None or target < 0):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="calibration_failed"
                )
            event = dict(
                source=self.source,
                timestamp=dt_util.utcnow().isoformat(),
                reference_kwh=str(target) if target is not None else None,
                raw_kwh=str(raw) if raw is not None else None,
                offset_kwh=str(target - raw) if target is not None else "0",
            )
            history = [*self.history, event]
            await self.store.async_save(history)
            if await self.store.async_load() != history:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="calibration_failed"
                )
            self.history = history
            self.publish()

    def publish(self):
        if self.sensor is None:
            self.sensor = CalibratedMeter(self)
            self.add([self.sensor])
        elif self.sensor.hass:
            self.sensor.async_write_ha_state()


class CalibratedMeter(SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "calibrated_meter"
    _attr_unique_id = "energy_insights_calibrated_meter"
    _attr_native_unit_of_measurement = "kWh"
    _attr_should_poll = False
    _attr_icon = "mdi:counter"
    _unrecorded_attributes = frozenset({"last_calibration", "raw_kwh", "history_count"})

    def __init__(self, calibration):
        self.calibration = calibration
        self._attr_device_info = calibration.device
        self.entity_id = "sensor.energy_insights_calibrated_meter"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        @callback
        def changed(event):
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self.calibration.source], changed
            )
        )

    @property
    def native_value(self):
        raw = self.calibration.raw()
        if raw is None:
            return None
        return raw + Decimal(self.calibration.history[-1]["offset_kwh"])

    @property
    def extra_state_attributes(self):
        raw = self.calibration.raw()
        return dict(
            raw_kwh=float(raw) if raw is not None else None,
            last_calibration=self.calibration.history[-1],
            history_count=len(self.calibration.history),
        )
