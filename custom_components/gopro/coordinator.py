"""Data coordinator for a GoPro camera."""

from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from pygopro import (
    CameraInfo,
    CameraState,
    CohnStatus,
    FirmwareRelease,
    GoProAuthError,
    GoProConnectionError,
    GoProControllerUnavailableError,
    GoProError,
    GoProHttp,
    MediaFile,
    Preset,
    Schema,
    latest_for,
)
from pygopro.models import parse_presets

from .const import (
    COHN_REFRESH,
    CONF_BLE_ADDRESS,
    CONF_CERTIFICATE,
    DEFAULT_DOWNLOAD_DIR,
    DEFAULT_OFFLINE_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_NEW_MEDIA,
    FIRMWARE_REFRESH,
    MEDIA_REFRESH,
    OPT_AUTO_DOWNLOAD,
    OPT_DOWNLOAD_DIR,
    OPT_OFFLINE_INTERVAL,
    OPT_SCAN_INTERVAL,
    OPT_WAKE_ON_COMMAND,
    PRESETS_REFRESH,
    SIGNAL_NEW_MEDIA,
)

_LOGGER = logging.getLogger(__name__)
T = TypeVar("T")
STORE_VERSION = 1
BLE_WAIT_SECONDS = 30
FIRMWARE_RETRY = timedelta(minutes=30)
BLE_POKE_EVERY = timedelta(seconds=60)


@dataclass
class GoProData:
    info: CameraInfo
    schema: Schema
    state: CameraState
    presets: list[Preset] = field(default_factory=list)
    media: list[MediaFile] = field(default_factory=list)
    last_captured: str | None = None
    cohn: CohnStatus | None = None
    firmware: FirmwareRelease | None = None
    online: bool = False
    controller_ok: bool = True
    last_seen: datetime | None = None
    last_error: str | None = None
    offload: dict[str, Any] = field(default_factory=dict)
    last_media_info: dict[str, Any] = field(default_factory=dict)
    blocked: dict[int, set[int]] = field(default_factory=dict)


