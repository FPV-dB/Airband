# Airband

Professional receive-only Australian AM airband monitoring in a native terminal
interface.

![Airband live receiver dashboard](docs/images/receiver-dashboard.png)

> [!CAUTION]
> Airband is **receive only** and contains no transmit path. It is provided for
> education and radio experimentation. It **must not be used for aviation
> operations in any form**, including navigation, flight planning, traffic
> separation, safety decisions, or operational monitoring. It is not certified
> aviation equipment and must never be relied upon for safety of life.

## What it does

Airband turns a HackRF One or RTL-SDR into a low-latency AM aviation receiver
with:

- direct, RX-only `libhackrf` and `librtlsdr` streaming through `ctypes`;
- 2 MS/s IQ acquisition, DC removal, AM envelope detection and 6 kHz voice
  filtering;
- 48 kHz live PortAudio output with adaptive squelch and hang time;
- automatic per-transmission WAV recording with pre-roll and short-file
  cleanup;
- an offline Australian ERSA catalogue with 1,272 VHF/UHF AM channel records;
- state, city/town, aerodrome, ICAO/IATA, service and frequency search;
- simultaneous in-band channel demodulation and a receiver-window planner;
- eight interchangeable terminal themes;
- optional, conservative airport-level LiveATC links;
- an interactive HackRF wideband FFT waterfall with synthetic demo mode;
- a wideband RF event scanner with channel-plan import and WAV/MP3 recording;
- a terminal-native decorative ANSI startup splash.

Airband never invokes `hackrf_transfer`, `rtl_*`, SoapySDR, or a transmit API.

## Wideband waterfall

![Airband interactive HackRF waterfall](docs/images/waterfall-demo.png)

Run the complete processing and rendering path without hardware:

```sh
airband waterfall --demo \
  --waterfall-start 118M --waterfall-end 137M
```

Run it with HackRF One:

```sh
airband waterfall \
  --waterfall-start 118M --waterfall-end 137M \
  --sample-rate 20M --fft-size 4096 --refresh-rate 15 \
  --lna-gain 24 --vga-gain 20 \
  --markers examples/sydney-markers.json
```

The waterfall provides automatic noise-relative scaling, peak/average/min/max
traces, sustained activity detection, session occupancy, a busy-frequency
view, peak persistence, frequency markers, four palettes, monochrome and
true-colour modes, and a `T` signal tracker reporting relative power, SNR,
bandwidth, age and drift. Measurements are uncalibrated dBFS/relative dB—not
invented dBm or RSSI.

The 19 MHz aviation span occupies 95% of a 20 MS/s nominal capture. Airband
shows a warning because HackRF filter and FFT edge response are less reliable
near the capture boundaries. It never silently labels frequencies outside the
captured spectrum.

Full controls, analysis details and RF troubleshooting:
[Waterfall guide](docs/WATERFALL.md).

## RF event scanner

Airband 1.2 adds a self-contained wideband signal-event scanner:

```sh
airband rfscan --demo --start 144M --end 150M --no-record

airband rfscan \
  --start 118M --end 125M --sample-rate 8M \
  --channels examples/rfscan-channels.csv \
  --audio-format wav
```

It detects and tracks simultaneous wideband activity, extracts modulation and
signal features, and conservatively classifies voice-like AM/NFM, two-level
FSK, POCSAG candidates, tones, DTMF, carriers, and unknown events. Known
frequency plans can be imported from JSON or CSV. Completed events can archive
metadata, spectrum CSV, a waterfall slice, bounded raw IQ, and demodulated WAV
or MP3 audio. MP3 encoding uses FFmpeg.

Classification and decoding are deliberately separate: Airband does not claim
that a protocol message was decoded merely because its RF features look
similar. See the [RF Event Scanner guide](docs/RF_EVENT_SCANNER.md).

## Supported hardware

| Hardware | Receive path | Device selection | Notes |
|---|---|---|---|
| HackRF One | Direct `libhackrf` callback | serial number | 2 MS/s, configurable LNA/VGA gain, RF amp off by default |
| RTL-SDR | Direct `librtlsdr` async callback | device index | 2 MS/s, automatic or manual tuner gain |

![HackRF One radio](docs/images/hackrf-one.jpg)

