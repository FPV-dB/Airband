# Development

## Environment

```sh
python3.13 -m venv .venv-uhf-milband
.venv-uhf-milband/bin/pip install -e '.[dev]'
```

Pillow is a development extra. The installed receiver does not import it.

## Tests

```sh
.venv-uhf-milband/bin/python -m pytest -q Tests
.venv-uhf-milband/bin/python -m compileall -q \
  UHF_Milband_YPED.py uhf_milband_yped Tests tools
```

Coverage includes:

- AM tone recovery and multi-channel frequency offsets;
- adaptive squelch calibration, hysteresis and hang;
- recording retention/deletion;
- ERSA state, city, IATA and YPED data;
- planner grouping and bandwidth limits;
- legal acknowledgement behavior;
- all eight theme interfaces and saved preferences;
- LiveATC URL validation and confirmation;
- ANSI resets, visible widths and static-art selection;
- mainland/Tasmania component separation;
- retained state-border colours;
- deterministic 80-column map snapshot;
- absence of a production Pillow dependency.

## Rebuilding the Australia terminal art

The original source image is intentionally not required or shipped at runtime.
To regenerate from an authorized local source:

```sh
python tools/generate_australia_ansi.py /path/to/australia.png \
  --output uhf_milband_yped/ui/australia_ansi.py \
  --widths 48 64 80 96 \
  --preview
```

The generator:

1. identifies the light background and dark land;
2. closes thin internal lines to recover the complete land support;
3. isolates light pixels enclosed by or adjacent to land;
4. crops mainland and Tasmania together;
5. resizes land and border masks separately;
6. preserves borders before final downsampling;
7. emits Unicode half-block cells with foreground/background ANSI colour;
8. emits Unicode monochrome and ASCII fallbacks.

The same source and arguments produce byte-identical output.

## Rebuilding documentation screenshots

On macOS, Menlo and Pillow are used to render the application's real ANSI
strings:

```sh
python tools/render_documentation_screenshots.py
```

This recreates:

- eight individual theme screenshots;
- the theme contact sheet;
- ANSI, Unicode and ASCII map screenshots;
- startup splash;
- representative receiver dashboard.

The screenshot values are fixtures for documentation, not captured RF.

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
uhf_milband_yped/data/australian_ersa_frequencies.json
uhf_milband_yped/data/liveatc_airports.json
uhf_milband_yped/ui/australia_ansi.py
```

## Code standards

- type hints and dataclasses for explicit state;
- no global mutable receiver state;
- no shelling out to SDR capture utilities;
- bounded callback work and queues;
- graceful terminal/hardware cleanup;
- no duplicated business logic between themes;
- no claim of calibrated dBm without calibration;
- no claimed LiveATC frequency match without independent evidence.

