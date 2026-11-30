"""Authenticated proxy so the browser can fetch thumbnails and files from the camera."""

from __future__ import annotations

from http import HTTPStatus

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from pygopro import GoProError

from .const import DOMAIN

MIME = {"JPG": "image/jpeg", "36P": "image/jpeg", "MP4": "video/mp4", "LRV": "video/mp4", "360": "video/mp4", "GPR": "image/x-adobe-dng"}


def async_register_views(hass: HomeAssistant) -> None:
    hass.http.register_view(GoProMediaView())


def _coordinator(hass: HomeAssistant, serial: str):
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        if entry.unique_id == serial:
            return entry.runtime_data
    return None


class GoProMediaView(HomeAssistantView):
    """/api/gopro/<serial>/<kind>/<folder>/<file>; kind = thumbnail|screennail|file|lrv."""

    url = "/api/gopro/{serial}/{kind}/{path:.+}"
    name = "api:gopro:media"
    requires_auth = True

    async def get(self, request: web.Request, serial: str, kind: str, path: str) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        coordinator = _coordinator(hass, serial)
        if coordinator is None or ".." in path:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        api = coordinator.api
        try:
            if kind in ("thumbnail", "screennail"):
                body = await (api.get_thumbnail(path) if kind == "thumbnail" else api.get_screennail(path))
                return web.Response(body=body, content_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
            if kind not in ("file", "lrv"):
                return web.Response(status=HTTPStatus.NOT_FOUND)
            if kind == "lrv":
                path = path.rsplit(".", 1)[0] + ".LRV"
                path = path.replace("/GX", "/GL").replace("/GH", "/GL")  # MAX2 keeps GS for both
            ext = path.rsplit(".", 1)[-1].upper()
            resp = web.StreamResponse(headers={"Content-Type": MIME.get(ext, "application/octet-stream")})
            name = path.rsplit("/", 1)[-1]
            resp.headers["Content-Disposition"] = f'inline; filename="{name}"'
            await resp.prepare(request)
            async for chunk in api.download(path):
                await resp.write(chunk)
            await resp.write_eof()
            return resp
        except GoProError as err:
            return web.Response(status=HTTPStatus.BAD_GATEWAY, text=str(err))
