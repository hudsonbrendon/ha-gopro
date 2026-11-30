"""Sensors: every camera status (curated ones typed) plus derived values."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfInformation,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pygopro.const import (
    CAMERA_CONTROL,
    ORIENTATION,
    OTA_STATUS,
    PAIR_STATE,
    SCAN_STATE,
    SD_STATUS,
    WIRELESS_BAND,
)

from . import GoProConfigEntry
from .binary_sensor import BINARY_STATUS
from .const import STATUS_NAMES
from .coordinator import GoProCoordinator, GoProData
from .entity import GoProEntity

BATTERY_BARS = {0: "vazia", 1: "baixa", 2: "media", 3: "cheia", 4: "carregando"}
PRESET_GROUPS = {1000: "video", 1001: "foto", 1002: "lapso"}


@dataclass(frozen=True, kw_only=True)
class StatusSpec:
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    category: EntityCategory | None = None
    icon: str | None = None
    options: dict[int, str] | None = None
    suggested_unit: str | None = None
    precision: int | None = None


CURATED: dict[int, StatusSpec] = {
    70: StatusSpec(unit=PERCENTAGE, device_class=SensorDeviceClass.BATTERY, state_class=SensorStateClass.MEASUREMENT),
    2: StatusSpec(options=BATTERY_BARS, icon="mdi:battery-charging-medium", category=EntityCategory.DIAGNOSTIC),
    54: StatusSpec(
        unit=UnitOfInformation.KILOBYTES, device_class=SensorDeviceClass.DATA_SIZE, state_class=SensorStateClass.MEASUREMENT,
        suggested_unit=UnitOfInformation.GIGABYTES, precision=1, icon="mdi:micro-sd",
    ),
    117: StatusSpec(
        unit=UnitOfInformation.KILOBYTES, device_class=SensorDeviceClass.DATA_SIZE, suggested_unit=UnitOfInformation.GIGABYTES,
        precision=1, icon="mdi:micro-sd", category=EntityCategory.DIAGNOSTIC,
    ),
    34: StatusSpec(state_class=SensorStateClass.MEASUREMENT, icon="mdi:camera-burst", unit="fotos"),
    35: StatusSpec(
        unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION, state_class=SensorStateClass.MEASUREMENT,
        suggested_unit=UnitOfTime.MINUTES, precision=0, icon="mdi:timer-sand",
    ),
    38: StatusSpec(state_class=SensorStateClass.MEASUREMENT, icon="mdi:image-multiple", unit="fotos"),
    39: StatusSpec(state_class=SensorStateClass.MEASUREMENT, icon="mdi:filmstrip-box-multiple", unit="vídeos"),
    58: StatusSpec(state_class=SensorStateClass.MEASUREMENT, icon="mdi:star-outline"),
    13: StatusSpec(unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION, icon="mdi:record-rec"),
    14: StatusSpec(unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION, category=EntityCategory.DIAGNOSTIC),
    56: StatusSpec(icon="mdi:wifi", category=EntityCategory.DIAGNOSTIC, state_class=SensorStateClass.MEASUREMENT),
    33: StatusSpec(options=SD_STATUS, icon="mdi:sd"),
    86: StatusSpec(options=ORIENTATION, icon="mdi:phone-rotate-landscape", category=EntityCategory.DIAGNOSTIC),
    41: StatusSpec(options=OTA_STATUS, icon="mdi:update", category=EntityCategory.DIAGNOSTIC),
    76: StatusSpec(options=WIRELESS_BAND, icon="mdi:wifi-settings", category=EntityCategory.DIAGNOSTIC),
    114: StatusSpec(options=CAMERA_CONTROL, icon="mdi:remote", category=EntityCategory.DIAGNOSTIC),
    19: StatusSpec(options=PAIR_STATE, icon="mdi:bluetooth-connect", category=EntityCategory.DIAGNOSTIC),
    22: StatusSpec(options=SCAN_STATE, icon="mdi:wifi-refresh", category=EntityCategory.DIAGNOSTIC),
    96: StatusSpec(options=PRESET_GROUPS, icon="mdi:shape"),
    29: StatusSpec(icon="mdi:wifi", category=EntityCategory.DIAGNOSTIC),
    30: StatusSpec(icon="mdi:access-point", category=EntityCategory.DIAGNOSTIC),
    122: StatusSpec(icon="mdi:rename", category=EntityCategory.DIAGNOSTIC),
    31: StatusSpec(icon="mdi:cellphone-link", category=EntityCategory.DIAGNOSTIC),
    49: StatusSpec(unit=UnitOfTime.SECONDS, icon="mdi:timer-outline", category=EntityCategory.DIAGNOSTIC),
    118: StatusSpec(icon="mdi:camera-timer", category=EntityCategory.DIAGNOSTIC),
    59: StatusSpec(unit=UnitOfTime.MILLISECONDS, category=EntityCategory.DIAGNOSTIC, icon="mdi:star"),
}
SPECIAL = {89, 97, 93, 94, 95, 107}  # handled by dedicated sensors below


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    schema = coordinator.data.schema
    entities: list[SensorEntity] = []
    ids = sorted(set(schema.status_fields) | set(STATUS_NAMES))
    for sid in ids:
        if sid in BINARY_STATUS or sid in SPECIAL:
            continue
        entities.append(StatusSensor(coordinator, sid))
    entities += [
        ModeSensor(coordinator),
        PresetSensor(coordinator, 97, "Preset ativo", "active_preset"),
        PresetSensor(coordinator, 93, "Preset de vídeo", "video_preset"),
        PresetSensor(coordinator, 94, "Preset de foto", "photo_preset"),
        PresetSensor(coordinator, 95, "Preset de lapso", "timelapse_preset"),
        DerivedSensor(coordinator, "last_media", "Última mídia", lambda d: d.last_captured, icon="mdi:file-video",
                      attrs=_last_media_attrs, requires_online=False),
        DerivedSensor(coordinator, "media_count", "Arquivos no cartão", lambda d: len(d.media) if d.media else None,
                      icon="mdi:folder-multiple-image", state_class=SensorStateClass.MEASUREMENT, requires_online=False,
                      attrs=lambda d: {"arquivos": [m.path for m in d.media[-50:]]}),
        DerivedSensor(coordinator, "media_size", "Ocupado pelas mídias", lambda d: sum(m.size for m in d.media) if d.media else None,
                      unit=UnitOfInformation.BYTES, device_class=SensorDeviceClass.DATA_SIZE,
                      suggested_unit=UnitOfInformation.GIGABYTES, precision=2, requires_online=False),
        DerivedSensor(coordinator, "sd_used", "Uso do cartão", _sd_used, unit=PERCENTAGE, icon="mdi:chart-donut",
                      state_class=SensorStateClass.MEASUREMENT, precision=1),
        DerivedSensor(coordinator, "last_seen", "Visto pela última vez", lambda d: d.last_seen,
                      device_class=SensorDeviceClass.TIMESTAMP, category=EntityCategory.DIAGNOSTIC, requires_online=False),
        DerivedSensor(coordinator, "cohn_state", "Rede doméstica (COHN)", lambda d: d.cohn.state.lower() if d.cohn else None,
                      icon="mdi:home-network", category=EntityCategory.DIAGNOSTIC, requires_online=False,
                      attrs=lambda d: {"ssid": d.cohn.ssid, "ip": d.cohn.ip_address, "mac": d.cohn.mac_address} if d.cohn else {}),
        DerivedSensor(coordinator, "ip", "Endereço IP", lambda d: coordinator.api.host, icon="mdi:ip-network",
                      category=EntityCategory.DIAGNOSTIC, requires_online=False),
        DerivedSensor(coordinator, "last_error", "Último erro", lambda d: (d.last_error or "")[:250] or None,
                      icon="mdi:alert-circle-outline", category=EntityCategory.DIAGNOSTIC, requires_online=False),
    ]
    async_add_entities(entities)


def _last_media_attrs(d: GoProData) -> dict[str, Any]:
    if not d.last_captured:
        return {}
    out: dict[str, Any] = {}
    for m in reversed(d.media):
        if m.path == d.last_captured:
            out = {"tamanho": m.size, "criado": m.created.isoformat() if m.created else None, "tipo": "video" if m.is_video else "foto"}
            break
    i = d.last_media_info or {}
    if i:
        if i.get("dur") not in (None, ""):
            out["duracao_s"] = int(i["dur"])
        if i.get("w") and i.get("h"):
            out["resolucao"] = f"{i['w']}x{i['h']}"
        if "hc" in i:
            out["destaques"] = int(i["hc"])
            out["destaques_ms"] = i.get("hi") or []
        for src, dst in (("fps", "fps"), ("prjn", "projecao"), ("ao", "audio"), ("cre", "criado_epoch"), ("gumi", "gumi")):
            if i.get(src) not in (None, ""):
                out[dst] = i[src]
    return out


def _sd_used(d: GoProData) -> float | None:
    total, free = d.state.status.get(117), d.state.status.get(54)
    try:
        total, free = int(total), int(free)
    except (TypeError, ValueError):
        return None
    return round(100 * (total - free) / total, 1) if total > 0 else None


class StatusSensor(GoProEntity, SensorEntity):
    """One status field of the camera."""

    def __init__(self, coordinator: GoProCoordinator, status_id: int) -> None:
        super().__init__(coordinator, f"status_{status_id}")
        self._sid = status_id
        field = coordinator.data.schema.status_fields.get(status_id)
        self._attr_name = STATUS_NAMES.get(status_id) or (field.name.replace("_", " ").capitalize() if field else f"Status {status_id}")
        spec = CURATED.get(status_id)
        self._map = spec.options if spec else None
        if spec:
            self._attr_native_unit_of_measurement = spec.unit
            self._attr_device_class = spec.device_class
            self._attr_state_class = spec.state_class
            self._attr_entity_category = spec.category
            if spec.icon:
                self._attr_icon = spec.icon
            if spec.suggested_unit:
                self._attr_suggested_unit_of_measurement = spec.suggested_unit
            if spec.precision is not None:
                self._attr_suggested_display_precision = spec.precision
            if self._map:
                self._attr_device_class = SensorDeviceClass.ENUM
                self._attr_options = sorted(set(self._map.values()) | {"desconhecido"})
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_extra_state_attributes = {"status_id": status_id, "nome_na_camera": field.name if field else None}

    @property
    def native_value(self) -> Any:
        v = self.coordinator.data.state.status.get(self._sid)
        if v is None:
            return None
        if self._map is not None:
            try:
                return self._map.get(int(v), "desconhecido")
            except (TypeError, ValueError):
                return "desconhecido"
        if isinstance(v, str):
            return v[:255] or None
        return v


class ModeSensor(GoProEntity, SensorEntity):
    _attr_icon = "mdi:camera-switch"
    _attr_name = "Modo atual"

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "status_89")

    @property
    def native_value(self) -> str | None:
        v = self.coordinator.data.state.status.get(89)
        return self.coordinator.data.schema.modes.get(int(v), str(v)) if v is not None else None


class PresetSensor(GoProEntity, SensorEntity):
    _attr_icon = "mdi:tune-variant"

    def __init__(self, coordinator: GoProCoordinator, status_id: int, name: str, key: str) -> None:
        super().__init__(coordinator, key)
        self._sid = status_id
        self._attr_name = name
        if status_id != 97:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        v = self.coordinator.data.state.status.get(self._sid)
        if v is None:
            return None
        for p in self.coordinator.data.presets:
            if p.id == int(v):
                return p.title
        return str(v)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"preset_id": self.coordinator.data.state.status.get(self._sid)}


class DerivedSensor(GoProEntity, SensorEntity):
    def __init__(
        self,
        coordinator: GoProCoordinator,
        key: str,
        name: str,
        value: Callable[[GoProData], Any],
        *,
        unit: str | None = None,
        device_class: SensorDeviceClass | None = None,
        state_class: SensorStateClass | None = None,
        category: EntityCategory | None = None,
        icon: str | None = None,
        suggested_unit: str | None = None,
        precision: int | None = None,
        requires_online: bool = True,
        attrs: Callable[[GoProData], dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(coordinator, key)
        self._attr_name = name
        self._value = value
        self._attrs = attrs
        self.requires_online = requires_online
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_entity_category = category
        if icon:
            self._attr_icon = icon
        if suggested_unit:
            self._attr_suggested_unit_of_measurement = suggested_unit
        if precision is not None:
            self._attr_suggested_display_precision = precision

    @property
    def native_value(self) -> Any:
        return self._value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attrs(self.coordinator.data) if self._attrs else None
