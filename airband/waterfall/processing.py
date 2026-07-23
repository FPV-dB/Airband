"""Hardware-independent FFT and spectrum-column processing."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


def make_window(name: str, size: int) -> npt.NDArray[np.float64]:
    if name == "hann":
        return np.hanning(size)
    if name == "hamming":
        return np.hamming(size)
    if name == "blackman":
        return np.blackman(size)
    if name == "kaiser":
        return np.kaiser(size, 8.6)
    if name == "flattop":
        # Five-term flat-top window; useful for amplitude comparisons.
        index = np.arange(size)
        phase = 2 * np.pi * index / max(1, size - 1)
        return (
            0.21557895
            - 0.41663158 * np.cos(phase)
            + 0.277263158 * np.cos(2 * phase)
            - 0.083578947 * np.cos(3 * phase)
            + 0.006947368 * np.cos(4 * phase)
        )
    raise ValueError(f"unsupported window: {name}")


@dataclass(slots=True, frozen=True)
class SpectrumFrame:
    frequencies_hz: npt.NDArray[np.float64]
    power_dbfs: npt.NDArray[np.float64]
    timestamp: float


class SpectrumProcessor:
    def __init__(
        self,
        sample_rate: int,
        fft_size: int,
        *,
        window: str = "hann",
        dc_removal: bool = True,
        averaging: float = 0.65,
    ) -> None:
        self.sample_rate = sample_rate
        self.fft_size = fft_size
        self.window_name = window
        self.dc_removal = dc_removal
        self.averaging = averaging
        self._window = make_window(window, fft_size).astype(np.float32)
        self._window_scale = max(float(np.sum(self._window)), 1.0)
        self._smoothed: npt.NDArray[np.float64] | None = None

    def reset(self) -> None:
        self._smoothed = None

    def process(
        self,
        iq: npt.NDArray[np.complex64],
        centre_hz: int,
        timestamp: float,
    ) -> SpectrumFrame:
        if iq.size < self.fft_size:
            padded = np.zeros(self.fft_size, dtype=np.complex64)
            padded[-iq.size :] = iq
            samples = padded
        else:
            samples = np.asarray(iq[-self.fft_size :], dtype=np.complex64).copy()
        if self.dc_removal:
            samples -= np.mean(samples)
        spectrum = np.fft.fftshift(np.fft.fft(samples * self._window))
        power = 20.0 * np.log10(np.abs(spectrum) / self._window_scale + 1e-12)
        if self._smoothed is None or self._smoothed.shape != power.shape:
            smoothed = power
        else:
            smoothed = self.averaging * self._smoothed + (1.0 - self.averaging) * power
        self._smoothed = smoothed
        offsets = np.fft.fftshift(np.fft.fftfreq(self.fft_size, 1 / self.sample_rate))
        return SpectrumFrame(
            frequencies_hz=centre_hz + offsets,
            power_dbfs=smoothed.copy(),
            timestamp=timestamp,
        )


def crop_spectrum(
    frame: SpectrumFrame,
    start_hz: int,
    end_hz: int,
) -> SpectrumFrame:
    mask = (frame.frequencies_hz >= start_hz) & (frame.frequencies_hz <= end_hz)
    if not np.any(mask):
        raise ValueError("requested display range is outside captured spectrum")
    return SpectrumFrame(
        frame.frequencies_hz[mask],
        frame.power_dbfs[mask],
        frame.timestamp,
    )


def resample_spectrum(
    power_db: npt.ArrayLike,
    columns: int,
) -> npt.NDArray[np.float64]:
    values = np.asarray(power_db, dtype=np.float64)
    if columns <= 0:
        raise ValueError("terminal columns must be positive")
    if values.size == 0:
        return np.full(columns, -120.0)
    if values.size == columns:
        return values.copy()
    if values.size > columns:
        # A high percentile retains narrow signals without letting a single
        # pathological bin dominate every terminal column.
        return np.array(
            [np.percentile(group, 90) for group in np.array_split(values, columns)],
            dtype=np.float64,
        )
    source = np.linspace(0.0, 1.0, values.size)
    target = np.linspace(0.0, 1.0, columns)
    return np.interp(target, source, values)


def frequency_to_fft_bin(
    frequency_hz: float,
    centre_hz: float,
    sample_rate: float,
    fft_size: int,
) -> int | None:
    offset = frequency_hz - centre_hz
    if offset < -sample_rate / 2 or offset > sample_rate / 2:
        return None
    shifted = (offset + sample_rate / 2) / sample_rate
    return min(fft_size - 1, max(0, int(round(shifted * (fft_size - 1)))))
