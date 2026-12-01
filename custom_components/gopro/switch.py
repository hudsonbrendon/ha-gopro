"""Switches: on/off settings, recording, keep awake, locate, turbo transfer, preview."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import GoProConfigEntry
from .coordinator import GoProCoordinator
from .entity import GoProEntity
from .select import setting_name

PRIMARY_TOGGLES = {83, 86, 221}


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    api = c.api
    entities: list[SwitchEntity] = [ToggleSetting(c, sid) for sid, s in c.data.schema.settings.items() if s.is_toggle]
    entities += [
        StatusSwitch(c, "record", "Gravar", "mdi:record-rec", 10, lambda on: api.shutter(on), wake=True),
        StatusSwitch(c, "locate", "Localizar câmera", "mdi:map-marker-radius", 45, lambda on: api.locate(on), wake=True),
        StatusSwitch(c, "turbo", "Transferência turbo", "mdi:rocket-launch", 113, lambda on: api.set_turbo_transfer(on),
                     category=EntityCategory.CONFIG),
        KeepAwake(c),
        Preview(c),
    ]
    async_add_entities(entities)


class ToggleSetting(GoProEntity, SwitchEntity):
    def __init__(self, coordinator: GoProCoordinator, setting_id: int) -> None:
        super().__init__(coordinator, f"setting_{setting_id}")
        self._sid = setting_id
        self._attr_name = setting_name(coordinator, setting_id)
        s = coordinator.data.schema.settings[setting_id]
        self._on = next(o.id for o in s.options if o.name.lower() == "on")
        self._off = next(o.id for o in s.options if o.name.lower() == "off")
        if setting_id not in PRIMARY_TOGGLES:
            self._attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        return super().available and self._sid in self.coordinator.data.state.settings

    @property
    def is_on(self) -> bool | None:
        v = self.coordinator.data.state.settings.get(self._sid)
        return None if v is None else v == self._on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"setting_id": self._sid}

    async def _set(self, on: bool) -> None:
        value = self._on if on else self._off
        await self.coordinator.async_run(lambda: self.coordinator.api.set_setting(self._sid, value), refresh=False)
        self.coordinator.data.state.settings[self._sid] = value
        d = self.coordinator.data
        d.blocked = d.schema.blocked_options(d.state.settings, d.state.status)
        self.coordinator.async_update_listeners()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class StatusSwitch(GoProEntity, SwitchEntity):
    """Switch whose state is a camera status and whose action is a command."""

    def __init__(
        self,
        coordinator: GoProCoordinator,
        key: str,
        name: str,
        icon: str,
        status_id: int,
        action: Callable[[bool], Awaitable[Any]],
        category: EntityCategory | None = None,
        wake: bool = False,
    ) -> None:
        super().__init__(coordinator, key)
        # with Bluetooth configured, turning it on while the camera sleeps wakes it first
        self.requires_online = not (wake and coordinator.ble_address)
        self._attr_name = name
        self._attr_icon = icon
        self._sid = status_id
        self._action = action
        self._attr_entity_category = category

    @property
    def is_on(self) -> bool | None:
        if not self.coordinator.data.online:
            return False
        v = self.coordinator.data.state.status.get(self._sid)
        return None if v is None else bool(int(v))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_run(lambda: self._action(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_run(lambda: self._action(False))


class KeepAwake(GoProEntity, SwitchEntity, RestoreEntity):
    """Send keep-alive on every poll so the camera does not auto power off."""

    _attr_name = "Manter acordada"
    _attr_icon = "mdi:coffee"
    _attr_entity_category = EntityCategory.CONFIG
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "keep_awake")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.coordinator.keep_awake = last.state == "on"

    @property
    def is_on(self) -> bool:
        return self.coordinator.keep_awake

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.keep_awake = True
        self.async_write_ha_state()
        if self.coordinator.data.online:
            await self.coordinator.async_run(self.coordinator.api.keep_alive, refresh=False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.keep_awake = False
        self.async_write_ha_state()


class Preview(GoProEntity, SwitchEntity):
    """Live preview: the camera streams MPEG-TS over UDP 8554 to Home Assistant."""

    _attr_name = "Pré-visualização"
    _attr_icon = "mdi:video-wireless"

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "preview")

    @property
    def is_on(self) -> bool:
        return self.coordinator.preview_active

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_run(self.coordinator.api.start_preview, refresh=False)
        self.coordinator.preview_active = True
        self.coordinator.preview_explicit = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.preview_active = False
        self.coordinator.preview_explicit = False
        self.async_write_ha_state()
        await self.coordinator.async_run(self.coordinator.api.stop_preview, refresh=False)
