"""Сборка кулинарной книги в PDF в стиле рисованного скетчбука.

Кремовая бумага в точку, рукописные заголовки, акварельные пятна,
дудлы тушью, кружки-чекбоксы у ингредиентов и фото, «вклеенные» скотчем.
"""
import io
import math
import os
import random
from xml.sax.saxutils import escape

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A5
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame,
                                KeepTogether, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)
from reportlab.lib.styles import ParagraphStyle

import storage

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

PAGE_W, PAGE_H = A5
MARGIN_X = 14 * mm
MARGIN_TOP = 16 * mm
MARGIN_BOTTOM = 16 * mm

# Палитра скетчбука
PAPER = HexColor("#F7F0E1")
GRID = HexColor("#DED2BA")
INK = HexColor("#3A3330")
INK_SOFT = HexColor("#6B605A")
RED = HexColor("#C8402A")
ORANGE = HexColor("#E8873A")
PEACH = HexColor("#F4C08B")
GREEN = HexColor("#8A9A5B")
WHITE = HexColor("#FFFDF8")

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
    text = text.replace("⅓", "1/3").replace("⅔", "2/3")
    return escape(text).replace("\n", "<br/>")


def _rng(seed):
    return random.Random(hash(seed) & 0xFFFFFFFF if isinstance(seed, str) else seed)


# ---------------------------------------------------------------------------
# Рисованные примитивы
# ---------------------------------------------------------------------------

def wobble_line(c, x1, y1, x2, y2, rnd, amp=0.7, width=1.0, color=INK):
    length = math.hypot(x2 - x1, y2 - y1)
    n = max(2, int(length / 7))
    nx, ny = -(y2 - y1) / (length or 1), (x2 - x1) / (length or 1)
    p = c.beginPath()
    p.moveTo(x1, y1)
    for i in range(1, n + 1):
        t = i / n
        j = rnd.uniform(-amp, amp) if i < n else 0
        p.lineTo(x1 + (x2 - x1) * t + nx * j, y1 + (y2 - y1) * t + ny * j)
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.setLineCap(1)
    c.setLineJoin(1)
    c.drawPath(p, stroke=1, fill=0)


def sketch_circle(c, cx, cy, r, rnd, width=0.9, color=INK, fill=None, overshoot=0.35):
    """Не до конца замкнутый «от руки» кружок."""
    start = rnd.uniform(0, 2 * math.pi)
    steps = 28
    total = 2 * math.pi * (1 + overshoot * rnd.uniform(0.3, 1))
    p = c.beginPath()
    for i in range(steps + 1):
        a = start + total * i / steps
        rr = r * (1 + rnd.uniform(-0.06, 0.06))
        x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
        p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
    if fill is not None:
        c.setFillColor(fill)
        c.circle(cx + rnd.uniform(-0.6, 0.6), cy + rnd.uniform(-0.6, 0.6), r * 0.95, stroke=0, fill=1)
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.setLineCap(1)
    c.drawPath(p, stroke=1, fill=0)


def watercolor_blob(c, cx, cy, rx, ry, rnd, color=PEACH, alpha=0.45, layers=3):
    """Полупрозрачное неровное акварельное пятно."""
    c.saveState()
    for k in range(layers):
        c.setFillColor(color)
        c.setFillAlpha(alpha / (k + 1.2))
        p = c.beginPath()
        n = 22
        phase = rnd.uniform(0, 6)
        for i in range(n + 1):
            a = 2 * math.pi * i / n
            wob = 1 + 0.12 * math.sin(3 * a + phase) + rnd.uniform(-0.07, 0.07)
            x = cx + rx * wob * math.cos(a) * (1 - 0.08 * k)
            y = cy + ry * wob * math.sin(a) * (1 - 0.08 * k)
            p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
    c.restoreState()


def sparkle(c, x, y, s, rnd, color=ORANGE):
    for a in (0, math.pi / 2):
        wobble_line(c, x - s * math.cos(a), y - s * math.sin(a),
                    x + s * math.cos(a), y + s * math.sin(a), rnd, amp=0.2, width=0.8, color=color)


# --- Дудлы ------------------------------------------------------------------

