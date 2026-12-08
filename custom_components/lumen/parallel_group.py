"""Parallel inverter group aggregation and virtual sensor entities for Lumen.

Supports combining multiple independent Lumen coordinators that belong to the
same physical parallel inverter bank into a single virtual Home Assistant device
with aggregated power, energy, battery, grid, and diagnostic sensors.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeGuard

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, MANUFACTURER
from .coordinator import LumenCoordinator

PARALLEL_GROUPS_DATA_KEY = "parallel_groups"

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _normalize_slug(group_name: str) -> str:
    """Normalize a user-provided group name into a lowercase identifier slug."""
    slug = _SLUG_RE.sub("_", group_name.strip().lower()).strip("_")
    return slug or "default"


def _is_number(value: Any) -> TypeGuard[int | float]:
    """Return True when value is an int or float (excluding booleans)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


class ParallelGroup:
    """Represents a logical group of parallel LuxPower inverters.

    Tracks member coordinators by config entry ID, fans in coordinator update
    notifications to subscribed virtual entities, and computes aggregated
    metrics across all registered members.
    """

    def __init__(self, name: str, slug: str) -> None:
        """Initialize an empty parallel inverter group."""
        self.name = name
        self.slug = slug
        self.members: dict[str, LumenCoordinator] = {}
        self.owner_entry_id: str | None = None
        self._listeners: list[Callable[[], None]] = []
        self._member_unsubs: dict[str, Callable[[], None]] = {}

    def device_info(self) -> DeviceInfo:
        """Return virtual Home Assistant DeviceInfo for this parallel group."""
        return DeviceInfo(
            identifiers={(DOMAIN, f"parallel_group_{self.slug}")},
            name=f"{self.name} (Parallel Group)",
            manufacturer=MANUFACTURER,
            model="LuxPower Parallel Inverter Group",
        )

    def add_member(self, entry_id: str, coordinator: LumenCoordinator) -> None:
        """Register or replace a member coordinator and subscribe to its updates."""
        existing_unsub = self._member_unsubs.pop(entry_id, None)
        if existing_unsub is not None:
            existing_unsub()

        self.members[entry_id] = coordinator
        self._member_unsubs[entry_id] = coordinator.async_add_listener(self._notify_listeners)
        if self.owner_entry_id is None:
            self.owner_entry_id = entry_id
        self._notify_listeners()

    def remove_member(self, entry_id: str) -> None:
        """Unregister a member coordinator and clean up its listener subscription."""
        unsub = self._member_unsubs.pop(entry_id, None)
        if unsub is not None:
            unsub()

        removed = self.members.pop(entry_id, None)
        if self.owner_entry_id == entry_id:
            self.owner_entry_id = next(iter(self.members), None)
        if removed is not None:
            self._notify_listeners()

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Subscribe a callback invoked on member updates or membership changes."""
        self._listeners.append(listener)

        def _unsubscribe() -> None:
            """Remove the previously registered listener callback."""
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _unsubscribe

    def _notify_listeners(self) -> None:
        """Invoke all registered group listeners."""
        for listener in list(self._listeners):
            listener()

    def sum_metric(self, *keys: str) -> float | None:
        """Sum numeric values for ``keys`` across all members (None if no data)."""
        values: list[float] = []
        for member in self.members.values():
            data = member.data
            if not isinstance(data, Mapping):
                continue
            for key in keys:
                val = data.get(key)
                if _is_number(val):
                    values.append(float(val))
        return round(sum(values), 1) if values else None

    def diff_metric(self, positive: str, negative: str) -> float | None:
        """Sum ``positive - negative`` across all members (None if no data)."""
        total = 0.0
        found = False
        for member in self.members.values():
            data = member.data
            if not isinstance(data, Mapping):
                continue
            hi = data.get(positive)
            lo = data.get(negative)
            hi_val = float(hi) if _is_number(hi) else None
            lo_val = float(lo) if _is_number(lo) else None
            if hi_val is None and lo_val is None:
                continue
            found = True
            total += (hi_val or 0.0) - (lo_val or 0.0)
        return round(total, 1) if found else None

    def avg_metric(self, key: str) -> float | None:
        """Average numeric values for ``key`` across members, rounded to 1 decimal."""
        values: list[float] = []
        for member in self.members.values():
            data = member.data
            if not isinstance(data, Mapping):
                continue
            val = data.get(key)
            if _is_number(val):
                values.append(float(val))
        return round(sum(values) / len(values), 1) if values else None

    def online_count(self) -> int:
        """Return the number of members whose last update succeeded."""
        return sum(1 for member in self.members.values() if member.last_update_success)

    def member_count(self) -> int:
        """Return the total number of registered member coordinators."""
        return len(self.members)


def _get_registry(hass: HomeAssistant) -> dict[str, ParallelGroup]:
    """Return the parallel group registry dict stored in ``hass.data``."""
    domain_data: dict[str, Any] = hass.data.setdefault(DOMAIN, {})
    registry: dict[str, ParallelGroup] = domain_data.setdefault(PARALLEL_GROUPS_DATA_KEY, {})
    return registry


def register_group_member(
    hass: HomeAssistant,
    group_name: str,
    entry_id: str,
    coordinator: LumenCoordinator,
) -> ParallelGroup:
    """Register a coordinator as a member of the named parallel group."""
    registry = _get_registry(hass)
    slug = _normalize_slug(group_name)
    group = registry.get(slug)
    if group is None:
        group = ParallelGroup(name=group_name.strip() or slug, slug=slug)
        registry[slug] = group
    group.add_member(entry_id, coordinator)
    return group


def unregister_group_member(hass: HomeAssistant, group_name: str, entry_id: str) -> None:
    """Unregister a coordinator from the named parallel group, removing empty groups."""
    domain_data = hass.data.get(DOMAIN)
    if not isinstance(domain_data, dict):
        return
    registry = domain_data.get(PARALLEL_GROUPS_DATA_KEY)
    if not isinstance(registry, dict):
        return

    slug = _normalize_slug(group_name)
    group = registry.get(slug)
    if group is None:
        return

    group.remove_member(entry_id)
    if group.member_count() == 0:
        registry.pop(slug, None)


def get_parallel_group(hass: HomeAssistant, group_name: str) -> ParallelGroup | None:
    """Look up an existing parallel group by name, or return None."""
    domain_data = hass.data.get(DOMAIN)
    if not isinstance(domain_data, dict):
        return None
    registry = domain_data.get(PARALLEL_GROUPS_DATA_KEY)
    if not isinstance(registry, dict):
        return None
    return registry.get(_normalize_slug(group_name))


# --- Aggregated sensor descriptions and entity ------------------------------


def _sum(*keys: str) -> Callable[[ParallelGroup], float | None]:
    """Build a compute callback that sums ``keys`` across a parallel group."""

    def _compute(group: ParallelGroup) -> float | None:
        """Compute the sum metric across all group members."""
        return group.sum_metric(*keys)

    return _compute


def _diff(positive: str, negative: str) -> Callable[[ParallelGroup], float | None]:
    """Build a compute callback that sums ``positive - negative`` across a group."""

    def _compute(group: ParallelGroup) -> float | None:
        """Compute the signed flow difference across all group members."""
        return group.diff_metric(positive, negative)

    return _compute


def _avg(key: str) -> Callable[[ParallelGroup], float | None]:
    """Build a compute callback that averages ``key`` across a parallel group."""

    def _compute(group: ParallelGroup) -> float | None:
        """Compute the average metric across all group members."""
        return group.avg_metric(key)

    return _compute


def _online_count(group: ParallelGroup) -> int:
    """Return the count of online inverters in the parallel group."""
    return group.online_count()


@dataclass(frozen=True, kw_only=True)
class LumenParallelGroupSensorDescription(SensorEntityDescription):
    """Describes an aggregated sensor for a parallel inverter group."""

    compute: Callable[[ParallelGroup], float | int | None]


PARALLEL_GROUP_SENSOR_DESCRIPTIONS: tuple[LumenParallelGroupSensorDescription, ...] = (
    LumenParallelGroupSensorDescription(
        key="total_solar_power",
        name="Total Solar Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("pv1_power", "pv2_power", "pv3_power", "pv4_power", "pv5_power", "pv6_power"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_solar_energy_today",
        name="Total Solar Energy Today",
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
    LumenParallelGroupSensorDescription(
        key="total_solar_energy_total",
        name="Total Solar Energy Total",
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
    LumenParallelGroupSensorDescription(
        key="total_battery_charge_power",
        name="Total Battery Charge Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("battery_charge_power"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_battery_discharge_power",
        name="Total Battery Discharge Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("battery_discharge_power"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_battery_flow",
        name="Total Battery Flow",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_diff("battery_charge_power", "battery_discharge_power"),
    ),
    LumenParallelGroupSensorDescription(
        key="average_battery_soc",
        name="Average Battery SoC",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_avg("soc"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_grid_import_power",
        name="Total Grid Import Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("power_from_grid"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_grid_export_power",
        name="Total Grid Export Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("power_to_grid"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_grid_flow",
        name="Total Grid Flow",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_diff("power_to_grid", "power_from_grid"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_grid_import_energy_today",
        name="Total Grid Import Energy Today",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        compute=_sum("energy_from_grid_today"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_grid_export_energy_today",
        name="Total Grid Export Energy Today",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        compute=_sum("energy_to_grid_today"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_home_consumption",
        name="Total Home Consumption",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("home_consumption"),
    ),
    LumenParallelGroupSensorDescription(
        key="total_eps_power",
        name="Total EPS Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        compute=_sum("power_to_eps"),
    ),
    LumenParallelGroupSensorDescription(
        key="online_inverters",
        name="Online Inverters",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        compute=_online_count,
    ),
)


class LumenParallelGroupSensor(SensorEntity):
    """Virtual sensor aggregating a metric across all inverters in a parallel group."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    entity_description: LumenParallelGroupSensorDescription

    def __init__(self, group: ParallelGroup, description: LumenParallelGroupSensorDescription) -> None:
        """Initialize an aggregated parallel group sensor entity."""
        self._group = group
        self.entity_description = description
        self._attr_unique_id = f"parallel_group_{group.slug}_{description.key}"
        self._attr_device_info = group.device_info()

    async def async_added_to_hass(self) -> None:
        """Subscribe to group updates when the entity is added to Home Assistant."""
        await super().async_added_to_hass()
        self.async_on_remove(self._group.add_listener(self._handle_group_update))

    @callback
    def _handle_group_update(self) -> None:
        """Push updated aggregated state to Home Assistant."""
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Return True when at least one member inverter in the group is online."""
        return self._group.online_count() > 0

    @property
    def native_value(self) -> float | int | None:
        """Compute and return the current aggregated metric value."""
        return self.entity_description.compute(self._group)


def build_parallel_group_sensors(group: ParallelGroup) -> list[SensorEntity]:
    """Create all aggregated sensor entities for a parallel inverter group."""
    return [LumenParallelGroupSensor(group, description) for description in PARALLEL_GROUP_SENSOR_DESCRIPTIONS]
