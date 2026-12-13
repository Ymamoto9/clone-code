# -*- coding: utf-8 -*-
"""Clone Code — интерфейс в нативном окне через pywebview.

Endpoints:
  GET  /              — UI
  GET  /vendor/...    — статика
  GET  /file?p=       — медиа из разрешённых папок (превью в чате)
  POST /api/send      — задача -> SSE-поток событий агента
  POST /api/answer    — ответ на вопрос ask_user
  POST /api/new       — новый диалог
  POST /api/upload    — файл (multipart) -> workdir/downloads, путь вернётся в ответе
  GET  /api/state     — busy, activity (чем занят агент сейчас), todos, модель, текущая сессия
  GET  /api/sessions  — список сохранённых диалогов (?archived=1 — архив)
  POST /api/resume    — загрузить диалог {id}
  POST /api/compact   — сжать контекст диалога в сводку
  POST /api/model     — сменить режим модели {mode: auto|fast|brain|custom:<имя>}
  POST /api/model/add    — добавить свою GGUF-модель {path}
  POST /api/model/remove — удалить свою модель {name}
  POST /api/stop      — прервать работу агента
  POST /api/steer     — дополнение посреди задачи {text}: перебить ход модели и скорректировать план
  POST /api/queue     — поставить задачу в очередь {text}: выполнится после текущей
  POST /api/autonomy  — режим автономности {mode: always_ask|ask_needed|never}
  POST /api/fs/pick   — системный диалог Windows «выбрать папку» {start} -> {path}
  POST /api/session/op — операции над диалогом {id, action: rename|pin|archive|delete|move, ...}
  GET  /api/session/export?id= — выгрузка диалога в .md (attachment)
  POST /api/project/op — операции над проектом {name, action: rename|delete|open, ...}
  GET  /api/fs/list   — браузер папок: {p} -> диски/подпапки (для выбора рабочей папки проекта)
  POST /api/fs/mkdir  — создать папку {path, name}
  POST /api/stt       — голосовой ввод: сырые float32 PCM 16к mono -> {"text"} (faster-whisper ru)
  GET  /api/feedback/status — состояние доставки отзывов и локальная папка отчётов
  POST /api/feedback  — идея, отзыв или автоматический отчёт об ошибке
  /api/gen/...        — режим «Генерация» (klod.gen): status, schema, gallery, job, preview;
                        POST start|restart|run|stop|upload|open|delete (без агента и без больших LLM)
  /api/gen/x/...      — расширения студии (klod.genext): batch/ (пакетная обработка папки),
                        models/ (докачка моделей), templates/ (шаблоны ComfyUI), prompts/ (мои шаблоны),
                        civitai/ (взрослый каталог моделей, работ и импорт промптов)
"""
import json, os, queue, re, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .agent import Agent, build_system
from .config import cfg, features
from . import tools
from . import history as hist
from . import projects
from . import cron as cron_mod

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

_state_lock = threading.RLock()
_state = {
    "agent": None,
    "busy": False,
    "ask_event": None,     # threading.Event
    "ask_answer": None,
    "model_mode": "auto",  # auto | fast | brain — начальное значение подхватится из config.json
    "activity": None,      # чем занят агент прямо сейчас (для /api/state: перезагрузка страницы, сторож)
}

MODEL_MODES = {
    "auto":  "Авто — короткое на 4B, сложное на 35B",
    "fast":  "Быстрая — всегда Qwen3-4B",
    "brain": "Мозг — всегда Qwen3.6-35B",
}

AUTONOMY_MODES = {
    "always_ask": "Спрашивать всегда — каждое меняющее действие с одобрения",
    "ask_needed": "По необходимости — рутина сама; команды/откаты/делегаты/проекты — с вопросом",
    "never":      "Полная автономия — всё делает сам, вопросы не задаются",
}

def init_autonomy():
    """Режим автономности из config.json -> живому агенту (если он уже создан)."""
    mode = cfg("autonomy", "never")
    if mode not in AUTONOMY_MODES:
        mode = "never"
    with _state_lock:
        ag = _state["agent"]
        if ag is not None:
            ag.autonomy = mode
    return mode

def set_autonomy(mode):
    """Сменить режим автономности, сохранить в config.json и применить к агенту."""
    if mode not in AUTONOMY_MODES:
        return False, "неизвестный режим: %s" % mode
    try:
        from .config import set_cfg
        set_cfg("autonomy", mode)
    except Exception as e:
        return False, "не сохранилось: %s" % e
    with _state_lock:
        ag = _state["agent"]
        if ag is not None:
            ag.autonomy = mode
    return True, AUTONOMY_MODES[mode]

def pick_folder(start=""):
    """Системный диалог выбора папки поверх приложения; пути передаются в UTF-8."""
    from . import windialogs
    return windialogs.pick_folder(start)

def custom_models():
    """Свои GGUF-модели из config.json: {имя: путь}."""
    return dict(cfg("custom_models", {}) or {})

