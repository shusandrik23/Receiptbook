"""Веб-приложение «Кулинарная книга».

Запуск:  python app.py  → откройте http://127.0.0.1:5000
"""
import io
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_file, send_from_directory, url_for)
from PIL import Image, ImageOps

import cookbook_pdf
import parser as text_parser
import pdf_import
import printing
import recognize
import storage

app = Flask(__name__)
app.secret_key = os.environ.get("RECIPEBOOK_SECRET", "recipebook-local")
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024

ALLOWED_IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif", ".bmp"}


def _lines(text):
    return [l.strip() for l in (text or "").replace("\r", "").split("\n") if l.strip()]


def _save_image(file_storage):
    """Сохранить фото: повернуть по EXIF, уменьшить, перекодировать в JPEG."""
    if not file_storage or not file_storage.filename:
        return None, None
    ext = os.path.splitext(file_storage.filename)[1].lower()
    if ext not in ALLOWED_IMAGES:
        raise ValueError("Поддерживаются фото JPG, PNG, WEBP.")
    raw = file_storage.read()
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    except Exception as e:
        raise ValueError("Не удалось открыть изображение.") from e
    img = img.convert("RGB")
    img.thumbnail((1600, 1600))
    os.makedirs(storage.IMAGES_DIR, exist_ok=True)
    name = uuid.uuid4().hex[:12] + ".jpg"
    img.save(storage.image_path(name), "JPEG", quality=85)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return name, buf.getvalue()


def _recipe_from_form(form, existing=None):
    r = dict(existing or {})
    for key in ("title", "category", "servings", "time", "description", "notes", "source"):
        r[key] = (form.get(key) or "").strip()
    r["ingredients"] = _lines(form.get("ingredients"))
    r["steps"] = [text_parser.NUMBER_RE.sub("", s) for s in _lines(form.get("steps"))]
    r["tags"] = storage.normalize_tags(form.get("tags"))
    return r


@app.context_processor
def _globals():
    return {"book": storage.get_book(), "categories": storage.CATEGORIES,
            "ai_available": recognize.available(), "all_tags": storage.all_tags()}


def _known_tags():
    return [t for t, _ in storage.all_tags()]


app.jinja_env.filters["servings"] = cookbook_pdf._servings_label


@app.route("/")
def index():
    all_recipes = storage.list_recipes()
    active = request.args.getlist("tag")
    recipes = [r for r in all_recipes if all(t in (r.get("tags") or []) for t in active)]
    groups = {}
    for r in recipes:
        groups.setdefault(r.get("category") or "Другое", []).append(r)
    return render_template("index.html", groups=groups, total=len(all_recipes),
                           shown=len(recipes), active_tags=active)


@app.route("/recipe/new", methods=["GET", "POST"])
@app.route("/recipe/<rid>/edit", methods=["GET", "POST"])
def edit(rid=None):
    existing = storage.get_recipe(rid) if rid else None
    if rid and not existing:
        abort(404)
    if request.method == "POST":
        recipe = _recipe_from_form(request.form, existing)
        if not recipe["title"]:
            flash("Укажите название рецепта.")
            return render_template("edit.html", recipe=recipe, rid=rid)
        try:
            new_image, _ = _save_image(request.files.get("photo"))
        except ValueError as e:
            flash(str(e))
            return render_template("edit.html", recipe=recipe, rid=rid)
        pending = request.form.get("pending_image")
        if new_image or request.form.get("remove_photo") or pending:
            if existing and existing.get("image") and existing.get("image") != pending:
                storage.remove_image(existing["image"])
            recipe["image"] = new_image or (pending if not request.form.get("remove_photo") else None)
        recipe = storage.upsert_recipe(recipe)
        flash(f"Рецепт «{recipe['title']}» сохранён в книге.")
        return redirect(url_for("index"))
    return render_template("edit.html", recipe=existing or {"category": "Основные блюда"}, rid=rid)


def _parse_text_recipe(text, use_ai):
    if use_ai and recognize.available():
        return recognize.recognize(storage.CATEGORIES, text=text, known_tags=_known_tags())
    recipe = text_parser.parse_recipe_text(text)
    if recipe.get("category") not in storage.CATEGORIES:
        recipe["category"] = text_parser.guess_category(recipe["title"], storage.CATEGORIES)
    return recipe


def _is_image(filename):
    return os.path.splitext(filename or "")[1].lower() in ALLOWED_IMAGES


def _read_text_file(fs):
    raw = fs.read()
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


