"""Receive-only timing profiles for Security+ 1.0 and Marantec Static-49."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .consensus import observation_from_candidates
from .models import AccessSignalObservation, ProtocolCandidate, Pulse


class AccessSignalProfile(Protocol):
    key: str

    def analyse(
        self,
        pulses: tuple[Pulse, ...],
        frequency_hz: float,
    ) -> AccessSignalObservation | None: ...


def _timing_error(actual: float, expected: float) -> float:
    return abs(actual - expected) / max(expected, 1.0)


class SecurityPlusV1Profile:
    key = "secplus_v1"

    @staticmethod
    def _pack_trits(values: tuple[int, ...]) -> bytes:
        packed = bytearray()
        accumulator = 0
        count = 0
        for value in values:
            accumulator = accumulator * 3 + value
            count += 1
            if count == 5:
                packed.append(accumulator)
                accumulator = 0
                count = 0
        if count:
            packed.append(accumulator)
        return bytes(packed)

    def _packets(
        self,
        pulses: tuple[Pulse, ...],
    ) -> list[tuple[int, tuple[int, ...], float, float]]:
        packets: list[tuple[int, tuple[int, ...], float, float]] = []
        for start in range(len(pulses) - 41):
            header_low, header_high = pulses[start], pulses[start + 1]
            if header_low.level or not header_high.level or header_low.duration_us < 35_000:
                continue
            pairs = [
                (pulses[start + 2 + index * 2], pulses[start + 3 + index * 2])
                for index in range(20)
            ]
            if any(low.level or not high.level for low, high in pairs):
                continue
            unit = float(np.median([(low.duration_us + high.duration_us) / 4 for low, high in pairs]))
            if not 300 <= unit <= 800:
                continue
            header_ratio = header_high.duration_us / unit
            packet_kind = 1 if abs(header_ratio - 1) <= 0.45 else 2 if abs(header_ratio - 3) <= 0.65 else 0
            if not packet_kind:
                continue
            trits: list[int] = []
            errors = [_timing_error(header_high.duration_us, unit * (1 if packet_kind == 1 else 3))]
            valid = True
            for low, high in pairs:
                ratios = (
                    _timing_error(low.duration_us, 3 * unit) + _timing_error(high.duration_us, unit),
                    _timing_error(low.duration_us, 2 * unit) + _timing_error(high.duration_us, 2 * unit),
                    _timing_error(low.duration_us, unit) + _timing_error(high.duration_us, 3 * unit),
                )
                symbol = int(np.argmin(ratios))
                if ratios[symbol] > 0.65:
                    valid = False
                    break
                trits.append(symbol)
                errors.append(ratios[symbol] / 2)
            if valid:
                packets.append((packet_kind, tuple(trits), unit, float(np.mean(errors))))
        return packets

    def analyse(
        self,
        pulses: tuple[Pulse, ...],
        frequency_hz: float,
    ) -> AccessSignalObservation | None:
        packets = self._packets(pulses)
        candidates: list[ProtocolCandidate] = []
        for index, first in enumerate(packets[:-1]):
            second = packets[index + 1]
            if first[0] != 1 or second[0] != 2:
                continue
            payload = self._pack_trits(first[1] + second[1])
            candidates.append(
                ProtocolCandidate(
                    payload,
                    (first[2] + second[2]) / 2,
                    (first[3] + second[3]) / 2,
                    "two_packet_timing",
                    2,
                    "packed_base3_trits",
                    40,
                )
            )
        return observation_from_candidates(
            protocol=self.key,
            label="security_plus_v1_candidate",
            frequency_hz=frequency_hz,
            pulse_count=len(pulses),
            candidates=candidates,
            base_confidence=0.60,
            attributes={
                "packet_structure": "two-part ternary OOK",
            },
        )


class MarantecStatic49Profile:
    key = "marantec_static49"

    @staticmethod
    def _crc8(code: int) -> int:
        crc = 0x01
        for shift in range(48, 7, -8):
            crc ^= (code >> shift) & 0xFF
            for _ in range(8):
                crc = ((crc << 1) ^ 0x1D) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
        return crc

    @classmethod
    def _valid_payload(cls, bits: list[int]) -> bytes | None:
        if len(bits) != 49:
            return None
        code = 0
        for bit in bits:
            code = (code << 1) | bit
        if (code & 0xFF) != cls._crc8(code):
            return None
        return code.to_bytes(7, "big")

    @staticmethod
    def _estimate_unit(pulses: tuple[Pulse, ...]) -> float | None:
        short = sorted(pulse.duration_us for pulse in pulses if 300 <= pulse.duration_us <= 4_000)
        if len(short) < 20:
            return None
        return float(np.percentile(short, 25))

    def _manchester_candidates(
        self,
        pulses: tuple[Pulse, ...],
        unit: float,
    ) -> list[ProtocolCandidate]:
        candidates: list[ProtocolCandidate] = []
        runs: list[list[bool]] = [[]]
        run_errors: list[list[float]] = [[]]
        for pulse in pulses:
            multiple = round(pulse.duration_us / unit)
            if multiple not in (1, 2) or _timing_error(pulse.duration_us, multiple * unit) > 0.48:
                if runs[-1]:
                    runs.append([])
                    run_errors.append([])
                continue
            runs[-1].extend([pulse.level] * multiple)
            run_errors[-1].extend([_timing_error(pulse.duration_us, multiple * unit)] * multiple)
        for halfbits, errors in zip(runs, run_errors, strict=True):
            for offset in range(max(1, len(halfbits) - 94)):
                for lone_first in (True, False):
                    position = offset
                    bits: list[int] = []
                    if lone_first:
                        if position >= len(halfbits) or not halfbits[position]:
                            continue
                        bits.append(1)
                        position += 1
                    while len(bits) < 49 and position < len(halfbits):
                        if position + 1 >= len(halfbits):
                            bits.append(1 if not halfbits[position] else 0)
                            position += 1
                            break
                        first, second = halfbits[position : position + 2]
                        position += 2
                        if first == second:
                            break
                        bits.append(1 if (not first and second) else 0)
                    payload = self._valid_payload(bits)
                    if payload is not None:
                        used = errors[offset : min(len(errors), position)]
                        candidates.append(
                            ProtocolCandidate(
                                payload,
                                unit,
                                float(np.mean(used)) if used else 0.0,
                                "crc8_valid",
                            )
                        )
        return candidates

    def _pwm_candidates(
        self,
        pulses: tuple[Pulse, ...],
        unit: float,
    ) -> list[ProtocolCandidate]:
        candidates: list[ProtocolCandidate] = []
        for start in range(len(pulses) - 97):
            pairs = [(pulses[start + index * 2], pulses[start + index * 2 + 1]) for index in range(49)]
            if any(not mark.level or space.level for mark, space in pairs):
                continue
            bits: list[int] = []
            errors: list[float] = []
            valid = True
            for mark, space in pairs:
                zero_error = _timing_error(mark.duration_us, unit) + _timing_error(space.duration_us, 3 * unit)
                one_error = _timing_error(mark.duration_us, 3 * unit) + _timing_error(space.duration_us, unit)
                bit = int(one_error < zero_error)
                error = min(zero_error, one_error) / 2
                if error > 0.48:
                    valid = False
                    break
                bits.append(bit)
                errors.append(error)
            payload = self._valid_payload(bits) if valid else None
            if payload is not None:
                candidates.append(
                    ProtocolCandidate(
                        payload,
                        unit,
                        float(np.mean(errors)),
                        "crc8_valid",
                    )
                )
        return candidates

    def analyse(
        self,
        pulses: tuple[Pulse, ...],
        frequency_hz: float,
    ) -> AccessSignalObservation | None:
        unit = self._estimate_unit(pulses)
        if unit is None or not 450 <= unit <= 1_450:
            return None
        candidates = self._manchester_candidates(pulses, unit)
        framing = "manchester"
        if not candidates:
            candidates = self._pwm_candidates(pulses, unit)
            framing = "pwm_legacy"
        return observation_from_candidates(
            protocol=self.key,
            label="marantec_static49_candidate",
            frequency_hz=frequency_hz,
            pulse_count=len(pulses),
            candidates=candidates,
            base_confidence=0.68,
            attributes={
                "crc": "valid",
                "framing": framing,
            },
        )
