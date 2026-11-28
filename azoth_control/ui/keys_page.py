"""GTK4 / Libadwaita Key Remapping page with interactive 75% Azoth layout."""

from __future__ import annotations

import math
import threading

import cairo
from gi.repository import Adw, Gtk

from azoth_control.device import keymap
from azoth_control.device.hidraw import DeviceStatus
from azoth_control.features.keymap_service import KeymapController
from azoth_control.features.oled_service import OledController

_LAYOUT_W = 16.25
_LAYOUT_H = 6.25


def _rounded_rect(
    cr: cairo.Context, x: float, y: float, w: float, h: float, r: float
) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
    cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


class KeyboardMapWidget(Gtk.DrawingArea):
    """Interactive ROG Azoth 75% keyboard map for selecting keys to remap."""

    def __init__(self, controller: KeymapController, on_key_selected) -> None:
        super().__init__()
        self._controller = controller
        self._on_key_selected = on_key_selected
        self.selected_code: int = keymap.LAYOUT[0].code
        self._hover_code: int | None = None

        self.set_content_width(680)
        self.set_content_height(265)
        self.set_hexpand(True)
        self.set_vexpand(False)
        self.set_draw_func(self._on_draw)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        self.add_controller(click)

    def _geometry(self, width: int, height: int) -> tuple[float, float, float]:
        pad = 14.0
        avail_w = max(100.0, width - pad * 2.0)
        avail_h = max(60.0, height - pad * 2.0)
        unit = min(avail_w / _LAYOUT_W, avail_h / _LAYOUT_H)
        ox = (width - _LAYOUT_W * unit) / 2.0
        oy = (height - _LAYOUT_H * unit) / 2.0
        return ox, oy, unit

    def _hit_test(self, px: float, py: float) -> keymap.KeyDef | None:
        w = self.get_width()
        h = self.get_height()
        if w <= 0 or h <= 0:
            return None
        ox, oy, unit = self._geometry(w, h)
        gap = max(1.5, unit * 0.05)
        for k in keymap.LAYOUT:
            kx = ox + k.x * unit + gap
            ky = oy + k.y * unit + gap
            kw = k.width * unit - gap * 2.0
            kh = unit - gap * 2.0
            if kx <= px <= kx + kw and ky <= py <= ky + kh:
                return k
        return None

    def _on_motion(self, _ctrl: Gtk.EventControllerMotion, x: float, y: float) -> None:
        hit = self._hit_test(x, y)
        code = hit.code if hit is not None else None
        if code != self._hover_code:
            self._hover_code = code
            self.queue_draw()

    def _on_leave(self, _ctrl: Gtk.EventControllerMotion) -> None:
        if self._hover_code is not None:
            self._hover_code = None
            self.queue_draw()

    def _on_pressed(
        self, _gesture: Gtk.GestureClick, _n_press: int, x: float, y: float
    ) -> None:
        hit = self._hit_test(x, y)
        if hit is not None:
            self.selected_code = hit.code
            self.queue_draw()
            self._on_key_selected(hit.code)

    def _on_draw(
        self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int
    ) -> None:
        ox, oy, unit = self._geometry(width, height)

        # Keyboard chassis bezel
        bx = ox - 10.0
        by = oy - 10.0
        bw = _LAYOUT_W * unit + 20.0
        bh = _LAYOUT_H * unit + 20.0
        _rounded_rect(cr, bx, by, bw, bh, 12.0)
        cr.set_source_rgb(0.09, 0.10, 0.13)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.12)
        cr.set_line_width(1.2)
        cr.stroke()

        # Decorative top-right OLED + knob indicator (x=14.0..16.25, y=0.0..1.0)
        gap = max(1.5, unit * 0.05)
        oled_x = ox + 14.0 * unit + gap
        oled_y = oy + gap
        oled_w = 2.25 * unit - gap * 2.0
        oled_h = unit - gap * 2.0
        _rounded_rect(cr, oled_x, oled_y, oled_w, oled_h, 4.0)
        cr.set_source_rgb(0.03, 0.04, 0.06)
        cr.fill_preserve()
        cr.set_source_rgba(0.22, 0.74, 0.97, 0.35)
        cr.set_line_width(1.0)
        cr.stroke()

        cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(max(7.5, unit * 0.22))
        ext = cr.text_extents("OLED")
        cr.set_source_rgba(0.7, 0.85, 1.0, 0.45)
        cr.move_to(
            oled_x + (oled_w - ext.width) / 2.0 - ext.x_bearing,
            oled_y + (oled_h - ext.height) / 2.0 - ext.y_bearing,
        )
        cr.show_text("OLED")

        # Draw each keycap
        for k in keymap.LAYOUT:
            kx = ox + k.x * unit + gap
            ky = oy + k.y * unit + gap
            kw = k.width * unit - gap * 2.0
            kh = unit - gap * 2.0

            action = self._controller.action_for(k.code)
            remapped = not action.is_default
            selected = k.code == self.selected_code
            hovered = k.code == self._hover_code

            _rounded_rect(cr, kx, ky, kw, kh, max(3.5, unit * 0.13))
            if selected:
                cr.set_source_rgb(0.18, 0.32, 0.52)
            elif remapped and hovered:
                cr.set_source_rgb(0.36, 0.22, 0.42)
            elif remapped:
                cr.set_source_rgb(0.28, 0.17, 0.34)
            elif hovered:
                cr.set_source_rgb(0.24, 0.26, 0.32)
            else:
                cr.set_source_rgb(0.16, 0.18, 0.22)
            cr.fill_preserve()

            if selected:
                cr.set_source_rgb(0.32, 0.62, 0.98)
                cr.set_line_width(2.0)
            elif remapped:
                cr.set_source_rgba(0.86, 0.48, 0.98, 0.85)
                cr.set_line_width(1.3)
            else:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.12)
                cr.set_line_width(1.0)
            cr.stroke()

            # Keycap primary label
            cr.select_font_face(
                "sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD
            )
            font_size = max(8.0, min(13.0, unit * (0.26 if len(k.cap_label) > 2 else 0.31)))
            cr.set_font_size(font_size)
            ext = cr.text_extents(k.cap_label)
            tx = kx + (kw - ext.width) / 2.0 - ext.x_bearing
            y_shift = -unit * 0.13 if remapped else 0.0
            ty = ky + (kh - ext.height) / 2.0 - ext.y_bearing + y_shift
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.95 if selected or remapped else 0.86)
            cr.move_to(tx, ty)
            cr.show_text(k.cap_label)

            # Subtitle on remapped keycap showing target
            if remapped:
                target = keymap.action_cap_label(action)
                cr.select_font_face(
                    "sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL
                )
                cr.set_font_size(max(6.8, unit * 0.20))
                t_ext = cr.text_extents(target)
                cr.set_source_rgba(0.95, 0.78, 1.0, 0.92)
                cr.move_to(
                    kx + (kw - t_ext.width) / 2.0 - t_ext.x_bearing,
                    ky + kh - max(3.5, unit * 0.12),
                )
                cr.show_text(target)


