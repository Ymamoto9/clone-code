# -*- coding: utf-8 -*-
"""Диспетчер расширений режима «Генерация»: всё новое для студии живёт отдельными модулями
и отвечает на свои адреса /api/gen/x/<модуль>/... — сам klod.gen при этом не правится.

  genbatch      batch/...      пакетная обработка папки (ночной режим)
  genmodels     models/...     «＋ Добавить модель»: каталог и докачка с докачиванием
  gentemplates  templates/...  вкладка «Шаблоны ComfyUI»
  genprompts    prompts/...    «Мои шаблоны» — именные шаблоны промптов
  gencivitai    civitai/...    обычный и взрослый Civitai: модели, работы и установка
  genready      ready/...      встроенные готовые промпты по категориям
"""
import json


def _mods():
    from . import genbatch, genmodels, gentemplates, genprompts, gencivitai, genready, genshoot, genlab
    return (genbatch, genmodels, gentemplates, genprompts, gencivitai, genready, genshoot, genlab)


def _owns(mod, path):
    name = mod.__name__.rsplit(".", 1)[-1]
    prefix = (name[3:] if name.startswith("gen") else name) + "/"
    return path.startswith("/api/gen/x/" + prefix)


def _track_responses(h):
    sent = [False]
    original = h._send

    def tracked(*args, **kwargs):
        sent[0] = True
        return original(*args, **kwargs)

    h._send = tracked
    return sent


def handle_get(h, path, parsed):
    from . import gen
    sent = _track_responses(h)
    for mod in _mods():
        if not _owns(mod, path):
            continue
        try:
            r = mod.handle_get(h, path, parsed)
            return r if sent[0] or r is not None else h._json({"ok": False, "msg": "unknown"}, 404)
        except gen.GenError as e:
            return h._json({"ok": False, "msg": str(e)}, 400)
        except Exception as e:
            return h._json({"ok": False, "msg": "%s: %s" % (type(e).__name__, e)}, 500)
    return h._json({"ok": False, "msg": "unknown"}, 404)


def handle_post(h):
    from . import gen
    length = int(h.headers.get("Content-Length") or 0)
    body = h.rfile.read(length) if length else b""
    try:
        spec = json.loads(body.decode("utf-8")) if body else {}
    except Exception:
        spec = {}
    sent = _track_responses(h)
    for mod in _mods():
        if not _owns(mod, h.path):
            continue
        try:
            r = mod.handle_post(h, h.path, spec)
            return r if sent[0] or r is not None else h._json({"ok": False, "msg": "unknown"}, 404)
        except gen.GenError as e:
            return h._json({"ok": False, "msg": str(e)}, 400)
        except Exception as e:
            return h._json({"ok": False, "msg": "%s: %s" % (type(e).__name__, e)}, 500)
    return h._json({"ok": False, "msg": "unknown"}, 404)
