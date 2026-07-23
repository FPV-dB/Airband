# User guide

## Legal acknowledgement

The first interactive screen after the splash requires an exact `Y`.
Declining exits before SDR hardware is opened. This acknowledgement does not
make the receiver suitable for aviation use.

## Device selection

Choose:

```text
1. HackRF One
2. RTL-SDR
```

The `--device` option skips this prompt.

## Finding channels

The ERSA browser accepts:

- state abbreviation or full state name;
- city or town;
- aerodrome name;
- ICAO or IATA;
- service, such as Tower, Ground, ATIS or Approach;
- frequency.

Examples:

```text
NSW tower
Sydney
Sydney/Kingsford Smith
YSSY
SYD ground
120.500
```

Select several results with commas:

```text
1, 6, 9
```

Press `o` at any prompt after the disclaimer to open Options. The current
workflow is redrawn when Options closes.

## Receiver planner

HackRF and RTL-SDR acquire one contiguous IQ window per connected device. The
planner:

1. sorts selected frequencies;
2. groups compatible frequencies into usable receiver windows;
3. displays total span and per-window utilization;
4. reports how many SDRs the full selection requires;
5. recommends the best window for one connected SDR.

Choosing a receiver window does not pretend that the other windows are being
received.

## Live receiver

The dashboard displays:

- center frequency and AM mode;
- connected device and sample rate;
- signal level and learned noise floor in dBFS;
- squelch threshold and state;
- signal meter and live FFT;
- recording state and transmission duration;
- USB drops, audio underflows and CPU estimate;
- active channel states.

HackRF One does not provide a calibrated RSSI value. Airband therefore reports
dBFS rather than misleadingly labelling it dBm.

## Adaptive squelch

At startup the squelch calibrates against the measured noise floor.

- A higher multiplier requires a stronger signal and is quieter.
- A lower multiplier opens more easily.
- Hysteresis prevents rapid open/close chatter.
- Hang time keeps short speech gaps from clipping a transmission.
- Closed squelch outputs complete digital silence.

Controls:

```text
[ or -    lower multiplier
] or +    raise multiplier
```

## Recording

When enabled, each squelch-open period becomes one timestamped mono WAV.
Pre-roll retains the beginning of speech; hang time retains short pauses.
Files shorter than the configured minimum are removed.

Press `r` to arm or disable recording without restarting.

## Options

Press `o` from device selection, airport search, channel selection, receiver
planning, runtime channel search, or the live dashboard.

### Appearance

- Menu Style
- Colour Theme
- Animations
- Unicode / ASCII
- Preview Theme
- Australia map mode

### External services

- LiveATC integration
- Show unverified links
- Confirm before opening

Preferences persist under:

```text
~/.config/uhf_milband_yped/appearance.toml
~/.config/uhf_milband_yped/external_services.toml
```

## LiveATC

LiveATC metadata is keyed by airport ICAO, never copied onto every ERSA
frequency. `[L]` is available only for a confirmed or explicitly enabled
unverified airport search.

An airport feed may combine services, omit ERSA frequencies, be delayed, or be
offline. Airband never labels the external link “Listen to this frequency.”

## Stopping safely

Press `Esc` while listening. Airband stops the receive loop, closes recordings,
audio and USB resources, restores terminal state and returns control to the
shell.
