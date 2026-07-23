"""Transmission-triggered WAV recording."""

from __future__ import annotations

import logging
import tempfile
import wave
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt

LOG = logging.getLogger(__name__)
FloatArray = npt.NDArray[np.float32]


class Recorder:
    def __init__(
        self,
        directory: Path,
        sample_rate: int,
        minimum_seconds: float,
        preroll_seconds: float,
        enabled: bool = True,
    ) -> None:
        self.directory = directory.expanduser().resolve()
        self.sample_rate = sample_rate
        self.minimum_frames = round(minimum_seconds * sample_rate)
        self.preroll_frames = round(preroll_seconds * sample_rate)
        self.enabled = enabled
        self._preroll: deque[np.ndarray] = deque()
        self._preroll_count = 0
        self._wave: wave.Wave_write | None = None
        self._path: Path | None = None
        self._frames = 0
        self.completed = 0
        self.discarded = 0
        self.total_seconds = 0.0

    @property
    def active(self) -> bool:
        return self._wave is not None

    @property
    def current_path(self) -> Path | None:
        return self._path

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        if not self.enabled:
            self.finish()
        return self.enabled

    def probe(self) -> None:
        """Verify that the recording directory is writable."""
        if not self.enabled:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".receiver_probe_", dir=self.directory):
            pass

    @staticmethod
    def _pcm(audio: FloatArray) -> bytes:
        safe = np.clip(audio, -0.999, 0.999)
        return (safe * 32767.0).astype("<i2").tobytes()

    def remember(self, audio: FloatArray) -> None:
        if audio.size == 0 or self.active:
            return
        copy = np.array(audio, dtype=np.float32, copy=True)
        self._preroll.append(copy)
        self._preroll_count += copy.size
        while self._preroll and self._preroll_count - self._preroll[0].size >= self.preroll_frames:
            removed = self._preroll.popleft()
            self._preroll_count -= removed.size

    def start(self, frequency_hz: int) -> Path | None:
        if not self.enabled or self.active:
            return self._path
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        self._path = self.directory / f"{stamp}_{frequency_hz / 1e6:.6f}MHz_AM.wav"
        self._wave = wave.open(str(self._path), "wb")
        self._wave.setnchannels(1)
        self._wave.setsampwidth(2)
        self._wave.setframerate(self.sample_rate)
        self._frames = 0
        for block in self._preroll:
            self.write(block)
        self._preroll.clear()
        self._preroll_count = 0
        LOG.info("Recording %s", self._path)
        return self._path

    def write(self, audio: FloatArray) -> None:
        if not self._wave or audio.size == 0:
            return
        self._wave.writeframesraw(self._pcm(audio))
        self._frames += audio.size

    def finish(self) -> Path | None:
        if not self._wave:
            return None
        path = self._path
        frames = self._frames
        self._wave.close()
        self._wave = None
        self._path = None
        self._frames = 0
        duration = frames / self.sample_rate
        if path and frames < self.minimum_frames:
            path.unlink(missing_ok=True)
            self.discarded += 1
            LOG.info("Discarded %.3f s recording", duration)
            return None
        if path:
            self.completed += 1
            self.total_seconds += duration
            LOG.info("Saved %.3f s recording to %s", duration, path)
        return path

    def close(self) -> None:
        self.finish()
