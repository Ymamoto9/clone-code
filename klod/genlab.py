"""Визуальный конструктор. Клиент передаёт идентификаторы, сервер собирает задачу."""
from functools import lru_cache
from hashlib import sha256
from math import gcd

from prompt_lab.prompt_builder import LIBRARY_PATH, PromptError, build_prompt, check_studio_mode, load_library, option
from . import gen


@lru_cache(maxsize=1)
def _styles():
    # Только проверенный лист, без доступа к остальной локальной матрице.
    try:
        data = (LIBRARY_PATH.parent / "output" / "contacts" / "styles.jpg").read_bytes()
    except OSError:
        return None
    if sha256(data).hexdigest() == "2e6b2371e10c0ec12c5d382823b9d4f8ad2f42f4499a48f42649f72f63111902":
        return data


def schema():
    lib = load_library()
    controls = {"character_preset": {"type": "select", "label": "Пресет персонажа",
                                     "options": lib["character_presets"]}, **lib["controls"]}
    fields = {}
    for key, c in controls.items():
        fields[key] = {k: c[k] for k in ("type", "label", "min", "max", "step") if k in c}
        fields[key]["conditional"] = bool(c.get("visible_when") or c.get("min_age"))
        if "options" in c:
            fields[key]["options"] = [{k: item[k] for k in ("id", "label", "values") if k in item}
                                       for item in c["options"]]
    return dict(controls=fields, defaults=lib["defaults"], warnings=lib["warnings"],
                engines=list(lib["engines"]), examples=bool(_styles()))


def preview(body):
    if not isinstance(body, dict) or not isinstance(body.get("lab"), dict):
        raise gen.GenError("Нужны параметры конструктора.")
    values, engine = body["lab"], body.get("engine")
    if not isinstance(engine, str) or not isinstance(values.get("character_preset", ""), str):
        raise gen.GenError("Проверь модель и пресет персонажа.")
    lib = load_library()
    try:
        result = build_prompt(values, engine=engine, library=lib)
    except PromptError as exc:
        raise gen.GenError(str(exc)) from exc
    values = result["values"]
    style = option(lib, "style", values["style"])
    try:
        check_studio_mode(result)
    except PromptError as exc:
        return {"error": str(exc), "visible_controls": result["visible_controls"],
                "recommended_engines": style["recommended_engines"], "settings": result["settings"],
                "family": result["family"]}
    return {**result, "adult": values["content_mode"] == "nsfw",
            "recommended_engines": style["recommended_engines"]}


def prepare(body):
    result = preview(body)
    if result.get("error"):
        raise gen.GenError(result["error"])
    if body.get("kind") != "t2i" or "solution" in body:
        raise gen.GenError("Конструктор создаёт одну картинку по описанию.")
    if result["adult"] and body.get("adult") is not True:
        raise gen.GenError("Подтверди режим 18+.")
    seed = body.get("seed")
    if type(seed) is not int or not 0 <= seed <= 2**53 - 1:
        raise gen.GenError("Зерно должно быть целым числом от 0 до 9007199254740991.")
    settings = result["settings"]
    w, h = settings["width"], settings["height"]
    unit = gcd(w, h)
    return dict(kind="t2i", lab=result["values"], engine=result["engine"], seed=seed,
                prompt=result["prompt"], negative=result["negative"], adult=result["adult"],
                steps=settings["steps"], cfg=settings.get("cfg"), mp=round(w*h/1e6, 2),
                ratio=f"{w//unit}:{h//unit}", settings=settings)


def handle_get(h, path, parsed):
    if path == "/api/gen/x/lab/schema":
        return h._json(schema())
    if path == "/api/gen/x/lab/styles" and _styles():
        return h._send(200, _styles(), "image/jpeg")


def handle_post(h, path, body):
    if path == "/api/gen/x/lab/preview":
        return h._json(preview(body))
