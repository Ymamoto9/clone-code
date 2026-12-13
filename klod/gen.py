# -*- coding: utf-8 -*-
"""Режим «Генерация» — дружелюбная обёртка над локальным ComfyUI (без агента и без больших LLM).

Что умеет:
  t2i     — картинка по описанию (Ideogram 4.6 · Qwen Image 2.1 · SDXL-аниме Animagine/NoobAI)
  edit    — правка фото по описанию (Ideogram 4.6: правка + референсы + «возврат нетронутого»;
            SDXL img2img — перерисовка в другом стиле)
  color   — цветокоррекция / ретушь без нейросети (Pillow, 1–2 с)
  collage — коллаж из фото с надписями (Pillow; фон можно нарисовать нейросетью)
  video   — видео по стартовому кадру (Wan 2.2 i2v, обкатанный рецепт из PIPELINE/make_video.py)

Графы повторяют официальные шаблоны ComfyUI (user/default/workflows/Ideogram_4.6_*.json) и
E:\\ComfyUI\\PIPELINE\\ideogram46.py / make_video.py. Прогресс — по websocket ComfyUI (/ws).
"""
import base64
import io
import json
import math
import os
import random
import re
import shutil
import socket
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from PIL import Image

from .config import cfg
from . import genimg

LOCK = threading.RLock()
JOBS = {}            # id -> job (dict)
_EDIT_LAYER = None   # Последний слой с маской, только в памяти до следующей правки
PIDS = {}            # prompt_id ComfyUI -> id задачи
ACTIVE = None        # текущая задача (одна за раз)
STARTING = False     # ComfyUI поднимается фоновым потоком
QUEUE_LEN = None     # длина очереди ComfyUI (из событий status)
LAST_FAMILY = [None] # семейство прошлой модели — для выгрузки кэша при смене
LISTENER = [None]    # поток websocket-слушателя
LISTENER_GEN = [0]   # поколение слушателя: старое поколение сдаётся после принудительного перезапуска
CLIENT_ID = "klod_gen_%d" % os.getpid()   # ComfyUI шлёт события ТОЛЬКО сокету с client_id из POST /prompt;
                                          # одинаковый id у двух процессов = «кто позже подключился, тот и получает»


class GenError(Exception):
    """Ошибка с текстом для пользователя."""


# ====================================================================== каталог моделей

IDEOGRAM_FILES = [
    "diffusion_models/ideogram_4.6_int8_convrot.safetensors",
    "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
    "vae/flux2-vae.safetensors",
    "loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors",
]
WAN_FILES = [
    "diffusion_models/Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf",
    "diffusion_models/Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf",
    "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    "vae/wan_2.1_vae_bf16.safetensors",
    "loras/DR34ML4Y_I2V_14B_HIGH_V2.safetensors",
    "loras/DR34ML4Y_I2V_14B_LOW_V2.safetensors",
]
ANIME_NEG = ("lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, fewer digits, "
             "cropped, worst quality, low quality, jpeg artifacts, signature, watermark, blurry, username")

ENGINES = [
    {"id": "ideogram", "name": "Ideogram 4.6", "family": "ideogram", "style": "Фото",
     "desc": "Как настоящая фотография. Понимает русский, умеет печатать надписи и править фото по описанию.",
     "best": "реалистичные люди и природа · надписи на картинке · обработка фото",
     "speed": "20–50 с на картинку (первая после запуска — 2–3 мин: грузится модель)",
     "files": IDEOGRAM_FILES, "caps": ["t2i", "edit"], "negative": False, "magic": True,
     "max_mp": 2.0, "default_mp": 1.0, "multiple": 32, "steps": 12, "cfg": None, "load_text": "Загружаю модель в память — первый раз это 2–3 минуты, потом быстро",
     "prompt_tip": "Пиши как фотограф: кто, что делает, где, свет, ракурс. Текст для надписи — в кавычках и где он должен быть."},
    {"id": "qwen", "name": "Qwen Image 2.1", "family": "qwen", "style": "Фото",
     "desc": "Реалистичные картинки и иллюстрации, хорошо держит детали. Понимает русский.",
     "best": "пейзажи · натюрморты · плакаты · детали",
     "speed": "1–2 мин на картинку (первая — 2–3 мин: грузится модель)",
     "files": ["diffusion_models/qwen_image_2.1_int8_convrot.safetensors",
               "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
               "vae/qwen_image_2.1_vae_bf16.safetensors"],
     "caps": ["t2i"], "negative": True, "magic": False, "max_mp": 1.5, "default_mp": 1.0, "multiple": 8,
     "steps": 25, "cfg": 1.0, "default_negative": "",
     "load_text": "Загружаю модель в память — первый раз это 2–3 минуты, потом быстро",
     "prompt_tip": "Подробное описание одной картинкой: что в центре, что вокруг, свет, стиль."},
    {"id": "animagine", "name": "Animagine XL 4.0", "family": "sdxl", "style": "Аниме",
     "desc": "Японские иллюстрации и аниме-персонажи, чистые линии, яркие цвета.",
     "best": "аниме · манга · рисованные персонажи",
     "speed": "1,5–2 мин на картинку",
     "files": ["checkpoints/animagine-xl-4.0.safetensors"], "ckpt": "animagine-xl-4.0.safetensors",
     "caps": ["t2i", "edit", "img2img"], "negative": True, "magic": False, "max_mp": 1.1, "default_mp": 0.8,
     "multiple": 16, "steps": 28, "cfg": 5.5, "default_negative": ANIME_NEG,
     "load_text": "Загружаю модель — около минуты",
     "prompt_tip": "Можно короткими тегами через запятую (1girl, smile, swing, park, sunset) или обычным текстом."},
    {"id": "noobai", "name": "NoobAI-XL v1.1", "family": "sdxl", "style": "Аниме",
     "desc": "Аниме и арт в разных стилях — знает больше персонажей и техник рисунка.",
     "best": "фан-арт · разные стили · портреты персонажей",
     "speed": "1,5–2 мин на картинку",
     "files": ["checkpoints/NoobAI-XL-v1.1.safetensors"], "ckpt": "NoobAI-XL-v1.1.safetensors",
     "caps": ["t2i", "edit", "img2img"], "negative": True, "magic": False, "max_mp": 1.1, "default_mp": 0.8,
     "multiple": 16, "steps": 28, "cfg": 5.0, "default_negative": ANIME_NEG,
     "load_text": "Загружаю модель — около минуты",
     "prompt_tip": "Можно короткими тегами через запятую (1girl, smile, swing, park, sunset) или обычным текстом.", "adult": True},
    {"id": "juggernaut", "name": "Juggernaut XL v9", "family": "sdxl", "style": "Фото",
     "desc": "Фотореализм: люди, пейзажи и предметы как на настоящем снимке.",
     "best": "фото · портреты · концепты",
     "speed": "1,5–2 мин на картинку",
     "files": ["checkpoints/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"], "ckpt": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
     "caps": ["t2i", "edit", "img2img"], "negative": True, "magic": False, "max_mp": 1.1, "default_mp": 0.8,
     "multiple": 16, "steps": 30, "cfg": 5.5,
     "default_negative": "graphic, text, painting, crayon, graphite, abstract, glitch, deformed, mutated, ugly, disfigured, lowres, bad anatomy, bad hands, extra fingers, watermark, signature",
     "load_text": "Загружаю модель — около минуты",
     "prompt_tip": "Пиши как фотограф: кто, что делает, где, свет, ракурс, объектив."},
    {"id": "sdxl", "name": "SDXL 1.0 base", "family": "sdxl", "style": "Универсальная",
     "desc": "Базовая модель без специализации: нейтральная картинка на любую тему.",
     "best": "эксперименты · нейтральный стиль",
     "speed": "1,5–2 мин на картинку",
     "files": ["checkpoints/sd_xl_base_1.0.safetensors"], "ckpt": "sd_xl_base_1.0.safetensors",
     "caps": ["t2i", "edit", "img2img"], "negative": True, "magic": False, "max_mp": 1.1, "default_mp": 0.8,
     "multiple": 16, "steps": 35, "cfg": 6.0,
     "default_negative": "lowres, bad anatomy, bad hands, extra fingers, fewer fingers, cropped, worst quality, low quality, blurry, watermark, text",
     "load_text": "Загружаю модель — около минуты",
     "prompt_tip": "Подробное описание: кто или что, где, свет, стиль."},
    {"id": "flux_schnell", "name": "FLUX.1 schnell", "family": "flux", "style": "Фото",
     "desc": "Самая быстрая из тяжёлых моделей: 4 шага, хорошая композиция и анатомия.",
     "best": "быстрые наброски · серии картинок",
     "speed": "1–2 мин на картинку (первая — 3–4 мин: грузится модель)",
     "files": ["checkpoints/flux1-schnell-fp8.safetensors"], "ckpt": "flux1-schnell-fp8.safetensors",
     "caps": ["t2i"], "negative": False, "magic": False, "max_mp": 1.5, "default_mp": 1.0,
     "multiple": 16, "steps": 4, "cfg": None, "guidance": 0,
     "load_text": "Загружаю модель в память — первый раз это 3–4 минуты, потом быстрее",
     "prompt_tip": "Пиши как фотограф или художник: кто, что делает, где, свет, ракурс. Отрицания («без …») модель не понимает."},
    {"id": "flux_dev", "name": "FLUX.1 dev", "family": "flux", "style": "Фото",
     "desc": "Эталон качества FLUX: композиция, анатомия, следование описанию.",
     "best": "качество · сложные промпты · правка фото",
     "speed": "2–4 мин на картинку (первая — 3–4 мин: грузится модель)",
     "files": ["checkpoints/flux1-dev-fp8.safetensors"], "ckpt": "flux1-dev-fp8.safetensors",
     "caps": ["t2i", "edit", "img2img"], "negative": False, "magic": False, "max_mp": 1.5, "default_mp": 1.0,
     "multiple": 16, "steps": 20, "cfg": None, "guidance": 3.5,
     "load_text": "Загружаю модель в память — первый раз это 3–4 минуты, потом быстрее",
     "prompt_tip": "Пиши как фотограф или художник: кто, что делает, где, свет, ракурс. Отрицания («без …») модель не понимает."},
    {"id": "wan", "name": "Wan 2.2 · видео", "family": "wan", "style": "Видео",
     "desc": "Оживляет картинку: 3 секунды движения по короткому описанию.",
     "best": "качели · волосы на ветру · плавные движения камеры",
     "speed": "≈40–45 минут на 3-секундный ролик на этом ПК",
     "files": WAN_FILES, "caps": ["video"], "negative": False, "magic": False, "max_mp": 0.4,
     "default_mp": 0.4, "multiple": 8, "steps": 12, "cfg": 1.0,
     "load_text": "Загружаю две модели видео — 2–4 минуты в первый раз", "adult": True},
]

RATIOS = [
    ("1:1", 1, 1, "Квадрат", "аватарка, пост"),
    ("2:3", 2, 3, "Портрет", "телефон, постер, фото человека"),
    ("3:2", 3, 2, "Фото", "пейзаж, рамка"),
    ("3:4", 3, 4, "Вертикаль", "фото в полный рост"),
    ("4:3", 4, 3, "Классика", "как экран/телевизор"),
    ("9:16", 9, 16, "Сторис", "телефон вертикально"),
    ("16:9", 16, 9, "Широкий", "обои, презентация"),
    ("21:9", 21, 9, "Ультраширокий", "баннер"),
]


