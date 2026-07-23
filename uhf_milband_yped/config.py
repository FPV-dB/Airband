"""Configuration and command-line parsing."""

from __future__ import annotations

import argparse
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Sequence


@dataclass(slots=True, frozen=True)
class Memory:
    name: str
    frequency_hz: int


DEFAULT_MEMORIES = (
    Memory("YPED Tower VHF", 118_300_000),
    Memory("YPED Approach VHF", 128_600_000),
    Memory("YPED Tower UHF", 257_800_000),
    Memory("YPED Approach UHF", 306_300_000),
    Memory("YPED ATIS UHF", 316_300_000),
    Memory("Military guard", 243_000_000),
)


@dataclass(slots=True)
class Config:
    device_type: str | None = None
    device_index: int = 0
    frequency_hz: int = 118_300_000
    channel_frequencies_hz: tuple[int, ...] = ()
    channel_descriptions: tuple[str, ...] = ()
    sample_rate: int = 2_000_000
    audio_rate: int = 48_000
    audio_cutoff_hz: float = 6_000.0
    channel_cutoff_hz: float = 12_000.0
    frequency_step_hz: int = 25_000
    lna_gain_db: int = 24
    vga_gain_db: int = 30
    rtl_gain_tenths_db: int | None = None
    amp_enabled: bool = False
    serial: str | None = None
    squelch_multiplier: float = 3.0
    squelch_hysteresis_db: float = 2.5
    squelch_hang_seconds: float = 0.65
    squelch_calibration_seconds: float = 1.5
    recording_enabled: bool = True
    recording_directory: Path = Path("airband_recordings")
    minimum_recording_seconds: float = 0.25
    preroll_seconds: float = 0.15
    audio_device: int | str | None = None
    audio_blocksize: int = 2_400
    queue_blocks: int = 12
    no_audio: bool = False
    duration_seconds: float | None = None
    headless: bool = False
    boot_animation_enabled: bool = True
    boot_style: str = "avionics"
    boot_duration: float = 2.5
    ascii_only: bool = False
    splash_map_style: str = "ansi"
    menu_theme: str = "instrument"
    colour_enabled: bool = True
    liveatc_enabled: bool = True
    liveatc_show_unverified: bool = False
    liveatc_confirm_before_open: bool = True
    liveatc_icao: str | None = None
    legal_accepted: bool = False
    log_level: str = "INFO"
    memories: tuple[Memory, ...] = field(default_factory=lambda: DEFAULT_MEMORIES)

    @property
    def selected_frequencies_hz(self) -> tuple[int, ...]:
        return self.channel_frequencies_hz or (self.frequency_hz,)

    @property
    def capture_center_hz(self) -> int:
        frequencies = self.selected_frequencies_hz
        return round((min(frequencies) + max(frequencies)) / 2)

    def validate(self) -> None:
        if self.device_type not in (None, "hackrf", "rtlsdr"):
            raise ValueError("device must be hackrf or rtlsdr")
        if self.device_index < 0:
            raise ValueError("device index cannot be negative")
        if not 1_000_000 <= self.frequency_hz <= 6_000_000_000:
            raise ValueError("frequency must be between 1 MHz and 6 GHz")
        if len(self.selected_frequencies_hz) > 20:
            raise ValueError("a maximum of 20 channels can be submitted to the receiver planner")
        if any(not 1_000_000 <= value <= 6_000_000_000 for value in self.selected_frequencies_hz):
            raise ValueError("all channel frequencies must be between 1 MHz and 6 GHz")
        if self.sample_rate != 2_000_000:
            raise ValueError("this receiver is designed for a 2 MS/s HackRF stream")
        if not 0 < self.audio_cutoff_hz < self.audio_rate / 2:
            raise ValueError("audio cutoff must be below the audio Nyquist frequency")
        if self.squelch_multiplier <= 1:
            raise ValueError("squelch multiplier must be greater than 1")
        if self.squelch_hang_seconds < 0:
            raise ValueError("squelch hang time cannot be negative")
        if self.minimum_recording_seconds < 0:
            raise ValueError("minimum recording duration cannot be negative")
        if self.boot_style not in ("avionics", "spectrum", "waterfall", "minimal"):
            raise ValueError("boot style must be avionics, spectrum, waterfall, or minimal")
        if self.boot_duration < 0:
            raise ValueError("boot duration cannot be negative")
        if self.splash_map_style not in ("ansi", "unicode", "ascii", "none"):
            raise ValueError("splash map style must be ansi, unicode, ascii, or none")
        if self.menu_theme not in (
            "instrument", "departure", "crt", "glass",
            "minimal", "bbs", "modern", "compact",
        ):
            raise ValueError("unknown menu theme")
        if self.liveatc_icao is not None and (
            len(self.liveatc_icao) != 4
            or not self.liveatc_icao.isascii()
            or not self.liveatc_icao.isalnum()
            or self.liveatc_icao != self.liveatc_icao.upper()
        ):
            raise ValueError("LiveATC airport ICAO must be four uppercase letters/digits")
        if self.lna_gain_db not in range(0, 41, 8):
            raise ValueError("HackRF LNA gain must be 0..40 dB in 8 dB steps")
        if not 0 <= self.vga_gain_db <= 62 or self.vga_gain_db % 2:
            raise ValueError("HackRF VGA gain must be 0..62 dB in 2 dB steps")


def _frequency(value: str) -> int:
    """Accept Hz or a value suffixed with k, M, or G."""
    text = value.strip().lower().replace("hz", "")
    multipliers = {"k": 1_000, "m": 1_000_000, "g": 1_000_000_000}
    multiplier = multipliers.get(text[-1:], 1)
    if multiplier != 1:
        text = text[:-1]
    try:
        return int(float(text) * multiplier)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid frequency: {value}") from exc


