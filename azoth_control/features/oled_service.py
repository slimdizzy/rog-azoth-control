"""High-level OLED controller managing device state, uploads, clock, and audio modes."""

from __future__ import annotations

import datetime
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from azoth_control.config import AppState
from azoth_control.device.hidraw import (
    DeviceNode,
    DeviceStatus,
    HidrawLink,
    device_lock,
    discover_azoth,
)
from azoth_control.device import protocol
from azoth_control.features.clock_renderer import render_clock_frame
from azoth_control.features.oled_image import OledAnimation, load_animation
from azoth_control.features.spectrum import AudioMonitorCapture, BAND_COUNT

CLOCK_SERVICE_NAME = "azoth-clock.service"
RAM_CLOCK_KEEPALIVE_S = 15.0


def build_clock_packets(
    state: AppState,
    when: datetime.datetime,
    use_24h: bool,
    chunk: int = protocol.OLED_CHUNK_WIRED,
    enter_mode: bool = False,
) -> list[bytes]:
    """Build HID packets for the active clock style (firmware 0x63 or RAM 0x67).

    When entering RAM clock mode from another mode (e.g. a 0x61 preset),
    sending 0x63 first transitions the firmware cleanly before 0x67 draws.
    """
    if state.clock_style == protocol.CLOCK_STYLE_FIRMWARE:
        return [protocol.clock_time(when, use_24h=use_24h)]
    frame = render_clock_frame(state.clock_style, when, use_24h=use_24h)
    packets = protocol.oled_ram_image(frame, chunk=chunk)
    if enter_mode:
        packets.insert(0, protocol.clock_time(when, use_24h=use_24h))
    return packets


def clock_service_installed() -> bool:
    """True when the user systemd unit for OLED clock sync is installed."""
    unit = Path.home() / ".config" / "systemd" / "user" / CLOCK_SERVICE_NAME
    return unit.is_file() and shutil.which("systemctl") is not None


