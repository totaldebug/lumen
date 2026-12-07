"""Config flow for the Lumen integration."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from luxmodbus import BATTERY_VOLTAGE_CLASSES

from .const import (
    CONF_BATTERY_ENTITIES,
    CONF_BATTERY_VOLTAGE_CLASS,
    CONF_CONNECTION_RETRIES,
    CONF_DONGLE_SERIAL,
    CONF_ENABLE_7DAY_SCHEDULES,
    CONF_ENABLE_DEVICE_GROUPING,
    CONF_MODE,
    CONF_POLL_INTERVAL,
    CONF_RATED_POWER,
    CONF_READ_ONLY,
    CONF_REGISTER_BLOCK_SIZE,
    CONF_SERIAL,
    CONNECT_TIMEOUT,
    DEFAULT_BATTERY_ENTITIES,
    DEFAULT_BATTERY_VOLTAGE_CLASS,
    DEFAULT_CONNECTION_RETRIES,
    DEFAULT_ENABLE_7DAY_SCHEDULES,
    DEFAULT_ENABLE_DEVICE_GROUPING,
    DEFAULT_MODE,
    DEFAULT_NAME,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_RATED_POWER,
    DEFAULT_READ_ONLY,
    DEFAULT_REGISTER_BLOCK_SIZE,
    DOMAIN,
    MAX_CONNECTION_RETRIES,
    MAX_POLL_INTERVAL,
    MAX_RATED_POWER,
    MIN_CONNECTION_RETRIES,
    MIN_POLL_INTERVAL,
    MIN_RATED_POWER,
    MODE_CLIENT,
    MODE_SERVER,
    REGISTER_BLOCK_SIZES,
    SERIAL_LENGTH,
)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
        vol.Required(CONF_MODE, default=DEFAULT_MODE): vol.In([MODE_CLIENT, MODE_SERVER]),
        vol.Required(CONF_DONGLE_SERIAL): str,
        vol.Required(CONF_SERIAL): str,
        vol.Optional(CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL): vol.All(
            int, vol.Range(min=MIN_POLL_INTERVAL, max=MAX_POLL_INTERVAL)
        ),
        vol.Optional(CONF_REGISTER_BLOCK_SIZE, default=DEFAULT_REGISTER_BLOCK_SIZE): vol.In(REGISTER_BLOCK_SIZES),
        vol.Optional(CONF_CONNECTION_RETRIES, default=DEFAULT_CONNECTION_RETRIES): vol.All(
            int, vol.Range(min=MIN_CONNECTION_RETRIES, max=MAX_CONNECTION_RETRIES)
        ),
        vol.Optional(CONF_RATED_POWER, default=DEFAULT_RATED_POWER): vol.All(
            int, vol.Range(min=MIN_RATED_POWER, max=MAX_RATED_POWER)
        ),
        vol.Optional(CONF_BATTERY_ENTITIES, default=DEFAULT_BATTERY_ENTITIES): str,
        vol.Optional(CONF_READ_ONLY, default=DEFAULT_READ_ONLY): bool,
        vol.Optional(CONF_ENABLE_DEVICE_GROUPING, default=DEFAULT_ENABLE_DEVICE_GROUPING): bool,
        vol.Optional(CONF_BATTERY_VOLTAGE_CLASS, default=DEFAULT_BATTERY_VOLTAGE_CLASS): vol.In(
            BATTERY_VOLTAGE_CLASSES
        ),
        vol.Optional(CONF_ENABLE_7DAY_SCHEDULES, default=DEFAULT_ENABLE_7DAY_SCHEDULES): bool,
    }
)


class CannotConnect(HomeAssistantError):
    """Error raised when the dongle cannot be reached."""


async def _async_check_connection(host: str, port: int) -> None:
    """Open a brief TCP connection to confirm the dongle is reachable."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=CONNECT_TIMEOUT)
    except (OSError, TimeoutError) as err:
        raise CannotConnect from err
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        # The socket was reachable; failures while closing are not interesting.
        pass


class LumenConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the configuration flow for Lumen."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LumenOptionsFlow:
        """Return the options flow handler for reconfiguring Lumen."""
        return LumenOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step where the user enters connection details."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if len(user_input[CONF_DONGLE_SERIAL]) != SERIAL_LENGTH or len(user_input[CONF_SERIAL]) != SERIAL_LENGTH:
                errors["base"] = "invalid_serial"
            else:
                await self.async_set_unique_id(user_input[CONF_DONGLE_SERIAL])
                self._abort_if_unique_id_configured()

                if user_input[CONF_MODE] == MODE_CLIENT:
                    try:
                        await _async_check_connection(user_input[CONF_HOST], user_input[CONF_PORT])
                    except CannotConnect:
                        errors["base"] = "cannot_connect"

            if not errors:
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )


class LumenOptionsFlow(OptionsFlow):
    """Handle runtime reconfiguration of a Lumen config entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage connection and polling options."""
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            if len(user_input[CONF_DONGLE_SERIAL]) != SERIAL_LENGTH or len(user_input[CONF_SERIAL]) != SERIAL_LENGTH:
                errors["base"] = "invalid_serial"
            elif user_input[CONF_MODE] == MODE_CLIENT:
                try:
                    await _async_check_connection(user_input[CONF_HOST], user_input[CONF_PORT])
                except CannotConnect:
                    errors["base"] = "cannot_connect"

            if not errors:
                updated_data = {**current, **user_input}
                self.hass.config_entries.async_update_entry(self.config_entry, data=updated_data, options={})
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                return self.async_create_entry(title="", data={})

        options_schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=current.get(CONF_HOST, "")): str,
                vol.Required(CONF_PORT, default=current.get(CONF_PORT, DEFAULT_PORT)): int,
                vol.Required(CONF_MODE, default=current.get(CONF_MODE, DEFAULT_MODE)): vol.In(
                    [MODE_CLIENT, MODE_SERVER]
                ),
                vol.Required(CONF_DONGLE_SERIAL, default=current.get(CONF_DONGLE_SERIAL, "")): str,
                vol.Required(CONF_SERIAL, default=current.get(CONF_SERIAL, "")): str,
                vol.Required(
                    CONF_POLL_INTERVAL,
                    default=current.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
                ): vol.All(int, vol.Range(min=MIN_POLL_INTERVAL, max=MAX_POLL_INTERVAL)),
                vol.Required(
                    CONF_REGISTER_BLOCK_SIZE,
                    default=current.get(CONF_REGISTER_BLOCK_SIZE, DEFAULT_REGISTER_BLOCK_SIZE),
                ): vol.In(REGISTER_BLOCK_SIZES),
                vol.Required(
                    CONF_CONNECTION_RETRIES,
                    default=current.get(CONF_CONNECTION_RETRIES, DEFAULT_CONNECTION_RETRIES),
                ): vol.All(int, vol.Range(min=MIN_CONNECTION_RETRIES, max=MAX_CONNECTION_RETRIES)),
                vol.Optional(
                    CONF_RATED_POWER,
                    default=current.get(CONF_RATED_POWER, DEFAULT_RATED_POWER),
                ): vol.All(int, vol.Range(min=MIN_RATED_POWER, max=MAX_RATED_POWER)),
                vol.Optional(
                    CONF_BATTERY_ENTITIES,
                    default=current.get(CONF_BATTERY_ENTITIES, DEFAULT_BATTERY_ENTITIES),
                ): str,
                vol.Optional(
                    CONF_READ_ONLY,
                    default=current.get(CONF_READ_ONLY, DEFAULT_READ_ONLY),
                ): bool,
                vol.Optional(
                    CONF_ENABLE_DEVICE_GROUPING,
                    default=current.get(CONF_ENABLE_DEVICE_GROUPING, DEFAULT_ENABLE_DEVICE_GROUPING),
                ): bool,
                vol.Optional(
                    CONF_BATTERY_VOLTAGE_CLASS,
                    default=current.get(CONF_BATTERY_VOLTAGE_CLASS, DEFAULT_BATTERY_VOLTAGE_CLASS),
                ): vol.In(BATTERY_VOLTAGE_CLASSES),
                vol.Optional(
                    CONF_ENABLE_7DAY_SCHEDULES,
                    default=current.get(CONF_ENABLE_7DAY_SCHEDULES, DEFAULT_ENABLE_7DAY_SCHEDULES),
                ): bool,
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(options_schema, user_input or current),
            errors=errors,
        )
