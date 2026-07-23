"""Low-latency PortAudio output."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import sounddevice as sd


class AudioOutput:
    def __init__(
        self,
        sample_rate: int,
        device: int | str | None = None,
        blocksize: int = 2_400,
        disabled: bool = False,
    ) -> None:
        self.sample_rate = sample_rate
        self.device = device
        self.blocksize = blocksize
        self.disabled = disabled
        self._stream: sd.OutputStream | None = None
        self.underflows = 0

    @staticmethod
    def devices() -> str:
        return str(sd.query_devices())

    def start(self) -> None:
        if self.disabled or self._stream:
            return
        self._stream = sd.OutputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            device=self.device,
            blocksize=self.blocksize,
            latency="low",
        )
        self._stream.start()

    def probe(self) -> None:
        """Validate the selected output without starting an audio stream."""
        if self.disabled:
            return
        sd.check_output_settings(
            device=self.device,
            channels=1,
            dtype="float32",
            samplerate=self.sample_rate,
        )

    def write(self, audio: npt.NDArray[np.float32], audible: bool) -> None:
        if self.disabled or not self._stream or audio.size == 0:
            return
        block = audio if audible else np.zeros_like(audio)
        underflowed = self._stream.write(block.reshape(-1, 1))
        if underflowed:
            self.underflows += 1

    def close(self) -> None:
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def __enter__(self) -> "AudioOutput":
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
