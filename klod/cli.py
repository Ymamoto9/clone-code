# -*- coding: utf-8 -*-
"""Clone Code CLI — терминальный чат с агентом."""
import os, sys, time
from .agent import Agent
from .config import cfg

def ask_cli(question, options):
    print("\n❓ " + question)
    for i, o in enumerate(options, 1):
        print(f"  {i}. {o}")
    print("  (можно ответить своим текстом)")
    a = input("Твой выбор: ").strip()
    if a.isdigit() and 1 <= int(a) <= len(options):
        return options[int(a) - 1]
    return a or (options[0] if options else "")

def main():
    os.makedirs(cfg("workdir"), exist_ok=True)
    agent = Agent(ask_cli, log=lambda s: print(s))
    print("=" * 60)
    print(" Clone Code — твой локальный агент. Модель:", cfg("brain_model"))
    print(" Команды: /new — новый диалог, /exit — выход")
    print("=" * 60)
    while True:
        try:
            text = input("\nТы> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nПока!")
            break
        if not text:
            continue
        if text in ("/exit", "/quit", "выход"):
            print("Пока!")
            break
        if text == "/new":
            agent.reset()
            print("— диалог очищен —")
            continue
        t0 = time.time()
        try:
            answer = agent.run(text)
        except KeyboardInterrupt:
            answer = "(прервано пользователем)"
        except Exception as e:
            answer = f"ОШИБКА: {e}"
        print(f"\nClone Code> {answer}")
        print(f"({time.time() - t0:.0f} c)")

if __name__ == "__main__":
    main()
