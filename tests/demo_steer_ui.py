# -*- coding: utf-8 -*-
"""Демо-стенд для UI-теста v3.9: фейковый llama (:18956) + webui (:18765).
Сценарий фейка: запрос с «[Дополнение пользователя ПОСРЕДИ задачи]» -> короткий ответ;
любой другой -> план (todo) + медленный стрим ~20с + финал. Полная изоляция config."""
import json, os, shutil, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import klod.config as config
TMP = tempfile.mkdtemp(prefix="klod_demo_")
config.ROOT = TMP
config.CFG = dict(config.CFG)
config.CFG["fast_model"] = None            # авто-роутинг всегда на «мозг» (фейк)
FAKE_PORT = 18956
config.CFG["brain_port"] = FAKE_PORT

CODE = os.path.join(TMP, "code")
DATA = os.path.join(TMP, "data")
os.makedirs(CODE); os.makedirs(DATA)

import klod.projects as projects
projects.data_dir = lambda name=None: DATA
projects.project_path = lambda name=None: CODE
projects.active = lambda: "demo"
projects.needs_reload = lambda: False
projects.list = lambda: [{"name": "demo", "path": CODE, "active": True}]
projects.ensure_dirs = lambda: None

import klod.history as hist
hist.save = lambda msgs, sid=None, project=None: sid or "demo"
hist.lst = lambda **k: []
hist.tree = lambda **k: []

import klod.server as srv
srv._alive = lambda port: True
srv.touch = lambda: None
for nm in ("start_brain", "start_fast", "start_custom", "start_vlm"):
    setattr(srv, nm, lambda *a, **k: None)
srv.OWNS_MODELS = False
srv.kill_all = lambda *a, **k: None

import klod.cron as cron_mod
cron_mod.start_scheduler = lambda notify_fn=None: None

# ---------- фейковый llama ----------
def sse_bytes(chunks_json):
    out = "".join("data: " + json.dumps(c, ensure_ascii=False) + "\n\n" for c in chunks_json)
    return (out + "data: [DONE]\n\n").encode()

LOGF = open(os.path.join(TMP, "demo.log"), "w", encoding="utf-8")
def LOG(s):
    LOGF.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), s))
    LOGF.flush()

print("TMP=" + TMP, flush=True)

class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        last_role = "user"
        last_user = ""
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode())
            for m in reversed(body.get("messages", [])):
                if m.get("role") in ("user", "tool"):
                    last_role = m.get("role")
                    if last_role == "user":
                        last_user = m.get("content") or ""
                    break
        except Exception as e:
            LOG("parse error: %r" % e)
        LOG("req: role=%s %r" % (last_role, last_user[:80]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            if "[Дополнение пользователя ПОСРЕДИ задачи]" in last_user:
                self.wfile.write(sse_bytes([
                    {"choices": [{"delta": {"content": "Принял дополнение — скорректировал план."}, "finish_reason": None}]},
                    {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                ]))
                self.wfile.flush()
                LOG("-> быстрый ответ на дополнение")
                return
            if last_role == "user":
                # первый ход задачи: план (todo-вызов), [DONE] строго в конце всего стрима!
                todo = json.dumps({"todos": [
                    {"task": "изучить условия", "status": "done"},
                    {"task": "основная работа", "status": "in_progress"},
                    {"task": "финальная проверка", "status": "pending"}]}, ensure_ascii=False)
                self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"tool_calls": [
                    {"index": 0, "id": "call_1", "type": "function",
                     "function": {"name": "todo", "arguments": todo}}]}, "finish_reason": None}]}) + "\n\n").encode())
                self.wfile.write(("data: " + json.dumps({"choices": [
                    {"delta": {}, "finish_reason": "tool_calls"}]}) + "\n\n").encode())
                self.wfile.flush()
                LOG("-> план отдал, жду результат инструмента")
                return
            # второй ход: «работаю» медленно и финал
            for i in range(50):
                self.wfile.write(("data: " + json.dumps(
                    {"choices": [{"delta": {"content": "работаю %d " % i}, "finish_reason": None}]}) + "\n\n").encode())
                self.wfile.flush()
                time.sleep(0.4)
            self.wfile.write(("data: " + json.dumps({"choices": [
                {"delta": {"content": " Задача выполнена."}, "finish_reason": None}]}) + "\n\n").encode())
            self.wfile.write(("data: " + json.dumps({"choices": [
                {"delta": {}, "finish_reason": "stop"}]}) + "\n\ndata: [DONE]\n\n").encode())
            self.wfile.flush()
            LOG("-> стрим закончен (20с)")
        except Exception as e:
            LOG("stream error: %r" % e)

fake = ThreadingHTTPServer(("127.0.0.1", FAKE_PORT), FakeHandler)
threading.Thread(target=fake.serve_forever, daemon=True).start()

from klod import webui
PORT = 18765
t = threading.Thread(target=webui.run_server, args=(PORT,), daemon=True)
t.start()
time.sleep(1.0)
srv.OWNS_MODELS = False
srv.kill_all = lambda *a, **k: None
print("READY http://127.0.0.1:%d" % PORT, flush=True)
print("LOGEND", flush=True)
time.sleep(600)   # стенд живёт 10 минут, потом гаснет
os._exit(0)
