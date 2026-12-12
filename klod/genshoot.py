"""Локальный отбор съёмки. Один фоновый проход, исходники открываются только для чтения."""
import csv
import copy
import functools
import hashlib
import io
import json
import os
import re
import statistics
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps, ImageStat

from . import gen, genbatch, genimg

LOCK = threading.RLock()
ACTIVE = None
PAUSE = threading.Event()
MARKS = {"keep": "В отборе", "alt": "Запас", "check": "Проверить", "skip": "Пропустить"}
FIELDS = {k: t for k, _, t, _ in genimg.COLOR_FIELDS}
PREVIEWS = threading.BoundedSemaphore(2)
LAST = None


def require(ok, message="Проверь параметры съёмки."):
    if not ok:
        raise gen.GenError(message)


def root():
    return Path(gen.gen_root()) / ".shoots"


def state_file(key):
    require(isinstance(key, str) and re.fullmatch("[0-9a-f]{16}", key), "Выбери съёмку.")
    return root() / key / "project.state"


def save(s):
    global LAST
    LAST = None
    path = state_file(s["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def load(key):
    global LAST
    if ACTIVE and ACTIVE["id"] == key:
        return ACTIVE
    path = state_file(key)
    try:
        tag = (path, path.stat().st_mtime_ns)
        if LAST and LAST[0] == tag:
            return LAST[1]
        s = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise gen.GenError("Не удалось открыть сохранённую съёмку.")
    if s["state"] == "running":
        s["state"] = "paused"
    LAST = (tag, s)
    return s


def recent():
    paths = sorted(root().glob("*/project.state"), key=lambda f: f.stat().st_mtime, reverse=True)
    result = []
    for path in paths:
        try:
            s = load(path.parent.name)
            result.append(dict(id=s["id"], folder=s["folder"], state=s["state"], count=len(s["items"])))
        except gen.GenError:
            continue
    return result


def view(s):
    data = {k: v for k, v in s.items() if k not in ("undo", "redo", "items", "queue")}
    data.update(undo=len(s["undo"]), redo=len(s["redo"]), total=len(s["queue"]))
    data["current"] = s["items"][s["queue"][s["done"]]]["name"] if s["done"] < len(s["queue"]) else ""
    data["items"] = [{k: v for k, v in it.items() if k not in ("signature", "digest", "stamp")}
                     for it in s["items"]]
    return data


def source(s, it):
    path = Path(s["folder"]) / it["name"]
    require(path.is_file() and not path.is_symlink(), "Оригинал недоступен. Верни его в исходную папку.")
    return path


def stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def read_image(path, side=0):
    with Image.open(path, formats=("JPEG", "PNG", "WEBP")) as im:
        if side:
            im.draft("RGB", (side, side))
            im.thumbnail((side, side))
        im = ImageOps.exif_transpose(im)
        if "A" in im.getbands() or "transparency" in im.info:
            rgba = im.convert("RGBA")
            im = Image.new("RGB", rgba.size, "white")
            im.paste(rgba, mask=rgba.getchannel("A"))
        return im.convert("RGB")


def inspect_frame(path):
    original = stamp(path)
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    try:
        from .photo_metrics import analyze_photo
    except ImportError:
        analyze_photo = None
    if analyze_photo:
        try:
            metrics = analyze_photo(path)
        except ValueError as exc:
            raise gen.GenError(str(exc)) from exc
        im = read_image(path, 128)
        require(original == stamp(path), "Фото изменилось во время анализа.")
        return dict(stamp=original, digest=digest, signature=list(im.resize((8, 8)).tobytes()),
                    detail=round(metrics["sharpness"], 3), metric="laplacian",
                    brightness=round(metrics["mean_luma"], 1), highlights=round(metrics["bright_fraction"], 4),
                    shadows=round(metrics["dark_fraction"], 4), size=[metrics["width"], metrics["height"]])
    im = read_image(path, 768)
    require(original == stamp(path), "Фото изменилось во время анализа.")
    gray = im.convert("L")
    hist = gray.histogram()
    count = gray.width * gray.height
    # Средняя разница с локально сглаженной копией, сравнивается только внутри серии.
    detail = ImageChops.difference(gray, gray.filter(ImageFilter.GaussianBlur(1.3)))
    return dict(stamp=original, digest=digest, signature=list(im.resize((8, 8)).tobytes()),
                detail=round(ImageStat.Stat(detail).mean[0], 3),
                brightness=round(ImageStat.Stat(gray).mean[0], 1),
                highlights=round(sum(hist[250:]) / count, 4), shadows=round(sum(hist[:6]) / count, 4))


def similar(a, b):
    x, y = a["signature"], b["signature"]
    return sum(abs(i - j) for i, j in zip(x, y)) / len(x) <= 23


def classify(items):
    groups, seen = [], {}
    for i, it in enumerate(items):
        if it.get("error"):
            continue
        first = seen.get(it["digest"])
        if first is not None:
            it["duplicate"] = first
            it["group"] = items[first]["group"]
        else:
            if not groups or not similar(it, items[groups[-1][0]]):
                groups.append([])
            it["group"] = len(groups)
            seen[it["digest"]] = i
        groups[it["group"] - 1].append(i)
    for group in groups:
        unique = [items[i] for i in group if "duplicate" not in items[i]]
        mid = statistics.median(it["brightness"] for it in unique)
        # Малые поправки по сцене. Сценический свет не выравниваем автоматически.
        exposure = max(-12, min(12, round((118 - mid) / 3))) if 48 < mid < 205 else 0
        for it in unique:
            risks = []
            if it["highlights"] > .12:
                risks.append("Светлые области без деталей")
            if it["shadows"] > .35:
                risks.append("Глубокие тени")
            if it["detail"] < (3 if it.get("metric") == "laplacian" else .45):
                risks.append("Мало деталей")
            it["risk"] = " · ".join(risks)
        same_scale = len({it.get("metric") for it in unique}) == 1
        best = max(unique, key=lambda x: (not x["risk"], x["detail"] if same_scale else 0))
        for i in group:
            it = items[i]
            if "duplicate" in it:
                mark, why = "alt", "Точная копия · " + items[it["duplicate"]]["name"]
            elif it["risk"] or not same_scale:
                mark, why = "check", it["risk"] or "Разные способы измерения резкости"
            elif it is best:
                mark, why = "keep", "Отдельный кадр" if len(unique) == 1 else "Больше деталей в серии"
            else:
                mark, why = "alt", "Похожий кадр"
            it.update(suggestion=mark, reason=why, suggested_color={"exposure": exposure, "contrast": 3})
            if not it.get("manual"):
                it["mark"] = mark
            it.setdefault("color", {})


def correct(values):
    require(isinstance(values, dict))
    out = {}
    for key, value in values.items():
        require(key in FIELDS)
        if FIELDS[key] == "bool":
            require(type(value) is bool)
        else:
            require(type(value) is int and (0 if FIELDS[key] == "range0" else -100) <= value <= 100)
        out[key] = value
    return out


def spots(values):
    """Координаты и радиус хранятся в долях кадра, без растровой маски."""
    require(isinstance(values, list) and len(values) <= 24, "Можно добавить до 24 областей.")
    for spot in values:
        require(isinstance(spot, dict) and set(spot) == {"x", "y", "radius", "light"})
        for key, low, high in (("x", 0, 1), ("y", 0, 1), ("radius", 1, 50), ("light", -100, 100)):
            require(type(spot[key]) in (int, float) and low <= spot[key] <= high)
    return values


def develop(im, it):
    result = genimg.color_apply(im, it.get("color"))
    for spot in it.get("spots") or []:
        r = max(1, round(min(im.size) * spot["radius"] / 100))
        x, y = round(im.width * spot["x"]), round(im.height * spot["y"])
        box = (max(0, x-r), max(0, y-r), min(im.width, x+r), min(im.height, y+r))
        ramp = Image.radial_gradient("L").point(lambda v: max(0, 255 - round(v * 1.42)))
        mask = ramp.resize((2*r, 2*r))
        mask = mask.crop((box[0]-x+r, box[1]-y+r, box[2]-x+r, box[3]-y+r))
        adjusted = ImageEnhance.Brightness(result.crop(box)).enhance(1 + spot["light"] / 100)
        result.paste(adjusted, box, mask)
    return result


def edit(s, body):
    require(s["state"] == "ready", "Заверши текущий проход.")
    mode = body.get("mode")
    if mode in ("undo", "redo"):
        stack = s[mode]
        require(stack, "История пуста.")
        changes = stack.pop()
    else:
        i = body.get("index")
        require(type(i) is int and 0 <= i < len(s["items"]))
        current = s["items"][i]
        require(not current.get("error"))
        scope = body.get("scope", "one")
        require(scope in ("one", "group", "selected"))
        changes = []
        for n, it in enumerate(s["items"]):
            if it.get("error") or (scope == "one" and i != n) or (scope == "group" and
                    it["group"] != current["group"]) or (scope == "selected" and it["mark"] != "keep"):
                continue
            if mode == "mark":
                require(scope == "one" and body.get("mark") in MARKS)
                delta = dict(mark=body["mark"], manual=True)
            elif mode == "suggest":
                delta = dict(color=it["suggested_color"])
            elif mode == "spots":
                require(scope == "one")
                delta = dict(spots=spots(body.get("spots")))
            else:
                require(mode == "color")
                delta = dict(color=correct(body.get("color")))
            changes.append([n, delta])
        require(changes, "Сначала отметь кадры для экспорта.")
        s["redo"].clear()
    reverse = []
    for n, delta in changes:
        it = s["items"][n]
        reverse.append([n, {k: it.get(k) for k in delta}])
        it.update(delta)
    target = s["redo" if mode == "undo" else "undo"]
    target.append(reverse)
    del target[:-40]
    s["revision"] += 1
    save(s)


def checked_path(s, it):
    path = source(s, it)
    require(stamp(path) == it["stamp"], "Исходник изменился. Открой папку как новую съёмку.")
    return path


def export_one(s, i):
    it = s["items"][i]
    path = checked_path(s, it)
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == it["digest"], "Исходник изменился.")
    im = develop(read_image(path), it)
    require(stamp(path) == it["stamp"], "Исходник изменился во время экспорта.")
    data = io.BytesIO()
    im.save(data, "JPEG", quality=95, subsampling=0)
    base = "%04d_%s" % (i + 1, path.stem[:90])
    for n in range(10000):
        dst = Path(s["output"]) / (base + ("_%d" % n if n else "") + ".jpg")
        try:
            with dst.open("xb") as f:
                f.write(data.getbuffer())
            return dst.name
        except FileExistsError:
            continue
    raise gen.GenError("Нет свободного имени для копии.")


def report(s):
    folder = Path(s["output"])
    for n in range(10000):
        path = folder / ("Отбор%s.csv" % ("-%d" % n if n else ""))
        try:
            file = path.open("x", encoding="utf-8-sig", newline="")
            break
        except FileExistsError:
            continue
    else:
        raise gen.GenError("Нет свободного имени отчёта.")
    with file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Файл", "Серия", "Совет", "Выбор", "Причина", "Детали", "Пересвет, %", "Правки", "Копия", "Ошибка"])
        for it in s["items"]:
            row = [it["name"], it.get("group"), MARKS.get(it.get("suggestion")), MARKS.get(it.get("mark")),
                   it.get("reason"), it.get("detail"), round(100 * it.get("highlights", 0), 2),
                   json.dumps({"color": it.get("color", {}), "spots": it.get("spots") or []}),
                   it.get("copy"), it.get("error") or it.get("export_error")]
            writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row])
    s["report"] = path.name


