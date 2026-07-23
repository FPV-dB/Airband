"""Data contracts shared by RF event detectors, classifiers, and archives."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import numpy as np
import numpy.typing as npt


class EventPhase(str, Enum):
    DETECTED = "detected"
    TRACKING = "tracking"
    CLASSIFYING = "classifying"
    LOGGED = "logged"


@dataclass(slots=True, frozen=True)
class SignalDetection:
    start_hz: float
    end_hz: float
    centre_hz: float
    peak_dbfs: float
    mean_dbfs: float
    noise_dbfs: float
    timestamp: float

    @property
    def bandwidth_hz(self) -> float:
        return max(0.0, self.end_hz - self.start_hz)

    @property
    def snr_db(self) -> float:
        return self.peak_dbfs - self.noise_dbfs


@dataclass(slots=True)
class RFEvent:
    event_id: int
    started_at: float
    last_seen_at: float
    capture_centre_hz: int
    sample_rate: int
    detections: list[SignalDetection] = field(default_factory=list)
    iq_blocks: list[npt.NDArray[np.complex64]] = field(default_factory=list, repr=False)
    spectrum_snapshots: list[npt.NDArray[np.float64]] = field(
        default_factory=list,
        repr=False,
    )
    spectrum_frequencies_hz: npt.NDArray[np.float64] | None = field(
        default=None,
        repr=False,
    )
    missed_frames: int = 0
    capture_truncated: bool = False
    phase: EventPhase = EventPhase.DETECTED
    classification: SignalClassification | None = None

    @property
    def duration_seconds(self) -> float:
        return max(0.0, self.last_seen_at - self.started_at)

    @property
    def centre_frequency_hz(self) -> float:
        if not self.detections:
            return float(self.capture_centre_hz)
        weights = np.array(
            [max(0.1, detection.snr_db) for detection in self.detections],
            dtype=np.float64,
        )
        centres = np.array(
            [detection.centre_hz for detection in self.detections],
            dtype=np.float64,
        )
        return float(np.average(centres, weights=weights))

    @property
    def bandwidth_hz(self) -> float:
        if not self.detections:
            return 0.0
        return float(np.median([detection.bandwidth_hz for detection in self.detections]))


@dataclass(slots=True, frozen=True)
class SignalFeatures:
    centre_frequency_hz: float
    bandwidth_hz: float
    duration_seconds: float
    peak_power_dbfs: float
    mean_power_dbfs: float
    noise_floor_dbfs: float
    snr_db: float
    frequency_drift_hz: float
    duty_cycle: float
    crest_factor: float
    kurtosis: float
    spectral_flatness: float
    modulation_depth: float
    am_likelihood: float
    fm_likelihood: float
    fsk_likelihood: float
    speech_likelihood: float
    frequency_states: int
    symbol_rate_estimate: float | None
    tone_frequencies_hz: tuple[float, ...] = ()


@dataclass(slots=True, frozen=True)
class SignalClassification:
    label: str
    confidence: float
    centre_frequency_hz: float
    bandwidth_hz: float
    duration_seconds: float
    attributes: dict[str, object] = field(default_factory=dict)
