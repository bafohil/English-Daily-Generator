"""Программная генерация иллюстраций урока (плоские PNG, прозрачный фон).

Стиль: docs/VISUAL_STYLE.md (эталон midcentury-toon, адаптированные принципы).

Нужна, потому что внешний генератор картинок недоступен, а художественные
ассеты должны попадать в репозиторий воспроизводимо и без чужих прав.
Рисуется чистым stdlib: суперсемплинг x2, PNG пишется через zlib.
Команда: python -m english_daily_generator.asset_art assets/objects
"""

from __future__ import annotations

import argparse
import binascii
import math
import struct
import sys
import zlib
from pathlib import Path
from typing import Callable

SIZE = 1024
SS = 2  # суперсемплинг

RGBA = tuple[int, int, int, int]
CREAM = (255, 246, 229, 255)
TRANSPARENT: RGBA = (0, 0, 0, 0)


class Canvas:
    def __init__(self, size: int = SIZE, ss: int = SS) -> None:
        self.size = size
        self.ss = ss
        self.w = size * ss
        self.rows: list[bytearray] = [bytearray(self.w * 4) for _ in range(self.w)]

    def _x(self, value: float) -> int:
        return int(round(value * self.ss))

    def fill_row(self, y: int, x0: int, x1: int, color: RGBA) -> None:
        if 0 <= y < self.w:
            x0 = max(0, x0)
            x1 = min(self.w, x1)
            if x1 > x0:
                self.rows[y][x0 * 4:x1 * 4] = bytes(color) * (x1 - x0)

    def set_px(self, x: int, y: int, color: RGBA) -> None:
        if 0 <= x < self.w and 0 <= y < self.w:
            self.rows[y][x * 4:x * 4 + 4] = bytes(color)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, color: RGBA) -> None:
        cx_s, cy_s, rx_s, ry_s = self._x(cx), self._x(cy), self._x(rx), self._x(ry)
        for y in range(cy_s - ry_s, cy_s + ry_s + 1):
            dy = (y - cy_s) / ry_s if ry_s else 1.0
            if abs(dy) > 1:
                continue
            dx = rx_s * math.sqrt(max(0.0, 1 - dy * dy))
            self.fill_row(y, int(cx_s - dx), int(cx_s + dx) + 1, color)

    def blend_ellipse(self, cx: float, cy: float, rx: float, ry: float, color: RGBA) -> None:
        alpha = color[3]
        if alpha == 255:
            self.ellipse(cx, cy, rx, ry, color)
            return
        cx_s, cy_s, rx_s, ry_s = self._x(cx), self._x(cy), self._x(rx), self._x(ry)
        for y in range(cy_s - ry_s, cy_s + ry_s + 1):
            dy = (y - cy_s) / ry_s if ry_s else 1.0
            if abs(dy) > 1:
                continue
            dx = rx_s * math.sqrt(max(0.0, 1 - dy * dy))
            row = self.rows[y] if 0 <= y < self.w else None
            if row is None:
                continue
            for x in range(int(cx_s - dx), int(cx_s + dx) + 1):
                if 0 <= x < self.w:
                    i = x * 4
                    for ch in range(3):
                        row[i + ch] = (color[ch] * alpha + row[i + ch] * (255 - alpha)) // 255
                    row[i + 3] = min(255, row[i + 3] + alpha)

    def rounded_rect(self, x: float, y: float, w: float, h: float, r: float, color: RGBA) -> None:
        x0, y0, x1, y1 = self._x(x), self._x(y), self._x(x + w), self._x(y + h)
        r_s = self._x(r)
        for yy in range(y0, y1):
            inset = 0
            if yy < y0 + r_s:
                dy = (y0 + r_s - yy) / r_s if r_s else 0
                inset = int(r_s * (1 - math.sqrt(max(0.0, 1 - dy * dy))))
            elif yy >= y1 - r_s:
                dy = (yy - (y1 - r_s - 1)) / r_s if r_s else 0
                inset = int(r_s * (1 - math.sqrt(max(0.0, 1 - dy * dy))))
            self.fill_row(yy, x0 + inset, x1 - inset, color)

    def polygon(self, points: list[tuple[float, float]], color: RGBA) -> None:
        pts = [(self._x(px), self._x(py)) for px, py in points]
        ys = [p[1] for p in pts]
        for y in range(min(ys), max(ys) + 1):
            crossings: list[float] = []
            for i in range(len(pts)):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % len(pts)]
                if y_a == y_b:
                    continue
                if min(y_a, y_b) <= y <= max(y_a, y_b):
                    crossings.append(x_a + (y - y_a) * (x_b - x_a) / (y_b - y_a))
            crossings.sort()
            for i in range(0, len(crossings) - 1, 2):
                self.fill_row(y, int(crossings[i]), int(crossings[i + 1]) + 1, color)

    def thick_line(self, p1: tuple[float, float], p2: tuple[float, float], width: float, color: RGBA) -> None:
        x1, y1, x2, y2 = p1[0] * self.ss, p1[1] * self.ss, p2[0] * self.ss, p2[1] * self.ss
        half = width * self.ss / 2
        min_x = int(min(x1, x2) - half - 1)
        max_x = int(max(x1, x2) + half + 1)
        min_y = int(min(y1, y2) - half - 1)
        max_y = int(max(y1, y2) + half + 1)
        dx, dy = x2 - x1, y2 - y1
        length2 = dx * dx + dy * dy or 1.0
        for yy in range(min_y, max_y + 1):
            for xx in range(min_x, max_x + 1):
                t = max(0.0, min(1.0, ((xx - x1) * dx + (yy - y1) * dy) / length2))
                dist = math.hypot(xx - (x1 + t * dx), yy - (y1 + t * dy))
                if dist <= half:
                    self.set_px(xx, yy, color)

    def thick_polyline(self, points: list[tuple[float, float]], width: float, color: RGBA) -> None:
        for a, b in zip(points, points[1:]):
            self.thick_line(a, b, width, color)
        for px, py in points:
            self.ellipse(px, py, width / 2, width / 2, color)

    def star(self, cx: float, cy: float, r_out: float, r_in: float, color: RGBA) -> None:
        points = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            radius = r_out if i % 2 == 0 else r_in
            points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        self.polygon(points, color)

    def leaf(self, cx: float, cy: float, length: float, width: float, angle_deg: float, color: RGBA) -> None:
        angle = math.radians(angle_deg)
        ux, uy = math.cos(angle), math.sin(angle)
        vx, vy = -uy, ux
        points: list[tuple[float, float]] = []
        steps = 48
        for i in range(steps):
            theta = 2 * math.pi * i / steps
            along = (length / 2) * math.cos(theta)
            taper = 1.0 - 0.55 * max(0.0, math.cos(theta))  # уже к острию справа
            half_w = (width / 2) * math.sin(theta) * taper
            points.append((cx + along * ux + half_w * vx, cy + along * uy + half_w * vy))
        self.polygon(points, color)

    def to_png_bytes(self) -> bytes:
        ss = self.ss
        out_rows: list[bytes] = []
        data = self.rows
        for y in range(self.size):
            out = bytearray(self.size * 4)
            block = ss * ss
            for x in range(self.size):
                r = g = b = a = 0
                for dy in range(ss):
                    row = data[ss * y + dy]
                    base = (ss * x) * 4
                    for dx in range(ss):
                        i = base + dx * 4
                        r += row[i]
                        g += row[i + 1]
                        b += row[i + 2]
                        a += row[i + 3]
                i = x * 4
                out[i] = r // block
                out[i + 1] = g // block
                out[i + 2] = b // block
                out[i + 3] = a // block
            out_rows.append(bytes(out))
        raw = b"".join(b"\x00" + row for row in out_rows)
        return _png_chunks(raw, self.size, self.size)


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)


