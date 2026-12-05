"""Сборка кулинарной книги в PDF.

Белые страницы, рисунки «от руки» фломастером (контуры) и маркерами
(заливка штрихами, выделитель под заголовками), рукописные шрифты.
"""
import io
import math
import os
import random
from xml.sax.saxutils import escape

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame,
                                KeepTogether, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

import storage

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

PAGE_W, PAGE_H = A5
MARGIN_X = 14 * mm
MARGIN_TOP = 16 * mm
MARGIN_BOTTOM = 16 * mm

# Палитра: чёрный фломастер + яркие маркеры
PAPER = HexColor("#FFFFFF")
INK = HexColor("#262626")        # чёрный фломастер
INK_SOFT = HexColor("#5E5E5E")
LINE = HexColor("#D2D2D2")       # линейки, точки в содержании
RED = HexColor("#E2412F")
ORANGE = HexColor("#F7902A")
YELLOW = HexColor("#FFD43B")
GREEN = HexColor("#5DAE4B")
BLUE = HexColor("#3D8BD9")
PINK = HexColor("#F0688E")
BROWN = HexColor("#B8743A")

_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    for name, file in [
        ("Title", "AmaticSC-Bold.ttf"),
        ("Hand", "Caveat-Regular.ttf"),
        ("HandBold", "Caveat-Bold.ttf"),
        ("Body", "Neucha-Regular.ttf"),
    ]:
        pdfmetrics.registerFont(TTFont(name, os.path.join(FONT_DIR, file)))
    _fonts_ready = True


def _clean(text):
    """Экранировать текст для Paragraph и заменить символы, которых нет в шрифтах."""
    text = (text or "").replace("½", "1/2").replace("¼", "1/4").replace("¾", "3/4")
    text = text.replace("⅓", "1/3").replace("⅔", "2/3").replace("×", "x")
    _register_fonts()
    known = pdfmetrics.getFont("Body").face.charWidths
    text = "".join(ch for ch in text if ord(ch) in known or ch in "\n\t")
    return escape(text).replace("\n", "<br/>")


def _rng(seed):
    if isinstance(seed, str):
        seed = sum((i + 1) * ord(ch) for i, ch in enumerate(seed))
    return random.Random(seed)


# ---------------------------------------------------------------------------
# Фломастер и маркеры
# ---------------------------------------------------------------------------

def felt_line(c, x1, y1, x2, y2, rnd, amp=0.6, width=1.5, color=INK):
    """Линия фломастером: чуть дрожит, скруглённые концы."""
    length = math.hypot(x2 - x1, y2 - y1)
    n = max(2, int(length / 8))
    nx, ny = -(y2 - y1) / (length or 1), (x2 - x1) / (length or 1)
    p = c.beginPath()
    p.moveTo(x1, y1)
    for i in range(1, n + 1):
        t = i / n
        j = rnd.uniform(-amp, amp) if i < n else 0
        p.lineTo(x1 + (x2 - x1) * t + nx * j, y1 + (y2 - y1) * t + ny * j)
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.setLineCap(1)
    c.setLineJoin(1)
    c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def felt_poly(c, points, rnd, width=1.6, color=INK, closed=False):
    """Ломаная фломастером: каждый отрезок слегка дрожит."""
    pts = list(points) + ([points[0]] if closed else [])
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        felt_line(c, x1, y1, x2, y2, rnd, amp=0.7, width=width, color=color)


def felt_path(c, path, width=1.5, color=INK):
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.setLineCap(1)
    c.setLineJoin(1)
    c.drawPath(path, stroke=1, fill=0)
    c.restoreState()


def marker_fill(c, make_path, bbox, color, rnd, alpha=0.75, width=6.0, angle=None, shift=1.2):
    """Заливка маркером: параллельные полупрозрачные штрихи внутри контура.

    Наложения штрихов дают характерные тёмные полосы, как у настоящего маркера.
    make_path — функция, возвращающая новый путь (путь расходуется на обрезку).
    """
    x0, y0, x1, y1 = bbox
    angle = math.radians(angle if angle is not None else rnd.uniform(30, 55))
    dx, dy = math.cos(angle), math.sin(angle)
    px, py = -dy, dx
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    half = math.hypot(x1 - x0, y1 - y0) / 2 + width
    c.saveState()
    # заливка чуть съезжает с контура — как при раскрашивании маркером
    c.translate(rnd.uniform(-shift, shift), rnd.uniform(-shift, shift))
    c.clipPath(make_path(), stroke=0, fill=0)
    c.setStrokeColor(color)
    c.setStrokeAlpha(alpha)
    c.setLineWidth(width)
    c.setLineCap(0)
    step = width * 0.72
    off = -half
    while off <= half:
        j = rnd.uniform(-0.6, 0.6)
        ox, oy = cx + px * (off + j), cy + py * (off + j)
        tilt = rnd.uniform(-0.03, 0.03)
        ex, ey = dx + px * tilt, dy + py * tilt
        c.line(ox - ex * half, oy - ey * half, ox + ex * half, oy + ey * half)
        off += step
    c.restoreState()


