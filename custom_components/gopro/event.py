"""Event entity: new capture on the SD card."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GoProConfigEntry
from .const import SIGNAL_NEW_MEDIA
from .coordinator import GoProCoordinator
from .entity import GoProEntity


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NewCaptureEvent(entry.runtime_data)])


class NewCaptureEvent(GoProEntity, EventEntity):
    _attr_name = "Nova captura"
    _attr_icon = "mdi:camera-plus"
    _attr_event_types = ["video", "foto", "outro"]  # noqa: RUF012
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "new_capture")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_NEW_MEDIA.format(self.coordinator.serial), self._on_media)
        )

    @callback
    def _on_media(self, path: str) -> None:
        ext = path.rsplit(".", 1)[-1].upper()
        kind = "video" if ext in {"MP4", "360"} else "foto" if ext in {"JPG", "36P", "GPR"} else "outro"
        self._trigger_event(kind, {"path": path})
        self.async_write_ha_state()
