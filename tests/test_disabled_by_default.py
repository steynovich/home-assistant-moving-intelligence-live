"""Tests for the sensors that are turned off by default."""

from __future__ import annotations

from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import Until
from .fake_server import VOLVO, FakeServer
from .test_init import CAR, TRACKER, refresh, state

OFF = {"heading", "last_position_update"}


async def test_new_vehicle(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """Only these two are off, also for a vehicle that is added later."""
    server.vehicles = [*server.vehicles, {"id": 5, "brand": "Kia"}]
    server.mileage[5] = {"mileage": 1000}
    await refresh(hass, loaded)

    entities = er.async_entries_for_config_entry(er.async_get(hass), loaded.entry_id)
    disabled = {
        entity.unique_id: entity.disabled_by for entity in entities if entity.disabled
    }
    vehicles = [vehicle["id"] for vehicle in server.vehicles]
    assert disabled == {
        f"{vehicle}_{key}": er.RegistryEntryDisabler.INTEGRATION
        for vehicle in vehicles
        for key in OFF
    }
    assert state(hass, f"sensor.{CAR}_heading") is None
    assert state(hass, f"sensor.{CAR}_last_position") is None


async def test_existing_installation(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """Sensors that were already there stay on."""
    registry = er.async_get(hass)
    for key in OFF:
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{VOLVO}_{key}",
            config_entry=entry,
            suggested_object_id=f"{CAR}_{key}",
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: state(hass, TRACKER) == "not_home")
    assert state(hass, f"sensor.{CAR}_heading") == "270"
    assert state(hass, f"sensor.{CAR}_last_position_update") is not None
    assert not registry.async_get(f"sensor.{CAR}_heading").disabled
    assert not registry.async_get(f"sensor.{CAR}_last_position_update").disabled
