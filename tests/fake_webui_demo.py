# -*- coding: utf-8 -*-
# Демо-стенд: веб-UI KLOD (порт 8766) против фейкового llama-server (18911), без реальных моделей.
# Режим фейка читается из файла $TMPDIR/klod_fake_mode.txt при каждом запросе:
#   demo   — сценарий: раздумья -> todo(3) -> write_file -> todo -> run_cmd -> todo -> длинный ответ
#   silent — 90 с тишины (префилл), затем текст
# Запуск: .venv/Scripts/python.exe -u tests/fake_webui_demo.py
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
from _sandbox import TEST_ROOT
from klod import config
TMP = os.path.join(os.environ.get("TMPDIR", os.path.expanduser("~/AppData/Local/Temp")), "klod_stop_test")
os.makedirs(TMP, exist_ok=True)
MODE_FILE = os.path.join(TMP, "klod_fake_mode.txt")
config.ROOT = TMP
config.CFG["brain_port"] = 18911
config.CFG["workdir"] = TMP
config.CFG["fast_model"] = None
config.CFG["n_ctx"] = 16384
from klod import projects
if "test_klod" not in [p["name"] for p in projects.list()]:
    projects.create("test_klod", TEST_ROOT)
projects.switch("test_klod"); projects.ensure_dirs(); projects.needs_reload()

calls = {"chat": 0}
def sse(o): return "data: " + json.dumps(o, ensure_ascii=False) + "\n\n"
def tool(name, args, cid): return sse({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": cid, "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}}]})
DONE = "data: [DONE]\n\n"
REASON = ["Сначала разберу задачу. ", "Пользователь просит проверить интерфейс. ", "Нужно составить план: сначала todo, ",
          "потом записать файл, потом выполнить команду. ", "Проверяю, какие инструменты доступны. ", "Всё ясно, действую по шагам. ",
          "Шаг первый — фиксирую план в todo, чтобы пользователь видел процент. ", "Теперь шаг второй — пишу файл. ",
          "Убеждаюсь, что путь корректный и папка существует. ", "Третий шаг — команда echo, проверяю вывод. ",
          "План выполнен, осталось написать ответ. ", "Формулирую итог для пользователя, коротко и по делу. "]
LONG = ("Проверка интерфейса завершена. " * 12 + "Всё работает: план, файлы и команды выполняются по шагам, а вы видите прогресс.")

class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _health(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def do_GET(self):
        if self.path == "/health": self._health()
        else: self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
    def _send(self, chunks):
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for ch in chunks:
            self.wfile.write(ch.encode()); self.wfile.flush(); time.sleep(0.12)
        self.wfile.write(DONE.encode()); self.wfile.flush()
    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0") or 0); raw = self.rfile.read(n)
        if self.path != "/v1/chat/completions":
            self.send_response(400); self.send_header("Content-Length", "0"); self.end_headers(); return
        try: mode = open(MODE_FILE, encoding="utf-8").read().strip()
        except Exception: mode = "demo"
        try:
            body = json.loads(raw)
        except Exception:
            body = {}
        # новый ход пользователя (только system + user) → сценарий начинается заново
        msgs = body.get("messages") or []
        print("FAKE chat #%d: %d messages, roles=%s" % (calls["chat"] + 1, len(msgs), [m.get("role") for m in msgs]), flush=True)
        if len(msgs) <= 2:
            calls["chat"] = 0
        calls["chat"] += 1; i = calls["chat"]
        try:
            if mode == "silent":
                time.sleep(90)
                self._send([sse({"choices": [{"delta": {"content": "Долго думал."}, "finish_reason": "stop"}]}),
                            sse({"choices": [], "usage": {"prompt_tokens": 9000, "completion_tokens": 4}})])
                return
            reason = lambda k: [sse({"choices": [{"delta": {"reasoning_content": t}}]}) for t in (REASON * 3)[:k]]
            if i == 1:   self._send(reason(14) + [tool("todo", {"todos": [{"task": "Составить план", "status": "in_progress"}, {"task": "Записать файл", "status": "pending"}, {"task": "Проверить команду", "status": "pending"}]}, "c1")])
            elif i == 2: self._send(reason(12) + [tool("write_file", {"path": os.path.join(TMP, "demo_ok.txt"), "content": "привет из демо"}, "c2")])
            elif i == 3: self._send(reason(6) + [tool("todo", {"todos": [{"task": "Составить план", "status": "done"}, {"task": "Записать файл", "status": "in_progress"}, {"task": "Проверить команду", "status": "pending"}]}, "c3")])
            elif i == 4: self._send(reason(8) + [tool("run_cmd", {"command": "echo demo-ok"}, "c4")])
            elif i == 5: self._send(reason(6) + [tool("todo", {"todos": [{"task": "Составить план", "status": "done"}, {"task": "Записать файл", "status": "done"}, {"task": "Проверить команду", "status": "in_progress"}]}, "c5")])
            elif i == 6:
                self._send(reason(24) + [sse({"choices": [{"delta": {"content": t + ". "}}]}) for t in LONG.split(". ")[:20]]
                           + [sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
                              sse({"choices": [], "usage": {"prompt_tokens": 8400, "completion_tokens": 160}})])
            elif i == 7:
                self._send(reason(4) + [tool("todo", {"todos": [{"task": "Составить план", "status": "done"}, {"task": "Записать файл", "status": "done"}, {"task": "Проверить команду", "status": "done"}]}, "c7")])
            else:
                self._send([sse({"choices": [{"delta": {"content": "Готово."}, "finish_reason": "stop"}]}),
                            sse({"choices": [], "usage": {"prompt_tokens": 8500, "completion_tokens": 2}})])
        except (ConnectionError, OSError):
            pass

fake = ThreadingHTTPServer(("127.0.0.1", 18911), Fake); fake.daemon_threads = True
threading.Thread(target=fake.serve_forever, daemon=True).start()
open(MODE_FILE, "w", encoding="utf-8").write("demo")
from klod import webui
print("DEMO READY http://127.0.0.1:8766  (режим фейка: %s)" % MODE_FILE, flush=True)
webui.run_server(8766)
