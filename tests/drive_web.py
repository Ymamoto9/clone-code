# -*- coding: utf-8 -*-
"""Драйвер реальных тестов: гоняет задачи через работающий веб-интерфейс Clone Code (POST /api/send, SSE).
Запуск: python tests/drive_web.py <task_name> "<текст задачи>"   — лог событий: <песочница тестов>/test_klod/run_<task>.log
"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _sandbox import TEST_ROOT

BASE = "http://127.0.0.1:%s" % os.environ.get("KLOD_PORT", "8765")   # KLOD_PORT=8766 — второй экземпляр для тестов
OUT = TEST_ROOT


def send(text, name, timeout=7200):
    log = open(r"%s\run_%s.log" % (OUT, name), "a", encoding="utf-8")
    def L(s):
        line = time.strftime("%H:%M:%S ") + s
        print(line, flush=True)
        log.write(line + "\n"); log.flush()
    L("=== TASK %s: %s" % (name, text[:200]))
    req = urllib.request.Request(BASE + "/api/send", data=json.dumps({"text": text}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    streamed, final, tools, statuses, media, errors = "", "", [], [], [], []
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            if not raw.startswith(b"data:"):
                continue
            try:
                ev = json.loads(raw[5:])
            except Exception:
                continue
            t = ev.get("type")
            if t == "text":
                streamed += ev.get("s", "")
            elif t == "text_reset":
                if streamed.strip():
                    L("[text] " + streamed.strip()[:300].replace("\n", " | "))
                streamed = ""
            elif t == "tool":
                a = ev.get("args") or {}
                hint = a.get("path") or a.get("command") or a.get("prompt") or a.get("motion_prompt") or a.get("question") or a.get("task") or ""
                tools.append(ev.get("name"))
                L("[tool %d] %s %s" % (len(tools), ev.get("name"), str(hint)[:160].replace("\n", " ")))
            elif t == "tool_result":
                pv = (ev.get("preview") or "").strip()
                L("       -> %s%s" % (("OK " if ev.get("state") == "ok" else "ERR " if ev.get("state") else ""), pv[:220].replace("\n", " | ")))
                if ev.get("state") == "error":
                    errors.append(pv[:300])
                for f in ev.get("files") or []:
                    if f not in media:
                        media.append(f)
            elif t == "status":
                statuses.append(ev.get("s", ""))
                L("[status] " + str(ev.get("s", ""))[:200])
            elif t == "notify":
                L("[notify] " + str(ev.get("text", ""))[:200])
            elif t == "ask":
                L("[ask] %s options=%s -> авто-ответ" % (ev.get("question"), ev.get("options")))
                try:
                    rq = urllib.request.Request(BASE + "/api/answer", data=json.dumps({"text": "Делай по своему усмотрению, вопросов больше не задавай."}).encode("utf-8"),
                                                headers={"Content-Type": "application/json"})
                    urllib.request.urlopen(rq, timeout=10).read()
                except Exception as e:
                    L("answer err: %s" % e)
            elif t == "usage":
                u = ev
                L("[usage] ctx %d/%d (%.0f%%)" % (u.get("prompt", 0), u.get("n_ctx", 0), 100.0 * u.get("prompt", 0) / max(1, u.get("n_ctx", 1))))
            elif t == "done":
                final = ev.get("text") or streamed
                break
    dt = time.time() - t0
    L("--- DONE in %.0f s; tools=%d; errors=%d; media=%s" % (dt, len(tools), len(errors), media))
    L("FINAL:\n" + final)
    log.close()
    json.dump({"task": name, "text": text, "seconds": round(dt), "tools": tools, "errors": errors,
               "media": media, "final": final}, open(r"%s\result_%s.json" % (OUT, name), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return final, tools, errors, media


if __name__ == "__main__":
    name, text = sys.argv[1], sys.argv[2]
    send(text, name)
