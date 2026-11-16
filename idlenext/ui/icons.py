"""Tiny antialiased icon renderer: shapes -> RGBA PNG -> tk.PhotoImage (no Pillow)."""

import base64
import math
import struct
import tkinter as tk
import zlib
from typing import Callable, List, Tuple

Shape = Callable[[float, float], bool]


def rrect(x0: float, y0: float, x1: float, y1: float, r: float) -> Shape:
    def inside(x: float, y: float) -> bool:
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return False
        cx = min(max(x, x0 + r), x1 - r)
        cy = min(max(y, y0 + r), y1 - r)
        return (x - cx) ** 2 + (y - cy) ** 2 <= r * r
    return inside


def frame(outer: Shape, inner: Shape) -> Shape:
    return lambda x, y: outer(x, y) and not inner(x, y)


def stroke(points: List[Tuple[float, float]], width: float) -> Shape:
    half = width / 2

    def inside(x: float, y: float) -> bool:
        for (ax, ay), (bx, by) in zip(points, points[1:], strict=False):
            dx, dy = bx - ax, by - ay
            t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)
            t = max(0.0, min(1.0, t))
            if math.hypot(x - (ax + t * dx), y - (ay + t * dy)) <= half:
                return True
        return False
    return inside


def arc(cx: float, cy: float, r: float, width: float, gap: Tuple[float, float]) -> Shape:
    lo, hi = gap

    def inside(x: float, y: float) -> bool:
        if abs(math.hypot(x - cx, y - cy) - r) > width / 2:
            return False
        ang = math.degrees(math.atan2(y - cy, x - cx)) % 360
        return not (lo <= ang <= hi)
    return inside


def triangle(a, b, c) -> Shape:
    def sign(p, q, x, y):
        return (x - q[0]) * (p[1] - q[1]) - (p[0] - q[0]) * (y - q[1])

    def inside(x: float, y: float) -> bool:
        d1, d2, d3 = sign(a, b, x, y), sign(b, c, x, y), sign(c, a, x, y)
        neg = d1 < 0 or d2 < 0 or d3 < 0
        pos = d1 > 0 or d2 > 0 or d3 > 0
        return not (neg and pos)
    return inside


def render_png(master: tk.Misc, shapes: List[Tuple[Shape, float]], size: int,
               color: str) -> tk.PhotoImage:
    """Rasterise shapes (drawn on a 16x16 grid) at ``size`` px, 4x4 supersampled."""
    rgb = bytes(int(color[i:i + 2], 16) for i in (1, 3, 5))
    scale, ss = 16.0 / size, 4
    rows = []
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            acc = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    x = (px + (sx + 0.5) / ss) * scale
                    y = (py + (sy + 0.5) / ss) * scale
                    best = 0.0
                    for shape, op in shapes:
                        if op > best and shape(x, y):
                            best = op
                    acc += best
            row += rgb + bytes([round(255 * acc / (ss * ss))])
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    return tk.PhotoImage(master=master, data=base64.b64encode(png), format="png")


def _poly(points, width=1.6):
    return (stroke(points, width), 1.0)


def _circle_points(cx, cy, r, start, end, step=15):
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
            for a in range(start, end + 1, step)]


# Hand-drawn letters on the 16x16 grid for the outline's kind badges.
_GLYPHS = {
    "class": [_poly(_circle_points(8.2, 8, 4.4, 40, 320))],
    "function": [_poly([(7.6, 12.5), (7.6, 5.8), (8.3, 4.3), (9.7, 3.8), (11, 4.1)]),
                 _poly([(5.6, 7.6), (9.9, 7.6)])],
    "method": [_poly([(4.2, 6.6), (4.2, 11.6)]), _poly([(8, 8.2), (8, 11.6)]),
               _poly([(11.8, 8.2), (11.8, 11.6)]),
               _poly([(4.2, 8.2), (5, 6.9), (6.1, 6.6), (7.1, 6.9), (8, 8.2)]),
               _poly([(8, 8.2), (8.9, 6.9), (10, 6.6), (11, 6.9), (11.8, 8.2)])],
    "variable": [_poly([(5.2, 6.6), (8, 11.6), (10.8, 6.6)])],
    "constant": [_poly([(5.5, 4), (5.5, 12)]), _poly([(10.6, 4), (5.5, 8.4)]),
                 _poly([(7.3, 7.1), (10.9, 12)])],
    "import": [_poly([(8, 4.5), (8, 11.5)]), _poly([(6.2, 4.5), (9.8, 4.5)]),
               _poly([(6.2, 11.5), (9.8, 11.5)])],
    "module": [_poly([(4, 12), (4, 4), (8, 9), (12, 4), (12, 12)])],
}


def badge_image(master: tk.Misc, kind: str, fg: str, size: int = 14) -> tk.PhotoImage:
    """Rounded square tinted with ``fg`` (18% alpha) carrying the kind's letter."""
    shapes = [(rrect(1.5, 1.5, 14.5, 14.5, 3.2), 0.18)] + _GLYPHS.get(kind, _GLYPHS["variable"])
    return render_png(master, shapes, size, fg)
