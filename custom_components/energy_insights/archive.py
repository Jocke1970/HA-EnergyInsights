"""Explicit ownership and bounded recovery of the legacy monthly CSV."""

import asyncio
import logging
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata
from homeassistant.helpers.storage import Store
from homeassistant.util.unit_conversion import EnergyConverter, PowerConverter

from .archive_csv import parse
from .archive_files import ArchiveError, ArchiveFiles, checksum
from .archive_month import (
    TOTALS,
    boundaries,
    format_month,
    missing_hours,
    missing_months,
    next_month,
)
from .const import (
    CONF_COST_GROSS_TOTAL,
    CONF_COST_NET_TOTAL,
    CONF_CURRENT_MONTH_COST_GROSS,
    CONF_CURRENT_MONTH_COST_NET,
    CONF_CURRENT_MONTH_ENERGY,
    CONF_ENERGY_TOTAL,
    CONF_POWER,
    CONF_PRICE_NET,
    DOMAIN,
)
from .cost_intervals import number, price_factor

_LOGGER = logging.getLogger(__name__)


def _inspect(files, state):
    snapshot = files.inspect()
    if snapshot.source_sha256 != state["source"]:
        raise ArchiveError("source_changed")
    if snapshot.sha256 not in (state["digest"], state.get("pending")):
        raise ArchiveError("destination_changed")
    return snapshot, parse(snapshot.data)


def _prepare(files):
    snapshot = files.migrate(parse)
    return snapshot, parse(snapshot.data)


def _sources(config):
    sources = {
        "energy_kwh": config.get(CONF_ENERGY_TOTAL),
        "cost_gross_sek": config.get(CONF_COST_GROSS_TOTAL),
        "cost_net_sek": config.get(CONF_COST_NET_TOTAL),
        "power": config.get(CONF_POWER),
    }
    if price := config.get(CONF_PRICE_NET):
        sources["price"] = price
    if not all(sources.values()) or len(set(sources.values())) != len(sources):
        raise ArchiveError("missing_sources")
    return sources


