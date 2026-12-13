# -*- coding: utf-8 -*-
"""
Установщик Clone Code: мастер (Tkinter) и консольные режимы.

    CloneCode-Setup.exe                         Студия без моделей, папки и ярлыки
    CloneCode-Setup.exe --advanced              мастер с выбором моделей и компонентов
    CloneCode-Setup.exe --selftest  [--net]     проверить железо, вердикт и планы, JSON в --log (или на консоль)
    CloneCode-Setup.exe --plan models=qwen3_4b,animagine features=voice
                                                показать, что будет скачано
    CloneCode-Setup.exe --unattended --models qwen3_4b,qwen36_35b,vlm_3b --features voice
        --install-dir D:\\CloneCode --models-dir D:\\CloneCode\\models [--data-dir ...] [--comfy-dir ...]
        [--hf-token ...] [--tg-token ...] [--log файл]
                                                без явного выбора устанавливается только Студия

Только стандартная библиотека: файл собирается в один exe через installer/build_installer.py.
"""
import ctypes
import json
import os
import platform                                   # noqa: F401  см. _STDLIB_FOR_PAYLOAD
import queue
import shutil                                     # noqa: F401
import subprocess                                 # noqa: F401
import sys
import threading
import time
import traceback
import webbrowser

try:
    import winreg                                  # noqa: F401
except ImportError:                                # не Windows
    pass

# Копия klod/hardware.py лежит в payload как данные: PyInstaller не разбирает её импорты,
# поэтому стандартные модули, которые ей нужны, импортированы здесь явно — иначе в собранном
# exe будет «ModuleNotFoundError: No module named 'platform'». Держать в согласии с klod/hardware.py.
_STDLIB_FOR_PAYLOAD = ("ctypes", "platform", "shutil", "subprocess", "winreg")

HERE = os.path.dirname(os.path.abspath(__file__))


def _setup_paths():
    base = getattr(sys, "_MEIPASS", None)
    if base:
        sys.path.insert(0, os.path.join(base, "payload"))     # klod.hardware из payload
        sys.path.insert(0, base)
    else:
        sys.path.insert(0, HERE)
        sys.path.insert(0, os.path.dirname(HERE))


_setup_paths()

import catalog  # noqa: E402
import core  # noqa: E402
import models  # noqa: E402
import tasks  # noqa: E402
from install import Installer  # noqa: E402
from klod import report_channel as reports
from klod import hardware as hwmod  # noqa: E402

APP_VERSION = catalog.APP_VERSION
DEFAULT_LOG = os.path.join(os.environ.get("TEMP") or os.path.expanduser("~"), "clone-code-setup.log")


# ====================================================================== вывод (консоль/файл)

class Out:
    """print, который не падает без консоли (собранный exe — windowed): пишет в лог-файл."""

    def __init__(self, path=None):
        self.f = None
        self.path = path
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
            self.f = open(path, "w", encoding="utf-8", buffering=1)
        if sys.stdout is None and os.name == "nt":
            try:
                if ctypes.windll.kernel32.AttachConsole(-1):        # консоль, из которой нас запустили
                    ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # UTF-8: иначе кириллица в консоли — каша
                    try:
                        ctypes.windll.kernel32.SetConsoleCP(65001)
                    except Exception:
                        pass
                    sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
                    sys.stderr = sys.stdout
            except Exception:
                pass

    def print(self, *parts):
        line = " ".join(str(p) for p in parts)
        try:
            if sys.stdout is not None:
                sys.stdout.write(line + "\n")
                sys.stdout.flush()
        except Exception:
            pass
        if self.f:
            self.f.write(line + "\n")

    def close(self):
        if self.f:
            self.f.close()


def message_box(text, title="Clone Code", kind=0):
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, text, title, kind | 0x40000)
        except Exception:
            pass


def parse_args(argv):
    """--key=value | --key value | --flag (флаги без значения: selftest, plan, unattended, net)."""
    flags = {"selftest", "plan", "unattended", "net", "help", "autostart", "advanced"}
    a = {}
    i = 0
    while i < len(argv):
        tok = argv[i]
        if not tok.startswith("--") and "=" in tok:       # «models=a,b» после --plan/--unattended
            key, val = tok.split("=", 1)
            a[key] = val
            i += 1
            continue
        if tok.startswith("--"):
            key, sep, val = tok[2:].partition("=")
            if sep:
                a[key] = val
            elif key in flags:
                a[key] = True
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--") and "=" not in argv[i + 1].split("\\")[0].split("/")[0]:
                a[key] = argv[i + 1]
                i += 1
            else:
                a[key] = True
        i += 1
    return a


# ====================================================================== консольные режимы

# Старый синтаксис --tier/--engines понимаем, чтобы не ломать чужие скрипты: сэтап = набор моделей
LEGACY_TIERS = {"lite": ("qwen3_4b",), "basic": ("qwen3_4b",), "standard": ("qwen3_4b", "qwen36_35b"),
                "ultra": ("qwen3_4b", "qwen36_35b"), "max": ("qwen3_4b", "qwen36_35b")}


def opts_from_args(a, hw):
    paths = core.default_paths(hw)
    install_dir = core.normalize_dir("install_dir", a.get("install-dir") or paths["install_dir"])
    ex = _existing_config(install_dir)
    if ex:
        paths["install_dir"] = install_dir
        paths["models_dir"] = os.path.dirname(os.path.dirname(ex.get("llama_server") or "")) or paths["models_dir"]
        paths["data_dir"] = ex.get("workdir") or paths["data_dir"]
    if a.get("tier") or a.get("engines"):
        msel = set(LEGACY_TIERS.get(str(a.get("tier")).lower(), LEGACY_TIERS["standard"]))
        msel |= {x.strip() for x in str(a.get("engines") or "").split(",") if x.strip()}
        feats = set()
    else:
        msel, feats = set(), set()
    if a.get("models"):
        msel = {x.strip() for x in str(a["models"]).split(",") if x.strip()}
    if a.get("features"):
        feats = {x.strip() for x in str(a["features"]).split(",") if x.strip()}
    return {
        "models": msel, "features": feats, "local_only": not (msel or feats),
        "install_dir": install_dir,
        "models_dir": core.normalize_dir("models_dir", a.get("models-dir") or paths["models_dir"]),
        "data_dir": core.normalize_dir("data_dir", a.get("data-dir") or paths["data_dir"]),
        "comfy_dir": a.get("comfy-dir") or "",
        "hf_token": a.get("hf-token") or os.environ.get("HF_TOKEN") or "",
        "tg_token": a.get("tg-token") or "",
    }


