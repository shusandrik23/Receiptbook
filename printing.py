"""Подготовка книги к печати: выбор страниц и формат листа."""
import io
import math
import re

from pypdf import PdfReader, PdfWriter, Transformation, PageObject
from reportlab.lib.pagesizes import A4

FORMATS = {
    "a5": "A5 — как в книге",
    "a4": "A4 — каждая страница на весь лист",
    "a4-2up": "A4 — две страницы на листе (экономно)",
}


class PageRangeError(ValueError):
    pass


def parse_ranges(text, total):
    """«1-3, 5, 8-» → [1, 2, 3, 5, 8, …, total]. Номера — как напечатаны внизу страниц."""
    result = []
    for part in re.split(r"[,;\s]+", (text or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*[-–—]\s*(\d*)|(\d+)", part)
        if not m:
            raise PageRangeError(f"Не понимаю «{part}». Пишите так: 1-3, 5, 8")
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a = int(m.group(1) or 1)
            b = int(m.group(2) or total)
        if a > b:
            a, b = b, a
        if a < 1 or b > total:
            raise PageRangeError(f"В книге страницы с 1 по {total}, а указано «{part}».")
        result.extend(range(a, b + 1))
    if not result:
        raise PageRangeError("Укажите номера страниц, например: 1-3, 5")
    seen, ordered = set(), []
    for p in result:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def make_print_pdf(data, pages, fmt="a5"):
    """Взять из PDF книги нужные страницы (номера с 1) и разложить на листы."""
    reader = PdfReader(io.BytesIO(data))
    src = [reader.pages[p - 1] for p in pages]
    writer = PdfWriter()
    if fmt == "a4":
        for page in src:
            w, h = float(page.mediabox.width), float(page.mediabox.height)
            scale = min(A4[0] / w, A4[1] / h)
            sheet = PageObject.create_blank_page(width=A4[0], height=A4[1])
            dx = (A4[0] - w * scale) / 2
            dy = (A4[1] - h * scale) / 2
            sheet.merge_transformed_page(page, Transformation().scale(scale).translate(dx, dy))
            writer.add_page(sheet)
    elif fmt == "a4-2up":
        sw, sh = A4[1], A4[0]  # альбомный лист
        for i in range(0, len(src), 2):
            sheet = PageObject.create_blank_page(width=sw, height=sh)
            for k, page in enumerate(src[i:i + 2]):
                w, h = float(page.mediabox.width), float(page.mediabox.height)
                scale = min((sw / 2) / w, sh / h)
                dx = k * sw / 2 + (sw / 2 - w * scale) / 2
                dy = (sh - h * scale) / 2
                sheet.merge_transformed_page(page, Transformation().scale(scale).translate(dx, dy))
            writer.add_page(sheet)
    else:
        for page in src:
            writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def pages_for(layout, include_cover, include_toc, recipe_ids, include_index=False):
    pages = []
    if include_cover:
        pages.append(1)
    if include_toc:
        a, b = layout["toc"]
        pages.extend(range(a, b + 1))
    for rid in recipe_ids:
        if rid in layout["recipes"]:
            a, b = layout["recipes"][rid]
            pages.extend(range(a, b + 1))
    if include_index and layout.get("index"):
        a, b = layout["index"]
        pages.extend(range(a, b + 1))
    return pages
