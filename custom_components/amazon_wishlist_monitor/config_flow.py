"""Config flow for Amazon Wishlist Monitor."""

from __future__ import annotations

from typing import Any

import voluptuous as vol # type: ignore

from homeassistant import config_entries  # type: ignore
from homeassistant.const import CONF_NAME # type: ignore
from homeassistant.data_entry_flow import FlowResult # type: ignore
from homeassistant.helpers.selector import ColorRGBSelector, EntityFilterSelectorConfig, NumberSelector, NumberSelectorConfig, NumberSelectorMode, TargetSelector, TargetSelectorConfig # type: ignore

from .const import (
    CONF_ALERT_TITLE,
    CONF_ALERT_ON_REMOVALS,
    CONF_AMAZON_EMAIL,
    CONF_AMAZON_OTP,
    CONF_AMAZON_PASSWORD,
    CONF_DEBUG_LOGGING,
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
    DEFAULT_ALERT_ON_REMOVALS,
    DEFAULT_DEBUG_LOGGING,
    DEFAULT_LIGHT_FLASH_BRIGHTNESS,
    DEFAULT_LIGHT_FLASH_COLOR,
    DEFAULT_LIGHT_FLASH_COUNT,
    DEFAULT_LIGHT_FLASH_DURATION,
    DEFAULT_MESSAGE_TEMPLATE,
    DEFAULT_NOTIFY_SERVICE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USER_AGENT,
    DOMAIN,
)


class AmazonWishlistMonitorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Amazon Wishlist Monitor."""

    VERSION = 1

    # Reuse the same options handler so settings edits follow the same schema as setup
    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "AmazonWishlistMonitorOptionsFlowHandler":
        return AmazonWishlistMonitorOptionsFlowHandler(config_entry)

    # Create a new wishlist config entry and keep the form values sticky when validation fails
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            errors = _validate_auth_input(user_input)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_WISHLIST_URL])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input.copy())
            return self.async_show_form(
                step_id="user",
                errors=errors,
                data_schema=self.add_suggested_values_to_schema(_build_schema(), user_input),
            )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_build_schema(), _defaults(include_name=True)),
        )

    # Update the existing entry in place so the settings cog behaves like a normal integration edit flow
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        entry = self._get_reconfigure_entry()
        suggested = {**_defaults(include_name=True), **entry.data, **entry.options}

        if user_input is not None:
            errors = _validate_auth_input(user_input)
            if not errors:
                self.hass.config_entries.async_update_entry(
                    entry,
                    title=user_input.get(CONF_NAME, entry.title),
                    data=user_input.copy(),
                    options={},
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")
            suggested.update(user_input)

        return self.async_show_form(
            step_id="reconfigure",
            errors=_validate_auth_input(user_input or {}) if user_input else {},
            data_schema=self.add_suggested_values_to_schema(_build_schema(), suggested),
        )


class AmazonWishlistMonitorOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options for Amazon Wishlist Monitor."""

    # Keep the config entry on a private attribute because Home Assistant owns config_entry on the flow base class
    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    # Reuse the same schema for options so setup and later edits stay in sync
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        suggested = {**_defaults(include_name=False), **self._config_entry.data, **self._config_entry.options}

        if user_input is not None:
            errors = _validate_auth_input(user_input)
            if not errors:
                return self.async_create_entry(title="", data=user_input)
            suggested.update(user_input)
            return self.async_show_form(
                step_id="init",
                errors=errors,
                data_schema=self.add_suggested_values_to_schema(_build_schema(include_name=False), suggested),
            )

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(_build_schema(include_name=False), suggested),
        )


