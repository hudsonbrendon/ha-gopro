"""Setup, entities, actions and config flow."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pygopro import GoProConnectionError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gopro.const import DOMAIN

from .conftest import ENTRY_DATA


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="C0000000008832", data=ENTRY_DATA, title="GoPro MAX2")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_entities(hass: HomeAssistant, mock_api) -> None:
    await _setup(hass)
    assert hass.states.get("sensor.gopro_max2_bateria").state == "45"
    assert hass.states.get("binary_sensor.gopro_max2_gravando").state == "off"
    assert hass.states.get("binary_sensor.gopro_max2_online").state == "on"
    res = hass.states.get("select.gopro_max2_resolucao")
    assert res.state == "4K" and res.attributes["options"] == ["4K", "8K"]
    assert hass.states.get("switch.gopro_max2_gps").state == "on"
    assert hass.states.get("sensor.gopro_max2_modo_atual").state == "Video"
    assert hass.states.get("sensor.gopro_max2_preset_ativo").state == "360 Video"
    last = hass.states.get("sensor.gopro_max2_ultima_midia")
    assert last.state == "100GOPRO/GS010010.360"
    assert last.attributes["destaques"] == 2 and last.attributes["resolucao"] == "3008x960" and last.attributes["duracao_s"] == 6
    assert hass.states.get("update.gopro_max2_firmware").attributes["supported_features"] & 16
    assert hass.states.get("camera.gopro_max2") is not None


async def test_actions(hass: HomeAssistant, mock_api) -> None:
    await _setup(hass)
    await hass.services.async_call("select", "select_option", {"entity_id": "select.gopro_max2_resolucao", "option": "8K"}, blocking=True)
    mock_api.set_setting.assert_awaited_with(2, 31)
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.gopro_max2_gravar"}, blocking=True)
    mock_api.shutter.assert_awaited_with(True)
    await hass.services.async_call("button", "press", {"entity_id": "button.gopro_max2_marcar_destaque"}, blocking=True)
    mock_api.tag_moment.assert_awaited()
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.gopro_max2_gps"}, blocking=True)
    mock_api.set_setting.assert_awaited_with(83, 0)


async def test_filters_hide_blocked_options(hass: HomeAssistant, mock_api) -> None:
    await _setup(hass)
    assert hass.states.get("select.gopro_max2_quadros_por_segundo").attributes["options"] == ["240", "30"]
    await hass.services.async_call("select", "select_option", {"entity_id": "select.gopro_max2_resolucao", "option": "8K"}, blocking=True)
    assert hass.states.get("select.gopro_max2_quadros_por_segundo").attributes["options"] == ["30"]


async def test_offline_keeps_entities(hass: HomeAssistant, mock_api) -> None:
    entry = await _setup(hass)
    mock_api.get_state.side_effect = GoProConnectionError("asleep")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    # one lost poll is tolerated (no flapping)
    assert hass.states.get("binary_sensor.gopro_max2_online").state == "on"
    assert hass.states.get("sensor.gopro_max2_bateria").state == "45"
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.gopro_max2_online").state == "off"
    assert hass.states.get("sensor.gopro_max2_bateria").state == "unavailable"
    assert hass.states.get("sensor.gopro_max2_ultima_midia").state == "100GOPRO/GS010010.360"


async def test_manual_flow(hass: HomeAssistant, mock_api) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "192.168.31.101", "username": "gopro", "password": "x", "certificate": ENTRY_DATA["certificate"], "ble_address": ""},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "GoPro MAX2"
    assert result["result"].unique_id == "C0000000008832"


async def test_zeroconf_discovery(hass: HomeAssistant, mock_api) -> None:
    from ipaddress import ip_address

    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

    info = ZeroconfServiceInfo(
        ip_address=ip_address("192.168.31.101"),
        ip_addresses=[ip_address("192.168.31.101")],
        port=80,
        hostname="C3524224658832.local.",
        type="_gopro-web._tcp.local.",
        name="C3524224658832._gopro-web._tcp.local.",
        properties={"model": "0x40", "fw_version": "H24.02.01.34.00", "protocol_version": "1"},
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.MENU, result
    assert result["step_id"] == "discovery_confirm"
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flows and flows[0]["context"]["unique_id"] == "C3524224658832"


async def test_starts_from_cache_when_asleep(hass: HomeAssistant, mock_api) -> None:
    entry = await _setup(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    mock_api.request.side_effect = GoProConnectionError("asleep")
    mock_api.get_state.side_effect = GoProConnectionError("asleep")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.gopro_max2_online").state == "off"
    assert hass.states.get("select.gopro_max2_resolucao") is not None


async def test_wake_waits_for_advertisement(hass: HomeAssistant, mock_api) -> None:
    from unittest.mock import patch

    import pytest
    from homeassistant.exceptions import HomeAssistantError

    entry = MockConfigEntry(domain=DOMAIN, unique_id="C0000000008832", data={**ENTRY_DATA, "ble_address": "FE:48:E2:25:97:EB"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    with patch("custom_components.gopro.coordinator.bluetooth.async_ble_device_from_address", return_value=None), patch(
        "custom_components.gopro.coordinator.bluetooth.async_process_advertisements", side_effect=TimeoutError
    ) as waited, pytest.raises(HomeAssistantError, match="30 s"):
        await entry.runtime_data.async_wake()
    assert waited.call_args.args[2] == {"address": "FE:48:E2:25:97:EB", "connectable": True}


async def test_controller_wedge_raises_repair_and_uses_legacy(hass: HomeAssistant, mock_api) -> None:
    from homeassistant.helpers import issue_registry as ir
    from pygopro import CameraState, GoProControllerUnavailableError

    entry = await _setup(hass)
    mock_api.get_state.side_effect = GoProControllerUnavailableError("503")
    mock_api.get_legacy_status.return_value = CameraState({70: 33, 10: 0}, {2: 39, 3: 8, 83: 1})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.gopro_max2_controle_travado").state == "on"
    assert hass.states.get("sensor.gopro_max2_bateria").state == "33"  # read through /gp/gpControl/status
    assert ir.async_get(hass).async_get_issue(DOMAIN, "controller_unavailable_C0000000008832") is not None
    mock_api.get_state.side_effect = None
    mock_api.get_state.return_value = CameraState({70: 34}, {2: 39})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "controller_unavailable_C0000000008832") is None


async def test_announcement_pokes_refresh(hass: HomeAssistant, mock_api) -> None:
    from unittest.mock import AsyncMock

    entry = await _setup(hass)
    c = entry.runtime_data
    c.data.online = False
    c.async_request_refresh = AsyncMock()
    c.async_poke("zeroconf")
    await hass.async_block_till_done()
    c.async_request_refresh.assert_awaited()
    c.async_request_refresh.reset_mock()
    c.async_poke("bluetooth")
    c.async_poke("bluetooth")  # rate limited
    await hass.async_block_till_done()
    assert c.async_request_refresh.await_count == 1
    c.async_request_refresh.reset_mock()
    c.data.online = True
    c.async_poke("zeroconf")
    await hass.async_block_till_done()
    c.async_request_refresh.assert_not_awaited()


async def test_record_switch_stays_usable_while_asleep(hass: HomeAssistant, mock_api) -> None:
    from unittest.mock import AsyncMock

    entry = MockConfigEntry(domain=DOMAIN, unique_id="C0000000008832", data={**ENTRY_DATA, "ble_address": "FE:48:E2:25:97:EB"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c = entry.runtime_data
    mock_api.get_state.side_effect = GoProConnectionError("asleep")
    await c.async_refresh()
    await c.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.gopro_max2_online").state == "off"
    assert hass.states.get("switch.gopro_max2_gravar").state == "off"  # available, not "unavailable"
    c.async_wake = AsyncMock()
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.gopro_max2_gravar"}, blocking=True)
    c.async_wake.assert_awaited()
    mock_api.shutter.assert_awaited_with(True)
