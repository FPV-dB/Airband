"""Adaptive power squelch with hysteresis and hang time."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from enum import Enum


class SquelchState(str, Enum):
    CALIBRATING = "CALIBRATING"
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HANG = "HANG"


@dataclass(slots=True)
class SquelchResult:
    state: SquelchState
    opened: bool
    closed: bool
    noise_dbfs: float
    threshold_dbfs: float

    @property
    def audible(self) -> bool:
        return self.state in (SquelchState.OPEN, SquelchState.HANG)


class Squelch:
    def __init__(
        self,
        multiplier: float,
        hang_seconds: float,
        calibration_seconds: float,
        hysteresis_db: float = 2.5,
    ) -> None:
        self.multiplier = multiplier
        self.hang_seconds = hang_seconds
        self.calibration_seconds = calibration_seconds
        self.hysteresis_db = hysteresis_db
        self.state = SquelchState.CALIBRATING
        self.noise_dbfs = -100.0
        self._started_at = time.monotonic()
        self._last_signal_at = self._started_at
        self._noise_ready = False

    @property
    def threshold_dbfs(self) -> float:
        return self.noise_dbfs + 10.0 * math.log10(self.multiplier)

    def set_multiplier(self, multiplier: float) -> None:
        self.multiplier = max(1.05, min(100.0, multiplier))

    def reset(self) -> None:
        self.state = SquelchState.CALIBRATING
        self.noise_dbfs = -100.0
        self._started_at = time.monotonic()
        self._last_signal_at = self._started_at
        self._noise_ready = False

    def update(self, signal_dbfs: float, now: float | None = None) -> SquelchResult:
        now = time.monotonic() if now is None else now
        previous = self.state

        if not self._noise_ready:
            if self.noise_dbfs <= -99.9:
                self.noise_dbfs = signal_dbfs
            else:
                # Calibration follows downward quickly and upward conservatively,
                # limiting the effect of a transmission present at startup.
                alpha = 0.25 if signal_dbfs < self.noise_dbfs else 0.025
                self.noise_dbfs += alpha * (signal_dbfs - self.noise_dbfs)
            if now - self._started_at >= self.calibration_seconds:
                self._noise_ready = True
                self.state = SquelchState.CLOSED
        else:
            open_level = self.threshold_dbfs
            close_level = open_level - self.hysteresis_db
            if self.state is SquelchState.CLOSED:
                if signal_dbfs >= open_level:
                    self.state = SquelchState.OPEN
                    self._last_signal_at = now
                else:
                    # Learn only while closed. Downward changes are tracked faster;
                    # upward drift is deliberately slow so signals do not become noise.
                    alpha = 0.05 if signal_dbfs < self.noise_dbfs else 0.002
                    self.noise_dbfs += alpha * (signal_dbfs - self.noise_dbfs)
            elif signal_dbfs >= close_level:
                self.state = SquelchState.OPEN
                self._last_signal_at = now
            elif now - self._last_signal_at < self.hang_seconds:
                self.state = SquelchState.HANG
            else:
                self.state = SquelchState.CLOSED

        return SquelchResult(
            state=self.state,
            opened=previous in (SquelchState.CLOSED, SquelchState.CALIBRATING)
            and self.state is SquelchState.OPEN,
            closed=previous in (SquelchState.OPEN, SquelchState.HANG)
            and self.state is SquelchState.CLOSED,
            noise_dbfs=self.noise_dbfs,
            threshold_dbfs=self.threshold_dbfs,
        )