def doodle_citrus(c, x, y, r, rnd):
    sketch_circle(c, x, y, r, rnd, width=1.1, fill=Color(0.93, 0.6, 0.27, alpha=0.75))
    sketch_circle(c, x, y, r * 0.82, rnd, width=0.6, fill=Color(0.98, 0.78, 0.5, alpha=0.9))
    for i in range(8):
        a = i * math.pi / 4 + rnd.uniform(-0.05, 0.05)
        wobble_line(c, x, y, x + r * 0.78 * math.cos(a), y + r * 0.78 * math.sin(a), rnd,
                    amp=0.2, width=0.5, color=ORANGE)


def doodle_berries(c, x, y, r, rnd):
    for dx, dy in ((0, 0), (r * 1.7, r * 0.4), (r * 0.8, r * 1.5)):
        sketch_circle(c, x + dx, y + dy, r, rnd, width=0.8, fill=Color(0.78, 0.25, 0.17, alpha=0.85))
        c.setFillColor(WHITE)
        c.circle(x + dx - r * 0.35, y + dy + r * 0.35, r * 0.18, stroke=0, fill=1)
    wobble_line(c, x + r * 0.8, y + r * 2.4, x + r * 1.2, y + r * 3.6, rnd, width=0.8, color=GREEN)


def doodle_leaf(c, x, y, s, rnd, angle=0.0):
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)
    p = c.beginPath()
    p.moveTo(0, 0)
    p.curveTo(s * 0.3, s * 0.35, s * 0.75, s * 0.35, s, 0)
    p.curveTo(s * 0.75, -s * 0.35, s * 0.3, -s * 0.35, 0, 0)
    c.setFillColor(Color(0.54, 0.6, 0.36, alpha=0.55))
    c.setStrokeColor(INK)
    c.setLineWidth(0.8)
    c.drawPath(p, stroke=1, fill=1)
    wobble_line(c, -s * 0.15, 0, s * 0.9, 0, rnd, amp=0.15, width=0.5)
    c.restoreState()


def doodle_sprig(c, x, y, s, rnd):
    wobble_line(c, x, y, x + s * 0.2, y + s, rnd, amp=0.6, width=0.9, color=INK)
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
        p.curveTo(sx - h * 0.15, y + h * 0.3, sx + h * 0.15, y + h * 0.6, sx, y + h)
        c.setStrokeColor(INK_SOFT)
        c.setLineWidth(0.7)
        c.drawPath(p, stroke=1, fill=0)


def doodle_bowl(c, x, y, w, rnd):
    h = w * 0.45
    watercolor_blob(c, x, y + h * 0.75, w * 0.48, h * 0.18, rnd, color=ORANGE, alpha=0.55, layers=2)
    p = c.beginPath()
    p.moveTo(x - w / 2, y + h * 0.75)
    p.curveTo(x - w / 2, y - h * 0.15, x + w / 2, y - h * 0.15, x + w / 2, y + h * 0.75)
    c.setFillColor(Color(0.96, 0.75, 0.55, alpha=0.5))
    c.setStrokeColor(INK)
    c.setLineWidth(1.1)
    c.drawPath(p, stroke=1, fill=1)
    c.ellipse(x - w / 2, y + h * 0.62, x + w / 2, y + h * 0.88, stroke=1, fill=0)
    wobble_line(c, x - w * 0.18, y - h * 0.02, x + w * 0.18, y - h * 0.02, rnd, width=1.0)
    # ложка
    wobble_line(c, x + w * 0.12, y + h * 0.8, x + w * 0.42, y + h * 1.5, rnd, width=1.2)
    _steam(c, x - w * 0.08, y + h * 1.0, h * 0.9, rnd)


def doodle_cup(c, x, y, w, rnd):
    h = w * 1.1
    watercolor_blob(c, x, y + h * 0.45, w * 0.42, h * 0.38, rnd, color=PEACH, alpha=0.6)
    p = c.beginPath()
    p.moveTo(x - w / 2, y + h)
    p.lineTo(x - w * 0.38, y)
    p.lineTo(x + w * 0.38, y)
    p.lineTo(x + w / 2, y + h)
    c.setStrokeColor(INK)
    c.setLineWidth(1.1)
    c.drawPath(p, stroke=1, fill=0)
    c.ellipse(x - w / 2, y + h * 0.94, x + w / 2, y + h * 1.06, stroke=1, fill=0)
    # ручка
    p = c.beginPath()
    p.moveTo(x + w * 0.46, y + h * 0.8)
    p.curveTo(x + w * 0.85, y + h * 0.8, x + w * 0.8, y + h * 0.3, x + w * 0.41, y + h * 0.3)
    c.drawPath(p, stroke=1, fill=0)
    doodle_citrus(c, x - w * 0.42, y + h * 1.02, w * 0.2, rnd)
    _steam(c, x, y + h * 1.12, h * 0.4, rnd)


