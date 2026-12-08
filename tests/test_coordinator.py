"""Tests for the Lumen coordinator."""

from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from luxmodbus import DeviceFunction
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.const import (
    CONF_DONGLE_SERIAL,
    CONF_MODE,
    CONF_SERIAL,
    DOMAIN,
    MODE_CLIENT,
    MODE_SERVER,
)
from custom_components.lumen.coordinator import LumenCoordinator

from .fake_transport import FakeTransport, build_read_response

DONGLE = b"BA12345678"
SERIAL = b"1234567890"


def _entry(hass: HomeAssistant, mode: str = MODE_CLIENT) -> MockConfigEntry:
    """Add and return a config entry for the coordinator under test."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Lumen",
        unique_id=DONGLE.decode(),
        data={
            CONF_NAME: "Lumen",
            CONF_HOST: "1.2.3.4",
            CONF_PORT: 8000,
            CONF_MODE: mode,
            CONF_DONGLE_SERIAL: DONGLE.decode(),
            CONF_SERIAL: SERIAL.decode(),
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_client_mode_polls_and_decodes(hass: HomeAssistant) -> None:
    """Client mode sends read requests and decodes the responses."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # FakeTransport returns each register's address as its raw value.
    assert coordinator.data["pv1_voltage"] == 0.1  # input addr 1 * 0.1
    assert coordinator.data["battery_voltage"] == 0.4  # input addr 4 * 0.1
    assert coordinator.data["grid_frequency"] == 0.15  # input addr 15 * 0.01
    assert coordinator.data["system_charge_rate"] == 64  # hold addr 64
    assert coordinator.data["eps_enable"] is True  # reg 21 == 0b10101 -> bit 0 set
    assert coordinator.data["ac_charge_enable"] is False  # reg 21 bit 7 clear
    # Six input blocks (0-239) + seven hold blocks (0-279).
    assert len(transport.sent) == 13

    await coordinator.async_shutdown()


async def test_polls_extended_hold_range(hass: HomeAssistant) -> None:
    """Hold registers above 119 (added from spec Table 8) are now polled and decoded."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # FakeTransport returns each register's address as its raw value.
    assert coordinator.data["float_charge_voltage"] == 14.4  # hold addr 144 * 0.1
    assert coordinator.data["smart_load_on_voltage"] == 21.3  # hold addr 213 * 0.1
    assert coordinator.raw_hold(256) == 256  # generator schedule time in the 240-279 block

    await coordinator.async_shutdown()


class DroppingTransport(FakeTransport):
    """Like FakeTransport but silently drops the response for one hold block.

    Models the real dongle dropping a pipelined request: the block that never
    answers must not stall the rest of the poll (blocks are polled one at a time).
    """

    def __init__(self, drop_hold_start: int) -> None:
        super().__init__()
        self._drop = drop_hold_start

    async def send(self, frame: bytes) -> None:
        from luxmodbus import Frame

        self.sent.append(frame)
        inner = Frame.decode(frame).data
        function = inner[1]
        if function not in (DeviceFunction.READ_INPUT, DeviceFunction.READ_HOLD):
            return
        start = int.from_bytes(inner[12:14], "little")
        if function == DeviceFunction.READ_HOLD and start == self._drop:
            return  # drop this block's response
        serial = inner[2:12]
        raw_values = [start + offset for offset in range(40)]
        self._emit_frame(build_read_response(Frame.decode(frame).dongle_serial, serial, function, start, raw_values))


async def test_dropped_block_does_not_stall_poll(hass: HomeAssistant, monkeypatch) -> None:
    """A hold block that never responds still lets every other block decode."""
    from custom_components.lumen import coordinator as coordinator_module

    monkeypatch.setattr(coordinator_module, "POLL_BLOCK_TIMEOUT", 0.05)
    entry = _entry(hass)
    transport = DroppingTransport(drop_hold_start=120)
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # The dropped 120-159 block is absent...
    assert coordinator.raw_hold(144) is None
    # ...but blocks polled after it still arrive (would be lost under a batched poll).
    assert coordinator.raw_hold(160) == 160
    assert coordinator.raw_hold(256) == 256
    assert coordinator.data["battery_voltage"] == 0.4  # input block still decoded
    # All 13 blocks are still sent even though one never answered.
    assert len(transport.sent) == 13

    await coordinator.async_shutdown()


async def test_discovery_records_unmapped(hass: HomeAssistant) -> None:
    """Addresses polled but absent from the map are recorded for discovery."""
    entry = _entry(hass)
    coordinator = LumenCoordinator(
        hass, entry, FakeTransport(), client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    assert coordinator.discovery.count() > 0
    await coordinator.async_shutdown()


async def test_server_mode_push(hass: HomeAssistant) -> None:
    """Server mode decodes frames pushed by the dongle."""
    entry = _entry(hass, mode=MODE_SERVER)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=False, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()  # no data yet
    assert coordinator.data == {}

    transport._emit_frame(build_read_response(DONGLE, SERIAL, DeviceFunction.READ_INPUT, 0, [0, 25, 0, 0, 53]))
    assert coordinator.data["battery_voltage"] == 5.3  # addr 4 = 53 * 0.1

    await coordinator.async_shutdown()


async def test_serial_number_decodes_as_string(hass: HomeAssistant) -> None:
    """The ASCII serial register (115-119) decodes to a string in coordinator data."""
    entry = _entry(hass, mode=MODE_SERVER)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=False, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    serial_words = [0x3033, 0x3233, 0x3533, 0x3130, 0x3730]
    transport._emit_frame(build_read_response(DONGLE, SERIAL, DeviceFunction.READ_INPUT, 115, serial_words))
    assert coordinator.data["serial_number"] == "3032350107"

    await coordinator.async_shutdown()


async def test_hold_register_polling_cadence(hass: HomeAssistant) -> None:
    """Hold registers are polled on poll 1, skipped for 5 cycles, then polled again."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()

    # Poll 1: 6 input + 7 hold = 13 frames.
    await coordinator.async_refresh()
    assert len(transport.sent) == 13
    assert coordinator.hold_poll_count == 1

    # Polls 2-6 (next 5 polls): input only (6 frames each).
    for _ in range(5):
        transport.sent.clear()
        await coordinator.async_refresh()
        assert len(transport.sent) == 6
    assert coordinator.hold_poll_count == 1

    # Poll 7: hold registers are due again (13 frames).
    transport.sent.clear()
    await coordinator.async_refresh()
    assert len(transport.sent) == 13
    assert coordinator.hold_poll_count == 2

    await coordinator.async_shutdown()


