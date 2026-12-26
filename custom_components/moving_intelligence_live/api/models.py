"""Data returned by the Moving Intelligence client.

Only the fields the integration needs are kept: the chassis number is dropped
here on purpose. The license plate is kept for its sensor only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import re
from typing import Any, Self

_FIELD_NAME = re.compile(r"[a-z][A-Za-z]{0,39}")
_MAX_SHAPE_DEPTH = 6


@dataclass(frozen=True, slots=True)
class Account:
    """The account that logged in."""

    id: int


@dataclass(frozen=True, slots=True)
class Vehicle:
    """A vehicle in the account."""

    id: int
    brand: str | None
    model: str | None
    # Not in the repr, so it can't end up in a log by accident.
    license_plate: str | None = field(default=None, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Self:
        """Create a vehicle from an entityPropertiesDTO."""
        return cls(
            id=int(data["id"]),
            brand=_text(data.get("brand")),
            model=_text(data.get("model")),
            license_plate=_text(data.get("license")),
        )

    @property
    def name(self) -> str:
        """Return brand and model, for example "Volvo XC40"."""
        words = " ".join(word for word in (self.brand, self.model) if word)
        return words or "Vehicle"


@dataclass(frozen=True, slots=True)
class AddressParts:
    """The parts of an address, without codes; None when unknown."""

    road: str | None = None
    house_number: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str | None = None
    # The name of a place; it is not part of the address.
    alias: str | None = None

    @classmethod
    def from_api(cls, location: Any) -> Self:
        """Create the parts from the location of a position message.

        Like in the web app, roads and cities can be lists such as "r:A2|e:Exit|12",
        where a letter gives the kind of each part.
        """
        if not isinstance(location, dict):
            return cls()
        road = "/".join(
            f"({part})" if part.isdecimal() else part
            for part in _parts(location.get("road"))
        )
        return cls(
            road=road or None,
            house_number=_plain(location.get("houseNumber")),
            postal_code=_plain(location.get("postalCode")),
            city=_first_part(location.get("city")),
            country=_first_part(location.get("country")),
            alias=_plain(location.get("alias")),
        )


@dataclass(frozen=True, slots=True)
class Position:
    """A position message from the websocket."""

    vehicle_id: int
    latitude: float
    longitude: float
    # Metres; 0 for a GPS position, higher for an estimate.
    accuracy: int
    speed: int | None
    engine_on: bool | None
    timestamp: datetime | None
    heading: int | None
    trip_start: datetime | None
    # Unknown during a trip.
    trip_end: datetime | None
    # Not in the repr, so they can't end up in a log by accident.
    address: str | None = field(default=None, repr=False)
    address_parts: AddressParts = field(default=AddressParts(), repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Self:
        """Create a position; the server sends degrees x 1,000,000."""
        location = data.get("location")
        engine_on = data.get("engineOn")
        return cls(
            vehicle_id=int(data["entityId"]),
            latitude=data["latitude"] / 1_000_000,
            longitude=data["longitude"] / 1_000_000,
            accuracy=_accuracy(data.get("radius")),
            speed=data.get("speed"),
            engine_on=engine_on,
            timestamp=_time(data.get("date")),
            heading=_heading(data.get("routePoints")),
            trip_start=_time(data.get("routeStartDate")),
            trip_end=None if engine_on else _time(data.get("routeEndDate")),
            address=format_address(location),
            address_parts=AddressParts.from_api(location),
        )


def format_address(location: Any) -> str | None:
    """Return "road number, postal code city, country", or None without an address.

    The order is the same for every country.
    """
    parts = AddressParts.from_api(location)
    street = (
        f"{parts.road} {parts.house_number}"
        if parts.road and parts.house_number
        else parts.road
    )
    town = " ".join(part for part in (parts.postal_code, parts.city) if part)
    return ", ".join(part for part in (street, town, parts.country) if part) or None


def shape(value: Any, depth: int = 0) -> Any:
    """Describe a response by field names and types, without any values."""
    if isinstance(value, dict):
        if depth >= _MAX_SHAPE_DEPTH:
            return "dict"
        return {
            key if _FIELD_NAME.fullmatch(str(key)) else "<masked>": shape(
                item, depth + 1
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value else []
    return type(value).__name__


def _accuracy(radius: Any) -> int:
    """Return the accuracy in metres; 0 when it is missing or invalid."""
    # Not isinstance: a bool is an int too.
    return radius if type(radius) is int and radius > 0 else 0


def _heading(points: Any) -> int | None:
    """Return the last driven direction, in degrees clockwise from north.

    Points where the vehicle stands still are skipped: their direction is 0,
    which would look like north.
    """
    if not isinstance(points, list):
        return None
    driven = [
        point
        for point in points
        if isinstance(point, dict) and point.get("date") and point.get("speed")
    ]
    if not driven:
        return None
    direction = max(driven, key=lambda point: point["date"]).get("direction")
    if not isinstance(direction, int) or not 0 <= direction <= 360:
        return None
    return direction % 360


def _time(value: Any) -> datetime | None:
    """Convert a time in seconds; 0 and None mean unknown."""
    return datetime.fromtimestamp(value, UTC) if value else None


def _first_part(value: Any) -> str | None:
    """Return the first part of a city or country, or None when it is unknown."""
    return next(iter(_parts(value)), None)


def _plain(value: Any) -> str | None:
    """Return a text without codes, or None when there is none."""
    text = _text(value)
    return None if text == "null" else text


def _parts(value: Any) -> list[str]:
    """Split a coded road, city or country, and remove the letters."""
    parts = (part.strip() for part in (_text(value) or "").split("|"))
    texts = (part[2:].strip() if part[1:2] == ":" else part for part in parts)
    return [text for text in texts if text and text != "null"]


def _text(value: Any) -> str | None:
    """Return a stripped text, or None when there is none."""
    return (str(value).strip() or None) if value is not None else None
