# -*- coding: utf-8 -*-
"""Докачивание языковых моделей и компонентов из каталога установщика."""
import os
import sys
import urllib.parse

from .config import cfg, features, update_cfg

PREFIX = "addon:"
GB = 1024 ** 3
_MODULES = None
_HW = {"t": 0.0, "v": None}

COMPONENTS = {
    "component_llama": {
        "name": "llama.cpp — движок языковых моделей", "style": "Компонент",
        "what": "Запускает GGUF-модели агента и зрения. Нужен всем языковым моделям из каталога.",
        "best": "устанавливается автоматически вместе с выбранной моделью",
    },
    "component_comfy": {
        "name": "ComfyUI — движок Студии", "style": "Компонент",
        "what": "Добавляет локальную генерацию и обработку изображений. Модели скачиваются отдельно.",
        "best": "нужен для картинок, ИИ-правки и видео",
    },
    "voice": {
        "name": "Голосовой ввод и голосовые сообщения", "style": "Функция", "items": ["ffmpeg"],
        "what": "Включает микрофон в приложении и голосовые сообщения в Telegram. Модель распознавания докачается при первом использовании.",
        "best": "диктовка задач · ответы голосом",
    },
    "telegram": {
        "name": "Telegram-бот", "style": "Функция", "items": [],
        "what": "Включает запуск Telegram-бота. Токен бота задаётся в config.json, никакие большие файлы не нужны.",
        "best": "управление агентом с телефона",
    },
}


def _modules():
    global _MODULES
    if _MODULES is None:
        here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer")
        if here not in sys.path:
            sys.path.insert(0, here)
        import catalog, core, models, tasks
        _MODULES = (catalog, core, models, tasks)
    return _MODULES


def models_root():
    exe = cfg("llama_server") or ""
    if exe:
        return os.path.dirname(os.path.dirname(exe))
    model = cfg("brain_model") or cfg("fast_model") or ""
    if model:
        return os.path.dirname(os.path.dirname(model))
    comfy = cfg("comfy_dir") or ""
    if os.path.basename(comfy).lower() == "comfyui_windows_portable":
        return os.path.dirname(os.path.dirname(comfy))
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")


def _hardware():
    import time
    if time.time() - _HW["t"] > 60 or _HW["v"] is None:
        from . import hardware
        _HW["v"] = hardware.detect()
        _HW["t"] = time.time()
    return dict(_HW["v"])


def _compat_hardware(hw):
    hw = hw or {}
    full = _hardware()
    vram = (hw.get("vram") or 0) if "vram" in hw else (full.get("vram_gb") or 0)
    return {
        "ram_gb_round": int(round(hw.get("ram") or full.get("ram_gb_round") or 0)),
        "vram_gb": vram,
        "gpus": ([{"vendor": "other", "integrated": False, "virtual": False, "vram_gb": vram}]
                 if vram else []),
        "llama_backend": full.get("llama_backend") or "cpu",
        "comfy_variant": full.get("comfy_variant") or "nvidia",
    }


def _runtime_items(hwd=None):
    catalog = _modules()[0]
    backend = (hwd or _hardware()).get("llama_backend") or "cpu"
    if backend not in catalog.LLAMA_BACKENDS:
        backend = "cpu"
    ids = ["llama_" + backend]
    if len(catalog.LLAMA_BACKENDS[backend]) > 1:
        ids.append("llama_" + backend + "-cudart")
    return ids


def _comfy_item(hwd=None):
    variant = (hwd or _hardware()).get("comfy_variant") or "nvidia"
    catalog = _modules()[0]
    return "comfy_" + (variant if variant in catalog.COMFY_VARIANTS else "nvidia")


def is_model_group(gid):
    models = _modules()[2]
    m = models.MODEL_BY_ID.get(gid)
    return bool(m and m["kind"] in ("llm", "vlm"))


def has_group(gid):
    return is_model_group(gid) or gid in COMPONENTS


