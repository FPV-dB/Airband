"""Command-line runtime for the receive-only RF event scanner."""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

import numpy as np

from ..access_signals import AccessSignalDetector
from ..pager import PocsagSignalDecoder
from ..waterfall.config import WaterfallSettings, argparse_frequency
from ..waterfall.processing import SpectrumProcessor, crop_spectrum
from ..waterfall.sources import DemoIQSource, HackRFWaterfallSource, IQSource
from ..waterfall.terminal import KeyboardInput, TerminalSession
from .archive import EventArchive
from .channels import KnownChannel, load_channels, match_channel
from .classifiers import ClassifierRegistry
from .detector import EventTracker, WidebandEnergyDetector
from .features import FeatureExtractor
from .models import RFEvent, SignalClassification, SignalFeatures

RECEIVE_ONLY_NOTICE = (
    "RF Event Scanner is receive-only, uncalibrated hobbyist software. "
    "It must not be used for aviation operations, safety decisions, or "
    "unlawful interception."
)


@dataclass(slots=True)
class RFScanSettings:
    start_hz: int = 144_000_000
    end_hz: int = 150_000_000
    sample_rate: int | None = None
    fft_size: int = 4096
    refresh_rate: float = 12.0
    min_snr_db: float = 8.0
    release_frames: int = 3
    minimum_duration: float = 0.05
    lna_gain_db: int = 24
    vga_gain_db: int = 20
    serial: str | None = None
    channels_path: Path | None = None
    event_filters: tuple[str, ...] = ()
    exclude_continuous_carrier: bool = False
    recording_enabled: bool = True
    record_iq: bool = False
    audio_format: str = "wav"
    output_directory: Path = Path("events")
    demo: bool = False
    duration_seconds: float | None = None
    access_signals_enabled: bool = False
    access_profile: str = "auto"
    pager_decode_enabled: bool = False
    pager_baud_rate: int | None = None
    pager_preset: str | None = None

    @property
    def waterfall_settings(self) -> WaterfallSettings:
        return WaterfallSettings(
            start_hz=self.start_hz,
            end_hz=self.end_hz,
            sample_rate=self.sample_rate,
            fft_size=self.fft_size,
            refresh_rate=self.refresh_rate,
            lna_gain_db=self.lna_gain_db,
            vga_gain_db=self.vga_gain_db,
            serial=self.serial,
            averaging=0.35,
            activity_threshold_db=self.min_snr_db,
            demo=self.demo,
        )

    @property
    def effective_sample_rate(self) -> int:
        return self.waterfall_settings.effective_sample_rate

    def validate(self) -> None:
        self.waterfall_settings.validate()
        if not 1.0 <= self.min_snr_db <= 60.0:
            raise ValueError("minimum SNR must be between 1 and 60 dB")
        if self.release_frames < 1:
            raise ValueError("release frames must be positive")
        if self.minimum_duration < 0:
            raise ValueError("minimum duration cannot be negative")
        if self.duration_seconds is not None and self.duration_seconds <= 0:
            raise ValueError("duration must be positive")
        if self.audio_format not in ("wav", "mp3", "none"):
            raise ValueError("audio format must be wav, mp3, or none")
        if self.access_profile not in ("auto", "secplus_v1", "marantec_static49"):
            raise ValueError("unknown access-signal profile")
        if self.pager_baud_rate not in (None, 512, 1200, 2400):
            raise ValueError("POCSAG baud rate must be 512, 1200, 2400, or auto")
        if self.pager_preset not in (None, "au-national"):
            raise ValueError("unknown pager frequency preset")


@dataclass(slots=True)
class EventResult:
    observed_at: datetime
    features: SignalFeatures
    classification: SignalClassification
    channel: KnownChannel | None
    archive_path: Path | None


