"""Administrative actions for a single Energy Insights installation."""

import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .archive_files import ArchiveError
from .const import DOMAIN


def register_archive_services(hass):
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
            await coordinator.archive.async_action(call.service, call.data)
        except ArchiveError as exc:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="archive_failed",
                translation_placeholders={"reason": str(exc)},
            ) from exc
        finally:
            coordinator.async_update_listeners()

    guard = {
        probatio.Required("confirm_stopped"): bool,
        probatio.Optional("legacy_automation"): cv.entity_domain("automation"),
        probatio.Optional("retired"): bool,
    }
    for action, fields in (
        ("migrate_archive", {**guard, probatio.Required("layout"): dict}),
        ("enable_archive", guard),
        ("disable_archive", {}),
    ):
        async_register_admin_service(
            hass, DOMAIN, action, handle, probatio.Schema(fields)
        )