def highlighter(c, x0, x1, y, h, rnd, color=YELLOW, alpha=0.55):
    """Мазок текстовыделителем — два слегка неровных прохода."""
    c.saveState()
    c.setStrokeColor(color)
    c.setStrokeAlpha(alpha)
    c.setLineCap(0)
    for k in range(2):
        c.setLineWidth(h * (0.62 if k else 0.7))
        yy = y + (k - 0.5) * h * 0.28 + rnd.uniform(-0.8, 0.8)
        p = c.beginPath()
        p.moveTo(x0 + rnd.uniform(-3, 2), yy + rnd.uniform(-1, 1))
        p.curveTo(x0 + (x1 - x0) * 0.35, yy + rnd.uniform(-1.5, 1.5),
                  x0 + (x1 - x0) * 0.7, yy + rnd.uniform(-1.5, 1.5),
                  x1 + rnd.uniform(-2, 4), yy + rnd.uniform(-1.5, 1.5))
        c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def _circle_path(c, cx, cy, r):
    def make():
        p = c.beginPath()
        p.circle(cx, cy, r)
        return p
    return make


def felt_circle(c, cx, cy, r, rnd, width=1.4, color=INK, fill=None, overshoot=0.3):
    """Кружок от руки: заливка маркером + не до конца замкнутый контур фломастером."""
    if fill is not None:
        fr = r * 1.02
        ox, oy = rnd.uniform(-0.12, 0.12) * r, rnd.uniform(-0.12, 0.12) * r
        marker_fill(c, _circle_path(c, cx + ox, cy + oy, fr),
                    (cx - fr + ox, cy - fr + oy, cx + fr + ox, cy + fr + oy), fill, rnd,
                    width=max(2.0, r * 0.55))
    start = rnd.uniform(0, 2 * math.pi)
    steps = 30
    total = 2 * math.pi * (1 + overshoot * rnd.uniform(0.3, 1))
    p = c.beginPath()
    for i in range(steps + 1):
        a = start + total * i / steps
        rr = r * (1 + rnd.uniform(-0.05, 0.05))
        x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
        p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
    felt_path(c, p, width, color)


def sparkle(c, x, y, s, rnd, color=ORANGE):
    for a in (0.15, math.pi / 2 + 0.15):
        felt_line(c, x - s * math.cos(a), y - s * math.sin(a),
                  x + s * math.cos(a), y + s * math.sin(a), rnd, amp=0.2, width=1.4, color=color)


def dots(c, x, y, rnd, color=YELLOW, n=3, r=1.6):
    for _ in range(n):
        c.saveState()
        c.setFillColor(color)
        c.circle(x + rnd.uniform(-8, 8), y + rnd.uniform(-6, 6), r, stroke=0, fill=1)
        c.restoreState()


# --- Дудлы ------------------------------------------------------------------

def doodle_citrus(c, x, y, r, rnd):
    felt_circle(c, x, y, r, rnd, width=1.5, fill=ORANGE, overshoot=0.15)
    inner = r * 0.78
    marker_fill(c, _circle_path(c, x, y, inner), (x - inner, y - inner, x + inner, y + inner),
                YELLOW, rnd, width=max(2, r * 0.4))
    for i in range(8):
        a = i * math.pi / 4 + rnd.uniform(-0.06, 0.06)
        felt_line(c, x, y, x + inner * math.cos(a), y + inner * math.sin(a), rnd,
                  amp=0.15, width=0.8, color=INK)


def doodle_berries(c, x, y, r, rnd, color=RED):
    for dx, dy in ((0, 0), (r * 1.8, r * 0.4), (r * 0.8, r * 1.6)):
        felt_circle(c, x + dx, y + dy, r, rnd, width=1.2, fill=color, overshoot=0.1)
        c.saveState()
        c.setFillColor(PAPER)
        c.circle(x + dx - r * 0.35, y + dy + r * 0.35, r * 0.2, stroke=0, fill=1)
        c.restoreState()
    felt_line(c, x + r * 0.8, y + r * 2.5, x + r * 1.3, y + r * 3.8, rnd, width=1.3, color=GREEN)


def doodle_leaf(c, x, y, s, rnd, angle=0.0, color=GREEN):
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)

    def make():
        p = c.beginPath()
        p.moveTo(0, 0)
        p.curveTo(s * 0.3, s * 0.38, s * 0.75, s * 0.38, s, 0)
        p.curveTo(s * 0.75, -s * 0.38, s * 0.3, -s * 0.38, 0, 0)
        return p
    marker_fill(c, make, (0, -s * 0.4, s, s * 0.4), color, rnd, width=max(2.5, s * 0.22))
    felt_path(c, make(), 1.2)
    felt_line(c, -s * 0.15, 0, s * 0.85, 0, rnd, amp=0.15, width=0.8)
    c.restoreState()


def doodle_sprig(c, x, y, s, rnd):
    felt_line(c, x, y, x + s * 0.2, y + s, rnd, amp=0.6, width=1.5, color=INK)
    for i in range(4):
        t = 0.2 + i * 0.2
        px, py = x + s * 0.2 * t, y + s * t
        doodle_leaf(c, px, py, s * 0.32, rnd, angle=35 + rnd.uniform(-10, 10))
        doodle_leaf(c, px, py, s * 0.32, rnd, angle=145 + rnd.uniform(-10, 10))


def _steam(c, x, y, h, rnd):
    for k in range(3):
        sx = x + (k - 1) * h * 0.35
        p = c.beginPath()
        p.moveTo(sx, y)
        p.curveTo(sx - h * 0.18, y + h * 0.3, sx + h * 0.18, y + h * 0.6, sx, y + h)
        felt_path(c, p, 1.1, INK_SOFT)


