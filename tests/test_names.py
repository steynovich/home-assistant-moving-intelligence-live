"""Tests for the names of devices and entities, and the entity IDs based on them."""

from __future__ import annotations

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import Until
from .fake_server import VOLVO, FakeServer, make_position
from .test_init import CAR, state


@pytest.mark.parametrize(
    ("key", "name", "timestamp"),
    [
        ("trip_start", "Last trip start", 1798199000),
        ("trip_end", "Last trip end", 1798200000),
    ],
)
async def test_existing_trip_entity_is_kept(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    key: str,
    name: str,
    timestamp: int,
) -> None:
    """An existing installation keeps its entity ID, and shows the new name."""
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{VOLVO}_{key}",
        config_entry=entry,
        suggested_object_id=f"{CAR}_{key}",
    )
    # The engine is off, so the trip has an end.
    server.positions = [make_position(engineOn=False)]
    assert await hass.config_entries.async_setup(entry.entry_id)
    expected = dt_util.utc_from_timestamp(timestamp).isoformat()
    await until(lambda: state(hass, old.entity_id) == expected)

    assert registry.async_get_entity_id("sensor", DOMAIN, f"{VOLVO}_{key}") == (
        f"sensor.{CAR}_{key}"
    )
    assert registry.async_get(old.entity_id).original_name == name
    assert state(hass, f"sensor.{CAR}_last_{key}") is None


@pytest.mark.parametrize("key", ["trip_start", "trip_end"])
async def test_new_trip_entity_id(
    hass: HomeAssistant, loaded: MockConfigEntry, key: str
) -> None:
    """A new installation gets an entity ID based on the new name."""
    assert er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{VOLVO}_{key}"
    ) == (f"sensor.{CAR}_last_{key}")
