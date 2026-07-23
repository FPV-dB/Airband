"""Application orchestration."""

from __future__ import annotations

import logging
import os
import shutil
import signal
import sys
import time
import textwrap
from dataclasses import dataclass
from threading import Event
from typing import Callable, Sequence

import numpy as np

from .audio import AudioOutput
from .config import Config, config_from_args
from .dsp import Demodulator
from .frequencies import FrequencyDatabase
from .hackrf import HackRFError, HackRFReceiver
from .liveatc import (
    LiveATCDatabase,
    describe_liveatc,
    normalise_icao,
    open_liveatc_airport,
)
from .planner import HardwareCapabilities, PlannedChannel, ReceiverPlanner, ReceiverWindow
from .recorder import Recorder
from .rtlsdr import RTLSDRError, RTLSDRReceiver
from .squelch import Squelch, SquelchState
from .ui import Command, ConsoleUI, UIStatus
from .ui.boot_animation import BootAnimator, StartupStatus
from .ui.themes import get_theme

LOG = logging.getLogger(__name__)

LEGAL_NOTICE = (
    "LEGAL NOTICE: This application is RECEIVE ONLY and contains no transmit "
    "code path. It is provided for educational use only. It MUST NOT be used for "
    "aviation operations in any form, including navigation, flight planning, "
    "traffic separation, safety decisions, or operational monitoring. It is not "
    "certified aviation equipment and must never be relied upon for safety of "
    "life. The user is responsible for complying with all applicable radio, "
    "communications, aviation, and privacy laws."
)


def _confirm_legal(
    config: Config,
    input_function: Callable[[str], str] = input,
) -> bool:
    terminal_width = shutil.get_terminal_size((80, 24)).columns
    width = max(52, min(88, terminal_width))
    lines = ["RECEIVE ONLY • EDUCATIONAL USE", ""]
    lines.extend(
        textwrap.wrap(
            LEGAL_NOTICE,
            width=width - 8,
            break_long_words=False,
            break_on_hyphens=False,
        )
    )
    lines.extend(("", "Press Y to acknowledge these conditions and continue."))
    print(
        "\n"
        + get_theme(config.menu_theme).draw_dialog(
            "LEGAL ACKNOWLEDGEMENT",
            lines,
            width=width,
            unicode=not config.ascii_only,
            colour=(
                config.colour_enabled
                and sys.stdout.isatty()
                and "NO_COLOR" not in os.environ
            ),
        )
    )
    if sys.stdin.isatty() and not config.headless:
        response = input_function("\nAcknowledgement [Y]: ").strip().casefold()
        return response == "y"
    return config.legal_accepted


@dataclass(slots=True)
class Runtime:
    started_at: float
    transmission_started_at: float | None = None
    memory_index: int = -1


@dataclass(slots=True)
class ChannelPipeline:
    frequency_hz: int
    demodulator: Demodulator
    squelch: Squelch
    recorder: Recorder
    transmission_started_at: float | None = None
    signal_dbfs: float = -120.0


