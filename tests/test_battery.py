"""Tests for the battery voltage readings and the battery health."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .conftest import Until
from .fake_server import VOLVO, FakeServer, error
from .test_init import READ_VOLTAGE, VOLTAGE, _setup_voltage, press, state

PATH = f"entity/getbatteryvoltage/{VOLVO}"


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
