from .base import BorderSet, MenuTheme


class BBSTheme(MenuTheme):
    key = "bbs"
    name = "BBS Classic"
    description = "1990s ANSI double-line terminal"
    border_style = BorderSet("╔", "╗", "╚", "╝", "═", "║")
    title_style = "95;1"
    header_style = accent_style = "96;1"
    panel_style = "94"
