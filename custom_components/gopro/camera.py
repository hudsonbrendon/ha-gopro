"""Camera: last capture snapshot + live preview stream (UDP MPEG-TS)."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util
from pygopro import GoProError

from . import GoProConfigEntry
from .const import PREVIEW_PORT
from .coordinator import GoProCoordinator
from .entity import GoProEntity

_LOGGER = logging.getLogger(__name__)
PREVIEW_IDLE = timedelta(seconds=90)


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([GoProCamera(entry.runtime_data)])


class GoProCamera(GoProEntity, Camera):
    """Shows the last photo/video thumbnail; streams the live preview on demand."""

    _attr_name = None
    _attr_supported_features = CameraEntityFeature.STREAM
    _attr_brand = "GoPro"
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        GoProEntity.__init__(self, coordinator, "camera")
        Camera.__init__(self)
        self._attr_model = coordinator.data.info.model_name
        self._cached: tuple[str, bytes] | None = None

    @property
    def is_recording(self) -> bool:
        return bool(self.coordinator.data.state.status.get(10))

    @property
    def is_streaming(self) -> bool:
        return self.coordinator.preview_active

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        path = self.coordinator.data.last_captured
        if not path:
            return None
        if self._cached and self._cached[0] == path:
            return self._cached[1]
        if not self.coordinator.data.online:
            return self._cached[1] if self._cached else None
        try:
            img = await self.coordinator.api.get_screennail(path)
        except GoProError:
            try:
                img = await self.coordinator.api.get_thumbnail(path)
            except GoProError as err:
                _LOGGER.debug("thumbnail of %s failed: %s", path, err)
                return self._cached[1] if self._cached else None
        self._cached = (path, img)
        return img

    async def stream_source(self) -> str | None:
        """Ask the camera to stream to us, then let ffmpeg listen on UDP."""
        if not self.coordinator.data.online:
            return None
        try:
            await self.coordinator.api.start_preview()
        except GoProError as err:
            _LOGGER.warning("could not start preview: %s", err)
            return None
        self.coordinator.preview_active = True
        self.coordinator.preview_since = dt_util.utcnow()
        return f"udp://0.0.0.0:{PREVIEW_PORT}?overrun_nonfatal=1&fifo_size=50000000"

    def _handle_coordinator_update(self) -> None:
        """Stop a preview nobody is watching (it keeps the camera awake and drains the battery)."""
        c = self.coordinator
        if c.preview_active and not c.preview_explicit and c.preview_since:
            idle = dt_util.utcnow() - c.preview_since > PREVIEW_IDLE
            watching = bool(self.stream and self.stream.outputs())
            if idle and not watching:
                c.preview_active = False
                c.preview_since = None
                self.hass.async_create_task(self._stop_preview())
        super()._handle_coordinator_update()

    async def _stop_preview(self) -> None:
        try:
            await self.coordinator.api.stop_preview()
        except GoProError as err:
            _LOGGER.debug("stop preview: %s", err)

    async def async_turn_on(self) -> None:
        await self.coordinator.async_run(self.coordinator.api.start_preview, refresh=False)
        self.coordinator.preview_active = True
        self.coordinator.preview_explicit = True
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        self.coordinator.preview_active = False
        self.coordinator.preview_explicit = False
        await self.coordinator.async_run(self.coordinator.api.stop_preview, refresh=False)
        self.async_write_ha_state()
