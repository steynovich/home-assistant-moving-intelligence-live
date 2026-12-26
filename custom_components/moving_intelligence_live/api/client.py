"""REST client for the Moving Intelligence web app API."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime, timedelta
import json
import logging
import time
from typing import Any

import aiohttp

from .errors import (
    EXCESSIVE_LOGIN_ATTEMPTS,
    LOGIN_UNKNOWN,
    NOT_LOGGED_IN,
    ApiConnectionError,
    ApiError,
    InvalidCredentialsError,
    TooManyAttemptsError,
)
from .models import Account, Vehicle, shape

_LOGGER = logging.getLogger(__name__)

BASE_URL = "https://app.movingintelligence.com"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
# The web app also waits 15 minutes after "too many attempts".
LOGIN_LOCKOUT = timedelta(minutes=15)
# Log in again this long before the token expires. This has to be longer than
# the interval between REST calls, so the token is never used after it expired.
TOKEN_MARGIN = timedelta(hours=2)


class MovingIntelligenceClient:
    """Read vehicles, mileage and battery voltage.

    Logs in when needed. Rejected credentials are never tried a second time,
    and after "too many attempts" no login is sent until the lockout is over.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        base_url: str | None = None,
    ) -> None:
        """Initialize the client; nothing is sent yet."""
        self.session = session
        self.base_url = base_url or BASE_URL
        self.token: str | None = None
        self.token_expires: datetime | None = None
        # Increases with every login, so users of the token notice a new one.
        self.login_count = 0
        # Field names and types of the latest responses, for diagnostics.
        self.response_shapes: dict[str, Any] = {}
        self._email = email
        self._password = password
        self._login_lock = asyncio.Lock()
        self._rejected = False
        self._locked_until: datetime | None = None

    async def login(self) -> Account:
        """Log in and return the account."""
        if self._rejected:
            raise InvalidCredentialsError
        if self._locked_until and datetime.now(UTC) < self._locked_until:
            raise TooManyAttemptsError
        # An old token must not be sent with the login, or be used if it fails.
        self.token = self.token_expires = None
        try:
            data, token = await self._send(
                "account/logindtowithlanguage",
                "login",
                {
                    "email": self._email,
                    "password": self._password,
                    "languageCode": "en",
                    "rememberMe": True,
                },
            )
        except ApiError as err:
            if err.code == LOGIN_UNKNOWN:
                self._rejected = True
                raise InvalidCredentialsError from None
            if err.code == EXCESSIVE_LOGIN_ATTEMPTS:
                self._locked_until = datetime.now(UTC) + LOGIN_LOCKOUT
                raise TooManyAttemptsError from None
            raise
        try:
            account = Account(id=int(data["id"]))
        except KeyError, TypeError, ValueError:
            raise ApiConnectionError("unexpected login response") from None
        if not token:
            raise ApiConnectionError("no token in login response")
        self._store_token(token)
        self.login_count += 1
        _LOGGER.debug("Logged in, token expires at %s", self.token_expires)
        return account

    async def get_vehicles(self) -> dict[int, Vehicle]:
        """Return the vehicles in the account by id."""
        data = await self._authenticated_post("account/get-context", "context")
        try:
            entities = [right.get("entityPropertiesDTO") for right in data["rights"]]
            vehicles = [Vehicle.from_api(entity) for entity in entities if entity]
        except AttributeError, KeyError, TypeError, ValueError:
            raise ApiConnectionError("unexpected vehicle response") from None
        return {vehicle.id: vehicle for vehicle in vehicles}

    async def get_mileage(self, vehicle_id: int) -> float | None:
        """Return the mileage in kilometres, or None when it is unknown."""
        data = await self._authenticated_post(
            f"route/currentmileage/{vehicle_id}", "mileage"
        )
        if data is None:
            return None
        try:
            return float(data["mileage"]) / 1000  # the server sends metres
        except KeyError, TypeError, ValueError:
            raise ApiConnectionError("unexpected mileage response") from None

    async def get_battery_voltage(self, vehicle_id: int) -> float | None:
        """Return the battery voltage; this may wake up the tracker."""
        data = await self._authenticated_post(
            f"entity/getbatteryvoltage/{vehicle_id}", "battery_voltage"
        )
        if data is None:
            return None
        try:
            return float(data)
        except TypeError, ValueError:
            raise ApiConnectionError("unexpected voltage response") from None

    def expires_soon(self, expires: datetime | None) -> bool:
        """Return whether a token with this expiry time needs replacing."""
        return expires is not None and expires - datetime.now(UTC) < TOKEN_MARGIN

    async def _authenticated_post(self, path: str, name: str) -> Any:
        """Send a request, logging in first or once more when needed."""
        if self.token is None or self.expires_soon(self.token_expires):
            await self._login_once(self.login_count)
        login_count = self.login_count
        try:
            return await self._post(path, name)
        except ApiError as err:
            if err.code != NOT_LOGGED_IN:
                raise
        _LOGGER.debug("Token rejected, logging in again")
        await self._login_once(login_count)
        return await self._post(path, name)

    async def _login_once(self, login_count: int) -> None:
        """Log in, unless a request running in parallel already did."""
        async with self._login_lock:
            if self.login_count == login_count:
                await self.login()

    async def _post(self, path: str, name: str) -> Any:
        """Send one request, keep a renewed token and return the decoded body."""
        data, token = await self._send(path, name)
        if token:
            # Like the web app: any response can contain a renewed token.
            self._store_token(token)
        return data

    def _store_token(self, token: str) -> None:
        """Use this token from now on."""
        self.token = token
        self.token_expires = _token_expiry(token)

    async def _send(
        self, path: str, name: str, body: Any = None
    ) -> tuple[Any, str | None]:
        """Send one request and return the decoded body and the token, if any.

        The name is used in logs, because the path can contain a vehicle id.
        """
        started = time.monotonic()
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = self.token
        try:
            async with self.session.post(
                f"{self.base_url}/rest/v1/{path}",
                data=json.dumps(body) if body is not None else b"",
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                # The token must not reach another server.
                allow_redirects=False,
            ) as response:
                status = response.status
                raw = await response.read()
                token = response.headers.get("Authorization")
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug(
                "Request %s failed after %.2f s: %s",
                name,
                time.monotonic() - started,
                type(err).__name__,
            )
            # The original message can contain the URL, and so a vehicle id.
            raise ApiConnectionError(f"no connection ({type(err).__name__})") from None
        _LOGGER.debug(
            "Request %s: HTTP %s in %.2f s", name, status, time.monotonic() - started
        )
        try:
            data = json.loads(raw) if raw.strip() else None
        except ValueError:
            raise ApiConnectionError(f"no JSON in response (HTTP {status})") from None

        self.response_shapes[name] = shape(data)
        # Errors usually arrive with HTTP 200, so always look at the body.
        error = data.get("error") if isinstance(data, dict) else None
        if error or status != 200:
            details = error if isinstance(error, dict) else data
            code = details.get("errorCode") if isinstance(details, dict) else None
            if code is None and status == 401:
                code = NOT_LOGGED_IN
            _LOGGER.debug("Request %s returned error code %s", name, code)
            if code is None:
                raise ApiConnectionError(f"unexpected response (HTTP {status})")
            raise ApiError(code)
        return data, token


def _token_expiry(token: str) -> datetime | None:
    """Return when a JWT expires, or None when that is unknown."""
    try:
        payload = token.rsplit(maxsplit=1)[-1].split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        )
        return datetime.fromtimestamp(claims["exp"], UTC)
    except IndexError, KeyError, OSError, OverflowError, TypeError, ValueError:
        return None
