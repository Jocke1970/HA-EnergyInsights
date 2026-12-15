"""Read-only adapter for the custom Nord Pool integration's raw DayAhead services."""

import asyncio
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from time import monotonic
from zoneinfo import ZoneInfo

from homeassistant.helpers import entity_registry as er

from .cost_engine import bounds
from .cost_intervals import Interval, number, ordered, price_factor
from .tariffs import price_integral

_MARKET = ZoneInfo("Europe/Stockholm")
_TIMEOUT = 8
_BACKOFF = 900
_RAW = {"unit": "SEK/MWh", "vat_basis": "excluded"}


class InvalidPrice(ValueError):
    """Stable reason code for an incompatible price source or service reply."""


def sensor_area(hass, source):
    """Match the actual retail sensor. Never infer region from its name or another entry."""
    state = hass.states.get(source)
    attrs = state.attributes if state else {}
    try:
        item = er.async_get(hass).async_get(source)
    except AttributeError:
        # Registry data may be unavailable during startup. Require state evidence.
        item = None
    config = {}
    if item:
        if item.platform != "nordpool":
            raise InvalidPrice("other_platform")
        if item.config_entry_id:
            entry = hass.config_entries.async_get_entry(item.config_entry_id)
            if not entry or entry.domain != "nordpool":
                raise InvalidPrice("entry_mismatch")
            config = entry.data
    if not config and not isinstance(attrs.get("raw_today"), (list, tuple)):
        raise InvalidPrice("unidentified_sensor")
    area = attrs.get("region") or config.get("region")
    if area not in ("SE1", "SE2", "SE3", "SE4") or config.get("region", area) != area:
        raise InvalidPrice("sensor_area")
    if any(c and c != "SEK" for c in (attrs.get("currency"), config.get("currency"))):
        raise InvalidPrice("sensor_currency")
    unit = attrs.get("unit_of_measurement") or attrs.get("unit")
    if state and (not isinstance(unit, str) or price_factor(unit) is None):
        raise InvalidPrice("sensor_unit")
    costs = str(config.get("additional_costs") or "").replace(" ", "")
    if (
        costs not in ("", "{{0|float}}", "{{0.0|float}}", "0", "0.0")
        or number(attrs.get("additional_costs_current_hour", 0)) != 0
    ):
        raise InvalidPrice("sensor_additions")
    return area


def _metadata(data, area):
    """Missing unit/VAT fields follow the raw API contract. Reject contradictions."""
    if not isinstance(data, dict):
        raise InvalidPrice("response_shape")
    if data.get("currency", "SEK") != "SEK":
        raise InvalidPrice("currency")
    if data.get("area", area) != area or data.get("deliveryArea", area) != area:
        raise InvalidPrice("area")
    if "deliveryAreas" in data and (
        not isinstance(data["deliveryAreas"], list) or area not in data["deliveryAreas"]
    ):
        raise InvalidPrice("area")
    if data.get("market", "DayAhead") != "DayAhead":
        raise InvalidPrice("market")
    for key in ("unit", "unitOfMeasurement", "unit_of_measurement", "priceUnit"):
        if key in data and data[key] not in ("SEK/MWh", "MWh"):
            raise InvalidPrice("unit")
    for key in (
        "vatIncluded",
        "includesVAT",
        "includesVat",
        "vat_included",
        "VAT",
        "vat",
    ):
        if key in data and data[key] is not False:
            raise InvalidPrice("vat_basis")
    if any(data.get(k, "excluded") != "excluded" for k in ("vat_basis", "vatBasis")):
        raise InvalidPrice("vat_basis")


def _net(row, key, area):
    _metadata(row, area)
    prices = row.get(key)
    if not isinstance(prices, dict) or area not in prices:
        raise InvalidPrice("area")
    raw = number(str(prices[area]).strip().replace(",", "."))
    if raw is None:
        raise InvalidPrice("invalid_price")
    return raw / 1000


def _stamp(value):
    if not isinstance(value, str):
        raise InvalidPrice("timestamp")
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        raise InvalidPrice("timestamp") from None
    if instant.tzinfo is None or instant.microsecond or instant.timestamp() % 900:
        raise InvalidPrice("timestamp")
    return int(instant.timestamp())


