# Troubleshooting

Start by identifying which layer is failing: installation, native library,
USB device, audio, RF reception, recording, or terminal rendering. A radio can
be visible over USB while still receiving no useful signal.

## Collect basic diagnostics

```sh
python3 --version
airband --help
airband --list-audio-devices
system_profiler SPUSBDataType
```

For HackRF One:

```sh
hackrf_info
```

For RTL-SDR:

```sh
rtl_test -t
```

Stop `rtl_test` with Control-C after it identifies the device. Do not run a
driver test and Airband at the same time.

## `airband: command not found`

For `pipx`, ensure its application directory is on `PATH`:

```sh
pipx ensurepath
```

Open a new terminal and retry. From a repository checkout, bypass `PATH`:

```sh
.venv-airband/bin/airband --help
```

If the virtual environment does not exist, repeat the local installation steps
in [Installation](INSTALLATION.md).

## Python module or native library is missing

`ModuleNotFoundError` means the Python environment is incomplete. Install the
project into the same interpreter used to launch it:

```sh
.venv-airband/bin/python -m pip install .
```

Errors mentioning `libhackrf`, `librtlsdr`, or PortAudio refer to Homebrew
native dependencies:

```sh
brew reinstall hackrf
brew reinstall rtl-sdr
brew reinstall portaudio
```

Only reinstall the SDR driver you use. On Apple Silicon, Homebrew normally
places libraries under `/opt/homebrew`.

## SDR is detected but Airband cannot open it

- Close SDR++, GQRX, GNU Radio, `hackrf_transfer`, `rtl_test`, and other SDR
  applications.
- Disconnect and reconnect the radio.
- Try a direct USB port or a known data-capable cable.
- Avoid unpowered hubs.
- For several RTL-SDRs, pass `--device-index N`.
- For several HackRF devices, pass `--serial SERIAL`.

Only one process can normally own an SDR stream at a time.

## No audio output

List devices:

```sh
airband --list-audio-devices
```

Then select the exact name or numeric index:

```sh
airband --audio-device "MacBook Pro Speakers"
```

Check the macOS output volume and selected output in System Settings. Use
`--no-audio` to isolate receiver and recording behaviour; it is a diagnostic
mode, not a fix for audio configuration.

## Audio stutters or the dashboard reports drops

- Close CPU-heavy applications.
- Use a direct USB connection or powered, RF-quiet hub.
- Avoid running another spectrum or recording application simultaneously.
- Select fewer simultaneous channels.
- Keep the fixed 2 MS/s sample rate.
- Check whether the problem persists with `--no-record`.
- Check whether it persists with `--no-audio`.

USB drops and PortAudio underflows are separate counters. The first indicates
IQ acquisition pressure; the second indicates audio playback pressure.

## Receiver stays silent

First distinguish closed squelch from missing RF:

- lower the squelch multiplier with `[` or `-`;
- confirm the correct AM channel and airport;
- verify the antenna covers the aviation band;
- test near known local activity without relying on scheduled traffic;
- start with the RF amplifier disabled;
- adjust gain gradually rather than maximizing every gain stage.

Too much gain can overload a wideband SDR and make reception worse. Airband
shows dBFS, not calibrated dBm.

## Squelch chatters or clips speech

- Raise the multiplier with `]` or `+` to reduce false openings.
- Lower it if valid speech never opens the squelch.
- Increase `squelch_hang_seconds` to bridge short pauses.
- Increase `preroll_seconds` if the start of speech is consistently missing.
- Recheck antenna placement and local interference.

The initial calibration assumes the receiver is observing representative
background noise.

## Recordings are missing

- Confirm recording is armed on the dashboard.
- Check the current working directory for `airband_recordings/`.
- Use an absolute `--recordings` path.
- Verify directory permissions and free disk space.
- Very short squelch openings are deleted according to
  `minimum_recording_seconds`.

Pressing `r` changes recording state for the current session.

## Terminal art or keys render incorrectly

Set the standard `NO_COLOR` environment variable:

```sh
NO_COLOR=1 airband
```

Or use:

```sh
airband --ascii-only --no-colour
```

Use a terminal at least 48 columns wide. If a forced process kill leaves the
cursor hidden or input echo disabled, run:

```sh
reset
```

## LiveATC does not open

LiveATC integration can be disabled, unverified airports are hidden by default,
and confirmation is enabled by default. Check Options → External services.

An ERSA airport record does not guarantee a LiveATC feed. Feeds may be absent,
offline, delayed, or combine several services.

## Report a reproducible problem

Include:

- Airband commit or installed version;
- macOS and Python versions;
- SDR model and driver-tool output;
- the exact command, with personal paths or serials redacted;
- complete error text;
- whether `--no-audio` or `--no-record` changes the result.

Do not attach private recordings or publish intercepted communications merely
to demonstrate a software issue. Security problems should follow
[SECURITY.md](../SECURITY.md).