class GoProCoordinator(DataUpdateCoordinator[GoProData]):
    """Polls the camera over COHN and keeps the last known state when it sleeps."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, ssl_context: ssl.SSLContext | None = None) -> None:
        self.scan_interval = timedelta(seconds=entry.options.get(OPT_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        self.offline_interval = timedelta(seconds=entry.options.get(OPT_OFFLINE_INTERVAL, DEFAULT_OFFLINE_INTERVAL))
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=self.scan_interval)
        self.api = GoProHttp(
            entry.data[CONF_HOST],
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
            certificate=entry.data[CONF_CERTIFICATE],
            ssl_context=ssl_context,
            session=async_get_clientsession(hass),
        )
        self._auth_failures = 0
        self._conn_failures = 0
        self.preview_explicit = False
        self.preview_since: datetime | None = None
        self.serial: str = entry.unique_id or ""
        self.keep_awake = False
        self.preview_active = False
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.{self.serial}")
        self._last: dict[str, datetime] = {}
        self._wake_lock = asyncio.Lock()
        self._issue_id = f"controller_unavailable_{self.serial}"

    # -- setup ---------------------------------------------------------------------------------------

    async def async_load(self) -> None:
        """Build initial data from the camera, or from the cache when it is asleep."""
        cached = await self._store.async_load() or {}
        if cached.get("schema") and self.hass.state is not CoreState.running:
            # During HA startup never touch the network: a sleeping camera would keep this setup pending and
            # the "bootstrap stage 2" timeout cancels it for good. Real data arrives with the first refresh.
            self.data = GoProData(
                info=CameraInfo.from_json(cached["info"]),
                schema=Schema.from_json(cached["schema"]),
                state=CameraState.from_json(cached.get("state") or {}),
                presets=parse_presets(cached.get("presets") or {}),
                online=False,
            )
            return
        try:
            # quick probe: a sleeping camera must not hold Home Assistant's startup
            info = CameraInfo.from_json(await self.api.request("/gopro/camera/info", timeout=4))
            schema = await self.api.get_schema()
            state = await self.api.get_state()
            online = True
        except GoProAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except GoProError as err:
            if not cached.get("schema"):
                raise
            _LOGGER.info("%s offline at startup (%s); using cached schema", self.serial, err)
            info = CameraInfo.from_json(cached["info"])
            schema = Schema.from_json(cached["schema"])
            state = CameraState.from_json(cached.get("state") or {})
            online = False
        presets = parse_presets(cached.get("presets") or {})
        self.data = GoProData(info=info, schema=schema, state=state, presets=presets, online=online)
        self.data.blocked = schema.blocked_options(state.settings, state.status)
        if online:
            self.data.last_seen = dt_util.utcnow()
            await self._save_cache()

    async def _save_cache(self, presets_raw: dict[str, Any] | None = None) -> None:
        d = self.data
        cache = await self._store.async_load() or {}
        cache.update(
            {
                "info": {
                    "model_number": d.info.model_number,
                    "model_name": d.info.model_name,
                    "firmware_version": d.info.firmware_version,
                    "serial_number": d.info.serial_number,
                    "ap_ssid": d.info.ap_ssid,
                    "ap_mac_addr": d.info.ap_mac,
                },
                "schema": d.schema.raw,
                "state": {"status": d.state.status, "settings": d.state.settings},
            }
        )
        if presets_raw is not None:
            cache["presets"] = presets_raw
        await self._store.async_save(cache)

    # -- polling -------------------------------------------------------------------------------------

    def _due(self, key: str, every: timedelta) -> bool:
        last = self._last.get(key)
        return last is None or dt_util.utcnow() - last >= every

    def _mark(self, key: str) -> None:
        self._last[key] = dt_util.utcnow()

    async def _async_update_data(self) -> GoProData:
        data = self.data
        was_online = data.online
        try:
            try:
                state = await self.api.get_state()
                self._set_controller_ok(True)
            except GoProControllerUnavailableError:
                state = await self.api.get_legacy_status()
                self._set_controller_ok(False)
        except GoProAuthError as err:
            self._auth_failures += 1
            if self._auth_failures >= 3:
                raise ConfigEntryAuthFailed(str(err)) from err
            data.last_error = str(err)
            return data
        except GoProConnectionError as err:
            data.last_error = str(err)
            self._conn_failures += 1
            if was_online and self._conn_failures < 2:
                # one lost poll (Wi-Fi hiccup) must not flip ~200 entities to unavailable: retry soon
                self.update_interval = timedelta(seconds=2)
                return data
            data.online = False
            self.preview_active = False
            self.update_interval = self.offline_interval
            await self._maybe_firmware(data)
            return data
        except GoProError as err:
            data.last_error = str(err)
            _LOGGER.debug("state read failed: %s", err)
            return data

        self._auth_failures = 0
        self._conn_failures = 0
        old_status = data.state.status
        data.state = state
        data.blocked = data.schema.blocked_options(state.settings, state.status)
        data.online = True
        data.last_seen = dt_util.utcnow()
        data.last_error = None
        self.update_interval = self.scan_interval

        if not was_online:
            await self._refresh_info(data)

        presets_changed = any(old_status.get(k) != state.status.get(k) for k in (96, 97, 98))
        if presets_changed or self._due("presets", PRESETS_REFRESH):
            await self._safe(self._refresh_presets(data))
        media_changed = any(old_status.get(k) != state.status.get(k) for k in (38, 39))
        if media_changed or not was_online or self._due("media", MEDIA_REFRESH):
            await self._safe(self._refresh_media(data))
        if self._due("cohn", COHN_REFRESH):
            await self._safe(self._refresh_cohn(data))
        await self._maybe_firmware(data)
        if self.keep_awake or self.preview_active:
            await self._safe(self.api.keep_alive())
        return data

    async def _safe(self, coro: Awaitable[Any]) -> None:
        try:
            await coro
        except GoProError as err:
            _LOGGER.debug("secondary refresh failed: %s", err)

    def _set_controller_ok(self, ok: bool) -> None:
        if self.data.controller_ok == ok:
            return
        self.data.controller_ok = ok
        if ok:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        else:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="controller_unavailable",
                translation_placeholders={"name": self.config_entry.title},
            )

    async def _refresh_info(self, data: GoProData) -> None:
        try:
            info = await self.api.get_info()
        except GoProError:
            return
        if info.firmware_version != data.info.firmware_version:
            try:
                data.schema = await self.api.get_schema()
            except GoProError:
                pass
        data.info = info
        await self._save_cache()

    async def _refresh_presets(self, data: GoProData) -> None:
        raw = await self.api.get_presets_raw()
        data.presets = parse_presets(raw)
        self._mark("presets")
        await self._save_cache(raw)

    async def _refresh_media(self, data: GoProData) -> None:
        data.media = await self.api.get_media_list()
        try:
            data.offload = await self.api.get_mobile_offload_state()
        except GoProError:
            data.offload = {}
        last = await self.api.get_last_captured()
        previous = data.last_captured
        data.last_captured = last
        if last and (last != previous or not data.last_media_info):
            try:
                data.last_media_info = await self.api.get_media_info(last)
            except GoProError:
                data.last_media_info = {}
        self._mark("media")
        if last and previous and last != previous or last and previous is None and "media_seen" in self._last:
            self._new_media(last)
        self._last.setdefault("media_seen", dt_util.utcnow())

    def _new_media(self, path: str) -> None:
        self.hass.bus.async_fire(EVENT_NEW_MEDIA, {"serial": self.serial, "path": path, "device_name": self.config_entry.title})
        async_dispatcher_send(self.hass, SIGNAL_NEW_MEDIA.format(self.serial), path)
        if self.config_entry.options.get(OPT_AUTO_DOWNLOAD):
            self.config_entry.async_create_background_task(self.hass, self.async_download(path), f"gopro download {path}")

    async def _refresh_cohn(self, data: GoProData) -> None:
        data.cohn = await self.api.get_cohn_status()
        self._mark("cohn")

    async def _maybe_firmware(self, data: GoProData) -> None:
        if not self._due("firmware", FIRMWARE_REFRESH):
            return
        self._mark("firmware")
        self.config_entry.async_create_background_task(self.hass, self._fetch_firmware(data), "gopro firmware catalogue")

    async def _fetch_firmware(self, data: GoProData) -> None:
        try:
            data.firmware = await latest_for(data.info.model_number, async_get_clientsession(self.hass))
        except Exception as err:  # noqa: BLE001 - internet hiccups must not kill the task silently
            _LOGGER.debug("firmware catalogue failed, retrying in 30 min: %s", err)
            self._last["firmware"] = dt_util.utcnow() - FIRMWARE_REFRESH + FIRMWARE_RETRY
            return
        self.async_update_listeners()

    @callback
    def async_poke(self, reason: str) -> None:
        """The camera announced itself (mDNS/Bluetooth): poll now instead of waiting the offline interval."""
        if self.data.online:
            return
        now = dt_util.utcnow()
        if reason == "bluetooth":
            # a sleeping camera keeps advertising (that is how it can be woken): at most one probe a minute
            last = self._last.get("poke_bluetooth")
            if last and now - last < BLE_POKE_EVERY:
                return
            self._last["poke_bluetooth"] = now
        _LOGGER.debug("%s seen via %s, refreshing now", self.serial, reason)
        self.config_entry.async_create_background_task(self.hass, self.async_request_refresh(), "gopro poke")

    # -- actions -------------------------------------------------------------------------------------

    async def async_run(self, func: Callable[[], Awaitable[T]], *, refresh: bool = True) -> T:
        """Run a camera command, waking it over BLE first if allowed and needed."""
        if not self.data.online and self.config_entry.options.get(OPT_WAKE_ON_COMMAND, True) and self.ble_address:
            await self.async_wake()
        try:
            result = await func()
        except GoProControllerUnavailableError as err:
            self._set_controller_ok(False)
            raise HomeAssistantError("A câmera está com o controle travado; retire a bateria para reiniciar.") from err
        except GoProConnectionError as err:
            raise HomeAssistantError(f"Câmera inacessível: {err}") from err
        except GoProError as err:
            raise HomeAssistantError(str(err)) from err
        if refresh:
            await self.async_request_refresh()
        return result

    @property
    def ble_address(self) -> str | None:
        return self.config_entry.data.get(CONF_BLE_ADDRESS)

    async def async_wake(self, timeout: float = 60) -> None:
        """Wake the camera over Bluetooth and wait for the HTTPS API."""
        from bleak_retry_connector import establish_connection
        from pygopro import GoProBle

        address = self.ble_address
        if not address:
            raise HomeAssistantError("Nenhum endereço Bluetooth configurado para esta câmera.")
        async with self._wake_lock:
            device = bluetooth.async_ble_device_from_address(self.hass, address, connectable=True)
            if device is None:
                # a sleeping camera advertises sparsely: wait for the next advertisement
                try:
                    await bluetooth.async_process_advertisements(
                        self.hass,
                        lambda _info: True,
                        {"address": address, "connectable": True},
                        bluetooth.BluetoothScanningMode.ACTIVE,
                        BLE_WAIT_SECONDS,
                    )
                except TimeoutError:
                    pass
                device = bluetooth.async_ble_device_from_address(self.hass, address, connectable=True)
            if device is None:
                raise HomeAssistantError(
                    "A câmera não apareceu no Bluetooth do Home Assistant em 30 s "
                    "(desligada de vez, fora de alcance ou sem proxy Bluetooth por perto)."
                )
            ble = GoProBle(device, connect_func=establish_connection)
            try:
                await ble.connect()
                await ble.keep_alive()
                loop = asyncio.get_running_loop()
                deadline = loop.time() + timeout
                while loop.time() < deadline:
                    try:
                        await self.api.get_version()
                        break
                    except GoProError:
                        await ble.keep_alive()
                        await asyncio.sleep(3)
                else:
                    raise HomeAssistantError("A câmera acordou no Bluetooth mas não voltou para o Wi-Fi a tempo.")
            except HomeAssistantError:
                raise
            except Exception as err:
                raise HomeAssistantError(
                    f"Não consegui conectar na câmera pelo Bluetooth (alcance/interferência do adaptador ou proxy): {err}"
                ) from err
            finally:
                await ble.disconnect()
        await self.async_refresh()

    async def async_download(self, path: str, directory: str | None = None) -> Path:
        base = Path(directory or self.config_entry.options.get(OPT_DOWNLOAD_DIR, DEFAULT_DOWNLOAD_DIR)) / self.serial
        target = base / path
        tmp = target.with_suffix(target.suffix + ".part")
        await self.hass.async_add_executor_job(lambda: target.parent.mkdir(parents=True, exist_ok=True))
        fh = await self.hass.async_add_executor_job(tmp.open, "wb")
        try:
            async for chunk in self.api.download(path):
                await self.hass.async_add_executor_job(fh.write, chunk)
        finally:
            await self.hass.async_add_executor_job(fh.close)
        await self.hass.async_add_executor_job(tmp.replace, target)
        _LOGGER.info("downloaded %s to %s", path, target)
        return target
