"""Generate a crisp multi-resolution RGBA .ico icon using only the Python stdlib."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    chunk = chunk_type + data
    return struct.pack(">I", len(data)) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)


def _encode_png(width: int, height: int, rgba: bytearray) -> bytes:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # filter type 0
        start = y * stride
        raw.extend(rgba[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def _render_icon_png(size: int) -> bytes:
    buf = bytearray(size * size * 4)
    radius = size * 0.22
    margin = size * 0.04

    for py in range(size):
        for px in range(size):
            # Normalized coords in [0, 1]
            nx = (px + 0.5) / size
            ny = (py + 0.5) / size

            # Rounded rectangle SDF
            cx = abs((px + 0.5) - size * 0.5) - (size * 0.5 - margin - radius)
            cy = abs((py + 0.5) - size * 0.5) - (size * 0.5 - margin - radius)
            qx = max(cx, 0.0)
            qy = max(cy, 0.0)
            dist = (qx * qx + qy * qy) ** 0.5 + min(max(cx, cy), 0.0) - radius

            bg_alpha = _clamp01(0.5 - dist)
            if bg_alpha <= 0.0:
                continue

            # Diagonal gradient from indigo (#4F46E5) to cyan-blue (#06B6D4)
            t = _clamp01((nx * 0.55 + ny * 0.45))
            r = _lerp(79.0, 6.0, t)
            g = _lerp(70.0, 182.0, t)
            b = _lerp(229.0, 212.0, t)

            # Foreground: downward download arrow + bottom tray bar
            fg = 0.0
            # Arrow shaft
            if 0.42 <= nx <= 0.58 and 0.21 <= ny <= 0.54:
                fg = 1.0
            # Arrow head triangle
            if 0.47 <= ny <= 0.69:
                half_w = 0.22 * (1.0 - (ny - 0.47) / 0.22)
                if abs(nx - 0.5) <= half_w:
                    fg = 1.0
            # Bottom tray bar
            if 0.25 <= nx <= 0.75 and 0.73 <= ny <= 0.81:
                fg = 1.0

            if fg > 0.0:
                r = _lerp(r, 255.0, fg)
                g = _lerp(g, 255.0, fg)
                b = _lerp(b, 255.0, fg)

            idx = (py * size + px) * 4
            buf[idx] = int(round(r))
            buf[idx + 1] = int(round(g))
            buf[idx + 2] = int(round(b))
            buf[idx + 3] = int(round(bg_alpha * 255.0))

    return _encode_png(size, size, buf)


def generate_ico(output_path: Path, sizes: tuple[int, ...] = (16, 32, 48, 64, 128, 256)) -> Path:
    """Create a multi-size Windows .ico file at output_path."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    png_images = [(s, _render_icon_png(s)) for s in sizes]

    header = struct.pack("<HHH", 0, 1, len(png_images))
    offset = 6 + 16 * len(png_images)
    entries = bytearray()
    payload = bytearray()

    for size, png_bytes in png_images:
        dim = 0 if size >= 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(png_bytes),
                offset,
            )
        )
        payload.extend(png_bytes)
        offset += len(png_bytes)

    output_path.write_bytes(header + bytes(entries) + bytes(payload))
    return output_path


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "assets" / "app.ico"
    generate_ico(out)
    print(f"Generated {out}")
