"""Adding, reauthenticating and reconfiguring from the UI."""

from typing import Any

from aiohttp import ClientConnectionError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.deedbox.const import (
    CONF_ANALYTICS,
    CONF_ANALYTICS_ID,
    DOMAIN,
    INTEGRATIONS_URL,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import API, HOUSEHOLD_ID, SUMMARY, Serve

INPUT = {CONF_TOKEN: "1|token"}

FAILURES = [
    ({"exc": ClientConnectionError()}, "base", "cannot_connect"),
    ({"exc": TimeoutError()}, "base", "cannot_connect"),
    ({"status": 502}, "base", "cannot_connect"),
    ({"status": 429}, "base", "cannot_connect"),
    ({"status": 401}, CONF_TOKEN, "invalid_auth"),
    ({"status": 403}, CONF_TOKEN, "forbidden"),
    ({"status": 404}, "base", "invalid_response"),
    ({"status": 302}, "base", "invalid_response"),
    ({"text": "<html>"}, "base", "invalid_response"),
    ({"json": []}, "base", "invalid_response"),
    ({"exc": RuntimeError()}, "base", "unknown"),
]


async def start(hass: HomeAssistant) -> Any:
    """Open the form."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert not result["errors"]
    assert result["description_placeholders"]["integrations_url"] == INTEGRATIONS_URL
    return result


async def test_connects(
    hass: HomeAssistant, serve: Serve, aioclient_mock: AiohttpClientMocker
) -> None:
    """A token makes an entry named for the household."""
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Latham home"
    assert result["data"] == INPUT
    assert result["result"].options[CONF_ANALYTICS] is True
    assert result["result"].options[CONF_ANALYTICS_ID]
    assert result["result"].unique_id == HOUSEHOLD_ID
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == "Bearer 1|token"


async def test_tidies_what_was_pasted(hass: HomeAssistant, serve: Serve) -> None:
    """Spaces and a Bearer prefix are dropped from the token."""
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: " Bearer 1|token "}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == INPUT


@pytest.mark.parametrize(("failure", "field", "error"), FAILURES)
async def test_explains_failures_and_recovers(
    hass: HomeAssistant, serve: Serve, failure: dict[str, Any], field: str, error: str
) -> None:
    """Each failure has its own message, and trying again works."""
    serve(**failure)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}

    serve()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_a_token_for_something_else_is_refused(
    hass: HomeAssistant, serve: Serve, aioclient_mock: AiohttpClientMocker
) -> None:
    """A read token gets the summary but not the tasks."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/summary", json=SUMMARY)
    aioclient_mock.get(f"{API}/tasks", status=403)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["errors"] == {CONF_TOKEN: "forbidden"}


async def test_a_server_too_old_is_refused(hass: HomeAssistant, serve: Serve) -> None:
    """Without a household id there is nothing to tell households apart by."""
    serve(summary={"household": "Latham home"})
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["errors"] == {"base": "invalid_response"}


async def test_a_household_connects_once(
    hass: HomeAssistant, serve: Serve, entry: MockConfigEntry
) -> None:
    """The same household can't be added twice."""
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, connected: MockConfigEntry, serve: Serve
) -> None:
    """A new token replaces the refused one, after any wrong ones."""
    result = await connected.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"]["integrations_url"] == INTEGRATIONS_URL

    serve(status=401)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "2|wrong"}
    )
    assert result["errors"] == {CONF_TOKEN: "invalid_auth"}

    serve(status=404)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "2|new"}
    )
    assert result["errors"] == {"base": "invalid_response"}

    serve()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "2|new"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert connected.data == {CONF_TOKEN: "2|new"}
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize("flow", ["reauth", "reconfigure"])
async def test_another_household_cannot_take_over(
    hass: HomeAssistant, connected: MockConfigEntry, serve: Serve, flow: str
) -> None:
    """A token for a different household would mix up its entities."""
    result = await getattr(connected, f"start_{flow}_flow")(hass)
    serve(summary={**SUMMARY, "household_id": "someone-else"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "9|other"}
    )
    assert result["reason"] == "wrong_household"
    assert connected.data[CONF_TOKEN] == "1|token"


async def test_reconfigure(
    hass: HomeAssistant, connected: MockConfigEntry, serve: Serve
) -> None:
    """A token can be replaced before it's refused."""
    result = await connected.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    assert result["description_placeholders"]["integrations_url"] == INTEGRATIONS_URL

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "2|new"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert connected.data == {CONF_TOKEN: "2|new"}


async def test_analytics_can_be_turned_off_when_adding(
    hass: HomeAssistant, serve: Serve
) -> None:
    """Off means off, with no id kept, even after a mistyped token."""
    serve(status=401)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**INPUT, CONF_ANALYTICS: False}
    )
    [field] = [key for key in result["data_schema"].schema if key == CONF_ANALYTICS]
    assert field.description == {"suggested_value": False}

    serve()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**INPUT, CONF_ANALYTICS: False}
    )
    assert result["result"].options == {CONF_ANALYTICS: False}


async def test_analytics_can_be_changed_later(
    hass: HomeAssistant, connected: MockConfigEntry
) -> None:
    """Turning it on makes an id, saving again keeps it, and turning it off drops it."""

    async def choose(enabled: bool) -> dict[str, Any]:
        result = await hass.config_entries.options.async_init(connected.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ANALYTICS: enabled}
        )
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        return dict(connected.options)

    on = await choose(True)
    assert on[CONF_ANALYTICS_ID]
    assert await choose(True) == on
    assert await choose(False) == {CONF_ANALYTICS: False}
