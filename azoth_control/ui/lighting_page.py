"""GTK4 / Libadwaita RGB Lighting control page for the ASUS ROG Azoth."""

from __future__ import annotations

import math
import threading

import cairo
from gi.repository import Adw, Gdk, GLib, Gtk

from azoth_control.device.hidraw import DeviceStatus
from azoth_control.device import protocol
from azoth_control.features.lighting_service import LightingController
from azoth_control.features.oled_service import OledController

_SWATCHES = (
    "#ffffff",
    "#ff0000",
    "#ff7a00",
    "#ffd60a",
    "#00ff00",
    "#00ffd0",
    "#00a2ff",
    "#0000ff",
    "#8a2bff",
    "#ff00ff",
    "#ff2e63",
)


def _hex_to_rgba(hex_color: str) -> Gdk.RGBA:
    r, g, b = protocol.parse_hex_color(hex_color, (255, 255, 255))
    rgba = Gdk.RGBA()
    rgba.red = r / 255.0
    rgba.green = g / 255.0
    rgba.blue = b / 255.0
    rgba.alpha = 1.0
    return rgba


def _rgba_to_hex(rgba: Gdk.RGBA) -> str:
    rgb = (
        max(0, min(255, int(round(rgba.red * 255.0)))),
        max(0, min(255, int(round(rgba.green * 255.0)))),
        max(0, min(255, int(round(rgba.blue * 255.0)))),
    )
    return protocol.format_hex_color(rgb)


def _make_swatch_button(hex_color: str, on_clicked) -> Gtk.Button:
    r, g, b = protocol.parse_hex_color(hex_color)
    area = Gtk.DrawingArea()
    area.set_content_width(18)
    area.set_content_height(18)

    def _draw(_area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) / 2.0 - 1.5
        cr.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
        cr.set_source_rgb(r / 255.0, g / 255.0, b / 255.0)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.35)
        cr.set_line_width(1.2)
        cr.stroke()

    area.set_draw_func(_draw)
    btn = Gtk.Button(child=area, tooltip_text=hex_color.upper())
    btn.add_css_class("flat")
    btn.add_css_class("circular")
    btn.connect("clicked", lambda *_: on_clicked(hex_color))
    return btn


