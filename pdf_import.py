"""Импорт рецептов из PDF (сборники, каталоги, экспорт из Google Docs/Word).

Текст извлекается через pypdfium2 (движок PDF из Chrome — корректно
восстанавливает символы, которые другие библиотеки теряют), а если его нет —
через pypdf. Дальше по маркерам списков и заголовкам «Ингредиенты» текст
делится на рецепты.
"""
import io
import re
import unicodedata

import parser as text_parser

BULLET_RE = re.compile(r"^\s*(?:[●•▪■◆○◦▫□–—\-*·]\s+|\d{1,2}[.)]\s+|[a-zа-и][.)]\s+(?=[A-ZА-ЯЁ0-9]))")
SECTION_LINE_RE = re.compile(
    r"^\s*[●•▪■◆*\-]?\s*(ингредиенты|продукты|состав|приготовление|способ приготовления|"
    r"инструкция|шаги|теги|тэги|совет|советы|примечание|подача|хранение)\s*:?(.*)$", re.I)
INGREDIENTS_LINE_RE = re.compile(r"^\s*[●•▪■◆*\-]?\s*(ингредиенты|продукты|состав)\s*:?", re.I)
ENDING_SECTION_RE = re.compile(r"^\s*[●•▪■◆*\-]?\s*(теги|тэги|совет|советы|примечание|подача|хранение)\b", re.I)
STEPS_LINE_RE = re.compile(r"^\s*[●•▪■◆*\-]?\s*(приготовление|способ приготовления|инструкция|шаги)\s*:?", re.I)
HEADING_NUM_RE = re.compile(r"^\s*(\d{1,2}\.\s*)+\S")


class PdfImportError(ValueError):
    pass


def extract_text(data):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        pdfium = None
    if pdfium is not None:
        try:
            pdf = pdfium.PdfDocument(data)
            pages = [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
            return "\n".join(pages).replace("\r", "")
        except Exception as e:  # повреждённый или зашифрованный файл
            raise PdfImportError("Не удалось прочитать PDF.") from e
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join(p.extract_text(extraction_mode="layout") or "" for p in reader.pages)
    except Exception as e:
        raise PdfImportError("Не удалось прочитать PDF.") from e


# --- очистка текста -----------------------------------------------------------

HEBREW_BLOCK_RE = re.compile(r"[\s(\[]*[֐-׿][֐-׿\s\"'״׳,.\-]*[)\]\s(]*")


def _is_emoji_or_junk(ch):
    o = ord(ch)
    return (o > 0xFFFF                      # эмодзи и прочие символы вне BMP
            or 0x2600 <= o <= 0x27BF       # разные символы, дингбаты (☕ ✨ ✅)
            or 0x2B00 <= o <= 0x2BFF       # стрелки и звёзды-эмодзи
            or 0xFE00 <= o <= 0xFE0F       # селекторы вариантов эмодзи
            or 0xE000 <= o <= 0xF8FF       # частные символы шрифта
            or unicodedata.category(ch) in ("Cf", "Cs", "Co"))


def clean_line(line):
    """Убрать невидимые символы, эмодзи и буквы, которых нет в шрифтах книги."""
    line = line.replace("​", "").replace("﻿", "").replace("­", "").replace("\xa0", " ")
    line = HEBREW_BLOCK_RE.sub(" ", line)
    line = "".join(ch for ch in line if not _is_emoji_or_junk(ch))
    line = re.sub(r"\(\s*\)", "", line)
    # смешение направлений текста: «сыра (גבינה לבנה), 1 стакан» читается как «сыра (1 ,)…»
    line = re.sub(r"\(\s*([\d/.,]+)\s*,\s*\)", r", \1", line)
    return re.sub(r"[ \t]+", " ", line).strip()


def _is_bullet(line):
    return bool(BULLET_RE.match(line)) or bool(SECTION_LINE_RE.match(line))


def _split_inline_list(text):
    """«мука 200 г, соль (1 ч. л.), вода» → элементы; запятые в скобках не делят."""
    return text_parser.split_top_level(text)


def _split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])", text.strip())
    return [p.strip() for p in parts if p.strip()]


