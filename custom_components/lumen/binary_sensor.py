"""Binary sensor platform for Lumen — connectivity, grid presence, and BMS status."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import LumenCoordinator
from .entity import LumenEntity


def _bms_bit(bit: int) -> Callable[[Mapping[str, Any]], bool | None]:
    """Return an extractor for ``bit`` in the aggregated BMS status input register."""

    def _extract(data: Mapping[str, Any]) -> bool | None:
        """Check whether ``bit`` is set in ``bms_bat_status_inv``."""
        raw = data.get("bms_bat_status_inv")
        if not isinstance(raw, int | float):
            return None
        return bool(int(raw) & (1 << bit))

    return _extract


def _grid_connected(data: Mapping[str, Any]) -> bool | None:
    """Return True when utility grid frequency is non-zero."""
    freq = data.get("grid_frequency")
    if not isinstance(freq, int | float):
        return None
    return freq > 0


@dataclass(frozen=True, kw_only=True)
class LumenBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a derived binary sensor backed by decoded register data."""

    is_on_fn: Callable[[Mapping[str, Any]], bool | None]


BINARY_SENSOR_DESCRIPTIONS: tuple[LumenBinarySensorEntityDescription, ...] = (
    LumenBinarySensorEntityDescription(
        key="grid_connected",
        name="Grid Connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        is_on_fn=_grid_connected,
    ),
    LumenBinarySensorEntityDescription(
        key="bms_charge_allowed",
        name="BMS Charge Allowed",
        is_on_fn=_bms_bit(0),
    ),
    LumenBinarySensorEntityDescription(
        key="bms_discharge_allowed",
        name="BMS Discharge Allowed",
        is_on_fn=_bms_bit(1),
    ),
    LumenBinarySensorEntityDescription(
        key="bms_request_charge",
        name="BMS Request Charge",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=_bms_bit(4),
    ),
    LumenBinarySensorEntityDescription(
        key="bms_request_full_charge",
        name="BMS Request Full Charge",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=_bms_bit(5),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Lumen binary sensors from a config entry."""
    coordinator: LumenCoordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [LumenConnectivitySensor(coordinator)]
    entities += [LumenBinarySensor(coordinator, description) for description in BINARY_SENSOR_DESCRIPTIONS]
    async_add_entities(entities)


class LumenConnectivitySensor(CoordinatorEntity[LumenCoordinator], BinarySensorEntity):
    """Reports whether Lumen is currently receiving data from the inverter."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Connectivity"

    def __init__(self, coordinator: LumenCoordinator) -> None:
        """Initialise the connectivity sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial_id}_connectivity"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        """Stay available so the disconnected state shows as 'off', not unavailable."""
        return True

    @property
    def is_on(self) -> bool:
        """True when the most recent poll of (or push from) the inverter succeeded."""
        return self.coordinator.last_update_success


class LumenBinarySensor(LumenEntity, BinarySensorEntity):
    """A binary sensor computed from decoded inverter registers."""

    entity_description: LumenBinarySensorEntityDescription

    def __init__(self, coordinator: LumenCoordinator, description: LumenBinarySensorEntityDescription) -> None:
        """Initialise the binary sensor from its description."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.serial_id}_{description.key}"
        self._attr_device_info = coordinator.device_info_for_key(description.key)

    @property
    def is_on(self) -> bool | None:
        """Return the binary state computed from coordinator data."""
        return self.entity_description.is_on_fn(self.coordinator.data)

    def _state_fingerprint(self) -> object:
        """Fingerprint by this binary sensor's boolean state."""
        return self.is_on