@app.route("/recipe/import", methods=["GET", "POST"])
def import_recipe():
    """Один рецепт: разобрать и показать форму для проверки перед сохранением."""
    if request.method == "GET":
        return render_template("import.html", mode="one")

    text = request.form.get("text") or ""
    upload = request.files.get("textfile")
    if upload and upload.filename:
        text = _read_text_file(upload)

    photo = request.files.get("photo")
    pending_image = None
    try:
        if photo and photo.filename:
            name, data = _save_image(photo)
            if request.form.get("keep_photo"):
                pending_image = name
            try:
                recipe = recognize.recognize(storage.CATEGORIES, image_bytes=data,
                                             media_type="image/jpeg", text=text or None,
                                             known_tags=_known_tags())
            finally:
                if not pending_image:
                    storage.remove_image(name)
        elif text.strip():
            recipe = _parse_text_recipe(text, request.form.get("use_ai"))
        else:
            flash("Вставьте текст рецепта, загрузите .txt-файл или фото.")
            return render_template("import.html", mode="one")
    except (ValueError, recognize.RecognizeError) as e:
        if pending_image:
            storage.remove_image(pending_image)
        flash(str(e))
        return render_template("import.html", mode="one", text=text)

    if pending_image:
        recipe["image"] = pending_image
    flash("Проверьте, всё ли разложилось правильно, и нажмите «Сохранить».")
    return render_template("edit.html", recipe=recipe, rid=None, pending_image=pending_image)


@app.route("/recipe/import-many", methods=["GET", "POST"])
def import_many():
    """Сразу много рецептов: из текста с разделителями, файлов и фото. Сохраняются сразу."""
    if request.method == "GET":
        return render_template("import.html", mode="many")

    use_ai = bool(request.form.get("use_ai"))
    keep_photo = bool(request.form.get("keep_photo"))
    extra_tags = storage.normalize_tags(request.form.get("tags"))
    known = _known_tags()
    skip_dupes = bool(request.form.get("skip_dupes"))
    texts, photos, ready, results = [], [], [], []

    if (request.form.get("text") or "").strip():
        texts += [("вставленный текст", t) for t in text_parser.split_recipes(request.form["text"])]
    for fs in request.files.getlist("files"):
        if not fs or not fs.filename:
            continue
        if _is_image(fs.filename):
            try:
                name, data = _save_image(fs)
                photos.append((fs.filename, name, data))
            except ValueError as e:
                results.append({"source": fs.filename, "error": str(e)})
        elif fs.filename.lower().endswith((".txt", ".md", ".text")):
            parts = text_parser.split_recipes(_read_text_file(fs))
            texts += [(fs.filename, t) for t in parts]
        elif fs.filename.lower().endswith(".pdf"):
            try:
                found = pdf_import.parse_pdf(fs.read(), storage.CATEGORIES)
            except pdf_import.PdfImportError as e:
                results.append({"source": fs.filename, "error": str(e)})
                continue
            if not found:
                results.append({"source": fs.filename, "error": "В PDF не нашлось рецептов (нет разделов «Ингредиенты»). "
                                "Если это скан, загрузите страницы как фото."})
            ready += [(fs.filename, r) for r in found]
        else:
            results.append({"source": fs.filename, "error": "Этот тип файла не поддерживается (нужен .txt, .pdf или фото)."})

    if not texts and not photos and not ready and not results:
        flash("Вставьте текст с рецептами или выберите файлы.")
        return render_template("import.html", mode="many")

    def from_text(item):
        src, text = item
        return src, None, _parse_text_recipe(text, use_ai)

    def from_photo(item):
        src, name, data = item
        try:
            r = recognize.recognize(storage.CATEGORIES, image_bytes=data, media_type="image/jpeg",
                                    known_tags=known)
        except Exception:
            storage.remove_image(name)
            raise
        if keep_photo:
            r["image"] = name
        else:
            storage.remove_image(name)
        return src, name, r

    def from_ready(item):
        return item[0], None, item[1]

    jobs = [(from_ready, r) for r in ready] + [(from_text, t) for t in texts]
    if photos and not recognize.available():
        for src, name, _ in photos:
            storage.remove_image(name)
            results.append({"source": src, "error": "Распознавание фото не настроено (см. README)."})
    else:
        jobs += [(from_photo, p) for p in photos]

    existing = {(r.get("title") or "").strip().casefold() for r in storage.list_recipes()}

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [(item, pool.submit(fn, item)) for fn, item in jobs]
        for item, fut in futures:
            src = item[0]
            try:
                _, _, recipe = fut.result()
            except (ValueError, recognize.RecognizeError) as e:
                results.append({"source": src, "error": str(e)})
                continue
            if not (recipe.get("title") or "").strip():
                results.append({"source": src, "error": "Не удалось найти название рецепта."})
                continue
            if not recipe.get("ingredients") and not recipe.get("steps"):
                results.append({"source": src, "error": f"«{recipe['title']}»: не нашлось ни ингредиентов, ни шагов."})
                continue
            key = recipe["title"].strip().casefold()
            if skip_dupes and key in existing:
                if recipe.get("image"):
                    storage.remove_image(recipe["image"])
                results.append({"source": src, "skipped": True,
                                "error": f"«{recipe['title']}» уже есть в книге — пропущен."})
                continue
            existing.add(key)
            recipe.pop("id", None)
            recipe["tags"] = storage.normalize_tags(list(recipe.get("tags") or []) + extra_tags)
            saved = storage.upsert_recipe(recipe)
            results.append({"source": src, "recipe": saved})

    added = sum(1 for r in results if r.get("recipe"))
    return render_template("import_result.html", results=results, added=added)


