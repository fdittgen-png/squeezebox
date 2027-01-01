# Sound of the Squeezebox Radio

For the Touch see [touch.md](touch.md#sound).

**Path.** Decoder, resampler if needed, two seconds of queue, volume, loudspeaker processing, limiter, converter.
The processor (ARM926) has no floating point unit, so all of it is integer: 32 bit samples with 24 dB of headroom
and 64 bit products.

**Rates.** The converter (TLV320AIC3104) runs at 44.1 or 48 kHz. Sources of these rates and their multiples keep
their family, so CD material is never converted to 48 kHz.

**24 bit.** The original software sends 16 bit. The driver also accepts 24 bit, which is what `sbradio` uses.
If a board refuses, it falls back to 16 bit with dither. `--bits 16` forces that.

**Volume.** The original software multiplies samples, which costs resolution at low volume. `sbradio` uses the
converter's analogue control in half decibel steps, so the digital signal stays at full scale. The remainder of
each step is digital, which makes changes smooth.

**Loudspeaker.** The cabinet has a woofer and a tweeter, each with its own amplifier: the converter's right channel
drives the woofer, its left the tweeter. The original does the crossover and equalisation in a closed library.
Its response was measured from the outside with test signals, and these filters match it to 0.004 dB:

| Filter | Frequency | Q | Gain |
|---|---|---|---|
| High-pass | 51.4 Hz | 0.568 | |
| Peak | 81.8 Hz | 0.565 | +7.43 dB |
| Peak | 129.4 Hz | 0.685 | -6.04 dB |
| Peak | 4620 Hz | 2 | -4 dB |
| Peak | 9500 Hz | 2 | +4 dB |
| Crossover, Linkwitz-Riley 2nd order | 2000 Hz | 0.5 | tweeter inverted |

The original coefficients are fixed for 44.1 kHz, so at 48 kHz everything sits 9 % too high. Here they are calculated
for each rate. Instead of clipping, a look-ahead limiter per driver catches peaks. Headphones get stereo without
any of this.

**Equaliser.** Settings > Playback > Equaliser on the Radio: bass (shelf at 200 Hz), mids (peak at 900 Hz, Q 0.7) and treble
(shelf at 4 kHz), each in 1 dB steps from -6 to +6 dB. The filters sit before the loudspeaker processing and the
limiter, so the crossover still keeps bass away from the tweeter. With all three at 0 the samples pass unchanged and
the filters are not run. A change fades from the old filter to the new one over 512 frames, so the level does not
click. The screen draws the spectrum of what plays (an integer FFT of the last 512 frames, only while the screen is
shown) and the curve of the three filters, which is worked out from the same coefficients. Each stream start and
each drop starts with clean state.

**AirPlay.** The sender's clock is not the converter's. The queue is kept level by stretching single blocks by one
sample, spread over the block.
