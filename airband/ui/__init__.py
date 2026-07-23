"""ANSI console display and non-blocking keyboard input."""

from __future__ import annotations

import os
import select
import shutil
import sys
import termios
import textwrap
import time
import tty
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ..config import Config
from ..frequencies import Channel, FrequencyDatabase
from ..liveatc import LiveATCDatabase, describe_liveatc, open_liveatc_airport
from ..planner import PlannerResult, ReceiverPlanner
from ..squelch import SquelchState
from .external_services import save_external_services
from .themes import available_themes, get_theme, save_appearance


class Command(str, Enum):
    FREQUENCY_UP = "frequency_up"
    FREQUENCY_DOWN = "frequency_down"
    SQUELCH_UP = "squelch_up"
    SQUELCH_DOWN = "squelch_down"
    TOGGLE_RECORDING = "toggle_recording"
    NEXT_MEMORY = "next_memory"
    WATERFALL = "waterfall"
    LIVEATC = "liveatc"
    STOP_LISTENING = "stop_listening"
    OPTIONS = "options"
    QUIT = "quit"


@dataclass(slots=True)
class UIStatus:
    device_name: str
    frequency_hz: int
    signal_dbfs: float = -120.0
    noise_dbfs: float = -120.0
    threshold_dbfs: float = -110.0
    squelch_state: SquelchState = SquelchState.CALIBRATING
    squelch_multiplier: float = 3.0
    recording_active: bool = False
    recording_enabled: bool = True
    transmission_seconds: float = 0.0
    recordings: int = 0
    dropped_blocks: int = 0
    underflows: int = 0
    cpu_percent: float = 0.0
    spectrum: tuple[float, ...] = ()
    channel_states: tuple[str, ...] = ()


