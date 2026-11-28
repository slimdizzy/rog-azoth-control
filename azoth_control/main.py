"""Application entrypoint for ROG Azoth Control (GTK4 GUI, CLI, and clock daemon)."""

from __future__ import annotations

import argparse
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gi.repository import Gio, GLib

from azoth_control import APP_ID, APP_NAME, APP_VERSION
from azoth_control.config import AppState
from azoth_control.device import protocol
from azoth_control.device.hidraw import DeviceStatus
from azoth_control.features.keymap_service import KeymapController
from azoth_control.features.knob_service import KnobController
from azoth_control.features.lighting_service import LightingController, resolve_effect
from azoth_control.features.oled_service import OledController
from azoth_control.features.power_service import PowerController

# GApplication exports its actions at the app ID turned into a path.
APP_OBJECT_PATH = "/" + APP_ID.replace(".", "/").replace("-", "_")


def _build_application_class():
    """Import GTK4/Libadwaita lazily so CLI and --clock-daemon stay headless."""
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw  # noqa: E402

    from azoth_control.ui.tray import TrayIndicator  # noqa: E402
    from azoth_control.ui.window import AzothWindow  # noqa: E402

    class AzothApplication(Adw.Application):
        """Single-instance GTK4/Libadwaita app with persistent tray support."""

        def __init__(self, start_minimized: bool = False) -> None:
            super().__init__(
                application_id=APP_ID,
                flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
            )
            self._start_minimized = start_minimized
            # Created in do_startup, which only runs in the primary instance; a second
            # launch just forwards "activate" and must not touch the keyboard.
            self._state: AppState | None = None
            self._controller: OledController | None = None
            self._lighting: LightingController | None = None
            self._keymap: KeymapController | None = None
            self._knob: KnobController | None = None
            self._power: PowerController | None = None
            self._jobs: ThreadPoolExecutor | None = None
            self._window: AzothWindow | None = None
            self._tray: TrayIndicator | None = None
            self._poll_id: int = 0
            self._held: bool = False

        def do_startup(self) -> None:
            Adw.Application.do_startup(self)
            # Keep application alive even when window is hidden to system tray.
            self.hold()
            self._held = True

            self._state = AppState.load()
            self._controller = OledController(self._state)
            self._lighting = LightingController(self._state, self._controller)
            self._keymap = KeymapController(self._state, self._controller)
            self._knob = KnobController(self._state, self._controller)
            self._power = PowerController(self._state, self._controller)
            # One worker keeps tray/CLI commands in the order they were issued.
            self._jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="azoth-job")
            self._controller.add_listener(self._schedule_ui_sync)
            self._install_actions()

            ctrl = self._controller
            lighting = self._lighting
            self._tray = TrayIndicator(
                on_toggle_window=self._toggle_window,
                on_select_preset=lambda idx: self._run_job(ctrl.select_preset, idx),
                on_select_clock=lambda: self._run_job(ctrl.start_clock),
                on_select_music=lambda: self._run_job(ctrl.start_music),
                on_toggle_power=lambda on: self._run_job(ctrl.set_power, on),
                on_toggle_rgb=lambda on: self._run_job(lighting.set_power, on),
                on_quit=self.quit_app,
                get_state=self._tray_state_dict,
            )
            self._tray.start()

            # Initial hardware probe (also resumes a saved clock/music mode) and a
            # periodic reconnect check every 3 seconds.
            threading.Thread(target=ctrl.refresh_device, daemon=True).start()
            self._poll_id = GLib.timeout_add_seconds(3, self._on_poll_timer)

        def _run_job(self, fn, *args) -> None:
            if self._jobs is not None:
                self._jobs.submit(fn, *args)

        def _install_actions(self) -> None:
            """D-Bus actions so `azoth-control --preset 3` etc. drive this instance."""
            ctrl = self._controller
            lighting = self._lighting
            power = self._power
            assert ctrl is not None and lighting is not None and power is not None
            handlers = {
                "preset": ("i", lambda v: self._run_job(ctrl.select_preset, max(1, min(protocol.OLED_PRESET_COUNT, v)) - 1)),
                "brightness": ("i", lambda v: self._run_job(ctrl.set_brightness, v)),
                "power": ("b", lambda v: self._run_job(ctrl.set_power, v)),
                "image": ("s", lambda v: self._run_job(ctrl.upload_image, v)),
                "rgb-power": ("b", lambda v: self._run_job(lighting.set_power, v)),
                "rgb-effect": ("i", lambda v: self._run_job(lighting.set_effect, v)),
                "rgb-brightness": ("i", lambda v: self._run_job(lighting.set_brightness, v)),
                "rgb-color": ("s", lambda v: self._run_job(lighting.set_color1, v)),
                "profile": ("i", lambda v: self._run_job(power.set_profile, v)),
            }
            for name, (vtype, handler) in handlers.items():
                action = Gio.SimpleAction.new(name, GLib.VariantType.new(vtype))
                action.connect("activate", lambda _a, param, h=handler: h(param.unpack()))
                self.add_action(action)

        def _on_poll_timer(self) -> bool:
            if self._controller is not None:
                threading.Thread(target=self._controller.refresh_device, daemon=True).start()
            return True

        def do_activate(self) -> None:
            assert (
                self._controller is not None
                and self._lighting is not None
                and self._keymap is not None
                and self._knob is not None
                and self._power is not None
                and self._state is not None
            )
            first_creation = self._window is None
            if self._window is None:
                self._window = AzothWindow(
                    app=self,
                    controller=self._controller,
                    lighting_controller=self._lighting,
                    keymap_controller=self._keymap,
                    knob_controller=self._knob,
                    power_controller=self._power,
                    on_quit_requested=self.quit_app,
                    on_visibility_changed=self._notify_tray,
                )

            if first_creation and (self._start_minimized or self._state.start_minimized):
                self._window.set_visible(False)
                self._notify_tray()
            else:
                self._window.show_from_tray()

        def _toggle_window(self) -> None:
            if self._window is None:
                self.activate()
                return
            if self._window.get_visible():
                self._window.hide_to_tray()
            else:
                self._window.show_from_tray()

        def _schedule_ui_sync(self) -> None:
            GLib.idle_add(self._sync_ui)

        def _sync_ui(self) -> bool:
            if self._window is not None:
                self._window.sync_from_controller()
            self._notify_tray()
            return False

        def _notify_tray(self) -> None:
            if self._tray is not None:
                self._tray.notify_changed()

        def _tray_state_dict(self) -> dict:
            assert self._controller is not None
            snap = self._controller.snapshot
            st = self._controller.state
            connected = snap.node.status == DeviceStatus.FOUND
            if not connected:
                status_text = (
                    "Permission needed (udev rule)"
                    if snap.node.status == DeviceStatus.NO_PERMISSION
                    else "Keyboard disconnected"
                )
            elif not st.oled_on:
                status_text = "OLED Off"
            elif st.oled_mode == "preset":
                status_text = f"OLED: Animation {st.oled_preset + 1}"
            elif st.oled_mode == "clock":
                status_text = "OLED: Live Clock"
            elif st.oled_mode == "music":
                status_text = "OLED: Audio Visualizer"
            else:
                status_text = "OLED: Custom Image"

            return {
                "window_visible": bool(self._window and self._window.get_visible()),
                "connected": connected,
                "oled_on": st.oled_on,
                "rgb_on": st.rgb_on,
                "oled_mode": st.oled_mode,
                "oled_preset": st.oled_preset,
                "status_text": status_text,
            }

        def quit_app(self) -> None:
            if self._poll_id:
                GLib.source_remove(self._poll_id)
                self._poll_id = 0
            if self._jobs is not None:
                self._jobs.shutdown(wait=False, cancel_futures=True)
                self._jobs = None
            if self._controller is not None:
                self._controller.shutdown()
            if self._tray is not None:
                self._tray.stop()
            if self._window is not None:
                self._window.cleanup()
                self._window.destroy()
                self._window = None
            if self._held:
                self._held = False
                self.release()
            self.quit()

    return AzothApplication


