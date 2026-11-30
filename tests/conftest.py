"""Fixtures: a fake camera behind GoProHttp."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from pygopro import CameraInfo, CameraState, CohnStatus, Schema
from pygopro.models import parse_media_list, parse_presets

SCHEMA = {
    "version": 5,
    "schema_version": 6,
    "modes": [{"id": 12, "display_name": "Video"}],
    "ui_mode_groups": [{"display_name": "VIDEO", "id": 1000, "modes": [12]}],
    "settings": [
        {"id": 2, "display_name": "Resolution", "options": [{"id": 39, "display_name": "4K"}, {"id": 31, "display_name": "8K"}]},
        {"id": 3, "display_name": "Frames Per Second", "options": [{"id": 0, "display_name": "240"}, {"id": 8, "display_name": "30"}]},
        {"id": 83, "display_name": "GPS", "options": [{"id": 1, "display_name": "On"}, {"id": 0, "display_name": "Off"}]},
    ],
    "filters": [{"activated_by": [{"setting_id": 2, "ids": [31]}], "blacklist": [{"setting_id": 3, "opt_ids": [0]}]}],
    "commands": [],
    "status": {"groups": [{"group": "system", "fields": [
        {"id": 70, "name": "internal_battery_percentage"}, {"id": 10, "name": "encoding_active"},
        {"id": 54, "name": "remaining_space"}, {"id": 89, "name": "current_mode"}, {"id": 97, "name": "active_preset"}]}]},
    "display_hints": [],
    "info": {"model_number": 64, "model_name": "MAX2", "board_type": "0x05"},
}
INFO = CameraInfo(model_number=64, model_name="MAX2", firmware_version="H24.02.01.34.00", serial_number="C0000000008832")
STATE = CameraState(status={70: 45, 10: 0, 54: 63646466, 89: 12, 97: 1835008, 117: 63831015}, settings={2: 39, 3: 8, 83: 1})
MEDIA = parse_media_list({"media": [{"d": "100GOPRO", "fs": [{"n": "GS010010.360", "cre": "1796050743", "mod": "1796050743", "s": "4197657"}]}]})
PRESETS_RAW = {"presetGroupArray": [{"id": "PRESET_GROUP_ID_VIDEO", "presetArray": [
    {"id": 1835008, "mode": "FLAT_MODE_VIDEO", "titleId": "PRESET_TITLE_360_VIDEO", "isVisible": True, "settingArray": []}]}]}

ENTRY_DATA = {
    "host": "192.168.31.101",
    "username": "gopro",
    "password": "x",
    "certificate": "-----BEGIN CERTIFICATE-----\nx\n-----END CERTIFICATE-----\n",
    "model": "MAX2",
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def mock_api() -> Generator[AsyncMock]:
    with patch("custom_components.gopro.coordinator.GoProHttp", autospec=True) as cls, patch(
        "custom_components.gopro.config_flow.GoProHttp", new=cls
    ), patch("custom_components.gopro.coordinator.latest_for", AsyncMock(return_value=None)), patch(
        "custom_components.gopro.build_ssl_context", return_value=None
    ), patch("custom_components.gopro.config_flow.build_ssl_context", return_value=None):
        api = cls.return_value
        api.host = ENTRY_DATA["host"]
        api.get_info.return_value = INFO

        async def request(path, params=None, **kw):
            if path == "/gopro/camera/info":
                return {"model_number": 64, "model_name": "MAX2", "firmware_version": INFO.firmware_version,
                        "serial_number": INFO.serial_number}
            return {}

        api.request.side_effect = request
        api.get_schema.return_value = Schema.from_json(SCHEMA)
        live = {"status": dict(STATE.status), "settings": dict(STATE.settings)}

        async def get_state():
            return CameraState(dict(live["status"]), dict(live["settings"]))

        async def set_setting(sid, oid):
            live["settings"][sid] = oid

        api.get_state.side_effect = get_state
        api.set_setting.side_effect = set_setting
        api.get_presets_raw.return_value = PRESETS_RAW
        api.get_media_list.return_value = MEDIA
        api.get_last_captured.return_value = "100GOPRO/GS010010.360"
        api.get_mobile_offload_state.return_value = {"new_media": 1}
        api.get_media_info.return_value = {"dur": "6", "w": "3008", "h": "960", "hc": "2", "hi": [2213, 3431], "prjn": "0"}
        api.get_cohn_status.return_value = CohnStatus(True, "NETWORK_CONNECTED", "gopro", "x", "192.168.31.101", True, "Casa", "0457479ab60a")
        yield api


assert parse_presets(PRESETS_RAW)
