from __future__ import annotations

import base64
import random
import struct
import zlib

# Exclude ambiguous characters (0/O, 1/I/L)
CAPTCHA_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

# 5x7 bitmap font definitions for uppercase ASCII + digits
FONT_5X7: dict[str, list[str]] = {
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "D": ["11100", "10010", "10001", "10001", "10001", "10010", "11100"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "J": ["00111", "00010", "00010", "00010", "00010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
}


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _encode_rgb_png(width: int, height: int, pixels: bytearray) -> bytes:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)  # Filter type 0 (None)
        start = y * stride
        raw.extend(pixels[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def generate_captcha(length: int = 4) -> tuple[str, str]:
    """Generate a (code, data:image/png;base64,...) captcha pair matching 140x56 UI box."""
    rng = random.SystemRandom()
    code = "".join(rng.choice(CAPTCHA_ALPHABET) for _ in range(length))

    width, height = 140, 56
    bg = (241, 247, 242)  # #f1f7f2 subtle sage tint
    pixels = bytearray(bg * (width * height))

    def set_px(x: int, y: int, rgb: tuple[int, int, int]) -> None:
        if 0 <= x < width and 0 <= y < height:
            idx = (y * width + x) * 3
            pixels[idx] = rgb[0]
            pixels[idx + 1] = rgb[1]
            pixels[idx + 2] = rgb[2]

    # Subtle background distraction lines
    line_palette = [(202, 221, 208), (186, 209, 194), (213, 226, 217)]
    for _ in range(4):
        x0, y0 = rng.randint(0, 25), rng.randint(4, height - 5)
        x1, y1 = rng.randint(width - 26, width - 1), rng.randint(4, height - 5)
        color = rng.choice(line_palette)
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(steps + 1):
            x = int(x0 + (x1 - x0) * i / steps)
            y = int(y0 + (y1 - y0) * i / steps)
            set_px(x, y, color)
            set_px(x, y + 1, color)

    # Render characters at 4x scale with slight per-char vertical jitter and color variation
    char_palette = [(34, 101, 78), (24, 78, 59), (48, 95, 70), (32, 53, 46)]
    scale = 4
    start_x = 14
    spacing = 29

    for idx, ch in enumerate(code):
        glyph = FONT_5X7[ch]
        color = rng.choice(char_palette)
        base_x = start_x + idx * spacing + rng.randint(-2, 2)
        base_y = 14 + rng.randint(-4, 4)
        skew = rng.choice([-1, 0, 1])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    px_x = base_x + gx * scale + (skew if gy < 3 else 0)
                    px_y = base_y + gy * scale
                    for dy in range(scale):
                        for dx in range(scale):
                            set_px(px_x + dx, px_y + dy, color)

    # Light speckle noise
    for _ in range(70):
        set_px(rng.randint(0, width - 1), rng.randint(0, height - 1), rng.choice(line_palette))

    png_bytes = _encode_rgb_png(width, height, pixels)
    data_uri = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
    return code, data_uri
