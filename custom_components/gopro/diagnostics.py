"""Diagnostics download."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import HomeAssistant

from . import GoProConfigEntry
from .const import CONF_CERTIFICATE

TO_REDACT = {CONF_PASSWORD, CONF_CERTIFICATE, "password", "serial_number", "ap_mac", "mac_address", "git_sha1"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: GoProConfigEntry) -> dict[str, Any]:
    c = entry.runtime_data
    d = c.data
    return {
        "entry": async_redact_data({"data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT),
        "online": d.online,
        "controller_ok": d.controller_ok,
        "last_seen": d.last_seen.isoformat() if d.last_seen else None,
        "last_error": d.last_error,
        "info": async_redact_data(asdict(d.info), TO_REDACT),
        "cohn": async_redact_data(asdict(d.cohn), TO_REDACT) if d.cohn else None,
        "firmware_catalog": {"version": d.firmware.full_version, "date": d.firmware.release_date} if d.firmware else None,
        "state": {"status": d.state.status, "settings": d.state.settings},
        "blocked_options": {k: sorted(v) for k, v in d.schema.blocked_options(d.state.settings, d.state.status).items()},
        "presets": [asdict(p) for p in d.presets],
        "media": [{"path": m.path, "size": m.size} for m in d.media],
        "offload": d.offload,
        "schema": {"version": d.schema.version, "schema_version": d.schema.schema_version,
                   "settings": len(d.schema.settings), "filters": len(d.schema.filters),
                   "commands": d.schema.commands},
        "keep_awake": c.keep_awake,
        "preview_active": c.preview_active,
    }
