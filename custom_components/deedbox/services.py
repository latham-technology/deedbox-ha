"""The integration's action."""

import probatio

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
    UnknownUser,
)
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.service import async_extract_entity_ids

from .const import ATTR_AMOUNT, DOMAIN, SERVICE_RECORD_USAGE, USAGE_KEY
from .coordinator import DeedboxConfigEntry

SCHEMA = cv.make_entity_service_schema(
    {
        probatio.Required(ATTR_AMOUNT): probatio.All(
            probatio.Coerce(float), probatio.Range(min=0, max=100000)
        )
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the action.

    Not as an entity action: Home Assistant skips those without a word while the entity is
    unavailable, so one failed poll before a daily reading would lose that day's usage.
    """
    hass.services.async_register(
        DOMAIN, SERVICE_RECORD_USAGE, _async_record_usage, schema=SCHEMA
    )


async def _async_record_usage(call: ServiceCall) -> None:
    """Send usage since the last reading to each chosen sensor's task."""
    targets = await _async_usage_tasks(call)
    amount = call.data[ATTR_AMOUNT]
    # Nothing to add is fine, and sends nothing.
    if amount == 0:
        return

    for entry, _ in targets:
        if entry.state is not ConfigEntryState.LOADED:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            )
    for entry, task_id in targets:
        await entry.runtime_data.async_record_usage(task_id, amount)


async def _async_usage_tasks(call: ServiceCall) -> list[tuple[DeedboxConfigEntry, str]]:
    """Return the chosen tasks, refusing any other Deedbox entity."""
    hass = call.hass
    registry = er.async_get(hass)
    user = None
    if call.context.user_id:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user is None:
            raise UnknownUser(context=call.context)

    targets: list[tuple[DeedboxConfigEntry, str]] = []
    for entity_id in sorted(await async_extract_entity_ids(call)):
        registered = registry.async_get(entity_id)
        # An area or label can hold other integrations' entities too.
        if registered is None or registered.platform != DOMAIN:
            continue
        if user and not user.permissions.check_entity(entity_id, POLICY_CONTROL):
            raise Unauthorized(
                context=call.context, entity_id=entity_id, permission=POLICY_CONTROL
            )
        entry = hass.config_entries.async_get_entry(registered.config_entry_id or "")
        prefix = f"{entry.unique_id}_{USAGE_KEY}" if entry else None
        if entry is None or not registered.unique_id.startswith(prefix):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_a_usage_sensor"
            )
        targets.append((entry, registered.unique_id.removeprefix(prefix)))

    if not targets:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_usage_sensor"
        )
    return targets
