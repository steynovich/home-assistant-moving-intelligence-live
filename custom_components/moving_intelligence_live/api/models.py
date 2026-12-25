"""Data returned by the Moving Intelligence client.

Only the fields the integration needs are kept: licence plate, chassis number
and street address are dropped here on purpose.
"""

from __future__ import annotations

from dataclasses import dataclass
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

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Self:
        """Create a vehicle from an entityPropertiesDTO."""
        return cls(
            id=int(data["id"]),
            brand=_text(data.get("brand")),
            model=_text(data.get("model")),
        )

    @property
    def name(self) -> str:
        """Return brand, model and id, for example "Volvo XC40 (1234821)"."""
        words = " ".join(word for word in (self.brand, self.model) if word)
        return f"{words or 'Vehicle'} ({self.id})"


@dataclass(frozen=True, slots=True)
class Position:
    """A position message from the websocket."""

    vehicle_id: int
    latitude: float
    longitude: float
    speed: int | None
    engine_on: bool | None
    timestamp: datetime | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Self:
        """Create a position; the server sends degrees x 1,000,000."""
        date = data.get("date")
        return cls(
            vehicle_id=int(data["entityId"]),
            latitude=data["latitude"] / 1_000_000,
            longitude=data["longitude"] / 1_000_000,
            speed=data.get("speed"),
            engine_on=data.get("engineOn"),
            timestamp=datetime.fromtimestamp(date, UTC) if date else None,
        )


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


def _text(value: Any) -> str | None:
    """Return a stripped text, or None when there is none."""
    return (str(value).strip() or None) if value is not None else None