def __getattr__(name: str):
    if name == "AzothApplication":
        cls = _build_application_class()
        globals()["AzothApplication"] = cls
        return cls
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _forward_to_running_instance(args: argparse.Namespace) -> bool:
    """Send CLI commands to the tray app if it's running; return True if handled."""
    try:
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = conn.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (APP_ID,)),
            GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
        if not reply.unpack()[0]:
            return False
    except GLib.Error:
        return False

    calls: list[tuple[str, GLib.Variant]] = []
    if args.power is not None:
        calls.append(("power", GLib.Variant("b", args.power == "on")))
    if args.brightness is not None:
        calls.append(("brightness", GLib.Variant("i", max(0, min(100, args.brightness)))))
    if args.preset is not None:
        calls.append(("preset", GLib.Variant("i", args.preset)))
    if args.image is not None:
        image = Path(args.image).expanduser().resolve()
        if not image.is_file():
            print(f"No such file: {image}", file=sys.stderr)
            return True
        calls.append(("image", GLib.Variant("s", str(image))))
    if args.rgb_power == "on":
        calls.append(("rgb-power", GLib.Variant("b", True)))
    if args.rgb_effect is not None:
        eff = resolve_effect(args.rgb_effect)
        if eff is None:
            print(f"Unknown RGB effect: {args.rgb_effect}", file=sys.stderr)
            return True
        calls.append(("rgb-effect", GLib.Variant("i", eff)))
    if args.rgb_brightness is not None:
        calls.append(("rgb-brightness", GLib.Variant("i", max(0, min(100, args.rgb_brightness)))))
    if args.rgb_color is not None:
        norm = _normalize_hex_arg(args.rgb_color)
        if norm is None:
            print(f"Invalid hex color (expected #RRGGBB): {args.rgb_color}", file=sys.stderr)
            return True
        calls.append(("rgb-color", GLib.Variant("s", norm)))
    if args.rgb_power == "off":
        calls.append(("rgb-power", GLib.Variant("b", False)))
    if args.profile is not None:
        calls.append(("profile", GLib.Variant("i", args.profile)))

    for name, param in calls:
        try:
            conn.call_sync(
                APP_ID,
                APP_OBJECT_PATH,
                "org.gtk.Actions",
                "Activate",
                GLib.Variant("(sava{sv})", (name, [param], {})),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
        except GLib.Error as exc:
            print(
                f"Running instance didn't accept '{name}' ({exc.message}); "
                "sending directly.",
                file=sys.stderr,
            )
            return False
    print("Sent to the running ROG Azoth Control.")
    return True


def _normalize_hex_arg(raw: str) -> str | None:
    s = (raw or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        int(s, 16)
    except ValueError:
        return None
    return "#" + s.lower()


def _run_cli(args: argparse.Namespace) -> int:
    state = AppState.load()
    # auto_resume=False: a one-shot command must never start clock/music streaming.
    ctrl = OledController(state, auto_resume=False)
    snap = ctrl.refresh_device()

    if args.status:
        print(f"Status:     {snap.node.status.value}")
        print(f"Connection: {snap.node.connection_label}")
        if snap.node.path:
            print(f"HID node:   {snap.node.path} (report_id={snap.node.report_id})")
        if snap.firmware:
            print(f"Firmware:   {snap.firmware}")
        if snap.battery is not None:
            print(f"Battery:    {snap.battery}%")
        if snap.last_error:
            print(f"Note:       {snap.last_error}")
        return 0 if snap.node.status == DeviceStatus.FOUND else 1

    if _forward_to_running_instance(args):
        return 0

    lighting = LightingController(state, ctrl)
    power = PowerController(state, ctrl)
    ok = True
    if args.power is not None:
        ok = ctrl.set_power(args.power == "on") and ok
    if args.brightness is not None:
        ok = ctrl.set_brightness(args.brightness) and ok
    if args.preset is not None:
        ok = ctrl.select_preset(args.preset - 1) and ok
    if args.image is not None:
        ok = ctrl.upload_image(args.image) and ok

    if args.rgb_power == "on":
        ok = lighting.set_power(True) and ok
    if args.rgb_effect is not None:
        eff = resolve_effect(args.rgb_effect)
        if eff is None:
            print(f"Unknown RGB effect: {args.rgb_effect}", file=sys.stderr)
            ctrl.shutdown()
            return 2
        ok = lighting.set_effect(eff) and ok
    if args.rgb_brightness is not None:
        ok = lighting.set_brightness(args.rgb_brightness) and ok
    if args.rgb_color is not None:
        norm = _normalize_hex_arg(args.rgb_color)
        if norm is None:
            print(f"Invalid hex color (expected #RRGGBB): {args.rgb_color}", file=sys.stderr)
            ctrl.shutdown()
            return 2
        ok = lighting.set_color1(norm) and ok
    if args.rgb_power == "off":
        ok = lighting.set_power(False) and ok
    if args.profile is not None:
        ok = power.set_profile(args.profile) and ok

    if not ok and ctrl.snapshot.last_error:
        print(ctrl.snapshot.last_error, file=sys.stderr)
    ctrl.shutdown()
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="azoth-control",
        description=f"{APP_NAME} v{APP_VERSION} — ASUS ROG Azoth Control Center",
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start hidden in the Ubuntu system tray",
    )
    parser.add_argument(
        "--clock-daemon",
        action="store_true",
        help="Run headless OLED clock sync daemon (used by systemd azoth-clock.service)",
    )
    parser.add_argument("--status", action="store_true", help="Print keyboard connection status and exit")
    parser.add_argument(
        "--preset",
        type=int,
        choices=range(1, protocol.OLED_PRESET_COUNT + 1),
        metavar=f"1-{protocol.OLED_PRESET_COUNT}",
        help=f"Select built-in OLED animation (1-{protocol.OLED_PRESET_COUNT})",
    )
    parser.add_argument(
        "--brightness", type=int, metavar="0-100", help="Set OLED brightness percentage (0-100)"
    )
    parser.add_argument("--power", choices=("on", "off"), help="Turn OLED display on or off")
    parser.add_argument("--image", metavar="FILE", help="Upload a custom PNG/JPEG/GIF to the OLED")
    parser.add_argument("--rgb-power", choices=("on", "off"), help="Turn RGB backlighting on or off")
    parser.add_argument(
        "--rgb-effect",
        metavar="EFFECT",
        help="Select RGB effect (0-9 or name, e.g. static, breathing, rainbow, ripple)",
    )
    parser.add_argument(
        "--rgb-brightness", type=int, metavar="0-100", help="Set RGB brightness percentage (0-100)"
    )
    parser.add_argument("--rgb-color", metavar="#RRGGBB", help="Set primary RGB color (e.g. #ff2e63)")
    parser.add_argument(
        "--profile",
        type=int,
        choices=range(1, 7),
        metavar="1-6",
        help="Switch active onboard profile (1-5, or 6 for default)",
    )

    args, gtk_args = parser.parse_known_args(argv)
    if args.clock_daemon:
        from azoth_control.features.clock_daemon import run_clock_daemon

        return run_clock_daemon()

    if args.status or any(
        v is not None
        for v in (
            args.preset,
            args.brightness,
            args.power,
            args.image,
            args.rgb_power,
            args.rgb_effect,
            args.rgb_brightness,
            args.rgb_color,
            args.profile,
        )
    ):
        return _run_cli(args)

    app_cls = __getattr__("AzothApplication")
    app = app_cls(start_minimized=args.minimized)
    return app.run([sys.argv[0], *gtk_args])


if __name__ == "__main__":
    raise SystemExit(main())
