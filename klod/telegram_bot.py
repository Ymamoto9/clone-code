# -*- coding: utf-8 -*-
"""Clone Code Telegram-фронт. Тот же агент, что и в веб-интерфейсе / CLI.

Запуск: python klod.py telegram (токен в config.json -> telegram_token).
Первый написавший боту становится владельцем — id сохраняется в config.json
(owner_id), поэтому после перезапуска чужой не станет владельцем.
Фото/документы от владельца сохраняются в <данные проекта>/downloads, агенту уходит путь.

Ответ на вопрос агенту можно прислать текстом (во время вопроса) или нажать кнопку.
Пока агент работает, сообщение «Думаю…» обновляется текущим шагом (инструмент/статус,
не чаще PROGRESS_EVERY сек — лимиты Telegram на editMessage).
Прокси: telegram_proxy в config.json (http://host:port или socks5://…) или env HTTPS_PROXY.

Команды: /new /stop /status /compact /sessions /resume <id> /projects /project <имя> /cron /help
"""
import asyncio, html as html_mod, json, os, re, socket, sys, threading, time, traceback, urllib.request
from .agent import Agent
from .config import cfg, set_cfg
from . import projects
from . import history as hist
from . import cron as cron_mod
from . import server as srv

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (Message, InlineKeyboardMarkup, InlineKeyboardButton,
                           CallbackQuery, FSInputFile)

pending = {}      # chat_id -> {"event": Event, "answer": str|None}
agents = {}       # chat_id -> Agent
busy = set()      # chat_id, где агент сейчас думает
progress = {}     # chat_id -> Progress: чем занят прямо сейчас (для /status)
LOCK_PORT = 8777  # порт-замок от второго инстанса
CHECK_EVERY = 60  # сек: как часто сторож простоя проверяет тишину
PROGRESS_EVERY = 4  # сек: не чаще обновлять «Думаю…»
MEDIA_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".html", ".htm")
_MAIN_LOOP = None  # event loop бота: из потока агента зовём его через run_coroutine_threadsafe


def try_lock():
    """Пытается занять порт-замок. None -> TG-бот уже запущен другим процессом."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        return s
    except OSError:
        try:
            s.close()
        except Exception:
            pass
        return None


def _run_async(coro, timeout=60):
    """Выполнить корутину в event loop бота из другого потока (агент/сторож/крон).
    aiohttp-сессия бота привязана к своему loop — из чужого loop её трогать нельзя."""
    if _MAIN_LOOP is None:
        return None
    fut = asyncio.run_coroutine_threadsafe(coro, _MAIN_LOOP)
    return fut.result(timeout)


def _models_in_use():
    """True — модели кем-то заняты (веб-интерфейс выполняет задачу или слот llama-server
    обрабатывает запрос). Сторож простоя TG в этом случае модели не трогает: молчание в
    Telegram не значит, что пользователь не работает в вебе."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%s/api/state" % cfg("web_port", 8765), timeout=2) as r:
            if json.loads(r.read()).get("busy"):
                return True
    except Exception:
        pass
    for p in (cfg("brain_port"), cfg("fast_port")):
        if p and srv._alive(p):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%s/slots" % p, timeout=2) as r:
                    if any(s.get("is_processing") for s in json.loads(r.read())):
                        return True
            except Exception:
                pass
    return False


def start_idle_watchdog(bot, owner):
    """Сторож простоя: раз в минуту проверяет — если задач нет, модели живы,
    а тишина дольше idle_kill_minutes (по умолчанию 90), убивает llama-server'ы,
    чтобы ПК не грелся впустую. Сам бот остаётся слушать Telegram почти даром;
    при следующей задаче модели поднимутся автоматически."""
    def loop():
        while True:
            time.sleep(CHECK_EVERY)
            try:
                if busy:
                    continue
                idle_min = cfg("idle_kill_minutes", 90)
                if time.time() - srv.last_use < idle_min * 60:
                    continue
                ports = [cfg(p) for p in ("brain_port", "fast_port", "vlm_port") if cfg(p)]
                alive = [p for p in ports if srv._alive(p)]
                if not alive:
                    continue
                if _models_in_use():
                    srv.touch()   # модели заняты другим интерфейсом — тишина в TG не считается простоем
                    continue
                srv.kill_all()
                srv.touch()   # чтобы не срабатывать и не слать уведомление каждую минуту
                print("Idle-watchdog: убиты модели на портах %s (простой > %d мин)" % (alive, idle_min))
                if owner:
                    try:
                        _run_async(_send_q(bot, owner,
                                           "💤 Простой больше %d мин — локальные модели усыплены, "
                                           "ПК отдыхает. Напишешь задачу — подниму их заново." % idle_min, None), 30)
                    except Exception as e:
                        print("watchdog notify err:", e)
            except Exception:
                traceback.print_exc()
    threading.Thread(target=loop, daemon=True, name="klod-idle-watchdog").start()


