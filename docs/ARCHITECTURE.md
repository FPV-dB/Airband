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

This is a software boundary, not a claim that every supported physical radio is
incapable of transmission. HackRF One is half-duplex hardware; Airband binds
and calls only its receive functions.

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

## Concurrency and backpressure

- The native SDR callback converts interleaved bytes and enqueues bounded IQ
  blocks.
- The application loop owns channel DSP, squelch state and UI updates.
- PortAudio owns its playback callback and consumes already-produced audio.
- Recording follows squelch transitions and never controls the SDR callback.
- Counters expose dropped blocks and audio underflows instead of allowing
  unbounded memory growth.

This separation keeps callback work predictable, but cannot guarantee a
drop-free stream on an overloaded host.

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

### Startup renderer

The startup screen uses deterministic decorative ANSI/Unicode art around the
Airband title. It has a monochrome ASCII fallback and contains no geographic
map asset. Pillow is used only by the documentation screenshot tool, not by the
installed receiver.

### Wideband waterfall

`airband/waterfall/` is isolated from the AM audio pipeline:

```text
HackRF RX callback / synthetic IQ
              │
              ▼
bounded newest-block queue
              │
              ▼
DC removal → window → FFT → shift → dBFS
              │
              ▼
exact range crop → terminal-column resample
              │
              ├── robust noise / automatic scale / hold traces
              ├── sustained activity / occupancy / signal tracker
              └── persistence ring → batched ANSI renderer
```

The renderer has no hardware dependency. Demo and HackRF sources feed the same
processor and display state. Retunes clear stale FFT, smoothing, history and
frequency-mapped occupancy before rendering the new capture.

## External data boundaries

- ERSA JSON is the authoritative offline radio catalogue.
- LiveATC JSON is independently replaceable ICAO-level metadata.
- A frequency is never treated as proof of an Internet audio feed.
- Documentation screenshots are generated from renderer output, not live RF.

## Package layout

```text
airband/
├── app.py                 orchestration and interactive workflow
├── config.py              defaults, TOML and CLI validation
├── hackrf.py              libhackrf receive wrapper
├── rtlsdr.py              librtlsdr receive wrapper
├── dsp.py                 channel DSP and AM demodulation
├── squelch.py             adaptive threshold state machine
├── recorder.py            per-transmission WAV lifecycle
├── audio.py               PortAudio output
├── frequencies.py         ERSA catalogue search
├── liveatc.py             validated airport-level links
├── planner/               receiver-window planning
├── waterfall/             wideband FFT analysis and ANSI renderer
├── ui/                    console, splash and themes
└── data/                  bundled offline JSON catalogues
```

The top-level `airband.py` is a source-checkout entry point. Installed packages
expose the `airband` console command through `pyproject.toml`.

## Failure handling

Hardware, audio, DSP and recorder readiness are probed separately so startup
errors identify the failing component. Invalid configuration fails before
hardware is opened. Runtime cleanup is idempotent so partial startup failures
can still release resources.

## Shutdown

Normal exit, `Esc`, `q`, SIGINT and exceptions converge on cleanup that closes
recorders, audio, hardware and terminal state. The cursor is restored even when
startup animation is interrupted.