async def test_block_size_125_polls_fewer_blocks(hass: HomeAssistant) -> None:
    """Configuring block_size=125 partitions input (0-239) and hold (0-279) into 5 blocks total."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=True,
        dongle_serial=DONGLE,
        inverter_serial=SERIAL,
        block_size=125,
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # 2 input blocks (0..124, 125..239) + 3 hold blocks (0..124, 125..249, 250..279) = 5.
    assert len(transport.sent) == 5
    assert coordinator.data["pv1_voltage"] == 0.1
    assert coordinator.data["system_charge_rate"] == 64
    assert coordinator.raw_hold(256) == 256

    await coordinator.async_shutdown()


async def test_corrupt_hold_frame_rejected(hass: HomeAssistant) -> None:
    """A hold block with an invalid packed HH:MM time is rejected without clobbering cached values."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    assert coordinator.raw_hold(64) == 64

    # Inject a corrupt 40-79 hold block where reg 68 (AC charge start) has hour=25.
    corrupt_values = [40 + offset for offset in range(40)]
    corrupt_values[64 - 40] = 99
    corrupt_values[68 - 40] = 25 | (30 << 8)
    transport._emit_frame(build_read_response(DONGLE, SERIAL, DeviceFunction.READ_HOLD, 40, corrupt_values))

    assert coordinator.rejected_corrupt_frames == 1
    assert coordinator.raw_hold(64) == 64  # Known-good value preserved.

    await coordinator.async_shutdown()


async def test_transient_failure_uses_cache_then_enters_recovery(hass: HomeAssistant) -> None:
    """Up to 2 consecutive failures serve cached data; the 3rd fails and enters recovery mode."""
    from datetime import timedelta

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL, poll_interval=30
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True

    # Simulate disconnect: first 2 failures use cache and keep last_update_success True.
    await transport.close()
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.failed_updates == 1
    assert coordinator.is_recovering is False

    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.failed_updates == 2
    assert coordinator.is_recovering is False

    # 3rd failure exceeds grace window -> UpdateFailed + enters recovery mode (15s interval).
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False
    assert coordinator.failed_updates == 3
    assert coordinator.is_recovering is True
    assert coordinator.update_interval == timedelta(seconds=15)

    # Reconnect: next poll recovers and restores the 30s interval.
    await transport.connect()
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.failed_updates == 0
    assert coordinator.is_recovering is False
    assert coordinator.update_interval == timedelta(seconds=30)

    await coordinator.async_shutdown()


