# -*- coding: utf-8 -*-
"""Ярлыки и автозапуск Clone Code (Windows).

    python klod.py autostart       — Telegram-бот в автозагрузку (скрытый .vbs в папке Startup)
    python klod.py autostart-off   — убрать из автозагрузки
    python klod.py uninstall       — убрать ярлыки, автозагрузку, .venv и tools
                                     (программа, модели и данные не удаляются — только сообщаются пути)

То же самое делает установщик (installer/install.py) — здесь команды для тех, кто ставил
из исходников или хочет управлять ярлыками вручную.
"""
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

VBS = (
    "' Clone Code Telegram — скрытый автозапуск при входе в Windows.\n"
    "' Бот слушает Telegram; языковые модели поднимаются лениво при первой задаче\n"
    "' и выгружаются после простоя (idle_kill_minutes в config.json).\n"
    "Set sh = CreateObject(\"WScript.Shell\")\n"
    "sh.Run \"\"\"%s\"\"\" \"\"\"%s\"\"\" telegram\", 0, False\n"
)

_PS_FOLDERS = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "[Environment]::GetFolderPath('Desktop');"
    "[Environment]::GetFolderPath('Programs');"
    "[Environment]::GetFolderPath('Startup')"
)


def shell_folders():
    """{desktop, programs, startup} — реальные папки пользователя (рабочий стол может быть перенесён)."""
    home = os.path.expanduser("~")
    appdata = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
    out = {"desktop": os.path.join(home, "Desktop"),
           "programs": os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
           "startup": os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")}
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_FOLDERS],
                           capture_output=True, timeout=30, creationflags=NO_WINDOW)
        lines = [l.strip() for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]
        if r.returncode == 0 and len(lines) >= 3:
            out = {"desktop": lines[0], "programs": lines[1], "startup": lines[2]}
    except Exception:
        pass
    return out


def vbs_path():
    return os.path.join(shell_folders()["startup"], "CloneCode Telegram.vbs")


def install():
    pyw = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    if not os.path.isfile(pyw):
        return "Нет %s — сначала запусти установщик (CloneCode-Setup.exe)." % pyw
    path = vbs_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(VBS % (pyw, os.path.join(ROOT, "klod.py")))
    return "Автозапуск Telegram-бота включён: %s" % path


def remove():
    try:
        os.remove(vbs_path())
        return "Автозапуск Telegram-бота выключен."
    except OSError:
        return "Автозапуск Telegram-бота не был включён."


def uninstall():
    f = shell_folders()
    notes = [remove()]
    for p in (os.path.join(f["desktop"], "Clone Code.lnk"), os.path.join(f["programs"], "Clone Code.lnk"),
              os.path.join(f["programs"], "Clone Code Telegram.lnk")):
        try:
            os.remove(p)
            notes.append("Удалён ярлык %s" % p)
        except OSError:
            pass
    for d in (".venv", "tools"):
        p = os.path.join(ROOT, d)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
            notes.append("Удалена папка %s" % p)
    notes.append("Модели и данные (диалоги, работы) не тронуты — их пути записаны в config.json: "
                 "llama_server, brain_model, comfy_dir, workdir.")
    notes.append("Чтобы убрать Clone Code полностью, удали папку программы: %s" % ROOT)
    return "\n".join(notes)
