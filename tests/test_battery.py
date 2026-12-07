"""Tests for per-battery BMS 5000+ polling and dynamic sub-device creation."""

from unittest.mock import patch

from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from luxmodbus import (
    BATTERY_BLOCK_SIZE,
    BATTERY_INFO_REGISTER_COUNT,
    BATTERY_INFO_START_REGISTER,
    DeviceFunction,
    Frame,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.const import (
    CONF_BATTERY_ENTITIES,
    CONF_DONGLE_SERIAL,
    CONF_MODE,
    CONF_REGISTER_BLOCK_SIZE,
    CONF_SERIAL,
    DOMAIN,
    MODE_CLIENT,
)
from custom_components.lumen.diagnostics import async_get_config_entry_diagnostics

from .fake_transport import FakeTransport, build_read_response


def _encode_serial_words(serial: str) -> list[int]:
    raw = serial.encode("ascii").ljust(14, b"\x00")[:14]
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, 14, 2)]


class BatteryTransport(FakeTransport):
    """FakeTransport that also answers 5000+ battery block requests with a populated pack."""

    def __init__(self, serial: str = "BAT0000001") -> None:
        super().__init__()
        self._bat_serial = serial

    async def send(self, frame: bytes) -> None:
        request = Frame.decode(frame)
        inner = request.data
        function = inner[1]
        start = int.from_bytes(inner[12:14], "little")
        if function == DeviceFunction.READ_INPUT and start == BATTERY_INFO_START_REGISTER:
            self.sent.append(frame)
            values = [0] * BATTERY_INFO_REGISTER_COUNT
            if self._bat_serial:
                values[3] = 100  # capacity 100 Ah
                values[8] = 5320  # 53.20 V
                values[9] = 0xFFCE  # -5.0 A
                values[10] = (99 << 8) | 80  # SOH 99%, SOC 80%
                values[14] = 3350  # max cell 3.350 V
                values[15] = 3310  # min cell 3.310 V
                values[18] = (2 << 8) | 5  # fw 2.05
                for idx, word in enumerate(_encode_serial_words(self._bat_serial)):
                    values[19 + idx] = word
            self._emit_frame(
                build_read_response(
                    request.dongle_serial, inner[2:12], DeviceFunction.READ_INPUT, BATTERY_INFO_START_REGISTER, values
                )
            )
            return
        await super().send(frame)


async def test_battery_auto_discovery_creates_subdevice_and_sensors(hass: HomeAssistant) -> None:
    """Enabling battery_entities='auto' with block_size=125 creates per-battery sub-device & sensors."""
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
            CONF_REGISTER_BLOCK_SIZE: 125,
            CONF_BATTERY_ENTITIES: "auto",
        },
    )
    entry.add_to_hass(hass)

    with patch("custom_components.lumen.ClientTransport", return_value=BatteryTransport("BAT0000001")):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    inverter = dev_reg.async_get_device(identifiers={(DOMAIN, "1234567890")})
    battery = dev_reg.async_get_device(identifiers={(DOMAIN, "1234567890_battery_BAT0000001")})
    assert inverter is not None
    assert battery is not None
    assert battery.via_device_id == inverter.id

    assert float(hass.states.get("sensor.lumen_battery_bat0000001_soc").state) == 80.0
    assert float(hass.states.get("sensor.lumen_battery_bat0000001_voltage").state) == 53.2
    assert float(hass.states.get("sensor.lumen_battery_bat0000001_cell_voltage_difference").state) == 0.04
    assert hass.states.get("sensor.lumen_battery_bat0000001_firmware_version").state == "2.05"

    # Battery raw registers are included in diagnostics and did not pollute discovery.
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert "BAT0000001" in diag["registers"]["battery"]
    assert all(addr < BATTERY_INFO_START_REGISTER for _bank, addr in entry.runtime_data.discovery.unknown)


async def test_battery_empty_poll_backoff(hass: HomeAssistant) -> None:
    """Auto-discovered battery polling backs off after 5 consecutive empty 5000+ responses."""
    from custom_components.lumen.coordinator import LumenCoordinator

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
            CONF_REGISTER_BLOCK_SIZE: 125,
            CONF_BATTERY_ENTITIES: "auto",
        },
    )
    entry.add_to_hass(hass)
    transport = BatteryTransport(serial="")  # always returns empty 5000+ block
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=b"BA12345678", inverter_serial=b"1234567890"
    )
    await coordinator.async_setup()

    # First 5 polls each send a 5000+ request.
    for _ in range(5):
        transport.sent.clear()
        await coordinator.async_refresh()
        assert any(
            int.from_bytes(Frame.decode(f).data[12:14], "little") == BATTERY_INFO_START_REGISTER for f in transport.sent
        )

    # 6th poll skips the 5000+ block (backed off).
    transport.sent.clear()
    await coordinator.async_refresh()
    assert not any(
        int.from_bytes(Frame.decode(f).data[12:14], "little") == BATTERY_INFO_START_REGISTER for f in transport.sent
    )
    assert BATTERY_BLOCK_SIZE == 30

    await coordinator.async_shutdown()
