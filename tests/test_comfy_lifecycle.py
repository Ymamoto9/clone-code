# -*- coding: utf-8 -*-
"""Управление процессом ComfyUI без запуска реального сервера."""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from klod import gen, server, tools  # noqa: E402


class ComfyLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="klod_comfy_test_")
        self.old_proc = tools._comfy_proc
        tools._comfy_proc = None
        self.exe = os.path.join(self.tmp.name, "python.exe")
        with open(self.exe, "wb"):
            pass
        self.values = {
            "comfy_python": self.exe,
            "comfy_dir": self.tmp.name,
            "workdir": self.tmp.name,
            "comfy_start_timeout": 1,
        }

    def tearDown(self):
        tools._comfy_proc = self.old_proc
        self.tmp.cleanup()

    def cfg_patch(self):
        return mock.patch.object(tools, "cfg", side_effect=lambda key, default=None: self.values.get(key, default))

    @unittest.skipUnless(os.name == "nt", "обнаружение процесса через Win32_Process")
    def test_comfy_pids_receives_path_and_parses_output(self):
        with mock.patch.object(tools.subprocess, "run", return_value=mock.Mock(stdout=b"4512\r\n")) as run:
            self.assertEqual(tools._comfy_pids(self.exe), [4512])
        self.assertEqual(run.call_args.kwargs["env"]["KLOD_COMFY_EXE"], os.path.normpath(self.exe))
        self.assertNotIn(self.exe, run.call_args.args[0])

    def test_restart_kills_comfy_without_listening_port(self):
        with mock.patch.object(server, "_pids_on_port", return_value=[]), \
                mock.patch.object(server, "_kill_tree") as kill, \
                mock.patch.object(tools, "_comfy_pids", side_effect=[[4520], []]), \
                mock.patch.object(gen, "start_comfy", return_value={"starting": True}):
            result = gen.restart_comfy()
        kill.assert_called_once_with(4520)
        self.assertEqual(result, {"starting": True})
        self.assertFalse(gen.STARTING)

    def test_ensure_reuses_comfy_started_by_another_process(self):
        with self.cfg_patch(), \
                mock.patch.object(tools, "_comfy_stat", side_effect=[False, False, False, True]), \
                mock.patch.object(tools, "_comfy_pids", return_value=[4520]) as pids, \
                mock.patch.object(tools.subprocess, "Popen") as popen, \
                mock.patch.object(tools.time, "sleep", return_value=None):
            self.assertTrue(tools._ensure_comfy())
        pids.assert_called_once_with(self.exe)
        popen.assert_not_called()
        self.assertIsNone(tools._comfy_proc)

    def test_ensure_starts_comfy_when_no_process_exists(self):
        proc = mock.Mock()
        proc.poll.return_value = None
        with self.cfg_patch(), \
                mock.patch.object(tools, "_comfy_stat", side_effect=[False, False, False, True]), \
                mock.patch.object(tools, "_comfy_pids", return_value=[]), \
                mock.patch.object(tools.subprocess, "Popen", return_value=proc) as popen, \
                mock.patch.object(tools.time, "sleep", return_value=None):
            self.assertTrue(tools._ensure_comfy(timeout_s=1))
        popen.assert_called_once()
        self.assertIs(tools._comfy_proc, proc)
        self.assertEqual(popen.call_args.kwargs["cwd"], self.tmp.name)


if __name__ == "__main__":
    unittest.main()
