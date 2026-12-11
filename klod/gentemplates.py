# -*- coding: utf-8 -*-
"""Вкладка «Шаблоны ComfyUI» — вся библиотека готовых схем из комплекта ComfyUI (те же
700+ шаблонов с картинками, что во вкладке Templates самого ComfyUI): русские названия
и описания (из официальной русской локализации), поиск по категориям и честный статус для
этого компьютера — какие модели уже стоят, каких нод не хватает, влезет ли в память.

Открыть шаблон можно только в самом ComfyUI — там холст с нодами; параметр ссылки
?template=<имя> — официальный способ его интерфейса открыть шаблон.

Файлы шаблонов лежат в пакете питона ComfyUI (site-packages/comfyui_workflow_templates_*):
index.json — категории и описания, index.ru.json — русский перевод, манифест — картинки.
Если ComfyUI развёрнут иначе и папки не нашлись, каталог берём через HTTP самого ComfyUI.

HTTP — под /api/gen/x/templates/... (диспетчер klod.genext).
"""
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from collections import Counter, OrderedDict

from .config import cfg
from . import gen, genmodels

LOCK = threading.RLock()
CACHE = {"key": None, "data": None}         # индекс: ключ = (пути, mtime) -> данные
ANA = {"done": False, "thread": None, "map": {}}   # разбор файлов шаблонов (нод, моделей, промптов)
MEDIA = {"key": None, "map": None}          # имя файла картинки -> путь
REG = {"t": 0.0, "map": None}               # реестр файлов моделей
OI = {"t": 0.0, "set": None}                # имена нод из /object_info
TH = OrderedDict()                          # кэш картинок
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
GB = 1024.0 ** 3

MODEL_RE = re.compile(r"\.(safetensors|gguf|ckpt|pt|pth|bin|onnx)$", re.I)
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
FRONTEND_NODES = {"Note", "MarkdownNote", "Reroute", "PrimitiveNode", "GroupNode", "NoteNode", "MarkdownNode",
                  "WorkflowWrapper", "SubgraphNode"}
ICONS = {"image": "🖼", "maximize-2": "🛠", "film": "🎬", "sliders-horizontal": "🎛", "mic": "🎙", "music": "🎵",
         "box": "📦", "pen-tool": "✒️", "message-square-text": "💬", "blocks": "🧱", "package": "📦",
         "user": "🧑", "palette": "🎨", "sparkles": "✨", "wand-2": "🪄", "settings-2": "⚙️", "cpu": "🖥"}
PACK_BY_BUNDLE = {"media-api": "comfyui_workflow_templates_media_api",
                  "media-video": "comfyui_workflow_templates_media_video",
                  "media-image": "comfyui_workflow_templates_media_image",
                  "media-other": "comfyui_workflow_templates_media_other",
                  "media-assets-01": "comfyui_workflow_templates_media_assets_01",
                  "media-assets-02": "comfyui_workflow_templates_media_assets_02",
                  "media-assets-03": "comfyui_workflow_templates_media_assets_03"}
_SP = {"v": None, "tried": False}


# ====================================================================== где лежат шаблоны

def _sp_candidates():
    out = []
    py = cfg("comfy_python")
    if py:
        d = os.path.dirname(py)
        out += [os.path.join(d, "Lib", "site-packages")]
    cd = cfg("comfy_dir")
    if cd:
        out += [os.path.join(cd, "python_embeded", "Lib", "site-packages"),
                os.path.join(cd, "ComfyUI", ".venv", "Lib", "site-packages"),
                os.path.join(cd, "venv", "Lib", "site-packages"),
                os.path.join(cd, "ComfyUI", "venv", "Lib", "site-packages")]
    return out


def _sp_from_python():
    """Спросить сам питон ComfyUI, где у него site-packages (для не-portable установок)."""
    py = cfg("comfy_python")
    if not py or not os.path.isfile(py) or _SP["tried"]:
        return None
    _SP["tried"] = True
    try:
        r = subprocess.run([py, "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"],
                           capture_output=True, text=True, timeout=40, creationflags=NO_WINDOW)
        p = (r.stdout or "").strip().splitlines()
        if p and os.path.isdir(p[-1]):
            _SP["v"] = p[-1]
    except Exception:
        pass
    return _SP["v"]


