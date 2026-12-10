# -*- coding: utf-8 -*-
"""Тесты кнопки Стоп и прозрачности выполнения (без реальных моделей).

Запуск: .venv/Scripts/python.exe tests/test_stop_progress.py

Фейковый llama-server на порту 18910 (режимы задаёт MODE["m"]):
  slow_prefill   — 8 секунд не присылает НИЧЕГО (заголовки тоже) — как префилл большого контекста
  slow_reason    — бесконечно шлёт reasoning-чанки по одному в 0.2 с
  tool_cmd       — первый ход: tool_call run_cmd «python -c sleep(30)», затем текст
  tool_ask       — первый ход: tool_call ask_user, затем текст
  normal         — первый ход: tool_call todo, затем текст

Проверяется:
  1. Стоп во время префилла      — run_stream завершается < 3 с, финал «(остановлено пользователем)»
  2. Стоп во время генерации     — то же + были progress-события с tps > 0 и phase == "gen", thinking был
  3. Стоп во время длинной команды — процесс убит, tools.Stopped -> StopRun, финал «остановлено»
  4. Стоп во время ask_user       — агент не ждёт ответа
  5. Без стопа всё как раньше     — todo + текст, финал = текст модели
  6. Субагент: стоп родителя останавливает и субагента
  7. Веб: POST /api/stop во время задачи -> SSE-поток закрывается, busy = False, stopping = True
  8. /api/state отдаёт activity с tps/phase/think_tail/stopping
"""
import io, json, os, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
from _sandbox import TEST_ROOT
from klod import config
TMP = os.path.join(os.environ.get("TMPDIR", os.path.expanduser("~/AppData/Local/Temp")), "klod_stop_test")
os.makedirs(TMP, exist_ok=True)
config.ROOT = TMP                   # не трогаем рабочий config.json
config.CFG["brain_port"] = 18910
config.CFG["workdir"] = TMP
config.CFG["fast_model"] = None     # быстрый роутинг выключен
config.CFG["n_ctx"] = 16384

from klod import projects
if "test_klod" not in [p["name"] for p in projects.list()]:
    projects.create("test_klod", TEST_ROOT)
projects.switch("test_klod")
projects.ensure_dirs()
projects.needs_reload()             # погасить флаг переключения проекта

from klod import agent as agent_mod, tools, webui
from klod.agent import Agent, StopRun

FAILS = []
def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + str(info)[:400]) if (info and not cond) else ""))
    if not cond:
        FAILS.append(name)

# ------------------------------------------------------------------ фейковый llama-server
MODE = {"m": "slow_reason"}
calls = {"chat": 0}
CLIENT_GONE = {"n": 0}    # сколько раз сервер увидел обрыв соединения клиентом

