"""Config flow for the Lumen integration."""

from __future__ import annotations

import asyncio
from typing import Any

try:
    import probatio as vol
except ImportError:
    import voluptuous as vol  # type: ignore[no-redef]
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from luxmodbus import BATTERY_VOLTAGE_CLASSES, probe_dongle, probe_modbus_rtu, probe_modbus_tcp

from .const import (
    CONF_BATTERY_ENTITIES,
    CONF_BATTERY_VOLTAGE_CLASS,
    CONF_BAUDRATE,
    CONF_CONNECTION_RETRIES,
    CONF_DONGLE_SERIAL,
    CONF_ENABLE_7DAY_SCHEDULES,
    CONF_ENABLE_DEVICE_GROUPING,
    CONF_MODE,
    CONF_PARALLEL_GROUP,
    CONF_POLL_INTERVAL,
    CONF_RATED_POWER,
    CONF_READ_ONLY,
    CONF_REGISTER_BLOCK_SIZE,
    CONF_SERIAL,
    CONF_SERIAL_PORT,
    CONF_UNIT_ID,
    CONNECT_TIMEOUT,
    CONNECTION_MODES,
    DEFAULT_BATTERY_ENTITIES,
    DEFAULT_BATTERY_VOLTAGE_CLASS,
    DEFAULT_BAUDRATE,
    DEFAULT_CONNECTION_RETRIES,
    DEFAULT_ENABLE_7DAY_SCHEDULES,
    DEFAULT_ENABLE_DEVICE_GROUPING,
    DEFAULT_MODBUS_RTU_DONGLE_SERIAL,
    DEFAULT_MODBUS_TCP_DONGLE_SERIAL,
    DEFAULT_MODE,
    DEFAULT_NAME,
    DEFAULT_PARALLEL_GROUP,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_RATED_POWER,
    DEFAULT_READ_ONLY,
    DEFAULT_REGISTER_BLOCK_SIZE,
    DEFAULT_SERIAL_PORT,
    DEFAULT_UNIT_ID,
    DOMAIN,
    MAX_CONNECTION_RETRIES,
    MAX_POLL_INTERVAL,
    MAX_RATED_POWER,
    MIN_CONNECTION_RETRIES,
    MIN_POLL_INTERVAL,
    MIN_RATED_POWER,
    MODE_CLIENT,
    MODE_MODBUS_RTU,
    MODE_MODBUS_TCP,
    REGISTER_BLOCK_SIZES,
    SERIAL_LENGTH,
)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
        vol.Optional(CONF_HOST, default=""): str,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
        vol.Required(CONF_MODE, default=DEFAULT_MODE): vol.In(CONNECTION_MODES),
        vol.Optional(CONF_DONGLE_SERIAL, default=""): str,
        vol.Optional(CONF_SERIAL, default=""): str,
        vol.Optional(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): vol.All(int, vol.Range(min=1, max=247)),
        vol.Optional(CONF_SERIAL_PORT, default=DEFAULT_SERIAL_PORT): str,
        vol.Optional(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): int,
        vol.Optional(CONF_PARALLEL_GROUP, default=DEFAULT_PARALLEL_GROUP): str,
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
    """Error raised when the dongle or inverter cannot be reached."""


async def _async_check_connection(host: str, port: int) -> None:
    """Open a brief TCP connection to confirm the target is reachable."""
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


