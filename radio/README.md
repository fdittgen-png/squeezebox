# Firmware for the Squeezebox Radio and the Squeezebox Touch

This replaces the user interface and the player of two Logitech devices: `sbradio` runs on the Squeezebox Radio
("baby"), `sbtouch` on the Squeezebox Touch ("fab4"). Both are built from the same sources, each as one static
program written in C++. Kernel, drivers, boot loader and the original software stay on the device, and the
original software takes over when the new program fails.

This page is about both. **What only the Touch has is in [docs/touch.md](docs/touch.md).**

![Screens of the Radio](docs/screens.png)
![Screens of the Touch](docs/screens-touch.png)

## State

**The Radio's firmware is in daily use on one real Radio**, with [changes that are being merged one by one](https://github.com/fdittgen-png/squeezebox/issues/114).
**The Touch's has not run on a real device yet.** What has been checked for the Radio, and how
([the same for the Touch](docs/touch.md#state)):

| Checked | How |
|---|---|
| Decoders, streams, menus, music server, BluOS, AirPlay, alarm | Tests on a PC, with a simulated music server, BluOS player, phone and station directory (`tests/`) |
| Start, display, network, restart after a hang, fallback to the original software, trial without flashing | The Radio's own kernel and system files in QEMU |
| 24 bit output | The Radio's own sound and codec drivers accept it in QEMU. The converter itself is not simulated |
| Processor load | Estimates from instruction counts: about 12 % while playing MP3, 13 % for AAC, up to 45 % for HE-AAC |
| Trial, installing, going back | With the setup app: the trial on the Radio's own kernel and original software in QEMU, the flash memory with the original flash tools on a simulated chip |
| Live radio | Grand Sud FM, RTL2, RMC and SWR3 were found and played from the internet by this code on a PC, on 23 December 2026 |
| Loudspeaker tuning | Measured on the original signal processing library, matched to 0.004 dB. Not measured acoustically |
| Loudspeaker, Wi-Fi, knobs and buttons | On one real Radio, in daily use. The buttons were not checked one by one |
| Headphones, line in | Tried on the same Radio |
| Internet radio, music server, BluOS, alarm | On the same Radio |
| AirPlay | On the same Radio, from iPhone and Mac. Needs [these changes](https://github.com/fdittgen-png/squeezebox/pull/111) for the Radio's kernel |
| Starting after installation, going back | On the same Radio, with the files added next to the original software over SSH. **Not after flashing** |
| Light sensor, infrared remote control, battery | **Only from the driver sources.** Still to be tested on a real Radio |

**To try or install it, use the setup app for Windows: see [docs/install.md](docs/install.md).**

## What both play

| Source | How |
|---|---|
| Internet radio | Directly. MP3, AAC, HE-AAC, Ogg Vorbis, Opus, FLAC, HLS, with titles and logos. Stations come from [radio-browser.info](https://www.radio-browser.info), by popularity, country, genre, or a search for name, city or genre |
| Lyrion Music Server, Music Assistant | As a player, with the server's menus on the Radio, gapless |
| AirPlay | From iPhone, iPad and Mac (classic AirPlay) |
| Line in | Directly (Radio) |
| SD card, USB drive | Directly ([Touch](docs/touch.md#music-and-pictures-from-sd-card-and-usb)) |
| BluOS | The Radio finds BluOS players, shows what they play, controls them and opens the services set up on them. It also answers the published BluOS control interface itself, so that programs using that interface can operate it |
| YouTube Music | By AirPlay, through the music server's YouTube Music plugin or Music Assistant, or on a BluOS player controlled from the Radio |
| Amazon Music | By AirPlay, or on a BluOS player controlled from the Radio |
| Spotify | By AirPlay, through a plugin of the music server or Music Assistant (Premium account), or on a BluOS player controlled from the Radio |

Not possible, and why:

- **Amazon Music on its own.** The programming interface is a closed beta that [takes no applications](https://community.amazondeveloper.com/t/playback-api-access-for-an-independent-android-developer/29173).
  Being accepted would not be enough: playback is [only for certified devices](https://developer.amazon.com/docs/music/playback_overview.html) on which users cannot install software of their own, and needs a Widevine licence.
- **Spotify on its own.** Spotify's own program for home-built players, [Soloist](https://developer.spotify.com/documentation/soloist/tutorials/getting-started),
  needs at least an ARMv7 processor. The Radio has an ARMv5. The open replacement librespot is being [shut out by Spotify](https://www.music-assistant.io/music-providers/spotify/).
- **YouTube Music on its own.** Google offers no interface for playback.
- **Joining a BluOS group.** Grouped playback uses an audio protocol that is not published.
- **radio.de or radios.live as the directory.** Neither has a public interface, and radios.live [forbids automated access](https://radios.live/conditions-mentions-legales). The Radio offers the same ways to browse with radio-browser.info.

## Buttons of the Radio

| Control | Does |
|---|---|
| Large knob | Turn: move. Press: choose. On the playing screen, press for favourites, presets and the sleep timer |
| Volume knob | Turn: volume, separately for loudspeaker and headphones. Press: mute |
| 1 to 6 | Press: play. Hold: save what is playing: a station, music from the server, or what was started from here on a BluOS player |
| + | Keeps the station in the favourites, or adds the marked piece to the queue |
| Play, Pause | Pause held: stop |
| Previous, next | Skip. With radio: through the favourites |
| Home | Home screen, and from there back to what is playing |
| Back | One step back. Held: home screen |
| Alarm | Alarm settings. While it rings, every button except power and pause means nine more minutes, and power during these minutes switches the alarm off |
| Power | Clock, or on. A station that was playing goes on. Held: really off |

The infrared remote control works too. Settings are saved in `/etc/sbradio`.

## How it is made

- `sources.h`: everything that can play is one class behind one interface: radio, music server, AirPlay, line in, BluOS and,
  on the Touch, cards and drives. The rest of the program only talks to the one that is chosen.
- `alarm.h`: when it rings, rings again and goes to sleep, and how loud it is meanwhile. It knows neither screen nor sound and
  is told the time, so tests can let a night pass at once.
- `app.h`: the main loop, the screens and the buttons, all on one thread. What may take time runs in a `Pool` and comes back
  as a message.
- Files named `*_radio.cpp` or `*_touch.cpp` belong to one device, `device.h` lists what differs.

## Build

```
./build-device.sh          # cross-compiles for the Radio in a container (Docker)
image/build-image.sh       # makes out/custom.baby.bin from the community's image, which it downloads
./build-device.sh touch    # the same for the Touch: out/touch/sbtouch
image/build-image.sh touch
```

Tests on a PC:

```
./fetch-deps.sh
cmake -B build -G Ninja && ninja -C build && build/tests
./airplay-build.sh "" build/third_party/mbedtls "$PWD/build/shairport-sync"
sudo tests/e2e.sh build/sbradio pictures      # the whole program in a simulated house
```

And for the Touch (needs `ffmpeg` to make the music on the test card):

```
export SBTOUCH_CARD=/tmp/card/mmcblk0p1; mkdir -p $SBTOUCH_CARD; python3 tests/card.py $SBTOUCH_CARD
cmake -B build-touch -G Ninja -DSB_TOUCH=ON && ninja -C build-touch && build-touch/tests
sudo SBTOUCH_CARD="$SBTOUCH_CARD" tests/e2e.sh build-touch/sbtouch pictures
```

## Licences

The sources here are under the repository's MIT licence. The finished `sbradio` and `sbtouch` contain libmad (GPL 2 or later) and
are therefore, as a whole, under the **GNU General Public License, version 2 or later**. All other parts fit that:

| Part | Licence |
|---|---|
| libmad | GPL 2 or later |
| FFmpeg, changed by `ffmpeg-build.sh`. Radio: only its integer AAC decoder. Touch: also what reads music files | LGPL 2.1 or later |
| Mbed TLS | GPL 2 or later (offered next to Apache 2.0) |
| FreeType | GPL 2 (offered next to its own licence) |
| Opus, Ogg, Tremor | BSD |
| dr_libs, stb | Public domain or MIT |
| Inter, the typeface | SIL Open Font License |
| Mozilla's list of certificate authorities | MPL 2.0 |
| shairport-sync, a program of its own | MIT, with popt (MIT) and libconfig (LGPL 2.1 or later) |

`fetch-deps.sh` names the exact source of every part, and the build scripts are in this repository.

**Firmware images must not be passed on.** They also contain Logitech's and Atheros' files. The setup program
therefore does not include them. It downloads the community's image and puts everything together on your computer.
