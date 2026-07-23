"""Portable terminal lifecycle and non-blocking waterfall keyboard input."""

from __future__ import annotations

import os
import select
import sys
from typing import TextIO


class TerminalSession:
    """Use the alternate screen and always restore cursor and input state."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream or sys.stdout
        self.interactive = sys.stdin.isatty() and self.stream.isatty()
        self._settings: object | None = None

    def __enter__(self) -> "TerminalSession":
        if self.interactive:
            if os.name == "posix":
                import termios
                import tty

                self._settings = termios.tcgetattr(sys.stdin.fileno())
                tty.setcbreak(sys.stdin.fileno())
            self.stream.write("\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H")
            self.stream.flush()
        return self

    def write(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def __exit__(self, *_: object) -> None:
        if self.interactive:
            if os.name == "posix" and self._settings is not None:
                import termios

                termios.tcsetattr(
                    sys.stdin.fileno(),
                    termios.TCSADRAIN,
                    self._settings,
                )
            self.stream.write("\x1b[0m\x1b[?25h\x1b[?1049l")
            self.stream.flush()


class KeyboardInput:
    """Translate platform key sequences without blocking the render loop."""

    KEY_MAP = {
        "q": "quit",
        "\x1b": "quit",
        " ": "pause",
        "p": "pause",
        "\x1b[D": "left",
        "\x1b[C": "right",
        "+": "zoom_in",
        "=": "zoom_in",
        "-": "zoom_out",
        "g": "vga_down",
        "G": "vga_up",
        "l": "lna_down",
        "L": "lna_up",
        "a": "auto_scale",
        "c": "colour",
        "r": "reset",
        "m": "markers",
        "h": "help",
        "?": "help",
        "t": "track",
        "T": "track",
        "b": "busy",
    }

    def poll(self) -> tuple[str, ...]:
        if not sys.stdin.isatty():
            return ()
        if os.name == "nt":
            return self._poll_windows()
        return self._poll_posix()

    def _poll_posix(self) -> tuple[str, ...]:
        actions: list[str] = []
        while select.select([sys.stdin], [], [], 0)[0]:
            raw = os.read(sys.stdin.fileno(), 16)
            if raw == b"\x1b" and select.select([sys.stdin], [], [], 0.015)[0]:
                raw += os.read(sys.stdin.fileno(), 15)
            text = raw.decode(errors="ignore")
            action = self.KEY_MAP.get(text)
            if action:
                actions.append(action)
                continue
            for character in text:
                action = self.KEY_MAP.get(character)
                if action:
                    actions.append(action)
        return tuple(actions)

    def _poll_windows(self) -> tuple[str, ...]:
        import msvcrt

        actions: list[str] = []
        while msvcrt.kbhit():
            character = msvcrt.getwch()
            if character in ("\x00", "\xe0") and msvcrt.kbhit():
                extended = msvcrt.getwch()
                character = {"K": "\x1b[D", "M": "\x1b[C"}.get(extended, "")
            action = self.KEY_MAP.get(character)
            if action:
                actions.append(action)
        return tuple(actions)
