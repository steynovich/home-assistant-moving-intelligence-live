"""Tests for deleting a vehicle by hand."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.moving_intelligence_live.api import MovingIntelligenceClient
from custom_components.moving_intelligence_live.const import DOMAIN
from custom_components.moving_intelligence_live.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import Until
from .fake_server import ACCOUNT_ID, UNNAMED, VOLVO, FakeServer, error
from .test_init import CONTEXT, LOGIN, MILEAGE, TRACKER, VOLTAGE, refresh, state

ACCOUNT = f"account_{ACCOUNT_ID}"
MILEAGE_PATH = f"route/currentmileage/{VOLVO}"
VOLTAGE_PATH = f"entity/getbatteryvoltage/{VOLVO}"
HEALTH = "binary_sensor.volvo_xc40_battery_health"
READ_VOLTAGE = "button.volvo_xc40_read_battery_voltage"


def find_device(
    hass: HomeAssistant, entry: MockConfigEntry, key: object
) -> dr.DeviceEntry | None:
    """Return the device of a vehicle or the account."""
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, str(key)), entry.entry_id
    )


@pytest.fixture
async def delete(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, entry: MockConfigEntry
):
    """Return a function that deletes a device the way the frontend does."""
    assert await async_setup_component(hass, "config", {})

    async def delete_device(key: object) -> bool:
        device = find_device(hass, entry, key)
        assert device
        client = await hass_ws_client(hass)
        await client.send_json_auto_id(
            {
                "type": "config/device_registry/remove",
                "device_id": device.id,
            }
        )
        response = await client.receive_json()
        await hass.async_block_till_done()
        return bool(response["success"])

    return delete_device


async def test_delete_after_empty_list(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, delete
) -> None:
    """A deleted vehicle stays away until the server returns it."""
    vehicles = server.vehicles
    server.vehicles = []
    await refresh(hass, loaded)

    assert await delete(VOLVO)
    assert find_device(hass, loaded, VOLVO) is None
    assert state(hass, TRACKER) is None
    # The other vehicle is kept.
    assert find_device(hass, loaded, UNNAMED)
    result = await async_get_config_entry_diagnostics(hass, loaded)
    assert len(result["vehicles"]) == 1

    await refresh(hass, loaded)
    assert find_device(hass, loaded, VOLVO) is None

    assert await delete(UNNAMED)
    await refresh(hass, loaded)
    assert find_device(hass, loaded, UNNAMED) is None
    flow = await hass.config_entries.options.async_init(loaded.entry_id)
    assert flow["type"] is FlowResultType.ABORT
    assert flow["reason"] == "no_vehicles"

    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert find_device(hass, loaded, VOLVO) is None
    assert find_device(hass, loaded, UNNAMED) is None

    server.vehicles = vehicles
    await refresh(hass, loaded)
    assert find_device(hass, loaded, VOLVO)
    assert find_device(hass, loaded, UNNAMED)
    assert state(hass, MILEAGE) == "45678.9"


async def test_returning_vehicle_is_added_again_without_reload(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, delete
) -> None:
    """The entities of a deleted vehicle come back with the next refresh."""
    vehicles = server.vehicles
    server.vehicles = []
    await refresh(hass, loaded)
    assert await delete(VOLVO)

    server.vehicles = vehicles
    await refresh(hass, loaded)
    assert find_device(hass, loaded, VOLVO)
    assert state(hass, TRACKER) == "not_home"
    assert state(hass, MILEAGE) == "45678.9"


async def test_delete_after_restart_with_empty_list(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, delete
) -> None:
    """Without known vehicles, every vehicle device can be deleted."""
    assert await hass.config_entries.async_unload(loaded.entry_id)
    server.vehicles = []
    assert await hass.config_entries.async_setup(loaded.entry_id)
    await hass.async_block_till_done()

    assert await delete(VOLVO)
    assert find_device(hass, loaded, VOLVO) is None
    assert find_device(hass, loaded, UNNAMED)
    assert not await delete(ACCOUNT)


async def test_present_vehicle_and_account_are_kept(
    hass: HomeAssistant, loaded: MockConfigEntry, delete
) -> None:
    """Only a vehicle that the server no longer returns can be deleted."""
    assert not await delete(VOLVO)
    assert not await delete(UNNAMED)
    assert not await delete(ACCOUNT)
    assert find_device(hass, loaded, VOLVO)
    assert state(hass, TRACKER) == "not_home"


@pytest.mark.parametrize(
    "failures",
    [
        {CONTEXT: error(9999)},
        # The list arrived, empty, but the login during the mileage failed.
        {MILEAGE_PATH: error(5001), LOGIN: error(5003)},
    ],
)
async def test_failed_refresh_does_not_allow_deleting(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    delete,
    failures: dict[str, Any],
) -> None:
    """What the latest successful response held still counts."""
    server.vehicles = []
    server.overrides.update(failures)
    await refresh(hass, loaded)
    assert not loaded.runtime_data.vehicles.last_update_success

    assert not await delete(VOLVO)
    assert find_device(hass, loaded, VOLVO)


async def test_delete_while_not_loaded(
    hass: HomeAssistant, loaded: MockConfigEntry, delete
) -> None:
    """Without a response of the server nothing can be deleted."""
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert not await delete(VOLVO)
    assert find_device(hass, loaded, VOLVO)


async def test_delete_during_refresh(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, delete
) -> None:
    """A refresh that is under way does not bring the vehicle back."""
    server.vehicles = []
    await refresh(hass, loaded)
    started = asyncio.Event()
    finish = asyncio.Event()
    get_mileage = MovingIntelligenceClient.get_mileage

    async def slow(client: MovingIntelligenceClient, vehicle_id: int) -> float | None:
        started.set()
        await finish.wait()
        return await get_mileage(client, vehicle_id)

    with patch.object(MovingIntelligenceClient, "get_mileage", slow):
        task = hass.async_create_task(refresh(hass, loaded))
        await started.wait()
        # Not `delete`: that waits for all tasks, including the refresh.
        deletion = asyncio.create_task(delete(VOLVO))
        async with asyncio.timeout(3):
            while find_device(hass, loaded, VOLVO):
                await asyncio.sleep(0.005)
        finish.set()
        await task
        assert await deletion

    assert find_device(hass, loaded, VOLVO) is None
    assert find_device(hass, loaded, UNNAMED)


async def test_name_clash_ends_with_deletion(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, delete
) -> None:
    """The vehicle that stays loses the ID in its name."""
    server.vehicles = [{"id": VOLVO, "brand": "Kia"}, {"id": UNNAMED, "brand": "Kia"}]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    server.vehicles = []
    await refresh(hass, entry)

    assert await delete(VOLVO)
    device = find_device(hass, entry, UNNAMED)
    assert device
    assert device.name == "Kia"


async def test_voltage_of_a_deleted_vehicle(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    delete,
) -> None:
    """Readings stop, and a low battery still pauses them when it returns."""
    server.voltage[VOLVO] = 11.9
    hass.config_entries.async_update_entry(
        entry, options={"voltage": {str(VOLVO): {"enabled": True, "interval": 5}}}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: state(hass, HEALTH) == "on")
    vehicles = server.vehicles
    server.vehicles = []
    await refresh(hass, entry)
    assert await delete(VOLVO)

    server.vehicles = vehicles
    await refresh(hass, entry)
    assert state(hass, HEALTH) == "on"
    assert state(hass, VOLTAGE) == "unknown"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=1))
    await hass.async_block_till_done()
    assert server.calls[VOLTAGE_PATH] == 1
    await hass.services.async_call(
        "button", "press", {"entity_id": READ_VOLTAGE}, blocking=True
    )
    assert server.calls[VOLTAGE_PATH] == 2
