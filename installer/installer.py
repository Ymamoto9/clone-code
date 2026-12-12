# -*- coding: utf-8 -*-
"""
Установщик Clone Code: мастер (Tkinter) и консольные режимы.

    CloneCode-Setup.exe                         мастер (двойной клик): железо и честный вердикт,
                                                папки, каталог моделей галочками, установка
    CloneCode-Setup.exe --selftest  [--net]     проверить железо, вердикт и планы, JSON в --log (или на консоль)
    CloneCode-Setup.exe --plan models=qwen3_4b,animagine features=voice
                                                показать, что будет скачано
    CloneCode-Setup.exe --unattended --models qwen3_4b,qwen36_35b,vlm_3b --features voice
        --install-dir D:\\CloneCode --models-dir D:\\CloneCode\\models [--data-dir ...] [--comfy-dir ...]
        [--hf-token ...] [--tg-token ...] [--log файл]
                                                поставить без вопросов (без --models — набор по железу)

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
    flags = {"selftest", "plan", "unattended", "net", "help", "autostart"}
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
        msel, feats = core.default_selection(hw)
    if a.get("models"):
        msel = {x.strip() for x in str(a["models"]).split(",") if x.strip()}
    if a.get("features"):
        feats = {x.strip() for x in str(a["features"]).split(",") if x.strip()}
    return {
        "models": msel, "features": feats,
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
    out.print("Модели: %s" % ", ".join(core.model_names(plan["models"])))
    out.print("Мозг: %s · быстрая: %s%s" % (
        models.MODEL_BY_ID[plan["brain"]]["name"],
        models.MODEL_BY_ID[plan["fast"]]["name"] if plan["fast"] else "—",
        (" · дополнительно в меню моделей: " + ", ".join(models.MODEL_BY_ID[x]["name"] for x in plan["custom"])) if plan["custom"] else ""))
    rt = plan["runtime"]
    out.print("Запуск: llama.cpp %s · ngl=%s · cpu_moe=%s · контекст %d · быстрой %d" % (
        plan["llama_backend"], rt["ngl"], rt["cpu_moe"], rt["n_ctx"], rt["fast_ctx"]))
    out.print("Функции: %s" % ", ".join(sorted(plan["features"])))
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

COL = {"bg": "#121212", "panel": "#171717", "card": "#1c1c1c", "card_sel": "#26221f", "border": "#2e2e2e",
       "border_sel": "#d97757", "text": "#e0e0e0", "muted": "#8a8a8a", "dim": "#666666", "accent": "#d97757",
       "accent_dark": "#b85f44", "ok": "#4caf50", "warn": "#e6b800", "danger": "#e5484d", "input": "#0e0e0e"}
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
FONT_S = ("Segoe UI", 9)
FONT_H = ("Segoe UI", 17, "bold")
FONT_H2 = ("Segoe UI", 12, "bold")
FONT_MONO = ("Consolas", 9)
TONES = {"ok": COL["ok"], "warn": COL["warn"], "danger": COL["danger"]}
CENSOR_TONE = {"none": COL["ok"], "light": COL["ok"], "moderate": COL["warn"], "strict": COL["danger"], "unknown": COL["muted"]}
ROLE_RU = {"fast": "быстрая", "brain": "мозг"}
KIND_RU = {"llm": "языковая", "vlm": "зрение", "image": "картинки", "video": "видео"}

IDX_WELCOME, IDX_HW, IDX_PATHS, IDX_SEL, IDX_INST, IDX_FIN = range(6)


class SetupApp:
    def __init__(self, root, log_path=None):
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
        self.launch_after = None
        self.log_path = log_path
        self._icons = {}
        self._build_style()
        self._build_vars()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._poll)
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
        r.minsize(900, 660)
        w, h = 960, 720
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

        top = tk.Frame(r, bg=COL["panel"], height=58)
        top.pack(fill="x", side="top")
        top.pack_propagate(False)
        logo = tk.Label(top, text="✳", bg=COL["panel"], fg=COL["accent"], font=("Segoe UI", 22, "bold"))
        logo.pack(side="left", padx=(22, 10))
        tk.Label(top, text="Clone Code", bg=COL["panel"], fg=COL["text"], font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Label(top, text="  установщик %s" % APP_VERSION, bg=COL["panel"], fg=COL["muted"], font=FONT).pack(side="left")
        self.top_status = tk.Label(top, text="", bg=COL["panel"], fg=COL["muted"], font=FONT)
        self.top_status.pack(side="right", padx=22)

        self.body = tk.Frame(r, bg=COL["bg"])
        self.body.pack(fill="both", expand=True)
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(0, weight=1)

        bottom = tk.Frame(r, bg=COL["bg"], height=64)
        bottom.pack(fill="x", side="bottom")
        bottom.pack_propagate(False)
        self.hint = tk.Label(bottom, text="", bg=COL["bg"], fg=COL["warn"], font=FONT, anchor="w", justify="left", wraplength=430)
        self.hint.pack(side="left", fill="x", expand=True, padx=(24, 12))
        self.btn_back = self._button(bottom, "◀ Назад", command=lambda: self.go(self.idx - 1))
        self.btn_back.pack(side="left", padx=4)
        self.btn_next = self._button(bottom, "Далее ▶", command=self.on_next, primary=True, width=14)
        self.btn_next.pack(side="left", padx=(4, 24))

        self.p_welcome = self._page(self._pg_welcome)
        self.p_hw = self._page(self._pg_hardware)
        self.p_paths = self._page(self._pg_paths)
        self.p_sel = self._page(self._pg_selection)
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
        bg = COL["accent"] if primary else COL["card"]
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
        c.pack(fill="both", expand=True, padx=48, pady=40)
        inner = tk.Frame(c, bg=COL["card"])
        inner.pack(fill="both", expand=True, padx=32, pady=28)
        head = tk.Frame(inner, bg=COL["card"])
        head.pack(fill="x")
        self._welcome_logo = tk.Label(head, text="", bg=COL["card"])
        self._welcome_logo.pack(side="left", padx=(0, 16))
        plogo = self._res("icon.png")
        if os.path.isfile(plogo):
            try:
                img = tk.PhotoImage(file=plogo).subsample(4)      # 512 -> 128 px
                self._icons["png128"] = img
                self._welcome_logo.configure(image=img)
            except Exception:
                pass
        ht = tk.Frame(head, bg=COL["card"])
        ht.pack(side="left", fill="x")
        tk.Label(ht, text="Clone Code", bg=COL["card"], fg=COL["text"], font=FONT_H).pack(anchor="w")
        tk.Label(ht, text="локальный ИИ-агент: код, файлы, картинки и видео — на вашем компьютере",
                 bg=COL["card"], fg=COL["muted"], font=FONT).pack(anchor="w")
        paras = [
            "Всё работает локально: без облака, без подписок, без отправки ваших данных куда-либо. "
            "Языковые модели — в версиях «без цензуры», где они есть; вы используете их на свою ответственность.",
            "Установщик честно оценит, на что способен ваш компьютер, покажет каталог моделей — вес, возможности, "
            "оценки в тестах и цензуру у каждой — и даст отметить любое количество галочек. Не влезающее в память "
            "будет серым. Скачивается только то, что отмечено.",
            "Счётчик внизу сразу показывает, сколько места займёт установка и хватит ли его на выбранном диске: "
            "зелёный — хватает, красный — нет.",
        ]
        for p in paras:
            tk.Label(inner, text=p, bg=COL["card"], fg=COL["text"], font=FONT, wraplength=self._wrap(700), justify="left").pack(anchor="w", pady=(12, 0))
        facts = tk.Frame(inner, bg=COL["card"])
        facts.pack(fill="x", pady=(18, 0))
        for title, text in (("Агент", "код, файлы, память"), ("Картинки", "фото, аниме, правка"), ("Видео", "3 секунды по кадру"), ("Зрение и Telegram", "видит, отвечает")):
            b = tk.Frame(facts, bg=COL["bg"], padx=2)
            b.pack(side="left", fill="x", expand=True, padx=(0, 10))
            tk.Label(b, text=title, bg=COL["bg"], fg=COL["accent"], font=FONT_B, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
            tk.Label(b, text=text, bg=COL["bg"], fg=COL["muted"], font=FONT, anchor="w").pack(fill="x", padx=12, pady=(0, 8))
        tk.Label(inner, text="Объём зависит от выбора: от 3 ГБ (лёгкий агент) до 180+ ГБ (всё сразу). Установку можно "
                             "прервать и продолжить позже — докачается с места остановки.",
                 bg=COL["card"], fg=COL["dim"], font=FONT, wraplength=self._wrap(700), justify="left").pack(anchor="w", pady=(18, 0))
        ctl["next"] = "Начать ▶"

    def _pg_hardware(self, f, ctl):
        tk, _ = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=48, pady=(28, 8))
        self._label(pad, "Проверка железа", font=FONT_H).pack(anchor="w")
        self._label(pad, "Установщик подбирает сборки под вашу систему: от видеокарты зависит, какой движок будет считать модели.",
                    COL["muted"]).pack(anchor="w", pady=(4, 12))
        wrap, self.hw_canvas, self.hw_inner = self._scroll(pad)
        wrap.pack(fill="both", expand=True)
        self.hw_state = self._label(self.hw_inner, "Проверяю железо…", COL["muted"])
        self.hw_state.pack(anchor="w")
        self.hw_table = self._card(self.hw_inner)
        self.verdict_box = tk.Frame(self.hw_inner, bg=COL["bg"])
        ctl["on_show"] = self._render_hw
        ctl["can_next"] = self._hw_ok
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
            self._label(self.hw_table, v, COL["text"], anchor="w", bg=COL["card"], wraplength=640, justify="left").grid(row=n, column=1, sticky="w", padx=(0, 18), pady=5)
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
        if self.hw is None:
            return
        self.hw = None
        self.sel_prefilled = False
        self._render_hw()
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
        self._label(pad, "Что ставим?", font=FONT_H).pack(anchor="w")
        self._label(pad, "Отмечайте всё, что нужно: можно хоть весь список. У каждой модели — вес, что умеет, цензура и оценки из её официальной карточки "
                         "(наборы тестов у моделей разные — сравнивайте только одинаковые названия). Серое — не потянет ваша машина.",
                    COL["muted"], wraplength=self._wrap(800), justify="left").pack(anchor="w", pady=(4, 10))
        wrap, self.sel_canvas, self.sel_inner = self._scroll(pad, self._on_sel_resize)
        wrap.pack(fill="both", expand=True)
        self._sel_width = 0
        # счётчик места
        self.fit_box = self._card(pad, hl=COL["ok"])
        self.fit_box.pack(fill="x", pady=(8, 0))
        self.fit_title = None
        self.fit_missing = None
        ctl["on_show"] = self._render_selection
        ctl["can_next"] = self._sel_ok
        ctl["footer_extra"] = ("Проверить связи", lambda: self._probe_links())
        ctl["next"] = "Установить"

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
        try:
            self.plan = core.build_plan({
                "models": {k for k, v in V["model"].items() if v.get()}, "features": {k for k, v in V["extra"].items() if v.get()},
                "install_dir": V["install_dir"].get() or "C:\\CloneCode", "models_dir": V["models_dir"].get() or "C:\\CloneCode\\models",
                "data_dir": V["data_dir"].get() or "C:\\CloneCode",
                "comfy_dir": V["comfy_existing"].get() if V["comfy_mode"].get() == "existing" else "",
                "hf_token": V["hf_token"].get(), "tg_token": V["tg_token"].get()}, self.hw)
        except ValueError:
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
            for k in V["model"]:
                V["model"][k].set(k in dm)
            for k in V["extra"]:
                V["extra"][k].set(k in de)
        plan = self._rebuild()
        if hw is None:
            self._label(self.sel_inner, "Проверяю железо — список моделей появится через несколько секунд…", COL["muted"]).pack(anchor="w", pady=12)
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
            tk.Entry(fr, textvariable=V["comfy_existing"], bg=COL["input"], fg=COL["text"], insertbackground=COL["text"], relief="flat",
                     highlightthickness=1, highlightbackground=COL["border"], highlightcolor=COL["accent"], font=FONT).grid(row=0, column=3, sticky="ew")
            tk.Button(fr, text="Обзор…", command=lambda: self._browse_dir(V["comfy_existing"]), bg=COL["card"], fg=COL["text"],
                      activebackground=COL["border"], activeforeground=COL["text"], relief="flat", bd=0, cursor="hand2", font=FONT).grid(row=0, column=4, padx=(6, 0))

        def token_row(title, var, url, note=""):
            fr = sub_row(build=None, padx=34, pady=(4, 8))
            fr.grid_columnconfigure(1, weight=1)
            tk.Label(fr, text=title, bg=COL["bg"], fg=COL["muted"], font=FONT).grid(row=0, column=0, sticky="w", pady=(2, 0))
            tk.Entry(fr, textvariable=var, bg=COL["input"], fg=COL["text"], insertbackground=COL["text"], relief="flat",
                     highlightthickness=1, highlightbackground=COL["border"], highlightcolor=COL["accent"], width=32, font=FONT, show="•").grid(
                row=0, column=1, sticky="w", padx=(8, 8), pady=(2, 0))
            tk.Button(fr, text="где взять?", command=lambda: webbrowser.open(url), bg=COL["bg"], fg=COL["accent"],
                      activebackground=COL["bg"], activeforeground=COL["accent_dark"], relief="flat", bd=0, cursor="hand2", font=FONT).grid(
                row=0, column=2, sticky="w", pady=(2, 0))
            if note:
                tk.Label(fr, text=note, bg=COL["bg"], fg=COL["dim"], font=FONT_S, anchor="w", wraplength=wl, justify="left").grid(
                    row=1, column=0, columnspan=3, sticky="w", pady=(0, 2))

        head("Готовые решения под ваше железо", COL["accent"], FONT_H2, (4, 2))
        head("Примените набор — ниже останутся обычные галочки, которые можно изменить. " + core.HARDWARE_SURVEY["note"],
             COL["muted"], FONT, (0, 6))
        recommended = core.recommended_setup(hw)
        for setup in core.SETUPS:
            sid = setup["id"]
            status = core.setup_status(sid, hw)
            box = sub_row(build=None, padx=0, pady=2)
            box.configure(bg=COL["card"] if sid == recommended else COL["bg"])
            box.grid_columnconfigure(0, weight=1)
            title = setup["name"] + ("  ·  рекомендуется" if sid == recommended else "")
            tk.Label(box, text=title, bg=box["bg"], fg=COL["accent"] if sid == recommended else COL["text"],
                     font=FONT_B, anchor="w").grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
            tk.Button(box, text="Применить" if status["available"] else "Не подходит", command=lambda x=sid: self._apply_setup(x),
                      state="normal" if status["available"] else "disabled", bg=COL["accent"] if status["available"] else COL["card"],
                      fg=COL["text"], disabledforeground=COL["dim"], relief="flat", bd=0, padx=12, pady=5, font=FONT).grid(
                row=0, column=1, rowspan=3, sticky="e", padx=12, pady=8)
            tk.Label(box, text="%s · модели ≈ %.0f ГБ" % (setup["req"], status["models_gb"]), bg=box["bg"], fg=COL["muted"],
                     font=FONT_S, anchor="w").grid(row=1, column=0, sticky="w", padx=12)
            reason = setup["desc"] if status["available"] else (status["blocked"][0][1] if status["blocked"] else core.unsupported_reason(hw))
            tk.Label(box, text=reason, bg=box["bg"], fg=COL["muted"] if status["available"] else COL["dim"], font=FONT,
                     anchor="w", wraplength=wl - 80, justify="left").grid(row=2, column=0, sticky="w", padx=12, pady=(0, 8))
        head("Или соберите установку сами", COL["accent"], FONT_H2, (18, 2))

        for b in models.BRANCHES:
            head("%s  %s" % (b["icon"], b["title"]), COL["accent"], FONT_H2, (18, 2))
            head(b["hint"], COL["muted"], FONT, (0, 6))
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
                        token_row("Токен бота (у @BotFather):", V["tg_token"], "https://core.telegram.org/bots#how-do-i-create-a-bot",
                                  "владелец — первый написавший боту; токен можно вставить позже в config.json")
                continue
            for m in models.models_of(b["id"]):
                mid = m["id"]
                st, why = core.model_status(mid, hw)
                enabled = st != "blocked"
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
            if b["id"] == "image":
                if any(models.MODEL_BY_ID[x]["kind"] in ("image", "video") for x in selected):
                    comfy_row()
                if "ideogram" in selected:
                    token_row("Токен Hugging Face (для Ideogram 4.6):", V["hf_token"], "https://huggingface.co/settings/tokens",
                              "бесплатный токен «Read»; на странице модели нужно войти и принять лицензию — иначе она не скачается")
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
            self._label(self.fit_box, "Загрузка: —", bg=COL["card"]).pack(anchor="w", padx=18, pady=12)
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
        parts = []
        parts.append("%s %s ← модели %s (свободно %s)" % (mark(fit["ok_models"]), fit["drive_models"], tasks.fmt_gb(fit["need_models_gb"] * tasks.GB), tasks.fmt_gb(fit["free_models"] * tasks.GB)))
        parts.append("%s %s ← программа %s (свободно %s)" % (mark(fit["ok_program"]), fit["drive_program"], tasks.fmt_gb(fit["program_gb"] * tasks.GB), tasks.fmt_gb(fit["free_program"] * tasks.GB)))
        parts.append("%s %s ← Python %s (свободно %s)" % (mark(fit["ok_py"]), fit["drive_py"], tasks.fmt_gb(fit["py_gb"] * tasks.GB), tasks.fmt_gb(fit["free_py"] * tasks.GB)))
        cw = self.fit_box.winfo_width()
        tk.Label(self.fit_box, text="   ·   ".join(parts), bg=COL["card"], fg=COL["muted"], font=FONT, anchor="w",
                 wraplength=max(400, cw - 36), justify="left").pack(fill="x", padx=18, pady=(2, 0))
        by = [("%s %s" % (core.FEATURE_NAMES_RU[k], tasks.fmt_gb(v * tasks.GB))) for k, v in plan["download_by_feature"].items() if v > 0.005]
        if by:
            tk.Label(self.fit_box, text="  ·  ".join(by), bg=COL["card"], fg=COL["dim"], font=FONT_S, anchor="w",
                     wraplength=max(400, cw - 36), justify="left").pack(fill="x", padx=18, pady=(2, 0))
        self.fit_missing = None
        if not fit["fits"]:
            self.fit_missing = tk.Label(self.fit_box, text="Не хватает %.0f ГБ — снимите часть галочек или выберите папку на другом диске (назад, «Куда ставить»)." % fit["missing_gb"],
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

    def _sel_changed(self):
        V = self.V
        if V["comfy_mode"].get() == "existing" and not V["comfy_existing"].get().strip():
            V["comfy_mode"].set("download")
        self._rebuild()
        self._render_selection()

    def _sel_ok(self):
        if self.hw is None:
            return False, "железо ещё проверяется — подождите несколько секунд"
        reason = core.unsupported_reason(self.hw)
        if reason:
            return False, reason
        plan = self.plan
        if not plan:
            return False, "не удалось составить план: отметьте хотя бы одну модель"
        if not plan["models"]:
            return False, "отметьте хотя бы одну модель"
        fit = core.disk_fit(plan)
        if not fit["fits"]:
            return False, "не хватает места на диске (%.0f ГБ) — снимите часть галочек или смените папку" % fit["missing_gb"]
        return True, ""

    def _probe_links(self):
        if not self.plan:
            return
        urls = []
        try:
            it = catalog.item("uv")
            info = tasks.probe(it["url"])
            urls.append("GitHub: HTTP %s" % info["status"])
        except Exception as e:
            urls.append("GitHub: недоступен (%s)" % str(e)[:80])
        try:
            it = catalog.item("llm_fast")
            info = tasks.probe(it["url"])
            urls.append("Hugging Face: HTTP %s, %s" % (info["status"], tasks.fmt_gb(info["size"])))
        except Exception as e:
            urls.append("Hugging Face: недоступен (%s)" % str(e)[:80])
        self.hint.configure(text="   ·   ".join(urls), fg=COL["ok"] if all("200" in u or "302" in u for u in urls) else COL["danger"])

    # ---------------------------------------------------------- пути
    def _pg_paths(self, f, ctl):
        tk, _ = self._mk()
        pad = tk.Frame(f, bg=COL["bg"])
        pad.pack(fill="both", expand=True, padx=48, pady=(28, 20))
        self._label(pad, "Куда ставить?", font=FONT_H).pack(anchor="w")
        self._label(pad, "Программа и модели могут лежать на разных дисках. Большие модели лучше держать на SSD — они загружаются заметно быстрее. "
                         "При выборе корня диска папка CloneCode будет добавлена автоматически. "
                         "На следующем шаге счётчик покажет, хватает ли места на выбранных дисках.", COL["muted"], wraplength=self._wrap(800), justify="left").pack(anchor="w", pady=(4, 14))
        self.path_rows = tk.Frame(pad, bg=COL["bg"])
        self.path_rows.pack(fill="x")
        self.path_specs = [("install_dir", "Программа", "Clone Code, Python и инструменты (≈ 2 ГБ)"),
                           ("models_dir", "Модели", "llama.cpp, языковые модели, ComfyUI и модели картинок/видео"),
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
                          ("Запускать Telegram-бота при входе в Windows", self.V["autostart"]),
                          ("Перепроверять контрольные суммы уже скачанных файлов (медленно)", self.V["verify"])):
            tk.Checkbutton(opts, text=text, variable=var, bg=COL["card"], activebackground=COL["card"], selectcolor=COL["card"],
                           fg=COL["text"], activeforeground=COL["text"], highlightthickness=0, anchor="w", font=FONT).pack(anchor="w", padx=16, pady=(10 if text.startswith("Ярлык на") else 0, 0))
        tk.Frame(opts, bg=COL["card"], height=10).pack()
        ctl["on_show"] = self._show_paths
        ctl["can_next"] = self._paths_ok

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
            var.set(core.normalize_dir(key, p))
            self._validate_paths()

    def _validate_paths(self):
        plan = self._rebuild()
        if not hasattr(self, "path_status"):
            return
        for key, title, _ in self.path_specs:
            raw = self.V[key].get()
            v = core.normalize_dir(key, raw)
            probs = core.path_problems(key, raw, plan) if raw else []
            if probs:
                txt, col = "✕ " + probs[0], COL["danger"]
            else:
                free = core.free_gb(v) if os.path.isabs(v) else 0
                prefix = "✓ %s · " % v if v != os.path.normpath(raw) else "✓ "
                txt, col = prefix + "свободно %.0f ГБ" % free, COL["ok"]
            self.path_status[key].configure(text=txt, fg=col)
        self._paths_ok()

    def _paths_ok(self):
        plan = self.plan
        if self.hw is not None and not plan:
            return False, "отметьте хотя бы одну модель (это можно сделать на следующем шаге)"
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
        self._label(pad, "Установка", font=FONT_H).pack(anchor="w")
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
        logc = self._card(pad)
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

    def _start_install(self):
        if self.installing:
            return
        self.plan = self._rebuild()
        if not self.plan:
            self.go(self.idx - 1)
            return
        self.installing = True
        self._log("info", "Установка начата %s" % time.strftime("%Y-%m-%d %H:%M"))
        V = self.V
        opts = {"shortcuts_desktop": V["desk"].get(), "shortcuts_startmenu": V["start"].get(),
                "autostart": V["autostart"].get() and "telegram" in self.plan["features"], "verify_existing": V["verify"].get()}
        self.installer = Installer(self.plan, ui=UiBridge(self.q), options=opts)
        threading.Thread(target=self._worker, daemon=True, name="install").start()

    def _worker(self):
        try:
            res = self.installer.run()
            self.q.put(("done", res))
        except tasks.Cancelled:
            self.q.put(("cancelled", None))
        except tasks.GatedError as e:
            self.q.put(("error", str(e), e.page))
        except Exception as e:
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
        self.fin_lines = tk.Frame(self.fin_body, bg=COL["card"])
        self.fin_lines.pack(fill="both", expand=True, padx=20, pady=16)
        tk.Checkbutton(pad, text="Запустить Clone Code", variable=self.V["launch"], bg=COL["bg"], activebackground=COL["bg"],
                       selectcolor=COL["bg"], fg=COL["text"], activeforeground=COL["text"], highlightthickness=0, anchor="w", font=FONT).pack(anchor="w")
        ctl["next"] = "Готово"
        ctl["on_show"] = self._render_finish

    def _render_finish(self):
        tk, _ = self._mk()
        for w in self.fin_lines.winfo_children():
            w.destroy()
        res = self.finish if hasattr(self, "finish") else None
        if not res:
            return
        self.fin_title.configure(text="Готово — Clone Code установлен", fg=COL["ok"])
        p = self.plan
        rows = [
            ("Мозг", models.MODEL_BY_ID[p["brain"]]["name"]),
            ("Быстрая", models.MODEL_BY_ID[p["fast"]]["name"] if p["fast"] else "—"),
            ("Модели", ", ".join(core.model_names(p["models"]))),
            ("Функции", " · ".join(core.FEATURE_BY_ID[k]["name"].split(" — ")[0] for k in ("agent", "vision", "image", "video", "voice", "telegram") if k in p["features"])),
            ("Программа", p["install_dir"]),
            ("Модели, папка", p["models_dir"] if not p["comfy_existing"] else "%s · ComfyUI: %s" % (p["models_dir"], p["comfy_dir"])),
            ("Данные", p["data_dir"]),
            ("Скачано", "%s за %s%s" % (tasks.fmt_gb(res["downloaded_gb"] * tasks.GB), tasks.fmt_eta(res["seconds"]),
                                   (", пропущено уже готового: %d" % res["skipped"]) if res["skipped"] else "")),
        ]
        for n, (k, v) in enumerate(rows):
            self._label(self.fin_lines, k, COL["muted"], bg=COL["card"]).grid(row=n, column=0, sticky="nw", padx=(0, 16), pady=4)
            self._label(self.fin_lines, v, COL["text"], bg=COL["card"], wraplength=640, justify="left").grid(row=n, column=1, sticky="w", pady=4)
        tips = []
        if "telegram" in p["features"] and not p.get("tg_token"):
            tips.append("Telegram: вставьте токен бота (у @BotFather) в config.json → telegram_token, затем запустите «Clone Code Telegram».")
        if "telegram" in p["features"] and p.get("tg_token"):
            tips.append("Telegram: первым сообщением боту вы становитесь его владельцем.")
        if p["custom"]:
            tips.append("Дополнительно установленные языковые модели появятся в меню моделей (пилюля возле кнопки отправки).")
        if len(p["models"]) < len(models.MODELS):
            tips.append("Недостающие модели можно добавить позже — снова запустите установщик, докачается только новое.")
        for w in res["warnings"]:
            tips.append(w)
        if tips:
            self._label(self.fin_lines, "", bg=COL["card"]).grid(row=len(rows), column=0, columnspan=2, pady=(8, 0))
            for i, t in enumerate(tips):
                self._label(self.fin_lines, "• " + t, COL["warn"], bg=COL["card"], wraplength=760, justify="left").grid(row=len(rows) + 1 + i, column=0, columnspan=2, sticky="w", pady=2)

    # ---------------------------------------------------------- навигация
    def show(self, i):
        self.idx = i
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
            b.pack(side="left", padx=(24, 4), before=self.btn_back)
            self._footer_extra.append(b)
        self.btn_back.configure(state="normal" if i not in (IDX_WELCOME, IDX_INST, IDX_FIN) else "disabled")
        self.btn_next.configure(text=pg.get("next") or "Далее ▶", state="normal")
        if i == IDX_INST:
            self.retry = False
        if pg.get("on_show"):
            pg["on_show"]()

    def go(self, i):
        if i < 0 or i >= len(self.pages):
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
                self.retry = False
                self._start_install()
            else:
                self.cancel_install()
            return
        ok, why = (pg.get("can_next") or (lambda: (True, "")))()
        if not ok:
            self.hint.configure(text=why, fg=COL["danger"])
            return
        if i == IDX_SEL:
            self.plan = self._rebuild()
            if not self.plan:
                self.hint.configure(text="не удалось составить план установки", fg=COL["danger"])
                return
        self.hint.configure(text="")
        self.show(i + 1)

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
            self.go(IDX_SEL)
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
                if kind == "hw":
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
                    self._log("warn", "Остановлено пользователем. Уже скачанное сохранено — нажмите «Повторить», чтобы продолжить.")
                    self.pb_step.configure(value=0)
                    self.btn_next.configure(text="Повторить", state="normal")
                elif kind == "error":
                    self.installing = False
                    self.retry = True
                    text = ev[1]
                    page = ev[2] if len(ev) > 2 else ""
                    self._log("err", "ОШИБКА: " + text)
                    if isinstance(page, str) and page.startswith("http"):
                        self._log("warn", "Откройте страницу модели, войдите и примите лицензию, затем нажмите «Повторить»: " + page)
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
                    self.btn_next.configure(text="Повторить", state="normal")
                    self.hint.configure(text="Установка прервалась из-за ошибки. Нажмите «Повторить» — докачается с места остановки.", fg=COL["danger"])
        except queue.Empty:
            pass
        except Exception:
            pass
        self.root.after(100, self._poll)


def run_gui():
    import tkinter as tk
    root = tk.Tk()
    SetupApp(root)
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
    return run_gui()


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
