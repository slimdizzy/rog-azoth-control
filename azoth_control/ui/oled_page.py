"""GTK4 / Libadwaita OLED Display control page with live 208x64 preview."""

from __future__ import annotations

import datetime
import math
import os
import shutil
import threading
import time
from pathlib import Path

import cairo
from gi.repository import Adw, Gio, GLib, Gtk

from azoth_control import APP_ID
from azoth_control.device.hidraw import DeviceStatus
from azoth_control.device import protocol
from azoth_control.features.clock_renderer import render_clock_frame
from azoth_control.features.oled_image import decode_frame_rgba
from azoth_control.features.oled_service import OledController
from azoth_control.features.spectrum import BAND_COUNT


def _autostart_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "autostart" / f"{APP_ID}.desktop"


def _is_autostart_enabled() -> bool:
    return _autostart_path().is_file()


def _set_autostart_enabled(enabled: bool) -> None:
    target = _autostart_path()
    if not enabled:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return

    system_share = Path("/usr/share/rog-azoth-control")
    local_bin = Path.home() / ".local" / "bin" / "azoth-control"
    if Path(__file__).resolve().is_relative_to(system_share) and Path("/usr/bin/azoth-control").exists():
        exec_bin = Path("/usr/bin/azoth-control")
    elif local_bin.exists():
        exec_bin = local_bin
    else:
        exec_bin = Path(shutil.which("azoth-control") or "/usr/bin/azoth-control")

    desktop_candidates = (
        Path.home() / ".local" / "share" / "applications" / f"{APP_ID}.desktop",
        Path("/usr/share/applications") / f"{APP_ID}.desktop",
        Path(__file__).resolve().parents[2] / "data" / f"{APP_ID}.desktop",
    )
    desktop_src = next((p for p in desktop_candidates if p.is_file()), desktop_candidates[-1])

    lines: list[str] = []
    if desktop_src.is_file():
        for line in desktop_src.read_text(encoding="utf-8").splitlines():
            if line.startswith("Exec="):
                lines.append(f"Exec={exec_bin} --minimized")
            else:
                lines.append(line)
    else:
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            "Name=ROG Azoth Control",
            f"Exec={exec_bin} --minimized",
            f"Icon={APP_ID}",
            "Terminal=false",
        ]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


