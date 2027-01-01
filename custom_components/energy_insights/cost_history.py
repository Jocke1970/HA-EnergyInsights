"""HA Recorder adapter and revisioned daily cost ledger."""

import json
import logging
from calendar import monthrange
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from functools import partial
from hashlib import sha256

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata
from homeassistant.helpers.storage import Store
from homeassistant.util.unit_conversion import EnergyConverter

from .const import (
    CONF_CONTRACT_CORRECTIONS,
    CONF_CONTRACT_HISTORY,
    CONF_COST_REVISIONS,
    CONF_ENERGY_TOTAL,
    DOMAIN,
)
from .contracts import ContractHistory, PriceModel, active_on
from .cost_engine import bounds, calculate_day, summarize
from .cost_intervals import (
    number,
    preferred_intervals,
    price_factor,
    recorder_intervals,
)
from .dashboard import archived_months, month_summary
from .energy_recovery import recover_energy
from .live_prices import LiveMonth
from .manual_energy import corrected_day
from .price_recovery import PriceRecovery
from .tariffs import RAW_ORIGINS, area_sources, compatible_price

_LOGGER = logging.getLogger(__name__)


def _key(day, revisions):
    stamp = day.isoformat()
    return f"{stamp}@{revisions.get(stamp[:7], 0)}"


def _dates(first, last):
    for offset in range((last - first).days + 1):
        yield first + timedelta(days=offset)


def _complete(row):
    """Only a full, exact local day can become immutable."""
    return (
        row["closed"]
        and not row["issues"]
        and not row["estimates"]
        and not row["missing"]
        and None not in row["net"].values()
    )


def _cached(cache, day, tz, until, history):
    source, days = cache
    record = days.get(day.isoformat())
    item = record.get("integral") if isinstance(record, dict) else None
    start, end = bounds(day, tz)
    if (
        source
        and isinstance(item, dict)
        and number(item.get("weighted")) is not None
        and end <= until
        and item.get("start") == start
        and item.get("seconds") == end - start
        and compatible_price(history, day, source, item)
    ):
        return {source: item}
    return {}


def _previous(records, day, revisions, meter, tz):
    previous = records.get(_key(day, revisions))
    revision = revisions.get(day.isoformat()[:7], 0)
    if not previous and revision:
        for index in reversed(range(revision)):
            previous = records.get(f"{day.isoformat()}@{index}")
            if previous:
                break
    if previous and previous["meter"] == meter and previous["timezone"] == str(tz):
        return previous
    return None


