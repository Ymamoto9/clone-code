import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from PIL import Image

from klod import feedback, report_channel as channel
from tools import receive_feedback


class Delivery(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.queue = self.root / "queue"
        self.key = X25519PrivateKey.generate()
        (self.root / "receiver.key").write_bytes(self.key.private_bytes_raw())
        self.enterContext(patch.object(channel, "PUBLIC", self.key.public_key().public_bytes_raw()))
        self.enterContext(patch.object(channel, "inbox_path", return_value=self.queue))
        self.rid = "a" * 40
        self.path = self.queue / (self.rid + ".json")
        self.report = dict(id=self.rid, kind="error", text="Тест", automatic=True,
                           delivery={"channel": "relay", "status": "pending"})
        channel.consent(True)
        channel.save(self.path, self.report)

    def test_disconnect_restart_and_confirm(self):
        with patch.object(channel, "request", side_effect=OSError("offline")):
            channel.retry(self.queue)
        def state():
            return json.loads(self.path.read_text("utf8"))["delivery"]
        self.assertEqual(state()["status"], "pending")
        events = []
        files = {}
        replies = {}
        def request(route, data=None, filename=False, **kw):
            if filename:
                self.assertNotIn("Тест".encode(), data)
                eid = "id0000000" + str(len(events))
                url = "file/" + eid + ".bin"
                files[url] = data
                event = dict(id=eid, attachment=dict(url=channel.BASE+url, size=len(data), expires=9999999999))
                events.append(json.dumps(event).encode())
                return events[-1]
            if route.startswith(channel.TOPIC + "/"):
                return b"\n".join(events)
            if route in files:
                return files[route]
            if data:
                self.assertTrue((self.root / "inbox" / self.path.name).exists())
                replies[route] = json.dumps(dict(message=data.decode())).encode()
                return b"{}"
            return replies.get(route.split("/")[0], b"")
        with patch.object(channel, "request", side_effect=request), patch.object(channel.time, "time") as now:
            now.return_value = state()["check"] + 1
            channel.retry(self.queue)
            self.assertEqual(state()["status"], "pending")
            now.return_value += 7200
            channel.retry(self.queue)
            self.assertEqual(len(events), 2)
            self.assertEqual(receive_feedback.receive(self.root), 1)
            now.return_value += 121
            channel.retry(self.queue)
            self.assertEqual(state()["status"], "sent")
            self.assertEqual(receive_feedback.receive(self.root), 0)

    def test_revocation(self):
        channel.consent(False)
        channel.consent(True)
        with patch.object(channel, "request") as request:
            channel.retry(self.queue)
            request.assert_not_called()

    def test_auto_minimal(self):
        with patch.object(feedback.threading, "Thread"):
            result = feedback.submit("error", "RuntimeError: personal WinError 10054", automatic=True,
                                     context={"path": "personal"}, stack="personal", screenshot="personal")
        raw = (self.queue / (result["id"]+".json")).read_text("utf8")
        self.assertNotIn("personal", raw)
        self.assertIn("10054", raw)

    def test_image(self):
        data = io.BytesIO()
        Image.new("RGB", (240, 160)).save(data, "JPEG", comment=b"private")
        img = feedback.screenshot_data(base64.b64encode(data.getvalue()).decode())
        self.assertNotIn(b"private", base64.b64decode(img))
        with self.assertRaises(ValueError):
            feedback.screenshot_data("bad")