def get_agent(chat_id, ask_fn):
    if chat_id not in agents:
        agents[chat_id] = Agent(ask_fn)
    return agents[chat_id]


def make_ask(bot, chat_id):
    def ask(question, options):
        ev = threading.Event()
        pending[chat_id] = {"event": ev, "answer": None}
        kb = None
        if options:
            rows = [[InlineKeyboardButton(text="%d. %s" % (i, str(o)[:60]), callback_data="ans:%d" % i)]
                    for i, o in enumerate(options[:6], 1)]
            kb = InlineKeyboardMarkup(inline_keyboard=rows)
        try:
            _run_async(_send_q(bot, chat_id, "❓ " + question, kb), 30)
        except Exception as e:
            print("ask send err:", e)
        ev.wait(timeout=3600)
        ans = pending.get(chat_id, {}).get("answer")
        pending.pop(chat_id, None)
        return ans or "(нет ответа — действуй по своему разумению)"
    return ask


async def _send_q(bot, chat_id, text, kb):
    try:
        await bot.send_message(chat_id, text, reply_markup=kb)
    except Exception as e:
        print("send err:", e)


# ---------- форматирование и отправка ----------

def md_to_html(text):
    """Примитивный markdown -> HTML для Telegram (**жирный**, `код`, *курсив*, ### заголовки)."""
    t = html_mod.escape(text or "")
    t = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", t)
    t = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)
    return t


def _split_long(text, size=4000):
    """Режем по абзацам/строкам, чтобы не рвать посреди слова."""
    chunks, cur = [], ""
    for para in (text or "").split("\n"):
        piece = para + "\n"
        if len(cur) + len(piece) > size and cur:
            chunks.append(cur.rstrip("\n"))
            cur = ""
        while len(piece) > size:                     # очень длинная строка
            if cur:
                chunks.append(cur.rstrip("\n"))
                cur = ""
            chunks.append(piece[:size])
            piece = piece[size:]
        cur += piece
    if cur.strip():
        chunks.append(cur.rstrip("\n"))
    return chunks or ["(пусто)"]


async def send_long(bot, chat_id, text):
    """Отправить текст частями ≤4000 знаков: сначала с HTML-разметкой, при ошибке — как plain."""
    for ch in _split_long(text):
        h = md_to_html(ch)
        if h != html_mod.escape(ch):
            try:
                await bot.send_message(chat_id, h, parse_mode="HTML", disable_web_page_preview=True)
                continue
            except Exception:
                pass
        try:
            await bot.send_message(chat_id, ch, disable_web_page_preview=True)
        except Exception as e:
            print("send err:", e)


async def send_file(bot, chat_id, path):
    """Отправляет файл: картинка — фото, mp4/webm/gif — видео/анимация с предпросмотром, остальное — документ."""
    ext = os.path.splitext(path)[1].lower()
    try:
        size = os.path.getsize(path)
        if ext in (".png", ".jpg", ".jpeg", ".webp") and size < 10 * 2**20:
            await bot.send_photo(chat_id, FSInputFile(path))
        elif ext in (".mp4", ".webm") and size < 48 * 2**20:
            await bot.send_video(chat_id, FSInputFile(path), supports_streaming=True)
        elif ext == ".gif" and size < 48 * 2**20:
            await bot.send_animation(chat_id, FSInputFile(path))
        else:
            await bot.send_document(chat_id, FSInputFile(path))
        return True
    except Exception as e:
        print("file send err:", e)
        return False


async def extract_files(msg: Message):
    """Достаёт фото/документ из сообщения (скачивает), возвращает список путей."""
    dl = os.path.join(projects.data_dir(), "downloads")
    os.makedirs(dl, exist_ok=True)
    paths = []
    doc = msg.document
    photo = msg.photo[-1] if msg.photo else None
    src = doc or photo
    if src:
        name = getattr(doc, "file_name", None) or "photo_%d.jpg" % int(time.time())
        path = os.path.join(dl, "%d_%s" % (int(time.time()), os.path.basename(name)))
        try:
            await msg.bot.download(src, destination=path)      # корутина — обязательно await
            if os.path.isfile(path):
                paths.append(path)
        except Exception as e:
            print("download err:", e)
    return paths


