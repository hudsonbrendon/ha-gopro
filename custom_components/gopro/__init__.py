"""GoPro integration (local: Camera on the Home Network + Bluetooth)."""

from __future__ import annotations

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from pygopro import GoProError, build_ssl_context

from .const import CONF_BLE_ADDRESS, CONF_CERTIFICATE, DOMAIN, PLATFORMS
from .coordinator import GoProCoordinator
from .media_view import async_register_views
from .services import async_setup_services

type GoProConfigEntry = ConfigEntry[GoProCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    async_register_views(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry) -> bool:
    ssl_context = await hass.async_add_executor_job(build_ssl_context, entry.data[CONF_CERTIFICATE])
    coordinator = GoProCoordinator(hass, entry, ssl_context)
    try:
        await coordinator.async_load()
    except GoProError as err:
        raise ConfigEntryNotReady(f"GoPro inacessível e sem cache: {err}") from err
    entry.runtime_data = coordinator
    if coordinator.data.online:
        await coordinator.async_refresh()
    else:
        coordinator.update_interval = coordinator.offline_interval
        if hass.state is not CoreState.running:

            @callback
            def _started(_event: Event) -> None:
                # first real poll right after startup instead of waiting the offline interval
                coordinator.async_poke("startup")

            entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _started))
    if address := entry.data.get(CONF_BLE_ADDRESS):

        @callback
        def _advertisement(_info: bluetooth.BluetoothServiceInfoBleak, _change: bluetooth.BluetoothChange) -> None:
            coordinator.async_poke("bluetooth")

        entry.async_on_unload(
            bluetooth.async_register_callback(
                hass, _advertisement, {"address": address, "connectable": False}, bluetooth.BluetoothScanningMode.PASSIVE
            )
        )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: GoProConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: GoProConfigEntry) -> bool:
    if entry.runtime_data.preview_active:
        try:
            await entry.runtime_data.api.stop_preview()
        except GoProError:
            pass
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