class AirbandApplication:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.receiver = (
            HackRFReceiver(config)
            if config.device_type == "hackrf"
            else RTLSDRReceiver(config)
        )
        self.pipelines = self._make_pipelines(config.selected_frequencies_hz)
        self.audio = AudioOutput(
            sample_rate=config.audio_rate,
            device=config.audio_device,
            blocksize=config.audio_blocksize,
            disabled=config.no_audio,
        )
        self.ui = ConsoleUI(config)
        self.boot_animator = BootAnimator(
            enabled=config.boot_animation_enabled and not config.headless,
            theme=config.boot_style,
            duration=config.boot_duration,
            use_unicode=not config.ascii_only,
            menu_theme=config.menu_theme,
        )
        self.stop_event = Event()
        self.waterfall_requested = False
        self.runtime = Runtime(started_at=time.monotonic())
        self.frequency_database = FrequencyDatabase()
        self.status = UIStatus(
            device_name="HackRF One" if config.device_type == "hackrf" else "RTL-SDR",
            frequency_hz=config.capture_center_hz,
            squelch_multiplier=config.squelch_multiplier,
            recording_enabled=config.recording_enabled,
        )

    def _make_pipelines(self, frequencies: tuple[int, ...]) -> list[ChannelPipeline]:
        center = round((min(frequencies) + max(frequencies)) / 2)
        return [
            ChannelPipeline(
                frequency_hz=frequency_hz,
                demodulator=Demodulator(self.config, frequency_hz - center),
                squelch=Squelch(
                    multiplier=self.config.squelch_multiplier,
                    hang_seconds=self.config.squelch_hang_seconds,
                    calibration_seconds=self.config.squelch_calibration_seconds,
                    hysteresis_db=self.config.squelch_hysteresis_db,
                ),
                recorder=Recorder(
                    directory=self.config.recording_directory,
                    sample_rate=self.config.audio_rate,
                    minimum_seconds=self.config.minimum_recording_seconds,
                    preroll_seconds=self.config.preroll_seconds,
                    enabled=self.config.recording_enabled,
                ),
            )
            for frequency_hz in frequencies
        ]

    def request_stop(self, *_: object) -> None:
        self.stop_event.set()

    def _retune(self, frequency_hz: int) -> None:
        self._retune_channels((frequency_hz,))

    def _retune_channels(self, frequencies: tuple[int, ...]) -> None:
        for pipeline in self.pipelines:
            pipeline.recorder.close()
        center = round((min(frequencies) + max(frequencies)) / 2)
        self.receiver.set_frequency(center)
        self.config.frequency_hz = frequencies[0]
        self.config.channel_frequencies_hz = frequencies if len(frequencies) > 1 else ()
        self.pipelines = self._make_pipelines(frequencies)
        self.runtime.transmission_started_at = None
        self.status.frequency_hz = center

    def _apply_squelch_config(self) -> None:
        multiplier = max(1.05, min(100.0, self.config.squelch_multiplier))
        self.config.squelch_multiplier = multiplier
        for pipeline in self.pipelines:
            pipeline.squelch.set_multiplier(multiplier)
            pipeline.squelch.hang_seconds = self.config.squelch_hang_seconds

    def _handle_commands(self) -> None:
        for command in self.ui.read_commands():
            if command in (Command.QUIT, Command.STOP_LISTENING):
                if command is Command.STOP_LISTENING:
                    LOG.info("Listening stopped by Escape key")
                self.stop_event.set()
            elif command is Command.FREQUENCY_UP:
                self.config.liveatc_icao = None
                self._retune_channels(
                    tuple(
                        frequency + self.config.frequency_step_hz
                        for frequency in self.config.selected_frequencies_hz
                    )
                )
            elif command is Command.FREQUENCY_DOWN:
                self.config.liveatc_icao = None
                self._retune_channels(
                    tuple(
                        frequency - self.config.frequency_step_hz
                        for frequency in self.config.selected_frequencies_hz
                    )
                )
            elif command is Command.SQUELCH_UP:
                # Higher multiplier means a stronger signal is required: quieter.
                self.config.squelch_multiplier *= 1.15
                self._apply_squelch_config()
            elif command is Command.SQUELCH_DOWN:
                self.config.squelch_multiplier /= 1.15
                self._apply_squelch_config()
            elif command is Command.TOGGLE_RECORDING:
                enabled = not any(pipeline.recorder.enabled for pipeline in self.pipelines)
                for pipeline in self.pipelines:
                    if pipeline.recorder.enabled != enabled:
                        pipeline.recorder.toggle()
            elif command is Command.OPTIONS:
                self.ui.appearance_options()
                self._apply_squelch_config()
            elif command is Command.LIVEATC:
                self.ui.open_liveatc(self.config.liveatc_icao)
            elif command is Command.WATERFALL:
                if self.config.device_type == "hackrf":
                    LOG.info("Switching from receiver to wideband waterfall")
                    self.waterfall_requested = True
                    self.stop_event.set()
                else:
                    LOG.warning("Waterfall requested with unsupported SDR device")
            elif command is Command.NEXT_MEMORY:
                channel = self.ui.select_channel(self.frequency_database)
                if channel is not None:
                    LOG.info("Selected channel: %s", channel.display)
                    self.config.liveatc_icao = channel.icao
                    self._retune(channel.frequency_hz)

    @staticmethod
    def _spectrum(iq: np.ndarray, bins: int = 64) -> tuple[float, ...]:
        size = min(4096, iq.size)
        if size < bins:
            return ()
        samples = iq[-size:] * np.hanning(size)
        power = 20.0 * np.log10(np.abs(np.fft.fftshift(np.fft.fft(samples))) + 1e-8)
        groups = np.array_split(power, bins)
        reduced = np.array([np.max(group) for group in groups])
        low, high = np.percentile(reduced, (10, 98))
        normalized = np.clip((reduced - low) / max(1.0, high - low), 0.0, 1.0)
        return tuple(float(value) for value in normalized)

    def _update_status(self, iq: np.ndarray) -> None:
        now = time.monotonic()
        active = [
            pipeline for pipeline in self.pipelines
            if pipeline.squelch.state in (SquelchState.OPEN, SquelchState.HANG)
        ]
        durations = [
            now - pipeline.transmission_started_at
            for pipeline in active
            if pipeline.transmission_started_at is not None
        ]
        strongest = max(self.pipelines, key=lambda pipeline: pipeline.signal_dbfs)
        if any(pipeline.squelch.state is SquelchState.OPEN for pipeline in self.pipelines):
            overall_state = SquelchState.OPEN
        elif any(pipeline.squelch.state is SquelchState.HANG for pipeline in self.pipelines):
            overall_state = SquelchState.HANG
        elif any(pipeline.squelch.state is SquelchState.CALIBRATING for pipeline in self.pipelines):
            overall_state = SquelchState.CALIBRATING
        else:
            overall_state = SquelchState.CLOSED
        self.status.signal_dbfs = strongest.signal_dbfs
        self.status.noise_dbfs = strongest.squelch.noise_dbfs
        self.status.threshold_dbfs = strongest.squelch.threshold_dbfs
        self.status.squelch_state = overall_state
        self.status.squelch_multiplier = strongest.squelch.multiplier
        self.status.recording_active = any(pipeline.recorder.active for pipeline in self.pipelines)
        self.status.recording_enabled = any(pipeline.recorder.enabled for pipeline in self.pipelines)
        self.status.transmission_seconds = max(durations, default=0.0)
        self.status.recordings = sum(pipeline.recorder.completed for pipeline in self.pipelines)
        self.status.dropped_blocks = self.receiver.dropped_blocks
        self.status.underflows = self.audio.underflows
        self.status.spectrum = self._spectrum(iq)
        self.status.channel_states = tuple(
            f"{pipeline.frequency_hz / 1e6:.3f} {pipeline.squelch.state.value}"
            for pipeline in self.pipelines
        )
        try:
            import psutil

            self.status.cpu_percent = psutil.Process().cpu_percent(interval=None)
        except ImportError:
            self.status.cpu_percent = 0.0

    def _probe_startup(self) -> tuple[StartupStatus, BaseException | None]:
        errors: dict[str, str] = {}
        failure: BaseException | None = None
        device_connected = False
        audio_available = False
        recorder_ready = False
        try:
            self.receiver.open()
            device_connected = True
        except BaseException as exc:
            errors["USB DEVICE"] = str(exc)
            failure = exc
        try:
            self.audio.probe()
            audio_available = not self.config.no_audio
        except BaseException as exc:
            errors["AUDIO OUTPUT"] = str(exc)
            failure = failure or exc
        try:
            for pipeline in self.pipelines:
                pipeline.recorder.probe()
            recorder_ready = self.config.recording_enabled
        except BaseException as exc:
            errors["RECORDING SYSTEM"] = str(exc)
            failure = failure or exc
        status = StartupStatus(
            hackrf_found=True,
            device_connected=device_connected,
            audio_available=audio_available,
            dsp_ready=bool(self.pipelines),
            recorder_ready=recorder_ready,
            frequency_hz=self.config.capture_center_hz,
            sample_rate=self.config.sample_rate,
            audio_rate=self.config.audio_rate,
            device_name="HackRF One" if self.config.device_type == "hackrf" else "RTL-SDR",
            library_name="libhackrf" if self.config.device_type == "hackrf" else "librtlsdr",
            audio_enabled=not self.config.no_audio,
            recording_enabled=self.config.recording_enabled,
            errors=errors,
        )
        return status, failure

    def run(self) -> int:
        old_handlers = {
            sig: signal.signal(sig, self.request_stop)
            for sig in (signal.SIGINT, signal.SIGTERM)
        }
        try:
            startup, failure = self._probe_startup()
            self.boot_animator.run(startup, show_splash=False)
            if failure is not None:
                raise failure
            with self.ui:
                self.audio.start()
                self.receiver.start()
                self.runtime.started_at = time.monotonic()
                self.ui.draw(self.status, force=True)
                for iq in self.receiver.samples():
                    if self.stop_event.is_set():
                        break
                    self._handle_commands()
                    audible_blocks: list[np.ndarray] = []
                    fallback_audio: np.ndarray | None = None
                    now = time.monotonic()
                    for pipeline in self.pipelines:
                        block = pipeline.demodulator.process(iq)
                        fallback_audio = block.audio
                        pipeline.signal_dbfs = block.signal_dbfs
                        squelch = pipeline.squelch.update(block.signal_dbfs)
                        if squelch.opened:
                            pipeline.transmission_started_at = now
                            pipeline.recorder.start(pipeline.frequency_hz)
                        if squelch.audible:
                            audible_blocks.append(block.audio)
                            pipeline.recorder.write(block.audio)
                        else:
                            pipeline.recorder.remember(block.audio)
                        if squelch.closed:
                            pipeline.transmission_started_at = None
                            pipeline.recorder.finish()
                    if audible_blocks:
                        mixed = np.sum(audible_blocks, axis=0) / np.sqrt(len(audible_blocks))
                        mixed = np.tanh(mixed).astype(np.float32)
                        self.audio.write(mixed, True)
                    elif fallback_audio is not None:
                        self.audio.write(fallback_audio, False)

                    self._update_status(iq)
                    self.ui.draw(self.status)
                    if (
                        self.config.duration_seconds is not None
                        and time.monotonic() - self.runtime.started_at >= self.config.duration_seconds
                    ):
                        break
            return 0
        finally:
            for pipeline in self.pipelines:
                pipeline.recorder.close()
            self.audio.close()
            self.receiver.close()
            self.ui.close()
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        filename="Airband.log",
    )


