#!/usr/bin/env python3
"""Render documentation screenshots from the application's real ANSI output."""

from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from airband.frequencies import FrequencyDatabase
from airband.ui import ConsoleUI
from airband.ui.splash_art import render_decorative_splash
from airband.ui.themes import available_themes, get_theme
from airband.waterfall.config import WaterfallSettings
from airband.waterfall.markers import load_markers
from airband.waterfall.processing import SpectrumProcessor, crop_spectrum, resample_spectrum
from airband.waterfall.renderer import ANSIWaterfallRenderer
from airband.waterfall.sources import DemoIQSource
from airband.waterfall.state import (
    ActivityTracker,
    PeakPersistence,
    SpectrumStatistics,
    WaterfallHistory,
    WaterfallRow,
)

ANSI_RE = re.compile(r"\x1b\[([0-9;]*)m")
FONT_PATH = Path("/System/Library/Fonts/Menlo.ttc")
OUTPUT = Path("docs/images")

STANDARD = {
    30: "#111827",
    31: "#ef4444",
    32: "#22c55e",
    33: "#f59e0b",
    34: "#3b82f6",
    35: "#d946ef",
    36: "#22d3ee",
    37: "#e5e7eb",
    90: "#6b7280",
    91: "#fb7185",
    92: "#4ade80",
    93: "#facc15",
    94: "#60a5fa",
    95: "#e879f9",
    96: "#67e8f9",
    97: "#ffffff",
}

THEME_BACKGROUNDS = {
    "instrument": "#07131a",
    "departure": "#171207",
    "crt": "#031208",
    "glass": "#061329",
    "minimal": "#171a1f",
    "bbs": "#09091b",
    "modern": "#10151d",
    "compact": "#0a1118",
}


def xterm_colour(index: int) -> str:
    if index < 8:
        return STANDARD[30 + index]
    if index < 16:
        return STANDARD[90 + index - 8]
    if index < 232:
        value = index - 16
        red, value = divmod(value, 36)
        green, blue = divmod(value, 6)
        levels = (0, 95, 135, 175, 215, 255)
        return f"#{levels[red]:02x}{levels[green]:02x}{levels[blue]:02x}"
    grey = 8 + (index - 232) * 10
    return f"#{grey:02x}{grey:02x}{grey:02x}"


@dataclass
class Style:
    foreground: str = "#d7e2ea"
    background: str | None = None
    bold: bool = False
    dim: bool = False

    def reset(self) -> None:
        self.foreground = "#d7e2ea"
        self.background = None
        self.bold = False
        self.dim = False


def apply_sgr(style: Style, parameters: str) -> None:
    codes = [int(part) if part else 0 for part in parameters.split(";")]
    index = 0
    while index < len(codes):
        code = codes[index]
        if code == 0:
            style.reset()
        elif code == 1:
            style.bold = True
        elif code == 2:
            style.dim = True
        elif code == 22:
            style.bold = style.dim = False
        elif code == 39:
            style.foreground = "#d7e2ea"
        elif code == 49:
            style.background = None
        elif code in STANDARD:
            style.foreground = STANDARD[code]
        elif 40 <= code <= 47:
            style.background = STANDARD[code - 10]
        elif 100 <= code <= 107:
            style.background = STANDARD[code - 10]
        elif code in (38, 48) and index + 2 < len(codes) and codes[index + 1] == 5:
            colour = xterm_colour(codes[index + 2])
            if code == 38:
                style.foreground = colour
            else:
                style.background = colour
            index += 2
        index += 1


def visible_text(text: str) -> str:
    return ANSI_RE.sub("", text)