def _parse(response, service, area, period):
    """Keep good dates usable even if another daily aggregate is malformed."""
    _metadata(response, area)
    daily = service == "daily"
    rows = response.get("multiAreaDailyAggregates" if daily else "multiAreaEntries")
    if not isinstance(rows, list) or not rows:
        raise InvalidPrice("response_shape")
    if daily:
        rates = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            stamp = row.get("deliveryStart")
            if not isinstance(stamp, str) or not stamp.startswith(period + "-"):
                continue
            try:
                if date.fromisoformat(stamp).isoformat() != stamp:
                    continue
            except ValueError:
                continue
            if row.get("deliveryEnd") != stamp:
                rates[stamp] = "delivery_date"
                continue
            try:
                price = _net(row, "averagePerArea", area)
                if stamp in rates and rates[stamp] != price:
                    raise InvalidPrice("conflicting_dates")
                rates[stamp] = price
            except ValueError as exc:
                rates[stamp] = str(exc)
        return rates

    start, end = bounds(date.fromisoformat(period), _MARKET)
    intervals = []
    for row in rows:
        if not isinstance(row, dict):
            raise InvalidPrice("response_shape")
        a, b = _stamp(row.get("deliveryStart")), _stamp(row.get("deliveryEnd"))
        if a < start or b > end or b - a not in (900, 3600):
            raise InvalidPrice("delivery_time")
        intervals.append(Interval(a, b, _net(row, "entryPerArea", area)))
    try:
        return ordered(intervals)
    except ValueError:
        raise InvalidPrice("overlap") from None


