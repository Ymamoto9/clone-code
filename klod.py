# -*- coding: utf-8 -*-
"""Точка входа Clone Code.

    python klod.py app | chat | telegram | autostart | autostart-off | uninstall | setup | test
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

USAGE = """Режимы:
  app            окно приложения (то же, что CloneCode.bat)
  chat | tui     терминальный интерфейс
  telegram       Telegram-бот (нужен telegram_token в config.json)
  autostart      запускать Telegram-бота при входе в Windows
  autostart-off  убрать бота из автозагрузки
  uninstall      убрать ярлыки, автозагрузку и .venv (модели и данные не трогает)
  setup          мастер установки из исходников (installer/installer.py)
  test [текст]   прогон агента без интерфейса"""

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "chat"
    if mode == "chat" or mode == "tui":
        from klod.tui import main as tui_main
        tui_main()
    elif mode == "app":
        from klod.webui import main as app_main
        app_main()
    elif mode == "app-window":
        from klod.webui import _native_window_child
        sys.exit(_native_window_child(sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5] == "1"))
    elif mode == "telegram":
        import asyncio
        from klod.telegram_bot import main as tg
        asyncio.run(tg())
    elif mode == "autostart":
        from klod import autostart
        print(autostart.install())
    elif mode == "autostart-off":
        from klod import autostart
        print(autostart.remove())
    elif mode == "uninstall":
        from klod import autostart
        print(autostart.uninstall())
    elif mode == "setup":
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "installer"))
        import installer  # noqa: F401  (модуль установщика: мастер Tkinter)
        sys.exit(installer.main(sys.argv[2:]))
    elif mode == "test":
        from klod.agent import Agent
        a = Agent(ask_fn=lambda q, o: (o[0] if o else "ок"))
        work = os.path.join(os.path.expanduser("~"), "test_hello.txt")
        print(a.run(sys.argv[2] if len(sys.argv) > 2 else
                    "Создай файл %s со строкой «Clone Code работает» и проверь, что он существует." % work))
    else:
        print(USAGE)

if __name__ == "__main__":
    main()
