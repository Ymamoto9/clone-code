# -*- coding: utf-8 -*-
"""Гибридный тест Telegram: РЕАЛЬНЫЙ агент (локальные модели) -> настоящий конвейер Telegram-бота
(прогресс, форматирование, разбиение, подпись контекста) -> перехваченная отправка (FakeSession).
Сеть Telegram не нужна; модели — настоящие, поэтому тест занимает 20-120 секунд.

Запуск: .venv/Scripts/python.exe tests/test_tg_real.py
"""
import asyncio, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.chdir(ROOT)

from test_telegram import config, projects, tg, FakeBot, text_update, FAILS   # настройка config.ROOT/проекта та же
import klod.agent as agent_mod
tg.Agent = agent_mod.Agent      # test_telegram при импорте подменяет агента фейковым — возвращаем НАСТОЯЩЕГО

async def body():
    log = []
    bot = FakeBot(config.cfg("telegram_token"), log)
    tg._MAIN_LOOP = asyncio.get_running_loop()
    tg.agents.clear(); tg.busy.clear(); tg.pending.clear()
    projects.switch("test_klod")
    uid = config.cfg("owner_id")                       # владелец из config.json

    # --- 1. короткий вопрос: реальный маршрут (fast-модель либо мозг) ---
    t0 = time.time()
    upd = text_update(uid, "Привет! Посчитай: сколько будет 17×23? Ответь одной строкой, без пояснений.")
    m = upd.message
    m.as_(bot)
    await tg.handle_user(m, m.text)
    sent = [getattr(x, "text", str(x)) for n, x in log if n == "SendMessage"]
    for i, x in enumerate(sent):
        print("SENT[%d] >>>" % i, x[:300].replace("\n", " | "))
    print("elapsed %.1fs, SendMessage count=%d" % (time.time() - t0, len(sent)))
    final = sent[-1] if sent else ""
    print("FINAL TEXT >>>", final[:400].replace("\n", " | "))
    ok_num = "391" in final
    ok_foot = "контекст:" in final
    ok_note = any("Думаю" in x for x in sent[:-1]) if len(sent) > 1 else False
    print("PASS ответ содержит 391" if ok_num else "FAIL нет 391")
    print("PASS подпись контекста" if ok_foot else "FAIL нет подписи контекста")
    print("PASS заметка «Думаю…» была" if ok_note else "FAIL заметка «Думаю…» не отправлялась")
    for ok in (ok_num, ok_foot, ok_note):
        if not ok:
            FAILS.append("tg_real")
    # статус после ответа
    st = tg.agents.get(uid)
    print("agent last_usage:", getattr(st, "last_usage", None) if st else None)

def main():
    fails0 = len(FAILS)
    try:
        asyncio.run(body())
    except BaseException as e:
        import traceback; traceback.print_exc()
        FAILS.append("exception")
    print("\nИТОГ: %s" % ("ПРОВАЛОВ %d" % (len(FAILS) - fails0) if len(FAILS) > fails0 else "всё пройдено"))
    sys.stdout.flush()
    os._exit(1 if len(FAILS) > fails0 else 0)   # без ожидания потоков и без atexit-убийства чужих моделей

if __name__ == "__main__":
    main()
