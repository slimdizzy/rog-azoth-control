"""ASUS ROG Azoth vendor HID protocol (64-byte reports, usage page 0xFF00).

Only uses configuration and OLED display commands matching official Armoury Crate
traffic; never writes or flashes keyboard firmware.
"""

from __future__ import annotations

import datetime
import struct
from dataclasses import dataclass
from typing import Sequence

REPORT_SIZE = 64

# OLED panel specifications
OLED_WIDTH = 208
OLED_HEIGHT = 64
OLED_BYTES_PER_ROW = OLED_WIDTH // 2  # 4-bit grayscale, 2 pixels per byte
OLED_FRAME_BYTES = OLED_BYTES_PER_ROW * OLED_HEIGHT  # 6,656 bytes
OLED_CHUNK_WIRED = 60
OLED_CHUNK_RECEIVER = 59  # Report ID takes 1 byte on the Omni receiver

# Built-in firmware animations stored on the keyboard (0..4)
OLED_PRESET_COUNT = 5

# Audio spectrum styles (0x67)
MUSIC_STYLE_BARS = 1
MUSIC_STYLE_MIRRORED = 2
MUSIC_STYLE_LINE = 3
MUSIC_STYLES = (
    (MUSIC_STYLE_BARS, "Bars"),
    (MUSIC_STYLE_MIRRORED, "Mirrored"),
    (MUSIC_STYLE_LINE, "Line"),
)

# Clock display styles
CLOCK_STYLE_MODERN = "modern"
CLOCK_STYLE_RETRO = "retro"
CLOCK_STYLE_MINIMAL = "minimal"
CLOCK_STYLE_ANALOG = "analog"
CLOCK_STYLE_FIRMWARE = "firmware"
CLOCK_STYLES = (
    (CLOCK_STYLE_MODERN, "Clean Modern"),
    (CLOCK_STYLE_RETRO, "7-Segment Retro"),
    (CLOCK_STYLE_MINIMAL, "Minimal Large"),
    (CLOCK_STYLE_ANALOG, "Analog + Digital"),
    (CLOCK_STYLE_FIRMWARE, "Firmware Native"),
)
CLOCK_STYLE_IDS = tuple(sid for sid, _ in CLOCK_STYLES)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def report(prefix: bytes | Sequence[int]) -> bytes:
    """Build a zero-padded 64-byte HID report."""
    raw = bytes(b & 0xFF for b in prefix)[:REPORT_SIZE]
    return raw.ljust(REPORT_SIZE, b"\x00")


# ---------------------------------------------------------------------------
# Core device queries & persistence
# ---------------------------------------------------------------------------

def save() -> bytes:
    """Persist the preceding configuration command(s) to keyboard onboard memory."""
    return report((0x50, 0x55))


def query_version() -> bytes:
    """Request firmware version string."""
    return report((0x12, 0x00))


def query_battery() -> bytes:
    """Request wireless battery percentage (0-100)."""
    return report((0x12, 0x01))


def is_rejected(reply: bytes) -> bool:
    """True when the keyboard replied with its standard rejection header (FF AA)."""
    return len(reply) >= 2 and reply[0] == 0xFF and reply[1] == 0xAA


def parse_version(reply: bytes, is_receiver: bool = False) -> str | None:
    offset = 11 if is_receiver else 4
    if len(reply) < offset + 3 or reply[0] != 0x12 or reply[1] != 0x00:
        return None
    b0, b1, b2 = reply[offset], reply[offset + 1], reply[offset + 2]
    if b0 == 0 and b1 == 0 and b2 == 0:
        return None
    return f"{b2}.{b1:02X}.{b0:02X}"


def parse_battery(reply: bytes) -> int | None:
    if len(reply) < 6 or reply[0] != 0x12 or reply[1] != 0x01:
        return None
    level = int(reply[5])
    return level if 0 <= level <= 100 else None


def parse_battery_voltage_mv(reply: bytes) -> int | None:
    """Extract battery cell voltage in millivolts from a 0x12 0x01 reply."""
    if len(reply) < 13 or reply[0] != 0x12 or reply[1] != 0x01:
        return None
    mv = int(reply[11]) | (int(reply[12]) << 8)
    return mv if 2500 <= mv <= 4500 else None


# ---------------------------------------------------------------------------
# OLED Display commands (Phase 1 — implemented)
# ---------------------------------------------------------------------------

