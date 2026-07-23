"""Decorative, terminal-safe Airband startup artwork."""

from __future__ import annotations


RESET = "\x1b[0m"


def _paint(text: str, code: str, enabled: bool) -> str:
    return f"\x1b[{code}m{text}{RESET}" if enabled else text


def render_decorative_splash(
    terminal_width: int,
    *,
    title: str = "A I R B A N D",
    subtitle: str = "RECEIVE ONLY",
    unicode_supported: bool = True,
    color_supported: bool = True,
) -> str:
    """Return a centred ANSI title card with a strict ASCII fallback."""
    width = max(48, terminal_width)
    inner_width = width

    if unicode_supported:
        diamond, star = "◇", "✦"
        wing_left, wing_right = "◢◤", "◥◣"
        divider = "─"
        receiver = "◁◁◁  RX ONLY  ▷▷▷"
    else:
        diamond = star = "*"
        wing_left = wing_right = ">>"
        divider = "-"
        receiver = "<<<  RX ONLY  >>>"

    def fit(text: str) -> str:
        return text[:inner_width].center(inner_width)

    def row(text: str = "", code: str = "37") -> str:
        return _paint(fit(text), code, color_supported)

    ornament = f"{diamond} {divider * 9} {star} {divider * 9} {diamond}"
    title_line = f"{wing_left}   {title}   {wing_right}"

    return "\n".join(
        (
            row(),
            row(ornament, "36"),
            row(),
            row(title_line, "96;1"),
            row(),
            row(subtitle, "37"),
            row(),
            row(receiver, "36;1"),
            row(),
            row(ornament, "36"),
            row(),
        )
    )
