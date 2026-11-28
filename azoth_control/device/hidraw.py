"""Linux hidraw discovery and framing for the ASUS ROG Azoth."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import select
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterator

from .protocol import REPORT_SIZE, OLED_CHUNK_RECEIVER, OLED_CHUNK_WIRED

# Vendor ID 0x0B05 (ASUSTek), Product IDs:
#   1A83 = ROG Azoth wired USB-C
#   1A85 = ROG Azoth 2.4 GHz wireless dongle
#   1ACE = ROG Omni receiver
_AZOTH_RE = re.compile(r"HID_ID=0003:00000B05:0000(1A83|1A85|1ACE)", re.IGNORECASE)

# Usage Page (Vendor Defined 0xFF00), Usage (0x01), Collection (Application)
_VENDOR_COLLECTION_HEAD = bytes.fromhex("0600ff0901a101")

_THREAD_LOCK = threading.RLock()


class DeviceStatus(Enum):
    NOT_FOUND = "not_found"
    NO_PERMISSION = "no_permission"
    FOUND = "found"


@dataclass(frozen=True)
class DeviceNode:
    status: DeviceStatus = DeviceStatus.NOT_FOUND
    path: str = ""
    product_id: str = ""
    report_id: int = 0

    @property
    def is_receiver(self) -> bool:
        return self.product_id.upper() == "1ACE" or self.report_id > 0

    @property
    def oled_chunk_size(self) -> int:
        return OLED_CHUNK_RECEIVER if self.report_id > 0 else OLED_CHUNK_WIRED

    @property
    def connection_label(self) -> str:
        pid = self.product_id.upper()
        if pid == "1A83":
            return "USB-C Wired (0b05:1a83)"
        if pid == "1A85":
            return "2.4 GHz Dongle (0b05:1a85)"
        if pid == "1ACE":
            return "ROG Omni Receiver (0b05:1ace)"
        return f"USB (0b05:{pid.lower()})" if pid else "Disconnected"


def parse_vendor_report_id(descriptor: bytes) -> int:
    """Return the Report ID for the 0xFF00 vendor collection, 0 if none, -1 if absent."""
    pos = descriptor.find(_VENDOR_COLLECTION_HEAD)
    while pos > 0 and descriptor[pos - 1] != 0xC0:
        pos = descriptor.find(_VENDOR_COLLECTION_HEAD, pos + 1)
    if pos < 0:
        return -1
    after = pos + len(_VENDOR_COLLECTION_HEAD)
    if after + 1 < len(descriptor) and descriptor[after] == 0x85:
        return descriptor[after + 1]
    return 0


def discover_azoth(
    sys_root: str = "/sys/class/hidraw", dev_root: str = "/dev"
) -> DeviceNode:
    """Locate the ROG Azoth's vendor HID interface (preferring wired 1A83)."""
    sys_path = Path(sys_root)
    if not sys_path.exists():
        return DeviceNode()

    best = DeviceNode()
    for entry in sorted(sys_path.iterdir(), key=lambda p: p.name):
        if not entry.name.startswith("hidraw"):
            continue
        uevent_path = entry / "device" / "uevent"
        desc_path = entry / "device" / "report_descriptor"
        try:
            uevent = uevent_path.read_text(encoding="utf-8", errors="replace")
            descriptor = desc_path.read_bytes()
        except OSError:
            continue

        match = _AZOTH_RE.search(uevent)
        if not match:
            continue

        report_id = parse_vendor_report_id(descriptor)
        if report_id < 0:
            continue

        pid = match.group(1).upper()
        dev_node = str(Path(dev_root) / entry.name)
        accessible = os.path.exists(dev_node) and os.access(
            dev_node, os.R_OK | os.W_OK
        )
        status = DeviceStatus.FOUND if accessible else DeviceStatus.NO_PERMISSION
        candidate = DeviceNode(
            status=status, path=dev_node, product_id=pid, report_id=report_id
        )

        # Prefer an accessible wired connection immediately.
        if status == DeviceStatus.FOUND and pid == "1A83":
            return candidate
        if status == DeviceStatus.FOUND and best.status != DeviceStatus.FOUND:
            best = candidate
        elif best.status == DeviceStatus.NOT_FOUND:
            best = candidate

    return best


def _lock_file_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(runtime) / "azoth-control-hid.lock"


_LOCK_DEPTH = threading.local()


