"""Tests for the Lumen sensor platform — derived and diagnostic sensors.

FakeTransport answers each read with values equal to the register address, so
e.g. pv1/pv2/pv3 power (regs 7/8/9) read as 7/8/9 W.
"""

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_combined_solar_output(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Solar Output strips mirrored bank 200 on EAAB (7+8+9 W) and sums all six arrays on other models."""
    from luxmodbus import RegisterBank

    # FakeTransport identifies as EAAB, whose input bank 200-239 mirrors holds and is stripped by luxmodbus.
    assert float(hass.states.get("sensor.lumen_solar_output").state) == 24.0

    # On a non-mirrored model (e.g. FAAB), all six PV arrays are summed (7 + 8 + 9 + 220 + 221 + 222 W).
    coordinator = setup_lumen.runtime_data
    coordinator._raw[RegisterBank.HOLD][7] = 0x4146  # "FA"
    coordinator._raw[RegisterBank.HOLD][8] = 0x4241  # "AB"
    coordinator.data = coordinator._decode()
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.lumen_solar_output").state) == 687.0


async def test_power_from_grid_to_house(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Power From Grid to House is max(0, power_from_grid - power_to_inverter)."""
    assert float(hass.states.get("sensor.lumen_power_from_grid_to_house").state) == 10.0  # 27 - 17


async def test_battery_status_text(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Battery Status decodes input register 95 (95 = 0x5F -> bits 0, 1, 4 set)."""
    assert (
        hass.states.get("sensor.lumen_battery_status").state
        == "Charge Allowed, Discharge Allowed (Force Charge Request)"
    )


async def test_battery_and_grid_flow(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Flow sensors are signed differences: charge - discharge, to_grid - from_grid."""
    assert float(hass.states.get("sensor.lumen_battery_flow").state) == -1.0  # 10 - 11
    assert float(hass.states.get("sensor.lumen_grid_flow").state) == -1.0  # 26 - 27


async def test_status_text(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Status (Text) maps the raw status code (reg 0 = 0) to its label."""
    assert hass.states.get("sensor.lumen_status_text").state == "Standby"


async def test_data_received_timestamp(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """The data-received timestamp is set once a response has been ingested."""
    state = hass.states.get("sensor.lumen_data_received")
    assert state is not None
    assert state.state not in ("unknown", "unavailable")


async def test_reenabled_parity_sensor_present(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """A sensor re-enabled for parity (CT clamp / inverter current) now has a state."""
    state = hass.states.get("sensor.lumen_inverter_current")
    assert state is not None
    assert float(state.state) == 0.18  # reg 18 * 0.01 A


async def test_eps_l1_l2_voltage_from_127_128(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """EPS L1/L2 Voltage come from registers 127/128 (value == address in the fake)."""
    assert float(hass.states.get("sensor.lumen_eps_l1_voltage").state) == 12.7  # reg 127 * 0.1
    assert float(hass.states.get("sensor.lumen_eps_l2_voltage").state) == 12.8  # reg 128 * 0.1


async def test_bms_limit_discharge_deci_amp(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """BMS Limit Discharge uses the deci-amp scale (reg 82 * 0.1)."""
    assert float(hass.states.get("sensor.lumen_bms_limit_discharge").state) == 8.2  # reg 82 * 0.1


async def test_inverter_model_and_firmware(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Model and firmware are decoded from hold registers 7-10."""
    assert hass.states.get("sensor.lumen_inverter_model").state == "LXP-LB-EU 7K"
    assert hass.states.get("sensor.lumen_firmware_version").state == "EAAB-1010"


async def test_fault_and_warning_text_sensors(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Active Fault and Active Warning sensors decode bitmasks to human-readable text."""
    coordinator = setup_lumen.runtime_data

    coordinator.data["fault_code"] = 0
    coordinator.data["warning_code"] = 0
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.lumen_active_fault_text").state == "None"
    assert hass.states.get("sensor.lumen_active_warning_text").state == "None"

    coordinator.data["fault_code"] = (1 << 12) | (1 << 21)
    coordinator.data["warning_code"] = 1 << 16
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.lumen_active_fault_text").state == "UPS short circuit, PV overvoltage"
    assert hass.states.get("sensor.lumen_active_warning_text").state == "No grid connection"


async def test_inverter_time_disabled_by_default_and_decodes(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Inverter Time is registered disabled by default and decodes hold registers 12-14."""
    from homeassistant.helpers import entity_registry as er
    from luxmodbus import RegisterBank

    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get("sensor.lumen_inverter_time")
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    coordinator = setup_lumen.runtime_data
    coordinator._raw[RegisterBank.HOLD][12] = 26 | (12 << 8)
    coordinator._raw[RegisterBank.HOLD][13] = 7 | (18 << 8)
    coordinator._raw[RegisterBank.HOLD][14] = 30 | (45 << 8)
    decoded = coordinator._decode()
    assert decoded["inverter_time"] == "2026-12-07 18:30:45"


async def test_load_percentage_and_home_consumption_calculated(
    hass: HomeAssistant, setup_lumen: MockConfigEntry
) -> None:
    """Load Percentage scales by rated power (5000W) and Home Consumption uses energy balance."""
    coordinator = setup_lumen.runtime_data
    coordinator.data["status"] = 4
    coordinator.data["home_consumption"] = 2500
    coordinator.data["energy_from_grid_today"] = 5.0
    coordinator.data["inverter_energy_today"] = 8.0
    coordinator.data["eps_energy_today"] = 0.0
    coordinator.data["ac_charge_energy_today"] = 2.0
    coordinator.data["energy_to_grid_today"] = 1.5
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert float(hass.states.get("sensor.lumen_load_percentage").state) == 50.0
    assert float(hass.states.get("sensor.lumen_home_consumption_today_calculated").state) == 9.5

    # Off-grid (status 64) uses power_to_eps instead of home_consumption.
    coordinator.data["status"] = 64
    coordinator.data["power_to_eps"] = 1000
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.lumen_load_percentage").state) == 20.0
