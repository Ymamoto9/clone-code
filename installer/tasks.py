# -*- coding: utf-8 -*-
"""Строительные блоки установщика без интерфейса: докачка файлов с проверкой sha256, распаковка,
запуск команд, Python через uv, ярлыки. Только стандартная библиотека — работает и в
PyInstaller-сборке (windowed: без консоли, поэтому все сообщения идут через log-колбэк).
"""
import collections
import hashlib
import http.client
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

GB = 1024 ** 3
MB = 1024 ** 2
CHUNK = 1024 * 1024
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
UA = {"User-Agent": "clone-code-setup/1.0 (+https://github.com/Ymamoto9/clone-code)"}
HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/") or "https://huggingface.co"
HF_MIRROR = os.environ.get("HF_MIRROR", "https://hf-mirror.com").rstrip("/")
NETWORK_ERRORS = (urllib.error.HTTPError, urllib.error.URLError, OSError, http.client.HTTPException)


class Cancelled(Exception):
    """Пользователь отменил установку (недокачанные файлы остаются в .part)."""


class InstallError(Exception):
    """Ошибка с текстом для пользователя."""


class _SourceError(InstallError):
    """Источник исчерпал попытки; можно продолжить на зеркале."""


class GatedError(InstallError):
    """Модель закрыта: нужно войти на Hugging Face и принять лицензию."""

    def __init__(self, msg, page=""):
        super().__init__(msg)
        self.page = page


# ---------------------------------------------------------------- форматирование

def fmt_count(n):
    """731640 -> «732 тыс.», 1234 -> «1,2 тыс.»"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "0"
    if n >= 1_000_000:
        return "%.1f млн" % (n / 1e6)
    if n >= 1000:
        return "%.0f тыс." % (n / 1e3)
    return str(n)


def fmt_gb(b):
    b = b or 0
    return "%.2f ГБ" % (b / GB) if b >= 10 * GB else ("%.1f ГБ" % (b / GB) if b >= GB else "%.0f МБ" % (b / MB))


def fmt_speed(bps):
    bps = bps or 0
    if bps >= GB:
        return "%.1f ГБ/с" % (bps / GB)
    if bps >= MB:
        return "%.1f МБ/с" % (bps / MB)
    return "%.0f КБ/с" % (bps / 1024)


def fmt_eta(sec):
    sec = int(sec or 0)
    if sec >= 3600:
        return "%d ч %02d мин" % (sec // 3600, (sec % 3600) // 60)
    if sec >= 60:
        return "%d мин %02d с" % (sec // 60, sec % 60)
    return "%d с" % sec


def human_bytes(nbytes):
    return fmt_gb(nbytes)


# ---------------------------------------------------------------- HTTP

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _request(url, headers=None, method="GET", data=None):
    fields = dict(UA, **(headers or {}))
    auth = fields.pop("Authorization", "")
    req = urllib.request.Request(url, headers=fields, method=method, data=data)
    if auth and urllib.parse.urlsplit(url).hostname == urllib.parse.urlsplit(HF_ENDPOINT).hostname:
        req.add_unredirected_header("Authorization", auth)
    return req


def _open(req, timeout, follow=True):
    op = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
    return op.open(req, timeout=timeout)


def is_hf(url):
    return "/resolve/" in url and "huggingface" in urllib.parse.urlsplit(url).netloc


def hf_repo(url):
    """owner/repo из ссылки вида https://huggingface.co/<owner>/<repo>/resolve/<branch>/<file>."""
    parts = urllib.parse.urlsplit(url).path.split("/")
    try:
        i = parts.index("resolve")
        return "/".join(parts[i - 2:i])
    except (ValueError, IndexError):
        return ""


