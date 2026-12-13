# -*- coding: utf-8 -*-
import os
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from klod import webui


class FakeWindow:
    def __init__(self, loaded=False, closed=False):
        self.events = types.SimpleNamespace(loaded=threading.Event(), closed=threading.Event())
        if loaded:
            self.events.loaded.set()
        if closed:
            self.events.closed.set()
        self.destroyed = False

    def destroy(self):
        self.destroyed = True
        self.events.closed.set()


class NativeWindowTests(unittest.TestCase):
    def fake_webview(self, window):
        starts = []

        def start(func, **kwargs):
            starts.append(kwargs)
            func()
            if not window.events.loaded.is_set() and not window.events.closed.is_set():
                self.assertTrue(window.events.closed.wait(2), "страж не закрыл зависшее окно")

        fake = types.SimpleNamespace(create_window=lambda *a, **k: window, start=start)
        fake.starts = starts
        return fake

    def native_patches(self, window):
        fake = self.fake_webview(window)
        return mock.patch.dict("sys.modules", {"webview": fake}), \
            mock.patch.object(webui, "_apply_window_icon"), \
            mock.patch.object(webui, "_webview_storage_path", return_value="storage"), \
            mock.patch("klod.feedback.capture_exception"), fake

    def test_stalled_webview_closes_window_for_native_retry(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), webui.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:%d" % server.server_port
        with urllib.request.urlopen(url, timeout=3) as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"<title>Clone Code</title>", response.read())

        window = FakeWindow()
        modules, icon, storage, report, fake = self.native_patches(window)
        with modules, icon, storage, report as capture:
            native = webui._run_native_window(url, "icon.ico", load_timeout=.05)

        self.assertFalse(native)
        self.assertTrue(window.destroyed)
        capture.assert_called_once()
        self.assertEqual(capture.call_args.args[0], "window:webview-load")
        self.assertFalse(capture.call_args.args[2]["software_rendering"])
        self.assertEqual(fake.starts[0]["gui"], "edgechromium")
        self.assertFalse(fake.starts[0]["private_mode"])
        self.assertEqual(fake.starts[0]["storage_path"], "storage")
        self.assertEqual(fake.starts[0]["icon"], "icon.ico")

    def test_loaded_webview_stays_native(self):
        window = FakeWindow(loaded=True)
        modules, icon, storage, report, fake = self.native_patches(window)
        with modules, icon, storage, report as capture:
            native = webui._run_native_window("http://127.0.0.1:8765", "icon.ico", load_timeout=.05)
            window.events.loaded.wait(.1)

        self.assertTrue(native)
        self.assertFalse(window.destroyed)
        capture.assert_not_called()

    def test_closing_before_timeout_is_not_a_failure(self):
        window = FakeWindow(closed=True)
        modules, icon, storage, report, fake = self.native_patches(window)
        with modules, icon, storage, report as capture:
            native = webui._run_native_window("http://127.0.0.1:8765", "icon.ico", load_timeout=.03)
            time.sleep(.08)

        self.assertTrue(native)
        self.assertFalse(window.destroyed)
        capture.assert_not_called()

    def test_second_attempt_uses_software_rendering(self):
        with mock.patch("subprocess.Popen") as run, \
             mock.patch.object(webui, "_show_native_window_error") as error:
            run.return_value.wait.side_effect = [2, 0]
            self.assertTrue(webui._open_native_window("url", "icon", .1))

        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0][-1], "0")
        self.assertEqual(run.call_args_list[1].args[0][-1], "1")
        self.assertEqual(run.call_args_list[0].args[0][2:5], ["app-window", "url", "icon"])
        self.assertEqual(run.call_args_list[1].args[0][3], "url?native-retry=1")
        error.assert_not_called()

    def test_two_failures_show_native_error(self):
        with mock.patch("subprocess.Popen") as run, \
             mock.patch.object(webui, "_show_native_window_error") as error:
            run.return_value.wait.side_effect = [2, 2]
            self.assertFalse(webui._open_native_window("url", "icon", .1))
        error.assert_called_once()

    def test_start_exception_is_reported_and_retried(self):
        process = mock.Mock()
        process.wait.return_value = 0
        with mock.patch("subprocess.Popen", side_effect=[OSError("bad"), process]) as run, \
             mock.patch.object(webui, "_show_native_window_error") as error, \
             mock.patch("klod.feedback.capture_exception") as report:
            self.assertTrue(webui._open_native_window("url", "icon", .1))

        self.assertEqual(run.call_count, 2)
        report.assert_called_once()
        self.assertEqual(report.call_args.args[0], "window:webview-start")
        self.assertFalse(report.call_args.args[2]["software_rendering"])
        error.assert_not_called()

    def test_child_returns_distinct_exit_codes(self):
        with mock.patch.object(webui, "_run_native_window", return_value=True):
            self.assertEqual(webui._native_window_child("url", "icon", .1, False), 0)
        with mock.patch.object(webui, "_run_native_window", return_value=False):
            self.assertEqual(webui._native_window_child("url", "icon", .1, False), 2)

    def test_native_process_is_closed_for_update(self):
        process = mock.Mock()
        process.poll.return_value = None
        with mock.patch.object(webui, "_native_process", process):
            webui._close_native_window()
        process.terminate.assert_called_once()

    def test_updater_closes_native_process_and_server(self):
        from klod import updater
        with mock.patch.object(updater.time, "sleep"), \
             mock.patch.object(webui, "_close_native_window") as close, \
             mock.patch.object(updater.os, "_exit") as exit_process:
            updater._close_app()
        close.assert_called_once()
        exit_process.assert_called_once_with(0)

    def test_software_arguments_preserve_existing_flags(self):
        env = {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--custom-flag"}
        with mock.patch.dict(os.environ, env):
            webui._configure_webview(True)
            args = os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"].split()
        self.assertEqual(args, ["--custom-flag", "--use-fake-ui-for-media-stream",
                                "--disable-gpu", "--disable-gpu-compositing"])
        with mock.patch.dict(os.environ, {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": " ".join(args)}):
            webui._configure_webview(True)
            self.assertEqual(os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"].split(), args)

    def test_storage_is_persistent_per_user(self):
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.dict(os.environ, {"LOCALAPPDATA": root}):
            first = webui._webview_storage_path()
            second = webui._webview_storage_path()
            self.assertEqual(first, second)
            self.assertTrue(os.path.isdir(first))
            self.assertEqual(os.path.dirname(first), os.path.join(root, "CloneCode"))
            self.assertNotEqual(first, webui._webview_storage_path(True))


if __name__ == "__main__":
    unittest.main()