def _calculate(
    history,
    records,
    revisions,
    meter,
    tz,
    dates,
    until,
    today,
    units,
    fine,
    hours,
    recovered,
    fingerprint,
    corrected_grids,
):
    """Run interval matching outside the event loop. Only persist closed days."""
    by_day = defaultdict(dict)
    repairs = {}
    saved = {day: _previous(records, day, revisions, meter, tz) for day in dates}
    # Never displace a complete independent meter day with a split.
    retry = [
        day
        for day, prior in saved.items()
        if not prior
        or prior.get("energy_recovery")
        or prior["energy_seconds"] < prior["seconds"]
    ]
    for source, unit in units.items():
        energy = source == meter
        if energy and unit not in EnergyConverter.VALID_UNITS:
            continue
        short = recorder_intervals(
            fine.get(source, ()), 300, energy=energy, price_unit=unit
        )
        long = recorder_intervals(
            hours.get(source, ()), 3600, energy=energy, price_unit=unit
        )
        items = preferred_intervals(short, long, bounds(dates[0], tz)[0], until)
        if energy and retry:
            items, repairs = recover_energy(
                history,
                retry,
                tz,
                until,
                items,
                fine.get(source, ()),
                hours.get(source, ()),
            )
        for item in items:
            day = datetime.fromtimestamp(item.start, tz).date()
            by_day[day].setdefault(source, []).append(item)
    updates = {}
    results = []
    for day in dates:
        key = _key(day, revisions)
        old = records.get(key)
        previous = saved[day]
        # A previous estimated allocation is not independent daily evidence.
        # Only the matching cached ledger can reuse it, never a new revision.
        if previous and previous.get("energy_recovery"):
            previous = None
        readings = by_day[day]
        usage = readings.pop(meter, ())
        row = calculate_day(
            history,
            day,
            tz,
            usage,
            readings,
            until=until,
            saved=previous,
            cached_areas=recovered[day],
            # b6 did not persist a profile, but its dates were immutable.
            unchanged_legacy_grid=bool(
                previous and previous["versions"].get("grid") not in corrected_grids
            ),
        )
        if (
            units.get(meter) not in EnergyConverter.VALID_UNITS
            and not row["energy_seconds"]
        ):
            row["issues"].append("energy_unit")
        retail = active_on(history.retail, day)
        if retail and retail.price_model == PriceModel.SPOT and retail.price_entity:
            if not row["spot"] and price_factor(units.get(retail.price_entity)) is None:
                row["issues"].append("price_unit")
            row["versions"]["spot_source"] = retail.price_entity
        for source, fact in row.get("areas", {}).items():
            if (
                not fact.get("origin")
                and fact["seconds"]
                and "input_unit" not in fact
                and source in units
                and fact is not (previous or {}).get("areas", {}).get(source)
            ):
                row["areas"][source] = dict(fact, input_unit=units[source])
        if row.get("average_source"):
            source = row["average_source"]
            if (
                not row["areas"][source]["seconds"]
                and price_factor(units.get(source)) is None
            ):
                row["issues"].append("price_unit")
        if (row.get("areas") or row.get("peak_terms") or row.get("grid_facts")) and (
            not row["issues"]
            and (
                row.get("monthly_rate_status") == "invoiced"
                or all(
                    f["seconds"] == row["seconds"]
                    for f in row.get("areas", {}).values()
                )
            )
        ):
            row["cache_key"] = fingerprint
        if repairs.get(day):
            row["energy_recovery"] = repairs[day]
            if not row.get("areas") and not row["issues"] and not row["missing"]:
                row["cache_key"] = fingerprint
        row["versions"]["meter"] = meter
        row["meter"] = meter
        row["timezone"] = str(tz)
        row["finalized"] = day < today.replace(day=1) and _complete(row)
        # A complete price can outlive a missing energy reading. Keep it
        # without replacing a better metered day with a worse one.
        if (
            row["closed"]
            and row != old
            and (row["energy_seconds"] or recovered[day])
            and (not old or old["energy_seconds"] <= row["energy_seconds"])
        ):
            updates[key] = row
        results.append(row)
    # A midnight allocation is a single fact. Keep both days retryable
    # until the entire connected group is closed and safe to cache.
    group = []
    for day, row in zip(dates, results, strict=True):
        if day not in repairs:
            continue
        group.append((day, row))
        if any(note["end"] > bounds(day, tz)[1] for note in repairs[day]):
            continue
        if not all(part["closed"] and part.get("cache_key") for _, part in group):
            for stamp, part in group:
                part.pop("cache_key", None)
                if not row["closed"]:
                    updates.pop(_key(stamp, revisions), None)
        group.clear()
    return results, updates