def models_dir():
    d = cfg("comfy_dir")
    return os.path.join(d, "ComfyUI", "models") if d else ""


def comfy_installed():
    root = cfg("comfy_dir")
    return bool(root and os.path.isfile(os.path.join(root, "ComfyUI", "main.py"))
                and os.path.isfile(cfg("comfy_python") or ""))


def engine_by_id(eid):
    for e in engines():
        if e["id"] == eid:
            return e
    raise GenError("Нет такой модели: %s" % eid)


def engines():
    md = models_dir()
    out = []
    try:
        from . import gencivitai
        annotations = gencivitai.model_annotations()
    except Exception:
        annotations = {}
    known_ckpts = {e.get("ckpt") for e in ENGINES}
    for e in ENGINES:
        e = dict(e)
        missing = [f for f in e["files"] if not os.path.isfile(os.path.join(md, f))]
        e["available"] = not missing
        e["missing"] = missing
        out.append(e)
    # дополнительные чекпойнты, которые пользователь положил в models/checkpoints
    ck_dir = os.path.join(md, "checkpoints")
    try:
        names = sorted(f for f in os.listdir(ck_dir) if f.lower().endswith((".safetensors", ".ckpt")))
    except OSError:
        names = []
    for n in names:
        if n in known_ckpts:
            continue
        xl = bool(re.search(r"xl|sdxl|pony|illust|animagine|noob", n, re.I))
        item = {"id": "ckpt:" + n, "name": n.rsplit(".", 1)[0], "family": "sdxl", "style": "Аниме" if xl else "Фото",
                "desc": "Твой чекпойнт из папки models/checkpoints. " + ("Похож на SDXL." if xl else "Похож на SD 1.5 — небольшая и быстрая."),
                "best": "свой стиль", "speed": "1–2 мин на картинку" if xl else "30–60 с на картинку",
                "files": ["checkpoints/" + n], "ckpt": n, "caps": ["t2i", "edit", "img2img"], "negative": True,
                "magic": False, "max_mp": 1.1 if xl else 0.45, "default_mp": 0.8 if xl else 0.35,
                "multiple": 16 if xl else 8, "steps": 28 if xl else 24, "cfg": 5.5 if xl else 7.0,
                "default_negative": ANIME_NEG, "available": True, "missing": [],
                "load_text": "Загружаю модель — около минуты",
                "prompt_tip": ("Теги через запятую или обычный текст." if xl else "Короткий текст или теги через запятую.")}
        item.update(annotations.get(item["id"], {}))
        out.append(item)
    return out


def schema():
    """Справочник для интерфейса: модели, пропорции, форматы, стили, пресеты обработки."""
    return {
        "engines": engines(),
        "comfy_installed": comfy_installed(),
        "ratios": [{"id": r[0], "w": r[1], "h": r[2], "name": r[3], "best": r[4]} for r in RATIOS],
        "pages": [{"id": k, "name": v[0], "w": v[1], "h": v[2]} for k, v in genimg.PAGE.items()],
        "styles": [{"id": k, "name": v[0], "dark": v[4] == "dark"} for k, v in genimg.STYLES.items()],
        "layouts": [{"id": k, "name": v} for k, v in genimg.LAYOUTS.items()],
        "fonts": [{"id": k, "name": v[0]} for k, v in genimg.FONTS.items()],
        "color_fields": [{"id": f[0], "name": f[1], "type": f[2], "hint": f[3]} for f in genimg.COLOR_FIELDS],
        "color_presets": [{"id": p[0], "name": p[1], "adj": p[2]} for p in genimg.COLOR_PRESETS],
        "max_photos": genimg.MAX_PHOTOS,
    }


# ====================================================================== утилиты

def gen_root():
    d = os.path.join(cfg("workdir"), "gen")
    os.makedirs(d, exist_ok=True)
    return d


def _comfy():
    return cfg("comfy", "http://127.0.0.1:8188")


def _comfy_input():
    return cfg("comfy_input") or os.path.join(cfg("comfy_dir", ""), "ComfyUI", "input")


def _out_dir():
    d = os.path.join(gen_root(), time.strftime("%Y-%m-%d"))
    os.makedirs(d, exist_ok=True)
    return d


def _file_url(path):
    return "/file?p=" + urllib.parse.quote(path)


def _get_json(url, timeout=15, data=None):
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _friendly(msg):
    m = (msg or "").lower()
    if "out of memory" in m or "cuda error" in m and "memory" in m:
        return ("Не хватило видеопамяти. Уменьши размер (Мп) или закрой другие программы, использующие видеокарту. "
                "Подробности: " + str(msg)[:300])
    if "value not in list" in m or "not found" in m or "does not exist" in m or "not in list" in m:
        return "Файл модели не найден. Положи его в папку ComfyUI\\models (подробности: %s)" % str(msg)[:300]
    return str(msg)[:900]


