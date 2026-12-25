"""Client for the undocumented Moving Intelligence web app API.

This package has no Home Assistant imports, so it can become a library later.
"""

from .client import MovingIntelligenceClient
from .errors import (
    ApiConnectionError,
    ApiError,
    InvalidCredentialsError,
    MovingIntelligenceError,
    TooManyAttemptsError,
)
from .models import Account, Position, Vehicle
from .stream import PositionStream

__all__ = [
    "Account",
    "ApiConnectionError",
    "ApiError",
    "InvalidCredentialsError",
    "MovingIntelligenceClient",
    "MovingIntelligenceError",
    "Position",
    "PositionStream",
    "TooManyAttemptsError",
    "Vehicle",
]
