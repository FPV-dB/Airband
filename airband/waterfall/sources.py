"""Real HackRF and deterministic synthetic IQ sources."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from typing import Protocol

import numpy as np
import numpy.typing as npt

from ..config import Config
from ..hackrf import HackRFReceiver
from .config import WaterfallSettings


class IQSource(Protocol):
    centre_hz: int
    lna_gain_db: int
    vga_gain_db: int
    dropped_blocks: int

    def start(self) -> None: ...
    def samples(self) -> Iterator[npt.NDArray[np.complex64]]: ...
    def set_centre(self, frequency_hz: int) -> None: ...
    def set_lna_gain(self, gain_db: int) -> None: ...
    def set_vga_gain(self, gain_db: int) -> None: ...
    def close(self) -> None: ...


class HackRFWaterfallSource:
    """Adapter over Airband's existing receive-only libhackrf abstraction."""

    def __init__(self, settings: WaterfallSettings) -> None:
        config = Config(
            device_type="hackrf",
            frequency_hz=settings.centre_hz,
            sample_rate=settings.effective_sample_rate,
            lna_gain_db=settings.lna_gain_db,
            vga_gain_db=settings.vga_gain_db,
            amp_enabled=False,
            serial=settings.serial,
            queue_blocks=3,
            recording_enabled=False,
            no_audio=True,
            headless=True,
        )
        self.receiver = HackRFReceiver(config)
        self.centre_hz = settings.centre_hz
        self.lna_gain_db = settings.lna_gain_db
        self.vga_gain_db = settings.vga_gain_db

    @property
    def dropped_blocks(self) -> int:
        return self.receiver.dropped_blocks

    def start(self) -> None:
        self.receiver.open()
        self.receiver.start()

    def samples(self) -> Iterator[npt.NDArray[np.complex64]]:
        return self.receiver.samples(newest_only=True)

    def set_centre(self, frequency_hz: int) -> None:
        self.receiver.set_frequency(frequency_hz)
        self.centre_hz = frequency_hz

    def set_lna_gain(self, gain_db: int) -> None:
        self.receiver.set_lna_gain(gain_db)
        self.lna_gain_db = gain_db

    def set_vga_gain(self, gain_db: int) -> None:
        self.receiver.set_vga_gain(gain_db)
        self.vga_gain_db = gain_db

    def close(self) -> None:
        self.receiver.close()


class DemoIQSource:
    """Generate repeatable noise, carriers, AM bursts, and a drifting signal."""

    def __init__(self, settings: WaterfallSettings) -> None:
        self.settings = settings
        self.centre_hz = settings.centre_hz
        self.lna_gain_db = settings.lna_gain_db
        self.vga_gain_db = settings.vga_gain_db
        self.dropped_blocks = 0
        self._running = False
        self._frame = 0
        self._sample_index = 0
        self._rng = np.random.default_rng(0xA17BA4D)

    def start(self) -> None:
        self._running = True

    def samples(self) -> Iterator[npt.NDArray[np.complex64]]:
        sample_rate = self.settings.effective_sample_rate
        size = self.settings.fft_size
        while self._running:
            indices = self._sample_index + np.arange(size)
            t = indices / sample_rate
            noise = (
                self._rng.normal(0.0, 0.018, size)
                + 1j * self._rng.normal(0.0, 0.018, size)
            )
            iq = noise.astype(np.complex64)
            offsets = (
                -0.31 * self.settings.span_hz,
                -0.08 * self.settings.span_hz,
                0.23 * self.settings.span_hz,
            )
            amplitudes = (0.10, 0.07, 0.045)
            for offset, amplitude in zip(offsets, amplitudes, strict=True):
                iq += amplitude * np.exp(2j * np.pi * offset * t)
            # Intermittent narrowband AM-like energy.
            if 12 <= self._frame % 44 <= 28:
                offset = 0.08 * self.settings.span_hz
                envelope = 0.07 * (1.0 + 0.55 * np.sin(2 * np.pi * 1_100 * t))
                iq += envelope * np.exp(2j * np.pi * offset * t)
            if 4 <= self._frame % 31 <= 11:
                offset = -0.20 * self.settings.span_hz
                envelope = 0.055 * (1.0 + 0.4 * np.sin(2 * np.pi * 700 * t))
                iq += envelope * np.exp(2j * np.pi * offset * t)
            # Slowly drifting carrier.
            drift = 0.035 * self.settings.span_hz * math.sin(self._frame / 45)
            iq += 0.055 * np.exp(
                2j * np.pi * (0.34 * self.settings.span_hz + drift) * t
            )
            self._sample_index += size
            self._frame += 1
            yield iq.astype(np.complex64)
            time.sleep(1.0 / self.settings.refresh_rate)

    def set_centre(self, frequency_hz: int) -> None:
        self.centre_hz = frequency_hz

    def set_lna_gain(self, gain_db: int) -> None:
        self.lna_gain_db = gain_db

    def set_vga_gain(self, gain_db: int) -> None:
        self.vga_gain_db = gain_db

    def close(self) -> None:
        self._running = False
