"""Транспорт тестовой группы. В сборку входит только открытый ключ получателя."""
import hashlib
import json
import os
import platform
import re
import shutil
import threading
import time
import urllib.request
from pathlib import Path

PUBLIC = bytes.fromhex("c4c439687ad30fc9bf6e3336d1aca1951b40c5ac02150c7e1101a4eb51cee947")
BASE = "https://ntfy.sh/"
TOPIC = "clone-in-" + hashlib.sha256(PUBLIC).hexdigest()[:32]
LIMIT = 2400000
LOCK = threading.Lock()


def inbox_path():
    return Path(os.getenv("LOCALAPPDATA") or Path.home()) / "CloneCode" / "reports"


def enabled():
    return (inbox_path() / "allow-auto").is_file()


def consent(allow):
    flag = inbox_path() / "allow-auto"
    if allow:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()
    else:
        flag.unlink(missing_ok=True)
        for path in flag.parent.glob("*.json"):
            try:
                report = json.loads(path.read_text(encoding="utf8"))
                if report.get("automatic") and report["delivery"]["status"] == "pending":
                    report["delivery"]["status"] = "local"
                    save(path, report)
            except (OSError, ValueError, KeyError, TypeError):
                continue


def diagnostics(hw, directory, error="", stage="app"):
    d = {"os": platform.system(), "build": platform.version(), "arch": platform.machine(),
         "threads": os.cpu_count(), "cpu": (hw.get("cpu") or {}).get("name", ""),
         "stage": stage, "proxy": bool(urllib.request.getproxies().get("https"))}
    for key in ("gpu", "ram_gb", "ram_avail_gb", "vram_gb", "nvidia_driver", "llama_backend"):
        d[key] = hw.get(key)
    try:
        d["free_gb"] = round(shutil.disk_usage(directory).free / 2**30, 1)
    except OSError:
        pass
    match = re.search(r"(?:WinError |HTTP Error |Errno )(\d{1,6})", str(error))
    d["code"] = match.group(0) if match else ""
    d["network"] = next((v for v in ("10054", "timed out", "timeout", "certificate", "getaddrinfo",
                                      "connection reset", "sha256", "контрольная сумма")
                         if v in str(error).lower()), "")
    return d


def cipher(private, public):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    shared = private.exchange(X25519PublicKey.from_public_bytes(public))
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                       info=b"clone-feedback-v1").derive(shared))


def seal(report):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    key = X25519PrivateKey.generate()
    nonce = os.urandom(12)
    raw = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > LIMIT - 60:
        raise ValueError("Слишком большой отчёт")
    return key.public_key().public_bytes_raw() + nonce + cipher(key, PUBLIC).encrypt(nonce, raw, PUBLIC)


def request(suffix, data=None, filename=False, limit=LIMIT):
    headers = {"User-Agent": "CloneCode/4.4"}
    if filename:
        headers.update({"Filename": "report.bin", "Content-Type": "application/octet-stream"})
    req = urllib.request.Request(BASE + suffix, data=data, headers=headers,
                                 method="PUT" if filename else None)
    with urllib.request.urlopen(req, timeout=12) as res:
        raw = res.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Превышен размер ответа")
        return raw


def receipt(report_id):
    # ID находится только внутри шифротекста. Адрес и значение квитанции различны.
    digest = hashlib.sha512(report_id.encode()).hexdigest()
    return "clone-ok-" + digest[:32], digest[32:96]


def deliver(report):
    """Отметка sent появляется только после квитанции с ПК владельца."""
    state = report["delivery"]
    now = time.time()
    if state.get("status") != "pending" or state.get("check", 0) > now:
        return
    state["check"] = now + 120
    if state.get("posted"):
        topic, expected = receipt(report["id"])
        lines = request(topic + "/json?poll=1&since=all", limit=65536)
        if any(json.loads(line).get("message") == expected for line in lines.splitlines() if line):
            state.update(status="sent", updated_at=now, error="")
            return
        if now - state["posted"] < 3600:
            return
    payload = {k: v for k, v in report.items() if k != "delivery"}
    result = json.loads(request(TOPIC, seal(payload), filename=True))
    if not result.get("attachment"):
        raise ValueError("Нет подтверждения очереди")
    state.update(posted=now, error="")


def save(path, report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + os.urandom(8).hex() + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def retry(directory, auto=None, limit=10):
    if not LOCK.acquire(False):
        return
    try:
        for path in sorted(Path(directory).glob("*.json")):
            try:
                report = json.loads(path.read_text(encoding="utf8"))
                state = report["delivery"]
                if (state.get("channel") != "relay" or state.get("status") != "pending"
                        or state.get("check", 0) > time.time() or path.stem != report["id"]
                        or (report.get("automatic") and not (enabled() if auto is None else auto))):
                    continue
                try:
                    deliver(report)
                except Exception as exc:
                    state["error"] = type(exc).__name__
                if report.get("automatic") and auto is None and not enabled():
                    state["status"] = "local"
                save(path, report)
                limit -= 1
                if not limit:
                    break
            except (OSError, KeyError, TypeError, ValueError, AttributeError):
                continue
    finally:
        LOCK.release()
