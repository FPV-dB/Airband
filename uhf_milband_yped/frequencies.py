"""Offline Australian aerodrome frequency catalogue."""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files


@dataclass(slots=True, frozen=True)
class Channel:
    aerodrome: str
    icao: str
    state: str
    city: str
    iata: str
    service: str
    service_code: str
    callsign: str
    frequency_hz: int
    band: str

    @property
    def display(self) -> str:
        city = (
            f"; {self.city}"
            if self.city and self.city.casefold() != self.aerodrome.casefold()
            else ""
        )
        iata = f"/{self.iata}" if self.iata else ""
        return (
            f"{self.aerodrome} ({self.icao}{iata}, {self.state}{city}) — {self.service} — "
            f"{self.frequency_hz / 1e6:.3f} MHz {self.band}"
        )


class FrequencyDatabase:
    STATE_NAMES = {
        "ACT": "Australian Capital Territory",
        "NSW": "New South Wales",
        "NT": "Northern Territory",
        "QLD": "Queensland",
        "SA": "South Australia",
        "TAS": "Tasmania",
        "VIC": "Victoria",
        "WA": "Western Australia",
        "OTH": "External Territories",
    }

    def __init__(self) -> None:
        path = files("uhf_milband_yped").joinpath("data/australian_ersa_frequencies.json")
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        self.source = str(payload["source"])
        self.source_url = str(payload["source_url"])
        self.effective = str(payload["effective"])
        self.channels = tuple(Channel(**item) for item in payload["channels"])

    def search(self, query: str, limit: int = 80) -> list[Channel]:
        state, remaining_query = self._extract_state(query)
        terms = remaining_query.casefold().split()
        if not terms:
            candidates = (
                (channel for channel in self.channels if channel.state == state)
                if state
                else iter(self.channels)
            )
            return list(channel for _, channel in zip(range(limit), candidates, strict=False))

        def searchable(channel: Channel) -> str:
            return " ".join(
                (
                    channel.aerodrome,
                    channel.icao,
                    channel.state,
                    self.STATE_NAMES.get(channel.state, ""),
                    channel.city,
                    channel.iata,
                    channel.service,
                    channel.service_code,
                    channel.callsign,
                    channel.band,
                    f"{channel.frequency_hz / 1e6:.3f}",
                )
            ).casefold()

        matches = [
            channel
            for channel in self.channels
            if (not state or channel.state == state)
            and all(term in searchable(channel) for term in terms)
        ]
        return matches[:limit]

    @classmethod
    def _extract_state(cls, query: str) -> tuple[str | None, str]:
        """Extract an abbreviation or full state name from anywhere in a query."""
        remaining = " ".join(query.strip().split())
        folded = remaining.casefold()
        for code, name in sorted(cls.STATE_NAMES.items(), key=lambda item: -len(item[1])):
            name_folded = name.casefold()
            if name_folded in folded:
                start = folded.index(name_folded)
                end = start + len(name_folded)
                remaining = (remaining[:start] + " " + remaining[end:]).strip()
                return code, " ".join(remaining.split())
        words = remaining.split()
        for index, word in enumerate(words):
            code = word.upper().strip(",")
            if code in cls.STATE_NAMES:
                del words[index]
                return code, " ".join(words)
        return None, remaining

    def state_counts(self) -> dict[str, int]:
        counts = {state: 0 for state in self.STATE_NAMES}
        for channel in self.channels:
            counts[channel.state] = counts.get(channel.state, 0) + 1
        return counts
