# The Squeezebox Touch

`sbtouch` is built from the same sources as the Radio's program: stations, music server, AirPlay, BluOS, alarm and
settings are the same, and the [list of what both play](../README.md#what-both-play) holds here too. This page is about the rest.

![Screens](screens-touch.png)

## State

**It has not run on a real Touch yet.** What has been checked, and how:

| Checked | How |
|---|---|
| Decoders, files, library, gapless playback, seeking, menus, music server, BluOS, AirPlay, alarm | Tests on a PC and, except for menus and network, on an emulated ARM1136 (`tests/`) |
| Start, screen, touch panel, remote control, plugging in a USB drive, restart after a hang | The original system files of the Touch with a newer kernel in QEMU, with simulated devices |
| Sound | On simulated sound cards with the names and limits of the real ones. At full volume every sample of a 96 kHz, 24 bit file arrives unchanged at the analogue, the digital and the USB output |
| Trial, installing, going back | With the setup app: the trial on the original software in QEMU, the flash memory with the original flash tools on a simulated chip |
| SD card | As a folder on the PC, and as a drive in QEMU. Not the socket itself |
| Real sound, S/PDIF sockets, touch panel, light and proximity sensor, Wi-Fi, Ethernet, starting after installation | **Only from the driver sources.** Needs a real Touch |

## Sockets

| Socket | Used for |
|---|---|
| Analogue (RCA) and headphones | Up to 96 kHz, 24 bit |
| Optical and coaxial | Up to 192 kHz, 24 bit, both at the same time |
| USB | Drives with music or pictures, and converters (DAC). A converter is used as soon as it is plugged in, at the rates it offers |
| SD card | Music and pictures |
| Ethernet, Wi-Fi | Both |
| Loudspeaker | The small one inside is only good for a beep: the alarm uses it when it is set to, and when nothing else woke you after a minute |

**Settings, Sound** offers all outputs together (up to 96 kHz), only the digital ones (up to 192 kHz) or only the analogue
one, whether a USB converter is used, and a fixed volume for amplifiers with a control of their own.

## Use

| Do | What happens |
|---|---|
| Touch, drag | Choose, scroll |
| Hold a line, or touch its three dots | What else can be done with it, such as play next, or save it on a number of the remote control |
| Touch the loudspeaker | Volume and mute |
| Pull the line on the playing screen | Another place in the song |
| Remote control | Arrows move the marked line, 1 to 6 play what was saved, held they save what is playing. All its other keys work too |

A message at the bottom goes away when it is touched. After *9 more minutes* the clock shows *Alarm off*.

The screen follows the light in the room, and wakes when a hand comes near.

## Music and pictures from SD card and USB

Put the card in and *My music* appears on the home screen: artists, albums, songs, genres, folders, playlists (M3U, PLS)
and search. The Touch reads the tags and covers by itself, without a music server.

- **Formats:** MP3, AAC, ALAC, FLAC, Ogg Vorbis, Opus, WAV, AIFF, WMA (also lossless), Monkey's Audio, WavPack, Musepack, TTA, TAK,
  Shorten, DSD (turned into PCM), AC-3, DTS.
- Songs follow each other without a gap, also in MP3 and AAC where the file says how much was padded.
- Shuffle, repeat, and a queue that is still there after switching off.
- *Equal loudness* uses the ReplayGain values in the files. It is off at first, so that every sample stays as it is.
- *Pictures* shows the photos of a folder one after the other.
- *Take out* before removing a card or drive makes sure that nothing is being read or written.

## Sound

The analogue and the digital converter run from one oscillator, get the same samples and start together. Neither has
a volume control in hardware, so the program applies it with 24 bit results. At full volume nothing is calculated at all.
Each rate is played as it is where the output can do it. Otherwise it is halved or doubled within its family, so
CD material is never turned into 48 kHz. The outputs keep running for 15 minutes of silence, because receivers on S/PDIF
otherwise lose their lock and swallow the first notes.
