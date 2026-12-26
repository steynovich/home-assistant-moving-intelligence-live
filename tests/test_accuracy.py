"""Tests for the accuracy of a location."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.api import Position
from homeassistant.core import HomeAssistant

from .conftest import Until
from .fake_server import FakeServer, make_position
from .test_init import CAR, TRACKER, state

SPEED = f"sensor.{CAR}_speed"


def accuracy(hass: HomeAssistant) -> float:
    """Return the accuracy that the device tracker shows."""
    return hass.states.get(TRACKER).attributes["gps_accuracy"]


@pytest.mark.parametrize(
    ("radius", "expected"),
    [(0, 0), (850, 850), (None, 0), (-1, 0), (True, 0), ("850", 0), (12.5, 0)],
)
def test_radius(radius: Any, expected: int) -> None:
    """Anything but a whole number of 0 or higher counts as 0."""
    accuracy = Position.from_api(make_position(radius=radius)).accuracy
    assert accuracy == expected
    assert type(accuracy) is int


async def test_accuracy_follows_the_position(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """The accuracy belongs to the position shown, not to an earlier one."""
    # This position has no radius.
    assert accuracy(hass) == 0

    updates: list[tuple[dict[str, Any], int]] = [
        ({"radius": 850}, 850),
        ({"radius": 0}, 0),
        ({"radius": 900}, 900),
        ({}, 0),
        ({"radius": 900}, 900),
        ({"radius": "wrong"}, 0),
    ]
    for number, (changes, expected) in enumerate(updates, start=1):
        await server.push(
            make_position(
                date=1798200000 + number,
                speed=number,
                latitude=52000000 + number,
                **changes,
            )
        )
        await until(lambda number=number: state(hass, SPEED) == str(number))
        assert accuracy(hass) == expected
        assert hass.states.get(TRACKER).attributes["latitude"] == 52 + number / 1e6


async def test_estimate_that_overlaps_a_zone(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """An estimate about 550 m from home is home if its circle touches the zone."""
    await hass.config.async_update(latitude=52.128456, longitude=4.654321, radius=100)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: state(hass, TRACKER) == "not_home")

    await server.push(make_position(radius=400, speed=1, date=1798200001))
    await until(lambda: state(hass, SPEED) == "1")
    assert state(hass, TRACKER) == "not_home"

    await server.push(make_position(radius=600, date=1798200002))
    await until(lambda: state(hass, TRACKER) == "home")
