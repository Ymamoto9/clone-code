# -*- coding: utf-8 -*-
"""Снять с живых API размеры, sha256 и ссылки для всех файлов из catalog.py -> catalog.json.

    python installer/update_catalog.py            # обновить catalog.json
    python installer/update_catalog.py --check    # только сверить, ничего не писать

Источники: GitHub Releases (размер и digest ассета), архивы коммитов GitHub (codeload),
Hugging Face (tree API даёт sha256 LFS-файлов). Для закрытых (gated) репозиториев sha256
берётся из ответа HEAD с токеном — переменная окружения HF_TOKEN или ~/.cache/huggingface/token.
Токен используется только для чтения метаданных и никуда не записывается.
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog  # noqa: E402

UA = {"User-Agent": "clone-code-installer-catalog/1.0"}


def _gh(path):
    """GitHub API: через gh (если залогинен — выше лимит), иначе без авторизации."""
    try:
        r = subprocess.run(["gh", "api", path], capture_output=True, text=True, encoding="utf-8", timeout=40)
        if r.returncode == 0:
            return json.loads(r.stdout)
    except Exception:
        pass
    req = urllib.request.Request("https://api.github.com/" + path, headers=UA)
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def _github_asset(spec):
    rel = _gh("repos/%s/releases/tags/%s" % (spec["repo"], spec["tag"]))
    for a in rel.get("assets", []):
        if a["name"] == spec["asset"]:
            return {"url": a["browser_download_url"], "size": a["size"],
                    "sha256": (a.get("digest") or "").replace("sha256:", "")}
    raise RuntimeError("в релизе %s@%s нет ассета %s" % (spec["repo"], spec["tag"], spec["asset"]))


def _head_size(url):
    req = urllib.request.Request(url, headers=UA, method="HEAD")
    with urllib.request.urlopen(req, timeout=40) as r:
        return int(r.headers.get("Content-Length") or 0)


def _hf_token():
    tok = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if tok:
        return tok.strip()
    p = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "token")
    if os.path.isfile(p):
        try:
            return open(p, encoding="utf-8").read().strip()
        except OSError:
            pass
    return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _hf_head(url, token):
    """(sha256 или '', размер или 0, gated: bool) по HEAD без перехода по редиректу."""
    headers = dict(UA)
    if token:
        headers["Authorization"] = "Bearer " + token
    op = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers=headers, method="HEAD")
    try:
        r = op.open(req, timeout=40)
        h = r.headers
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            h = e.headers
        elif e.code in (401, 403):
            return "", 0, True
        else:
            raise
    sha = (h.get("X-Linked-Etag") or h.get("ETag") or "").strip('"')
    if sha.startswith("sha256:"):
        sha = sha[7:]
    size = int(h.get("X-Linked-Size") or h.get("Content-Length") or 0)
    return (sha if len(sha) == 64 else ""), size, False


def _api_json(url, token=""):
    """GET JSON с повтором при 429 (Hugging Face ограничивает частоту; с токеном лимит выше)."""
    import time
    last = None
    for attempt in range(5):
        headers = dict(UA)
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 429:
                raise
        except Exception as e:                     # сетевая ошибка — повторяем
            last = e
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("Hugging Face API не отвечает (%s): %s" % (url, last))


def _hf_one(repo, path, token):
    url = catalog.hf_url(repo, path)
    sha, size, gated = "", 0, False
    try:
        tree = _api_json("https://huggingface.co/api/models/%s/tree/main?recursive=true" % repo, token)
        for x in tree:
            if x.get("type") == "file" and x.get("path") == path:
                size = x.get("size") or 0
                sha = ((x.get("lfs") or {}).get("oid") or "").strip("*")
                if len(sha) != 64:
                    sha = ""
                break
        else:
            raise RuntimeError("в %s нет файла %s" % (repo, path))
    except urllib.error.HTTPError as e:
        if e.code not in (401, 403):
            raise
        gated = True
    if not sha or not size:            # gated-репозиторий: метаданные только с токеном
        hsha, hsize, hgated = _hf_head(url, token)
        sha, size, gated = hsha or sha, hsize or size, hgated
    return {"url": url, "size": size, "sha256": sha, "_gated": gated}


def build():
    token = _hf_token()
    items, notes = {}, []
    for iid, spec in catalog.SPECS.items():
        src = spec["src"]
        if src == "github":
            d = _github_asset(spec)
        elif src == "ghzip":
            d = {"url": catalog.ghzip_url(spec["repo"], spec["ref"]), "size": 0, "sha256": ""}
            d["size"] = _head_size(d["url"])      # ориентировочно: архив генерируется на лету
        elif src == "hf":
            d = _hf_one(spec["repo"], spec["path"], token)
            if d.pop("_gated"):
                notes.append("%s: закрытый репозиторий (sha256 %s)" % (iid, "получен" if d["sha256"] else "неизвестен без токена"))
        else:
            raise RuntimeError("неизвестный src: %s" % src)
        items[iid] = d
        print("%-34s %8.2f GB  sha=%s" % (iid, d["size"] / 1024.0 ** 3, (d["sha256"] or "-")[:12]))
    alt = {}
    for iid, spec in catalog.SPECS.items():
        for a in spec.get("alt", []):
            d = _hf_one(a["repo"], a["path"], token)
            d.pop("_gated", None)
            alt.setdefault(iid, []).append(d)
    # популярность на Hugging Face (лайки и скачивания за месяц) — для моделей, у которых нет оценок в тестах
    stats = {}
    repos = sorted({spec["repo"] for spec in catalog.SPECS.values() if spec["src"] == "hf"} |
                   {a["repo"] for spec in catalog.SPECS.values() for a in spec.get("alt", [])})
    for repo in repos:
        try:
            d = _api_json("https://huggingface.co/api/models/%s" % repo, token)
            stats[repo] = {"likes": int(d.get("likes") or 0), "downloads": int(d.get("downloads") or 0)}
        except Exception:
            stats[repo] = {"likes": 0, "downloads": 0}
    out = {"generated": __import__("time").strftime("%Y-%m-%d"),
           "llama_tag": catalog.LLAMA_TAG, "comfy_tag": catalog.COMFY_TAG,
           "uv_tag": catalog.UV_TAG, "ffmpeg_tag": catalog.FFMPEG_TAG,
           "items": items, "alt": alt, "hf_stats": stats}
    return out, notes


def main():
    check = "--check" in sys.argv
    data, notes = build()
    path = os.path.join(HERE, "catalog.json")
    if check:
        old = json.load(open(path, encoding="utf-8"))
        diff = [k for k in data["items"] if old["items"].get(k) != data["items"][k]]
        print("отличаются от catalog.json:", diff or "нет")
        return 1 if diff else 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    for n in notes:
        print("!", n)
    print("записан", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
