"""Streaming AM demodulation and audio conditioning."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy import signal

from .config import Config


FloatArray = npt.NDArray[np.float32]
ComplexArray = npt.NDArray[np.complex64]


@dataclass(slots=True)
class DemodulatedBlock:
    audio: FloatArray
    signal_dbfs: float
    peak_dbfs: float


class Demodulator:
    """Stateful 2 MS/s complex-IQ to 48 kHz AM audio pipeline."""

    DECIMATION = 20  # 2 MHz -> 100 kHz before envelope detection

    def __init__(self, config: Config, frequency_offset_hz: float = 0.0) -> None:
        self.config = config
        if config.sample_rate % self.DECIMATION:
            raise ValueError("sample rate must be divisible by the channel decimation")
        self.channel_rate = config.sample_rate // self.DECIMATION
        self.frequency_offset_hz = frequency_offset_hz
        self._mixer_phase = 0.0

        # A linear-phase channel filter rejects adjacent channels before
        # decimation. 129 taps is efficient in scipy's compiled lfilter.
        self._channel_taps = signal.firwin(
            129,
            config.channel_cutoff_hz,
            fs=config.sample_rate,
            window=("kaiser", 7.0),
        ).astype(np.float32)
        self._channel_zi = np.zeros(len(self._channel_taps) - 1, dtype=np.complex64)

        # Remove the large AM carrier/DC term after envelope detection.
        dc_pole = 0.995
        self._dc_b = np.array([1.0, -1.0], dtype=np.float32)
        self._dc_a = np.array([1.0, -dc_pole], dtype=np.float32)
        self._dc_zi = np.zeros(1, dtype=np.float32)

        self._audio_sos = signal.butter(
            6,
            config.audio_cutoff_hz,
            btype="lowpass",
            fs=self.channel_rate,
            output="sos",
        ).astype(np.float32)
        self._audio_zi = np.zeros((self._audio_sos.shape[0], 2), dtype=np.float32)
        self._agc_gain = 1.0

    def reset(self) -> None:
        self._channel_zi.fill(0)
        self._dc_zi.fill(0)
        self._audio_zi.fill(0)
        self._agc_gain = 1.0
        self._mixer_phase = 0.0

    def process(self, iq: ComplexArray) -> DemodulatedBlock:
        if iq.size == 0:
            return DemodulatedBlock(np.empty(0, dtype=np.float32), -140.0, -140.0)

        # Remove tuner/ADC DC before measuring or demodulating.
        centered = iq - np.mean(iq, dtype=np.complex128)
        if self.frequency_offset_hz:
            phase_step = -2.0 * np.pi * self.frequency_offset_hz / self.config.sample_rate
            phases = self._mixer_phase + phase_step * np.arange(iq.size, dtype=np.float64)
            centered = centered * np.exp(1j * phases).astype(np.complex64)
            self._mixer_phase = float((phases[-1] + phase_step) % (2.0 * np.pi))
        channel, self._channel_zi = signal.lfilter(
            self._channel_taps,
            np.array([1.0], dtype=np.float32),
            centered,
            zi=self._channel_zi,
        )
        channel = channel[:: self.DECIMATION].astype(np.complex64, copy=False)

        power = float(np.mean(np.abs(channel) ** 2, dtype=np.float64))
        peak = float(np.max(np.abs(channel), initial=0.0))
        signal_dbfs = 10.0 * np.log10(max(power, 1e-14))
        peak_dbfs = 20.0 * np.log10(max(peak, 1e-7))

        # AM envelope detection is the magnitude of the complex analytic signal.
        envelope = np.abs(channel).astype(np.float32, copy=False)
        audio, self._dc_zi = signal.lfilter(
            self._dc_b,
            self._dc_a,
            envelope,
            zi=self._dc_zi,
        )
        audio, self._audio_zi = signal.sosfilt(self._audio_sos, audio, zi=self._audio_zi)

        # Exact rational conversion: 100 kHz * 12/25 = 48 kHz.
        audio = signal.resample_poly(audio, 12, 25, window=("kaiser", 7.0)).astype(np.float32)
        audio = self._apply_agc(audio)
        return DemodulatedBlock(audio, signal_dbfs, peak_dbfs)

    def _apply_agc(self, audio: FloatArray) -> FloatArray:
        if audio.size == 0:
            return audio
        rms = float(np.sqrt(np.mean(audio * audio, dtype=np.float64) + 1e-12))
        desired = float(np.clip(0.16 / rms, 0.2, 35.0))
        # Gain falls quickly on a strong signal and rises slowly on a weak one.
        coefficient = 0.35 if desired < self._agc_gain else 0.06
        self._agc_gain += coefficient * (desired - self._agc_gain)
        conditioned = audio * np.float32(self._agc_gain)
        # Smooth soft limiting prevents hard clipping and remains within [-0.98, 0.98].
        conditioned = np.tanh(conditioned * np.float32(1.25)) * np.float32(0.98)
        return conditioned.astype(np.float32, copy=False)
