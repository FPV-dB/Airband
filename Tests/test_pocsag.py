from __future__ import annotations

import numpy as np

from airband.pager import (
    AU_NATIONWIDE_PAGING_CHANNELS_HZ,
    IDLE_WORD,
    SYNC_WORD,
    PocsagDecoder,
    PocsagSignalDecoder,
)
from airband.pager.pocsag import BCH_POLYNOMIAL, correct_codeword, valid_codeword
from airband.rfscan.cli import settings_from_args
from airband.rfscan.models import RFEvent, SignalDetection


def _remainder(value: int) -> int:
    remainder = value
    for bit in range(30, 9, -1):
        if remainder & (1 << bit):
            remainder ^= BCH_POLYNOMIAL << (bit - 10)
    return remainder & 0x3FF


def _codeword(data: int) -> int:
    shifted = data << 10
    code31 = shifted | _remainder(shifted)
    return (code31 << 1) | (code31.bit_count() & 1)


def _word_bits(word: int) -> list[int]:
    return [(word >> shift) & 1 for shift in range(31, -1, -1)]


def _alpha_information(text: str) -> list[int]:
    bits: list[int] = []
    for character in text:
        value = ord(character)
        bits.extend((value >> offset) & 1 for offset in range(7))
    words: list[int] = []
    while bits:
        group, bits = bits[:20], bits[20:]
        group.extend([0] * (20 - len(group)))
        value = 0
        for bit in group:
            value = (value << 1) | bit
        words.append(value)
    return words


def test_bch_accepts_and_repairs_two_bit_errors() -> None:
    word = _codeword((1 << 20) | 0x54321)
    assert valid_codeword(word)
    damaged = word ^ (1 << 5) ^ (1 << 19)
    assert correct_codeword(damaged) == (word, 2)


def test_pocsag_batch_decodes_capcode_and_message() -> None:
    capcode = 123_456
    frame = capcode & 0x7
    address_data = ((capcode >> 3) << 2) | 3
    words = [IDLE_WORD] * 16
    words[frame * 2] = _codeword(address_data)
    for offset, information in enumerate(_alpha_information("TEST")):
        words[frame * 2 + 1 + offset] = _codeword((1 << 20) | information)
    bits = _word_bits(SYNC_WORD)
    for word in words:
        bits.extend(_word_bits(word))
    decoded = PocsagDecoder().decode_bits(bits)
    assert decoded.sync_words == 1
    assert len(decoded.messages) == 1
    assert decoded.messages[0].capcode == capcode
    assert decoded.messages[0].function == 3
    assert decoded.messages[0].alpha == "TEST"
    assert decoded.messages[0].raw_message_hex


def test_iq_frontend_detects_synthetic_1200_baud_pocsag() -> None:
    capcode = 12_347
    frame = capcode & 0x7
    words = [IDLE_WORD] * 16
    words[frame * 2] = _codeword(((capcode >> 3) << 2) | 3)
    information = _alpha_information("OK")[0]
    words[frame * 2 + 1] = _codeword((1 << 20) | information)
    bits = _word_bits(SYNC_WORD)
    for word in words:
        bits.extend(_word_bits(word))

    baud_rate = 1_200
    sample_rate = 96_000
    samples_per_bit = sample_rate // baud_rate
    symbols = np.repeat(np.array(bits, dtype=np.float64) * 2 - 1, samples_per_bit)
    phase = np.cumsum(symbols * (2 * np.pi * 4_500 / sample_rate))
    iq = np.exp(1j * phase).astype(np.complex64)
    detection = SignalDetection(
        148_632_500,
        148_642_500,
        148_637_500,
        -25,
        -35,
        -80,
        0.0,
    )
    event = RFEvent(
        event_id=1,
        started_at=0.0,
        last_seen_at=len(iq) / sample_rate,
        capture_centre_hz=148_637_500,
        sample_rate=sample_rate,
        detections=[detection],
        iq_blocks=[iq],
    )
    observation = PocsagSignalDecoder((1_200,)).analyse(event)
    assert observation is not None
    assert observation.baud_rate == 1_200
    assert observation.messages[0].capcode == capcode
    assert observation.messages[0].alpha == "OK"


def test_australian_paging_presets_and_cli() -> None:
    assert AU_NATIONWIDE_PAGING_CHANNELS_HZ == (
        148_087_500,
        148_562_500,
        148_637_500,
    )
    settings, _ = settings_from_args(
        (
            "--demo",
            "--pager-decode",
            "--pager-baud",
            "1200",
            "--pager-preset",
            "au-national",
        )
    )
    assert settings.pager_decode_enabled
    assert settings.pager_baud_rate == 1200
    assert settings.start_hz == 148_000_000
    assert settings.end_hz == 148_700_000
