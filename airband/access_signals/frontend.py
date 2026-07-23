"""IQ-to-OOK pulse extraction with bounded capture and glitch suppression."""

from __future__ import annotations

import numpy as np
from scipy import signal

from ..rfscan.models import RFEvent
from .models import Pulse


class OOKPulseExtractor:
    def __init__(
        self,
        *,
        target_rate: int = 250_000,
        smoothing_us: float = 20.0,
        minimum_pulse_us: float = 60.0,
        maximum_samples: int = 2_000_000,
    ) -> None:
        self.target_rate = target_rate
        self.smoothing_us = smoothing_us
        self.minimum_pulse_us = minimum_pulse_us
        self.maximum_samples = maximum_samples

    @staticmethod
    def from_levels(
        levels: np.ndarray,
        sample_rate: float,
        minimum_pulse_us: float = 0.0,
    ) -> tuple[Pulse, ...]:
        values = np.asarray(levels, dtype=np.bool_)
        if values.size == 0:
            return ()
        edges = np.flatnonzero(values[1:] != values[:-1]) + 1
        boundaries = np.concatenate(([0], edges, [values.size]))
        pulses = [
            Pulse(
                bool(values[boundaries[index]]),
                (boundaries[index + 1] - boundaries[index]) * 1_000_000 / sample_rate,
            )
            for index in range(len(boundaries) - 1)
        ]
        if minimum_pulse_us <= 0:
            return tuple(pulses)
        return OOKPulseExtractor._suppress_glitches(pulses, minimum_pulse_us)

    @staticmethod
    def _suppress_glitches(
        pulses: list[Pulse],
        minimum_us: float,
    ) -> tuple[Pulse, ...]:
        cleaned = list(pulses)
        index = 1
        while index < len(cleaned) - 1:
            current = cleaned[index]
            before = cleaned[index - 1]
            after = cleaned[index + 1]
            if current.duration_us < minimum_us and before.level == after.level:
                cleaned[index - 1 : index + 2] = [
                    Pulse(
                        before.level,
                        before.duration_us + current.duration_us + after.duration_us,
                    )
                ]
                index = max(1, index - 1)
            else:
                index += 1
        return tuple(pulse for pulse in cleaned if pulse.duration_us >= minimum_us)

    def extract(self, event: RFEvent) -> tuple[Pulse, ...]:
        if not event.iq_blocks:
            return ()
        iq = np.concatenate(event.iq_blocks)
        if iq.size > self.maximum_samples:
            iq = iq[-self.maximum_samples :]
        sample_rate = float(event.sample_rate)
        offset_hz = event.centre_frequency_hz - event.capture_centre_hz
        indexes = np.arange(iq.size, dtype=np.float64)
        channel = iq * np.exp(-2j * np.pi * offset_hz * indexes / sample_rate)
        cutoff = min(125_000.0, max(20_000.0, event.bandwidth_hz))
        if sample_rate > cutoff * 2.5 and channel.size > 128:
            sos = signal.butter(4, cutoff, fs=sample_rate, output="sos")
            channel = signal.sosfilt(sos, channel)
        decimation = max(1, int(sample_rate // self.target_rate))
        usable = channel.size - channel.size % decimation
        if usable <= 0:
            return ()
        envelope = np.abs(channel[:usable]).reshape(-1, decimation).mean(axis=1)
        envelope_rate = sample_rate / decimation
        smooth = max(1, round(envelope_rate * self.smoothing_us / 1_000_000))
        if smooth > 1:
            envelope = np.convolve(envelope, np.ones(smooth) / smooth, mode="same")
        low, high = np.percentile(envelope, (20, 98))
        if high <= low * 1.15:
            return ()
        rising = low + 0.58 * (high - low)
        falling = low + 0.38 * (high - low)
        levels = np.empty(envelope.size, dtype=np.bool_)
        state = bool(envelope[0] >= rising)
        for index, value in enumerate(envelope):
            if not state and value >= rising:
                state = True
            elif state and value <= falling:
                state = False
            levels[index] = state
        return self.from_levels(levels, envelope_rate, self.minimum_pulse_us)
