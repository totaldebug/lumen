"""Tests for the Lumen button platform."""

import pytest
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from luxmodbus import BUTTON_REGISTERS
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.const import CONF_DONGLE_SERIAL, CONF_MODE, CONF_SERIAL, DOMAIN, MODE_CLIENT
from custom_components.lumen.coordinator import LumenCoordinator

from .fake_transport import FakeTransport


async def test_button_reboot_sets_bit_7_preserving_siblings(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Pressing Reboot Inverter sets bit 7 on hold register 11 via read-modify-write."""
    coordinator = setup_lumen.runtime_data
    before = coordinator.raw_hold(11)
    assert before is not None

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.lumen_reboot_inverter"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert coordinator.raw_hold(11) == (before | (1 << 7))


async def test_button_clear_detected_phases_writes_zero(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Pressing Clear Detected Phases writes 0 to hold register 113."""
    coordinator = setup_lumen.runtime_data
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.lumen_clear_detected_phases"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert coordinator.raw_hold(113) == 0


async def test_button_clear_parallel_alarm_writes_one(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Pressing Clear Parallel Alarm writes 1 to hold register 114."""
    coordinator = setup_lumen.runtime_data
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.lumen_clear_parallel_alarm"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert coordinator.raw_hold(114) == 1


async def test_button_reset_g100_lockout_sets_bit_0(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Pressing Reset G100 Lockout sets bit 0 on hold register 231."""
    coordinator = setup_lumen.runtime_data
    before = coordinator.raw_hold(231)
    assert before is not None
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.lumen_reset_g100_lockout"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert coordinator.raw_hold(231) == (before | 1)


async def test_button_refuses_unread_register_when_needs_current(hass: HomeAssistant) -> None:
    """A read-modify-write button fails safely if its hold register has not been read yet."""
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
        },
    )
    entry.add_to_hass(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=b"BA12345678", inverter_serial=b"1234567890"
    )
    await coordinator.async_setup()

    reboot = next(b for b in BUTTON_REGISTERS if b.key == "reboot_inverter")
    with pytest.raises(HomeAssistantError, match="has not been read"):
        await coordinator.async_press_button(reboot)

    await coordinator.async_shutdown()
