"""Optimal ordered-point clustering into fixed-bandwidth receiver windows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .bandwidth import BandwidthCalculator


@dataclass(slots=True, frozen=True)
class FrequencyCluster:
    indices: tuple[int, ...]
    minimum_hz: int
    maximum_hz: int
    span_hz: int
    center_hz: int


def cluster_frequencies(
    frequencies_hz: Sequence[int],
    usable_bandwidth_hz: int,
    max_channels: int,
) -> tuple[FrequencyCluster, ...]:
    """Dynamic-programming partition minimizing windows, then unused bandwidth."""
    ordered = sorted(enumerate(frequencies_hz), key=lambda item: item[1])
    count = len(ordered)
    # dp[i] = (window count, unused bandwidth, clusters from i onward)
    dp: list[tuple[int, int, tuple[FrequencyCluster, ...]] | None] = [None] * (count + 1)
    dp[count] = (0, 0, ())
    for start in range(count - 1, -1, -1):
        best: tuple[int, int, tuple[FrequencyCluster, ...]] | None = None
        for end in range(start, min(count, start + max_channels)):
            values = [ordered[index][1] for index in range(start, end + 1)]
            span = BandwidthCalculator.span(values)
            if span > usable_bandwidth_hz:
                break
            tail = dp[end + 1]
            assert tail is not None
            cluster = FrequencyCluster(
                indices=tuple(ordered[index][0] for index in range(start, end + 1)),
                minimum_hz=min(values),
                maximum_hz=max(values),
                span_hz=span,
                center_hz=BandwidthCalculator.centre(values),
            )
            candidate = (
                1 + tail[0],
                usable_bandwidth_hz - span + tail[1],
                (cluster, *tail[2]),
            )
            if best is None or candidate[:2] < best[:2]:
                best = candidate
        dp[start] = best
    result = dp[0]
    return result[2] if result else ()
