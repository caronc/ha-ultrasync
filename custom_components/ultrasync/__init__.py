"""The Interlogix/Hills ComNav UltraSync Hub component."""

import asyncio
from functools import partial
from threading import Event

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

    _async_register_services(hass, entry, coordinator)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    entry_data = hass.data[DOMAIN][entry.entry_id]
    coordinator = entry_data[DATA_COORDINATOR]
    coordinator.commands_paused.set()
    unload_ok = False
    try:
        # Keep refreshes from publishing while platforms are being removed.
        async with coordinator.refresh_lock:
            unload_ok = all(
                await asyncio.gather(
                    *[
                        hass.config_entries.async_forward_entry_unload(entry, component)
                        for component in PLATFORMS
                    ]
                )
            )
            if unload_ok:
                for unsub in entry_data[DATA_UNDO_UPDATE_LISTENER]:
                    unsub()
                hass.data[DOMAIN].pop(entry.entry_id)
                await coordinator.async_stop_panel()
    finally:
        if not unload_ok:
            coordinator.commands_paused.clear()

    return unload_ok


def _async_register_services(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: UltraSyncDataUpdateCoordinator,
) -> None:
    """Register integration-level services."""

    async def run_command(command) -> None:
        """Run the hub command and refresh while its state catches up."""
        cancelled = Event()

        def call_hub() -> None:
            if not cancelled.is_set():
                command()

        async def delayed_refreshes() -> None:
            # The hub can update its sequence values after the command returns.
            for delay in (0.5, 1.0, 2.0, 4.0):
                await asyncio.sleep(delay)
                await coordinator.async_refresh()

        async def command_and_refresh() -> None:
            worker = hass.async_add_executor_job(coordinator.call_panel, call_hub)
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                # The worker may still be waiting for the panel session.
                cancelled.set()
                await asyncio.gather(worker, return_exceptions=True)
                raise
            # Explicit refreshes keep the retry cadence independent of debouncing.
            await coordinator.async_refresh()
            entry.async_create_background_task(
                hass, delayed_refreshes(), "UltraSync post-command refreshes"
            )

        entry_data = hass.data[DOMAIN].get(entry.entry_id, {})
        if entry_data.get(DATA_COORDINATOR) is not coordinator:
            raise HomeAssistantError("The UltraSync config entry is not loaded")
        if coordinator.commands_paused.is_set():
            raise HomeAssistantError("The UltraSync config entry is unloading")

        task = entry.async_create_background_task(
            hass, command_and_refresh(), "UltraSync service command"
        )
        try:
            await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise HomeAssistantError(
                "The UltraSync service call was interrupted by an integration unload"
            ) from None

    async def away(call) -> None:
        """Set the alarm system to away mode."""
        await run_command(partial(coordinator.hub.set_alarm, state=AlarmScene.AWAY))

    async def stay(call) -> None:
        """Set the alarm system to stay mode."""
        await run_command(partial(coordinator.hub.set_alarm, state=AlarmScene.STAY))

    async def comnav_only(state: str) -> None:
        """Send a fire, medical or panic alarm, which only ComNav panels accept."""
        if coordinator.hub.vendor != NX595EVendor.COMNAV:
            raise HomeAssistantError(
                f"The {state} alarm can only be sent to ComNav panels"
            )

        await run_command(partial(coordinator.hub.set_alarm, state=state))

    async def fire(call) -> None:
        """Send a fire alarm."""
        await comnav_only(AlarmScene.FIRE)

    async def medical(call) -> None:
        """Send a medical alarm."""
        await comnav_only(AlarmScene.MEDICAL)

    async def panic(call) -> None:
        """Send a panic alarm."""
        await comnav_only(AlarmScene.PANIC)

    async def disarm(call) -> None:
        """Disarm the alarm system."""
        await run_command(partial(coordinator.hub.set_alarm, state=AlarmScene.DISARMED))

    async def bypass(call) -> None:
        """Bypass a zone."""
        await run_command(
            partial(coordinator.hub.set_zone_bypass, state=True, zone=call.data['zone'])
        )

    async def unbypass(call) -> None:
        """Remove a zone bypass."""
        await run_command(
            partial(coordinator.hub.set_zone_bypass, state=False, zone=call.data['zone'])
        )

    async def switch(call) -> None:
        """Switch an output on or off."""
        await run_command(
            partial(
                coordinator.hub.set_output_control,
                output=call.data['output'],
                state=call.data['state'],
            )
        )

    hass.services.async_register(DOMAIN, SERVICE_AWAY, away, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_STAY, stay, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_FIRE, fire, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_MEDICAL, medical, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_PANIC, panic, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_DISARM, disarm, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, SERVICE_BYPASS, bypass)
    hass.services.async_register(DOMAIN, SERVICE_UNBYPASS, unbypass)
    hass.services.async_register(DOMAIN, SERVICE_SWITCH, switch, schema=vol.Schema({
        vol.Required('output'): vol.Coerce(int),
        vol.Required('state'): vol.Coerce(int),
    }))

async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)
