"""Binary sensors for boolean statuses, connectivity and problems."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GoProConfigEntry
from .const import STATUS_NAMES
from .coordinator import GoProCoordinator
from .entity import GoProEntity

D = BinarySensorDeviceClass
DIAG = EntityCategory.DIAGNOSTIC

# status id -> (device class, entity category, icon, inverted)
BINARY_STATUS: dict[int, tuple[BinarySensorDeviceClass | None, EntityCategory | None, str | None]] = {
    1: (D.PLUG, DIAG, "mdi:battery"),
    3: (D.PLUG, DIAG, "mdi:battery-plus"),
    6: (D.HEAT, None, None),
    8: (D.RUNNING, None, "mdi:progress-clock"),
    9: (None, DIAG, "mdi:flash"),
    10: (D.RUNNING, None, "mdi:record-rec"),
    11: (D.LOCK, DIAG, None),
    17: (None, DIAG, "mdi:wifi"),
    27: (D.CONNECTIVITY, DIAG, "mdi:remote"),
    42: (None, DIAG, None),
    45: (D.SOUND, None, "mdi:map-marker-radius"),
    55: (None, DIAG, "mdi:cast"),
    68: (None, DIAG, "mdi:crosshairs-gps"),
    69: (None, DIAG, "mdi:access-point"),
    74: (D.PLUG, DIAG, "mdi:microphone"),
    81: (None, DIAG, "mdi:wifi"),
    82: (None, DIAG, "mdi:check-circle"),
    83: (None, DIAG, "mdi:battery-check"),
    85: (D.COLD, None, None),
    90: (None, DIAG, None),
    91: (None, DIAG, "mdi:text-box"),
    98: (None, DIAG, "mdi:pencil"),
    101: (D.RUNNING, DIAG, "mdi:timer"),
    102: (D.PLUG, DIAG, "mdi:microphone"),
    106: (D.RUNNING, DIAG, "mdi:history"),
    108: (None, DIAG, "mdi:calendar-clock"),
    109: (None, DIAG, None),
    110: (D.PLUG, DIAG, None),
    111: (D.PROBLEM, DIAG, "mdi:sd"),
    112: (D.PROBLEM, DIAG, "mdi:sd"),
    113: (D.RUNNING, DIAG, "mdi:rocket-launch"),
    115: (D.PLUG, DIAG, "mdi:usb"),
    116: (None, DIAG, "mdi:usb"),
    119: (D.PLUG, DIAG, "mdi:camera-iris"),
}


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known = set(coordinator.data.schema.status_fields) | set(STATUS_NAMES)
    entities: list[BinarySensorEntity] = [StatusBinary(coordinator, sid) for sid in BINARY_STATUS if sid in known]
    entities += [Online(coordinator), ControllerProblem(coordinator), NewMedia(coordinator)]
    async_add_entities(entities)


class StatusBinary(GoProEntity, BinarySensorEntity):
    def __init__(self, coordinator: GoProCoordinator, status_id: int) -> None:
        super().__init__(coordinator, f"status_{status_id}")
        self._sid = status_id
        dc, cat, icon = BINARY_STATUS[status_id]
        self._attr_name = STATUS_NAMES.get(status_id, f"Status {status_id}")
        self._attr_device_class = dc
        self._attr_entity_category = cat
        if icon:
            self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        v = self.coordinator.data.state.status.get(self._sid)
        if v is None:
            return None
        try:
            return int(v) not in (0, 255)
        except (TypeError, ValueError):
            return bool(v)


class Online(GoProEntity, BinarySensorEntity):
    """Whether the camera answers on the home network (off = sleeping/off)."""

    _attr_name = "Online"
    _attr_device_class = D.CONNECTIVITY
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "online")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.online


class ControllerProblem(GoProEntity, BinarySensorEntity):
    """HTTP 503 "settings controller" wedge (needs a battery pull)."""

    _attr_name = "Controle travado"
    _attr_device_class = D.PROBLEM
    _attr_entity_category = DIAG
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "controller_problem")

    @property
    def is_on(self) -> bool:
        return not self.coordinator.data.controller_ok


class NewMedia(GoProEntity, BinarySensorEntity):
    """Camera flag "new media not offloaded yet" (cleared by the clear-flag button)."""

    _attr_name = "Mídia nova"
    _attr_icon = "mdi:new-box"

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "new_media_flag")

    @property
    def is_on(self) -> bool | None:
        off = self.coordinator.data.offload
        return bool(off.get("new_media")) if off else None

    @property
    def extra_state_attributes(self) -> dict:
        return {k: v for k, v in self.coordinator.data.offload.items() if k != "new_media"}
