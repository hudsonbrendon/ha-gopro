<p align="center">
  <img src="custom_components/gopro/brand/logo@2x.png" alt="GoPro" height="128">
</p>

# GoPro for Home Assistant

[![Tests](https://github.com/hudsonbrendon/ha-gopro/actions/workflows/tests.yml/badge.svg)](https://github.com/hudsonbrendon/ha-gopro/actions/workflows/tests.yml)
[![Hassfest](https://github.com/hudsonbrendon/ha-gopro/actions/workflows/hassfest.yml/badge.svg)](https://github.com/hudsonbrendon/ha-gopro/actions/workflows/hassfest.yml)
[![HACS](https://github.com/hudsonbrendon/ha-gopro/actions/workflows/validate.yml/badge.svg)](https://github.com/hudsonbrendon/ha-gopro/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/hudsonbrendon/ha-gopro?sort=semver)](https://github.com/hudsonbrendon/ha-gopro/releases)
[![Downloads](https://img.shields.io/github/downloads/hudsonbrendon/ha-gopro/total)](https://github.com/hudsonbrendon/ha-gopro/releases)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.11.0%2B-18BCF2?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![License](https://img.shields.io/github/license/hudsonbrendon/ha-gopro)](LICENSE)

Local control of GoPro cameras (built and validated on a **MAX2**; HERO12/HERO13 share the same protocol)
over **Wi-Fi (Camera on the Home Network)** and **Bluetooth**. No cloud, no USB cable, no Quik app.
The communication layer is the [`python-gopro`](https://github.com/hudsonbrendon/python-gopro) library,
written from reverse engineering the camera firmware.

## What you get

- **Auto discovery** twice: over the network (`_gopro-web._tcp`) when the camera is already on your Wi-Fi,
  and over **Bluetooth** for a new camera. The Bluetooth setup pairs, puts the camera on your Wi-Fi,
  enables HTTPS access and stores the credentials. Nothing to type.
- **Every setting** of the camera, read from the camera itself (92 on the MAX2): selects, and switches for
  on/off ones. Options the camera would refuse in the current mode are hidden, exactly like its own menu.
- **Every status** (76 on the MAX2): battery, SD card free space/capacity/usage, photos and video time
  remaining, number of photos/videos/HiLights, recording time, current mode, active preset, orientation,
  Wi-Fi signal/band, GPS, overheating, cold alert, busy, USB, Media Mod, pairing/scan/provisioning state...
- **Controls**: record (switch), shutter/stop, **HiLight**, **locate** (beeps and blinks), presets and preset
  groups, keep awake, live **preview**, turbo transfer, **sleep**, **wake over Bluetooth**, clock sync,
  Protune reset, clear new-media flag, delete last file.
- **Camera entity**: last capture thumbnail, and the live preview stream (MPEG-TS the camera sends over UDP 8554,
  served by Home Assistant as HLS; H.265 + AAC on the MAX2). A preview opened by a dashboard stops by itself when nobody
  watches it; the *Preview* switch keeps it on.
- **Last capture details**: type, size, duration, resolution, projection and HiLights (count and positions).
- **Media browser**: browse the SD card with thumbnails; videos play the low-resolution proxy (LRV), photos the screennail.
- **New capture event** entity plus the `gopro_new_media` event, and optional **automatic download** of every
  new capture to `/media/gopro/<serial>/`.
- **Firmware update** entity (installed vs. GoPro's public catalogue, with release notes).
- **Diagnostics**: online, last seen, last error, COHN state, IP, a "control stuck" problem sensor and a
  **repair issue** when the camera wedges (see below), plus the diagnostics download.
- **Actions**: `gopro.set_setting`, `load_preset`, `download_media`, `delete_media`, `delete_all_media`,
  `list_media`, `request` (any `/gopro`/`/gp` endpoint), `wake`, `provision_wifi`, `get_state`.

When the camera auto powers off, the entities that need it become unavailable and the last known
values stay in the diagnostic ones. Commands wake it over Bluetooth first when a **connectable** Bluetooth
adapter or ESPHome proxy can reach it (option). A sleeping camera advertises weakly: put a proxy in the same
room, and pair it once (camera in pairing mode → *Reconfigure → Read credentials over Bluetooth*).

## Installation

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=hudsonbrendon&repository=ha-gopro&category=integration)

Then add the integration (or wait for discovery):

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=gopro)

The first Bluetooth connection needs the camera in pairing mode:
**Preferences → Connections → Connect Device**.

## Good to know

- **Never call `/gopro/camera/control/wired_usb`** (the integration blocks it). On the MAX2, sent while the camera
  shows its "USB connected" screen (it is harmless over Wi-Fi), it leaves every
  `/gopro/*` route answering `503 "Unable to establish comminucation with settings controller"`. The power
  button only suspends the camera, so the fix is to **remove the battery for 10 s**. The integration raises a
  repair issue when it sees this state and keeps reading statuses through the legacy API meanwhile.
- The camera turns itself off after the *Auto Power Off* setting (5 min by default). Use the *Keep awake*
  switch, change the setting, or let commands wake it over Bluetooth.
- Remote access works through Home Assistant itself (Nabu Casa, Cloudflare...). The camera only needs to be
  on the same network as Home Assistant.

## License

MIT. Not affiliated with GoPro, Inc. "GoPro" and its logo are trademarks of GoPro, Inc.
