# -*- coding: utf-8 -*-
"""E2E-тест v2: агент + инструменты + сессии + compact против ФЕЙКОВОГО мозга (SSE).

Запуск: python test_e2e_v2.py  (реальный llama-server не нужен)
Фейковый сервер на порту 18900 отдаёт заранее scripted ответы:
  вызов 1 -> tool_call todo
  вызов 2 -> tool_call write_file
  вызов 3 -> финальный текст
  compact -> обычный (не-стрим) ответ со сводкой
"""
import json, sys, threading, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tests._sandbox import TEST_ROOT
from klod import config
TMP = os.path.join(os.environ.get("TMPDIR", os.path.expanduser("~/AppData/Local/Temp")), "klod_e2e")
os.makedirs(TMP, exist_ok=True)
config.ROOT = TMP   # ВАЖНО: set_cfg пишет ВЕСЬ конфиг в ROOT/config.json — уводим запись в TMP, чтобы тест не портил настоящий config.json
config.CFG["brain_port"] = 18900
config.CFG["workdir"] = TMP
config.CFG["fast_model"] = None  # в этом сценарии быстрый роутинг выключен
from klod import projects
_prev_active = projects.active()
# v3: сессии лежат в данных активного проекта — уводим тест в отдельный проект
if "test_klod" not in [p["name"] for p in projects.list()]:
    projects.create("test_klod", TEST_ROOT)
projects.switch("test_klod")
projects.ensure_dirs()
projects.needs_reload()   # погасить флаг «проект переключён», чтобы он не сбросил план в конце run_stream

FAKE_PORT = 18900
calls = {"chat": 0, "compact": 0}

SSE_TOOL = lambda name, args, tcid: (
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"%s","function":{"name":"%s","arguments":%s}}]}}]}\n\n'
    % (tcid, name, json.dumps(json.dumps(args)))
)
SSE_TEXT = "data: %s\n\n" % json.dumps({"choices": [{"delta": {"content": "Готово, файл создан и проверен."}}]}) + "data: [DONE]\n\n"

class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _health(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def do_GET(self):
        if self.path == "/health": self._health()
        else: self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        if self.path == "/v1/chat/completions" and body.get("stream"):
            calls["chat"] += 1
            i = calls["chat"]
            if i == 1:
                chunks = [SSE_TOOL("todo", {"todos": [{"task": "Создать файл", "status": "in_progress"}]}, "call_1")]
            elif i == 2:
                chunks = [SSE_TOOL("write_file", {"path": os.path.join(TMP, "e2e_ok.txt"), "content": "работает"}, "call_2")]
            else:
                chunks = [SSE_TEXT]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(sum(len(c) for c in chunks)))
            self.end_headers()
            for c in chunks:
                self.wfile.write(c.encode())
        elif self.path == "/v1/chat/completions":
            calls["compact"] += 1
            out = json.dumps({"choices": [{"message": {"role": "assistant", "content": "Сводка: создавали файл."}}]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()

srv = ThreadingHTTPServer(("127.0.0.1", FAKE_PORT), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()

from klod.agent import Agent
from klod import tools

events = []
a = Agent(ask_fn=lambda q, o: "вариант 1")
final = a.run_stream("Создай файл", lambda e: events.append(e))
print("FINAL:", final)
print("TOOL CALLS (fake):", calls["chat"], "| compact:", calls["compact"])
print("TODOS:", tools.TODOS)
print("EVENT TYPES:", [e["type"] for e in events])
ok_file = os.path.join(TMP, "e2e_ok.txt")
print("FILE EXISTS:", os.path.isfile(ok_file), open(ok_file, encoding="utf-8").read() if os.path.isfile(ok_file) else "")

assert "Готово" in final, "нет финального текста"
assert calls["chat"] == 3, "ожидались 3 вызова модели"
assert os.path.isfile(ok_file), "файл не создан"
assert tools.TODOS and tools.TODOS[0]["task"] == "Создать файл", "todo не сработал"
types = [e["type"] for e in events]
assert "tool" in types and "tool_result" in types and "state" in types and "done" in types
assert a.session_id and os.path.isfile(os.path.join(projects.data_dir(), "sessions", a.session_id + ".json")), "сессия не сохранена"

# compact
msg = a.compact()
print("COMPACT:", msg)
assert calls["compact"] == 1 and "сжат" in msg.lower()
assert len(a.messages) == 3 and a.messages[1]["content"].startswith("[Сводка")

# resume-круг: история без system
saved = json.load(open(os.path.join(projects.data_dir(), "sessions", a.session_id + ".json"), encoding="utf-8"))
assert all(m["role"] != "system" for m in saved["messages"])
a.resume(saved["messages"])
assert a.messages[0]["role"] == "system"

# edit_file
p = os.path.join(TMP, "e2e_ok.txt")
r = tools.execute("edit_file", {"path": p, "old_string": "работает", "new_string": "работает v2"}, None)
assert "OK" in r and "v2" in open(p, encoding="utf-8").read(), "edit_file: " + r
r2 = tools.execute("edit_file", {"path": p, "old_string": "нет такого", "new_string": "x"}, None)
assert "ОШИБКА" in r2
print("EDIT OK, session:", a.session_id)

# grep / find_files / skills / memory
tools.execute("save_memory", {"text": "тестовый факт"}, None)
assert os.path.isfile(os.path.join(projects.data_dir(), "memory.md"))
tools.execute("save_skill", {"name": "Test Skill", "content": "шаг 1"}, None)
assert tools.execute("load_skill", {"name": "test-skill"}, None).startswith("шаг 1")
g = tools.execute("grep", {"pattern": "v2", "path": TMP}, None)
assert "v2" in g, "grep: " + g
f = tools.execute("find_files", {"pattern": "*.txt", "path": TMP}, None)
assert "e2e_ok.txt" in f, "find: " + f
print("ALL E2E v2 CHECKS PASSED")
projects.switch(_prev_active)   # вернуть проект, который был активен до теста