def set_clock_service_enabled(enabled: bool) -> bool:
    """Enable/start or disable/stop the user systemd clock sync service."""
    if not clock_service_installed():
        return False
    action = "enable" if enabled else "disable"
    try:
        res = subprocess.run(
            ["systemctl", "--user", action, "--now", CLOCK_SERVICE_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


class SystemClockFormat:
    """Cached GNOME 12h/24h preference (no subprocess per read).

    Create on the GLib/GTK main thread so the ``changed`` signal is delivered by
    the main loop; worker threads only read the cached boolean.
    """

    _SCHEMA = "org.gnome.desktop.interface"
    _KEY = "clock-format"

    def __init__(self, on_change: Callable[[], None] | None = None) -> None:
        self._use_24h: bool | None = None
        self._settings = None
        self._on_change = None
        try:
            from gi.repository import Gio

            source = Gio.SettingsSchemaSource.get_default()
            schema = source.lookup(self._SCHEMA, True) if source else None
            if schema is not None and schema.has_key(self._KEY):
                self._settings = Gio.Settings.new(self._SCHEMA)
                self._refresh()
                self._on_change = on_change
                self._settings.connect(f"changed::{self._KEY}", lambda *_: self._refresh())
        except Exception:
            self._settings = None

    def _refresh(self) -> None:
        if self._settings is not None:
            self._use_24h = self._settings.get_string(self._KEY) != "12h"
            if self._on_change is not None:
                self._on_change()

    @property
    def use_24h(self) -> bool:
        if self._use_24h is None:
            # No GNOME schema: fall back to whether the locale has an AM/PM marker.
            return not bool(time.strftime("%p"))
        return self._use_24h


@dataclass
class DeviceSnapshot:
    node: DeviceNode
    firmware: str | None = None
    battery: int | None = None
    battery_mv: int | None = None
    last_error: str = ""
    uploading: bool = False
    upload_progress: float = 0.0


class OledController:
    """Thread-safe controller for the ASUS ROG Azoth OLED display."""

    def __init__(
        self,
        state: AppState,
        auto_resume: bool = True,
        manage_systemd: bool = True,
    ) -> None:
        self.state = state
        self.snapshot = DeviceSnapshot(node=DeviceNode())
        self.current_animation: OledAnimation | None = None
        self.latest_spectrum: bytes = bytes(BAND_COUNT)
        # When False (CLI one-shots), never start clock/music streaming threads.
        self._auto_resume = auto_resume
        self._manage_systemd = manage_systemd
        self._clock_format = SystemClockFormat()

        self._listeners: list[Callable[[], None]] = []
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._poll_count = 0
        self._stop_event = threading.Event()

        # Live mode worker (clock or music spectrum). Each worker gets its own
        # stop event so a slow-to-exit worker can never be revived by a restart.
        self._worker_lock = threading.RLock()
        self._worker_thread: threading.Thread | None = None
        self._worker_stop: threading.Event | None = None

        # Preload saved image preview if present
        if self.state.oled_image_path and Path(self.state.oled_image_path).is_file():
            try:
                self.current_animation = load_animation(self.state.oled_image_path)
            except Exception:
                self.current_animation = None

    def add_listener(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _notify(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:
                pass

    def notify_changed(self) -> None:
        self._notify()

    def send_packets(
        self,
        packets: list[bytes],
        progress_cb: Callable[[float], None] | None = None,
    ) -> bool:
        return self._send_packets(packets, progress_cb=progress_cb)

    def shutdown(self) -> None:
        self._stop_event.set()
        self._stop_live_worker()

    def _set_error(self, message: str, node: DeviceNode | None = None) -> None:
        with self._lock:
            if node is not None:
                self.snapshot.node = node
            self.snapshot.last_error = message
        self._notify()

    # ------------------------------------------------------------------
    # Device discovery & HID helpers
    # ------------------------------------------------------------------

    def refresh_device(self, force_query: bool = False) -> DeviceSnapshot:
        """Scan hidraw nodes and query firmware/battery when newly connected or forced."""
        # Poll ticks can overlap a slow probe; skip rather than double-start workers.
        if not self._refresh_lock.acquire(blocking=False):
            return self.snapshot
        try:
            return self._refresh_device_locked(force_query=force_query)
        finally:
            self._refresh_lock.release()

    def _refresh_device_locked(self, force_query: bool = False) -> DeviceSnapshot:
        node = discover_azoth()
        with self._lock:
            prev = self.snapshot
        prev_status = prev.node.status

        firmware = prev.firmware
        battery = prev.battery
        battery_mv = prev.battery_mv
        last_error = ""

        if node.status != DeviceStatus.FOUND:
            self._poll_count = 0
            firmware = None
            battery = None
            battery_mv = None
            if node.status == DeviceStatus.NO_PERMISSION:
                last_error = f"Permission denied on {node.path} (udev rule needed)"
        else:
            self._poll_count += 1
            newly_connected = (
                prev_status != DeviceStatus.FOUND
                or prev.node.path != node.path
                or firmware is None
            )
            periodic_battery = self._poll_count % 10 == 0
            if newly_connected or force_query or periodic_battery:
                ver, bat, bat_mv = self._query_info(node)
                if newly_connected:
                    firmware = ver
                elif ver is not None:
                    firmware = ver
                if bat is not None or newly_connected or force_query:
                    battery = bat
                    battery_mv = bat_mv

        with self._lock:
            current = self.snapshot
            changed = (
                node != current.node
                or firmware != current.firmware
                or battery != current.battery
                or battery_mv != current.battery_mv
                or last_error != current.last_error
            )
            self.snapshot = DeviceSnapshot(
                node=node,
                firmware=firmware,
                battery=battery,
                battery_mv=battery_mv,
                last_error=last_error,
                uploading=current.uploading,
                upload_progress=current.upload_progress,
            )

        # Resume live mode when the keyboard (re)appears and the OLED should be live.
        if (
            self._auto_resume
            and node.status == DeviceStatus.FOUND
            and prev_status != DeviceStatus.FOUND
            and self.state.oled_on
        ):
            if self.state.oled_mode == "clock":
                if not self._sync_clock_service(True):
                    self._start_live_worker("clock")
            elif self.state.oled_mode == "music":
                self._start_live_worker("music")

        if changed or force_query:
            self._notify()
        return self.snapshot

    def _query_info(self, node: DeviceNode) -> tuple[str | None, int | None, int | None]:
        ver: str | None = None
        bat: int | None = None
        bat_mv: int | None = None
        with device_lock():
            try:
                with HidrawLink(node.path, node.report_id, timeout_ms=400) as link:
                    r_ver = link.transact(protocol.query_version())
                    ver = protocol.parse_version(r_ver, is_receiver=node.is_receiver)
                    r_bat = link.transact(protocol.query_battery())
                    bat = protocol.parse_battery(r_bat)
                    bat_mv = protocol.parse_battery_voltage_mv(r_bat)
            except (OSError, ValueError):
                pass
        return ver, bat, bat_mv

    def _send_packets(
        self,
        packets: list[bytes],
        progress_cb: Callable[[float], None] | None = None,
    ) -> bool:
        node = discover_azoth()
        if node.status != DeviceStatus.FOUND:
            msg = (
                f"Permission denied on {node.path} — install the udev rule first."
                if node.status == DeviceStatus.NO_PERMISSION
                else "ROG Azoth not detected over USB."
            )
            self._set_error(msg, node)
            return False

        total = max(1, len(packets))
        with device_lock():
            try:
                with HidrawLink(node.path, node.report_id, timeout_ms=800) as link:
                    for idx, pkt in enumerate(packets):
                        reply = link.transact(pkt)
                        if not reply or protocol.is_rejected(reply):
                            self._set_error(
                                "Keyboard rejected or did not acknowledge command "
                                "(it may be asleep).",
                                node,
                            )
                            return False
                        if progress_cb and (idx % 16 == 0 or idx == total - 1):
                            progress_cb((idx + 1) / total)
            except OSError as exc:
                self._set_error(f"HID error: {exc}", node)
                return False

        with self._lock:
            self.snapshot.node = node
            self.snapshot.last_error = ""
        self._notify()
        return True

    def _power_on_prefix(self) -> list[bytes]:
        """Wake the panel first if it is off, so choosing a mode actually shows it."""
        if self.state.oled_on:
            return []
        return [protocol.oled_power(True), protocol.save()]

    def _sync_clock_service(self, want_active: bool) -> bool:
        """Start or stop azoth-clock.service when systemd user unit management is enabled."""
        if not self._manage_systemd or not clock_service_installed():
            return False
        return set_clock_service_enabled(want_active)

    # ------------------------------------------------------------------
    # OLED Actions
    # ------------------------------------------------------------------

    def set_power(self, on: bool) -> bool:
        if not on:
            self._stop_live_worker()
            self._sync_clock_service(False)
        ok = self._send_packets([protocol.oled_power(on), protocol.save()])
        if ok:
            self.state.oled_on = on
            self.state.save()
            if on:
                if self.state.oled_mode == "clock":
                    if not self._sync_clock_service(True):
                        self._start_live_worker("clock")
                elif self.state.oled_mode == "music":
                    self._start_live_worker("music")
            self._notify()
        return ok

    def set_brightness(self, percent: int) -> bool:
        percent = max(0, min(100, int(percent)))
        ok = self._send_packets([protocol.oled_brightness(percent), protocol.save()])
        if ok:
            self.state.oled_brightness = percent
            self.state.save()
            self._notify()
        return ok

    def select_preset(self, index: int) -> bool:
        index = max(0, min(protocol.OLED_PRESET_COUNT - 1, int(index)))
        self._stop_live_worker()
        self._sync_clock_service(False)
        ok = self._send_packets(
            self._power_on_prefix() + [protocol.oled_preset(index), protocol.save()]
        )
        if ok:
            self.state.oled_mode = "preset"
            self.state.oled_preset = index
            self.state.oled_on = True
            self.state.save()
            self._notify()
        return ok

    def effective_use_24h(self) -> bool:
        if self.state.clock_format == "24h":
            return True
        if self.state.clock_format == "12h":
            return False
        return self._clock_format.use_24h

    def set_clock_format(self, fmt: str) -> bool:
        if fmt not in ("system", "12h", "24h"):
            return False
        self.state.clock_format = fmt
        self.state.save()
        if self.state.oled_on and self.state.oled_mode == "clock":
            return self.start_clock()
        self._notify()
        return True

    def set_clock_style(self, style: str) -> bool:
        if style not in protocol.CLOCK_STYLE_IDS:
            return False
        self.state.clock_style = style
        self.state.save()
        if self.state.oled_on and self.state.oled_mode == "clock":
            return self.start_clock()
        self._notify()
        return True

    def start_clock(self) -> bool:
        self._stop_live_worker()
        use_24h = self.effective_use_24h()
        node = discover_azoth()
        chunk = (
            node.oled_chunk_size
            if node.status == DeviceStatus.FOUND
            else protocol.OLED_CHUNK_WIRED
        )
        packets = self._power_on_prefix() + build_clock_packets(
            self.state,
            datetime.datetime.now(),
            use_24h,
            chunk=chunk,
            enter_mode=True,
        )
        ok = self._send_packets(packets)
        if ok:
            self.state.oled_mode = "clock"
            self.state.oled_on = True
            self.state.save()
            if not self._sync_clock_service(True):
                self._start_live_worker("clock")
            self._notify()
        return ok

    def start_music(self, style: int | None = None) -> bool:
        chosen = self.state.music_style if style is None else max(1, min(3, int(style)))
        self._stop_live_worker()
        self._sync_clock_service(False)
        ok = self._send_packets(
            self._power_on_prefix() + [protocol.music_spectrum_start(chosen)]
        )
        if ok:
            self.state.oled_mode = "music"
            self.state.music_style = chosen
            self.state.oled_on = True
            self.state.save()
            self._start_live_worker("music")
            self._notify()
        return ok

    def upload_image(
        self, path: str | Path, on_progress: Callable[[float], None] | None = None
    ) -> bool:
        try:
            anim = load_animation(path)
        except Exception as exc:
            self._set_error(f"Could not load image: {exc}")
            return False

        self._stop_live_worker()
        self._sync_clock_service(False)
        node = discover_azoth()
        chunk = node.oled_chunk_size if node.status == DeviceStatus.FOUND else protocol.OLED_CHUNK_WIRED
        packets = self._power_on_prefix()
        packets += protocol.oled_upload(anim.frames, anim.delays_ms, chunk=chunk)
        packets.append(protocol.save())

        with self._lock:
            self.snapshot.uploading = True
            self.snapshot.upload_progress = 0.0
        self._notify()

        def _progress(frac: float) -> None:
            with self._lock:
                self.snapshot.upload_progress = frac
            if on_progress:
                on_progress(frac)

        try:
            ok = self._send_packets(packets, progress_cb=_progress)
        finally:
            with self._lock:
                self.snapshot.uploading = False

        with self._lock:
            self.snapshot.upload_progress = 1.0 if ok else 0.0

        if ok:
            self.current_animation = anim
            self.state.oled_mode = "image"
            self.state.oled_image_path = str(Path(path).expanduser().resolve())
            self.state.oled_on = True
            self.state.save()
        self._notify()
        return ok

    # ------------------------------------------------------------------
    # Live background workers (Clock & Audio Spectrum)
    # ------------------------------------------------------------------

    def _stop_live_worker(self) -> None:
        with self._worker_lock:
            stop = self._worker_stop
            thread = self._worker_thread
            self._worker_stop = None
            self._worker_thread = None
            if stop is not None:
                stop.set()
            if (
                thread is not None
                and thread.is_alive()
                and thread is not threading.current_thread()
            ):
                thread.join(timeout=1.5)

    def _start_live_worker(self, mode: str) -> None:
        if mode == "clock":
            target = self._clock_loop
        elif mode == "music":
            target = self._music_loop
        else:
            return
        with self._worker_lock:
            self._stop_live_worker()
            if self._stop_event.is_set():
                return
            stop = threading.Event()
            thread = threading.Thread(
                target=target, args=(stop,), name=f"azoth-oled-{mode}", daemon=True
            )
            self._worker_stop = stop
            self._worker_thread = thread
            thread.start()

    def _running(self, stop: threading.Event) -> bool:
        return not stop.is_set() and not self._stop_event.is_set()

    def _clock_loop(self, stop: threading.Event) -> None:
        last_key: tuple[int, int, int, int, int, bool, str] | None = None
        last_sent_mono = 0.0
        cached_packets: list[bytes] = []
        while self._running(stop):
            node = discover_azoth()
            if node.status != DeviceStatus.FOUND:
                last_key = None
                cached_packets = []
                stop.wait(2.0)
                continue
            now = datetime.datetime.now()
            use_24h = self.effective_use_24h()
            style = self.state.clock_style
            key = (now.year, now.month, now.day, now.hour, now.minute, use_24h, style)
            is_ram_style = style != protocol.CLOCK_STYLE_FIRMWARE
            keepalive_due = is_ram_style and (time.monotonic() - last_sent_mono >= RAM_CLOCK_KEEPALIVE_S)
            if key != last_key or keepalive_due:
                if key == last_key and cached_packets:
                    packets = cached_packets
                else:
                    enter_mode = last_key is None
                    packets = build_clock_packets(
                        self.state,
                        now,
                        use_24h,
                        chunk=node.oled_chunk_size,
                        enter_mode=enter_mode,
                    )
                    cached_packets = (
                        packets[1:] if (enter_mode and is_ram_style) else packets
                    )
                with device_lock():
                    try:
                        with HidrawLink(node.path, node.report_id, timeout_ms=500) as link:
                            sent_ok = True
                            for pkt in packets:
                                reply = link.transact(pkt)
                                if not reply or protocol.is_rejected(reply):
                                    sent_ok = False
                                    break
                            if sent_ok:
                                last_key = key
                                last_sent_mono = time.monotonic()
                            else:
                                last_key = None
                                cached_packets = []
                    except OSError:
                        last_key = None
                        cached_packets = []
            if is_ram_style and last_sent_mono > 0.0:
                wait_s = max(
                    0.25,
                    min(2.0, RAM_CLOCK_KEEPALIVE_S - (time.monotonic() - last_sent_mono) + 0.05),
                )
            else:
                wait_s = 2.0
            stop.wait(wait_s)

    def _music_loop(self, stop: threading.Event) -> None:
        # One capture per worker: a lingering old worker can't kill the new one's audio.
        audio = AudioMonitorCapture()
        if not audio.start():
            self._set_error(f"Audio capture failed: {audio.error}")
            return

        link: HidrawLink | None = None
        need_header = True
        silent_ticks = 0
        last_silent = False
        frame_interval = 0.033  # ~30 FPS deadline-paced loop

        try:
            while self._running(stop):
                tick_start = time.monotonic()

                if link is None or link.failed:
                    if link is not None:
                        link.close()
                        link = None
                    node = discover_azoth()
                    if node.status != DeviceStatus.FOUND:
                        stop.wait(1.0)
                        continue
                    try:
                        link = HidrawLink(node.path, node.report_id, timeout_ms=200)
                        link.open()
                        need_header = True
                    except OSError:
                        link = None
                        stop.wait(1.0)
                        continue

                if need_header:
                    with device_lock():
                        reply = link.transact(
                            protocol.music_spectrum_start(self.state.music_style)
                        )
                    if not reply or protocol.is_rejected(reply):
                        stop.wait(0.5)
                        continue
                    need_header = False

                bands = audio.latest_bands()
                self.latest_spectrum = bands
                silent = not any(bands)
                if silent and last_silent:
                    silent_ticks += 1
                    if silent_ticks % 20 != 0:
                        stop.wait(frame_interval)
                        continue
                else:
                    if silent_ticks >= 80:
                        # Re-send spectrum header after >2s silence in case keyboard slept
                        need_header = True
                    silent_ticks = 0
                last_silent = silent

                # 0x67 0x02 (music_bands) is fire-and-forget on the Azoth — it does not
                # send an ACK report, so post() avoids a 200ms transact() timeout per frame.
                with device_lock():
                    ok = link.post(protocol.music_bands(bands))
                if not ok or link.failed:
                    link.close()
                    link = None
                    continue

                remaining = frame_interval - (time.monotonic() - tick_start)
                if remaining > 0.001:
                    stop.wait(remaining)
        finally:
            audio.stop()
            self.latest_spectrum = bytes(BAND_COUNT)
            if link is not None:
                link.close()