def _post_disclaimer_input(
    config: Config,
    prompt: str,
    redraw: Callable[[], None] | None = None,
) -> str:
    """Read a line while reserving `o` as the global Appearance shortcut."""
    while True:
        response = input(prompt)
        if response.strip().casefold() != "o":
            return response
        ConsoleUI(config).appearance_options(return_to_cbreak=False)
        if redraw is not None:
            redraw()


def _choose_device(config: Config) -> None:
    """Ask in a terminal; remain deterministic for scripts and services."""
    if config.device_type is not None:
        return
    if sys.stdin.isatty() and not config.headless:
        rtl_names = RTLSDRReceiver.device_names()

        def draw_device_menu() -> None:
            print("Which SDR device are you using?  [o] Appearance")
            print("  1. HackRF One")
            print("  2. RTL-SDR" + (f" ({rtl_names[0]})" if rtl_names else ""))

        draw_device_menu()
        while True:
            choice = _post_disclaimer_input(
                config,
                "Select 1 or 2 [1]: ",
                draw_device_menu,
            ).strip().lower()
            if choice in ("", "1", "hackrf", "h"):
                config.device_type = "hackrf"
                return
            if choice in ("2", "rtl", "rtlsdr", "rtl-sdr", "r"):
                config.device_type = "rtlsdr"
                return
            print("Please enter 1 for HackRF or 2 for RTL-SDR.")
    else:
        # Headless invocations cannot answer a prompt. Preserve the original
        # application's HackRF default unless --device selects RTL-SDR.
        config.device_type = "hackrf"


