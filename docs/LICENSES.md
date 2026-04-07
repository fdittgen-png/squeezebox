# Third-Party License Audit

This document tracks the licenses of all third-party components used in or distributed with the Squeezebox Touch custom firmware.

## Custom Code

| Component | License | Copyright |
|-----------|---------|-----------|
| This project (tools, scripts, applets) | MIT | 2024-2025 fdittgen-png |

## Open Source Components

### Kernel and OS

| Component | License | Source | Notes |
|-----------|---------|--------|-------|
| Linux kernel | GPL v2 | [kernel.org](https://kernel.org) | Kernel modifications must be distributed as source |
| SqueezeOS (OpenEmbedded layer) | Mixed (GPL v2 / MIT) | [ralph-irving/squeezeos](https://github.com/ralph-irving/squeezeos) | Build system and recipes under various licenses |
| BusyBox | GPL v2 | [busybox.net](https://busybox.net) | Core userland utilities |

### SqueezePlay

| Component | License | Source | Notes |
|-----------|---------|--------|-------|
| SqueezePlay application | Mixed | [ralph-irving/squeezeos-squeezeplay](https://github.com/ralph-irving/squeezeos-squeezeplay) | Logitech proprietary + BSD/MIT for open components |
| Lua 5.1 | MIT | [lua.org](https://lua.org) | Scripting engine |
| SDL 1.2 | LGPL v2.1 | [libsdl.org](https://libsdl.org) | Graphics and input |
| FLAC | BSD-like | [xiph.org](https://xiph.org) | Audio codec |

### Audio Services

| Component | License | Source | Notes |
|-----------|---------|--------|-------|
| shairport-sync | MIT | [mikebrady/shairport-sync](https://github.com/mikebrady/shairport-sync) | AirPlay receiver |
| Snapcast (snapclient) | GPL v3 | [badaix/snapcast](https://github.com/badaix/snapcast) | Multi-room audio client |
| gmrender-resurrect | GPL v2 | [hzeller/gmrender-resurrect](https://github.com/hzeller/gmrender-resurrect) | UPnP/DLNA renderer |
| ALSA libraries | LGPL v2.1 | [alsa-project.org](https://alsa-project.org) | Audio subsystem |
| libsoxr | LGPL v2.1 | [sourceforge](https://sourceforge.net/projects/soxr/) | Sample rate conversion |

### Python Dependencies

| Component | License | Source | Notes |
|-----------|---------|--------|-------|
| pyblu | MIT | [PyPI](https://pypi.org/project/pyblu/) | BluOS API client library |
| zeroconf | LGPL v2.1 | [PyPI](https://pypi.org/project/zeroconf/) | mDNS/DNS-SD service discovery |

### Networking

| Component | License | Source | Notes |
|-----------|---------|--------|-------|
| Avahi | LGPL v2.1 | [avahi.org](https://avahi.org) | mDNS/DNS-SD daemon |
| OpenSSL | Apache 2.0 (v3+) / OpenSSL License (v1.x) | [openssl.org](https://openssl.org) | TLS/SSL library |

## Proprietary Blobs

> **WARNING:** The following binary components are proprietary and cannot be redistributed or modified. They are included in the original Squeezebox Touch firmware.

| Component | Vendor | Purpose | Notes |
|-----------|--------|---------|-------|
| `fab4_bsp.so` | Synaptics (formerly Renesas) | Board support package, touchscreen driver | No source available. Required for touchscreen and display initialization. |
| Marvell 88W8686 WiFi firmware | Marvell / NXP | WiFi chipset firmware blob | Binary firmware loaded by `libertas` kernel driver. Redistribution governed by Marvell firmware license. |

## GPL Compliance Requirements

This project includes GPL-licensed components. To comply with the GPL:

1. **Source availability:** The complete corresponding source code for all GPL components must be made available to anyone who receives the firmware binary. This includes:
   - Linux kernel (with any patches)
   - BusyBox
   - Snapcast client (GPL v3)
   - gmrender-resurrect (GPL v2)

2. **GPL v3 considerations:** Snapcast is licensed under GPL v3, which has additional requirements:
   - Must provide installation instructions for modified versions.
   - No additional restrictions (DRM, tivoization) may be imposed.

3. **Source distribution methods:**
   - Include a written offer valid for 3 years to provide source code, OR
   - Host the source code in a publicly accessible repository (recommended), OR
   - Distribute source alongside the binary.

4. **LGPL components** (SDL, ALSA, Avahi, libsoxr, zeroconf): Shared library linking is permitted. Users must be able to replace the LGPL library with a modified version.

## Streaming Service Terms of Service

Using streaming services via the Squeezebox Touch may be subject to terms of service agreements:

| Service | Consideration |
|---------|---------------|
| Spotify | Spotty plugin uses librespot (community reverse-engineering). Spotify does not officially support this. Use at your own discretion. |
| Tidal | LMS plugin uses official or semi-official APIs. Subscription required. |
| Qobuz | LMS plugin uses official API with API key. Subscription required. |
| Deezer | LMS plugin uses community API integration. Subscription required. |
| Apple Music | AirPlay is an Apple protocol. shairport-sync is a clean-room implementation. Apple does not endorse third-party AirPlay receivers. |

> **Note:** This project does not circumvent DRM or access controls. All streaming service integration relies on server-side LMS plugins or standard protocols (AirPlay). Users are responsible for complying with the terms of service of their streaming subscriptions.
