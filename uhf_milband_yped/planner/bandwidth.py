"""Pure frequency-span calculations."""

from __future__ import annotations

from collections.abc import Sequence


class BandwidthCalculator:
    @staticmethod
    def span(frequencies_hz: Sequence[int]) -> int:
        return 0 if not frequencies_hz else max(frequencies_hz) - min(frequencies_hz)

    @staticmethod
    def centre(frequencies_hz: Sequence[int]) -> int:
        if not frequencies_hz:
            raise ValueError("at least one frequency is required")
        return round((min(frequencies_hz) + max(frequencies_hz)) / 2)

    @classmethod
    def fits(cls, frequencies_hz: Sequence[int], usable_bandwidth_hz: int) -> bool:
        return cls.span(frequencies_hz) <= usable_bandwidth_hz

    @staticmethod
    def windows_overlap(
        first_center_hz: int,
        first_bandwidth_hz: int,
        second_center_hz: int,
        second_bandwidth_hz: int,
    ) -> bool:
        return abs(first_center_hz - second_center_hz) * 2 < (
            first_bandwidth_hz + second_bandwidth_hz
        )