def _choose_initial_frequency(config: Config) -> None:
    if not sys.stdin.isatty() or config.headless:
        return
    database = FrequencyDatabase()
    liveatc_database = LiveATCDatabase()

    def draw_frequency_browser() -> None:
        print(
            get_theme(config.menu_theme).draw_header(
                "AIRBAND SDR",
                f"ERSA {database.effective} • {len(database.channels)} AM channels",
                width=min(72, shutil.get_terminal_size((80, 24)).columns),
                colour=(
                    config.colour_enabled
                    and sys.stdout.isatty()
                    and "NO_COLOR" not in os.environ
                ),
                unicode=not config.ascii_only,
            )
        )
        print("\nAustralian channel database                         [o] Appearance")
        print(
            "Search by state, city/town, airport, ICAO/IATA, service, or frequency "
            "(examples: NSW, Sydney, YSSY, tower)."
        )

    draw_frequency_browser()
    selected = list(config.selected_frequencies_hz)
    selected_icaos: dict[int, str] = {}
    descriptions = {
        frequency: description
        for frequency, description in zip(
            config.selected_frequencies_hz,
            config.channel_descriptions,
            strict=False,
        )
    }
    first = True
    default_only = not config.channel_frequencies_hz
    while len(selected) < 20:
        if first and not config.channel_frequencies_hz:
            prompt = (
                f"Press Enter for {config.frequency_hz / 1e6:.3f} MHz, "
                "or type an airport/ICAO/service to search"
            )
        else:
            prompt = "Add simultaneous channel by airport/ICAO/service (blank when done)"
        query = _post_disclaimer_input(
            config,
            prompt + ": ",
            draw_frequency_browser,
        ).strip()
        replace_default = first and default_only and bool(query)
        first = False
        if not query:
            break
        matches = database.search(query)
        if not matches:
            print("No matching ERSA channel.")
            continue
        icao_codes = {channel.icao for channel in matches if channel.icao}
        liveatc_record = (
            liveatc_database.lookup(
                next(iter(icao_codes)),
                show_unverified=config.liveatc_show_unverified,
            )
            if len(icao_codes) == 1
            else None
        )

        def draw_matches() -> None:
            print("[o] Appearance")
            for index, channel in enumerate(matches[:40], 1):
                print(f"{index:2}. {channel.display}")
            if liveatc_record is not None:
                print(
                    describe_liveatc(
                        liveatc_record,
                        enabled=config.liveatc_enabled,
                    )
                )

        draw_matches()
        while True:
            liveatc_hint = (
                ", L for LiveATC"
                if (
                    config.liveatc_enabled
                    and liveatc_record is not None
                    and liveatc_record.openable
                )
                else ""
            )
            selection = _post_disclaimer_input(
                config,
                "Select one or more channel numbers, comma-separated [1], "
                f"or / to search again{liveatc_hint}: ",
                draw_matches,
            ).strip()
            if (
                selection.casefold() == "l"
                and config.liveatc_enabled
                and liveatc_record is not None
            ):
                open_liveatc_airport(
                    liveatc_record,
                    confirm=config.liveatc_confirm_before_open,
                )
                draw_matches()
                continue
            if selection == "/":
                candidate = []
                break
            try:
                numbers = ConsoleUI.parse_channel_numbers(selection, len(matches))
            except ValueError as exc:
                print(f"Invalid selection: {exc}")
                continue
            chosen_channels = [matches[number - 1] for number in numbers]
            chosen = [channel.frequency_hz for channel in chosen_channels]
            base = [] if replace_default else selected
            candidate = list(dict.fromkeys((*base, *chosen)))
            if len(candidate) > 20:
                print("The Receiver Planner accepts up to 20 selected channels.")
                continue
            for channel in chosen_channels:
                descriptions[channel.frequency_hz] = (
                    f"{channel.aerodrome} — {channel.service}"
                )
                selected_icaos[channel.frequency_hz] = channel.icao
            break
        if not candidate:
            continue
        selected = candidate
        print("Monitoring: " + ", ".join(f"{value / 1e6:.3f} MHz" for value in selected))
    config.channel_frequencies_hz = tuple(selected) if len(selected) > 1 else ()
    config.channel_descriptions = tuple(descriptions.get(value, "") for value in selected)
    config.frequency_hz = selected[0]
    selected_airports = {
        selected_icaos[frequency]
        for frequency in selected
        if frequency in selected_icaos and selected_icaos[frequency]
    }
    config.liveatc_icao = (
        next(iter(selected_airports))
        if len(selected_airports) == 1
        and all(frequency in selected_icaos for frequency in selected)
        else None
    )


