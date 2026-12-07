"""Tests for the Lumen time platform."""

from homeassistant.core import HomeAssistant
from luxmodbus import TIME_REGISTERS, RegisterBank
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.time import LumenTime

ENTITY = "time.lumen_ac_charge_start"


async def test_time_round_trips(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """Setting a time packs HH:MM into the register and reads back the same time."""
    assert hass.states.get(ENTITY).state == "00:00:00"

    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": ENTITY, "time": "09:45:00"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "09:45:00"


async def test_time_invalid_raw_is_none(hass: HomeAssistant, setup_lumen: MockConfigEntry) -> None:
    """An out-of-range packed time value decodes to None."""
    coordinator = setup_lumen.runtime_data
    reg = next(t for t in TIME_REGISTERS if t.key == "ac_charge_start")
    entity = LumenTime(coordinator, reg)
    coordinator._raw[RegisterBank.HOLD][reg.address] = 68  # hour=68
    assert entity.native_value is None
