"""Diagnostics for the Moving Intelligence Live integration.

Every field is listed explicitly. Nothing is copied from the config entry or a
response, so new fields from the server can't leak personal data.
"""

from __future__ import annotations

from typing import Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_ENABLED, CONF_INTERVAL
from .coordinator import (
    MovingIntelligenceConfigEntry,
    show_address,
    show_license_plate,
    voltage_options,
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for an account."""
    data = entry.runtime_data
    stream = data.positions.stream
    now = dt_util.utcnow()

    available: dict[str, bool] = {}
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        state = hass.states.get(entity.entity_id)
        available[entity.unique_id] = (
            state is not None and state.state != STATE_UNAVAILABLE
        )

    vehicles: dict[str, Any] = {}
    for number, vehicle in enumerate(data.vehicles.data.vehicles.values(), start=1):
        position = data.positions.data.get(vehicle.id)
        voltage = data.voltage.get(vehicle.id)
        options = voltage_options(entry, vehicle.id)
        prefix = f"{vehicle.id}_"
        vehicles[f"vehicle_{number}"] = {
            "brand": vehicle.brand,
            "model": vehicle.model,
            "address_shown": show_address(entry, vehicle.id),
            "license_plate_shown": show_license_plate(entry, vehicle.id),
            "voltage_enabled": options[CONF_ENABLED],
            "voltage_interval_minutes": options[CONF_INTERVAL],
            "voltage_paused": data.battery.is_low(vehicle.id) is True,
            "entities_available": {
                key.removeprefix(prefix): value
                for key, value in available.items()
                if key.startswith(prefix)
            },
            "last_mileage_error": data.vehicles.mileage_errors.get(vehicle.id),
            "last_voltage_error": voltage.error_code if voltage else None,
            "position_age_seconds": (
                round((now - position.timestamp).total_seconds())
                if position and position.timestamp
                else None
            ),
        }

    return {
        "websocket": {
            "connected": stream.connected,
            "reconnects": max(stream.connect_count - 1, 0),
            "last_message": (
                stream.last_message.isoformat() if stream.last_message else None
            ),
        },
        "token_expires": (
            data.client.token_expires.isoformat() if data.client.token_expires else None
        ),
        "logins": data.client.login_count,
        "last_refresh_succeeded": data.vehicles.last_update_success,
        "vehicles": vehicles,
        "response_shapes": {
            **data.client.response_shapes,
            **{
                f"websocket_{kind}": value
                for kind, value in stream.message_shapes.items()
            },
        },
    }
