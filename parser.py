"""Разбор рецепта, вставленного обычным текстом, в структурированный вид.

Понимает типичную запись рецепта:

    Борщ
    Порций: 6
    Время: 2 часа

    Ингредиенты:
    - свёкла — 2 шт.
    - капуста — 300 г

    Приготовление:
    1. Сварить бульон.
    2. ...

    Совет: подавать со сметаной.

Если заголовков разделов нет, строки-списки («-», «•», «*») считаются
ингредиентами, а нумерованные строки и длинные предложения — шагами.
"""
import re

SECTION_PATTERNS = {
    "ingredients": r"ингредиенты|продукты|состав|понадобится|нам понадобится|для теста|для начинки|для соуса|для крема",
    "steps": r"приготовление|способ приготовления|как готовить|шаги|рецепт|инструкция|порядок приготовления",
    "notes": r"примечани[ея]|совет|советы|заметк[аи]|подача|хранение|лайфхак",
}
META_PATTERNS = {
    "servings": r"(?:порци[йия]|порции|кол-во порций|выход|на)\s*[:\-—]?\s*(.+)",
    "time": r"(?:время(?: приготовления)?|готовить)\s*[:\-—]\s*(.+)",
    "category": r"(?:категория|раздел)\s*[:\-—]\s*(.+)",
    "source": r"(?:источник|автор)\s*[:\-—]\s*(.+)",
    "tags": r"(?:теги|тэги|метки|хэштеги|хештеги|tags)\s*[:\-—]\s*(.+)",
}
BULLET_RE = re.compile(r"^\s*(?:[-–—•*·▪]|•)\s*")
NUMBER_RE = re.compile(r"^\s*(?:шаг\s*)?\d+\s*[.)\-:]\s*", re.I)
QTY_RE = re.compile(
    r"\d|\b(г|гр|кг|мл|л|шт|ст\.?|ч\.?\s?л|ст\.?\s?л|стакан\w*|щепотк\w*|по вкусу|зубчик\w*|пучок|упаковк\w*)\b",
    re.I,
)


def _section_header(line):
    """Если строка — заголовок раздела, вернуть (раздел, хвост после двоеточия)."""
    clean = line.strip().strip("#*").strip()
    for name, pat in SECTION_PATTERNS.items():
        m = re.match(rf"^({pat})\b[^:]*?(?::\s*(.*))?$", clean, re.I)
        if m and (len(clean) < 40 or m.group(2) is not None):
            # «Для теста:» — подзаголовок внутри ингредиентов
            if name == "ingredients" and clean.lower().startswith("для "):
                return "ingredients_group", clean.rstrip(":")
            return name, (m.group(2) or "").strip()
    return None, None


def _meta(line):
    clean = line.strip()
    for name, pat in META_PATTERNS.items():
        m = re.match(rf"^{pat}$", clean, re.I)
        if m and (len(clean) < 60 or name == "tags"):
            if name == "servings" and not re.search(r"\d", m.group(1)):
                continue
            return name, m.group(1).strip().rstrip(".")
    return None, None


def _split_tags(value):
    parts = re.split(r"[,;#]+", value or "")
    out = []
    for t in parts:
        t = " ".join(t.strip().split()).lower()
        if t and t not in out:
            out.append(t)
    return out


HASHTAG_LINE_RE = re.compile(r"^\s*(#[\w-]+\s*)+$")


ING_COLON_RE = re.compile(r"^([^:—–]{1,45}?)\s*:\s*(.+)$")
QTY_START_RE = re.compile(r"^(\d|[½¼¾⅓⅔~≈]|около|щепот|по вкусу|пакет|пучок|стакан|горст|немного|\d)", re.I)


def normalize_ingredient(line):
    """Единый вид строки ингредиента: «Тёплое молоко: 250 г» → «тёплое молоко — 250 г»."""
    line = " ".join(line.split()).rstrip(";,")
    # точка в конце строки лишняя, если это не сокращение («шт.», «ч. л.»)
    if line.endswith(".") and not re.search(r"(шт|ст|ч\. ?л|ст\. ?л|уп|пак|см|мин|ок)\.$", line):
        line = line[:-1]
    m = ING_COLON_RE.match(line)
    if m and QTY_START_RE.match(m.group(2)):
        line = f"{m.group(1)} — {m.group(2)}"
    # строчная первая буква, если это обычное слово (не аббревиатура и не латиница)
    if len(line) > 1 and ("А" <= line[0] <= "Я" or line[0] == "Ё"):
        if line[1:2].islower():
            line = line[0].lower() + line[1:]
    return line


