"""The last battery result of each vehicle, kept across restarts."""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

_RESULTS: HassKey[dict[str, BatteryResults]] = HassKey(f"{DOMAIN}_battery")


class BatteryResults:
    """Whether the last reading of each vehicle of an account was low."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize without results."""
        self._hass = hass
        self._entry_id = entry_id
        self._store = Store[dict[str, bool]](hass, 1, f"{DOMAIN}.{entry_id}")
        # By vehicle id as text, the way it is stored.
        self._low: dict[str, bool] = {}

    async def async_load(self) -> None:
        """Get the results of before the restart."""
        self._low = await self._store.async_load() or {}

    def signal(self, vehicle_id: int) -> str:
        """Return the dispatcher signal for a changed result."""
        return f"{DOMAIN}_{self._entry_id}_{vehicle_id}_battery"

    def is_low(self, vehicle_id: int) -> bool | None:
        """Return the last result, or None before the first reading."""
        return self._low.get(str(vehicle_id))

    @callback
    def async_set(self, vehicle_id: int, low: bool) -> None:
        """Remember a result."""
        if self.is_low(vehicle_id) is low:
            return
        self._low[str(vehicle_id)] = low
        self._async_save()
        async_dispatcher_send(self._hass, self.signal(vehicle_id))

    @callback
    def async_keep(self, vehicle_ids: Iterable[int]) -> None:
        """Forget the vehicles that are not in this list."""
        keep = {str(vehicle_id) for vehicle_id in vehicle_ids}
        if self._low.keys() <= keep:
            return
        self._low = {key: low for key, low in self._low.items() if key in keep}
        self._async_save()

    async def async_remove(self) -> None:
        """Delete the stored results."""
        await self._store.async_remove()

    @callback
    def _async_save(self) -> None:
        """Save at once, so a crash does not lose a pause."""
        self._store.async_delay_save(lambda: self._low)


async def async_get_battery_results(
    hass: HomeAssistant, entry_id: str
) -> BatteryResults:
    """Return the results of an account.

    The same object after a reload, which can't then read the file before a
    result of just before is in it.
    """
    accounts = hass.data.setdefault(_RESULTS, {})
    if entry_id not in accounts:
        results = BatteryResults(hass, entry_id)
        await results.async_load()
        accounts[entry_id] = results
    return accounts[entry_id]


async def async_remove_battery_results(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the results of an account that is removed."""
    await (await async_get_battery_results(hass, entry_id)).async_remove()
    del hass.data[_RESULTS][entry_id]