def _hardware_capabilities(config: Config) -> HardwareCapabilities:
    try:
        count = (
            HackRFReceiver.device_count()
            if config.device_type == "hackrf"
            else len(RTLSDRReceiver.device_names())
        )
    except (HackRFError, RTLSDRError, OSError):
        count = 0
    return HardwareCapabilities.for_driver(config.device_type or "hackrf", count)


def _planned_channels(config: Config, database: FrequencyDatabase) -> tuple[PlannedChannel, ...]:
    channels: list[PlannedChannel] = []
    for index, frequency_hz in enumerate(config.selected_frequencies_hz):
        description = (
            config.channel_descriptions[index]
            if index < len(config.channel_descriptions)
            else ""
        )
        match = next(
            (channel for channel in database.channels if channel.frequency_hz == frequency_hz),
            None,
        )
        label = description or (
            f"{match.aerodrome} — {match.service}"
            if match
            else f"{frequency_hz / 1e6:.3f} MHz AM"
        )
        service = match.service if match else label.rsplit("—", 1)[-1].strip()
        channels.append(PlannedChannel(frequency_hz, label, service))
    return tuple(channels)


def _apply_window(config: Config, window: ReceiverWindow) -> None:
    frequencies = tuple(channel.frequency_hz for channel in window.channels)
    config.frequency_hz = frequencies[0]
    config.channel_frequencies_hz = frequencies if len(frequencies) > 1 else ()
    config.channel_descriptions = tuple(channel.label for channel in window.channels)


