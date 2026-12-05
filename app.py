"""Веб-приложение «Кулинарная книга».

Запуск:  python app.py  → откройте http://127.0.0.1:5000
"""
import io
import os
import uuid

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_file, send_from_directory, url_for)
from PIL import Image, ImageOps

import cookbook_pdf
import parser as text_parser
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
    return r


@app.context_processor
def _globals():
    return {"book": storage.get_book(), "categories": storage.CATEGORIES,
            "ai_available": recognize.available()}


app.jinja_env.filters["servings"] = cookbook_pdf._servings_label


@app.route("/")
def index():
    recipes = storage.list_recipes()
    groups = {}
    for r in recipes:
        groups.setdefault(r.get("category") or "Другое", []).append(r)
    return render_template("index.html", groups=groups, total=len(recipes))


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


@app.route("/recipe/import", methods=["GET", "POST"])
def import_recipe():
    if request.method == "GET":
        return render_template("import.html")

    text = request.form.get("text") or ""
    upload = request.files.get("textfile")
    if upload and upload.filename:
        text = upload.read().decode("utf-8", errors="replace")

    photo = request.files.get("photo")
    pending_image = None
    try:
        if photo and photo.filename:
            name, data = _save_image(photo)
            if request.form.get("keep_photo"):
                pending_image = name
            try:
                recipe = recognize.recognize(storage.CATEGORIES, image_bytes=data,
                                             media_type="image/jpeg", text=text or None)
            finally:
                if not pending_image:
                    storage.remove_image(name)
        elif text.strip():
            if request.form.get("use_ai") and recognize.available():
                recipe = recognize.recognize(storage.CATEGORIES, text=text)
            else:
                recipe = text_parser.parse_recipe_text(text)
                if recipe.get("category") not in storage.CATEGORIES:
                    recipe["category"] = text_parser.guess_category(recipe["title"], storage.CATEGORIES)
        else:
            flash("Вставьте текст рецепта, загрузите .txt-файл или фото.")
            return render_template("import.html")
    except (ValueError, recognize.RecognizeError) as e:
        if pending_image:
            storage.remove_image(pending_image)
        flash(str(e))
        return render_template("import.html", text=text)

    if pending_image:
        recipe["image"] = pending_image
    flash("Проверьте, всё ли разложилось правильно, и нажмите «Сохранить».")
    return render_template("edit.html", recipe=recipe, rid=None, pending_image=pending_image)


@app.route("/recipe/<rid>/delete", methods=["POST"])
def delete(rid):
    r = storage.get_recipe(rid)
    if r:
        storage.delete_recipe(rid)
        flash(f"Рецепт «{r['title']}» удалён.")
    return redirect(url_for("index"))


@app.route("/recipe/<rid>.pdf")
def recipe_pdf(rid):
    r = storage.get_recipe(rid)
    if not r:
        abort(404)
    data = cookbook_pdf.build_pdf([r], with_cover=False)
    return send_file(io.BytesIO(data), mimetype="application/pdf",
                     download_name=f"{r['title'] or 'рецепт'}.pdf",
                     as_attachment=bool(request.args.get("download")))


@app.route("/book.pdf")
def book_pdf():
    recipes = storage.list_recipes()
    if not recipes:
        flash("В книге пока нет рецептов.")
        return redirect(url_for("index"))
    data = cookbook_pdf.build_pdf(recipes)
    title = storage.get_book().get("title") or "Кулинарная книга"
    return send_file(io.BytesIO(data), mimetype="application/pdf",
                     download_name=f"{title}.pdf",
                     as_attachment=bool(request.args.get("download")))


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