def probe(url, headers=None, timeout=40):
    """Следуем редиректам вручную (HEAD) и собираем: конечный url, размер, sha256, признак gated.

    Токен Hugging Face уходит только на huggingface.co, на подписанный CDN — уже без него.
    """
    h = dict(headers or {})
    cur = url
    info = {"url": url, "size": 0, "sha256": "", "gated": False, "status": 0}
    for _ in range(6):
        hh, loc = None, None
        try:
            r = _open(_request(cur, h, method="HEAD"), timeout, follow=False)
            hh, info["status"] = r.headers, r.status
            r.close()
            loc = hh.get("Location")
        except urllib.error.HTTPError as e:
            hh, info["status"] = e.headers, e.code
            loc = hh.get("Location") if hh else None
            if e.code in (401, 403) and (hh.get("X-Error-Code") == "GatedRepo"):
                info["gated"] = True
                info["url"] = cur
                return info
            if e.code not in (301, 302, 303, 307, 308):
                raise
        if hh:
            if not info["size"]:
                info["size"] = int(hh.get("X-Linked-Size") or hh.get("Content-Length") or 0)
            # Хеш файла сервер сообщает только в X-Linked-Etag (Hugging Face: sha256 LFS-файла).
            # Обычный ETag — это хеш ПРЕДСТАВЛЕНИЯ (у CDN HF — xet-хеш, у codeload.github.com — свой),
            # он не равен sha256 содержимого, поэтому для проверки не годится.
            linked = (hh.get("X-Linked-Etag") or "").strip('"').strip("W/")
            if linked.startswith("sha256:") and len(linked) == 71:
                linked = linked[7:]
            if len(linked) == 64 and not info["sha256"]:
                info["sha256"] = linked
        if not loc:
            break
        nxt = urllib.parse.urljoin(cur, loc)
        if urllib.parse.urlsplit(nxt).netloc != urllib.parse.urlsplit(cur).netloc:
            h.pop("Authorization", None)          # на другой хост авторизацию не отдаём
        cur = nxt
        info["url"] = cur
    return info


def _hf_ask_access(repo, token):
    """Gated-репозиторий с авто-согласием: попросить доступ токеном (как делает huggingface_hub)."""
    if not repo or not token:
        return
    try:
        body = json.dumps({}).encode("utf-8")
        req = _request("%s/api/models/%s/ask-access" % (HF_ENDPOINT, repo), {"Authorization": "Bearer " + token,
                                                                           "Content-Type": "application/json"},
                       method="POST", data=body)
        _open(req, 30).read()
    except Exception:
        pass


def _hash_prefix(path, nbytes, hasher, progress=None, total=0):
    """Подкормить hasher уже скачанным куском .part (один проход чтения)."""
    done = 0
    t0 = time.time()
    with open(path, "rb") as f:
        while done < nbytes:
            chunk = f.read(min(CHUNK, nbytes - done))
            if not chunk:
                break
            hasher.update(chunk)
            done += len(chunk)
            if progress and total and time.time() - t0 > 0.25:
                progress(done, total, 0.0, checking=True)
                t0 = time.time()


def _sleep(sec, cancel):
    end = time.time() + sec
    while time.time() < end:
        if cancel():
            raise Cancelled()
        time.sleep(min(0.25, max(0.0, end - time.time())))


def _with_hf_mirror(sources, token):
    """Публичный HF получает запасной маршрут; токен никогда не отправляется на mirror."""
    out = [dict(s) for s in sources]
    if token or HF_MIRROR.lower() in ("", "0", "off", "none"):
        return out
    known = {s.get("url") for s in out}
    for src in sources:
        url = src.get("url") or ""
        if not is_hf(url):
            continue
        parts = urllib.parse.urlsplit(url)
        mirror = urllib.parse.urlunsplit(urllib.parse.urlsplit(HF_MIRROR)._replace(path=parts.path, query=parts.query))
        if mirror not in known:
            out.append(dict(src, url=mirror))
            known.add(mirror)
    return out


def _probe_retry(url, headers, name, log, cancel, attempts=2):
    last = None
    for attempt in range(attempts):
        if cancel():
            raise Cancelled()
        try:
            return probe(url, headers)
        except NETWORK_ERRORS as e:
            if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code not in (408, 425, 429):
                raise
            last = e
            if attempt + 1 >= attempts:
                break
            wait = 2 * (attempt + 1)
            log("warn", "%s: %s не ответил на проверку файла (%s) — повтор %d/%d через %d с" % (
                name, urllib.parse.urlsplit(url).netloc, str(e)[:110], attempt + 1, attempts - 1, wait))
            _sleep(wait, cancel)
    raise last