def init_model_mode():
    with _state_lock:
        mode = cfg("model_mode", "auto")
        ok = mode in MODEL_MODES or (mode.startswith("custom:") and mode[7:] in custom_models())
        _state["model_mode"] = mode if ok else "auto"
        return _state["model_mode"]

def set_model_mode(mode):
    """Сменить режим модели (auto/fast/brain/custom:<имя>), сохранить в config.json и применить к агенту."""
    if mode in MODEL_MODES:
        msg = MODEL_MODES[mode]
    elif mode.startswith("custom:") and mode[7:] in custom_models():
        msg = "Своя модель — " + mode[7:]
    else:
        return False, "неизвестный режим: %s" % mode
    with _state_lock:
        old = _state["model_mode"]
        _state["model_mode"] = mode
        agent = _state["agent"]
    # смена одной своей модели на другую: порт 8903 занят старой — приберём
    if old.startswith("custom:") and old != mode:
        try:
            from . import server as srv
            srv.stop_custom()
        except Exception:
            pass
    try:
        from .config import set_cfg
        set_cfg("model_mode", mode)
    except Exception:
        pass
    if agent is not None:
        agent.model = mode
    return True, msg

def add_custom_model(path):
    """Добавить свою GGUF-модель в config.json. Возвращает (ok, имя|сообщение)."""
    path = os.path.normpath((path or "").strip())
    if not path.lower().endswith(".gguf") or not os.path.isfile(path):
        return False, "нужен существующий .gguf файл"
    name = os.path.splitext(os.path.basename(path))[0]
    models = custom_models()
    models[name] = path
    try:
        from .config import set_cfg
        set_cfg("custom_models", models)
    except Exception as e:
        return False, "не сохранилось: %s" % e
    return True, name

def remove_custom_model(name):
    """Удалить свою модель из списка; если активна — вернуть авто."""
    models = custom_models()
    if name not in models:
        return False, "нет модели «%s»" % name
    del models[name]
    try:
        from .config import set_cfg
        set_cfg("custom_models", models)
    except Exception as e:
        return False, "не сохранилось: %s" % e
    with _state_lock:
        if _state["model_mode"] == "custom:" + name:
            _state["model_mode"] = "auto"
            agent = _state["agent"]
            if agent is not None:
                agent.model = "auto"
    try:
        from .config import set_cfg
        set_cfg("model_mode", "auto")
    except Exception:
        pass
    return True, "модель «%s» удалена" % name

def allowed_media_dirs():
    dirs = [
        cfg("comfy_output").lower(),
        os.path.join(cfg("comfy_output"), "video").lower(),
        cfg("workdir").lower(),
        projects.project_path().lower(),
        projects.data_dir().lower(),
    ]
    try:                                   # результаты пакетной обработки могут лежать рядом с фото пользователя
        from . import genbatch
        dirs += genbatch.serving_dirs()
    except Exception:
        pass
    return dirs

MEDIA_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mp3", ".wav", ".txt", ".py", ".js", ".json",
             ".html", ".htm"}

# ---------- браузер папок (выбор рабочей папки проекта) ----------

def fs_drives():
    out = []
    if os.name == "nt":
        import string
        for c in string.ascii_uppercase:
            d = "%s:\\" % c
            if os.path.exists(d):
                out.append(d)
    else:
        out.append("/")
    return out

def fs_list(p, want_files=False, ext=None):
    """Список подпапок для пути p; p='' — корень (диски).
    want_files — вернуть ещё и файлы (для выбора GGUF-модели), ext — фильтр расширения («.gguf»)."""
    p = (p or "").strip()
    if not p:
        return {"ok": True, "path": "", "dirs": fs_drives(), "files": [], "parent": None}
    p = os.path.normpath(p)
    if not os.path.isdir(p):
        return {"ok": False, "msg": "нет такой папки: " + p}
    try:
        dirs = sorted((d for d in os.listdir(p) if os.path.isdir(os.path.join(p, d))),
                      key=str.lower)
    except (PermissionError, OSError) as e:
        return {"ok": False, "msg": "нет доступа: %s" % e}
    files = []
    if want_files:
        try:
            files = sorted(
                (f for f in os.listdir(p) if os.path.isfile(os.path.join(p, f))
                 and (not ext or f.lower().endswith(ext))),
                key=str.lower)
        except (PermissionError, OSError):
            files = []
    parent = os.path.dirname(p)
    if parent == p:
        parent = ""   # корень диска -> вверх = список дисков
    return {"ok": True, "path": p, "dirs": dirs, "files": files, "parent": parent}

def fs_mkdir(path, name):
    path = (path or "").strip()
    name = (name or "").strip()
    if not name or any(ch in name for ch in '\\/:*?"<>|'):
        return {"ok": False, "msg": "некорректное имя папки"}
    base = os.path.normpath(path) if path else ""
    if base and not os.path.isdir(base):
        return {"ok": False, "msg": "нет такой папки: " + base}
    new = os.path.join(base, name) if base else name
    try:
        os.makedirs(new)
    except OSError as e:
        return {"ok": False, "msg": "не создалось: %s" % e}
    return {"ok": True, "path": new}


