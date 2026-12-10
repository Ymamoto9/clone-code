# -*- coding: utf-8 -*-
"""Полный E2E-тест агента KLOD с заглушкой ask_user."""
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # корень репозитория
import os
from tests._sandbox import SANDBOX
E2E = os.path.join(SANDBOX, "e2e_test.txt").replace("\\", "/")
from klod.agent import Agent

def fake_ask(q, options):
    return options[0] if options else "ок"

a = Agent(ask_fn=fake_ask, log=lambda s: print(s, flush=True))
ans = a.run("Создай файл " + E2E + " со строкой «агент работает», проверь, что он существует, и выведи его содержимое через инструмент чтения. Ответь по-русски.")
print("=== ФИНАЛЬНЫЙ ОТВЕТ ===")
print(ans)