# Define selectors without inline defaults because Home Assistant handles selector defaults through suggested values
def _build_schema(*, include_name: bool = True) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if include_name:
        fields[vol.Required(CONF_NAME)] = str

    fields[vol.Required(CONF_WISHLIST_URL)] = str
    fields[vol.Optional(CONF_AMAZON_EMAIL)] = str
    fields[vol.Optional(CONF_AMAZON_PASSWORD)] = str
    fields[vol.Optional(CONF_AMAZON_OTP)] = str
    fields[vol.Optional(CONF_ALERT_TITLE)] = str
    fields[vol.Optional(CONF_ALERT_ON_REMOVALS)] = bool
    fields[vol.Optional(CONF_NOTIFY_SERVICE)] = str
    fields[vol.Optional(CONF_LIGHT_TARGET)] = TargetSelector(
        TargetSelectorConfig(entity=EntityFilterSelectorConfig(domain="light"))
    )
    fields[vol.Optional(CONF_TRIGGER_LIGHTS_ON_CHANGE)] = bool
    fields[vol.Optional(CONF_LIGHT_FLASH_COUNT)] = NumberSelector(
        NumberSelectorConfig(min=1, max=20, step=1, mode=NumberSelectorMode.BOX)
    )
    fields[vol.Optional(CONF_LIGHT_FLASH_BRIGHTNESS)] = NumberSelector(
        NumberSelectorConfig(min=1, max=255, step=1, mode=NumberSelectorMode.SLIDER)
    )
    fields[vol.Optional(CONF_LIGHT_FLASH_DURATION)] = NumberSelector(
        NumberSelectorConfig(min=0.1, max=5, step=0.1, mode=NumberSelectorMode.BOX)
    )
    fields[vol.Optional(CONF_LIGHT_FLASH_COLOR)] = ColorRGBSelector()
    fields[vol.Optional(CONF_MESSAGE_TEMPLATE)] = str
    fields[vol.Optional(CONF_SCAN_INTERVAL)] = vol.All(vol.Coerce(int), vol.Range(min=1, max=360))
    fields[vol.Optional(CONF_USER_AGENT)] = str
    fields[vol.Optional(CONF_DEBUG_LOGGING)] = bool
    return vol.Schema(fields)


# Keep all UI defaults in one place so setup and options stay aligned
def _defaults(*, include_name: bool) -> dict[str, Any]:
    values: dict[str, Any] = {
        CONF_WISHLIST_URL: "",
        CONF_AMAZON_EMAIL: "",
        CONF_AMAZON_PASSWORD: "",
        CONF_AMAZON_OTP: "",
        CONF_ALERT_TITLE: DEFAULT_ALERT_TITLE,
        CONF_ALERT_ON_REMOVALS: DEFAULT_ALERT_ON_REMOVALS,
        CONF_NOTIFY_SERVICE: DEFAULT_NOTIFY_SERVICE,
        CONF_LIGHT_TARGET: {},
        CONF_TRIGGER_LIGHTS_ON_CHANGE: False,
        CONF_LIGHT_FLASH_COUNT: DEFAULT_LIGHT_FLASH_COUNT,
        CONF_LIGHT_FLASH_BRIGHTNESS: DEFAULT_LIGHT_FLASH_BRIGHTNESS,
        CONF_LIGHT_FLASH_DURATION: DEFAULT_LIGHT_FLASH_DURATION,
        CONF_LIGHT_FLASH_COLOR: DEFAULT_LIGHT_FLASH_COLOR,
        CONF_MESSAGE_TEMPLATE: DEFAULT_MESSAGE_TEMPLATE,
        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
        CONF_USER_AGENT: DEFAULT_USER_AGENT,
        CONF_DEBUG_LOGGING: DEFAULT_DEBUG_LOGGING,
    }
    if include_name:
        values[CONF_NAME] = "Amazon Wishlist"
    return values


# Require the minimum login fields before Home Assistant creates or updates the entry
def _validate_auth_input(user_input: dict[str, Any]) -> dict[str, str]:
    if not user_input.get(CONF_AMAZON_EMAIL, "").strip():
        return {"base": "email_required"}
    if not user_input.get(CONF_AMAZON_PASSWORD, "").strip():
        return {"base": "password_required"}
    return {}
