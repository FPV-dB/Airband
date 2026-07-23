from .base import BorderSet, MenuTheme


class GlassTheme(MenuTheme):
    key = "glass"
    name = "Aviation Glass Cockpit"
    description = "Compact modern avionics"
    border_style = BorderSet("┏", "┓", "┗", "┛", "━", "┃")
    title_style = "97;1"
    header_style = accent_style = "96;1"
    panel_style = "34"
    success_style = "92;1"
    compact = True