@contextmanager
def device_lock() -> Iterator[None]:
    """Serialize HID transactions across threads and separate processes.

    Re-entrant within a thread: flock() on a second fd of the same file would
    otherwise deadlock against our own outer lock.
    """
    with _THREAD_LOCK:
        depth = getattr(_LOCK_DEPTH, "depth", 0)
        if depth > 0:
            _LOCK_DEPTH.depth = depth + 1
            try:
                yield
            finally:
                _LOCK_DEPTH.depth -= 1
            return
        _LOCK_DEPTH.depth = 1
        try:
            with _process_lock():
                yield
        finally:
            _LOCK_DEPTH.depth = 0


@contextmanager
def _process_lock() -> Iterator[None]:
    """flock() a runtime lock file so the GUI and CLI never interleave reports."""
    lock_fd = -1
    try:
        lock_fd = os.open(
            str(_lock_file_path()),
            os.O_CREAT | os.O_RDWR | os.O_CLOEXEC,
            0o600,
        )
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
    except OSError:
        if lock_fd >= 0:
            os.close(lock_fd)
        lock_fd = -1
    try:
        yield
    finally:
        if lock_fd >= 0:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)


class HidrawLink:
    """Blocking request/reply HID link over a Linux /dev/hidrawX node."""

    def __init__(self, path: str, report_id: int = 0, timeout_ms: int = 500) -> None:
        self.path = path
        self.report_id = report_id
        self.timeout_ms = timeout_ms
        self._fd: int = -1
        self.failed: bool = False

    def open(self) -> None:
        if self._fd >= 0:
            return
        self._fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        self.failed = False

    def close(self) -> None:
        if self._fd >= 0:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = -1

    def __enter__(self) -> "HidrawLink":
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @staticmethod
    def frame(packet: bytes, report_id: int) -> bytes:
        if report_id <= 0:
            return packet[:REPORT_SIZE].ljust(REPORT_SIZE, b"\x00")
        return bytes([report_id]) + packet[: REPORT_SIZE - 1].ljust(
            REPORT_SIZE - 1, b"\x00"
        )

    @staticmethod
    def unframe(data: bytes, report_id: int) -> bytes:
        if report_id <= 0 or not data or data[0] != report_id:
            return data
        return data[1:]

    @staticmethod
    def is_reply_to(packet: bytes, reply: bytes) -> bool:
        if len(packet) < 2 or len(reply) < 2:
            return False
        if reply[0] == 0xFF and reply[1] == 0xAA:
            return True
        if packet[0] == 0xC0 and packet[1] == 0x81:
            return reply[0] == 0xC0 and reply[1] == 0x82
        return reply[0] == packet[0] and reply[1] == packet[1]

    def drain(self) -> None:
        if self._fd < 0:
            return
        while True:
            try:
                chunk = os.read(self._fd, REPORT_SIZE)
                if not chunk:
                    break
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                self.failed = True
                break

    def post(self, packet: bytes) -> bool:
        """Write a single HID report without waiting for a reply."""
        if self._fd < 0 or self.failed:
            return False
        self.drain()
        out = self.frame(packet, self.report_id)
        try:
            written = os.write(self._fd, out)
            if written != len(out):
                self.failed = True
        except OSError:
            self.failed = True
        return not self.failed

    def transact(self, packet: bytes, timeout_ms: int | None = None) -> bytes:
        """Write a HID report and wait for the matching reply report."""
        if self._fd < 0 or self.failed:
            return b""
        self.drain()
        out = self.frame(packet, self.report_id)
        try:
            written = os.write(self._fd, out)
            if written != len(out):
                self.failed = True
                return b""
        except OSError:
            self.failed = True
            return b""

        limit = (self.timeout_ms if timeout_ms is None else timeout_ms) / 1000.0
        deadline = time.monotonic() + limit
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return b""
            try:
                rlist, _, elist = select.select([self._fd], [], [self._fd], remaining)
            except InterruptedError:
                continue
            except OSError:
                self.failed = True
                return b""

            if elist:
                self.failed = True
                return b""
            if not rlist:
                return b""

            try:
                raw = os.read(self._fd, REPORT_SIZE)
            except BlockingIOError:
                continue
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    continue
                self.failed = True
                return b""

            if len(raw) < 2:
                continue
            if self.report_id > 0 and raw[0] != self.report_id:
                continue
            reply = self.unframe(raw, self.report_id)
            if len(reply) >= 2 and self.is_reply_to(packet, reply):
                return reply
