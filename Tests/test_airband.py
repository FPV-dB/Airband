from __future__ import annotations

import tempfile
import time
import wave
from io import StringIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np

from airband.config import Config, config_from_args
from airband.app import (
    AirbandApplication,
    LEGAL_NOTICE,
    _confirm_legal,
    _handle_external_cli,
    _post_disclaimer_input,
)
from airband.dsp import Demodulator
from airband.frequencies import FrequencyDatabase
from airband.liveatc import (
    LiveATCAirport,
    LiveATCDatabase,
    liveatc_airport_url,
    open_liveatc_airport,
    validate_liveatc_url,
)
from airband.recorder import Recorder
from airband.planner import HardwareCapabilities, PlannedChannel, ReceiverPlanner
from airband.planner.bandwidth import BandwidthCalculator
from airband.squelch import Squelch, SquelchState
from airband.ui.boot_animation import BootAnimator, BootPhase, StartupStatus
from airband.ui import Command, ConsoleUI
import airband.ui.themes as theme_registry
import airband.ui.external_services as external_service_settings
from airband.ui.themes import available_themes


def test_am_demodulator_recovers_tone() -> None:
    config = Config()
    dsp = Demodulator(config)
    duration = 0.20
    t = np.arange(round(config.sample_rate * duration)) / config.sample_rate
    iq = ((1.0 + 0.55 * np.sin(2 * np.pi * 1_000 * t)) * np.exp(2j * np.pi * 2_000 * t))
    result = dsp.process(iq.astype(np.complex64) * 0.35)
    spectrum = np.abs(np.fft.rfft(result.audio))
    frequencies = np.fft.rfftfreq(result.audio.size, 1 / config.audio_rate)
    dominant = frequencies[np.argmax(spectrum[1:]) + 1]
    assert abs(dominant - 1_000) < 40
    assert np.max(np.abs(result.audio)) <= 0.981


def test_config_supports_both_receiver_types() -> None:
    Config(device_type="hackrf").validate()
    Config(device_type="rtlsdr").validate()