def _png_chunks(raw: bytes, width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, level=6))
        + _chunk(b"IEND", b"")
    )


def _face(cvs: Canvas, eye_y: float, left_x: float, right_x: float, smile_y: float,
          dark: RGBA = (43, 32, 28, 255)) -> None:
    for ex in (left_x, right_x):
        cvs.ellipse(ex, eye_y, 27, 35, dark)
        cvs.ellipse(ex - 8, eye_y - 12, 9, 11, (255, 255, 255, 255))
    cvs.thick_polyline(
        [(left_x + 35, smile_y), ((left_x + right_x) / 2, smile_y + 38), (right_x - 35, smile_y)],
        16, dark,
    )


def draw_apple() -> Canvas:
    c = Canvas()
    red = (224, 49, 49, 255)
    c.thick_line((522, 335), (588, 212), 28, (121, 85, 50, 255))
    c.leaf(672, 205, 210, 92, -32, (46, 164, 79, 255))
    c.ellipse(512, 615, 300, 285, red)
    c.ellipse(368, 565, 178, 215, red)
    c.ellipse(656, 565, 178, 215, red)
    c.blend_ellipse(405, 485, 52, 108, (255, 255, 255, 105))
    _face(c, 595, 425, 600, 668, (90, 24, 24, 255))
    pink = (255, 150, 150, 130)
    c.blend_ellipse(350, 670, 46, 28, pink)
    c.blend_ellipse(674, 670, 46, 28, pink)
    return c


