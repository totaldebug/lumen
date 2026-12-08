"""Tests for the Lumen config flow."""

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.lumen.config_flow import CannotConnect
from custom_components.lumen.const import (
    CONF_CONNECTION_RETRIES,
    CONF_DONGLE_SERIAL,
    CONF_MODE,
    CONF_POLL_INTERVAL,
    CONF_REGISTER_BLOCK_SIZE,
    CONF_SERIAL,
    DOMAIN,
    MODE_CLIENT,
    MODE_SERVER,
)

USER_INPUT = {
    CONF_NAME: "Lumen",
    CONF_HOST: "1.2.3.4",
    CONF_PORT: 8000,
    CONF_MODE: MODE_CLIENT,
    CONF_DONGLE_SERIAL: "BA12345678",
    CONF_SERIAL: "1234567890",
}


async def test_user_flow_client_success(hass: HomeAssistant) -> None:
    """A valid client-mode submission creates an entry."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    with (
        patch("custom_components.lumen.config_flow._async_check_connection", return_value=None),
        patch("custom_components.lumen.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], dict(USER_INPUT))
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Lumen"
    assert result["data"][CONF_HOST] == "1.2.3.4"
    assert result["result"].unique_id == "BA12345678"


async def test_user_flow_cannot_connect(hass: HomeAssistant) -> None:
    """A failed reachability check shows an error and keeps the form open."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})

    with patch(
        "custom_components.lumen.config_flow._async_check_connection",
        side_effect=CannotConnect,
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], dict(USER_INPUT))

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_server_mode_skips_connection_check(hass: HomeAssistant) -> None:
    """Server mode does not attempt an outbound connection."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})

    server_input = {**USER_INPUT, CONF_MODE: MODE_SERVER}
    with (
        patch(
            "custom_components.lumen.config_flow._async_check_connection",
            side_effect=AssertionError("should not be called in server mode"),
        ),
        patch("custom_components.lumen.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], server_input)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_duplicate_dongle_aborts(hass: HomeAssistant) -> None:
    """Configuring the same dongle serial twice aborts the second flow."""
    with (
        patch("custom_components.lumen.config_flow._async_check_connection", return_value=None),
        patch("custom_components.lumen.async_setup_entry", return_value=True),
    ):
        first = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}, data=dict(USER_INPUT)
        )
        assert first["type"] is FlowResultType.CREATE_ENTRY

        second = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}, data=dict(USER_INPUT)
        )

    assert second["type"] is FlowResultType.ABORT
    assert second["reason"] == "already_configured"


async def test_options_flow_updates_entry_and_reloads(hass: HomeAssistant) -> None:
    """Options flow validates input, updates config entry data, and triggers a reload."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.lumen.const import (
        CONF_CONNECTION_RETRIES,
        CONF_POLL_INTERVAL,
        CONF_REGISTER_BLOCK_SIZE,
    )

    entry = MockConfigEntry(domain=DOMAIN, title="Lumen", unique_id="BA12345678", data=dict(USER_INPUT))
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    updated = {
        CONF_HOST: "10.0.0.5",
        CONF_PORT: 8000,
        CONF_MODE: MODE_CLIENT,
        CONF_DONGLE_SERIAL: "BA12345678",
        CONF_SERIAL: "1234567890",
        CONF_POLL_INTERVAL: 15,
        CONF_REGISTER_BLOCK_SIZE: 125,
        CONF_CONNECTION_RETRIES: 4,
    }
    with (
        patch("custom_components.lumen.config_flow._async_check_connection", return_value=None),
        patch.object(hass.config_entries, "async_reload", return_value=True) as mock_reload,
    ):
        result = await hass.config_entries.options.async_configure(result["flow_id"], updated)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_HOST] == "10.0.0.5"
    assert entry.data[CONF_POLL_INTERVAL] == 15
    assert entry.data[CONF_REGISTER_BLOCK_SIZE] == 125
    assert entry.data[CONF_CONNECTION_RETRIES] == 4
    mock_reload.assert_awaited_once_with(entry.entry_id)


