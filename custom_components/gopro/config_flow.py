"""Config flow: zeroconf / Bluetooth discovery, BLE provisioning and manual setup."""

from __future__ import annotations

import logging
import ssl
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pygopro import (
    GOPRO_MANUFACTURER_ID,
    CameraInfo,
    CohnCredentials,
    GoProAuthError,
    GoProError,
    GoProHttp,
    build_ssl_context,
)

from .const import (
    CONF_BLE_ADDRESS,
    CONF_CERTIFICATE,
    CONF_MODEL,
    CONF_SSID,
    CONF_WIFI_PASSWORD,
    DEFAULT_DOWNLOAD_DIR,
    DEFAULT_OFFLINE_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    OPT_AUTO_DOWNLOAD,
    OPT_DOWNLOAD_DIR,
    OPT_OFFLINE_INTERVAL,
    OPT_SCAN_INTERVAL,
    OPT_WAKE_ON_COMMAND,
)

_LOGGER = logging.getLogger(__name__)
CERT_SELECTOR = selector.TextSelector(selector.TextSelectorConfig(multiline=True))
PASSWORD_SELECTOR = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))


async def validate_http(hass: HomeAssistant, host: str, username: str, password: str, certificate: str) -> CameraInfo:
    try:
        ctx = await hass.async_add_executor_job(build_ssl_context, certificate)
    except ssl.SSLError as err:
        raise GoProAuthError(f"invalid certificate: {err}") from err
    api = GoProHttp(host, username=username, password=password, ssl_context=ctx, session=async_get_clientsession(hass))
    return await api.get_info()


def gopro_ble_devices(hass: HomeAssistant) -> dict[str, str]:
    """address -> name for GoPros seen by any Bluetooth adapter/proxy."""
    out = {}
    for info in bluetooth.async_discovered_service_info(hass, connectable=True):
        if GOPRO_MANUFACTURER_ID in info.manufacturer_data or (info.name or "").startswith("GoPro"):
            out[info.address] = info.name or info.address
    return out


async def ble_provision(
    hass: HomeAssistant, address: str, ssid: str | None, wifi_password: str | None, new_cert: bool = False
) -> tuple[str, CohnCredentials]:
    """Pair over BLE, join Wi-Fi if asked, enable COHN; returns (serial, credentials)."""
    from bleak_retry_connector import establish_connection
    from pygopro import GoProBle

    device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if device is None:
        raise GoProError("ble_not_found")
    async with GoProBle(device, connect_func=establish_connection, timeout=30) as ble:
        hw = await ble.get_hardware_info()
        creds = await ble.provision_cohn(ssid or None, wifi_password if ssid else None, new_certificate=new_cert)
    return hw.serial_number, creds


class GoProConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._serial: str | None = None
        self._model: str = "GoPro"
        self._ble_address: str | None = None
        self._ble_name: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return GoProOptionsFlow()

    # -- discovery -----------------------------------------------------------------------------------

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        serial = discovery_info.name.split(".")[0]
        host = str(discovery_info.ip_address)
        for entry in self._async_current_entries(include_ignore=False):
            if entry.unique_id == serial and entry.state is ConfigEntryState.LOADED:
                entry.runtime_data.async_poke("zeroconf")
        await self.async_set_unique_id(serial)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._serial, self._host = serial, host
        props = discovery_info.properties or {}
        self._model = {"0x40": "MAX2", "0x41": "HERO13 Black", "0x3e": "HERO12 Black"}.get(str(props.get("model", "")).lower(), "GoPro")
        # match a Bluetooth advertisement "GoPro 8832" with the serial's last 4 digits
        for addr, name in gopro_ble_devices(self.hass).items():
            if name.endswith(serial[-4:]):
                self._ble_address, self._ble_name = addr, name
        self.context["title_placeholders"] = {"name": f"GoPro {self._model}"}
        return await self.async_step_discovery_confirm()

    async def async_step_bluetooth(self, discovery_info: bluetooth.BluetoothServiceInfoBleak) -> ConfigFlowResult:
        for entry in self._async_current_entries():
            if entry.data.get(CONF_BLE_ADDRESS) == discovery_info.address:
                return self.async_abort(reason="already_configured")
            if entry.unique_id and (discovery_info.name or "").endswith(entry.unique_id[-4:]):
                self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_BLE_ADDRESS: discovery_info.address})
                return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(f"ble_{discovery_info.address}")
        self._abort_if_unique_id_configured()
        self._ble_address, self._ble_name = discovery_info.address, discovery_info.name
        self.context["title_placeholders"] = {"name": discovery_info.name or "GoPro"}
        return await self.async_step_ble_setup()

    async def async_step_discovery_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="discovery_confirm",
            menu_options=["ble_credentials", "manual"],
            description_placeholders={"name": f"GoPro {self._model}", "host": self._host or ""},
        )

    # -- user ----------------------------------------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["ble_pick", "manual"])

    async def async_step_ble_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        devices = gopro_ble_devices(self.hass)
        configured = {e.data.get(CONF_BLE_ADDRESS) for e in self._async_current_entries()}
        devices = {a: n for a, n in devices.items() if a not in configured}
        if not devices:
            return self.async_abort(reason="no_ble_devices")
        if user_input is not None:
            self._ble_address = user_input[CONF_BLE_ADDRESS]
            self._ble_name = devices.get(self._ble_address)
            return await self.async_step_ble_setup()
        return self.async_show_form(
            step_id="ble_pick",
            data_schema=vol.Schema({vol.Required(CONF_BLE_ADDRESS): vol.In({a: f"{n} ({a})" for a, n in devices.items()})}),
        )

    # -- BLE provisioning ----------------------------------------------------------------------------

    async def async_step_ble_setup(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """New camera: pair, join Wi-Fi, enable COHN."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._provision(user_input.get(CONF_SSID), user_input.get(CONF_WIFI_PASSWORD), errors)
            if result:
                return result
        return self.async_show_form(
            step_id="ble_setup",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_SSID, default=(user_input or {}).get(CONF_SSID, "")): str,
                    vol.Optional(CONF_WIFI_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
            description_placeholders={"name": self._ble_name or "GoPro"},
        )

    async def async_step_ble_credentials(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Camera already on the network: just read COHN credentials over BLE."""
        errors: dict[str, str] = {}
        devices = gopro_ble_devices(self.hass)
        if user_input is not None:
            self._ble_address = user_input[CONF_BLE_ADDRESS]
            result = await self._provision(None, None, errors)
            if result:
                return result
        if not devices:
            errors["base"] = "ble_not_found"
        default = self._ble_address if self._ble_address in devices else next(iter(devices), None)
        schema = vol.Schema(
            {vol.Required(CONF_BLE_ADDRESS, default=default): vol.In({a: f"{n} ({a})" for a, n in devices.items()})}
            if devices
            else {}
        )
        return self.async_show_form(step_id="ble_credentials", data_schema=schema, errors=errors)

    async def _provision(self, ssid: str | None, wifi_password: str | None, errors: dict[str, str]) -> ConfigFlowResult | None:
        assert self._ble_address
        try:
            serial, creds = await ble_provision(self.hass, self._ble_address, ssid, wifi_password)
            info = await validate_http(self.hass, creds.host, creds.username, creds.password, creds.certificate)
        except GoProError as err:
            _LOGGER.warning("GoPro BLE provisioning failed: %s", err)
            errors["base"] = "ble_not_found" if str(err) == "ble_not_found" else "ble_failed"
            return None
        except Exception:
            _LOGGER.exception("unexpected BLE error")
            errors["base"] = "ble_failed"
            return None
        return await self._finish(serial, info, creds.host, creds.username, creds.password, creds.certificate)

    # -- manual --------------------------------------------------------------------------------------

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await validate_http(
                    self.hass, user_input[CONF_HOST], user_input[CONF_USERNAME], user_input[CONF_PASSWORD], user_input[CONF_CERTIFICATE]
                )
            except GoProAuthError:
                errors["base"] = "invalid_auth"
            except GoProError:
                errors["base"] = "cannot_connect"
            else:
                if user_input.get(CONF_BLE_ADDRESS):
                    self._ble_address = user_input[CONF_BLE_ADDRESS]
                return await self._finish(
                    info.serial_number, info, user_input[CONF_HOST], user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD], user_input[CONF_CERTIFICATE],
                )
        defaults = user_input or {}
        ble_choices = {"": "—", **{a: f"{n} ({a})" for a, n in gopro_ble_devices(self.hass).items()}}
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, self._host or "")): str,
                    vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "gopro")): str,
                    vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                    vol.Required(CONF_CERTIFICATE, default=defaults.get(CONF_CERTIFICATE, "")): CERT_SELECTOR,
                    vol.Optional(CONF_BLE_ADDRESS, default=self._ble_address or ""): vol.In(ble_choices),
                }
            ),
            errors=errors,
        )

    async def _finish(
        self, serial: str, info: CameraInfo, host: str, username: str, password: str, certificate: str
    ) -> ConfigFlowResult:
        data = {
            CONF_HOST: host,
            CONF_USERNAME: username,
            CONF_PASSWORD: password,
            CONF_CERTIFICATE: certificate,
            CONF_MODEL: info.model_name,
        }
        if self._ble_address:
            data[CONF_BLE_ADDRESS] = self._ble_address
        if self.source == "reauth":
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(entry, data_updates=data)
        if self.source == "reconfigure":
            entry = self._get_reconfigure_entry()
            return self.async_update_reload_and_abort(entry, data_updates=data)
        await self.async_set_unique_id(serial, raise_on_progress=False)
        self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(title=f"GoPro {info.model_name}", data=data)

    # -- reauth / reconfigure -----------------------------------------------------------------------

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._host = entry_data.get(CONF_HOST)
        self._ble_address = entry_data.get(CONF_BLE_ADDRESS)
        return self.async_show_menu(step_id="reauth", menu_options=["ble_credentials", "manual"])

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        self._host = entry.data.get(CONF_HOST)
        self._ble_address = entry.data.get(CONF_BLE_ADDRESS)
        return self.async_show_menu(step_id="reconfigure", menu_options=["ble_credentials", "ble_setup", "manual"])


class GoProOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(OPT_SCAN_INTERVAL, default=o.get(OPT_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)): vol.All(
                        vol.Coerce(int), vol.Range(min=2, max=300)
                    ),
                    vol.Required(OPT_OFFLINE_INTERVAL, default=o.get(OPT_OFFLINE_INTERVAL, DEFAULT_OFFLINE_INTERVAL)): vol.All(
                        vol.Coerce(int), vol.Range(min=10, max=3600)
                    ),
                    vol.Required(OPT_WAKE_ON_COMMAND, default=o.get(OPT_WAKE_ON_COMMAND, True)): bool,
                    vol.Required(OPT_AUTO_DOWNLOAD, default=o.get(OPT_AUTO_DOWNLOAD, False)): bool,
                    vol.Required(OPT_DOWNLOAD_DIR, default=o.get(OPT_DOWNLOAD_DIR, DEFAULT_DOWNLOAD_DIR)): str,
                }
            ),
        )
