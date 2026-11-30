"""Base entity."""

from __future__ import annotations

import re

from homeassistant.helpers.device_registry import (
    CONNECTION_BLUETOOTH,
    CONNECTION_NETWORK_MAC,
    DeviceInfo,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, OPTION_WORDS
from .coordinator import GoProCoordinator

_UNITS = {
    "Seconds": "segundos",
    "Second": "segundo",
    "Minutes": "minutos",
    "Minute": "minuto",
    "Hours": "horas",
    "Hour": "hora",
    "Photos": "fotos",
}


def option_label(name: str) -> str:
    """Portuguese label for a camera option name."""
    if name in OPTION_WORDS:
        return OPTION_WORDS[name]
    m = re.match(r"^(.*?) \((\d+)\)$", name)  # disambiguated duplicates "4K (112)"
    if m and m.group(1) in OPTION_WORDS:
        return f"{OPTION_WORDS[m.group(1)]} ({m.group(2)})"
    for en, pt in _UNITS.items():
        name = re.sub(rf"\b{en}\b", pt, name)
    return name


def mac(value: str) -> str:
    v = value.replace(":", "").lower()
    return ":".join(v[i : i + 2] for i in range(0, 12, 2)) if len(v) == 12 else value


class GoProEntity(CoordinatorEntity[GoProCoordinator]):
    """Entity bound to one camera."""

    _attr_has_entity_name = True
    requires_online = True

    def __init__(self, coordinator: GoProCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial}_{key}"
        info = coordinator.data.info
        connections = set()
        if coordinator.data.cohn and coordinator.data.cohn.mac_address:
            connections.add((CONNECTION_NETWORK_MAC, mac(coordinator.data.cohn.mac_address)))
        if coordinator.ble_address and ":" in coordinator.ble_address:
            connections.add((CONNECTION_BLUETOOTH, coordinator.ble_address.upper()))
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.serial)},
            connections=connections,
            manufacturer=MANUFACTURER,
            model=info.model_name,
            model_id=str(info.model_number),
            name=f"GoPro {info.model_name}",
            serial_number=info.serial_number,
            sw_version=info.firmware_version,
            hw_version=coordinator.data.schema.info.get("board_type") or None,
        )

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        return self.coordinator.data.online or not self.requires_online
