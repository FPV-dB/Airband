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
- eight interchangeable terminal themes and four Australia-map modes;
- optional, conservative airport-level LiveATC links;
- a bitmap-derived ANSI Australia splash with state borders and Tasmania.

Airband never invokes `hackrf_transfer`, `rtl_*`, SoapySDR, or a transmit API.

## Startup

![Bitmap-derived ANSI Australia startup screen](docs/images/splash-ansi.png)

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

### Install from the private GitHub repository

With GitHub SSH access configured:

```sh
pipx install 'git+ssh://git@github.com/FPV-dB/Airband.git'
airband
```

Upgrade later with:

```sh
pipx upgrade australian-airband-sdr
```

### Install from a checkout

```sh
git clone git@github.com:FPV-dB/Airband.git
cd Airband
python3.13 -m venv .venv-uhf-milband
.venv-uhf-milband/bin/pip install .
.venv-uhf-milband/bin/airband
```

The macOS `Run UHF Milband YPED.command` launcher is portable and can also be
double-clicked after installation.

More detail: [Installation guide](docs/INSTALLATION.md).

## First run

```sh
airband
```

Useful direct invocations:

```sh
airband --device hackrf --freq 118.3M
airband --device rtlsdr --freq 126.25M
airband --channel 118.3M --channel 118.7M
airband --config UHF_Milband_YPED.toml.example
airband --list-audio-devices
```

Headless runs require explicit legal acknowledgement:

```sh
airband --device hackrf --freq 118.3M --headless --no-audio \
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
Theme, colour, animation, Unicode/ASCII and map preferences persist under
`~/.config/uhf_milband_yped/`.

## Australia map modes

The coastline and state borders are generated mechanically from a supplied
bitmap. Pillow is used only by the development generator; production ships
static terminal rows and does not need the source image.

![ANSI, Unicode and ASCII Australia map modes](docs/images/map-modes.png)

Options cycles through:

- `ANSI`: dark cyan land, cyan coastline and white state borders;
- `UNICODE`: terminal-background-safe half-block monochrome;
- `ASCII`: narrow-terminal fallback;
- `NONE`: disable the map.

The renderer selects pre-generated 48, 64, 80 or 96-column art without
stretching a lower-resolution asset at runtime.

## ERSA airport search

The bundled offline catalogue is authoritative for radio-channel display. Search
examples:

```text
SA
Adelaide
Edinburgh
YPED
ADL tower
ground
257.800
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

Copy `UHF_Milband_YPED.toml.example` and pass it with `--config`. Command-line
values override the file; saved appearance and external-service preferences are
loaded first.

See [Configuration reference](docs/CONFIGURATION.md).

## Development

```sh
python3.13 -m venv .venv-uhf-milband
.venv-uhf-milband/bin/pip install -e '.[dev]'
.venv-uhf-milband/bin/python -m pytest -q Tests
```

The PNG-to-terminal generator emits deterministic static constants:

```sh
python tools/generate_australia_ansi.py SOURCE.png \
  --output uhf_milband_yped/ui/australia_ansi.py \
  --widths 48 64 80 96 --preview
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
- [Architecture](docs/ARCHITECTURE.md)
- [Development](docs/DEVELOPMENT.md)
- [Legal and safety](docs/LEGAL_AND_SAFETY.md)
- [Security policy](SECURITY.md)

Documentation screenshots use the application’s actual renderers with
representative receiver values; they are not claims of live RF reception.