# --- разбиение на рецепты --------------------------------------------------

def _next_nonempty(lines, i):
    i += 1
    while i < len(lines) and not lines[i]:
        i += 1
    return i if i < len(lines) else None


def _prev_nonempty(lines, i):
    i -= 1
    while i >= 0 and not lines[i]:
        i -= 1
    return i if i >= 0 else None


def _after_recipe_end(lines, title_i):
    """Над названием — конец прошлого рецепта (строка «Теги:», заголовок) или начало текста,
    а не пункт списка, который просто перенёсся на новую строку."""
    if not lines[title_i][:1].isupper():
        return False
    p = _prev_nonempty(lines, title_i)
    if p is None or ENDING_SECTION_RE.match(lines[p]) or HEADING_NUM_RE.match(lines[p]):
        return True
    # над названием — заголовок раздела (строка без маркера с заглавной буквы)
    return not _is_bullet(lines[p]) and lines[p][:1].isupper() and len(lines[p]) < 70


def _is_title_line(lines, i):
    """Строка — название рецепта: сразу за ней (или за её продолжением) начинается рецепт."""
    j = _next_nonempty(lines, i)
    if j is None:
        return False
    if INGREDIENTS_LINE_RE.match(lines[j]):
        return True
    if STEPS_LINE_RE.match(lines[j]):
        return _after_recipe_end(lines, i)
    if not _is_bullet(lines[j]) and lines[j][:1].islower():
        k = _next_nonempty(lines, j)
        if k is not None and INGREDIENTS_LINE_RE.match(lines[k]):
            return True
        if k is not None and STEPS_LINE_RE.match(lines[k]):
            return _after_recipe_end(lines, i)
    return False


def _join_wrapped(lines):
    """Склеить перенесённые строки: строка без маркера продолжает предыдущий пункт."""
    out = []
    for i, line in enumerate(lines):
        prev = out[-1] if out else ""
        dash_wrap = bool(re.match(r"^[–—]\s", line or "")) and prev and _is_bullet(prev) \
            and not re.search(r"[.!?:;]$", prev)
        if line and prev and (dash_wrap or (not _is_bullet(line) and _is_bullet(prev))) \
                and not _is_title_line(lines, i):
            prev = out[-1]
            # перенос после «Теги:» — только строки с #
            if re.match(r"^\s*[●•*\-]?\s*(теги|тэги)\b", prev, re.I) and not line.startswith("#"):
                out.append(line)
                continue
            out[-1] = prev + ("" if prev.endswith("-") else " ") + line
            continue
        out.append(line)
    return out


LIST_MARK_RE = re.compile(r"^\s*[●•▪■◆○◦▫□–—*·\-]")


def split_pdf_recipes(text):
    """Вернуть список (контекст_раздела, текст_рецепта)."""
    lines = _join_wrapped([clean_line(l) for l in text.split("\n")])
    n = len(lines)
    # Рецепт начинается с «Ингредиенты», а если их нет — с «Приготовление»,
    # стоящего сразу под названием (строкой без маркера).
    headers = []
    for i, l in enumerate(lines):
        if INGREDIENTS_LINE_RE.match(l):
            headers.append(i)
        elif STEPS_LINE_RE.match(l):
            j = _prev_nonempty(lines, i)
            if j is not None and not _is_bullet(lines[j]) and _after_recipe_end(lines, j):
                headers.append(i)
    if not headers:
        return []

    # Начало названия: непустая строка над «Ингредиенты»; строка со строчной
    # буквы — продолжение названия, начатого строкой выше.
    title_starts = []
    for h in headers:
        j = h - 1
        while j >= 0 and not lines[j]:
            j -= 1
        start = max(j, 0)
        while start > 0 and lines[start][:1].islower() and lines[start - 1] \
                and not _is_bullet(lines[start - 1]):
            start -= 1
        title_starts.append(start)

    result = []
    top, sub = "", ""
    prev_end = 0
    for k, h in enumerate(headers):
        start = title_starts[k]
        end = title_starts[k + 1] if k + 1 < len(headers) else n
        # Между концом прошлого рецепта и названием — заголовки разделов.
        for line in lines[prev_end:start]:
            if not line or LIST_MARK_RE.match(line):
                continue
            if HEADING_NUM_RE.match(line):
                top, sub = re.sub(r"^\s*(\d{1,2}\.\s*)+", "", line).strip(), ""
            else:
                sub = line
        title = " ".join(l for l in lines[start:h] if l)
        # содержимое рецепта — до последнего пункта списка
        last = h
        for i in range(h, end):
            if lines[i] and _is_bullet(lines[i]) and not HEADING_NUM_RE.match(lines[i]):
                last = i
        prev_end = last + 1
        context = " / ".join(x for x in (top, sub) if x)
        result.append((context, sub or top, _to_recipe_text(title, lines[h:last + 1])))
    return result


