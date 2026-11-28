"""PipeWire audio capture and 26-band log-scale FFT spectrum analyzer."""

from __future__ import annotations

import cmath
import math
import os
import select
import shutil
import struct
import subprocess
import threading
from collections import deque

SAMPLE_RATE = 44100
WINDOW_SIZE = 1024
BAND_COUNT = 26
LOWEST_HZ = 40.0
HIGHEST_HZ = 16000.0
FLOOR_DB = -56.0

# Precompute Hann window and frequency bin ranges for all 26 bands
_HANN = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (WINDOW_SIZE - 1)) for i in range(WINDOW_SIZE)]
_BIN_HZ = SAMPLE_RATE / WINDOW_SIZE


def _band_edge(band: int) -> float:
    return LOWEST_HZ * ((HIGHEST_HZ / LOWEST_HZ) ** (band / BAND_COUNT))


def _build_band_bins() -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for band in range(BAND_COUNT):
        lo_hz = _band_edge(band)
        hi_hz = _band_edge(band + 1)
        first = math.ceil(lo_hz / _BIN_HZ)
        last = math.floor(hi_hz / _BIN_HZ)
        if last < first:
            mid = round(((lo_hz + hi_hz) * 0.5) / _BIN_HZ)
            first = last = mid
        first = max(1, min(WINDOW_SIZE // 2 - 1, first))
        last = max(first, min(WINDOW_SIZE // 2 - 1, last))
        ranges.append((first, last))
    return ranges


_BAND_BINS = _build_band_bins()

# Precompute bit-reversal table for pure-Python radix-2 FFT
_BIT_REV = [0] * WINDOW_SIZE
_BITS = int(math.log2(WINDOW_SIZE))
for _i in range(WINDOW_SIZE):
    _r = 0
    _v = _i
    for _ in range(_BITS):
        _r = (_r << 1) | (_v & 1)
        _v >>= 1
    _BIT_REV[_i] = _r

# Precompute stage twiddle factors
_TWIDDLES: list[list[complex]] = []
_length = 2
while _length <= WINDOW_SIZE:
    half = _length // 2
    step = -2.0 * math.pi / _length
    _TWIDDLES.append([cmath.exp(1j * step * k) for k in range(half)])
    _length <<= 1

try:
    import numpy as _np  # type: ignore[import-not-found]
    _HANN_NP = _np.array(_HANN, dtype=_np.float64)
except ImportError:
    _np = None
    _HANN_NP = None


def _fft_magnitudes(samples: list[float]) -> list[float]:
    if _np is not None and _HANN_NP is not None:
        arr = _np.array(samples, dtype=_np.float64) * _HANN_NP
        spec = _np.abs(_np.fft.rfft(arr))
        return spec.tolist()

    data = [complex(samples[_BIT_REV[i]] * _HANN[_BIT_REV[i]], 0.0) for i in range(WINDOW_SIZE)]
    stage = 0
    length = 2
    while length <= WINDOW_SIZE:
        half = length >> 1
        tw = _TWIDDLES[stage]
        for start in range(0, WINDOW_SIZE, length):
            for k in range(half):
                u = data[start + k]
                v = data[start + k + half] * tw[k]
                data[start + k] = u + v
                data[start + k + half] = u - v
        stage += 1
        length <<= 1
    return [abs(data[i]) for i in range(WINDOW_SIZE // 2 + 1)]


def compute_bands(samples: list[float]) -> bytes:
    """Compute 26 bar heights (0..255) from the latest WINDOW_SIZE mono samples (-1..1)."""
    if len(samples) < WINDOW_SIZE:
        padded = [0.0] * (WINDOW_SIZE - len(samples)) + samples
    else:
        padded = samples[-WINDOW_SIZE:]

    mags = _fft_magnitudes(padded)
    full_scale = WINDOW_SIZE / 4.0
    out = bytearray(BAND_COUNT)
    for idx, (first, last) in enumerate(_BAND_BINS):
        peak = max(mags[first : last + 1])
        if peak <= 1e-12:
            continue
        db = 20.0 * math.log10(peak / full_scale)
        level = (db - FLOOR_DB) / (-FLOOR_DB)
        out[idx] = max(0, min(255, int(round(level * 255.0))))
    return bytes(out)


class AudioMonitorCapture:
    """Low-latency PipeWire/PulseAudio monitor capture feeding a ring buffer."""

    def __init__(self) -> None:
        self._samples: deque[float] = deque(maxlen=WINDOW_SIZE)
        self._smoothed: list[float] = [0.0] * BAND_COUNT
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.error: str = ""

    def start(self) -> bool:
        self.stop()
        self._stop_event.clear()
        self.error = ""
        cmd = self._build_command()
        if not cmd:
            self.error = "Neither pw-record nor parec is installed."
            return False
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
        except OSError as exc:
            self.error = str(exc)
            self._proc = None
            return False

        self._thread = threading.Thread(
            target=self._reader_loop, name="azoth-audio-capture", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        with self._lock:
            self._samples.clear()
            self._smoothed = [0.0] * BAND_COUNT

    def latest_bands(self) -> bytes:
        with self._lock:
            if not self._samples:
                buf: list[float] = []
            else:
                buf = list(self._samples)
        raw = compute_bands(buf) if buf else bytes(BAND_COUNT)
        # Instant attack on beats + crisp decay for snappy 40 FPS response
        out = bytearray(BAND_COUNT)
        for i in range(BAND_COUNT):
            target = float(raw[i])
            prev = self._smoothed[i]
            val = target if target >= prev else prev * 0.55 + target * 0.45
            if val < 2.0:
                val = 0.0
            self._smoothed[i] = val
            out[i] = max(0, min(255, int(round(val))))
        return bytes(out)

    @staticmethod
    def _build_command() -> list[str] | None:
        prefix = ["stdbuf", "-o0"] if shutil.which("stdbuf") else []
        if shutil.which("pw-record"):
            return prefix + [
                "pw-record",
                "-P",
                "stream.capture.sink=true",
                "--rate",
                str(SAMPLE_RATE),
                "--channels",
                "1",
                "--format",
                "f32",
                "--latency",
                "10ms",
                "--raw",
                "-",
            ]
        if shutil.which("parec"):
            return prefix + [
                "parec",
                "--device=@DEFAULT_MONITOR@",
                f"--rate={SAMPLE_RATE}",
                "--channels=1",
                "--format=float32le",
                "--latency-msec=15",
                "--raw",
            ]
        return None

    def _reader_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        fd = proc.stdout.fileno()
        try:
            os.set_blocking(fd, False)
        except OSError:
            pass

        leftover = b""
        while not self._stop_event.is_set():
            try:
                rlist, _, _ = select.select([fd], [], [], 0.1)
            except (InterruptedError, OSError, ValueError):
                break
            if not rlist:
                continue

            # Drain all currently buffered bytes so we stay locked to real-time audio
            chunks: list[bytes] = []
            while True:
                try:
                    data = os.read(fd, 65536)
                except BlockingIOError:
                    break
                except OSError:
                    data = b""
                if not data:
                    break
                chunks.append(data)

            if not chunks:
                if proc.poll() is not None:
                    break
                continue

            buf = leftover + b"".join(chunks)
            usable = (len(buf) // 4) * 4
            leftover = buf[usable:]
            if usable <= 0:
                continue

            # Only unpack at most the latest WINDOW_SIZE samples to avoid wasted work
            max_bytes = WINDOW_SIZE * 4
            if usable > max_bytes:
                slice_bytes = buf[usable - max_bytes : usable]
            else:
                slice_bytes = buf[:usable]

            count = len(slice_bytes) // 4
            floats = struct.unpack(f"<{count}f", slice_bytes)
            with self._lock:
                self._samples.extend(floats)
