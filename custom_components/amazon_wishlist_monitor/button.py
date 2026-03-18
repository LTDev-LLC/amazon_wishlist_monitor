"""Button platform for Amazon Wishlist Monitor."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity  # type: ignore
from homeassistant.config_entries import ConfigEntry # type: ignore
from homeassistant.core import HomeAssistant # type: ignore
from homeassistant.helpers.entity_platform import AddEntitiesCallback  # type: ignore
from homeassistant.helpers.update_coordinator import CoordinatorEntity  # type: ignore

from .coordinator import AmazonWishlistCoordinator


# Provide a native UI button so manual checks do not require calling the service by hand
async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the button entity."""
    coordinator: AmazonWishlistCoordinator = entry.runtime_data
    async_add_entities(
        [
            AmazonWishlistCheckNowButton(coordinator, entry),
            AmazonWishlistTestActionsButton(coordinator, entry),
        ]
    )


class AmazonWishlistCheckNowButton(
    CoordinatorEntity[AmazonWishlistCoordinator], ButtonEntity
):
    """Manual refresh button."""

    _attr_has_entity_name = True
    _attr_name = "Check now"

    def __init__(
        self, coordinator: AmazonWishlistCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_check_now"

    @property
    def available(self) -> bool:
        """Keep the button available when cached data exists."""
        return self.coordinator.last_update_success or self.coordinator.data is not None

    # Reuse the coordinator refresh path so manual checks behave exactly like scheduled polling
    async def async_press(self) -> None:
        """Refresh the wishlist immediately."""
        await self.coordinator.async_debug("manual refresh requested from button")
        await self.coordinator.async_refresh()


class AmazonWishlistTestActionsButton(
    CoordinatorEntity[AmazonWishlistCoordinator], ButtonEntity
):
    """Manual test-actions button."""

    _attr_has_entity_name = True
    _attr_name = "Test actions"

    def __init__(
        self, coordinator: AmazonWishlistCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_test_actions"

    @property
    def available(self) -> bool:
        """Keep the button available when cached data exists."""
        return self.coordinator.last_update_success or self.coordinator.data is not None

    # Reuse the coordinator test path so UI and service-based test actions stay aligned
    async def async_press(self) -> None:
        """Run the configured test actions immediately."""
        await self.coordinator.async_debug("test actions requested from button")
        await self.coordinator.async_test_actions()
