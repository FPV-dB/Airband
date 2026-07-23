"""POCSAG sync, BCH correction, address, and message decoding."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import PocsagMessage

SYNC_WORD = 0x7CD215D8
IDLE_WORD = 0x7A89C197
BCH_POLYNOMIAL = 0x769
NUMERIC_ALPHABET = "0123456789*U -)("


def _bits_to_word(bits: list[int] | tuple[int, ...]) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | int(bool(bit))
    return value


def _bch_remainder(value: int) -> int:
    remainder = value
    for bit in range(30, 9, -1):
        if remainder & (1 << bit):
            remainder ^= BCH_POLYNOMIAL << (bit - 10)
    return remainder & 0x3FF


def valid_codeword(word: int) -> bool:
    return word.bit_count() % 2 == 0 and _bch_remainder(word >> 1) == 0


def correct_codeword(word: int) -> tuple[int, int] | None:
    if valid_codeword(word):
        return word, 0
    for first in range(32):
        candidate = word ^ (1 << first)
        if valid_codeword(candidate):
            return candidate, 1
    for first in range(32):
        for second in range(first + 1, 32):
            candidate = word ^ (1 << first) ^ (1 << second)
            if valid_codeword(candidate):
                return candidate, 2
    return None


def _payload_bits(words: list[int]) -> list[int]:
    bits: list[int] = []
    for word in words:
        information = (word >> 11) & 0xFFFFF
        bits.extend((information >> shift) & 1 for shift in range(19, -1, -1))
    return bits


def _decode_alpha(words: list[int]) -> str:
    bits = _payload_bits(words)
    characters: list[str] = []
    for start in range(0, len(bits) - 6, 7):
        value = sum(bits[start + offset] << offset for offset in range(7))
        if value == 0:
            continue
        characters.append(chr(value) if 32 <= value <= 126 else "�")
    return "".join(characters).rstrip()


def _decode_numeric(words: list[int]) -> str:
    bits = _payload_bits(words)
    characters: list[str] = []
    for start in range(0, len(bits) - 3, 4):
        value = sum(bits[start + offset] << offset for offset in range(4))
        characters.append(NUMERIC_ALPHABET[value])
    return "".join(characters).rstrip()


@dataclass(slots=True)
class _PendingMessage:
    capcode: int
    function: int
    words: list[int] = field(default_factory=list)
    corrected_bits: int = 0

    def finish(self) -> PocsagMessage:
        return PocsagMessage(
            capcode=self.capcode,
            function=self.function,
            alpha=_decode_alpha(self.words),
            numeric=_decode_numeric(self.words),
            raw_message_hex="".join(
                f"{(word >> 11) & 0xFFFFF:05x}" for word in self.words
            ),
            codeword_count=len(self.words),
            corrected_bits=self.corrected_bits,
        )


@dataclass(slots=True, frozen=True)
class PocsagBitDecode:
    messages: tuple[PocsagMessage, ...]
    sync_words: int
    corrected_bits: int


class PocsagDecoder:
    @staticmethod
    def _sync_distance(bits: list[int], start: int) -> int:
        return (_bits_to_word(bits[start : start + 32]) ^ SYNC_WORD).bit_count()

    def decode_bits(self, input_bits: list[int] | tuple[int, ...]) -> PocsagBitDecode:
        bits = [int(bool(bit)) for bit in input_bits]
        sync_positions = [
            index
            for index in range(max(0, len(bits) - 31))
            if self._sync_distance(bits, index) <= 2
        ]
        if not sync_positions:
            return PocsagBitDecode((), 0, 0)

        messages: list[PocsagMessage] = []
        pending: _PendingMessage | None = None
        corrected_total = 0
        sync_count = 0
        cursor = sync_positions[0]
        while cursor + 32 <= len(bits):
            if self._sync_distance(bits, cursor) > 2:
                break
            sync_count += 1
            cursor += 32
            for codeword_index in range(16):
                if cursor + 32 > len(bits):
                    break
                raw = _bits_to_word(bits[cursor : cursor + 32])
                cursor += 32
                corrected = correct_codeword(raw)
                if corrected is None:
                    if pending is not None:
                        messages.append(pending.finish())
                        pending = None
                    continue
                word, error_count = corrected
                corrected_total += error_count
                if word == IDLE_WORD:
                    if pending is not None:
                        messages.append(pending.finish())
                        pending = None
                    continue
                if word & 0x80000000:
                    if pending is not None:
                        pending.words.append(word)
                        pending.corrected_bits += error_count
                    continue
                if pending is not None:
                    messages.append(pending.finish())
                frame = codeword_index // 2
                address = (word >> 13) & 0x3FFFF
                pending = _PendingMessage(
                    capcode=(address << 3) | frame,
                    function=(word >> 11) & 0x3,
                    corrected_bits=error_count,
                )
            if cursor + 32 > len(bits) or self._sync_distance(bits, cursor) > 2:
                break
        if pending is not None:
            messages.append(pending.finish())
        return PocsagBitDecode(tuple(messages), sync_count, corrected_total)
