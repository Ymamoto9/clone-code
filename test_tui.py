# -*- coding: utf-8 -*-
"""Headless-тест TUI: вбиваем задачу, ждём ответ агента, проверяем файл."""
import asyncio, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # корень репозитория

from tests._sandbox import SANDBOX
TEST_FILE = os.path.join(SANDBOX, "tui_test.txt")
if os.path.exists(TEST_FILE):
    os.remove(TEST_FILE)

from klod.tui import KlodTUI

async def main():
    app = KlodTUI()
    async with app.run_test(size=(110, 36)) as pilot:
        inp = app.query_one("#input")
        inp.value = f"Создай файл {TEST_FILE} с текстом «TUI работает» и подтверди создание."
        await pilot.press("enter")
        t0 = time.time()
        while app.busy and time.time() - t0 < 240:
            await pilot.pause(1.0)
        await pilot.pause(0.5)
        chat = app.query_one("#chat")
        texts = []
        for w in chat.children:
            try:
                texts.append(str(w.renderable if hasattr(w, "renderable") else w))
            except Exception:
                pass
        joined = "\n".join(texts)
        print("BUSY:", app.busy)
        print("ФАЙЛ СУЩЕСТВУЕТ:", os.path.exists(TEST_FILE))
        if os.path.exists(TEST_FILE):
            print("СОДЕРЖИМОЕ:", open(TEST_FILE, encoding="utf-8").read())
        print("--- виджеты чата (первые 15) ---")
        for t in texts[:15]:
            print(" |", t[:100].replace("\n", " "))
        print("E2E:", "PASS" if os.path.exists(TEST_FILE) and not app.busy else "FAIL")

asyncio.run(main())