def _to_recipe_text(title, body):
    """Привести тело рецепта к виду, который понимает parser.parse_recipe_text."""
    out = [title]
    section = None
    for line in body:
        if not line:
            continue
        m = SECTION_LINE_RE.match(line)
        if m:
            name, rest = m.group(1).lower(), m.group(2).strip()
            if name in ("ингредиенты", "продукты", "состав"):
                section = "ingredients"
                out.append("Ингредиенты:")
                out += ["- " + i for i in _split_inline_list(rest)] if rest else []
            elif name in ("приготовление", "способ приготовления", "инструкция", "шаги"):
                section = "steps"
                out.append("Приготовление:")
                out += [f"{i}. {s}" for i, s in enumerate(_split_sentences(rest), 1)] if rest else []
            elif name in ("теги", "тэги"):
                out.append("Теги: " + rest.replace("#", ",").replace("_", " "))
            else:
                section = "notes"
                out.append("Совет: " + rest)
            continue
        if not _is_bullet(line):
            # строка вне пунктов внутри рецепта — описание или подзаголовок
            if section == "ingredients":
                out.append("## " + line.rstrip(":"))
            else:
                out.append(line)
            continue
        item = BULLET_RE.sub("", line).strip()
        if section == "ingredients":
            if item.endswith(":") and len(item) < 40:
                out.append("## " + item.rstrip(":"))
            else:
                out.append("- " + item)
        elif section == "steps":
            out.append("- " + item)
        else:
            out.append(item)
    return "\n".join(out)


HEADING_TAGS = [
    (re.compile(r"не\s+опробован|не\s+пробовал|попробовать|ещё\s+не|еще\s+не", re.I), "ещё не пробовали"),
    (re.compile(r"без\s+яиц", re.I), "без яиц"),
    (re.compile(r"vegan|веган", re.I), "веганское"),
    (re.compile(r"вегетариан", re.I), "вегетарианское"),
    (re.compile(r"безглютен|без\s+глютена", re.I), "без глютена"),
]


def parse_pdf(data, categories):
    """Разобрать PDF в список рецептов (словари как у parser.parse_recipe_text)."""
    text = extract_text(data)
    chunks = split_pdf_recipes(text)
    if not chunks:
        # нет заголовков «Ингредиенты» в виде пунктов — пробуем обычный разбор текста
        chunks = [("", t) for t in text_parser.split_recipes(
            "\n".join(clean_line(l) for l in text.split("\n")))]
    recipes = []
    for item in chunks:
        heading, near, chunk = item if len(item) == 3 else (item[0], item[0], item[1])
        r = text_parser.parse_recipe_text(chunk)
        if not r.get("title"):
            continue
        cat = text_parser.guess_category(r["title"], categories)
        for ctx in (near, heading):
            if cat == "Другое" and ctx:
                cat = text_parser.guess_category(ctx, categories)
        r["category"] = cat
        tags = list(r.get("tags") or [])
        for rx, tag in HEADING_TAGS:
            if heading and rx.search(heading) and tag not in tags:
                tags.append(tag)
        r["tags"] = tags
        recipes.append(r)
    return recipes
