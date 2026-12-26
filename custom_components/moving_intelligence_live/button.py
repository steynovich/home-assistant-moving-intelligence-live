"""Buttons to read the battery voltage, refresh vehicles and reconnect."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Vehicle
from .const import KEY_READ_BATTERY_VOLTAGE
from .coordinator import (
    MovingIntelligenceConfigEntry,
    RuntimeData,
    VoltageCoordinator,
    async_get_voltage_coordinator,
)
from .entity import (
    account_device_info,
    account_key,
    async_add_vehicle_entities,
    unique_id,
    vehicle_device_info,
)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class AccountButtonDescription(ButtonEntityDescription):
    """Describes a button that affects the whole account."""

    press_fn: Callable[[RuntimeData], Awaitable[None]]


ACCOUNT_BUTTONS = (
    AccountButtonDescription(
        key="refresh_vehicles",
        translation_key="refresh_vehicles",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda data: data.vehicles.async_refresh_now(),
    ),
    AccountButtonDescription(
        key="reconnect",
        translation_key="reconnect",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda data: data.positions.async_reconnect(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovingIntelligenceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons of the account and of every vehicle."""
    async_add_entities(
        AccountButton(entry, description) for description in ACCOUNT_BUTTONS
    )
    async_add_vehicle_entities(
        entry,
        async_add_entities,
        lambda: {
            (vehicle.id, KEY_READ_BATTERY_VOLTAGE): partial(
                ReadVoltageButton,
                async_get_voltage_coordinator(hass, entry, vehicle.id),
                vehicle,
            )
            for vehicle in entry.runtime_data.vehicles.data.vehicles.values()
        },
    )


class AccountButton(ButtonEntity):
    """A button that affects the whole account."""

    _attr_has_entity_name = True
    entity_description: AccountButtonDescription

    def __init__(
        self,
        entry: MovingIntelligenceConfigEntry,
        description: AccountButtonDescription,
    ) -> None:
        """Initialize the button."""
        self.entity_description = description
        self._data = entry.runtime_data
        self._attr_unique_id = f"{account_key(entry)}_{description.key}"
        self._attr_device_info = account_device_info(entry)

    @override
    async def async_press(self) -> None:
        """Do what the button is for."""
        await self.entity_description.press_fn(self._data)


class ReadVoltageButton(ButtonEntity):
    """Read the battery voltage now.

    Not a coordinator entity: as a listener it would keep the periodic readings
    going when the user disables the sensor.
    """

    _attr_has_entity_name = True
    _attr_translation_key = KEY_READ_BATTERY_VOLTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VoltageCoordinator, vehicle: Vehicle) -> None:
        """Initialize the button."""
        self._coordinator = coordinator
        self._attr_unique_id = unique_id(vehicle.id, KEY_READ_BATTERY_VOLTAGE)
        self._attr_device_info = vehicle_device_info(coordinator.config_entry, vehicle)

    @override
    async def async_press(self) -> None:
        """Read the voltage."""
        await self._coordinator.async_refresh_now()