def sse(obj):
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"
def TOOL(name, args, cid):
    return sse({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": cid,
             "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}}]})
DONE = "data: [DONE]\n\n"

class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _health(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers()
        self.wfile.write(b"ok")
    def do_GET(self):
        if self.path == "/health":
            self._health()
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        if self.path != "/v1/chat/completions" or not body.get("stream"):
            self.send_response(400); self.send_header("Content-Length", "0"); self.end_headers()
            return
        m, i = MODE["m"], calls["chat"] + 1
        calls["chat"] = i
        if m == "slow_prefill":
            time.sleep(8)                                   # префилл: тишина 8 секунд
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()                              # HTTP/1.0: до закрытия соединения
            if m == "slow_reason" or (m == "slow_prefill" and i == 1):
                k = 0
                while True:                                 # вечно «размышляем», пока клиент не оборвёт
                    self.wfile.write(sse({"choices": [{"delta": {"reasoning_content": "шаг %d. " % k}}]}).encode())
                    self.wfile.flush()
                    k += 1
                    time.sleep(0.2)
            if m == "tool_cmd" and i == 1:
                self.wfile.write(TOOL("run_cmd", {"command": '"%s" -c "import time; time.sleep(30)"' % sys.executable}, "c1").encode())
            elif m == "tool_ask" and i == 1:
                self.wfile.write(TOOL("ask_user", {"question": "Какой цвет?", "options": ["красный", "синий"]}, "c1").encode())
            elif m == "normal" and i == 1:
                self.wfile.write(TOOL("todo", {"todos": [{"task": "Шаг один", "status": "in_progress"},
                                                         {"task": "Шаг два", "status": "pending"}]}, "c1").encode())
            else:
                self.wfile.write(sse({"choices": [{"delta": {"content": "Всё сделано."}, "finish_reason": "stop"}]}).encode())
                self.wfile.write(sse({"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 4}}).encode())
            self.wfile.write(DONE.encode())
            self.wfile.flush()
        except (ConnectionError, OSError):
            CLIENT_GONE["n"] += 1                            # клиент (агент) оборвал сокет — так и должно быть

srv_fake = ThreadingHTTPServer(("127.0.0.1", 18910), Fake)
srv_fake.daemon_threads = True
threading.Thread(target=srv_fake.serve_forever, daemon=True).start()
time.sleep(0.3)

def run_agent(ask_fn=None, stop_after=None, pred=None, max_wait=20):
    """Гонит Agent.run_stream в потоке; stop_after = (сек) или pred(event) -> True вызывает stop().
    Возвращает (события, финал, длительность)."""
    ag = Agent(ask_fn)
    evs, out = [], {}
    def on_event(ev):
        evs.append(dict(ev))
        if pred and pred(ev) and not ag.stop_flag:
            ag.stop()
    def go():
        out["t0"] = time.time()
        try:
            out["final"] = ag.run_stream("тест", on_event)
        except Exception as e:
            out["err"] = repr(e)
    th = threading.Thread(target=go, daemon=True)
    th.start()
    if stop_after is not None:
        time.sleep(stop_after)
        ag.stop()
    th.join(max_wait)
    out["alive"] = th.is_alive()
    out["dur"] = time.time() - (out.get("t0") or time.time())
    out["stop_flag"] = ag.stop_flag
    return ag, evs, out

def types(evs, t):
    return [e for e in evs if e.get("type") == t]

# ------------------------------------------------------------------ 1. префилл
print("\n== 1. Стоп во время префилла (сервер молчит)")
MODE["m"] = "slow_prefill"; calls["chat"] = 0; CLIENT_GONE["n"] = 0
ag, evs, out = run_agent(stop_after=1.0)
prog = types(evs, "progress")
check("префилл: run_stream вернулся < 3 с (было %.1f с)" % out["dur"], not out["alive"] and out["dur"] < 3, out)
check("префилл: финал «(остановлено пользователем)»", out.get("final") == "(остановлено пользователем)", out.get("final"))
check("префилл: status «остановлено пользователем»", any(e.get("s") == "остановлено пользователем" for e in types(evs, "status")))
check("префилл: done-событие пришло", bool(types(evs, "done")))
check("префилл: progress-события шли во время тишины (%d)" % len(prog), len(prog) >= 1, prog)
check("префилл: phase == 'prefill' в progress", prog and prog[-1].get("phase") == "prefill", prog[-1:] )
check("префилл: флаг стопа сброшен после завершения", out["stop_flag"] is False, out["stop_flag"])
check("префилл: соединение с сервером закрыто (агент не держит запрос)", ag._cur_conn is None and ag._cur_sock is None, (ag._cur_conn, ag._cur_sock))

# ------------------------------------------------------------------ 2. генерация
print("\n== 2. Стоп во время генерации (бесконечные размышления)")
MODE["m"] = "slow_reason"; calls["chat"] = 0
ag, evs, out = run_agent(stop_after=2.5)
prog = types(evs, "progress")
check("генерация: run_stream вернулся < 4 с (было %.1f с)" % out["dur"], not out["alive"] and out["dur"] < 4, out)
check("генерация: финал «(остановлено пользователем)»", out.get("final") == "(остановлено пользователем)", out.get("final"))
check("генерация: thinking-события шли (%d)" % len(types(evs, "thinking")), len(types(evs, "thinking")) >= 3)
check("генерация: progress с tps > 0", any((e.get("tps") or 0) > 0 for e in prog), [(e.get("gen"), e.get("tps")) for e in prog])
check("генерация: progress с phase == 'gen'", any(e.get("phase") == "gen" for e in prog), prog[-1:])
check("генерация: prompt_tokens в progress > 0", prog and (prog[-1].get("prompt_tokens") or 0) > 0, prog[-1:])

# ------------------------------------------------------------------ 3. длинная команда
print("\n== 3. Стоп во время длинной команды run_cmd (sleep 30)")
MODE["m"] = "tool_cmd"; calls["chat"] = 0
ag, evs, out = run_agent(pred=lambda e: e.get("type") == "tool" and e.get("name") == "run_cmd")
check("run_cmd: run_stream вернулся < 6 с (было %.1f с)" % out["dur"], not out["alive"] and out["dur"] < 6, out)
check("run_cmd: финал «(остановлено пользователем)»", out.get("final") == "(остановлено пользователем)", out.get("final"))
# процесс-«спящая Python» убит?
try:
    import subprocess
    ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                         "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                         "Where-Object { $_.CommandLine -like '*time.sleep(30)*' } | Measure-Object | Select -Expand Count"],
                        capture_output=True, text=True, timeout=30).stdout.strip()
    check("run_cmd: дочерний процесс убит (живых: %s)" % ps, ps in ("", "0"), ps)
except Exception as e:
    check("run_cmd: дочерний процесс убит", False, repr(e))

# ------------------------------------------------------------------ 4. ask_user
print("\n== 4. Стоп во время ask_user")
MODE["m"] = "tool_ask"; calls["chat"] = 0
asked = threading.Event()
def ask_fn(q, opts):
    asked.set()
    time.sleep(3600)              # «фронт» никогда не ответит — только Стоп должен освободить агента
    return "красный"
ag, evs, out = run_agent(ask_fn=ask_fn, pred=lambda e: e.get("type") == "tool" and e.get("name") == "ask_user")
check("ask_user: tool-событие ask_user пришло", any(e.get("type") == "tool" and e.get("name") == "ask_user" for e in evs), [e.get("type") for e in evs])
check("ask_user: агент завершился < 4 с после Стопа (было %.1f с)" % out["dur"], not out["alive"] and out["dur"] < 4, out)
check("ask_user: финал «(остановлено пользователем)»", out.get("final") == "(остановлено пользователем)", out.get("final"))

# ------------------------------------------------------------------ 5. обычный ход
print("\n== 5. Без стопа: todo + текст")
MODE["m"] = "normal"; calls["chat"] = 0
ag, evs, out = run_agent()
check("normal: финал = текст модели", out.get("final") == "Всё сделано.", out.get("final"))
check("normal: state-событие с todo и text-события", any(e.get("type") == "state" and e.get("todos") for e in evs) and bool(types(evs, "text")), [e["type"] for e in evs])
check("normal: usage сохранён в done", (types(evs, "done") or [{}])[0].get("usage", {}).get("prompt") == 120, types(evs, "done"))

# ------------------------------------------------------------------ 6. субагент
print("\n== 6. Субагент: стоп родителя останавливает делегата")
class SubAgent(Agent):
    def run_stream(self, text, on_event):
        n = 0
        while not self._parent_stop():
            n += 1
            time.sleep(0.05)
        on_event({"type": "status", "s": "sub stopped after %d" % n})
        return "sub stopped"
_orig_Agent = agent_mod.Agent
agent_mod.Agent = SubAgent
flag = {"v": False}
res = {}
th = threading.Thread(target=lambda: res.update(r=tools._delegate("подзадача", should_stop=lambda: flag["v"], run_in_background=True)), daemon=True)
th.start()
time.sleep(0.8)
flag["v"] = True
th.join(5)
import re
m = re.search(r"id=(d\d+)", str(res.get("r", "")))
rec = tools._DELEGATES.get(m.group(1)) if m else None
t_wait = time.time()
while rec and not rec.get("done") and time.time() - t_wait < 3:   # субагент замечает флаг за <= 0.1 с
    time.sleep(0.05)
check("delegate: субагент остановлен флагом родителя (< 3 с)", not th.is_alive() and rec and rec.get("done") and "sub stopped" in str(rec.get("result", "")), (th.is_alive(), res, rec))
agent_mod.Agent = _orig_Agent

# ------------------------------------------------------------------ 7. веб /api/stop
print("\n== 7. Веб: POST /api/stop")
webui._state["agent"] = Agent(ask_fn=webui.web_ask)
MODE["m"] = "slow_reason"; calls["chat"] = 0
threading.Thread(target=lambda: webui.run_server(8766), daemon=True).start()
time.sleep(1.0)
sse_lines = []
def reader():
    req = urllib.request.Request("http://127.0.0.1:8766/api/send", data=json.dumps({"text": "тест"}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            for raw in r:
                sse_lines.append(raw.decode("utf-8", "replace").strip())
    except Exception as e:
        sse_lines.append("ERR " + repr(e))
rd = threading.Thread(target=reader, daemon=True)
rd.start()
time.sleep(2.5)
st = json.load(urllib.request.urlopen("http://127.0.0.1:8766/api/state", timeout=10))
a = st.get("activity") or {}
check("веб: /api/state busy=True и activity с tps/phase", st.get("busy") and a.get("phase") in ("think", "text", "status", "tool") and "tps" in a, st)
check("веб: think_tail появился до стопа", bool(a.get("think_tail")), a)
r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8766/api/stop", data=b"{}", method="POST"), timeout=10)
d = json.loads(r.read().decode())
check("веб: /api/stop -> ok", d.get("ok") is True, d)
time.sleep(0.3)
st2 = json.load(urllib.request.urlopen("http://127.0.0.1:8766/api/state", timeout=10))
check("веб: после /api/stop агент останавливается (stopping=True или уже busy=False)", st2.get("stopping") is True or st2.get("busy") is False, st2.get("stopping"))
rd.join(8)
body = "\n".join(sse_lines)
check("веб: SSE-поток закрылся после стопа (%d строк)" % len(sse_lines), not rd.is_alive() and "ERR" not in body, body[-300:])
check("веб: в SSE есть status «остановлено пользователем» и done", "остановлено пользователем" in body and '"done"' in body, body[-400:])
st3 = json.load(urllib.request.urlopen("http://127.0.0.1:8766/api/state", timeout=10))
check("веб: busy=False после стопа", st3.get("busy") is False, st3.get("busy"))

print("\n" + ("ВСЁ ПРОШЛО" if not FAILS else "ПРОВАЛЫ: " + ", ".join(FAILS)))
sys.stdout.flush()
os._exit(0 if not FAILS else 1)
