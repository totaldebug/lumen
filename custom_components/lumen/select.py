"""Select platform for Lumen — enumerated hold-register settings (working mode)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from luxmodbus import SELECT_REGISTERS, SelectRegister, decode_select

from .coordinator import LumenCoordinator
from .entity import LumenEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Lumen select entities from a config entry."""
    coordinator: LumenCoordinator = entry.runtime_data
    async_add_entities(LumenSelect(coordinator, register) for register in SELECT_REGISTERS)


class LumenSelect(LumenEntity, SelectEntity):
    """An enumerated bitfield within a hold register surfaced as a select."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: LumenCoordinator, register: SelectRegister) -> None:
        """Initialise the select from its register definition."""
        super().__init__(coordinator)
        self._register = register
        self._attr_name = register.name
        self._attr_unique_id = f"{coordinator.serial_id}_{register.key}"
        self._attr_device_info = coordinator.device_info_for_key(register.key)
        self._attr_options = list(register.options)
        self._attr_entity_registry_enabled_default = register.enabled_default

    @property
    def current_option(self) -> str | None:
        """Return the selected option, or None if not yet read."""
        raw = self.coordinator.raw_hold(self._register.address)
        return decode_select(raw, self._register) if raw is not None else None

    def _state_fingerprint(self) -> tuple[str | None]:
        """Fingerprint the selected option to skip unchanged HA state writes."""
        return (self.current_option,)

    async def async_select_option(self, option: str) -> None:
        """Write the chosen option to the register via serialized read-modify-write."""
        await self.coordinator.async_set_select(self._register, option)