def terminal_image(
    text: str,
    *,
    title: str,
    background: str = "#07131a",
    columns: int | None = None,
    font_size: int = 20,
) -> Image.Image:
    font = ImageFont.truetype(str(FONT_PATH), font_size)
    bold_font = ImageFont.truetype(str(FONT_PATH), font_size, index=1)
    char_width = max(1, round(font.getlength("M")))
    # Menlo's block glyph spans almost exactly one em. Matching the row height
    # to the em keeps terminal glyph spacing faithful to a real terminal.
    line_height = font_size + 1
    lines = text.splitlines() or [""]
    visible_columns = max((len(visible_text(line)) for line in lines), default=1)
    columns = max(columns or 0, visible_columns, 48)
    margin = 28
    chrome = 48
    width = margin * 2 + columns * char_width
    height = chrome + margin + len(lines) * line_height + margin
    image = Image.new("RGB", (width, height), "#05080d")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (2, 2, width - 3, height - 3),
        radius=18,
        fill=background,
        outline="#334155",
        width=2,
    )
    draw.rounded_rectangle(
        (2, 2, width - 3, chrome),
        radius=18,
        fill="#111827",
    )
    draw.rectangle((2, chrome - 18, width - 3, chrome), fill="#111827")
    for x, colour in ((22, "#fb7185"), (46, "#fbbf24"), (70, "#4ade80")):
        draw.ellipse((x - 6, 18, x + 6, 30), fill=colour)
    draw.text((96, 12), title, font=font, fill="#94a3b8")

    y = chrome + margin // 2
    for line in lines:
        style = Style()
        cursor = 0
        position = 0
        for match in ANSI_RE.finditer(line):
            segment = line[position : match.start()]
            if segment:
                x = margin + cursor * char_width
                if style.background:
                    draw.rectangle(
                        (x, y, x + len(segment) * char_width, y + line_height),
                        fill=style.background,
                    )
                fill = style.foreground
                if style.dim:
                    rgb = tuple(int(fill[i : i + 2], 16) for i in (1, 3, 5))
                    fill = "#" + "".join(f"{round(channel * 0.62):02x}" for channel in rgb)
                draw.text(
                    (x, y),
                    segment,
                    font=bold_font if style.bold else font,
                    fill=fill,
                )
                cursor += len(segment)
            apply_sgr(style, match.group(1))
            position = match.end()
        segment = line[position:]
        if segment:
            x = margin + cursor * char_width
            if style.background:
                draw.rectangle(
                    (x, y, x + len(segment) * char_width, y + line_height),
                    fill=style.background,
                )
            draw.text(
                (x, y),
                segment,
                font=bold_font if style.bold else font,
                fill=style.foreground,
            )
        y += line_height
    return image


def save_contact_sheet(
    images: list[Image.Image],
    path: Path,
    *,
    columns: int,
    gap: int = 24,
) -> None:
    rows = (len(images) + columns - 1) // columns
    cell_width = max(image.width for image in images)
    cell_height = max(image.height for image in images)
    sheet = Image.new(
        "RGB",
        (
            columns * cell_width + (columns + 1) * gap,
            rows * cell_height + (rows + 1) * gap,
        ),
        "#03070b",
    )
    for index, image in enumerate(images):
        column = index % columns
        row = index // columns
        x = gap + column * (cell_width + gap) + (cell_width - image.width) // 2
        y = gap + row * (cell_height + gap) + (cell_height - image.height) // 2
        sheet.paste(image, (x, y))
    sheet.save(path, optimize=True)


def theme_screenshots() -> None:
    images: list[Image.Image] = []
    options = (
        ("1", "Menu Style       Selected"),
        ("2", "Colour Theme    Enabled"),
        ("3", "Animations      Enabled"),
        ("4", "Unicode / ASCII Unicode"),
        ("5", "Preview Theme"),
        ("6", "Squelch settings 3.00x / 0.65s"),
        ("7", "External services"),
        ("Esc", "Return"),
    )
    for theme in available_themes():
        text = "\n".join(
            (
                theme.draw_header(
                    "AIRBAND SDR",
                    "ERSA 09 JUL 2026 • 1,272 AM CHANNELS",
                    width=64,
                    colour=True,
                    unicode=True,
                ),
                "",
                theme.draw_menu("Options", options, colour=True, unicode=True),
                "",
                theme.draw_status(
                    ("Database ready", "Receiver idle", "[o] Options"),
                    colour=True,
                ),
            )
        )
        image = terminal_image(
            text,
            title=f"Airband — {theme.name}",
            background=THEME_BACKGROUNDS[theme.key],
            columns=68,
        )
        image.save(OUTPUT / f"theme-{theme.key}.png", optimize=True)
        images.append(image)
    save_contact_sheet(images, OUTPUT / "theme-gallery.png", columns=2)