def _run_receiver_planner(config: Config) -> bool:
    database = FrequencyDatabase()
    while True:
        planner = ReceiverPlanner(_hardware_capabilities(config))
        result = planner.plan(_planned_channels(config, database))
        if result.required_receivers == 1:
            _apply_window(config, result.windows[0])
            return True

        def draw_plan() -> None:
            print(
                "\n"
                + ConsoleUI.receiver_plan_screen(
                    result,
                    use_unicode=not config.ascii_only,
                    menu_theme=config.menu_theme,
                    use_color=(
                        config.colour_enabled
                        and sys.stdout.isatty()
                        and "NO_COLOR" not in os.environ
                    ),
                )
            )
            print("[o] Appearance")

        draw_plan()
        # Prefer the fullest window containing operational airport services.
        priorities = ("tower", "ground", "atis", "approach", "departure")

        def score(window: ReceiverWindow) -> tuple[int, int]:
            important = sum(
                any(priority in channel.service.casefold() for priority in priorities)
                for channel in window.channels
            )
            return important, len(window.channels)

        recommended = max(result.windows, key=score)
        print(f"Recommended with one connected SDR: Receiver {recommended.number}")
        if not sys.stdin.isatty() or config.headless:
            print(
                f"Non-interactive mode: monitoring Receiver {recommended.number}; "
                f"{result.required_receivers - 1} planned window(s) remain unmonitored."
            )
            _apply_window(config, recommended)
            return True

        choice = _post_disclaimer_input(
            config,
            f"Monitor receiver [1-{result.required_receivers}] "
            f"[{recommended.number}], [P] choose different channels, or [C] cancel: ",
            draw_plan,
        ).strip().lower()
        if not choice:
            _apply_window(config, recommended)
            return True
        if choice == "c":
            return False
        if choice == "p":
            config.channel_frequencies_hz = ()
            config.channel_descriptions = ()
            config.frequency_hz = 118_300_000
            _choose_initial_frequency(config)
            continue
        try:
            selected = int(choice)
            window = result.windows[selected - 1]
        except (ValueError, IndexError):
            print("Choose a receiver number, P, or C.")
            continue
        _apply_window(config, window)
        return True


