# -*- coding: utf-8 -*-
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from klod import config, feedback


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="klod_feedback_")
        flag = mock.patch("klod.report_channel.enabled", return_value=False)
        flag.start()
        self.addCleanup(flag.stop)
        self.old_cfg = config.CFG.copy()
        config.CFG.update({
            "workdir": self.tmp.name, "feedback_dir": os.path.join(self.tmp.name, "feedback"),
            "telegram_token": "",
            "feedback_token": "",
            "owner_id": 0,
            "feedback_chat_id": 0,
            "telegram_proxy": "",
        })

    def tearDown(self):
        config.CFG.clear()
        config.CFG.update(self.old_cfg)
        self.tmp.cleanup()

    def reports(self):
        root = feedback.report_dir()
        reports = []
        for name in os.listdir(root):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(root, name), encoding="utf-8") as file:
                reports.append(json.load(file))
        return reports

    def test_idea_is_saved_locally_without_network(self):
        with mock.patch.object(feedback, "_send_telegram") as send:
            result = feedback.submit("idea", "  Нужна тёмная тема  ",
                                     context={"mode": "studio", "private": {"not": "flat"}})
        self.assertTrue(result["ok"])
        self.assertEqual(result["delivery"], "local")
        send.assert_not_called()
        report = self.reports()[0]
        self.assertEqual(report["text"], "Нужна тёмная тема")
        self.assertEqual(report["kind"], "idea")
        self.assertFalse(report["automatic"])
        self.assertEqual(report["context"], {"mode": "studio"})
        self.assertEqual(report["delivery"]["status"], "local")

    def test_validation_and_size_limits(self):
        with self.assertRaises(ValueError):
            feedback.submit("unknown", "text")
        with self.assertRaises(ValueError):
            feedback.submit("idea", "   ")
        result = feedback.submit("idea", "я" * 9000)
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.reports()[0]["text"]), feedback.MAX_TEXT)

    def test_successful_telegram_delivery(self):
        config.CFG.update({"feedback_token": "test-token", "feedback_chat_id": 123})
        with mock.patch.object(feedback, "_send_telegram") as send:
            result = feedback.submit("like", "Удобный редактор")
        self.assertEqual(result["delivery"], "sent")
        send.assert_called_once()
        self.assertEqual(self.reports()[0]["delivery"]["status"], "sent")
        self.assertEqual(feedback.status()["pending"], 0)

    def test_failed_delivery_is_retried(self):
        config.CFG.update({"feedback_token": "test-token", "feedback_chat_id": 123})
        with mock.patch.object(feedback, "_send_telegram", side_effect=OSError("нет сети")):
            result = feedback.submit("missing", "Нужен экспорт")
        self.assertEqual(result["delivery"], "pending")
        self.assertEqual(feedback.status()["pending"], 1)
        with mock.patch.object(feedback, "_send_telegram") as send:
            feedback.retry_pending()
        send.assert_called_once()
        self.assertEqual(self.reports()[0]["delivery"]["status"], "sent")
        self.assertEqual(feedback.status()["pending"], 0)

    def test_retry_does_not_block_a_new_message(self):
        config.CFG.update({"feedback_token": "test-token", "feedback_chat_id": 123})
        with mock.patch.object(feedback, "_send_telegram", side_effect=OSError("нет сети")):
            feedback.submit("idea", "Старая идея")
        entered = threading.Event()
        release = threading.Event()

        def slow_retry(report):
            if report["text"] == "Старая идея":
                entered.set()
                release.wait(2)

        with mock.patch.object(feedback, "_send_telegram", side_effect=slow_retry):
            thread = threading.Thread(target=feedback.retry_pending)
            thread.start()
            self.assertTrue(entered.wait(1))
            result = feedback.submit("idea", "Новая идея")
            self.assertEqual(result["delivery"], "sent")
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_error_report_hides_tokens_and_private_paths(self):
        config.CFG.update({"feedback_token": "secret-token", "feedback_chat_id": 123})
        private_file = os.path.join(self.tmp.name, "личное.jpg")
        try:
            raise RuntimeError("secret-token не открыл " + private_file)
        except RuntimeError as exc:
            with mock.patch.object(feedback, "_send_telegram"):
                result = feedback.capture_exception("test", exc, {"path": private_file})
        self.assertIsNone(result)
        report = self.reports()[0]
        raw = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("secret-token", raw)
        self.assertNotIn(private_file, raw)
        self.assertTrue(report["automatic"])
        self.assertEqual(report["context"]["source"], "test")
        self.assertIn("RuntimeError", report["stack"])

    def test_telegram_message_is_split_and_has_metadata(self):
        report = {
            "id": "test_1", "kind": "error", "automatic": True,
            "app_version": "4.3.0", "created_at": "2026-12-13T00:00:00+00:00",
            "text": "Ошибка", "context": {"mode": "studio"}, "stack": "x" * 9000,
        }
        chunks = feedback._message(report)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk) <= 3900 for chunk in chunks))
        self.assertIn("ID: test_1", chunks[0])
        self.assertIn("Версия: 4.3.0", chunks[0])


if __name__ == "__main__":
    unittest.main()
