"""Constants for the Lumen integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "lumen"

# Config entry keys (HA's CONF_HOST/CONF_PORT/CONF_NAME are reused for the rest).
CONF_MODE: Final = "mode"
CONF_DONGLE_SERIAL: Final = "dongle_serial"
CONF_SERIAL: Final = "serial"
CONF_POLL_INTERVAL: Final = "poll_interval"
CONF_REGISTER_BLOCK_SIZE: Final = "register_block_size"
CONF_CONNECTION_RETRIES: Final = "connection_retries"
CONF_RATED_POWER: Final = "rated_power"
CONF_BATTERY_ENTITIES: Final = "battery_entities"
CONF_READ_ONLY: Final = "read_only"
CONF_ENABLE_DEVICE_GROUPING: Final = "enable_device_grouping"
CONF_BATTERY_VOLTAGE_CLASS: Final = "battery_voltage_class"
CONF_ENABLE_7DAY_SCHEDULES: Final = "enable_7day_schedules"
CONF_UNIT_ID: Final = "unit_id"
CONF_SERIAL_PORT: Final = "serial_port"
CONF_BAUDRATE: Final = "baudrate"
CONF_PARALLEL_GROUP: Final = "parallel_group"

# Connection modes (see the transport abstraction in the project plan).
MODE_CLIENT: Final = "client"  # Home Assistant dials the dongle (default)
MODE_SERVER: Final = "server"  # the dongle dials Home Assistant
MODE_MODBUS_TCP: Final = "modbus_tcp"  # direct RS485-to-Ethernet (e.g. Waveshare)
MODE_MODBUS_RTU: Final = "modbus_rtu"  # direct USB-RS485 serial
CONNECTION_MODES: Final = (MODE_CLIENT, MODE_SERVER, MODE_MODBUS_TCP, MODE_MODBUS_RTU)

DEFAULT_NAME: Final = "Lumen"
DEFAULT_PORT: Final = 8000
DEFAULT_MODBUS_TCP_PORT: Final = 502
DEFAULT_MODE: Final = MODE_CLIENT
DEFAULT_UNIT_ID: Final = 1
DEFAULT_SERIAL_PORT: Final = "/dev/ttyUSB0"
DEFAULT_BAUDRATE: Final = 19200
DEFAULT_MODBUS_TCP_DONGLE_SERIAL: Final = "MODBUSTCP0"
DEFAULT_MODBUS_RTU_DONGLE_SERIAL: Final = "MODBUSRTU0"
DEFAULT_PARALLEL_GROUP: Final = ""

CONNECT_TIMEOUT: Final = 5.0

# Serials are ten-digit ASCII codes (see the LuxPower Modbus spec).
SERIAL_LENGTH: Final = 10

MANUFACTURER: Final = "LuxPower"
DEFAULT_SCAN_INTERVAL: Final = 30
DEFAULT_POLL_INTERVAL: Final = DEFAULT_SCAN_INTERVAL
MIN_POLL_INTERVAL: Final = 2
MAX_POLL_INTERVAL: Final = 600

# Register block sizes: 40 works on all firmware (including legacy); 125 is faster on modern firmware.
DEFAULT_REGISTER_BLOCK_SIZE: Final = 40
REGISTER_BLOCK_SIZES: Final = (40, 125)

DEFAULT_CONNECTION_RETRIES: Final = 3
MIN_CONNECTION_RETRIES: Final = 1
MAX_CONNECTION_RETRIES: Final = 10

DEFAULT_RATED_POWER: Final = 5000
MIN_RATED_POWER: Final = 1000
MAX_RATED_POWER: Final = 100000

# Battery BMS 5000+ monitoring: "none" (disabled), "auto", or comma-separated serials.
DEFAULT_BATTERY_ENTITIES: Final = "none"
BATTERY_EMPTY_POLLS_BEFORE_BACKOFF: Final = 5
BATTERY_BACKOFF_POLL_EVERY: Final = 10

DEFAULT_READ_ONLY: Final = False
DEFAULT_ENABLE_DEVICE_GROUPING: Final = False
DEFAULT_BATTERY_VOLTAGE_CLASS: Final = 48
DEFAULT_ENABLE_7DAY_SCHEDULES: Final = False

# Polling cadence and transient-failure resilience.
HOLD_REGISTER_POLL_EVERY: Final = 5
MAX_CACHED_DATA_FAILURES: Final = 2
RECOVERY_MODE_THRESHOLD: Final = 3
RECOVERY_INTERVAL_INITIAL: Final = 15
RECOVERY_INTERVAL_MEDIUM: Final = 30
RECOVERY_INTERVAL_HIGH: Final = 60
RECOVERY_ESCALATION_MEDIUM: Final = 10
RECOVERY_ESCALATION_HIGH: Final = 20

# Persisted discovery state (DiscoveryStore.to_dict) via HA's Store helper.
STORAGE_VERSION: Final = 1
DISCOVERY_SAVE_DELAY: Final = 30.0
