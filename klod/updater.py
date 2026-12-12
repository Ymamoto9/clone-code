# -*- coding: utf-8 -*-
"""Проверка версии на GitHub и безопасное обновление исходников из main."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

REPO = "Ymamoto9/clone-code"
RELEASE = "https://api.github.com/repos/%s/releases/latest" % REPO
ZIP_URL = "https://codeload.github.com/%s/zip/refs/tags/v" % REPO
PAGE_URL = "https://github.com/%s/releases/latest" % REPO
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = threading.RLock()
CACHE = {"at": 0.0, "data": None}
STATE = {"status": "idle", "pct": 0, "error": "", "started": 0.0}


def _version_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        m = re.search(r'^APP_VERSION\s*=\s*["\']([0-9][0-9A-Za-z.\-]*)["\']', text, re.M)
        return m.group(1) if m else "0.0.0"
    except OSError:
        return "0.0.0"


def current_version():
    return _version_text(os.path.join(ROOT, "installer", "catalog.py"))


def _version_key(value):
    return tuple(int(x) for x in re.findall(r"\d+", value or "0")[:4])


def _request(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "CloneCode-updater", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check(force=False):
    with LOCK:
        if not force and CACHE["data"] and time.time() - CACHE["at"] < (6 * 3600 if CACHE["data"].get("ok") else 60):
            return dict(CACHE["data"], update=progress())
    current = current_version()
    base = {"ok": True, "current": current, "latest": current, "available": False,
            "page": PAGE_URL, "checked_at": time.time(), "error": ""}
    try:
        try:
            release = json.loads(_request(RELEASE, timeout=8))
        except (OSError, ValueError):
            # Ограничение запросов API часто общее для нескольких абонентов.
            with urllib.request.urlopen(PAGE_URL, timeout=10) as page:
                release = {"tag_name": page.url.rsplit("/", 1)[-1]}
        m = re.fullmatch(r"v(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if not m or release.get("draft") or release.get("prerelease"):
            raise ValueError("Нет опубликованной версии Clone Code")
        latest = m.group(1)
        base.update(latest=latest, available=_version_key(latest) > _version_key(current),
                    newer_local=_version_key(current) > _version_key(latest))
    except Exception as e:
        base.update(ok=False, error="Не удалось проверить GitHub: %s" % e)
    with LOCK:
        CACHE.update(at=time.time(), data=base)
    return dict(base, update=progress())


def progress():
    with LOCK:
        return dict(STATE)


def _download(version):
    req = urllib.request.Request(ZIP_URL + version, headers={"User-Agent": "CloneCode-updater"})
    with urllib.request.urlopen(req, timeout=60) as r:
        total = int(r.headers.get("Content-Length") or 0)
        chunks, got = [], 0
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            got += len(chunk)
            if got > 300 * 2 ** 20:
                raise ValueError("архив обновления больше 300 МБ")
            chunks.append(chunk)
            with LOCK:
                STATE["pct"] = min(95, int(got * 100 / total)) if total else 5
    data = b"".join(chunks)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if not names or any(n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/") for n in names):
            raise ValueError("небезопасные пути в архиве")
        top = names[0].split("/", 1)[0]
        required = top + "/klod.py"
        if required not in names or top + "/klod/webui.py" not in names:
            raise ValueError("это не архив Clone Code")
        stage = tempfile.mkdtemp(prefix="clone-code-update-")
        z.extractall(stage)
    return os.path.join(stage, top), data


def _helper_text(source, backup, log_path):
    files = ["klod.py", "CloneCode.bat", "CloneCode Telegram.bat", "requirements.txt", "README.md", "LICENSE",
             "CHANGELOG.md", "config.example.json", "icon.ico", "icon.png", "icon_tg.ico", "icon_tg.png",
             "make_icon.py", "make_icon_tg.py", "make_blot.py"]
    dirs = ["klod", "web", "installer", "autostart", "vendor"]
    return """import os, shutil, subprocess, sys, time, traceback