def get_agent():
    with _state_lock:
        if _state["agent"] is None:
            _state["agent"] = Agent(ask_fn=web_ask, model=_state["model_mode"])
        return _state["agent"]

def web_ask(question, options):
    """Блокирует поток агента, пока пользователь не ответит в UI.
    Стоп (/api/stop) выставляет событию answer='(остановлено)' — агент не висит час."""
    ev = threading.Event()
    with _state_lock:
        _state["ask_event"] = ev
        _state["ask_answer"] = None
    put_sse({"type": "ask", "question": question, "options": options})
    deadline = time.time() + 3600
    while not ev.wait(0.5):
        # Кнопка Стоп во время вопроса: отпускаем агента (фронт закроет форму по 'done')
        with _state_lock:
            ag = _state["agent"]
        if ag is not None and getattr(ag, "stop_flag", False):
            break
        if time.time() > deadline:
            break
    with _state_lock:
        ans = _state["ask_answer"]
        _state["ask_event"] = None
        _state["ask_answer"] = None
    return ans or "(нет ответа)"

# ---------- SSE ----------

_sse_queues = []  # list of list-queues (только один активный клиент отправки)

def put_sse(ev):
    for q in list(_sse_queues):
        q.put(json.dumps(ev, ensure_ascii=False))

# ---------- «чем занят агент»: живое состояние по событиям (не только SSE-поток) ----------
def _activity_start(text="думаю…"):
    """Начало задачи: сбрасывает activity (его отдаёт /api/state — например, после F5 в окне)."""
    with _state_lock:
        now = time.time()
        _state["activity"] = {"phase": "status", "text": text, "step": 0, "max_step": 0,
                              "model": "", "gen": 0, "since": now, "started": now,
                              "tps": 0.0, "stream_phase": "", "prompt_tokens": 0,
                              "think_tail": "", "stopping": False}

def _activity_feed(ev):
    """Обновляет _state["activity"] по событию агента. Детали инструмента (args) отдаются как есть —
    форматирование на клиенте (TOOL_META), чтобы не дублировать подписи в Python."""
    t = ev.get("type")
    with _state_lock:
        a = _state.get("activity")
        if not a:
            return
        now = time.time()
        if t == "deadline":
            a["until"] = ev["until"]
        elif t == "step":
            a.update({"phase": "think", "text": "думаю…", "step": ev.get("n", 0),
                      "max_step": ev.get("max", 0), "model": ev.get("model", ""),
                      "gen": 0, "since": now, "tps": 0.0, "stream_phase": "", "think_tail": ""})
            a.pop("tool", None)
            a.pop("args", None)
        elif t == "thinking":
            tail = (a.get("think_tail") or "") + str(ev.get("s") or "")
            a["think_tail"] = tail[-400:]
        elif t == "progress":
            writing = bool(ev.get("content"))
            a.update({"phase": "text" if writing else "think",
                      "text": "пишу ответ…" if writing else "думаю…",
                      "gen": ev.get("gen", a.get("gen", 0)),
                      "tps": ev.get("tps", 0.0),
                      "stream_phase": ev.get("phase", ""),
                      "prompt_tokens": ev.get("prompt_tokens", a.get("prompt_tokens", 0))})
        elif t == "text":
            a.update({"phase": "text", "text": "пишу ответ…", "think_tail": ""})
        elif t == "tool":
            a.update({"phase": "tool", "tool": ev.get("name"), "args": ev.get("args") or {},
                      "text": str(ev.get("name")), "since": now, "think_tail": ""})
        elif t == "tool_result":
            a.update({"phase": "think", "text": "думаю…", "since": now, "think_tail": ""})
        elif t == "status":
            a.update({"phase": "status", "text": str(ev.get("s", "")), "since": now, "think_tail": ""})
        elif t == "ask":
            a.update({"phase": "ask", "text": "жду ответа пользователя", "since": now})
        elif t == "done":
            a.update({"phase": "done", "text": "готово", "since": now})

def scan_media(text):
    """Ищет пути к медиа в тексте результата инструмента."""
    out = []
    for tok in text.replace("\n", " ").split():
        tok = tok.strip(".,;()")
        if os.path.isfile(tok):
            ext = os.path.splitext(tok)[1].lower()
            if ext in MEDIA_EXT and tok not in out:
                out.append(tok)
    return out

# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # тишина в консоль
        pass

    def handle_one_request(self):
        try:
            return super().handle_one_request()
        except (ConnectionError, BrokenPipeError):
            raise
        except Exception as exc:
            from . import feedback
            feedback.capture_exception("http:" + urllib.parse.urlparse(self.path).path, exc,
                                       {"method": self.command})
            try:
                self._json({"ok": False, "msg": "Внутренняя ошибка. Отчёт сохранён."}, 500)
            except Exception:
                pass

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/gen/x/"):          # расширения студии: пакеты, докачка моделей, шаблоны
            from . import genext
            return genext.handle_get(self, path, parsed)
        if path.startswith("/api/gen/"):            # режим «Генерация»: картинки, правка, коллаж, видео
            from . import gen
            return gen.handle_get(self, path, parsed)
        if path == "/":
            with open(os.path.join(WEB_DIR, "index.html"), "rb") as f:
                self._send(200, f.read())
        elif path.startswith(("/vendor/", "/demo/")) or path in ("/style.css", "/workspace.css", "/app.js", "/gen.js", "/gen.css",
                                                                   "/gen_ext.js", "/gen_ext.css", "/gen_shoot.js", "/gen_shoot.css",
                                                                   "/gen_editor.js", "/gen_editor.css", "/gen_topics.js", "/gen_topics.css",
                                                                   "/gen_lab.js", "/gen_lab.css",
                                                                   "/feedback.js", "/feedback.css"):
            fp = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
            if not fp.startswith(WEB_DIR) or not os.path.isfile(fp):
                return self._send(404, b"not found")
            ct = {"js": "text/javascript", "css": "text/css", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                  "png": "image/png", "webp": "image/webp", "json": "application/json"}.get(
                      fp.rsplit(".", 1)[-1].lower(), "application/octet-stream")
            with open(fp, "rb") as f:
                self._send(200, f.read(), ct)
        elif path == "/file":
            q = urllib.parse.parse_qs(parsed.query)
            fp = os.path.normpath(q.get("p", [""])[0])
            ok = any(fp.lower().startswith(d) for d in allowed_media_dirs())
            if not ok or not os.path.isfile(fp):
                return self._send(404, b"not found")
            ext = fp.rsplit(".", 1)[-1].lower()
            ct = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
                  "gif": "image/gif", "svg": "image/svg+xml", "mp4": "video/mp4", "webm": "video/webm",
                  "html": "text/html; charset=utf-8", "htm": "text/html; charset=utf-8",
                  "txt": "text/plain; charset=utf-8", "css": "text/css", "js": "text/javascript; charset=utf-8",
                  "json": "application/json"}.get(ext, "application/octet-stream")
            with open(fp, "rb") as f:
                self._send(200, f.read(), ct)
        elif path == "/api/update/status":
            from . import updater
            return updater.handle_get(self, path)
        elif path == "/api/feedback/status":
            from . import feedback
            self._json(feedback.status())
        elif path == "/api/state":
            with _state_lock:
                busy = _state["busy"]
                agent = _state["agent"]
                activity = dict(_state["activity"]) if _state.get("activity") else None   # копия: агент правит её из своего потока
            self._json({
                "busy": busy,
                "last_outcome": _state.get("last_outcome"),
                "todos": agent.todos.copy() if agent else [],
                "model": os.path.basename(cfg("brain_model") or "").replace(".gguf", "") or "Скачать модель",
                "model_mode": _state["model_mode"],
                "model_modes": MODEL_MODES,
                "autonomy": agent.autonomy if agent else cfg("autonomy", "never"),
                "autonomy_modes": AUTONOMY_MODES,
                "queued": len(agent._queued_msgs) if agent else 0,
                "custom_models": [{"name": k, "path": v} for k, v in custom_models().items()],
                "session_id": agent.session_id if agent else None,
                "usage": agent.last_usage if agent else None,
                "activity": activity,
                "stopping": bool(activity and activity.get("stopping")),
                "messages": len(agent.messages) if agent else 0,
                "skills": tools.skills_list(),
                "project": projects.active(),
                "projects": projects.list(),
                "features": {**features(), "studio": True},  # локальные инструменты не требуют ComfyUI
            })
        elif path == "/api/sessions":
            q = urllib.parse.parse_qs(parsed.query)
            qs = (q.get("q", [""])[0] or "").strip()
            if len(qs) >= 2:
                self._json(hist.search(qs, limit=40))     # поиск по заголовку И тексту, по всем проектам
            elif q.get("tree", ["0"])[0] == "1":
                self._json(hist.tree(archived=q.get("archived", ["0"])[0] == "1"))
            else:
                self._json(hist.lst(archived=q.get("archived", ["0"])[0] == "1",
                                    project=(q.get("project", [None])[0] or None)))
        elif path == "/api/session/export":
            q = urllib.parse.parse_qs(parsed.query)
            sid = q.get("id", [""])[0]
            md, err = hist.export_md(sid, project=(q.get("project", [None])[0] or None))
            if err:
                return self._send(404, err.encode("utf-8"))
            body = md.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition",
                             "attachment; filename=session_%s.md" % sid)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/projects":
            self._json(projects.list())
        elif path == "/api/fs/list":
            q = urllib.parse.parse_qs(parsed.query)
            self._json(fs_list(q.get("p", [""])[0],
                               want_files=q.get("files", ["0"])[0] == "1",
                               ext=q.get("ext", [None])[0]))
        elif path == "/api/cron":
            self._json(cron_mod.load_jobs())
        else:
            self._send(404, b"not found")

    def do_POST(self):
        if self.path.startswith("/api/gen/x/"):     # расширения студии (klod.genext)
            from . import genext
            return genext.handle_post(self)
        if self.path.startswith("/api/gen/"):
            from . import gen
            return gen.handle_post(self)
        if self.path == "/api/update/start":
            from . import updater
            return updater.handle_post(self, self.path)
        if self.path == "/api/feedback":
            from . import feedback
            return feedback.handle_post(self)
        if self.path == "/api/feedback/open":
            from . import feedback
            try:
                return self._json(feedback.open_reports())
            except OSError as exc:
                return self._json({"ok": False, "msg": "Не удалось открыть папку: %s" % exc}, 500)
        if self.path == "/api/send":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length)) if length > 0 else None
                text = body.get("text") if isinstance(body, dict) else None
            except ValueError:
                text = None
            if not isinstance(text, str) or not text.strip():
                return self._json({"error": "Нужен текст сообщения"}, 400)
            minutes = body.get("minutes", 0)
            if type(minutes) is not int or not 0 <= minutes <= 1440:
                return self._json({"error": "Укажите от 1 до 1440 минут или 0 без таймера"}, 400)
            q = queue.Queue()

            def finish_request():
                if q in _sse_queues:
                    _sse_queues.remove(q)
                with _state_lock:
                    _state["busy"] = False
                    _state["activity"] = None
                q.put(None)

            def worker():
                result = {"type": "done", "text": "", "outcome": "complete"}
                try:
                    def on_event(ev):
                        if ev.get("type") == "done":
                            result.update(outcome="complete")
                            result.update(ev)
                            put_sse(dict(result, type="task_end"))
                            return
                        ev = dict(ev)
                        _activity_feed(ev)
                        if ev.get("type") == "tool_result" and ev.get("preview"):
                            files = scan_media(ev["preview"])
                            if files:
                                ev["files"] = files
                        put_sse(ev)
                    ag = get_agent()
                    batch = ag.drain_queue()   # застрявшие с прошлого раза — раньше нового текста
                    batch.append(text)
                    for i, t in enumerate(batch):
                        if i:
                            _activity_start("задача из очереди…")
                            put_sse({"type": "queue_run", "text": t})
                        if minutes and i == len(batch) - 1:
                            ag.run_timed(t, on_event, minutes)
                        else:
                            ag.run_stream(t, on_event)
                    while True:                # очередь могла пополниться во время задачи
                        more = ag.drain_queue()
                        if not more:
                            break
                        for t in more:
                            _activity_start("задача из очереди…")
                            put_sse({"type": "queue_run", "text": t})
                            ag.run_stream(t, on_event)
                except Exception as e:
                    from . import feedback
                    feedback.capture_exception("agent", e)
                    result.update(outcome="error", text="Ошибка: %s" % e)
                    put_sse({"type": "status", "s": result["text"]})
                finally:
                    with _state_lock:
                        _state["last_outcome"] = result["outcome"]
                    put_sse(result)
                    finish_request()

            with _state_lock:
                if _state["busy"]:
                    return self._json({"error": "busy"}, 409)
                _state["busy"] = True
            try:
                _activity_start("думаю…")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                _sse_queues.append(q)
                threading.Thread(target=worker, daemon=True).start()
            except Exception:
                finish_request()
                raise
            # качаем очередь в сокет (блокирующе — паузы между событиями нормальны)
            try:
                while True:
                    item = q.get(timeout=7200)
                    if item is None:
                        break
                    self.wfile.write(("data:" + item + "\n\n").encode())
                    self.wfile.flush()
            except Exception:
                pass
        elif self.path == "/api/model":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            ok, msg = set_model_mode(body.get("mode", ""))
            self._json({"ok": ok, "msg": msg, "mode": _state["model_mode"]})
        elif self.path == "/api/session/op":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            sid = body.get("id", "")
            act = body.get("action", "")
            proj = body.get("src") or None      # проект, где лежит диалог (для дерева — любой)
            if act == "rename":
                ok, msg = hist.rename(sid, body.get("title", ""), project=proj)
            elif act == "pin":
                ok, msg = hist.set_flag(sid, "pinned", bool(body.get("value")), project=proj)
            elif act == "archive":
                ok, msg = hist.set_flag(sid, "archived", bool(body.get("value")), project=proj)
            elif act == "delete":
                ok, msg = hist.delete(sid, project=proj)
            elif act == "move":
                ok, msg = hist.move(sid, body.get("project", ""), src=proj)
            else:
                return self._json({"ok": False, "msg": "unknown action"}, 400)
            self._json({"ok": ok, "msg": msg})
        elif self.path == "/api/project/op":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            act = body.get("action", "")
            name = body.get("name", "")
            if act == "rename":
                with _state_lock:
                    if _state["busy"]:
                        return self._json({"ok": False, "msg": "Агент занят"}, 409)
                    new, msg = projects.rename(name, body.get("new_name", ""))
                    ok = bool(new)
                    agent = _state["agent"]
                    if ok and projects.active() == new and agent:
                        agent.project = new
                        agent.system = build_system()
                        agent.messages[0] = {"role": "system", "content": agent.system}
            elif act == "delete":
                msg = projects.delete(name)
                ok = msg.startswith("Проект «") and "удалён" in msg
            elif act == "open":
                target = projects.data_dir(name) if body.get("target") == "data" \
                    else projects.project_path(name)
                if not os.path.isdir(target):
                    return self._json({"ok": False, "msg": "нет папки: " + target}, 400)
                if os.name == "nt":
                    os.startfile(target)   # noqa: PTH — открыть в проводнике
                    ok, msg = True, "Открыл папку: %s" % target
                else:
                    ok, msg = False, "нет проводника на этой системе"
            else:
                return self._json({"ok": False, "msg": "unknown action"}, 400)
            self._json({"ok": ok, "msg": msg})
        elif self.path == "/api/model/add":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            ok, name = add_custom_model(body.get("path", ""))
            self._json({"ok": ok, "msg": name,
                        "name": name if ok else None,
                        "custom_models": [{"name": k, "path": v} for k, v in custom_models().items()]})
        elif self.path == "/api/model/remove":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            ok, msg = remove_custom_model(body.get("name", ""))
            self._json({"ok": ok, "msg": msg, "mode": _state["model_mode"]})
        elif self.path == "/api/answer":
            length = int(self.headers.get("Content-Length", 0))
            text = json.loads(self.rfile.read(length).decode())["text"]
            with _state_lock:
                if _state["ask_event"] is not None:
                    _state["ask_answer"] = text
                    _state["ask_event"].set()
            self._json({"ok": True})
        elif self.path == "/api/new":
            with _state_lock:
                if _state["busy"]:
                    return self._json({"error": "busy"}, 409)
                if _state["agent"] is not None:
                    _state["agent"].reset()
            self._json({"ok": True})
        elif self.path == "/api/project/switch":
            length = int(self.headers.get("Content-Length", 0))
            name = json.loads(self.rfile.read(length).decode())["name"]
            with _state_lock:
                if _state["busy"]:
                    return self._json({"error": "busy"}, 409)
                switched, msg = projects.switch(name)
                if not switched:
                    return self._json({"ok": False, "msg": msg}, 400)
                _state["agent"] = None
            self._json({"ok": True, "msg": msg, "project": projects.active()})
        elif self.path == "/api/project/create":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            created, msg = projects.create(body.get("name", ""), body.get("path"))
            if not created:
                return self._json({"ok": False, "msg": msg}, 400)
            self._json({"ok": True, "msg": msg, "name": created})
        elif self.path == "/api/fs/mkdir":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            self._json(fs_mkdir(body.get("path", ""), body.get("name", "")))
        elif self.path == "/api/cron/add":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            msg = cron_mod.add(body.get("name", "job"), body.get("schedule", ""), body.get("prompt", ""))
            self._json({"ok": not msg.startswith("ОШИБКА"), "msg": msg})
        elif self.path == "/api/cron/op":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            act = body.get("action")
            fn = {"remove": cron_mod.remove, "toggle": cron_mod.toggle,
                  "run": cron_mod.run_now}.get(act)
            if fn is None:
                return self._json({"ok": False, "msg": "unknown action"}, 400)
            self._json({"ok": True, "msg": fn(body.get("name", ""))})
        elif self.path == "/api/stt":
            length = int(self.headers.get("Content-Length", 0))
            if length > 20 * 2**20:          # ~5 минут речи — дальше явно мусор
                return self._json({"ok": False, "msg": "слишком длинная запись"}, 413)
            body = self.rfile.read(length)
            try:
                from . import stt
                text = stt.transcribe_pcm(body)
                self._json({"ok": True, "text": text})
            except Exception as e:
                self._json({"ok": False, "msg": str(e)}, 500)
        elif self.path == "/api/upload":
            ctype = self.headers.get("Content-Type", "")
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            fn = self._parse_upload_filename(ctype, body)
            dl = os.path.join(projects.data_dir(), "downloads")
            os.makedirs(dl, exist_ok=True)
            saved = os.path.join(dl, "%d_%s" % (int(time.time()), fn or "file.bin"))
            data = self._parse_upload_data(ctype, body)
            with open(saved, "wb") as f:
                f.write(data)
            self._json({"ok": True, "path": saved})
        elif self.path == "/api/autonomy":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            ok, msg = set_autonomy(body.get("mode", ""))
            self._json({"ok": ok, "msg": msg,
                        "mode": cfg("autonomy", "never") if ok else None})
        elif self.path == "/api/steer":
            length = int(self.headers.get("Content-Length", 0))
            text = ((json.loads(self.rfile.read(length).decode()).get("text")) or "").strip()
            with _state_lock:
                busy, agent = _state["busy"], _state["agent"]
            if agent is None or not busy:
                return self._json({"ok": False, "busy": False,
                                   "msg": "агент не работает — отправь как обычную задачу"}, 409)
            agent.steer(text)
            put_sse({"type": "steer", "text": text})
            self._json({"ok": True})
        elif self.path == "/api/queue":
            length = int(self.headers.get("Content-Length", 0))
            text = ((json.loads(self.rfile.read(length).decode()).get("text")) or "").strip()
            if not text:
                return self._json({"ok": False, "msg": "пустой текст"}, 400)
            with _state_lock:
                busy, agent = _state["busy"], _state["agent"]
            if agent is None or not busy:
                return self._json({"ok": False, "busy": False,
                                   "msg": "агент не работает — отправь как обычную задачу"}, 409)
            n = agent.queue_msg(text)
            put_sse({"type": "queued", "text": text, "n": n})
            self._json({"ok": True, "n": n})
        elif self.path == "/api/fs/pick":
            # Нативный проводник Windows: блокирует поток обработчика, пока пользователь
            # не выберет папку (ThreadingHTTPServer — другие запросы не ждут)
            start = ""
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length:
                    start = json.loads(self.rfile.read(length).decode()).get("start") or ""
            except Exception:
                start = ""
            picked = pick_folder(start)
            self._json({"ok": bool(picked), "path": picked})
        elif self.path == "/api/stop":
            with _state_lock:
                agent = _state["agent"]
                ev = _state["ask_event"]
                a = _state.get("activity")
                if ev is not None:          # агент ждал ответа на вопрос — отпускаем его
                    _state["ask_answer"] = "(остановлено пользователем)"
                    try:
                        ev.set()
                    except Exception:
                        pass
                if a is not None:
                    a["stopping"] = True
            stopped = False
            if agent is not None:
                agent.stop()                # флаг + обрыв соединения с моделью; инструменты получают should_stop
                stopped = True
            if cron_mod.stop_current():
                stopped = True
            if stopped:
                self._json({"ok": True, "msg": "останавливаю…"})
            else:
                self._json({"ok": False})
        elif self.path == "/api/compact":
            with _state_lock:
                if _state["busy"]:
                    return self._json({"error": "busy"}, 409)
                _state["busy"] = True
            _activity_start("сжимаю контекст диалога в сводку…")
            try:
                msg = get_agent().compact()
                self._json({"ok": True, "msg": msg})
            except Exception as e:
                self._json({"ok": False, "msg": str(e)})
            finally:
                with _state_lock:
                    _state["busy"] = False
                    _state["activity"] = None
        elif self.path == "/api/resume":
            length = int(self.headers.get("Content-Length", 0))
            sid = json.loads(self.rfile.read(length).decode())["id"]
            with _state_lock:
                if _state["busy"]:
                    return self._json({"error": "busy"}, 409)
                msgs = hist.load(sid)
                if msgs is None:
                    return self._json({"error": "not found"}, 404)
                agent = get_agent()
                agent.resume(msgs)
                agent.session_id = sid
            self._json({"ok": True, "messages": [m for m in msgs if m["role"] != "system"]})
        else:
            self._json({"error": "unknown"}, 404)

    def _parse_upload_filename(self, ctype, body):
        m = re.search(rb'filename="([^"]+)"', body)
        if m:
            return os.path.basename(m.group(1).decode("utf-8", "replace"))
        return None

    def _parse_upload_data(self, ctype, body):
        m = re.search(r'boundary=(.+)', ctype)
        if not m:
            return body
        boundary = ("--" + m.group(1)).encode()
        parts = body.split(boundary)
        for p in parts[1:-1]:
            i = p.find(b"\r\n\r\n")
            if i >= 0:
                return p[i + 4:].rstrip(b"\r\n")
        return body

