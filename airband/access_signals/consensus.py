"""Repeat consensus and public observation construction."""

from __future__ import annotations

from collections import Counter

import numpy as np

from .models import AccessSignalObservation, ProtocolCandidate


def observation_from_candidates(
    *,
    protocol: str,
    label: str,
    frequency_hz: float,
    pulse_count: int,
    candidates: list[ProtocolCandidate],
    base_confidence: float,
    attributes: dict[str, object] | None = None,
) -> AccessSignalObservation | None:
    if not candidates:
        return None
    counts = Counter(candidate.payload for candidate in candidates)
    payload, agreeing = counts.most_common(1)[0]
    matching = [candidate for candidate in candidates if candidate.payload == payload]
    residual = float(np.mean([candidate.timing_residual for candidate in matching]))
    timing_score = max(0.0, 1.0 - residual * 2.5)
    agreement = agreeing / len(candidates)
    repeat_bonus = min(0.12, 0.04 * max(0, agreeing - 1))
    confidence = min(
        0.99,
        base_confidence + 0.14 * timing_score + 0.10 * agreement + repeat_bonus,
    )
    return AccessSignalObservation(
        protocol=protocol,
        label=label,
        confidence=confidence,
        frequency_hz=frequency_hz,
        frames_observed=len(candidates),
        frames_agreeing=agreeing,
        timing_unit_us=float(np.median([candidate.timing_unit_us for candidate in matching])),
        timing_residual_percent=residual * 100,
        integrity=matching[0].integrity,
        frame_hex=payload.hex(),
        frame_format=matching[0].frame_format,
        symbol_count=matching[0].symbol_count,
        pulse_count=pulse_count,
        attributes=dict(attributes or {}),
    )