async def _async_validate_and_resolve(user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate connection settings and auto-detect omitted serials when possible."""
    resolved = dict(user_input)
    errors: dict[str, str] = {}
    mode = str(resolved[CONF_MODE])
    host = str(resolved.get(CONF_HOST, "")).strip()
    port = int(resolved.get(CONF_PORT, DEFAULT_PORT))
    dongle_serial = str(resolved.get(CONF_DONGLE_SERIAL, "")).strip()
    inverter_serial = str(resolved.get(CONF_SERIAL, "")).strip()
    unit_id = int(resolved.get(CONF_UNIT_ID, DEFAULT_UNIT_ID))
    serial_port = str(resolved.get(CONF_SERIAL_PORT, DEFAULT_SERIAL_PORT)).strip()
    baudrate = int(resolved.get(CONF_BAUDRATE, DEFAULT_BAUDRATE))

    if mode == MODE_CLIENT:
        if not host:
            return resolved, {"base": "cannot_connect"}
        if not dongle_serial or not inverter_serial:
            probe = await probe_dongle(host, port, timeout=CONNECT_TIMEOUT)
            if not probe.ok:
                return resolved, {"base": "cannot_connect"}
            if not dongle_serial and probe.dongle_serial:
                dongle_serial = probe.dongle_serial
            if not inverter_serial and probe.inverter_serial:
                inverter_serial = probe.inverter_serial
        else:
            if len(dongle_serial) != SERIAL_LENGTH or len(inverter_serial) != SERIAL_LENGTH:
                return resolved, {"base": "invalid_serial"}
            try:
                await _async_check_connection(host, port)
            except CannotConnect:
                return resolved, {"base": "cannot_connect"}
    elif mode == MODE_MODBUS_TCP:
        if not host:
            return resolved, {"base": "cannot_connect"}
        if not dongle_serial:
            dongle_serial = DEFAULT_MODBUS_TCP_DONGLE_SERIAL
        if not inverter_serial:
            probe = await probe_modbus_tcp(host, port, unit_id=unit_id, timeout=CONNECT_TIMEOUT)
            if not probe.ok:
                return resolved, {"base": "cannot_connect"}
            if probe.inverter_serial:
                inverter_serial = probe.inverter_serial
        else:
            if len(dongle_serial) != SERIAL_LENGTH or len(inverter_serial) != SERIAL_LENGTH:
                return resolved, {"base": "invalid_serial"}
            try:
                await _async_check_connection(host, port)
            except CannotConnect:
                return resolved, {"base": "cannot_connect"}
    elif mode == MODE_MODBUS_RTU:
        if not serial_port:
            return resolved, {"base": "cannot_connect"}
        if not dongle_serial:
            dongle_serial = DEFAULT_MODBUS_RTU_DONGLE_SERIAL
        if not inverter_serial:
            probe = await probe_modbus_rtu(serial_port, baudrate=baudrate, unit_id=unit_id, timeout=CONNECT_TIMEOUT)
            if not probe.ok:
                return resolved, {"base": "cannot_connect"}
            if probe.inverter_serial:
                inverter_serial = probe.inverter_serial

    if len(dongle_serial) != SERIAL_LENGTH or len(inverter_serial) != SERIAL_LENGTH:
        errors["base"] = "invalid_serial"

    resolved[CONF_DONGLE_SERIAL] = dongle_serial
    resolved[CONF_SERIAL] = inverter_serial
    resolved[CONF_PARALLEL_GROUP] = str(resolved.get(CONF_PARALLEL_GROUP, DEFAULT_PARALLEL_GROUP)).strip()
    return resolved, errors


def _unique_id_for(data: dict[str, Any]) -> str:
    """Derive a stable config-entry unique ID across dongle and Modbus modes."""
    mode = str(data[CONF_MODE])
    dongle = str(data[CONF_DONGLE_SERIAL])
    serial = str(data[CONF_SERIAL])
    if mode in (MODE_MODBUS_TCP, MODE_MODBUS_RTU) and dongle in (
        DEFAULT_MODBUS_TCP_DONGLE_SERIAL,
        DEFAULT_MODBUS_RTU_DONGLE_SERIAL,
    ):
        return f"{mode}_{serial}"
    return dongle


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
            resolved, errors = await _async_validate_and_resolve(user_input)
            if not errors:
                await self.async_set_unique_id(_unique_id_for(resolved))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=resolved[CONF_NAME], data=resolved)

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
            resolved, errors = await _async_validate_and_resolve(user_input)
            if not errors:
                updated_data = {**current, **resolved}
                self.hass.config_entries.async_update_entry(self.config_entry, data=updated_data, options={})
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                return self.async_create_entry(title="", data={})

        options_schema = vol.Schema(
            {
                vol.Optional(CONF_HOST, default=current.get(CONF_HOST, "")): str,
                vol.Optional(CONF_PORT, default=current.get(CONF_PORT, DEFAULT_PORT)): int,
                vol.Required(CONF_MODE, default=current.get(CONF_MODE, DEFAULT_MODE)): vol.In(CONNECTION_MODES),
                vol.Optional(CONF_DONGLE_SERIAL, default=current.get(CONF_DONGLE_SERIAL, "")): str,
                vol.Optional(CONF_SERIAL, default=current.get(CONF_SERIAL, "")): str,
                vol.Optional(CONF_UNIT_ID, default=current.get(CONF_UNIT_ID, DEFAULT_UNIT_ID)): vol.All(
                    int, vol.Range(min=1, max=247)
                ),
                vol.Optional(CONF_SERIAL_PORT, default=current.get(CONF_SERIAL_PORT, DEFAULT_SERIAL_PORT)): str,
                vol.Optional(CONF_BAUDRATE, default=current.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)): int,
                vol.Optional(
                    CONF_PARALLEL_GROUP,
                    default=current.get(CONF_PARALLEL_GROUP, DEFAULT_PARALLEL_GROUP),
                ): str,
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
