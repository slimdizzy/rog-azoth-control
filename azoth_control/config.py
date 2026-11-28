"""Persistent JSON configuration for ROG Azoth Control."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from azoth_control.device import keymap
from azoth_control.device.protocol import (
    BATTERY_ALERT_OPTIONS,
    CLOCK_STYLE_IDS,
    CLOCK_STYLE_MODERN,
    DEBOUNCE_OPTIONS,
    DEFAULT_BATTERY_ALERT,
    DEFAULT_DEBOUNCE_MS,
    DEFAULT_POWER_SAVING,
    DEFAULT_PROFILE,
    DEFAULT_SLEEP_TIMEOUT,
    KNOB_FUNCTIONS,
    KNOB_SLOTS,
    OLED_PRESET_COUNT,
    POWER_SAVING_OPTIONS,
    PROFILE_OPTIONS,
    SLEEP_OPTIONS,
    format_hex_color,
    parse_hex_color,
)

_SAVE_LOCK = threading.Lock()
_KNOB_FUNC_IDS = {fid for fid, _, _, _ in KNOB_FUNCTIONS}
_KNOB_SLOT_IDS = {sid for sid, _, _ in KNOB_SLOTS}


def _default_knob_functions() -> dict[str, bool]:
    return {str(fid): default for fid, _, _, default in KNOB_FUNCTIONS}


def config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "azoth-control"


def config_path() -> Path:
    return config_dir() / "state.json"


@dataclass
class AppState:
    oled_on: bool = True
    oled_brightness: int = 80
    # Active mode: "preset", "image", "clock", "music"
    oled_mode: str = "preset"
    oled_preset: int = 0
    oled_image_path: str = ""
    music_style: int = 1  # 1=Bars, 2=Mirrored, 3=Line
    clock_format: str = "system"  # "system", "12h", "24h"
    clock_style: str = CLOCK_STYLE_MODERN
    close_to_tray: bool = True
    start_minimized: bool = False
    rgb_on: bool = True
    rgb_effect: int = 0
    rgb_brightness: int = 100
    rgb_speed: int = 1
    rgb_color_mode: int = 0
    rgb_color1: str = "#ff2e63"
    rgb_color2: str = "#06d6f0"
    rgb_direction: int = 0
    rgb_thickness: int = 2
    # Maps stringified PC/AT key code -> [action_code, action_param]
    key_remaps: dict[str, list[int]] = field(default_factory=dict)
    # Maps stringified knob function ID -> bool
    knob_functions: dict[str, bool] = field(default_factory=_default_knob_functions)
    # Maps stringified knob slot ID -> [action_code, action_param]
    knob_slots: dict[str, list[int]] = field(default_factory=dict)
    # Power, Debounce & Onboard Profiles (Phase 5)
    active_profile: int = DEFAULT_PROFILE
    sleep_timeout: int = DEFAULT_SLEEP_TIMEOUT
    battery_alert: int = DEFAULT_BATTERY_ALERT
    power_saving: int = DEFAULT_POWER_SAVING
    debounce_ms: int = DEFAULT_DEBOUNCE_MS

    def save(self) -> None:
        # Saves come from several worker threads (and possibly the CLI process);
        # a shared ".tmp" name let one writer's replace() steal another's file.
        with _SAVE_LOCK:
            path = config_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
            tmp.replace(path)

    @classmethod
    def load(cls) -> "AppState":
        path = config_path()
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        state = cls(**filtered)
        state.oled_brightness = max(0, min(100, int(state.oled_brightness)))
        state.oled_preset = max(0, min(OLED_PRESET_COUNT - 1, int(state.oled_preset)))
        state.music_style = max(1, min(3, int(state.music_style)))
        if state.oled_mode not in ("preset", "image", "clock", "music"):
            state.oled_mode = "preset"
        if state.clock_format not in ("system", "12h", "24h"):
            state.clock_format = "system"
        if state.clock_style not in CLOCK_STYLE_IDS:
            state.clock_style = CLOCK_STYLE_MODERN
        state.rgb_on = bool(state.rgb_on)
        state.rgb_effect = max(0, min(9, int(state.rgb_effect)))
        state.rgb_brightness = max(0, min(100, int(state.rgb_brightness)))
        state.rgb_speed = max(0, min(2, int(state.rgb_speed)))
        state.rgb_color_mode = max(0, min(2, int(state.rgb_color_mode)))
        state.rgb_color1 = format_hex_color(parse_hex_color(state.rgb_color1, (255, 46, 99)))
        state.rgb_color2 = format_hex_color(parse_hex_color(state.rgb_color2, (6, 214, 240)))
        state.rgb_direction = max(0, min(7, int(state.rgb_direction)))
        state.rgb_thickness = max(0, min(2, int(state.rgb_thickness)))
        state.key_remaps = cls._sanitize_key_remaps(state.key_remaps)
        state.knob_functions = cls._sanitize_knob_functions(state.knob_functions)
        state.knob_slots = cls._sanitize_knob_slots(state.knob_slots)
        state.active_profile = _valid_choice(state.active_profile, PROFILE_OPTIONS, DEFAULT_PROFILE)
        state.sleep_timeout = _valid_choice(state.sleep_timeout, SLEEP_OPTIONS, DEFAULT_SLEEP_TIMEOUT)
        state.battery_alert = _valid_choice(state.battery_alert, BATTERY_ALERT_OPTIONS, DEFAULT_BATTERY_ALERT)
        state.power_saving = _valid_choice(state.power_saving, POWER_SAVING_OPTIONS, DEFAULT_POWER_SAVING)
        state.debounce_ms = _valid_choice(state.debounce_ms, DEBOUNCE_OPTIONS, DEFAULT_DEBOUNCE_MS)
        return state

    @staticmethod
    def _sanitize_knob_functions(raw: object) -> dict[str, bool]:
        clean = _default_knob_functions()
        if not isinstance(raw, dict):
            return clean
        for k_str, val in raw.items():
            try:
                fid = int(k_str)
            except (TypeError, ValueError):
                continue
            if fid in _KNOB_FUNC_IDS and isinstance(val, bool):
                clean[str(fid)] = val
        return clean

    @staticmethod
    def _sanitize_knob_slots(raw: object) -> dict[str, list[int]]:
        if not isinstance(raw, dict):
            return {}
        clean: dict[str, list[int]] = {}
        for k_str, val in raw.items():
            try:
                sid = int(k_str)
            except (TypeError, ValueError):
                continue
            if sid not in _KNOB_SLOT_IDS:
                continue
            if not isinstance(val, (list, tuple)) or len(val) != 2:
                continue
            try:
                act_code = int(val[0]) & 0xFF
                act_param = int(val[1]) & 0xFF
            except (TypeError, ValueError):
                continue
            if act_code == 0xFF and act_param == 0x00:
                continue
            clean[str(sid)] = [act_code, act_param]
        return clean

    @staticmethod
    def _sanitize_key_remaps(raw: object) -> dict[str, list[int]]:
        if not isinstance(raw, dict):
            return {}
        clean: dict[str, list[int]] = {}
        for k_str, val in raw.items():
            try:
                key_code = int(k_str)
            except (TypeError, ValueError):
                continue
            if keymap.find_key(key_code) is None:
                continue
            if not isinstance(val, (list, tuple)) or len(val) != 2:
                continue
            try:
                act_code = int(val[0]) & 0xFF
                act_param = int(val[1]) & 0xFF
            except (TypeError, ValueError):
                continue
            if act_code == 0xFF and act_param == 0x00:
                continue
            clean[str(key_code)] = [act_code, act_param]
        return clean


def _valid_choice(value: object, options: tuple[tuple[int, str], ...], default: int) -> int:
    """Coerce a deserialized field against valid protocol option IDs."""
    if isinstance(value, bool):
        return default
    try:
        iv = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    valid = {opt_id for opt_id, _ in options}
    return iv if iv in valid else default
