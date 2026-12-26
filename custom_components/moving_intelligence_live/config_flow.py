"""Config flow for the Moving Intelligence Live integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, override

import probatio

from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    Account,
    InvalidCredentialsError,
    MovingIntelligenceClient,
    MovingIntelligenceError,
    TooManyAttemptsError,
)
from .const import (
    CONF_ENABLED,
    CONF_INTERVAL,
    CONF_SHOW_ADDRESS,
    CONF_SHOW_LICENSE_PLATE,
    CONF_VEHICLE,
    CONF_VOLTAGE,
    DOMAIN,
    MAX_VOLTAGE_INTERVAL,
    MIN_VOLTAGE_INTERVAL,
)
from .coordinator import (
    MovingIntelligenceConfigEntry,
    show_address,
    show_license_plate,
    voltage_options,
)

_LOGGER = logging.getLogger(__name__)

CREDENTIALS_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        probatio.Required(probatio.Secret(CONF_PASSWORD)): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)

VEHICLE_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_SHOW_ADDRESS): BooleanSelector(),
        probatio.Required(CONF_SHOW_LICENSE_PLATE): BooleanSelector(),
        probatio.Required(CONF_ENABLED): BooleanSelector(),
        probatio.Required(CONF_INTERVAL): probatio.All(
            NumberSelector(
                NumberSelectorConfig(
                    min=MIN_VOLTAGE_INTERVAL,
                    max=MAX_VOLTAGE_INTERVAL,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="min",
                )
            ),
            probatio.Coerce(int),
        ),
    }
)


class MovingIntelligenceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add an account, or renew its credentials."""

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: MovingIntelligenceConfigEntry,
    ) -> VehicleOptionsFlow:
        """Return the options flow."""
        return VehicleOptionsFlow()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the email address and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            account = await self._async_login(user_input, errors)
            if account:
                await self.async_set_unique_id(str(account.id))
                self._abort_if_unique_id_configured()
                # HA logs the title, so it does not contain the email address.
                return self.async_create_entry(
                    title=f"Moving Intelligence ({account.id})", data=user_input
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, _without_password(user_input)
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start when the server rejects the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials of the same account."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            account = await self._async_login(user_input, errors)
            if account:
                await self.async_set_unique_id(str(account.id))
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, _without_password(user_input or entry.data)
            ),
            errors=errors,
        )

    async def _async_login(
        self, user_input: dict[str, Any], errors: dict[str, str]
    ) -> Account | None:
        """Try to log in; adds a message to errors when that fails."""
        client = MovingIntelligenceClient(
            async_get_clientsession(self.hass),
            user_input[CONF_EMAIL],
            user_input[CONF_PASSWORD],
        )
        try:
            return await client.login()
        except InvalidCredentialsError:
            errors["base"] = "invalid_auth"
        except TooManyAttemptsError:
            errors["base"] = "too_many_attempts"
        except MovingIntelligenceError as err:
            _LOGGER.debug("Login failed: %s", err)
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error during login")
            errors["base"] = "unknown"
        return None


class VehicleOptionsFlow(OptionsFlowWithReload):
    """Change the settings of one vehicle."""

    _vehicle_id: int

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a vehicle."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        vehicles = self.config_entry.runtime_data.vehicles.data.vehicles
        if not vehicles:
            return self.async_abort(reason="no_vehicles")
        if user_input is not None:
            self._vehicle_id = int(user_input[CONF_VEHICLE])
            return await self.async_step_settings()
        names = self.config_entry.runtime_data.vehicles.data.names
        options = [
            SelectOptionDict(value=str(vehicle_id), label=names[vehicle_id])
            for vehicle_id in vehicles
        ]
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_VEHICLE, default=options[0]["value"]
                    ): SelectSelector(SelectSelectorConfig(options=options))
                }
            ),
            last_step=False,
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask what to show, and when to read the voltage."""
        options = self.config_entry.options
        key = str(self._vehicle_id)
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **options,
                    CONF_SHOW_ADDRESS: {
                        **options.get(CONF_SHOW_ADDRESS, {}),
                        key: user_input[CONF_SHOW_ADDRESS],
                    },
                    CONF_SHOW_LICENSE_PLATE: {
                        **options.get(CONF_SHOW_LICENSE_PLATE, {}),
                        key: user_input[CONF_SHOW_LICENSE_PLATE],
                    },
                    CONF_VOLTAGE: {
                        **options.get(CONF_VOLTAGE, {}),
                        key: {
                            CONF_ENABLED: user_input[CONF_ENABLED],
                            CONF_INTERVAL: user_input[CONF_INTERVAL],
                        },
                    },
                }
            )
        return self.async_show_form(
            step_id="settings",
            data_schema=self.add_suggested_values_to_schema(
                VEHICLE_SCHEMA,
                {
                    CONF_SHOW_ADDRESS: show_address(
                        self.config_entry, self._vehicle_id
                    ),
                    CONF_SHOW_LICENSE_PLATE: show_license_plate(
                        self.config_entry, self._vehicle_id
                    ),
                    **voltage_options(self.config_entry, self._vehicle_id),
                },
            ),
            last_step=True,
        )


def _without_password(data: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return what may be filled in again after an error."""
    return {CONF_EMAIL: data[CONF_EMAIL]} if data else {}
