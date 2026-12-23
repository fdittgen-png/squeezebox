"""Checks that a raw recording (stereo, 24 in 32 bit, 44.1 kHz) holds a clean tone: tone.py FILE HZ"""
import array
import math
import sys

a = array.array("i", open(sys.argv[1], "rb").read())[1::2]  # woofer channel
hz, n = int(sys.argv[2]), 44100
first = next((i for i, v in enumerate(a) if abs(v) > 100000), len(a))
x = a[first + n:first + 2 * n]  # the second second after the sound began
if len(x) < n:
    sys.exit("too little sound")
c = sum(v * math.cos(2 * math.pi * hz * i / n) for i, v in enumerate(x)) * 2 / n
s = sum(v * math.sin(2 * math.pi * hz * i / n) for i, v in enumerate(x)) * 2 / n
rest = sum((v - c * math.cos(2 * math.pi * hz * i / n) - s * math.sin(2 * math.pi * hz * i / n)) ** 2 for i, v in enumerate(x)) / n
db = 10 * math.log10(rest / ((c * c + s * s) / 2 + 1e-9) + 1e-20)
print("%d Hz, everything else %.0f dB" % (hz, db))
sys.exit(db > -70)
