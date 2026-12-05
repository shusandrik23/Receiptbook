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
        if m and len(clean) < 60:
            if name == "servings" and not re.search(r"\d", m.group(1)):
                continue
            return name, m.group(1).strip().rstrip(".")
    return None, None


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
    }
    section = None
    description = []
    notes = []
    loose = []  # строки без явного раздела

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not recipe["title"]:
            recipe["title"] = line.strip("#* ").rstrip(":")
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
            section = sec
            line = rest
            if not line:
                continue

        if section == "ingredients":
            recipe["ingredients"].append(BULLET_RE.sub("", line))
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
        elif recipe["ingredients"] or recipe["steps"]:
            recipe["steps"].append(line)
        else:
            description.append(line)

    recipe["description"] = " ".join(description)
    recipe["notes"] = "\n".join(notes)
    if recipe["notes"]:
        recipe["notes"] = recipe["notes"][0].upper() + recipe["notes"][1:]
    return recipe


CATEGORY_KEYWORDS = {
    "Завтраки": ["сырник", "омлет", "яичниц", "каша", "овсян", "гранол", "блин", "оладь", "панкейк", "тост", "скрэмбл"],
    "Супы": ["суп", "борщ", "щи", "солянк", "уха", "бульон", "рассольник", "окрошк", "гаспачо", "харчо", "крем-суп"],
    "Салаты": ["салат", "винегрет", "оливье", "цезарь", "мимоза", "шуба"],
    "Закуски": ["закуск", "брускетт", "паштет", "хумус", "тартар", "рулетики", "канапе", "икра из"],
    "Выпечка": ["пирог", "пирож", "хлеб", "булоч", "кекс", "маффин", "печень", "ватрушк", "круассан", "пицц", "шарлотк", "тесто"],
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