def oled_power(on: bool) -> bytes:
    """Turn the OLED panel on or off (follow with save())."""
    return report((0x69, 0x00, 0x00, 0x00, 0x01 if on else 0x00))


def oled_brightness(percent: int) -> bytes:
    """Set OLED panel brightness 0-100% (follow with save())."""
    return report((0x68, 0x00, 0x00, 0x00, _clamp(percent, 0, 100)))


def oled_preset(index: int) -> bytes:
    """Select one of the 6 built-in firmware OLED animations (0-5, follow with save())."""
    return report((0x61, 0x00, 0x00, 0x00, _clamp(index, 0, OLED_PRESET_COUNT - 1)))


def oled_upload(
    frames: Sequence[bytes],
    delays_ms: Sequence[int],
    chunk: int = OLED_CHUNK_WIRED,
) -> list[bytes]:
    """Build the packet sequence to upload a custom image or GIF to the OLED.

    Returns [start_packet, *data_packets, end_packet]. Caller sends save() after.
    """
    if not frames:
        raise ValueError("At least one OLED frame is required")

    payload = bytearray()
    count = len(frames)
    payload += struct.pack("<H", count)
    for i in range(count):
        delay = _clamp(delays_ms[i] if i < len(delays_ms) else 100, 0, 0xFFFF)
        payload += struct.pack("<H", delay)

    for frame in frames:
        normalized = frame[:OLED_FRAME_BYTES].ljust(OLED_FRAME_BYTES, b"\x00")
        payload += normalized

    remainder = len(payload) % chunk
    if remainder:
        payload += b"\x00" * (chunk - remainder)

    packet_count = len(payload) // chunk
    packets: list[bytes] = [
        report((0x61, 0x01, 0x00, 0x00, packet_count & 0xFF, (packet_count >> 8) & 0xFF))
    ]
    for i in range(packet_count):
        countdown_index = packet_count - 1 - i
        header = bytes(
            (0x61, 0x02, countdown_index & 0xFF, (countdown_index >> 8) & 0xFF)
        )
        slice_bytes = bytes(payload[i * chunk : (i + 1) * chunk])
        packets.append(report(header + slice_bytes))

    packets.append(report((0x61, 0x03)))
    return packets


def clock_time(
    when: datetime.datetime | None = None,
    use_24h: bool = True,
) -> bytes:
    """Show date and time on the OLED (RAM-only; resend each minute).

    Byte 4 selects display format: 0x00 = 24-hour (no AM/PM),
    0x01 = 12-hour AM, 0x02 = 12-hour PM.
    """
    dt = when or datetime.datetime.now()
    if use_24h:
        fmt = 0x00
        hour = dt.hour
    else:
        fmt = 0x02 if dt.hour >= 12 else 0x01
        hour = dt.hour % 12 or 12
    return report(
        (
            0x63,
            0x00,
            0x00,
            0x00,
            fmt,
            dt.year & 0xFF,
            (dt.year >> 8) & 0xFF,
            dt.month,
            dt.day,
            hour,
            dt.minute,
        )
    )


def music_spectrum_start(style: int = MUSIC_STYLE_BARS) -> bytes:
    """Enter live audio spectrum mode (style: 1=Bars, 2=Mirrored, 3=Line)."""
    return report(
        (
            0x67,
            0x00,
            0x00,
            0x00,
            0x01,
            _clamp(style, 1, 3),
            0x00,
            0x00,
            0xD0,
            0x00,
            0x40,
            0x00,
        )
    )


def music_bands(bands: bytes | Sequence[int]) -> bytes:
    """Push 26 audio spectrum bar heights (0-255 each)."""
    raw = bytes(b & 0xFF for b in bands)[: REPORT_SIZE - 4]
    return report(bytes((0x67, 0x02, 0x00, 0x00)) + raw)


def oled_ram_image(
    frame: bytes,
    chunk: int = OLED_CHUNK_WIRED,
) -> list[bytes]:
    """Build the 0x67 RAM-only 208x64 bitmap packets (countdown idx, no flash commit)."""
    normalized = frame[:OLED_FRAME_BYTES].ljust(OLED_FRAME_BYTES, b"\x00")
    remainder = len(normalized) % chunk
    if remainder:
        normalized += b"\x00" * (chunk - remainder)

    packet_count = len(normalized) // chunk
    packets: list[bytes] = [
        report(
            (
                0x67,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                packet_count & 0xFF,
                (packet_count >> 8) & 0xFF,
                OLED_WIDTH & 0xFF,
                (OLED_WIDTH >> 8) & 0xFF,
                OLED_HEIGHT & 0xFF,
                (OLED_HEIGHT >> 8) & 0xFF,
            )
        )
    ]
    for i in range(packet_count):
        countdown_index = packet_count - 1 - i
        header = bytes(
            (0x67, 0x01, countdown_index & 0xFF, (countdown_index >> 8) & 0xFF)
        )
        slice_bytes = normalized[i * chunk : (i + 1) * chunk]
        packets.append(report(header + slice_bytes))
    return packets


