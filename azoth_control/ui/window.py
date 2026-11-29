"""Main Libadwaita window with NavigationSplitView ready for future Azoth modules."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from gi.repository import Adw, Gdk, GLib, Gtk

from azoth_control import APP_NAME, APP_VERSION
from azoth_control.device.hidraw import DeviceStatus
from azoth_control.features.keymap_service import KeymapController
from azoth_control.features.knob_service import KnobController
from azoth_control.features.lighting_service import LightingController
from azoth_control.features.oled_service import OledController
from azoth_control.features.power_service import PowerController
from azoth_control.ui.keys_page import KeysPage
from azoth_control.ui.knob_page import KnobPage
from azoth_control.ui.lighting_page import LightingPage
from azoth_control.ui.oled_page import OledPage
from azoth_control.ui.power_page import PowerPage

_NAV_SECTIONS = (
    ("oled", "OLED Display", "video-display-symbolic", True, ""),
    ("lighting", "RGB Lighting", "weather-clear-symbolic", True, ""),
    ("keys", "Key Remapping", "input-keyboard-symbolic", True, ""),
    ("knob", "Control Knob", "multimedia-volume-control-symbolic", True, ""),
    ("power", "Power & Profiles", "battery-good-symbolic", True, ""),
)


class AzothWindow(Adw.ApplicationWindow):
    """ROG Azoth Control Center main window."""

    def __init__(
        self,
        app: Adw.Application,
        controller: OledController,
        lighting_controller: LightingController,
        keymap_controller: KeymapController,
        knob_controller: KnobController,
        power_controller: PowerController,
        on_quit_requested,
        on_visibility_changed,
    ) -> None:
        super().__init__(application=app, title=APP_NAME)
        self._controller = controller
        self._lighting_controller = lighting_controller
        self._keymap_controller = keymap_controller
        self._knob_controller = knob_controller
        self._power_controller = power_controller
        self._on_quit_requested = on_quit_requested
        self._on_visibility_changed = on_visibility_changed
        self._surface_handler_id = 0

        self.set_default_size(860, 680)
        self.set_size_request(560, 480)

        self.connect("close-request", self._on_close_request)
        self.connect("realize", self._on_realize)

        # ---- NavigationSplitView (Sidebar + Content) ----
        self._split = Adw.NavigationSplitView()
        self._split.set_min_sidebar_width(210)
        self._split.set_max_sidebar_width(260)
        self.set_content(self._split)

        # ---- Sidebar ----
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar(show_end_title_buttons=False)
        sidebar_header.set_title_widget(
            Adw.WindowTitle(title="ROG Azoth", subtitle=f"v{APP_VERSION}")
        )
        sidebar_toolbar.add_top_bar(sidebar_header)

        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._nav_list = Gtk.ListBox()
        self._nav_list.add_css_class("navigation-sidebar")
        self._nav_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._nav_list.set_vexpand(True)

        self._rows_by_id: dict[str, Gtk.ListBoxRow] = {}
        for sec_id, title, icon_name, implemented, _desc in _NAV_SECTIONS:
            row = Gtk.ListBoxRow()
            row._section_id = sec_id  # type: ignore[attr-defined]
            box = Gtk.Box(spacing=10, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
            img = Gtk.Image.new_from_icon_name(icon_name)
            lbl = Gtk.Label(label=title, xalign=0.0, hexpand=True)
            if not implemented:
                img.set_opacity(0.45)
                lbl.set_opacity(0.55)
            box.append(img)
            box.append(lbl)
            if not implemented:
                badge = Gtk.Label(label="Soon")
                badge.add_css_class("dim-label")
                badge.add_css_class("caption")
                box.append(badge)
            row.set_child(box)
            self._nav_list.append(row)
            self._rows_by_id[sec_id] = row

        self._nav_list.connect("row-selected", self._on_nav_selected)
        sidebar_box.append(self._nav_list)

        # Device connection footer in sidebar
        sidebar_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        status_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=3,
            margin_top=10,
            margin_bottom=12,
            margin_start=12,
            margin_end=12,
        )
        self._status_title = Gtk.Label(label="Scanning…", xalign=0.0, wrap=True)
        self._status_title.add_css_class("heading")
        self._status_detail = Gtk.Label(label="", xalign=0.0, wrap=True)
        self._status_detail.add_css_class("dim-label")
        self._status_detail.add_css_class("caption")
        status_box.append(self._status_title)
        status_box.append(self._status_detail)
        sidebar_box.append(status_box)

        sidebar_toolbar.set_content(sidebar_box)
        self._split.set_sidebar(Adw.NavigationPage.new(sidebar_toolbar, "Modules"))

        # ---- Content Pane ----
        content_toolbar = Adw.ToolbarView()
        content_header = Adw.HeaderBar()
        self._content_title = Adw.WindowTitle(title="OLED Display", subtitle="Visualizations & Settings")
        content_header.set_title_widget(self._content_title)

        hide_btn = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="Hide to System Tray")
        hide_btn.connect("clicked", lambda *_: self.hide_to_tray())
        content_header.pack_end(hide_btn)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Rescan Keyboard")
        refresh_btn.connect(
            "clicked",
            lambda *_: threading.Thread(
                target=self._controller.refresh_device,
                kwargs={"force_query": True},
                daemon=True,
            ).start(),
        )
        content_header.pack_end(refresh_btn)

        content_toolbar.add_top_bar(content_header)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        # Permission helper banner (shown only when hidraw node needs udev rule)
        self._perm_banner = Adw.Banner(
            title="Keyboard detected, but USB HID permission is required (udev rule).",
            button_label="Enable Access",
        )
        self._perm_banner.connect("button-clicked", self._on_install_udev_clicked)
        self._perm_banner.set_revealed(False)
        content_box.append(self._perm_banner)

        # Stacked module pages
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_vexpand(True)

        self._oled_page = OledPage(controller, self)
        self._stack.add_named(self._oled_page, "oled")

        self._lighting_page = LightingPage(lighting_controller, controller, self)
        self._stack.add_named(self._lighting_page, "lighting")

        self._keys_page = KeysPage(keymap_controller, controller, self)
        self._stack.add_named(self._keys_page, "keys")

        self._knob_page = KnobPage(knob_controller, controller, self)
        self._stack.add_named(self._knob_page, "knob")

        self._power_page = PowerPage(power_controller, controller, self)
        self._stack.add_named(self._power_page, "power")

        for sec_id, title, icon_name, implemented, desc in _NAV_SECTIONS:
            if implemented:
                continue
            placeholder = Adw.StatusPage(
                icon_name=icon_name,
                title=f"{title} — Planned",
                description=f"{desc}\n\nSee ROADMAP.md in the project folder for the implementation plan.",
            )
            self._stack.add_named(placeholder, sec_id)

        content_box.append(self._stack)
        content_toolbar.set_content(content_box)
        self._split.set_content(Adw.NavigationPage.new(content_toolbar, "Content"))

        # Select OLED page by default
        self._nav_list.select_row(self._rows_by_id["oled"])
        self.sync_from_controller()

    def _on_realize(self, _win: Gtk.Widget) -> None:
        surface = self.get_surface()
        if surface is not None and isinstance(surface, Gdk.Toplevel):
            self._surface_handler_id = surface.connect("notify::state", self._on_surface_state)

    def _on_surface_state(self, surface: Gdk.Toplevel, _pspec: object) -> None:
        if not self._controller.state.close_to_tray:
            return
        state = surface.get_state()
        if state & Gdk.ToplevelState.MINIMIZED:
            GLib.idle_add(self.hide_to_tray)

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        if self._controller.state.close_to_tray:
            self.hide_to_tray()
            return True  # Keep running in system tray
        # quit_app() destroys this window; doing that inside its own close-request
        # and then returning False made GTK destroy it a second time.
        GLib.idle_add(self._on_quit_requested)
        return True

    def hide_to_tray(self) -> bool:
        self.set_visible(False)
        self._on_visibility_changed()
        return False

    def show_from_tray(self) -> None:
        self.set_visible(True)
        self.present()
        self._on_visibility_changed()

    def cleanup(self) -> None:
        self._oled_page.cleanup()
        self._lighting_page.cleanup()
        self._keys_page.cleanup()
        self._knob_page.cleanup()
        self._power_page.cleanup()

    def _on_nav_selected(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        sec_id = getattr(row, "_section_id", "oled")
        self._stack.set_visible_child_name(sec_id)
        subtitles = {
            "oled": "Visualizations and Settings",
            "lighting": "Effects, Colors, and Brightness",
            "keys": "Interactive 75% Keyboard Remapper",
            "knob": "3-Way Knob Carousel and Custom Bindings",
            "power": "Sleep, Debounce, and Onboard Profiles",
        }
        for s_id, title, _icon, implemented, _desc in _NAV_SECTIONS:
            if s_id == sec_id:
                self._content_title.set_title(title)
                self._content_title.set_subtitle(
                    subtitles.get(s_id, "Planned Control Center Module")
                    if implemented
                    else "Planned Control Center Module"
                )
                break

    def _on_install_udev_clicked(self, _banner: Adw.Banner) -> None:
        script = Path(__file__).resolve().parents[2] / "data" / "install-udev.sh"
        if not script.is_file():
            return

        def _worker() -> None:
            try:
                subprocess.run(["pkexec", str(script)], check=False)
            finally:
                self._controller.refresh_device()

        threading.Thread(target=_worker, daemon=True).start()

    def sync_from_controller(self) -> None:
        snap = self._controller.snapshot
        node = snap.node

        if node.status == DeviceStatus.FOUND:
            self._status_title.set_text("Connected")
            parts = [node.connection_label]
            if snap.firmware:
                parts.append(f"FW {snap.firmware}")
            if snap.battery is not None and snap.battery > 0:
                parts.append(f"Battery {snap.battery}%")
            self._status_detail.set_text(" · ".join(parts))
            self._perm_banner.set_revealed(False)
        elif node.status == DeviceStatus.NO_PERMISSION:
            self._status_title.set_text("Permission Needed")
            self._status_detail.set_text(f"{node.connection_label} at {node.path}")
            self._perm_banner.set_title(
                f"Detected ROG Azoth at {node.path} — click to install the udev access rule."
            )
            self._perm_banner.set_revealed(True)
        else:
            self._status_title.set_text("Not Connected")
            self._status_detail.set_text("Plug in your ROG Azoth via USB-C or wireless dongle")
            self._perm_banner.set_revealed(False)

        self._oled_page.sync_from_controller()
        self._lighting_page.sync_from_controller()
        self._keys_page.sync_from_controller()
        self._knob_page.sync_from_controller()
        self._power_page.sync_from_controller()