def splash_screenshot() -> None:
    database = FrequencyDatabase()
    text = render_decorative_splash(
        80,
        title="A I R B A N D",
        subtitle=(
            f"ERSA {database.effective}  •  "
            f"{len(database.channels):,} AM CHANNELS"
        ),
    )
    terminal_image(
        text,
        title="Airband",
        columns=80,
        font_size=18,
    ).save(OUTPUT / "splash-ansi.png", optimize=True)


def receiver_screenshot() -> None:
    theme = get_theme("instrument")
    text = "\n".join(
        (
            theme.draw_header(
                "AIRBAND SDR",
                "RECEIVE ONLY • EDUCATIONAL USE",
                width=72,
                colour=True,
                unicode=True,
            ),
            "Freq:      120.500000 MHz    Mode: AM",
            "Device:    HackRF One           Rate: 2.000 MS/s",
            "Level:       -56.2 dBFS       Noise:   -78.4 dBFS",
            "Threshold:   -69.1 dBFS       Squelch: OPEN",
            "██████████████████░░░░░░░░░░  Signal meter",
            "▁▁▂▂▃▂▂▁▁▂▃▄▆█▆▄▃▂▁▁▂▂▁▁▁▂▁▁  Live 2 MHz spectrum",
            "SIGNAL DETECTED             Recording: Recording...",
            "Transmission:    8.4 s       Saved: 12",
            "Channels: Sydney Tower 120.500 MHz • AM",
            "",
            theme.draw_status(
                (
                    "↑/↓ tune",
                    "r record",
                    "m channels",
                    "L LiveATC",
                    "o options",
                    "Esc stop",
                ),
                colour=True,
            ),
        )
    )
    terminal_image(
        text,
        title="Airband — live receiver",
        columns=76,
    ).save(OUTPUT / "receiver-dashboard.png", optimize=True)


def waterfall_screenshot() -> None:
    settings = WaterfallSettings(
        start_hz=118_000_000,
        end_hz=137_000_000,
        sample_rate=20_000_000,
        fft_size=4096,
        refresh_rate=30,
    )
    source = DemoIQSource(settings)
    processor = SpectrumProcessor(
        settings.effective_sample_rate,
        settings.fft_size,
        averaging=settings.averaging,
    )
    statistics = SpectrumStatistics()
    persistence = PeakPersistence(settings.persistence_rows)
    activity = ActivityTracker(settings.activity_threshold_db)
    history = WaterfallHistory(14)
    source.start()
    try:
        samples = source.samples()
        for _ in range(14):
            now = time.monotonic()
            frame = processor.process(next(samples), settings.centre_hz, now)
            cropped = crop_spectrum(frame, settings.start_hz, settings.end_hz)
            power = resample_spectrum(cropped.power_dbfs, 100)
            intensity = statistics.update(power, settings.start_hz, settings.end_hz)
            active = activity.update(
                power,
                statistics.noise_floor_db,
                settings.start_hz,
                settings.end_hz,
            )
            history.append(WaterfallRow(persistence.apply(intensity), active, now))
    finally:
        source.close()
    renderer = ANSIWaterfallRenderer()
    renderer.terminal_size = lambda: (100, 28)
    markers = load_markers(Path("examples/sydney-markers.json"))
    text = renderer.render(
        start_hz=settings.start_hz,
        end_hz=settings.end_hz,
        capture_centre_hz=settings.centre_hz,
        sample_rate=settings.effective_sample_rate,
        fft_size=settings.fft_size,
        lna_gain_db=settings.lna_gain_db,
        vga_gain_db=settings.vga_gain_db,
        statistics=statistics,
        history=history,
        markers=markers,
        show_markers=True,
        colour=True,
        true_colour=False,
        palette=settings.palette,
        reverse=False,
        paused=False,
        fps=15.0,
        dropped_blocks=0,
        help_visible=False,
        busy_visible=False,
        activity=activity,
        track=None,
        bandwidth_warning=settings.bandwidth_warning,
    )
    text = text.removeprefix("\x1b[H").removesuffix("\x1b[J")
    terminal_image(
        text,
        title="Airband — wideband waterfall demo",
        columns=100,
        font_size=14,
    ).save(OUTPUT / "waterfall-demo.png", optimize=True)


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    theme_screenshots()
    splash_screenshot()
    receiver_screenshot()
    waterfall_screenshot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
