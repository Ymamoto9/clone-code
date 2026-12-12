# -*- coding: utf-8 -*-
"""Смок webui v3.9 на свободном порту: /api/state (autonomy/queued), /api/autonomy,
раздача новых index.html/app.js, 409 на очередь при простое. Изоляция полная:
config.ROOT -> tmp, projects подменены, модели заглушены. Реальный config.json
не трогается (контроль md5 до/после)."""
import hashlib, json, os, shutil, sys, tempfile, threading, time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.chdir(ROOT)
sys.path.insert(0, ROOT)

REAL_CFG_MD5_0 = hashlib.md5(open(os.path.join(ROOT, "config.json"), "rb").read()).hexdigest()

import klod.config as config
TMP = tempfile.mkdtemp(prefix="klod_smoke_")
config.ROOT = TMP
config.CFG = dict(config.CFG)
config.CFG.update(workdir=os.path.join(TMP, "data"), feedback_dir=os.path.join(TMP, "data", "feedback"), telegram_token="", feedback_token="",
                  owner_id=0, feedback_chat_id=0, telegram_proxy="")

CODE = os.path.join(TMP, "code")
DATA = os.path.join(TMP, "data")
os.makedirs(CODE); os.makedirs(DATA)

import klod.projects as projects
projects.data_dir = lambda name=None: DATA
projects.project_path = lambda name=None: CODE
projects.active = lambda: "test"
projects.needs_reload = lambda: False
projects.list = lambda: [{"name": "test", "path": CODE, "active": True}]
projects.ensure_dirs = lambda: None

import klod.history as hist
hist.save = lambda msgs, sid=None, project=None: sid or "s1"
hist.lst = lambda **k: []
hist.tree = lambda **k: []

import klod.server as srv
srv._alive = lambda port: True
srv.touch = lambda: None
srv.OWNS_MODELS = False
srv.kill_all = lambda *a, **k: None

import klod.cron as cron_mod
cron_mod.start_scheduler = lambda notify_fn=None: None
cron_mod.load_jobs = lambda: []

from klod import webui

PORT = 18766
ok = []
def check(name, cond, detail=""):
    ok.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ((" — " + str(detail)[:300]) if detail and not cond else ""), flush=True)

t = threading.Thread(target=webui.run_server, args=(PORT,), daemon=True)
t.start()
time.sleep(1.0)
srv.OWNS_MODELS = False          # run_server ставит True — откатываем: тест не должен убивать модели
srv.kill_all = lambda *a, **k: None

BASE = "http://127.0.0.1:%d" % PORT
def req(path, body=None):
    if body is None:
        with urllib.request.urlopen(BASE + path, timeout=10) as r:
            return r.status, r.read()
    data = json.dumps(body).encode()
    rq = urllib.request.Request(BASE + path, data=data,
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(rq, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()

import urllib.error

st, body = req("/api/state")
d = json.loads(body)
check("state: 200", st == 200)
check("state: локальная студия доступна отдельно от генерации", d["features"].get("studio") is True)
check("state: autonomy в ответе", d.get("autonomy") in ("always_ask", "ask_needed", "never"), d.get("autonomy"))
check("state: autonomy_modes (3 режима)", len(d.get("autonomy_modes", {})) == 3)
check("state: queued в ответе", d.get("queued") == 0)

st, body = req("/api/autonomy", {"mode": "ask_needed"})
d = json.loads(body)
check("autonomy POST: ok", st == 200 and d.get("ok") is True, body[:200])
check("autonomy POST: mode вернулся", d.get("mode") == "ask_needed")
st, body = req("/api/state")
check("autonomy: /api/state отдаёт новый режим", json.loads(body).get("autonomy") == "ask_needed")

st, body = req("/api/autonomy", {"mode": "чушь"})
check("autonomy POST: неизвестный режим отклонён", json.loads(body).get("ok") is False)

html = req("/")[1].decode()
check("workspace: стили и значок доступны", "/workspace.css" in html and
      b"#studio-nav" in req("/workspace.css")[1] and req("/vendor/clone.png")[1].startswith(b"\x89PNG"))
check("index: пилюля автономности на месте", "autonomy-tag" in html and "autonomy-menu" in html)
check("index: модалка стиринга на месте", "steer-modal" in html and "steer-now" in html)
check("index: проводник для проекта (np-pick)", "np-pick" in html and "np-list" not in html)
check("feedback: кнопки и форма в разметке", all(s in html for s in
      ("btn-feedback", "gen-feedback", "feedback-modal", "feedback.js", "feedback.css")))
check("feedback: статические файлы доступны", b"CloneFeedback" in req("/feedback.js")[1] and
      b"feedback-kinds" in req("/feedback.css")[1])

st, body = req("/api/feedback", {"kind": "idea", "text": "Проверка обратной связи",
                                 "context": {"mode": "agent"}})
d = json.loads(body)
check("feedback POST: идея сохранена", st == 200 and d.get("ok") is True and d.get("delivery") == "local", body[:300])
feedback_files = os.listdir(os.path.join(DATA, "feedback")) if d.get("id") else []
check("feedback POST: JSON появился во временной папке", (d.get("id", "") + ".json") in feedback_files)
st, body = req("/api/feedback/status")
d = json.loads(body)
check("feedback status: локальный режим без сети", st == 200 and d.get("ok") and not d.get("configured") and
      d.get("report_dir") == os.path.join(DATA, "feedback"), body[:300])
st, body = req("/api/feedback", {"kind": "idea", "text": "   "})
check("feedback POST: пустой отзыв отклонён", st == 400 and not json.loads(body).get("ok"), st)

js = req("/app.js")[1].decode()
check("app.js: вызовы steer/queue/autonomy/pick", all(s in js for s in
      ('"/api/" + kind', 'sendBusy("steer")', 'sendBusy("queue")', "/api/autonomy", "/api/fs/pick")))

st, body = req("/api/queue", {"text": "при простое должно быть 409"})
check("queue при простое: 409", st == 409, st)
st, body = req("/api/steer", {"text": "то же для стиринга"})
check("steer при простое: 409", st == 409, st)

REAL_CFG_MD5_1 = hashlib.md5(open(os.path.join(ROOT, "config.json"), "rb").read()).hexdigest()
check("реальный config.json не изменился", REAL_CFG_MD5_0 == REAL_CFG_MD5_1)

print()
print("ИТОГ: %d проверок, %d провалено" % (len(ok), ok.count(False)))
sys.stdout.flush()
shutil.rmtree(TMP, ignore_errors=True)
os._exit(int(not all(ok)))
