"""Adding Deedbox from Home Assistant's UI."""

from collections.abc import Mapping
from typing import Any, override

import probatio

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .analytics import analytics_options
from .api import (
    DeedboxAuthError,
    DeedboxClient,
    DeedboxConnectionError,
    DeedboxData,
    DeedboxForbiddenError,
    DeedboxResponseError,
    normalize_token,
)
from .const import CONF_ANALYTICS, DOMAIN, INTEGRATIONS_URL, LOGGER, PRIVACY_URL

TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

TOKEN_SCHEMA = probatio.Schema({probatio.Required(CONF_TOKEN): TOKEN_SELECTOR})
USER_SCHEMA = TOKEN_SCHEMA.extend(
    {probatio.Required(CONF_ANALYTICS, default=True): BooleanSelector()}
)
OPTIONS_SCHEMA = probatio.Schema(
    {probatio.Required(CONF_ANALYTICS, default=False): BooleanSelector()}
)
# Translations can't hold URLs, so their links are filled in from here.
PLACEHOLDERS = {"integrations_url": INTEGRATIONS_URL, "privacy_url": PRIVACY_URL}


class DeedboxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Connects one household."""

    VERSION = 1

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Return the flow behind Configure."""
        return DeedboxOptionsFlow()

    async def _validate(
        self, user_input: dict[str, Any], errors: dict[str, str]
    ) -> tuple[dict[str, str], DeedboxData] | None:
        """Try the token. Fills in errors and returns None if it doesn't work."""
        token = normalize_token(user_input[CONF_TOKEN])
        client = DeedboxClient(async_get_clientsession(self.hass), token)

        try:
            data = await client.get_data()
        except DeedboxConnectionError:
            errors["base"] = "cannot_connect"
        except DeedboxAuthError:
            errors[CONF_TOKEN] = "invalid_auth"
        except DeedboxForbiddenError:
            errors[CONF_TOKEN] = "forbidden"
        except DeedboxResponseError:
            errors["base"] = "invalid_response"
        except Exception:
            LOGGER.exception("Unexpected error connecting to Deedbox")
            errors["base"] = "unknown"
        else:
            return {CONF_TOKEN: token}, data
        return None

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the token."""
        errors: dict[str, str] = {}
        if user_input is not None and (
            result := await self._validate(user_input, errors)
        ):
            entry_data, data = result
            await self.async_set_unique_id(data.household_id)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=data.household or "Deedbox",
                data=entry_data,
                options=analytics_options(user_input[CONF_ANALYTICS]),
            )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                # A mistyped token is retyped; a choice made is kept.
                USER_SCHEMA,
                {CONF_ANALYTICS: (user_input or {}).get(CONF_ANALYTICS, True)},
            ),
            errors=errors,
            description_placeholders=PLACEHOLDERS,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Deedbox refused the token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None and (
            result := await self._validate(user_input, errors)
        ):
            entry_data, data = result
            await self.async_set_unique_id(data.household_id)
            self._abort_if_unique_id_mismatch(reason="wrong_household")
            return self.async_update_reload_and_abort(entry, data_updates=entry_data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders=PLACEHOLDERS,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the token."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None and (
            result := await self._validate(user_input, errors)
        ):
            entry_data, data = result
            await self.async_set_unique_id(data.household_id)
            self._abort_if_unique_id_mismatch(reason="wrong_household")
            return self.async_update_reload_and_abort(entry, data_updates=entry_data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders=PLACEHOLDERS,
        )


class DeedboxOptionsFlow(OptionsFlowWithReload):
    """Changes the choice about anonymous usage."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Turn anonymous usage on or off."""
        options = self.config_entry.options
        if user_input is not None:
            enabled = user_input[CONF_ANALYTICS]
            if enabled == options.get(CONF_ANALYTICS, False):
                return self.async_create_entry(data=dict(options))
            return self.async_create_entry(data=analytics_options(enabled))

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, options),
            description_placeholders=PLACEHOLDERS,
        )
