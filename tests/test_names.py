"""Tests for the names of devices and entities, and the entity IDs based on them."""

from __future__ import annotations

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import Until
from .fake_server import (
    ACCOUNT_ID,
    EMAIL,
    PASSWORD,
    VOLVO,
    FakeServer,
    make_position,
)
from .test_init import CAR, press, state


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


# Platform, unique ID, old object ID, new object ID and new name.
RENAMED = [
    (
        "button",
        f"account_{ACCOUNT_ID}_refresh_vehicles",
        f"moving_intelligence_{ACCOUNT_ID}_refresh_vehicle_information",
        "moving_intelligence_refresh_vehicles",
        "Refresh vehicles",
    ),
    (
        "button",
        f"account_{ACCOUNT_ID}_reconnect",
        f"moving_intelligence_{ACCOUNT_ID}_reconnect",
        "moving_intelligence_reconnect",
        "Reconnect",
    ),
    (
        "sensor",
        f"{VOLVO}_last_position_update",
        f"{CAR}_last_position_update",
        f"{CAR}_last_position",
        "Last position",
    ),
]


async def test_existing_names_are_kept(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
) -> None:
    """An existing installation keeps its device and entity IDs, with new names."""
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"account_{ACCOUNT_ID}")},
        name=f"Moving Intelligence ({ACCOUNT_ID})",
    )
    for platform, unique, old, _new, _name in RENAMED:
        registry.async_get_or_create(
            platform,
            DOMAIN,
            unique,
            config_entry=entry,
            suggested_object_id=old,
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: state(hass, f"device_tracker.{CAR}") == "not_home")

    renamed = devices.async_get_device_by_identifier(
        (DOMAIN, f"account_{ACCOUNT_ID}"), entry.entry_id
    )
    assert renamed.id == device.id
    assert renamed.name == "Moving Intelligence"
    for platform, unique, old, _new, name in RENAMED:
        entity_id = f"{platform}.{old}"
        assert registry.async_get_entity_id(platform, DOMAIN, unique) == entity_id
        assert registry.async_get(entity_id).original_name == name
        assert hass.states.get(entity_id)


async def test_new_entity_ids(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """A new installation gets entity IDs based on the new names."""
    registry = er.async_get(hass)
    for platform, unique, _old, new, name in RENAMED:
        entity_id = f"{platform}.{new}"
        assert registry.async_get_entity_id(platform, DOMAIN, unique) == entity_id
        assert registry.async_get(entity_id).original_name == name


async def test_two_accounts(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """Each account has its own device and buttons, under the same device name."""
    server.account_id = 888
    server.vehicles = [{"id": 5, "brand": "Kia"}]
    server.mileage[5] = {"mileage": 1000000}
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
    )
    await hass.async_block_till_done()
    second = result["result"]

    registry = er.async_get(hass)
    for account, entry, suffix in ((ACCOUNT_ID, loaded, ""), (888, second, "_2")):
        device = dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, f"account_{account}"), entry.entry_id
        )
        assert device.name == "Moving Intelligence"
        assert device.config_entry_id == entry.entry_id
        for key in ("refresh_vehicles", "reconnect"):
            entity_id = f"button.moving_intelligence_{key}{suffix}"
            button = registry.async_get(entity_id)
            assert button.unique_id == f"account_{account}_{key}"
            assert button.device_id == device.id

    server.mileage[5] = {"mileage": 2000000}
    server.mileage[VOLVO] = {"mileage": 46000000}
    await press(hass, "moving_intelligence_refresh_vehicles_2")
    # Only the second account is refreshed.
    assert float(state(hass, f"sensor.{CAR}_mileage")) == 45678.9
    mileage = registry.async_get_entity_id("sensor", DOMAIN, "5_mileage")
    assert float(state(hass, mileage)) == 2000
