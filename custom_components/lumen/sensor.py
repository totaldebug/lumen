"""Sensor platform for Lumen — entity descriptions generated from the register map."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from luxmodbus import (
    BATTERY_REGISTERS,
    FLAG_REGISTERS,
    HOLD_REGISTERS,
    INPUT_REGISTERS,
    SCHEDULE_7DAY_TIME_REGISTERS,
    SELECT_REGISTERS,
    TIME_REGISTERS,
    Measurement,
    RegisterDef,
    decode_battery_status,
    decode_fault_codes,
    decode_select,
    decode_status,
    decode_time,
    decode_warning_codes,
)

from .const import CONF_PARALLEL_GROUP, DEFAULT_PARALLEL_GROUP
from .coordinator import LumenCoordinator
from .entity import LumenEntity
from .parallel_group import build_parallel_group_sensors, get_parallel_group

# Map the library's neutral measurement kind to HA device/state classes.
_CLASSES: dict[Measurement, tuple[SensorDeviceClass | None, SensorStateClass | None]] = {
    Measurement.POWER: (SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
    Measurement.APPARENT_POWER: (SensorDeviceClass.APPARENT_POWER, SensorStateClass.MEASUREMENT),
    Measurement.REACTIVE_POWER: (SensorDeviceClass.REACTIVE_POWER, SensorStateClass.MEASUREMENT),
    Measurement.ENERGY: (SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING),
    Measurement.VOLTAGE: (SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT),
    Measurement.CURRENT: (SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT),
    Measurement.FREQUENCY: (SensorDeviceClass.FREQUENCY, SensorStateClass.MEASUREMENT),
    Measurement.TEMPERATURE: (SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT),
    Measurement.PERCENT: (None, SensorStateClass.MEASUREMENT),
    Measurement.POWER_FACTOR: (SensorDeviceClass.POWER_FACTOR, SensorStateClass.MEASUREMENT),
    Measurement.DURATION: (SensorDeviceClass.DURATION, None),
    Measurement.COUNT: (None, SensorStateClass.MEASUREMENT),
    Measurement.ENUM: (None, None),
    Measurement.NONE: (None, None),
}


@dataclass(frozen=True, kw_only=True)
class LumenSensorEntityDescription(SensorEntityDescription):
    """Describes a Lumen sensor, tied to a register key in the decoded data."""

    register_key: str


def _description(defn: RegisterDef) -> LumenSensorEntityDescription:
    """Build an entity description from one input register definition."""
    device_class, state_class = _CLASSES[defn.measurement]
    if defn.key in ("soc", "soh"):
        device_class = SensorDeviceClass.BATTERY
    if defn.key == "cycle_count":
        state_class = SensorStateClass.TOTAL_INCREASING
    return LumenSensorEntityDescription(
        key=defn.key,
        register_key=defn.key,
        name=defn.name,
        native_unit_of_measurement=defn.unit,
        device_class=device_class,
        state_class=state_class,
        entity_registry_enabled_default=defn.enabled_default,
    )


SENSOR_DESCRIPTIONS: tuple[LumenSensorEntityDescription, ...] = tuple(_description(defn) for defn in INPUT_REGISTERS)

BATTERY_SENSOR_DESCRIPTIONS: tuple[LumenSensorEntityDescription, ...] = (
    *tuple(_description(defn) for defn in BATTERY_REGISTERS),
    LumenSensorEntityDescription(
        key="cell_voltage_difference",
        register_key="cell_voltage_difference",
        name="Cell Voltage Difference",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    LumenSensorEntityDescription(
        key="firmware_version",
        register_key="firmware_version",
        name="Firmware Version",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


# --- Derived sensors: values computed from several decoded registers ---------


def _sum(*keys: str) -> Callable[[Mapping[str, Any]], float | None]:
    """Sum the present numeric values for ``keys`` (None if none are present)."""

    def _compute(data: Mapping[str, Any]) -> float | None:
        """Compute the sum of present values."""
        values = [data[k] for k in keys if isinstance(data.get(k), int | float)]
        return round(sum(values), 1) if values else None

    return _compute


def _difference(positive: str, negative: str) -> Callable[[Mapping[str, Any]], float | None]:
    """Signed flow: ``positive`` minus ``negative`` (None if neither is present)."""

    def _compute(data: Mapping[str, Any]) -> float | None:
        """Compute the signed difference between positive and negative flows."""
        hi, lo = data.get(positive), data.get(negative)
        if not isinstance(hi, int | float) and not isinstance(lo, int | float):
            return None
        return round(float(hi or 0) - float(lo or 0), 1)

    return _compute


def _energy_balance(
    from_grid: str,
    inv: str,
    eps: str,
    ac_charge: str,
    to_grid: str,
) -> Callable[[Mapping[str, Any]], float | None]:
    """Compute home consumption via energy balance, clamped at zero."""

    def _compute(data: Mapping[str, Any]) -> float | None:
        """Compute ``from_grid + inv + eps - ac_charge - to_grid`` when all inputs exist."""
        keys = (from_grid, inv, eps, ac_charge, to_grid)
        vals = [data.get(k) for k in keys]
        if not all(isinstance(v, int | float) for v in vals):
            return None
        fg, iv, ep, ac, tg = (float(v) for v in vals)  # type: ignore[arg-type]
        return max(0.0, round(fg + iv + ep - ac - tg, 1))

    return _compute


def _status_text(data: Mapping[str, Any]) -> str | None:
    """Map the raw status code to its operating-state label."""
    value = data.get("status")
    return decode_status(int(value)) if isinstance(value, int | float) else None


def _battery_status_text(data: Mapping[str, Any]) -> str | None:
    """Decode input register 95 (``bms_bat_status_inv``) to a human-readable battery status."""
    value = data.get("bms_bat_status_inv")
    return decode_battery_status(int(value)) if isinstance(value, int | float) else None


def _clamped_difference(positive: str, negative: str) -> Callable[[Mapping[str, Any]], float | None]:
    """Non-negative difference ``max(0, positive - negative)`` (None if ``positive`` is absent)."""

    def _compute(data: Mapping[str, Any]) -> float | None:
        """Compute ``max(0, positive - negative)`` when ``positive`` is present."""
        hi = data.get(positive)
        if not isinstance(hi, int | float):
            return None
        lo = data.get(negative)
        lo_val = float(lo) if isinstance(lo, int | float) else 0.0
        return max(0.0, round(float(hi) - lo_val, 1))

    return _compute


def _bitmask_text(key: str, decoder: Callable[[int], list[str]]) -> Callable[[Mapping[str, Any]], str | None]:
    """Map a 32-bit fault/warning bitmask register to a comma-separated label or 'None'."""

    def _compute(data: Mapping[str, Any]) -> str | None:
        """Decode the bitmask register into active labels."""
        value = data.get(key)
        if not isinstance(value, int | float):
            return None
        active = decoder(int(value))
        return ", ".join(active) if active else "None"

    return _compute


def _passthrough(key: str) -> Callable[[Mapping[str, Any]], str | None]:
    """Surface a pre-computed string the coordinator stored under ``key`` (e.g. model)."""

    def _compute(data: Mapping[str, Any]) -> str | None:
        """Return the string value stored under the key, or None."""
        value = data.get(key)
        return value if isinstance(value, str) else None

    return _compute


@dataclass(frozen=True, kw_only=True)
class LumenDerivedSensorEntityDescription(SensorEntityDescription):
    """A sensor whose value is computed from the decoded register data."""

    compute: Callable[[Mapping[str, Any]], float | str | None]


DERIVED_DESCRIPTIONS: tuple[LumenDerivedSensorEntityDescription, ...] = (
    LumenDerivedSensorEntityDescription(
        key="solar_power",
        name="Solar Output",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("pv1_power", "pv2_power", "pv3_power", "pv4_power", "pv5_power", "pv6_power"),
    ),
    LumenDerivedSensorEntityDescription(
        key="solar_energy_today",
        name="Solar Output Daily",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        compute=_sum(
            "pv1_energy_today",
            "pv2_energy_today",
            "pv3_energy_today",
            "pv4_energy_today",
            "pv5_energy_today",
            "pv6_energy_today",
        ),
    ),
    LumenDerivedSensorEntityDescription(
        key="solar_energy_total",
        name="Solar Output Total",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        compute=_sum(
            "pv1_energy_total",
            "pv2_energy_total",
            "pv3_energy_total",
            "pv4_energy_total",
            "pv5_energy_total",
            "pv6_energy_total",
        ),
    ),
    LumenDerivedSensorEntityDescription(
        key="battery_flow",
        name="Battery Flow",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_difference("battery_charge_power", "battery_discharge_power"),
    ),
    LumenDerivedSensorEntityDescription(
        key="grid_flow",
        name="Grid Flow",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_difference("power_to_grid", "power_from_grid"),
    ),
    LumenDerivedSensorEntityDescription(
        key="power_from_grid_to_house",
        name="Power From Grid to House",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_clamped_difference("power_from_grid", "power_to_inverter"),
    ),
    LumenDerivedSensorEntityDescription(
        key="home_consumption_today_calculated",
        name="Home Consumption Today (Calculated)",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        compute=_energy_balance(
            "energy_from_grid_today",
            "inverter_energy_today",
            "eps_energy_today",
            "ac_charge_energy_today",
            "energy_to_grid_today",
        ),
    ),
    LumenDerivedSensorEntityDescription(
        key="home_consumption_total_calculated",
        name="Home Consumption Total (Calculated)",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        compute=_energy_balance(
            "energy_from_grid_total",
            "inverter_energy_total",
            "eps_energy_total",
            "ac_charge_energy_total",
            "energy_to_grid_total",
        ),
    ),
    LumenDerivedSensorEntityDescription(
        key="status_text",
        name="Status (Text)",
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_status_text,
    ),
    LumenDerivedSensorEntityDescription(
        key="bms_bat_status_inv_text",
        name="Battery Status",
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_battery_status_text,
    ),
    LumenDerivedSensorEntityDescription(
        key="active_fault_text",
        name="Active Fault (Text)",
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_bitmask_text("fault_code", decode_fault_codes),
    ),
    LumenDerivedSensorEntityDescription(
        key="active_warning_text",
        name="Active Warning (Text)",
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_bitmask_text("warning_code", decode_warning_codes),
    ),
    LumenDerivedSensorEntityDescription(
        key="inverter_model",
        name="Inverter Model",
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_passthrough("inverter_model"),
    ),
    LumenDerivedSensorEntityDescription(
        key="firmware_version",
        name="Firmware Version",
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_passthrough("firmware_version"),
    ),
    LumenDerivedSensorEntityDescription(
        key="inverter_time",
        name="Inverter Time",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        icon="mdi:clock-outline",
        compute=_passthrough("inverter_time"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Lumen sensors (including dynamic per-battery BMS sensors) from a config entry."""
    coordinator: LumenCoordinator = entry.runtime_data
    entities: list[SensorEntity] = [LumenSensor(coordinator, description) for description in SENSOR_DESCRIPTIONS]
    entities += [LumenDerivedSensor(coordinator, description) for description in DERIVED_DESCRIPTIONS]
    entities.append(LumenLoadPercentageSensor(coordinator))
    entities.append(LumenDataReceivedSensor(coordinator))
    entities.append(LumenUndecodedRegistersSensor(coordinator))

    if coordinator.read_only:
        entities.extend(_build_readonly_setting_sensors(coordinator))

    known_batteries: set[str] = set()

    def _build_battery_entities(serial: str) -> list[SensorEntity]:
        """Create the full BMS sensor set for a single battery serial."""
        known_batteries.add(serial)
        return [
            *(LumenBatterySensor(coordinator, description, serial) for description in BATTERY_SENSOR_DESCRIPTIONS),
            LumenBatteryLastSeenSensor(coordinator, serial),
        ]

    initial_serials = set(coordinator.explicit_battery_serials)
    if coordinator.battery_auto_discover:
        initial_serials |= set(coordinator.batteries)
    for serial in sorted(initial_serials):
        entities.extend(_build_battery_entities(serial))

    settings = {**entry.data, **entry.options}
    parallel_group_name = str(settings.get(CONF_PARALLEL_GROUP, DEFAULT_PARALLEL_GROUP)).strip()
    if parallel_group_name:
        group = get_parallel_group(hass, parallel_group_name)
        if group is not None and group.owner_entry_id == entry.entry_id:
            entities.extend(build_parallel_group_sensors(group))

    async_add_entities(entities)

    if coordinator.battery_auto_discover:

        @callback
        def _discover_new_batteries() -> None:
            """Add entities dynamically when a new battery serial appears in 5000+ traffic."""
            new_entities: list[SensorEntity] = []
            for serial in sorted(coordinator.batteries):
                if serial not in known_batteries:
                    new_entities.extend(_build_battery_entities(serial))
            if new_entities:
                async_add_entities(new_entities)

        entry.async_on_unload(coordinator.async_add_listener(_discover_new_batteries))


