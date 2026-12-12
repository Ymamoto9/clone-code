# -*- coding: utf-8 -*-
"""Проекты (как профили в Hermes): у каждого своя память, скиллы, сессии, cron.

Проект = {имя, path (рабочая папка с кодом), data (папка данных проекта)}.
Данные проекта: <workdir>/projects/<имя>/  — memory.md, KLOD.md, skills/,
sessions/, downloads/, cron/.  Проект "main" — LEGACY: его data = сам workdir (папка данных), чтобы старые память/скиллы/сессии продолжали работать.
"""
import os, re, time
from .config import cfg, set_cfg, update_cfg

def _home():
    return cfg("workdir")

def _registry():
    """Словарь проектов из config.json, с миграцией старого формата."""
    projs = dict(cfg("projects") or {})
    if not projs:
        projs = {"main": {"path": _home()}}
        set_cfg("projects", projs)
    if "main" not in projs:
        projs["main"] = {"path": _home()}
    return projs

def _safe(name):
    return re.sub(r"[^a-zA-Z0-9а-яА-Я_-]", "-", str(name).strip()).strip("-") or "proj"

def list():
    """[{name, path, data, active}]"""
    act = cfg("active_project") or "main"
    out = []
    for name, info in sorted(_registry().items()):
        out.append({"name": name, "path": info.get("path", ""),
                    "data": data_dir(name), "active": name == act})
    return out

def active():
    return cfg("active_project") if cfg("active_project") in _registry() else "main"

def data_dir(name=None):
    """Папка данных проекта (память, скиллы, сессии, cron)."""
    name = name or active()
    if name == "main":
        return _home()
    return os.path.join(_home(), "projects", _safe(name))

def project_path(name=None):
    """Рабочая папка проекта (корень кода; cwd для команд и поиска)."""
    name = name or active()
    return _registry().get(name, {}).get("path") or data_dir(name)

def create(name, path=None):
    name = _safe(name)
    reg = _registry()
    if name.casefold() in {key.casefold() for key in reg}:
        return None, "Проект «%s» уже существует." % name
    if os.path.lexists(data_dir(name)):
        return None, "Папка данных уже существует. Выбери другое имя проекта: " + data_dir(name)
    path = os.path.abspath(path) if path else os.path.join(_home(), "projects", name, "code")
    os.makedirs(path, exist_ok=True)
    d = data_dir(name)
    for sub in ("skills", "sessions", "downloads", "cron", os.path.join("cron", "results")):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "KLOD.md"), "w", encoding="utf-8") as f:
        f.write("# Правила проекта «%s»\n\n(пусто — агент может дописать правила через edit_file)\n" % name)
    reg[name] = {"path": path, "created": time.strftime("%Y-%m-%d")}
    set_cfg("projects", reg)
    return name, "Проект «%s» создан (код: %s, данные: %s)." % (name, path, d)

def switch(name):
    name = _safe(name)
    reg = _registry()
    if name not in reg:
        return None, "Нет проекта «%s». Доступны: %s" % (name, ", ".join(reg) or "(нет)")
    set_cfg("active_project", name)
    d = data_dir(name)
    for sub in ("skills", "sessions", "downloads", "cron", os.path.join("cron", "results")):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    # сигнал агенту, что системный промпт (память/скиллы) сменился
    global _RELOAD_NEEDED
    _RELOAD_NEEDED = True
    return name, "Активный проект: «%s» (код: %s)." % (name, project_path(name))

_RELOAD_NEEDED = False

def needs_reload():
    global _RELOAD_NEEDED
    v = _RELOAD_NEEDED
    _RELOAD_NEEDED = False
    return v

def delete(name):
    name = _safe(name)
    reg = _registry()
    if name not in reg:
        return "Нет проекта «%s»." % name
    if name == "main":
        return "Проект main удалить нельзя."
    if name == active():
        return "Сначала переключись на другой проект (/project main)."
    reg.pop(name)
    set_cfg("projects", reg)
    return "Проект «%s» удалён из списка. Код и данные сохранены. Папка данных: %s" % (name, data_dir(name))

def rename(name, new_name):
    """Переименовать проект: ключ в реестре + перенос папки данных."""
    name = _safe(name)
    new = _safe(new_name)
    reg = _registry()
    if name == "main":
        return None, "Проект main переименовать нельзя."
    if name not in reg:
        return None, "Нет проекта «%s»." % name
    if new == name:
        return None, "Это уже его имя."
    if new.casefold() in {key.casefold() for key in reg}:
        return None, "Проект «%s» уже существует." % new
    old_d = data_dir(name)
    new_d = data_dir(new)
    if os.path.lexists(new_d):
        return None, "Папка данных уже существует: " + new_d
    info = reg.pop(name).copy()
    changes = {"projects": reg}
    if active() == name:
        changes["active_project"] = new
    moved = False
    try:
        if os.path.isdir(old_d):
            os.rename(old_d, new_d)
            moved = True
            path = info.get("path")
            if path:
                try:
                    rel = os.path.relpath(path, old_d)
                except ValueError:  # код находится на другом диске
                    rel = None
                if rel is not None and rel != ".." and not rel.startswith(".." + os.sep):
                    info["path"] = os.path.normpath(os.path.join(new_d, rel))
        reg[new] = info
        update_cfg(changes)
    except (OSError, ValueError) as e:
        if moved:
            try:
                os.rename(new_d, old_d)
            except OSError:
                return None, "Ошибка сохранения. Проверь папку данных: " + new_d
        return None, "Не удалось переименовать проект: %s" % e
    return new, "Проект «%s» переименован в «%s»." % (name, new)

def ensure_dirs():
    d = data_dir()
    for sub in ("skills", "sessions", "downloads", "cron", os.path.join("cron", "results")):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d
