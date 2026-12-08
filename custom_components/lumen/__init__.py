"""The Lumen integration — a modern LuxPower inverter integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType
from luxmodbus import (
    ClientTransport,
    ModbusRtuTransport,
    ModbusTcpTransport,
    ServerTransport,
    Transport,
    TransportConnectError,
)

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
    DEFAULT_BATTERY_ENTITIES,
    DEFAULT_BATTERY_VOLTAGE_CLASS,
    DEFAULT_BAUDRATE,
    DEFAULT_CONNECTION_RETRIES,
    DEFAULT_ENABLE_7DAY_SCHEDULES,
    DEFAULT_ENABLE_DEVICE_GROUPING,
    DEFAULT_MODBUS_RTU_DONGLE_SERIAL,
    DEFAULT_MODBUS_TCP_DONGLE_SERIAL,
    DEFAULT_MODBUS_TCP_PORT,
    DEFAULT_PARALLEL_GROUP,
    DEFAULT_RATED_POWER,
    DEFAULT_READ_ONLY,
    DEFAULT_REGISTER_BLOCK_SIZE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SERIAL_PORT,
    DEFAULT_UNIT_ID,
    MODE_CLIENT,
    MODE_MODBUS_RTU,
    MODE_MODBUS_TCP,
)
from .coordinator import LumenCoordinator
from .parallel_group import register_group_member, unregister_group_member
from .services import async_setup_services

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.EVENT,
    Platform.SELECT,
    Platform.TIME,
]

READ_ONLY_PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.EVENT,
]

type LumenConfigEntry = ConfigEntry[LumenCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Lumen integration; registers the register read/write services."""
    async_setup_services(hass)
    return True


def _build_transport(entry: LumenConfigEntry) -> tuple[Transport, bool]:
    """Create the transport for the configured mode; returns (transport, client_mode)."""
    settings = {**entry.data, **entry.options}
    mode: str = settings[CONF_MODE]
    host: str = settings.get(CONF_HOST, "")
    port: int = int(settings.get(CONF_PORT, DEFAULT_MODBUS_TCP_PORT if mode == MODE_MODBUS_TCP else 8000))
    if mode == MODE_CLIENT:
        return ClientTransport(host, port), True
    if mode == MODE_MODBUS_TCP:
        dongle = str(settings.get(CONF_DONGLE_SERIAL) or DEFAULT_MODBUS_TCP_DONGLE_SERIAL).encode("ascii")
        serial = str(settings[CONF_SERIAL]).encode("ascii")
        unit_id = int(settings.get(CONF_UNIT_ID, DEFAULT_UNIT_ID))
        return ModbusTcpTransport(host, port, unit_id=unit_id, dongle_serial=dongle, inverter_serial=serial), True
    if mode == MODE_MODBUS_RTU:
        dongle = str(settings.get(CONF_DONGLE_SERIAL) or DEFAULT_MODBUS_RTU_DONGLE_SERIAL).encode("ascii")
        serial = str(settings[CONF_SERIAL]).encode("ascii")
        serial_port = str(settings.get(CONF_SERIAL_PORT, DEFAULT_SERIAL_PORT))
        baudrate = int(settings.get(CONF_BAUDRATE, DEFAULT_BAUDRATE))
        unit_id = int(settings.get(CONF_UNIT_ID, DEFAULT_UNIT_ID))
        return (
            ModbusRtuTransport(
                serial_port,
                baudrate=baudrate,
                unit_id=unit_id,
                dongle_serial=dongle,
                inverter_serial=serial,
            ),
            True,
        )
    return ServerTransport(port=port), False


async def async_setup_entry(hass: HomeAssistant, entry: LumenConfigEntry) -> bool:
    """Set up Lumen from a config entry."""
    transport, client_mode = _build_transport(entry)
    settings = {**entry.data, **entry.options}
    read_only = bool(settings.get(CONF_READ_ONLY, DEFAULT_READ_ONLY))
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=client_mode,
        dongle_serial=entry.data[CONF_DONGLE_SERIAL].encode("ascii"),
        inverter_serial=entry.data[CONF_SERIAL].encode("ascii"),
        poll_interval=settings.get(CONF_POLL_INTERVAL, DEFAULT_SCAN_INTERVAL),
        block_size=settings.get(CONF_REGISTER_BLOCK_SIZE, DEFAULT_REGISTER_BLOCK_SIZE),
        connection_retries=settings.get(CONF_CONNECTION_RETRIES, DEFAULT_CONNECTION_RETRIES),
        rated_power=settings.get(CONF_RATED_POWER, DEFAULT_RATED_POWER),
        battery_entities=settings.get(CONF_BATTERY_ENTITIES, DEFAULT_BATTERY_ENTITIES),
        read_only=read_only,
        enable_device_grouping=bool(settings.get(CONF_ENABLE_DEVICE_GROUPING, DEFAULT_ENABLE_DEVICE_GROUPING)),
        battery_voltage_class=int(settings.get(CONF_BATTERY_VOLTAGE_CLASS, DEFAULT_BATTERY_VOLTAGE_CLASS)),
        enable_7day_schedules=bool(settings.get(CONF_ENABLE_7DAY_SCHEDULES, DEFAULT_ENABLE_7DAY_SCHEDULES)),
    )

    try:
        await coordinator.async_setup()
    except TransportConnectError as err:
        raise ConfigEntryNotReady(f"Could not connect to the dongle: {err}") from err

    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Register the dongle (gateway) and main inverter devices explicitly so
    # sub-device via_device links always resolve regardless of platform load order.
    dev_reg = dr.async_get(hass)
    dev_reg.async_get_or_create(config_entry_id=entry.entry_id, **coordinator.dongle_device_info)
    dev_reg.async_get_or_create(config_entry_id=entry.entry_id, **coordinator.device_info)

    parallel_group_name = str(settings.get(CONF_PARALLEL_GROUP, DEFAULT_PARALLEL_GROUP)).strip()
    if parallel_group_name:
        register_group_member(hass, parallel_group_name, entry.entry_id, coordinator)

    platforms = READ_ONLY_PLATFORMS if read_only else PLATFORMS
    coordinator.loaded_platforms = platforms
    await hass.config_entries.async_forward_entry_setups(entry, platforms)
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    entry: LumenConfigEntry,
    device: dr.DeviceEntry,
) -> bool:
    """Allow deleting a sub-device from the UI once it has no remaining entities."""
    ent_reg = er.async_get(hass)
    return not er.async_entries_for_device(ent_reg, device.id, include_disabled_entities=True)


async def async_unload_entry(hass: HomeAssistant, entry: LumenConfigEntry) -> bool:
    """Unload a Lumen config entry."""
    platforms = entry.runtime_data.loaded_platforms or PLATFORMS
    unloaded = await hass.config_entries.async_unload_platforms(entry, platforms)
    if unloaded:
        settings = {**entry.data, **entry.options}
        parallel_group_name = str(settings.get(CONF_PARALLEL_GROUP, DEFAULT_PARALLEL_GROUP)).strip()
        if parallel_group_name:
            unregister_group_member(hass, parallel_group_name, entry.entry_id)
        await entry.runtime_data.async_shutdown()
    return unloaded
