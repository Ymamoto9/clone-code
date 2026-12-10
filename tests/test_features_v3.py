# -*- coding: utf-8 -*-
"""Автотесты новых возможностей Clone Code (v3.1) без моделей — фейковый мозг/агент.

Запуск: .venv/Scripts/python.exe tests/test_features_v3.py
Тестирует: read_file offset/limit, снапшоты+restore_file, lint после записи,
фоновые команды task_output, search_sessions, ask_user с questions, notify_user,
delegate run_in_background/delegate_result (фейковый Agent), HTML-форматирование TG,
поиск по диалогам hist.search, целостность TOOL_SPECS.
"""
import asyncio, json, os, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from _sandbox import TEST_ROOT
from klod import tools, projects, history as hist, config, server as srv
from klod import telegram_bot as tg
config.ROOT = TEST_ROOT   # set_cfg пишет весь конфиг в ROOT/config.json — не трогаем настоящий

FAILS = []
def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + str(info)[:200]) if (info and not cond) else ""))
    if not cond:
        FAILS.append(name)

# ---------- чистый тестовый проект ----------
saved_active = projects.active()
if "test_klod" not in [p["name"] for p in projects.list()]:
    projects.create("test_klod", TEST_ROOT)
projects.switch("test_klod")
projects.ensure_dirs()
TP = projects.project_path()
os.makedirs(TP, exist_ok=True)
print("тестовый проект:", projects.active(), TP)

# ---------- 1. read_file offset/limit ----------
big = os.path.join(TP, "big.txt")
with open(big, "w", encoding="utf-8") as f:
    for i in range(1, 501):
        f.write("line %d\n" % i)
r1 = tools._read(big)
check("read_file default: 500 строк целиком", r1.count("\n") == 499 and "line 500" in r1 and "1|line 1" in r1, r1[-80:])
r2 = tools._read(big, 10, 5)
check("read_file offset=10 limit=5", r2.startswith("(строки 10-14 из 500)") and "10|line 10" in r2 and "14|line 14" in r2 and "15|" not in r2, r2)
r3 = tools._read(big, -3)
check("read_file offset=-3 (хвост)", "498|line 498" in r3 and "500|line 500" in r3 and "497|" not in r3, r3)
r4 = tools._read(big, 600)
check("read_file за пределами — понятное сообщение", "запрошенный диапазон пуст" in r4, r4)
r5 = tools.execute("read_file", {"path": big, "offset": 2, "limit": 2}, None)
check("execute read_file передаёт offset/limit", "2|line 2" in r5 and "3|line 3" in r5 and "4|" not in r5, r5)

# ---------- 2. write_file: снапшот + lint ----------
py = os.path.join(TP, "sample.py")
for old in tools._snapshots_for(py):          # чистим снапшоты прошлых прогонов (_snapshots_for возвращает имена)
    try: os.remove(os.path.join(tools._snap_dir(), old))
    except OSError: pass
if os.path.exists(py):                        # и сам файл: первая запись должна быть «в пустоту»
    os.remove(py)
w1 = tools.execute("write_file", {"path": py, "content": "def f(:\n"}, None)
check("write_file bad python -> ошибка синтаксиса", "ОШИБКА СИНТАКСИСА" in w1 and "строка 1" in w1, w1)
check("первая запись — снапшота ещё нет", not tools._snapshots_for(py))
w2 = tools.execute("write_file", {"path": py, "content": "def f():\n    return 1\n"}, None)
check("write_file good python -> пройдена", "пройдена" in w2, w2)
snaps = tools._snapshots_for(py)
check("вторая запись — снапшот появился", len(snaps) == 1, snaps)
w3 = tools._write(os.path.join(TP, "sample.js"), "const a = ;")
check("write_file bad js -> ошибка (node --check)", "ОШИБКА СИНТАКСИСА js" in w3, w3)

