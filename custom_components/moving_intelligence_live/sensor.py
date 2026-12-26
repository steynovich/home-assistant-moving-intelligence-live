"""Sensors for live data, mileage and battery voltage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import partial
from typing import override

from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    MAX_LENGTH_STATE_STATE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfSpeed,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Position, Vehicle
from .const import (
    DOMAIN,
    KEY_ADDRESS,
    KEY_BATTERY_VOLTAGE,
    KEY_CITY,
    KEY_COUNTRY,
    KEY_MILEAGE,
)
from .coordinator import (
    MovingIntelligenceConfigEntry,
    PositionCoordinator,
    VehicleCoordinator,
    VoltageCoordinator,
    async_get_voltage_coordinator,
    show_address,
)
from .entity import LiveEntity, VehicleEntity, async_add_vehicle_entities, unique_id

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class LiveSensorDescription(SensorEntityDescription):
    """Describes a sensor that reads a field of the position."""

    value_fn: Callable[[Position], str | int | datetime | None]
    attributes_fn: Callable[[Position], dict[str, str | None]] | None = None


# These sensors exist only if the address is shown.
ADDRESS_KEYS = (KEY_ADDRESS, KEY_CITY, KEY_COUNTRY)

LIVE_SENSORS = (
    LiveSensorDescription(
        key="speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=lambda position: position.speed,
    ),
    LiveSensorDescription(
        key="heading",
        translation_key="heading",
        state_class=SensorStateClass.MEASUREMENT_ANGLE,
        native_unit_of_measurement=DEGREE,
        value_fn=lambda position: position.heading,
    ),
    LiveSensorDescription(
        key=KEY_ADDRESS,
        translation_key=KEY_ADDRESS,
        value_fn=lambda position: (
            position.address[:MAX_LENGTH_STATE_STATE] if position.address else None
        ),
        attributes_fn=lambda position: asdict(position.address_parts),
    ),
    LiveSensorDescription(
        key=KEY_CITY,
        translation_key=KEY_CITY,
        value_fn=lambda position: (
            position.address_parts.city[:MAX_LENGTH_STATE_STATE]
            if position.address_parts.city
            else None
        ),
    ),
    LiveSensorDescription(
        key=KEY_COUNTRY,
        translation_key=KEY_COUNTRY,
        value_fn=lambda position: (
            position.address_parts.country[:MAX_LENGTH_STATE_STATE]
            if position.address_parts.country
            else None
        ),
    ),
    LiveSensorDescription(
        key="trip_start",
        translation_key="trip_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda position: position.trip_start,
    ),
    LiveSensorDescription(
        key="trip_end",
        translation_key="trip_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda position: position.trip_end,
    ),
    LiveSensorDescription(
        key="last_position_update",
        translation_key="last_position_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda position: position.timestamp,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovingIntelligenceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of every vehicle."""
    data = entry.runtime_data

    def wanted() -> dict[tuple[int, str], Callable[[], Entity]]:
        sensors: dict[tuple[int, str], Callable[[], Entity]] = {}
        for vehicle in data.vehicles.data.vehicles.values():
            for description in LIVE_SENSORS:
                if description.key in ADDRESS_KEYS and not show_address(
                    entry, vehicle.id
                ):
                    continue
                sensors[vehicle.id, description.key] = partial(
                    LiveSensor, data.positions, vehicle, description
                )
            if vehicle.id in data.vehicles.data.mileage:
                sensors[vehicle.id, KEY_MILEAGE] = partial(
                    MileageSensor, data.vehicles, vehicle, KEY_MILEAGE
                )
            sensors[vehicle.id, KEY_BATTERY_VOLTAGE] = partial(
                VoltageSensor,
                async_get_voltage_coordinator(hass, entry, vehicle.id),
                vehicle,
                KEY_BATTERY_VOLTAGE,
            )
        return sensors

    _async_remove_hidden_addresses(hass, entry)
    async_add_vehicle_entities(entry, async_add_entities, wanted)


@callback
def _async_remove_hidden_addresses(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> None:
    """Remove address, city and country sensors that were turned off in the options."""
    registry = er.async_get(hass)
    for vehicle_id in entry.runtime_data.vehicles.data.vehicles:
        if show_address(entry, vehicle_id):
            continue
        for key in ADDRESS_KEYS:
            if entity_id := registry.async_get_entity_id(
                SENSOR_DOMAIN, DOMAIN, unique_id(vehicle_id, key)
            ):
                registry.async_remove(entity_id)


class LiveSensor(LiveEntity, SensorEntity):
    """A sensor that is updated by the websocket."""

    entity_description: LiveSensorDescription

    def __init__(
        self,
        coordinator: PositionCoordinator,
        vehicle: Vehicle,
        description: LiveSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, vehicle, description.key)
        self.entity_description = description

    @property
    @override
    def native_value(self) -> str | int | datetime | None:
        """Return the value from the latest position."""
        if self.position is None:
            return None
        return self.entity_description.value_fn(self.position)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, str | None] | None:
        """Return the parts of the value, if it has any."""
        attributes_fn = self.entity_description.attributes_fn
        if attributes_fn is None or self.position is None:
            return None
        return attributes_fn(self.position)


class MileageSensor(VehicleEntity[VehicleCoordinator], SensorEntity):
    """The mileage of a vehicle."""

    _attr_translation_key = KEY_MILEAGE
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_suggested_display_precision = 0

    @property
    @override
    def available(self) -> bool:
        """Return whether the last refresh got the mileage."""
        return super().available and self.native_value is not None

    @property
    @override
    def native_value(self) -> float | None:
        """Return the mileage in kilometres."""
        return self.coordinator.data.mileage.get(self.vehicle_id)


class VoltageSensor(VehicleEntity[VoltageCoordinator], SensorEntity):
    """The battery voltage of a vehicle; unknown until the first reading."""

    _attr_translation_key = KEY_BATTERY_VOLTAGE
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_suggested_display_precision = 2

    @override
    async def async_added_to_hass(self) -> None:
        """Start the periodic readings, if they are turned on.

        In the background, because trackers can be slow to answer.
        """
        await super().async_added_to_hass()
        if self.coordinator.update_interval is None:
            return
        self.coordinator.config_entry.async_create_background_task(
            self.hass, self.coordinator.async_refresh(), f"{DOMAIN}_voltage"
        )

    @property
    @override
    def native_value(self) -> float | None:
        """Return the voltage."""
        return self.coordinator.data
