from .base import MenuTheme


class CompactTheme(MenuTheme):
    key = "compact"
    name = "Compact"
    description = "Dense 80-column instrumentation"
    borderless = True
    compact = True
    title_style = "96;1"
    accent_style = "96"
