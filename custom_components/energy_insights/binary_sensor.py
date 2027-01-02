"""Optional electric meter warnings. No device I/O."""

from datetime import timedelta

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util


async def async_setup_entry(hass, entry, async_add_entities):
    cal = entry.runtime_data.calibration
    async_add_entities(
        [
            WarningSensor(cal, "low_battery", BinarySensorDeviceClass.BATTERY),
            WarningSensor(cal, "check_meter", BinarySensorDeviceClass.PROBLEM),
        ]
    )


class WarningSensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_should_poll = False

    def __init__(self, calibration, key, device_class):
        self.cal = calibration
        self.key = key
        self._attr_device_info = calibration.device
        self._attr_translation_key = key
        self._attr_device_class = device_class
        self._attr_unique_id = f"energy_insights_{key}"
        self.entity_id = f"binary_sensor.{self._attr_unique_id}"
        self.cancel = None

    @property
    def is_on(self):
        return self.cal.diagnostics()[self.key]

    @property
    def available(self):
        return self.is_on is not None

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.cal.health_listeners.add(self.refresh)
        self.async_on_remove(self.cleanup)
        self.schedule()

    @callback
    def cleanup(self):
        self.cal.health_listeners.discard(self.refresh)
        if self.cancel:
            self.cancel()

    @callback
    def refresh(self, now=None):
        self.schedule()
        self.async_write_ha_state()

    def schedule(self):
        if self.cancel:
            self.cancel()
            self.cancel = None
        if self.cal.status:
            when = dt_util.parse_datetime(self.cal.status["observed_at"]) + timedelta(
                days=1
            )
            if when > dt_util.utcnow():
                self.cancel = async_track_point_in_utc_time(
                    self.hass, self.refresh, when
                )