def test_legal_notice_requires_explicit_y(monkeypatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    config = Config()
    assert _confirm_legal(config, lambda _prompt: "Y")
    assert not _confirm_legal(config, lambda _prompt: "")
    assert not _confirm_legal(config, lambda _prompt: "yes")


def test_headless_legal_notice_requires_flag(monkeypatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert not _confirm_legal(Config(headless=True))
    assert _confirm_legal(Config(headless=True, legal_accepted=True))


def test_legal_banner_has_uniform_rounded_edges_and_ascii_fallback() -> None:
    banner = ConsoleUI.legal_banner("Short legal notice.", width=64)
    lines = banner.splitlines()
    assert lines[0].startswith("╭") and lines[0].endswith("╮")
    assert lines[-1].startswith("╰") and lines[-1].endswith("╯")
    assert len({len(line) for line in lines}) == 1
    assert "Press Y" in banner

    ascii_banner = ConsoleUI.legal_banner("Short legal notice.", width=64, use_unicode=False)
    assert ascii_banner.startswith("+") and ascii_banner.splitlines()[-1].startswith("+")


def test_legal_notice_forbids_operational_aviation_use() -> None:
    assert "MUST NOT be used for aviation operations in any form" in LEGAL_NOTICE
    assert "not certified aviation equipment" in LEGAL_NOTICE


def test_multichannel_config_and_cli() -> None:
    config, _ = config_from_args(
        [
            "--device",
            "hackrf",
            "--channel",
            "118.3M",
            "--channel",
            "118.7M",
            "--no-boot-animation",
            "--boot-style",
            "spectrum",
        ]
    )
    assert config.selected_frequencies_hz == (118_300_000, 118_700_000)
    assert config.capture_center_hz == 118_500_000
    assert not config.boot_animation_enabled
    assert config.boot_style == "spectrum"


def test_comma_separated_channel_selection() -> None:
    assert ConsoleUI.parse_channel_numbers("1, 6, 9", 11) == [1, 6, 9]
    assert ConsoleUI.parse_channel_numbers("1 2,3, 2", 3) == [1, 2, 3]
    assert ConsoleUI.parse_channel_numbers("", 5) == [1]
    try:
        ConsoleUI.parse_channel_numbers("1, nope", 5)
    except ValueError as exc:
        assert "separated by commas" in str(exc)
    else:
        raise AssertionError("invalid selection should fail")


def test_escape_stops_listening_without_breaking_arrow_keys() -> None:
    assert ConsoleUI.command_for_key("\x1b") is Command.STOP_LISTENING
    assert ConsoleUI.command_for_key("\x1b[A") is Command.FREQUENCY_UP
    assert ConsoleUI.command_for_key("\x1b[B") is Command.FREQUENCY_DOWN
    assert ConsoleUI.command_for_key("o") is Command.OPTIONS
    assert ConsoleUI.command_for_key("L") is Command.LIVEATC
    assert ConsoleUI.command_for_key("w") is Command.WATERFALL
    assert ConsoleUI.command_for_key("W") is Command.WATERFALL


def test_waterfall_shortcut_stops_receiver_for_clean_handoff() -> None:
    app = object.__new__(AirbandApplication)
    app.config = Config(device_type="hackrf")
    app.ui = SimpleNamespace(read_commands=lambda: [Command.WATERFALL])
    app.stop_event = Event()
    app.waterfall_requested = False

    app._handle_commands()

    assert app.waterfall_requested
    assert app.stop_event.is_set()


def test_all_menu_themes_share_rendering_interface() -> None:
    themes = available_themes()
    assert len(themes) == 8
    assert {theme.key for theme in themes} == {
        "instrument",
        "departure",
        "crt",
        "glass",
        "minimal",
        "bbs",
        "modern",
        "compact",
    }

    for theme in themes:
        preview = theme.preview(colour=False, unicode=False)
        assert "AIRBAND SDR" in preview
        assert "SEARCH >" in preview.upper()
        assert theme.draw_status(("Ready",), colour=False)


def test_appearance_settings_persist(monkeypatch, tmp_path) -> None:
    appearance_path = tmp_path / "appearance.toml"
    monkeypatch.setattr(theme_registry, "APPEARANCE_CONFIG", appearance_path)

    theme_registry.save_appearance(
        menu_theme="crt",
        animations=False,
        ascii_only=True,
        colour_enabled=False,
    )

    assert theme_registry.load_appearance() == {
        "menu_theme": "crt",
        "animations": False,
        "ascii_only": True,
        "colour_enabled": False,
    }

def test_squelch_options_update_threshold_and_hang(monkeypatch) -> None:
    config = Config()
    ui = ConsoleUI(config)
    ui.interactive = True
    responses = iter(("1", "1.25", "2", "1.2", "esc"))
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(responses))

    ui._squelch_options()

    assert config.squelch_multiplier == 1.25
    assert config.squelch_hang_seconds == 1.2


def test_squelch_options_apply_to_active_pipeline() -> None:
    app = object.__new__(AirbandApplication)
    app.config = Config(squelch_multiplier=1.4, squelch_hang_seconds=1.1)
    squelch = Squelch(3.0, hang_seconds=0.65, calibration_seconds=0.1)
    app.pipelines = [SimpleNamespace(squelch=squelch)]

    app._apply_squelch_config()

    assert squelch.multiplier == 1.4
    assert squelch.hang_seconds == 1.1


def test_options_shortcut_is_available_during_line_input(monkeypatch) -> None:
    responses = iter(("o", "YPED"))
    opened: list[bool] = []
    redrawn: list[bool] = []
    monkeypatch.setattr("builtins.input", lambda _prompt: next(responses))
    monkeypatch.setattr(
        ConsoleUI,
        "appearance_options",
        lambda self, **_kwargs: opened.append(True),
    )

    result = _post_disclaimer_input(
        Config(),
        "Search: ",
        lambda: redrawn.append(True),
    )

    assert result == "YPED"
    assert opened == [True]
    assert redrawn == [True]


def test_liveatc_is_airport_level_and_unverified_links_are_hidden() -> None:
    database = LiveATCDatabase()
    sydney = database.lookup("yssy")
    assert sydney.status == "confirmed"
    assert sydney.airport_url == "https://www.liveatc.net/search/?icao=YSSY"

    hidden = database.lookup("YPED")
    assert hidden.status == "unavailable"
    assert hidden.airport_url is None

    possible = database.lookup("YPED", show_unverified=True)
    assert possible.status == "possible"
    assert possible.airport_url == "https://www.liveatc.net/search/?icao=YPED"


def test_liveatc_url_validation_rejects_unsafe_or_mismatched_urls() -> None:
    assert liveatc_airport_url("yssy").endswith("icao=YSSY")
    assert validate_liveatc_url(
        "https://www.liveatc.net/search/?icao=YSSY",
        "YSSY",
    )
    for unsafe in (
        "http://www.liveatc.net/search/?icao=YSSY",
        "https://example.com/search/?icao=YSSY",
        "https://www.liveatc.net:444/search/?icao=YSSY",
        "https://www.liveatc.net/feed/?icao=YSSY",
        "https://www.liveatc.net/search/?icao=YPED",
    ):
        try:
            validate_liveatc_url(unsafe, "YSSY")
        except ValueError:
            pass
        else:
            raise AssertionError(f"unsafe LiveATC URL accepted: {unsafe}")


def test_liveatc_open_requires_confirmation_and_uses_new_tab() -> None:
    record = LiveATCAirport(
        "YSSY",
        "confirmed",
        "https://www.liveatc.net/search/?icao=YSSY",
        "2026-07-24T00:00:00Z",
        "YSSY",
        None,
    )
    opened: list[tuple[str, int]] = []
    assert not open_liveatc_airport(record, input_function=lambda _prompt: "n")
    assert open_liveatc_airport(
        record,
        input_function=lambda _prompt: "y",
        browser_open=lambda url, new: opened.append((url, new)) or True,
    )
    assert opened == [("https://www.liveatc.net/search/?icao=YSSY", 2)]


def test_liveatc_cli_forms_do_not_start_receiver(monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(
        external_service_settings,
        "load_external_services",
        lambda: {},
    )
    monkeypatch.setattr(
        "airband.app.open_liveatc_airport",
        lambda record, **_kwargs: opened.append(record.icao) or True,
    )
    assert _handle_external_cli(("liveatc", "YSSY")) == 0
    assert _handle_external_cli(("airport", "YSSY", "--liveatc")) == 0
    assert opened == ["YSSY", "YSSY"]


def test_external_service_settings_persist(monkeypatch, tmp_path) -> None:
    settings_path = tmp_path / "external_services.toml"
    monkeypatch.setattr(
        external_service_settings,
        "EXTERNAL_SERVICES_CONFIG",
        settings_path,
    )
    external_service_settings.save_external_services(False, True, False)
    assert external_service_settings.load_external_services() == {
        "liveatc_enabled": False,
        "liveatc_show_unverified": True,
        "liveatc_confirm_before_open": False,
    }


def test_wide_multichannel_selection_is_accepted_for_planning() -> None:
    config = Config(channel_frequencies_hz=(118_300_000, 128_600_000))
    config.validate()

    too_many = Config(
        channel_frequencies_hz=tuple(118_000_000 + index * 25_000 for index in range(21))
    )
    try:
        too_many.validate()
    except ValueError as exc:
        assert "maximum of 20" in str(exc)
    else:
        raise AssertionError("more than twenty planned channels should have been rejected")


def test_receiver_planner_minimises_windows_and_renders_ruler() -> None:
    hardware = HardwareCapabilities("hackrf", "HackRF One", 1_600_000, 1, 4)
    channels = tuple(
        PlannedChannel(frequency, label, service)
        for frequency, label, service in (
            (118_300_000, "Edinburgh Tower", "Tower"),
            (118_700_000, "Parafield Tower", "Tower"),
            (119_100_000, "Airport ATIS", "ATIS"),
            (121_500_000, "Emergency", "Emergency"),
            (123_800_000, "Approach", "Approach"),
            (124_900_000, "Departure", "Departure"),
        )
    )
    result = ReceiverPlanner(hardware).plan(channels)
    assert result.required_receivers == 3
    assert result.total_span_hz == 6_600_000
    assert not result.fits_available_hardware
    assert all(window.span_hz <= 1_600_000 for window in result.windows)
    assert sorted(
        (channel for window in result.windows for channel in window.channels),
        key=lambda channel: channel.frequency_hz,
    ) == sorted(channels, key=lambda channel: channel.frequency_hz)
    rendered = ConsoleUI.receiver_plan_screen(result)
    assert "RECEIVER PLANNER" in rendered
    assert "Windows required   3" in rendered
    assert "NEEDS ANOTHER SDR" in rendered


def test_bandwidth_overlap_and_suggested_groups() -> None:
    assert BandwidthCalculator.windows_overlap(100_000_000, 2_000_000, 101_000_000, 2_000_000)
    assert not BandwidthCalculator.windows_overlap(
        100_000_000, 1_000_000, 102_000_000, 1_000_000
    )
    channels = (
        PlannedChannel(118_300_000, "Tower", "Tower"),
        PlannedChannel(121_500_000, "Guard", "Emergency"),
    )
    suggestions = ReceiverPlanner.suggested_groups(channels)
    assert "Airport operations" in suggestions
    assert "Emergency / guard" in suggestions


def test_offset_demodulators_recover_two_channels() -> None:
    config = Config()
    duration = 0.12
    t = np.arange(round(config.sample_rate * duration)) / config.sample_rate
    lower = 0.25 * (1 + 0.45 * np.sin(2 * np.pi * 1_000 * t)) * np.exp(
        2j * np.pi * -100_000 * t
    )
    upper = 0.25 * (1 + 0.45 * np.sin(2 * np.pi * 2_000 * t)) * np.exp(
        2j * np.pi * 100_000 * t
    )
    iq = (lower + upper).astype(np.complex64)
    outputs = (
        Demodulator(config, -100_000).process(iq).audio,
        Demodulator(config, 100_000).process(iq).audio,
    )
    for audio, expected in zip(outputs, (1_000, 2_000), strict=True):
        spectrum = np.abs(np.fft.rfft(audio))
        frequencies = np.fft.rfftfreq(audio.size, 1 / config.audio_rate)
        dominant = frequencies[np.argmax(spectrum[1:]) + 1]
        assert abs(dominant - expected) < 60


def test_ersa_database_has_yped_vhf_and_uhf_without_previous_airport_leakage() -> None:
    matches = FrequencyDatabase().search("YPED", 99)
    frequencies = {channel.frequency_hz for channel in matches}
    assert 118_300_000 in frequencies
    assert 257_800_000 in frequencies
    assert 306_300_000 in frequencies
    assert 123_950_000 not in frequencies


def test_state_city_and_iata_search() -> None:
    database = FrequencyDatabase()
    assert all(channel.state == "SA" for channel in database.search("SA tower", 99))
    assert all(channel.state == "NSW" for channel in database.search("New South Wales ground", 99))
    assert any(channel.icao == "YPED" for channel in database.search("Adelaide Edinburgh", 99))
    assert any(channel.icao == "YPAD" for channel in database.search("ADL tower", 99))


def test_squelch_calibrates_hysteresis_and_hang() -> None:
    squelch = Squelch(3.0, hang_seconds=0.5, calibration_seconds=0.1)
    start = time.monotonic()
    squelch.update(-70.0, start)
    calibrated = squelch.update(-70.0, start + 0.11)
    assert calibrated.state is SquelchState.CLOSED
    opened = squelch.update(-60.0, start + 0.12)
    assert opened.opened and opened.state is SquelchState.OPEN
    hanging = squelch.update(-75.0, start + 0.30)
    assert hanging.state is SquelchState.HANG
    closed = squelch.update(-75.0, start + 0.70)
    assert closed.closed and closed.state is SquelchState.CLOSED


def test_recorder_deletes_short_and_keeps_long() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        recorder = Recorder(directory, 48_000, minimum_seconds=0.25, preroll_seconds=0)
        recorder.start(118_300_000)
        recorder.write(np.zeros(4_800, dtype=np.float32))
        assert recorder.finish() is None
        assert list(directory.glob("*.wav")) == []

        recorder.start(118_300_000)
        recorder.write(np.zeros(14_400, dtype=np.float32))
        path = recorder.finish()
        assert path and path.exists()
        with wave.open(str(path), "rb") as recording:
            assert recording.getframerate() == 48_000
            assert recording.getnchannels() == 1
            assert recording.getnframes() == 14_400


class _TTYBuffer(StringIO):
    def isatty(self) -> bool:
        return True


def _startup_status(**changes: object) -> StartupStatus:
    values: dict[str, object] = {
        "hackrf_found": True,
        "device_connected": True,
        "audio_available": True,
        "dsp_ready": True,
        "recorder_ready": True,
        "frequency_hz": 118_300_000,
        "sample_rate": 2_000_000,
        "audio_rate": 48_000,
    }
    values.update(changes)
    return StartupStatus(**values)  # type: ignore[arg-type]


def test_boot_animation_uses_real_status_and_restores_cursor() -> None:
    output = _TTYBuffer()
    animator = BootAnimator(duration=0, stream=output)
    animator.run(_startup_status())
    rendered = output.getvalue()
    assert animator.phase is BootPhase.READY
    assert "USB DEVICE" in rendered and "RECEIVER READY" in rendered
    assert rendered.endswith("\x1b[?25h")


def test_radar_splash_keeps_title_static_and_has_ascii_fallback() -> None:
    output = _TTYBuffer()
    animator = BootAnimator(duration=0.03, use_unicode=False, stream=output)
    started = time.monotonic()
    animator.run(_startup_status())
    elapsed = time.monotonic() - started
    rendered = output.getvalue()
    assert "AIRBAND" in rendered
    assert "Airport Frequency Monitor" in rendered
    assert elapsed < 0.15


def test_standalone_splash_restores_cursor_without_hardware_status(monkeypatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    output = _TTYBuffer()
    animator = BootAnimator(duration=0.01, stream=output)
    animator.run_splash()
    rendered = output.getvalue()
    assert "A I R B A N D" in rendered
    assert "RX ONLY" in rendered
    assert "✦" in rendered
    assert "ERSA 09 JUL 2026" in rendered
    assert "\x1b[?1049h" in rendered
    assert "\x1b[?25h" in rendered
    assert rendered.endswith("\x1b[?1049l")


def test_boot_animation_preserves_real_error() -> None:
    output = _TTYBuffer()
    animator = BootAnimator(duration=0, stream=output)
    animator.run(
        _startup_status(
            device_connected=False,
            errors={"USB DEVICE": "No HackRF connected"},
        )
    )
    assert animator.phase is BootPhase.FAILED
    assert "No HackRF connected" in output.getvalue()
    assert output.getvalue().endswith("\x1b[?25h")


def test_boot_animation_disables_when_redirected() -> None:
    output = StringIO()
    BootAnimator(duration=1, stream=output).run(_startup_status())
    assert output.getvalue() == ""
