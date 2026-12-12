"""Приём в локальную папку автора. Запуск из корня проекта, ключ вне Git."""
import base64
import json
from pathlib import Path
import re
import sys
import time

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from klod import report_channel as channel

HOME = ROOT / ".feedback-private"


def unpack(key, data):
    raw = channel.cipher(key, data[:32]).decrypt(data[32:44], data[44:], channel.PUBLIC)
    report = json.loads(raw)
    if not isinstance(report, dict) or not re.fullmatch(r"[a-z0-9T_-]{32,64}", report.get("id", "")):
        raise ValueError("ID")
    return report


def receive(home=HOME):
    key = X25519PrivateKey.from_private_bytes((home / "receiver.key").read_bytes())
    if key.public_key().public_bytes_raw() != channel.PUBLIC:
        raise ValueError("Ключ другого получателя")
    inbox = home / "inbox"
    seen = home / "received"
    seen.mkdir(exist_ok=True)
    inbox.mkdir(exist_ok=True)
    count = 0
    events = channel.request(channel.TOPIC + "/json?poll=1&since=all")
    for line in events.splitlines()[-200:]:
        try:
            event = json.loads(line)
            eid = event["id"]
            if not re.fullmatch(r"[a-zA-Z0-9]{8,32}", eid) or (seen / eid).exists():
                continue
            attachment = event.get("attachment") or {}
            suffix = "file/" + eid + ".bin"
            if attachment.get("url") != channel.BASE + suffix or attachment.get("size", 0) > channel.LIMIT:
                continue
            if attachment.get("expires", 0) < time.time():
                continue
            data = channel.request(suffix)
            try:
                report = unpack(key, data)
            except ValueError:
                (seen / eid).touch()
                continue
            rid = report["id"]
            dest = inbox / (rid + ".json")
            if not dest.exists():
                image = report.pop("screenshot", "")
                if image:
                    from PIL import Image
                    import io
                    with Image.open(io.BytesIO(base64.b64decode(image, validate=True))) as im:
                        if im.format != "JPEG" or max(im.size) > 2048:
                            raise ValueError("Снимок")
                        pixels = im.convert("RGB")
                        pixels.info.clear()
                        pixels.save(dest.with_suffix(".jpg"), quality=92)
                channel.save(dest, report)
                count += 1
            topic, reply = channel.receipt(rid)
            channel.request(topic, reply.encode(), limit=8192)
            (seen / eid).touch()
        except Exception as exc:
            print("Пропуск события:", type(exc).__name__)
    return count


if __name__ == "__main__":
    print("Новых отчётов:", receive())