def _apply_window_icon(icon_path, timeout=15.0):
    """Ставим нашу .ico в окно pywebview (WM_SETICON) — иначе на панели задач
    торчит затычка pythonw.exe (у uv-питона нет встроенной иконки)."""
    if os.name != "nt" or not os.path.isfile(icon_path):
        return
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    end = time.time() + timeout
    hwnd = None
    while time.time() < end and not hwnd:
        hwnd = user32.FindWindowW(None, "Clone Code")
        if not hwnd:
            time.sleep(0.2)
    if not hwnd:
        return
    IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
    WM_SETICON, ICON_SMALL, ICON_BIG = 0x80, 0, 1
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.SendMessageW.restype = ctypes.c_ssize_t
    small = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
    big = user32.LoadImageW(None, icon_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
    if small:
        user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small)
    if big:
        user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big)

def _start_extensions():
    """Отложенный старт расширений студии: продолжить ночной пакет, который прервал
    перезапуск программы (если у пакета включено «продолжать после перерыва»)."""
    time.sleep(4)
    try:
        from . import genbatch
        genbatch.maybe_resume()
    except Exception:
        pass


def run_server(port=8765):
    from . import server as srv
    srv_inst = ThreadingHTTPServer(("127.0.0.1", port), Handler)   # порт занят -> OSError, процесс уйдёт, никого не убив
    srv.OWNS_MODELS = True      # этот инстанс реально держит порт — при закрытии убить все модели (пользователь так привык)
    srv_inst.serve_forever()

