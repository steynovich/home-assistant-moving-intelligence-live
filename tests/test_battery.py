"""Tests for the battery voltage readings and the battery health."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.moving_intelligence_live.const import DOMAIN
from custom_components.moving_intelligence_live.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import Until
from .fake_server import UNNAMED, VOLVO, FakeServer, error
from .test_init import (
    CAR,
    READ_VOLTAGE,
    VOLTAGE,
    _setup_voltage,
    press,
    refresh,
    state,
)

PATH = f"entity/getbatteryvoltage/{VOLVO}"
OTHER_PATH = f"entity/getbatteryvoltage/{UNNAMED}"
HEALTH = f"binary_sensor.{CAR}_battery_health"
OTHER_HEALTH = "binary_sensor.vehicle_1234822_battery_health"
BOTH_PERIODIC = {
    "voltage": {
        str(vehicle_id): {"enabled": True, "interval": 5}
        for vehicle_id in (VOLVO, UNNAMED)
    }
}


def attributes(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """Return the attributes of an entity."""
    found = hass.states.get(entity_id)
    assert found
    return dict(found.attributes)


async def test_last_read_with_button(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The time belongs to the voltage that is shown."""
    assert attributes(hass, VOLTAGE)["last_read"] is None

    freezer.move_to("2027-01-01T12:00:00+00:00")
    await press(hass, READ_VOLTAGE)
    assert attributes(hass, VOLTAGE)["last_read"] == datetime(
        2027, 1, 1, 12, tzinfo=UTC
    )

    # The same voltage again.
    freezer.move_to("2027-01-01T13:00:00+00:00")
    await press(hass, READ_VOLTAGE)
    assert state(hass, VOLTAGE) == "12.63"
    assert attributes(hass, VOLTAGE)["last_read"] == datetime(
        2027, 1, 1, 13, tzinfo=UTC
    )

    server.voltage[VOLVO] = error(3000)
    with pytest.raises(HomeAssistantError):
        await press(hass, READ_VOLTAGE)
    assert state(hass, VOLTAGE) == STATE_UNAVAILABLE
    assert "last_read" not in attributes(hass, VOLTAGE)

    server.voltage[VOLVO] = 12.5
    freezer.move_to("2027-01-01T14:00:00+00:00")
    await press(hass, READ_VOLTAGE)
    assert attributes(hass, VOLTAGE)["last_read"] == datetime(
        2027, 1, 1, 14, tzinfo=UTC
    )

    server.voltage[VOLVO] = None
    with pytest.raises(HomeAssistantError):
        await press(hass, READ_VOLTAGE)
    assert state(hass, VOLTAGE) == STATE_UNKNOWN
    assert attributes(hass, VOLTAGE)["last_read"] is None


async def test_last_read_periodic(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """Periodic readings set the time too."""
    before = dt_util.utcnow()
    await _setup_voltage(hass, entry, interval=5)
    await until(lambda: state(hass, VOLTAGE) == "12.63")
    first = attributes(hass, VOLTAGE)["last_read"]
    assert before <= first <= dt_util.utcnow()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5, seconds=2))
    await until(lambda: attributes(hass, VOLTAGE)["last_read"] > first)
    assert server.calls[PATH] == 2
    assert state(hass, VOLTAGE) == "12.63"


