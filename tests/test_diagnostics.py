"""Tests for the Lumen diagnostics platform."""

from homeassistant.components.diagnostics import REDACTED
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.const import CONF_DONGLE_SERIAL, CONF_SERIAL
from custom_components.lumen.diagnostics import async_get_config_entry_diagnostics


async def test_diagnostics_redacts_sensitive_fields_and_includes_registers(
    hass: HomeAssistant, setup_lumen: MockConfigEntry
) -> None:
    """Diagnostics redacts host/serials and dumps coordinator stats, registers, and discovery."""
    diag = await async_get_config_entry_diagnostics(hass, setup_lumen)

    entry_data = diag["entry"]["data"]
    assert entry_data[CONF_HOST] == REDACTED
    assert entry_data[CONF_DONGLE_SERIAL] == REDACTED
    assert entry_data[CONF_SERIAL] == REDACTED

    assert diag["coordinator"]["last_update_success"] is True
    assert diag["coordinator"]["poll_count"] >= 1
    assert diag["coordinator"]["hold_poll_count"] >= 1
    assert diag["coordinator"]["failed_updates"] == 0
    assert diag["coordinator"]["is_recovering"] is False

    assert "1" in diag["registers"]["input"]
    assert "64" in diag["registers"]["hold"]
    assert diag["discovery"]["unknown_count"] == len(diag["discovery"]["unknown"])
