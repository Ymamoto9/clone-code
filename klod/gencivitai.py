# -*- coding: utf-8 -*-
"""Каталог Civitai: обычный и взрослый режимы студии.

Работает через публичный REST API без токена. В локальный ComfyUI пропускаются только
проверенные типы чекпойнтов; LoRA и чужие workflow не импортируются как исполняемые схемы.
HTTP — под /api/gen/x/civitai/... (диспетчер klod.genext).
"""
import html
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import cfg
from . import gen, genmodels

LOCK = threading.RLock()
CACHE = {}
VERSIONS = {}
CURATED_MODELS = {827184}
COMPATIBLE_BASES = {
    "SDXL 1.0": {"family": "sdxl", "vram_min": 6, "ram_min": 12},
    "SDXL 1.0 Pony": {"family": "sdxl", "vram_min": 6, "ram_min": 12},
    "Pony": {"family": "sdxl", "vram_min": 6, "ram_min": 12},
    "Illustrious": {"family": "sdxl", "vram_min": 6, "ram_min": 12},
    "NoobAI": {"family": "sdxl", "vram_min": 6, "ram_min": 12},
    "SD 1.5": {"family": "sd15", "vram_min": 4, "ram_min": 8},
}
SORTS = {"Highest Rated", "Most Downloaded", "Most Liked", "Newest"}
WORK_SORTS = {"Most Reactions", "Most Comments", "Newest"}
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _base():
    value = str(cfg("civitai_api", "https://civitai.red") or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        return "https://civitai.red"
    return value


def _request(path, params, ttl=900):
    url = _base() + path + "?" + urllib.parse.urlencode(params, doseq=True)
    with LOCK:
        cached = CACHE.get(url)
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
    req = urllib.request.Request(url, headers={"User-Agent": "CloneCode-gen/4.3", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            raw = response.read(25_000_001)
        if len(raw) > 25_000_000:
            raise ValueError("ответ каталога слишком большой")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("каталог вернул не JSON-объект")
    except urllib.error.HTTPError as e:
        if cached:
            return cached[1]
        raise gen.GenError("Civitai вернул HTTP %s. Попробуй обновить каталог позже." % e.code)
    except Exception as e:
        if cached:
            return cached[1]
        raise gen.GenError("Не удалось связаться с Civitai: %s" % e)
    with LOCK:
        CACHE[url] = (time.time(), data)
        if len(CACHE) > 40:
            oldest = sorted(CACHE, key=lambda k: CACHE[k][0])[:10]
            for key in oldest:
                CACHE.pop(key, None)
    return data


def _plain(value, limit=500):
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _filename(name):
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r"[^0-9A-Za-zА-Яа-я._() -]+", "_", name).strip(" .")
    if not name.lower().endswith(".safetensors"):
        raise gen.GenError("Civitai предложил не SafeTensor-файл — скачивание отклонено.")
    return name[:180]


def _usage(model):
    commercial = model.get("allowCommercialUse")
    if isinstance(commercial, list):
        commercial = ", ".join(str(x) for x in commercial)
    return {
        "commercial": str(commercial or "смотри условия автора"),
        "derivatives": bool(model.get("allowDerivatives")),
        "credit": not bool(model.get("allowNoCredit")),
    }


def _normalize_model(model, adult=True, from_work=False):
    if model.get("minor") or model.get("poi"):
        return None
    if adult and not from_work and (not model.get("nsfw") or model.get("sfwOnly")):
        return None
    if not adult and model.get("nsfw"):
        return None
    if model.get("type") != "Checkpoint" or model.get("mode") in ("Archived", "TakenDown"):
        return None
    for version in model.get("modelVersions") or []:
        base = version.get("baseModel") or ""
        compat = COMPATIBLE_BASES.get(base)
        if not compat or version.get("availability", "Public") != "Public" or version.get("paidAccess"):
            continue
        if version.get("status") not in (None, "Published"):
            continue
        files = [f for f in (version.get("files") or []) if isinstance(f, dict)]
        primary = [f for f in files if f.get("primary")] or files
        for file in primary:
            try:
                filename = _filename(file.get("name"))
            except gen.GenError:
                continue
            if str((file.get("metadata") or {}).get("format") or "").lower() != "safetensor":
                continue
            if file.get("pickleScanResult") not in (None, "Success") or file.get("virusScanResult") not in (None, "Success"):
                continue
            sha = str((file.get("hashes") or {}).get("SHA256") or "")
            url = str(file.get("downloadUrl") or version.get("downloadUrl") or "")
            if not url.startswith("https://"):
                continue
            version_id = int(version.get("id") or 0)
            model_id = int(model.get("id") or 0)
            if not version_id or not model_id:
                continue
            rel = "checkpoints/" + filename
            path = os.path.join(gen.models_dir(), "checkpoints", filename)
            page = "%s/models/%d?modelVersionId=%d" % (_base(), model_id, version_id)
            download = {
                "rel": rel, "file": filename, "folder": "checkpoints",
                "title": "%s · %s" % (model.get("name") or "Civitai", version.get("name") or ""),
                "repo": "Civitai", "url": url, "page": page, "gated": False,
                "license": "Условия автора Civitai", "size": int(float(file.get("sizeKB") or 0) * 1024),
                "sha256": sha if SHA256_RE.match(sha) else "", "auth": False,
            }
            return {
                "id": model_id, "version": version_id, "name": str(model.get("name") or "Civitai"),
                "version_name": str(version.get("name") or ""), "base": base,
                "desc": _plain(model.get("description")),
                "creator": str((model.get("creator") or {}).get("username") or ""),
                "tags": [str(x)[:60] for x in (model.get("tags") or [])[:8]],
                "stats": model.get("stats") if isinstance(model.get("stats"), dict) else {},
                "trained_words": [str(x)[:300] for x in (version.get("trainedWords") or [])[:12]],
                "usage": _usage(model), "curated": model_id in CURATED_MODELS, "adult": bool(adult),
                "file": filename, "rel": rel, "size": download["size"], "sha256": download["sha256"],
                "downloadable": bool(download["sha256"] and download["size"]), "page": page,
                "installed": os.path.isfile(path), "engine_id": _checkpoint_engine(filename) if os.path.isfile(path) else None,
                "download": download,
            }
    return None


def models(query="", base="", sort="Most Downloaded", cursor="", adult=True):
    query = str(query or "").strip()[:200]
    base = str(base or "")
    sort = sort if sort in SORTS else "Most Downloaded"
    params = [("limit", 12), ("types", "Checkpoint"), ("nsfw", "true" if adult else "false"), ("primaryFileOnly", "true"),
              ("sort", sort), ("period", "AllTime")]
    if query:
        params.append(("query", query))
    if base:
        if base not in COMPATIBLE_BASES:
            raise gen.GenError("Эта базовая модель пока не поддерживается локальным конвейером.")
        params.append(("baseModels", base))
    if cursor:
        params.append(("cursor", str(cursor)))
    data = _request("/api/v1/models", params)
    try:
        disk_free = shutil.disk_usage(gen.models_dir() or os.getcwd()).free
    except OSError:
        disk_free = None
    hw = genmodels.hardware()
    items = []
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        item = _normalize_model(raw, adult=adult)
        if not item:
            continue
        genmodels.register_external(item["download"])
        with genmodels.ML:
            task = genmodels.TASKS.get(item["rel"].lower())
            item["dl"] = genmodels._view(task) if task else None
        need = 0 if item["installed"] else item["size"]
        item["fit"] = genmodels._fit(COMPATIBLE_BASES[item["base"]], hw, need, disk_free)
        VERSIONS[str(item["version"])] = item
        items.append(item)
    metadata = data.get("metadata") or {}
    return {"ok": True, "items": items, "next_cursor": metadata.get("nextCursor"),
            "bases": sorted(COMPATIBLE_BASES), "sort": sort, "hw": hw, "disk_free": disk_free,
            "source": _base(), "supports_lora": False}


def _number(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _ratio(width, height):
    if not width or not height:
        return None
    ar = float(width) / float(height)
    return min(gen.RATIOS, key=lambda r: abs(ar - r[1] / r[2]))[0]


def _checkpoint_engine(filename):
    return next((e["id"] for e in gen.ENGINES if e.get("ckpt") == filename), "ckpt:" + filename)


def _installed_engine(version_id):
    version = VERSIONS.get(str(version_id))
    if version and version.get("file") and os.path.isfile(os.path.join(gen.models_dir(), "checkpoints", version["file"])):
        return _checkpoint_engine(version["file"])
    for record in _registry().values():
        if int(record.get("version") or 0) == int(version_id or 0):
            path = os.path.join(gen.models_dir(), "checkpoints", record.get("file") or "")
            if os.path.isfile(path):
                return _checkpoint_engine(record["file"])
    return None


def _work(item, adult=True):
    is_adult = bool(item.get("nsfw") or item.get("nsfwLevel") in ("Mature", "X"))
    if is_adult != bool(adult) or item.get("minor") or item.get("poi"):
        return None
    meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    prompt = str(meta.get("prompt") or "").strip()[:6000]
    negative = str(meta.get("negativePrompt") or "").strip()[:3000]
    width = int(_number(meta.get("width") or item.get("width"), 0) or 0)
    height = int(_number(meta.get("height") or item.get("height"), 0) or 0)
    size = re.fullmatch(r"(\d+)\s*[xX×]\s*(\d+)", str(meta.get("Size") or "").strip())
    if size:
        width, height = int(size.group(1)), int(size.group(2))
    resources = [r for key in ("civitaiResources", "resources", "additionalResources")
                 if isinstance(meta.get(key), list) for r in meta[key] if isinstance(r, dict)]
    checkpoint_ids = [r["modelVersionId"] for r in resources if r.get("modelVersionId")
                      and str(r.get("type")).lower() in ("checkpoint", "model")]
    # Список без типов может начинаться с LoRA, сортировка по ID не означает приоритет.
    ids = item.get("modelVersionIds") or []
    if not checkpoint_ids and isinstance(ids, list) and len(ids) == 1 and not any(
            r.get("modelVersionId") == ids[0] for r in resources):
        checkpoint_ids = ids
    engine = _installed_engine(checkpoint_ids[0]) if checkpoint_ids else None
    has_lora = any(str(r.get("type")).lower() in ("lora", "locon", "lycoris") for r in resources)
    has_lora |= bool(re.search(r"<(?:lora|lyco):[^>]+>", prompt + " " + negative, re.I))
    steps = int(_number(meta.get("steps"), 0) or 0) or None
    cfg_value = _number(meta.get("cfgScale"))
    seed = meta.get("seed")
    try:
        seed = int(seed)
        if not 0 <= seed < 2**64:
            seed = None
        elif seed > 2**53 - 1:
            seed = str(seed)  # без округления при передаче через JavaScript
    except (TypeError, ValueError):
        seed = None
    kind = "video" if item.get("type") == "video" else "t2i"
    spec = {"kind": kind, "prompt": prompt, "negative": negative, "adult": bool(adult),
            "ratio": _ratio(width, height), "mp": round(width * height / 1_000_000, 2) if width and height else None,
            "seed": seed, "steps": steps, "cfg": cfg_value}
    if engine:
        spec["engine"] = engine
    if has_lora:
        note = "В оригинале есть LoRA: Clone Code применит только текст и основные настройки, без LoRA."
    elif not engine:
        note = "Не удалось сопоставить модель автора с установленными. При выборе другой модели результат изменится."
    else:
        note = "Модель подставлена. Дополнительные этапы обработки автора не переносятся."
    image_id = int(item.get("id") or 0)
    if kind == "t2i":
        spec["civitai"] = {
            "id": image_id, "base": str(item.get("baseModel") or meta.get("baseModel") or "")[:80],
            "model": str(meta.get("Model") or "").replace("\\", "/").split("/")[-1][:120],
            "engine": engine, "lora": has_lora, "seed_missing": seed is None,
            "width": width, "height": height, "ratio": spec["ratio"], "mp": spec["mp"],
            "sampler": str(meta.get("sampler") or "")[:80],
            "scheduler": str(meta.get("scheduler") or meta.get("Schedule type") or "")[:40],
            "inpaint": "Inpaint area" in meta or "Mask blur" in meta,
            "upscale": bool(meta.get("Hires upscale") or meta.get("Hires upscaler")),
        }
        spec["civitai"]["local_sampler"] = " / ".join(gen._template_sampler(spec["civitai"]))
    thumb = item.get("thumbnail")
    return {"id": image_id, "type": item.get("type") or "image", "url": item.get("url"),
            "thumb": (thumb or {}).get("url") if isinstance(thumb, dict) else item.get("url"),
            "width": width, "height": height, "nsfw_level": item.get("nsfwLevel"),
            "username": item.get("username") or "", "base": item.get("baseModel") or "",
            "stats": item.get("stats") if isinstance(item.get("stats"), dict) else {},
            "has_prompt": bool(prompt), "spec": spec if prompt else None, "note": note, "adult": bool(adult),
            "version_id": int(checkpoint_ids[0] or 0) if checkpoint_ids else 0,
            "sampler": str(meta.get("sampler") or ""), "has_lora": has_lora,
            "page": "%s/images/%d" % (_base(), image_id)}


def works(model_id=0, version_id=0, media_type="image", sort="Most Reactions", cursor="", adult=True):
    media_type = media_type if media_type in ("image", "video") else "image"
    sort = sort if sort in WORK_SORTS else "Most Reactions"
    params = [("limit", 24), ("nsfw", "true" if adult else "false"), ("withMeta", "true"), ("type", media_type), ("sort", sort)]
    if model_id:
        params.append(("modelId", int(model_id)))
    if version_id:
        params.append(("modelVersionId", int(version_id)))
    if cursor:
        params.append(("cursor", str(cursor)))
    data = _request("/api/v1/images", params, ttl=600)
    items = []
    for raw in data.get("items") or []:
        if isinstance(raw, dict):
            item = _work(raw, adult=adult)
            if item:
                items.append(item)
    return {"ok": True, "items": items, "next_cursor": (data.get("metadata") or {}).get("nextCursor"),
            "source": _base(), "model_id": int(model_id or 0), "version_id": int(version_id or 0)}


def version(version_id, adult=False):
    raw = _request("/api/v1/model-versions/%d" % int(version_id), {})
    model = dict(raw.get("model") or {})
    model.update({
        "id": raw.get("modelId"), "description": raw.get("description"),
        "stats": raw.get("stats"), "modelVersions": [raw],
    })
    item = _normalize_model(model, adult=bool(adult), from_work=True)
    if not item:
        raise gen.GenError("Модель оригинала не поддерживается локальным конвейером или скрыта правилами каталога.")
    genmodels.register_external(item["download"])
    try:
        disk_free = shutil.disk_usage(gen.models_dir() or os.getcwd()).free
    except OSError:
        disk_free = None
    item["fit"] = genmodels._fit(COMPATIBLE_BASES[item["base"]], genmodels.hardware(),
                                 0 if item["installed"] else item["size"], disk_free)
    VERSIONS[str(item["version"])] = item
    return {"ok": True, "item": item}


def _registry_path():
    return os.path.join(gen.gen_root(), "civitai_models.json")


def _registry():
    try:
        with open(_registry_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _remember(item):
    records = _registry()
    records[str(item["version"])] = {
        "version": item["version"], "model_id": item["id"], "name": item["name"],
        "version_name": item["version_name"], "file": item["file"], "base": item["base"],
        "page": item["page"], "adult": bool(item.get("adult")),
    }
    path = _registry_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def model_annotations():
    out = {}
    for record in _registry().values():
        if not record.get("file"):
            continue
        out["ckpt:" + record["file"]] = {
            "adult": bool(record.get("adult")), "source": "Civitai", "base_model": record.get("base") or "",
            "civitai_version": record.get("version"), "page": record.get("page") or "",
            "style": "Аниме" if record.get("base") in ("Illustrious", "Pony", "NoobAI", "SDXL 1.0 Pony") else "Фото",
            "best": ("Civitai 18+ · " if record.get("adult") else "Civitai · ") + (record.get("base") or "чекпойнт"),
            "desc": "%s · %s · скачана с Civitai" % (record.get("name") or "Модель", record.get("version_name") or ""),
        }
    return out


def install(version_id):
    item = VERSIONS.get(str(int(version_id or 0)))
    if not item:
        raise gen.GenError("Версия не найдена в текущем каталоге. Обнови список Civitai и попробуй снова.")
    if item["installed"]:
        return {"ok": True, "installed": True, "engine": item["engine_id"], "msg": "Модель уже установлена."}
    if not item["downloadable"]:
        raise gen.GenError("У этой версии нет размера или SHA256 — автоматическая установка отключена. Используй страницу автора.")
    genmodels.register_external(item["download"])
    _remember(item)
    result = genmodels.start(item["rel"])
    result.update(version=item["version"], file=item["file"])
    return result


def handle_get(h, path, parsed):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("civitai/"):
        return None
    act = sub[len("civitai/"):]
    q = urllib.parse.parse_qs(parsed.query)
    one = lambda key, default="": (q.get(key) or [default])[0]
    adult = one("adult", "1") in ("1", "true")
    if act == "models":
        return h._json(models(one("q"), one("base"), one("sort", "Most Downloaded"), one("cursor"), adult))
    if act == "works":
        return h._json(works(int(one("model_id", 0) or 0), int(one("version_id", 0) or 0),
                             one("type", "image"), one("sort", "Most Reactions"), one("cursor"), adult))
    if act == "version":
        return h._json(version(int(one("id", 0) or 0), adult))
    return None


def handle_post(h, path, body):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("civitai/"):
        return None
    if sub[len("civitai/"):] == "install":
        return h._json(install((body or {}).get("version")))
    return None
