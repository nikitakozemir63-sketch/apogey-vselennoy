#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«Звёздный патруль» — небольшой космический шутер на pygame.

Управление:
    ← →  или  A D      движение влево-вправо
    ↑ ↓  или  W S      движение вверх-вниз (в пределах нижней части экрана)
    ПРОБЕЛ             огонь (можно удерживать)
    P или ESC          пауза / продолжить
    M                  звук вкл/выкл
    E / F              активные способности из магазина (если куплены)
    R                  начать заново после Game Over
    Q                  выйти в главное меню из паузы
    ESC или Q          после Game Over — вернуться в главное меню

Главное меню: ↑ ↓ / W S или мышь — выбор пункта, ENTER / клик — открыть:
    ИГРАТЬ · МАГАЗИН · СТАТИСТИКА · КАК ИГРАТЬ · НАСТРОЙКИ · ПРОФИЛИ · ВЫХОД
В «Профилях»: N / Enter на «+ Новый профиль» — создать, F2 — переименовать,
Del — удалить, Enter — переключить активный профиль.

    При повышении уровня: 1 / 2 / 3, ← → + ENTER или клик мышью —
    выбрать одно из трёх случайных пассивных улучшений.

Запуск:  python space_shooter.py
"""

import array
import json
import math
import os
import random
import shutil
import sys

# Скрытый режим самопроверки готовой сборки: exe --smoke (без окна, код выхода 0/1)
SMOKE_TEST = "--smoke" in sys.argv
if SMOKE_TEST:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame as pg

# ---------------------------------------------------------------------------
# Константы и палитра
# ---------------------------------------------------------------------------
WIDTH, HEIGHT = 540, 760
FPS = 60

BG = (6, 8, 22)
WHITE = (245, 248, 255)
DIM = (150, 160, 185)
CYAN = (110, 225, 255)
YELLOW = (255, 225, 100)
ORANGE = (255, 150, 70)
RED = (255, 90, 90)
GREEN = (110, 240, 150)
PINK = (255, 130, 200)
PURPLE = (192, 128, 255)

def _resource_dir():
    """Папка ресурсов (иконка): в onefile-сборке — распакованный _MEIPASS."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


def _data_dir():
    """Папка сохранений: в собранной версии — %APPDATA%\\ZvezdnyiPatrul, в исходниках — рядом с игрой."""
    override = os.environ.get("SPACE_SHOOTER_DATA_DIR")
    if override:
        try:
            os.makedirs(override, exist_ok=True)
        except OSError:
            pass
        return override
    if getattr(sys, "frozen", False):
        if os.name == "nt":
            base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        else:
            base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, "ZvezdnyiPatrul")
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            path = os.path.dirname(os.path.abspath(sys.executable))
        return path
    return os.path.dirname(os.path.abspath(__file__))


def _migrate_legacy_saves(data_dir):
    """Один раз переносит сохранения, лежавшие рядом с exe, в папку данных."""
    if not getattr(sys, "frozen", False):
        return
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    if os.path.abspath(exe_dir) == os.path.abspath(data_dir):
        return
    for name in ("space_shooter_save.json", "space_shooter_highscore.json"):
        src = os.path.join(exe_dir, name)
        dst = os.path.join(data_dir, name)
        if os.path.exists(src) and not os.path.exists(dst):
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass


BASE_DIR = _resource_dir()
DATA_DIR = _data_dir()
_migrate_legacy_saves(DATA_DIR)
HIGHSCORE_FILE = os.path.join(DATA_DIR, "space_shooter_highscore.json")
PROFILE_FILE = os.path.join(DATA_DIR, "space_shooter_save.json")

# ---------------------------------------------------------------------------
# Широкое поле, окно и нативный рендер
# ---------------------------------------------------------------------------
CORE_W, CORE_H = 540, 760          # «ядро»: колонка меню и старое поле 540×760
MIN_FIELD_W, MAX_FIELD_W = CORE_W, 2200
WIN_DEFAULT = (1351, 760)          # стартовое окно: 16:9, поле 1351×760 без масштаба


def desktop_size():
    """Размер рабочего стола основного монитора — для безрамочного полноэкранного окна."""
    try:
        sizes = pg.display.get_desktop_sizes()
        if sizes:
            w, h = sizes[0]
            if w and h and w > 0 and h > 0:
                return int(w), int(h)
    except Exception:
        pass
    try:
        info = pg.display.Info()
        return int(info.current_w), int(info.current_h)
    except Exception:
        pass
    return WIN_DEFAULT


def place_window_fullscreen():
    """Принудительно ставит безрамное полноэкранное окно ровно на (0, 0).

    pygame/SDL создаёт NOFRAME-окно, но не обязан позиционировать его на (0,0) —
    окно может открыться сместившимся за край экрана. Держим его на весь экран.
    """
    try:
        import ctypes
        user32 = ctypes.windll.user32
        handle = pg.display.get_wm_info().get("window")
        if not handle:
            return
        w, h = desktop_size()
        SWP_NOZORDER = 0x0004
        SWP_SHOWWINDOW = 0x0040
        user32.SetWindowPos(handle, 0, 0, 0, int(w), int(h), SWP_NOZORDER | SWP_SHOWWINDOW)
    except Exception:
        pass


class _RenderState:
    """Общий рендер-контекст: канвас = (логические координаты + сдвиг) * масштаб.

    scale > 1 — нативный рендер в пикселях окна (полный экран, 4K…),
    ox/oy — сдвиг логических координат (меню в центрированной колонке 540).
    Состояние живёт на модуле pygame, чтобы переживать повторный импорт игры.
    """
    __slots__ = ("scale", "ox", "oy")

    def __init__(self):
        self.scale, self.ox, self.oy = 1.0, 0.0, 0.0


if not hasattr(pg, "_ss_render"):
    pg._ss_render = _RenderState()


def rx(v):
    st = pg._ss_render
    return int(round((v + st.ox) * st.scale))


def ry(v):
    st = pg._ss_render
    return int(round((v + st.oy) * st.scale))


def rp(x, y):
    return (rx(x), ry(y))


def rl(v):
    return v * pg._ss_render.scale


def lx_of(px):
    st = pg._ss_render
    return px / st.scale - st.ox


def ly_of(py):
    st = pg._ss_render
    return py / st.scale - st.oy


def set_render(scale=1.0, ox=0.0, oy=0.0):
    st = pg._ss_render
    st.scale, st.ox, st.oy = float(scale), float(ox), float(oy)


if not hasattr(pg.draw, "_ss_wrapped"):
    _PG_CIRCLE = pg.draw.circle
    _PG_RECT = pg.draw.rect
    _PG_POLYGON = pg.draw.polygon
    _PG_LINE = pg.draw.line
    _PG_LINES = pg.draw.lines
    _PG_ELLIPSE = pg.draw.ellipse
    _PG_ARC = pg.draw.arc

    def _xform_off():
        st = pg._ss_render
        return st.scale == 1.0 and st.ox == 0.0 and st.oy == 0.0

    def _w_circle(surface, color, center, radius, width=0):
        if _xform_off():
            return _PG_CIRCLE(surface, color, center, radius, width)
        st = pg._ss_render
        w = 0 if width == 0 else max(1, int(round(width * st.scale)))
        return _PG_CIRCLE(surface, color, (rx(center[0]), ry(center[1])),
                          max(1, int(round(radius * st.scale))), w)

    def _w_rect(surface, color, rect, width=0, *args, **kwargs):
        if _xform_off():
            return _PG_RECT(surface, color, rect, width, *args, **kwargs)
        st = pg._ss_render
        r = pg.Rect(rect)
        nr = pg.Rect(rx(r.x), ry(r.y),
                     max(1, int(round(r.w * st.scale))), max(1, int(round(r.h * st.scale))))
        w = 0 if width == 0 else max(1, int(round(width * st.scale)))
        if args:
            args = tuple(max(0, int(round(a * st.scale))) if isinstance(a, (int, float)) else a for a in args)
        if "border_radius" in kwargs:
            kwargs["border_radius"] = max(0, int(round(kwargs["border_radius"] * st.scale)))
        for kk in ("border_top_left_radius", "border_top_right_radius",
                   "border_bottom_left_radius", "border_bottom_right_radius"):
            if kk in kwargs and kwargs[kk] > 0:
                kwargs[kk] = max(0, int(round(kwargs[kk] * st.scale)))
        return _PG_RECT(surface, color, nr, w, *args, **kwargs)

    def _w_polygon(surface, color, points, width=0):
        if _xform_off():
            return _PG_POLYGON(surface, color, points, width)
        st = pg._ss_render
        pts = [(rx(p[0]), ry(p[1])) for p in points]
        w = 0 if width == 0 else max(1, int(round(width * st.scale)))
        return _PG_POLYGON(surface, color, pts, w)

    def _w_line(surface, color, start_pos, end_pos, width=1):
        if _xform_off():
            return _PG_LINE(surface, color, start_pos, end_pos, width)
        st = pg._ss_render
        w = max(1, int(round(width * st.scale)))
        return _PG_LINE(surface, color, (rx(start_pos[0]), ry(start_pos[1])),
                        (rx(end_pos[0]), ry(end_pos[1])), w)

    def _w_lines(surface, color, closed, points, width=1):
        if _xform_off():
            return _PG_LINES(surface, color, closed, points, width)
        st = pg._ss_render
        pts = [(rx(p[0]), ry(p[1])) for p in points]
        w = max(1, int(round(width * st.scale)))
        return _PG_LINES(surface, color, closed, pts, w)

    def _w_ellipse(surface, color, rect, width=0):
        if _xform_off():
            return _PG_ELLIPSE(surface, color, rect, width)
        st = pg._ss_render
        r = pg.Rect(rect)
        nr = pg.Rect(rx(r.x), ry(r.y),
                     max(1, int(round(r.w * st.scale))), max(1, int(round(r.h * st.scale))))
        w = 0 if width == 0 else max(1, int(round(width * st.scale)))
        return _PG_ELLIPSE(surface, color, nr, w)

    def _w_arc(surface, color, rect, start_angle, stop_angle, width=1):
        if _xform_off():
            return _PG_ARC(surface, color, rect, start_angle, stop_angle, width)
        st = pg._ss_render
        r = pg.Rect(rect)
        nr = pg.Rect(rx(r.x), ry(r.y),
                     max(1, int(round(r.w * st.scale))), max(1, int(round(r.h * st.scale))))
        w = max(1, int(round(width * st.scale)))
        return _PG_ARC(surface, color, nr, start_angle, stop_angle, w)

    pg.draw.circle = _w_circle
    pg.draw.rect = _w_rect
    pg.draw.polygon = _w_polygon
    pg.draw.line = _w_line
    pg.draw.lines = _w_lines
    pg.draw.ellipse = _w_ellipse
    pg.draw.arc = _w_arc
    pg.draw._ss_wrapped = True

# ---------------------------------------------------------------------------
# Характеристики врагов
# ---------------------------------------------------------------------------
ENEMY_SPECS = {
    "scout": dict(
        hp=1, r=14, score=10, xp=8, speed=125, sway=55, freq=2.6,
        fire=(2.2, 3.8), shot_speed=205, drop=0.05, color=(120, 222, 255),
        bullet_dmg=10, ram_dmg=12,
    ),
    "fighter": dict(
        hp=2, r=17, score=20, xp=18, speed=64, sway=36, freq=1.3,
        fire=(1.6, 2.6), shot_speed=245, drop=0.11, color=(255, 152, 88),
        bullet_dmg=12, ram_dmg=15,
    ),
    "tank": dict(
        hp=5, r=24, score=50, xp=45, speed=36, sway=18, freq=0.7,
        fire=(2.1, 3.0), shot_speed=215, drop=0.24, color=(192, 128, 255),
        bullet_dmg=16, ram_dmg=20,
    ),
    "boss": dict(
        hp=120, r=48, score=400, xp=300, speed=42, sway=150, freq=0.55,
        fire=(1.35, 1.35), shot_speed=230, drop=1.0, color=(255, 118, 160),
        bullet_dmg=20, ram_dmg=30,
    ),
    # «Ныряльщик»: висит у верхнего края, затем рывком бросается к игроку
    "diver": dict(
        hp=2, r=15, score=35, xp=25, speed=150, sway=40, freq=2.0,
        fire=(2.2, 3.4), shot_speed=215, drop=0.10, color=(110, 235, 170),
        bullet_dmg=10, ram_dmg=14,
    ),
    # «Щитоносец»: спереди (снизу) щит-дуга, гасит пули; уязвим с флангов
    "shield": dict(
        hp=4, r=20, score=60, xp=50, speed=44, sway=26, freq=0.9,
        fire=(2.0, 3.0), shot_speed=215, drop=0.22, color=(255, 205, 105),
        bullet_dmg=14, ram_dmg=18,
    ),
    # «Минёр»: медленно идёт зигзагом и оставляет на поле мины
    "miner": dict(
        hp=3, r=18, score=45, xp=35, speed=52, sway=44, freq=1.6,
        fire=(2.8, 3.8), shot_speed=200, drop=0.16, color=(170, 150, 120),
        bullet_dmg=10, ram_dmg=14,
    ),
    # мина «Минёра»: стоит на месте, мигает и взрывается веером пуль
    "mine": dict(
        hp=1, r=12, score=8, xp=6, speed=0, sway=0, freq=0.0,
        fire=(99.0, 99.0), shot_speed=150, drop=0.0, color=(255, 110, 80),
        bullet_dmg=12, ram_dmg=16,
    ),
    # «Разделитель»: при уничтожении распадается на 2–3 «Разведчиков»
    "splitter": dict(
        hp=4, r=18, score=60, xp=45, speed=42, sway=24, freq=0.8,
        fire=(2.0, 3.0), shot_speed=215, drop=0.20, color=(150, 190, 255),
        bullet_dmg=12, ram_dmg=16,
    ),
    # «Ремонтник»: не стреляет, чинит и даёт щит ближайшим врагам (с 8-й волны)
    "repairer": dict(
        hp=2, r=17, score=65, xp=55, speed=40, sway=30, freq=1.1,
        fire=(99.0, 99.0), shot_speed=0, drop=0.25, color=(140, 255, 190),
        bullet_dmg=0, ram_dmg=12,
    ),
    # «Спираль»: стреляет вращающейся спиралью медленных пуль
    "spiral": dict(
        hp=3, r=17, score=55, xp=40, speed=38, sway=30, freq=0.8,
        fire=(0.65, 0.65), shot_speed=170, drop=0.18, color=(255, 150, 230),
        bullet_dmg=10, ram_dmg=14,
    ),
    # --- придатки боссов (отдельные сущности со своим HP) ---
    # шлюз «Материнского корабля»: пока жив — выпускает врагов с палубы
    "bay": dict(
        hp=30, r=18, score=25, xp=20, speed=0, sway=0, freq=0.0,
        fire=(99.0, 99.0), shot_speed=0, drop=0.30, color=(255, 165, 90),
        bullet_dmg=0, ram_dmg=14,
    ),
    # орудие «Цербера»: пока живо — плотный огонь
    "turret": dict(
        hp=40, r=16, score=30, xp=25, speed=0, sway=0, freq=0.0,
        fire=(99.0, 99.0), shot_speed=235, drop=0.30, color=(255, 120, 90),
        bullet_dmg=14, ram_dmg=16,
    ),
    # третья (ульта) пушка «Цербера»: крупнее, крепче и стреляет веером из 3
    "turret_ult": dict(
        hp=60, r=19, score=45, xp=35, speed=0, sway=0, freq=0.0,
        fire=(99.0, 99.0), shot_speed=250, drop=0.35, color=(255, 95, 60),
        bullet_dmg=18, ram_dmg=18,
    ),
    # сегмент «Червя»: отдельный хитбокс, отстрел укорачивает тело
    "worm_seg": dict(
        hp=18, r=17, score=15, xp=12, speed=0, sway=0, freq=0.0,
        fire=(99.0, 99.0), shot_speed=0, drop=0.10, color=(120, 240, 160),
        bullet_dmg=0, ram_dmg=16,
    ),
}

# Константы новых врагов и боссов
SHIELD_HALF_ANGLE = 0.9     # половина угла щита «Щитоносца» (рад от вертикали вниз)
MINE_FUSE = 2.8             # задержка взрыва мины, с
BEAM_HALF = 15.0            # половина толщины луча «Лучевого стража», px
BEAM_CHARGE = 1.0           # зарядка луча (телеграф), с
BEAM_FIRE = 1.25            # время стрельбы лучом, с
BEAM_LEN = 3200.0           # длина луча, px (с запасом на всё поле — доходит до игрока)
GRAV_PULL = 155.0           # сила притяжения воронки «Гравитона», px/с
GRAV_TIME = 2.2             # время жизни воронки, с
WORM_SEG_COUNT = 5          # число сегментов «Червя»
WORM_SEG_SPACING = 32.0     # расстояние между сегментами, px
STASIS_BEAM_HALF = 17.0     # половина толщины луча стазиса «Лучевого стража», px
STASIS_BEAM_CHARGE = 1.15   # зарядка луча стазиса (телеграф), с
STASIS_BEAM_FIRE = 1.35     # время стрельбы лучом стазиса, с
STASIS_PARALYZE = 1.6       # паралич игрока после попадания луча стазиса, с
BIG_GRAV_TIME = 4.0         # время жизни большой воронки «Гравитона» (ульта), с
BIG_GRAV_PULL = 260.0       # притяжение большой воронки, px/с
BIG_GRAV_BLAST = 190.0      # радиус взрыва большой воронки, px
BOSS_INTRO_TIME = 1.6       # анимация появления босса, с
NEW_PICK_SHARE = 0.60       # доля новых врагов в волнах (остальные — старые)
NEW_WAVE_KINDS = ("diver", "shield", "miner", "splitter", "repairer", "spiral")
BOSS_TYPES = ("mothership", "beam", "graviton", "cerberus", "worm")
BOSS_NAMES = {
    "mothership": "Материнский корабль",
    "beam": "Лучевой страж",
    "graviton": "Гравитон",
    "cerberus": "Цербер",
    "worm": "Червь",
}
BOSS_COLORS = {
    "mothership": (182, 232, 140),
    "beam": (120, 200, 255),
    "graviton": (190, 120, 255),
    "cerberus": (255, 110, 70),
    "worm": (120, 240, 160),
}
# Хитбоксы боссов: (полуширина, вверх от центра, вниз от центра) — по моделям draw_enemy.
# У «Гравитона» дополнительно сфера радиуса 42 (см. hit_test), у «Червя» — голова.
BOSS_HIT_BOX = {
    "standard": (80.0, 38.0, 44.0),
    "beam": (76.0, 36.0, 42.0),
    "mothership": (94.0, 40.0, 26.0),
    "graviton": (86.0, 20.0, 20.0),
    "cerberus": (44.0, 32.0, 30.0),
    "worm": (46.0, 30.0, 40.0),
}


def _worm_head_armored(e):
    """«Червь»: пока жив хотя бы один сегмент, голова неуязвима и пропускает пули.

    Последний оставшийся сегмент висит вплотную под головой и попадает в её
    хитбокс, поэтому пули не должны гаснуть о голову — иначе сегмент не
    достать и босса нельзя добить.
    """
    return (e.kind == "boss" and getattr(e, "boss_type", "") == "worm"
            and any(not s.dead for s in getattr(e, "segments", [])))


POWERUP_COLORS = {
    "rapid": YELLOW,
    "double": CYAN,
    "shield": GREEN,
    "life": PINK,
}

# ---------------------------------------------------------------------------
# Пассивные улучшения: при повышении уровня выпадают 3 случайные карточки.
# Редкость влияет на шанс: обычные — часто, эпические и легендарные — крайне редко.
# ---------------------------------------------------------------------------
MAX_LEVEL = 35

RAPID_TIME = 4.0      # базовое время «Скорострельности» (в магазине его можно увеличить)
DOUBLE_TIME = 5.0     # базовое время «Двойной атаки» (в магазине его можно увеличить)
PHOENIX_HP = 60       # с каким здоровьем «Феникс» возрождает корабль
PHOENIX_WEIGHT = 0.3  # множитель шанса выпадения «Феникса» (0.3 = в ~3.3 раза реже)

# Удача: пассивные навыки «ФАРТ» и «ТАЛИСМАН»
LUCK_DROP_PER_STACK = 0.25    # «Фарт»: +25% к шансу выпадения бонусов из врагов за стак
LUCK_RARITY_PER_STACK = 0.50  # «Талисман»: вес редких/эпических/легендарных ×1.5 за стак

# Астероиды (базовые значения и товары магазина)
ASTEROID_HP = 3               # сколько попаданий держит астероид
ASTEROID_RAM_DMG = 12         # урон по игроку при таране
ASTEROID_SHARD_RADIUS = 90.0  # радиус осколков при разрушении
ASTEROID_SHARD_BOSS_DMG = 8.0  # урон осколков по боссу

# Числовая система здоровья и щита игрока (как HP у боссов и врагов)
PLAYER_MAX_HP = 100         # базовое здоровье игрока
HP_PER_ARMOR = 15           # «Броня»: +15 к максимуму здоровья (и +15 сейчас) за стак
HP_PER_HEALTH_SHOP = 25     # товар «Здоровье»: +25 к максимуму здоровья за уровень
SHIELD_MAX_HP = 50          # базовый запас щита
LIFE_POWERUP_HEAL = 25      # бонус «+1 жизнь» теперь лечит 25 здоровья

RARITIES = {
    "common": dict(name="ОБЫЧНОЕ", color=(170, 185, 215), weight=100.0),
    "rare": dict(name="РЕДКОЕ", color=(90, 170, 255), weight=40.0),
    "epic": dict(name="ЭПИЧЕСКОЕ", color=(200, 120, 255), weight=8.0),
    "legendary": dict(name="ЛЕГЕНДАРНОЕ", color=(255, 200, 70), weight=3.0),
}

UPGRADES = {
    "armor": dict(
        max=6, rarity="common", title="БРОНЯ",
        desc=lambda p: f"+{HP_PER_ARMOR} здоровья к максимуму (и +{HP_PER_ARMOR} сейчас). Максимум здоровья: {p.max_hp} → {p.max_hp + HP_PER_ARMOR}",
        status=lambda p: f"макс. здоровье: {p.max_hp}",
    ),
    "firerate": dict(
        max=5, rarity="common", title="СКОРО-\nСТРЕЛЬНОСТЬ",
        desc=lambda p: firerate_desc(p),
        status=lambda p: f"перезарядка −{round((1.0 - p.fire_mult) * 100)}%",
    ),
    "caliber": dict(
        max=5, rarity="common", title="КАЛИБР",
        desc=lambda p: caliber_desc(p),
        status=lambda p: f"урон пули: {fmt_num(p.damage)}",
    ),
    "shieldgen": dict(
        max=2, rarity="rare", title="ЩИТ-\nГЕНЕРАТОР",
        desc=lambda p: shieldgen_desc(p),
        status=lambda p: f"щит возвращается за {fmt_num(p.shield_regen)} с",
    ),
    "double": dict(
        max=1, rarity="epic", title="ДВОЙНАЯ\nАТАКА",
        desc=lambda p: "Постоянно: каждый выстрел — дополнительный ствол рядом (пули летят параллельно)",
        status=lambda p: "двойной залп (2 ствола)",
    ),
    "speed": dict(
        max=3, rarity="common", title="МАНЕВР",
        desc=lambda p: "Скорость корабля +10%",
        status=lambda p: f"скорость +{round((p.speed / 330.0 - 1.0) * 100)}%",
    ),
    # ------------------------------- редкие -------------------------------
    "handson": dict(
        max=2, rarity="rare", title="УМЕЛЫЕ\nРУКИ",
        desc=lambda p: "Длительность бонусов +25%",
        status=lambda p: f"бонусы +{round((p.power_dur_mult - 1.0) * 100)}%",
    ),
    "magnet": dict(
        max=2, rarity="rare", title="МАГНИТ",
        desc=lambda p: "Радиус подбора бонусов +50%",
        status=lambda p: f"радиус подбора +{round((p.pickup_mult - 1.0) * 100)}%",
    ),
    "luck_drop": dict(
        max=3, rarity="rare", title="ФАРТ",
        desc=lambda p: f"Шанс выпадения бонусов из врагов +{round(LUCK_DROP_PER_STACK * 100)}% за стак",
        status=lambda p: f"шанс бонусов +{round((p.drop_mult - 1.0) * 100)}%",
    ),
    # ------------------------------ эпические -----------------------------
    "luck_rarity": dict(
        max=2, rarity="epic", title="ТАЛИСМАН",
        desc=lambda p: f"Редкие, эпические и легендарные улучшения выпадают чаще: вес ×{fmt_num(1.0 + LUCK_RARITY_PER_STACK)} за стак",
        status=lambda p: f"редкие улучшения ×{fmt_num(p.luck_mult)}",
    ),
    "overcharge": dict(
        max=1, rarity="epic", title="СВЕРХЗАРЯД",
        desc=lambda p: overcharge_desc(p),
        status=lambda p: f"весь урон +{round((overcharge_mult(p) - 1.0) * 100)}%",
    ),
    # ------------------------------ легендарные ---------------------------
    "phoenix": dict(
        max=1, rarity="legendary", title="ФЕНИКС",
        desc=lambda p: f"Один раз за забег: при смерти корабль возрождается с {PHOENIX_HP} здоровья",
        status=lambda p: "возрождение использовано" if p.phoenix_used else "возрождение готово",
        weight_mult=PHOENIX_WEIGHT,   # выпадает заметно реже остальных легендарных
    ),
    "crit": dict(
        max=1, rarity="legendary", title="ТОЧНЫЙ\nУДАР",
        desc=lambda p: "20% шанс, что пуля нанесёт двойной урон",
        status=lambda p: "крит 20% ×2 урон",
    ),
}

# ---------------------------------------------------------------------------
# Оружие: покупается в магазине (постоянно), два слота, переключение в бою.
# Параметры: cd — перезарядка (с), dmg — множитель урона, shots — число пуль
# веером (spread — полный угол веера), speed — скорость пули, r — радиус,
# pierce — пробитие насквозь, explode — урон взрыва по площади (радиус),
# homing — самонаведение, chain — цепная молния (радиус).
# ---------------------------------------------------------------------------
WEAPON_SLOTS = 2
W_START = "blaster"       # стартовое оружие (обычное, всегда доступно)

WEAPONS = {
    # ------------------------------ обычные (3) ------------------------------
    "blaster": dict(
        name="Импульсный бластер", rarity="common", price=0,
        desc="Стандартный бластер: одна пуля, ровный урон",
        cd=0.27, dmg=1.0, shots=1, spread=0.0, speed=780.0, r=4, pierce=0,
        explode=0.0, homing=0.0, chain=0, mag=18, reload=1.5,
    ),
    "scatter": dict(
        name="Картечь", rarity="common", price=120,
        desc="4 пули веером, урон каждой — 45% от основного, чуть медленнее",
        cd=0.42, dmg=0.45, shots=4, spread=0.55, speed=700.0, r=4, pierce=0,
        explode=0.0, homing=0.0, chain=0, mag=10, reload=1.9,
    ),
    "rapid": dict(
        name="Скорострел", rarity="common", price=160,
        desc="Быстрый огонь: перезарядка 0.15 с, урон 60%",
        cd=0.15, dmg=0.60, shots=1, spread=0.0, speed=820.0, r=3, pierce=0,
        explode=0.0, homing=0.0, chain=0, mag=36, reload=1.8,
    ),
    "heavy": dict(
        name="Тяжёлый бластер", rarity="common", price=220,
        desc="Одна крупная пуля: урон ×2.1, но перезарядка 0.52 с",
        cd=0.52, dmg=2.10, shots=1, spread=0.0, speed=740.0, r=6, pierce=0,
        explode=0.0, homing=0.0, chain=0, mag=10, reload=2.1,
    ),
    # ------------------------------- редкие (3) ------------------------------
    "plasma": dict(
        name="Плазменный резак", rarity="rare", price=520,
        desc="Пуля пробивает насквозь до 3 врагов (pierce 2)",
        cd=0.34, dmg=0.9, shots=1, spread=0.0, speed=800.0, r=4, pierce=2,
        explode=0.0, homing=0.0, chain=0, mag=15, reload=1.8,
    ),
    "rocket": dict(
        name="Ракетница", rarity="rare", price=600,
        desc="Самонаводящаяся ракета, взрыв по площади (радиус 70)",
        cd=0.60, dmg=1.2, shots=1, spread=0.0, speed=520.0, r=6, pierce=0,
        explode=1.0, homing=1.0, chain=0, mag=6, reload=2.4,
    ),
    "chain": dict(
        name="Цепная молния", rarity="rare", price=680,
        desc="Попадание перескакивает на 2 ближайших врага (радиус 130)",
        cd=0.30, dmg=0.8, shots=1, spread=0.0, speed=820.0, r=3, pierce=0,
        explode=0.0, homing=0.0, chain=2, mag=18, reload=1.8,
    ),
    # ----------------------------- эпические (2) -----------------------------
    "railgun": dict(
        name="Рельсотрон", rarity="epic", price=1100,
        desc="Толстый пробивающий заряд: урон ×3.2, пробивает 3 врагов, 0.62 с",
        cd=0.62, dmg=3.2, shots=1, spread=0.0, speed=950.0, r=7, pierce=2,
        explode=0.0, homing=0.0, chain=0, mag=8, reload=2.2,
    ),
    "fan": dict(
        name="Веер", rarity="epic", price=1200,
        desc="7 пуль в секторе 140°, урон каждой 50%",
        cd=0.46, dmg=0.50, shots=7, spread=2.44, speed=760.0, r=4, pierce=0,
        explode=0.0, homing=0.0, chain=0, mag=12, reload=2.1,
    ),
    # ---------------------------- легендарные (2) -----------------------------
    "annihilator": dict(
        name="Аннигилятор", rarity="legendary", price=2400,
        desc="Тройной залп пробивающих разрывных снарядов (урон ×1.5, взрыв, пробитие 2)",
        cd=0.55, dmg=1.5, shots=3, spread=0.26, speed=820.0, r=6, pierce=2,
        explode=1.0, homing=0.0, chain=0, mag=9, reload=2.5,
    ),
    "blackhole": dict(
        name="Чёрная дыра", rarity="legendary", price=2800,
        desc="Заряд создаёт воронку: тянет врагов к себе и жжёт их 2 с",
        cd=1.10, dmg=0.6, shots=1, spread=0.0, speed=560.0, r=7, pierce=0,
        explode=0.0, homing=1.0, chain=0, blackhole=1, mag=5, reload=3.0,
    ),
}

WEAPON_KEYS = list(WEAPONS.keys())

# Эффекты оружия
EXPLODE_RADIUS = 70.0     # радиус взрыва снаряда
CHAIN_RADIUS = 130.0      # радиус цепной молнии
CHAIN_FALLOFF = 0.7       # урон перескока
BLACKHOLE_DUR = 2.0       # время жизни воронки, с
BLACKHOLE_RADIUS = 140.0  # радиус притяжения воронки
BLACKHOLE_PULL = 200.0    # скорость притяжения врагов, px/с
# Товары магазина: «Боезапас» — +25% патронов в магазине за уровень,
# «Быстрая перезарядка» — −15% времени перезарядки оружия за уровень
MAG_AMMO_PER_LEVEL = 0.25
MAG_MAX_LEVEL = 4
RELOAD_PER_LEVEL = 0.15
RELOAD_MAX_LEVEL = 4
# Звук выстрела по оружию
WEAPON_SOUNDS = {
    "blaster": "shoot", "scatter": "shoot_heavy", "rapid": "shoot_light",
    "heavy": "shoot_heavy", "plasma": "shoot_light", "rocket": "shoot_rocket",
    "chain": "shoot_light", "railgun": "shoot_rail", "fan": "shoot_heavy",
    "annihilator": "shoot_rail", "blackhole": "shoot_rocket",
}
# Цвет пули по редкости оружия
WEAPON_COLORS = {
    "common": CYAN,
    "rare": (110, 190, 255),
    "epic": (205, 130, 255),
    "legendary": (255, 205, 85),
}
# Цвет пули конкретного оружия (для узнаваемости каждого ствола)
WEAPON_SHOT_COLORS = {
    "blaster": CYAN,
    "scatter": (255, 190, 90),
    "rapid": (255, 248, 150),
    "heavy": (255, 120, 70),
    "plasma": (110, 255, 215),
    "rocket": (255, 150, 80),
    "chain": (150, 220, 255),
    "railgun": (200, 120, 255),
    "fan": (255, 95, 190),
    "annihilator": (255, 200, 60),
    "blackhole": (170, 90, 255),
}

# ---------------------------------------------------------------------------
# Монеты и магазин (постоянная валюта между забегами)
# ---------------------------------------------------------------------------
COIN_DROP_CHANCE = 0.15
COIN_DROPS = {"scout": 1, "fighter": 2, "tank": 5, "boss": 10,
              "diver": 2, "shield": 4, "miner": 3, "splitter": 4,
              "repairer": 4, "spiral": 3, "bay": 2, "turret": 2}

SHOP_CATS = {
    "common": dict(name="ОБЫЧНЫЕ", color=(170, 185, 215)),
    "rare": dict(name="РЕДКИЕ", color=(90, 170, 255)),
    "epic": dict(name="ЭПИЧЕСКИЕ", color=(200, 120, 255)),
    "legendary": dict(name="ЛЕГЕНДАРНЫЕ", color=(255, 200, 70)),
    "interactive": dict(name="МАЯКИ И ПОРТАЛЫ", color=(120, 220, 190)),
    "asteroid": dict(name="АСТЕРОИДЫ", color=(205, 175, 130)),
    "weapon": dict(name="ОРУЖИЕ", color=(255, 185, 100)),
    "cosmetic": dict(name="КОСМЕТИКА", color=(255, 130, 200)),
}

# Лимиты уровней улучшения по редкости: обычные — 6, редкие — 4, эпические — 2.
SHOP_MAX = {"common": 6, "rare": 4, "epic": 2}

# Улучшения маяков и порталов (механики широкого поля).
BEACON_BASE_RADIUS = 240.0   # радиус импульса маяка
BEACON_BASE_CD = 7.0         # перезарядка маяка, с
BEACON_BASE_BOSS_DMG = 20.0  # урон импульса по боссу
PORTAL_BASE_RADIUS = 30.0    # радиус входа в портал
PORTAL_BASE_LOCK = 1.2       # блокировка переноса, с
PORTAL_BASE_INVULN = 0.9     # неуязвимость после переноса, с

SHOP = [
    # --- обычные: базовые характеристики, до 6 уровней ---
    dict(key="health", cat="common", name="Здоровье",
         desc="+25 к максимуму здоровья за уровень. Забег начинается с полным здоровьем",
         max=6, prices=(40, 80, 140, 230, 370, 580)),
    dict(key="damage", cat="common", name="Урон",
         desc="+1 к урону каждой пули за уровень",
         max=6, prices=(55, 105, 180, 290, 450, 680)),
    dict(key="attack", cat="common", name="Скорость атаки",
         desc="Перезарядка −5% за уровень",
         max=6, prices=(45, 85, 145, 235, 370, 560)),
    dict(key="speed", cat="common", name="Скорость",
         desc="Скорость корабля +5% за уровень",
         max=6, prices=(35, 70, 120, 190, 295, 440)),
    # --- редкие: больше времени действия бонусов, до 4 уровней ---
    dict(key="long_rapid", cat="rare", name="Долгий импульс",
         desc="Бонус «Скорострельность» действует на 20% дольше за уровень",
         max=4, prices=(100, 190, 330, 540)),
    dict(key="long_double", cat="rare", name="Долгий залп",
         desc="Бонус «Двойная атака» действует на 20% дольше за уровень",
         max=4, prices=(100, 190, 330, 540)),
    dict(key="magazine", cat="rare", name="Боезапас",
         desc="Патронов в магазине +25% за уровень",
         max=4, prices=(120, 220, 380, 600)),
    dict(key="fast_reload", cat="rare", name="Быстрая перезарядка",
         desc="Время перезарядки оружия −15% за уровень",
         max=4, prices=(130, 240, 410, 650)),
    # --- эпические: качество пассивных навыков, до 2 уровней ---
    dict(key="up_caliber", cat="epic", name="Совершенный калибр",
         desc="«Калибр» даёт +2 урона за стак вместо +1 (2-й уровень — +3)",
         max=2, prices=(380, 850)),
    dict(key="up_firerate", cat="epic", name="Скорострельный затвор",
         desc="«Скорострельность»: перезарядка −12% за стак вместо −8% (2-й уровень — −16%)",
         max=2, prices=(330, 740)),
    dict(key="up_overcharge", cat="epic", name="Усиленный сверхзаряд",
         desc="«Сверхзаряд» даёт +40% урона вместо +25% (2-й уровень — +55%)",
         max=2, prices=(360, 800)),
    dict(key="up_shield", cat="epic", name="Мастер щита",
         desc="Щит-генератор восстанавливает щит за 8/5 с вместо 20/12 с (2-й уровень — 5/3 с)",
         max=2, prices=(350, 780)),
    # --- маяки и порталы: отдельные улучшения интерактивов ---
    dict(key="beacon_radius", cat="interactive", name="Широкий импульс",
         desc="Радиус импульса маяка 240 → 300 → 360",
         max=2, prices=(220, 520)),
    dict(key="beacon_cd", cat="interactive", name="Частый резонанс",
         desc="Перезарядка маяка 7 → 5.5 → 4 с",
         max=2, prices=(240, 560)),
    dict(key="beacon_boss", cat="interactive", name="Удар по боссу",
         desc="Урон импульса маяка по боссу 20 → 30 → 42",
         max=2, prices=(210, 500)),
    dict(key="portal_radius", cat="interactive", name="Широкий перенос",
         desc="Радиус входа в портал 30 → 40 → 50",
         max=2, prices=(180, 440)),
    dict(key="portal_invuln", cat="interactive", name="Долгая защита",
         desc="Неуязвимость после переноса 0.9 → 1.4 → 1.9 с",
         max=2, prices=(190, 460)),
    dict(key="portal_cd", cat="interactive", name="Быстрый вихрь",
         desc="Блокировка переноса 1.2 → 0.8 → 0.5 с",
         max=2, prices=(210, 500)),
    # --- астероиды: меньше урона по игроку, меньше здоровья, больше урона по врагам ---
    dict(key="ast_ram", cat="asteroid", name="Лёгкие астероиды",
         desc="Урон тарана астероида по игроку 12 → 9 → 6",
         max=2, prices=(190, 460)),
    dict(key="ast_hp", cat="asteroid", name="Хрупкие глыбы",
         desc="Здоровье астероида 3 → 2 → 1 (меньше выстрелов на разрушение)",
         max=2, prices=(220, 520)),
    dict(key="ast_shard", cat="asteroid", name="Осколочный удар",
         desc="Радиус осколков астероида 90 → 120 → 150; урон боссу 8 → 12 → 18",
         max=2, prices=(240, 560)),
    # --- оружие: покупается один раз за монеты, ставится в слот в меню «Персонаж» ---
    dict(key="w_scatter", cat="weapon", name="Картечь",
         desc="4 пули веером, урон 45%; магазин 6 патр., перезарядка 1.3 с",
         max=1, prices=(120,), weapon="scatter"),
    dict(key="w_rapid", cat="weapon", name="Скорострел",
         desc="Быстрый огонь, урон 60%; магазин 24 патр., перезарядка 1.2 с",
         max=1, prices=(160,), weapon="rapid"),
    dict(key="w_heavy", cat="weapon", name="Тяжёлый бластер",
         desc="Крупная пуля, урон ×2.1; магазин 6 патр., перезарядка 1.4 с",
         max=1, prices=(220,), weapon="heavy"),
    dict(key="w_plasma", cat="weapon", name="Плазменный резак",
         desc="Пробивает до 3 врагов; магазин 10 патр., перезарядка 1.2 с",
         max=1, prices=(520,), weapon="plasma"),
    dict(key="w_rocket", cat="weapon", name="Ракетница",
         desc="Самонаводящаяся ракета, взрыв (радиус 70); магазин 4 патр., перезарядка 1.6 с",
         max=1, prices=(600,), weapon="rocket"),
    dict(key="w_chain", cat="weapon", name="Цепная молния",
         desc="Перескок на 2 врагов (радиус 130); магазин 12 патр., перезарядка 1.2 с",
         max=1, prices=(680,), weapon="chain"),
    dict(key="w_railgun", cat="weapon", name="Рельсотрон",
         desc="Урон ×3.2, пробивает 3 врагов; магазин 5 патр., перезарядка 1.5 с",
         max=1, prices=(1100,), weapon="railgun"),
    dict(key="w_fan", cat="weapon", name="Веер",
         desc="7 пуль в секторе 140°, урон 50%; магазин 8 патр., перезарядка 1.4 с",
         max=1, prices=(1200,), weapon="fan"),
    dict(key="w_annihilator", cat="weapon", name="Аннигилятор",
         desc="Тройной залп разрывных снарядов (×1.5, взрыв, пробитие 2); магазин 6 патр., перезарядка 1.7 с",
         max=1, prices=(2400,), weapon="annihilator"),
    dict(key="w_blackhole", cat="weapon", name="Чёрная дыра",
         desc="Воронка тянет и жжёт врагов 2 с; магазин 3 патр., перезарядка 2.0 с",
         max=1, prices=(2800,), weapon="blackhole"),
    # --- легендарные: активные способности ---
    dict(key="act_bomb", cat="legendary", name="Аварийный залп",
         desc="Активная способность: уничтожает все пули врагов и наносит 12 урона всем врагам на экране. Перезарядка 30 с",
         max=1, prices=(900,)),
    dict(key="act_stasis", cat="legendary", name="Стазис",
         desc="Активная способность: замедляет врагов и их пули почти вдвое на 4 с. Перезарядка 40 с",
         max=1, prices=(1100,)),
    # --- косметика: скины ---
    dict(key="skin_red", cat="cosmetic", name="Скин «Алый страж»",
         desc="Красная раскраска корабля. Нажмите ещё раз, чтобы снять",
         max=1, prices=(1400,), skin="red"),
    dict(key="skin_emerald", cat="cosmetic", name="Скин «Изумруд»",
         desc="Зелёная раскраска корабля. Нажмите ещё раз, чтобы снять",
         max=1, prices=(1500,), skin="emerald"),
    dict(key="skin_gold", cat="cosmetic", name="Скин «Золотой»",
         desc="Золотая раскраска корабля. Нажмите ещё раз, чтобы снять",
         max=1, prices=(1800,), skin="gold"),
    # --- вид боя 2.5D: открывается один раз, дальше переключается свободно ---
    dict(key="view_25d", cat="cosmetic", name="Панорамный визор",
         desc="Открывает вид боя 2.5D (псевдо-3D). Переключать можно здесь, в «Настройках» или на главном экране",
         max=1, prices=(3000,), view=True),
]

SKINS = {
    "default": dict(
        hull=(228, 238, 250), shade=(150, 175, 205), wing=(78, 122, 175), wing_hi=(120, 170, 225),
        cockpit=(70, 205, 255), cockpit_hi=(215, 250, 255),
    ),
    "red": dict(
        hull=(252, 228, 220), shade=(196, 138, 126), wing=(188, 66, 58), wing_hi=(236, 112, 92),
        cockpit=(255, 186, 92), cockpit_hi=(255, 240, 200),
    ),
    "emerald": dict(
        hull=(226, 250, 232), shade=(130, 190, 156), wing=(58, 148, 100), wing_hi=(100, 200, 148),
        cockpit=(190, 255, 170), cockpit_hi=(240, 255, 230),
    ),
    "gold": dict(
        hull=(255, 244, 208), shade=(208, 172, 96), wing=(190, 138, 40), wing_hi=(242, 200, 96),
        cockpit=(120, 220, 255), cockpit_hi=(240, 252, 255),
    ),
}

# ---------------------------------------------------------------------------
# Мелкие утилиты
# ---------------------------------------------------------------------------
_fonts = {}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def xp_needed(level):
    """Сколько опыта нужно, чтобы перейти с уровня level на level + 1."""
    return 80 + 45 * (level - 1)


def fmt_num(v):
    """Число без лишних нулей: 2, 2.5, 1.25."""
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return ("%.2f" % v).rstrip("0").rstrip(".")


def damage_with(p, extra=0):
    """Урон пули с учётом «Калибра», «Сверхзаряда», магазина и добавки extra."""
    cal_stacks = p.upg["caliber"] + extra
    cal = cal_stacks * (1 + min(2, int(p.bonus.get("up_caliber", 0))))
    base = 1 + cal + p.bonus.get("damage", 0)
    if p.upg["overcharge"] > 0:
        base *= overcharge_mult(p)
    return base


def overcharge_mult(p):
    """Множитель «Сверхзаряда»: 1.25, с «Усиленным сверхзарядом» — до 1.55 (2 уровня)."""
    return 1.25 + 0.15 * min(2, int(p.bonus.get("up_overcharge", 0)))


def overcharge_desc(p):
    m = overcharge_mult(p)
    return f"Весь урон +{round((m - 1.0) * 100)}% ({fmt_num(p.damage)} → {fmt_num(p.damage * m)})"


def caliber_desc(p):
    step = 1 + min(2, int(p.bonus.get("up_caliber", 0)))
    return f"Урон каждой пули +{step} ({fmt_num(p.damage)} → {fmt_num(damage_with(p, 1))})"


def firerate_desc(p):
    step = 8 + 4 * min(2, int(p.bonus.get("up_firerate", 0)))
    return f"Перезарядка −{step}%. Эффект накапливается"


def shieldgen_desc(p):
    lvl = min(2, int(p.bonus.get("up_shield", 0)))
    faster = {0: 12.0, 1: 5.0, 2: 3.0}[lvl]
    if p.upg["shieldgen"] == 0:
        return f"Даёт щит на {SHIELD_MAX_HP} ед. Когда запас щита исчерпан, он восстанавливается за {fmt_num(p.shield_regen)} с"
    return f"Щит восстанавливается быстрее: {fmt_num(p.shield_regen)} → {fmt_num(faster)} с"


def single_line_title(title):
    """Склеивает многострочное название в одну строку: «БОКОВЫЕ\\nОРУДИЯ» → «БОКОВЫЕ ОРУДИЯ»."""
    out = ""
    for part in title.split("\n"):
        if out and not out.endswith("-"):
            out += " "
        out += part
    return out


def wrap_text(text, font, max_width):
    """Разбивает текст на строки по ширине (учитывает явные переносы)."""
    lines = []
    for part in text.split("\n"):
        cur = ""
        for w in part.split():
            test = (cur + " " + w).strip()
            if font.size(test)[0] <= max_width:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                while font.size(w)[0] > max_width and len(w) > 1:
                    cut = len(w)
                    while cut > 1 and font.size(w[:cut])[0] > max_width:
                        cut -= 1
                    lines.append(w[:cut])
                    w = w[cut:]
                cur = w
        if cur:
            lines.append(cur)
    return lines or [""]


def get_font(size, bold=True):
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = pg.font.SysFont("segoeui,verdana,arial", size, bold=bold)
    return _fonts[key]


def draw_text(surf, txt, size, color, pos, anchor="topleft", alpha=255):
    fs = max(8, int(round(size * pg._ss_render.scale)))
    img = get_font(fs).render(txt, True, color)
    if alpha < 255:
        img.set_alpha(alpha)
    rect = img.get_rect(**{anchor: rp(pos[0], pos[1])})
    surf.blit(img, rect)
    return rect


def draw_glow_text(surf, txt, size, color, center, glow_color):
    fs = max(8, int(round(size * pg._ss_render.scale)))
    f = get_font(fs)
    base = f.render(txt, True, color)
    glow = f.render(txt, True, glow_color)
    rect = base.get_rect(center=rp(center[0], center[1]))
    d = max(1, int(round(3 * pg._ss_render.scale)))
    for dx, dy in ((-d, 0), (d, 0), (0, -d), (0, d), (-d, -d), (d, d), (-d, d), (d, -d)):
        surf.blit(glow, rect.move(dx, dy))
    surf.blit(base, rect)
    return rect


# ---------------------------------------------------------------------------
# Профили, настройки и сохранение
# ---------------------------------------------------------------------------
VERSION = "1.0"
MAX_PROFILES = 8
FADE_DUR = 0.4
NAME_MAX = 16

DEFAULT_STATS = dict(runs=0, kills=0, bosses=0, best_bosses=0, coins_total=0, best_wave=0)
DEFAULT_SETTINGS = dict(volume=1.0, shake=True)

# Переназначаемые действия и клавиши по умолчанию (для каждого действия — список клавиш)
BIND_ACTIONS = [
    ("left", "Влево"),
    ("right", "Вправо"),
    ("up", "Вверх"),
    ("down", "Вниз"),
    ("fire", "Огонь"),
    ("bomb", "Аварийный залп"),
    ("stasis", "Стазис"),
    ("swap", "Смена оружия"),
]
DEFAULT_BINDS = {
    "left": [pg.K_LEFT, pg.K_a],
    "right": [pg.K_RIGHT, pg.K_d],
    "up": [pg.K_UP, pg.K_w],
    "down": [pg.K_DOWN, pg.K_s],
    "fire": [pg.K_SPACE],
    "bomb": [pg.K_e],
    "stasis": [pg.K_f],
    "swap": [pg.K_TAB],
}
# Клавиши системных действий (меню, пауза, звук, перезапуск, F1–F12 тестера) — их назначить нельзя
RESERVED_BIND_KEYS = {pg.K_ESCAPE, pg.K_RETURN, pg.K_KP_ENTER, pg.K_p, pg.K_m, pg.K_q, pg.K_r}
RESERVED_BIND_KEYS |= {getattr(pg, f"K_F{i}") for i in range(1, 13)}

KEY_LABELS = {
    pg.K_LEFT: "←", pg.K_RIGHT: "→", pg.K_UP: "↑", pg.K_DOWN: "↓",
    pg.K_SPACE: "ПРОБЕЛ", pg.K_RETURN: "ENTER", pg.K_KP_ENTER: "ENTER",
    pg.K_LSHIFT: "SHIFT", pg.K_RSHIFT: "SHIFT", pg.K_LCTRL: "CTRL", pg.K_RCTRL: "CTRL",
    pg.K_LALT: "ALT", pg.K_RALT: "ALT", pg.K_TAB: "TAB", pg.K_BACKSPACE: "BACKSPACE",
    pg.K_INSERT: "INSERT", pg.K_DELETE: "DELETE", pg.K_HOME: "HOME", pg.K_END: "END",
    pg.K_PAGEUP: "PGUP", pg.K_PAGEDOWN: "PGDN", pg.K_CAPSLOCK: "CAPS", pg.K_NUMLOCK: "NUMLK",
}


def key_name(k):
    """Человекочитаемое имя клавиши для интерфейса."""
    if k in KEY_LABELS:
        return KEY_LABELS[k]
    try:
        n = pg.key.name(k)
    except Exception:
        n = ""
    return n.upper() if n else f"K{k}"


def clean_binds(raw):
    """Проверенные привязки: известные действия, допустимые клавиши, без системных."""
    out = {k: list(v) for k, v in DEFAULT_BINDS.items()}
    if isinstance(raw, dict):
        for action in DEFAULT_BINDS:
            val = raw.get(action)
            if isinstance(val, (list, tuple)) and val:
                keys = []
                for code in val:
                    try:
                        code = int(code)
                    except (TypeError, ValueError):
                        continue
                    if code < 0 or code in RESERVED_BIND_KEYS or code in keys:
                        continue
                    keys.append(code)
                if keys:
                    out[action] = keys
    return out


# Геймпад: переназначаемые игровые действия и кнопки по умолчанию
PAD_BIND_ACTIONS = [
    ("fire", "Огонь"),
    ("bomb", "Аварийный залп"),
    ("stasis", "Стазис"),
    ("swap", "Смена оружия"),
]
DEFAULT_PAD_BINDS = {
    "fire": ["a"],
    "bomb": ["b"],
    "stasis": ["x"],
    "swap": ["y", "lb", "rb"],
}
# Сырые кнопки геймпада (до привязки) и их подписи.
# start/back — системные (пауза, подтверждение/назад в меню), их назначать нельзя.
PAD_BUTTON_ORDER = ("a", "b", "x", "y", "lb", "rb", "start", "back")
PAD_BUTTON_LABELS = {
    "a": "A", "b": "B", "x": "X", "y": "Y",
    "lb": "LB", "rb": "RB", "start": "START", "back": "BACK",
}
PAD_RESERVED_BUTTONS = {"start", "back"}


def pad_button_name(code):
    """Человекочитаемое имя кнопки геймпада."""
    return PAD_BUTTON_LABELS.get(code, str(code).upper())


def clean_pad_binds(raw):
    """Проверенные привязки геймпада: известные действия и кнопки, без системных."""
    out = {k: list(v) for k, v in DEFAULT_PAD_BINDS.items()}
    if isinstance(raw, dict):
        for action in DEFAULT_PAD_BINDS:
            val = raw.get(action)
            if isinstance(val, (list, tuple)) and val:
                btns = []
                for code in val:
                    if not isinstance(code, str):
                        continue
                    code = code.strip().lower()
                    if (code not in PAD_BUTTON_ORDER or code in PAD_RESERVED_BUTTONS
                            or code in btns):
                        continue
                    btns.append(code)
                if btns:
                    out[action] = btns
    return out


def default_settings():
    return {"volume": 1.0, "shake": True, "fullscreen": True,
            "binds": {k: list(v) for k, v in DEFAULT_BINDS.items()},
            "pad_binds": {k: list(v) for k, v in DEFAULT_PAD_BINDS.items()}}

MENU_ITEMS = [
    ("play", "ИГРАТЬ"),
    ("character", "ПЕРСОНАЖ"),
    ("shop", "МАГАЗИН"),
    ("stats", "СТАТИСТИКА"),
    ("howto", "КАК ИГРАТЬ"),
    ("settings", "НАСТРОЙКИ"),
    ("profiles", "ПРОФИЛИ"),
    ("exit", "ВЫХОД"),
]
MENU_SCREENS = ("title", "character", "shop", "stats", "howto", "settings", "profiles", "confirm_exit", "keybinds")


def load_highscore():
    """Старый файл рекорда (используется только при миграции старого сохранения)."""
    try:
        with open(HIGHSCORE_FILE, "r", encoding="utf-8") as f:
            return int(json.load(f).get("highscore", 0))
    except Exception:
        return 0


def save_highscore(value):
    """Оставлено для совместимости: пишет старый файл рекорда."""
    try:
        with open(HIGHSCORE_FILE, "w", encoding="utf-8") as f:
            json.dump({"highscore": int(value)}, f)
    except OSError:
        pass


def new_profile(name="Игрок"):
    return {
        "name": name,
        "coins": 0,
        "shop": {},
        "skin": "default",
        "view": "2d",
        "weapons": {W_START: 1},          # купленное оружие: {ключ: 1}
        "weapon_slots": [W_START, None],  # два слота: ключ оружия или None
        "highscore": 0,
        "stats": dict(DEFAULT_STATS),
    }


def _clean_stats(raw):
    st = dict(DEFAULT_STATS)
    if isinstance(raw, dict):
        for k in DEFAULT_STATS:
            try:
                st[k] = max(0, int(raw.get(k, 0)))
            except (TypeError, ValueError):
                pass
    return st


def _clean_settings(raw):
    s = {"volume": 1.0, "shake": True, "fullscreen": True}
    if isinstance(raw, dict):
        try:
            s["volume"] = clamp(float(raw.get("volume", 1.0)), 0.0, 1.0)
        except (TypeError, ValueError):
            pass
        s["shake"] = bool(raw.get("shake", True))
        s["fullscreen"] = bool(raw.get("fullscreen", True))
    s["binds"] = clean_binds(raw.get("binds") if isinstance(raw, dict) else None)
    s["pad_binds"] = clean_pad_binds(raw.get("pad_binds") if isinstance(raw, dict) else None)
    return s


def _clean_profile(raw, fallback_name="Игрок"):
    """Приводит профиль к корректному виду (защита от битого файла)."""
    p = new_profile(str(raw.get("name") or fallback_name)[:NAME_MAX])
    try:
        p["coins"] = max(0, int(raw.get("coins", 0)))
    except (TypeError, ValueError):
        pass
    shop = raw.get("shop", {})
    if isinstance(shop, dict) and "long_triple" in shop and "long_double" not in shop:
        # миграция старого ключа: «Тройной огонь» → «Двойная атака»
        shop = dict(shop)
        shop["long_double"] = shop["long_triple"]
    if isinstance(shop, dict) and "magazine" in shop and "fast_reload" not in shop:
        # миграция: раньше «Боезапас» давал и патроны, и перезарядку — переносим уровень в оба товара
        shop = dict(shop)
        shop["fast_reload"] = shop["magazine"]
    known = {it["key"]: it for it in SHOP}
    if isinstance(shop, dict):
        for k, v in shop.items():
            if k in known:
                try:
                    p["shop"][k] = max(0, min(known[k]["max"], int(v)))
                except (TypeError, ValueError):
                    pass
    if raw.get("skin") in SKINS:
        p["skin"] = raw["skin"]
    if raw.get("view") in ("2d", "25d"):
        p["view"] = raw["view"]
    # оружие: купленное (всегда доступен стартовый бластер) и два слота
    wraw = raw.get("weapons")
    if isinstance(wraw, dict):
        for wk, wv in wraw.items():
            if wk in WEAPONS and wv:
                p["weapons"][wk] = 1
    sw = raw.get("weapon_slots")
    if isinstance(sw, (list, tuple)):
        slots = []
        for i in range(WEAPON_SLOTS):
            key = sw[i] if i < len(sw) else None
            if key in p["weapons"] and key not in slots:
                slots.append(key)
            else:
                slots.append(None)
        while len(slots) < WEAPON_SLOTS:
            slots.append(None)
        p["weapon_slots"] = slots[:WEAPON_SLOTS]
    if not any(p["weapon_slots"]):
        p["weapon_slots"][0] = W_START
    if W_START not in p["weapons"]:
        p["weapons"][W_START] = 1
    try:
        p["highscore"] = max(0, int(raw.get("highscore", 0)))
    except (TypeError, ValueError):
        pass
    p["stats"] = _clean_stats(raw.get("stats"))
    return p


def load_save():
    """Хранилище: профили, активный профиль, настройки. Читает и старый формат."""
    raw = None
    try:
        with open(PROFILE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = None

    if isinstance(raw, dict) and isinstance(raw.get("profiles"), list) and raw["profiles"]:
        profiles = [_clean_profile(x) for x in raw["profiles"] if isinstance(x, dict)]
        if profiles:
            try:
                active = int(raw.get("active", 0))
            except (TypeError, ValueError):
                active = 0
            return {
                "active": int(clamp(active, 0, len(profiles) - 1)),
                "profiles": profiles,
                "settings": _clean_settings(raw.get("settings")),
            }

    data = {"active": 0, "profiles": [new_profile("Игрок")], "settings": default_settings()}
    # миграция старого формата: {"coins", "shop", "skin"} + отдельный файл рекорда
    if isinstance(raw, dict) and any(k in raw for k in ("coins", "shop", "skin")):
        p0 = _clean_profile(raw)
        p0["highscore"] = load_highscore()
        data["profiles"] = [p0]
    return data


def save_save(data):
    try:
        with open(PROFILE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def load_profile():
    """Активный профиль из хранилища."""
    data = load_save()
    return data["profiles"][data["active"]]


def save_profile(profile):
    """Сохраняет активный профиль (остальные профили и настройки не трогает)."""
    data = load_save()
    idx = data["active"]
    if 0 <= idx < len(data["profiles"]):
        data["profiles"][idx] = profile
        save_save(data)


# ---------------------------------------------------------------------------
# Звук: короткие синтезированные эффекты (внешние файлы не нужны)
# ---------------------------------------------------------------------------
class Sfx:
    def __init__(self):
        self.enabled = False
        self.muted = False
        self.volume = 1.0
        self.sounds = {}
        try:
            if not pg.mixer.get_init():
                pg.mixer.init(44100, -16, 2, 512)
            pg.mixer.set_num_channels(24)
            self.enabled = True
        except pg.error:
            self.enabled = False
        if self.enabled:
            self._build()

    @staticmethod
    def _tone(dur, f0, f1, wave="sine", vol=0.25, noise=0.0, attack=0.004, curve=1.0):
        sr = 44100
        n = max(1, int(sr * dur))
        buf = array.array("h")
        phase = 0.0
        atk = max(1, int(attack * sr))
        for i in range(n):
            t = i / n
            f = f0 + (f1 - f0) * t
            phase += 2.0 * math.pi * f / sr
            if wave == "square":
                s = 1.0 if math.sin(phase) >= 0 else -1.0
            elif wave == "saw":
                s = 2.0 * ((phase / (2.0 * math.pi)) % 1.0) - 1.0
            else:
                s = math.sin(phase)
            if noise > 0.0:
                s = s * (1.0 - noise) + random.uniform(-1.0, 1.0) * noise
            env = (i / atk) if i < atk else 1.0
            env *= (1.0 - t) ** curve
            v = int(clamp(s * env * vol, -1.0, 1.0) * 32767)
            buf.append(v)
            buf.append(v)
        return pg.mixer.Sound(buffer=buf.tobytes())

    @staticmethod
    def _arpeggio(freqs, note=0.085, wave="sine", vol=0.18):
        """Короткая последовательность нот (для звука повышения уровня)."""
        sr = 44100
        buf = array.array("h")
        atk = max(1, int(0.004 * sr))
        for f in freqs:
            n = max(1, int(sr * note))
            phase = 0.0
            for i in range(n):
                t = i / n
                phase += 2.0 * math.pi * f / sr
                if wave == "square":
                    s = 1.0 if math.sin(phase) >= 0 else -1.0
                elif wave == "saw":
                    s = 2.0 * ((phase / (2.0 * math.pi)) % 1.0) - 1.0
                else:
                    s = math.sin(phase)
                env = (i / atk) if i < atk else 1.0
                env *= (1.0 - t) ** 1.2
                v = int(clamp(s * env * vol, -1.0, 1.0) * 32767)
                buf.append(v)
                buf.append(v)
        return pg.mixer.Sound(buffer=buf.tobytes())

    def _build(self):
        self.sounds = {
            "shoot": self._tone(0.07, 950, 520, "square", 0.09, curve=1.5),
            "shoot_light": self._tone(0.05, 1250, 800, "square", 0.07, curve=1.5),
            "shoot_heavy": self._tone(0.11, 520, 220, "saw", 0.12, noise=0.25, curve=1.6),
            "shoot_rocket": self._tone(0.16, 420, 140, "saw", 0.12, noise=0.5, curve=1.2),
            "shoot_rail": self._tone(0.10, 1600, 380, "square", 0.10, noise=0.1, curve=1.8),
            "reload": self._tone(0.16, 300, 640, "square", 0.07, noise=0.15, curve=1.4),
            "reload_ready": self._tone(0.09, 720, 1120, "sine", 0.10, curve=1.3),
            "enemy_shoot": self._tone(0.08, 300, 210, "square", 0.05, curve=1.5),
            "hit": self._tone(0.06, 340, 180, "saw", 0.14, noise=0.45, curve=2.0),
            "boom_small": self._tone(0.18, 220, 60, "sine", 0.20, noise=0.80, curve=2.0),
            "boom": self._tone(0.34, 160, 40, "sine", 0.28, noise=0.85, curve=2.2),
            "hurt": self._tone(0.45, 420, 70, "saw", 0.24, noise=0.25, curve=1.6),
            "power": self._tone(0.22, 520, 1300, "sine", 0.18, curve=1.2),
            "wave": self._tone(0.30, 330, 660, "sine", 0.15, curve=1.0),
            "boss": self._tone(0.60, 110, 190, "saw", 0.18, noise=0.10, curve=1.0),
            "levelup": self._arpeggio([523.25, 659.25, 783.99, 1046.5], note=0.085, vol=0.17),
            "shield_ready": self._tone(0.18, 880, 1320, "sine", 0.14, curve=1.3),
            "coin": self._tone(0.09, 1150, 1750, "sine", 0.13, curve=1.8),
            "stasis": self._tone(0.40, 900, 260, "sine", 0.16, curve=1.3),
            "gameover": self._tone(0.90, 330, 55, "saw", 0.18, noise=0.12, curve=1.3),
            "hover": self._tone(0.045, 640, 900, "sine", 0.10, curve=1.5),
            "select": self._tone(0.09, 700, 1080, "sine", 0.13, curve=1.4),
        }

    def play(self, name, volume=1.0):
        if not self.enabled or self.muted:
            return
        snd = self.sounds.get(name)
        if snd is None:
            return
        vol = clamp(volume * self.volume, 0.0, 1.0)
        if vol <= 0.0:
            return
        ch = pg.mixer.find_channel(True)
        if ch is not None:
            ch.set_volume(vol)
            ch.play(snd)


# ---------------------------------------------------------------------------
# Звёздный фон
# ---------------------------------------------------------------------------
class Starfield:
    def __init__(self):
        self.stars = [self._new_star(anywhere=True) for _ in range(130)]

    @staticmethod
    def _new_star(anywhere=False):
        layer = random.choice((0, 0, 1, 1, 2))
        speed = (18, 46, 96)[layer]
        radius = (1, 1.5, 2.2)[layer]
        bright = (90, 150, 225)[layer]
        x = random.uniform(0, WIDTH)
        y = random.uniform(0, HEIGHT) if anywhere else -5
        return [x, y, speed, radius, bright]

    def update(self, dt):
        for s in self.stars:
            s[1] += s[2] * dt
            if s[1] > HEIGHT + 4:
                s[:] = self._new_star()

    def draw(self, surf):
        for x, y, _, r, b in self.stars:
            c = (b, b, min(255, b + 25))
            pg.draw.circle(surf, c, (int(x), int(y)), max(1, int(round(r))))


# ---------------------------------------------------------------------------
# Частицы и всплывающий текст
# ---------------------------------------------------------------------------
class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "size", "color", "drag")

    def __init__(self, x, y, vx, vy, life, size, color, drag=0.0):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = life
        self.max_life = life
        self.size = size
        self.color = color
        self.drag = drag

    def update(self, dt):
        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.drag:
            k = max(0.0, 1.0 - self.drag * dt)
            self.vx *= k
            self.vy *= k
        self.life -= dt
        return self.life > 0

    def draw(self, surf):
        k = clamp(self.life / self.max_life, 0.0, 1.0)
        size = max(1, int(self.size * (0.35 + 0.65 * k)))
        color = tuple(int(c * (0.25 + 0.75 * k)) for c in self.color)
        pg.draw.circle(surf, color, (int(self.x), int(self.y)), size)


def spawn_explosion(particles, x, y, color, count=18, speed=240, life=0.6, size=3.0):
    for _ in range(count):
        a = random.uniform(0, math.tau)
        sp = random.uniform(0.25, 1.0) * speed
        c = random.choice((color, WHITE, YELLOW, ORANGE))
        particles.append(
            Particle(
                x, y,
                math.cos(a) * sp, math.sin(a) * sp,
                random.uniform(0.45, 1.0) * life,
                random.uniform(size * 0.6, size * 1.4),
                c,
                drag=1.8,
            )
        )


class FloatText:
    __slots__ = ("x", "y", "text", "color", "life", "max_life", "size")

    def __init__(self, x, y, text, color=WHITE, life=0.9, size=18):
        self.x = x
        self.y = y
        self.text = text
        self.color = color
        self.life = life
        self.max_life = life
        self.size = size

    def update(self, dt):
        self.y -= 42.0 * dt
        self.life -= dt
        return self.life > 0

    def draw(self, surf):
        k = clamp(self.life / self.max_life, 0.0, 1.0)
        draw_text(surf, self.text, self.size, self.color, (self.x, self.y), anchor="center",
                  alpha=int(255 * clamp(k * 1.8, 0.0, 1.0)))


# ---------------------------------------------------------------------------
# Монеты — валюта магазина
# ---------------------------------------------------------------------------
class Coin:
    __slots__ = ("x", "y", "vx", "vy", "t", "dead")

    def __init__(self, x, y):
        self.x = x + random.uniform(-6, 6)
        self.y = y + random.uniform(-6, 6)
        self.vx = random.uniform(-55.0, 55.0)
        self.vy = random.uniform(-140.0, -60.0)     # лёгкий подброс при выпадении
        self.t = random.uniform(0.0, 6.28)
        self.dead = False

    def update(self, dt):
        self.t += dt
        self.vy = min(65.0, self.vy + 280.0 * dt)   # подброс затухает, вниз — плавно
        self.vx *= max(0.0, 1.0 - 1.6 * dt)
        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.x < 12:
            self.x = 12
            self.vx = abs(self.vx)
        elif self.x > WIDTH - 12:
            self.x = WIDTH - 12
            self.vx = -abs(self.vx)
        if self.y > HEIGHT + 22 or self.y < -80:
            self.dead = True


def draw_coin(surf, c):
    """Вращающаяся золотая монетка."""
    w = max(2, int(abs(math.cos(c.t * 6.0)) * 8) + 2)
    x, y = int(c.x), int(c.y)
    pg.draw.ellipse(surf, (122, 86, 12), (x - w - 1, y - 11, (w + 1) * 2, 22))
    pg.draw.ellipse(surf, (255, 206, 60), (x - w, y - 9, w * 2, 18))
    if w >= 5:
        pg.draw.ellipse(surf, (255, 240, 170), (x - w // 2, y - 5, max(2, w // 2), 6))


# ---------------------------------------------------------------------------
# Пули
# ---------------------------------------------------------------------------
def draw_bullet_style(surf, x, y, tx, ty, color, r, style=None, sc=1.0):
    """Пуля игрока в стиле своего оружия: хвост (tx, ty) → голова (x, y)."""
    dx, dy = x - tx, y - ty
    dlen = math.hypot(dx, dy) or 1.0
    ang = math.atan2(dy, dx)
    ca, sa = math.cos(ang), math.sin(ang)

    def pt(px, py):
        return (int(round(x + px * ca - py * sa)), int(round(y + px * sa + py * ca)))

    if style == "scatter":
        pg.draw.line(surf, color, (int(tx), int(ty)), (int(x), int(y)), max(1, int(round(2 * sc))))
        pg.draw.circle(surf, (255, 235, 190), (int(x), int(y)), max(1, int(round(2 * sc))))
    elif style == "rapid":
        pg.draw.line(surf, color, (int(tx), int(ty)), (int(x), int(y)), max(1, int(round(2 * sc))))
        pg.draw.circle(surf, (255, 255, 255), (int(x), int(y)), max(1, int(round(1.5 * sc))))
    elif style == "heavy":
        rr = max(2, int(round((r + 1) * sc)))
        pg.draw.line(surf, (255, 150, 70), (int(tx), int(ty)), (int(x), int(y)), max(2, int(round(5 * sc))))
        pg.draw.circle(surf, (255, 140, 60), (int(x), int(y)), rr + 2)
        pg.draw.circle(surf, color, (int(x), int(y)), rr)
        pg.draw.circle(surf, (255, 245, 205), (int(x), int(y)), max(1, rr - 3))
    elif style == "plasma":
        ex, ey = x + (x - tx) * 0.25, y + (y - ty) * 0.25
        head, tail = (int(x), int(y)), (int(ex), int(ey))
        pg.draw.line(surf, (50, 150, 140), tail, head, max(2, int(round(5 * sc))))
        pg.draw.line(surf, color, tail, head, max(2, int(round(3 * sc))))
        pg.draw.circle(surf, (225, 255, 245), (int(x), int(y)), max(1, int(round(2.5 * sc))))
        pg.draw.circle(surf, color, (int(x), int(y)), max(2, int(round((r + 2) * sc))), max(1, int(round(1 * sc))))
    elif style == "rocket":
        pg.draw.line(surf, (255, 160, 60), pt(-r * 0.9, 0), pt(-r * 2.5, 0), max(2, int(round(4 * sc))))
        pg.draw.polygon(surf, (238, 240, 248), [pt(r * 1.6, 0), pt(-r * 0.9, r * 0.75), pt(-r * 0.9, -r * 0.75)])
        pg.draw.polygon(surf, color, [pt(r * 1.6, 0), pt(r * 0.2, r * 0.5), pt(r * 0.2, -r * 0.5)])
        pg.draw.circle(surf, (255, 240, 180), pt(-r * 1.2, 0), max(1, int(round(r * 0.3 * sc))))
    elif style == "chain":
        pts = []
        for i in range(6):
            k = i / 5.0
            amp = r * 0.9 * math.sin(i * math.pi) * (1 if i % 2 == 0 else -1)
            pts.append((tx + (x - tx) * k - sa * amp, ty + (y - ty) * k + ca * amp))
        pg.draw.lines(surf, color, False, pts, max(1, int(round(2 * sc))))
        pg.draw.lines(surf, (235, 248, 255), False, pts, max(1, int(round(1 * sc))))
        pg.draw.circle(surf, WHITE, (int(x), int(y)), max(1, int(round(2 * sc))))
    elif style == "railgun":
        tl = (int(round(x - dx * 2.2)), int(round(y - dy * 2.2)))
        pg.draw.line(surf, (120, 70, 220), tl, (int(x), int(y)), max(3, int(round(8 * sc))))
        pg.draw.line(surf, color, tl, (int(x), int(y)), max(2, int(round(4 * sc))))
        pg.draw.line(surf, WHITE, tl, (int(x), int(y)), max(1, int(round(2 * sc))))
    elif style == "fan":
        d = max(2, int(round(r * 1.3 * sc)))
        pg.draw.polygon(surf, color, [(int(x), int(y) - d), (int(x) + d, int(y)), (int(x), int(y) + d), (int(x) - d, int(y))])
        pg.draw.circle(surf, WHITE, (int(x), int(y)), max(1, int(round(1.5 * sc))))
    elif style == "annihilator":
        rr = max(2, int(round(r * sc)))
        pg.draw.line(surf, (255, 150, 60), (int(round(x - dx * 1.6)), int(round(y - dy * 1.6))), (int(x), int(y)),
                     max(2, int(round(6 * sc))))
        pg.draw.circle(surf, (120, 60, 20), (int(x), int(y)), rr + 2)
        pg.draw.circle(surf, color, (int(x), int(y)), rr)
        pg.draw.circle(surf, (255, 250, 225), (int(x), int(y)), max(1, rr - 3))
    elif style == "blackhole":
        rr = max(2, int(round((r + 1) * sc)))
        pg.draw.line(surf, (120, 70, 220), (int(tx), int(ty)), (int(x), int(y)), max(1, int(round(2 * sc))))
        pg.draw.circle(surf, (150, 90, 255), (int(x), int(y)), rr + 2, max(1, int(round(2 * sc))))
        pg.draw.circle(surf, (12, 6, 26), (int(x), int(y)), rr)
        pg.draw.circle(surf, (220, 180, 255), (int(x), int(y)), max(1, rr // 2))
    else:
        pg.draw.line(surf, (50, 140, 200), (int(tx), int(ty)), (int(x), int(y)), max(2, int(round(6 * sc))))
        pg.draw.line(surf, color, (int(tx), int(ty)), (int(x), int(y)), max(1, int(round(3 * sc))))
        pg.draw.circle(surf, WHITE, (int(x), int(y)), max(1, int(round(2 * sc))))


def draw_muzzle_style(surf, x, y, key, k, sc=1.0):
    """Вспышка выстрела у носа корабля; k — оставшаяся доля жизни (1 → 0)."""
    a = max(0.0, min(1.0, k))
    s = sc * (0.65 + 0.55 * a)
    if key == "scatter":
        for da in (-0.42, -0.14, 0.14, 0.42):
            ex = x + math.sin(da) * 26 * s
            ey = y - math.cos(da) * 26 * s
            pg.draw.line(surf, (255, 200, 110), (int(x), int(y)), (int(ex), int(ey)), max(1, int(round(2 * sc))))
    elif key == "rapid":
        for dx in (-3, 3):
            pg.draw.line(surf, (255, 245, 160), (int(x + dx * sc), int(y)), (int(x + dx * sc), int(y - 18 * s)),
                         max(1, int(round(2 * sc))))
    elif key == "heavy":
        rr = max(2, int(round(14 * s)))
        pg.draw.circle(surf, (255, 170, 70), (int(x), int(y - 6 * s)), rr)
        pg.draw.circle(surf, (255, 235, 170), (int(x), int(y - 6 * s)), max(1, rr // 2))
    elif key == "plasma":
        rr = max(2, int(round(12 * s)))
        pg.draw.circle(surf, (110, 255, 220), (int(x), int(y - 8 * s)), rr, max(1, int(round(2 * sc))))
        pg.draw.circle(surf, (230, 255, 248), (int(x), int(y - 8 * s)), max(1, rr // 3))
    elif key == "rocket":
        pg.draw.circle(surf, (200, 200, 210), (int(x - 8 * s), int(y + 2 * s)), max(2, int(round(9 * s))))
        pg.draw.circle(surf, (255, 170, 70), (int(x), int(y - 4 * s)), max(1, int(round(6 * s))))
    elif key == "chain":
        pts = [(int(x + (4 * sc if i % 2 else -4 * sc)), int(y - i * 6 * s)) for i in range(4)]
        pg.draw.lines(surf, (150, 220, 255), False, pts, max(1, int(round(2 * sc))))
    elif key == "railgun":
        pg.draw.line(surf, (170, 110, 255), (int(x), int(y)), (int(x), int(y - 78 * s)), max(2, int(round(6 * sc))))
        pg.draw.line(surf, (250, 240, 255), (int(x), int(y)), (int(x), int(y - 78 * s)), max(1, int(round(2 * sc))))
    elif key == "fan":
        for i in range(5):
            da = -0.7 + 0.35 * i
            ex = x + math.sin(da) * 24 * s
            ey = y - math.cos(da) * 24 * s
            pg.draw.line(surf, (255, 110, 190), (int(x), int(y)), (int(ex), int(ey)), max(1, int(round(2 * sc))))
    elif key == "annihilator":
        for dx in (-9, 0, 9):
            pg.draw.line(surf, (255, 190, 70), (int(x + dx * sc), int(y)), (int(x + dx * sc), int(y - 24 * s)),
                         max(2, int(round(3 * sc))))
    elif key == "blackhole":
        rr = max(2, int(round(16 * s)))
        pg.draw.circle(surf, (170, 100, 255), (int(x), int(y - 6 * s)), rr, max(1, int(round(2 * sc))))
        pg.draw.circle(surf, (30, 10, 60), (int(x), int(y - 6 * s)), max(1, int(round(6 * s))))
    else:  # blaster
        pg.draw.line(surf, (90, 220, 255), (int(x), int(y)), (int(x), int(y - 22 * s)), max(2, int(round(3 * sc))))
        pg.draw.circle(surf, (220, 250, 255), (int(x), int(y - 6 * s)), max(1, int(round(4 * s))))


class Bullet:
    __slots__ = ("x", "y", "vx", "vy", "r", "dmg", "friendly", "color", "dead",
                 "pierce", "explode", "homing", "chain", "blackhole", "hits", "style")

    def __init__(self, x, y, vx, vy, r=4, dmg=1, friendly=True, color=CYAN,
                 pierce=0, explode=0.0, homing=0.0, chain=0, blackhole=0, style=None):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.r = r
        self.dmg = dmg
        self.friendly = friendly
        self.color = color
        self.dead = False
        self.pierce = pierce          # сколько ещё врагов пробьёт насквозь
        self.explode = explode        # урон взрыва по площади (0 — нет)
        self.homing = homing          # самонаведение
        self.chain = chain            # число цепных перескоков
        self.blackhole = blackhole    # создаёт воронку при попадании
        self.hits = []                # враги, уже поражённые этой пулей
        self.style = style            # ключ оружия для стиля отрисовки

    def update(self, dt, targets=None):
        if self.friendly and self.homing > 0 and targets:
            best, best_d = None, 1e18
            for e in targets:
                if e.dead or e in self.hits or _worm_head_armored(e):
                    continue
                d = (e.x - self.x) ** 2 + (e.y - self.y) ** 2
                if d < best_d:
                    best, best_d = e, d
            if best is not None:
                spd = math.hypot(self.vx, self.vy)
                want = math.atan2(best.y - self.y, best.x - self.x)
                cur = math.atan2(self.vy, self.vx)
                diff = (want - cur + math.pi) % (2 * math.pi) - math.pi
                turn = min(abs(diff), 4.5 * self.homing * dt)
                if diff < 0:
                    turn = -turn
                cur += turn
                self.vx = math.cos(cur) * spd
                self.vy = math.sin(cur) * spd
        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.y < -30 or self.y > HEIGHT + 30 or self.x < -30 or self.x > WIDTH + 30:
            self.dead = True

    def draw(self, surf):
        x, y = self.x, self.y
        if self.friendly:
            tx, ty = x - self.vx * 0.030, y - self.vy * 0.030
            draw_bullet_style(surf, x, y, tx, ty, self.color, self.r, self.style)
        else:
            pg.draw.circle(surf, self.color, (int(x), int(y)), int(self.r))
            pg.draw.circle(surf, WHITE, (int(x), int(y)), max(1, int(self.r) - 2))


# ---------------------------------------------------------------------------
# Корабль игрока
# ---------------------------------------------------------------------------
class _NoKeys:
    """Пустой ввод: на время паралича управление не передаётся в корабль."""

    def __getitem__(self, k):
        return False


_NO_KEYS = _NoKeys()


class _MergedKeys:
    """Клавиатура + виртуальные клавиши геймпада (для bind_down/Player.update)."""

    __slots__ = ("raw", "extra")

    def __init__(self, raw, extra):
        self.raw = raw
        self.extra = extra

    def __getitem__(self, k):
        return bool(self.raw[k] or k in self.extra)


class GamepadInput:
    """Геймпад: чтение через SDL GameController (если доступен) или joystick API.

    Маппинг (Xbox-раскладка): левый стик / крестовина — направление,
    A — огонь / подтвердить, B — аварийный залп / назад, X — стазис,
    Y, LB, RB — смена оружия (в магазине LB/RB — прокрутка списка),
    Start / Back — пауза (в паузе A/Start/B — продолжить, Y — в меню).
    Опрос идёт каждый кадр — поддерживается горячее подключение.
    """

    DEADZONE = 0.35

    def __init__(self, auto_init=True):
        self.held = set()      # удерживаемые логические действия
        self.pressed = set()   # нажатые в этом кадре (фронт)
        self.device = None
        self.backend = None    # "controller" | "joystick" | None
        self.name = ""
        self.connected = False
        self._prev = set()
        self._ctrl_mod = None
        if auto_init:
            self._init_backends()

    def _init_backends(self):
        try:
            import pygame._sdl2.controller as ctrl_mod
            ctrl_mod.init()
            self._ctrl_mod = ctrl_mod
        except Exception:
            self._ctrl_mod = None
        try:
            pg.joystick.init()
        except Exception:
            pass

    def _close_device(self):
        if self.device is not None:
            try:
                self.device.quit()
            except Exception:
                pass
        self.device = None
        self.backend = None
        self.connected = False
        self.name = ""

    def _open_device(self):
        """Открывает первый доступный геймпад; None, если устройств нет."""
        if self.device is not None:
            try:
                if self.backend == "controller":
                    if self.device.attached():
                        return True
                else:
                    attached = getattr(self.device, "get_attached", None)
                    if self.device.get_init() and (attached is None or attached()):
                        return True
            except Exception:
                pass
            self._close_device()

        if self._ctrl_mod is not None:
            try:
                ctrl = self._ctrl_mod
                try:
                    joy_count = pg.joystick.get_count()
                except Exception:
                    joy_count = 0
                for i in range(joy_count):
                    if not ctrl.is_controller(i):
                        continue
                    device = ctrl.Controller(i)
                    device.init()
                    self.device = device
                    self.backend = "controller"
                    self.connected = True
                    try:
                        self.name = ctrl.name_forindex(i) or "Геймпад"
                    except Exception:
                        self.name = "Геймпад"
                    return True
            except Exception:
                self._close_device()

        try:
            if pg.joystick.get_count() > 0:
                js = pg.joystick.Joystick(0)
                js.init()
                if js.get_init():
                    self.device = js
                    self.backend = "joystick"
                    self.connected = True
                    self.name = js.get_name() or "Геймпад"
                    return True
        except Exception:
            self._close_device()
        return False

    def _read_controller(self):
        dev = self.device
        buttons = set()
        pairs = (
            ("CONTROLLER_BUTTON_A", "a"),
            ("CONTROLLER_BUTTON_B", "b"),
            ("CONTROLLER_BUTTON_X", "x"),
            ("CONTROLLER_BUTTON_Y", "y"),
            ("CONTROLLER_BUTTON_LEFTSHOULDER", "lb"),
            ("CONTROLLER_BUTTON_RIGHTSHOULDER", "rb"),
            ("CONTROLLER_BUTTON_START", "start"),
            ("CONTROLLER_BUTTON_BACK", "back"),
            ("CONTROLLER_BUTTON_DPAD_UP", "up"),
            ("CONTROLLER_BUTTON_DPAD_DOWN", "down"),
            ("CONTROLLER_BUTTON_DPAD_LEFT", "left"),
            ("CONTROLLER_BUTTON_DPAD_RIGHT", "right"),
        )
        for const, act in pairs:
            code = getattr(pg, const, None)
            if code is not None and dev.get_button(code):
                buttons.add(act)
        ax = ay = 0.0
        cx = getattr(pg, "CONTROLLER_AXIS_LEFTX", None)
        cy = getattr(pg, "CONTROLLER_AXIS_LEFTY", None)
        if cx is not None:
            ax = float(dev.get_axis(cx))
        if cy is not None:
            ay = float(dev.get_axis(cy))
        # SDL отдаёт оси в диапазоне -32768..32767 — приводим к -1..1
        if abs(ax) > 1.5:
            ax /= 32768.0
        if abs(ay) > 1.5:
            ay /= 32768.0
        return buttons, (0, 0), (ax, ay)

    def _read_joystick(self):
        js = self.device
        n = js.get_numbuttons()
        down = {i for i in range(n) if js.get_button(i)}
        buttons = set()
        # Windows/Xbox-раскладка: A, B, X, Y, LB, RB, Back, Start;
        # кнопки D-pad 11–14 — у раскладок SDL GameController
        for i, act in ((0, "a"), (1, "b"), (2, "x"), (3, "y"),
                       (4, "lb"), (5, "rb"), (6, "back"), (7, "start"),
                       (11, "up"), (12, "down"), (13, "left"), (14, "right")):
            if i in down:
                buttons.add(act)
        hat = js.get_hat(0) if js.get_numhats() > 0 else (0, 0)
        na = js.get_numaxes()
        ax = js.get_axis(0) if na > 0 else 0.0
        ay = js.get_axis(1) if na > 1 else 0.0
        return buttons, hat, (float(ax), float(ay))

    def _read_device(self):
        if not self._open_device():
            return None
        try:
            if self.backend == "controller":
                return self._read_controller()
            return self._read_joystick()
        except Exception:
            self._close_device()
            return None

    def _actions_from(self, buttons, hat, axes):
        acts = set(buttons)
        hx, hy = hat
        if hy > 0:
            acts.add("up")
        elif hy < 0:
            acts.add("down")
        if hx > 0:
            acts.add("right")
        elif hx < 0:
            acts.add("left")
        ax, ay = axes
        if ax <= -self.DEADZONE:
            acts.add("left")
        elif ax >= self.DEADZONE:
            acts.add("right")
        if ay <= -self.DEADZONE:
            acts.add("up")
        elif ay >= self.DEADZONE:
            acts.add("down")
        return acts

    def _update(self, acts):
        self._prev = self.held
        self.held = set(acts)
        self.pressed = self.held - self._prev

    def poll(self):
        """Опрашивает устройство; обновляет held/pressed (фронт нажатий)."""
        snap = self._read_device()
        if snap is None:
            self._update(set())
        else:
            self._update(self._actions_from(*snap))
        return self.pressed

    def feed(self, buttons=(), hat=(0, 0), axes=(0.0, 0.0)):
        """Подать состояние напрямую (тесты/эмуляция): buttons — имена действий."""
        self._update(self._actions_from(set(buttons), hat, axes))
        return self.pressed


class Player:
    BASE_SPEED = 330.0

    def __init__(self):
        self.x = WIDTH / 2
        self.y = HEIGHT - 90
        self.radius = 10          # хитбокс меньше корабля — так честнее
        self.hp = PLAYER_MAX_HP
        self.max_hp = PLAYER_MAX_HP
        self.invuln = 0.0
        self.portal_invuln = 0.0  # краткая защита после переноса порталом (без мигания)
        self.shield = 0.0         # текущий запас щита (ед.), поглощает урон до здоровья
        self.shield_max = SHIELD_MAX_HP
        self.shield_timer = 0.0   # отсчёт восстановления щита-генератора
        self.rapid = 0.0
        self.double_t = 0.0
        self.cool = 0.0
        self.alive = True
        self.phoenix_used = False
        # прогресс за забег
        self.level = 1
        self.xp = 0
        self.upg = {key: 0 for key in UPGRADES}
        # бонусы магазина (заполняются в new_game)
        self.bonus = {}
        self.skin = "default"
        self.has_bomb = False
        self.has_stasis = False
        self.bomb_cd = 0.0
        self.stasis_cd = 0.0
        self.stasis_t = 0.0
        # оружие: два слота (ключ оружия или None) и активный слот
        self.weapon_slots = [W_START, None]
        self.weapon_idx = 0
        # боекомплект по слотам: патроны в магазине и оставшееся время перезарядки
        self.weapon_ammo = [None] * WEAPON_SLOTS
        self.weapon_reload = [0.0] * WEAPON_SLOTS
        self.reload_finished = None
        self.recoil = 0.0

    # --- активное оружие ---
    def weapon_key(self):
        """Ключ активного оружия (всегда валидный)."""
        slots = self.weapon_slots or [W_START]
        key = slots[self.weapon_idx % len(slots)] if self.weapon_idx < len(slots) else slots[0]
        if not key or key not in WEAPONS:
            key = W_START
        return key

    def weapon_spec(self):
        """Спека активного оружия (spec из WEAPONS)."""
        return WEAPONS[self.weapon_key()]

    def active_slot(self):
        return self.weapon_idx if 0 <= self.weapon_idx < len(self.weapon_slots) else 0

    def reset_weapon_ammo(self):
        """Полный боекомплект для всех слотов (начало забега / смена профиля)."""
        n = max(WEAPON_SLOTS, len(self.weapon_slots))
        self.weapon_ammo = [None] * n
        self.weapon_reload = [0.0] * n
        self.reload_finished = None
        for i, wk in enumerate(self.weapon_slots):
            if wk in WEAPONS:
                self.weapon_ammo[i] = self.weapon_mag_size(wk)

    def weapon_mag_size(self, key=None):
        """Размер магазина оружия с учётом товара «Боезапас»."""
        if key is None:
            key = self.weapon_key()
        spec = WEAPONS.get(key, WEAPONS[W_START])
        base = int(spec.get("mag", 18))
        lvl = max(0, min(MAG_MAX_LEVEL, int(self.bonus.get("magazine", 0))))
        return max(1, int(round(base * (1.0 + MAG_AMMO_PER_LEVEL * lvl))))

    def weapon_reload_time(self, key=None):
        """Время перезарядки оружия с учётом товара «Быстрая перезарядка»."""
        if key is None:
            key = self.weapon_key()
        spec = WEAPONS.get(key, WEAPONS[W_START])
        base = float(spec.get("reload", 1.5))
        lvl = max(0, min(RELOAD_MAX_LEVEL, int(self.bonus.get("fast_reload", 0))))
        return max(0.15, base * max(0.25, 1.0 - RELOAD_PER_LEVEL * lvl))

    def slot_ammo(self, i=None):
        """Патроны в магазине слота i (None — ленивая инициализация полного магазина)."""
        if i is None:
            i = self.active_slot()
        wk = self.weapon_slots[i] if 0 <= i < len(self.weapon_slots) else None
        if not wk or wk not in WEAPONS:
            return 0
        while len(self.weapon_ammo) <= i:
            self.weapon_ammo.append(None)
        if self.weapon_ammo[i] is None:
            self.weapon_ammo[i] = self.weapon_mag_size(wk)
        return int(self.weapon_ammo[i])

    def set_slot_ammo(self, i, value):
        while len(self.weapon_ammo) <= i:
            self.weapon_ammo.append(None)
        self.weapon_ammo[i] = max(0, int(value))

    def can_fire(self):
        i = self.active_slot()
        if i >= len(self.weapon_slots) or not self.weapon_slots[i]:
            return False
        while len(self.weapon_reload) <= i:
            self.weapon_reload.append(0.0)
        if self.weapon_reload[i] > 0:
            return False
        return self.slot_ammo(i) > 0

    def start_reload(self, i=None):
        """Запустить перезарядку слота, если магазин не полон и она ещё не идёт."""
        if i is None:
            i = self.active_slot()
        if not (0 <= i < len(self.weapon_slots)) or not self.weapon_slots[i]:
            return False
        while len(self.weapon_reload) <= i:
            self.weapon_reload.append(0.0)
        if self.weapon_reload[i] > 0:
            return False
        wk = self.weapon_slots[i]
        if wk not in WEAPONS or self.slot_ammo(i) >= self.weapon_mag_size(wk):
            return False
        self.weapon_reload[i] = self.weapon_reload_time(wk)
        return True

    # --- производные характеристики (пассивки + магазин) ---
    @property
    def damage(self):
        cal = self.upg["caliber"] * (1 + min(2, int(self.bonus.get("up_caliber", 0))))
        d = 1 + cal + self.bonus.get("damage", 0)
        if self.upg["overcharge"] > 0:
            d *= overcharge_mult(self)
        return d

    @property
    def pickup_mult(self):
        return 1.0 + 0.5 * self.upg["magnet"]

    @property
    def drop_mult(self):
        """«Фарт»: множитель шанса выпадения бонусов из врагов."""
        return 1.0 + LUCK_DROP_PER_STACK * self.upg["luck_drop"]

    @property
    def luck_mult(self):
        """«Талисман»: множитель веса редких/эпических/легендарных улучшений."""
        return 1.0 + LUCK_RARITY_PER_STACK * self.upg["luck_rarity"]

    @property
    def fire_mult(self):
        step = 0.92 - 0.04 * min(2, int(self.bonus.get("up_firerate", 0)))
        return (step ** self.upg["firerate"]) * (0.95 ** self.bonus.get("attack", 0))

    @property
    def speed(self):
        return self.BASE_SPEED * (1.1 ** self.upg["speed"]) * (1.0 + 0.05 * self.bonus.get("speed", 0))

    @property
    def power_dur_mult(self):
        return 1.0 + 0.25 * self.upg["handson"]

    @property
    def rapid_time(self):
        return RAPID_TIME * self.power_dur_mult * (1.0 + 0.20 * self.bonus.get("long_rapid", 0))

    @property
    def double_time(self):
        return DOUBLE_TIME * self.power_dur_mult * (1.0 + 0.20 * self.bonus.get("long_double", 0))

    @property
    def shield_regen(self):
        lvl = min(2, int(self.bonus.get("up_shield", 0)))
        if lvl >= 2:
            return 3.0 if self.upg["shieldgen"] >= 2 else 5.0
        if lvl == 1:
            return 5.0 if self.upg["shieldgen"] >= 2 else 8.0
        return 12.0 if self.upg["shieldgen"] >= 2 else 20.0

    def apply_upgrade(self, key):
        """Применяет улучшение: стак + мгновенные эффекты (остальное — свойства)."""
        self.upg[key] += 1
        if key == "armor":
            self.max_hp += HP_PER_ARMOR
            self.hp = min(self.hp + HP_PER_ARMOR, self.max_hp)
        elif key == "shieldgen":
            self.shield = self.shield_max
            if self.upg["shieldgen"] >= 2 and self.shield_timer > 0:
                self.shield_timer = min(self.shield_timer, self.shield_regen)

    def update(self, dt, keys, binds=None):
        binds = binds or DEFAULT_BINDS

        def down(action):
            return any(keys[k] for k in binds.get(action, DEFAULT_BINDS[action]))

        dx = dy = 0.0
        if down("left"):
            dx -= 1.0
        if down("right"):
            dx += 1.0
        if down("up"):
            dy -= 1.0
        if down("down"):
            dy += 1.0
        if dx and dy:
            dx *= 0.7071
            dy *= 0.7071
        self.x = clamp(self.x + dx * self.speed * dt, 26, WIDTH - 26)
        self.y = clamp(self.y + dy * self.speed * dt, HEIGHT * 0.42, HEIGHT - 40)
        self.cool = max(0.0, self.cool - dt)
        self.invuln = max(0.0, self.invuln - dt)
        self.portal_invuln = max(0.0, self.portal_invuln - dt)
        self.rapid = max(0.0, self.rapid - dt)
        self.double_t = max(0.0, self.double_t - dt)
        self.recoil = max(0.0, self.recoil - 90.0 * dt)
        # перезарядка каждого слота оружия идёт независимо
        for i in range(min(len(self.weapon_slots), len(self.weapon_reload))):
            if self.weapon_reload[i] > 0:
                self.weapon_reload[i] = max(0.0, self.weapon_reload[i] - dt)
                if self.weapon_reload[i] <= 0.0:
                    wk = self.weapon_slots[i]
                    if wk in WEAPONS:
                        self.set_slot_ammo(i, self.weapon_mag_size(wk))
                    self.reload_finished = i


def draw_player_ship(surf, x, y, t, shield=False, pal=None):
    if pal is None:
        pal = SKINS["default"]
    x = int(round(x))
    y = int(round(y))
    # пламя двигателя
    fl = 9 + 5 * math.sin(t * 31.0) + random.uniform(-1.5, 1.5)
    pg.draw.polygon(surf, (255, 130, 60), [(x - 6, y + 17), (x + 6, y + 17), (x, y + 22 + int(fl))])
    pg.draw.polygon(surf, (255, 230, 120), [(x - 3, y + 17), (x + 3, y + 17), (x, y + 20 + int(fl * 0.5))])
    # крылья
    pg.draw.polygon(surf, pal["wing"], [(x - 6, y + 1), (x - 23, y + 14), (x - 20, y + 23), (x - 7, y + 15)])
    pg.draw.polygon(surf, pal["wing"], [(x + 6, y + 1), (x + 23, y + 14), (x + 20, y + 23), (x + 7, y + 15)])
    pg.draw.polygon(surf, pal["wing_hi"], [(x - 8, y + 6), (x - 20, y + 15), (x - 18, y + 19), (x - 8, y + 12)])
    # корпус
    body = [(x, y - 26), (x + 6, y - 9), (x + 9, y + 8), (x + 5, y + 18), (x - 5, y + 18), (x - 9, y + 8), (x - 6, y - 9)]
    pg.draw.polygon(surf, pal["hull"], body)
    pg.draw.polygon(surf, pal["shade"], [(x, y - 26), (x + 6, y - 9), (x + 9, y + 8), (x + 5, y + 18), (x, y + 18)])
    # кабина
    pg.draw.ellipse(surf, pal["cockpit"], (x - 4, y - 13, 8, 15))
    pg.draw.ellipse(surf, pal["cockpit_hi"], (x - 2, y - 10, 4, 6))
    if shield:
        r = 31 + int(2.5 * math.sin(t * 6.0))
        pg.draw.circle(surf, (90, 240, 150), (x, y), r, 2)
        pg.draw.circle(surf, (40, 120, 80), (x, y), r + 3, 1)


def draw_mini_ship(surf, x, y):
    pts = [
        (x, y - 9), (x + 3, y - 2), (x + 8, y + 4), (x + 7, y + 8), (x + 3, y + 6),
        (x, y + 8), (x - 3, y + 6), (x - 7, y + 8), (x - 8, y + 4), (x - 3, y - 2),
    ]
    pg.draw.polygon(surf, (205, 225, 245), pts)
    pg.draw.circle(surf, CYAN, (x, y - 1), 2)


# ---------------------------------------------------------------------------
# Враги
# ---------------------------------------------------------------------------
class Enemy:
    def __init__(self, kind, x, spec, hp):
        self.kind = kind
        self.spec = spec
        self.hp = hp
        self.max_hp = hp
        self.r = spec["r"]
        self.base_x = clamp(x, self.r + 8, WIDTH - self.r - 8)
        self.x = self.base_x
        self.y = -self.r - 20.0
        self.t = 0.0
        self.phase = random.uniform(0.0, math.tau)
        self.sway = spec["sway"]
        self.freq = spec["freq"]
        self.speed = spec["speed"]
        self.fire = spec["fire"]
        self.shoot_timer = random.uniform(0.8, 1.7) if kind != "boss" else 1.8
        self.hit_flash = 0.0
        self.pattern = 0
        self.dead = False
        self.boss_n = 0      # номер босса (1, 2, 3...) — только для боссов
        self.dmg = spec.get("ram_dmg", 12)          # урон при столкновении корпусом
        self.bullet_dmg = spec.get("bullet_dmg", 10)  # урон пуль по игроку
        # расширенный набор врагов и боссов
        self.boss_type = "standard" if kind == "boss" else ""
        # «Ныряльщик»
        self.dive_state = "approach"   # approach → hover → dive
        self.dive_wait = 1.0
        self.dive_vx = 0.0
        self.dive_vy = 0.0
        # «Минёр» и мина
        self.mine_cd = 1.4
        self.fuse = MINE_FUSE
        # «Спираль» / «Ремонтник»
        self.spiral_ang = random.uniform(0.0, math.tau)
        self.heal_cd = 1.8
        self.beam_target = None
        self.shield_hp = 0.0
        # придатки боссов (шлюзы, орудия, сегменты)
        self.owner = None
        self.off_x = 0.0
        self.off_y = 0.0
        self.seg_idx = 0
        # боссы
        self.beam_state = "idle"       # «Лучевой страж»: idle → charge → fire
        self.beam_t = 0.0
        self.beam_ang = math.pi / 2.0  # направление луча (вниз)
        self.beam_dir = 1
        self.beam_cd = 2.4
        self.bays = []                 # «Материнский корабль»
        self.spawn_cd = 2.0
        self.grav_cd = 2.6             # «Гравитон»
        self.grav_t = 0.0
        self.grav_x = 0.0
        self.grav_y = 0.0
        self.turrets = []              # «Цербер»
        self.enraged = False
        self.segments = []             # «Червь»
        self.trail = []
        self.seg_spacing = WORM_SEG_SPACING
        # ульты, появление босса и луч стазиса
        self.ult_used = False
        self.intro_t = 0.0
        self.sbeam_state = "idle"      # луч стазиса (ульта «Лучевого стража»)
        self.sbeam_t = 0.0
        self.sbeam_ang = math.pi / 2.0
        self.sbeam_dir = 1
        self.big_t = 0.0               # большая воронка «Гравитона» (ульта)
        self.big_x = 0.0
        self.big_y = 0.0
        self.seg_hp = 30               # HP основных сегментов «Червя»

    def hit_test(self, px, py, pad=0.0):
        """Точка (px, py) попадает в модель врага (с запасом pad)."""
        if self.kind == "shield":
            rr = self.r + pad
            if (px - self.x) ** 2 + (py - self.y) ** 2 > rr * rr:
                return False
            dx, dy = px - self.x, py - self.y
            # щит-дуга спереди (со стороны игрока, снизу) гасит пули
            if dy > 0.0 and abs(math.atan2(dx, dy)) <= SHIELD_HALF_ANGLE:
                return False
            return True
        if self.kind == "mine":
            rr = self.r + pad
            return (px - self.x) ** 2 + (py - self.y) ** 2 <= rr * rr
        if self.kind == "boss":
            bt = self.boss_type or "standard"
            if bt == "graviton":
                # «Гравитон»: тёмная сфера + кольцо-аккреция (см. draw_enemy)
                dx, dy = px - self.x, py - self.y
                if dx * dx + dy * dy <= (42.0 + pad) ** 2:
                    return True
                return abs(dx) <= 86.0 + pad and abs(dy) <= 20.0 + pad
            hw, up, down = BOSS_HIT_BOX.get(bt, BOSS_HIT_BOX["standard"])
            return abs(px - self.x) <= hw + pad and (self.y - up - pad) <= py <= (self.y + down + pad)
        rr = self.r + pad
        return (px - self.x) ** 2 + (py - self.y) ** 2 <= rr * rr

    def update(self, dt, game):
        if self.kind == "diver":
            self._update_diver(dt, game)
        elif self.kind == "miner":
            self._update_miner(dt, game)
        elif self.kind == "mine":
            self._update_mine(dt, game)
        elif self.kind == "repairer":
            self._update_repairer(dt, game)
        elif self.kind == "bay":
            self._update_attached(dt, game)
        elif self.kind in ("turret", "turret_ult"):
            self._update_turret(dt, game)
        elif self.kind == "worm_seg":
            self._update_worm_seg(dt, game)
        elif self.kind == "boss":
            bt = self.boss_type
            if bt == "beam":
                self._update_beam_boss(dt, game)
            elif bt == "mothership":
                self._update_mothership_boss(dt, game)
            elif bt == "graviton":
                self._update_graviton_boss(dt, game)
            elif bt == "cerberus":
                self._update_cerberus_boss(dt, game)
            elif bt == "worm":
                self._update_worm_boss(dt, game)
            else:
                self._update_standard(dt, game)
        else:
            self._update_standard(dt, game)

    def _update_standard(self, dt, game):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)

        if self.kind == "boss":
            if self.y < 120.0:
                self.y = min(120.0, self.y + self.speed * 2.0 * dt)
        else:
            self.y += self.speed * dt
            if self.y > HEIGHT + self.r + 30:
                self.dead = True
                return

        self.x = clamp(
            self.base_x + self.sway * math.sin(self.freq * self.t + self.phase),
            self.r, WIDTH - self.r,
        )

        if game.player.alive:
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0 and 10.0 < self.y < HEIGHT * 0.8:
                self.shoot(game)
                if self.kind == "boss":
                    rate = 1.0 + 0.10 * (max(1, self.boss_n) - 1)
                    self.shoot_timer = self.fire[0] / (game.fire_mult * rate)
                else:
                    self.shoot_timer = random.uniform(*self.fire) / game.fire_mult

    def shoot(self, game):
        if self.kind == "repairer":
            return  # «Ремонтник» не стреляет
        if self.kind == "turret_ult":
            return
        p = game.player
        spd = self.spec["shot_speed"]
        if self.kind in ("diver", "shield"):
            ang = math.atan2(p.y - self.y, p.x - self.x)
            game.e_bullets.append(Bullet(
                self.x, self.y + self.r * 0.5, math.cos(ang) * spd, math.sin(ang) * spd,
                r=5, dmg=self.bullet_dmg, friendly=False, color=self.spec["color"]))
            game.sfx.play("enemy_shoot", 0.45)
            return
        if self.kind == "miner":
            ang = math.atan2(p.y - self.y, p.x - self.x)
            for da in (-0.2, 0.2):
                a = ang + da
                game.e_bullets.append(Bullet(
                    self.x, self.y + self.r * 0.5, math.cos(a) * spd, math.sin(a) * spd,
                    r=5, dmg=self.bullet_dmg, friendly=False, color=self.spec["color"]))
            game.sfx.play("enemy_shoot", 0.45)
            return
        if self.kind == "splitter":
            ang = math.atan2(p.y - self.y, p.x - self.x)
            for da in (-0.13, 0.13):
                a = ang + da
                game.e_bullets.append(Bullet(
                    self.x, self.y + self.r * 0.5, math.cos(a) * spd, math.sin(a) * spd,
                    r=5, dmg=self.bullet_dmg, friendly=False, color=self.spec["color"]))
            game.sfx.play("enemy_shoot", 0.45)
            return
        if self.kind == "spiral":
            self.spiral_ang += 0.55
            for da in (0.0, math.pi):
                a = self.spiral_ang + da
                game.e_bullets.append(Bullet(
                    self.x, self.y + self.r * 0.4, math.cos(a) * spd, math.sin(a) * spd,
                    r=4, dmg=self.bullet_dmg, friendly=False, color=self.spec["color"]))
            game.sfx.play("enemy_shoot", 0.35)
            return
        if self.kind == "scout":
            ang = math.atan2(p.y - self.y, p.x - self.x)
            game.e_bullets.append(
                Bullet(self.x, self.y + self.r * 0.6, math.cos(ang) * spd, math.sin(ang) * spd,
                       r=5, dmg=self.bullet_dmg, friendly=False, color=ORANGE)
            )
        elif self.kind == "fighter":
            for side in (-1, 1):
                bx = self.x + side * 12
                ang = math.atan2(p.y - self.y, p.x - bx)
                game.e_bullets.append(
                    Bullet(bx, self.y + 6, math.cos(ang) * spd, math.sin(ang) * spd,
                           r=5, dmg=self.bullet_dmg, friendly=False, color=(255, 190, 80))
                )
        elif self.kind == "tank":
            cy = self.y + self.r * 0.5
            ang = math.atan2(p.y - cy, p.x - self.x)
            for da in (-0.27, 0.0, 0.27):
                a = ang + da
                game.e_bullets.append(
                    Bullet(self.x, cy, math.cos(a) * spd, math.sin(a) * spd,
                           r=6, dmg=self.bullet_dmg, friendly=False, color=PINK)
                )
        elif self.kind == "boss":
            bn = max(1, self.boss_n)
            self.pattern = (self.pattern + 1) % 3
            cx, cy = self.x, self.y + self.r * 0.4
            ang = math.atan2(p.y - cy, p.x - cx)
            col = (255, 130, 175)
            spd = min(spd + 15.0 * (bn - 1), 320.0)         # с каждым боссом пули быстрее
            dmg = self.bullet_dmg
            wmul = (WIDTH / float(CORE_W)) ** 0.5            # залпы масштабируются по ширине поля
            if self.pattern == 0:                            # веер по игроку
                cnt = max(3, int(round((5 + 2 * (bn - 1)) * wmul)))
                spread = min(0.45 + 0.05 * (bn - 1), 0.70)
                for i in range(cnt):
                    a = ang - spread + 2.0 * spread * i / (cnt - 1)
                    game.e_bullets.append(
                        Bullet(cx, cy, math.cos(a) * spd, math.sin(a) * spd, r=6, dmg=dmg, friendly=False, color=col)
                    )
            elif self.pattern == 1:                          # прицельный веер + пушки
                cnt = max(3, int(round((3 + 2 * (bn - 1)) * wmul)))
                spread = min(0.24 + 0.03 * (bn - 1), 0.40)
                for i in range(cnt):
                    a = ang - spread + 2.0 * spread * i / (cnt - 1)
                    game.e_bullets.append(
                        Bullet(cx, cy, math.cos(a) * spd, math.sin(a) * spd, r=6, dmg=dmg, friendly=False, color=col)
                    )
                for side in (-1, 1):
                    game.e_bullets.append(
                        Bullet(self.x + side * 49, self.y + 40, 0.0, spd, r=7, dmg=dmg, friendly=False, color=ORANGE)
                    )
            else:                                            # круговой обстрел
                cnt = max(6, int(round((14 + 4 * (bn - 1)) * wmul)))
                spin = 0.7 + 0.08 * (bn - 1)
                for i in range(cnt):
                    a = i / cnt * math.tau + self.t * spin
                    game.e_bullets.append(
                        Bullet(cx + math.cos(a) * self.r * 0.5, cy + math.sin(a) * self.r * 0.5,
                               math.cos(a) * spd * 0.78, math.sin(a) * spd * 0.78,
                               r=5, dmg=dmg, friendly=False, color=col)
                    )
        game.sfx.play("enemy_shoot", 0.45)

    # ---------------------------------------- новые враги (расширенный набор)
    # «Ныряльщик»: спуск к верхней части поля → зависание → рывок к игроку
    def _update_diver(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        p = gn.player
        if self.dive_state == "approach":
            self.y += self.speed * dt
            self.x = clamp(self.base_x + self.sway * math.sin(self.freq * self.t + self.phase),
                           self.r, WIDTH - self.r)
            if self.y >= 76.0:
                self.y = 76.0
                self.dive_state = "hover"
                self.dive_wait = 1.0
                self.shoot_timer = 1.0
        elif self.dive_state == "hover":
            self.dive_wait -= dt
            self.x = clamp(
                self.base_x + self.sway * 0.6 * math.sin(self.freq * 2.0 * self.t + self.phase),
                self.r, WIDTH - self.r)
            if p.alive:
                self.shoot_timer -= dt
                if self.shoot_timer <= 0.0:
                    self.shoot(gn)
                    self.shoot_timer = random.uniform(1.7, 2.6)
            if self.dive_wait <= 0.0 and p.alive:
                ang = math.atan2(p.y - self.y, p.x - self.x)
                spd = self.spec["speed"] * 2.2
                self.dive_vx, self.dive_vy = math.cos(ang) * spd, math.sin(ang) * spd
                self.dive_state = "dive"
        else:  # dive — рывок к позиции игрока и вниз
            self.x += self.dive_vx * dt
            self.y += self.dive_vy * dt
            if self.x < self.r:
                self.x, self.dive_vx = self.r, abs(self.dive_vx)
            elif self.x > WIDTH - self.r:
                self.x, self.dive_vx = WIDTH - self.r, -abs(self.dive_vx)
            if self.y > HEIGHT + self.r + 30:
                self.dead = True

    # «Минёр»: зигзаг вниз, редкие очереди и сброс мин
    def _update_miner(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        self.y += self.speed * dt
        if self.y > HEIGHT + self.r + 30:
            self.dead = True
            return
        self.x = clamp(self.base_x + self.sway * math.sin(self.freq * self.t + self.phase),
                       self.r, WIDTH - self.r)
        if gn.player.alive:
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0 and 10.0 < self.y < HEIGHT * 0.8:
                self.shoot(gn)
                self.shoot_timer = random.uniform(*self.fire) / gn.fire_mult
        self.mine_cd -= dt
        if self.mine_cd <= 0.0 and 70.0 < self.y < HEIGHT * 0.62:
            self.mine_cd = 1.7
            alive_mines = sum(1 for e in gn.enemies if e.kind == "mine" and not e.dead)
            if alive_mines < 6:
                m = Enemy("mine", self.x, ENEMY_SPECS["mine"], 1)
                m.x = self.x
                m.y = self.y + self.r * 0.5
                m.base_x = m.x
                gn.enemies.append(m)

    # мина: мигает, затем взрывается веером пуль
    def _update_mine(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        self.fuse -= dt
        if self.fuse <= 0.0:
            self.dead = True
            p = gn.player
            if p.alive and (p.x - self.x) ** 2 + (p.y - self.y) ** 2 <= (58.0 + p.radius) ** 2:
                gn.player_hit(self.bullet_dmg)
            cnt = 10
            for i in range(cnt):
                a = i * math.tau / cnt + 0.2
                gn.e_bullets.append(Bullet(
                    self.x, self.y, math.cos(a) * 150.0, math.sin(a) * 150.0,
                    r=4, dmg=8, friendly=False, color=self.spec["color"]))
            spawn_explosion(gn.particles, self.x, self.y, self.spec["color"],
                            count=14, speed=200, life=0.45, size=2.8)
            gn.sfx.play("boom_small", 0.6)

    # «Ремонтник»: раз в пару секунд чинит раненого или вешает щит на союзника
    def _update_repairer(self, dt, gn):
        self._update_standard(dt, gn)
        if self.dead:
            return
        if self.beam_t > 0.0:
            self.beam_t = max(0.0, self.beam_t - dt)
        self.heal_cd -= dt
        if self.heal_cd > 0.0 or self.y < 20.0 or not gn.player.alive:
            return
        cands = []
        for e in gn.enemies:
            if e is self or e.dead:
                continue
            if e.kind in ("mine", "repairer", "bay", "turret", "turret_ult", "worm_seg", "boss"):
                continue
            d2 = (e.x - self.x) ** 2 + (e.y - self.y) ** 2
            if d2 <= 270.0 * 270.0:
                cands.append((d2, e))
        if not cands:
            return
        cands.sort(key=lambda t: t[0])
        target = None
        for _, e in cands:
            if e.hp < e.max_hp - 0.01:
                target = e
                break
        if target is not None:
            target.hp = min(target.max_hp, target.hp + 2.0)
        else:
            target = cands[0][1]
            if getattr(target, "shield_hp", 0.0) >= 24.0:
                return
            target.shield_hp = 24.0
        self.beam_target = target
        self.beam_t = 0.35
        self.heal_cd = 2.6
        gn.sfx.play("shield_ready", 0.35)

    # придатки боссов: держатся на корпусе владельца, пока тот жив
    def _update_attached(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        owner = self.owner
        if owner is None or owner.dead:
            self.dead = True
            return
        self.x = owner.x + self.off_x
        self.y = owner.y + self.off_y

    def _update_turret(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        owner = self.owner
        if owner is None or owner.dead:
            self.dead = True
            return
        self.x = owner.x + self.off_x
        self.y = owner.y + self.off_y
        p = gn.player
        if p.alive and owner.y > 10.0:
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0:
                ang = math.atan2(p.y - self.y, p.x - self.x)
                spd = self.spec["shot_speed"]
                bn = max(1, owner.boss_n)
                if self.kind == "turret_ult":
                    offs = (-0.22, 0.0, 0.22)
                    cool = max(0.75, 1.15 - 0.07 * (bn - 1))
                    col = (255, 120, 80)
                else:
                    offs = (-0.16, 0.16)
                    cool = max(0.9, 1.5 - 0.08 * (bn - 1))
                    col = (255, 150, 90)
                for da in offs:
                    a = ang + da
                    gn.e_bullets.append(Bullet(
                        self.x, self.y + self.r * 0.4, math.cos(a) * spd, math.sin(a) * spd,
                        r=5, dmg=self.bullet_dmg, friendly=False, color=col))
                gn.sfx.play("enemy_shoot", 0.4)
                self.shoot_timer = cool / max(0.5, gn.fire_mult)

    def _update_worm_seg(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        owner = self.owner
        if owner is None or owner.dead:
            self.dead = True

    # «Лучевой страж»: зарядка (телеграф) → вращающийся луч + редкие очереди
    def _aim_angle(self, p):
        a = math.atan2(p.y - self.y, p.x - self.x)
        if a < 0.0:
            a = 0.25 if p.x >= self.x else math.pi - 0.25
        return clamp(a, 0.25, math.pi - 0.25)

    def _beam_hits(self, px, py, rad=0.0):
        dx, dy = math.cos(self.beam_ang), math.sin(self.beam_ang)
        vx, vy = px - self.x, py - self.y
        t = vx * dx + vy * dy
        if t < 0.0:
            return False
        return abs(vx * dy - vy * dx) <= BEAM_HALF + rad

    def _stasis_beam_hits(self, px, py, rad=0.0):
        dx, dy = math.cos(self.sbeam_ang), math.sin(self.sbeam_ang)
        vx, vy = px - self.x, py - self.y
        t = vx * dx + vy * dy
        if t < 0.0:
            return False
        return abs(vx * dy - vy * dx) <= STASIS_BEAM_HALF + rad

    def _update_beam_boss(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        if self.intro_t > 0.0:
            self.intro_t = max(0.0, self.intro_t - dt)
        if self.y < 120.0:
            self.y = min(120.0, self.y + self.speed * 2.0 * dt)
        self.x = clamp(self.base_x + self.sway * math.sin(self.freq * self.t + self.phase),
                       self.r, WIDTH - self.r)
        p = gn.player
        bn = max(1, self.boss_n)
        self._check_ult(gn)
        if self.beam_state == "idle":
            if p.alive:
                self.shoot_timer -= dt
                if self.shoot_timer <= 0.0 and 10.0 < self.y < HEIGHT * 0.8:
                    self._beam_volley(gn)
                    self.shoot_timer = max(0.45, 1.2 - 0.06 * (bn - 1)) / max(0.5, gn.fire_mult)
            if self.y >= 119.0:
                self.beam_cd -= dt
                if self.beam_cd <= 0.0 and p.alive:
                    self.beam_state = "charge"
                    self.beam_t = BEAM_CHARGE
                    self.beam_ang = self._aim_angle(p)
                    self.beam_dir = random.choice((-1, 1))
        elif self.beam_state == "charge":
            self.beam_t -= dt
            if p.alive:
                want = self._aim_angle(p)
                diff = (want - self.beam_ang + math.pi) % math.tau - math.pi
                self.beam_ang += clamp(diff, -2.8 * dt, 2.8 * dt)
            if self.beam_t <= 0.0:
                self.beam_state = "fire"
                self.beam_t = BEAM_FIRE
                gn.sfx.play("shoot_rail", 0.7)
        else:  # fire — луч медленно поворачивает
            self.beam_t -= dt
            self.beam_ang += self.beam_dir * (0.55 + 0.06 * (bn - 1)) * dt
            if self.beam_ang < 0.25:
                self.beam_ang, self.beam_dir = 0.25, 1
            elif self.beam_ang > math.pi - 0.25:
                self.beam_ang, self.beam_dir = math.pi - 0.25, -1
            if p.alive and self._beam_hits(p.x, p.y, p.radius * 0.6):
                # «спрятаться» можно только через портал (portal_invuln после переноса)
                if p.invuln <= 0.0 and getattr(p, "portal_invuln", 0.0) <= 0.0:
                    gn.player_hit(min(16.0 + 3.0 * (bn - 1), 36.0))
            if self.beam_t <= 0.0:
                self.beam_state = "idle"
                self.beam_cd = max(2.8, 6.2 - 0.35 * (bn - 1))
        # луч стазиса (ульта): работает независимо от обычного луча
        if self.sbeam_state == "charge":
            self.sbeam_t -= dt
            if p.alive:
                want = self._aim_angle(p)
                diff = (want - self.sbeam_ang + math.pi) % math.tau - math.pi
                self.sbeam_ang += clamp(diff, -3.2 * dt, 3.2 * dt)
            if self.sbeam_t <= 0.0:
                self.sbeam_state = "fire"
                self.sbeam_t = STASIS_BEAM_FIRE
                gn.sfx.play("stasis", 0.8)
        elif self.sbeam_state == "fire":
            self.sbeam_t -= dt
            self.sbeam_ang += self.sbeam_dir * (0.5 + 0.06 * (bn - 1)) * dt
            if self.sbeam_ang < 0.25:
                self.sbeam_ang, self.sbeam_dir = 0.25, 1
            elif self.sbeam_ang > math.pi - 0.25:
                self.sbeam_ang, self.sbeam_dir = math.pi - 0.25, -1
            if p.alive and self._stasis_beam_hits(p.x, p.y, p.radius * 0.6):
                if p.invuln <= 0.0 and getattr(p, "portal_invuln", 0.0) <= 0.0:
                    gn.player_hit(min(12.0 + 2.0 * (bn - 1), 28.0))
                    gn.paralysis_t = max(gn.paralysis_t, STASIS_PARALYZE)
                    gn.add_player_float("ПАРАЛИЧ!", (205, 150, 255), size=18, life=1.0)
            if self.sbeam_t <= 0.0:
                self.sbeam_state = "idle"

    def _beam_volley(self, gn):
        p = gn.player
        bn = max(1, self.boss_n)
        spd = min(self.spec["shot_speed"] + 15.0 * (bn - 1), 320.0)
        ang = math.atan2(p.y - self.y, p.x - self.x)
        for da in (-0.16, 0.0, 0.16):
            a = ang + da
            gn.e_bullets.append(Bullet(
                self.x, self.y + self.r * 0.4, math.cos(a) * spd, math.sin(a) * spd,
                r=5, dmg=self.bullet_dmg, friendly=False, color=(150, 200, 255)))
        gn.sfx.play("enemy_shoot", 0.45)

    # --------------------------------------------------- общие приёмы боссов
    def _boss_hover(self, dt):
        """Спуск к верхней части поля и патрулирование по всей ширине."""
        if self.intro_t > 0.0:
            self.intro_t = max(0.0, self.intro_t - dt)
        if self.y < 120.0:
            self.y = min(120.0, self.y + self.speed * 2.0 * dt)
        self.x = clamp(self.base_x + self.sway * math.sin(self.freq * self.t + self.phase),
                       self.r, WIDTH - self.r)

    def _boss_aimed_volley(self, gn, cnt=3, spread=0.3, col=(255, 150, 150)):
        p = gn.player
        bn = max(1, self.boss_n)
        spd = min(self.spec["shot_speed"] + 15.0 * (bn - 1), 320.0)
        ang = math.atan2(p.y - self.y, p.x - self.x)
        for i in range(cnt):
            a = ang if cnt <= 1 else ang - spread + 2.0 * spread * i / (cnt - 1)
            gn.e_bullets.append(Bullet(
                self.x, self.y + self.r * 0.4, math.cos(a) * spd, math.sin(a) * spd,
                r=5, dmg=self.bullet_dmg, friendly=False, color=col))
        gn.sfx.play("enemy_shoot", 0.45)

    def _boss_ring(self, gn, cnt=10, col=(190, 130, 255)):
        bn = max(1, self.boss_n)
        spd = min(self.spec["shot_speed"] + 15.0 * (bn - 1), 320.0)
        cx, cy = self.x, self.y + self.r * 0.3
        for i in range(cnt):
            a = i / cnt * math.tau + self.t * 0.7
            gn.e_bullets.append(Bullet(
                cx, cy, math.cos(a) * spd * 0.8, math.sin(a) * spd * 0.8,
                r=5, dmg=self.bullet_dmg, friendly=False, color=col))
        gn.sfx.play("enemy_shoot", 0.45)

    def _graviton_aimed_stream(self, gn, tx, ty, bn):
        """Прицельный шквал в центр чёрной дыры: много быстрых снарядов."""
        spd = min(self.spec["shot_speed"] + 15.0 * (bn - 1), 320.0) * 1.2
        ang = math.atan2(ty - self.y, tx - self.x)
        cnt = 3 + (1 if bn >= 2 else 0) + (1 if bn >= 4 else 0)
        total_spread = 0.18
        for i in range(cnt):
            if cnt <= 1:
                a = ang
            else:
                a = ang - total_spread / 2.0 + total_spread * i / (cnt - 1)
            gn.e_bullets.append(Bullet(
                self.x, self.y + self.r * 0.4, math.cos(a) * spd, math.sin(a) * spd,
                r=4, dmg=self.bullet_dmg, friendly=False, color=(220, 160, 255)))
        gn.sfx.play("enemy_shoot", 0.5)

    # «Материнский корабль»: выпускает партии врагов из живых шлюзов
    def _update_mothership_boss(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        self._boss_hover(dt)
        p = gn.player
        bn = max(1, self.boss_n)
        self._check_ult(gn)
        if p.alive and self.y > 10.0:
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0:
                self._boss_aimed_volley(gn, cnt=3, spread=0.28, col=(255, 190, 110))
                self.shoot_timer = max(1.1, 2.0 - 0.09 * (bn - 1)) / max(0.5, gn.fire_mult)
        if self.y >= 119.0 and p.alive:
            self.spawn_cd -= dt
            if self.spawn_cd <= 0.0:
                # призыв врагов каждые 3–5 секунд (чуть реже — на больших волнах)
                self.spawn_cd = random.uniform(3.0, max(3.4, 5.0 - 0.2 * (bn - 1)))
                bays = [b for b in self.bays if not b.dead]
                if bays:
                    bay = random.choice(bays)
                    # чуть больше «Разведчиков» и «Истребителей» за призыв
                    n = 3 + (1 if bn >= 2 else 0) + (1 if bn >= 4 else 0)
                    for i in range(n):
                        kind2 = "scout" if random.random() < 0.55 else "fighter"
                        ex = clamp(bay.x + random.uniform(-14.0, 14.0), 20.0, WIDTH - 20.0)
                        gn.spawn_enemy(kind2, ex)
                        if gn.enemies:
                            e2 = gn.enemies[-1]
                            e2.x = ex
                            e2.base_x = ex
                            e2.y = bay.y + 12.0 + i * 12.0
                    spawn_explosion(gn.particles, bay.x, bay.y, (255, 190, 110),
                                    count=10, speed=170, life=0.4, size=2.6)
                    gn.sfx.play("power", 0.4)

    # «Гравитон»: кольцевые залпы и воронка, подтягивающая и ранящая игрока
    def _update_graviton_boss(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        self._boss_hover(dt)
        p = gn.player
        bn = max(1, self.boss_n)
        self._check_ult(gn)
        if p.alive and self.y > 10.0:
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0:
                if self.big_t > 0.0 or self.grav_t > 0.0:
                    # пока активна чёрная дыра — обычная атака становится прицельной
                    tx, ty = (self.big_x, self.big_y) if self.big_t > 0.0 else (self.grav_x, self.grav_y)
                    self._graviton_aimed_stream(gn, tx, ty, bn)
                    self.shoot_timer = max(0.16, 0.30 - 0.02 * (bn - 1)) / max(0.5, gn.fire_mult)
                else:
                    self._boss_ring(gn, cnt=max(8, int(10 + 2 * (bn - 1))))
                    self.shoot_timer = max(1.05, 1.9 - 0.09 * (bn - 1)) / max(0.5, gn.fire_mult)
        if self.grav_t > 0.0:
            self.grav_t -= dt
            if p.alive:
                dx, dy = self.grav_x - p.x, self.grav_y - p.y
                d = math.hypot(dx, dy)
                if d > 10.0:
                    step = min(d, (GRAV_PULL + 18.0 * (bn - 1)) * dt)
                    p.x = clamp(p.x + dx / d * step, 18.0, WIDTH - 18.0)
                    p.y = clamp(p.y + dy / d * step, 40.0, HEIGHT - 40.0)
                # воронка ранит, если игрока затянуло в её центр
                if d <= 64.0 and p.invuln <= 0.0 and getattr(p, "portal_invuln", 0.0) <= 0.0:
                    gn.player_hit(min(8.0 + 2.0 * (bn - 1), 20.0))
        elif self.big_t <= 0.0 and self.y >= 119.0 and p.alive:
            self.grav_cd -= dt
            if self.grav_cd <= 0.0:
                self.grav_cd = max(4.8, 7.6 - 0.4 * (bn - 1))
                self.grav_t = GRAV_TIME
                self.grav_x = clamp(p.x + random.uniform(-70.0, 70.0), 46.0, WIDTH - 46.0)
                self.grav_y = clamp(p.y + random.uniform(-60.0, 60.0), 150.0, HEIGHT - 60.0)
                gn.sfx.play("boss", 0.5)
        # большая чёрная дыра (ульта): сильнее тянет и взрывается в конце
        if self.big_t > 0.0:
            self.big_t -= dt
            if p.alive:
                dx, dy = self.big_x - p.x, self.big_y - p.y
                d = math.hypot(dx, dy)
                if d > 10.0:
                    step = min(d, (BIG_GRAV_PULL + 20.0 * (bn - 1)) * dt)
                    p.x = clamp(p.x + dx / d * step, 18.0, WIDTH - 18.0)
                    p.y = clamp(p.y + dy / d * step, 40.0, HEIGHT - 40.0)
                if d <= 84.0 and p.invuln <= 0.0 and getattr(p, "portal_invuln", 0.0) <= 0.0:
                    gn.player_hit(min(10.0 + 2.0 * (bn - 1), 22.0))
            if self.big_t <= 0.0:
                spawn_explosion(gn.particles, self.big_x, self.big_y, (214, 150, 255),
                                count=48, speed=440.0, life=0.85, size=3.4)
                gn.fx_rings.append([self.big_x, self.big_y, 34.0, BIG_GRAV_BLAST, 0.5, 0.5,
                                    (232, 175, 255), 5])
                gn.fx_rings.append([self.big_x, self.big_y, 20.0, BIG_GRAV_BLAST * 0.6, 0.34, 0.34,
                                    (255, 240, 255), 3])
                gn.shake = max(gn.shake, 0.45)
                gn.sfx.play("boom", 0.9)
                if p.alive and p.invuln <= 0.0 and getattr(p, "portal_invuln", 0.0) <= 0.0:
                    if (p.x - self.big_x) ** 2 + (p.y - self.big_y) ** 2 <= BIG_GRAV_BLAST ** 2:
                        gn.player_hit(min(24.0 + 3.0 * (bn - 1), 42.0))

    # «Цербер»: пока живы орудия — плотный огонь; без них впадает в ярость
    def _update_cerberus_boss(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        self._boss_hover(dt)
        p = gn.player
        bn = max(1, self.boss_n)
        self._check_ult(gn)
        alive_turrets = [tr for tr in self.turrets if not tr.dead]
        if not alive_turrets and not self.enraged:
            self.enraged = True
            spawn_explosion(gn.particles, self.x, self.y, (255, 120, 70),
                            count=24, speed=260, life=0.6, size=3.0)
            gn.sfx.play("boss", 0.6)
            gn.toast("ЦЕРБЕР В ЯРОСТИ! (получает урон ×1.5)")
        if p.alive and self.y > 10.0:
            # основа атакует постоянно — и пока башни живы, и в ярости
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0:
                if self.enraged:
                    self._boss_aimed_volley(gn, cnt=5, spread=0.42, col=(255, 140, 80))
                else:
                    self._boss_aimed_volley(gn, cnt=3, spread=0.24, col=(255, 120, 90))
                rate = 1.7 if self.enraged else 1.0
                self.shoot_timer = max(0.55, 1.5 - 0.08 * (bn - 1)) / (max(0.5, gn.fire_mult) * rate)

    # «Червь»: голова ведёт волной, сегменты ползут по её следу
    def _trail_at(self, dist):
        px, py = self.x, self.y
        acc = 0.0
        for tx, ty in reversed(self.trail):
            d = math.hypot(tx - px, ty - py)
            if d > 0.0:
                if acc + d >= dist:
                    k = (dist - acc) / d
                    return px + (tx - px) * k, py + (ty - py) * k
                acc += d
            px, py = tx, ty
        return px, py

    def _update_worm_boss(self, dt, gn):
        self.t += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)
        if self.intro_t > 0.0:
            self.intro_t = max(0.0, self.intro_t - dt)
        if self.y < 120.0:
            self.y = min(120.0, self.y + self.speed * 2.0 * dt)
        else:
            self.y = 120.0 + 22.0 * math.sin(self.t * 1.3)
        self.x = clamp(self.base_x + self.sway * math.sin(self.freq * self.t + self.phase),
                       self.r, WIDTH - self.r)
        self.trail.append((self.x, self.y))
        if len(self.trail) > 700:
            self.trail = self.trail[-700:]
        for seg in self.segments:
            if seg.dead:
                continue
            px, py = self._trail_at(seg.seg_idx * self.seg_spacing)
            seg.x, seg.y = px, py
        p = gn.player
        bn = max(1, self.boss_n)
        self._check_ult(gn)
        if p.alive and self.y > 20.0:
            self.shoot_timer -= dt
            if self.shoot_timer <= 0.0:
                self._boss_aimed_volley(gn, cnt=3, spread=0.26, col=(140, 255, 160))
                self.shoot_timer = max(0.8, 1.5 - 0.07 * (bn - 1)) / max(0.5, gn.fire_mult)

    # ----------------------------------------------------- ульты боссов (раз за бой)
    def _check_ult(self, gn):
        """Ульта срабатывает один раз, когда HP босса падает до половины."""
        if self.ult_used or self.hp > self.max_hp * 0.5:
            return
        self.ult_used = True
        bt = self.boss_type
        col = BOSS_COLORS.get(bt, (255, 230, 150))
        if bt == "mothership":
            self._ult_mothership(gn)
        elif bt == "beam":
            self.sbeam_state = "charge"
            self.sbeam_t = STASIS_BEAM_CHARGE
            self.sbeam_ang = self._aim_angle(gn.player) if gn.player.alive else math.pi / 2.0
            self.sbeam_dir = random.choice((-1, 1))
        elif bt == "graviton":
            self.big_t = BIG_GRAV_TIME
            self.big_x = clamp(gn.player.x + random.uniform(-40.0, 40.0), 96.0, WIDTH - 96.0)
            self.big_y = clamp(gn.player.y + random.uniform(-40.0, 40.0), 220.0, HEIGHT - 110.0)
        elif bt == "cerberus":
            self._ult_cerberus(gn)
        elif bt == "worm":
            self._ult_worm(gn)
        spawn_explosion(gn.particles, self.x, self.y, col, count=28, speed=320.0, life=0.65, size=3.0)
        gn.fx_flash_col = col
        gn.fx_flash_dur = 0.34
        gn.fx_flash_t = 0.34
        gn.fx_rings.append([self.x, self.y + 16.0, 42.0, 270.0, 0.55, 0.55, col, 5])
        gn.sfx.play("boss", 0.75)
        gn.toast("УЛЬТА: " + BOSS_NAMES.get(bt, bt))

    def _ult_mothership(self, gn):
        """Моментально призывает 2 Ремонтников, 2 Разведчиков и 2 Истребителей."""
        kinds = ["repairer", "repairer", "scout", "scout", "fighter", "fighter"]
        n = len(kinds)
        for i, kind in enumerate(kinds):
            ex = clamp(self.x + (i - (n - 1) / 2.0) * 52.0, 30.0, WIDTH - 30.0)
            gn.spawn_enemy(kind, ex)
            if gn.enemies:
                e2 = gn.enemies[-1]
                e2.x = ex
                e2.base_x = ex
                e2.y = self.y + 44.0 + i * 14.0
        gn.fx_rings.append([self.x, self.y + 24.0, 30.0, 210.0, 0.5, 0.5, (140, 255, 190), 4])

    def _ult_cerberus(self, gn):
        """Появляется третья, усиленная пушка по центру; ярость не сбрасывается."""
        bn = max(1, self.boss_n)
        tr = Enemy("turret_ult", self.x, ENEMY_SPECS["turret_ult"], int(95 + 36 * (bn - 1)))
        tr.owner = self
        tr.off_x = 0.0
        tr.off_y = 34.0
        tr.x = self.x
        tr.y = self.y + tr.off_y
        tr.base_x = tr.x
        self.turrets.append(tr)
        gn.enemies.append(tr)

    def _ult_worm(self, gn):
        """Появляются 2 дополнительных сегмента с тем же запасом HP, что и основные."""
        alive = [s for s in self.segments if not s.dead]
        start = max((s.seg_idx for s in alive), default=0) + 1
        for k in range(2):
            seg = Enemy("worm_seg", self.x, ENEMY_SPECS["worm_seg"], self.seg_hp)
            seg.owner = self
            seg.seg_idx = start + k
            seg.x, seg.y = self.x, self.y
            seg.base_x = seg.x
            self.segments.append(seg)
            gn.enemies.append(seg)


_NEW_DRAW_KINDS = ("diver", "shield", "miner", "mine", "splitter", "repairer",
                   "spiral", "bay", "turret", "turret_ult", "worm_seg")
_HPBAR_KINDS = ("diver", "shield", "miner", "splitter", "repairer", "spiral",
                "bay", "turret", "turret_ult", "worm_seg")


def draw_enemy(surf, e):
    kind = e.kind
    btype = getattr(e, "boss_type", "standard") if kind == "boss" else ""
    if kind in _NEW_DRAW_KINDS or btype in BOSS_COLORS:
        _draw_new_enemy(surf, e)
        return
    x, y = int(round(e.x)), int(round(e.y))
    c = WHITE if e.hit_flash > 0 else e.spec["color"]

    if e.kind == "scout":
        pts = [(x, y + 15), (x - 13, y - 8), (x - 5, y - 5), (x, y - 13), (x + 5, y - 5), (x + 13, y - 8)]
        pg.draw.polygon(surf, c, pts)
        pg.draw.circle(surf, (20, 30, 60), (x, y + 1), 4)
        pg.draw.circle(surf, WHITE, (x, y + 1), 2)
    elif e.kind == "fighter":
        pts = [
            (x, y + 18), (x - 10, y + 2), (x - 22, y - 6), (x - 20, y - 14), (x - 6, y - 8),
            (x, y - 18), (x + 6, y - 8), (x + 20, y - 14), (x + 22, y - 6), (x + 10, y + 2),
        ]
        pg.draw.polygon(surf, c, pts)
        pg.draw.polygon(surf, (120, 60, 40), [(x, y + 12), (x - 6, y - 2), (x, y - 8), (x + 6, y - 2)])
        pg.draw.circle(surf, YELLOW, (x, y + 2), 3)
    elif e.kind == "tank":
        pts = [
            (x - 16, y - 22), (x + 16, y - 22), (x + 25, y - 8), (x + 25, y + 8),
            (x + 14, y + 22), (x - 14, y + 22), (x - 25, y + 8), (x - 25, y - 8),
        ]
        pg.draw.polygon(surf, c, pts)
        pg.draw.rect(surf, (70, 40, 120), (x - 36, y - 6, 12, 20), border_radius=3)
        pg.draw.rect(surf, (70, 40, 120), (x + 24, y - 6, 12, 20), border_radius=3)
        pg.draw.circle(surf, (60, 35, 110), (x, y), 12)
        pg.draw.circle(surf, (255, 230, 250), (x, y), 5)
    elif e.kind == "boss":
        hull = [
            (x - 78, y + 4), (x - 52, y - 22), (x - 22, y - 16), (x - 12, y - 36), (x + 12, y - 36),
            (x + 22, y - 16), (x + 52, y - 22), (x + 78, y + 4), (x + 52, y + 30), (x + 18, y + 22),
            (x - 18, y + 22), (x - 52, y + 30),
        ]
        pg.draw.polygon(surf, c, hull)
        pg.draw.polygon(surf, (120, 40, 80), [
            (x - 52, y - 22), (x - 22, y - 16), (x - 12, y - 36), (x, y - 36), (x, y + 22),
            (x - 18, y + 22), (x - 52, y + 30), (x - 78, y + 4),
        ])
        pg.draw.circle(surf, (60, 20, 50), (x, y - 8), 26)
        pg.draw.circle(surf, (255, 220, 120), (x, y - 8), 17)
        pg.draw.circle(surf, WHITE, (x - 6, y - 14), 6)
        pg.draw.rect(surf, (60, 20, 50), (x - 58, y + 16, 18, 26), border_radius=4)
        pg.draw.rect(surf, (60, 20, 50), (x + 40, y + 16, 18, 26), border_radius=4)
        pg.draw.circle(surf, ORANGE, (x - 49, y + 40), 4)
        pg.draw.circle(surf, ORANGE, (x + 49, y + 40), 4)
        # полоса здоровья босса теперь одна — большая сверху по центру (см. draw_hud)

    # полоска здоровья для подбитых «бойца» и «танка»
    if e.kind in ("fighter", "tank") and e.hp < e.max_hp:
        bw = 36 if e.kind == "tank" else 26
        bx = x - bw // 2
        by = y - e.r - 14
        pg.draw.rect(surf, (40, 20, 30), (bx - 1, by - 1, bw + 2, 6))
        frac = clamp(e.hp / e.max_hp, 0.0, 1.0)
        if frac > 0:
            pg.draw.rect(surf, (120, 240, 150), (bx, by, max(1, int(bw * frac)), 4))
    # временный щит от «Ремонтника»
    if getattr(e, "shield_hp", 0.0) > 0.0:
        pg.draw.circle(surf, (140, 255, 190), (x, y), int(e.r + 6), 2)


def _draw_new_enemy(surf, e):
    """Отрисовка новых врагов и пяти типов боссов (2D и кэш 2.5D)."""
    kind = e.kind
    btype = getattr(e, "boss_type", "standard") if kind == "boss" else ""
    x, y = int(round(e.x)), int(round(e.y))
    if kind == "boss":
        c = WHITE if e.hit_flash > 0 else BOSS_COLORS[btype]
    else:
        c = WHITE if e.hit_flash > 0 else e.spec["color"]
    r0 = e.spec["r"]

    if kind == "diver":
        pts = [(x, y + 16), (x - 12, y - 6), (x - 4, y - 4), (x, y - 14), (x + 4, y - 4), (x + 12, y - 6)]
        pg.draw.polygon(surf, c, pts)
        pg.draw.circle(surf, (16, 48, 40), (x, y + 1), 4)
        pg.draw.circle(surf, WHITE, (x, y + 1), 2)
    elif kind == "shield":
        pts = [(x - 15, y - 17), (x + 15, y - 17), (x + 21, y), (x + 15, y + 17), (x - 15, y + 17), (x - 21, y)]
        pg.draw.polygon(surf, c, pts)
        pg.draw.circle(surf, (95, 70, 35), (x, y - 2), 8)
        pg.draw.circle(surf, WHITE, (x, y - 2), 3)
        # щит-дуга спереди (снизу)
        rr = r0 + 7
        arc_pts = []
        n = 12
        for i in range(n + 1):
            a = -SHIELD_HALF_ANGLE + (2.0 * SHIELD_HALF_ANGLE) * i / n
            arc_pts.append((x + math.sin(a) * rr, y + math.cos(a) * rr))
        pg.draw.lines(surf, (255, 240, 170), False, arc_pts, 3)
        pg.draw.lines(surf, (200, 150, 60), False, [(px_, py_ + 3) for px_, py_ in arc_pts], 2)
    elif kind == "miner":
        pts = [(x - 16, y - 12), (x + 16, y - 12), (x + 12, y + 12), (x - 12, y + 12)]
        pg.draw.polygon(surf, c, pts)
        pg.draw.rect(surf, (70, 60, 40), (x - 10, y - 6, 20, 12), border_radius=3)
        for dx in (-7, 0, 7):
            pg.draw.circle(surf, (255, 190, 90), (x + dx, y), 2)
        pg.draw.circle(surf, (40, 30, 20), (x, y + 13), 5)
        pg.draw.circle(surf, (255, 110, 80), (x, y + 13), 3)
    elif kind == "mine":
        fuse = max(0.0, getattr(e, "fuse", MINE_FUSE))
        t_ = getattr(e, "t", 0.0)
        blink = 0.5 + 0.5 * math.sin(t_ * (10.0 + (MINE_FUSE - fuse) * 8.0))
        col = (255, int(80 + 130 * blink), 70)
        for i in range(6):
            a = i * math.tau / 6.0 + 0.25
            pg.draw.line(surf, col, (x + math.cos(a) * 7, y + math.sin(a) * 7),
                         (x + math.cos(a) * 13, y + math.sin(a) * 13), 2)
        pg.draw.circle(surf, (70, 24, 20), (x, y), 11)
        pg.draw.circle(surf, col, (x, y), 8)
        pg.draw.circle(surf, WHITE, (x, y), 2)
    elif kind == "splitter":
        pts = [(x, y - 16), (x + 19, y), (x, y + 16), (x - 19, y)]
        pg.draw.polygon(surf, c, pts)
        pg.draw.line(surf, (20, 40, 70), (x, y - 14), (x, y + 14), 2)
        pg.draw.circle(surf, (28, 56, 96), (x - 8, y - 1), 4)
        pg.draw.circle(surf, (28, 56, 96), (x + 8, y - 1), 4)
        pg.draw.circle(surf, WHITE, (x, y), 3)
    elif kind == "repairer":
        pg.draw.circle(surf, (22, 62, 46), (x, y), 14)
        pg.draw.circle(surf, c, (x, y), 11)
        pg.draw.rect(surf, WHITE, (x - 3, y - 8, 6, 16), border_radius=2)
        pg.draw.rect(surf, WHITE, (x - 8, y - 3, 16, 6), border_radius=2)
        pg.draw.line(surf, c, (x - 10, y - 10), (x - 15, y - 16), 2)
        pg.draw.line(surf, c, (x + 10, y - 10), (x + 15, y - 16), 2)
    elif kind == "spiral":
        pg.draw.circle(surf, (64, 26, 58), (x, y), 14)
        t_ = getattr(e, "t", 0.0)
        for i in range(3):
            a = i * math.tau / 3.0 + t_ * 2.0
            pts = []
            for j in range(6):
                rj = 3.0 + j * 2.2
                aj = a + j * 0.45
                pts.append((x + math.cos(aj) * rj, y + math.sin(aj) * rj))
            pg.draw.lines(surf, c, False, pts, 2)
        pg.draw.circle(surf, WHITE, (x, y), 2)
    elif kind == "bay":
        pg.draw.rect(surf, (76, 56, 30), (x - 16, y - 12, 32, 24), border_radius=4)
        pg.draw.rect(surf, c, (x - 16, y - 12, 32, 24), 2, border_radius=4)
        pg.draw.rect(surf, (255, 160, 70), (x - 11, y - 7, 22, 14), border_radius=3)
        pg.draw.rect(surf, (70, 34, 10), (x - 11, y - 2, 22, 3))
        pg.draw.line(surf, WHITE, (x - 8, y - 10), (x - 8, y + 10), 2)
        pg.draw.line(surf, WHITE, (x + 8, y - 10), (x + 8, y + 10), 2)
    elif kind == "turret":
        pg.draw.rect(surf, (64, 30, 22), (x - 4, y + 6, 8, 15), border_radius=2)
        pg.draw.circle(surf, (70, 34, 28), (x, y), 16)
        pg.draw.circle(surf, c, (x, y), 13)
        pg.draw.circle(surf, (40, 16, 12), (x, y), 6)
        pg.draw.circle(surf, WHITE, (x, y), 3)
    elif kind == "turret_ult":
        # ультимативная третья пушка «Цербера»: крупнее и с тремя стволами
        pg.draw.rect(surf, (80, 26, 20), (x - 7, y + 6, 14, 16), border_radius=2)
        pg.draw.circle(surf, (90, 30, 22), (x, y), 21)
        pg.draw.circle(surf, c, (x, y), 17)
        for dx in (-9, 0, 9):
            pg.draw.rect(surf, (40, 12, 10), (x + dx - 3, y - 23, 6, 17), border_radius=2)
            pg.draw.circle(surf, (255, 205, 130), (x + dx, y - 23), 2)
        pg.draw.circle(surf, (255, 220, 160), (x, y), 6)
        pg.draw.circle(surf, WHITE, (x, y), 3)
    elif kind == "worm_seg":
        pg.draw.circle(surf, (16, 62, 40), (x, y), 19)
        pg.draw.circle(surf, c, (x, y), 16)
        pg.draw.circle(surf, (24, 96, 58), (x - 5, y - 4), 5)
        pg.draw.circle(surf, (24, 96, 58), (x + 5, y + 4), 4)
        pg.draw.circle(surf, (200, 255, 210), (x - 3, y - 3), 2)
    # --------------------- пять уникальных моделей боссов ---------------------
    elif btype == "beam":       # «Лучевой страж»: синий корпус с излучателем
        hull = [
            (x - 76, y + 4), (x - 50, y - 22), (x - 22, y - 16), (x - 12, y - 36), (x + 12, y - 36),
            (x + 22, y - 16), (x + 50, y - 22), (x + 76, y + 4), (x + 50, y + 30), (x + 18, y + 22),
            (x - 18, y + 22), (x - 50, y + 30),
        ]
        pg.draw.polygon(surf, c, hull)
        pg.draw.polygon(surf, (42, 76, 130), [
            (x - 50, y - 22), (x - 22, y - 16), (x - 12, y - 36), (x, y - 36), (x, y + 22),
            (x - 18, y + 22), (x - 50, y + 30), (x - 76, y + 4),
        ])
        pg.draw.circle(surf, (20, 44, 82), (x, y - 8), 26)
        pg.draw.circle(surf, (150, 225, 255), (x, y - 8), 17)
        pg.draw.circle(surf, WHITE, (x - 6, y - 14), 6)
        pg.draw.rect(surf, (30, 58, 100), (x - 58, y + 16, 18, 26), border_radius=4)
        pg.draw.rect(surf, (30, 58, 100), (x + 40, y + 16, 18, 26), border_radius=4)
    elif btype == "mothership":  # «Материнский корабль»: широкий плоский авианосец
        hull = [(x - 94, y - 2), (x - 70, y - 24), (x + 70, y - 24), (x + 94, y - 2),
                (x + 64, y + 24), (x - 64, y + 24)]
        pg.draw.polygon(surf, c, hull)
        pg.draw.polygon(surf, (66, 96, 54), [
            (x - 70, y - 24), (x + 70, y - 24), (x + 94, y - 2), (x, y + 6), (x - 94, y - 2)])
        pg.draw.circle(surf, (26, 44, 30), (x, y - 12), 20)
        pg.draw.circle(surf, (205, 255, 145), (x, y - 12), 12)
        pg.draw.circle(surf, WHITE, (x - 4, y - 16), 4)
        for dx in (-74, -42, 42, 74):
            pg.draw.circle(surf, (40, 64, 34), (x + dx, y + 6), 6)
            pg.draw.circle(surf, (190, 240, 130), (x + dx, y + 6), 2)
        pg.draw.line(surf, c, (x - 44, y - 24), (x - 52, y - 40), 3)
        pg.draw.line(surf, c, (x + 44, y - 24), (x + 52, y - 40), 3)
    elif btype == "graviton":    # «Гравитон»: тёмная сфера с кольцом-аккрецией
        pg.draw.ellipse(surf, (110, 64, 190), (x - 86, y - 20, 172, 40), 3)
        pg.draw.circle(surf, (72, 42, 126), (x, y), 42)
        pg.draw.ellipse(surf, c, (x - 84, y - 18, 168, 36), 5)
        pg.draw.ellipse(surf, (130, 86, 210), (x - 58, y - 11, 116, 22), 3)
        pg.draw.circle(surf, (20, 8, 40), (x, y), 30)
        pg.draw.circle(surf, (150, 90, 255), (x, y), 17)
        pg.draw.circle(surf, (238, 214, 255), (x - 4, y - 5), 7)
        for i in range(4):
            a = i * math.tau / 4.0 + 0.6
            pg.draw.circle(surf, (226, 190, 255), (x + math.cos(a) * 72, y + math.sin(a) * 19), 4)
    elif btype == "cerberus":    # «Цербер»: стальной корпус с тремя глазами и «шеями» к орудиям
        enr = bool(getattr(e, "enraged", False))
        pg.draw.line(surf, (128, 52, 36), (x - 38, y + 2), (x - 62, y + 14), 7)
        pg.draw.line(surf, (128, 52, 36), (x + 38, y + 2), (x + 62, y + 14), 7)
        hull = [(x - 44, y - 12), (x - 26, y - 32), (x + 26, y - 32), (x + 44, y - 12),
                (x + 38, y + 22), (x + 16, y + 30), (x - 16, y + 30), (x - 38, y + 22)]
        pg.draw.polygon(surf, c, hull)
        pg.draw.polygon(surf, (140, 46, 34), [(x - 26, y - 32), (x + 26, y - 32), (x, y - 8)])
        eye = (255, 236, 150) if enr else (255, 240, 240)
        for dx in (-16, 0, 16):
            pg.draw.circle(surf, eye, (x + dx, y - 4), 5)
            pg.draw.circle(surf, (30, 10, 8), (x + dx, y - 4), 2)
        pg.draw.polygon(surf, (60, 20, 16), [(x - 14, y + 12), (x + 14, y + 12), (x, y + 26)])
        if enr:
            for da in (-0.55, 0.0, 0.55):
                pg.draw.line(surf, (255, 205, 95), (x + math.sin(da) * 10, y - 34),
                             (x + math.sin(da) * 22, y - 50), 3)
    elif btype == "worm":        # «Червь»: голова с раскрытыми жвалами
        pg.draw.ellipse(surf, (20, 84, 56), (x - 34, y - 24, 68, 56))
        pg.draw.ellipse(surf, c, (x - 30, y - 20, 60, 48))
        pg.draw.polygon(surf, (205, 255, 190), [(x - 26, y + 14), (x - 46, y + 40), (x - 10, y + 26)])
        pg.draw.polygon(surf, (205, 255, 190), [(x + 26, y + 14), (x + 46, y + 40), (x + 10, y + 26)])
        pg.draw.circle(surf, (20, 54, 36), (x - 12, y - 6), 7)
        pg.draw.circle(surf, WHITE, (x - 12, y - 6), 3)
        pg.draw.circle(surf, (20, 54, 36), (x + 12, y - 6), 7)
        pg.draw.circle(surf, WHITE, (x + 12, y - 6), 3)

    # полоса здоровья для подбитых новых врагов и придатков
    if kind in _HPBAR_KINDS and e.hp < e.max_hp:
        bw = {"shield": 34, "worm_seg": 24}.get(kind, 26)
        bx = x - bw // 2
        by = y - r0 - 14
        pg.draw.rect(surf, (40, 20, 30), (bx - 1, by - 1, bw + 2, 6))
        frac = clamp(e.hp / e.max_hp, 0.0, 1.0)
        if frac > 0:
            pg.draw.rect(surf, (120, 240, 150), (bx, by, max(1, int(bw * frac)), 4))
    # временный щит от «Ремонтника»
    if getattr(e, "shield_hp", 0.0) > 0.0:
        pg.draw.circle(surf, (140, 255, 190), (x, y), int(r0 + 6), 2)


# ---------------------------------------------------------------------------
# Бонусы
# ---------------------------------------------------------------------------
class PowerUp:
    def __init__(self, x, y, kind):
        self.x = x
        self.y = y
        self.kind = kind
        self.vy = 95.0
        self.r = 14
        self.t = random.uniform(0.0, 6.28)
        self.dead = False

    def update(self, dt):
        self.t += dt
        self.y += self.vy * dt
        self.x += math.sin(self.t * 2.2) * 36.0 * dt
        if self.y > HEIGHT + 30:
            self.dead = True


def _glow_surface(radius, col, a1=40, a2=70):
    """Мягкое круглое свечение радиуса radius (логические px) в масштабе холста."""
    st = pg._ss_render
    r = max(1.0, radius * st.scale)
    rr = int(round(r))
    surf = pg.Surface((rr * 4, rr * 4), pg.SRCALPHA)
    old = (st.scale, st.ox, st.oy)
    st.scale, st.ox, st.oy = 1.0, 0.0, 0.0
    try:
        pg.draw.circle(surf, (*col, a1), (rr * 2, rr * 2), rr * 2)
        pg.draw.circle(surf, (*col, a2), (rr * 2, rr * 2), int(rr * 1.5))
    finally:
        st.scale, st.ox, st.oy = old
    return surf


def draw_powerup(surf, pu):
    col = POWERUP_COLORS.get(pu.kind, WHITE)
    r = int(pu.r + 1.5 * math.sin(pu.t * 6.0))
    x, y = int(round(pu.x)), int(round(pu.y))
    # мягкое свечение (в масштабе холста, чтобы на полном экране было чётко)
    halo = _glow_surface(r, col)
    surf.blit(halo, (rx(x - r * 2), ry(y - r * 2)))
    pg.draw.circle(surf, (18, 22, 40), (x, y), r)
    pg.draw.circle(surf, col, (x, y), r, 2)
    if pu.kind == "rapid":
        pg.draw.lines(surf, col, False, [(x - 5, y), (x, y - 6), (x + 5, y)], 2)
        pg.draw.lines(surf, col, False, [(x - 5, y + 6), (x, y), (x + 5, y + 6)], 2)
    elif pu.kind == "double":
        pg.draw.circle(surf, col, (x - 5, y + 4), 2)
        pg.draw.circle(surf, col, (x + 5, y + 4), 2)
        pg.draw.circle(surf, col, (x, y - 6), 2)
    elif pu.kind == "shield":
        pg.draw.circle(surf, col, (x, y), 7, 2)
        pg.draw.circle(surf, col, (x, y), 2)
    elif pu.kind == "life":
        pg.draw.rect(surf, col, (x - 2, y - 7, 4, 14))
        pg.draw.rect(surf, col, (x - 7, y - 2, 14, 4))


_icon_cache = {}


def draw_upgrade_icon(surf, key, ix, iy, col):
    """Пиктограмма пассивного навыка или товара магазина (векторно, ~26×26 px)."""
    if key == "armor":          # крест-«аптечка»
        pg.draw.rect(surf, col, (ix - 3, iy - 11, 6, 22), border_radius=2)
        pg.draw.rect(surf, col, (ix - 11, iy - 3, 22, 6), border_radius=2)
    elif key == "firerate":     # две стрелки вверх
        for dy in (0, 9):
            pg.draw.lines(surf, col, False, [(ix - 8, iy + 3 + dy), (ix, iy - 6 + dy), (ix + 8, iy + 3 + dy)], 3)
    elif key == "caliber":      # пуля
        pg.draw.ellipse(surf, col, (ix - 6, iy - 12, 12, 24))
        pg.draw.ellipse(surf, WHITE, (ix - 2, iy - 9, 4, 8))
    elif key == "shieldgen":    # кольцо щита
        pg.draw.circle(surf, col, (ix, iy), 11, 2)
        pg.draw.circle(surf, col, (ix, iy), 4)
    elif key == "double":      # два параллельных ствола
        pg.draw.line(surf, col, (ix - 4, iy + 10), (ix - 4, iy - 10), 3)
        pg.draw.line(surf, col, (ix + 4, iy + 10), (ix + 4, iy - 10), 3)
        pg.draw.circle(surf, WHITE, (ix - 4, iy + 10), 2)
        pg.draw.circle(surf, WHITE, (ix + 4, iy + 10), 2)
    elif key == "speed":        # двойная стрелка вправо
        for dx in (-5, 4):
            pg.draw.lines(surf, col, False, [(ix - 4 + dx, iy - 8), (ix + 5 + dx, iy), (ix - 4 + dx, iy + 8)], 3)
    elif key == "handson":      # песочные часы
        pg.draw.polygon(surf, col, [(ix - 8, iy - 10), (ix + 8, iy - 10), (ix, iy - 1)])
        pg.draw.polygon(surf, col, [(ix - 8, iy + 10), (ix + 8, iy + 10), (ix, iy + 1)])
    elif key == "magnet":       # подкова магнита
        pg.draw.arc(surf, col, pg.Rect(ix - 9, iy - 13, 18, 20), math.pi, math.tau, 4)
        pg.draw.rect(surf, col, (ix - 11, iy - 4, 4, 11))
        pg.draw.rect(surf, col, (ix + 7, iy - 4, 4, 11))
        pg.draw.rect(surf, WHITE, (ix - 11, iy + 3, 4, 4))
        pg.draw.rect(surf, WHITE, (ix + 7, iy + 3, 4, 4))
    elif key == "overcharge":   # молния
        pg.draw.polygon(surf, col, [(ix + 2, iy - 13), (ix - 7, iy + 1), (ix - 1, iy + 1), (ix - 3, iy + 13), (ix + 7, iy - 2), (ix + 1, iy - 2)])
    elif key == "phoenix":      # пламя
        pg.draw.polygon(surf, col, [(ix, iy - 13), (ix + 7, iy - 2), (ix + 5, iy + 8), (ix, iy + 12), (ix - 5, iy + 8), (ix - 7, iy - 2)])
        pg.draw.polygon(surf, (255, 245, 200), [(ix, iy - 3), (ix + 3, iy + 4), (ix, iy + 9), (ix - 3, iy + 4)])
    elif key == "crit":         # прицел
        pg.draw.circle(surf, col, (ix, iy), 9, 2)
        pg.draw.line(surf, col, (ix - 13, iy), (ix - 5, iy), 2)
        pg.draw.line(surf, col, (ix + 5, iy), (ix + 13, iy), 2)
        pg.draw.line(surf, col, (ix, iy - 13), (ix, iy - 5), 2)
        pg.draw.line(surf, col, (ix, iy + 5), (ix, iy + 13), 2)
        pg.draw.circle(surf, col, (ix, iy), 2)
    # ------------------------------ товары магазина ------------------------------
    elif key == "health":       # сердце
        pg.draw.circle(surf, col, (ix - 5, iy - 3), 6)
        pg.draw.circle(surf, col, (ix + 5, iy - 3), 6)
        pg.draw.polygon(surf, col, [(ix - 10, iy + 1), (ix + 10, iy + 1), (ix, iy + 12)])
        pg.draw.circle(surf, WHITE, (ix - 6, iy - 5), 2)
    elif key == "damage":       # пуля с «плюсом» урона
        pg.draw.ellipse(surf, col, (ix - 8, iy - 6, 12, 18))
        pg.draw.ellipse(surf, WHITE, (ix - 6, iy - 3, 4, 7))
        pg.draw.rect(surf, col, (ix + 2, iy - 9, 9, 3), border_radius=1)
        pg.draw.rect(surf, col, (ix + 5, iy - 12, 3, 9), border_radius=1)
    elif key == "attack":       # круговая стрелка перезарядки
        pg.draw.arc(surf, col, pg.Rect(ix - 9, iy - 8, 18, 18), 0.7, 5.3, 3)
        pg.draw.polygon(surf, col, [(ix + 4, iy - 13), (ix + 12, iy - 6), (ix + 2, iy - 3)])
    elif key == "long_rapid":   # секундомер
        pg.draw.circle(surf, col, (ix, iy + 2), 10, 2)
        pg.draw.rect(surf, col, (ix - 3, iy - 13, 6, 4), border_radius=1)
        pg.draw.line(surf, col, (ix, iy + 2), (ix, iy - 4), 2)
        pg.draw.line(surf, col, (ix, iy + 2), (ix + 5, iy + 4), 2)
    elif key == "long_double":  # время двойной атаки: кольцо и два заряда
        pg.draw.circle(surf, col, (ix, iy), 11, 2)
        for dx, dy in ((-4, -4), (4, 4)):
            pg.draw.circle(surf, col, (ix + dx, iy + dy), 2)
    elif key == "magazine":     # магазин с патронами
        pg.draw.rect(surf, col, (ix - 8, iy - 11, 16, 22), 2, border_radius=3)
        for dy in (-5, 0, 5):
            pg.draw.rect(surf, col, (ix - 4, iy + dy - 2, 8, 4), border_radius=1)
        pg.draw.line(surf, WHITE, (ix + 10, iy - 8), (ix + 4, iy), 2)
        pg.draw.line(surf, WHITE, (ix + 4, iy), (ix + 11, iy + 5), 2)
    elif key == "fast_reload":  # круговая стрелка и молния
        pg.draw.arc(surf, col, pg.Rect(ix - 11, iy - 11, 22, 22), 0.7, 5.3, 2)
        pg.draw.polygon(surf, col, [(ix + 2, iy - 15), (ix + 11, iy - 8), (ix + 2, iy - 4)])
        pg.draw.polygon(surf, WHITE, [(ix + 2, iy - 8), (ix - 4, iy + 1), (ix, iy + 1), (ix - 2, iy + 9), (ix + 5, iy - 1), (ix + 1, iy - 1)])
    elif key == "up_caliber":   # пуля + плюс
        pg.draw.ellipse(surf, col, (ix - 7, iy - 6, 12, 18))
        pg.draw.ellipse(surf, WHITE, (ix - 5, iy - 3, 4, 7))
        pg.draw.rect(surf, col, (ix + 2, iy - 10, 9, 3), border_radius=1)
        pg.draw.rect(surf, col, (ix + 5, iy - 13, 3, 9), border_radius=1)
    elif key == "up_firerate":  # две стрелки вверх
        for dy in (0, 9):
            pg.draw.lines(surf, col, False, [(ix - 8, iy + 3 + dy), (ix, iy - 6 + dy), (ix + 8, iy + 3 + dy)], 3)
    elif key == "up_overcharge":   # молния
        pg.draw.polygon(surf, col, [(ix + 2, iy - 13), (ix - 7, iy + 1), (ix - 1, iy + 1), (ix - 3, iy + 13), (ix + 7, iy - 2), (ix + 1, iy - 2)])
    elif key == "up_shield":    # контур щита
        pts = [(ix, iy - 12), (ix + 10, iy - 8), (ix + 10, iy + 1), (ix, iy + 12), (ix - 10, iy + 1), (ix - 10, iy - 8)]
        pg.draw.polygon(surf, col, pts, 2)
        pg.draw.circle(surf, col, (ix, iy - 1), 3)
    elif key == "act_bomb":     # взрыв-звезда
        pts = []
        for i in range(16):
            ang = -math.pi / 2 + i * math.pi / 8
            rad = 13 if i % 2 == 0 else 6
            pts.append((ix + math.cos(ang) * rad, iy + math.sin(ang) * rad))
        pg.draw.polygon(surf, col, pts)
        pg.draw.circle(surf, WHITE, (ix, iy), 3)
    elif key == "act_stasis":   # снежинка
        for i in range(3):
            ang = i * math.pi / 3 + math.pi / 6
            dx, dy = math.cos(ang) * 12, math.sin(ang) * 12
            pg.draw.line(surf, col, (ix - dx, iy - dy), (ix + dx, iy + dy), 2)
        pg.draw.circle(surf, col, (ix, iy), 3)
    elif key in ("skin_red", "skin_emerald", "skin_gold", "skin_default"):
        # мини-корабль в цветах соответствующего скина
        pal = SKINS.get(key[len("skin_"):], SKINS["default"])
        pg.draw.polygon(surf, pal["wing"], [(ix - 5, iy + 1), (ix - 12, iy + 7), (ix - 11, iy + 11), (ix - 5, iy + 8)])
        pg.draw.polygon(surf, pal["wing"], [(ix + 5, iy + 1), (ix + 12, iy + 7), (ix + 11, iy + 11), (ix + 5, iy + 8)])
        pg.draw.polygon(surf, pal["hull"], [(ix, iy - 12), (ix + 5, iy - 3), (ix + 6, iy + 8), (ix + 4, iy + 11), (ix - 4, iy + 11), (ix - 6, iy + 8), (ix - 5, iy - 3)])
        pg.draw.polygon(surf, pal["shade"], [(ix, iy - 12), (ix + 5, iy - 3), (ix + 6, iy + 8), (ix + 4, iy + 11), (ix, iy + 11)])
        pg.draw.ellipse(surf, pal["cockpit"], (ix - 2, iy - 5, 4, 8))
    elif key == "view_25d":     # перспективная сетка (вид 2.5D)
        pg.draw.polygon(surf, col, [(ix - 12, iy + 10), (ix - 4, iy - 10), (ix + 4, iy - 10), (ix + 12, iy + 10)], 2)
        pg.draw.line(surf, col, (ix - 6, iy - 2), (ix + 6, iy - 2), 2)
        pg.draw.line(surf, col, (ix - 9, iy + 4), (ix + 9, iy + 4), 2)
    # --- удача и астероиды ---
    elif key == "luck_drop":     # клевер-удача (капля с хвостом)
        pg.draw.circle(surf, col, (ix, iy - 3), 8)
        pg.draw.polygon(surf, col, [(ix, iy + 4), (ix + 6, iy + 12), (ix - 6, iy + 12)])
        pg.draw.circle(surf, WHITE, (ix - 3, iy - 5), 2)
    elif key == "luck_rarity":   # звезда-талисман
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rad = 12 if i % 2 == 0 else 5
            pts.append((ix + math.cos(ang) * rad, iy + math.sin(ang) * rad))
        pg.draw.polygon(surf, col, pts)
        pg.draw.circle(surf, WHITE, (ix, iy), 2)
    elif key == "ast_ram":       # астероид + щит игрока
        pg.draw.circle(surf, col, (ix - 3, iy + 1), 9, 2)
        pg.draw.polygon(surf, col, [(ix + 5, iy - 12), (ix + 12, iy - 9), (ix + 12, iy - 3), (ix + 5, iy + 3), (ix - 2, iy - 3), (ix - 2, iy - 9)])
    elif key == "ast_hp":        # треснувший астероид
        pg.draw.circle(surf, col, (ix, iy), 10, 2)
        pg.draw.lines(surf, col, False, [(ix - 4, iy - 9), (ix, iy - 2), (ix - 3, iy + 3), (ix + 2, iy + 9)], 2)
        pg.draw.line(surf, col, (ix, iy - 2), (ix + 7, iy - 5), 2)
    elif key == "ast_shard":     # астероид с осколками
        pg.draw.circle(surf, col, (ix - 1, iy + 1), 7)
        pg.draw.polygon(surf, col, [(ix + 8, iy - 10), (ix + 12, iy - 4), (ix + 6, iy - 5)])
        pg.draw.polygon(surf, col, [(ix - 12, iy - 8), (ix - 8, iy - 11), (ix - 7, iy - 4)])
        pg.draw.polygon(surf, col, [(ix + 2, iy + 10), (ix + 8, iy + 10), (ix + 5, iy + 4)])
    # --- маяки и порталы ---
    elif key == "beacon_radius":   # маяк с волнами наружу
        pg.draw.polygon(surf, col, [(ix, iy - 12), (ix + 6, iy + 2), (ix - 6, iy + 2)])
        pg.draw.circle(surf, col, (ix, iy + 7), 2)
        pg.draw.arc(surf, col, pg.Rect(ix - 12, iy - 2, 24, 16), 0.2, 2.9, 2)
    elif key == "beacon_cd":       # маяк-секундомер
        pg.draw.circle(surf, col, (ix, iy + 1), 10, 2)
        pg.draw.rect(surf, col, (ix - 3, iy - 13, 6, 4), border_radius=1)
        pg.draw.line(surf, col, (ix, iy + 1), (ix, iy - 5), 2)
        pg.draw.line(surf, col, (ix, iy + 1), (ix + 4, iy + 4), 2)
    elif key == "beacon_boss":     # маяк + вспышка по боссу
        pg.draw.polygon(surf, col, [(ix, iy - 13), (ix + 8, iy - 3), (ix + 6, iy + 9), (ix - 6, iy + 9), (ix - 8, iy - 3)])
        pg.draw.circle(surf, WHITE, (ix, iy - 1), 3)
    elif key == "portal_radius":   # портал с расширением
        pg.draw.ellipse(surf, col, (ix - 11, iy - 8, 22, 16), 2)
        pg.draw.ellipse(surf, col, (ix - 6, iy - 4, 12, 8))
    elif key == "portal_invuln":   # щит + портал
        pg.draw.ellipse(surf, col, (ix - 11, iy - 3, 22, 14), 2)
        pg.draw.polygon(surf, col, [(ix, iy - 13), (ix + 6, iy - 10), (ix + 6, iy - 5), (ix, iy - 1), (ix - 6, iy - 5), (ix - 6, iy - 10)])
    elif key == "portal_cd":       # портал с круговой стрелкой
        pg.draw.ellipse(surf, col, (ix - 9, iy - 3, 18, 12), 2)
        pg.draw.arc(surf, col, pg.Rect(ix - 11, iy - 12, 22, 14), 0.2, 4.9, 2)
        pg.draw.polygon(surf, WHITE, [(ix + 8, iy - 11), (ix + 11, iy - 5), (ix + 5, iy - 6)])
    elif isinstance(key, str) and key.startswith("w_"):
        draw_weapon_icon(surf, key[2:], ix, iy, col)


def draw_weapon_icon(surf, wk, ix, iy, col):
    """Маленькая векторная пиктограмма оружия (по ключу из WEAPONS)."""
    if wk == "blaster":          # одна пуля вверх
        pg.draw.line(surf, col, (ix, iy + 10), (ix, iy - 3), 4)
        pg.draw.circle(surf, col, (ix, iy - 8), 4)
        pg.draw.circle(surf, WHITE, (ix - 1, iy - 9), 1)
    elif wk == "scatter":        # веер из четырёх дробинок
        for dx in (-9, -3, 3, 9):
            pg.draw.circle(surf, col, (ix + dx, iy - 7 + abs(dx) // 2), 2)
        pg.draw.line(surf, col, (ix, iy + 10), (ix, iy + 2), 4)
    elif wk == "rapid":          # две пули одна за другой
        pg.draw.line(surf, col, (ix - 4, iy + 10), (ix - 4, iy - 2), 3)
        pg.draw.circle(surf, col, (ix - 4, iy - 7), 3)
        pg.draw.line(surf, col, (ix + 5, iy + 10), (ix + 5, iy + 1), 3)
        pg.draw.circle(surf, col, (ix + 5, iy - 4), 3)
    elif wk == "heavy":          # толстая крупная пуля
        pg.draw.ellipse(surf, col, (ix - 7, iy - 12, 14, 24))
        pg.draw.ellipse(surf, WHITE, (ix - 2, iy - 8, 4, 8))
    elif wk == "plasma":         # пуля с пробивающим шлейфом
        pg.draw.ellipse(surf, col, (ix - 5, iy - 12, 10, 15))
        pg.draw.line(surf, col, (ix, iy + 1), (ix, iy + 11), 4)
        pg.draw.line(surf, WHITE, (ix, iy + 3), (ix, iy + 9), 1)
    elif wk == "rocket":         # ракета
        pg.draw.polygon(surf, col, [(ix, iy - 13), (ix + 6, iy - 2), (ix + 6, iy + 7), (ix - 6, iy + 7), (ix - 6, iy - 2)])
        pg.draw.polygon(surf, WHITE, [(ix, iy - 8), (ix + 3, iy - 2), (ix - 3, iy - 2)])
        pg.draw.line(surf, col, (ix - 4, iy + 9), (ix - 1, iy + 12), 2)
        pg.draw.line(surf, col, (ix + 4, iy + 9), (ix + 1, iy + 12), 2)
    elif wk == "chain":          # молния
        pg.draw.polygon(surf, col, [(ix + 3, iy - 13), (ix - 6, iy), (ix - 1, iy), (ix - 3, iy + 13), (ix + 6, iy - 1), (ix + 1, iy - 1)])
    elif wk == "railgun":        # длинный рельс-луч
        pg.draw.line(surf, col, (ix, iy - 13), (ix, iy + 13), 4)
        pg.draw.line(surf, WHITE, (ix, iy - 10), (ix, iy + 8), 2)
        pg.draw.line(surf, col, (ix - 8, iy + 4), (ix + 8, iy + 4), 3)
    elif wk == "fan":            # веер из пяти лучей
        for ang in (-0.7, -0.35, 0.0, 0.35, 0.7):
            pg.draw.line(surf, col, (ix, iy + 10), (ix + math.sin(ang) * 12, iy + 10 - math.cos(ang) * 16), 2)
        pg.draw.circle(surf, WHITE, (ix, iy + 10), 3)
    elif wk == "annihilator":    # три снаряда
        for dx in (-8, 0, 8):
            pg.draw.polygon(surf, col, [(ix + dx, iy - 10), (ix + dx + 4, iy + 2), (ix + dx - 4, iy + 2)])
            pg.draw.line(surf, col, (ix + dx, iy + 3), (ix + dx, iy + 10), 2)
    elif wk == "blackhole":      # воронка
        pg.draw.circle(surf, col, (ix, iy), 12, 2)
        pg.draw.circle(surf, col, (ix, iy), 7, 2)
        pg.draw.circle(surf, WHITE, (ix, iy), 3)
        pg.draw.arc(surf, col, pg.Rect(ix - 14, iy - 14, 28, 28), 0.4, 2.3, 2)


def get_icon_surface(key, col, size=18):
    """Маленькая иконка навыка/товара: вектор на 32×32, масштаб и кэш по (key, col, size, scale)."""
    st = pg._ss_render
    sc = st.scale if st.scale > 1.0 else 1.0
    ck = (key, tuple(col), int(size), round(sc, 2))
    surf = _icon_cache.get(ck)
    if surf is None:
        big = max(32, int(round(32 * sc)))
        base = pg.Surface((big, big), pg.SRCALPHA)
        old = (st.scale, st.ox, st.oy)
        st.scale, st.ox, st.oy = (sc if big != 32 else 1.0), 0.0, 0.0
        try:
            draw_upgrade_icon(base, key, 16, 16, col)
        finally:
            st.scale, st.ox, st.oy = old
        tgt = max(1, int(round(size * sc)))
        surf = pg.transform.smoothscale(base, (tgt, tgt))
        _icon_cache[ck] = surf
    return surf


# ---------------------------------------------------------------------------
# Псевдо-3D рендер боевого поля (вид боя «2.5D», открывается «Панорамным визором»)
# ---------------------------------------------------------------------------
P3D_HORIZON_Y = 128       # экранная линия горизонта
P3D_TOP_Y = 200           # куда проецируется дальний край поля (логическое y = 0)
P3D_S_MIN = 0.58          # масштаб объектов на дальнем краю (умеренная перспектива)
P3D_POW = 1.20            # степень перспективного сжатия по глубине
P3D_FOG_NEAR = 0.86       # с этого масштаба дымка и ореол дальних не действуют
P3D_FOG_MAX = 0.22        # максимальная примесь дымки у дальнего края
P3D_FOG_TINT = (58, 74, 140)   # цвет дымки для дальних объектов
P3D_FLOOR_STEP = 80.0     # шаг поперечных линий сетки в логических пикселях
P3D_SCROLL_SPEED = 240.0

# Базовые холсты спрайтов врагов: (ширина, высота, cx, cy)
P3D_ENEMY_BOX = {
    "scout": (44, 42, 22, 20),
    "fighter": (56, 48, 28, 24),
    "tank": (84, 56, 42, 28),
    "boss": (200, 114, 100, 66),
    "diver": (58, 58, 29, 29),
    "shield": (76, 76, 38, 38),
    "miner": (64, 64, 32, 32),
    "mine": (44, 44, 22, 22),
    "splitter": (68, 68, 34, 34),
    "repairer": (60, 60, 30, 30),
    "spiral": (60, 60, 30, 30),
    "bay": (60, 52, 30, 26),
    "turret": (56, 56, 28, 28),
    "turret_ult": (60, 60, 30, 30),
    "worm_seg": (64, 64, 32, 32),
}


def p3d_project(x, y):
    """Логические координаты поля (x, y) → экранные (sx, sy, масштаб s)."""
    t = clamp(y / float(HEIGHT), 0.0, 1.0)
    f = t ** P3D_POW
    s = P3D_S_MIN + (1.0 - P3D_S_MIN) * f
    sx = WIDTH * 0.5 + (x - WIDTH * 0.5) * s
    sy = P3D_TOP_Y + (HEIGHT - P3D_TOP_Y) * f
    return sx, sy, s


def p3d_fog_k(s):
    """0 — объект близко и чёток, 1 — объект на дальнем краю (в дымке)."""
    return clamp((P3D_FOG_NEAR - s) / (P3D_FOG_NEAR - P3D_S_MIN), 0.0, 1.0)


def p3d_lerp_color(a, b, k):
    return (int(a[0] + (b[0] - a[0]) * k),
            int(a[1] + (b[1] - a[1]) * k),
            int(a[2] + (b[2] - a[2]) * k))


class _P3DEnemyProxy:
    """Заглушка врага для отрисовки спрайта в буфер (draw_enemy читает только поля)."""

    def __init__(self, kind, x, y, hp=1, max_hp=1, hit_flash=0.0):
        self.kind = kind
        self.x = x
        self.y = y
        self.hp = hp
        self.max_hp = max_hp
        self.hit_flash = hit_flash
        self.spec = ENEMY_SPECS[kind]
        self.r = self.spec["r"]
        self.boss_type = "standard"
        self.enraged = False


class _P3DPowerupProxy:
    """Заглушка бонуса для отрисовки спрайта в буфер."""

    def __init__(self, kind):
        self.kind = kind
        self.x = 30.0
        self.y = 30.0
        self.r = 14
        self.t = 0.0


class Renderer25D:
    """Перспективный рендер боевого поля: наклонная плоскость, горизонт, небо."""

    def __init__(self, game):
        self.g = game
        self.k = max(1.0, float(getattr(game, "k", 1.0)))
        cw, ch = getattr(game, "canvas_size", (max(1, int(round(WIDTH * self.k))), max(1, int(round(HEIGHT * self.k)))))
        self.cx = WIDTH * 0.5
        self.t = 0.0
        self.scroll = 0.0
        self.dust = []
        self.fx_layer = pg.Surface((cw, ch), pg.SRCALPHA)
        self.bg_fx = pg.Surface((cw, ch), pg.SRCALPHA)
        self.grid_layer = pg.Surface((cw, ch), pg.SRCALPHA)
        self.player_surf = pg.Surface((max(1, int(round(84 * self.k))), max(1, int(round(88 * self.k)))), pg.SRCALPHA)
        self.player_cx, self.player_cy = 42, 42
        self._enemy_base = {}
        self._enemy_cache = {}
        self._powerup_base = {}
        self._powerup_cache = {}
        self._halo_cache = {}
        st = pg._ss_render
        old = (st.scale, st.ox, st.oy)
        st.scale, st.ox, st.oy = 1.0, 0.0, 0.0     # кэши строим явно в пикселях холста
        try:
            self.build_background()
            self.build_dust()
            self.build_bg_anim()
        finally:
            st.scale, st.ox, st.oy = old

    # ------------------------------------------------------ фоновые кеши
    def build_background(self):
        kk = self.k
        rng = random.Random(20261227)
        sky_h = P3D_HORIZON_Y + 26
        sky_w, sky_h_nat = max(1, int(round(WIDTH * kk))), max(1, int(round(sky_h * kk)))
        sky = pg.Surface((sky_w, sky_h_nat)).convert()
        top, mid, bot = (3, 5, 18), (12, 12, 42), (58, 48, 122)
        for y in range(sky_h_nat):
            k = y / float(sky_h_nat - 1)
            if k < 0.55:
                c = p3d_lerp_color(top, mid, k / 0.55)
            else:
                c = p3d_lerp_color(mid, bot, (k - 0.55) / 0.45)
            pg.draw.line(sky, c, (0, y), (sky_w, y))

        # туманности — мягкие пятна (размазаны по ширине поля)
        neb = pg.Surface((sky_w, sky_h_nat), pg.SRCALPHA)
        for xr, ny, nr, col in ((0.09, 62, 86, (92, 60, 176)),
                                (0.46, 46, 66, (40, 110, 172)),
                                (0.34, 100, 108, (140, 60, 150))):
            nx = int(round(xr * WIDTH * kk))
            for i in range(7):
                rr = int(nr * (1.0 - i * 0.12) * kk)
                pg.draw.circle(neb, (*col, 7 + i * 2), (nx, int(round(ny * kk))), max(1, rr))
        sky.blit(neb, (0, 0))

        # планета с кольцом у горизонта справа
        px, py, pr = int(round(0.79 * WIDTH * kk)), int(round(74 * kk)), int(round(33 * kk))
        glow = pg.Surface((pr * 6, pr * 6), pg.SRCALPHA)
        for i in range(5):
            pg.draw.circle(glow, (90, 130, 230, 10), (pr * 3, pr * 3), max(1, int(round(pr * (2.6 - i * 0.35)))))
        sky.blit(glow, (px - pr * 3, py - pr * 3))
        pg.draw.circle(sky, (50, 74, 158), (px, py), pr)
        pg.draw.circle(sky, (84, 114, 204), (px - int(round(6 * kk)), py - int(round(7 * kk))), max(1, pr - int(round(8 * kk))))
        pg.draw.circle(sky, (132, 162, 240), (px - int(round(12 * kk)), py - int(round(14 * kk))), max(1, pr - int(round(21 * kk))))
        pg.draw.ellipse(sky, (156, 176, 246), pg.Rect(px - pr - int(round(16 * kk)), py - int(round(9 * kk)), (pr + int(round(16 * kk))) * 2, max(1, int(round(18 * kk)))), max(1, int(round(2 * kk))))
        self.sky_cache = sky

        # мерцающие звёзды неба
        self.sky_stars = []
        for _ in range(84):
            sx = rng.uniform(4, WIDTH - 4)
            sy = rng.uniform(4, P3D_HORIZON_Y - 8)
            r = rng.choice((1, 1, 1, 2))
            b = rng.uniform(120, 255)
            self.sky_stars.append([sx, sy, r, b, rng.uniform(0, math.tau), rng.uniform(0.6, 2.4)])

        # пол: градиент + блик горизонта + засветка у точки схода
        fh = HEIGHT - P3D_HORIZON_Y
        floor = pg.Surface((sky_w, max(1, int(round(fh * kk))))).convert()
        ftop, fbot = (18, 16, 46), (5, 7, 20)
        for y in range(floor.get_height()):
            k = y / float(floor.get_height() - 1)
            pg.draw.line(floor, p3d_lerp_color(ftop, fbot, k ** 0.7), (0, y), (sky_w, y))
        halo = pg.Surface((sky_w, max(1, int(round(110 * kk)))), pg.SRCALPHA)
        for i in range(7):
            wdt = int(round((360 - i * 44) * kk))
            pg.draw.ellipse(halo, (110, 150, 255, 9 + i * 3), (int(round(self.cx * kk)) - wdt // 2, int(round((-40 + i * 6) * kk)), wdt, max(1, int(round((86 - i * 4) * kk)))))
        floor.blit(halo, (0, 0))
        pg.draw.line(floor, (122, 162, 250), (0, 0), (sky_w, 0))
        pg.draw.line(floor, (72, 102, 192), (0, max(1, int(round(1 * kk)))), (sky_w, max(1, int(round(1 * kk)))))
        self.floor_cache = floor

        # дымка на стыке горизонта и дальнего края сетки
        band_h = 128
        band = pg.Surface((sky_w, max(1, int(round(band_h * kk)))), pg.SRCALPHA)
        for y in range(band.get_height()):
            a = int(118 * (1.0 - y / float(band.get_height())) ** 1.6)
            pg.draw.line(band, (24, 24, 62, a), (0, y), (sky_w, y))
        self.fog_band = band
        # фоновые кэши уже в разрешении холста
        self.sky_disp = sky
        self.floor_disp = floor
        self.fog_disp = band

    def build_dust(self):
        """«Пыль» на плоскости пола — летит к камере, даёт ощущение движения."""
        self.dust = []
        for _ in range(46):
            self.dust.append([random.uniform(10, WIDTH - 10), random.uniform(0, 860), random.uniform(240, 420)])

    def build_bg_anim(self):
        """Состояние анимаций фона: падающие звёзды, аврора, кристаллы по краям."""
        self.shooting_stars = []
        self._shoot_t = 0.6
        self.aurora_ph = random.uniform(0.0, math.tau)
        self.side_crystals = []
        for _ in range(10):
            side = random.choice(("l", "r"))
            self.side_crystals.append({
                "side": side,
                "y": random.uniform(0.0, 900.0),
                "speed": random.uniform(18.0, 46.0),
                "r": random.uniform(2.0, 4.5),
                "ph": random.uniform(0.0, math.tau),
                "col": random.choice([(120, 200, 255), (150, 130, 255), (110, 240, 200)]),
            })
        self._edge_flow = 0.0

    def tick(self, dt, slow=1.0):
        self.t += dt
        self.scroll += P3D_SCROLL_SPEED * dt * slow
        self._edge_flow += dt * slow
        for d in self.dust:
            d[1] += d[2] * dt * slow
            if d[1] > 860.0:
                d[1] = random.uniform(0.0, 24.0)
                d[0] = random.uniform(10.0, WIDTH - 10.0)
        # падающие звёзды в небе
        self._shoot_t -= dt * slow
        if self._shoot_t <= 0.0 and len(self.shooting_stars) < 3:
            sx = random.uniform(WIDTH * 0.12, WIDTH * 0.88)
            sy = random.uniform(6.0, 92.0)
            vx = random.uniform(150.0, 280.0) * random.choice((-1.0, 1.0))
            self.shooting_stars.append({"x": sx, "y": sy, "vx": vx, "vy": random.uniform(85.0, 150.0),
                                        "life": 1.0, "len": random.uniform(22.0, 46.0)})
            self._shoot_t = random.uniform(1.1, 3.4)
        for st in self.shooting_stars:
            st["x"] += st["vx"] * dt * slow
            st["y"] += st["vy"] * dt * slow
            st["life"] -= dt * slow / 0.95
        self.shooting_stars = [s for s in self.shooting_stars if s["life"] > 0.0 and s["x"] > -80.0 and s["x"] < WIDTH + 80.0]
        # кристаллы по бокам — медленно всплывают
        for c in self.side_crystals:
            c["y"] -= c["speed"] * dt * slow
            if c["y"] < -40.0:
                c["y"] = 900.0 + random.uniform(0.0, 120.0)
                c["side"] = random.choice(("l", "r"))
                c["r"] = random.uniform(2.0, 4.5)
                c["ph"] = random.uniform(0.0, math.tau)
                c["col"] = random.choice([(120, 200, 255), (150, 130, 255), (110, 240, 200)])

    # --------------------------------------------------- спрайты с масштабом
    @staticmethod
    def apply_fog_tint(surf, s):
        """Лёгкая синеватая примесь к цвету для дальних объектов (глубина)."""
        k = p3d_fog_k(s) * P3D_FOG_MAX
        if k > 0.01:
            tint = pg.Surface(surf.get_size())
            tint.fill((int(P3D_FOG_TINT[0] * k), int(P3D_FOG_TINT[1] * k), int(P3D_FOG_TINT[2] * k)))
            surf.blit(tint, (0, 0), special_flags=pg.BLEND_RGB_ADD)
        return surf

    def halo_surf(self, radius):
        """Мягкий круглый ореол-подсветка для дальних врагов (кешируется, в масштабе холста)."""
        r = max(4, int(round(radius / 2.0)) * 2)
        surf = self._halo_cache.get(r)
        if surf is None:
            rr0 = int(round(r * self.k))
            surf = pg.Surface((rr0 * 2, rr0 * 2), pg.SRCALPHA)
            st = pg._ss_render
            old = (st.scale, st.ox, st.oy)
            st.scale, st.ox, st.oy = 1.0, 0.0, 0.0
            try:
                for i in range(5):
                    rr = max(1, int(round(rr0 * (1.0 - i * 0.17))))
                    pg.draw.circle(surf, (110, 170, 255, 14 + i * 9), (rr0, rr0), rr)
            finally:
                st.scale, st.ox, st.oy = old
            if len(self._halo_cache) > 200:
                self._halo_cache.clear()
            self._halo_cache[r] = surf
        return surf

    def enemy_base(self, kind, flash):
        key = (kind, bool(flash))
        surf = self._enemy_base.get(key)
        if surf is None:
            bw, bh, cx, cy = P3D_ENEMY_BOX[kind]
            surf = pg.Surface((max(1, int(round(bw * self.k))), max(1, int(round(bh * self.k)))), pg.SRCALPHA)
            st = pg._ss_render
            old = (st.scale, st.ox, st.oy)
            st.scale, st.ox, st.oy = self.k, 0.0, 0.0
            try:
                draw_enemy(surf, _P3DEnemyProxy(kind, cx, cy, hit_flash=1.0 if flash else 0.0))
            finally:
                st.scale, st.ox, st.oy = old
            self._enemy_base[key] = surf
        return surf

    def enemy_scaled(self, kind, flash, scale):
        q = int(round(max(0.2, min(1.2, scale)) * 100))
        key = (kind, bool(flash), q)
        surf = self._enemy_cache.get(key)
        if surf is None:
            base = self.enemy_base(kind, flash)
            bw, bh = base.get_size()
            surf = pg.transform.smoothscale(base, (max(1, bw * q // 100), max(1, bh * q // 100)))
            self.apply_fog_tint(surf, q / 100.0)
            if len(self._enemy_cache) > 600:
                self._enemy_cache.clear()
            self._enemy_cache[key] = surf
        return surf, q / 100.0

    def powerup_base(self, kind):
        surf = self._powerup_base.get(kind)
        if surf is None:
            surf = pg.Surface((max(1, int(round(60 * self.k))), max(1, int(round(60 * self.k)))), pg.SRCALPHA)
            st = pg._ss_render
            old = (st.scale, st.ox, st.oy)
            st.scale, st.ox, st.oy = self.k, 0.0, 0.0
            try:
                draw_powerup(surf, _P3DPowerupProxy(kind))
            finally:
                st.scale, st.ox, st.oy = old
            self._powerup_base[kind] = surf
        return surf

    def powerup_scaled(self, kind, scale):
        q = int(round(max(0.2, min(1.2, scale)) * 100))
        key = (kind, q)
        surf = self._powerup_cache.get(key)
        if surf is None:
            base = self.powerup_base(kind)
            bw, _ = base.get_size()
            surf = pg.transform.smoothscale(base, (max(1, bw * q // 100), max(1, bw * q // 100)))
            self._powerup_cache[key] = surf
        return surf, q / 100.0

    # ------------------------------------------------ отрисовка боевого поля
    def draw(self):
        g = self.g
        w = g.world
        t = self.t

        # небо и пол (кешированные градиенты с планетой и бликом горизонта)
        kk = self.k
        w.blit(self.sky_disp, (0, 0))
        w.blit(self.floor_disp, (0, int(round(P3D_HORIZON_Y * kk))))
        # мерцающие звёзды неба
        for (sx, sy, r, b, ph, sp) in self.sky_stars:
            k = 0.55 + 0.45 * math.sin(ph + t * sp)
            col = (int(b * k), int(b * k), min(255, int((b + 30) * k)))
            pg.draw.circle(w, col, (int(sx), int(sy)), r)

        # авроры-полосы над горизонтом + падающие звёзды — на слое фона со свечением
        bg = self.bg_fx
        bg.fill((0, 0, 0, 0))
        for i in range(2):
            ph = self.aurora_ph + i * 2.1
            base_y = int(round((30 + 24 * i) * kk)) + int(math.sin(t * 0.55 + ph) * 6 * kk)
            col_rgb = (86, 220, 190) if i == 0 else (150, 130, 255)
            for x in range(0, w.get_width(), 7):
                a = int(((22 if i == 0 else 18) + 10 * math.sin(x * 0.016 + t * (0.85 + 0.3 * i) + ph)))
                if a <= 0:
                    continue
                y = base_y + int(math.sin(x * 0.012 + t * 0.5 + ph) * 11 * kk)
                pg.draw.line(bg, (*col_rgb, a), (x, y), (x + 7, y + int(math.sin((x + 7) * 0.012 + t * 0.5 + ph) * 11 * kk) - int(math.sin(x * 0.012 + t * 0.5 + ph) * 11 * kk)), max(2, int(4 * kk)))

        # падающие звёзды — штрихи, летящие по небу
        for st in self.shooting_stars:
            k = clamp(st["life"], 0.0, 1.0)
            tx = st["x"] - st["vx"] * 0.11
            ty = st["y"] - st["vy"] * 0.11
            a = int(235 * k)
            pg.draw.line(bg, (200, 224, 255, a), (int(tx), int(ty)), (int(st["x"]), int(st["y"])), max(2, int(2 * kk)))
            pg.draw.circle(bg, (235, 246, 255, a), (int(st["x"]), int(st["y"])), max(2, int(2 * kk)))

        # перспективная сетка пола
        grid = self.grid_layer
        grid.fill((0, 0, 0, 0))
        off = self.scroll % P3D_FLOOR_STEP
        for k in range(0, 11):
            ylog = k * P3D_FLOOR_STEP + off
            if ylog > 800.0:
                continue
            _, sy, s = p3d_project(self.cx, ylog)
            a = int(26 + 82 * clamp(ylog / 760.0, 0.0, 1.0))
            pg.draw.line(grid, (66, 128, 222, a), (int(self.cx - self.cx * s), int(sy)),
                         (int(self.cx + self.cx * s), int(sy)), 1)
        for i in range(0, 8):
            xl = WIDTH * (i / 7.0)
            x1, y1, _ = p3d_project(xl, 0.0)
            x2, y2, _ = p3d_project(xl, HEIGHT)
            pg.draw.line(grid, (58, 106, 188, 62), (int(x1), int(y1)), (int(x2), int(y2)), 1)
        w.blit(grid, (0, 0))
        w.blit(self.fog_disp, (0, int(round((P3D_HORIZON_Y - 6) * kk))))

        # боковые кромки trapezoid — светящиеся полосы с бегущей нитью света
        tt = self.t
        for side in (0.0, 1.0):
            x0, y0, _ = p3d_project(side * WIDTH, 0.0)
            x1, y1, _ = p3d_project(side * WIDTH, HEIGHT)
            glow = 0.5 + 0.5 * math.sin(tt * 2.4 + side * 2.0)
            col = (int(96 + 40 * glow), int(160 + 70 * glow), 255)
            pg.draw.line(bg, (40, 70, 120, 150), (x0, y0), (x1, y1), max(2, int(5 * self.k * 0.8)))
            pg.draw.line(bg, (*col, 200), (x0, y0), (x1, y1), max(1, int(2 * self.k * 0.6)))
            flow = (tt * 0.55 + side * 0.5) % 1.0
            fx_y = y0 + (y1 - y0) * flow
            fx_x = x0 + (x1 - x0) * flow
            pg.draw.line(bg, (220, 240, 255, 220), (fx_x - 8, fx_y), (fx_x + 8, fx_y), max(2, int(3 * self.k * 0.6)))
            pg.draw.circle(bg, (235, 245, 255, 220), (int(fx_x), int(fx_y)), max(2, int(3 * self.k * 0.6)))

        # угловые маяки внизу по бокам — пульсирующие точки
        for side, sx in ((0.0, 0.0), (1.0, 1.0)):
            cxp, cyp, _ = p3d_project(side * WIDTH, HEIGHT * 0.94)
            a = 0.5 + 0.5 * math.sin(tt * 3.1 + side * 1.7)
            pg.draw.circle(bg, (int(120 + 100 * a), int(150 + 60 * a), 255, int(70 + 140 * a)), (int(cxp), int(cyp)), max(2.0, 8.0 * self.k * 0.4))
            pg.draw.circle(bg, (225, 240, 255, int(90 + 130 * a)), (int(cxp), int(cyp)), max(1.0, 3.0 * self.k * 0.4))

        # кристаллы по бокам — медленно всплывают вдоль кромок
        for c in self.side_crystals:
            cy = c["y"]
            if cy < 6.0:
                continue
            xleft, ytop, s = p3d_project(WIDTH * (0.035 if c["side"] == "l" else 0.965), cy)
            pulse = 0.45 + 0.55 * math.sin(tt * 2.2 + c["ph"])
            pulse = clamp(pulse, 0.0, 1.0)
            a = int(60 + 130 * pulse)
            pg.draw.circle(bg, (*c["col"], a), (xleft, ytop), max(1.0, c["r"] * s * 2.4))
            pg.draw.circle(bg, (230, 242, 255, int(120 * pulse)), (xleft, ytop), max(1.0, c["r"] * s * 0.9))

        # далее сливаем слой фона поверх неба и сетки
        w.blit(bg, (0, 0))

        # воронки «Чёрной дыры» — лежат на плоскости пола под остальными объектами
        for bh in g.blackholes:
            self.draw_blackhole_item(w, bh)

        fx = self.fx_layer
        fx.fill((0, 0, 0, 0))

        # «пыль» на полу — штрихи, летящие к камере
        for (dx, dyl, dsp) in self.dust:
            if dyl < 6.0:
                continue
            x1, y1, s1 = p3d_project(dx, dyl)
            x2, y2, _ = p3d_project(dx, max(0.0, dyl - dsp * 0.05))
            a = int(30 + 120 * clamp(dyl / 760.0, 0.0, 1.0))
            pg.draw.line(fx, (130, 200, 255, a), (int(x1), int(y1)), (int(x2), int(y2)), max(1, int(2 * s1)))

        # собираем объекты и рисуем от дальних к ближним (по логическому y)
        items = []
        for e in g.enemies:
            items.append((e.y, 0, e))
        for pu in g.powerups:
            items.append((pu.y, 1, pu))
        for c in g.coins:
            items.append((c.y, 2, c))
        for b in g.p_bullets:
            items.append((b.y, 3, b))
        for b in g.e_bullets:
            items.append((b.y, 3, b))
        for ft in g.floats:
            items.append((ft.y, 4, ft))
        p = g.player
        if p.alive:
            items.append((p.y, 5, p))
        for pt in g.particles:
            items.append((pt.y, 6, pt))
        items.sort(key=lambda it: (it[0], it[1]))
        for _, kind, obj in items:
            if kind == 0:
                self.draw_enemy_item(w, obj)
            elif kind == 1:
                self.draw_powerup_item(w, obj)
            elif kind == 2:
                self.draw_coin_item(w, obj)
            elif kind == 3:
                self.draw_bullet_item(w, fx, obj)
            elif kind == 4:
                self.draw_float_item(w, obj)
            elif kind == 5:
                self.draw_player_item(w, fx, obj)
            else:
                self.draw_particle_item(fx, obj)

        w.blit(fx, (0, 0))
        # вспышки выстрелов у носа корабля
        for m in getattr(g, "muzzle_fx", []):
            mx, my, ms = p3d_project(m["x"], m["y"])
            draw_muzzle_style(w, mx, my, m["key"], clamp(m["t"] / m["dur"], 0.0, 1.0), ms)
        self.draw_interactives()

    def draw_blackhole_item(self, w, bh):
        """Воронка «Чёрной дыры» на плоскости пола: пульсирующие кольца, закрученные дуги и ядро."""
        sx, sy, s = p3d_project(bh["x"], bh["y"])
        k = clamp(bh["t"] / BLACKHOLE_DUR, 0.0, 1.0)
        r = bh["r"] * 0.55 * (0.65 + 0.35 * k) * s
        sq = 0.55  # сжатие эллипса: воронка лежит на полу
        cx, cy = int(sx), int(sy)
        ang = self.t * 5.0
        pul = 0.5 + 0.5 * math.sin(self.t * 9.0)
        wd = max(1, int(round(2 * s)))
        for i, m in enumerate((1.15, 0.8, 0.45)):
            rr = max(2.0, r * m * (1.0 + 0.04 * pul * (1 if i == 0 else -1)))
            col = (70 + 30 * i, 40 + 20 * i, 130 + 40 * i)
            pg.draw.ellipse(w, col, (cx - rr, cy - rr * sq, rr * 2, rr * sq * 2), wd)
            # закрученные дуги по кольцу — вращаются вокруг воронки
            a0 = ang * (1.0 + 0.35 * i) + i * 1.3
            pg.draw.arc(w, (190, 140, 255), (cx - rr, cy - rr * sq, rr * 2, rr * sq * 2), a0, a0 + 1.2, wd)
        core = max(2.0, r * 0.32)
        pg.draw.ellipse(w, (8, 4, 18), (cx - core, cy - core * sq, core * 2, core * sq * 2))
        for i in range(3):
            a = ang + i * math.tau / 3.0
            px = cx + math.cos(a) * r * 0.62
            py = cy + math.sin(a) * r * 0.62 * sq
            pg.draw.circle(w, (190, 140, 255), (int(px), int(py)), max(1, int(round(2 * s))))

    def draw_interactives(self):
        """Маяки, порталы, ячейки, астероиды и волны импульса — те же спрайты, что в 2D, на перспективной плоскости."""
        g = self.g
        w = g.world
        t = g.time
        for bc in g.beacons:
            sx, sy, s = p3d_project(bc["x"], bc["y"])
            ready = bc["cd"] <= 0
            pul = 0.5 + 0.5 * math.sin(t * 4.0)
            base = (255, 200, 90) if ready else (100, 114, 142)
            r_bg = max(4.0, 26.0 * s)
            pg.draw.circle(w, (52, 42, 20) if ready else (22, 28, 46), (sx, sy), r_bg)
            pg.draw.circle(w, base if ready else (70, 84, 112), (sx, sy), max(3.0, (24.0 + 4.0 * pul) * s), max(1, int(round(2 * s))))
            pg.draw.polygon(w, base, [(sx, sy - 13 * s), (sx + 11 * s, sy), (sx, sy + 13 * s), (sx - 11 * s, sy)])
            pg.draw.polygon(w, (20, 22, 40), [(sx, sy - 6 * s), (sx + 5 * s, sy), (sx, sy + 6 * s), (sx - 5 * s, sy)])
            lbl = "МАЯК" if ready else f"МАЯК {int(math.ceil(bc['cd']))} с"
            draw_text(w, lbl, max(8, int(round(11 * s))), base if ready else (110, 124, 150),
                      (sx, sy + 24 * s), anchor="midtop")
        for pt in g.portals:
            sx, sy, s = p3d_project(pt["x"], pt["y"])
            pul = 0.5 + 0.5 * math.sin(t * 3.0 + pt["vph"])
            pg.draw.ellipse(w, (30, 20, 62), (sx - 24 * s, sy - 42 * s, 48 * s, 84 * s))
            pg.draw.ellipse(w, (150, 96, 235), (sx - 22 * s, sy - 40 * s, 44 * s, 80 * s), max(1, int(round(2 * s))))
            for j in range(3):
                a0 = t * 3.4 + pt["vph"] + j * math.tau / 3.0
                rr = (15.0 + 3.0 * j + 2.0 * pul) * s
                pg.draw.arc(w, (120, 220, 255) if j % 2 else (200, 140, 255),
                            (sx - rr, sy - rr * 1.7, rr * 2, rr * 3.4), a0, a0 + 1.5, max(1, int(round(2 * s))))
            core = int((4.0 + 3.0 * pul) * s)
            pg.draw.ellipse(w, (190, 140, 255), (sx - core / 2.0, sy - core, core, core * 2))
            draw_text(w, "ПОРТАЛ", max(8, int(round(10 * s))), (160, 140, 215),
                      (sx, sy + 48 * s), anchor="midtop")
        for cl in g.cells:
            sx, sy, s = p3d_project(cl["x"], cl["y"])
            pul = 0.5 + 0.5 * math.sin(cl["t"] * 5.0)
            pg.draw.circle(w, (24, 62, 46), (sx, sy), max(3.0, 15.0 * s))
            pg.draw.circle(w, (110, 240, 150), (sx, sy), max(2.0, (13.0 + 2.0 * pul) * s), max(1, int(round(2 * s))))
            pg.draw.rect(w, (110, 240, 150), (sx - 2 * s, sy - 6 * s, max(1, 4 * s), max(1, 12 * s)))
            pg.draw.rect(w, (110, 240, 150), (sx - 6 * s, sy - 2 * s, max(1, 12 * s), max(1, 4 * s)))
        for a in g.asteroids:
            sx, sy, s = p3d_project(a["x"], a["y"])
            cs, sn = math.cos(a["rot"]), math.sin(a["rot"])
            pts = [(sx + (cs * vx - sn * vy) * s, sy + (sn * vx + cs * vy) * s) for vx, vy in a["verts"]]
            acol = (232, 222, 210) if a["flash"] > 0 else (126, 116, 130)
            pg.draw.polygon(w, acol, pts)
            pg.draw.polygon(w, (80, 72, 90), pts, max(1, int(round(2 * s))))
            cr = max(2, int(a["r"] * 0.26 * s))
            pg.draw.circle(w, (98, 90, 106), (sx - a["r"] * 0.24 * s, sy - a["r"] * 0.14 * s), cr)
            pg.draw.circle(w, (98, 90, 106), (sx + a["r"] * 0.28 * s, sy + a["r"] * 0.24 * s), max(2, int(cr * 0.7)))
            if a["hp"] < a["max_hp"]:
                bw = int(a["r"] * 1.6 * s)
                abx = sx - bw / 2.0
                aby = sy - a["r"] * s - 11 * s
                pg.draw.rect(w, (28, 32, 50), (abx - 1, aby - 1, bw + 2, max(1, 5 * s)), border_radius=2)
                if a["hp"] > 0:
                    pg.draw.rect(w, (205, 192, 160), (abx, aby, max(1, int(bw * a["hp"] / a["max_hp"])), max(1, 3 * s)), border_radius=2)
        for sw in g.shockwaves:
            sx, sy, s = p3d_project(sw[0], sw[1])
            kk = clamp(sw[4] / sw[5], 0.0, 1.0)
            col = (int(255 * (0.45 + 0.55 * kk)), int(215 * (0.45 + 0.55 * kk)), int(110 * (0.45 + 0.55 * kk)))
            pg.draw.ellipse(w, col, (sx - sw[2] * s, sy - sw[2] * s * 0.55, sw[2] * 2 * s, sw[2] * 1.1 * s), max(1, int(round(3 * s))))
        for fx in g.portal_fx:
            sx, sy, s = p3d_project(fx[0], fx[1])
            kk = clamp(fx[2] / fx[3], 0.0, 1.0)
            rr = (10.0 + (1.0 - kk) * 46.0) * s
            col = (int(150 + 80 * kk), int(90 + 120 * kk), 255)
            pg.draw.ellipse(w, col, (sx - rr * 0.62, sy - rr, max(2, rr * 1.24), rr * 2), max(1, int(round(2 * s))))
            pg.draw.ellipse(w, (120, 220, 255), (sx - rr * 0.36, sy - rr * 0.62, max(2, rr * 0.72), rr * 1.24), max(1, int(round(2 * s))))
        # кольцо призрака после переноса порталом (иммунитет)
        p = g.player
        if p is not None and p.alive and getattr(p, "portal_invuln", 0.0) > 0:
            sx, sy, s = p3d_project(p.x, p.y)
            pul = 0.5 + 0.5 * math.sin(t * 14.0)
            pg.draw.ellipse(w, (170, 130, 255), (sx - (28.0 + 3 * pul) * s, sy - (28.0 + 3 * pul) * s, (28.0 + 3 * pul) * 2 * s, (28.0 + 3 * pul) * 2 * s), max(1, int(round(2 * s))))
            pg.draw.ellipse(w, (120, 220, 255), (sx - (22.0 + 2 * pul) * s, sy - (22.0 + 2 * pul) * s, (22.0 + 2 * pul) * 2 * s, (22.0 + 2 * pul) * 2 * s), max(1, int(round(1 * s))))

    def draw_enemy_item(self, w, e):
        sx, sy, s = p3d_project(e.x, e.y)
        flash = e.hit_flash > 0
        bw, bh, cx, cy = P3D_ENEMY_BOX[e.kind]
        kk = self.k
        # ореол-подсветка у дальних врагов: выделяет их на тёмном полу
        kf = p3d_fog_k(s)
        if kf > 0.12:
            rad = e.r * 2.2 * s
            halo = self.halo_surf(rad)
            halo.set_alpha(int(70 + 185 * kf))
            w.blit(halo, (int(round(sx * kk - halo.get_width() / 2.0)),
                          int(round(sy * kk - halo.get_height() / 2.0))))
        if e.kind == "boss":
            # у босса динамическая полоса здоровья, поэтому спрайт собирается каждый кадр
            base = pg.Surface((max(1, int(round(bw * kk))), max(1, int(round(bh * kk)))), pg.SRCALPHA)
            st = pg._ss_render
            old = (st.scale, st.ox, st.oy)
            st.scale, st.ox, st.oy = kk, 0.0, 0.0
            try:
                proxy = _P3DEnemyProxy("boss", cx, cy, hp=max(0.0, e.hp), max_hp=e.max_hp,
                                       hit_flash=1.0 if flash else 0.0)
                proxy.boss_type = getattr(e, "boss_type", "standard")
                proxy.enraged = bool(getattr(e, "enraged", False))
                draw_enemy(base, proxy)
            finally:
                st.scale, st.ox, st.oy = old
            f = max(0.2, min(1.2, s))
            surf = pg.transform.smoothscale(base, (max(1, int(bw * kk * f)), max(1, int(bh * kk * f))))
            self.apply_fog_tint(surf, s)
        else:
            surf, f = self.enemy_scaled(e.kind, flash, s)
        w.blit(surf, (int(round((sx - cx * f) * kk)), int(round((sy - cy * f) * kk))))

    def draw_powerup_item(self, w, pu):
        sx, sy, s = p3d_project(pu.x, pu.y)
        surf, f = self.powerup_scaled(pu.kind, s)
        w.blit(surf, (int(round((sx - 30 * f) * self.k)), int(round((sy - 30 * f) * self.k))))

    def draw_coin_item(self, w, c):
        sx, sy, s = p3d_project(c.x, c.y)
        ww = max(2, int(abs(math.cos(c.t * 6.0)) * 8.0) + 2)
        hh = int(round(9.0 * s))
        ww = max(1, int(round(ww * s)))
        x, y = int(sx), int(sy)
        pg.draw.ellipse(w, (122, 86, 12), (x - ww - 1, y - hh - 2, (ww + 1) * 2, (hh + 2) * 2))
        pg.draw.ellipse(w, (255, 206, 60), (x - ww, y - hh, ww * 2, hh * 2))
        if ww >= 5:
            pg.draw.ellipse(w, (255, 240, 170), (x - ww // 2, y - hh // 2, max(2, ww // 2), max(2, int(6 * s))))

    def draw_bullet_item(self, w, fx, b):
        sx, sy, s = p3d_project(b.x, b.y)
        r = b.r * s
        if b.friendly:
            tx, ty, _ = p3d_project(b.x - b.vx * 0.030, b.y - b.vy * 0.030)
            draw_bullet_style(w, sx, sy, tx, ty, b.color, b.r, getattr(b, "style", None), sc=s)
            pg.draw.circle(fx, (*b.color, 55), (int(sx), int(sy)), max(3, int(r * 3.0)))
        else:
            rr = max(1, int(round(r)))
            pg.draw.circle(w, b.color, (int(sx), int(sy)), rr)
            if rr >= 3:
                pg.draw.circle(w, WHITE, (int(sx), int(sy)), rr - 2)
            pg.draw.circle(fx, (*b.color, 60), (int(sx), int(sy)), max(3, int(r * 2.4)))

    def draw_float_item(self, w, ft):
        sx, sy, s = p3d_project(ft.x, ft.y)
        k = clamp(ft.life / ft.max_life, 0.0, 1.0)
        fsize = max(11, int(round(ft.size * (0.62 + 0.38 * s))))
        draw_text(w, ft.text, fsize, ft.color, (sx, max(12.0, sy)), anchor="center",
                  alpha=int(255 * clamp(k * 1.8, 0.0, 1.0)))

    def draw_particle_item(self, fx, pt):
        sx, sy, s = p3d_project(pt.x, pt.y)
        k = clamp(pt.life / pt.max_life, 0.0, 1.0)
        size = max(1, int(pt.size * (0.35 + 0.65 * k) * (0.55 + 0.45 * s)))
        col = tuple(int(c * (0.25 + 0.75 * k)) for c in pt.color)
        pg.draw.circle(fx, (*col, int(255 * clamp(k * 1.4, 0.0, 1.0))), (int(sx), int(sy)), size)

    def draw_player_item(self, w, fx, p):
        if p.invuln > 0 and int(p.invuln * 12) % 2 == 1:
            return
        sx, sy, s = p3d_project(p.x, p.y + getattr(p, "recoil", 0.0))
        # свет двигателя на «полу» под кораблём
        k = 0.75 + 0.25 * math.sin(self.t * 23.0)
        gx, gy = int(sx), int(sy + 26 * s)
        pg.draw.circle(fx, (255, 140, 60, int(22 * k)), (gx, gy), max(4, int(36 * s)))
        pg.draw.circle(fx, (255, 170, 90, int(40 * k)), (gx, gy), max(3, int(20 * s)))
        pg.draw.circle(fx, (255, 230, 150, int(70 * k)), (gx, gy), max(2, int(9 * s)))
        pal = SKINS.get(p.skin, SKINS["default"])
        base = self.player_surf
        base.fill((0, 0, 0, 0))
        st = pg._ss_render
        old = (st.scale, st.ox, st.oy)
        st.scale, st.ox, st.oy = self.k, 0.0, 0.0
        try:
            draw_player_ship(base, self.player_cx, self.player_cy, self.t, p.shield > 0, pal)
        finally:
            st.scale, st.ox, st.oy = old
        f = max(0.25, min(1.1, s))
        surf = pg.transform.smoothscale(
            base, (max(1, int(base.get_width() * f)), max(1, int(base.get_height() * f))))
        w.blit(surf, (int(round((sx - self.player_cx * f) * self.k)),
                      int(round((sy - self.player_cy * f) * self.k))))


# ---------------------------------------------------------------------------
# Игра
# ---------------------------------------------------------------------------
class Game:
    MAX_ABILITY_CD = {"bomb": 30.0, "stasis": 40.0}
    STASIS_TIME = 4.0

    def __init__(self):
        pg.mixer.pre_init(44100, -16, 2, 512)
        pg.init()
        pg.display.set_caption("Звёздный патруль")
        self.window = pg.display.set_mode(WIN_DEFAULT, pg.RESIZABLE)
        self.clock = pg.time.Clock()
        self.set_icon()

        self.sfx = Sfx()
        self.starfield = Starfield()
        self.save = load_save()
        self.profiles = self.save["profiles"]
        self.save_index = self.save["active"]
        self.profile = self.profiles[self.save_index]
        self.settings = self.save["settings"]
        self.sfx.volume = self.settings.get("volume", 1.0)
        self.highscore = self.profile.get("highscore", 0)

        # окно, широкое поле и нативный рендер
        self.W = WIDTH
        self.k = 1.0
        self.scale = 1.0
        self.off = (0, 0)
        self.target_size = WIN_DEFAULT
        self.canvas_size = (WIDTH, HEIGHT)
        self.mouse_pos = (0, 0)
        self.pad = GamepadInput()   # геймпад (если подключён) — опрос каждый кадр
        self._ov_cache = {}
        self.fullscreen = bool(self.settings.get("fullscreen", True))
        if self.fullscreen:
            try:
                self.window = pg.display.set_mode(desktop_size(), pg.NOFRAME)
                place_window_fullscreen()
            except pg.error:
                self.fullscreen = False
        self.player = None
        self.enemies = []
        self.beacons = []
        self.portals = []
        self.asteroids = []
        self.cells = []
        self.shockwaves = []
        self.blackholes = []
        self.bolts = []
        self.muzzle_fx = []
        self.portal_fx = []
        self.portal_lock = 0.0
        # эффекты способностей и боссов, паралич, уведомления
        self.fx_rings = []          # кольца эффектов: [x, y, r0, r1, t, dur, color, width]
        self.fx_flash_t = 0.0
        self.fx_flash_dur = 0.4
        self.fx_flash_col = (255, 240, 180)
        self.paralysis_t = 0.0      # паралич от луча стазиса «Лучевого стража»
        self.toast_msg = ""
        self.toast_t = 0.0
        self._boss_bag = []         # сумка типов боссов: все по разу, подряд не повторяются
        self._last_boss_type = None
        self.ast_spawn_t = 1.2
        self.cell_spawn_t = 4.0
        self.apply_window(rebuild_p3d=False)

        self.state = "title"
        self.running = True
        self.time = 0.0
        self.shake = 0.0
        self.new_record = False
        self.go_timer = 0.0
        self.wave_banner = 0.0
        self.banner_text = ""
        self.wave_clear_timer = 0.0
        self.spawn_queue = []
        self.pending_batches = []
        self._batch_kills = 0
        self._batch_time = 0.0
        self.spawn_t = 0.0
        self.wave = 0
        self.score = 0
        self.speed_mult = 1.0
        self.fire_mult = 1.0
        self.pending_levels = 0
        self.level_choices = []
        self.selection = 0
        self.card_rects = []

        self.player = Player()
        self.p_bullets = []
        self.e_bullets = []
        self.enemies = []
        self.powerups = []
        self.particles = []
        self.floats = []
        self.coins = []
        self.run_coins = 0
        self.run_bosses = 0
        self.run_kills = 0
        self.last_run_coins = 0
        self.shop_index = 0
        self.shop_scroll = 0
        self.shop_msg = ""
        self.shop_msg_col = WHITE
        self.shop_msg_t = 0.0
        self.shop_rects = []

        # экран персонажа (оружие, скины)
        self.char_index = 0
        self.char_slot = 0          # выбранный слот для установки (0/1)
        self.char_rects = []
        self.char_slot_rects = []
        self.char_msg = ""
        self.char_msg_col = WHITE
        self.char_msg_t = 0.0

        # меню
        self.menu_index = 0
        self.menu_rects = []
        self.hover_key = None
        self.confirm_index = 1
        self.confirm_rects = []
        self.set_index = 0
        self.set_rects = []
        self.bind_index = 0
        self.bind_rows = []
        self.bind_mode = None
        self.bind_tab = "keys"       # вкладка экрана «Управление»: keys | pad
        self.bind_tab_rects = []
        self.bind_msg = ""
        self.bind_msg_col = WHITE
        self.bind_msg_t = 0.0
        self.prof_index = self.save_index
        self.prof_rects = []
        self.prof_act_rects = {}
        self.prof_mode = None
        self.name_text = ""
        self.prof_msg = ""
        self.prof_msg_col = WHITE
        self.prof_msg_t = 0.0
        self.back_rect = None
        self.fade = 0.0
        self.fade_dir = 0
        self.view_btn_rect = None
        self.title_msg = ""
        self.title_msg_col = WHITE
        self.title_msg_t = 0.0
        self.set_msg = ""
        self.set_msg_col = WHITE
        self.set_msg_t = 0.0
        self.init_decor()
        self.p3d = Renderer25D(self)

    # ------------------------------------------------------- окно и поле
    def apply_window(self, rebuild_p3d=True):
        """Пересчёт широкого поля под размер окна: ширина W, масштаб рендера k, холсты."""
        global WIDTH
        ww, wh = self.window.get_size()
        ww, wh = max(320, ww), max(240, wh)
        WIDTH = int(clamp(round(HEIGHT * ww / float(wh)), MIN_FIELD_W, MAX_FIELD_W))
        self.W = WIDTH
        self.scale = min(ww / float(WIDTH), wh / float(HEIGHT))
        # k > 1: рисуем сразу в пикселях окна (полный экран, 4K…) — без растяжения и мыла
        self.k = max(1.0, self.scale)
        cw = max(1, int(round(WIDTH * self.k)))
        ch = max(1, int(round(HEIGHT * self.k)))
        self.canvas_size = (cw, ch)
        self.target_size = (max(1, int(round(WIDTH * self.scale))), max(1, int(round(HEIGHT * self.scale))))
        self.off = ((ww - self.target_size[0]) // 2, (wh - self.target_size[1]) // 2)
        self.screen = pg.Surface((cw, ch)).convert()
        self.world = pg.Surface((cw, ch)).convert()
        self.stasis_overlay = pg.Surface((cw, ch), pg.SRCALPHA)
        self.stasis_overlay.fill((40, 160, 255, 28))
        self.decor_layer = pg.Surface((cw, ch), pg.SRCALPHA)
        self.starfield = Starfield()
        if self.player is not None:
            self.player.x = clamp(self.player.x, 26, WIDTH - 26)
        for e in getattr(self, "enemies", []):
            e.x = clamp(e.x, e.r, WIDTH - e.r)
            e.base_x = clamp(e.base_x, e.r + 8, WIDTH - e.r - 8)
        self.layout_interactives()
        if rebuild_p3d:
            self.p3d = Renderer25D(self)

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.settings["fullscreen"] = self.fullscreen
        try:
            if self.fullscreen:
                self.window = pg.display.set_mode(desktop_size(), pg.NOFRAME)
                place_window_fullscreen()
            else:
                self.window = pg.display.set_mode(WIN_DEFAULT, pg.RESIZABLE)
        except pg.error:
            self.fullscreen = not self.fullscreen
            self.settings["fullscreen"] = self.fullscreen
        self.apply_window()
        self.save_settings()

    def present(self):
        """Покадровый вывод холста в окно: 1:1 в нативном разрешении или уменьшение."""
        c = self.screen
        if (c.get_width(), c.get_height()) != self.target_size:
            frame = pg.transform.smoothscale(c, self.target_size)
        else:
            frame = c
        self.window.fill((0, 0, 0))
        self.window.blit(frame, self.off)
        pg.display.flip()

    def menu_column(self):
        """Состояния, у которых интерфейс рисуется в центрированной колонке 540."""
        return self.state in MENU_SCREENS or self.state in ("shop", "paused", "levelup", "gameover")

    def window_to_logical(self, pos):
        """Координаты окна → логические координаты поля (для меню — координаты колонки 540)."""
        lx = (pos[0] - self.off[0]) / max(1e-6, self.scale)
        ly = (pos[1] - self.off[1]) / max(1e-6, self.scale)
        if self.menu_column():
            lx -= (self.W - CORE_W) / 2.0
        return (lx, ly)

    def layout_interactives(self):
        """Маяки — по одному в каждой половине экрана (дрейфуют), порталы — у краёв (инверсивно вверх-вниз)."""
        half = WIDTH / 2.0
        margin = 100.0
        span = max(20.0, half / 2.0 - margin)
        by0 = HEIGHT * 0.60
        ay = 70.0
        self.beacons = [
            {"x": half / 2.0, "y": by0, "cd": 0.0, "base_x": half / 2.0, "ax": span,
             "base_y": by0, "ay": ay, "wx": 0.24, "wy": 0.33, "ph": 0.0},
            {"x": half * 1.5, "y": by0, "cd": 0.0, "base_x": half * 1.5, "ax": span,
             "base_y": by0, "ay": ay, "wx": 0.21, "wy": 0.29, "ph": 2.1},
        ]
        py0 = HEIGHT * 0.56
        self.portals = [
            {"x": 44.0, "y": py0, "base_y": py0, "amp": 80.0, "w": 0.62, "dir": 1.0, "vph": 0.0},
            {"x": float(WIDTH - 44), "y": py0, "base_y": py0, "amp": 80.0, "w": 0.62, "dir": -1.0, "vph": 1.6},
        ]

    def set_icon(self):
        # основная иконка — space_shooter_icon.png (делается make_icon.py)
        icon_path = os.path.join(BASE_DIR, "space_shooter_icon.png")
        try:
            if os.path.exists(icon_path):
                pg.display.set_icon(pg.image.load(icon_path))
                return
        except pg.error:
            pass
        # запасной вариант, если файла иконки нет, — рисуем примитивами
        icon = pg.Surface((32, 32), pg.SRCALPHA)
        pg.draw.polygon(icon, (205, 225, 245), [(16, 1), (22, 13), (25, 24), (20, 29), (12, 29), (7, 24), (10, 13)])
        pg.draw.ellipse(icon, CYAN, (13, 10, 6, 9))
        pg.draw.polygon(icon, ORANGE, [(13, 29), (19, 29), (16, 32)])
        pg.display.set_icon(icon)

    # ------------------------------------------------------------------ меню
    def init_decor(self):
        """Летающие враги на фоне титульного экрана (только декор)."""
        self.decor_enemies = []
        for kind, x, y, spd, sw, fr in (
            ("scout", 96, 168, 24, 42, 0.8),
            ("fighter", 442, 292, 17, 34, 0.6),
            ("scout", 448, 470, 28, 48, 1.0),
            ("tank", 78, 556, 13, 26, 0.5),
        ):
            spec = ENEMY_SPECS[kind]
            e = Enemy(kind, x, spec, 1)
            e.base_x, e.x, e.y = x, x, y
            e.speed, e.sway, e.freq = spd, sw, fr
            e.phase = random.uniform(0.0, math.tau)
            self.decor_enemies.append(e)

    def update_decor(self, dt):
        for e in self.decor_enemies:
            e.t += dt
            e.y -= e.speed * dt
            if e.y < -70:
                e.y = HEIGHT + 70
                e.base_x = random.uniform(e.r + 10, WIDTH - e.r - 10)
            e.x = clamp(e.base_x + e.sway * math.sin(e.freq * e.t + e.phase), e.r + 10, WIDTH - e.r - 10)

    def persist_all(self):
        self.save = {"active": self.save_index, "profiles": self.profiles, "settings": self.settings}
        save_save(self.save)

    def save_settings(self):
        self.persist_all()

    def _profile_stats(self):
        st = self.profile.get("stats")
        if not isinstance(st, dict):
            st = dict(DEFAULT_STATS)
            self.profile["stats"] = st
        for k, v in DEFAULT_STATS.items():
            if k not in st:
                st[k] = v
        return st

    # ---------------------------------------------------- привязки клавиш
    def bind_keys(self, action):
        binds = self.settings.get("binds") or {}
        keys = binds.get(action)
        if not keys:
            keys = DEFAULT_BINDS[action]
        return keys

    def bind_down(self, keys, action):
        return any(keys[k] for k in self.bind_keys(action))

    # ------------------------------------------- привязки кнопок геймпада
    def pad_bind_keys(self, action):
        """Список сырых кнопок геймпада для игрового действия."""
        pb = self.settings.get("pad_binds")
        if isinstance(pb, dict):
            btns = pb.get(action)
            if isinstance(btns, (list, tuple)) and btns:
                return [b for b in btns if isinstance(b, str)]
        return list(DEFAULT_PAD_BINDS[action])

    def pad_bind_text(self, action):
        return " / ".join(pad_button_name(b) for b in self.pad_bind_keys(action))

    def pad_actions_from_raw(self, raw):
        """Сырые кнопки геймпада → набор игровых действий по текущим привязкам."""
        out = set()
        if not raw:
            return out
        for action in DEFAULT_PAD_BINDS:
            if any(b in raw for b in self.pad_bind_keys(action)):
                out.add(action)
        return out

    def _pad_bound_keys(self, held):
        """Виртуальные клавиши для удерживаемых действий геймпада (с учётом привязок)."""
        out = set()
        acts = self.pad_actions_from_raw(held)
        if "fire" in acts:
            out.update(self.bind_keys("fire"))
        for d in ("up", "down", "left", "right"):
            if d in held:
                out.update(self.bind_keys(d))
        return out

    def _held_keys(self):
        """Состояние удержания: клавиатура + геймпад (стик/D-pad/A)."""
        raw = pg.key.get_pressed()
        pad = getattr(self, "pad", None)
        if pad is None or not pad.held:
            return raw
        extra = self._pad_bound_keys(pad.held)
        if not extra:
            return raw
        return _MergedKeys(raw, extra)

    def bind_text(self, action):
        return " / ".join(key_name(k) for k in self.bind_keys(action))

    def open_keybinds(self):
        self.state = "keybinds"
        self.bind_index = 0
        self.bind_rows = []
        self.bind_mode = None
        self.bind_tab = "keys"
        self.bind_tab_rects = []
        self.bind_msg = ""
        self.bind_msg_col = WHITE
        self.bind_msg_t = 0.0
        self.back_rect = None
        self.notify_hover(None)

    def close_keybinds(self):
        self.bind_mode = None
        self.state = "settings"
        self.set_index = 3
        self.set_rects = []
        self.back_rect = None
        self.notify_hover(None)

    def switch_bind_tab(self, tab):
        """Переключить вкладку экрана «Управление»: клавиатура ↔ геймпад."""
        if tab not in ("keys", "pad") or tab == self.bind_tab:
            return
        self.bind_tab = tab
        self.bind_index = 0
        self.bind_mode = None
        self.bind_msg = ""
        self.bind_msg_t = 0.0
        self.sfx.play("hover", 0.7)

    def bind_activate(self, idx):
        if self.bind_tab == "pad":
            n = len(PAD_BIND_ACTIONS)
            if idx < n:
                self.bind_mode = PAD_BIND_ACTIONS[idx][0]
                self.sfx.play("hover", 0.8)
                self.bind_msg = ""
                self.bind_msg_t = 0.0
            elif idx == n:
                self.reset_pad_binds()
            else:
                self.close_keybinds()
            return
        n = len(BIND_ACTIONS)
        if idx < n:
            self.bind_mode = BIND_ACTIONS[idx][0]
            self.sfx.play("hover", 0.8)
            self.bind_msg = ""
            self.bind_msg_t = 0.0
        elif idx == n:
            self.reset_binds()
        else:
            self.close_keybinds()

    def reset_binds(self):
        self.settings["binds"] = {k: list(v) for k, v in DEFAULT_BINDS.items()}
        self.save_settings()
        self.bind_msg, self.bind_msg_col, self.bind_msg_t = "Управление сброшено по умолчанию", GREEN, 1.8
        self.sfx.play("select", 0.8)

    def reset_pad_binds(self):
        self.settings["pad_binds"] = {k: list(v) for k, v in DEFAULT_PAD_BINDS.items()}
        self.save_settings()
        self.bind_msg, self.bind_msg_col, self.bind_msg_t = "Управление геймпадом сброшено по умолчанию", GREEN, 1.8
        self.sfx.play("select", 0.8)

    def try_bind_key(self, k):
        action = self.bind_mode
        if action is None:
            return
        if k in RESERVED_BIND_KEYS:
            self.bind_msg, self.bind_msg_col, self.bind_msg_t = f"Клавиша {key_name(k)} зарезервирована", RED, 1.8
            self.sfx.play("hit", 0.6)
            return
        binds = self.settings.setdefault("binds", clean_binds(None))
        labels = dict(BIND_ACTIONS)
        old_keys = list(binds.get(action) or DEFAULT_BINDS[action])
        swapped_with = None
        for other in list(binds.keys()):
            if other != action and k in binds[other]:
                binds[other] = old_keys
                swapped_with = other
        binds[action] = [k]
        self.bind_mode = None
        self.save_settings()
        self.sfx.play("select", 0.8)
        if swapped_with:
            self.bind_msg = (f"«{labels[action]}»: {key_name(k)}  ·  "
                             f"«{labels.get(swapped_with, swapped_with)}»: {' / '.join(key_name(x) for x in old_keys)}")
            self.bind_msg_col, self.bind_msg_t = GREEN, 2.6
        else:
            self.bind_msg = f"«{labels[action]}»: {key_name(k)}"
            self.bind_msg_col, self.bind_msg_t = GREEN, 1.8

    def try_bind_pad(self, btn):
        """Назначить кнопку геймпада текущему действию (с обменом при конфликте)."""
        action = self.bind_mode
        if action is None:
            return
        if btn in PAD_RESERVED_BUTTONS:
            self.bind_msg, self.bind_msg_col, self.bind_msg_t = (
                f"Кнопка {pad_button_name(btn)} зарезервирована", RED, 1.8)
            self.sfx.play("hit", 0.6)
            return
        binds = self.settings.setdefault("pad_binds", clean_pad_binds(None))
        labels = dict(PAD_BIND_ACTIONS)
        old_btns = list(binds.get(action) or DEFAULT_PAD_BINDS[action])
        swapped_with = None
        for other in list(binds.keys()):
            if other != action and btn in binds[other]:
                binds[other] = old_btns
                swapped_with = other
        binds[action] = [btn]
        self.bind_mode = None
        self.save_settings()
        self.sfx.play("select", 0.8)
        if swapped_with:
            self.bind_msg = (f"«{labels[action]}»: {pad_button_name(btn)}  ·  "
                             f"«{labels.get(swapped_with, swapped_with)}»: "
                             f"{' / '.join(pad_button_name(x) for x in old_btns)}")
            self.bind_msg_col, self.bind_msg_t = GREEN, 2.6
        else:
            self.bind_msg = f"«{labels[action]}»: {pad_button_name(btn)}"
            self.bind_msg_col, self.bind_msg_t = GREEN, 1.8

    def on_key_keybinds(self, ev):
        k = ev.key
        if self.bind_mode is not None:
            if k == pg.K_ESCAPE:
                self.bind_mode = None
                self.bind_msg, self.bind_msg_col, self.bind_msg_t = "Изменение отменено", DIM, 1.4
                return
            if self.bind_tab == "keys":
                self.try_bind_key(k)
            return
        n = (len(PAD_BIND_ACTIONS) if self.bind_tab == "pad" else len(BIND_ACTIONS)) + 2
        if k in (pg.K_UP, pg.K_w):
            self.bind_index = (self.bind_index - 1) % n
            self.notify_hover(("bind", self.bind_index))
        elif k in (pg.K_DOWN, pg.K_s):
            self.bind_index = (self.bind_index + 1) % n
            self.notify_hover(("bind", self.bind_index))
        elif k in (pg.K_LEFT, pg.K_RIGHT):
            self.switch_bind_tab("pad" if self.bind_tab == "keys" else "keys")
        elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
            self.bind_activate(self.bind_index)
        elif k == pg.K_ESCAPE:
            self.close_keybinds()

    # -------------------------------------------------- вид боя 2D / 2.5D
    def view_unlocked(self):
        return bool((self.profile.get("shop") or {}).get("view_25d"))

    def view_mode(self):
        if self.profile.get("view") == "25d" and self.view_unlocked():
            return "25d"
        return "2d"

    def set_title_msg(self, text, color=WHITE, dur=2.0):
        self.title_msg, self.title_msg_col, self.title_msg_t = text, color, dur

    def set_settings_msg(self, text, color=WHITE, dur=2.0):
        self.set_msg, self.set_msg_col, self.set_msg_t = text, color, dur

    def toggle_view(self):
        """Переключить вид боя 2D ↔ 2.5D (если «Панорамный визор» куплен)."""
        if not self.view_unlocked():
            msg = "Купите «Панорамный визор» в магазине"
            self.set_title_msg(msg, (235, 175, 120))
            self.set_settings_msg(msg, (235, 175, 120))
            self.sfx.play("hit", 0.6)
            return False
        new = "2d" if self.view_mode() == "25d" else "25d"
        self.profile["view"] = new
        save_profile(self.profile)
        self.sfx.play("select", 0.8)
        msg = "Вид боя: 2.5D" if new == "25d" else "Вид боя: 2D"
        self.set_title_msg(msg, GREEN)
        self.set_settings_msg(msg, GREEN)
        return True

    def notify_hover(self, key):
        if key != self.hover_key:
            self.hover_key = key
            if key is not None:
                self.sfx.play("hover", 0.55)

    def menu_select(self, idx):
        self.menu_index = idx % len(MENU_ITEMS)
        self.notify_hover(("menu", self.menu_index))

    def menu_activate(self, idx=None):
        if idx is None:
            idx = self.menu_index
        if not (0 <= idx < len(MENU_ITEMS)):
            return
        key = MENU_ITEMS[idx][0]
        self.notify_hover(None)
        self.sfx.play("select", 0.8)
        if key == "play":
            self.new_game()
            self.fade = 1.0
            self.fade_dir = -1
        elif key == "character":
            self.open_character()
        elif key == "shop":
            self.open_shop()
        elif key == "stats":
            self.state = "stats"
        elif key == "howto":
            self.state = "howto"
        elif key == "settings":
            self.open_settings()
        elif key == "profiles":
            self.open_profiles()
        elif key == "exit":
            self.state = "confirm_exit"
            self.confirm_index = 1
            self.confirm_rects = []

    def go_title(self):
        self.state = "title"
        self.menu_rects = []
        self.back_rect = None
        self.notify_hover(None)
        self.fade = 0.35
        self.fade_dir = -1

    def open_settings(self):
        self.state = "settings"
        self.set_index = 0
        self.set_rects = []

    def open_profiles(self):
        self.state = "profiles"
        self.prof_index = self.save_index
        self.prof_mode = None
        self.name_text = ""
        self.prof_rects = []
        self.prof_act_rects = {}
        self.back_rect = None
        self.prof_msg = ""
        self.prof_msg_t = 0.0

    def setting_change(self, idx, delta):
        if idx == 0:
            cur = int(round(self.settings.get("volume", 1.0) * 10))
            cur = max(0, min(10, cur + delta))
            self.settings["volume"] = cur / 10.0
            self.sfx.volume = self.settings["volume"]
            self.sfx.play("coin", 0.6)
            self.save_settings()
        elif idx == 1:
            self.settings["shake"] = not self.settings.get("shake", True)
            self.sfx.play("hover", 0.8)
            self.save_settings()
        elif idx == 2:
            self.toggle_fullscreen()
        elif idx == 3:
            self.toggle_view()

    def profile_action(self, action):
        if action == "new":
            if len(self.profiles) >= MAX_PROFILES:
                self.prof_msg, self.prof_msg_col, self.prof_msg_t = "Достигнут предел профилей", RED, 2.0
                self.sfx.play("hit", 0.6)
                return
            self.prof_mode = "new"
            self.name_text = ""
            self.sfx.play("hover", 0.8)
        elif action == "rename":
            if not (0 <= self.prof_index < len(self.profiles)):
                self.prof_msg, self.prof_msg_col, self.prof_msg_t = "Выберите профиль", DIM, 2.0
                return
            self.prof_mode = "rename"
            self.name_text = self.profiles[self.prof_index]["name"]
            self.sfx.play("hover", 0.8)
        elif action == "delete":
            if not (0 <= self.prof_index < len(self.profiles)):
                return
            if len(self.profiles) <= 1:
                self.prof_msg, self.prof_msg_col, self.prof_msg_t = "Нельзя удалить единственный профиль", RED, 2.0
                self.sfx.play("hit", 0.6)
                return
            old_active = self.save_index
            self.profiles.pop(self.prof_index)
            if old_active == self.prof_index:
                self.save_index = min(self.prof_index, len(self.profiles) - 1)
            elif old_active > self.prof_index:
                self.save_index = old_active - 1
            self.profile = self.profiles[self.save_index]
            self.highscore = self.profile.get("highscore", 0)
            self.prof_index = min(self.prof_index, len(self.profiles) - 1)
            self.persist_all()
            self.prof_msg, self.prof_msg_col, self.prof_msg_t = "Профиль удалён", DIM, 2.0
            self.sfx.play("select", 0.7)

    def finish_profile_name(self):
        name = self.name_text.strip()
        if not name:
            name = "Игрок"
        base = name[:NAME_MAX]
        rename_mode = (self.prof_mode == "rename")
        existing = {p["name"] for i, p in enumerate(self.profiles)
                    if not (rename_mode and i == self.prof_index)}
        cand, k = base, 2
        while cand in existing:
            suffix = f" {k}"
            cand = base[:NAME_MAX - len(suffix)] + suffix
            k += 1
        if self.prof_mode == "new":
            p = new_profile(cand)
            self.profiles.append(p)
            self.prof_index = len(self.profiles) - 1
        elif self.prof_mode == "rename":
            if 0 <= self.prof_index < len(self.profiles):
                self.profiles[self.prof_index]["name"] = cand
        self.prof_mode = None
        self.name_text = ""
        self.persist_all()
        self.sfx.play("select", 0.8)

    def activate_profile(self, idx):
        if not (0 <= idx < len(self.profiles)):
            return
        if idx == self.save_index:
            self.sfx.play("select", 0.5)
            return
        self.swap_profile(idx)

    def swap_profile(self, idx):
        idx = int(clamp(idx, 0, len(self.profiles) - 1))
        self.save_index = idx
        self.profile = self.profiles[idx]
        self.highscore = self.profile.get("highscore", 0)
        self.persist_all()
        self.sfx.play("select", 0.8)

    def confirm_exit_choice(self, idx):
        if idx == 0:
            self.running = False
        else:
            self.go_title()

    # -------------------------------------------------------------- ввод
    def handle_events(self):
        for ev in pg.event.get():
            if ev.type == pg.QUIT:
                self.running = False
            elif ev.type == pg.VIDEORESIZE and not self.fullscreen:
                self.apply_window()
            elif ev.type == pg.MOUSEMOTION:
                pos = self.window_to_logical(ev.pos)
                self.mouse_pos = pos
                self.on_mouse_move(pos)
            elif ev.type == pg.MOUSEBUTTONDOWN and ev.button == 1:
                pos = self.window_to_logical(ev.pos)
                self.mouse_pos = pos
                self.on_click(pos)
            elif ev.type == pg.MOUSEWHEEL:
                self.on_mouse_wheel(ev)
            elif ev.type == pg.KEYDOWN:
                if ev.key == pg.K_F11:
                    self.toggle_fullscreen()
                    continue
                self.on_key(ev)
        self.poll_gamepad()

    def on_mouse_wheel(self, ev):
        """Колесико мыши: прокрутка списка магазина вверх/вниз."""
        if self.state != "shop":
            return
        dy = int(getattr(ev, "y", 0))
        if dy:
            self.shop_scroll_by(-dy * self.SHOP_ROW_H * 3)

    # ------------------------------------------------------------- геймпад
    def poll_gamepad(self):
        """Опрашивает геймпад каждый кадр и раздаёт свежие нажатия по экрану."""
        pad = getattr(self, "pad", None)
        if pad is None:
            return
        pad.poll()
        self.apply_gamepad_edges()

    def _pad_key(self, key):
        """Синтетическое нажатие клавиши от геймпада (через обычный on_key)."""
        self.on_key(pg.event.Event(pg.KEYDOWN, key=key, mod=0, unicode="", scancode=0))

    def apply_gamepad_edges(self):
        """Свежие нажатия геймпада → действия текущего экрана.

        В бою: A (удержание) — огонь, B — аварийный залп, X — стазис,
        Y/LB/RB — смена оружия, Start/Back — пауза; движение — удержанием
        стика/крестовины (см. _held_keys). В меню: стик/крестовина — стрелки,
        A — подтвердить, B — назад; в магазине LB/RB листают список.
        """
        pad = getattr(self, "pad", None)
        if pad is None or not pad.pressed:
            return
        pr = set(pad.pressed)
        st = self.state
        # в режиме переназначения: вкладка клавиатуры игнорирует геймпад,
        # вкладка геймпада ловит нажатие кнопки для привязки
        if st == "keybinds" and self.bind_mode is not None:
            if self.bind_tab == "pad":
                for btn in PAD_BUTTON_ORDER:
                    if btn in pr:
                        self.try_bind_pad(btn)
                        break
            return
        if st == "playing":
            acts = self.pad_actions_from_raw(pr)
            if "bomb" in acts:
                self.use_bomb()
            if "stasis" in acts:
                self.use_stasis()
            if "swap" in acts:
                self.swap_weapon()
            if pr & {"start", "back"}:
                self._pad_key(pg.K_p)
            return
        # навигация по меню: крестовина/стик → стрелки
        for act, key in (("up", pg.K_UP), ("down", pg.K_DOWN),
                         ("left", pg.K_LEFT), ("right", pg.K_RIGHT)):
            if act in pr:
                self._pad_key(key)
        if st == "paused":
            if pr & {"a", "start"}:
                self._pad_key(pg.K_p)      # продолжить
            if pr & {"b", "back", "y"}:
                self._pad_key(pg.K_q)      # выйти в меню (как клавиша Q)
            return
        if st == "shop":
            if "a" in pr:
                self._pad_key(pg.K_RETURN)
            if "b" in pr:
                self._pad_key(pg.K_ESCAPE)
            if "lb" in pr:
                self.shop_scroll_by(-self.SHOP_ROW_H * 3)
            if "rb" in pr:
                self.shop_scroll_by(self.SHOP_ROW_H * 3)
            return
        if st == "levelup":
            if "a" in pr:
                self._pad_key(pg.K_RETURN)
            return
        # титул, настройки, персонаж, профили, статистика, справка,
        # подтверждение выхода, управление, game over
        if pr & {"a", "start"}:
            self._pad_key(pg.K_RETURN)
        if "b" in pr:
            self._pad_key(pg.K_ESCAPE)

    def on_mouse_move(self, pos):
        st = self.state
        if st == "character":
            for i, r in enumerate(self.char_rects):
                if r.collidepoint(pos):
                    if i != self.char_index:
                        self.char_index = i
                        self.notify_hover(("char", i))
                    break
            return
        if st == "levelup":
            for i, r in enumerate(self.card_rects):
                if r.collidepoint(pos):
                    self.selection = i
                    break
        elif st == "shop":
            for i, r in self.shop_rects:
                if r.collidepoint(pos):
                    if i != self.shop_index:
                        self.shop_index = i
                        self.notify_hover(("shop", i))
                    break
        elif st == "title":
            for i, r in enumerate(self.menu_rects):
                if r.collidepoint(pos):
                    if i != self.menu_index:
                        self.menu_index = i
                        self.notify_hover(("menu", i))
                    break
        elif st == "settings":
            for i, r in enumerate(self.set_rects):
                if r.collidepoint(pos):
                    if i != self.set_index:
                        self.set_index = i
                        self.notify_hover(("set", i))
                    break
        elif st == "keybinds":
            if self.bind_mode is None:
                for i, r in enumerate(self.bind_rows):
                    if r.collidepoint(pos):
                        if i != self.bind_index:
                            self.bind_index = i
                            self.notify_hover(("bind", i))
                        break
        elif st == "profiles":
            if self.prof_mode is None:
                for i, r in enumerate(self.prof_rects):
                    if r.collidepoint(pos):
                        if i != self.prof_index:
                            self.prof_index = i
                            self.notify_hover(("prof", i))
                        break
                for key, r in self.prof_act_rects.items():
                    if r.collidepoint(pos):
                        self.notify_hover(("prof_act", key))
                        break
        elif st == "confirm_exit":
            for i, r in enumerate(self.confirm_rects):
                if r.collidepoint(pos):
                    if i != self.confirm_index:
                        self.confirm_index = i
                        self.notify_hover(("confirm", i))
                    break

    def on_click(self, pos):
        st = self.state
        if st == "character":
            if self.back_rect and self.back_rect.collidepoint(pos):
                self.go_title()
                return
            for i, r in enumerate(self.char_slot_rects):
                if r.collidepoint(pos):
                    self.char_slot = i
                    self.sfx.play("hover", 0.8)
                    return
            for i, r in enumerate(self.char_rects):
                if r.collidepoint(pos):
                    if i == self.char_index:
                        self.char_activate(i)
                    else:
                        self.char_index = i
                        self.notify_hover(("char", i))
                    break
            return
        if st == "levelup":
            for i, r in enumerate(self.card_rects):
                if r.collidepoint(pos):
                    self.choose_upgrade(i)
                    break
        elif st == "shop":
            if self.back_rect and self.back_rect.collidepoint(pos):
                self.go_title()
                return
            for i, r in self.shop_rects:
                if r.collidepoint(pos):
                    self.shop_index = i
                    self.buy_shop_item(i)
                    break
        elif st == "title":
            if self.view_btn_rect and self.view_btn_rect.collidepoint(pos):
                self.toggle_view()
                return
            for i, r in enumerate(self.menu_rects):
                if r.collidepoint(pos):
                    self.menu_index = i
                    self.menu_activate(i)
                    break
        elif st in ("stats", "howto"):
            if self.back_rect and self.back_rect.collidepoint(pos):
                self.go_title()
        elif st == "settings":
            if self.back_rect and self.back_rect.collidepoint(pos):
                self.go_title()
                return
            for i, r in enumerate(self.set_rects):
                if r.collidepoint(pos):
                    self.set_index = i
                    self.on_click_settings(i)
                    break
        elif st == "keybinds":
            if self.back_rect and self.back_rect.collidepoint(pos):
                self.close_keybinds()
                return
            if self.bind_mode is not None:
                return
            for tkey, tr in self.bind_tab_rects:
                if tr.collidepoint(pos):
                    self.switch_bind_tab(tkey)
                    return
            for i, r in enumerate(self.bind_rows):
                if r.collidepoint(pos):
                    self.bind_index = i
                    self.bind_activate(i)
                    break
        elif st == "profiles":
            if self.back_rect and self.back_rect.collidepoint(pos):
                if self.prof_mode is None:
                    self.go_title()
                return
            if self.prof_mode is not None:
                return
            for key, r in self.prof_act_rects.items():
                if r.collidepoint(pos):
                    self.profile_action(key)
                    break
            else:
                for i, r in enumerate(self.prof_rects):
                    if r.collidepoint(pos):
                        if i == self.prof_index and i < len(self.profiles):
                            self.activate_profile(i)
                        else:
                            self.prof_index = i
                            self.notify_hover(("prof", i))
                        break
        elif st == "confirm_exit":
            for i, r in enumerate(self.confirm_rects):
                if r.collidepoint(pos):
                    self.confirm_index = i
                    self.confirm_exit_choice(i)
                    break

    def on_click_settings(self, idx):
        if idx == 0:
            self.setting_change(0, 1)
        elif idx == 1:
            self.setting_change(1, 1)
        elif idx == 2:
            self.setting_change(2, 0)
        elif idx == 3:
            self.setting_change(3, 0)
        elif idx == 4:
            self.open_keybinds()
        elif idx == 5:
            self.go_title()

    def on_key(self, ev):
        k = ev.key
        if self.state == "keybinds" and self.bind_mode is not None:
            self.on_key_keybinds(ev)
            return
        if k == pg.K_m:
            self.sfx.muted = not self.sfx.muted
            return
        st = self.state
        if st == "character":
            self.on_key_character(ev)
            return
        if st == "title":
            n = len(MENU_ITEMS)
            if k in (pg.K_UP, pg.K_w):
                self.menu_select(self.menu_index - 1)
            elif k in (pg.K_DOWN, pg.K_s):
                self.menu_select(self.menu_index + 1)
            elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                self.menu_activate(self.menu_index)
            elif k == pg.K_v:
                self.toggle_view()
            elif k == pg.K_ESCAPE:
                self.state = "confirm_exit"
                self.confirm_index = 1
                self.confirm_rects = []
        elif st == "confirm_exit":
            if k in (pg.K_LEFT, pg.K_a, pg.K_RIGHT, pg.K_d, pg.K_UP, pg.K_w, pg.K_DOWN, pg.K_s):
                self.confirm_index = 1 - self.confirm_index
                self.notify_hover(("confirm", self.confirm_index))
            elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                self.confirm_exit_choice(self.confirm_index)
            elif k == pg.K_ESCAPE:
                self.go_title()
        elif st == "stats" or st == "howto":
            if k in (pg.K_ESCAPE, pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE, pg.K_BACKSPACE):
                self.go_title()
        elif st == "settings":
            self.on_key_settings(k)
        elif st == "keybinds":
            self.on_key_keybinds(ev)
        elif st == "profiles":
            self.on_key_profiles(ev)
        elif st == "playing":
            if k in (pg.K_ESCAPE, pg.K_p):
                self.state = "paused"
            elif k in self.bind_keys("bomb"):
                self.use_bomb()
            elif k in self.bind_keys("stasis"):
                self.use_stasis()
            elif k in self.bind_keys("swap"):
                self.swap_weapon()
        elif st == "paused":
            if k in (pg.K_ESCAPE, pg.K_p):
                self.state = "playing"
            elif k == pg.K_q:
                self.bank_coins()
                self.go_title()
        elif st == "levelup":
            n = len(self.level_choices)
            if k in (pg.K_1, pg.K_KP1):
                self.choose_upgrade(0)
            elif k in (pg.K_2, pg.K_KP2):
                self.choose_upgrade(1)
            elif k in (pg.K_3, pg.K_KP3):
                self.choose_upgrade(2)
            elif k in (pg.K_LEFT, pg.K_a) and n:
                self.selection = (self.selection - 1) % n
            elif k in (pg.K_RIGHT, pg.K_d) and n:
                self.selection = (self.selection + 1) % n
            elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                self.choose_upgrade(self.selection)
        elif st == "shop":
            n = len(SHOP)
            if k == pg.K_ESCAPE:
                self.go_title()
            elif k in (pg.K_UP, pg.K_w) and n:
                self.shop_index = (self.shop_index - 1) % n
            elif k in (pg.K_DOWN, pg.K_s) and n:
                self.shop_index = (self.shop_index + 1) % n
            elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
                self.buy_shop_item(self.shop_index)
        elif st == "gameover":
            if k in (pg.K_r, pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE) and self.go_timer > 0.5:
                self.new_game()
            elif k in (pg.K_ESCAPE, pg.K_q):
                self.go_title()

    def on_key_settings(self, k):
        n = 6
        if k in (pg.K_UP, pg.K_w):
            self.set_index = (self.set_index - 1) % n
            self.notify_hover(("set", self.set_index))
        elif k in (pg.K_DOWN, pg.K_s):
            self.set_index = (self.set_index + 1) % n
            self.notify_hover(("set", self.set_index))
        elif k in (pg.K_LEFT, pg.K_a):
            self.setting_change(self.set_index, -1)
        elif k in (pg.K_RIGHT, pg.K_d):
            self.setting_change(self.set_index, 1)
        elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
            if self.set_index == 5:
                self.go_title()
            elif self.set_index == 4:
                self.open_keybinds()
            elif self.set_index == 3:
                self.setting_change(3, 0)
            elif self.set_index == 2:
                self.setting_change(2, 0)
            elif self.set_index == 0:
                self.setting_change(0, 1)
            else:
                self.setting_change(1, 1)
        elif k == pg.K_ESCAPE:
            self.go_title()

    def on_key_profiles(self, ev):
        k = ev.key
        if self.prof_mode is not None:
            if k == pg.K_ESCAPE:
                self.prof_mode = None
                self.name_text = ""
            elif k in (pg.K_RETURN, pg.K_KP_ENTER):
                self.finish_profile_name()
            elif k == pg.K_BACKSPACE:
                self.name_text = self.name_text[:-1]
            else:
                ch = getattr(ev, "unicode", "")
                if ch and ch.isprintable() and len(self.name_text) < NAME_MAX:
                    self.name_text += ch
            return
        n = len(self.profiles) + 1
        if k in (pg.K_UP, pg.K_w):
            self.prof_index = (self.prof_index - 1) % n
            self.notify_hover(("prof", self.prof_index))
        elif k in (pg.K_DOWN, pg.K_s):
            self.prof_index = (self.prof_index + 1) % n
            self.notify_hover(("prof", self.prof_index))
        elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
            if self.prof_index == n - 1:
                self.profile_action("new")
            else:
                self.activate_profile(self.prof_index)
        elif k == pg.K_F2:
            self.profile_action("rename")
        elif k == pg.K_DELETE:
            self.profile_action("delete")
        elif k == pg.K_ESCAPE:
            self.go_title()

    # ---------------------------------------------------------------- логика
    def new_game(self):
        self.fx_rings = []
        self.fx_flash_t = 0.0
        self.paralysis_t = 0.0
        self.toast_t = 0.0
        self.player = Player()
        self.p_bullets = []
        self.e_bullets = []
        self.enemies = []
        self.powerups = []
        self.particles = []
        self.floats = []
        self.coins = []
        self.run_coins = 0
        self.run_bosses = 0
        self.run_kills = 0
        self.last_run_coins = 0
        self.score = 0
        self.wave = 0
        self.shake = 0.0
        self.wave_banner = 0.0
        self.wave_clear_timer = 0.0
        self.spawn_queue = []
        self.pending_batches = []
        self._batch_kills = 0
        self._batch_time = 0.0
        self.spawn_t = 0.0
        self.speed_mult = 1.0
        self.fire_mult = 1.0
        self.new_record = False
        self.go_timer = 0.0
        self.pending_levels = 0
        self.level_choices = []
        self.selection = 0
        self.card_rects = []
        self.asteroids = []
        self.cells = []
        self.shockwaves = []
        self.blackholes = []
        self.bolts = []
        self.muzzle_fx = []
        self.portal_fx = []
        self.portal_lock = 0.0
        self.ast_spawn_t = 1.2
        self.cell_spawn_t = 4.0
        self.layout_interactives()
        self.apply_profile_bonuses()
        self.state = "playing"
        self.start_wave()

    def apply_profile_bonuses(self):
        """Переносит купленные в магазине товары и скин на игрока в новом забеге."""
        p = self.player
        prof = self.profile or {}
        p.bonus = {k: int(v) for k, v in prof.get("shop", {}).items() if v}
        p.skin = prof.get("skin", "default")
        if p.skin not in SKINS:
            p.skin = "default"
        # «Здоровье»: +25 к максимуму здоровья за уровень, забег начинается с полным здоровьем
        hp_lvls = int(p.bonus.get("health", 0))
        p.max_hp += hp_lvls * HP_PER_HEALTH_SHOP
        p.hp = p.max_hp
        p.has_bomb = bool(p.bonus.get("act_bomb"))
        p.has_stasis = bool(p.bonus.get("act_stasis"))
        # оружие: два слота из профиля (валидируем; первый слот должен быть заполнен)
        wslots = prof.get("weapon_slots") or [W_START, None]
        slots = []
        for i in range(WEAPON_SLOTS):
            k = wslots[i] if i < len(wslots) else None
            slots.append(k if k in WEAPONS else None)
        if not any(slots):
            slots[0] = W_START
        if slots[0] is None:
            # активный слот всегда заполнен: переносим оружие из второго в первый
            for i in range(WEAPON_SLOTS):
                if slots[i]:
                    slots[0], slots[i] = slots[i], None
                    break
        p.weapon_slots = slots
        p.weapon_idx = 0
        p.reset_weapon_ammo()

    def start_wave(self):
        self.wave += 1
        is_boss = self.wave % 5 == 0
        self.banner_text = f"ВОЛНА {self.wave}" if not is_boss else f"ВОЛНА {self.wave} — БОСС!"
        self.wave_banner = 1.8
        self.spawn_t = 0.0
        self.pending_batches = self.build_wave(self.wave)
        self._batch_kills = 0
        self._batch_time = 0.0
        self.spawn_queue = []
        self._release_batch()
        self.wave_clear_timer = 0.0
        self.speed_mult = min(1.0 + 0.03 * (self.wave - 1), 1.40)
        self.fire_mult = min(1.0 + 0.04 * (self.wave - 1), 1.60)
        self.sfx.play("boss" if is_boss else "wave", 0.8)

    # ------------------------------------------------------ опыт и уровень
    def add_xp(self, amount):
        p = self.player
        if not p.alive:
            return
        p.xp += amount
        gained = 0
        while p.level < MAX_LEVEL and p.xp >= xp_needed(p.level):
            p.xp -= xp_needed(p.level)
            p.level += 1
            gained += 1
        if p.level >= MAX_LEVEL and p.xp > 0:
            # кап уровня: излишек опыта переводим в очки 1:1
            self.score += p.xp
            p.xp = 0
        if gained:
            self.pending_levels += gained
            if self.state == "playing":
                self.open_levelup()

    def roll_choices(self):
        """До трёх случайных улучшений; шанс выпадения зависит от редкости и «Талисмана»."""
        p = self.player
        luck = p.luck_mult
        pool = [(k, RARITIES[u["rarity"]]["weight"] * u.get("weight_mult", 1.0)
                 * (luck if u["rarity"] != "common" else 1.0))
                for k, u in UPGRADES.items() if p.upg[k] < u["max"]]
        choices = []
        while pool and len(choices) < 3:
            total = sum(w for _, w in pool)
            r = random.uniform(0.0, total)
            acc = 0.0
            pick = len(pool) - 1
            for i, (k, w) in enumerate(pool):
                acc += w
                if r <= acc:
                    pick = i
                    break
            choices.append(pool.pop(pick)[0])
        return choices

    def open_levelup(self):
        choices = self.roll_choices()
        if not choices:
            self.pending_levels = 0
            return
        self.state = "levelup"
        self.level_choices = choices
        self.selection = 0
        self.card_rects = []
        self.sfx.play("levelup", 0.85)

    def choose_upgrade(self, idx):
        if self.state != "levelup" or not (0 <= idx < len(self.level_choices)):
            return
        key = self.level_choices[idx]
        p = self.player
        p.apply_upgrade(key)
        up = UPGRADES[key]
        self.pending_levels = max(0, self.pending_levels - 1)
        self.sfx.play("power", 0.8)
        if self.pending_levels > 0:
            choices = self.roll_choices()
            if choices:
                self.level_choices = choices
                self.selection = 0
                self.card_rects = []
                return
            self.pending_levels = 0
        # подсказка о выбранном улучшении — уже после закрытия всех карточек
        self.floats.append(
            FloatText(p.x, p.y - 52, single_line_title(up["title"]) + "!", RARITIES[up["rarity"]]["color"], life=1.2, size=18)
        )
        self.level_choices = []
        self.card_rects = []
        self.state = "playing"

    @staticmethod
    def _pick_wave_kind(n):
        """Тип обычного врага для волны n: новых 60%, старых 40%."""
        new_w = {"diver": 20}
        if n >= 3:
            new_w["shield"] = 16
        if n >= 4:
            new_w["miner"] = 15
            new_w["splitter"] = 15
        if n >= 5:
            new_w["spiral"] = 15
        if n >= 8:
            new_w["repairer"] = 12
        old_w = {"scout": 14}
        if n >= 2:
            old_w["fighter"] = 14
        if n >= 3:
            old_w["tank"] = 10
        wmap = new_w if random.random() < NEW_PICK_SHARE else old_w
        total = sum(wmap.values())
        acc = random.random() * total
        for k, w in wmap.items():
            acc -= w
            if acc <= 0.0:
                return k
        return next(iter(wmap))

    def build_wave(self, n):
        """Партии врагов на волну: новых врагов больше, чем старых."""
        if n % 5 == 0:
            return [[("boss", WIDTH / 2)]]
        total = min(10 + 3 * n, 36)     # много врагов: 13 → 16 → … → 36
        batches = []
        remaining = total
        while remaining > 0:
            size = min(random.randint(4, 6), remaining)
            batch = []
            for _ in range(size):
                kind = self._pick_wave_kind(n)
                spec = ENEMY_SPECS[kind]
                margin = spec["sway"] + spec["r"] + 6
                x = random.uniform(margin, WIDTH - margin)
                batch.append((kind, x))
            batches.append(batch)
            remaining -= size
        return batches

    def _release_batch(self):
        """Выпускает следующую партию врагов волны (первая — сразу)."""
        if not self.pending_batches:
            return
        batch = self.pending_batches.pop(0)
        self._batch_kills = 0
        self._batch_time = self.spawn_t
        base = self.spawn_t + 0.3
        for i, (kind, x) in enumerate(batch):
            self.spawn_queue.append((base + i * 0.30, kind, x))

    def clear_wave(self):
        """Отменить все оставшиеся спавны волны (зачистка поля в тестах)."""
        self.spawn_queue = []
        self.pending_batches = []
        self._batch_kills = 0
        self._batch_time = 0.0

    def _next_boss_type(self):
        """Перемешанная сумка боссов: все типы по разу, подряд не повторяются."""
        if not self._boss_bag:
            bag = list(BOSS_TYPES)
            random.shuffle(bag)
            if (self._last_boss_type is not None and len(bag) > 1
                    and bag[0] == self._last_boss_type):
                for i in range(1, len(bag)):
                    if bag[i] != self._last_boss_type:
                        bag[0], bag[i] = bag[i], bag[0]
                        break
            self._boss_bag = bag
        t = self._boss_bag.pop(0)
        self._last_boss_type = t
        return t

    def spawn_enemy(self, kind, x):
        w = self.wave
        # новые враги (расширенный набор): свой рост HP по волнам
        if kind in NEW_WAVE_KINDS:
            if kind == "diver":
                hp = 2 + (w - 1) // 6
            elif kind == "shield":
                hp = 4 + (w - 1) // 3
            elif kind == "miner":
                hp = 3 + (w - 1) // 4
            elif kind == "splitter":
                hp = 4 + (w - 1) // 3
            elif kind == "repairer":
                hp = 2 + (w - 1) // 5
            else:  # spiral
                hp = 3 + (w - 1) // 4
            e = Enemy(kind, x, ENEMY_SPECS[kind], hp)
            e.speed *= self.speed_mult
            self.enemies.append(e)
            return
        spec = ENEMY_SPECS[kind]
        # плавное усиление врагов по волнам (не сильно)
        if kind == "scout":
            hp = 1 + (w - 1) // 7
        elif kind == "fighter":
            hp = 2 + (w - 1) // 4
        elif kind == "tank":
            hp = 5 + (w - 1) // 3
        else:  # boss
            boss_n = max(1, w // 5)
            hp = 200 + 320 * (boss_n - 1)
        e = Enemy(kind, x, spec, hp)
        if kind == "boss":
            e.boss_n = max(1, w // 5)
            e.bullet_dmg = min(20 + 4 * (e.boss_n - 1), 40)   # урон пуль растёт с каждым боссом
            e.dmg = 30                                         # урон корпусом
            # патруль по всей ширине поля: размах почти до краёв, умеренная скорость
            e.base_x = WIDTH / 2
            e.x = e.base_x
            e.sway = max(150.0, WIDTH / 2.0 - e.r - 12.0)
            e.freq = min(0.55, max(0.16, 170.0 / e.sway))
        e.speed *= self.speed_mult
        self.enemies.append(e)
        if kind == "boss":
            self._setup_boss(e)

    def _setup_boss(self, e):
        """Тип босса из сумки, его HP и придатки (шлюзы, орудия, сегменты)."""
        btype = self._next_boss_type()
        e.boss_type = btype
        e.intro_t = BOSS_INTRO_TIME
        e.ult_used = False
        bn = max(1, self.wave // 5)
        hp_mul = {"mothership": 1.0, "beam": 1.0, "graviton": 1.0,
                  "cerberus": 1.15, "worm": 0.85}.get(btype, 1.0)
        e.hp = e.max_hp = max(1.0, float(round(e.hp * hp_mul)))
        # анимация появления: кольца, вспышка и имя
        col_app = BOSS_COLORS.get(btype, (255, 230, 150))
        self.fx_rings.append([e.x, 120.0, 70.0, 340.0, 0.9, 0.9, col_app, 5])
        self.fx_rings.append([e.x, 120.0, 30.0, 190.0, 0.6, 0.6, (255, 250, 230), 3])
        self.fx_flash_col = col_app
        self.fx_flash_dur = 0.38
        self.fx_flash_t = self.fx_flash_dur
        if btype == "beam":
            e.beam_cd = 2.4
        elif btype == "mothership":
            e.spawn_cd = 1.8
            e.bays = []
            for side in (-1, 1):
                bay = Enemy("bay", e.x, ENEMY_SPECS["bay"], int(26 + 16 * (bn - 1)))
                bay.owner = e
                bay.off_x = side * 64.0
                bay.off_y = 16.0
                bay.x = e.x + bay.off_x
                bay.y = e.y + bay.off_y
                bay.base_x = bay.x
                e.bays.append(bay)
                self.enemies.append(bay)
        elif btype == "graviton":
            e.grav_cd = 2.6
            e.grav_t = 0.0
        elif btype == "cerberus":
            e.turrets = []
            e.enraged = False
            for side in (-1, 1):
                tr = Enemy("turret", e.x, ENEMY_SPECS["turret"], int(70 + 28 * (bn - 1)))
                tr.owner = e
                tr.off_x = side * 62.0
                tr.off_y = 14.0
                tr.x = e.x + tr.off_x
                tr.y = e.y + tr.off_y
                tr.base_x = tr.x
                e.turrets.append(tr)
                self.enemies.append(tr)
        elif btype == "worm":
            e.segments = []
            e.trail = []
            e.seg_spacing = WORM_SEG_SPACING
            e.seg_hp = int(30 + 14 * (bn - 1))
            for k in range(1, WORM_SEG_COUNT + 1):
                seg = Enemy("worm_seg", e.x, ENEMY_SPECS["worm_seg"], e.seg_hp)
                seg.owner = e
                seg.seg_idx = k
                seg.x = e.x
                seg.y = e.y
                seg.base_x = seg.x
                e.segments.append(seg)
                self.enemies.append(seg)
        self.toast("БОСС: " + BOSS_NAMES.get(btype, btype))

    def update_waves(self, dt):
        if self.wave_clear_timer > 0:
            self.wave_clear_timer -= dt
            if self.wave_clear_timer <= 0:
                self.start_wave()
            return
        self.spawn_t += dt
        while self.spawn_queue and self.spawn_queue[0][0] <= self.spawn_t:
            _, kind, x = self.spawn_queue.pop(0)
            self.spawn_enemy(kind, x)
        # следующая партия: по промежутку времени или после убийства N врагов
        if not self.spawn_queue and self.pending_batches:
            gap_ok = (self.spawn_t - self._batch_time) >= 2.2
            kill_ok = self._batch_kills >= 5
            if gap_ok or kill_ok:
                self._release_batch()
        if not self.spawn_queue and not self.pending_batches and not self.enemies and self.player.alive:
            bonus = 50 * self.wave
            self.score += bonus
            self.floats.append(
                FloatText(WIDTH / 2, HEIGHT * 0.44, f"ВОЛНА ПРОЙДЕНА   +{bonus} очков", GREEN, life=1.5, size=24)
            )
            self.sfx.play("wave", 0.8)
            self.wave_clear_timer = 1.7

    def player_fire(self):
        if self.paralysis_t > 0.0:
            return False
        p = self.player
        si = p.active_slot()
        if si < len(p.weapon_reload) and p.weapon_reload[si] > 0:
            return False
        if p.slot_ammo(si) <= 0:
            if p.start_reload(si):
                self.sfx.play("reload", 0.5)
            return False
        spec = p.weapon_spec()
        key = p.weapon_key()
        cd = spec["cd"] * p.fire_mult
        if p.rapid > 0:
            cd *= 0.45
        p.cool = cd
        vertical = -math.pi / 2
        n = max(1, int(spec.get("shots", 1)))
        spread = float(spec.get("spread", 0.0))
        if n <= 1:
            angles = [vertical]
        else:
            angles = [vertical - spread / 2.0 + spread * i / (n - 1) for i in range(n)]
        # «Двойная атака»: дополнительный ствол рядом (постоянный апгрейд и/или бонус)
        extra = (1 if p.upg.get("double", 0) > 0 else 0) + (1 if p.double_t > 0 else 0)
        barrels = 1 + extra
        if barrels == 1:
            offs = [0.0]
        elif barrels == 2:
            offs = [-7.0, 7.0]
        else:
            offs = [-12.0, 0.0, 12.0]
        speed = float(spec.get("speed", 780.0))
        dmg = p.damage * float(spec.get("dmg", 1.0))
        crit_chance = 0.2 if p.upg["crit"] > 0 else 0.0
        base_col = WEAPON_SHOT_COLORS.get(key, WEAPON_COLORS.get(spec.get("rarity", "common"), CYAN))
        for dx in offs:
            for ang in angles:
                d, col = dmg, base_col
                if crit_chance and random.random() < crit_chance:
                    d *= 2.0
                    col = YELLOW
                self.p_bullets.append(
                    Bullet(p.x + dx, p.y - 22, math.cos(ang) * speed, math.sin(ang) * speed,
                           r=spec.get("r", 4), dmg=d, friendly=True, color=col,
                           pierce=int(spec.get("pierce", 0)), explode=float(spec.get("explode", 0.0)),
                           homing=float(spec.get("homing", 0.0)), chain=int(spec.get("chain", 0)),
                           blackhole=int(spec.get("blackhole", 0)), style=key)
                )
        # расход патрона и автоматическая перезарядка пустого магазина
        ammo = p.slot_ammo(si) - 1
        p.set_slot_ammo(si, ammo)
        if ammo <= 0 and p.start_reload(si):
            self.sfx.play("reload", 0.5)
        # анимация атаки: отдача, вспышка и искры у носа
        p.recoil = min(10.0, max(p.recoil, float(spec.get("kick", 4.0))))
        for dx in offs:
            self.muzzle_fx.append({"x": p.x + dx, "y": p.y - 26.0, "key": key, "t": 0.10, "dur": 0.10})
        self.spawn_muzzle_particles(key, p.x, p.y - 24.0, base_col)
        self.sfx.play(WEAPON_SOUNDS.get(key, "shoot"), 0.5)
        return True

    def spawn_muzzle_particles(self, key, x, y, col):
        """Искры и дым у носа корабля в стиле оружия."""
        if key in ("heavy", "railgun", "annihilator"):
            spawn_explosion(self.particles, x, y, col, count=8, speed=170, life=0.28, size=2.6)
        elif key in ("rocket", "blackhole"):
            spawn_explosion(self.particles, x, y, (195, 195, 210), count=6, speed=95, life=0.45, size=2.4)
        else:
            spawn_explosion(self.particles, x, y, col, count=4, speed=140, life=0.2, size=2.0)

    def swap_weapon(self):
        """Переключить активный слот оружия (если во втором слоте есть оружие)."""
        p = self.player
        if p is None or not p.alive:
            return False
        slots = p.weapon_slots
        if len(slots) < 2:
            return False
        other = 1 - p.weapon_idx
        if not slots[other] or slots[other] not in WEAPONS:
            self.add_player_float("ВТОРОЙ СЛОТ ПУСТ", (150, 160, 185), size=14, life=0.8)
            return False
        p.weapon_idx = other
        # если в новом стволе пустой магазин — сразу начинаем перезарядку
        if p.slot_ammo() <= 0 and p.start_reload():
            self.sfx.play("reload", 0.5)
        spec = p.weapon_spec()
        self.add_player_float(f"ОРУЖИЕ: {spec['name']}", WEAPON_COLORS.get(spec["rarity"], CYAN), size=15, life=0.9)
        self.sfx.play("select", 0.7)
        return True

    def update_playing(self, dt):
        self.time += dt
        self.starfield.update(dt)
        keys = self._held_keys()
        p = self.player
        # паралич от луча стазиса: корабль не получает управление
        p.update(dt, _NO_KEYS if self.paralysis_t > 0.0 else keys, self.settings.get("binds"))
        # таймеры активных способностей
        p.bomb_cd = max(0.0, p.bomb_cd - dt)
        p.stasis_cd = max(0.0, p.stasis_cd - dt)
        if p.stasis_t > 0:
            p.stasis_t = max(0.0, p.stasis_t - dt)
        if p.reload_finished is not None:
            self.sfx.play("reload_ready", 0.7)
            p.reload_finished = None
        if self.bind_down(keys, "fire") and p.alive and p.cool <= 0 and p.can_fire():
            self.player_fire()
        # щит-генератор: когда запас щита исчерпан, он восстанавливается по таймеру
        if p.alive and p.upg["shieldgen"] > 0 and p.shield <= 0 and p.shield_timer > 0:
            p.shield_timer -= dt
            if p.shield_timer <= 0:
                p.shield = p.shield_max
                p.shield_timer = 0.0
                self.sfx.play("shield_ready", 0.7)
                self.add_player_float("ЩИТ ГОТОВ", GREEN, size=16, life=1.0)

        self.update_waves(dt)
        self.update_interactives(dt)

        # в «Стазисе» враги и их пули движутся медленнее
        edt = dt * 0.45 if p.stasis_t > 0 else dt
        for e in self.enemies:
            if not e.dead:
                e.update(edt, self)
        for b in self.p_bullets:
            b.update(dt, self.enemies)
        for b in self.e_bullets:
            b.update(edt)
        for pu in self.powerups:
            if not pu.dead:
                pu.update(dt)
        for c in self.coins:
            if not c.dead:
                c.update(dt)

        self.update_blackholes(dt)
        self.collisions()
        self.update_particles(dt)

        self.wave_banner = max(0.0, self.wave_banner - dt)
        self.p_bullets = [b for b in self.p_bullets if not b.dead]
        self.e_bullets = [b for b in self.e_bullets if not b.dead]
        self.enemies = [e for e in self.enemies if not e.dead]
        self.powerups = [pu for pu in self.powerups if not pu.dead]
        self.coins = [c for c in self.coins if not c.dead]

    # ------------------------------------------------------------ интерактив
    def update_interactives(self, dt):
        """Маяки, порталы (новая анимация, без тряски), астероиды и энергоячейки широкого поля."""
        t = self.time
        p = self.player
        # маяки: дрейфуют в своих половинах экрана; импульс — по пролёту сквозь маяк
        for bc in self.beacons:
            bc["cd"] = max(0.0, bc["cd"] - dt)
            bc["x"] = bc["base_x"] + bc["ax"] * math.sin(bc["wx"] * t + bc["ph"])
            bc["y"] = bc["base_y"] + bc["ay"] * math.sin(bc["wy"] * t + bc["ph"] * 1.7)
            if bc["cd"] <= 0 and p.alive and (p.x - bc["x"]) ** 2 + (p.y - bc["y"]) ** 2 <= 34.0 ** 2:
                self.trigger_beacon(bc)
        # порталы: ходят вертикально инверсивно (левый вниз — правый вверх)
        self.portal_lock = max(0.0, self.portal_lock - dt)
        for pt in self.portals:
            pt["y"] = pt["base_y"] + pt["dir"] * pt["amp"] * math.sin(pt["w"] * t)
        if self.portal_lock <= 0 and len(self.portals) == 2 and p.alive:
            portal_r = PORTAL_BASE_RADIUS + 10.0 * int(p.bonus.get("portal_radius", 0))
            for i, pt in enumerate(self.portals):
                if (p.x - pt["x"]) ** 2 + (p.y - pt["y"]) ** 2 <= portal_r ** 2:
                    other = self.portals[1 - i]
                    inward = 52.0 if i == 1 else -52.0
                    p.x = clamp(other["x"] + inward, 26, WIDTH - 26)
                    p.y = clamp(other["y"], HEIGHT * 0.42, HEIGHT - 40)
                    pclvl = int(p.bonus.get("portal_cd", 0))
                    self.portal_lock = 1.2 if pclvl <= 0 else (0.8 if pclvl == 1 else 0.5)
                    p.portal_invuln = max(p.portal_invuln,
                                          PORTAL_BASE_INVULN + 0.5 * int(p.bonus.get("portal_invuln", 0)))
                    self.score += 5
                    self.add_player_float("ПЕРЕНОС!", (200, 140, 255), size=16, life=0.8)
                    # анимация переноса: кольца-вихри в обеих точках, БЕЗ тряски экрана
                    self.portal_fx.append([pt["x"], pt["y"], 0.45, 0.45])
                    self.portal_fx.append([other["x"], other["y"], 0.45, 0.45])
                    self.sfx.play("power", 0.7)
                    break
        for fx in self.portal_fx[:]:
            fx[2] -= dt
            if fx[2] <= 0:
                self.portal_fx.remove(fx)
        # астероиды
        self.ast_spawn_t -= dt
        if self.ast_spawn_t <= 0:
            self.ast_spawn_t = random.uniform(1.6, 2.6)
            ar = random.uniform(18, 32)
            verts = []
            for i in range(9):
                ang = i / 9.0 * math.tau
                rr = ar * random.uniform(0.78, 1.1)
                verts.append((math.cos(ang) * rr, math.sin(ang) * rr))
            ast_hp = max(1, ASTEROID_HP - int(p.bonus.get("ast_hp", 0)))
            self.asteroids.append({"x": random.uniform(ar + 10, WIDTH - ar - 10), "y": -ar - 12.0,
                                   "r": ar, "vy": random.uniform(42, 80), "vx": random.uniform(-22, 22),
                                   "rot": random.uniform(0, math.tau), "rot_s": random.uniform(-1.1, 1.1),
                                   "hp": ast_hp, "max_hp": ast_hp, "verts": verts, "flash": 0.0})
        for a in self.asteroids[:]:
            a["y"] += a["vy"] * dt
            a["x"] = clamp(a["x"] + a["vx"] * dt, a["r"] + 8, WIDTH - a["r"] - 8)
            a["rot"] += a["rot_s"] * dt
            a["flash"] = max(0.0, a["flash"] - dt)
            if a["y"] > HEIGHT + a["r"] + 20:
                self.asteroids.remove(a)
        # энергоячейки: только в боковых полях (+20 очков и +10 HP, не выше максимума)
        if WIDTH > CORE_W + 240:
            self.cell_spawn_t -= dt
            if self.cell_spawn_t <= 0:
                self.cell_spawn_t = random.uniform(6.0, 9.5)
                cx0 = (WIDTH - CORE_W) // 2
                cx1 = cx0 + CORE_W
                side = random.choice((-1, 1))
                if side < 0 and cx0 >= 120:
                    x = random.uniform(52, cx0 - 34)
                elif side > 0 and (WIDTH - cx1) >= 120:
                    x = random.uniform(cx1 + 34, WIDTH - 52)
                else:
                    x = random.choice((72.0, WIDTH - 72.0))
                self.cells.append({"x": x, "y": -22.0, "vy": 56.0, "t": random.uniform(0, 6.28)})
        for cl in self.cells[:]:
            cl["y"] += cl["vy"] * dt
            cl["t"] += dt
            cl["x"] = clamp(cl["x"] + math.sin(cl["t"] * 1.8) * 24.0 * dt, 24, WIDTH - 24)
            if cl["y"] > HEIGHT + 26:
                self.cells.remove(cl)
                continue
            if p.alive and (cl["x"] - p.x) ** 2 + (cl["y"] - p.y) ** 2 <= 30.0 ** 2:
                self.cells.remove(cl)
                self.score += 20
                p.hp = min(p.max_hp, p.hp + 10.0)
                self.add_player_float("+20 · +10 HP", GREEN, size=17, life=1.0)
        # расходящиеся волны импульса маяков
        for sw in self.shockwaves[:]:
            sw[4] -= dt
            if sw[4] <= 0:
                self.shockwaves.remove(sw)
            else:
                prog = 1.0 - sw[4] / sw[5]
                sw[2] = 20.0 + (sw[3] - 20.0) * prog

    def trigger_beacon(self, bc):
        """Импульс маяка: +25 очков; обычных врагов в радиусе сносит, боссу — урон. Апгрейды из магазина."""
        p = self.player
        blvl = int(p.bonus.get("beacon_radius", 0))
        clvl = int(p.bonus.get("beacon_cd", 0))
        dlvl = int(p.bonus.get("beacon_boss", 0))
        radius = BEACON_BASE_RADIUS + 60.0 * blvl
        boss_dmg = BEACON_BASE_BOSS_DMG + 10.0 * dlvl + dlvl * (dlvl - 1)
        bc["cd"] = max(4.0, BEACON_BASE_CD - 1.5 * clvl)
        self.shockwaves.append([bc["x"], bc["y"], 20.0, max(250.0, radius + 10.0), 0.45, 0.45])
        self.score += 25
        self.floats.append(FloatText(bc["x"], bc["y"] - 34, "ИМПУЛЬС!", YELLOW, life=1.0, size=18))
        self.sfx.play("power", 0.8)
        for e in self.enemies[:]:
            if e.dead:
                continue
            if (e.x - bc["x"]) ** 2 + (e.y - bc["y"]) ** 2 <= radius ** 2:
                if e.kind == "boss":
                    self.hit_enemy(e, boss_dmg)
                else:
                    self.hit_enemy(e, e.hp + 1)
        # маяк также снимает вражеские пули в радиусе импульса
        r2 = radius * radius
        killed = 0
        for b in self.e_bullets:
            if b.dead:
                continue
            if (b.x - bc["x"]) ** 2 + (b.y - bc["y"]) ** 2 <= r2:
                b.dead = True
                killed += 1
                spawn_explosion(self.particles, b.x, b.y, b.color,
                                count=4, speed=130.0, life=0.3, size=2.0)
        self.fx_rings.append([bc["x"], bc["y"], 16.0, radius * 0.82, 0.4, 0.4, (255, 248, 205), 2])
        if killed:
            self.score += killed * 2
            self.floats.append(FloatText(bc["x"], bc["y"] - 52,
                                         f"ПУЛИ СНЯТЫ: -{killed}", (255, 225, 130),
                                         life=0.9, size=15))

    def break_asteroid(self, a, give_score=True):
        """Астероид разбит: +15 очков (если не тараном) и осколки бьют врагов. Апгрейды из магазина."""
        if a in self.asteroids:
            self.asteroids.remove(a)
        p = self.player
        slvl = int(p.bonus.get("ast_shard", 0))
        shard_r = ASTEROID_SHARD_RADIUS + 30.0 * slvl
        boss_dmg = ASTEROID_SHARD_BOSS_DMG + 4.0 * slvl + 2.0 * max(0, slvl - 1)
        spawn_explosion(self.particles, a["x"], a["y"], (205, 175, 130), count=22, speed=260, life=0.6, size=3.0)
        self.sfx.play("boom_small", 0.6)
        if give_score:
            self.score += 15
            self.floats.append(FloatText(a["x"], a["y"] - 14, "+15", YELLOW, size=16))
        for e in self.enemies[:]:
            if e.dead:
                continue
            if (e.x - a["x"]) ** 2 + (e.y - a["y"]) ** 2 <= shard_r ** 2:
                if e.kind == "boss":
                    self.hit_enemy(e, boss_dmg)
                else:
                    self.hit_enemy(e, e.hp + 1)

    def draw_interactives_2d(self, w):
        """Отрисовка интерактива в 2D-мире (логические координаты; обёртки масштабируют сами)."""
        t = self.time
        for bc in self.beacons:
            ready = bc["cd"] <= 0
            bx, by = bc["x"], bc["y"]
            pul = 0.5 + 0.5 * math.sin(t * 4.0)
            if ready:
                pg.draw.circle(w, (52, 42, 20), (bx, by), 26)
                pg.draw.circle(w, (255, 200, 90), (bx, by), 24 + 4 * pul, 2)
            else:
                pg.draw.circle(w, (22, 28, 46), (bx, by), 24)
                pg.draw.circle(w, (70, 84, 112), (bx, by), 22, 2)
            base = (255, 200, 90) if ready else (100, 114, 142)
            pg.draw.polygon(w, base, [(bx, by - 13), (bx + 11, by), (bx, by + 13), (bx - 11, by)])
            pg.draw.polygon(w, (20, 22, 40), [(bx, by - 6), (bx + 5, by), (bx, by + 6), (bx - 5, by)])
            lbl = "МАЯК" if ready else f"МАЯК {int(math.ceil(bc['cd']))} с"
            draw_text(w, lbl, 11, base if ready else (110, 124, 150), (bx, by + 24), anchor="midtop")
        # порталы: новая анимация — тёмный овал, спиральные дуги-вихрь и пульсирующее ядро
        for pt in self.portals:
            x, y = pt["x"], pt["y"]
            pul = 0.5 + 0.5 * math.sin(t * 3.0 + pt["vph"])
            pg.draw.ellipse(w, (30, 20, 62), (x - 24, y - 42, 48, 84))
            pg.draw.ellipse(w, (150, 96, 235), (x - 22, y - 40, 44, 80), 2)
            for j in range(3):
                a0 = t * 3.4 + pt["vph"] + j * math.tau / 3.0
                rr = 15 + 3 * j + 2 * pul
                pg.draw.arc(w, (120, 220, 255) if j % 2 else (200, 140, 255),
                            (x - rr, y - rr * 1.7, rr * 2, rr * 3.4), a0, a0 + 1.5, 2)
            core = int(4 + 3 * pul)
            pg.draw.ellipse(w, (190, 140, 255), (x - core // 2, y - core, max(2, core), core * 2))
            draw_text(w, "ПОРТАЛ", 10, (160, 140, 215), (x, y + 48), anchor="midtop")
        # кольца переноса (вихрь портала), без тряски экрана
        for fx in self.portal_fx:
            k = clamp(fx[2] / fx[3], 0.0, 1.0)
            rr = 10 + (1.0 - k) * 46
            col = (int(150 + 80 * k), int(90 + 120 * k), 255)
            pg.draw.ellipse(w, col, (fx[0] - rr * 0.62, fx[1] - rr, max(2, rr * 1.24), rr * 2), 2)
            pg.draw.ellipse(w, (120, 220, 255), (fx[0] - rr * 0.36, fx[1] - rr * 0.62, max(2, rr * 0.72), rr * 1.24), 2)
        # энергоячейки
        for cl in self.cells:
            x, y = cl["x"], cl["y"]
            pul = 0.5 + 0.5 * math.sin(cl["t"] * 5.0)
            pg.draw.circle(w, (24, 62, 46), (x, y), 15)
            pg.draw.circle(w, (110, 240, 150), (x, y), 13 + 2 * pul, 2)
            pg.draw.rect(w, (110, 240, 150), (x - 2, y - 6, 4, 12))
            pg.draw.rect(w, (110, 240, 150), (x - 6, y - 2, 12, 4))
        # астероиды
        for a in self.asteroids:
            ax, ay = a["x"], a["y"]
            cs, sn = math.cos(a["rot"]), math.sin(a["rot"])
            pts = [(ax + cs * vx - sn * vy, ay + sn * vx + cs * vy) for vx, vy in a["verts"]]
            acol = (232, 222, 210) if a["flash"] > 0 else (126, 116, 130)
            pg.draw.polygon(w, acol, pts)
            pg.draw.polygon(w, (80, 72, 90), pts, 2)
            cr = max(2, int(a["r"] * 0.26))
            pg.draw.circle(w, (98, 90, 106), (ax - a["r"] * 0.24, ay - a["r"] * 0.14), cr)
            pg.draw.circle(w, (98, 90, 106), (ax + a["r"] * 0.28, ay + a["r"] * 0.24), max(2, int(cr * 0.7)))
            if a["hp"] < a["max_hp"]:
                bw = int(a["r"] * 1.6)
                abx = ax - bw / 2.0
                aby = ay - a["r"] - 11
                pg.draw.rect(w, (28, 32, 50), (abx - 1, aby - 1, bw + 2, 5), border_radius=2)
                if a["hp"] > 0:
                    pg.draw.rect(w, (205, 192, 160), (abx, aby, max(1, int(bw * a["hp"] / a["max_hp"])), 3), border_radius=2)
        # волны импульса маяков
        for sw in self.shockwaves:
            k = clamp(sw[4] / sw[5], 0.0, 1.0)
            col = (int(255 * (0.45 + 0.55 * k)), int(215 * (0.45 + 0.55 * k)), int(110 * (0.45 + 0.55 * k)))
            pg.draw.circle(w, col, (sw[0], sw[1]), sw[2], 3)
        # фаза после переноса порталом: лёгкое кольцо вокруг корабля (не мигает как при уроне)
        p = self.player
        if p is not None and p.alive and getattr(p, "portal_invuln", 0.0) > 0:
            pul = 0.5 + 0.5 * math.sin(t * 14.0)
            pg.draw.circle(w, (170, 130, 255), (p.x, p.y), int(28 + 3 * pul), 2)
            pg.draw.circle(w, (120, 220, 255), (p.x, p.y), int(22 + 2 * pul), 1)

    def update_particles(self, dt):
        self.particles = [pt for pt in self.particles if pt.update(dt)]
        self.floats = [ft for ft in self.floats if ft.update(dt)]
        for bo in self.bolts[:]:
            bo[4] -= dt
            if bo[4] <= 0:
                self.bolts.remove(bo)
        for m in self.muzzle_fx[:]:
            m["t"] -= dt
            if m["t"] <= 0:
                self.muzzle_fx.remove(m)

    def collisions(self):
        p = self.player

        # Придатки боссов (шлюзы, орудия, сегменты) проверяем РАНЬШЕ корпуса босса:
        # их модели лежат внутри его хитбокса, иначе пули всегда попадали бы в босса
        # (а у «Червя» — в неуязвимую голову) и сломать придатки было бы нельзя.
        attach_kinds = ("bay", "turret", "turret_ult", "worm_seg")
        # Неуязвимая голова «Червя» не перехватывает пули: последний сегмент
        # сидит в её хитбоксе, и пуля должна пройти сквозь голову до сегмента.
        target_order = ([e for e in self.enemies if e.kind in attach_kinds]
                        + [e for e in self.enemies if e.kind not in attach_kinds
                           and not _worm_head_armored(e)])

        # пули игрока по астероидам и врагам (у босса попадание по всей модели, см. hit_test)
        for b in self.p_bullets:
            if b.dead:
                continue
            hit_ast = False
            for a in self.asteroids[:]:
                rr = a["r"] + b.r
                if (b.x - a["x"]) ** 2 + (b.y - a["y"]) ** 2 <= rr * rr:
                    b.dead = True
                    a["hp"] -= 1
                    a["flash"] = 0.08
                    if a["hp"] <= 0:
                        self.break_asteroid(a)
                    hit_ast = True
                    break
            if hit_ast:
                continue
            for e in target_order:
                if e.dead or e in b.hits:
                    continue
                if e.hit_test(b.x, b.y, b.r):
                    b.hits.append(e)
                    self.hit_enemy(e, b.dmg)
                    # взрыв по площади
                    if b.explode > 0:
                        self.explode_at(b.x, b.y, b.dmg * b.explode, skip=e)
                    # цепная молния
                    if b.chain > 0:
                        self.chain_lightning(e, b.dmg * CHAIN_FALLOFF, b.chain, b.hits)
                    # чёрная дыра
                    if b.blackhole > 0:
                        self.blackholes.append({"x": b.x, "y": b.y, "r": BLACKHOLE_RADIUS,
                                                "t": BLACKHOLE_DUR, "dps": b.dmg * 2.0, "tick": 0.0})
                        self.sfx.play("boom_small", 0.7)
                    if b.pierce > 0:
                        b.pierce -= 1
                    else:
                        b.dead = True
                    break

        if not p.alive:
            return

        safe = p.invuln > 0 or getattr(p, "portal_invuln", 0.0) > 0

        # вражеские пули по игроку (урон пули — в жизнях)
        if not safe:
            for b in self.e_bullets:
                if b.dead:
                    continue
                rr = p.radius + b.r
                if (b.x - p.x) ** 2 + (b.y - p.y) ** 2 <= rr * rr:
                    b.dead = True
                    self.player_hit(b.dmg)
                    if not p.alive:
                        return

        # столкновение корпусом
        if not safe:
            for e in self.enemies:
                if e.dead:
                    continue
                if e.hit_test(p.x, p.y, p.radius * 0.75):
                    self.hit_enemy(e, 4)
                    self.player_hit(e.dmg)
                    break

        # таран астероида: −12 HP (со «Лёгкими астероидами» меньше), астероид разбивается без очков
        if not safe:
            ram_dmg = max(4.0, ASTEROID_RAM_DMG - 3.0 * int(p.bonus.get("ast_ram", 0)))
            for a in self.asteroids[:]:
                if (a["x"] - p.x) ** 2 + (a["y"] - p.y) ** 2 <= (a["r"] + p.radius) ** 2:
                    self.player_hit(ram_dmg)
                    self.break_asteroid(a, give_score=False)
                    break

        # подбор бонусов (радиус растёт от «Магнита»)
        for pu in self.powerups:
            if pu.dead:
                continue
            rr = pu.r + 18 * p.pickup_mult
            if (pu.x - p.x) ** 2 + (pu.y - p.y) ** 2 <= rr * rr:
                pu.dead = True
                self.take_powerup(pu)

        # сбор монет (радиус растёт от «Магнита»)
        cr = (p.radius + 16) * p.pickup_mult
        got = 0
        for c in self.coins:
            if c.dead:
                continue
            if (c.x - p.x) ** 2 + (c.y - p.y) ** 2 <= cr * cr:
                c.dead = True
                got += 1
        if got:
            self.run_coins += got
            self.sfx.play("coin", 0.8)

    def hit_enemy(self, e, dmg):
        if e.dead:
            return
        if _worm_head_armored(e):
            # пока живы сегменты (включая дополнительные), голова «Червя» неуязвима
            return
        if e.kind == "boss" and getattr(e, "boss_type", "") == "cerberus" and getattr(e, "enraged", False):
            dmg = dmg * 1.5
        sh = getattr(e, "shield_hp", 0.0)
        if sh > 0.0:
            absorbed = min(sh, dmg)
            e.shield_hp = sh - absorbed
            dmg -= absorbed
            if dmg <= 0.0:
                if e.shield_hp <= 0.0:
                    spawn_explosion(self.particles, e.x, e.y, (140, 255, 190),
                                    count=8, speed=160, life=0.35, size=2.2)
                return
        self._hit_enemy_base(e, dmg)

    def _hit_enemy_base(self, e, dmg):
        if e.dead:
            return
        e.hp -= dmg
        e.hit_flash = 0.09
        if e.hp <= 0:
            self.kill_enemy(e)
        else:
            self.sfx.play("hit", 0.5)

    def explode_at(self, x, y, dmg, skip=None, radius=EXPLODE_RADIUS):
        """Взрыв по площади: урон всем врагам в радиусе (кроме уже поражённого)."""
        self.sfx.play("boom_small", 0.7)
        spawn_explosion(self.particles, x, y, ORANGE, count=18, speed=260, life=0.5, size=3.0)
        self.shake = max(self.shake, 0.12)
        r2 = radius * radius
        for e in list(self.enemies):
            if e.dead or e is skip:
                continue
            if (e.x - x) ** 2 + (e.y - y) ** 2 <= r2 + e.r * e.r:
                self.hit_enemy(e, dmg)

    def chain_lightning(self, src, dmg, jumps, hits):
        """Цепная молния: перескакивает на ближайших врагов в радиусе CHAIN_RADIUS."""
        cur = src
        used = list(hits)
        while jumps > 0:
            nxt, best = None, CHAIN_RADIUS * CHAIN_RADIUS
            for e in self.enemies:
                if e.dead or e in used or _worm_head_armored(e):
                    continue
                d = (e.x - cur.x) ** 2 + (e.y - cur.y) ** 2
                if d <= best:
                    best = d
                    nxt = e
            if nxt is None:
                break
            used.append(nxt)
            self._spawn_bolt(cur.x, cur.y, nxt.x, nxt.y)
            self.hit_enemy(nxt, dmg)
            cur = nxt
            jumps -= 1

    def _spawn_bolt(self, x1, y1, x2, y2):
        """Короткая молния между двумя точками (отрисовывается несколько кадров)."""
        self.bolts.append([x1, y1, x2, y2, 0.14])

    def update_blackholes(self, dt):
        """Воронка «Чёрной дыры»: притягивает врагов и жжёт их, пока живёт."""
        for bh in self.blackholes[:]:
            bh["t"] -= dt
            if bh["t"] <= 0:
                self.blackholes.remove(bh)
                continue
            r2 = bh["r"] * bh["r"]
            for e in self.enemies:
                if e.dead:
                    continue
                dx, dy = bh["x"] - e.x, bh["y"] - e.y
                d2 = dx * dx + dy * dy
                if d2 <= r2 and d2 > 1.0:
                    d = math.sqrt(d2)
                    pull = min(d, BLACKHOLE_PULL * dt)
                    e.base_x = clamp(e.base_x + dx / d * pull, e.r, WIDTH - e.r)
                    e.y = clamp(e.y + dy / d * pull, e.r, HEIGHT + 60)
            bh["tick"] += dt
            if bh["tick"] >= 0.25:
                bh["tick"] -= 0.25
                amt = bh["dps"] * 0.25
                for e in list(self.enemies):
                    if e.dead:
                        continue
                    if (e.x - bh["x"]) ** 2 + (e.y - bh["y"]) ** 2 <= r2 + e.r * e.r:
                        self.hit_enemy(e, amt)

    def kill_enemy(self, e):
        kind = e.kind
        was_dead = e.dead
        if kind == "worm_seg" and not was_dead:
            owner = getattr(e, "owner", None)
            self._kill_enemy_base(e)
            if owner is not None:
                # отваливается ровно один сегмент; оставшиеся сдвигаются к голове
                alive = sorted((s for s in getattr(owner, "segments", []) if not s.dead),
                               key=lambda s: getattr(s, "seg_idx", 0))
                for i, s in enumerate(alive, start=1):
                    s.seg_idx = i
            return
        self._kill_enemy_base(e)
        if kind == "bay" and not was_dead:
            owner = getattr(e, "owner", None)
            if owner is not None and not owner.dead:
                self.floats.append(FloatText(e.x, e.y - 20, "ШЛЮЗ УНИЧТОЖЕН",
                                             (255, 200, 120), life=0.9, size=15))
        elif kind == "splitter" and not was_dead:
            w = self.wave
            cnt = 2 + (1 if random.random() < 0.5 else 0)
            for i in range(cnt):
                sx = clamp(e.x + (i - (cnt - 1) / 2.0) * 34.0, 20.0, WIDTH - 20.0)
                sc = Enemy("scout", sx, ENEMY_SPECS["scout"], 1 + (w - 1) // 7)
                sc.x = sx
                sc.base_x = sx
                sc.y = max(24.0, e.y - 6.0)
                sc.speed *= self.speed_mult
                self.enemies.append(sc)

    def _kill_enemy_base(self, e):
        e.dead = True
        self._batch_kills += 1
        gain = e.spec["score"]
        self.score += gain
        self.add_xp(e.spec["xp"])
        self.floats.append(FloatText(e.x, e.y - 4, f"+{gain}", YELLOW))
        self.floats.append(FloatText(e.x, e.y + 16, f"+{e.spec['xp']} опыта", CYAN, life=0.8, size=13))
        # статистика профиля: убийства и боссы
        self.run_kills += 1
        st = self._profile_stats()
        st["kills"] += 1
        if e.kind == "boss":
            self.run_bosses += 1
            st["bosses"] += 1
            self.floats.append(FloatText(e.x, e.y - 78, "БОСС ПОВЕРЖЕН!", YELLOW, life=1.4, size=22))

        big = e.kind in ("tank", "boss")
        if e.kind == "boss":
            count, speed, life, size = 60, 430, 1.0, 4.0
            self.shake = max(self.shake, 0.4)
        elif big:
            count, speed, life, size = 30, 300, 0.7, 3.4
            self.shake = max(self.shake, 0.15)
        else:
            count, speed, life, size = 16, 230, 0.55, 2.8
        spawn_explosion(self.particles, e.x, e.y, e.spec["color"], count=count, speed=speed, life=life, size=size)
        self.sfx.play("boom" if big else "boom_small", 0.9)

        # выпадение бонусов
        if e.kind == "boss":
            kinds = random.sample(["rapid", "double", "shield", "life"], 3)
            for i, kind in enumerate(kinds):
                self.powerups.append(PowerUp(e.x + (i - 1) * 70, e.y + 10, kind))
        elif random.random() < min(1.0, e.spec["drop"] * self.player.drop_mult):
            kind = random.choices(["rapid", "double", "shield", "life"], weights=[30, 30, 25, 15])[0]
            self.powerups.append(PowerUp(e.x, e.y, kind))

        # монеты: 15% на обычного врага, босс — всегда 10
        self.spawn_coin_drops(e.x, e.y, e.kind)

    def spawn_coin_drops(self, x, y, kind):
        """С шансом 15% враг роняет монеты (разведчик 1, истребитель 2, танк 5); босс — 10 всегда."""
        if kind == "boss":
            n = COIN_DROPS["boss"]
        elif random.random() < COIN_DROP_CHANCE:
            n = COIN_DROPS.get(kind, 1)
        else:
            return 0
        for _ in range(n):
            self.coins.append(Coin(x, y))
        return n

    def take_powerup(self, pu):
        p = self.player
        self.sfx.play("power", 0.8)
        if pu.kind == "rapid":
            p.rapid = (p.rapid + p.rapid_time) if p.rapid > 0 else p.rapid_time
            name, color = "СКОРОСТРЕЛЬНОСТЬ", YELLOW
        elif pu.kind == "double":
            p.double_t = (p.double_t + p.double_time) if p.double_t > 0 else p.double_time
            name, color = "ДВОЙНАЯ АТАКА", CYAN
        elif pu.kind == "shield":
            p.shield = p.shield_max
            p.shield_timer = 0.0
            name, color = "ЩИТ", GREEN
        else:  # life
            p.hp = min(p.hp + LIFE_POWERUP_HEAL, p.max_hp)
            name, color = f"+{LIFE_POWERUP_HEAL} ЗДОРОВЬЯ", PINK
        self.score += 25
        self.add_player_float(name, color, size=18, life=1.0)

    def add_player_float(self, text, color, size=18, life=1.0, step=24):
        """Всплывающая надпись над игроком: новые сообщения встают выше прежних и не перекрывают их."""
        p = self.player
        top = p.y - 36
        for ft in self.floats:
            if abs(ft.x - p.x) <= 90 and p.y - 190 <= ft.y <= p.y - 8:
                top = min(top, ft.y - step)
        self.floats.append(FloatText(p.x, top, text, color, life=life, size=size))

    def player_hit(self, dmg=10):
        p = self.player
        if not p.alive or p.invuln > 0:
            return
        dmg = float(dmg)
        # 1) сначала урон принимает щит, пока в нём есть запас
        if p.shield > 0:
            absorbed = min(p.shield, dmg)
            p.shield -= absorbed
            dmg -= absorbed
            self.sfx.play("hit", 0.8)
            spawn_explosion(self.particles, p.x, p.y, CYAN if p.shield > 0 else GREEN,
                            count=10 if dmg <= 0 else 16, speed=200, life=0.45, size=2.5)
            if p.shield <= 0:
                p.shield = 0.0
                if p.upg["shieldgen"] > 0:
                    p.shield_timer = p.shield_regen
                p.invuln = max(p.invuln, 1.0)
                self.shake = max(self.shake, 0.3)
                self.add_player_float("ЩИТ РАЗБИТ", GREEN, size=18, life=1.0)
            else:
                p.invuln = max(p.invuln, 0.35)
                self.shake = max(self.shake, 0.15)
                self.add_player_float(f"ЩИТ -{int(round(absorbed))}", CYAN, size=16, life=0.9)
            if dmg <= 0:
                return
            # остаток урона проходит в здоровье

        # 2) урон по здоровью
        p.hp -= dmg
        self.shake = max(self.shake, 0.55)
        self.sfx.play("hurt", 0.9)
        spawn_explosion(self.particles, p.x, p.y, ORANGE, count=32, speed=320, life=0.8, size=3.4)
        p.rapid = 0.0
        p.double_t = 0.0
        self.add_player_float(f"-{int(round(dmg))} HP", RED, size=20, life=1.0)
        if p.hp <= 0 and p.upg["phoenix"] > 0 and not p.phoenix_used:
            # легендарное улучшение «Феникс»: одно возрождение за забег
            p.phoenix_used = True
            p.hp = min(PHOENIX_HP, p.max_hp)
            p.invuln = 3.0
            p.x = WIDTH / 2
            p.y = HEIGHT - 90
            self.e_bullets.clear()
            self.sfx.play("levelup", 0.9)
            spawn_explosion(self.particles, p.x, p.y, YELLOW, count=50, speed=380, life=0.9, size=3.6)
            self.add_player_float("ФЕНИКС!", YELLOW, size=24, life=1.4)
            return
        if p.hp <= 0:
            p.hp = 0.0
            p.alive = False
            self.game_over()
        else:
            p.invuln = 1.2

    def game_over(self):
        p = self.player
        spawn_explosion(self.particles, p.x, p.y, RED, count=60, speed=420, life=1.1, size=4.0)
        self.bank_coins()
        self.state = "gameover"
        self.go_timer = 0.0
        self.new_record = self.score > self.highscore and self.score > 0
        if self.new_record:
            self.highscore = self.score
            self.profile["highscore"] = self.highscore
            save_profile(self.profile)
            save_highscore(self.highscore)
        self.sfx.play("gameover", 0.9)

    # ------------------------------------------------------ магазин и экономика
    def bank_coins(self):
        """Переносит собранные за забег монеты в профиль, обновляет статистику и сохраняет."""
        self.last_run_coins = self.run_coins
        st = self._profile_stats()
        st["runs"] += 1
        st["coins_total"] += self.run_coins
        st["best_wave"] = max(st["best_wave"], self.wave)
        st["best_bosses"] = max(st["best_bosses"], self.run_bosses)
        if self.run_coins > 0:
            self.profile["coins"] = self.profile.get("coins", 0) + self.run_coins
            self.run_coins = 0
        self.run_bosses = 0
        save_profile(self.profile)

    def open_shop(self):
        self.state = "shop"
        self.shop_index = 0
        self.shop_scroll = 0
        self.shop_msg = ""
        self.shop_msg_t = 0.0
        self.shop_rects = []

    # ----------------------------------------------------------- персонаж
    def open_character(self):
        self.state = "character"
        self.char_index = 0
        self.char_slot = 0
        self.char_rects = []
        self.char_slot_rects = []
        self.char_msg = ""
        self.char_msg_t = 0.0
        self.back_rect = None
        self.notify_hover(None)

    def char_items(self):
        """Строки экрана персонажа: приобретённое оружие, затем доступные скины."""
        prof = self.profile or {}
        owned = prof.get("weapons") or {}
        out = [("weapon", wk) for wk in WEAPON_KEYS if owned.get(wk) or wk == W_START]
        skins = ["default"] + [sk for sk in ("red", "emerald", "gold")
                               if (prof.get("shop") or {}).get("skin_" + sk, 0) > 0]
        out += [("skin", sk) for sk in skins]
        return out

    def char_activate(self, idx=None):
        items = self.char_items()
        if not items:
            return
        if idx is None:
            idx = self.char_index
        idx %= len(items)
        kind, key = items[idx]
        prof = self.profile
        if kind == "weapon":
            wk = key
            slots = prof.get("weapon_slots")
            if not isinstance(slots, list) or len(slots) < WEAPON_SLOTS:
                slots = [W_START, None]
            slots = [slots[0] if slots[0] in WEAPONS else None,
                     slots[1] if len(slots) > 1 and slots[1] in WEAPONS else None]
            s = 1 if self.char_slot else 0
            other = 1 - s
            if slots[s] == wk:
                self.char_msg, self.char_msg_col = "Это оружие уже в выбранном слоте", DIM
            else:
                old = slots[other]
                if old == wk:
                    # уже в другом слоте — меняем местами
                    slots[s], slots[other] = wk, slots[s]
                    self.char_msg, self.char_msg_col = "Слоты поменяны местами", GREEN
                else:
                    slots[s] = wk
                    self.char_msg, self.char_msg_col = (
                        f"Слот {s + 1}: {WEAPONS[wk]['name']}", GREEN)
                if not slots[0]:
                    slots[0], slots[1] = (slots[1], None) if slots[1] else (W_START, None)
                prof["weapon_slots"] = slots
                save_profile(prof)
            self.sfx.play("power", 0.7)
        else:
            prof["skin"] = key
            save_profile(prof)
            name = {"default": "Базовый", "red": "«Алый страж»",
                    "emerald": "«Изумруд»", "gold": "«Золотой»"}.get(key, key)
            self.char_msg, self.char_msg_col = f"Скин: {name}", GREEN
            self.sfx.play("power", 0.7)
        self.char_msg_t = 1.6

    def on_key_character(self, ev):
        k = ev.key
        items = self.char_items()
        n = len(items)
        if k in (pg.K_ESCAPE, pg.K_BACKSPACE):
            self.go_title()
        elif k in (pg.K_UP, pg.K_w) and n:
            self.char_index = (self.char_index - 1) % n
            self.notify_hover(("char", self.char_index))
        elif k in (pg.K_DOWN, pg.K_s) and n:
            self.char_index = (self.char_index + 1) % n
            self.notify_hover(("char", self.char_index))
        elif k in (pg.K_LEFT, pg.K_a, pg.K_RIGHT, pg.K_d):
            self.char_slot = 1 - self.char_slot
            self.sfx.play("hover", 0.8)
        elif k in (pg.K_RETURN, pg.K_KP_ENTER, pg.K_SPACE):
            self.char_activate(self.char_index)

    def buy_shop_item(self, idx):
        if not (0 <= idx < len(SHOP)):
            return
        item = SHOP[idx]
        prof = self.profile
        # --- оружие: покупается один раз, ставится в слот (пустой — автоматически) ---
        if item.get("weapon"):
            wk = item["weapon"]
            if wk not in WEAPONS:
                return
            prof.setdefault("weapons", {W_START: 1})
            prof.setdefault("weapon_slots", [W_START, None])
            if prof["weapons"].get(wk):
                self.shop_msg, self.shop_msg_col = "Уже куплено — установите в меню «Персонаж»", DIM
                self.shop_msg_t = 1.6
                return
            price = item["prices"][0]
            if prof["coins"] < price:
                self.shop_msg, self.shop_msg_col = "Не хватает монет!", RED
                self.shop_msg_t = 1.6
                self.sfx.play("hit", 0.7)
                return
            prof["coins"] -= price
            prof["weapons"][wk] = 1
            slots = prof["weapon_slots"]
            while len(slots) < WEAPON_SLOTS:
                slots.append(None)
            placed = ""
            if wk not in slots:
                for i in range(WEAPON_SLOTS):
                    if not slots[i]:
                        slots[i] = wk
                        placed = f" · в слот {i + 1}"
                        break
            if not any(slots):
                slots[0] = W_START
            save_profile(prof)
            self.shop_msg, self.shop_msg_col = f"Куплено: {item['name']}{placed}", GREEN
            self.shop_msg_t = 1.6
            self.sfx.play("power", 0.8)
            return
        lvl = prof["shop"].get(item["key"], 0)
        if lvl >= item["max"]:
            # купленный скин можно надеть или снять
            if item.get("skin"):
                if prof.get("skin") == item["skin"]:
                    prof["skin"] = "default"
                    self.shop_msg, self.shop_msg_col = "Скин снят", DIM
                else:
                    prof["skin"] = item["skin"]
                    self.shop_msg, self.shop_msg_col = "Скин надет", GREEN
                save_profile(prof)
                self.sfx.play("power", 0.7)
                self.shop_msg_t = 1.6
            elif item.get("view"):
                # купленный «Панорамный визор» переключает вид боя 2D ↔ 2.5D
                if self.toggle_view():
                    self.shop_msg = "Вид боя: 2.5D" if self.view_mode() == "25d" else "Вид боя: 2D"
                    self.shop_msg_col = GREEN
                    self.shop_msg_t = 1.6
            return
        price = item["prices"][lvl]
        if prof["coins"] < price:
            self.shop_msg, self.shop_msg_col = "Не хватает монет!", RED
            self.shop_msg_t = 1.6
            self.sfx.play("hit", 0.7)
            return
        prof["coins"] -= price
        prof["shop"][item["key"]] = lvl + 1
        if item.get("skin"):
            prof["skin"] = item["skin"]
        bought = f"Куплено: {item['name']}"
        if item.get("view"):
            prof["view"] = "25d"
            bought += " · вид 2.5D включён"
        save_profile(prof)
        self.shop_msg, self.shop_msg_col = bought, GREEN
        self.shop_msg_t = 1.6
        self.sfx.play("power", 0.8)

    # ------------------------------------------------------- активные способности
    def use_bomb(self):
        p = self.player
        if not p.alive or not p.has_bomb or p.bomb_cd > 0 or self.state != "playing" or self.paralysis_t > 0.0:
            return
        p.bomb_cd = 30.0
        self.e_bullets.clear()
        self.shake = max(self.shake, 0.6)
        self.sfx.play("boom", 1.0)
        self.add_player_float("АВАРИЙНЫЙ ЗАЛП!", YELLOW, size=22, life=1.3)
        spawn_explosion(self.particles, p.x, p.y, CYAN, count=26, speed=430, life=0.6, size=3.0)
        for e in list(self.enemies):
            if e.dead:
                continue
            spawn_explosion(self.particles, e.x, e.y, YELLOW, count=10, speed=260, life=0.5, size=2.8)
            self.hit_enemy(e, 12)
        # анимация активации: кольца, искры и вспышка экрана
        self.shockwaves.append([p.x, p.y, 16.0, 300.0, 0.55, 0.55])
        self.shockwaves.append([p.x, p.y, 10.0, 175.0, 0.36, 0.36])
        self.fx_rings.append([p.x, p.y, 28.0, 340.0, 0.5, 0.5, (255, 228, 140), 5])
        self.fx_rings.append([p.x, p.y, 18.0, 205.0, 0.34, 0.34, (255, 250, 220), 3])
        spawn_explosion(self.particles, p.x, p.y, (255, 225, 130),
                        count=36, speed=520.0, life=0.7, size=3.2)
        self.fx_flash_col = (255, 240, 180)
        self.fx_flash_dur = 0.32
        self.fx_flash_t = self.fx_flash_dur

    def use_stasis(self):
        p = self.player
        if not p.alive or not p.has_stasis or p.stasis_cd > 0 or self.state != "playing" or self.paralysis_t > 0.0:
            return
        p.stasis_cd = 40.0
        p.stasis_t = 4.0
        self.sfx.play("stasis", 0.9)
        self.add_player_float("СТАЗИС!", CYAN, size=22, life=1.2)
        self.fx_rings.append([p.x, p.y, 24.0, 285.0, 0.55, 0.55, (120, 220, 255), 5])
        self.fx_rings.append([p.x, p.y, 12.0, 150.0, 0.36, 0.36, (220, 250, 255), 3])
        spawn_explosion(self.particles, p.x, p.y, (150, 230, 255),
                        count=30, speed=380.0, life=0.75, size=2.8)
        self.fx_flash_col = (150, 220, 255)
        self.fx_flash_dur = 0.42
        self.fx_flash_t = self.fx_flash_dur

    def update(self, dt):
        self.shake = max(0.0, self.shake - dt)
        # эффекты способностей и боссов, паралич, уведомления тикают только в бою
        # (и на экране смерти): на паузе и при выборе улучшений время для них замирает
        if self.state in ("playing", "gameover"):
            if self.toast_t > 0.0:
                self.toast_t = max(0.0, self.toast_t - dt)
            if self.paralysis_t > 0.0:
                self.paralysis_t = max(0.0, self.paralysis_t - dt)
            for rg in self.fx_rings[:]:
                rg[4] -= dt
                if rg[4] <= 0.0:
                    self.fx_rings.remove(rg)
            if self.fx_flash_t > 0.0:
                self.fx_flash_t = max(0.0, self.fx_flash_t - dt)
        if self.fade > 0.0 and self.fade_dir < 0:
            self.fade = max(0.0, self.fade - dt / FADE_DUR)
            if self.fade <= 0.0:
                self.fade = 0.0
                self.fade_dir = 0
        if self.state == "title":
            self.starfield.update(dt)
            self.update_decor(dt)
            self.title_msg_t = max(0.0, self.title_msg_t - dt)
        elif self.state == "playing":
            self.update_playing(dt)
            if self.view_mode() == "25d":
                self.p3d.tick(dt, 0.45 if self.player.stasis_t > 0 else 1.0)
        elif self.state == "shop":
            self.starfield.update(dt)
            self.shop_msg_t = max(0.0, self.shop_msg_t - dt)
        elif self.state in ("stats", "howto", "settings", "profiles", "confirm_exit", "keybinds", "character"):
            self.starfield.update(dt)
            self.update_decor(dt)
            if self.state == "profiles":
                self.prof_msg_t = max(0.0, self.prof_msg_t - dt)
            elif self.state == "character":
                self.char_msg_t = max(0.0, self.char_msg_t - dt)
            elif self.state == "keybinds":
                self.bind_msg_t = max(0.0, self.bind_msg_t - dt)
            elif self.state == "settings":
                self.set_msg_t = max(0.0, self.set_msg_t - dt)
        elif self.state == "gameover":
            self.go_timer += dt
            self.starfield.update(dt)
            self.update_particles(dt)

    # --------------------------------------------------------------- отрисовка
    def draw_menu_background(self):
        """Широкий фон меню: звёздное поле на всё поле (колонка меню рисуется поверх)."""
        set_render(self.k, 0.0, 0.0)
        self.screen.fill(BG)
        self.starfield.draw(self.screen)

    def draw_in_column(self, fn):
        """Рисует интерфейс меню в центрированной колонке 540 (логические координаты 0..540)."""
        global WIDTH
        saved = WIDTH
        st = pg._ss_render
        old = (st.scale, st.ox, st.oy)
        WIDTH = CORE_W
        set_render(self.k, (self.W - CORE_W) / 2.0, 0.0)
        try:
            fn()
        finally:
            WIDTH = saved
            st.scale, st.ox, st.oy = old

    def fill_overlay(self, s, rgba):
        """Полупрозрачная заливка всего холста (независимо от масштаба и колонки)."""
        w, h = s.get_size()
        key = (w, h, rgba)
        ov = self._ov_cache.get(key)
        if ov is None:
            ov = pg.Surface((w, h), pg.SRCALPHA)
            ov.fill(rgba)
            if len(self._ov_cache) > 16:
                self._ov_cache.clear()
            self._ov_cache[key] = ov
        s.blit(ov, (0, 0))

    def draw_menu_state(self):
        if self.state == "title":
            self.draw_title()
        elif self.state == "character":
            self.draw_character()
        elif self.state == "shop":
            self.draw_shop()
        elif self.state == "stats":
            self.draw_stats()
        elif self.state == "howto":
            self.draw_howto()
        elif self.state == "settings":
            self.draw_settings()
        elif self.state == "keybinds":
            self.draw_keybinds()
        elif self.state == "profiles":
            self.draw_profiles()
        elif self.state == "confirm_exit":
            self.draw_title()
            self.draw_confirm_exit()

    def draw(self):
        try:
            if self.state in MENU_SCREENS or self.state == "shop":
                self.draw_menu_background()
                self.draw_in_column(self.draw_menu_state)
                self.draw_fade()
                return
            set_render(self.k, 0.0, 0.0)
            self.draw_world()
            ox = oy = 0
            if self.shake > 0 and self.settings.get("shake", True):
                mag = 12.0 * min(1.0, self.shake / 0.55)
                ox = random.uniform(-mag, mag)
                oy = random.uniform(-mag, mag)
            self.screen.fill((0, 0, 0))
            self.screen.blit(self.world, (rx(ox), ry(oy)))
            if self.player.stasis_t > 0 and self.state == "playing":
                self.screen.blit(self.stasis_overlay, (0, 0))
            self.draw_hud()
            if self.wave_banner > 0 and self.state == "playing":
                self.draw_banner()
            if self.state == "paused":
                self.draw_in_column(self.draw_pause)
            elif self.state == "levelup":
                self.draw_in_column(self.draw_levelup)
            elif self.state == "gameover":
                self.draw_in_column(self.draw_gameover)
            self.draw_fade()
        finally:
            set_render(1.0, 0.0, 0.0)
        self.draw_ability_fx()
        self.draw_toast()

    def draw_fade(self):
        if self.fade <= 0.0:
            return
        st = pg._ss_render
        old = (st.scale, st.ox, st.oy)
        st.scale, st.ox, st.oy = 1.0, 0.0, 0.0
        try:
            ov = pg.Surface(self.screen.get_size())
            ov.fill((0, 0, 0))
            ov.set_alpha(int(255 * clamp(self.fade, 0.0, 1.0)))
            self.screen.blit(ov, (0, 0))
        finally:
            st.scale, st.ox, st.oy = old

    def draw_back_button(self, s):
        r = pg.Rect(14, 12, 104, 30)
        self.back_rect = r
        pg.draw.rect(s, (14, 22, 44), r, border_radius=8)
        pg.draw.rect(s, (56, 72, 108), r, 1, border_radius=8)
        draw_text(s, "← НАЗАД", 13, (185, 198, 224), r.center, anchor="center")
        return r

    def draw_world(self):
        if self.view_mode() == "25d":
            self.p3d.draw()
        else:
            self.draw_world_2d()
        self.draw_world_fx()

    def draw_world_2d(self):
        w = self.world
        w.fill(BG)
        self.starfield.draw(w)
        for bh in self.blackholes:
            self.draw_blackhole_2d(w, bh)
        for pu in self.powerups:
            draw_powerup(w, pu)
        for c in self.coins:
            draw_coin(w, c)
        for e in self.enemies:
            draw_enemy(w, e)
        for b in self.p_bullets:
            b.draw(w)
        for b in self.e_bullets:
            b.draw(w)
        for bo in self.bolts:
            self.draw_bolt_2d(w, bo)
        self.draw_interactives_2d(w)
        p = self.player
        if p.alive and not (p.invuln > 0 and int(p.invuln * 12) % 2 == 1):
            draw_player_ship(w, p.x, p.y + p.recoil, self.time, p.shield > 0, SKINS.get(p.skin, SKINS["default"]))
        for m in self.muzzle_fx:
            draw_muzzle_style(w, m["x"], m["y"], m["key"], clamp(m["t"] / m["dur"], 0.0, 1.0))
        for pt in self.particles:
            pt.draw(w)
        for ft in self.floats:
            ft.draw(w)

    def draw_blackhole_2d(self, w, bh):
        k = clamp(bh["t"] / BLACKHOLE_DUR, 0.0, 1.0)
        r = int(bh["r"] * 0.55 * (0.65 + 0.35 * k))
        cx, cy = int(bh["x"]), int(bh["y"])
        for i, rr in enumerate((int(r * 1.15), int(r * 0.8), int(r * 0.45))):
            col = (70 + 30 * i, 40 + 20 * i, 130 + 40 * i)
            pg.draw.circle(w, col, (cx, cy), max(2, rr), 2)
        pg.draw.circle(w, (8, 4, 18), (cx, cy), max(2, int(r * 0.32)))
        ang = self.time * 5.0
        for i in range(3):
            a = ang + i * math.tau / 3.0
            px = cx + math.cos(a) * r * 0.62
            py = cy + math.sin(a) * r * 0.36
            pg.draw.circle(w, (190, 140, 255), (int(px), int(py)), 2)

    def draw_bolt_2d(self, w, bo):
        x1, y1, x2, y2, t = bo
        k = clamp(t / 0.14, 0.0, 1.0)
        col = (int(120 + 110 * k), int(210 + 40 * k), 255)
        mx = (x1 + x2) / 2.0 + (y2 - y1) * 0.08
        my = (y1 + y2) / 2.0 - (x2 - x1) * 0.08
        pg.draw.lines(w, (80, 170, 255), False, [(x1, y1), (mx, my), (x2, y2)], 4)
        pg.draw.lines(w, col, False, [(x1, y1), (mx, my), (x2, y2)], 2)

    def draw_menu_decor(self, s, t):
        # планета в правом верхнем углу (позади логотипа)
        px, py, pr = WIDTH - 74, 86, 46
        pg.draw.circle(s, (14, 24, 56), (px, py), pr)
        pg.draw.circle(s, (26, 44, 92), (px - 5, py - 5), pr - 9)
        pg.draw.circle(s, (36, 58, 112), (px - 12, py - 14), pr - 24)
        pg.draw.ellipse(s, (62, 98, 156), pg.Rect(px - pr - 16, py - 10, (pr + 16) * 2, 20), 2)
        # полупрозрачные летающие враги
        layer = self.decor_layer
        layer.fill((0, 0, 0, 0))
        for e in self.decor_enemies:
            draw_enemy(layer, e)
        layer.set_alpha(95)
        s.blit(layer, (0, 0))

    def draw_sound_icon(self, s, x, y):
        col = (120, 130, 155) if self.sfx.muted else CYAN
        pg.draw.polygon(s, col, [(x - 12, y - 4), (x - 8, y - 4), (x - 3, y - 8), (x - 3, y + 8), (x - 8, y + 4), (x - 12, y + 4)])
        if self.sfx.muted:
            pg.draw.line(s, RED, (x + 1, y - 4), (x + 9, y + 4), 2)
            pg.draw.line(s, RED, (x + 1, y + 4), (x + 9, y - 4), 2)
        else:
            for rr in (4, 8):
                pg.draw.arc(s, col, (x - 3, y - rr, rr * 2, rr * 2), -0.8, 0.8, 2)

    def draw_view_button(self, s):
        """Кнопка-переключатель вида боя на титульном экране (клик или V)."""
        unlocked = self.view_unlocked()
        mode = self.view_mode()
        if unlocked:
            txt = f"ВИД БОЯ: {'2.5D' if mode == '25d' else '2D'}   ·   V"
        else:
            txt = "ВИД БОЯ: 2D   ·   2.5D — В МАГАЗИНЕ"
        # ширина кнопки подстраивается под текст, чтобы он не упирался в края
        tw = get_font(13).size(txt)[0]
        bw = max(236, tw + 44)
        r = pg.Rect((WIDTH - bw) // 2, 606, bw, 30)
        self.view_btn_rect = r
        if unlocked:
            hi = r.collidepoint(self.mouse_pos)
            pg.draw.rect(s, (22, 48, 92) if hi else (14, 24, 50), r, border_radius=15)
            pg.draw.rect(s, CYAN if hi else (80, 140, 200), r, 2 if hi else 1, border_radius=15)
            col = WHITE
        else:
            pg.draw.rect(s, (10, 16, 34), r, border_radius=15)
            pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=15)
            col = (150, 160, 185)
        draw_text(s, txt, 13, col, r.center, anchor="center")

    def draw_title(self):
        s = self.screen
        t = pg.time.get_ticks() / 1000.0
        self.draw_menu_decor(s, t)

        # пульсирующее свечение логотипа
        pulse = 0.5 + 0.5 * math.sin(t * 2.2)
        glow = (int(30 + 26 * pulse), int(98 + 34 * pulse), int(150 + 40 * pulse))
        draw_glow_text(s, "ЗВЁЗДНЫЙ", 48, (235, 248, 255), (WIDTH // 2, 84), glow)
        draw_glow_text(s, "ПАТРУЛЬ", 62, CYAN, (WIDTH // 2, 146), glow)
        draw_text(s, "космический шутер", 18, DIM, (WIDTH // 2, 200), anchor="center")

        # демонстрационный корабль (в надетом скине)
        skin = SKINS.get(self.profile.get("skin", "default"), SKINS["default"])
        sx = WIDTH - 74 + math.sin(t * 0.9) * 14
        sy = 172 + math.sin(t * 1.7) * 6
        draw_player_ship(s, sx, sy, t, False, skin)

        # кнопки меню
        self.menu_rects = []
        bw, bh, gap = 300, 40, 6
        x0 = (WIDTH - bw) // 2
        y = 230
        for i, (key, label) in enumerate(MENU_ITEMS):
            r = pg.Rect(x0, y, bw, bh)
            self.menu_rects.append(r)
            selected = (i == self.menu_index)
            if selected:
                p2 = 0.5 + 0.5 * math.sin(t * 5.0)
                pg.draw.rect(s, (22, 48, 92), r, border_radius=12)
                pg.draw.rect(s, (90 + int(50 * p2), 195, 255), r, 2, border_radius=12)
                pg.draw.circle(s, CYAN, (r.x + 20, r.centery), 4)
                draw_text(s, label, 22, WHITE, (r.centerx, r.centery - 1), anchor="center")
            else:
                pg.draw.rect(s, (10, 16, 34), r, border_radius=12)
                pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=12)
                draw_text(s, label, 20, (180, 194, 222), (r.centerx, r.centery - 1), anchor="center")
            y += bh + gap

        # переключатель вида боя (2D / 2.5D)
        self.draw_view_button(s)

        # нижняя информация: профиль, рекорд и монеты
        prof = self.profile
        info_y = 652
        draw_text(s, f"Профиль: {prof.get('name', 'Игрок')}", 15, (150, 175, 215), (WIDTH // 2, info_y), anchor="center")
        rec = f"Рекорд: {self.highscore}" if self.highscore > 0 else "Рекорд: —"
        draw_text(s, f"{rec}   ·   Монеты: {prof.get('coins', 0)}", 15, YELLOW, (WIDTH // 2, info_y + 22), anchor="center")
        draw_text(s, "↑ ↓ / мышь — выбор      ENTER — подтвердить", 12, (120, 130, 155), (WIDTH // 2, 712), anchor="center")
        if self.title_msg and self.title_msg_t > 0:
            draw_text(s, self.title_msg, 13, self.title_msg_col, (WIDTH // 2, 696), anchor="center")

        # версия в углу и значок звука
        draw_text(s, f"v{VERSION}", 12, (95, 105, 130), (10, HEIGHT - 14), anchor="midleft")
        self.draw_sound_icon(s, WIDTH - 22, HEIGHT - 15)

    # --------------------------------------------------------- экраны меню
    def draw_stats(self):
        s = self.screen
        prof = self.profile
        st = prof.get("stats", dict(DEFAULT_STATS))
        self.draw_back_button(s)
        draw_glow_text(s, "СТАТИСТИКА", 30, WHITE, (WIDTH // 2, 46), (60, 110, 170))
        draw_text(s, f"Профиль: {prof.get('name', 'Игрок')}", 15, (150, 175, 215), (WIDTH // 2, 80), anchor="center")

        rows_rec = [
            ("Лучший счёт", fmt_num(prof.get("highscore", 0))),
            ("Лучшая волна", str(st.get("best_wave", 0))),
            ("Забегов сыграно", str(st.get("runs", 0))),
            ("Монет всего собрано", str(st.get("coins_total", 0))),
            ("Монет в кошельке", str(prof.get("coins", 0))),
        ]
        rows_war = [
            ("Всего убито врагов", str(st.get("kills", 0))),
            ("Всего убито боссов", str(st.get("bosses", 0))),
            ("Боссов за лучшую сессию", str(st.get("best_bosses", 0))),
        ]
        bottom = self.draw_stat_block(s, "РЕКОРДЫ", rows_rec, 104)
        self.draw_stat_block(s, "БОЙ И БОССЫ", rows_war, bottom + 14)
        draw_text(s, "ESC — назад", 14, (140, 150, 175), (WIDTH // 2, 730), anchor="center")

    def draw_stat_block(self, s, title, rows, y):
        x, w = 46, WIDTH - 92
        h = 42 + len(rows) * 31 + 6
        panel = pg.Rect(x, y, w, h)
        pg.draw.rect(s, (12, 18, 38), panel, border_radius=14)
        pg.draw.rect(s, (56, 72, 108), panel, 2, border_radius=14)
        draw_text(s, title, 14, CYAN, (x + 18, y + 12))
        ry = y + 42
        for name, val in rows:
            draw_text(s, name, 16, (190, 200, 222), (x + 18, ry))
            draw_text(s, val, 18, WHITE, (x + w - 18, ry - 1), anchor="topright")
            pg.draw.line(s, (30, 40, 68), (x + 18, ry + 26), (x + w - 18, ry + 26), 1)
            ry += 31
        return panel.bottom

    def draw_howto(self):
        s = self.screen
        self.draw_back_button(s)
        draw_glow_text(s, "КАК ИГРАТЬ", 30, WHITE, (WIDTH // 2, 46), (60, 110, 170))
        sections = [
            ("УПРАВЛЕНИЕ", [
                f"• Влево: {self.bind_text('left')} · Вправо: {self.bind_text('right')} · Вверх: {self.bind_text('up')} · Вниз: {self.bind_text('down')}.",
                f"• {self.bind_text('fire')} — огонь; {self.bind_text('bomb')} — залп, {self.bind_text('stasis')} — стазис (если куплены).",
                "• P/ESC — пауза, M — звук. Клавиши меняются в «Настройках».",
                "• Геймпад: стик/D-pad — движение, A — огонь, B — залп, X — стазис, Y/LB/RB — оружие, Start — пауза.",
                "• Меню: A — выбор, B — назад; пауза: B/Back — выйти; кнопки — в «Настройках».",
            ]),
            ("ВРАГИ И БОНУСЫ", [
                "• Разведчик — быстрый и хрупкий, стреляет прицельно.",
                "• Истребитель — пара выстрелов, крепче разведчика.",
                "• Танк — медленный, много жизней, роняет 5 монет.",
                "• Босс — каждая 5-я волна: всегда 10 монет и 3 бонуса.",
                "• Щит поглощает урон (запас 50), «+1 жизнь» лечит 25 HP.",
                "• Бонусы: скорострельность, двойная атака, щит, +25 здоровья.",
            ]),
            ("УЛУЧШЕНИЯ", [
                "• За каждый уровень — выбор 1 из 3 карточек пассивных улучшений.",
                "• Редкости: обычные, редкие, эпические, легендарные. Эпические и легендарные выпадают крайне редко.",
                "• «Феникс» (легендарное) — одно возрождение за забег с 60 здоровья.",
            ]),
            ("МАГАЗИН И ПРОФИЛИ", [
                "• Монеты падают с врагов (шанс 15%), с босса — всегда 10.",
                "• Товары: здоровье, урон, бонусы, пассивки, скины, оружие.",
                "• Монеты, покупки, рекорды и статистика — в профиле.",
                "• Список магазина листается колесиком мыши (LB/RB на геймпаде).",
            ]),
        ]
        y = 86
        for title, lines in sections:
            y = self.draw_info_block(s, title, lines, y) + 8
        draw_text(s, "ESC — назад", 14, (140, 150, 175), (WIDTH // 2, 738), anchor="center")

    def draw_info_block(self, s, title, lines, y):
        x, w = 36, WIDTH - 72
        df = get_font(14, False)
        wrapped = []
        for ln in lines:
            wrapped.extend(wrap_text(ln, df, w - 32))
        h = 36 + len(wrapped) * 19 + 12
        panel = pg.Rect(x, y, w, h)
        pg.draw.rect(s, (12, 18, 38), panel, border_radius=12)
        pg.draw.rect(s, (56, 72, 108), panel, 2, border_radius=12)
        draw_text(s, title, 14, CYAN, (x + 16, y + 11))
        ty = y + 36
        sc = pg._ss_render.scale
        dfs = get_font(max(8, int(round(14 * sc))), False)
        for ln in wrapped:
            img = dfs.render(ln, True, (200, 210, 230))
            s.blit(img, rp(x + 16, ty))
            ty += 19
        return panel.bottom

    def draw_settings(self):
        s = self.screen
        self.draw_back_button(s)
        draw_glow_text(s, "НАСТРОЙКИ", 30, WHITE, (WIDTH // 2, 46), (60, 110, 170))
        draw_text(s, f"Профиль: {self.profile.get('name', 'Игрок')}", 14, DIM, (WIDTH // 2, 82), anchor="center")

        self.set_rects = []
        x, w, h, gap = 56, WIDTH - 112, 52, 12
        y = 128
        vol = self.settings.get("volume", 1.0)
        unlocked = self.view_unlocked()
        rows = [
            ("Громкость", f"{int(round(vol * 100))}%"),
            ("Тряска экрана", "ВКЛ" if self.settings.get("shake", True) else "ВЫКЛ"),
            ("Экран", "ПОЛНЫЙ ЭКРАН" if self.fullscreen else "ОКНО"),
            ("Вид боя", ("2.5D" if self.view_mode() == "25d" else "2D") if unlocked else "ЗАКРЫТО"),
            ("Управление", "НАСТРОИТЬ ›"),
            ("Назад", ""),
        ]
        for i, (label, val) in enumerate(rows):
            r = pg.Rect(x, y, w, h)
            self.set_rects.append(r)
            sel = (i == self.set_index)
            if sel:
                pg.draw.rect(s, (22, 48, 92), r, border_radius=12)
                pg.draw.rect(s, CYAN, r, 2, border_radius=12)
            else:
                pg.draw.rect(s, (10, 16, 34), r, border_radius=12)
                pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=12)
            if i == 5:
                draw_text(s, "← НАЗАД", 20, WHITE if sel else (180, 192, 218), r.center, anchor="center")
            else:
                draw_text(s, label, 18, WHITE if sel else (200, 210, 230), (r.x + 18, r.centery), anchor="midleft")
                if i == 0:
                    bx0, bx1 = r.x + 170, r.right - 86
                    pg.draw.rect(s, (30, 40, 68), (bx0, r.centery - 5, bx1 - bx0, 10), border_radius=5)
                    frac = clamp(vol, 0.0, 1.0)
                    if frac > 0:
                        pg.draw.rect(s, CYAN, (bx0, r.centery - 5, max(2, int((bx1 - bx0) * frac)), 10), border_radius=5)
                    pg.draw.circle(s, WHITE, (bx0 + int((bx1 - bx0) * frac), r.centery), 7)
                if i == 3 and not unlocked:
                    vcol = (215, 150, 130) if sel else (150, 112, 105)
                else:
                    vcol = CYAN if sel else (170, 180, 205)
                draw_text(s, val, 16 if i == 4 else 18, vcol, (r.right - 18, r.centery), anchor="midright")
            y += h + gap

        hint_y = y + 20
        draw_text(s, "← → — изменить (громкость шагом 10%)", 15, (150, 160, 185), (WIDTH // 2, hint_y), anchor="center")
        draw_text(s, "ENTER — переключить / открыть, ESC — назад", 15, (150, 160, 185), (WIDTH // 2, hint_y + 24), anchor="center")
        if self.set_msg and self.set_msg_t > 0:
            draw_text(s, self.set_msg, 13, self.set_msg_col, (WIDTH // 2, hint_y + 56), anchor="center")
        else:
            draw_text(s, "Настройки сохраняются автоматически", 12, (110, 120, 145), (WIDTH // 2, hint_y + 56), anchor="center")

    def draw_keybinds(self):
        s = self.screen
        self.draw_back_button(s)
        draw_glow_text(s, "УПРАВЛЕНИЕ", 30, WHITE, (WIDTH // 2, 46), (60, 110, 170))

        # вкладки: клавиатура / геймпад
        self.bind_tab_rects = []
        tabs = (("keys", "КЛАВИАТУРА"), ("pad", "ГЕЙМПАД"))
        tw, th, tgap = 186, 30, 10
        tx0 = (WIDTH - (tw * len(tabs) + tgap * (len(tabs) - 1))) // 2
        for i, (tkey, tlabel) in enumerate(tabs):
            tr = pg.Rect(tx0 + i * (tw + tgap), 82, tw, th)
            self.bind_tab_rects.append((tkey, tr))
            is_cur = (self.bind_tab == tkey)
            hi = tr.collidepoint(self.mouse_pos)
            if is_cur:
                pg.draw.rect(s, (22, 48, 92), tr, border_radius=9)
                pg.draw.rect(s, CYAN, tr, 2, border_radius=9)
                tcol = WHITE
            else:
                pg.draw.rect(s, (12, 18, 38), tr, border_radius=9)
                pg.draw.rect(s, (56, 72, 108), tr, 2 if hi else 1, border_radius=9)
                tcol = (185, 198, 224)
            draw_text(s, tlabel, 14, tcol, tr.center, anchor="center")

        is_pad = (self.bind_tab == "pad")
        if is_pad:
            draw_text(s, "Выберите действие и нажмите кнопку геймпада", 13, DIM, (WIDTH // 2, 128), anchor="center")
            actions = PAD_BIND_ACTIONS
        else:
            draw_text(s, "Выберите действие и нажмите новую клавишу", 13, DIM, (WIDTH // 2, 128), anchor="center")
            actions = BIND_ACTIONS

        self.bind_rows = []
        n = len(actions)
        x, w, h, gap = 46, WIDTH - 92, 42, 6
        y = 148
        t = pg.time.get_ticks() / 1000.0
        for i, (action, label) in enumerate(actions):
            r = pg.Rect(x, y, w, h)
            self.bind_rows.append(r)
            sel = (i == self.bind_index and self.bind_mode is None)
            waiting = (self.bind_mode == action)
            if waiting:
                pg.draw.rect(s, (46, 36, 22), r, border_radius=10)
                pg.draw.rect(s, YELLOW, r, 2, border_radius=10)
            elif sel:
                pg.draw.rect(s, (22, 48, 92), r, border_radius=10)
                pg.draw.rect(s, CYAN, r, 2, border_radius=10)
            else:
                pg.draw.rect(s, (10, 16, 34), r, border_radius=10)
                pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=10)
            draw_text(s, label, 17, WHITE if (sel or waiting) else (200, 210, 230), (r.x + 16, r.centery), anchor="midleft")
            if waiting:
                blink = 0.5 + 0.5 * math.sin(t * 8.0)
                wait_txt = "НАЖМИТЕ КНОПКУ…" if is_pad else "НАЖМИТЕ КЛАВИШУ…"
                draw_text(s, wait_txt, 15, (255, int(190 + 50 * blink), 110), (r.right - 16, r.centery), anchor="midright")
            else:
                val_txt = self.pad_bind_text(action) if is_pad else self.bind_text(action)
                draw_text(s, val_txt, 16, CYAN if sel else (160, 200, 235), (r.right - 16, r.centery), anchor="midright")
            y += h + gap

        # кнопка сброса
        r = pg.Rect(x, y, w, 40)
        self.bind_rows.append(r)
        sel = (self.bind_index == n and self.bind_mode is None)
        if sel:
            pg.draw.rect(s, (22, 48, 92), r, border_radius=10)
            pg.draw.rect(s, CYAN, r, 2, border_radius=10)
        else:
            pg.draw.rect(s, (10, 16, 34), r, border_radius=10)
            pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=10)
        draw_text(s, "СБРОСИТЬ ПО УМОЛЧАНИЮ", 15, WHITE if sel else (180, 192, 218), r.center, anchor="center")
        y += 40 + 8
        # кнопка «назад»
        r = pg.Rect(x, y, w, 40)
        self.bind_rows.append(r)
        sel = (self.bind_index == n + 1 and self.bind_mode is None)
        if sel:
            pg.draw.rect(s, (22, 48, 92), r, border_radius=10)
            pg.draw.rect(s, CYAN, r, 2, border_radius=10)
        else:
            pg.draw.rect(s, (10, 16, 34), r, border_radius=10)
            pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=10)
        draw_text(s, "← НАЗАД", 16, WHITE if sel else (180, 192, 218), r.center, anchor="center")

        if self.bind_msg and self.bind_msg_t > 0:
            draw_text(s, self.bind_msg, 13, self.bind_msg_col, (WIDTH // 2, y + 44), anchor="center")
        if self.bind_mode is not None:
            draw_text(s, "ESC — отмена", 15, (230, 220, 170), (WIDTH // 2, y + 72), anchor="center")
        else:
            draw_text(s, "↑↓ / мышь — выбор   ←→ — вкладка   ENTER / клик — назначить   ESC — назад",
                      12, (140, 150, 175), (WIDTH // 2, 738), anchor="center")

    def draw_profiles(self):
        s = self.screen
        self.draw_back_button(s)
        draw_glow_text(s, "ПРОФИЛИ", 30, WHITE, (WIDTH // 2, 46), (60, 110, 170))
        draw_text(s, "Свои монеты, покупки, рекорды и статистика у каждого профиля", 12, DIM, (WIDTH // 2, 80), anchor="center")

        self.prof_rects = []
        self.prof_act_rects = {}
        x, w, h, gap = 36, WIDTH - 72, 50, 7
        y = 98
        for i, p in enumerate(self.profiles):
            r = pg.Rect(x, y, w, h)
            self.prof_rects.append(r)
            sel = (i == self.prof_index and self.prof_mode is None)
            active = (i == self.save_index)
            if sel:
                pg.draw.rect(s, (22, 48, 92), r, border_radius=11)
                pg.draw.rect(s, CYAN, r, 2, border_radius=11)
            else:
                pg.draw.rect(s, (10, 16, 34), r, border_radius=11)
                pg.draw.rect(s, GREEN if active else (40, 58, 96), r, 2 if active else 1, border_radius=11)
            st = p.get("stats", {})
            draw_text(s, p.get("name", "Игрок"), 18, WHITE if (sel or active) else (200, 210, 230), (r.x + 16, r.y + 6))
            sub = f"Монеты: {p.get('coins', 0)}  ·  Рекорд: {p.get('highscore', 0)}  ·  Боссов: {st.get('bosses', 0)}"
            draw_text(s, sub, 12, (150, 164, 190), (r.x + 16, r.y + 29))
            if active:
                draw_text(s, "АКТИВЕН", 12, GREEN, (r.right - 14, r.y + 9), anchor="topright")
            elif sel:
                draw_text(s, "ENTER — выбрать", 12, CYAN, (r.right - 14, r.y + 9), anchor="topright")
            y += h + gap

        # строка «новый профиль»
        r = pg.Rect(x, y, w, 38)
        self.prof_rects.append(r)
        sel = (self.prof_index == len(self.profiles) and self.prof_mode is None)
        can = len(self.profiles) < MAX_PROFILES
        if sel:
            pg.draw.rect(s, (22, 48, 92), r, border_radius=11)
            pg.draw.rect(s, CYAN, r, 2, border_radius=11)
        else:
            pg.draw.rect(s, (10, 16, 34), r, border_radius=11)
            pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=11)
        if can:
            label = f"+ НОВЫЙ ПРОФИЛЬ (до {MAX_PROFILES})"
            col = WHITE if sel else (170, 205, 235)
        else:
            label = "ДОСТИГНУТ ПРЕДЕЛ ПРОФИЛЕЙ"
            col = (140, 128, 118)
        draw_text(s, label, 16, col, r.center, anchor="center")
        y += 38 + 14

        # кнопки переименования и удаления
        has_sel = 0 <= self.prof_index < len(self.profiles)
        bw = (w - 10) // 2
        for j, (key, label, enabled) in enumerate((
            ("rename", "F2  ПЕРЕИМЕНОВАТЬ", has_sel),
            ("delete", "Del  УДАЛИТЬ", has_sel and len(self.profiles) > 1),
        )):
            br = pg.Rect(x + j * (bw + 10), y, bw, 36)
            self.prof_act_rects[key] = br
            pg.draw.rect(s, (14, 22, 44) if enabled else (10, 13, 24), br, border_radius=9)
            pg.draw.rect(s, (56, 72, 108) if enabled else (32, 40, 60), br, 1, border_radius=9)
            draw_text(s, label, 14, (195, 208, 230) if enabled else (90, 98, 118), br.center, anchor="center")
        y += 46

        if self.prof_msg and self.prof_msg_t > 0:
            draw_text(s, self.prof_msg, 14, self.prof_msg_col, (WIDTH // 2, y + 8), anchor="center")
        draw_text(s, "↑ ↓ — выбор   ENTER — переключить / создать   ESC — назад", 13, (140, 150, 175), (WIDTH // 2, 736), anchor="center")

        # ввод имени
        if self.prof_mode is not None:
            self.fill_overlay(s, (4, 6, 16, 205))
            title = "НОВЫЙ ПРОФИЛЬ" if self.prof_mode == "new" else "ПЕРЕИМЕНОВАТЬ ПРОФИЛЬ"
            draw_glow_text(s, title, 28, WHITE, (WIDTH // 2, 252), (60, 110, 170))
            box = pg.Rect(70, 300, WIDTH - 140, 54)
            pg.draw.rect(s, (14, 22, 46), box, border_radius=12)
            pg.draw.rect(s, CYAN, box, 2, border_radius=12)
            cur = "|" if (pg.time.get_ticks() // 500) % 2 == 0 else " "
            sc = pg._ss_render.scale
            if self.name_text:
                img = get_font(max(8, int(round(24 * sc)))).render(self.name_text + cur, True, WHITE)
                s.blit(img, img.get_rect(midleft=rp(box.x + 16, box.centery)))
            else:
                ci = get_font(max(8, int(round(24 * sc)))).render(cur, True, WHITE)
                s.blit(ci, ci.get_rect(midleft=rp(box.x + 16, box.centery)))
                ph = get_font(max(8, int(round(16 * sc))), False).render(f"Введите имя (до {NAME_MAX} символов)", True, (110, 120, 145))
                s.blit(ph, ph.get_rect(midleft=rp(box.x + 36, box.centery)))
            draw_text(s, f"{len(self.name_text)}/{NAME_MAX}   ·   ENTER — сохранить   ·   ESC — отмена",
                      14, (150, 160, 185), (WIDTH // 2, 388), anchor="center")

    def draw_character(self):
        s = self.screen
        prof = self.profile
        self.draw_back_button(s)
        draw_glow_text(s, "ПЕРСОНАЖ", 30, WHITE, (WIDTH // 2, 30), (60, 110, 170))

        # --- два слота оружия ---
        slots = prof.get("weapon_slots") or [W_START, None]
        self.char_slot_rects = []
        sw = (WIDTH - 30 - 10) // 2
        for i in range(WEAPON_SLOTS):
            r = pg.Rect(15 + i * (sw + 10), 68, sw, 48)
            self.char_slot_rects.append(r)
            sel = (i == self.char_slot)
            pg.draw.rect(s, (22, 48, 92) if sel else (10, 16, 34), r, border_radius=10)
            pg.draw.rect(s, CYAN if sel else (40, 58, 96), r, 2 if sel else 1, border_radius=10)
            draw_text(s, f"СЛОТ {i + 1}" + ("  ·  ВЫБРАН" if sel else ""), 11,
                      CYAN if sel else (130, 140, 165), (r.x + 10, r.y + 5))
            wk = slots[i] if i < len(slots) else None
            if wk and wk in WEAPONS:
                wcol = WEAPON_COLORS.get(WEAPONS[wk]["rarity"], CYAN)
                draw_text(s, WEAPONS[wk]["name"], 14, wcol, (r.x + 10, r.y + 24))
            else:
                draw_text(s, "— пусто —", 14, (110, 120, 145), (r.x + 10, r.y + 24))

        if self.char_msg and self.char_msg_t > 0:
            draw_text(s, self.char_msg, 13, self.char_msg_col, (WIDTH // 2, 128), anchor="center")

        # --- список: оружие, затем скины ---
        items = self.char_items()
        self.char_rects = []
        y = 142
        last_kind = None
        for i, (kind, key) in enumerate(items):
            if kind != last_kind:
                last_kind = kind
                head = "ОРУЖИЕ" if kind == "weapon" else "СКИНЫ"
                hcol = (255, 185, 100) if kind == "weapon" else (255, 130, 200)
                draw_text(s, head, 12, hcol, (24, y))
                lw = get_font(12).size(head)[0]
                pg.draw.line(s, tuple(int(c * 0.45) for c in hcol), (24 + lw + 12, y + 8), (WIDTH - 24, y + 8), 1)
                y += 20
            r = pg.Rect(15, y, WIDTH - 30, 28)
            self.char_rects.append(r)
            sel = (i == self.char_index)
            if sel:
                pg.draw.rect(s, (26, 40, 74), r, border_radius=7)
                pg.draw.rect(s, CYAN, r, 1, border_radius=7)
            if kind == "weapon":
                col = WEAPON_COLORS.get(WEAPONS[key]["rarity"], CYAN)
                s.blit(get_icon_surface("w_" + key, col, 18), rp(r.x + 5, r.y + 5))
                draw_text(s, WEAPONS[key]["name"], 15, WHITE if sel else (208, 216, 232), (r.x + 29, r.y + 5))
                tags = []
                if len(slots) > 0 and slots[0] == key:
                    tags.append("СЛОТ 1")
                if len(slots) > 1 and slots[1] == key:
                    tags.append("СЛОТ 2")
                if tags:
                    draw_text(s, " · ".join(tags), 12, GREEN, (r.right - 12, r.y + 7), anchor="topright")
            else:
                s.blit(get_icon_surface("skin_" + key, (255, 130, 200), 18), rp(r.x + 5, r.y + 5))
                sname = {"default": "Базовый", "red": "«Алый страж»",
                         "emerald": "«Изумруд»", "gold": "«Золотой»"}.get(key, key)
                draw_text(s, sname, 15, WHITE if sel else (208, 216, 232), (r.x + 29, r.y + 5))
                if prof.get("skin", "default") == key:
                    draw_text(s, "НАДЕТО", 12, GREEN, (r.right - 12, r.y + 7), anchor="topright")
            y += 30

        # --- заготовка под характеристики ---
        panel = pg.Rect(15, y + 6, WIDTH - 30, 40)
        pg.draw.rect(s, (12, 18, 38), panel, border_radius=10)
        pg.draw.rect(s, (56, 72, 108), panel, 1, border_radius=10)
        draw_text(s, "ХАРАКТЕРИСТИКИ И ДРУГИЕ ПРИМОЧКИ", 12, (140, 155, 185), (panel.x + 12, panel.y + 6))
        draw_text(s, "скоро здесь появятся...", 12, (110, 120, 145), (panel.x + 12, panel.y + 22))

        draw_text(s, "↑ ↓ — выбор    ← → — слот    ENTER — установить / надеть    ESC — назад",
                  12, (140, 150, 175), (WIDTH // 2, 738), anchor="center")

    def draw_confirm_exit(self):
        s = self.screen
        self.fill_overlay(s, (4, 6, 16, 198))
        draw_glow_text(s, "ВЫХОД", 34, WHITE, (WIDTH // 2, 272), (70, 130, 190))
        draw_text(s, "Точно выйти из игры?", 22, (220, 228, 244), (WIDTH // 2, 326), anchor="center")
        self.confirm_rects = []
        bw, bh, gap = 190, 52, 18
        x0 = (WIDTH - (bw * 2 + gap)) // 2
        y = 380
        for i, label in enumerate(("ДА, ВЫЙТИ", "НЕТ, В МЕНЮ")):
            r = pg.Rect(x0 + i * (bw + gap), y, bw, bh)
            self.confirm_rects.append(r)
            sel = (i == self.confirm_index)
            if sel:
                pg.draw.rect(s, (44, 24, 32) if i == 0 else (22, 48, 92), r, border_radius=12)
                pg.draw.rect(s, RED if i == 0 else CYAN, r, 2, border_radius=12)
            else:
                pg.draw.rect(s, (10, 16, 34), r, border_radius=12)
                pg.draw.rect(s, (40, 58, 96), r, 1, border_radius=12)
            draw_text(s, label, 19, WHITE if sel else (180, 192, 218), r.center, anchor="center")
        draw_text(s, "← → — выбор      ENTER — подтвердить      ESC — отмена", 13, (140, 150, 175), (WIDTH // 2, 464), anchor="center")

    # --- прокрутка списка магазина ---
    SHOP_VIEW_TOP = 74
    SHOP_VIEW_BOTTOM = 662
    SHOP_ROW_H = 30
    SHOP_HEAD_H = 18

    def _shop_layout(self):
        """Позиции строк/заголовков в полном списке: [(kind, idx_or_cat, y), ...]."""
        out = []
        y = self.SHOP_VIEW_TOP
        last_cat = None
        for idx, item in enumerate(SHOP):
            cat = item["cat"]
            if cat != last_cat:
                last_cat = cat
                out.append(("head", cat, y))
                y += self.SHOP_HEAD_H
            out.append(("row", idx, y))
            y += self.SHOP_ROW_H
        return out

    def _shop_ensure_visible(self):
        """Держит выбранную строку в видимой области списка."""
        items = self._shop_layout()
        view_h = self.SHOP_VIEW_BOTTOM - self.SHOP_VIEW_TOP
        total_h = items[-1][2] + self.SHOP_ROW_H - self.SHOP_VIEW_TOP if items else 0
        if total_h <= view_h:
            self.shop_scroll = 0
            return
        row_y = None
        head_y = None
        for i, (kind, idx, y) in enumerate(items):
            if kind == "row" and idx == self.shop_index:
                row_y = y - self.SHOP_VIEW_TOP
                if i > 0 and items[i - 1][0] == "head":
                    head_y = items[i - 1][2] - self.SHOP_VIEW_TOP
                break
        if row_y is None:
            row_y = 0
        max_scroll = max(0, total_h - view_h)
        top_target = head_y if head_y is not None else row_y
        if top_target < self.shop_scroll:
            self.shop_scroll = top_target
        elif row_y + self.SHOP_ROW_H > self.shop_scroll + view_h:
            self.shop_scroll = row_y + self.SHOP_ROW_H - view_h
        self.shop_scroll = max(0, min(self.shop_scroll, max_scroll))

    def _shop_scroll_range(self):
        """(view_h, total_h, max_scroll) списка магазина."""
        items = self._shop_layout()
        view_h = self.SHOP_VIEW_BOTTOM - self.SHOP_VIEW_TOP
        total_h = (items[-1][2] + self.SHOP_ROW_H - self.SHOP_VIEW_TOP) if items else 0
        return view_h, total_h, max(0, total_h - view_h)

    def shop_scroll_by(self, delta):
        """Прокрутить список магазина на delta px (колесо мыши, геймпад).

        Если выбранная строка уехала за видимую область, выбор переходит
        на ближайшую полностью видимую строку.
        """
        view_h, total_h, max_scroll = self._shop_scroll_range()
        if max_scroll <= 0:
            self.shop_scroll = 0
            return False
        old = self.shop_scroll
        new = max(0, min(max_scroll, int(round(old + delta))))
        self.shop_scroll = new
        if new != old:
            top_abs = self.SHOP_VIEW_TOP + new
            bot_abs = top_abs + view_h
            vis = [(idx, y) for kind, idx, y in self._shop_layout()
                   if kind == "row" and y >= top_abs and y + self.SHOP_ROW_H <= bot_abs]
            if vis and not any(idx == self.shop_index for idx, _ in vis):
                self.shop_index = min(vis, key=lambda t: abs(t[0] - self.shop_index))[0]
                self.notify_hover(("shop", self.shop_index))
        return new != old

    def draw_shop(self):
        s = self.screen
        prof = self.profile
        self.draw_back_button(s)
        draw_glow_text(s, "МАГАЗИН", 30, WHITE, (WIDTH // 2, 32), (60, 110, 170))

        # баланс монет справа сверху
        bal = str(prof.get("coins", 0))
        r = draw_text(s, bal, 20, (255, 214, 80), (WIDTH - 18, 20), anchor="topright")
        ccx, ccy = lx_of(r.left) - 16, ly_of(r.centery) + 1
        pg.draw.circle(s, (122, 86, 12), (ccx, ccy), 10)
        pg.draw.circle(s, (255, 206, 60), (ccx, ccy), 8)
        pg.draw.circle(s, (255, 240, 170), (ccx - 3, ccy - 3), 3)

        if self.shop_msg_t > 0 and self.shop_msg:
            draw_text(s, self.shop_msg, 14, self.shop_msg_col, (WIDTH // 2, 61), anchor="center")

        self._shop_ensure_visible()
        scroll = self.shop_scroll
        top, bottom = self.SHOP_VIEW_TOP, self.SHOP_VIEW_BOTTOM
        self.shop_rects = []
        row_idx = 0
        for kind, ref, y_abs in self._shop_layout():
            y = y_abs - scroll
            if kind == "head":
                ccol = SHOP_CATS[ref]["color"]
                cat_name = SHOP_CATS[ref]["name"]
                if y + self.SHOP_HEAD_H < top or y > bottom:
                    continue
                draw_text(s, cat_name, 12, ccol, (24, y))
                lw = get_font(12).size(cat_name)[0]
                pg.draw.line(s, tuple(int(c * 0.45) for c in ccol), (24 + lw + 12, y + 8), (WIDTH - 24, y + 8), 1)
                continue
            idx = ref
            if y + self.SHOP_ROW_H < top or y > bottom:
                continue
            item = SHOP[idx]
            cat = item["cat"]
            ccol = SHOP_CATS[cat]["color"]
            selected = (idx == self.shop_index)
            row = pg.Rect(15, y, WIDTH - 30, 28)
            self.shop_rects.append((idx, row))
            if selected:
                pg.draw.rect(s, (26, 40, 74), row, border_radius=7)
                pg.draw.rect(s, ccol, row, 1, border_radius=7)
            s.blit(get_icon_surface(item["key"], ccol, 18), rp(row.x + 5, row.y + 5))

            lvl = prof["shop"].get(item["key"], 0)
            if item.get("weapon"):
                lvl = 1 if (prof.get("weapons") or {}).get(item["weapon"]) else 0
            maxed = lvl >= item["max"]
            draw_text(s, item["name"], 15, WHITE if selected else (208, 216, 232), (row.x + 29, row.y + 5))
            if item["max"] > 1:
                draw_text(s, f"{lvl}/{item['max']}", 13, (150, 160, 185), (row.x + 372, row.y + 6), anchor="topright")

            if item.get("weapon"):
                if lvl:
                    draw_text(s, "КУПЛЕНО", 14, GREEN, (row.right - 12, row.y + 5), anchor="topright")
                else:
                    self.draw_shop_price(s, item["prices"][0], row, prof)
            elif item.get("skin"):
                if lvl == 0:
                    self.draw_shop_price(s, item["prices"][0], row, prof)
                elif prof.get("skin") == item["skin"]:
                    draw_text(s, "НАДЕТО", 14, GREEN, (row.right - 12, row.y + 5), anchor="topright")
                else:
                    draw_text(s, "НАДЕТЬ", 14, CYAN, (row.right - 12, row.y + 5), anchor="topright")
            elif item.get("view"):
                if lvl == 0:
                    self.draw_shop_price(s, item["prices"][0], row, prof)
                elif self.view_mode() == "25d":
                    draw_text(s, "ВКЛЮЧЕНО", 14, GREEN, (row.right - 12, row.y + 5), anchor="topright")
                else:
                    draw_text(s, "ВКЛЮЧИТЬ", 14, CYAN, (row.right - 12, row.y + 5), anchor="topright")
            elif maxed:
                draw_text(s, "МАКС" if item["max"] > 1 else "КУПЛЕНО", 14, GREEN, (row.right - 12, row.y + 5), anchor="topright")
            else:
                self.draw_shop_price(s, item["prices"][lvl], row, prof)
            row_idx += 1

        # прокрутка: мини-полоса справа
        items = self._shop_layout()
        total_h = (items[-1][2] + self.SHOP_ROW_H - self.SHOP_VIEW_TOP) if items else 0
        view_h = bottom - top
        if total_h > view_h:
            bar_x = WIDTH - 9
            pg.draw.rect(s, (22, 30, 52), (bar_x, top, 3, view_h), border_radius=2)
            th = max(18, int(view_h * view_h / total_h))
            ty = top + int((view_h - th) * scroll / max(1, total_h - view_h))
            pg.draw.rect(s, (120, 150, 200), (bar_x, ty, 3, th), border_radius=2)

        # описание выбранного товара
        panel = pg.Rect(15, 672, WIDTH - 30, 44)
        pg.draw.rect(s, (12, 18, 38), panel, border_radius=10)
        pg.draw.rect(s, (56, 72, 108), panel, 1, border_radius=10)
        if 0 <= self.shop_index < len(SHOP):
            sel_item = SHOP[self.shop_index]
            icon = get_icon_surface(sel_item["key"], SHOP_CATS[sel_item["cat"]]["color"], 24)
            s.blit(icon, rp(panel.x + 12, panel.y + 10))
            df = get_font(13, False)
            tx0, tx1 = panel.x + 48, panel.right - 10
            lines = wrap_text(sel_item["desc"], df, tx1 - tx0)[:2]
            ly = panel.y + 6
            sc = pg._ss_render.scale
            dfs = get_font(max(8, int(round(13 * sc))), False)
            for ln in lines:
                img = dfs.render(ln, True, (205, 214, 232))
                s.blit(img, img.get_rect(midtop=rp((tx0 + tx1) // 2, ly)))
                ly += 16

        draw_text(s, "↑↓ / колесо мыши — прокрутка   ENTER — купить / надеть   ESC — назад",
                  14, (150, 160, 185), (WIDTH // 2, 738), anchor="center")

    def draw_shop_price(self, s, price, row, prof):
        afford = prof.get("coins", 0) >= price
        col = (255, 214, 80) if afford else (215, 100, 92)
        r = draw_text(s, str(price), 15, col, (row.right - 34, row.y + 5), anchor="topright")
        ccx = lx_of(r.right) + 12
        ccy = ly_of(r.centery) + 1
        pg.draw.circle(s, (122, 86, 12), (ccx, ccy), 7)
        pg.draw.circle(s, (255, 206, 60) if afford else (176, 100, 72), (ccx, ccy), 5)
        pg.draw.circle(s, (255, 240, 170) if afford else (215, 165, 150), (ccx - 2, ccy - 2), 2)

    def draw_hud(self):
        s = self.screen
        p = self.player

        # полоса опыта во всю ширину верхнего края экрана
        if p.level >= MAX_LEVEL:
            frac = 1.0
            level_label = f"УР. {p.level} · МАКС"
            xp_label = "максимум"
        else:
            need = xp_needed(p.level)
            frac = clamp(p.xp / need, 0.0, 1.0)
            level_label = f"УР. {p.level}"
            xp_label = f"{p.xp}/{need}"
        pg.draw.rect(s, (26, 34, 58), (0, 0, WIDTH, 5))
        if frac > 0:
            pg.draw.rect(s, YELLOW if p.level >= MAX_LEVEL else CYAN, (0, 0, max(1, int(WIDTH * frac)), 5))

        draw_text(s, f"СЧЁТ  {self.score}", 20, WHITE, (16, 12))
        if self.highscore > 0:
            draw_text(s, f"РЕКОРД  {self.highscore}", 14, DIM, (16, 38))
        draw_text(s, f"ВОЛНА  {self.wave}", 20, CYAN, (WIDTH - 16, 12), anchor="topright")
        draw_text(s, level_label, 16, (255, 235, 150), (WIDTH // 2, 10), anchor="midtop")
        draw_text(s, xp_label, 12, (140, 150, 175), (WIDTH // 2, 29), anchor="midtop")
        draw_text(s, f"МОНЕТЫ  {self.run_coins}", 14, (255, 214, 80), (WIDTH - 16, 38), anchor="topright")

        # здоровье и щит игрока — числовые полосы с числами (как HP у боссов)
        bx, bw = 16, 150
        hy = HEIGHT - 28
        pg.draw.rect(s, (16, 20, 38), (bx - 2, hy - 2, bw + 4, 18), border_radius=6)
        pg.draw.rect(s, (28, 34, 58), (bx, hy, bw, 14), border_radius=5)
        hfrac = clamp(p.hp / p.max_hp, 0.0, 1.0) if p.max_hp > 0 else 0.0
        hcol = (96, 232, 130) if hfrac > 0.5 else (255, 206, 90) if hfrac > 0.25 else (255, 96, 96)
        if hfrac > 0:
            pg.draw.rect(s, hcol, (bx, hy, max(3, int(bw * hfrac)), 14), border_radius=5)
        draw_text(s, f"HP {int(math.ceil(p.hp))}/{p.max_hp}", 14, WHITE, (bx + bw + 8, hy + 7), anchor="midleft")
        if p.shield > 0 or p.upg["shieldgen"] > 0 or p.shield_timer > 0:
            sy = hy - 24
            pg.draw.rect(s, (16, 20, 38), (bx - 2, sy - 2, bw + 4, 13), border_radius=5)
            pg.draw.rect(s, (20, 32, 52), (bx, sy, bw, 9), border_radius=4)
            sfrac = clamp(p.shield / p.shield_max, 0.0, 1.0) if p.shield_max > 0 else 0.0
            if sfrac > 0:
                pg.draw.rect(s, CYAN, (bx, sy, max(3, int(bw * sfrac)), 9), border_radius=4)
            lbl = f"ЩИТ {int(math.ceil(p.shield))}/{p.shield_max}"
            if p.shield <= 0 and p.shield_timer > 0:
                lbl += f"  ·  {math.ceil(p.shield_timer)} с"
            draw_text(s, lbl, 12, CYAN if p.shield > 0 else (130, 160, 190), (bx + bw + 8, sy + 5), anchor="midleft")

        y = HEIGHT - 14
        if p.rapid > 0:
            draw_text(s, f"СКОРОСТРЕЛЬНОСТЬ  {p.rapid:.1f} с", 14, YELLOW, (WIDTH - 16, y), anchor="bottomright")
            y -= 18
        if p.double_t > 0:
            draw_text(s, f"ДВОЙНАЯ АТАКА  {p.double_t:.1f} с", 14, CYAN, (WIDTH - 16, y), anchor="bottomright")
            y -= 18

        # активное оружие, патроны и подсказка смены (если во втором слоте есть оружие)
        wspec = p.weapon_spec()
        wcol = WEAPON_COLORS.get(wspec.get("rarity", "common"), CYAN)
        wkey = p.weapon_key()
        si = p.active_slot()
        mag = p.weapon_mag_size(wkey)
        ammo = p.slot_ammo(si)
        rel = p.weapon_reload[si] if si < len(p.weapon_reload) else 0.0
        wtxt = f"ОРУЖИЕ: {wspec['name']}"
        slots = p.weapon_slots
        if len(slots) > 1 and slots[1 - p.weapon_idx if p.weapon_idx < len(slots) else 0]:
            wtxt += f"   [{self.bind_text('swap')}]  слот {p.weapon_idx + 1}/{len(slots)}"
        draw_text(s, wtxt, 13, wcol, (WIDTH - 16, y), anchor="bottomright")
        y -= 18
        # патроны: подпись и полоса слева от неё, по центру строки (не перекрывают текст)
        if rel > 0:
            rt = p.weapon_reload_time(wkey)
            frac_am = clamp(1.0 - rel / rt, 0.0, 1.0) if rt > 0 else 1.0
            am_col = (255, 190, 90)
            am_lbl = f"ПЕРЕЗАРЯДКА {rel:.1f} с"
        else:
            frac_am = ammo / float(max(1, mag))
            am_col = (255, 120, 100) if ammo <= 0 else wcol
            am_lbl = f"ПАТРОНЫ {ammo}/{mag}"
        r_am = draw_text(s, am_lbl, 12, am_col, (WIDTH - 16, y), anchor="bottomright")
        am_w = 132
        am_x = lx_of(r_am.left) - 10 - am_w
        am_y = ly_of(r_am.centery) - 2
        pg.draw.rect(s, (22, 30, 52), (am_x, am_y, am_w, 4), border_radius=2)
        if frac_am > 0:
            pg.draw.rect(s, am_col, (am_x, am_y, max(2, int(am_w * frac_am)), 4), border_radius=2)

        if self.sfx.muted:
            draw_text(s, "звук выкл", 13, (120, 130, 150), (WIDTH - 16, 58), anchor="topright")

        # большая полоса здоровья босса — сверху по центру (вместо маленькой над тарелкой)
        boss = None
        for e in self.enemies:
            if e.kind == "boss" and not e.dead:
                boss = e
                break
        if boss is not None:
            bbw = int(min(WIDTH * 0.5, 560))
            bbx = (WIDTH - bbw) // 2
            bby = 84
            pg.draw.rect(s, (40, 16, 36), (bbx - 2, bby - 2, bbw + 4, 18), border_radius=6)
            pg.draw.rect(s, (22, 12, 26), (bbx, bby, bbw, 14), border_radius=5)
            bfrac = clamp(boss.hp / boss.max_hp, 0.0, 1.0) if boss.max_hp > 0 else 0.0
            if bfrac > 0:
                pg.draw.rect(s, (255, 90, 120), (bbx, bby, max(3, int(bbw * bfrac)), 14), border_radius=5)
            draw_text(s, f"БОСС  {max(0, int(math.ceil(boss.hp)))} / {int(boss.max_hp)}", 14, WHITE,
                      (WIDTH // 2, bby + 7), anchor="center")

        self.draw_ability_icons()
        self.draw_boss_nameplate()

    def draw_boss_nameplate(self):
        """Имя босса над полоской HP и крупная плашка в момент появления."""
        s = self.screen
        boss = None
        for e in self.enemies:
            if e.kind == "boss" and not e.dead:
                boss = e
                break
        if boss is None:
            return
        btype = getattr(boss, "boss_type", "standard")
        name = BOSS_NAMES.get(btype, "БОСС").upper()
        col = BOSS_COLORS.get(btype, (255, 120, 150))
        cxc = WIDTH // 2
        # полоска HP занимает y 84..98 — имя располагаем прямо над ней
        draw_text(s, name, 14, (8, 8, 20), (cxc + 2, 83), anchor="midbottom")
        draw_text(s, name, 14, col, (cxc, 82), anchor="midbottom")
        intro = getattr(boss, "intro_t", 0.0)
        if intro > 0.0:
            alpha = int(255 * clamp(intro / 0.5, 0.0, 1.0))
            yb = int(HEIGHT * 0.25)
            draw_text(s, name, 30, (8, 6, 20), (cxc + 3, yb + 3), anchor="center", alpha=alpha)
            draw_text(s, name, 30, col, (cxc, yb), anchor="center", alpha=alpha)

    def draw_ability_icons(self):
        """Крупные значки активных способностей внизу по центру: готовность, КД и таймер действия."""
        s = self.screen
        p = self.player
        if not (p.has_bomb or p.has_stasis):
            return
        slots = []
        if p.has_bomb:
            slots.append(("bomb", p.bomb_cd))
        if p.has_stasis:
            slots.append(("stasis", p.stasis_cd))
        cy = HEIGHT - 38
        n = len(slots)
        for i, (kind, cd) in enumerate(slots):
            cx = WIDTH / 2.0 + (i - (n - 1) / 2.0) * 78.0
            self._draw_ability_badge(s, cx, cy, kind, p, cd)

    def _draw_ability_badge(self, s, cx, cy, kind, p, cd):
        if kind == "bomb":
            col, col_dim = (255, 215, 90), (120, 104, 60)
            kb = self.bind_text("bomb")
            active = False
            active_frac = 0.0
        else:
            col, col_dim = (120, 225, 255), (70, 108, 130)
            kb = self.bind_text("stasis")
            active = p.stasis_t > 0.0
            active_frac = clamp(p.stasis_t / self.STASIS_TIME, 0.0, 1.0) if active else 0.0
        cd_max = self.MAX_ABILITY_CD[kind]
        ready = cd <= 0.0
        pul = 0.5 + 0.5 * math.sin(self.time * 5.0)
        R = 18
        pg.draw.circle(s, (10, 16, 34), (cx, cy), R + 4)
        pg.draw.circle(s, (30, 44, 76), (cx, cy), R)
        if ready or active:
            ring_col = col if ready else (205, 246, 255)
            pg.draw.circle(s, ring_col, (cx, cy), R + 1 + 2.0 * pul, 2)
        else:
            pg.draw.circle(s, col_dim, (cx, cy), R, 2)
            frac = clamp(1.0 - cd / cd_max, 0.0, 1.0)
            if frac > 0.0:
                rect = pg.Rect(cx - R + 2, cy - R + 2, (R - 2) * 2, (R - 2) * 2)
                pg.draw.arc(s, col, rect, -math.pi / 2.0, -math.pi / 2.0 + frac * math.tau, 3)
            draw_text(s, str(int(math.ceil(cd))), 13, (210, 218, 235), (cx, cy), anchor="center")
        if active:
            rect = pg.Rect(cx - R + 2, cy - R + 2, (R - 2) * 2, (R - 2) * 2)
            pg.draw.arc(s, (225, 250, 255), rect, -math.pi / 2.0,
                        -math.pi / 2.0 + active_frac * math.tau, 3)
        if ready or active:
            ic = col if ready else (212, 246, 255)
            if kind == "bomb":
                pts = []
                for i in range(16):
                    a = -math.pi / 2.0 + i * math.pi / 8.0
                    rad = 12 if i % 2 == 0 else 5
                    pts.append((cx + math.cos(a) * rad, cy + math.sin(a) * rad))
                pg.draw.polygon(s, ic, pts)
                pg.draw.circle(s, WHITE, (cx, cy), 3)
            else:
                for i in range(3):
                    a = i * math.pi / 3.0 + math.pi / 6.0
                    dx, dy = math.cos(a) * 11.0, math.sin(a) * 11.0
                    pg.draw.line(s, ic, (cx - dx, cy - dy), (cx + dx, cy + dy), 2)
                pg.draw.circle(s, WHITE, (cx, cy), 2)
        draw_text(s, kb, 10, (225, 232, 250) if (ready or active) else (150, 165, 195),
                   (cx, cy + R + 4), anchor="midtop")

    def draw_ability_fx(self):
        """Вспышка активации и «ледовая» анимация действия «Стазиса» (поверх экрана)."""
        if self.state != "playing":
            return
        s = self.screen
        sw, sh = s.get_size()
        if self.fx_flash_t > 0.0 and self.fx_flash_dur > 0.0:
            kf = clamp(self.fx_flash_t / self.fx_flash_dur, 0.0, 1.0)
            alpha = int(110 * (kf ** 1.6))
            if alpha > 0:
                fs = getattr(self, "_fx_flash_surf", None)
                if fs is None or fs.get_size() != (sw, sh):
                    fs = pg.Surface((sw, sh))
                    self._fx_flash_surf = fs
                fs.fill(self.fx_flash_col)
                fs.set_alpha(alpha)
                s.blit(fs, (0, 0))
        p = self.player
        if p is not None and getattr(p, "stasis_t", 0.0) > 0.0:
            pul = 0.5 + 0.5 * math.sin(self.time * 6.0)
            ts = getattr(self, "_fx_tint_surf", None)
            if ts is None or ts.get_size() != (sw, sh):
                ts = pg.Surface((sw, sh), pg.SRCALPHA)
                self._fx_tint_surf = ts
            ts.fill((50, 170, 255, int(20 + 12 * pul)))
            s.blit(ts, (0, 0))
            vs = getattr(self, "_fx_vig_surf", None)
            if vs is None or vs.get_size() != (sw, sh):
                vs = pg.Surface((sw, sh), pg.SRCALPHA)
                depth = max(14, int(min(sw, sh) * 0.14))
                for i in range(depth):
                    a = int(80 * (1.0 - i / float(depth)) ** 1.5)
                    if a <= 0:
                        continue
                    col = (150, 225, 255, a)
                    pg.draw.rect(vs, col, (0, i, sw, 1))
                    pg.draw.rect(vs, col, (0, sh - 1 - i, sw, 1))
                    pg.draw.rect(vs, col, (i, 0, 1, sh))
                    pg.draw.rect(vs, col, (sw - 1 - i, 0, 1, sh))
                self._fx_vig_surf = vs
            vs.set_alpha(int(120 + 110 * pul))
            s.blit(vs, (0, 0))
            cx, cy = sw / 2.0, sh / 2.0
            rad = min(sw, sh) * (0.33 + 0.03 * pul)
            rect = pg.Rect(cx - rad, cy - rad, rad * 2, rad * 2)
            ang0 = self.time * 1.6
            wd = max(2, int(round(3 * getattr(self, "k", 1.0))))
            for i in range(3):
                a0 = ang0 + i * math.tau / 3.0
                pg.draw.arc(s, (175, 235, 255), rect, a0, a0 + 0.9, wd)

    def toast(self, msg):
        """Короткое уведомление внизу экрана (события боссов)."""
        self.toast_msg = msg
        self.toast_t = 2.2

    def draw_toast(self):
        if self.toast_t <= 0 or not self.toast_msg:
            return
        s = self.screen
        # Тост рисуется уже после сброса масштаба рендера (set_render(1.0) в draw()),
        # поэтому сами переводим логические координаты и кегль в пиксели холста
        # (k — во сколько раз холст больше логического поля).
        st = pg._ss_render
        old = (st.scale, st.ox, st.oy)
        st.scale, st.ox, st.oy = 1.0, 0.0, 0.0
        try:
            k = float(getattr(self, "k", 1.0))
            f = get_font(max(8, int(round(15 * k))))
            img = f.render(self.toast_msg, True, (255, 236, 150))
            sw, sh = s.get_size()
            r = img.get_rect(center=(sw // 2, int(round((HEIGHT - 64) * k))))
            px, py = max(2, int(round(12 * k))), max(2, int(round(5 * k)))
            bw = max(1, int(round(1 * k)))
            br = max(2, int(round(8 * k)))
            bg = pg.Surface((r.w + px * 2, r.h + py * 2), pg.SRCALPHA)
            bg.fill((10, 16, 36, 225))
            pg.draw.rect(bg, (255, 200, 90), bg.get_rect(), bw, border_radius=br)
            s.blit(bg, (r.x - px, r.y - py))
            s.blit(img, r)
        finally:
            st.scale, st.ox, st.oy = old

    def _beam_polyline(self, x1, y1, ang):
        """Точки луча (x, y, s) до края поля: в 2D — отрезок, в 2.5D — по перспективе."""
        dx, dy = math.cos(ang), math.sin(ang)
        if self.view_mode() != "25d":
            return [(x1, y1, 1.0), (x1 + dx * BEAM_LEN, y1 + dy * BEAM_LEN, 1.0)]
        if dy <= 1e-4:
            sx_, sy_, s_ = p3d_project(x1, y1)
            return [(sx_, sy_, s_)]
        pts = []
        y_end = HEIGHT + 6.0
        steps = 30
        for i in range(steps + 1):
            yy = y1 + (y_end - y1) * i / steps
            t = (yy - y1) / dy
            xx = x1 + dx * t
            sx_, sy_, s_ = p3d_project(xx, min(yy, HEIGHT))
            pts.append((sx_, sy_, s_))
        return pts

    def _draw_beam_layers(self, surf, pts, layers):
        """Луч по точкам [(x, y, s)]; layers = [(цвет, толщина), ...] от внешнего слоя к ядру."""
        for col_, wb in layers:
            for i in range(len(pts) - 1):
                xa, ya, sa = pts[i]
                xb_, yb_, sb_ = pts[i + 1]
                wd_ = max(1, int(round(wb * 0.5 * (sa + sb_))))
                pg.draw.line(surf, col_, (xa, ya), (xb_, yb_), wd_)

    def _draw_dashed_polyline(self, surf, pts, col, wd, dash, gap):
        """Пунктир вдоль полилинии (телеграф луча стазиса)."""
        period = max(1.0, dash + gap)
        dist0 = 0.0
        for i in range(len(pts) - 1):
            xa, ya, _ = pts[i]
            xb_, yb_, _ = pts[i + 1]
            seg_len = math.hypot(xb_ - xa, yb_ - ya)
            if seg_len < 1e-6:
                continue
            ux_, uy_ = (xb_ - xa) / seg_len, (yb_ - ya) / seg_len
            pos = 0.0
            while pos < seg_len:
                phase = (dist0 + pos) % period
                if phase < dash:
                    end_ = min(seg_len, pos + (dash - phase))
                    pg.draw.line(surf, col, (xa + ux_ * pos, ya + uy_ * pos),
                                 (xa + ux_ * end_, ya + uy_ * end_), wd)
                    pos = end_
                else:
                    pos += min(seg_len - pos, period - phase)
            dist0 += seg_len

    def draw_world_fx(self):
        """Эффекты поверх поля: луч стража, воронка Гравитона, луч Ремонтника (2D и 2.5D)."""
        w = self.world
        is25 = self.view_mode() == "25d"

        def proj(x, y):
            if is25:
                px_, py_, s_ = p3d_project(x, min(y, HEIGHT + 40.0))
                return (px_, py_), max(0.35, min(1.0, s_))
            return (x, y), 1.0

        for e in self.enemies:
            if e.dead:
                continue
            if e.kind == "boss":
                bt = getattr(e, "boss_type", "standard")
                # анимация появления: пульсирующее кольцо и вращающиеся дуги вокруг босса
                if getattr(e, "intro_t", 0.0) > 0.0:
                    pi1, kk0 = proj(e.x, e.y)
                    frac_i = clamp(e.intro_t / BOSS_INTRO_TIME, 0.0, 1.0)
                    rr_i = (110.0 - 45.0 * frac_i) * kk0
                    col_i = BOSS_COLORS.get(bt, (255, 220, 150))
                    if is25:
                        pg.draw.ellipse(w, col_i, (pi1[0] - rr_i, pi1[1] - rr_i * 0.55, rr_i * 2, rr_i * 1.1), 3)
                    else:
                        pg.draw.circle(w, col_i, (int(pi1[0]), int(pi1[1])), int(rr_i), 3)
                    ang_i = self.time * 4.0
                    for i in range(4):
                        a0 = ang_i + i * math.tau / 4.0
                        if is25:
                            pg.draw.arc(w, col_i, pg.Rect(pi1[0] - rr_i, pi1[1] - rr_i * 0.55,
                                                          rr_i * 2, rr_i * 1.1), a0, a0 + 0.8, 3)
                        else:
                            pg.draw.arc(w, col_i, pg.Rect(pi1[0] - rr_i, pi1[1] - rr_i, rr_i * 2, rr_i * 2),
                                        a0, a0 + 0.8, 3)
                if bt == "beam":
                    ang = getattr(e, "beam_ang", math.pi / 2.0)
                    state = getattr(e, "beam_state", "idle")
                    if state != "idle":
                        pts_b = self._beam_polyline(e.x, e.y, ang)
                        sk_b = pts_b[0][2] if pts_b else 1.0
                        p1, k = proj(e.x, e.y)
                        if state == "charge":
                            blink = 0.5 + 0.5 * math.sin(self.time * 30.0)
                            c_col = (255, int(140 + 80 * blink), 80)
                            self._draw_beam_layers(w, pts_b, [(c_col, 2.0 * sk_b)])
                        elif state == "fire":
                            self._draw_beam_layers(w, pts_b, [
                                ((255, 80, 70), 30.0 * sk_b),
                                ((255, 165, 110), 18.0 * sk_b),
                                (WHITE, 8.0 * sk_b),
                            ])
                            pg.draw.circle(w, (255, 230, 180), (int(p1[0]), int(p1[1])),
                                           max(4, int(round(24 * k))))
                    # луч стазиса (ульта): фиолетовый телеграф → толстый луч с разрядами
                    sst = getattr(e, "sbeam_state", "idle")
                    if sst != "idle":
                        sang = getattr(e, "sbeam_ang", math.pi / 2.0)
                        spts = self._beam_polyline(e.x, e.y, sang)
                        sk = spts[0][2] if spts else 1.0
                        sp1, _ = proj(e.x, e.y)
                        if sst == "charge":
                            blink = 0.5 + 0.5 * math.sin(self.time * 28.0)
                            ccol = (int(180 + 60 * blink), int(120 + 70 * blink), 255)
                            self._draw_dashed_polyline(w, spts, ccol, max(1, int(round(3 * sk))),
                                                       16.0 * sk, 12.0 * sk)
                            rr = (18.0 + 8.0 * blink) * sk
                            pg.draw.circle(w, ccol, (int(sp1[0]), int(sp1[1])), max(3, int(round(rr))), 2)
                        else:
                            self._draw_beam_layers(w, spts, [
                                ((96, 40, 210), 34.0 * sk),
                                ((185, 120, 255), 20.0 * sk),
                                ((246, 232, 255), 9.0 * sk),
                            ])
                            pg.draw.circle(w, (230, 205, 255), (int(sp1[0]), int(sp1[1])),
                                           max(4, int(round(26 * sk))))
                            # электрические разряды вдоль луча
                            if len(spts) >= 3:
                                for i in range(7):
                                    idx_ = random.randrange(len(spts) - 1)
                                    xa, ya, sa_ = spts[idx_]
                                    xb_, yb_, sb_ = spts[idx_ + 1]
                                    sx_ = xb_ - xa
                                    sy_ = yb_ - ya
                                    ln_ = math.hypot(sx_, sy_)
                                    if ln_ < 1e-6:
                                        continue
                                    nx_, ny_ = -sy_ / ln_, sx_ / ln_
                                    pts_ = []
                                    for j in range(4):
                                        f_ = j / 3.0
                                        off = random.uniform(-14.0, 14.0) * 0.5 * (sa_ + sb_) if 0 < j < 3 else 0.0
                                        pts_.append((xa + sx_ * f_ + nx_ * off, ya + sy_ * f_ + ny_ * off))
                                    pg.draw.lines(w, (235, 215, 255), False, pts_, 2)
                elif bt == "graviton":
                    if getattr(e, "grav_t", 0.0) > 0.0:
                        p1, k = proj(e.grav_x, e.grav_y)
                        pul = 0.5 + 0.5 * math.sin(self.time * 9.0)
                        for i, rr0 in enumerate((44.0, 30.0, 17.0)):
                            rr = rr0 * (0.85 + 0.15 * pul) * k
                            pg.draw.ellipse(w, (150 - 25 * i, 80 + 25 * i, 240),
                                            (p1[0] - rr, p1[1] - rr * 0.55, rr * 2, rr * 1.1), 2)
                        ang = self.time * 4.5
                        r_arc = 40.0 * k
                        rect = pg.Rect(p1[0] - r_arc, p1[1] - r_arc * 0.55, r_arc * 2, r_arc * 1.1)
                        for i in range(3):
                            a0 = ang + i * math.tau / 3.0
                            pg.draw.arc(w, (220, 180, 255), rect, a0, a0 + 1.2, 2)
                        pg.draw.circle(w, (24, 10, 44), (int(p1[0]), int(p1[1])), max(2, int(9 * k)))
                    if getattr(e, "big_t", 0.0) > 0.0:
                        # большая чёрная дыра (ульта «Гравитона»)
                        b1, bk = proj(e.big_x, e.big_y)
                        pul2 = 0.5 + 0.5 * math.sin(self.time * 7.0)
                        for i, rr0 in enumerate((110.0, 78.0, 48.0, 26.0)):
                            rv = rr0 * (0.88 + 0.12 * pul2) * bk
                            c_b = (145 - 22 * i, 75 + 24 * i, 238)
                            if is25:
                                pg.draw.ellipse(w, c_b, (b1[0] - rv, b1[1] - rv * 0.55, rv * 2, rv * 1.1), 2)
                            else:
                                pg.draw.circle(w, c_b, (int(b1[0]), int(b1[1])), max(2, int(round(rv))), 2)
                        angb = -self.time * 5.0
                        r_ab = 92.0 * bk
                        if is25:
                            rectb = pg.Rect(b1[0] - r_ab, b1[1] - r_ab * 0.55, r_ab * 2, r_ab * 1.1)
                        else:
                            rectb = pg.Rect(b1[0] - r_ab, b1[1] - r_ab, r_ab * 2, r_ab * 2)
                        for i in range(4):
                            a0 = angb + i * math.tau / 4.0
                            pg.draw.arc(w, (225, 180, 255), rectb, a0, a0 + 1.0, 3)
                        cr = max(3, int(round(20 * bk)))
                        pg.draw.circle(w, (12, 4, 28), (int(b1[0]), int(b1[1])), cr)
                        pg.draw.circle(w, (190, 130, 255), (int(b1[0]), int(b1[1])), cr, 2)
                        if e.big_t > 0.0:
                            frac_b = clamp(e.big_t / BIG_GRAV_TIME, 0.0, 1.0)
                            rb = 118.0 * bk
                            rect_t = pg.Rect(b1[0] - rb, b1[1] - rb, rb * 2, rb * 2)
                            pg.draw.arc(w, (255, 200, 255), rect_t, -math.pi / 2.0,
                                        -math.pi / 2.0 + frac_b * math.tau, 3)
            elif e.kind == "repairer" and getattr(e, "beam_t", 0.0) > 0.0:
                tg = getattr(e, "beam_target", None)
                if tg is not None and not tg.dead:
                    p1, k = proj(e.x, e.y)
                    p2, _ = proj(tg.x, tg.y)
                    col = (120, 255, 190) if tg.hp < tg.max_hp else (150, 200, 255)
                    pg.draw.line(w, col, p1, p2, max(2, int(round(5 * k))))
                    pg.draw.line(w, WHITE, p1, p2, max(1, int(round(2 * k))))
        # кольца активации способностей («Залп», «Стазис») и контур стазиса вокруг игрока
        for rg in self.fx_rings:
            x0, y0, r0, r1, tt, dd, col, wd0 = rg
            kk = clamp(tt / dd, 0.0, 1.0)
            rr = r0 + (r1 - r0) * ((1.0 - kk) ** 0.7)
            p1, k = proj(x0, y0)
            wd = max(1, int(round(wd0 * (0.35 + 0.65 * kk) * k)))
            if is25:
                pg.draw.ellipse(w, col, (p1[0] - rr, p1[1] - rr * 0.55, rr * 2, rr * 1.1), wd)
            else:
                pg.draw.circle(w, col, (int(p1[0]), int(p1[1])), max(2, int(round(rr))), wd)
        pp = self.player
        if pp is not None and pp.alive and getattr(pp, "stasis_t", 0.0) > 0.0 and self.state == "playing":
            p1, k = proj(pp.x, pp.y)
            pul = 0.5 + 0.5 * math.sin(self.time * 7.0)
            rr = 30.0 + 4.0 * pul
            if is25:
                pg.draw.ellipse(w, (150, 230, 255), (p1[0] - rr, p1[1] - rr * 0.55, rr * 2, rr * 1.1), 2)
            else:
                pg.draw.circle(w, (150, 230, 255), (int(p1[0]), int(p1[1])), int(rr), 2)
        # паралич от луча стазиса: фиолетовое кольцо и разряды вокруг корабля
        if self.paralysis_t > 0.0 and pp is not None and pp.alive and self.state == "playing":
            p1, k = proj(pp.x, pp.y)
            pul3 = 0.5 + 0.5 * math.sin(self.time * 16.0)
            rr = 28.0 + 6.0 * pul3
            if is25:
                pg.draw.ellipse(w, (200, 140, 255), (p1[0] - rr, p1[1] - rr * 0.55, rr * 2, rr * 1.1), 2)
            else:
                pg.draw.circle(w, (200, 140, 255), (int(p1[0]), int(p1[1])), int(rr), 2)
            for i in range(5):
                a = self.time * 7.0 + i * math.tau / 5.0
                x1_ = p1[0] + math.cos(a) * rr
                y1_ = p1[1] + math.sin(a) * rr
                x2_ = p1[0] + math.cos(a + 0.4) * (rr + 10.0 + 4.0 * pul3)
                y2_ = p1[1] + math.sin(a + 0.4) * (rr + 10.0 + 4.0 * pul3)
                pg.draw.line(w, (235, 205, 255), (x1_, y1_), (x2_, y2_), 2)

    def draw_banner(self):
        alpha = int(255 * clamp(self.wave_banner / 0.45, 0.0, 1.0))
        is_boss = "БОСС" in self.banner_text
        color = RED if is_boss else CYAN
        cx, cy = WIDTH // 2, int(HEIGHT * 0.34)
        draw_text(self.screen, self.banner_text, 46, (0, 0, 0), (cx + 3, cy + 3), anchor="center", alpha=alpha)
        draw_text(self.screen, self.banner_text, 46, color, (cx, cy), anchor="center", alpha=alpha)

    def draw_pause(self):
        s = self.screen
        self.fill_overlay(s, (4, 6, 16, 190))

        p = self.player
        draw_glow_text(s, "ПАУЗА", 42, WHITE, (WIDTH // 2, 62), (70, 130, 190))
        if p.level >= MAX_LEVEL:
            sub = f"УРОВЕНЬ {p.level} · МАКС"
        else:
            sub = f"УРОВЕНЬ {p.level} · ОПЫТ {p.xp}/{xp_needed(p.level)}"
        draw_text(s, sub, 15, (150, 162, 190), (WIDTH // 2, 104), anchor="center")

        # список всех полученных улучшений
        owned = [k for k, u in UPGRADES.items() if p.upg[k] > 0]
        rows = max(1, len(owned))
        panel = pg.Rect(36, 126, WIDTH - 72, 22 + rows * 30)
        pg.draw.rect(s, (12, 18, 38), panel, border_radius=14)
        pg.draw.rect(s, (56, 72, 108), panel, 2, border_radius=14)

        if not owned:
            draw_text(s, "Улучшений пока нет", 17, (150, 160, 185), (WIDTH // 2, panel.centery), anchor="center")
        else:
            y = panel.y + 12
            for key in owned:
                u = UPGRADES[key]
                col = RARITIES[u["rarity"]]["color"]
                s.blit(get_icon_surface(key, col, 18), rp(panel.x + 12, y + 2))
                name = single_line_title(u["title"])
                if u["max"] > 1:
                    name += f"  ×{p.upg[key]}"
                draw_text(s, name, 16, col, (panel.x + 36, y))
                draw_text(s, u["status"](p), 14, (175, 185, 205), (panel.right - 14, y + 2), anchor="topright")
                y += 30

        hy = panel.bottom + 26
        draw_text(s, "P / ESC  ·  A / Start — продолжить", 20, WHITE, (WIDTH // 2, hy), anchor="center")
        draw_text(s, "Q  ·  B / Back — выйти в меню", 17, DIM, (WIDTH // 2, hy + 30), anchor="center")

    def draw_gameover(self):
        self.fill_overlay(self.screen, (16, 2, 8, 160))
        draw_glow_text(self.screen, "ИГРА ОКОНЧЕНА", 46, (255, 120, 120), (WIDTH // 2, HEIGHT // 2 - 126), (120, 30, 40))
        draw_text(self.screen, f"СЧЁТ  {self.score}", 34, WHITE, (WIDTH // 2, HEIGHT // 2 - 54), anchor="center")
        if self.new_record:
            draw_text(self.screen, "НОВЫЙ РЕКОРД!", 22, YELLOW, (WIDTH // 2, HEIGHT // 2 - 12), anchor="center")
        else:
            draw_text(self.screen, f"РЕКОРД  {self.highscore}", 20, DIM, (WIDTH // 2, HEIGHT // 2 - 12), anchor="center")
        draw_text(self.screen, f"МОНЕТ ЗА ЗАБЕГ: +{self.last_run_coins}   ·   ВСЕГО: {self.profile.get('coins', 0)}",
                  17, (255, 214, 80), (WIDTH // 2, HEIGHT // 2 + 26), anchor="center")
        draw_text(self.screen, "R или ENTER — сыграть ещё", 22, WHITE, (WIDTH // 2, HEIGHT // 2 + 72), anchor="center")
        draw_text(self.screen, "ESC или Q — в главное меню", 18, DIM, (WIDTH // 2, HEIGHT // 2 + 106), anchor="center")

    def draw_levelup(self):
        s = self.screen
        self.fill_overlay(s, (4, 8, 22, 190))

        p = self.player
        lvl = p.level - self.pending_levels + 1
        draw_glow_text(s, f"УРОВЕНЬ {lvl}!", 46, (255, 236, 150), (WIDTH // 2, 120), (110, 76, 24))
        draw_text(s, "Выберите одно улучшение", 19, (205, 215, 235), (WIDTH // 2, 166), anchor="center")

        n = len(self.level_choices)
        cw, ch, gap = 160, 320, 12
        total = n * cw + max(0, n - 1) * gap
        x0 = (WIDTH - total) // 2
        top = 208
        self.card_rects = []
        for i, key in enumerate(self.level_choices):
            up = UPGRADES[key]
            rar = RARITIES[up["rarity"]]
            col = rar["color"]
            stack = p.upg[key] + 1
            selected = (i == self.selection)
            cx = x0 + i * (cw + gap)
            cy = top - (8 if selected else 0)
            rect = pg.Rect(cx, cy, cw, ch)
            self.card_rects.append(rect)

            # мягкое свечение у эпических и легендарных карточек
            if up["rarity"] in ("epic", "legendary") and not selected:
                sc = pg._ss_render.scale
                halo = pg.Surface((max(1, int(round((cw + 26) * sc))), max(1, int(round((ch + 26) * sc)))), pg.SRCALPHA)
                st = pg._ss_render
                old = (st.scale, st.ox, st.oy)
                st.scale, st.ox, st.oy = 1.0, 0.0, 0.0
                try:
                    pg.draw.rect(halo, (*col, 38), halo.get_rect(), border_radius=int(round(20 * sc)))
                finally:
                    st.scale, st.ox, st.oy = old
                s.blit(halo, rp(cx - 13, cy - 13))

            # рамка и фон карточки
            if selected:
                pg.draw.rect(s, col, rect.inflate(8, 8), border_radius=16)
                pg.draw.rect(s, (22, 30, 56), rect, border_radius=12)
            else:
                pg.draw.rect(s, (14, 20, 40), rect, border_radius=12)
                pg.draw.rect(s, tuple(int(c * 0.55) for c in col), rect, 2, border_radius=12)

            # редкость
            draw_text(s, rar["name"], 12, col, (cx + cw // 2, cy + 10), anchor="midtop")

            # индикатор стаков (заполненные кружки — сколько уже взято)
            mx = up["max"]
            pip_r, pip_gap = 4, 5
            pw = mx * pip_r * 2 + (mx - 1) * pip_gap
            px = cx + cw // 2 - pw // 2 + pip_r
            for j in range(mx):
                c_pip = col if j < stack else (66, 80, 112)
                pg.draw.circle(s, c_pip, (px + j * (pip_r * 2 + pip_gap), cy + 36), pip_r)

            # иконка
            draw_upgrade_icon(s, key, cx + cw // 2, cy + 66, col)

            # название (с учётом явных переносов)
            ty = cy + 98
            for line in up["title"].split("\n"):
                title_col = col if selected else tuple(min(255, int(c * 0.85)) for c in col)
                draw_text(s, line, 19, title_col, (cx + cw // 2, ty), anchor="midtop")
                ty += 23

            # описание
            df = get_font(14, False)
            lines = wrap_text(up["desc"](p), df, cw - 22)
            dy = ty + 6
            desc_col = (215, 222, 240) if selected else (150, 160, 185)
            sc = pg._ss_render.scale
            dfs = get_font(max(8, int(round(14 * sc))), False)
            for ln in lines:
                img = dfs.render(ln, True, desc_col)
                s.blit(img, img.get_rect(midtop=rp(cx + cw // 2, dy)))
                dy += 18

            # клавиша-номер
            kbox = pg.Rect(cx + cw // 2 - 16, cy + ch - 42, 32, 30)
            pg.draw.rect(s, (10, 14, 30), kbox, border_radius=8)
            pg.draw.rect(s, col if selected else (90, 100, 130), kbox, 2, border_radius=8)
            draw_text(s, str(i + 1), 20, WHITE if selected else DIM, kbox.center, anchor="center")

        hint = "1 · 2 · 3  —  выбрать      ← →  и  ENTER      или клик мышью"
        draw_text(s, hint, 15, (150, 160, 185), (WIDTH // 2, 604), anchor="center")

    # -------------------------------------------------------------- главный цикл
    def run(self):
        try:
            while self.running:
                dt = min(self.clock.tick(FPS) / 1000.0, 0.05)
                self.handle_events()
                self.update(dt)
                self.draw()
                self.present()
        finally:
            pg.quit()


if __name__ == "__main__":
    if SMOKE_TEST:
        try:
            g = Game()
            g.draw()
            g.present()
            g.new_game()
            g.update(1 / 60)
            g.draw()
            g.persist_all()
            pg.quit()
            sys.exit(0)
        except Exception:
            sys.exit(1)
    Game().run()
