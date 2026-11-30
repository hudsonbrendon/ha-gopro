"""Buttons for one-shot camera commands."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import GoProConfigEntry
from .coordinator import GoProCoordinator
from .entity import GoProEntity


@dataclass(frozen=True, kw_only=True)
class ButtonSpec:
    key: str
    name: str
    icon: str
    press: Callable[[GoProCoordinator], Awaitable[Any]]
    category: EntityCategory | None = None
    requires_online: bool = True
    wake: bool = True


async def _sync_clock(c: GoProCoordinator) -> None:
    now = dt_util.now()
    offset = now.utcoffset()
    minutes = int(offset.total_seconds() // 60) if offset else 0
    await c.api.set_date_time(now.replace(tzinfo=None), minutes, bool(now.dst()))


BUTTONS = (
    ButtonSpec(key="shutter", name="Disparar", icon="mdi:camera-iris", press=lambda c: c.api.shutter(True)),
    ButtonSpec(key="shutter_stop", name="Parar captura", icon="mdi:stop-circle", press=lambda c: c.api.shutter(False)),
    ButtonSpec(key="hilight", name="Marcar destaque", icon="mdi:star-plus", press=lambda c: c.api.tag_moment()),
    ButtonSpec(key="sleep", name="Suspender", icon="mdi:sleep", press=lambda c: c.api.sleep(), wake=False),
    ButtonSpec(key="sync_clock", name="Sincronizar relógio", icon="mdi:clock-check", press=_sync_clock,
               category=EntityCategory.CONFIG),
    ButtonSpec(key="clear_new_media", name="Limpar aviso de mídia nova", icon="mdi:new-box",
               press=lambda c: c.api.clear_new_media_flag(), category=EntityCategory.CONFIG),
    ButtonSpec(key="protune_reset", name="Restaurar Protune", icon="mdi:restore", press=lambda c: c.api.protune_reset(),
               category=EntityCategory.CONFIG),
    ButtonSpec(key="delete_last", name="Apagar último arquivo", icon="mdi:delete-clock", press=lambda c: c.api.delete_last(),
               category=EntityCategory.CONFIG),
)


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    entities: list[ButtonEntity] = [CommandButton(c, spec) for spec in BUTTONS]
    entities += [WakeButton(c), RefreshButton(c)]
    async_add_entities(entities)


class CommandButton(GoProEntity, ButtonEntity):
    def __init__(self, coordinator: GoProCoordinator, spec: ButtonSpec) -> None:
        super().__init__(coordinator, spec.key)
        self._spec = spec
        self._attr_name = spec.name
        self._attr_icon = spec.icon
        self._attr_entity_category = spec.category
        # Commands that can wake the camera stay usable while it sleeps (BLE wake on press).
        self.requires_online = not (spec.wake and coordinator.ble_address)

    async def async_press(self) -> None:
        await self.coordinator.async_run(lambda: self._spec.press(self.coordinator))


class WakeButton(GoProEntity, ButtonEntity):
    """Wake the camera over Bluetooth (it then rejoins Wi-Fi)."""

    _attr_name = "Acordar"
    _attr_icon = "mdi:bluetooth-connect"
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "wake")

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and bool(self.coordinator.ble_address)

    async def async_press(self) -> None:
        await self.coordinator.async_wake()


class RefreshButton(GoProEntity, ButtonEntity):
    _attr_name = "Atualizar agora"
    _attr_icon = "mdi:refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "refresh")

    async def async_press(self) -> None:
        self.coordinator._last.clear()
        await self.coordinator.async_refresh()
