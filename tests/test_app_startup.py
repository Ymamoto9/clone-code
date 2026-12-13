# -*- coding: utf-8 -*-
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
        def start(func):
            func()
            if not window.events.loaded.is_set() and not window.events.closed.is_set():
                self.assertTrue(window.events.closed.wait(2), "страж не закрыл зависшее окно")
        return types.SimpleNamespace(create_window=lambda *a, **k: window, start=start)

    def test_stalled_webview_opens_browser_and_serves_real_ui(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), webui.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:%d" % server.server_port
        window = FakeWindow()
        opened = []

        def open_browser(target):
            with urllib.request.urlopen(target, timeout=3) as response:
                opened.append((target, response.status, response.read()))
            return True

        with mock.patch.dict("sys.modules", {"webview": self.fake_webview(window)}), \
             mock.patch.object(webui, "_apply_window_icon"), \
             mock.patch("klod.feedback.capture_exception") as report, \
             mock.patch("klod.webui.webbrowser.open", side_effect=open_browser):
            native = webui._run_native_window(url, "icon.ico", load_timeout=.05)

        self.assertFalse(native)
        self.assertTrue(window.destroyed)
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0][0], url)
        self.assertEqual(opened[0][1], 200)
        self.assertIn(b"<title>Clone Code</title>", opened[0][2])
        report.assert_called_once()
        self.assertEqual(report.call_args.args[0], "window:webview-load")

    def test_loaded_webview_stays_native(self):
        window = FakeWindow(loaded=True)
        with mock.patch.dict("sys.modules", {"webview": self.fake_webview(window)}), \
             mock.patch.object(webui, "_apply_window_icon"), \
             mock.patch("klod.feedback.capture_exception") as report, \
             mock.patch("klod.webui.webbrowser.open") as open_browser:
            native = webui._run_native_window("http://127.0.0.1:8765", "icon.ico", load_timeout=.05)
            window.events.loaded.wait(.1)

        self.assertTrue(native)
        self.assertFalse(window.destroyed)
        open_browser.assert_not_called()
        report.assert_not_called()

    def test_closing_before_timeout_does_not_open_browser(self):
        window = FakeWindow(closed=True)
        with mock.patch.dict("sys.modules", {"webview": self.fake_webview(window)}), \
             mock.patch.object(webui, "_apply_window_icon"), \
             mock.patch("klod.feedback.capture_exception") as report, \
             mock.patch("klod.webui.webbrowser.open") as open_browser:
            native = webui._run_native_window("http://127.0.0.1:8765", "icon.ico", load_timeout=.03)
            time.sleep(.08)

        self.assertTrue(native)
        self.assertFalse(window.destroyed)
        open_browser.assert_not_called()
        report.assert_not_called()


if __name__ == "__main__":
    unittest.main()
