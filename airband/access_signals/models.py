"""Data contracts for receive-only access-signal observations."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True, frozen=True)
class Pulse:
    level: bool
    duration_us: float


@dataclass(slots=True, frozen=True)
class ProtocolCandidate:
    payload: bytes
    timing_unit_us: float
    timing_residual: float
    integrity: str
    packet_count: int = 1
    frame_format: str = "hex"
    symbol_count: int | None = None


@dataclass(slots=True, frozen=True)
class AccessSignalObservation:
    protocol: str
    label: str
    confidence: float
    frequency_hz: float
    frames_observed: int
    frames_agreeing: int
    timing_unit_us: float
    timing_residual_percent: float
    integrity: str
    frame_hex: str
    frame_format: str
    symbol_count: int | None
    pulse_count: int
    attributes: dict[str, object] = field(default_factory=dict)
