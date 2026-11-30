"""Actions (services)."""

from __future__ import annotations

from dataclasses import asdict

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import CONF_BLE_ADDRESS, DOMAIN

ATTR_ENTRY = "config_entry_id"

BASE = {vol.Required(ATTR_ENTRY): cv.string}


def _coordinator(hass: HomeAssistant, call: ServiceCall):
    entry = hass.config_entries.async_get_entry(call.data[ATTR_ENTRY])
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError("Câmera GoPro não encontrada ou não carregada.")
    return entry.runtime_data


def async_setup_services(hass: HomeAssistant) -> None:
    async def set_setting(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        sid = int(call.data["setting"])
        setting = c.data.schema.settings.get(sid)
        if setting is None:
            raise ServiceValidationError(f"Configuração {sid} não existe neste modelo.")
        try:
            oid = setting.option_id(call.data["option"])
        except KeyError as err:
            raise ServiceValidationError(str(err)) from err
        await c.async_run(lambda: c.api.set_setting(sid, oid))

    async def load_preset(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        await c.async_run(lambda: c.api.load_preset(int(call.data["preset_id"])))

    async def download(call: ServiceCall) -> ServiceResponse:
        c = _coordinator(hass, call)
        path = call.data.get("path") or c.data.last_captured
        if not path:
            raise ServiceValidationError("Nenhuma mídia para baixar.")
        target = await c.async_run(lambda: c.async_download(path, call.data.get("directory")), refresh=False)
        return {"path": path, "file": str(target)}

    async def delete(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        await c.async_run(lambda: c.api.delete_file(call.data["path"]))

    async def delete_all(call: ServiceCall) -> None:
        if call.data.get("confirm") != "APAGAR":
            raise ServiceValidationError('Para apagar todo o cartão, envie confirm: "APAGAR".')
        c = _coordinator(hass, call)
        await c.async_run(c.api.delete_all)

    async def list_media(call: ServiceCall) -> ServiceResponse:
        c = _coordinator(hass, call)
        media = await c.async_run(c.api.get_media_list, refresh=False)
        return {
            "files": [
                {"path": m.path, "size": m.size, "created": m.created.isoformat() if m.created else None,
                 "type": "video" if m.is_video else "photo" if m.is_photo else "other"}
                for m in media
            ]
        }

    async def raw_request(call: ServiceCall) -> ServiceResponse:
        c = _coordinator(hass, call)
        path = call.data["path"]
        if not path.startswith(("/gopro/", "/gp/")):
            raise ServiceValidationError("Só caminhos /gopro/... ou /gp/... são permitidos.")
        result = await c.async_run(lambda: c.api.request(path, call.data.get("params")))
        return {"response": result if isinstance(result, (dict, list)) else str(result)}

    async def wake(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_wake()

    async def provision_wifi(call: ServiceCall) -> ServiceResponse:
        from .config_flow import ble_provision

        c = _coordinator(hass, call)
        address = c.config_entry.data.get(CONF_BLE_ADDRESS)
        if not address:
            raise ServiceValidationError("Esta câmera não tem Bluetooth configurado.")
        _, creds = await ble_provision(hass, address, call.data["ssid"], call.data.get("password"), call.data.get("new_certificate", False))
        hass.config_entries.async_update_entry(
            c.config_entry,
            data={**c.config_entry.data, "host": creds.host, "username": creds.username, "password": creds.password,
                  "certificate": creds.certificate},
        )
        hass.config_entries.async_schedule_reload(c.config_entry.entry_id)
        return {"host": creds.host, "ssid": creds.ssid}

    async def state_dump(call: ServiceCall) -> ServiceResponse:
        c = _coordinator(hass, call)
        d = c.data
        names = d.schema.settings
        return {
            "info": asdict(d.info),
            "online": d.online,
            "status": {d.schema.status_fields[k].name if k in d.schema.status_fields else str(k): v for k, v in d.state.status.items()},
            "settings": {
                (names[k].name if k in names else str(k)): (names[k].option_names.get(v, v) if k in names else v)
                for k, v in d.state.settings.items()
            },
            "presets": [{"id": p.id, "group": p.group, "title": p.title} for p in d.presets],
        }

    reg = hass.services.async_register
    reg(DOMAIN, "set_setting", set_setting, vol.Schema({**BASE, vol.Required("setting"): vol.Coerce(int),
                                                       vol.Required("option"): vol.Any(int, str)}))
    reg(DOMAIN, "load_preset", load_preset, vol.Schema({**BASE, vol.Required("preset_id"): vol.Coerce(int)}))
    reg(DOMAIN, "download_media", download, vol.Schema({**BASE, vol.Optional("path"): cv.string, vol.Optional("directory"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, "delete_media", delete, vol.Schema({**BASE, vol.Required("path"): cv.string}))
    reg(DOMAIN, "delete_all_media", delete_all, vol.Schema({**BASE, vol.Required("confirm"): cv.string}))
    reg(DOMAIN, "list_media", list_media, vol.Schema(BASE), supports_response=SupportsResponse.ONLY)
    reg(DOMAIN, "request", raw_request, vol.Schema({**BASE, vol.Required("path"): cv.string, vol.Optional("params"): dict}),
        supports_response=SupportsResponse.ONLY)
    reg(DOMAIN, "wake", wake, vol.Schema(BASE))
    reg(DOMAIN, "provision_wifi", provision_wifi,
        vol.Schema({**BASE, vol.Required("ssid"): cv.string, vol.Optional("password"): cv.string,
                    vol.Optional("new_certificate", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL)
    reg(DOMAIN, "get_state", state_dump, vol.Schema(BASE), supports_response=SupportsResponse.ONLY)