def _mem_free_gb():
    if os.name != "nt":
        return None
    try:
        import ctypes

        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        ms = _MS()
        ms.dwLength = ctypes.sizeof(_MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
        return round(ms.ullAvailPhys / 2 ** 30, 1)
    except Exception:
        return None


def fit_size(ratio, mp, multiple=16, max_mp=None, ar=None):
    """Размер в пикселях под пропорцию и мегапиксели (стороны кратны multiple)."""
    if ar is None:
        ar = 1.0
        for r in RATIOS:
            if r[0] == ratio:
                ar = r[1] / float(r[2])
                break
    mp = max(0.2, float(mp or 1.0))
    if max_mp:
        mp = min(mp, float(max_mp))
    total = mp * 1e6
    w = math.sqrt(total * ar)
    h = math.sqrt(total / ar)
    w = max(multiple * 8, int(round(w / multiple)) * multiple)
    h = max(multiple * 8, int(round(h / multiple)) * multiple)
    return w, h


# ====================================================================== ComfyUI: запуск, память

def comfy_alive():
    from . import tools
    return bool(tools._comfy_stat())


def _start_thread():
    global STARTING
    with LOCK:
        if STARTING:
            return
        STARTING = True

    def go():
        global STARTING
        try:
            from . import tools
            tools._ensure_comfy(timeout_s=cfg("comfy_start_timeout", 240))
        except Exception:
            pass
        finally:
            STARTING = False
    threading.Thread(target=go, daemon=True, name="gen-comfy-start").start()


def start_comfy():
    if comfy_alive():
        return {"running": True, "starting": False}
    _start_thread()
    return {"running": False, "starting": True}


def comfy_log(max_bytes=65536):
    path = os.path.join(cfg("workdir"), "comfyui.log")
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except FileNotFoundError:
        return {"ok": True, "path": path, "text": "Журнал появится после запуска ComfyUI.", "truncated": False}
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", data.decode("utf-8", "replace"))
    if size > max_bytes:
        text = "…\n" + text.split("\n", 1)[-1]
    return {"ok": True, "path": path, "text": text, "truncated": size > max_bytes}


def restart_comfy():
    """Убить ComfyUI (по порту и процессу установки) и поднять заново — если он завис или потерял GPU."""
    from . import server as srv
    from . import tools
    global STARTING
    with LOCK:
        STARTING = True
    try:
        pids = set(srv._pids_on_port(8188))
        pids.update(tools._comfy_pids())
        proc = tools._comfy_proc
        if proc is not None and proc.poll() is None:
            pids.add(proc.pid)
        for pid in pids:
            srv._kill_tree(pid)
        tools._comfy_proc = None
        for _ in range(20):
            if not srv._pids_on_port(8188) and not tools._comfy_pids():
                break
            time.sleep(0.5)
    finally:
        STARTING = False
    return start_comfy()


def ensure_comfy(j):
    """ComfyUI жив? Если нет — поднимаем и ждём (текст этапа — в задачу)."""
    from . import tools
    if tools._comfy_stat():
        return True
    j.update(text="Запускаю ComfyUI — обычно 20–40 секунд…", phase="startup")
    ok = tools._ensure_comfy(timeout_s=cfg("comfy_start_timeout", 240), should_stop=lambda: j.get("stop"))
    if not ok:
        raise GenError("ComfyUI не запустился. Проверь папку ComfyUI (%s) "
                       "и лог %s — либо нажми «Перезапустить ComfyUI»."
                       % (cfg("comfy_dir") or "не указана в config.json", os.path.join(cfg("workdir"), "comfyui.log")))
    return True


def _agent_busy():
    try:
        from . import webui
        with webui._state_lock:
            if webui._state["busy"]:
                return True
    except Exception:
        pass
    try:
        slots = _get_json("http://127.0.0.1:%s/slots" % cfg("brain_port", 8900), timeout=2)
        if isinstance(slots, list) and any((s or {}).get("is_processing") for s in slots):
            return True
    except Exception:
        pass
    return False


def free_llm(j, full=True):
    """Освободить память под генерацию: выгрузить языковые модели (LLM), если агент не занят.
    full=True — выгружаем и мозг 35B (20 ГБ ОЗУ): Ideogram/Qwen/Wan без этого не помещаются в 32 ГБ."""
    notes = []
    if not cfg("gen_free_vram", True):
        return notes
    try:
        from . import server as srv
        if _agent_busy():
            notes.append("Агент сейчас занят — его языковые модели не выгружаю: генерация может идти медленнее.")
        else:
            try:
                if srv.stop_fast():
                    notes.append("Быстрая языковая модель выгружена — освободил память видеокарты.")
            except Exception:
                pass
            try:
                if srv.stop_vlm():
                    notes.append("Модель зрения выгружена.")
            except Exception:
                pass
            if full:
                try:
                    if srv.stop_brain():
                        notes.append("Большая языковая модель (35B) выгружена на время генерации — "
                                     "в режиме «Агент» она поднимется сама при следующей задаче.")
                except Exception:
                    pass
    except Exception:
        pass
    if notes:
        j.setdefault("notes", []).extend(notes)
    return notes


def _unload_other_family(family):
    """Смена семейства модели (аниме → фото → видео): просим ComfyUI выгрузить кэш — меньше риск по ОЗУ."""
    if LAST_FAMILY[0] and LAST_FAMILY[0] != family:
        try:
            _get_json(_comfy() + "/free", timeout=30, data={"unload_models": True, "free_memory": True})
        except Exception:
            pass
    LAST_FAMILY[0] = family


# ====================================================================== websocket-клиент (stdlib)

class _WS:
    def __init__(self, host, port, path):
        self.sock = socket.create_connection((host, port), timeout=15)
        self.sock.settimeout(None)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s:%s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (path, host, port, key)
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            c = self.sock.recv(4096)
            if not c:
                raise ConnectionError("сокет закрыт при рукопожатии")
            buf += c
        head, _, self.buf = buf.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head[:200].decode("latin1"))
        # «полузакрытое» соединение (сервер ушёл без FIN) иначе висит в recv вечно: ждём не дольше 10 минут
        self.sock.settimeout(600)

    def _exact(self, n):
        while len(self.buf) < n:
            c = self.sock.recv(max(65536, n - len(self.buf)))
            if not c:
                raise ConnectionError("сокет закрыт")
            self.buf += c
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        """-> (opcode, payload): 1 текст, 2 бинарный, 8 закрытие."""
        op0, parts = None, []
        while True:
            b1, b2 = self._exact(2)
            fin, op, masked, ln = b1 & 0x80, b1 & 0x0f, b2 & 0x80, b2 & 0x7f
            if ln == 126:
                ln = struct.unpack(">H", self._exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._exact(8))[0]
            mask = self._exact(4) if masked else None
            data = self._exact(ln) if ln else b""
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 8:
                return 8, data
            if op == 9:
                self._send(10, data)
                continue
            if op == 10:
                continue
            if op in (1, 2):
                if op0 and parts:            # недобросовестный сервер прислал новый опкод посреди фрагмента — считаем продолжением
                    parts.append(data)
                else:
                    op0, parts = op, [data]
            elif op == 0 and op0:
                parts.append(data)
            if fin and op0:
                return op0, b"".join(parts)

    def _send(self, op, data):
        m = os.urandom(4)
        n = len(data)
        hdr = bytes([0x80 | op])
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(hdr + m + bytes(b ^ m[i % 4] for i, b in enumerate(data)))

    def close(self):
        try:
            self._send(8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def _listener(gen):
    while True:
        if gen != LISTENER_GEN[0]:
            return                                   # нас подменили новым слушателем
        u = urllib.parse.urlparse(_comfy())
        try:
            ws = _WS(u.hostname, u.port or 80, "/ws?clientId=" + CLIENT_ID)
        except Exception:
            time.sleep(3)
            continue
        try:
            while True:
                op, data = ws.recv()
                if gen != LISTENER_GEN[0]:
                    return
                if op == 1:
                    try:
                        _on_event(json.loads(data.decode("utf-8", "replace")))
                    except Exception:
                        pass
                elif op == 2 and len(data) > 1 and data[0] in (1, 2):
                    _on_preview(data[1:])
        except Exception:
            pass
        finally:
            ws.close()
        time.sleep(1)


def ensure_listener(force=False):
    with LOCK:
        t = LISTENER[0]
        if force or t is None or not t.is_alive():
            LISTENER_GEN[0] += 1
            LISTENER[0] = threading.Thread(target=_listener, args=(LISTENER_GEN[0],), daemon=True, name="gen-comfy-ws")
            LISTENER[0].start()


def _set_text(j, text):
    if j.get("text") != text:
        j["text"] = text


def _caption_of(out):
    """Текстовый вывод нод (PreviewAny у магического промпта): JSON-каптион Ideogram сворачиваем до сути."""
    for key in ("text", "string", "result"):
        v = out.get(key)
        if isinstance(v, list) and v and isinstance(v[0], str):
            v = v[0]
        if isinstance(v, str) and v.strip():
            s = v.strip()
            try:
                obj = json.loads(s)
            except Exception:
                return s
            def walk(o):
                if isinstance(o, dict):
                    if isinstance(o.get("high_level_instruction"), str):
                        return o["high_level_instruction"]
                    for val in o.values():
                        r = walk(val)
                        if r:
                            return r
                elif isinstance(o, list):
                    for val in o:
                        r = walk(val)
                        if r:
                            return r
                return None
            return walk(obj) or s
    return None


def _on_event(ev):
    global QUEUE_LEN
    t = ev.get("type")
    d = ev.get("data") or {}
    if t == "status":
        try:
            QUEUE_LEN = ((d.get("status") or {}).get("exec_info") or {}).get("queue_remaining")
        except Exception:
            pass
        return
    pid = d.get("prompt_id")
    j = JOBS.get(PIDS.get(pid)) if pid else None
    if not j:
        return
    now = time.time()
    j["ws_seen"] = True
    j["last_ev"] = now
    if t == "execution_start":
        j["exec"] = "running"
        j["phase"] = "run"
        _set_text(j, "Запускаю…")
    elif t == "execution_cached":
        j["cached"] = list(d.get("nodes") or [])
    elif t == "executing":
        node = d.get("node")
        if node is None:
            return
        node = str(node)
        j["node"] = node
        label = (j.get("labels") or {}).get(node)
        if label and node not in j["sampler_nodes"]:
            if node in (j.get("load_nodes") or []) and node in (j.get("cached") or []):
                label = "Модель уже в памяти — загружать не нужно"
            _set_text(j, label)
    elif t == "progress":
        node = str(d.get("node") or j.get("node") or "")
        if node in j["sampler_nodes"]:
            idx = j["sampler_nodes"].index(node)
            prev = sum(j["sampler_steps"][:idx])
            value = int(d.get("value") or 0)
            j["step"] = prev + value
            j["max"] = sum(j["sampler_steps"])
            j.setdefault("samples", []).append((now, j["step"]))
            j["samples"] = j["samples"][-8:]
            verb = (j.get("sampler_labels") or {}).get(node, "Рисую")
            _set_text(j, "%s: шаг %d из %d" % (verb, j["step"], j["max"]))
    elif t == "executed":
        out = d.get("output") or {}
        for key in ("images", "gifs", "video", "audio"):
            for f in out.get(key) or []:
                if isinstance(f, dict):
                    j["raw"].append(dict(f, _key=key))
        cap = _caption_of(out)
        if cap:
            j["caption"] = cap
    elif t == "execution_error":
        j["exec"] = "error"
        j["error"] = _friendly(d.get("exception_message") or d.get("exception_type") or "ошибка выполнения")
        j["text"] = "Ошибка"
    elif t == "execution_success":
        j["exec"] = "done"
    elif t == "execution_interrupted":
        j["exec"] = "stopped"
        j["text"] = "Остановлено"


def _on_preview(data):
    with LOCK:
        j = ACTIVE
    if j and j.get("state") == "running":
        j["preview"] = data
        j["preview_t"] = time.time()


# ====================================================================== задачи

def new_job(kind, title):
    j = {"id": uuid.uuid4().hex[:10], "kind": kind, "title": (title or "").strip()[:90], "state": "queued",
         "text": "Готовлю…", "phase": "prepare", "step": 0, "max": 0, "current": 1, "total": 1, "exec": "pending",
         "files": [], "before": None, "error": None, "caption": None, "notes": [], "labels": {},
         "load_nodes": [], "sampler_nodes": [], "sampler_steps": [], "sampler_labels": {}, "raw": [],
         "cached": [], "stop": False, "preview": None, "preview_t": 0, "samples": [], "prompt_id": None,
         "t0": time.time(), "elapsed": None, "done_at": None}
    with LOCK:
        JOBS[j["id"]] = j
        if len(JOBS) > 80:
            for k in sorted(JOBS, key=lambda k: JOBS[k]["t0"])[:len(JOBS) - 60]:
                JOBS.pop(k, None)
    return j


def _eta(j):
    s = j.get("samples") or []
    if len(s) < 2 or j["step"] <= 0:
        return None
    (t1, s1), (t2, s2) = s[0], s[-1]
    if s2 <= s1:
        return None
    rate = (t2 - t1) / (s2 - s1)
    per_img = sum(j["sampler_steps"]) or 1
    remain = (per_img - j["step"]) * rate + (j["total"] - j["current"]) * per_img * rate * 1.05
    return max(0, int(remain))


def job_view(j):
    if not j:
        return None
    with LOCK:
        d = {k: j.get(k) for k in ("id", "kind", "title", "state", "text", "phase", "step", "max", "current",
                                   "total", "files", "before", "error", "caption", "notes", "t0", "prompt_id", "spec")}
        d["elapsed"] = j.get("elapsed") if j.get("elapsed") is not None else round(time.time() - j["t0"], 1)
        d["eta"] = _eta(j)
        d["preview"] = bool(j.get("preview"))
        d["preview_t"] = j.get("preview_t") or 0
        d["caption"] = j.get("caption")
        return d


def active_job():
    with LOCK:
        return job_view(ACTIVE)


def _start_job(j, fn, *args):
    global ACTIVE
    if not (fn is run_edit and args and (args[0].get("localHeal") or args[0].get("refine"))):
        ensure_listener()
    with LOCK:
        if ACTIVE is not None and ACTIVE.get("state") in ("queued", "running"):
            raise GenError("Уже идёт генерация — дождись её или нажми «Стоп».")
        ACTIVE = j

    def run():
        global ACTIVE
        try:
            fn(j, *args)
            if j["state"] not in ("done", "error", "stopped"):
                j["state"] = "done"
                _set_text(j, "Готово")
        except Exception as e:
            from . import tools
            if isinstance(e, tools.Stopped) or j.get("stop"):
                j["state"] = "stopped"
                j["text"] = "Остановлено"
            elif isinstance(e, GenError):
                j["state"] = "error"
                j["error"] = str(e)
                j["text"] = "Ошибка"
            else:
                j["state"] = "error"
                j["error"] = "%s: %s" % (type(e).__name__, e)
                j["text"] = "Ошибка"
            if j["state"] == "error":
                from . import feedback
                feedback.report_job("studio", e)
        finally:
            j["elapsed"] = round(time.time() - j["t0"], 1)
            j["done_at"] = time.time()
            with LOCK:
                if ACTIVE is j:
                    ACTIVE = None
            _save_meta(j)
    threading.Thread(target=run, daemon=True, name="gen-" + j["id"]).start()


def _save_meta(j):
    if j["state"] != "done" or not j.get("files"):
        return
    try:
        meta = {"id": j["id"], "kind": j["kind"], "title": j["title"], "ts": j["done_at"] or time.time(),
                "spec": j.get("spec"), "files": [f["path"] for f in j["files"]], "caption": j.get("caption"),
                "elapsed": j.get("elapsed")}
        p = os.path.join(os.path.dirname(j["files"][0]["path"]), j["id"] + ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _interrupt():
    try:
        _get_json(_comfy() + "/interrupt", timeout=5, data={})
    except Exception:
        pass


def _post_prompt(graph):
    try:
        r = _get_json(_comfy() + "/prompt", timeout=60, data={"prompt": graph, "client_id": CLIENT_ID})
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        msg = body
        try:
            err = json.loads(body)
            msg = (err.get("error") or {}).get("message") or body
            details = []
            for nid, det in (err.get("node_errors") or {}).items():
                errs = (det.get("errors") or [{}])
                details.append("%s: %s %s" % (graph.get(str(nid), {}).get("class_type", nid),
                                              errs[0].get("message", ""), str(errs[0].get("details", ""))[:200]))
            if details:
                msg = (msg or "") + " — " + "; ".join(details)
        except Exception:
            pass
        raise GenError(_friendly(msg))
    except urllib.error.URLError as e:
        raise GenError("ComfyUI не отвечает (%s). Нажми «Перезапустить ComfyUI» в статусе сверху." % e.reason)
    return r.get("prompt_id")


def submit_and_wait(graph, j, labels, sampler_nodes, sampler_steps, sampler_labels=None, load_nodes=None,
                    timeout=5400):
    """Отправить граф в ComfyUI и ждать конца; прогресс приходит по websocket (и страховочно — /history).
    j["exec"] — состояние ВЫПОЛНЕНИЯ в ComfyUI (pending/running/done/error/stopped); j["state"] — состояние
    задачи, его меняет только поток задачи (после сбора файлов), иначе UI увидит «done» раньше файлов."""
    from . import tools
    j.update(labels=labels or {}, sampler_nodes=list(sampler_nodes), sampler_steps=list(sampler_steps),
             sampler_labels=sampler_labels or {}, load_nodes=list(load_nodes or []), raw=[], cached=[],
             step=0, max=sum(sampler_steps), samples=[], state="running", exec="pending", ws_seen=False, last_ev=0)
    _set_text(j, "В очереди…")
    pid = _post_prompt(graph)
    with LOCK:
        PIDS[pid] = j["id"]
        if len(PIDS) > 300:
            PIDS.clear()
            PIDS[pid] = j["id"]
    j["prompt_id"] = pid
    _set_text(j, "Запускаю…")
    t0 = time.time()
    last_poll = 0.0
    restarted = 0
    while True:
        if j.get("stop"):
            _interrupt()
            raise tools.Stopped()
        st = j["exec"]
        if st in ("done", "error", "stopped"):
            break
        # websocket молчит после отправки (или замер посреди работы) — поднимаем слушателя заново
        silent = time.time() - (j.get("last_ev") or t0)
        if (not j.get("ws_seen") and time.time() - t0 > 10 and restarted < 3) or (silent > 150 and restarted < 6):
            restarted += 1
            j["last_ev"] = time.time()
            ensure_listener(force=True)
        if time.time() - last_poll > 6:          # страховка: websocket мог отвалиться
            last_poll = time.time()
            try:
                h = _get_json(_comfy() + "/history/" + pid, timeout=15)
                if pid in h:
                    hs = (h[pid].get("status") or {}).get("status_str")
                    if hs == "error":
                        for m in (h[pid]["status"].get("messages") or []):
                            if m and m[0] == "execution_error":
                                j["error"] = _friendly(m[1].get("exception_message") or "ошибка выполнения")
                        j["exec"] = "error"
                    elif hs in ("success", "interrupted"):
                        j["exec"] = "done" if hs == "success" else "stopped"
            except Exception:
                pass
        if time.time() - t0 > timeout:
            _interrupt()
            raise GenError("Генерация не закончилась за %d мин — остановил." % (timeout // 60))
        time.sleep(0.25)
    if j["exec"] == "error":
        raise GenError(j.get("error") or "ошибка выполнения")
    if j["exec"] == "stopped":
        raise tools.Stopped()
    # файлы — из истории (надёжнее события executed)
    files = []
    h = {}
    for _ in range(20):
        try:
            h = _get_json(_comfy() + "/history/" + pid, timeout=15)
            if pid in h:
                break
        except Exception:
            pass
        time.sleep(0.5)
    rec = h.get(pid) or {}
    for node, out in (rec.get("outputs") or {}).items():
        for key in ("images", "gifs", "video", "audio"):
            for f in out.get(key) or []:
                if isinstance(f, dict):
                    files.append(dict(f, _key=key))
        cap = _caption_of(out)
        if cap:
            j["caption"] = cap
    if not files:
        files = list(j.get("raw") or [])
    return files, j.get("caption")


def _collect(j, files, out_dir, idx):
    """Скопировать результаты ComfyUI в папку работ и зарегистрировать в задаче."""
    base = cfg("comfy_output")
    got = []
    for f in files:
        src = os.path.join(base, f.get("subfolder", "") or "", f.get("filename", ""))
        if not os.path.isfile(src):
            continue
        ext = os.path.splitext(src)[1].lower() or (".mp4" if f.get("_key") == "video" else ".png")
        dst = os.path.join(out_dir, "%s_%d%s" % (j["id"], idx, ext))
        try:
            shutil.copy2(src, dst)
        except Exception:
            dst = src
        got.append({"path": dst, "url": _file_url(dst), "name": os.path.basename(dst), "type": f.get("_key", "images")})
    j["files"].extend(got)
    return got


# ====================================================================== графы

# ---- Ideogram 4.6 (официальные шаблоны: Ideogram_4.6_текст_в_картинку / правка_фото) ----

def _ideo_loaders(g):
    g["1"] = {"class_type": "UNETLoader", "inputs": {"unet_name": "ideogram_4.6_int8_convrot.safetensors", "weight_dtype": "default"}}
    g["2"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_8b_int8_convrot.safetensors", "type": "ideogram4", "device": "default"}}
    g["3"] = {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}}
    g["4"] = {"class_type": "LoraLoader", "inputs": {
        "model": ["1", 0], "clip": ["2", 0], "lora_name": "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors",
        "strength_model": 0.0, "strength_clip": 1.0}}
    g["10"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    g["11"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}}
    g["15"] = {"class_type": "Ideogram4Scheduler", "inputs": {"steps": 12, "mu": 1.25, "std": 2.25, "alpha": 0.25}}


IDEO_LOAD_NODES = ["1", "2", "3", "4"]
IDEO_LOAD_LABELS = {n: "Загружаю модель в память — первый раз это 2–3 минуты, потом быстро" for n in IDEO_LOAD_NODES}


def _ideo_text(g, prompt, magic, w_src, h_src, seed, ref_src=None):
    g["5"] = {"class_type": "PrimitiveStringMultiline", "inputs": {"value": prompt}}
    if magic:
        mp = {"clip": ["4", 1], "prompt": ["5", 0], "width": w_src, "height": h_src, "seed": seed,
              "max_length": 8192, "temperature": 0.7, "top_k": 20, "top_p": 0.8}
        if ref_src is not None:
            mp["images.image1"] = ref_src
        g["7"] = {"class_type": "Ideogram46MagicPrompt", "inputs": mp}
        g["6"] = {"class_type": "PrimitiveBoolean", "inputs": {"value": True}}
        g["8"] = {"class_type": "ComfySwitchNode", "inputs": {"switch": ["6", 0], "on_false": ["5", 0], "on_true": ["7", 0]}}
        g["52"] = {"class_type": "PreviewAny", "inputs": {"source": ["8", 0]}}
        g["9"] = {"class_type": "CLIPTextEncode", "inputs": {"text": ["52", 0], "clip": ["2", 0]}}
    else:
        g["9"] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}}
    return ["9", 0]


def _ideo_sampler(g, cond, latent, w, h, seed):
    g["11"]["inputs"]["noise_seed"] = seed
    g["15"]["inputs"]["width"] = w
    g["15"]["inputs"]["height"] = h
    g["12"] = {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": cond}}
    g["13"] = {"class_type": "SamplerCustomAdvanced", "inputs": {
        "noise": ["11", 0], "guider": ["12", 0], "sampler": ["10", 0], "sigmas": ["15", 0], "latent_image": latent}}
    g["14"] = {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["3", 0]}}


def graph_ideogram_t2i(prompt, w, h, seed, magic, prefix):
    g = {}
    _ideo_loaders(g)
    g["17"] = {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}}
    cond = _ideo_text(g, prompt, magic, w, h, seed)
    _ideo_sampler(g, cond, ["17", 0], w, h, seed)
    g["18"] = {"class_type": "SaveImage", "inputs": {"images": ["14", 0], "filename_prefix": prefix}}
    labels = dict(IDEO_LOAD_LABELS)
    labels.update({"7": "Нейросеть продумывает описание — медленно (2–10 мин), зато точнее",
                   "9": "Понимаю описание", "13": "Рисую", "14": "Собираю картинку", "18": "Сохраняю"})
    return g, labels, ["13"], [12]


def graph_ideogram_edit(prompt, images, magic, seed, prefix, keep=15.0, masked=False):
    """images: [правимое фото, референсы…] — имена файлов в ComfyUI/input."""
    g = {}
    _ideo_loaders(g)
    g["55"] = {"class_type": "LoadImage", "inputs": {"image": images[0]}}
    g["56"] = {"class_type": "ResizeImageMaskNode", "inputs": {
        "input": ["55", 0], "resize_type": "stretch to multiple", "resize_type.multiple": 32, "scale_method": "lanczos"}}
    g["60"] = {"class_type": "GetImageSize", "inputs": {"image": ["56", 0]}}
    cond = _ideo_text(g, prompt, magic, ["60", 0], ["60", 1], seed, ref_src=["55", 0])
    ref = {"positive": cond, "vae": ["3", 0], "resolution": "keep resolution", "images.image0": ["56", 0]}
    for i, name in enumerate(images[1:], start=1):
        lid, rid = str(70 + 2 * i), str(71 + 2 * i)
        g[lid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[rid] = {"class_type": "ResizeImageMaskNode", "inputs": {
            "input": [lid, 0], "resize_type": "stretch to multiple", "resize_type.multiple": 32, "scale_method": "lanczos"}}
        ref["images.image%d" % i] = [rid, 0]
        if magic:
            g["7"]["inputs"]["images.image%d" % (i + 1)] = [lid, 0]
    g["59"] = {"class_type": "ReferenceMultiLatent", "inputs": ref}
    _ideo_sampler(g, ["59", 0], ["59", 2], ["60", 0], ["60", 1], seed)
    # С явной маской композиция делается один раз, в разрешении оригинала.
    if not masked:
        g["61"] = {"class_type": "Ideogram46Snapback", "inputs": {
            "image": ["14", 0], "reference": ["55", 0], "change_threshold": float(keep),
            "blur": 3.0, "feather": 6.0, "shade_match": True}}
    g["18"] = {"class_type": "SaveImage", "inputs": {"images": ["14" if masked else "61", 0], "filename_prefix": prefix}}
    labels = dict(IDEO_LOAD_LABELS)
    labels.update({"55": "Читаю фото", "56": "Готовлю фото",
                   "7": "Нейросеть продумывает описание — медленно (2–10 мин), зато точнее",
                   "9": "Понимаю описание", "59": "Смотрю на фото", "13": "Рисую", "14": "Собираю картинку",
                   "61": "Возвращаю на место всё, что ты не просил менять", "18": "Сохраняю"})
    return g, labels, ["13"], [12]


# ---- SDXL / SD1.5 (чекпойнты: Animagine, NoobAI, свои) ----

def graph_ckpt_t2i(eng, prompt, negative, w, h, seed, steps, cfgv, prefix):
    g = {
        "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": eng["ckpt"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": prompt}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": negative or ""}},
        "6": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "KSampler", "inputs": {
            "model": ["3", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["6", 0], "seed": seed,
            "steps": steps, "cfg": cfgv, "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}},
    }
    labels = {"3": eng.get("load_text", "Загружаю модель"), "4": "Понимаю описание", "5": "Понимаю описание",
              "7": "Рисую", "8": "Собираю картинку", "9": "Сохраняю"}
    return g, labels, ["7"], [steps]


def graph_ckpt_img2img(eng, prompt, negative, image_name, seed, steps, cfgv, denoise, prefix, mask_name=None):
    g = {
        "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": eng["ckpt"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": prompt}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": negative or ""}},
        "10": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "11": {"class_type": "VAEEncode", "inputs": {"pixels": ["10", 0], "vae": ["3", 2]}},
        "7": {"class_type": "KSampler", "inputs": {
            "model": ["3", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["11", 0], "seed": seed,
            "steps": steps, "cfg": cfgv, "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": float(denoise)}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}},
    }
    labels = {"3": eng.get("load_text", "Загружаю модель"), "4": "Понимаю описание", "5": "Понимаю описание",
              "10": "Читаю фото", "7": "Перерисовываю в новом стиле", "8": "Собираю картинку", "9": "Сохраняю"}
    if mask_name:
        g["12m"] = {"class_type": "LoadImageMask", "inputs": {"image": mask_name, "channel": "red"}}
        g["11"] = {"class_type": "VAEEncodeForInpaint", "inputs": {"pixels": ["10", 0], "vae": ["3", 2],
                                                                         "mask": ["12m", 0], "grow_mask_by": 6}}
        labels["7"] = "Восстанавливаю только выделенную область"
    return g, labels, ["7"], [steps]


# ---- Qwen Image 2.1 (шаблон ComfyUI «Qwen Image 2.1 Text to Image») ----

def graph_qwen_t2i(prompt, negative, w, h, seed, steps, prefix):
    g = {
        "451": {"class_type": "UNETLoader", "inputs": {"unet_name": "qwen_image_2.1_int8_convrot.safetensors", "weight_dtype": "default"}},
        "480": {"class_type": "QwenImage21Cache", "inputs": {"model": ["451", 0], "device": "auto", "dtype": "default"}},
        "453": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_8b_int8_convrot.safetensors", "type": "qwen_image", "device": "default"}},
        "454": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_2.1_vae_bf16.safetensors"}},
        "452": {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["453", 0], "prompt": prompt, "negative_prompt": negative or "", "resolution": 1024}},
        "456": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "458": {"class_type": "KSampler", "inputs": {
            "model": ["480", 0], "positive": ["452", 0], "negative": ["452", 1], "latent_image": ["456", 0],
            "seed": seed, "steps": steps, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "457": {"class_type": "VAEDecode", "inputs": {"samples": ["458", 0], "vae": ["454", 0]}},
        "461": {"class_type": "SaveImage", "inputs": {"images": ["457", 0], "filename_prefix": prefix}},
    }
    labels = {"451": "Загружаю модель в память — первый раз это 2–3 минуты, потом быстро",
              "480": "Готовлю модель (минута-две)", "453": "Готовлю понимание текста",
              "452": "Понимаю описание", "458": "Рисую", "457": "Собираю картинку", "461": "Сохраняю"}
    return g, labels, ["458"], [steps]


# ---- FLUX.1 (schnell/dev) — чекпойнт «всё в одном»: KSampler c cfg 1.0 и (для dev) FluxGuidance ----

def _flux_pos(g, eng):
    """Положительное условие; для dev — через FluxGuidance (schnell guidance не использует)."""
    if eng.get("guidance"):
        g["11"] = {"class_type": "FluxGuidance", "inputs": {"conditioning": ["4", 0], "guidance": eng["guidance"]}}
        return ["11", 0]
    return ["4", 0]


def graph_flux_t2i(eng, prompt, w, h, seed, steps, prefix):
    g = {
        "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": eng["ckpt"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": prompt}},
        "6": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "10": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},   # cfg 1.0: отрицание не нужно
    }
    g["7"] = {"class_type": "KSampler", "inputs": {
        "model": ["3", 0], "positive": _flux_pos(g, eng), "negative": ["10", 0], "latent_image": ["6", 0], "seed": seed,
        "steps": steps, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}}
    g["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 2]}}
    g["9"] = {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}}
    labels = {"3": eng.get("load_text", "Загружаю модель"), "4": "Понимаю описание", "7": "Рисую", "8": "Собираю картинку", "9": "Сохраняю"}
    return g, labels, ["7"], [steps]


def graph_flux_img2img(eng, prompt, image_name, seed, steps, denoise, prefix):
    g = {
        "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": eng["ckpt"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": prompt}},
        "10": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "11x": {"class_type": "VAEEncode", "inputs": {"pixels": ["10", 0], "vae": ["3", 2]}},
        "12": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
    }
    g["13"] = {"class_type": "FluxGuidance", "inputs": {"conditioning": ["4", 0], "guidance": eng.get("guidance") or 1.0}}
    g["7"] = {"class_type": "KSampler", "inputs": {
        "model": ["3", 0], "positive": ["13", 0], "negative": ["12", 0], "latent_image": ["11x", 0], "seed": seed,
        "steps": steps, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": denoise}}
    g["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 2]}}
    g["9"] = {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}}
    labels = {"3": eng.get("load_text", "Загружаю модель"), "4": "Понимаю описание", "7": "Рисую", "8": "Собираю картинку", "9": "Сохраняю"}
    return g, labels, ["458"], [steps]


# ---- Wan 2.2 i2v — рецепт PIPELINE/make_video.py (обкатан; НЕ МЕНЯТЬ без QC-теста) ----

WAN_W, WAN_H, WAN_LEN = 560, 720, 49
WAN_STEPS, WAN_SPLIT, WAN_CFG, WAN_SHIFT, WAN_FPS = 12, 3, 1.0, 5.0, 16
WAN_NEG = ("色调艳丽，过曝，细节模糊不清，字幕，最差质量，低质量，丑陋，多余的手指，肢体不良，变形，抖动，闪烁，"
           "加速运动，肢体穿透，disappearing penis, deformed genitals, mutated penis, fused penis, morphing, "
           "accelerating motion, static frame, censored, mosaic censoring, bar censor, blurred genitals")


def graph_wan_video(image_name, motion_prompt, seed, jid=None):
    g = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"}},
        "2": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf"}},
        "3": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "DR34ML4Y_I2V_14B_HIGH_V2.safetensors", "strength_model": 0.7}},
        "4": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["2", 0], "lora_name": "DR34ML4Y_I2V_14B_LOW_V2.safetensors", "strength_model": 0.7}},
        "20": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": WAN_SHIFT}},
        "21": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["4", 0], "shift": WAN_SHIFT}},
        "7": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["7", 0], "text": motion_prompt}},
        "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["7", 0], "text": WAN_NEG}},
        "10": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae_bf16.safetensors"}},
        "11": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "12": {"class_type": "WanImageToVideo", "inputs": {
            "positive": ["8", 0], "negative": ["9", 0], "vae": ["10", 0], "width": WAN_W, "height": WAN_H,
            "length": WAN_LEN, "batch_size": 1, "start_image": ["11", 0]}},
        "40": {"class_type": "WanLightx2vSchedulerBasic", "inputs": {"steps": WAN_STEPS, "sigma_max": 1.0, "sigma_min": 0.0, "shift": WAN_SHIFT}},
        "13": {"class_type": "KSamplerAdvancedPartialSigmas", "inputs": {
            "model": ["20", 0], "positive": ["12", 0], "negative": ["9", 0], "latent_image": ["12", 2],
            "sampler_name": "euler", "sigmas": ["40", 0], "cfg": WAN_CFG, "steps": WAN_SPLIT, "add_noise": True, "noise_seed": seed}},
        "14": {"class_type": "KSamplerAdvancedPartialSigmas", "inputs": {
            "model": ["21", 0], "positive": ["12", 0], "negative": ["9", 0], "latent_image": ["13", 0],
            "sampler_name": "euler", "sigmas": ["13", 2], "cfg": WAN_CFG, "steps": WAN_STEPS - WAN_SPLIT, "add_noise": False, "noise_seed": 0}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["10", 0]}},
        "17": {"class_type": "CreateVideo", "inputs": {"images": ["15", 0], "fps": float(WAN_FPS), "codec": "none"}},
        "18": {"class_type": "SaveVideo", "inputs": {"video": ["17", 0], "filename_prefix": "video/klod_gen_%s" % (jid or "x"), "format": "auto"}},
    }
    labels = {"1": "Загружаю две модели видео — в первый раз 2–4 минуты", "2": "Загружаю две модели видео — в первый раз 2–4 минуты",
              "7": "Готовлю понимание текста", "10": None, "3": None, "4": None, "20": None, "21": None,
              "11": "Читаю стартовый кадр", "12": "Готовлю кадры будущего ролика", "8": "Понимаю движение",
              "13": "Движение", "14": "Детали", "15": "Собираю кадры", "17": None, "18": "Сохраняю видео"}
    return g, labels, ["13", "14"], [WAN_SPLIT, WAN_STEPS - WAN_SPLIT]