def item_ids(gid, hwd=None):
    models = _modules()[2]
    if is_model_group(gid):
        m = models.MODEL_BY_ID[gid]
        return _runtime_items(hwd) + list(m["items"])
    if gid == "component_llama":
        return _runtime_items(hwd)
    if gid == "component_comfy":
        return [_comfy_item(hwd)]
    return list((COMPONENTS.get(gid) or {}).get("items") or [])


def _iid(value):
    value = str(value or "")
    return value[len(PREFIX):] if value.lower().startswith(PREFIX) else value


def item(iid):
    catalog, core, _, tasks = _modules()
    ids = {k.lower(): k for k in catalog.SPECS}
    iid = ids.get(_iid(iid).lower())
    if not iid:
        raise ValueError("неизвестный компонент: " + _iid(iid))
    spec = catalog.item(iid)
    mroot = models_root()
    comfy = cfg("comfy_dir") or os.path.join(mroot, "ComfyUI", "ComfyUI_windows_portable")
    dest = core.dest_path(spec, os.path.dirname(os.path.dirname(os.path.abspath(__file__))), mroot, comfy)
    final = core.final_path(spec, os.path.dirname(os.path.dirname(os.path.abspath(__file__))), mroot, comfy)
    data = dict(spec, dest_path=dest, final_path=final)
    installed = tasks.marker_exists(data)
    if iid.startswith("comfy_") and os.path.isfile(os.path.join(comfy, "ComfyUI", "main.py")):
        installed = True
        final = comfy
    size = os.path.getsize(final) if installed and spec["kind"] == "file" else spec["size"]
    return {
        "key": PREFIX + iid.lower(), "iid": iid, "addon": True, "rel": iid,
        "file": os.path.basename(final.rstrip(os.sep)) or iid, "folder": os.path.dirname(final),
        "title": spec.get("title") or iid, "repo": spec.get("repo") or "",
        "url": spec.get("url") or "", "page": spec.get("page") or "",
        "gated": bool(spec.get("gated")), "license": spec.get("license") or "",
        "path": final, "dest_path": dest, "installed": installed, "size": size,
        "kind": spec["kind"], "spec": spec,
    }


def _fit(mid, hwd, need, disk_free):
    _, core, models, _ = _modules()
    if mid in models.MODEL_BY_ID:
        level, text = core.model_status(mid, hwd)
        fit = {"level": {"blocked": "no", "warn": "tight"}.get(level, "ok"),
               "text": text or "потянет"}
    else:
        fit = {"level": "ok", "text": "потянет"}
    if need and disk_free is not None and disk_free < need + GB:
        fit = {"level": "no", "text": "не хватит места на диске: нужно %.1f ГБ, свободно %.1f ГБ" % (need / GB, disk_free / GB)}
    return fit


def remaining_bytes(it):
    size = it.get("size") or 0
    if not size or it.get("kind") != "file":
        return size
    try:
        partial = os.path.getsize(it["path"] + ".part")
    except OSError:
        return size
    return size - partial if partial < size else size


