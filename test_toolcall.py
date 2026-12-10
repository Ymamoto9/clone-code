# -*- coding: utf-8 -*-
"""Тест tool calling llama-server (запускается отдельно, вывод в файл)."""
import json, os, time, urllib.request

from tests._sandbox import SANDBOX
OUT = open(os.path.join(SANDBOX, "test_toolcall.log"), "w", encoding="utf-8")
def p(*a):
    print(*a)
    print(*a, file=OUT)
    OUT.flush()

TOOLS = [
    {"type": "function", "function": {"name": "write_file", "description": "Создать файл",
      "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "run_cmd", "description": "Выполнить команду в терминале",
      "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
]

def chat(messages):
    body = {"model": "klod", "messages": messages, "tools": TOOLS, "temperature": 0.7}
    req = urllib.request.Request("http://127.0.0.1:8900/v1/chat/completions",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    r = json.loads(urllib.request.urlopen(req, timeout=3000).read())
    dt = time.time() - t0
    p("--- %.1f c, %.1f tok/s" % (dt, r.get("timings", {}).get("tokens_per_second", 0)))
    return r["choices"][0]["message"]

msgs = [
    {"role": "system", "content": "Ты ассистент с инструментами. Отвечай на русском."},
    {"role": "user", "content": "Создай файл %s со словом ПРИВЕТ, потом проверь что файл создан." % os.path.join(SANDBOX, "klod_probe.txt").replace("\\", "/")},
]
for step in range(6):
    m = chat(msgs)
    p("STEP", step, "TOOL_CALLS:", json.dumps(m.get("tool_calls"), ensure_ascii=False))
    p("CONTENT:", (m.get("content") or "")[:300])
    msgs.append(m)
    if not m.get("tool_calls"):
        p("ФИНАЛ:", m.get("content"))
        break
    for tc in m["tool_calls"]:
        args = json.loads(tc["function"].get("arguments") or "{}")
        p("  ->", tc["function"]["name"], str(args)[:200])
        import subprocess
        if tc["function"]["name"] == "write_file":
            with open(args["path"], "w", encoding="utf-8") as f:
                f.write(args["content"])
            res = "OK"
        else:
            r = subprocess.run(args["command"], shell=True, capture_output=True, text=True, errors="replace")
            res = (r.stdout + r.stderr)[:2000]
        msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": res})
OUT.close()
print("DONE")
