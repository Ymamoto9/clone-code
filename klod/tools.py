# -*- coding: utf-8 -*-
"""Инструменты агента: файлы, команды, ComfyUI (картинки/видео), VLM-зрение."""
import ast, base64, contextlib, fnmatch, glob, hashlib, html as html_mod, json, os, random, re, shutil, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request
from .config import cfg, features as _features
from . import server as srv
from . import projects
from . import history as hist
from . import cron as cron_mod

# ---------- схема инструментов (OpenAI tools format) ----------

TOOL_SPECS = [
    {"type": "function", "function": {
        "name": "ask_user",
        "description": "Задать пользователю уточняющий вопрос. ВСЕГДА используй его, когда требования неоднозначны, и перед большой задачей (нужные параметры, стиль, количество вариантов). Можно несколько вопросов за вызов (questions, до 4) — зададутся по очереди.",
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string", "description": "Вопрос пользователю"},
            "options": {"type": "array", "items": {"type": "string"},
                        "description": "Варианты ответа на выбор (до 6). Пользователь может ответить и своим текстом."},
            "questions": {"type": "array",
                          "items": {"type": "object", "properties": {
                              "question": {"type": "string", "description": "Текст вопроса"},
                              "options": {"type": "array", "items": {"type": "string"}, "description": "Варианты (до 6)"}},
                              "required": ["question"]},
                          "description": "Несколько вопросов за один вызов (до 4), каждый со своими вариантами. Если задано — question/options игнорируются."}}},
    }},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Прочитать часть текстового файла с номерами строк. offset — с какой строки (1-based; отрицательный = с конца, напр. -100 — последние 100 строк), limit — сколько строк (по умолчанию 500). Большие файлы читай частями.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "offset": {"type": "integer", "description": "Номер первой строки (по умолчанию 1); отрицательный — отступ от конца файла"},
            "limit": {"type": "integer", "description": "Сколько строк (по умолчанию 500, максимум 2000)"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Создать/перезаписать файл целиком. Для правки куска читай файл и пиши новую версию.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "Список файлов/папок в директории.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "run_cmd",
        "description": "Выполнить команду в терминале (cmd.exe) и получить вывод. Для сборки/запуска/тестов/установки пакетов.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"},
            "cwd": {"type": "string", "description": "Рабочая директория"},
            "timeout_s": {"type": "integer", "description": "Таймаут, по умолчанию 120 (максимум 1800)"},
            "background": {"type": "boolean", "description": "true — запустить в фоне (сервер, игра, долгий билд) и сразу вернуть id задачи; вывод и завершение — через task_output"}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "gen_image",
        "description": "Сгенерировать картинку(и) через локальный ComfyUI (SDXL: animagine-xl-4.0 — аниме, NoobAI-XL-v1.1 — тоже аниме, шире датасет). Вернёт пути к PNG.",
        "parameters": {"type": "object", "properties": {
            "prompt": {"type": "string"},
            "negative": {"type": "string"},
            "count": {"type": "integer", "description": "Сколько вариантов (1-6), по умолчанию 2"},
            "width": {"type": "integer"}, "height": {"type": "integer"},
            "checkpoint": {"type": "string", "description": "Имя чекпойнта"},
            "steps": {"type": "integer"}, "cfg_scale": {"type": "number"}},
            "required": ["prompt"]}}},
    {"type": "function", "function": {
        "name": "gen_video",
        "description": "Сделать видео из стартового кадра (i2v, Wan 2.2, ~3 сек 560x720). Нужен существующий PNG-кадр (можно сгенерировать gen_image) и короткий промпт ТОЛЬКО движения камеры/персонажа.",
        "parameters": {"type": "object", "properties": {
            "start_frame": {"type": "string", "description": "Путь к PNG-кадру"},
            "motion_prompt": {"type": "string", "description": "Коротко, только движение"},
            "name": {"type": "string"}},
            "required": ["start_frame", "motion_prompt"]}}},
    {"type": "function", "function": {
        "name": "vision_check",
        "description": "Посмотреть на картинку глазами локальной VLM (Qwen2.5-VL) и ответить на вопрос о ней. Используй для самопроверки сгенерированных картинок.",
        "parameters": {"type": "object", "properties": {
            "image_path": {"type": "string"},
            "question": {"type": "string"}},
            "required": ["image_path", "question"]}}},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": "Точечная правка существующего файла: заменить кусок текста. old_string должен быть УНИКАЛЬНЫМ в файле — включай достаточно окружающего контекста. Не перечитывай файл целиком после правки.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "old_string": {"type": "string", "description": "Точный кусок, который заменить"},
            "new_string": {"type": "string", "description": "На что заменить (пустая строка = удалить)"},
            "replace_all": {"type": "boolean", "description": "Заменить все вхождения (по умолчанию false)"}},
            "required": ["path", "old_string", "new_string"]}}},
    {"type": "function", "function": {
        "name": "grep",
        "description": "Поиск регуляркой по содержимому файлов в папке (рекурсивно). Возвращает файл:строка:текст.",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string", "description": "Регулярное выражение"},
            "path": {"type": "string", "description": "Папка поиска (по умолчанию рабочая)"},
            "file_glob": {"type": "string", "description": "Фильтр имён файлов, напр. *.py"}},
            "required": ["pattern"]}}},
    {"type": "function", "function": {
        "name": "find_files",
        "description": "Найти файлы по glob-шаблону, напр. **/*.png или config*.json. Возвращает пути, свежие сверху.",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"},
            "path": {"type": "string", "description": "Корневая папка (по умолчанию рабочая)"}},
            "required": ["pattern"]}}},
    {"type": "function", "function": {
        "name": "todo",
        "description": "Составь план задачи (список шагов) и обновляй его по ходу работы: ставь in_progress на текущем шаге, done на выполненном. Список заменяется целиком.",
        "parameters": {"type": "object", "properties": {
            "todos": {"type": "array", "items": {"type": "object", "properties": {
                "task": {"type": "string"},
                "status": {"type": "string", "enum": ["pending", "in_progress", "done"]}},
                "required": ["task"]}}},
            "required": ["todos"]}}},
    {"type": "function", "function": {
        "name": "web_search",
        "description": "Поиск в интернете (DuckDuckGo). Возвращает заголовки, ссылки и краткие описания.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer", "description": "Сколько результатов (по умолчанию 8)"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "web_fetch",
        "description": "Скачать страницу по URL и вернуть текст без HTML-разметки (до 20000 символов).",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "save_memory",
        "description": "Сохранить факт в постоянную память (переживёт новый диалог): предпочтения пользователя, важные пути, договорённости, выученные уроки. Коротко, один факт за вызов.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "load_skill",
        "description": "Загрузить инструкцию (скилл) по имени — сохранённый рецепт/процедуру. Перед задачей по теме, для которой есть скилл, загрузи его.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "save_skill",
        "description": "Сохранить проверенный рецепт как скилл для будущих диалогов: когда применять, шаги, грабли. Имя — латиницей через дефис.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"},
            "content": {"type": "string"}}, "required": ["name", "content"]}}},
    {"type": "function", "function": {
        "name": "delegate",
        "description": "Запустить субагента с чистым контекстом для подзадачи (анализ кода, перебор вариантов, ревизия). Он вернёт только итоговый ответ. Описание должно быть самодостаточным. Простые подзадачи (прочитать файл, найти строку, короткий вывод) — с model=fast: лёгкая модель, отвечает в разы быстрее.",
        "parameters": {"type": "object", "properties": {
            "task": {"type": "string"},
            "context": {"type": "string", "description": "Фон: пути, ограничения, что уже известно"},
            "model": {"type": "string", "enum": ["brain", "fast"], "description": "brain (по умолчанию) — большая модель; fast — лёгкая для простых задач"},
            "run_in_background": {"type": "boolean", "description": "true — не ждать результат, а продолжить работу; итог забрать через delegate_result(id)"}},
            "required": ["task"]}}},
    {"type": "function", "function": {
        "name": "projects",
        "description": "Проекты (как профили в Hermes): у каждого своя память, скиллы, сессии и рабочая папка. action=list — показать; action=create (name, path) — создать; action=switch (name) — переключиться (контекст и память сменятся, текущий диалог сбросится).",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["list", "create", "switch", "delete"]},
            "name": {"type": "string"},
            "path": {"type": "string", "description": "Для create: рабочая папка с кодом (необязательно)"}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "cron",
        "description": "Фоновые задачи по расписанию (запускаются сами, результат пишется в файл). action=add (name, schedule: «every 30 min» / «every 2 h» / «daily 09:30», prompt), list, remove (name), toggle (name), run (name — выполнить сейчас).",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["add", "list", "remove", "toggle", "run"]},
            "name": {"type": "string"},
            "schedule": {"type": "string"},
            "prompt": {"type": "string", "description": "Задача, которую агент будет выполнять по расписанию"}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "task_output",
        "description": "Фоновая задача (из run_cmd с background=true). action=read — текущий вывод и статус; action=wait — дождаться завершения (до timeout_s, по умолчанию 300) и вернуть вывод; action=stop — убить процесс; action=list — список фоновых задач.",
        "parameters": {"type": "object", "properties": {
            "task_id": {"type": "string"},
            "action": {"type": "string", "enum": ["read", "wait", "stop", "list"]},
            "timeout_s": {"type": "integer"}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "restore_file",
        "description": "Контрольные точки: перед каждой перезаписью/правкой файла старая версия автоматически сохраняется в снапшот. list=true — показать сохранённые версии файла; иначе вернуть файл к версии snapshot (имя файла снапшота из списка) или к последней версии перед текущей правкой.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "snapshot": {"type": "string", "description": "Имя файла снапшота (из списка); без него — последняя версия"},
            "list": {"type": "boolean", "description": "true — только показать версии, ничего не восстанавливать"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "notify_user",
        "description": "Короткое промежуточное сообщение пользователю посреди долгой задачи (что сейчас делаешь, сколько осталось) — не прерывает работу. Не заменяет финальный ответ.",
        "parameters": {"type": "object", "properties": {"text": {"type": "string"}},
                        "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "search_sessions",
        "description": "Поиск по сохранённым диалогам проекта — по заголовку И по тексту сообщений (что обсуждали, какие решения принимали, пути к файлам). Возвращает id диалога; историю можно достать read_file'ом из папки sessions.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "limit": {"type": "integer", "description": "Сколько результатов (по умолчанию 10)"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "delegate_result",
        "description": "Результат субагента, запущенного delegate с run_in_background=true. wait_s — сколько секунд ждать, если он ещё работает (по умолчанию 0 — сразу вернуть статус).",
        "parameters": {"type": "object", "properties": {
            "task_id": {"type": "string"},
            "wait_s": {"type": "integer", "description": "Подождать завершения до N секунд"}},
            "required": ["task_id"]}}},
]

# ---------- исполнение ----------

def _read(p, offset=1, limit=500):
    with open(p, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    total = len(lines)
    try:
        offset = int(offset or 1)
    except (TypeError, ValueError):
        offset = 1
    if offset < 0:                       # -100 => последние 100 строк
        offset = max(1, total + offset + 1)
    offset = max(1, offset)
    try:
        limit = int(limit or 500)
    except (TypeError, ValueError):
        limit = 500
    limit = max(1, min(limit, 2000))
    end = min(total, offset - 1 + limit)
    out = ["%d|%s" % (i, lines[i - 1].rstrip()) for i in range(offset, end + 1)]
    if not out:
        return "(в файле %d строк; запрошенный диапазон пуст)" % total
    head = "(строки %d-%d из %d)\n" % (offset, end, total) if (offset > 1 or end < total) else ""
    tail = "\n... ещё %d строк — продолжи: read_file(offset=%d)" % (total - end, end + 1) if end < total else ""
    return head + "\n".join(out) + tail

def _lint(path):
    """Проверка синтаксиса после записи (.py — ast, .js/.mjs — node --check). Пусто = не проверяли."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".py":
            with open(path, encoding="utf-8", errors="replace") as f:
                ast.parse(f.read(), filename=path)
            return "\nПроверка синтаксиса (python): пройдена."
        if ext in (".js", ".mjs"):
            node = shutil.which("node")
            if not node:
                return ""
            r = subprocess.run([node, "--check", path], capture_output=True, text=True,
                               errors="replace", timeout=60)
            if r.returncode == 0:
                return "\nПроверка синтаксиса (node): пройдена."
            return "\n⚠️ ОШИБКА СИНТАКСИСА js — исправь файл (edit_file):\n%s" % (r.stderr or "")[-1200:]
    except SyntaxError as e:
        return "\n⚠️ ОШИБКА СИНТАКСИСА python, строка %s: %s — исправь файл (edit_file)." % (e.lineno, e.msg)
    except Exception as e:
        return "\n(проверка синтаксиса не удалась: %s)" % e
    return ""

def _write(path, content):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    _snapshot(path)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return "OK, записано %d символов в %s%s" % (len(content), path, _lint(path))

def _ls(p):
    if not os.path.isdir(p):
        return "Нет такой папки: " + p
    items = []
    for name in sorted(os.listdir(p))[:300]:
        full = os.path.join(p, name)
        tag = "[DIR] " if os.path.isdir(full) else "      "
        size = "" if os.path.isdir(full) else " %8d" % os.path.getsize(full)
        items.append(f"{tag}{name}{size}")
    return "\n".join(items) or "(пусто)"

class Stopped(Exception):
    """Инструмент прерван кнопкой Стоп (агент превращает это в StopRun)."""

def _stop_now(should_stop):
    return bool(should_stop and should_stop())

def _wait_poll(pred_done, should_stop, timeout, step=0.25):
    """Общий цикл ожидания для длинных инструментов: pred_done() -> True, когда ждать
    больше нечего; should_stop() -> True бросает Stopped (Стоп срабатывает за доли секунды,
    а не «когда инструмент сам закончит»). Возвращает False по таймауту."""
    t0 = time.time()
    while not pred_done():
        if _stop_now(should_stop):
            raise Stopped()
        if time.time() - t0 >= timeout:
            return False
        time.sleep(step)
    return True

def _comfy_env():
    """Окружение для vendor/make_video.py: папка и адрес ComfyUI из config.json (переносимость)."""
    env = dict(os.environ)
    env["KLOD_COMFY_DIR"] = cfg("comfy_dir") or ""
    env["KLOD_COMFY_URL"] = cfg("comfy") or "http://127.0.0.1:8188"
    return env


def _popen_capture(cmd, cwd=None, shell=False, env=None):
    """Popen с выводом во временные файлы (не в пайпы): пайп без чтения переполняется, и
    дочерний процесс повисает; файл — можно читать в любой момент, пока процесс жив."""
    out_f = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
    err_f = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
    p = subprocess.Popen(cmd, shell=shell, cwd=cwd, stdin=subprocess.DEVNULL, env=env,
                         stdout=out_f, stderr=err_f,
                         creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    return p, out_f, err_f

def _collect(p, out_f, err_f):
    for f in (out_f, err_f):
        try:
            f.flush()
        except Exception:
            pass
    try:
        p.wait(timeout=10)
    except Exception:
        pass
    out = err = ""
    for f in (out_f, err_f):
        try:
            f.seek(0)
            if f is out_f:
                out = f.read()
            else:
                err = f.read()
        except Exception:
            pass
        try:
            f.close()
        except Exception:
            pass
    return out, err

def _cmd(command, cwd=None, timeout_s=120, should_stop=None):
    """Передняя команда (run_cmd). should_stop — callable агента: Стоп убивает дерево
    процесса (taskkill /T) и бросает Stopped, а не ждёт таймаута."""
    t = min(int(timeout_s or 120), 1800)
    try:
        p, out_f, err_f = _popen_capture(command, cwd or projects.project_path(), shell=True)
    except Exception as e:
        return "ОШИБКА запуска: %s" % e
    try:
        _wait_poll(lambda: p.poll() is not None, should_stop, t, 0.2)
    except Stopped:
        _kill_proc(p)
        _collect(p, out_f, err_f)
        raise
    if p.poll() is None:                          # таймаут
        _kill_proc(p)
        out, err = _collect(p, out_f, err_f)
        return ((out or "") + ("\nSTDERR:\n" + err if err else "") or "(нет вывода)")[:12000] + \
            "\n[превышен таймаут %s c — процесс убит]" % t
    out, err = _collect(p, out_f, err_f)
    res = (out or "") + (("\nSTDERR:\n" + err) if err else "")
    return (res or "(нет вывода)")[:12000] + f"\n[exit code: {p.returncode}]"

def _kill_proc(p):
    """Убить процесс со всеми детьми (в т.ч. systray/jar/comfyui)."""
    try:
        srv._kill_tree(p.pid)
    except Exception:
        pass
    try:
        p.wait(timeout=5)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass

# ---------- фоновые команды (аналог background-режима Bash в Hermes/Kimi) ----------

_BG = {}   # id -> {"p": Popen, "log": path, "cmd": str, "t0": float}

def _bg_dir():
    d = os.path.join(projects.data_dir(), "tasks")
    os.makedirs(d, exist_ok=True)
    return d

def _cmd_bg(command, cwd=None):
    tid = "t%d" % int(time.time() * 1000)
    log = os.path.join(_bg_dir(), tid + ".log")
    cwd = cwd or projects.project_path()
    logf = open(log, "w", encoding="utf-8", errors="replace")
    try:
        p = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL,
                             stdout=logf, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    except Exception as e:
        logf.close()
        return "ОШИБКА запуска: %s" % e
    finally:
        try:
            logf.close()
        except Exception:
            pass
    _BG[tid] = {"p": p, "log": log, "cmd": command, "t0": time.time()}
    done = [k for k, v in _BG.items() if v["p"].poll() is not None]
    for k in done[:-30]:                       # держим последние 30 завершённых
        _BG.pop(k, None)
    return ("Запущено в фоне, id=%s (вывод пишется в %s).\n"
            "Статус/вывод: task_output(task_id=\"%s\", action=\"read\"); дождаться: action=\"wait\"; "
            "остановить: action=\"stop\"." % (tid, log, tid))

def _task_output(task_id=None, action="read", timeout_s=None, should_stop=None):
    if action == "list" or not task_id:
        if not _BG:
            return "Фоновых задач нет."
        rows = []
        for k, v in sorted(_BG.items()):
            code = v["p"].poll()
            st = ("завершено, exit %s" % code) if code is not None else ("работает %.0f с" % (time.time() - v["t0"]))
            rows.append("- %s [%s] %s" % (k, st, v["cmd"][:100]))
        return "Фоновые задачи:\n" + "\n".join(rows)
    t = _BG.get(str(task_id))
    if not t:
        return "Нет фоновой задачи «%s». %s" % (task_id, _task_output(action="list"))
    if action == "stop":
        if t["p"].poll() is None:
            try:
                srv._kill_tree(t["p"].pid)
            except Exception:
                pass
            try:
                t["p"].wait(10)
            except Exception:
                pass
        return "Задача %s остановлена (exit %s)." % (task_id, t["p"].poll())
    if action == "wait":
        # poll-цикл вместо wait(timeout): Стоп проверяется 4 раза в секунду
        _wait_poll(lambda: t["p"].poll() is not None, should_stop,
                   max(1, min(int(timeout_s or 300), 3600)))
    code = t["p"].poll()
    try:
        with open(t["log"], encoding="utf-8", errors="replace") as f:
            out = f.read()
    except OSError:
        out = ""
    status = ("завершено, exit code: %s" % code) if code is not None else ("ещё работает, %.0f с" % (time.time() - t["t0"]))
    tail = out[-12000:]
    return "Задача %s — %s, вывод %d символов%s\n%s" % (
        task_id, status, len(out), " (показан хвост)" if len(out) > 12000 else "", tail or "(пока нет вывода)")

# ---------- контрольные точки (снапшоты файлов перед перезаписью) ----------

def _snap_dir():
    d = os.path.join(projects.data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    return d

def _snap_key(path):
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(path)) or "file"
    dh = hashlib.md5(os.path.dirname(os.path.abspath(path)).encode("utf-8", "replace")).hexdigest()[:6]
    return "%s__%s" % (dh, base)

def _snapshot(path):
    """Сохранить текущую версию файла перед перезаписью (если файл существует).
    Имя = время с микросекундами: сортировка по имени = хронология, fresh всегда последний."""
    if not os.path.isfile(path):
        return None
    d = _snap_dir()
    import datetime
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dst = os.path.join(d, "%s__%s" % (stamp, _snap_key(path)))
    n = 1
    while os.path.exists(dst):
        n += 1
        dst = os.path.join(d, "%s-%d__%s" % (stamp, n, _snap_key(path)))
    try:
        shutil.copy2(path, dst)
    except OSError:
        return None
    files = sorted(os.listdir(d))
    for old in files[:-300]:                   # держим последние 300 снапшотов
        try:
            os.remove(os.path.join(d, old))
        except OSError:
            pass
    return dst

def _snapshots_for(path):
    d = _snap_dir()
    key = "__" + _snap_key(path)
    return sorted(fn for fn in os.listdir(d) if fn.endswith(key))

def _restore(path, snapshot=None, list_only=False):
    vers = _snapshots_for(path)
    if list_only or not vers:
        if not vers:
            return "Снапшотов файла %s нет (появляются со 2-й перезаписи/правки)." % path
        return "Версии %s (свежая — последняя):\n%s" % (path, "\n".join(vers))
    if snapshot and snapshot not in vers:
        return "Нет снапшота «%s». Доступны:\n%s" % (snapshot, "\n".join(vers))
    snap = snapshot or vers[-1]
    _snapshot(path)                        # текущую версию тоже сохраняем — откат обратим
    shutil.copy2(os.path.join(_snap_dir(), snap), path)
    return "OK: %s возвращён к версии %s." % (path, snap)

def _search_sessions(query, limit=10):
    try:
        res = hist.search(query, int(limit or 10))
    except Exception as e:
        return "ОШИБКА поиска по диалогам: %s" % e
    if not res:
        return "Ничего не найдено по запросу «%s»." % query
    return "Найдено в диалогах (свежие сверху):\n" + "\n".join(
        "- [%s] %s (%s)%s" % (r["id"], r["title"], time.strftime("%d.%m %H:%M", time.localtime(r["ts"])),
                             (" — " + r["snippet"]) if r.get("snippet") else "") for r in res)

def _notify(text, emit):
    text = str(text or "").strip()
    if not text:
        return "Пустое сообщение — ничего не отправлено."
    if emit:
        emit({"type": "notify", "text": text})
    return "Сообщение показано пользователю."

# ---------- ComfyUI ----------

def _comfy_post(workflow):
    req = urllib.request.Request(cfg("comfy") + "/prompt",
        data=json.dumps({"prompt": workflow}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["prompt_id"]

def _comfy_interrupt():
    """Кнопка Стоп во время генерации: /interrupt останавливает текущий промпт ComfyUI."""
    try:
        req = urllib.request.Request(cfg("comfy") + "/interrupt", data=b"{}",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass

def _comfy_wait(pid, timeout=3600, should_stop=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _stop_now(should_stop):
            _comfy_interrupt()
            raise Stopped()
        with urllib.request.urlopen(f"{cfg('comfy')}/history/{pid}", timeout=15) as r:
            hdata = json.loads(r.read())
        if pid in hdata:
            st = hdata[pid]["status"]
            if st.get("status_str") == "error":
                raise RuntimeError("ComfyUI ошибка: " + json.dumps(st, ensure_ascii=False)[:2000])
            return hdata[pid]["outputs"]
        time.sleep(3)
    raise TimeoutError("ComfyUI не досчитал за %s c" % timeout)

def _comfy_stat():
    try:
        with urllib.request.urlopen(cfg("comfy") + "/system_stats", timeout=3) as r:
            return True
    except Exception:
        return False

_comfy_proc = None   # Popen ComfyUI, если подняли мы


def _comfy_pids(exe=None):
    exe = exe or cfg("comfy_python")
    if os.name != "nt" or not exe:
        return []
    script = (
        "$exe = [IO.Path]::GetFullPath($env:KLOD_COMFY_EXE); "
        "Get-CimInstance Win32_Process | Where-Object { "
        "$_.ExecutablePath -and [IO.Path]::GetFullPath($_.ExecutablePath) -ieq $exe -and "
        "$_.CommandLine -match 'ComfyUI[\\\\/]main\\.py' "
        "} | Select-Object -ExpandProperty ProcessId")
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=15, env=dict(os.environ, KLOD_COMFY_EXE=os.path.normpath(exe)),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0).stdout
    except Exception:
        return []
    pids = []
    for line in (out or b"").decode("ascii", "ignore").splitlines():
        line = line.strip()
        if line.isdigit() and int(line) != os.getpid():
            pids.append(int(line))
    return pids


@contextlib.contextmanager
def _comfy_start_lock(should_stop=None):
    path = os.path.join(cfg("workdir"), "comfyui.start.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "a+b")
    try:
        f.seek(0)
        if not f.read(1):
            f.write(b"\0")
            f.flush()
        while True:
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if _stop_now(should_stop):
                    raise Stopped()
                time.sleep(0.1)
        yield
    finally:
        try:
            f.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        f.close()


def _ensure_comfy(timeout_s=None, should_stop=None):
    """ComfyUI жив? Если нет — поднимаем сами (cfg comfy_python + comfy_dir) и ждём /system_stats.
    should_stop: Стоп во время ожидания старта — Stopped."""
    if _comfy_stat():
        return True
    exe, cdir = cfg("comfy_python"), cfg("comfy_dir")
    if not exe or not cdir or not os.path.isfile(exe) or not os.path.isdir(cdir):
        return False
    global _comfy_proc
    t0 = time.time()
    limit = timeout_s or cfg("comfy_start_timeout", 240)
    while time.time() - t0 < limit:
        if _comfy_stat():
            return True
        if _stop_now(should_stop):
            raise Stopped()
        with _comfy_start_lock(should_stop):
            if _comfy_stat():
                return True
            if _comfy_proc is None or _comfy_proc.poll() is not None:
                if _comfy_pids(exe):
                    _comfy_proc = None
                else:
                    logf = open(os.path.join(cfg("workdir"), "comfyui.log"), "ab")
                    try:
                        _comfy_proc = subprocess.Popen(
                            [exe, "-s", "ComfyUI\\main.py" if os.name == "nt" else "ComfyUI/main.py", "--windows-standalone-build"],
                            cwd=cdir, stdout=logf, stderr=subprocess.STDOUT,
                            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0)
                    except Exception:
                        return False
                    finally:
                        logf.close()
        if _comfy_proc is not None and _comfy_proc.poll() is not None:
            return False
        time.sleep(3)
    return False

def _free_vram(video=False):
    """Перед тяжёлой генерацией убрать модели из VRAM/RAM (поднимутся лениво при следующем запросе).
    video=True — выгружаем и мозг: Wan 2.2 14B (две модели) на 8-ГБ карте рядом с 20-ГБ мозгом не помещается;
    история агента живёт в Python, поэтому мозг перезапустится после генерации."""
    if not cfg("gen_free_vram", True):
        return ""
    notes = []
    try:
        if srv.stop_fast():
            notes.append("fast-модель выгружена из VRAM")
        if srv.stop_vlm():
            notes.append("VLM выгружена")
        if video and srv.stop_brain() and cfg("gen_video_free_brain", True):
            notes.append("мозг выгружен на время генерации (поднимется после)")
    except Exception:
        pass
    return ("(%s)\n" % "; ".join(notes)) if notes else ""

def _gen_image(prompt, negative="", count=2, width=832, height=1216,
               checkpoint=None, steps=28, cfg_scale=5.0, should_stop=None, **_extra):
    if not _ensure_comfy(should_stop=should_stop):
        return "ОШИБКА: ComfyUI не запущен и не поднялся (http://127.0.0.1:8188; лог: workdir/comfyui.log)."
    note = _free_vram()
    count = max(1, min(int(count or 2), 6))
    checkpoint = checkpoint or cfg("image_checkpoint")
    if not checkpoint:
        return _feature_gate("gen_image")
    paths = []
    for i in range(count):
        if _stop_now(should_stop):
            raise Stopped()
        seed = random.randint(0, 2**48)
        wf = {
            "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
            "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": prompt}},
            "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 1], "text": negative or
                  "lowres, bad anatomy, bad hands, watermark, worst quality, low quality, jpeg artifacts"}},
            "6": {"class_type": "EmptyLatentImage", "inputs": {"width": int(width), "height": int(height), "batch_size": 1}},
            "7": {"class_type": "KSampler", "inputs": {
                "model": ["3", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["6", 0],
                "seed": seed, "steps": int(steps), "cfg": float(cfg_scale),
                "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 1.0}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "klod"}},
        }
        pid = _comfy_post(wf)
        outs = _comfy_wait(pid, should_stop=should_stop)
        for node in outs.values():
            for im in node.get("images", []):
                fp = os.path.join(cfg("comfy_output"), im.get("subfolder", ""), im["filename"])
                if os.path.exists(fp):
                    paths.append(fp)
        time.sleep(1)
    return note + "Готово. Файлы:\n" + "\n".join(paths)

def _gen_video(start_frame, motion_prompt, name=None, should_stop=None):
    if not os.path.exists(start_frame):
        return "ОШИБКА: нет файла кадра: " + start_frame
    if not _ensure_comfy(should_stop=should_stop):
        return "ОШИБКА: ComfyUI не запущен и не поднялся."
    note = _free_vram(video=True)
    vendor = os.path.dirname(cfg("make_video_py"))
    with open(os.path.join(vendor, "промпт_движение.txt"), "w", encoding="utf-8") as f:
        f.write(motion_prompt.strip())
    tag = name or ("klod_%d" % int(time.time()))
    before = set(glob.glob(os.path.join(cfg("video_output"), "**", "*.mp4"), recursive=True))
    try:
        p, out_f, err_f = _popen_capture([cfg("python_embeded"), cfg("make_video_py"), start_frame, tag], env=_comfy_env())
    except Exception as e:
        return "ОШИБКА запуска: %s" % e
    try:
        done = _wait_poll(lambda: p.poll() is not None, should_stop, 7200, 1.0)
    except Stopped:
        _kill_proc(p)
        _comfy_interrupt()
        _collect(p, out_f, err_f)
        raise
    if not done:                                   # таймаут 7200 с
        _kill_proc(p)
    out, err = _collect(p, out_f, err_f)
    rc = p.returncode if p.returncode is not None else -1
    out = out[-3000:] + (("\nSTDERR:\n" + err[-2000:]) if err else "")
    if rc != 0:
        return "Видео упало (exit %s):\n%s" % (rc, out)
    new = [p for p in glob.glob(os.path.join(cfg("video_output"), "**", "*.mp4"), recursive=True)
           if p not in before and os.path.getmtime(p) > time.time() - 14400]
    if new:
        return note + "Видео готово:\n" + "\n".join(sorted(new, key=os.path.getmtime, reverse=True))
    return "Скрипт отработал (exit 0), но нового mp4 не нашёл. Вывод:\n" + out

def _vision(image_path, question):
    if not os.path.exists(image_path):
        return "ОШИБКА: нет файла: " + image_path
    srv.start_vlm()
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = os.path.splitext(image_path)[1].lstrip(".").lower() or "png"
    body = json.dumps({
        "model": "vlm",
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/{ext};base64,{b64}"}},
            {"type": "text", "text": question}]}],
        "max_tokens": 400, "temperature": 0.2,
    }).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{cfg('vlm_port')}/v1/chat/completions",
                                 data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        data = json.loads(r.read())
    return data["choices"][0]["message"]["content"]

# ---------- правка, поиск, план ----------

SKIP_DIRS = {".venv", "venv", "node_modules", "__pycache__", ".git", ".idea", ".vscode"}

def _edit(path, old, new, replace_all=False):
    with open(path, encoding="utf-8", errors="replace") as f:
        src = f.read()
    n = src.count(old)
    if n == 0:
        return "ОШИБКА: old_string не найден в %s — прочитай файл через read_file и возьми точный текст." % path
    if n > 1 and not replace_all:
        return ("ОШИБКА: old_string встречается %d раз в %s — включи больше окружающего контекста, "
                "чтобы кусок был уникальным (или replace_all=true)." % (n, path))
    out = src.replace(old, new) if replace_all else src.replace(old, new, 1)
    _snapshot(path)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)
    d = ["- " + ln for ln in old.splitlines()[:12]]
    d += ["+ " + ln for ln in new.splitlines()[:40]]
    return "OK, %s: правок %d.%s\n--- ДИФ ---\n%s" % (path, n if replace_all else 1, _lint(path), "\n".join(d[:60]))

def _grep(pattern, path=None, file_glob=None):
    root = path or projects.project_path()
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return "ОШИБКА регулярок: %s" % e
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if file_glob and not fnmatch.fnmatch(fn, file_glob):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                if os.path.getsize(fp) > 1_000_000:
                    continue
                with open(fp, encoding="utf-8", errors="replace") as f:
                    for i, ln in enumerate(f, 1):
                        if rx.search(ln):
                            hits.append("%s:%d: %s" % (fp, i, ln.strip()[:200]))
                            if len(hits) >= 80:
                                return "\n".join(hits) + "\n(показаны первые 80 совпадений)"
            except OSError:
                pass
    return "\n".join(hits) if hits else "Ничего не найдено."

def _find(pattern, path=None):
    root = path or projects.project_path()
    res = glob.glob(os.path.join(root, pattern), recursive=True)
    res = [p for p in res if os.path.isfile(p) and not any(s in p for s in SKIP_DIRS)]
    res.sort(key=os.path.getmtime, reverse=True)
    if not res:
        return "Ничего не найдено."
    tail = ("\n... всего %d" % len(res)) if len(res) > 200 else ""
    return "\n".join(res[:200]) + tail

TODOS = []  # [{"task": str, "status": "pending"|"in_progress"|"done"}]
_TODO_IMMUNE = threading.local()   # поток субагента/крона не трогает план основного агента

def _todo(todos):
    global TODOS
    if getattr(_TODO_IMMUNE, "on", False):
        return "План субагента скрыт (чтобы не затирать план основного агента)."
    TODOS = [{"task": str(t.get("task", ""))[:200],
              "status": t.get("status") if t.get("status") in ("pending", "in_progress", "done") else "pending"}
             for t in todos]
    if not TODOS:
        return "Список задач очищен."
    icon = {"pending": "○", "in_progress": "◐", "done": "●"}
    return "План задач обновлён:\n" + "\n".join("%s %s" % (icon[t["status"]], t["task"]) for t in TODOS)

# ---------- интернет ----------

def _strip_tags(s):
    return re.sub(r"<[^>]+>", "", s)

def _ssl_ctx():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()

def _ddg_search(query, limit):
    data = urllib.parse.urlencode({"q": query}).encode()
    req = urllib.request.Request("https://html.duckduckgo.com/html/", data=data,
                                 headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=30, context=_ssl_ctx()) as r:
        page = r.read().decode("utf-8", "replace")
    if "anomaly" in page.lower() and "result__a" not in page:
        return []
    items = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page)
    snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    out = []
    for i, (href, title) in enumerate(items[:limit]):
        m = re.search(r"uddg=([^&]+)", href)
        url = urllib.parse.unquote(m.group(1)) if m else href
        snip = _strip_tags(snips[i]) if i < len(snips) else ""
        out.append("%d. %s\n   %s\n   %s" % (i + 1, _strip_tags(title).strip(), url, snip.strip()[:300]))
    return out

def _bing_search(query, limit):
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "count": limit})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
    with urllib.request.urlopen(req, timeout=30, context=_ssl_ctx()) as r:
        page = r.read().decode("utf-8", "replace")
    blocks = re.findall(r'<li class="b_algo".*?</li>', page, re.S)
    out = []
    for b in blocks[:limit]:
        m = re.search(r'<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        href = html_mod.unescape(m.group(1))
        # редирект-ссылки Bing: /ck/a?...&u=a1<base64-url>
        bm = re.search(r"[?&]u=a1([A-Za-z0-9_\-=]+)", href)
        if bm:
            try:
                b64 = bm.group(1)
                b64 += "=" * (-len(b64) % 4)
                import base64 as b64mod
                decoded = b64mod.urlsafe_b64decode(b64).decode("utf-8", "replace")
                if decoded.startswith("http"):
                    href = decoded
            except Exception:
                pass
        title = _strip_tags(m.group(2)).strip()
        s = re.search(r'<p[^>]*>(.*?)</p>', b, re.S)
        snip = _strip_tags(s.group(1)).strip()[:300] if s else ""
        out.append("%d. %s\n   %s\n   %s" % (len(out) + 1, title, href, snip))
    return out

def _web_search(query, limit=8):
    limit = max(1, min(int(limit or 8), 15))
    results = []
    try:
        results = _ddg_search(query, limit)
    except Exception:
        pass
    if not results:
        try:
            results = _bing_search(query, limit)
        except Exception:
            pass
    if not results:
        return "Ничего не найдено (поисковики не ответили)."
    return "\n".join(results)

def _web_fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=60, context=_ssl_ctx()) as r:
        page = r.read(3_000_000).decode("utf-8", "replace")
    page = re.sub(r"(?s)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    text = html_mod.unescape(_strip_tags(page))
    text = re.sub(r"[ \t\r]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()[:20000] or "(пустая страница)"

# ---------- память и скиллы ----------

def _memory_path():
    return os.path.join(projects.data_dir(), "memory.md")

def _save_memory(text):
    os.makedirs(projects.data_dir(), exist_ok=True)
    with open(_memory_path(), "a", encoding="utf-8") as f:
        f.write("- [%s] %s\n" % (time.strftime("%Y-%m-%d"), text.strip()))
    return "Записано в постоянную память (проект «%s»)." % projects.active()

def skills_dir():
    return os.path.join(projects.data_dir(), "skills")

def skills_list():
    d = skills_dir()
    if not os.path.isdir(d):
        return []
    return sorted(fn[:-3] for fn in os.listdir(d) if fn.endswith(".md"))

def _load_skill(name):
    fp = os.path.join(skills_dir(), str(name).strip() + ".md")
    if not os.path.isfile(fp):
        return "Нет скилла «%s». Доступны: %s" % (name, ", ".join(skills_list()) or "(пока никаких)")
    with open(fp, encoding="utf-8") as f:
        return f.read()

def _save_skill(name, content):
    os.makedirs(skills_dir(), exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]", "-", str(name).strip().lower()).strip("-") or "skill"
    with open(os.path.join(skills_dir(), safe + ".md"), "w", encoding="utf-8") as f:
        f.write(content.strip())
    return "Скилл «%s» сохранён." % safe

# ---------- субагент ----------

_DELEGATES = {}   # id фоновой задачи субагента -> {"thread", "result", "done", "t0", "task"}

def _delegate(task, context=None, model="brain", run_in_background=False, should_stop=None):
    from .agent import Agent
    prompt = task if not context else task + "\n\nКонтекст:\n" + context

    def run_one():
        prev = getattr(_TODO_IMMUNE, "on", False)
        _TODO_IMMUNE.on = True
        try:
            sub = Agent(ask_fn=lambda q, o: "Без вопросов — выбери сам разумный вариант и продолжай.",
                        model=model)
            sub._parent_stop = should_stop    # Стоп родителя останавливает и субагента
            final = sub.run_stream(prompt, lambda ev: None)
            return "Ответ субагента:\n" + final
        except Exception as e:
            return "Субагент упал: %s" % e
        finally:
            _TODO_IMMUNE.on = prev

    if not run_in_background:
        return run_one()
    did = "d%d" % int(time.time() * 1000)
    rec = {"result": None, "done": False, "t0": time.time(), "task": task}

    def worker():
        try:
            rec["result"] = run_one()
        finally:
            rec["done"] = True

    th = threading.Thread(target=worker, daemon=True, name="klod-delegate-" + did)
    rec["thread"] = th
    _DELEGATES[did] = rec
    th.start()
    return ("Субагент запущен в фоне, id=%s. Продолжай свою работу; результат забери "
            "delegate_result(task_id=\"%s\", wait_s=…) когда понадобится." % (did, did))

def _delegate_result(task_id, wait_s=0, should_stop=None):
    rec = _DELEGATES.get(str(task_id))
    if not rec:
        running = ["- %s (%s): %s" % (k, "готово" if v["done"] else "работает %.0f с" % (time.time() - v["t0"]), v["task"][:80])
                   for k, v in _DELEGATES.items()]
        return "Нет фоновой задачи субагента «%s».%s" % (task_id, ("\nЗапущенные:\n" + "\n".join(running)) if running else "")
    if not rec["done"] and wait_s:
        # poll-цикл: Стоп проверяется 4 раза в секунду (join(timeout) ждал бы до конца)
        _wait_poll(lambda: rec["done"], should_stop, max(1, min(int(wait_s), 3600)))
    if not rec["done"]:
        return "Субагент %s ещё работает (%.0f с). Задача: %s" % (task_id, time.time() - rec["t0"], rec["task"][:200])
    _DELEGATES.pop(str(task_id), None)
    return rec["result"] or "(пустой результат)"

# ---------- диспетчер ----------

def _ask_interruptible(ask_fn, question, options, should_stop):
    """ask_fn (форма вопроса) может висеть часами; Стоп должен отпускать агент, не дожидаясь
    ответа: форму запускаем в отдельном потоке, а сами ждём с проверкой should_stop.
    Фронт закроет свою форму сам (у webui /api/stop выставляет событие)."""
    box = {}

    def _run():
        try:
            box["ans"] = ask_fn(question, options)
        except Exception as e:
            box["err"] = e

    th = threading.Thread(target=_run, daemon=True, name="klod-ask")
    th.start()
    while th.is_alive():
        th.join(0.3)
        if _stop_now(should_stop):
            raise Stopped()
    if "err" in box:
        raise box["err"]
    return box.get("ans")

def _feature_gate(name):
    """Функция не установлена (установщик собирал только выбранное) — честно объясняем агенту,
    чтобы он не пытался повторить вызов и не винил ComfyUI/файлы."""
    need = {"vision_check": "vision", "gen_image": "image", "gen_video": "video"}
    feat = need.get(name)
    if feat and not _features().get(feat):
        title = {"vision": "Зрение", "image": "Генерация картинок", "video": "Генерация видео"}[feat]
        return ("ОШИБКА: функция «%s» не установлена в этой копии Clone Code. Скажи пользователю: её можно добавить, "
                "запустив установщик ещё раз (докачается только нужное). Не повторяй вызов." % title)
    if name == "gen_image" and not cfg("image_checkpoint"):
        return ("ОШИБКА: не установлена аниме-модель SDXL для gen_image. Картинки доступны в режиме «Генерация» "
                "(Ideogram / Qwen Image), либо доустанови аниме-модель установщиком.")
    return ""


def execute(name, args, ask_fn, emit=None, should_stop=None):
    """ask_fn(question, options) -> str — даётся фронтом (CLI, веб или Telegram).
    emit(event) — куда слать событие notify (тот же поток событий, что у tool/status).
    should_stop() -> True — пользователь нажал Стоп: длинные инструменты (команды, генерации,
    субагент, ask_user) бросают Stopped; агент превращает его в StopRun."""
    try:
        if name == "ask_user":
            qs = args.get("questions")
            if isinstance(qs, list) and qs:
                lines = []
                for i, q in enumerate(qs[:4], 1):
                    qd = q if isinstance(q, dict) else {"question": str(q)}
                    ans = _ask_interruptible(ask_fn, qd.get("question") or "Уточни задачу.",
                                             qd.get("options") or [], should_stop)
                    lines.append("%d. %s\n   Ответ: %s" % (i, qd.get("question", ""), ans))
                return "Ответы пользователя:\n" + "\n".join(lines)
            return _ask_interruptible(ask_fn, args.get("question") or "Уточни задачу.",
                                      args.get("options") or [], should_stop)
        gate = _feature_gate(name)
        if gate:
            return gate
        if name == "read_file":
            return _read(args["path"], args.get("offset"), args.get("limit"))
        if name == "write_file":
            return _write(args["path"], args["content"])
        if name == "list_dir":
            return _ls(args["path"])
        if name == "run_cmd":
            if args.get("background"):
                return _cmd_bg(args["command"], args.get("cwd"))
            return _cmd(args["command"], args.get("cwd"), args.get("timeout_s"), should_stop)
        if name == "task_output":
            return _task_output(args.get("task_id"), args.get("action", "read"), args.get("timeout_s"),
                                should_stop)
        if name == "restore_file":
            return _restore(args["path"], args.get("snapshot"), bool(args.get("list")))
        if name == "notify_user":
            return _notify(args.get("text"), emit)
        if name == "search_sessions":
            return _search_sessions(args["query"], args.get("limit"))
        if name == "gen_image":
            return _gen_image(should_stop=should_stop, **args)
        if name == "gen_video":
            return _gen_video(args["start_frame"], args["motion_prompt"], args.get("name"), should_stop)
        if name == "vision_check":
            return _vision(args["image_path"], args["question"])
        if name == "edit_file":
            return _edit(args["path"], args["old_string"], args["new_string"], bool(args.get("replace_all")))
        if name == "grep":
            return _grep(args["pattern"], args.get("path"), args.get("file_glob"))
        if name == "find_files":
            return _find(args["pattern"], args.get("path"))
        if name == "todo":
            return _todo(args.get("todos") or [])
        if name == "web_search":
            return _web_search(args["query"], args.get("limit"))
        if name == "web_fetch":
            return _web_fetch(args["url"])
        if name == "save_memory":
            return _save_memory(args["text"])
        if name == "load_skill":
            return _load_skill(args["name"])
        if name == "save_skill":
            return _save_skill(args["name"], args["content"])
        if name == "delegate":
            return _delegate(args["task"], args.get("context"), args.get("model", "brain"),
                             bool(args.get("run_in_background")), should_stop)
        if name == "delegate_result":
            return _delegate_result(args.get("task_id"), args.get("wait_s", 0), should_stop)
        if name == "projects":
            act = args.get("action", "list")
            if act == "list":
                rows = ["- **%s**%s — код: %s" % (p["name"], " ← активный" if p["active"] else "", p["path"])
                        for p in projects.list()]
                return "Проекты:\n" + "\n".join(rows)
            if act == "create":
                if not args.get("name"):
                    return "ОШИБКА: укажи name (и путь path при желании)."
                created, msg = projects.create(args["name"], args.get("path"))
                return msg
            if act == "switch":
                if not args.get("name"):
                    return "ОШИБКА: укажи name."
                switched, msg = projects.switch(args["name"])
                if switched:
                    msg += "\nВНИМАНИЕ: ты теперь в другом проекте — другая память, скиллы и рабочая папка. Текущий диалог больше не относится к прежнему проекту; в ответе сообщи пользователю о переключении."
                return msg
            if act == "delete":
                return projects.delete(args.get("name", ""))
            return "Неизвестное действие: " + act
        if name == "cron":
            act = args.get("action", "list")
            if act == "add":
                return cron_mod.add(args.get("name", "job"), args.get("schedule", ""), args.get("prompt", ""))
            if act == "list":
                return cron_mod.fmt_jobs()
            if act == "remove":
                return cron_mod.remove(args.get("name", ""))
            if act == "toggle":
                return cron_mod.toggle(args.get("name", ""))
            if act == "run":
                return cron_mod.run_now(args.get("name", ""))
            return "Неизвестное действие: " + act
        return "Неизвестный инструмент: " + name
    except Stopped:
        raise                                  # Стоп — не «ошибка инструмента», агент его ловит
    except Exception as e:
        return "ОШИБКА инструмента %s: %s" % (name, e)