async def test_write_rejected_by_modbus_exception_does_not_retry(hass: HomeAssistant) -> None:
    """A Modbus exception (0x86) fails immediately without retrying."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from luxmodbus import Frame

    from .fake_transport import build_error_response

    class RejectingTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            request = Frame.decode(frame)
            if request.data[1] == DeviceFunction.WRITE_SINGLE:
                self.sent.append(frame)
                reg = int.from_bytes(request.data[12:14], "little")
                self._emit_frame(
                    build_error_response(request.dongle_serial, request.data[2:12], DeviceFunction.WRITE_SINGLE, reg, 3)
                )
                return
            await super().send(frame)

    entry = _entry(hass)
    transport = RejectingTransport()
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=True,
        dongle_serial=DONGLE,
        inverter_serial=SERIAL,
        connection_retries=3,
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    transport.sent.clear()

    with pytest.raises(HomeAssistantError, match="illegal data value"):
        await coordinator.async_write_register(64, 999)

    # Must not retry after an explicit inverter refusal.
    assert len(transport.sent) == 1
    await coordinator.async_shutdown()


async def test_write_timeout_retries_then_raises(hass: HomeAssistant, monkeypatch) -> None:
    """A write with no ACK retries connection_retries times before raising."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from luxmodbus import Frame

    from custom_components.lumen import coordinator as coordinator_module

    monkeypatch.setattr(coordinator_module, "WRITE_ACK_TIMEOUT", 0.02)
    monkeypatch.setattr(coordinator_module, "WRITE_RETRY_DELAY", 0.01)

    class SilentWriteTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            request = Frame.decode(frame)
            if request.data[1] == DeviceFunction.WRITE_SINGLE:
                self.sent.append(frame)
                return  # drop ACK
            await super().send(frame)

    entry = _entry(hass)
    transport = SilentWriteTransport()
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=True,
        dongle_serial=DONGLE,
        inverter_serial=SERIAL,
        connection_retries=2,
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    transport.sent.clear()

    with pytest.raises(HomeAssistantError, match="failed to confirm write"):
        await coordinator.async_write_register(64, 50)

    assert len(transport.sent) == 2
    await coordinator.async_shutdown()


async def test_read_modify_write_refuses_unread_register(hass: HomeAssistant, monkeypatch) -> None:
    """Flag and select writes fail safely if their hold register cannot be freshly read."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from luxmodbus import FLAG_REGISTERS, SELECT_REGISTERS

    import custom_components.lumen.coordinator as coord_mod

    monkeypatch.setattr(coord_mod, "POLL_BLOCK_TIMEOUT", 0.05)

    class SilentTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            self.sent.append(frame)

    entry = _entry(hass)
    transport = SilentTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()

    flag_reg = FLAG_REGISTERS[0]
    with pytest.raises(HomeAssistantError, match="failed to read current value"):
        await coordinator.async_set_flag(flag_reg.address, flag_reg.flags[0], True)

    select_reg = SELECT_REGISTERS[0]
    with pytest.raises(HomeAssistantError, match="failed to read current value"):
        await coordinator.async_set_select(select_reg, select_reg.options[0])

    await coordinator.async_shutdown()


async def test_concurrent_flag_writes_serialized(hass: HomeAssistant) -> None:
    """Two concurrent flag writes on the same register both persist without clobbering."""
    import asyncio

    from luxmodbus import FLAG_REGISTERS

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    reg21 = next(fr for fr in FLAG_REGISTERS if fr.address == 21)
    flag_a = next(f for f in reg21.flags if f.key == "ac_charge_enable")
    flag_b = next(f for f in reg21.flags if f.key == "forced_discharge_enable")

    await asyncio.gather(
        coordinator.async_set_flag(21, flag_a, True),
        coordinator.async_set_flag(21, flag_b, True),
    )

    assert coordinator.data["ac_charge_enable"] is True
    assert coordinator.data["forced_discharge_enable"] is True

    await coordinator.async_shutdown()


async def test_entity_fingerprint_skips_redundant_state_writes(hass: HomeAssistant, monkeypatch) -> None:
    """LumenEntity skips async_write_ha_state when its value and availability did not change."""
    from custom_components.lumen.sensor import SENSOR_DESCRIPTIONS, LumenSensor

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "pv1_voltage")
    sensor = LumenSensor(coordinator, desc)
    writes = 0

    def _count_write() -> None:
        nonlocal writes
        writes += 1

    monkeypatch.setattr(sensor, "async_write_ha_state", _count_write)

    sensor._handle_coordinator_update()
    assert writes == 1

    # Same value -> skipped.
    sensor._handle_coordinator_update()
    assert writes == 1

    # Different value -> writes again.
    coordinator.data["pv1_voltage"] = 99.9
    sensor._handle_coordinator_update()
    assert writes == 2

    await coordinator.async_shutdown()


async def test_hold_register_polling_cadence(hass: HomeAssistant) -> None:
    """Hold registers are polled on poll 1, skipped for 5 cycles, then polled again."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()

    # Poll 1: 6 input + 7 hold = 13 frames.
    await coordinator.async_refresh()
    assert len(transport.sent) == 13
    assert coordinator.hold_poll_count == 1

    # Polls 2-6 (next 5 polls): input only (6 frames each).
    for _ in range(5):
        transport.sent.clear()
        await coordinator.async_refresh()
        assert len(transport.sent) == 6
    assert coordinator.hold_poll_count == 1

    # Poll 7: hold registers are due again (13 frames).
    transport.sent.clear()
    await coordinator.async_refresh()
    assert len(transport.sent) == 13
    assert coordinator.hold_poll_count == 2

    await coordinator.async_shutdown()


