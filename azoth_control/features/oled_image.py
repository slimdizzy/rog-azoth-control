"""Image and GIF encoder/decoder for the ROG Azoth 208x64 4-bit grayscale OLED."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageSequence

from azoth_control.device.protocol import (
    OLED_BYTES_PER_ROW,
    OLED_FRAME_BYTES,
    OLED_HEIGHT,
    OLED_WIDTH,
)

MAX_FRAMES = 32

# 4x4 Bayer ordered dithering matrix for smooth 16-level grayscale gradients
_BAYER_4X4 = (
    (0, 8, 2, 10),
    (12, 4, 14, 6),
    (3, 11, 1, 9),
    (15, 7, 13, 5),
)


@dataclass
class OledAnimation:
    frames: list[bytes]
    delays_ms: list[int]
    source_path: str = ""


def encode_frame(image: Image.Image) -> bytes:
    """Fit any Pillow Image onto 208x64 and pack as 4-bit grayscale (high nibble left)."""
    rgba = image.convert("RGBA")
    # Composite transparency onto pure black (OLED off pixels)
    bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    composited = Image.alpha_composite(bg, rgba).convert("RGB")

    # Preserve aspect ratio, centered on a 208x64 black canvas
    src_w, src_h = composited.size
    if src_w > 0 and src_h > 0:
        scale = min(OLED_WIDTH / src_w, OLED_HEIGHT / src_h)
        new_w = max(1, int(round(src_w * scale)))
        new_h = max(1, int(round(src_h * scale)))
        resized = composited.resize((new_w, new_h), Image.Resampling.LANCZOS)
    else:
        resized = Image.new("RGB", (OLED_WIDTH, OLED_HEIGHT), (0, 0, 0))
        new_w, new_h = OLED_WIDTH, OLED_HEIGHT

    canvas = Image.new("RGB", (OLED_WIDTH, OLED_HEIGHT), (0, 0, 0))
    canvas.paste(resized, ((OLED_WIDTH - new_w) // 2, (OLED_HEIGHT - new_h) // 2))
    gray = canvas.convert("L")
    pixels = gray.tobytes()

    out = bytearray(OLED_FRAME_BYTES)
    for y in range(OLED_HEIGHT):
        row_src = y * OLED_WIDTH
        row_dst = y * OLED_BYTES_PER_ROW
        bayer_row = _BAYER_4X4[y & 3]
        for x_pair in range(OLED_BYTES_PER_ROW):
            x0 = x_pair * 2
            x1 = x0 + 1

            g0 = pixels[row_src + x0]
            s0 = g0 * 15 + (bayer_row[x0 & 3] * 255) // 16 - 120
            l0 = max(0, min(15, (s0 + 127) // 255))

            g1 = pixels[row_src + x1]
            s1 = g1 * 15 + (bayer_row[x1 & 3] * 255) // 16 - 120
            l1 = max(0, min(15, (s1 + 127) // 255))

            out[row_dst + x_pair] = (l0 << 4) | l1

    return bytes(out)


def decode_frame_rgba(frame: bytes) -> bytes:
    """Decode a packed 4-bit OLED frame into 208x64 RGBA8888 bytes for GTK4 preview."""
    rgba = bytearray(OLED_WIDTH * OLED_HEIGHT * 4)
    padded = frame[:OLED_FRAME_BYTES].ljust(OLED_FRAME_BYTES, b"\x00")
    dst = 0
    for byte in padded:
        left = (byte >> 4) * 17
        right = (byte & 0x0F) * 17
        rgba[dst] = left
        rgba[dst + 1] = left
        rgba[dst + 2] = left
        rgba[dst + 3] = 255
        rgba[dst + 4] = right
        rgba[dst + 5] = right
        rgba[dst + 6] = right
        rgba[dst + 7] = 255
        dst += 8
    return bytes(rgba)


def load_animation(path: str | Path) -> OledAnimation:
    """Load a static image or animated GIF/WebP into OLED-ready frames."""
    p = Path(path)
    frames: list[bytes] = []
    delays: list[int] = []

    with Image.open(p) as img:
        is_animated = bool(getattr(img, "is_animated", False))
        if is_animated:
            for frame_img in ImageSequence.Iterator(img):
                if len(frames) >= MAX_FRAMES:
                    break
                frames.append(encode_frame(frame_img))
                duration = int(frame_img.info.get("duration", 100) or 100)
                delays.append(max(20, min(65535, duration)))
        else:
            frames.append(encode_frame(img))
            delays.append(1000)

    if not frames:
        raise ValueError(f"No readable frames in {p}")
    return OledAnimation(frames=frames, delays_ms=delays, source_path=str(p))
