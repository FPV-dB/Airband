from .base import MenuTheme


class MinimalTheme(MenuTheme):
    key = "minimal"
    name = "Minimal"
    description = "Fast, borderless, SSH-friendly"
    borderless = True
    title_style = header_style = accent_style = ""
    panel_style = muted_style = ""
