"""Button platform for Lumen — momentary inverter actions."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from luxmodbus import BUTTON_REGISTERS, ButtonRegister

from .coordinator import LumenCoordinator
from .entity import LumenEntity

_ICONS: dict[str, str] = {
    "reboot_inverter": "mdi:restart-alert",
    "clear_detected_phases": "mdi:eraser",
    "clear_parallel_alarm": "mdi:alert-remove",
    "reset_g100_lockout": "mdi:lock-reset",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Lumen button entities from a config entry."""
    coordinator: LumenCoordinator = entry.runtime_data
    entities: list[ButtonEntity] = [LumenButton(coordinator, button) for button in BUTTON_REGISTERS]
    entities.append(LumenSyncTimeButton(coordinator))
    async_add_entities(entities)


class LumenButton(LumenEntity, ButtonEntity):
    """A momentary hold-register action surfaced as a button."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: LumenCoordinator, button: ButtonRegister) -> None:
        """Initialise the button from its register definition."""
        super().__init__(coordinator)
        self._button = button
        self._attr_name = button.name
        self._attr_unique_id = f"{coordinator.serial_id}_{button.key}"
        self._attr_device_info = coordinator.device_info_for_key(button.key)
        self._attr_icon = _ICONS.get(button.key)
        self._attr_entity_registry_enabled_default = button.enabled_default

    async def async_press(self) -> None:
        """Trigger the inverter action."""
        await self.coordinator.async_press_button(self._button)


class LumenSyncTimeButton(LumenEntity, ButtonEntity):
    """Button that synchronises the inverter's clock (HOLD 12-14) to Home Assistant time."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_name = "Sync Inverter Time"
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, coordinator: LumenCoordinator) -> None:
        """Initialise the sync-time button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial_id}_sync_time"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        """Write Home Assistant's current local time to the inverter."""
        await self.coordinator.async_sync_time()
