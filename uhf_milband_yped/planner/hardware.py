"""SDR capabilities consumed by the planner."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class HardwareCapabilities:
    driver: str
    display_name: str
    usable_bandwidth_hz: int
    connected_devices: int
    max_channels_per_device: int = 4

    @classmethod
    def for_driver(cls, driver: str, connected_devices: int) -> "HardwareCapabilities":
        profiles = {
            "hackrf": ("HackRF One", 1_600_000),
            "rtlsdr": ("RTL-SDR", 1_600_000),
            "airspy": ("Airspy", 8_000_000),
            "sdrplay": ("SDRplay", 8_000_000),
        }
        name, bandwidth = profiles.get(driver, (driver.upper(), 1_600_000))
        return cls(driver, name, bandwidth, max(0, connected_devices))
