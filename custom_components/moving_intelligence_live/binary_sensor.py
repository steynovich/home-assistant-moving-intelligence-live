"""Binary sensors for the engine and the battery health of vehicles."""

from __future__ import annotations

from functools import partial
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Vehicle
from .const import KEY_BATTERY_HEALTH
from .coordinator import MovingIntelligenceConfigEntry
from .entity import (
    LiveEntity,
    async_add_vehicle_entities,
    unique_id,
    vehicle_device_info,
)

PARALLEL_UPDATES = 0

KEY_ENGINE = "engine"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovingIntelligenceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors of every vehicle."""
    data = entry.runtime_data
    async_add_vehicle_entities(
        entry,
        async_add_entities,
        lambda: {
            (vehicle.id, key): create
            for vehicle in data.vehicles.data.vehicles.values()
            for key, create in (
                (
                    KEY_ENGINE,
                    partial(EngineSensor, data.positions, vehicle, KEY_ENGINE),
                ),
                (
                    KEY_BATTERY_HEALTH,
                    partial(BatteryHealthSensor, entry, vehicle),
                ),
            )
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


class BatteryHealthSensor(BinarySensorEntity):
    """Whether the last battery voltage reading showed a problem.

    Not a coordinator entity: as a listener it would keep the periodic readings
    going when the user disables the voltage sensor. It also stays available
    when a reading fails.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = KEY_BATTERY_HEALTH
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: MovingIntelligenceConfigEntry, vehicle: Vehicle) -> None:
        """Initialize the sensor."""
        self._battery = entry.runtime_data.battery
        self._vehicle_id = vehicle.id
        self._attr_unique_id = unique_id(vehicle.id, KEY_BATTERY_HEALTH)
        self._attr_device_info = vehicle_device_info(entry, vehicle)

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the results of the readings."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self._battery.signal(self._vehicle_id),
                self.async_write_ha_state,
            )
        )

    @override
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Keep the entity when its ID changes, like the voltage sensor."""

    @property
    @override
    def is_on(self) -> bool | None:
        """Return True if there is a problem."""
        return self._battery.is_low(self._vehicle_id)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, bool | None]:
        """Return the reason for a problem."""
        return {"battery_low": self._battery.is_low(self._vehicle_id)}