@app.route("/recipe/<rid>/delete", methods=["POST"])
def delete(rid):
    r = storage.get_recipe(rid)
    if r:
        storage.delete_recipe(rid)
        flash(f"Рецепт «{r['title']}» удалён.")
    return redirect(url_for("index"))


# --- Книга и печать ---------------------------------------------------------

_book_cache = {"key": None, "value": None}
_book_lock = threading.Lock()


def _book():
    """Собранная книга (PDF и раскладка страниц); пересобирается при изменениях."""
    key = (os.path.getmtime(storage.DB_FILE) if os.path.exists(storage.DB_FILE) else 0)
    with _book_lock:
        if _book_cache["key"] != key:
            recipes = storage.list_recipes()
            _book_cache["value"] = cookbook_pdf.build_book(recipes) + (recipes,)
            _book_cache["key"] = key
        return _book_cache["value"]


def _send_pdf(data, name, download=False):
    return send_file(io.BytesIO(data), mimetype="application/pdf",
                     download_name=f"{name}.pdf", as_attachment=download)


@app.route("/book.pdf")
def book_pdf():
    if not storage.list_recipes():
        flash("В книге пока нет рецептов.")
        return redirect(url_for("index"))
    data, _, _ = _book()
    title = storage.get_book().get("title") or "Кулинарная книга"
    return _send_pdf(data, title, bool(request.args.get("download")))


@app.route("/recipe/<rid>.pdf")
def recipe_pdf(rid):
    r = storage.get_recipe(rid)
    if not r:
        abort(404)
    data, layout, _ = _book()
    pages = printing.pages_for(layout, False, False, [rid])
    fmt = request.args.get("fmt", "a5")
    return _send_pdf(printing.make_print_pdf(data, pages, fmt), r["title"] or "рецепт",
                     bool(request.args.get("download")))


@app.route("/print")
def print_page():
    if not storage.list_recipes():
        flash("В книге пока нет рецептов.")
        return redirect(url_for("index"))
    _, layout, recipes = _book()
    groups = {}
    for r in recipes:
        groups.setdefault(r.get("category") or "Другое", []).append(r)
    selected = request.args.getlist("id")
    for t in request.args.getlist("tag"):
        selected += [r["id"] for r in recipes if t in (r.get("tags") or [])]
    return render_template("print.html", layout=layout, groups=groups, formats=printing.FORMATS,
                           selected=selected)


@app.route("/print.pdf")
def print_pdf():
    data, layout, recipes = _book()
    mode = request.args.get("mode", "all")
    fmt = request.args.get("fmt", "a5")
    if fmt not in printing.FORMATS:
        fmt = "a5"
    if mode == "pages":
        try:
            pages = printing.parse_ranges(request.args.get("pages"), layout["total"])
        except printing.PageRangeError as e:
            flash(str(e))
            return redirect(url_for("print_page"))
    elif mode == "recipes":
        ids = request.args.getlist("id")
        pages = printing.pages_for(layout, bool(request.args.get("cover")),
                                   bool(request.args.get("toc")), [r["id"] for r in recipes if r["id"] in ids],
                                   include_index=bool(request.args.get("index")))
        if not pages:
            flash("Отметьте хотя бы один рецепт.")
            return redirect(url_for("print_page"))
    else:
        pages = list(range(1, layout["total"] + 1))
    title = storage.get_book().get("title") or "Кулинарная книга"
    return _send_pdf(printing.make_print_pdf(data, pages, fmt), f"{title} — печать",
                     bool(request.args.get("download")))


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        storage.save_book({k: (request.form.get(k) or "").strip()
                           for k in ("title", "subtitle", "author")})
        flash("Обложка обновлена.")
        return redirect(url_for("index"))
    return render_template("settings.html")


@app.route("/images/<path:name>")
def image(name):
    return send_from_directory(storage.IMAGES_DIR, name)


@app.route("/fonts/<path:name>")
def font(name):
    return send_from_directory(cookbook_pdf.FONT_DIR, name)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"Кулинарная книга: http://127.0.0.1:{port}")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False)