async def test_last_read_is_not_recorded(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """The recorder skips the time of the reading."""
    found = hass.states.get(VOLTAGE)
    assert found and found.state_info
    assert "last_read" in found.state_info["unrecorded_attributes"]


def health(hass: HomeAssistant) -> tuple[str | None, bool | None]:
    """Return the state and the reason of the battery health."""
    return state(hass, HEALTH), attributes(hass, HEALTH)["battery_low"]


async def advance(hass: HomeAssistant, entry: MockConfigEntry, until: Until) -> None:
    """Pass one interval of five minutes."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5, seconds=2))
    await hass.async_block_till_done()
    # The time jump also ends the websocket because of its silence timeout.
    await until(lambda: entry.runtime_data.positions.stream.connected)


async def setup_both(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Set up with periodic readings for both vehicles."""
    server.voltage[UNNAMED] = 12.5
    hass.config_entries.async_update_entry(entry, options=BOTH_PERIODIC)
    assert await hass.config_entries.async_setup(entry.entry_id)


@pytest.mark.parametrize(
    ("voltage", "expected"),
    [(11.4, ("on", True)), (12.0, ("on", True)), (12.01, ("off", False))],
)
async def test_battery_health(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    voltage: float,
    expected: tuple[str, bool],
) -> None:
    """A voltage of 12.0 V or lower is a problem; periodic readings are off."""
    registered = er.async_get(hass).async_get(HEALTH)
    assert registered and registered.entity_category == "diagnostic"
    assert attributes(hass, HEALTH)["device_class"] == "problem"
    assert health(hass) == (STATE_UNKNOWN, None)

    server.voltage[VOLVO] = voltage
    await press(hass, READ_VOLTAGE)
    assert health(hass) == expected
    assert state(hass, OTHER_HEALTH) == STATE_UNKNOWN


@pytest.mark.parametrize("voltage", [11.9, 12.6])
async def test_battery_health_keeps_the_last_result(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, voltage: float
) -> None:
    """Failed and empty readings change nothing."""
    server.voltage[VOLVO] = voltage
    await press(hass, READ_VOLTAGE)
    result = health(hass)
    for server.voltage[VOLVO] in (error(3000), None):
        with pytest.raises(HomeAssistantError):
            await press(hass, READ_VOLTAGE)
        assert health(hass) == result


async def test_low_battery_pauses_periodic_readings(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """Only a manual reading above 12.0 V resumes them, for that vehicle only."""
    server.voltage[VOLVO] = 12.0
    await setup_both(hass, server, entry)
    await until(lambda: state(hass, HEALTH) == "on")
    await until(lambda: server.calls[OTHER_PATH] == 1)

    await advance(hass, entry, until)
    await until(lambda: server.calls[OTHER_PATH] == 2)
    assert server.calls[PATH] == 1

    # A low or failed manual reading keeps the pause.
    await press(hass, READ_VOLTAGE)
    server.voltage[VOLVO] = error(3000)
    with pytest.raises(HomeAssistantError):
        await press(hass, READ_VOLTAGE)
    await advance(hass, entry, until)
    await until(lambda: server.calls[OTHER_PATH] == 3)
    assert server.calls[PATH] == 3

    server.voltage[VOLVO] = 12.01
    await press(hass, READ_VOLTAGE)
    assert health(hass) == ("off", False)
    await advance(hass, entry, until)
    await until(lambda: server.calls[PATH] == 5)

    # A later low periodic reading pauses again.
    server.voltage[VOLVO] = 11.9
    await advance(hass, entry, until)
    await until(lambda: state(hass, HEALTH) == "on")
    calls = server.calls[OTHER_PATH]
    await advance(hass, entry, until)
    await until(lambda: server.calls[OTHER_PATH] > calls)
    assert server.calls[PATH] == 6


async def test_pause_survives_reload_and_options(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    hass_storage: dict[str, Any],
) -> None:
    """Reloading and changing the options cause no reading while paused."""
    server.voltage[VOLVO] = 11.9
    await setup_both(hass, server, entry)
    # Reload right after the reading.
    await until(lambda: state(hass, HEALTH) == "on")
    off = {"voltage": {str(VOLVO): {"enabled": False, "interval": 5}}}
    for options in (BOTH_PERIODIC, off, BOTH_PERIODIC):
        hass.config_entries.async_update_entry(entry, options=options)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert health(hass) == ("on", True)
        assert state(hass, VOLTAGE) == STATE_UNKNOWN
    calls = server.calls[OTHER_PATH]
    await advance(hass, entry, until)
    await until(lambda: server.calls[OTHER_PATH] > calls)
    assert server.calls[PATH] == 1
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    assert stored == {str(VOLVO): True, str(UNNAMED): False}


async def test_pause_survives_restart(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    hass_storage: dict[str, Any],
) -> None:
    """A stored low result is known before the first periodic reading."""
    key = f"{DOMAIN}.{entry.entry_id}"
    hass_storage[key] = {"version": 1, "key": key, "data": {str(VOLVO): True}}
    await setup_both(hass, server, entry)
    await until(lambda: server.calls[OTHER_PATH] == 1)
    assert health(hass) == ("on", True)
    await advance(hass, entry, until)
    await until(lambda: server.calls[OTHER_PATH] == 2)
    assert not server.calls[PATH]


async def test_no_resume_when_periodic_readings_are_off(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """A good reading does not turn periodic readings on."""
    for server.voltage[VOLVO] in (11.9, 12.6):
        await press(hass, READ_VOLTAGE)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=1))
    await hass.async_block_till_done()
    assert server.calls[PATH] == 2


async def test_update_entity_reads_while_paused(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """Asking for an update counts as a manual reading."""
    server.voltage[VOLVO] = 11.9
    await press(hass, READ_VOLTAGE)
    await async_setup_component(hass, "homeassistant", {})
    server.voltage[VOLVO] = 12.6
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": VOLTAGE}, blocking=True
    )
    await until(lambda: state(hass, HEALTH) == "off")
    assert server.calls[PATH] == 2


async def test_disabled_voltage_sensor_with_battery_health(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """Battery health keeps working, without keeping periodic readings going."""
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{VOLVO}_battery_voltage",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await setup_both(hass, server, entry)
    await press(hass, READ_VOLTAGE)
    assert health(hass) == ("off", False)
    await until(lambda: server.calls[OTHER_PATH] == 1)
    await advance(hass, entry, until)
    await until(lambda: server.calls[OTHER_PATH] == 2)
    assert server.calls[PATH] == 1


async def test_vehicle_that_left_is_forgotten(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    hass_storage: dict[str, Any],
) -> None:
    """A vehicle that returns starts again with an unknown battery."""
    server.voltage[VOLVO] = 11.9
    await setup_both(hass, server, entry)
    await until(lambda: state(hass, HEALTH) == "on")
    vehicles = server.vehicles
    server.vehicles = vehicles[1:]
    await refresh(hass, entry)
    await hass.async_block_till_done()

    server.voltage[VOLVO] = error(3000)
    server.vehicles = vehicles
    await refresh(hass, entry)
    await until(lambda: server.calls[PATH] == 2)
    assert health(hass) == (STATE_UNKNOWN, None)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert str(VOLVO) not in hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]


async def test_removing_the_account_forgets_the_results(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """Nothing is left behind."""
    await press(hass, READ_VOLTAGE)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    key = f"{DOMAIN}.{loaded.entry_id}"
    assert key in hass_storage
    assert await hass.config_entries.async_remove(loaded.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


async def test_diagnostics_show_the_pause(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry
) -> None:
    """Diagnostics tell which vehicles are paused."""
    server.voltage[VOLVO] = 11.9
    await press(hass, READ_VOLTAGE)
    result = await async_get_config_entry_diagnostics(hass, loaded)
    assert result["vehicles"]["vehicle_1"]["voltage_paused"] is True
    assert result["vehicles"]["vehicle_2"]["voltage_paused"] is False
