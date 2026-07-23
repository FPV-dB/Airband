"""IQ frontend and multi-rate POCSAG decoder."""

from __future__ import annotations

from math import gcd

import numpy as np
from scipy import signal

from ..rfscan.models import RFEvent
from .models import PocsagObservation
from .pocsag import PocsagDecoder


class PocsagSignalDecoder:
    def __init__(
        self,
        baud_rates: tuple[int, ...] = (512, 1200, 2400),
        *,
        samples_per_symbol: int = 16,
        maximum_samples: int = 4_000_000,
    ) -> None:
        self.baud_rates = baud_rates
        self.samples_per_symbol = samples_per_symbol
        self.maximum_samples = maximum_samples
        self.decoder = PocsagDecoder()

    def _discriminator(self, event: RFEvent) -> tuple[np.ndarray, int]:
        if not event.iq_blocks:
            return np.array([], dtype=np.float64), event.sample_rate
        iq = np.concatenate(event.iq_blocks)
        if iq.size > self.maximum_samples:
            iq = iq[-self.maximum_samples :]
        offset_hz = event.centre_frequency_hz - event.capture_centre_hz
        indexes = np.arange(iq.size, dtype=np.float64)
        baseband = iq * np.exp(-2j * np.pi * offset_hz * indexes / event.sample_rate)
        cutoff = min(15_000.0, event.sample_rate * 0.40)
        if baseband.size > 128 and event.sample_rate > cutoff * 2.2:
            sos = signal.butter(
                5,
                cutoff,
                btype="lowpass",
                fs=event.sample_rate,
                output="sos",
            )
            baseband = signal.sosfilt(sos, baseband)
        discriminator = np.angle(baseband[1:] * np.conj(baseband[:-1]))
        discriminator -= np.median(discriminator)
        return np.asarray(discriminator, dtype=np.float64), event.sample_rate

    def analyse(self, event: RFEvent) -> PocsagObservation | None:
        discriminator, source_rate = self._discriminator(event)
        if discriminator.size < 128:
            return None
        observations: list[PocsagObservation] = []
        for baud_rate in self.baud_rates:
            target_rate = baud_rate * self.samples_per_symbol
            divisor = gcd(source_rate, target_rate)
            samples = signal.resample_poly(
                discriminator,
                target_rate // divisor,
                source_rate // divisor,
            )
            for phase in range(self.samples_per_symbol):
                symbols = samples[phase:: self.samples_per_symbol]
                if symbols.size < 64:
                    continue
                threshold = float(np.median(symbols))
                raw_bits = (symbols >= threshold).astype(np.uint8).tolist()
                for inverted in (False, True):
                    bits = [1 - bit for bit in raw_bits] if inverted else raw_bits
                    decoded = self.decoder.decode_bits(bits)
                    if not decoded.messages:
                        continue
                    observations.append(
                        PocsagObservation(
                            frequency_hz=event.centre_frequency_hz,
                            baud_rate=baud_rate,
                            inverted=inverted,
                            sync_words=decoded.sync_words,
                            corrected_bits=decoded.corrected_bits,
                            messages=decoded.messages,
                        )
                    )
        if not observations:
            return None
        return max(
            observations,
            key=lambda item: (
                len(item.messages),
                item.sync_words,
                -item.corrected_bits,
            ),
        )
