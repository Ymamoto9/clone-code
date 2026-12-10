# -*- coding: utf-8 -*-
"""Тест ask-механизма веб-интерфейса без LLM: web_ask в потоке + POST /api/answer."""
import sys, json, threading, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # корень репозитория
from klod import webui
from klod.config import cfg

# подменяем агента, чтобы /api/send вернул ask без похода в LLM
class FakeAgent:
    def reset(self): pass
    def run_stream(self, text, on_event):
        on_event({"type": "status", "s": "тест"})
        ans = webui.web_ask("Выбери цвет:", ["красный", "синий", "зелёный"])
        on_event({"type": "text", "s": "Ты выбрал: " + ans})
        on_event({"type": "done", "text": ""})

with webui._state_lock:
    webui._state["agent"] = FakeAgent()

threading.Thread(target=lambda: webui.run_server(8766), daemon=True).start()
time.sleep(1)

# 1) отправляем задачу и читаем SSE в фоне
events = []
def reader():
    req = urllib.request.Request("http://127.0.0.1:8766/api/send",
        data=json.dumps({"text": "тест"}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        for raw in r:
            line = raw.decode().strip()
            if line.startswith("data:"):
                events.append(json.loads(line[5:]))
t = threading.Thread(target=reader, daemon=True)
t.start()

# 2) ждём ask-событие и отвечаем
time.sleep(3)
ask = next((e for e in events if e["type"] == "ask"), None)
print("ASK ПОЛУЧЕН:", ask)
req = urllib.request.Request("http://127.0.0.1:8766/api/answer",
    data=json.dumps({"text": "синий"}).encode(), headers={"Content-Type": "application/json"})
urllib.request.urlopen(req, timeout=5)

t.join(30)
print("ВСЕ СОБЫТИЯ:", [e.get("type") for e in events])
final = next((e for e in events if e["type"] == "text"), None)
print("ОТВЕТ АГЕНТА:", final)
print("RESULT:", "PASS" if ask and final and "синий" in final["s"] else "FAIL")