class LumenSensor(LumenEntity, SensorEntity):
    """A single decoded register surfaced as a sensor."""

    entity_description: LumenSensorEntityDescription

    def __init__(self, coordinator: LumenCoordinator, description: LumenSensorEntityDescription) -> None:
        """Initialise the sensor from its description."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.serial_id}_{description.key}"
        self._attr_device_info = coordinator.device_info_for_key(description.key)

    @property
    def native_value(self) -> float | int | str | None:
        """Return the latest decoded value for this register."""
        return self.coordinator.data.get(self.entity_description.register_key)

    def _state_fingerprint(self) -> object:
        """Fingerprint by this sensor's decoded register value."""
        return self.native_value


class LumenDerivedSensor(LumenEntity, SensorEntity):
    """A sensor whose value is computed from several decoded registers."""

    entity_description: LumenDerivedSensorEntityDescription

    def __init__(self, coordinator: LumenCoordinator, description: LumenDerivedSensorEntityDescription) -> None:
        """Initialise the derived sensor from its description."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.serial_id}_{description.key}"
        self._attr_device_info = coordinator.device_info_for_key(description.key)

    @property
    def native_value(self) -> float | str | None:
        """Compute the value from the coordinator's decoded data."""
        return self.entity_description.compute(self.coordinator.data)

    def _state_fingerprint(self) -> object:
        """Fingerprint by this derived sensor's computed value."""
        return self.native_value