def draw_ant() -> Canvas:
    c = Canvas()
    dark = (110, 62, 34, 255)
    body = (176, 98, 52, 255)
    c.thick_polyline([(405, 640), (285, 715), (238, 838)], 26, dark)
    c.thick_polyline([(620, 640), (740, 715), (788, 838)], 26, dark)
    c.thick_polyline([(430, 765), (325, 855), (298, 940)], 26, dark)
    c.thick_polyline([(595, 765), (700, 855), (728, 940)], 26, dark)
    c.thick_polyline([(400, 560), (298, 602), (252, 548)], 23, dark)
    c.thick_polyline([(625, 560), (728, 602), (774, 548)], 23, dark)
    c.ellipse(512, 675, 188, 240, body)
    c.ellipse(512, 715, 112, 152, (235, 190, 128, 255))
    c.thick_polyline([(452, 192), (398, 88), (338, 62)], 16, dark)
    c.thick_polyline([(572, 192), (626, 88), (686, 62)], 16, dark)
    c.ellipse(338, 62, 24, 24, dark)
    c.ellipse(686, 62, 24, 24, dark)
    c.ellipse(512, 330, 168, 158, (196, 112, 62, 255))
    for ex in (448, 576):
        c.ellipse(ex, 318, 44, 54, (255, 255, 255, 255))
        c.ellipse(ex, 330, 21, 27, (43, 32, 28, 255))
        c.ellipse(ex - 7, 318, 8, 10, (255, 255, 255, 255))
    c.thick_polyline([(468, 392), (512, 422), (556, 392)], 15, (80, 45, 25, 255))
    pink = (255, 160, 140, 120)
    c.blend_ellipse(395, 385, 40, 25, pink)
    c.blend_ellipse(630, 385, 40, 25, pink)
    return c


