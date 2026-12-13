# -*- coding: utf-8 -*-
"""Каталог моделей и компонентов с докачкой (пауза / продолжение после обрыва).

Модели ComfyUI описаны ниже, языковые модели, зрение и компоненты берутся из installer
через genaddons. Внешние SafeTensor из Civitai используют ту же очередь.

Каталог описывает ФАЙЛЫ движков из klod.gen.ENGINES: «подпапка/файл» в ComfyUI/models ->
репозиторий Hugging Face. Сами движки (что умеет модель, как строится граф) живут в klod.gen.
gencivitai может регистрировать внешние SafeTensor с размером и SHA256; они используют тот же загрузчик,
но Hugging Face-токен к ним не применяется.

Загрузка: по одной за раз (очередь), во временный файл <имя>.part, с HTTP Range при возобновлении.
Токен Hugging Face (для закрытых репозиториев — Ideogram) читается из ~/.cache/huggingface/token
либо вводится в окне и сохраняется туда же.

HTTP — под /api/gen/x/models/... (диспетчер klod.genext).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict

from .config import cfg
from . import gen

GB = 1024.0 ** 3
ML = threading.RLock()
TASKS = OrderedDict()        # key ("подпапка/файл") -> состояние загрузки
EXTERNAL = {}                # нормализованные внешние файлы (например, версии Civitai)
PUMP = [False]
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ключ в нижнем регистре: (репозиторий HF, путь в репозитории, закрытый репозиторий?, лицензия, размер в байтах, что это)
SRC = {
    "diffusion_models/ideogram_4.6_int8_convrot.safetensors": (
        "ideogram-ai/Ideogram-4.6-dev-Comfy", "diffusion_models/ideogram_4.6_int8_convrot.safetensors", True,
        "Ideogram Community License", 9588217306, "Модель — рисует и правит фото"),
    "vae/flux2-vae.safetensors": (
        "ideogram-ai/Ideogram-4.6-dev-Comfy", "vae/flux2-vae.safetensors", True,
        "Ideogram Community License", 336213556, "VAE — собирает картинку из «пикселей модели»"),
    "loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors": (
        "ideogram-ai/Ideogram-4.6-dev-Comfy", "loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors", True,
        "Ideogram Community License", 840052936, "LoRA «магический промпт» — обязательна для графа Ideogram"),
    "text_encoders/qwen3vl_8b_int8_convrot.safetensors": (
        "Comfy-Org/Qwen-Image-2.1", "text_encoders/qwen3vl_8b_int8_convrot.safetensors", False,
        "Apache-2.0", 9350798360, "Понимание текста — общее для Ideogram и Qwen Image"),
    "diffusion_models/qwen_image_2.1_int8_convrot.safetensors": (
        "Comfy-Org/Qwen-Image-2.1", "diffusion_models/qwen_image_2.1_int8_convrot.safetensors", False,
        "Apache-2.0", 7256783064, "Модель — реалистичные картинки и иллюстрации"),
    "vae/qwen_image_2.1_vae_bf16.safetensors": (
        "Comfy-Org/Qwen-Image-2.1", "vae/qwen_image_2.1_vae_bf16.safetensors", False,
        "Apache-2.0", 675509688, "VAE — собирает картинку"),
    "checkpoints/animagine-xl-4.0.safetensors": (
        "cagliostrolab/animagine-xl-4.0", "animagine-xl-4.0.safetensors", False, "AGPL-3.0", 6938434056,
        "Модель — аниме и иллюстрации"),
    "checkpoints/noobai-xl-v1.1.safetensors": (
        "Laxhar/noobai-XL-1.1", "NoobAI-XL-v1.1.safetensors", False, "Fair AI Public Use 1.0-SD", 7105349958,
        "Модель — аниме и арт в разных стилях"),
    "checkpoints/juggernaut-xl_v9_rundiffusionphoto_v2.safetensors": (
        "RunDiffusion/Juggernaut-XL-v9", "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors", False,
        "CreativeML Open RAIL-M", 7105348188, "Модель — фотореализм"),
    "checkpoints/sd_xl_base_1.0.safetensors": (
        "stabilityai/stable-diffusion-xl-base-1.0", "sd_xl_base_1.0.safetensors", False,
        "CreativeML Open RAIL++-M", 6938078334, "Модель — универсальная база SDXL"),
    "checkpoints/flux1-schnell-fp8.safetensors": (
        "Comfy-Org/flux1-schnell", "flux1-schnell-fp8.safetensors", False, "Apache-2.0", 17236328572,
        "Модель «всё в одном»: рисует, понимает текст и собирает картинку"),
    "checkpoints/flux1-dev-fp8.safetensors": (
        "Comfy-Org/flux1-dev", "flux1-dev-fp8.safetensors", False, "FLUX.1-dev Non-Commercial License", 17246524772,
        "Модель «всё в одном»: рисует, понимает текст и собирает картинку"),
    "diffusion_models/wan2.2-i2v-a14b-highnoise-q4_k_s.gguf": (
        "QuantStack/Wan2.2-I2V-A14B-GGUF", "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf", False,
        "Apache-2.0", 8748151296, "Видео: модель движения (HighNoise)"),
    "diffusion_models/wan2.2-i2v-a14b-lownoise-q4_k_s.gguf": (
        "QuantStack/Wan2.2-I2V-A14B-GGUF", "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf", False,
        "Apache-2.0", 8748151296, "Видео: модель деталей (LowNoise)"),
    "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors": (
        "Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        False, "Apache-2.0", 6735906897, "Видео: понимание текста"),
    "vae/wan_2.1_vae_bf16.safetensors": (
        "Kijai/WanVideo_comfy", "Wan2_1_VAE_bf16.safetensors", False, "Apache-2.0", 253806278, "Видео: VAE"),
    "loras/dr34ml4y_i2v_14b_high_v2.safetensors": (
        "luoruikun/Wan2.2-I2V_DR34ML4Y-LoRA", "DR34ML4Y_I2V_14B_HIGH_V2.safetensors", False,
        "Civitai: DR34ML4Y (DeepDream)", 306807976, "Видео: LoRA движения (HighNoise)"),
    "loras/dr34ml4y_i2v_14b_low_v2.safetensors": (
        "luoruikun/Wan2.2-I2V_DR34ML4Y-LoRA", "DR34ML4Y_I2V_14B_LOW_V2.safetensors", False,
        "Civitai: DR34ML4Y (DeepDream)", 306807976, "Видео: LoRA движения (LowNoise)"),
    "upscale_models/4x-clearrealityv1.pth": (
        "Kim2091/ClearRealityV1", "4x-ClearRealityV1.pth", False, "MIT", 9016074,
        "Модель увеличения фото (для пакета «Увеличить»)"),
}

# порядок в окне и требования к железу (минимумы — чтобы модель физически влезла в память)
GROUPS = [
    {"id": "ideogram", "vram_min": 8, "ram_min": 32},
    {"id": "qwen", "vram_min": 8, "ram_min": 32},
    {"id": "juggernaut", "vram_min": 6, "ram_min": 12},
    {"id": "sdxl", "vram_min": 6, "ram_min": 12},
    {"id": "animagine", "vram_min": 6, "ram_min": 12},
    {"id": "noobai", "vram_min": 6, "ram_min": 12},
    {"id": "flux_schnell", "vram_min": 8, "ram_min": 32},
    {"id": "flux_dev", "vram_min": 8, "ram_min": 32},
    {"id": "wan", "vram_min": 8, "ram_min": 24, "nodes": ["ComfyUI-GGUF", "ComfyUI-WanLightx2vScheduler"]},
]
UPSCALE_GROUP = {"id": "upscale", "name": "Увеличение фото", "style": "Инструмент", "vram_min": 4, "ram_min": 8,
                 "what": "Модель, которая увеличивает фото без мыла и шума — для пакета «Увеличить».",
                 "best": "печать · обрезка кадра · старые снимки", "speed": "10–30 с на фото",
                 "files": ["upscale_models/4x-clearrealityv1.pth"]}

_HW = {"t": 0.0, "v": None}


# ====================================================================== каталог

def _key(rel):
    return (rel or "").replace("\\", "/").lower()


def _src(rel):
    return SRC.get(_key(rel))


def _url(s):
    return "https://huggingface.co/%s/resolve/main/%s" % (s[0], urllib.parse.quote(s[1]))


def _page(s):
    return "https://huggingface.co/" + s[0]


def register_external(data):
    """Зарегистрировать нормализованный SafeTensor из доверенного каталога расширения."""
    rel = str((data or {}).get("rel") or "").replace("\\", "/")
    if not re.match(r"^checkpoints/[^/]+\.safetensors$", rel, re.I):
        raise gen.GenError("Внешний каталог передал небезопасный путь к модели.")
    if not str(data.get("url") or "").startswith("https://"):
        raise gen.GenError("Внешний каталог передал небезопасную ссылку.")
    EXTERNAL[_key(rel)] = dict(data, rel=rel, auth=False)


def item(rel):
    """Описание одного файла модели: где лежит, установлен ли, идёт ли загрузка."""
    if str(rel or "").lower().startswith("addon:"):
        from . import genaddons
        try:
            base = genaddons.item(rel)
        except ValueError as e:
            raise gen.GenError(str(e))
        k = base["key"]
        with ML:
            t = TASKS.get(k)
            base["dl"] = _view(t) if t else None
        return base
    k = _key(rel)
    external = EXTERNAL.get(k)
    if external:
        rel = external["rel"]
        path = os.path.join(gen.models_dir(), *rel.split("/"))
        with ML:
            t = TASKS.get(k)
            t = _view(t) if t else None
        installed = os.path.isfile(path)
        size = os.path.getsize(path) if installed else (external.get("size") or 0)
        return dict(external, key=k, path=path, installed=installed, size=size, dl=t)
    s = _src(rel)
    if not s:
        raise gen.GenError("Для файла %s нет ссылки на скачивание — положи его в папку моделей вручную." % rel)
    path = os.path.join(gen.models_dir(), *rel.replace("\\", "/").split("/"))
    with ML:
        t = TASKS.get(k)
        t = _view(t) if t else None
    installed = os.path.isfile(path)
    size = os.path.getsize(path) if installed else (s[4] or 0)
    return {"key": k, "rel": rel, "file": os.path.basename(rel), "folder": os.path.dirname(rel).replace("\\", "/"),
            "title": s[5], "repo": s[0], "url": _url(s), "page": _page(s), "gated": bool(s[2]), "license": s[3],
            "path": path, "installed": installed, "size": size, "dl": t}


def remaining_bytes(it):
    size = it.get("size") or 0
    if it.get("addon"):
        from . import genaddons
        return genaddons.remaining_bytes(it)
    if not size:
        return size
    try:
        partial = os.path.getsize(it["path"] + ".part")
    except OSError:
        return size
    return size - partial if partial < size else size


def _safe_item(rel):
    """Файл движка без ссылки в каталоге (например, положили руками) — показываем, но не предлагаем качать."""
    try:
        return item(rel)
    except gen.GenError:
        path = os.path.join(gen.models_dir(), *rel.replace("\\", "/").split("/"))
        return {"key": _key(rel), "rel": rel, "file": os.path.basename(rel), "folder": os.path.dirname(rel).replace("\\", "/"),
                "title": "файл модели", "repo": "", "url": "", "page": "", "gated": False, "license": "",
                "path": path, "installed": os.path.isfile(path), "size": os.path.getsize(path) if os.path.isfile(path) else 0,
                "dl": None, "unknown": True}


def _group_files(gid):
    if gid == "upscale":
        return list(UPSCALE_GROUP["files"])
    for e in gen.ENGINES:
        if e["id"] == gid:
            files = list(e["files"])
            if gid == "wan":
                files += ["addon:node_ComfyUI-GGUF", "addon:node_ComfyUI-WanLightx2vScheduler"]
            return files
    return []


def _sha_expected(it):
    """Контрольная сумма внешнего файла либо каталога установщика."""
    sha = str(it.get("sha256") or "")
    if re.match(r"^[0-9a-f]{64}$", sha, re.I):
        return sha.lower()
    try:
        p = os.path.join(ROOT, "installer", "catalog.json")
        if not os.path.isfile(p):
            return None
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        for v in (d.get("items") or {}).values():
            if v.get("url") == it["url"] and re.match(r"^[0-9a-f]{64}$", v.get("sha256") or ""):
                return v["sha256"]
    except Exception:
        pass
    return None


def _ram_total_gb():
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
        return round(ms.ullTotalPhys / GB, 1)
    except Exception:
        return None


def hardware():
    """Оперативка и видеопамять этой машины (для честного «потянет / не потянет»)."""
    if time.time() - _HW["t"] < 30 and _HW["v"]:
        return dict(_HW["v"])
    ram = _ram_total_gb()
    vram = None
    try:
        st = gen._get_json(gen._comfy() + "/system_stats", timeout=4)
        devs = (st or {}).get("devices") or []
        if devs and devs[0].get("vram_total"):
            vram = round(devs[0]["vram_total"] / GB, 1)
    except Exception:
        pass
    if vram is None and os.name == "nt":
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
            v = [float(x) for x in (r.stdout or "").split() if x.strip().replace(".", "").isdigit()]
            if v:
                vram = round(max(v) / 1024.0, 1)
        except Exception:
            vram = None
    _HW["v"] = {"ram": ram, "vram": vram}
    _HW["t"] = time.time()
    return dict(_HW["v"])


def _nodes_missing(names):
    """Каких расширений ComfyUI не хватает (по папкам custom_nodes либо по списку нод)."""
    out = []
    for n in names or []:
        ok = os.path.isdir(os.path.join(cfg("comfy_dir") or "", "ComfyUI", "custom_nodes", n))
        if not ok:
            out.append(n)
    return out


def _fit(g, hw, need_bytes, disk_free):
    notes, level = [], "ok"
    ram, vram = hw.get("ram"), hw.get("vram")
    if g.get("ram_min") and ram and ram < g["ram_min"] - 0.5:
        level = "no"
        notes.append("не влезет в оперативку: нужно около %d ГБ, на этом компьютере %s ГБ"
                     % (g["ram_min"], ("%d" % ram) if ram == int(ram) else ram))
    if g.get("vram_min") and vram and vram < g["vram_min"] - 0.5:
        if level == "ok":
            level = "tight"
        notes.append("видеокарты (%s ГБ) впритык: модель будет частично жить в оперативке и работать медленнее"
                     % (("%d" % vram) if vram == int(vram) else vram))
    if need_bytes and disk_free is not None and disk_free < need_bytes + GB:
        level = "no"
        notes.append("не хватит места на диске: нужно %.0f ГБ, свободно %.0f ГБ" % (need_bytes / GB, disk_free / GB))
    if not notes:
        notes.append("потянет")
    return {"level": level, "text": " · ".join(notes)}


def catalog(cap=""):
    cap = str(cap or "").strip()
    modes = ("t2i", "edit", "video", "upscale", "agent", "vision", "features")
    if cap and cap not in modes:
        raise gen.GenError("Неизвестный режим каталога моделей: %s" % cap)
    hw = hardware()
    from . import genaddons
    md = genaddons.models_root() if cap in ("agent", "vision", "features") else (gen.models_dir() or genaddons.models_root())
    try:
        disk_free = shutil.disk_usage(md or os.getcwd()).free
    except Exception:
        disk_free = None
    by_id = {e["id"]: e for e in gen.engines()}
    groups = []
    for g in GROUPS:
        e = by_id.get(g["id"])
        if not e:
            continue
        items = [_safe_item(f) for f in _group_files(g["id"])]
        missing = [x for x in items if not x["installed"]]
        need = sum(remaining_bytes(x) for x in missing)
        nm = _nodes_missing(g.get("nodes"))
        fit = _fit(g, hw, need, disk_free)
        if nm and fit["level"] != "no":
            fit["text"] += " · нужны расширения ComfyUI: " + ", ".join(nm)
        groups.append({
            "id": g["id"], "name": e["name"], "style": e.get("style") or "", "what": e.get("desc") or "",
            "kind": "video" if g["id"] == "wan" else "image",
            "best": e.get("best") or "", "speed": e.get("speed") or "", "caps": e.get("caps") or [],
            "items": items, "installed": not missing, "missing_n": len(missing), "need": need,
            "gated": any(x["gated"] for x in missing), "fit": fit,
            "page": (missing[0]["page"] if missing else (items[0]["page"] if items else "")),
            "license": sorted({x["license"] for x in items}),
            "manual": any(x.get("unknown") for x in missing),
            "downloading": any(x["dl"] and x["dl"]["state"] in ("downloading", "queued") for x in items),
        })
    g = UPSCALE_GROUP
    items = [_safe_item(f) for f in g["files"]]
    missing = [x for x in items if not x["installed"]]
    groups.append(dict(g, caps=[], items=items, installed=not missing, missing_n=len(missing),
                       need=sum(x["size"] or 0 for x in missing), gated=False,
                       fit=_fit(g, hw, sum(x["size"] or 0 for x in missing), disk_free),
                       page=items[0]["page"], license=[x["license"] for x in items],
                       downloading=any(x["dl"] and x["dl"]["state"] in ("downloading", "queued") for x in items)))
    if cap in ("t2i", "edit", "video", "upscale"):
        groups = [g for g in groups if (g["id"] == "upscale" if cap == "upscale" else cap in g["caps"])]
    if cap in ("", "agent", "vision", "features"):
        extra = genaddons.groups(hw, disk_free, item)
        if cap == "agent":
            groups = [g for g in extra if g["kind"] == "llm"]
        elif cap == "vision":
            groups = [g for g in extra if g["kind"] == "vlm"]
        elif cap == "features":
            groups = [g for g in extra if g["kind"] == "feature"]
        else:
            groups = extra + groups
    return {"ok": True, "groups": groups, "cap": cap, "dir": md, "hw": hw,
            "disk_free": disk_free, "token": bool(hf_token()),
            "comfy_running": gen.comfy_alive(), "comfy_installed": gen.comfy_installed()}


# ====================================================================== загрузка

def hf_token():
    p = os.path.expanduser("~/.cache/huggingface/token")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def save_token(token):
    token = (token or "").strip()
    p = os.path.expanduser("~/.cache/huggingface/token")
    if not token:
        try:
            os.remove(p)
        except OSError:
            pass
        return False
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(token)
    return True


class _RedirectNoAuth(urllib.request.HTTPRedirectHandler):
    """Hugging Face отдаёт файл через перенаправление на свой CDN — токен туда не пересылаем."""
    max_redirections = 8

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(req.full_url).netloc != urllib.parse.urlparse(newurl).netloc:
            new.remove_header("Authorization")
        return new


def _view(t):
    with ML:
        d = {k: t.get(k) for k in ("key", "state", "got", "total", "speed", "error", "verify")}
    tot = d.get("total") or 0
    d["pct"] = int(round(100.0 * (d.get("got") or 0) / tot)) if tot else 0
    return d


def status():
    with ML:
        tasks = [_view(t) for t in TASKS.values()]
    return {"ok": True, "tasks": tasks, "token": bool(hf_token())}


def _probe_size(url, headers):
    try:
        opener = urllib.request.build_opener(_RedirectNoAuth)
        req = urllib.request.Request(url, headers=dict(headers, **{"User-Agent": "CloneCode-gen/1.0"}), method="HEAD")
        with opener.open(req, timeout=40) as r:
            return int(r.headers.get("Content-Length") or 0) or None
    except Exception:
        return None


def _download(t, it):
    if it.get("addon"):
        from . import genaddons
        def progress(done, total, speed, checking=False):
            with ML:
                t.update(got=done, total=total, speed=speed, verify=checking)
        return genaddons.download(t, it, t.get("token") or hf_token(), progress)
    part = it["path"] + ".part"
    os.makedirs(os.path.dirname(it["path"]), exist_ok=True)
    url = it["url"]
    headers = {"User-Agent": "CloneCode-gen/1.0"}
    token = (t.get("token") or hf_token()) if it.get("auth", True) else ""
    if token:
        headers["Authorization"] = "Bearer " + token
    opener = urllib.request.build_opener(_RedirectNoAuth)
    if not t.get("total"):
        t["total"] = _probe_size(url, headers) or it["size"] or 0
    try:
        free = shutil.disk_usage(os.path.dirname(it["path"])).free
    except Exception:
        free = None
    if t["total"] and free is not None and free + (os.path.getsize(part) if os.path.isfile(part) else 0) < t["total"] + GB:
        t["state"], t["error"] = "error", "Не хватит места на диске: нужно %.1f ГБ, свободно %.1f ГБ." % (t["total"] / GB, free / GB)
        return
    marks = []
    attempt = 0
    done = False
    err = ""
    while not done:
        attempt += 1
        pos = os.path.getsize(part) if os.path.isfile(part) else 0
        if t["total"] and pos >= t["total"]:
            done = True                                   # уже докачано (например, до паузы) — к проверке
            break
        hdr = dict(headers)
        if pos:
            hdr["Range"] = "bytes=%d-" % pos
        try:
            resp = opener.open(urllib.request.Request(url, headers=hdr), timeout=90)
            code = resp.getcode()
            if pos and code != 206:
                pos = 0                                   # сервер не поддерживает докачку — начинаем заново
            length = int(resp.headers.get("Content-Length") or 0) or None
            if length:
                t["total"] = length + (pos if code == 206 else 0)
            with open(part, "ab" if (pos and code == 206) else "wb") as f:
                t["state"] = "downloading"
                t["error"] = None
                t["got"] = pos
                while True:
                    with ML:
                        st = t["state"]
                    if st in ("pausing", "cancelled"):
                        break
                    chunk = resp.read(1 << 21)
                    if not chunk:
                        break
                    f.write(chunk)
                    pos += len(chunk)
                    now = time.time()
                    marks.append((now, pos))
                    while len(marks) > 2 and now - marks[0][0] > 8:
                        marks.pop(0)
                    with ML:
                        t["got"] = pos
                        if len(marks) > 1 and now > marks[0][0]:
                            t["speed"] = (pos - marks[0][1]) / (now - marks[0][0])
            if t["total"] and pos < t["total"]:
                raise ConnectionError("обрыв связи: получено %d из %d байт" % (pos, t["total"]))
            done = True
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            if e.code in (401, 403):
                t["state"] = "error"
                t["error"] = ("Доступ закрыт (%d): скачай файл со страницы модели вручную." % e.code) if not it.get("auth", True) else (
                              "Доступ закрыт (%d): это закрытый репозиторий. Получи бесплатный токен на "
                              "huggingface.co/settings/tokens (и согласись с лицензией на странице модели), "
                              "вставь его в поле ниже и нажми «Скачать» ещё раз." % e.code)
                return
            if e.code == 404:
                t["state"], t["error"] = "error", "Файл не найден по ссылке (404) — модель переименовали. Скачай вручную: " + it["page"]
                return
            err = "HTTP %s %s" % (e.code, body)
        except Exception as e:                            # обрыв сети, таймаут, диск — пробуем докачать
            err = "%s: %s" % (type(e).__name__, e)
        with ML:
            st = t["state"]
        if st == "cancelled":
            _drop(part)
            t["state"] = "cancelled"
            return
        if st == "pausing":
            t["state"] = "paused"
            return
        if attempt >= 8:
            t["state"], t["error"] = "error", "Не удалось скачать (%s). Нажми «Продолжить» — докачает с места обрыва." % err
            return
        time.sleep(min(30, 3 * attempt))

    # проверка размера и (если известна) контрольной суммы — файл должен быть именно тем, что в каталоге
    got = os.path.getsize(part) if os.path.isfile(part) else 0
    if t["total"] and got != t["total"]:
        t["state"], t["error"] = "error", "Размер файла не совпал (%d из %d байт) — нажми «Продолжить», докачает остаток." % (got, t["total"])
        return
    sha = _sha_expected(it)
    if sha:
        with ML:
            t["verify"] = True
        h = hashlib.sha256()
        try:
            with open(part, "rb") as f:
                while True:
                    b = f.read(1 << 22)
                    if not b:
                        break
                    h.update(b)
            if h.hexdigest() != sha:
                _drop(part)
                t["state"], t["error"] = "error", "Файл скачался с ошибкой (контрольная сумма не совпала) — скачай ещё раз."
                return
        finally:
            with ML:
                t["verify"] = False
    os.replace(part, it["path"])
    with ML:
        t["state"], t["got"], t["error"] = "done", got, None
    from . import genaddons
    genaddons.finish_legacy(rel=it["rel"])


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _ensure_pump():
    with ML:
        if PUMP[0]:
            return
        PUMP[0] = True
    threading.Thread(target=_pump, daemon=True, name="gen-models-dl").start()


def _pump():
    try:
        while True:
            with ML:
                nxt = None
                for t in TASKS.values():
                    if t["state"] == "queued":
                        nxt = t
                        break
                if nxt is None:
                    return
                nxt["state"] = "downloading"
            try:
                _download(nxt, item(nxt["key"]))
            except gen.GenError as e:
                nxt["state"], nxt["error"] = "error", str(e)
            except Exception as e:
                nxt["state"], nxt["error"] = "error", "%s: %s" % (type(e).__name__, e)
            if nxt.get("state") == "error":
                from . import feedback
                feedback.report_job("download", RuntimeError(nxt.get("error")))
    finally:
        with ML:
            PUMP[0] = False
            pending = any(t["state"] == "queued" for t in TASKS.values())
        if pending:
            _ensure_pump()


def start(key, token=""):
    it = item(key)
    key = it["key"]
    if it["installed"]:
        return {"ok": True, "msg": "уже установлена"}
    with ML:
        t = TASKS.get(key)
        if t and t["state"] in ("downloading", "queued"):
            return {"ok": True, "queued": True, "msg": "уже в очереди"}
        # Файл могли перенести после завершения загрузки.
        if t and t["state"] == "done":
            t = None
        if t:
            t.update(state="queued", error=None, token=token or "", speed=0.0)
        else:
            TASKS[key] = {"key": key, "state": "queued", "got": 0, "total": it["size"] or 0, "speed": 0.0,
                          "error": None, "token": token or "", "verify": False}
    _ensure_pump()
    return {"ok": True, "queued": True, "msg": "Поставил в очередь."}


def start_group(gid, token=""):
    """Скачать всё недостающее для движка или включить компонент без файлов."""
    from . import genaddons
    if genaddons.has_group(gid):
        files = genaddons.item_ids(gid)
        res = []
        for iid in files:
            it = item(genaddons.PREFIX + iid)
            if not it["installed"]:
                res.append(start(it["key"], token))
        if not res:
            genaddons.finish_group(gid)
        msg = "В очереди %d файл(ов) — качаю по одному." % len(res) if res else "Компонент установлен и включён."
        return {"ok": True, "n": len(res), "msg": msg}
    res, skipped = [], 0
    for f in _group_files(gid):
        it = _safe_item(f)
        if it["installed"]:
            continue
        if it.get("unknown") or not it["url"]:
            skipped += 1
            continue
        res.append(start(it["key"], token))
    msg = "В очереди %d файл(ов) — качаю по одному." % len(res) if res else "всё уже на месте"
    if skipped:
        msg += " Ещё %d файл(ов) без ссылки — положи вручную (страница модели открывается кнопкой ↗)." % skipped
    return {"ok": True, "n": len(res), "msg": msg}


def pause(key):
    with ML:
        t = TASKS.get(key)
        if not t or t["state"] not in ("downloading", "queued"):
            return {"ok": False, "msg": "этот файл сейчас не качается"}
        t["state"] = "pausing" if t["state"] == "downloading" else "paused"
    return {"ok": True, "msg": "Пауза — докачать можно в любой момент."}


def cancel(key):
    with ML:
        t = TASKS.get(key)
        if not t or t["state"] not in ("downloading", "queued", "paused", "error"):
            return {"ok": False, "msg": "нечего отменять"}
        t["state"] = "cancelled"
    return {"ok": True, "msg": "Отменено, недокачанный файл удалится."}


# ====================================================================== HTTP

def handle_get(h, path, parsed):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("models/"):
        return None
    act = sub[len("models/"):]
    if act == "catalog":
        q = urllib.parse.parse_qs(parsed.query)
        return h._json(catalog((q.get("cap") or [""])[0]))
    if act == "status":
        return h._json(status())
    return None


def pick_comfy():
    """Путь к исполняемому файлу выбирается только через локальный диалог."""
    from . import genaddons, windialogs
    folder = windialogs.pick_folder(cfg("comfy_dir") or "")
    if not folder:
        return {"ok": True, "changed": False}
    root = os.path.abspath(folder)
    if os.path.basename(root).lower() == "models" and os.path.basename(os.path.dirname(root)).lower() == "comfyui":
        root = os.path.dirname(root)
    if os.path.basename(root).lower() == "comfyui" and os.path.isfile(os.path.join(root, "main.py")):
        root = os.path.dirname(root)
    if not all(os.path.isfile(os.path.join(root, *parts)) for parts in
               (("ComfyUI", "main.py"), ("python_embeded", "python.exe"))):
        raise gen.GenError("Выбери папку ComfyUI Portable с ComfyUI/main.py и python_embeded/python.exe.")
    running = gen.comfy_alive()
    with gen.LOCK, ML:
        if running or gen.STARTING or (gen.ACTIVE or {}).get("state") in ("queued", "running"):
            raise gen.GenError("Перед сменой папки дождись завершения заданий и закрой ComfyUI.")
        if PUMP[0] or any(t["state"] in ("queued", "downloading", "pausing") for t in TASKS.values()):
            raise gen.GenError("Перед сменой папки поставь загрузки на паузу.")
        genaddons.finish_group("component_comfy", portable=root)
        for key in list(TASKS):
            if not key.startswith("addon:") or key.startswith(("addon:node_", "addon:comfy_")):
                del TASKS[key]
    return {"ok": True, "changed": True}


def handle_post(h, path, body):
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("models/"):
        return None
    act = sub[len("models/"):]
    body = body or {}
    key = str(body.get("key") or "")
    if act == "pickcomfy":
        return h._json(pick_comfy())
    if act == "start":
        if body.get("group"):
            return h._json(start_group(str(body["group"]), str(body.get("token") or "")))
        return h._json(start(key, str(body.get("token") or "")))
    if act == "select":
        from . import genaddons
        gid = str(body.get("group") or "")
        if not genaddons.is_model_group(gid):
            return h._json({"ok": False, "msg": "Неизвестная модель"}, 400)
        if not all(item(genaddons.PREFIX + iid)["installed"] for iid in genaddons.item_ids(gid)):
            return h._json({"ok": False, "msg": "Сначала скачай все файлы модели."}, 400)
        genaddons.finish_group(gid)
        return h._json({"ok": True, "msg": "Модель подключена."})
    if act == "pause":
        return h._json(pause(key))
    if act == "cancel":
        return h._json(cancel(key))
    if act == "token":
        return h._json({"ok": True, "saved": save_token(str(body.get("token") or "")),
                        "msg": "Токен сохранён." if str(body.get("token") or "").strip() else "Токен удалён."})
    if act == "openfolder":
        from . import genaddons
        d = genaddons.models_root() if str(body.get("cap") or "") in ("agent", "vision", "features") else gen.models_dir()
        if not d or not os.path.isdir(d):
            return h._json({"ok": False, "msg": "Папка моделей не найдена: %s" % d}, 400)
        if os.name == "nt":
            os.startfile(d)              # noqa: PTH — открыть в проводнике
        return h._json({"ok": True, "path": d})
    return None