def _media_tokens(text):
    out = []
    for tok in text.replace("\n", " ").split():
        tok = tok.strip(".,;()\"'`*")
        if os.path.isfile(tok) and tok.lower().endswith(MEDIA_EXT) and tok not in out:
            out.append(tok)
    return out


class Progress:
    """Обновляет сообщение «Думаю…» текущим шагом агента и собирает медиа из результатов инструментов."""
    def __init__(self, bot, chat_id, note):
        self.bot, self.chat_id, self.note = bot, chat_id, note
        self.last_text, self.last_edit, self.files = "", 0.0, []
        self.steps = 0
        self.t0 = time.time()
        self.step, self.max_step = 0, 0
        self.text = "Думаю…"

    def _el(self):
        return "%dс" % int(time.time() - self.t0)

    def status_text(self):
        """Чем занят агент прямо сейчас — для /status."""
        st = "шаг %d" % self.step if self.step else "шаг ?"
        if self.max_step:
            st += "/%d" % self.max_step
        s = "%s · %s · %s" % (st, self.text, self._el())
        if self.steps:
            s += "\nинструментов: %d" % self.steps
        return s

    def on_event(self, ev):
        t = ev.get("type")
        if t == "tool":
            self.steps += 1
            a = ev.get("args") or {}
            hint = (a.get("path") or a.get("command") or a.get("prompt") or a.get("motion_prompt")
                    or a.get("query") or a.get("url") or a.get("image_path") or a.get("task") or "")
            self.text = "%s %s" % (ev.get("name"), str(hint)[:40])
            self.set("🔧 [%d] %s %s · %s" % (self.steps, ev.get("name"), str(hint)[:60], self._el()))
        elif t == "step":
            self.step = int(ev.get("n") or 0)
            self.max_step = int(ev.get("max") or 0)
            self.text = "думаю…"
            self.set("🧠 шаг %d%s · думаю… · %s" % (
                self.step, "/%d" % self.max_step if self.max_step else "", self._el()))
        elif t == "status":
            self.text = str(ev.get("s", ""))[:60]
            self.set("⏳ " + str(ev.get("s", ""))[:120])
        elif t == "notify":
            self.set("📣 " + str(ev.get("text", ""))[:300])
        elif t == "tool_result" and ev.get("preview"):
            for fp in _media_tokens(ev["preview"]):
                if fp not in self.files:
                    self.files.append(fp)

    def set(self, text):
        if text == self.last_text:
            return
        self.last_text = text
        now = time.time()
        if now - self.last_edit < PROGRESS_EVERY:
            return                      # слишком часто; следующее событие обновит
        self.last_edit = now
        try:
            _run_async(self._edit(text), 15)
        except Exception:
            pass

    async def _edit(self, text):
        try:
            await self.note.edit_text(text[:4000])
        except Exception:
            pass


# ---------- основная обработка ----------

async def handle_user(msg: Message, text):
    chat_id = msg.chat.id
    bot = msg.bot
    if chat_id in busy:
        if chat_id in pending and text:      # свободный текст вместо кнопки
            pending[chat_id]["answer"] = text
            pending[chat_id]["event"].set()
            await msg.answer("✅ Принято.")
            return
        await msg.answer("⏳ Я ещё работаю над предыдущей задачей. Подожди; /stop — прервать, /status — что делает.")
        return
    files = await extract_files(msg)
    if files:
        text = (text or "") + "\n(пользователь прислал файл: " + "; ".join(files) + ")"
    if not text:
        await msg.answer("Напиши задачу текстом, или /new чтобы начать заново.")
        return
    busy.add(chat_id)
    note = await msg.answer("🧠 Думаю… (статус будет обновляться; долгие задачи — норма)")
    prog = Progress(bot, chat_id, note)
    progress[chat_id] = prog
    try:
        agent = get_agent(chat_id, make_ask(bot, chat_id))
        answer = await asyncio.to_thread(agent.run_stream, text, prog.on_event)
        try:
            await note.delete()
        except Exception:
            pass
        sent = set()
        for fp in prog.files + _media_tokens(answer):
            if fp in sent:
                continue
            sent.add(fp)
            if await send_file(bot, chat_id, fp):
                answer = answer.replace(fp, os.path.basename(fp))
        u = agent.last_usage
        if u:
            pct = min(100, round(u["prompt"] / u["n_ctx"] * 100)) if u.get("n_ctx") else 0
            answer += "\n\n– контекст: %d / %d tok (%d%%)" % (u.get("prompt", 0), u.get("n_ctx", 0), pct)
        await send_long(bot, chat_id, answer)
    except Exception as e:
        try:
            await note.delete()
        except Exception:
            pass
        await msg.answer("💥 Ошибка: %s" % e)
    finally:
        progress.pop(chat_id, None)
        busy.discard(chat_id)


