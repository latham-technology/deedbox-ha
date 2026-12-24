"""What every Deedbox entity shares."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BASE_URL, DOMAIN
from .coordinator import DeedboxCoordinator


class DeedboxEntity(CoordinatorEntity[DeedboxCoordinator]):
    """An entity on a household's Deedbox device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DeedboxCoordinator, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        household_id = coordinator.config_entry.unique_id
        assert household_id is not None
        self._attr_unique_id = f"{household_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, household_id)},
            # Entities are named after the device, so this keeps two households apart.
            name=coordinator.data.household or "Deedbox",
            manufacturer="Deedbox",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=BASE_URL,
        )
