# -*- coding: utf-8 -*-
"""Тесты v3.9: автономность (гейт инструментов), стиринг посреди задачи, очередь,
файл состояния задачи и продолжение после компакта. Без реальных моделей —
фейковый llama-server на свободном порту (SSE), как в test_stop_progress.py.

Изоляция: config.ROOT -> tmp (set_cfg не пишет реальный config.json), projects/
history/server подменены. Запуск: .venv/Scripts/python.exe tests/test_steer_queue_autonomy.py
"""
import io, json, os, shutil, socket, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import klod.config as config
TMP = tempfile.mkdtemp(prefix="klod_steer_")
config.ROOT = TMP                                # set_cfg будет писать в tmp
config.CFG = dict(config.CFG)                    # не мутируем общий CFG тестового процесса
CODE = os.path.join(TMP, "code")
DATA = os.path.join(TMP, "data")
os.makedirs(CODE, exist_ok=True)
os.makedirs(DATA, exist_ok=True)

import klod.projects as projects
projects.data_dir = lambda name=None: DATA
projects.project_path = lambda name=None: CODE
projects.active = lambda: "test"
projects.needs_reload = lambda: False

import klod.history as hist
hist.save = lambda msgs, sid=None, project=None: sid or "sess_test"

import klod.server as srv
srv._alive = lambda port: True
srv.touch = lambda: None
srv.start_brain = lambda abort_check=None: None
srv.start_fast = lambda abort_check=None: None
srv.start_custom = lambda name, abort_check=None: None
srv.start_vlm = lambda *a, **k: None
srv.stop_brain = lambda: False
srv.stop_fast = lambda: False
srv.stop_vlm = lambda: False
srv.stop_custom = lambda: False
srv.OWNS_MODELS = False
srv.kill_all = lambda *a, **k: None              # atexit не тронет живые модели юзера

from klod.agent import Agent

# ---------- фейковый llama-server ----------

REQUESTS = []            # разобранные тела запросов
SCRIPT = []              # список callable(body) -> (bytes, ctype) по индексу запроса
_IDX = [0]
_LOCK = threading.Lock()

def sse_tool(name, args):
    """SSE-ответ с одним вызовом инструмента."""
    arg = json.dumps(args, ensure_ascii=False)
    chunks = [
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": name, "arguments": arg}}]}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    ]
    out = "".join("data: " + json.dumps(c, ensure_ascii=False) + "\n\n" for c in chunks)
    return (out + "data: [DONE]\n\n").encode()

def sse_text(text, delay=0.0, n_chunks=8, on_first=None):
    """SSE-ответ текстом; delay — пауза между чанками (для медленного стрима)."""
    step = max(1, len(text) // n_chunks)
    parts = [text[i:i + step] for i in range(0, len(text), step)] or [""]
    out = []
    for i, p in enumerate(parts):
        c = {"choices": [{"delta": {"content": p}, "finish_reason": None}]}
        out.append("data: " + json.dumps(c, ensure_ascii=False) + "\n\n")
        if delay:
            time.sleep(delay)
        if i == 0 and on_first:
            on_first()
    return ("".join(out) + "data: [DONE]\n\n").encode()

def json_reply(content):
    return (json.dumps({"choices": [{"message": {"content": content}}]},
                       ensure_ascii=False).encode(), "application/json")

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length).decode())
        with _LOCK:
            i = _IDX[0]
            _IDX[0] += 1
        REQUESTS.append(body)
        fn = SCRIPT[i] if i < len(SCRIPT) else (lambda b: json_reply("(нет сценария)"))
        try:
            res = fn(body)
        except Exception as e:                    # BrokenPipe от оборванного стирингом стрима
            return
        if isinstance(res, tuple):
            data, ctype = res
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:                                     # bytes -> SSE
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(res)
                self.wfile.flush()
            except Exception:
                pass

def start_fake():
    srv_inst = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv_inst.serve_forever, daemon=True).start()
    return srv_inst

def reset_script(*fns):
    REQUESTS.clear()
    SCRIPT[:] = list(fns)
    _IDX[0] = 0

def run_agent(ag, text):
    """run_stream в фоне; возвращает (финал, события)."""
    events = []
    done = threading.Event()
    def on_event(ev):
        events.append(ev)
    box = {}
    def run():
        box["final"] = ag.run_stream(text, on_event)
        done.set()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    ok = done.wait(90)
    return ok, box.get("final", ""), events

# ---------- проверки ----------