def doodle_bowl(c, x, y, w, rnd):
    h = w * 0.45

    def body():
        p = c.beginPath()
        p.moveTo(x - w / 2, y + h * 0.75)
        p.curveTo(x - w / 2, y - h * 0.15, x + w / 2, y - h * 0.15, x + w / 2, y + h * 0.75)
        p.close()
        return p

    def soup():
        p = c.beginPath()
        p.ellipse(x - w / 2, y + h * 0.62, w, h * 0.26)
        return p
    marker_fill(c, body, (x - w / 2, y - h * 0.2, x + w / 2, y + h * 0.8), BLUE, rnd, width=w * 0.07)
    # узор на миске
    for k in range(-2, 3):
        felt_circle(c, x + k * w * 0.16, y + h * 0.35, w * 0.025, rnd, width=0.9, color=PAPER, overshoot=0)
    marker_fill(c, soup, (x - w / 2, y + h * 0.6, x + w / 2, y + h * 0.9), ORANGE, rnd, width=w * 0.06, angle=10)
    p = c.beginPath()
    p.moveTo(x - w / 2, y + h * 0.75)
    p.curveTo(x - w / 2, y - h * 0.15, x + w / 2, y - h * 0.15, x + w / 2, y + h * 0.75)
    felt_path(c, p, 1.7)
    felt_path(c, soup(), 1.5)
    felt_line(c, x - w * 0.18, y - h * 0.02, x + w * 0.18, y - h * 0.02, rnd, width=1.6)
    # зелень в супе
    for _ in range(4):
        doodle_leaf(c, x + rnd.uniform(-w * 0.3, w * 0.25), y + h * 0.74, w * 0.07, rnd,
                    angle=rnd.uniform(0, 360))
    # ложка
    felt_line(c, x + w * 0.14, y + h * 0.82, x + w * 0.44, y + h * 1.55, rnd, width=2.2, color=BROWN)
    _steam(c, x - w * 0.08, y + h * 1.05, h * 0.9, rnd)


def doodle_cup(c, x, y, w, rnd, drink=PINK):
    h = w * 1.1

    def glass():
        p = c.beginPath()
        p.moveTo(x - w / 2, y + h)
        p.lineTo(x - w * 0.38, y)
        p.lineTo(x + w * 0.38, y)
        p.lineTo(x + w / 2, y + h)
        p.close()
        return p

    def liquid():
        p = c.beginPath()
        p.moveTo(x - w * 0.47, y + h * 0.8)
        p.lineTo(x - w * 0.38, y)
        p.lineTo(x + w * 0.38, y)
        p.lineTo(x + w * 0.47, y + h * 0.8)
        p.close()
        return p
    marker_fill(c, liquid, (x - w / 2, y, x + w / 2, y + h * 0.8), drink, rnd, width=w * 0.12)
    felt_poly(c, [(x - w / 2, y + h), (x - w * 0.38, y), (x + w * 0.38, y), (x + w / 2, y + h)], rnd, 1.7)
    felt_line(c, x - w * 0.47, y + h * 0.8, x + w * 0.47, y + h * 0.8, rnd, width=1.0)
    # ручка
    p = c.beginPath()
    p.moveTo(x + w * 0.46, y + h * 0.8)
    p.curveTo(x + w * 0.88, y + h * 0.8, x + w * 0.82, y + h * 0.28, x + w * 0.41, y + h * 0.3)
    felt_path(c, p, 1.7)
    # палочка корицы
    felt_line(c, x + w * 0.05, y + h * 0.5, x + w * 0.3, y + h * 1.3, rnd, width=3.2, color=BROWN)
    doodle_citrus(c, x - w * 0.42, y + h * 1.0, w * 0.22, rnd)
    _steam(c, x - w * 0.05, y + h * 1.15, h * 0.4, rnd)


def doodle_whisk(c, x, y, s, rnd):
    felt_line(c, x, y, x + s * 0.12, y + s * 0.45, rnd, amp=0.3, width=s * 0.07, color=RED)
    top_x, top_y = x + s * 0.12, y + s * 0.45
    for k in range(-2, 3):
        p = c.beginPath()
        p.moveTo(top_x, top_y)
        p.curveTo(top_x + k * s * 0.14, top_y + s * 0.25, top_x + k * s * 0.1, top_y + s * 0.55,
                  top_x + s * 0.05, top_y + s * 0.6)
        felt_path(c, p, 1.2)


def doodle_rolling_pin(c, x, y, s, rnd):
    c.saveState()
    c.translate(x, y)
    c.rotate(18)

    def body():
        p = c.beginPath()
        p.roundRect(-s * 0.32, -s * 0.08, s * 0.64, s * 0.16, s * 0.05)
        return p
    marker_fill(c, body, (-s * 0.33, -s * 0.09, s * 0.33, s * 0.09), YELLOW, rnd, width=s * 0.06)
    felt_path(c, body(), 1.5)
    for sign in (-1, 1):
        felt_line(c, sign * s * 0.32, 0, sign * s * 0.5, 0, rnd, amp=0.2, width=s * 0.05, color=BROWN)
    c.restoreState()


