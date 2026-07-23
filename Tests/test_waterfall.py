from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pytest

from airband.waterfall.cli import WaterfallApplication, settings_from_args
from airband.waterfall.config import WaterfallSettings, parse_frequency
from airband.waterfall.markers import (
    FrequencyMarker,
    frequency_to_column,
    load_markers,
    marker_columns,
)
from airband.waterfall.processing import (
    SpectrumProcessor,
    crop_spectrum,
    frequency_to_fft_bin,
    resample_spectrum,
)
from airband.waterfall.renderer import (
    ANSIWaterfallRenderer,
    calculate_layout,
    intensity_to_256,
    intensity_to_monochrome,
)
from airband.waterfall.state import (
    ActivityTracker,
    PeakPersistence,
    SignalTrack,
    SpectrumStatistics,
    WaterfallHistory,
    WaterfallRow,
)


def test_frequency_suffixes_are_decimal_si() -> None:
    assert parse_frequency("118M") == 118_000_000
    assert parse_frequency("118.025m") == 118_025_000
    assert parse_frequency("25K") == 25_000
    assert parse_frequency("1.2g") == 1_200_000_000
    assert parse_frequency("120500000") == 120_500_000


def test_range_centre_and_sample_rate_validation() -> None:
    settings = WaterfallSettings(start_hz=118_000_000, end_hz=137_000_000)
    settings.validate()
    assert settings.centre_hz == 127_500_000
    assert settings.effective_sample_rate == 20_000_000
    assert settings.bandwidth_warning is not None

    with pytest.raises(ValueError, match="greater than start"):
        WaterfallSettings(start_hz=137_000_000, end_hz=118_000_000).validate()
    with pytest.raises(ValueError, match="exceeds"):
        WaterfallSettings(
            start_hz=118_000_000,
            end_hz=137_000_000,
            sample_rate=16_000_000,
        ).validate()


def test_cli_accepts_integer_and_suffix_frequencies() -> None:
    settings = settings_from_args(
        (
            "--demo",
            "--waterfall-start",
            "118000000",
            "--waterfall-end",
            "137M",
            "--sample-rate",
            "20M",
        )
    )
    assert settings.start_hz == 118_000_000
    assert settings.end_hz == 137_000_000
    assert settings.effective_sample_rate == 20_000_000


def test_frequency_maps_to_shifted_fft_bin_and_terminal_column() -> None:
    assert frequency_to_fft_bin(127_500_000, 127_500_000, 20_000_000, 4096) in (
        2047,
        2048,
    )
    assert frequency_to_fft_bin(200_000_000, 127_500_000, 20_000_000, 4096) is None
    assert frequency_to_column(118_000_000, 118_000_000, 137_000_000, 101) == 0
    assert frequency_to_column(127_500_000, 118_000_000, 137_000_000, 101) == 50
    assert frequency_to_column(137_000_000, 118_000_000, 137_000_000, 101) == 100


def test_fft_finds_synthetic_carrier_and_crops_exact_range() -> None:
    sample_rate = 2_000_000
    size = 4096
    centre = 120_000_000
    offset = 250_000
    t = np.arange(size) / sample_rate
    iq = np.exp(2j * np.pi * offset * t).astype(np.complex64)
    processor = SpectrumProcessor(sample_rate, size, averaging=0.0)
    frame = processor.process(iq, centre, time.monotonic())
    peak = frame.frequencies_hz[int(np.argmax(frame.power_dbfs))]
    assert abs(peak - (centre + offset)) <= sample_rate / size
    cropped = crop_spectrum(frame, centre, centre + 500_000)
    assert cropped.frequencies_hz[0] >= centre
    assert cropped.frequencies_hz[-1] <= centre + 500_000


def test_fft_bins_resample_to_terminal_columns() -> None:
    source = np.linspace(-100.0, -20.0, 4096)
    reduced = resample_spectrum(source, 80)
    expanded = resample_spectrum(np.array([-100.0, -20.0]), 80)
    assert reduced.shape == (80,)
    assert expanded.shape == (80,)
    assert reduced[-1] > reduced[0]
    assert expanded[-1] == pytest.approx(-20.0)


def test_marker_loading_and_placement(tmp_path: Path) -> None:
    path = tmp_path / "markers.json"
    path.write_text(
        json.dumps(
            {
                "markers": [
                    {
                        "frequency": "120.5M",
                        "label": "TWR",
                        "description": "Example",
                        "colour": "cyan",
                    }
                ]
            }
        )
    )
    markers = load_markers(path)
    assert markers == (FrequencyMarker(120_500_000, "TWR", "Example", "cyan"),)
    placed = marker_columns(markers, 118_000_000, 137_000_000, 101)
    assert placed[0][0] == 13