class MonthlyArchive:
    """The dashboard never depends on successful archival."""

    def __init__(self, hass, entry, statistics, first):
        self.hass = hass
        self.entry = entry
        self.statistics = statistics
        self.first = first
        self.files = ArchiveFiles(Path(hass.config.path()))
        self.store = Store(
            hass, 1, f"{DOMAIN}.archive.{entry.entry_id}", atomic_writes=True
        )
        self.lock = asyncio.Lock()
        self.state = None
        self.checked = None
        self.attempt_day = None
        self.failed = {}
        self.recovery = {}
        self.error = None
        self.pending_count = None

    @property
    def diagnostics(self):
        state = self.state or {}
        status = "disabled"
        if self.error:
            status = "error"
        elif state.get("enabled"):
            status = "pending" if self.pending_count != 0 else "active"
            if self.failed:
                status = "incomplete"
        migration = "verified" if state.get("digest") else "unverified"
        if self.error in {
            "source_changed",
            "destination_changed",
            "destination_missing",
            "archive_changed",
            "destination_conflict",
            "migration_changed",
        }:
            migration = "conflict"
        return {
            "status": status,
            "enabled": state.get("enabled", False),
            "migration": migration,
            "last_month": state.get("last_month"),
            "month_count": state.get("count"),
            "last_success": state.get("last_success"),
            "pending_months": self.pending_count,
            "last_write": state.get("last_write"),
            "historical_boundary_months": state.get("boundary_months", []),
            "review_months": state.get("review", []),
            "error": self.error,
            "recovery": self.recovery,
            "incomplete": dict(list(self.failed.items())[:5]),
        }

    def _guard(self, automation):
        # Match the package's unique ID even when HA has renamed the entity.
        for item in self.hass.states.async_all("automation"):
            if (
                item.attributes.get("id") == "el_manadsarkiv_automatisk"
                and item.entity_id != automation
            ):
                raise ArchiveError("legacy_automation_changed")
        script = self.hass.states.get("script.el_manadsarkiv_spara_foregaende_manad")
        if script and (
            script.state != "off" or script.attributes.get("current", 0) != 0
        ):
            raise ArchiveError("legacy_not_stopped")
        if automation is None:
            if script or self.hass.services.has_service(
                "shell_command", "el_manadsarkiv_append"
            ):
                raise ArchiveError("legacy_not_retired")
            return
        state = self.hass.states.get(automation)
        if (
            state is None
            or state.state != "off"
            or state.attributes.get("current") != 0
        ):
            raise ArchiveError("legacy_not_stopped")

    async def _load(self):
        if self.state is None:
            self.state = await self.store.async_load() or {}

    async def _save(self, **updates):
        state = self.state | updates
        if state == self.state:
            return
        await self.store.async_save(state)
        # HA Store can log an I/O failure without raising it to the caller.
        if await self.store.async_load() != state:
            raise ArchiveError("store_failed")
        self.state = state

    async def _recover(self):
        snapshot, ledger = await self.hass.async_add_executor_job(
            _inspect, self.files, self.state
        )
        if self.state.get("pending"):
            committed = snapshot.sha256 == self.state["pending"]
            await self._save(
                digest=snapshot.sha256,
                pending=None,
                pending_time=None,
                pending_write=None,
                last_write=self.state.get("pending_write")
                if committed
                else self.state.get("last_write"),
                last_success=self.state["pending_time"]
                if committed
                else self.state.get("last_success"),
                count=len(ledger.months),
                last_month=max(ledger.months, default=None),
            )
        return snapshot, ledger

    def _report(self, exc):
        code = str(exc) if isinstance(exc, ArchiveError) else type(exc).__name__
        if code != self.error:
            _LOGGER.error("Monthly CSV archive paused (%s)", code)
        self.error = code
        self.checked = None

    async def async_action(self, action, data):
        async with self.lock:
            try:
                await self._load()
                if action == "disable_archive":
                    await self._save(enabled=False)
                else:
                    await self._configure(action, data)
                self.error = self.checked = self.pending_count = None
                self.failed.clear()
                _LOGGER.info("Monthly CSV archive action completed (%s)", action)
            except Exception as exc:
                self._report(exc)
                raise ArchiveError(self.error) from exc

    async def _configure(self, action, data):
        if self.state.get("enabled"):
            raise ArchiveError("disable_first")
        automation = data.get("legacy_automation")
        if data.get("confirm_stopped") is not True or bool(automation) == bool(
            data.get("retired")
        ):
            raise ArchiveError("confirmation_required")
        known = self.state.get("automation")
        if known and known != automation and self.hass.states.get(known) is not None:
            raise ArchiveError("legacy_automation_changed")
        self._guard(automation)
        if action == "migrate_archive":
            if self.state.get("digest"):
                await self._recover()
                return
            snapshot, ledger = await self.hass.async_add_executor_job(
                _prepare, self.files
            )
            self._guard(automation)
            await self._save(
                enabled=False,
                automation=automation,
                digest=snapshot.sha256,
                source=snapshot.source_sha256,
                boundary_months=list(ledger.boundary_months),
                count=len(ledger.months),
                last_month=max(ledger.months, default=None),
            )
            return
        if action != "enable_archive" or not self.state.get("digest"):
            raise ArchiveError("migration_required")
        await self._recover()
        sources = _sources(self.entry.data)
        self._guard(automation)
        await self._save(
            enabled=True,
            automation=automation,
            sources=sources,
            timezone=str(self.first.tzinfo),
        )

    def _previous(self, month, now):
        """Check each available meter independently at a proven monthly reset."""
        boundary = next_month(month)
        if boundary.date() != now.date().replace(day=1):
            return {}
        result = {}
        for field, key in zip(
            TOTALS,
            (
                CONF_CURRENT_MONTH_ENERGY,
                CONF_CURRENT_MONTH_COST_GROSS,
                CONF_CURRENT_MONTH_COST_NET,
            ),
            strict=True,
        ):
            entity = self.entry.data.get(key)
            state = self.hass.states.get(entity) if entity else None
            if state is None or state.state in ("unavailable", "unknown"):
                continue
            attrs = state.attributes
            try:
                reset = datetime.fromisoformat(attrs["last_reset"])
            except (TypeError, KeyError, ValueError):
                continue
            value = number(attrs.get("last_period"))
            valid_units = {"kWh"} if field == "energy_kwh" else {"SEK", "kr"}
            if (
                reset.tzinfo is None
                or not 0 <= reset.timestamp() - boundary.timestamp() < 60
                or value is None
                or attrs.get("unit_of_measurement") not in valid_units
            ):
                continue
            result[field] = value
        return result

    async def _read(self, month, sources, now, cache):
        ids = set(sources.values())
        metadata = await get_instance(self.hass).async_add_executor_job(
            partial(get_metadata, self.hass, statistic_ids=ids)
        )
        factor = None
        for field, entity in sources.items():
            self.recovery["checking_entity"] = entity
            meta = metadata[entity][1] if entity in metadata else {}
            unit = meta.get("unit_of_measurement")
            if field == "price":
                factor = price_factor(unit)
                if factor is None:
                    ids.discard(entity)
                continue
            if field in ("energy_kwh", "power"):
                converter, target = (
                    (EnergyConverter, "kWh")
                    if field == "energy_kwh"
                    else (PowerConverter, "kW")
                )
                if unit not in converter.VALID_UNITS or (
                    unit != target
                    and meta.get("unit_class") not in (None, converter.UNIT_CLASS)
                ):
                    raise ArchiveError("unknown_unit")
            elif unit not in ("SEK", "kr"):
                raise ArchiveError("unknown_unit")
        self.recovery.pop("checking_entity", None)
        statistics = await self.statistics(
            ids,
            *boundaries(month),
            "hour",
            {"sum", "state", "mean", "max", "min", "last_reset"},
            {"energy": "kWh", "power": "kW"},
        )
        gaps = {
            entity: missing
            for _, entity, expected, missing in missing_hours(
                month, statistics, sources
            )
            if missing
        }
        fine = {}
        if gaps and statistics:
            times = set().union(*gaps.values())
            fine = await self.statistics(
                set(gaps),
                datetime.fromtimestamp(min(times) - 300, UTC),
                datetime.fromtimestamp(max(times) + 7200, UTC),
                "5minute",
                {"sum", "state", "max", "last_reset"},
                {"energy": "kWh", "power": "kW"},
            )
        peak = self.hass.states.get("sensor.el_toppeffekt_manadsarkiv")
        context = {
            "factor": factor,
            "fine": fine,
            "report": self.recovery["series"],
            "tracker": dict(peak.attributes) if peak else {},
            "previous": self._previous(month, now),
            "cache": cache or {},
        }
        return statistics, context

    async def async_refresh(self, now, price_cache=None):
        """One missing month per tick, retry incomplete periods next day or restart."""
        async with self.lock:
            try:
                await self._load()
                if not self.state.get("enabled"):
                    return
                self._guard(self.state["automation"])
                if self.checked == now.date():
                    return
                if now.day == 1 and now.hour < 1:
                    return
                await self._tick(now, price_cache)
                self.error = None
            except Exception as exc:  # noqa: BLE001 - isolate archive faults from dashboard
                self._report(exc)
                # Repeated disk or Recorder failures must not trigger I/O every refresh.
                if self.error != "legacy_not_stopped":
                    self.checked = now.date()

    async def _tick(self, now, price_cache):
        snapshot, ledger = await self._recover()
        sources = _sources(self.entry.data)
        if (
            sources != self.state["sources"]
            or str(now.tzinfo) != self.state["timezone"]
        ):
            raise ArchiveError("configuration_changed")
        if max(ledger.months, default="") >= now.strftime("%Y-%m"):
            raise ArchiveError("open_month")
        if self.attempt_day != now.date():
            self.failed.clear()
            self.attempt_day = now.date()
        pending = list(missing_months(self.first, now, ledger.months))
        self.pending_count = len(pending)
        for key, month in pending:
            if key in self.failed:
                continue
            self.recovery = {"month": key, "series": {}}
            review = self.state.get("review", [])
            try:
                if key in review and len(self._previous(month, now)) != len(TOTALS):
                    raise ArchiveError("utility_mismatch")
                statistics, context = await self._read(month, sources, now, price_cache)
                updated, quality = await self.hass.async_add_executor_job(
                    format_month,
                    month,
                    statistics,
                    sources,
                    ledger,
                    snapshot.data,
                    context,
                )
            except ArchiveError as exc:
                if str(exc) == "utility_mismatch" and key not in review:
                    await self._save(review=[*review, key])
                self.recovery["blocked"] = str(exc)
                self.failed[key] = str(exc)
                _LOGGER.warning("Monthly CSV archive deferred %s (%s)", key, exc)
                break
            self._guard(self.state["automation"])
            digest = await self.hass.async_add_executor_job(checksum, updated)
            write = {"month": key, **quality}
            if any(item["gaps"] for item in self.recovery["series"].values()):
                write["recovery"] = self.recovery["series"]
            await self._save(
                pending=digest,
                pending_time=now.isoformat(),
                pending_write=write,
                review=[item for item in review if item != key],
            )
            self._guard(self.state["automation"])
            await self.hass.async_add_executor_job(self.files.append, snapshot, updated)
            await self._save(
                digest=digest,
                pending=None,
                pending_time=None,
                last_success=now.isoformat(),
                pending_write=None,
                last_write=write,
                count=len(ledger.months) + 1,
                last_month=max(key, self.state["last_month"] or ""),
            )
            self.pending_count -= 1
            _LOGGER.info("Monthly CSV archive appended %s", key)
            break
        if self.pending_count == len(self.failed):
            self.checked = now.date()
