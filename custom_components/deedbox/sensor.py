"""Sensors for what's due, each usage-based task, and each home's value and basis."""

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
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import BASIS_KEY, CURRENCY, USAGE_KEY, VALUE_KEY
from .coordinator import DeedboxConfigEntry, DeedboxCoordinator
from .entity import DeedboxEntity

PARALLEL_UPDATES = 1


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
    """Add the fixed sensors, and those for each usage-based task and home."""
    coordinator = entry.runtime_data

    async_add_entities(
        DeedboxSensor(coordinator, description) for description in SENSORS
    )
    for section, key, sensor in (
        ("usage_tasks", USAGE_KEY, DeedboxUsageSensor),
        ("properties", VALUE_KEY, DeedboxValueSensor),
        ("properties", BASIS_KEY, DeedboxBasisSensor),
    ):
        _keep_in_step(hass, entry, async_add_entities, section, key, sensor)


def _keep_in_step(
    hass: HomeAssistant,
    entry: DeedboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    section: str,
    key: str,
    sensor: Callable[[DeedboxCoordinator, str], SensorEntity],
) -> None:
    """Give each record in a section of the summary a sensor, as records come and go."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    prefix = f"{entry.unique_id}_{key}"
    known: set[str] = set()

    @callback
    def sync() -> None:
        records = coordinator.data.summary.get(section)
        # Not sent at all is no sign that the records are gone.
        if records is None:
            return
        current = set(records)
        if new := current - known:
            async_add_entities(
                sensor(coordinator, record_id) for record_id in sorted(new)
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

    sync()
    entry.async_on_unload(coordinator.async_add_listener(sync))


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


class DeedboxHomeSensor(DeedboxEntity, SensorEntity):
    """One of a home's amounts."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY
    # The only class Home Assistant allows for money. It keeps long-term history.
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 0
    # Which of the home's figures this is.
    _figure_key: str

    def __init__(self, coordinator: DeedboxCoordinator, key: str, home_id: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, f"{key}{home_id}")
        self._home_id = home_id
        self._attr_translation_placeholders = {"home": self._home["name"]}

    @property
    def _home(self) -> dict[str, Any]:
        return (self.coordinator.data.summary.get("properties") or {}).get(
            self._home_id, {}
        )

    @property
    def _figure(self) -> dict[str, Any]:
        return self._home.get(self._figure_key) or {}

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        if self._home:
            self._attr_translation_placeholders = {"home": self._home["name"]}
            # Home Assistant caches the name, and new placeholders alone don't clear it.
            self.__dict__.pop("name", None)
        super()._handle_coordinator_update()

    @property
    @override
    def available(self) -> bool:
        """Return whether the home is still there."""
        return super().available and bool(self._home)

    @property
    @override
    def native_value(self) -> float | None:
        """Return the amount."""
        return self._figure.get("amount")

    @property
    @override
    def attribution(self) -> str | None:
        """Return Deedbox's note on the figure, such as that it isn't an appraisal."""
        return self._figure.get("note")


class DeedboxValueSensor(DeedboxHomeSensor):
    """What a home is worth, by the latest estimate or appraisal."""

    _attr_translation_key = "estimated_value"
    _figure_key = "estimated_value"

    def __init__(self, coordinator: DeedboxCoordinator, home_id: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, VALUE_KEY, home_id)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return where the value comes from."""
        return {key: self._figure.get(key) for key in ("as_of", "source")}


class DeedboxBasisSensor(DeedboxHomeSensor):
    """A home's adjusted cost basis."""

    _attr_translation_key = "adjusted_basis"
    _figure_key = "adjusted_basis"

    def __init__(self, coordinator: DeedboxCoordinator, home_id: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, BASIS_KEY, home_id)
