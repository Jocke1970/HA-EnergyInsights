"""Forward-only parallel meter. Never used as a settlement input."""

from decimal import Decimal as D

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .meter_sync import continuous


class Shadow:
    """Compare cumulative readings from the first valid event, without backfill."""

    def __init__(self, hass, entry, calibration):
        self.hass = hass
        self.calibration = calibration
        self.archive = entry.runtime_data.archive
        self.store = Store(
            hass,
            1,
            f"{DOMAIN}.continuous.{entry.entry_id}",
            atomic_writes=True,
            serialize_in_event_loop=True,
        )
        self.data = None
        self.status = "waiting"
        self.listeners = set()
        self.pending = False
        self.resumed = False

    async def start(self):
        self.data = await self.store.async_load()
        self.resumed = self.data is not None
        self.sample()
        self.remove = async_track_state_change_event(
            self.hass, [self.calibration.source], self.changed
        )

    @callback
    def changed(self, event):
        before = self.data
        status = self.status
        self.sample(event)
        if before is self.data and status == self.status:
            # Even with a paused shadow, statistics must still follow the raw meter.
            if status == "tracking":
                return
        for listener in tuple(self.listeners):
            listener()

    @callback
    def checkpoint(self):
        self.pending = False
        return self.data

    async def stop(self):
        if self.remove:
            self.remove()
            self.remove = None
        if self.pending:
            await self.store.async_save(self.checkpoint())

    def sample(self, event=None):
        # Consume queued changes in order even if HA already has a later reading.
        source_state = event.data["new_state"] if event else None
        raw = (
            self.calibration._raw(source_state)
            if event
            and source_state is not self.hass.states.get(self.calibration.source)
            else self.calibration.raw()
        )
        source = self.calibration.source
        if self.data and self.data["source"] != source:
            self.status = "source_changed"
            return
        if raw is None:
            self.status = "unavailable"
            return
        if self.archive.state is None:
            self.status = "journal_unavailable"
            return
        journal = self.archive.state.get("meter_journal", [])
        stamp = dt_util.utcnow().isoformat()
        try:
            value = continuous(raw, journal)
        except ValueError:
            self.status = "unresolved"
            return
        ids = [t["id"] for t in journal]
        if len(set(ids)) != len(ids) or value < 0:
            self.status = "unresolved"
            return
        prior = self.data
        if prior is None:
            self.data = dict(
                source=source,
                start=stamp,
                initial_raw=str(raw),
                initial=str(value),
                raw=str(raw),
                value=str(value),
                cutoff=stamp,
                increments=0,
                jumps=0,
                verified=ids,
            )
        else:
            if prior["jumps"]:
                self.status = "jump"
                return
            old = prior["verified"]
            if ids[: len(old)] != old:
                self.status = "unresolved"
                return
            step = value - D(prior["value"])
            if not step and ids == old:
                self.status = "tracking"
                return
            # A large step is ambiguous even after downtime. Never silently rebase.
            if step < 0 or step > D("1"):
                self.data = dict(
                    prior, jumps=1, suspected_at=stamp, suspected_raw=str(raw)
                )
            else:
                self.data = dict(
                    prior,
                    raw=str(raw),
                    value=str(value),
                    cutoff=stamp,
                    increments=prior["increments"] + int(step > 0),
                    verified=ids,
                )
        self.status = "jump" if self.data["jumps"] else "tracking"
        urgent = not prior or self.data["jumps"] or ids != prior["verified"]
        if not self.pending or urgent:
            self.pending = True
            self.store.async_delay_save(self.checkpoint, 1 if urgent else 60)

    def diagnostics(self):
        result = dict(status=self.status, resumed=self.resumed)
        if not self.data or self.status == "source_changed":
            return result
        data = self.data
        raw = D(data["raw"]) - D(data["initial_raw"])
        delta = D(data["value"]) - D(data["initial"])
        return dict(
            result,
            start=data["start"],
            cutoff=data["cutoff"],
            raw_delta=float(raw),
            continuous_delta=float(delta),
            deviation=float(delta - raw),
            increments=data["increments"],
            jumps=data["jumps"],
            suspected_at=data.get("suspected_at"),
            kwh=float(data["value"]) if self.status == "tracking" else None,
        )


class ContinuousEnergy(SensorEntity):
    """No statistics class until reset and outage handling are field validated."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "continuous_energy"
    _attr_unique_id = "energy_insights_continuous_energy"
    _attr_native_unit_of_measurement = "kWh"
    _attr_device_class = SensorDeviceClass.ENERGY

    def __init__(self, shadow):
        self.shadow = shadow
        self._attr_device_info = shadow.calibration.device
        self.entity_id = "sensor.energy_insights_continuous_energy"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.shadow.listeners.add(self.async_write_ha_state)
        self.async_on_remove(
            lambda: self.shadow.listeners.discard(self.async_write_ha_state)
        )

    @property
    def available(self):
        return self.shadow.status == "tracking"

    @property
    def native_value(self):
        return D(self.shadow.data["value"]) if self.available else None
