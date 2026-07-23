"""Batched ANSI 256-colour and monochrome waterfall renderer."""

from __future__ import annotations

import itertools
import shutil
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .config import format_frequency
from .markers import FrequencyMarker, marker_columns
from .state import ActivityTracker, SignalTrack, SpectrumStatistics, WaterfallHistory

MONOCHROME_LEVELS = ",░▒▓█"
ANSI_MARKER_COLOURS = {
    "red": 196,
    "green": 46,
    "yellow": 226,
    "blue": 39,
    "magenta": 201,
    "cyan": 51,
    "white": 15,
}
PALETTES_256 = {
    "viridis": (17, 18, 19, 20, 21, 27, 33, 39, 45, 51, 50, 49, 48, 47, 82, 118, 154, 190, 226),
    "fire": (16, 52, 88, 124, 160, 196, 202, 208, 214, 220, 226, 227, 229, 231),
    "ice": (16, 17, 18, 19, 20, 21, 27, 33, 39, 45, 51, 87, 123, 159, 195, 231),
    "classic": (16, 17, 18, 19, 20, 21, 27, 33, 39, 45, 51, 87, 123, 159, 195, 231),
}


@dataclass(slots=True, frozen=True)
class WaterfallLayout:
    columns: int
    rows: int
    waterfall_rows: int


def calculate_layout(columns: int, rows: int, overlay: bool = False) -> WaterfallLayout:
    safe_columns = max(40, columns)
    reserved = 10 if overlay else 7
    return WaterfallLayout(
        columns=safe_columns,
        rows=max(12, rows),
        waterfall_rows=max(3, rows - reserved),
    )


def intensity_index(value: float, levels: int) -> int:
    return min(levels - 1, max(0, int(round(float(value) * (levels - 1)))))


def intensity_to_monochrome(value: float) -> str:
    return MONOCHROME_LEVELS[intensity_index(value, len(MONOCHROME_LEVELS))]


def intensity_to_256(value: float, palette: str) -> int:
    colours = PALETTES_256[palette]
    return colours[intensity_index(value, len(colours))]


def _true_colour(value: float, palette: str) -> tuple[int, int, int]:
    value = min(1.0, max(0.0, value))
    if palette == "fire":
        return (
            min(255, int(420 * value)),
            min(255, int(max(0.0, value - 0.35) * 390)),
            min(255, int(max(0.0, value - 0.78) * 1150)),
        )
    if palette == "ice":
        return (int(80 * value), int(210 * value), int(255 * value))
    # Compact perceptual approximation suitable for terminal display.
    return (
        int(60 + 190 * value),
        int(20 + 225 * np.sqrt(value)),
        int(90 + 150 * (1.0 - abs(2 * value - 1))),
    )


def _place_text(canvas: list[str], position: int, text: str) -> bool:
    position = max(0, min(len(canvas) - len(text), position))
    if position < 0 or any(canvas[index] != " " for index in range(position, position + len(text))):
        return False
    canvas[position : position + len(text)] = text
    return True


def frequency_ticks(start_hz: int, end_hz: int, columns: int) -> tuple[str, str]:
    ticks = [" "] * columns
    labels = [" "] * columns
    candidates = [0.0, 0.5, 1.0]
    if columns >= 80:
        candidates.extend((0.25, 0.75))
    if columns >= 120:
        candidates.extend((0.125, 0.375, 0.625, 0.875))
    for fraction in sorted(set(candidates)):
        column = min(columns - 1, round(fraction * (columns - 1)))
        ticks[column] = "┼" if fraction not in (0.0, 1.0) else "│"
        frequency = start_hz + fraction * (end_hz - start_hz)
        label = f"{frequency / 1e6:.3f}"
        desired = column - len(label) // 2
        _place_text(labels, desired, label)
    return "".join(ticks), "".join(labels)


