# -*- coding: utf-8 -*-
"""История диалогов: сохранение/список/загрузка (аналог /resume Claude Code).

Файлы: {workdir}/sessions/<id>.json, id вида 20261126_104322.
Системный промпт не сохраняется — при загрузке подставляется свежий
(память и скиллы могли обновиться).

Метаданные сессии (внутри того же json):
  pinned       — закреплена сверху списка
  archived     — в архиве (не показывается в обычном списке)
  title_custom — заголовок переименован вручную, автогенерацию не трогать
"""
import json, os, shutil, time
from . import projects

def _dir(project=None):
    d = os.path.join(projects.data_dir(project), "sessions")
    os.makedirs(d, exist_ok=True)
    return d

def _fp(sid, project=None):
    return os.path.join(_dir(project), str(sid) + ".json")

def _read(sid, project=None):
    fp = _fp(sid, project)
    if not os.path.isfile(fp):
        return None
    try:
        with open(fp, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def save(messages, sid=None):
    """Сохраняет диалог (без system). Возвращает id сессии."""
    msgs = [m for m in messages if m["role"] != "system"]
    if not msgs:
        return sid
    # при дозаписи в существующую сессию — беречь ручные метаданные
    meta = {}
    if sid:
        old = _read(sid)
        if old:
            for k in ("pinned", "archived", "title_custom", "title"):
                if old.get(k) is not None:
                    meta[k] = old[k]
    first_user = next((m["content"] for m in msgs
                       if m["role"] == "user" and m.get("content")), "")
    title = (first_user or "диалог").strip().replace("\n", " ")[:80] or "диалог"
    if meta.get("title_custom"):
        title = meta["title"]
    sid = sid or time.strftime("%Y%m%d_%H%M%S")
    data = {"id": sid, "title": title, "ts": int(time.time()), "messages": msgs}
    for k in ("pinned", "archived", "title_custom"):
        if k in meta:
            data[k] = meta[k]
    with open(_fp(sid), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return sid

def lst(archived=False, limit=30, project=None):
    """Список сессий (проекта project или активного). archived=False — обычные,
    True — только архив. Закреплённые идут первыми (в обычном списке)."""
    out = []
    d = _dir(project)
    for fn in sorted(os.listdir(d), reverse=True):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn), encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if bool(data.get("archived")) != archived:
            continue
        out.append({"id": data["id"], "title": data.get("title", data["id"]),
                    "ts": data.get("ts", 0),
                    "pinned": bool(data.get("pinned")),
                    "archived": bool(data.get("archived"))})
    if not archived:
        out.sort(key=lambda s: (not s["pinned"], -s["ts"]))
    return out[:limit]

def load(sid):
    fp = _fp(sid)
    if not os.path.isfile(fp):
        return None
    try:
        with open(fp, encoding="utf-8") as f:
            return json.load(f)["messages"]
    except Exception:
        return None

def tree(archived=False, limit=30):
    """Сессии по всем проектам: [{name, active, sessions:[...], total}] —
    для дерева «Проекты → диалоги» в сайдбаре."""
    out = []
    for p in projects.list():
        s = lst(archived=archived, limit=limit, project=p["name"])
        total = len(os.listdir(_dir(p["name"]))) if os.path.isdir(_dir(p["name"])) else 0
        out.append({"name": p["name"], "active": p["active"],
                    "path": p["path"], "sessions": s, "total": total})
    return out

def search(q, limit=20):
    """Поиск по заголовку И по тексту сообщений ВО ВСЕХ проектах.
    Возвращает [{'id','title','ts','pinned','snippet','project'}], свежие сверху."""
    ql = (q or "").strip().lower()
    if not ql:
        return []
    out = []
    for p in projects.list():
        pname = p["name"]
        d = _dir(pname)
        for fn in sorted(os.listdir(d), reverse=True):
            if not fn.endswith(".json"):
                continue
            data = _read(fn[:-5], pname)
            if not data or data.get("archived"):
                continue
            title = data.get("title", data["id"])
            snip = ""
            if ql not in title.lower():
                found = False
                for m in data.get("messages", []):
                    c = m.get("content")
                    if isinstance(c, str) and ql in c.lower():
                        i = c.lower().find(ql)
                        snip = ("…" if i > 80 else "") + c[max(0, i - 80):i + 160].replace("\n", " ") + "…"
                        found = True
                        break
                if not found:
                    continue
            out.append({"id": data["id"], "title": title, "ts": data.get("ts", 0),
                        "pinned": bool(data.get("pinned")), "snippet": snip,
                        "project": pname})
    out.sort(key=lambda s: (not s["pinned"], -s["ts"]))
    return out[:limit]

# ---------- операции контекстного меню ----------

def rename(sid, title, project=None):
    title = (title or "").strip()
    if not title:
        return False, "пустое имя"
    data = _read(sid, project)
    if data is None:
        return False, "нет такой сессии"
    data["title"] = title[:120]
    data["title_custom"] = True
    with open(_fp(sid, project), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return True, "Переименовал: «%s»." % data["title"]

def set_flag(sid, key, value, project=None):
    data = _read(sid, project)
    if data is None:
        return False, "нет такой сессии"
    if value:
        data[key] = True
    else:
        data.pop(key, None)
    with open(_fp(sid, project), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return True, ""

def delete(sid, project=None):
    fp = _fp(sid, project)
    if not os.path.isfile(fp):
        return False, "нет такой сессии"
    os.remove(fp)
    return True, "Диалог удалён."

def move(sid, project, src=None):
    """Перенос сессии из проекта src (или активного) в папку данных проекта project."""
    project = projects._safe(project)
    src = projects._safe(src) if src else projects.active()
    if project == src:
        return False, "Диалог уже в проекте «%s»." % project
    s_dir = os.path.join(projects.data_dir(src), "sessions")
    fp = os.path.join(s_dir, str(sid) + ".json")
    if not os.path.isfile(fp):
        return False, "нет такой сессии"
    t_dir = os.path.join(projects.data_dir(project), "sessions")
    os.makedirs(t_dir, exist_ok=True)
    dst = os.path.join(t_dir, os.path.basename(fp))
    if os.path.exists(dst):
        return False, "В проекте «%s» уже есть сессия с этим id." % project
    shutil.move(fp, dst)
    return True, "Перенёс диалог в проект «%s»." % project

def export_md(sid, project=None):
    """(текст_markdown, ошибка) — экспорт диалога в .md."""
    data = _read(sid, project)
    if data is None:
        return None, "нет такой сессии"
    lines = [
        "# %s" % data.get("title", sid),
        "",
        "- id: `%s`" % data["id"],
        "- проект: %s" % (project or projects.active()),
        "- обновлён: %s" % time.strftime("%Y-%m-%d %H:%M:%S",
                                         time.localtime(data.get("ts", 0))),
        "",
        "---",
        "",
    ]
    for m in data.get("messages", []):
        role = m.get("role")
        if role == "user":
            lines += ["## 👤 Ты", "", str(m.get("content", "")), ""]
        elif role == "assistant":
            lines += ["## 🤖 Clone Code", "", str(m.get("content", "")), ""]
            for tc in m.get("tool_calls", []):
                fn = tc.get("function", {})
                lines += ["- 🔧 `%s` `%s`" % (fn.get("name", "?"),
                                             (fn.get("arguments") or "")[:200])]
            if m.get("tool_calls"):
                lines.append("")
    return "\n".join(lines), None
