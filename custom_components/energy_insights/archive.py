"""Explicit ownership and bounded recovery of the legacy monthly CSV."""

import asyncio
import logging
from functools import partial
from pathlib import Path

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata
from homeassistant.helpers.storage import Store
from homeassistant.util.unit_conversion import EnergyConverter

from .archive_csv import Layout, parse
from .archive_files import ArchiveError, ArchiveFiles, checksum
from .archive_month import boundaries, format_month, missing_months
from .const import CONF_COST_GROSS_TOTAL, CONF_COST_NET_TOTAL, CONF_ENERGY_TOTAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _inspect(files, state):
    snapshot = files.inspect()
    if snapshot.source_sha256 != state["source"]:
        raise ArchiveError("source_changed")
    if snapshot.sha256 not in (state["digest"], state.get("pending")):
        raise ArchiveError("destination_changed")
    return snapshot, parse(snapshot.data, Layout.from_dict(state["layout"]))


def _prepare(files, layout):
    snapshot = files.migrate(lambda raw: parse(raw, layout))
    return snapshot, parse(snapshot.data, layout)


def _sources(fields, config):
    sources = {"energy_kwh": config.get(CONF_ENERGY_TOTAL)}
    for basis, key in (("gross", CONF_COST_GROSS_TOTAL), ("net", CONF_COST_NET_TOTAL)):
        if f"cost_{basis}_sek" in fields or f"avg_price_{basis}_sek_kwh" in fields:
            sources[f"cost_{basis}_sek"] = config.get(key)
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
            "error": self.error,
            "incomplete": dict(list(self.failed.items())[:5]),
        }

    def _guard(self, automation):
        if automation is None:
            return  # Admin explicitly confirmed permanent retirement.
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
            layout = Layout.from_dict(data["layout"])
            if self.state.get("digest"):
                if layout != Layout.from_dict(self.state["layout"]):
                    raise ArchiveError("layout_changed")
                await self._recover()
                return
            snapshot, ledger = await self.hass.async_add_executor_job(
                _prepare, self.files, layout
            )
            self._guard(automation)
            await self._save(
                enabled=False,
                automation=automation,
                digest=snapshot.sha256,
                source=snapshot.source_sha256,
                layout=data["layout"],
                count=len(ledger.months),
                last_month=max(ledger.months, default=None),
            )
            return
        if action != "enable_archive" or not self.state.get("digest"):
            raise ArchiveError("migration_required")
        _, ledger = await self._recover()
        sources = _sources(ledger.layout.fields, self.entry.data)
        self._guard(automation)
        await self._save(
            enabled=True,
            automation=automation,
            sources=sources,
            timezone=str(self.first.tzinfo),
        )

    async def _read(self, month, sources):
        ids = set(sources.values())
        metadata = await get_instance(self.hass).async_add_executor_job(
            partial(get_metadata, self.hass, statistic_ids=ids)
        )
        for field, entity in sources.items():
            unit = (
                metadata[entity][1]["unit_of_measurement"]
                if entity in metadata
                else None
            )
            if unit not in (
                EnergyConverter.VALID_UNITS if field == "energy_kwh" else {"SEK", "kr"}
            ):
                raise ArchiveError("unknown_unit")
        return await self.statistics(
            ids, *boundaries(month), "hour", {"sum"}, {"energy": "kWh"}
        )

    async def async_refresh(self, now):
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
                await self._tick(now)
                self.error = None
            except Exception as exc:  # noqa: BLE001 - isolate archive faults from dashboard
                self._report(exc)
                # Repeated disk or Recorder failures must not trigger I/O every refresh.
                if self.error != "legacy_not_stopped":
                    self.checked = now.date()

    async def _tick(self, now):
        snapshot, ledger = await self._recover()
        sources = _sources(ledger.layout.fields, self.entry.data)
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
            try:
                statistics = await self._read(month, sources)
                updated = await self.hass.async_add_executor_job(
                    format_month, month, statistics, sources, ledger, snapshot.data
                )
            except ArchiveError as exc:
                self.failed[key] = str(exc)
                _LOGGER.warning("Monthly CSV archive deferred %s (%s)", key, exc)
                break
            self._guard(self.state["automation"])
            digest = await self.hass.async_add_executor_job(checksum, updated)
            await self._save(pending=digest, pending_time=now.isoformat())
            self._guard(self.state["automation"])
            await self.hass.async_add_executor_job(self.files.append, snapshot, updated)
            await self._save(
                digest=digest,
                pending=None,
                pending_time=None,
                last_success=now.isoformat(),
                count=len(ledger.months) + 1,
                last_month=max(key, self.state["last_month"] or ""),
            )
            self.pending_count -= 1
            _LOGGER.info("Monthly CSV archive appended %s", key)
            break
        if self.pending_count == len(self.failed):
            self.checked = now.date()
