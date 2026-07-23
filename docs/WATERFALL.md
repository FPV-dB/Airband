# Wideband waterfall and RF analysis

Airband’s waterfall is an interactive, receive-only HackRF spectrum analysis
view. The FFT, scaling, activity, tracking and ANSI renderer are reusable and
hardware-independent; `--demo` feeds synthetic IQ through exactly the same
path.

It does not demodulate audio and is not certified or calibrated test equipment.

## Start with synthetic signals

```sh
airband waterfall --demo \
  --waterfall-start 118M \
  --waterfall-end 137M
```

The demo includes a realistic noise floor, fixed carriers, intermittent
AM-like bursts, different strengths and a drifting carrier. It is the quickest
way to learn the controls without occupying a USB radio.

## Use HackRF One

Close every other SDR program, connect an appropriate receive antenna, and run:

```sh
airband waterfall \
  --waterfall-start 118M \
  --waterfall-end 137M \
  --sample-rate 20M \
  --fft-size 4096 \
  --refresh-rate 15 \
  --lna-gain 24 \
  --vga-gain 20 \
  --markers examples/sydney-markers.json
```

Interactive runs request the receive-only acknowledgement before opening
HackRF. Explicit non-interactive diagnostics require `--accept-legal`.
Airband never enables the RF amplifier or antenna-port power in waterfall
mode, and the `libhackrf` wrapper contains no transmit binding.

## Frequency span and sample rate

The requested centre is:

```text
start + ((end - start) / 2)
```

Airband chooses a sample rate that can contain the requested span, between
2 and 20 MS/s. `--sample-rate` overrides that choice but is rejected if it
cannot contain the complete displayed range.

Nominal capture bandwidth is not uniformly usable bandwidth. The full
118–137 MHz range is 19 MHz wide and therefore occupies 95% of a 20 MS/s
capture. Airband permits it because every labelled frequency is inside the
nominal capture, but warns that filter and FFT edge response may be degraded.
For measurements near an edge, shift or zoom so the signal is closer to the
capture centre.

## Processing

Each displayed row uses:

1. the newest bounded IQ block;
2. optional complex DC-offset removal;
3. Hann, Hamming, Blackman, Kaiser or flat-top window;
4. FFT and FFT shift;
5. logarithmic dBFS power;
6. exact start/end cropping;
7. terminal-column resampling;
8. exponential averaging;
9. robust noise-floor and intensity scaling;
10. optional decaying peak persistence.

The terminal is the final resolution. Thousands of FFT bins are not rendered
as thousands of invisible terminal cells.

## Analysis features

- estimated noise floor using a robust percentile;
- current peak and automatic peak-frequency estimate;
- average, maximum-hold and minimum-hold traces;
- relative SNR;
- sustained-region activity detection;
- transmission/activity counter;
- per-column session occupancy percentage;
- busy-frequency overlay;
- last active frequency;
- decaying peak persistence;
- signal tracking with frequency, dBFS, SNR, occupied width, age and drift.

HackRF samples are not calibrated field-strength measurements. Airband labels
power as dBFS or relative dB. It does not claim calibrated dBm, RSSI, receiver
noise figure or Doppler velocity.

### Signal tracker

Press `T` to track the strongest current spectral peak. The tracker searches a
local region on every frame and reports:

```text
TRACK 126.700021 MHz · -53.0 dBFS · SNR 29.0 dB
BW 8.7 kHz · AGE 102.0s · DRIFT +31 Hz
```

Press `T` again to stop. Tracking is a local spectral estimate, not a claim
about the signal’s source, identity or contents.

### Occupancy

Press `b` for the three busiest terminal-frequency columns observed in the
current session. Occupancy is the percentage of rendered frames with sustained
energy above the noise-relative threshold. It resets when a retune changes the
frequency-to-column mapping; it is not yet a persistent 24-hour database.

## Controls

