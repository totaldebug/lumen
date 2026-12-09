"""Diagnostics support for the Lumen integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from . import LumenConfigEntry
from .const import CONF_DONGLE_SERIAL, CONF_SERIAL

# Host and hardware serials are redacted so diagnostics dumps can be shared safely in bug reports.
TO_REDACT = {CONF_HOST, CONF_DONGLE_SERIAL, CONF_SERIAL, "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: LumenConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a Lumen config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data or {}
    input_regs = coordinator.raw_input_snapshot()
    hold_regs = coordinator.raw_hold_snapshot()
    unknown_registers = [
        {
            "bank": record.bank.value,
            "address": record.address,
            "last_value": record.last_value,
            "times_seen": record.times_seen,
        }
        for record in sorted(
            coordinator.discovery.unknown.values(),
            key=lambda record: (record.bank.value, record.address),
        )
    ]

    return {
        "entry": {
            "title": entry.title,
            "version": entry.version,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": (
                coordinator.update_interval.total_seconds() if coordinator.update_interval is not None else None
            ),
            "last_received": coordinator.last_received.isoformat() if coordinator.last_received is not None else None,
            "poll_count": coordinator.poll_count,
            "hold_poll_count": coordinator.hold_poll_count,
            "failed_updates": coordinator.failed_updates,
            "is_recovering": coordinator.is_recovering,
            "rejected_corrupt_frames": coordinator.rejected_corrupt_frames,
            "block_size": coordinator.block_size,
            "connection_retries": coordinator.connection_retries,
            "battery_last_seen": {
                serial: ts.isoformat() for serial, ts in sorted(coordinator.battery_last_seen.items())
            },
        },
        "inverter": {
            "inverter_model": data.get("inverter_model"),
            "firmware_version": data.get("firmware_version"),
        },
        "registers": {
            "input": {str(address): value for address, value in sorted(input_regs.items())},
            "hold": {str(address): value for address, value in sorted(hold_regs.items())},
            "battery": {
                serial: {str(offset): value for offset, value in sorted(offsets.items())}
                for serial, offsets in sorted(coordinator.battery_raw_snapshot().items())
            },
        },
        "discovery": {
            "unknown_count": coordinator.discovery.count(),
            "unknown": unknown_registers,
        },
    }