PASS = []
LOGF = open(os.path.join(TMP, "test_log.txt"), "w", encoding="utf-8")
def check(name, cond, detail=""):
    PASS.append((name, bool(cond), detail))
    line = ("PASS " if cond else "FAIL ") + name + ((" — " + str(detail)[:200]) if detail and not cond else "")
    print(line, flush=True)
    LOGF.write(line + "\n")
    LOGF.flush()

def main():
    fake = start_fake()
    config.CFG["brain_port"] = fake.server_port
    config.CFG["fast_model"] = None
    config.CFG["autocompact"] = 2.0            # автокомпакт в тесте не срабатывает

    # --- 1. Стиринг посреди задачи: ход прерван, дополнение в контексте, задача жива ---
    ev_req2 = threading.Event()
    ag = Agent(ask_fn=lambda q, o: "(нет ответа)", model="brain")
    reset_script(
        lambda b: sse_tool("todo", {"todos": [
            {"task": "шаг А", "status": "done"},
            {"task": "шаг Б", "status": "in_progress"}]}),
        lambda b: sse_text("работаю по плану А " * 60, delay=0.2, on_first=ev_req2.set),
        lambda b: sse_text("Готово преждевременно."),
        lambda b: sse_tool("todo", {"todos": [{"task": "шаг А", "status": "done"}, {"task": "шаг Б", "status": "done"}]}),
        lambda b: sse_text("Готово с учётом дополнения."),
    )
    th = threading.Thread(target=lambda: run_agent(ag, "Сделай задачу А"), daemon=True)
    events_box = {}
    done_ev = threading.Event()
    def on_ev_collect():
        pass
    # запускаем со сбором событий
    evs = []
    def run_it():
        events_box["final"] = ag.run_stream("Сделай задачу А",
                                            lambda ev: evs.append(ev))
        done_ev.set()
    th = threading.Thread(target=run_it, daemon=True)
    th.start()
    ok_wait = ev_req2.wait(15)
    check("стиринг: второй запрос пошёл", ok_wait)
    time.sleep(0.8)                            # стрим успел отдать несколько чанков
    r = ag.steer("СМЕНИ ПЛАН: теперь делай Б")
    check("стиринг: steer() вернул True", r is True)
    th.join(60)
    check("стиринг: задача ДОЖИЛА и завершилась", done_ev.is_set() and not ag.stop_flag)
    final = events_box.get("final", "")
    check("стиринг: финал не «остановлено» и не ошибка",
          final == "Готово с учётом дополнения.", final)
    check("незакрытый план вызывает продолжение", any("план не завершён" in e.get("s", "") for e in evs))
    inj = [rq for rq in REQUESTS
           if any("[Дополнение пользователя ПОСРЕДИ задачи] СМЕНИ ПЛАН" in (m.get("content") or "")
                  for m in rq.get("messages", []))]
    check("стиринг: дополнение попало в повторный запрос", len(inj) >= 1,
          "запросов: %d" % len(REQUESTS))
    state = open(os.path.join(DATA, "TASK_STATE.md"), encoding="utf-8").read()
    check("state-файл: цель задачи записана", "Сделай задачу А" in state)
    check("state-файл: план и прогресс записаны", "шаг А" in state and "шаг Б" in state)
    check("state-файл: дополнение записано", "СМЕНИ ПЛАН" in state)

    # --- 2. Автономность never: ask_user авто-отвечается, ask_fn НЕ вызывается ---
    ag2 = Agent(ask_fn=lambda q, o: (_asks.append(q), "нет ответа")[1], model="brain")
    ag2.autonomy = "never"
    _asks = []
    reset_script(
        lambda b: sse_tool("ask_user", {"question": "Что дальше?", "options": ["А", "Б"]}),
        lambda b: sse_text("Решил сам, продолжаю."),
    )
    ok, final, evs2 = run_agent(ag2, "работай")
    check("never: задача завершилась", ok and "Решил сам" in final, final)
    check("never: ask_fn не звался (авто-ответ)", len(_asks) == 0)
    tr = [m for m in ag2.messages if m.get("role") == "tool"]
    check("never: авто-ответ ушёл модели как результат инструмента",
          any("полной автономии" in (m.get("content") or "") for m in tr))

    # --- 3. Автономность always_ask + «Отклонить»: команда не выполняется ---
    gate_file = os.path.join(TMP, "gate_deny.txt")
    ag3 = Agent(ask_fn=lambda q, o: (_asks3.append(q), "Отклонить")[1], model="brain")
    ag3.autonomy = "always_ask"
    _asks3 = []
    reset_script(
        lambda b: sse_tool("run_cmd", {"command": 'cmd /c echo GATE_RAN > "%s"' % gate_file}),
        lambda b: sse_text("Принял отказ."),
    )
    ok, final, evs3 = run_agent(ag3, "выполни команду")
    check("always_ask: вопрос о действии задан", len(_asks3) == 1, _asks3[:1])
    check("always_ask: задача продолжилась после отказа", ok and "Принял отказ" in final, final)
    tr3 = [m for m in ag3.messages if m.get("role") == "tool"]
    check("always_ask: результат-отказ ушёл модели",
          any("ОТКЛОНИЛ" in (m.get("content") or "") for m in tr3))
    time.sleep(0.5)
    check("always_ask: команда реально НЕ выполнялась", not os.path.exists(gate_file))

    # --- 4. Автономность ask_needed + «Разрешить»: рутинное (todo) само, run_cmd с вопросом ---
    ag4 = Agent(ask_fn=lambda q, o: (_asks4.append(q), "Разрешить")[1], model="brain")
    ag4.autonomy = "ask_needed"
    _asks4 = []
    reset_script(
        lambda b: sse_tool("todo", {"todos": [{"task": "рутина", "status": "pending"}]}),
        lambda b: sse_tool("run_cmd", {"command": "echo GATE_OK"}),
        lambda b: sse_tool("todo", {"todos": [{"task": "рутина", "status": "done"}]}),
        lambda b: sse_text("Сделано."),
    )
    ok, final, evs4 = run_agent(ag4, "план и команда")
    check("ask_needed: вопрос задан ровно на run_cmd", len(_asks4) == 1
          and "run_cmd" in _asks4[0], _asks4)
    tr4 = [m for m in ag4.messages if m.get("role") == "tool"]
    check("ask_needed: разрешённая команда выполнилась",
          any("GATE_OK" in (m.get("content") or "") for m in tr4))

    # --- 5. Очередь: порядок, drain, очистка при stop() ---
    ag5 = Agent(ask_fn=lambda q, o: "ок", model="brain")
    n1 = ag5.queue_msg("первая")
    n2 = ag5.queue_msg("вторая")
    check("очередь: счётчик растёт", n1 == 1 and n2 == 2)
    check("очередь: порядок сохранён", ag5.drain_queue() == ["первая", "вторая"])
    check("очередь: drain опустошает", ag5.drain_queue() == [])
    ag5.queue_msg("умрёт вместе со стопом")
    ag5.stop()
    check("очередь: stop() всё чистит", ag5.drain_queue() == [] and not ag5._steer_flag)

    # --- 6. Компакт подхватывает state-файл: продолжение без вопросов ---
    ag6 = Agent(ask_fn=lambda q, o: "ок", model="brain")
    ag6._task_goal = "Сделай задачу А"
    ag6._task_notes = ["СМЕНИ ПЛАН: теперь делай Б"]
    ag6.todos[:] = [{"task": "шаг Б", "status": "in_progress"}]
    ag6._write_task_state()
    ag6.messages = [
        {"role": "system", "content": ag6.system},
        {"role": "user", "content": "Сделай задачу А"},
        {"role": "assistant", "content": "делаю"},
    ]
    reset_script(lambda b: json_reply("Сводка: делали задачу А, шаг А готов."))
    msg = ag6.compact()
    blob = json.dumps(ag6.messages, ensure_ascii=False)
    check("компакт: сводка на месте", "Сводка: делали задачу А" in blob)
    check("компакт: state-файл подмешан в контекст",
          "Файл состояния задачи" in blob and "СМЕНИ ПЛАН" in blob and "шаг Б" in blob)
    check("компакт: инструкция «пользователя не беспокоить» на месте",
          "не беспокой" in blob)

    print()
    fails = [p for p in PASS if not p[1]]
    print("ИТОГ: %d проверок, %d провалено" % (len(PASS), len(fails)))
    for name, okk, det in fails:
        print("  FAIL:", name, det)
    sys.stdout.flush()
    return int(bool(fails))

if __name__ == "__main__":
    import sys, traceback
    exit_code = 1
    try:
        exit_code = main()
    except Exception:
        err = traceback.format_exc()
        print(err, flush=True)
        try:
            LOGF.write(err + "\n")
            LOGF.flush()
        except Exception:
            pass
    finally:
        try:
            LOGF.close()
            shutil.rmtree(TMP, ignore_errors=True)
        except Exception:
            pass
        os._exit(exit_code)   # atexit-хуки server.py не должны убить модели живого приложения