# ---------- 3. edit_file + restore_file ----------
e1 = tools.execute("edit_file", {"path": py, "old_string": "return 1", "new_string": "return 2"}, None)
check("edit_file OK + lint", "правок 1" in e1 and "пройдена" in e1, e1)
with open(py, encoding="utf-8") as f:
    check("edit_file содержимое", f.read() == "def f():\n    return 2\n")
e2 = tools.execute("edit_file", {"path": py, "old_string": "return 2", "new_string": "return ("}, None)
check("edit_file ломает синтаксис -> предупреждение", "ОШИБКА СИНТАКСИСА" in e2, e2)
lst = tools.execute("restore_file", {"path": py, "list": True}, None)
check("restore_file list", "Версии" in lst and len(tools._snapshots_for(py)) >= 3, lst)
rc = tools.execute("restore_file", {"path": py}, None)
with open(py, encoding="utf-8") as f:
    restored = f.read()
check("restore_file откатил к версии до последней правки (return 2, не самая старая)", "return 2" in restored and "OK" in rc, rc + " | " + restored)
time.sleep(0.05)
tools._write(py, "v_newest = 1\n")
with open(py, encoding="utf-8") as f:
    before = f.read()
time.sleep(0.05)
tools._write(py, "v_after = 2\n")
tools.execute("restore_file", {"path": py}, None)
with open(py, encoding="utf-8") as f:
    check("restore_file: свежий снапшот — последний (хронология)", f.read() == before, f.read())
rc2 = tools.execute("restore_file", {"path": py, "snapshot": "nope.bin"}, None)
check("restore_file несуществующий снапшот", "Нет снапшота" in rc2, rc2)

# ---------- 4. фоновые команды ----------
bg = tools.execute("run_cmd", {"command": "python -c \"import time;print('start',flush=True);time.sleep(3);print('done',flush=True)\"", "background": True}, None)
tid = bg.split("id=")[1].split()[0]
check("run_cmd background -> id", tid.startswith("t"), bg)
time.sleep(1.2)
st = tools.execute("task_output", {"task_id": tid, "action": "read"}, None)
check("task_output read: работает и есть вывод", "ещё работает" in st and "start" in st, st)
wt = tools.execute("task_output", {"task_id": tid, "action": "wait", "timeout_s": 20}, None)
check("task_output wait: завершилось exit 0, весь вывод", "exit code: 0" in wt and "done" in wt, wt)
ls = tools.execute("task_output", {"action": "list"}, None)
check("task_output list", tid in ls, ls)
bg2 = tools.execute("run_cmd", {"command": "python -c \"import time;time.sleep(60)\"", "background": True}, None)
tid2 = bg2.split("id=")[1].split()[0]
time.sleep(0.8)
sp = tools.execute("task_output", {"task_id": tid2, "action": "stop"}, None)
check("task_output stop", "остановлена" in sp and tools._BG[tid2]["p"].poll() is not None, sp)
bad = tools.execute("task_output", {"task_id": "t999", "action": "read"}, None)
check("task_output неизвестная задача -> список", "Нет фоновой задачи" in bad, bad)

# ---------- 5. поиск по диалогам ----------
sid = time.strftime("%Y%m%d_%H%M%S")
hist.save([{"role": "user", "content": "сделай игру змейка на html"},
           {"role": "assistant", "content": "Готово: E:\\x\\snake.html — путь к файлу"},
           {"role": "user", "content": "а теперь калькулятор"}], sid)
s1 = hist.search("змейка")
check("hist.search по заголовку", s1 and s1[0]["id"] == sid, s1)
s2 = hist.search("snake.html")
check("hist.search по тексту ответа + сниппет", s2 and "snake.html" in s2[0]["snippet"], s2)
s3 = tools.execute("search_sessions", {"query": "калькулятор"}, None)
check("search_sessions инструмент", sid in s3 and "калькулятор" in s3, s3)
s4 = tools.execute("search_sessions", {"query": "несуществующий-термин-xyz"}, None)
check("search_sessions ничего не найдено", "Ничего не найдено" in s4, s4)

