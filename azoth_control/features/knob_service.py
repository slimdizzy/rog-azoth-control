"""Control Knob carousel and custom action controller for the ASUS ROG Azoth."""

from __future__ import annotations

from azoth_control.config import AppState, _default_knob_functions
from azoth_control.device import keymap, protocol
from azoth_control.features.oled_service import OledController

_VALID_FUNCTIONS = {fid for fid, _, _, _ in protocol.KNOB_FUNCTIONS}
_VALID_SLOTS = {sid for sid, _, _ in protocol.KNOB_SLOTS}


class KnobController:
    """Manages 3-way control knob carousel functions and custom slot bindings."""

    def __init__(self, state: AppState, device: OledController) -> None:
        self.state = state
        self._device = device

    def is_function_enabled(self, func_id: int) -> bool:
        default = next(
            (d for fid, _, _, d in protocol.KNOB_FUNCTIONS if fid == func_id),
            False,
        )
        return bool(self.state.knob_functions.get(str(int(func_id)), default))

    def slot_action(self, slot_id: int) -> keymap.KeyAction:
        pair = self.state.knob_slots.get(str(int(slot_id)))
        if not pair or len(pair) != 2:
            return keymap.DEFAULT_ACTION
        return keymap.KeyAction(int(pair[0]) & 0xFF, int(pair[1]) & 0xFF)

    def set_function(self, func_id: int, enabled: bool) -> bool:
        if func_id not in _VALID_FUNCTIONS:
            return False
        enabled = bool(enabled)
        if self.is_function_enabled(func_id) == enabled:
            return True

        packets = [protocol.knob_function(func_id, enabled), protocol.save()]
        if not self._device.send_packets(packets):
            return False

        self.state.knob_functions[str(func_id)] = enabled
        self.state.save()
        self._device.notify_changed()
        return True

    def set_slot(self, slot_id: int, code: int, param: int = 0x00) -> bool:
        if slot_id not in _VALID_SLOTS:
            return False
        action = keymap.KeyAction(code & 0xFF, param & 0xFF)
        if action == self.slot_action(slot_id):
            return True

        packets = [
            protocol.knob_custom(slot_id, action.code, action.param),
            protocol.save(),
        ]
        if not self._device.send_packets(packets):
            return False

        key_str = str(slot_id)
        if action.is_default:
            self.state.knob_slots.pop(key_str, None)
        else:
            self.state.knob_slots[key_str] = [action.code, action.param]
        self.state.save()
        self._device.notify_changed()
        return True

    def reset_slot(self, slot_id: int) -> bool:
        return self.set_slot(slot_id, 0xFF, 0x00)

    def reset_defaults(self) -> bool:
        packets = [
            protocol.knob_function(fid, default)
            for fid, _, _, default in protocol.KNOB_FUNCTIONS
        ]
        packets.extend(
            protocol.knob_custom(sid, 0xFF, 0x00) for sid, _, _ in protocol.KNOB_SLOTS
        )
        packets.append(protocol.save())
        if not self._device.send_packets(packets):
            return False

        self.state.knob_functions = _default_knob_functions()
        self.state.knob_slots.clear()
        self.state.save()
        self._device.notify_changed()
        return True