def register_handlers(dp: Dispatcher, bot: Bot, state: dict):
    """state = {"owner": int} — владелец (изменяемое: фиксируется при первом сообщении)."""
    def is_owner(m: Message) -> bool:
        if not state.get("owner"):
            state["owner"] = m.from_user.id
            set_cfg("owner_id", state["owner"])          # пережить перезапуск
            print("Владелец бота зафиксирован:", state["owner"])
        if cfg("telegram_public", False):
            return True   # открытый режим: бот отвечает всем (например, в группе)
        return m.from_user.id == state["owner"]

    @dp.message(Command("start", "help"))
    async def start(m: Message):
        await m.answer(
            "Привет! Я Clone Code — твой локальный агент (тот же, что в веб-интерфейсе).\n"
            "Просто напиши задачу текстом или голосом; можно прислать фото/файл с подписью.\n\n"
            "Команды:\n"
            "/new — новый диалог\n/stop — прервать текущую задачу\n/status — что сейчас делает\n"
            "/compact — сжать контекст в сводку\n/sessions — список диалогов\n/resume <id> — продолжить диалог\n"
            "/projects, /project <имя> — проекты\n/cron — фоновые задачи по расписанию")

    @dp.message(Command("new"))
    async def newdlg(m: Message):
        if not is_owner(m):
            return
        if m.chat.id in busy:
            await m.answer("⏳ Сначала /stop — потом /new.")
            return
        agents.pop(m.chat.id, None)
        await m.answer("— новый диалог, память очищена —")

    @dp.message(Command("stop"))
    async def stop_cmd(m: Message):
        if not is_owner(m):
            return
        a = agents.get(m.chat.id)
        stopped = False
        if m.chat.id in busy and a is not None:
            a.stop()                     # флаг + обрыв соединения с моделью + стоп инструментов
            stopped = True
        if cron_mod.stop_current():
            stopped = True
        p = pending.get(m.chat.id)
        if p is not None:                # агент ждал ответа на вопрос — отпускаем его
            p["answer"] = "(остановлено пользователем)"
            try:
                p["event"].set()
            except Exception:
                pass
        if stopped:
            await m.answer("⏹ Останавливаю…")
        else:
            await m.answer("Сейчас ничего не выполняется.")

    @dp.message(Command("status"))
    async def status_cmd(m: Message):
        if not is_owner(m):
            return
        lines = ["⏳ работаю над задачей" if m.chat.id in busy else "● готов",
                 "проект: %s" % projects.active()]
        p = progress.get(m.chat.id)
        if p is not None:
            lines.append("чем занят: " + p.status_text().replace("\n", "; "))
        a = agents.get(m.chat.id)
        if a is not None:
            lines.append("диалог: %s" % (a.session_id or "(не сохранён)"))
            u = a.last_usage
            if u:
                lines.append("контекст: %d / %d tok" % (u.get("prompt", 0), u.get("n_ctx", 0)))
        await m.answer("\n".join(lines))

    @dp.message(Command("projects"))
    async def projects_cmd(m: Message):
        if not is_owner(m):
            return
        rows = ["- %s%s — код: %s" % (p["name"], " ← активный" if p["active"] else "", p["path"])
                for p in projects.list()]
        await m.answer("Проекты:\n" + "\n".join(rows) +
                       "\n\nПереключить: /project <имя>")

    @dp.message(Command("project"))
    async def project_switch(m: Message):
        if not is_owner(m):
            return
        if m.chat.id in busy:
            await m.answer("⏳ Сначала /stop.")
            return
        parts = (m.text or "").split()
        if len(parts) < 2:
            await m.answer("Использование: /project <имя>. Список: /projects")
            return
        switched, msg = projects.switch(parts[1])
        if switched:
            agents.pop(m.chat.id, None)   # контекст прежнего проекта больше не нужен
            await m.answer("✅ " + msg + "\n(диалог сброшен)")
        else:
            await m.answer("⚠️ " + msg)

    @dp.message(Command("cron"))
    async def cron_cmd(m: Message):
        if not is_owner(m):
            return
        await m.answer("⏰ " + cron_mod.fmt_jobs())

    @dp.message(Command("compact"))
    async def compact_cmd(m: Message):
        if not is_owner(m):
            return
        a = agents.get(m.chat.id)
        if a is None:
            await m.answer("Активного диалога нет.")
            return
        if m.chat.id in busy:
            await m.answer("⏳ Сначала /stop.")
            return
        note = await m.answer("🧠 Сжимаю контекст в сводку…")
        try:
            msg = await asyncio.to_thread(a.compact)
            await note.delete()
            await m.answer("✅ " + msg)
        except Exception as e:
            await note.delete()
            await m.answer("💥 Ошибка сжатия: %s" % e)

    @dp.message(Command("sessions"))
    async def sessions_cmd(m: Message):
        if not is_owner(m):
            return
        rows = hist.lst(limit=15)
        if not rows:
            await m.answer("Сохранённых диалогов нет.")
            return
        await m.answer("Диалоги (свежие сверху):\n" + "\n".join(
            "%s%s — %s" % ("📌 " if r["pinned"] else "", r["id"], r["title"][:60]) for r in rows)
            + "\n\nПродолжить: /resume <id>")

    @dp.message(Command("resume"))
    async def resume_cmd(m: Message):
        if not is_owner(m):
            return
        if m.chat.id in busy:
            await m.answer("⏳ Сначала /stop.")
            return
        parts = (m.text or "").split()
        if len(parts) < 2:
            await m.answer("Использование: /resume <id> — список: /sessions")
            return
        msgs = hist.load(parts[1])
        if msgs is None:
            await m.answer("Нет такого диалога.")
            return
        a = get_agent(m.chat.id, make_ask(bot, m.chat.id))
        a.resume(msgs)
        a.session_id = parts[1]
        await m.answer("✅ Диалог %s загружен (%d сообщений). Продолжай." % (parts[1], len(msgs)))

    @dp.callback_query(F.data.startswith("ans:"))
    async def on_btn(c: CallbackQuery):
        chat_id = c.message.chat.id
        if chat_id in pending:
            idx = int(c.data.split(":")[1]) - 1
            kb = c.message.reply_markup
            if kb and kb.inline_keyboard:
                rows = kb.inline_keyboard
                if idx < len(rows) and rows[idx]:
                    pending[chat_id]["answer"] = rows[idx][0].text.split(". ", 1)[-1]
            pending[chat_id]["event"].set()
        await c.answer()

    @dp.message(F.text)
    async def on_text(m: Message):
        if not is_owner(m):
            await m.answer("⛔ Бот приватный.")
            return
        if m.text.startswith("/"):
            await m.answer("Не знаю такую команду. /help")
            return
        await handle_user(m, m.text)

    @dp.message(F.photo | F.document)
    async def on_file(m: Message):
        if not is_owner(m):
            return
        await handle_user(m, m.caption or "")

    @dp.message(F.voice | F.audio)
    async def on_voice(m: Message):
        # голосовое = задача голосом: распознаём (whisper ru) и гоним в агента
        if not is_owner(m):
            return
        chat_id = m.chat.id
        if chat_id in busy:
            await m.answer("⏳ Я ещё работаю над предыдущей задачей. Подожди; /stop — прервать.")
            return
        note = await m.answer("🎤 Распознаю голос…")
        try:
            dl = os.path.join(projects.data_dir(), "downloads")
            os.makedirs(dl, exist_ok=True)
            ogg = os.path.join(dl, "voice_%d.ogg" % int(time.time()))
            await m.bot.download(m.voice or m.audio, destination=ogg)
            from . import stt
            text = await asyncio.to_thread(stt.transcribe_voice, ogg)
            try:
                os.remove(ogg)
            except OSError:
                pass
        except Exception as e:
            await note.delete()
            await m.answer("💥 Не удалось распознать голос: %s" % e)
            return
        await note.delete()
        if not text:
            await m.answer("Речь не распознана — попробуй ещё раз или напиши текстом.")
            return
        await m.answer("🎤 " + text)
        await handle_user(m, text)


