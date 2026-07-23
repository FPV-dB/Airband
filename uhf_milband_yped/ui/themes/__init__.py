"""Theme registry and persisted appearance settings."""

from __future__ import annotations

from pathlib import Path

from .base import MenuTheme
from .bbs import BBSTheme
from .compact import CompactTheme
from .crt import CRTTheme
from .departure import DepartureTheme
from .glass import GlassTheme
from .instrument import InstrumentTheme
from .minimal import MinimalTheme
from .modern import ModernTheme

THEME_TYPES = (
    InstrumentTheme,
    DepartureTheme,
    CRTTheme,
    GlassTheme,
    MinimalTheme,
    BBSTheme,
    ModernTheme,
    CompactTheme,
)
THEMES = {theme.key: theme for theme in (theme_type() for theme_type in THEME_TYPES)}
APPEARANCE_CONFIG = Path.home() / ".config" / "uhf_milband_yped" / "appearance.toml"


def get_theme(key: str) -> MenuTheme:
    return THEMES.get(key, THEMES["instrument"])


def available_themes() -> tuple[MenuTheme, ...]:
    return tuple(THEMES.values())


def load_appearance() -> dict[str, object]:
    if not APPEARANCE_CONFIG.exists():
        return {}
    import tomllib

    with APPEARANCE_CONFIG.open("rb") as handle:
        return dict(tomllib.load(handle).get("appearance", {}))


def save_appearance(
    menu_theme: str,
    animations: bool,
    ascii_only: bool,
    colour_enabled: bool,
    splash_map_style: str = "ansi",
) -> None:
    APPEARANCE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    APPEARANCE_CONFIG.write_text(
        "[appearance]\n"
        f'menu_theme = "{menu_theme}"\n'
        f"animations = {str(animations).lower()}\n"
        f"ascii_only = {str(ascii_only).lower()}\n"
        f"colour_enabled = {str(colour_enabled).lower()}\n"
        f'splash_map_style = "{splash_map_style}"\n',
        encoding="utf-8",
    )