class LumenLoadPercentageSensor(LumenEntity, SensorEntity):
    """Percentage of configured inverter rated power currently serving load."""

    _attr_name = "Load Percentage"
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:gauge"

    def __init__(self, coordinator: LumenCoordinator) -> None:
        """Initialise the load percentage sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial_id}_load_percentage"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> float | None:
        """Compute current load as a percentage of rated power."""
        rated = self.coordinator.rated_power
        if rated <= 0:
            return None
        data = self.coordinator.data
        status = data.get("status")
        if status == 64:
            power = data.get("power_to_eps")
        else:
            power = data.get("home_consumption")
            if not isinstance(power, int | float):
                power = data.get("on_grid_load_power")
        if not isinstance(power, int | float):
            return None
        return round((float(power) / rated) * 100.0, 1)

    def _state_fingerprint(self) -> object:
        """Fingerprint by the computed load percentage."""
        return self.native_value


class LumenBatterySensor(LumenEntity, SensorEntity):
    """A per-battery BMS telemetry sensor attached to a battery sub-device."""

    entity_description: LumenSensorEntityDescription

    def __init__(
        self,
        coordinator: LumenCoordinator,
        description: LumenSensorEntityDescription,
        serial: str,
    ) -> None:
        """Initialise the battery sensor for ``serial``."""
        super().__init__(coordinator)
        self.entity_description = description
        self._serial = serial
        self._attr_unique_id = f"{coordinator.serial_id}_batt_{serial}_{description.key}"
        self._attr_device_info = coordinator.battery_device_info(serial)

    @property
    def native_value(self) -> float | int | str | None:
        """Return the latest decoded metric for this battery pack."""
        pack = self.coordinator.batteries.get(self._serial)
        if pack is None:
            return None
        return pack.get(self.entity_description.register_key)

    def _state_fingerprint(self) -> object:
        """Fingerprint by this battery sensor's metric value."""
        return self.native_value


