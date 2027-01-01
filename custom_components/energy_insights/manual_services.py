"""Admin-only preview and one-use confirmation of a manual energy event."""

import asyncio
from datetime import UTC, date, datetime
from time import monotonic
from uuid import uuid4

import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_CONTRACT_HISTORY, CONF_ENERGY_TOTAL, DOMAIN
from .contracts import ContractHistory, PriceModel, active_on
from .cost_intervals import preferred_intervals, recorder_intervals
from .manual_energy import active, daily, proposal


def public(event):
    return {k: v for k, v in event.items() if k not in ("prices", "comment")}


class ManualLedger:
    def __init__(self, hass, entry):
        self.store = Store(
            hass, 1, f"{DOMAIN}.manual_energy.{entry.entry_id}", atomic_writes=True
        )
        self.source = entry.data[CONF_ENERGY_TOTAL]
        self.events = None
        self.pending = None
        self.lock = asyncio.Lock()

    async def load(self):
        if self.events is None:
            self.events = await self.store.async_load() or []

    def current(self):
        return active(self.events or [], self.source)

    async def preview(self, coordinator, data, user):
        async with self.lock:
            await self.load()
            now = dt_util.now()
            self.pending = None
            event = proposal(
                data,
                self.events,
                coordinator.calibration.history,
                self.source,
                now.tzinfo,
                now,
                coordinator.history_start,
                uuid4().hex,
            )
            days = daily([event], now.tzinfo)
            if event["active"] and coordinator._costs:
                event["prices"] = await spot_snapshot(coordinator, event, days)
            token = uuid4().hex
            self.pending = (token, user, monotonic() + 600, event)
            return {
                "token": token,
                "expires_seconds": 600,
                "proposal": public(event),
                "comment": event["comment"],
                "daily_kwh": {k: str(v) for k, v in days.items()},
                "previous": next(
                    (
                        public(e)
                        for e in reversed(self.events)
                        if e["id"] == event["id"]
                    ),
                    None,
                ),
                "physical_sync": "blocked",
                "legacy_costs": "unchanged",
            }

    async def confirm(self, token, user):
        async with self.lock:
            if (
                not self.pending
                or self.pending[:2] != (token, user)
                or self.pending[2] < monotonic()
            ):
                raise ValueError("invalid_preview")
            event = self.pending[3]
            self.pending = None
            events = [
                *self.events,
                {**event, "registered_at": dt_util.utcnow().isoformat()},
            ]
            if (await self.store.async_load() or []) != self.events:
                raise ValueError("store_changed")
            await self.store.async_save(events)
            if await self.store.async_load() != events:
                raise ValueError("store_failed")
            self.events = events


async def spot_snapshot(coordinator, event, days):
    """Fetch price facts only on explicit preview, never on a periodic refresh."""
    config = coordinator.config_entry.data
    if not config.get(CONF_CONTRACT_HISTORY):
        return {}
    history = ContractHistory.from_dict(config[CONF_CONTRACT_HISTORY])
    sources = {
        r.price_entity
        for day in days
        if (r := active_on(history.retail, date.fromisoformat(day)))
        and r.price_model == PriceModel.SPOT
        and r.price_entity
    }
    if not sources:
        return {}
    units = await coordinator._costs._units(sources)
    a = event["start"] // 3600 * 3600
    b = (event["end"] + 3599) // 3600 * 3600
    if b - a > 366 * 86400:
        raise ValueError("spot_period")
    facts = []
    for period, step in (("5minute", 300), ("hour", 3600)):
        rows = await coordinator._statistics(
            sources,
            datetime.fromtimestamp(a, UTC),
            datetime.fromtimestamp(b, UTC),
            period,
            {"mean", "state", "min", "max"},
        )
        facts.append(
            {
                s: recorder_intervals(rows.get(s, ()), step, price_unit=units.get(s))
                for s in sources
            }
        )
    return {
        s: [
            [i.start, i.end, str(i.value)]
            for i in preferred_intervals(facts[0][s], facts[1][s], a, b)
        ]
        for s in sources
    }


def register_manual(hass):
    async def handle(call):
        entries = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state is ConfigEntryState.LOADED
        ]
        if len(entries) != 1:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="archive_unavailable"
            )
        coordinator = entries[0].runtime_data
        try:
            if call.service == "preview_energy_correction":
                return await coordinator.manual.preview(
                    coordinator, call.data, call.context.user_id
                )
            await coordinator.manual.confirm(call.data["token"], call.context.user_id)
        except ValueError as exc:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="correction_failed",
                translation_placeholders={"reason": str(exc)},
            ) from exc
        await coordinator.async_request_refresh()
        return None

    fields = {
        probatio.Optional(k): str
        for k in ("start", "end", "reason", "comment", "correction_id")
    }
    fields.update(
        {
            probatio.Optional(k): probatio.Coerce(str)
            for k in ("energy_kwh", "average_w", "offset_pair")
        }
    )
    fields.update({probatio.Optional(k): bool for k in ("confirm_offset", "revoke")})
    async_register_admin_service(
        hass,
        DOMAIN,
        "preview_energy_correction",
        handle,
        probatio.Schema(fields),
        supports_response=SupportsResponse.ONLY,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        "confirm_energy_correction",
        handle,
        probatio.Schema({probatio.Required("token"): str}),
    )
