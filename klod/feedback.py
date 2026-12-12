# -*- coding: utf-8 -*-
"""Отзывы и отчёты об ошибках: локальный журнал, очередь с квитанциями и отдельный Telegram по настройке."""
import datetime
import json
import os
import re
import threading
import time
import traceback
import urllib.request
import uuid

from .config import cfg, write_json
from . import report_channel as channel

CATEGORIES = {
    "idea": "Идея",
    "missing": "Чего не хватает",
    "like": "Понравилось",
    "dislike": "Не понравилось",
    "error": "Ошибка",
}
MAX_BODY = channel.LIMIT
MAX_TEXT = 8000
MAX_STACK = 12000
_LOCK = threading.RLock()
_RETRY_LOCK = threading.Lock()
_DELIVERY_LOCKS = {}
_RETRY_STARTED = False
_HOOKS_INSTALLED = False
_IN_REPORTER = threading.local()
_HARDWARE = {}


def report_dir():
    return cfg("feedback_dir") or str(channel.inbox_path())


def _configured():
    return bool(cfg("feedback_token") and cfg("feedback_chat_id"))


def _clean(value, limit):
    text = str(value or "")
    secrets = (cfg("feedback_token"), cfg("telegram_token"))
    for secret in secrets:
        if secret:
            text = text.replace(str(secret), "<скрыто>")
    roots = ((os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "<приложение>"),
             (cfg("workdir"), "<данные>"), (os.path.expanduser("~"), "<дом>"))
    for root, replacement in roots:
        if root:
            text = text.replace(str(root), replacement)
    text = re.sub(r"(?<![\w<])(?:[A-Za-z]:[\\/]|/)[^\s\"']+", "<путь>", text)
    return text[-limit:]


def _context(value):
    if not isinstance(value, dict):
        return {}
    out = {}
    for key, item in value.items():
        key = str(key)[:50]
        if isinstance(item, (str, int, float, bool)) or item is None:
            out[key] = _clean(item, 500) if isinstance(item, str) else item
    return out


def _version():
    try:
        from . import updater
        return updater.current_version()
    except Exception:
        return "unknown"


def _path(report_id):
    if not re.fullmatch(r"[0-9A-Za-z_-]+", report_id or ""):
        raise ValueError("некорректный номер отчёта")
    return os.path.join(report_dir(), report_id + ".json")


def _save(report):
    os.makedirs(report_dir(), exist_ok=True)
    write_json(_path(report["id"]), report, indent=2)


def _message(report):
    title = CATEGORIES.get(report["kind"], "Сообщение")
    automatic = " · автоматически" if report.get("automatic") else ""
    parts = ["Clone Code · %s%s\nID: %s\nВерсия: %s\nВремя: %s" % (
        title, automatic, report["id"], report.get("app_version", "?"), report["created_at"])]
    if report.get("text"):
        parts.append(report["text"])
    context = report.get("context") or {}
    if context:
        parts.append("Контекст:\n" + "\n".join("%s: %s" % (k, v) for k, v in context.items()))
    if report.get("stack"):
        parts.append("Трассировка:\n" + report["stack"])
    text = "\n\n".join(parts)
    chunks = []
    while text:
        if len(text) <= 3900:
            chunks.append(text)
            break
        cut = text.rfind("\n", 0, 3900)
        if cut < 1000:
            cut = 3900
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return chunks


def _telegram_request(chunk, token, chat_id):
    proxy = cfg("telegram_proxy") or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}) if proxy else urllib.request.ProxyHandler())
    url = "https://api.telegram.org/bot%s/sendMessage" % token
    data = json.dumps({"chat_id": chat_id, "text": chunk,
                       "disable_web_page_preview": True}).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=15) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram не принял сообщение")


def _send_telegram(report):
    token = cfg("feedback_token") or cfg("telegram_token")
    chat_id = cfg("feedback_chat_id") or cfg("owner_id")
    for chunk in _message(report):
        _telegram_request(chunk, token, chat_id)