def cron_notify(bot, state, ev):
    # уведомление владельца о выполнении фоновой задачи (из потока крона -> в loop бота)
    owner = state.get("owner")
    if owner:
        try:
            _run_async(_send_q(bot, owner,
                               "⏰ cron «%s» выполнена\n%s" % (ev["name"], ev["text"] or ev["result_file"]), None), 30)
        except Exception as e:
            print("cron notify err:", e)


def _make_bot(token):
    proxy = (cfg("telegram_proxy") or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
             or os.environ.get("ALL_PROXY") or os.environ.get("all_proxy"))
    if proxy:
        try:
            from aiogram.client.session.aiohttp import AiohttpSession
            b = Bot(token, session=AiohttpSession(proxy=proxy))
            print("Telegram через прокси:", proxy)
            return b
        except Exception as e:
            print("Прокси не поднялся (%s), подключаюсь напрямую" % e)
    return Bot(token)


async def main():
    global _MAIN_LOOP
    # pythonw не даёт stdout/stderr (None) — уводим print'ы в лог, иначе
    # в автозапуске краши диагностировать нечем
    if sys.stdout is None or sys.stderr is None:
        logf = open(os.path.join(cfg("workdir"), "tg_bot.log"), "a", buffering=1,
                    encoding="utf-8", errors="replace")
        if sys.stdout is None:
            sys.stdout = logf
        if sys.stderr is None:
            sys.stderr = logf
        import faulthandler
        faulthandler.enable(logf)   # C-краши под pythonw тоже попадут в лог
    # метка времени в логе: без неё по tg_bot.log не восстановить, КОГДА бот падал/поднимался
    print("=== [%s] запуск TG-бота (pid %d) ===" % (time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid()))
    from . import feedback
    feedback.install_exception_hooks()
    feedback.start_retry_worker()
    token = cfg("telegram_token")
    if not token:
        print("Нет telegram_token в config.json! Создай бота у @BotFather и вставь токен.")
        return
    lock = try_lock()
    if lock is None:
        print("Clone Code TG-бот уже запущен — этот инстанс закрывается.")
        return
    srv.OWNS_MODELS = True   # только ЗАМЫШЛЕННЫЙ инстанс — владелец моделей; дубликат при выходе ничего не убивает
    os.makedirs(cfg("workdir"), exist_ok=True)
    _MAIN_LOOP = asyncio.get_running_loop()
    bot = _make_bot(token)
    dp = Dispatcher()
    state = {"owner": cfg("owner_id") or 0}
    projects.ensure_dirs()
    cron_mod.start_scheduler(notify_fn=lambda ev: cron_notify(bot, state, ev))
    start_idle_watchdog(bot, state["owner"])
    register_handlers(dp, bot, state)
    # Сеть при старте может быть ещё не готова: автозапуск при логоне раньше VPN/роутера,
    # провайдер блокирует Telegram без туннеля. Раньше одно исключение get_me() убивало бота
    # НАВСЕГДА (в логе — 13 крашей подряд «Cannot connect to host api.telegram.org»). Теперь ждём.
    me, attempt = None, 0
    while me is None:
        try:
            me = await bot.get_me()
        except Exception as e:      # TelegramNetworkError / ClientConnectorError / TimeoutError
            attempt += 1
            delay = min(5 * attempt, 60)
            print("[%s] Telegram недоступен при старте (попытка %d): %s: %s — повтор через %d с" % (
                time.strftime("%H:%M:%S"), attempt, type(e).__name__, str(e)[:160], delay))
            await asyncio.sleep(delay)
    print("[%s] Clone Code Telegram-бот запущен: @%s (id %s). Ctrl+C — стоп." % (
        time.strftime("%Y-%m-%d %H:%M:%S"), me.username, me.id))
    # сам polling aiogram переживает обрывы сети (ретраи с backoff); внешний цикл — на случай,
    # если start_polling всё же выкинет сетевое исключение наружу
    from aiogram import exceptions as tg_exc
    try:
        while True:
            try:
                await dp.start_polling(bot)
                break
            except (tg_exc.TelegramNetworkError, asyncio.TimeoutError, OSError) as e:
                print("[%s] polling упал по сети (%s: %s) — рестарт polling через 5 с" % (
                    time.strftime("%H:%M:%S"), type(e).__name__, str(e)[:160]))
                await asyncio.sleep(5)
    finally:
        await bot.session.close()