class ANSIWaterfallRenderer:
    def __init__(self) -> None:
        self.last_size = (0, 0)

    def terminal_size(self) -> tuple[int, int]:
        size = shutil.get_terminal_size((100, 30))
        return size.columns, size.lines

    def render_row(
        self,
        intensity: npt.NDArray[np.float64],
        *,
        colour: bool,
        true_colour: bool,
        palette: str,
        active: npt.NDArray[np.bool_] | None = None,
    ) -> str:
        if not colour:
            return "".join(intensity_to_monochrome(value) for value in intensity)
        if true_colour:
            keys = []
            for index, value in enumerate(intensity):
                red, green, blue = _true_colour(float(value), palette)
                highlighted = bool(active[index]) if active is not None else False
                if highlighted:
                    red, green, blue = (
                        min(255, red + 55),
                        min(255, green + 55),
                        min(255, blue + 55),
                    )
                keys.append((red, green, blue, highlighted))
            parts: list[str] = []
            for key, run in itertools.groupby(keys):
                red, green, blue, highlighted = key
                length = sum(1 for _ in run)
                foreground = "\x1b[1m" if highlighted else ""
                parts.append(f"{foreground}\x1b[48;2;{red};{green};{blue}m{' ' * length}")
            return "".join(parts) + "\x1b[0m"
        keys = []
        for index, value in enumerate(intensity):
            highlighted = bool(active[index]) if active is not None else False
            colour_index = (
                231 if highlighted else intensity_to_256(float(value), palette)
            )
            keys.append((colour_index, highlighted))
        parts = []
        for (colour_index, highlighted), run in itertools.groupby(keys):
            length = sum(1 for _ in run)
            foreground = "\x1b[1m" if highlighted else ""
            parts.append(f"{foreground}\x1b[48;5;{colour_index}m{' ' * length}")
        return "".join(parts) + "\x1b[0m"

    def _marker_line(
        self,
        markers: tuple[FrequencyMarker, ...],
        start_hz: int,
        end_hz: int,
        columns: int,
        colour: bool,
    ) -> str:
        canvas = [" "] * columns
        colours: list[str | None] = [None] * columns
        for column, marker in marker_columns(markers, start_hz, end_hz, columns):
            canvas[column] = "│"
            marker_colour = marker.colour or "cyan"
            colours[column] = marker_colour
            label_start = min(max(0, column + 1), max(0, columns - len(marker.label)))
            if _place_text(canvas, label_start, marker.label):
                colours[label_start : label_start + len(marker.label)] = [
                    marker_colour
                ] * len(marker.label)
        line = "".join(canvas)
        if colour and markers:
            parts: list[str] = []
            for marker_colour, group in itertools.groupby(
                zip(canvas, colours, strict=True),
                key=lambda item: item[1],
            ):
                text = "".join(character for character, _ in group)
                if marker_colour is None:
                    parts.append(f"\x1b[0m{text}")
                else:
                    parts.append(
                        f"\x1b[38;5;{ANSI_MARKER_COLOURS[marker_colour]}m{text}"
                    )
            return "".join(parts) + "\x1b[0m"
        return line

    def render(
        self,
        *,
        start_hz: int,
        end_hz: int,
        capture_centre_hz: int,
        sample_rate: int,
        fft_size: int,
        lna_gain_db: int,
        vga_gain_db: int,
        statistics: SpectrumStatistics,
        history: WaterfallHistory,
        markers: tuple[FrequencyMarker, ...],
        show_markers: bool,
        colour: bool,
        true_colour: bool,
        palette: str,
        reverse: bool,
        paused: bool,
        fps: float,
        dropped_blocks: int,
        help_visible: bool,
        busy_visible: bool,
        activity: ActivityTracker,
        track: SignalTrack | None,
        bandwidth_warning: str | None,
    ) -> str:
        columns, rows = self.terminal_size()
        layout = calculate_layout(columns, rows, help_visible or busy_visible)
        self.last_size = (layout.columns, layout.rows)
        mode = "AUTO" if statistics.automatic else "MANUAL"
        state = "PAUSED" if paused else "RUN"
        header = (
            f"AIRBAND WATERFALL · RX ONLY · {state} · {mode} | "
            f"NOISE {statistics.noise_floor_db:.1f} | "
            f"PEAK {statistics.peak_db:.1f} | "
            f"SNR {statistics.peak_db - statistics.noise_floor_db:.1f} dB"
        )[: layout.columns].ljust(layout.columns)
        detail = (
            f"{format_frequency(start_hz)}  ◀  {format_frequency(capture_centre_hz)}  ▶  "
            f"{format_frequency(end_hz)} | SR {sample_rate / 1e6:g}M | "
            f"FFT {fft_size} | LNA {lna_gain_db} | VGA {vga_gain_db}"
        )[: layout.columns].ljust(layout.columns)
        ticks, labels = frequency_ticks(start_hz, end_hz, layout.columns)
        lines = [header, detail, ticks, labels]
        if bandwidth_warning:
            warning = f"⚠ CAPTURE EDGE WARNING: {bandwidth_warning}"
            lines.append(warning[: layout.columns].ljust(layout.columns))
        if show_markers:
            lines.append(
                self._marker_line(markers, start_hz, end_hz, layout.columns, colour)
            )
        else:
            lines.append(" " * layout.columns)

        if help_visible:
            help_lines = (
                "q/Esc quit · Space/p pause · ←/→ shift · +/- zoom",
                "g/G VGA down/up · l/L LNA down/up · a auto scale",
                "c colour · m markers · r reset · T track peak · b occupancy · h help",
                "Measurements are relative dBFS; HackRF power is not calibrated dBm.",
            )
            lines.extend(line[: layout.columns].ljust(layout.columns) for line in help_lines)
        elif busy_visible:
            occupancy = activity.occupancy_percent
            if occupancy.size:
                strongest = np.argsort(occupancy)[-3:][::-1]
                for rank, column in enumerate(strongest, 1):
                    frequency = start_hz + column / max(1, occupancy.size - 1) * (end_hz - start_hz)
                    text = (
                        f"BUSY {rank}: {frequency / 1e6:.6f} MHz · "
                        f"{occupancy[column]:5.1f}% occupancy"
                    )
                    lines.append(text[: layout.columns].ljust(layout.columns))
            else:
                lines.append("Occupancy is still collecting data.".ljust(layout.columns))
        if track is not None:
            tracking = (
                f"TRACK {track.frequency_hz / 1e6:.6f} MHz · "
                f"{track.power_db:.1f} dBFS · SNR {track.snr_db:.1f} dB · "
                f"BW {track.bandwidth_hz / 1e3:.1f} kHz · "
                f"AGE {track.age_seconds:.1f}s · DRIFT {track.drift_hz:+.0f} Hz"
            )
            lines.append(tracking[: layout.columns].ljust(layout.columns))

        available = max(1, layout.rows - len(lines) - 1)
        history.resize(available)
        rows_to_draw = history.rows(reverse=reverse)
        blank = np.zeros(layout.columns)
        inactive = np.zeros(layout.columns, dtype=np.bool_)
        for index in range(available):
            if index < len(rows_to_draw):
                row = rows_to_draw[index]
                values = row.intensity
                active = row.active
                if values.size != layout.columns:
                    values = np.interp(
                        np.linspace(0, 1, layout.columns),
                        np.linspace(0, 1, values.size),
                        values,
                    )
                    active = np.interp(
                        np.linspace(0, 1, layout.columns),
                        np.linspace(0, 1, row.active.size),
                        row.active.astype(float),
                    ) >= 0.5
            else:
                values, active = blank, inactive
            lines.append(
                self.render_row(
                    values,
                    colour=colour,
                    true_colour=true_colour,
                    palette=palette,
                    active=active,
                )
            )
        status = (
            f"{fps:4.1f} FPS · drops {dropped_blocks} · "
            f"activity {activity.transmission_count} · "
            f"last {activity.last_active_frequency_hz / 1e6:.6f} MHz"
            if activity.last_active_frequency_hz is not None
            else f"{fps:4.1f} FPS · drops {dropped_blocks} · no sustained activity"
        )
        lines.append(status[: layout.columns].ljust(layout.columns))
        return "\x1b[H" + "\n".join(lines[: layout.rows]) + "\x1b[J"