def _deliver(report):
    with _LOCK:
        lock = _DELIVERY_LOCKS.setdefault(report["id"], threading.Lock())
    with lock:
        try:
            _send_telegram(report)
            report["delivery"] = {"status": "sent", "updated_at": time.time(), "error": ""}
        except Exception as exc:
            report["delivery"] = {"status": "pending", "updated_at": time.time(),
                                  "error": _clean("%s: %s" % (type(exc).__name__, exc), 300)}
        _save(report)
    return report


def screenshot_data(value):
    import base64
    import io
    from PIL import Image
    if not isinstance(value, str) or len(value) > 2000000:
        raise ValueError("Снимок слишком большой")
    try:
        with Image.open(io.BytesIO(base64.b64decode(value, validate=True))) as im:
            if im.format not in ("PNG", "JPEG", "WEBP") or max(im.size) > 2048:
                raise ValueError("Нужен снимок до 2048 пикселей")
            out = io.BytesIO()
            pixels = im.convert("RGB")
            pixels.info.clear()
            pixels.save(out, "JPEG", quality=86)
            if out.tell() > 1500000:
                raise ValueError("Уменьшите снимок")
            return base64.b64encode(out.getvalue()).decode()
    except (OSError, Image.DecompressionBombError) as e:
        raise ValueError("Не удалось прочитать снимок") from e


def submit(kind, text, *, automatic=False, stack="", context=None, relay=False, screenshot=""):

    if kind not in CATEGORIES:
        raise ValueError("Выберите тип сообщения")
    if not isinstance(text, str):
        raise ValueError("Нужен текст сообщения")
    text = text.strip()
    if not text and kind != "error":
        raise ValueError("Напишите сообщение")
    if not text and not stack:
        raise ValueError("В отчёте нет описания ошибки")
    relay = channel.enabled() if automatic else relay
    now = datetime.datetime.now(datetime.timezone.utc)
    report = {
        "v": 1,
        "id": now.strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex,
        "created_at": now.isoformat(timespec="seconds"),
        "kind": kind,
        "text": _clean(text, MAX_TEXT),
        "automatic": bool(automatic),
        "app_version": _version(),
        "context": _context(context),
        "stack": _clean(stack, MAX_STACK),
        "delivery": {"status": "pending" if _configured() else "local",
                     "updated_at": time.time(), "error": ""},
    }
    if screenshot and not automatic:
        report["screenshot"] = screenshot_data(screenshot)
    if automatic:
        # Не отправляем произвольные сообщения об ошибке, трассировки, URL и имена файлов.
        info = report["context"]
        frames = re.findall(r'([a-zA-Z0-9_]+\.(?:py|js))["\x27:]*(?:, line |:)(\d+)', str(stack))
        category = re.search(r"\b[A-Za-z]{0,40}(?:Error|Exception)\b", str(text))
        report["text"] = category.group() if category else "Ошибка приложения"
        report["stack"] = report["text"] + " " + " ".join("%s:%s" % pair for pair in frames[-8:])
        report["context"] = {k: v for k, v in info.items() if k in ("source", "mode", "viewport", "section")
                             and isinstance(v, str) and re.fullmatch(r"[\w .:-]{1,60}", v)}
        report["delivery"]["status"] = "local"
    if relay:
        report["delivery"] = {"status": "pending", "channel": "relay", "updated_at": time.time()}
        if automatic or kind == "error":
            report["diagnostics"] = channel.diagnostics(_HARDWARE, cfg("workdir") or ".", text)
        directory = channel.inbox_path()
        channel.save(directory / (report["id"] + ".json"), report)
        threading.Thread(target=channel.retry, args=(directory,), daemon=True).start()
        return public(report)
    _save(report)
    if _configured() and not automatic:
        report = _deliver(report)
    return public(report)


def public(report):
    delivery = (report.get("delivery") or {}).get("status", "local")
    if delivery == "sent":
        message = "Сообщение отправлено разработчику."
    elif delivery == "pending":
        message = "Сохранено в очереди. Ждём подтверждения с ПК разработчика."
    else:
        message = "Сообщение сохранено в папке отчётов на этом ПК."
    return {"ok": True, "id": report["id"], "delivery": delivery, "msg": message}


