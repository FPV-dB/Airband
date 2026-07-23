from .base import BorderSet, MenuTheme


class DepartureTheme(MenuTheme):
    key = "departure"
    name = "Airport Departure Board"
    description = "Amber fixed-column FIDS display"
    border_style = BorderSet("+", "+", "+", "+", "-", "|")
    title_style = header_style = accent_style = warning_style = "33;1"
    panel_style = muted_style = "33;2"
    uppercase = True
