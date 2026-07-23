"""Optional ANSI startup animation, isolated from receiver and DSP threads."""

from __future__ import annotations

import math
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import TextIO

from .australia_ansi import Palette, centre_ansi_line, get_australia_art
from .themes import get_theme

class BootPhase(str, Enum):
    PROBING = "PROBING"
    SELF_TEST = "SELF_TEST"
    ACQUIRING = "ACQUIRING"
    READY = "READY"
    FAILED = "FAILED"


@dataclass(slots=True)
class StartupStatus:
    hackrf_found: bool
    device_connected: bool
    audio_available: bool
    dsp_ready: bool
    recorder_ready: bool
    frequency_hz: int
    sample_rate: int
    audio_rate: int
    device_name: str = "HackRF One"
    library_name: str = "libhackrf"
    audio_enabled: bool = True
    recording_enabled: bool = True
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        audio_ok = self.audio_available or not self.audio_enabled
        recorder_ok = self.recorder_ready or not self.recording_enabled
        return (
            self.hackrf_found
            and self.device_connected
            and audio_ok
            and self.dsp_ready
            and recorder_ok
            and not self.errors
        )


class BootAnimator:
    """Render bounded-duration terminal effects from already-probed state."""

    CSI = "\x1b["

    def __init__(
        self,
        enabled: bool = True,
        theme: str = "avionics",
        duration: float = 2.5,
        use_unicode: bool = True,
        menu_theme: str = "instrument",
        database_label: str = "ERSA 09 JUL 2026 · 1,272 AM CHANNELS",
        map_style: str = "ansi",
        stream: TextIO | None = None,
    ) -> None:
        self.enabled = enabled
        self.theme = theme
        self.duration = max(0.0, duration)
        self.use_unicode = use_unicode
        self.stream = stream if stream is not None else sys.stdout
        self.menu_theme = get_theme(menu_theme)
        self.database_label = database_label
        self.map_style = map_style
        self.phase = BootPhase.PROBING
        self.color = "NO_COLOR" not in os.environ
        terminal_size = shutil.get_terminal_size((80, 24))
        self.width = max(48, min(100, terminal_size.columns))
        self.height = max(12, terminal_size.lines)

    @property
    def active(self) -> bool:
        is_tty = getattr(self.stream, "isatty", lambda: False)()
        return self.enabled and is_tty

    def _write(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def _paint(self, text: str, code: str) -> str:
        return f"{self.CSI}{code}m{text}{self.CSI}0m" if self.color else text

    def _status_word(self, value: bool, disabled: bool = False) -> str:
        if disabled:
            return self._paint("DISABLED", "33")
        return self._paint("OK", "32") if value else self._paint("FAIL", "31")

    def format_checks(self, status: StartupStatus) -> list[str]:
        checks = (
            ("USB DEVICE", status.device_connected, False),
            (status.library_name.upper(), status.hackrf_found, False),
            ("DSP ENGINE", status.dsp_ready, False),
            ("AM FILTER", status.dsp_ready, False),
            ("AUDIO OUTPUT", status.audio_available, not status.audio_enabled),
            ("RECORDING SYSTEM", status.recorder_ready, not status.recording_enabled),
        )
        result = []
        for label, value, disabled in checks:
            dots = "." * max(3, 30 - len(label))
            result.append(f" {label} {dots} {self._status_word(value, disabled)}")
        result.append(" NOISE CALIBRATION ........... PENDING")
        return result

    def show_error(self, component: str, message: str) -> None:
        self.phase = BootPhase.FAILED
        self._write(f"\n{self._paint('STARTUP ERROR', '31;1')} [{component}]\n{message}\n")

    def _header(self, status: StartupStatus) -> str:
        rule = "=" * min(57, self.width)
        title = f"{status.device_name.upper()} AIRBAND RECEIVER"
        return f"{rule}\n{title:^{len(rule)}}\n{rule}\n"

    def _frame(self, content: str) -> None:
        # Clear the complete viewport before every frame so shell prompts or
        # wrapped launch arguments can never bleed into the instrument panel.
        self._write(f"{self.CSI}2J{self.CSI}H{content}{self.CSI}J")

    def _sleep_until(self, deadline: float, seconds: float) -> None:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(seconds, remaining))

    def _radar_splash(self, deadline: float, duration: float) -> None:
        """Animate a sweep around static branding; never rotate the title."""
        if duration <= 0:
            return
        if self.use_unicode:
            sweeps = (
                ("◜", "◞"),
                ("▲", "▼"),
                ("◝", "◟"),
                ("╱", "╲"),
                ("─", "─"),
                ("◟", "◝"),
                ("▼", "▲"),
                ("◞", "◜"),
                ("╲", "╱"),
                ("│", "│"),
            )
            borders = self.menu_theme.border_style
            horizontal, vertical = borders.horizontal, borders.vertical
            corners = (
                borders.top_left,
                borders.top_right,
                borders.bottom_left,
                borders.bottom_right,
            )
        else:
            sweeps = (
                ("\\", "/"),
                ("^", "v"),
                ("/", "\\"),
                ("|", "|"),
                ("-", "-"),
                ("\\", "/"),
                ("v", "^"),
                ("/", "\\"),
                ("-", "-"),
                ("|", "|"),
            )
            horizontal, vertical = "-", "|"
            corners = ("+", "+", "+", "+")

        box_width = max(46, min(64, self.width))
        inner_width = box_width - 2
        top_border = corners[0] + horizontal * inner_width + corners[1]
        bottom_border = corners[2] + horizontal * inner_width + corners[3]

        def row(text: str = "", colour: str | None = None) -> str:
            centered = text.center(inner_width)
            if colour:
                centered = self._paint(centered, colour)
            return vertical + centered + vertical

        frame_duration = duration / len(sweeps)
        for upper, lower in sweeps:
            if time.monotonic() >= deadline:
                break
            content = "\n".join(
                (
                    self._paint(top_border, self.menu_theme.panel_style),
                    row(),
                    row(upper, self.menu_theme.success_style),
                    row("AIRBAND SDR", self.menu_theme.title_style),
                    row(lower, self.menu_theme.success_style),
                    row(),
                    row("Airport Frequency Monitor", self.menu_theme.muted_style),
                    row(),
                    self._paint(bottom_border, self.menu_theme.panel_style),
                )
            )
            self._frame(content)
            self._sleep_until(deadline, frame_duration)

    def _australia_splash(self, deadline: float, duration: float) -> None:
        """Render bitmap-derived Australia art without runtime image processing."""
        if self.map_style == "none":
            art: tuple[str, ...] = ()
        else:
            art = tuple(
                get_australia_art(
                    self.width,
                    palette=Palette.DARK,
                    unicode_supported=(
                        self.use_unicode and self.map_style != "ascii"
                    ),
                    color_supported=(
                        self.color and self.map_style == "ansi"
                    ),
                )
            )
            # Keep the complete map, title, and database line on short
            # terminals by selecting a smaller pre-generated variant.
            if len(art) > self.height - 4:
                art = tuple(
                    get_australia_art(
                        56,
                        palette=Palette.DARK,
                        unicode_supported=(
                            self.use_unicode and self.map_style != "ascii"
                        ),
                        color_supported=(
                            self.color and self.map_style == "ansi"
                        ),
                    )
                )
            if len(art) > self.height - 4:
                art = ()
        label = self.database_label.replace("·", "-" if not self.use_unicode else "·")
        frames = max(1, min(10, round(duration / 0.08)))
        frame_duration = duration / frames
        for frame in range(frames):
            if time.monotonic() >= deadline:
                break
            title_code = "36;1" if frame % 2 == 0 else "36"
            rendered = [
                self._paint("AIRBAND AUSTRALIA".center(self.width), title_code),
                "",
            ]
            rendered.extend(centre_ansi_line(line, self.width) for line in art)
            rendered.extend(("", self._paint(label.center(self.width), "37;2")))
            self._frame("\n".join(rendered))
            self._sleep_until(deadline, frame_duration)

    def _spectrum_line(self, frame: int) -> str:
        chars = " .:-=+*#%@" if not self.use_unicode else "▁▂▃▄▅▆▇█"
        width = max(24, self.width - 4)
        values = []
        for column in range(width):
            carrier = math.exp(-((column - (width * 0.62)) / (width * 0.06)) ** 2)
            wave = 0.25 + 0.20 * math.sin(column * 0.42 + frame * 0.55)
            level = max(0.0, min(1.0, wave + carrier * 0.75))
            values.append(chars[round(level * (len(chars) - 1))])
        return "".join(values)

    def _scope_line(self, frame: int) -> str:
        width = max(24, self.width - 4)
        if not self.use_unicode:
            return "".join("/" if (i + frame) % 17 == 0 else "\\" if (i + frame) % 17 == 1 else "-" for i in range(width))
        return "".join("╱" if (i + frame) % 17 == 0 else "╲" if (i + frame) % 17 == 1 else "─" for i in range(width))

    def _waterfall(self, frame: int, rows: int = 5) -> str:
        chars = " .:-=+*#%@" if not self.use_unicode else " .:░▒▓█"
        width = max(24, self.width - 4)
        lines = []
        for row in range(rows):
            centre = (width * 0.52) + math.sin((frame - row) * 0.45) * width * 0.08
            line = []
            for column in range(width):
                distance = abs(column - centre) / max(1.0, width * 0.13)
                level = max(0.0, 1.0 - distance) * (0.75 + 0.25 * math.sin(frame + row))
                line.append(chars[round(level * (len(chars) - 1))])
            lines.append("".join(line))
        return "\n".join(lines)

    def _progress(self, label: str, fraction: float) -> str:
        width = 12
        filled = min(width, max(0, round(width * fraction)))
        full, empty = ("#", "-") if not self.use_unicode else ("■", "□")
        return f"{label}\n[{full * filled}{empty * (width - filled)}]"

    def _ready_screen(self, status: StartupStatus) -> str:
        rule = "-" * min(57, self.width)
        return (
            f"{rule}\n"
            f" Frequency     {status.frequency_hz / 1e6:.3f} MHz\n"
            " Mode          AM\n"
            f" Sample Rate   {status.sample_rate / 1e6:.3f} MS/s\n"
            f" Audio         {status.audio_rate / 1000:.0f} kHz"
            f"{' (disabled)' if not status.audio_enabled else ''}\n"
            " Squelch       ARMED\n"
            f" Recording     {'ENABLED' if status.recording_enabled else 'DISABLED'}\n"
            f"{rule}\n"
            f"{'RECEIVER READY':^{len(rule)}}"
        )

    def run_splash(self) -> None:
        """Show branding before legal acknowledgement; performs no probing."""
        if not self.active:
            return
        duration = min(1.0, self.duration)
        deadline = time.monotonic() + duration
        # The alternate screen preserves the user's shell while guaranteeing
        # that its prompt/launch command cannot appear inside the splash.
        self._write(f"{self.CSI}?1049h{self.CSI}2J{self.CSI}H{self.CSI}?25l")
        try:
            self._australia_splash(deadline, duration)
        finally:
            self._write(f"{self.CSI}?25h{self.CSI}?1049l")

    def run(self, startup_status: StartupStatus, show_splash: bool = True) -> None:
        """Render using only supplied probe results; never probes hardware itself."""
        if not self.active:
            return
        started = time.monotonic()
        deadline = started + self.duration
        self._write(f"{self.CSI}?25l")
        try:
            if show_splash and startup_status.ready:
                splash_duration = min(1.0, self.duration * 0.40)
                splash_deadline = min(deadline, started + splash_duration)
                self._radar_splash(splash_deadline, splash_duration)
            self.phase = BootPhase.SELF_TEST
            checks = self.format_checks(startup_status)
            visible: list[str] = []
            for line in checks:
                visible.append(line)
                self._frame(self._header(startup_status) + "\n".join(visible))
                self._sleep_until(deadline, min(0.08, self.duration / max(1, len(checks) * 3)))

            if not startup_status.ready:
                for component, message in startup_status.errors.items():
                    self.show_error(component, message)
                self.phase = BootPhase.FAILED
                return

            self.phase = BootPhase.ACQUIRING
            frame = 0
            while time.monotonic() < deadline - min(0.22, self.duration * 0.12):
                if self.theme == "minimal":
                    effect = self._progress("PREPARING NOISE CALIBRATION", 0.75)
                elif self.theme == "spectrum":
                    effect = "SIMULATED SELF-TEST SPECTRUM\n" + self._spectrum_line(frame)
                elif self.theme == "waterfall":
                    effect = "RF WATERFALL ACTIVATION\n" + self._waterfall(frame)
                else:
                    cycle = frame % 3
                    if cycle == 0:
                        effect = "SIMULATED SELF-TEST SPECTRUM\n" + self._spectrum_line(frame)
                    elif cycle == 1:
                        effect = "OSCILLOSCOPE SWEEP\n" + self._scope_line(frame)
                    else:
                        effect = "RF WATERFALL ACTIVATION\n" + self._waterfall(frame, 3)
                fraction = min(1.0, (time.monotonic() - started) / max(self.duration, 0.001))
                acquisition = (
                    self._progress("SEARCHING", max(0.2, fraction))
                    if fraction < 0.65
                    else self._progress("PREPARING NOISE CALIBRATION", fraction)
                )
                self._frame(self._header(startup_status) + effect + "\n\n" + acquisition)
                frame += 1
                self._sleep_until(deadline, 0.055)

            self.phase = BootPhase.READY
            self._frame(self._ready_screen(startup_status))
            self._sleep_until(deadline, max(0.0, deadline - time.monotonic()))
        finally:
            self._write(f"{self.CSI}?25h")
