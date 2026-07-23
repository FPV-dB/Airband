# Architecture

Airband is a receive-only streaming application with hardware, DSP, recording
and presentation kept separate.

## Receive-only boundary

`HackRFReceiver` opens `libhackrf` and binds RX initialization, RX start, RX
stop, gain and tuning calls. `RTLSDRReceiver` binds the corresponding
`librtlsdr` receive calls. There is no transmitter class, transmit callback,
TX buffer, transmit command, or transmit CLI option.

The legal acknowledgement is completed before either hardware receiver is
opened.

## Data flow

```text
USB SDR callback
    │ raw interleaved IQ
    ▼
bounded callback queue
    │ complex64 NumPy blocks
    ▼
per-channel frequency translation and filtering
    │
    ▼
DC blocker ─► AM magnitude envelope ─► DC/audio high-pass
    │
    ▼
6 kHz low-pass ─► rational resample to 48 kHz
    │
    ├──► adaptive noise-relative squelch
    │        ├──► PortAudio output
    │        └──► transmission recorder
    │
    └──► FFT, levels, counters and terminal UI
```

The hardware callback performs minimal work and places blocks in a bounded
queue. DSP is performed in the application loop so slow audio, filesystem or
terminal operations cannot block USB callback execution indefinitely.

## Components

### `Config`

Dataclass-based validated runtime configuration. TOML, saved UI preferences and
CLI overrides are merged in a defined order.

### `HackRFReceiver` and `RTLSDRReceiver`

Direct native-library wrappers. They normalize each device into a continuous
complex NumPy stream while preserving driver-specific gain and device-selection
controls.

### `Demodulator`

Per-channel DSP:

1. optional complex frequency translation;
2. channel filtering and decimation;
3. IQ DC removal;
4. magnitude envelope detection;
5. audio DC removal;
6. approximately 6 kHz voice filtering;
7. resampling to 48 kHz;
8. controlled AGC/normalization and clipping protection.

### `Squelch`

Learns a noise floor during calibration, calculates a relative opening
threshold and uses hysteresis plus hang time to avoid chatter. Closed output is
zero-valued audio rather than attenuated noise.

### `Recorder`

Maintains a pre-roll ring, starts on squelch open, finishes after close/hang and
atomically decides whether the WAV meets the minimum duration.

### `AudioOutput`

Owns the PortAudio stream and reports underflow counters without changing the
DSP pipeline.

### Receiver planner

Represents hardware bandwidth separately from requested channels. It groups
channels into the minimum number of contiguous usable windows and never reports
an unconnected window as monitored.

### `ConsoleUI`

Non-blocking keyboard input during reception, cooked line input during search,
terminal-state restoration, theme-polymorphic rendering, spectrum and signal
metrics.

### Terminal themes

Eight `MenuTheme` implementations share one interface. Business logic never
branches on theme names; the selected renderer draws headers, menus, dialogs,
tables and status bars.

### Australia renderer

The development generator processes land, coast and internal-border masks
separately, then emits static half-block variants. Production imports constants
only and has no Pillow dependency.

## External data boundaries

- ERSA JSON is the authoritative offline radio catalogue.
- LiveATC JSON is independently replaceable ICAO-level metadata.
- A frequency is never treated as proof of an Internet audio feed.
- Documentation screenshots are generated from renderer output, not live RF.

## Shutdown

Normal exit, `Esc`, `q`, SIGINT and exceptions converge on cleanup that closes
recorders, audio, hardware and terminal state. The cursor is restored even when
startup animation is interrupted.