| Key | Action |
|---|---|
| `q` / `Esc` | Quit and restore the terminal |
| `Space` / `p` | Pause or resume history |
| `←` / `→` | Shift the displayed range; retune when needed |
| `+` / `=` | Zoom in |
| `-` | Zoom out, limited to captured bandwidth |
| `g` / `G` | Decrease/increase VGA gain by 2 dB |
| `l` / `L` | Decrease/increase LNA gain by 8 dB |
| `a` | Toggle automatic/manual intensity scaling |
| `c` | Toggle colour/monochrome |
| `m` | Toggle marker labels |
| `r` | Reset view, gains, scaling and analysis |
| `T` | Start/stop strongest-signal tracking |
| `b` | Toggle session busy-frequency/occupancy view |
| `h` / `?` | Toggle compact help |

Retuning clears stale FFT smoothing and history before the new frequency map is
drawn. Zooming inside the existing capture does not retune.

## Options

```text
--sample-rate 20M
--fft-size 4096
--refresh-rate 15
--window hann|hamming|blackman|kaiser|flattop
--averaging 0.65
--persistence 8
--no-persistence
--auto-scale / --no-auto-scale
--minimum-db -90
--maximum-db -25
--activity-threshold 8
--palette viridis|fire|ice|classic
--colour / --no-colour
--true-colour
--reverse
--dc-removal / --no-dc-removal
```

## Frequency markers

Markers are configuration, never hard-coded into the generic processor:

```json
{
  "markers": [
    {
      "frequency": 120500000,
      "label": "TWR1",
      "description": "Example aviation channel",
      "colour": "cyan"
    }
  ]
}
```

Labels are limited to 16 characters. Colours are `red`, `green`, `yellow`,
`blue`, `magenta`, `cyan`, or `white`. See
[`examples/sydney-markers.json`](../examples/sydney-markers.json).

## Aviation reception

VHF aviation reception is generally line-of-sight. Aircraft at altitude may be
audible much farther away than an airport ground or tower transmitter. Silence
does not prove a receiver fault, and spectral activity does not identify what a
signal contains.

Monitoring radio traffic does not replace visual observation, official
aviation information, airspace checks, CASA requirements, or any other required
drone or aviation safety procedure.

## Troubleshooting

### Blank or nearly uniform display

- Run `--demo` to separate rendering from hardware.
- Confirm `hackrf_info` detects the radio.
- Close other SDR applications.
- Verify start/end and sample rate.
- Increase LNA or VGA gradually.
- Use `a` to reset automatic scaling.
- Confirm the antenna is connected to the port labelled **ANTENNA**.

### Excessive noise or a raised floor

- Reduce VGA first, then LNA.
- Keep the HackRF RF amplifier disabled.
- Move the antenna and HackRF away from the computer, display and USB hub.
- Use a shielded, data-capable USB cable.

### Overload or broad false signals

HackRF’s wideband front end can overload before a signal appears visually
clipped. Try:

- lower gain;
- a VHF aviation-band band-pass filter;
- an FM broadcast-band rejection filter;
- better antenna placement;
- a narrower displayed/captured span.

Strong local FM broadcast signals are a common cause of apparent airband noise
and intermodulation.

### Slow display or dropped blocks

- Reduce `--refresh-rate`;
- reduce `--fft-size`;
- reduce terminal size;
- disable true colour;
- close CPU-intensive programs.

The HackRF callback uses a bounded newest-data queue. A slow renderer may drop
old blocks, but memory use will not grow without bound.

## Current limitations

- Real capture is HackRF-only; RTL-SDR remains available in the AM receiver.
- Maximum nominal capture is 20 MS/s.
- Edge response is degraded for very wide spans.
- Waterfall mode does not demodulate audio.
- Occupancy is session-only and resets on retune.
- Raw IQ recording, replay, CSV/JSON logs, PNG snapshots, dual cursors,
  histogram/constellation views and long-term heat-map persistence are not yet
  implemented.
