"""Composable, conservative heuristic classifiers for RF events."""

from __future__ import annotations

from typing import Protocol

from .models import SignalClassification, SignalFeatures


class SignalClassifier(Protocol):
    def classify(self, features: SignalFeatures) -> SignalClassification | None: ...


def _result(
    label: str,
    confidence: float,
    features: SignalFeatures,
    **attributes: object,
) -> SignalClassification:
    return SignalClassification(
        label=label,
        confidence=max(0.0, min(0.99, confidence)),
        centre_frequency_hz=features.centre_frequency_hz,
        bandwidth_hz=features.bandwidth_hz,
        duration_seconds=features.duration_seconds,
        attributes=attributes,
    )


class PocsagCandidateClassifier:
    def classify(self, features: SignalFeatures) -> SignalClassification | None:
        if (
            features.frequency_states != 2
            or features.fsk_likelihood < 0.45
            or not 1_500 <= features.bandwidth_hz <= 25_000
            or features.duration_seconds < 0.08
        ):
            return None
        rates = (512, 1200, 2400)
        estimate = features.symbol_rate_estimate or 0.0
        nearest = min(rates, key=lambda rate: abs(rate - estimate))
        rate_fit = max(0.0, 1.0 - abs(nearest - estimate) / nearest)
        if rate_fit < 0.60:
            return None
        confidence = 0.55 + 0.25 * features.fsk_likelihood + 0.15 * rate_fit
        return _result(
            "pocsag_candidate",
            confidence,
            features,
            baud_rate_guess=nearest,
            frequency_states=2,
            sync_detected=False,
            decoder_status="not run",
        )


class DTMFClassifier:
    LOW = (697, 770, 852, 941)
    HIGH = (1209, 1336, 1477, 1633)

    def classify(self, features: SignalFeatures) -> SignalClassification | None:
        tones = features.tone_frequencies_hz
        if len(tones) != 2:
            return None
        low = any(abs(tones[0] - value) <= value * 0.025 for value in self.LOW)
        high = any(abs(tones[1] - value) <= value * 0.025 for value in self.HIGH)
        if not (low and high):
            return None
        return _result("dtmf", 0.90, features, tones_hz=list(tones))


class TwoLevelFSKClassifier:
    def classify(self, features: SignalFeatures) -> SignalClassification | None:
        if features.frequency_states != 2 or features.fsk_likelihood < 0.35:
            return None
        return _result(
            "2_fsk",
            0.48 + 0.42 * features.fsk_likelihood,
            features,
            symbol_rate_estimate=features.symbol_rate_estimate,
            frequency_states=2,
        )


class AnalogueVoiceClassifier:
    def classify(self, features: SignalFeatures) -> SignalClassification | None:
        if features.speech_likelihood < 0.35 or features.duration_seconds < 0.20:
            return None
        mode = "am" if features.am_likelihood >= features.fm_likelihood else "nfm"
        confidence = 0.45 + 0.48 * features.speech_likelihood
        return _result(
            f"{mode}_voice_like",
            confidence,
            features,
            mode_guess=mode.upper(),
            speech_score=round(features.speech_likelihood, 3),
        )


class PureToneClassifier:
    def classify(self, features: SignalFeatures) -> SignalClassification | None:
        if not features.tone_frequencies_hz or features.speech_likelihood >= 0.30:
            return None
        return _result(
            "pure_tone",
            0.72,
            features,
            tones_hz=list(features.tone_frequencies_hz),
        )


class CarrierClassifier:
    def classify(self, features: SignalFeatures) -> SignalClassification | None:
        narrow = features.bandwidth_hz <= 7_500
        quiet = features.modulation_depth < 0.18 and features.fsk_likelihood < 0.25
        if not (narrow and quiet):
            return None
        return _result(
            "continuous_carrier" if features.duration_seconds >= 2.0 else "carrier",
            0.78 if features.duration_seconds >= 2.0 else 0.65,
            features,
        )


class UnknownClassifier:
    def classify(self, features: SignalFeatures) -> SignalClassification:
        label = (
            "unknown_continuous"
            if features.duration_seconds >= 2.0
            else "unknown_burst"
        )
        return _result(
            label,
            0.35,
            features,
            likely_frequency_states=features.frequency_states,
            symbol_rate_estimate=features.symbol_rate_estimate,
        )


class ClassifierRegistry:
    def __init__(self, classifiers: tuple[SignalClassifier, ...] | None = None) -> None:
        self.classifiers = classifiers or (
            PocsagCandidateClassifier(),
            DTMFClassifier(),
            TwoLevelFSKClassifier(),
            AnalogueVoiceClassifier(),
            PureToneClassifier(),
            CarrierClassifier(),
        )
        self.fallback = UnknownClassifier()

    def classify(self, features: SignalFeatures) -> SignalClassification:
        candidates = [
            result
            for classifier in self.classifiers
            if (result := classifier.classify(features)) is not None
        ]
        return max(candidates, key=lambda result: result.confidence) if candidates else self.fallback.classify(features)