class KeysPage(Gtk.ScrolledWindow):
    """Interactive ROG Azoth Key Remapping page."""

    def __init__(
        self,
        keymap_controller: KeymapController,
        device: OledController,
        parent_window: Gtk.Window,
    ) -> None:
        super().__init__()
        self._keymap = keymap_controller
        self._device = device
        self._parent_window = parent_window
        self._syncing = False
        self._active_remap_rows: list[Adw.ActionRow] = []

        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp(maximum_size=820, tightening_threshold=560)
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

        # ---- Interactive 75% Layout ----
        map_group = Adw.PreferencesGroup(
            title="Keyboard Layout",
            description="Click any key below to inspect or change its onboard binding",
        )
        self._map = KeyboardMapWidget(keymap_controller, self._on_map_key_selected)
        map_group.add(self._map)
        root.append(map_group)

        # ---- Selected Key Inspector ----
        self._inspector_group = Adw.PreferencesGroup(
            title="Key: Esc",
            description="Current binding: Default",
        )

        # 1) Keyboard Key dropdown + Apply
        self._key_row = Adw.ActionRow(
            title="Keyboard Key",
            subtitle="Remap to another key on the keyboard",
        )
        key_controls = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        self._key_dropdown = Gtk.DropDown.new_from_strings(
            [k.label for k in keymap.LAYOUT]
        )
        self._key_dropdown.set_enable_search(True)
        self._key_dropdown.set_size_request(160, -1)
        key_controls.append(self._key_dropdown)

        self._apply_key_btn = Gtk.Button(label="Apply")
        self._apply_key_btn.add_css_class("suggested-action")
        self._apply_key_btn.connect("clicked", self._on_apply_key_clicked)
        key_controls.append(self._apply_key_btn)
        self._key_row.add_suffix(key_controls)
        self._inspector_group.add(self._key_row)

        # 2) Media Actions
        self._media_row = Adw.ActionRow(title="Media Actions")
        media_flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=4,
            row_spacing=6,
            column_spacing=6,
            valign=Gtk.Align.CENTER,
        )
        self._special_buttons: dict[keymap.KeyAction, Gtk.ToggleButton] = {}
        for choice in keymap.SPECIAL_ACTIONS:
            if choice.kind != "media":
                continue
            btn = Gtk.ToggleButton(label=choice.label)
            btn.connect("toggled", self._on_special_toggled, choice.action)
            media_flow.append(btn)
            self._special_buttons[choice.action] = btn
        self._media_row.add_suffix(media_flow)
        self._inspector_group.add(self._media_row)

        # 3) Mouse & Shortcuts
        self._misc_row = Adw.ActionRow(title="Mouse and Shortcuts")
        misc_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for choice in keymap.SPECIAL_ACTIONS:
            if choice.kind not in ("mouse", "shortcut"):
                continue
            btn = Gtk.ToggleButton(label=choice.label)
            btn.connect("toggled", self._on_special_toggled, choice.action)
            misc_box.append(btn)
            self._special_buttons[choice.action] = btn
        self._misc_row.add_suffix(misc_box)
        self._inspector_group.add(self._misc_row)

        # 4) Reset selected key
        self._reset_key_row = Adw.ActionRow(
            title="Restore Default Binding",
            subtitle="Reset this key to its factory function",
        )
        self._reset_key_btn = Gtk.Button(label="Reset Key")
        self._reset_key_btn.set_valign(Gtk.Align.CENTER)
        self._reset_key_btn.connect("clicked", self._on_reset_selected_clicked)
        self._reset_key_row.add_suffix(self._reset_key_btn)
        self._inspector_group.add(self._reset_key_row)

        root.append(self._inspector_group)

        # ---- Active Remaps List + Reset All ----
        self._remaps_group = Adw.PreferencesGroup(
            title="Active Remaps",
            description="Stored in keyboard onboard memory",
        )
        self._reset_all_btn = Gtk.Button(label="Reset All…")
        self._reset_all_btn.add_css_class("destructive-action")
        self._reset_all_btn.set_valign(Gtk.Align.CENTER)
        self._reset_all_btn.connect("clicked", self._on_reset_all_clicked)
        self._remaps_group.set_header_suffix(self._reset_all_btn)
        root.append(self._remaps_group)

        self.sync_from_controller()

    def cleanup(self) -> None:
        return None

    def sync_from_controller(self) -> None:
        self._syncing = True
        try:
            snap = self._device.snapshot
            connected = snap.node.status == DeviceStatus.FOUND
            busy = snap.uploading
            interactive = connected and not busy

            sel_code = self._map.selected_code
            sel_key = keymap.find_key(sel_code) or keymap.LAYOUT[0]
            action = self._keymap.action_for(sel_key.code)

            self._inspector_group.set_title(f"Key: {sel_key.label}")
            if action.is_default:
                self._inspector_group.set_description("Current binding: Default")
            else:
                self._inspector_group.set_description(
                    f"Remapped to: {keymap.action_label(action)}"
                )

            # Sync dropdown selection to target key (or source key when default)
            target_code = (
                action.code
                if (not action.is_default and keymap.action_kind(action) == "key")
                else sel_key.code
            )
            for idx, k in enumerate(keymap.LAYOUT):
                if k.code == target_code:
                    if self._key_dropdown.get_selected() != idx:
                        self._key_dropdown.set_selected(idx)
                    break

            self._key_dropdown.set_sensitive(interactive)
            self._apply_key_btn.set_sensitive(interactive)
            self._reset_key_btn.set_sensitive(interactive and not action.is_default)

            for sp_action, btn in self._special_buttons.items():
                btn.set_active(action == sp_action)
                btn.set_sensitive(interactive)

            # Rebuild Active Remaps rows
            for row in self._active_remap_rows:
                self._remaps_group.remove(row)
            self._active_remap_rows.clear()

            items = self._keymap.remapped_items()
            self._reset_all_btn.set_sensitive(interactive and bool(items))

            if not items:
                empty_row = Adw.ActionRow(
                    title="No custom remaps",
                    subtitle="All keys are using default firmware bindings",
                )
                self._remaps_group.add(empty_row)
                self._active_remap_rows.append(empty_row)
            else:
                for src_key, dst_action in items:
                    row = Adw.ActionRow(
                        title=f"{src_key.label} → {keymap.action_label(dst_action)}",
                        subtitle=f"PC/AT 0x{src_key.code:02X} to 0x{dst_action.code:02X}",
                    )
                    undo_btn = Gtk.Button(
                        icon_name="edit-undo-symbolic",
                        tooltip_text=f"Reset {src_key.label}",
                        valign=Gtk.Align.CENTER,
                    )
                    undo_btn.set_sensitive(interactive)
                    undo_btn.connect(
                        "clicked",
                        lambda _b, code=src_key.code: self._run_async(
                            lambda: self._keymap.reset_key(code)
                        ),
                    )
                    row.add_suffix(undo_btn)
                    self._remaps_group.add(row)
                    self._active_remap_rows.append(row)

            self._map.queue_draw()

            if snap.last_error and snap.node.status != DeviceStatus.NO_PERMISSION:
                self._error_label.set_text(snap.last_error)
                self._error_label.set_visible(True)
            else:
                self._error_label.set_visible(False)
        finally:
            self._syncing = False

    def _run_async(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _on_map_key_selected(self, _key_code: int) -> None:
        self.sync_from_controller()

    def _on_apply_key_clicked(self, _btn: Gtk.Button) -> None:
        idx = self._key_dropdown.get_selected()
        if 0 <= idx < len(keymap.LAYOUT):
            target = keymap.LAYOUT[idx]
            src = self._map.selected_code
            if target.code == src:
                self._run_async(lambda: self._keymap.reset_key(src))
            else:
                self._run_async(lambda: self._keymap.remap(src, target.code, 0x00))

    def _on_special_toggled(
        self, btn: Gtk.ToggleButton, sp_action: keymap.KeyAction
    ) -> None:
        if self._syncing:
            return
        src = self._map.selected_code
        if btn.get_active():
            self._run_async(
                lambda: self._keymap.remap(src, sp_action.code, sp_action.param)
            )
        else:
            self._run_async(lambda: self._keymap.reset_key(src))

    def _on_reset_selected_clicked(self, _btn: Gtk.Button) -> None:
        src = self._map.selected_code
        self._run_async(lambda: self._keymap.reset_key(src))

    def _on_reset_all_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Adw.AlertDialog(
            heading="Reset All Keys?",
            body="This restores all 81 keys on your ROG Azoth to their factory defaults and saves to onboard memory.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Reset All")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_reset_all_response)
        dialog.present(self._parent_window)

    def _on_reset_all_response(self, _dialog: Adw.AlertDialog, response: str) -> None:
        if response == "reset":
            self._run_async(self._keymap.reset_all)
