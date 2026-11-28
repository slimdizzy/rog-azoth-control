"""Persistent JSON configuration for ROG Azoth Control."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from azoth_control.device.protocol import (
    CLOCK_STYLE_IDS,
    CLOCK_STYLE_MODERN,
    format_hex_color,
    parse_hex_color,
)

_SAVE_LOCK = threading.Lock()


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
        state.oled_preset = max(0, min(5, int(state.oled_preset)))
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
        return state
