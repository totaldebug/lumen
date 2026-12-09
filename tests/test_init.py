"""End-to-end setup tests for the Lumen integration."""

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumen.const import (
    CONF_DONGLE_SERIAL,
    CONF_MODE,
    CONF_SERIAL,
    DOMAIN,
    MODE_CLIENT,
)

from .fake_transport import FakeTransport

DATA = {
    CONF_NAME: "Lumen",
    CONF_HOST: "1.2.3.4",
    CONF_PORT: 8000,
    CONF_MODE: MODE_CLIENT,
    CONF_DONGLE_SERIAL: "BA12345678",
    CONF_SERIAL: "1234567890",
}


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    """Add and return a Lumen config entry."""
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="BA12345678", title="Lumen")
    entry.add_to_hass(hass)
    return entry


async def test_setup_creates_sensors_with_values(hass: HomeAssistant) -> None:
    """Setting up the entry creates sensors populated from the decoded registers."""
    entry = _entry(hass)
    with patch("custom_components.lumen.ClientTransport", FakeTransport):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.lumen_battery_voltage").state == "0.4"
    assert hass.states.get("sensor.lumen_solar_voltage_array_1").state == "0.1"


async def test_inverter_is_connected_via_dongle(hass: HomeAssistant) -> None:
    """The inverter device hangs off the dongle device via via_device."""
    entry = _entry(hass)
    with patch("custom_components.lumen.ClientTransport", FakeTransport):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    device_registry = dr.async_get(hass)
    dongle = device_registry.async_get_device_by_identifier((DOMAIN, "BA12345678"), entry.entry_id)
    inverter = device_registry.async_get_device_by_identifier((DOMAIN, "1234567890"), entry.entry_id)
    assert dongle is not None
    assert inverter is not None
    assert inverter.via_device_id == dongle.id


async def test_unload(hass: HomeAssistant) -> None:
    """The entry unloads cleanly."""
    entry = _entry(hass)
    with patch("custom_components.lumen.ClientTransport", FakeTransport):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_build_transport_modbus_tcp_and_rtu(hass: HomeAssistant) -> None:
    """_build_transport constructs ModbusTcpTransport and ModbusRtuTransport cleanly."""
    from luxmodbus import ModbusRtuTransport, ModbusTcpTransport

    from custom_components.lumen import _build_transport
    from custom_components.lumen.const import (
        CONF_BAUDRATE,
        CONF_SERIAL_PORT,
        CONF_UNIT_ID,
        MODE_MODBUS_RTU,
        MODE_MODBUS_TCP,
    )

    tcp_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **DATA,
            CONF_MODE: MODE_MODBUS_TCP,
            CONF_PORT: 502,
            CONF_UNIT_ID: 3,
        },
        unique_id="modbus_tcp_1234567890",
    )
    tcp_transport, tcp_client_mode = _build_transport(tcp_entry)
    assert isinstance(tcp_transport, ModbusTcpTransport)
    assert tcp_client_mode is True

    rtu_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **DATA,
            CONF_MODE: MODE_MODBUS_RTU,
            CONF_SERIAL_PORT: "/dev/ttyUSB0",
            CONF_BAUDRATE: 19200,
            CONF_UNIT_ID: 2,
        },
        unique_id="modbus_rtu_1234567890",
    )
    rtu_transport, rtu_client_mode = _build_transport(rtu_entry)
    assert isinstance(rtu_transport, ModbusRtuTransport)
    assert rtu_client_mode is True