def split_top_level(text):
    """Разделить по запятым и «;», не трогая запятые в скобках и в числах («1,5 л»)."""
    items, depth, cur = [], 0, ""
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        is_decimal = ch == "," and i and text[i - 1].isdigit() and text[i + 1:i + 2].isdigit()
        if ch in ",;" and depth == 0 and not is_decimal:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    return [x.strip() for x in items if x.strip(" .")]


def expand_ingredient(line):
    """Разложить «сборную» строку на отдельные ингредиенты.

    «Кабачок: 200 г, брокколи: 150 г» → два ингредиента;
    «Начинка: масло 30 г, сахар 45 г» → подзаголовок «## Начинка» и ингредиенты.
    """
    line = " ".join(line.split())
    parts = split_top_level(line)
    if line.count(":") >= 2 and len(parts) >= 2 and sum(":" in p for p in parts) >= 2:
        return [normalize_ingredient(p) for p in parts]
    m = ING_COLON_RE.match(line)
    if m and not QTY_START_RE.match(m.group(2)):
        right = split_top_level(m.group(2))
        if len(right) >= 2 and sum(bool(re.search(r"\d", p)) for p in right) >= 2:
            label = m.group(1).strip()
            return ["## " + label[0].upper() + label[1:]] + [normalize_ingredient(p) for p in right]
    return [normalize_ingredient(line)]


def parse_recipe_text(text):
    lines = [l.rstrip() for l in (text or "").replace("\r", "").split("\n")]
    recipe = {
        "title": "",
        "category": "",
        "servings": "",
        "time": "",
        "description": "",
        "ingredients": [],
        "steps": [],
        "notes": "",
        "source": "",
        "tags": "",
    }
    section = None
    description = []
    notes = []
    loose = []  # строки без явного раздела
    had_header = False

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not recipe["title"]:
            recipe["title"] = line.strip("#* ").rstrip(":")
            continue

        if HASHTAG_LINE_RE.match(line):
            recipe["tags"] = ", ".join(filter(None, [recipe["tags"], line.replace("#", ",")]))
            continue

        name, value = _meta(line)
        if name and not recipe[name]:
            recipe[name] = value
            continue

        sec, rest = _section_header(line)
        if sec == "ingredients_group":
            recipe["ingredients"].append("## " + rest)
            section = "ingredients"
            continue
        if sec:
            had_header = True
            section = sec
            line = rest
            if not line:
                continue

        if section == "ingredients":
            recipe["ingredients"].extend(expand_ingredient(BULLET_RE.sub("", line)))
        elif section == "steps":
            step = NUMBER_RE.sub("", BULLET_RE.sub("", line))
            if step:
                recipe["steps"].append(step)
        elif section == "notes":
            notes.append(line)
        else:
            loose.append(line)

    # Строки до первого раздела: разложить эвристически
    for line in loose:
        if NUMBER_RE.match(line):
            recipe["steps"].append(NUMBER_RE.sub("", line))
        elif BULLET_RE.match(line) or (len(line) < 50 and QTY_RE.search(line) and not recipe["steps"]):
            recipe["ingredients"].append(BULLET_RE.sub("", line))
        elif not had_header and (recipe["ingredients"] or recipe["steps"]):
            # рецепт без заголовков: обычный текст после списка — это шаги
            recipe["steps"].append(line)
        else:
            description.append(line)

    recipe["description"] = " ".join(description)
    recipe["tags"] = _split_tags(recipe["tags"])
    recipe["notes"] = "\n".join(notes)
    if recipe["notes"]:
        recipe["notes"] = recipe["notes"][0].upper() + recipe["notes"][1:]
    return recipe