def doodle_whisk(c, x, y, s, rnd):
    # ручка
    wobble_line(c, x, y, x + s * 0.12, y + s * 0.45, rnd, amp=0.3, width=2.4, color=ORANGE)
    c.setStrokeColor(INK)
    c.setLineWidth(0.8)
    top_x, top_y = x + s * 0.12, y + s * 0.45
    for k in range(-2, 3):
        p = c.beginPath()
        p.moveTo(top_x, top_y)
        p.curveTo(top_x + k * s * 0.14, top_y + s * 0.25, top_x + k * s * 0.1, top_y + s * 0.55,
                  top_x + s * 0.05, top_y + s * 0.6)
        c.drawPath(p, stroke=1, fill=0)


def doodle_rolling_pin(c, x, y, s, rnd):
    c.saveState()
    c.translate(x, y)
    c.rotate(18)
    c.setFillColor(Color(0.96, 0.75, 0.55, alpha=0.6))
    c.setStrokeColor(INK)
    c.setLineWidth(1)
    c.roundRect(-s * 0.32, -s * 0.07, s * 0.64, s * 0.14, s * 0.04, stroke=1, fill=1)
    for sign in (-1, 1):
        wobble_line(c, sign * s * 0.32, 0, sign * s * 0.5, 0, rnd, amp=0.2, width=2.2)
    c.restoreState()


DOODLES_BY_CATEGORY = {
    "Супы": "bowl", "Основные блюда": "bowl", "Гарниры": "bowl", "Соусы и заготовки": "bowl",
    "Напитки": "cup", "Завтраки": "cup",
    "Выпечка": "baking", "Десерты": "baking",
    "Салаты": "greens", "Закуски": "greens",
}


def draw_main_doodle(c, kind, x, y, size, rnd):
    """Крупная иллюстрация, центр снизу в (x, y), занимает примерно size×size."""
    if kind == "cup":
        doodle_cup(c, x, y, size * 0.55, rnd)
        doodle_berries(c, x + size * 0.38, y + size * 0.05, size * 0.05, rnd)
    elif kind == "baking":
        doodle_whisk(c, x - size * 0.22, y, size * 0.85, rnd)
        doodle_rolling_pin(c, x + size * 0.18, y + size * 0.12, size * 0.7, rnd)
        doodle_berries(c, x + size * 0.25, y + size * 0.45, size * 0.05, rnd)
    elif kind == "greens":
        doodle_sprig(c, x - size * 0.25, y, size * 0.8, rnd)
        doodle_citrus(c, x + size * 0.2, y + size * 0.25, size * 0.18, rnd)
        doodle_leaf(c, x + size * 0.05, y + size * 0.6, size * 0.25, rnd, angle=20)
    else:
        doodle_bowl(c, x, y + size * 0.05, size * 0.85, rnd)
        doodle_leaf(c, x - size * 0.42, y + size * 0.1, size * 0.22, rnd, angle=120)
    sparkle(c, x - size * 0.4, y + size * 0.8, size * 0.04, rnd)
    sparkle(c, x + size * 0.42, y + size * 0.7, size * 0.03, rnd, color=RED)


# ---------------------------------------------------------------------------
# Фон страниц
# ---------------------------------------------------------------------------