def _webview_storage_path(software_rendering=False):
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = "WebView2-safe" if software_rendering else "WebView2"
    path = os.path.join(root, "CloneCode", folder)
    os.makedirs(path, exist_ok=True)
    return path


def _configure_webview(software_rendering=False):
    args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "").split()
    required = ["--use-fake-ui-for-media-stream"]
    if software_rendering:
        required += ["--disable-gpu", "--disable-gpu-compositing"]
    args += [arg for arg in required if arg not in args]
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = " ".join(args)


def _run_native_window(url, icon_path, load_timeout=15.0, software_rendering=False):
    """Открыть нативное окно; False означает, что нужна повторная попытка."""
    import webview
    _configure_webview(software_rendering)
    storage_path = _webview_storage_path(software_rendering)
    window = webview.create_window("Clone Code", url, width=1280, height=830,
                                   background_color="#121212", text_select=True)
    failed = threading.Event()

    def watch_load():
        if window.events.loaded.wait(load_timeout) or window.events.closed.is_set():
            return
        failed.set()
        from . import feedback
        feedback.capture_exception("window:webview-load",
                                   TimeoutError("WebView2 не загрузил интерфейс за %d с" % load_timeout),
                                   {"timeout_s": load_timeout,
                                    "software_rendering": software_rendering})
        try:
            window.destroy()
        except Exception as e:
            print("Не удалось закрыть пустое окно WebView2: %s" % e)

    def started():
        threading.Thread(target=watch_load, daemon=True, name="webview-load-watch").start()
        _apply_window_icon(icon_path)

    webview.start(func=started, gui="edgechromium", private_mode=False,
                  storage_path=storage_path, icon=icon_path)
    return not failed.is_set()


