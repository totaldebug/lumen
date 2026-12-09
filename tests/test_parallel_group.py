"""Unit tests for parallel inverter group aggregation and virtual sensors."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant

from custom_components.lumen.const import DOMAIN, MANUFACTURER
from custom_components.lumen.parallel_group import (
    PARALLEL_GROUP_SENSOR_DESCRIPTIONS,
    LumenParallelGroupSensor,
    ParallelGroup,
    build_parallel_group_sensors,
    get_parallel_group,
    register_group_member,
    unregister_group_member,
)


class FakeCoordinator:
    """Minimal stand-in for LumenCoordinator supporting data and listeners."""

    def __init__(
        self,
        data: dict[str, Any] | None = None,
        *,
        last_update_success: bool = True,
    ) -> None:
        """Initialize the fake coordinator with optional data and status."""
        self.data = data
        self.last_update_success = last_update_success
        self._listeners: list[Callable[[], None]] = []

    def async_add_listener(self, update_callback: Callable[[], None]) -> Callable[[], None]:
        """Register a listener and return an unsubscribe callback."""
        self._listeners.append(update_callback)

        def _unsub() -> None:
            """Remove the registered listener."""
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _unsub

    def trigger_update(
        self,
        data: dict[str, Any] | None = None,
        *,
        last_update_success: bool | None = None,
    ) -> None:
        """Update coordinator state and notify all registered listeners."""
        if data is not None:
            self.data = data
        if last_update_success is not None:
            self.last_update_success = last_update_success
        for listener in list(self._listeners):
            listener()

    @property
    def listener_count(self) -> int:
        """Return the number of currently attached listeners."""
        return len(self._listeners)


def test_register_and_unregister_members_and_owner_tracking(hass: HomeAssistant) -> None:
    """Registering 1, 2, 3 members tracks membership, owner_entry_id, and cleanup."""
    c1 = FakeCoordinator({"pv1_power": 1000})
    c2 = FakeCoordinator({"pv1_power": 1500})
    c3 = FakeCoordinator({"pv1_power": 2000})

    g1 = register_group_member(hass, "Main Bank", "entry_1", c1)  # type: ignore[arg-type]
    assert g1.name == "Main Bank"
    assert g1.slug == "main_bank"
    assert g1.member_count() == 1
    assert g1.owner_entry_id == "entry_1"
    assert c1.listener_count == 1

    g2 = register_group_member(hass, "main-bank", "entry_2", c2)  # type: ignore[arg-type]
    assert g2 is g1
    assert g1.member_count() == 2
    assert g1.owner_entry_id == "entry_1"

    g3 = register_group_member(hass, "  MAIN   BANK  ", "entry_3", c3)  # type: ignore[arg-type]
    assert g3 is g1
    assert g1.member_count() == 3
    assert g1.owner_entry_id == "entry_1"

    # Lookup normalizes the group name.
    assert get_parallel_group(hass, "Main Bank") is g1
    assert get_parallel_group(hass, "main_bank") is g1
    assert get_parallel_group(hass, "unknown") is None

    # Unregistering the owner hands ownership to the next remaining member.
    unregister_group_member(hass, "Main Bank", "entry_1")
    assert g1.member_count() == 2
    assert g1.owner_entry_id == "entry_2"
    assert c1.listener_count == 0

    # Unregistering a non-owner preserves the current owner.
    unregister_group_member(hass, "Main Bank", "entry_3")
    assert g1.member_count() == 1
    assert g1.owner_entry_id == "entry_2"
    assert c3.listener_count == 0

    # Unregistering the last member removes the group from hass.data.
    unregister_group_member(hass, "Main Bank", "entry_2")
    assert g1.member_count() == 0
    assert g1.owner_entry_id is None
    assert c2.listener_count == 0
    assert get_parallel_group(hass, "Main Bank") is None


def test_slug_normalization_fallback_and_reregister(hass: HomeAssistant) -> None:
    """Whitespace-only names fall back to 'default' and re-registration cleans old listeners."""
    c1 = FakeCoordinator({"soc": 50})
    c1_new = FakeCoordinator({"soc": 80})

    group = register_group_member(hass, "   ", "entry_1", c1)  # type: ignore[arg-type]
    assert group.slug == "default"
    assert group.name == "default"
    assert c1.listener_count == 1

    # Re-registering the same entry_id via punctuation-only name swaps the coordinator and unsubscribes the old one.
    group_again = register_group_member(hass, "   !!!   ", "entry_1", c1_new)  # type: ignore[arg-type]
    assert group_again is group
    assert c1.listener_count == 0
    assert c1_new.listener_count == 1
    assert group.avg_metric("soc") == 80.0


def test_unregister_missing_group_is_noop(hass: HomeAssistant) -> None:
    """Unregistering from a nonexistent registry or group does not raise."""
    unregister_group_member(hass, "Missing", "entry_1")
    assert get_parallel_group(hass, "Missing") is None


def test_device_info(hass: HomeAssistant) -> None:
    """Virtual device info uses the expected identifiers, name, manufacturer, and model."""
    c1 = FakeCoordinator({})
    group = register_group_member(hass, "North Array", "entry_1", c1)  # type: ignore[arg-type]
    info = group.device_info()

    assert info["identifiers"] == {(DOMAIN, "parallel_group_north_array")}
    assert info["name"] == "North Array (Parallel Group)"
    assert info["manufacturer"] == MANUFACTURER
    assert info["model"] == "LuxPower Parallel Inverter Group"


def test_aggregation_metrics_with_partial_and_missing_data(hass: HomeAssistant) -> None:
    """sum_metric, diff_metric, and avg_metric handle full, partial, and missing data."""
    c1 = FakeCoordinator(
        {
            "pv1_power": 1200.4,
            "pv2_power": 800.3,
            "battery_charge_power": 500,
            "battery_discharge_power": 0,
            "power_to_grid": 300,
            "power_from_grid": 0,
            "soc": 80,
        }
    )
    c2 = FakeCoordinator(
        {
            "pv1_power": 1000.0,
            "battery_charge_power": 0,
            "battery_discharge_power": 250,
            "power_from_grid": 100,
            "soc": 83,
        }
    )
    c3 = FakeCoordinator(None, last_update_success=False)

    group = register_group_member(hass, "Garage", "e1", c1)  # type: ignore[arg-type]
    register_group_member(hass, "Garage", "e2", c2)  # type: ignore[arg-type]
    register_group_member(hass, "Garage", "e3", c3)  # type: ignore[arg-type]

    assert group.member_count() == 3
    assert group.online_count() == 2

    assert group.sum_metric("pv1_power", "pv2_power", "pv3_power") == 3000.7
    assert group.sum_metric("nonexistent_key") is None

    # Battery flow: (500 - 0) + (0 - 250) = 250.0
    assert group.diff_metric("battery_charge_power", "battery_discharge_power") == 250.0
    # Grid flow: (300 - 0) + (0 - 100) = 200.0
    assert group.diff_metric("power_to_grid", "power_from_grid") == 200.0
    assert group.diff_metric("missing_a", "missing_b") is None

    # Average SoC across c1 (80) and c2 (83), ignoring c3 (None): 81.5
    assert group.avg_metric("soc") == 81.5
    assert group.avg_metric("missing_key") is None


def test_aggregation_ignores_booleans_and_strings(hass: HomeAssistant) -> None:
    """Booleans and non-numeric strings are excluded from numeric aggregations."""
    c1 = FakeCoordinator({"pv1_power": True, "soc": "invalid"})
    group = register_group_member(hass, "TypeCheck", "e1", c1)  # type: ignore[arg-type]

    assert group.sum_metric("pv1_power") is None
    assert group.diff_metric("pv1_power", "soc") is None
    assert group.avg_metric("soc") is None


def test_reactive_listener_fan_in_and_cleanup(hass: HomeAssistant) -> None:
    """Group listeners fire on any member update and stop after unsubscribe or unregister."""
    c1 = FakeCoordinator({"pv1_power": 500})
    c2 = FakeCoordinator({"pv1_power": 700})

    group = register_group_member(hass, "Bank A", "e1", c1)  # type: ignore[arg-type]
    calls = 0

    def _on_update() -> None:
        """Count group update notifications."""
        nonlocal calls
        calls += 1

    unsub = group.add_listener(_on_update)

    # Adding a second member triggers a membership notification.
    register_group_member(hass, "Bank A", "e2", c2)  # type: ignore[arg-type]
    assert calls == 1

    # Updating either coordinator triggers the group listener.
    c1.trigger_update({"pv1_power": 600})
    assert calls == 2
    c2.trigger_update({"pv1_power": 800})
    assert calls == 3

    # Unregistering c2 notifies listeners once, then further c2 updates are ignored.
    unregister_group_member(hass, "Bank A", "e2")
    assert calls == 4
    c2.trigger_update({"pv1_power": 900})
    assert calls == 4

    # Unsubscribing stops all further notifications (and is idempotent).
    unsub()
    unsub()
    c1.trigger_update({"pv1_power": 1000})
    assert calls == 4


def test_build_parallel_group_sensors_values_and_metadata(hass: HomeAssistant) -> None:
    """build_parallel_group_sensors creates all expected sensors with accurate values."""
    c1 = FakeCoordinator(
        {
            "pv1_power": 1000,
            "pv2_power": 500,
            "pv1_energy_today": 5.2,
            "pv2_energy_today": 2.3,
            "pv1_energy_total": 100.0,
            "battery_charge_power": 800,
            "battery_discharge_power": 0,
            "soc": 70,
            "power_from_grid": 0,
            "power_to_grid": 400,
            "energy_from_grid_today": 1.5,
            "energy_to_grid_today": 3.2,
            "home_consumption": 1100,
            "power_to_eps": 200,
        }
    )
    c2 = FakeCoordinator(
        {
            "pv1_power": 1200,
            "pv3_power": 300,
            "pv1_energy_today": 6.0,
            "pv1_energy_total": 150.5,
            "battery_charge_power": 200,
            "battery_discharge_power": 100,
            "soc": 75,
            "power_from_grid": 150,
            "power_to_grid": 0,
            "energy_from_grid_today": 2.0,
            "energy_to_grid_today": 1.8,
            "home_consumption": 900,
            "power_to_eps": 50,
        }
    )
    group = register_group_member(hass, "House Bank", "e1", c1)  # type: ignore[arg-type]
    register_group_member(hass, "House Bank", "e2", c2)  # type: ignore[arg-type]

    sensors = build_parallel_group_sensors(group)
    assert len(sensors) == len(PARALLEL_GROUP_SENSOR_DESCRIPTIONS) == 15

    by_key: dict[str, LumenParallelGroupSensor] = {}
    for entity in sensors:
        assert isinstance(entity, LumenParallelGroupSensor)
        by_key[entity.entity_description.key] = entity

    assert by_key["total_solar_power"].native_value == 3000.0
    assert by_key["total_solar_energy_today"].native_value == 13.5
    assert by_key["total_solar_energy_total"].native_value == 250.5
    assert by_key["total_battery_charge_power"].native_value == 1000.0
    assert by_key["total_battery_discharge_power"].native_value == 100.0
    assert by_key["total_battery_flow"].native_value == 900.0
    assert by_key["average_battery_soc"].native_value == 72.5
    assert by_key["total_grid_import_power"].native_value == 150.0
    assert by_key["total_grid_export_power"].native_value == 400.0
    assert by_key["total_grid_flow"].native_value == 250.0
    assert by_key["total_grid_import_energy_today"].native_value == 3.5
    assert by_key["total_grid_export_energy_today"].native_value == 5.0
    assert by_key["total_home_consumption"].native_value == 2000.0
    assert by_key["total_eps_power"].native_value == 250.0
    assert by_key["online_inverters"].native_value == 2

    # Check metadata on representative sensors.
    solar = by_key["total_solar_power"]
    assert solar.unique_id == "parallel_group_house_bank_total_solar_power"
    assert solar.device_info == group.device_info()
    assert solar.available is True
    assert solar.should_poll is False
    assert solar.has_entity_name is True
    assert solar.entity_description.device_class == SensorDeviceClass.POWER
    assert solar.entity_description.state_class == SensorStateClass.MEASUREMENT

    online = by_key["online_inverters"]
    assert online.entity_description.entity_category == EntityCategory.DIAGNOSTIC
    assert online.entity_description.state_class == SensorStateClass.MEASUREMENT


@pytest.mark.asyncio
async def test_sensor_availability_and_reactive_state_write(hass: HomeAssistant) -> None:
    """Sensor pushes state on coordinator updates and becomes unavailable when all offline."""
    c1 = FakeCoordinator({"pv1_power": 500}, last_update_success=True)
    c2 = FakeCoordinator({"pv1_power": 700}, last_update_success=True)
    group = register_group_member(hass, "Reactive Bank", "e1", c1)  # type: ignore[arg-type]
    register_group_member(hass, "Reactive Bank", "e2", c2)  # type: ignore[arg-type]

    desc = next(d for d in PARALLEL_GROUP_SENSOR_DESCRIPTIONS if d.key == "total_solar_power")
    sensor = LumenParallelGroupSensor(group, desc)
    sensor.hass = hass
    sensor.async_write_ha_state = MagicMock()  # type: ignore[method-assign]

    await sensor.async_added_to_hass()
    assert sensor.available is True
    assert sensor.native_value == 1200.0

    # Coordinator update triggers async_write_ha_state and updates value.
    c1.trigger_update({"pv1_power": 900})
    assert sensor.async_write_ha_state.call_count == 1
    assert sensor.native_value == 1600.0

    # One member offline: still available.
    c1.trigger_update(last_update_success=False)
    assert sensor.available is True
    assert sensor.async_write_ha_state.call_count == 2

    # All members offline: unavailable.
    c2.trigger_update(last_update_success=False)
    assert sensor.available is False
    assert sensor.async_write_ha_state.call_count == 3

    # Removing the entity unsubscribes from group updates.
    await sensor.async_will_remove_from_hass()
    # Run registered on_remove callbacks as HA does during entity removal.
    for remove_cb in list(sensor._on_remove or []):
        remove_cb()
    c1.trigger_update({"pv1_power": 100}, last_update_success=True)
    assert sensor.async_write_ha_state.call_count == 3


def test_empty_parallel_group_defaults() -> None:
    """An empty ParallelGroup reports zero members/online and None for all metrics."""
    group = ParallelGroup(name="Empty", slug="empty")
    assert group.member_count() == 0
    assert group.online_count() == 0
    assert group.sum_metric("pv1_power") is None
    assert group.diff_metric("power_to_grid", "power_from_grid") is None
    assert group.avg_metric("soc") is None
