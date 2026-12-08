"""Tests for the Lumen binary_sensor platform — inverter connectivity."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_connectivity_on_after_setup(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Connectivity reports 'on' once the first poll has succeeded."""
    state = hass.states.get("binary_sensor.lumen_connectivity")
    assert state is not None
    assert state.state == "on"
    assert state.attributes["device_class"] == "connectivity"


async def test_grid_connected_and_bms_binary_sensors(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Grid Connected and BMS status flags decode from input registers 15 and 95."""
    # FakeTransport returns addr 15 = 15 (0.15 Hz > 0) -> Grid Connected is on.
    assert hass.states.get("binary_sensor.lumen_grid_connected").state == "on"

    # addr 95 == 0b01011111 -> bits 0, 1, 4 set; bit 5 clear.
    assert hass.states.get("binary_sensor.lumen_bms_charge_allowed").state == "on"
    assert hass.states.get("binary_sensor.lumen_bms_discharge_allowed").state == "on"
    assert hass.states.get("binary_sensor.lumen_bms_request_charge").state == "on"
    assert hass.states.get("binary_sensor.lumen_bms_request_full_charge").state == "off"

    # Simulate grid loss (frequency 0) and bit 5 set.
    coordinator = setup_lumen.runtime_data
    coordinator.data["grid_frequency"] = 0.0
    coordinator.data["bms_bat_status_inv"] = 1 << 5
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert hass.states.get("binary_sensor.lumen_grid_connected").state == "off"
    assert hass.states.get("binary_sensor.lumen_bms_charge_allowed").state == "off"
    assert hass.states.get("binary_sensor.lumen_bms_request_full_charge").state == "on"
