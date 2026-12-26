"""Tests for the license plate sensor."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.api.models import Vehicle
from custom_components.moving_intelligence_live.const import DOMAIN
from custom_components.moving_intelligence_live.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.const import STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import Until
from .fake_server import PRIVATE, UNNAMED, VOLVO, FakeServer
from .test_config_flow import _pick
from .test_init import CAR, TRACKER, refresh, state

PLATE = f"sensor.{CAR}_license_plate"
OTHER_PLATE = "sensor.vehicle_1234822_license_plate"
ON = {"show_license_plate": {str(VOLVO): True, str(UNNAMED): True}}


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"license": "  ab 12-cd "}, "ab 12-cd"),
        ({"license": " "}, None),
        ({"license": None}, None),
        ({}, None),
    ],
)
def test_parsing(data: dict[str, Any], expected: str | None) -> None:
    """Only the surrounding spaces are removed, and the repr leaves it out."""
    vehicle = Vehicle.from_api({"id": 1, **data})
    assert vehicle.license_plate == expected
    if expected:
        assert expected not in repr(vehicle)


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    until: Until,
    options: dict[str, Any],
) -> None:
    """Set up with options, and wait for the first position."""
    hass.config_entries.async_update_entry(entry, options=options)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: state(hass, TRACKER) == "not_home")


def _logs(caplog: pytest.LogCaptureFixture) -> str:
    """Return the log messages of this integration."""
    return "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(f"custom_components.{DOMAIN}")
    )


async def _everything_but_the_sensor(
    hass: HomeAssistant, entry: MockConfigEntry
) -> str:
    """Return all that is stored or shown, except the state of the plate sensor."""
    registry = er.async_get(hass)
    return "".join(
        (
            json.dumps(await async_get_config_entry_diagnostics(hass, entry)),
            str(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)),
            str(
                [
                    item.as_partial_dict
                    for item in er.async_entries_for_config_entry(
                        registry, entry.entry_id
                    )
                ]
            ),
            str(
                [
                    (
                        item.entity_id,
                        None if item.entity_id == PLATE else item.state,
                        dict(item.attributes),
                    )
                    for item in hass.states.async_all()
                ]
            ),
            str(entry.runtime_data.vehicles.data),
            str(dict(entry.options)),
        )
    )


async def test_off_by_default(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An existing installation does not start storing license plates."""
    caplog.set_level(logging.DEBUG)
    options = {
        "show_address": {str(VOLVO): False},
        "voltage": {str(VOLVO): {"enabled": False, "interval": 5}},
    }
    await _setup(hass, entry, until, options)

    assert state(hass, PLATE) is None
    assert er.async_get(hass).async_get(PLATE) is None
    assert entry.options == options
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["vehicles"]["vehicle_1"]["license_plate_shown"] is False
    stored = await _everything_but_the_sensor(hass, entry) + _logs(caplog)
    assert PRIVATE["license"] not in stored


async def test_turned_on_and_off(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The plate is only in the state of its sensor, and only while turned on."""
    caplog.set_level(logging.DEBUG)
    voltage = {str(VOLVO): {"enabled": False, "interval": 5}}
    await _setup(hass, entry, until, {"voltage": voltage})

    async def choose(show: bool) -> None:
        result = await _pick(hass, entry, VOLVO)
        labels = str(result["data_schema"].schema)
        assert PRIVATE["license"] not in labels
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "show_address": True,
                "show_license_plate": show,
                "enabled": False,
                "interval": 5,
            },
        )
        await hass.async_block_till_done()
        await until(lambda: state(hass, TRACKER) == "not_home")

    await choose(True)
    assert entry.options == {
        "show_address": {str(VOLVO): True},
        "show_license_plate": {str(VOLVO): True},
        "voltage": voltage,
    }
    assert state(hass, PLATE) == PRIVATE["license"]
    registered = er.async_get(hass).async_get(PLATE)
    assert registered.unique_id == f"{VOLVO}_license_plate"
    assert registered.entity_category is EntityCategory.DIAGNOSTIC
    assert hass.states.get(PLATE).name == "Volvo XC40 (1234821) License plate"

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["vehicles"]["vehicle_1"]["license_plate_shown"] is True
    assert result["vehicles"]["vehicle_2"]["license_plate_shown"] is False
    stored = await _everything_but_the_sensor(hass, entry) + _logs(caplog)
    assert PRIVATE["license"] not in stored
    picker = await hass.config_entries.options.async_init(entry.entry_id)
    selector = picker["data_schema"].schema["vehicle"]
    assert PRIVATE["license"] not in str(selector.config)

    await choose(False)
    assert state(hass, PLATE) is None
    assert er.async_get(hass).async_get(PLATE) is None

    await choose(True)
    assert state(hass, PLATE) == PRIVATE["license"]


async def test_added_changed_and_removed(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    until: Until,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The sensor follows the plate at every refresh, also across a reload."""
    other = server.vehicles[1]
    await _setup(hass, entry, until, ON)
    # No plate, no sensor.
    assert state(hass, OTHER_PLATE) is None

    other["license"] = ""
    await refresh(hass, entry)
    assert er.async_get(hass).async_get(OTHER_PLATE) is None

    other["license"] = "XY-999-Z"
    await refresh(hass, entry)
    assert state(hass, OTHER_PLATE) == "XY-999-Z"

    other["license"] = "ZZ-000-A"
    await refresh(hass, entry)
    assert state(hass, OTHER_PLATE) == "ZZ-000-A"

    del other["license"]
    await refresh(hass, entry)
    assert state(hass, OTHER_PLATE) == STATE_UNAVAILABLE
    assert state(hass, PLATE) == PRIVATE["license"]

    other["license"] = "ZZ-000-A"
    await refresh(hass, entry)
    assert state(hass, OTHER_PLATE) == "ZZ-000-A"

    # Gone while the integration was not running: unavailable, not an error.
    del other["license"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await until(lambda: state(hass, TRACKER) == "not_home")
    assert state(hass, OTHER_PLATE) == STATE_UNAVAILABLE
    await refresh(hass, entry)
    assert state(hass, OTHER_PLATE) == STATE_UNAVAILABLE

    other["license"] = "XY-999-Z"
    await refresh(hass, entry)
    assert state(hass, OTHER_PLATE) == "XY-999-Z"
    assert "Error" not in caplog.text
    assert "does not generate unique IDs" not in caplog.text


async def test_vehicle_removed(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> None:
    """The sensor goes with its vehicle, and returns with it."""
    volvo, other = server.vehicles
    await _setup(hass, entry, until, ON)

    server.vehicles = [other]
    await refresh(hass, entry)
    assert state(hass, PLATE) is None

    server.vehicles = [volvo, other]
    await refresh(hass, entry)
    assert state(hass, PLATE) == PRIVATE["license"]
