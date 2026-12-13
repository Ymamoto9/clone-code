# -*- coding: utf-8 -*-
"""Логика установщика (без GUI и без сети): отмеченные модели -> список файлов -> план -> config.json.

Пользователь может применить готовый набор по статистике железа или вручную ставить галочки на моделях из «веток».
Модель, которая не влезает в память (ОЗУ/VRAM) на данном железе, заблокирована (model_status).
Используется мастером installer.py, консольными режимами (--plan/--unattended) и тестами.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import catalog  # noqa: E402
import models  # noqa: E402
from klod import hardware as hwmod  # noqa: E402

GB = 1024 ** 3

# ---------------------------------------------------------------- функции (флаги в config.json)

FEATURES = [
    {"id": "agent", "icon": "🤖", "name": "Агент — чат, код, файлы, память, проекты"},
    {"id": "vision", "icon": "👁", "name": "Зрение"},
    {"id": "image", "icon": "🎨", "name": "Студия — генерация и обработка фото"},
    {"id": "video", "icon": "🎬", "name": "Видео по кадру"},
    {"id": "voice", "icon": "🎤", "name": "Голосовой ввод"},
    {"id": "telegram", "icon": "✈️", "name": "Telegram-бот"},
]
FEATURE_BY_ID = {f["id"]: f for f in FEATURES}
EXTRA_IDS = ("voice", "telegram")            # функции без больших моделей
FEATURE_NAMES_RU = {"agent": "агент", "vision": "зрение", "image": "картинки", "video": "видео", "voice": "голос", "telegram": "Telegram"}

VIDEO_ITEMS = models.MODEL_BY_ID["wan22_i2v"]["items"]
VIDEO_NODES = models.MODEL_BY_ID["wan22_i2v"]["nodes"]

# Что копируется из репозитория в папку установки (иначе — только отслеживаемые git файлы)
PAYLOAD_DIRS = ["klod", "web"]
PAYLOAD_FILES = ["klod.py", "requirements.txt", "README.md", "LICENSE", "config.example.json",
                 "prompt_lab/__init__.py", "prompt_lab/prompt_builder.py", "prompt_lab/slider_prompts.json",
                 "icon.ico", "icon.png", "icon_tg.ico", "icon_tg.png", "CloneCode.bat", "CloneCode Telegram.bat",
                 "installer/catalog.py", "installer/catalog.json", "installer/core.py", "installer/models.py",
                 "installer/facts.json", "installer/tasks.py", "installer/bin/7zr.exe"]
PAYLOAD_VENDOR = ["vendor/make_video.py"]

INSTALL_RESERVE_GB = 2.0      # venv + инструменты
PY_HOME_GB = 0.4              # управляемый Python в <папка установки>\tools\python
DISK_MARGIN_GB = 1.0          # запас на диске моделей сверх расчёта

RAM_STEPS = (4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192)


# ---------------------------------------------------------------- железо

def has_discrete(hwd):
    return any(not g.get("virtual") and not g.get("integrated") for g in (hwd.get("gpus") or []))


def vram_gb(hwd):
    return (hwd.get("vram_gb") or 0) if has_discrete(hwd) else 0.0


def _gb(v):
    return "%s" % hwmod._fmt(round(v, 1))


# ---------------------------------------------------------------- подходит ли модель железу

def llm_ram_need(size_gb, hwd):
    """Сколько нужно ОЗУ (ГБ, округлённое), чтобы языковая модель просто загрузилась.
    Без дискретной карты вся модель в ОЗУ (+2 ГБ на систему); с картой часть весов живёт в VRAM."""
    disc = has_discrete(hwd)
    x = 1.25 * size_gb - (0.8 * vram_gb(hwd) if disc else 0.0) + (0.0 if disc else 2.0)
    for r in RAM_STEPS:
        if x <= r:
            return max(r, 8 if size_gb > 1.5 else 4)
    return 256


def _low_ram_msg(need, hwd):
    return "нужно от %d ГБ ОЗУ (у вас %s)" % (need, hwmod._fmt(hwd.get("ram_gb_round") or 0))


def model_status(mid, hwd):
    """('ok'|'warn'|'blocked', пояснение) — можно ли ставить модель на этом железе.
    blocked — серая и некликабельная; warn — кликабельна, но с предупреждением."""
    m = models.MODEL_BY_ID[mid]
    ram = hwd.get("ram_gb_round") or 0
    disc = has_discrete(hwd)
    vram = vram_gb(hwd)
    size = models.model(mid)["size"] / GB
    if m["kind"] == "llm":
        need = llm_ram_need(size, hwd)
        if ram < need:
            return "blocked", _low_ram_msg(need, hwd)
        if not disc and size >= 8:
            return "warn", "без видеокарты считает процессор — очень медленно"
        if not disc and size >= 3:
            return "warn", "без видеокарты считает процессор — медленно"
        if not disc:
            return "ok", ""
        if vram < size * 0.5 and size >= 8:
            if m.get("moe"):
                return "warn", "эксперты в ОЗУ, остальное в видеокарте — скорость средняя"
            return "warn", "часть модели живёт в ОЗУ — медленнее"
        return "ok", ""
    if m["kind"] == "vlm":
        need = m.get("ram_min", 4)
        if ram < need:
            return "blocked", _low_ram_msg(need, hwd)
        if not disc:
            return "warn", "модель зрения считает процессор — ответ через 20–60 секунд"
        if m.get("vram_rec") and vram < m["vram_rec"]:
            return "warn", "на %d ГБ VRAM будет быстрее (у вас %s)" % (m["vram_rec"], _gb(vram))
        return "ok", ""
    if m["kind"] == "image":
        vmin, vrec, rmin = m.get("vram_min", 0), m.get("vram_rec", 0), m.get("ram_min", 0)
        cpu_ok = m.get("cpu_ok", False)
        if rmin and ram < rmin and vram < 24:
            return "blocked", _low_ram_msg(rmin, hwd)
        if not disc and cpu_ok and ram < 8:
            return "blocked", _low_ram_msg(8, hwd)
        if vmin and vram < vmin:
            if not disc:
                if cpu_ok:
                    return "warn", "без видеокарты считает процессор — 10–30 минут на картинку"
                return "blocked", "нужна видеокарта от %d ГБ VRAM" % vmin
            if cpu_ok:
                return "warn", "на %s ГБ VRAM режим экономии — медленнее" % _gb(vram)
            return "blocked", "нужно от %d ГБ VRAM (у вас %s)" % (vmin, _gb(vram))
        if vrec and vram < vrec and disc:
            return "warn", "на %s ГБ VRAM медленнее, чем на %d ГБ" % (_gb(vram), vrec)
        if not disc and cpu_ok:
            return "warn", "без видеокарты — только процессор, 10–30 минут на картинку"
        return "ok", ""
    if m["kind"] == "video":
        vmin = m.get("vram_min", 8)
        if not disc:
            return "blocked", "нужна дискретная видеокарта от %d ГБ VRAM" % vmin
        if vram < vmin:
            return "blocked", "нужно от %d ГБ VRAM (у вас %s)" % (vmin, _gb(vram))
        if ram < m.get("ram_min", 24):
            return "blocked", _low_ram_msg(m.get("ram_min", 24), hwd)
        if ram < 32 or vram < 12:
            return "warn", "на вашей конфигурации один ролик считается 40–60 минут"
        return "ok", ""
    return "ok", ""


def model_req(mid, hwd):
    """Короткая строка требований модели — для карточки в мастере."""
    m = models.MODEL_BY_ID[mid]
    if m["kind"] == "llm":
        return "ОЗУ от %d ГБ" % llm_ram_need(models.model(mid)["size"] / GB, hwd)
    parts = []
    if m.get("vram_min"):
        parts.append("VRAM от %d ГБ" % m["vram_min"])
    if m.get("ram_min"):
        parts.append("ОЗУ от %d ГБ" % m["ram_min"])
    return " · ".join(parts) or ("ОЗУ от 4 ГБ" if m["kind"] == "vlm" else "любое железо")


def normalize_selection(sel, hwd):
    """Довести выбор до непротиворечивого: убрать заблокированное, подставить обязательное.
    sel = {"models": set, "features": set(voice, telegram)}. Возвращает (models, features, notes)."""
    chosen = {x for x in (sel.get("models") or set()) if x in models.MODEL_BY_ID}
    feats = {x for x in (sel.get("features") or set()) if x in EXTRA_IDS}
    notes = []
    for mid in sorted(chosen):
        st, why = model_status(mid, hwd)
        if st == "blocked":
            notes.append("%s недоступна: %s" % (models.MODEL_BY_ID[mid]["name"], why))
    chosen = {mid for mid in chosen if model_status(mid, hwd)[0] != "blocked"}
    # база обязательна: хоть одна языковая модель
    if not any(models.MODEL_BY_ID[x]["kind"] == "llm" for x in chosen):
        for mid in ("qwen3_4b", "lfm3_17b", "gemma4_e2b", "nemotron_e2b", "nanbeige43_3b"):
            if model_status(mid, hwd)[0] != "blocked":
                chosen.add(mid)
                notes.append("Без языковой модели агент не работает — добавил «%s»." % models.MODEL_BY_ID[mid]["name"])
                break
    # видео в интерфейсе живёт во вкладке картинок — подкладываем первую подходящую модель картинок
    if (any(models.MODEL_BY_ID[x]["kind"] == "video" for x in chosen)
            and not any(models.MODEL_BY_ID[x]["kind"] == "image" for x in chosen)):
        for mid in ("animagine", "noobai", "juggernaut", "sdxl"):
            if model_status(mid, hwd)[0] != "blocked":
                chosen.add(mid)
                notes.append("Для видео нужна модель картинок — добавил «%s»." % models.MODEL_BY_ID[mid]["name"])
                break
    return chosen, feats, notes


def model_names(msel):
    """Имена выбранных моделей в порядке каталога (для логов и итогов)."""
    order_m = [m["id"] for m in models.MODELS]
    return [models.MODEL_BY_ID[x]["name"] for x in sorted(msel, key=lambda k: order_m.index(k) if k in order_m else 999)]


def selection_features(msel, feats):
    """Полный набор флагов функций config.json по выбранным моделям и доп. функциям."""
    kinds = {models.MODEL_BY_ID[x]["kind"] for x in msel}
    out = {"agent": True, "vision": "vlm" in kinds, "image": "image" in kinds, "video": "video" in kinds,
           "voice": "voice" in feats, "telegram": "telegram" in feats}
    return {k for k, v in out.items() if v}


def default_selection(hwd):
    """Что отмечено при первом открытии страницы выбора: по железу, без лишних гигабайтов.
    Быстрая модель — всегда (иначе агента нет); мозг — только с дискретной видеокартой;
    зрение и картинки — только если для них нет предупреждений (на процессоре их не подкладываем)."""
    msel = set()
    for mid in ("qwen3_4b", "lfm3_17b", "gemma4_e2b", "nemotron_e2b", "nanbeige43_3b"):
        if model_status(mid, hwd)[0] != "blocked":
            msel.add(mid)
            break
    if has_discrete(hwd) and model_status("qwen36_35b", hwd)[0] != "blocked":
        msel.add("qwen36_35b")
    for mid in ("vlm_3b", "animagine"):
        if model_status(mid, hwd)[0] == "ok":
            msel.add(mid)
    return msel, {"voice"}


# ---------------------------------------------------------------- готовые наборы

HARDWARE_SURVEY = {
    "url": "https://store.steampowered.com/hwsurvey/Steam-Hardware-Software-Survey-Welcome-to-Steam",
    "month": "ноябрь 2026",
    "note": "Steam: 16 ГБ ОЗУ — 41,39%, 32 ГБ — 37,38%; 8 ГБ VRAM — 35,01%; 8 ядер — 29,00%. Это статистика игроков, не всех ПК.",
}
SETUPS = [
    {"id": "minimum", "name": "Минимум: простой чат", "req": "4 ГБ ОЗУ · без видеокарты",
     "desc": "Только короткие ответы LFM3-1.7B. Агентские задачи, картинки и видео не обещаем.",
     "models": {"lfm3_17b"}, "features": set()},
    {"id": "office", "name": "Файлы и чат", "req": "8+ ГБ ОЗУ · без видеокарты",
     "desc": "Qwen3-4B для заметок, простых файловых задач и порядка на ПК. Работает на процессоре.",
     "models": {"qwen3_4b"}, "features": {"voice"}},
    {"id": "mainstream", "name": "Массовый ПК · 16/6–8", "req": "16 ГБ ОЗУ · 6–8 ГБ VRAM",
     "desc": "Чат, зрение и Animagine. Готовые решения, редактор, съёмка и обучение входят; большой мозг и видео не скачиваются.",
     "models": {"qwen3_4b", "vlm_3b", "animagine"}, "features": {"voice"}},
    {"id": "creator", "name": "Творчество · 32/8–12", "req": "32 ГБ ОЗУ · 8–12 ГБ VRAM",
     "desc": "Мозг 35B-A3B, зрение, Ideogram для готовых решений и ИИ-правки, Juggernaut и Wan-видео. На 8 ГБ VRAM часть задач медленная.",
     "models": {"qwen3_4b", "qwen36_35b", "vlm_3b", "juggernaut", "ideogram", "wan22_i2v"}, "features": {"voice"}},
    {"id": "studio", "name": "Студия · 64/16+", "req": "64 ГБ ОЗУ · 16+ ГБ VRAM",
     "desc": "Qwen4-35B, точное зрение, Ideogram, FLUX и видео для регулярной тяжёлой работы.",
     "models": {"qwen3_4b", "qwen4_35b", "vlm_7b", "ideogram", "flux_dev", "wan22_i2v"}, "features": {"voice"}},
]
SETUP_BY_ID = {s["id"]: s for s in SETUPS}


def unsupported_reason(hwd):
    ram = hwd.get("ram_gb_round") or 0
    osinfo = hwd.get("os") or {}
    if osinfo.get("ok") is False:
        return "Нужна 64-разрядная Windows 10/11. На этой системе Clone Code не установится."
    if ram < 4:
        return "Обновите компьютер: меньше 4 ГБ ОЗУ не хватит даже на самую маленькую поддерживаемую модель и Windows."
    cpu = (hwd.get("cpu") or {}).get("name") or ""
    if hwmod.cpu_score(cpu) == 0.5 and ram < 8:
        return "Этот Pentium/Celeron/Atom с малым объёмом ОЗУ не потянет Clone Code. Нужен более новый ПК с 8–16 ГБ ОЗУ; для картинок — видеокарта."
    return ""


def setup_status(setup_id, hwd):
    setup = SETUP_BY_ID[setup_id]
    blocked = [(mid, model_status(mid, hwd)[1]) for mid in sorted(setup["models"])
               if model_status(mid, hwd)[0] == "blocked"]
    needs_gpu = any(models.MODEL_BY_ID[mid]["kind"] in ("image", "video") for mid in setup["models"])
    if needs_gpu and not has_discrete(hwd):
        blocked.append(("gpu", "нужна дискретная видеокарта; без неё этот набор не рекомендуем"))
    return {"available": not blocked and not unsupported_reason(hwd), "blocked": blocked,
            "models_gb": sum(models.model(mid)["size"] for mid in setup["models"]) / GB}


def recommended_setup(hwd):
    for setup in reversed(SETUPS):
        if setup_status(setup["id"], hwd)["available"]:
            return setup["id"]
    return ""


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
    home_root = os.path.join(os.path.expanduser("~"), "CloneCode")
    data_dir = home_root if free_gb(home_root) >= 30 else os.path.join(root, "data")   # системный диск тесный — данные рядом с программой
    return {"install_dir": root, "models_dir": os.path.join(root, "models"), "data_dir": data_dir}


def normalize_dir(key, value):
    """Добавить понятную подпапку, если пользователь выбрал сам корень диска."""
    v = (value or "").strip().strip('"')
    if not v or not os.path.isabs(v):
        return v
    path = os.path.normpath(v)
    root = os.path.splitdrive(os.path.abspath(path))[0] + os.sep
    if os.path.abspath(path).rstrip("\\/") == root.rstrip("\\/"):
        subdir = {"models_dir": os.path.join("CloneCode", "models"),
                  "data_dir": os.path.join("CloneCode", "data")}.get(key, "CloneCode")
        return os.path.normpath(os.path.join(root, subdir))
    return path


def drive_of(path):
    p = os.path.normpath(os.path.abspath(path))
    return p[:3] if os.name == "nt" and len(p) >= 3 and p[1] == ":" else os.path.splitdrive(p)[0] or "/"


def free_gb(path):
    import shutil
    try:
        return shutil.disk_usage(drive_of(path)).free / GB
    except OSError:
        return 0.0


def py_home_dir(install_dir=None):
    return os.path.join(install_dir or default_paths({})["install_dir"], "tools", "python")


# ---------------------------------------------------------------- план

def runtime_params(brain_id, hwd, fast_id=None):
    """Параметры запуска мозга под железо: контекст, выгрузка слоёв, MoE-эксперты на CPU."""
    brain = models.MODEL_BY_ID[brain_id]
    small = brain["role"] == "fast"
    vram = vram_gb(hwd)
    cpu_moe = bool(brain.get("moe")) and vram < 32
    if small:
        n_ctx = 16384
    elif vram >= 32 and not cpu_moe:
        n_ctx = 65536
    else:
        n_ctx = 32768
    ngl = 999 if vram >= (3 if small else 6) else 0
    fast_size = models.model(fast_id)["size"] / GB if fast_id else 0
    return {"n_ctx": n_ctx, "ngl": ngl, "cpu_moe": cpu_moe, "fast_ctx": 16384 if fast_size <= 3.2 else 8192}


def build_plan(opts, hwd):
    """opts: models(set id), features(set: voice, telegram), install_dir, models_dir, data_dir,
    comfy_dir (существующий или None), hf_token, tg_token. Возвращает план (dict)."""
    unsupported = unsupported_reason(hwd)
    if unsupported:
        raise ValueError(unsupported)
    local = opts.get("local_only") is True
    if local:
        msel, feats, notes = set(), set(), []
    else:
        msel, feats, notes = normalize_selection(opts, hwd)
    if not local and not any(models.MODEL_BY_ID[x]["kind"] == "llm" for x in msel):
        raise ValueError(unsupported_reason(hwd) or "Ни одна языковая модель не помещается в память этого ПК.")
    features = set() if local else selection_features(msel, feats)
    install_dir = normalize_dir("install_dir", opts["install_dir"])
    models_dir = normalize_dir("models_dir", opts["models_dir"])
    data_dir = normalize_dir("data_dir", opts["data_dir"])
    backend = hwd.get("llama_backend") or "cpu"

    existing_comfy = "" if local else (opts.get("comfy_dir") or "").strip().strip('"')
    if existing_comfy:
        existing_comfy = os.path.normpath(existing_comfy)
        if not (os.path.isfile(os.path.join(existing_comfy, "ComfyUI", "main.py")) and
                os.path.isfile(os.path.join(existing_comfy, "python_embeded", "python.exe"))):
            raise ValueError("В папке %s нет ComfyUI portable (ожидал ComfyUI\\main.py и python_embeded\\python.exe)"
                             % existing_comfy)
    comfy_dir = existing_comfy or os.path.join(models_dir, "ComfyUI", "ComfyUI_windows_portable")

    order_m = [m["id"] for m in models.MODELS]                      # стабильный порядок каталога
    by_kind = lambda kind: sorted([x for x in msel if models.MODEL_BY_ID[x]["kind"] == kind], key=order_m.index)  # noqa: E731
    llms, vlms, imgs, vids = by_kind("llm"), by_kind("vlm"), by_kind("image"), by_kind("video")

    def sz(mid):
        return models.model(mid)["size"]

    brains = [x for x in llms if models.MODEL_BY_ID[x]["role"] == "brain"] or llms
    brain_id = max(brains, key=sz, default=None)
    fasts = [x for x in llms if models.MODEL_BY_ID[x]["role"] == "fast" and x != brain_id]
    if "qwen3_4b" in fasts:                       # проверенный роутер — приоритет, если отмечен
        fast_id = "qwen3_4b"
    elif fasts:
        fast_id = min(fasts, key=sz)
    else:
        fast_id = brain_id if brain_id in fasts + [x for x in llms if x == brain_id] and models.MODEL_BY_ID[brain_id]["role"] == "fast" else None
    custom_ids = [x for x in llms if x not in (brain_id, fast_id)]
    rt = runtime_params(brain_id or "qwen3_4b", hwd, fast_id)

    order = []          # id файлов в порядке установки

    def add(iid):
        if iid not in order:
            order.append(iid)

    add("uv")
    if "voice" in features and "telegram" in features:
        add("ffmpeg")
    if llms:
        add("llama_" + backend)
        if len(catalog.LLAMA_BACKENDS[backend]) > 1:
            add("llama_" + backend + "-cudart")
    for mid in ([brain_id] if brain_id else []) + ([fast_id] if fast_id and fast_id != brain_id else []) + custom_ids:
        for iid in models.MODEL_BY_ID[mid]["items"]:
            add(iid)
    for mid in vlms:
        for iid in models.MODEL_BY_ID[mid]["items"]:
            add(iid)
    if imgs or vids:
        if not existing_comfy:
            add("comfy_" + (hwd.get("comfy_variant") or "nvidia"))
        for mid in imgs + vids:
            for iid in models.MODEL_BY_ID[mid].get("nodes", []) + models.MODEL_BY_ID[mid]["items"]:
                add(iid)

    items = {}
    for iid in order:
        it = catalog.item(iid)
        it["dest_path"] = dest_path(it, install_dir, models_dir, comfy_dir)
        it["final_path"] = final_path(it, install_dir, models_dir, comfy_dir)
        items[iid] = it

    def need_gb(it):                     # место на диске: архив + распакованное, пока архив не удалён
        return it["size"] / GB + ((it.get("disk_gb") or 0) if it["kind"] in ("zip", "7z") else 0)

    dl = sum(it["size"] for it in items.values())
    disk_models = sum(need_gb(it) for it in items.values() if not it["dest"].startswith("tools/"))
    disk_tools = sum(need_gb(it) for it in items.values() if it["dest"].startswith("tools/"))

    by_model, seen = {}, set()            # общий файл (текст-энкодер) считается один раз — в первой модели
    for mid in sorted(msel, key=order_m.index):
        tot = 0
        for iid in models.MODEL_BY_ID[mid].get("nodes", []) + models.MODEL_BY_ID[mid]["items"]:
            if iid in items and iid not in seen:
                seen.add(iid)
                tot += items[iid]["size"]
        by_model[mid] = tot / GB
    base_gb = sum(items[i]["size"] for i in order if i == "uv" or i.startswith("llama_")) / GB
    comfy_gb = sum(items[i]["size"] for i in order if i.startswith("comfy_")) / GB
    ff = items.get("ffmpeg")
    by_feature = {"agent": base_gb + sum(by_model[m] for m in llms),
                  "vision": sum(by_model[m] for m in vlms),
                  "image": sum(by_model[m] for m in imgs) + (comfy_gb if imgs else 0.0),
                  "video": sum(by_model[m] for m in vids) + (comfy_gb if vids and not imgs else 0.0),
                  "voice": (ff["size"] / GB if ff else 0.0), "telegram": 0.0}

    steps = [
        {"id": "tools", "title": "Инструменты установщика", "items": [i for i in order if items[i]["dest"].startswith("tools/")]},
        {"id": "app", "title": "Файлы Clone Code", "items": []},
        {"id": "config", "title": "Настройка (config.json)", "items": []},
        {"id": "python", "title": "Python %s и зависимости" % catalog.PYTHON_VERSION, "items": []},
        {"id": "llama", "title": "Движок языковых моделей (llama.cpp)", "items": [i for i in order if i.startswith("llama_")]},
        {"id": "llm", "title": "Языковые модели", "items": [i for i in order if i in seen and any(i in models.MODEL_BY_ID[m]["items"] for m in llms)]},
        {"id": "vlm", "title": "Модели зрения", "items": [i for i in order if i in seen and any(i in models.MODEL_BY_ID[m]["items"] for m in vlms)]},
        {"id": "comfy", "title": "ComfyUI", "items": [i for i in order if items[i]["dest"] == "comfy"]},
        {"id": "nodes", "title": "Ноды ComfyUI для видео", "items": [i for i in order if i in VIDEO_NODES]},
        {"id": "models_image", "title": "Модели картинок", "items": [i for i in order if items[i].get("engine") and i not in VIDEO_ITEMS]},
        {"id": "models_video", "title": "Модели видео", "items": [i for i in order if i in VIDEO_ITEMS]},
        {"id": "shortcuts", "title": "Ярлыки", "items": []},
    ]
    steps = [s for s in steps if s["items"] or s["id"] in ("python", "app", "config", "shortcuts")]

    plan = {
        "models": msel, "features": features, "extras": feats, "notes": notes,
        "brain": brain_id, "fast": fast_id, "custom": custom_ids, "runtime": rt,
        "install_dir": install_dir, "models_dir": models_dir, "data_dir": data_dir,
        "comfy_dir": comfy_dir, "comfy_existing": bool(existing_comfy),
        "llama_backend": backend, "items": items, "order": order, "steps": steps,
        "download_gb": dl / GB, "disk_models_gb": disk_models * 1.05, "disk_install_gb": INSTALL_RESERVE_GB + disk_tools,
        "download_by_model": by_model, "download_by_feature": by_feature,
        "need_nodes_pip": bool(vids),
        "gated": any(items[i].get("gated") for i in order),
        "hf_token": "" if local else (opts.get("hf_token") or "").strip(),
        "tg_token": "" if local else (opts.get("tg_token") or "").strip(),
    }
    return plan


def disk_fit(plan):
    """Суммарные требования по каждому диску; Python живёт внутри папки установки."""
    fm = free_gb(plan["models_dir"])
    fp = free_gb(plan["install_dir"])
    py_home = py_home_dir(plan["install_dir"])
    fpv = free_gb(py_home)
    dm, dp, dv = drive_of(plan["models_dir"]), drive_of(plan["install_dir"]), drive_of(py_home)
    need_m = plan["disk_models_gb"] + DISK_MARGIN_GB
    need_p = plan["disk_install_gb"] + PY_HOME_GB
    needs = {dm.upper(): need_m, dp.upper(): need_p}
    if dp.upper() == dm.upper():
        needs[dp.upper()] += need_m
    if dv.upper() not in needs:
        needs[dv.upper()] = PY_HOME_GB
    free = {dm.upper(): fm, dp.upper(): fp, dv.upper(): fpv}
    ok_models = free[dm.upper()] >= needs[dm.upper()]
    ok_program = free[dp.upper()] >= needs[dp.upper()]
    ok_py = free[dv.upper()] >= needs[dv.upper()]
    return {"models_gb": plan["disk_models_gb"], "need_models_gb": need_m, "program_gb": need_p, "py_gb": PY_HOME_GB,
            "free_models": fm, "free_program": fp, "free_py": fpv,
            "drive_models": dm, "drive_program": dp, "drive_py": dv,
            "ok_models": ok_models, "ok_program": ok_program, "ok_py": ok_py,
            "fits": bool(ok_models and ok_program and ok_py),
            "missing_gb": sum(max(0.0, needs[d] - free[d]) for d in needs),
            "total_gb": sum(needs.values())}


def path_problems(key, value, plan=None):
    """Список ошибок пути (пусто = можно). key: install_dir | models_dir | data_dir."""
    v = normalize_dir(key, value)
    out = []
    if not v:
        return ["укажите папку"]
    if not os.path.isabs(v):
        out.append("нужен полный путь (например D:\\CloneCode)")
    if any(ch in v for ch in '*?"<>|'):
        out.append("в пути есть недопустимые символы")
    root = os.path.splitdrive(os.path.abspath(v))[0] + os.sep
    if plan is None:
        return out
    fit = disk_fit(plan)
    if key == "install_dir" and not fit["ok_program"]:
        same = fit["drive_program"].upper() == fit["drive_models"].upper()
        need = fit["total_gb"] if same else fit["program_gb"]
        out.append("на диске %s свободно %.0f ГБ, нужно %.0f ГБ" % (fit["drive_program"], fit["free_program"], need))
    if key == "models_dir" and not fit["ok_models"]:
        out.append("на диске %s свободно %.0f ГБ, нужно %.0f ГБ — уберите модели или выберите другой диск" % (
            fit["drive_models"], fit["free_models"], fit["need_models_gb"]))
    if key == "data_dir" and "video" in plan["features"] and free_gb(v) < 10:
        out.append("ролики весят по 20–60 МБ — на диске %s мало места" % root)
    return out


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
    items = plan["items"]
    rt = plan["runtime"]

    def first_path(mid):
        return items[models.MODEL_BY_ID[mid]["items"][0]]["final_path"]

    brain = first_path(plan["brain"]) if plan["brain"] else ""
    fast = first_path(plan["fast"]) if plan["fast"] else ""
    custom = {models.MODEL_BY_ID[mid]["name"]: first_path(mid) for mid in plan["custom"]}
    vlm = [x for x in plan["models"] if models.MODEL_BY_ID[x]["kind"] == "vlm"]
    vlm_model = items[models.MODEL_BY_ID[vlm[0]]["items"][0]]["final_path"] if vlm else ""
    vlm_mm = items[models.MODEL_BY_ID[vlm[0]]["items"][1]]["final_path"] if vlm else ""
    ckpt = ""
    for eid in ("animagine", "noobai", "juggernaut", "sdxl"):
        if eid in plan["models"]:
            ckpt = os.path.basename(items[models.MODEL_BY_ID[eid]["items"][0]]["final_path"])
            break
    ff = items.get("ffmpeg")
    feats = {f: (f in plan["features"]) for f in FEATURE_BY_ID}
    return {
        "llama_server": os.path.join(m, "llama.cpp", "llama-server.exe"),
        "brain_model": brain,
        "vlm_model": vlm_model,
        "vlm_mmproj": vlm_mm,
        "brain_port": 8900, "vlm_port": 8901,
        "fast_model": fast, "fast_port": 8902, "fast_ctx": rt["fast_ctx"],
        "n_ctx": rt["n_ctx"], "ngl": rt["ngl"], "brain_cpu_moe": rt["cpu_moe"],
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
        "custom_models": custom,
        "comfy_python": os.path.join(c, "python_embeded", "python.exe"),
        "comfy_dir": c,
        "comfy_start_timeout": 240,
        "gen_free_vram": True,
        "civitai_api": "https://civitai.red",
        "telegram_proxy": "",
        "ffmpeg": (os.path.join(ff["dest_path"], "bin", "ffmpeg.exe") if ff else ""),
        "features": feats,
        "installed": {"version": catalog.APP_VERSION, "models": sorted(plan["models"]),
                      "brain": models.MODEL_BY_ID[plan["brain"]]["name"] if plan["brain"] else "",
                      "fast": models.MODEL_BY_ID[plan["fast"]]["name"] if plan["fast"] else "",
                      "llama_backend": plan["llama_backend"],
                      "date": __import__("time").strftime("%Y-%m-%d")},
    }


def merge_config(existing, fresh):
    """Повторный запуск поверх старой установки: пути и функции — из нового плана,
    личные настройки (токены, проекты, режимы) — из существующего config.json."""
    if not fresh.get("brain_model") and (existing.get("features") or existing.get("comfy_dir")
                                         or os.path.isfile(existing.get("brain_model") or "")):
        # Обновление локальных инструментов не отключает уже настроенные модели.
        out = dict(existing)
        out["installed"] = dict(existing.get("installed") or {}, version=catalog.APP_VERSION)
        return out
    out = dict(fresh)
    for k in ("telegram_token", "owner_id", "telegram_public", "telegram_proxy", "idle_kill_minutes",
              "max_iterations", "projects", "active_project", "model_mode", "custom_models", "autonomy", "feedback_token", "feedback_chat_id"):
        if k in existing:
            out[k] = existing[k]
    return out