def status():
    pending = 0
    try:
        names = os.listdir(report_dir())
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(report_dir(), name), encoding="utf-8") as file:
                report = json.load(file)
            pending += (report.get("delivery") or {}).get("status") == "pending"
        except (OSError, ValueError, TypeError):
            pass
    from importlib.util import find_spec
    return {"ok": True, "configured": _configured(), "pending": pending, "crypto": bool(find_spec("cryptography")),
            "version": _version(), "report_dir": report_dir(), "allow_auto": channel.enabled()}


def retry_pending(limit=30):
    if not _configured() or not _RETRY_LOCK.acquire(blocking=False):
        return
    try:
        try:
            names = sorted(os.listdir(report_dir()))
        except OSError:
            return
        tried = 0
        for name in names:
            if tried >= limit:
                break
            if not name.endswith(".json"):
                continue
            try:
                path = os.path.join(report_dir(), name)
                with open(path, encoding="utf-8") as file:
                    report = json.load(file)
                if report.get("v") != 1 or report.get("id") != name[:-5]:
                    continue
                if report.get("delivery", {}).get("channel") or (report.get("delivery") or {}).get("status") != "pending":
                    continue
                tried += 1
                _deliver(report)
            except (OSError, ValueError, TypeError):
                continue
    finally:
        _RETRY_LOCK.release()


def start_retry_worker():
    global _RETRY_STARTED
    if _RETRY_STARTED:
        return
    _RETRY_STARTED = True

    def loop():
        while True:
            try:
                channel.retry(channel.inbox_path())
                retry_pending()
                if channel.enabled() and not _HARDWARE:
                    from . import hardware
                    _HARDWARE.update(hardware.detect())
            except Exception:
                pass
            time.sleep(60)

    threading.Thread(target=loop, daemon=True, name="feedback-retry").start()


_RECENT = {}


def report_job(source, exc):
    if channel.enabled() and time.time() - _RECENT.get(source, 0) > 60:
        _RECENT[source] = time.time()
        capture_exception(source, exc)


def capture_exception(source, exc=None, context=None):
    if getattr(_IN_REPORTER, "active", False):
        return
    _IN_REPORTER.active = True
    try:
        if exc is None:
            exc = sys_exc_info()[1]
        if exc is None:
            return
        stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        details = {"source": source}
        details.update(_context(context))
        submit("error", "%s: %s" % (type(exc).__name__, exc), automatic=True,
               stack=stack, context=details)
    except Exception:
        pass
    finally:
        _IN_REPORTER.active = False


def sys_exc_info():
    import sys
    return sys.exc_info()


def install_exception_hooks():
    global _HOOKS_INSTALLED
    if _HOOKS_INSTALLED:
        return
    _HOOKS_INSTALLED = True
    import sys
    previous_sys = sys.excepthook
    previous_thread = threading.excepthook

    def sys_hook(exc_type, exc, tb):
        capture_exception("process", exc)
        previous_sys(exc_type, exc, tb)

    def thread_hook(args):
        capture_exception("thread:" + str(args.thread.name), args.exc_value)
        previous_thread(args)

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook


def handle_post(handler):
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > MAX_BODY:
        return handler._json({"ok": False, "msg": "Пустое или слишком большое сообщение"}, 400)
    try:
        body = json.loads(handler.rfile.read(length).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError
        if handler.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise ValueError("Нужен JSON")
        if isinstance(body.get("allow_auto"), bool):
            channel.consent(body["allow_auto"])
            return handler._json(status())
        result = submit(body.get("kind"), body.get("text", ""), automatic=body.get("automatic") is True,
                        stack=body.get("stack", ""), context=body.get("context"), relay=body.get("relay") is True,
                        screenshot=body.get("screenshot", ""))
    except (ValueError, TypeError, UnicodeError) as exc:
        return handler._json({"ok": False, "msg": str(exc) or "Некорректный запрос"}, 400)
    except OSError as exc:
        return handler._json({"ok": False, "msg": "Не удалось сохранить сообщение: %s" % exc}, 500)
    handler._json(result)


def open_reports():
    path = report_dir()
    os.makedirs(path, exist_ok=True)
    if os.name != "nt":
        return {"ok": False, "msg": "Открытие папки доступно только в Windows"}
    os.startfile(path)  # noqa: PTH — локальный проводник по явной кнопке пользователя
    return {"ok": True, "msg": "Открыта папка отчётов"}
