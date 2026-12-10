# -*- coding: utf-8 -*-
"""Тест Telegram-бота Clone Code на синтетических Update через настоящий Dispatcher (aiogram 3).
Сеть не нужна: методы Bot подменяются моками, агент — фейковый. Реальный мозг не требуется.

Запуск: .venv/Scripts/python.exe tests/test_telegram.py
"""
import asyncio, os, sys, threading, time, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from _sandbox import TEST_ROOT
from klod import config, projects
config.ROOT = TEST_ROOT       # не трогаем настоящий config.json
if "test_klod" not in [p["name"] for p in projects.list()]:
    projects.create("test_klod", TEST_ROOT)
prev = projects.active()
projects.switch("test_klod")
projects.ensure_dirs()
# проверка «Бот приватный» имеет смысл только в приватном режиме — не зависим от config.json
prev_public = config.cfg("telegram_public", False)
prev_owner = config.cfg("owner_id", 0)       # тест перезаписывает owner_id — потом возвращаем как было
config.set_cfg("telegram_public", False)


def restore_cfg():
    """Вернуть config.json как был до теста (и при нормальном конце, и при аварии)."""
    config.set_cfg("owner_id", prev_owner)
    config.set_cfg("telegram_public", prev_public)

from aiogram import Bot, Dispatcher
from aiogram.types import Message, Chat, User, Update, CallbackQuery, InlineKeyboardMarkup
import klod.telegram_bot as tg
import klod.agent as agent_mod

FAILS = []
def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + str(info)[:300]) if (info and not cond) else ""))
    if not cond:
        FAILS.append(name)

OWNER = 123456789
STRANGER = 111111111
CHAT = OWNER

class FakeNote:
    def __init__(self, log): self.log = log; self.deleted = False
    async def edit_text(self, text, **kw): self.log.append(("edit", text))
    async def delete(self): self.deleted = True; self.log.append(("delete", ""))

class FakeSession:
    """Фейковая сессия aiogram: ловит Method-объекты (SendMessage, EditMessageText, SendPhoto…), сеть не нужна."""
    def __init__(self, log):
        self.log, self.n = log, 0
    async def __call__(self, bot, method, timeout=None):
        name = type(method).__name__
        self.log.append((name, method))
        if name == "SendMessage":
            self.n += 1
            m = Message(message_id=self.n, date=datetime.datetime.now(),
                        chat=Chat(id=method.chat_id, type="private"), text=method.text,
                        reply_markup=method.reply_markup)
            m.as_(bot)
            return m
        if name == "GetMe":
            return User(id=1234567890, is_bot=True, first_name="Clone Code", username="Clone_code_bot")
        return True
    async def close(self):
        pass

class FakeBot(Bot):
    """Настоящий Bot с токеном из конфига, но с фейковой сессией; download пишет файл на диск."""
    def __init__(self, token, log):
        super().__init__(token)
        self.log = log
        self.session = FakeSession(log)
    async def download(self, src, destination=None, **kw):
        self.log.append(("Download", None, destination))
        with open(destination, "wb") as f: f.write(b"FAKEIMG")
        return destination

class FakeAgent:
    behaviour = "plain"      # plain | ask | slow
    stop_called = False
    def __init__(self, ask_fn=None, log=None, model="auto"):
        self.ask_fn, self.last_usage, self.session_id = ask_fn, {"prompt": 1234, "n_ctx": 16384}, None
    def run_stream(self, text, on_event):
        if FakeAgent.behaviour == "slow":
            for i in range(50):
                on_event({"type": "tool", "name": "run_cmd", "args": {"command": "step %d" % i}})
                time.sleep(0.02)
            time.sleep(2)
            return "медленный ответ"
        on_event({"type": "tool", "name": "read_file", "args": {"path": "E:\\x\\a.py"}})
        on_event({"type": "tool_result", "name": "read_file", "state": "ok", "preview": "содержимое файла\\n" + MEDIA})
        on_event({"type": "notify", "text": "промежуточное сообщение"})
        on_event({"type": "status", "s": "работаю"})
        if FakeAgent.behaviour == "ask":
            ans = self.ask_fn("Какой цвет?", ["красный", "синий"])
            return "Ты выбрал: %s" % ans
        long = "Ответ **жирный** и `код`.\n" + ("строка текста номер один\n" * 400)
        return long + "\nФайл: " + MEDIA
    def stop(self): FakeAgent.stop_called = True
