from .base import BorderSet, MenuTheme


class ModernTheme(MenuTheme):
    key = "modern"
    name = "Modern Rich"
    description = "Rounded panels and calm spacing"
    border_style = BorderSet("╭", "╮", "╰", "╯", "─", "│")
    title_style = "97;1"
    header_style = accent_style = "96"
    panel_style = "90"
