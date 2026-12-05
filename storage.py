"""Хранение рецептов в JSON-файле и фото в папке data/images."""
import json
import os
import re
import threading
import uuid

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("RECIPEBOOK_DATA", os.path.join(BASE_DIR, "data"))
IMAGES_DIR = os.path.join(DATA_DIR, "images")
DB_FILE = os.path.join(DATA_DIR, "recipes.json")

_lock = threading.Lock()

DEFAULT_BOOK = {
    "title": "Моя кулинарная книга",
    "subtitle": "Любимые рецепты",
    "author": "",
}

CATEGORIES = [
    "Завтраки",
    "Закуски",
    "Салаты",
    "Супы",
    "Основные блюда",
    "Гарниры",
    "Выпечка",
    "Десерты",
    "Напитки",
    "Соусы и заготовки",
    "Другое",
]


def normalize_tags(value):
    """«#Быстро, постное; Праздник» → ['быстро', 'постное', 'праздник']."""
    if not value:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,;#\n]+", value)
    else:
        parts = value
    out = []
    for t in parts:
        t = " ".join(str(t).strip().strip("#").split()).lower()
        if t and t not in out:
            out.append(t[:40])
    return out


def all_tags():
    """Все теги книги с количеством рецептов, по алфавиту."""
    counts = {}
    for r in _load()["recipes"]:
        for t in r.get("tags") or []:
            counts[t] = counts.get(t, 0) + 1
    return sorted(counts.items())


def _ensure():
    os.makedirs(IMAGES_DIR, exist_ok=True)


def _load():
    _ensure()
    if not os.path.exists(DB_FILE):
        return {"book": dict(DEFAULT_BOOK), "recipes": []}
    with open(DB_FILE, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("book", dict(DEFAULT_BOOK))
    data.setdefault("recipes", [])
    return data


def _save(data):
    _ensure()
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DB_FILE)


def get_book():
    return _load()["book"]


def save_book(book):
    with _lock:
        data = _load()
        data["book"].update(book)
        _save(data)


def sort_key(r):
    cat = r.get("category") or "Другое"
    idx = CATEGORIES.index(cat) if cat in CATEGORIES else len(CATEGORIES)
    return (idx, cat, (r.get("title") or "").lower())


def list_recipes():
    return sorted(_load()["recipes"], key=sort_key)


def get_recipe(rid):
    for r in _load()["recipes"]:
        if r["id"] == rid:
            return r
    return None


def upsert_recipe(recipe):
    recipe["tags"] = normalize_tags(recipe.get("tags"))
    with _lock:
        data = _load()
        if not recipe.get("id"):
            recipe["id"] = uuid.uuid4().hex[:12]
            data["recipes"].append(recipe)
        else:
            for i, r in enumerate(data["recipes"]):
                if r["id"] == recipe["id"]:
                    data["recipes"][i] = recipe
                    break
            else:
                data["recipes"].append(recipe)
        _save(data)
        return recipe


def delete_recipe(rid):
    with _lock:
        data = _load()
        keep = []
        for r in data["recipes"]:
            if r["id"] == rid:
                remove_image(r.get("image"))
            else:
                keep.append(r)
        data["recipes"] = keep
        _save(data)


def image_path(name):
    return os.path.join(IMAGES_DIR, name) if name else None


def remove_image(name):
    p = image_path(name)
    if p and os.path.exists(p):
        os.remove(p)