def doodle_egg(c, x, y, s, rnd):
    def make():
        p = c.beginPath()
        p.ellipse(x - s * 0.35, y, s * 0.7, s)
        return p
    marker_fill(c, make, (x - s * 0.35, y, x + s * 0.35, y + s), HexColor("#F3D9B1"), rnd, width=s * 0.18)
    felt_path(c, make(), 1.4)


DOODLES_BY_CATEGORY = {
    "Супы": "bowl", "Основные блюда": "bowl", "Гарниры": "bowl", "Соусы и заготовки": "bowl",
    "Напитки": "cup", "Завтраки": "breakfast",
    "Выпечка": "baking", "Десерты": "baking",
    "Салаты": "greens", "Закуски": "greens",
}


def draw_main_doodle(c, kind, x, y, size, rnd):
    """Крупная иллюстрация, центр снизу в (x, y), занимает примерно size×size."""
    if kind == "cup":
        doodle_cup(c, x - size * 0.05, y, size * 0.5, rnd)
        doodle_berries(c, x + size * 0.32, y + size * 0.02, size * 0.055, rnd)
    elif kind == "breakfast":
        doodle_cup(c, x - size * 0.18, y, size * 0.42, rnd, drink=BROWN)
        doodle_egg(c, x + size * 0.3, y, size * 0.2, rnd)
        doodle_berries(c, x + size * 0.16, y + size * 0.02, size * 0.05, rnd, color=BLUE)
    elif kind == "baking":
        doodle_whisk(c, x - size * 0.22, y, size * 0.85, rnd)
        doodle_rolling_pin(c, x + size * 0.18, y + size * 0.12, size * 0.7, rnd)
        doodle_egg(c, x + size * 0.28, y + size * 0.35, size * 0.17, rnd)
        doodle_berries(c, x + size * 0.02, y + size * 0.62, size * 0.05, rnd)
    elif kind == "greens":
        doodle_sprig(c, x - size * 0.25, y, size * 0.8, rnd)
        doodle_citrus(c, x + size * 0.2, y + size * 0.25, size * 0.18, rnd)
        doodle_leaf(c, x + size * 0.05, y + size * 0.62, size * 0.25, rnd, angle=20)
        doodle_berries(c, x + size * 0.18, y + size * 0.02, size * 0.05, rnd)
    else:
        doodle_bowl(c, x, y + size * 0.05, size * 0.85, rnd)
        doodle_leaf(c, x - size * 0.42, y + size * 0.1, size * 0.22, rnd, angle=120)
    sparkle(c, x - size * 0.4, y + size * 0.82, size * 0.045, rnd, color=ORANGE)
    sparkle(c, x + size * 0.42, y + size * 0.72, size * 0.035, rnd, color=BLUE)
    dots(c, x + size * 0.32, y + size * 0.92, rnd, color=YELLOW)


# ---------------------------------------------------------------------------
# Флоуаблы
# ---------------------------------------------------------------------------

class Marker(Flowable):
    """Невидимая метка: запоминает номер страницы и текущую категорию."""

    def __init__(self, key, category, registry):
        super().__init__()
        self.key, self.category, self.registry = key, category, registry
        self.width = self.height = 0

    def wrap(self, aw, ah):
        return 0, 0

    def draw(self):
        self.registry[self.key] = self.canv.getPageNumber()
        self.canv._recipe_category = self.category


class RecipeTitle(Flowable):
    def __init__(self, title, tags, seed, width):
        super().__init__()
        self.title, self.tags, self.seed = title, tags, seed
        self.width = width
        self.font_size = 40
        while pdfmetrics.stringWidth(title, "Title", self.font_size) > width * 0.95 and self.font_size > 30:
            self.font_size -= 1
        self.lines = self._split(title)
        self.height = len(self.lines) * self.font_size * 0.95 + 26

    def _split(self, text):
        if pdfmetrics.stringWidth(text, "Title", self.font_size) <= self.width * 0.95:
            return [text]
        lines, cur = [], ""
        for w in text.split():
            test = (cur + " " + w).strip()
            if pdfmetrics.stringWidth(test, "Title", self.font_size) > self.width * 0.95 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = test
        lines.append(cur)
        return lines

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        y = self.height - self.font_size * 0.8
        widest = 0
        for line in self.lines:
            lw = pdfmetrics.stringWidth(line, "Title", self.font_size)
            widest = max(widest, lw)
            highlighter(c, -2, lw + 4, y + self.font_size * 0.22, self.font_size * 0.5, rnd, color=YELLOW)
            y -= self.font_size * 0.95
        y = self.height - self.font_size * 0.8
        c.setFillColor(RED)
        c.setFont("Title", self.font_size)
        for line in self.lines:
            c.drawString(0, y, line)
            y -= self.font_size * 0.95
        line_y = y + self.font_size * 0.55
        felt_line(c, 0, line_y, min(widest + 8, self.width), line_y + 1, rnd, amp=0.8, width=2.2, color=ORANGE)
        sparkle(c, min(widest + 18, self.width - 4), line_y + self.font_size * 0.7, 4, rnd, color=BLUE)
        # «ярлычки» с порциями и временем
        x = 0
        colors = [GREEN, BLUE]
        for i, tag in enumerate(self.tags):
            tw = pdfmetrics.stringWidth(tag, "HandBold", 13) + 12
            c.saveState()
            c.translate(x, line_y - 21)
            c.rotate(rnd.uniform(-2, 2))
            col = colors[i % 2]

            def box(tw=tw):
                p = c.beginPath()
                p.roundRect(0, 0, tw, 16, 5)
                return p
            marker_fill(c, box, (0, 0, tw, 16), col, rnd, alpha=0.35, width=5)
            felt_path(c, box(), 1.2, col)
            c.setFillColor(INK)
            c.setFont("HandBold", 13)
            c.drawString(6, 4.5, tag)
            c.restoreState()
            x += tw + 8


