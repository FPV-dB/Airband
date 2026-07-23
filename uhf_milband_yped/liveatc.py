"""Conservative airport-level LiveATC metadata and browser integration."""

from __future__ import annotations

import json
import re
import webbrowser
from dataclasses import dataclass
from importlib.resources import files
from typing import Callable
from urllib.parse import parse_qs, urlparse

ICAO_RE = re.compile(r"^[A-Z0-9]{4}$")
LIVEATC_HOSTS = frozenset(("liveatc.net", "www.liveatc.net"))
OPENABLE_STATUSES = frozenset(("confirmed", "possible"))
VALID_STATUSES = frozenset(("confirmed", "possible", "unavailable", "unchecked"))


@dataclass(slots=True, frozen=True)
class LiveATCAirport:
    icao: str
    status: str
    airport_url: str | None
    checked_at: str | None
    matched_icao: str | None
    notes: str | None

    @property
    def openable(self) -> bool:
        return self.status in OPENABLE_STATUSES and self.airport_url is not None

    @property
    def display_status(self) -> str:
        return {
            "confirmed": "AVAILABLE",
            "possible": "UNVERIFIED",
            "unavailable": "NOT LISTED",
            "unchecked": "NOT CHECKED",
        }[self.status]


def normalise_icao(icao: str) -> str:
    code = icao.strip().upper()
    if not ICAO_RE.fullmatch(code):
        raise ValueError(f"invalid ICAO code: {icao!r}")
    return code


def liveatc_airport_url(icao: str) -> str:
    return f"https://www.liveatc.net/search/?icao={normalise_icao(icao)}"


def validate_liveatc_url(url: str, expected_icao: str | None = None) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("LiveATC URL must use HTTPS")
    if (parsed.hostname or "").casefold() not in LIVEATC_HOSTS:
        raise ValueError("LiveATC URL has an unexpected hostname")
    if parsed.port is not None or parsed.username is not None or parsed.password is not None:
        raise ValueError("LiveATC URL contains unexpected authority components")
    if not parsed.path.startswith("/search/"):
        raise ValueError("LiveATC URL must use the airport search path")
    query_icao = parse_qs(parsed.query).get("icao", [""])[0].upper()
    normalise_icao(query_icao)
    if expected_icao is not None and query_icao != normalise_icao(expected_icao):
        raise ValueError("LiveATC URL ICAO does not match the airport")
    return url


class LiveATCDatabase:
    """Load metadata independently from the authoritative ERSA catalogue."""

    def __init__(self) -> None:
        path = files("uhf_milband_yped").joinpath("data/liveatc_airports.json")
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        self.schema_version = int(payload["schema_version"])
        self.generated_at = str(payload["generated_at"])
        airports: dict[str, LiveATCAirport] = {}
        for raw_icao, raw in payload["airports"].items():
            icao = normalise_icao(raw_icao)
            status = str(raw["status"])
            if status not in VALID_STATUSES:
                raise ValueError(f"invalid LiveATC status for {icao}: {status}")
            url = raw.get("airport_url")
            if url is not None:
                validate_liveatc_url(str(url), icao)
            matched = raw.get("matched_icao")
            if matched is not None:
                matched = normalise_icao(str(matched))
            airports[icao] = LiveATCAirport(
                icao=icao,
                status=status,
                airport_url=str(url) if url is not None else None,
                checked_at=raw.get("checked_at"),
                matched_icao=matched,
                notes=raw.get("notes"),
            )
        self.airports = airports

    def lookup(self, icao: str, *, show_unverified: bool = False) -> LiveATCAirport:
        code = normalise_icao(icao)
        record = self.airports.get(code)
        if record is not None:
            if record.status == "possible" and not show_unverified:
                return LiveATCAirport(code, "unchecked", None, None, None, None)
            return record
        if show_unverified:
            return LiveATCAirport(
                icao=code,
                status="possible",
                airport_url=liveatc_airport_url(code),
                checked_at=None,
                matched_icao=None,
                notes="Candidate airport search; coverage has not been verified.",
            )
        return LiveATCAirport(code, "unavailable", None, None, None, None)


def describe_liveatc(record: LiveATCAirport, *, enabled: bool = True) -> str:
    if not enabled:
        return "LiveATC    DISABLED"
    if record.status == "confirmed":
        return "LiveATC    AVAILABLE     [L] Open airport feeds"
    if record.status == "possible":
        return "LiveATC    UNVERIFIED    [L] Search LiveATC"
    return f"LiveATC    {record.display_status}"


def open_liveatc_airport(
    record: LiveATCAirport,
    *,
    confirm: bool = True,
    input_function: Callable[[str], str] = input,
    browser_open: Callable[..., object] = webbrowser.open,
) -> bool:
    """Open only a validated airport search page; never a claimed feed URL."""
    if not record.openable or record.airport_url is None:
        return False
    url = validate_liveatc_url(record.airport_url, record.icao)
    if record.status == "possible":
        print("LiveATC airport search. Coverage and exact frequencies are not guaranteed.")
    else:
        print("Open available LiveATC feeds for this airport.")
    if confirm and input_function(f"Open liveatc.net for {record.icao}? [y/N]: ").strip().casefold() != "y":
        return False
    return bool(browser_open(url, new=2))
