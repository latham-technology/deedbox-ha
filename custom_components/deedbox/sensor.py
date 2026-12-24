"""Sensors for what's due, and how far along each usage-based task is."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import MAX_LENGTH_STATE_STATE, PERCENTAGE, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import DOMAIN
from .coordinator import DeedboxConfigEntry, DeedboxCoordinator
from .entity import DeedboxEntity

PARALLEL_UPDATES = 1

USAGE_KEY = "usage_"


@dataclass(frozen=True, kw_only=True)
class DeedboxSensorDescription(SensorEntityDescription):
    """How to read a sensor out of the summary."""

    value: Callable[[dict[str, Any]], StateType | date]
    # The summary section its attributes come from, and which of its fields.
    section: str | None = None
    attributes: tuple[str, ...] = ()


def _next_task(summary: dict[str, Any]) -> str | None:
    task = summary.get("next_task")
    return task["title"][:MAX_LENGTH_STATE_STATE] if task else None


def _next_tax(summary: dict[str, Any]) -> date | None:
    installment = summary.get("next_tax_installment")
    return date.fromisoformat(installment["due_on"]) if installment else None


SENSORS = (
    DeedboxSensorDescription(
        key="overdue_tasks",
        translation_key="overdue_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda summary: summary.get("overdue_tasks"),
    ),
    DeedboxSensorDescription(
        key="tasks_due_soon",
        translation_key="tasks_due_soon",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda summary: summary.get("due_within_14_days"),
    ),
    DeedboxSensorDescription(
        key="next_task",
        translation_key="next_task",
        value=_next_task,
        section="next_task",
        attributes=("due_on", "overdue", "property"),
    ),
    DeedboxSensorDescription(
        key="next_property_tax",
        translation_key="next_property_tax",
        device_class=SensorDeviceClass.DATE,
        value=_next_tax,
        section="next_tax_installment",
        attributes=("label", "amount", "delinquent_after"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeedboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the fixed sensors, and one per usage-based task as they come and go."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    prefix = f"{entry.unique_id}_{USAGE_KEY}"
    known: set[str] = set()

    async_add_entities(
        DeedboxSensor(coordinator, description) for description in SENSORS
    )

    @callback
    def sync_usage_tasks() -> None:
        current = set(coordinator.data.summary.get("usage_tasks") or {})
        if new := current - known:
            async_add_entities(
                DeedboxUsageSensor(coordinator, task_id) for task_id in sorted(new)
            )
        known.clear()
        known.update(current)

        # Deleted in Deedbox, perhaps while Home Assistant was off.
        for registered in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                registered.domain == Platform.SENSOR
                and registered.unique_id.startswith(prefix)
                and registered.unique_id.removeprefix(prefix) not in current
            ):
                registry.async_remove(registered.entity_id)

    sync_usage_tasks()
    entry.async_on_unload(coordinator.async_add_listener(sync_usage_tasks))


class DeedboxSensor(DeedboxEntity, SensorEntity):
    """One figure from the summary."""

    entity_description: DeedboxSensorDescription

    def __init__(
        self, coordinator: DeedboxCoordinator, description: DeedboxSensorDescription
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def native_value(self) -> StateType | date:
        """Return the figure."""
        return self.entity_description.value(self.coordinator.data.summary)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the details behind it."""
        if self.entity_description.section is None:
            return None
        section = self.coordinator.data.summary.get(self.entity_description.section)
        if not section:
            return None
        return {key: section.get(key) for key in self.entity_description.attributes}

    async def async_record_usage(self, amount: float) -> None:
        """Refuse a reading: only a usage-based task's sensor takes one."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_usage_sensor"
        )


class DeedboxUsageSensor(DeedboxEntity, SensorEntity):
    """How much of a usage-based task's interval is used up."""

    _attr_translation_key = "usage"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: DeedboxCoordinator, task_id: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, f"{USAGE_KEY}{task_id}")
        self._task_id = task_id
        self._attr_name = self._task["title"]

    @property
    def _task(self) -> dict[str, Any]:
        return (self.coordinator.data.summary.get("usage_tasks") or {}).get(
            self._task_id, {}
        )

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        if self._task:
            self._attr_name = self._task["title"]
        super()._handle_coordinator_update()

    @property
    @override
    def available(self) -> bool:
        """Return whether the task still exists."""
        return super().available and bool(self._task)

    @property
    @override
    def native_value(self) -> int | None:
        """Return the percentage used."""
        return self._task.get("percent")

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reading behind the percentage."""
        return {
            key: self._task.get(key)
            for key in ("used", "interval", "unit", "due", "property")
        }

    async def async_record_usage(self, amount: float) -> None:
        """Send usage since the last reading. Nothing to add is fine, and sends nothing."""
        if amount > 0:
            await self.coordinator.async_record_usage(self._task_id, amount)
