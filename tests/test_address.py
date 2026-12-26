"""Tests for the address sensor."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.api import Position
from custom_components.moving_intelligence_live.api.models import format_address
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .conftest import Until
from .fake_server import FakeServer, make_position
from .test_init import ADDRESS

PARTS = ("road", "house_number", "postal_code", "city", "country", "alias")
COMPLETE = {
    "road": "Dorpsstraat",
    "houseNumber": "12",
    "postalCode": "3512 AB",
    "city": "Utrecht",
    "country": "Nederland",
    "alias": "Office",
}


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        (COMPLETE, "Dorpsstraat 12, 3512 AB Utrecht, Nederland"),
        # Outside the Netherlands the order is the same.
        (
            {
                "road": "Rue des Fleurs",
                "houseNumber": "25",
                "postalCode": "33500",
                "city": "Libourne",
                "country": "France",
            },
            "Rue des Fleurs 25, 33500 Libourne, France",
        ),
        (
            {"city": "London", "postalCode": " EC1Y 8SY "},
            "EC1Y 8SY London",
        ),
        ({"road": "Dorpsstraat", "postalCode": "3512 AB"}, "Dorpsstraat, 3512 AB"),
        ({"houseNumber": "12", "country": "Nederland"}, "Nederland"),
        ({"road": "Dorpsstraat", "country": "Nederland"}, "Dorpsstraat, Nederland"),
        (
            {"road": "r:A2|e:Everdingen|12", "city": "m:Vianen", "country": "null"},
            "A2/Everdingen/(12), Vianen",
        ),
        ({"postalCode": "null", "houseNumber": "12", "alias": "Office"}, None),
    ],
)
def test_state(location: dict[str, Any], expected: str | None) -> None:
    """Missing parts are skipped; the alias is never part of the address."""
    assert format_address(location) == expected


def test_parts_not_in_repr() -> None:
    """Logging a position by accident does not reveal any part of the address."""
    # A house number that doesn't also occur in the times of the position.
    location = {**COMPLETE, "houseNumber": "48b"}
    text = repr(Position.from_api(make_position(location=location)))
    for value in location.values():
        assert value not in text, value


@pytest.mark.parametrize(
    ("location", "state", "parts"),
    [
        (
            COMPLETE,
            "Dorpsstraat 12, 3512 AB Utrecht, Nederland",
            ("Dorpsstraat", "12", "3512 AB", "Utrecht", "Nederland", "Office"),
        ),
        (
            {
                "road": "r:A2|e:Everdingen|12",
                "city": "null|m:Vianen",
                "country": "Nederland|Holland",
            },
            "A2/Everdingen/(12), Vianen, Nederland",
            ("A2/Everdingen/(12)", None, None, "Vianen", "Nederland", None),
        ),
        (
            {"houseNumber": 12, "city": "Utrecht", "alias": " "},
            "Utrecht",
            (None, "12", None, "Utrecht", None, None),
        ),
        (None, STATE_UNKNOWN, (None,) * 6),
    ],
)
async def test_attributes(
    hass: HomeAssistant,
    server: FakeServer,
    loaded: MockConfigEntry,
    until: Until,
    location: dict[str, Any] | None,
    state: str,
    parts: tuple[str | None, ...],
) -> None:
    """Every part is an attribute, also when it is missing."""
    await server.push(make_position(location=location, date=1798200001))
    await until(lambda: hass.states.get(ADDRESS).state == state)
    attributes = hass.states.get(ADDRESS).attributes
    assert {key: attributes[key] for key in PARTS} == dict(
        zip(PARTS, parts, strict=True)
    )
