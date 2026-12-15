"""Generates the source's icon: a lowercase "t" monogram for twomee.

Sileo and Zebra show static/CydiaIcon.png beside the source in their source
lists; the source's web pages use it as their icon too. Same palette as the
tweaks' icons: a radial background #06303C -> #020509, and the letter in a
gradient from #2F6BFF to #22E4F0.

Standard library only, so the icon is reproducible and never downloaded.
With --check, the build fails if the checked-in PNG's pixels drift from this
script (pixels, not bytes: zlib builds may compress them differently).

Usage: python tools/gen_source_icon.py [--check] [path]
       (default: static/CydiaIcon.png)
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
import zlib
from pathlib import Path

SIZE = 256
BG_CENTER = (0x06, 0x30, 0x3C)
BG_EDGE = (0x02, 0x05, 0x09)
ACCENT = (0x2F, 0x6B, 0xFF)
SECONDARY = (0x22, 0xE4, 0xF0)
DEFAULT = Path(__file__).resolve().parent.parent / "static" / "CydiaIcon.png"

# The letter, in unit coordinates (y grows downward): a stem that curves
# right into its foot, and a crossbar. HALF is half the stroke width.
HALF = 0.06
STEM = ((0.46, 0.20), (0.46, 0.60))
BAR = ((0.31, 0.37), (0.65, 0.37))
FOOT_CENTER, FOOT_RADIUS = (0.63, 0.60), 0.17  # quarter circle, stem to foot


def _segment(px: float, py: float, a: tuple, b: tuple) -> float:
    """Distance from (px, py) to the segment a-b."""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _foot(px: float, py: float) -> float:
    """Distance to the quarter arc from the stem's end (left) to the foot (bottom)."""
    cx, cy = FOOT_CENTER
    angle = math.atan2(py - cy, px - cx)
    if math.pi / 2 <= angle <= math.pi:
        return abs(math.hypot(px - cx, py - cy) - FOOT_RADIUS)
    ends = ((cx - FOOT_RADIUS, cy), (cx, cy + FOOT_RADIUS))
    return min(math.hypot(px - ex, py - ey) for ex, ey in ends)


def distance(px: float, py: float) -> float:
    return min(_segment(px, py, *STEM), _segment(px, py, *BAR), _foot(px, py))


def _mix(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(x + (y - x) * t for x, y in zip(a, b, strict=True))


def pixels(size: int = SIZE) -> bytes:
    """RGB rows, each led by PNG filter byte 0."""
    rows = bytearray()
    for j in range(size):
        rows.append(0)
        for i in range(size):
            u, v = (i + 0.5) / size, (j + 0.5) / size
            bg = _mix(BG_CENTER, BG_EDGE, min(1.0, math.hypot(u - 0.5, v - 0.5) / 0.71))
            ink = _mix(ACCENT, SECONDARY, max(0.0, min(1.0, (u + v - 0.5) / 1.0)))
            # Antialiased edge: one pixel of falloff around the stroke.
            cover = max(0.0, min(1.0, 0.5 - (distance(u, v) - HALF) * size))
            rows.extend(round(c) for c in _mix(bg, ink, cover))
    return bytes(rows)


def png(raw: bytes, size: int = SIZE) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def decoded_pixels(blob: bytes) -> bytes:
    """The raw rows of a PNG written by png() (one IDAT, filter 0)."""
    pos, data = 8, b""
    while pos < len(blob):
        (length,) = struct.unpack(">I", blob[pos : pos + 4])
        kind = blob[pos + 4 : pos + 8]
        if kind == b"IDAT":
            data += blob[pos + 8 : pos + 8 + length]
        pos += 12 + length
    return zlib.decompress(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if the PNG drifted")
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT)
    args = parser.parse_args(argv)
    raw = pixels()
    if args.check:
        try:
            current = decoded_pixels(args.path.read_bytes())
        except (OSError, zlib.error, struct.error) as exc:
            print(f"gen_source_icon: {args.path}: {exc}", file=sys.stderr)
            return 1
        if current != raw:
            print(f"gen_source_icon: {args.path} drifted; rerun without --check", file=sys.stderr)
            return 1
        return 0
    args.path.parent.mkdir(parents=True, exist_ok=True)
    args.path.write_bytes(png(raw))
    print(f"gen_source_icon: wrote {args.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