async def test_block_size_125_polls_fewer_blocks(hass: HomeAssistant) -> None:
    """Configuring block_size=125 partitions input (0-239) and hold (0-279) into 5 blocks total."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=True,
        dongle_serial=DONGLE,
        inverter_serial=SERIAL,
        block_size=125,
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # 2 input blocks (0..124, 125..239) + 3 hold blocks (0..124, 125..249, 250..279) = 5.
    assert len(transport.sent) == 5
    assert coordinator.data["pv1_voltage"] == 0.1
    assert coordinator.data["system_charge_rate"] == 64
    assert coordinator.raw_hold(256) == 256

    await coordinator.async_shutdown()


async def test_corrupt_hold_frame_rejected(hass: HomeAssistant) -> None:
    """A hold block with an invalid packed HH:MM time is rejected without clobbering cached values."""
    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    assert coordinator.raw_hold(64) == 64

    # Inject a corrupt 40-79 hold block where reg 68 (AC charge start) has hour=25.
    corrupt_values = [40 + offset for offset in range(40)]
    corrupt_values[64 - 40] = 99
    corrupt_values[68 - 40] = 25 | (30 << 8)
    transport._emit_frame(build_read_response(DONGLE, SERIAL, DeviceFunction.READ_HOLD, 40, corrupt_values))

    assert coordinator.rejected_corrupt_frames == 1
    assert coordinator.raw_hold(64) == 64  # Known-good value preserved.

    await coordinator.async_shutdown()


async def test_transient_failure_uses_cache_then_enters_recovery(hass: HomeAssistant) -> None:
    """Up to 2 consecutive failures serve cached data; the 3rd fails and enters recovery mode."""
    from datetime import timedelta

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL, poll_interval=30
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True

    # Simulate disconnect: first 2 failures use cache and keep last_update_success True.
    await transport.close()
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.failed_updates == 1
    assert coordinator.is_recovering is False

    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.failed_updates == 2
    assert coordinator.is_recovering is False

    # 3rd failure exceeds grace window -> UpdateFailed + enters recovery mode (15s interval).
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False
    assert coordinator.failed_updates == 3
    assert coordinator.is_recovering is True
    assert coordinator.update_interval == timedelta(seconds=15)

    # Reconnect: next poll recovers and restores the 30s interval.
    await transport.connect()
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.failed_updates == 0
    assert coordinator.is_recovering is False
    assert coordinator.update_interval == timedelta(seconds=30)

    await coordinator.async_shutdown()


async def test_write_rejected_by_modbus_exception_does_not_retry(hass: HomeAssistant) -> None:
    """A Modbus exception (0x86) fails immediately without retrying."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from luxmodbus import Frame

    from .fake_transport import build_error_response

    class RejectingTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            request = Frame.decode(frame)
            if request.data[1] == DeviceFunction.WRITE_SINGLE:
                self.sent.append(frame)
                reg = int.from_bytes(request.data[12:14], "little")
                self._emit_frame(
                    build_error_response(request.dongle_serial, request.data[2:12], DeviceFunction.WRITE_SINGLE, reg, 3)
                )
                return
            await super().send(frame)

    entry = _entry(hass)
    transport = RejectingTransport()
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=True,
        dongle_serial=DONGLE,
        inverter_serial=SERIAL,
        connection_retries=3,
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    transport.sent.clear()

    with pytest.raises(HomeAssistantError, match="illegal data value"):
        await coordinator.async_write_register(64, 999)

    # Must not retry after an explicit inverter refusal.
    assert len(transport.sent) == 1
    await coordinator.async_shutdown()


