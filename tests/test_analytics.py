"""What is reported, and when nothing is."""

from typing import Any

from aiohttp import ClientConnectionError
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.deedbox.const import ANALYTICS_INTERVAL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .conftest import API, FILTER_ID, GUTTERS_ID, HOUSEHOLD_ID, SUMMARY, Serve

UMAMI = "https://umami.example.com"
WITH_ANALYTICS = {**SUMMARY, "analytics": {"url": UMAMI, "website_id": "site"}}
ON = {"analytics": True, "analytics_id": "random"}


def reports(aioclient_mock: AiohttpClientMocker) -> list[tuple[Any, Any]]:
    """Return the body and headers of everything sent to Umami."""
    return [
        (data, headers)
        for _, url, data, headers in aioclient_mock.mock_calls
        if str(url).startswith(UMAMI)
    ]


async def set_up(
    hass: HomeAssistant, entry: MockConfigEntry, options: dict[str, Any]
) -> None:
    """Connect with these options."""
    hass.config_entries.async_update_entry(entry, options=options)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_reports_what_happened_and_nothing_personal(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    serve: Serve,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Daily use, check-offs and readings are counted."""
    serve(summary=WITH_ANALYTICS)
    aioclient_mock.post(f"{UMAMI}/api/send", json={})
    aioclient_mock.post(f"{API}/tasks/{GUTTERS_ID}/complete", json={})
    aioclient_mock.post(f"{API}/usage", json={})
    await set_up(hass, entry, ON)

    [(body, headers)] = reports(aioclient_mock)
    assert body["type"] == "event"
    assert set(body["payload"]) == {"website", "hostname", "url", "name", "id", "data"}
    assert body["payload"]["website"] == "site"
    assert body["payload"]["id"] == "random"
    assert set(body["payload"]["data"]) == {
        "integration_version",
        "home_assistant_version",
    }
    assert headers["User-Agent"].startswith("Deedbox/")

    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": GUTTERS_ID, "status": "completed"},
        target={"entity_id": "todo.latham_home_tasks"},
        blocking=True,
    )
    await hass.services.async_call(
        "deedbox",
        "record_usage",
        {"amount": 2},
        target={"entity_id": "sensor.latham_home_replace_hvac_filter"},
        blocking=True,
    )
    freezer.tick(ANALYTICS_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    sent = reports(aioclient_mock)
    assert [body["payload"]["name"] for body, _ in sent] == [
        "active",
        "task_completed",
        "usage_recorded",
        "active",
    ]
    for private in (HOUSEHOLD_ID, FILTER_ID, GUTTERS_ID, "Latham", "gutters", "token"):
        assert private not in str(sent)


@pytest.mark.parametrize(
    ("options", "summary"),
    [
        ({"analytics": False}, WITH_ANALYTICS),
        ({}, WITH_ANALYTICS),
        (ON, SUMMARY),
        (ON, {**SUMMARY, "analytics": None}),
        (ON, {**SUMMARY, "analytics": {"url": UMAMI, "website_id": None}}),
    ],
    ids=["off", "never asked", "older Deedbox", "Deedbox has it off", "incomplete"],
)
async def test_reports_nothing(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    serve: Serve,
    aioclient_mock: AiohttpClientMocker,
    options: dict[str, Any],
    summary: dict[str, Any],
) -> None:
    """It takes a yes here and an address from Deedbox."""
    serve(summary=summary)
    await set_up(hass, entry, options)
    assert entry.state is ConfigEntryState.LOADED
    assert not reports(aioclient_mock)


@pytest.mark.parametrize("failure", [{"exc": ClientConnectionError()}, {"status": 500}])
async def test_a_failure_changes_nothing(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    serve: Serve,
    aioclient_mock: AiohttpClientMocker,
    failure: dict[str, Any],
) -> None:
    """Deedbox works the same when Umami doesn't."""
    serve(summary=WITH_ANALYTICS)
    aioclient_mock.post(f"{UMAMI}/api/send", **failure)
    await set_up(hass, entry, ON)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.latham_home_overdue_tasks").state == "1"
