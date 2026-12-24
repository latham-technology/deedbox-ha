"""The household's tasks as a to-do list."""

from datetime import date
from typing import override

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import DeedboxConfigEntry, DeedboxCoordinator
from .entity import DeedboxEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeedboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the list."""
    async_add_entities([DeedboxTodoList(entry.runtime_data)])


class DeedboxTodoList(DeedboxEntity, TodoListEntity):
    """Tasks that are overdue, due within 30 days, or used up."""

    _attr_translation_key = "tasks"
    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(self, coordinator: DeedboxCoordinator) -> None:
        """Set up the list."""
        super().__init__(coordinator, "tasks")

    @property
    @override
    def todo_items(self) -> list[TodoItem]:
        """Return the open tasks."""
        tasks = self.coordinator.data.tasks
        several = len({task.get("property") for task in tasks}) > 1

        return [
            TodoItem(
                uid=task["id"],
                summary=(
                    f"{task['title']} · {task['property']}"
                    if several
                    else task["title"]
                ),
                status=TodoItemStatus.NEEDS_ACTION,
                due=date.fromisoformat(task["due_on"]) if task.get("due_on") else None,
                description=task.get("description"),
            )
            for task in tasks
        ]

    @override
    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Mark a task done. Anything else is edited in Deedbox."""
        task = next(
            (task for task in self.coordinator.data.tasks if task["id"] == item.uid),
            None,
        )
        if task is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="task_changed"
            )
        if item.status != TodoItemStatus.COMPLETED:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="edit_in_deedbox"
            )
        await self.coordinator.async_complete_task(
            task["id"], task.get("due_on"), await self._async_user_name()
        )

    async def _async_user_name(self) -> str | None:
        """Return the name of whoever made this call. Automations have no user."""
        if self._context is None or self._context.user_id is None:
            return None
        user = await self.hass.auth.async_get_user(self._context.user_id)
        return user.name if user and not user.system_generated else None
