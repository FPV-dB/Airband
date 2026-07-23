# Configuration reference

Configuration is a TOML table named `[receiver]`.

```sh
cp airband.toml.example airband.toml
airband --config airband.toml
```

Command-line options override the file.

## Precedence

Airband merges configuration from lowest to highest priority:

1. built-in defaults;
2. saved appearance and external-service preferences;
3. the file passed with `--config`;
4. command-line arguments.

Interactive channel selection then updates the in-memory session. It does not
rewrite the supplied TOML file.

## Complete example

```toml
[receiver]
device_type = "hackrf"
frequency_hz = 120500000
channel_frequencies_hz = [120500000, 121700000]
lna_gain_db = 24
vga_gain_db = 30
amp_enabled = false
squelch_multiplier = 3.0
squelch_hang_seconds = 0.65
recording_enabled = true
recording_directory = "/Users/example/Airband Recordings"
boot_animation_enabled = true
menu_theme = "instrument"
colour_enabled = true
liveatc_enabled = true
liveatc_confirm_before_open = true
```

TOML frequencies are integer hertz. CLI frequencies accept hertz or `k`, `M`
and `G` suffixes, such as `120.5M`.

## Receiver and hardware

| Key | Default | Meaning |
|---|---:|---|
| `device_type` | prompt | `hackrf` or `rtlsdr` |
| `device_index` | `0` | RTL-SDR index |
| `frequency_hz` | `118300000` | Primary AM channel |
| `channel_frequencies_hz` | empty | Frequencies submitted to the planner |
| `channel_descriptions` | empty | Optional labels parallel to selected frequencies |
| `sample_rate` | `2000000` | Fixed SDR acquisition rate |
| `frequency_step_hz` | `25000` | Arrow-key tuning step |
| `lna_gain_db` | `24` | HackRF LNA gain, 0–40 in 8 dB steps |
| `vga_gain_db` | `30` | HackRF VGA gain, 0–62 in 2 dB steps |
| `rtl_gain_tenths_db` | automatic | RTL-SDR manual tuner gain |
| `amp_enabled` | `false` | HackRF RF amplifier |
| `serial` | unset | HackRF serial selector |

The HackRF amplifier can increase overload and noise. It is disabled by
default.

The fixed 2 MS/s sample rate and conservative receiver-window planner are part
of the current DSP design. A different numeric value is rejected rather than
silently producing invalid filtering.

## DSP and squelch

| Key | Default | Meaning |
|---|---:|---|
| `audio_rate` | `48000` | PortAudio and WAV sample rate |
| `audio_cutoff_hz` | `6000` | AM voice low-pass cutoff |
| `channel_cutoff_hz` | `12000` | Complex channel filter cutoff |
| `squelch_multiplier` | `3.0` | Noise-relative opening threshold |
| `squelch_hysteresis_db` | `2.5` | Anti-chatter hysteresis |
| `squelch_hang_seconds` | `0.65` | Hold time after signal falls |
| `squelch_calibration_seconds` | `1.5` | Initial noise learning period |

## Audio and buffering

| Key | Default | Meaning |
|---|---:|---|
| `audio_device` | system default | Output name or index |
| `audio_blocksize` | `2400` | 50 ms at 48 kHz |
| `queue_blocks` | `12` | Bounded IQ queue capacity |
| `no_audio` | `false` | Disable PortAudio output |
| `duration_seconds` | unset | Automatic stop for diagnostics |
| `headless` | `false` | Disable interactive UI |

## Recording

| Key | Default | Meaning |
|---|---:|---|
| `recording_enabled` | `true` | Arm automatic recording |
| `recording_directory` | `airband_recordings` | WAV output directory |
| `minimum_recording_seconds` | `0.25` | Delete shorter captures |
| `preroll_seconds` | `0.15` | Audio retained before squelch opens |

## Terminal UI

| Key | Default | Values |
|---|---|---|
| `boot_animation_enabled` | `true` | boolean |
| `boot_style` | `avionics` | `avionics`, `spectrum`, `waterfall`, `minimal` |
| `boot_duration` | `2.5` | seconds |
| `ascii_only` | `false` | boolean |
| `menu_theme` | `instrument` | see below |
| `colour_enabled` | `true` | boolean |

Theme keys:

```text
instrument  departure  crt  glass  minimal  bbs  modern  compact
```

## External services

| Key | Default | Meaning |
|---|---:|---|
| `liveatc_enabled` | `true` | Enable airport-level metadata |
| `liveatc_show_unverified` | `false` | Expose candidate search links |
| `liveatc_confirm_before_open` | `true` | Prompt before browser launch |

`liveatc_icao` is runtime state for the currently selected single airport and
normally should not be set manually.

## Legal and logging

| Key | Default | Meaning |
|---|---:|---|
| `legal_accepted` | `false` | Non-interactive acknowledgement |
| `log_level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

Prefer the CLI flag `--accept-legal` for explicit headless runs.

## Command-line reference

```text
airband [FREQUENCY]
--device {hackrf,rtlsdr}
--device-index N
--freq 120.5M
--channel 121.7M            repeatable
--lna-gain DB
--vga-gain DB
--rtl-gain DB
--amp / --no-amp
--squelch MULTIPLIER
--hang SECONDS
--record / --no-record
--recordings DIRECTORY
--audio-device NAME
--no-audio
--boot-animation / --no-boot-animation
--boot-style STYLE
--boot-duration SECONDS
--ascii-only
--menu-theme THEME
--colour / --no-colour
--headless
--duration SECONDS
--accept-legal
--list-audio-devices
--config FILE
--serial SERIAL
--log-level {DEBUG,INFO,WARNING,ERROR}
```

Boolean options created as pairs include:

```text
--amp / --no-amp
--record / --no-record
--boot-animation / --no-boot-animation
--colour / --no-colour
```

The positional `FREQUENCY` and `--freq` both set the primary frequency. Avoid
supplying both in the same command.

## Validated ranges

| Setting | Accepted value |
|---|---|
| Frequency | 1 MHz to 6 GHz |
| Selected channels | at most 20 |
| HackRF LNA gain | 0–40 dB in 8 dB steps |
| HackRF VGA gain | 0–62 dB in 2 dB steps |
| Squelch multiplier | greater than 1 |
| Boot duration | zero or greater |
| LiveATC ICAO | four uppercase ASCII letters/digits |

Unknown TOML keys are rejected. This catches misspellings rather than silently
running with an unintended default.

## Saved preference files

Options writes only user-interface and external-service preferences:

```text
~/.config/airband/appearance.toml
~/.config/airband/external_services.toml
```

Receiver gain, channels and recording paths are not automatically persisted.
Use a deliberate TOML file for repeatable receiver configuration.

## Headless diagnostic example

```sh
airband --device hackrf --freq 120.5M \
  --headless --no-audio --no-record \
  --duration 10 --accept-legal --log-level DEBUG
```

`--accept-legal` records acknowledgement for that invocation only; it does not
certify the software or make it appropriate for operational aviation use.