def paper_background(c, seed):
    c.saveState()
    c.setFillColor(PAPER)
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
    # тонкая сетка точек, как в блокноте
    c.setFillColor(GRID)
    step = 5 * mm
    y = step
    while y < PAGE_H:
        x = step
        while x < PAGE_W:
            c.circle(x, y, 0.35, stroke=0, fill=1)
            x += step
        y += step
    # лёгкие «пятна» на бумаге
    rnd = _rng(seed)
    for _ in range(3):
        watercolor_blob(c, rnd.uniform(0, PAGE_W), rnd.uniform(0, PAGE_H),
                        rnd.uniform(20, 50), rnd.uniform(15, 40), rnd,
                        color=HexColor("#EADFC6"), alpha=0.35, layers=1)
    c.restoreState()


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
        words, lines, cur = text.split(), [], ""
        for w in words:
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
        top = self.height
        y = top - self.font_size * 0.8
        widest = max(pdfmetrics.stringWidth(l, "Title", self.font_size) for l in self.lines)
        watercolor_blob(c, widest * 0.5, top - self.font_size * 0.45 * len(self.lines),
                        widest * 0.55, self.font_size * 0.38 * len(self.lines) + 4, rnd,
                        color=PEACH, alpha=0.5)
        c.setFillColor(RED)
        for line in self.lines:
            c.setFont("Title", self.font_size)
            c.drawString(0, y, line)
            y -= self.font_size * 0.95
        line_y = y + self.font_size * 0.55
        wobble_line(c, 0, line_y, min(widest + 8, self.width), line_y + 1, rnd, amp=0.8, width=1.4, color=ORANGE)
        # «ярлычки» с порциями и временем
        x = 0
        c.setFont("HandBold", 13)
        for tag in self.tags:
            tw = pdfmetrics.stringWidth(tag, "HandBold", 13) + 12
            c.saveState()
            c.translate(x, line_y - 20)
            c.rotate(rnd.uniform(-2, 2))
            c.setFillColor(Color(0.91, 0.53, 0.23, alpha=0.18))
            c.setStrokeColor(ORANGE)
            c.setLineWidth(0.8)
            c.roundRect(0, 0, tw, 15, 4, stroke=1, fill=1)
            c.setFillColor(INK)
            c.drawString(6, 4, tag)
            c.restoreState()
            x += tw + 8


class Bulleted(Flowable):
    """Абзац с рисованным маркером слева: кружок-чекбокс или номер шага."""

    def __init__(self, paragraph, seed, number=None, indent=16):
        super().__init__()
        self.p, self.seed, self.number, self.indent = paragraph, seed, number, indent

    def wrap(self, aw, ah):
        w, h = self.p.wrap(aw - self.indent, ah)
        self.width, self.height = aw, h
        return aw, h

    def split(self, aw, ah):
        return []

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        first_line = self.height - self.p.style.leading * 0.5 - 1
        if self.number is None:
            sketch_circle(c, 5, first_line + 1, 3.6, rnd, width=0.8, color=INK)
        else:
            sketch_circle(c, 7, first_line + 1, 7, rnd, width=0.9, color=ORANGE,
                          fill=Color(0.96, 0.75, 0.55, alpha=0.55))
            c.setFillColor(INK)
            c.setFont("HandBold", 12)
            c.drawCentredString(7, first_line - 2.8, str(self.number))
        self.p.drawOn(c, self.indent, 0)


class SectionHeading(Flowable):
    def __init__(self, text, seed, color=RED, size=22):
        super().__init__()
        self.text, self.seed, self.color, self.size = text, seed, color, size
        self.height = size + 4

    def wrap(self, aw, ah):
        self.width = aw
        return aw, self.height

    def draw(self):
        c, rnd = self.canv, _rng(self.seed)
        tw = pdfmetrics.stringWidth(self.text, "Title", self.size)
        watercolor_blob(c, tw / 2, self.size * 0.4, tw * 0.6, self.size * 0.3, rnd,
                        color=PEACH, alpha=0.35, layers=2)
        c.setFillColor(self.color)
        c.setFont("Title", self.size)
        c.drawString(0, 4, self.text)
        sparkle(c, tw + 8, self.size * 0.55, 3, rnd)


