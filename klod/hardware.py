# -*- coding: utf-8 -*-
"""Проверка железа (Windows): процессор, ОЗУ, видеокарты с VRAM, драйвер NVIDIA, диски.

Только стандартная библиотека: модуль работает и внутри PyInstaller-сборки установщика
(installer/installer.py), и в самом приложении. На не-Windows ничего не падает —
возвращаются лишь общие данные (процессор, ОЗУ, диски).

Здесь же — честный вердикт «что потянет этот компьютер» (potential): уровни от
«только чат-бот» до «топ». Пороги — про ЗАГРУЗКУ моделей, а не про скорость: если
модель физически не влезает в ОЗУ/VRAM — она для этого железа недоступна.
"""
import ctypes
import os
import platform
import re
import shutil
import subprocess
import sys

MB = 1024 * 1024
GB = 1024 ** 3
NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0

# ---------------------------------------------------------------- честная оценка «что потянет»

# Уровни потенциала: от «только чат-бот» до «топ». Пороги — про то, что физически влезает в память,
# а не про маркетинг. Тексты пишут прямо, без смягчений: пользователь должен понять, что его ждёт.
POTENTIAL = [
    {"id": 0, "name": "Ниже минимума", "tone": "danger",
     "head": "Честно: этому компьютеру нейросети не по зубы. Максимум — чат-бот, и то очень простой.",
     "points": [
         "Вытянет только крошечную модель (~1 ГБ): отвечает медленно и годится разве что как очень "
         "простой калькулятор и собеседник на пару фраз.",
         "Картинки — нет. Видео — нет. Агент, который читает файлы и пишет код, — нет: память кончится "
         "раньше, чем он додумает ответ.",
         "Что изменит дело: оперативка хотя бы 16 ГБ и любая видеокарта с 6–8 ГБ памяти — тогда появятся "
         "нормальный агент и картинки."]},
    {"id": 1, "name": "Слабая", "tone": "danger",
     "head": "Слабое железо. Чат-бот — да. Картинки — со скрипом. Видео — нет.",
     "points": [
         "Агент: только маленькие модели (1–3 ГБ){cpu_note}.",
         "Картинки: {img_note}",
         "Большие модели и видео — забудьте: памяти не хватает физически.",
         "Апгрейд, который всё меняет: видеокарта на 8–12 ГБ памяти и 32 ГБ оперативки."]},
    {"id": 2, "name": "Средняя", "tone": "warn",
     "head": "Среднячок: чат с агентом и картинки — нормально, всё тяжёлое — медленно или никак.",
     "points": [
         "Агент: лёгкие и средние модели — шустро. Большой «мозг» на 20 ГБ{brain_note}.",
         "Картинки: аниме и фото — 2–4 минуты на картинку; тяжёлые (Ideogram, Qwen Image, FLUX) — на пределе, "
         "по 5–15 минут.",
         "Видео — нет: нужно 8 ГБ видеопамяти и 24 ГБ оперативки."]},
    {"id": 3, "name": "Хорошая", "tone": "ok",
     "head": "Хорошая рабочая машина: агент с большим «мозгом» и любые картинки — да; видео — с терпением.",
     "points": [
         "Агент: «мозг» на 20 ГБ тянет — из оперативки, скорость приличная. Именно на такой конфигурации "
         "автор ежедневно гоняет проект.",
         "Картинки: все. Аниме и фото — 1–2 минуты, Ideogram и FLUX — 20–50 секунд после загрузки "
         "(сама загрузка — 2–3 минуты).",
         "Видео: Wan 2.2 потянет — 40–60 минут на 3-секундный ролик.",
         "Модели на 30+ ГБ (Qwen4-35B) — нет: нужно 48–64 ГБ оперативки."]},
    {"id": 4, "name": "Мощная", "tone": "ok",
     "head": "Мощная машина — потянет всё из списка, кроме самого жирного на пределе.",
     "points": [
         "Агент: большие модели на 30–35 ГБ — целиком или почти целиком в видеокарте, быстро и с длинным контекстом.",
         "Картинки: любые, по 10–30 секунд на штуку; тяжёлые модели можно держать загруженными одновременно.",
         "Видео: Wan 2.2 — 15–25 минут на ролик вместо 40–60.",
         "Можно ставить сразу много моделей — памяти хватает, ограничение только место на диске."]},
    {"id": 5, "name": "Топ", "tone": "ok",
     "head": "У вас — топ. Здесь можно практически всё, что умеют локальные нейросети на сегодня.",
     "points": [
         "Агент: самые большие открытые модели (Qwen4-35B, 35 ГБ) — целиком в видеопамяти, без выгрузки "
         "в оперативку: быстро и с огромным контекстом.",
         "Картинки: любая модель из списка, по 5–15 секунд на картинку, хоть сериями по четыре.",
         "Видео: Wan 2.2 в полном качестве — 5–10 минут на ролик; можно пробовать ролики длиннее.",
         "Агент, зрение и генерация работают одновременно — на всё хватает памяти.",
         "Ограничение одно: место на диске — под все модели сразу нужно около 250 ГБ."]},
]

