# -*- coding: utf-8 -*-
"""Исполнение плана установки: файлы -> Python -> config.json -> ярлыки.

Класс Installer сам ничего не рисует: о прогрессе он сообщает объекту ui с методами
    step(title, idx, total)                 — начался шаг
    item(title, size)                       — начался файл
    progress(done, total, speed, checking)  — прогресс текущего файла
    log(level, text)                        — строка журнала (info|ok|warn|err|cmd)
Повторный запуск безопасен: всё уже скачанное пропускается по размеру, недокачанное
продолжается с места обрыва (.part).
"""
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog  # noqa: E402
import core  # noqa: E402
import tasks  # noqa: E402

COMFY_PORTABLE = "ComfyUI_windows_portable"

UNINSTALL_BAT = r"""@echo off
rem Clone Code: remove shortcuts, autostart and installer tools.
rem The app folder, models and data (chats, works) are NOT deleted by this script.
setlocal
set "PS=powershell -NoProfile -ExecutionPolicy Bypass -Command"
%PS% "Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Clone Code.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'Clone Code.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'Clone Code Telegram.lnk'), (Join-Path ([Environment]::GetFolderPath('Startup')) 'CloneCode Telegram.vbs')"
rmdir /s /q "%~dp0tools" 2>nul
rmdir /s /q "%~dp0.venv" 2>nul
echo.
echo  Shortcuts, autostart, installer tools and the Python environment are removed.
echo  To remove Clone Code completely, delete this folder:
echo      %~dp0
echo  Models and data folders are listed in config.json (llama_server, brain_model, workdir).
echo.
pause
"""


def payload_dir():
    """Где лежат файлы приложения: в собранном exe — распакованный payload, из исходников — корень репозитория."""
    base = getattr(sys, "_MEIPASS", None)
    if base and os.path.isdir(os.path.join(base, "payload", "klod")):
        return os.path.join(base, "payload")
    return core.REPO


def resource(rel):
    """Файл ресурса установщика (7zr.exe, icon.png, catalog.json) — в exe или в исходниках."""
    base = getattr(sys, "_MEIPASS", None)
    cand = [os.path.join(base, rel)] if base else []
    cand.append(os.path.join(core.REPO, rel))
    for p in cand:
        if os.path.isfile(p):
            return p
    return cand[0]


class NullUI:
    def step(self, *a):
        pass

    item = step
    progress = step
    log = step