def test_robust_noise_scaling_and_trace_holds() -> None:
    power = np.full(100, -85.0)
    power[50] = -25.0
    statistics = SpectrumStatistics()
    intensity = statistics.update(power, 118_000_000, 137_000_000)
    assert statistics.noise_floor_db == pytest.approx(-85.0)
    assert statistics.upper_db < -20.0
    assert intensity[50] == 1.0
    statistics.update(np.full(100, -90.0), 118_000_000, 137_000_000)
    assert statistics.maximum_trace[50] == -25.0
    assert statistics.minimum_trace[50] == -90.0


def test_peak_persistence_decays_and_can_be_disabled() -> None:
    persistence = PeakPersistence(4)
    first = persistence.apply(np.array([1.0, 0.0]))
    second = persistence.apply(np.array([0.0, 0.0]))
    assert first[0] == 1.0
    assert second[0] == pytest.approx(0.75)
    assert PeakPersistence(0).apply(np.array([0.4]))[0] == 0.4


def test_colour_monochrome_and_grouped_ansi_rendering() -> None:
    assert intensity_to_monochrome(0.0) == ","
    assert intensity_to_monochrome(1.0) == "█"
    assert intensity_to_256(0.0, "fire") != intensity_to_256(1.0, "fire")
    rendered = ANSIWaterfallRenderer().render_row(
        np.full(80, 0.5),
        colour=True,
        true_colour=False,
        palette="viridis",
    )
    assert rendered.count("\x1b[48;5;") == 1


def test_terminal_resize_layout_reserves_bounded_history() -> None:
    compact = calculate_layout(20, 8)
    normal = calculate_layout(100, 30)
    overlay = calculate_layout(100, 30, overlay=True)
    assert compact.columns == 40
    assert compact.waterfall_rows >= 3
    assert normal.waterfall_rows > overlay.waterfall_rows


def test_history_is_a_newest_first_bounded_ring() -> None:
    history = WaterfallHistory(2)
    for value in (0.1, 0.2, 0.3):
        history.append(
            WaterfallRow(
                np.array([value]),
                np.array([False]),
                value,
            )
        )
    assert len(history) == 2
    assert [row.timestamp for row in history.rows()] == [0.3, 0.2]
    assert [row.timestamp for row in history.rows(reverse=True)] == [0.2, 0.3]


def test_activity_requires_sustained_energy_and_tracks_occupancy() -> None:
    tracker = ActivityTracker(threshold_db=8.0, sustain_frames=2)
    power = np.full(20, -90.0)
    power[8:11] = -60.0
    first = tracker.update(power, -90.0, 118_000_000, 137_000_000)
    second = tracker.update(power, -90.0, 118_000_000, 137_000_000)
    assert not first.any()
    assert second[8:11].all()
    assert tracker.transmission_count == 1
    assert tracker.occupancy_percent[9] == 50.0


def test_signal_tracker_reports_frequency_snr_bandwidth_and_drift() -> None:
    power = np.full(101, -90.0)
    power[48:53] = (-70.0, -55.0, -35.0, -52.0, -68.0)
    track = SignalTrack(127_500_000)
    track.update(power, 118_000_000, 137_000_000, -90.0, track.started_at + 1)
    assert track.power_db == -35.0
    assert track.snr_db == 55.0
    assert track.bandwidth_hz > 0
    assert track.age_seconds == pytest.approx(1.0)


class _OneFrameSource:
    def __init__(self, settings: WaterfallSettings) -> None:
        self.settings = settings
        self.centre_hz = settings.centre_hz
        self.lna_gain_db = settings.lna_gain_db
        self.vga_gain_db = settings.vga_gain_db
        self.dropped_blocks = 0
        self.closed = False

    def start(self) -> None:
        pass

    def samples(self):
        yield np.zeros(self.settings.fft_size, dtype=np.complex64)

    def set_centre(self, frequency_hz: int) -> None:
        self.centre_hz = frequency_hz

    def set_lna_gain(self, gain_db: int) -> None:
        self.lna_gain_db = gain_db

    def set_vga_gain(self, gain_db: int) -> None:
        self.vga_gain_db = gain_db

    def close(self) -> None:
        self.closed = True


def test_application_closes_source_after_bounded_run(monkeypatch) -> None:
    settings = WaterfallSettings(
        start_hz=118_000_000,
        end_hz=120_000_000,
        sample_rate=2_000_000,
        frame_limit=1,
        demo=True,
    )
    source = _OneFrameSource(settings)
    application = WaterfallApplication(settings, source)
    monkeypatch.setattr(application.renderer, "terminal_size", lambda: (80, 24))
    assert application.run() == 0
    assert source.closed


class _FailingSource(_OneFrameSource):
    def samples(self):
        raise RuntimeError("synthetic stream failure")
        yield  # pragma: no cover


def test_application_closes_source_after_stream_error() -> None:
    settings = WaterfallSettings(
        start_hz=118_000_000,
        end_hz=120_000_000,
        sample_rate=2_000_000,
        frame_limit=1,
        demo=True,
    )
    source = _FailingSource(settings)
    application = WaterfallApplication(settings, source)
    with pytest.raises(RuntimeError, match="synthetic stream failure"):
        application.run()
    assert source.closed