def worker(s):
    global ACTIVE
    started = time.monotonic()
    try:
        while s["done"] < len(s["queue"]) and not PAUSE.is_set():
            i = s["queue"][s["done"]]
            it = s["items"][i]
            scan = s["phase"] == "scan"
            try:
                result = inspect_frame(source(s, it)) if scan else dict(copy=export_one(s, i))
            except Exception as exc:
                result = {"error" if scan else "export_error": str(exc) if isinstance(exc, gen.GenError)
                          else "Проверь файл, доступ к папке и свободное место (%s)." % type(exc).__name__}
            with LOCK:
                it.update(result)
                s["done"] += 1
                if s["done"] % 20 == 0:
                    save(s)
        with LOCK:
            if s["done"] == len(s["queue"]):
                if s["phase"] == "scan":
                    classify(s["items"])
                else:
                    report(s)
                s["state"] = "ready"
            else:
                s["state"] = "paused"
    except Exception as exc:
        s.update(state="paused", message="Проход прерван. Проверь место и права записи. " + str(exc))
    finally:
        with LOCK:
            s["seconds"] = round(s["seconds"] + time.monotonic() - started, 2)
            try:
                save(s)
            finally:
                ACTIVE = None


def launch(s):
    global ACTIVE
    require(ACTIVE is None, "Уже идёт обработка другой съёмки.")
    s.update(state="running", message="")
    save(s)
    PAUSE.clear()
    ACTIVE = s
    threading.Thread(target=worker, args=(s,), daemon=True, name="shoot").start()


