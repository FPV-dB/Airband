"""Validation and frequency parsing for the wideband waterfall."""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path

HACKRF_MIN_SAMPLE_RATE = 2_000_000
HACKRF_MAX_SAMPLE_RATE = 20_000_000
PRACTICAL_BANDWIDTH_FRACTION = 0.90
SAMPLE_RATE_CHOICES = (
    2_000_000,
    4_000_000,
    8_000_000,
    10_000_000,
    12_500_000,
    16_000_000,
    20_000_000,
)


def parse_frequency(value: str | int | float) -> int:
    """Parse decimal SI frequency suffixes or plain hertz."""
    if isinstance(value, bool):
        raise ValueError("frequency must be a number")
    if isinstance(value, (int, float)):
        frequency = int(value)
    else:
        text = value.strip().replace("_", "")
        if not text:
            raise ValueError("frequency cannot be empty")
        suffix = text[-1].casefold()
        multiplier = {"k": 1_000, "m": 1_000_000, "g": 1_000_000_000}.get(
            suffix,
            1,
        )
        if multiplier != 1:
            text = text[:-1]
        try:
            frequency = int(float(text) * multiplier)
        except ValueError as exc:
            raise ValueError(f"invalid frequency: {value}") from exc
    if frequency <= 0:
        raise ValueError("frequency must be greater than zero")
    return frequency


def argparse_frequency(value: str) -> int:
    try:
        return parse_frequency(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def automatic_sample_rate(span_hz: int) -> int:
    required = span_hz / PRACTICAL_BANDWIDTH_FRACTION
    for sample_rate in SAMPLE_RATE_CHOICES:
        if sample_rate >= required:
            return sample_rate
    if span_hz <= HACKRF_MAX_SAMPLE_RATE:
        return HACKRF_MAX_SAMPLE_RATE
    raise ValueError(
        f"requested span {span_hz / 1e6:.3f} MHz exceeds the HackRF "
        f"{HACKRF_MAX_SAMPLE_RATE / 1e6:.0f} MS/s capture limit"
    )


@dataclass(slots=True)
class WaterfallSettings:
    start_hz: int = 118_000_000
    end_hz: int = 137_000_000
    sample_rate: int | None = None
    fft_size: int = 4096
    refresh_rate: float = 15.0
    lna_gain_db: int = 24
    vga_gain_db: int = 20
    serial: str | None = None
    reverse: bool = False
    colour: bool = True
    true_colour: bool = False
    palette: str = "viridis"
    persistence_rows: int = 8
    averaging: float = 0.65
    auto_scale: bool = True
    minimum_db: float = -90.0
    maximum_db: float = -25.0
    activity_threshold_db: float = 8.0
    markers_path: Path | None = None
    show_markers: bool = True
    demo: bool = False
    window: str = "hann"
    dc_removal: bool = True
    frame_limit: int | None = None

    @property
    def span_hz(self) -> int:
        return self.end_hz - self.start_hz

    @property
    def centre_hz(self) -> int:
        return self.start_hz + self.span_hz // 2

    @property
    def effective_sample_rate(self) -> int:
        return self.sample_rate or automatic_sample_rate(self.span_hz)

    @property
    def captured_start_hz(self) -> int:
        return self.centre_hz - self.effective_sample_rate // 2

    @property
    def captured_end_hz(self) -> int:
        return self.centre_hz + self.effective_sample_rate // 2

    @property
    def bandwidth_warning(self) -> str | None:
        usable = self.effective_sample_rate * PRACTICAL_BANDWIDTH_FRACTION
        if self.span_hz > usable:
            return (
                f"{100 * self.span_hz / self.effective_sample_rate:.1f}% of "
                "nominal capture; edge response may be degraded"
            )
        if self.span_hz > self.effective_sample_rate * 0.80:
            return "requested range approaches the practical capture edges"
        return None

    def validate(self) -> None:
        if self.end_hz <= self.start_hz:
            raise ValueError("waterfall end frequency must be greater than start")
        if not 1_000_000 <= self.start_hz < self.end_hz <= 6_000_000_000:
            raise ValueError("waterfall frequencies must be between 1 MHz and 6 GHz")
        sample_rate = self.effective_sample_rate
        if not HACKRF_MIN_SAMPLE_RATE <= sample_rate <= HACKRF_MAX_SAMPLE_RATE:
            raise ValueError("sample rate must be between 2M and 20M")
        if self.span_hz > sample_rate:
            raise ValueError(
                f"requested {self.span_hz / 1e6:.3f} MHz span exceeds the "
                f"{sample_rate / 1e6:.3f} MS/s capture"
            )
        if not 256 <= self.fft_size <= 65_536 or self.fft_size & (self.fft_size - 1):
            raise ValueError("FFT size must be a power of two from 256 to 65536")
        if not 1.0 <= self.refresh_rate <= 30.0:
            raise ValueError("refresh rate must be between 1 and 30 FPS")
        if self.lna_gain_db not in range(0, 41, 8):
            raise ValueError("LNA gain must be 0–40 dB in 8 dB steps")
        if not 0 <= self.vga_gain_db <= 62 or self.vga_gain_db % 2:
            raise ValueError("VGA gain must be 0–62 dB in 2 dB steps")
        if not 0 <= self.persistence_rows <= 10_000:
            raise ValueError("persistence must be between 0 and 10000 rows")
        if not 0.0 <= self.averaging < 1.0:
            raise ValueError("averaging must be at least 0 and less than 1")
        if self.maximum_db <= self.minimum_db:
            raise ValueError("maximum dB must be greater than minimum dB")
        if self.palette not in ("viridis", "fire", "ice", "classic"):
            raise ValueError("palette must be viridis, fire, ice, or classic")
        if self.window not in ("hann", "hamming", "blackman", "kaiser", "flattop"):
            raise ValueError("unsupported FFT window")
        if self.frame_limit is not None and self.frame_limit <= 0:
            raise ValueError("frame limit must be greater than zero")
        if self.markers_path is not None:
            self.markers_path = self.markers_path.expanduser()

    def with_view(self, start_hz: int, end_hz: int) -> "WaterfallSettings":
        """Return settings for a retuned range while preserving analysis options."""
        values = {
            field: getattr(self, field)
            for field in self.__dataclass_fields__
        }
        values["start_hz"] = int(start_hz)
        values["end_hz"] = int(end_hz)
        result = WaterfallSettings(**values)
        result.validate()
        return result


def format_frequency(frequency_hz: float, decimals: int = 3) -> str:
    return f"{frequency_hz / 1e6:.{decimals}f} MHz"


def safe_fft_bin_width(sample_rate: int, fft_size: int) -> float:
    return sample_rate / fft_size


def nearest_even_gain(value: float, minimum: int, maximum: int) -> int:
    return int(max(minimum, min(maximum, 2 * round(value / 2))))


def zoomed_range(
    start_hz: int,
    end_hz: int,
    factor: float,
    minimum_span_hz: int = 25_000,
) -> tuple[int, int]:
    centre = start_hz + (end_hz - start_hz) / 2
    span = max(minimum_span_hz, int(math.ceil((end_hz - start_hz) * factor)))
    return int(round(centre - span / 2)), int(round(centre + span / 2))
