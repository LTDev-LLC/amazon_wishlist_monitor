"""Amazon Wishlist Monitor integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry  # type: ignore
from homeassistant.const import Platform  # type: ignore
from homeassistant.core import HomeAssistant, ServiceCall  # type: ignore
from homeassistant.helpers import config_validation as cv  # type: ignore
from homeassistant.helpers.typing import ConfigType  # type: ignore
import voluptuous as vol  # type: ignore

from .const import DOMAIN, PLATFORMS, SERVICE_CHECK_NOW, SERVICE_TEST_ACTIONS
from .coordinator import AmazonWishlistCoordinator

type AmazonWishlistConfigEntry = ConfigEntry[AmazonWishlistCoordinator] # type: ignore


# Register the refresh service once so both the button entity and service path share the same coordinator behavior
async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Amazon Wishlist Monitor component."""

    # Refresh either one entry or every configured wishlist when no entry_id is supplied
    async def _handle_check_now(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        entries = hass.config_entries.async_entries(DOMAIN)
        for entry in entries:
            if entry_id and entry.entry_id != entry_id:
                continue
            coordinator: AmazonWishlistCoordinator = entry.runtime_data
            await coordinator.async_debug("manual refresh requested from service")
            await coordinator.async_refresh()

    # Run the configured alert and light actions without changing the stored wishlist snapshot
    async def _handle_test_actions(call: ServiceCall) -> None:
        entry_id = call.data.get("entry_id")
        entries = hass.config_entries.async_entries(DOMAIN)
        for entry in entries:
            if entry_id and entry.entry_id != entry_id:
                continue
            coordinator: AmazonWishlistCoordinator = entry.runtime_data
            await coordinator.async_debug("test actions requested from service")
            await coordinator.async_test_actions()

    hass.services.async_register(
        DOMAIN,
        SERVICE_CHECK_NOW,
        _handle_check_now,
        schema=vol.Schema({vol.Optional("entry_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_TEST_ACTIONS,
        _handle_test_actions,
        schema=vol.Schema({vol.Optional("entry_id"): cv.string}),
    )
    return True


# Build the coordinator first so platforms start with an initial snapshot instead of empty state
async def async_setup_entry(
    hass: HomeAssistant, entry: AmazonWishlistConfigEntry
) -> bool:
    """Set up Amazon Wishlist Monitor from a config entry."""
    coordinator = AmazonWishlistCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


# Clear runtime data on unload so stale coordinators cannot be reused accidentally
async def async_unload_entry(
    hass: HomeAssistant, entry: AmazonWishlistConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entry.runtime_data = None
    return unload_ok
