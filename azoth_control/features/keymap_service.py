"""Onboard key remapping controller for the ASUS ROG Azoth."""

from __future__ import annotations

from azoth_control.config import AppState
from azoth_control.device import keymap, protocol
from azoth_control.features.oled_service import OledController


class KeymapController:
    """Manages persistent per-key remaps in ROG Azoth onboard memory."""

    def __init__(self, state: AppState, device: OledController) -> None:
        self.state = state
        self._device = device

    def action_for(self, key_code: int) -> keymap.KeyAction:
        pair = self.state.key_remaps.get(str(int(key_code)))
        if not pair or len(pair) != 2:
            return keymap.DEFAULT_ACTION
        return keymap.KeyAction(int(pair[0]) & 0xFF, int(pair[1]) & 0xFF)

    def remapped_items(self) -> list[tuple[keymap.KeyDef, keymap.KeyAction]]:
        items: list[tuple[keymap.KeyDef, keymap.KeyAction]] = []
        for k in keymap.LAYOUT:
            action = self.action_for(k.code)
            if not action.is_default:
                items.append((k, action))
        return items

    def remap(self, key_code: int, code: int, param: int = 0x00) -> bool:
        if keymap.find_key(key_code) is None:
            return False
        action = keymap.KeyAction(code & 0xFF, param & 0xFF)
        if action == self.action_for(key_code):
            return True

        packets = [
            protocol.remap_key(key_code, action.code, action.param),
            protocol.save(),
        ]
        if not self._device.send_packets(packets):
            return False

        key_str = str(key_code & 0xFF)
        if action.is_default:
            self.state.key_remaps.pop(key_str, None)
        else:
            self.state.key_remaps[key_str] = [action.code, action.param]
        self.state.save()
        self._device.notify_changed()
        return True

    def reset_key(self, key_code: int) -> bool:
        return self.remap(key_code, 0xFF, 0x00)

    def reset_all(self) -> bool:
        packets = [protocol.remap_key(c, 0xFF, 0x00) for c in keymap.reset_codes()]
        packets.append(protocol.save())
        if not self._device.send_packets(packets):
            return False
        self.state.key_remaps.clear()
        self.state.save()
        self._device.notify_changed()
        return True
