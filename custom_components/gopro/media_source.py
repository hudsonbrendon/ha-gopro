"""Media browser: files on the camera's SD card."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.components.http.auth import async_sign_path
from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
from .media_view import MIME

SIGN_TTL = timedelta(hours=6)


async def async_get_media_source(hass: HomeAssistant) -> GoProMediaSource:
    return GoProMediaSource(hass)


def _sign(hass: HomeAssistant, path: str) -> str:
    return async_sign_path(hass, path, SIGN_TTL)


class GoProMediaSource(MediaSource):
    name = "GoPro"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _coordinators(self):
        return {e.unique_id: e.runtime_data for e in self.hass.config_entries.async_loaded_entries(DOMAIN)}

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        serial, _, path = item.identifier.partition("/")
        if serial not in self._coordinators() or not path:
            raise Unresolvable("arquivo desconhecido")
        ext = path.rsplit(".", 1)[-1].upper()
        if ext == "360":
            # dual-fisheye HEVC; browsers play the low resolution proxy (LRV, H.264 MP4)
            return PlayMedia(_sign(self.hass, f"/api/gopro/{serial}/lrv/{path}"), "video/mp4")
        if ext in ("36P", "GPR"):
            return PlayMedia(_sign(self.hass, f"/api/gopro/{serial}/screennail/{path}"), "image/jpeg")
        return PlayMedia(_sign(self.hass, f"/api/gopro/{serial}/file/{path}"), MIME.get(ext, "application/octet-stream"))

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        coordinators = self._coordinators()
        if not item.identifier:
            return BrowseMediaSource(
                domain=DOMAIN,
                identifier="",
                media_class=MediaClass.DIRECTORY,
                media_content_type=MediaType.VIDEO,
                title="GoPro",
                can_play=False,
                can_expand=True,
                children_media_class=MediaClass.DIRECTORY,
                children=[
                    BrowseMediaSource(
                        domain=DOMAIN,
                        identifier=serial,
                        media_class=MediaClass.DIRECTORY,
                        media_content_type=MediaType.VIDEO,
                        title=c.config_entry.title,
                        can_play=False,
                        can_expand=True,
                    )
                    for serial, c in coordinators.items()
                ],
            )
        serial = item.identifier.split("/", 1)[0]
        c = coordinators.get(serial)
        if c is None:
            raise BrowseError("câmera não encontrada")
        if c.data.online:
            try:
                c.data.media = await c.api.get_media_list()
            except Exception:  # noqa: BLE001 - keep cached list
                _LOGGER.debug("media list refresh failed, using cache")
        children = []
        for m in reversed(c.data.media):
            if m.extension == "LRV" or m.extension == "THM":
                continue
            video = m.is_video
            children.append(
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{serial}/{m.path}",
                    media_class=MediaClass.VIDEO if video else MediaClass.IMAGE,
                    media_content_type=MediaType.VIDEO if video else MediaType.IMAGE,
                    title=f"{m.name} · {m.created:%d/%m/%Y %H:%M}" if m.created else m.name,
                    can_play=True,
                    can_expand=False,
                    thumbnail=_sign(self.hass, f"/api/gopro/{serial}/thumbnail/{m.path}"),
                )
            )
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=serial,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.VIDEO,
            title=c.config_entry.title,
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.VIDEO,
        )