class CostHistory:
    """One local ledger per config entry. Never read legacy gross/net totals."""

    def __init__(self, hass, entry, statistics):
        self.hass = hass
        self.entry = entry
        self.statistics = statistics
        self.store = Store(
            hass,
            1,
            f"{DOMAIN}.costs.{entry.entry_id}",
            atomic_writes=True,
            serialize_in_event_loop=False,
        )
        self.corrections = ()
        self.price_cache = (None, {})
        self.recovery = PriceRecovery(hass)
        self.diagnostics = None
        self.records = None
        self.last_month = None
        self.last_capture = None
        self._archive_key = None
        self._archive_records = None
        self._archive = []
        self._current = None
        self._last_bucket = None
        self.live_month: LiveMonth | None = None

    async def async_months(self, now, history_start):
        """Return monthly presentation data without reading Recorder or writing storage."""
        month = now.strftime("%Y-%m")
        revisions = self.entry.data.get(CONF_COST_REVISIONS, {})
        key = (
            month,
            history_start,
            str(now.tzinfo),
            tuple(sorted(revisions.items())),
            tuple((e["id"], e["revision"]) for e in self.corrections),
        )
        if self.records is not None and (
            self._archive_key != key or self._archive_records is not self.records
        ):
            self._archive = await self.hass.async_add_executor_job(
                archived_months,
                self.records,
                revisions,
                now.tzinfo,
                month,
                history_start,
                self.corrections,
                self.entry.data.get(CONF_CONTRACT_HISTORY),
            )
            self._archive_key = key
            self._archive_records = self.records
        if self._current and self._current["month"] == month:
            return [*self._archive, self._current]
        return self._archive

    async def _units(self, sources):
        metadata = await get_instance(self.hass).async_add_executor_job(
            partial(get_metadata, self.hass, statistic_ids=sources)
        )
        return {
            key: metadata[key][1]["unit_of_measurement"] if key in metadata else None
            for key in sources
        }

    async def _recover(self, history, dates, revisions, meter, until, tz, today):
        """Choose at most one complete integral per area and local date."""
        recovered = {}
        for day in dates:
            facts = recovered[day] = {}
            start, end = bounds(day, tz)
            previous = _previous(self.records, day, revisions, meter, tz)
            saved = (previous or {}).get("areas", {})
            legacy = _cached(self.price_cache, day, tz, until, history)
            for source in area_sources(history, day):
                prior = saved.get(source)
                if (
                    prior
                    # A new revision may have better evidence than Recorder.
                    and (prior.get("origin") or _key(day, revisions) in self.records)
                    and end <= until
                    and prior.get("seconds") == end - start
                    and prior.get("start", start) == start
                    and compatible_price(history, day, source, prior)
                    and self._valid_service_fact(history, day, tz, source, prior)
                ):
                    facts[source] = prior
                    self.recovery.hits["ledger"] += 1
                elif source in legacy:
                    facts[source] = legacy[source]
                    self.recovery.hits["extrema"] += 1
                else:
                    if (
                        source == self.price_cache[0]
                        and day.isoformat() in self.price_cache[1]
                    ):
                        self.recovery.rejected["incompatible_extrema"] += 1
                    if fact := await self.recovery.integral(
                        source, day, tz, until, today
                    ):
                        facts[source] = fact
        return recovered

    def _valid_service_fact(self, history, day, tz, source, fact):
        if fact.get("origin") not in RAW_ORIGINS:
            return True
        start, stop = bounds(day, tz)
        area = self.recovery.area(source)
        return (
            (area is None or area == fact.get("area"))
            and fact.get("start") == start
            and fact.get("seconds") == stop - start
            and compatible_price(history, day, source, fact)
        )

    async def _read(self, history, dates, meter, until, tz, recovered):
        sources = {meter}
        for day in dates:
            sources.update(area_sources(history, day) - recovered[day].keys())
            contract = active_on(history.retail, day)
            if (
                contract
                and contract.price_model == PriceModel.SPOT
                and contract.price_entity
            ):
                sources.add(contract.price_entity)
        units = await self._units(sources)
        first = datetime.fromtimestamp(bounds(dates[0], tz)[0], UTC)
        last = datetime.fromtimestamp(min(until, bounds(dates[-1], tz)[1]), UTC)

        async def fetch(period, delta):
            return await self.statistics(
                sources,
                first - delta,
                last,
                period,
                {"sum", "mean", "state", "last_reset", "min", "max"},
                {"energy": "kWh"},
            )

        return (
            units,
            await fetch("5minute", timedelta(minutes=5)),
            await fetch("hour", timedelta(hours=1)),
        )

    async def async_capture_yesterday(self, now):
        """Keep short-term rates when the dashboard stays on a historical period."""
        day = now.date() - timedelta(days=1)
        start, end = bounds(day, now.tzinfo)
        if self.last_capture == day or now.timestamp() < end + 300:
            return
        result = await self.async_period(
            datetime.fromtimestamp(start, UTC), datetime.fromtimestamp(end, UTC), now
        )
        if result.get("energy_coverage_percent") == 100:
            self.last_capture = day

    async def async_period(self, start, end, now):
        """Use completed five-minute buckets, allowing Recorder one bucket to flush."""
        self.live_month = None
        self.recovery.reset()
        self.diagnostics = None
        try:
            return await self._period(start, end, now)
        except Exception:
            self.live_month = None
            _LOGGER.exception("Cost history unavailable, preserving external cost data")
            return {
                "status": "incomplete",
                "total_sek": None,
                "issues": ["cost_history_unavailable"],
            }

    async def _period(self, start, end, now):
        self._current = None
        config = self.entry.data
        history = (
            ContractHistory.from_dict(config[CONF_CONTRACT_HISTORY])
            if CONF_CONTRACT_HISTORY in config
            else ContractHistory()
        )
        revisions = config.get(CONF_COST_REVISIONS, {})
        meter = config[CONF_ENERGY_TOTAL]
        if self.records is None:
            data = await self.store.async_load()
            self.records = data["days"] if data is not None else {}
        tz = now.tzinfo
        today = now.date()
        # Freeze every completed day on rollover, including periods not on screen.
        month_key = today.isoformat()[:7]
        if self.last_month != month_key:
            closed = {
                key: dict(row, finalized=True)
                for key, row in self.records.items()
                if key[:7] < month_key
                and key == f"{row['day']}@{revisions.get(key[:7], 0)}"
                and not row["finalized"]
                and _complete(row)
            }
            if closed:
                merged = self.records | closed
                await self.store.async_save({"days": merged})
                self.records = merged
            self.last_month = month_key
        first = start.astimezone(tz).date()
        cutoff = min(int(end.timestamp()), int(now.timestamp()) // 300 * 300 - 300)
        if cutoff <= start.timestamp():
            return {
                "status": "incomplete",
                "total_sek": None,
                "issues": ["waiting_for_recorder"],
            }
        last = datetime.fromtimestamp(cutoff - 1, tz).date()
        dates = list(_dates(first, last))
        # Close the prior day on rollover, even when the new month is selected.
        if first == today.replace(day=1):
            previous = first - timedelta(days=1)
            if _key(previous, revisions) in self.records or any(
                c.effective_from <= previous for c in history.retail
            ):
                dates.insert(0, previous)
        # A complete daily price integral or peak set can be reused while
        # the monthly result is still provisional. A new revision has a new key.
        fingerprint = sha256(
            json.dumps(
                [meter, str(tz), config.get(CONF_CONTRACT_HISTORY)], sort_keys=True
            ).encode()
        ).hexdigest()
        pending = [
            day
            for day in dates
            if not (row := self.records.get(_key(day, revisions)))
            or (
                not row["finalized"]
                and (
                    row.get("cache_key") != fingerprint
                    or any(
                        not self._valid_service_fact(history, day, tz, source, fact)
                        for source, fact in row.get("areas", {}).items()
                    )
                )
            )
        ]
        # Skip identical refreshes of an open five-minute bucket. A gap
        # remains retryable, and a new cutoff or revision invalidates it.
        bucket = (first, cutoff, fingerprint, tuple(sorted(revisions.items())))
        if pending == [today] and self._last_bucket and self._last_bucket[0] == bucket:
            current = {today: self._last_bucket[1]}
            self.recovery.hits["open_bucket"] += 1
        elif pending:
            recovered = await self._recover(
                history, pending, revisions, meter, cutoff, tz, today
            )
            units, fine, hours = await self._read(
                history, pending, meter, cutoff, tz, recovered
            )
            rows, updates = await self.hass.async_add_executor_job(
                _calculate,
                history,
                self.records,
                revisions,
                meter,
                tz,
                pending,
                cutoff,
                today,
                units,
                fine,
                hours,
                recovered,
                fingerprint,
                {
                    edit["previous"]["effective_from"]
                    for edit in config.get(CONF_CONTRACT_CORRECTIONS, ())
                    if edit["schedule"] == "grid"
                },
            )
            if updates:
                merged = self.records | updates
                await self.store.async_save({"days": merged})
                self.records = merged
            current = dict(zip(pending, rows, strict=True))
            if (
                today in current
                and not current[today]["issues"]
                and current[today].get("cache_key")
            ):
                self._last_bucket = (bucket, current[today])
        else:
            current = {}
        selected = [
            current[day] if day in current else self.records[_key(day, revisions)]
            for day in dates
            if day >= first
        ]
        if self.corrections:
            selected = [
                corrected_day(row, self.corrections, history, tz) for row in selected
            ]
        month = first.replace(day=1) == last.replace(day=1)
        is_current = month and first == today.replace(day=1)
        # The current year already contains all MTD evidence. Settle just
        # those days for the sensors, without another Recorder query.
        first_of_month = today.replace(day=1)
        if last >= first_of_month and first <= first_of_month:
            month_start = bounds(first_of_month, tz)[0]
            mtd = selected[-last.day :]
            self.live_month = LiveMonth.from_days(
                history, mtd, now, cutoff, revision=revisions.get(month_key, 0)
            )
            self._current = month_summary(
                month_key,
                mtd,
                last.day,
                cutoff - month_start,
                summary=self.live_month.report,
            )
        result = (
            self.live_month.report.copy()
            if is_current and self.live_month
            else summarize(selected)
        )
        if (
            month
            and not is_current
            and first.day == 1
            and last.day == monthrange(first.year, first.month)[1]
            and selected[-1]["closed"]
        ):
            result["full_month_fixed_gross_sek"] = result["fixed_gross_sek"]
        for day in dates:
            if (
                day >= first
                and day not in current
                and (cached := self.records[_key(day, revisions)].get("areas"))
            ):
                self.recovery.hits["ledger"] += len(cached)
        self.diagnostics = self.recovery.diagnostics(selected, tz)
        result["as_of"] = datetime.fromtimestamp(cutoff, tz).isoformat()
        result["finalized_days"] = sum(row["finalized"] for row in selected)
        result["revisions"] = {
            key: value
            for key, value in revisions.items()
            if first.isoformat()[:7] <= key <= last.isoformat()[:7]
        }
        return result
