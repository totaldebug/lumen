"""Tests for per-battery BMS 5000+ polling and dynamic sub-device creation."""

from datetime import UTC, datetime
from unittest.mock import patch

from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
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
    inverter = dev_reg.async_get_device_by_identifier((DOMAIN, "1234567890"), entry.entry_id)
    battery = dev_reg.async_get_device_by_identifier((DOMAIN, "1234567890_battery_BAT0000001"), entry.entry_id)
    assert inverter is not None
    assert battery is not None
    assert battery.via_device_id == inverter.id

    assert float(hass.states.get("sensor.lumen_battery_bat0000001_soc").state) == 80.0
    assert float(hass.states.get("sensor.lumen_battery_bat0000001_voltage").state) == 53.2
    assert float(hass.states.get("sensor.lumen_battery_bat0000001_cell_voltage_difference").state) == 0.04
    assert hass.states.get("sensor.lumen_battery_bat0000001_firmware_version").state == "2.05"
    last_seen_state = hass.states.get("sensor.lumen_battery_bat0000001_last_seen")
    assert last_seen_state is not None
    expected_last_seen = entry.runtime_data.battery_last_seen["BAT0000001"].replace(microsecond=0)
    assert datetime.fromisoformat(last_seen_state.state) == expected_last_seen

    ent_reg = er.async_get(hass)
    last_seen_entry = ent_reg.async_get("sensor.lumen_battery_bat0000001_last_seen")
    assert last_seen_entry is not None
    assert last_seen_entry.entity_category == EntityCategory.DIAGNOSTIC
    assert last_seen_entry.unique_id == "BA12345678_batt_BAT0000001_last_seen"

    # Battery raw registers and last_seen are included in diagnostics and did not pollute discovery.
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert "BAT0000001" in diag["registers"]["battery"]
    assert "BAT0000001" in diag["coordinator"]["battery_last_seen"]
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


class RotatingBatteryTransport(FakeTransport):
    """FakeTransport that returns a scripted sequence of 5000+ battery windows."""

    def __init__(self, windows: list[list[tuple[str, int]]]) -> None:
        super().__init__()
        self._windows = windows
        self._index = 0

    async def send(self, frame: bytes) -> None:
        request = Frame.decode(frame)
        inner = request.data
        function = inner[1]
        start = int.from_bytes(inner[12:14], "little")
        if function == DeviceFunction.READ_INPUT and start == BATTERY_INFO_START_REGISTER:
            self.sent.append(frame)
            values = [0] * BATTERY_INFO_REGISTER_COUNT
            window = self._windows[min(self._index, len(self._windows) - 1)]
            self._index += 1
            for slot, (serial, soc) in enumerate(window):
                base = slot * BATTERY_BLOCK_SIZE
                values[base + 3] = 100
                values[base + 8] = 5320
                values[base + 10] = (99 << 8) | soc
                for idx, word in enumerate(_encode_serial_words(serial)):
                    values[base + 19 + idx] = word
            self._emit_frame(
                build_read_response(
                    request.dongle_serial, inner[2:12], DeviceFunction.READ_INPUT, BATTERY_INFO_START_REGISTER, values
                )
            )
            return
        await super().send(frame)


async def test_battery_round_robin_caching_and_last_seen(hass: HomeAssistant) -> None:
    """Round-robin 5000+ polls retain all seen packs with per-pack last_seen timestamps."""
    t1 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 6, 1, 10, 1, 0, tzinfo=UTC)
    t3 = datetime(2026, 6, 1, 10, 2, 0, tzinfo=UTC)
    current_time = t1

    transport = RotatingBatteryTransport(
        [
            [("PACKA", 81), ("PACKB", 82), ("PACKC", 83), ("PACKD", 84)],
            [("PACKE", 85), ("PACKF", 86)],
            [("PACKA", 90), ("PACKB", 82)],
        ]
    )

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

    with (
        patch("custom_components.lumen.ClientTransport", return_value=transport),
        patch("custom_components.lumen.coordinator.dt_util.utcnow", side_effect=lambda: current_time),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        coordinator = entry.runtime_data
        assert set(coordinator.batteries) == {"PACKA", "PACKB", "PACKC", "PACKD"}
        assert coordinator.batteries["PACKA"]["soc"] == 81
        assert coordinator.battery_last_seen == {"PACKA": t1, "PACKB": t1, "PACKC": t1, "PACKD": t1}

        # Shallow copy check on battery_last_seen property.
        copy = coordinator.battery_last_seen
        copy["FAKE"] = t3
        assert "FAKE" not in coordinator.battery_last_seen

        # Poll 2: inverter rotates to PACK E and F; A..D must remain cached.
        current_time = t2
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        expected_all = {"PACKA", "PACKB", "PACKC", "PACKD", "PACKE", "PACKF"}
        assert set(coordinator.batteries) == expected_all
        assert set(coordinator.battery_raw_snapshot()) == expected_all
        assert coordinator.batteries["PACKA"]["soc"] == 81
        assert coordinator.batteries["PACKD"]["soc"] == 84
        assert coordinator.batteries["PACKE"]["soc"] == 85
        assert coordinator.batteries["PACKF"]["soc"] == 86
        assert coordinator.battery_last_seen == {
            "PACKA": t1,
            "PACKB": t1,
            "PACKC": t1,
            "PACKD": t1,
            "PACKE": t2,
            "PACKF": t2,
        }

        assert float(hass.states.get("sensor.lumen_battery_packa_soc").state) == 81.0
        assert float(hass.states.get("sensor.lumen_battery_packe_soc").state) == 85.0
        assert datetime.fromisoformat(hass.states.get("sensor.lumen_battery_packa_last_seen").state) == t1
        assert datetime.fromisoformat(hass.states.get("sensor.lumen_battery_packe_last_seen").state) == t2

        # Diagnostics includes all 6 packs and their last_seen ISO timestamps.
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert set(diag["registers"]["battery"]) == expected_all
        assert diag["coordinator"]["battery_last_seen"] == {
            "PACKA": t1.isoformat(),
            "PACKB": t1.isoformat(),
            "PACKC": t1.isoformat(),
            "PACKD": t1.isoformat(),
            "PACKE": t2.isoformat(),
            "PACKF": t2.isoformat(),
        }

        # Poll 3: PACK A rotates back in with updated SOC and timestamp.
        current_time = t3
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert set(coordinator.batteries) == expected_all
        assert coordinator.batteries["PACKA"]["soc"] == 90
        assert coordinator.battery_last_seen["PACKA"] == t3
        assert coordinator.battery_last_seen["PACKC"] == t1
        assert coordinator.battery_last_seen["PACKE"] == t2
        assert float(hass.states.get("sensor.lumen_battery_packa_soc").state) == 90.0
        assert datetime.fromisoformat(hass.states.get("sensor.lumen_battery_packa_last_seen").state) == t3
