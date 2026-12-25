"""The Moving Intelligence Live integration."""

from __future__ import annotations

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MovingIntelligenceClient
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
    entry.runtime_data = RuntimeData(client, vehicles, positions)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def vehicles_updated() -> None:
        """Remove vehicles that are gone, and keep the websocket token fresh."""
        _async_remove_stale_devices(hass, entry)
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
