"""Sensors for speed, last position update, mileage and battery voltage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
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
from .const import CONF_ENABLED, DOMAIN, KEY_BATTERY_VOLTAGE, KEY_MILEAGE
from .coordinator import (
    MovingIntelligenceConfigEntry,
    PositionCoordinator,
    VehicleCoordinator,
    VoltageCoordinator,
    voltage_options,
)
from .entity import LiveEntity, VehicleEntity, async_add_vehicle_entities, unique_id

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class LiveSensorDescription(SensorEntityDescription):
    """Describes a sensor that reads a field of the position."""

    value_fn: Callable[[Position], int | datetime | None]


LIVE_SENSORS = (
    LiveSensorDescription(
        key="speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=lambda position: position.speed,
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

    def voltage_sensor(vehicle: Vehicle) -> VoltageSensor:
        coordinator = VoltageCoordinator(hass, entry, data.client, vehicle.id)
        data.voltage[vehicle.id] = coordinator
        return VoltageSensor(coordinator, vehicle, KEY_BATTERY_VOLTAGE)

    def wanted() -> dict[tuple[int, str], Callable[[], Entity]]:
        sensors: dict[tuple[int, str], Callable[[], Entity]] = {}
        for vehicle in data.vehicles.data.vehicles.values():
            for description in LIVE_SENSORS:
                sensors[vehicle.id, description.key] = partial(
                    LiveSensor, data.positions, vehicle, description
                )
            if vehicle.id in data.vehicles.data.mileage:
                sensors[vehicle.id, KEY_MILEAGE] = partial(
                    MileageSensor, data.vehicles, vehicle, KEY_MILEAGE
                )
            if voltage_options(entry, vehicle.id)[CONF_ENABLED]:
                sensors[vehicle.id, KEY_BATTERY_VOLTAGE] = partial(
                    voltage_sensor, vehicle
                )
        return sensors

    _async_remove_disabled_voltage_sensors(hass, entry)
    async_add_vehicle_entities(entry, async_add_entities, wanted)


@callback
def _async_remove_disabled_voltage_sensors(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry
) -> None:
    """Remove voltage sensors that were turned off in the options."""
    registry = er.async_get(hass)
    for vehicle_id in entry.runtime_data.vehicles.data.vehicles:
        if voltage_options(entry, vehicle_id)[CONF_ENABLED]:
            continue
        if entity_id := registry.async_get_entity_id(
            SENSOR_DOMAIN, DOMAIN, unique_id(vehicle_id, KEY_BATTERY_VOLTAGE)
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
    def native_value(self) -> int | datetime | None:
        """Return the value from the latest position."""
        if self.position is None:
            return None
        return self.entity_description.value_fn(self.position)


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
        """Return whether the last reading succeeded."""
        return super().available and self.native_value is not None

    @property
    @override
    def native_value(self) -> float | None:
        """Return the mileage in kilometres."""
        return self.coordinator.data.mileage.get(self.vehicle_id)


class VoltageSensor(VehicleEntity[VoltageCoordinator], SensorEntity):
    """The battery voltage of a vehicle."""

    _attr_translation_key = KEY_BATTERY_VOLTAGE
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_suggested_display_precision = 2

    @override
    async def async_added_to_hass(self) -> None:
        """Read the voltage in the background: trackers can be slow to answer."""
        await super().async_added_to_hass()
        self.coordinator.config_entry.async_create_background_task(
            self.hass, self.coordinator.async_refresh(), f"{DOMAIN}_voltage"
        )

    @property
    @override
    def available(self) -> bool:
        """Return whether the last reading succeeded."""
        return super().available and self.native_value is not None

    @property
    @override
    def native_value(self) -> float | None:
        """Return the voltage."""
        return self.coordinator.data
