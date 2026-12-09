"""Shared base entity for Lumen platforms."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import LumenCoordinator

_UNSET = object()


class LumenEntity(CoordinatorEntity[LumenCoordinator]):
    """Base CoordinatorEntity that skips redundant HA state writes when unchanged."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LumenCoordinator) -> None:
        """Initialise the base entity."""
        super().__init__(coordinator)
        self._last_fingerprint: object = _UNSET

    def _state_fingerprint(self) -> object:
        """Return a hashable/comparable state fingerprint, or None to always write state."""
        return None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state only when availability or the entity's own value changed."""
        value_fp = self._state_fingerprint()
        if value_fp is not None:
            fingerprint = (self.available, value_fp)
            if fingerprint == self._last_fingerprint:
                return
            self._last_fingerprint = fingerprint
        super()._handle_coordinator_update()
