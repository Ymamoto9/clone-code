# -*- coding: utf-8 -*-
"""E2E-тест быстрого роутинга: авто-ответ лёгкой моделью и эскалация на мозг.

Запуск: python test_fast_router.py  (реальный llama-server не нужен)
Сценарий A: быстрый ответ текстом -> мозг НЕ вызывается.
Сценарий B: быстрая модель зовёт инструмент -> эскалация, мозг отвечает.
Сценарий C: delegate с model=fast ходит только в fast-порт.
Сценарий D: model=fast крутит цикл инструментов на fast-порту.
"""
import json, sys, threading, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from klod import config
TMP = os.path.join(os.environ.get("TMPDIR", os.path.expanduser("~/AppData/Local/Temp")), "klod_e2e_fast")
os.makedirs(TMP, exist_ok=True)
config.ROOT = TMP   # set_cfg пишет ВЕСЬ конфиг в ROOT/config.json — уводим запись в TMP, чтобы тест не портил настоящий config.json
config.CFG["workdir"] = TMP
config.CFG["fast_model"] = "E:/fake/fast.gguf"   # непустой триггерит роутинг; сервера фейковые
config.CFG["fast_port"] = 18902
config.CFG["brain_port"] = 18900

SSE_TOOL = lambda name, args, tcid: (
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"%s","function":{"name":"%s","arguments":%s}}]}}]}\n\n'
    % (tcid, name, json.dumps(json.dumps(args)))
)
SSE_TEXT = "data: %s\n\n" % json.dumps({"choices": [{"delta": {"content": "Два плюс два — четыре."}}]}) + "data: [DONE]\n\n"
SSE_BRAIN = "data: %s\n\n" % json.dumps({"choices": [{"delta": {"content": "Большая модель отвечает."}}]}) + "data: [DONE]\n\n"

# режим fast-сервера: "text" -> ответ текстом, "tool" -> tool_call,
# список -> по порядку для цикла инструментов
mode = {"fast": "text"}

class Fake(BaseHTTPRequestHandler):
    """brain (18900): всегда текст. fast (18902): режим mode."""
    log_message = lambda self, *a: None
    def _sse(self, chunks):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(sum(len(c) for c in chunks)))
        self.end_headers()
        for c in chunks:
            self.wfile.write(c.encode())
    def _health(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def do_GET(self):
        if self.path == "/health": self._health()
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        port = self.server.server_address[1]
        if port == config.CFG["brain_port"]:
            calls["brain"] += 1
            self._sse([SSE_BRAIN])
            return
        calls["fast"] += 1
        m = mode["fast"]
        if isinstance(m, list):
            m, mode["fast"] = (m[0], m[1:] if len(m) > 1 else m[-1:])
        if m == "tool":
            self._sse([SSE_TOOL("grep", {"pattern": "x"}, "call_f%d" % calls["fast"])])
        else:
            self._sse([SSE_TEXT])

srv = ThreadingHTTPServer(("127.0.0.1", config.CFG["brain_port"]), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
srv2 = ThreadingHTTPServer(("127.0.0.1", config.CFG["fast_port"]), Fake)
threading.Thread(target=srv2.serve_forever, daemon=True).start()

from klod.agent import Agent

calls = {"brain": 0, "fast": 0}
events = []

# --- сценарий A: короткий простой вопрос с чистого листа -> только fast ---
a = Agent(ask_fn=lambda q, o: "ok")
final = a.run_stream("2+2?", lambda e: events.append(e))
print("A FINAL:", final)
print("A calls:", dict(calls))
assert "четыре" in final, "быстрая модель не ответила"
assert calls["fast"] == 1 and calls["brain"] == 0, "мозг не должен был запускаться"

# --- сценарий A2: короткая догонка в том же диалоге -> тоже fast (роутер по длине вопроса) ---
final2 = a.run_stream("а что такое 2+2?", lambda e: events.append(e))
print("A2 calls:", dict(calls))
assert calls["fast"] == 2 and calls["brain"] == 0, "короткая догонка должна уйти в fast"

# --- сценарий A3: длинный вопрос -> сразу мозг (fast_max_question) ---
long_q = "Проанализируй архитектуру и напиши план рефакторинга: " + "очень длинное описание задачи " * 30
final3 = a.run_stream(long_q, lambda e: events.append(e))
print("A3 calls:", dict(calls))
assert calls["brain"] == 1, "длинный вопрос должен уйти в мозг"

# --- сценарий B: fast зовёт инструмент -> эскалация в мозг ---
mode["fast"] = "tool"
b = Agent(ask_fn=lambda q, o: "ok")
finalb = b.run_stream("найди строку x в файлах", lambda e: events.append(e))
print("B FINAL:", finalb)
print("B calls:", dict(calls))
assert calls["fast"] == 3 and calls["brain"] == 2, "эскалация не сработала"
assert "Большая модель" in finalb, "ответ должен прийти от мозга"

# --- сценарий C: delegate с model=fast ---


def _delegate_fast():
    from klod.tools import _delegate
    return _delegate("сколько будет 2+2", None, "fast")

mode["fast"] = "text"
res = _delegate_fast()
print("C RESULT:", res[:80])
assert calls["fast"] == 4 and calls["brain"] == 2, "delegate(fast) должен ходить в fast-порт"
assert "четыре" in res, "delegate(fast) не получил ответ"

# --- сценарий D: fast_forced субагент крутит цикл инструментов на fast-порту ---
open(os.path.join(TMP, "x.txt"), "w", encoding="utf-8").write("x")
mode["fast"] = ["tool", "text"]
d = Agent(ask_fn=lambda q, o: "ok", model="fast")
finald = d.run_stream("найди x", lambda e: events.append(e))
print("D calls:", dict(calls), "FINAL:", finald[:60])
assert calls["fast"] == 6 and calls["brain"] == 2, "цикл на fast-порту не пошёл"
assert "четыре" in finald, "fast-цикл не завершился текстом"

print("ALL FAST-ROUTER TESTS PASSED")