class LumenBatteryLastSeenSensor(LumenEntity, SensorEntity):
    """Timestamp when telemetry was last received for a specific battery pack."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_name = "Last Seen"

    def __init__(self, coordinator: LumenCoordinator, serial: str) -> None:
        """Initialise the per-battery last-seen timestamp sensor for ``serial``."""
        super().__init__(coordinator)
        self._serial = serial
        self._attr_unique_id = f"{coordinator.serial_id}_batt_{serial}_last_seen"
        self._attr_device_info = coordinator.battery_device_info(serial)

    @property
    def native_value(self) -> datetime | None:
        """Return when telemetry was last seen for this battery pack, or None."""
        return self.coordinator.battery_last_seen.get(self._serial)

    def _state_fingerprint(self) -> object:
        """Fingerprint by this battery pack's last-seen timestamp."""
        return self.native_value


class LumenDataReceivedSensor(LumenEntity, SensorEntity):
    """Timestamp of the most recent data received from the inverter."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_name = "Data Received"

    def __init__(self, coordinator: LumenCoordinator) -> None:
        """Initialise the data-received timestamp sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial_id}_data_received"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> datetime | None:
        """Return when data was last received, or None before the first response."""
        return self.coordinator.last_received

    def _state_fingerprint(self) -> object:
        """Fingerprint by the last-received timestamp."""
        return self.native_value