# ---------------------------------------------------------------------------
# RGB Lighting commands (Phase 2 — implemented)
# ---------------------------------------------------------------------------

EFFECT_STATIC = 0
EFFECT_BREATHING = 1
EFFECT_COLOR_CYCLE = 2
EFFECT_REACTIVE = 3
EFFECT_RAINBOW = 4
EFFECT_RIPPLE = 5
EFFECT_STARRY_NIGHT = 6
EFFECT_QUICKSAND = 7
EFFECT_CURRENT = 8
EFFECT_RAINDROP = 9
EFFECT_COUNT = 10

COLOR_MODE_SINGLE = 0
COLOR_MODE_DOUBLE = 1
COLOR_MODE_RANDOM = 2

SPEED_LABELS = ("Fast", "Normal", "Slow")
THICKNESS_LABELS = ("Slim", "Normal", "Thick")
DIRECTION_ARROWS = ("→", "↘", "↓", "↙", "←", "↖", "↑", "↗")

_RAINBOW_HEAD = bytes.fromhex("070ef500ff1d0006ff")
_RAINBOW_MID = bytes.fromhex("2b00faff3901ff0048fff60056ff7807")
_RAINBOW_TAIL = bytes.fromhex("64ff000d")
_QUICKSAND_HEAD = bytes.fromhex("fffff60001ff0000faff")
_QUICKSAND_TAIL = bytes.fromhex("0006fff500ffff000d")


@dataclass(frozen=True)
class EffectInfo:
    effect: int
    name: str
    colors: bool
    random: bool
    speed: bool
    speeds: tuple[int, int, int]
    directions: tuple[int, ...]
    default_direction: int
    thickness: bool


EFFECTS: tuple[EffectInfo, ...] = (
    EffectInfo(EFFECT_STATIC, "Static", True, False, False, (0xFF, 0xFF, 0xFF), (), -1, False),
    EffectInfo(EFFECT_BREATHING, "Breathing", True, True, True, (0x0F, 0x1E, 0x2A), (), -1, False),
    EffectInfo(EFFECT_COLOR_CYCLE, "Color Cycle", False, False, True, (0x12, 0x1F, 0x3E), (), -1, False),
    EffectInfo(EFFECT_REACTIVE, "Reactive", True, True, False, (0x0F, 0x0F, 0x0F), (), -1, False),
    EffectInfo(EFFECT_RAINBOW, "Rainbow", False, False, True, (0x23, 0x3E, 0x55), (0, 1, 2, 3, 4, 5, 6, 7), 0, True),
    EffectInfo(EFFECT_RIPPLE, "Ripple", False, False, False, (0x64, 0x64, 0x64), (), -1, True),
    EffectInfo(EFFECT_STARRY_NIGHT, "Starry Night", True, True, True, (0x0A, 0x0F, 0x19), (), -1, False),
    EffectInfo(EFFECT_QUICKSAND, "Quicksand", False, False, False, (0x0F, 0x0F, 0x0F), (6, 2), 2, False),
    EffectInfo(EFFECT_CURRENT, "Current", True, True, True, (0x07, 0x0A, 0x0C), (), -1, False),
    EffectInfo(EFFECT_RAINDROP, "Raindrop", True, True, True, (0x0E, 0x14, 0x1B), (), -1, False),
)


def effect_info(effect: int) -> EffectInfo:
    return EFFECTS[_clamp(effect, 0, EFFECT_COUNT - 1)]


def parse_hex_color(
    value: str, fallback: tuple[int, int, int] = (255, 255, 255)
) -> tuple[int, int, int]:
    """Parse '#RRGGBB' or 'RRGGBB' into an (r, g, b) tuple."""
    s = (value or "").strip().lstrip("#")
    if len(s) != 6:
        return fallback
    try:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return (r, g, b)
    except ValueError:
        return fallback


