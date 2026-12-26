"""Coordinators for the Moving Intelligence Live integration."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cached_property
import logging
from typing import Any, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util.dt import utcnow

from .api import (
    ApiError,
    InvalidCredentialsError,
    MovingIntelligenceClient,
    MovingIntelligenceError,
    Position,
    PositionStream,
    TooManyAttemptsError,
    Vehicle,
)
from .api.client import LOGIN_LOCKOUT
from .api.errors import NO_PERMISSION
from .battery import BatteryResults
from .const import (
    CONF_ENABLED,
    CONF_INTERVAL,
    CONF_SHOW_ADDRESS,
    CONF_SHOW_LICENSE_PLATE,
    CONF_VOLTAGE,
    CONNECTION_GRACE_PERIOD,
    DEFAULT_VOLTAGE_INTERVAL,
    DOMAIN,
    LOW_BATTERY_VOLTAGE,
    VEHICLE_UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class RuntimeData:
    """Runtime data of a config entry."""

    client: MovingIntelligenceClient
    vehicles: VehicleCoordinator
    positions: PositionCoordinator
    battery: BatteryResults
    voltage: dict[int, VoltageCoordinator] = field(default_factory=dict)


type MovingIntelligenceConfigEntry = ConfigEntry[RuntimeData]


@dataclass(frozen=True)
class AccountData:
    """The vehicles in the account."""

    vehicles: dict[int, Vehicle]
    # Kilometres. Vehicles without permission to read the mileage are left out;
    # None means that getting it failed this time.
    mileage: dict[int, float | None]

    @cached_property
    def names(self) -> dict[int, str]:
        """Return the name of every vehicle, with its ID if another has the same."""
        counts = Counter(vehicle.name for vehicle in self.vehicles.values())
        return {
            vehicle_id: (
                f"{vehicle.name} ({vehicle_id})"
                if counts[vehicle.name] > 1
                else vehicle.name
            )
            for vehicle_id, vehicle in self.vehicles.items()
        }


def voltage_options(
    entry: MovingIntelligenceConfigEntry, vehicle_id: int
) -> dict[str, Any]:
    """Return the voltage settings of a vehicle, with defaults filled in."""
    return {
        CONF_ENABLED: False,
        CONF_INTERVAL: DEFAULT_VOLTAGE_INTERVAL,
        **entry.options.get(CONF_VOLTAGE, {}).get(str(vehicle_id), {}),
    }


def show_address(entry: MovingIntelligenceConfigEntry, vehicle_id: int) -> bool:
    """Return whether the vehicle shows its address."""
    shown: bool = entry.options.get(CONF_SHOW_ADDRESS, {}).get(str(vehicle_id), True)
    return shown


def show_license_plate(entry: MovingIntelligenceConfigEntry, vehicle_id: int) -> bool:
    """Return whether the vehicle shows its license plate."""
    shown: bool = entry.options.get(CONF_SHOW_LICENSE_PLATE, {}).get(
        str(vehicle_id), False
    )
    return shown


def _translated(err: MovingIntelligenceError) -> ConfigEntryAuthFailed | UpdateFailed:
    """Convert a client error to the exception a coordinator should raise."""
    if isinstance(err, InvalidCredentialsError):
        return ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_auth"
        )
    if isinstance(err, TooManyAttemptsError):
        return UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="too_many_attempts",
            retry_after=LOGIN_LOCKOUT.total_seconds(),
        )
    return UpdateFailed(
        translation_domain=DOMAIN,
        translation_key="update_failed",
        translation_placeholders={"error": str(err)},
    )


def _raise_if_failed(coordinator: DataUpdateCoordinator[Any]) -> None:
    """Show the user why a refresh they asked for failed."""
    if coordinator.last_update_success:
        return
    err = coordinator.last_exception
    if isinstance(err, HomeAssistantError) and err.translation_key:
        raise HomeAssistantError(
            translation_domain=err.translation_domain,
            translation_key=err.translation_key,
            translation_placeholders=err.translation_placeholders,
        ) from err
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="update_failed",
        translation_placeholders={"error": type(err).__name__},
    ) from err


class VehicleCoordinator(DataUpdateCoordinator[AccountData]):
    """Refresh the vehicle list and mileage every hour."""

    config_entry: MovingIntelligenceConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: MovingIntelligenceConfigEntry,
        client: MovingIntelligenceClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="vehicle",
            update_interval=VEHICLE_UPDATE_INTERVAL,
        )
        self.client = client
        # The vehicles in the latest successful response. The data can hold more,
        # because it keeps them after an empty list.
        self.listed: frozenset[int] = frozenset()
        # Last error code per vehicle, for diagnostics.
        self.mileage_errors: dict[int, int | None] = {}

    @override
    async def _async_update_data(self) -> AccountData:
        """Fetch the vehicles and their mileage."""
        known = self.data.vehicles if self.data else {}
        try:
            vehicles = await self.client.get_vehicles()
            listed = frozenset(vehicles)
            if not vehicles and known:
                # More likely a glitch than an account that lost every vehicle.
                _LOGGER.debug("Empty vehicle list ignored")
                vehicles = known
            _LOGGER.debug(
                "%s vehicles in the account, %s added and %s removed",
                len(vehicles),
                len(vehicles.keys() - known.keys()),
                len(known.keys() - vehicles.keys()),
            )
            mileages = await asyncio.gather(
                *(
                    self._async_get_mileage(vehicle_id, number)
                    for number, vehicle_id in enumerate(vehicles, start=1)
                )
            )
        except MovingIntelligenceError as err:
            raise _translated(err) from err
        mileage = {
            vehicle_id: mileage
            for vehicle_id, (supported, mileage) in zip(vehicles, mileages, strict=True)
            if supported
        }
        if not listed and self.data:
            # A kept vehicle may have been deleted while this refresh was busy.
            vehicles = self.data.vehicles
            mileage = {key: value for key, value in mileage.items() if key in vehicles}
        self.listed = listed
        return AccountData(vehicles=vehicles, mileage=mileage)

    @callback
    def async_forget(self, vehicle_id: int) -> None:
        """Drop a vehicle that the user deletes."""
        vehicles = dict(self.data.vehicles)
        del vehicles[vehicle_id]
        mileage = dict(self.data.mileage)
        mileage.pop(vehicle_id, None)
        # A new object, so the names are worked out again.
        self.data = AccountData(vehicles=vehicles, mileage=mileage)
        self.mileage_errors.pop(vehicle_id, None)
        self.config_entry.runtime_data.voltage.pop(vehicle_id, None)
        # So the platforms add it again when it returns.
        self.async_update_listeners()

    async def async_refresh_now(self) -> None:
        """Refresh because the user asked for it; raises when it fails."""
        _LOGGER.debug("Refreshing the vehicles on request")
        await self.async_refresh()
        _raise_if_failed(self)

    def log_name(self, vehicle_id: int) -> str:
        """Return "vehicle_1" etc., the same as in the diagnostics."""
        ids = list(self.data.vehicles)
        if vehicle_id not in ids:
            return "unknown vehicle"
        return f"vehicle_{ids.index(vehicle_id) + 1}"

    async def _async_get_mileage(
        self, vehicle_id: int, number: int
    ) -> tuple[bool, float | None]:
        """Return whether the mileage can be read, and its value."""
        try:
            mileage = await self.client.get_mileage(vehicle_id)
        except InvalidCredentialsError, TooManyAttemptsError:
            raise
        except MovingIntelligenceError as err:
            self.mileage_errors[vehicle_id] = err.code
            if isinstance(err, ApiError) and err.code == NO_PERMISSION:
                return False, None
            _LOGGER.debug("Getting mileage of vehicle_%s failed: %s", number, err)
            return True, None
        self.mileage_errors.pop(vehicle_id, None)
        return True, mileage


class PositionCoordinator(DataUpdateCoordinator[dict[int, Position]]):
    """Hold the latest positions, pushed by the websocket."""

    config_entry: MovingIntelligenceConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: MovingIntelligenceConfigEntry,
        vehicles: VehicleCoordinator,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, _LOGGER, config_entry=entry, name="position")
        self._vehicles = vehicles
        self.data = {}
        # Whether live entities are available; stays True in the grace period.
        self.live = False
        self.stream = PositionStream(
            vehicles.client, self._async_handle_position, self._async_handle_connection
        )
        self._outage_logged = False
        self._stopped = False
        self._rejected = False
        self._cancel_grace_period: CALLBACK_TYPE | None = None

    @override
    async def _async_update_data(self) -> dict[int, Position]:
        """Keep the positions; only used by the update_entity action."""
        return self.data

    @callback
    def async_start(self) -> None:
        """Connect in the background until the config entry unloads."""
        self._start_grace_period()
        self.config_entry.async_on_unload(self._async_stop)
        self.config_entry.async_create_background_task(
            self.hass, self._async_run(), f"{DOMAIN}_websocket"
        )

    @callback
    def _async_stop(self) -> None:
        """Stop the timer; the websocket closes after this and must not restart it."""
        self._stopped = True
        self._stop_grace_period()

    async def _async_run(self) -> None:
        """Run the stream, and ask for a new password when it is rejected."""
        try:
            await self.stream.run()
        except InvalidCredentialsError:
            self._rejected = True
            self.config_entry.async_start_reauth(self.hass)

    async def async_reconnect(self) -> None:
        """Replace the connection now, or stop waiting for the next attempt."""
        if self._rejected:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            )
        await self.stream.async_reconnect()

    @callback
    def _async_handle_position(self, position: Position) -> None:
        """Store a position, unless a newer one is already known."""
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug(
                "Position received for %s, age %s",
                self._vehicles.log_name(position.vehicle_id),
                utcnow() - position.timestamp if position.timestamp else "unknown",
            )
        known = self.data.get(position.vehicle_id)
        if (
            known
            and known.timestamp
            and position.timestamp
            and position.timestamp < known.timestamp
        ):
            _LOGGER.debug("Ignoring it, a newer position is known")
            return
        if known and position.heading is None:
            # A new trip has no direction until the vehicle moves.
            position = replace(position, heading=known.heading)
        self.data[position.vehicle_id] = position
        self.async_update_listeners()

    @callback
    def _async_handle_connection(self, connected: bool) -> None:
        """Handle a connection that was made or lost."""
        if not connected:
            self._start_grace_period()
            return
        self._stop_grace_period()
        if self._outage_logged:
            _LOGGER.info("Live connection restored")
            self._outage_logged = False
        self.live = True
        self.async_update_listeners()

    @callback
    def _start_grace_period(self) -> None:
        """Make live entities unavailable if the connection stays away."""
        if self._stopped or self._outage_logged or self._cancel_grace_period:
            return
        self._cancel_grace_period = async_call_later(
            self.hass,
            CONNECTION_GRACE_PERIOD,
            HassJob(self._async_connection_lost, cancel_on_shutdown=True),
        )

    @callback
    def _stop_grace_period(self) -> None:
        """Cancel the timer."""
        if self._cancel_grace_period:
            self._cancel_grace_period()
            self._cancel_grace_period = None

    @callback
    def _async_connection_lost(self, _now: datetime) -> None:
        """Mark live entities unavailable; logged once per outage."""
        self._cancel_grace_period = None
        self._outage_logged = True
        self.live = False
        _LOGGER.warning("Live connection lost, trying to reconnect")
        self.async_update_listeners()


@callback
def async_get_voltage_coordinator(
    hass: HomeAssistant, entry: MovingIntelligenceConfigEntry, vehicle_id: int
) -> VoltageCoordinator:
    """Return the coordinator that the sensor and button of a vehicle share."""
    data = entry.runtime_data
    if vehicle_id not in data.voltage:
        data.voltage[vehicle_id] = VoltageCoordinator(
            hass, entry, data.client, data.battery, vehicle_id
        )
    return data.voltage[vehicle_id]


class VoltageCoordinator(DataUpdateCoordinator[float | None]):
    """Read the battery voltage of one vehicle, on request or periodically."""

    config_entry: MovingIntelligenceConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: MovingIntelligenceConfigEntry,
        client: MovingIntelligenceClient,
        battery: BatteryResults,
        vehicle_id: int,
    ) -> None:
        """Initialize the coordinator."""
        options = voltage_options(entry, vehicle_id)
        periodic_interval = (
            timedelta(minutes=options[CONF_INTERVAL]) if options[CONF_ENABLED] else None
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="battery voltage",
            # Paused while the battery is low.
            update_interval=(None if battery.is_low(vehicle_id) else periodic_interval),
        )
        self._periodic_interval = periodic_interval
        self.client = client
        self.battery = battery
        self.vehicle_id = vehicle_id
        self.error_code: int | None = None
        # When the voltage in data was received.
        self.last_read: datetime | None = None

    @override
    async def _async_update_data(self) -> float | None:
        """Fetch the voltage; a failure only affects this sensor."""
        name = self.config_entry.runtime_data.vehicles.log_name(self.vehicle_id)
        _LOGGER.debug("Reading battery voltage of %s", name)
        try:
            voltage = await self.client.get_battery_voltage(self.vehicle_id)
        except MovingIntelligenceError as err:
            self.error_code = err.code
            _LOGGER.debug("Reading battery voltage of %s failed: %s", name, err)
            error = _translated(err)
            if isinstance(error, UpdateFailed):
                error.retry_after = None  # always wait for the next interval
            raise error from err
        self.error_code = None
        self.last_read = None if voltage is None else utcnow()
        if voltage is not None:
            low = voltage <= LOW_BATTERY_VOLTAGE
            # Set before the next reading is scheduled, which follows this one.
            self.update_interval = None if low else self._periodic_interval
            self.battery.async_set(self.vehicle_id, low)
        return voltage

    async def async_refresh_now(self) -> None:
        """Read because the user asked for it; raises when there is no value."""
        await self.async_refresh()
        _raise_if_failed(self)
        if self.data is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_voltage"
            )