def _show_native_window_error():
    text = ("Windows не смогла запустить окно Clone Code после двух попыток.\n\n"
            "Восстановите Microsoft Edge WebView2 Runtime через параметры Windows "
            "и запустите Clone Code снова. Подробности сохранены в локальном отчёте.")
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Clone Code — ошибка запуска", 0x10)
    else:
        print(text)


_native_process = None
_native_process_lock = threading.RLock()
_native_closing = threading.Event()


def _close_native_window():
    _native_closing.set()
    with _native_process_lock:
        process = _native_process
    if process is not None and process.poll() is None:
        process.terminate()


def _open_native_window(url, icon_path, load_timeout=15.0):
    """Каждая попытка живёт в отдельном процессе, чтобы сбой .NET/WebView2 не портил повтор."""
    import subprocess
    import sys
    from . import feedback
    global _native_process
    _native_closing.clear()
    entry = os.path.join(os.path.dirname(WEB_DIR), "klod.py")
    for software_rendering in (False, True):
        attempt_url = url
        if software_rendering:
            attempt_url += ("&" if "?" in url else "?") + "native-retry=1"
        command = [sys.executable, entry, "app-window", attempt_url, icon_path,
                   str(load_timeout), "1" if software_rendering else "0"]
        try:
            process = subprocess.Popen(command, cwd=os.path.dirname(entry))
            with _native_process_lock:
                _native_process = process
            try:
                code = process.wait()
            finally:
                with _native_process_lock:
                    if _native_process is process:
                        _native_process = None
            if code == 0 or _native_closing.is_set():
                return True
            if code != 2:
                feedback.capture_exception("window:webview-process",
                                           RuntimeError("Процесс окна завершился с кодом %s" % code),
                                           {"software_rendering": software_rendering})
        except Exception as e:
            print("Не удалось запустить нативное окно: %s" % e)
            feedback.capture_exception("window:webview-start", e,
                                       {"software_rendering": software_rendering})
    _show_native_window_error()
    return False