async def test_options_flow_invalid_serial_and_cannot_connect(hass: HomeAssistant) -> None:
    """Options flow reports invalid_serial and cannot_connect errors."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.lumen.const import (
        CONF_CONNECTION_RETRIES,
        CONF_POLL_INTERVAL,
        CONF_REGISTER_BLOCK_SIZE,
    )

    entry = MockConfigEntry(domain=DOMAIN, title="Lumen", unique_id="BA12345678", data=dict(USER_INPUT))
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    bad_serial = {
        CONF_HOST: "1.2.3.4",
        CONF_PORT: 8000,
        CONF_MODE: MODE_CLIENT,
        CONF_DONGLE_SERIAL: "SHORT",
        CONF_SERIAL: "1234567890",
        CONF_POLL_INTERVAL: 30,
        CONF_REGISTER_BLOCK_SIZE: 40,
        CONF_CONNECTION_RETRIES: 3,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], bad_serial)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_serial"}

    valid_serial = {**bad_serial, CONF_DONGLE_SERIAL: "BA12345678"}
    with patch("custom_components.lumen.config_flow._async_check_connection", side_effect=CannotConnect):
        result = await hass.config_entries.options.async_configure(result["flow_id"], valid_serial)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_flow_updates_entry_and_reloads(hass: HomeAssistant) -> None:
    """Options flow validates input, updates config entry data, and triggers a reload."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.lumen.const import (
        CONF_CONNECTION_RETRIES,
        CONF_POLL_INTERVAL,
        CONF_REGISTER_BLOCK_SIZE,
    )

    entry = MockConfigEntry(domain=DOMAIN, title="Lumen", unique_id="BA12345678", data=dict(USER_INPUT))
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    updated = {
        CONF_HOST: "10.0.0.5",
        CONF_PORT: 8000,
        CONF_MODE: MODE_CLIENT,
        CONF_DONGLE_SERIAL: "BA12345678",
        CONF_SERIAL: "1234567890",
        CONF_POLL_INTERVAL: 15,
        CONF_REGISTER_BLOCK_SIZE: 125,
        CONF_CONNECTION_RETRIES: 4,
    }
    with (
        patch("custom_components.lumen.config_flow._async_check_connection", return_value=None),
        patch.object(hass.config_entries, "async_reload", return_value=True) as mock_reload,
    ):
        result = await hass.config_entries.options.async_configure(result["flow_id"], updated)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_HOST] == "10.0.0.5"
    assert entry.data[CONF_POLL_INTERVAL] == 15
    assert entry.data[CONF_REGISTER_BLOCK_SIZE] == 125
    assert entry.data[CONF_CONNECTION_RETRIES] == 4
    mock_reload.assert_awaited_once_with(entry.entry_id)


async def test_options_flow_invalid_serial_and_cannot_connect(hass: HomeAssistant) -> None:
    """Options flow reports invalid_serial and cannot_connect errors."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.lumen.const import (
        CONF_CONNECTION_RETRIES,
        CONF_POLL_INTERVAL,
        CONF_REGISTER_BLOCK_SIZE,
    )

    entry = MockConfigEntry(domain=DOMAIN, title="Lumen", unique_id="BA12345678", data=dict(USER_INPUT))
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    bad_serial = {
        CONF_HOST: "1.2.3.4",
        CONF_PORT: 8000,
        CONF_MODE: MODE_CLIENT,
        CONF_DONGLE_SERIAL: "SHORT",
        CONF_SERIAL: "1234567890",
        CONF_POLL_INTERVAL: 30,
        CONF_REGISTER_BLOCK_SIZE: 40,
        CONF_CONNECTION_RETRIES: 3,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], bad_serial)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_serial"}

    valid_serial = {**bad_serial, CONF_DONGLE_SERIAL: "BA12345678"}
    with patch("custom_components.lumen.config_flow._async_check_connection", side_effect=CannotConnect):
        result = await hass.config_entries.options.async_configure(result["flow_id"], valid_serial)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