class LightingPage(Gtk.ScrolledWindow):
    """Onboard RGB backlighting, effects, colors, and behavior controls."""

    def __init__(
        self,
        lighting: LightingController,
        device: OledController,
        _parent_window: Gtk.Window,
    ) -> None:
        super().__init__()
        self._lighting = lighting
        self._device = device
        self._syncing = False
        self._brightness_debounce_id = 0
        self._direction_keys: tuple[int, ...] = ()
        self._direction_buttons: dict[int, Gtk.ToggleButton] = {}

        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=520)
        clamp.set_margin_top(18)
        clamp.set_margin_bottom(24)
        clamp.set_margin_start(18)
        clamp.set_margin_end(18)
        self.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clamp.set_child(root)

        self._error_label = Gtk.Label(xalign=0.0, wrap=True)
        self._error_label.add_css_class("error")
        self._error_label.set_visible(False)
        root.append(self._error_label)

        # ---- Backlighting (Power & Brightness) ----
        power_group = Adw.PreferencesGroup(title="Backlighting")

        self._power_row = Adw.SwitchRow(
            title="RGB Backlighting",
            subtitle="Turn keyboard per-key lighting on or off",
        )
        self._power_row.connect("notify::active", self._on_power_toggled)
        power_group.add(self._power_row)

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
        power_group.add(self._brightness_row)

        root.append(power_group)

        # ---- Effect Grid (10 onboard effects) ----
        effect_group = Adw.PreferencesGroup(
            title="Effect",
            description="Stored directly on the keyboard and preserved across reboots",
        )
        effect_grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        self._effect_buttons: list[Gtk.ToggleButton] = []
        for idx, info in enumerate(protocol.EFFECTS):
            btn = Gtk.ToggleButton(label=info.name)
            btn.add_css_class("pill")
            btn.set_size_request(-1, 42)
            btn.connect("toggled", self._on_effect_toggled, idx)
            effect_grid.attach(btn, idx % 5, idx // 5, 1, 1)
            self._effect_buttons.append(btn)
        effect_group.add(effect_grid)
        root.append(effect_group)

        # ---- Colors ----
        self._colors_group = Adw.PreferencesGroup(title="Colors")

        self._color_mode_row = Adw.ActionRow(
            title="Color Mode",
            subtitle="Choose single color, two-color blend, or random colors",
        )
        color_mode_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._color_mode_buttons: dict[int, Gtk.ToggleButton] = {}
        for mode_id, mode_label in (
            (protocol.COLOR_MODE_SINGLE, "Single"),
            (protocol.COLOR_MODE_DOUBLE, "Double"),
            (protocol.COLOR_MODE_RANDOM, "Random"),
        ):
            btn = Gtk.ToggleButton(label=mode_label)
            btn.connect("toggled", self._on_color_mode_toggled, mode_id)
            color_mode_box.append(btn)
            self._color_mode_buttons[mode_id] = btn
        self._color_mode_row.add_suffix(color_mode_box)
        self._colors_group.add(self._color_mode_row)

        self._color1_row, self._color1_dialog_btn = self._build_color_row(
            "Primary Color",
            self._on_color1_picked,
        )
        self._colors_group.add(self._color1_row)

        self._color2_row, self._color2_dialog_btn = self._build_color_row(
            "Secondary Color",
            self._on_color2_picked,
        )
        self._colors_group.add(self._color2_row)

        root.append(self._colors_group)

        # ---- Behavior (Speed, Direction, Thickness) ----
        self._behavior_group = Adw.PreferencesGroup(title="Behavior")

        self._speed_row = Adw.ActionRow(title="Speed")
        speed_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._speed_buttons: list[Gtk.ToggleButton] = []
        for idx, label in enumerate(protocol.SPEED_LABELS):
            btn = Gtk.ToggleButton(label=label)
            btn.connect("toggled", self._on_speed_toggled, idx)
            speed_box.append(btn)
            self._speed_buttons.append(btn)
        self._speed_row.add_suffix(speed_box)
        self._behavior_group.add(self._speed_row)

        self._direction_row = Adw.ActionRow(title="Direction")
        self._direction_box = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
        self._direction_row.add_suffix(self._direction_box)
        self._behavior_group.add(self._direction_row)

        self._thickness_row = Adw.ActionRow(title="Thickness")
        thick_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._thickness_buttons: list[Gtk.ToggleButton] = []
        for idx, label in enumerate(protocol.THICKNESS_LABELS):
            btn = Gtk.ToggleButton(label=label)
            btn.connect("toggled", self._on_thickness_toggled, idx)
            thick_box.append(btn)
            self._thickness_buttons.append(btn)
        self._thickness_row.add_suffix(thick_box)
        self._behavior_group.add(self._thickness_row)

        root.append(self._behavior_group)

        self.sync_from_controller()

    def _build_color_row(
        self, title: str, on_color
    ) -> tuple[Adw.ActionRow, Gtk.ColorDialogButton]:
        row = Adw.ActionRow(title=title)
        box = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        for hex_color in _SWATCHES:
            box.append(_make_swatch_button(hex_color, on_color))

        dialog = Gtk.ColorDialog(with_alpha=False)
        dlg_btn = Gtk.ColorDialogButton(dialog=dialog)
        dlg_btn.set_margin_start(6)
        dlg_btn.connect(
            "notify::rgba",
            lambda btn, _pspec, cb=on_color: self._on_dialog_rgba(btn, cb),
        )
        box.append(dlg_btn)
        row.add_suffix(box)
        return row, dlg_btn

    def cleanup(self) -> None:
        if self._brightness_debounce_id:
            GLib.source_remove(self._brightness_debounce_id)
            self._brightness_debounce_id = 0

    def _rebuild_direction_buttons(self, directions: tuple[int, ...]) -> None:
        while True:
            child = self._direction_box.get_first_child()
            if child is None:
                break
            self._direction_box.remove(child)
        self._direction_buttons.clear()
        self._direction_keys = directions
        for d in directions:
            btn = Gtk.ToggleButton(label=protocol.DIRECTION_ARROWS[d])
            btn.connect("toggled", self._on_direction_toggled, d)
            self._direction_box.append(btn)
            self._direction_buttons[d] = btn

    def sync_from_controller(self) -> None:
        self._syncing = True
        try:
            st = self._lighting.state
            snap = self._device.snapshot
            connected = snap.node.status == DeviceStatus.FOUND
            busy = snap.uploading
            interactive = connected and not busy
            info = protocol.effect_info(st.rgb_effect)

            self._power_row.set_active(st.rgb_on)
            self._power_row.set_sensitive(interactive)

            if (
                self._brightness_debounce_id == 0
                and int(round(self._brightness_scale.get_value())) != st.rgb_brightness
            ):
                self._brightness_scale.set_value(st.rgb_brightness)
            self._brightness_scale.set_sensitive(interactive and st.rgb_on)

            for idx, btn in enumerate(self._effect_buttons):
                btn.set_active(st.rgb_on and st.rgb_effect == idx)
                btn.set_sensitive(interactive)

            # Colors visibility & state
            has_colors_section = info.colors or info.random
            self._colors_group.set_visible(has_colors_section)
            self._colors_group.set_sensitive(interactive and st.rgb_on)

            self._color_mode_row.set_visible(info.random)
            for mode_id, btn in self._color_mode_buttons.items():
                btn.set_active(st.rgb_color_mode == mode_id)

            show_primary = info.colors and not (
                info.random and st.rgb_color_mode == protocol.COLOR_MODE_RANDOM
            )
            self._color1_row.set_visible(show_primary)
            self._color1_dialog_btn.set_rgba(_hex_to_rgba(st.rgb_color1))

            show_secondary = (
                info.colors
                and info.effect != protocol.EFFECT_STATIC
                and st.rgb_color_mode == protocol.COLOR_MODE_DOUBLE
            )
            self._color2_row.set_visible(show_secondary)
            self._color2_dialog_btn.set_rgba(_hex_to_rgba(st.rgb_color2))

            # Behavior visibility & state
            has_behavior = info.speed or bool(info.directions) or info.thickness
            self._behavior_group.set_visible(has_behavior)
            self._behavior_group.set_sensitive(interactive and st.rgb_on)

            self._speed_row.set_visible(info.speed)
            for idx, btn in enumerate(self._speed_buttons):
                btn.set_active(st.rgb_speed == idx)

            self._direction_row.set_visible(bool(info.directions))
            if info.directions:
                if info.directions != self._direction_keys:
                    self._rebuild_direction_buttons(info.directions)
                active_dir = (
                    st.rgb_direction
                    if st.rgb_direction in info.directions
                    else info.default_direction
                )
                for d, btn in self._direction_buttons.items():
                    btn.set_active(d == active_dir)

            self._thickness_row.set_visible(info.thickness)
            for idx, btn in enumerate(self._thickness_buttons):
                btn.set_active(st.rgb_thickness == idx)

            if snap.last_error and snap.node.status != DeviceStatus.NO_PERMISSION:
                self._error_label.set_text(snap.last_error)
                self._error_label.set_visible(True)
            else:
                self._error_label.set_visible(False)
        finally:
            self._syncing = False

    # ------------------------------------------------------------------
    # Signal handlers (run HID commands off the GTK main thread)
    # ------------------------------------------------------------------

    def _run_async(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _on_power_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._syncing:
            return
        want_on = row.get_active()
        self._run_async(lambda: self._lighting.set_power(want_on))

    def _on_brightness_changed(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        val = int(round(scale.get_value()))
        if self._brightness_debounce_id:
            GLib.source_remove(self._brightness_debounce_id)

        def _commit() -> bool:
            self._brightness_debounce_id = 0
            self._run_async(lambda: self._lighting.set_brightness(val))
            return False

        self._brightness_debounce_id = GLib.timeout_add(140, _commit)

    def _on_effect_toggled(self, btn: Gtk.ToggleButton, idx: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(lambda: self._lighting.set_effect(idx))

    def _on_color_mode_toggled(self, btn: Gtk.ToggleButton, mode_id: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(lambda: self._lighting.set_color_mode(mode_id))

    def _on_dialog_rgba(self, btn: Gtk.ColorDialogButton, callback) -> None:
        if self._syncing:
            return
        rgba = btn.get_rgba()
        callback(_rgba_to_hex(rgba))

    def _on_color1_picked(self, hex_color: str) -> None:
        self._run_async(lambda: self._lighting.set_color1(hex_color))

    def _on_color2_picked(self, hex_color: str) -> None:
        self._run_async(lambda: self._lighting.set_color2(hex_color))

    def _on_speed_toggled(self, btn: Gtk.ToggleButton, speed: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(lambda: self._lighting.set_speed(speed))

    def _on_direction_toggled(self, btn: Gtk.ToggleButton, direction: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(lambda: self._lighting.set_direction(direction))

    def _on_thickness_toggled(self, btn: Gtk.ToggleButton, thickness: int) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        self._run_async(lambda: self._lighting.set_thickness(thickness))
