"""Minimal, receive-only ctypes interface to libhackrf."""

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


class HackRFError(RuntimeError):
    """A libhackrf operation failed."""


class _HackRFTransfer(ctypes.Structure):
    _fields_ = [
        ("device", ctypes.c_void_p),
        ("buffer", ctypes.POINTER(ctypes.c_uint8)),
        ("buffer_length", ctypes.c_int),
        ("valid_length", ctypes.c_int),
        ("rx_ctx", ctypes.c_void_p),
        ("tx_ctx", ctypes.c_void_p),
    ]


class _HackRFDeviceList(ctypes.Structure):
    _fields_ = [
        ("serial_numbers", ctypes.POINTER(ctypes.c_char_p)),
        ("usb_board_ids", ctypes.POINTER(ctypes.c_int)),
        ("usb_device_index", ctypes.POINTER(ctypes.c_int)),
        ("devicecount", ctypes.c_int),
        ("usb_devices", ctypes.POINTER(ctypes.c_void_p)),
        ("usb_devicecount", ctypes.c_int),
    ]


_RxCallback = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(_HackRFTransfer))


def _library_path() -> str:
    found = ctypes.util.find_library("hackrf")
    candidates = (
        found,
        "/opt/homebrew/lib/libhackrf.dylib",
        "/usr/local/lib/libhackrf.dylib",
    )
    for candidate in candidates:
        if candidate and (not candidate.startswith("/") or Path(candidate).exists()):
            return candidate
    raise HackRFError("libhackrf was not found; install it with: brew install hackrf")


class _LibHackRF:
    """Typed subset of libhackrf. Deliberately contains no TX functions."""

    def __init__(self) -> None:
        self.lib = ctypes.CDLL(_library_path())
        self.lib.hackrf_init.argtypes = []
        self.lib.hackrf_init.restype = ctypes.c_int
        self.lib.hackrf_exit.argtypes = []
        self.lib.hackrf_exit.restype = ctypes.c_int
        self.lib.hackrf_open_by_serial.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
        self.lib.hackrf_open_by_serial.restype = ctypes.c_int
        self.lib.hackrf_device_list.argtypes = []
        self.lib.hackrf_device_list.restype = ctypes.POINTER(_HackRFDeviceList)
        self.lib.hackrf_device_list_free.argtypes = [ctypes.POINTER(_HackRFDeviceList)]
        self.lib.hackrf_device_list_free.restype = None
        self.lib.hackrf_close.argtypes = [ctypes.c_void_p]
        self.lib.hackrf_close.restype = ctypes.c_int
        self.lib.hackrf_start_rx.argtypes = [ctypes.c_void_p, _RxCallback, ctypes.c_void_p]
        self.lib.hackrf_start_rx.restype = ctypes.c_int
        self.lib.hackrf_stop_rx.argtypes = [ctypes.c_void_p]
        self.lib.hackrf_stop_rx.restype = ctypes.c_int
        self.lib.hackrf_is_streaming.argtypes = [ctypes.c_void_p]
        self.lib.hackrf_is_streaming.restype = ctypes.c_int
        self.lib.hackrf_set_freq.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        self.lib.hackrf_set_freq.restype = ctypes.c_int
        self.lib.hackrf_set_sample_rate.argtypes = [ctypes.c_void_p, ctypes.c_double]
        self.lib.hackrf_set_sample_rate.restype = ctypes.c_int
        self.lib.hackrf_set_baseband_filter_bandwidth.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.lib.hackrf_set_baseband_filter_bandwidth.restype = ctypes.c_int
        self.lib.hackrf_compute_baseband_filter_bw_round_down_lt.argtypes = [ctypes.c_uint32]
        self.lib.hackrf_compute_baseband_filter_bw_round_down_lt.restype = ctypes.c_uint32
        self.lib.hackrf_set_lna_gain.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.lib.hackrf_set_lna_gain.restype = ctypes.c_int
        self.lib.hackrf_set_vga_gain.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.lib.hackrf_set_vga_gain.restype = ctypes.c_int
        self.lib.hackrf_set_amp_enable.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        self.lib.hackrf_set_amp_enable.restype = ctypes.c_int
        self.lib.hackrf_set_antenna_enable.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        self.lib.hackrf_set_antenna_enable.restype = ctypes.c_int
        self.lib.hackrf_error_name.argtypes = [ctypes.c_int]
        self.lib.hackrf_error_name.restype = ctypes.c_char_p

    def check(self, result: int, operation: str) -> None:
        if result == 0:
            return
        name = self.lib.hackrf_error_name(result)
        detail = name.decode(errors="replace") if name else f"error {result}"
        raise HackRFError(f"{operation} failed: {detail}")