class ConsoleUI:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.interactive = sys.stdin.isatty() and sys.stdout.isatty() and not config.headless
        self._terminal_settings: list[int | list[bytes]] | None = None
        self._last_draw = 0.0
        self._last_line = 0.0
        self.theme = get_theme(config.menu_theme)

    @property
    def colour_enabled(self) -> bool:
        return self.config.colour_enabled and "NO_COLOR" not in os.environ

    def start(self) -> None:
        if self.interactive:
            self._terminal_settings = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
            sys.stdout.write("\x1b[?25l\x1b[2J")
            sys.stdout.flush()

    def read_commands(self) -> list[Command]:
        if not self.interactive:
            return []
        commands: list[Command] = []
        while select.select([sys.stdin], [], [], 0)[0]:
            raw = os.read(sys.stdin.fileno(), 8)
            # Arrow keys begin with ESC. Give the terminal a few milliseconds
            # to supply the remainder before treating a lone ESC as "stop".
            if raw == b"\x1b" and select.select([sys.stdin], [], [], 0.02)[0]:
                raw += os.read(sys.stdin.fileno(), 7)
            key = raw.decode(errors="ignore")
            command = self.command_for_key(key)
            if command is not None:
                commands.append(command)
        return commands

    @staticmethod
    def command_for_key(key: str) -> Command | None:
        return {
            "\x1b": Command.STOP_LISTENING,
            "\x1b[A": Command.FREQUENCY_UP,
            "\x1b[B": Command.FREQUENCY_DOWN,
            "]": Command.SQUELCH_UP,
            "+": Command.SQUELCH_UP,
            "[": Command.SQUELCH_DOWN,
            "-": Command.SQUELCH_DOWN,
            "r": Command.TOGGLE_RECORDING,
            "m": Command.NEXT_MEMORY,
            "w": Command.WATERFALL,
            "W": Command.WATERFALL,
            "l": Command.LIVEATC,
            "L": Command.LIVEATC,
            "o": Command.OPTIONS,
            "q": Command.QUIT,
        }.get(key)

    def appearance_options(self, *, return_to_cbreak: bool | None = None) -> None:
        if not self.interactive:
            return
        was_receiver_active = self._terminal_settings is not None
        if return_to_cbreak is None:
            return_to_cbreak = was_receiver_active
        if was_receiver_active:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._terminal_settings)
        sys.stdout.write("\x1b[?25h\x1b[2J\x1b[H")
        sys.stdout.flush()
        try:
            while True:
                print("\x1b[2J\x1b[H", end="")
                print(
                    self.theme.draw_menu(
                        "Options",
                        (
                            ("1", f"Menu Style       {self.theme.name}"),
                            ("2", f"Colour Theme    {'Enabled' if self.config.colour_enabled else 'Monochrome'}"),
                            ("3", f"Animations      {'Enabled' if self.config.boot_animation_enabled else 'Disabled'}"),
                            ("4", f"Unicode / ASCII {'ASCII' if self.config.ascii_only else 'Unicode'}"),
                            ("5", "Preview Theme"),
                            (
                                "6",
                                "Squelch settings "
                                f"{self.config.squelch_multiplier:.2f}x / "
                                f"{self.config.squelch_hang_seconds:.2f}s",
                            ),
                            ("7", "External services"),
                            ("Esc", "Return"),
                        ),
                        colour=self.colour_enabled,
                        unicode=not self.config.ascii_only,
                    )
                )
                choice = input("\nOption: ").strip().casefold()
                if choice in ("", "esc", "q"):
                    break
                if choice == "1":
                    themes = available_themes()
                    for index, theme in enumerate(themes, 1):
                        print(f"{index:2}. {theme.name:<26} {theme.description}")
                    selected = input("Menu style number: ").strip()
                    try:
                        candidate = themes[int(selected) - 1]
                    except (ValueError, IndexError):
                        continue
                    print("\x1b[2J\x1b[H" + candidate.preview(
                        colour=self.colour_enabled,
                        unicode=not self.config.ascii_only,
                    ))
                    if input("\nApply this theme? [Y/n]: ").strip().casefold() not in ("n", "no"):
                        self.theme = candidate
                        self.config.menu_theme = candidate.key
                elif choice == "2":
                    self.config.colour_enabled = not self.config.colour_enabled
                elif choice == "3":
                    self.config.boot_animation_enabled = not self.config.boot_animation_enabled
                elif choice == "4":
                    self.config.ascii_only = not self.config.ascii_only
                elif choice == "5":
                    print("\x1b[2J\x1b[H" + self.theme.preview(
                        colour=self.colour_enabled,
                        unicode=not self.config.ascii_only,
                    ))
                    input("\nPress Enter to return...")
                elif choice == "6":
                    self._squelch_options()
                elif choice == "7":
                    self._external_services_options()
                save_appearance(
                    self.config.menu_theme,
                    self.config.boot_animation_enabled,
                    self.config.ascii_only,
                    self.config.colour_enabled,
                )
        finally:
            if return_to_cbreak:
                tty.setcbreak(sys.stdin.fileno())
                sys.stdout.write("\x1b[?25l\x1b[2J")
            else:
                sys.stdout.write("\x1b[?25h\x1b[2J\x1b[H")
            sys.stdout.flush()

    def _squelch_options(self) -> None:
        while True:
            print("\x1b[2J\x1b[H", end="")
            print(
                self.theme.draw_menu(
                    "Squelch settings",
                    (
                        (
                            "1",
                            "Threshold multiplier     "
                            f"{self.config.squelch_multiplier:.2f}x",
                        ),
                        (
                            "2",
                            "Hang time                "
                            f"{self.config.squelch_hang_seconds:.2f} seconds",
                        ),
                        ("Esc", "Return to Options"),
                    ),
                    colour=self.colour_enabled,
                    unicode=not self.config.ascii_only,
                )
            )
            print(
                "\nLower threshold values open more easily; higher values are quieter. "
                "Hang time keeps short speech pauses open."
            )
            choice = input("\nOption: ").strip().casefold()
            if choice in ("", "esc", "q"):
                return
            if choice == "1":
                value = input(
                    "Threshold multiplier (1.05–100, blank to keep current): "
                ).strip()
                if not value:
                    continue
                try:
                    multiplier = float(value)
                except ValueError:
                    input("Enter a number. Press Enter to continue...")
                    continue
                if not 1.05 <= multiplier <= 100.0:
                    input("Value must be 1.05–100. Press Enter to continue...")
                    continue
                self.config.squelch_multiplier = multiplier
            elif choice == "2":
                value = input(
                    "Hang time in seconds (0–10, blank to keep current): "
                ).strip()
                if not value:
                    continue
                try:
                    hang_seconds = float(value)
                except ValueError:
                    input("Enter a number. Press Enter to continue...")
                    continue
                if not 0.0 <= hang_seconds <= 10.0:
                    input("Value must be 0–10 seconds. Press Enter to continue...")
                    continue
                self.config.squelch_hang_seconds = hang_seconds

    def _external_services_options(self) -> None:
        while True:
            print("\x1b[2J\x1b[H", end="")
            print(
                self.theme.draw_menu(
                    "External services",
                    (
                        (
                            "1",
                            "LiveATC integration       "
                            + ("Enabled" if self.config.liveatc_enabled else "Disabled"),
                        ),
                        (
                            "2",
                            "Show unverified links     "
                            + ("Yes" if self.config.liveatc_show_unverified else "No"),
                        ),
                        (
                            "3",
                            "Confirm before opening    "
                            + ("Yes" if self.config.liveatc_confirm_before_open else "No"),
                        ),
                        ("Esc", "Return to Options"),
                    ),
                    colour=self.colour_enabled,
                    unicode=not self.config.ascii_only,
                )
            )
            print(
                "\nLiveATC coverage is separate from ERSA. Airport feeds may combine "
                "services, omit listed frequencies, or be offline."
            )
            choice = input("\nOption: ").strip().casefold()
            if choice in ("", "esc", "q"):
                return
            if choice == "1":
                self.config.liveatc_enabled = not self.config.liveatc_enabled
            elif choice == "2":
                self.config.liveatc_show_unverified = (
                    not self.config.liveatc_show_unverified
                )
            elif choice == "3":
                self.config.liveatc_confirm_before_open = (
                    not self.config.liveatc_confirm_before_open
                )
            save_external_services(
                self.config.liveatc_enabled,
                self.config.liveatc_show_unverified,
                self.config.liveatc_confirm_before_open,
            )

    @staticmethod
    def legal_banner(
        notice: str,
        width: int = 72,
        use_unicode: bool = True,
        use_color: bool = False,
    ) -> str:
        """Render a consistently padded acknowledgement banner."""
        width = max(52, min(88, width))
        inner = width - 2
        if use_unicode:
            top_left, top_right, bottom_left, bottom_right = "╭", "╮", "╰", "╯"
            horizontal, vertical = "─", "│"
        else:
            top_left = top_right = bottom_left = bottom_right = "+"
            horizontal, vertical = "-", "|"

        title = " LEGAL ACKNOWLEDGEMENT "
        remaining = inner - len(title)
        top = (
            top_left
            + horizontal * (remaining // 2)
            + title
            + horizontal * (remaining - remaining // 2)
            + top_right
        )
        bottom = bottom_left + horizontal * inner + bottom_right
        paragraphs = (
            "RECEIVE ONLY • EDUCATIONAL USE"
            if use_unicode
            else "RECEIVE ONLY - EDUCATIONAL USE",
            notice,
            "Press Y to acknowledge these conditions and continue.",
        )
        body: list[str] = []
        for paragraph_index, paragraph in enumerate(paragraphs):
            if paragraph_index:
                body.append(vertical + " " * inner + vertical)
            for line in textwrap.wrap(
                paragraph,
                width=inner - 4,
                break_long_words=False,
                break_on_hyphens=False,
            ):
                body.append(vertical + f"  {line:<{inner - 4}}  " + vertical)

        if use_color:
            cyan, amber, reset = "\x1b[36;2m", "\x1b[33;1m", "\x1b[0m"
            top = cyan + top + reset
            bottom = cyan + bottom + reset
            body = [
                (amber if "RECEIVE ONLY" in line or "Press Y" in line else cyan)
                + line
                + reset
                for line in body
            ]
        return "\n".join((top, *body, bottom))

    @staticmethod
    def receiver_plan_screen(
        result: PlannerResult,
        use_unicode: bool = True,
        menu_theme: str = "instrument",
        use_color: bool = False,
    ) -> str:
        """Render planning facts, an RF ruler, and compact receiver cards."""
        rule = "─" * 62 if use_unicode else "-" * 62
        minimum = result.minimum_hz
        maximum = result.maximum_hz
        display_span = max(maximum - minimum, result.hardware.usable_bandwidth_hz)
        ruler_min = minimum
        ruler_max = ruler_min + display_span
        width = 58

        def position(frequency_hz: int) -> int:
            return min(width - 1, max(0, round((frequency_hz - ruler_min) / display_span * (width - 1))))

        ticks = [" "] * width
        for tick in range(5):
            ticks[round(tick * (width - 1) / 4)] = "│" if use_unicode else "|"
        labels = "  ".join(
            f"{(ruler_min + display_span * tick / 4) / 1e6:7.3f}"
            for tick in range(5)
        )
        lines = [
            get_theme(menu_theme).draw_header(
                "RECEIVER PLANNER",
                "Bandwidth Mission Plan",
                width=62,
                colour=use_color,
                unicode=use_unicode,
            ),
            "Selected channels",
        ]
        for index, channel in enumerate(result.channels, 1):
            check = "✓" if use_unicode else "+"
            lines.append(f"{check} {index:2}. {channel.label:<34} {channel.frequency_hz / 1e6:9.3f}")
        lines.extend(
            (
                "",
                f"Overall span       {minimum / 1e6:.3f} → {maximum / 1e6:.3f} MHz",
                f"Total span         {result.total_span_hz / 1e6:.3f} MHz",
                f"Usable per SDR     {result.hardware.usable_bandwidth_hz / 1e6:.3f} MHz",
                f"Windows required   {result.required_receivers}",
                f"Devices connected  {result.hardware.connected_devices} × {result.hardware.display_name}",
                "",
                labels,
                "".join(ticks),
            )
        )
        marker = [" "] * width
        for index, channel in enumerate(result.channels, 1):
            marker[position(channel.frequency_hz)] = str(index % 10)
        lines.append("".join(marker))
        full = "█" if use_unicode else "#"
        for window in result.windows:
            overlay = [" "] * width
            half = window.usable_bandwidth_hz / 2
            start = position(round(window.center_hz - half))
            end = position(round(window.center_hz + half))
            for column in range(start, end + 1):
                overlay[column] = full
            lines.append(f"R{window.number:<2} {''.join(overlay)}")
        lines.append("")
        for window in result.windows:
            status = (
                "AVAILABLE"
                if window.number <= result.hardware.connected_devices
                else "NEEDS ANOTHER SDR"
            )
            lines.append(
                f"RECEIVER {window.number}  centre {window.center_hz / 1e6:.3f} MHz  "
                f"span {window.span_hz / 1e6:.3f} MHz  "
                f"use {window.utilisation * 100:4.0f}%  {status}"
            )
            for channel in window.channels:
                lines.append(f"    {channel.frequency_hz / 1e6:9.3f}  {channel.label}")
        suggestions = ReceiverPlanner.suggested_groups(result.channels)
        if suggestions:
            lines.extend(("", "Suggested monitoring sets"))
            for name, channels in suggestions.items():
                services = ", ".join(channel.service or channel.label for channel in channels)
                lines.append(f"  {name:<20} {services}")
        lines.append(rule)
        return "\n".join(lines)

    @staticmethod
    def parse_channel_numbers(selection: str, count: int) -> list[int]:
        """Parse `1`, `1, 2, 3`, or whitespace-separated channel numbers."""
        normalized = selection.replace(",", " ")
        try:
            numbers = [int(part) for part in normalized.split()]
        except ValueError as exc:
            raise ValueError("use channel numbers separated by commas, for example: 1, 2, 3") from exc
        if not numbers:
            numbers = [1]
        if any(number < 1 or number > count for number in numbers):
            raise ValueError(f"channel numbers must be between 1 and {count}")
        return list(dict.fromkeys(numbers))

    @staticmethod
    def choose_channel(
        database: FrequencyDatabase,
        prompt: str = "Airport, ICAO, service, or frequency",
        appearance: Callable[[], None] | None = None,
        config: Config | None = None,
    ) -> Channel | None:
        """Search the bundled ERSA data using ordinary cooked terminal input."""
        while True:
            query = input(f"{prompt} (blank to cancel): ").strip()
            if query.casefold() == "o" and appearance is not None:
                appearance()
                continue
            if not query:
                return None
            matches = database.search(query, limit=40)
            if not matches:
                print("No matching Australian ERSA channels. Try an airport name or ICAO code.")
                continue
            for index, channel in enumerate(matches, 1):
                print(f"{index:2}. {channel.display}")
            if len(matches) == 40:
                print("Showing the first 40 matches; use a more specific search to narrow them.")
            liveatc_record = None
            icao_codes = {channel.icao for channel in matches if channel.icao}
            if config is not None and len(icao_codes) == 1:
                liveatc_record = LiveATCDatabase().lookup(
                    next(iter(icao_codes)),
                    show_unverified=config.liveatc_show_unverified,
                )
                print(describe_liveatc(liveatc_record, enabled=config.liveatc_enabled))
            prompt_suffix = (
                ", L for LiveATC"
                if (
                    config is not None
                    and config.liveatc_enabled
                    and liveatc_record is not None
                    and liveatc_record.openable
                )
                else ""
            )
            selection = input(
                f"Select channel number{prompt_suffix}, or / for another search: "
            ).strip()
            if selection.casefold() == "o" and appearance is not None:
                appearance()
                continue
            if (
                selection.casefold() == "l"
                and config is not None
                and config.liveatc_enabled
                and liveatc_record is not None
            ):
                open_liveatc_airport(
                    liveatc_record,
                    confirm=config.liveatc_confirm_before_open,
                )
                continue
            if selection == "/":
                continue
            try:
                return matches[ConsoleUI.parse_channel_numbers(selection, len(matches))[0] - 1]
            except ValueError as exc:
                print(f"Invalid selection: {exc}")

    def select_channel(self, database: FrequencyDatabase) -> Channel | None:
        """Temporarily restore line input while opening the runtime memory menu."""
        if not self.interactive:
            return None
        if self._terminal_settings is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._terminal_settings)
        sys.stdout.write("\x1b[2J\x1b[H\x1b[?25h")
        sys.stdout.flush()
        try:
            return self.choose_channel(
                database,
                appearance=lambda: self.appearance_options(return_to_cbreak=False),
                config=self.config,
            )
        finally:
            tty.setcbreak(sys.stdin.fileno())
            sys.stdout.write("\x1b[?25l\x1b[2J")
            sys.stdout.flush()

    def open_liveatc(self, icao: str | None) -> None:
        """Open the current airport page using safe cooked terminal input."""
        if not self.interactive:
            return
        if self._terminal_settings is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._terminal_settings)
        sys.stdout.write("\x1b[2J\x1b[H\x1b[?25h")
        sys.stdout.flush()
        try:
            if not self.config.liveatc_enabled:
                print("LiveATC integration is disabled in Options → External services.")
            elif not icao:
                print(
                    "No single airport is associated with the current receiver selection. "
                    "Open Channels and select an airport first."
                )
            else:
                record = LiveATCDatabase().lookup(
                    icao,
                    show_unverified=self.config.liveatc_show_unverified,
                )
                print(describe_liveatc(record, enabled=True))
                if record.openable:
                    open_liveatc_airport(
                        record,
                        confirm=self.config.liveatc_confirm_before_open,
                    )
                else:
                    print("No eligible airport-level link is available under current settings.")
            input("\nPress Enter to return to the receiver...")
        finally:
            tty.setcbreak(sys.stdin.fileno())
            sys.stdout.write("\x1b[?25l\x1b[2J")
            sys.stdout.flush()

    @staticmethod
    def _meter(signal_dbfs: float, noise_dbfs: float, width: int = 28) -> str:
        floor = min(-20.0, noise_dbfs - 6.0)
        fraction = max(0.0, min(1.0, (signal_dbfs - floor) / (-15.0 - floor)))
        filled = round(fraction * width)
        return "█" * filled + "░" * (width - filled)

    def _spectrum(self, values: tuple[float, ...], width: int = 64) -> str:
        if not values:
            return "-" * width if self.config.ascii_only else "▁" * width
        levels = " .:-=+*#%@" if self.config.ascii_only else "▁▂▃▄▅▆▇█"
        if len(values) > width:
            step = len(values) / width
            values = tuple(values[int(index * step)] for index in range(width))
        return "".join(levels[min(len(levels) - 1, round(value * (len(levels) - 1)))] for value in values)

    def draw(self, status: UIStatus, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_draw < 0.10:
            return
        self._last_draw = now
        state = status.squelch_state.value
        receiving = status.squelch_state in (SquelchState.OPEN, SquelchState.HANG)
        activity = "SIGNAL DETECTED [Esc stop]" if receiving else "Listening... [Esc stop]"
        recording = "Recording..." if status.recording_active else (
            "armed" if status.recording_enabled else "disabled"
        )
        meter = self._meter(status.signal_dbfs, status.noise_dbfs)
        spectrum = self._spectrum(status.spectrum)
        channels_line = (
            "Channels:    " + " | ".join(status.channel_states) + "\n"
            if status.channel_states
            else ""
        )
        body = (
            self.theme.draw_header(
                "AIRBAND SDR",
                "RECEIVE ONLY • EDUCATIONAL USE",
                width=min(72, shutil.get_terminal_size((80, 24)).columns),
                colour=self.colour_enabled,
                unicode=not self.config.ascii_only,
            )
            + "\n"
            f"Freq:      {status.frequency_hz / 1e6:10.6f} MHz    Mode: AM\n"
            f"Device:    {status.device_name:<21} Rate: 2.000 MS/s\n"
            f"Level:     {status.signal_dbfs:7.1f} dBFS       Noise: {status.noise_dbfs:7.1f} dBFS\n"
            f"Threshold: {status.threshold_dbfs:7.1f} dBFS       Squelch: {state}\n"
            f"{meter}  Signal meter\n"
            f"{spectrum}  Live 2 MHz spectrum\n"
            f"{activity:<22} Recording: {recording}\n"
            f"Transmission: {status.transmission_seconds:6.1f} s     Saved: {status.recordings}\n"
            f"USB drops: {status.dropped_blocks:<6} Audio underflows: {status.underflows:<6}"
            f" CPU: {status.cpu_percent:4.1f}%\n"
            f"Squelch multiplier: {status.squelch_multiplier:.2f}x\n"
            f"{channels_line}"
            + "\n"
            + self.theme.style(
                "[W] WATERFALL  Wideband 118–137 MHz spectrum and activity view",
                "accent",
                self.colour_enabled,
            )
            + "\n"
            + self.theme.draw_status(
                (
                    "↑/↓ tune",
                    "[/− ]/+ squelch",
                    "r record",
                    "m channels",
                    "L LiveATC",
                    "o options",
                    "Esc stop",
                    "q quit",
                ),
                colour=self.colour_enabled,
            )
        )
        if self.interactive:
            sys.stdout.write("\x1b[H" + body + "\x1b[J")
            sys.stdout.flush()
        elif force or now - self._last_line >= 1.0:
            self._last_line = now
            print(
                f"{status.frequency_hz / 1e6:.6f} MHz | {status.signal_dbfs:.1f} dBFS | "
                f"noise {status.noise_dbfs:.1f} | {state} | recordings {status.recordings}",
                flush=True,
            )

    def close(self) -> None:
        if self.interactive:
            if self._terminal_settings is not None:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._terminal_settings)
            sys.stdout.write("\x1b[?25h\n")
            sys.stdout.flush()

    def __enter__(self) -> "ConsoleUI":
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