root = %r
source = %r
backup = %r
files = %r
dirs = %r
log_path = %r
log = open(log_path, 'w', encoding='utf-8')
try:
    time.sleep(3)
    os.makedirs(backup, exist_ok=True)
    for name in dirs:
        old = os.path.join(root, name)
        if os.path.isdir(old):
            shutil.copytree(old, os.path.join(backup, name), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('__pycache__', 'build', 'dist', '.build-venv', 'payload'))
    for name in files:
        old = os.path.join(root, name)
        if os.path.isfile(old):
            os.makedirs(os.path.dirname(os.path.join(backup, name)), exist_ok=True)
            shutil.copy2(old, os.path.join(backup, name))
    for name in dirs:
        src = os.path.join(source, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(root, name), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('__pycache__', 'build', 'dist', '.build-venv', 'payload'))
    for name in files:
        src = os.path.join(source, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(root, name))
    pyw = os.path.join(root, '.venv', 'Scripts', 'pythonw.exe')
    py = os.path.join(root, '.venv', 'Scripts', 'python.exe')
    req = os.path.join(root, 'requirements.txt')
    if os.path.isfile(py) and os.path.isfile(req):
        subprocess.run([py, '-m', 'pip', 'install', '-r', req], stdout=log, stderr=subprocess.STDOUT,
                       creationflags=0x08000000 if os.name == 'nt' else 0)
    log.write('UPDATE_OK\\n'); log.flush()
    if os.path.isfile(pyw):
        subprocess.Popen([pyw, os.path.join(root, 'klod.py'), 'app'], cwd=root,
                         creationflags=0x00000008 if os.name == 'nt' else 0)
except Exception:
    log.write(traceback.format_exc()); log.flush()
finally:
    log.close()
""" % (ROOT, source, backup, files, dirs, log_path)


def _start_update():
    with LOCK:
        if STATE["status"] == "downloading":
            return
        STATE.update(status="downloading", pct=0, error="", started=time.time())
    def work():
        try:
            info = check(force=True)
            if not info.get("available"):
                raise ValueError("GitHub уже не содержит более новой версии")
            source, _data = _download(info["latest"])
            if _version_text(os.path.join(source, "installer", "catalog.py")) != info["latest"]:
                raise ValueError("Версия архива не совпадает с релизом")
            folder = tempfile.mkdtemp(prefix="clone-code-updater-")
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = os.path.join(folder, "backup-" + stamp)
            log_path = os.path.join(folder, "update.log")
            helper = os.path.join(folder, "apply_update.py")
            with open(helper, "w", encoding="utf-8") as f:
                f.write(_helper_text(source, backup, log_path))
            flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
            with open(log_path, "a", encoding="utf-8") as log:
                subprocess.Popen([sys.executable, helper], cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                                 creationflags=flags, close_fds=True)
            with LOCK:
                STATE.update(status="ready", pct=100, backup=backup, log=log_path)
            threading.Thread(target=_close_app, daemon=True).start()
        except Exception as e:
            with LOCK:
                STATE.update(status="error", error=str(e))
    threading.Thread(target=work, daemon=True, name="clone-code-update").start()


def _close_app():
    time.sleep(1)
    try:
        import webview
        wins = [w for w in getattr(webview, "windows", []) if w]
        if wins:
            wins[0].destroy()
            return
    except Exception:
        pass
    os._exit(0)


def start():
    info = check()
    if not info.get("available"):
        return {"ok": False, "msg": "Новой версии на GitHub нет."}
    _start_update()
    return {"ok": True, "msg": "Скачиваю обновление…"}


def handle_get(h, path):
    if path != "/api/update/status":
        return None
    return h._json(check(force=getattr(h, "path", "").endswith("?refresh=1")))


def handle_post(h, path):
    if path != "/api/update/start":
        return None
    return h._json(start())
