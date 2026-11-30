"""Firmware: installed vs. latest in GoPro's public catalogue (install stays on the camera/Quik)."""

from __future__ import annotations

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pygopro.firmware import html_to_text

from . import GoProConfigEntry
from .coordinator import GoProCoordinator
from .entity import GoProEntity


async def async_setup_entry(hass: HomeAssistant, entry: GoProConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([FirmwareUpdate(entry.runtime_data)])


class FirmwareUpdate(GoProEntity, UpdateEntity):
    _attr_name = "Firmware"
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = UpdateEntityFeature.RELEASE_NOTES
    requires_online = False

    def __init__(self, coordinator: GoProCoordinator) -> None:
        super().__init__(coordinator, "firmware")

    @property
    def installed_version(self) -> str | None:
        return self.coordinator.data.info.firmware_version or None

    @property
    def latest_version(self) -> str | None:
        fw = self.coordinator.data.firmware
        return fw.full_version if fw else self.installed_version

    @property
    def release_url(self) -> str | None:
        return "https://community.gopro.com/s/article/Software-Update-Release-Information"

    @property
    def release_summary(self) -> str | None:
        fw = self.coordinator.data.firmware
        return f"Lançado em {fw.release_date[6:8]}/{fw.release_date[4:6]}/{fw.release_date[:4]}" if fw and len(fw.release_date) == 8 else None

    async def async_release_notes(self) -> str | None:
        fw = self.coordinator.data.firmware
        return html_to_text(fw.release_html)[:5000] if fw and fw.release_html else None
