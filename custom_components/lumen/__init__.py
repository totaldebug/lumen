"""The Lumen integration — a modern LuxPower inverter integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType
from luxmodbus import ClientTransport, ServerTransport, Transport, TransportConnectError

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
    DEFAULT_BATTERY_ENTITIES,
    DEFAULT_BATTERY_VOLTAGE_CLASS,
    DEFAULT_CONNECTION_RETRIES,
    DEFAULT_ENABLE_7DAY_SCHEDULES,
    DEFAULT_ENABLE_DEVICE_GROUPING,
    DEFAULT_RATED_POWER,
    DEFAULT_READ_ONLY,
    DEFAULT_REGISTER_BLOCK_SIZE,
    DEFAULT_SCAN_INTERVAL,
    MODE_CLIENT,
)
from .coordinator import LumenCoordinator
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
    host: str = entry.data[CONF_HOST]
    port: int = entry.data[CONF_PORT]
    if entry.data[CONF_MODE] == MODE_CLIENT:
        return ClientTransport(host, port), True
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
        await entry.runtime_data.async_shutdown()
    return unloaded
