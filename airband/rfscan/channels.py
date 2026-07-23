"""Import and match known frequency channels from JSON or CSV."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from ..waterfall.config import parse_frequency


@dataclass(slots=True, frozen=True)
class KnownChannel:
    frequency_hz: int
    label: str
    mode: str = ""
    description: str = ""
    tolerance_hz: int = 12_500


def _record_to_channel(record: dict[str, object], index: int) -> KnownChannel:
    raw_frequency = record.get("frequency_hz", record.get("frequency"))
    if raw_frequency in (None, ""):
        raise ValueError(f"channel {index} is missing frequency_hz")
    frequency_hz = parse_frequency(raw_frequency)  # type: ignore[arg-type]
    label = str(record.get("label", record.get("name", ""))).strip()
    if not label:
        label = f"{frequency_hz / 1e6:.6f} MHz"
    raw_tolerance = record.get("tolerance_hz", 12_500)
    try:
        tolerance_hz = int(raw_tolerance)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"channel {index} has invalid tolerance_hz") from exc
    if tolerance_hz <= 0:
        raise ValueError(f"channel {index} tolerance_hz must be positive")
    return KnownChannel(
        frequency_hz=frequency_hz,
        label=label,
        mode=str(record.get("mode", "")).strip().upper(),
        description=str(record.get("description", "")).strip(),
        tolerance_hz=tolerance_hz,
    )


def load_channels(path: Path | None) -> tuple[KnownChannel, ...]:
    if path is None:
        return ()
    path = path.expanduser()
    if not path.exists():
        raise FileNotFoundError(f"channel file not found: {path}")
    if path.suffix.casefold() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as handle:
            records = list(csv.DictReader(handle))
    else:
        with path.open(encoding="utf-8") as handle:
            payload = json.load(handle)
        if isinstance(payload, list):
            records = payload
        elif isinstance(payload, dict):
            # Accept existing Airband marker files as lightweight channel plans.
            records = payload.get("channels", payload.get("markers"))
        else:
            records = None
        if not isinstance(records, list):
            raise ValueError("channel JSON must contain a channels or markers array")
    channels = [
        _record_to_channel(dict(record), index)
        for index, record in enumerate(records, 1)
        if isinstance(record, dict)
    ]
    return tuple(sorted(channels, key=lambda channel: channel.frequency_hz))


def match_channel(
    channels: tuple[KnownChannel, ...],
    frequency_hz: float,
    bandwidth_hz: float = 0.0,
) -> KnownChannel | None:
    candidates = [
        channel
        for channel in channels
        if abs(channel.frequency_hz - frequency_hz)
        <= max(channel.tolerance_hz, bandwidth_hz / 2)
    ]
    return (
        min(candidates, key=lambda channel: abs(channel.frequency_hz - frequency_hz))
        if candidates
        else None
    )
