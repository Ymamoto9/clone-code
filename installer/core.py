# -*- coding: utf-8 -*-
"""Логика установщика (без GUI и без сети): функции и движки -> список файлов -> план -> config.json.

Используется мастером installer.py, консольным режимом (--plan/--unattended) и тестами.
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import catalog  # noqa: E402
from klod import hardware as hwmod  # noqa: E402

GB = 1024 ** 3

# ---------------------------------------------------------------- функции

FEATURES = [
    {"id": "agent", "icon": "🤖", "name": "Агент — чат, код, файлы, память, проекты", "always": True,
     "desc": "Ядро Clone Code, ставится всегда: движок llama.cpp и языковые модели выбранного сэтапа."},
    {"id": "vision", "icon": "👁", "name": "Зрение", "requires": "agent",
     "desc": "Агент видит картинки: читает скриншоты и сам проверяет то, что сгенерировал."},
    {"id": "image", "icon": "🎨", "name": "Картинки и правка фото",
     "desc": "Студия генерации (вкладка 🎨) и инструмент gen_image у агента. Модели — ниже."},
    {"id": "video", "icon": "🎬", "name": "Видео по кадру", "requires": "image",
     "desc": "Wan 2.2 оживляет картинку: 3 секунды ролика по описанию движения."},
    {"id": "voice", "icon": "🎤", "name": "Голосовой ввод", "requires": "agent",
     "desc": "Кнопка микрофона в окне (модель распознавания скачается при первом нажатии) и голосовые в Telegram."},
    {"id": "telegram", "icon": "✈️", "name": "Telegram-бот", "requires": "agent",
     "desc": "Пиши агенту из телефона. Токен бота можно вставить сейчас или позже в config.json."},
]
FEATURE_BY_ID = {f["id"]: f for f in FEATURES}

VIDEO_ITEMS = ["wan_high", "wan_low", "wan_te", "wan_vae", "wan_lora_high", "wan_lora_low"]
VIDEO_NODES = ["node_ComfyUI-GGUF", "node_ComfyUI-WanLightx2vScheduler"]

# Что копируется из репозитория в папку установки (иначе — только отслеживаемые git файлы)
PAYLOAD_DIRS = ["klod", "web"]
PAYLOAD_FILES = ["klod.py", "requirements.txt", "README.md", "LICENSE", "config.example.json",
                 "icon.ico", "icon.png", "icon_tg.ico", "icon_tg.png", "CloneCode.bat", "CloneCode Telegram.bat"]
PAYLOAD_VENDOR = ["vendor/make_video.py"]

INSTALL_RESERVE_GB = 2.0      # venv + инструменты
PY_HOME_GB = 0.4              # Python, который uv кладёт в %APPDATA%\uv


# ---------------------------------------------------------------- статус движков/функций на этом железе

def engine_status(eid, hwd):
    """('ok'|'warn'|'blocked', пояснение) для модели картинок на данном железе."""
    e = next(m for m in catalog.ENGINE_META if m["id"] == eid)
    vram = hwd.get("vram_gb") or 0
    ram = hwd.get("ram_gb_round") or 0
    discrete = any(not g.get("virtual") and not g.get("integrated") for g in hwd.get("gpus") or [])
    vmin, vrec = e.get("vram_min", 0), e.get("vram_rec", 0)
    rmin = e.get("ram_min", 0)
    if rmin and ram < rmin and vram < 24:          # 24+ ГБ VRAM — модель и энкодер живут в видеопамяти
        return "blocked", "нужно от %d ГБ ОЗУ (у вас %s)" % (rmin, hwmod._fmt(hwd.get("ram_gb")))
    if vmin and vram < vmin:
        if not discrete:
            if eid in ("animagine", "noobai"):
                return "warn", "без видеокарты картинка считается на процессоре — 10–30 минут"
            return "blocked", "нужна видеокарта от %d ГБ VRAM" % vmin
        if eid in ("animagine", "noobai"):
            return "warn", "на %s ГБ VRAM работает в режиме экономии — медленнее" % hwmod._fmt(vram)
        return "blocked", "нужно от %d ГБ VRAM (у вас %s)" % (vmin, hwmod._fmt(vram))
    if vrec and vram < vrec:
        return "warn", "на %s ГБ VRAM медленнее, чем на %d ГБ" % (hwmod._fmt(vram), vrec)
    if not discrete and eid in ("animagine", "noobai"):
        return "warn", "без видеокарты — только процессор, 10–30 минут на картинку"
    return "ok", ""


def video_status(hwd):
    vram = hwd.get("vram_gb") or 0
    ram = hwd.get("ram_gb_round") or 0
    discrete = any(not g.get("virtual") and not g.get("integrated") for g in hwd.get("gpus") or [])
    if not discrete or vram < 8:
        return "blocked", "нужна видеокарта от 8 ГБ VRAM (у вас %s)" % hwmod._fmt(vram)
    if ram < 24:
        return "blocked", "нужно от 24 ГБ ОЗУ (у вас %s)" % hwmod._fmt(hwd.get("ram_gb"))
    if ram < 32 or vram < 12:
        return "warn", "на вашей конфигурации один ролик считается 40–60 минут"
    return "ok", ""


def vision_status(hwd, tier):
    discrete = any(not g.get("virtual") and not g.get("integrated") for g in hwd.get("gpus") or [])
    if not discrete:
        return "warn", "модель зрения будет считать на процессоре — ответ через 20–60 секунд"
    if tier.get("vlm") == "3b":
        return "ok", ""
    return "ok", ""


def normalize_selection(sel, hwd):
    """Довести выбор пользователя до непротиворечивого: зависимости + снятие заблокированного.
    sel = {"features": set, "engines": set, "tier": id}. Возвращает (features, engines, notes)."""
    tier = hwmod.tier_by_id(sel.get("tier")) or hwmod.TIERS[0]
    feats = {f for f in (sel.get("features") or set()) if f in FEATURE_BY_ID}
    feats.add("agent")
    notes = []
    for f in FEATURES:
        if f["id"] in feats and f.get("requires") and f["requires"] not in feats:
            feats.add(f["requires"])
    if "video" in feats and "image" not in feats:
        feats.add("image")
    if "video" in feats and video_status(hwd)[0] == "blocked":
        feats.discard("video")
        notes.append("Видео недоступно на этом железе: %s" % video_status(hwd)[1])
    engs = set(sel.get("engines") or set())
    if "image" not in feats:
        engs = set()
    else:
        blocked = [e for e in catalog.ENGINE_META if e["id"] in engs and engine_status(e["id"], hwd)[0] == "blocked"]
        for e in blocked:
            engs.discard(e["id"])
            notes.append("%s недоступна: %s" % (e["name"], engine_status(e["id"], hwd)[1]))
        if "video" not in feats and not engs and "image" in feats:
            # картинка отмечена, но ни одна модель не выбрана — берём первую доступную
            for e in catalog.ENGINE_META:
                if engine_status(e["id"], hwd)[0] != "blocked":
                    engs.add(e["id"])
                    break
    return feats, engs, notes


def default_selection(hwd):
    """Что отмечено при первом открытии страницы функций: агент, зрение, картинки (одна аниме- и
    одна фото-модель) и голос. Видео и Telegram — только по желанию (23 ГБ / нужен токен)."""
    feats = {"agent", "vision", "image", "voice"}
    engs = set()
    for eid in ("animagine", "noobai"):
        if engine_status(eid, hwd)[0] != "blocked":
            engs.add(eid)
            break
    for eid in ("ideogram", "qwen"):
        if engine_status(eid, hwd)[0] != "blocked":
            engs.add(eid)
            break
    return feats, engs


# ---------------------------------------------------------------- пути

def default_paths(hwd):
    disks = hwd.get("disks") or []
    c = next((d for d in disks if d["drive"].upper().startswith("C:")), None)
    if c and c["free_gb"] >= 60:
        root = os.path.join("C:\\", "CloneCode")
    elif disks:
        b = max(disks, key=lambda d: d["free_gb"])
        root = os.path.join(b["drive"], "CloneCode")
    else:
        root = os.path.join(os.path.expanduser("~"), "CloneCode")
    return {"install_dir": root, "models_dir": os.path.join(root, "models"),
            "data_dir": os.path.join(os.path.expanduser("~"), "CloneCode")}


def drive_of(path):
    p = os.path.normpath(os.path.abspath(path))
    return p[:3] if os.name == "nt" and len(p) >= 3 and p[1] == ":" else os.path.splitdrive(p)[0] or "/"


def free_gb(path):
    import shutil
    try:
        return shutil.disk_usage(drive_of(path)).free / GB
    except OSError:
        return 0.0


def path_problems(key, value, plan=None):
    """Список ошибок пути (пусто = можно). key: install_dir | models_dir | data_dir."""
    v = (value or "").strip().strip('"')
    out = []
    if not v:
        return ["укажите папку"]
    if not os.path.isabs(v):
        out.append("нужен полный путь (например D:\\CloneCode)")
    if any(ch in v for ch in '*?"<>|'):
        out.append("в пути есть недопустимые символы")
    root = os.path.splitdrive(os.path.abspath(v))[0] + os.sep
    if os.path.abspath(v).rstrip("\\/") == root.rstrip("\\/"):
        out.append("нельзя прямо в корень диска — выберите папку")
    if key == "install_dir" and plan:
        need = INSTALL_RESERVE_GB + (0.6 if "ffmpeg" in plan["items"] else 0)
        if os.path.isdir(root) and free_gb(v) < need:
            out.append("на диске %s свободно %.0f ГБ, нужно %.0f ГБ" % (root, free_gb(v), need))
    if key == "models_dir" and plan and plan["disk_models_gb"]:
        need = plan["disk_models_gb"] + 2
        if os.path.isdir(root) and free_gb(v) < need:
            out.append("на диске %s свободно %.0f ГБ, нужно около %.0f ГБ" % (root, free_gb(v), need))
    if key == "data_dir" and plan and "video" in plan["features"]:
        if os.path.isdir(root) and free_gb(v) < 10:
            out.append("ролики весят по 20–60 МБ — на диске %s мало места" % root)
    return out


# ---------------------------------------------------------------- план

def build_plan(opts, hwd):
    """opts: tier, features(set), engines(set), install_dir, models_dir, data_dir,
    comfy_dir (существующий или None), hf_token, tg_token. Возвращает план (dict)."""
    tier = hwmod.tier_by_id(opts.get("tier")) or hwmod.TIERS[0]
    feats, engs, notes = normalize_selection({"tier": tier["id"], "features": opts.get("features"),
                                              "engines": opts.get("engines")}, hwd)
    install_dir = os.path.normpath(opts["install_dir"])
    models_dir = os.path.normpath(opts["models_dir"])
    data_dir = os.path.normpath(opts["data_dir"])
    backend = hwd.get("llama_backend") or "cpu"
    vram = hwd.get("vram_gb") or 0

    existing_comfy = (opts.get("comfy_dir") or "").strip().strip('"')
    if existing_comfy:
        existing_comfy = os.path.normpath(existing_comfy)
        if not (os.path.isfile(os.path.join(existing_comfy, "ComfyUI", "main.py")) and
                os.path.isfile(os.path.join(existing_comfy, "python_embeded", "python.exe"))):
            raise ValueError("В папке %s нет ComfyUI portable (ожидал ComfyUI\\main.py и python_embeded\\python.exe)"
                             % existing_comfy)
    comfy_dir = existing_comfy or os.path.join(models_dir, "ComfyUI", "ComfyUI_windows_portable")

    order = []          # id файлов в порядке установки

    def add(iid):
        if iid not in order:
            order.append(iid)

    add("uv")
    if "voice" in feats and "telegram" in feats:
        add("ffmpeg")
    add("llama_" + backend)
    if len(catalog.LLAMA_BACKENDS[backend]) > 1:
        add("llama_" + backend + "-cudart")
    add("llm_fast")
    if tier.get("brain") == "35b":
        add("llm_brain")
    if "vision" in feats:
        add("vlm_%s" % tier["vlm"])
        add("vlm_%s_mmproj" % tier["vlm"])
    if "image" in feats:
        if not existing_comfy:
            add("comfy_" + (hwd.get("comfy_variant") or "nvidia"))
        for eid in engs:
            for iid in catalog.ENGINE_ITEMS[eid]:
                add(iid)
    if "video" in feats:
        for iid in VIDEO_NODES + VIDEO_ITEMS:
            add(iid)

    items = {}
    for iid in order:
        it = catalog.item(iid)
        it["dest_path"] = dest_path(it, install_dir, models_dir, comfy_dir)
        it["final_path"] = final_path(it, install_dir, models_dir, comfy_dir)
        items[iid] = it

    dl = sum(it["size"] for it in items.values())
    disk_models = 0.0
    disk_install = INSTALL_RESERVE_GB
    for it in items.values():
        if it["kind"] in ("zip", "7z"):          # архив + распакованное (архив после распаковки удаляется)
            need = it["size"] / GB + (it.get("disk_gb") or 0)
        else:
            need = it["size"] / GB
        if it["dest"].startswith("tools/"):
            disk_install += need
        else:
            disk_models += need
    by_feature = {"agent": 0, "vision": 0, "image": 0, "video": 0, "voice": 0, "telegram": 0}
    for it in items.values():
        iid = it["id"]
        if iid == "uv" or iid.startswith("llama_") or iid in ("llm_fast", "llm_brain"):
            by_feature["agent"] += it["size"]
        elif iid.startswith("vlm_"):
            by_feature["vision"] += it["size"]
        elif iid == "ffmpeg":
            by_feature["voice"] += it["size"]
        elif iid in VIDEO_ITEMS or iid in VIDEO_NODES:
            by_feature["video"] += it["size"]
        else:                       # ComfyUI portable и все модели картинок (включая общий текст-энкодер)
            by_feature["image"] += it["size"]

    steps = [
        {"id": "tools", "title": "Инструменты установщика", "items": [i for i in order if items[i]["dest"].startswith("tools/")]},
        {"id": "app", "title": "Файлы Clone Code", "items": []},
        {"id": "config", "title": "Настройка (config.json)", "items": []},
        {"id": "python", "title": "Python %s и зависимости" % catalog.PYTHON_VERSION, "items": []},
        {"id": "llama", "title": "Движок языковых моделей (llama.cpp)", "items": [i for i in order if i.startswith("llama_")]},
        {"id": "llm", "title": "Языковые модели агента", "items": [i for i in order if i in ("llm_fast", "llm_brain")]},
        {"id": "vlm", "title": "Модель зрения", "items": [i for i in order if i.startswith("vlm_")]},
        {"id": "comfy", "title": "ComfyUI", "items": [i for i in order if items[i]["dest"] == "comfy"]},
        {"id": "nodes", "title": "Ноды ComfyUI для видео", "items": [i for i in order if i in VIDEO_NODES]},
        {"id": "models_image", "title": "Модели картинок", "items": [i for i in order if items[i].get("engine") and not i.startswith("wan_")]},
        {"id": "models_video", "title": "Модели видео", "items": [i for i in order if i in VIDEO_ITEMS]},
        {"id": "shortcuts", "title": "Ярлыки", "items": []},
    ]
    steps = [s for s in steps if s["items"] or s["id"] in ("python", "app", "config", "shortcuts")]

    plan = {
        "tier": tier, "features": feats, "engines": engs, "notes": notes,
        "install_dir": install_dir, "models_dir": models_dir, "data_dir": data_dir,
        "comfy_dir": comfy_dir, "comfy_existing": bool(existing_comfy),
        "llama_backend": backend, "items": items, "order": order, "steps": steps,
        "download_gb": dl / GB, "disk_models_gb": disk_models * 1.05, "disk_install_gb": disk_install,
        "download_by_feature": {k: v / GB for k, v in by_feature.items()},
        "need_nodes_pip": "video" in feats,
        "ngl": 999 if vram >= (3 if tier["id"] == "lite" else 6) else 0,
        "hf_token": (opts.get("hf_token") or "").strip(),
        "tg_token": (opts.get("tg_token") or "").strip(),
    }
    return plan


def dest_path(it, install_dir, models_dir, comfy_dir):
    d = it["dest"]
    if d.startswith("tools/"):
        return os.path.join(install_dir, "tools", d.split("/", 1)[1])
    if d == "llama":
        return os.path.join(models_dir, "llama.cpp")
    if d == "llm":
        return os.path.join(models_dir, "llm")
    if d == "vlm":
        return os.path.join(models_dir, "vlm")
    if d == "comfy":
        return os.path.join(models_dir, "ComfyUI")
    if d.startswith("comfy_models/"):
        return os.path.join(comfy_dir, "ComfyUI", "models", d.split("/", 1)[1])
    if d.startswith("comfy_node:"):
        return os.path.join(comfy_dir, "ComfyUI", "custom_nodes", d.split(":", 1)[1])
    raise ValueError("неизвестный dest: %s" % d)


def final_path(it, install_dir, models_dir, comfy_dir):
    """Готовый файл (для file) или папка (для zip/7z)."""
    if it["kind"] == "file":
        name = it.get("save_as")
        if not name:
            name = it["path"] if it["src"] == "hf" else it["asset"]
            name = os.path.basename(name)
        return os.path.join(dest_path(it, install_dir, models_dir, comfy_dir), name)
    return dest_path(it, install_dir, models_dir, comfy_dir)


# ---------------------------------------------------------------- config.json

def make_config(plan):
    """config.json для свежей установки (все пути абсолютные)."""
    m, c, i = plan["models_dir"], plan["comfy_dir"], plan["install_dir"]
    tier = plan["tier"]
    llm = plan["items"]["llm_fast"]["final_path"]
    brain = plan["items"]["llm_brain"]["final_path"] if "llm_brain" in plan["items"] else llm
    vlm_model = plan["items"]["vlm_%s" % tier["vlm"]]["final_path"] if "vision" in plan["features"] else ""
    vlm_mm = plan["items"]["vlm_%s_mmproj" % tier["vlm"]]["final_path"] if "vision" in plan["features"] else ""
    ckpt = ""
    for eid in ("animagine", "noobai"):
        if eid in plan["engines"]:
            ckpt = os.path.basename(plan["items"][catalog.ENGINE_ITEMS[eid][0]]["final_path"])
            break
    ff = plan["items"].get("ffmpeg")
    feats = {f: (f in plan["features"]) for f in FEATURE_BY_ID}
    return {
        "llama_server": os.path.join(m, "llama.cpp", "llama-server.exe"),
        "brain_model": brain,
        "vlm_model": vlm_model,
        "vlm_mmproj": vlm_mm,
        "brain_port": 8900, "vlm_port": 8901,
        "fast_model": llm, "fast_port": 8902, "fast_ctx": 16384,
        "n_ctx": tier["n_ctx"], "ngl": plan["ngl"], "brain_cpu_moe": tier["cpu_moe"],
        "comfy": "http://127.0.0.1:8188",
        "comfy_output": os.path.join(c, "ComfyUI", "output"),
        "comfy_input": os.path.join(c, "ComfyUI", "input"),
        "video_output": os.path.join(c, "ComfyUI", "output", "video"),
        "python_embeded": os.path.join(c, "python_embeded", "python.exe"),
        "make_video_py": os.path.join(i, "vendor", "make_video.py"),
        "image_checkpoint": ckpt,
        "telegram_token": plan.get("tg_token") or "",
        "owner_id": 0,
        "workdir": plan["data_dir"],
        "idle_kill_minutes": 90,
        "telegram_public": False,
        "max_iterations": 90,
        "projects": {"main": {"path": plan["data_dir"]}},
        "active_project": "main",
        "model_mode": "auto",
        "custom_models": {},
        "comfy_python": os.path.join(c, "python_embeded", "python.exe"),
        "comfy_dir": c,
        "comfy_start_timeout": 240,
        "gen_free_vram": True,
        "telegram_proxy": "",
        "ffmpeg": (os.path.join(ff["dest_path"], "bin", "ffmpeg.exe") if ff else ""),
        "features": feats,
        "installed": {"version": catalog.APP_VERSION, "tier": tier["id"], "setup": tier["name"],
                      "llama_backend": plan["llama_backend"],
                      "date": __import__("time").strftime("%Y-%m-%d")},
    }


def merge_config(existing, fresh):
    """Повторный запуск поверх старой установки: пути и функции — из нового плана,
    личные настройки (токены, проекты, режимы) — из существующего config.json."""
    out = dict(fresh)
    for k in ("telegram_token", "owner_id", "telegram_public", "telegram_proxy", "idle_kill_minutes",
              "max_iterations", "projects", "active_project", "model_mode", "custom_models", "autonomy"):
        if k in existing:
            out[k] = existing[k]
    return out
