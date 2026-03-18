"""Coordinator for Amazon wishlist polling and actions."""

from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import asdict
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry  # type: ignore
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN  # type: ignore
from homeassistant.core import HomeAssistant  # type: ignore
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError  # type: ignore
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er  # type: ignore
from homeassistant.helpers.aiohttp_client import async_get_clientsession  # type: ignore
from homeassistant.helpers.storage import Store  # type: ignore
from homeassistant.helpers.template import Template  # type: ignore
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed  # type: ignore
from homeassistant.util import dt as dt_util  # type: ignore

from .amazon import AmazonAuthConfig, AmazonWishlistAuthError, AmazonWishlistError, WishlistItem, WishlistSnapshot, fetch_wishlist
from .const import (
    ATTR_CHANGE_SUMMARY,
    ATTR_ITEMS,
    ATTR_ITEMS_COUNT,
    ATTR_LAST_CHECKED,
    ATTR_LAST_CHANGE,
    ATTR_WISHLIST_NAME,
    CONF_ALERT_ON_REMOVALS,
    CONF_ALERT_TITLE,
    CONF_AMAZON_EMAIL,
    CONF_AMAZON_OTP,
    CONF_AMAZON_PASSWORD,
    CONF_DEBUG_LOGGING,
    CONF_LIGHT_ENTITIES,
    CONF_LIGHT_FLASH_BRIGHTNESS,
    CONF_LIGHT_FLASH_COLOR,
    CONF_LIGHT_FLASH_COUNT,
    CONF_LIGHT_FLASH_DURATION,
    CONF_LIGHT_TARGET,
    CONF_MESSAGE_TEMPLATE,
    CONF_NOTIFY_SERVICE,
    CONF_SCAN_INTERVAL,
    CONF_TRIGGER_LIGHTS_ON_CHANGE,
    CONF_USER_AGENT,
    CONF_WISHLIST_URL,
    DEFAULT_ALERT_TITLE,
    DEFAULT_LIGHT_FLASH_BRIGHTNESS,
    DEFAULT_LIGHT_FLASH_COLOR,
    DEFAULT_LIGHT_FLASH_COUNT,
    DEFAULT_LIGHT_FLASH_DURATION,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# Freeze each light's pre-flash values so restore always uses the original target state


@dataclasses.dataclass(slots=True)
class LightSnapshot:
    entity_id: str
    state: str
    attributes: dict[str, Any]


RESTORE_BASE_ATTRS = ("brightness", "effect")
RESTORE_COLOR_ATTRS = (
    "rgbww_color",
    "rgbw_color",
    "rgb_color",
    "hs_color",
    "xy_color",
    "color_temp_kelvin",
    "color_temp",
    "white",
)
LIGHT_RESTORE_RETRIES = 5
LIGHT_RESTORE_RETRY_DELAY = 0.5
SNAPSHOT_STORE_VERSION = 1


class AmazonWishlistCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll Amazon and trigger Home Assistant actions on wishlist changes."""

    config_entry: ConfigEntry

    # Keep the previous snapshot and last change payload so the entity can expose stable state between polls
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.config_entry = entry
        self._previous_snapshot: WishlistSnapshot | None = None
        self._snapshot_store = Store[dict[str, Any]](
            hass, SNAPSHOT_STORE_VERSION, f"{DOMAIN}.{entry.entry_id}.snapshot"
        )
        self._snapshot_loaded = False
        self._last_change_summary: str | None = None
        self._last_change_items: list[dict[str, Any]] = []
        super().__init__(
            hass,
            _LOGGER,
            name=entry.title,
            update_interval=timedelta(minutes=self._value(CONF_SCAN_INTERVAL)),
        )

    # Refresh the full wishlist snapshot and keep the last detected change until a newer one replaces it
    async def _async_update_data(self) -> dict[str, Any]:
        await self._async_load_snapshot()
        await self.async_debug("starting wishlist refresh")
        try:
            snapshot = await fetch_wishlist(
                session=async_get_clientsession(self.hass),
                wishlist_url=self._value(CONF_WISHLIST_URL),
                auth=self._auth_config(),
                user_agent=self._value(CONF_USER_AGENT),
            )
            await self.async_debug("fetched wishlist '%s' with %s items", snapshot.name, len(snapshot.items))
        except AmazonWishlistAuthError as err:
            await self.async_debug("authentication failed during refresh: %s", err)
            raise ConfigEntryAuthFailed(str(err)) from err
        except AmazonWishlistError as err:
            await self.async_debug("wishlist refresh failed: %s", err)
            raise UpdateFailed(str(err)) from err
        except Exception as err:
            await self.async_debug("unexpected refresh failure: %s", err)
            raise UpdateFailed(
                f"Unexpected error while fetching wishlist: {err}") from err

        # Skip diffing on the first successful fetch so startup creates a baseline instead of firing alerts
        if self._previous_snapshot is not None:
            await self._handle_snapshot_diff(snapshot)
        else:
            await self.async_debug("stored initial baseline with %s items", len(snapshot.items))

        self._previous_snapshot = snapshot
        await self._async_save_snapshot(snapshot)
        return {
            ATTR_WISHLIST_NAME: snapshot.name,
            ATTR_ITEMS_COUNT: len(snapshot.items),
            ATTR_ITEMS: [asdict(item) for item in snapshot.items],
            ATTR_CHANGE_SUMMARY: self._last_change_summary,
            ATTR_LAST_CHANGE: self._last_change_items,
            ATTR_LAST_CHECKED: dt_util.utcnow().isoformat(),
        }

    # Compare the new snapshot against the last complete one so only real additions and removals trigger actions
    async def _handle_snapshot_diff(self, snapshot: WishlistSnapshot) -> None:
        previous_by_id = {
            item.item_id: item for item in self._previous_snapshot.items}
        current_by_id = {item.item_id: item for item in snapshot.items}

        added = [item for item_id, item in current_by_id.items() if item_id not in previous_by_id]
        removed = [item for item_id, item in previous_by_id.items() if item_id not in current_by_id]
        reported_removed = removed if self._value(CONF_ALERT_ON_REMOVALS) else []

        # Exit quietly when the wishlist contents are unchanged
        if not added and not reported_removed:
            await self.async_debug("no wishlist change detected")
            return

        summary_parts: list[str] = []
        if added:
            summary_parts.append(f"added: {', '.join(item.title for item in added[:5])}")
        if reported_removed:
            summary_parts.append(f"removed: {', '.join(item.title for item in reported_removed[:5])}")

        self._last_change_summary = " | ".join(summary_parts)
        self._last_change_items = [asdict(item) for item in [*added, *reported_removed]]
        await self.async_debug(
            "detected wishlist change added=%s removed=%s reported_removed=%s summary=%s",
            len(added),
            len(removed),
            len(reported_removed),
            self._last_change_summary,
        )
        await self._fire_change_actions(snapshot.name, len(snapshot.items))

    # Centralize every side effect behind the diff result so manual checks and polling behave the same way
    async def _fire_change_actions(self, wishlist_name: str, items_count: int) -> None:
        payload = {
            "wishlist_name": wishlist_name,
            "change_summary": self._last_change_summary or "Wishlist changed",
            "items_count": items_count,
            "items": self._last_change_items,
        }

        await self.async_debug("firing change actions for '%s'", wishlist_name)
        self.hass.bus.async_fire(f"{DOMAIN}_changed", payload)
        await self._send_notification(payload)

        # Flash lights only when the feature is enabled on this wishlist
        if self._value(CONF_TRIGGER_LIGHTS_ON_CHANGE):
            await self._flash_lights()

    # Render the configured notification message and keep the service call format consistent across wishlists
    async def _send_notification(self, payload: dict[str, Any]) -> None:
        notify_service = self._value(CONF_NOTIFY_SERVICE)
        if "." not in notify_service:
            _LOGGER.warning(
                "Notification service %s is invalid; expected domain.service", notify_service)
            return

        try:
            message = Template(self._value(CONF_MESSAGE_TEMPLATE), self.hass).async_render(
                payload, parse_result=False
            )
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Failed to render Amazon wishlist message template: %s", err)
            message = payload["change_summary"]

        domain, service = notify_service.split(".", 1)
        await self.async_debug("sending notification via %s", notify_service)
        await self.hass.services.async_call(
            domain,
            service,
            {
                "title": self._value(CONF_ALERT_TITLE) or payload["wishlist_name"] or DEFAULT_ALERT_TITLE,
                "message": message,
                "data": {"url": self._value(CONF_WISHLIST_URL)},
            },
            blocking=True,
        )

    # Reuse the alert and light action path without mutating the stored snapshot or waiting for a real diff
    async def async_test_actions(self) -> None:
        snapshot = self._previous_snapshot
        wishlist_name = snapshot.name if snapshot is not None else self.config_entry.title
        items_count = len(snapshot.items) if snapshot is not None else 0
        self._last_change_summary = "Test actions triggered manually"
        self._last_change_items = []
        await self._fire_change_actions(wishlist_name, items_count)

    # Snapshot each light before flashing so the routine can always restore the original state afterward
    async def _flash_lights(self) -> None:
        snapshot = self._light_entity_snapshots()
        if not snapshot:
            await self.async_debug("skipping light flash because no target lights resolved")
            return

        entity_ids = [light.entity_id for light in snapshot]
        await self.async_debug("flashing %s lights: %s", len(entity_ids), ", ".join(entity_ids))

        flash_data: dict[str, Any] = {
            "brightness": int(self._value(CONF_LIGHT_FLASH_BRIGHTNESS) or DEFAULT_LIGHT_FLASH_BRIGHTNESS),
        }
        flash_color = self._normalize_flash_color(
            self._value(CONF_LIGHT_FLASH_COLOR) or DEFAULT_LIGHT_FLASH_COLOR
        )
        if flash_color is not None:
            flash_data["rgb_color"] = flash_color

        flash_count = max(
            1, int(self._value(CONF_LIGHT_FLASH_COUNT) or DEFAULT_LIGHT_FLASH_COUNT))
        flash_duration = float(self._value(
            CONF_LIGHT_FLASH_DURATION) or DEFAULT_LIGHT_FLASH_DURATION)

        try:
            for _ in range(flash_count):
                await self._flash_turn_on(entity_ids, flash_data)
                await asyncio.sleep(flash_duration)
                await self._call_light_service(entity_ids, "turn_off")
                await asyncio.sleep(flash_duration)
        finally:
            # Restore every tracked light even when part of the flash sequence fails
            await self.async_debug("restoring %s lights after flash", len(snapshot))
            await self._restore_lights(snapshot)

    # Retry without color when a light platform rejects rgb_color but still supports a basic flash
    async def _flash_turn_on(self, entity_ids: list[str], flash_data: dict[str, Any]) -> None:
        try:
            await self._call_light_service(entity_ids, "turn_on", flash_data)
        except HomeAssistantError:
            await self.async_debug("light platform rejected rgb flash color so retrying without color")
            fallback = dict(flash_data)
            fallback.pop("rgb_color", None)
            await self._call_light_service(entity_ids, "turn_on", fallback)

    # Restore each light independently so one platform-specific schema failure does not abort the whole sequence
    async def _restore_lights(self, snapshot: list[LightSnapshot]) -> None:
        for light in snapshot:
            await self._restore_light(light)

    # Read values from options first so edits apply without rebuilding the entry payload shape everywhere
    def _value(self, key: str) -> Any:
        return self.config_entry.options.get(key, self.config_entry.data.get(key))

    # Load the last saved baseline once so restart-safe diffing shares the same snapshot for button and timer refreshes
    async def _async_load_snapshot(self) -> None:
        if self._snapshot_loaded:
            return

        self._snapshot_loaded = True
        stored = await self._snapshot_store.async_load()
        if not stored:
            return

        try:
            self._previous_snapshot = WishlistSnapshot(
                name=stored["name"],
                items=[
                    WishlistItem(item_id=item["item_id"], title=item["title"])
                    for item in stored.get("items", [])
                    if isinstance(item, dict) and item.get("item_id") and item.get("title")
                ],
            )
            await self.async_debug(
                "loaded persisted baseline with %s items", len(self._previous_snapshot.items)
            )
        except (KeyError, TypeError, ValueError) as err:
            self._previous_snapshot = None
            await self.async_debug("failed to load persisted baseline: %s", err)

    # Persist the normalized snapshot so restarts do not force a new baseline
    async def _async_save_snapshot(self, snapshot: WishlistSnapshot) -> None:
        await self._snapshot_store.async_save(
            {
                "name": snapshot.name,
                "items": [asdict(item) for item in snapshot.items],
                "saved_at": dt_util.utcnow().isoformat(),
            }
        )

    # Write debug traces to the Home Assistant log only when this entry enables them
    def _debug(self, message: str, *args: Any) -> None:
        if self._value(CONF_DEBUG_LOGGING):
            _LOGGER.warning(
                "Amazon Wishlist Monitor debug [%s] " + message, self.config_entry.title, *args)

    # Keep one async helper so the rest of the coordinator can await debug hooks without branching
    async def async_debug(self, message: str, *args: Any) -> None:
        self._debug(message, *args)

    # Build the Amazon auth object once so the fetch path stays focused on network behavior
    def _auth_config(self) -> AmazonAuthConfig:
        return AmazonAuthConfig(
            email=self._value(CONF_AMAZON_EMAIL),
            password=self._value(CONF_AMAZON_PASSWORD),
            otp=self._value(CONF_AMAZON_OTP),
        )

    # Preserve the legacy entity-id fallback while favoring the modern target selector config
    def _light_target(self) -> dict[str, Any]:
        target = self._value(CONF_LIGHT_TARGET)
        if isinstance(target, dict) and target:
            return target

        raw_entity_ids = self._value(CONF_LIGHT_ENTITIES)
        entity_ids = [entity_id.strip() for entity_id in (
            raw_entity_ids or "").split(",") if entity_id.strip()]
        return {ATTR_ENTITY_ID: entity_ids} if entity_ids else {}

    # Resolve areas and devices into concrete light entity ids before any flash calls run
    def _light_entity_ids(self) -> list[str]:
        target = self._light_target()
        if not target:
            return []

        registry = er.async_get(self.hass)
        area_registry = ar.async_get(self.hass)
        device_registry = dr.async_get(self.hass)
        entity_ids: set[str] = set()

        raw_entities = target.get(ATTR_ENTITY_ID, [])
        if isinstance(raw_entities, str):
            raw_entities = [raw_entities]
        entity_ids.update(entity_id for entity_id in raw_entities if isinstance(
            entity_id, str) and entity_id.startswith("light."))

        for area_id in _as_list(target.get("area_id")):
            if area_registry.async_get_area(area_id):
                entity_ids.update(
                    entry.entity_id
                    for entry in er.async_entries_for_area(registry, area_id)
                    if entry.entity_id.startswith("light.")
                )

        for device_id in _as_list(target.get("device_id")):
            if device_registry.async_get(device_id):
                entity_ids.update(
                    entry.entity_id
                    for entry in er.async_entries_for_device(registry, device_id)
                    if entry.entity_id.startswith("light.")
                )

        return sorted(entity_ids)

    # Copy each targeted light state before flashing so restore uses the original values
    def _light_entity_snapshots(self) -> list[LightSnapshot]:
        snapshots: list[LightSnapshot] = []
        for entity_id in self._light_entity_ids():
            if state := self.hass.states.get(entity_id):
                snapshots.append(
                    LightSnapshot(
                        entity_id=entity_id,
                        state=state.state,
                        attributes=dict(state.attributes),
                    )
                )
        return snapshots

    # Call each light separately so one flaky entity does not poison the whole batch
    async def _call_light_service(
        self, entity_ids: list[str], service: str, service_data: dict[str, Any] | None = None
    ) -> None:
        for entity_id in entity_ids:
            if not self._is_light_available(entity_id):
                await self.async_debug("skipping %s for %s because it is unavailable", entity_id, service)
                continue
            await self.hass.services.async_call(
                "light",
                service,
                {ATTR_ENTITY_ID: entity_id, **(service_data or {})},
                blocking=True,
            )

    # Retry restore because some lights can drop unavailable briefly and others reject certain saved color fields
    async def _restore_light(self, light: LightSnapshot) -> None:
        for attempt in range(LIGHT_RESTORE_RETRIES):
            if not self._is_light_available(light.entity_id):
                await asyncio.sleep(LIGHT_RESTORE_RETRY_DELAY)
                continue

            if light.state != STATE_ON:
                await self.hass.services.async_call(
                    "light", "turn_off", {ATTR_ENTITY_ID: light.entity_id}, blocking=True
                )
                return

            restore_data = self._restore_turn_on_data(light)
            try:
                await self.hass.services.async_call("light", "turn_on", restore_data, blocking=True)
            except Exception as err:
                fallback = dict(restore_data)
                removed = next(
                    (attr for attr in RESTORE_COLOR_ATTRS if attr in fallback), None)
                if not removed:
                    raise
                fallback.pop(removed, None)
                await self.async_debug(
                    "restore rejected %s for %s so retrying without that color field",
                    removed,
                    light.entity_id,
                )
                await self.hass.services.async_call("light", "turn_on", fallback, blocking=True)
            return

        await self.async_debug("failed to restore %s because it stayed unavailable", light.entity_id)

    # Treat unknown and unavailable lights as temporarily offline for flash and restore operations
    def _is_light_available(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state not in {STATE_UNAVAILABLE, STATE_UNKNOWN}

    # Restore only one color descriptor because Home Assistant rejects conflicting color fields
    @staticmethod
    def _restore_turn_on_data(light: LightSnapshot) -> dict[str, Any]:
        restore_data: dict[str, Any] = {ATTR_ENTITY_ID: light.entity_id}

        for attr in RESTORE_BASE_ATTRS:
            if attr in light.attributes:
                restore_data[attr] = light.attributes[attr]

        for attr in RESTORE_COLOR_ATTRS:
            if attr in light.attributes:
                restore_data[attr] = _normalize_restore_value(
                    attr, light.attributes[attr])
                break

        return restore_data

    # Clamp configured RGB values so bad option data cannot break the flash routine
    @staticmethod
    def _normalize_flash_color(value: Any) -> list[int] | None:
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            return None
        try:
            return [max(0, min(255, int(channel))) for channel in value]
        except (TypeError, ValueError):
            return None


# Normalize selector values so area_id and device_id work whether Home Assistant returns a string or a list
def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


# Convert stored state attributes back into the service shapes that light.turn_on expects
def _normalize_restore_value(attr: str, value: Any) -> Any:
    tuple_attrs = {"rgb_color", "rgbw_color",
                   "rgbww_color", "hs_color", "xy_color"}
    if attr in tuple_attrs and isinstance(value, (list, tuple)):
        return tuple(value)
    return value