# ---------- 6. ask_user с несколькими вопросами ----------
answers = iter(["вариант A", "свой текст", "ответ-одиночный"])
def fake_ask(q, opts):
    return next(answers)
a1 = tools.execute("ask_user", {"questions": [{"question": "Какой стиль?", "options": ["A", "B"]}, {"question": "Размер?"}]}, fake_ask)
check("ask_user questions: оба вопроса заданы и ответы собраны", "1. Какой стиль?\n   Ответ: вариант A" in a1 and "2. Размер?\n   Ответ: свой текст" in a1, a1)
a2 = tools.execute("ask_user", {"question": "Один?", "options": ["да"]}, fake_ask)
check("ask_user одиночный — как раньше", a2 == "ответ-одиночный", a2)

# ---------- 7. notify_user ----------
events = []
n1 = tools.execute("notify_user", {"text": "Генерирую 2 из 4 картинок"}, None, emit=events.append)
check("notify_user шлёт событие", events and events[0] == {"type": "notify", "text": "Генерирую 2 из 4 картинок"} and "показано" in n1, events)
n2 = tools.execute("notify_user", {"text": ""}, None, emit=events.append)
check("notify_user пустой текст — не шлёт", len(events) == 1 and "Пустое" in n2, n2)

# ---------- 8. delegate run_in_background (фейковый агент) ----------
import klod.agent as agent_mod
class FakeAgent:
    def __init__(self, ask_fn=None, log=None, model="auto"):
        self.model = model
    def run_stream(self, prompt, on_event):
        on_event({"type": "status", "s": "fake"})
        tools._todo([{"task": "план субагента", "status": "in_progress"}])   # не должен затереть план главного
        time.sleep(0.5)
        return "итог субагента для: " + prompt[:20]
RealAgent = agent_mod.Agent
agent_mod.Agent = FakeAgent
tools.TODOS[:] = [{"task": "план главного", "status": "in_progress"}]
d1 = tools.execute("delegate", {"task": "проанализируй X", "run_in_background": True}, None)
did = d1.split("id=")[1].split()[0].rstrip(".")
check("delegate background -> id", did.startswith("d") and len(did) > 5, d1)
dr0 = tools.execute("delegate_result", {"task_id": did}, None)
check("delegate_result сразу — ещё работает", "ещё работает" in dr0, dr0)
dr1 = tools.execute("delegate_result", {"task_id": did, "wait_s": 10}, None)
check("delegate_result wait -> результат", "Ответ субагента:\nитог субагента" in dr1, dr1)
dr2 = tools.execute("delegate_result", {"task_id": did}, None)
check("delegate_result после выдачи — записи нет", "Нет фоновой задачи" in dr2, dr2)
check("план главного агента не затёрт субагентом", tools.TODOS == [{"task": "план главного", "status": "in_progress"}], tools.TODOS)
d2 = tools.execute("delegate", {"task": "синхронно"}, None)
check("delegate синхронный работает", "Ответ субагента:\nитог субагента" in d2, d2)
check("после синхронного delegate план главного снова редактируем", "План задач обновлён" in tools._todo([{"task": "план главного", "status": "done"}]) and tools.TODOS[0]["status"] == "done", tools.TODOS)
agent_mod.Agent = RealAgent

# ---------- 9. Telegram: форматирование и деление ----------
h = tg.md_to_html("**жирный** и `код` <tag>\n### Заголовок")
check("md_to_html", h == "<b>жирный</b> и <code>код</code> &lt;tag&gt;\n<b>Заголовок</b>", h)
chunks = tg._split_long("a" * 3000 + "\n" + "b" * 3000 + "\n" + "c" * 100)
check("_split_long: куски ≤4000, разрез по строке, ничего не потеряно", len(chunks) == 2 and max(len(c) for c in chunks) <= 4000
      and chunks[0].startswith("a") and chunks[1].startswith("b") and chunks[1].endswith("c" * 100), [len(c) for c in chunks])
