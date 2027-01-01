#!/usr/bin/env python3
"""Makes a memory card full of music for the Touch's tests.   card.py DIRECTORY    Needs ffmpeg."""
import math, os, random, struct, subprocess, sys, wave
from concurrent.futures import ThreadPoolExecutor

root = sys.argv[1]
jobs = []


def path(name):
    p = os.path.join(root, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def ff(*args):
    jobs.append(["ffmpeg", "-v", "error", "-y", *map(str, args)])


def run():
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(lambda j: (j, subprocess.run(j).returncode), jobs):
            if r[1]:
                sys.exit("failed: " + " ".join(r[0]))
    jobs.clear()


def wav24(name, samples, rate):
    with wave.open(name, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(rate)
        w.writeframes(b"".join(v.to_bytes(3, "little", signed=True) for v in samples))


# Music-like material that never repeats, so that a place in it can be recognised: a rising tone.
RATE, SECONDS = 44100, 6
work = path("../work/x")[:-1]
chirp, phase = [], 0.0
for i in range(RATE * SECONDS):
    phase += 2 * math.pi * (300 + 500 * i / RATE) / RATE
    v = int(0.5 * 8388607 * math.sin(phase))
    chirp += [v, -v // 2]
wav24(work + "chirp.wav", chirp, RATE)
random.seed(1)
wav24(work + "noise.wav", [random.randint(-8388608, 8388607) for _ in range(2 * 96000)], 96000)
# One tone cut in the middle: played without a gap nothing can be heard of the cut.
tone = [int(0.5 * 32767 * math.sin(2 * math.pi * 997 * i / RATE)) for i in range(RATE * 4)]
CUT = 77777
for n, part in (("tone1", tone[:CUT]), ("tone2", tone[CUT:])):
    with wave.open(work + n + ".wav", "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<hh", v, v) for v in part))

formats = {
    "alac.m4a": ["-c:a", "alac", "-sample_fmt", "s32p"], "flac.flac": ["-sample_fmt", "s32"], "wavpack.wv": ["-sample_fmt", "s32p"],
    "tta.tta": ["-sample_fmt", "s32"], "aiff.aif": ["-c:a", "pcm_s24be"], "wav.wav": ["-c:a", "pcm_s24le"], "wma.wma": ["-c:a", "wmav2", "-b:a", "192k"],
    "mp3.mp3": ["-c:a", "libmp3lame", "-b:a", "256k"], "vbr.mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "aac.m4a": ["-c:a", "aac", "-b:a", "192k"],
    "vorbis.ogg": ["-c:a", "libvorbis", "-q:a", "7"], "opus.opus": ["-c:a", "libopus", "-b:a", "160k"], "ac3.ac3": ["-c:a", "ac3", "-b:a", "384k"],
    "mp2.mp2": ["-c:a", "mp2", "-b:a", "320k"], "mka.mka": ["-c:a", "flac"],
}
for n, a in formats.items():
    ff("-i", work + "chirp.wav", *a, path("Formats/" + n))
ff("-i", work + "noise.wav", "-sample_fmt", "s32", path("Formats/noise.flac"))
ff("-f", "lavfi", "-i", "sine=1000:duration=1", "-af", "pan=5.1|FC=c0", "-c:a", "flac", path("Formats/center51.flac"))
for ext, a in (("flac", []), ("mp3", ["-c:a", "libmp3lame", "-b:a", "320k"]), ("m4a", ["-c:a", "aac", "-b:a", "256k"]), ("ogg", ["-c:a", "libvorbis", "-q:a", "9"])):
    for k in (1, 2):
        ff("-i", work + f"tone{k}.wav", *a, "-metadata", f"title=Part {k}", path(f"Gapless/{k}.{ext}"))


def dsf(name, seconds, freq):
    """DSD64 from a second order modulator"""
    n = 2822400 * seconds // 32768 * 32768
    a = b = 0.0
    y = 1.0
    out = bytearray()
    byte = 0
    step = 2 * math.pi * freq / 2822400
    for i in range(n):
        a += 0.4 * math.sin(step * i) - y
        b += a - y
        y = 1.0 if b >= 0 else -1.0
        byte |= (y > 0) << (i & 7)
        if i & 7 == 7:
            out.append(byte)
            byte = 0
    data = b"".join(bytes(out[i:i + 4096]) * 2 for i in range(0, len(out), 4096))
    with open(name, "wb") as f:
        f.write(b"DSD " + struct.pack("<QQQ", 28, 28 + 52 + 12 + len(data), 0))
        f.write(b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, 2, 2, 2822400, 1, n, 4096, 0))
        f.write(b"data" + struct.pack("<Q", 12 + len(data)) + data)


dsf(path("Formats/dsd.dsf"), 1, 1000)

# Pictures: a photo on its side, a cover beside and one inside the music
ff("-f", "lavfi", "-i", "color=red:s=1600x1200", "-frames:v", 1, work + "red.jpg")
ff("-f", "lavfi", "-i", "color=blue:s=300x300", "-frames:v", 1, path("Music/The Band/First (1999)/cover.jpg"))
ff("-f", "lavfi", "-i", "color=green:s=500x500", "-frames:v", 1, work + "green.jpg")
run()
jpg = open(work + "red.jpg", "rb").read()
exif = b"Exif\0\0II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\x06\0\0\0\0\0\0\0"
for i in range(3):
    open(path(f"Holiday/{i}.jpg"), "wb").write(jpg[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + jpg[2:])


def song(name, cover=False, **tags):
    a = ["-i", work + "tone1.wav"]
    if cover:
        a += ["-i", work + "green.jpg", "-map", "0", "-map", "1", "-c:v", "copy", "-disposition:v", "attached_pic"]
    a += ["-c:a", "libmp3lame", "-b:a", "64k"] if name.endswith("mp3") else ["-c:a", "flac"]
    for k, v in tags.items():
        a += ["-metadata", f"{k}={v}"]
    ff(*a, "-t", 1, path(name))


for i, t in enumerate(("Opening", "Élan", "Closing"), 1):
    song(f"Music/The Band/First (1999)/{i:02} x.mp3", title=t, artist="The Band", album="First", track=f"{i}/3", date=1999, genre="Rock")
for d in (1, 2):
    for i in (1, 2):
        song(f"Music/The Band/Second/CD{d}/{i}.flac", cover=True, title=f"Disc {d} song {i}", artist="The Band" if i == 1 else "The Band feat. Guest", album_artist="The Band", album="Second", track=i, disc=d, date="2004-05-06", genre="Rock")
for i, a in enumerate(("Anna", "Bert", "Chloé"), 1):
    song(f"Music/Party/{i}.mp3", title=f"Hit {i}", artist=a, album="Party", track=i, genre="Pop")
song("Music/loose.mp3", title="Loose", artist="anna")
song("Music/untagged name.flac")
run()
open(path("Lists/mine.m3u"), "wb").write("#EXTM3U\r\n#EXTINF:1,x\r\nC:\\Users\\me\\Music\\Party\\2.mp3\r\n../Music/loose.mp3\r\nmissing.mp3\r\n".encode())
open(path("Lists/radio.pls"), "w").write("[playlist]\nFile1=http://example.org/live\nTitle1=Live\n")
open(path("Music/broken.mp3"), "wb").write(b"this is not music" * 50)
open(path("done"), "w").close()