TAG_COLORS = [BLUE, GREEN, PINK, ORANGE]


class Hashtags(Flowable):
    """Хэштеги рецепта, подчёркнутые маркером; переносятся на новую строку."""

    FONT, SIZE, GAP, LINE_H = "HandBold", 13.5, 10, 17

    def __init__(self, tags, seed):
        super().__init__()
        self.tags = ["#" + t for t in tags]
        self.seed = seed

    def _layout(self, aw):
        rows, x, row = [], 0, []
        for t in self.tags:
            w = pdfmetrics.stringWidth(t, self.FONT, self.SIZE)
            if row and x + w > aw:
                rows.append(row)
                row, x = [], 0
            row.append((t, x, w))
            x += w + self.GAP
        if row:
            rows.append(row)
        return rows

    def wrap(self, aw, ah):
        self.width = aw
        self.rows = self._layout(aw)
        self.height = len(self.rows) * self.LINE_H
        return aw, self.height

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        y = self.height - self.LINE_H + 4
        i = 0
        for row in self.rows:
            for t, x, w in row:
                col = TAG_COLORS[(i + len(self.seed)) % len(TAG_COLORS)]
                highlighter(c, x - 1, x + w + 1, y + 1.5, 5, rnd, color=col, alpha=0.35)
                c.setFillColor(INK)
                c.setFont(self.FONT, self.SIZE)
                c.drawString(x, y, t)
                i += 1
            y -= self.LINE_H


class Bulleted(Flowable):
    """Абзац с рисованным маркером слева: кружок-чекбокс или номер шага."""

    def __init__(self, paragraph, seed, number=None, indent=16):
        super().__init__()
        self.p, self.seed, self.number, self.indent = paragraph, seed, number, indent

    def wrap(self, aw, ah):
        _, h = self.p.wrap(aw - self.indent, ah)
        self.width, self.height = aw, h
        return aw, h

    def split(self, aw, ah):
        return []

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        first_line = self.height - self.p.style.leading * 0.5 - 1
        if self.number is None:
            felt_circle(c, 5, first_line + 1, 3.6, rnd, width=1.2, color=INK)
        else:
            felt_circle(c, 7, first_line + 1, 7, rnd, width=1.3, color=INK, fill=ORANGE, overshoot=0.15)
            c.setFillColor(INK)
            c.setFont("HandBold", 12)
            c.drawCentredString(7, first_line - 2.8, str(self.number))
        self.p.drawOn(c, self.indent, 0)


class SectionHeading(Flowable):
    def __init__(self, text, seed, color=RED, size=22, mark=ORANGE):
        super().__init__()
        self.text, self.seed, self.color, self.size, self.mark = text, seed, color, size, mark
        self.height = size + 6

    def wrap(self, aw, ah):
        self.width = aw
        return aw, self.height

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        tw = pdfmetrics.stringWidth(self.text, "Title", self.size)
        highlighter(c, -2, tw + 3, 6 + self.size * 0.12, self.size * 0.32, rnd, color=self.mark, alpha=0.4)
        c.setFillColor(self.color)
        c.setFont("Title", self.size)
        c.drawString(0, 6, self.text)
        sparkle(c, tw + 9, self.size * 0.6, 3.2, rnd, color=BLUE)


class Photo(Flowable):
    """Фото, «вклеенное» в книгу: белая рамка с контуром, наклон, цветной скотч."""

    def __init__(self, path, max_w, max_h, seed):
        super().__init__()
        self.img = ImageReader(path)
        iw, ih = self.img.getSize()
        scale = min(max_w * 0.86 / iw, max_h * 0.86 / ih)
        self.iw, self.ih = iw * scale, ih * scale
        self.seed = seed
        self.width, self.height = max_w, self.ih + 22

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        angle = rnd.uniform(-3, 3)
        b = 5
        c.saveState()
        c.translate(self.width / 2, self.height / 2)
        c.rotate(angle)
        w, h = self.iw, self.ih
        c.setFillColor(Color(0, 0, 0, alpha=0.07))
        c.rect(-w / 2 - b + 2, -h / 2 - b - 2, w + 2 * b, h + 2 * b, stroke=0, fill=1)
        c.setFillColor(PAPER)
        c.rect(-w / 2 - b, -h / 2 - b, w + 2 * b, h + 2 * b, stroke=0, fill=1)
        c.drawImage(self.img, -w / 2, -h / 2, w, h, mask="auto")
        for x1, y1, x2, y2 in ((-w / 2 - b, -h / 2 - b, w / 2 + b, -h / 2 - b),
                               (w / 2 + b, -h / 2 - b, w / 2 + b, h / 2 + b),
                               (w / 2 + b, h / 2 + b, -w / 2 - b, h / 2 + b),
                               (-w / 2 - b, h / 2 + b, -w / 2 - b, -h / 2 - b)):
            felt_line(c, x1, y1, x2, y2, rnd, amp=0.5, width=1.0, color=INK)
        tape = rnd.choice([YELLOW, PINK, BLUE, GREEN])
        for sx in (-1, 1):
            c.saveState()
            c.translate(sx * (w / 2 - 6), h / 2 + 2)
            c.rotate(-sx * 35 + rnd.uniform(-6, 6))

            def strip():
                p = c.beginPath()
                p.rect(-17, -6, 34, 12)
                return p
            marker_fill(c, strip, (-17, -6, 17, 6), tape, rnd, alpha=0.6, width=4, angle=90)
            c.restoreState()
        c.restoreState()


