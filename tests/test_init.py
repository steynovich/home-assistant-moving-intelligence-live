"""Tests for setup, refreshing, live data and diagnostics."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import logging
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.moving_intelligence_live.api import stream
from custom_components.moving_intelligence_live.const import DOMAIN
from custom_components.moving_intelligence_live.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import Until
from .fake_server import (
    EMAIL,
    PASSWORD,
    PRIVATE,
    UNNAMED,
    VOLVO,
    FakeServer,
    error,
    make_position,
)

LOGIN = "account/logindtowithlanguage"
CONTEXT = "account/get-context"
CAR = "volvo_xc40_1234821"
TRACKER = f"device_tracker.{CAR}"
MILEAGE = f"sensor.{CAR}_mileage"
VOLTAGE = f"sensor.{CAR}_battery_voltage"
ADDRESS = f"sensor.{CAR}_address"
CITY = f"sensor.{CAR}_city"
COUNTRY = f"sensor.{CAR}_country"
TRIP_START = f"sensor.{CAR}_last_trip_start"


def state(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return the state of an entity, or None if it does not exist."""
    found = hass.states.get(entity_id)
    return found.state if found else None


async def refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Do the hourly refresh now."""
    await entry.runtime_data.vehicles.async_refresh()
    await hass.async_block_till_done()


async def test_entities(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """All entities show the data of the server."""
    assert er.async_get(hass).async_get(TRACKER).entity_category is None
    tracker = hass.states.get(TRACKER)
    assert tracker.state == "not_home"
    assert tracker.attributes["latitude"] == 52.123456
    assert tracker.attributes["longitude"] == 4.654321
    assert state(hass, f"sensor.{CAR}_speed") == "87"
    assert state(hass, ADDRESS) == "Secretstreet, 9999 ZZ Hiddentown, Hiddenland"
    assert state(hass, f"sensor.{CAR}_heading") == "270"
    # The engine is on, so the trip has not ended.
    assert state(hass, f"sensor.{CAR}_last_trip_end") == STATE_UNKNOWN
    assert state(hass, CITY) == "Hiddentown"
    assert state(hass, COUNTRY) == "Hiddenland"
    assert state(hass, TRIP_START) == dt_util.utc_from_timestamp(1798199000).isoformat()
    assert state(hass, f"binary_sensor.{CAR}_engine") == "on"
    assert (
        state(hass, f"sensor.{CAR}_last_position")
        == dt_util.utc_from_timestamp(1798200000).isoformat()
    )
    assert float(state(hass, MILEAGE)) == 45678.9
    # Not read by default, and not permitted for the other vehicle.
    assert state(hass, VOLTAGE) == STATE_UNKNOWN
    assert state(hass, "sensor.vehicle_1234822_mileage") is None
    # No position yet.
    assert state(hass, "device_tracker.vehicle_1234822") == STATE_UNAVAILABLE

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), loaded.entry_id)
    assert {device.name for device in devices} == {
        "Volvo XC40 (1234821)",
        "Vehicle (1234822)",
        "Moving Intelligence",
    }


async def test_unload_and_reload(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """Unloading closes the websocket; a reload connects again."""
    positions = loaded.runtime_data.positions
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
    await until(lambda: server.sockets[-1].closed)
    # Closing the websocket is not an outage: no timer may be left behind.
    assert positions._cancel_grace_period is None
    assert state(hass, TRACKER) == STATE_UNAVAILABLE

    assert await hass.config_entries.async_setup(loaded.entry_id)
    await until(lambda: state(hass, TRACKER) == "not_home")


async def test_setup_wrong_password(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """A wrong password starts reauth, after a single login."""
    server.password = "changed"
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert [
        flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()
    ] == [SOURCE_REAUTH]
    assert server.calls[LOGIN] == 1


async def test_setup_locked_out(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A lockout is retried after 15 minutes, and does not start reauth."""
    server.overrides[LOGIN] = error(5003)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()

    freezer.tick(timedelta(minutes=14))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert server.calls[LOGIN] == 1