class Installer:
    def __init__(self, plan, ui=None, options=None):
        self.plan = plan
        self.ui = ui or NullUI()
        self.o = dict(shortcuts_desktop=True, shortcuts_startmenu=True, autostart=False,
                      keep_archives=False, verify_existing=False)
        self.o.update(options or {})
        self._cancel = False
        self.downloaded = 0
        self.skipped = 0
        self.files_done = 0
        self.started = time.time()
        self.stage = ""
        self.current_item = ""
        self.last_network_code = ""
        self.python_exe = ""
        self.warnings = list(plan.get("notes") or [])

    # -- обратная связь -------------------------------------------------
    def cancel(self):
        return self._cancel

    def request_cancel(self):
        self._cancel = True

    def log(self, level, text):
        if level == "warn" and "10054" in str(text):
            self.last_network_code = "WinError 10054"
        self.ui.log(level, text)

    def progress(self, done, total, speed, checking=False):
        self.ui.progress(done, total, speed, checking)

    # -- запуск ---------------------------------------------------------
    def run(self):
        steps = self.plan["steps"]
        for n, st in enumerate(steps, 1):
            if self.cancel():
                raise tasks.Cancelled()
            self.stage, self.current_item = st["id"], ""
            self.ui.step(st["title"], n, len(steps))
            getattr(self, "step_" + st["id"])(st)
        if self.cancel():
            raise tasks.Cancelled()
        return self.summary()

    def summary(self):
        p = self.plan
        return {
            "install_dir": p["install_dir"], "models_dir": p["models_dir"], "data_dir": p["data_dir"],
            "comfy_dir": p["comfy_dir"], "models": sorted(p["models"]), "features": sorted(p["features"]),
            "downloaded_gb": self.downloaded / tasks.GB,
            "skipped": self.skipped, "files_done": self.files_done, "warnings": self.warnings,
            "seconds": time.time() - self.started, "llama_backend": p["llama_backend"],
            "tg_token_set": bool(p.get("tg_token")),
        }

    # -- шаги -----------------------------------------------------------
    def fetch_items(self, ids):
        for iid in ids:
            if self.cancel():
                raise tasks.Cancelled()
            self.current_item = iid
            self.last_network_code = ""
            it = self.plan["items"][iid]
            self.ui.item(it["title"], it["size"])
            local = self.o.get("local_files", {}).get(iid)
            if local and it["kind"] == "file":
                self.log("info", "Проверяю локальную модель по SHA-256…")
                tasks.import_model(local, it["final_path"], it["size"], it["sha256"], self.progress, self.cancel)
                self.log("ok", "Модель проверена: " + it["title"])
                self.files_done += 1
                continue
            if tasks.marker_exists(it) and not (it["kind"] == "file" and self.o["verify_existing"]):
                self.log("ok", "уже установлен: %s" % it["title"])
                self.skipped += 1
                continue
            srcs = catalog.urls(it)
            token = self.plan.get("hf_token") if it["src"] == "hf" else ""
            if it["kind"] == "file":
                n, new = tasks.download(srcs, it["final_path"], token=token, log=self.log,
                                        progress=self.progress, cancel=self.cancel,
                                        verify_existing=self.o["verify_existing"])
                if new:
                    self.downloaded += n
                    self.log("ok", "готово: %s (%s)" % (os.path.basename(it["final_path"]), tasks.fmt_gb(n)))
            else:
                os.makedirs(it["dest_path"], exist_ok=True)
                if it.get("asset"):
                    fname = it["asset"]
                elif it["src"] == "ghzip":
                    fname = "%s-%s.zip" % (it["repo"].rsplit("/", 1)[-1], it["ref"][:8])
                else:
                    fname = os.path.basename(urllib.parse.urlsplit(srcs[0]["url"]).path) or (iid + ".zip")
                arc = os.path.join(it["dest_path"], "_dl_" + fname)
                n, new = tasks.download(srcs, arc, log=self.log, progress=self.progress, cancel=self.cancel)
                self.downloaded += n if new else 0
                if it["kind"] == "7z":
                    tasks.extract_7z(arc, it["dest_path"], self.sevenzip(), log=self.log, cancel=self.cancel)
                else:
                    tasks.extract_zip(arc, it["dest_path"], strip_top=it.get("strip_top"), log=self.log, cancel=self.cancel)
                if not self.o["keep_archives"]:
                    tasks.remove_file(arc)
                self.log("ok", "распаковано: %s" % it["title"])
            self.files_done += 1

    step_tools = lambda self, st: self.fetch_items(st["items"])          # noqa: E731
    step_llama = lambda self, st: self.fetch_items(st["items"])          # noqa: E731
    step_llm = lambda self, st: self.fetch_items(st["items"])            # noqa: E731
    step_vlm = lambda self, st: self.fetch_items(st["items"])            # noqa: E731
    step_models_image = lambda self, st: self.fetch_items(st["items"])   # noqa: E731
    step_models_video = lambda self, st: self.fetch_items(st["items"])   # noqa: E731

    def sevenzip(self):
        return resource(os.path.join("installer", "bin", "7zr.exe"))

    def uv_exe(self):
        return os.path.join(self.plan["install_dir"], "tools", "uv", "uv.exe")

    def step_app(self, st):
        src_root = payload_dir()
        dst = self.plan["install_dir"]
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.part")
        n = 0
        for d in core.PAYLOAD_DIRS:
            s = os.path.join(src_root, d)
            if os.path.isdir(s):
                shutil.copytree(s, os.path.join(dst, d), dirs_exist_ok=True, ignore=ignore)
                n += 1
        for f in core.PAYLOAD_FILES + core.PAYLOAD_VENDOR:
            s = os.path.join(src_root, f)
            if os.path.isfile(s):
                os.makedirs(os.path.dirname(os.path.join(dst, f)) or dst, exist_ok=True)
                shutil.copy2(s, os.path.join(dst, f))
                n += 1
        self.log("ok", "файлы Clone Code скопированы в %s" % dst)
        if not os.path.isfile(os.path.join(dst, "klod.py")):
            raise tasks.InstallError("в папке установки нет klod.py — установщик собран без payload")

    def step_config(self, st):
        p = self.plan
        cfg = core.make_config(p)
        path = os.path.join(p["install_dir"], "config.json")
        if os.path.isfile(path):                      # повторная установка: личное не трогаем
            try:
                with open(path, encoding="utf-8") as f:
                    old = json.load(f)
                shutil.copy2(path, path + ".bak-%s" % time.strftime("%Y%m%d-%H%M%S"))
                cfg = core.merge_config(old, cfg)
                self.log("info", "найден старый config.json — токены и проекты перенесены, копия рядом (.bak-…)")
            except (OSError, ValueError) as e:
                self.log("warn", "старый config.json не прочитан (%s) — записываю новый" % e)
        tasks.write_text(path, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        if "image" in p["features"]:      # папки моделей — чтобы ComfyUI видел всё и пользователю было куда класть своё
            for sub in ("checkpoints", "diffusion_models", "text_encoders", "vae", "loras"):
                os.makedirs(os.path.join(p["comfy_dir"], "ComfyUI", "models", sub), exist_ok=True)
        for d in (cfg["workdir"], os.path.join(cfg["workdir"], "skills"), os.path.join(cfg["workdir"], "sessions"),
                  os.path.join(cfg["workdir"], "downloads"), os.path.join(cfg["workdir"], "cron"),
                  os.path.join(cfg["workdir"], "cron", "results")):
            os.makedirs(d, exist_ok=True)
        self.log("ok", "config.json записан (модели: %s; функции: %s)" % (
            core.model_names(p["models"]), ", ".join(sorted(p["features"]))))

    def step_python(self, st):
        self.python_exe = tasks.setup_python(self.uv_exe(), self.plan["install_dir"], log=self.log, cancel=self.cancel)
        self.log("ok", "Python и зависимости готовы: %s" % self.python_exe)

    def step_comfy(self, st):
        self.fetch_items(st["items"])
        if not self.plan["comfy_existing"]:
            root = os.path.join(self.plan["models_dir"], "ComfyUI")
            exp = os.path.join(root, COMFY_PORTABLE)
            if not os.path.isdir(exp) and os.path.isfile(os.path.join(root, "ComfyUI", "main.py")):
                # архив без корневой папки portable — раскладываем как у официального portable
                os.makedirs(exp)
                for n in os.listdir(root):
                    if n not in (COMFY_PORTABLE,) and not n.startswith("_dl_"):
                        os.replace(os.path.join(root, n), os.path.join(exp, n))
            if not os.path.isfile(os.path.join(exp, "ComfyUI", "main.py")):
                raise tasks.InstallError("ComfyUI распакован не так, как ожидалось: нет %s" % os.path.join(exp, "ComfyUI", "main.py"))

    def step_nodes(self, st):
        self.fetch_items(st["items"])
        comfy_py = os.path.join(self.plan["comfy_dir"], "python_embeded", "python.exe")
        for iid in st["items"]:
            self.current_item = iid
            it = self.plan["items"][iid]
            if not it.get("pip_requirements"):
                continue
            req = os.path.join(it["dest_path"], "requirements.txt")
            if not os.path.isfile(req) or not os.path.isfile(comfy_py):
                continue
            self.log("info", "Ставлю зависимости нод в Python ComfyUI (%s)…" % os.path.basename(it["dest_path"]))
            rc, out = tasks.run_cmd([comfy_py, "-m", "pip", "install", "-r", req], cwd=it["dest_path"],
                                    env=tasks.child_env(), log=self.log, cancel=self.cancel)
            if rc != 0:
                raise tasks.InstallError("не поставились зависимости нод ComfyUI (код %d): %s" % (rc, " | ".join(out[-3:])[:400]))

    def step_shortcuts(self, st):
        p = self.plan
        inst = p["install_dir"]
        f = tasks.shell_folders()
        ico = os.path.join(inst, "icon.ico")
        # Проводник кэширует значок по пути даже после замены содержимого.
        if (self.o["shortcuts_desktop"] or self.o["shortcuts_startmenu"]) and os.path.isfile(ico):
            with open(ico, "rb") as src:
                digest = hashlib.sha256(src.read()).hexdigest()[:12]
            versioned = os.path.join(inst, "CloneCode-" + digest + ".ico")
            if not os.path.isfile(versioned):
                shutil.copyfile(ico, versioned)
            ico = versioned
        pyw = os.path.join(inst, ".venv", "Scripts", "pythonw.exe")
        klod = os.path.join(inst, "klod.py")
        tg = "telegram" in p["features"]
        made = []
        if self.o["shortcuts_desktop"]:
            lnk = os.path.join(f["desktop"], "Clone Code.lnk")
            tasks.make_shortcut(lnk, pyw, '"%s" app' % klod, inst, ico, "Clone Code — локальный агент и творческая студия")
            made.append(lnk)
        if self.o["shortcuts_startmenu"]:
            lnk = os.path.join(f["programs"], "Clone Code.lnk")
            tasks.make_shortcut(lnk, pyw, '"%s" app' % klod, inst, ico, "Clone Code — локальный агент и творческая студия")
            made.append(lnk)
            if tg:
                lnk = os.path.join(f["programs"], "Clone Code Telegram.lnk")
                tasks.make_shortcut(lnk, pyw, '"%s" telegram' % klod, inst, os.path.join(inst, "icon_tg.ico"), "Clone Code — Telegram-бот")
                made.append(lnk)
            elif "agent" in p["features"]:
                tasks.remove_file(os.path.join(f["programs"], "Clone Code Telegram.lnk"))
        vbs = os.path.join(f["startup"], "CloneCode Telegram.vbs")
        if tg and self.o["autostart"]:
            tasks.write_text(vbs, tasks.AUTOSTART_VBS % (pyw, klod), crlf=True)
            made.append(vbs)
        elif "agent" in p["features"]:
            tasks.remove_file(vbs)
        tasks.write_text(os.path.join(inst, "Uninstall Clone Code.bat"), UNINSTALL_BAT, crlf=True)
        self.log("ok", "ярлыки: %d шт. (+ Uninstall Clone Code.bat в папке установки)" % len(made))
        self.made = made

    def launch(self):
        inst = self.plan["install_dir"]
        pyw = os.path.join(inst, ".venv", "Scripts", "pythonw.exe")
        if os.path.isfile(pyw):
            tasks.run_hidden([pyw, os.path.join(inst, "klod.py"), "app"], cwd=inst)
