"""Setup, polling, entities, the to-do list and the usage action."""

from copy import deepcopy
from typing import Any

from aiohttp import ClientConnectionError
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.deedbox.const import DOMAIN, UPDATE_INTERVAL
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_TOKEN, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import API, FILTER_ID, GUTTERS_ID, HOME_ID, SUMMARY, TASKS, Serve

FILTER_SENSOR = "sensor.latham_home_replace_hvac_filter"
TODO = "todo.latham_home_tasks"
VALUE = "sensor.latham_home_main_house_estimated_value"
BASIS = "sensor.latham_home_main_house_adjusted_basis"


async def poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Let the next poll happen."""
    freezer.tick(UPDATE_INTERVAL * 1.1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def posts(aioclient_mock: AiohttpClientMocker) -> list[tuple[str, Any]]:
    """Return what was sent to Deedbox."""
    return [
        (str(url), data)
        for method, url, data, _ in aioclient_mock.mock_calls
        if method == "POST"
    ]


async def items(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Return the to-do list."""
    result = await hass.services.async_call(
        "todo",
        "get_items",
        target={"entity_id": TODO},
        blocking=True,
        return_response=True,
    )
    return result[TODO]["items"]


async def update_item(hass: HomeAssistant, **data: Any) -> None:
    """Change a to-do item."""
    await hass.services.async_call(
        "todo", "update_item", data, target={"entity_id": TODO}, blocking=True
    )


async def test_follows_a_new_address(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A release with another address moves households that connected before it."""
    moved = "https://moved.example.com"
    monkeypatch.setattr("custom_components.deedbox.api.BASE_URL", moved)
    aioclient_mock.get(f"{moved}/api/home-assistant/summary", json=SUMMARY)
    aioclient_mock.get(f"{moved}/api/home-assistant/tasks", json={"tasks": TASKS})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.latham_home_overdue_tasks").state == "1"


async def test_two_households(
    hass: HomeAssistant, connected: MockConfigEntry, serve: Serve
) -> None:
    """Each household's device and entities carry its own name."""
    serve(summary={**SUMMARY, "household_id": "other", "household": "Lake cabin"})
    second = MockConfigEntry(
        domain=DOMAIN, unique_id="other", data={CONF_TOKEN: "2|token"}
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()

    for name in ("latham_home", "lake_cabin"):
        assert hass.states.get(f"sensor.{name}_overdue_tasks").state == "1"
        assert hass.states.get(f"todo.{name}_tasks").state == "2"


async def test_a_renamed_household_keeps_its_entity_ids(
    hass: HomeAssistant, connected: MockConfigEntry, serve: Serve
) -> None:
    """Automations survive a rename; only the device's name follows it."""
    serve(summary={**SUMMARY, "household": "Maple Street"})
    assert await hass.config_entries.async_reload(connected.entry_id)
    await hass.async_block_till_done()

    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), connected.entry_id)
    assert device.name == "Maple Street"
    assert hass.states.get("sensor.latham_home_overdue_tasks").state == "1"


async def test_entities(hass: HomeAssistant, connected: MockConfigEntry) -> None:
    """The summary becomes sensors."""
    overdue = hass.states.get("sensor.latham_home_overdue_tasks")
    assert overdue.state == "1"
    assert overdue.attributes["unit_of_measurement"] == "tasks"
    assert hass.states.get("sensor.latham_home_tasks_due_soon").state == "2"

    task = hass.states.get("sensor.latham_home_next_task")
    assert task.state == "Clean gutters"
    assert task.attributes["overdue"] is True
    assert task.attributes["property"] == "Main house"

    tax = hass.states.get("sensor.latham_home_next_property_tax")
    assert tax.state == "2027-02-01"
    assert tax.attributes["amount"] == 2412.5

    usage = hass.states.get(FILTER_SENSOR)
    assert usage.state == "50"
    assert usage.attributes["unit_of_measurement"] == "%"
    assert usage.attributes["used"] == 150