class Doodle(Flowable):
    def __init__(self, kind, width, height, seed):
        super().__init__()
        self.kind, self.width, self.height, self.seed = kind, width, height, seed

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        size = min(self.width, self.height) * 0.95
        draw_main_doodle(self.canv, self.kind, self.width / 2, self.height * 0.08, size, _rng(self.seed))


class NoteBox(Flowable):
    """Заметка с советом в рамке, нарисованной фломастером."""

    def __init__(self, text, seed, style):
        super().__init__()
        self.seed = seed
        self.p = Paragraph(_clean(text), style)

    def wrap(self, aw, ah):
        self.width = aw
        _, h = self.p.wrap(aw - 28, ah)
        self.height = h + 30
        return aw, self.height

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        w, h = self.width, self.height
        for (x1, y1, x2, y2) in ((2, 2, w - 2, 2), (w - 2, 2, w - 2, h - 2),
                                 (w - 2, h - 2, 2, h - 2), (2, h - 2, 2, 2)):
            felt_line(c, x1, y1, x2, y2, rnd, amp=0.7, width=1.5, color=GREEN)
        tw = pdfmetrics.stringWidth("Совет", "HandBold", 16)
        highlighter(c, 10, 14 + tw, h - 14, 10, rnd, color=GREEN, alpha=0.35)
        c.setFillColor(INK)
        c.setFont("HandBold", 16)
        c.drawString(12, h - 19, "Совет")
        sparkle(c, w - 14, h - 12, 3.5, rnd, color=ORANGE)
        self.p.drawOn(c, 14, 8)


class TocLine(Flowable):
    def __init__(self, title, page, width):
        super().__init__()
        self.title, self.page, self.width, self.height = title, page, width, 16

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setFont("Body", 10.5)
        c.setFillColor(INK)
        title = self.title
        num = str(self.page or "")
        max_w = self.width - 40
        while pdfmetrics.stringWidth(title, "Body", 10.5) > max_w and len(title) > 3:
            title = title[:-2]
        if title != self.title:
            title = title.rstrip() + "…"
        c.drawString(10, 3, title)
        c.drawRightString(self.width, 3, num)
        tw = pdfmetrics.stringWidth(title, "Body", 10.5)
        c.setFillColor(LINE)
        x = 10 + tw + 5
        while x < self.width - pdfmetrics.stringWidth(num, "Body", 10.5) - 5:
            c.circle(x, 4, 0.6, stroke=0, fill=1)
            x += 4


class NotesLines(Flowable):
    """Разлинованное поле «Мои заметки» на оставшемся месте страницы."""

    MIN_H = 38 * mm

    def __init__(self, seed):
        super().__init__()
        self.seed = seed

    def wrap(self, aw, ah):
        self.width = aw
        self.height = ah - 2 if ah >= self.MIN_H else 0
        return aw, self.height

    def split(self, aw, ah):
        return []

    def draw(self):
        if not self.height:
            return
        c, rnd = self.canv, _rng(self.seed)
        top = self.height - 10
        tw = pdfmetrics.stringWidth("Мои заметки", "HandBold", 16)
        highlighter(c, -2, tw + 3, top - 10, 9, rnd, color=PINK, alpha=0.35)
        c.setFillColor(INK)
        c.setFont("HandBold", 16)
        c.drawString(0, top - 14, "Мои заметки")
        y = top - 32
        while y > 6:
            felt_line(c, 0, y, self.width, y + rnd.uniform(-0.5, 0.5), rnd, amp=0.35, width=0.6, color=LINE)
            y -= 8 * mm


# ---------------------------------------------------------------------------
# Стили текста
# ---------------------------------------------------------------------------

def _styles():
    return {
        "desc": ParagraphStyle("desc", fontName="Hand", fontSize=14, leading=16, textColor=INK_SOFT),
        "ingredient": ParagraphStyle("ingredient", fontName="Hand", fontSize=14, leading=16, textColor=INK),
        "group": ParagraphStyle("group", fontName="HandBold", fontSize=14.5, leading=17,
                                textColor=ORANGE, spaceBefore=4),
        "step": ParagraphStyle("step", fontName="Body", fontSize=10.5, leading=14, textColor=INK),
        "note": ParagraphStyle("note", fontName="Hand", fontSize=13.5, leading=15.5, textColor=INK),
        "source": ParagraphStyle("source", fontName="Hand", fontSize=12, leading=14, textColor=INK_SOFT),
    }


def _servings_label(value):
    value = (value or "").strip()
    if not value.isdigit():
        return value
    n = int(value)
    if n % 10 == 1 and n % 100 != 11:
        word = "порция"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        word = "порции"
    else:
        word = "порций"
    return f"{n} {word}"


# ---------------------------------------------------------------------------
# Сборка книги
# ---------------------------------------------------------------------------