class OledPreviewWidget(Gtk.DrawingArea):
    """Crisp 208x64 OLED panel preview rendered with Cairo."""

    def __init__(self, controller: OledController) -> None:
        super().__init__()
        self._controller = controller
        self._frame_idx = 0
        self._last_frame_switch = time.monotonic()
        self._cached_surface: cairo.ImageSurface | None = None
        self._cached_frame_bytes: bytes | None = None
        self._cached_clock_key: tuple | None = None
        self._cached_clock_frame: bytes | None = None
        self._last_drawn_key: object = None

        self.set_content_width(protocol.OLED_WIDTH * 2 + 16)
        self.set_content_height(protocol.OLED_HEIGHT * 2 + 16)
        self.set_hexpand(True)
        self.set_vexpand(False)
        self.set_draw_func(self._on_draw)

        self._tick_id = GLib.timeout_add(33, self._on_tick)

    def stop(self) -> None:
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = 0

    def invalidate(self) -> None:
        self._last_drawn_key = None
        if self.get_mapped():
            self.queue_draw()

    def _static_draw_key(self) -> object | None:
        st = self._controller.state
        if not st.oled_on:
            return ("off",)
        if st.oled_mode == "clock":
            now = datetime.datetime.now()
            return (
                "clock",
                now.year,
                now.month,
                now.day,
                now.hour,
                now.minute,
                self._controller.effective_use_24h(),
                st.clock_style,
                st.oled_brightness,
            )
        if st.oled_mode == "image":
            anim = self._controller.current_animation
            if anim is not None and len(anim.frames) > 1:
                return None
            return ("image", st.oled_brightness, st.oled_image_path, anim is not None)
        return None

    def _on_tick(self) -> bool:
        if not self.get_mapped():
            return True
        root = self.get_root()
        if root is None or not root.is_visible():
            return True
        static_key = self._static_draw_key()
        if static_key is None or static_key != self._last_drawn_key:
            self.queue_draw()
        return True

    def _surface_for_frame(self, frame: bytes) -> cairo.ImageSurface:
        if self._cached_frame_bytes is frame and self._cached_surface is not None:
            return self._cached_surface
        rgba = decode_frame_rgba(frame)
        # Cairo ARGB32 on little-endian is BGRA in memory; since R==G==B (grayscale), RGBA == BGRA!
        buf = bytearray(rgba)
        surf = cairo.ImageSurface.create_for_data(
            buf,
            cairo.FORMAT_ARGB32,
            protocol.OLED_WIDTH,
            protocol.OLED_HEIGHT,
            protocol.OLED_WIDTH * 4,
        )
        # Keep buffer alive on the surface wrapper
        self._cached_buf = buf
        self._cached_surface = surf
        self._cached_frame_bytes = frame
        return surf

    def _on_draw(
        self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int
    ) -> None:
        # Compute exact integer scale so 208x64 pixels map crisply without resampling blur
        pad = 8
        avail_w = max(protocol.OLED_WIDTH, width - pad * 2)
        avail_h = max(protocol.OLED_HEIGHT, height - pad * 2)
        scale = max(1, min(avail_w // protocol.OLED_WIDTH, avail_h // protocol.OLED_HEIGHT))
        draw_w = protocol.OLED_WIDTH * scale
        draw_h = protocol.OLED_HEIGHT * scale
        x0 = (width - draw_w) // 2
        y0 = (height - draw_h) // 2

        # Bezel background
        radius = 12.0
        bx, by, bw, bh = x0 - 6, y0 - 6, draw_w + 12, draw_h + 12
        self._rounded_rect(cr, bx, by, bw, bh, radius)
        cr.set_source_rgb(0.06, 0.06, 0.08)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.14)
        cr.set_line_width(1.5)
        cr.stroke()

        # Clip to OLED active area
        cr.save()
        self._rounded_rect(cr, x0, y0, draw_w, draw_h, 6.0)
        cr.clip()
        cr.set_source_rgb(0.0, 0.0, 0.0)
        cr.paint()

        state = self._controller.state
        brightness = max(0.18, state.oled_brightness / 100.0) if state.oled_on else 0.0

        if not state.oled_on:
            self._draw_centered_text(cr, x0, y0, draw_w, draw_h, "OLED OFF", 0.35, 16)
        elif state.oled_mode == "preset":
            self._draw_preset_preview(cr, x0, y0, draw_w, draw_h, state.oled_preset, brightness)
        elif state.oled_mode == "clock":
            self._draw_clock_preview(cr, x0, y0, draw_w, draw_h, brightness)
        elif state.oled_mode == "music":
            self._draw_music_preview(cr, x0, y0, draw_w, draw_h, state.music_style, brightness)
        elif state.oled_mode == "image":
            self._draw_image_preview(cr, x0, y0, draw_w, draw_h, brightness)

        self._last_drawn_key = self._static_draw_key()
        cr.restore()

    @staticmethod
    def _rounded_rect(
        cr: cairo.Context, x: float, y: float, w: float, h: float, r: float
    ) -> None:
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    @staticmethod
    def _draw_centered_text(
        cr: cairo.Context,
        x0: float,
        y0: float,
        w: float,
        h: float,
        text: str,
        alpha: float,
        size: float,
        y_offset: float = 0.0,
    ) -> None:
        cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(size)
        ext = cr.text_extents(text)
        tx = x0 + (w - ext.width) / 2.0 - ext.x_bearing
        ty = y0 + (h - ext.height) / 2.0 - ext.y_bearing + y_offset
        cr.set_source_rgba(0.95, 0.97, 1.0, alpha)
        cr.move_to(tx, ty)
        cr.show_text(text)

    def _draw_preset_preview(
        self,
        cr: cairo.Context,
        x0: float,
        y0: float,
        w: float,
        h: float,
        preset: int,
        brightness: float,
    ) -> None:
        t = time.monotonic()
        # Subtle animated wave in background to convey active built-in animation
        cr.set_line_width(1.6)
        cr.set_source_rgba(0.85, 0.92, 1.0, 0.25 * brightness)
        steps = 48
        for i in range(steps + 1):
            frac = i / steps
            px = x0 + frac * w
            phase = t * (2.0 + preset * 0.4) + frac * (4.0 + preset * 1.1)
            py = y0 + h * 0.5 + math.sin(phase) * (h * 0.26) * math.cos(frac * math.pi - math.pi / 2)
            if i == 0:
                cr.move_to(px, py)
            else:
                cr.line_to(px, py)
        cr.stroke()

        self._draw_centered_text(
            cr, x0, y0, w, h, f"BUILT-IN ANIMATION {preset + 1}", 0.95 * brightness, 15, -6
        )
        self._draw_centered_text(
            cr, x0, y0, w, h, "Rendered by keyboard firmware", 0.55 * brightness, 11, 16
        )

    def _draw_clock_preview(
        self,
        cr: cairo.Context,
        x0: float,
        y0: float,
        w: float,
        h: float,
        brightness: float,
    ) -> None:
        now = datetime.datetime.now()
        use_24h = self._controller.effective_use_24h()
        style = self._controller.state.clock_style

        if style != protocol.CLOCK_STYLE_FIRMWARE:
            cache_key = (now.year, now.month, now.day, now.hour, now.minute, use_24h, style)
            if cache_key != self._cached_clock_key or self._cached_clock_frame is None:
                self._cached_clock_frame = render_clock_frame(style, now, use_24h=use_24h)
                self._cached_clock_key = cache_key
            surf = self._surface_for_frame(self._cached_clock_frame)
            cr.save()
            cr.translate(x0, y0)
            cr.scale(w / protocol.OLED_WIDTH, h / protocol.OLED_HEIGHT)
            cr.set_source_surface(surf, 0, 0)
            cr.get_source().set_filter(cairo.FILTER_NEAREST)
            cr.paint_with_alpha(brightness)
            cr.restore()
            return

        if use_24h:
            time_str = now.strftime("%H:%M")
            size = 28
        else:
            time_str = now.strftime("%-I:%M %p")
            size = 24
        self._draw_centered_text(
            cr, x0, y0, w, h, time_str, 0.95 * brightness, size, -12
        )
        self._draw_centered_text(
            cr, x0, y0, w, h, "Rendered by keyboard firmware", 0.55 * brightness, 11, 18
        )

    def _draw_music_preview(
        self,
        cr: cairo.Context,
        x0: float,
        y0: float,
        w: float,
        h: float,
        style: int,
        brightness: float,
    ) -> None:
        bands = self._controller.latest_spectrum
        has_signal = any(bands)
        t = time.monotonic()
        bar_slot = w / BAND_COUNT
        bar_w = max(2.0, bar_slot * 0.72)

        if style == protocol.MUSIC_STYLE_LINE:
            cr.set_source_rgba(0.95, 0.97, 1.0, 0.92 * brightness)
            cr.set_line_width(2.2)
            for i in range(BAND_COUNT):
                level = (
                    bands[i] / 255.0
                    if has_signal
                    else 0.08 + 0.06 * abs(math.sin(t * 2.2 + i * 0.45))
                )
                px = x0 + (i + 0.5) * bar_slot
                py = y0 + h - 6 - level * (h - 14)
                if i == 0:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)
            cr.stroke()
            return

        cr.set_source_rgba(0.95, 0.97, 1.0, 0.9 * brightness)
        for i in range(BAND_COUNT):
            level = (
                bands[i] / 255.0
                if has_signal
                else 0.06 + 0.05 * abs(math.sin(t * 2.0 + i * 0.4))
            )
            bh = max(2.0, level * (h - 12))
            bx = x0 + i * bar_slot + (bar_slot - bar_w) / 2.0
            if style == protocol.MUSIC_STYLE_MIRRORED:
                by = y0 + (h - bh) / 2.0
            else:
                by = y0 + h - bh - 4
            cr.rectangle(bx, by, bar_w, bh)
        cr.fill()

    def _draw_image_preview(
        self,
        cr: cairo.Context,
        x0: float,
        y0: float,
        w: float,
        h: float,
        brightness: float,
    ) -> None:
        anim = self._controller.current_animation
        if not anim or not anim.frames:
            self._draw_centered_text(cr, x0, y0, w, h, "NO IMAGE SELECTED", 0.55, 13)
            return

        if len(anim.frames) > 1:
            now = time.monotonic()
            delay_s = max(0.02, anim.delays_ms[self._frame_idx % len(anim.delays_ms)] / 1000.0)
            if now - self._last_frame_switch >= delay_s:
                self._frame_idx = (self._frame_idx + 1) % len(anim.frames)
                self._last_frame_switch = now
        else:
            self._frame_idx = 0

        surf = self._surface_for_frame(anim.frames[self._frame_idx])
        cr.save()
        cr.translate(x0, y0)
        cr.scale(w / protocol.OLED_WIDTH, h / protocol.OLED_HEIGHT)
        cr.set_source_surface(surf, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint_with_alpha(brightness)
        cr.restore()


class OledPage(Gtk.ScrolledWindow):
    """Main OLED Display configuration page."""

    def __init__(self, controller: OledController, parent_window: Gtk.Window) -> None:
        super().__init__()
        self._controller = controller
        self._parent_window = parent_window
        self._syncing = False
        self._brightness_debounce_id = 0

        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=520)
        clamp.set_margin_top(18)
        clamp.set_margin_bottom(24)
        clamp.set_margin_start(18)
        clamp.set_margin_end(18)
        self.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clamp.set_child(root)

        # ---- Live Preview Section ----
        preview_group = Adw.PreferencesGroup(
            title="OLED Preview",
            description="208 × 64 monochrome panel",
        )
        self._preview = OledPreviewWidget(controller)
        preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        preview_box.append(self._preview)

        self._upload_progress = Gtk.ProgressBar(show_text=True)
        self._upload_progress.set_visible(False)
        preview_box.append(self._upload_progress)

        self._error_label = Gtk.Label(xalign=0.0, wrap=True)
        self._error_label.add_css_class("error")
        self._error_label.set_visible(False)
        preview_box.append(self._error_label)

        preview_group.add(preview_box)
        root.append(preview_group)

        # ---- Display Controls (Power & Brightness) ----
        display_group = Adw.PreferencesGroup(title="Display")

        self._power_row = Adw.SwitchRow(
            title="OLED Display",
            subtitle="Turn the keyboard screen on or off",
        )
        self._power_row.connect("notify::active", self._on_power_toggled)
        display_group.add(self._power_row)

        self._brightness_row = Adw.ActionRow(
            title="Brightness",
            subtitle="Saved to keyboard onboard memory",
        )
        self._brightness_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 5
        )
        self._brightness_scale.set_size_request(210, -1)
        self._brightness_scale.set_draw_value(True)
        self._brightness_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self._brightness_scale.set_digits(0)
        self._brightness_scale.connect("value-changed", self._on_brightness_changed)
        self._brightness_row.add_suffix(self._brightness_scale)
        display_group.add(self._brightness_row)

        root.append(display_group)

        # ---- Built-in Firmware Visualizations (Presets 1-5) ----
        presets_group = Adw.PreferencesGroup(
            title="Built-in Animations",
            description="Stored directly in keyboard firmware — persist across reboots with no background process",
        )
        preset_grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self._preset_buttons: list[Gtk.ToggleButton] = []
        for idx in range(protocol.OLED_PRESET_COUNT):
            btn = Gtk.ToggleButton(label=f"Animation {idx + 1}")
            btn.add_css_class("pill")
            btn.set_size_request(-1, 42)
            btn.connect("toggled", self._on_preset_toggled, idx)
            preset_grid.attach(btn, idx, 0, 1, 1)
            self._preset_buttons.append(btn)
        presets_group.add(preset_grid)
        root.append(presets_group)

        # ---- Live Visualizations (Clock & Audio Spectrum) ----
        live_group = Adw.PreferencesGroup(
            title="Live Visualizations",
            description="Streamed while ROG Azoth Control runs in your system tray",
        )

        self._clock_row = Adw.ActionRow(
            title="Digital Clock",
            subtitle="Follows your system 12-hour (AM/PM) or 24-hour clock format",
        )
        clock_controls = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._clock_fmt_dropdown = Gtk.DropDown.new_from_strings(["System", "12-hour", "24-hour"])
        self._clock_fmt_dropdown.connect("notify::selected", self._on_clock_format_changed)
        clock_controls.append(self._clock_fmt_dropdown)

        self._clock_btn = Gtk.ToggleButton(label="Use Clock")
        self._clock_btn.connect("toggled", self._on_clock_toggled)
        clock_controls.append(self._clock_btn)
        self._clock_row.add_suffix(clock_controls)
        live_group.add(self._clock_row)

        self._clock_style_row = Adw.ComboRow(
            title="Clock Style",
            subtitle="Custom styles render in RAM with zero flash wear",
        )
        self._clock_style_row.set_model(
            Gtk.StringList.new([label for _, label in protocol.CLOCK_STYLES])
        )
        self._clock_style_row.connect("notify::selected", self._on_clock_style_changed)
        live_group.add(self._clock_style_row)

        self._music_row = Adw.ActionRow(
            title="Audio Visualizer",
            subtitle="26-band live spectrum from PipeWire desktop audio",
        )
        music_controls = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._music_style_buttons: dict[int, Gtk.ToggleButton] = {}
        for style_id, style_name in protocol.MUSIC_STYLES:
            sbtn = Gtk.ToggleButton(label=style_name)
            sbtn.connect("toggled", self._on_music_style_toggled, style_id)
            music_controls.append(sbtn)
            self._music_style_buttons[style_id] = sbtn
        self._music_row.add_suffix(music_controls)
        live_group.add(self._music_row)

        root.append(live_group)

        # ---- Custom Image / Animated GIF ----
        image_group = Adw.PreferencesGroup(
            title="Custom Image or GIF",
            description="Auto-scaled to 208×64 with 4-bit Bayer dithering and saved to keyboard memory",
        )
        self._image_row = Adw.ActionRow(
            title="Upload Picture or GIF",
            subtitle="PNG, JPEG, GIF, WebP, or BMP (up to 32 frames)",
        )
        self._choose_img_btn = Gtk.Button(label="Choose File…")
        self._choose_img_btn.add_css_class("suggested-action")
        self._choose_img_btn.set_valign(Gtk.Align.CENTER)
        self._choose_img_btn.connect("clicked", self._on_choose_image_clicked)
        self._image_row.add_suffix(self._choose_img_btn)
        image_group.add(self._image_row)
        root.append(image_group)

        # ---- App Behavior ----
        app_group = Adw.PreferencesGroup(
            title="Tray Behavior",
            description="Clock sync runs via systemd even when this window is closed",
        )
        self._tray_row = Adw.SwitchRow(
            title="Keep Running in System Tray",
            subtitle="Closing or minimizing hides the window to Ubuntu's top bar",
        )
        self._tray_row.connect("notify::active", self._on_tray_pref_toggled)
        app_group.add(self._tray_row)

        self._autostart_row = Adw.SwitchRow(
            title="Start Minimized at Login",
            subtitle="Launch the tray icon automatically when you log in",
        )
        self._autostart_row.connect("notify::active", self._on_autostart_toggled)
        app_group.add(self._autostart_row)
        root.append(app_group)

        self.sync_from_controller()

    def cleanup(self) -> None:
        self._preview.stop()
        if self._brightness_debounce_id:
            GLib.source_remove(self._brightness_debounce_id)
            self._brightness_debounce_id = 0

    def sync_from_controller(self) -> None:
        self._syncing = True
        try:
            st = self._controller.state
            snap = self._controller.snapshot
            connected = snap.node.status == DeviceStatus.FOUND
            busy = snap.uploading

            self._power_row.set_active(st.oled_on)
            self._power_row.set_sensitive(connected and not busy)

            # Don't yank the slider back while the user is still dragging it.
            if (
                self._brightness_debounce_id == 0
                and int(round(self._brightness_scale.get_value())) != st.oled_brightness
            ):
                self._brightness_scale.set_value(st.oled_brightness)
            self._brightness_scale.set_sensitive(connected and not busy)

            for idx, btn in enumerate(self._preset_buttons):
                active = st.oled_on and st.oled_mode == "preset" and st.oled_preset == idx
                btn.set_active(active)
                btn.set_sensitive(connected and not busy)

            self._clock_btn.set_active(st.oled_on and st.oled_mode == "clock")
            self._clock_btn.set_sensitive(connected and not busy)
            fmt_idx = {"system": 0, "12h": 1, "24h": 2}.get(st.clock_format, 0)
            if self._clock_fmt_dropdown.get_selected() != fmt_idx:
                self._clock_fmt_dropdown.set_selected(fmt_idx)
            self._clock_fmt_dropdown.set_sensitive(connected and not busy)
            style_idx = (
                protocol.CLOCK_STYLE_IDS.index(st.clock_style)
                if st.clock_style in protocol.CLOCK_STYLE_IDS
                else 0
            )
            if self._clock_style_row.get_selected() != style_idx:
                self._clock_style_row.set_selected(style_idx)
            self._clock_style_row.set_sensitive(connected and not busy)

            for style_id, sbtn in self._music_style_buttons.items():
                sbtn.set_active(
                    st.oled_on and st.oled_mode == "music" and st.music_style == style_id
                )
                sbtn.set_sensitive(connected and not busy)

            self._choose_img_btn.set_sensitive(connected and not busy)
            if st.oled_image_path:
                self._image_row.set_subtitle(Path(st.oled_image_path).name)
            else:
                self._image_row.set_subtitle("PNG, JPEG, GIF, WebP, or BMP (up to 32 frames)")

            self._tray_row.set_active(st.close_to_tray)
            self._autostart_row.set_active(_is_autostart_enabled())

            self._upload_progress.set_visible(busy)
            if busy:
                self._upload_progress.set_fraction(snap.upload_progress)
                self._upload_progress.set_text(
                    f"Uploading to OLED… {int(snap.upload_progress * 100)}%"
                )

            if snap.last_error and snap.node.status != DeviceStatus.NO_PERMISSION:
                self._error_label.set_text(snap.last_error)
                self._error_label.set_visible(True)
            else:
                self._error_label.set_visible(False)
            self._preview.invalidate()
        finally:
            self._syncing = False

    # ------------------------------------------------------------------
    # Handlers (run HID calls off the GTK main thread)
    # ------------------------------------------------------------------

    def _run_async(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _on_power_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._syncing:
            return
        want_on = row.get_active()
        self._run_async(lambda: self._controller.set_power(want_on))

    def _on_brightness_changed(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        val = int(round(scale.get_value()))
        if self._brightness_debounce_id:
            GLib.source_remove(self._brightness_debounce_id)

        def _commit() -> bool:
            self._brightness_debounce_id = 0
            self._run_async(lambda: self._controller.set_brightness(val))
            return False

        self._brightness_debounce_id = GLib.timeout_add(140, _commit)

    def _on_preset_toggled(self, btn: Gtk.ToggleButton, idx: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            # Prevent unselecting the active preset without picking another mode
            self.sync_from_controller()
            return
        self._run_async(lambda: self._controller.select_preset(idx))

    def _on_clock_format_changed(self, dropdown: Gtk.DropDown, _pspec: object) -> None:
        if self._syncing:
            return
        fmt = ("system", "12h", "24h")[dropdown.get_selected()]
        self._run_async(lambda: self._controller.set_clock_format(fmt))

    def _on_clock_style_changed(self, row: Adw.ComboRow, _pspec: object) -> None:
        if self._syncing:
            return
        idx = row.get_selected()
        if 0 <= idx < len(protocol.CLOCK_STYLE_IDS):
            style = protocol.CLOCK_STYLE_IDS[idx]
            self._run_async(lambda: self._controller.set_clock_style(style))

    def _on_clock_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(self._controller.start_clock)

    def _on_music_style_toggled(self, btn: Gtk.ToggleButton, style_id: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(lambda: self._controller.start_music(style_id))

    def _on_choose_image_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Choose Image or GIF for Azoth OLED")
        flt = Gtk.FileFilter()
        flt.set_name("Images & GIFs")
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.bmp"):
            flt.add_pattern(pat)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dialog.set_filters(filters)
        dialog.open(self._parent_window, None, self._on_file_chosen)

    def _on_file_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        if gfile is None:
            return
        path = gfile.get_path()
        if not path:
            return

        def _upload() -> None:
            def _progress(frac: float) -> None:
                GLib.idle_add(self._update_progress, frac)

            self._controller.upload_image(path, on_progress=_progress)

        self._run_async(_upload)

    def _update_progress(self, frac: float) -> bool:
        self._upload_progress.set_visible(True)
        self._upload_progress.set_fraction(frac)
        self._upload_progress.set_text(f"Uploading to OLED… {int(frac * 100)}%")
        return False

    def _on_tray_pref_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._syncing:
            return
        self._controller.state.close_to_tray = row.get_active()
        self._controller.state.save()

    def _on_autostart_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._syncing:
            return
        _set_autostart_enabled(row.get_active())