def download(sources, dest, token="", log=None, progress=None, cancel=None,
             verify_existing=False, attempts=12):
    """Скачать файл в dest (атомарно, через .part) с докачкой и проверкой sha256.

    sources: [{url, size, sha256}] — по порядку (основной, затем зеркала).
    progress(done, total, speed, checking=False). Возвращает (байты, качали_ли_в_этот_раз).
    """
    log = log or (lambda *a: None)
    progress = progress or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)
    name = os.path.basename(dest)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    part = dest + ".part"
    headers = {"Authorization": "Bearer " + token} if token else {}
    last_err = None

    for src in _with_hf_mirror(sources, token):
        url = src["url"]
        try:
            try:
                info = _probe_retry(url, headers, name, log, cancel)
            except NETWORK_ERRORS as e:
                if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code not in (408, 425, 429):
                    raise
                log("warn", "%s: служебная проверка недоступна — скачиваю напрямую и проверю файл после загрузки" % name)
                info = {"url": url, "size": src.get("size") or 0, "sha256": src.get("sha256") or "",
                        "gated": False, "status": 0}
            if info["gated"]:
                repo = hf_repo(url)
                if token:
                    _hf_ask_access(repo, token)
                    info = _probe_retry(url, headers, name, log, cancel)
                if info["gated"]:
                    raise GatedError("Модель закрыта (gated). Откройте её страницу на Hugging Face, войдите и нажмите "
                                     "«Agree and access repository», затем повторите.",
                                     page="%s/%s" % (HF_ENDPOINT, repo) if repo else url)
            total = info["size"] or src.get("size") or 0
            sha = info["sha256"] or src.get("sha256") or ""
            if total and src.get("size") and src["size"] != total and not info["sha256"]:
                log("warn", "%s: размер на сервере (%s) отличается от каталога (%s)" % (name, fmt_gb(total), fmt_gb(src["size"])))
            if info["sha256"] and src.get("sha256") and info["sha256"] != src["sha256"]:
                raise InstallError("%s: файл на сервере изменился (каталог установщика устарел — обновите Clone Code)" % name)

            if os.path.isfile(dest):
                if verify_existing:
                    h = hashlib.sha256()
                    _hash_prefix(dest, os.path.getsize(dest), h)
                    ok = (not sha or h.hexdigest() == sha) and (not total or os.path.getsize(dest) == total)
                else:
                    ok = (total and os.path.getsize(dest) == total) or (not total and os.path.getsize(dest) > 0)
                if ok:
                    log("ok", "уже скачан: %s" % name)
                    return os.path.getsize(dest), False
                os.remove(dest)
            if os.path.isfile(part) and total and os.path.getsize(part) > total:
                os.remove(part)

            tries = min(3, attempts) if is_hf(url) and not token and HF_MIRROR.lower() not in ("", "off", "0", "none") else attempts
            return _pull(info, src, dest, part, total, sha, headers, log, progress, cancel, tries), True
        except (Cancelled, GatedError):
            raise
        except _SourceError as e:
            last_err = e
            log("warn", "%s: источник %s недоступен — загруженные части сохранены" % (
                name, urllib.parse.urlsplit(url).netloc))
        except InstallError:
            raise                                   # уже с пояснением и именем файла
        except NETWORK_ERRORS as e:
            last_err = e
            log("warn", "%s: источник %s не отдал файл (%s)" % (name, urllib.parse.urlsplit(url).netloc, str(e)[:160]))
    raise InstallError("не удалось скачать %s: %s. Проверьте подключение к интернету и повторите загрузку — "
                       "частично скачанные данные сохранены и загрузка продолжится с места обрыва." % (
                           name, str(last_err)[:300] if last_err else "нет источников"))


