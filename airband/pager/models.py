"""Receive-only pager decode result models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class PocsagMessage:
    capcode: int
    function: int
    alpha: str
    numeric: str
    raw_message_hex: str
    codeword_count: int
    corrected_bits: int


@dataclass(slots=True, frozen=True)
class PocsagObservation:
    frequency_hz: float
    baud_rate: int
    inverted: bool
    sync_words: int
    corrected_bits: int
    messages: tuple[PocsagMessage, ...]
