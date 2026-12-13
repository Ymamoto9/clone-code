# -*- coding: utf-8 -*-
"""«Мои шаблоны» — именные шаблоны промптов пользователя.

Задача: один раз написать хороший промпт (плюс негативный и настройки), назвать своим
именем — и потом применять одной кнопкой к новым работам. Имена даёт сам пользователь,
их можно переименовывать, редактировать и удалять.

Хранение: <папка работ>/gen/prompt_templates.json — переживает обновления программы.
В шаблоне: kind (для какой вкладке), prompt, negative, engine, opts (размер/шаги/…),
batch (настройки пакета, если шаблон для «Пакета»), признак adult, счётчик применений и превью.

HTTP — под /api/gen/x/prompts/... (диспетчер klod.genext).
"""
import json
import os
import threading
import time
import uuid

from . import gen

LOCK = threading.RLock()
_CACHE = {"mt": None, "list": None}
KINDS = {"t2i": "Картинка по описанию", "edit": "Правка фото", "video": "Видео", "batch": "Пакет", "collage": "Коллаж"}


def _path():
    return os.path.join(gen.gen_root(), "prompt_templates.json")


def _load():
    p = _path()
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return []
    with LOCK:
        if _CACHE["mt"] == mt and _CACHE["list"] is not None:
            return list(_CACHE["list"])
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = []
    out = [x for x in data if isinstance(x, dict) and x.get("id")]
    with LOCK:
        _CACHE["mt"], _CACHE["list"] = mt, out
    return list(out)


def _save_all(lst):
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(lst, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    with LOCK:
        _CACHE["mt"] = None


def _clean(body, old=None):
    old = old or {}
    name = str(body.get("name") or "").strip()
    if not name:
        raise gen.GenError("Дай шаблону имя — например «Портрет, тёплый закат».")
    kind = body.get("kind") if body.get("kind") in KINDS else "t2i"
    opts = body.get("opts")
    if isinstance(opts, dict) and "lab" in opts:
        from . import genlab
        spec = genlab.prepare({**opts, "engine": body.get("engine"), "kind": kind, "adult": body.get("adult")})
        body = {**body, **spec, "opts": {"seed": spec["seed"], "lab": spec["lab"]}}
    return {"id": old.get("id") or uuid.uuid4().hex[:10], "name": name[:80], "kind": kind,
            "prompt": str(body.get("prompt") or "").strip()[:6000],
            "negative": str(body.get("negative") or "").strip()[:3000],
            "engine": (str(body.get("engine") or "").strip() or None),
            "opts": body.get("opts") if isinstance(body.get("opts"), dict) else {},
            "batch": body.get("batch") if isinstance(body.get("batch"), dict) else None,
            "adult": bool(body.get("adult", old.get("adult", False))),
            "created": old.get("created") or time.time(), "updated": time.time(),
            "used": old.get("used") or 0, "last": old.get("last") or 0, "thumb": old.get("thumb")}


def listing(kind=None, adult=None):
    lst = _load()
    out = [dict(x, kind_title=KINDS.get(x.get("kind"), "Картинка по описанию")) for x in lst]
    out.sort(key=lambda x: x.get("updated") or 0, reverse=True)
    if kind:
        out = [x for x in out if x.get("kind") == kind]
    if adult is not None:
        out = [x for x in out if bool(x.get("adult")) == bool(adult)]
    for x in out:
        x["thumb_url"] = gen._file_url(x["thumb"]) if x.get("thumb") and os.path.isfile(x["thumb"]) else None
    return out


def save(body):
    lst = _load()
    old = next((x for x in lst if x["id"] == (body or {}).get("id")), None)
    t = _clean(body or {}, old)
    if old:
        lst[lst.index(old)] = t
    else:
        lst.insert(0, t)
    _save_all(lst)
    return t


def rename(tid, name):
    lst = _load()
    t = next((x for x in lst if x["id"] == tid), None)
    if not t:
        raise gen.GenError("Шаблон не найден.")
    name = str(name or "").strip()
    if not name:
        raise gen.GenError("Имя не может быть пустым.")
    t["name"], t["updated"] = name[:80], time.time()
    _save_all(lst)
    return t


def delete(tid):
    lst = _load()
    if not any(x["id"] == tid for x in lst):
        raise gen.GenError("Шаблон не найден.")
    _save_all([x for x in lst if x["id"] != tid])
    return True


def touch(tid, thumb=None):
    """Отметить применение: счётчик + превью первой готовой работы."""
    lst = _load()
    t = next((x for x in lst if x["id"] == tid), None)
    if not t:
        return None
    t["used"] = (t.get("used") or 0) + 1
    t["last"] = time.time()
    thumb = str(thumb or "").strip()
    if thumb and os.path.isfile(thumb) and not thumb.lower().endswith(".mp4"):
        t["thumb"] = thumb
    _save_all(lst)
    return t


# ====================================================================== HTTP

def handle_get(h, path, parsed):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("prompts/"):
        return None
    act = sub[len("prompts/"):]
    if act == "list":
        import urllib.parse
        q = urllib.parse.parse_qs(parsed.query)
        adult = (q.get("adult") or [None])[0]
        return h._json({"ok": True, "list": listing((q.get("kind") or [None])[0],
                                                    None if adult is None else adult in ("1", "true"))})
    return None


def handle_post(h, path, body):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("prompts/"):
        return None
    act = sub[len("prompts/"):]
    body = body or {}
    if act == "save":
        return h._json({"ok": True, "tpl": save(body), "msg": "Шаблон сохранён."})
    if act == "rename":
        return h._json({"ok": True, "tpl": rename(str(body.get("id") or ""), str(body.get("name") or "")),
                        "msg": "Переименовано."})
    if act == "delete":
        delete(str(body.get("id") or ""))
        return h._json({"ok": True, "msg": "Шаблон удалён."})
    if act == "touch":
        t = touch(str(body.get("id") or ""), str(body.get("thumb") or ""))
        return h._json({"ok": True, "tpl": t})
    return None