def import_model(path, dest, size, sha, progress, cancel):
    """Проверить локальную модель, сохранив исходник и незавершённую загрузку."""
    if not size or not sha or os.path.getsize(path) != size:
        raise InstallError("Выберите точный файл из каталога. Ожидается %d байт." % size)
    folder = os.path.dirname(dest) or "."
    os.makedirs(folder, exist_ok=True)
    inplace = os.path.isfile(dest) and os.path.samefile(path, dest)
    tmp = None
    try:
        h = hashlib.sha256()
        done = 0
        last = 0
        with open(path, "rb") as source:
            if not inplace:
                tmp = tempfile.NamedTemporaryFile(dir=folder, delete=False)
            while True:
                if cancel():
                    raise Cancelled()
                chunk = source.read(CHUNK)
                if not chunk:
                    break
                h.update(chunk)
                if tmp:
                    tmp.write(chunk)
                done += len(chunk)
                if time.monotonic() - last >= .25:
                    progress(done, size, 0, checking=True)
                    last = time.monotonic()
        if done != size or h.hexdigest() != sha:
            raise InstallError("SHA-256 не совпадает. Выберите файл по ссылке установщика.")
        if tmp:
            tmp.close()
            os.replace(tmp.name, dest)
            tmp = None
    finally:
        if tmp:
            tmp.close()
            os.unlink(tmp.name)


