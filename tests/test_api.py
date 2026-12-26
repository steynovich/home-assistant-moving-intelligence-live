"""Tests for the parts of the client that Home Assistant does not reach."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any

import aiohttp
from aiohttp import web
from freezegun.api import FrozenDateTimeFactory
import pytest

from custom_components.moving_intelligence_live.api import (
    ApiConnectionError,
    ApiError,
    InvalidCredentialsError,
    MovingIntelligenceClient,
    PositionStream,
    TooManyAttemptsError,
)
from custom_components.moving_intelligence_live.api.client import _token_expiry
from custom_components.moving_intelligence_live.api.models import (
    Position,
    format_address,
    shape,
)

from .fake_server import (
    ACCOUNT_ID,
    EMAIL,
    PASSWORD,
    VOLVO,
    FakeServer,
    error,
    make_position,
)

LOGIN = "account/logindtowithlanguage"
CONTEXT = "account/get-context"


@pytest.fixture
async def client(
    server: FakeServer,
) -> AsyncGenerator[MovingIntelligenceClient]:
    """Return a client for the fake server."""
    async with aiohttp.ClientSession() as session:
        yield MovingIntelligenceClient(session, EMAIL, PASSWORD)


async def test_rejected_credentials_are_not_retried(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """Repeating a wrong password could lock the account."""
    server.password = "changed"
    for _ in range(3):
        with pytest.raises(InvalidCredentialsError):
            await client.get_vehicles()
    assert server.calls[LOGIN] == 1


async def test_lockout(
    server: FakeServer,
    client: MovingIntelligenceClient,
    freezer: FrozenDateTimeFactory,
) -> None:
    """No login is sent for 15 minutes after too many attempts."""
    server.overrides[LOGIN] = error(5003)
    for _ in range(3):
        with pytest.raises(TooManyAttemptsError):
            await client.get_vehicles()
    assert server.calls[LOGIN] == 1

    server.overrides.clear()
    freezer.tick(timedelta(minutes=16))
    assert await client.get_vehicles()


async def test_parallel_requests_share_a_login(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """Requests that all find an expired token log in only once."""
    await client.get_vehicles()
    server.tokens.clear()
    await asyncio.gather(*(client.get_vehicles() for _ in range(5)))
    assert server.calls[LOGIN] == 2


async def test_token_replaced_before_it_expires(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """A token that is about to expire is not used any more."""
    server.token_lifetime = 3600
    await client.get_vehicles()
    server.token_lifetime = 720 * 3600
    await client.get_vehicles()
    await client.get_vehicles()
    assert server.calls[LOGIN] == 2


async def test_token_of_invalid_login_is_not_kept(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """A login response without a valid account ID does not count as a login."""
    server.account_id = None
    with pytest.raises(ApiConnectionError):
        await client.get_vehicles()
    assert client.token is None

    server.account_id = ACCOUNT_ID
    assert await client.get_vehicles()
    assert server.calls[LOGIN] == 2


async def test_renewed_token_is_used(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """Any response can replace the token, without a new login."""
    server.renew_token = True
    await client.get_vehicles()
    assert await client.get_vehicles()
    assert server.calls[LOGIN] == 1


async def test_token_stays_invalid(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """There is only one new login per request."""
    server.overrides[CONTEXT] = error(5001)
    with pytest.raises(ApiError):
        await client.get_vehicles()
    assert server.calls[LOGIN] == 2


@pytest.mark.parametrize(
    "response",
    [
        web.Response(status=302),
        web.Response(status=500, body=b"<html>"),
        web.Response(status=502),
        {"rights": None},
        {"rights": [{"entityPropertiesDTO": {"brand": "Volvo"}}]},
        [],
    ],
)
async def test_unexpected_responses(
    server: FakeServer, client: MovingIntelligenceClient, response: Any
) -> None:
    """Strange responses count as an outage; redirects are not followed."""
    server.overrides[CONTEXT] = response
    with pytest.raises(ApiConnectionError):
        await client.get_vehicles()


async def test_http_401(server: FakeServer, client: MovingIntelligenceClient) -> None:
    """A plain 401 is treated as an expired token."""
    server.overrides[CONTEXT] = web.Response(status=401)
    with pytest.raises(ApiError):
        await client.get_vehicles()
    assert server.calls[LOGIN] == 2


async def test_unexpected_values(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """Strange mileage and voltage responses count as an outage."""
    server.mileage[VOLVO] = {"mileage": None}
    server.voltage[VOLVO] = {"volt": 12}
    with pytest.raises(ApiConnectionError):
        await client.get_mileage(VOLVO)
    with pytest.raises(ApiConnectionError):
        await client.get_battery_voltage(VOLVO)


async def test_no_connection(socket_enabled: None) -> None:
    """The error does not contain the address, which can include an id."""
    async with aiohttp.ClientSession() as session:
        client = MovingIntelligenceClient(
            session, EMAIL, PASSWORD, "http://127.0.0.1:1"
        )
        with pytest.raises(ApiConnectionError) as err:
            await client.get_vehicles()
    assert "127.0.0.1" not in str(err.value)


async def test_check_token(
    server: FakeServer, client: MovingIntelligenceClient
) -> None:
    """The websocket is only replaced when its token is."""
    stream = PositionStream(client, lambda _: None, lambda _: None)
    await stream.async_check_token()  # not connected: nothing to do
    task = asyncio.create_task(stream.run())
    async with asyncio.timeout(5):
        while not server.sockets:
            await asyncio.sleep(0.01)
        await stream.async_check_token()
        assert not server.sockets[0].closed
        await client.login()
        await stream.async_check_token()
        while len(server.sockets) < 2:
            await asyncio.sleep(0.01)
    assert stream.connect_count == 2
    task.cancel()


@pytest.mark.parametrize("token", ["opaque", "a.b.c", "a.e30.c", "a.W10.c"])
def test_token_without_expiry(token: str) -> None:
    """A token in another format is accepted."""
    assert _token_expiry(token) is None


def test_shape_depth() -> None:
    """Deeply nested responses are cut off."""
    value: Any = 1
    for _ in range(10):
        value = {"a": value}
    assert "dict" in str(shape(value))
    assert shape({"a": []}) == {"a": []}


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        (
            {"road": "Dorpsstraat", "houseNumber": 12, "city": "Utrecht"},
            "Dorpsstraat 12, Utrecht",
        ),
        (
            {
                "road": "Dorpsstraat",
                "city": "Utrecht",
                "country": "Nederland",
                "alias": "Office",
            },
            "Dorpsstraat, Utrecht, Nederland",
        ),
        (
            {"road": "r:A2|e:Everdingen|12", "city": "null|m:Vianen"},
            "A2/Everdingen/(12), Vianen",
        ),
        ({"road": None, "houseNumber": "12", "city": "Utrecht"}, "Utrecht"),
        ({"road": "Dorpsstraat", "city": ""}, "Dorpsstraat"),
        ({"road": "||", "city": " "}, None),
        ({}, None),
        (None, None),
        ("text", None),
    ],
)
def test_format_address(location: Any, expected: str | None) -> None:
    """Addresses are road, house number, town and country; codes are removed."""
    assert format_address(location) == expected


def test_address_not_in_repr() -> None:
    """Logging a position by accident does not reveal the address."""
    position = Position.from_api(make_position())
    assert position.address
    assert position.address not in repr(position)


def _point(date: int | None, direction: int | None, speed: int = 50) -> dict[str, Any]:
    """Return a point of a trip."""
    return {"date": date, "direction": direction, "speed": speed}


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ([_point(5, 360)], 0),
        ([_point(5, 10), _point(9, 20)], 20),
        # Standing still: the 0 is not a direction.
        ([_point(5, 176), _point(9, 0, speed=0)], 176),
        ([_point(5, 0, speed=0)], None),
        ([_point(5, 400)], None),
        ([_point(5, None)], None),
        ([_point(None, 10), "text"], None),
        ([], None),
        (None, None),
    ],
)
def test_heading(points: Any, expected: int | None) -> None:
    """The heading is that of the newest point where the vehicle was moving."""
    assert Position.from_api(make_position(routePoints=points)).heading == expected
