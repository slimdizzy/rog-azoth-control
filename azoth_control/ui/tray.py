"""Native D-Bus StatusNotifierItem + com.canonical.dbusmenu tray icon for Ubuntu GNOME.

Works cleanly inside a pure GTK4/Libadwaita process with zero GTK3 conflicts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from gi.repository import Gio, GLib

from azoth_control import APP_ID, APP_NAME
from azoth_control.device import protocol

_SNI_PATH = "/StatusNotifierItem"
_MENU_PATH = "/Menu"

_SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewAttentionIcon"/>
    <signal name="NewOverlayIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
  </interface>
</node>
"""

_MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg name="updatedProps" type="a(ia{sv})"/>
      <arg name="removedProps" type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
    <signal name="ItemActivationRequested">
      <arg name="id" type="i"/>
      <arg name="timestamp" type="u"/>
    </signal>
  </interface>
</node>
"""


class TrayIndicator:
    """Registers a StatusNotifierItem + D-Bus menu for Ubuntu's GNOME AppIndicator."""

    def __init__(
        self,
        on_toggle_window: Callable[[], None],
        on_select_preset: Callable[[int], None],
        on_select_clock: Callable[[], None],
        on_select_music: Callable[[], None],
        on_toggle_power: Callable[[bool], None],
        on_toggle_rgb: Callable[[bool], None],
        on_quit: Callable[[], None],
        get_state: Callable[[], dict],
    ) -> None:
        self._on_toggle_window = on_toggle_window
        self._on_select_preset = on_select_preset
        self._on_select_clock = on_select_clock
        self._on_select_music = on_select_music
        self._on_toggle_power = on_toggle_power
        self._on_toggle_rgb = on_toggle_rgb
        self._on_quit = on_quit
        self._get_state = get_state

        self._conn: Gio.DBusConnection | None = None
        self._sni_reg_id: int = 0
        self._menu_reg_id: int = 0
        self._watch_id: int = 0
        self._revision: int = 1

        self._icon_theme_dir = str(Path.home() / ".local" / "share" / "icons")
        self._icon_name = f"{APP_ID}-symbolic"

    def start(self) -> bool:
        try:
            self._conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return False

        sni_info = Gio.DBusNodeInfo.new_for_xml(_SNI_XML)
        menu_info = Gio.DBusNodeInfo.new_for_xml(_MENU_XML)

        self._sni_reg_id = self._conn.register_object(
            _SNI_PATH,
            sni_info.interfaces[0],
            self._handle_sni_call,
            self._handle_sni_get_prop,
            None,
        )
        self._menu_reg_id = self._conn.register_object(
            _MENU_PATH,
            menu_info.interfaces[0],
            self._handle_menu_call,
            self._handle_menu_get_prop,
            None,
        )

        # Watch the StatusNotifierWatcher so we re-register if GNOME Shell reloads.
        self._watch_id = Gio.bus_watch_name_on_connection(
            self._conn,
            "org.kde.StatusNotifierWatcher",
            Gio.BusNameWatcherFlags.NONE,
            self._on_watcher_appeared,
            None,
        )
        return True

    def stop(self) -> None:
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0
        if self._conn is not None:
            if self._sni_reg_id:
                self._conn.unregister_object(self._sni_reg_id)
                self._sni_reg_id = 0
            if self._menu_reg_id:
                self._conn.unregister_object(self._menu_reg_id)
                self._menu_reg_id = 0

    def notify_changed(self) -> None:
        """Refresh tray tooltip and D-Bus menu state."""
        if self._conn is None:
            return
        self._revision += 1
        try:
            self._conn.emit_signal(
                None,
                _MENU_PATH,
                "com.canonical.dbusmenu",
                "LayoutUpdated",
                GLib.Variant("(ui)", (self._revision, 0)),
            )
            self._conn.emit_signal(
                None,
                _SNI_PATH,
                "org.kde.StatusNotifierItem",
                "NewToolTip",
                None,
            )
        except GLib.Error:
            pass

    def _on_watcher_appeared(
        self, conn: Gio.DBusConnection, _name: str, _owner: str
    ) -> None:
        try:
            conn.call(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (_SNI_PATH,)),
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
                None,
            )
        except GLib.Error:
            pass

    # ------------------------------------------------------------------
    # org.kde.StatusNotifierItem handlers
    # ------------------------------------------------------------------

    def _handle_sni_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        method: str,
        _params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._on_toggle_window)
        invocation.return_value(None)

    def _handle_sni_get_prop(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        prop: str,
    ) -> GLib.Variant | None:
        st = self._get_state()
        subtitle = st.get("status_text", "ASUS ROG Azoth OLED")
        props = {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", APP_ID),
            "Title": GLib.Variant("s", APP_NAME),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconThemePath": GLib.Variant("s", self._icon_theme_dir),
            "IconName": GLib.Variant("s", self._icon_name),
            "OverlayIconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "AttentionMovieName": GLib.Variant("s", ""),
            "Menu": GLib.Variant("o", _MENU_PATH),
            "ItemIsMenu": GLib.Variant("b", False),
            "ToolTip": GLib.Variant(
                "(sa(iiay)ss)", ("", [], APP_NAME, subtitle)
            ),
        }
        return props.get(prop)

    # ------------------------------------------------------------------
    # com.canonical.dbusmenu handlers
    # ------------------------------------------------------------------

    def _menu_items(self) -> list[tuple[int, dict[str, GLib.Variant]]]:
        st = self._get_state()
        visible = bool(st.get("window_visible", True))
        oled_on = bool(st.get("oled_on", True))
        rgb_on = bool(st.get("rgb_on", True))
        mode = st.get("oled_mode", "preset")
        preset = int(st.get("oled_preset", 0))
        connected = bool(st.get("connected", False))

        items: list[tuple[int, dict[str, GLib.Variant]]] = [
            (
                1,
                {
                    "label": GLib.Variant("s", "Hide Window" if visible else "Show Window"),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                2,
                {
                    "type": GLib.Variant("s", "separator"),
                    "visible": GLib.Variant("b", True),
                },
            ),
        ]

        for idx in range(protocol.OLED_PRESET_COUNT):
            active = oled_on and mode == "preset" and preset == idx
            items.append(
                (
                    10 + idx,
                    {
                        "label": GLib.Variant("s", f"Animation {idx + 1}"),
                        "toggle-type": GLib.Variant("s", "radio"),
                        "toggle-state": GLib.Variant("i", 1 if active else 0),
                        "enabled": GLib.Variant("b", connected),
                        "visible": GLib.Variant("b", True),
                    },
                )
            )

        items.extend(
            [
                (
                    20,
                    {
                        "label": GLib.Variant("s", "Live Clock"),
                        "toggle-type": GLib.Variant("s", "radio"),
                        "toggle-state": GLib.Variant(
                            "i", 1 if (oled_on and mode == "clock") else 0
                        ),
                        "enabled": GLib.Variant("b", connected),
                        "visible": GLib.Variant("b", True),
                    },
                ),
                (
                    21,
                    {
                        "label": GLib.Variant("s", "Audio Visualizer"),
                        "toggle-type": GLib.Variant("s", "radio"),
                        "toggle-state": GLib.Variant(
                            "i", 1 if (oled_on and mode == "music") else 0
                        ),
                        "enabled": GLib.Variant("b", connected),
                        "visible": GLib.Variant("b", True),
                    },
                ),
                (
                    29,
                    {
                        "type": GLib.Variant("s", "separator"),
                        "visible": GLib.Variant("b", True),
                    },
                ),
                (
                    30,
                    {
                        "label": GLib.Variant("s", "OLED Display On"),
                        "toggle-type": GLib.Variant("s", "checkmark"),
                        "toggle-state": GLib.Variant("i", 1 if oled_on else 0),
                        "enabled": GLib.Variant("b", connected),
                        "visible": GLib.Variant("b", True),
                    },
                ),
                (
                    31,
                    {
                        "label": GLib.Variant("s", "RGB Lighting On"),
                        "toggle-type": GLib.Variant("s", "checkmark"),
                        "toggle-state": GLib.Variant("i", 1 if rgb_on else 0),
                        "enabled": GLib.Variant("b", connected),
                        "visible": GLib.Variant("b", True),
                    },
                ),
                (
                    39,
                    {
                        "type": GLib.Variant("s", "separator"),
                        "visible": GLib.Variant("b", True),
                    },
                ),
                (
                    99,
                    {
                        "label": GLib.Variant("s", "Quit"),
                        "enabled": GLib.Variant("b", True),
                        "visible": GLib.Variant("b", True),
                    },
                ),
            ]
        )
        return items

    def _build_layout_tuple(self, parent_id: int) -> tuple[int, dict[str, GLib.Variant], list[GLib.Variant]]:
        if parent_id != 0:
            item_map = dict(self._menu_items())
            props = item_map.get(parent_id, {})
            return (parent_id, props, [])

        children = [
            GLib.Variant("(ia{sv}av)", (item_id, props, []))
            for item_id, props in self._menu_items()
        ]
        root_props = {"children-display": GLib.Variant("s", "submenu")}
        return (0, root_props, children)

    def _dispatch_menu_click(self, item_id: int) -> None:
        if item_id == 1:
            self._on_toggle_window()
        elif 10 <= item_id < 10 + protocol.OLED_PRESET_COUNT:
            self._on_select_preset(item_id - 10)
        elif item_id == 20:
            self._on_select_clock()
        elif item_id == 21:
            self._on_select_music()
        elif item_id == 30:
            st = self._get_state()
            self._on_toggle_power(not bool(st.get("oled_on", True)))
        elif item_id == 31:
            st = self._get_state()
            self._on_toggle_rgb(not bool(st.get("rgb_on", True)))
        elif item_id == 99:
            self._on_quit()

    def _handle_menu_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        method: str,
        params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if method == "GetLayout":
            parent_id = params.unpack()[0]
            layout = self._build_layout_tuple(parent_id)
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, layout)))
        elif method == "GetGroupProperties":
            ids = params.unpack()[0]
            item_map = dict(self._menu_items())
            result = [(i, item_map[i]) for i in ids if i in item_map]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            item_map = dict(self._menu_items())
            val = item_map.get(item_id, {}).get(name, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (val,)))
        elif method == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            if event_id == "clicked":
                GLib.idle_add(self._dispatch_menu_click, item_id)
            invocation.return_value(None)
        elif method == "EventGroup":
            events = params.unpack()[0]
            for item_id, event_id, _data, _ts in events:
                if event_id == "clicked":
                    GLib.idle_add(self._dispatch_menu_click, item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)

    def _handle_menu_get_prop(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        prop: str,
    ) -> GLib.Variant | None:
        props = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", [self._icon_theme_dir]),
        }
        return props.get(prop)