class PriceRecovery:
    """One bounded cache per CE instance, independent of legacy price extrema."""

    def __init__(self, hass):
        self.hass = hass
        self._cache = {}
        self.reset()

    def reset(self):
        self.hits = Counter()
        self.rejected = Counter()
        self.calls = Counter()
        self._batch = {}
        self.areas = {}

    def area(self, source):
        if source not in self.areas:
            try:
                self.areas[source] = sensor_area(self.hass, source)
            except ValueError as exc:
                self.rejected[str(exc)] += 1
                self.areas[source] = None
        return self.areas[source]

    async def _request(self, service, area, period, today):
        key = service, area, period
        if key in self._batch:
            return self._batch[key]
        cached = self._cache.get(key)
        if cached and cached[0] > monotonic() and cached[1] == today:
            self.hits[service if not cached[3] else "backoff"] += 1
            result, error = cached[2:]
        elif not self.hass.services.has_service("nordpool", service):
            result, error = None, "service_unavailable"
        else:
            params = {"currency": "SEK", "area": area}
            params["year" if service == "daily" else "date"] = period
            self.calls[service] += 1
            result = error = None
            try:
                async with asyncio.timeout(_TIMEOUT):
                    response = await self.hass.services.async_call(
                        "nordpool", service, params, blocking=True, return_response=True
                    )
            except TimeoutError:
                error = "timeout"
            except Exception:  # noqa: BLE001 - custom service failures must allow Recorder fallback
                error = "service_error"
            else:
                try:
                    result = _parse(response, service, area, period)
                except ValueError as exc:
                    error = str(exc)
            if key not in self._cache and len(self._cache) >= 12:
                self._cache.pop(next(iter(self._cache)))
            ttl = _BACKOFF if error else 3600
            self._cache[key] = (monotonic() + ttl, today, result, error)
        if error:
            self.rejected[f"{service}.{error}"] += 1
        self._batch[key] = result
        return result

    async def integral(self, source, day, tz, until, today):
        area = self.area(source)
        if not area:
            return None
        start, stop = bounds(day, tz)
        if (start, stop) != bounds(day, _MARKET):
            self.rejected["market_day_mismatch"] += 1
            return None
        end = min(stop, until)
        closed = stop <= until and day < today
        service = "daily" if closed else "hourly"
        period = str(day.year) if closed else day.isoformat()
        data = await self._request(service, area, period, today)
        if data is None:
            return None
        if closed:
            rate = data.get(day.isoformat(), "missing_date")
            if isinstance(rate, str):
                self.rejected["daily." + rate] += 1
                return None
            fact = {"weighted": str(rate * (end - start)), "seconds": end - start}
        else:
            fact = price_integral(data, start, end)
            if fact["seconds"] != end - start:
                self.rejected["hourly.coverage"] += 1
                return None
        return {
            **fact,
            "unit": "SEK/kWh",
            "vat_basis": "excluded",
            "area": area,
            "start": start,
            "origin": "nordpool_" + service,
        }

    def diagnostics(self, rows, tz):
        """Keep detailed per-source and missing-period evidence out of Recorder."""
        sources = {}
        energy_gaps = []
        repairs = {}
        recovered = Decimal(0)
        spot_seconds = spot_expected = 0
        spot_gaps = []
        for row in rows:
            for note in row.get("energy_recovery", ()):
                key = (note["start"], note["end"])
                recovered += Decimal(note["allocated_kwh"])
                repairs[key] = {
                    "start": datetime.fromtimestamp(key[0], tz).isoformat(),
                    "end": datetime.fromtimestamp(key[1], tz).isoformat(),
                    "verified_kwh": note["verified_kwh"],
                    "method": note["method"],
                    "timing_estimated": note["timing_estimated"],
                }
            if evidence := row.get("spot_coverage"):
                spot_seconds += evidence["seconds"]
                spot_expected += row["seconds"]
                spot_gaps.extend(evidence["gaps"])
            energy_gaps.extend(row.get("energy_gaps", []))
            for source, fact in row.get("areas", {}).items():
                item = sources.setdefault(
                    source,
                    {
                        "seconds": Counter(),
                        "expected_seconds": 0,
                        "missing": [],
                        "sensor_vat": set(),
                        "recorder_units": set(),
                        "areas": set(),
                    },
                )
                item["expected_seconds"] += row["seconds"]
                if fact["seconds"]:
                    item["seconds"][fact.get("origin", "recorder")] += fact["seconds"]
                if fact.get("input_unit"):
                    item["recorder_units"].add(fact["input_unit"])
                if fact.get("area"):
                    item["areas"].add(fact["area"])
                if row.get("average_source") == source and row.get("average_divisor"):
                    item["sensor_vat"].add(
                        "included" if row["average_divisor"] == "1.25" else "excluded"
                    )
                item["missing"].extend(fact.get("gaps", []))

        def ranges(items):
            compact = []
            for start, end in items:
                if compact and compact[-1][1] == start:
                    compact[-1][1] = end
                else:
                    compact.append([start, end])
            return {
                "count": len(compact),
                "periods": [
                    [datetime.fromtimestamp(t, tz).isoformat() for t in pair]
                    for pair in compact[:20]
                ],
            }

        for source, item in sources.items():
            item["seconds"] = dict(item["seconds"])
            item["price_coverage_percent"] = round(
                100 * sum(item["seconds"].values()) / item["expected_seconds"], 2
            )
            item["coverage_percent"] = {
                name: round(100 * seconds / item["expected_seconds"], 2)
                for name, seconds in item["seconds"].items()
            }
            item["missing"] = ranges(item["missing"])
            item["sensor_vat"] = sorted(item["sensor_vat"])
            item["recorder_units"] = sorted(item["recorder_units"])
            item["areas"] = sorted(item["areas"])
            if area := self.areas.get(source):
                item["requested_area"] = area
        return {
            "sources": sources,
            "energy_gaps": ranges(energy_gaps),
            "energy_recovery": {
                "count": len(repairs),
                "recovered_kwh": str(recovered),
                "periods": list(repairs.values())[:20],
            },
            "spot_coverage_percent": round(100 * spot_seconds / spot_expected, 2)
            if spot_expected
            else None,
            "spot_gaps": ranges(spot_gaps),
            "calls": dict(self.calls),
            "cache_hits": dict(self.hits),
            "rejected": dict(self.rejected),
            "service_input": dict(_RAW),
            "service_divisor": 1000,
            "output": "SEK/kWh net",
        }
