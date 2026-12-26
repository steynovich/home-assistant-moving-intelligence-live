"""Base entities for the Moving Intelligence Live integration."""

from __future__ import annotations

from collections.abc import Callable
from typing import override

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Position, Vehicle
from .const import DOMAIN
from .coordinator import (
    MovingIntelligenceConfigEntry,
    PositionCoordinator,
    VehicleCoordinator,
    VoltageCoordinator,
)


def unique_id(vehicle_id: int, key: str) -> str:
    """Return the unique id of an entity."""
    return f"{vehicle_id}_{key}"


def account_key(entry: MovingIntelligenceConfigEntry) -> str:
    """Return the identifier of the account, which can't equal a vehicle id."""
    return f"account_{entry.unique_id}"


def account_device_info(entry: MovingIntelligenceConfigEntry) -> DeviceInfo:
    """Return the device for everything that is not about one vehicle."""
    return DeviceInfo(
        identifiers={(DOMAIN, account_key(entry))},
        name="Moving Intelligence",
        entry_type=DeviceEntryType.SERVICE,
    )


def vehicle_device_info(
    entry: MovingIntelligenceConfigEntry, vehicle: Vehicle
) -> DeviceInfo:
    """Return the device of a vehicle."""
    return DeviceInfo(
        identifiers={(DOMAIN, str(vehicle.id))},
        name=entry.runtime_data.vehicles.data.names[vehicle.id],
        manufacturer=vehicle.brand,
        model=vehicle.model,
    )


@callback
def async_add_vehicle_entities(
    entry: MovingIntelligenceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    wanted: Callable[[], dict[tuple[int, str], Callable[[], Entity]]],
) -> None:
    """Add entities now, and later when a vehicle or feature appears.

    `wanted` returns a function to create each entity, by vehicle id and key.
    """
    known: set[tuple[int, str]] = set()
    vehicles = entry.runtime_data.vehicles

    @callback
    def add_new() -> None:
        factories = wanted()
        # Forget removed vehicles, so they are added again when they return.
        known.intersection_update(
            {key for key in known if key[0] in vehicles.data.vehicles}
        )
        new = [create for key, create in factories.items() if key not in known]
        known.update(factories)
        if new:
            async_add_entities([create() for create in new])

    add_new()
    entry.async_on_unload(vehicles.async_add_listener(add_new))


class VehicleEntity[
    CoordinatorT: VehicleCoordinator | PositionCoordinator | VoltageCoordinator
](CoordinatorEntity[CoordinatorT]):
    """An entity that belongs to a vehicle."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: CoordinatorT, vehicle: Vehicle, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.vehicle_id = vehicle.id
        self._attr_unique_id = unique_id(vehicle.id, key)
        self._attr_device_info = vehicle_device_info(coordinator.config_entry, vehicle)


class LiveEntity(VehicleEntity[PositionCoordinator]):
    """An entity that is updated by the websocket."""

    @property
    def position(self) -> Position | None:
        """Return the latest position."""
        return self.coordinator.data.get(self.vehicle_id)

    @property
    @override
    def available(self) -> bool:
        """Return whether the connection works and a position is known."""
        return self.coordinator.live and self.position is not None
