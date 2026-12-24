"""Fixtures: a fake Deedbox and a connected household."""

from collections.abc import Callable
from copy import deepcopy
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.deedbox.const import BASE_URL, DOMAIN
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant

API = f"{BASE_URL}/api/home-assistant"
HOUSEHOLD_ID = "01k9zq2b7x000000000000000h"
FILTER_ID = "01k9zq2b7x000000000000000f"
GUTTERS_ID = "01k9zq2b7x000000000000000g"
HOME_ID = "01k9zq2b7x000000000000000p"

SUMMARY: dict[str, Any] = {
    "household_id": HOUSEHOLD_ID,
    "household": "Latham home",
    "overdue_tasks": 1,
    "due_within_14_days": 2,
    "next_task": {
        "id": GUTTERS_ID,
        "title": "Clean gutters",
        "due_on": "2026-12-01",
        "overdue": True,
        "property": "Main house",
    },
    "usage_tasks": {
        FILTER_ID: {
            "title": "Replace HVAC filter",
            "property": "Main house",
            "used": 150,
            "interval": 300,
            "unit": "hours",
            "percent": 50,
            "due": False,
        }
    },
    "next_tax_installment": {
        "label": "Second installment",
        "due_on": "2027-02-01",
        "delinquent_after": "2027-04-10",
        "amount": 2412.5,
    },
    "properties": {
        HOME_ID: {
            "name": "Main house",
            "estimated_value": {
                "amount": 512500,
                "as_of": "2026-12-01",
                "source": "RentCast estimate",
                "note": "An automated estimate, not an appraisal.",
            },
            "adjusted_basis": {
                "amount": 423000.5,
                "note": "An estimate to bring to a CPA, not tax advice.",
            },
        }
    },
}
TASKS: list[dict[str, Any]] = [
    {
        "id": GUTTERS_ID,
        "title": "Clean gutters",
        "description": "Front and back",
        "due_on": "2026-12-01",
        "property": "Main house",
    },
    {
        "id": FILTER_ID,
        "title": "Replace HVAC filter",
        "description": None,
        "due_on": None,
        "property": "Main house",
    },
]


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from this repository."""


type Serve = Callable[..., None]


@pytest.fixture
def serve(aioclient_mock: AiohttpClientMocker) -> Serve:
    """Replace what the fake Deedbox answers. Defaults to a healthy household."""

    def _serve(
        summary: dict[str, Any] | None = None,
        tasks: list[dict[str, Any]] | None = None,
        **failure: Any,
    ) -> None:
        aioclient_mock.clear_requests()
        if failure:
            aioclient_mock.get(f"{API}/summary", **failure)
            return
        aioclient_mock.get(
            f"{API}/summary", json=deepcopy(SUMMARY if summary is None else summary)
        )
        aioclient_mock.get(
            f"{API}/tasks", json={"tasks": deepcopy(TASKS if tasks is None else tasks)}
        )

    _serve()
    return _serve


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a household that was connected earlier."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Latham home",
        unique_id=HOUSEHOLD_ID,
        data={CONF_TOKEN: "1|token"},
    )
    config_entry.add_to_hass(hass)
    return config_entry


@pytest.fixture
async def connected(
    hass: HomeAssistant, entry: MockConfigEntry, serve: Serve
) -> MockConfigEntry:
    """Set that household up."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
