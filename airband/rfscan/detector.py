"""Noise-relative wideband activity detection and event lifecycle tracking."""

from __future__ import annotations

from collections import deque

import numpy as np
import numpy.typing as npt

from ..waterfall.processing import SpectrumFrame
from .models import EventPhase, RFEvent, SignalDetection


class WidebandEnergyDetector:
    def __init__(
        self,
        min_snr_db: float = 8.0,
        *,
        merge_gap_bins: int = 2,
        minimum_bins: int = 2,
    ) -> None:
        self.min_snr_db = min_snr_db
        self.merge_gap_bins = max(0, merge_gap_bins)
        self.minimum_bins = max(1, minimum_bins)

    def detect(self, frame: SpectrumFrame) -> tuple[SignalDetection, ...]:
        power = np.asarray(frame.power_dbfs, dtype=np.float64)
        if power.size == 0:
            return ()
        global_noise = float(np.percentile(power, 35))
        window = min(31, power.size if power.size % 2 else power.size - 1)
        if window >= 5:
            radius = window // 2
            padded = np.pad(power, radius, mode="edge")
            local_noise = np.median(
                np.lib.stride_tricks.sliding_window_view(padded, window),
                axis=1,
            )
            local_noise = np.minimum(local_noise, global_noise + 6.0)
        else:
            local_noise = np.full(power.shape, global_noise)
        occupied = power >= local_noise + self.min_snr_db
        indexes = np.flatnonzero(occupied)
        if indexes.size == 0:
            return ()

        groups: list[list[int]] = [[int(indexes[0])]]
        for index in indexes[1:]:
            if int(index) - groups[-1][-1] <= self.merge_gap_bins + 1:
                groups[-1].append(int(index))
            else:
                groups.append([int(index)])

        detections: list[SignalDetection] = []
        for group in groups:
            left, right = group[0], group[-1]
            if right - left + 1 < self.minimum_bins:
                continue
            region = power[left : right + 1]
            peak_offset = int(np.argmax(region))
            peak = left + peak_offset
            weights = np.maximum(0.0, region - local_noise[left : right + 1])
            centre = (
                float(np.average(frame.frequencies_hz[left : right + 1], weights=weights))
                if float(np.sum(weights)) > 0
                else float(frame.frequencies_hz[peak])
            )
            bin_width = (
                abs(float(frame.frequencies_hz[1] - frame.frequencies_hz[0]))
                if power.size > 1
                else 1.0
            )
            detections.append(
                SignalDetection(
                    start_hz=float(frame.frequencies_hz[left] - bin_width / 2),
                    end_hz=float(frame.frequencies_hz[right] + bin_width / 2),
                    centre_hz=centre,
                    peak_dbfs=float(power[peak]),
                    mean_dbfs=float(np.mean(region)),
                    noise_dbfs=float(np.median(local_noise[left : right + 1])),
                    timestamp=frame.timestamp,
                )
            )
        return tuple(detections)


class EventTracker:
    def __init__(
        self,
        *,
        release_frames: int = 3,
        match_tolerance_hz: float = 25_000.0,
        pre_roll_blocks: int = 3,
        max_iq_blocks: int = 12,
        max_block_samples: int = 65_536,
        max_spectrum_snapshots: int = 128,
    ) -> None:
        self.release_frames = max(1, release_frames)
        self.match_tolerance_hz = max(1.0, match_tolerance_hz)
        self.max_iq_blocks = max(1, max_iq_blocks)
        self.max_block_samples = max(4096, max_block_samples)
        self.max_spectrum_snapshots = max(1, max_spectrum_snapshots)
        self._pre_roll: deque[npt.NDArray[np.complex64]] = deque(
            maxlen=max(0, pre_roll_blocks)
        )
        self.active: list[RFEvent] = []
        self._next_id = 1

    def _matches(self, event: RFEvent, detection: SignalDetection) -> bool:
        previous = event.detections[-1]
        overlaps = not (
            detection.end_hz < previous.start_hz
            or detection.start_hz > previous.end_hz
        )
        tolerance = max(
            self.match_tolerance_hz,
            previous.bandwidth_hz,
            detection.bandwidth_hz,
        )
        return overlaps or abs(detection.centre_hz - previous.centre_hz) <= tolerance

    def _append_iq(self, event: RFEvent, iq: npt.NDArray[np.complex64]) -> None:
        if len(event.iq_blocks) >= self.max_iq_blocks:
            event.capture_truncated = True
            return
        event.iq_blocks.append(self._bounded_iq(iq))

    def _bounded_iq(
        self,
        iq: npt.NDArray[np.complex64],
    ) -> npt.NDArray[np.complex64]:
        values = np.asarray(iq, dtype=np.complex64)
        return values[-self.max_block_samples :].copy()

    def _append_spectrum(
        self,
        event: RFEvent,
        frame: SpectrumFrame,
    ) -> None:
        if len(event.spectrum_snapshots) < self.max_spectrum_snapshots:
            event.spectrum_snapshots.append(frame.power_dbfs.copy())
            event.spectrum_frequencies_hz = frame.frequencies_hz.copy()

    def update(
        self,
        detections: tuple[SignalDetection, ...],
        frame: SpectrumFrame,
        iq: npt.NDArray[np.complex64],
        *,
        capture_centre_hz: int,
        sample_rate: int,
    ) -> tuple[RFEvent, ...]:
        unmatched = set(range(len(detections)))
        completed: list[RFEvent] = []

        for event in list(self.active):
            candidates = [
                index
                for index in unmatched
                if self._matches(event, detections[index])
            ]
            if candidates:
                index = min(
                    candidates,
                    key=lambda value: abs(
                        detections[value].centre_hz - event.detections[-1].centre_hz
                    ),
                )
                detection = detections[index]
                unmatched.remove(index)
                event.detections.append(detection)
                event.last_seen_at = detection.timestamp
                event.missed_frames = 0
                event.phase = EventPhase.TRACKING
                self._append_spectrum(event, frame)
            else:
                event.missed_frames += 1
            self._append_iq(event, iq)
            if event.missed_frames >= self.release_frames:
                self.active.remove(event)
                event.phase = EventPhase.CLASSIFYING
                completed.append(event)

        for index in sorted(unmatched):
            detection = detections[index]
            event = RFEvent(
                event_id=self._next_id,
                started_at=detection.timestamp,
                last_seen_at=detection.timestamp,
                capture_centre_hz=capture_centre_hz,
                sample_rate=sample_rate,
                detections=[detection],
                iq_blocks=[block.copy() for block in self._pre_roll],
            )
            self._next_id += 1
            self._append_iq(event, iq)
            self._append_spectrum(event, frame)
            self.active.append(event)

        self._pre_roll.append(self._bounded_iq(iq))
        return tuple(completed)

    def flush(self) -> tuple[RFEvent, ...]:
        completed = tuple(self.active)
        for event in completed:
            event.phase = EventPhase.CLASSIFYING
        self.active = []
        return completed
