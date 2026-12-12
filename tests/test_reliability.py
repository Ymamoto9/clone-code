"""Регрессии хранения данных и управления агентом, без запуска моделей."""
import io
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from klod import agent, config, history, projects, tools, webui


class Reliability(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.root / "config.json"
        cfg = {"workdir": str(self.root), "projects": {"main": {"path": str(self.root)}},
               "active_project": "main", "compact_max_chars": 120}
        self.file.write_text(json.dumps(cfg), encoding="utf-8")
        self.enterContext(patch.multiple(config, ROOT=str(self.root), CFG=cfg))
        self.enterContext(patch.object(projects, "_RELOAD_NEEDED", False))
        self.enterContext(patch.object(agent.srv, "start_brain"))
        self.enterContext(patch.object(agent.srv, "_alive", return_value=True))
        self.enterContext(patch.object(agent.srv, "touch"))
        self.msgs = [{"role": "user", "content": "Цель"},
                     {"role": "assistant", "content": "x" * 500},
                     {"role": "user", "content": "Последнее уточнение"}]

    def test_project_files_survive(self):
        projects.create("demo")
        projects.switch("demo")
        Path(projects.project_path(), "main.py").write_text("ok")
        self.assertEqual(projects.rename("demo", "next")[0], "next")
        self.assertEqual(projects.active(), "next")
        code = Path(projects.project_path(), "main.py")
        self.assertEqual(code, self.root / "projects/next/code/main.py")
        projects.switch("main")
        projects.delete("next")
        self.assertNotIn("next", config.cfg("projects"))
        self.assertEqual(code.read_text(), "ok")
        self.assertIsNone(projects.create("next")[0])

    def test_external_code_and_rollback(self):
        external = self.root / "work"
        projects.create("one", str(external))
        projects.switch("one")
        with patch.object(config.os, "replace", side_effect=PermissionError):
            self.assertIsNone(projects.rename("one", "two")[0])
        self.assertTrue(Path(projects.data_dir("one"), "KLOD.md").exists())
        self.assertEqual(projects.active(), "one")
        self.assertEqual(projects.rename("one", "two")[0], "two")
        self.assertEqual(projects.project_path(), str(external))

    def test_fresh_disk_config(self):
        self.file.write_text('{"other": 7, "ffmpeg": "bin/ffmpeg"}')
        config.set_cfg("autonomy", "never")
        self.assertEqual(json.loads(self.file.read_text()),
                         {"other": 7, "ffmpeg": "bin/ffmpeg", "autonomy": "never"})
        with self.assertRaises(TypeError):
            config.set_cfg("other", object())
        self.assertEqual(json.loads(self.file.read_text())["other"], 7)
        self.assertNotIn("other", config.CFG)
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_sessions(self):
        old = history.save(self.msgs, "20261126_104322")
        with patch.object(history.time, "strftime", return_value="20261126_104322_"):
            a, b = history.save(self.msgs), history.save(self.msgs)
        self.assertNotEqual(a, b)
        self.assertEqual(len(history.lst()), 3)
        history.rename(old, "Свой заголовок")
        history.set_flag(old, "pinned", True)
        history.save(self.msgs, old)
        self.assertEqual(history.lst()[0]["title"], "Свой заголовок")
        with patch.object(config.os, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                history.save(self.msgs[:1], old)
        self.assertEqual(history.load(old), self.msgs)
        self.assertTrue(history.move(a, "other")[0])
        self.assertEqual(history.lst(project="other")[0]["id"], a)
        for sid in ("", "wrong", None, 123):
            self.assertIsNone(history.load(sid))
            self.assertFalse(history.delete(sid)[0])
            self.assertFalse(history.move(sid, "other")[0])

    def test_plan_isolation_and_reset(self):
        first, second = agent.Agent(None), agent.Agent(None)
        tools.execute("todo", {"todos": [{"task": "A"}]}, None, plan=first.todos)
        first._task_goal = "Первая задача"
        first._write_task_state()
        second._task_goal = "Вторая задача"
        second._write_task_state()
        self.assertFalse(second.todos)
        self.assertIn("Первая задача", first._task_state)
        self.assertNotIn("Вторая задача", first._task_state)
        (self.root / "memory.md").write_text("новая память", encoding="utf-8")
        first.resume(self.msgs)
        self.assertIn("новая память", first.system)
        self.assertFalse(first.todos)
        self.assertFalse(first._task_state)

    def test_switch_during_task_saves_original_session(self):
        projects.create("next")
        a = agent.Agent(None, model="brain")
        a.autonomy = "never"
        switch = {"role": "assistant", "tool_calls": [
            {"id": "p1", "type": "function", "function": {"name": "projects",
             "arguments": json.dumps({"action": "switch", "name": "next"})}}]}
        with patch.object(a, "_load_model"), patch.object(agent.srv, "touch"), \
                patch.object(a, "_stream", side_effect=[switch, {"role": "assistant", "content": "OK"}]):
            self.assertEqual(a.run_stream("Смени проект", lambda event: None), "OK")
        self.assertEqual(a.project, "next")
        self.assertIsNone(a.session_id)
        self.assertEqual(history.lst(), [])
        self.assertEqual(history.lst(project="main")[0]["title"], "Смени проект")
        self.assertEqual(len(a.messages), 1)

    def test_compact(self):
        a = agent.Agent(None)
        a.resume(self.msgs)
        original = a.messages.copy()
        for summary in (None, " ", "Сводка"):
            data = {"choices": [{"message": {"content": summary}}]}
            response = io.BytesIO(json.dumps(data).encode())
            with patch.object(a, "_open", return_value=(Mock(), response)) as request:
                if not str(summary or "").strip():
                    with self.assertRaises(ValueError):
                        a.compact()
                    self.assertEqual(a.messages, original)
                    self.assertFalse(history.lst())
                else:
                    a.compact()
                    self.assertIn("Сводка", a.messages[1]["content"])
                prompt = request.call_args.args[2]["messages"][1]["content"]
                self.assertIn("Цель", prompt)
                self.assertIn("Последнее уточнение", prompt)

    def test_timed_review_and_deferred_questions(self):
        a = agent.Agent(Mock(), model="brain")
        a.autonomy = "always_ask"
        events = []
        calls = [{"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
                 for name, args in [("ask_user", {"question": "Какой цвет?"}),
                                    ("write_file", {"path": "example", "content": "text"})]]
        replies = [{"role": "assistant", "tool_calls": calls},
                   {"role": "assistant", "content": "Черновик"},
                   {"role": "assistant", "content": "Проверено"}]
        with patch.object(a, "_stream", side_effect=replies) as stream:
            final = a.run_timed("Сделай", events.append, 480)
        self.assertIn("Проверено", final)
        self.assertIn("Какой цвет?", final)
        self.assertIn("Нужно разрешение", final)
        self.assertEqual(stream.call_count, 3)
        self.assertEqual(events[0]["type"], "deadline")
        self.assertEqual(events[-1]["outcome"], "incomplete")
        self.assertEqual(history.load(a.session_id)[-1]["content"], final)
        a.ask_fn.assert_not_called()
        self.assertEqual(a.autonomy, "always_ask")
        self.assertFalse(a._timed)

    def test_timeout_and_next_task(self):
        a = agent.Agent(None, model="brain")
        events = []
        real_timer = threading.Timer

        def wait_for_stop(*args, **kwargs):
            a.todos = [{"task": "Проверить сборку", "status": "pending"}]
            for _ in range(100):
                if a._stop_requested():
                    raise agent.StopRun()
                threading.Event().wait(.01)
            self.fail("Таймер не остановил задачу")

        with patch.object(threading, "Timer", side_effect=lambda delay, cb: real_timer(.1, cb)), \
                patch.object(a, "_stream", side_effect=wait_for_stop):
            final = a.run_timed("Задача", events.append, 1)
        self.assertIn("Проверить сборку", final)
        self.assertEqual(events[-1]["outcome"], "timeout")
        self.assertFalse(a._stop_requested())
        a.reset()
        with patch.object(a, "_stream", return_value={"role": "assistant", "content": "OK"}):
            self.assertEqual(a.run_stream("Новая", events.append), "OK")
        self.assertEqual(events[-1]["outcome"], "complete")

    def test_unfinished_plan_is_not_success(self):
        a = agent.Agent(None, model="brain")
        a.todos = [{"task": "Файл", "status": "pending"}]
        events = []
        with patch.object(a, "_stream", return_value={"role": "assistant", "content": "Готово"}):
            final = a.run_stream("Создай файл", events.append)
        self.assertIn("0 из 1", final)
        self.assertEqual(events[-1]["outcome"], "incomplete")

    def test_http_busy(self):
        fake = Mock()
        fake.drain_queue.side_effect = list
        state = dict(webui._state, agent=fake, busy=False)
        self.enterContext(patch.object(webui, "_state", state))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), webui.Handler))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)

        def post(path, body):
            conn = HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request("POST", path, body)
                resp = conn.getresponse()
                resp.read()
                return resp.status
            finally:
                conn.close()

        for body in ("{", "[]", "{}", '{"text":42}', '{"text":" "}'):
            self.assertEqual(post("/api/send", body), 400)
            self.assertFalse(state["busy"])
        state["busy"] = True
        self.assertEqual(post("/api/new", ""), 409)
        self.assertEqual(post("/api/resume", '{"id":"20261126_104322"}'), 409)
        self.assertEqual(post("/api/project/switch", '{"name":"main"}'), 409)
        fake.reset.assert_not_called()
        state["busy"] = False
        self.assertEqual(post("/api/send", '{"text":"ok"}'), 200)
        fake.run_stream.assert_called_once()
        for value in (True, -1, "60", 1441):
            self.assertEqual(post("/api/send", json.dumps({"text": "test", "minutes": value})), 400)
        self.assertEqual(post("/api/send", '{"text":"night","minutes":480}'), 200)
        fake.run_timed.assert_called_once()
        self.assertEqual(fake.run_timed.call_args.args[2], 480)
        self.assertFalse(state["busy"])
        self.assertEqual(post("/api/new", ""), 200)
        fake.reset.assert_called_once()
