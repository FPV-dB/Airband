# User guide

## A complete first session

1. Connect one supported SDR and an aviation-band receive antenna.
2. Close other SDR software.
3. Run `airband`.
4. Accept the receive-only notice with `Y`.
5. Choose HackRF One or RTL-SDR.
6. Search for `Sydney`, `YSSY`, or `Sydney tower`.
7. Enter the number beside the desired channel.
8. Review the planned 2 MHz receiver window and start listening.
9. Press `Esc` to stop the receive stream cleanly.

The airport catalogue works offline. Opening an optional LiveATC page requires
Internet access and is a separate action.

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

When several RTL-SDR devices are connected, use `--device-index`. For a
specific HackRF, use `--serial`. Device selection does not bypass the hardware
probe.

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

Only select services you intend to monitor. The planner will explain if the
frequencies cannot fit in one receiver window.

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

### Reading the plan

- **Span** is the distance between the lowest and highest selected channel.
- **Usable bandwidth** is the conservative in-band portion of the 2 MS/s
  capture after edge allowance.
- **Utilization** shows how much of that usable span the group occupies.
- **Required SDRs** is the number of independently connected devices needed to
  receive every planned window at the same time.

With one SDR, choose the window containing the services most useful to you.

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

### Keyboard controls

| Key | Result |
|---|---|
| `↑` / `↓` | Shift all active channels by one 25 kHz step |
| `[` / `-` | Lower the squelch multiplier |
| `]` / `+` | Raise the squelch multiplier |
| `r` | Arm or disarm automatic recording |
| `m` | Search for another ERSA channel |
| `L` | Offer the eligible airport-level LiveATC page |
| `o` | Open Options |
| `Esc` | Stop listening |
| `q` | Quit |

Arrow-key tuning shifts the whole active group. It does not widen the SDR
window.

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

The default directory is `airband_recordings` under the current working
directory. Use `--recordings /absolute/path` or the TOML setting
`recording_directory` when launching from different directories. A WAV file is
not proof that the captured audio is complete, correctly identified, or
operationally current.

## Options

Press `o` from device selection, airport search, channel selection, receiver
planning, runtime channel search, or the live dashboard.

### Appearance

- Menu Style
- Colour Theme
- Animations
- Unicode / ASCII
- Preview Theme
- Squelch settings

### Squelch settings

Options → Squelch settings exposes:

- **Threshold multiplier** (`1.05`–`100`): lower values open more easily;
  higher values require a stronger signal and are quieter.
- **Hang time** (`0`–`10` seconds): keeps the channel open across short gaps
  in speech.

Changes apply immediately to every active channel. The `[`/`-` and `]`/`+`
shortcuts continue to adjust the same threshold multiplier from the live
dashboard.

### External services

- LiveATC integration
- Show unverified links
- Confirm before opening

Preferences persist under:

```text
~/.config/airband/appearance.toml
~/.config/airband/external_services.toml
```

## LiveATC

LiveATC metadata is keyed by airport ICAO, never copied onto every ERSA
frequency. `[L]` is available only for a confirmed or explicitly enabled
unverified airport search.

An airport feed may combine services, omit ERSA frequencies, be delayed, or be
offline. Airband never labels the external link “Listen to this frequency.”

CLI-only lookup examples:

```sh
airband liveatc YSSY
airband airport YSSY --liveatc
```

These commands inspect airport-level metadata without opening an SDR.

## Stopping safely

Press `Esc` while listening. Airband stops the receive loop, closes recordings,
audio and USB resources, restores terminal state and returns control to the
shell.

Control-C is also handled, but `Esc` is preferred during normal interactive
use. If the terminal cursor or echo is left in an unusual state after a forced
process kill, run `reset`.

## Where Airband stores data

| Data | Default location |
|---|---|
| Recordings | `./airband_recordings/` |
| Appearance | `~/.config/airband/appearance.toml` |
| External-service preferences | `~/.config/airband/external_services.toml` |
| Frequency and LiveATC catalogues | bundled read-only package data |

See [configuration](CONFIGURATION.md) for every setting and
[troubleshooting](TROUBLESHOOTING.md) for common failure modes.
