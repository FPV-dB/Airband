"""CLI integration and interactive runtime for the ANSI waterfall."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from .config import (
    WaterfallSettings,
    argparse_frequency,
    format_frequency,
    zoomed_range,
)
from .markers import load_markers
from .processing import SpectrumProcessor, crop_spectrum, resample_spectrum
from .renderer import ANSIWaterfallRenderer, calculate_layout
from .sources import DemoIQSource, HackRFWaterfallSource, IQSource
from .state import (
    ActivityTracker,
    PeakPersistence,
    SignalTrack,
    SpectrumStatistics,
    WaterfallHistory,
    WaterfallRow,
)
from .terminal import KeyboardInput, TerminalSession

RECEIVE_ONLY_NOTICE = (
    "Airband waterfall is receive-only, uncalibrated hobbyist software. "
    "It must not be used for aviation operations or safety decisions."
)


def build_waterfall_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="airband waterfall",
        description="Interactive receive-only HackRF ANSI spectrum waterfall.",
    )
    parser.add_argument("--waterfall-start", type=argparse_frequency, default=118_000_000)
    parser.add_argument("--waterfall-end", type=argparse_frequency, default=137_000_000)
    parser.add_argument("--sample-rate", type=argparse_frequency)
    parser.add_argument("--fft-size", type=int, default=4096)
    parser.add_argument("--refresh-rate", type=float, default=15.0)
    parser.add_argument("--lna-gain", type=int, default=24)
    parser.add_argument("--vga-gain", type=int, default=20)
    parser.add_argument("--serial")
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument(
        "--colour",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    parser.add_argument("--true-colour", action="store_true")
    parser.add_argument(
        "--palette",
        choices=("viridis", "fire", "ice", "classic"),
        default="viridis",
    )
    persistence = parser.add_mutually_exclusive_group()
    persistence.add_argument("--persistence", type=int, default=8, metavar="ROWS")
    persistence.add_argument(
        "--no-persistence",
        dest="persistence",
        action="store_const",
        const=0,
    )
    parser.add_argument("--averaging", type=float, default=0.65)
    parser.add_argument(
        "--auto-scale",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    parser.add_argument("--minimum-db", type=float, default=-90.0)
    parser.add_argument("--maximum-db", type=float, default=-25.0)
    parser.add_argument("--activity-threshold", type=float, default=8.0, metavar="DB")
    parser.add_argument("--markers", type=Path)
    parser.add_argument(
        "--window",
        choices=("hann", "hamming", "blackman", "kaiser", "flattop"),
        default="hann",
    )
    parser.add_argument(
        "--dc-removal",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--accept-legal", action="store_true")
    parser.add_argument(
        "--frames",
        type=int,
        help=argparse.SUPPRESS,
    )
    return parser


def settings_from_args(arguments: Sequence[str]) -> WaterfallSettings:
    parser = build_waterfall_parser()
    args = parser.parse_args(arguments)
    settings = WaterfallSettings(
        start_hz=args.waterfall_start,
        end_hz=args.waterfall_end,
        sample_rate=args.sample_rate,
        fft_size=args.fft_size,
        refresh_rate=args.refresh_rate,
        lna_gain_db=args.lna_gain,
        vga_gain_db=args.vga_gain,
        serial=args.serial,
        reverse=args.reverse,
        colour=args.colour,
        true_colour=args.true_colour,
        palette=args.palette,
        persistence_rows=args.persistence,
        averaging=args.averaging,
        auto_scale=args.auto_scale,
        minimum_db=args.minimum_db,
        maximum_db=args.maximum_db,
        activity_threshold_db=args.activity_threshold,
        markers_path=args.markers,
        demo=args.demo,
        window=args.window,
        dc_removal=args.dc_removal,
        frame_limit=args.frames,
    )
    try:
        settings.validate()
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    return settings


class WaterfallApplication:
    def __init__(
        self,
        settings: WaterfallSettings,
        source: IQSource,
    ) -> None:
        self.settings = settings
        self.source = source
        self.original_start_hz = settings.start_hz
        self.original_end_hz = settings.end_hz
        self.view_start_hz = settings.start_hz
        self.view_end_hz = settings.end_hz
        self.capture_centre_hz = settings.centre_hz
        self.processor = SpectrumProcessor(
            settings.effective_sample_rate,
            settings.fft_size,
            window=settings.window,
            dc_removal=settings.dc_removal,
            averaging=settings.averaging,
        )
        self.statistics = SpectrumStatistics(
            automatic=settings.auto_scale,
            manual_minimum_db=settings.minimum_db,
            manual_maximum_db=settings.maximum_db,
        )
        self.persistence = PeakPersistence(settings.persistence_rows)
        self.activity = ActivityTracker(settings.activity_threshold_db)
        self.history = WaterfallHistory(80)
        self.markers = load_markers(settings.markers_path)
        self.renderer = ANSIWaterfallRenderer()
        self.keyboard = KeyboardInput()
        self.paused = False
        self.help_visible = False
        self.busy_visible = False
        self.show_markers = settings.show_markers
        self.colour = settings.colour and "NO_COLOR" not in os.environ
        self.track: SignalTrack | None = None
        self.running = True
        self.fps = 0.0
        self._render_times: list[float] = []

    @property
    def capture_start_hz(self) -> int:
        return self.capture_centre_hz - self.settings.effective_sample_rate // 2

    @property
    def capture_end_hz(self) -> int:
        return self.capture_centre_hz + self.settings.effective_sample_rate // 2

    @property
    def bandwidth_warning(self) -> str | None:
        fraction = (
            (self.view_end_hz - self.view_start_hz)
            / self.settings.effective_sample_rate
        )
        if fraction > 0.90:
            return (
                f"{fraction * 100:.1f}% of nominal capture; "
                "edge response may be degraded"
            )
        if fraction > 0.80:
            return "displayed range approaches the practical capture edges"
        return None

    def _reset_analysis(self, *, clear_occupancy: bool = True) -> None:
        self.processor.reset()
        self.persistence.reset()
        self.statistics.reset()
        self.history.clear()
        if clear_occupancy:
            self.activity.reset()
        self.track = None

    def _retune(self, centre_hz: int) -> None:
        if centre_hz != self.capture_centre_hz:
            self.source.set_centre(centre_hz)
            self.capture_centre_hz = centre_hz
        self._reset_analysis()

    def _shift(self, direction: int) -> None:
        span = self.view_end_hz - self.view_start_hz
        delta = max(1_000, int(span * 0.10)) * direction
        start = self.view_start_hz + delta
        end = self.view_end_hz + delta
        if start < 1_000_000 or end > 6_000_000_000:
            return
        self.view_start_hz, self.view_end_hz = start, end
        edge_margin = self.settings.effective_sample_rate * 0.01
        if start < self.capture_start_hz + edge_margin or end > self.capture_end_hz - edge_margin:
            self._retune(start + (end - start) // 2)
        else:
            self._reset_analysis()

    def _zoom(self, factor: float) -> None:
        start, end = zoomed_range(self.view_start_hz, self.view_end_hz, factor)
        maximum_span = int(self.settings.effective_sample_rate * 0.98)
        if end - start > maximum_span:
            centre = start + (end - start) // 2
            start = centre - maximum_span // 2
            end = centre + maximum_span // 2
        self.view_start_hz, self.view_end_hz = start, end
        if start < self.capture_start_hz or end > self.capture_end_hz:
            self._retune(start + (end - start) // 2)
        else:
            self._reset_analysis(clear_occupancy=False)

    def _reset_view(self) -> None:
        self.view_start_hz = self.original_start_hz
        self.view_end_hz = self.original_end_hz
        self.source.set_lna_gain(self.settings.lna_gain_db)
        self.source.set_vga_gain(self.settings.vga_gain_db)
        self.statistics.automatic = self.settings.auto_scale
        self.colour = self.settings.colour and "NO_COLOR" not in os.environ
        self.show_markers = True
        self._retune(self.settings.centre_hz)

    def _handle_action(self, action: str) -> None:
        if action == "quit":
            self.running = False
        elif action == "pause":
            self.paused = not self.paused
        elif action == "left":
            self._shift(-1)
        elif action == "right":
            self._shift(1)
        elif action == "zoom_in":
            self._zoom(0.5)
        elif action == "zoom_out":
            self._zoom(2.0)
        elif action == "vga_down":
            self.source.set_vga_gain(max(0, self.source.vga_gain_db - 2))
        elif action == "vga_up":
            self.source.set_vga_gain(min(62, self.source.vga_gain_db + 2))
        elif action == "lna_down":
            self.source.set_lna_gain(max(0, self.source.lna_gain_db - 8))
        elif action == "lna_up":
            self.source.set_lna_gain(min(40, self.source.lna_gain_db + 8))
        elif action == "auto_scale":
            self.statistics.automatic = not self.statistics.automatic
        elif action == "colour":
            self.colour = not self.colour
        elif action == "markers":
            self.show_markers = not self.show_markers
        elif action == "reset":
            self._reset_view()
        elif action == "help":
            self.help_visible = not self.help_visible
            self.busy_visible = False
        elif action == "busy":
            self.busy_visible = not self.busy_visible
            self.help_visible = False
        elif action == "track":
            self.track = (
                None
                if self.track is not None
                else SignalTrack(self.statistics.peak_frequency_hz)
            )

    def _render(self, terminal: TerminalSession) -> None:
        terminal.write(
            self.renderer.render(
                start_hz=self.view_start_hz,
                end_hz=self.view_end_hz,
                capture_centre_hz=self.capture_centre_hz,
                sample_rate=self.settings.effective_sample_rate,
                fft_size=self.settings.fft_size,
                lna_gain_db=self.source.lna_gain_db,
                vga_gain_db=self.source.vga_gain_db,
                statistics=self.statistics,
                history=self.history,
                markers=self.markers,
                show_markers=self.show_markers,
                colour=self.colour,
                true_colour=self.settings.true_colour,
                palette=self.settings.palette,
                reverse=self.settings.reverse,
                paused=self.paused,
                fps=self.fps,
                dropped_blocks=self.source.dropped_blocks,
                help_visible=self.help_visible,
                busy_visible=self.busy_visible,
                activity=self.activity,
                track=self.track,
                bandwidth_warning=self.bandwidth_warning,
            )
        )

    def run(self) -> int:
        rendered_frames = 0
        next_render = 0.0
        try:
            self.source.start()
            with TerminalSession() as terminal:
                for iq in self.source.samples():
                    for action in self.keyboard.poll():
                        self._handle_action(action)
                    if not self.running:
                        break
                    now = time.monotonic()
                    if now < next_render:
                        continue
                    next_render = now + 1.0 / self.settings.refresh_rate
                    columns, rows = self.renderer.terminal_size()
                    layout = calculate_layout(
                        columns,
                        rows,
                        self.help_visible or self.busy_visible,
                    )
                    if not self.paused:
                        frame = self.processor.process(iq, self.capture_centre_hz, now)
                        cropped = crop_spectrum(
                            frame,
                            self.view_start_hz,
                            self.view_end_hz,
                        )
                        power = resample_spectrum(cropped.power_dbfs, layout.columns)
                        intensity = self.statistics.update(
                            power,
                            self.view_start_hz,
                            self.view_end_hz,
                        )
                        active = self.activity.update(
                            power,
                            self.statistics.noise_floor_db,
                            self.view_start_hz,
                            self.view_end_hz,
                        )
                        if self.track is not None:
                            self.track.update(
                                power,
                                self.view_start_hz,
                                self.view_end_hz,
                                self.statistics.noise_floor_db,
                                now,
                            )
                        self.history.append(
                            WaterfallRow(
                                self.persistence.apply(intensity),
                                active,
                                now,
                            )
                        )
                    self._render_times.append(now)
                    self._render_times = [
                        value for value in self._render_times if now - value <= 1.0
                    ]
                    self.fps = float(len(self._render_times))
                    self._render(terminal)
                    rendered_frames += 1
                    if (
                        self.settings.frame_limit is not None
                        and rendered_frames >= self.settings.frame_limit
                    ):
                        break
        finally:
            self.source.close()
        return 0


def _confirm_receive_only(accepted: bool) -> bool:
    if accepted:
        return True
    if sys.stdin.isatty() and sys.stdout.isatty():
        print(RECEIVE_ONLY_NOTICE)
        return input("Continue with receive-only HackRF mode? [Y]: ").strip().casefold() == "y"
    return False


def run_waterfall_cli(arguments: Sequence[str]) -> int:
    settings = settings_from_args(arguments)
    if not settings.demo and not _confirm_receive_only("--accept-legal" in arguments):
        print(
            "Waterfall did not open the HackRF. Use --accept-legal for an "
            "explicit non-interactive receive-only run.",
            file=sys.stderr,
        )
        return 2
    warning = settings.bandwidth_warning
    if warning:
        print(f"Airband waterfall warning: {warning}", file=sys.stderr)
    if not sys.stdout.isatty() and settings.frame_limit is None:
        print(
            "Airband waterfall requires an interactive terminal "
            "(or the diagnostic --frames option).",
            file=sys.stderr,
        )
        return 2
    source: IQSource = (
        DemoIQSource(settings)
        if settings.demo
        else HackRFWaterfallSource(settings)
    )
    return WaterfallApplication(settings, source).run()