_TIERS_TXT = {"i3": 1.2, "i5": 2.0, "i7": 2.5, "i9": 3.0, "r3": 1.2, "r5": 2.0, "r7": 2.5, "r9": 3.0}


def cpu_score(name):
    """Оценка процессора 0.5–3.3: класс линейки + поколение + мобильность. Нужна для вердикта,
    а не для выбора сборок. None — процессор не распознан (тогда на вердикт он не влияет)."""
    n = " ".join((name or "").lower().split()) + " "
    if re.search(r"celeron|pentium|atom|athlon|\bn\d{3,4}\b|e-?\d{4}\b|a\d{1,2}-?\d{4}\b", n):
        return 0.5
    if re.search(r"threadripper|epyc", n):
        return 3.3
    m = re.search(r"ryzen ai ([3579])", n)
    if m:
        score = _TIERS_TXT["r" + m.group(1)] + 0.3
    else:
        m = re.search(r"ryzen(?: [a-z]+){0,2}? ([3579])(?: [a-z]+)* (\d{3,5})", n)
        if m:
            score = _TIERS_TXT["r" + m.group(1)]
            if int(m.group(2)) >= 5000:
                score += 0.3
            if re.search(r"\d{4,5}[uh]\b", n):
                score -= 0.4
        else:
            m = re.search(r"(ultra )?([3579])[- ](\d{3,5})", n)
            if not m or not ("intel" in n or "core" in n):
                return None
            ultra = bool(m.group(1))
            score = _TIERS_TXT["i" + m.group(2)] + (0.2 if ultra else 0)
            num = int(m.group(3))
            gen = num // 1000                      # 8550 -> 8-е поколение, 12600 -> 12-е
            if ultra:
                pass                                  # Ultra 200/300 — своя нумерация
            elif gen >= 12:
                score += 0.3
            elif gen <= 8:
                score -= 0.3
            if re.search(r"\d{4,5}[uh]\b", n):
                score -= 0.4
    return round(max(0.4, score), 1)