def _native_window_child(url, icon_path, load_timeout, software_rendering):
    from . import feedback
    try:
        loaded = _run_native_window(url, icon_path, load_timeout, software_rendering)
    except Exception as e:
        feedback.capture_exception("window:webview-start", e,
                                   {"software_rendering": software_rendering})
        loaded = False
    return 0 if loaded else 2


def main():
    import os, threading
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CloneCode.App")
        except Exception:
            pass
    # Микрофон разрешается только локальному нативному окну WebView2.
    projects.ensure_dirs()
    from . import feedback
    feedback.install_exception_hooks()
    feedback.start_retry_worker()
    init_model_mode()
    init_autonomy()
    cron_mod.start_scheduler(notify_fn=lambda ev: put_sse(ev))
    os.makedirs(cfg("workdir"), exist_ok=True)
    port = 8765
    t = threading.Thread(target=run_server, args=(port,), daemon=True)
    t.start()
    threading.Thread(target=_start_extensions, daemon=True, name="gen-ext-start").start()
    url = "http://127.0.0.1:%d" % port
    print("Clone Code UI:", url)
    icon_path = os.path.join(os.path.dirname(WEB_DIR), "icon.ico")
    _open_native_window(url, icon_path)
    # окно закрыли: убить все локальные модели и завершить процесс
    # (os._exit — чтобы не-демон потоки не держали процесс без окна)
    from . import server as srv
    srv.kill_all()
    os._exit(0)