*HackRF One photograph by
[fd0](https://github.com/fd0/hackrf-one-pictures), dedicated to the public
domain. See the
[official HackRF One product page](https://greatscottgadgets.com/hackrf/one/)
for current hardware information.*

An aviation-band antenna and a data-capable USB cable are required. Airband
does not configure antenna-port bias power and does not provide a transmit
control.

## Startup

![Decorative ANSI Airband startup screen](docs/images/splash-ansi.png)

The startup sequence is deliberately explicit:

1. render the optional terminal splash;
2. require the legal acknowledgement;
3. choose HackRF One or RTL-SDR;
4. search the bundled ERSA database and select one or more channels;
5. plan compatible 2 MHz receiver windows;
6. probe real hardware, DSP, audio and recording status;
7. start continuous receive-only IQ streaming.

Press lowercase `o` from any interactive screen after the disclaimer to open
Options.

## Install

### macOS prerequisites

Apple Silicon:

```sh
brew install hackrf rtl-sdr portaudio python@3.13 pipx
```

Only the driver for hardware you intend to use is required.

### Install directly from GitHub

With GitHub SSH access configured:

```sh
pipx install 'git+ssh://git@github.com/FPV-dB/Airband.git'
airband
```

For a public HTTPS checkout:

```sh
pipx install 'git+https://github.com/FPV-dB/Airband.git'
```

Upgrade later with:

```sh
pipx upgrade airband-sdr
```

### Install from a checkout

```sh
git clone git@github.com:FPV-dB/Airband.git
cd Airband
python3.13 -m venv .venv-airband
.venv-airband/bin/pip install .
.venv-airband/bin/airband
```

The macOS `Run Airband.command` launcher is portable and can also be
double-clicked after installation.

More detail: [Installation guide](docs/INSTALLATION.md).

### Confirm the hardware before first launch

```sh
hackrf_info       # HackRF One
rtl_test -t       # RTL-SDR; stop the test after detection
airband --list-audio-devices
```

Only run the command for the SDR you own. Close SDR++, GQRX and other receiver
software first, because one process normally owns the USB device at a time.

## First run

```sh
airband
```

Useful direct invocations:

```sh
airband --device hackrf --freq 120.5M
airband --device rtlsdr --freq 121.7M
airband --channel 120.5M --channel 121.7M
airband --config airband.toml.example
airband --list-audio-devices
```

Headless runs require explicit legal acknowledgement:

```sh
airband --device hackrf --freq 120.5M --headless --no-audio \
  --duration 10 --accept-legal
```

## Terminal themes

The Options screen can switch themes immediately without changing receiver
state, shortcuts, data, or workflows.

![All eight Airband terminal themes](docs/images/theme-gallery.png)

| Theme | Character |
|---|---|
| [Instrument Panel](docs/images/theme-instrument.png) | Cyan laboratory receiver; default |
| [Airport Departure Board](docs/images/theme-departure.png) | Uppercase amber FIDS layout |
| [Retro CRT](docs/images/theme-crt.png) | Restrained monochrome green terminal |
| [Aviation Glass Cockpit](docs/images/theme-glass.png) | Blue/cyan modern avionics |
| [Minimal](docs/images/theme-minimal.png) | Borderless, quiet and SSH-friendly |
| [BBS Classic](docs/images/theme-bbs.png) | Double-line ANSI presentation |
| [Modern Rich](docs/images/theme-modern.png) | Subtle panels and generous spacing |
| [Compact](docs/images/theme-compact.png) | Dense layout for narrow terminals |

Open `o` → `Menu Style`, preview a theme, and apply it without restarting.
Theme, colour, animation and Unicode/ASCII preferences persist under
`~/.config/airband/`.

Open `o` → `Squelch settings` to edit the threshold multiplier and hang time.
Changes apply immediately to all active channels.

## ERSA airport search

The bundled offline catalogue is authoritative for radio-channel display. Search
examples:

```text
NSW
Sydney
Sydney/Kingsford Smith
YSSY
SYD tower
ground
120.500
```

Multiple results can be selected with comma-separated numbers:

```text
Select one or more channel numbers: 1, 6, 9
```

The source ERSA edition and optional LiveATC metadata are independent datasets.
See [User guide](docs/USER_GUIDE.md).

## Simultaneous channels

One SDR captures one contiguous 2 MHz IQ window. Airband conservatively treats
approximately 1.6 MHz as usable after filter-edge allowance.

- Multiple channels inside one usable window are demodulated in-process.
- Widely separated channels are divided into receiver windows.
- One connected SDR can monitor one planned window at a time.
- More simultaneous windows require more independently connected SDR devices.
- Airband accepts up to 20 channels for planning; that is not a claim that one
  SDR can receive 20 arbitrary frequencies.

## LiveATC integration

LiveATC support is airport-level only. Airband never claims that a LiveATC feed
matches the currently selected ERSA frequency.

- confirmed airport pages can show `[L] Open airport feeds`;
- unverified airport-search links are hidden by default;
- every URL is checked for HTTPS, an exact LiveATC hostname, `/search/` path and
  a matching four-character ICAO before opening;
- browser confirmation is enabled by default;
- ERSA data is never modified by LiveATC metadata updates.

CLI examples:

```sh
airband liveatc YSSY
airband airport YSSY --liveatc
```

## Keyboard controls

| Key | Action |
|---|---|
| `↑` / `↓` | Tune all active channels by 25 kHz |
| `[` / `-` | Lower squelch multiplier |
| `]` / `+` | Raise squelch multiplier |
| `r` | Toggle automatic recording |
| `m` | Open ERSA channel search |
| `L` | Open eligible airport-level LiveATC page |
| `o` | Open Options from any post-disclaimer screen |
| `Esc` | Stop listening and close the receive stream |
| `q` | Quit |

## Recording

Each squelch-open transmission can be saved as a separate 48 kHz mono WAV:

- timestamped filenames;
- configurable output directory;
- configurable pre-roll;
- configurable hang time;
- recordings shorter than 250 ms removed by default;
- recording can be disabled globally or toggled with `r`.

The default output is `./airband_recordings/`, relative to the directory from
which Airband was launched. Set an absolute path with `--recordings` if you
want a predictable location.

## Known limitations

- The main receiver monitors AM voice; the waterfall is a wideband analysis
  view and does not demodulate or play audio.
- One SDR can receive only one planned contiguous window at a time.
- Signal levels are relative dBFS, not calibrated field strength or dBm.
- The bundled ERSA snapshot can become stale; verify operational information
  through official aviation sources.
- Consumer SDRs, USB buses and audio stacks can drop samples.
- LiveATC is an optional third-party airport directory, not a channel match.

## Architecture

```text
Native SDR callback
        │
        ▼
bounded IQ queue ──► channelizer / frequency offsets
        │
        ▼
DC removal ─► AM envelope ─► voice LPF ─► resample 48 kHz
        │
        ├──► adaptive squelch ─► PortAudio
        ├──► per-transmission WAV recorder
        └──► FFT / signal metrics / terminal UI
```

Core responsibilities are separated across `HackRFReceiver`, `RTLSDRReceiver`,
`Demodulator`, `Squelch`, `Recorder`, `AudioOutput`, `ConsoleUI`, `Config`, and
the receiver planner. See [Architecture](docs/ARCHITECTURE.md).

## Configuration

Copy `airband.toml.example` and pass it with `--config`. Command-line
values override the file; saved appearance and external-service preferences are
loaded first.

See [Configuration reference](docs/CONFIGURATION.md).

## Development

```sh
python3.13 -m venv .venv-airband
.venv-airband/bin/pip install -e '.[dev]'
.venv-airband/bin/python -m pytest -q Tests
```

Documentation screenshots are reproducible from real renderer output:

```sh
python tools/render_documentation_screenshots.py
```

See [Development guide](docs/DEVELOPMENT.md).

## Documentation

- [Installation](docs/INSTALLATION.md)
- [User guide](docs/USER_GUIDE.md)
- [Configuration](docs/CONFIGURATION.md)
- [Wideband waterfall](docs/WATERFALL.md)
- [RF event scanner](docs/RF_EVENT_SCANNER.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Development](docs/DEVELOPMENT.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Legal and safety](docs/LEGAL_AND_SAFETY.md)
- [Security policy](SECURITY.md)

Documentation screenshots use the application’s actual renderers with
representative receiver values; they are not claims of live RF reception.