class HackRFReceiver:
    """Owns one HackRF and continuously yields complex RX sample blocks."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._api = _LibHackRF()
        self._device = ctypes.c_void_p()
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=config.queue_blocks)
        self._streaming = False
        self._initialised = False
        self._lock = threading.RLock()
        self._dropped_blocks = 0
        self._callback_exception: BaseException | None = None
        self._callback = _RxCallback(self._on_samples)

    @classmethod
    def device_count(cls) -> int:
        api = _LibHackRF()
        api.check(api.lib.hackrf_init(), "hackrf_init")
        device_list = None
        try:
            device_list = api.lib.hackrf_device_list()
            return device_list.contents.devicecount if device_list else 0
        finally:
            if device_list:
                api.lib.hackrf_device_list_free(device_list)
            api.lib.hackrf_exit()

    @property
    def dropped_blocks(self) -> int:
        return self._dropped_blocks

    @property
    def connected(self) -> bool:
        return bool(self._device.value)

    @property
    def frequency_hz(self) -> int:
        return self.config.capture_center_hz

    def _on_samples(self, transfer_pointer: ctypes.POINTER(_HackRFTransfer)) -> int:
        """Copy the USB buffer immediately; never call libhackrf from this thread."""
        try:
            transfer = transfer_pointer.contents
            if transfer.valid_length <= 0:
                return 0
            block = ctypes.string_at(transfer.buffer, transfer.valid_length)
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
        except BaseException as exc:  # ctypes must never unwind through C.
            self._callback_exception = exc
            return -1
        return 0

    def open(self) -> None:
        with self._lock:
            if self.connected:
                return
            self._api.check(self._api.lib.hackrf_init(), "hackrf_init")
            self._initialised = True
            serial = self.config.serial.encode() if self.config.serial else None
            try:
                self._api.check(
                    self._api.lib.hackrf_open_by_serial(serial, ctypes.byref(self._device)),
                    "opening HackRF",
                )
                self._configure()
            except BaseException:
                self.close()
                raise

    def _configure(self) -> None:
        device = self._device
        api = self._api
        api.check(api.lib.hackrf_set_sample_rate(device, float(self.config.sample_rate)), "setting sample rate")
        # Select the widest valid filter no greater than the sample rate.
        # The normal 2 MS/s receiver still resolves to 1.75 MHz, while the
        # waterfall can use a wider filter for a wider capture.
        bandwidth = api.lib.hackrf_compute_baseband_filter_bw_round_down_lt(
            self.config.sample_rate + 1
        )
        api.check(
            api.lib.hackrf_set_baseband_filter_bandwidth(device, bandwidth),
            "setting baseband filter",
        )
        api.check(api.lib.hackrf_set_freq(device, self.config.capture_center_hz), "setting frequency")
        api.check(api.lib.hackrf_set_lna_gain(device, self.config.lna_gain_db), "setting LNA gain")
        api.check(api.lib.hackrf_set_vga_gain(device, self.config.vga_gain_db), "setting VGA gain")
        api.check(api.lib.hackrf_set_amp_enable(device, int(self.config.amp_enabled)), "setting RF amplifier")
        # Explicitly keep antenna-port power off; this is an unpowered receive antenna.
        api.check(api.lib.hackrf_set_antenna_enable(device, 0), "disabling antenna bias")

    def start(self) -> None:
        with self._lock:
            if not self.connected:
                self.open()
            if self._streaming:
                return
            self._api.check(
                self._api.lib.hackrf_start_rx(self._device, self._callback, None),
                "starting receive stream",
            )
            self._streaming = True
        LOG.info("HackRF RX started at %.6f MHz", self.config.capture_center_hz / 1e6)

    def set_frequency(self, frequency_hz: int) -> None:
        if not 1_000_000 <= frequency_hz <= 6_000_000_000:
            raise ValueError("frequency must be between 1 MHz and 6 GHz")
        with self._lock:
            self._api.check(self._api.lib.hackrf_set_freq(self._device, frequency_hz), "retuning")
            self.config.frequency_hz = frequency_hz
            self.config.channel_frequencies_hz = ()
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
            LOG.info("Retuned to %.6f MHz", frequency_hz / 1e6)

    def set_lna_gain(self, gain_db: int) -> None:
        if gain_db not in range(0, 41, 8):
            raise ValueError("HackRF LNA gain must be 0–40 dB in 8 dB steps")
        with self._lock:
            self._api.check(
                self._api.lib.hackrf_set_lna_gain(self._device, gain_db),
                "setting LNA gain",
            )
            self.config.lna_gain_db = gain_db

    def set_vga_gain(self, gain_db: int) -> None:
        if not 0 <= gain_db <= 62 or gain_db % 2:
            raise ValueError("HackRF VGA gain must be 0–62 dB in 2 dB steps")
        with self._lock:
            self._api.check(
                self._api.lib.hackrf_set_vga_gain(self._device, gain_db),
                "setting VGA gain",
            )
            self.config.vga_gain_db = gain_db

    def samples(
        self,
        timeout: float = 0.5,
        *,
        newest_only: bool = False,
    ) -> Iterator[npt.NDArray[np.complex64]]:
        while self._streaming:
            if self._callback_exception:
                raise HackRFError(f"receive callback failed: {self._callback_exception}")
            try:
                raw_bytes = self._queue.get(timeout=timeout)
            except queue.Empty:
                if self._api.lib.hackrf_is_streaming(self._device) != 1:
                    raise HackRFError("HackRF receive stream stopped unexpectedly")
                continue
            if newest_only:
                while True:
                    try:
                        raw_bytes = self._queue.get_nowait()
                    except queue.Empty:
                        break
            raw = np.frombuffer(raw_bytes, dtype=np.int8)
            if raw.size < 2:
                continue
            if raw.size % 2:
                raw = raw[:-1]
            # HackRF samples are signed interleaved I/Q bytes.
            iq = np.empty(raw.size // 2, dtype=np.complex64)
            iq.real = raw[0::2]
            iq.imag = raw[1::2]
            iq *= np.float32(1.0 / 128.0)
            yield iq

    def stop(self) -> None:
        with self._lock:
            if self._streaming and self.connected:
                result = self._api.lib.hackrf_stop_rx(self._device)
                self._streaming = False
                if result != 0:
                    LOG.warning("Could not stop HackRF cleanly: %s", result)

    def close(self) -> None:
        with self._lock:
            self.stop()
            if self.connected:
                result = self._api.lib.hackrf_close(self._device)
                self._device = ctypes.c_void_p()
                if result != 0:
                    LOG.warning("Could not close HackRF cleanly: %s", result)
            if self._initialised:
                self._api.lib.hackrf_exit()
                self._initialised = False

    def __enter__(self) -> "HackRFReceiver":
        self.open()
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