def format_hex_color(rgb: tuple[int, int, int]) -> str:
    return f"#{_clamp(rgb[0], 0, 255):02x}{_clamp(rgb[1], 0, 255):02x}{_clamp(rgb[2], 0, 255):02x}"


@dataclass
class LightingSettings:
    effect: int = EFFECT_STATIC
    brightness: int = 100
    speed: int = 1
    color_mode: int = COLOR_MODE_SINGLE
    color1: tuple[int, int, int] = (255, 46, 99)
    color2: tuple[int, int, int] = (6, 214, 240)
    direction: int = 0
    thickness: int = 2


def _lighting_mode_byte(info: EffectInfo, color_mode: int) -> int:
    # Ripple and Quicksand only exist in Armoury's random mode.
    if info.effect in (EFFECT_RIPPLE, EFFECT_QUICKSAND):
        return 0x01
    if not info.colors and not info.random:
        return 0x00
    if color_mode == COLOR_MODE_RANDOM and info.random:
        return 0x01
    if color_mode == COLOR_MODE_DOUBLE and info.colors and info.effect != EFFECT_STATIC:
        return 0x10
    return 0x00


def lighting(s: LightingSettings) -> list[bytes]:
    """Build the 0x51 0x2C HID packet sequence for an onboard RGB lighting effect."""
    info = effect_info(s.effect)
    brightness = _clamp(s.brightness, 0, 100)
    speed = 0xFF if info.effect == EFFECT_STATIC else info.speeds[_clamp(s.speed, 0, 2)]
    mode = _lighting_mode_byte(info, s.color_mode)
    direction = s.direction if s.direction in info.directions else info.default_direction
    dir_byte = 0xFF if direction < 0 else (direction & 0xFF)
    thick = _clamp(s.thickness, 0, 2) if info.thickness else 0xFF

    if info.effect in (EFFECT_RAINBOW, EFFECT_RIPPLE):
        first = report(
            bytes((0x51, 0x2C, info.effect, 0x02, speed, brightness, mode, dir_byte, thick))
            + _RAINBOW_HEAD
        )
        middle = report(bytes((0x51, 0x2C, info.effect, 0x01)) + _RAINBOW_MID)
        last = report(bytes((0x51, 0x2C, info.effect, 0x00)) + _RAINBOW_TAIL)
        return [first, middle, last]

    if info.effect == EFFECT_QUICKSAND:
        first = report(
            bytes((0x51, 0x2C, info.effect, 0x01, speed, brightness, mode, dir_byte))
            + _QUICKSAND_HEAD
        )
        last = report(bytes((0x51, 0x2C, info.effect, 0x00)) + _QUICKSAND_TAIL)
        return [first, last]

    buf = bytearray((0x51, 0x2C, info.effect, 0x00, speed, brightness, mode, dir_byte, thick))
    if info.colors:
        buf.extend(c & 0xFF for c in s.color1)
        # Armoury keeps sending the second color in random mode too.
        if mode in (0x10, 0x01):
            buf.extend(c & 0xFF for c in s.color2)
    return [report(buf)]


def lighting_off() -> bytes:
    """Turn off keyboard RGB backlighting (follow with save())."""
    return report((0x51, 0x2C, 0x00, 0x00, 0xFF, 0x04, 0x00, 0xFF, 0xFF, 0x00, 0x00, 0x00))


# ---------------------------------------------------------------------------
# Key Remapping commands (Phase 3 — implemented)
# ---------------------------------------------------------------------------

def remap_key(key: int, code: int, param: int = 0x00) -> bytes:
    """Remap a key position (PC/AT code) to a target action (follow with save())."""
    return report((0x51, 0x20, key & 0xFF, 0x00, code & 0xFF, param & 0xFF))


# ---------------------------------------------------------------------------
# Control Knob commands (Phase 4 — implemented)
# ---------------------------------------------------------------------------

KNOB_VOLUME = 0x00
KNOB_MEDIA = 0x01
KNOB_KEYBOARD_BRIGHTNESS = 0x02
KNOB_OLED_BRIGHTNESS = 0x03
KNOB_EFFECT = 0x04
KNOB_CUSTOM = 0x07

KNOB_FUNCTIONS: tuple[tuple[int, str, str, bool], ...] = (
    (KNOB_VOLUME, "System Volume", "Adjust volume up/down and press to mute", True),
    (KNOB_MEDIA, "Media Track", "Skip next/previous track and press to play or pause", True),
    (KNOB_KEYBOARD_BRIGHTNESS, "Keyboard Brightness", "Adjust RGB backlighting brightness", True),
    (KNOB_OLED_BRIGHTNESS, "OLED Brightness", "Adjust OLED display brightness", True),
    (KNOB_EFFECT, "Lighting Effect", "Cycle onboard RGB lighting effects", True),
    (KNOB_CUSTOM, "Custom Function", "Use your own turn up, press, and turn down bindings", False),
)