def _windows_download(url, part, total, log, progress, cancel):
    """Альтернативный HTTPS-клиент для открытых файлов с известным SHA-256."""
    exe = os.path.join(os.environ.get("SystemRoot", ""), "System32", "curl.exe")
    if os.name != "nt" or not os.path.isabs(exe) or not os.path.isfile(exe):
        return False
    log("warn", "Соединение сброшено. Пробую системный curl Windows с докачкой.")
    args = [exe, "-q", "--fail", "--location", "--proto", "=https", "--silent",
            "--connect-timeout", "15", "--speed-limit", "1", "--speed-time", "60",
            "--continue-at", "-", "--output", part, "--url", url]
    def received():
        return os.path.getsize(part) if os.path.isfile(part) else 0

    before, last = received(), time.monotonic()
    try:
        proc = subprocess.Popen(args, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    try:
        while proc.poll() is None:
            if cancel():
                raise Cancelled()
            time.sleep(.25)
            now, done = time.monotonic(), received()
            progress(done, total, max(0, done - before) / max(.001, now - last))
            before, last = done, now
        return proc.returncode == 0 and received() == total
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def _pull(info, src, dest, part, total, sha, headers, log, progress, cancel, attempts):
    name = os.path.basename(dest)
    url = info["url"] or src["url"]
    resets = 0
    tried_windows = False
    for round_ in (1, 2):                       # второй круг — только если хеш не сошёлся
        hasher = None
        done = 0
        for attempt in range(attempts):
            if cancel():
                raise Cancelled()
            have = 0
            try:
                have = os.path.getsize(part) if os.path.isfile(part) else 0
                if total and have >= total:
                    break
                if attempt:                     # подписанная ссылка CDN могла протухнуть — берём свежую
                    try:
                        info = _probe_retry(src["url"], headers, name, log, cancel, attempts=2)
                        url = info["url"] or src["url"]
                    except NETWORK_ERRORS:
                        # HEAD может быть заблокирован и после обрыва GET.
                        url = src["url"]
                hasher = hashlib.sha256()
                if have:
                    if sha:
                        log("info", "%s: проверяю уже скачанное (%s)…" % (name, fmt_gb(have)))
                        _hash_prefix(part, have, hasher, progress, total)
                    rng = {"Range": "bytes=%d-" % have}
                else:
                    rng = {}
                r = _open(_request(url, dict(headers, **rng)), 60)
                with r:
                    status = getattr(r, "status", r.getcode())
                    if status == 416:
                        os.remove(part)
                        raise OSError("диапазон недоступен — начинаю заново")
                    if have and status != 206:
                        have, done, hasher = 0, 0, hashlib.sha256()
                    clen = int(r.headers.get("Content-Length") or 0)
                    expect = total or (clen + have if status == 206 else clen)
                    mode = "ab" if (have and status == 206) else "wb"
                    done = have
                    last, last_done, speed = time.time(), done, 0.0
                    with open(part, mode) as f:
                        while True:
                            if cancel():
                                raise Cancelled()
                            chunk = r.read(CHUNK)
                            if not chunk:
                                break
                            f.write(chunk)
                            hasher.update(chunk)
                            done += len(chunk)
                            now = time.time()
                            if now - last >= 0.25:
                                inst = (done - last_done) / max(now - last, 1e-6)
                                speed = inst if not speed else 0.5 * speed + 0.5 * inst
                                progress(done, expect or (done + 1), speed)
                                last, last_done = now, done
                    if expect and done < expect:          # IncompleteRead не годится: его str() падает на int
                        raise ConnectionError("соединение закрыто после %s из %s" % (fmt_gb(done), fmt_gb(expect)))
                    total = expect or total
                break
            except Cancelled:
                raise
            except (urllib.error.HTTPError, urllib.error.URLError, OSError, http.client.HTTPException) as e:
                have_now = os.path.getsize(part) if os.path.isfile(part) else 0
                reset = isinstance(getattr(e, "reason", e), ConnectionResetError) or "10054" in str(e)
                if (reset and not tried_windows and not headers and total and sha
                        and src.get("sha256") == sha and src["url"].startswith("https://huggingface.co/")):
                    tried_windows = True
                    if _windows_download(src["url"], part, total, log, progress, cancel):
                        hasher = None  # пересчитать SHA-256 всего файла, включая докачанную часть
                        break
                    have_now = os.path.getsize(part) if os.path.isfile(part) else 0
                resets = resets + 1 if reset and have_now == have else 0
                if attempt + 1 == attempts or resets >= 2:
                    raise _SourceError("%s: %s" % (name, str(e)[:160])) from e
                wait = min(5 * (attempt + 1), 60)
                log("warn", "%s: связь оборвалась (%s) — продолжаю с %s через %d с" % (name, str(e)[:100], fmt_gb(have_now), wait))
                _sleep(wait, cancel)
        else:
            raise _SourceError("%s: источник не отдал файл после %d попыток" % (name, attempts))

        if cancel():
            raise Cancelled()
        size = os.path.getsize(part) if os.path.isfile(part) else 0
        if total and size != total:
            raise InstallError("%s: файл скачан не полностью (%s из %s)" % (name, fmt_gb(size), fmt_gb(total)))
        if sha:
            digest = hasher.hexdigest() if hasher and size == done else None
            if digest is None:                  # .part был докачан в прошлый раз целиком — считаем хеш по файлу
                h2 = hashlib.sha256()
                _hash_prefix(part, size, h2, progress, size)
                digest = h2.hexdigest()
            if digest != sha:
                os.remove(part)
                if round_ == 1:
                    log("warn", "%s: контрольная сумма не сошлась — качаю заново" % name)
                    continue
                raise InstallError("%s: контрольная сумма не совпадает (файл повреждён при передаче)" % name)
        os.replace(part, dest)
        progress(total or size, total or size, 0.0)
        return total or size
    raise InstallError("%s: скачать не удалось" % name)


# ---------------------------------------------------------------- файлы и архивы

def strip_top_dir(dest):
    entries = [e for e in os.listdir(dest) if not e.startswith("_dl_")]
    if len(entries) != 1:
        return False
    top = os.path.join(dest, entries[0])
    if not os.path.isdir(top):
        return False
    for n in os.listdir(top):
        src, dst = os.path.join(top, n), os.path.join(dest, n)
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
            _rmtree(src)
        else:
            os.replace(src, dst)
    _rmtree(top)
    return True


def _on_rm_error(func, path, exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def _rmtree(path):
    shutil.rmtree(path, ignore_errors=True, onerror=_on_rm_error)


def extract_zip(path, dest, strip_top=False, log=None, cancel=None):
    log = log or (lambda *a: None)
    cancel = cancel or (lambda: False)
    os.makedirs(dest, exist_ok=True)
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise InstallError("архив повреждён или не до конца скачан: %s (%s)" % (os.path.basename(path), e))
    with z:
        bad = z.testzip()
        if bad:
            raise InstallError("архив повреждён: %s (%s)" % (os.path.basename(path), bad))
        z.extractall(dest)
    if strip_top:
        strip_top_dir(dest)
    log("info", "распакован %s → %s" % (os.path.basename(path), dest))


def extract_7z(path, dest, sevenzip, log=None, cancel=None):
    log = log or (lambda *a: None)
    os.makedirs(dest, exist_ok=True)
    rc, out = run_cmd([sevenzip, "x", "-y", "-bso0", "-bsp0", "-sccUTF-8", "-o" + dest, path], log=None, cancel=cancel)
    if rc != 0:
        raise InstallError("7-Zip не распаковал %s (код %d): %s" % (os.path.basename(path), rc, " | ".join(out[-3:])[:300]))
    log("info", "распакован %s → %s" % (os.path.basename(path), dest))


def marker_exists(it):
    """Уже установлено? (метка — файл, который появляется после распаковки/скачивания)."""
    if it["kind"] == "file":
        return os.path.isfile(it["final_path"]) and (not it["size"] or os.path.getsize(it["final_path"]) == it["size"])
    marker = it.get("marker") or {"tools/uv": "uv.exe", "tools/ffmpeg": os.path.join("bin", "ffmpeg.exe"),
                                  "llama": "llama-server.exe", "comfy": os.path.join("ComfyUI_windows_portable", "ComfyUI", "main.py")}.get(it["dest"], "")
    if not marker and it["dest"].startswith("comfy_node:"):
        marker = "__init__.py"
    return bool(marker) and os.path.isfile(os.path.join(it["dest_path"], marker))


# ---------------------------------------------------------------- команды

def kill_tree(p):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=20,
                           creationflags=NO_WINDOW)
        else:
            p.kill()
        p.wait(timeout=10)
    except Exception:
        pass


def run_cmd(cmd, cwd=None, env=None, log=None, cancel=None, timeout=None, tail=60):
    """Запустить программу без окна консоли; строки вывода -> log('cmd', line). Возвращает (rc, последние строки)."""
    log = log or (lambda *a: None)
    cancel = cancel or (lambda: False)
    flags = (NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    p = subprocess.Popen(cmd, cwd=cwd, env=child_env(env), stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
    lines = collections.deque(maxlen=tail)

    def reader():
        try:
            for raw in p.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                if line.strip():
                    lines.append(line)
                    log("cmd", line)
        except Exception:
            pass

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    t0 = time.time()
    while True:
        rc = p.poll()
        if rc is not None:
            break
        if cancel():
            kill_tree(p)
            th.join(timeout=3)
            raise Cancelled()
        if timeout and time.time() - t0 > timeout:
            kill_tree(p)
            raise InstallError("превышено время ожидания: %s" % os.path.basename(str(cmd[0])))
        time.sleep(0.2)
    th.join(timeout=5)
    try:
        p.stdout.close()
    except Exception:
        pass
    return rc, list(lines)


def run_hidden(cmd, cwd=None):
    """Запустить и не ждать (кнопка «Запустить Clone Code»)."""
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)


def child_env(extra=None):
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    env.setdefault("UV_HTTP_TIMEOUT", "300")
    env.update(extra or {})
    return env


# ---------------------------------------------------------------- Python через uv

def setup_python(uv_exe, install_dir, log=None, cancel=None):
    """Python нужной версии + .venv + зависимости из requirements.txt. Возвращает python.exe виртуального окружения."""
    import catalog
    log = log or (lambda *a: None)
    cancel = cancel or (lambda: False)
    env = child_env()
    py_home = os.path.join(install_dir, "tools", "python")
    uv_cache = os.path.join(install_dir, "tools", "uv-cache")
    uv_temp = os.path.join(install_dir, "tools", "tmp")
    for path in (py_home, uv_cache, uv_temp):
        os.makedirs(path, exist_ok=True)
    env.update(UV_PYTHON_INSTALL_DIR=py_home, UV_CACHE_DIR=uv_cache, TMP=uv_temp, TEMP=uv_temp)
    venv = os.path.join(install_dir, ".venv")
    py = os.path.join(venv, "Scripts", "python.exe")
    req = os.path.join(install_dir, "requirements.txt")
    log("info", "Ставлю Python %s в %s; кеш uv — в %s…" % (catalog.PYTHON_VERSION, py_home, uv_cache))
    rc, out = run_cmd([uv_exe, "python", "install", "--install-dir", py_home, "--no-bin", "--no-registry",
                       catalog.PYTHON_VERSION], env=env, log=log, cancel=cancel)
    if rc != 0:
        raise InstallError("не получилось установить Python %s (uv, код %d): %s" % (catalog.PYTHON_VERSION, rc, " | ".join(out[-3:])[:400]))
    if not os.path.isfile(py):
        log("info", "Создаю виртуальное окружение (.venv)…")
        rc, out = run_cmd([uv_exe, "venv", "--managed-python", "--python", catalog.PYTHON_VERSION, venv], env=env, log=log, cancel=cancel)
        if rc != 0 or not os.path.isfile(py):
            raise InstallError("не получилось создать .venv (код %d): %s" % (rc, " | ".join(out[-3:])[:400]))
    log("info", "Ставлю зависимости Clone Code ( Pillow, pywebview, aiogram, faster-whisper…)…")
    rc, out = run_cmd([uv_exe, "pip", "install", "--python", py, "-r", req], env=env, log=log, cancel=cancel)
    if rc != 0:
        raise InstallError("не получилось поставить зависимости (код %d): %s" % (rc, " | ".join(out[-3:])[:400]))
    rc, out = run_cmd([py, "-c", "import klod.webui, klod.gen, klod.stt, klod.tools, klod.hardware, aiogram, webview, PIL, faster_whisper"],
                      cwd=install_dir, env=env, log=log, cancel=cancel)
    if rc != 0:
        raise InstallError("проверка импорта не прошла (код %d): %s" % (rc, " | ".join(out[-4:])[:500]))
    return py


# ---------------------------------------------------------------- ярлыки и папки Windows

_PS_SHORTCUT = (
    "$ErrorActionPreference='Stop';"
    "$ws=New-Object -ComObject WScript.Shell;"
    "$s=$ws.CreateShortcut($env:CC_LNK);"
    "$s.TargetPath=$env:CC_TARGET;"
    "if($env:CC_ARGS){$s.Arguments=$env:CC_ARGS};"
    "$s.WorkingDirectory=$env:CC_WORKDIR;"
    "if($env:CC_ICON){$s.IconLocation=$env:CC_ICON};"
    "$s.Description=$env:CC_DESC;"
    "$s.Save()"
)
_PS_FOLDERS = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "[Environment]::GetFolderPath('Desktop');"
    "[Environment]::GetFolderPath('Programs');"
    "[Environment]::GetFolderPath('Startup')"
)


def shell_folders():
    """{desktop, programs, startup} — папки пользователя (без hardcoded путей)."""
    rc, out = run_cmd(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_FOLDERS])
    out = [l.strip() for l in out if l.strip()]
    if rc != 0 or len(out) < 3:
        home = os.path.expanduser("~")
        appdata = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
        return {"desktop": os.path.join(home, "Desktop"),
                "programs": os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
                "startup": os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")}
    return {"desktop": out[0], "programs": out[1], "startup": out[2]}


def make_shortcut(lnk, target, args="", workdir=None, icon=None, desc=""):
    env = dict(os.environ, CC_LNK=lnk, CC_TARGET=target, CC_ARGS=args or "",
               CC_WORKDIR=workdir or os.path.dirname(target), CC_ICON=icon or "", CC_DESC=desc or "")
    rc, out = run_cmd(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_SHORTCUT], env=env)
    if rc != 0 or not os.path.isfile(lnk):
        raise InstallError("не удалось создать ярлык %s (код %d): %s" % (lnk, rc, " | ".join(out[-3:])[:300]))


def remove_file(path):
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def write_text(path, text, crlf=False):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = text.replace("\r\n", "\n")
    if crlf:
        data = data.replace("\n", "\r\n")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(data)


AUTOSTART_VBS = (
    "' Clone Code Telegram — скрытый автозапуск при входе в Windows.\n"
    "' Бот слушает Telegram; языковые модели поднимаются лениво при первой задаче\n"
    "' и выгружаются после простоя (idle_kill_minutes в config.json).\n"
    "Set sh = CreateObject(\"WScript.Shell\")\n"
    "sh.Run \"\"\"%s\"\"\" \"\"\"%s\"\"\" telegram\", 0, False\n"
)
