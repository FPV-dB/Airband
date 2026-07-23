"""Frequency marker loading and terminal-column placement."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .config import parse_frequency

SUPPORTED_MARKER_COLOURS = {
    "red",
    "green",
    "yellow",
    "blue",
    "magenta",
    "cyan",
    "white",
}


@dataclass(slots=True, frozen=True)
class FrequencyMarker:
    frequency_hz: int
    label: str
    description: str = ""
    colour: str | None = None

    def validate(self) -> None:
        if not self.label.strip():
            raise ValueError("marker label cannot be empty")
        if len(self.label) > 16:
            raise ValueError("marker label must be 16 characters or fewer")
        if self.colour is not None and self.colour.casefold() not in SUPPORTED_MARKER_COLOURS:
            raise ValueError(f"unsupported marker colour: {self.colour}")


def load_markers(path: Path | None) -> tuple[FrequencyMarker, ...]:
    if path is None:
        return ()
    if not path.exists():
        raise FileNotFoundError(f"marker file not found: {path}")
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    records = data.get("markers") if isinstance(data, dict) else None
    if not isinstance(records, list):
        raise ValueError("marker JSON must contain a markers array")
    markers: list[FrequencyMarker] = []
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise ValueError(f"marker {index} must be an object")
        try:
            marker = FrequencyMarker(
                frequency_hz=parse_frequency(record["frequency"]),
                label=str(record["label"]).strip(),
                description=str(record.get("description", "")).strip(),
                colour=(
                    str(record["colour"]).strip().casefold()
                    if record.get("colour")
                    else None
                ),
            )
        except KeyError as exc:
            raise ValueError(f"marker {index} is missing {exc.args[0]}") from exc
        marker.validate()
        markers.append(marker)
    return tuple(sorted(markers, key=lambda marker: marker.frequency_hz))


def frequency_to_column(
    frequency_hz: float,
    start_hz: float,
    end_hz: float,
    columns: int,
) -> int | None:
    if columns <= 0 or end_hz <= start_hz:
        raise ValueError("invalid frequency-to-column range")
    if not start_hz <= frequency_hz <= end_hz:
        return None
    fraction = (frequency_hz - start_hz) / (end_hz - start_hz)
    return min(columns - 1, max(0, int(round(fraction * (columns - 1)))))


def marker_columns(
    markers: tuple[FrequencyMarker, ...],
    start_hz: float,
    end_hz: float,
    columns: int,
) -> tuple[tuple[int, FrequencyMarker], ...]:
    placed = []
    for marker in markers:
        column = frequency_to_column(marker.frequency_hz, start_hz, end_hz, columns)
        if column is not None:
            placed.append((column, marker))
    return tuple(placed)