class Photo(Flowable):
    """Фото, «вклеенное» в блокнот: белая рамка, наклон и скотч."""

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
        c.setFillColor(Color(0, 0, 0, alpha=0.08))
        c.rect(-w / 2 - b + 2, -h / 2 - b - 2, w + 2 * b, h + 2 * b, stroke=0, fill=1)
        c.setFillColor(WHITE)
        c.rect(-w / 2 - b, -h / 2 - b, w + 2 * b, h + 2 * b, stroke=0, fill=1)
        c.drawImage(self.img, -w / 2, -h / 2, w, h, mask="auto")
        for sx in (-1, 1):
            c.saveState()
            c.translate(sx * (w / 2 - 6), h / 2 + 2)
            c.rotate(-sx * 35 + rnd.uniform(-6, 6))
            c.setFillColor(Color(0.98, 0.9, 0.7, alpha=0.75))
            c.rect(-16, -6, 32, 12, stroke=0, fill=1)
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
    """Заметка-«стикер» с советом."""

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
        c.saveState()
        c.setFillColor(Color(0.96, 0.75, 0.55, alpha=0.28))
        c.rect(2, 2, w - 4, h - 4, stroke=0, fill=1)
        for (x1, y1, x2, y2) in ((2, 2, w - 2, 2), (w - 2, 2, w - 2, h - 2),
                                 (w - 2, h - 2, 2, h - 2), (2, h - 2, 2, 2)):
            wobble_line(c, x1, y1, x2, y2, rnd, amp=0.6, width=0.9, color=ORANGE)
        c.setFillColor(RED)
        c.setFont("HandBold", 15)
        c.drawString(12, h - 18, "Совет")
        sparkle(c, w - 14, h - 12, 3, rnd)
        c.restoreState()
        self.p.drawOn(c, 14, 8)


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


# ---------------------------------------------------------------------------
# Сборка книги
# ---------------------------------------------------------------------------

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
            PageTemplate("page", frames=[frame], onPage=self._page, onPageEnd=self._page_end),
        ])

    # --- обложка ---
    def _cover(self, c, doc):
        book = self.book
        paper_background(c, "cover")
        rnd = _rng("cover-doodles")
        cx = PAGE_W / 2
        watercolor_blob(c, cx, PAGE_H * 0.62, PAGE_W * 0.4, 60, rnd, color=PEACH, alpha=0.55)
        title = book.get("title") or "Кулинарная книга"
        size = 54
        words = title.split()
        lines, cur = [], ""
        for w in words:
            test = (cur + " " + w).strip()
            if pdfmetrics.stringWidth(test, "Title", size) > PAGE_W - 2 * MARGIN_X and cur:
                lines.append(cur)
                cur = w
            else:
                cur = test
        lines.append(cur)
        y = PAGE_H * 0.62 + (len(lines) - 1) * size * 0.5
        c.setFillColor(RED)
        c.setFont("Title", size)
        for line in lines:
            c.drawCentredString(cx, y - size * 0.3, line)
            y -= size * 0.95
        wobble_line(c, cx - 70, y + size * 0.35, cx + 70, y + size * 0.35 + 2, rnd, width=1.6, color=ORANGE)
        if book.get("subtitle"):
            c.setFillColor(INK)
            c.setFont("Hand", 20)
            c.drawCentredString(cx, y + 2, book["subtitle"])
        # венок дудлов
        doodle_cup(c, MARGIN_X + 40, PAGE_H * 0.12, 62, rnd)
        doodle_bowl(c, PAGE_W - MARGIN_X - 62, PAGE_H * 0.11, 110, rnd)
        doodle_whisk(c, PAGE_W - MARGIN_X - 46, PAGE_H * 0.76, 100, rnd)
        doodle_rolling_pin(c, PAGE_W - MARGIN_X - 100, PAGE_H * 0.88, 80, rnd)
        doodle_sprig(c, MARGIN_X + 12, PAGE_H * 0.76, 90, rnd)
        doodle_citrus(c, cx - 6, PAGE_H * 0.2, 22, rnd)
        doodle_citrus(c, cx + 30, PAGE_H * 0.14, 14, rnd)
        doodle_berries(c, cx + 36, PAGE_H * 0.27, 6, rnd)
        doodle_berries(c, MARGIN_X + 82, PAGE_H * 0.86, 5, rnd)
        doodle_citrus(c, MARGIN_X + 70, PAGE_H * 0.93, 12, rnd)
        doodle_leaf(c, cx - 50, PAGE_H * 0.3, 26, rnd, angle=140)
        for _ in range(7):
            sparkle(c, rnd.uniform(MARGIN_X, PAGE_W - MARGIN_X), rnd.uniform(PAGE_H * 0.3, PAGE_H * 0.9),
                    rnd.uniform(2, 4), rnd, color=rnd.choice([ORANGE, RED]))
        if book.get("author"):
            c.setFillColor(INK_SOFT)
            c.setFont("Hand", 16)
            c.drawCentredString(cx, MARGIN_BOTTOM - 2, book["author"])

    # --- обычные страницы ---
    def _page(self, c, doc):
        paper_background(c, f"p{c.getPageNumber()}")

    def _page_end(self, c, doc):
        n = c.getPageNumber()
        c.saveState()
        c.setFillColor(INK_SOFT)
        c.setFont("Hand", 13)
        c.drawCentredString(PAGE_W / 2, 8 * mm, f"~ {n} ~")
        cat = getattr(c, "_recipe_category", None)
        if cat:
            c.setFont("Hand", 12)
            c.setFillColor(ORANGE)
            c.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 9 * mm, cat.lower())
        c.restoreState()