def _wrap_title(text, font, size, max_w):
    lines, cur = [], ""
    for w in text.split():
        test = (cur + " " + w).strip()
        if pdfmetrics.stringWidth(test, font, size) > max_w and cur:
            lines.append(cur)
            cur = w
        else:
            cur = test
    lines.append(cur)
    return lines


class CookbookDoc(BaseDocTemplate):
    def __init__(self, buf, book, **kw):
        super().__init__(buf, pagesize=A5, leftMargin=MARGIN_X, rightMargin=MARGIN_X,
                         topMargin=MARGIN_TOP, bottomMargin=MARGIN_BOTTOM,
                         title=book.get("title") or "Кулинарная книга",
                         author=book.get("author") or "", **kw)
        self.book = book
        frame = Frame(MARGIN_X, MARGIN_BOTTOM, PAGE_W - 2 * MARGIN_X,
                      PAGE_H - MARGIN_TOP - MARGIN_BOTTOM, id="main",
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates([
            PageTemplate("cover", frames=[frame], onPage=self._cover),
            PageTemplate("page", frames=[frame], onPageEnd=self._page_end),
        ])

    def _cover(self, c, doc):
        book = self.book
        rnd = _rng("cover-doodles")
        cx = PAGE_W / 2
        title = book.get("title") or "Кулинарная книга"
        size = 54
        lines = _wrap_title(title, "Title", size, PAGE_W - 2 * MARGIN_X)
        y = PAGE_H * 0.62 + (len(lines) - 1) * size * 0.5
        yy = y
        for line in lines:
            lw = pdfmetrics.stringWidth(line, "Title", size)
            highlighter(c, cx - lw / 2 - 6, cx + lw / 2 + 6, yy - size * 0.12, size * 0.55, rnd, color=YELLOW)
            yy -= size * 0.95
        c.setFillColor(RED)
        c.setFont("Title", size)
        for line in lines:
            c.drawCentredString(cx, y - size * 0.3, line)
            y -= size * 0.95
        felt_line(c, cx - 70, y + size * 0.35, cx + 70, y + size * 0.35 + 2, rnd, width=2.4, color=ORANGE)
        if book.get("subtitle"):
            c.setFillColor(INK)
            c.setFont("Hand", 20)
            c.drawCentredString(cx, y + 2, book["subtitle"])
        # дудлы вокруг названия
        doodle_cup(c, MARGIN_X + 40, PAGE_H * 0.12, 62, rnd)
        doodle_bowl(c, PAGE_W - MARGIN_X - 62, PAGE_H * 0.11, 110, rnd)
        doodle_whisk(c, PAGE_W - MARGIN_X - 46, PAGE_H * 0.76, 100, rnd)
        doodle_rolling_pin(c, PAGE_W - MARGIN_X - 100, PAGE_H * 0.88, 80, rnd)
        doodle_sprig(c, MARGIN_X + 12, PAGE_H * 0.76, 90, rnd)
        doodle_citrus(c, cx - 6, PAGE_H * 0.2, 22, rnd)
        doodle_citrus(c, cx + 30, PAGE_H * 0.14, 14, rnd)
        doodle_berries(c, cx + 36, PAGE_H * 0.27, 6, rnd)
        doodle_berries(c, MARGIN_X + 82, PAGE_H * 0.86, 5, rnd, color=BLUE)
        doodle_egg(c, MARGIN_X + 20, PAGE_H * 0.3, 26, rnd)
        doodle_citrus(c, MARGIN_X + 70, PAGE_H * 0.93, 12, rnd)
        doodle_leaf(c, cx - 50, PAGE_H * 0.3, 26, rnd, angle=140)
        for _ in range(8):
            sparkle(c, rnd.uniform(MARGIN_X, PAGE_W - MARGIN_X), rnd.uniform(PAGE_H * 0.3, PAGE_H * 0.9),
                    rnd.uniform(2.5, 4.5), rnd, color=rnd.choice([ORANGE, RED, BLUE, GREEN]))
        if book.get("author"):
            c.setFillColor(INK_SOFT)
            c.setFont("Hand", 16)
            c.drawCentredString(cx, MARGIN_BOTTOM - 2, book["author"])

    def _page_end(self, c, doc):
        n = c.getPageNumber()
        c.saveState()
        c.setFillColor(INK_SOFT)
        c.setFont("Hand", 13)
        c.drawCentredString(PAGE_W / 2, 8 * mm, f"~ {n} ~")
        cat = getattr(c, "_recipe_category", None)
        if cat:
            c.setFont("HandBold", 13)
            c.setFillColor(ORANGE)
            c.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 9 * mm, cat.lower())
        c.restoreState()


def _toc_flowables(recipes, pages, width, registry):
    out = [Marker("__toc__", None, registry), SectionHeading("Содержание", "toc", size=34), Spacer(1, 8)]
    style_cat = ParagraphStyle("tc", fontName="HandBold", fontSize=17, leading=20, textColor=ORANGE, spaceBefore=6)
    current = None
    for r in recipes:
        cat = r.get("category") or "Другое"
        if cat != current:
            out.append(Paragraph(_clean(cat), style_cat))
            current = cat
        out.append(TocLine(r.get("title") or "Без названия", pages.get(r["id"], 0), width))
    return out