def _existing_config(install_dir):
    p = os.path.join(install_dir, "config.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def describe_plan(plan, out):
    out.print("Модели: %s" % (", ".join(core.model_names(plan["models"])) or "Студия без моделей"))
    out.print("Мозг: %s · быстрая: %s%s" % (
        models.MODEL_BY_ID[plan["brain"]]["name"] if plan["brain"] else "—",
        models.MODEL_BY_ID[plan["fast"]]["name"] if plan["fast"] else "—",
        (" · дополнительно в меню моделей: " + ", ".join(models.MODEL_BY_ID[x]["name"] for x in plan["custom"])) if plan["custom"] else ""))
    rt = plan["runtime"]
    if plan["brain"]:
        out.print("Запуск: llama.cpp %s · ngl=%s · cpu_moe=%s · контекст %d · быстрой %d" % (
            plan["llama_backend"], rt["ngl"], rt["cpu_moe"], rt["n_ctx"], rt["fast_ctx"]))
    out.print("Функции: %s" % ", ".join(["Студия", *sorted(plan["features"])]))
    out.print("Папки: установка %s · модели %s · данные %s" % (plan["install_dir"], plan["models_dir"], plan["data_dir"]))
    if plan["comfy_existing"]:
        out.print("ComfyUI: используется существующий %s" % plan["comfy_dir"])
    for n in plan["notes"]:
        out.print("  ! " + n)
    out.print("Файлы:")
    for iid in plan["order"]:
        it = plan["items"][iid]
        out.print("  %-52s %9s   -> %s" % (it["title"][:52], tasks.fmt_gb(it["size"]), it["final_path"]))
    fit = core.disk_fit(plan)
    out.print("Итого скачать: %s · на диске (модели): ~%s · (программа+Python): ~%.1f ГБ" % (
        tasks.fmt_gb(plan["download_gb"] * tasks.GB), tasks.fmt_gb(plan["disk_models_gb"] * tasks.GB), fit["program_gb"]))
    out.print("Место: %s модели (%.0f ГБ свободно) · %s программа (%.0f) · %s Python (%.0f) — %s" % (
        fit["drive_models"], fit["free_models"], fit["drive_program"], fit["free_program"], fit["drive_py"], fit["free_py"],
        "хватает" if fit["fits"] else "НЕ ХВАТАЕТ %.0f ГБ" % fit["missing_gb"]))
    bad = []
    for key in ("install_dir", "models_dir", "data_dir"):
        bad += ["%s: %s" % (key, m) for m in core.path_problems(key, plan[key], plan)]
    for b in bad:
        out.print("  ОШИБКА: " + b)
    return not bad and fit["fits"]


class CliUI:
    def __init__(self, out):
        self.out = out
        self.t = 0.0
        self.item_size = 0

    def step(self, title, idx, total):
        self.out.print("\n== [%d/%d] %s" % (idx, total, title))

    def item(self, title, size):
        self.item_size = size
        self.out.print("-> %s (%s)" % (title, tasks.fmt_gb(size)))

    def progress(self, done, total, speed, checking=False):
        now = time.time()
        if now - self.t >= 15 or (total and done >= total):
            self.t = now
            eta = (total - done) / speed if speed else 0
            self.out.print("   %s / %s%s · %s · осталось %s" % (
                tasks.fmt_gb(done), tasks.fmt_gb(total), " (проверяю)" if checking else "",
                tasks.fmt_speed(speed) if not checking else "", tasks.fmt_eta(eta) if not checking else ""))

    def log(self, level, text):
        if level != "cmd":
            self.out.print("   [%s] %s" % (level, text))


def cmd_selftest(out, a):
    reports.seal({"kind": "selftest"})  # локально проверяем упаковку криптографии
    hw = hwmod.detect()
    out.print(json.dumps(hw, ensure_ascii=False, indent=1))
    P = hwmod.potential(hw)
    out.print("вердикт: %s (%d) — %s" % (P["name"], P["level"], P["head"]))
    unsupported = core.unsupported_reason(hw)
    if unsupported:
        out.print("Установка недоступна: " + unsupported)
        out.print("SELFTEST OK")
        return 0
    ok = True
    home = os.path.join(os.path.expanduser("~"), "CloneCode")
    base = {"install_dir": home, "models_dir": os.path.join(home, "models"), "data_dir": home}

    def one(msel, feats=()):
        return core.build_plan(dict(base, models=set(msel), features=set(feats)), hw)

    for m in models.MODELS:
        plan = one([m["id"]])
        st, why = core.model_status(m["id"], hw)
        out.print("модель %-16s %-7s %-44s файлов %2d скачать %8s%s" % (
            m["id"], st, ("— " + why)[:44] if why else "ok", len(plan["order"]), tasks.fmt_gb(plan["download_gb"] * tasks.GB),
            "" if m["id"] in plan["models"] else "  (снят: заблокирована)"))
    plan = one([m["id"] for m in models.MODELS], ("voice", "telegram"))
    out.print("всё сразу: файлов %d, скачать %s, на диске %s — %s" % (
        len(plan["order"]), tasks.fmt_gb(plan["download_gb"] * tasks.GB), tasks.fmt_gb(plan["disk_models_gb"] * tasks.GB),
        "план построен"))
    missing = [i for i, d in catalog.data()["items"].items() if not d.get("url")]
    if missing:
        ok = False
        out.print("ОШИБКА: в catalog.json нет ссылок: %s" % missing)
    for m in models.MODELS:
        for iid in m["items"]:
            if iid not in catalog.SPECS:
                ok = False
                out.print("ОШИБКА: у модели %s нет файла %s в catalog.py" % (m["id"], iid))
    if a.get("net"):
        it = catalog.item("uv")
        info = tasks.probe(it["url"])
        out.print("сеть: HEAD %s -> %s, %s" % (it["url"], info["status"], tasks.fmt_gb(info["size"])))
        ok = ok and info["status"] == 200
    out.print("SELFTEST", "OK" if ok else "FAILED")
    return 0 if ok else 1


def cmd_plan(out, a):
    hw = hwmod.detect()
    opts = opts_from_args(a, hw)
    if "models" in a:
        opts["models"] = {x.strip() for x in str(a["models"]).split(",") if x.strip()}
    if "features" in a:
        opts["features"] = {x.strip() for x in str(a["features"]).split(",") if x.strip()}
    plan = core.build_plan(opts, hw)
    return 0 if describe_plan(plan, out) else 1


def cmd_unattended(out, a):
    hw = hwmod.detect()
    opts = opts_from_args(a, hw)
    plan = core.build_plan(opts, hw)
    if not describe_plan(plan, out):
        out.print("ОШИБКА: исправьте выбор моделей или пути (см. выше)")
        return 2
    o = Installer(plan, ui=CliUI(out), options={"shortcuts_desktop": str(a.get("shortcuts", "1")) != "0",
                                             "shortcuts_startmenu": str(a.get("shortcuts", "1")) != "0",
                                             "autostart": bool(a.get("autostart"))})
    try:
        res = o.run()
    except tasks.Cancelled:
        out.print("ОТМЕНЕНО")
        return 3
    except tasks.GatedError as e:
        out.print("ОШИБКА: %s (страница: %s)" % (e, e.page))
        return 4
    except Exception as e:
        out.print("ОШИБКА: %s: %s" % (type(e).__name__, e))
        out.print(traceback.format_exc())
        return 5
    out.print("ГОТОВО: скачано %s, файлов %d (пропущено %d) за %s" % (
        tasks.fmt_gb(res["downloaded_gb"] * tasks.GB), res["files_done"], res["skipped"], tasks.fmt_eta(res["seconds"])))
    for w in res["warnings"]:
        out.print("  ! " + w)
    return 0


# ====================================================================== мост поток -> GUI

class UiBridge:
    def __init__(self, q):
        self.q = q
        self._t = 0.0

    def step(self, title, idx, total):
        self.q.put(("step", title, idx, total))

    def item(self, title, size):
        self.q.put(("item", title, size))

    def progress(self, done, total, speed, checking=False):
        now = time.time()
        if now - self._t >= 0.2 or (total and done >= total):
            self._t = now
            self.q.put(("progress", done, total, speed, checking))

    def log(self, level, text):
        self.q.put(("log", level, text))


# ====================================================================== мастер

COL = {"bg": "#101117", "panel": "#15161e", "card": "#1c1e29", "card_sel": "#302951", "border": "#303341",
       "border_sel": "#b4a5ff", "text": "#f1f2fa", "muted": "#b0b4c9", "dim": "#9298b1", "accent": "#b4a5ff",
       "accent_dark": "#5946cd", "primary": "#6851de", "ok": "#69dcc1", "warn": "#ffcd7a", "danger": "#ff777e",
       "input": "#12131b"}
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
FONT_S = ("Segoe UI", 9)
FONT_H = ("Segoe UI", 20, "bold")
FONT_DISPLAY = ("Segoe UI", 25, "bold")
FONT_H2 = ("Segoe UI", 12, "bold")
FONT_MONO = ("Consolas", 9)
TONES = {"ok": COL["ok"], "warn": COL["warn"], "danger": COL["danger"]}
CENSOR_TONE = {"none": COL["ok"], "light": COL["ok"], "moderate": COL["warn"], "strict": COL["danger"], "unknown": COL["muted"]}
ROLE_RU = {"fast": "быстрая", "brain": "мозг"}
KIND_RU = {"llm": "языковая", "vlm": "зрение", "image": "картинки", "video": "видео"}

IDX_WELCOME, IDX_HW, IDX_PATHS, IDX_SEL, IDX_REVIEW, IDX_INST, IDX_FIN = range(7)
STEP_NAMES = ("Обзор", "Компьютер", "Папки", "Состав", "Проверка", "Установка", "Готово")
SECTIONS = {"sets": "Наборы", "base": "Агент", "vision": "Зрение", "image": "Изображения",
            "video": "Видео", "extra": "Функции"}


class SetupApp:
    def __init__(self, root, log_path=None, *, advanced=False):
        self.advanced = advanced
        self.root = root
        self.q = queue.Queue()
        self.hw = None
        self.hw_err = None
        self.plan = None
        self.installer = None
        self.installing = False
        self.retry = False
        self._footer_extra = []
        self.finish = None
        self.pages = []
        self.idx = 0
        self.paths_prefilled = False
        self.sel_prefilled = False
        self._sel_width = 0
        self.section = "sets"
        self.plan_error = ""
        self.probing = False
        self.launch_after = None
        self.log_path = log_path
        self._icons = {}
        self._build_style()
        self._build_vars()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._poll)
        self.root.after(1500, self._retry_reports)
        threading.Thread(target=self._detect, daemon=True, name="hw-detect").start()

    # ---------------------------------------------------------- стиль и переменные
    def _build_style(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    def _build_vars(self):
        import tkinter as tk
        v = self.root._vars = {}
        v["hf_token"] = tk.StringVar()
        v["tg_token"] = tk.StringVar()
        v["comfy_mode"] = tk.StringVar(value="download")
        v["comfy_existing"] = tk.StringVar()
        v["install_dir"] = tk.StringVar()
        v["models_dir"] = tk.StringVar()
        v["data_dir"] = tk.StringVar()
        v["desk"] = tk.BooleanVar(value=True)
        v["start"] = tk.BooleanVar(value=True)
        v["autostart"] = tk.BooleanVar(value=False)
        v["verify"] = tk.BooleanVar(value=False)
        v["launch"] = tk.BooleanVar(value=True)
        v["model"] = {m["id"]: tk.BooleanVar(value=False) for m in models.MODELS}
        v["extra"] = {x["id"]: tk.BooleanVar(value=False) for x in models.EXTRAS}
        self.V = v

    def _mk(self):
        import tkinter as tk
        from tkinter import ttk
        return tk, ttk

    # ---------------------------------------------------------- каркас окна
    def _build(self):
        tk, ttk = self._mk()
        r = self.root
        r.title("Установка Clone Code %s" % APP_VERSION)
        r.configure(bg=COL["bg"])
        r.minsize(860, 600)
        w, h = min(1080, r.winfo_screenwidth() - 32), min(800, r.winfo_screenheight() - 74)
        xs = r.winfo_screenwidth() - w
        ys = r.winfo_screenheight() - h
        r.geometry("%dx%d+%d+%d" % (w, h, max(0, xs // 2), max(0, ys // 2)))
        for name in ("icon.ico", "icon.png"):
            p = self._res(name)
            if os.path.isfile(p):
                try:
                    if name.endswith(".ico"):
                        r.iconbitmap(p)
                    else:
                        img = tk.PhotoImage(file=p)
                        self._icons["png32"] = img.subsample(16)
                        r.iconphoto(True, self._icons["png32"])
                except Exception:
                    pass

        style = ttk.Style(r)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TProgressbar", troughcolor=COL["card"], background=COL["accent"], borderwidth=0, thickness=10)

        top = tk.Frame(r, bg=COL["panel"], height=64)
        top.pack(fill="x", side="top")
        top.pack_propagate(False)
        logo = tk.Label(top, image=self._icons.get("png32") or "", text="" if self._icons.get("png32") else "C",
                        bg=COL["panel"], fg=COL["accent"], font=("Segoe UI", 22, "bold"))
        logo.pack(side="left", padx=(24, 12))
        brand = tk.Frame(top, bg=COL["panel"])
        brand.pack(side="left")
        tk.Label(brand, text="Clone Code", bg=COL["panel"], fg=COL["text"], font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(brand, text="Локальный агент и студия", bg=COL["panel"], fg=COL["muted"], font=FONT_S).pack(anchor="w")
        self.top_status = tk.Label(top, text="Установка %s" % APP_VERSION, bg=COL["panel"], fg=COL["muted"], font=FONT)
        self.top_status.pack(side="right", padx=24)

        steps = tk.Frame(r, bg=COL["panel"], height=34)
        steps.pack(fill="x", side="top")
        steps.pack_propagate(False)
        self.step_labels = []
        for n, name in enumerate(STEP_NAMES):
            number = n + 1 - int(not self.advanced and n > IDX_SEL)
            item = tk.Label(steps, text="%d  %s" % (number, name), bg=COL["panel"], fg=COL["dim"], font=FONT_S,
                            padx=12, pady=7)
            if self.advanced or n != IDX_SEL:
                item.pack(side="left", padx=(18 if n == 0 else 0, 0))
            self.step_labels.append(item)

        self.body = tk.Frame(r, bg=COL["bg"])
        self.body.pack(fill="both", expand=True)
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(0, weight=1)

        bottom = tk.Frame(r, bg=COL["panel"], height=64)
        bottom.pack(fill="x", side="bottom", before=self.body)
        bottom.pack_propagate(False)
        self.hint = tk.Label(bottom, text="", bg=COL["panel"], fg=COL["warn"], font=FONT, anchor="w", justify="left", wraplength=430)
        self.hint.pack(side="left", fill="x", expand=True, padx=(24, 12))
        self.btn_back = self._button(bottom, "Назад", command=self._back)
        self.btn_back.pack(side="left", padx=4)
        self.btn_next = self._button(bottom, "Далее", command=self.on_next, primary=True, width=14)
        self.btn_next.pack(side="left", padx=(4, 24))

        self.p_welcome = self._page(self._pg_welcome)
        self.p_hw = self._page(self._pg_hardware)
        self.p_paths = self._page(self._pg_paths)
        self.local_only = tk.BooleanVar(value=not self.advanced)
        self.p_sel = self._page(self._pg_selection if self.advanced else lambda f, ctl: None)
        self.p_review = self._page(self._pg_review)
        self.p_inst = self._page(self._pg_install)
        self.p_fin = self._page(self._pg_finish)
        self.show(0)

    def _res(self, rel):
        from install import resource
        return resource(rel)

    def _page(self, builder):
        tk, _ = self._mk()
        f = tk.Frame(self.body, bg=COL["bg"])
        f.grid(row=0, column=0, sticky="nsew")
        ctl = {"frame": f}
        builder(f, ctl)
        self.pages.append(ctl)
        return f

    def _button(self, parent, text, command, primary=False, width=None):
        tk, _ = self._mk()
        bg = COL["primary"] if primary else COL["card"]
        fg = "#ffffff" if primary else COL["text"]
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground=COL["accent_dark"] if primary else COL["border"],
                         activeforeground=fg, relief="flat", bd=0, padx=16, pady=8, cursor="hand2", font=FONT_B if primary else FONT,
                         width=width, highlightthickness=1, highlightbackground=COL["accent_dark"] if primary else COL["border"])

    def _card(self, parent, **kw):
        tk, _ = self._mk()
        return tk.Frame(parent, bg=COL["card"], highlightbackground=kw.pop("hl", COL["border"]), highlightthickness=1, **kw)

    def _label(self, parent, text="", fg=None, font=None, **kw):
        import tkinter as tk
        return tk.Label(parent, text=text, bg=kw.pop("bg", COL["bg"]), fg=fg or COL["text"], font=font or FONT, **kw)

    def _wrap(self, w):
        return max(200, w - 48)

    def _scroll(self, parent, on_resize=None):
        """Прокручиваемая область: возвращает (canvas, inner). Колесо мыши работает, когда курсор внутри."""
        tk, _ = self._mk()
        wrap = tk.Frame(parent, bg=COL["bg"])
        canvas = tk.Canvas(wrap, bg=COL["bg"], highlightthickness=0)
        vs = tk.Scrollbar(wrap, orient="vertical", command=canvas.yview, bg=COL["card"], troughcolor=COL["bg"],
                          activebackground=COL["border"], width=12)
        canvas.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=COL["bg"])
        inner.grid_columnconfigure(0, weight=1)
        wid = canvas.create_window((0, 0), window=inner, anchor="nw")

        def on_inner(e):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def on_canvas(e):
            canvas.itemconfigure(wid, width=e.width)
            if on_resize:
                on_resize(e)

        def on_wheel(e):
            try:
                if e.delta:
                    canvas.yview_scroll(int(-e.delta / 120) * 3, "units")
                else:
                    canvas.yview_scroll(int(e.num == 4 or -1) * 3, "units")
            except Exception:
                pass

        inner.bind("<Configure>", on_inner)
        canvas.bind("<Configure>", on_canvas)
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", on_wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        return wrap, canvas, inner

    # ---------------------------------------------------------- страницы
    def _pg_welcome(self, f, ctl):
        tk, _ = self._mk()
        c = self._card(f)
        c.pack(fill="both", expand=True, padx=48, pady=24)
        inner = tk.Frame(c, bg=COL["card"])
        inner.pack(fill="both", expand=True, padx=32, pady=24)
        head = tk.Frame(inner, bg=COL["card"])
        head.pack(fill="x")
        self._welcome_logo = tk.Label(head, text="", bg=COL["card"])
        self._welcome_logo.pack(side="left", padx=(0, 18))
        plogo = self._res("icon.png")
        if os.path.isfile(plogo):
            try:
                img = tk.PhotoImage(file=plogo).subsample(6)
                self._icons["welcome"] = img
                self._welcome_logo.configure(image=img)
            except Exception:
                pass
        ht = tk.Frame(head, bg=COL["card"])
        ht.pack(side="left", fill="x")
        if not self.advanced:
            tk.Label(ht, text="Студия Clone Code", bg=COL["card"], fg=COL["text"], font=FONT_DISPLAY).pack(anchor="w")
            tk.Label(ht, text="Первая установка без моделей", bg=COL["card"], fg=COL["accent"], font=FONT_B).pack(anchor="w")
            for title, caption in (
                ("1   Установите Студию", "Выберите папки и ярлыки. Для загрузки Python и библиотек нужен интернет."),
                ("2   Попробуйте инструменты", "Откройте фото в редакторе, соберите коллаж или разберите съёмку. В Студии есть пошаговые уроки."),
                ("3   Добавьте нужные модели", "Когда понадобится чат, генерация или ИИ-правка, откройте «Модели и функции» в Студии. Загрузки начнутся только по вашему выбору."),
            ):
                tk.Label(inner, text=title, bg=COL["card"], fg=COL["text"], font=FONT_B).pack(anchor="w", pady=(16, 2))
                tk.Label(inner, text=caption, bg=COL["card"], fg=COL["muted"], font=FONT,
                         wraplength=650, justify="left").pack(anchor="w")
            ctl["next"] = "Проверить ПК"
            return
        tk.Label(ht, text="С чего начнём?", bg=COL["card"], fg=COL["text"], font=FONT_DISPLAY).pack(anchor="w")
        tk.Label(ht, text="Выберите начальный набор для Clone Code", bg=COL["card"], fg=COL["accent"],
                 font=("Segoe UI", 11)).pack(anchor="w", pady=(5, 0))
        self.start_choice = tk.StringVar(value="auto")
        cards = tk.Frame(inner, bg=COL["card"])
        cards.pack(fill="x", pady=(22, 16))
        choices = (
            ("auto", "Подобрать для ПК", "Проверим память и видеокарту. Подберём модели агента и студии."),
            ("lite", "Чат и фото", "Одна лёгкая модель. Редактор, съёмка и коллажи без загрузки ComfyUI."),
            ("art", "Иллюстрации", "Лёгкий агент и Animagine для аниме, если позволяет видеокарта."),
        )
        self.start_cards = {}
        for n, (key, title, caption) in enumerate(choices):
            cards.columnconfigure(n, weight=1, uniform="start")
            card = tk.Frame(cards, highlightthickness=1)
            card.grid(row=0, column=n, sticky="nsew", padx=(0 if n == 0 else 6, 0 if n == 2 else 6))
            radio = tk.Radiobutton(card, text=title, variable=self.start_choice, value=key,
                                   command=self._choose_start, font=FONT_B, anchor="w", cursor="hand2",
                                   activeforeground=COL["text"], selectcolor=COL["bg"])
            radio.pack(fill="x", padx=10, pady=(14, 4))
            label = tk.Label(card, text=caption, fg=COL["muted"], font=FONT, anchor="nw", justify="left",
                             wraplength=185, cursor="hand2")
            label.pack(fill="both", expand=True, padx=14, pady=(2, 16))
            label.bind("<Button-1>", lambda e, btn=radio: btn.invoke())
            self.start_cards[key] = (card, radio, label)
        self._choose_start()
        tk.Label(inner, text="Состав и объём загрузки можно проверить и изменить до установки. "
                             "Дополнительные модели и функции доступны и после запуска приложения.",
                 bg=COL["card"], fg=COL["text"], font=FONT, wraplength=650, justify="left").pack(anchor="w", pady=(6, 8))
        tk.Label(inner, text="Для загрузки нужен интернет. После остановки скачивание можно продолжить. "
                             "За использование моделей без фильтров отвечает пользователь.",
                 bg=COL["card"], fg=COL["dim"], font=FONT_S, wraplength=650, justify="left").pack(anchor="w")
        ctl["next"] = "Проверить ПК"

    def _choose_start(self):
        self.sel_prefilled = False
        self.section = "sets"
        for key, (card, radio, label) in self.start_cards.items():
            active = self.start_choice.get() == key
            bg = COL["card_sel"] if active else COL["bg"]
            card.configure(bg=bg, highlightbackground=COL["accent"] if active else COL["border"])
            radio.configure(bg=bg, activebackground=bg, fg=COL["accent"] if active else COL["text"])
            label.configure(bg=bg)

    def _pg_hardware(self, f, ctl):
        tk, _ = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=48, pady=(28, 8))
        self._label(pad, "Ваш компьютер", font=FONT_H).pack(anchor="w")
        self._label(pad, "Проверим память, видеокарту и диски. Оценка для ИИ пригодится при выборе моделей позже.",
                    COL["muted"]).pack(anchor="w", pady=(4, 12))
        wrap, self.hw_canvas, self.hw_inner = self._scroll(pad)
        wrap.pack(fill="both", expand=True)
        self.hw_state = self._label(self.hw_inner, "Проверяю железо…", COL["muted"])
        self.hw_state.pack(anchor="w")
        self.hw_table = self._card(self.hw_inner)
        self.verdict_box = tk.Frame(self.hw_inner, bg=COL["bg"])
        ctl["on_show"] = self._render_hw
        ctl["can_next"] = self._hw_ok
        ctl["next"] = "Выбрать папки"
        ctl["footer_extra"] = ("Проверить заново", self._redetect)

    def _render_hw(self):
        tk, _ = self._mk()
        if self.hw is None:
            self.hw_state.configure(text="Проверяю железо…" if not self.hw_err else "Не получилось проверить: %s" % self.hw_err, fg=COL["warn"])
            return
        self.hw_state.configure(text="")
        for w in self.hw_table.winfo_children() + self.verdict_box.winfo_children():
            w.destroy()
        self.hw_table.pack(fill="x")
        self.verdict_box.pack(fill="x", pady=(14, 0))
        hw = self.hw
        rows = hwmod.summary(hw)
        if hw.get("disks"):
            rows.append(("Диски", "  ·  ".join("%s %s ГБ свободно%s" % (d["drive"], ("%.0f" % d["free_gb"]), (" (" + d["media"] + ")") if d.get("media") else "")
                                           for d in hw["disks"])))
        for n, (k, v) in enumerate(rows):
            self._label(self.hw_table, k, COL["muted"], anchor="w", bg=COL["card"]).grid(row=n, column=0, sticky="nw", padx=(18, 14), pady=5)
            self._label(self.hw_table, v, COL["text"], anchor="w", bg=COL["card"], wraplength=max(400, self.root.winfo_width()-320), justify="left").grid(row=n, column=1, sticky="w", padx=(0, 18), pady=5)
        self.hw_table.grid_columnconfigure(1, weight=1)
        # ---- честный вердикт: что потянет эта машина
        P = hwmod.potential(hw)
        wl = 800
        head = tk.Frame(self.verdict_box, bg=COL["card"], highlightbackground=TONES[P["tone"]], highlightthickness=1)
        head.pack(fill="x", pady=(2, 0))
        tk.Label(head, text="Честная оценка: %s" % P["name"], bg=COL["card"], fg=TONES[P["tone"]], font=FONT_H2, anchor="w").pack(
            fill="x", padx=16, pady=(12, 2))
        tk.Label(head, text=P["head"], bg=COL["card"], fg=COL["text"], font=FONT_B, anchor="w", wraplength=wl, justify="left").pack(
            fill="x", padx=16, pady=(0, 8))
        for x in P["points"]:
            tk.Label(head, text="•  " + x, bg=COL["card"], fg=COL["muted"], font=FONT, anchor="w", wraplength=wl, justify="left").pack(
                fill="x", padx=(16, 16), pady=2)
        spec = "%s · %s ГБ ОЗУ · %s · свободно на дисках до %s ГБ" % (
            hw["cpu"]["name"].split("@")[0].strip(), hwmod._fmt(hw.get("ram_gb_round") or hw.get("ram_gb")),
            (", ".join("%s (%s ГБ)" % (g["name"], hwmod._fmt(g["vram_gb"])) for g in hw.get("gpus") or []) or "без видеокарты"),
            "%.0f" % (P.get("disk_free") or 0))
        tk.Label(head, text=spec, bg=COL["card"], fg=COL["dim"], font=FONT_S, anchor="w", wraplength=wl, justify="left").pack(
            fill="x", padx=16, pady=(8, 12))
        self.hw_inner.update_idletasks()
        self.hw_canvas.configure(scrollregion=self.hw_canvas.bbox("all"))

    def _hw_ok(self):
        if self.hw is None:
            return False, "железо ещё проверяется — подождите несколько секунд"
        reason = core.unsupported_reason(self.hw)
        return (False, reason) if reason else (True, "")

    def _redetect(self):
        if self.hw is None and not self.hw_err:
            return
        self.hw_err = None
        self.hw = None
        self.sel_prefilled = False
        self._render_hw()
        self.root.after(1500, self._retry_reports)
        threading.Thread(target=self._detect, daemon=True, name="hw-detect").start()

    def _detect(self):
        try:
            self.hw = hwmod.detect()
            self.hw_err = None
        except Exception as e:
            self.hw_err = str(e)
            self.hw = None
        self.q.put(("hw", None))

    # ---------------------------------------------------------- страницы выбора моделей
    def _pg_selection(self, f, ctl):
        tk, _ = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=48, pady=(28, 8))
        title = tk.Frame(pad, bg=COL["bg"])
        title.pack(fill="x")
        self._label(title, "Состав установки", font=FONT_H).pack(side="left")
        self._button(title, "Подобрать для ПК", self._defaults).pack(side="right")
        self.local_toggle = tk.Checkbutton(title, text="Только Студия без моделей", variable=self.local_only,
            command=self._render_selection, bg=COL["bg"], activebackground=COL["bg"], selectcolor=COL["bg"],
            fg=COL["accent"], activeforeground=COL["text"], font=FONT_B)
        self.local_toggle.pack(side="right", padx=12)
        self._label(pad, "Редактор фото, съёмка, коллажи и 14 уроков уже включены. Модели можно добавить позже в приложении.",
                    COL["muted"], wraplength=780, justify="left").pack(anchor="w", pady=(2, 10))
        bar = tk.Frame(pad, bg=COL["bg"])
        bar.pack(fill="x", pady=(0, 10))
        self.sections = {}
        for key, title in SECTIONS.items():
            btn = self._button(bar, title, lambda k=key: self._section(k))
            btn.configure(padx=9, pady=6)
            btn.pack(side="left", padx=(0, 5))
            self.sections[key] = btn
        self.only_fit = tk.BooleanVar()
        self.compatible = tk.Checkbutton(bar, text="Совместимые", variable=self.only_fit, command=self._render_selection,
                       bg=COL["bg"], activebackground=COL["bg"], selectcolor=COL["bg"],
                       fg=COL["muted"], activeforeground=COL["text"], font=FONT_S)
        self.compatible.pack(side="right")
        wrap, self.sel_canvas, self.sel_inner = self._scroll(pad, self._on_sel_resize)
        wrap.pack(fill="both", expand=True)
        self._sel_width = 0
        # счётчик места
        self.fit_box = self._card(pad, hl=COL["ok"])
        self.fit_box.pack(fill="x", side="bottom", before=wrap, pady=(8, 0))
        self.fit_title = None
        self.fit_missing = None
        ctl["on_show"] = self._render_selection
        ctl["can_next"] = self._sel_ok
        ctl["next"] = "Сверить состав"

    def _section(self, key):
        self.section = key
        self.sel_canvas.yview_moveto(0)
        self.hint.configure(text="")
        self._render_selection()

    def _defaults(self):
        self.local_only.set(False)
        self.start_choice.set("auto")
        self._choose_start()
        self._section("sets")
        self.hint.configure(text="Восстановлен начальный выбор для этого ПК.", fg=COL["ok"])

    def _on_sel_resize(self, e):
        w = e.width
        if abs(w - self._sel_width) > 120 and self._sel_width:
            self._sel_width = w
            self.root.after(250, self._render_selection)
        else:
            self._sel_width = w

    def _sel_data(self):
        """Слепок выбора: id отмеченных моделей/функций."""
        V = self.V
        return ({k for k, v in V["model"].items() if v.get()}, {k for k, v in V["extra"].items() if v.get()})

    def _rebuild(self):
        V = self.V
        if self.hw is None:
            self.plan = None
            return None
        selected, extras = self._sel_data()
        self.plan_error = ""
        graphics = any(models.MODEL_BY_ID[mid]["kind"] in ("image", "video") for mid in selected)
        use_existing = not self.local_only.get() and graphics and V["comfy_mode"].get() == "existing" and self.idx != IDX_PATHS
        try:
            if use_existing and not V["comfy_existing"].get().strip():
                raise ValueError("Выберите папку ComfyUI portable на вкладке «Изображения».")
            self.plan = core.build_plan({
                "models": selected, "features": extras, "local_only": self.local_only.get(),
                "install_dir": V["install_dir"].get() or "C:\\CloneCode", "models_dir": V["models_dir"].get() or "C:\\CloneCode\\models",
                "data_dir": V["data_dir"].get() or "C:\\CloneCode",
                "comfy_dir": V["comfy_existing"].get() if use_existing else "",
                "hf_token": V["hf_token"].get() if "ideogram" in selected else "",
                "tg_token": V["tg_token"].get() if "telegram" in extras else ""}, self.hw)
        except ValueError as exc:
            self.plan_error = str(exc)
            self.plan = None
        return self.plan

    def _render_selection(self):
        tk, _ = self._mk()
        if not hasattr(self, "sel_inner"):
            return
        keep = self.sel_canvas.yview()
        for w in self.sel_inner.winfo_children():
            w.destroy()
        hw = self.hw
        V = self.V
        if hw and not self.sel_prefilled:                     # разумные галочки по железу — один раз
            self.sel_prefilled = True
            dm, de = core.default_selection(hw)
            choice = self.start_choice.get()
            if choice != "auto":
                dm = {mid for mid in dm if models.MODEL_BY_ID[mid].get("role") == "fast"}
                de = set()
                if choice == "art":
                    if core.has_discrete(hw) and core.model_status("animagine", hw)[0] != "blocked":
                        dm.add("animagine")
                    else:
                        self.hint.configure(text="Для Animagine не хватает ресурсов. Выбран лёгкий агент и локальный редактор.")
            for k in V["model"]:
                V["model"][k].set(k in dm)
            for k in V["extra"]:
                V["extra"][k].set(k in de)
        if hw:
            for mid, var in V["model"].items():
                if var.get() and core.model_status(mid, hw)[0] == "blocked":
                    var.set(False)
        plan = self._rebuild()
        self.compatible.configure(state="disabled" if self.section == "extra" else "normal")
        for key, button in self.sections.items():
            active = key == self.section
            button.configure(bg=COL["card_sel"] if active else COL["card"],
                             fg=COL["accent"] if active else COL["text"],
                             highlightbackground=COL["border_sel"] if active else COL["border"])
        if hw is None:
            self._label(self.sel_inner, "Проверяю железо — список моделей появится через несколько секунд…", COL["muted"]).pack(anchor="w", pady=12)
            self._render_fit()
            return
        if self.local_only.get():
            self._label(self.sel_inner, "Фото, съёмка, коллажи и обучение", COL["accent"], FONT_H2).pack(anchor="w", pady=12)
            self._label(self.sel_inner, "Загрузим Python и зависимости. Без Hugging Face, llama.cpp и ComfyUI. "
                        "Модели можно добавить позже. Снимите галочку, чтобы вернуться к выбору.",
                        COL["text"], wraplength=620, justify="left").pack(anchor="w")
            self._render_fit()
            return
        cw = self.sel_canvas.winfo_width()
        wl = max(300, (cw if cw > 50 else 850) - 150)
        selected = {k for k, v in V["model"].items() if v.get()}
        extras = {k for k, v in V["extra"].items() if v.get()}
        nrow = [0]

        def head(text, col, font, pady, wrap=None, padx=(0, 0)):
            self._label(self.sel_inner, text, col, font, anchor="w", wraplength=wrap or (wl + 60), justify="left").grid(
                row=nrow[0], column=0, sticky="w", padx=padx, pady=pady)
            nrow[0] += 1

        def sub_row(build, padx=34, pady=(4, 4)):
            fr = tk.Frame(self.sel_inner, bg=COL["bg"])
            fr.grid(row=nrow[0], column=0, sticky="ew", padx=(padx, 8), pady=pady)
            nrow[0] += 1
            return fr

        def comfy_row():
            fr = sub_row(build=None, padx=34, pady=(4, 8))
            fr.grid_columnconfigure(3, weight=1)
            tk.Label(fr, text="Движок ComfyUI:", bg=COL["bg"], fg=COL["muted"], font=FONT).grid(row=0, column=0, padx=(0, 6), sticky="w")
            for col, (text, val) in enumerate((("скачать portable", "download"), ("уже установлен:", "existing")), start=1):
                tk.Radiobutton(fr, text=text, variable=V["comfy_mode"], value=val, command=self._sel_changed,
                               bg=COL["bg"], activebackground=COL["bg"], selectcolor=COL["bg"], fg=COL["text"], activeforeground=COL["text"],
                               highlightthickness=0, font=FONT).grid(row=0, column=col, sticky="w", padx=(0 if col == 1 else 8, 6))
            entry = tk.Entry(fr, textvariable=V["comfy_existing"], bg=COL["input"], fg=COL["text"], insertbackground=COL["text"], relief="flat",
                     highlightthickness=1, highlightbackground=COL["border"], highlightcolor=COL["accent"], font=FONT)
            entry.grid(row=0, column=3, sticky="ew")
            entry.bind("<KeyRelease>", self._comfy_typed)
            tk.Button(fr, text="Обзор…", command=lambda: self._browse_dir("comfy_existing"), bg=COL["card"], fg=COL["text"],
                      activebackground=COL["border"], activeforeground=COL["text"], relief="flat", bd=0, cursor="hand2", font=FONT).grid(row=0, column=4, padx=(6, 0))

        def token_row(title, var, url, note=""):
            fr = sub_row(build=None, padx=34, pady=(4, 8))
            fr.grid_columnconfigure(1, weight=1)
            tk.Label(fr, text=title, bg=COL["bg"], fg=COL["muted"], font=FONT).grid(row=0, column=0, sticky="w", pady=(2, 0))
            tk.Entry(fr, textvariable=var, bg=COL["input"], fg=COL["text"], insertbackground=COL["text"], relief="flat",
                     highlightthickness=1, highlightbackground=COL["border"], highlightcolor=COL["accent"], width=32, font=FONT, show="•").grid(
                row=0, column=1, sticky="w", padx=(8, 8), pady=(2, 0))
            tk.Button(fr, text="Получить токен", command=lambda: webbrowser.open(url), bg=COL["bg"], fg=COL["accent"],
                      activebackground=COL["bg"], activeforeground=COL["accent_dark"], relief="flat", bd=0, cursor="hand2", font=FONT).grid(
                row=0, column=2, sticky="w", pady=(2, 0))
            if note:
                tk.Label(fr, text=note, bg=COL["bg"], fg=COL["dim"], font=FONT_S, anchor="w", wraplength=wl, justify="left").grid(
                    row=1, column=0, columnspan=3, sticky="w", pady=(0, 2))

        if self.section == "sets":
            head("Набор заменит текущий выбор. На соседних вкладках можно изменить его состав.", COL["muted"], FONT, (0, 6))
            recommended = core.recommended_setup(hw)
            for setup in sorted(core.SETUPS, key=lambda x: x["id"] != recommended):
                sid = setup["id"]
                status = core.setup_status(sid, hw)
                if self.only_fit.get() and not status["available"]:
                    continue
                chosen = selected == setup["models"] and extras == setup["features"]
                box = sub_row(build=None, padx=0, pady=2)
                box.configure(bg=COL["card_sel"] if chosen else COL["card"])
                box.grid_columnconfigure(0, weight=1)
                title = setup["name"] + ("  ·  рекомендуется" if sid == recommended else "")
                tk.Label(box, text=title, bg=box["bg"], fg=COL["accent"] if sid == recommended else COL["text"],
                         font=FONT_B, anchor="w").grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
                tk.Button(box, text="Выбрано" if chosen else ("Выбрать" if status["available"] else "Не подходит"), command=lambda x=sid: self._apply_setup(x),
                          state="normal" if status["available"] and not chosen else "disabled", bg=COL["primary"] if status["available"] else COL["card"],
                          fg="#ffffff" if status["available"] else COL["dim"], disabledforeground=COL["text"] if chosen else COL["dim"], relief="flat", bd=0, padx=12, pady=5, font=FONT).grid(
                    row=0, column=1, rowspan=3, sticky="e", padx=12, pady=8)
                tk.Label(box, text="%s · модели ≈ %.0f ГБ" % (setup["req"], status["models_gb"]), bg=box["bg"], fg=COL["muted"],
                         font=FONT_S, anchor="w").grid(row=1, column=0, sticky="w", padx=12)
                reason = setup["desc"] if status["available"] else (status["blocked"][0][1] if status["blocked"] else core.unsupported_reason(hw))
                tk.Label(box, text=reason, bg=box["bg"], fg=COL["muted"] if status["available"] else COL["dim"], font=FONT,
                         anchor="w", wraplength=wl - 80, justify="left").grid(row=2, column=0, sticky="w", padx=12, pady=(0, 8))

        for b in models.BRANCHES:
            if b["id"] != self.section:
                continue
            head(b["title"], COL["accent"], FONT_H2, (18, 2))
            head(b["hint"], COL["muted"], FONT, (0, 6))
            if b["id"] == "image" and any(models.MODEL_BY_ID[x]["kind"] in ("image", "video") for x in selected):
                comfy_row()
                if "ideogram" in selected:
                    token_row("Токен для Ideogram 4.6", V["hf_token"], "https://huggingface.co/settings/tokens",
                              "Для загрузки примите лицензию модели на Hugging Face и укажите токен с правом чтения.")
            if b["id"] == "extra":
                for x in models.EXTRAS:
                    fr = tk.Frame(self.sel_inner, bg=COL["bg"])
                    fr.grid(row=nrow[0], column=0, sticky="ew", padx=(0, 8), pady=1)
                    nrow[0] += 1
                    fr.grid_columnconfigure(0, weight=1)
                    tk.Checkbutton(fr, variable=V["extra"][x["id"]], text="%s  %s" % (x["icon"], x["name"]), command=self._sel_changed,
                                   bg=COL["bg"], activebackground=COL["bg"], selectcolor=COL["bg"], fg=COL["text"], activeforeground=COL["text"],
                                   highlightthickness=0, anchor="w", font=FONT).grid(row=0, column=0, sticky="w", pady=(2, 0))
                    tk.Label(fr, text=x["desc"], bg=COL["bg"], fg=COL["muted"], font=FONT, anchor="w", wraplength=wl, justify="left").grid(
                        row=1, column=0, sticky="w", padx=(34, 0), pady=(0, 6))
                    if x["id"] == "telegram" and x["id"] in extras:
                        tk.Checkbutton(sub_row(None), text="Запускать бота при входе в Windows", variable=V["autostart"],
                                       bg=COL["bg"], selectcolor=COL["bg"], fg=COL["text"], font=FONT).pack(anchor="w")
                        token_row("Токен бота (у @BotFather):", V["tg_token"], "https://core.telegram.org/bots#how-do-i-create-a-bot",
                                  "владелец — первый написавший боту; токен можно вставить позже в config.json")
                continue
            for m in models.models_of(b["id"]):
                mid = m["id"]
                st, why = core.model_status(mid, hw)
                enabled = st != "blocked"
                if not enabled and self.only_fit.get():
                    continue
                mm = models.model(mid)
                facts = mm["facts"] or {}
                if not enabled and V["model"][mid].get():
                    V["model"][mid].set(False)
                sel = mid in selected and enabled
                bg = COL["card_sel"] if sel else COL["bg"]
                fr = tk.Frame(self.sel_inner, bg=bg, highlightbackground=COL["border_sel"] if sel else COL["bg"], highlightthickness=1)
                fr.grid(row=nrow[0], column=0, sticky="ew", padx=(0, 8), pady=1)
                nrow[0] += 1
                fr.grid_columnconfigure(1, weight=1)
                fg = COL["text"] if enabled else COL["dim"]
                tk.Checkbutton(fr, variable=V["model"][mid], command=self._sel_changed, bg=bg, activebackground=bg, selectcolor=bg,
                               fg=fg, activeforeground=COL["text"], disabledforeground=COL["dim"], highlightthickness=0, state="normal" if enabled else "disabled",
                               ).grid(row=0, column=0, sticky="nw", padx=(6, 4), pady=(9, 0))
                name = "%s%s" % (m["name"], ("  ·  %s" % ROLE_RU[m["role"]]) if m.get("role") else "")
                tk.Label(fr, text=name, bg=bg, fg=fg, font=FONT_B, anchor="w").grid(row=0, column=1, sticky="w", padx=(0, 8), pady=(9, 0))
                tk.Label(fr, text=tasks.fmt_gb(mm["size"]), bg=bg, fg=COL["accent"] if enabled else COL["dim"], font=FONT_B, anchor="e").grid(
                    row=0, column=2, sticky="ne", padx=(8, 12), pady=(9, 0))
                tk.Label(fr, text=m["what"], bg=bg, fg=COL["muted"] if enabled else COL["dim"], font=FONT, anchor="w", wraplength=wl, justify="left").grid(
                    row=1, column=1, columnspan=2, sticky="w", padx=(0, 12))
                meta = [core.model_req(mid, hw), COL["dim"]]
                if facts.get("censor"):
                    meta += [facts["censor"], CENSOR_TONE.get(facts.get("censor_level", ""), COL["muted"])]
                meta += ["✓ проверено автором" if m.get("tested") else "в Clone Code не проверялась", COL["ok"] if m.get("tested") else COL["dim"]]
                if m.get("gated"):
                    meta += ["нужен токен Hugging Face", COL["warn"]]
                mr = tk.Frame(fr, bg=bg)
                mr.grid(row=2, column=1, columnspan=2, sticky="w", padx=(0, 12), pady=(2, 0))
                for i in range(0, len(meta), 2):
                    tk.Label(mr, text=meta[i], bg=bg, fg=meta[i + 1], font=FONT_S).pack(side="left", padx=(0, 14) if i + 2 < len(meta) else 0)
                bench = "   ·   ".join(facts.get("bench") or [])
                likes, dls = mm["pop"]
                if bench:
                    score = "Оценки: " + bench
                elif likes or dls:
                    score = "В тестах не участвовала · Hugging Face: ♥ %d · %s скачиваний за месяц" % (likes, tasks.fmt_count(dls))
                else:
                    score = "Оценок в публичных тестах нет"
                tk.Label(fr, text=score, bg=bg, fg=(COL["text"] if enabled else COL["dim"]) if bench else COL["dim"], font=FONT_S, anchor="w",
                         wraplength=wl, justify="left").grid(row=3, column=1, columnspan=2, sticky="w", padx=(0, 12), pady=(3, 0))
                probe = facts.get("probe") or ""
                if probe and not m.get("tested"):
                    tk.Label(fr, text="✓ " + probe, bg=bg, fg=COL["ok"] if enabled else COL["dim"], font=FONT_S, anchor="w",
                             wraplength=wl, justify="left").grid(row=6, column=1, columnspan=2, sticky="w", padx=(0, 12), pady=(1, 0))
                tail = ("✕  недоступно: " + why) if st == "blocked" else (("⚠  " + why) if st == "warn" and why else "")
                if tail:
                    tk.Label(fr, text=tail, bg=bg, fg=COL["dim"] if st == "blocked" else COL["warn"], font=FONT_S, anchor="w",
                             wraplength=wl, justify="left").grid(row=4, column=1, columnspan=2, sticky="w", padx=(0, 12), pady=(3, 0))
                tk.Frame(fr, bg=bg, height=8).grid(row=7, column=0, columnspan=3, sticky="ew")
            if self.only_fit.get() and not any(core.model_status(m["id"], hw)[0] != "blocked" for m in models.models_of(b["id"])):
                head("Подходящих моделей нет. Снимите отметку «Совместимые», чтобы увидеть требования.", COL["warn"], FONT, (6, 8))
        self.sel_inner.update_idletasks()
        self.sel_canvas.configure(scrollregion=self.sel_canvas.bbox("all"))
        self.sel_canvas.yview_moveto(keep[0] if keep and keep[0] else 0.0)
        self._render_fit()

    def _render_fit(self):
        tk, _ = self._mk()
        for w in self.fit_box.winfo_children():
            w.destroy()
        plan = self.plan
        if not plan:
            self.fit_box.configure(highlightbackground=COL["border"])
            self._label(self.fit_box, self.plan_error or "Ожидаем данные ПК…", COL["warn"], bg=COL["card"], wraplength=720).pack(anchor="w", padx=18, pady=12)
            return
        fit = core.disk_fit(plan)
        tone = COL["ok"] if fit["fits"] else COL["danger"]
        self.fit_box.configure(highlightbackground=tone)

        def mark(ok):
            return "✓" if ok else "✗"
        top = tk.Frame(self.fit_box, bg=COL["card"])
        top.pack(fill="x", padx=18, pady=(10, 0))
        self.fit_title = tk.Label(top, text="На диске после установки: %s" % tasks.fmt_gb(fit["total_gb"] * tasks.GB), bg=COL["card"], fg=tone, font=FONT_H2)
        self.fit_title.pack(side="left")
        tk.Label(top, text="   скачать %s%s" % (tasks.fmt_gb(plan["download_gb"] * tasks.GB), (" · отмечено моделей: %d" % len(plan["models"])) if plan["models"] else ""),
                 bg=COL["card"], fg=COL["muted"], font=FONT).pack(side="left")
        same = fit["drive_models"].upper() == fit["drive_program"].upper()
        if same:
            detail = "%s  %s  ·  свободно %s  ·  программа и Python %s  ·  модели с запасом %s" % (
                mark(fit["fits"]), fit["drive_models"], tasks.fmt_gb(fit["free_models"] * tasks.GB),
                tasks.fmt_gb(fit["program_gb"] * tasks.GB), tasks.fmt_gb(fit["need_models_gb"] * tasks.GB))
        else:
            detail = "     ".join("%s %s  %s %s  ·  свободно %s" % (
                mark(fit["ok_" + key]), fit["drive_" + key], label, tasks.fmt_gb(fit[need] * tasks.GB),
                tasks.fmt_gb(fit["free_" + key] * tasks.GB)) for key, label, need in (
                    ("models", "модели", "need_models_gb"), ("program", "программа и Python", "program_gb")))
        cw = self.root.winfo_width() - 96
        self._label(self.fit_box, detail, COL["muted"], FONT_S, bg=COL["card"], anchor="w",
                    wraplength=max(400, cw - 36), justify="left").pack(fill="x", padx=18, pady=(3, 0))
        self.fit_missing = None
        if not fit["fits"]:
            self.fit_missing = tk.Label(self.fit_box, text="Не хватает %.0f ГБ — снимите часть галочек или выберите папку на другом диске (назад, «Папки»)." % fit["missing_gb"],
                     bg=COL["card"], fg=COL["danger"], font=FONT_B, anchor="w", wraplength=max(400, cw - 36), justify="left")
            self.fit_missing.pack(fill="x", padx=18, pady=(4, 0))
        tk.Frame(self.fit_box, bg=COL["card"], height=10).pack()

    def _apply_setup(self, setup_id):
        setup = core.SETUP_BY_ID[setup_id]
        if not core.setup_status(setup_id, self.hw)["available"]:
            return
        for mid, var in self.V["model"].items():
            var.set(mid in setup["models"])
        for fid, var in self.V["extra"].items():
            var.set(fid in setup["features"])
        self.sel_prefilled = True
        self._sel_changed()
        self.hint.configure(text="Применён набор «%s». Проверьте галочки и место на диске." % setup["name"], fg=COL["ok"])

    def _comfy_typed(self, event):
        if self.V["comfy_existing"].get().strip():
            self.V["comfy_mode"].set("existing")
        self._rebuild()
        self._render_fit()

    def _sel_changed(self):
        self.hint.configure(text="")
        self._render_selection()

    def _sel_ok(self):
        if self.hw is None:
            return False, "железо ещё проверяется — подождите несколько секунд"
        reason = core.unsupported_reason(self.hw)
        if reason:
            return False, reason
        plan = self._rebuild()
        if self.advanced:
            self._render_fit()
        if not plan:
            return False, self.plan_error or "Не удалось составить план."
        problems = core.path_problems("data_dir", plan["data_dir"], plan)
        if problems:
            return False, problems[0]
        fit = core.disk_fit(plan)
        if not fit["fits"]:
            return False, "не хватает места на диске (%.0f ГБ) — смените папку" % fit["missing_gb"]
        return True, ""

    def _pg_review(self, f, ctl):
        tk, _ = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=40, pady=(18, 8))
        self._label(pad, "Проверьте состав установки", font=FONT_H).pack(anchor="w")
        self.review_summary = self._label(pad, "", COL["ok"], FONT_B)
        self.review_summary.pack(anchor="w", pady=(6, 12))
        wrap, self.review_canvas, self.review = self._scroll(pad)
        wrap.pack(fill="both", expand=True)
        self.allow_reports = tk.BooleanVar(value=reports.enabled())
        tk.Checkbutton(pad, variable=self.allow_reports, text="Автоотчёты установщика и приложения разработчику через ntfy.sh (шифрование)\nВерсия, этап, код ошибки, CPU, GPU, память, диск и состояние сети. Без снимков и адресов.",
            bg=COL["bg"], activebackground=COL["bg"], selectcolor=COL["bg"], fg=COL["muted"],
            activeforeground=COL["text"], font=FONT_S, justify="left").pack(anchor="w")
        self.network_status = self._label(pad, "", COL["muted"], wraplength=760, justify="left")
        self.network_status.pack(anchor="w", pady=6)
        ctl.update(on_show=self._render_review, can_next=self._sel_ok, next="Установить",
                   footer_extra=("Проверить сеть", self._probe_links))

    def _edit_selection(self, key):
        self.section = key
        self.sel_canvas.yview_moveto(0)
        self.show(IDX_SEL)

    def _render_review(self):
        plan = self.plan
        for child in self.review.winfo_children():
            child.destroy()
        self.network_status.configure(text="Проверка сети необязательна. Загрузка начнётся после нажатия «Установить».")
        self.review_summary.configure(text="Скачать %s    ·    На диске %s    ·    Моделей %d" % (
            tasks.fmt_gb(plan["download_gb"] * tasks.GB),
            tasks.fmt_gb(core.disk_fit(plan)["total_gb"] * tasks.GB), len(plan["models"])))

        if not self.advanced:
            self.review_summary.configure(text="Студия без загрузки моделей    ·    На диске около %s" %
                                          tasks.fmt_gb(core.disk_fit(plan)["total_gb"] * tasks.GB))

        def row(title, text, action=None, warn=False):
            card = self._card(self.review)
            card.pack(fill="x", pady=(0, 7), padx=(0, 8))
            card.grid_columnconfigure(0, weight=1)
            self._label(card, title, COL["warn"] if warn else COL["accent"], FONT_B,
                        bg=COL["card"]).grid(row=0, column=0, sticky="w", padx=14, pady=(8, 0))
            self._label(card, text, bg=COL["card"], wraplength=max(420, self.root.winfo_width()-300),
                        justify="left").grid(row=1, column=0, sticky="w", padx=14, pady=(2, 10))
            if not action:
                return
            button = self._button(card, "Изменить", action)
            button.configure(bg=COL["card_sel"])
            button.grid(row=0, column=1, rowspan=2, padx=14)

        if plan["gated"] and not plan["hf_token"]:
            row("Для загрузки Ideogram нужен доступ",
                "Примите лицензию на Hugging Face и добавьте токен. Если файлы уже на месте, установщик их проверит.",
                lambda: self._edit_selection("image"), True)
        if plan["notes"]:
            added = plan["models"] - self._sel_data()[0]
            key = "image" if any(models.MODEL_BY_ID[mid]["kind"] == "image" for mid in added) else "base"
            row("Автоматически добавлено", " ".join(plan["notes"]), lambda k=key: self._edit_selection(k), True)
        if not self.advanced:
            row("Студия", "Редактор фото, съёмка, коллажи и обучение. Python и библиотеки загружаются через интернет.")
            row("Модели и функции", "После запуска откройте каталог в Студии. Уже подключённые модели сохранятся.")
        for key in (("base", "vision", "image", "video") if self.advanced else ()):
            names = core.model_names([mid for mid in plan["models"] if models.MODEL_BY_ID[mid]["branch"] == key])
            if not names and key != "image":
                continue
            text = ", ".join(names)
            if key == "image":
                text = "Редактор фото, съёмка, коллажи и обучение" + (
                    "\nИИ-модели · " + text + "\nComfyUI · " + (plan["comfy_dir"] if plan["comfy_existing"] else "скачать")
                    if text else ". Без загрузки ComfyUI и моделей изображений.")
            row("Студия" if key == "image" else SECTIONS[key], text, lambda k=key: self._edit_selection(k))
        extras = [x["name"] for x in models.EXTRAS if x["id"] in plan["features"]]
        if "telegram" in plan["features"] and self.V["autostart"].get():
            extras.append("Автозапуск бота")
        if self.advanced:
            row("Дополнительные функции", " · ".join(extras) or "Можно добавить позже", lambda: self._edit_selection("extra"))
        paths = ["%s  ·  %s" % (title, plan[key]) for key, title, _ in self.path_specs]
        shortcuts = [t for k, t in (("desk", "рабочий стол"), ("start", "Пуск")) if self.V[k].get()]
        paths.append("Ярлыки  ·  " + (", ".join(shortcuts) or "не создавать"))
        row("Папки и ярлыки", "\n".join(paths), lambda: self.show(IDX_PATHS))
        self.review_canvas.yview_moveto(0)

    def _probe_links(self):
        if self.probing:
            return
        self.probing = True
        targets = [("GitHub", "uv")]
        if not self.local_only.get():
            targets.append(("Hugging Face", "llm_fast"))
        self.network_status.configure(text="Проверяю источники…", fg=COL["muted"])

        def worker():
            results = []
            for name, key in targets:
                try:
                    status = tasks.probe(catalog.item(key)["url"], timeout=8)["status"]
                    results.append((name, 200 <= status < 400))
                except Exception:
                    results.append((name, False))
            self.q.put(("network", results))
        threading.Thread(target=worker, daemon=True, name="setup-network").start()

    # ---------------------------------------------------------- пути
    def _pg_paths(self, f, ctl):
        tk, _ = self._mk()
        wrap, _, pad = self._scroll(f)
        wrap.pack(fill="both", expand=True, padx=40, pady=(18, 12))
        self._label(pad, "Папки установки", font=FONT_H).pack(anchor="w")
        self._label(pad, "Программа, Python и кеш установщика остаются в папке программы на выбранном диске. Модели можно разместить отдельно — лучше на SSD. "
                         "При выборе корня диска папка CloneCode будет добавлена автоматически. Данные и диалоги переживают переустановку.", COL["muted"], wraplength=self._wrap(800), justify="left").pack(anchor="w", pady=(4, 14))
        self.path_rows = tk.Frame(pad, bg=COL["bg"])
        self.path_rows.pack(fill="x")
        self.path_specs = [("install_dir", "Программа", "Clone Code, Python, кеш и инструменты (≈ 2 ГБ)"),
                           ("models_dir", "Модели", "Папка для будущих загрузок из каталога Студии"),
                           ("data_dir", "Данные", "диалоги, память, сгенерированные работы (переживают переустановку)")]
        self.path_status = {}
        for i, (key, title, desc) in enumerate(self.path_specs):
            c = self._card(self.path_rows)
            c.pack(fill="x", pady=(0, 10))
            tk.Label(c, text=title, bg=COL["card"], fg=COL["text"], font=FONT_B).grid(row=0, column=0, sticky="w", padx=(16, 12), pady=(12, 0))
            tk.Label(c, text=desc, bg=COL["card"], fg=COL["muted"], font=FONT).grid(row=0, column=1, sticky="w", pady=(12, 0))
            e = tk.Entry(c, textvariable=self.V[key], bg=COL["input"], fg=COL["text"], insertbackground=COL["text"], relief="flat",
                         highlightthickness=1, highlightbackground=COL["border"], highlightcolor=COL["accent"], font=FONT)
            e.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(16, 12), pady=(6, 2))
            tk.Button(c, text="Обзор…", command=lambda k=key: self._browse_dir(k), bg=COL["card"], fg=COL["accent"],
                      activebackground=COL["border"], activeforeground=COL["accent_dark"], relief="flat", bd=0, cursor="hand2", font=FONT).grid(row=1, column=2, padx=(0, 12), pady=(6, 2))
            c.grid_columnconfigure(1, weight=1)
            self.path_status[key] = self._label(c, "", COL["dim"], bg=COL["card"], anchor="w")
            self.path_status[key].grid(row=2, column=0, columnspan=3, sticky="w", padx=(16, 16), pady=(0, 10))
            self.V[key].trace_add("write", lambda *a, k=key: self.root.after(150, self._validate_paths))
        opts = self._card(pad)
        opts.pack(fill="x", pady=(4, 0))
        for text, var in (("Ярлык на рабочем столе", self.V["desk"]), ("Ярлык в меню «Пуск»", self.V["start"]),
                          ("Перепроверять контрольные суммы уже скачанных файлов (медленно)", self.V["verify"])):
            tk.Checkbutton(opts, text=text, variable=var, bg=COL["card"], activebackground=COL["card"], selectcolor=COL["card"],
                           fg=COL["text"], activeforeground=COL["text"], highlightthickness=0, anchor="w", font=FONT).pack(anchor="w", padx=16, pady=(10 if text.startswith("Ярлык на") else 0, 0))
        tk.Frame(opts, bg=COL["card"], height=10).pack()
        ctl["on_show"] = self._show_paths
        ctl["can_next"] = self._paths_ok
        ctl["next"] = "Выбрать состав" if self.advanced else "Проверить"

    def _show_paths(self):
        if not self.paths_prefilled:
            self.paths_prefilled = True
            hw = self.hw or {}
            d = core.default_paths(hw)
            ex = _existing_config(d["install_dir"])
            if ex:
                self.V["install_dir"].set(d["install_dir"])
                self.V["models_dir"].set(os.path.dirname(os.path.dirname(ex.get("llama_server") or "")) or d["models_dir"])
                self.V["data_dir"].set(ex.get("workdir") or d["data_dir"])
                if ex.get("comfy_dir") and not ex["comfy_dir"].startswith(d["models_dir"]):
                    self.V["comfy_existing"].set(ex["comfy_dir"])
                    self.V["comfy_mode"].set("existing")
            else:
                for k in d:
                    self.V[k].set(d[k])
        self._validate_paths()

    def _browse_dir(self, key):
        from tkinter import filedialog
        var = self.V[key]
        p = filedialog.askdirectory(initialdir=var.get() or os.path.expanduser("~"), title="Выберите папку", parent=self.root)
        if p:
            if key == "comfy_existing":
                var.set(os.path.normpath(p))
                self.V["comfy_mode"].set("existing")
                self._sel_changed()
                return
            var.set(core.normalize_dir(key, p))
            self._validate_paths()

    def _validate_paths(self):
        if self.idx != IDX_PATHS:
            return
        plan = self._rebuild()
        if plan:
            plan = core.build_plan(dict(plan, local_only=True), self.hw)
        if not hasattr(self, "path_status"):
            return
        for key, title, _ in self.path_specs:
            raw = self.V[key].get()
            v = core.normalize_dir(key, raw)
            probs = core.path_problems(key, raw, plan) if raw else ["Выберите папку"]
            if probs:
                txt, col = "✕ " + probs[0], COL["danger"]
            else:
                free = core.free_gb(v) if os.path.isabs(v) else 0
                prefix = "✓ %s · " % v if v != os.path.normpath(raw) else "✓ "
                txt, col = prefix + "свободно %.0f ГБ" % free, COL["ok"]
            self.path_status[key].configure(text=txt, fg=col)
        self._paths_ok()

    def _paths_ok(self):
        plan = self._rebuild()
        if self.hw is not None and not plan:
            return False, self.plan_error or "Проверьте папки установки."
        # На шаге папок пока неизвестен окончательный набор моделей.
        if plan and self.idx == IDX_PATHS:
            plan = core.build_plan(dict(plan, local_only=True), self.hw)
        for key, title, _ in self.path_specs:
            probs = core.path_problems(key, self.V[key].get(), plan) if self.V[key].get() else ["укажите папку"]
            if probs:
                return False, "%s: %s" % (title.lower(), probs[0])
        return True, ""

    # ---------------------------------------------------------- установка
    def _pg_install(self, f, ctl):
        tk, ttk = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=48, pady=(28, 20))
        self._label(pad, "Установка Clone Code", font=FONT_H).pack(anchor="w")
        self._label(pad, "Скачанные части сохраняются. При сетевом сбое установщик повторит запрос и продолжит с места обрыва.",
                    COL["muted"]).pack(anchor="w", pady=(4, 0))
        self.inst_step = self._label(pad, "Готовлюсь…", COL["text"], font=FONT_B)
        self.inst_step.pack(anchor="w", pady=(12, 4))
        self.pb_step = ttk.Progressbar(pad, mode="determinate", maximum=100)
        self.pb_step.pack(fill="x", pady=(0, 12))
        self.inst_item = self._label(pad, "", COL["muted"])
        self.inst_item.pack(anchor="w", pady=(4, 2))
        self.pb_item = ttk.Progressbar(pad, mode="determinate", maximum=100)
        self.pb_item.pack(fill="x", pady=(0, 4))
        self.inst_stats = self._label(pad, "", COL["muted"])
        self.inst_stats.pack(anchor="w")
        self.recovery = tk.Frame(pad, bg=COL["bg"])
        self.browser_download = self._button(self.recovery, "Скачать в браузере",
                                             lambda: webbrowser.open(self.recovery_item["url"]))
        self.browser_download.pack(side="left")
        self.pick_model = self._button(self.recovery, "Выбрать скачанный файл…", self._pick_model)
        self.pick_model.pack(side="left", padx=8)
        self.local_files = {}
        logc = self._card(pad)
        self.install_log_card = logc
        logc.pack(fill="both", expand=True, pady=(10, 0))
        self.log = tk.Text(logc, bg=COL["input"], fg=COL["text"], font=FONT_MONO, relief="flat", wrap="word", height=12,
                           insertbackground=COL["text"], padx=10, pady=8, state="disabled")
        vs = tk.Scrollbar(logc, orient="vertical", command=self.log.yview, bg=COL["card"], troughcolor=COL["input"])
        self.log.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        for tag, col in (("info", "#b8b8b8"), ("ok", COL["ok"]), ("warn", COL["warn"]), ("err", COL["danger"]), ("cmd", "#777777")):
            self.log.tag_configure(tag, foreground=col)
        ctl["on_show"] = self._start_install
        ctl["next"] = "Остановить"

    def _log(self, level, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", level if level in ("info", "ok", "warn", "err", "cmd") else "info")
        if int(self.log.index("end-1c").split(".")[0]) > 700:
            self.log.delete("1.0", "200.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _offer_model(self):
        item = self.plan["items"].get(self.installer.current_item, {})
        if (item.get("src") == "hf" and item.get("kind") == "file" and item.get("sha256")
                and item.get("size") and not item.get("gated") and item["url"].startswith("https://huggingface.co/")):
            self.recovery_item = item
            self.recovery.pack(fill="x", before=self.install_log_card, pady=(6, 0))
            self._log("info", "Можно скачать файл на другом ПК и выбрать его здесь. Нужен " + item["path"])

    def _pick_model(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.root, title="Выберите " + self.recovery_item["path"])
        if path:
            self.local_files[self.installer.current_item] = path
            self._log("info", "Нажмите «Продолжить». Проверю файл и скопирую его в папку моделей.")

    def _start_install(self):
        if self.installing:
            return
        self.plan = self._rebuild()
        if not self.plan:
            self.go(IDX_SEL if self.advanced else IDX_PATHS)
            return
        self.installing = True
        self.recovery.pack_forget()
        self.btn_back.configure(state="disabled")
        self.btn_next.configure(text="Остановить", state="normal")
        self.hint.configure(text="")
        self._log("info", "Установка начата %s" % time.strftime("%Y-%m-%d %H:%M"))
        V = self.V
        opts = {"shortcuts_desktop": V["desk"].get(), "shortcuts_startmenu": V["start"].get(),
                "autostart": V["autostart"].get() and "telegram" in self.plan["features"], "verify_existing": V["verify"].get()}
        try:
            reports.consent(self.allow_reports.get())
            threading.Thread(target=reports.retry, args=(reports.inbox_path(),), daemon=True).start()
        except OSError:
            self._log("warn", "Не удалось изменить настройку отчётов.")
            self.allow_reports.set(False)
        self.share_errors = self.allow_reports.get()
        opts["local_files"], self.local_files = self.local_files, {}
        self.installer = Installer(self.plan, ui=UiBridge(self.q), options=opts)
        threading.Thread(target=self._worker, daemon=True, name="install").start()

    def _retry_reports(self):
        threading.Thread(target=reports.retry, args=(reports.inbox_path(),), daemon=True).start()
        self.root.after(60000, self._retry_reports)

    def _report_failure(self, exc):
        try:
            job = self.installer
            rid = os.urandom(20).hex()
            info = reports.diagnostics(self.hw, job.plan["models_dir"], str(exc) + " " + job.last_network_code,
                                       job.stage)
            info.update(item=job.current_item, elapsed_s=int(time.time()-job.started),
                        bytes_downloaded=job.downloaded)
            auto = self.share_errors and reports.enabled()
            report = dict(v=1, id=rid, app_version=APP_VERSION, kind="error", automatic=True,
                          created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                          text=type(exc).__name__, context={"source": "installer"}, diagnostics=info,
                          delivery={"channel": "relay", "status": "pending" if auto else "local"})
            reports.save(reports.inbox_path() / (rid + ".json"), report)
            job.log("warn", ("В очереди отправки: " if auto else "Локальный отчёт: ") + str(reports.inbox_path() / (rid + ".json")))
            if auto:
                threading.Thread(target=reports.retry, args=(reports.inbox_path(),), daemon=True).start()
        except Exception:
            pass

    def _worker(self):
        try:
            res = self.installer.run()
            self.q.put(("done", res))
        except tasks.Cancelled:
            self.q.put(("cancelled", None))
        except tasks.GatedError as e:
            self._report_failure(e)
            self.q.put(("error", str(e), e.page))
        except Exception as e:
            self._report_failure(e)
            self.q.put(("error", "%s: %s" % (type(e).__name__, e), traceback.format_exc()))

    # ---------------------------------------------------------- финал
    def _pg_finish(self, f, ctl):
        tk, _ = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=48, pady=(28, 20))
        self.fin_title = self._label(pad, "", font=FONT_H)
        self.fin_title.pack(anchor="w", pady=(8, 0))
        self.fin_body = self._card(pad)
        self.fin_body.pack(fill="both", expand=True, pady=(16, 10))
        wrap, _, self.fin_lines = self._scroll(self.fin_body)
        wrap.pack(fill="both", expand=True, padx=12, pady=10)
        self.fin_lines.configure(bg=COL["card"])
        self.fin_lines.grid_columnconfigure(0, weight=0)
        self.fin_lines.grid_columnconfigure(1, weight=1)
        tk.Checkbutton(pad, text="Запустить Clone Code", variable=self.V["launch"], command=self._launch_label, bg=COL["bg"], activebackground=COL["bg"],
                       selectcolor=COL["bg"], fg=COL["text"], activeforeground=COL["text"], highlightthickness=0, anchor="w", font=FONT).pack(anchor="w")
        ctl["next"] = "Готово"
        ctl["on_show"] = self._render_finish

    def _launch_label(self):
        self.btn_next.configure(text="Запустить" if self.V["launch"].get() else "Закрыть")

    def _render_finish(self):
        self._launch_label()
        tk, _ = self._mk()
        for w in self.fin_lines.winfo_children():
            w.destroy()
        res = self.finish if hasattr(self, "finish") else None
        if not res:
            return
        self.fin_title.configure(text="Готово — Clone Code установлен", fg=COL["ok"])
        p = self.plan
        rows = [
            ("Основная модель", models.MODEL_BY_ID[p["brain"]]["name"] if p["brain"] else "Без моделей"),
            ("Быстрая", models.MODEL_BY_ID[p["fast"]]["name"] if p["fast"] else "—"),
            ("Модели", ", ".join(core.model_names(p["models"]))),
            ("Функции", " · ".join(core.FEATURE_BY_ID[k]["name"].split(" — ")[0] for k in ("agent", "vision", "image", "video", "voice", "telegram") if k in p["features"])),
            ("Программа", p["install_dir"]),
            ("Модели, папка", p["models_dir"] if not p["comfy_existing"] else "%s · ComfyUI: %s" % (p["models_dir"], p["comfy_dir"])),
            ("Данные", p["data_dir"]),
            ("Скачано", "%s за %s%s" % (tasks.fmt_gb(res["downloaded_gb"] * tasks.GB), tasks.fmt_eta(res["seconds"]),
                                   (", пропущено уже готового: %d" % res["skipped"]) if res["skipped"] else "")),
        ]
        if not self.advanced:
            rows = rows[4:]
        elif p["fast"] == p["brain"]:
            rows.pop(1)
        if "image" not in p["features"]:
            rows.append(("Студия", "Съёмка, редактор фото, коллажи и обучение без ComfyUI"))
        for n, (k, v) in enumerate(rows):
            self._label(self.fin_lines, k, COL["muted"], bg=COL["card"]).grid(row=n, column=0, sticky="nw", padx=(0, 16), pady=4)
            self._label(self.fin_lines, v, COL["text"], bg=COL["card"], wraplength=max(400, self.root.winfo_width()-320), justify="left").grid(row=n, column=1, sticky="w", pady=4)
        tips = ["Студия → Обучение. Начните со съёмки, редактора фото или урока «Как писать промпт»."]
        if "telegram" in p["features"] and not p.get("tg_token"):
            tips.append("Telegram: вставьте токен бота (у @BotFather) в config.json → telegram_token, затем запустите «Clone Code Telegram».")
        if "telegram" in p["features"] and p.get("tg_token"):
            tips.append("Telegram: первым сообщением боту вы становитесь его владельцем.")
        if p["custom"]:
            tips.append("Дополнительно установленные языковые модели появятся в меню моделей (пилюля возле кнопки отправки).")
        if len(p["models"]) < len(models.MODELS):
            tips.append("Студия → «Модели и функции». Выберите нужные загрузки или подключите имеющиеся файлы.")
        for w in res["warnings"]:
            tips.append(w)
        if tips:
            self._label(self.fin_lines, "", bg=COL["card"]).grid(row=len(rows), column=0, columnspan=2, pady=(8, 0))
            for i, t in enumerate(tips):
                self._label(self.fin_lines, "• " + t, COL["warn"] if t in res["warnings"] else COL["muted"], bg=COL["card"], wraplength=max(400, self.root.winfo_width()-180), justify="left").grid(row=len(rows) + 1 + i, column=0, columnspan=2, sticky="w", pady=2)

    # ---------------------------------------------------------- навигация
    def show(self, i):
        self.idx = i
        for n, item in enumerate(self.step_labels):
            item.configure(fg=COL["accent"] if n == i else (COL["ok"] if n < i else COL["dim"]),
                           font=FONT_B if n == i else FONT_S)
        for n, p in enumerate(self.pages):
            if n == i:
                p["frame"].grid()
            else:
                p["frame"].grid_remove()
        self.hint.configure(text="", fg=COL["warn"])
        for w in self._footer_extra:
            w.destroy()
        self._footer_extra = []
        pg = self.pages[i]
        if pg.get("footer_extra"):
            b = self._button(self.btn_back.master, pg["footer_extra"][0], pg["footer_extra"][1])
            b.pack(side="left", padx=(24, 4), before=self.btn_back if self.btn_back.winfo_manager() else self.btn_next)
            self._footer_extra.append(b)
        self.btn_back.configure(text="Назад", state="normal" if i not in (IDX_WELCOME, IDX_INST, IDX_FIN) else "disabled")
        self.btn_next.configure(text=pg.get("next") or "Далее", state="normal")
        if i in (IDX_WELCOME, IDX_FIN):
            self.btn_back.pack_forget()
        elif not self.btn_back.winfo_manager():
            self.btn_back.pack(side="left", padx=4, before=self.btn_next)
        if i == IDX_INST:
            self.retry = False
        if pg.get("on_show"):
            pg["on_show"]()

    def _back(self):
        if self.idx in (IDX_INST, IDX_REVIEW):
            self.go(IDX_SEL if self.advanced else IDX_PATHS)
        else:
            self.go(self.idx - 1)

    def go(self, i):
        if self.installing or i < 0 or i >= len(self.pages):
            return
        if i == IDX_INST:
            return                                  # к установке — только кнопкой «Установить»
        self.show(i)

    def on_next(self):
        i = self.idx
        pg = self.pages[i]
        if i == IDX_FIN:
            self.finish_close()
            return
        if i == IDX_INST:
            if self.retry:
                ok, why = self._sel_ok()
                if not ok:
                    self.hint.configure(text=why, fg=COL["danger"])
                    return
                self.retry = False
                self._start_install()
            else:
                self.cancel_install()
            return
        ok, why = (pg.get("can_next") or (lambda: (True, "")))()
        if not ok:
            self.hint.configure(text=why, fg=COL["danger"])
            return
        self.hint.configure(text="")
        self.show(IDX_REVIEW if i == IDX_PATHS and not self.advanced else i + 1)

    def finish_close(self):
        if self.V["launch"].get() and self.installer:
            try:
                self.installer.launch()
            except Exception as e:
                self._log("warn", "не удалось запустить: %s" % e)
        self.root.destroy()

    def cancel_install(self):
        from tkinter import messagebox
        if not self.installing:
            self._back()
            return
        if messagebox.askyesno("Clone Code", "Остановить установку?\n\nСкачанное останется на диске — при следующем запуске продолжится с места остановки.",
                               parent=self.root):
            self.installer.request_cancel()
            self.btn_next.configure(text="Останавливаю…", state="disabled")

    def on_close(self):
        from tkinter import messagebox
        if self.installing:
            if messagebox.askyesno("Clone Code", "Установка ещё идёт. Прервать и закрыть?", parent=self.root):
                self.installer.request_cancel()
                self.root.after(2500, self.root.destroy)
            return
        self.root.destroy()

    # ---------------------------------------------------------- события из потока
    def _poll(self):
        try:
            while True:
                ev = self.q.get_nowait()
                kind = ev[0]
                if kind == "network":
                    self.probing = False
                    self.network_status.configure(
                        text="   ·   ".join(name + (" доступен" if ok else " не отвечает") for name, ok in ev[1]),
                        fg=COL["ok"] if all(ok for _, ok in ev[1]) else COL["warn"])
                elif kind == "hw":
                    if self.idx == IDX_HW:
                        self._render_hw()
                    elif self.idx in (IDX_PATHS, IDX_SEL):
                        self.pages[self.idx]["on_show"]()
                elif kind == "step":
                    _, title, idx, total = ev
                    self.inst_step.configure(text="Шаг %d из %d · %s" % (idx, total, title))
                    self.pb_step.configure(value=100.0 * (idx - 1) / max(1, total))
                    self.inst_item.configure(text="")
                    self.pb_item.configure(value=0)
                    self.inst_stats.configure(text="")
                    self._log("info", "=== %s" % title)
                elif kind == "item":
                    _, title, size = ev
                    self.inst_item.configure(text="⬇  %s" % title)
                    self.pb_item.configure(value=0)
                    self.inst_stats.configure(text="0 %s" % tasks.fmt_gb(size))
                elif kind == "progress":
                    _, done, total, speed, checking = ev
                    pct = 100.0 * done / total if total else 0
                    self.pb_item.configure(value=pct)
                    if checking:
                        self.inst_stats.configure(text="проверяю уже скачанное: %s из %s" % (tasks.fmt_gb(done), tasks.fmt_gb(total)))
                    else:
                        eta = (total - done) / speed if speed else 0
                        self.inst_stats.configure(text="%d%%  ·  %s из %s  ·  %s  ·  осталось %s" % (
                            pct, tasks.fmt_gb(done), tasks.fmt_gb(total), tasks.fmt_speed(speed), tasks.fmt_eta(eta)))
                elif kind == "log":
                    self._log(ev[1], ev[2])
                elif kind == "done":
                    self.installing = False
                    self.finish = ev[1]
                    self.pb_step.configure(value=100)
                    self._log("ok", "Установка завершена за %s" % tasks.fmt_eta(ev[1]["seconds"]))
                    self.show(IDX_FIN)
                elif kind == "cancelled":
                    self.installing = False
                    self.retry = True
                    self._log("warn", "Остановлено пользователем. Уже скачанное сохранено — нажмите «Продолжить», чтобы продолжить.")
                    self.pb_step.configure(value=0)
                    self.btn_back.configure(text="Изменить состав" if self.advanced else "Изменить папки", state="normal")
                    self.btn_next.configure(text="Продолжить", state="normal")
                    self._offer_model()
                elif kind == "error":
                    self.installing = False
                    self.retry = True
                    text = ev[1]
                    page = ev[2] if len(ev) > 2 else ""
                    self._log("err", "ОШИБКА: " + text)
                    if isinstance(page, str) and page.startswith("http"):
                        self._log("warn", "Откройте страницу модели, войдите и примите лицензию, затем нажмите «Продолжить»: " + page)
                        try:
                            webbrowser.open(page)
                        except Exception:
                            pass
                    else:
                        try:
                            os.makedirs(self.plan["install_dir"], exist_ok=True)
                            tp = os.path.join(self.plan["install_dir"], "installer-error.log")
                            with open(tp, "w", encoding="utf-8") as fh:
                                fh.write(page or "")
                            self._log("warn", "Подробности: " + tp)
                        except Exception:
                            pass
                    self.btn_back.configure(text="Изменить состав" if self.advanced else "Изменить папки", state="normal")
                    self.btn_next.configure(text="Продолжить", state="normal")
                    self.hint.configure(text="Устраните причину ошибки и нажмите «Продолжить».", fg=COL["danger"])
                    self._offer_model()
        except queue.Empty:
            pass
        except Exception:
            pass
        self.root.after(100, self._poll)


def run_gui(*, advanced=False):
    import tkinter as tk
    root = tk.Tk()
    SetupApp(root, advanced=advanced)
    root.mainloop()
    return 0


def main(argv):
    a = parse_args(argv)
    if "selftest" in a or "plan" in a or "unattended" in a:
        out = Out(a.get("log") or (None if sys.stdout is not None else DEFAULT_LOG))
        try:
            if "selftest" in a:
                rc = cmd_selftest(out, a)
            elif "plan" in a:
                rc = cmd_plan(out, a)
            else:
                rc = cmd_unattended(out, a)
        finally:
            out.close()
        if a.get("log") is None and sys.stdout is None:
            message_box(("См. лог: %s" % DEFAULT_LOG), "Clone Code — установщик")
        return rc
    return run_gui(advanced=bool(a.get("advanced")))


if __name__ == "__main__":
    try:
        rc = main(sys.argv[1:])
    except Exception:
        try:
            with open(DEFAULT_LOG, "a", encoding="utf-8") as _f:
                _f.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        rc = 1
    sys.exit(rc)
