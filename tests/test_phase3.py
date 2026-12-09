"""Tests for Phase 3 features: read-only mode, device grouping, voltage class, and 7-day schedules."""

from unittest.mock import patch

import pytest
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen import async_remove_config_entry_device
from custom_components.lumen.const import (
    CONF_BATTERY_VOLTAGE_CLASS,
    CONF_DONGLE_SERIAL,
    CONF_ENABLE_7DAY_SCHEDULES,
    CONF_ENABLE_DEVICE_GROUPING,
    CONF_MODE,
    CONF_READ_ONLY,
    CONF_REGISTER_BLOCK_SIZE,
    CONF_SERIAL,
    DOMAIN,
    MODE_CLIENT,
)
from custom_components.lumen.number import NUMBER_DESCRIPTIONS, LumenNumber

from .fake_transport import FakeTransport


def _make_entry(hass: HomeAssistant, **extra: object) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Lumen",
        unique_id="BA12345678",
        data={
            CONF_NAME: "Lumen",
            CONF_HOST: "1.2.3.4",
            CONF_PORT: 8000,
            CONF_MODE: MODE_CLIENT,
            CONF_DONGLE_SERIAL: "BA12345678",
            CONF_SERIAL: "1234567890",
            **extra,
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_read_only_mode_exposes_controls_as_sensors(hass: HomeAssistant) -> None:
    """In read_only mode, writable platforms are skipped and settings appear as sensors."""
    entry = _make_entry(hass, **{CONF_READ_ONLY: True})
    with patch("custom_components.lumen.ClientTransport", return_value=FakeTransport()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    # No writable control entities created.
    assert hass.states.get("switch.lumen_ac_charge_enable") is None
    assert hass.states.get("number.lumen_system_charge_power_rate") is None
    assert hass.states.get("select.lumen_on_grid_working_mode") is None
    assert hass.states.get("time.lumen_ac_charge_start") is None
    assert hass.states.get("button.lumen_reboot_inverter") is None

    # Read-only sensor mirrors exist with decoded values.
    assert float(hass.states.get("sensor.lumen_system_charge_power_rate").state) == 64.0
    assert hass.states.get("sensor.lumen_ac_charge_enable").state == "off"
    assert hass.states.get("sensor.lumen_on_grid_working_mode").state == "Self-Consumption"
    assert hass.states.get("sensor.lumen_ac_charge_start").state == "00:00"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_device_grouping_creates_subdevices_and_removal_check(hass: HomeAssistant) -> None:
    """Enabling device grouping places entities under functional sub-devices nested under inverter."""
    entry = _make_entry(hass, **{CONF_ENABLE_DEVICE_GROUPING: True})
    with patch("custom_components.lumen.ClientTransport", return_value=FakeTransport()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    inverter = dev_reg.async_get_device_by_identifier((DOMAIN, "1234567890"), entry.entry_id)
    pv_device = dev_reg.async_get_device_by_identifier((DOMAIN, "1234567890_pv"), entry.entry_id)
    grid_device = dev_reg.async_get_device_by_identifier((DOMAIN, "1234567890_grid"), entry.entry_id)
    assert inverter is not None
    assert pv_device is not None and pv_device.via_device_id == inverter.id
    assert grid_device is not None and grid_device.via_device_id == inverter.id

    pv_ent = ent_reg.async_get("sensor.lumen_pv_solar_voltage_array_1")
    assert pv_ent is not None and pv_ent.device_id == pv_device.id

    # Non-empty sub-device cannot be removed; an empty device can.
    assert await async_remove_config_entry_device(hass, entry, pv_device) is False
    empty_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "1234567890_unused")},
        name="Empty Subdevice",
    )
    assert await async_remove_config_entry_device(hass, entry, empty_dev) is True


async def test_battery_voltage_class_24v_scales_number_bounds(hass: HomeAssistant) -> None:
    """Configuring battery_voltage_class=24 scales 48V battery voltage number bounds in half."""
    entry = _make_entry(hass, **{CONF_BATTERY_VOLTAGE_CLASS: 24})
    with patch("custom_components.lumen.ClientTransport", return_value=FakeTransport()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    coordinator = entry.runtime_data
    desc = next(d for d in NUMBER_DESCRIPTIONS if d.key == "float_charge_voltage")
    num = LumenNumber(coordinator, desc)
    assert num.native_min_value == 25.0
    assert num.native_max_value == 28.0

    # 26.5 V is valid for a 24V system and encodes to 265.
    await num.async_set_native_value(26.5)
    assert coordinator.raw_hold(144) == 265

    # 53.0 V is out of bounds for a 24V system.
    with pytest.raises(HomeAssistantError):
        await num.async_set_native_value(53.0)


async def test_7day_schedules_poll_and_round_trip(hass: HomeAssistant) -> None:
    """Enabling 7-day schedules polls hold 500-723 and exposes all 112 schedule time entities."""
    entry = _make_entry(hass, **{CONF_ENABLE_7DAY_SCHEDULES: True, CONF_REGISTER_BLOCK_SIZE: 125})
    with patch("custom_components.lumen.ClientTransport", return_value=FakeTransport()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    state = hass.states.get("time.lumen_ac_charge_start_time_1_mon")
    assert state is not None
    assert state.state == "00:00:00"

    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": "time.lumen_ac_charge_start_time_1_mon", "time": "02:30:00"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("time.lumen_ac_charge_start_time_1_mon").state == "02:30:00"
    assert entry.runtime_data.raw_hold(502) == (2 | (30 << 8))
