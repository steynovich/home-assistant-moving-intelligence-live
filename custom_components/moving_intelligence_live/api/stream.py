"""Live positions over the websocket of the Moving Intelligence web app.

The server speaks STOMP inside SockJS frames. Every SockJS frame starts with a
letter: "o" (open), "h" (heartbeat), "a" (JSON list of messages), "c" (close).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
import json
import logging
import random
import string
from typing import Any

import aiohttp

from .client import MovingIntelligenceClient
from .errors import (
    ApiConnectionError,
    InvalidCredentialsError,
    MovingIntelligenceError,
)
from .models import Position, shape

_LOGGER = logging.getLogger(__name__)

TOPICS = ("/user/topic/positionEvent", "/user/topic/positionEventAllSent")
REQUEST_POSITIONS = "/app/positionEvent"

HEARTBEAT_INTERVAL = 4.0
HANDSHAKE_TIMEOUT = 30.0
# The server sends heartbeats, so a longer silence means a dead connection.
SILENCE_TIMEOUT = 60.0
MIN_BACKOFF = 5.0
MAX_BACKOFF = 300.0
# The backoff starts over once a connection lasted this long.
STABLE_AFTER = 60.0


class PositionStream:
    """Keep a websocket open and pass on every position."""

    def __init__(
        self,
        client: MovingIntelligenceClient,
        on_position: Callable[[Position], None],
        on_connection: Callable[[bool], None],
    ) -> None:
        """Initialize the stream; run() connects."""
        self.connected = False
        self.connect_count = 0
        self.last_message: datetime | None = None
        self.message_shapes: dict[str, Any] = {}
        self._client = client
        self._on_position = on_position
        self._on_connection = on_connection
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._reconnect_now = asyncio.Event()
        self._login_count = 0
        self._token_expires: datetime | None = None

    async def run(self) -> None:
        """Receive positions until cancelled, reconnecting when needed.

        Raises InvalidCredentialsError when the login is rejected; any other
        problem is retried with increasing delays.
        """
        loop = asyncio.get_running_loop()
        backoff = MIN_BACKOFF
        while True:
            started = loop.time()
            try:
                await self._connect_and_listen()
            except InvalidCredentialsError:
                raise
            except MovingIntelligenceError as err:
                _LOGGER.debug("Live connection ended: %s", err)
            except Exception:
                # The API is undocumented: a surprise must not end live updates.
                _LOGGER.exception("Unexpected error in the live connection")
            if loop.time() - started >= STABLE_AFTER:
                backoff = MIN_BACKOFF
            delay = backoff * random.uniform(0.8, 1.2)
            if not self._reconnect_now.is_set():
                _LOGGER.debug("Reconnecting in %.0f s", delay)
            try:
                async with asyncio.timeout(delay):
                    await self._reconnect_now.wait()
                backoff = MIN_BACKOFF
            except TimeoutError:
                backoff = min(backoff * 2, MAX_BACKOFF)
            self._reconnect_now.clear()

    async def async_reconnect(self) -> None:
        """Replace the connection, or retry now when there is none."""
        _LOGGER.debug("Reconnecting on request")
        self._reconnect_now.set()
        if self._ws is not None:
            await self._ws.close()

    async def async_check_token(self) -> None:
        """Reconnect if the open connection uses a replaced or expiring token.

        The websocket accepts expired tokens but then stays silent.
        """
        if self._ws is None:
            return
        if self._login_count != self._client.login_count or self._client.expires_soon(
            self._token_expires
        ):
            _LOGGER.debug("Token was replaced, reconnecting")
            await self._ws.close()

    async def _connect_and_listen(self) -> None:
        """Open one connection and handle messages until it ends."""
        # An invalid token would go unnoticed on the websocket: check it first.
        await self._client.get_vehicles()
        token = self._client.token
        self._login_count = self._client.login_count
        self._token_expires = self._client.token_expires

        heartbeat: asyncio.Task[None] | None = None
        try:
            async with self._client.session.ws_connect(
                self._url(),
                origin=self._client.base_url,
                timeout=aiohttp.ClientWSTimeout(ws_close=5),
            ) as ws:
                self._ws = ws
                messages = self._messages(ws)
                async with asyncio.timeout(HANDSHAKE_TIMEOUT):
                    await self._handshake(ws, messages, token)
                heartbeat = asyncio.create_task(self._send_heartbeats(ws))
                # A request made while connecting is fulfilled now.
                self._reconnect_now.clear()
                self.connect_count += 1
                _LOGGER.debug("Live connection made (number %s)", self.connect_count)
                self._set_connected(True)
                async for command, headers, body in messages:
                    if command == "MESSAGE" and body:
                        self._handle_message(headers.get("destination", ""), body)
        except (aiohttp.ClientError, OSError, TimeoutError) as err:
            raise ApiConnectionError(
                f"websocket failed ({type(err).__name__})"
            ) from None
        finally:
            self._ws = None
            if heartbeat:
                heartbeat.cancel()
            self._set_connected(False)
        raise ApiConnectionError("websocket closed")

    async def _handshake(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        messages: AsyncIterator[tuple[str, dict[str, str], str]],
        token: str | None,
    ) -> None:
        """Log in to STOMP, subscribe, and ask for the current positions."""
        async for command, _, _ in messages:
            if command == "OPEN":
                beat = int(HEARTBEAT_INTERVAL * 1000)
                await _send(
                    ws,
                    "CONNECT",
                    {
                        "Authorization": token or "",
                        "accept-version": "1.2,1.1,1.0",
                        "heart-beat": f"{beat},{beat}",
                    },
                )
            elif command == "CONNECTED":
                for index, topic in enumerate(TOPICS):
                    await _send(
                        ws, "SUBSCRIBE", {"id": f"sub-{index}", "destination": topic}
                    )
                await _send(ws, "SEND", {"destination": REQUEST_POSITIONS})
                return
        raise ApiConnectionError("websocket closed during login")

    async def _messages(
        self, ws: aiohttp.ClientWebSocketResponse
    ) -> AsyncIterator[tuple[str, dict[str, str], str]]:
        """Yield STOMP messages, and OPEN when the SockJS session opens."""
        while True:
            async with asyncio.timeout(SILENCE_TIMEOUT):
                packet = await ws.receive()
            if packet.type is not aiohttp.WSMsgType.TEXT:
                return
            self.last_message = datetime.now(UTC)
            text: str = packet.data
            if text == "o":
                yield "OPEN", {}, ""
            elif text.startswith("c"):
                return
            elif text.startswith("a"):
                try:
                    frames = json.loads(text[1:])
                except ValueError:
                    raise ApiConnectionError("invalid websocket message") from None
                for frame in frames:
                    if not frame.strip("\r\n"):
                        continue  # STOMP heartbeat
                    command, headers, body = _parse(frame)
                    if command == "ERROR":
                        raise ApiConnectionError("websocket rejected by the server")
                    yield command, headers, body

    def _handle_message(self, destination: str, body: str) -> None:
        """Pass on a position; other messages are ignored."""
        try:
            data = json.loads(body)
        except ValueError:
            _LOGGER.debug("Ignoring message that is not JSON")
            return
        if not isinstance(data, dict):
            return  # positionEventAllSent: true
        kind = "position" if data.get("entityId") is not None else "other"
        self.message_shapes[kind] = shape(data)
        if data.get("error") or data.get("errorCode"):
            _LOGGER.debug("Server sent error code %s", data.get("errorCode"))
            return
        if data.get("latitude") is None or data.get("longitude") is None:
            return
        try:
            position = Position.from_api(data)
        except KeyError, OSError, OverflowError, TypeError, ValueError:
            _LOGGER.debug("Ignoring position in an unexpected format")
            return
        self._on_position(position)

    async def _send_heartbeats(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Tell the server we are still here."""
        while not ws.closed:
            await asyncio.sleep(HEARTBEAT_INTERVAL)
            try:
                await ws.send_str(json.dumps(["\n"]))
            except aiohttp.ClientError, OSError:
                return  # the receiving side notices this too

    def _set_connected(self, connected: bool) -> None:
        """Report a change of the connection status."""
        if self.connected != connected:
            self.connected = connected
            self._on_connection(connected)

    def _url(self) -> str:
        """Return a SockJS url with a random server and session id."""
        base = self._client.base_url.replace("http", "ws", 1)
        session = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
        return f"{base}/app/websocket/{random.randint(0, 999):03d}/{session}/websocket"


async def _send(
    ws: aiohttp.ClientWebSocketResponse, command: str, headers: dict[str, str]
) -> None:
    """Send a STOMP frame without a body."""
    lines = [command, *(f"{key}:{value}" for key, value in headers.items())]
    await ws.send_str(json.dumps(["\n".join(lines) + "\n\n\0"]))


def _parse(raw: str) -> tuple[str, dict[str, str], str]:
    """Split a STOMP frame into command, headers and body."""
    head, _, body = raw.replace("\r\n", "\n").lstrip("\n").partition("\n\n")
    command, *lines = head.split("\n")
    headers: dict[str, str] = {}
    for line in lines:
        key, _, value = line.partition(":")
        headers.setdefault(key, value)
    return command, headers, body.rstrip("\0\n")
