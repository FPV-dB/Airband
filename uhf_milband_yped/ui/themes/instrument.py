from .base import BorderSet, MenuTheme


class InstrumentTheme(MenuTheme):
    key = "instrument"
    name = "Instrument Panel"
    description = "Professional RF test equipment"
    border_style = BorderSet("╭", "╮", "╰", "╯", "─", "│")
