# -*- coding: utf-8 -*-
"""Clone Code TUI — полноэкранный интерфейс агента в стиле Claude Code.

Стриминг ответа по мере генерации, спиннер, события инструментов, markdown.
"""
import threading, time

from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Header, Footer, Static, Input
from textual.binding import Binding

from .agent import Agent
from .config import cfg
from . import server as srv
from . import projects
from . import cron as cron_mod

TOOL_LABELS = {
    "write_file": "📝 пишу файл",
    "read_file": "📖 читаю файл",
    "list_dir": "📁 смотрю папку",
    "run_cmd": "⚙️ выполняю команду",
    "gen_image": "🎨 генерирую картинку",
    "gen_video": "🎬 делаю видео",
    "vision_check": "👀 смотрю на картинку",
    "ask_user": "❓ вопрос",
}


class KlodTUI(App):
    TITLE = "Clone Code — локальный агент"
    SUB_TITLE = "как Claude Code, но на твоих моделях"
    CSS = """
    Screen { background: $surface; }
    #chat { padding: 1 2; }
    #chat Static { margin-bottom: 1; }
    .user  { color: $accent; text-style: bold; margin-top: 1; }
    .klod  { color: $text; }
    .tool  { color: $warning; text-style: italic; }
    .toolres { color: $text-muted; text-style: italic; }
    .status { color: $success; text-style: italic; }
    .sys   { color: $text-muted; }
    #input { dock: bottom; margin: 0 1 1 1; }
    Footer { background: $panel; }
    """
    BINDINGS = [
        Binding("ctrl+q", "quit", "Выход"),
        Binding("ctrl+n", "new_chat", "Новый диалог"),
    ]

    def __init__(self):
        super().__init__()
        self.agent = None
        self.busy = False
        self._md_parts = []       # накапливаемый текст текущего блока
        self._md_widget = None    # Static, куда льётся текст
        self._status_w = None
        self._ask_queue = None
        self._asking = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield VerticalScroll(id="chat")
        yield Input(placeholder="Опиши задачу… (/new — новый диалог, Ctrl+Q — выход)", id="input")
        yield Footer()

    def on_mount(self):
        self.query_one("#input").focus()
        self.add_line("sys", "Добро пожаловать в Clone Code. Напиши задачу — уточню детали, напишу код, "
                             "сгенерирую картинки/видео и проверю результат.\n"
                             "Модель: " + cfg("brain_model").rsplit("\\", 1)[-1])
        self.add_line("sys", "Первый запрос может занять пару минут (прогрузка модели).")

    # ---------- вывод ----------

    def add_line(self, style, text):
        w = Static(text, classes=style)
        chat = self.query_one("#chat")
        chat.mount(w)
        chat.scroll_end(animate=False)

    def stream_text(self, delta):
        self._md_parts.append(delta)
        if self._md_widget is None:
            self._md_widget = Static(classes="klod")
            self.query_one("#chat").mount(self._md_widget)
        txt = "".join(self._md_parts)
        try:
            from rich.markdown import Markdown
            self._md_widget.update(Markdown(txt))
        except Exception:
            self._md_widget.update(txt)
        self.query_one("#chat").scroll_end(animate=False)

    def set_status(self, s, warn=True):
        if self._status_w is None:
            self._status_w = Static(classes="status")
            self.query_one("#chat").mount(self._status_w)
        self._status_w.update(("⏳ " if warn else "· ") + s)
        self.query_one("#chat").scroll_end(animate=False)

    # ---------- события агента (из рабочего потока) ----------

    def on_agent_event(self, ev):
        t = ev.get("type")
        if t == "status":
            self.set_status(ev["s"])
        elif t == "step":
            n, mx = ev.get("n") or 0, ev.get("max") or 0
            self.set_status("шаг %d%s · думаю…" % (n, "/%d" % mx if mx else ""))
        elif t == "notify":
            self.add_line("tool", "📣 " + str(ev.get("text", ""))[:200])
        elif t == "text":
            self.stream_text(ev["s"])
        elif t == "text_reset":
            self._md_parts = []
            self._md_widget = None
        elif t == "tool":
            label = TOOL_LABELS.get(ev["name"], "🔧 " + ev["name"])
            a = ev.get("args") or {}
            hint = ""
            if ev["name"] in ("read_file", "write_file", "list_dir"):
                hint = " " + str(a.get("path", ""))
            elif ev["name"] == "run_cmd":
                hint = " " + str(a.get("command", ""))[:120]
            elif ev["name"] in ("gen_image", "gen_video", "vision_check"):
                hint = " " + str(a.get("prompt") or a.get("motion_prompt")
                                 or a.get("image_path") or "")[:120]
            self.add_line("tool", f"{label}{hint}")
        elif t == "tool_result":
            prev = (ev.get("preview") or "").replace("\n", " ")[:200]
            self.add_line("toolres", f"   → {prev}")
        elif t == "done":
            self.busy = False
            inp = self.query_one("#input")
            inp.disabled = False
            inp.focus()
            u = self.agent.last_usage if self.agent else None
            if u and u.get("n_ctx"):
                pct = min(100, round(u["prompt"] / u["n_ctx"] * 100))
                self.add_line("sys", f"– контекст: {u['prompt']} / {u['n_ctx']} tok ({pct}%)")

    # ---------- ask_user из рабочего потока ----------

    def ask_ui(self, question, options):
        lines = ["❓ " + question]
        for i, o in enumerate(options, 1):
            lines.append(f"  {i}. {o}")
        self.call_from_thread(self.add_line, "klod", "\n".join(lines))
        self.call_from_thread(self.set_status, "жду твой ответ в поле внизу…")
        # ждём ввод пользователя
        self._ask_queue = None
        self._asking = True
        self.call_from_thread(self._enable_input_for_answer)
        while self._ask_queue is None:
            time.sleep(0.2)
        ans = self._ask_queue
        self._ask_queue = None
        self._asking = False
        if ans.isdigit() and 1 <= int(ans) <= len(options):
            return options[int(ans) - 1]
        return ans or (options[0] if options else "ок")

    def _enable_input_for_answer(self):
        self.add_line("sys", "(напиши номер варианта или свой ответ)")
        inp = self.query_one("#input")
        inp.disabled = False
        inp.focus()

    # ---------- отправка задачи ----------

    def _worker(self, text):
        ask_fn = lambda q, o: self.ask_ui(q, o)
        try:
            self.agent.run_stream(text, lambda ev: self.call_from_thread(self.on_agent_event, ev))
        except Exception as e:
            self.call_from_thread(self.add_line, "tool", f"💥 Ошибка: {e}")
            self.call_from_thread(self.on_agent_event, {"type": "done", "text": ""})

    def on_input_submitted(self, event: Input.Submitted):
        text = event.value.strip()
        event.input.value = ""
        if not text:
            return
        if text in ("/exit", "/quit"):
            self.exit()
            return
        if text == "/new":
            self.agent = None
            self.add_line("sys", "— новый диалог, память очищена —")
            return
        if text == "/projects":
            rows = ["- %s%s — код: %s" % (p["name"], " ← активный" if p["active"] else "", p["path"])
                    for p in projects.list()]
            self.add_line("sys", "Проекты:\n" + "\n".join(rows) + "\nПереключить: /project <имя>")
            return
        if text.startswith("/project "):
            switched, msg = projects.switch(text.split()[1])
            if switched:
                self.agent = None
                self.add_line("sys", "✅ " + msg + " (диалог сброшен)")
            else:
                self.add_line("sys", "⚠️ " + msg)
            return
        if text == "/context":
            a = self.agent
            u = a.last_usage if a else None
            if not u or not u.get("n_ctx"):
                self.add_line("sys", "Контекст ещё не измерен — задай вопрос.")
                return
            pct = min(100, round(u["prompt"] / u["n_ctx"] * 100))
            w = 40
            filled = round(w * pct / 100)
            self.add_line("sys", "Контекст: [" + "█" * filled + "·" * (w - filled) + "] %d%%\n"
                          "занято %d / %d tok, свободно %d" %
                          (pct, u["prompt"], u["n_ctx"], max(0, u["n_ctx"] - u["prompt"])))
            return
        if text == "/cron":
            self.add_line("sys", "⏰ " + cron_mod.fmt_jobs())
            return
        if text == "/stop":
            if self.busy and self.agent is not None:
                self.agent.stop()
                self.add_line("sys", "⏹ останавливаю…")
            else:
                self.add_line("sys", "Сейчас ничего не выполняется.")
            return
        if text.startswith("/"):
            self.add_line("sys", "Команды: /new, /stop, /projects, /project <имя>, /cron, /exit")
            return
        if self.busy:
            # свободный текст во время вопроса — это ответ
            if getattr(self, "_asking", False):
                self._ask_queue = text
            else:
                self.add_line("sys", "⏳ Я ещё работаю, подожди.")
            return
        if self.agent is None:
            self.agent = Agent(ask_fn=lambda q, o: self.ask_ui(q, o))
        self.add_line("user", "Ты: " + text)
        self.busy = True
        event.input.disabled = True
        self.set_status("думаю…")
        threading.Thread(target=self._worker, args=(text,), daemon=True).start()

    def action_new_chat(self):
        self.agent = None
        self.add_line("sys", "— новый диалог, память очищена —")


def main():
    import os
    srv.OWNS_MODELS = True     # TUI — владелец моделей: при выходе убить все
    projects.ensure_dirs()
    cron_mod.start_scheduler()
    KlodTUI().run()
