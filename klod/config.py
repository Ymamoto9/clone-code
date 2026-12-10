# -*- coding: utf-8 -*-
"""Clone Code — локальный агент-кодер (как Claude Code, но на своих моделях)."""
import json, os, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOCK = threading.Lock()

def load():
    """config.json рядом с klod.py. Если его нет (запуск из исходников без установщика) —
    создаётся из config.example.json; личные пути и токены в репозитории не хранятся."""
    path = os.path.join(ROOT, "config.json")
    if not os.path.isfile(path):
        base = {}
        example = os.path.join(ROOT, "config.example.json")
        if os.path.isfile(example):
            with open(example, encoding="utf-8") as f:
                base = json.load(f)
        base.setdefault("workdir", os.path.join(os.path.expanduser("~"), "CloneCode"))
        base.setdefault("projects", {"main": {"path": base["workdir"]}})
        os.makedirs(base["workdir"], exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(base, f, ensure_ascii=False, indent=2)
    with open(path, encoding="utf-8") as f:
        return _absolutize(json.load(f))


# Ключи с путями: относительные пути считаются от папки программы (где лежит klod.py),
# раскрываются ~ и %ПЕРЕМЕННЫЕ%. Поэтому папку Clone Code можно переносить между дисками.
PATH_KEYS = ("llama_server", "brain_model", "vlm_model", "vlm_mmproj", "fast_model",
             "comfy_output", "comfy_input", "video_output", "python_embeded", "make_video_py",
             "workdir", "comfy_python", "comfy_dir", "ffmpeg")


def _absolutize(d):
    for k in PATH_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v:
            v = os.path.expandvars(os.path.expanduser(v))
            if not os.path.isabs(v):
                v = os.path.normpath(os.path.join(ROOT, v))
            d[k] = v
    return d

CFG = load()

def cfg(key, default=None):
    return CFG.get(key, default)

# Что установлено (установщик собирает только выбранное пользователем). Для старых
# config.json без блока features считается, что стоит всё.
FEATURE_DEFAULTS = {"agent": True, "vision": True, "image": True, "video": True,
                    "voice": True, "telegram": True}

def features():
    f = CFG.get("features") or {}
    return {k: bool(f.get(k, d)) for k, d in FEATURE_DEFAULTS.items()}

def set_cfg(key, value):
    """Изменить ключ и сохранить config.json (активный проект, реестр проектов)."""
    with _LOCK:
        CFG[key] = value
        with open(os.path.join(ROOT, "config.json"), "w", encoding="utf-8") as f:
            json.dump(CFG, f, ensure_ascii=False, indent=2)
