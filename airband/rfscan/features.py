"""Feature extraction for isolated wideband RF events."""

from __future__ import annotations

import math
from math import gcd

import numpy as np
from scipy import signal

from .models import RFEvent, SignalFeatures


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


class FeatureExtractor:
    """Extract bounded, relative measurements without inventing calibrated dBm."""

    DTMF_LOW = (697.0, 770.0, 852.0, 941.0)
    DTMF_HIGH = (1209.0, 1336.0, 1477.0, 1633.0)

    def __init__(self, maximum_samples: int = 300_000) -> None:
        self.maximum_samples = max(4096, maximum_samples)

    @staticmethod
    def _spectral_flatness(values: np.ndarray) -> float:
        linear = np.maximum(10.0 ** (values / 10.0), 1e-20)
        return float(np.exp(np.mean(np.log(linear))) / np.mean(linear))

    def _channel_audio(
        self,
        event: RFEvent,
    ) -> tuple[np.ndarray, np.ndarray, float]:
        if not event.iq_blocks:
            return np.array([]), np.array([]), float(event.sample_rate)
        iq = np.concatenate(event.iq_blocks)
        original_size = iq.size
        if iq.size > self.maximum_samples:
            indexes = np.linspace(0, iq.size - 1, self.maximum_samples).astype(np.int64)
            iq = iq[indexes]
            effective_rate = event.sample_rate * self.maximum_samples / original_size
        else:
            effective_rate = float(event.sample_rate)
        offset_hz = event.centre_frequency_hz - event.capture_centre_hz
        indexes = np.arange(iq.size, dtype=np.float64)
        baseband = iq * np.exp(-2j * np.pi * offset_hz * indexes / effective_rate)
        cutoff = min(
            effective_rate * 0.40,
            max(6_000.0, event.bandwidth_hz * 0.75),
        )
        if effective_rate > cutoff * 2.2 and baseband.size > 64:
            sos = signal.butter(4, cutoff, btype="lowpass", fs=effective_rate, output="sos")
            baseband = signal.sosfilt(sos, baseband)
        decimation = max(1, int(effective_rate // 96_000))
        baseband = baseband[::decimation]
        audio_rate = effective_rate / decimation
        amplitude_audio = np.abs(baseband)
        amplitude_audio -= np.mean(amplitude_audio)
        fm_audio = np.angle(baseband[1:] * np.conj(baseband[:-1]))
        fm_audio -= np.mean(fm_audio)
        return amplitude_audio, fm_audio, audio_rate

    def demodulate_audio(
        self,
        event: RFEvent,
        mode: str,
        output_rate: int = 48_000,
    ) -> tuple[np.ndarray, int]:
        """Return normalized AM-envelope or FM-discriminator event audio."""
        am_audio, fm_audio, source_rate = self._channel_audio(event)
        audio = fm_audio if mode.casefold() in ("fm", "nfm", "fsk") else am_audio
        if audio.size == 0:
            return np.array([], dtype=np.float32), output_rate
        source_rate_int = max(1, round(source_rate))
        divisor = gcd(source_rate_int, output_rate)
        audio = signal.resample_poly(
            audio,
            output_rate // divisor,
            source_rate_int // divisor,
        )
        peak = float(np.max(np.abs(audio)))
        if peak > 1e-8:
            audio = 0.92 * audio / peak
        return np.asarray(audio, dtype=np.float32), output_rate

    @staticmethod
    def _voice_score(audio: np.ndarray, rate: float) -> tuple[float, tuple[float, ...]]:
        if audio.size < 64:
            return 0.0, ()
        windowed = audio * np.hanning(audio.size)
        spectrum = np.abs(np.fft.rfft(windowed)) ** 2
        frequencies = np.fft.rfftfreq(audio.size, 1 / rate)
        audible = (frequencies >= 100) & (frequencies <= min(10_000, rate / 2))
        speech = (frequencies >= 300) & (frequencies <= 3_400)
        total = float(np.sum(spectrum[audible])) + 1e-12
        speech_ratio = float(np.sum(spectrum[speech])) / total
        probabilities = spectrum[audible] / total
        entropy = -float(np.sum(probabilities * np.log(probabilities + 1e-15)))
        entropy /= max(1.0, math.log(max(2, probabilities.size)))
        score = _clamp((speech_ratio - 0.28) / 0.62) * _clamp(entropy / 0.72)
        peak_indexes, properties = signal.find_peaks(
            spectrum,
            height=max(float(np.max(spectrum)) * 0.12, 1e-12),
            distance=max(1, int(40 * audio.size / rate)),
        )
        ranked = sorted(
            peak_indexes,
            key=lambda index: properties["peak_heights"][list(peak_indexes).index(index)],
            reverse=True,
        )[:4]
        tones = tuple(sorted(float(frequencies[index]) for index in ranked))
        return score, tones

    @classmethod
    def _dtmf_tones(cls, tones: tuple[float, ...]) -> tuple[float, ...]:
        matched: list[float] = []
        for group in (cls.DTMF_LOW, cls.DTMF_HIGH):
            candidates = [
                expected
                for expected in group
                if any(abs(actual - expected) <= expected * 0.025 for actual in tones)
            ]
            if candidates:
                matched.append(min(candidates))
        return tuple(matched) if len(matched) == 2 else ()

    @staticmethod
    def _frequency_states(fm_audio: np.ndarray) -> tuple[int, float, float | None]:
        if fm_audio.size < 128 or float(np.std(fm_audio)) < 1e-6:
            return 1, 0.0, None
        clipped = fm_audio[
            (fm_audio >= np.percentile(fm_audio, 2))
            & (fm_audio <= np.percentile(fm_audio, 98))
        ]
        histogram, _ = np.histogram(clipped, bins=41)
        peaks, properties = signal.find_peaks(
            histogram,
            prominence=max(2.0, float(np.max(histogram)) * 0.08),
            distance=4,
        )
        states = max(1, min(8, len(peaks)))
        prominence = (
            float(np.sum(properties.get("prominences", ()))) / max(1.0, np.sum(histogram))
        )
        fsk_likelihood = _clamp(prominence * 5.0) if states >= 2 else 0.0
        centred = clipped >= np.median(clipped)
        transitions = int(np.count_nonzero(centred[1:] != centred[:-1]))
        symbol_rate = transitions / max(1e-6, clipped.size)
        return states, fsk_likelihood, symbol_rate

    def extract(self, event: RFEvent) -> SignalFeatures:
        detections = event.detections
        peaks = [detection.peak_dbfs for detection in detections] or [-120.0]
        means = [detection.mean_dbfs for detection in detections] or [-120.0]
        noise = [detection.noise_dbfs for detection in detections] or [-120.0]
        first_centre = detections[0].centre_hz if detections else event.capture_centre_hz
        last_centre = detections[-1].centre_hz if detections else first_centre
        spectra = (
            np.vstack(event.spectrum_snapshots)
            if event.spectrum_snapshots
            else np.array([means], dtype=np.float64)
        )
        flatness = self._spectral_flatness(np.mean(spectra, axis=0))

        amplitude_audio, fm_audio, audio_rate = self._channel_audio(event)
        amplitude = (
            np.abs(np.concatenate(event.iq_blocks))
            if event.iq_blocks
            else np.array([0.0])
        )
        rms = float(np.sqrt(np.mean(amplitude * amplitude) + 1e-12))
        crest = float(np.max(amplitude) / max(rms, 1e-6))
        centred_amplitude = amplitude - np.mean(amplitude)
        variance = float(np.var(centred_amplitude))
        kurtosis = (
            float(np.mean(centred_amplitude**4) / max(variance**2, 1e-12))
            if variance > 0
            else 0.0
        )
        modulation_depth = float(np.std(amplitude) / max(np.mean(amplitude), 1e-6))
        am_voice, am_tones = self._voice_score(amplitude_audio, audio_rate)
        fm_voice, fm_tones = self._voice_score(fm_audio, audio_rate)
        states, fsk_likelihood, transition_ratio = self._frequency_states(fm_audio)
        symbol_rate = (
            transition_ratio * audio_rate * 2.0
            if transition_ratio is not None
            else None
        )
        fm_variation = float(np.std(fm_audio)) if fm_audio.size else 0.0
        am_likelihood = _clamp(modulation_depth / 0.55)
        fm_likelihood = _clamp(fm_variation / 0.35)
        tones = self._dtmf_tones(tuple(sorted(set((*am_tones, *fm_tones)))))
        if not tones:
            tones = am_tones if am_voice >= fm_voice else fm_tones

        return SignalFeatures(
            centre_frequency_hz=event.centre_frequency_hz,
            bandwidth_hz=event.bandwidth_hz,
            duration_seconds=event.duration_seconds,
            peak_power_dbfs=max(peaks),
            mean_power_dbfs=float(np.mean(means)),
            noise_floor_dbfs=float(np.median(noise)),
            snr_db=max(peaks) - float(np.median(noise)),
            frequency_drift_hz=float(last_centre - first_centre),
            duty_cycle=1.0,
            crest_factor=crest,
            kurtosis=kurtosis,
            spectral_flatness=flatness,
            modulation_depth=modulation_depth,
            am_likelihood=am_likelihood,
            fm_likelihood=fm_likelihood,
            fsk_likelihood=fsk_likelihood,
            speech_likelihood=max(am_voice, fm_voice),
            frequency_states=states,
            symbol_rate_estimate=symbol_rate,
            tone_frequencies_hz=tones,
        )