def draw_alligator() -> Canvas:
    c = Canvas()
    green = (72, 176, 92, 255)
    light = (126, 214, 130, 255)
    dark_green = (43, 120, 66, 255)
    c.polygon([(168, 618), (445, 545), (448, 705)], green)
    for sx in (420, 510, 600, 690):
        c.polygon([(sx - 42, 545), (sx, 455), (sx + 42, 545)], dark_green)
    c.ellipse(545, 645, 305, 152, green)
    c.ellipse(415, 790, 72, 46, dark_green)
    c.ellipse(672, 792, 72, 46, dark_green)
    c.ellipse(540, 712, 215, 78, (205, 242, 195, 255))
    c.ellipse(705, 570, 238, 142, green)
    c.rounded_rect(762, 588, 258, 112, 52, light)
    c.ellipse(668, 458, 50, 60, (255, 255, 255, 255))
    c.ellipse(668, 470, 25, 32, (43, 32, 28, 255))
    c.ellipse(660, 456, 9, 11, (255, 255, 255, 255))
    for nx in (912, 962):
        c.ellipse(nx, 628, 12, 12, dark_green)
    c.thick_polyline([(775, 668), (905, 690), (1008, 655)], 14, dark_green)
    for tx in (832, 900, 968):
        c.polygon([(tx - 17, 682), (tx + 17, 682), (tx, 722)], (255, 255, 255, 255))
    for sx in (820, 900):
        c.polygon([(sx - 36, 500), (sx, 425), (sx + 36, 500)], dark_green)
    return c


def draw_blocks() -> Canvas:
    c = Canvas()
    specs = [
        (205, 615, 305, 305, (231, 76, 60, 255), (248, 130, 115, 255)),
        (515, 615, 305, 305, (52, 120, 246, 255), (120, 170, 250, 255)),
        (360, 320, 305, 305, (250, 190, 45, 255), (255, 216, 110, 255)),
    ]
    for x, y, w, h, color, inner in specs:
        c.rounded_rect(x, y, w, h, 36, color)
        c.rounded_rect(x + 34, y + 34, w - 68, h - 68, 26, inner)
    return c


def draw_apple_tree() -> Canvas:
    c = Canvas()
    brown = (139, 94, 58, 255)
    c.ellipse(512, 902, 435, 88, (96, 196, 96, 255))
    c.ellipse(330, 928, 230, 58, (76, 178, 84, 255))
    c.ellipse(700, 930, 230, 58, (76, 178, 84, 255))
    c.thick_line((512, 660), (385, 545), 34, brown)
    c.thick_line((518, 650), (655, 545), 34, brown)
    c.polygon([(468, 905), (498, 615), (545, 615), (568, 905)], brown)
    greens = [(56, 172, 74, 255), (74, 192, 84, 255), (66, 182, 78, 255)]
    canopy = [(360, 435, 195, 165), (665, 435, 195, 165), (512, 305, 215, 175),
              (295, 545, 145, 125), (730, 545, 145, 125)]
    for i, (cx, cy, rx, ry) in enumerate(canopy):
        c.ellipse(cx, cy, rx, ry, greens[i % len(greens)])
    red = (224, 49, 49, 255)
    for ax, ay in [(330, 365), (470, 252), (625, 335), (722, 472), (402, 525),
                   (565, 475), (652, 565), (300, 505), (515, 395)]:
        c.ellipse(ax, ay, 35, 35, red)
        c.blend_ellipse(ax - 11, ay - 12, 10, 13, (255, 255, 255, 140))
    for ax, ay in [(352, 888), (688, 898)]:
        c.ellipse(ax, ay, 31, 31, red)
        c.thick_line((ax, ay - 28), (ax + 10, ay - 48), 7, brown)
    return c


