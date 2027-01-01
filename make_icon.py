#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор иконки «Апогей Вселенной».

Рисует значок в 1024 px и сохраняет:
    space_shooter_icon.png  — 256 px (используется окном игры)
    space_shooter_icon.ico  — многоразмерный (16, 24, 32, 48, 64, 128, 256)
                              для ярлыка на рабочем столе.

Запуск:  python make_icon.py [путь_для_превью_512.png]
"""

import io
import os
import random
import struct
import sys

import pygame as pg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PNG_PATH = os.path.join(BASE_DIR, "space_shooter_icon.png")
ICO_PATH = os.path.join(BASE_DIR, "space_shooter_icon.ico")

S = 1024          # рисуем в большом размере, потом уменьшаем
CX = S // 2
MARGIN = 14
RADIUS = 212


# ---------------------------------------------------------------------------
# Вспомогательные примитивы
# ---------------------------------------------------------------------------
def vgrad(w, h, top, bottom):
    """Вертикальный градиент."""
    surf = pg.Surface((w, h), pg.SRCALPHA)
    for y in range(h):
        k = y / max(1, h - 1)
        c = tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3))
        pg.draw.line(surf, (c[0], c[1], c[2], 255), (0, y), (w, y))
    return surf


def glow(radius, color, max_alpha, power=1.6, steps=22):
    """Мягкое радиальное свечение: концентрические круги с растущей к центру альфой."""
    r = int(radius)
    surf = pg.Surface((r * 2, r * 2), pg.SRCALPHA)
    for i in range(steps, 0, -1):
        k = i / steps
        rr = int(r * k)
        a = int(max_alpha * (1.0 - k) ** power)
        if rr > 0 and a > 0:
            pg.draw.circle(surf, (color[0], color[1], color[2], a), (r, r), rr)
    return surf


def blit_center(dst, src, cx, cy):
    dst.blit(src, (int(cx - src.get_width() / 2), int(cy - src.get_height() / 2)))


def mirror(pts):
    return [(S - x, y) for x, y in pts]


# ---------------------------------------------------------------------------
# Корабль (в стиле игры), координаты под S = 1024
# ---------------------------------------------------------------------------
def draw_ship(layer):
    hull = (236, 243, 252)
    hull_shade = (156, 182, 214)
    hull_line = (178, 202, 232)
    wing_col = (88, 132, 188)
    wing_hi = (132, 174, 226)
    accent = (96, 224, 255)
    engine = (48, 62, 88)

    # --- крылья ---
    wing = [(470, 436), (232, 566), (206, 688), (300, 664), (474, 600)]
    wing_edge = [(470, 436), (232, 566), (242, 598), (472, 482)]
    wing_tip = [(232, 566), (206, 688), (252, 678), (270, 572)]
    for pts in (wing, mirror(wing)):
        pg.draw.polygon(layer, wing_col, pts)
    for pts in (wing_edge, mirror(wing_edge)):
        pg.draw.polygon(layer, wing_hi, pts)
    for pts in (wing_tip, mirror(wing_tip)):
        pg.draw.polygon(layer, accent, pts)

    # --- сопла ---
    for sx in (-1, 1):
        pts = [(CX + sx * 18, 652), (CX + sx * 44, 652), (CX + sx * 48, 708), (CX + sx * 12, 708)]
        pg.draw.polygon(layer, engine, pts)

    # --- корпус ---
    body = [
        (512, 164), (548, 250), (578, 360), (592, 470), (572, 572), (544, 656),
        (480, 656), (452, 572), (432, 470), (446, 360), (476, 250),
    ]
    pg.draw.polygon(layer, hull, body)
    shade = [(512, 164), (548, 250), (578, 360), (592, 470), (572, 572), (544, 656), (512, 656)]
    pg.draw.polygon(layer, hull_shade, shade)

    # блик по левой кромке корпуса
    pg.draw.lines(layer, (250, 253, 255), False, [(512, 170), (476, 252), (446, 360), (434, 468)], 6)

    # шевроны на корпусе
    pg.draw.lines(layer, accent, False, [(474, 520), (512, 556), (550, 520)], 10)
    pg.draw.lines(layer, hull_line, False, [(486, 590), (512, 612), (538, 590)], 8)

    # --- кабина ---
    pg.draw.ellipse(layer, (34, 46, 72), (460, 306, 104, 170))
    pg.draw.ellipse(layer, (70, 205, 255), (470, 316, 84, 148))
    pg.draw.ellipse(layer, (150, 232, 255), (476, 326, 70, 110))
    pg.draw.ellipse(layer, (226, 252, 255), (488, 342, 30, 64))
    pg.draw.ellipse(layer, (196, 242, 255), (510, 418, 18, 30))

    # --- пламя ---
    outer = [(482, 656), (542, 656), (536, 746), (512, 902), (488, 746)]
    mid = [(492, 656), (532, 656), (526, 734), (512, 848), (498, 734)]
    core = [(502, 656), (522, 656), (518, 716), (512, 782), (506, 716)]
    pg.draw.polygon(layer, (255, 124, 52), outer)
    pg.draw.polygon(layer, (255, 204, 94), mid)
    pg.draw.polygon(layer, (255, 248, 212), core)


def draw_bolts(layer):
    """Лазерные выстрелы над кораблём."""
    def bolt(cx, y0, y1, w):
        g = glow(w * 3, (255, 226, 110), 150, power=2.0, steps=16)
        blit_center(layer, g, cx, (y0 + y1) // 2)
        pg.draw.rect(layer, (255, 230, 110), (cx - w // 2, y0, w, y1 - y0), border_radius=w // 2)
        inner_w = max(2, w * 2 // 5)
        pg.draw.rect(layer, (255, 255, 238), (cx - inner_w // 2, y0 + w, inner_w, max(2, (y1 - y0) - 2 * w)),
                     border_radius=inner_w // 2)

    bolt(CX, 44, 128, 30)
    bolt(CX - 108, 88, 148, 22)
    bolt(CX + 108, 88, 148, 22)


def ship_layer():
    """Слой с кораблём, пламенем, свечениями и выстрелами (прозрачный фон)."""
    layer = pg.Surface((S, S), pg.SRCALPHA)
    blit_center(layer, glow(240, (255, 140, 60), 95, power=1.7), CX, 760)   # свечение двигателя
    blit_center(layer, glow(150, (255, 220, 120), 110, power=1.8), CX, 720)
    blit_center(layer, glow(190, (80, 200, 255), 70, power=1.8), CX, 400)   # свечение кабины
    draw_ship(layer)
    draw_bolts(layer)
    return layer


# ---------------------------------------------------------------------------
# Два варианта фона: детальный и упрощённый (для 16–32 px)
# ---------------------------------------------------------------------------
def apply_round_mask(surf, border_col, border_w):
    pg.draw.rect(surf, border_col, (MARGIN, MARGIN, S - 2 * MARGIN, S - 2 * MARGIN), border_w, border_radius=RADIUS)
    mask = pg.Surface((S, S), pg.SRCALPHA)
    pg.draw.rect(mask, (255, 255, 255, 255), (MARGIN, MARGIN, S - 2 * MARGIN, S - 2 * MARGIN), border_radius=RADIUS)
    surf.blit(mask, (0, 0), special_flags=pg.BLEND_RGBA_MULT)
    return surf


def master_detailed(layer):
    surf = pg.Surface((S, S), pg.SRCALPHA)
    surf.blit(vgrad(S, S, (18, 22, 58), (7, 10, 26)), (0, 0))

    # туманности
    blit_center(surf, glow(430, (150, 90, 255), 60), 800, 230)
    blit_center(surf, glow(430, (50, 150, 235), 55), 230, 800)
    blit_center(surf, glow(300, (60, 200, 230), 40), 520, 430)

    # звёзды
    rnd = random.Random(7)
    for _ in range(64):
        x = rnd.randint(30, S - 30)
        y = rnd.randint(30, S - 30)
        r = rnd.choice((2, 2, 3, 3, 4, 5))
        b = rnd.randint(150, 235)
        pg.draw.circle(surf, (b, b, min(255, b + 15)), (x, y), r)
    for x, y, ln in ((132, 360, 16), (864, 520, 14), (300, 130, 12), (770, 830, 14), (390, 900, 12)):
        pg.draw.line(surf, (205, 228, 255), (x - ln, y), (x + ln, y), 3)
        pg.draw.line(surf, (205, 228, 255), (x, y - ln), (x, y + ln), 3)
        pg.draw.circle(surf, (255, 255, 255), (x, y), 4)

    # планета в левом верхнем углу
    px, py, pr = 158, 168, 58
    blit_center(surf, glow(pr * 2, (80, 170, 210), 80), px, py)
    pg.draw.circle(surf, (84, 160, 205), (px, py), pr)
    pg.draw.circle(surf, (36, 82, 120), (px + 22, py + 20), pr)   # тень-полумесяц
    pg.draw.circle(surf, (214, 246, 255), (px - 26, py - 22), 7)

    surf.blit(layer, (0, 0))
    return apply_round_mask(surf, (82, 116, 172), 8)


def master_compact(layer):
    """Для маленьких размеров: без мелочей, корабль крупнее."""
    surf = pg.Surface((S, S), pg.SRCALPHA)
    surf.blit(vgrad(S, S, (20, 26, 62), (7, 10, 26)), (0, 0))
    blit_center(surf, glow(430, (60, 190, 240), 60), CX, 470)

    zoom = pg.transform.smoothscale(layer, (int(S * 1.28), int(S * 1.28)))
    x0 = (zoom.get_width() - S) // 2
    y0 = (zoom.get_height() - S) // 2
    surf.blit(zoom, (0, 0), area=pg.Rect(x0, y0, S, S))
    return apply_round_mask(surf, (96, 134, 196), 10)


# ---------------------------------------------------------------------------
# Масштабирование и запись ICO
# ---------------------------------------------------------------------------
def resize(surf, size):
    cur = surf
    w = surf.get_width()
    while w // 2 >= size:
        w //= 2
        cur = pg.transform.smoothscale(cur, (w, w))
    if w != size:
        cur = pg.transform.smoothscale(cur, (size, size))
    return cur


def save_ico(surfaces, path):
    """ICO с PNG-сжатыми кадрами (Windows Vista и новее)."""
    items = sorted(surfaces.items())
    blobs = []
    for size, s in items:
        bio = io.BytesIO()
        pg.image.save(s, bio, "icon.png")
        blobs.append((size, bio.getvalue()))
    header = struct.pack("<HHH", 0, 1, len(blobs))
    entries = b""
    data = b""
    offset = 6 + 16 * len(blobs)
    for size, blob in blobs:
        b = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
        data += blob
    with open(path, "wb") as f:
        f.write(header + entries + data)


def main():
    pg.init()
    layer = ship_layer()
    detailed = master_detailed(layer)
    compact = master_compact(layer)

    png = resize(detailed, 256)
    pg.image.save(png, PNG_PATH)

    sizes = {}
    for sz in (16, 24, 32, 48, 64, 128, 256):
        master = compact if sz <= 32 else detailed
        sizes[sz] = resize(master, sz)
    save_ico(sizes, ICO_PATH)

    if len(sys.argv) > 1:
        pg.image.save(resize(detailed, 512), sys.argv[1])
        pg.image.save(resize(compact, 128), sys.argv[1].replace(".png", "_compact.png"))

    print("PNG:", PNG_PATH, os.path.getsize(PNG_PATH), "байт")
    print("ICO:", ICO_PATH, os.path.getsize(ICO_PATH), "байт")
    pg.quit()


if __name__ == "__main__":
    main()
