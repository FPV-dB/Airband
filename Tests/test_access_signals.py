from __future__ import annotations

import numpy as np

from airband.access_signals import (
    MarantecStatic49Profile,
    OOKPulseExtractor,
    Pulse,
    SecurityPlusV1Profile,
)
from airband.rfscan.cli import _event_matches, settings_from_args


def _security_packet(kind: int, trits: tuple[int, ...], unit: float = 500) -> list[Pulse]:
    pulses = [Pulse(False, 60_000), Pulse(True, unit if kind == 1 else 3 * unit)]
    timings = ((3, 1), (2, 2), (1, 3))
    for trit in trits:
        low, high = timings[trit]
        pulses.extend((Pulse(False, low * unit), Pulse(True, high * unit)))
    return pulses


def test_ook_levels_are_converted_to_pulses_and_glitches_are_removed() -> None:
    levels = np.array(
        [False] * 10 + [True] * 2 + [False] * 10 + [True] * 20,
        dtype=np.bool_,
    )
    pulses = OOKPulseExtractor.from_levels(levels, 1_000_000, minimum_pulse_us=5)
    assert pulses == (Pulse(False, 22), Pulse(True, 20))


def test_security_plus_two_packet_repeat_is_decoded_unredacted() -> None:
    first = tuple(index % 3 for index in range(20))
    second = tuple((index + 1) % 3 for index in range(20))
    capture = _security_packet(1, first) + _security_packet(2, second)
    pulses = tuple(capture + capture)
    observation = SecurityPlusV1Profile().analyse(pulses, 315_000_000)
    assert observation is not None
    assert observation.protocol == "secplus_v1"
    assert observation.frames_observed == 2
    assert observation.frames_agreeing == 2
    assert observation.frame_format == "packed_base3_trits"
    assert observation.symbol_count == 40
    assert observation.frame_hex
    assert "redact" not in repr(observation).casefold()


def _marantec_code(profile: MarantecStatic49Profile) -> int:
    code = 0x123456789AB << 8
    return code | profile._crc8(code)


def _pwm_frame(code: int, unit: float = 1_000) -> list[Pulse]:
    pulses: list[Pulse] = []
    for shift in range(48, -1, -1):
        bit = (code >> shift) & 1
        pulses.extend(
            (
                Pulse(True, (3 if bit else 1) * unit),
                Pulse(False, (1 if bit else 3) * unit),
            )
        )
    return pulses


def test_marantec_static_49_crc_and_repeat_are_decoded_unredacted() -> None:
    profile = MarantecStatic49Profile()
    code = _marantec_code(profile)
    capture = _pwm_frame(code)
    pulses = tuple(capture + [Pulse(False, 16_000)] + capture)
    observation = profile.analyse(pulses, 868_300_000)
    assert observation is not None
    assert observation.integrity == "crc8_valid"
    assert observation.frames_agreeing == 2
    assert observation.frame_hex == code.to_bytes(7, "big").hex()
    assert observation.attributes["framing"] == "pwm_legacy"


def test_access_signal_cli_enables_profile_and_filter() -> None:
    settings, _ = settings_from_args(
        ("--demo", "--access-profile", "secplus_v1", "--event", "access")
    )
    assert settings.access_signals_enabled
    assert settings.access_profile == "secplus_v1"
    assert _event_matches("security_plus_v1_candidate", settings.event_filters)