def build_rfscan_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="airband rfscan",
        description="Receive-only wideband RF signal-event scanner and classifier.",
    )
    parser.add_argument("--start", type=argparse_frequency, default=144_000_000)
    parser.add_argument("--end", type=argparse_frequency, default=150_000_000)
    parser.add_argument("--sample-rate", type=argparse_frequency)
    parser.add_argument("--fft-size", type=int, default=4096)
    parser.add_argument("--refresh-rate", type=float, default=12.0)
    parser.add_argument("--min-snr", type=float, default=8.0)
    parser.add_argument("--release-frames", type=int, default=3)
    parser.add_argument("--minimum-duration", type=float, default=0.05)
    parser.add_argument("--lna-gain", type=int, default=24)
    parser.add_argument("--vga-gain", type=int, default=20)
    parser.add_argument("--serial")
    parser.add_argument("--channels", type=Path, help="known channels in JSON or CSV")
    parser.add_argument(
        "--event",
        action="append",
        choices=(
            "voice",
            "pocsag",
            "fsk",
            "dtmf",
            "tone",
            "carrier",
            "unknown",
            "burst",
            "access",
        ),
        default=None,
    )
    parser.add_argument(
        "--access-signals",
        action="store_true",
        help="enable receive-only OOK access-signal decoding",
    )
    parser.add_argument(
        "--access-profile",
        choices=("auto", "secplus_v1", "marantec_static49"),
        help="enable and restrict receive-only access-signal decoding",
    )
    parser.add_argument(
        "--pager-decode",
        action="store_true",
        help="enable receive-only POCSAG message decoding",
    )
    parser.add_argument(
        "--pager-baud",
        choices=("auto", "512", "1200", "2400"),
        help="enable POCSAG decoding at one baud rate or auto-detect",
    )
    parser.add_argument(
        "--pager-preset",
        choices=("au-national",),
        help="scan the ACMA nationwide exterior paging channels",
    )
    parser.add_argument("--exclude-continuous-carrier", action="store_true")
    parser.add_argument("--record", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--record-iq", action="store_true")
    parser.add_argument("--audio-format", choices=("wav", "mp3", "none"), default="wav")
    parser.add_argument("--output", type=Path, default=Path("events"))
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--duration", type=float)
    parser.add_argument("--accept-legal", action="store_true")
    return parser


def settings_from_args(arguments: Sequence[str]) -> tuple[RFScanSettings, bool]:
    parser = build_rfscan_parser()
    args = parser.parse_args(arguments)
    settings = RFScanSettings(
        start_hz=148_000_000 if args.pager_preset == "au-national" else args.start,
        end_hz=148_700_000 if args.pager_preset == "au-national" else args.end,
        sample_rate=args.sample_rate,
        fft_size=args.fft_size,
        refresh_rate=args.refresh_rate,
        min_snr_db=args.min_snr,
        release_frames=args.release_frames,
        minimum_duration=args.minimum_duration,
        lna_gain_db=args.lna_gain,
        vga_gain_db=args.vga_gain,
        serial=args.serial,
        channels_path=args.channels,
        event_filters=tuple(args.event or ()),
        exclude_continuous_carrier=args.exclude_continuous_carrier,
        recording_enabled=args.record,
        record_iq=args.record_iq,
        audio_format=args.audio_format,
        output_directory=args.output,
        demo=args.demo,
        duration_seconds=args.duration,
        access_signals_enabled=args.access_signals or args.access_profile is not None,
        access_profile=args.access_profile or "auto",
        pager_decode_enabled=(
            args.pager_decode
            or args.pager_baud is not None
            or args.pager_preset is not None
        ),
        pager_baud_rate=(
            None
            if args.pager_baud in (None, "auto")
            else int(args.pager_baud)
        ),
        pager_preset=args.pager_preset,
    )
    try:
        settings.validate()
        load_channels(settings.channels_path)
        if settings.recording_enabled and settings.audio_format == "mp3":
            EventArchive(settings.output_directory, audio_format="mp3")
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
    return settings, bool(args.accept_legal)


def _event_matches(label: str, filters: tuple[str, ...]) -> bool:
    if not filters:
        return True
    families = {
        "voice": "voice" in label,
        "pocsag": "pocsag" in label,
        "fsk": "fsk" in label or "pocsag" in label,
        "dtmf": label == "dtmf",
        "tone": "tone" in label or label == "dtmf",
        "carrier": "carrier" in label,
        "unknown": "unknown" in label,
        "burst": "burst" in label,
        "access": label in (
            "security_plus_v1_candidate",
            "marantec_static49_candidate",
        ),
    }
    return any(families.get(name, False) for name in filters)


class RFScannerApplication:
    def __init__(self, settings: RFScanSettings, source: IQSource) -> None:
        self.settings = settings
        self.source = source
        self.channels = load_channels(settings.channels_path)
        self.processor = SpectrumProcessor(
            settings.effective_sample_rate,
            settings.fft_size,
            averaging=0.35,
        )
        self.detector = WidebandEnergyDetector(settings.min_snr_db)
        self.tracker = EventTracker(
            release_frames=settings.release_frames,
            max_iq_blocks=48
            if settings.pager_decode_enabled
            else 24
            if settings.access_signals_enabled
            else 12,
        )
        self.extractor = FeatureExtractor()
        self.classifiers = ClassifierRegistry()
        self.access_detector = (
            AccessSignalDetector.for_profile(settings.access_profile)
            if settings.access_signals_enabled
            else None
        )
        self.pager_decoder = (
            PocsagSignalDecoder(
                (settings.pager_baud_rate,)
                if settings.pager_baud_rate is not None
                else (512, 1200, 2400)
            )
            if settings.pager_decode_enabled
            else None
        )
        self.archive = (
            EventArchive(
                settings.output_directory,
                record_iq=settings.record_iq,
                audio_format=settings.audio_format,
            )
            if settings.recording_enabled
            else None
        )
        self.keyboard = KeyboardInput()
        self.results: deque[EventResult] = deque(maxlen=18)
        self.events_seen = 0
        self.running = True
        self.paused = False
        self.last_noise_dbfs = -120.0

    def _complete(self, event: RFEvent) -> None:
        if (
            len(event.detections) < 2
            or event.duration_seconds < self.settings.minimum_duration
        ):
            return
        features = self.extractor.extract(event)
        access = self.access_detector.analyse(event) if self.access_detector else None
        pager = self.pager_decoder.analyse(event) if self.pager_decoder else None
        if access is not None:
            attributes = {
                "protocol": access.protocol,
                "frame_hex": access.frame_hex,
                "frame_format": access.frame_format,
                "symbol_count": access.symbol_count,
                "frames_observed": access.frames_observed,
                "frames_agreeing": access.frames_agreeing,
                "timing_unit_us": round(access.timing_unit_us, 3),
                "timing_residual_percent": round(
                    access.timing_residual_percent,
                    3,
                ),
                "integrity": access.integrity,
                "pulse_count": access.pulse_count,
                **access.attributes,
            }
            classification = SignalClassification(
                label=access.label,
                confidence=access.confidence,
                centre_frequency_hz=features.centre_frequency_hz,
                bandwidth_hz=features.bandwidth_hz,
                duration_seconds=features.duration_seconds,
                attributes=attributes,
            )
        elif pager is not None:
            confidence = min(
                0.99,
                0.82
                + min(0.10, pager.sync_words * 0.03)
                - min(0.12, pager.corrected_bits * 0.01),
            )
            classification = SignalClassification(
                label="pocsag_decoded",
                confidence=confidence,
                centre_frequency_hz=features.centre_frequency_hz,
                bandwidth_hz=features.bandwidth_hz,
                duration_seconds=features.duration_seconds,
                attributes={
                    "protocol": "POCSAG",
                    "baud_rate": pager.baud_rate,
                    "inverted": pager.inverted,
                    "sync_words": pager.sync_words,
                    "corrected_bits": pager.corrected_bits,
                    "messages": [asdict(message) for message in pager.messages],
                },
            )
        else:
            classification = self.classifiers.classify(features)
        if (
            self.settings.exclude_continuous_carrier
            and classification.label == "continuous_carrier"
        ) or not _event_matches(classification.label, self.settings.event_filters):
            return
        channel = match_channel(
            self.channels,
            features.centre_frequency_hz,
            features.bandwidth_hz,
        )
        archive_path = (
            self.archive.save(event, features, classification, channel)
            if self.archive
            else None
        )
        self.events_seen += 1
        result = EventResult(
            datetime.now().astimezone(),
            features,
            classification,
            channel,
            archive_path,
        )
        self.results.appendleft(result)
        if not sys.stdout.isatty():
            detail = self._result_detail(result)
            print(
                f"{features.centre_frequency_hz / 1e6:12.6f} MHz "
                f"{classification.label:<20} {classification.confidence:5.0%} "
                f"{features.duration_seconds:6.2f}s {features.snr_db:6.1f} dB"
                f" {detail}" if detail != "—" else "",
                flush=True,
            )

    @staticmethod
    def _result_detail(result: EventResult) -> str:
        messages = result.classification.attributes.get("messages")
        if isinstance(messages, list) and messages:
            message = messages[0]
            if isinstance(message, dict):
                content = (
                    message.get("alpha")
                    or message.get("numeric")
                    or message.get("raw_message_hex")
                    or ""
                )
                return f"{message.get('capcode', '?')}: {content}"
        frame = result.classification.attributes.get("frame_hex")
        if isinstance(frame, str) and frame:
            return frame
        return result.channel.label if result.channel else "—"

    def _render(self, terminal: TerminalSession) -> None:
        width = max(78, min(120, shutil.get_terminal_size((100, 30)).columns))
        rule = "─" * width
        recording = (
            f"{self.settings.audio_format.upper()}"
            + (" + IQ" if self.settings.record_iq else "")
            if self.archive
            else "disabled"
        )
        lines = [
            "\x1b[H",
            "RF EVENT SCANNER",
            rule,
            (
                f"Range: {self.settings.start_hz / 1e6:.3f}–"
                f"{self.settings.end_hz / 1e6:.3f} MHz   "
                f"Sample rate: {self.settings.effective_sample_rate / 1e6:.1f} MS/s"
            ),
            (
                f"Events: {self.events_seen:<6} Active: {len(self.tracker.active):<4} "
                f"Noise: {self.last_noise_dbfs:6.1f} dBFS   Recording: {recording}"
            ),
            (
                f"Known channels: {len(self.channels):<5} "
                f"Minimum SNR: {self.settings.min_snr_db:.1f} dB   "
                f"{'PAUSED' if self.paused else 'SCANNING'}"
            ),
            (
                f"Access decoder: "
                f"{self.settings.access_profile if self.access_detector else 'disabled'}   "
                f"Pager decoder: "
                f"{self.settings.pager_baud_rate or 'auto' if self.pager_decoder else 'disabled'}"
            ),
            rule,
            "TIME       FREQUENCY     TYPE                  CONF    DUR      SNR   DETAILS / CHANNEL",
        ]
        for result in self.results:
            detail = self._result_detail(result)[:24]
            lines.append(
                f"{result.observed_at:%H:%M:%S}   "
                f"{result.features.centre_frequency_hz / 1e6:10.6f}    "
                f"{result.classification.label[:20]:<20} "
                f"{result.classification.confidence:5.0%}  "
                f"{result.features.duration_seconds:6.2f}s "
                f"{result.features.snr_db:6.1f}  {detail}"
            )
        while len(lines) < 27:
            lines.append("")
        lines.extend(
            (
                rule,
                "[P] pause   [Q/Esc] quit   Receive-only: no transmission or replay",
                "\x1b[J",
            )
        )
        terminal.write("\n".join(lines))

    def run(self) -> int:
        started_at = time.monotonic()
        next_render = 0.0
        try:
            self.source.start()
            with TerminalSession() as terminal:
                for iq in self.source.samples():
                    if (
                        self.settings.duration_seconds is not None
                        and time.monotonic() - started_at >= self.settings.duration_seconds
                    ):
                        break
                    for action in self.keyboard.poll():
                        if action == "quit":
                            self.running = False
                        elif action == "pause":
                            self.paused = not self.paused
                    if not self.running:
                        break
                    now = time.monotonic()
                    if not self.paused:
                        frame = crop_spectrum(
                            self.processor.process(iq, self.source.centre_hz, now),
                            self.settings.start_hz,
                            self.settings.end_hz,
                        )
                        self.last_noise_dbfs = float(np.percentile(frame.power_dbfs, 35))
                        for event in self.tracker.update(
                            self.detector.detect(frame),
                            frame,
                            iq,
                            capture_centre_hz=self.source.centre_hz,
                            sample_rate=self.settings.effective_sample_rate,
                        ):
                            self._complete(event)
                    if now >= next_render:
                        if terminal.interactive:
                            self._render(terminal)
                        next_render = now + 1.0 / min(10.0, self.settings.refresh_rate)
        finally:
            for event in self.tracker.flush():
                self._complete(event)
            self.source.close()
        return 0


def _confirm_receive_only(accepted: bool) -> bool:
    if accepted:
        return True
    if sys.stdin.isatty() and sys.stdout.isatty():
        print(RECEIVE_ONLY_NOTICE)
        return input("Continue with receive-only RF event scanning? [Y]: ").strip().casefold() == "y"
    return False


def run_rfscan_cli(arguments: Sequence[str]) -> int:
    settings, accepted = settings_from_args(arguments)
    if not settings.demo and not _confirm_receive_only(accepted):
        print(
            "RF Event Scanner did not open the HackRF. Use --accept-legal for "
            "an explicit non-interactive receive-only run.",
            file=sys.stderr,
        )
        return 2
    if not sys.stdout.isatty() and settings.duration_seconds is None:
        print("Non-interactive RF scanning requires --duration.", file=sys.stderr)
        return 2
    source: IQSource = (
        DemoIQSource(settings.waterfall_settings)
        if settings.demo
        else HackRFWaterfallSource(settings.waterfall_settings)
    )
    return RFScannerApplication(settings, source).run()
