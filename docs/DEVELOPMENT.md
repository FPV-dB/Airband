# Development

## Environment

```sh
python3.13 -m venv .venv-airband
.venv-airband/bin/pip install -e '.[dev]'
```

Pillow is a development extra. The installed receiver does not import it.

## Repository layout

The production package is `airband/`. The source-checkout launcher is
`airband.py`, while the installed console command is declared in
`pyproject.toml`. Tests live in `Tests/`; deterministic documentation rendering
tools live in `tools/`.

## Tests

```sh
.venv-airband/bin/python -m pytest -q Tests
.venv-airband/bin/python -m compileall -q \
  airband.py airband Tests tools
```

Coverage includes:

- AM tone recovery and multi-channel frequency offsets;
- adaptive squelch calibration, hysteresis and hang;
- recording retention/deletion;
- ERSA state, city, IATA and YSSY data;
- planner grouping and bandwidth limits;
- legal acknowledgement behavior;
- all eight theme interfaces and saved preferences;
- LiveATC URL validation and confirmation;
- ANSI resets and visible widths;
- decorative splash Unicode and ASCII fallbacks;
- waterfall frequency/bin/column mapping and FFT recovery;
- robust scaling, trace holds, persistence and activity occupancy;
- marker placement, palettes, resizing, ring buffers and bounded shutdown;
- absence of a production Pillow dependency.

## Rebuilding documentation screenshots

On macOS, Menlo and Pillow are used to render the application's real ANSI
strings:

```sh
python tools/render_documentation_screenshots.py
```

This recreates:

- eight individual theme screenshots;
- the theme contact sheet;
- startup splash;
- representative receiver dashboard.
- synthetic waterfall analysis display.

The screenshot values are fixtures for documentation, not captured RF.

Always inspect `docs/images/splash-ansi.png`,
`docs/images/receiver-dashboard.png`, and the theme gallery after regeneration.
The renderer depends on local font metrics, so a successful command alone is
not sufficient visual verification.

## Updating ERSA data

`tools/build_ersa_frequency_database.py` owns the data-build workflow. Treat
source edition date and LiveATC metadata generation date independently. Validate
record counts and representative airports before replacing the bundled JSON.

## Packaging

```sh
python -m build
python -m pip install --force-reinstall dist/*.whl
airband --help
```

The wheel must contain:

```text
airband/data/australian_ersa_frequencies.json
airband/data/liveatc_airports.json
airband/ui/splash_art.py
airband/ui/themes/
airband/waterfall/
```

Check the wheel without installing it:

```sh
python -m zipfile -l dist/*.whl
```

## Change workflow

1. Keep receive, DSP, UI and external-service boundaries separate.
2. Add or update a focused test for behaviour changes.
3. Run tests and `compileall`.
4. Regenerate screenshots only when renderer output changes.
5. Build the wheel and confirm the `airband` entry point.
6. Review documentation for operational or safety overclaims.

Hardware tests require a connected device and are separate from the deterministic
unit suite. Never make a passing unit test imply that USB, antenna, RF or audio
hardware was exercised.

## Code standards

- type hints and dataclasses for explicit state;
- no global mutable receiver state;
- no shelling out to SDR capture utilities;
- bounded callback work and queues;
- graceful terminal/hardware cleanup;
- no duplicated business logic between themes;
- no claim of calibrated dBm without calibration;
- no claimed LiveATC frequency match without independent evidence.