def potential(hw):
    """Честный вердикт: {'level', 'name', 'tone', 'head', 'points', 'cpu', 'vram', 'ram', 'disk'}."""
    gpus = [g for g in (hw.get("gpus") or []) if not g.get("virtual")]
    discrete = [g for g in gpus if not g.get("integrated")]
    vram = (max((g.get("vram_gb") or 0) for g in discrete) if discrete else 0)
    ram = int(hw.get("ram_gb_round") or 0)
    disks = hw.get("disks") or []
    free = max((d["free_gb"] for d in disks), default=0.0)
    ssd = any(d.get("media") == "SSD" for d in disks)
    cs = cpu_score((hw.get("cpu") or {}).get("name"))
    level = 0
    if ram >= 16 or (discrete and ram >= 8):
        level = 1
    if ram >= 16 and vram >= 6:
        level = 2
    if ram >= 32 and vram >= 8:
        level = 3
    if ram >= 64 and vram >= 16:
        level = 4
    if ram >= 96 and vram >= 24 and (cs is None or cs >= 2.3) and free >= 400:
        level = 5
    P = dict(POTENTIAL[level])
    if ram < 4 or (cs == 0.5 and ram < 8):
        P.update(head="Этот компьютер ниже минимума: обновите железо, установка бесполезна.",
                 points=["Даже самой маленькой модели не хватит памяти или процессорного запаса для полезной работы.",
                         "Нужен 64-разрядный ПК с Windows 10/11 и хотя бы 8 ГБ ОЗУ. Для комфортной работы — 16 ГБ.",
                         "Для картинок нужна дискретная видеокарта с 6–8 ГБ VRAM; для видео и больших моделей — 32 ГБ ОЗУ и 8+ ГБ VRAM."])
    cpu_note = (" — на процессоре, 3–8 слов в секунду" if not discrete else " — быстро")
    if discrete and vram < 4:
        cpu_note = " — видеокарта слабая, почти всё на процессоре"
    img_note = ("только на процессоре — 10–30 минут на картинку. Это не работа, а мучение."
                if not discrete else "аниме и простые фото — 3–6 минут на картинку.")
    brain_note = ""
    if ram < 32:
        brain_note = " — нет, нужно 32 ГБ оперативки"
    elif vram < 8:
        brain_note = " — влезет, но медленно: считать будет процессор"
    points = [x.format(cpu_note=cpu_note, img_note=img_note, brain_note=brain_note) for x in P["points"]]
    # замечания о дисках и драйвере — только по делу
    if free < 20:
        points.append("На дисках свободно всего %s ГБ — влезет только лёгкий агент (3–8 ГБ)." % _fmt(free))
    elif free < 60:
        points.append("Свободно %s ГБ на самом просторном диске — хватит на агента и пару моделей картинок; всё сразу не влезет." % _fmt(free))
    if disks and not ssd and ram >= 16:
        points.append("SSD не найден: большие модели с HDD грузятся по 5–10 минут.")
    if "обновите драйвер" in (hw.get("llama_reason") or ""):
        points.append(hw["llama_reason"] + ".")
    P.update(level=level, points=points, cpu=cs, vram=vram, ram=ram, disk_free=free)
    return P


