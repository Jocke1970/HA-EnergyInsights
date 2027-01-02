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

from . import meter_sync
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
from .partial_archive import TRACKER, history_rows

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
        self.attempted = set()
        self.complete = set()
        self.recovery = {}
        self.error = None
        self.pending_count = None

    @property
    def records(self):
        return (self.state or {}).get("supplement", {}).get("months", {})

    def supplement(self, key, record):
        return {"version": 1, "months": {**self.records, key: record}}

    def history(self):
        return history_rows(self.records)

    @property
    def diagnostics(self):
        state = self.state or {}
        partial = sorted(k for k, v in self.records.items() if v["status"] == "partial")
        status = "disabled"
        if self.error:
            status = "error"
        elif state.get("enabled"):
            status = "pending" if self.pending_count != 0 else "active"
            if partial and status == "active":
                status = "partial"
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
            "complete_months": sorted(self.complete),
            "partial_months": partial,
            "blocked_months": dict(self.failed),
            "partial_quality": {
                k: {
                    field: item["quality"]
                    for field, item in self.records[k]["fields"].items()
                }
                for k in partial
            },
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
            state = await self.store.async_load() or {}
            if state.get("supplement", {}).get("version", 1) != 1:
                raise ArchiveError("unknown_supplement_version")
            self.state = state

    async def _save(self, **updates):
        state = self.state | updates
        if state == self.state:
            return
        await self.store.async_save(state)
        # HA Store can log an I/O failure without raising it to the caller.
        if await self.store.async_load() != state:
            raise ArchiveError("store_failed")
        self.state = state

    async def _journal_transition(self, transition, *args, **kwargs):
        """Serialize offline evidence with the close lock. No public sync action."""
        if transition not in (meter_sync.confirm, meter_sync.observe):
            raise ValueError("invalid transition")
        async with self.lock:
            await self._load()
            journal = transition(self.state.get("meter_journal", []), *args, **kwargs)
            await self._save(meter_journal=journal)

    async def _recover(self):
        snapshot, ledger = await self.hass.async_add_executor_job(
            _inspect, self.files, self.state
        )
        self.complete = set(ledger.months)
        if self.state.get("pending"):
            committed = snapshot.sha256 == self.state["pending"]
            record = self.state.get("pending_record")
            updates = {}
            if committed and record:
                updates["supplement"] = self.supplement(
                    self.state["pending_write"]["month"], record
                )
            await self._save(
                **updates,
                pending_record=None,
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
                self.attempted.clear()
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
            self.complete = set(ledger.months)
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

    def _utilities(self):
        return {
            "energy_kwh": self.entry.data.get(CONF_CURRENT_MONTH_ENERGY),
            "cost_gross_sek": self.entry.data.get(CONF_CURRENT_MONTH_COST_GROSS),
            "cost_net_sek": self.entry.data.get(CONF_CURRENT_MONTH_COST_NET),
        }

    def _previous(self, month, now, evidence=None):
        """Check each available meter independently at a proven monthly reset."""
        boundary = next_month(month)
        if boundary.date() != now.date().replace(day=1):
            return {}
        result = {}
        for field, entity in self._utilities().items():
            state = self.hass.states.get(entity) if entity else None
            if (
                state is None
                or state.state in ("unavailable", "unknown")
                or state.attributes.get("restored")
            ):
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
            if evidence is not None:
                evidence[field] = {
                    "entity": entity,
                    "last_reset": reset.isoformat(),
                    "last_period": str(value),
                    "unit": attrs["unit_of_measurement"],
                }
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
            if field == "power" and entity not in metadata:
                # Missing secondary evidence is allowed. Never assume a unit.
                ids.discard(entity)
                continue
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
            if missing and entity in ids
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
        peak = self.hass.states.get(TRACKER)
        if peak and (
            peak.state in ("unavailable", "unknown") or peak.attributes.get("restored")
        ):
            peak = None
        evidence = {}
        context = {
            "saved": self.records.get(month.strftime("%Y-%m")),
            "timezone": str(month.tzinfo),
            "utilities": self._utilities(),
            "utility_evidence": evidence,
            "factor": factor,
            "fine": fine,
            "report": self.recovery["series"],
            "tracker": dict(peak.attributes) if peak else {},
            "previous": self._previous(month, now, evidence),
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
            self.attempted.clear()
            self.attempt_day = now.date()
        pending = list(missing_months(self.first, now, ledger.months))
        # Give unarchived months priority over retries for saved partials.
        pending.sort(key=lambda pair: pair[0] in self.records)
        self.pending_count = sum(k not in self.records for k, _ in pending)
        for key, month in pending:
            # Even a verified device jump needs separate downstream reconciliation.
            if any(key >= tx["month"] for tx in self.state.get("meter_journal", [])):
                raise ArchiveError("meter_sync_unreconciled")
            if key in self.attempted:
                continue
            self.attempted.add(key)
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
            record = context.get("record")
            if updated is None:
                if key not in self.records:
                    self.pending_count -= 1
                await self._save(
                    supplement=self.supplement(key, record),
                    review=[item for item in review if item != key],
                )
                break
            digest = await self.hass.async_add_executor_job(checksum, updated)
            write = {"month": key, **quality}
            if any(item["gaps"] for item in self.recovery["series"].values()):
                write["recovery"] = self.recovery["series"]
            await self._save(
                pending_record=record,
                pending=digest,
                pending_time=now.isoformat(),
                pending_write=write,
                review=[item for item in review if item != key],
            )
            self._guard(self.state["automation"])
            await self.hass.async_add_executor_job(self.files.append, snapshot, updated)
            updates = {"supplement": self.supplement(key, record)} if record else {}
            if not record:
                self.pending_count -= 1
            await self._save(
                **updates,
                pending_record=None,
                digest=digest,
                pending=None,
                pending_time=None,
                last_success=now.isoformat(),
                pending_write=None,
                last_write=write,
                count=len(ledger.months) + 1,
                last_month=max(key, self.state["last_month"] or ""),
            )
            self.complete.add(key)
            _LOGGER.info("Monthly CSV archive appended %s", key)
            break
        if all(k in self.attempted for k, _ in pending):
            self.checked = now.date()
