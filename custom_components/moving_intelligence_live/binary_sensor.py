"""Binary sensor for the engine of vehicles."""

from __future__ import annotations

from functools import partial
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MovingIntelligenceConfigEntry
from .entity import LiveEntity, async_add_vehicle_entities

PARALLEL_UPDATES = 0

KEY_ENGINE = "engine"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovingIntelligenceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up an engine sensor for every vehicle."""
    data = entry.runtime_data
    async_add_vehicle_entities(
        entry,
        async_add_entities,
        lambda: {
            (vehicle.id, KEY_ENGINE): partial(
                EngineSensor, data.positions, vehicle, KEY_ENGINE
            )
            for vehicle in data.vehicles.data.vehicles.values()
        },
    )


class EngineSensor(LiveEntity, BinarySensorEntity):
    """Whether the engine is on."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = KEY_ENGINE

    @property
    @override
    def is_on(self) -> bool | None:
        """Return True if the engine is on."""
        return self.position.engine_on if self.position else None
