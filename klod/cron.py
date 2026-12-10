# -*- coding: utf-8 -*-
"""Cron — фоновые задачи по расписанию (как в Hermes).

Задачи лежат в <данные проекта>/cron/<имя>.json:
  {"name", "schedule", "prompt", "enabled", "last_run"}
schedule: "every 30 min" | "every 2 h" | "daily 09:30"
Выполнение: агент с чистым контекстом в активном проекте; результат —
в cron/results/<ts>_<имя>.md. Планировщик — демон-поток, стартуют фронты.
"""
import json, os, re, threading, time, traceback
from . import projects

_sched_lock = threading.Lock()
_notify = None        # fn(event: dict) — куда докладывать о результате (SSE и т.п.)
_thread = None

# ---------- расписание ----------

def _parse_schedule(s):
    """-> (тип, значение): ("interval", минуты) | ("daily", "HH:MM") | (None, None)"""
    s = (s or "").strip().lower()
    m = re.match(r"(?:every\s+)?(\d+)\s*(min|minute|мин|hours?|h|час|ч)", s)
    if m:
        n = int(m.group(1))
        unit = m.group(2).lower()
        minutes = n * 60 if unit[0] in ("h", "ч") else n
        return ("interval", max(5, minutes))
    m = re.match(r"(?:daily\s+)?(\d{1,2}):(\d{2})", s)
    if m:
        return ("daily", "%02d:%02d" % (int(m.group(1)), int(m.group(2))))
    return (None, None)

def _due(job):
    typ, val = _parse_schedule(job.get("schedule"))
    last = job.get("last_run") or 0
    now = time.time()
    if typ == "interval":
        return now - last >= val * 60
    if typ == "daily":
        today = time.strftime("%Y-%m-%d")
        last_day = time.strftime("%Y-%m-%d", time.localtime(last)) if last else ""
        hhmm = time.strftime("%H:%M")
        return last_day != today and hhmm >= val
    return False

# ---------- хранение ----------

def _dir():
    return os.path.join(projects.data_dir(), "cron")

def _path(name):
    safe = re.sub(r"[^a-zA-Z0-9а-яА-Я_-]", "-", str(name).strip()).strip("-") or "job"
    return os.path.join(_dir(), safe + ".json")

def load_jobs():
    out = []
    d = _dir()
    os.makedirs(d, exist_ok=True)
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    out.append(json.load(f))
            except Exception:
                pass
    return out

def add(name, schedule, prompt):
    typ, val = _parse_schedule(schedule)
    if typ is None:
        return "ОШИБКА: не понял расписание «%s». Форматы: «every 30 min», «every 2 h», «daily 09:30»." % schedule
    if not (prompt or "").strip():
        return "ОШИБКА: пустой prompt."
    os.makedirs(_dir(), exist_ok=True)
    job = {"name": name, "schedule": schedule.strip(), "prompt": prompt.strip(),
           "enabled": True, "last_run": 0, "created": time.strftime("%Y-%m-%d %H:%M")}
    with open(_path(name), "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=1)
    return "Задача «%s» добавлена (%s). Промпт: %s" % (name, schedule, prompt[:120])

def remove(name):
    fp = _path(name)
    if os.path.isfile(fp):
        os.remove(fp)
        return "Задача «%s» удалена." % name
    return "Нет задачи «%s»." % name

def toggle(name):
    fp = _path(name)
    if not os.path.isfile(fp):
        return "Нет задачи «%s»." % name
    with open(fp, encoding="utf-8") as f:
        job = json.load(f)
    job["enabled"] = not job.get("enabled", True)
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=1)
    return "Задача «%s»: %s" % (name, "включена" if job["enabled"] else "выключена")

def run_now(name):
    job = next((j for j in load_jobs() if j["name"] == name), None)
    if not job:
        return "Нет задачи «%s»." % name
    return _execute(job)

def fmt_jobs():
    jobs = load_jobs()
    if not jobs:
        return "Фоновых задач нет. Создать: cron(action=add, name, schedule, prompt)."
    lines = []
    for j in jobs:
        st = "✓ вкл" if j.get("enabled", True) else "✗ выкл"
        last = time.strftime("%d.%m %H:%M", time.localtime(j["last_run"])) if j.get("last_run") else "—"
        lines.append("- **%s** [%s] %s — последний запуск: %s\n  %s" %
                     (j["name"], st, j["schedule"], last, (j["prompt"] or "")[:120]))
    return "\n".join(lines)

# ---------- выполнение ----------

_CURRENT = {"agent": None}   # агент текущей задачи крона — чтобы кнопка Стоп останавливала и её

def stop_current():
    """Кнопка Стоп: остановить задачу крона, которая выполняется прямо сейчас.
    True — если такая была."""
    a = _CURRENT["agent"]
    if a is None:
        return False
    a.stop()
    return True

def _execute(job):
    from .agent import Agent
    from . import tools as _tools
    _tools._TODO_IMMUNE.on = True          # поток крона не трогает план основного агента
    t0 = time.time()
    try:
        sub = Agent(ask_fn=lambda q, o: "Без вопросов — выбери разумный вариант сам и продолжай.")
        _CURRENT["agent"] = sub
        final = sub.run_stream(job["prompt"], lambda ev: None)
    except Exception as e:
        final = "ОШИБКА выполнения: %s" % e
        traceback.print_exc()
    finally:
        _CURRENT["agent"] = None
    res_dir = os.path.join(_dir(), "results")
    os.makedirs(res_dir, exist_ok=True)
    fp = os.path.join(res_dir, "%s_%s.md" % (time.strftime("%Y%m%d_%H%M%S"), job["name"]))
    with open(fp, "w", encoding="utf-8") as f:
        f.write("# %s — %s\n\nПромпт: %s\n\n%s\n" % (job["name"], time.strftime("%Y-%m-%d %H:%M"), job["prompt"], final))
    fp_j = _path(job["name"])
    try:
        with open(fp_j, encoding="utf-8") as f:
            job = json.load(f)
        job["last_run"] = time.time()
        with open(fp_j, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    if _notify:
        try:
            _notify({"type": "cron_done", "name": job["name"], "result_file": fp,
                     "text": (final or "")[:400]})
        except Exception:
            pass
    return "Готово за %ds, результат: %s" % (int(time.time() - t0), fp)

# ---------- планировщик ----------

def start_scheduler(notify_fn=None):
    """Запустить демон-поток (идемпотентно). notify_fn(event) — опционально."""
    global _notify, _thread
    with _sched_lock:
        if notify_fn:
            _notify = notify_fn
        if _thread is not None:
            return
        def loop():
            while True:
                try:
                    for job in load_jobs():
                        if job.get("enabled", True) and _due(job):
                            _execute(job)
                except Exception:
                    traceback.print_exc()
                time.sleep(30)
        _thread = threading.Thread(target=loop, daemon=True, name="klod-cron")
        _thread.start()
