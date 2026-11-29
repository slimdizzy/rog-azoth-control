"""Power, Debounce & Onboard Profiles settings page (Phase 5)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from azoth_control.device import protocol  # noqa: E402
from azoth_control.device.hidraw import DeviceStatus  # noqa: E402
from azoth_control.features.oled_service import DeviceSnapshot, OledController  # noqa: E402
from azoth_control.features.power_service import PowerController  # noqa: E402


class PowerPage(Gtk.ScrolledWindow):
    """Settings page for onboard profiles, wireless power, and switch debounce."""

    def __init__(
        self,
        controller: PowerController,
        oled_controller: OledController,
        parent_window: Gtk.Window,
    ) -> None:
        super().__init__(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
        )
        self._controller = controller
        self._oled = oled_controller
        self._parent_window = parent_window
        self._syncing = False
        self._refreshing_battery = False
        self._interactive_widgets: list[Gtk.Widget] = []

        self._profile_buttons: dict[int, Gtk.ToggleButton] = {}
        self._sleep_buttons: dict[int, Gtk.ToggleButton] = {}
        self._battery_alert_buttons: dict[int, Gtk.ToggleButton] = {}
        self._power_saving_buttons: dict[int, Gtk.ToggleButton] = {}
        self._debounce_buttons: dict[int, Gtk.ToggleButton] = {}

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=560)
        clamp.set_margin_top(18)
        clamp.set_margin_bottom(24)
        clamp.set_margin_start(18)
        clamp.set_margin_end(18)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clamp.set_child(root)
        self.set_child(clamp)

        self._error_label = Gtk.Label(xalign=0, wrap=True, visible=False)
        self._error_label.add_css_class("error")
        root.append(self._error_label)

        # ------------------------------------------------------------------
        # Onboard Profiles
        # ------------------------------------------------------------------
        profile_group = Adw.PreferencesGroup(
            title="Onboard Profiles",
            description="Switch active onboard keyboard profile (synced with Fn + 1 to 6)",
        )
        profile_row = Adw.ActionRow(
            title="Active Profile",
            subtitle="Profiles 1 to 5 store custom lighting, keymaps, and knob bindings",
        )
        profile_box = self._build_pill_box(
            protocol.PROFILE_OPTIONS,
            self._profile_buttons,
            self._on_profile_toggled,
            short_labels={1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "Default"},
        )
        profile_row.add_suffix(profile_box)
        profile_group.add(profile_row)
        root.append(profile_group)

        # ------------------------------------------------------------------
        # Wireless Power & Battery
        # ------------------------------------------------------------------
        self._reset_btn = Gtk.Button(label="Reset Defaults", valign=Gtk.Align.CENTER)
        self._reset_btn.add_css_class("flat")
        self._reset_btn.connect("clicked", self._on_reset_clicked)
        self._interactive_widgets.append(self._reset_btn)

        power_group = Adw.PreferencesGroup(
            title="Wireless Power",
            description="Write-only on the keyboard — selections reflect values applied from this app",
            header_suffix=self._reset_btn,
        )

        self._battery_row = Adw.ActionRow(
            title="Battery Level",
            subtitle="Read from the keyboard over USB or Omni receiver",
        )
        self._battery_value = Gtk.Label(label="Unknown", valign=Gtk.Align.CENTER)
        self._battery_value.add_css_class("dim-label")
        self._battery_refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self._battery_refresh_btn.set_valign(Gtk.Align.CENTER)
        self._battery_refresh_btn.set_tooltip_text("Refresh battery level")
        self._battery_refresh_btn.add_css_class("flat")
        self._battery_refresh_btn.connect("clicked", self._on_refresh_battery_clicked)
        self._battery_row.add_suffix(self._battery_value)
        self._battery_row.add_suffix(self._battery_refresh_btn)
        power_group.add(self._battery_row)

        sleep_row = Adw.ActionRow(
            title="Sleep Timeout",
            subtitle="Idle duration before wireless sleep",
        )
        sleep_box = self._build_pill_box(
            protocol.SLEEP_OPTIONS,
            self._sleep_buttons,
            self._on_sleep_toggled,
        )
        sleep_row.add_suffix(sleep_box)
        power_group.add(sleep_row)

        alert_row = Adw.ActionRow(
            title="Low Battery Alert",
            subtitle="Trigger low-battery warning below threshold",
        )
        alert_box = self._build_pill_box(
            protocol.BATTERY_ALERT_OPTIONS,
            self._battery_alert_buttons,
            self._on_battery_alert_toggled,
        )
        alert_row.add_suffix(alert_box)
        power_group.add(alert_row)

        saving_row = Adw.ActionRow(
            title="Power Saving Mode",
            subtitle="Lighting behavior when battery power saving activates",
        )
        saving_box = self._build_pill_box(
            protocol.POWER_SAVING_OPTIONS,
            self._power_saving_buttons,
            self._on_power_saving_toggled,
        )
        saving_row.add_suffix(saving_box)
        power_group.add(saving_row)

        root.append(power_group)

        # ------------------------------------------------------------------
        # Switch Debounce
        # ------------------------------------------------------------------
        typing_group = Adw.PreferencesGroup(
            title="Typing",
            description="Tune switch debounce timing saved to onboard memory",
        )
        debounce_list_row = Gtk.ListBoxRow(activatable=False, selectable=False)
        debounce_vbox = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            margin_top=12,
            margin_bottom=12,
            margin_start=12,
            margin_end=12,
        )
        debounce_title = Gtk.Label(label="Switch Debounce", xalign=0)
        debounce_title.add_css_class("heading")
        debounce_sub = Gtk.Label(
            label="Minimum wait interval between consecutive switch actuations (15 to 50 ms)",
            xalign=0,
            wrap=True,
        )
        debounce_sub.add_css_class("dim-label")
        debounce_sub.add_css_class("caption")

        debounce_box = self._build_pill_box(
            protocol.DEBOUNCE_OPTIONS,
            self._debounce_buttons,
            self._on_debounce_toggled,
            homogeneous=True,
        )
        debounce_box.set_hexpand(True)

        debounce_vbox.append(debounce_title)
        debounce_vbox.append(debounce_sub)
        debounce_vbox.append(debounce_box)
        debounce_list_row.set_child(debounce_vbox)
        typing_group.add(debounce_list_row)
        root.append(typing_group)

        self.sync_from_controller()

    def _build_pill_box(
        self,
        options: tuple[tuple[int, str], ...],
        button_map: dict[int, Gtk.ToggleButton],
        handler,
        *,
        short_labels: dict[int, str] | None = None,
        homogeneous: bool = False,
    ) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, valign=Gtk.Align.CENTER)
        box.set_homogeneous(homogeneous)
        box.add_css_class("linked")
        for opt_id, label in options:
            text = short_labels.get(opt_id, label) if short_labels else label
            btn = Gtk.ToggleButton(label=text)
            btn._option_id = opt_id  # type: ignore[attr-defined]
            btn.connect("toggled", handler)
            button_map[opt_id] = btn
            self._interactive_widgets.append(btn)
            box.append(btn)
        return box

    def cleanup(self) -> None:
        pass

    def sync_from_controller(self) -> None:
        self._apply_snapshot(self._oled.snapshot)

    def _apply_snapshot(self, snapshot: DeviceSnapshot) -> None:
        self._syncing = True
        try:
            state = self._controller.state
            self._sync_pills(self._profile_buttons, state.active_profile)
            self._sync_pills(self._sleep_buttons, state.sleep_timeout)
            self._sync_pills(self._battery_alert_buttons, state.battery_alert)
            self._sync_pills(self._power_saving_buttons, state.power_saving)
            self._sync_pills(self._debounce_buttons, state.debounce_ms)

            connected = snapshot.node.status == DeviceStatus.FOUND
            busy = snapshot.uploading
            for widget in self._interactive_widgets:
                widget.set_sensitive(connected and not busy)
            self._battery_refresh_btn.set_sensitive(
                connected and not busy and not self._refreshing_battery
            )

            if not connected:
                self._battery_value.set_text("Disconnected")
            elif snapshot.battery is not None:
                if snapshot.battery_mv is not None:
                    self._battery_value.set_text(
                        f"{snapshot.battery}% ({snapshot.battery_mv / 1000:.2f} V)"
                    )
                else:
                    self._battery_value.set_text(f"{snapshot.battery}%")
            else:
                self._battery_value.set_text("Not reported")

            if snapshot.last_error:
                self._error_label.set_text(snapshot.last_error)
                self._error_label.set_visible(True)
            else:
                self._error_label.set_visible(False)
        finally:
            self._syncing = False

    @staticmethod
    def _sync_pills(button_map: dict[int, Gtk.ToggleButton], active_id: int | None) -> None:
        for opt_id, btn in button_map.items():
            target = active_id is not None and opt_id == active_id
            if btn.get_active() != target:
                btn.set_active(target)

    def _run_async(self, fn, *args) -> None:
        def _worker() -> None:
            fn(*args)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_pill_toggled(
        self,
        btn: Gtk.ToggleButton,
        current_value: int | None,
        setter,
    ) -> None:
        if self._syncing:
            return
        if not btn.get_active():
            self.sync_from_controller()
            return
        opt_id = int(getattr(btn, "_option_id"))
        if opt_id == current_value:
            self.sync_from_controller()
            return
        self._run_async(setter, opt_id)

    def _on_profile_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._on_pill_toggled(
            btn, self._controller.state.active_profile, self._controller.set_profile
        )

    def _on_sleep_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._on_pill_toggled(
            btn, self._controller.state.sleep_timeout, self._controller.set_sleep_timeout
        )

    def _on_battery_alert_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._on_pill_toggled(
            btn, self._controller.state.battery_alert, self._controller.set_battery_alert
        )

    def _on_power_saving_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._on_pill_toggled(
            btn, self._controller.state.power_saving, self._controller.set_power_saving
        )

    def _on_debounce_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._on_pill_toggled(
            btn, self._controller.state.debounce_ms, self._controller.set_debounce_ms
        )

    def _on_refresh_battery_clicked(self, _btn: Gtk.Button) -> None:
        if self._refreshing_battery:
            return
        self._refreshing_battery = True
        self._battery_refresh_btn.set_sensitive(False)

        def _done() -> bool:
            self._refreshing_battery = False
            if self.get_root() is not None:
                self.sync_from_controller()
            return GLib.SOURCE_REMOVE

        def _worker() -> None:
            try:
                self._oled.refresh_device(force_query=True)
            except Exception:
                pass
            finally:
                GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_reset_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Adw.AlertDialog(
            heading="Reset Power and Debounce Defaults?",
            body=(
                "Restores Sleep Timeout (2 min), Low Battery Alert (20%), "
                "Power Saving (Off), and Switch Debounce (20 ms) on the keyboard."
            ),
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
            self._run_async(self._controller.reset_defaults)