def _handle_external_cli(arguments: Sequence[str]) -> int | None:
    """Handle airport-level external-service commands without starting an SDR."""
    if len(arguments) == 2 and arguments[0].casefold() == "liveatc":
        icao = normalise_icao(arguments[1])
    elif (
        len(arguments) == 3
        and arguments[0].casefold() == "airport"
        and arguments[2].casefold() == "--liveatc"
    ):
        icao = normalise_icao(arguments[1])
    else:
        return None

    config, _ = config_from_args(())
    record = LiveATCDatabase().lookup(
        icao,
        show_unverified=config.liveatc_show_unverified,
    )
    print(describe_liveatc(record, enabled=config.liveatc_enabled))
    print(
        "LiveATC is a third-party airport-feed directory. It is separate from "
        "ERSA and does not guarantee coverage of any listed frequency."
    )
    if not config.liveatc_enabled or not record.openable:
        return 2
    return (
        0
        if open_liveatc_airport(
            record,
            confirm=config.liveatc_confirm_before_open,
        )
        else 1
    )


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = tuple(sys.argv[1:] if argv is None else argv)
        if arguments and arguments[0].casefold() == "waterfall":
            from .waterfall.cli import run_waterfall_cli

            return run_waterfall_cli(arguments[1:])
        external_result = _handle_external_cli(arguments)
        if external_result is not None:
            return external_result
        config, list_audio = config_from_args(arguments)
        if list_audio:
            print(AudioOutput.devices())
            return 0
        splash_database = FrequencyDatabase()
        BootAnimator(
            enabled=config.boot_animation_enabled and not config.headless,
            theme=config.boot_style,
            duration=config.boot_duration,
            use_unicode=not config.ascii_only,
            menu_theme=config.menu_theme,
            database_label=(
                f"ERSA {splash_database.effective} "
                f"{'·' if not config.ascii_only else '-'} "
                f"{len(splash_database.channels):,} AM CHANNELS"
            ),
        ).run_splash()
        if not _confirm_legal(config):
            print(
                "Legal notice not accepted. The receiver was not opened. "
                "Non-interactive runs require --accept-legal.",
                file=sys.stderr,
            )
            return 2
        _choose_device(config)
        _choose_initial_frequency(config)
        config.validate()
        if not _run_receiver_planner(config):
            print("Receiver plan cancelled.")
            return 0
        _configure_logging(config.log_level)
        application = AirbandApplication(config)
        result = application.run()
        if not application.waterfall_requested:
            return result

        from .waterfall.cli import run_waterfall_cli

        waterfall_arguments = [
            "--waterfall-start",
            "118M",
            "--waterfall-end",
            "137M",
            "--sample-rate",
            "20M",
            "--lna-gain",
            str(config.lna_gain_db),
            "--vga-gain",
            str(config.vga_gain_db),
            "--accept-legal",
        ]
        if config.serial:
            waterfall_arguments.extend(("--serial", config.serial))
        return run_waterfall_cli(waterfall_arguments)
    except (HackRFError, RTLSDRError, OSError, ValueError) as exc:
        LOG.exception("Receiver failed")
        print(f"Airband: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
