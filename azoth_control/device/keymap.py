"""ROG Azoth ANSI 75% key layout (PC/AT key codes) and action definitions.

Used by Key Remapping (Phase 3) and Control Knob custom bindings (Phase 4).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KeyDef:
    code: int
    cap_label: str
    label: str
    x: float
    y: float
    width: float


@dataclass(frozen=True)
class KeyAction:
    code: int = 0xFF
    param: int = 0x00

    @property
    def is_default(self) -> bool:
        return self.code == 0xFF and self.param == 0x00


DEFAULT_ACTION = KeyAction(0xFF, 0x00)


@dataclass(frozen=True)
class ActionChoice:
    kind: str  # "default", "key", "media", "mouse", "shortcut"
    action: KeyAction
    label: str


# All 81 keys on the ROG Azoth ANSI 75% layout (total 16.25u x 6.25u)
LAYOUT: tuple[KeyDef, ...] = (
    # Row 0 (y=0.0)
    KeyDef(0x6E, "Esc", "Esc", 0.0, 0.0, 1.0),
    KeyDef(0x70, "F1", "F1", 1.25, 0.0, 1.0),
    KeyDef(0x71, "F2", "F2", 2.25, 0.0, 1.0),
    KeyDef(0x72, "F3", "F3", 3.25, 0.0, 1.0),
    KeyDef(0x73, "F4", "F4", 4.25, 0.0, 1.0),
    KeyDef(0x74, "F5", "F5", 5.5, 0.0, 1.0),
    KeyDef(0x75, "F6", "F6", 6.5, 0.0, 1.0),
    KeyDef(0x76, "F7", "F7", 7.5, 0.0, 1.0),
    KeyDef(0x77, "F8", "F8", 8.5, 0.0, 1.0),
    KeyDef(0x78, "F9", "F9", 9.75, 0.0, 1.0),
    KeyDef(0x79, "F10", "F10", 10.75, 0.0, 1.0),
    KeyDef(0x7A, "F11", "F11", 11.75, 0.0, 1.0),
    KeyDef(0x7B, "F12", "F12", 12.75, 0.0, 1.0),
    # Row 1 (y=1.25)
    KeyDef(0x01, "`", "` ~", 0.0, 1.25, 1.0),
    KeyDef(0x02, "1", "1", 1.0, 1.25, 1.0),
    KeyDef(0x03, "2", "2", 2.0, 1.25, 1.0),
    KeyDef(0x04, "3", "3", 3.0, 1.25, 1.0),
    KeyDef(0x05, "4", "4", 4.0, 1.25, 1.0),
    KeyDef(0x06, "5", "5", 5.0, 1.25, 1.0),
    KeyDef(0x07, "6", "6", 6.0, 1.25, 1.0),
    KeyDef(0x08, "7", "7", 7.0, 1.25, 1.0),
    KeyDef(0x09, "8", "8", 8.0, 1.25, 1.0),
    KeyDef(0x0A, "9", "9", 9.0, 1.25, 1.0),
    KeyDef(0x0B, "0", "0", 10.0, 1.25, 1.0),
    KeyDef(0x0C, "-", "-", 11.0, 1.25, 1.0),
    KeyDef(0x0D, "=", "=", 12.0, 1.25, 1.0),
    KeyDef(0x0F, "Bksp", "Backspace", 13.0, 1.25, 2.0),
    KeyDef(0x4B, "Ins", "Insert", 15.25, 1.25, 1.0),
    # Row 2 (y=2.25)
    KeyDef(0x10, "Tab", "Tab", 0.0, 2.25, 1.5),
    KeyDef(0x11, "Q", "Q", 1.5, 2.25, 1.0),
    KeyDef(0x12, "W", "W", 2.5, 2.25, 1.0),
    KeyDef(0x13, "E", "E", 3.5, 2.25, 1.0),
    KeyDef(0x14, "R", "R", 4.5, 2.25, 1.0),
    KeyDef(0x15, "T", "T", 5.5, 2.25, 1.0),
    KeyDef(0x16, "Y", "Y", 6.5, 2.25, 1.0),
    KeyDef(0x17, "U", "U", 7.5, 2.25, 1.0),
    KeyDef(0x18, "I", "I", 8.5, 2.25, 1.0),
    KeyDef(0x19, "O", "O", 9.5, 2.25, 1.0),
    KeyDef(0x1A, "P", "P", 10.5, 2.25, 1.0),
    KeyDef(0x1B, "[", "[", 11.5, 2.25, 1.0),
    KeyDef(0x1C, "]", "]", 12.5, 2.25, 1.0),
    KeyDef(0x1D, "\\", "\\", 13.5, 2.25, 1.5),
    KeyDef(0x4C, "Del", "Delete", 15.25, 2.25, 1.0),
    # Row 3 (y=3.25)
    KeyDef(0x1E, "Caps", "Caps Lock", 0.0, 3.25, 1.75),
    KeyDef(0x1F, "A", "A", 1.75, 3.25, 1.0),
    KeyDef(0x20, "S", "S", 2.75, 3.25, 1.0),
    KeyDef(0x21, "D", "D", 3.75, 3.25, 1.0),
    KeyDef(0x22, "F", "F", 4.75, 3.25, 1.0),
    KeyDef(0x23, "G", "G", 5.75, 3.25, 1.0),
    KeyDef(0x24, "H", "H", 6.75, 3.25, 1.0),
    KeyDef(0x25, "J", "J", 7.75, 3.25, 1.0),
    KeyDef(0x26, "K", "K", 8.75, 3.25, 1.0),
    KeyDef(0x27, "L", "L", 9.75, 3.25, 1.0),
    KeyDef(0x28, ";", ";", 10.75, 3.25, 1.0),
    KeyDef(0x29, "'", "'", 11.75, 3.25, 1.0),
    KeyDef(0x2B, "Enter", "Enter", 12.75, 3.25, 2.25),
    KeyDef(0x55, "PgUp", "Page Up", 15.25, 3.25, 1.0),
    # Row 4 (y=4.25)
    KeyDef(0x2C, "Shift", "Left Shift", 0.0, 4.25, 2.25),
    KeyDef(0x2E, "Z", "Z", 2.25, 4.25, 1.0),
    KeyDef(0x2F, "X", "X", 3.25, 4.25, 1.0),
    KeyDef(0x30, "C", "C", 4.25, 4.25, 1.0),
    KeyDef(0x31, "V", "V", 5.25, 4.25, 1.0),
    KeyDef(0x32, "B", "B", 6.25, 4.25, 1.0),
    KeyDef(0x33, "N", "N", 7.25, 4.25, 1.0),
    KeyDef(0x34, "M", "M", 8.25, 4.25, 1.0),
    KeyDef(0x35, ",", ",", 9.25, 4.25, 1.0),
    KeyDef(0x36, ".", ".", 10.25, 4.25, 1.0),
    KeyDef(0x37, "/", "/", 11.25, 4.25, 1.0),
    KeyDef(0x39, "Shift", "Right Shift", 12.25, 4.25, 1.75),
    KeyDef(0x53, "↑", "Arrow Up", 14.25, 4.25, 1.0),
    KeyDef(0x56, "PgDn", "Page Down", 15.25, 4.25, 1.0),
    # Row 5 (y=5.25)
    KeyDef(0x3A, "Ctrl", "Left Ctrl", 0.0, 5.25, 1.25),
    KeyDef(0x3B, "Win", "Super / Win", 1.25, 5.25, 1.25),
    KeyDef(0x3C, "Alt", "Left Alt", 2.5, 5.25, 1.25),
    KeyDef(0x3D, "Space", "Space", 3.75, 5.25, 6.25),
    KeyDef(0x3E, "Alt", "Right Alt", 10.0, 5.25, 1.0),
    KeyDef(0x9F, "Fn", "Fn", 11.0, 5.25, 1.0),
    KeyDef(0x40, "Ctrl", "Right Ctrl", 12.0, 5.25, 1.0),
    KeyDef(0x4F, "←", "Arrow Left", 13.25, 5.25, 1.0),
    KeyDef(0x54, "↓", "Arrow Down", 14.25, 5.25, 1.0),
    KeyDef(0x59, "→", "Arrow Right", 15.25, 5.25, 1.0),
)

_KEYS_BY_CODE: dict[int, KeyDef] = {k.code: k for k in LAYOUT}

SPECIAL_ACTIONS: tuple[ActionChoice, ...] = (
    ActionChoice("default", KeyAction(0xFF, 0x00), "Default"),
    ActionChoice("media", KeyAction(0xB8, 0x00), "Mute"),
    ActionChoice("media", KeyAction(0xBB, 0x00), "Volume Up"),
    ActionChoice("media", KeyAction(0xBC, 0x00), "Volume Down"),
    ActionChoice("media", KeyAction(0xB7, 0x00), "Play / Pause"),
    ActionChoice("media", KeyAction(0xB5, 0x00), "Previous Track"),
    ActionChoice("media", KeyAction(0xB4, 0x00), "Next Track"),
    ActionChoice("media", KeyAction(0xB6, 0x00), "Stop"),
    ActionChoice("mouse", KeyAction(0xF0, 0x01), "Left Click"),
    ActionChoice("mouse", KeyAction(0xF1, 0x01), "Right Click"),
    ActionChoice("shortcut", KeyAction(0xD3, 0x00), "Copilot"),
)

_SPECIAL_BY_ACTION: dict[KeyAction, ActionChoice] = {
    c.action: c for c in SPECIAL_ACTIONS
}


def find_key(code: int) -> KeyDef | None:
    return _KEYS_BY_CODE.get(int(code))


def reset_codes() -> tuple[int, ...]:
    return tuple(k.code for k in LAYOUT)


def action_kind(action: KeyAction) -> str:
    choice = _SPECIAL_BY_ACTION.get(action)
    if choice is not None:
        return choice.kind
    return "key"


def action_label(action: KeyAction) -> str:
    choice = _SPECIAL_BY_ACTION.get(action)
    if choice is not None:
        return choice.label
    k = find_key(action.code)
    if k is not None:
        return k.label
    return f"0x{action.code:02X}"


def action_cap_label(action: KeyAction) -> str:
    """Short label suitable for drawing inside a keycap."""
    choice = _SPECIAL_BY_ACTION.get(action)
    if choice is not None:
        short = {
            "Default": "",
            "Mute": "Mute",
            "Volume Up": "Vol+",
            "Volume Down": "Vol-",
            "Play / Pause": "Play",
            "Previous Track": "Prev",
            "Next Track": "Next",
            "Stop": "Stop",
            "Left Click": "LMB",
            "Right Click": "RMB",
            "Copilot": "Copilot",
        }
        return short.get(choice.label, choice.label)
    k = find_key(action.code)
    if k is not None:
        return k.cap_label
    return f"{action.code:02X}"