RealAgent = tg.Agent
tg.Agent = FakeAgent          # get_agent() создаёт агента через это имя; agent_mod.Agent не трогаем (внутри agent.py есть Agent._REFUSAL_RE)

MEDIA = os.path.join(TEST_ROOT, "tg_media.png")
with open(MEDIA, "wb") as f:      # настоящий маленький PNG (1x1)
    import base64
    f.write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="))

def text_update(uid, text, mid=1, caption=None, photo=None, document=None):
    m = Message(message_id=mid, date=datetime.datetime.now(), chat=Chat(id=uid, type="private"),
                from_user=User(id=uid, is_bot=False, first_name="Тест"), text=text,
                caption=caption, photo=photo, document=document)
    return Update(update_id=mid, message=m)

async def body():
    log = []
    bot = FakeBot(config.cfg("telegram_token"), log)
    tg._MAIN_LOOP = asyncio.get_running_loop()
    tg.agents.clear(); tg.busy.clear(); tg.pending.clear()
    FakeAgent.behaviour = "plain"; FakeAgent.stop_called = False
    dp = Dispatcher()
    state = {"owner": 0}                     # как в main(): owner_id из config (0 = ещё не зафиксирован)
    tg.register_handlers(dp, bot, state)
    projects.switch("test_klod")

    def SENT(): return [m for n, m in log if n == "SendMessage"]
    def EDITS(): return [m for n, m in log if n == "EditMessageText"]
    def DELETES(): return [m for n, m in log if n == "DeleteMessage"]
    def MEDIA_SENT(): return [(n, getattr(m, {"SendPhoto": "photo", "SendVideo": "video", "SendAnimation": "animation", "SendDocument": "document"}[n]).path)
                         for n, m in log if n in ("SendPhoto", "SendVideo", "SendAnimation", "SendDocument")]
    def kb_message():
        for m in reversed(SENT()):
            if m.reply_markup is not None:
                msg = Message(message_id=1, date=datetime.datetime.now(), chat=Chat(id=m.chat_id, type="private"),
                              text=m.text, reply_markup=m.reply_markup)
                msg.as_(bot)
                return msg
        return None

    # 1. владелец уже известен из config (owner_id) -> чужой отвергается и владельцем не становится
    state["owner"] = OWNER
    await dp.feed_update(bot, text_update(STRANGER, "привет"))
    check("чужой при известном владельце — «Бот приватный»", SENT() and "приватный" in SENT()[-1].text, SENT()[-1].text[:80])
    check("владелец не сменился", state["owner"] == OWNER, state)

    # 1b. config без владельца: первый написавший становится владельцем и сохраняется в config
    log.clear(); state["owner"] = 0; config.set_cfg("owner_id", 0)
    await dp.feed_update(bot, text_update(OWNER, "/help", 2))
    check("/help доступен без владельца и НЕ фиксирует владельца", "Clone Code" in SENT()[-1].text and state["owner"] == 0, SENT()[-1].text[:60])
    log.clear()
    await dp.feed_update(bot, text_update(OWNER, "привет, я хозяин", 22))
    check("первый написавший текст становится владельцем", state["owner"] == OWNER, state)
    check("owner_id записан в config (переживёт перезапуск)", config.cfg("owner_id") == OWNER)
    log.clear(); state["owner"] = OWNER

    # 3. обычное сообщение: «Думаю…» + прогресс-редактирования + медиа + длинный ответ частями + usage
    log.clear()
    await dp.feed_update(bot, text_update(OWNER, "сделай дело", 3))
    sends = SENT()
    check("«Думаю…» отправлено до ответа", sends and "Думаю" in sends[0].text, [s.text[:40] for s in sends])
    check("прогресс-редактирования «Думаю…» были (инструмент/статус)", any(("read_file" in m.text) or ("работаю" in m.text) or ("промежуточное" in m.text) for m in EDITS()), [m.text[:60] for m in EDITS()])
    check("«Думаю…» удалено в конце", len(DELETES()) >= 1, len(DELETES()))
    check("фото из результата отправлено", ("SendPhoto", MEDIA) in MEDIA_SENT(), MEDIA_SENT())
    answers = [s for s in sends[1:] if "строка текста номер один" in s.text]
    total_lines = sum(s.text.count("строка текста номер один") for s in answers)
    check("длинный ответ разбит на части ≤4000 без потери текста (HTML-разметка)",
          len(answers) >= 2 and all(len(s.text) <= 4000 for s in answers) and total_lines == 400
          and "<b>жирный</b>" in answers[0].text and answers[0].parse_mode == "HTML", [len(s.text) for s in answers])
    check("usage дописан в конец ответа", bool(answers) and "контекст: 1234 / 16384 tok" in answers[-1].text, answers[-1].text[-80:] if answers else "")
    check("после ответа агент не занят", CHAT not in tg.busy)

    # 4. /status, /stop без задачи, /new, неизвестная команда
    log.clear()
    await dp.feed_update(bot, text_update(OWNER, "/status", 4))
    check("/status отвечает (готов, проект, контекст)", "готов" in SENT()[-1].text and "test_klod" in SENT()[-1].text and "1234" in SENT()[-1].text, SENT()[-1].text)
    await dp.feed_update(bot, text_update(OWNER, "/stop", 5))
    check("/stop без задачи — «ничего не выполняется»", "ничего" in SENT()[-1].text, SENT()[-1].text)
    await dp.feed_update(bot, text_update(OWNER, "/new", 6))
    check("/new сбрасывает агента", CHAT not in tg.agents and "новый диалог" in SENT()[-1].text)
    await dp.feed_update(bot, text_update(OWNER, "/unknowncmd", 7))
    check("неизвестная команда -> подсказка", "Не знаю такую команду" in SENT()[-1].text)

    # 5. busy: второе сообщение во время работы — вежливый отказ; /stop — прерывает
    log.clear(); FakeAgent.behaviour = "slow"
    t = asyncio.create_task(dp.feed_update(bot, text_update(OWNER, "долгая задача", 8)))
    await asyncio.sleep(0.3)
    check("во время работы busy", CHAT in tg.busy)
    await dp.feed_update(bot, text_update(OWNER, "ещё задача", 9))
    check("второе сообщение — «Я ещё работаю»", "ещё работаю" in SENT()[-1].text, SENT()[-1].text)
    await dp.feed_update(bot, text_update(OWNER, "/stop", 10))
    await asyncio.sleep(0.1)
    check("/stop вызывает agent.stop()", FakeAgent.stop_called)
    await asyncio.wait_for(t, 10)
    check("после stop busy снят и «Думаю…» удалено", CHAT not in tg.busy and len(DELETES()) >= 1)

    # 6. вопрос агентом: кнопки + ответ колбэком
    log.clear(); FakeAgent.behaviour = "ask"
    tg.agents.clear()
    t = asyncio.create_task(dp.feed_update(bot, text_update(OWNER, "спроси меня", 11)))
    kbm = None
    for _ in range(100):
        await asyncio.sleep(0.05)
        kbm = kb_message()
        if CHAT in tg.pending and kbm is not None:
            break
    check("вопрос отправлен с кнопками (2 варианта)", kbm is not None and len(kbm.reply_markup.inline_keyboard) == 2
          and "Какой цвет" in kbm.text, [m.text[:40] for m in SENT()] + [str(e)[:80] for e in tg.pending.values()])
    if kbm is None:                      # не зависать: отпустить поток агента
        for v in tg.pending.values(): v["event"].set()
        await asyncio.wait_for(t, 15)
        raise SystemExit("ask-флоу сломан")
    cq = CallbackQuery(id="cb1", from_user=User(id=OWNER, is_bot=False, first_name="Тест"), chat_instance="ci",
                       data="ans:2", message=kbm)
    await dp.feed_update(bot, Update(update_id=12, callback_query=cq))
    await asyncio.wait_for(t, 10)
    answers = [s for s in SENT() if "Ты выбрал" in s.text]
    check("ответ по кнопке #2 («синий») дошёл до агента", answers and "синий" in answers[-1].text, [s.text[:40] for s in SENT()])
    check("pending очищен", CHAT not in tg.pending)
    check("колбэк подтверждён (answer_callback_query)", any(n == "AnswerCallbackQuery" for n, m in log))

    # 6b. свободный текст вместо кнопки
    log.clear(); tg.agents.clear()
    t = asyncio.create_task(dp.feed_update(bot, text_update(OWNER, "спроси ещё", 13)))
    for _ in range(100):
        await asyncio.sleep(0.05)
        if CHAT in tg.pending and kb_message() is not None:
            break
    if kb_message() is None:
        for v in tg.pending.values(): v["event"].set()
        await asyncio.wait_for(t, 15)
        raise SystemExit("ask-флоу (текст) сломан")
    await dp.feed_update(bot, text_update(OWNER, "мой вариант", 14))
    await asyncio.wait_for(t, 10)
    answers = [s for s in SENT() if "Ты выбрал" in s.text]
    check("свободный текст вместо кнопки принят", answers and "мой вариант" in answers[-1].text and any("Принято" in s.text for s in SENT()), [s.text[:40] for s in SENT()])

    # 7. фото с подписью: файл скачивается (await!), путь уходит агенту в тексте
    log.clear(); FakeAgent.behaviour = "plain"; tg.agents.clear()
    from aiogram.types import PhotoSize
    ph = PhotoSize(file_id="ph1", file_unique_id="u1", width=1, height=1)
    await dp.feed_update(bot, text_update(OWNER, None, 15, caption="что на фото?", photo=[ph]))
    dl = [e[2] for e in log if e[0] == "Download"]
    check("фото скачано через await bot.download", dl and dl[0].endswith(".jpg"), dl)
    check("файл реально создан на диске в downloads проекта", dl and os.path.isfile(dl[0]) and "downloads" in dl[0], dl)

    # 8. /sessions, /projects, /cron
    log.clear()
    for i, cmd in enumerate(("/sessions", "/projects", "/cron")):
        await dp.feed_update(bot, text_update(OWNER, cmd, 20 + i))
    outs = [m.text for m in SENT()]
    check("/sessions, /projects, /cron отвечают", len(outs) == 3 and all(len(o) > 5 for o in outs), outs)

    # 9. cron_notify -> владельцу (из чужого потока через loop бота)
    log.clear()
    def notify_thread():
        tg.cron_notify(bot, {"owner": OWNER}, {"name": "тест", "text": "готово", "result_file": ""})
    th = threading.Thread(target=notify_thread); th.start(); th.join(10)
    await asyncio.sleep(0.2)
    check("cron-уведомление из чужого потока доходит владельцу", SENT() and "тест" in SENT()[0].text and "готово" in SENT()[0].text, [m.text[:40] for m in SENT()])

    tg.Agent = RealAgent
    projects.switch(prev)

async def main():
    try:
        await body()
    except BaseException:
        import traceback; traceback.print_exc()
        restore_cfg()
        print("\nИТОГО (аварийно): %d провалов" % len(FAILS)); os._exit(2)
    restore_cfg()
    print("\nИТОГО: %d провалов" % len(FAILS))
    if FAILS: print("Провалены:", FAILS)
    os._exit(1 if FAILS else 0)   # без ожидания executor-потоков: застрявший ask-поток не должен вешать тест


if __name__ == "__main__":   # модуль можно импортировать (test_tg_real.py берёт отсюда моки)
    asyncio.run(main())
    sys.exit(1 if FAILS else 0)