def create(folder):
    folder = str(folder or "").strip().strip('"')
    require(folder and Path(folder).is_dir(), "Выбери доступную папку с фотографиями.")
    path = Path(folder).resolve()
    names = sorted((p.name for p in path.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
                    and p.is_file() and not p.is_symlink()), key=genbatch._nat)
    require(names, "В папке нет JPEG, PNG или WebP. Подпапки не просматриваются.")
    return dict(id=uuid.uuid4().hex[:16], folder=str(path), items=[dict(name=n) for n in names],
                phase="scan", queue=list(range(len(names))), done=0, seconds=0, revision=0,
                undo=[], redo=[], state="paused", output="", report="")


def start_export(s, body):
    require(s["state"] == "ready")
    selected = [i for i, it in enumerate(s["items"]) if it.get("mark") == "keep" and not it.get("error")]
    require(selected, "Нет выбранных кадров.")
    if body.get("sample") and len(selected) > 3:
        selected = [selected[0], selected[len(selected) // 2], selected[-1]]
    base = Path(body["folder"]) if body.get("folder") else Path(gen.gen_root())
    require(base.is_dir(), "Папка экспорта недоступна.")
    out = base / ("Съёмка_" + time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6])
    out.mkdir()
    for it in s["items"]:
        it.pop("copy", None)
        it.pop("export_error", None)
    s.update(phase="export", queue=selected, done=0, seconds=0, output=str(out), report="", exported=s["revision"])


def retry(s, phase=None):
    require(s["state"] == "ready")
    phase = phase or s["phase"]
    require(phase in ("scan", "export"))
    if phase == "export":
        require(s.get("exported") == s["revision"], "Отбор изменился. Создай новый экспорт.")
    field = "error" if phase == "scan" else "export_error"
    queue = [i for i, it in enumerate(s["items"]) if it.get(field)]
    require(queue, "Нет ошибок для повтора.")
    for i in queue:
        s["items"][i].pop(field)
    if phase == "scan":
        s["revision"] += 1
    s.update(phase=phase, queue=queue, done=0, seconds=0)


def handle_post(h, path, body):
    act = path.rsplit("/", 1)[-1]
    require(isinstance(body, dict))
    with LOCK:
        try:
            s = create(body.get("folder")) if act == "scan" else load(body.get("id"))
            if s is not ACTIVE:
                s = copy.deepcopy(s)
            if act == "pause":
                require(s is ACTIVE, "Проход уже закончился.")
                PAUSE.set()
            elif act == "edit":
                require(body.get("revision") == s["revision"], "Съёмка изменилась. Открой её снова.")
                edit(s, body)
            elif act == "open":
                require(s["output"] and Path(s["output"]).is_dir(), "Папка недоступна.")
                if os.name == "nt":
                    os.startfile(s["output"])
            else:
                require(ACTIVE is None, "Сначала приостанови текущую обработку.")
                if act == "export":
                    require(body.get("revision") == s["revision"], "Отбор изменился. Открой съёмку снова.")
                    start_export(s, body)
                elif act == "retry":
                    retry(s, body.get("phase"))
                else:
                    require(act in ("scan", "resume") and s["state"] == "paused")
                launch(s)
            data = view(s)
        except OSError as exc:
            raise gen.GenError("Проверь доступ к папке и место на диске. " + str(exc))
    return h._json(data)


@functools.lru_cache(maxsize=256)
def thumb(src, version):
    """Миниатюры только в памяти. Размер и время файла входят в ключ."""
    buf = io.BytesIO()
    read_image(src, 200).save(buf, "JPEG", quality=86)
    return buf.getvalue()


def focus_tile(src, query):
    """Фрагмент без ресайза и метаданных. За краем снимка оставляем тёмное поле."""
    coords = []
    for axis in ("x", "y"):
        values = query.get(axis, [])
        require(len(values) == 1 and re.fullmatch(r"[0-9]{1,6}", values[0])
                and int(values[0]) <= 100000, "Выбери точку на снимке.")
        coords.append(int(values[0]))
    im = read_image(src)
    x, y = (round((dim - 1) * pos / 100000) for dim, pos in zip(im.size, coords))
    tile = Image.new("RGB", (768, 768), "#101014")
    tile.paste(im, (384 - x, 384 - y))
    buf = io.BytesIO()
    tile.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def handle_get(h, path, parsed):
    q = urllib.parse.parse_qs(parsed.query)
    act = path.rsplit("/", 1)[-1]
    with LOCK:
        if act == "list":
            return h._json(dict(projects=recent()))
        s = load(q.get("id", [""])[0])
        if act == "view":
            return h._json(view(s))
        index = q.get("index", [""])[0]
        require(act in ("thumb", "preview", "original", "focus") and index.isdecimal() and int(index) < len(s["items"]))
        it = s["items"][int(index)]
        require(not it.get("error") and "stamp" in it)
        src = checked_path(s, it)
        adjustments = dict(color=it.get("color"), spots=it.get("spots"))
    with PREVIEWS:
        if act == "focus":
            data = focus_tile(src, q)
        elif act == "thumb":
            data = thumb(src, tuple(it["stamp"]))
        else:
            im = read_image(src, 1600)
            if act == "preview":
                im = develop(im, adjustments)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=90)
            data = buf.getvalue()
    try:
        return h._send(200, data, "image/png" if act == "focus" else "image/jpeg")
    except ConnectionError:
        # При быстром перелистывании браузер отменяет незаконченные превью.
        return None
