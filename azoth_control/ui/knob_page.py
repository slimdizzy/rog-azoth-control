"""GTK4 / Libadwaita Control Knob configuration page."""

from __future__ import annotations

import threading

from gi.repository import Adw, Gtk

from azoth_control.device import keymap, protocol
from azoth_control.device.hidraw import DeviceStatus
from azoth_control.features.knob_service import KnobController
from azoth_control.features.oled_service import OledController

_ALL_CHOICES: tuple[keymap.ActionChoice, ...] = keymap.SPECIAL_ACTIONS + tuple(
    keymap.ActionChoice("key", keymap.KeyAction(k.code, 0x00), k.label)
    for k in keymap.LAYOUT
)


class KnobPage(Gtk.ScrolledWindow):
    """3-way Control Knob carousel and custom binding controls."""

    def __init__(
        self,
        knob_controller: KnobController,
        device: OledController,
        parent_window: Gtk.Window,
    ) -> None:
        super().__init__()
        self._knob = knob_controller
        self._device = device
        self._parent_window = parent_window
        self._syncing = False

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

        # ---- Carousel Functions ----
        carousel_group = Adw.PreferencesGroup(
            title="Knob Carousel",
            description="Toggle which functions the 3-way control knob cycles through when you press its side button",
        )
        self._reset_btn = Gtk.Button(label="Reset Defaults…")
        self._reset_btn.add_css_class("destructive-action")
        self._reset_btn.set_valign(Gtk.Align.CENTER)
        self._reset_btn.connect("clicked", self._on_reset_clicked)
        carousel_group.set_header_suffix(self._reset_btn)

        self._func_rows: dict[int, Adw.SwitchRow] = {}
        for func_id, title, subtitle, _default in protocol.KNOB_FUNCTIONS:
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.connect("notify::active", self._on_function_toggled, func_id)
            carousel_group.add(row)
            self._func_rows[func_id] = row

        root.append(carousel_group)

        # ---- Custom Function Bindings ----
        self._custom_group = Adw.PreferencesGroup(
            title="Custom Function",
            description="Active when Custom Function is enabled in the carousel above",
        )
        choice_labels = [c.label for c in _ALL_CHOICES]
        self._slot_widgets: dict[
            int, tuple[Adw.ActionRow, Gtk.DropDown, Gtk.Button, Gtk.Button]
        ] = {}

        for slot_id, title, subtitle in protocol.KNOB_SLOTS:
            row = Adw.ActionRow(title=title, subtitle=subtitle)
            box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)

            dropdown = Gtk.DropDown.new_from_strings(choice_labels)
            dropdown.set_enable_search(True)
            dropdown.set_size_request(180, -1)
            box.append(dropdown)

            apply_btn = Gtk.Button(label="Apply")
            apply_btn.add_css_class("suggested-action")
            apply_btn.connect("clicked", self._on_apply_slot_clicked, slot_id)
            box.append(apply_btn)

            undo_btn = Gtk.Button(
                icon_name="edit-undo-symbolic",
                tooltip_text=f"Reset {title}",
            )
            undo_btn.connect("clicked", self._on_reset_slot_clicked, slot_id)
            box.append(undo_btn)

            row.add_suffix(box)
            self._custom_group.add(row)
            self._slot_widgets[slot_id] = (row, dropdown, apply_btn, undo_btn)

        root.append(self._custom_group)

        self.sync_from_controller()

    def cleanup(self) -> None:
        return None

    @staticmethod
    def _choice_index(action: keymap.KeyAction) -> int:
        for idx, choice in enumerate(_ALL_CHOICES):
            if choice.action == action:
                return idx
        return 0

    def sync_from_controller(self) -> None:
        self._syncing = True
        try:
            snap = self._device.snapshot
            connected = snap.node.status == DeviceStatus.FOUND
            busy = snap.uploading
            interactive = connected and not busy

            self._reset_btn.set_sensitive(interactive)
            for func_id, row in self._func_rows.items():
                row.set_active(self._knob.is_function_enabled(func_id))
                row.set_sensitive(interactive)

            custom_on = self._knob.is_function_enabled(protocol.KNOB_CUSTOM)
            self._custom_group.set_visible(custom_on)

            for slot_id, (row, dropdown, apply_btn, undo_btn) in self._slot_widgets.items():
                action = self._knob.slot_action(slot_id)
                row.set_subtitle(
                    "Default" if action.is_default else f"Bound to: {keymap.action_label(action)}"
                )
                target_idx = self._choice_index(action)
                if dropdown.get_selected() != target_idx:
                    dropdown.set_selected(target_idx)
                dropdown.set_sensitive(interactive)
                apply_btn.set_sensitive(interactive)
                undo_btn.set_sensitive(interactive and not action.is_default)

            if snap.last_error and snap.node.status != DeviceStatus.NO_PERMISSION:
                self._error_label.set_text(snap.last_error)
                self._error_label.set_visible(True)
            else:
                self._error_label.set_visible(False)
        finally:
            self._syncing = False

    def _run_async(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _on_function_toggled(
        self, row: Adw.SwitchRow, _pspec: object, func_id: int
    ) -> None:
        if self._syncing:
            return
        enabled = row.get_active()
        self._run_async(lambda: self._knob.set_function(func_id, enabled))

    def _on_apply_slot_clicked(self, _btn: Gtk.Button, slot_id: int) -> None:
        _, dropdown, _, _ = self._slot_widgets[slot_id]
        idx = dropdown.get_selected()
        if 0 <= idx < len(_ALL_CHOICES):
            action = _ALL_CHOICES[idx].action
            self._run_async(
                lambda: self._knob.set_slot(slot_id, action.code, action.param)
            )

    def _on_reset_slot_clicked(self, _btn: Gtk.Button, slot_id: int) -> None:
        self._run_async(lambda: self._knob.reset_slot(slot_id))

    def _on_reset_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Adw.AlertDialog(
            heading="Reset Control Knob?",
            body="This restores the default knob carousel functions and clears custom turn/press bindings on your ROG Azoth.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Reset Defaults")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_reset_response)
        dialog.present(self._parent_window)

    def _on_reset_response(self, _dialog: Adw.AlertDialog, response: str) -> None:
        if response == "reset":
            self._run_async(self._knob.reset_defaults)
