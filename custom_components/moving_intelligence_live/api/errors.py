"""Errors raised by the Moving Intelligence client.

Messages never contain server texts or vehicle ids, so they are safe to log.
"""

from __future__ import annotations

NO_PERMISSION = 5000
NOT_LOGGED_IN = 5001
EXCESSIVE_LOGIN_ATTEMPTS = 5003
LOGIN_UNKNOWN = 5005


class MovingIntelligenceError(Exception):
    """Base class for all errors of this client."""

    code: int | None = None


class ApiConnectionError(MovingIntelligenceError):
    """The server could not be reached, or did not respond as expected."""


class ApiError(MovingIntelligenceError):
    """The server answered with an error code."""

    def __init__(self, code: int | None) -> None:
        """Store the error code."""
        super().__init__(f"server error {code}")
        self.code = code


class InvalidCredentialsError(MovingIntelligenceError):
    """The email address or password is wrong."""

    code = LOGIN_UNKNOWN

    def __init__(self) -> None:
        """Set the message."""
        super().__init__("email address or password rejected")


class TooManyAttemptsError(MovingIntelligenceError):
    """The server refuses logins because there were too many attempts."""

    code = EXCESSIVE_LOGIN_ATTEMPTS

    def __init__(self) -> None:
        """Set the message."""
        super().__init__("too many login attempts")
