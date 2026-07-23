from __future__ import annotations

import hashlib
import inspect

from uhf_milband_yped.ui import australia_ansi
from uhf_milband_yped.ui.australia_ansi import (
    ANSI_RE,
    AUSTRALIA_ANSI_48,
    AUSTRALIA_ANSI_64,
    AUSTRALIA_ANSI_80,
    AUSTRALIA_ANSI_96,
    AUSTRALIA_ASCII_FALLBACK_48,
    AUSTRALIA_UNICODE_MONO_80,
    Palette,
    centre_ansi_line,
    get_australia_art,
    render_australia_splash,
    visible_width,
)


def _terminal_pixels(rows: tuple[str, ...]) -> set[tuple[int, int]]:
    pixels: set[tuple[int, int]] = set()
    for row_number, encoded in enumerate(rows):
        row = ANSI_RE.sub("", encoded)
        for column, glyph in enumerate(row):
            if glyph in ("█", "▀"):
                pixels.add((column, row_number * 2))
            if glyph in ("█", "▄"):
                pixels.add((column, row_number * 2 + 1))
    return pixels


def _components(pixels: set[tuple[int, int]]) -> list[set[tuple[int, int]]]:
    remaining = set(pixels)
    result: list[set[tuple[int, int]]] = []
    while remaining:
        seed = remaining.pop()
        component = {seed}
        pending = [seed]
        while pending:
            x, y = pending.pop()
            for neighbour in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbour in remaining:
                    remaining.remove(neighbour)
                    component.add(neighbour)
                    pending.append(neighbour)
        result.append(component)
    return sorted(result, key=len, reverse=True)


def test_ansi_rows_reset_and_declared_widths_are_respected() -> None:
    for width, rows in (
        (48, AUSTRALIA_ANSI_48),
        (64, AUSTRALIA_ANSI_64),
        (80, AUSTRALIA_ANSI_80),
        (96, AUSTRALIA_ANSI_96),
    ):
        assert rows
        assert all(row.endswith("\x1b[0m") for row in rows)
        assert all(visible_width(row) <= width for row in rows)


def test_ansi_width_helpers_ignore_escape_sequences() -> None:
    line = "\x1b[38;5;24mAUSTRALIA\x1b[0m"
    assert visible_width(line) == 9
    assert visible_width(centre_ansi_line(line, 19)) == 14


def test_mainland_and_tasmania_remain_separate_components() -> None:
    components = _components(_terminal_pixels(AUSTRALIA_ANSI_80))
    mainland, tasmania = components[:2]
    assert len(mainland) > 2_000
    assert len(tasmania) > 25
    assert min(y for _, y in tasmania) > max(y for _, y in mainland)


def test_state_borders_survive_medium_and_large_variants() -> None:
    for rows in (AUSTRALIA_ANSI_64, AUSTRALIA_ANSI_80, AUSTRALIA_ANSI_96):
        assert sum(row.count("38;5;255") for row in rows) > 20


def test_size_selection_and_fallbacks_are_safe() -> None:
    assert get_australia_art(104) is AUSTRALIA_ANSI_96
    assert get_australia_art(88) is AUSTRALIA_ANSI_80
    assert get_australia_art(72) is AUSTRALIA_ANSI_64
    assert get_australia_art(56) is AUSTRALIA_ANSI_48
    assert get_australia_art(47) == ()
    assert get_australia_art(56, unicode_supported=False) is AUSTRALIA_ASCII_FALLBACK_48
    assert get_australia_art(88, color_supported=False)
    assert get_australia_art(88, palette=Palette.LIGHT)
    assert render_australia_splash(80, color_supported=False)


def test_production_renderer_has_no_pillow_dependency() -> None:
    assert "PIL" not in inspect.getsource(australia_ansi)


def test_80_column_monochrome_snapshot_is_deterministic() -> None:
    digest = hashlib.sha256(
        "\n".join(AUSTRALIA_UNICODE_MONO_80).encode("utf-8")
    ).hexdigest()
    assert digest == "d201453b3245434bd691e05c65bf72b1accf9419c25d52a3dedaeab5a14af378"