async def test_parallel_group_setup_and_unload(hass: HomeAssistant) -> None:
    """Two entries sharing a parallel_group register together and create one set of group sensors."""
    from custom_components.lumen.const import CONF_PARALLEL_GROUP
    from custom_components.lumen.parallel_group import get_parallel_group

    entry1 = MockConfigEntry(
        domain=DOMAIN,
        data={**DATA, CONF_PARALLEL_GROUP: "Main Stack"},
        unique_id="BA12345678",
        title="Inverter 1",
    )
    entry2 = MockConfigEntry(
        domain=DOMAIN,
        data={
            **DATA,
            CONF_DONGLE_SERIAL: "BA87654321",
            CONF_SERIAL: "0987654321",
            CONF_PARALLEL_GROUP: "Main Stack",
        },
        unique_id="BA87654321",
        title="Inverter 2",
    )
    entry1.add_to_hass(hass)
    entry2.add_to_hass(hass)

    with patch("custom_components.lumen.ClientTransport", FakeTransport):
        assert await hass.config_entries.async_setup(entry1.entry_id)
        await hass.async_block_till_done()

    assert entry1.state is ConfigEntryState.LOADED
    assert entry2.state is ConfigEntryState.LOADED

    group = get_parallel_group(hass, "Main Stack")
    assert group is not None
    assert group.member_count() == 2
    assert group.owner_entry_id == entry1.entry_id
    state = hass.states.get("sensor.main_stack_parallel_group_online_inverters")
    assert state is not None
    assert state.state == "2"

    assert await hass.config_entries.async_unload(entry1.entry_id)
    assert await hass.config_entries.async_unload(entry2.entry_id)
    await hass.async_block_till_done()
    assert get_parallel_group(hass, "Main Stack") is None


def test_device_info_as_dict_prefers_as_dict_method() -> None:
    """Dataclass-style DeviceInfo (HA 2026.11+) is converted via .as_dict() without dict unpacking."""
    from custom_components.lumen.coordinator import _device_info_as_dict

    class _FakeDataclassDeviceInfo:
        def as_dict(self) -> dict[str, object]:
            return {"identifiers": {(DOMAIN, "ABC")}, "name": "Lumen"}

    assert _device_info_as_dict(_FakeDataclassDeviceInfo()) == {  # type: ignore[arg-type]
        "identifiers": {(DOMAIN, "ABC")},
        "name": "Lumen",
    }
    assert _device_info_as_dict({"identifiers": {(DOMAIN, "XYZ")}, "name": "Legacy"}) == {
        "identifiers": {(DOMAIN, "XYZ")},
        "name": "Legacy",
    }


def test_build_device_info_uses_via_device_id_when_supported() -> None:
    """When HA supports via_device_id, _build_device_info emits via_device_id instead of via_device."""
    from custom_components.lumen import coordinator as coord_mod

    with (
        patch.object(coord_mod, "_SUPPORTS_VIA_DEVICE_ID", True),
        patch.object(coord_mod, "DeviceInfo", side_effect=lambda **kw: kw),
    ):
        info = coord_mod._build_device_info(
            identifiers={(DOMAIN, "INV1")},
            name="Lumen",
            manufacturer="LuxPower",
            model="LuxPower Inverter",
            serial_number="INV1",
            via_device_id="dev-id-123",
            via_device=(DOMAIN, "DONGLE1"),
        )
    assert info["via_device_id"] == "dev-id-123"
    assert "via_device" not in info


async def test_setup_with_matching_dongle_and_inverter_serials_avoids_self_via_device(hass: HomeAssistant) -> None:
    """When dongle_serial == serial, setup must not set via_device / via_device_id to itself."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_NAME: "Lumen",
            CONF_HOST: "192.168.1.50",
            CONF_PORT: 8000,
            CONF_MODE: MODE_CLIENT,
            CONF_DONGLE_SERIAL: "BA30502398",
            CONF_SERIAL: "BA30502398",
        },
        unique_id="BA30502398",
        title="Lumen",
    )
    entry.add_to_hass(hass)

    with patch("custom_components.lumen.ClientTransport", FakeTransport):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier((DOMAIN, "BA30502398"), entry.entry_id)
    assert device is not None
    assert device.via_device_id is None
    assert device.model == "LuxPower Inverter"


def test_manifest_keys_sorted_and_config_schema_defined() -> None:
    """Manifest keys follow hassfest ordering and CONFIG_SCHEMA is defined."""
    import json
    from pathlib import Path

    import custom_components.lumen as lumen_init

    assert hasattr(lumen_init, "CONFIG_SCHEMA")
    assert callable(lumen_init.CONFIG_SCHEMA)

    manifest_path = Path(__file__).resolve().parent.parent / "custom_components" / "lumen" / "manifest.json"
    keys = list(json.loads(manifest_path.read_text(encoding="utf-8")).keys())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])
