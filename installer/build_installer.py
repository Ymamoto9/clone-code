# -*- coding: utf-8 -*-
"""Собрать установщик в один exe:  python installer/build_installer.py [--version 4.1.0]

Что делает:
  1. payload/ — чистая копия файлов приложения (только отслеживаемые git файлы по списку из core.py),
     чтобы в exe не попали config.json, модели и личное;
  2. .build-venv/ — отдельное окружение с PyInstaller (не трогает .venv приложения);
  3. dist/CloneCode-Setup-<версия>-x64.exe (+ .sha256) — окно без консоли, внутри payload,
     catalog.json, 7zr.exe и иконка.

После сборки проверьте:  dist\\CloneCode-Setup-x.exe --selftest --log selftest.log
"""
import hashlib
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import catalog  # noqa: E402
import core  # noqa: E402

PYINSTALLER = "pyinstaller==6.20.0"       # закреплённая версия сборщика
# Сборщик живёт в своём окружении на Python 3.12 (Tk 8.6): в Python 3.14 (сборка uv) стоит Tk 9.0,
# чьи скрипты библиотеки лежат внутри zipfs-образа dll — PyInstaller 6.20 их не собирает, и exe
# падает на старте «Tcl data directory ... not found». Само приложение это не касается: его
# установщик ставит Python 3.14 (catalog.PYTHON_VERSION).
BUILD_PYTHON = "3.12"


def sh(cmd, cwd=None, env=None):
    print(">", " ".join(cmd))
    r = subprocess.run(cmd, cwd=cwd, env=env)
    if r.returncode != 0:
        sys.exit("команда вернула %d: %s" % (r.returncode, cmd[0]))


def find_uv():
    from shutil import which
    uv = which("uv")
    if not uv:
        sys.exit("нужен uv (https://docs.astral.sh/uv/) — им ставится Python и PyInstaller для сборки")
    return uv


def build_payload(version):
    """Только то, что войдёт в установку: отслеживаемые git файлы по списку PAYLOAD_*."""
    dst = os.path.join(HERE, "payload")
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    r = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True, encoding="utf-8")
    tracked = set(r.stdout.splitlines()) if r.returncode == 0 and r.stdout.strip() else None   # без коммита — берём списки
    files = []
    for f in core.PAYLOAD_FILES + core.PAYLOAD_VENDOR:
        files.append(f)
    for d in core.PAYLOAD_DIRS:
        for dp, dn, fn in os.walk(os.path.join(REPO, d)):
            dn[:] = [x for x in dn if x != "__pycache__"]
            for f in fn:
                if f.endswith((".pyc", ".part")):
                    continue
                rel = os.path.relpath(os.path.join(dp, f), REPO).replace("\\", "/")
                files.append(rel)
    n = 0
    for rel in sorted(set(files)):
        if tracked is not None and rel not in tracked:
            print("  пропущен (не в git): %s" % rel)
            continue
        src = os.path.join(REPO, rel)
        if not os.path.isfile(src):
            print("  нет файла: %s" % rel)
            continue
        out = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(src, out)
        n += 1
    bad = [f for f in ("config.json",) if os.path.exists(os.path.join(dst, f))]
    if bad:
        sys.exit("в payload попали личные файлы: %s" % bad)
    print("payload: %d файлов -> %s" % (n, dst))
    return dst


def main():
    version = catalog.APP_VERSION
    args = sys.argv[1:]
    if "--version" in args:
        version = args[args.index("--version") + 1]
        if catalog.APP_VERSION != version:
            sys.exit("--version должен совпадать с catalog.APP_VERSION (%s) — исправь catalog.py" % catalog.APP_VERSION)
    uv = find_uv()
    payload = build_payload(version)
    venv = os.path.join(HERE, ".build-venv")
    py = os.path.join(venv, "Scripts", "python.exe")
    if not os.path.isfile(py):
        sh([uv, "venv", "--python", BUILD_PYTHON, venv])
    sh([uv, "pip", "install", "--python", py, PYINSTALLER])
    name = "CloneCode-Setup-%s-x64" % version
    for d in ("build", "dist"):
        shutil.rmtree(os.path.join(HERE, d), ignore_errors=True)
    sep = ";" if os.name == "nt" else ":"
    cmd = [py, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
           "--name", name, "--icon", os.path.join(REPO, "icon.ico"),
           "--paths", REPO, "--hidden-import", "klod.hardware",     # чтобы stdlib-импорты klod/hardware.py попали в exe
           "--add-data", payload + sep + "payload",
           "--add-data", os.path.join(HERE, "catalog.json") + sep + ".",
           "--add-data", os.path.join(HERE, "facts.json") + sep + ".",
           "--add-data", os.path.join(HERE, "bin") + sep + "bin",
           "--add-data", os.path.join(REPO, "icon.png") + sep + ".",
           "--distpath", os.path.join(HERE, "dist"), "--workpath", os.path.join(HERE, "build"),
           "--specpath", os.path.join(HERE, "build"),
           "--version-file", make_version_file(version),
           os.path.join(HERE, "installer.py")]
    sh(cmd, cwd=HERE, env=dict(os.environ, PYTHONUTF8="1"))
    exe = os.path.join(HERE, "dist", name + ".exe")
    h = hashlib.sha256(open(exe, "rb").read()).hexdigest()
    with open(exe + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write("%s *%s\n" % (h, os.path.basename(exe)))
    shutil.copy2(os.path.join(REPO, "LICENSE"), os.path.join(HERE, "dist", "LICENSE.txt"))
    print("ГОТОВО: %s (%.1f МБ)  sha256 %s" % (exe, os.path.getsize(exe) / 1024.0 ** 2, h[:16]))
    return 0


def make_version_file(version):
    """Ресурс версии Windows (свойства файла exe): название, версия, автор."""
    parts = (version.split(".") + ["0", "0", "0"])[:4]
    v = ",".join(parts)
    text = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=(%s), prodvers=(%s), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'Clone Code'),
        StringStruct('FileDescription', 'Clone Code setup'),
        StringStruct('FileVersion', '%s'),
        StringStruct('InternalName', 'CloneCode-Setup'),
        StringStruct('LegalCopyright', 'MIT License'),
        StringStruct('OriginalFilename', 'CloneCode-Setup.exe'),
        StringStruct('ProductName', 'Clone Code'),
        StringStruct('ProductVersion', '%s')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""" % (v, v, version, version)
    path = os.path.join(HERE, "build", "version.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)
    return path


if __name__ == "__main__":
    sys.exit(main())
