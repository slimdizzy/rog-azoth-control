"""RGB lighting controller for the ASUS ROG Azoth."""

from __future__ import annotations

from azoth_control.config import AppState
from azoth_control.device import protocol
from azoth_control.features.oled_service import OledController


def resolve_effect(name_or_index: str) -> int | None:
    """Resolve an effect index ('0'-'9') or name ('rainbow', 'color-cycle', etc.)."""
    raw = (name_or_index or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        idx = int(raw)
        return idx if 0 <= idx < protocol.EFFECT_COUNT else None
    norm = raw.lower().replace("-", " ").replace("_", " ")
    for info in protocol.EFFECTS:
        if info.name.lower() == norm:
            return info.effect
    return None


class LightingController:
    """Manages onboard RGB lighting effects, brightness, speed, and colors."""

    def __init__(self, state: AppState, device: OledController) -> None:
        self.state = state
        self._device = device

    @staticmethod
    def settings_from_state(
        state: AppState, **overrides: object
    ) -> protocol.LightingSettings:
        effect = int(overrides.get("rgb_effect", state.rgb_effect))
        brightness = int(overrides.get("rgb_brightness", state.rgb_brightness))
        speed = int(overrides.get("rgb_speed", state.rgb_speed))
        color_mode = int(overrides.get("rgb_color_mode", state.rgb_color_mode))
        c1_hex = str(overrides.get("rgb_color1", state.rgb_color1))
        c2_hex = str(overrides.get("rgb_color2", state.rgb_color2))
        direction = int(overrides.get("rgb_direction", state.rgb_direction))
        thickness = int(overrides.get("rgb_thickness", state.rgb_thickness))
        return protocol.LightingSettings(
            effect=effect,
            brightness=brightness,
            speed=speed,
            color_mode=color_mode,
            color1=protocol.parse_hex_color(c1_hex, (255, 46, 99)),
            color2=protocol.parse_hex_color(c2_hex, (6, 214, 240)),
            direction=direction,
            thickness=thickness,
        )

    def _apply_candidate(self, **overrides: object) -> bool:
        rgb_on = bool(overrides.get("rgb_on", self.state.rgb_on))
        if not rgb_on:
            packets = [protocol.lighting_off(), protocol.save()]
        else:
            settings = self.settings_from_state(self.state, **overrides)
            packets = protocol.lighting(settings) + [protocol.save()]

        ok = self._device.send_packets(packets)
        if not ok:
            return False

        for field, value in overrides.items():
            setattr(self.state, field, value)
        self.state.save()
        self._device.notify_changed()
        return True

    def set_power(self, on: bool) -> bool:
        return self._apply_candidate(rgb_on=bool(on))

    def set_effect(self, effect: int) -> bool:
        idx = max(0, min(protocol.EFFECT_COUNT - 1, int(effect)))
        info = protocol.effect_info(idx)
        overrides: dict[str, object] = {"rgb_effect": idx, "rgb_on": True}
        if info.directions and self.state.rgb_direction not in info.directions:
            if info.default_direction >= 0:
                overrides["rgb_direction"] = info.default_direction
        return self._apply_candidate(**overrides)

    def set_brightness(self, percent: int) -> bool:
        val = max(0, min(100, int(percent)))
        return self._apply_candidate(rgb_brightness=val)

    def set_speed(self, speed: int) -> bool:
        val = max(0, min(2, int(speed)))
        return self._apply_candidate(rgb_speed=val)

    def set_color_mode(self, mode: int) -> bool:
        val = max(0, min(2, int(mode)))
        return self._apply_candidate(rgb_color_mode=val)

    def set_color1(self, hex_color: str) -> bool:
        norm = protocol.format_hex_color(
            protocol.parse_hex_color(hex_color, (255, 46, 99))
        )
        return self._apply_candidate(rgb_color1=norm)

    def set_color2(self, hex_color: str) -> bool:
        norm = protocol.format_hex_color(
            protocol.parse_hex_color(hex_color, (6, 214, 240))
        )
        return self._apply_candidate(rgb_color2=norm)

    def set_direction(self, direction: int) -> bool:
        val = max(0, min(7, int(direction)))
        return self._apply_candidate(rgb_direction=val)

    def set_thickness(self, thickness: int) -> bool:
        val = max(0, min(2, int(thickness)))
        return self._apply_candidate(rgb_thickness=val)
