# Firmware for the Squeezebox Radio

`sbradio` replaces the user interface and the player of the Logitech Squeezebox Radio ("baby"). It is one
static program of 3 MB, written in C++. Kernel, drivers, boot loader and the original software stay on the
Radio, and the original software takes over when `sbradio` fails.

![Screens](docs/screens.png)

## State

**It has not run on a real Radio yet.** What has been checked, and how:

| Checked | How |
|---|---|
| Decoders, streams, menus, music server, BluOS, AirPlay, alarm | Tests on a PC, with a simulated music server, BluOS player, phone and station directory (`tests/`) |
| Start, display, network, restart after a hang, fallback to the original software, trial without flashing | The Radio's own kernel and system files in QEMU |
| 24 bit output | The Radio's own sound and codec drivers accept it in QEMU. The converter itself is not simulated |
| Processor load | Estimate, 12 to 15 % while playing MP3 or AAC, from instruction counts |
| Loudspeaker tuning | Measured on the original signal processing library, matched to 0.004 dB. Not measured acoustically |
| Knobs, buttons, light sensor, battery, Wi-Fi, real sound, installing the image | **Only from the driver sources.** Needs a real Radio |

Try it without installing first: see [docs/install.md](docs/install.md).

## What it plays

| Source | How |
|---|---|
| Internet radio | Directly. MP3, AAC, HE-AAC, Ogg Vorbis, Opus, FLAC, HLS, with titles and logos. Stations come from [radio-browser.info](https://www.radio-browser.info) |
| Lyrion Music Server, Music Assistant | As a player, with the server's menus on the Radio, gapless |
| AirPlay | From iPhone, iPad and Mac (classic AirPlay) |
| Line in | Directly |
| BluOS | The Radio finds BluOS players, shows what they play, controls them and opens the services set up on them. It also answers the published BluOS control interface itself, so that programs using that interface can operate it |
| YouTube Music | By AirPlay, through the music server's YouTube Music plugin or Music Assistant, or on a BluOS player controlled from the Radio |
| Amazon Music | By AirPlay, or on a BluOS player controlled from the Radio |

Not possible, and why:

- **Amazon Music on its own.** The programming interface is a closed beta, and the streams are protected with Widevine or FairPlay, for which there is no licensed decoder for this device.
- **YouTube Music on its own.** Google offers no interface for playback.
- **Joining a BluOS group.** Grouped playback uses an audio protocol that is not published.
- **radio.de as the directory.** Its interface is not public. The stations themselves are mostly the same.

## Buttons

| Control | Does |
|---|---|
| Large knob | Turn: move. Press: choose. On the playing screen, press for favourites, presets and the sleep timer |
| Volume knob | Turn: volume, separately for loudspeaker and headphones. Press: mute |
| 1 to 6 | Press: play. Hold: save what is playing |
| + | Keeps the station in the favourites, or adds the marked piece to the queue |
| Play, Pause | Pause held: stop |
| Previous, next | Skip. With radio: through the favourites |
| Home | Home screen, and from there back to what is playing |
| Back | One step back. Held: home screen |
| Alarm | Alarm settings. While it rings, every button except power means nine more minutes |
| Power | On, or clock. Held: really off |

The infrared remote control works too. Settings are saved in `/etc/sbradio`.

## Build

```
./build-device.sh          # cross-compiles in a container (Docker)
image/build-image.sh       # makes out/custom.baby.bin from the community's image, which it downloads
```

Tests on a PC:

```
./fetch-deps.sh
cmake -B build -G Ninja && ninja -C build && build/tests
./airplay-build.sh "" build/third_party/mbedtls "$PWD/build/shairport-sync"
sudo tests/e2e.sh build/sbradio pictures      # the whole program in a simulated house
```

## Licences

The sources here are under the repository's MIT licence. The program is linked with libmad (GPL 2 or later),
Mbed TLS, FreeType, Opus, Tremor, stb, dr_libs and the Fraunhofer FDK AAC library. The terms of the last one and
the GPL do not go together, so build it for your own use and **do not pass on finished programs or images**.
Images also contain Logitech's and Atheros' files, which come from the community's download and are not part of
this repository. The typeface is Inter (SIL Open Font License). shairport-sync is a separate program.
