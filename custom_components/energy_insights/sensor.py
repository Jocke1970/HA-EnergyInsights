"""Sensor platform for Energy Insights."""

from __future__ import annotations

from datetime import timedelta
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import EnergyInsightsConfigEntry
from .calibration import Calibration
from .continuous import ContinuousEnergy, Shadow
from .const import (
    CONF_CONTRACT_HISTORY,
    CONF_COST_ENGINE,
    DOMAIN,
    NAME,
    STATISTICS_SENSOR_UNIQUE_ID,
    VERSION,
)
from .contracts import ContractHistory, PriceModel, active_on
from .coordinator import EnergyInsightsCoordinator
from .live_prices import Reading, current_price
from .manual_services import public

_CURRENT = "current_gross_price"
_SENSORS = (
    *(
        SensorEntityDescription(
            key=key,
            translation_key=key,
            native_unit_of_measurement="SEK/kWh",
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=4,
            icon="mdi:lightning-bolt",
        )
        for key in (_CURRENT, "monthly_gross_price", "monthly_net_price")
    ),
    SensorEntityDescription(
        key="monthly_cost",
        translation_key="monthly_cost",
        native_unit_of_measurement="SEK",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        icon="mdi:cash",
    ),
    # A projection is not a running total. HA only permits TOTAL for monetary sensors.
    SensorEntityDescription(
        key="monthly_forecast",
        translation_key="monthly_forecast",
        native_unit_of_measurement="SEK",
        device_class=SensorDeviceClass.MONETARY,
        suggested_display_precision=2,
        icon="mdi:chart-line",
    ),
)


def _device(coordinator):
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
        name=NAME,
        manufacturer="Jocke1970",
        model="Energy Insights",
        sw_version=VERSION,
    )


async def async_setup_entry(
    hass,
    entry: EnergyInsightsConfigEntry,
    async_add_entities,
) -> None:
    """Set up Energy Insights sensor entities."""
    registry = er.async_get(hass)
    current_entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, STATISTICS_SENSOR_UNIQUE_ID
    )
    target_entity_id = "sensor.energy_insights_statistik"
    if (
        current_entity_id
        and current_entity_id != target_entity_id
        and registry.async_get(target_entity_id) is None
    ):
        registry.async_update_entity(current_entity_id, new_entity_id=target_entity_id)

    entities: list[SensorEntity] = [EnergyInsightsStatisticsSensor(entry.runtime_data)]
    if entry.data.get(CONF_COST_ENGINE) is True:
        config = entry.data.get(CONF_CONTRACT_HISTORY)
        try:
            history = ContractHistory.from_dict(config) if config else ContractHistory()
        except ValueError:
            # CostHistory reports the error. Keep the legacy statistics entity usable.
            history = ContractHistory()
        entities.extend(
            EnergyInsightsCostSensor(entry.runtime_data, description, history)
            for description in _SENSORS
        )
    entry.runtime_data.calibration = Calibration(
        hass, entry, async_add_entities, _device(entry.runtime_data)
    )
    await entry.runtime_data.calibration.load()
    shadow = Shadow(hass, entry, entry.runtime_data.calibration)
    entry.runtime_data.shadow = shadow
    await shadow.start()
    entities.append(ContinuousEnergy(shadow))
    async_add_entities(entities)