def _load_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return dict(data.get("receiver", data))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="UHF_Milband_YPED.py",
        description="Receive-only HackRF/RTL-SDR AM airband receiver (direct native libraries).",
        epilog=(
            "Airport-level LiveATC commands: airband liveatc YSSY; "
            "airband airport YSSY --liveatc"
        ),
    )
    parser.add_argument("frequency", nargs="?", type=_frequency, help="frequency in Hz or e.g. 118.3M")
    parser.add_argument(
        "-d",
        "--device",
        choices=("hackrf", "rtlsdr"),
        help="SDR hardware (asked interactively when omitted)",
    )
    parser.add_argument("--device-index", type=int, help="RTL-SDR device index (default: 0)")
    parser.add_argument("-f", "--freq", dest="frequency_option", type=_frequency)
    parser.add_argument(
        "--channel",
        action="append",
        type=_frequency,
        default=None,
        help="AM channel to plan; repeat up to 20 times (planner groups SDR windows)",
    )
    parser.add_argument("--config", type=Path, help="TOML configuration file")
    parser.add_argument("--serial", help="HackRF serial number")
    parser.add_argument("--lna-gain", type=int, metavar="DB")
    parser.add_argument("--vga-gain", type=int, metavar="DB")
    parser.add_argument(
        "--rtl-gain",
        type=float,
        metavar="DB",
        help="RTL-SDR manual tuner gain; automatic when omitted",
    )
    parser.add_argument("--amp", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--squelch", type=float, metavar="MULTIPLIER")
    parser.add_argument("--hang", type=float, metavar="SECONDS")
    parser.add_argument("--recordings", type=Path, metavar="DIRECTORY")
    parser.add_argument("--record", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--audio-device")
    parser.add_argument("--no-audio", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--boot-animation",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="enable or disable the terminal startup animation",
    )
    parser.add_argument(
        "--boot-style",
        choices=("avionics", "spectrum", "waterfall", "minimal"),
    )
    parser.add_argument("--boot-duration", type=float, metavar="SECONDS")
    parser.add_argument("--ascii-only", action="store_true")
    parser.add_argument(
        "--splash-map-style",
        choices=("ansi", "unicode", "ascii", "none"),
    )
    parser.add_argument(
        "--menu-theme",
        choices=("instrument", "departure", "crt", "glass", "minimal", "bbs", "modern", "compact"),
    )
    parser.add_argument("--colour", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument(
        "--accept-legal",
        action="store_true",
        help="acknowledge the receive-only educational-use notice (required when non-interactive)",
    )
    parser.add_argument("--duration", type=float, metavar="SECONDS", help="stop automatically (testing)")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    parser.add_argument("--list-audio-devices", action="store_true")
    return parser


def config_from_args(argv: Sequence[str] | None = None) -> tuple[Config, bool]:
    parser = build_parser()
    args = parser.parse_args(argv)
    from .ui.themes import load_appearance
    from .ui.external_services import load_external_services

    saved = load_appearance()
    external_services = load_external_services()
    values: dict[str, Any] = {}
    if "menu_theme" in saved:
        values["menu_theme"] = saved["menu_theme"]
    if "animations" in saved:
        values["boot_animation_enabled"] = saved["animations"]
    if "ascii_only" in saved:
        values["ascii_only"] = saved["ascii_only"]
    if "colour_enabled" in saved:
        values["colour_enabled"] = saved["colour_enabled"]
    if "splash_map_style" in saved:
        values["splash_map_style"] = saved["splash_map_style"]
    values.update(external_services)
    if args.config:
        values.update(_load_toml(args.config))
    aliases = {
        "device": "device_type",
        "device_index": "device_index",
        "frequency_option": "frequency_hz",
        "serial": "serial",
        "lna_gain": "lna_gain_db",
        "vga_gain": "vga_gain_db",
        "amp": "amp_enabled",
        "squelch": "squelch_multiplier",
        "hang": "squelch_hang_seconds",
        "recordings": "recording_directory",
        "record": "recording_enabled",
        "audio_device": "audio_device",
        "duration": "duration_seconds",
        "boot_animation": "boot_animation_enabled",
        "boot_style": "boot_style",
        "boot_duration": "boot_duration",
        "splash_map_style": "splash_map_style",
        "menu_theme": "menu_theme",
        "colour": "colour_enabled",
        "log_level": "log_level",
    }
    for source, target in aliases.items():
        value = getattr(args, source)
        if value is not None:
            values[target] = value
    if args.rtl_gain is not None:
        values["rtl_gain_tenths_db"] = round(args.rtl_gain * 10)
    if args.channel:
        values["channel_frequencies_hz"] = tuple(dict.fromkeys(args.channel))
    if args.frequency is not None:
        values["frequency_hz"] = args.frequency
    if args.no_audio:
        values["no_audio"] = True
    if args.headless:
        values["headless"] = True
    if args.ascii_only:
        values["ascii_only"] = True
    if args.accept_legal:
        values["legal_accepted"] = True
    if "recording_directory" in values:
        values["recording_directory"] = Path(values["recording_directory"]).expanduser()
    allowed = set(asdict(Config()))
    unknown = set(values) - allowed
    if unknown:
        parser.error(f"unknown config keys: {', '.join(sorted(unknown))}")
    config = Config(**values)
    try:
        config.validate()
    except ValueError as exc:
        parser.error(str(exc))
    return config, bool(args.list_audio_devices)
