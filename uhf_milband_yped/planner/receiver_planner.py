"""Mission-style planning of selected channels onto SDR windows."""

from __future__ import annotations

from dataclasses import dataclass

from .bandwidth import BandwidthCalculator
from .grouping import cluster_frequencies
from .hardware import HardwareCapabilities


@dataclass(slots=True, frozen=True)
class PlannedChannel:
    frequency_hz: int
    label: str
    service: str = ""


@dataclass(slots=True, frozen=True)
class ReceiverWindow:
    number: int
    channels: tuple[PlannedChannel, ...]
    minimum_hz: int
    maximum_hz: int
    span_hz: int
    center_hz: int
    usable_bandwidth_hz: int

    @property
    def utilisation(self) -> float:
        return self.span_hz / self.usable_bandwidth_hz if self.usable_bandwidth_hz else 0.0


@dataclass(slots=True, frozen=True)
class PlannerResult:
    channels: tuple[PlannedChannel, ...]
    windows: tuple[ReceiverWindow, ...]
    hardware: HardwareCapabilities
    minimum_hz: int
    maximum_hz: int
    total_span_hz: int
    center_hz: int

    @property
    def required_receivers(self) -> int:
        return len(self.windows)

    @property
    def fits_available_hardware(self) -> bool:
        return self.required_receivers <= self.hardware.connected_devices


class ReceiverPlanner:
    def __init__(self, hardware: HardwareCapabilities) -> None:
        self.hardware = hardware

    def plan(self, channels: tuple[PlannedChannel, ...]) -> PlannerResult:
        if not channels:
            raise ValueError("at least one channel must be selected")
        frequencies = [channel.frequency_hz for channel in channels]
        clusters = cluster_frequencies(
            frequencies,
            self.hardware.usable_bandwidth_hz,
            self.hardware.max_channels_per_device,
        )
        windows = tuple(
            ReceiverWindow(
                number=number,
                channels=tuple(channels[index] for index in cluster.indices),
                minimum_hz=cluster.minimum_hz,
                maximum_hz=cluster.maximum_hz,
                span_hz=cluster.span_hz,
                center_hz=cluster.center_hz,
                usable_bandwidth_hz=self.hardware.usable_bandwidth_hz,
            )
            for number, cluster in enumerate(clusters, 1)
        )
        return PlannerResult(
            channels=channels,
            windows=windows,
            hardware=self.hardware,
            minimum_hz=min(frequencies),
            maximum_hz=max(frequencies),
            total_span_hz=BandwidthCalculator.span(frequencies),
            center_hz=BandwidthCalculator.centre(frequencies),
        )

    @staticmethod
    def suggested_groups(channels: tuple[PlannedChannel, ...]) -> dict[str, tuple[PlannedChannel, ...]]:
        categories = {
            "Airport operations": {"tower", "ground", "atis", "ctaf", "clearance"},
            "Airborne traffic": {"approach", "departure", "flight information"},
            "Emergency / guard": {"emergency", "guard"},
        }
        suggestions: dict[str, tuple[PlannedChannel, ...]] = {}
        for name, services in categories.items():
            matches = tuple(
                channel
                for channel in channels
                if any(service in channel.service.casefold() for service in services)
                or any(service in channel.label.casefold() for service in services)
            )
            if matches:
                suggestions[name] = matches
        return suggestions