# ====================================================================== подготовка фото

def _safe_photo(p):
    p = os.path.normpath((p or "").strip())
    if not os.path.isfile(p):
        raise GenError("Фото не найдено: загрузи его заново.")
    roots = [os.path.normpath(gen_root()), os.path.normpath(cfg("workdir"))]
    for root in roots:
        try:
            if os.path.commonpath((p.lower(), root.lower())) == root.lower():
                return p
        except (ValueError, OSError):
            pass
    if _in_batch_dir(p):
        return p
    raise GenError("Фото не найдено: загрузи его заново.")


def _stage(j, path, idx, max_mp, round_to=32, *, crop=None):
    """Копия фото для ComfyUI (в папку input): EXIF-поворот, не больше max_mp, стороны кратны round_to."""
    try:
        im = genimg.load(path)
    except Exception:
        raise GenError("Не удалось открыть фото — нужен JPG, PNG или WEBP.")
    if crop:
        im = im.crop(crop)
        if max(im.size) < 960:
            im = im.resize(tuple(round(d * 960 / max(im.size)) for d in im.size), Image.LANCZOS)
    im = genimg.limit(im, max_mp)
    if round_to:
        w, h = im.size
        w2, h2 = max(round_to, w // round_to * round_to), max(round_to, h // round_to * round_to)
        if (w2, h2) != (w, h):
            im = im.resize((w2, h2), Image.LANCZOS)
    fn = "klod_%s_%d.png" % (j["id"], idx)
    dst = os.path.join(_comfy_input(), fn)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    im.save(dst, "PNG")
    return fn


def _decode_mask(data, *, patch=False):
    if not data:
        return None
    try:
        encoded = str(data).split(",", 1)[1] if str(data).startswith("data:") else str(data)
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 30 * 2 ** 20:
            raise ValueError("слишком большая маска")
        im = Image.open(io.BytesIO(raw))
        if im.width * im.height > 40_000_000:
            raise ValueError("слишком большой размер маски")
        im.load()
        if patch:
            if im.mode != "RGBA" or im.format != "PNG":
                raise ValueError("Нужен прозрачный слой PNG")
            return im
        m = im.convert("RGB").getchannel("R")
        if "A" in im.getbands():
            from PIL import ImageChops
            m = ImageChops.multiply(m, im.getchannel("A"))
        if not m.getbbox():
            raise ValueError("пустая маска")
        return m
    except Exception:
        raise GenError("Не удалось прочитать маску. Очисти её и нарисуй заново.")


def _stage_mask(j, mask, image_name):
    if mask is None:
        return None
    with Image.open(os.path.join(_comfy_input(), image_name)) as ref:
        size = ref.size
    fn = "klod_%s_mask.png" % j["id"]
    mask.resize(size, Image.LANCZOS).save(os.path.join(_comfy_input(), fn), "PNG")
    return fn


def _edit_crop(size, mask):
    """Оставляем вокруг выделения контекст, включая край кадра."""
    w, h = size
    x0, y0, x1, y1 = mask.getbbox()
    side = max(384, 2 * max(x1 - x0, y1 - y0))
    if side >= max(size):
        return None
    width, height = min(w, side), min(h, side)
    x = max(0, min(w - width, (x0 + x1 - width) // 2))
    y = max(0, min(h - height, (y0 + y1 - height) // 2))
    return x, y, x + width, y + height


def _edit_instruction(prompt, mask, reference):
    """Дать модели ориентир. Точную границу задаёт компоновка на оригинале."""
    parts = [prompt]
    if mask is not None:
        left, top, right, bottom = mask.getbbox()
        x = (left + right) / (2 * mask.width)
        y = (top + bottom) / (2 * mask.height)
        where = ("left" if x < .33 else "right" if x > .67 else "center")
        level = ("upper" if y < .33 else "lower" if y > .67 else "middle")
        parts.append("Edit only the subject detail in the %s %s of the first image. "
                     "Preserve identity, age, framing, scale and all unrelated details. "
                     "Keep unchanged features aligned." % (level, where))
    if reference:
        parts.append("Use the second image as an appearance reference for the requested change only.")
    return " ".join(parts)


# ====================================================================== прогоны

def _seed_of(spec):
    s = spec.get("seed")
    if s in (None, "", "random"):
        return random.randint(1, 2 ** 31 - 1)
    return int(s)


def _template_sampler(source):
    """Переносим только известные пары KSampler, без импорта чужих графов."""
    name = str(source.get("sampler") or "").strip().lower()
    schedule = str(source.get("scheduler") or "").strip().lower()
    schedules = ("normal", "karras", "exponential", "simple", "sgm_uniform")
    for suffix in schedules:
        if name.endswith(" " + suffix):
            name, schedule = name[:-len(suffix)-1], suffix
            break
    names = {"euler": "euler", "euler a": "euler_ancestral", "lms": "lms", "heun": "heun",
             "dpm++ 2m": "dpmpp_2m", "dpm++ sde": "dpmpp_sde", "dpm++ 2m sde": "dpmpp_2m_sde",
             "dpm++ 2s a": "dpmpp_2s_ancestral", "dpm++ 3m sde": "dpmpp_3m_sde"}
    sampler = names.get(name, name)
    if sampler in names.values() and schedule in ("", "automatic", *schedules):
        return sampler, schedule if schedule in schedules else "normal"
    return "euler_ancestral", "normal"


def _template_size(source, eng, ratio, mp):
    multiple = eng.get("multiple", 16)
    limit = eng.get("max_mp")
    w, h = source.get("width"), source.get("height")
    if (source and ratio == source.get("ratio") and mp == source.get("mp")
            and all(type(v) is int and multiple * 8 <= v <= 4096 and v % multiple == 0 for v in (w, h))
            and 200000 <= w * h <= (limit or 2) * 1e6 and round(w * h / 1e6, 2) == mp):
        return w, h
    return fit_size(ratio or "1:1", mp, multiple, limit)


def run_t2i(j, s):
    if "lab" in s:
        from . import genlab
        s = genlab.prepare(s)
    eng = engine_by_id(s.get("engine") or "ideogram")
    if "t2i" not in eng.get("caps", []):
        raise GenError("Модель «%s» не рисует по описанию — выбери другую в блоке «Модель»." % eng["name"])
    if not eng["available"]:
        raise GenError("Модель «%s» не готова: нет файлов %s. Положи их в ComfyUI\\models." % (eng["name"], ", ".join(eng["missing"])))
    prompt = (s.get("prompt") or "").strip()
    if len(prompt) < 3:
        raise GenError("Напиши, что нарисовать.")
    count = max(1, min(4, int(s.get("count") or 1)))
    mp = float(s.get("mp") or eng.get("default_mp") or 1.0)
    source = s.get("civitai") if isinstance(s.get("civitai"), dict) else {}
    if "lab" in s:
        w, h = s["settings"]["width"], s["settings"]["height"]
    else:
        w, h = _template_size(source, eng, s.get("ratio"), mp)
    steps = max(4, min(60, int(s.get("steps") or eng.get("steps") or 28)))
    if eng["family"] == "ideogram":
        steps = 12
    cfgv = float(s.get("cfg") or eng.get("cfg") or 5.0) if eng.get("negative") and eng.get("cfg") else None
    default_negative = "" if source else eng.get("default_negative")
    negative = (s.get("negative") or default_negative or "").strip() if eng.get("negative") else ""
    magic = bool(s.get("magic")) and bool(eng.get("magic"))
    seed = _seed_of(s)
    j["total"] = count
    j["spec"] = {"kind": "t2i", "engine": eng["id"], "prompt": prompt, "negative": negative, "ratio": s.get("ratio"),
                 "mp": mp, "count": count, "seed": seed, "steps": steps, "cfg": cfgv, "magic": magic, "w": w, "h": h,
                 "adult": bool(s.get("adult"))}
    if "lab" in s:
        j["spec"].update(lab=s["lab"], settings=s["settings"])
    if source:
        j["spec"]["civitai"] = source
        if seed > 2**53 - 1:
            j["spec"]["seed"] = str(seed)
    if isinstance(s.get("topic"), dict):
        j["spec"]["topic"] = s["topic"]
    if "solution" in s:
        j["spec"].update(solution=s["solution"], description=s["description"], solution_title=s["solution_title"])
    ensure_comfy(j)
    free_llm(j, full=eng["family"] in ("ideogram", "qwen", "flux"))
    _unload_other_family(eng["family"])
    out_dir = _out_dir()
    for i in range(count):
        from . import tools
        if j.get("stop"):
            raise tools.Stopped()
        j["current"] = i + 1
        j["step"] = 0
        j["samples"] = []
        sd = seed + i
        prefix = "klod_gen/%s_%d" % (j["id"], i + 1)
        if eng["family"] == "ideogram":
            g, labels, sn, ss = graph_ideogram_t2i(prompt, w, h, sd, magic, prefix)
            load_nodes = IDEO_LOAD_NODES
        elif eng["family"] == "qwen":
            g, labels, sn, ss = graph_qwen_t2i(prompt, negative, w, h, sd, steps, prefix)
            load_nodes = ["451", "453", "480"]
        elif eng["family"] == "flux":
            g, labels, sn, ss = graph_flux_t2i(eng, prompt, w, h, sd, steps, prefix)
            load_nodes = ["3"]
        else:
            g, labels, sn, ss = graph_ckpt_t2i(eng, prompt, negative, w, h, sd, steps, cfgv or 5.0, prefix)
            if source or "lab" in s:
                sampler, scheduler = _template_sampler(source or s["settings"])
                g["7"]["inputs"].update(sampler_name=sampler, scheduler=scheduler)
                j["spec"].update(sampler=sampler, scheduler=scheduler)
            load_nodes = ["3"]
        _set_text(j, "Вариант %d из %d — отправляю в ComfyUI…" % (i + 1, count))
        files, _cap = submit_and_wait(g, j, labels, sn, ss, load_nodes=load_nodes)
        _collect(j, files, out_dir, i + 1)
    j["state"] = "done"
    _set_text(j, "Готово")


def _edit_layer(key):
    with LOCK:
        if not _EDIT_LAYER or _EDIT_LAYER[0] != key:
            raise GenError("Слой уже недоступен. Выполни новую ИИ-правку.")
        return _EDIT_LAYER


def run_edit(j, s):
    global _EDIT_LAYER
    photos = [_safe_photo(p) for p in (s.get("photos") or []) if p]
    if not photos:
        raise GenError("Добавь фото, которое нужно поправить.")
    prompt = (s.get("prompt") or "").strip()
    if len(prompt) < 3:
        raise GenError("Напиши, что изменить на фото.")
    seed = _seed_of(s)
    mask = _decode_mask(s.get("mask"))
    saved_spec = dict(s, seed=seed)
    saved_spec.pop("mask", None)
    saved_spec.pop("patch", None)
    saved_spec["mask_used"] = mask is not None
    j["spec"] = saved_spec
    j["before"] = {"path": photos[0], "url": _file_url(photos[0])}
    if s.get("refine"):
        key, src, data, settings = _edit_layer(s["refine"])
        if mask is None or src != photos[0]:
            raise GenError("Для уточнения нужна маска на том же исходном фото.")
        j["spec"] = dict(settings, layer_id=key, refined=True)
        with Image.open(io.BytesIO(data)) as layer:
            result = genimg.restore_edit(src, layer, mask=mask)
        dst = os.path.join(_out_dir(), "%s_1.png" % j["id"])
        result.save(dst, "PNG")
        j["files"].append({"path": dst, "url": _file_url(dst), "name": os.path.basename(dst), "type": "images"})
        j["state"] = "done"
        _set_text(j, "Границы обновлены")
        return
    if s.get("localHeal"):
        if mask is None and not s.get("patch"):
            raise GenError("Сначала закрась дефект волшебной кистью.")
        j["text"] = "Восстанавливаю текстуру по соседним участкам…"
        try:
            if s.get("patch"):
                patch = _decode_mask(s["patch"], patch=True)
                healed = genimg.load(photos[0])
                if patch.size != healed.size:
                    raise GenError("Размер слоя не совпадает с фото. Открой исходник заново.")
                healed.paste(patch, (0, 0), patch.getchannel("A"))
                saved_spec["local_patch"] = True
            else:
                healed = genimg.heal_region(photos[0], mask)
        except ValueError as e:
            raise GenError(str(e))
        dst = os.path.join(_out_dir(), "%s_1.png" % j["id"])
        healed.save(dst, "PNG")
        j["files"].append({"path": dst, "url": _file_url(dst), "name": os.path.basename(dst), "type": "images"})
        j["state"] = "done"
        _set_text(j, "Готово")
        return
    eng = engine_by_id(s.get("engine") or "ideogram")
    if "edit" not in eng.get("caps", []):
        raise GenError("Модель «%s» не умеет править фото — выбери Ideogram 4.6 или аниме-модель." % eng["name"])
    if not eng["available"]:
        raise GenError("Модель «%s» не готова: нет файлов %s." % (eng["name"], ", ".join(eng["missing"])))
    ensure_comfy(j)
    ideogram = eng["family"] == "ideogram"
    free_llm(j, full=ideogram or eng["family"] == "flux")
    _unload_other_family(eng["family"])
    out_dir = _out_dir()
    j["text"] = "Готовлю фото и маску…" if mask is not None else "Готовлю фото…"
    crop = None
    if ideogram:
        if mask is not None and s.get("focusEdit", True):
            size = genimg.load(photos[0]).size
            mask = mask.resize(size, Image.Resampling.NEAREST)
            if not mask.getbbox():
                raise GenError("Выдели область крупнее.")
            crop = _edit_crop(size, mask)
            if crop:
                saved_spec["edit_crop"] = list(crop)
        names = [_stage(j, photos[0], 1, 1.3, crop=crop)] + [_stage(j, p, i + 2, 1.0) for i, p in enumerate(photos[1:4])]
        prompt = _edit_instruction(prompt, mask.crop(crop) if crop else mask, len(names) > 1)
        saved_spec["effective_prompt"] = prompt
        magic = bool(s.get("magic", False)) and bool(eng.get("magic"))
        keep = max(3.0, min(40.0, float(s.get("keep") or 15.0)))
        g, labels, sn, ss = graph_ideogram_edit(prompt, names, magic, seed, "klod_gen/%s_1" % j["id"], keep,
                                                masked=mask is not None or bool(s.get("recompose")))
        load_nodes = IDEO_LOAD_NODES
    else:
        name = _stage(j, photos[0], 1, 1.1)
        mask_name = _stage_mask(j, mask, name) if eng["family"] != "flux" else None
        steps = int(s.get("steps") or eng.get("steps") or 28)
        denoise = max(0.2, min(0.95, float(s.get("denoise") or 0.6)))
        negative = (s.get("negative") or eng.get("default_negative") or "").strip()
        if eng["family"] == "flux":
            g, labels, sn, ss = graph_flux_img2img(eng, prompt, name, seed, steps, denoise, "klod_gen/%s_1" % j["id"])
        else:
            g, labels, sn, ss = graph_ckpt_img2img(eng, prompt, negative, name, seed, steps, float(eng.get("cfg") or 5.0), denoise,
                                                   "klod_gen/%s_1" % j["id"], mask_name=mask_name)
        load_nodes = ["3"]
    files, _cap = submit_and_wait(g, j, labels, sn, ss, load_nodes=load_nodes)
    got = _collect(j, files, out_dir, 1)
    if not got:
        raise GenError("Модель не вернула изображение. Проверь папку результатов ComfyUI.")
    for item in got:
        if not item.get("path", "").lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            continue
        if crop:
            full = genimg.load(photos[0])
            tile = genimg.load(item["path"])
            full.paste(tile.resize((crop[2] - crop[0], crop[3] - crop[1]), Image.LANCZOS), crop)
            full.info.clear()
            full.save(item["path"], "PNG")
        if mask is not None:
            with open(item["path"], "rb") as layer:
                data = layer.read()
            saved_spec["layer_id"] = j["id"]
            with LOCK:
                _EDIT_LAYER = (j["id"], photos[0], data, dict(saved_spec))
        finished = genimg.restore_edit(photos[0], item["path"], mask=mask)
        finished.save(item["path"], "PNG")
    j["state"] = "done"
    _set_text(j, "Готово")


def run_color(j, s):
    photos = [_safe_photo(p) for p in (s.get("photos") or []) if p]
    if not photos:
        raise GenError("Добавь фото.")
    adj = {k: v for k, v in (s.get("color") or {}).items() if k in {f[0] for f in genimg.COLOR_FIELDS}}
    transform = dict(s.get("transform") or {})
    j["spec"] = {"kind": "color", "color": adj, "transform": transform, "photos": photos[:1], "adult": bool(s.get("adult"))}
    j["before"] = {"path": photos[0], "url": _file_url(photos[0])}
    _set_text(j, "Обрабатываю фото…")
    dst = os.path.join(_out_dir(), "%s_1.png" % j["id"])
    if transform:
        genimg.transform_apply(genimg.load(photos[0]), transform).save(dst, "PNG")
    else:
        genimg.colorize(photos[0], dst, adj)
    j["files"].append({"path": dst, "url": _file_url(dst), "name": os.path.basename(dst), "type": "images"})
    j["state"] = "done"
    _set_text(j, "Готово")


def run_collage(j, s):
    c = s.get("collage") or {}
    photos = [_safe_photo(p) for p in (s.get("photos") or []) if p]
    if not photos:
        raise GenError("Добавь хотя бы одно фото.")
    photos = photos[:genimg.MAX_PHOTOS]
    fmt = c.get("format") if c.get("format") in genimg.PAGE else "a4l"
    style = c.get("style") if c.get("style") in genimg.STYLES else "watercolor"
    layout = c.get("layout") if c.get("layout") in genimg.LAYOUTS else "auto"
    font = c.get("font") if c.get("font") in genimg.FONTS else "segoe"
    title, subtitle = (c.get("title") or "").strip(), (c.get("subtitle") or "").strip()
    j["spec"] = {"kind": "collage", "collage": c, "n": len(photos)}
    j["total"] = 2 if style == "ai" else 1
    bg_image = None
    if style == "ai":
        eng = engine_by_id("ideogram")
        if not eng["available"]:
            raise GenError("Фон нейросетью рисует Ideogram 4.6, а её файлы не найдены: %s. Выбери готовый стиль." % ", ".join(eng["missing"]))
        _, W, H = genimg.PAGE[fmt]
        w, h = fit_size(None, 2.0, 32, eng["max_mp"], ar=W / float(H))
        bg_prompt = (c.get("bg_prompt") or "").strip() or ("Детский выпускной альбом: нежный акварельный фон с воздушными "
                                                            "шарами, звёздочками и конфетти, светлый, много пустого места, без текста")
        j["current"] = 1
        ensure_comfy(j)
        free_llm(j, full=True)
        _unload_other_family("ideogram")
        g, labels, sn, ss = graph_ideogram_t2i(bg_prompt, w, h, _seed_of(s), False, "klod_gen/%s_bg" % j["id"])
        _set_text(j, "Нейросеть рисует фон страницы…")
        files, _cap = submit_and_wait(g, j, labels, sn, ss, load_nodes=IDEO_LOAD_NODES)
        got = _collect(j, files, _out_dir(), 0)
        if got:
            bg_image = got[0]["path"]
            j["files"].remove(got[0])          # фон — не результат, убираем из выдачи
        j["current"] = 2
        j["step"] = 0
        j["samples"] = []
    _set_text(j, "Раскладываю фото и печатаю надписи…")
    dst = os.path.join(_out_dir(), "%s_1.png" % j["id"])
    genimg.collage(photos, dst, layout=layout, style="ai" if bg_image else style, title=title, subtitle=subtitle,
                   fmt=fmt, font=font, bg_image=bg_image)
    if bg_image:                                   # фон был черновиком — оставляем только коллаж
        try:
            os.remove(bg_image)
        except OSError:
            pass
    j["files"].append({"path": dst, "url": _file_url(dst), "name": os.path.basename(dst), "type": "images"})
    j["state"] = "done"
    _set_text(j, "Готово")


def run_video(j, s):
    eng = engine_by_id("wan")
    if not eng["available"]:
        raise GenError("Видео делает Wan 2.2, а её файлы не найдены: %s." % ", ".join(eng["missing"]))
    photos = [_safe_photo(p) for p in (s.get("photos") or []) if p]
    if not photos:
        raise GenError("Нужен стартовый кадр — картинка, которую оживим.")
    motion = (s.get("prompt") or "").strip()
    if len(motion) < 3:
        raise GenError("Напиши, что должно двигаться.")
    seed = _seed_of(s)
    j["spec"] = {"kind": "video", "prompt": motion, "seed": seed, "adult": bool(s.get("adult"))}
    j["before"] = {"path": photos[0], "url": _file_url(photos[0])}
    ensure_comfy(j)
    free_llm(j, full=True)
    _unload_other_family("wan")
    name = "klod_%s_frame.png" % j["id"]
    genimg.video_frame(photos[0], os.path.join(_comfy_input(), name))
    g, labels, sn, ss = graph_wan_video(name, motion, seed, j["id"])
    _set_text(j, "Отправляю задачу в ComfyUI…")
    files, _cap = submit_and_wait(g, j, labels, sn, ss, {"13": "Движение", "14": "Детали"},
                                  load_nodes=["1", "2", "7", "10"], timeout=7200)
    got = _collect(j, files, _out_dir(), 1)
    if not got:   # страховка: новый mp4 в output/video
        base = os.path.join(cfg("comfy_output"), "video")
        cands = sorted((os.path.join(dp, f) for dp, _, fs in os.walk(base) for f in fs if f.lower().endswith(".mp4")
                        and os.path.getmtime(os.path.join(dp, f)) > j["t0"]), key=os.path.getmtime, reverse=True)
        if cands:
            got = _collect(j, [{"filename": os.path.basename(cands[0]), "subfolder": os.path.relpath(os.path.dirname(cands[0]), base), "_key": "video"}], _out_dir(), 1)
    if not got:
        raise GenError("Видео не нашлось в папке вывода ComfyUI.")
    j["state"] = "done"
    _set_text(j, "Готово")


# ====================================================================== запуск из интерфейса

def validate(spec):
    """Проверка описания задачи ДО запуска — чтобы интерфейс сразу показал, чего не хватает."""
    kind = spec.get("kind")
    if kind not in ("t2i", "edit", "collage", "color", "video"):
        raise GenError("Неизвестный тип задачи: %s" % kind)
    prompt = (spec.get("prompt") or "").strip()
    if kind in ("t2i", "edit", "video") and len(prompt) < 3:
        raise GenError({"t2i": "Напиши, что нарисовать.", "edit": "Напиши, что изменить на фото.",
                        "video": "Напиши, что должно двигаться."}[kind])
    photos = [p for p in (spec.get("photos") or []) if p]
    if kind in ("edit", "color", "video") and not photos:
        raise GenError({"edit": "Добавь фото, которое нужно поправить.", "color": "Добавь фото.",
                        "video": "Нужен стартовый кадр — картинка, которую оживим."}[kind])
    if kind == "edit" and not spec.get("localHeal") and not spec.get("mask") and (
            spec.get("maskRequired") or spec.get("mask_used") or prompt.lower().startswith("поменяй одежду на")):
        raise GenError("Сначала выдели всю область правки, включая место для новых деталей.")
    if kind == "collage" and not photos:
        raise GenError("Добавь хотя бы одно фото.")
    for p in photos:
        _safe_photo(p)
    if kind == "edit" and spec.get("refine"):
        _edit_layer(spec["refine"])
    elif kind in ("t2i", "edit") and not (kind == "edit" and spec.get("localHeal")):
        eng = engine_by_id(spec.get("engine") or "ideogram")
        cap = "t2i" if kind == "t2i" else "edit"
        if cap not in eng.get("caps", []):
            raise GenError("Модель «%s» не подходит для этой задачи — выбери другую в блоке «Модель»." % eng["name"])
        if not eng["available"]:
            raise GenError("Модель «%s» не готова: нет файлов %s. Положи их в ComfyUI\\models." % (eng["name"], ", ".join(eng["missing"])))
    if kind == "video":
        eng = engine_by_id("wan")
        if not eng["available"]:
            raise GenError("Видео делает Wan 2.2, а её файлы не найдены: %s." % ", ".join(eng["missing"]))
    if kind == "collage" and (spec.get("collage") or {}).get("style") == "ai" and not engine_by_id("ideogram")["available"]:
        raise GenError("Фон нейросетью рисует Ideogram 4.6, а её файлы не найдены. Выбери готовый стиль.")
    return spec


def run(spec):
    """Создать задачу по описанию из интерфейса и запустить в фоне. Возвращает id."""
    if isinstance(spec, dict) and "lab" in spec:
        from . import genlab
        spec = genlab.prepare(spec)
    if isinstance(spec, dict) and "solution" in spec:
        from . import gensolutions
        spec = gensolutions.prepare(spec)
    validate(spec or {})
    kind = spec.get("kind")
    runners = {"t2i": run_t2i, "edit": run_edit, "collage": run_collage, "color": run_color, "video": run_video}
    if kind not in runners:
        raise GenError("Неизвестный тип задачи: %s" % kind)
    title = (spec.get("prompt") or "").strip() or (spec.get("collage") or {}).get("title") or ""
    if "solution" in spec:
        title = spec["solution_title"]
    j = new_job(kind, title)
    _start_job(j, runners[kind], spec)
    return j["id"]


def status():
    with LOCK:
        starting = STARTING
        active = job_view(ACTIVE)
    try:
        _import_orphans()
    except Exception:
        pass
    engines_ = engines()
    return {"running": comfy_alive(), "starting": starting, "queue": QUEUE_LEN, "active": active,
            "engines": engines_, "comfy_installed": comfy_installed(),
            "mem_free_gb": _mem_free_gb(), "comfy_url": _comfy(),
            "outdir": gen_root()}


def gallery(limit=80):
    root = gen_root()
    items = []
    for dp, dns, fns in os.walk(root):
        if "uploads" in dp.lower():
            continue
        for fn in fns:
            if fn.lower().endswith(".json"):
                try:
                    with open(os.path.join(dp, fn), encoding="utf-8") as f:
                        m = json.load(f)
                except Exception:
                    continue
                # В корне также лежит prompt_templates.json со списком шаблонов.
                if not isinstance(m, dict) or not isinstance(m.get("files"), list):
                    continue
                files = [p for p in m["files"] if isinstance(p, str) and os.path.isfile(p)]
                if not files:
                    continue
                p = files[0]
                items.append({"id": m.get("id") or fn[:-5], "kind": m.get("kind"), "title": m.get("title") or "",
                              "path": p, "url": _file_url(p), "name": os.path.basename(p), "ts": m.get("ts") or os.path.getmtime(p),
                              "files": [{"path": q, "url": _file_url(q)} for q in files], "caption": m.get("caption"),
                              "spec": m.get("spec")})
    items.sort(key=lambda x: x["ts"], reverse=True)
    return items[:limit]


_ORPHANS_DONE = [False]


def _import_orphans():
    """После перезапуска приложения забрать из истории ComfyUI результаты, которые оно не успело собрать
    (например, 40-минутное видео, а окно закрыли): файл + мета в папку работ, чтобы появились в галерее."""
    if _ORPHANS_DONE[0]:
        return
    if not comfy_alive():
        return
    try:
        h = _get_json(_comfy() + "/history?max_items=60", timeout=20)
    except Exception:
        return
    _ORPHANS_DONE[0] = True
    known = set()
    for dp, _, fns in os.walk(gen_root()):
        for fn in fns:
            if fn.lower().endswith(".json"):
                known.add(fn[:-5].lower())
    with LOCK:
        known.update(JOBS.keys())
    groups = {}                                   # jid -> [(rec, files)] — варианты одной задачи собираем вместе
    for pid, rec in (h or {}).items():
        if (rec.get("status") or {}).get("status_str") != "success":
            continue
        files = []
        for node, out in (rec.get("outputs") or {}).items():
            for key in ("images", "gifs", "video", "audio"):
                for f in out.get(key) or []:
                    if isinstance(f, dict):
                        files.append(dict(f, _key=key))
        if not files:
            continue
        base = os.path.basename(files[0].get("filename") or "")
        m = re.match(r"^(?:klod_gen_)?([0-9a-f]{10})(?:_|\.)", base)
        in_klod = "klod_gen" in base or "klod_gen" in (files[0].get("subfolder") or "")
        if not m or not in_klod:
            continue
        jid = m.group(1)
        if jid in known:
            continue
        groups.setdefault(jid, []).append((rec, files))
    for jid, items in groups.items():
        graph = (items[0][0].get("prompt") or [None, None, {}])[2] or {}
        classes = [n.get("class_type") for n in graph.values() if isinstance(n, dict)]
        if "SaveVideo" in classes:
            kind = "video"
        elif "Ideogram46Snapback" in classes or "ReferenceMultiLatent" in classes or "VAEEncode" in classes:
            kind = "edit"
        else:
            kind = "t2i"
        texts = [n.get("inputs", {}).get("text") or n.get("inputs", {}).get("value") for n in graph.values()
                 if isinstance(n, dict) and n.get("class_type") in ("CLIPTextEncode", "PrimitiveStringMultiline")]
        texts = [t for t in texts if isinstance(t, str) and t.strip()]
        prompt = texts[0].strip() if texts else ""
        j = new_job(kind, prompt)          # временная задача только для копирования файлов
        orig = j["id"]
        j["id"] = jid
        j["state"] = "done"
        n = 0
        for rec, files in items:
            n += 1
            _collect(j, files, _out_dir(), n)
            j["done_at"] = j["done_at"] or (rec.get("status") or {}).get("completed")
        if j["files"]:
            _save_meta(j)
        with LOCK:
            JOBS.pop(orig, None)
            JOBS.pop(jid, None)


def save_upload(filename, data):
    """Сохранить загруженное фото (multipart из интерфейса) и вернуть описание."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise GenError("Нужен фото-файл JPG, PNG или WEBP ( iPhone HEIC — сохрани как JPG).")
    if len(data) > 40 * 2 ** 20:
        raise GenError("Файл больше 40 МБ — уменьши фото.")
    safe = re.sub(r"[^\w\-. ]+", "_", os.path.basename(filename)).strip() or "photo" + ext
    d = os.path.join(gen_root(), "uploads")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "%d_%s_%s" % (int(time.time()), uuid.uuid4().hex[:6], safe))
    with open(p, "wb") as f:
        f.write(data)
    try:
        w, h = genimg.probe(p)
    except ValueError as e:
        try:
            os.remove(p)
        except OSError:
            pass
        raise GenError(str(e))
    return {"path": p, "url": _file_url(p), "name": safe, "w": w, "h": h}


def delete_items(paths):
    root = os.path.normpath(gen_root())
    n = 0
    for p in paths or []:
        p = os.path.normpath((p or "").strip())
        if not p.lower().startswith(root.lower()) or not os.path.isfile(p):
            continue
        try:
            os.remove(p)
            n += 1
            meta = os.path.join(os.path.dirname(p), os.path.basename(p).split("_")[0] + ".json")
            if os.path.isfile(meta):
                try:
                    os.remove(meta)
                except OSError:
                    pass
        except OSError:
            pass
    return n


def _in_batch_dir(d):
    """Папка результатов пакетной обработки (klod.genbatch) — её тоже можно открыть из «Моих работ»."""
    try:
        from . import genbatch
        dl = d.lower()
        return any(dl.startswith(x) for x in genbatch.serving_dirs())
    except Exception:
        return False


def _allowed_work_path(path):
    p = os.path.normpath((path or "").strip())
    roots = [os.path.normpath(gen_root()), os.path.normpath(cfg("workdir"))]
    for root in roots:
        try:
            if os.path.commonpath((p.lower(), root.lower())) == root.lower():
                return p
        except (ValueError, OSError):
            pass
    return p if _in_batch_dir(p) else None


# ====================================================================== HTTP (вызывается из webui.Handler)

def handle_get(h, path, parsed):
    q = urllib.parse.parse_qs(parsed.query)
    sub = path[len("/api/gen/"):]
    if sub == "status":
        return h._json(status())
    if sub == "log":
        return h._json(comfy_log())
    if sub == "edit-layer":
        try:
            return h._send(200, _edit_layer(q.get("id", [""])[0])[2], "image/png")
        except GenError:
            return h._send(404, b"")
    if sub == "schema":
        return h._json(schema())
    if sub == "gallery":
        return h._json(gallery())
    if sub == "job":
        with LOCK:
            j = JOBS.get((q.get("id") or [""])[0])
            return h._json(job_view(j) or {"ok": False, "msg": "задача не найдена (перезапусти приложение?)"})
    if sub == "preview":
        with LOCK:
            j = JOBS.get((q.get("id") or [""])[0])
            data = j.get("preview") if j else None
        if not data:
            return h._send(404, b"")
        return h._send(200, data, "image/jpeg")
    if sub == "download":
        fp = _allowed_work_path((q.get("p") or [""])[0])
        if not fp or not os.path.isfile(fp):
            return h._json({"ok": False, "msg": "Файл работы не найден."}, 404)
        name = os.path.basename(fp)
        fallback = "clone-code" + (os.path.splitext(name)[1] or ".bin")
        h.send_response(200)
        h.send_header("Content-Type", "application/octet-stream")
        h.send_header("Content-Disposition", "attachment; filename=\"%s\"; filename*=UTF-8''%s" %
                      (fallback, urllib.parse.quote(name)))
        h.send_header("Content-Length", str(os.path.getsize(fp)))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        with open(fp, "rb") as f:
            shutil.copyfileobj(f, h.wfile, 1024 * 1024)
        return None
    return h._json({"ok": False, "msg": "unknown"}, 404)


def handle_post(h):
    sub = h.path[len("/api/gen/"):]
    length = int(h.headers.get("Content-Length") or 0)
    body = h.rfile.read(length) if length else b""
    if sub == "upload":
        ctype = h.headers.get("Content-Type", "")
        fn = h._parse_upload_filename(ctype, body)
        data = h._parse_upload_data(ctype, body)
        try:
            return h._json(dict(save_upload(fn, data), ok=True))
        except GenError as e:
            return h._json({"ok": False, "msg": str(e)}, 400)
    try:
        spec = json.loads(body.decode("utf-8")) if body else {}
    except Exception:
        spec = {}
    try:
        if sub == "color-preview":
            src = _safe_photo(spec.get("path"))
            with Image.open(src) as photo:
                photo.draft("RGB", (1100, 1100))
                photo.thumbnail((1100, 1100))
                from PIL import ImageOps
                preview = genimg.color_apply(ImageOps.exif_transpose(photo), spec.get("color"))
            buf = io.BytesIO()
            preview.save(buf, "JPEG", quality=92)
            return h._send(200, buf.getvalue(), "image/jpeg")
        if sub == "start":
            return h._json(dict(start_comfy(), ok=True))
        if sub == "restart":
            return h._json(dict(restart_comfy(), ok=True, msg="Перезапускаю ComfyUI — 20–40 секунд…"))
        if sub == "run":
            return h._json({"ok": True, "id": run(spec)})
        if sub == "stop":
            with LOCK:
                j = JOBS.get(spec.get("id") or "") or ACTIVE
                if j:
                    j["stop"] = True
            if j:
                _interrupt()
                j["text"] = "Останавливаю…"
            return h._json({"ok": bool(j)})
        if sub == "open":
            d = _allowed_work_path(spec.get("path") or gen_root())
            if not d:
                return h._json({"ok": False, "msg": "открывать можно только папку работ"}, 400)
            if os.path.isfile(d):
                d = os.path.dirname(d)
            if not os.path.isdir(d):
                return h._json({"ok": False, "msg": "папки нет: " + d}, 400)
            if os.name == "nt":
                os.startfile(d)          # noqa: PTH — открыть в проводнике
            return h._json({"ok": True, "path": d})
        if sub == "delete":
            return h._json({"ok": True, "n": delete_items(spec.get("paths") or [])})
    except GenError as e:
        return h._json({"ok": False, "msg": str(e)}, 400)
    except Exception as e:
        return h._json({"ok": False, "msg": "%s: %s" % (type(e).__name__, e)}, 500)
    return h._json({"ok": False, "msg": "unknown"}, 404)
