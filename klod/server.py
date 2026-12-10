# -*- coding: utf-8 -*-
"""Управление llama-server: мозг (порт brain_port) и VLM-зрение (порт vlm_port)."""
import atexit, os, subprocess, time, urllib.request, urllib.error
from .config import cfg

_procs = {}
last_use = time.time()   # отметка последней активности моделей (для сторожа простоя)

def touch():
    """Зафиксировать активность: сбрасывает таймер простоя моделей."""
    global last_use
    last_use = time.time()

def _alive(port):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2)
        return True
    except Exception:
        return False

def _wait_alive(key, port, timeout, step, what, abort_check=None):
    """Ждём, пока сервер поднимется. abort_check() -> True (пользователь нажал Стоп) —
    builtin TimeoutError, чтобы вызывающий не ждал загрузки 20-ГБ модели до конца."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _alive(port):
            return True
        p = _procs.get(key)
        if p is not None and p.poll() is not None:
            raise RuntimeError("llama-server упал при старте, лог: workdir/%s_server.log" % key)
        if abort_check is not None:
            try:
                stop = bool(abort_check())
            except Exception:
                stop = False
            if stop:
                raise TimeoutError("%s: остановлено во время загрузки модели" % what)
        time.sleep(step)
    raise TimeoutError("%s не поднялся за %s c" % (what, timeout))

def start_brain(wait=True, timeout=600, abort_check=None):
    """Запускает llama-server с мозгом, если ещё не запущен. abort_check — callable,
    True у него означает «пользователь нажал Стоп»: ожидание загрузки обрывается."""
    touch()
    port = cfg("brain_port")
    if _alive(port):
        return True
    exe = cfg("llama_server")
    args = [
        exe,
        "-m", cfg("brain_model"),
        "--host", "127.0.0.1", "--port", str(port),
        "-ngl", str(cfg("ngl")),
    ] + (["--cpu-moe"] if cfg("brain_cpu_moe", True) else []) + [
        # brain_cpu_moe=True (сэтап «Стандарт»): эксперты MoE живут в ОЗУ и считаются на CPU —
        # 20-ГБ мозг работает на 8-ГБ карте. False — только когда весь мозг влезает в VRAM.
        "-c", str(cfg("n_ctx")),
        # проверено на 8GB: fa + q8 KV + 1 слот + мелкий батч — буферы вдвое меньше,
        # иначе мозг падает по VRAM при поднятой fast-модели
        "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0",
        "-np", "1", "-b", "512", "-ub", "512",
        "--jinja",
        "--reasoning-format", "deepseek",
    ]
    logf = open(os.path.join(cfg("workdir"), "brain_server.log"), "ab")
    _procs["brain"] = subprocess.Popen(args, stdout=logf, stderr=subprocess.STDOUT)
    if not wait:
        return True
    return _wait_alive("brain", port, timeout, 3, "llama-server", abort_check)

def start_vlm(timeout=300):
    """Запускает VLM (зрение) на CPU — не конфликтует с мозгом по VRAM."""
    touch()
    port = cfg("vlm_port")
    if _alive(port):
        return True
    args = [
        cfg("llama_server"),
        "-m", cfg("vlm_model"),
        "--mmproj", cfg("vlm_mmproj"),
        "--host", "127.0.0.1", "--port", str(port),
        "-ngl", "0", "-c", "8192",
    ]
    logf = open(os.path.join(cfg("workdir"), "vlm_server.log"), "ab")
    _procs["vlm"] = subprocess.Popen(args, stdout=logf, stderr=subprocess.STDOUT)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _alive(port):
            return True
        if _procs["vlm"].poll() is not None:
            raise RuntimeError("VLM llama-server упал, лог: workdir/vlm_server.log")
        time.sleep(3)
    raise TimeoutError("VLM не поднялся")

def start_fast(timeout=300, abort_check=None):
    """Лёгкая быстрая модель (простые вопросы/подзадачи) — целиком в VRAM.
    abort_check — как в start_brain (Стоп во время загрузки)."""
    touch()
    port = cfg("fast_port")
    if not cfg("fast_model"):
        return False
    if _alive(port):
        return True
    args = [
        cfg("llama_server"),
        "-m", cfg("fast_model"),
        "--host", "127.0.0.1", "--port", str(port),
        "-ngl", "999",
        "-c", str(cfg("fast_ctx", 8192)),
        "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0",
        "--jinja",
        "--reasoning-format", "deepseek",
    ]
    logf = open(os.path.join(cfg("workdir"), "fast_server.log"), "ab")
    _procs["fast"] = subprocess.Popen(args, stdout=logf, stderr=subprocess.STDOUT)
    return _wait_alive("fast", port, timeout, 2, "fast-модель", abort_check)

def start_custom(name, timeout=900, abort_check=None):
    """Пользовательская модель из config custom_models (порт 8903).

    Флаги как у мозга: -ngl 999 --cpu-moe — работает и для dense-моделей,
    влезающих в VRAM целиком, и для MoE (эксперты уедут в RAM).
    abort_check — как в start_brain (Стоп во время загрузки)."""
    touch()
    path = (cfg("custom_models", {}) or {}).get(name)
    if not path or not os.path.isfile(path):
        raise RuntimeError("нет своей модели «%s» (файл: %s)" % (name, path))
    port = cfg("custom_port", 8903)
    if _alive(port):
        return True
    args = [
        cfg("llama_server"),
        "-m", path,
        "--host", "127.0.0.1", "--port", str(port),
        "-ngl", "999", "--cpu-moe",
        "-c", "8192",
        "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0",
        "-np", "1", "-b", "512", "-ub", "512",
        "--jinja",
        "--reasoning-format", "deepseek",
    ]
    logf = open(os.path.join(cfg("workdir"), "custom_server.log"), "ab")
    _procs["custom"] = subprocess.Popen(args, stdout=logf, stderr=subprocess.STDOUT)
    return _wait_alive("custom", port, timeout, 3, "модель «%s»" % name, abort_check)

def stop_custom():
    """Убить llama-server своей модели (порт custom_port) — при смене одной custom на другую."""
    p = _procs.get("custom")
    if p and p.poll() is None:
        try:
            _kill_tree(p.pid)
        except Exception:
            pass
        try:
            p.wait(10)
        except Exception:
            p.kill()
    _procs.pop("custom", None)
    for pid in _pids_on_port(cfg("custom_port", 8903)):
        try:
            _kill_tree(pid)
        except Exception:
            pass

def stop_vlm():
    p = _procs.get("vlm")
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
    _procs.pop("vlm", None)

def stop_fast():
    """Убить fast llama-server (освободить VRAM под генерацию). True — если он был жив.
    Поднимется лениво при следующем коротком вопросе (ensure_fast в webui)."""
    return _stop_server("fast", cfg("fast_port"))

def stop_brain():
    """Убить мозг (нужно, чтобы 20-ГБ модель освободила RAM/VRAM под видео Wan 2.2 на 8-ГБ карте).
    True — если он был жив. История агента живёт в Python — сервер поднимется лениво при следующем запросе."""
    return _stop_server("brain", cfg("brain_port"))

def _stop_server(key, port):
    alive = _alive(port)
    p = _procs.get(key)
    if p and p.poll() is None:
        try:
            _kill_tree(p.pid)
        except Exception:
            pass
        try:
            p.wait(10)
        except Exception:
            p.kill()
    _procs.pop(key, None)
    for pid in _pids_on_port(port):
        try:
            _kill_tree(pid)
        except Exception:
            pass
    return alive

def _pids_on_port(port):
    """PID всех процессов, слушающих порт (кроме нас самих)."""
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                             capture_output=True, timeout=15).stdout
    except Exception:
        return []
    pids = set()
    for line in (out or b"").decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{port}"):
            try:
                pids.add(int(parts[4]))
            except ValueError:
                pass
    return [p for p in pids if p != os.getpid()]

def _kill_tree(pid):
    """Убить процесс со всеми детьми (llama-server может плодить воркеры)."""
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                   capture_output=True, timeout=15)

OWNS_MODELS = False   # True у webui/tui/telegram: при выходе убить ВСЕ модели (и осиротевшие). У тестов/разовых CLI — только свои.

def kill_all(everything=None):
    """Убить локальные модели: запущенные этим процессом — всегда; осиротевшие от прошлых
    запусков (по портам brain/vlm/fast/custom) — только если everything=True (по умолчанию —
    флаг OWNS_MODELS, его ставят webui/tui/telegram). Тест или разовый CLI, импортировавший
    server, при выходе не должен убивать мозг работающего интерфейса."""
    if everything is None:
        everything = OWNS_MODELS
    for p in list(_procs.values()):
        if p.poll() is None:
            try:
                _kill_tree(p.pid)
            except Exception:
                pass
            p.wait(timeout=10)
    _procs.clear()
    if not everything:
        return
    for key in ("brain", "vlm", "fast", "custom"):
        port = cfg({"brain": "brain_port", "vlm": "vlm_port",
                    "fast": "fast_port", "custom": "custom_port"}.get(key), 8903 if key == "custom" else None)
        if not port:
            continue
        for pid in _pids_on_port(port):
            try:
                _kill_tree(pid)
            except Exception:
                pass

@atexit.register
def _cleanup():
    try:
        kill_all()
    except Exception:
        pass
