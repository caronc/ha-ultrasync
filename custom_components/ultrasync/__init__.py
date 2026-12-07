"""The Interlogix/Hills ComNav UltraSync Hub component."""

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from ultrasync import AlarmScene
from ultrasync.common import NX595EVendor
import voluptuous as vol

from .const import (
    DATA_COORDINATOR,
    DATA_UNDO_UPDATE_LISTENER,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    SENSORS,
    SERVICE_AWAY,
    SERVICE_DISARM,
    SERVICE_STAY,
    SERVICE_FIRE,
    SERVICE_MEDICAL,
    SERVICE_PANIC,
    SERVICE_BYPASS,
    SERVICE_UNBYPASS,
    SERVICE_SWITCH
)
from .coordinator import UltraSyncDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor", "alarm_control_panel", "switch"]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the UltraSync integration."""
    hass.data.setdefault(DOMAIN, {})

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up UltraSync from a config entry."""
    if not entry.options:
        options = {
            CONF_SCAN_INTERVAL: entry.data.get(
                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
            ),
        }
        hass.config_entries.async_update_entry(entry, options=options)

    coordinator = UltraSyncDataUpdateCoordinator(
        hass,
        config=entry.data,
        options=entry.options,
    )

    await coordinator.async_refresh()

    if not coordinator.last_update_success:
        raise ConfigEntryNotReady

    hass.data[DOMAIN][entry.entry_id] = {
        DATA_COORDINATOR: coordinator,
        DATA_UNDO_UPDATE_LISTENER: [],
        SENSORS: {},
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Listen for setting changes only once setup has worked. A setup that
    # fails part way is never unloaded, so a listener added earlier would
    # stay behind (one more each retry) and reload the entry several times.
    hass.data[DOMAIN][entry.entry_id][DATA_UNDO_UPDATE_LISTENER].append(
        entry.add_update_listener(_async_update_listener)
    )

    _async_register_services(hass, coordinator)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = all(
        await asyncio.gather(
            *[
                hass.config_entries.async_forward_entry_unload(entry, component)
                for component in PLATFORMS
            ]
        )
    )

    if unload_ok:
        for unsub in hass.data[DOMAIN][entry.entry_id][DATA_UNDO_UPDATE_LISTENER]:
            unsub()
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


def _async_register_services(
    hass: HomeAssistant,
    coordinator: UltraSyncDataUpdateCoordinator,
) -> None:
    """Register integration-level services."""

    # These handlers are plain functions, so Home Assistant runs them in a
    # worker thread and they are free to wait on the panel.

    def send(method, **kwargs) -> bool:
        """Send a command to the panel between polls, then refresh."""
        with coordinator.hub_lock:
            accepted = method(**kwargs)

        # Show the new state as soon as the panel reports it
        hass.add_job(coordinator.async_request_refresh)
        return accepted

    def set_alarm(state: str) -> None:
        """Set every area, raising an error if the panel refused."""
        if not send(coordinator.hub.set_alarm, state=state):
            # Let the user see the failure instead of a silently unchanged panel
            raise HomeAssistantError(f"UltraSync could not set the alarm to {state}")

    def send_unconfirmed(method, **kwargs) -> None:
        """Send a command whose result can't be relied on."""
        # The library can also report a failure when the panel's reply is empty,
        # or (on ComNav panels) when the zone is already set as asked. That
        # should not stop an automation, so it is only logged.
        if not send(method, **kwargs):
            _LOGGER.warning("UltraSync did not confirm the command: %s", kwargs)

    def away(call) -> None:
        """Service call to set alarm system to 'away' mode in UltraSync Hub."""
        set_alarm(AlarmScene.AWAY)

    def stay(call) -> None:
        """Service call to set alarm system to 'stay' mode in UltraSync Hub."""
        set_alarm(AlarmScene.STAY)
        
    def comnav_only(state: str) -> None:
        """Send a fire, medical or panic alarm, which only ComNav panels accept."""
        # Other panels have no command for these alarms, so show an error
        # instead of sending nothing without a word
        if coordinator.hub.vendor != NX595EVendor.COMNAV:
            raise HomeAssistantError(
                f"The {state} alarm can only be sent to ComNav panels"
            )

        set_alarm(state)

    def fire(call) -> None:
        """Service call to set alarm system to 'fire' mode in UltraSync Hub."""
        comnav_only(AlarmScene.FIRE)

    def medical(call) -> None:
        """Service call to set alarm system to 'medical' mode in UltraSync Hub."""
        comnav_only(AlarmScene.MEDICAL)

    def panic(call) -> None:
        """Service call to set alarm system to 'panic' mode in UltraSync Hub."""
        comnav_only(AlarmScene.PANIC)

    def disarm(call) -> None:
        """Service call to disable alarm in UltraSync Hub."""
        set_alarm(AlarmScene.DISARMED)

    def bypass(call) -> None:
        """Service call to bypass a zone in UltraSync Hub."""
        send_unconfirmed(
            coordinator.hub.set_zone_bypass, state=True, zone=call.data['zone']
        )

    def unbypass(call) -> None:
        """Service call to unbypass a zone in UltraSync Hub."""
        send_unconfirmed(
            coordinator.hub.set_zone_bypass, state=False, zone=call.data['zone']
        )

    def switch(call) -> None:
        """Service call to switch on/off an output control in UltraSync Hub."""
        send_unconfirmed(
            coordinator.hub.set_output_control,
            output=call.data['output'],
            state=call.data['state'],
        )

    # The library only takes whole numbers, but a zone can arrive as 1.0 or "1"
    zone_schema = vol.Schema(
        {vol.Required('zone'): vol.Coerce(int)}, extra=vol.ALLOW_EXTRA
    )

    hass.services.async_register(DOMAIN, SERVICE_AWAY, away, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_STAY, stay, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_FIRE, fire, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_MEDICAL, medical, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_PANIC, panic, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_DISARM, disarm, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_BYPASS, bypass, schema=zone_schema)
    hass.services.async_register(DOMAIN, SERVICE_UNBYPASS, unbypass, schema=zone_schema)
    hass.services.async_register(DOMAIN, SERVICE_SWITCH, switch, schema=vol.Schema({
        vol.Required('output'): vol.Coerce(int),
        vol.Required('state'): vol.Coerce(int),
    }))

async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)
