"""Support for UltraSync zones as binary sensors."""

from typing import Any, Optional

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from ultrasync.common import ZoneStatus

from .const import DATA_COORDINATOR, DEFAULT_NAME, DOMAIN
from .coordinator import UltraSyncDataUpdateCoordinator
from .entity import UltraSyncEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one UltraSync binary sensor for each zone."""
    coordinator: UltraSyncDataUpdateCoordinator = hass.data[DOMAIN][
        entry.entry_id
    ][DATA_COORDINATOR]

    # The first poll has already run, so the panel's zones are known
    entry_name = entry.data.get(CONF_NAME, DEFAULT_NAME)
    async_add_entities(
        UltraSyncZoneBinarySensor(coordinator, entry.entry_id, entry_name, zone)
        for zone in coordinator.zones
    )


class UltraSyncZoneBinarySensor(UltraSyncEntity, BinarySensorEntity):
    """One UltraSync zone: on while the zone is open or triggered."""

    def __init__(
        self,
        coordinator: UltraSyncDataUpdateCoordinator,
        entry_id: str,
        entry_name: str,
        zone: dict[str, Any],
    ) -> None:
        """Initialize the binary sensor for one zone."""

        # The zone's position on the panel (starting at 0)
        self._bank = zone["bank"]
        self._attr_unique_id = f"{entry_id}_zone_binary_{self._bank}"

        zone_name = (zone.get("name") or "").strip() or f"Zone {self._bank + 1}"

        super().__init__(
            coordinator=coordinator,
            entry_id=entry_id,
            entry_name=entry_name,
            name=f"{entry_name} {zone_name}",
        )

    @property
    def _zone(self) -> Optional[dict[str, Any]]:
        """Return this zone from the latest poll, if the panel still has it."""
        # Look the zone up by bank; the list is rebuilt on every poll
        return next(
            (z for z in self.coordinator.zones if z["bank"] == self._bank), None
        )

    @property
    def available(self) -> bool:
        """Return False when the panel can't be read or dropped this zone."""
        return super().available and self._zone is not None

    @property
    def is_on(self) -> Optional[bool]:
        """Return True when the zone is open or triggered."""
        zone = self._zone
        if zone is None:
            return None

        # NX-596 panels report an open zone as its own flag. Their status text
        # can't be used, since an open zone that is also in alarm reads "Alarm".
        fault = zone.get("states", {}).get("fault")
        if fault is not None:
            return fault

        return zone.get("status") == ZoneStatus.NOT_READY

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the panel's own status text for the zone."""
        zone = self._zone
        return {"status": zone.get("status")} if zone else {}