def groups(hw=None, disk_free=None, item_factory=None):
    _, _, models, _ = _modules()
    hwd = _compat_hardware(hw)
    item_factory = item_factory or item
    out = []
    entries = [(m["id"], m) for m in models.MODELS if m["kind"] in ("llm", "vlm")]
    entries += list(COMPONENTS.items())
    for gid, meta in entries:
        items = [item_factory(PREFIX + iid) for iid in item_ids(gid, hwd)]
        missing = [x for x in items if not x["installed"]]
        need = sum(remaining_bytes(x) + ((x["spec"].get("disk_gb") or 0) * GB if x["kind"] != "file" else 0)
                   for x in missing)
        installed = not missing
        if gid == "telegram":
            installed = bool(features().get("telegram"))
        model_size = sum(remaining_bytes(x) for x in missing if not x["iid"].startswith("llama_"))
        out.append({
            "id": gid, "name": meta["name"], "style": meta.get("style") or ("Зрение" if meta["kind"] == "vlm" else "Агент"),
            "what": meta.get("what") or "", "best": meta.get("best") or "", "speed": "",
            "kind": "feature" if gid in COMPONENTS else meta["kind"], "feature": gid if gid in COMPONENTS else "",
            "caps": [], "items": items, "installed": installed, "missing_n": len(missing),
            "need": model_size if not installed else 0, "disk_need": need,
            "gated": any(x["gated"] for x in missing), "fit": _fit(gid, hwd, need, disk_free),
            "page": next((x["page"] for x in items if x["page"]), ""),
            "license": sorted({x["license"] for x in items if x["license"]}),
            "manual": False, "downloading": any(x.get("dl") and x["dl"]["state"] in ("downloading", "queued") for x in items),
        })
    return out


def _enable(name):
    current = features()
    current[name] = True
    update_cfg({"features": current})


def _first_file(gid, index=0):
    models = _modules()[2]
    return item(models.MODEL_BY_ID[gid]["items"][index])["path"]


def _normalize_comfy(archive_item):
    root = archive_item["dest_path"]
    expected = os.path.join(root, "ComfyUI_windows_portable")
    if not os.path.isdir(expected) and os.path.isfile(os.path.join(root, "ComfyUI", "main.py")):
        os.makedirs(expected, exist_ok=True)
        for name in os.listdir(root):
            if name != "ComfyUI_windows_portable" and not name.startswith("_dl_"):
                os.replace(os.path.join(root, name), os.path.join(expected, name))
    if not os.path.isfile(os.path.join(expected, "ComfyUI", "main.py")):
        raise RuntimeError("ComfyUI распакован, но main.py не найден: " + expected)
    return expected


def finish_group(gid, *, portable=None):
    if not has_group(gid):
        return
    models = _modules()[2]
    changes = {}
    if is_model_group(gid):
        m = models.MODEL_BY_ID[gid]
        path = _first_file(gid)
        if m["kind"] == "llm":
            custom = dict(cfg("custom_models", {}) or {})
            custom[m["name"]] = path
            changes["custom_models"] = custom
            if not os.path.isfile(cfg("brain_model") or ""):
                changes["brain_model"] = path
            if m.get("role") == "fast" and not os.path.isfile(cfg("fast_model") or ""):
                changes["fast_model"] = path
            feat = "agent"
        else:
            changes.update(vlm_model=path, vlm_mmproj=_first_file(gid, 1))
            feat = "vision"
    elif gid == "voice":
        changes["ffmpeg"] = os.path.join(item("ffmpeg")["dest_path"], "bin", "ffmpeg.exe")
        feat = "voice"
    elif gid == "telegram":
        feat = "telegram"
    elif gid == "component_llama":
        changes["llama_server"] = os.path.join(models_root(), "llama.cpp", "llama-server.exe")
        feat = "agent"
    elif gid == "component_comfy":
        existing = portable or cfg("comfy_dir")
        comfy = (existing if existing and os.path.isfile(os.path.join(existing, "ComfyUI", "main.py"))
                 else _normalize_comfy(item(_comfy_item())))
        changes.update(comfy_dir=comfy,
                       comfy_python=os.path.join(comfy, "python_embeded", "python.exe"),
                       python_embeded=os.path.join(comfy, "python_embeded", "python.exe"),
                       comfy_output=os.path.join(comfy, "ComfyUI", "output"),
                       comfy_input=os.path.join(comfy, "ComfyUI", "input"),
                       video_output=os.path.join(comfy, "ComfyUI", "output", "video"))
        feat = "image"
    else:
        return
    current = features()
    current[feat] = True
    changes["features"] = current
    installed = dict(cfg("installed", {}) or {})
    selected = set(installed.get("models") or [])
    selected.add(gid)
    installed["models"] = sorted(selected)
    changes["installed"] = installed
    update_cfg(changes)