async def test_value_and_basis(hass: HomeAssistant, connected: MockConfigEntry) -> None:
    """Each home has its two amounts, with Deedbox's note on them."""
    value = hass.states.get(VALUE)
    assert value.state == "512500"
    assert value.attributes["unit_of_measurement"] == "USD"
    assert value.attributes["device_class"] == "monetary"
    assert value.attributes["as_of"] == "2026-12-01"
    assert value.attributes["source"] == "RentCast estimate"
    assert value.attributes["attribution"] == "An automated estimate, not an appraisal."

    basis = hass.states.get(BASIS)
    assert basis.state == "423000.5"
    assert (
        basis.attributes["attribution"]
        == "An estimate to bring to a CPA, not tax advice."
    )


async def test_homes_come_and_go(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A renamed home keeps its sensors, a new one gets them, a deleted one loses them."""
    changed = deepcopy(SUMMARY)
    changed["properties"][HOME_ID]["name"] = "Old house"
    changed["properties"]["cabin"] = {
        "name": "Cabin",
        "estimated_value": None,
        "adjusted_basis": {"amount": 90000, "note": None},
    }
    serve(summary=changed)
    await poll(hass, freezer)
    assert (
        hass.states.get(VALUE).attributes["friendly_name"]
        == "Latham home Old house estimated value"
    )
    cabin = hass.states.get("sensor.latham_home_cabin_estimated_value")
    assert cabin.state == STATE_UNKNOWN
    assert hass.states.get("sensor.latham_home_cabin_adjusted_basis").state == "90000"

    del changed["properties"][HOME_ID]
    serve(summary=changed)
    await poll(hass, freezer)
    registry = er.async_get(hass)
    assert registry.async_get(VALUE) is None
    assert registry.async_get(BASIS) is None
    assert hass.states.get("sensor.latham_home_cabin_adjusted_basis") is not None
    assert hass.states.get(FILTER_SENSOR).state == "50"


async def test_a_summary_without_homes_keeps_their_sensors(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Deedbox not sending the section isn't the homes being deleted."""
    serve(summary={k: v for k, v in SUMMARY.items() if k != "properties"})
    await poll(hass, freezer)
    assert hass.states.get(VALUE).state == STATE_UNAVAILABLE

    serve()
    await poll(hass, freezer)
    assert hass.states.get(VALUE).state == "512500"


async def test_nothing_due(
    hass: HomeAssistant, entry: MockConfigEntry, serve: Serve
) -> None:
    """An empty household still sets up. PHP may send an empty map as a list."""
    serve(
        summary={
            **SUMMARY,
            "next_task": None,
            "next_tax_installment": None,
            "usage_tasks": [],
            "properties": [],
        },
        tasks=[],
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.latham_home_next_task").state == STATE_UNKNOWN
    assert (
        hass.states.get("sensor.latham_home_next_property_tax").state == STATE_UNKNOWN
    )
    assert hass.states.get(TODO).state == "0"


async def test_a_very_long_title_fits(
    hass: HomeAssistant, entry: MockConfigEntry, serve: Serve
) -> None:
    """Home Assistant refuses states over 255 characters."""
    serve(
        summary={**SUMMARY, "next_task": {**SUMMARY["next_task"], "title": "x" * 300}}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.latham_home_next_task").state == "x" * 255


async def test_unload(hass: HomeAssistant, connected: MockConfigEntry) -> None:
    """The household can be unloaded."""
    assert await hass.config_entries.async_unload(connected.entry_id)
    assert connected.state is ConfigEntryState.NOT_LOADED


async def test_unreachable_at_start_is_retried(
    hass: HomeAssistant, entry: MockConfigEntry, serve: Serve
) -> None:
    """Deedbox being down doesn't lose the entry."""
    serve(exc=ClientConnectionError())
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_unreachable_later(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Entities go unavailable and come back."""
    serve(status=503)
    await poll(hass, freezer)
    assert hass.states.get(FILTER_SENSOR).state == STATE_UNAVAILABLE

    serve()
    await poll(hass, freezer)
    assert hass.states.get(FILTER_SENSOR).state == "50"


async def test_a_refused_token_asks_for_a_new_one(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A revoked token starts reauthentication."""
    serve(status=401)
    await poll(hass, freezer)
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH


async def test_a_paused_plan_waits(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A 403 comes back after an upgrade, so it doesn't ask for a new token."""
    serve(status=403)
    await poll(hass, freezer)
    assert not hass.config_entries.flow.async_progress()

    serve()
    await poll(hass, freezer)
    assert hass.states.get(FILTER_SENSOR).state == "50"


async def test_usage_tasks_come_and_go(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
) -> None:
    """New tasks get sensors, renamed ones keep theirs, and deleted ones lose them."""
    changed = deepcopy(SUMMARY)
    changed["usage_tasks"][FILTER_ID]["title"] = "Swap filter"
    changed["usage_tasks"]["new"] = {
        "title": "Service mower",
        "percent": None,
        "used": 0,
    }
    serve(summary=changed)
    await poll(hass, freezer)
    assert (
        hass.states.get(FILTER_SENSOR).attributes["friendly_name"]
        == "Latham home Swap filter"
    )
    assert hass.states.get("sensor.latham_home_service_mower").state == STATE_UNKNOWN

    del changed["usage_tasks"][FILTER_ID]
    serve(summary=changed)
    await poll(hass, freezer)
    assert hass.states.get(FILTER_SENSOR) is None
    assert er.async_get(hass).async_get(FILTER_SENSOR) is None
    assert hass.states.get("sensor.latham_home_service_mower") is not None

    # Back again, say after its schedule was switched to usage a second time.
    serve()
    await poll(hass, freezer)
    assert hass.states.get(FILTER_SENSOR).state == "50"


async def test_todo_list(hass: HomeAssistant, connected: MockConfigEntry) -> None:
    """Open tasks are listed, with the home only when there are several."""
    assert hass.states.get(TODO).state == "2"
    assert await items(hass) == [
        {
            "uid": GUTTERS_ID,
            "summary": "Clean gutters",
            "status": "needs_action",
            "due": "2026-12-01",
            "description": "Front and back",
        },
        {
            "uid": FILTER_ID,
            "summary": "Replace HVAC filter",
            "status": "needs_action",
        },
    ]


async def test_todo_list_names_homes(
    hass: HomeAssistant, entry: MockConfigEntry, serve: Serve
) -> None:
    """With two homes, each task says which."""
    serve(tasks=[TASKS[0], {**TASKS[1], "property": "Cabin"}])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert [item["summary"] for item in await items(hass)] == [
        "Clean gutters · Main house",
        "Replace HVAC filter · Cabin",
    ]


async def test_checking_off(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Checking off sends the due date that was shown and drops the item."""
    serve(tasks=[TASKS[1]])
    aioclient_mock.post(f"{API}/tasks/{GUTTERS_ID}/complete", json={})
    await update_item(hass, item=GUTTERS_ID, status="completed")
    await hass.async_block_till_done(wait_background_tasks=True)

    assert posts(aioclient_mock) == [
        (
            f"{API}/tasks/{GUTTERS_ID}/complete",
            {"due_on": "2026-12-01", "completed_by": None},
        )
    ]
    assert hass.states.get(TODO).state == "1"


@pytest.mark.parametrize(("system_generated", "sent"), [(False, "Matt"), (True, None)])
async def test_checking_off_says_who(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    system_generated: bool,
    sent: str | None,
) -> None:
    """A person's name goes along; Home Assistant's internal users have none."""
    user = MockUser(
        name="Matt", is_owner=True, system_generated=system_generated
    ).add_to_hass(hass)
    aioclient_mock.post(f"{API}/tasks/{GUTTERS_ID}/complete", json={})
    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": GUTTERS_ID, "status": "completed"},
        target={"entity_id": TODO},
        blocking=True,
        context=Context(user_id=user.id),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert posts(aioclient_mock)[0][1]["completed_by"] == sent


@pytest.mark.parametrize("status", [404, 409])
async def test_checking_off_something_already_done(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    aioclient_mock: AiohttpClientMocker,
    status: int,
) -> None:
    """A task done elsewhere isn't done twice, and the list catches up."""
    serve(tasks=[])
    aioclient_mock.post(f"{API}/tasks/{GUTTERS_ID}/complete", status=status)
    with pytest.raises(HomeAssistantError) as err:
        await update_item(hass, item=GUTTERS_ID, status="completed")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert err.value.translation_key == "task_changed"
    assert hass.states.get(TODO).state == "0"


async def test_renaming_is_refused(
    hass: HomeAssistant, connected: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Tasks are edited in Deedbox."""
    with pytest.raises(ServiceValidationError) as err:
        await update_item(hass, item=GUTTERS_ID, rename="Something else")
    assert err.value.translation_key == "edit_in_deedbox"
    assert not posts(aioclient_mock)


async def test_recording_usage(
    hass: HomeAssistant, connected: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """A reading goes to the sensor's task; zero sends nothing."""
    aioclient_mock.post(f"{API}/usage", json={})
    for amount in (0, "6.5"):
        await hass.services.async_call(
            DOMAIN,
            "record_usage",
            {"entity_id": FILTER_SENSOR, "amount": amount},
            blocking=True,
        )
    assert posts(aioclient_mock) == [
        (f"{API}/usage", {"task_id": FILTER_ID, "amount": 6.5})
    ]


async def test_recording_usage_on_another_sensor(
    hass: HomeAssistant, connected: MockConfigEntry
) -> None:
    """The other sensors don't take readings."""
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "record_usage",
            {"entity_id": "sensor.latham_home_next_task", "amount": 1},
            blocking=True,
        )


async def test_recording_usage_after_a_failed_poll(
    hass: HomeAssistant,
    connected: MockConfigEntry,
    serve: Serve,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """A reading is sent though the sensor is unavailable, not silently dropped."""
    serve(status=503)
    await poll(hass, freezer)
    assert hass.states.get(FILTER_SENSOR).state == STATE_UNAVAILABLE

    aioclient_mock.post(f"{API}/usage", json={})
    await hass.services.async_call(
        DOMAIN,
        "record_usage",
        {"entity_id": FILTER_SENSOR, "amount": 6.5},
        blocking=True,
    )
    assert posts(aioclient_mock) == [
        (f"{API}/usage", {"task_id": FILTER_ID, "amount": 6.5})
    ]


async def test_recording_usage_while_unloaded(
    hass: HomeAssistant, connected: MockConfigEntry
) -> None:
    """A household that isn't connected says so."""
    assert await hass.config_entries.async_unload(connected.entry_id)
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "record_usage",
            {"entity_id": FILTER_SENSOR, "amount": 1},
            blocking=True,
        )
    assert err.value.translation_key == "cannot_connect"


async def test_recording_usage_needs_permission(
    hass: HomeAssistant, connected: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Someone who can't control the sensor can't send readings to it."""
    user = MockUser().add_to_hass(hass)
    user.mock_policy({"entities": {"entity_ids": {FILTER_SENSOR: {"read": True}}}})
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "record_usage",
            {"entity_id": FILTER_SENSOR, "amount": 1},
            blocking=True,
            context=Context(user_id=user.id),
        )
    assert not posts(aioclient_mock)


async def test_an_action_with_a_refused_token(
    hass: HomeAssistant, connected: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The error is shown and reauthentication starts."""
    aioclient_mock.post(f"{API}/usage", status=401)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "record_usage",
            {"entity_id": FILTER_SENSOR, "amount": 1},
            blocking=True,
        )
    await hass.async_block_till_done()
    assert hass.config_entries.flow.async_progress()
