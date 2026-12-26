"""Device tracker for the live location of vehicles."""

from __future__ import annotations

from functools import partial
from typing import override

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MovingIntelligenceConfigEntry
from .entity import LiveEntity, async_add_vehicle_entities

PARALLEL_UPDATES = 0

KEY_LOCATION = "location"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovingIntelligenceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a device tracker for every vehicle."""
    data = entry.runtime_data
    async_add_vehicle_entities(
        entry,
        async_add_entities,
        lambda: {
            (vehicle.id, KEY_LOCATION): partial(
                VehicleTracker, data.positions, vehicle, KEY_LOCATION
            )
            for vehicle in data.vehicles.data.vehicles.values()
        },
    )


class VehicleTracker(LiveEntity, TrackerEntity):
    """The live location of a vehicle."""

    # The main entity of the device; Home Assistant makes trackers diagnostic.
    _attr_entity_category = None  # type: ignore[assignment]
    _attr_name = None
    _attr_translation_key = "vehicle"
    _attr_source_type = SourceType.GPS

    @property
    @override
    def latitude(self) -> float | None:
        """Return the latitude."""
        return self.position.latitude if self.position else None

    @property
    @override
    def longitude(self) -> float | None:
        """Return the longitude."""
        return self.position.longitude if self.position else None

    @property
    @override
    def location_accuracy(self) -> float:
        """Return the accuracy in metres."""
        return self.position.accuracy if self.position else 0
