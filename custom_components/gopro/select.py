"""Selects: every camera setting (options filtered like the camera menu) + presets."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GoProConfigEntry
from .const import SETTING_NAMES
from .coordinator import GoProCoordinator
from .entity import GoProEntity, option_label

PRIMARY_SETTINGS = {2, 3, 144, 194, 121, 135, 114, 108, 182, 83, 225}
GROUP_LABELS = {1000: "Vídeo", 1001: "Foto", 1002: "Lapso"}


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[SelectEntity] = [
        SettingSelect(coordinator, sid) for sid, s in coordinator.data.schema.settings.items() if not s.is_toggle
    ]
    entities += [PresetSelect(coordinator), PresetGroupSelect(coordinator)]
    async_add_entities(entities)


def setting_name(coordinator: GoProCoordinator, setting_id: int) -> str:
    s = coordinator.data.schema.settings[setting_id]
    return SETTING_NAMES.get(setting_id) or f"{s.name} ({setting_id})"


class SettingSelect(GoProEntity, SelectEntity):
    """A camera setting with its option list."""

    def __init__(self, coordinator: GoProCoordinator, setting_id: int) -> None:
        super().__init__(coordinator, f"setting_{setting_id}")
        self._sid = setting_id
        self._attr_name = setting_name(coordinator, setting_id)
        self._attr_icon = "mdi:tune"
        if setting_id not in PRIMARY_SETTINGS:
            self._attr_entity_category = EntityCategory.CONFIG

    @property
    def _setting(self):
        return self.coordinator.data.schema.settings[self._sid]

    def _labels(self) -> dict[int, str]:
        names = self._setting.option_names
        labels: dict[int, str] = {}
        seen: set[str] = set()
        for oid, name in names.items():
            label = option_label(name)
            if label in seen:
                label = f"{label} ({oid})"
            seen.add(label)
            labels[oid] = label
        return labels

    @property
    def available(self) -> bool:
        return super().available and self._sid in self.coordinator.data.state.settings

    @property
    def options(self) -> list[str]:
        d = self.coordinator.data
        labels = self._labels()
        if d.online:
            blocked = d.blocked.get(self._sid, set())
            current = d.state.settings.get(self._sid)
            allowed = [o for o in labels if o not in blocked or o == current]
        else:
            allowed = list(labels)
        opts = [labels[o] for o in allowed if o in labels]
        cur = self.current_option
        if cur and cur not in opts:
            opts.append(cur)
        return opts or list(labels.values())

    @property
    def current_option(self) -> str | None:
        v = self.coordinator.data.state.settings.get(self._sid)
        if v is None:
            return None
        return self._labels().get(v, str(v))

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "setting_id": self._sid,
            "nome_na_camera": self._setting.name,
            "option_id": self.coordinator.data.state.settings.get(self._sid),
            "grupo": self._setting.group,
        }

    async def async_select_option(self, option: str) -> None:
        oid = next((i for i, lbl in self._labels().items() if lbl == option), None)
        if oid is None:
            raise HomeAssistantError(f"Opção inválida: {option}")
        await self.coordinator.async_run(lambda: self.coordinator.api.set_setting(self._sid, oid), refresh=False)
        self.coordinator.data.state.settings[self._sid] = oid
        d = self.coordinator.data
        d.blocked = d.schema.blocked_options(d.state.settings, d.state.status)
        self.coordinator.async_update_listeners()
        await self.coordinator.async_request_refresh()


class PresetSelect(GoProEntity, SelectEntity):
    _attr_name = "Preset"
    _attr_icon = "mdi:tune-variant"

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "preset_select")

    def _by_label(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for p in self.coordinator.data.presets:
            if not p.is_visible:
                continue
            label = f"{GROUP_LABELS.get(p.group_id, p.group)} · {p.title}"
            if label in out:
                label = f"{label} ({p.id})"
            out[label] = p.id
        return out

    @property
    def options(self) -> list[str]:
        return list(self._by_label()) or ["—"]

    @property
    def current_option(self) -> str | None:
        active = self.coordinator.data.state.status.get(97)
        for label, pid in self._by_label().items():
            if pid == active:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        pid = self._by_label().get(option)
        if pid is None:
            raise HomeAssistantError(f"Preset desconhecido: {option}")
        await self.coordinator.async_run(lambda: self.coordinator.api.load_preset(pid))


class PresetGroupSelect(GoProEntity, SelectEntity):
    _attr_name = "Grupo de presets"
    _attr_icon = "mdi:shape"
    _attr_options = list(GROUP_LABELS.values())  # noqa: RUF012

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "preset_group_select")

    @property
    def current_option(self) -> str | None:
        v = self.coordinator.data.state.status.get(96)
        return GROUP_LABELS.get(int(v)) if v is not None else None

    async def async_select_option(self, option: str) -> None:
        gid = next(k for k, v in GROUP_LABELS.items() if v == option)
        await self.coordinator.async_run(lambda: self.coordinator.api.load_preset_group(gid))
