"""Распознавание рецепта с фото или из произвольного текста через Claude API.

Необязательная функция: работает, если установлен пакет `anthropic` и есть
доступ к API (переменная ANTHROPIC_API_KEY или вход через `ant auth login`).
Без этого приложение использует простой разбор текста из parser.py.
"""
import base64
import json
import os

MODEL = os.environ.get("RECIPEBOOK_MODEL", "claude-opus-5-5")

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "category": {"type": "string"},
        "servings": {"type": "string"},
        "time": {"type": "string"},
        "description": {"type": "string"},
        "ingredients": {"type": "array", "items": {"type": "string"}},
        "steps": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "category", "servings", "time", "description",
                 "ingredients", "steps", "notes", "tags"],
    "additionalProperties": False,
}

PROMPT = """Перед тобой рецепт (фото страницы, скриншот или текст). Перенеси его
в структуру для кулинарной книги на русском языке.

Правила:
- title — короткое название блюда.
- category — одна из: {categories}.
- servings — количество порций, например «4 порции» (пусто, если не указано).
- time — общее время, например «1 ч 20 мин» (пусто, если не указано).
- description — одна-две фразы о блюде, если они есть в источнике; иначе пусто.
- ingredients — по одному ингредиенту в строке в формате «продукт — количество».
  Если ингредиенты разбиты на группы (тесто, начинка), добавь строку-заголовок
  группы с префиксом «## », например «## Для теста».
- steps — шаги приготовления, каждый шаг отдельной строкой, без номеров.
- notes — советы, подача, хранение; иначе пусто.
- tags — 2–5 коротких тегов строчными буквами для поиска по книге: теги из
  источника, если они есть, плюс очевидные по рецепту (например «быстро»,
  «постное», «вегетарианское», «праздничное», «детям», «на скорую руку»,
  основной продукт — «курица», «творог»). Уже используемые в книге теги
  предпочтительнее новых: {known_tags}.
Ничего не придумывай сверх источника, только исправь явные опечатки."""


class RecognizeError(Exception):
    pass


def available():
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def recognize(categories, image_bytes=None, media_type=None, text=None, known_tags=()):
    try:
        import anthropic
    except ImportError as e:
        raise RecognizeError("Не установлен пакет anthropic: pip install anthropic") from e

    content = []
    if image_bytes:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": media_type or "image/jpeg",
                "data": base64.standard_b64encode(image_bytes).decode("ascii"),
            },
        })
    if text:
        content.append({"type": "text", "text": "Текст рецепта:\n\n" + text})
    content.append({"type": "text", "text": PROMPT.format(categories=", ".join(categories),
                                                      known_tags=", ".join(known_tags) or "пока нет")})

    client = anthropic.Anthropic()
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
            messages=[{"role": "user", "content": content}],
        )
    except TypeError as e:
        # SDK не нашёл ни ключа, ни профиля `ant auth login`
        if "authentication" not in str(e):
            raise
        raise RecognizeError("Не настроен доступ к Claude API: задайте ANTHROPIC_API_KEY "
                             "или выполните `ant auth login`.") from e
    except anthropic.AuthenticationError as e:
        raise RecognizeError("Нет доступа к Claude API: задайте ANTHROPIC_API_KEY "
                             "или выполните `ant auth login`.") from e
    except anthropic.RateLimitError as e:
        raise RecognizeError("Превышен лимит запросов к API, попробуйте позже.") from e
    except anthropic.APIStatusError as e:
        raise RecognizeError(f"Ошибка API ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise RecognizeError("Не удалось связаться с API — проверьте интернет.") from e

    if response.stop_reason == "refusal":
        raise RecognizeError("Модель отказалась обрабатывать это изображение.")
    if response.stop_reason == "max_tokens":
        raise RecognizeError("Ответ оказался слишком длинным и был обрезан.")

    raw = "".join(b.text for b in response.content if b.type == "text")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RecognizeError("Не удалось разобрать ответ модели.") from e
    if data.get("category") not in categories:
        data["category"] = "Другое"
    return data
