"""Structured event metadata, IQ, spectrum, waterfall, and audio archives."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import wave
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import numpy as np

from .channels import KnownChannel
from .features import FeatureExtractor
from .models import EventPhase, RFEvent, SignalClassification, SignalFeatures


class EventArchive:
    def __init__(
        self,
        root: Path,
        *,
        record_iq: bool = False,
        audio_format: str = "none",
        ffmpeg_path: str | None = None,
    ) -> None:
        if audio_format not in ("none", "wav", "mp3"):
            raise ValueError("audio format must be none, wav, or mp3")
        self.root = root.expanduser()
        self.record_iq = record_iq
        self.audio_format = audio_format
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")
        if audio_format == "mp3" and not self.ffmpeg_path:
            raise RuntimeError("MP3 recording requires FFmpeg on PATH")
        self.extractor = FeatureExtractor()

    @staticmethod
    def _write_wav(path: Path, audio: np.ndarray, sample_rate: int) -> None:
        samples = np.clip(audio, -1.0, 1.0)
        pcm = (samples * 32767.0).astype("<i2")
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(sample_rate)
            output.writeframes(pcm.tobytes())

    @staticmethod
    def _write_iq(path: Path, event: RFEvent) -> None:
        if not event.iq_blocks:
            return
        iq = np.concatenate(event.iq_blocks)
        interleaved = np.empty(iq.size * 2, dtype=np.int8)
        interleaved[0::2] = np.clip(np.real(iq) * 128.0, -128, 127).astype(np.int8)
        interleaved[1::2] = np.clip(np.imag(iq) * 128.0, -128, 127).astype(np.int8)
        path.write_bytes(interleaved.tobytes())

    @staticmethod
    def _write_spectrum(path: Path, event: RFEvent) -> None:
        if not event.spectrum_snapshots or event.spectrum_frequencies_hz is None:
            return
        mean = np.mean(np.vstack(event.spectrum_snapshots), axis=0)
        peak = np.max(np.vstack(event.spectrum_snapshots), axis=0)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("frequency_hz", "mean_dbfs", "peak_dbfs"))
            writer.writerows(zip(event.spectrum_frequencies_hz, mean, peak, strict=True))

    @staticmethod
    def _write_waterfall(path: Path, event: RFEvent, columns: int = 96) -> None:
        if not event.spectrum_snapshots:
            return
        levels = " .:-=+*#%@"
        values = np.vstack(event.spectrum_snapshots)
        lower, upper = np.percentile(values, (35, 99))
        rows: list[str] = []
        for snapshot in values:
            reduced = np.array(
                [np.max(group) for group in np.array_split(snapshot, columns)]
            )
            scaled = np.clip((reduced - lower) / max(1.0, upper - lower), 0.0, 1.0)
            rows.append(
                "".join(levels[round(value * (len(levels) - 1))] for value in scaled)
            )
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def _write_audio(
        self,
        directory: Path,
        event: RFEvent,
        classification: SignalClassification,
    ) -> str | None:
        if self.audio_format == "none" or classification.label in (
            "security_plus_v1_candidate",
            "marantec_static49_candidate",
        ):
            return None
        mode = (
            "fm"
            if any(token in classification.label for token in ("fm", "fsk", "pocsag"))
            else "am"
        )
        audio, rate = self.extractor.demodulate_audio(event, mode)
        if audio.size == 0:
            return None
        if self.audio_format == "wav":
            output = directory / "audio.wav"
            self._write_wav(output, audio, rate)
            return output.name
        temporary = directory / "audio-source.wav"
        output = directory / "audio.mp3"
        self._write_wav(temporary, audio, rate)
        try:
            subprocess.run(
                [
                    str(self.ffmpeg_path),
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(temporary),
                    "-codec:a",
                    "libmp3lame",
                    "-q:a",
                    "4",
                    str(output),
                ],
                check=True,
            )
        finally:
            temporary.unlink(missing_ok=True)
        return output.name

    def save(
        self,
        event: RFEvent,
        features: SignalFeatures,
        classification: SignalClassification,
        channel: KnownChannel | None = None,
    ) -> Path:
        now = datetime.now().astimezone()
        safe_label = "".join(
            character if character.isalnum() or character in "-_" else "_"
            for character in classification.label
        )
        directory = (
            self.root
            / now.strftime("%Y-%m-%d")
            / f"{now:%H%M%S}_{round(features.centre_frequency_hz)}_{safe_label}_{event.event_id:04d}"
        )
        directory.mkdir(parents=True, exist_ok=False)
        if self.record_iq:
            self._write_iq(directory / "iq.cu8", event)
        self._write_spectrum(directory / "spectrum.csv", event)
        self._write_waterfall(directory / "waterfall.txt", event)
        audio_file = self._write_audio(directory, event, classification)
        metadata = {
            "schema_version": 1,
            "created_at": now.isoformat(),
            "receive_only": True,
            "event_id": event.event_id,
            "phase": EventPhase.LOGGED.value,
            "capture": {
                "centre_frequency_hz": event.capture_centre_hz,
                "sample_rate": event.sample_rate,
                "iq_format": "signed interleaved 8-bit I/Q" if self.record_iq else None,
                "truncated": event.capture_truncated,
            },
            "features": asdict(features),
            "classification": asdict(classification),
            "known_channel": asdict(channel) if channel else None,
            "files": {
                "iq": "iq.cu8" if self.record_iq and event.iq_blocks else None,
                "audio": audio_file,
                "spectrum": "spectrum.csv" if event.spectrum_snapshots else None,
                "waterfall": "waterfall.txt" if event.spectrum_snapshots else None,
            },
            "privacy": (
                "Local receive-only archive. Decoded frame data may be present in "
                "classification attributes; nothing is published or forwarded."
            ),
        }
        (directory / "event.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        event.phase = EventPhase.LOGGED
        return directory
