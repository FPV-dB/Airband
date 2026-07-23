from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np
import pytest

from airband.rfscan.archive import EventArchive
from airband.rfscan.channels import load_channels, match_channel
from airband.rfscan.classifiers import ClassifierRegistry
from airband.rfscan.cli import _event_matches, settings_from_args
from airband.rfscan.detector import EventTracker, WidebandEnergyDetector
from airband.rfscan.models import (
    RFEvent,
    SignalClassification,
    SignalDetection,
    SignalFeatures,
)
from airband.waterfall.processing import SpectrumFrame


def _frame(timestamp: float, active: bool = True) -> SpectrumFrame:
    frequencies = np.linspace(144_000_000, 146_000_000, 256)
    power = np.full(256, -90.0)
    if active:
        power[126:131] = (-52, -44, -38, -45, -53)
    return SpectrumFrame(frequencies, power, timestamp)


def _features(**overrides: object) -> SignalFeatures:
    values: dict[str, object] = {
        "centre_frequency_hz": 145_000_000.0,
        "bandwidth_hz": 4_500.0,
        "duration_seconds": 1.8,
        "peak_power_dbfs": -40.0,
        "mean_power_dbfs": -48.0,
        "noise_floor_dbfs": -70.0,
        "snr_db": 30.0,
        "frequency_drift_hz": 20.0,
        "duty_cycle": 1.0,
        "crest_factor": 1.5,
        "kurtosis": 2.8,
        "spectral_flatness": 0.2,
        "modulation_depth": 0.3,
        "am_likelihood": 0.3,
        "fm_likelihood": 0.8,
        "fsk_likelihood": 0.9,
        "speech_likelihood": 0.1,
        "frequency_states": 2,
        "symbol_rate_estimate": 1180.0,
        "tone_frequencies_hz": (),
    }
    values.update(overrides)
    return SignalFeatures(**values)  # type: ignore[arg-type]


def _event() -> RFEvent:
    detection = SignalDetection(
        144_997_000,
        145_003_000,
        145_000_000,
        -40,
        -48,
        -70,
        1.0,
    )
    rate = 96_000
    t = np.arange(9_600) / rate
    iq = (
        (1.0 + 0.4 * np.sin(2 * np.pi * 1_000 * t))
        * np.exp(2j * np.pi * 2_000 * t)
        * 0.2
    ).astype(np.complex64)
    return RFEvent(
        event_id=7,
        started_at=1.0,
        last_seen_at=1.5,
        capture_centre_hz=145_000_000,
        sample_rate=rate,
        detections=[detection, SignalDetection(**{**detection.__dict__, "timestamp": 1.5})]
        if hasattr(detection, "__dict__")
        else [
            detection,
            SignalDetection(
                detection.start_hz,
                detection.end_hz,
                detection.centre_hz,
                detection.peak_dbfs,
                detection.mean_dbfs,
                detection.noise_dbfs,
                1.5,
            ),
        ],
        iq_blocks=[iq],
        spectrum_snapshots=[_frame(1.0).power_dbfs],
        spectrum_frequencies_hz=_frame(1.0).frequencies_hz,
    )


def test_detector_and_tracker_emit_completed_event() -> None:
    detector = WidebandEnergyDetector(8.0)
    tracker = EventTracker(release_frames=2)
    iq = np.zeros(4096, dtype=np.complex64)
    first = _frame(1.0)
    detections = detector.detect(first)
    assert len(detections) == 1
    assert detections[0].snr_db > 40

    assert not tracker.update(
        detections, first, iq, capture_centre_hz=145_000_000, sample_rate=2_000_000
    )
    second = _frame(1.1)
    tracker.update(
        detector.detect(second),
        second,
        iq,
        capture_centre_hz=145_000_000,
        sample_rate=2_000_000,
    )
    quiet = _frame(1.2, active=False)
    tracker.update(
        detector.detect(quiet),
        quiet,
        iq,
        capture_centre_hz=145_000_000,
        sample_rate=2_000_000,
    )
    completed = tracker.update(
        detector.detect(quiet),
        quiet,
        iq,
        capture_centre_hz=145_000_000,
        sample_rate=2_000_000,
    )
    assert len(completed) == 1
    assert completed[0].duration_seconds == pytest.approx(0.1)


def test_pocsag_candidate_is_classification_not_claimed_decode() -> None:
    classification = ClassifierRegistry().classify(_features())
    assert classification.label == "pocsag_candidate"
    assert classification.attributes["baud_rate_guess"] == 1200
    assert classification.attributes["sync_detected"] is False


def test_known_channels_import_json_csv_and_marker_compatibility(tmp_path: Path) -> None:
    json_path = tmp_path / "channels.json"
    json_path.write_text(
        json.dumps(
            {
                "channels": [
                    {
                        "frequency": "145.000M",
                        "label": "Test repeater",
                        "mode": "NFM",
                    }
                ]
            }
        )
    )
    channels = load_channels(json_path)
    assert channels[0].frequency_hz == 145_000_000
    assert match_channel(channels, 145_006_000).label == "Test repeater"

    csv_path = tmp_path / "channels.csv"
    csv_path.write_text(
        "frequency_hz,label,mode,description,tolerance_hz\n"
        "148637500,Pager,NFM,Local paging,5000\n"
    )
    assert load_channels(csv_path)[0].label == "Pager"

    marker_path = tmp_path / "markers.json"
    marker_path.write_text(
        json.dumps({"markers": [{"frequency": 120_500_000, "label": "TWR"}]})
    )
    assert load_channels(marker_path)[0].label == "TWR"


def test_event_archive_writes_native_wav_and_structured_files(tmp_path: Path) -> None:
    event = _event()
    features = _features()
    classification = SignalClassification(
        "am_voice_like",
        0.8,
        145_000_000,
        6_000,
        0.5,
        {"mode_guess": "AM"},
    )
    directory = EventArchive(tmp_path, record_iq=True, audio_format="wav").save(
        event,
        features,
        classification,
    )
    assert (directory / "event.json").exists()
    assert (directory / "iq.cu8").exists()
    assert (directory / "spectrum.csv").exists()
    assert (directory / "waterfall.txt").exists()
    with wave.open(str(directory / "audio.wav"), "rb") as audio:
        assert audio.getframerate() == 48_000
        assert audio.getnchannels() == 1
        assert audio.getnframes() > 0


def test_rfscan_options_include_filters_channels_and_audio() -> None:
    settings, accepted = settings_from_args(
        (
            "--demo",
            "--start",
            "144M",
            "--end",
            "150M",
            "--event",
            "voice",
            "--event",
            "fsk",
            "--audio-format",
            "mp3",
            "--no-record",
        )
    )
    assert settings.event_filters == ("voice", "fsk")
    assert settings.audio_format == "mp3"
    assert not settings.recording_enabled
    assert not accepted
    assert _event_matches("nfm_voice_like", settings.event_filters)
    assert _event_matches("2_fsk", settings.event_filters)
    assert not _event_matches("carrier", settings.event_filters)
