"""Tests for the Lumen config flow."""

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from luxmodbus import ProbeResult
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.config_flow import CannotConnect
from custom_components.lumen.const import (
    CONF_BAUDRATE,
    CONF_CONNECTION_RETRIES,
    CONF_DONGLE_SERIAL,
    CONF_MODE,
    CONF_PARALLEL_GROUP,
    CONF_POLL_INTERVAL,
    CONF_REGISTER_BLOCK_SIZE,
    CONF_SERIAL,
    CONF_SERIAL_PORT,
    CONF_UNIT_ID,
    DEFAULT_MODBUS_RTU_DONGLE_SERIAL,
    DEFAULT_MODBUS_TCP_DONGLE_SERIAL,
    DOMAIN,
    MODE_CLIENT,
    MODE_MODBUS_RTU,
    MODE_MODBUS_TCP,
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


async def test_user_flow_client_auto_detects_serials(hass: HomeAssistant) -> None:
    """Leaving serials blank in client mode probes the dongle and fills them in."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})

    probe = ProbeResult(
        ok=True,
        dongle_serial="BA99887766",
        inverter_serial="5544332211",
        model="LXP 5K",
        firmware_version="FAAB-2122",
        error=None,
        raw_hex=None,
        protocol_version=2,
    )
    blank_serials = {
        CONF_NAME: "Lumen Auto",
        CONF_HOST: "1.2.3.4",
        CONF_PORT: 8000,
        CONF_MODE: MODE_CLIENT,
        CONF_DONGLE_SERIAL: "",
        CONF_SERIAL: "",
    }
    with (
        patch("custom_components.lumen.config_flow.probe_dongle", return_value=probe) as mock_probe,
        patch("custom_components.lumen.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], blank_serials)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DONGLE_SERIAL] == "BA99887766"
    assert result["data"][CONF_SERIAL] == "5544332211"
    assert result["result"].unique_id == "BA99887766"
    mock_probe.assert_awaited_once()


async def test_user_flow_modbus_tcp_auto_detect(hass: HomeAssistant) -> None:
    """Modbus TCP mode auto-detects the inverter serial and uses a non-colliding unique_id."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    probe = ProbeResult(
        ok=True,
        dongle_serial=None,
        inverter_serial="9988776655",
        model="LXP 5K",
        firmware_version="FAAB-2122",
        error=None,
        raw_hex=None,
        protocol_version=None,
    )
    modbus_input = {
        CONF_NAME: "Lumen Modbus",
        CONF_HOST: "10.0.0.20",
        CONF_PORT: 502,
        CONF_MODE: MODE_MODBUS_TCP,
        CONF_UNIT_ID: 2,
        CONF_PARALLEL_GROUP: "Main Stack",
    }
    with (
        patch("custom_components.lumen.config_flow.probe_modbus_tcp", return_value=probe) as mock_probe,
        patch("custom_components.lumen.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], modbus_input)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DONGLE_SERIAL] == DEFAULT_MODBUS_TCP_DONGLE_SERIAL
    assert result["data"][CONF_SERIAL] == "9988776655"
    assert result["data"][CONF_PARALLEL_GROUP] == "Main Stack"
    assert result["result"].unique_id == "modbus_tcp_9988776655"
    mock_probe.assert_awaited_once()


async def test_user_flow_modbus_rtu_auto_detect(hass: HomeAssistant) -> None:
    """Modbus RTU mode probes the serial port when inverter serial is blank."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    probe = ProbeResult(
        ok=True,
        dongle_serial=None,
        inverter_serial="1122334455",
        model="LXP 5K",
        firmware_version="FAAB-2122",
        error=None,
        raw_hex=None,
        protocol_version=None,
    )
    rtu_input = {
        CONF_NAME: "Lumen RTU",
        CONF_MODE: MODE_MODBUS_RTU,
        CONF_SERIAL_PORT: "/dev/ttyUSB0",
        CONF_BAUDRATE: 19200,
        CONF_UNIT_ID: 1,
    }
    with (
        patch("custom_components.lumen.config_flow.probe_modbus_rtu", return_value=probe) as mock_probe,
        patch("custom_components.lumen.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], rtu_input)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DONGLE_SERIAL] == DEFAULT_MODBUS_RTU_DONGLE_SERIAL
    assert result["data"][CONF_SERIAL] == "1122334455"
    assert result["result"].unique_id == "modbus_rtu_1122334455"
    mock_probe.assert_awaited_once()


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
        CONF_PARALLEL_GROUP: "Garage Stack",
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
    assert entry.data[CONF_PARALLEL_GROUP] == "Garage Stack"
    assert entry.data[CONF_POLL_INTERVAL] == 15
    assert entry.data[CONF_REGISTER_BLOCK_SIZE] == 125
    assert entry.data[CONF_CONNECTION_RETRIES] == 4
    mock_reload.assert_awaited_once_with(entry.entry_id)


async def test_options_flow_invalid_serial_and_cannot_connect(hass: HomeAssistant) -> None:
    """Options flow reports invalid_serial and cannot_connect errors."""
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
