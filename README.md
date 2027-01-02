# Firmware for the Logitech Squeezebox Radio and Squeezebox Touch

New software for two devices that Logitech no longer maintains: internet radio, Lyrion Music Server, AirPlay,
BluOS, alarm, and on the Touch music from SD card and USB. It replaces the user interface and the player.
Kernel, drivers and boot loader stay as they are, and the original software stays on the device as a fallback.

**[Download the setup app for Windows](https://github.com/fdittgen-png/squeezebox/raw/downloads/SqueezeboxSetup.exe)**. Not tested on a real device
yet: please start with the trial, which installs nothing. [How to install](radio/docs/install.md)

| Squeezebox Radio | Squeezebox Touch |
|---|---|
| ![Screens of the Radio](radio/docs/screens.png) | ![Screens of the Touch](radio/docs/screens-touch.png) |

## Status

As of 2 January 2027. **The Radio's firmware is in daily use on one real Radio**, with [changes that are being merged
one by one](https://github.com/fdittgen-png/squeezebox/issues/114). Its files were added next to the original software; nobody has reported
flashing the image yet. **The Touch's firmware has not run on a real device yet.** The next step there is the trial: it runs from
memory and installs nothing.

| | Squeezebox Radio | Squeezebox Touch |
|---|---|---|
| Written | Yes | Yes |
| Tested on a PC, with simulated stations, music server, BluOS player and phone | Yes | Yes |
| Tests on an emulated processor of the same type | Yes | Yes, except network streams |
| Start, screen and trial in an emulator, with the original system files | Yes, with the original kernel | Yes, with a newer kernel |
| Installing, with the original flash tools on a simulated chip | Yes | Yes |
| Going back to the original software, on a simulated chip | Yes | Yes |
| Sound on the real converters and sockets | Yes: loudspeaker, headphones, line in | **Not tested** |
| Buttons, knobs, touch panel, Wi-Fi on the real device | In daily use, not checked one by one | **Not tested** |
| Light sensor, infrared remote control, battery on the real device | **Not tested** | **Not tested**, has no battery |
| Starting after installation on the real device | Yes, with added files. **Not tested** after flashing | **Not tested** |

What each of them does, and how it was checked in detail: [Radio](radio/README.md), [Touch](radio/docs/touch.md).

### Features

| | Radio | Touch |
|---|---|---|
| Internet radio with search, titles and logos | Yes | Yes |
| Lyrion Music Server, Music Assistant | Yes | Yes |
| AirPlay | Yes | Yes |
| BluOS: control players and their services | Yes | Yes |
| BluOS: join a group as a player | No, the protocol is not published | No |
| Spotify, Amazon Music, YouTube Music | By AirPlay, BluOS or the music server | The same |
| Alarm, sleep timer, presets, favourites | Yes | Yes |
| Music and pictures from SD card and USB | The device has no socket | Yes |
| Outputs | Loudspeaker, headphones | Analogue, optical, coaxial, USB converter |

Why the music services do not play on their own: [the reasons, with sources](radio/README.md#what-both-play).

## Install

With one app for Windows, for both devices. It finds the device in the network, starts a trial that changes nothing,
installs, and brings the original software back.

- **[Download SqueezeboxSetup.exe](https://github.com/fdittgen-png/squeezebox/raw/downloads/SqueezeboxSetup.exe)** for Windows ([version, checksum and sources](https://github.com/fdittgen-png/squeezebox/tree/downloads#readme))
- **[How to install](radio/docs/install.md)**, and how to go back

## What is where

| Folder | Contents |
|---|---|
| [`radio/`](radio/README.md) | The firmware for both devices (C++), its tests and image scripts |
| `installer/` | The setup app (Go) |
| `tools/`, `build/`, `tests/`, [`docs/`](docs) | An earlier attempt for the Touch, in Python, built around the original software. The firmware above does not use it, and its guides do not apply to it |

## Licence

The sources are under the MIT licence, see [LICENSE](LICENSE). The finished programs also contain software of others and
are, as a whole, under the GPL, version 2 or later: [list of all parts](radio/README.md#licences). Finished firmware images
contain files of Logitech and must not be passed on. The setup app therefore puts them together on your computer.
