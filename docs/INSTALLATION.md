# Installation guide

Airband supports macOS on Apple Silicon and uses native SDR and PortAudio
libraries. Python packages alone cannot provide the USB radio drivers.

## Requirements

- macOS on Apple Silicon;
- Python 3.11 or newer;
- HackRF One or RTL-SDR and a suitable receive antenna;
- a data-capable USB cable or powered hub;
- a terminal with at least 48 columns;
- an audio output device, unless `--no-audio` is used.

Airband has a receive-only implementation, but HackRF One itself is
transmit-capable hardware. Connect only equipment and antennas appropriate for
your lawful receive setup.

## 1. Install native dependencies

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

### Recommended: isolated `pipx` install

The repository is public, so no GitHub login is required:

```sh
pipx install 'git+https://github.com/FPV-dB/Airband.git'
```

If you already use GitHub SSH:

```sh
pipx install 'git+ssh://git@github.com/FPV-dB/Airband.git'
```

### Local checkout

```sh
git clone git@github.com:FPV-dB/Airband.git
cd Airband
python3.13 -m venv .venv-airband
.venv-airband/bin/python -m pip install --upgrade pip
.venv-airband/bin/pip install .
```

Launch:

```sh
airband
```

or, from the checkout:

```sh
.venv-airband/bin/airband
```

The included `.command` launcher first tries the installed `airband` command,
then the project virtual environment, then `python3`.

## 3. Verify the installation

```sh
airband --help
airband --list-audio-devices
```

Confirm the native driver sees your radio:

```sh
hackrf_info
```

or:

```sh
rtl_test -t
```

`rtl_test` may continue reading samples after detecting the device; press
Control-C once detection is confirmed.

Verify the waterfall without opening hardware:

```sh
airband waterfall --demo --waterfall-start 118M --waterfall-end 137M
```

The real waterfall currently uses HackRF One. Its synthetic demo, FFT,
analysis, persistence, markers and renderer do not require native SDR hardware.

The LiveATC metadata command also bypasses SDR startup:

```sh
airband liveatc YSSY
```

It may prompt before opening a browser, depending on Options.

## 4. First launch

Start the guided terminal workflow:

```sh
airband
```

On first run:

1. read and accept the receive-only legal notice;
2. select the connected SDR;
3. search for an airport or service, such as `Sydney`, `YSSY`, or
   `Sydney tower`;
4. select one or more channels;
5. review the receiver-window plan;
6. confirm the selected audio output and begin the receive stream.

Airband does not open the SDR until after the legal acknowledgement.

## macOS launcher

`Run Airband.command` can be double-clicked in Finder. If macOS blocks a
downloaded checkout, right-click the launcher, choose **Open**, and confirm it
once. The launcher changes into its own directory before looking for:

1. an installed `airband` command;
2. `.venv-airband/bin/python`;
3. the system `python3`.

## Upgrade and uninstall

```sh
pipx upgrade airband-sdr
pipx uninstall airband-sdr
```

Recordings and preferences are not removed automatically:

```text
./airband_recordings/
~/.config/airband/
```

Remove those directories manually only if you also want to delete recordings
and saved preferences.

## Quick troubleshooting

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
redirected. Select ASCII mode under Options if the terminal does not render
Unicode line drawing correctly.

For library loading, permissions, audio, USB drops, recording and terminal
issues, see the complete [troubleshooting guide](TROUBLESHOOTING.md).
Waterfall-specific setup and overload diagnosis are in the
[waterfall guide](WATERFALL.md).
