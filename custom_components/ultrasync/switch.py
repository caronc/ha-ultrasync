"""Support for turning the UltraSync area chime on and off."""

from typing import Any, Optional

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DATA_COORDINATOR, DEFAULT_NAME, DOMAIN
from .coordinator import UltraSyncDataUpdateCoordinator
from .entity import UltraSyncEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one UltraSync chime switch for each area."""
    coordinator: UltraSyncDataUpdateCoordinator = hass.data[DOMAIN][
        entry.entry_id
    ][DATA_COORDINATOR]

    # The first poll has already run, so the panel's areas are known
    entry_name = entry.data.get(CONF_NAME, DEFAULT_NAME)
    async_add_entities(
        UltraSyncChimeSwitch(coordinator, entry.entry_id, entry_name, area)
        for area in coordinator.areas
    )


class UltraSyncChimeSwitch(UltraSyncEntity, SwitchEntity):
    """The chime of one UltraSync area.

    With the chime on, the keypad beeps whenever a door or window in the
    area opens.
    """

    _attr_icon = "mdi:bell-ring"

    def __init__(
        self,
        coordinator: UltraSyncDataUpdateCoordinator,
        entry_id: str,
        entry_name: str,
        area: dict[str, Any],
    ) -> None:
        """Initialize the chime switch for one area."""

        # The area's position on the panel (starting at 0)
        self._bank = area["bank"]
        self._attr_unique_id = f"{entry_id}_chime_{self._bank}"

        super().__init__(
            coordinator=coordinator,
            entry_id=entry_id,
            entry_name=entry_name,
            name=f"{entry_name} {area['name']} Chime",
        )

    @property
    def is_on(self) -> Optional[bool]:
        """Return True when the area's chime is on."""
        # Look the area up by bank; the list is rebuilt on every poll
        area = next(
            (a for a in self.coordinator.areas if a["bank"] == self._bank), None
        )
        if area is None:
            # The area vanished from the panel; report its chime as unknown
            return None

        # The panel reports the chime as one of the area's state flags
        return area.get("states", {}).get("chime")

    def _set_chime(self, state: bool) -> bool:
        """Turn this area's chime on or off, between polls."""
        # Areas are numbered from 1 when sending, but banks start at 0
        return self.coordinator.call_panel(
            self.coordinator.hub.set_chime, areas=self._bank + 1, state=state
        )

    async def _async_send(self, state: bool) -> None:
        """Send the chime setting and refresh, raising an error if the panel refused."""
        if not await self.hass.async_add_executor_job(self._set_chime, state):
            # Let the user see the failure instead of a silently unchanged switch
            raise HomeAssistantError(
                f"UltraSync could not turn {'on' if state else 'off'} {self.name}"
            )

        # Show the new state as soon as the panel reports it
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the chime on."""
        await self._async_send(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the chime off."""
        await self._async_send(False)
