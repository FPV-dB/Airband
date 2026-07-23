"""Scaling, persistence, activity, occupancy, and signal-tracking state."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt


@dataclass(slots=True)
class SpectrumStatistics:
    automatic: bool = True
    manual_minimum_db: float = -90.0
    manual_maximum_db: float = -25.0
    noise_floor_db: float = -100.0
    lower_db: float = -90.0
    upper_db: float = -25.0
    peak_db: float = -120.0
    peak_frequency_hz: float = 0.0
    average_trace: npt.NDArray[np.float64] | None = None
    maximum_trace: npt.NDArray[np.float64] | None = None
    minimum_trace: npt.NDArray[np.float64] | None = None

    def reset(self) -> None:
        self.noise_floor_db = -100.0
        self.average_trace = None
        self.maximum_trace = None
        self.minimum_trace = None

    def update(
        self,
        power_db: npt.NDArray[np.float64],
        start_hz: float,
        end_hz: float,
    ) -> npt.NDArray[np.float64]:
        robust_noise = float(np.percentile(power_db, 35))
        if self.noise_floor_db <= -99.9:
            self.noise_floor_db = robust_noise
        else:
            self.noise_floor_db = 0.92 * self.noise_floor_db + 0.08 * robust_noise
        if self.average_trace is None or self.average_trace.shape != power_db.shape:
            self.average_trace = power_db.copy()
            self.maximum_trace = power_db.copy()
            self.minimum_trace = power_db.copy()
        else:
            self.average_trace = 0.92 * self.average_trace + 0.08 * power_db
            self.maximum_trace = np.maximum(self.maximum_trace, power_db)
            self.minimum_trace = np.minimum(self.minimum_trace, power_db)
        peak_index = int(np.argmax(power_db))
        self.peak_db = float(power_db[peak_index])
        self.peak_frequency_hz = start_hz + (
            peak_index / max(1, power_db.size - 1)
        ) * (end_hz - start_hz)
        if self.automatic:
            self.lower_db = self.noise_floor_db + 1.5
            robust_peak = float(np.percentile(power_db, 99.2))
            self.upper_db = max(self.lower_db + 15.0, robust_peak + 3.0)
            self.upper_db = min(self.upper_db, self.lower_db + 55.0)
        else:
            self.lower_db = self.manual_minimum_db
            self.upper_db = self.manual_maximum_db
        return np.clip(
            (power_db - self.lower_db) / max(1.0, self.upper_db - self.lower_db),
            0.0,
            1.0,
        )


class PeakPersistence:
    def __init__(self, rows: int) -> None:
        self.rows = rows
        self._held: npt.NDArray[np.float64] | None = None

    def reset(self) -> None:
        self._held = None

    def apply(
        self,
        intensity: npt.NDArray[np.float64],
    ) -> npt.NDArray[np.float64]:
        if self.rows <= 0:
            return intensity.copy()
        if self._held is None or self._held.shape != intensity.shape:
            self._held = intensity.copy()
        else:
            decay = 1.0 / max(1, self.rows)
            self._held = np.maximum(intensity, self._held - decay)
        return self._held.copy()


@dataclass(slots=True, frozen=True)
class WaterfallRow:
    intensity: npt.NDArray[np.float64]
    active: npt.NDArray[np.bool_]
    timestamp: float


class WaterfallHistory:
    def __init__(self, rows: int) -> None:
        self._rows: deque[WaterfallRow] = deque(maxlen=max(1, rows))

    def resize(self, rows: int) -> None:
        previous = list(self._rows)
        self._rows = deque(previous[: max(1, rows)], maxlen=max(1, rows))

    def clear(self) -> None:
        self._rows.clear()

    def append(self, row: WaterfallRow) -> None:
        self._rows.appendleft(row)

    def rows(self, reverse: bool = False) -> tuple[WaterfallRow, ...]:
        values = tuple(self._rows)
        return tuple(reversed(values)) if reverse else values

    def __len__(self) -> int:
        return len(self._rows)


@dataclass(slots=True)
class ActiveRegion:
    start_column: int
    end_column: int
    peak_column: int
    peak_db: float
    started_at: float
    last_seen_at: float
    frames: int = 1

    @property
    def duration(self) -> float:
        return max(0.0, self.last_seen_at - self.started_at)


class ActivityTracker:
    def __init__(self, threshold_db: float = 8.0, sustain_frames: int = 2) -> None:
        self.threshold_db = threshold_db
        self.sustain_frames = sustain_frames
        self._counts: npt.NDArray[np.int32] | None = None
        self._occupied: npt.NDArray[np.int64] | None = None
        self.total_frames = 0
        self.transmission_count = 0
        self.last_active_frequency_hz: float | None = None
        self._was_active = False

    def reset(self) -> None:
        self._counts = None
        self._occupied = None
        self.total_frames = 0
        self.transmission_count = 0
        self.last_active_frequency_hz = None
        self._was_active = False

    def update(
        self,
        power_db: npt.NDArray[np.float64],
        noise_floor_db: float,
        start_hz: float,
        end_hz: float,
    ) -> npt.NDArray[np.bool_]:
        window = min(15, power_db.size if power_db.size % 2 else power_db.size - 1)
        if window >= 5:
            radius = window // 2
            padded = np.pad(power_db, radius, mode="edge")
            local_noise = np.median(
                np.lib.stride_tricks.sliding_window_view(padded, window),
                axis=1,
            )
            local_noise = np.minimum(local_noise, noise_floor_db + 6.0)
        else:
            local_noise = np.full(power_db.shape, noise_floor_db)
        above = power_db >= local_noise + self.threshold_db
        if self._counts is None or self._counts.shape != above.shape:
            self._counts = np.zeros(above.shape, dtype=np.int32)
            self._occupied = np.zeros(above.shape, dtype=np.int64)
        self._counts = np.where(above, self._counts + 1, 0)
        active = self._counts >= self.sustain_frames
        self._occupied += active
        self.total_frames += 1
        any_active = bool(np.any(active))
        if any_active and not self._was_active:
            self.transmission_count += 1
        if any_active:
            peak = int(np.argmax(np.where(active, power_db, -np.inf)))
            self.last_active_frequency_hz = start_hz + (
                peak / max(1, power_db.size - 1)
            ) * (end_hz - start_hz)
        self._was_active = any_active
        return active

    @property
    def occupancy_percent(self) -> npt.NDArray[np.float64]:
        if self._occupied is None or self.total_frames == 0:
            return np.array([], dtype=np.float64)
        return 100.0 * self._occupied / self.total_frames


@dataclass(slots=True)
class SignalTrack:
    frequency_hz: float
    started_at: float = field(default_factory=time.monotonic)
    updated_at: float = field(default_factory=time.monotonic)
    initial_frequency_hz: float = 0.0
    power_db: float = -120.0
    snr_db: float = 0.0
    bandwidth_hz: float = 0.0

    def __post_init__(self) -> None:
        if not self.initial_frequency_hz:
            self.initial_frequency_hz = self.frequency_hz

    @property
    def age_seconds(self) -> float:
        return self.updated_at - self.started_at

    @property
    def drift_hz(self) -> float:
        return self.frequency_hz - self.initial_frequency_hz

    def update(
        self,
        power_db: npt.NDArray[np.float64],
        start_hz: float,
        end_hz: float,
        noise_floor_db: float,
        now: float,
    ) -> None:
        bin_width = (end_hz - start_hz) / max(1, power_db.size - 1)
        expected = int(round((self.frequency_hz - start_hz) / bin_width))
        radius = max(2, int(round(12_500 / max(bin_width, 1.0))))
        left = max(0, expected - radius)
        right = min(power_db.size, expected + radius + 1)
        if left >= right:
            return
        local = power_db[left:right]
        peak = left + int(np.argmax(local))
        self.frequency_hz = start_hz + peak * bin_width
        self.power_db = float(power_db[peak])
        self.snr_db = self.power_db - noise_floor_db
        threshold = noise_floor_db + max(3.0, self.snr_db * 0.5)
        occupied = np.flatnonzero(power_db >= threshold)
        nearby = occupied[np.abs(occupied - peak) <= max(2, radius)]
        self.bandwidth_hz = (
            (nearby[-1] - nearby[0] + 1) * bin_width if nearby.size else bin_width
        )
        self.updated_at = now
