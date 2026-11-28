"""Headless Cairo renderer for custom 208x64 ROG Azoth OLED clock faces.

Imports only stdlib + pycairo (no GTK/Adwaita) so it runs cleanly inside both
the GUI preview widget and the headless `azoth-clock.service` daemon.
"""

from __future__ import annotations

import datetime
import math

import cairo

from azoth_control.device.protocol import (
    CLOCK_STYLE_ANALOG,
    CLOCK_STYLE_MINIMAL,
    CLOCK_STYLE_MODERN,
    CLOCK_STYLE_RETRO,
    OLED_BYTES_PER_ROW,
    OLED_FRAME_BYTES,
    OLED_HEIGHT,
    OLED_WIDTH,
)

_SEG_DIGITS = {
    "0": 0b0111111,
    "1": 0b0000110,
    "2": 0b1011011,
    "3": 0b1001111,
    "4": 0b1100110,
    "5": 0b1101101,
    "6": 0b1111101,
    "7": 0b0000111,
    "8": 0b1111111,
    "9": 0b1101111,
}


def _pack_surface(surf: cairo.ImageSurface) -> bytes:
    """Pack a 208x64 Cairo ARGB32 surface into 4-bit grayscale OLED bytes.

    ROG Azoth panel nibble order: low nibble = left/even pixel, high nibble = right/odd pixel.
    """
    buf = surf.get_data()
    out = bytearray(OLED_FRAME_BYTES)
    stride = surf.get_stride()

    for y in range(OLED_HEIGHT):
        row_src = y * stride
        row_dst = y * OLED_BYTES_PER_ROW
        for x_pair in range(OLED_BYTES_PER_ROW):
            x0 = x_pair * 2
            x1 = x0 + 1

            # BGRA byte order on little-endian ARGB32; grayscale uses luminance
            off0 = row_src + x0 * 4
            g0 = (buf[off0 + 2] * 77 + buf[off0 + 1] * 150 + buf[off0] * 29) >> 8
            l0 = max(0, min(15, (g0 * 15 + 127) // 255))

            off1 = row_src + x1 * 4
            g1 = (buf[off1 + 2] * 77 + buf[off1 + 1] * 150 + buf[off1] * 29) >> 8
            l1 = max(0, min(15, (g1 * 15 + 127) // 255))

            out[row_dst + x_pair] = (l1 << 4) | l0

    return bytes(out)


def _draw_centered_text(
    cr: cairo.Context,
    x0: float,
    y0: float,
    w: float,
    h: float,
    text: str,
    alpha: float,
    size: float,
    y_offset: float = 0.0,
    family: str = "monospace",
    bold: bool = True,
) -> None:
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    cr.select_font_face(family, cairo.FONT_SLANT_NORMAL, weight)
    cr.set_font_size(size)
    ext = cr.text_extents(text)
    tx = x0 + (w - ext.width) / 2.0 - ext.x_bearing
    ty = y0 + (h - ext.height) / 2.0 - ext.y_bearing + y_offset
    cr.set_source_rgba(1.0, 1.0, 1.0, alpha)
    cr.move_to(tx, ty)
    cr.show_text(text)


def _draw_modern(cr: cairo.Context, dt: datetime.datetime, use_24h: bool) -> None:
    if use_24h:
        time_str = dt.strftime("%H:%M")
        size = 30.0
    else:
        time_str = dt.strftime("%-I:%M %p")
        size = 25.0
    _draw_centered_text(cr, 0, 0, OLED_WIDTH, OLED_HEIGHT, time_str, 1.0, size, -9.0)
    _draw_centered_text(
        cr,
        0,
        0,
        OLED_WIDTH,
        OLED_HEIGHT,
        dt.strftime("%Y-%m-%d  %a").upper(),
        0.72,
        11.0,
        19.0,
    )


def _draw_minimal(cr: cairo.Context, dt: datetime.datetime, use_24h: bool) -> None:
    if use_24h:
        _draw_centered_text(
            cr, 0, 0, OLED_WIDTH, OLED_HEIGHT, dt.strftime("%H:%M"), 1.0, 46.0, 0.0
        )
        return

    time_str = dt.strftime("%-I:%M")
    ampm = dt.strftime("%p")
    cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(40.0)
    t_ext = cr.text_extents(time_str)

    cr.set_font_size(13.0)
    a_ext = cr.text_extents(ampm)

    gap = 8.0
    total_w = t_ext.width + gap + a_ext.width
    start_x = (OLED_WIDTH - total_w) / 2.0

    cr.set_font_size(40.0)
    cr.set_source_rgba(1.0, 1.0, 1.0, 1.0)
    tx = start_x - t_ext.x_bearing
    ty = (OLED_HEIGHT - t_ext.height) / 2.0 - t_ext.y_bearing
    cr.move_to(tx, ty)
    cr.show_text(time_str)

    cr.set_font_size(13.0)
    cr.set_source_rgba(1.0, 1.0, 1.0, 0.78)
    ax = start_x + t_ext.width + gap - a_ext.x_bearing
    ay = ty
    cr.move_to(ax, ay)
    cr.show_text(ampm)


def _fill_h_seg(cr: cairo.Context, x: float, y: float, w: float, t: float) -> None:
    ht = t / 2.0
    cr.move_to(x + ht, y)
    cr.line_to(x + w - ht, y)
    cr.line_to(x + w, y + ht)
    cr.line_to(x + w - ht, y + t)
    cr.line_to(x + ht, y + t)
    cr.line_to(x, y + ht)
    cr.close_path()
    cr.fill()


def _fill_v_seg(cr: cairo.Context, x: float, y: float, h: float, t: float) -> None:
    ht = t / 2.0
    cr.move_to(x + ht, y)
    cr.line_to(x + t, y + ht)
    cr.line_to(x + t, y + h - ht)
    cr.line_to(x + ht, y + h)
    cr.line_to(x, y + h - ht)
    cr.line_to(x, y + ht)
    cr.close_path()
    cr.fill()


def _draw_seven_seg_digit(
    cr: cairo.Context, ch: str, x: float, y: float, w: float, h: float, t: float
) -> None:
    mask = _SEG_DIGITS.get(ch, 0)
    half_h = (h - t) / 2.0
    gap = 1.3

    segs = (
        (0, lambda: _fill_h_seg(cr, x + gap, y, w - 2 * gap, t)),  # a
        (1, lambda: _fill_v_seg(cr, x + w - t, y + gap, half_h - gap, t)),  # b
        (2, lambda: _fill_v_seg(cr, x + w - t, y + half_h + gap, half_h - gap, t)),  # c
        (3, lambda: _fill_h_seg(cr, x + gap, y + h - t, w - 2 * gap, t)),  # d
        (4, lambda: _fill_v_seg(cr, x, y + half_h + gap, half_h - gap, t)),  # e
        (5, lambda: _fill_v_seg(cr, x, y + gap, half_h - gap, t)),  # f
        (6, lambda: _fill_h_seg(cr, x + gap, y + (h - t) / 2.0, w - 2 * gap, t)),  # g
    )
    for bit, draw_fn in segs:
        if mask & (1 << bit):
            cr.set_source_rgba(1.0, 1.0, 1.0, 1.0)
            draw_fn()


def _draw_retro(cr: cairo.Context, dt: datetime.datetime, use_24h: bool) -> None:
    if use_24h:
        hh = dt.strftime("%H")
        ampm = ""
    else:
        h12 = dt.hour % 12 or 12
        hh = f"{h12:2d}"
        ampm = dt.strftime("%p")
    mm = dt.strftime("%M")

    dw, dh, thick = 24.0, 38.0, 4.5
    digit_gap = 7.0
    colon_w = 12.0

    # Total width of 4 digits + colon (+ AM/PM column if 12h)
    digits_w = dw * 4 + digit_gap * 2 + colon_w
    ampm_w = 24.0 if ampm else 0.0
    total_w = digits_w + (6.0 + ampm_w if ampm else 0.0)
    x0 = (OLED_WIDTH - total_w) / 2.0
    y0 = 6.0

    # Digits
    positions = (
        x0,
        x0 + dw + digit_gap,
        x0 + 2 * dw + digit_gap + colon_w,
        x0 + 3 * dw + 2 * digit_gap + colon_w,
    )
    for ch, dx in zip((hh[0], hh[1], mm[0], mm[1]), positions):
        if ch != " ":
            _draw_seven_seg_digit(cr, ch, dx, y0, dw, dh, thick)

    # Colon dots
    cx = x0 + 2 * dw + digit_gap + colon_w / 2.0
    cr.set_source_rgba(1.0, 1.0, 1.0, 1.0)
    cr.rectangle(cx - 2.0, y0 + dh * 0.28 - 2.0, 4.0, 4.0)
    cr.rectangle(cx - 2.0, y0 + dh * 0.72 - 2.0, 4.0, 4.0)
    cr.fill()

    if ampm:
        cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(11.0)
        ax = x0 + digits_w + 6.0
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.95 if ampm == "AM" else 0.22)
        cr.move_to(ax, y0 + 13.0)
        cr.show_text("AM")
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.95 if ampm == "PM" else 0.22)
        cr.move_to(ax, y0 + 31.0)
        cr.show_text("PM")

    _draw_centered_text(
        cr,
        0,
        48,
        OLED_WIDTH,
        16,
        dt.strftime("%a  %b %d  %Y").upper(),
        0.65,
        10.0,
        0.0,
    )


def _draw_analog(cr: cairo.Context, dt: datetime.datetime, use_24h: bool) -> None:
    cx, cy, radius = 34.0, 32.0, 27.0

    # Dial ring
    cr.set_source_rgba(1.0, 1.0, 1.0, 0.85)
    cr.set_line_width(1.6)
    cr.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
    cr.stroke()

    # 12 hour tick marks
    for i in range(12):
        ang = i * (math.pi / 6.0) - math.pi / 2.0
        inner = radius - (5.0 if i % 3 == 0 else 2.8)
        cr.set_line_width(1.8 if i % 3 == 0 else 1.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.95 if i % 3 == 0 else 0.55)
        cr.move_to(cx + math.cos(ang) * inner, cy + math.sin(ang) * inner)
        cr.line_to(cx + math.cos(ang) * (radius - 1.0), cy + math.sin(ang) * (radius - 1.0))
        cr.stroke()

    # Hour hand
    hr_val = (dt.hour % 12) + dt.minute / 60.0
    hr_ang = hr_val * (math.pi / 6.0) - math.pi / 2.0
    cr.set_source_rgba(1.0, 1.0, 1.0, 1.0)
    cr.set_line_width(2.4)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.move_to(cx, cy)
    cr.line_to(cx + math.cos(hr_ang) * (radius * 0.52), cy + math.sin(hr_ang) * (radius * 0.52))
    cr.stroke()

    # Minute hand
    min_ang = dt.minute * (math.pi / 30.0) - math.pi / 2.0
    cr.set_line_width(1.6)
    cr.move_to(cx, cy)
    cr.line_to(cx + math.cos(min_ang) * (radius * 0.78), cy + math.sin(min_ang) * (radius * 0.78))
    cr.stroke()

    # Center pivot
    cr.arc(cx, cy, 2.2, 0.0, 2.0 * math.pi)
    cr.fill()

    # Right side digital time + date
    rx = 72.0
    rw = OLED_WIDTH - rx - 4.0
    time_str = dt.strftime("%H:%M") if use_24h else dt.strftime("%-I:%M %p")
    t_size = 24.0 if use_24h else 19.0
    _draw_centered_text(cr, rx, 0, rw, OLED_HEIGHT, time_str, 1.0, t_size, -9.0)
    _draw_centered_text(
        cr,
        rx,
        0,
        rw,
        OLED_HEIGHT,
        dt.strftime("%a %b %d").upper(),
        0.70,
        11.0,
        16.0,
    )


def render_clock_frame(
    style: str,
    when: datetime.datetime | None = None,
    use_24h: bool = True,
) -> bytes:
    """Render a 208x64 4-bit grayscale OLED clock frame for the given style."""
    dt = when or datetime.datetime.now()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, OLED_WIDTH, OLED_HEIGHT)
    cr = cairo.Context(surf)
    cr.set_source_rgb(0.0, 0.0, 0.0)
    cr.paint()

    if style == CLOCK_STYLE_RETRO:
        _draw_retro(cr, dt, use_24h)
    elif style == CLOCK_STYLE_MINIMAL:
        _draw_minimal(cr, dt, use_24h)
    elif style == CLOCK_STYLE_ANALOG:
        _draw_analog(cr, dt, use_24h)
    else:
        # CLOCK_STYLE_MODERN (default)
        _draw_modern(cr, dt, use_24h)

    surf.flush()
    return _pack_surface(surf)
