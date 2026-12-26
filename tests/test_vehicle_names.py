"""Tests for the names of vehicles."""

from __future__ import annotations

from typing import Any

from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .fake_server import ACCOUNT_ID, UNNAMED, VOLVO, FakeServer
from .test_init import refresh

XC40 = {"brand": "Volvo", "model": "XC40"}


def set_vehicles(server: FakeServer, vehicles: dict[int, dict[str, Any]]) -> None:
    """Replace the vehicles in the account."""
    server.vehicles = [{"id": key, **value} for key, value in vehicles.items()]
    for key in vehicles:
        server.mileage[key] = {"mileage": 1000}


def device_names(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str | None]:
    """Return the device name per vehicle id."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return {
        identifier: device.name
        for device in devices
        for _, identifier in device.identifiers
        if not identifier.startswith("account_")
    }


def entity_id(hass: HomeAssistant, vehicle_id: int, key: str = "speed") -> str | None:
    """Return the entity id of a vehicle's entity."""
    return er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{vehicle_id}_{key}"
    )


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the account."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def picker(hass: HomeAssistant, entry: MockConfigEntry) -> list[str]:
    """Return the labels of the vehicle picker in the options."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    selector = next(iter(result["data_schema"].schema.values()))
    return [option["label"] for option in selector.config["options"]]


async def test_unique_names(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """A name that only one vehicle has goes without the ID."""
    await setup(hass, entry)
    assert device_names(hass, entry) == {
        str(VOLVO): "Volvo XC40",
        str(UNNAMED): "Vehicle",
    }
    assert entity_id(hass, VOLVO) == "sensor.volvo_xc40_speed"
    assert entity_id(hass, UNNAMED) == "sensor.vehicle_speed"
    assert await picker(hass, entry) == ["Volvo XC40", "Vehicle"]


async def test_missing_brand_or_model(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """What is known is the name; capitals are kept and count as a difference."""
    set_vehicles(
        server,
        {
            1: {"brand": "BMW"},
            2: {"model": "XC40"},
            3: {},
            4: {"brand": "bmw"},
        },
    )
    await setup(hass, entry)
    assert await picker(hass, entry) == ["BMW", "XC40", "Vehicle", "bmw"]
    assert device_names(hass, entry) == {
        "1": "BMW",
        "2": "XC40",
        "3": "Vehicle",
        "4": "bmw",
    }


async def test_clash_at_setup(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """All vehicles that share a name get their ID, also in the picker."""
    set_vehicles(
        server, {VOLVO: XC40, UNNAMED: XC40, 1: {}, 2: {}, 3: {"brand": "Kia"}}
    )
    await setup(hass, entry)
    names = [
        "Volvo XC40 (1234821)",
        "Volvo XC40 (1234822)",
        "Vehicle (1)",
        "Vehicle (2)",
        "Kia",
    ]
    assert sorted(device_names(hass, entry).values()) == sorted(names)
    assert await picker(hass, entry) == names
    assert entity_id(hass, VOLVO) == "sensor.volvo_xc40_1234821_speed"


async def test_clash_starts_and_ends_at_refresh(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Names follow the account without a restart; entity IDs stay."""
    set_vehicles(server, {VOLVO: XC40})
    await setup(hass, entry)
    set_vehicles(server, {VOLVO: XC40, UNNAMED: XC40})
    await refresh(hass, entry)
    assert device_names(hass, entry) == {
        str(VOLVO): "Volvo XC40 (1234821)",
        str(UNNAMED): "Volvo XC40 (1234822)",
    }
    assert entity_id(hass, VOLVO) == "sensor.volvo_xc40_speed"
    assert entity_id(hass, UNNAMED) == "sensor.volvo_xc40_1234822_speed"
    assert await picker(hass, entry) == [
        "Volvo XC40 (1234821)",
        "Volvo XC40 (1234822)",
    ]

    set_vehicles(server, {UNNAMED: XC40})
    await refresh(hass, entry)
    assert device_names(hass, entry) == {str(UNNAMED): "Volvo XC40"}
    assert entity_id(hass, UNNAMED) == "sensor.volvo_xc40_1234822_speed"
    assert await picker(hass, entry) == ["Volvo XC40"]


