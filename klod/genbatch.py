# -*- coding: utf-8 -*-
"""Пакетная обработка — «выбрал папку, написал промпт, лёг спать».

Одна инструкция (промпт) применяется ко всем файлам папки — в нескольких вариантах,
очередью на всю ночь. Задача фотографа: выбрал 300 снимков, оставил на ночь,
с утра всё обработано.

Что делает пакет (kind):
  t2i     — отдельный промпт на каждой строке превращается в серию картинок;
  edit    — нейросеть правит каждое фото по описанию (Ideogram 4.6 либо SDXL/FLUX-модель, img2img);
            по умолчанию размер результата = размер исходника: нетронутые участки берутся из
            оригинала в полном разрешении, изменённые — увеличиваются из результата
  video   — каждое фото (или первый кадр видеофайла) оживляется в ролик Wan 2.2 по описанию движения
  color   — цветокоррекция / лёгкая ретушь без нейросети (Pillow, секунды, пиксели не перерисовываются)
  collage — отдельная страница коллажа из каждой фотографии, без нейросети
  upscale — увеличение нейросетью (модель из ComfyUI/models/upscale_models)

Ночной режим: состояние пакета — JSON-файл (пишется после каждого файла), пауза/стоп,
продолжение после закрытия окна, останов после N ошибок подряд, отчёт рядом с результатами,
по желанию — сон/выключение компьютера, когда всё готово.

HTTP — под /api/gen/x/batch/... (диспетчер klod.genext), значит НЕ нужно править klod.gen.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid

from PIL import Image, ImageOps

from .config import cfg
from . import gen, genimg

BL = threading.RLock()
CUR = {"b": None, "j": None, "thread": None}   # текущий пакет (один за раз — видеокарта одна)
_ALLOW = set()                                 # папки, из которых можно показывать превью
_TH = {}                                       # превью: path -> (mtime, size, bytes)
_RESUMED = [False]
_ALL = {"mt": None, "list": None}              # кэш списка пакетов по mtime папки состояния
_UNSAVED = {}  # последнее состояние при отказе и основной, и резервной записи

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".jfif", ".gif", ".avif")
VID_EXT = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".mts", ".m2ts", ".3gp")
HEIC_EXT = (".heic", ".heif")
SKIP_DIRS = {"$recycle.bin", "system volume information", ".git", "node_modules", "__pycache__",
             ".thumbnails", "обработанные"}
MAX_ITEMS = 5000
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

KINDS = {
    "t2i":     {"title": "✨ Картинки по описаниям", "short": "картинки", "prompt": True, "variants": True,
                "comfy": True, "video_src": False},
    "edit":    {"title": "🖼 Поправить фото", "short": "правка фото", "prompt": True, "variants": True,
                "comfy": True, "video_src": False},
    "collage": {"title": "📇 Коллажи", "short": "коллажи", "prompt": False, "variants": False,
                "comfy": False, "video_src": False},
    "video":   {"title": "🎬 Оживить в видео", "short": "видео", "prompt": True, "variants": True,
                "comfy": True, "video_src": True},
    "color":   {"title": "🎛 Цвет и свет", "short": "обработка", "prompt": False, "variants": False,
                "comfy": False, "video_src": False},
    "upscale": {"title": "🔍 Увеличить", "short": "увеличение", "prompt": False, "variants": False,
                "comfy": True, "video_src": False},
}
# сколько секунд занимает один результат (после загрузки модели) и первая загрузка — для оценки времени
SEC_PER_UNIT = {"ideogram": 45, "qwen": 150, "sdxl": 110, "flux": 240, "wan": 2700, "color": 1.5, "upscale": 12}
LOAD_SEC = {"ideogram": 200, "qwen": 200, "sdxl": 100, "flux": 240, "wan": 260, "color": 0, "upscale": 15}


# ====================================================================== мелочи

def _log(b, msg):
    with BL:
        b["log"].append("[%s] %s" % (time.strftime("%H:%M"), msg))
        b["log"] = b["log"][-80:]


def fmt_dur(sec):
    sec = max(0, int(sec or 0))
    if sec >= 5400:
        return "%d ч %02d мин" % (sec // 3600, sec % 3600 // 60)
    if sec >= 60:
        m, s = divmod(sec, 60)
        return "%d мин" % m if (m >= 10 or not s) else "%d мин %02d с" % (m, s)
    return "%d с" % sec


def _nat(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s or "")]


def _norm(d):
    return os.path.normpath(d).lower() if d else ""


def _allow_dir(d):
    if d and os.path.isdir(d):
        with BL:
            _ALLOW.add(_norm(d))


def _under_allowed(p):
    pp = _norm(p)
    if not pp:
        return False
    for d in _ALLOW:
        if pp == d or pp.startswith(d.rstrip("\\/") + os.sep):
            return True
    return False


def _ffmpeg():
    for cand in (cfg("ffmpeg", ""), shutil.which("ffmpeg"),
                 os.path.expandvars(r"%LOCALAPPDATA%\hermes\tools\ffmpeg-9.0.1-win32-x64\bin\ffmpeg.exe")):
        if cand and os.path.isfile(cand):
            return cand
    return "ffmpeg"


def _state_dir():
    d = os.path.join(gen.gen_root(), "batch")
    os.makedirs(d, exist_ok=True)
    return d


def _state_path(bid):
    return os.path.join(_state_dir(), bid + ".json")


class _SaveError(gen.GenError):
    """Сбой записи пакета, а не обработки отдельного изображения."""


def _replace_state(src, dst):
    waits = iter((0.02, 0.05, 0.1))
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            delay = next(waits, None)
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)


def _save(b):
    with BL:
        b["touched"] = time.time()
        data = {k: v for k, v in b.items() if not k.startswith("_")}
        try:
            p = _state_path(b["id"])
            tmp, backup = p + ".tmp", p + ".pending"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            # Если уже есть резерв, сначала обновляем его. После успешного
            # переноса в основной файл старый резерв не может затенить новый JSON.
            if os.path.exists(backup):
                _replace_state(tmp, backup)
                tmp = backup
            try:
                _replace_state(tmp, p)
            except PermissionError:
                if not os.path.isfile(p):
                    raise
                if tmp != backup:
                    _replace_state(tmp, backup)
        except OSError as exc:
            raise _SaveError("Не удалось сохранить прогресс пакета. Проверьте свободное место "
                             "и права записи в папку данных.") from exc
        _UNSAVED.pop(b["id"], None)
        _ALL["mt"] = None
        _allow_dir(b.get("src_root"))
        _allow_dir(b.get("out_dir"))


def _load(bid):
    with BL:
        if bid in _UNSAVED:
            return _UNSAVED[bid]
        p = _state_path(bid)
        backup = p + ".pending"
        try:
            with open(backup if os.path.isfile(backup) else p, encoding="utf-8") as f:
                b = json.load(f)
        except (OSError, ValueError):
            return None
    _allow_dir(b.get("src_root"))
    _allow_dir(b.get("out_dir"))
    return b


def _load_all():
    d = _state_dir()
    with BL:
        try:
            mt = os.path.getmtime(d)
        except OSError:
            return []
        if _ALL["mt"] == mt and _ALL["list"] is not None:
            return list(_ALL["list"])
    out = []
    try:
        for fn in os.listdir(d):
            if fn.endswith(".json"):
                b = _load(fn[:-5])
                if b:
                    out.append(b)
    except OSError:
        pass
    out.sort(key=lambda b: b.get("created") or 0, reverse=True)
    with BL:
        _ALL["mt"], _ALL["list"] = mt, out
        for b in out:
            _allow_dir(b.get("src_root"))
            _allow_dir(b.get("out_dir"))
    return list(out)


def serving_dirs():
    """Папки с результатами пакетов — webui.allowed_media_dirs() отдаёт их через /file?p=."""
    dirs = set()
    for b in _load_all():
        if b.get("out_dir") and os.path.isdir(b["out_dir"]):
            dirs.add(_norm(b["out_dir"]))
    with BL:
        b = CUR["b"]
    if b and b.get("out_dir") and os.path.isdir(b["out_dir"]):
        dirs.add(_norm(b["out_dir"]))
    return [d + os.sep for d in dirs]


# ====================================================================== описание задачи

def _norm_spec(spec):
    s = dict(spec or {})
    kind = s.get("kind") or "edit"
    if kind not in KINDS:
        raise gen.GenError("Неизвестный режим пакета: %s" % kind)
    s["kind"] = kind
    prompt = (s.get("prompt") or "").strip()
    if KINDS[kind]["prompt"] and len(prompt) < 3:
        raise gen.GenError("Напиши, что сделать с каждым файлом — это описание применяется ко всем.")
    s["prompt"] = prompt
    s["negative"] = (s.get("negative") or "").strip()
    variants = max(1, min(4, int(s.get("variants") or 1))) if KINDS[kind]["variants"] else 1
    s["variants"] = variants
    seed = s.get("seed")
    try:
        s["seed"] = int(seed) if seed not in (None, "", "random") else None
    except (TypeError, ValueError):
        s["seed"] = None
    if kind in ("t2i", "edit"):
        eng = gen.engine_by_id(s.get("engine") or "ideogram")
        cap = "t2i" if kind == "t2i" else "edit"
        if cap not in eng.get("caps", []):
            raise gen.GenError("Модель «%s» не подходит для этого режима — выбери другую." % eng["name"])
        if not eng["available"]:
            raise gen.GenError("Модель «%s» не готова: нет файлов %s." % (eng["name"], ", ".join(eng["missing"])))
        s["engine"] = eng["id"]
    if kind == "t2i":
        ratios = {r[0] for r in gen.RATIOS}
        s["ratio"] = s.get("ratio") if s.get("ratio") in ratios else "2:3"
        try:
            s["mp"] = max(0.2, min(4.0, float(s.get("mp") or eng.get("default_mp") or 0.8)))
        except (TypeError, ValueError):
            s["mp"] = eng.get("default_mp") or 0.8
    if kind == "collage":
        c = dict(s.get("collage") or {})
        s["collage"] = {
            "layout": c.get("layout") if c.get("layout") in genimg.LAYOUTS else "auto",
            "style": c.get("style") if c.get("style") in genimg.STYLES and c.get("style") != "ai" else "watercolor",
            "title": str(c.get("title") or "")[:160], "subtitle": str(c.get("subtitle") or "")[:240],
            "format": c.get("format") if c.get("format") in genimg.PAGE else "a4l",
            "font": c.get("font") if c.get("font") in genimg.FONTS else "segoe",
        }
    if kind == "video":
        eng = gen.engine_by_id("wan")
        if not eng["available"]:
            raise gen.GenError("Видео делает Wan 2.2, а её файлы не найдены: %s." % ", ".join(eng["missing"]))
        s["engine"] = "wan"
    if kind == "color":
        allowed = {f[0] for f in genimg.COLOR_FIELDS}
        s["color"] = {k: v for k, v in (s.get("color") or {}).items() if k in allowed}
        if not s["color"]:
            raise gen.GenError("Выбери обработку (пресет или настройки цвета).")
    if kind == "upscale":
        up = s.get("upscale") or {}
        if not upscale_models():
            raise gen.GenError("В папке ComfyUI\\models\\upscale_models нет модели увеличения "
                               "(напр. 4x-ClearRealityV1.pth).")
        s["upscale"] = {"factor": 4 if int(up.get("factor") or 2) == 4 else 2,
                        "model": (up.get("model") if up.get("model") in upscale_models() else None) or upscale_models()[0]}
    o = s.get("output") or {}
    fmt = "png" if o.get("format") == "png" else "jpg"
    s["output"] = {"mode": "custom" if o.get("mode") == "custom" else "auto",
                   "folder": (o.get("folder") or "").strip(), "format": fmt,
                   "quality": max(70, min(100, int(o.get("quality") or 95))),
                   "overwrite": bool(o.get("overwrite"))}
    if s["output"]["mode"] == "custom" and not s["output"]["folder"]:
        raise gen.GenError("Укажи папку, куда сохранить результаты.")
    s["orig_size"] = bool(s.get("orig_size", True)) if kind == "edit" else False

    def num(v, default, lo, hi, as_int=False):
        try:
            x = float(v) if str(v).strip() != "" else float(default)
        except (TypeError, ValueError):
            x = float(default)
        x = max(lo, min(hi, x))
        return int(round(x)) if as_int else x

    s["keep"] = num(s.get("keep"), 15, 3, 40)
    s["denoise"] = num(s.get("denoise"), 0.6, 0.2, 0.95)
    s["magic"] = bool(s.get("magic"))
    steps = str(s.get("steps") or "").strip()
    s["steps"] = int(float(steps)) if re.match(r"^\d+$", steps) and 4 <= int(steps) <= 80 else None
    s["resume"] = bool(s.get("resume", True))
    s["max_errors"] = max(1, min(50, int(s.get("max_errors") or 5)))
    s["pause_sec"] = max(0, min(120, int(s.get("pause_sec") or 0)))
    s["after"] = s.get("after") if s.get("after") in ("nothing", "sleep", "shutdown") else "nothing"
    try:
        s["limit"] = max(0, int(s.get("limit") or 0))
    except (TypeError, ValueError):
        s["limit"] = 0
    src = s.get("source") or {}
    s["source"] = {"folder": (src.get("folder") or "").strip(), "files": [f for f in (src.get("files") or []) if f],
                   "recursive": bool(src.get("recursive")), "videos": bool(src.get("videos"))}
    return s


def estimate(spec, n_files=None):
    """Сколько займёт пакет: единицы = файлы × варианты."""
    kind = spec.get("kind") or "edit"
    fam = kind
    if kind in ("t2i", "edit"):
        try:
            fam = gen.engine_by_id(spec.get("engine") or "ideogram")["family"]
        except gen.GenError:
            fam = "sdxl"
    elif kind == "video":
        fam = "wan"
    per = SEC_PER_UNIT.get(fam, 100)
    load = LOAD_SEC.get(fam, 60)
    variants = max(1, min(4, int(spec.get("variants") or 1))) if KINDS.get(kind, {}).get("variants") else 1
    n = int(n_files or 0)
    units = n * variants
    pause = max(0, min(120, int(spec.get("pause_sec") or 0)))
    total = (load if n else 0) + units * (per + pause)
    return {"units": units, "per_unit": per, "load": load if n else 0, "total": total, "text": fmt_dur(total),
            "variants": variants}


# ====================================================================== поиск файлов

def _kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMG_EXT:
        return "image"
    if ext in VID_EXT:
        return "video"
    return None


def scan(spec):
    """Что лежит в источнике: список файлов + счётчики + превью + оценка времени."""
    s = spec or {}
    kind = s.get("kind") or "edit"
    if kind == "t2i":
        prompts = [x.strip() for x in (s.get("prompt") or "").splitlines() if x.strip()][:MAX_ITEMS]
        root = ((s.get("output") or {}).get("folder") or "").strip() or _state_dir()
        items = [{"path": "", "rel": "", "stem": "prompt_%03d" % (i + 1), "ext": "", "type": "prompt",
                  "size": 0, "prompt": text} for i, text in enumerate(prompts)]
        return {"ok": True, "root": root, "items": items, "n": len(items), "images": 0, "videos": 0,
                "heic": 0, "other_vid": 0, "unread": 0, "dropped": 0, "bytes": 0,
                "est": estimate(s, len(items))}
    src = s.get("source") or {}
    root = (src.get("folder") or "").strip()
    files = [f for f in (src.get("files") or []) if f]
    want_video = kind == "video" and bool(src.get("videos"))
    items, heic, other_vid, unread = [], 0, 0, 0
    if files:
        if not root or not os.path.isdir(root):
            root = os.path.dirname(os.path.normpath(files[0]))
        for f in files:
            p = os.path.normpath(f)
            if not os.path.isfile(p):
                unread += 1
                continue
            k = _kind_of(p)
            if k == "video" and not want_video:
                other_vid += 1
                continue
            if k is None:
                if os.path.splitext(p)[1].lower() in HEIC_EXT:
                    heic += 1
                else:
                    unread += 1
                continue
            items.append(_scan_item(p, root))
    else:
        if not root:
            raise gen.GenError("Выбери папку с файлами.")
        root = os.path.normpath(root)
        if not os.path.isdir(root):
            raise gen.GenError("Папка не найдена: %s" % root)
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d.lower() not in SKIP_DIRS and not os.path.exists(os.path.join(dp, d, ".klod_batch_out"))
                      and not d.lower().startswith("$")]
            if not src.get("recursive") and os.path.normpath(dp) != root:
                dns[:] = []
                continue
            for fn in fns:
                p = os.path.join(dp, fn)
                k = _kind_of(p)
                if k == "video" and not want_video:
                    other_vid += 1
                    continue
                if k is None:
                    if fn.lower().endswith(HEIC_EXT):
                        heic += 1
                    continue
                items.append(_scan_item(p, root))
                if len(items) > MAX_ITEMS * 3:
                    break
            if len(items) > MAX_ITEMS * 3:
                break
    items.sort(key=lambda it: (_nat(it["rel"]), _nat(it["stem"])))
    dropped = max(0, len(items) - MAX_ITEMS)
    items = items[:MAX_ITEMS]
    _allow_dir(root)
    n_img = sum(1 for it in items if it["type"] == "image")
    n_vid = len(items) - n_img
    return {"ok": True, "root": root, "items": items, "n": len(items), "images": n_img, "videos": n_vid,
            "heic": heic, "other_vid": other_vid, "unread": unread, "dropped": dropped,
            "bytes": sum(it["size"] for it in items),
            "est": estimate(s, len(items))}


def _scan_item(path, root):
    rel = ""
    try:
        r = os.path.relpath(path, root)
        if not r.startswith(".."):
            rd = os.path.dirname(r)
            rel = "" if rd in (".", "") else rd
    except ValueError:
        rel = ""
    stem, ext = os.path.splitext(os.path.basename(path))
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    return {"path": path, "rel": rel, "stem": stem, "ext": ext.lower(), "type": _kind_of(path), "size": size}


def upscale_models():
    d = os.path.join(gen.models_dir(), "upscale_models")
    try:
        return sorted(f for f in os.listdir(d) if f.lower().endswith((".pth", ".pt", ".safetensors", ".ckpt")))
    except OSError:
        return []


# ====================================================================== файлы результатов

def _target(b, it, v):
    s = b["spec"]
    ext = ".mp4" if s["kind"] == "video" else (".jpg" if s["output"]["format"] == "jpg" else ".png")
    name = it["stem"] + ("_v%d" % v) + ext
    return os.path.join(b["out_dir"], it["rel"], name)


def _meta_of(src):
    """EXIF/ICC исходника — чтобы результат фотографа помнил дату съёмки, камеру и профиль."""
    exif = icc = None
    try:
        with Image.open(src) as s0:
            icc = s0.info.get("icc_profile")
            raw = s0.info.get("exif")
            if raw:
                ex = Image.Exif()
                ex.load(raw)
                ex[0x0112] = 1                       # пиксели уже повернуты — ориентацию сбрасываем
                exif = ex.tobytes()
    except Exception:
        pass
    return exif, icc


def _save_photo(im, dst, src, fmt="jpg", quality=95):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    exif, icc = _meta_of(src)
    kw = {}
    if icc:
        kw["icc_profile"] = icc
    if exif:                      # exif=None Pillow не понимает — ключ передаём только с настоящими данными
        kw["exif"] = exif
    if fmt == "jpg":
        im.convert("RGB").save(dst, "JPEG", quality=int(quality), optimize=True, progressive=True, **kw)
    else:
        im.save(dst, "PNG", **kw)
    return dst


def _restore_size(im, orig_path, blend=True):
    """Вернуть полное разрешение и убрать швы/шумовые артефакты вокруг правки."""
    if not blend:
        try:
            orig = genimg.load(orig_path)
            return im.resize(orig.size, Image.LANCZOS) if orig.size != im.size else im
        except Exception:
            return im
    try:
        return genimg.restore_edit(orig_path, im, keep=26)
    except Exception:
        try:
            orig = genimg.load(orig_path)
            return im.resize(orig.size, Image.LANCZOS) if orig.size != im.size else im
        except Exception:
            return im


def _first_file(files):
    for f in files or []:
        if not isinstance(f, dict):
            continue
        src = os.path.join(cfg("comfy_output"), f.get("subfolder", "") or "", f.get("filename", ""))
        if os.path.isfile(src):
            return src
    return None


def _finish_edit(b, it, src_file, dst):
    s = b["spec"]
    eng = gen.engine_by_id(s["engine"])
    im = genimg.load(src_file)
    if s.get("orig_size"):
        im = _restore_size(im, it["path"], blend=eng["family"] == "ideogram")
    return _save_photo(im, dst, it["path"], s["output"]["format"], s["output"]["quality"])


def _finish_video(b, it, src_file, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src_file, dst)
    return dst


def _finish_upscale(b, it, src_file, dst):
    s = b["spec"]
    return _save_photo(genimg.load(src_file), dst, it["path"], s["output"]["format"], s["output"]["quality"])


def _prompt_for(b, it):
    """{имя} в промпте заменяется на имя файла без расширения."""
    p = it.get("prompt") or b["spec"].get("prompt") or ""
    return p.replace("{имя}", it["stem"]).replace("{name}", it["stem"])


# ====================================================================== один результат

def _unit(b, it, j, v):
    """Обработать файл it, вариант v. Возвращает путь результата или 'skip'."""
    from . import tools
    s = b["spec"]
    kind = s["kind"]
    dst = _target(b, it, v)
    if not s["output"]["overwrite"] and os.path.isfile(dst) and os.path.getsize(dst) > 0:
        return "skip"
    tag = "%s_%d_v%d" % (b["id"][:8], it["i"], v)
    seed = (s["seed"] + (v - 1) + it["i"]) if s.get("seed") is not None else gen._seed_of({})
    proxy = {"id": "%s_%d" % (b["id"][:8], it["i"])}      # уникальное имя постановочного файла в ComfyUI/input
    gen._set_text(j, "Файл %d из %d · вариант %d из %d · %s" % (it["i"] + 1, len(b["items"]), v, s["variants"],
                                                             it["stem"] + it["ext"]))
    if kind == "color":
        gen._set_text(j, "Обрабатываю %s" % (it["stem"] + it["ext"]))
        im = genimg.color_apply(genimg.load(it["path"]), s.get("color") or {})
        return _save_photo(im, dst, it["path"], s["output"]["format"], s["output"]["quality"])
    if kind == "collage":
        c = s["collage"]
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        title = c["title"].replace("{имя}", it["stem"]).replace("{name}", it["stem"])
        target = dst
        if s["output"]["format"] == "jpg":
            target = dst + ".tmp.png"
        genimg.collage([it["path"]], target, layout=c["layout"], style=c["style"], title=title,
                       subtitle=c["subtitle"], fmt=c["format"], font=c["font"])
        if target != dst:
            _save_photo(genimg.load(target), dst, it["path"], "jpg", s["output"]["quality"])
            os.remove(target)
        return dst
    if kind == "t2i":
        eng = gen.engine_by_id(s["engine"])
        fam = eng["family"]
        gen._unload_other_family(fam)
        w, h = gen.fit_size(s.get("ratio"), s.get("mp"), eng.get("multiple") or 16, eng.get("max_mp") or 1.1)
        prompt = _prompt_for(b, it)
        negative = (s.get("negative") or eng.get("default_negative") or "").strip()
        steps = int(s.get("steps") or eng.get("steps") or 28)
        magic = bool(s.get("magic")) and bool(eng.get("magic"))
        prefix = "klod_gen/" + tag
        if fam == "ideogram":
            g, labels, sn, ss = gen.graph_ideogram_t2i(prompt, w, h, seed, magic, prefix)
            load_nodes = gen.IDEO_LOAD_NODES
        elif fam == "qwen":
            g, labels, sn, ss = gen.graph_qwen_t2i(prompt, negative, w, h, seed, steps, prefix)
            load_nodes = ["451", "453", "480"]
        elif fam == "flux":
            g, labels, sn, ss = gen.graph_flux_t2i(eng, prompt, w, h, seed, steps, prefix)
            load_nodes = ["3"]
        else:
            g, labels, sn, ss = gen.graph_ckpt_t2i(eng, prompt, negative, w, h, seed, steps,
                                                  float(eng.get("cfg") or 5.0), prefix)
            load_nodes = ["3"]
        files, _cap = gen.submit_and_wait(g, j, labels, sn, ss, load_nodes=load_nodes)
        src = _first_file(files)
        if not src:
            raise gen.GenError("ComfyUI не вернул готовый файл.")
        return _save_photo(genimg.load(src), dst, src, s["output"]["format"], s["output"]["quality"])
    if kind == "edit":
        eng = gen.engine_by_id(s["engine"])
        fam = eng["family"]
        gen._unload_other_family(fam)
        if fam == "ideogram":
            name = gen._stage(proxy, it["path"], 1, 1.3)
            keep = max(3.0, min(40.0, float(s.get("keep") or 15.0)))
            magic = bool(s.get("magic")) and bool(eng.get("magic"))
            g, labels, sn, ss = gen.graph_ideogram_edit(_prompt_for(b, it), [name], magic, seed, "klod_gen/" + tag, keep)
            files, _cap = gen.submit_and_wait(g, j, labels, sn, ss, load_nodes=gen.IDEO_LOAD_NODES)
        else:
            name = gen._stage(proxy, it["path"], 1, 1.1)
            steps = int(s.get("steps") or eng.get("steps") or 28)
            denoise = max(0.2, min(0.95, float(s.get("denoise") if s.get("denoise") is not None else 0.6)))
            negative = (s.get("negative") or eng.get("default_negative") or "").strip()
            if hasattr(gen, "graph_flux_img2img") and fam == "flux":
                g, labels, sn, ss = gen.graph_flux_img2img(eng, _prompt_for(b, it), name, seed, steps, denoise, "klod_gen/" + tag)
            else:
                g, labels, sn, ss = gen.graph_ckpt_img2img(eng, _prompt_for(b, it), negative, name, seed, steps,
                                                           float(eng.get("cfg") or 5.0), denoise, "klod_gen/" + tag)
            files, _cap = gen.submit_and_wait(g, j, labels, sn, ss, load_nodes=["3"])
        src = _first_file(files)
        if not src:
            raise gen.GenError("ComfyUI не вернул готовый файл.")
        return _finish_edit(b, it, src, dst)
    if kind == "video":
        gen._unload_other_family("wan")
        frame = "klod_%s_frame.png" % tag
        src_frame = it["path"]
        if it["type"] == "video":
            fd = os.path.join(_state_dir(), "frames")
            os.makedirs(fd, exist_ok=True)
            src_frame = os.path.join(fd, tag + ".png")
            try:
                r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", it["path"], "-frames:v", "1", src_frame],
                                   capture_output=True, timeout=180, creationflags=NO_WINDOW)
            except Exception as e:
                raise gen.GenError("ffmpeg не смог взять кадр из видео: %s" % e)
            if r.returncode != 0 or not os.path.isfile(src_frame):
                raise gen.GenError("ffmpeg не смог взять кадр из видео (файл повреждён или формат не поддерживается).")
        genimg.video_frame(src_frame, os.path.join(gen._comfy_input(), frame))
        g, labels, sn, ss = gen.graph_wan_video(frame, _prompt_for(b, it), seed, tag)
        gen._set_text(j, "Отправляю ролик в ComfyUI…")
        files, _cap = gen.submit_and_wait(g, j, labels, sn, ss, {"13": "Движение", "14": "Детали"},
                                          load_nodes=["1", "2", "7", "10"], timeout=7200)
        src = _first_file(files)
        if not src:      # страховка как в gen.run_video: свежий mp4 в output/video
            base = os.path.join(cfg("comfy_output"), "video")
            cands = sorted((os.path.join(dp, f) for dp, _, fs in os.walk(base) for f in fs
                            if f.lower().endswith(".mp4") and os.path.getmtime(os.path.join(dp, f)) > j["t0"] - 5),
                           key=os.path.getmtime, reverse=True)
            src = cands[0] if cands else None
        if not src:
            raise gen.GenError("Видео не нашлось в папке вывода ComfyUI.")
        return _finish_video(b, it, src, dst)
    if kind == "upscale":
        up = s["upscale"]
        factor = int(up.get("factor") or 2)
        staged = gen._stage(proxy, it["path"], 1, 10 if factor == 2 else 5, 0)
        try:
            with Image.open(os.path.join(gen._comfy_input(), staged)) as s0:
                w0, h0 = s0.size
        except Exception:
            w0, h0 = 1024, 1024
        g = {
            "1": {"class_type": "LoadImage", "inputs": {"image": staged}},
            "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": up["model"]}},
            "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
            "4": {"class_type": "ImageScale", "inputs": {"image": ["3", 0], "upscale_method": "lanczos",
                                                          "width": w0 * factor, "height": h0 * factor, "crop": "disabled"}},
            "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": "klod_gen/" + tag}},
        }
        labels = {"1": "Читаю фото", "2": "Загружаю модель увеличения", "3": "Увеличиваю ×%d" % factor,
                  "4": "Подгоняю размер", "5": "Сохраняю"}
        files, _cap = gen.submit_and_wait(g, j, labels, [], [], load_nodes=["2"])
        src = _first_file(files)
        if not src:
            raise gen.GenError("ComfyUI не вернул готовый файл.")
        return _finish_upscale(b, it, src, dst)
    raise gen.GenError("Неизвестный режим пакета: %s" % kind)


def _reclaim(b, it):
    """После перезапуска приложения: вариант, который был в работе, мог успеть досчитаться в ComfyUI."""
    pid = it.get("pid")
    v = it.get("vdone", 0) + 1
    if not pid or v > b["spec"]["variants"]:
        return False
    try:
        h = gen._get_json(gen._comfy() + "/history/" + pid, timeout=15)
    except Exception:
        return False
    rec = (h or {}).get(pid) or {}
    if (rec.get("status") or {}).get("status_str") != "success":
        return False
    files = []
    for _node, out in (rec.get("outputs") or {}).items():
        for key in ("images", "gifs", "video", "audio"):
            for f in out.get(key) or []:
                if isinstance(f, dict):
                    files.append(dict(f, _key=key))
    src = _first_file(files)
    if not src:
        return False
    dst = _target(b, it, v)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    kind = b["spec"]["kind"]
    if kind == "edit":
        _finish_edit(b, it, src, dst)
    elif kind == "t2i":
        _save_photo(genimg.load(src), dst, src, b["spec"]["output"]["format"], b["spec"]["output"]["quality"])
    elif kind == "upscale":
        _finish_upscale(b, it, src, dst)
    it["out"] = (it.get("out") or []) + [dst]
    it["vdone"] = v
    it["pid"] = None
    _log(b, "Забрал из ComfyUI готовый результат: %s" % (it["stem"] + "_v%d" % v))
    return True


# ====================================================================== поток пакета

def _occupy(j):
    gen.ensure_listener()
    with gen.LOCK:
        if gen.ACTIVE is not None and gen.ACTIVE.get("state") in ("queued", "running"):
            raise gen.GenError("Уже идёт другая генерация — дождись её окончания и запусти пакет снова.")
        gen.ACTIVE = j


def _busy_elsewhere():
    with gen.LOCK:
        a = gen.ACTIVE
        return a is not None and a.get("state") in ("queued", "running") and a.get("kind") != "batch"


def _launch(bid):
    with BL:
        t = CUR["thread"]
        if t is not None and t.is_alive():
            raise gen.GenError("Другой пакет уже идёт — дождись его или останови.")
        CUR["thread"] = threading.Thread(target=_run, args=(bid,), daemon=True, name="gen-batch-" + bid[:6])
        CUR["thread"].start()


def start(spec):
    s = _norm_spec(spec)
    meta = scan(s)
    if not meta["n"]:
        if s["kind"] == "t2i":
            raise gen.GenError("Добавь хотя бы один непустой промпт — по одному на строку.")
        raise gen.GenError("В выбранном месте нет подходящих файлов (нужны JPG, PNG, WEBP%s)."
                           % (", MP4/MOV" if s["kind"] == "video" else ""))
    if s.get("limit"):
        meta["items"] = meta["items"][:s["limit"]]
    if _busy_elsewhere():
        raise gen.GenError("Сейчас идёт другая генерация — дождись её окончания и запусти пакет снова.")
    created = time.time()
    o = s["output"]
    out_dir = os.path.normpath(o["folder"]) if o["mode"] == "custom" else \
        os.path.join(meta["root"], "обработанные", time.strftime("%Y-%m-%d %H%M", time.localtime(created)))
    if os.path.isfile(out_dir):
        raise gen.GenError("Папка результатов занята файлом: %s" % out_dir)
    items = []
    for i, it in enumerate(meta["items"]):
        items.append(dict(it, i=i, status="pending", out=[], error=None, el=0.0, vdone=0, pid=None))
    k = KINDS[s["kind"]]
    b = {"id": uuid.uuid4().hex[:12], "created": created, "touched": created, "state": "queued", "kind": s["kind"],
         "title": "%s: %d файл(ов)" % (k["short"], len(items)), "spec": s, "src_root": meta["root"],
         "out_dir": out_dir, "items": items, "units": len(items) * s["variants"],
         "stats": {"files": len(items), "units": len(items) * s["variants"], "done": 0, "ok": 0, "err": 0, "skip": 0},
         "log": [], "started": None, "finished": None, "active": 0.0, "eta": None, "cur": None, "error": None,
         "stop": False, "pause": False, "streak": 0, "spu": None, "times": [], "resumed": 0}
    _save(b)
    _launch(b["id"])
    return b["id"]


def _finish_item(b, it, j, status, error=None, made=0):
    with BL:
        st = b["stats"]
        st["done"] += 1 if status != "pending" else 0
        if status == "done" and made == 0:
            st["skip"] += 1                 # всё уже было готово — ничего не считали
        elif status == "done":
            st["ok"] += 1
        elif status == "error":
            st["err"] += 1
        it["status"] = status
        it["error"] = error
        if status in ("done", "error"):
            b["times"] = (b["times"] + [it["el"]])[-12:]
            b["spu"] = sum(b["times"]) / float(len(b["times"]))
        left = b["units"] - sum(x["vdone"] for x in b["items"])
        b["eta"] = int(left * b["spu"]) if b.get("spu") and status != "pending" else b.get("eta")
        j["current"] = min(b["units"], sum(x["vdone"] for x in b["items"]) + 1)
        j["total"] = b["units"]
    _save(b)


def _cleanup_staged(b):
    d = gen._comfy_input()
    pre = "klod_%s_" % b["id"][:8]
    try:
        for fn in os.listdir(d):
            if fn.startswith(pre) and fn.lower().endswith(".png"):
                try:
                    os.remove(os.path.join(d, fn))
                except OSError:
                    pass
    except OSError:
        pass


def _item(b, it, j):
    from . import tools
    s = b["spec"]
    variants = s["variants"]
    if it["status"] == "running" and _reclaim(b, it):
        _finish_item(b, it, j, "done", None, 1)
        return
    it["status"] = "running"
    it["error"] = None
    made = 0
    t0 = time.time()
    try:
        while it["vdone"] < variants:
            if b["stop"] or b["pause"]:
                break
            v = it["vdone"] + 1
            it["pid"] = None
            gen._set_text(j, "Файл %d из %d · вариант %d из %d" % (it["i"] + 1, len(b["items"]), v, variants))
            res = None
            if s["kind"] not in ("color", "collage"):
                # prompt_id появится после отправки графа: запоминаем, чтобы после перезапуска забрать результат
                orig_post = gen._post_prompt

                def _post(graph, _orig=orig_post):
                    pid = _orig(graph)
                    with BL:
                        it["pid"] = pid
                        _save(b)
                    return pid
                gen._post_prompt = _post
                try:
                    res = _unit(b, it, j, v)
                finally:
                    gen._post_prompt = orig_post
            else:
                res = _unit(b, it, j, v)
            it["pid"] = None
            if res == "skip":
                pass                                # уже обработано раньше — пропускаем
            else:
                it["out"] = it["out"] + [res]
                made += 1
            it["vdone"] = v
            it["el"] = round(it["el"] + time.time() - t0, 1)
            with BL:
                b["streak"] = 0
            # Последний вариант сохраняется в _finish_item вместе со статистикой.
            if it["vdone"] < variants:
                _save(b)
                if s.get("pause_sec"):
                    time.sleep(s["pause_sec"])
    except tools.Stopped:
        it["status"] = "pending"
    except _SaveError:
        raise
    except gen.GenError as e:
        it["status"] = "error"
        it["error"] = str(e)
        _log(b, "Ошибка: %s — %s" % (it["stem"] + it["ext"], str(e)[:300]))
        _after_error(b, j, str(e))
    except Exception as e:
        it["status"] = "error"
        it["error"] = "%s: %s" % (type(e).__name__, e)
        _log(b, "Ошибка: %s — %s: %s" % (it["stem"] + it["ext"], type(e).__name__, str(e)[:300]))
        _after_error(b, j, it["error"])
    else:
        it["status"] = "done"
    it["el"] = round(it["el"] + time.time() - t0, 1)
    it["pid"] = None
    _finish_item(b, it, j, it["status"], it.get("error"), made)


def _after_error(b, j, msg):
    """Ошибка за ошибкой — скорее всего что-то сломалось целиком (не хватило памяти, упал ComfyUI).
    Пробуем перезапустить ComfyUI; не вышло или ошибок подряд слишком много — пакет на паузу."""
    with BL:
        b["streak"] += 1
        streak = b["streak"]
    if "ComfyUI" in msg and KINDS[b["kind"]]["comfy"]:
        try:
            gen.ensure_comfy(j)
        except gen.GenError as e:
            with BL:
                b["pause"] = True
                b["error"] = str(e)
            _log(b, "Пауза: %s" % e)
            return
    if streak >= b["spec"]["max_errors"]:
        with BL:
            b["pause"] = True
            b["error"] = "%d ошибок подряд — остановился, чтобы не портить дальше. Исправь причину (смени модель " \
                         "или уменьши размер) и нажми «Продолжить»." % streak
        _log(b, "Пауза: " + b["error"])


def _run(bid):
    from . import tools
    b = _load(bid)
    if not b:
        return
    with BL:
        if CUR["b"] is not None:
            return
    s = b["spec"]
    kind = s["kind"]
    j = gen.new_job("batch", "📦 " + b["title"])
    j["kind"] = "batch"
    j.update(total=b["units"], current=1, step=0, max=0, spec={"kind": "batch", "batch": s})
    try:
        _occupy(j)
    except gen.GenError as e:
        with BL:
            b["state"] = "error"
            b["error"] = str(e)
        _save(b)
        return
    with BL:
        CUR.update(b=b, j=j, t0=time.time())
        b["state"] = "running"
        b["error"] = None
        b["stop"] = False
        b["pause"] = False
        b["streak"] = 0
        b["started"] = b["started"] or time.time()
        t_run = CUR["t0"]
    gen._set_text(j, "Готовлю пакет…")
    if b.get("resumed"):
        _log(b, "Продолжаю с того места, где остановились")
    else:
        _log(b, "Пакет запущен: %d файл(ов), вариантов: %d" % (len(b["items"]), s["variants"]))
    try:
        os.makedirs(b["out_dir"], exist_ok=True)
        with open(os.path.join(b["out_dir"], ".klod_batch_out"), "w", encoding="utf-8") as f:
            f.write("Результаты пакетной обработки Clone Code. Папку не сканируем как источник.\n")
        if KINDS[kind]["comfy"]:
            gen.ensure_comfy(j)
            gen.free_llm(j, full=(kind != "upscale"))
    except tools.Stopped:
        with BL:
            b["stop"] = True
    except gen.GenError as e:
        with BL:
            b["pause"] = True
            b["error"] = str(e)
        _log(b, "Пауза: %s" % e)
    except Exception as e:
        with BL:
            b["pause"] = True
            b["error"] = "%s: %s" % (type(e).__name__, e)
        _log(b, "Пауза: %s: %s" % (type(e).__name__, e))
    else:
        for it in b["items"]:
            if b["stop"] or b["pause"]:
                break
            if it["status"] in ("done", "error"):
                continue
            with BL:
                b["cur"] = it["i"]
            try:
                _item(b, it, j)
            except _SaveError as exc:
                with BL:
                    if any(x["status"] not in ("done", "error") for x in b["items"]):
                        b.update(pause=True, error=str(exc))
                    _log(b, str(exc))
                break
            if s.get("pause_sec") and it["vdone"] >= s["variants"]:
                time.sleep(s["pause_sec"])
    finally:
        with BL:
            pending = [x for x in b["items"] if x["status"] not in ("done", "error")]
            if b["stop"]:
                b["state"] = "stopped"
            elif b["pause"]:
                b["state"] = "paused"
            else:
                b["state"] = "done" if not pending else "stopped"      # ошибки не мешают «готово» — они в отчёте
            b["cur"] = None
            b["eta"] = None
            b["finished"] = time.time() if b["state"] == "done" else None
            b["active"] = round(b.get("active", 0.0) + time.time() - t_run, 1)
            outs = [p for x in b["items"] for p in x["out"] if os.path.isfile(p)]
            j["files"] = [{"path": p, "url": gen._file_url(p), "name": os.path.basename(p),
                           "type": "video" if p.lower().endswith(".mp4") else "images"} for p in outs[:12]]
            j["state"] = "done" if b["state"] == "done" else ("error" if b["state"] == "error" else "stopped")
            j["text"] = {"done": "Пакет готов", "paused": "Пакет на паузе", "stopped": "Пакет остановлен",
                         "error": "Ошибка"}[b["state"]]
            j["elapsed"] = b["active"]
            j["done_at"] = time.time()
            with gen.LOCK:
                if gen.ACTIVE is j:
                    gen.ACTIVE = None
            CUR["b"] = None
            CUR["t0"] = None
            _log(b, {"done": "Готово: %d результатов" % len(outs), "paused": "Пауза", "stopped": "Остановлен",
                     "error": "Ошибка"}[b["state"]])
            _cleanup_staged(b)
            try:
                _save(b)
            except _SaveError as exc:
                b.update(state="paused", error=str(exc) + " Прогресс остался только в памяти. "
                         "Устраните причину и нажмите «Продолжить» до закрытия приложения.", finished=None)
                _log(b, b["error"])
                j.update(state="error", text=b["error"], error=b["error"])
                _UNSAVED[bid] = b
                _ALL["mt"] = None
            state, after = b["state"], s.get("after")
            # Не отдавать «готово» опросу интерфейса до обновления галереи.
            _write_report(b)
            if state == "done" and outs:
                _gallery_meta(b)
        if state == "done" and after in ("sleep", "shutdown"):
            time.sleep(5)
            _power(after)


def _power(action):
    try:
        if action == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=NO_WINDOW)
        elif action == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "60", "/c", "Clone Code: пакетная обработка завершена"],
                             creationflags=NO_WINDOW)
    except Exception:
        pass


def _write_report(b):
    if not b.get("out_dir") or not os.path.isdir(b["out_dir"]):
        return
    s = b["spec"]
    k = KINDS[s["kind"]]
    outs = [p for x in b["items"] for p in x["out"]]
    errs = [x for x in b["items"] if x["status"] == "error"]
    skips = b["stats"].get("skip", 0)
    eng = ""
    if s["kind"] in ("t2i", "edit"):
        try:
            eng = " · модель: " + gen.engine_by_id(s["engine"])["name"]
        except gen.GenError:
            eng = ""
    fmt = time.strftime("%d.%m.%Y %H:%M")
    lines = [
        "ПАКЕТНАЯ ОБРАБОТКА CLONE CODE — отчёт",
        "Запущен: %s%s" % (time.strftime("%d.%m.%Y %H:%M", time.localtime(b["created"])),
                           ("" if not b.get("finished") else " · закончен: " + time.strftime("%d.%m.%Y %H:%M", time.localtime(b["finished"])))),
        "Режим: %s%s · вариантов на файл: %d" % (k["title"], eng, s["variants"]),
        "Описание (промпт): %s" % (s.get("prompt") or "—"),
    ]
    if s.get("negative"):
        lines.append("Негативный промпт: %s" % s["negative"])
    lines += [
        "Исходники: %s" % b.get("src_root", ""),
        "Результаты: %s" % b["out_dir"],
        "",
        "Итог (%s): результатов — %d, файлов с ошибкой — %d, пропущено (уже было готово) — %d" % (
            {"done": "готово", "paused": "на паузе", "stopped": "остановлен", "error": "ошибка",
             "running": "не закончен", "queued": "не закончен"}.get(b["state"], b["state"]), len(outs), len(errs), skips),
    ]
    if errs:
        lines += ["", "Ошибки:"] + ["  %s — %s" % (x["stem"] + x["ext"], (x.get("error") or "")[:400]) for x in errs[:200]]
    lines += ["", "Файлы:"] + ["  %s  →  %s" % (x["stem"] + x["ext"], ", ".join(os.path.basename(p) for p in x["out"]) or "—")
                              for x in b["items"][:3000]]
    with open(os.path.join(b["out_dir"], "отчёт.txt"), "w", encoding="utf-8-sig") as f:
        f.write("\n".join(lines))
    try:
        with open(os.path.join(b["out_dir"], "batch_report.json"), "w", encoding="utf-8") as f:
            json.dump({"id": b["id"], "state": b["state"], "spec": s, "src_root": b.get("src_root"), "out_dir": b["out_dir"],
                       "stats": b["stats"], "items": b["items"]}, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _gallery_meta(b):
    """Одна запись в «Моих работах» на весь пакет: там хранится промпт и настройки — можно повторить."""
    outs = [p for x in b["items"] for p in x["out"] if os.path.isfile(p)]
    if not outs:
        return
    d = os.path.join(gen.gen_root(), time.strftime("%Y-%m-%d", time.localtime(b.get("finished") or time.time())))
    meta = {"id": b["id"], "kind": "batch", "title": "📦 " + b["title"] + " · " + (b["spec"].get("prompt") or "")[:60],
            "ts": b.get("finished") or time.time(), "files": outs[:12], "caption": b["spec"].get("prompt"),
            "spec": {"kind": "batch", "batch": b["spec"]}, "elapsed": b.get("active"),
            "batch": {"id": b["id"], "out_dir": b["out_dir"], "n": len(outs)}}
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, b["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


# ====================================================================== управление

def _get(bid):
    with BL:
        cur = CUR["b"]
        if cur and cur["id"] == bid:
            return cur
    b = _load(bid)
    if not b:
        raise gen.GenError("Пакет не найден (возможно, его удалили).")
    return b


def _running(b):
    return b["state"] in ("queued", "running")


def pause(bid):
    b = _get(bid)
    with BL:
        if not _running(b):
            raise gen.GenError("Пакет не идёт.")
        b["pause"] = True
        cur = CUR["b"]
    if cur and cur["id"] == bid:
        gen._set_text(CUR["j"], "Пауза после текущего файла…")
    return {"ok": True, "msg": "Закончу текущий файл и встану на паузу."}


def resume(bid):
    b = _get(bid)
    with BL:
        if _running(b):
            return {"ok": True, "msg": "Пакет уже идёт."}
        if not any(x["vdone"] < b["spec"]["variants"] for x in b["items"]):
            if bid in _UNSAVED:
                saved = dict(b, state="done", error=None, finished=time.time())
                _save(saved)
                _write_report(saved)
                _gallery_meta(saved)
                return {"ok": True, "msg": "Прогресс сохранён. Пакет готов."}
            raise gen.GenError("В этом пакете больше нечего делать.")
        for x in b["items"]:
            if x["status"] == "error":
                x["status"] = "pending"          # ошибки пробуем ещё раз
        _save(dict(b, resumed=(b.get("resumed") or 0) + 1, state="queued"))
    _launch(bid)
    return {"ok": True, "msg": "Продолжаю пакет."}


def stop(bid):
    b = _get(bid)
    with BL:
        if not _running(b):
            return {"ok": True, "msg": "Пакет уже не идёт."}
        b["stop"] = True
        cur = CUR["b"]
    if cur and cur["id"] == bid:
        CUR["j"]["stop"] = True
        gen._interrupt()
    return {"ok": True, "msg": "Останавливаю…"}


def remove(bid):
    b = _get(bid)
    with BL:
        cur = CUR["b"]
        if cur and cur["id"] == bid:
            raise gen.GenError("Пакет ещё идёт — сначала останови его.")
        p = _state_path(bid)
        for path in (p, p + ".pending", p + ".tmp"):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        _UNSAVED.pop(bid, None)
        _ALL["mt"] = None
    return {"ok": True, "msg": "Запись о пакете удалена (файлы результатов не тронуты)."}


def summary():
    with BL:
        b = CUR["b"]
        out = {"active": None, "pending": 0}
    if b:
        out["active"] = {"id": b["id"], "state": b["state"], "kind": b["kind"],
                         "done": sum(x["vdone"] for x in b["items"]), "units": b["units"], "text": b.get("cur") is not None}
    for x in _load_all():
        if x["state"] in ("paused", "stopped"):
            out["pending"] += 1
    return out


def maybe_resume():
    """После перезапуска приложения продолжить пакеты с включённым «продолжать после перерыва».
    Вызывается один раз при старте webui (и подстраховкой — из статусного эндпоинта)."""
    if _RESUMED[0]:
        return 0
    _RESUMED[0] = True
    n = 0
    for b in _load_all():
        if b["state"] not in ("running", "queued"):
            continue
        age = time.time() - (b.get("touched") or b["created"])
        if b["spec"].get("resume") and age < 12 * 3600:
            with BL:
                b["resumed"] = (b.get("resumed") or 0) + 1
                b["state"] = "queued"
                _save(b)
            _launch(b["id"])
            n += 1
            break
        with BL:
            b["state"] = "paused"
            b["error"] = "Пакет прерван (окно программы было закрыто). Нажми «Продолжить», чтобы доделать остаток."
            _save(b)
    return n


def _thumb_url(p, size=320):
    return "/api/gen/x/batch/thumb?s=%d&p=%s" % (size, urllib.parse.quote(p))


def _elapsed(b):
    """Сколько пакет уже работал (без простоев на паузе)."""
    with BL:
        e = b.get("active", 0.0)
        if _running(b) and CUR["b"] is not None and CUR["b"]["id"] == b["id"] and CUR.get("t0"):
            e += time.time() - CUR["t0"]
    return round(e, 1)


def view(bid):
    b = _get(bid)
    with BL:
        items = b["items"]
        s = b["spec"]
        V = s["variants"]
        done_u = sum(x["vdone"] for x in items)
        cur = None
        if b.get("cur") is not None and _running(b):
            it = items[b["cur"]]
            cur = {"i": it["i"] + 1, "n": len(items), "name": it.get("prompt") or it["stem"] + it["ext"], "rel": it["rel"],
                   "v": min(V, it["vdone"] + 1), "V": V, "thumb": _thumb_url(it["path"], 480) if it["path"] else None}
        recent = []
        for x in reversed(items):
            for p in reversed(x["out"][-V:]):
                if os.path.isfile(p):
                    recent.append({"path": p, "name": os.path.basename(p), "url": gen._file_url(p),
                                   "thumb": _thumb_url(p, 320), "video": p.lower().endswith(".mp4")})
            if len(recent) >= 8:
                break
        errs = [{"name": x["stem"] + x["ext"], "error": x["error"]} for x in items if x["status"] == "error"][-12:]
        resumable = bid in _UNSAVED or (b["state"] in ("paused", "stopped") and any(x["vdone"] < V for x in items))
        j = CUR["j"] if (CUR["j"] and CUR["b"] and CUR["b"]["id"] == bid) else None
        out = {"ok": True, "id": b["id"], "state": b["state"], "kind": b["kind"], "title": b["title"], "units": b["units"],
               "spec": {k: s.get(k) for k in ("kind", "prompt", "negative", "engine", "variants", "color", "upscale",
                                              "orig_size", "resume", "max_errors", "pause_sec", "after", "seed", "magic",
                                              "keep", "denoise", "limit", "ratio", "mp", "collage")},
               "src_root": b.get("src_root"), "out_dir": b.get("out_dir"), "error": b["error"],
               "stats": dict(b["stats"], done=done_u),
               "pct": int(round(100.0 * done_u / b["units"])) if b["units"] else 100,
               "elapsed": _elapsed(b),
               "eta": b.get("eta") if _running(b) else None,
               "cur": cur, "recent": recent, "errors": errs, "log": b["log"][-14:], "resumable": resumable,
               "engine_name": None, "job": None}
        try:
            if s["kind"] in ("t2i", "edit"):
                out["engine_name"] = gen.engine_by_id(s["engine"])["name"]
        except gen.GenError:
            pass
    if j is not None:
        out["job"] = gen.job_view(j)
    return out


def list_batches(limit=12):
    out = []
    for b in _load_all()[:limit]:
        with BL:
            done_u = sum(x["vdone"] for x in b["items"])
            out.append({"id": b["id"], "created": b.get("created"), "state": b["state"], "kind": b["kind"],
                        "files": len(b["items"]), "units": b["units"], "done": done_u, "err": b["stats"].get("err", 0),
                        "prompt": (b["spec"].get("prompt") or "")[:90], "out_dir": b.get("out_dir"),
                        "error": b.get("error"),
                        "resumable": b["id"] in _UNSAVED or b["state"] in ("paused", "stopped") and any(
                            x["vdone"] < b["spec"]["variants"] for x in b["items"])})
    return out


# ====================================================================== превью и диалоги

def thumb(path, size=320):
    p = os.path.normpath((path or "").strip())
    if not _under_allowed(p) or not os.path.isfile(p) or _kind_of(p) is None:
        raise gen.GenError("Файл недоступен.")
    size = max(48, min(960, int(size or 320)))
    key = (p, size)
    try:
        st = os.stat(p)
        ent = _TH.get(key)
        if ent and ent[0] == st.st_mtime:
            return ent[1]
    except OSError:
        pass
    if _kind_of(p) == "video":
        d = os.path.join(_state_dir(), "thumbs")
        os.makedirs(d, exist_ok=True)
        cached = os.path.join(d, uuid.uuid5(uuid.NAMESPACE_URL, p + str(size)).hex + ".jpg")
        if not os.path.isfile(cached) or os.path.getmtime(cached) < st.st_mtime:
            r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", p, "-frames:v", "1",
                                "-vf", "scale=%d:-2" % size, cached], capture_output=True, timeout=120,
                               creationflags=NO_WINDOW)
            if r.returncode != 0 or not os.path.isfile(cached):
                raise gen.GenError("Не удалось взять кадр из видео.")
        with open(cached, "rb") as f:
            return f.read()
    im = Image.open(p)
    im.draft("RGB", (size * 2, size * 2))
    im = ImageOps.exif_transpose(im)
    im.thumbnail((size, size))
    import io
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=84)
    data = buf.getvalue()
    if len(_TH) > 500:
        _TH.clear()
    _TH[key] = (st.st_mtime, data)
    return data


def pick_files(start=""):
    """Системный диалог «выбрать несколько файлов» поверх Clone Code."""
    from . import windialogs
    return windialogs.pick_files(start)


def pick_folder(start=""):
    """Системный диалог выбора папки поверх Clone Code; можно повторно сменить папку."""
    from . import windialogs
    return windialogs.pick_folder(start)


# ====================================================================== HTTP

def handle_get(h, path, parsed):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("batch/"):
        return None
    act = sub[len("batch/"):]
    q = urllib.parse.parse_qs(parsed.query)

    def arg(k, d=""):
        return (q.get(k) or [d])[0]

    if act == "thumb":
        data = thumb(arg("p"), arg("s", "320"))
        return h._send(200, data, "image/jpeg")
    if act == "list":
        return h._json({"ok": True, "list": list_batches(), "summary": summary(),
                        "upscale_models": upscale_models()})
    if act == "view":
        return h._json(view(arg("id")))
    return None


def handle_post(h, path, body):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("batch/"):
        return None
    act = sub[len("batch/"):]
    body = body or {}
    if act == "scan":
        meta = scan(body)
        items = meta.pop("items")
        meta["sample"] = [{"name": (it.get("prompt") or it["stem"] + it["ext"])[:160], "rel": it["rel"],
                           "video": it["type"] == "video", "prompt": it["type"] == "prompt",
                           "thumb": _thumb_url(it["path"], 240) if it["path"] else None} for it in items[:16]]
        meta["est"] = estimate(body, len(items))
        return h._json(meta)
    if act == "estimate":
        n = int(body.get("n") or 0)
        return h._json(dict(estimate(body, n), ok=True))
    if act == "start":
        return h._json({"ok": True, "id": start(body)})
    if act == "pause":
        return h._json(pause(str(body.get("id") or "")))
    if act == "resume":
        return h._json(resume(str(body.get("id") or "")))
    if act == "stop":
        return h._json(stop(str(body.get("id") or "")))
    if act == "remove":
        return h._json(remove(str(body.get("id") or "")))
    if act == "pickfiles":
        files = pick_files(str(body.get("start") or ""))
        return h._json({"ok": True, "files": files})
    if act == "pickfolder":
        folder = pick_folder(str(body.get("start") or ""))
        return h._json({"ok": True, "folder": folder})
    if act == "open":
        b = _get(str(body.get("id") or ""))
        d = b.get("out_dir") or ""
        if not os.path.isdir(d):
            return h._json({"ok": False, "msg": "Папки с результатами ещё нет: " + d}, 400)
        if os.name == "nt":
            os.startfile(d)              # noqa: PTH — открыть в проводнике
        return h._json({"ok": True, "path": d})
    return None
