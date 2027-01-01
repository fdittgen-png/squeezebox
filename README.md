# Squeezebox Touch Custom Firmware

## Download

**[Download the setup app for Windows](https://github.com/fdittgen-png/squeezebox/raw/downloads/SqueezeboxSetup.exe)** (SqueezeboxSetup.exe, 18 MB)

It tries, installs and removes new software on a **Squeezebox Radio** or a **Squeezebox Touch**.
**This software has only run on a PC and in emulators so far, not on a real device.** Start with the trial, which installs nothing.

1. Start the app. Windows warns about an unknown publisher, because the app is not signed: choose *More info*, then *Run anyway*.
2. On the device, once: Settings, Advanced, Remote Login, tick *Enable SSH*.
3. In the app, choose *Start the trial*.

[Version, checksum, instructions, licences and sources](https://github.com/fdittgen-png/squeezebox/tree/downloads#readme)

## About this project

Custom firmware project for the Logitech Squeezebox Touch, extending the community firmware with modern streaming service integration and multi-protocol support.

> **Squeezebox Radio:** the firmware for the Radio is a separate program in [`radio/`](radio/README.md). The rest of this repository is about the Touch.

## Goals

- Build on the existing [community firmware](https://github.com/ralph-irving/squeezeos) (SqueezeOS 9.0.1)
- Add AirPlay receiver support (shairport-sync) for Apple Music and iOS streaming
- Improve SqueezePlay UI for streaming service browsing via LMS plugins
- Optionally add Snapcast client for Music Assistant compatibility
- Optionally add UPnP/DLNA renderer capability
- Explore BluOS API facade for BluOS controller app compatibility

## Hardware Target

| Component | Spec |
|-----------|------|
| Device | Logitech Squeezebox Touch (codename: fab4) |
| CPU | Freescale i.MX35, ARM1136 (ARMv6), 533 MHz |
| RAM | 128 MB DDR2 |
| Storage | 128 MB NAND flash |
| Display | 4.3" capacitive touchscreen, 480x272 |
| DAC | AKM AK4420 (24-bit/96kHz, 192kHz via EDO) |
| WiFi | Marvell 88W8686 (802.11a/b/g) |
| Ethernet | 10/100 Base-T |

## Architecture

```
Server (LMS / Music Assistant)         Squeezebox Touch (Custom Firmware)
+----------------------------------+    +----------------------------------+
| LMS + Plugins:                   |    | SqueezePlay (native client)      |
|   Spotty (Spotify)               |--->| AirPlay receiver (shairport-sync)|
|   Tidal, Qobuz, Deezer          |    | Snapcast client (optional)       |
|   YouTube, SoundCloud            |    | UPnP/DLNA renderer (optional)    |
| Music Assistant (optional)       |    | BluOS API facade (optional)      |
+----------------------------------+    +----------------------------------+
```

## Streaming Service Support

| Service | Method | Status |
|---------|--------|--------|
| Spotify | LMS Spotty plugin (server-side) | Planned |
| Tidal | LMS plugin (server-side) | Planned |
| Qobuz | LMS plugin (server-side) | Planned |
| Deezer | LMS plugin (server-side) | Planned |
| YouTube Music | LMS plugin (server-side) | Planned |
| Apple Music | AirPlay receiver on Touch | Planned |
| Amazon Music | No viable path currently | Blocked |

## Project Structure

```
bluos-facade/       # BluOS API facade service
firmware/           # Firmware build scripts and patches
docs/               # Technical documentation
```

## Key References

- [SqueezeOS source](https://github.com/ralph-irving/squeezeos)
- [SqueezePlay UI source](https://github.com/ralph-irving/squeezeos-squeezeplay)
- [Community firmware releases](https://sourceforge.net/projects/lmsclients/files/squeezeos/)
- [SqueezeOS build instructions](https://wiki.lyrion.org/index.php/SqueezeOS_Build_Instructions)
- [shairport-sync](https://github.com/mikebrady/shairport-sync)
- [BluOS Custom Integration API](https://bluos.io/wp-content/uploads/2025/06/BluOS-Custom-Integration-API_v1.7.pdf)
- [LSDP protocol (Rust)](https://github.com/coral/lsdp)
- [Lyrion community forums](https://forums.lyrion.org/)

## Documentation

- **[User Guide](docs/USER_GUIDE.md) — Complete guide to installing and using the firmware**
- [Build Guide](docs/BUILD.md) — Building the firmware from source
- [Installation Guide](docs/INSTALL.md) — Installing firmware on the Squeezebox Touch
- [Service Configuration](docs/SERVICES.md) — Configuring AirPlay, BluOS, Snapcast, DLNA
- [Configuration](docs/CONFIGURATION.md) — Environment variables and runtime settings
- [Developer Guide](docs/DEVELOPMENT.md) — Development workflows and contributing
- [RedBoot Bootloader](docs/REDBOOT.md) — Bootloader documentation and recovery
- [Third-Party Licenses](docs/LICENSES.md) — License audit and compliance

## License

MIT License. See [LICENSE](LICENSE) for details.

Third-party components carry their own licenses. See [docs/LICENSES.md](docs/LICENSES.md) for a full audit.
