#!/usr/bin/env python3
"""Build the bundled receiver channel list from an official ERSA complete PDF.

This is a development/update tool. pypdf and cryptography are not runtime
dependencies of the receiver.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

from pypdf import PdfReader


HEADER = re.compile(r"(?m)^([A-Z][A-Z0-9 /().&,'’-]{2,}) ELEV \d+")
ICAO = re.compile(r"\bY[A-Z]{3}\b")
STATE = re.compile(r"\b(NSW|VIC|QLD|SA|WA|TAS|NT|ACT|OTH)\s+UTC\b")
SECTION = "ATS AND AERODROME COMMUNICATION FACILITIES"
END_HEADINGS = (
    "RADIO NAVIGATION",
    "AERODROME WEATHER",
    "LOCAL TRAFFIC",
    "FLIGHT PROCEDURES",
    "CHARTS RELATED",
    "ADDITIONAL INFORMATION",
    "HANDLING SERVICES",
    "PHYSICAL CHARACTERISTICS",
    "AERODROME AND APPROACH LIGHTING",
    "OTHER LIGHTING",
    "RUNWAY",
)
SERVICE = re.compile(
    r"^(FIA|CTAF(?:/AFRU)?|TWR|SMC(?:V)?|ACD|APP/DEP|APP|DEP|ATIS|AWIS|"
    r"UNICOM|FIS|AFRU|PAL|MBZ|GND|GROUND|TOWER)\s+(.+)$"
)
FREQUENCY = re.compile(
    r"\b("
    r"1(?:1[89]|2\d|3[0-6])(?:\.\d{1,3})?"
    r"|2(?:2[5-9]|[3-9]\d)(?:\.\d{1,3})?"
    r"|3\d{2}(?:\.\d{1,3})?"
    r")\b"
)


def service_name(code: str, description: str) -> str:
    upper = description.upper()
    if code in ("SMC", "SMCV", "ACD", "GND", "GROUND") or "GROUND" in upper:
        return "Ground"
    if code in ("TWR", "TOWER") or "TOWER" in upper:
        return "Tower"
    if code.startswith("CTAF"):
        return "CTAF"
    if code.startswith("APP"):
        return "Approach"
    if code == "DEP":
        return "Departure"
    if code == "ATIS":
        return "ATIS"
    if code == "AWIS":
        return "AWIS"
    if code == "FIA":
        return "Flight information"
    return code


def load_locations(path: Path | None) -> dict[str, tuple[str, str]]:
    if path is None:
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {
            row["ident"]: (row.get("municipality", ""), row.get("iata_code", ""))
            for row in csv.DictReader(handle)
            if row.get("ident")
        }


def extract(
    pdf_path: Path,
    effective: str,
    source_url: str,
    locations: dict[str, tuple[str, str]] | None = None,
) -> dict[str, object]:
    reader = PdfReader(pdf_path)
    current_name = ""
    current_icao = ""
    current_state = ""
    channels: list[dict[str, object]] = []
    seen: set[tuple[str, str, int, str]] = set()
    locations = locations or {}

    def add_section(text: str, aerodrome: str, icao: str, state: str) -> None:
        if not aerodrome or SECTION not in text:
            return
        block = text.split(SECTION, 1)[1]
        end_positions = [block.find(heading) for heading in END_HEADINGS if heading in block]
        if end_positions:
            block = block[: min(position for position in end_positions if position >= 0)]

        for raw_line in block.splitlines():
            line = " ".join(raw_line.split())
            match = SERVICE.match(line)
            if not match:
                continue
            code, description = match.groups()
            frequencies = FREQUENCY.findall(description)
            if not frequencies:
                continue
            label = service_name(code, description)
            callsign = FREQUENCY.sub("", description)
            callsign = re.sub(r"\(\d+\)", "", callsign)
            callsign = " ".join(callsign.split()).strip(" -/,")
            for frequency in frequencies:
                frequency_hz = round(float(frequency) * 1_000_000)
                key = (icao, label, frequency_hz, "")
                if key in seen:
                    continue
                seen.add(key)
                city, iata = locations.get(icao, (aerodrome.title(), ""))
                channels.append(
                    {
                        "aerodrome": aerodrome.title(),
                        "icao": icao,
                        "state": state,
                        "city": city or aerodrome.title(),
                        "iata": iata,
                        "service": label,
                        "service_code": code,
                        "callsign": callsign.title(),
                        "frequency_hz": frequency_hz,
                        "band": "VHF AM" if frequency_hz < 200_000_000 else "UHF AM",
                    }
                )

    for page in reader.pages:
        text = page.extract_text() or ""
        header = HEADER.search(text)
        if not header:
            add_section(text, current_name, current_icao, current_state)
            continue

        # A page can begin with the previous aerodrome's final communications
        # section and introduce the next aerodrome halfway down. Attribute each
        # segment separately instead of assigning the whole page to the new one.
        add_section(text[: header.start()], current_name, current_icao, current_state)
        candidate = " ".join(header.group(1).split())
        footer = re.search(r"FAC [A-Z] - \d+", text)
        after = text[header.end() : header.end() + 700]
        icao_match = ICAO.search(after)
        state_match = STATE.search(after)
        if footer and icao_match and state_match:
            current_name = candidate
            current_icao = icao_match.group(0)
            current_state = state_match.group(1)
        add_section(text[header.start() :], current_name, current_icao, current_state)

    channels.sort(
        key=lambda item: (
            str(item["aerodrome"]),
            str(item["service"]),
            int(item["frequency_hz"]),
        )
    )
    return {
        "source": "Airservices Australia En Route Supplement Australia (ERSA)",
        "source_url": source_url,
        "location_source": "OurAirports airports.csv (municipality and IATA only)",
        "effective": effective,
        "channel_count": len(channels),
        "channels": channels,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--effective", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--airports-csv", type=Path)
    args = parser.parse_args()
    data = extract(
        args.pdf,
        args.effective,
        args.source_url,
        load_locations(args.airports_csv),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    print(
        f"Wrote {data['channel_count']} channels to {args.output} "
        f"(effective {data['effective']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