KNOB_SCROLL_UP = 0xA4
KNOB_CLICK = 0xA5
KNOB_SCROLL_DOWN = 0xA6

KNOB_SLOTS: tuple[tuple[int, str, str], ...] = (
    (KNOB_SCROLL_UP, "Turn Up", "Action sent when nudging the 3-way knob upward"),
    (KNOB_CLICK, "Press", "Action sent when pressing the knob inward"),
    (KNOB_SCROLL_DOWN, "Turn Down", "Action sent when nudging the 3-way knob downward"),
)


def knob_function(function: int, enabled: bool) -> bytes:
    """Enable or disable a function in the 3-way control knob carousel (follow with save())."""
    return report((0x71, 0x00, 0x00, 0x00, function & 0xFF, 0x01 if enabled else 0x00))


def knob_custom(slot: int, code: int, param: int = 0x00) -> bytes:
    """Assign a custom action to a control knob slot (follow with save())."""
    return report(
        (0x71, 0x01, 0x00, 0x00, KNOB_CUSTOM, slot & 0xFF, 0x00, code & 0xFF, param & 0xFF)
    )


# ---------------------------------------------------------------------------
# Power, Debounce & Onboard Profiles (Phase 5)
# ---------------------------------------------------------------------------

SLEEP_NEVER = 0xFF
SLEEP_OPTIONS: tuple[tuple[int, str], ...] = (
    (0, "1 min"),
    (1, "2 min"),
    (2, "3 min"),
    (3, "5 min"),
    (4, "10 min"),
    (SLEEP_NEVER, "Never"),
)
DEFAULT_SLEEP_TIMEOUT = 1  # 2 min

BATTERY_ALERT_OPTIONS: tuple[tuple[int, str], ...] = (
    (10, "10%"),
    (20, "20%"),
    (30, "30%"),
    (40, "40%"),
    (50, "50%"),
)
DEFAULT_BATTERY_ALERT = 20

POWER_SAVING_OPTIONS: tuple[tuple[int, str], ...] = (
    (0, "Off"),
    (1, "Lights Off"),
    (2, "Dim Lights"),
)
DEFAULT_POWER_SAVING = 0

DEBOUNCE_OPTIONS: tuple[tuple[int, str], ...] = (
    (15, "15 ms"),
    (20, "20 ms"),
    (25, "25 ms"),
    (30, "30 ms"),
    (35, "35 ms"),
    (40, "40 ms"),
    (45, "45 ms"),
    (50, "50 ms"),
)
DEFAULT_DEBOUNCE_MS = 20

DEFAULT_PROFILE = 6
PROFILE_OPTIONS: tuple[tuple[int, str], ...] = (
    (1, "Profile 1"),
    (2, "Profile 2"),
    (3, "Profile 3"),
    (4, "Profile 4"),
    (5, "Profile 5"),
    (DEFAULT_PROFILE, "Default"),
)


def sleep_timeout(index: int) -> bytes:
    """Set wireless sleep timeout index (0..4 for 1/2/3/5/10 min, 0xFF for Never)."""
    value = SLEEP_NEVER if index == SLEEP_NEVER else _clamp(index, 0, 4)
    return report((0x51, 0x38, 0x00, 0x00, value))


def battery_alert(percent: int) -> bytes:
    """Set low battery alert threshold percentage (clamped 10..50)."""
    return report((0x51, 0x3A, 0x00, 0x00, _clamp(percent, 10, 50)))


def power_saving(mode: int) -> bytes:
    """Set battery power-saving behavior (0=Off, 1=Lights Off, 2=Dim Lights)."""
    return report((0x51, 0x39, 0x00, 0x00, _clamp(mode, 0, 2)))


def debounce(ms: int) -> bytes:
    """Set switch debounce interval in milliseconds (clamped 15..50)."""
    return report((0x6C, 0x00, 0x00, 0x00, _clamp(ms, 15, 50)))


def switch_profile(profile: int) -> bytes:
    """Switch active onboard profile (1-5, or 6 for default)."""
    return report((0x51, 0x00, 0x00, 0x00, _clamp(profile, 1, 6)))