class EnergyInsightsStatisticsSensor(
    CoordinatorEntity[EnergyInsightsCoordinator], SensorEntity
):
    """Expose calculated statistics for the selected period."""

    # Keep persistent history and archive diagnostics out of Recorder.
    _unrecorded_attributes = frozenset(
        {"cost_history", "archive", "price_recovery", "meter", "manual_energy"}
    )
    _attr_has_entity_name = True
    _attr_translation_key = "statistics"
    _attr_icon = "mdi:chart-box-outline"
    _attr_unique_id = STATISTICS_SENSOR_UNIQUE_ID
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR

    def __init__(self, coordinator: EnergyInsightsCoordinator) -> None:
        """Initialize the statistics sensor."""
        super().__init__(coordinator)
        self._attr_device_info = _device(coordinator)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        calibration = self.coordinator.calibration
        previous = calibration.reading()
        cancel = None

        @callback
        def expire(_now):
            nonlocal cancel
            cancel = None
            self.async_write_ha_state()

        @callback
        def schedule():
            nonlocal cancel
            if cancel:
                cancel()
                cancel = None
            if calibration.status:
                when = dt_util.parse_datetime(
                    calibration.status["observed_at"]
                ) + timedelta(days=1)
                if when > dt_util.utcnow():
                    cancel = async_track_point_in_utc_time(self.hass, expire, when)

        @callback
        def cleanup():
            calibration.on_report = None
            if cancel:
                cancel()

        calibration.on_report = schedule
        schedule()
        self.async_on_remove(cleanup)

        @callback
        def changed():
            nonlocal previous
            current = calibration.reading()
            if current != previous:
                previous = current
                self.async_write_ha_state()

        listeners = self.coordinator.shadow.listeners
        listeners.add(changed)
        self.async_on_remove(lambda: listeners.discard(changed))

    @property
    @override
    def suggested_object_id(self) -> str:
        """Return a stable entity object id independent of UI language."""
        return "energy_insights_statistik"

    @property
    def native_value(self) -> float | None:
        """Return energy for the selected period."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.energy_kwh

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Return statistics used by the dashboard card."""
        data = self.coordinator.data
        if data is None:
            return {
                "backend_version": VERSION,
                "recorder_status": "waiting",
            }

        calibration = getattr(self.coordinator, "calibration", None)
        meter = {}
        if calibration:
            raw, offset, calibrated = calibration.reading()
            history = [
                {"index": i, **event}
                for i, event in enumerate(calibration.history, 1)
                if event["source"] == calibration.source
            ]
            meter = {
                "source": calibration.source,
                "raw_kwh": float(raw) if raw is not None else None,
                "offset_kwh": float(offset),
                "calibrated_kwh": float(calibrated) if calibrated is not None else None,
                "diagnostics": calibration.diagnostics(),
                "continuous": self.coordinator.shadow.diagnostics(),
                "sync_blocker": "external_consumers",
                "calibrations": history,
                "corrections": [
                    public(e)
                    for e in self.coordinator.manual.events or []
                    if e["source"] == calibration.source
                ],
                "physical_sync": "blocked",
            }
        return {
            "backend_version": VERSION,
            "meter": meter,
            "manual_energy": data.manual_energy,
            "archive": self.coordinator.archive.diagnostics,
            **(
                {"calculated_cost": data.calculated_cost}
                if data.calculated_cost is not None
                else {}
            ),
            **({"price_recovery": data.price_recovery} if data.price_recovery else {}),
            **(
                {"cost_history": data.cost_history}
                if data.cost_history is not None
                else {}
            ),
            **({"agreement": data.agreement} if data.agreement else {}),
            "current_month": data.current_month,
            "energy_kwh": data.energy_kwh,
            "energy_as_of": data.energy_as_of,
            "period": data.period,
            "period_start": data.period_start.isoformat(),
            "period_end": data.period_end.isoformat(),
            "cost_gross_sek": data.cost_gross,
            "cost_net_sek": data.cost_net,
            "average_price_gross_sek_kwh": data.average_price_gross,
            "average_price_net_sek_kwh": data.average_price_net,
            "average_kwh_per_day": data.average_kwh_per_day,
            "forecast_month_kwh": data.forecast_month_kwh,
            "highest_day_kwh": data.highest_day_kwh,
            "highest_day_date": data.highest_day_date,
            "lowest_day_kwh": data.lowest_day_kwh,
            "lowest_day_date": data.lowest_day_date,
            "peak_power_kw": data.peak_power_kw,
            "peak_power_time": data.peak_power_time,
            "price_low_month_sek_kwh": data.price_low_month,
            "price_low_month_time": data.price_low_month_time,
            "price_high_month_sek_kwh": data.price_high_month,
            "price_high_month_time": data.price_high_month_time,
            "price_low_year_sek_kwh": data.price_low_year,
            "price_low_year_time": data.price_low_year_time,
            "price_high_year_sek_kwh": data.price_high_year,
            "price_high_year_time": data.price_high_year_time,
            "recorder_status": data.recorder_status,
            "recorder_error": data.recorder_error,
            "source_energy_total": data.source_energy_total,
            "source_power": data.source_power,
            "source_price_net": data.source_price_net,
            "source_cost_gross_total": data.source_cost_gross_total,
            "source_cost_net_total": data.source_cost_net_total,
            "energy_month_rows": data.energy_month_rows,
            "energy_day_rows": data.energy_day_rows,
            "power_hour_rows": data.power_hour_rows,
            "price_hour_rows": data.price_hour_rows,
            "price_records_source": data.price_records_source,
            "price_record_days": data.price_record_days,
            "history_start": data.history_start,
            "price_window_start": data.price_window_start,
            "price_history_start": data.price_history_start,
            "price_vat_rate": data.price_vat_rate,
            "price_records_error": data.price_records_error,
            "gross_cost_month_rows": data.gross_cost_month_rows,
            "net_cost_month_rows": data.net_cost_month_rows,
            "monthly_history": data.monthly_history,
            "monthly_history_rows": len(data.monthly_history),
        }


