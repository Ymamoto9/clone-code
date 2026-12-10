# -*- coding: utf-8 -*-
"""Проверка стартовой устойчивости TG-бота: get_me() ретраится, polling рестартует по сети.
Без моделей, без реального Telegram, config.json не трогается."""
import asyncio, os, sys, tempfile, io, contextlib
_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(_HERE)
sys.path.insert(0, _HERE)
from klod import config
config.ROOT = tempfile.mkdtemp(prefix="klod_tg_retry_")      # изоляция: set_cfg писал бы реальный config.json
for k in list(sys.modules):
    if k == "klod" or k.startswith("klod."):
        del sys.modules[k]
from klod import telegram_bot as tb
from aiogram import exceptions as tg_exc

calls = {"get_me": 0, "poll": 0}
class FakeBot:
    session = type("S", (), {"close": staticmethod(lambda: asyncio.sleep(0))})()
    async def get_me(self):
        calls["get_me"] += 1
        if calls["get_me"] <= 3:
            raise tg_exc.TelegramNetworkError(None, "HTTP Client says - ClientConnectorError: Cannot connect to host api.telegram.org:443")
        return type("Me", (), {"username": "Clone_code_bot", "id": 1234567890})()
class FakeDP:
    def __init__(self, *a, **k): pass
    async def start_polling(self, bot):
        calls["poll"] += 1
        if calls["poll"] == 1:
            raise tg_exc.TelegramNetworkError(None, "Server disconnected")
        return None
tb._make_bot = lambda token: FakeBot()
tb.Dispatcher = FakeDP
tb.try_lock = lambda: object()
tb.register_handlers = lambda *a, **k: None
tb.start_idle_watchdog = lambda *a, **k: None
tb.cron_mod.start_scheduler = lambda **k: None
tb.projects.ensure_dirs = lambda: None
tb._sleep = asyncio.sleep
async def fast_sleep(s):           # не ждать реальные 5/10/15 с
    await tb._sleep(0)
asyncio.sleep = fast_sleep
out = io.StringIO()
with contextlib.redirect_stdout(out):
    asyncio.run(tb.main())
text = out.getvalue()
print(text)
ok = True
def check(cond, name):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok = ok and cond
check(calls["get_me"] == 4, "get_me позван 4 раза (3 отказа + успех), было %d" % calls["get_me"])
check(text.count("Telegram недоступен при старте") == 3, "3 записи о недоступности")
check("повтор через 5 с" in text and "повтор через 10 с" in text and "повтор через 15 с" in text, "backoff 5/10/15")
check("Clone Code Telegram-бот запущен: @Clone_code_bot" in text, "бот запустился после недоступности")
check(calls["poll"] == 2, "polling перезапущен после сетевой ошибки, вызовов %d" % calls["poll"])
check("polling упал по сети" in text, "лог рестарта polling")
check(text.startswith("=== ["), "метка времени в начале лога")
# не-сетевая ошибка polling должна пробрасываться (конфликт getUpdates и т.п.)
calls["poll"] = 0
class DPConflict(FakeDP):
    async def start_polling(self, bot):
        calls["poll"] += 1
        raise tg_exc.TelegramConflictError(None, "terminated by other getUpdates request")
tb.Dispatcher = DPConflict
try:
    with contextlib.redirect_stdout(io.StringIO()):
        asyncio.run(tb.main())
    check(False, "TelegramConflictError проброшена")
except tg_exc.TelegramConflictError:
    check(True, "TelegramConflictError проброшена (не глотается)")
print("ALL OK" if ok else "SOME FAILED")
sys.stdout.flush(); sys.stderr.flush(); os._exit(0 if ok else 1)
