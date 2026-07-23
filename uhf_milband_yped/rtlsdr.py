"""Minimal, receive-only ctypes interface to librtlsdr."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import queue
import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import numpy.typing as npt

from .config import Config

LOG = logging.getLogger(__name__)


class RTLSDRError(RuntimeError):
    """A librtlsdr operation failed."""


_ReadCallback = ctypes.CFUNCTYPE(
    None,
    ctypes.POINTER(ctypes.c_ubyte),
    ctypes.c_uint32,
    ctypes.c_void_p,
)


def _library_path() -> str:
    found = ctypes.util.find_library("rtlsdr")
    candidates = (
        found,
        "/opt/homebrew/lib/librtlsdr.dylib",
        "/usr/local/lib/librtlsdr.dylib",
    )
    for candidate in candidates:
        if candidate and (not candidate.startswith("/") or Path(candidate).exists()):
            return candidate
    raise RTLSDRError("librtlsdr was not found; install it with: brew install librtlsdr")


class _LibRTLSDR:
    """Typed RX-only librtlsdr surface."""

    def __init__(self) -> None:
        self.lib = ctypes.CDLL(_library_path())
        self.lib.rtlsdr_get_device_count.argtypes = []
        self.lib.rtlsdr_get_device_count.restype = ctypes.c_uint32
        self.lib.rtlsdr_get_device_name.argtypes = [ctypes.c_uint32]
        self.lib.rtlsdr_get_device_name.restype = ctypes.c_char_p
        self.lib.rtlsdr_open.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32]
        self.lib.rtlsdr_open.restype = ctypes.c_int
        self.lib.rtlsdr_close.argtypes = [ctypes.c_void_p]
        self.lib.rtlsdr_close.restype = ctypes.c_int
        self.lib.rtlsdr_set_center_freq.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.lib.rtlsdr_set_center_freq.restype = ctypes.c_int
        self.lib.rtlsdr_set_sample_rate.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.lib.rtlsdr_set_sample_rate.restype = ctypes.c_int
        self.lib.rtlsdr_set_tuner_gain_mode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.lib.rtlsdr_set_tuner_gain_mode.restype = ctypes.c_int
        self.lib.rtlsdr_set_tuner_gain.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.lib.rtlsdr_set_tuner_gain.restype = ctypes.c_int
        self.lib.rtlsdr_reset_buffer.argtypes = [ctypes.c_void_p]
        self.lib.rtlsdr_reset_buffer.restype = ctypes.c_int
        self.lib.rtlsdr_read_async.argtypes = [
            ctypes.c_void_p,
            _ReadCallback,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
        ]
        self.lib.rtlsdr_read_async.restype = ctypes.c_int
        self.lib.rtlsdr_cancel_async.argtypes = [ctypes.c_void_p]
        self.lib.rtlsdr_cancel_async.restype = ctypes.c_int
        self.lib.rtlsdr_set_bias_tee.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.lib.rtlsdr_set_bias_tee.restype = ctypes.c_int

    @staticmethod
    def check(result: int, operation: str) -> None:
        if result < 0:
            raise RTLSDRError(f"{operation} failed (librtlsdr error {result})")


class RTLSDRReceiver:
    """Continuously yields complex samples from an RTL-SDR."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._api = _LibRTLSDR()
        self._device = ctypes.c_void_p()
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=config.queue_blocks)
        self._callback = _ReadCallback(self._on_samples)
        self._thread: threading.Thread | None = None
        self._streaming = False
        self._read_result = 0
        self._dropped_blocks = 0
        self._lock = threading.RLock()

    @classmethod
    def device_names(cls) -> list[str]:
        try:
            api = _LibRTLSDR()
            return [
                (api.lib.rtlsdr_get_device_name(index) or b"RTL-SDR").decode(errors="replace")
                for index in range(api.lib.rtlsdr_get_device_count())
            ]
        except (OSError, RTLSDRError):
            return []

    @property
    def dropped_blocks(self) -> int:
        return self._dropped_blocks

    @property
    def connected(self) -> bool:
        return bool(self._device.value)

    def _on_samples(
        self,
        buffer: ctypes.POINTER(ctypes.c_ubyte),
        length: int,
        _context: ctypes.c_void_p,
    ) -> None:
        try:
            block = ctypes.string_at(buffer, length)
            try:
                self._queue.put_nowait(block)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                self._dropped_blocks += 1
                try:
                    self._queue.put_nowait(block)
                except queue.Full:
                    self._dropped_blocks += 1
        except BaseException:
            # Never unwind a Python exception through the C callback.
            self._dropped_blocks += 1

    def open(self) -> None:
        with self._lock:
            if self.connected:
                return
            count = self._api.lib.rtlsdr_get_device_count()
            if count == 0:
                raise RTLSDRError("no RTL-SDR devices found")
            if self.config.device_index >= count:
                raise RTLSDRError(
                    f"RTL-SDR index {self.config.device_index} not found ({count} device(s) connected)"
                )
            self._api.check(
                self._api.lib.rtlsdr_open(ctypes.byref(self._device), self.config.device_index),
                "opening RTL-SDR",
            )
            try:
                self._configure()
            except BaseException:
                self.close()
                raise

    def _configure(self) -> None:
        api = self._api
        device = self._device
        api.check(api.lib.rtlsdr_set_sample_rate(device, self.config.sample_rate), "setting sample rate")
        api.check(api.lib.rtlsdr_set_center_freq(device, self.config.capture_center_hz), "setting frequency")
        if self.config.rtl_gain_tenths_db is None:
            api.check(api.lib.rtlsdr_set_tuner_gain_mode(device, 0), "enabling automatic tuner gain")
        else:
            api.check(api.lib.rtlsdr_set_tuner_gain_mode(device, 1), "enabling manual tuner gain")
            api.check(
                api.lib.rtlsdr_set_tuner_gain(device, self.config.rtl_gain_tenths_db),
                "setting tuner gain",
            )
        # Explicitly disable the bias tee. Some generic dongles do not implement
        # this call and return an error, which is safe to ignore.
        api.lib.rtlsdr_set_bias_tee(device, 0)
        api.check(api.lib.rtlsdr_reset_buffer(device), "resetting RTL-SDR buffer")

    def _read_loop(self) -> None:
        self._read_result = self._api.lib.rtlsdr_read_async(
            self._device,
            self._callback,
            None,
            0,
            262_144,
        )

    def start(self) -> None:
        with self._lock:
            if not self.connected:
                self.open()
            if self._streaming:
                return
            self._streaming = True
            self._thread = threading.Thread(target=self._read_loop, name="rtlsdr-rx", daemon=True)
            self._thread.start()
            LOG.info("RTL-SDR RX started at %.6f MHz", self.config.capture_center_hz / 1e6)

    def set_frequency(self, frequency_hz: int) -> None:
        if not 24_000_000 <= frequency_hz <= 1_766_000_000:
            raise ValueError("typical RTL-SDR tuning range is 24 MHz to 1.766 GHz")
        with self._lock:
            self._api.check(
                self._api.lib.rtlsdr_set_center_freq(self._device, frequency_hz),
                "retuning RTL-SDR",
            )
            self.config.frequency_hz = frequency_hz
            self.config.channel_frequencies_hz = ()
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break

    def samples(self, timeout: float = 0.5) -> Iterator[npt.NDArray[np.complex64]]:
        while self._streaming:
            try:
                raw_bytes = self._queue.get(timeout=timeout)
            except queue.Empty:
                if self._thread and not self._thread.is_alive():
                    raise RTLSDRError(f"RTL-SDR stream stopped (error {self._read_result})")
                continue
            raw = np.frombuffer(raw_bytes, dtype=np.uint8)
            if raw.size % 2:
                raw = raw[:-1]
            iq = np.empty(raw.size // 2, dtype=np.complex64)
            iq.real = raw[0::2].astype(np.float32) - 127.5
            iq.imag = raw[1::2].astype(np.float32) - 127.5
            iq *= np.float32(1.0 / 128.0)
            yield iq

    def stop(self) -> None:
        with self._lock:
            if not self._streaming:
                return
            self._streaming = False
            if self.connected:
                self._api.lib.rtlsdr_cancel_async(self._device)
            if self._thread and self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None

    def close(self) -> None:
        with self._lock:
            self.stop()
            if self.connected:
                result = self._api.lib.rtlsdr_close(self._device)
                self._device = ctypes.c_void_p()
                if result < 0:
                    LOG.warning("Could not close RTL-SDR cleanly: %s", result)

    def __enter__(self) -> "RTLSDRReceiver":
        self.open()
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
