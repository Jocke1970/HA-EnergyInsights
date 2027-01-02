"""Display-only meter correction. No statistics or settlement inputs."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from math import isfinite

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
        if call.service == "report_meter_status":
            await coordinator.calibration.report(**call.data)
        else:
            await coordinator.calibration.apply(call.data.get("reference_kwh"))
        if hasattr(coordinator, "async_update_listeners"):
            coordinator.async_update_listeners()

    for action, fields in (
        (
            "calibrate_meter",
            {probatio.Required("reference_kwh"): probatio.Coerce(float)},
        ),
        ("reset_calibration", {}),
        (
            "report_meter_status",
            {
                probatio.Required("source"): str,
                probatio.Required("status"): int,
                probatio.Required("observed_at"): str,
                probatio.Required("uncached"): bool,
            },
        ),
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
        self.status_store = Store(
            hass, 1, f"{DOMAIN}.meter_status.{entry.entry_id}", atomic_writes=True
        )
        self.status = None
        self.on_report = None
        self.health_listeners = set()
        self._reading = None

    async def load(self):
        self.history = await self.store.async_load() or []
        report = await self.status_store.async_load()
        if report and report["source"] == self.source:
            self.status = report
        if self.history and self.history[-1]["source"] == self.source:
            self.publish()

    async def report(self, source, status, observed_at, uncached):
        """Accept only an explicit, recent administrator attestation for this source."""
        async with self.lock:
            stamp = dt_util.parse_datetime(observed_at)
            if (
                source != self.source
                or uncached is not True
                or type(status) is not int
                or not 0 <= status <= 255
                or not stamp
                or stamp.tzinfo is None
                or not timedelta(0) <= dt_util.utcnow() - stamp <= timedelta(minutes=5)
                or (
                    self.status
                    and stamp <= dt_util.parse_datetime(self.status["observed_at"])
                )
            ):
                raise ServiceValidationError("Invalid or stale Metering status report")
            report = dict(
                source=source,
                status=status,
                observed_at=dt_util.as_utc(stamp).isoformat(),
            )
            await self.status_store.async_save(report)
            if await self.status_store.async_load() != report:
                raise ServiceValidationError("Status storage failed")
            self.status = report
            if self.on_report:
                self.on_report()
            for listener in tuple(self.health_listeners):
                listener()

    def diagnostics(self):
        if not self.status:
            return dict(
                state="unknown", observed_at=None, check_meter=None, low_battery=None
            )
        bits = self.status["status"]
        age = dt_util.utcnow() - dt_util.parse_datetime(self.status["observed_at"])
        state = ("ok", "meter", "battery", "both")[bits & 3]
        if age >= timedelta(days=1):
            state = "stale"
        elif age < timedelta(0) or (bits and not bits & 3):
            state = "unknown"
        known = state not in ("unknown", "stale")
        return dict(
            state=state,
            check_meter=bool(bits & 1) if known else None,
            low_battery=bool(bits & 2) if known else None,
            **self.status,
        )

    def reading(self):
        """Share one calculation across both entities for this exact HA state."""
        state = self.hass.states.get(self.source)
        if (
            self._reading
            and self._reading[0] is state
            and self._reading[1] is self.history
        ):
            return self._reading[2]
        raw = self._raw(state)
        offset = Decimal(self.history[-1]["offset_kwh"]) if self.sensor else Decimal(0)
        calibrated = raw + offset if raw is not None and self.sensor else None
        values = raw, offset, calibrated
        self._reading = state, self.history, values
        return values

    def raw(self):
        return self.reading()[0]

    @staticmethod
    def _raw(state):
        if not state or state.attributes.get("restored"):
            return None
        unit = state.attributes.get("unit_of_measurement")
        value = number(state.state)
        if unit not in EnergyConverter.VALID_UNITS or value is None or value < 0:
            return None
        if not isfinite(float(value)):
            return None
        result = value * Decimal(str(EnergyConverter.convert(1, unit, "kWh")))
        return result if isfinite(float(result)) else None

    async def apply(self, reference):
        async with self.lock:
            raw = self.raw()
            target = number(reference)
            if reference is not None and (
                raw is None
                or target is None
                or target < 0
                or not isfinite(float(target))
            ):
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
        return self.calibration.reading()[2]

    @property
    def extra_state_attributes(self):
        raw = self.calibration.raw()
        return dict(
            raw_kwh=float(raw) if raw is not None else None,
            last_calibration=self.calibration.history[-1],
            history_count=len(self.calibration.history),
        )
