from __future__ import annotations

import re

from uhf_milband_yped.ui.splash_art import render_decorative_splash


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def test_decorative_splash_contains_no_australia_map() -> None:
    splash = render_decorative_splash(
        80,
        subtitle="ERSA 09 JUL 2026 · 1,272 AM CHANNELS",
    )
    visible = ANSI_RE.sub("", splash)

    assert "A I R B A N D" in visible
    assert "RX ONLY" in visible
    assert "AUSTRALIA" not in visible
    assert all(len(line) == 80 for line in visible.splitlines())


def test_decorative_splash_has_ascii_fallback() -> None:
    splash = render_decorative_splash(
        48,
        unicode_supported=False,
        color_supported=False,
    )

    assert "\x1b[" not in splash
    assert splash.startswith(" ")
    assert "<<<  RX ONLY  >>>" in splash
