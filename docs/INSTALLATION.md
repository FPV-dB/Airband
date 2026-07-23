# Installation

Airband supports macOS on Apple Silicon and uses native SDR and PortAudio
libraries. Python packages alone cannot provide the USB radio drivers.

## 1. Native dependencies

Install Homebrew if necessary, then:

```sh
brew install python@3.13 pipx portaudio
```

For HackRF One:

```sh
brew install hackrf
hackrf_info
```

For RTL-SDR:

```sh
brew install rtl-sdr
rtl_test -t
```

Only one SDR driver is required. Airband probes hardware only after the legal
acknowledgement.

## 2. Install the `airband` command

### Private GitHub over SSH

```sh
pipx install 'git+ssh://git@github.com/FPV-dB/Airband.git'
```

### Local checkout

```sh
git clone git@github.com:FPV-dB/Airband.git
cd Airband
python3.13 -m venv .venv-uhf-milband
.venv-uhf-milband/bin/pip install .
```

Launch:

```sh
airband
```

or, from the checkout:

```sh
.venv-uhf-milband/bin/airband
```

The included `.command` launcher first tries the installed `airband` command,
then the project virtual environment, then `python3`.

## 3. Verify without opening an SDR

```sh
airband --help
airband --list-audio-devices
```

The LiveATC metadata command also bypasses SDR startup:

```sh
airband liveatc YSSY
```

It may prompt before opening a browser, depending on Options.

## Upgrade and uninstall

```sh
pipx upgrade australian-airband-sdr
pipx uninstall australian-airband-sdr
```

Recordings and preferences are not removed automatically:

```text
./airband_recordings/
~/.config/uhf_milband_yped/
```

## Troubleshooting

### HackRF is not found

```sh
hackrf_info
system_profiler SPUSBDataType
```

Close SDR++, GQRX and other programs that may already own the USB device.

### RTL-SDR is not found

```sh
rtl_test -t
```

Close any other process using the dongle. Select the intended device with
`--device-index` when multiple dongles are connected.

### PortAudio error

```sh
brew reinstall portaudio
airband --list-audio-devices
```

Select an output by name or index with `--audio-device`. Use `--no-audio` only
for diagnostics.

### Intermittent audio

- Use a direct USB port or a powered, RF-quiet hub.
- Close CPU-intensive applications.
- Verify the antenna and signal strength.
- Increase squelch hang time for short dropouts.
- Remember that AM aviation transmissions are naturally intermittent.

### ANSI colour is unavailable

Airband respects `NO_COLOR` and automatically falls back when output is
redirected. Select Unicode or ASCII map mode under Options if the terminal does
not render 256-colour ANSI correctly.