chunks2 = tg._split_long(("x" * 9000 + "\n") * 2 + "tail")
check("_split_long: длинная строка режется кусками по 4000", all(len(c) <= 4000 for c in chunks2) and "".join(chunks2).replace("\n", "") == "x" * 18000 + "tail", [len(c) for c in chunks2])
check("_split_long пусто", tg._split_long("") == ["(пусто)"])

# ---------- 10. TOOL_SPECS целостны ----------
names = [s["function"]["name"] for s in tools.TOOL_SPECS]
need = {"read_file", "write_file", "edit_file", "list_dir", "run_cmd", "task_output", "restore_file", "notify_user",
        "search_sessions", "gen_image", "gen_video", "vision_check", "grep", "find_files", "todo", "web_search",
        "web_fetch", "save_memory", "load_skill", "save_skill", "delegate", "delegate_result", "projects", "cron", "ask_user"}
check("TOOL_SPECS: имена уникальны", len(names) == len(set(names)), names)
check("TOOL_SPECS: все инструменты на месте", need <= set(names), need - set(names))
check("TOOL_SPECS: JSON-сериализуемо", bool(json.dumps(tools.TOOL_SPECS)))
bad_props = []
def _walk(schema, where):
    if not isinstance(schema, dict):
        bad_props.append(where); return
    for k, v in (schema.get("properties") or {}).items():
        _walk(v, where + "." + k)
    if "items" in schema:
        _walk(schema["items"], where + "[]")
for s in tools.TOOL_SPECS:
    _walk(s["function"]["parameters"], s["function"]["name"])
check("TOOL_SPECS: каждая property — объект-схема (иначе llama-server отдаёт 400 на все инструменты)", not bad_props, bad_props)
for s in tools.TOOL_SPECS:
    props = s["function"]["parameters"].get("properties", {})
    for req in s["function"]["parameters"].get("required", []):
        check("required %s.%s есть в properties" % (s["function"]["name"], req), req in props)
disp = {"task_output", "restore_file", "notify_user", "search_sessions", "delegate_result"}
for n in disp:
    try:
        tools.execute(n, {"action": "list"} if n == "task_output" else {"path": "x", "list": True} if n == "restore_file" else {"text": ""} if n == "notify_user" else {"query": "q"} if n == "search_sessions" else {"task_id": "nope"}, None)
        ok = True
    except Exception as e:
        ok = False; print("  exc:", e)
    check("execute диспетчеризует %s" % n, ok)

# ---------- 11. ComfyUI ----------
check("ComfyUI жив/поднимается (_ensure_comfy)", tools._ensure_comfy(timeout_s=5) is True)
captured = {}
orig_post, orig_wait = tools._comfy_post, tools._comfy_wait
tools._comfy_post = lambda wf: captured.update(wf) or "pid"
tools._comfy_wait = lambda pid, timeout=3600, should_stop=None: {"9": {"images": [{"filename": "x.png"}]}}
orig_free = tools._free_vram
tools._free_vram = lambda: ""
g1 = tools._gen_image("cat", 1, 512, 512, bad_extra_kwarg=123)
check("gen_image игнорирует лишние аргументы", "Готово" in g1 and captured.get("6", {}).get("inputs", {}).get("width") == 512, g1)
tools._comfy_post, tools._comfy_wait, tools._free_vram = orig_post, orig_wait, orig_free

# ---------- итог ----------
projects.switch(saved_active)
print("\nактивный проект возвращён:", projects.active())
print("\nИТОГО: %d провалов" % len(FAILS))
if FAILS:
    print("Провалены:", FAILS)
sys.exit(1 if FAILS else 0)