def site_packages():
    for sp in _sp_candidates():
        if os.path.isdir(os.path.join(sp, "comfyui_workflow_templates_json")) or \
                os.path.isdir(os.path.join(sp, "comfyui_workflow_templates")):
            return sp
    return _sp_from_python()


def roots():
    """(папка с json шаблонов, папка index.json, site-packages) или (None, None, sp)."""
    sp = site_packages()
    if not sp:
        return None, None, None
    d = os.path.join(sp, "comfyui_workflow_templates_json", "templates")
    if os.path.isfile(os.path.join(d, "index.json")):
        return d, d, sp
    d = os.path.join(sp, "comfyui_workflow_templates", "templates")
    if os.path.isdir(d):
        return d, d, sp
    for base, dns, fns in os.walk(sp):
        if "index.json" in fns and base.rstrip("\\/").endswith("templates"):
            return base, base, sp
        dns[:] = [x for x in dns if not x.startswith(("comfyui_frontend", "torch", "numpy", "pip", "setuptools"))]
    return None, None, sp


def _mt(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def _media_map(sp, tdir=None):
    if not sp:
        return {}
    with LOCK:
        if MEDIA["map"] is not None:
            return MEDIA["map"]
        m = {}
        for pkg in set(PACK_BY_BUNDLE.values()) | {"comfyui_workflow_templates_media"}:
            d = os.path.join(sp, pkg, "templates")
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    m.setdefault(fn, os.path.join(d, fn))
        if tdir and os.path.isdir(tdir):                 # старый формат: картинки лежат рядом с json
            for fn in os.listdir(tdir):
                if fn.lower().endswith((".png", ".jpg", ".webp")):
                    m.setdefault(fn, os.path.join(tdir, fn))
        MEDIA["map"] = m
        return m


# ====================================================================== индекс (категории, описания, перевод)

def _loc_modules(tdir):
    """index.ru.json: moduleName -> {имя шаблона: перевод} и порядок модулей."""
    p = os.path.join(tdir, "index.ru.json")
    try:
        with open(p, encoding="utf-8") as f:
            ru = json.load(f)
    except Exception:
        return [], {}
    mods, by = [], {}
    for m in ru if isinstance(ru, list) else []:
        mods.append(m)
        for t in m.get("templates") or []:
            if t.get("name"):
                by[t["name"]] = t
    return mods, by


def _load_index():
    tdir, idir, sp = roots()
    if not tdir:
        return None
    ip = os.path.join(idir, "index.json")
    try:
        with open(ip, encoding="utf-8") as f:
            en = json.load(f)
    except Exception:
        return None
    key = (ip, _mt(ip), _mt(os.path.join(idir, "index.ru.json")))
    with LOCK:
        if CACHE["key"] == key:
            return CACHE["data"]
    ru_mods, ru_by = _loc_modules(idir)
    mods, tpls = [], []
    if isinstance(en, list) and en and isinstance(en[0], dict) and "templates" in en[0]:
        for i, m in enumerate(en):
            rm = ru_mods[i] if i < len(ru_mods) and ru_mods[i].get("moduleName") == m.get("moduleName") else {}
            mods.append({"i": i, "title": rm.get("title") or m.get("title") or m.get("moduleName") or "",
                         "category": rm.get("category") or m.get("category") or "", "type": m.get("type") or "",
                         "icon": m.get("icon") or "", "name": m.get("moduleName") or "default",
                         "essential": bool(m.get("isEssential"))})
            for t in m.get("templates") or []:
                r = ru_by.get(t.get("name")) or {}
                tpls.append(_entry(t, r, i, mods[-1]["name"], tdir, sp, legacy=False))
    else:                                              # старый формат (ComfyUI ≤ 0.3.x): плоский список
        bycat = OrderedDict()
        for t in en if isinstance(en, list) else []:
            if not isinstance(t, dict) or not t.get("name"):
                continue
            cat = str(t.get("category") or "Прочее")
            if cat not in bycat:
                bycat[cat] = len(mods)
                mods.append({"i": len(mods), "title": cat.capitalize(), "category": "Основы", "type": cat,
                             "icon": "", "name": "default", "essential": False})
            disp = t.get("display") or {}
            title = disp.get("title") if isinstance(disp, dict) else None
            if isinstance(title, dict):
                title = title.get("en") or next(iter(title.values()), "")
            loc = (t.get("localization") or {}).get("ru") or {}
            tt = {"name": t["name"], "title": title or t["name"],
                  "description": (disp.get("description") if isinstance(disp, dict) else "") or "",
                  "tags": list(t.get("tags") or []), "models": list(t.get("models") or []),
                  "size": t.get("size") or 0, "openSource": t.get("openSource"),
                  "tutorialUrl": t.get("tutorialUrl"), "usage": t.get("usage"), "date": t.get("date")}
            rr = {"title": loc.get("title"), "description": loc.get("description"), "tags": loc.get("tags")}
            e = _entry(tt, rr, bycat[cat], "default", tdir, sp, legacy=True)
            e["thumbs"] = len(t.get("media") or []) if t.get("media") else 0
            e["legacy"] = True
            tpls.append(e)
    data = {"dir": tdir, "sp": sp, "mods": mods, "tpls": tpls, "names": {t["name"] for t in tpls}}
    with LOCK:
        CACHE["key"], CACHE["data"] = key, data
    return data


def _entry(t, r, mi, module, tdir, sp, legacy):
    name = t.get("name") or ""
    return {"name": name, "m": mi, "module": module,
            "title": (r.get("title") or t.get("title") or name).strip(),
            "desc": (r.get("description") or t.get("description") or "").strip(),
            "tags": list(r.get("tags") or t.get("tags") or []),
            "models": list(t.get("models") or []), "size": t.get("size") or 0,
            "open": bool(t.get("openSource")), "api": name.startswith("api_"),
            "tut": t.get("tutorialUrl"), "usage": t.get("usage"), "date": t.get("date"),
            "thumbs": 1 if not legacy else 0, "legacy": legacy}


# ====================================================================== разбор файлов шаблонов

def _tpl_path(name, d):
    p = os.path.join(d, name + ".json")
    return p if os.path.isfile(p) else None


def _analyze_file(p):
    try:
        with open(p, encoding="utf-8") as f:
            j = json.load(f)
    except Exception:
        return None
    nodes = []
    if isinstance(j, dict):
        nodes = list(j.get("nodes") or [])
        for sg in (j.get("definitions") or {}).get("subgraphs") or []:
            nodes += (sg.get("nodes") if isinstance(sg, dict) else []) or []
    elif isinstance(j, list):
        for w in j:
            if isinstance(w, dict):
                nodes += w.get("nodes") or []
    types, files, prompts = Counter(), set(), []
    sub = False
    for n in nodes:
        if not isinstance(n, dict):
            continue
        t = n.get("type") or ""
        if UUID_RE.match(t):
            sub = True
            continue
        types[t] += 1
        wv = n.get("widgets_values")
        if isinstance(wv, list):
            for w in wv:
                if isinstance(w, str) and 4 < len(w) < 160 and MODEL_RE.search(w) and "\n" not in w and " " not in w:
                    files.add(os.path.basename(w.replace("\\", "/")))
        if t == "CLIPTextEncode" and isinstance(wv, list) and wv and isinstance(wv[0], str) and wv[0].strip():
            prompts.append(wv[0].strip())
    return {"n": len(nodes), "types": sorted(types), "files": sorted(files), "prompts": prompts[:8], "sub": sub}


def _ana_map():
    return ANA["map"]


def analysis_async():
    """Разобрать все файлы шаблонов в фоне (один раз на запуск) и держить в памяти."""
    with LOCK:
        if ANA["thread"] is not None or ANA["done"]:
            return
        ANA["thread"] = threading.Thread(target=_analysis_worker, daemon=True, name="gen-tpl-analysis")
        ANA["thread"].start()


def _analysis_worker():
    d = _load_index()
    if not d:
        ANA["done"] = True
        return
    cache_p = os.path.join(gen.gen_root(), "templates_analysis.json")
    old = {}
    try:
        with open(cache_p, encoding="utf-8") as f:
            old = json.load(f)
    except Exception:
        old = {}
    out, dirty = {}, False
    media = _media_map(d["sp"], d["dir"])
    for t in d["tpls"]:
        name = t["name"]
        p = _tpl_path(name, d["dir"])
        if not p:
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        sig = "%d:%d" % (st.st_size, int(st.st_mtime))
        o = old.get(name)
        if isinstance(o, dict) and o.get("sig") == sig:
            out[name] = o
        else:
            a = _analyze_file(p)
            if a is None:
                continue
            o = dict(a, sig=sig)
            out[name] = o
            dirty = True
        if not t.get("legacy"):
            k = sum(1 for i in range(1, 9) if ("%s-%d.webp" % (name, i)) in media)
            t["thumbs"] = max(1, k)
    with LOCK:
        ANA["map"] = out
        ANA["done"] = True
    if dirty:
        try:
            with open(cache_p, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False)
        except Exception:
            pass


def _models_registry():
    if time.time() - REG["t"] < 60 and REG["map"] is not None:
        return REG["map"]
    m = {}
    root = gen.models_dir()
    for dp, dns, fns in os.walk(root):
        dns[:] = [x for x in dns if x.lower() not in ("input", "output", "custom_nodes")]
        for fn in fns:
            if MODEL_RE.search(fn):
                m.setdefault(fn.lower(), os.path.join(dp, fn))
    REG["t"], REG["map"] = time.time(), m
    return m


def _node_names():
    if time.time() - OI["t"] < 300:
        return OI["set"]
    names = None
    if gen.comfy_alive():
        try:
            oi = gen._get_json(gen._comfy() + "/object_info", timeout=40)
            names = set(oi or {})
        except Exception:
            names = None
    OI["t"], OI["set"] = time.time(), names
    return names


def _fit(size_bytes, hw):
    ram = (hw or {}).get("ram")
    if not size_bytes:
        return "ok"
    need = size_bytes / GB * 1.15
    if ram and need > ram:
        return "no"
    if ram and need > ram * 0.7:
        return "tight"
    return "ok"


def _status(t):
    """Готов ли шаблон к запуску на этом компьютере: модели, ноды, память."""
    a = _ana_map().get(t["name"])
    if not a:
        return {"ready": None, "files": [], "missing": [], "nodes_missing": [], "fit": "ok", "nodes_n": 0}
    reg = _models_registry()
    missing = [f for f in a["files"] if f.lower() not in reg]
    oi = _node_names()
    nm = []
    if oi is not None:
        nm = sorted({x for x in a["types"] if x not in oi and x not in FRONTEND_NODES})
    return {"ready": not missing and not nm, "files": a["files"], "missing": missing, "nodes_missing": nm,
            "fit": _fit(t.get("size") or 0, genmodels.hardware()), "nodes_n": a["n"], "sub": a["sub"]}


# ====================================================================== выдача

def _light(t, with_status=True):
    d = {k: t.get(k) for k in ("name", "m", "module", "title", "desc", "tags", "models", "size", "open", "api",
                               "tut", "usage", "date", "thumbs")}
    if with_status:
        d.update(_status(t))
    d["search"] = " ".join([d["title"], d["desc"], " ".join(d["tags"] or []), " ".join(d["models"] or []), d["name"]]).lower()
    return d


def listing(cat=None, q=None, api=False):
    d = _load_index()
    if not d:
        return {"ok": False, "msg": "Библиотека шаблонов ComfyUI не найдена. Обнови ComfyUI (Manager → Update) "
                                    "либо открой шаблоны в самом ComfyUI.", "modules": [], "items": [],
                "ready": True, "comfy_running": gen.comfy_alive(), "url": gen._comfy()}
    analysis_async()
    ready = ANA["done"]
    hw = genmodels.hardware()
    mods = []
    for m in d["mods"]:
        ts = [t for t in d["tpls"] if t["m"] == m["i"]]
        mods.append(dict(m, icon=ICONS.get((m.get("icon") or "").replace("icon-[lucide--", "").replace("]", ""), "📁"),
                         total=len(ts), local=sum(1 for t in ts if not t["api"])))
    items = []
    qs = (q or "").strip().lower()
    sel = []
    for t in d["tpls"]:
        if not api and t["api"]:
            continue
        if cat is not None and str(cat) != "all" and t["m"] != int(cat):
            continue
        e = _light(t, False)
        if qs and qs not in e["search"]:
            continue
        e.pop("search", None)
        sel.append((e, t))
    with_status = bool(ready and ANA["map"])
    for e, t in sel:
        if with_status:
            e.update(_status(t))
        items.append(e)
    return {"ok": True, "modules": mods, "items": items, "ready": with_status, "hw": hw,
            "comfy_running": gen.comfy_alive(), "url": gen._comfy(), "analyzed": len(ANA["map"]),
            "total": len(d["tpls"]), "local_total": sum(1 for t in d["tpls"] if not t["api"]),
            "version": _pkg_version(d["sp"])}


def _pkg_version(sp):
    if not sp:
        return ""
    try:
        for fn in os.listdir(sp):
            if fn.startswith("comfyui_workflow_templates-") and fn.endswith(".dist-info"):
                return fn[len("comfyui_workflow_templates-"):-len(".dist-info")]
    except OSError:
        pass
    return ""


def detail(name):
    d = _load_index()
    if not d:
        raise gen.GenError("Библиотека шаблонов не найдена.")
    t = next((x for x in d["tpls"] if x["name"] == name), None)
    if not t:
        raise gen.GenError("Шаблон «%s» не найден в библиотеке." % name)
    analysis_async()
    if not ANA["done"]:
        p = _tpl_path(name, d["dir"])
        if p:
            ANA["map"][name] = dict(_analyze_file(p) or {}, sig="now")
    a = _ana_map().get(name) or {}
    e = _light(t, True)
    e.update({"prompts": a.get("prompts") or [], "types": a.get("types") or [], "sub": bool(a.get("sub")),
              "url": open_url(name, t.get("module"))})
    return e


def open_url(name, module="default"):
    u = gen._comfy() + "/?template=" + urllib.parse.quote(name)
    if module and module != "default":
        u += "&source=" + urllib.parse.quote(module)
    return u


def open_template(name):
    d = _load_index()
    if not d or name not in d["names"]:
        raise gen.GenError("Такого шаблона нет в библиотеке.")
    t = next((x for x in d["tpls"] if x["name"] == name), None)
    starting = False
    if not gen.comfy_alive():
        r = gen.start_comfy()
        starting = bool(r.get("starting"))
    return {"ok": True, "url": open_url(name, (t or {}).get("module")), "starting": starting,
            "running": gen.comfy_alive()}


def thumb(name, n=1):
    d = _load_index()
    if not d:
        raise gen.GenError("Библиотека шаблонов не найдена.")
    if name not in d["names"]:
        raise gen.GenError("Такого шаблона нет.")
    key = (name, int(n or 1))
    with LOCK:
        if key in TH:
            return TH[key]
    media = _media_map(d["sp"], d["dir"])
    p = media.get("%s-%d.webp" % (name, int(n or 1))) or media.get("%s.png" % name) or media.get("%s.jpg" % name)
    if not p or not os.path.isfile(p):
        if int(n or 1) > 1:
            return thumb(name, 1)
        raise gen.GenError("Картинки для этого шаблона нет.")
    with open(p, "rb") as f:
        data = f.read()
    ct = "image/webp" if p.lower().endswith(".webp") else ("image/jpeg" if p.lower().endswith((".jpg", ".jpeg")) else "image/png")
    TH[key] = (ct, data)
    while len(TH) > 700:
        TH.popitem(last=False)
    return ct, data


# ====================================================================== HTTP

def handle_get(h, path, parsed):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("templates/"):
        return None
    act = sub[len("templates/"):]
    q = urllib.parse.parse_qs(parsed.query)

    def arg(k, d=""):
        return (q.get(k) or [d])[0]

    if act == "thumb":
        ct, data = thumb(arg("name"), arg("n", "1"))
        return h._send(200, data, ct)
    if act == "list":
        return h._json(listing(arg("cat") if arg("cat") else None, arg("q"), arg("api") == "1"))
    if act == "detail":
        return h._json(detail(arg("name")))
    return None


def handle_post(h, path, body):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("templates/"):
        return None
    act = sub[len("templates/"):]
    body = body or {}
    if act == "open":
        return h._json(open_template(str(body.get("name") or "")))
    return None
