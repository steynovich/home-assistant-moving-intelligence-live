"""A fake Moving Intelligence server: REST plus STOMP inside SockJS."""

from __future__ import annotations

import base64
from collections import Counter
import json
import time
from typing import Any

from aiohttp import WSMsgType, web

EMAIL = "driver@example.com"
PASSWORD = "secret-password"
ACCOUNT_ID = 777
VOLVO = 1234821
UNNAMED = 1234822

# None of these may show up in Home Assistant, unless the user asks for it.
PRIVATE = {
    "license": "AB-123-C",
    "chassisNumber": "YV1PRIVATEVIN0001",
    "road": "Secretstreet",
    "city": "Hiddentown",
    "country": "Hiddenland",
    "postalCode": "9999 ZZ",
    "alias": "Secretplace",
    "iban": "NL00BANK0123456789",
    "surname": "Privateperson",
}


def error(code: int) -> dict[str, Any]:
    """Return an error like the server does: with HTTP 200."""
    return {
        "id": None,
        "error": {"errorCode": code, "origMessage": "server text"},
        "result": None,
    }


def make_token(serial: int, lifetime: float) -> str:
    """Return an unsigned JWT."""
    claims = json.dumps({"exp": int(time.time() + lifetime), "n": serial})
    return f"h.{base64.urlsafe_b64encode(claims.encode()).decode().rstrip('=')}.s"


def make_position(vehicle_id: int = VOLVO, **changes: Any) -> dict[str, Any]:
    """Return a position message."""
    return {
        "entityId": vehicle_id,
        "latitude": 52123456,
        "longitude": 4654321,
        "engineOn": True,
        "speed": 87,
        "location": {
            "road": PRIVATE["road"],
            "city": PRIVATE["city"],
            "country": PRIVATE["country"],
            "postalCode": PRIVATE["postalCode"],
            "alias": PRIVATE["alias"],
        },
        "date": 1798200000,
        "routeStartDate": 1798199000,
        "routeEndDate": 1798200000,
        "routePoints": [
            {"speed": 87, "latitude": 52123456, "direction": 270, "date": 1798200000},
            {"speed": 80, "latitude": 52123000, "direction": 90, "date": 1798199990},
        ],
        **changes,
    }


class FakeServer:
    """The state of the server; tests change it to simulate situations."""

    def __init__(self) -> None:
        """Start with two vehicles, of which one has a mileage."""
        self.password = PASSWORD
        self.account_id: Any = ACCOUNT_ID
        self.token_lifetime = 720 * 3600.0
        self.tokens: set[str] = set()
        # Whether the next response replaces the token.
        self.renew_token = False
        self.calls: Counter[str] = Counter()
        self.overrides: dict[str, Any] = {}
        self.vehicles: list[dict[str, Any]] = [
            {
                "id": VOLVO,
                "brand": "Volvo",
                "model": "XC40",
                "license": PRIVATE["license"],
                "chassisNumber": PRIVATE["chassisNumber"],
            },
            {"id": UNNAMED, "brand": None, "model": ""},
        ]
        self.mileage: dict[int, Any] = {
            VOLVO: {"mileage": 45678900, "date": 1798200000},
            UNNAMED: error(5000),
        }
        self.voltage: dict[int, Any] = {VOLVO: 12.63, UNNAMED: error(3000)}
        self.positions = [make_position()]
        self.sockets: list[web.WebSocketResponse] = []
        self.socket_mode = "normal"
        self.received: list[str] = []
        self.serial = 0

    def app(self) -> web.Application:
        """Return the web application."""
        app = web.Application()
        app.router.add_post("/rest/v1/{path:.*}", self.rest)
        app.router.add_get("/app/websocket/{server}/{session}/websocket", self.socket)
        return app

    async def rest(self, request: web.Request) -> web.Response:
        """Answer a REST request."""
        path = request.match_info["path"]
        self.calls[path] += 1
        if path in self.overrides:
            override = self.overrides[path]
            if isinstance(override, web.Response):
                return web.Response(
                    status=override.status,
                    body=override.body,
                    headers={"Location": "https://example.com/"},
                )
            return web.json_response(override)
        if path == "account/logindtowithlanguage":
            body = await request.json()
            if body["email"] != EMAIL or body["password"] != self.password:
                return web.json_response(error(5005))
            token = self.issue_token()
            return web.json_response(
                {"id": self.account_id, "surname": PRIVATE["surname"]},
                headers={"Authorization": token},
            )
        if request.headers.get("Authorization") not in self.tokens:
            return web.json_response(error(5001))
        response = self.answer(path)
        if self.renew_token:
            self.renew_token = False
            self.tokens.clear()
            response.headers["Authorization"] = self.issue_token()
        return response

    def issue_token(self) -> str:
        """Return a new token that the server accepts."""
        self.serial += 1
        token = make_token(self.serial, self.token_lifetime)
        self.tokens.add(token)
        return token

    def answer(self, path: str) -> web.Response:
        """Answer a REST request that has a valid token."""
        if path == "account/get-context":
            return web.json_response(
                {
                    "rights": [
                        {"personDTO": {"surname": PRIVATE["surname"]}},
                        *({"entityPropertiesDTO": item} for item in self.vehicles),
                    ],
                    "contractorDTO": {"iban": PRIVATE["iban"], "NL-99-XX": 1},
                }
            )
        name, vehicle_id = path.rsplit("/", 1)
        source = self.mileage if name == "route/currentmileage" else self.voltage
        return web.json_response(source[int(vehicle_id)])

    async def socket(self, request: web.Request) -> web.StreamResponse:
        """Handle a websocket connection."""
        self.calls["websocket"] += 1
        if self.socket_mode == "refuse":
            return web.Response(status=503)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if self.socket_mode == "close":
            await ws.send_str('c[3000,"Go away!"]')
            await ws.close()
            return ws
        if self.socket_mode == "garbage":
            await ws.send_str("a{not json")
            return ws
        if self.socket_mode == "surprise":
            await ws.send_str("a[1]")
            return ws
        await ws.send_str("o")
        await ws.send_str("h")
        async for message in ws:
            if message.type is not WSMsgType.TEXT:
                break
            for frame in json.loads(message.data):
                command = frame.split("\n", 1)[0]
                self.received.append(command or "HEARTBEAT")
                if command == "CONNECT":
                    if self.socket_mode == "error":
                        await self.stomp(ws, "ERROR")
                    else:
                        await self.stomp(ws, "CONNECTED")
                        await ws.send_str("a" + json.dumps(["\n"]))
                elif command == "SEND":
                    self.sockets.append(ws)
                    await self.push(*self.positions, True)
        return ws

    async def stomp(
        self, ws: web.WebSocketResponse, command: str, body: str = ""
    ) -> None:
        """Send a STOMP frame."""
        destination = "destination:/user/topic/positionEvent"
        frame = f"{command}\n{destination}\n\n{body}\0"
        await ws.send_str("a" + json.dumps([frame]))

    async def push(self, *messages: Any) -> None:
        """Send messages to the newest connection."""
        for message in messages:
            body = message if isinstance(message, str) else json.dumps(message)
            await self.stomp(self.sockets[-1], "MESSAGE", body)

    async def drop(self) -> None:
        """Close the newest connection."""
        await self.sockets[-1].close()