CATEGORY_KEYWORDS = {
    "Завтраки": ["сырник", "омлет", "яичниц", "каша", "овсян", "гранол", "блин", "оладь", "панкейк", "тост", "скрэмбл"],
    "Супы": ["суп", "борщ", "щи", "солянк", "уха", "бульон", "рассольник", "окрошк", "гаспачо", "харчо", "крем-суп"],
    "Салаты": ["салат", "винегрет", "оливье", "цезарь", "мимоза", "шуба"],
    "Закуски": ["закуск", "брускетт", "паштет", "хумус", "тартар", "рулетики", "канапе", "икра из"],
    "Выпечка": ["выпечк", "cookie", "пирог", "пирож", "хлеб", "булоч", "кекс", "маффин", "печень", "ватрушк", "круассан", "пицц", "шарлотк", "тесто"],
    "Десерты": ["торт", "десерт", "мусс", "чизкейк", "тирамису", "пудинг", "мороженое", "панакот", "желе", "крем"],
    "Напитки": ["глинтвейн", "компот", "морс", "лимонад", "смузи", "коктейль", "чай", "кофе", "какао", "напиток", "сбитень"],
    "Гарниры": ["гарнир", "пюре", "рис ", "гречк", "булгур", "киноа", "запечённый картоф", "запеченный картоф"],
    "Соусы и заготовки": ["соус", "заправк", "варенье", "джем", "маринад", "песто", "кетчуп", "засолк", "соленья", "лечо"],
    "Основные блюда": ["котлет", "плов", "курица", "куриц", "говядин", "свинин", "рыба", "стейк", "паста", "лазань",
                       "голубц", "пельмен", "вареник", "жаркое", "рагу", "гуляш", "фрикадел", "запеканк", "ризотто", "тефтел"],
}


def guess_category(title, categories):
    t = (title or "").lower() + " "
    for cat, words in CATEGORY_KEYWORDS.items():
        if cat in categories and any(w in t for w in words):
            return cat
    return "Другое"


SEPARATOR_RE = re.compile(r"^\s*(?:-{3,}|={3,}|\*{3,}|_{3,}|~{3,}|#{3,})\s*$")
INGREDIENTS_HEADER_RE = re.compile(rf"^\s*[#*]*\s*({SECTION_PATTERNS['ingredients']})\b", re.I)


def _looks_like_meta(line):
    return _meta(line)[0] is not None


def split_recipes(text):
    """Разделить текст с несколькими рецептами на отдельные рецепты.

    Надёжный способ — строка-разделитель «---» (или «===», «***») между
    рецептами. Если разделителей нет, рецепты ищутся по повторяющимся
    заголовкам «Ингредиенты»: новый рецепт начинается с абзаца перед ними.
    """
    text = (text or "").replace("\r", "")
    lines = text.split("\n")
    chunks, cur = [], []
    for line in lines:
        if SEPARATOR_RE.match(line):
            chunks.append(cur)
            cur = []
        else:
            cur.append(line)
    chunks.append(cur)
    chunks = [c for c in chunks if any(l.strip() for l in c)]
    if len(chunks) != 1:
        return ["\n".join(c).strip() for c in chunks]

    lines = chunks[0]
    headers = [i for i, l in enumerate(lines)
               if INGREDIENTS_HEADER_RE.match(l) and len(l.strip()) < 40
               and not l.strip().lower().startswith("для ")]
    if len(headers) < 2:
        return ["\n".join(lines).strip()]

    def block_start(i):
        # начало абзаца (блока строк без пустых), в котором стоит строка i
        while i > 0 and lines[i - 1].strip():
            i -= 1
        return i

    starts = []
    for h in headers[1:]:
        i = h
        # пропустить пустые строки над заголовком
        j = i - 1
        while j >= 0 and not lines[j].strip():
            j -= 1
        if j < 0:
            continue
        start = block_start(h) if lines[h - 1].strip() else block_start(j)
        # абзац только из «Порций:/Время:» или описание — подняться ещё на абзац,
        # чтобы захватить название
        block = [l for l in lines[start:h] if l.strip()]
        if block and (all(_looks_like_meta(l) for l in block) or
                      (len(block[0]) > 60 or block[0].rstrip().endswith("."))):
            k = start - 1
            while k >= 0 and not lines[k].strip():
                k -= 1
            if k >= 0:
                start = block_start(k)
        starts.append(start)
    bounds = [0] + starts + [len(lines)]
    parts = ["\n".join(lines[a:b]).strip() for a, b in zip(bounds, bounds[1:])]
    return [p for p in parts if p]