class EnergyInsightsCostSensor(
    CoordinatorEntity[EnergyInsightsCoordinator], SensorEntity
):
    """Read shared MTD evidence or reprice an additional kWh without any I/O."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset(
        {
            "calculated_at",
            "as_of",
            "monthly_average_net_sek_kwh",
            "tariff_versions",
            "measured_kwh",
            "billed_kwh",
            "coverage_percent",
            "price_coverage_percent",
            "energy_coverage_percent",
            "area_price_sources",
            "variable_cost_sources",
            "monthly_rate_status",
            "price_models",
            "issues",
            "estimates",
            "missing",
        }
    )

    def __init__(self, coordinator, description, history):
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_device_info = _device(coordinator)
        self._attr_unique_id = f"{DOMAIN}_{description.key}"
        # Suggest the complete ID once. HA preserves registry renames and handles collisions.
        self.entity_id = f"sensor.{self._attr_unique_id}"
        self._history = history
        self._refresh_value()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        current = self.entity_description.key == _CURRENT
        if current:
            sources = {
                retail.price_entity
                for retail in self._history.retail
                if retail.price_model == PriceModel.SPOT
                and retail.price_entity
                and retail.price_entity != self.entity_id
            }
            if sources:
                self.async_on_remove(
                    async_track_state_change_event(
                        self.hass, sources, self._local_update
                    )
                )
        # Local tariff windows turn on whole hours. Expire old MTD values
        # at local midnight on the first, even before the next Recorder refresh.
        self.async_on_remove(
            async_track_time_change(
                self.hass,
                self._local_update,
                hour=None if current else 0,
                minute=0,
                second=0,
            )
        )
        self._refresh_value()

    @callback
    def _local_update(self, _event):
        self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._refresh_value()
        super()._handle_coordinator_update()

    @callback
    def _refresh_value(self):
        now = dt_util.now()
        key = self.entity_description.key
        data = self.coordinator.data
        month = data.live_month if data else None
        if month and month.month != now.strftime("%Y-%m"):
            month = None
        if key == _CURRENT:
            contract = active_on(self._history.retail, now.date())
            state = None
            if (
                contract
                and contract.price_model == PriceModel.SPOT
                and contract.price_entity
                and contract.price_entity != self.entity_id
            ):
                state = self.coordinator.hass.states.get(contract.price_entity)
            reading = current_price(self._history, now, month, state)
        elif month:
            reading = month.reading(key)
        else:
            issues = data.live_issues if data else ()
            reading = Reading(
                None,
                {
                    "status": "incomplete",
                    "month": now.strftime("%Y-%m"),
                    "calculated_at": now.isoformat(),
                    "issues": list(issues) or ["waiting_for_recorder"],
                },
            )
        if key == "monthly_cost":
            self._attr_last_reset = now.replace(
                day=1, hour=0, minute=0, second=0, microsecond=0, fold=0
            )
        self._attr_native_value = reading.value
        self._attr_extra_state_attributes = reading.attributes