async def test_setup_server_down(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """An outage is retried later."""
    server.overrides[CONTEXT] = error(9999)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_expired_token(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """A rejected token leads to one login and a new websocket."""
    server.tokens.clear()
    await refresh(hass, loaded)
    assert server.calls[LOGIN] == 2
    await until(lambda: server.calls["websocket"] == 2)
    await until(lambda: loaded.runtime_data.positions.stream.connected)
    assert state(hass, TRACKER) == "not_home"
    assert not hass.config_entries.flow.async_progress()


async def test_password_changed_while_running(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """The refresh starts reauth once, and never retries the password."""
    server.tokens.clear()
    server.password = "changed"
    await refresh(hass, loaded)
    await refresh(hass, loaded)
    assert server.calls[LOGIN] == 2
    assert len(hass.config_entries.flow.async_progress()) == 1


async def test_password_changed_during_reconnect(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """The websocket starts reauth too."""
    server.tokens.clear()
    server.password = "changed"
    await server.drop()
    await until(hass.config_entries.flow.async_progress)
    assert server.calls[LOGIN] == 2


async def test_vehicle_added_and_removed(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """Vehicles follow the account, but an empty list is ignored."""
    vehicles = server.vehicles
    server.vehicles = [vehicles[0], {"id": 5, "brand": "Kia"}]
    server.mileage[5] = {"mileage": 1000}
    await refresh(hass, loaded)
    assert state(hass, "sensor.kia_5_mileage") is not None
    assert state(hass, "device_tracker.vehicle_1234822") is None

    server.vehicles = []
    await refresh(hass, loaded)
    assert state(hass, "sensor.kia_5_mileage") is not None

    # A vehicle that returns is added again.
    server.vehicles = vehicles
    await refresh(hass, loaded)
    assert state(hass, "device_tracker.vehicle_1234822") is not None
    assert state(hass, "sensor.kia_5_mileage") is None


async def test_mileage_errors(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Mileage can fail, come and go without affecting other entities."""
    server.mileage[VOLVO] = error(3000)
    server.mileage[UNNAMED] = {"mileage": 5000}
    await refresh(hass, loaded)
    assert state(hass, MILEAGE) == STATE_UNAVAILABLE
    assert state(hass, TRACKER) == "not_home"
    assert state(hass, "sensor.vehicle_1234822_mileage") is not None

    server.mileage[VOLVO] = error(5000)
    await refresh(hass, loaded)
    assert state(hass, MILEAGE) == STATE_UNAVAILABLE

    server.mileage[VOLVO] = {"mileage": 46000000}
    await refresh(hass, loaded)
    assert float(state(hass, MILEAGE)) == 46000
    assert "does not generate unique IDs" not in caplog.text

    server.mileage[VOLVO] = None
    await refresh(hass, loaded)
    assert state(hass, MILEAGE) == STATE_UNAVAILABLE


async def test_rejected_during_mileage(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """A password that is rejected halfway is not mistaken for a mileage error."""
    server.mileage[VOLVO] = error(5001)
    server.password = "changed"
    await refresh(hass, loaded)
    assert len(hass.config_entries.flow.async_progress()) == 1


async def test_live_updates(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """New positions are shown; unusable messages are ignored."""
    speed = f"sensor.{CAR}_speed"
    await server.push(
        make_position(speed=1, date=1798100000),  # older
        make_position(speed=2, latitude=None),
        make_position(speed=3, latitude="x"),
        make_position(speed=4, errorCode=3000),
        {"message": "OK", "error": None, "errorCode": None},
        "not json",
        make_position(speed=0, engineOn=False, date=1798200060),
    )
    await until(lambda: state(hass, speed) != "87")
    assert state(hass, speed) == "0"
    assert state(hass, f"binary_sensor.{CAR}_engine") == "off"
    assert (
        state(hass, f"sensor.{CAR}_last_trip_end")
        == dt_util.utc_from_timestamp(1798200000).isoformat()
    )

    await server.push(make_position(speed=None, engineOn=None, date=None))
    await until(lambda: state(hass, speed) == "unknown")
    assert state(hass, f"sensor.{CAR}_last_position") == "unknown"


async def test_heading_is_kept(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """The last heading stays when a new trip has no driven points yet."""
    heading, speed = f"sensor.{CAR}_heading", f"sensor.{CAR}_speed"
    still = {"speed": 0, "direction": 0, "date": 1798200060}
    for number, points in enumerate(([still], [], None), start=1):
        await server.push(
            make_position(speed=number, routePoints=points, date=1798200060 + number)
        )
        await until(lambda number=number: state(hass, speed) == str(number))
        assert state(hass, heading) == "270"

    driven = {"speed": 30, "direction": 45, "date": 1798200120}
    await server.push(make_position(routePoints=[driven], date=1798200120))
    await until(lambda: state(hass, heading) == "45")


async def test_address(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """The address follows the position; without one it is unknown."""
    await server.push(
        make_position(location=None, routeStartDate=None, date=1798200001)
    )
    await until(lambda: state(hass, ADDRESS) == STATE_UNKNOWN)
    assert state(hass, CITY) == STATE_UNKNOWN
    assert state(hass, COUNTRY) == STATE_UNKNOWN
    assert state(hass, TRIP_START) == STATE_UNKNOWN
    assert state(hass, TRACKER) == "not_home"
    await server.push(make_position(location={"road": "x" * 300}, date=1798200002))
    await until(lambda: state(hass, ADDRESS) == "x" * 255)


async def test_address_turned_off(
    hass: HomeAssistant, loaded: MockConfigEntry, until: Until
) -> None:
    """Turning the address off removes the sensor of that vehicle only."""
    hass.config_entries.async_update_entry(
        loaded, options={"show_address": {str(VOLVO): False}}
    )
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await until(lambda: state(hass, TRACKER) == "not_home")
    assert er.async_get(hass).async_get(ADDRESS) is None
    assert er.async_get(hass).async_get(CITY) is None
    assert er.async_get(hass).async_get(COUNTRY) is None
    assert state(hass, ADDRESS) is None
    assert state(hass, CITY) is None
    assert state(hass, "sensor.vehicle_1234822_address") is not None

    hass.config_entries.async_update_entry(loaded, options={})
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await until(
        lambda: state(hass, ADDRESS) == "Secretstreet, 9999 ZZ Hiddentown, Hiddenland"
    )


async def test_update_entity_action(
    hass: HomeAssistant, loaded: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """Asking for an update of a live entity is harmless."""
    await async_setup_component(hass, "homeassistant", {})
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": TRACKER}, blocking=True
    )
    await hass.async_block_till_done()
    assert state(hass, TRACKER) == "not_home"
    assert "Unexpected error" not in caplog.text


async def test_short_interruption(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A quick reconnect is not visible."""
    await server.drop()
    await until(lambda: len(server.sockets) == 2)
    await until(lambda: loaded.runtime_data.positions.stream.connected)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert state(hass, TRACKER) == "not_home"
    assert "Live connection lost" not in caplog.text


@pytest.mark.parametrize("mode", ["refuse", "close", "garbage", "surprise", "error"])
async def test_outage(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
    mode: str,
) -> None:
    """Live entities become unavailable after a minute; logged only once."""
    caplog.set_level(logging.INFO)
    server.socket_mode = mode
    await server.drop()
    await until(lambda: server.calls["websocket"] >= 3)
    assert state(hass, TRACKER) == "not_home"

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert state(hass, TRACKER) == STATE_UNAVAILABLE
    assert state(hass, MILEAGE) != STATE_UNAVAILABLE

    attempts = server.calls["websocket"]
    await until(lambda: server.calls["websocket"] >= attempts + 3)
    assert caplog.text.count("Live connection lost") == 1

    server.socket_mode = "normal"
    await until(lambda: state(hass, TRACKER) == "not_home")
    assert caplog.text.count("Live connection restored") == 1


async def test_silent_connection(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    until: Until,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A connection without heartbeats is replaced; ours are sent."""
    monkeypatch.setattr(stream, "SILENCE_TIMEOUT", 0.1)
    monkeypatch.setattr(stream, "HEARTBEAT_INTERVAL", 0.01)
    monkeypatch.setattr(stream, "STABLE_AFTER", 0.05)
    await server.drop()
    await until(lambda: len(server.sockets) >= 3)
    assert "HEARTBEAT" in server.received


async def _setup_voltage(
    hass: HomeAssistant, entry: MockConfigEntry, interval: int = 1
) -> None:
    """Set up with voltage turned on for the Volvo."""
    hass.config_entries.async_update_entry(
        entry,
        options={"voltage": {str(VOLVO): {"enabled": True, "interval": interval}}},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)


async def test_voltage(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
) -> None:
    """Voltage is read at its interval, and failures stay contained."""
    path = f"entity/getbatteryvoltage/{VOLVO}"
    await _setup_voltage(hass, entry, interval=5)
    await until(lambda: state(hass, VOLTAGE) == "12.63")
    await until(lambda: state(hass, TRACKER) == "not_home")
    assert server.calls[path] == 1

    async def advance(minutes: int) -> None:
        async_fire_time_changed(
            hass, dt_util.utcnow() + timedelta(minutes=minutes, seconds=2)
        )
        await hass.async_block_till_done()
        # The time jump also ends the websocket because of its silence timeout.
        await until(lambda: entry.runtime_data.positions.stream.connected)

    server.voltage[VOLVO] = error(3000)
    await advance(4)
    assert server.calls[path] == 1
    await advance(5)
    await until(lambda: state(hass, VOLTAGE) == STATE_UNAVAILABLE)
    assert state(hass, TRACKER) == "not_home"
    assert state(hass, MILEAGE) != STATE_UNAVAILABLE

    server.voltage[VOLVO] = 12.1
    await advance(5)
    await until(lambda: state(hass, VOLTAGE) == "12.1")

    server.voltage[VOLVO] = None
    await advance(5)
    await until(lambda: state(hass, VOLTAGE) == STATE_UNKNOWN)
    # Never read for a vehicle where it is off.
    assert not server.calls[f"entity/getbatteryvoltage/{UNNAMED}"]


async def test_voltage_wrong_password(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """A rejected password during a voltage reading starts reauth."""
    server.voltage[VOLVO] = error(5001)
    await _setup_voltage(hass, entry)
    await until(lambda: server.calls[LOGIN] >= 2)
    server.tokens.clear()
    server.password = "changed"
    await entry.runtime_data.voltage[VOLVO].async_refresh()
    assert len(hass.config_entries.flow.async_progress()) == 1


async def press(hass: HomeAssistant, entity_id: str) -> None:
    """Press a button."""
    await hass.services.async_call(
        "button", "press", {"entity_id": f"button.{entity_id}"}, blocking=True
    )
    await hass.async_block_till_done()


READ_VOLTAGE = f"{CAR}_read_battery_voltage"
REFRESH = "moving_intelligence_refresh_vehicles"
RECONNECT = "moving_intelligence_reconnect"


async def test_voltage_button(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """The button reads the voltage once; no periodic readings follow."""
    path = f"entity/getbatteryvoltage/{VOLVO}"
    assert not server.calls[path]
    await press(hass, READ_VOLTAGE)
    assert state(hass, VOLTAGE) == "12.63"

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=1))
    await hass.async_block_till_done()
    assert server.calls[path] == 1

    server.voltage[VOLVO] = error(3000)
    with pytest.raises(HomeAssistantError) as err:
        await press(hass, READ_VOLTAGE)
    assert err.value.translation_placeholders == {"error": "server error 3000"}
    assert state(hass, VOLTAGE) == STATE_UNAVAILABLE

    server.voltage[VOLVO] = None
    with pytest.raises(HomeAssistantError) as err:
        await press(hass, READ_VOLTAGE)
    assert err.value.translation_key == "no_voltage"
    assert not server.calls[f"entity/getbatteryvoltage/{UNNAMED}"]


async def test_voltage_sensor_disabled(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """Disabling the sensor stops the periodic readings, despite the button."""
    path = f"entity/getbatteryvoltage/{VOLVO}"
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{VOLVO}_battery_voltage",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await _setup_voltage(hass, entry)
    await press(hass, READ_VOLTAGE)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5))
    await hass.async_block_till_done()
    assert server.calls[path] == 1


async def test_voltage_turned_off(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """Turning periodic readings off keeps the sensor, without a value."""
    await _setup_voltage(hass, entry)
    await until(lambda: state(hass, VOLTAGE) == "12.63")
    hass.config_entries.async_update_entry(entry, options={})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert state(hass, VOLTAGE) == STATE_UNKNOWN
    assert server.calls[f"entity/getbatteryvoltage/{VOLVO}"] == 1


async def test_refresh_button(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """The button refreshes the vehicles, and also works after a failure."""
    server.mileage[VOLVO] = {"mileage": 46000000}
    await press(hass, REFRESH)
    assert float(state(hass, MILEAGE)) == 46000

    server.overrides[CONTEXT] = error(9999)
    with pytest.raises(HomeAssistantError):
        await press(hass, REFRESH)
    assert state(hass, MILEAGE) == STATE_UNAVAILABLE

    # Something nobody expected still gives a readable error.
    with (
        patch.object(
            loaded.runtime_data.client, "get_vehicles", side_effect=RuntimeError
        ),
        pytest.raises(HomeAssistantError) as err,
    ):
        await press(hass, REFRESH)
    assert err.value.translation_placeholders == {"error": "RuntimeError"}

    server.overrides.clear()
    await press(hass, REFRESH)
    assert float(state(hass, MILEAGE)) == 46000


async def test_reconnect_button(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    until: Until,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The button replaces the connection, and skips the wait during an outage."""
    monkeypatch.setattr(stream, "MIN_BACKOFF", 1000)
    monkeypatch.setattr(stream, "MAX_BACKOFF", 1000)
    connection = loaded.runtime_data.positions.stream
    caplog.set_level(logging.DEBUG)
    await press(hass, RECONNECT)
    await until(lambda: connection.connect_count == 2 and connection.connected)
    await until(lambda: len(server.sockets) == 2)
    assert "Reconnecting in" not in caplog.text
    assert server.sockets[0].closed
    assert state(hass, TRACKER) == "not_home"

    await server.drop()
    await until(lambda: not connection.connected)
    # Nothing happens by itself during the long wait.
    await asyncio.sleep(0.1)
    assert connection.connect_count == 2
    await press(hass, RECONNECT)
    await until(lambda: connection.connect_count == 3 and connection.connected)


async def test_reconnect_button_wrong_password(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """Reconnecting is refused while a new password is needed."""
    server.tokens.clear()
    server.password = "changed"
    await press(hass, RECONNECT)
    await until(hass.config_entries.flow.async_progress)
    with pytest.raises(HomeAssistantError) as err:
        await press(hass, RECONNECT)
    assert err.value.translation_key == "invalid_auth"
    assert server.calls[LOGIN] == 2


async def test_diagnostics(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Diagnostics are useful, and contain nothing personal."""
    caplog.set_level(logging.DEBUG)
    await _setup_voltage(hass, entry)
    await until(lambda: state(hass, VOLTAGE) == "12.63")
    await until(lambda: state(hass, TRACKER) == "not_home")
    result = await async_get_config_entry_diagnostics(hass, entry)

    car = result["vehicles"]["vehicle_1"]
    assert car["brand"] == "Volvo"
    assert car["voltage_enabled"] is True
    assert car["entities_available"]["location"] is True
    assert result["vehicles"]["vehicle_2"]["last_mileage_error"] == 5000
    assert result["vehicles"]["vehicle_2"]["position_age_seconds"] is None
    assert result["websocket"]["connected"] is True
    assert result["websocket"]["reconnects"] == 0
    shapes = result["response_shapes"]
    assert shapes["battery_voltage"] == "float"
    assert shapes["websocket_position"]["location"] == {
        "road": "str",
        "city": "str",
        "country": "str",
        "postalCode": "str",
        "alias": "str",
    }
    assert shapes["context"]["contractorDTO"] == {"iban": "str", "<masked>": "int"}

    private: list[Any] = [
        *PRIVATE.values(),
        *server.tokens,
        "NL-99-XX",
        EMAIL,
        PASSWORD,
        "52123456",
        "52.123456",
        "4.654321",
    ]
    text = json.dumps(result)
    for value in [*private, str(VOLVO), str(UNNAMED)]:
        assert value not in text, value

    # The same goes for our own log messages and everything stored in HA.
    logs = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(f"custom_components.{DOMAIN}")
    )
    for value in [*private, str(VOLVO), str(UNNAMED)]:
        assert value not in logs, value
    registries = str(
        dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    )
    # The address, city and country sensors are the only place for the address.
    assert state(hass, ADDRESS) == "Secretstreet, 9999 ZZ Hiddentown, Hiddenland"
    states = str(
        [
            (item.state, dict(item.attributes))
            for item in hass.states.async_all()
            if item.entity_id not in (ADDRESS, CITY, COUNTRY)
        ]
    )
    for value in PRIVATE.values():
        assert value not in registries + states, value


async def test_debug_logging(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The log explains what happens, also in case of errors, without private data."""
    caplog.set_level(logging.DEBUG)
    server.positions.append(make_position(999))
    server.voltage[VOLVO] = error(3000)
    await _setup_voltage(hass, entry)
    await until(lambda: "voltage of vehicle_1 failed" in caplog.text)
    await until(lambda: "Position received for unknown vehicle" in caplog.text)
    await server.push(make_position(date=1798100000))
    await until(lambda: "a newer position is known" in caplog.text)

    server.tokens.clear()
    server.mileage[VOLVO] = error(3000)
    server.vehicles.pop()
    await refresh(hass, entry)
    await until(lambda: "number 2" in caplog.text)
    server.overrides[CONTEXT] = error(9999)
    await refresh(hass, entry)

    text = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(f"custom_components.{DOMAIN}")
    )
    for expected in (
        "Logged in, token expires at",
        "Request context: HTTP 200 in",
        "Request context returned error code 9999",
        "2 vehicles in the account, 2 added and 0 removed",
        "1 vehicles in the account, 0 added and 1 removed",
        "Position received for vehicle_1, age",
        "Getting mileage of vehicle_1 failed: server error 3000",
        "Token rejected, logging in again",
        "Token was replaced, reconnecting",
        "Reconnecting in",
    ):
        assert expected in text, expected
    for value in (
        *PRIVATE.values(),
        *server.tokens,
        EMAIL,
        PASSWORD,
        str(VOLVO),
        str(UNNAMED),
        "52.123456",
        "52123456",
        "4.654321",
        "server text",
    ):
        assert value not in text, value


async def test_diagnostics_offline(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Diagnostics also work without a connection or token expiry."""
    server.socket_mode = "refuse"
    assert await hass.config_entries.async_setup(entry.entry_id)
    entry.runtime_data.client.token_expires = None
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["websocket"] == {
        "connected": False,
        "reconnects": 0,
        "last_message": None,
    }
    assert result["token_expires"] is None