def draw_trophy() -> Canvas:
    c = Canvas()
    confetti_colors = [
        (231, 76, 60, 255), (52, 120, 246, 255), (46, 204, 113, 255),
        (250, 190, 45, 255), (155, 89, 242, 255),
    ]
    spots = [(205, 250), (822, 250), (160, 470), (868, 470), (250, 700), (782, 715), (512, 150)]
    for i, (cx, cy) in enumerate(spots):
        color = confetti_colors[i % len(confetti_colors)]
        c.rounded_rect(cx - 16, cy - 10, 34, 20, 6, color)
    c.star(205, 610, 42, 19, (250, 190, 45, 255))
    c.star(830, 610, 42, 19, (250, 190, 45, 255))
    gold = (245, 190, 45, 255)
    gold_dark = (205, 152, 24, 255)
    for side, center_x in (("left", 338), ("right", 687)):
        points = []
        for step in range(17):
            if side == "left":
                angle = math.radians(55 + step * (250 / 16))
            else:
                angle = math.radians(125 - step * (250 / 16))
            points.append((center_x + 98 * math.cos(angle), 425 + 98 * math.sin(angle)))
        c.thick_polyline(points, 30, gold_dark)
    c.polygon([(332, 282), (693, 282), (662, 562), (592, 652), (433, 652), (363, 562)], gold)
    c.rounded_rect(308, 238, 409, 72, 26, (255, 205, 60, 255))
    c.ellipse(512, 280, 175, 27, (255, 228, 135, 255))
    c.blend_ellipse(415, 395, 27, 82, (255, 255, 255, 90))
    c.star(512, 445, 92, 43, (255, 250, 230, 255))
    c.rounded_rect(472, 640, 82, 115, 10, gold_dark)
    c.rounded_rect(372, 748, 282, 62, 20, gold_dark)
    c.rounded_rect(345, 805, 336, 36, 14, gold)
    return c


def draw_bee() -> Canvas:
    # Фронтальная пчела: крылья за телом (корни перекрыты телом), полосы —
    # горизонтальные и полностью внутри контура.
    c = Canvas()
    dark = (62, 46, 30, 255)
    c.blend_ellipse(305, 375, 135, 64, (255, 255, 255, 165))
    c.blend_ellipse(720, 375, 135, 64, (255, 255, 255, 165))
    c.ellipse(512, 610, 235, 265, (250, 199, 59, 255))
    for stripe_y in (620, 715, 800):
        dy = (stripe_y - 610) / 265
        stripe_rx = int(235 * math.sqrt(max(0.0, 1 - dy * dy)) * 0.97)
        c.ellipse(512, stripe_y, stripe_rx, 30, dark)
    c.polygon([(480, 850), (545, 850), (512, 925)], dark)
    c.thick_polyline([(465, 375), (408, 258), (358, 245)], 15, dark)
    c.thick_polyline([(560, 375), (618, 258), (668, 245)], 15, dark)
    c.ellipse(358, 245, 20, 20, dark)
    c.ellipse(668, 245, 20, 20, dark)
    c.thick_line((355, 795), (312, 885), 18, dark)
    c.thick_line((670, 795), (713, 885), 18, dark)
    c.thick_polyline([(305, 635), (232, 685)], 16, dark)
    c.thick_polyline([(720, 635), (793, 685)], 16, dark)
    for ex in (445, 580):
        c.ellipse(ex, 478, 34, 44, (255, 255, 255, 255))
        c.ellipse(ex, 488, 17, 23, (43, 32, 28, 255))
        c.ellipse(ex - 6, 476, 7, 9, (255, 255, 255, 255))
    c.blend_ellipse(388, 552, 42, 26, (255, 150, 150, 120))
    c.blend_ellipse(637, 552, 42, 26, (255, 150, 150, 120))
    c.thick_polyline([(472, 542), (512, 578), (553, 542)], 14, (110, 70, 20, 255))
    return c


def draw_banana() -> Canvas:
    c = Canvas()
    points = []
    for i in range(13):
        t = i / 12
        x = (1 - t) ** 2 * 330 + 2 * (1 - t) * t * 350 + t * t * 730
        y = (1 - t) ** 2 * 310 + 2 * (1 - t) * t * 780 + t * t * 700
        points.append((x, y))
    c.thick_polyline(points, 112, (225, 178, 38, 255))
    c.thick_polyline(points, 96, (250, 211, 63, 255))
    highlight = [(x - 18, y - 22) for x, y in points[2:9]]
    c.thick_polyline(highlight, 30, (255, 232, 139, 255))
    c.thick_line((330, 310), (352, 212), 34, (121, 85, 50, 255))
    for ex in (405, 485):
        c.ellipse(ex, 575, 24, 31, (90, 65, 20, 255))
        c.ellipse(ex - 7, 565, 8, 10, (255, 255, 255, 255))
    c.thick_polyline([(405, 640), (445, 672), (485, 640)], 14, (90, 65, 20, 255))
    return c


