"""Fixtures for the Moving Intelligence Live tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.api import client, stream
from custom_components.moving_intelligence_live.const import DOMAIN
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .fake_server import ACCOUNT_ID, EMAIL, PASSWORD, FakeServer


@pytest.fixture
async def server(
    hass: HomeAssistant,
    socket_enabled: None,
    aiohttp_server: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[FakeServer]:
    """Run a fake server, and make the client use it without waiting long."""
    fake = FakeServer()
    test_server = await aiohttp_server(fake.app())
    monkeypatch.setattr(client, "BASE_URL", str(test_server.make_url("")).rstrip("/"))
    monkeypatch.setattr(stream, "MIN_BACKOFF", 0.02)
    monkeypatch.setattr(stream, "MAX_BACKOFF", 0.05)
    yield fake
    # Close the websockets first, or the server waits for them.
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a config entry that is not set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"Moving Intelligence ({ACCOUNT_ID})",
        unique_id=str(ACCOUNT_ID),
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
    )
    entry.add_to_hass(hass)
    return entry


type Until = Callable[[Callable[[], Any]], Awaitable[None]]


@pytest.fixture
def until(hass: HomeAssistant) -> Until:
    """Return a function that waits until a condition is true."""

    async def wait(condition: Callable[[], Any]) -> None:
        async with asyncio.timeout(3):
            while not condition():
                await asyncio.sleep(0.005)
        await hass.async_block_till_done()

    return wait


@pytest.fixture
async def loaded(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, until: Until
) -> MockConfigEntry:
    """Set up the config entry and wait for the first position."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: entry.runtime_data.positions.data)
    return entry
