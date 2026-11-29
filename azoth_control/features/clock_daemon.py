"""Headless systemd --user daemon that keeps the ROG Azoth OLED clock synced.

Runs without GTK or Adwaita, listens for system suspend/resume and GNOME
screen-unlock events, and pushes the current time immediately on wake,
unlock, clock-format change, USB reconnect, and every minute boundary.
"""

from __future__ import annotations

import datetime
import signal
import sys
import time

from gi.repository import Gio, GLib

from azoth_control.config import AppState, config_path
from azoth_control.device import protocol
from azoth_control.device.hidraw import (
    DeviceStatus,
    HidrawLink,
    device_lock,
    discover_azoth,
)
from azoth_control.features.oled_service import (
    RAM_CLOCK_KEEPALIVE_S,
    SystemClockFormat,
    build_clock_packets,
)


class ClockDaemon:
    """GLib main-loop daemon that syncs the Azoth OLED clock in the background."""

    def __init__(self) -> None:
        self._loop = GLib.MainLoop()
        self._state = AppState.load()
        self._state_mtime_ns: int = self._read_state_mtime()
        self._clock_format = SystemClockFormat(on_change=self._on_external_trigger)

        self._last_sent_key: tuple[int, int, int, int, int, bool, str] | None = None
        self._last_sent_mono: float = 0.0
        self._cached_packets: list[bytes] = []
        self._was_connected: bool = False
        self._force_refresh: bool = True
        self._consecutive_failures: int = 0
        self._sleeping: bool = False
        self._timer_id: int = 0
        self._subs: list[tuple[Gio.DBusConnection, int]] = []

    @staticmethod
    def _read_state_mtime() -> int:
        try:
            return config_path().stat().st_mtime_ns
        except OSError:
            return 0

    def _reload_state_if_changed(self) -> None:
        mtime = self._read_state_mtime()
        if mtime != self._state_mtime_ns:
            self._state_mtime_ns = mtime
            self._state = AppState.load()
            self._force_refresh = True

    def _effective_use_24h(self) -> bool:
        if self._state.clock_format == "24h":
            return True
        if self._state.clock_format == "12h":
            return False
        return self._clock_format.use_24h

    def _on_external_trigger(self) -> None:
        self._sleeping = False
        self._consecutive_failures = 0
        self._force_refresh = True
        self._tick()

    def _subscribe_dbus(self) -> None:
        try:
            sys_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            sub_sleep = sys_bus.signal_subscribe(
                "org.freedesktop.login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
                "/org/freedesktop/login1",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_prepare_for_sleep,
            )
            self._subs.append((sys_bus, sub_sleep))
        except GLib.Error:
            pass

        try:
            sess_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sub_screen = sess_bus.signal_subscribe(
                "org.gnome.ScreenSaver",
                "org.gnome.ScreenSaver",
                "ActiveChanged",
                "/org/gnome/ScreenSaver",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_screensaver_changed,
            )
            self._subs.append((sess_bus, sub_screen))
        except GLib.Error:
            pass

    def _on_prepare_for_sleep(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        _signal: str,
        params: GLib.Variant,
    ) -> None:
        going_to_sleep = bool(params.unpack()[0])
        if not going_to_sleep:
            # System just woke from suspend; USB HID may take a moment to settle.
            self._force_refresh = True
            GLib.timeout_add(600, self._delayed_wake_tick)

    def _on_screensaver_changed(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        _signal: str,
        params: GLib.Variant,
    ) -> None:
        active = bool(params.unpack()[0])
        if not active:
            self._sleeping = False
            self._consecutive_failures = 0
            self._force_refresh = True
            self._tick()

    def _delayed_wake_tick(self) -> bool:
        self._sleeping = False
        self._consecutive_failures = 0
        self._force_refresh = True
        self._tick()
        return False

    def _schedule_next(self) -> None:
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = 0
        now = datetime.datetime.now()
        ms_to_minute = (60 - now.second) * 1000 - (now.microsecond // 1000) + 150
        delay_ms = max(250, min(5000, ms_to_minute))
        if self._state.oled_on and self._state.oled_mode == "clock":
            if self._sleeping:
                delay_ms = 5000
            elif self._force_refresh and self._was_connected:
                if self._consecutive_failures <= 1:
                    delay_ms = min(delay_ms, 1000)
                else:
                    delay_ms = min(15000, 2000 * self._consecutive_failures)
            elif (
                self._state.clock_style != protocol.CLOCK_STYLE_FIRMWARE
                and self._last_sent_mono > 0.0
            ):
                rem_ms = (
                    int((RAM_CLOCK_KEEPALIVE_S - (time.monotonic() - self._last_sent_mono)) * 1000)
                    + 50
                )
                delay_ms = min(delay_ms, max(250, rem_ms))
        self._timer_id = GLib.timeout_add(delay_ms, self._on_timer)

    def _on_timer(self) -> bool:
        self._timer_id = 0
        self._tick()
        self._schedule_next()
        return False

    def _tick(self) -> None:
        self._reload_state_if_changed()
        if not (self._state.oled_on and self._state.oled_mode == "clock"):
            self._last_sent_key = None
            self._cached_packets = []
            return

        node = discover_azoth()
        if node.status != DeviceStatus.FOUND:
            self._was_connected = False
            self._consecutive_failures = 0
            self._sleeping = False
            return

        if not self._was_connected:
            self._force_refresh = True
        self._was_connected = True

        now = datetime.datetime.now()
        use_24h = self._effective_use_24h()
        style = self._state.clock_style
        key = (now.year, now.month, now.day, now.hour, now.minute, use_24h, style)
        is_ram_style = style != protocol.CLOCK_STYLE_FIRMWARE
        keepalive_due = is_ram_style and (
            time.monotonic() - self._last_sent_mono >= RAM_CLOCK_KEEPALIVE_S
        )
        if key == self._last_sent_key and not self._force_refresh and not keepalive_due:
            return

        if key == self._last_sent_key and self._cached_packets and not self._force_refresh:
            packets = self._cached_packets
        else:
            enter_mode = self._force_refresh
            packets = build_clock_packets(
                self._state,
                now,
                use_24h,
                chunk=node.oled_chunk_size,
                enter_mode=enter_mode,
            )
            self._cached_packets = (
                packets[1:] if (enter_mode and is_ram_style) else packets
            )

        with device_lock():
            try:
                with HidrawLink(node.path, node.report_id, timeout_ms=500) as link:
                    sent_ok = True
                    rejected = False
                    for pkt in packets:
                        reply = link.transact(pkt)
                        if not reply:
                            sent_ok = False
                            break
                        if protocol.is_rejected(reply):
                            sent_ok = False
                            rejected = True
                            break
                    if sent_ok:
                        self._last_sent_key = key
                        self._last_sent_mono = time.monotonic()
                        self._force_refresh = False
                        self._consecutive_failures = 0
                        self._sleeping = False
                    else:
                        self._consecutive_failures += 1
                        self._force_refresh = True
                        if node.is_receiver and rejected:
                            if not self._sleeping:
                                print(
                                    "azoth-clock: Keyboard asleep behind receiver; "
                                    "backing off to 5s wake checks",
                                    file=sys.stderr,
                                    flush=True,
                                )
                            self._sleeping = True
                        else:
                            self._sleeping = False
                            if self._consecutive_failures == 1:
                                print(
                                    "azoth-clock: HID clock write rejected or timed out; "
                                    "retrying with backoff",
                                    file=sys.stderr,
                                    flush=True,
                                )
            except OSError:
                self._was_connected = False
                self._force_refresh = True
                self._sleeping = False
                self._consecutive_failures += 1

    def _on_unix_signal(self) -> bool:
        self.stop()
        return GLib.SOURCE_REMOVE

    def stop(self) -> None:
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = 0
        for conn, sub_id in self._subs:
            try:
                conn.signal_unsubscribe(sub_id)
            except Exception:
                pass
        self._subs.clear()
        if self._loop.is_running():
            self._loop.quit()

    def run(self) -> int:
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._on_unix_signal)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._on_unix_signal)
        self._subscribe_dbus()
        self._tick()
        self._schedule_next()
        self._loop.run()
        return 0


def run_clock_daemon() -> int:
    """Entrypoint for `azoth-control --clock-daemon`."""
    return ClockDaemon().run()