async def test_name_set_by_user_is_kept(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """A clash does not change the name that the user gave."""
    set_vehicles(server, {VOLVO: XC40})
    await setup(hass, entry)
    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, str(VOLVO)), entry.entry_id
    )
    assert device
    registry.async_update_device(device.id, name_by_user="Family car")

    set_vehicles(server, {VOLVO: XC40, UNNAMED: XC40})
    await refresh(hass, entry)
    device = registry.async_get(device.id)
    assert device
    assert device.name_by_user == "Family car"
    assert device.name == "Volvo XC40 (1234821)"
    assert (device.manufacturer, device.model) == ("Volvo", "XC40")


async def test_new_entity_id_does_not_bring_back_old_name(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Changing an entity ID after a clash started keeps the current name."""
    set_vehicles(server, {VOLVO: XC40})
    await setup(hass, entry)
    set_vehicles(server, {VOLVO: XC40, UNNAMED: XC40})
    await refresh(hass, entry)

    registry = er.async_get(hass)
    # The first two do work when they are added, the button does not.
    for platform, key in (
        ("binary_sensor", "battery_health"),
        ("sensor", "battery_voltage"),
        ("button", "read_battery_voltage"),
    ):
        old = registry.async_get_entity_id(platform, DOMAIN, f"{VOLVO}_{key}")
        assert old
        registry.async_update_entity(old, new_entity_id=f"{platform}.mine")
        await hass.async_block_till_done()
        assert device_names(hass, entry)[str(VOLVO)] == "Volvo XC40 (1234821)"


async def test_replaced_vehicle_takes_over_the_entity_ids(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """A vehicle replaced by one of the same model is not a clash."""
    set_vehicles(server, {VOLVO: XC40})
    await setup(hass, entry)
    set_vehicles(server, {UNNAMED: XC40})
    await refresh(hass, entry)
    assert device_names(hass, entry) == {str(UNNAMED): "Volvo XC40"}
    assert entity_id(hass, UNNAMED) == "sensor.volvo_xc40_speed"


async def test_existing_installation(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """After an update only the names change, except those set by the user."""
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    set_vehicles(server, {VOLVO: XC40, UNNAMED: {"brand": "Kia"}})
    old = {}
    for vehicle_id, name, slug in (
        (VOLVO, "Volvo XC40 (1234821)", "volvo_xc40_1234821"),
        (UNNAMED, "Kia (1234822)", "kia_1234822"),
    ):
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, str(vehicle_id))},
            name=name,
        )
        old[vehicle_id] = entities.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{vehicle_id}_speed",
            config_entry=entry,
            device_id=device.id,
            suggested_object_id=f"{slug}_speed",
        )
    kia = devices.async_get_device_by_identifier((DOMAIN, str(UNNAMED)), entry.entry_id)
    assert kia
    devices.async_update_device(kia.id, name_by_user="Family car")

    await setup(hass, entry)

    assert device_names(hass, entry) == {str(VOLVO): "Volvo XC40", str(UNNAMED): "Kia"}
    kia = devices.async_get(kia.id)
    assert kia
    assert kia.name_by_user == "Family car"
    for vehicle_id, before in old.items():
        after = entities.async_get(before.entity_id)
        assert after
        # The same registry entry, so the history stays with it.
        assert (after.id, after.unique_id) == (before.id, f"{vehicle_id}_speed")
    assert entity_id(hass, VOLVO) == "sensor.volvo_xc40_1234821_speed"
    assert entity_id(hass, UNNAMED) == "sensor.kia_1234822_speed"
    assert devices.async_get_device_by_identifier(
        (DOMAIN, f"account_{ACCOUNT_ID}"), entry.entry_id
    )
