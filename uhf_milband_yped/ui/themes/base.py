"""Common polymorphic terminal theme interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(slots=True, frozen=True)
class BorderSet:
    top_left: str = "┌"
    top_right: str = "┐"
    bottom_left: str = "└"
    bottom_right: str = "┘"
    horizontal: str = "─"
    vertical: str = "│"


class MenuTheme:
    key = "base"
    name = "Base"
    description = ""
    border_style = BorderSet()
    title_style = "96;1"
    header_style = "36"
    panel_style = "36;2"
    accent_style = "96"
    warning_style = "33;1"
    error_style = "31;1"
    success_style = "32;1"
    muted_style = "90"
    uppercase = False
    borderless = False
    compact = False

    def style(self, text: str, role: str, colour: bool = True) -> str:
        if not colour:
            return text
        code = getattr(self, f"{role}_style", "")
        return f"\x1b[{code}m{text}\x1b[0m" if code else text

    def _text(self, text: str) -> str:
        return text.upper() if self.uppercase else text

    def draw_header(
        self,
        title: str,
        subtitle: str = "",
        width: int = 72,
        colour: bool = True,
        unicode: bool = True,
    ) -> str:
        title = self._text(title)
        subtitle = self._text(subtitle)
        if self.borderless:
            lines = [self.style(title, "title", colour)]
            if subtitle:
                lines.append(self.style(subtitle, "muted", colour))
            return "\n".join(lines)
        width = max(40, width)
        border = self.border_style if unicode else BorderSet("+", "+", "+", "+", "-", "|")
        rule = border.horizontal * width
        lines = [
            self.style(rule, "panel", colour),
            self.style(f" {title}", "title", colour),
        ]
        if subtitle:
            lines.append(self.style(f" {subtitle}", "muted", colour))
        lines.append(self.style(rule, "panel", colour))
        return "\n".join(lines)

    def draw_menu(
        self,
        title: str,
        items: Sequence[tuple[str, str]],
        width: int = 64,
        colour: bool = True,
        unicode: bool = True,
    ) -> str:
        body = [self.draw_header(title, width=width, colour=colour, unicode=unicode)]
        for key, label in items:
            body.append(
                f" {self.style(key.rjust(3), 'accent', colour)}  {self._text(label)}"
            )
        return "\n".join(body)

    def draw_dialog(
        self,
        title: str,
        lines: Sequence[str],
        width: int = 72,
        colour: bool = True,
        unicode: bool = True,
    ) -> str:
        if self.borderless:
            return self.draw_header(title, width=width, colour=colour, unicode=unicode) + "\n\n" + "\n".join(lines)
        border = self.border_style if unicode else BorderSet("+", "+", "+", "+", "-", "|")
        inner = max(48, width - 2)
        heading = f" {self._text(title)} "
        remainder = max(0, inner - len(heading))
        top = border.top_left + border.horizontal * (remainder // 2) + heading
        top += border.horizontal * (remainder - remainder // 2) + border.top_right
        rendered = [self.style(top, "panel", colour)]
        for line in lines:
            rendered.append(
                self.style(border.vertical, "panel", colour)
                + f"  {self._text(line):<{inner - 4}}  "
                + self.style(border.vertical, "panel", colour)
            )
        rendered.append(
            self.style(
                border.bottom_left + border.horizontal * inner + border.bottom_right,
                "panel",
                colour,
            )
        )
        return "\n".join(rendered)

    def draw_table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        colour: bool = True,
    ) -> str:
        widths = [
            max(len(headers[index]), *(len(row[index]) for row in rows))
            for index in range(len(headers))
        ]
        output = [
            "  ".join(
                self.style(self._text(value).ljust(widths[index]), "header", colour)
                for index, value in enumerate(headers)
            )
        ]
        output.extend(
            "  ".join(self._text(value).ljust(widths[index]) for index, value in enumerate(row))
            for row in rows
        )
        return "\n".join(output)

    def draw_status(self, items: Sequence[str], colour: bool = True) -> str:
        separator = "  " if self.compact else "   │   "
        return self.style(separator.join(self._text(item) for item in items), "muted", colour)

    def preview(self, colour: bool = True, unicode: bool = True) -> str:
        return (
            self.draw_header(
                "AIRBAND SDR",
                "Database Ready",
                width=44,
                colour=colour,
                unicode=unicode,
            )
            + "\n"
            + self.draw_table(
                ("STATE", "CHANNELS"),
                (("WA", "223"), ("NT", "122"), ("QLD", "366")),
                colour=colour,
            )
            + "\n"
            + self.style("Search >", "accent", colour)
        )