def _fmt(v):
    return ("%.1f" % v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


# ---------------------------------------------------------------- ОС и процессор

def is_windows():
    return sys.platform.startswith("win")


def _reg_read(path, name):
    if not is_windows():
        return None, None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return winreg.QueryValueEx(k, name)
    except OSError:
        return None, None


def _windows():
    v = sys.getwindowsversion()
    build = v.build
    if build >= 22000:
        name = "Windows 11"
    elif build >= 10240:
        name = "Windows 10"
    else:
        name = "Windows %s" % v.major
    disp, _ = _reg_read(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "DisplayVersion")
    return {"name": name, "display": str(disp or ""), "build": build,
            "arch": platform.machine() or "", "ok": build >= 10240 and (platform.machine() or "").lower() in ("amd64", "x86_64")}


def _cpu():
    name, cores, logical = platform.processor() or "", None, None
    if is_windows():
        base = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        v, _ = _reg_read(base, "ProcessorNameString")
        if v:
            name = v
        v, _ = _reg_read(base, "NumberOfCores")
        if isinstance(v, int):
            cores = v
        v, _ = _reg_read(base, "NumberOfLogicalProcessors")
        if isinstance(v, int):
            logical = v
    name = " ".join(str(name).split())
    return {"name": name or platform.processor() or "неизвестный процессор",
            "cores": cores or max(1, (os.cpu_count() or 2) // 2), "threads": logical or os.cpu_count() or 1}


# ---------------------------------------------------------------- память

def _memory():
    """(доступно ОЗУ ГБ, установлено ГБ или None)."""
    total = installed = None
    if is_windows():
        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        try:
            ms = _MS()
            ms.dwLength = ctypes.sizeof(_MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                total = ms.ullTotalPhys / GB
                avail = ms.ullAvailPhys / GB
            else:
                avail = None
            kb = ctypes.c_ulong(0)
            if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb)) and kb.value:
                installed = kb.value / 1024.0 / 1024.0      # КБ -> ГБ
        except Exception:
            avail = None
    else:
        try:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GB
            avail = None
        except Exception:
            avail = None
    return total, installed, avail


# ---------------------------------------------------------------- видеокарты

_GPU_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
_VIRTUAL_RE = re.compile(r"basic render|basic display|remote|virtual|parsec|displaylink|spacedesk|"
                         r"software|hyper-v video|vmware|virtualbox|qxl|bus enumerator|idd", re.I)


def _nvidia_smi():
    exe = shutil.which("nvidia-smi")
    if not exe:
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        exe = cand if os.path.isfile(cand) else None
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
    except Exception:
        return []
    out = []
    for line in (r.stdout or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3 and parts[1].isdigit():
            out.append({"name": parts[0], "vram_mb": int(parts[1]), "driver": parts[2]})
    return out


def _gpu_registry():
    if not is_windows():
        return []
    import winreg
    out = []
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _GPU_CLASS)
    except OSError:
        return out
    i = 0
    while True:
        try:
            sub = winreg.EnumKey(key, i)
        except OSError:
            break
        i += 1
        if not re.fullmatch(r"\d{4}", sub):
            continue
        p = _GPU_CLASS + "\\" + sub
        desc, _ = _reg_read(p, "DriverDesc")
        if not desc:
            continue
        dev, _ = _reg_read(p, "MatchingDeviceId")
        vram = None
        v, _ = _reg_read(p, "HardwareInformation.qwMemorySize")
        if v is not None:
            vram = int.from_bytes(v, "little") if isinstance(v, bytes) else int(v)
        if not vram:
            v, _ = _reg_read(p, "HardwareInformation.MemorySize")
            if isinstance(v, bytes):
                v = int.from_bytes(v, "little")
            if v:
                vram = int(v)
        ver, _ = _reg_read(p, "DriverVersion")
        out.append({"name": str(desc).strip(), "device_id": str(dev or "").lower(),
                    "vram_bytes": vram or None, "driver_reg": str(ver) if ver else ""})
    return out


def _gpu_vendor(name, device_id):
    n = (name or "").lower()
    d = (device_id or "").lower()
    if "ven_10de" in d or "nvidia" in n or "geforce" in n or "quadro" in n or re.search(r"\brtx\b|\bgtx\b|tesla|titan", n):
        return "nvidia"
    if "ven_1002" in d or "ven_1022" in d or "radeon" in n or "firepro" in n:
        return "amd"
    if "ven_8086" in d or "intel" in n or re.search(r"\barc\b", n):
        return "intel"
    return "other"


def _integrated(vendor, name):
    n = (name or "").lower()
    if vendor == "intel":
        return not bool(re.search(r"\barc\b|\b[ab]\d{3}[mw]?\b", n))
    if vendor == "amd":
        return bool(re.search(r"radeon.*graphics|vega \d+ graphics", n)) and not re.search(r"\brx\b|\bpro\b", n)
    return False


def _nv_driver_from_reg(ver):
    """DriverVersion в реестре вида '32.0.15.6140' -> '561.40'; '3.2.0.0' -> None."""
    if not ver:
        return None
    digits = re.sub(r"\D", "", ver)
    if len(digits) < 5:
        return None
    return "%s.%s" % (digits[-5:-2], digits[-2:])


def _nvidia_gen(name):
    """Поколение NVIDIA по имени: 10 = GTX 10xx, 30 = RTX 30xx, 50 = RTX 50xx, 0 = неизвестно."""
    n = (name or "").lower()
    m = re.search(r"(?:gtx|rtx)\s*(\d{4})", n)
    if m:
        return int(m.group(1)) // 100
    if "blackwell" in n or re.search(r"rtx pro\s*[456]000", n):
        return 50
    m = re.search(r"rtx\s*a(\d{4})", n)            # RTX A2000…A6000 (Ampere)
    if m:
        return 30
    if "ada" in n:
        return 40
    if re.search(r"titan rtx|t4\b", n):
        return 20                                  # Turing
    if re.search(r"titan v|v100", n):
        return 13                                  # Volta: CUDA 13 не поддерживает
    return 0


def gpus():
    """Список видеокарт: name, vendor (nvidia|amd|intel|other), vram_gb (или None), integrated, virtual, driver."""
    regs = _gpu_registry()
    smi = _nvidia_smi()
    out = []
    for g in regs:
        name = g["name"]
        vendor = _gpu_vendor(name, g["device_id"])
        vram = g["vram_bytes"]
        driver = None
        if vendor == "nvidia":
            for s in smi:
                if s["name"].lower() == name.lower():
                    vram = s["vram_mb"] * MB
                    break
            if smi:
                driver = smi[0]["driver"]
            if not driver:
                driver = _nv_driver_from_reg(g["driver_reg"])
        if vram and vram >= 4 * GB - 16 * MB and vram < 4 * GB:
            vram = 4 * GB                          # DWORD в реестре обрезан: «4 ГБ или больше»
        out.append({"name": name, "vendor": vendor,
                    "vram_gb": round(vram / GB, 1) if vram else None,
                    "integrated": _integrated(vendor, name) if vendor != "nvidia" else False,
                    "virtual": bool(_VIRTUAL_RE.search(name)),
                    "driver": driver})
    return out


def main_gpu(gpus_):
    """Основная карта: дискретная с наибольшим VRAM, иначе первая реальная, иначе None."""
    real = [g for g in gpus_ if not g["virtual"]]
    if not real:
        return None
    ded = [g for g in real if not g["integrated"]]
    pool = ded or real
    return max(pool, key=lambda g: (g["vram_gb"] or 0))


# ---------------------------------------------------------------- выбор сборок

def llama_backend(gpus_):
    """(backend, пояснение) для llama.cpp: cuda-12.4 | cuda-13.5 | vulkan | cpu."""
    nv = [g for g in gpus_ if g["vendor"] == "nvidia" and not g["virtual"]]
    main = main_gpu(gpus_)
    if nv and main:
        drv = int((main.get("driver") or "0").split(".")[0]) if (main.get("driver") or "").split(".")[0].isdigit() else 0
        gen = max(_nvidia_gen(g["name"]) for g in nv)
        if gen >= 50:
            # Blackwell не поддерживается CUDA 12.4 — нужна сборка 13.x и драйвер >= 580
            if drv >= 580:
                return "cuda-13.5", "CUDA 13.5 — карта RTX 50-й серии (драйвер %d)" % drv
            return "vulkan", ("драйвер NVIDIA %d старее 580 — для RTX 50-й серии обновите драйвер NVIDIA "
                              "(nvidia.com/drivers); пока ставлю сборку Vulkan" % drv)
        if drv >= 552:
            return "cuda-12.4", "CUDA 12.4 (драйвер %d)" % drv
        return "vulkan", "драйвер NVIDIA %d старее 552 — обновите драйвер NVIDIA (nvidia.com/drivers); пока ставлю сборку Vulkan" % drv
    if any(g["vendor"] in ("amd", "intel") for g in gpus_ if not g["virtual"]):
        return "vulkan", "AMD/Intel — сборка Vulkan"
    return "cpu", "видеокарта не найдена — сборка для процессора"


def comfy_variant(gpus_):
    """(variant, пояснение) для ComfyUI portable: nvidia | nvidia_cu126 | amd | intel."""
    nv = [g for g in gpus_ if g["vendor"] == "nvidia" and not g["virtual"]]
    if nv:
        gen = min(_nvidia_gen(g["name"]) for g in nv)
        if 0 < gen < 20:
            return "nvidia_cu126", "сборка cu126 — для карт старее RTX 20-й серии"
        return "nvidia", "сборка NVIDIA (CUDA)"
    if any(g["vendor"] == "amd" and not g["integrated"] for g in gpus_):
        return "amd", "сборка AMD (ROCm; ускорение на RX 7000/9000, остальное — на процессоре)"
    if any(g["vendor"] == "intel" and not g["integrated"] for g in gpus_):
        return "intel", "сборка Intel Arc"
    return "nvidia", "дискретной видеокарты нет — генерация пойдёт на процессоре (медленно)"


# ---------------------------------------------------------------- диски

def _drive_type(root):
    if not is_windows():
        return 3
    try:
        return ctypes.c_uint(ctypes.windll.kernel32.GetDriveTypeW(root)).value
    except Exception:
        return 3


def _disk_media():
    """{'C': 'SSD', 'D': 'HDD'} — тип носителя по букве (best-effort, PowerShell)."""
    if not is_windows():
        return {}
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
          "Get-Partition | Where-Object { $_.DriveLetter } | ForEach-Object { "
          "$d = Get-Disk -Number $_.DiskNumber; "
          "$p = Get-PhysicalDisk | Where-Object { [string]$_.DeviceId -eq [string]$d.Number }; "
          "'{0}|{1}|{2}' -f $_.DriveLetter, $d.FriendlyName, $p.MediaType }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                           capture_output=True, timeout=40, creationflags=NO_WINDOW)
        text = r.stdout.decode("utf-8", "replace")
    except Exception:
        return {}
    out = {}
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and len(parts[0]) == 1:
            media = parts[2].strip().upper()
            if media in ("SSD", "HDD", "SCM"):
                out[parts[0].upper()] = media
    return out


def _disks():
    media = _disk_media() if is_windows() else {}
    out = []
    if is_windows():
        roots = [l + ":\\" for l in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]
    else:
        roots = ["/"]
    for root in roots:
        if not os.path.exists(root):
            continue
        if is_windows() and _drive_type(root) != 3:     # только локальные фиксированные диски
            continue
        try:
            u = shutil.disk_usage(root)
        except OSError:
            continue
        out.append({"drive": root, "free_gb": round(u.free / GB, 1), "total_gb": round(u.total / GB, 1),
                    "media": media.get(root[0], "")})
    return out


# ---------------------------------------------------------------- всё вместе

def detect():
    """Снимок железа одним словарём (для установщика и логов)."""
    if is_windows():
        osinfo = _windows()
    else:
        osinfo = {"name": platform.system() or "OS", "display": platform.release() or "", "build": 0,
                  "arch": platform.machine() or "", "ok": False}
    total, installed, avail = _memory()
    ram = round(total, 1) if total else (round(installed, 1) if installed else 0)
    gpu_list = gpus()
    main = main_gpu(gpu_list)
    backend, breason = llama_backend(gpu_list)
    variant, vreason = comfy_variant(gpu_list)
    hw = {
        "os": osinfo,
        "cpu": _cpu(),
        "ram_gb": ram,
        "ram_gb_round": int(round(ram)) if ram else 0,
        "ram_installed_gb": round(installed, 1) if installed else None,
        "ram_avail_gb": round(avail, 1) if avail is not None else None,
        "gpus": gpu_list,
        "gpu": main["name"] if main else "",
        "vram_gb": (main or {}).get("vram_gb") or 0,
        "nvidia_driver": (main or {}).get("driver") if (main or {}).get("vendor") == "nvidia" else None,
        "llama_backend": backend,
        "llama_reason": breason,
        "comfy_variant": variant,
        "comfy_reason": vreason,
        "disks": _disks(),
    }
    return hw


def summary(hw):
    """Короткие строки «параметр — значение» для экрана установщика и логов."""
    rows = [
        ("ОС", "%s %s (сборка %s)" % (hw["os"].get("name"), hw["os"].get("display") or "", hw["os"].get("build"))),
        ("Процессор", "%s · %s ядер / %s потоков" % (hw["cpu"]["name"], hw["cpu"]["cores"], hw["cpu"]["threads"])),
        ("Память", "%s ГБ ОЗУ%s" % (_fmt(hw.get("ram_gb")),
                                   (" (свободно %s ГБ)" % _fmt(hw.get("ram_avail_gb"))) if hw.get("ram_avail_gb") is not None else "")),
        ("Видеокарта", "; ".join("%s%s" % (x["name"], (" · %s ГБ VRAM" % _fmt(x["vram_gb"])) if x.get("vram_gb") else " · встроенная")
                                  for x in hw.get("gpus") or []) or "не найдена"),
        ("Драйвер NVIDIA", str(hw.get("nvidia_driver") or "—")),
        ("llama.cpp", "%s — %s" % (hw.get("llama_backend"), hw.get("llama_reason"))),
        ("ComfyUI", "%s — %s" % (hw.get("comfy_variant"), hw.get("comfy_reason"))),
    ]
    return rows