def _tag_index_flowables(recipes, pages, width, registry):
    """Указатель по тегам: тег → рецепты с номерами страниц."""
    by_tag = {}
    for r in recipes:
        for t in r.get("tags") or []:
            by_tag.setdefault(t, []).append(r)
    if not by_tag:
        return []
    out = [PageBreak(), Marker("__index__", None, registry),
           SectionHeading("Указатель по тегам", "tag-index", size=34, mark=BLUE), Spacer(1, 8)]
    style = ParagraphStyle("ti", fontName="Body", fontSize=10, leading=13.5, textColor=INK,
                           spaceBefore=3, spaceAfter=3)
    hexes = ["#3D8BD9", "#5DAE4B", "#F0688E", "#F7902A"]
    for i, t in enumerate(sorted(by_tag)):
        items = [f"{_clean(r.get('title') or 'Без названия')}&nbsp;<font color='#5E5E5E'>{pages.get(r['id'], '')}</font>"
                 for r in sorted(by_tag[t], key=lambda r: (r.get("title") or "").lower())]
        head = (f"<font name='HandBold' size='15' color='{hexes[i % len(hexes)]}'>#{_clean(t)}</font>"
                f"&nbsp;&nbsp;")
        out.append(Paragraph(head + " · ".join(items), style))
    return out


def _recipe_flowables(r, styles, width, registry):
    seed = r["id"]
    cat = r.get("category") or "Другое"
    tags = [t for t in (_servings_label(r.get("servings")), r.get("time")) if t]
    flow = [Marker(r["id"], cat, registry), RecipeTitle(r.get("title") or "Без названия", tags, seed, width)]
    if tags:
        flow.append(Spacer(1, 6))
    if r.get("tags"):
        flow += [Hashtags(r["tags"], seed), Spacer(1, 6)]
    if r.get("description"):
        flow += [Paragraph(_clean(r["description"]), styles["desc"]), Spacer(1, 6)]

    # Ингредиенты
    ing = [SectionHeading("Ингредиенты", seed + "i", size=21), Spacer(1, 2)]
    for i, line in enumerate(r.get("ingredients") or []):
        if line.startswith("## "):
            ing.append(Paragraph(_clean(line[3:]), styles["group"]))
        else:
            ing.append(Bulleted(Paragraph(_clean(line), styles["ingredient"]), f"{seed}-ing{i}"))

    img = storage.image_path(r.get("image"))
    has_photo = bool(img and os.path.exists(img))
    n_ing = len(r.get("ingredients") or [])
    if n_ing <= 16:
        left_w = width * 0.52
        right_w = width - left_w
        if has_photo:
            right = Photo(img, right_w, 64 * mm, seed)
        else:
            right = Doodle(DOODLES_BY_CATEGORY.get(cat, "bowl"), right_w,
                           max(40 * mm, min(56 * mm, 40 + n_ing * 16)), seed)
        t = Table([[ing, right]], colWidths=[left_w, right_w])
        t.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        flow.append(t)
    else:
        if has_photo:
            flow.append(Photo(img, width, 70 * mm, seed))
        flow += ing

    # Приготовление
    steps = r.get("steps") or []
    if steps:
        flow += [Spacer(1, 8), CondPageBreak(40 * mm),
                 SectionHeading("Приготовление", seed + "s", size=21, mark=PINK), Spacer(1, 4)]
        for i, s in enumerate(steps, 1):
            flow += [Bulleted(Paragraph(_clean(s), styles["step"]), f"{seed}-st{i}", number=i, indent=22),
                     Spacer(1, 5)]

    if r.get("notes"):
        flow += [Spacer(1, 6), KeepTogether([NoteBox(r["notes"], seed + "n", styles["note"])])]
    if r.get("source"):
        flow += [Spacer(1, 4), Paragraph("Источник: " + _clean(r["source"]), styles["source"])]
    flow += [Spacer(1, 10), NotesLines(seed + "notes")]
    return flow


def build_book(recipes, book=None):
    """Собрать всю книгу: обложка, содержание, рецепты.

    Возвращает (байты PDF, раскладка), где раскладка — номера страниц:
    {"total": N, "cover": (1, 1), "toc": (a, b), "recipes": {id: (start, end)}}.
    Два прохода — чтобы в содержании были верные номера страниц.
    """
    _register_fonts()
    book = book or storage.get_book()
    width = PAGE_W - 2 * MARGIN_X
    styles = _styles()
    pages, data, total = {}, b"", 0
    for _ in range(2):
        registry = {}
        buf = io.BytesIO()
        doc = CookbookDoc(buf, book)
        story = [NextPageTemplate("page"), PageBreak()]
        story += _toc_flowables(recipes, pages, width, registry)
        for r in recipes:
            story.append(PageBreak())
            story += _recipe_flowables(r, styles, width, registry)
        story += _tag_index_flowables(recipes, pages, width, registry)
        doc.build(story)
        pages = registry
        data = buf.getvalue()
        total = doc.page
    layout = {"total": total, "cover": (1, 1), "recipes": {}, "index": None}
    end = total + 1
    if "__index__" in registry:
        layout["index"] = (registry["__index__"], total)
        end = registry["__index__"]
    starts = [registry["__toc__"]] + [registry[r["id"]] for r in recipes] + [end]
    layout["toc"] = (starts[0], starts[1] - 1 if recipes else total)
    for i, r in enumerate(recipes):
        layout["recipes"][r["id"]] = (starts[i + 1], starts[i + 2] - 1)
    return data, layout
