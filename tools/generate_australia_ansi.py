#!/usr/bin/env python3
"""Generate static half-block terminal art from the supplied Australia bitmap."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageChops, ImageFilter

RESET = "\x1b[0m"
DARK_COLOURS = {1: 24, 2: 255, 3: 51}


def binary(image: Image.Image, predicate) -> Image.Image:
    return image.point(lambda value: 255 if predicate(value) else 0, mode="1").convert("L")


def prepare_layers(
    source: Path,
    *,
    land_threshold: int,
    border_threshold: int,
    margin: int = 18,
) -> tuple[Image.Image, Image.Image]:
    image = Image.open(source).convert("RGB")
    grey = image.convert("L")
    dark = binary(grey, lambda value: value < land_threshold)

    # Closing fills the thin white state lines without altering the broad
    # coastline. It gives us the complete land support mask.
    land = dark.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(9))
    bounds = land.getbbox()
    if bounds is None:
        raise ValueError("no land silhouette found in source image")
    left, top, right, bottom = bounds
    bounds = (
        max(0, left - margin),
        max(0, top - margin),
        min(image.width, right + margin),
        min(image.height, bottom + margin),
    )

    # A light pixel is a state border only when it is enclosed by land and
    # immediately adjacent to original dark land. Exterior white is excluded.
    interior = land.filter(ImageFilter.MinFilter(9))
    light = binary(grey, lambda value: value >= border_threshold)
    adjacent_to_land = dark.filter(ImageFilter.MaxFilter(9))
    borders = ImageChops.multiply(
        ImageChops.multiply(light, interior),
        adjacent_to_land,
    )
    # Preserve sub-pixel boundary lines through later downsampling.
    borders = borders.filter(ImageFilter.MaxFilter(9))
    return land.crop(bounds), borders.crop(bounds)


def resize_layers(
    land: Image.Image,
    borders: Image.Image,
    width: int,
    cell_aspect: float,
) -> tuple[Image.Image, Image.Image, Image.Image]:
    source_aspect = land.height / land.width
    pixel_height = max(2, round(2 * source_aspect * width / cell_aspect))
    if pixel_height % 2:
        pixel_height += 1
    size = (width, pixel_height)
    land_small = land.resize(size, Image.Resampling.LANCZOS)
    border_small = borders.resize(size, Image.Resampling.LANCZOS)
    land_mask = binary(land_small, lambda value: value >= 96)
    border_mask = binary(border_small, lambda value: value >= 18)
    border_mask = ImageChops.multiply(border_mask, land_mask)
    eroded = land_mask.filter(ImageFilter.MinFilter(3))
    edge_mask = ImageChops.subtract(land_mask, eroded)
    return land_mask, border_mask, edge_mask


def pixel_state(
    land: Image.Image,
    borders: Image.Image,
    edge: Image.Image,
    x: int,
    y: int,
) -> int:
    if borders.getpixel((x, y)):
        return 2
    if edge.getpixel((x, y)):
        return 3
    return 1 if land.getpixel((x, y)) else 0


def ansi_code(foreground: int | None, background: int | None = None) -> str:
    parts = [f"38;5;{foreground}" if foreground is not None else "39"]
    parts.append(f"48;5;{background}" if background is not None else "49")
    return f"\x1b[{';'.join(parts)}m"


def render_ansi(
    land: Image.Image,
    borders: Image.Image,
    edge: Image.Image,
) -> tuple[str, ...]:
    rows: list[str] = []
    for y in range(0, land.height, 2):
        cells: list[str] = []
        previous: tuple[int | None, int | None] | None = None
        for x in range(land.width):
            top = pixel_state(land, borders, edge, x, y)
            bottom = pixel_state(land, borders, edge, x, y + 1)
            if top == bottom:
                glyph = " " if top == 0 else "█"
                colours = (DARK_COLOURS.get(top), None)
            elif top == 0:
                glyph = "▄"
                colours = (DARK_COLOURS[bottom], None)
            elif bottom == 0:
                glyph = "▀"
                colours = (DARK_COLOURS[top], None)
            else:
                glyph = "▀"
                colours = (DARK_COLOURS[top], DARK_COLOURS[bottom])
            if colours != previous:
                cells.append(ansi_code(*colours))
                previous = colours
            cells.append(glyph)
        rows.append("".join(cells).rstrip() + RESET)
    return tuple(rows)


def render_monochrome(
    land: Image.Image,
    borders: Image.Image,
    edge: Image.Image,
) -> tuple[str, ...]:
    rows: list[str] = []
    for y in range(0, land.height, 2):
        cells: list[str] = []
        for x in range(land.width):
            top = pixel_state(land, borders, edge, x, y)
            bottom = pixel_state(land, borders, edge, x, y + 1)
            # Borders are carved through the solid silhouette in monochrome.
            top_on = top in (1, 3)
            bottom_on = bottom in (1, 3)
            glyph = {
                (False, False): " ",
                (True, False): "▀",
                (False, True): "▄",
                (True, True): "█",
            }[(top_on, bottom_on)]
            cells.append(glyph)
        rows.append("".join(cells).rstrip())
    return tuple(rows)


def render_ascii(
    land: Image.Image,
    borders: Image.Image,
    edge: Image.Image,
) -> tuple[str, ...]:
    rows: list[str] = []
    for y in range(0, land.height, 2):
        cells = []
        for x in range(land.width):
            states = (
                pixel_state(land, borders, edge, x, y),
                pixel_state(land, borders, edge, x, y + 1),
            )
            if 2 in states:
                cells.append("|")
            elif 3 in states:
                cells.append("+")
            elif 1 in states:
                cells.append("#")
            else:
                cells.append(" ")
        rows.append("".join(cells).rstrip())
    return tuple(rows)


def tuple_source(name: str, rows: Iterable[str]) -> str:
    values = ",\n".join(f"    {row!r}" for row in rows)
    return f"{name}: tuple[str, ...] = (\n{values},\n)\n"


def module_source(variants: dict[int, tuple[str, ...]], mono_variants, ascii_rows) -> str:
    constants = "\n".join(
        tuple_source(f"AUSTRALIA_ANSI_{width}", variants[width])
        for width in sorted(variants)
    )
    constants += "\n" + tuple_source(
        "AUSTRALIA_UNICODE_MONO_64",
        mono_variants[64],
    )
    constants += "\n" + tuple_source(
        "AUSTRALIA_UNICODE_MONO_80",
        mono_variants[80],
    )
    constants += "\n" + tuple_source("AUSTRALIA_ASCII_FALLBACK_48", ascii_rows)
    return f'''"""Generated terminal art. Do not edit; regenerate from the source bitmap."""

from __future__ import annotations

import re
from enum import Enum
from typing import Sequence

ANSI_RE = re.compile(r"\\x1b\\[[0-?]*[ -/]*[@-~]")
RESET = "\\x1b[0m"


class Palette(str, Enum):
    DARK = "dark"
    LIGHT = "light"
    MONOCHROME = "monochrome"


{constants}

_ANSI_VARIANTS = {{
    48: AUSTRALIA_ANSI_48,
    64: AUSTRALIA_ANSI_64,
    80: AUSTRALIA_ANSI_80,
    96: AUSTRALIA_ANSI_96,
}}


def visible_width(text: str) -> int:
    return len(ANSI_RE.sub("", text))


def centre_ansi_line(text: str, width: int) -> str:
    return " " * max(0, (width - visible_width(text)) // 2) + text


def _light_palette(row: str) -> str:
    return (
        row.replace("38;5;24", "38;5;25")
        .replace("38;5;51", "38;5;18")
        .replace("38;5;255", "38;5;16")
        .replace("48;5;24", "48;5;25")
        .replace("48;5;51", "48;5;18")
        .replace("48;5;255", "48;5;16")
    )


def get_australia_art(
    terminal_width: int,
    *,
    palette: Palette = Palette.DARK,
    unicode_supported: bool = True,
    color_supported: bool = True,
) -> Sequence[str]:
    if not unicode_supported:
        return AUSTRALIA_ASCII_FALLBACK_48 if terminal_width >= 48 else ()
    if palette is Palette.MONOCHROME or not color_supported:
        return AUSTRALIA_UNICODE_MONO_80 if terminal_width >= 88 else (
            AUSTRALIA_UNICODE_MONO_64 if terminal_width >= 72 else (
            AUSTRALIA_ASCII_FALLBACK_48 if terminal_width >= 48 else ()
            )
        )
    if terminal_width >= 104:
        width = 96
    elif terminal_width >= 88:
        width = 80
    elif terminal_width >= 72:
        width = 64
    elif terminal_width >= 56:
        width = 48
    else:
        return AUSTRALIA_ASCII_FALLBACK_48 if terminal_width >= 48 else ()
    rows = _ANSI_VARIANTS[width]
    return tuple(_light_palette(row) for row in rows) if palette is Palette.LIGHT else rows


def render_australia_splash(
    terminal_width: int,
    *,
    title: str = "AIRBAND AUSTRALIA",
    subtitle: str = "Australian Aviation Radio",
    palette: Palette = Palette.DARK,
    unicode_supported: bool = True,
    color_supported: bool = True,
) -> str:
    art = get_australia_art(
        terminal_width,
        palette=palette,
        unicode_supported=unicode_supported,
        color_supported=color_supported,
    )
    lines = [title.center(terminal_width), ""]
    lines.extend(centre_ansi_line(row, terminal_width) for row in art)
    lines.extend(("", subtitle.center(terminal_width)))
    return "\\n".join(lines)
'''


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--widths", nargs="+", type=int, default=(48, 64, 80, 96))
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument("--ascii-fallback", action="store_true")
    parser.add_argument("--border-threshold", type=int, default=190)
    parser.add_argument("--land-threshold", type=int, default=80)
    parser.add_argument("--cell-aspect", type=float, default=2.0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    land, borders = prepare_layers(
        args.source,
        land_threshold=args.land_threshold,
        border_threshold=args.border_threshold,
    )
    variants: dict[int, tuple[str, ...]] = {}
    resized = {}
    for width in args.widths:
        layers = resize_layers(land, borders, width, args.cell_aspect)
        resized[width] = layers
        variants[width] = render_ansi(*layers)
    mono_variants = {
        width: render_monochrome(
            *(resized.get(width) or resize_layers(land, borders, width, args.cell_aspect))
        )
        for width in (64, 80)
    }
    ascii_layers = resized.get(48) or resize_layers(land, borders, 48, args.cell_aspect)
    ascii_rows = render_ascii(*ascii_layers)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        module_source(variants, mono_variants, ascii_rows),
        encoding="utf-8",
    )
    if args.preview:
        for width in args.widths:
            print(f"\n--- {width} columns ---")
            rows = (
                render_monochrome(*resized[width])
                if args.no_color
                else variants[width]
            )
            print("\n".join(rows))
        if args.ascii_fallback:
            print("\n--- ASCII fallback ---")
            print("\n".join(ascii_rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