class LumenUndecodedRegistersSensor(LumenEntity, SensorEntity):
    """Diagnostic sensor counting registers seen in traffic but absent from the map."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:help-circle-outline"
    _attr_name = "Undecoded registers"

    def __init__(self, coordinator: LumenCoordinator) -> None:
        """Initialise the diagnostic sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial_id}_undecoded_registers"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> int:
        """Return the number of distinct unmapped registers seen so far."""
        return self.coordinator.discovery.count()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """List each unmapped register with its bank, address, last value and sightings."""
        registers = [
            {
                "bank": record.bank.value,
                "address": record.address,
                "last_value": record.last_value,
                "times_seen": record.times_seen,
            }
            for record in sorted(
                self.coordinator.discovery.unknown.values(),
                key=lambda record: (record.bank.value, record.address),
            )
        ]
        return {"registers": registers}

    def _state_fingerprint(self) -> object:
        """Fingerprint by the unknown register count and last-seen values."""
        return tuple(
            (record.bank.value, record.address, record.last_value, record.times_seen)
            for record in sorted(
                self.coordinator.discovery.unknown.values(),
                key=lambda record: (record.bank.value, record.address),
            )
        )


def _build_readonly_setting_sensors(coordinator: LumenCoordinator) -> list[SensorEntity]:
    """Create read-only sensor mirrors of all writable settings when read_only mode is enabled."""
    sensors: list[SensorEntity] = []

    for defn in HOLD_REGISTERS:
        if not defn.writable:
            continue
        device_class, _ = _CLASSES[defn.measurement]
        sensors.append(
            LumenReadOnlySettingSensor(
                coordinator,
                key=defn.key,
                name=defn.name,
                unit=defn.unit,
                device_class=device_class,
                enabled_default=defn.enabled_default,
                value_fn=lambda c, k=defn.key: c.data.get(k),  # type: ignore[misc]
            )
        )

    for flag_reg in FLAG_REGISTERS:
        for flag in flag_reg.flags:
            sensors.append(
                LumenReadOnlySettingSensor(
                    coordinator,
                    key=flag.key,
                    name=flag.name,
                    enabled_default=flag.enabled_default,
                    value_fn=lambda c, k=flag.key: (  # type: ignore[misc]
                        None if c.data.get(k) is None else ("on" if c.data.get(k) else "off")
                    ),
                )
            )

    for sel in SELECT_REGISTERS:
        sensors.append(
            LumenReadOnlySettingSensor(
                coordinator,
                key=sel.key,
                name=sel.name,
                enabled_default=sel.enabled_default,
                value_fn=lambda c, r=sel: (  # type: ignore[misc]
                    decode_select(raw, r) if (raw := c.raw_hold(r.address)) is not None else None
                ),
            )
        )

    time_regs = list(TIME_REGISTERS)
    if coordinator.enable_7day_schedules:
        time_regs.extend(SCHEDULE_7DAY_TIME_REGISTERS)
    for treg in time_regs:
        group = "Schedules" if treg.address >= 500 else None
        sensors.append(
            LumenReadOnlySettingSensor(
                coordinator,
                key=treg.key,
                name=treg.name,
                group=group,
                enabled_default=treg.enabled_default,
                value_fn=lambda c, addr=treg.address: _format_hold_time(c.raw_hold(addr)),  # type: ignore[misc]
            )
        )

    return sensors


def _format_hold_time(raw: int | None) -> str | None:
    """Format a packed HH:MM hold register as ``HH:MM``, or None if unread/out of range."""
    if raw is None:
        return None
    hour, minute = decode_time(raw)
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


class LumenReadOnlySettingSensor(LumenEntity, SensorEntity):
    """Read-only sensor mirror of an inverter setting (used in read-only mode)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: LumenCoordinator,
        *,
        key: str,
        name: str,
        value_fn: Callable[[LumenCoordinator], float | int | str | None],
        unit: str | None = None,
        device_class: SensorDeviceClass | None = None,
        enabled_default: bool = True,
        group: str | None = None,
    ) -> None:
        """Initialise the read-only setting sensor."""
        super().__init__(coordinator)
        self._value_fn = value_fn
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.serial_id}_ro_{key}"
        self._attr_device_info = coordinator.device_info_for_key(key, group=group)
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_entity_registry_enabled_default = enabled_default

    @property
    def native_value(self) -> float | int | str | None:
        """Return the current setting value from the coordinator."""
        return self._value_fn(self.coordinator)

    def _state_fingerprint(self) -> object:
        """Fingerprint by the read-only setting value."""
        return self.native_value
