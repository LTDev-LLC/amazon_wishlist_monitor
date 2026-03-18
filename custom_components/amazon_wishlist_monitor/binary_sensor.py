"""Binary sensor platform for Amazon Wishlist Monitor."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity  # type: ignore
from homeassistant.config_entries import ConfigEntry  # type: ignore
from homeassistant.core import HomeAssistant  # type: ignore
from homeassistant.helpers.entity_platform import AddEntitiesCallback  # type: ignore
from homeassistant.helpers.update_coordinator import CoordinatorEntity  # type: ignore

from .const import (
    ATTR_CHANGE_SUMMARY,
    ATTR_ITEMS,
    ATTR_ITEMS_COUNT,
    ATTR_LAST_CHECKED,
    ATTR_LAST_CHANGE,
    ATTR_WISHLIST_NAME,
)
from .coordinator import AmazonWishlistCoordinator


# Expose the diff state as a binary sensor because Home Assistant already knows how to render change-style entities this way
async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the binary sensor from a config entry."""
    coordinator: AmazonWishlistCoordinator = entry.runtime_data
    async_add_entities([AmazonWishlistChangedBinarySensor(coordinator, entry)])


class AmazonWishlistChangedBinarySensor(
    CoordinatorEntity[AmazonWishlistCoordinator], BinarySensorEntity
):
    """Represent whether the wishlist was seen to change."""

    _attr_has_entity_name = True
    _attr_name = "Changes detected"

    def __init__(
        self, coordinator: AmazonWishlistCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_changes"

    # Keep the entity on while the last detected change remains the newest known diff
    @property
    def is_on(self) -> bool:
        """Return true when the last poll detected a change."""
        data = self.coordinator.data or {}
        return bool(data.get(ATTR_CHANGE_SUMMARY))

    @property
    def available(self) -> bool:
        """Keep the entity available when cached data exists."""
        return self.coordinator.last_update_success or self.coordinator.data is not None

    # Surface enough detail in attributes for dashboards and automations without adding more entities
    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Return wishlist attributes."""
        data = self.coordinator.data or {}
        return {
            ATTR_WISHLIST_NAME: data.get(ATTR_WISHLIST_NAME),
            ATTR_ITEMS_COUNT: data.get(ATTR_ITEMS_COUNT),
            ATTR_CHANGE_SUMMARY: data.get(ATTR_CHANGE_SUMMARY),
            ATTR_LAST_CHANGE: data.get(ATTR_LAST_CHANGE),
            ATTR_LAST_CHECKED: data.get(ATTR_LAST_CHECKED),
            ATTR_ITEMS: data.get(ATTR_ITEMS),
        }
