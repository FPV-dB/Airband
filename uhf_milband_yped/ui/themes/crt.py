from .base import BorderSet, MenuTheme


class CRTTheme(MenuTheme):
    key = "crt"
    name = "Retro CRT"
    description = "Monochrome green terminal"
    border_style = BorderSet("+", "+", "+", "+", "-", "|")
    title_style = header_style = accent_style = success_style = "92;1"
    panel_style = muted_style = "32;2"