async def test_write_timeout_retries_then_raises(hass: HomeAssistant, monkeypatch) -> None:
    """A write with no ACK retries connection_retries times before raising."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from luxmodbus import Frame

    from custom_components.lumen import coordinator as coordinator_module

    monkeypatch.setattr(coordinator_module, "WRITE_ACK_TIMEOUT", 0.02)
    monkeypatch.setattr(coordinator_module, "WRITE_RETRY_DELAY", 0.01)

    class SilentWriteTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            request = Frame.decode(frame)
            if request.data[1] == DeviceFunction.WRITE_SINGLE:
                self.sent.append(frame)
                return  # drop ACK
            await super().send(frame)

    entry = _entry(hass)
    transport = SilentWriteTransport()
    coordinator = LumenCoordinator(
        hass,
        entry,
        transport,
        client_mode=True,
        dongle_serial=DONGLE,
        inverter_serial=SERIAL,
        connection_retries=2,
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()
    transport.sent.clear()

    with pytest.raises(HomeAssistantError, match="failed to confirm write"):
        await coordinator.async_write_register(64, 50)

    assert len(transport.sent) == 2
    await coordinator.async_shutdown()


async def test_read_modify_write_refuses_unread_register(hass: HomeAssistant, monkeypatch) -> None:
    """Flag and select writes fail safely if their hold register cannot be freshly read."""
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from luxmodbus import FLAG_REGISTERS, SELECT_REGISTERS

    import custom_components.lumen.coordinator as coord_mod

    monkeypatch.setattr(coord_mod, "POLL_BLOCK_TIMEOUT", 0.05)

    class SilentTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            self.sent.append(frame)

    entry = _entry(hass)
    transport = SilentTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()

    flag_reg = FLAG_REGISTERS[0]
    with pytest.raises(HomeAssistantError, match="failed to read current value"):
        await coordinator.async_set_flag(flag_reg.address, flag_reg.flags[0], True)

    select_reg = SELECT_REGISTERS[0]
    with pytest.raises(HomeAssistantError, match="failed to read current value"):
        await coordinator.async_set_select(select_reg, select_reg.options[0])

    await coordinator.async_shutdown()


async def test_concurrent_flag_writes_serialized(hass: HomeAssistant) -> None:
    """Two concurrent flag writes on the same register both persist without clobbering."""
    import asyncio

    from luxmodbus import FLAG_REGISTERS

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    reg21 = next(fr for fr in FLAG_REGISTERS if fr.address == 21)
    flag_a = next(f for f in reg21.flags if f.key == "ac_charge_enable")
    flag_b = next(f for f in reg21.flags if f.key == "forced_discharge_enable")

    await asyncio.gather(
        coordinator.async_set_flag(21, flag_a, True),
        coordinator.async_set_flag(21, flag_b, True),
    )

    assert coordinator.data["ac_charge_enable"] is True
    assert coordinator.data["forced_discharge_enable"] is True

    await coordinator.async_shutdown()


async def test_entity_fingerprint_skips_redundant_state_writes(hass: HomeAssistant, monkeypatch) -> None:
    """LumenEntity skips async_write_ha_state when its value and availability did not change."""
    from custom_components.lumen.sensor import SENSOR_DESCRIPTIONS, LumenSensor

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "pv1_voltage")
    sensor = LumenSensor(coordinator, desc)
    writes = 0

    def _count_write() -> None:
        nonlocal writes
        writes += 1

    monkeypatch.setattr(sensor, "async_write_ha_state", _count_write)

    sensor._handle_coordinator_update()
    assert writes == 1

    # Same value -> skipped.
    sensor._handle_coordinator_update()
    assert writes == 1

    # Different value -> writes again.
    coordinator.data["pv1_voltage"] = 99.9
    sensor._handle_coordinator_update()
    assert writes == 2

    await coordinator.async_shutdown()


async def test_write_waits_for_ack_and_rereads_hold_block(hass: HomeAssistant) -> None:
    """A confirmed write re-reads only its hold block and updates sibling registers."""
    from luxmodbus import Frame

    class SiblingUpdatingTransport(FakeTransport):
        async def send(self, frame: bytes) -> None:
            request = Frame.decode(frame)
            if request.data[1] == DeviceFunction.WRITE_SINGLE:
                # Simulate the inverter updating a sibling register (65) when 64 is written.
                self._written_holds[65] = 99
            await super().send(frame)

    entry = _entry(hass)
    transport = SiblingUpdatingTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    transport.sent.clear()
    await coordinator.async_write_register(64, 50)

    # Exactly 2 frames: WRITE_SINGLE(64) + READ_HOLD(40, 40) for the affected block.
    assert len(transport.sent) == 2
    assert coordinator.raw_hold(64) == 50
    assert coordinator.raw_hold(65) == 99

    await coordinator.async_shutdown()


async def test_heartbeat_frame_is_echoed(hass: HomeAssistant) -> None:
    """Incoming TcpFunction.HEARTBEAT frames are echoed back over the transport."""
    from luxmodbus import Frame, TcpFunction

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=False, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()

    heartbeat = Frame(tcp_function=TcpFunction.HEARTBEAT, dongle_serial=DONGLE, data=b"\x00").encode()
    transport._emit_frame(heartbeat)
    await hass.async_block_till_done()

    assert heartbeat in transport.sent
    await coordinator.async_shutdown()


async def test_fresh_read_before_modify_preserves_external_bits(hass: HomeAssistant) -> None:
    """async_set_flag reads fresh register state from the inverter rather than using stale cache."""
    from luxmodbus import FLAG_REGISTERS

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # Simulate an external change on the inverter (bit 15 set) that is not in coordinator cache.
    transport._written_holds[21] = (1 << 15) | (1 << 0)
    reg21 = next(fr for fr in FLAG_REGISTERS if fr.address == 21)
    ac_flag = next(f for f in reg21.flags if f.key == "ac_charge_enable")

    await coordinator.async_set_flag(21, ac_flag, True)
    assert coordinator.raw_hold(21) == ((1 << 15) | (1 << 0) | (1 << 7))
    await coordinator.async_shutdown()


async def test_byte_register_write_preserves_other_byte(hass: HomeAssistant) -> None:
    """Writing Fan 1 Max Speed (HOLD 178 low byte) preserves Fan 2 Max Speed (high byte)."""
    from luxmodbus import find_hold

    entry = _entry(hass)
    transport = FakeTransport()
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    transport._written_holds[178] = (120 << 8) | 100  # fan2=60%, fan1=50%

    fan1 = find_hold("fan1_max_speed")
    assert fan1 is not None
    await coordinator.async_set_byte_register(fan1, 80.0)
    assert coordinator.raw_hold(178) == (120 << 8) | 160
    assert coordinator.data["fan1_max_speed"] == 80.0
    assert coordinator.data["fan2_max_speed"] == 60.0
    await coordinator.async_shutdown()


async def test_model_aware_bms_scaling_in_coordinator(hass: HomeAssistant) -> None:
    """Coordinator applies 0.01 A BMS limit scaling for legacy models (e.g. AAAA)."""
    entry = _entry(hass)
    transport = FakeTransport()
    # Set hold 7-8 to "AAAA" (0x4141, 0x4141)
    transport._written_holds[7] = 0x4141
    transport._written_holds[8] = 0x4141
    coordinator = LumenCoordinator(
        hass, entry, transport, client_mode=True, dongle_serial=DONGLE, inverter_serial=SERIAL
    )
    await coordinator.async_setup()
    await coordinator.async_refresh()

    # FakeTransport returns address as raw value -> input 81 = 81, input 82 = 82.
    # For AAAA (legacy), scale is 0.01 A -> 0.81 A and 0.82 A.
    assert coordinator.data["bms_limit_charge"] == 0.81
    assert coordinator.data["bms_limit_discharge"] == 0.82
    await coordinator.async_shutdown()
