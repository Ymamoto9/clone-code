import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from klod import config, feedback, server


class BrainStart(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.root / "brain_server.log"
        self.enterContext(patch.dict(config.CFG, workdir=str(self.root), brain_port=8901,
                                     llama_server="test.exe", brain_model="PRIVATE.gguf",
                                     ngl=999, n_ctx=32768, brain_cpu_moe=True))
        self.enterContext(patch.object(server, "_procs", {}))
        self.enterContext(patch.object(feedback, "_RECENT", {}))
        self.enabled = self.enterContext(patch.object(feedback.channel, "enabled", return_value=False))
        self.enterContext(patch.object(feedback.channel, "inbox_path", return_value=self.root))
        self.enterContext(patch.object(feedback.threading, "Thread"))
        self.alive = self.enterContext(patch.object(server, "_alive", return_value=False))
        self.spawn = self.enterContext(patch.object(server, "subprocess")).Popen

    def fail_with(self, data, code=1):
        def launch(args, stdout, stderr):
            stdout.write(data)
            return Mock(returncode=code, poll=Mock(return_value=code))
        self.spawn.side_effect = launch

    def test_retry_once(self):
        self.fail_with(b"cudaMalloc failed: out of memory")
        self.alive.side_effect = [False, False, True]
        self.assertTrue(server.start_brain())
        first, second = [call.args[0] for call in self.spawn.call_args_list]
        self.assertEqual(first[first.index("-ngl") + 1], "999")
        self.assertEqual(second[second.index("-ngl") + 1], "0")
        self.assertEqual(config.cfg("ngl"), 999)
        self.assertEqual(list(self.root.glob("*.json")), [])

    def test_second_failure_stops(self):
        self.fail_with(b"CUDA error: out of memory")
        with self.assertRaisesRegex(RuntimeError, "повтор на CPU"):
            server.start_brain()
        self.assertEqual(self.spawn.call_count, 2)

    def test_old_log_and_private_data_excluded(self):
        self.log.write_bytes(b"cudaMalloc failed: out of memory")
        self.enabled.return_value = True
        self.fail_with(b"failed to open GGUF C:/PRIVATE/key.txt SECRET")
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "GGUF") as caught:
                server.start_brain()
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.spawn.call_count, 2)
        report, = self.root.glob("*.json")
        raw = report.read_text(encoding="utf8")
        self.assertNotIn("PRIVATE", raw)
        self.assertNotIn("SECRET", raw)
        data = json.loads(raw)
        self.assertEqual(data["context"]["source"], "brain:model:00000001")
        self.assertTrue(data["automatic"])
        self.assertEqual(data["delivery"]["status"], "pending")

    def test_stop(self):
        self.fail_with(b"CUDA error: out of memory")
        self.enabled.return_value = True
        with self.assertRaises(TimeoutError):
            server.start_brain(abort_check=lambda: True)
        self.spawn.assert_called_once()
        self.assertEqual(list(self.root.glob("*.json")), [])

    def test_start_error(self):
        self.spawn.side_effect = FileNotFoundError(2, "PRIVATE")
        with self.assertRaisesRegex(RuntimeError, "llama.cpp") as caught:
            server.start_brain()
        self.assertNotIn("PRIVATE", str(caught.exception))

    def test_no_retry_for_cpu_or_system_memory(self):
        self.fail_with(b"std::bad_alloc")
        with self.assertRaisesRegex(RuntimeError, "ОЗУ"):
            server.start_brain()
        config.CFG["ngl"] = 0
        self.fail_with(b"CUDA error: out of memory")
        with self.assertRaisesRegex(RuntimeError, "видеопамяти"):
            server.start_brain()
        self.assertEqual(self.spawn.call_count, 2)

    def test_real_child_exit(self):
        # Реальный дочерний процесс и унаследованный дескриптор, без модели.
        with patch.object(server, "subprocess", subprocess), patch.dict(
                config.CFG, llama_server=sys.executable, brain_model="missing_PRIVATE_module"):
            with self.assertRaisesRegex(RuntimeError, "0x00000001"):
                server.start_brain(timeout=15)
        self.assertIn(b"missing_PRIVATE_module", self.log.read_bytes())

    def test_codes_and_markers(self):
        for code, text, expected in (
                (0xC0000135, "", "dll"), (0xC000001D, "", "cpu"), (0xC000012D, "", "ram"),
                (1, "failed to bind", "port"), (1, "unknown argument", "flags"),
                (1, "VK_ERROR_OUT_OF_DEVICE_MEMORY", "vram"), (1, "10048 tokens", "unknown")):
            with self.subTest(text=text, code=code):
                self.log.write_bytes(text.encode())
                self.assertEqual(server._brain_reason(self.log, 0, code), expected)