def finish_item(iid):
    models = _modules()[2]
    for gid, m in models.MODEL_BY_ID.items():
        if m["kind"] in ("llm", "vlm") and (iid in m["items"] or iid in _runtime_items()):
            if all(item(x)["installed"] for x in item_ids(gid)):
                finish_group(gid)
    for gid in COMPONENTS:
        if iid in item_ids(gid) and all(item(x)["installed"] for x in item_ids(gid)):
            finish_group(gid)
    if iid.startswith("node_"):
        from . import genmodels
        if all(genmodels._safe_item(x)["installed"] for x in genmodels._group_files("wan")):
            _enable("video")


def finish_legacy(rel):
    from . import gen, genmodels
    for engine in gen.ENGINES:
        if rel not in engine.get("files", []):
            continue
        if not all(genmodels._safe_item(x)["installed"] for x in genmodels._group_files(engine["id"])):
            return
        _enable("video" if engine["id"] == "wan" else "image")
        if engine["id"] != "wan" and engine.get("ckpt"):
            update_cfg({"image_checkpoint": engine["ckpt"]})
        return


def download(t, it, token="", progress=None):
    catalog, _, _, tasks = _modules()
    spec = it["spec"]
    part = it["path"] + ".part"
    if it["kind"] != "file":
        os.makedirs(it["dest_path"], exist_ok=True)
        if spec.get("asset"):
            filename = spec["asset"]
        elif spec.get("src") == "ghzip":
            filename = "%s-%s.zip" % (spec["repo"].rsplit("/", 1)[-1], spec["ref"][:8])
        else:
            filename = os.path.basename(urllib.parse.urlsplit(spec["url"]).path) or (it["iid"] + ".zip")
        archive = os.path.join(it["dest_path"], "_dl_" + filename)
        part = archive + ".part"
    else:
        archive = it["path"]
    progress = progress or (lambda *a, **k: None)
    auth = token if spec["src"] == "hf" else ""

    def cancelled():
        return t.get("state") in ("pausing", "cancelled")

    try:
        size, _ = tasks.download(catalog.urls(spec), archive, token=auth, progress=progress, cancel=cancelled)
        if cancelled():
            raise tasks.Cancelled()
        if it["kind"] == "7z":
            sevenzip = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer", "bin", "7zr.exe")
            tasks.extract_7z(archive, it["dest_path"], sevenzip, cancel=cancelled)
        elif it["kind"] == "zip":
            tasks.extract_zip(archive, it["dest_path"], strip_top=spec.get("strip_top"), cancel=cancelled)
        if it["kind"] != "file":
            tasks.remove_file(archive)
        if spec.get("pip_requirements"):
            req = os.path.join(it["dest_path"], "requirements.txt")
            py = cfg("comfy_python") or os.path.join(cfg("comfy_dir") or "", "python_embeded", "python.exe")
            if os.path.isfile(req) and os.path.isfile(py):
                rc, out = tasks.run_cmd([py, "-m", "pip", "install", "-r", req], cwd=it["dest_path"],
                                        env=tasks.child_env(), cancel=cancelled)
                if rc != 0:
                    raise tasks.InstallError("не поставились зависимости %s: %s" % (it["title"], " | ".join(out[-3:])[:300]))
        t.update(state="done", got=size, error=None, verify=False)
        finish_item(it["iid"])
    except tasks.Cancelled:
        if t.get("state") == "cancelled":
            try:
                os.remove(part)
            except OSError:
                pass
            t.update(state="cancelled", error=None, verify=False)
        else:
            t.update(state="paused", error=None, verify=False)
    except tasks.GatedError as e:
        t.update(state="error", error=str(e) + (" Страница: " + e.page if e.page else ""), verify=False)
    except Exception as e:
        t.update(state="error", error=str(e), verify=False)
