"""The Moving Intelligence Live integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MovingIntelligenceClient
from .battery import async_get_battery_results, async_remove_battery_results
from .const import DOMAIN
from .coordinator import (
    MovingIntelligenceConfigEntry,
    PositionCoordinator,
    RuntimeData,
    VehicleCoordinator,
)
from .entity import account_key

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SENSOR,
]


async def async_setup_entry(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> bool:
    """Set up an account from a config entry."""
    client = MovingIntelligenceClient(
        async_get_clientsession(hass), entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD]
    )
    vehicles = VehicleCoordinator(hass, entry, client)
    await vehicles.async_config_entry_first_refresh()
    positions = PositionCoordinator(hass, entry, vehicles)
    # Before the platforms: a low battery must stop the first periodic reading.
    battery = await async_get_battery_results(hass, entry.entry_id)
    entry.runtime_data = RuntimeData(client, vehicles, positions, battery)

    @callback
    def update_devices() -> None:
        """Remove vehicles that are gone, and give the others their current name."""
        _async_remove_stale_devices(hass, entry)
        _async_rename_devices(hass, entry)

    # Listens before the platforms do, so a vehicle that replaces a removed one
    # can take over its entity IDs.
    update_devices()
    entry.async_on_unload(vehicles.async_add_listener(update_devices))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def vehicles_updated() -> None:
        """Keep the websocket token fresh."""
        entry.async_create_background_task(
            hass, positions.stream.async_check_token(), f"{DOMAIN}_check_token"
        )

    vehicles_updated()
    entry.async_on_unload(vehicles.async_add_listener(vehicles_updated))
    positions.async_start()
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> bool:
    """Unload a config entry; its background tasks are cancelled by HA."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    entry: MovingIntelligenceConfigEntry,
    device: dr.DeviceEntry,
) -> bool:
    """Allow deleting a vehicle that the server no longer returns."""
    if entry.state is not ConfigEntryState.LOADED:
        return False
    vehicles = entry.runtime_data.vehicles
    current = {(DOMAIN, str(vehicle_id)) for vehicle_id in vehicles.listed}
    current.add((DOMAIN, account_key(entry)))
    if device.identifiers & current:
        return False
    for vehicle_id in list(vehicles.data.vehicles):
        if (DOMAIN, str(vehicle_id)) in device.identifiers:
            vehicles.async_forget(vehicle_id)
    return True


async def async_remove_entry(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> None:
    """Delete what is stored for an account."""
    await async_remove_battery_results(hass, entry.entry_id)


@callback
def _async_remove_stale_devices(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> None:
    """Remove devices of vehicles that left the account."""
    vehicles = entry.runtime_data.vehicles.data.vehicles
    if not vehicles:
        return
    current = {(DOMAIN, str(vehicle_id)) for vehicle_id in vehicles}
    current.add((DOMAIN, account_key(entry)))
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if not device.identifiers & current:
            registry.async_remove_device(device.id)


@callback
def _async_rename_devices(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> None:
    """Apply names that changed; a name set by the user stays."""
    names = {
        (DOMAIN, str(vehicle_id)): name
        for vehicle_id, name in entry.runtime_data.vehicles.data.names.items()
    }
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        for identifier in device.identifiers & names.keys():
            registry.async_update_device(device.id, name=names[identifier])