def _toc_flowables(recipes, pages, width):
    out = [SectionHeading("Содержание", "toc", size=34), Spacer(1, 8)]
    style_cat = ParagraphStyle("tc", fontName="HandBold", fontSize=17, leading=20, textColor=ORANGE, spaceBefore=6)
    current = None
    for r in recipes:
        cat = r.get("category") or "Другое"
        if cat != current:
            out.append(Paragraph(_clean(cat), style_cat))
            current = cat
        out.append(TocLine(r.get("title") or "Без названия", pages.get(r["id"], 0), width))
    return out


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
        c.setFillColor(GRID)
        x = 10 + tw + 5
        while x < self.width - pdfmetrics.stringWidth(num, "Body", 10.5) - 5:
            c.circle(x, 4, 0.6, stroke=0, fill=1)
            x += 4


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


class NotesLines(Flowable):
    """Разлинованное поле «Заметки» на оставшемся месте страницы."""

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
        c.setFillColor(ORANGE)
        c.setFont("HandBold", 16)
        c.drawString(0, top - 14, "Мои заметки")
        sparkle(c, pdfmetrics.stringWidth("Мои заметки", "HandBold", 16) + 8, top - 8, 3, rnd, color=RED)
        y = top - 32
        while y > 6:
            wobble_line(c, 0, y, self.width, y + rnd.uniform(-0.5, 0.5), rnd, amp=0.35, width=0.5, color=GRID)
            y -= 8 * mm


def _recipe_flowables(r, styles, width, registry):
    seed = r["id"]
    cat = r.get("category") or "Другое"
    tags = [t for t in (_servings_label(r.get("servings")), r.get("time")) if t]
    flow = [Marker(r["id"], cat, registry), RecipeTitle(r.get("title") or "Без названия", tags, seed, width)]
    if tags:
        flow.append(Spacer(1, 6))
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
            right = Doodle(DOODLES_BY_CATEGORY.get(cat, "bowl"), right_w, max(40 * mm, min(56 * mm, 40 + n_ing * 16)), seed)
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
                 SectionHeading("Приготовление", seed + "s", size=21), Spacer(1, 4)]
        for i, s in enumerate(steps, 1):
            flow += [Bulleted(Paragraph(_clean(s), styles["step"]), f"{seed}-st{i}", number=i, indent=22),
                     Spacer(1, 5)]

    if r.get("notes"):
        flow += [Spacer(1, 6), KeepTogether([NoteBox(r["notes"], seed + "n", styles["note"])])]
    if r.get("source"):
        flow += [Spacer(1, 4), Paragraph("Источник: " + _clean(r["source"]), styles["source"])]
    flow += [Spacer(1, 10), NotesLines(seed + "notes")]
    return flow


def _build_story(book, recipes, pages, with_cover, registry):
    styles = _styles()
    width = PAGE_W - 2 * MARGIN_X
    story = []
    if with_cover:
        story += [NextPageTemplate("page"), PageBreak()]
        story += _toc_flowables(recipes, pages, width)
    else:
        story.append(NextPageTemplate("page"))
    for i, r in enumerate(recipes):
        if with_cover or i > 0:
            story.append(PageBreak())
        story += _recipe_flowables(r, styles, width, registry)
    return story


def build_pdf(recipes, book=None, with_cover=True):
    """Собрать PDF и вернуть его байты. Два прохода — чтобы в содержании были номера страниц."""
    _register_fonts()
    book = book or storage.get_book()
    pages = {}
    passes = 2 if with_cover else 1
    data = b""
    for _ in range(passes):
        registry = {}
        buf = io.BytesIO()
        doc = CookbookDoc(buf, book)
        if not with_cover:
            doc.pageTemplates = doc.pageTemplates[1:]
        story = _build_story(book, recipes, pages, with_cover, registry)
        doc.build(story)
        pages = registry
        data = buf.getvalue()
    return data
