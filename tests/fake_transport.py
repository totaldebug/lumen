"""A fake luxmodbus transport for tests — answers READ_INPUT, READ_HOLD, and WRITE_SINGLE requests."""

from __future__ import annotations

import struct

from luxmodbus import (
    SCHEDULE_7DAY_TIME_REGISTERS,
    TIME_REGISTERS,
    DataFrame,
    DeviceFunction,
    Frame,
    TcpFunction,
    Transport,
)

_TIME_ADDRESSES: frozenset[int] = frozenset(t.address for t in (*TIME_REGISTERS, *SCHEDULE_7DAY_TIME_REGISTERS))


def build_read_response(dongle: bytes, serial: bytes, function: int, start: int, raw_values: list[int]) -> bytes:
    """Build an encoded read response frame carrying ``raw_values``."""
    values = b"".join(struct.pack("<H", value & 0xFFFF) for value in raw_values)
    data = DataFrame(
        action=1,
        device_function=function,
        inverter_serial=serial,
        register=start,
        value=values,
        has_length_byte=True,
    ).encode()
    return Frame(tcp_function=TcpFunction.TRANSLATED_DATA, dongle_serial=dongle, data=data).encode()


def build_write_response(dongle: bytes, serial: bytes, register: int, value: int) -> bytes:
    """Build an encoded WRITE_SINGLE echo acknowledgement frame."""
    data = DataFrame.write_single(serial, register, value, action=1).encode()
    return Frame(tcp_function=TcpFunction.TRANSLATED_DATA, dongle_serial=dongle, data=data).encode()


def build_error_response(dongle: bytes, serial: bytes, function: int, register: int, exception_code: int) -> bytes:
    """Build an encoded Modbus exception response frame."""
    data = DataFrame(
        action=1,
        device_function=function | 0x80,
        inverter_serial=serial,
        register=register,
        value=bytes([exception_code]),
        has_length_byte=False,
    ).encode()
    return Frame(tcp_function=TcpFunction.TRANSLATED_DATA, dongle_serial=dongle, data=data).encode()


class FakeTransport(Transport):
    """Echoes reads with address-seeded values and acknowledges/persists single writes."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__()
        self._connected = False
        self.sent: list[bytes] = []
        self._written_holds: dict[int, int] = {}

    async def connect(self) -> None:
        self._connected = True

    async def close(self) -> None:
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def send(self, frame: bytes) -> None:
        self.sent.append(frame)
        request = Frame.decode(frame)
        if request.tcp_function != TcpFunction.TRANSLATED_DATA:
            return
        inner = request.data
        function = inner[1]
        serial = inner[2:12]
        start = int.from_bytes(inner[12:14], "little")

        if function == DeviceFunction.WRITE_SINGLE:
            value = int.from_bytes(inner[14:16], "little")
            self._written_holds[start] = value
            self._emit_frame(build_write_response(request.dongle_serial, serial, start, value))
            return

        if function not in (DeviceFunction.READ_INPUT, DeviceFunction.READ_HOLD):
            return

        count = int.from_bytes(inner[14:16], "little")
        raw_values = [start + offset for offset in range(count)]
        if function == DeviceFunction.READ_HOLD:
            for idx in range(count):
                addr = start + idx
                if addr in _TIME_ADDRESSES:
                    # Keep schedule time registers valid (00:00) unless overridden,
                    # except 256 (0x0100 -> 00:01) which is already valid.
                    if (addr & 0xFF) > 23 or ((addr >> 8) & 0xFF) > 59:
                        raw_values[idx] = 0
                if addr in self._written_holds:
                    raw_values[idx] = self._written_holds[addr]
            if start <= 7 and start + count >= 11:
                # Hold registers 7-10 carry the model/firmware code; serve the values
                # a real EAAB unit returned so model/firmware sensors decode.
                base = 7 - start
                for offset, word in enumerate((0x4145, 0x4241, 0x1003, 0x0110)):
                    if (7 + offset) not in self._written_holds:
                        raw_values[base + offset] = word
        self._emit_frame(build_read_response(request.dongle_serial, serial, function, start, raw_values))
