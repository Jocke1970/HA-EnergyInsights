"""Data coordinator for Energy Insights."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from math import isfinite
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .archive import MonthlyArchive
from .const import (
    CONF_CONTRACT_HISTORY,
    CONF_COST_ENGINE,
    CONF_COST_GROSS_TOTAL,
    CONF_COST_NET_TOTAL,
    CONF_CURRENT_MONTH_COST_GROSS,
    CONF_CURRENT_MONTH_COST_NET,
    CONF_CURRENT_MONTH_ENERGY,
    CONF_ENERGY_TOTAL,
    CONF_HISTORY_START,
    CONF_POWER,
    CONF_PRICE_NET,
    CONF_SELECTED_PERIOD,
    DEFAULT_HISTORY_START,
    DOMAIN,
    UPDATE_INTERVAL,
)
from .contracts import ContractHistory
from .cost_engine import bounds
from .cost_history import CostHistory
from .cost_intervals import Interval, number
from .dashboard import contract_details
from .live_prices import LiveMonth
from .manual_energy import amount, daily
from .manual_services import ManualLedger
from .tariffs import price_integral

_LOGGER = logging.getLogger(__name__)

_PRICE_STORAGE_VERSION = 1
_NORDPOOL_VAT = {
    "DK1": 0.25,
    "DK2": 0.25,
    "FI": 0.255,
    "EE": 0.24,
    "LT": 0.21,
    "LV": 0.21,
    "NO1": 0.25,
    "NO2": 0.25,
    "NO3": 0.25,
    "NO4": 0.25,
    "NO5": 0.25,
    "SE1": 0.25,
    "SE2": 0.25,
    "SE3": 0.25,
    "SE4": 0.25,
    "FR": 0.055,
    "NL": 0.21,
    "BE": 0.06,
    "AT": 0.20,
    "GER": 0.19,
}
_NORDPOOL_CURRENCY = {
    "DK1": "DKK",
    "DK2": "DKK",
    "FI": "EUR",
    "EE": "EUR",
    "LT": "EUR",
    "LV": "EUR",
    "NO1": "NOK",
    "NO2": "NOK",
    "NO3": "NOK",
    "NO4": "NOK",
    "NO5": "NOK",
    "SE1": "SEK",
    "SE2": "SEK",
    "SE3": "SEK",
    "SE4": "SEK",
    "FR": "EUR",
    "NL": "EUR",
    "BE": "EUR",
    "AT": "EUR",
    "GER": "EUR",
}
_NORDPOOL_DIVISOR = {"kWh": 1000.0, "MWh": 1.0, "Wh": 1_000_000.0}


@dataclass(slots=True)
class EnergyInsightsData:
    """Calculated statistics for one selected period."""

    period: str
    period_start: datetime
    period_end: datetime
    energy_kwh: float | None
    cost_gross: float | None
    cost_net: float | None
    average_price_gross: float | None
    average_price_net: float | None
    average_kwh_per_day: float | None
    forecast_month_kwh: float | None
    highest_day_kwh: float | None
    highest_day_date: str | None
    lowest_day_kwh: float | None
    lowest_day_date: str | None
    peak_power_kw: float | None
    peak_power_time: str | None
    price_low_month: float | None
    price_low_month_time: str | None
    price_high_month: float | None
    price_high_month_time: str | None
    price_low_year: float | None
    price_low_year_time: str | None
    price_high_year: float | None
    price_high_year_time: str | None
    recorder_status: str
    recorder_error: str | None
    source_energy_total: str
    source_power: str
    source_price_net: str | None
    source_cost_gross_total: str | None
    source_cost_net_total: str | None
    energy_month_rows: int
    energy_day_rows: int
    power_hour_rows: int
    price_hour_rows: int
    price_records_source: str
    price_record_days: int
    history_start: str
    price_window_start: str
    price_history_start: str | None
    price_vat_rate: float | None
    price_records_error: str | None
    gross_cost_month_rows: int
    net_cost_month_rows: int
    monthly_history: list[dict[str, Any]]
    calculated_cost: dict[str, Any] | None = None
    price_recovery: dict[str, Any] | None = None
    cost_history: list[dict[str, Any]] | None = None
    agreement: dict[str, Any] | None = None
    current_month: str | None = None
    energy_as_of: str | None = None
    live_month: LiveMonth | None = None
    live_issues: tuple[str, ...] = ()
    manual_energy: dict | None = None


def _history_start(value: str) -> datetime:
    """Return the configured history start, normalized to month start."""
    parsed = datetime.fromisoformat(value)
    return datetime(
        parsed.year,
        parsed.month,
        1,
        tzinfo=dt_util.DEFAULT_TIME_ZONE,
    )


def period_options(now: datetime, history_start: datetime) -> list[str]:
    """Return period keys from history start through the current month."""
    options: list[str] = []

    for year in range(now.year, history_start.year - 1, -1):
        highest_month = now.month if year == now.year else 12
        lowest_month = history_start.month if year == history_start.year else 1

        options.extend(
            f"{year}-{month:02d}"
            for month in range(highest_month, lowest_month - 1, -1)
        )
        options.append(str(year))

    return options


def _period_bounds(
    period: str,
    now: datetime,
    history_start: datetime,
) -> tuple[datetime, datetime]:
    """Return UTC bounds for a month or year period."""
    tz = dt_util.DEFAULT_TIME_ZONE

    if "-" in period:
        year_text, month_text = period.split("-", 1)
        year = int(year_text)
        month = int(month_text)
        start_local = datetime(year, month, 1, tzinfo=tz)

        if year == now.year and month == now.month:
            end_local = now
        elif month == 12:
            end_local = datetime(year + 1, 1, 1, tzinfo=tz)
        else:
            end_local = datetime(year, month + 1, 1, tzinfo=tz)
    else:
        year = int(period)
        if year == history_start.year:
            start_local = history_start
        else:
            start_local = datetime(year, 1, 1, tzinfo=tz)
        end_local = now if year == now.year else datetime(year + 1, 1, 1, tzinfo=tz)

    return dt_util.as_utc(start_local), dt_util.as_utc(end_local)


def _sum_changes(
    result: dict[str, list[dict[str, Any]]],
    statistic_id: str | None,
    start_ts: float,
    end_ts: float,
) -> float | None:
    """Sum change values inside the requested bounds."""
    if not statistic_id:
        return None

    rows = result.get(statistic_id, [])
    found = False
    total = 0.0

    for row in rows:
        row_start = float(row.get("start", 0))
        value = row.get("change")
        if start_ts <= row_start < end_ts and value is not None:
            found = True
            total += float(value)

    return total if found else None


def _monthly_history(
    result: dict[str, list[dict[str, Any]]],
    energy_id: str,
    gross_id: str | None,
    net_id: str | None,
    start_ts: float,
    end_ts: float,
    current_month: str,
    current_energy: float | None,
    current_gross: float | None,
    current_net: float | None,
) -> list[dict[str, Any]]:
    """Build one normalized row per month for the dashboard history charts."""
    rows: dict[str, dict[str, float | str | None]] = {}

    def add_series(entity_id: str | None, key: str) -> None:
        if not entity_id:
            return
        for row in result.get(entity_id, []):
            row_start = float(row.get("start", 0))
            value = row.get("change")
            if not (start_ts <= row_start < end_ts) or value is None:
                continue
            local_start = dt_util.as_local(dt_util.utc_from_timestamp(row_start))
            month = local_start.strftime("%Y-%m")
            item = rows.setdefault(
                month,
                {
                    "month": month,
                    "energy_kwh": None,
                    "cost_gross_sek": None,
                    "cost_net_sek": None,
                },
            )
            item[key] = round(float(value), 3)

    add_series(energy_id, "energy_kwh")
    add_series(gross_id, "cost_gross_sek")
    add_series(net_id, "cost_net_sek")

    current = rows.setdefault(
        current_month,
        {
            "month": current_month,
            "energy_kwh": None,
            "cost_gross_sek": None,
            "cost_net_sek": None,
        },
    )
    if current_energy is not None:
        current["energy_kwh"] = round(current_energy, 3)
    if current_gross is not None:
        current["cost_gross_sek"] = round(current_gross, 2)
    if current_net is not None:
        current["cost_net_sek"] = round(current_net, 2)

    normalized: list[dict[str, Any]] = []
    for month in sorted(rows):
        item = rows[month]
        energy = item.get("energy_kwh")
        gross = item.get("cost_gross_sek")
        net = item.get("cost_net_sek")
        energy_value = float(energy) if energy is not None else None
        gross_value = float(gross) if gross is not None else None
        net_value = float(net) if net is not None else None
        normalized.append(
            {
                "month": month,
                "energy_kwh": round(energy_value, 3) if energy_value is not None else None,
                "cost_gross_sek": round(gross_value, 2) if gross_value is not None else None,
                "cost_net_sek": round(net_value, 2) if net_value is not None else None,
                "avg_price_gross_sek_kwh": (
                    round(gross_value / energy_value, 4)
                    if gross_value is not None and energy_value and energy_value > 0
                    else None
                ),
                "avg_price_net_sek_kwh": (
                    round(net_value / energy_value, 4)
                    if net_value is not None and energy_value and energy_value > 0
                    else None
                ),
            }
        )

    return normalized


def _daily_extremes(
    result: dict[str, list[dict[str, Any]]],
    statistic_id: str,
    start_ts: float,
    end_ts: float,
) -> tuple[float | None, str | None, float | None, str | None, float | None]:
    """Return high/low day and average daily consumption."""
    values: list[tuple[float, str]] = []

    for row in result.get(statistic_id, []):
        row_start = float(row.get("start", 0))
        value = row.get("change")
        if not (start_ts <= row_start < end_ts) or value is None:
            continue

        local_start = dt_util.as_local(dt_util.utc_from_timestamp(row_start))
        values.append((float(value), local_start.strftime("%Y-%m-%d")))

    if not values:
        return None, None, None, None, None

    high_value, high_date = max(values, key=lambda item: item[0])
    low_value, low_date = min(values, key=lambda item: item[0])
    average = sum(value for value, _ in values) / len(values)

    return high_value, high_date, low_value, low_date, average


def _peak_power(
    result: dict[str, list[dict[str, Any]]],
    statistic_id: str,
    start_ts: float,
    end_ts: float,
    unit: str | None,
) -> tuple[float | None, str | None]:
    """Return peak power normalized to kW and the Recorder bucket time."""
    peak_value: float | None = None
    peak_start: float | None = None

    for row in result.get(statistic_id, []):
        row_start = float(row.get("start", 0))
        value = row.get("max")
        if not (start_ts <= row_start < end_ts) or value is None:
            continue

        numeric = float(value)
        if peak_value is None or numeric > peak_value:
            peak_value = numeric
            peak_start = row_start

    if peak_value is None or peak_start is None:
        return None, None

    normalized = peak_value
    normalized_unit = str(unit or "").strip().lower()
    if normalized_unit == "w":
        normalized /= 1000
    elif normalized_unit == "mw":
        normalized *= 1000

    local_start = dt_util.as_local(dt_util.utc_from_timestamp(peak_start))
    return normalized, local_start.strftime("%Y-%m-%d %H:%M")


def _finite_price(raw: Any) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def _price_extremes(
    result: dict[str, list[dict[str, Any]]],
    statistic_id: str | None,
    start_ts: float,
    end_ts: float,
    *,
    observed_days: set[date] | None = None,
) -> tuple[float | None, str | None, float | None, str | None]:
    """Collect actual local price dates while finding Recorder extremes."""
    if not statistic_id:
        return None, None, None, None

    low_value: float | None = None
    low_start: float | None = None
    high_value: float | None = None
    high_start: float | None = None

    for row in result.get(statistic_id, []):
        row_start = _finite_price(row.get("start"))
        if row_start is None or not start_ts <= row_start < end_ts:
            continue

        # The Nord Pool custom sensor currently declares state_class "total",
        # so Recorder stores its long-term value as "state". Keep mean/min/max
        # fallbacks for compatible price sensors using measurement statistics.
        value = _finite_price(row.get("state"))
        if value is None:
            value = _finite_price(row.get("mean"))
        low_candidate = value if value is not None else _finite_price(row.get("min"))
        high_candidate = value if value is not None else _finite_price(row.get("max"))
        if low_candidate is None and high_candidate is None:
            continue
        if observed_days is not None:
            observed_days.add(
                datetime.fromtimestamp(row_start, dt_util.DEFAULT_TIME_ZONE).date()
            )

        if low_candidate is not None and (
            low_value is None or low_candidate < low_value
        ):
            low_value = low_candidate
            low_start = row_start

        if high_candidate is not None and (
            high_value is None or high_candidate > high_value
        ):
            high_value = high_candidate
            high_start = row_start

    low_time = None
    if low_start is not None:
        low_local = dt_util.as_local(dt_util.utc_from_timestamp(low_start))
        low_time = low_local.strftime("%Y-%m-%d %H:%M")

    high_time = None
    if high_start is not None:
        high_local = dt_util.as_local(dt_util.utc_from_timestamp(high_start))
        high_time = high_local.strftime("%Y-%m-%d %H:%M")

    return low_value, low_time, high_value, high_time


class EnergyInsightsCoordinator(DataUpdateCoordinator[EnergyInsightsData]):
    """Coordinate Energy Insights statistics."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.config_entry = entry
        self.manual = ManualLedger(hass, entry)
        self._costs = (
            CostHistory(hass, entry, self._statistics)
            if entry.data.get(CONF_COST_ENGINE) is True
            else None
        )
        now = dt_util.now()
        self.history_start = _history_start(
            entry.data.get(CONF_HISTORY_START, DEFAULT_HISTORY_START)
        )
        self.archive = MonthlyArchive(hass, entry, self._statistics, self.history_start)
        default_period = f"{now.year}-{now.month:02d}"
        saved_period = entry.options.get(CONF_SELECTED_PERIOD, default_period)
        available_periods = period_options(now, self.history_start)
        self.selected_period = (
            saved_period if saved_period in available_periods else default_period
        )
        self._price_store: Store[dict[str, Any]] = Store(
            hass,
            _PRICE_STORAGE_VERSION,
            f"{DOMAIN}.price_records.{entry.entry_id}",
        )
        self._price_cache_loaded = False
        self._price_cache_source: str | None = None
        self._price_days: dict[str, dict[str, Any]] = {}

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            config_entry=entry,
        )

    @property
    def options(self) -> list[str]:
        """Return the selectable periods."""
        return period_options(dt_util.now(), self.history_start)

    async def async_set_period(self, period: str) -> None:
        """Persist and load a new selected period."""
        if period not in self.options:
            raise ValueError(f"Unsupported Energy Insights period: {period}")

        self.selected_period = period
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            options={**self.config_entry.options, CONF_SELECTED_PERIOD: period},
        )
        await self.async_request_refresh()

    def _state_number(self, entity_id: str | None) -> float | None:
        """Read a numeric entity state."""
        if not entity_id:
            return None

        state = self.hass.states.get(entity_id)
        if state is None or state.state in {"unknown", "unavailable"}:
            return None

        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    async def _ensure_price_cache(self, source: str) -> None:
        """Load persisted Nord Pool daily extrema once."""
        if self._price_cache_loaded and self._price_cache_source == source:
            return

        stored = await self._price_store.async_load()
        if stored and stored.get("source") == source:
            days = stored.get("days", {})
            self._price_days = days if isinstance(days, dict) else {}
        else:
            self._price_days = {}

        self._price_cache_source = source
        self._price_cache_loaded = True

    async def _save_price_cache(self) -> None:
        """Persist Nord Pool daily extrema."""
        await self._price_store.async_save(
            {
                "source": self._price_cache_source,
                "days": self._price_days,
            }
        )

    def _nordpool_config(self, entity_id: str | None) -> dict[str, Any] | None:
        """Return source settings when the selected sensor is Nord Pool."""
        if not entity_id:
            return None

        registry_entry = er.async_get(self.hass).async_get(entity_id)
        if (
            registry_entry is None
            or registry_entry.platform != "nordpool"
            or not registry_entry.config_entry_id
        ):
            return None

        entry = self.hass.config_entries.async_get_entry(
            registry_entry.config_entry_id
        )
        state = self.hass.states.get(entity_id)
        if entry is None or state is None:
            return None

        area = state.attributes.get("region") or entry.data.get("region")
        if not area:
            return None

        currency = (
            state.attributes.get("currency")
            or entry.data.get("currency")
            or _NORDPOOL_CURRENCY.get(str(area))
        )
        if not currency:
            return None

        price_type = entry.data.get("price_type", "kWh")
        divisor = _NORDPOOL_DIVISOR.get(str(price_type))
        if divisor is None:
            return None

        additional_costs = str(entry.data.get("additional_costs") or "").replace(
            " ", ""
        )
        if additional_costs not in {"", "{{0.0|float}}", "{{0|float}}"}:
            return None

        vat_rate = (
            _NORDPOOL_VAT.get(str(area), 0.0)
            if entry.data.get("VAT", True)
            else 0.0
        )

        return {
            "area": str(area),
            "currency": str(currency),
            "divisor": divisor,
            "vat_rate": float(vat_rate),
            "precision": int(entry.data.get("precision", 3)),
            "price_in_cents": bool(entry.data.get("price_in_cents", False)),
        }

    @staticmethod
    def _parse_price_time(value: Any) -> datetime | None:
        """Parse a Nord Pool timestamp into local time."""
        if isinstance(value, datetime):
            parsed = value
        elif value:
            parsed = dt_util.parse_datetime(str(value))
        else:
            return None

        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
        return dt_util.as_local(parsed)

    @staticmethod
    def _convert_nordpool_price(value: Any, config: dict[str, Any]) -> float | None:
        """Convert Nord Pool API price to the selected sensor's price semantics."""
        try:
            raw = float(str(value).replace(",", ".").replace(" ", ""))
        except (TypeError, ValueError):
            return None

        price = raw / float(config["divisor"])
        price *= 1.0 + float(config["vat_rate"])
        if config["price_in_cents"]:
            price *= 100.0
        return round(price, int(config["precision"]))

    def _daily_record_from_raw_today(
        self,
        entity_id: str,
        now: datetime,
    ) -> dict[str, Any] | None:
        """Build today's elapsed extrema from the source sensor's raw_today."""
        state = self.hass.states.get(entity_id)
        raw_today = state.attributes.get("raw_today") if state else None
        if not isinstance(raw_today, list):
            return None

        values: list[tuple[float, datetime]] = []
        for item in raw_today:
            if not isinstance(item, dict):
                continue
            try:
                value = float(item.get("value"))
            except (TypeError, ValueError):
                continue
            start = self._parse_price_time(item.get("start"))
            if (
                start is not None
                and start.date() == now.date()
                and start <= now
                and isfinite(value)
            ):
                values.append((value, start))

        if not values:
            return None

        low_value, low_time = min(values, key=lambda item: item[0])
        high_value, high_time = max(values, key=lambda item: item[0])
        return {
            "low": low_value,
            "low_time": low_time.strftime("%Y-%m-%d %H:%M"),
            "high": high_value,
            "high_time": high_time.strftime("%Y-%m-%d %H:%M"),
        }

    async def _fetch_nordpool_day(
        self,
        day: date,
        config: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None, str | None]:
        """Fetch one historical Nord Pool day and return quarter-hour extrema."""
        try:
            response = await self.hass.services.async_call(
                "nordpool",
                "hourly",
                {
                    "currency": config["currency"],
                    "date": day,
                    "area": [config["area"]],
                },
                blocking=True,
                return_response=True,
            )
        except Exception as err:  # noqa: BLE001
            return day.isoformat(), None, f"{type(err).__name__}: {err}"

        if not isinstance(response, dict):
            return day.isoformat(), None, "Unexpected Nord Pool response"

        values: list[tuple[float, datetime]] = []
        intervals = []
        for row in response.get("multiAreaEntries", []):
            if not isinstance(row, dict):
                continue
            area_values = row.get("entryPerArea", {})
            if not isinstance(area_values, dict):
                continue
            converted = self._convert_nordpool_price(
                area_values.get(config["area"]),
                config,
            )
            start = self._parse_price_time(row.get("deliveryStart"))
            if (
                converted is not None
                and isfinite(converted)
                and start is not None
                and start.date() == day
            ):
                values.append((converted, start))
                end = self._parse_price_time(row.get("deliveryEnd"))
                raw = number(
                    str(area_values.get(config["area"]))
                    .replace(",", ".")
                    .replace(" ", "")
                )
                if (
                    end
                    and raw is not None
                    and config["currency"] == "SEK"
                    and end.timestamp() - start.timestamp() in (900, 3600)
                ):
                    # API prices are per MWh. Keep the configured VAT basis,
                    # independent of the display unit and precision of extrema.
                    rate = raw * (1 + Decimal(str(config["vat_rate"]))) / 1000
                    intervals.append(
                        Interval(int(start.timestamp()), int(end.timestamp()), rate)
                    )

        cache = {}
        if intervals:
            first, stop = bounds(day, dt_util.DEFAULT_TIME_ZONE)
            try:
                integral = price_integral(intervals, first, stop)
            except ValueError:
                # A conflicting overlap cannot be used for cost calculations.
                integral = None
            if integral and integral["seconds"] == stop - first:
                cache["integral"] = {
                    **integral,
                    "start": first,
                    "origin": "nordpool",
                    "vat_basis": "included" if config["vat_rate"] else "excluded",
                }
        if not values:
            return day.isoformat(), None, "No quarter-hour values returned"

        low_value, low_time = min(values, key=lambda item: item[0])
        high_value, high_time = max(values, key=lambda item: item[0])
        return (
            day.isoformat(),
            {
                **cache,
                "low": low_value,
                "low_time": low_time.strftime("%Y-%m-%d %H:%M"),
                "high": high_value,
                "high_time": high_time.strftime("%Y-%m-%d %H:%M"),
            },
            None,
        )

    async def _nordpool_price_extremes(
        self,
        entity_id: str,
        year_start_local: datetime,
        month_start_local: datetime,
        now: datetime,
    ) -> tuple[
        tuple[float | None, str | None, float | None, str | None],
        tuple[float | None, str | None, float | None, str | None],
        set[date],
        float | None,
        str | None,
    ] | None:
        """Return exact Nord Pool quarter-hour extrema with persistent backfill."""
        config = self._nordpool_config(entity_id)
        if config is None:
            return None

        service_available = self.hass.services.has_service("nordpool", "hourly")

        cache_source = (
            f"{entity_id}|{config['area']}|{config['currency']}|"
            f"{config['vat_rate']}|{config['divisor']}|"
            f"{config['price_in_cents']}|{config['precision']}"
        )
        await self._ensure_price_cache(cache_source)

        first_day = year_start_local.date()
        today = now.date()
        yesterday = today - timedelta(days=1)
        missing: list[date] = []
        cursor = first_day
        while cursor <= yesterday:
            if cursor.isoformat() not in self._price_days:
                missing.append(cursor)
            cursor += timedelta(days=1)

        errors: list[str] = []
        cache_changed = False
        if service_available:
            for index in range(0, len(missing), 6):
                batch = missing[index : index + 6]
                results = await asyncio.gather(
                    *(self._fetch_nordpool_day(day, config) for day in batch)
                )
                for key, record, error in results:
                    if record is not None:
                        self._price_days[key] = record
                        cache_changed = True
                    elif error:
                        errors.append(f"{key}: {error}")
        elif missing:
            errors.append(
                "Nord Pool service not ready; using persisted quarter-hour cache"
            )

        if cache_changed:
            await self._save_price_cache()

        # Persisted dates can extend outside the active year or configured range.
        # Only count records that participate in the displayed extremes.
        days = {}
        for key, record in self._price_days.items():
            try:
                day = date.fromisoformat(key)
            except ValueError:
                continue
            if (
                first_day <= day < today
                and isinstance(record, dict)
                and record.get("low_time")
                and record.get("high_time")
                and _finite_price(record.get("low")) is not None
                and _finite_price(record.get("high")) is not None
            ):
                days[day] = record
        today_record = self._daily_record_from_raw_today(entity_id, now)
        if today >= first_day and today_record is not None:
            days[today] = today_record

        def period_extremes(
            start_day: date,
        ) -> tuple[float | None, str | None, float | None, str | None]:
            records = [record for day, record in days.items() if day >= start_day]
            if not records:
                return None, None, None, None

            low = min(records, key=lambda item: float(item["low"]))
            high = max(records, key=lambda item: float(item["high"]))
            return (
                float(low["low"]),
                str(low["low_time"]),
                float(high["high"]),
                str(high["high_time"]),
            )

        return (
            period_extremes(month_start_local.date()),
            period_extremes(first_day),
            set(days),
            float(config["vat_rate"]),
            "; ".join(errors[:3]) if errors else None,
        )

    async def _statistics(
        self,
        statistic_ids: set[str],
        start: datetime,
        end: datetime,
        period: str,
        types: set[str],
        units: dict[str, str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Read Recorder statistics without blocking the event loop."""
        if not statistic_ids:
            return {}

        return await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            statistic_ids,
            period,
            units,
            types,
        )

    async def _async_update_data(self) -> EnergyInsightsData:
        """Fetch and calculate statistics for the selected period."""
        now = dt_util.now()
        start, end = _period_bounds(
            self.selected_period,
            now,
            self.history_start,
        )
        start_ts = start.timestamp()
        end_ts = end.timestamp()

        energy_id = self.config_entry.data[CONF_ENERGY_TOTAL]
        power_id = self.config_entry.data[CONF_POWER]
        price_id = self.config_entry.data.get(CONF_PRICE_NET)
        gross_total_id = self.config_entry.data.get(CONF_COST_GROSS_TOTAL)
        net_total_id = self.config_entry.data.get(CONF_COST_NET_TOTAL)

        month_stat_ids = {
            entity_id
            for entity_id in (energy_id, gross_total_id, net_total_id)
            if entity_id
        }

        tz = dt_util.DEFAULT_TIME_ZONE
        month_start_local = datetime(now.year, now.month, 1, tzinfo=tz)
        # Price records always refer to the current local month and year.
        year_start_local = max(datetime(now.year, 1, 1, tzinfo=tz), self.history_start)
        price_start = dt_util.as_utc(year_start_local)

        recorder_status = "ok"
        recorder_error: str | None = None
        try:
            month_stats = await self._statistics(
                month_stat_ids,
                start,
                end,
                "month",
                {"change"},
            )
            history_stats = await self._statistics(
                month_stat_ids,
                dt_util.as_utc(self.history_start),
                dt_util.as_utc(now),
                "month",
                {"change"},
            )
            day_stats = await self._statistics(
                {energy_id},
                start,
                end,
                "day",
                {"change"},
            )
            power_stats = await self._statistics(
                {power_id},
                start,
                end,
                "hour",
                {"max"},
                {"power": "kW"},
            )
            price_stats = (
                await self._statistics(
                    {price_id},
                    price_start,
                    dt_util.as_utc(now),
                    "hour",
                    {"state", "mean", "min", "max"},
                )
                if price_id
                else {}
            )
        except Exception as err:
            # Recorder history is valuable, but a statistics-query problem
            # must not prevent the integration from loading. Current-month
            # live utility-meter values can still be exposed.
            recorder_status = "error"
            recorder_error = f"{type(err).__name__}: {err}"
            _LOGGER.exception("Unable to read Recorder statistics")
            month_stats = {}
            history_stats = {}
            day_stats = {}
            power_stats = {}
            price_stats = {}

        is_current_month = self.selected_period == now.strftime("%Y-%m")
        current_month_key = now.strftime("%Y-%m")
        current_month_energy = self._state_number(
            self.config_entry.data.get(CONF_CURRENT_MONTH_ENERGY)
        )
        current_month_cost_gross = self._state_number(
            self.config_entry.data.get(CONF_CURRENT_MONTH_COST_GROSS)
        )
        current_month_cost_net = self._state_number(
            self.config_entry.data.get(CONF_CURRENT_MONTH_COST_NET)
        )

        energy = current_month_energy if is_current_month else None
        if energy is None:
            energy = _sum_changes(month_stats, energy_id, start_ts, end_ts)

        cost_gross = current_month_cost_gross if is_current_month else None
        if cost_gross is None:
            cost_gross = _sum_changes(
                month_stats, gross_total_id, start_ts, end_ts
            )

        cost_net = current_month_cost_net if is_current_month else None
        if cost_net is None:
            cost_net = _sum_changes(
                month_stats, net_total_id, start_ts, end_ts
            )

        today_start_local = now.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
        completed_day_end_ts = min(
            end_ts,
            dt_util.as_utc(today_start_local).timestamp(),
        )

        (
            highest_day,
            highest_day_date,
            lowest_day,
            lowest_day_date,
            average_day,
        ) = _daily_extremes(
            day_stats,
            energy_id,
            start_ts,
            completed_day_end_ts,
        )

        peak_power, peak_time = _peak_power(
            power_stats,
            power_id,
            start_ts,
            end_ts,
            "kW",
        )

        price_records_source = "recorder_hourly"
        price_days: set[date] = set()
        price_vat_rate: float | None = None
        price_records_error: str | None = None

        nordpool_records = (
            await self._nordpool_price_extremes(
                price_id,
                year_start_local,
                month_start_local,
                now,
            )
            if price_id
            else None
        )

        if nordpool_records is not None:
            (
                month_extremes,
                year_extremes,
                price_days,
                price_vat_rate,
                price_records_error,
            ) = nordpool_records
            (
                price_low_month,
                price_low_month_time,
                price_high_month,
                price_high_month_time,
            ) = month_extremes
            (
                price_low_year,
                price_low_year_time,
                price_high_year,
                price_high_year_time,
            ) = year_extremes
            price_records_source = "nordpool_quarter_hour"
        else:
            (
                price_low_month,
                price_low_month_time,
                price_high_month,
                price_high_month_time,
            ) = _price_extremes(
                price_stats,
                price_id,
                max(price_start.timestamp(), month_start_local.timestamp()),
                dt_util.as_utc(now).timestamp(),
            )

            (
                price_low_year,
                price_low_year_time,
                price_high_year,
                price_high_year_time,
            ) = _price_extremes(
                price_stats,
                price_id,
                price_start.timestamp(),
                dt_util.as_utc(now).timestamp(),
                observed_days=price_days,
            )

        await self.archive.async_refresh(
            now, self._price_days if nordpool_records is not None else None
        )
        monthly_history = _monthly_history(
            history_stats,
            energy_id,
            gross_total_id,
            net_total_id,
            dt_util.as_utc(self.history_start).timestamp(),
            dt_util.as_utc(now).timestamp(),
            current_month_key,
            current_month_energy,
            current_month_cost_gross,
            current_month_cost_net,
        )

        # A saved month replaces its legacy row. CE settlements remain independent.
        archived = self.archive.history()
        if archived:
            by_month = {row["month"]: row for row in monthly_history}
            by_month.update(archived)
            monthly_history = [by_month[key] for key in sorted(by_month)]
        if row := archived.get(self.selected_period):
            energy = row["energy_kwh"]
            cost_gross, cost_net = row["cost_gross_sek"], row["cost_net_sek"]
            average_day = row["avg_kwh_day"]
            highest_day, highest_day_date = row["max_day_kwh"], row["max_day_date"]
            lowest_day, lowest_day_date = row["min_day_kwh"], row["min_day_date"]
            peak_power, peak_time = row["peak_power_kw"], row["peak_power_time"]
            price_low_month = row["min_net_price_sek_kwh"]
            price_low_month_time = row["min_net_price_hour"]
            price_high_month = row["max_net_price_sek_kwh"]
            price_high_month_time = row["max_net_price_hour"]

        await self.manual.load()
        events = self.manual.current()
        if self._costs:
            self._costs.corrections = events
        manual_energy = None
        if events:
            allocations = daily(events, tz)
            extra = amount(events, int(start_ts), int(end_ts))
            measured_days = {}
            for item in day_stats.get(energy_id, []):
                if (
                    start_ts <= item["start"] < end_ts
                    and item.get("change") is not None
                ):
                    measured_days[
                        datetime.fromtimestamp(item["start"], tz).date().isoformat()
                    ] = float(item["change"])
            adjustments = {
                key: float(v)
                for key, v in allocations.items()
                if key.startswith(self.selected_period)
            }
            manual_energy = {
                "quality": "estimated" if extra else "unchanged",
                "added_kwh": float(extra),
                "measured_kwh": energy,
                "corrected_kwh": energy + float(extra) if energy is not None else None,
                "days": {
                    key: {
                        "added_kwh": v,
                        "measured_kwh": measured_days.get(key),
                        "corrected_kwh": measured_days[key] + v
                        if key in measured_days
                        else None,
                    }
                    for key, v in adjustments.items()
                },
            }
            if extra:
                closed = {
                    key: v + adjustments.get(key, 0)
                    for key, v in measured_days.items()
                    if key < now.date().isoformat()
                }
                count = (
                    datetime.fromtimestamp(completed_day_end_ts, tz).date()
                    - start.astimezone(tz).date()
                ).days
                if (
                    count
                    and len(closed) == count
                    and not any(
                        k.startswith(self.selected_period)
                        and v.get("archive_status") == "partial"
                        for k, v in archived.items()
                    )
                ):
                    average_day = sum(closed.values()) / count
                    highest_day_date = max(closed, key=closed.get)
                    lowest_day_date = min(closed, key=closed.get)
                    highest_day, lowest_day = (
                        closed[highest_day_date],
                        closed[lowest_day_date],
                    )
                else:
                    average_day = (
                        (energy + float(extra)) / count
                        if count
                        and self.selected_period in archived
                        and energy is not None
                        else None
                    )
                    highest_day = lowest_day = highest_day_date = lowest_day_date = None
            for item in monthly_history:
                delta = sum(
                    v for key, v in allocations.items() if key.startswith(item["month"])
                )
                if delta and item.get("energy_kwh") is not None:
                    item.update(
                        corrected_kwh=item["energy_kwh"] + float(delta),
                        manual_kwh=float(delta),
                    )

        forecast_month_kwh: float | None = None
        if is_current_month and average_day is not None:
            if now.month == 12:
                next_month = datetime(now.year + 1, 1, 1, tzinfo=tz)
            else:
                next_month = datetime(now.year, now.month + 1, 1, tzinfo=tz)
            days_in_month = (next_month.date() - month_start_local.date()).days
            forecast_month_kwh = average_day * days_in_month

        average_price_gross = (
            cost_gross / energy
            if cost_gross is not None and energy is not None and energy > 0
            else None
        )
        average_price_net = (
            cost_net / energy
            if cost_net is not None and energy is not None and energy > 0
            else None
        )

        if self._costs:
            self._costs.price_cache = (
                (price_id, self._price_days)
                if nordpool_records is not None
                else (None, {})
            )

        agreement = None
        if CONF_CONTRACT_HISTORY in self.config_entry.data:
            try:
                contracts = ContractHistory.from_dict(
                    self.config_entry.data[CONF_CONTRACT_HISTORY]
                )
                last_day = dt_util.as_local(end - timedelta(microseconds=1)).date()
                agreement = contract_details(contracts, last_day)
            except ValueError:
                _LOGGER.warning("Unable to read dated contract information")
        cost = months = live_month = None
        live_issues = ()
        if self._costs:
            # Load MTD once when the selected period is historical. This
            # also captures yesterday. Read the selected period last so its
            # diagnostics and history remain scoped to the dashboard.
            historical = end < dt_util.as_utc(now)
            if historical:
                live = await self._costs.async_period(
                    dt_util.as_utc(month_start_local), dt_util.as_utc(now), now
                )
                live_month = self._costs.live_month
                live_issues = tuple(live.get("issues", ()))
            cost = await self._costs.async_period(start, end, now)
            if not historical:
                live_month = self._costs.live_month
                live_issues = tuple(cost.get("issues", ()))
            if "cost_history_unavailable" not in cost.get("issues", ()):
                try:
                    months = await self._costs.async_months(
                        now, self.history_start.strftime("%Y-%m")
                    )
                except Exception:
                    _LOGGER.exception("Unable to summarize saved months")
                    cost["history_error"] = True
        live = (
            self.hass.states.get(self.config_entry.data[CONF_CURRENT_MONTH_ENERGY])
            if is_current_month and current_month_energy is not None
            else None
        )

        return EnergyInsightsData(
            period=self.selected_period,
            period_start=start,
            period_end=end,
            energy_kwh=round(energy, 3) if energy is not None else None,
            cost_gross=round(cost_gross, 2) if cost_gross is not None else None,
            cost_net=round(cost_net, 2) if cost_net is not None else None,
            average_price_gross=(
                round(average_price_gross, 3)
                if average_price_gross is not None
                else None
            ),
            average_price_net=(
                round(average_price_net, 3)
                if average_price_net is not None
                else None
            ),
            average_kwh_per_day=(
                round(average_day, 2) if average_day is not None else None
            ),
            forecast_month_kwh=(
                round(forecast_month_kwh, 1)
                if forecast_month_kwh is not None
                else None
            ),
            highest_day_kwh=(
                round(highest_day, 2) if highest_day is not None else None
            ),
            highest_day_date=highest_day_date,
            lowest_day_kwh=(
                round(lowest_day, 2) if lowest_day is not None else None
            ),
            lowest_day_date=lowest_day_date,
            peak_power_kw=(
                round(peak_power, 2) if peak_power is not None else None
            ),
            peak_power_time=peak_time,
            price_low_month=(
                round(price_low_month, 3) if price_low_month is not None else None
            ),
            price_low_month_time=price_low_month_time,
            price_high_month=(
                round(price_high_month, 3) if price_high_month is not None else None
            ),
            price_high_month_time=price_high_month_time,
            price_low_year=(
                round(price_low_year, 3) if price_low_year is not None else None
            ),
            price_low_year_time=price_low_year_time,
            price_high_year=(
                round(price_high_year, 3) if price_high_year is not None else None
            ),
            price_high_year_time=price_high_year_time,
            recorder_status=recorder_status,
            recorder_error=recorder_error,
            source_energy_total=energy_id,
            source_power=power_id,
            source_price_net=price_id,
            source_cost_gross_total=gross_total_id,
            source_cost_net_total=net_total_id,
            energy_month_rows=len(month_stats.get(energy_id, [])),
            energy_day_rows=len(day_stats.get(energy_id, [])),
            power_hour_rows=len(power_stats.get(power_id, [])),
            price_hour_rows=(
                len(price_stats.get(price_id, [])) if price_id else 0
            ),
            price_records_source=price_records_source,
            price_record_days=len(price_days),
            history_start=self.history_start.date().isoformat(),
            price_window_start=year_start_local.date().isoformat(),
            price_history_start=min(price_days).isoformat() if price_days else None,
            price_vat_rate=price_vat_rate,
            price_records_error=price_records_error,
            gross_cost_month_rows=(
                len(month_stats.get(gross_total_id, []))
                if gross_total_id
                else 0
            ),
            net_cost_month_rows=(
                len(month_stats.get(net_total_id, []))
                if net_total_id
                else 0
            ),
            monthly_history=monthly_history,
            manual_energy=manual_energy,
            calculated_cost=cost,
            live_month=live_month,
            live_issues=live_issues,
            price_recovery=self._costs.diagnostics if self._costs else None,
            cost_history=months,
            agreement=agreement,
            current_month=current_month_key,
            energy_as_of=live.last_updated.isoformat() if live else None,
        )