def draw_ball() -> Canvas:
    c = Canvas()
    cx, cy, r = 512, 600, 300
    colors = [
        (235, 90, 80, 255), (255, 255, 255, 255), (250, 199, 59, 255),
        (255, 255, 255, 255), (72, 140, 240, 255), (255, 255, 255, 255),
    ]
    # Сектора попиксельно по углу: полигональная заливка давала полосы на стыках.
    cx_s, cy_s, r_s = c._x(cx), c._x(cy), c._x(r)
    for yy in range(cy_s - r_s, cy_s + r_s + 1):
        dy = (yy - cy_s) / r_s
        if abs(dy) > 1:
            continue
        dx_max = int(r_s * math.sqrt(1 - dy * dy))
        row = c.rows[yy]
        for xx in range(cx_s - dx_max, cx_s + dx_max + 1):
            angle = math.degrees(math.atan2(yy - cy_s, xx - cx_s))
            sector = int(((angle + 90) % 360) // 60)
            color = colors[sector]
            i = xx * 4
            row[i:i + 4] = bytes(color)
    outline = [
        (cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
        for a in range(0, 360, 5)
    ]
    outline.append(outline[0])
    c.thick_polyline(outline, 10, (90, 65, 20, 255))
    c.blend_ellipse(395, 465, 52, 88, (255, 255, 255, 120))
    _face(c, 600, 445, 580, 665, (43, 32, 28, 255))
    return c


def draw_cat() -> Canvas:
    c = Canvas()
    orange = (245, 158, 66, 255)
    dark_orange = (214, 116, 36, 255)
    pink = (248, 168, 188, 255)
    c.polygon([(300, 430), (330, 245), (465, 360)], orange)
    c.polygon([(725, 430), (695, 245), (560, 360)], orange)
    c.polygon([(335, 390), (340, 290), (425, 360)], pink)
    c.polygon([(690, 390), (685, 290), (600, 360)], pink)
    c.ellipse(512, 575, 262, 232, orange)
    for sx in (420, 512, 604):
        c.thick_line((sx, 375), (sx, 445), 20, dark_orange)
    c.ellipse(512, 660, 152, 96, (255, 232, 196, 255))
    for ex in (415, 610):
        c.ellipse(ex, 550, 29, 38, (43, 32, 28, 255))
        c.ellipse(ex - 9, 536, 10, 12, (255, 255, 255, 255))
    c.polygon([(488, 628), (536, 628), (512, 660)], (240, 110, 140, 255))
    mouth = (110, 62, 30, 255)
    c.thick_polyline([(512, 660), (485, 688), (452, 680)], 12, mouth)
    c.thick_polyline([(512, 660), (540, 688), (573, 680)], 12, mouth)
    whisker = (90, 70, 55, 255)
    c.thick_line((310, 645), (185, 620), 8, whisker)
    c.thick_line((315, 685), (190, 700), 8, whisker)
    c.thick_line((715, 645), (840, 620), 8, whisker)
    c.thick_line((710, 685), (835, 700), 8, whisker)
    c.blend_ellipse(340, 640, 42, 26, (255, 150, 150, 110))
    c.blend_ellipse(685, 640, 42, 26, (255, 150, 150, 110))
    return c


def draw_cake() -> Canvas:
    c = Canvas()
    c.ellipse(512, 795, 335, 46, (178, 198, 220, 255))
    c.rounded_rect(292, 615, 440, 165, 28, (245, 150, 180, 255))
    c.rounded_rect(342, 465, 340, 155, 28, (255, 214, 120, 255))
    cream = (255, 250, 240, 255)
    for layer_x, layer_w, layer_y in ((292, 440, 615), (342, 340, 465)):
        x = layer_x + 28
        while x < layer_x + layer_w - 20:
            c.ellipse(x, layer_y + 26, 30, 30, cream)
            x += 56
    candle_colors = [(72, 140, 240, 255), (235, 90, 80, 255), (96, 190, 96, 255)]
    for cx, color in zip((415, 512, 610), candle_colors):
        c.rounded_rect(cx - 14, 300, 28, 175, 10, color)
        c.ellipse(cx, 265, 21, 36, (255, 180, 60, 255))
        c.ellipse(cx, 272, 11, 20, (255, 232, 150, 255))
    for sx, sy, color in [
        (360, 540, (235, 90, 80, 255)), (450, 570, (72, 140, 240, 255)),
        (560, 535, (96, 190, 96, 255)), (630, 575, (155, 89, 242, 255)),
        (400, 690, (72, 140, 240, 255)), (620, 700, (250, 199, 59, 255)),
    ]:
        c.ellipse(sx, sy, 13, 8, color)
    _face(c, 695, 458, 566, 715, (110, 50, 70, 255))
    return c


def draw_car() -> Canvas:
    c = Canvas()
    red = (232, 84, 84, 255)
    c.blend_ellipse(512, 888, 365, 30, (90, 70, 60, 110))
    c.rounded_rect(315, 415, 395, 200, 42, red)
    c.rounded_rect(340, 438, 155, 125, 24, (190, 225, 245, 255))
    c.rounded_rect(518, 438, 168, 125, 24, (190, 225, 245, 255))
    c.rounded_rect(165, 585, 695, 195, 48, red)
    c.rounded_rect(165, 585, 695, 42, 20, (248, 150, 150, 255))
    c.thick_polyline([(500, 610), (500, 765), (665, 765), (665, 610)], 9, (170, 60, 60, 255))
    c.ellipse(818, 688, 30, 24, (255, 220, 110, 255))
    c.ellipse(198, 688, 22, 24, (255, 140, 80, 255))
    c.rounded_rect(812, 735, 70, 34, 14, (190, 200, 215, 255))
    c.rounded_rect(140, 735, 60, 34, 14, (190, 200, 215, 255))
    for wx in (325, 700):
        c.ellipse(wx, 792, 80, 80, (55, 50, 55, 255))
        c.ellipse(wx, 792, 38, 38, (210, 215, 225, 255))
        c.ellipse(wx, 792, 16, 16, (90, 95, 110, 255))
    for ex in (470, 545):
        c.ellipse(ex, 692, 24, 31, (110, 40, 40, 255))
        c.ellipse(ex - 7, 680, 8, 10, (255, 255, 255, 255))
    c.thick_polyline([(472, 732), (507, 760), (543, 732)], 13, (110, 40, 40, 255))
    return c


def draw_dog() -> Canvas:
    c = Canvas()
    dark = (110, 72, 40, 255)
    c.ellipse(272, 565, 66, 165, dark)
    c.ellipse(752, 565, 66, 165, dark)
    c.ellipse(512, 590, 255, 242, (205, 150, 95, 255))
    c.ellipse(512, 695, 148, 98, (255, 238, 205, 255))
    c.rounded_rect(487, 728, 52, 68, 24, (245, 140, 160, 255))
    c.ellipse(512, 652, 43, 31, (60, 45, 40, 255))
    c.ellipse(498, 642, 12, 9, (255, 255, 255, 220))
    for ex in (418, 606):
        c.ellipse(ex, 545, 30, 40, (43, 32, 28, 255))
        c.ellipse(ex - 9, 531, 10, 13, (255, 255, 255, 255))
    mouth = (110, 72, 40, 255)
    c.thick_line((512, 683), (512, 712), 12, mouth)
    c.thick_polyline([(512, 712), (478, 734), (448, 722)], 12, mouth)
    c.thick_polyline([(512, 712), (547, 734), (577, 722)], 12, mouth)
    c.blend_ellipse(345, 645, 44, 27, (255, 150, 150, 110))
    c.blend_ellipse(680, 645, 44, 27, (255, 150, 150, 110))
    return c


def draw_duck() -> Canvas:
    c = Canvas()
    yellow = (250, 211, 90, 255)
    c.polygon([(245, 650), (375, 585), (375, 715)], (238, 190, 70, 255))
    c.ellipse(545, 665, 268, 185, yellow)
    c.ellipse(520, 680, 152, 88, (238, 190, 70, 255))
    c.ellipse(605, 435, 152, 148, (252, 219, 105, 255))
    for tx in (565, 605, 645):
        c.thick_polyline([(tx, 305), (tx - 8, 245), (tx - 30, 225)], 13, (238, 190, 70, 255))
    c.ellipse(605, 500, 98, 50, (245, 140, 60, 255))
    c.thick_line((525, 502), (685, 502), 9, (200, 100, 40, 255))
    for ex in (548, 668):
        c.ellipse(ex, 420, 23, 30, (43, 32, 28, 255))
        c.ellipse(ex - 7, 408, 8, 10, (255, 255, 255, 255))
    c.blend_ellipse(495, 485, 36, 22, (255, 150, 150, 110))
    c.blend_ellipse(720, 485, 36, 22, (255, 150, 150, 110))
    c.thick_line((495, 845), (495, 885), 14, (245, 140, 60, 255))
    c.thick_line((655, 845), (655, 885), 14, (245, 140, 60, 255))
    c.ellipse(485, 895, 58, 19, (245, 140, 60, 255))
    c.ellipse(665, 895, 58, 19, (245, 140, 60, 255))
    return c


def draw_door() -> Canvas:
    c = Canvas()
    c.rounded_rect(315, 165, 395, 715, 30, (125, 82, 48, 255))
    c.rounded_rect(348, 198, 330, 655, 22, (175, 125, 75, 255))
    c.rounded_rect(388, 248, 250, 205, 18, (150, 100, 58, 255))
    c.rounded_rect(408, 268, 210, 165, 14, (188, 142, 92, 255))
    c.rounded_rect(388, 520, 250, 245, 18, (150, 100, 58, 255))
    c.rounded_rect(408, 540, 210, 205, 14, (188, 142, 92, 255))
    c.rounded_rect(332, 300, 30, 56, 8, (170, 175, 185, 255))
    c.rounded_rect(332, 650, 30, 56, 8, (170, 175, 185, 255))
    c.ellipse(622, 545, 27, 27, (245, 190, 60, 255))
    c.ellipse(622, 545, 12, 12, (200, 140, 40, 255))
    for ex in (468, 558):
        c.ellipse(ex, 348, 19, 24, (70, 45, 25, 255))
        c.ellipse(ex - 6, 340, 6, 8, (255, 255, 255, 255))
    c.thick_polyline([(483, 392), (513, 418), (543, 392)], 11, (70, 45, 25, 255))
    c.rounded_rect(285, 878, 455, 34, 16, (160, 140, 120, 255))
    c.ellipse(512, 940, 245, 27, (178, 158, 145, 255))
    return c


ASSETS: dict[str, Callable[[], Canvas]] = {
    "apple": draw_apple,
    "ant": draw_ant,
    "alligator": draw_alligator,
    "blocks": draw_blocks,
    "apple_tree": draw_apple_tree,
    "trophy": draw_trophy,
    "bee": draw_bee,
    "banana": draw_banana,
    "ball": draw_ball,
    "cat": draw_cat,
    "cake": draw_cake,
    "car": draw_car,
    "dog": draw_dog,
    "duck": draw_duck,
    "door": draw_door,
}


def generate_assets(output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for asset_id, draw in ASSETS.items():
        path = output_dir / f"{asset_id}.png"
        path.write_bytes(draw().to_png_bytes())
        written[asset_id] = path
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Сгенерировать иллюстрации ассетов (PNG).")
    parser.add_argument("output_dir", type=Path, nargs="?", default=Path("assets/objects"))
    args = parser.parse_args()
    for asset_id, path in generate_assets(args.output_dir).items():
        print(f"{asset_id}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
