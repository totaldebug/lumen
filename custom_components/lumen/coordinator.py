"""Data update coordinator for Lumen.

Owns the refresh cycle, holds the decoded register state, and pushes updates to
entities. In **client mode** it actively polls the dongle (sends READ_INPUT /
READ_HOLD requests in blocks and collects the responses); in **server mode** it
works off the frames the dongle pushes. It also exposes write methods for the
number, switch, select, and time platforms. Framing, the register map and
discovery all come from the Home-Assistant-free ``luxmodbus`` library.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from luxmodbus import (
    BATTERY_INFO_REGISTER_COUNT,
    BATTERY_INFO_START_REGISTER,
    FLAG_REGISTERS,
    SCHEDULE_7DAY_HOLD_END,
    SCHEDULE_7DAY_HOLD_START,
    ButtonRegister,
    DataFrame,
    DeviceFunction,
    DiscoveryStore,
    FlagDef,
    Frame,
    ProtocolError,
    RegisterBank,
    RegisterDef,
    SelectRegister,
    TcpFunction,
    Transport,
    TransportError,
    UnknownRegister,
    decode_battery_blocks,
    decode_firmware_version,
    decode_flags,
    decode_holds,
    decode_inputs,
    decode_inverter_time,
    decode_model,
    decode_model_code,
    decode_read_response,
    encode_button_press,
    encode_byte_value,
    encode_inverter_time,
    encode_time,
    extract_battery_raw_blocks,
    is_hold_data_sane,
    set_flag,
    set_select,
)

from .const import (
    BATTERY_BACKOFF_POLL_EVERY,
    BATTERY_EMPTY_POLLS_BEFORE_BACKOFF,
    CONF_BATTERY_ENTITIES,
    CONF_BATTERY_VOLTAGE_CLASS,
    CONF_CONNECTION_RETRIES,
    CONF_ENABLE_7DAY_SCHEDULES,
    CONF_ENABLE_DEVICE_GROUPING,
    CONF_POLL_INTERVAL,
    CONF_RATED_POWER,
    CONF_READ_ONLY,
    CONF_REGISTER_BLOCK_SIZE,
    DEFAULT_BATTERY_ENTITIES,
    DEFAULT_BATTERY_VOLTAGE_CLASS,
    DEFAULT_CONNECTION_RETRIES,
    DEFAULT_ENABLE_7DAY_SCHEDULES,
    DEFAULT_ENABLE_DEVICE_GROUPING,
    DEFAULT_RATED_POWER,
    DEFAULT_READ_ONLY,
    DEFAULT_REGISTER_BLOCK_SIZE,
    DEFAULT_SCAN_INTERVAL,
    DISCOVERY_SAVE_DELAY,
    DOMAIN,
    HOLD_REGISTER_POLL_EVERY,
    MANUFACTURER,
    MAX_CACHED_DATA_FAILURES,
    RECOVERY_ESCALATION_HIGH,
    RECOVERY_ESCALATION_MEDIUM,
    RECOVERY_INTERVAL_HIGH,
    RECOVERY_INTERVAL_INITIAL,
    RECOVERY_INTERVAL_MEDIUM,
    RECOVERY_MODE_THRESHOLD,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

# HA 2026.8+ deprecated `via_device` in favour of `via_device_id`, and HA 2026.11+
# converted DeviceInfo from a TypedDict to a dataclass with `.as_dict()`.
_SUPPORTS_VIA_DEVICE_ID = "via_device_id" in inspect.signature(dr.DeviceRegistry.async_get_or_create).parameters


def _device_info_as_dict(info: DeviceInfo) -> dict[str, Any]:
    """Return a plain dict for ``DeviceInfo`` across dataclass and TypedDict HA releases."""
    as_dict = getattr(info, "as_dict", None)
    if callable(as_dict):
        return dict(as_dict())
    return dict(info)


def _build_device_info(
    *,
    identifiers: set[tuple[str, str]],
    name: str,
    manufacturer: str,
    model: str,
    serial_number: str | None = None,
    via_device_id: str | None = None,
    via_device: tuple[str, str] | None = None,
) -> DeviceInfo:
    """Build a ``DeviceInfo`` using ``via_device_id`` on HA 2026.8+ and ``via_device`` on older HA."""
    kwargs: dict[str, Any] = {
        "identifiers": identifiers,
        "name": name,
        "manufacturer": manufacturer,
        "model": model,
    }
    if serial_number is not None:
        kwargs["serial_number"] = serial_number
    if _SUPPORTS_VIA_DEVICE_ID and via_device_id is not None:
        kwargs["via_device_id"] = via_device_id
    elif via_device is not None:
        kwargs["via_device"] = via_device
    return DeviceInfo(**kwargs)  # type: ignore[typeddict-item]


# Listener notified with the registers discovered in a single ingest.
type DiscoveryListener = Callable[[list[UnknownRegister]], None]

# Mapped register ranges: input ends at 232 (smart_load_power) -> 0-239;
# hold ends at 259 (generator schedule times) -> 0-279.
INPUT_REGISTER_END = 240
HOLD_REGISTER_END = 280
READ_BLOCKS_INPUT: tuple[tuple[int, int], ...] = ((0, 40), (40, 40), (80, 40), (120, 40), (160, 40), (200, 40))
READ_BLOCKS_HOLD: tuple[tuple[int, int], ...] = (
    (0, 40),
    (40, 40),
    (80, 40),
    (120, 40),
    (160, 40),
    (200, 40),
    (240, 40),
)
RESPONSE_TIMEOUT = 10.0
# Per-block timeout for the regular poll: blocks are polled sequentially, so keep
# this short enough that a slow/unresponsive block does not stall the whole cycle.
POLL_BLOCK_TIMEOUT = 3.0
# Timeout and retry delay for waiting on a single-write acknowledgement.
WRITE_ACK_TIMEOUT = 5.0
WRITE_RETRY_DELAY = 0.5
# A discovery sweep reads well past the known map; unsupported ranges simply
# time out, so use a short per-block timeout to keep the whole sweep snappy.
SWEEP_TIMEOUT = 3.0
SWEEP_BLOCK = 40

_BANK_FOR: dict[int, RegisterBank] = {
    DeviceFunction.READ_INPUT: RegisterBank.INPUT,
    DeviceFunction.READ_HOLD: RegisterBank.HOLD,
}
_FUNCTION_FOR: dict[RegisterBank, DeviceFunction] = {
    RegisterBank.INPUT: DeviceFunction.READ_INPUT,
    RegisterBank.HOLD: DeviceFunction.READ_HOLD,
}
_AC_CHARGE_SLOT_REGISTERS: dict[int, tuple[int, int]] = {
    1: (68, 69),
    2: (70, 71),
    3: (72, 73),
}
_AC_CHARGE_ENABLE_FLAG = FlagDef(7, "ac_charge_enable", "AC Charge Enable")
_HOLD_FUNC_EN = 21
_HOLD_AC_CHARGE_RATE = 66
_HOLD_AC_CHARGE_SOC_LIMIT = 67

type LumenData = dict[str, float | int | bool | str]


def _build_read_blocks(end: int, block_size: int, *, start: int = 0) -> tuple[tuple[int, int], ...]:
    """Partition ``[start, end)`` into ``(block_start, count)`` blocks of at most ``block_size``."""
    return tuple((addr, min(block_size, end - addr)) for addr in range(start, end, block_size))


def device_group_for_key(key: str) -> str | None:
    """Return the logical sub-device group name for an entity key, or None for the main inverter."""
    if key.startswith(("pv", "solar_")):
        return "PV"
    if "smart_load" in key:
        return "Smart Load"
    if "ac_couple" in key:
        return "AC Coupling"
    if key.startswith(("eps_", "power_to_eps", "off_grid_eps")) or "eps" in key:
        return "EPS"
    if key.startswith(("gen_", "generator_")) or "gen_" in key:
        return "Generator"
    if key.startswith(("bat_", "battery_", "bms_", "soc", "soh", "float_charge", "lead_acid", "charge_", "discharge_")):
        return "Battery"
    if any(tok in key for tok in ("grid", "feed_in", "export", "peak_shaving", "freq_derate", "g100", "phase")):
        return "Grid"
    if any(tok in key for tok in ("_start", "_end")):
        return "Schedules"
    return None


class LumenCoordinator(DataUpdateCoordinator[LumenData]):
    """Polls (or receives) inverter data, decodes it, and writes settings."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        transport: Transport,
        *,
        client_mode: bool,
        dongle_serial: bytes,
        inverter_serial: bytes,
        poll_interval: int | None = None,
        block_size: int | None = None,
        connection_retries: int | None = None,
        rated_power: int | None = None,
        battery_entities: str | None = None,
        read_only: bool | None = None,
        enable_device_grouping: bool | None = None,
        battery_voltage_class: int | None = None,
        enable_7day_schedules: bool | None = None,
    ) -> None:
        settings = {**entry.data, **entry.options}
        resolved_poll_interval = int(
            poll_interval if poll_interval is not None else settings.get(CONF_POLL_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        self._block_size = int(
            block_size
            if block_size is not None
            else settings.get(CONF_REGISTER_BLOCK_SIZE, DEFAULT_REGISTER_BLOCK_SIZE)
        )
        self._connection_retries = int(
            connection_retries
            if connection_retries is not None
            else settings.get(CONF_CONNECTION_RETRIES, DEFAULT_CONNECTION_RETRIES)
        )
        self._rated_power = int(
            rated_power if rated_power is not None else settings.get(CONF_RATED_POWER, DEFAULT_RATED_POWER)
        )
        self._read_only = bool(read_only if read_only is not None else settings.get(CONF_READ_ONLY, DEFAULT_READ_ONLY))
        self._enable_device_grouping = bool(
            enable_device_grouping
            if enable_device_grouping is not None
            else settings.get(CONF_ENABLE_DEVICE_GROUPING, DEFAULT_ENABLE_DEVICE_GROUPING)
        )
        self._battery_voltage_class = int(
            battery_voltage_class
            if battery_voltage_class is not None
            else settings.get(CONF_BATTERY_VOLTAGE_CLASS, DEFAULT_BATTERY_VOLTAGE_CLASS)
        )
        self._enable_7day_schedules = bool(
            enable_7day_schedules
            if enable_7day_schedules is not None
            else settings.get(CONF_ENABLE_7DAY_SCHEDULES, DEFAULT_ENABLE_7DAY_SCHEDULES)
        )
        raw_bat_cfg = (
            battery_entities
            if battery_entities is not None
            else str(settings.get(CONF_BATTERY_ENTITIES, DEFAULT_BATTERY_ENTITIES))
        )
        bat_tokens = [tok.strip() for tok in raw_bat_cfg.split(",") if tok.strip()]
        self._request_battery_data = bool(bat_tokens) and "none" not in {t.lower() for t in bat_tokens}
        self._battery_auto = "auto" in {t.lower() for t in bat_tokens}
        self._explicit_battery_serials: frozenset[str] = frozenset(
            t for t in bat_tokens if t.lower() not in ("none", "auto")
        )
        self._base_update_interval = timedelta(seconds=resolved_poll_interval)
        self._input_blocks = _build_read_blocks(INPUT_REGISTER_END, self._block_size)
        hold_blocks = list(_build_read_blocks(HOLD_REGISTER_END, self._block_size))
        if self._enable_7day_schedules:
            hold_blocks.extend(
                _build_read_blocks(SCHEDULE_7DAY_HOLD_END, self._block_size, start=SCHEDULE_7DAY_HOLD_START)
            )
        self._hold_blocks = tuple(hold_blocks)
        self.loaded_platforms: list[Platform] = []

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=self._base_update_interval if client_mode else None,
        )
        self._transport = transport
        self._client_mode = client_mode
        self._dongle = dongle_serial
        self._serial = inverter_serial
        self._raw: dict[RegisterBank, dict[int, int]] = {RegisterBank.INPUT: {}, RegisterBank.HOLD: {}}
        self._raw_battery: dict[int, int] = {}
        self._battery_cache: dict[str, dict[str, float | int | str]] = {}
        self._battery_raw_cache: dict[str, dict[int, int]] = {}
        self._battery_last_seen: dict[str, datetime] = {}
        self.batteries: dict[str, dict[str, float | int | str]] = {}
        self.last_received: datetime | None = None
        self._pending: set[tuple[int, int]] = set()
        self._received = asyncio.Event()
        self._io_lock = asyncio.Lock()
        self._poll_count = 0
        self._hold_poll_count = 0
        self._polls_since_hold = 0
        self._force_hold_poll = True  # First poll must always read settings.
        self._battery_empty_polls = 0
        self._battery_backoff_counter = 0
        self._failed_updates = 0
        self._is_recovering = False
        self._rejected_corrupt_frames = 0
        self.discovery = DiscoveryStore.from_registers()
        self.serial_id = dongle_serial.decode("ascii", "replace")
        self.inverter_id = inverter_serial.decode("ascii", "replace")
        self._device_name = entry.title
        self._dongle_device_id: str | None = None
        self._inverter_device_id: str | None = None
        self._discovery_store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{self.serial_id}.discovery")
        self._discovery_listeners: list[DiscoveryListener] = []
        # The dongle is the communication gateway; the inverter hangs off it so
        # Home Assistant shows a Dongle -> Inverter hierarchy.
        self.dongle_device_info = _build_device_info(
            identifiers={(DOMAIN, self.serial_id)},
            name=f"{self._device_name} Dongle",
            manufacturer=MANUFACTURER,
            model="Datalogger Dongle",
            serial_number=self.serial_id,
        )
        self.device_info = self._make_inverter_device_info()
        self._unsubscribe = transport.on_frame(self._on_frame)

    def _make_inverter_device_info(self) -> DeviceInfo:
        """Build the inverter ``DeviceInfo``, linked to the dongle when serials differ."""
        has_distinct_dongle = self.inverter_id != self.serial_id
        return _build_device_info(
            identifiers={(DOMAIN, self.inverter_id)},
            name=self._device_name,
            manufacturer=MANUFACTURER,
            model="LuxPower Inverter",
            serial_number=self.inverter_id,
            via_device_id=self._dongle_device_id if has_distinct_dongle else None,
            via_device=(DOMAIN, self.serial_id) if has_distinct_dongle else None,
        )

    def register_devices(self, entry_id: str) -> None:
        """Register the dongle and inverter devices and cache their registry IDs."""
        dev_reg = dr.async_get(self.hass)
        if self.inverter_id != self.serial_id:
            dongle_entry = dev_reg.async_get_or_create(
                config_entry_id=entry_id,
                **_device_info_as_dict(self.dongle_device_info),
            )
            self._dongle_device_id = dongle_entry.id
            self.device_info = self._make_inverter_device_info()
        inverter_entry = dev_reg.async_get_or_create(
            config_entry_id=entry_id,
            **_device_info_as_dict(self.device_info),
        )
        self._inverter_device_id = inverter_entry.id

    @property
    def failed_updates(self) -> int:
        """Return the number of consecutive failed polls."""
        return self._failed_updates

    @property
    def is_recovering(self) -> bool:
        """Return True while the coordinator is on the recovery retry schedule."""
        return self._is_recovering

    @property
    def poll_count(self) -> int:
        """Return the total number of completed client-mode polls."""
        return self._poll_count

    @property
    def hold_poll_count(self) -> int:
        """Return the number of polls that included hold registers."""
        return self._hold_poll_count

    @property
    def rejected_corrupt_frames(self) -> int:
        """Return the number of hold-register frames rejected by sanity validation."""
        return self._rejected_corrupt_frames

    @property
    def block_size(self) -> int:
        """Return the configured Modbus register block size."""
        return self._block_size

    @property
    def connection_retries(self) -> int:
        """Return the configured number of write/connection retry attempts."""
        return self._connection_retries

    @property
    def rated_power(self) -> int:
        """Return the configured inverter rated power in watts."""
        return self._rated_power

    @property
    def read_only(self) -> bool:
        """Return True if the integration is configured in read-only mode."""
        return self._read_only

    @property
    def enable_device_grouping(self) -> bool:
        """Return True if entities should be grouped into functional sub-devices."""
        return self._enable_device_grouping

    @property
    def battery_voltage_class(self) -> int:
        """Return the configured battery system voltage class (12, 24, or 48)."""
        return self._battery_voltage_class

    @property
    def enable_7day_schedules(self) -> bool:
        """Return True if 7-day scheduling registers (500-723) are enabled."""
        return self._enable_7day_schedules

    def device_info_for_key(self, key: str, *, group: str | None = None) -> DeviceInfo:
        """Return the DeviceInfo for ``key`` (sub-device if grouping is enabled, else inverter)."""
        if not self._enable_device_grouping:
            return self.device_info
        resolved_group = group if group is not None else device_group_for_key(key)
        if resolved_group is None:
            return self.device_info
        slug = resolved_group.lower().replace(" ", "_")
        return _build_device_info(
            identifiers={(DOMAIN, f"{self.inverter_id}_{slug}")},
            name=f"{self._device_name} {resolved_group}",
            manufacturer=MANUFACTURER,
            model=f"LuxPower Inverter ({resolved_group})",
            via_device_id=self._inverter_device_id,
            via_device=(DOMAIN, self.inverter_id),
        )

    @property
    def battery_auto_discover(self) -> bool:
        """Return True if per-battery BMS auto-discovery is enabled."""
        return self._battery_auto

    @property
    def explicit_battery_serials(self) -> frozenset[str]:
        """Return explicitly configured battery serial numbers."""
        return self._explicit_battery_serials

    def battery_device_info(self, serial: str) -> DeviceInfo:
        """Build DeviceInfo for a BMS battery sub-device nested under the inverter."""
        return _build_device_info(
            identifiers={(DOMAIN, f"{self.inverter_id}_battery_{serial}")},
            name=f"{self._device_name} Battery {serial}",
            manufacturer=MANUFACTURER,
            model="LuxPower Battery",
            serial_number=serial,
            via_device_id=self._inverter_device_id,
            via_device=(DOMAIN, self.inverter_id),
        )

    @property
    def battery_last_seen(self) -> dict[str, datetime]:
        """Return a shallow copy of per-battery last-seen UTC timestamps."""
        return dict(self._battery_last_seen)

    def battery_raw_snapshot(self) -> dict[str, dict[int, int]]:
        """Return raw per-battery register offsets for diagnostics."""
        snapshot = {serial: dict(offsets) for serial, offsets in self._battery_raw_cache.items()}
        for serial, offsets in extract_battery_raw_blocks(self._raw_battery).items():
            snapshot[serial] = dict(offsets)
        return snapshot

    def raw_input_snapshot(self) -> dict[int, int]:
        """Return a shallow copy of the raw input registers for diagnostics."""
        return dict(self._raw[RegisterBank.INPUT])

    def raw_hold_snapshot(self) -> dict[int, int]:
        """Return a shallow copy of the raw hold registers for diagnostics."""
        return dict(self._raw[RegisterBank.HOLD])

    def raw_snapshot(self) -> dict[str, dict[int, int]]:
        """Return copies of both input and hold raw register maps for diagnostics."""
        return {
            "input": self.raw_input_snapshot(),
            "hold": self.raw_hold_snapshot(),
        }

    def stats(self) -> dict[str, int | bool | str | None]:
        """Return coordinator health and polling statistics for diagnostics."""
        return {
            "client_mode": self._client_mode,
            "block_size": self._block_size,
            "connection_retries": self._connection_retries,
            "poll_count": self._poll_count,
            "hold_poll_count": self._hold_poll_count,
            "failed_updates": self._failed_updates,
            "is_recovering": self._is_recovering,
            "rejected_corrupt_frames": self._rejected_corrupt_frames,
            "last_received": self.last_received.isoformat() if self.last_received is not None else None,
        }

    async def async_setup(self) -> None:
        """Load persisted discovery state and establish the transport connection."""
        stored = await self._discovery_store.async_load()
        if stored is not None:
            self.discovery.load(stored)
        await self._transport.connect()

    @callback
    def add_discovery_listener(self, listener: DiscoveryListener) -> Callable[[], None]:
        """Register ``listener`` for newly-discovered registers; returns an unsubscribe."""
        self._discovery_listeners.append(listener)

        def _unsubscribe() -> None:
            """Remove the listener."""
            self._discovery_listeners.remove(listener)

        return _unsubscribe

    async def async_shutdown(self) -> None:
        """Tear down the transport and stop updates."""
        self._unsubscribe()
        await self._transport.close()
        await super().async_shutdown()

    def _decode(self) -> LumenData:
        """Build the merged {key: value} map from inputs, holds and flag bits."""
        data: LumenData = {}
        hold = self._raw[RegisterBank.HOLD]
        model_code = decode_model_code(hold)
        data.update(decode_inputs(self._raw[RegisterBank.INPUT], model_code=model_code, holds=hold))
        data.update(decode_holds(hold))
        for flag_register in FLAG_REGISTERS:
            if flag_register.address in hold:
                data.update(decode_flags(hold[flag_register.address], flag_register))
        # Model and firmware are assembled from several hold registers (7-10),
        # so they are computed here rather than decoded as plain registers.
        model = decode_model(hold)
        if model is not None:
            data["inverter_model"] = model
        firmware = decode_firmware_version(hold)
        if firmware is not None:
            data["firmware_version"] = firmware
        inverter_dt = decode_inverter_time(hold)
        if inverter_dt is not None:
            data["inverter_time"] = inverter_dt.strftime("%Y-%m-%d %H:%M:%S")
        for serial, pack in decode_battery_blocks(self._raw_battery).items():
            self._battery_cache[serial] = pack
        self.batteries = dict(self._battery_cache)
        return data

    def _wrap(self, data_frame: DataFrame) -> bytes:
        """Wrap an inner data frame in the dongle's TCP envelope and encode it."""
        return Frame(
            tcp_function=TcpFunction.TRANSLATED_DATA, dongle_serial=self._dongle, data=data_frame.encode()
        ).encode()

    def _read_frame(self, function: DeviceFunction, start: int, count: int) -> bytes:
        """Build an encoded read request for ``count`` registers from ``start``."""
        builder = DataFrame.read_input if function == DeviceFunction.READ_INPUT else DataFrame.read_hold
        return self._wrap(builder(self._serial, start, count))

    def _write_frame(self, register: int, value: int) -> bytes:
        """Build an encoded WRITE_SINGLE request for one hold register."""
        return self._wrap(DataFrame.write_single(self._serial, register, value))

    def _parse_data_frame(self, raw: bytes) -> DataFrame | None:
        """Decode a raw frame to its inner data frame, or None if undecodable or not data."""
        try:
            frame = Frame.decode(raw)
        except ProtocolError as err:
            _LOGGER.debug("ignoring undecodable frame: %s", err)
            return None
        if frame.tcp_function != TcpFunction.TRANSLATED_DATA:
            return None
        try:
            return frame.data_frame()
        except ProtocolError as err:
            _LOGGER.debug("ignoring undecodable data frame: %s", err)
            return None

    async def _async_echo_heartbeat(self, raw: bytes) -> None:
        """Echo a dongle HEARTBEAT frame back under the I/O lock to keep the session alive."""
        async with self._io_lock:
            if not self._transport.is_connected:
                return
            try:
                await self._transport.send(raw)
            except TransportError as err:
                _LOGGER.debug("failed to echo heartbeat frame: %s", err)

    def _on_frame(self, raw: bytes) -> None:
        """Decode an incoming frame, echo heartbeats, and ingest read responses."""
        try:
            frame = Frame.decode(raw)
        except ProtocolError as err:
            _LOGGER.debug("ignoring undecodable frame: %s", err)
            return
        if frame.tcp_function == TcpFunction.HEARTBEAT:
            self.hass.async_create_task(self._async_echo_heartbeat(raw))
            return
        if frame.tcp_function != TcpFunction.TRANSLATED_DATA:
            return
        try:
            data_frame = frame.data_frame()
        except ProtocolError as err:
            _LOGGER.debug("ignoring undecodable data frame: %s", err)
            return
        if data_frame.is_error:
            return
        bank = _BANK_FOR.get(data_frame.device_function)
        if bank is None:
            return
        self._ingest(bank, data_frame)
        if not self._client_mode and self._raw[RegisterBank.INPUT]:
            self.async_set_updated_data(self._decode())

    def _ingest(self, bank: RegisterBank, data_frame: DataFrame) -> None:
        """Merge a read response into the raw store for ``bank`` and feed discovery."""
        values = decode_read_response(data_frame)
        if bank is RegisterBank.INPUT and data_frame.register >= BATTERY_INFO_START_REGISTER:
            now = dt_util.utcnow()
            self.last_received = now
            self._raw_battery.update(values)
            for serial, pack in decode_battery_blocks(values).items():
                self._battery_cache[serial] = pack
                self._battery_last_seen[serial] = now
            for serial, offsets in extract_battery_raw_blocks(values).items():
                self._battery_raw_cache[serial] = dict(offsets)
        elif bank is RegisterBank.HOLD and not is_hold_data_sane(values):
            self._rejected_corrupt_frames += 1
            _LOGGER.warning(
                "discarding corrupt hold register frame starting at %s (invalid packed time value)",
                data_frame.register,
            )
        else:
            store = self._raw[bank]
            self.last_received = dt_util.utcnow()
            store.update(values)
            discovered = self.discovery.observe_many(bank, values)
            if discovered:
                self._discovery_store.async_delay_save(self.discovery.to_dict, DISCOVERY_SAVE_DELAY)
                for listener in list(self._discovery_listeners):
                    listener(discovered)
        self._pending.discard((data_frame.device_function, data_frame.register))
        if not self._pending:
            self._received.set()

    def _should_poll_battery(self) -> bool:
        """Return True if the 5000+ BMS battery block should be polled on this cycle."""
        if not self._request_battery_data or self._block_size < BATTERY_INFO_REGISTER_COUNT:
            return False
        if self._raw[RegisterBank.INPUT].get(96, 0) <= 0 and not self._explicit_battery_serials:
            return False
        if self._explicit_battery_serials or self._battery_empty_polls < BATTERY_EMPTY_POLLS_BEFORE_BACKOFF:
            return True
        self._battery_backoff_counter += 1
        if self._battery_backoff_counter >= BATTERY_BACKOFF_POLL_EVERY:
            self._battery_backoff_counter = 0
            return True
        return False

    def _record_battery_poll_result(self, got_data: bool) -> None:
        """Update empty-poll backoff state for auto-discovered BMS battery blocks."""
        if got_data:
            self._battery_empty_polls = 0
            self._battery_backoff_counter = 0
        else:
            self._battery_empty_polls += 1

    def _should_poll_hold(self) -> bool:
        """Return True if hold (settings) registers should be polled on this cycle."""
        return self._force_hold_poll or self._polls_since_hold >= HOLD_REGISTER_POLL_EVERY

    def _register_failure(self) -> None:
        """Record a failed poll and escalate to adaptive recovery intervals if needed."""
        self._failed_updates += 1
        if self._failed_updates < RECOVERY_MODE_THRESHOLD:
            return
        recovery_interval = RECOVERY_INTERVAL_INITIAL
        if self._failed_updates > RECOVERY_ESCALATION_MEDIUM:
            recovery_interval = RECOVERY_INTERVAL_MEDIUM
        if self._failed_updates > RECOVERY_ESCALATION_HIGH:
            recovery_interval = RECOVERY_INTERVAL_HIGH
        if not self._is_recovering:
            self._is_recovering = True
            _LOGGER.warning("Connection lost; entering recovery mode (polling every %ss)", recovery_interval)
        new_interval = timedelta(seconds=recovery_interval)
        if self.update_interval != new_interval:
            self.update_interval = new_interval

    def _handle_poll_failure(self, reason: str) -> LumenData:
        """Keep cached data across brief blips; raise UpdateFailed once the window expires."""
        self._register_failure()
        if (
            self._raw[RegisterBank.INPUT]
            and self._raw[RegisterBank.HOLD]
            and self._failed_updates <= MAX_CACHED_DATA_FAILURES
        ):
            _LOGGER.warning(
                "%s; returning cached data (%s/%s before entities become unavailable)",
                reason,
                self._failed_updates,
                MAX_CACHED_DATA_FAILURES,
            )
            return self._decode()
        raise UpdateFailed(reason)

    async def _async_update_data(self) -> LumenData:
        """Poll the inverter (client mode) or return the latest pushed state."""
        if not self._client_mode:
            return self._decode()

        if not self._transport.is_connected:
            return self._handle_poll_failure("transport is not connected")

        poll_hold = self._should_poll_hold()
        requests = [(DeviceFunction.READ_INPUT, start, count) for start, count in self._input_blocks]
        if poll_hold:
            requests += [(DeviceFunction.READ_HOLD, start, count) for start, count in self._hold_blocks]

        # The dongle is a single-transaction Modbus bridge: serialize all I/O
        # under _io_lock and poll one block at a time, waiting for each response
        # before sending the next.
        missing: list[tuple[int, int]] = []
        received_any = False
        async with self._io_lock:
            for function, start, count in requests:
                self._pending = {(function, start)}
                self._received.clear()
                try:
                    await self._transport.send(self._read_frame(function, start, count))
                except TransportError as err:
                    if poll_hold:
                        self._force_hold_poll = True
                    return self._handle_poll_failure(f"failed to send read request: {err}")
                try:
                    async with asyncio.timeout(POLL_BLOCK_TIMEOUT):
                        await self._received.wait()
                    received_any = True
                except TimeoutError:
                    missing.append((function, start))

            if not received_any:
                if poll_hold:
                    self._force_hold_poll = True
                return self._handle_poll_failure("no response from inverter")

            # Poll per-battery BMS 5000+ block after regular input registers so we
            # already know battery_count (input register 96).
            if self._should_poll_battery():
                self._pending = {(DeviceFunction.READ_INPUT, BATTERY_INFO_START_REGISTER)}
                self._received.clear()
                got_bat = False
                try:
                    await self._transport.send(
                        self._read_frame(
                            DeviceFunction.READ_INPUT, BATTERY_INFO_START_REGISTER, BATTERY_INFO_REGISTER_COUNT
                        )
                    )
                    async with asyncio.timeout(POLL_BLOCK_TIMEOUT):
                        await self._received.wait()
                    got_bat = bool(decode_battery_blocks(self._raw_battery))
                except (TransportError, TimeoutError):
                    _LOGGER.debug("battery 5000+ block poll did not return data")
                self._record_battery_poll_result(got_bat)

        self._poll_count += 1
        self._failed_updates = 0
        if self._is_recovering:
            _LOGGER.info("Connection recovered; resuming normal polling interval.")
            self._is_recovering = False
            self.update_interval = self._base_update_interval

        if poll_hold:
            hold_missing = any(fn == DeviceFunction.READ_HOLD for fn, _ in missing)
            self._hold_poll_count += 1
            if hold_missing:
                # Some settings blocks timed out; retry settings on the next poll.
                self._force_hold_poll = True
            else:
                self._force_hold_poll = False
                self._polls_since_hold = 0
        else:
            self._polls_since_hold += 1

        if missing:
            _LOGGER.debug("partial response; missing blocks: %s", missing)

        return self._decode()

    def raw_hold(self, address: int) -> int | None:
        """Return the latest raw value of hold register ``address``, or None if unread."""
        return self._raw[RegisterBank.HOLD].get(address)

    async def _request_and_wait(
        self, function: DeviceFunction, start: int, count: int, *, timeout: float
    ) -> dict[int, int] | None:
        """Send one read and return the responded ``{address: value}`` block, or None on timeout.

        A short-lived frame listener resolves as soon as the matching response
        arrives, so it does not disturb the polling state machine. The response
        is also seen by the main frame handler, so discovery is fed as a side
        effect.
        """
        if not self._transport.is_connected:
            raise HomeAssistantError("inverter is not connected")
        bank = _BANK_FOR[function]
        future: asyncio.Future[dict[int, int]] = self.hass.loop.create_future()

        def _await_response(raw: bytes) -> None:
            """Resolve the future when the response covering ``start`` arrives."""
            data_frame = self._parse_data_frame(raw)
            if data_frame is None or data_frame.is_error or _BANK_FOR.get(data_frame.device_function) is not bank:
                return
            words = len(data_frame.value) // 2
            if data_frame.register <= start < data_frame.register + words and not future.done():
                future.set_result(decode_read_response(data_frame))

        unsubscribe = self._transport.on_frame(_await_response)
        try:
            await self._transport.send(self._read_frame(function, start, count))
            async with asyncio.timeout(timeout):
                return await future
        except TransportError as err:
            raise HomeAssistantError(f"failed to read register {start}: {err}") from err
        except TimeoutError:
            return None
        finally:
            unsubscribe()

    async def async_read_register(self, bank: RegisterBank, address: int) -> int | None:
        """Read one register on demand, returning its raw value or None on timeout.

        Used by the ``read_register`` service to probe a register (e.g. one
        surfaced by discovery) without waiting for the next poll.
        """
        async with self._io_lock:
            values = await self._request_and_wait(_FUNCTION_FOR[bank], address, 1, timeout=RESPONSE_TIMEOUT)
        return None if values is None else values.get(address)

    async def async_sweep(self, *, input_end: int = 256, hold_end: int = 256) -> int:
        """Read input and hold registers across a wide range to feed discovery.

        Reads beyond the regularly polled blocks so the discovery store learns
        about registers Lumen does not normally read. Reads are passive; each
        response is ingested by the main frame handler, which records unmapped
        registers and fires the discovery event. Returns the resulting count of
        distinct unknown registers.
        """
        if not self._transport.is_connected:
            raise HomeAssistantError("inverter is not connected")
        plan = [(DeviceFunction.READ_INPUT, start) for start in range(0, input_end, SWEEP_BLOCK)]
        plan += [(DeviceFunction.READ_HOLD, start) for start in range(0, hold_end, SWEEP_BLOCK)]
        async with self._io_lock:
            for function, start in plan:
                await self._request_and_wait(function, start, SWEEP_BLOCK, timeout=SWEEP_TIMEOUT)
        return self.discovery.count()

    async def _send_write_and_wait_ack(self, register: int, expected: int) -> DataFrame | None:
        """Send a single-write frame and wait for its matching ACK or exception frame."""
        future: asyncio.Future[DataFrame] = self.hass.loop.create_future()

        def _await_ack(raw: bytes) -> None:
            """Resolve when the write echo or Modbus exception for ``register`` arrives."""
            data_frame = self._parse_data_frame(raw)
            if data_frame is None or future.done():
                return
            if data_frame.base_function == DeviceFunction.WRITE_SINGLE and data_frame.register == register:
                future.set_result(data_frame)

        unsubscribe = self._transport.on_frame(_await_ack)
        try:
            await self._transport.send(self._write_frame(register, expected))
            async with asyncio.timeout(WRITE_ACK_TIMEOUT):
                return await future
        except TransportError as err:
            raise HomeAssistantError(f"failed to write register {register}: {err}") from err
        except TimeoutError:
            return None
        finally:
            unsubscribe()

    async def _async_reread_hold_block(self, register: int) -> None:
        """Re-read the hold block containing ``register`` so sibling registers stay in sync."""
        if register < HOLD_REGISTER_END:
            block_start = (register // self._block_size) * self._block_size
            count = min(self._block_size, HOLD_REGISTER_END - block_start)
        else:
            block_start = register
            count = 1
        values = await self._request_and_wait(DeviceFunction.READ_HOLD, block_start, count, timeout=POLL_BLOCK_TIMEOUT)
        if values is None:
            _LOGGER.debug("post-write re-read of hold block %s timed out; scheduling hold refresh", block_start)
            self._force_hold_poll = True

    async def _async_write_register_locked(self, register: int, value: int) -> None:
        """Write a single hold register, verify its ACK, and re-read its block (caller holds lock)."""
        if not self._transport.is_connected:
            raise HomeAssistantError("inverter is not connected")
        expected = value & 0xFFFF
        for attempt in range(self._connection_retries):
            if attempt > 0:
                await asyncio.sleep(WRITE_RETRY_DELAY)
            ack = await self._send_write_and_wait_ack(register, expected)
            if ack is None:
                _LOGGER.warning(
                    "write attempt %s/%s for register %s timed out waiting for acknowledgement",
                    attempt + 1,
                    self._connection_retries,
                    register,
                )
                continue
            if ack.is_error:
                # Inverter understood the write and refused it; retrying will not help.
                raise HomeAssistantError(
                    f"Inverter rejected write of {expected} to register {register}: {ack.exception_message}"
                )
            echoed = decode_read_response(ack).get(register)
            if echoed == expected:
                self._raw[RegisterBank.HOLD][register] = expected
                await self._async_reread_hold_block(register)
                # Publish without async_set_updated_data() so frequent writes do
                # not keep resetting the periodic polling timer.
                self.data = self._decode()
                self.async_update_listeners()
                return
            _LOGGER.warning(
                "write attempt %s/%s for register %s confirmation mismatch (sent=%s received=%s)",
                attempt + 1,
                self._connection_retries,
                register,
                expected,
                echoed,
            )
        raise HomeAssistantError(
            f"failed to confirm write to register {register} after {self._connection_retries} attempts"
        )

    async def _async_read_hold_fresh_locked(self, address: int, label: str) -> int:
        """Perform a fresh single-register hold read under ``_io_lock``, raising if unavailable."""
        values = await self._request_and_wait(DeviceFunction.READ_HOLD, address, 1, timeout=POLL_BLOCK_TIMEOUT)
        if values is not None and address in values:
            return values[address]
        raise HomeAssistantError(
            f"Cannot write '{label}': failed to read current value of register {address} from the inverter."
        )

    async def async_write_register(self, register: int, value: int) -> None:
        """Write a single hold register, confirm the ACK, and refresh its hold block."""
        async with self._io_lock:
            await self._async_write_register_locked(register, value)

    async def async_set_byte_register(
        self,
        defn: RegisterDef,
        value: float,
        *,
        value_min: float | None = None,
        value_max: float | None = None,
    ) -> None:
        """Write one byte of a byte-packed hold register via fresh read-modify-write."""
        async with self._io_lock:
            current = await self._async_read_hold_fresh_locked(defn.address, defn.name)
            try:
                encoded = encode_byte_value(current, defn, value, value_min=value_min, value_max=value_max)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            await self._async_write_register_locked(defn.address, encoded)

    async def async_set_flag(self, address: int, flag: FlagDef, on: bool) -> None:
        """Set or clear one bit of a flag register via fresh read-modify-write."""
        async with self._io_lock:
            current = await self._async_read_hold_fresh_locked(address, flag.name)
            await self._async_write_register_locked(address, set_flag(current, flag, on))

    async def async_set_select(self, register: SelectRegister, option: str) -> None:
        """Write a select option via fresh read-modify-write."""
        async with self._io_lock:
            current = await self._async_read_hold_fresh_locked(register.address, register.name)
            await self._async_write_register_locked(register.address, set_select(current, register, option))

    async def async_press_button(self, button: ButtonRegister) -> None:
        """Execute a momentary button action against its hold register."""
        async with self._io_lock:
            current = (
                await self._async_read_hold_fresh_locked(button.address, button.name) if button.needs_current else 0
            )
            await self._async_write_register_locked(button.address, encode_button_press(current, button))

    async def async_sync_time(self, target: datetime | None = None) -> None:
        """Synchronise the inverter's wall-clock registers (HOLD 12-14) to ``target`` (or HA local time)."""
        dt = target if target is not None else dt_util.now().replace(tzinfo=None)
        try:
            registers = encode_inverter_time(dt)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        async with self._io_lock:
            for address, raw in registers.items():
                await self._async_write_register_locked(address, raw)

    async def async_start_charging(
        self,
        *,
        duration_minutes: int = 60,
        charge_rate: int | None = None,
        soc_limit: int | None = None,
        slot: int = 1,
    ) -> None:
        """Enable AC grid charging for ``duration_minutes`` using AC charge schedule ``slot`` (1-3)."""
        if slot not in _AC_CHARGE_SLOT_REGISTERS:
            raise HomeAssistantError(f"Invalid AC charge slot {slot}; expected 1, 2, or 3.")
        start_addr, end_addr = _AC_CHARGE_SLOT_REGISTERS[slot]
        now = dt_util.now()
        end = now + timedelta(minutes=duration_minutes)
        async with self._io_lock:
            if charge_rate is not None:
                await self._async_write_register_locked(_HOLD_AC_CHARGE_RATE, charge_rate)
            if soc_limit is not None:
                await self._async_write_register_locked(_HOLD_AC_CHARGE_SOC_LIMIT, soc_limit)
            await self._async_write_register_locked(start_addr, encode_time(now.hour, now.minute))
            await self._async_write_register_locked(end_addr, encode_time(end.hour, end.minute))
            current = await self._async_read_hold_fresh_locked(_HOLD_FUNC_EN, _AC_CHARGE_ENABLE_FLAG.name)
            await self._async_write_register_locked(_HOLD_FUNC_EN, set_flag(current, _AC_CHARGE_ENABLE_FLAG, True))

    async def async_stop_charging(self, *, reset_slot: int | None = None) -> None:
        """Disable AC grid charging and optionally zero out a schedule slot (1-3)."""
        if reset_slot is not None and reset_slot not in _AC_CHARGE_SLOT_REGISTERS:
            raise HomeAssistantError(f"Invalid AC charge slot {reset_slot}; expected 1, 2, or 3.")
        async with self._io_lock:
            current = await self._async_read_hold_fresh_locked(_HOLD_FUNC_EN, _AC_CHARGE_ENABLE_FLAG.name)
            await self._async_write_register_locked(_HOLD_FUNC_EN, set_flag(current, _AC_CHARGE_ENABLE_FLAG, False))
            if reset_slot is not None:
                start_addr, end_addr = _AC_CHARGE_SLOT_REGISTERS[reset_slot]
                zero = encode_time(0, 0)
                await self._async_write_register_locked(start_addr, zero)
                await self._async_write_register_locked(end_addr, zero)
