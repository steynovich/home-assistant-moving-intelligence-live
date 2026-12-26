"""Tests for the config flow and options flow."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.moving_intelligence_live.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from .conftest import Until
from .fake_server import ACCOUNT_ID, EMAIL, PASSWORD, UNNAMED, VOLVO, FakeServer, error

LOGIN = "account/logindtowithlanguage"
CREDENTIALS = {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}


async def test_user_flow(hass: HomeAssistant, server: FakeServer) -> None:
    """An account can be added; the title does not contain the email address."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Moving Intelligence ({ACCOUNT_ID})"
    assert result["data"] == CREDENTIALS
    assert result["result"].unique_id == str(ACCOUNT_ID)
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (error(5005), "invalid_auth"),
        (error(5003), "too_many_attempts"),
        (error(9999), "cannot_connect"),
        ({"id": None}, "cannot_connect"),
        ({"id": 1}, "cannot_connect"),  # no token
    ],
)
async def test_user_flow_recovers(
    hass: HomeAssistant, server: FakeServer, response: Any, message: str
) -> None:
    """Every error is shown, and the flow can be finished afterwards."""
    server.overrides[LOGIN] = response
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": message}

    server.overrides.clear()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_unexpected_error(
    hass: HomeAssistant, server: FakeServer
) -> None:
    """A bug in the client does not break the form."""
    with patch(
        "custom_components.moving_intelligence_live.config_flow."
        "MovingIntelligenceClient.login",
        side_effect=RuntimeError,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
        )
    assert result["errors"] == {"base": "unknown"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_account_only_once(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """The same account can't be added twice."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """New credentials are checked and stored."""
    server.password = "new"
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: "new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_reauth_other_account(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Credentials of another account are refused."""
    server.account_id = 888
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"


async def _pick(hass: HomeAssistant, entry: MockConfigEntry, vehicle: int) -> Any:
    """Open the options and pick a vehicle."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"vehicle": str(vehicle)}
    )


async def test_options(
    hass: HomeAssistant, server: FakeServer, loaded: MockConfigEntry, until: Until
) -> None:
    """Settings are per vehicle; the address is on and the voltage off by default."""
    result = await _pick(hass, loaded, VOLVO)
    assert result["step_id"] == "settings"
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
    }
    assert suggested == {
        "show_address": True,
        "show_license_plate": False,
        "enabled": False,
        "interval": 60,
    }

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "show_address": True,
            "show_license_plate": False,
            "enabled": True,
            "interval": 1,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await until(lambda: hass.states.get("sensor.volvo_xc40_1234821_battery_voltage"))
    assert hass.states.get("sensor.vehicle_1234822_address")

    result = await _pick(hass, loaded, UNNAMED)
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "show_address": False,
            "show_license_plate": False,
            "enabled": False,
            "interval": 30,
        },
    )
    assert loaded.options == {
        "show_address": {str(VOLVO): True, str(UNNAMED): False},
        "show_license_plate": {str(VOLVO): False, str(UNNAMED): False},
        "voltage": {
            str(VOLVO): {"enabled": True, "interval": 1},
            str(UNNAMED): {"enabled": False, "interval": 30},
        },
    }
    await hass.async_block_till_done()
    assert hass.states.get("sensor.volvo_xc40_1234821_address")
    assert hass.states.get("sensor.vehicle_1234822_address") is None


@pytest.mark.parametrize("interval", [0, 1441])
async def test_options_interval_limits(
    hass: HomeAssistant, loaded: MockConfigEntry, interval: int
) -> None:
    """The interval is between 1 minute and 24 hours."""
    result = await _pick(hass, loaded, VOLVO)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "show_address": True,
                "show_license_plate": False,
                "enabled": True,
                "interval": interval,
            },
        )


async def test_options_not_loaded(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The vehicles are only known while the integration runs."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["reason"] == "not_loaded"


async def test_options_no_vehicles(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """An account without vehicles has no options."""
    server.vehicles = []
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["reason"] == "no_vehicles"
