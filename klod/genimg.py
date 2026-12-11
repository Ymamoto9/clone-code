# -*- coding: utf-8 -*-
"""Работа с картинками для режима «Генерация» (Pillow, без нейросетей):
подготовка фото, цветокоррекция и лёгкая ретушь, коллажи (выпускной альбом и не только).

Все функции чистые: файл -> файл/изображение, ничего не знают о ComfyUI."""
import math
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
FONTS = {
    "segoe":    ("Segoe UI Bold — современный", "segoeuib.ttf"),
    "georgia":  ("Georgia Bold — классика", "georgiab.ttf"),
    "print":    ("Segoe Print — рукописный", "segoeprb.ttf"),
    "script":   ("Segoe Script — праздничный", "segoescb.ttf"),
    "gabriola": ("Gabriola — изящный", "Gabriola.ttf"),
    "comic":    ("Comic Sans Bold — детский", "comicbd.ttf"),
}

PAGE = {
    "a4l": ("A4 альбомная — для печати", 2339, 1654),
    "a4p": ("A4 портретная — для печати", 1654, 2339),
    "sq":  ("Квадрат — соцсети / печать 30×30", 2400, 2400),
    "w16": ("Широкий — экран или телевизор 16:9", 2560, 1440),
}
STYLES = {
    "watercolor": ("Акварель · шарики", "#fff6ec", "#fbd9c9", "balloons", "light"),
    "gold":       ("Золото · звёзды", "#22325e", "#0d1529", "stars", "dark"),
    "mint":       ("Мятная свежесть", "#f0faf5", "#cfeee0", "confetti", "light"),
    "rose":       ("Нежный розовый", "#fff1f6", "#ffd3e3", "hearts", "light"),
    "ai":         ("Фон нарисует нейросеть", "#ffffff", "#f3efe9", "none", "light"),
}
LAYOUTS = {
    "auto":     "Автоматически (по числу фото)",
    "grid":     "Ровная сетка — как в журнале",
    "polaroid": "Полароиды вразброс — по-домашнему",
    "hero":     "Один герой + остальные (первое фото — главное)",
}
MAX_PHOTOS = 8


def load(path):
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def probe(path):
    """(w, h) или ValueError с понятным текстом — проверка загруженного файла."""
    try:
        with Image.open(path) as im:
            return im.size
    except Exception:
        raise ValueError("Это не картинка (нужен JPG, PNG или WEBP)")


def limit(im, max_mp):
    """Уменьшить, если больше max_mp мегапикселей (сохраняя пропорции)."""
    w, h = im.size
    mp = w * h / 1e6
    if mp <= max_mp:
        return im
    k = math.sqrt(max_mp / mp)
    return im.resize((max(8, int(w * k)), max(8, int(h * k))), Image.LANCZOS)


def fit_cover(im, w, h, anchor_y=0.3):
    """Обрезать под пропорции w:h «с покрытием» (как обложка), без искажений.
    anchor_y — где взять лишнее по вертикали: 0 = верх, 0.5 = центр (для портретов берём выше центра — лицо)."""
    sw, sh = im.size
    scale = max(w / sw, h / sh)
    nw, nh = max(w, int(round(sw * scale))), max(h, int(round(sh * scale)))
    im2 = im.resize((nw, nh), Image.LANCZOS) if (nw, nh) != (sw, sh) else im
    left = (nw - w) // 2
    top = int((nh - h) * anchor_y)
    return im2.crop((left, top, left + w, top + h))


def video_frame(src, dst, w=560, h=720):
    """Стартовый кадр для Wan i2v: ровно w×h (пропорция ролика), без искажений."""
    fit_cover(load(src), w, h, anchor_y=0.3).save(dst, "PNG")
    return dst


# ---------- цветокоррекция и лёгкая ретушь ----------

def _auto_white_balance(im):
    """Серый мир: средние R/G/B выравниваются (убирает желтизну ламп и синеву окна)."""
    mr, mg, mb = ImageStat.Stat(im).mean
    m = (mr + mg + mb) / 3.0
    gains = [max(0.8, min(1.25, m / x)) if x > 1 else 1.0 for x in (mr, mg, mb)]
    return Image.merge("RGB", [ch.point(lambda v, k=g: min(255, int(v * k))) for ch, g in zip(im.split(), gains)])


def skin_smooth(im, strength=0.6):
    """Мягкая ретушь кожи: сглаживаем только участки телесного цвета, глаза/волосы не трогаем."""
    ycbcr = im.convert("YCbCr")
    cb = ycbcr.getchannel(1).point(lambda v: 255 if 77 <= v <= 127 else 0)
    cr = ycbcr.getchannel(2).point(lambda v: 255 if 133 <= v <= 173 else 0)
    mask = ImageChops.multiply(cb, cr).filter(ImageFilter.GaussianBlur(max(4, im.size[0] // 200)))
    smooth = im.filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.GaussianBlur(max(1.5, im.size[0] / 700)))
    blend = Image.blend(im, smooth, 0.6)
    if strength < 1:
        mask = mask.point(lambda v: int(v * strength))
    return Image.composite(blend, im, mask)


def _vignette(im, k):
    import numpy as np
    w, h = im.size
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = w / 2.0, h / 2.0
    d = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2) / math.sqrt(2)
    v = 1 - k * np.clip((d - 0.45) / 0.55, 0, 1) ** 1.6
    arr = np.asarray(im).astype(np.float32) * v[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype("uint8"))


COLOR_FIELDS = [
    ("auto", "Авто-баланс белого и яркости", "bool", "Убирает желтизну/синеву и вытягивает свет — как «авто» у фотографа"),
    ("exposure", "Экспозиция (светлее / темнее)", "range", "Общая яркость снимка"),
    ("contrast", "Контраст", "range", "Разница между светлым и тёмным: больше — сочнее, меньше — мягче"),
    ("saturation", "Насыщенность цвета", "range", "Яркость красок: больше — сочные цвета, −100 — чёрно-белое"),
    ("warmth", "Температура (синий ↔ жёлтый)", "range", "Отрицательные — холодный синий, положительные — тёплый закатный"),
    ("tint", "Оттенок (зелёный ↔ пурпурный)", "range", "Убирает зелёный или пурпурный отлив кожи и освещения"),
    ("highlights", "Света", "range", "Восстановление или усиление светлых участков"),
    ("shadows", "Тени", "range", "Проявление или затемнение тёмных участков"),
    ("whites", "Белая точка", "range", "Уровень самых светлых деталей"),
    ("blacks", "Чёрная точка", "range", "Глубина теней без изменения общей экспозиции"),
    ("clarity", "Чёткость", "range0", "Локальный контраст и микродетали"),
    ("dehaze", "Устранение дымки", "range0", "Убирает молочную пелену, усиливает глубину"),
    ("sharpen", "Резкость", "range0", "Подчёркивает детали (много — шум и «песок»)"),
    ("vignette", "Виньетка", "range0", "Затемнение по краям — внимание к центру"),
    ("skin", "Ретушь кожи", "bool", "Мягко разглаживает кожу, не трогая глаза и волосы"),
    ("bw", "Чёрно-белое", "bool", "Снимок становится монохромным"),
]

COLOR_PRESETS = [
    ("", "Без обработки", {k: 0 for k in ("exposure", "contrast", "saturation", "warmth", "sharpen", "vignette")} | {"auto": False, "skin": False, "bw": False}),
    ("auto", "✨ Авто", {"auto": True, "exposure": 0, "contrast": 6, "saturation": 6, "warmth": 0, "sharpen": 25, "vignette": 0, "skin": False, "bw": False}),
    ("warm", "🕯 Тёплый вечер", {"auto": True, "exposure": 2, "contrast": 8, "saturation": 8, "warmth": 22, "sharpen": 20, "vignette": 15, "skin": False, "bw": False}),
    ("cold", "❄️ Холодный cinematic", {"auto": True, "exposure": -2, "contrast": 12, "saturation": -12, "warmth": -18, "sharpen": 20, "vignette": 25, "skin": False, "bw": False}),
    ("soft", "🌸 Нежный", {"auto": True, "exposure": 4, "contrast": -6, "saturation": 4, "warmth": 8, "sharpen": 12, "vignette": 0, "skin": True, "bw": False}),
    ("bw", "🖤 Ч/Б кино", {"auto": True, "exposure": 0, "contrast": 14, "saturation": 0, "warmth": 0, "sharpen": 18, "vignette": 28, "skin": False, "bw": True}),
    ("retouch", "😄 Ретушь кожи", {"auto": True, "exposure": 1, "contrast": 4, "saturation": 2, "warmth": 3, "sharpen": 10, "vignette": 0, "skin": True, "bw": False}),
]


def _tone(im, a):
    keys = ("highlights", "shadows", "whites", "blacks")
    if not any(float(a.get(k) or 0) for k in keys):
        return im
    import numpy as np
    arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    lum = arr[..., 0] * 0.2126 + arr[..., 1] * 0.7152 + arr[..., 2] * 0.0722
    hi = float(a.get("highlights") or 0) / 100.0
    sh = float(a.get("shadows") or 0) / 100.0
    wh = float(a.get("whites") or 0) / 100.0
    bl = float(a.get("blacks") or 0) / 100.0
    delta = hi * 0.35 * lum ** 2 + sh * 0.35 * (1 - lum) ** 2
    delta += wh * 0.25 * np.clip((lum - 0.55) / 0.45, 0, 1)
    delta -= bl * 0.25 * np.clip((0.55 - lum) / 0.55, 0, 1)
    arr = np.clip(arr + delta[..., None], 0, 1)
    return Image.fromarray((arr * 255).astype("uint8"), "RGB")


def color_apply(im, a):
    """Применить настройки из «Лаборатории цвета» (словарь с ключами из COLOR_FIELDS)."""
    a = a or {}
    im = im.convert("RGB")
    if a.get("bw"):
        im = ImageOps.grayscale(im)
        g = im
        im = Image.merge("RGB", (g, g, g))
    else:
        if a.get("auto"):
            im = _auto_white_balance(im)
            im = ImageOps.autocontrast(im, cutoff=0.4)
        w = max(-100, min(100, float(a.get("warmth") or 0))) / 100.0
        if abs(w) > 0.01:
            r, g, b = im.split()
            if w > 0:
                r = r.point(lambda v: int(255 * (v / 255.0) ** (1 - 0.28 * w)))
                b = b.point(lambda v: int(255 * (v / 255.0) ** (1 + 0.28 * w)))
            else:
                b = b.point(lambda v: int(255 * (v / 255.0) ** (1 - 0.28 * -w)))
                r = r.point(lambda v: int(255 * (v / 255.0) ** (1 + 0.28 * -w)))
            im = Image.merge("RGB", (r, g, b))
        tint = max(-100, min(100, float(a.get("tint") or 0))) / 100.0
        if abs(tint) > 0.01:
            r, g, b = im.split()
            g = g.point(lambda v: int(255 * (v / 255.0) ** (1 + 0.35 * tint)))
            im = Image.merge("RGB", (r, g, b))
        im = _tone(im, a)
        sat = max(-100, min(100, float(a.get("saturation") or 0)))
        if sat:
            im = ImageEnhance.Color(im).enhance(max(0.0, 1 + sat / 100.0))
    exp = max(-100, min(100, float(a.get("exposure") or 0)))
    if exp:
        im = ImageEnhance.Brightness(im).enhance(max(0.2, 1 + exp / 100.0 * 0.8))
    con = max(-100, min(100, float(a.get("contrast") or 0)))
    if con:
        im = ImageEnhance.Contrast(im).enhance(max(0.2, 1 + con / 100.0 * 0.8))
    dh = max(0, min(100, int(a.get("dehaze") or 0)))
    if dh:
        clear = ImageOps.autocontrast(im, cutoff=0.8)
        clear = ImageEnhance.Color(clear).enhance(1.08)
        im = Image.blend(im, clear, dh / 100.0 * 0.75)
    if a.get("skin"):
        im = skin_smooth(im, 0.6)
    cl = max(0, min(100, int(a.get("clarity") or 0)))
    if cl:
        blurred = im.filter(ImageFilter.GaussianBlur(8))
        detail = ImageChops.add(im, ImageChops.subtract(im, blurred, scale=1, offset=128), scale=1, offset=-128)
        im = Image.blend(im, detail, cl / 100.0 * 0.55)
    sh = max(0, min(100, int(a.get("sharpen") or 0)))
    if sh:
        im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=int(sh * 2.2), threshold=3))
    vg = max(0, min(100, int(a.get("vignette") or 0)))
    if vg:
        im = _vignette(im, vg / 100.0)
    return im


def colorize(src, dst, a):
    im = limit(load(src), 12)                 # до 12 Мп — быстрее, для печати хватит
    color_apply(im, a).save(dst, "PNG")
    return dst


def transform_apply(im, spec):
    s = spec or {}
    try:
        angle = max(-180, min(180, float(s.get("rotate") or 0)))
    except (TypeError, ValueError):
        angle = 0
    if angle:
        im = im.rotate(-angle, resample=Image.BICUBIC, expand=True)
    if s.get("flipx"):
        im = ImageOps.mirror(im)
    if s.get("flipy"):
        im = ImageOps.flip(im)
    try:
        crop = max(0, min(40, float(s.get("crop") or 0))) / 100.0
    except (TypeError, ValueError):
        crop = 0
    if crop:
        w, h = im.size
        dx, dy = int(w * crop / 2), int(h * crop / 2)
        im = im.crop((dx, dy, w - dx, h - dy))
    return im


def restore_edit(original, generated, mask=None, keep=15):
    """Вернуть исходное разрешение и бережно смешать правку без ореолов и смены всего кадра."""
    orig = load(original) if isinstance(original, (str, os.PathLike)) else original.convert("RGB")
    gen = load(generated) if isinstance(generated, (str, os.PathLike)) else generated.convert("RGB")
    big = gen.resize(orig.size, Image.LANCZOS) if gen.size != orig.size else gen
    if mask is not None:
        m = mask.convert("L").resize(orig.size, Image.LANCZOS)
        m = m.filter(ImageFilter.MedianFilter(3))
        m = m.filter(ImageFilter.GaussianBlur(max(1.5, min(10.0, orig.size[0] / 450.0))))
        big = _match_edge_color(orig, big, m)
    else:
        small = orig.resize(gen.size, Image.LANCZOS) if orig.size != gen.size else orig
        import numpy as np
        delta = np.abs(np.asarray(gen, dtype=np.int16) - np.asarray(small, dtype=np.int16)).max(axis=2)
        threshold = max(8, min(35, int(keep or 15)))
        m = Image.fromarray(np.clip((delta - threshold) * 12, 0, 255).astype("uint8"), "L")
        m = m.filter(ImageFilter.MedianFilter(5))
        m = m.filter(ImageFilter.GaussianBlur(max(1.5, gen.size[0] / 500.0))).resize(orig.size, Image.BILINEAR)
    return Image.composite(big, orig, m)


def _match_edge_color(orig, gen, mask):
    """Нейтрализовать цветовой шов по внешнему кольцу маски, не трогая текстуру объекта."""
    try:
        import numpy as np
        core = mask.point(lambda v: 255 if v > 180 else 0)
        ring = ImageChops.subtract(core.filter(ImageFilter.MaxFilter(31)), core)
        select = (np.asarray(ring, dtype=np.uint8) > 80) & (np.asarray(mask, dtype=np.uint8) < 40)
        if int(select.sum()) < 80:
            return gen
        a = np.asarray(orig, dtype=np.float32)
        b = np.asarray(gen, dtype=np.float32)
        shift = np.clip(a[select].mean(axis=0) - b[select].mean(axis=0), -18, 18)
        return Image.fromarray(np.clip(b + shift.reshape(1, 1, 3), 0, 255).astype("uint8"), "RGB")
    except Exception:
        return gen


def heal_region(original, mask):
    """Content-aware healing для небольших дефектов: донорская текстура из соседней области."""
    orig = load(original) if isinstance(original, (str, os.PathLike)) else original.convert("RGB")
    m = mask.convert("L").resize(orig.size, Image.LANCZOS)
    import numpy as np
    binary = np.asarray(m, dtype=np.uint8) > 100
    ys, xs = np.nonzero(binary)
    if not len(xs):
        return orig
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    bw, bh = x1 - x0, y1 - y0
    if len(xs) > orig.size[0] * orig.size[1] * 0.02 or max(bw, bh) > min(orig.size) * 0.15:
        raise ValueError("Для волшебной кисти выдели меньшую область; большую лучше изменить нейросетью.")
    core = Image.fromarray((binary * 255).astype("uint8"), "L")
    pad = max(5, min(24, max(bw, bh) // 8))
    ring_im = ImageChops.subtract(core.filter(ImageFilter.MaxFilter(pad * 2 + 1)), core)
    ring = np.asarray(ring_im, dtype=np.uint8) > 40
    ry, rx = np.nonzero(ring)
    arr = np.asarray(orig, dtype=np.float32)
    crop = arr[y0:y1, x0:x1].copy()
    unknown = binary[y0:y1, x0:x1].copy()
    for _ in range(max(bw, bh) * 2 + 2):
        if not unknown.any():
            break
        sums = np.zeros_like(crop)
        count = np.zeros(unknown.shape, dtype=np.float32)
        known = ~unknown
        for dy, dx, weight in ((0, -1, 1.0), (0, 1, 1.0), (-1, 0, 1.0), (1, 0, 1.0),
                               (-1, -1, 0.7), (-1, 1, 0.7), (1, -1, 0.7), (1, 1, 0.7)):
            near = np.roll(known, (dy, dx), axis=(0, 1))
            values = np.roll(crop, (dy, dx), axis=(0, 1))
            if dy == 1:
                near[0, :] = False
            elif dy == -1:
                near[-1, :] = False
            if dx == 1:
                near[:, 0] = False
            elif dx == -1:
                near[:, -1] = False
            take = unknown & near
            sums[take] += values[take] * weight
            count[take] += weight
        edge = unknown & (count > 0)
        if not edge.any():
            break
        crop[edge] = sums[edge] / count[edge, None]
        unknown[edge] = False
    residual = arr - np.asarray(orig.filter(ImageFilter.GaussianBlur(2.2)), dtype=np.float32)
    samples = residual[ry, rx]
    rng = np.random.default_rng(42)
    sh, sw = max(2, (bh + 1) // 2), max(2, (bw + 1) // 2)
    noise = samples[rng.integers(0, len(samples), size=(sh, sw, 1))]
    channels = []
    for c in range(3):
        ch = Image.fromarray(noise[:, :, 0, c].astype(np.float32), "F").resize((bw, bh), Image.BILINEAR)
        values = np.asarray(ch, dtype=np.float32).copy()
        desired = float(samples[:, c].std())
        current = float(values.std())
        if current > 0.05 and desired > 0.05:
            values *= min(1.5, max(0.5, desired / current))
        channels.append(values)
    texture = np.stack(channels, axis=2)
    crop = np.clip(crop + texture * 0.75, 0, 255)
    healed = arr.copy()
    healed[y0:y1, x0:x1] = crop
    donor = Image.fromarray(healed.astype("uint8"), "RGB")
    feather = m.filter(ImageFilter.GaussianBlur(max(1.0, min(2.5, max(bw, bh) / 45.0))))
    return Image.composite(donor, orig, feather)


# ---------- коллаж ----------

def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _font(key, size):
    name = FONTS.get(key, FONTS["segoe"])[1]
    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, name), max(8, int(size)))
    except Exception:
        return ImageFont.load_default()


def _gradient(w, h, top, bottom):
    g = Image.new("RGB", (1, 256))
    t, b = _hex(top), _hex(bottom)
    g.putdata([tuple(int(t[i] + (b[i] - t[i]) * y / 255.0) for i in range(3)) for y in range(256)])
    return g.resize((w, h), Image.BILINEAR)


def _star(dr, x, y, s, col):
    pts = []
    for i in range(10):
        r = s if i % 2 == 0 else s * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((x + r * math.cos(a), y + r * math.sin(a)))
    dr.polygon(pts, fill=col)


def _balloon(dr, x, y, s, col):
    dr.ellipse([x - s, y - s * 1.15, x + s, y + s * 1.15], fill=col)
    dr.polygon([(x, y + s * 1.15), (x - s * 0.18, y + s * 1.5), (x + s * 0.18, y + s * 1.5)], fill=col)
    dr.arc([x - s * 0.6, y + s * 1.5, x + s * 0.6, y + s * 3.2], 20, 160, fill=(120, 100, 110), width=max(1, int(s * 0.05)))


def _heart(dr, x, y, s, col):
    pts = []
    for i in range(60):
        t = 2 * math.pi * i / 60
        hx = 16 * math.sin(t) ** 3
        hy = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((x + hx * s / 16, y - hy * s / 16))
    dr.polygon(pts, fill=col)


PALETTES = {
    "watercolor": ["#f6b3c6", "#f8d48a", "#a6d9c8", "#c7b6e8", "#f5a07e", "#fff2b3"],
    "gold": ["#f6d365", "#f2c14e", "#ffe9a8", "#e8b84a"],
    "mint": ["#7fd3b0", "#f7a8c4", "#8fd0f2", "#ffe28a", "#b9e6d6"],
    "rose": ["#ff8fb3", "#ffc2d6", "#ff6f91", "#ffd9e8"],
    "ai": [],
}


def background(w, h, style="watercolor", bg_image=None):
    """Фон страницы: градиент + узор, либо картинка от нейросети (bg_image — путь)."""
    name, top, bottom, deco, _mode = STYLES.get(style, STYLES["watercolor"])
    if bg_image and os.path.isfile(bg_image):
        page = fit_cover(load(bg_image), w, h, 0.5)
        # смягчаем, чтобы фото и текст читались поверх
        veil = Image.new("RGB", (w, h), _hex("#ffffff") if _mode == "light" else _hex("#0d1529"))
        page = Image.blend(page, veil, 0.18)
    else:
        page = _gradient(w, h, top, bottom)
    if deco == "none":
        return page
    dr = ImageDraw.Draw(page, "RGBA")
    rnd = random.Random(11)
    pal = PALETTES.get(style, PALETTES["watercolor"])
    n = max(12, int(w * h / 55000))
    for _ in range(n):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        s = rnd.uniform(0.004, 0.011) * w
        col = rnd.choice(pal)
        if deco == "balloons":
            _balloon(dr, x, y, s, col)
        elif deco == "stars":
            _star(dr, x, y, s * 0.8, col)
        elif deco == "hearts":
            _heart(dr, x, y, s, col)
        else:  # confetti — кружочки и палочки
            if rnd.random() < 0.5:
                dr.ellipse([x, y, x + s, y + s * 0.7], fill=col)
            else:
                dr.line([(x, y), (x + s, y + s * 0.4)], fill=col, width=max(2, int(s * 0.35)))
    if style == "gold":
        inset = int(w * 0.018)
        dr.rectangle([inset, inset, w - inset - 1, h - inset - 1], outline="#e8b84a", width=max(3, w // 700))
    return page


def _cells(n, layout, box):
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    pad = int(W * 0.014)
    cells = []
    if layout == "hero" and n >= 2:
        hero_w = int(W * 0.55) - pad // 2
        cells.append((x0, y0, x0 + hero_w, y1))
        rest = n - 1
        rcols = 2
        rrows = math.ceil(rest / rcols)
        rx0 = x0 + hero_w + pad
        cw = (x1 - rx0 - (rcols - 1) * pad) // rcols
        ch = (H - (rrows - 1) * pad) // rrows
        for i in range(rest):
            cx = rx0 + (i % rcols) * (cw + pad)
            cy = y0 + (i // rcols) * (ch + pad)
            cells.append((cx, cy, cx + cw, cy + ch))
        return cells
    cols = 1 if n == 1 else (2 if n <= 4 else (3 if n <= 6 else 4))
    rows = math.ceil(n / cols)
    cw = (W - (cols - 1) * pad) // cols
    ch = (H - (rows - 1) * pad) // rows
    # сетку центрируем (при n=3 в 2 колонках остаётся пустая ячейка — не сдвигаем)
    for i in range(n):
        cx = x0 + (i % cols) * (cw + pad)
        cy = y0 + (i // cols) * (ch + pad)
        cells.append((cx, cy, cx + cw, cy + ch))
    return cells


def _place_photo(page, path, cell, rot=0.0, polaroid=False, radius_px=0):
    x0, y0, x1, y1 = cell
    cw, ch = x1 - x0, y1 - y0
    W = page.size[0]
    frame = max(10, int(W * (0.016 if not polaroid else 0.02)))
    margin = int(W * 0.02) + 20
    lw, lh = cw + 2 * margin, ch + 2 * margin
    layer = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [margin + 4, margin + 10, margin + cw + 4, margin + ch + 10], radius=radius_px, fill=(0, 0, 0, 110))
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(6, W // 220)))
    layer = Image.alpha_composite(layer, shadow)
    card = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle(
        [margin, margin, margin + cw, margin + ch], radius=radius_px, fill=(253, 252, 250, 255))
    layer = Image.alpha_composite(layer, card)
    inner_h = ch - 2 * frame - (int(frame * 1.3) if polaroid else 0)
    photo = fit_cover(load(path), cw - 2 * frame, max(10, inner_h), 0.3).convert("RGBA")
    if radius_px:
        mask = Image.new("L", photo.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, photo.size[0] - 1, photo.size[1] - 1], radius=max(1, radius_px - 2), fill=255)
        photo.putalpha(mask)
    layer.paste(photo, (margin + frame, margin + frame), photo)
    if rot:
        layer = layer.rotate(rot, resample=Image.BICUBIC, expand=False)
    page.alpha_composite(layer, (x0 - margin, y0 - margin))


def collage(photos, out_path, layout="auto", style="watercolor", title="", subtitle="",
            fmt="a4l", font="segoe", bg_image=None):
    """Собрать коллаж: страница PAGE[fmt], фон STYLES[style] (или bg_image), фото в макете, надписи.
    photos — список путей (1..MAX_PHOTOS), порядок = порядок на странице."""
    n = max(1, min(MAX_PHOTOS, len(photos)))
    photos = photos[:n]
    _, W, H = PAGE.get(fmt, PAGE["a4l"])
    mode = STYLES.get(style, STYLES["watercolor"])[4]
    page = background(W, H, style, bg_image).convert("RGBA")
    has_text = bool((title or "").strip() or (subtitle or "").strip())
    band = int(W * 0.205) if has_text else int(W * 0.05)
    side = int(W * 0.04)
    bottom = int(H * 0.04)
    box = (side, band, W - side, H - bottom)
    if layout == "auto":
        layout = "hero" if n == 3 else ("polaroid" if n >= 5 or n == 1 else "grid")
    cells = _cells(n, layout, box)
    rnd = random.Random(5)
    for path, cell in zip(photos, cells):
        rot = rnd.uniform(-4.5, 4.5) if layout == "polaroid" else 0.0
        _place_photo(page, path, cell, rot=rot, polaroid=(layout == "polaroid"),
                     radius_px=0 if layout == "polaroid" else int(W * 0.006))
    # ---- надписи ----
    dr = ImageDraw.Draw(page)
    fg = "#f6d365" if mode == "dark" else "#4a3a52"
    fg2 = "#fff3d6" if mode == "dark" else "#7a6a86"
    if has_text:
        ty = int(W * 0.045)
        if title.strip():
            f1 = _font(font, W / 15)
            tw = dr.textlength(title, font=f1)
            if tw > W * 0.9:                      # длинное имя — уменьшаем, чтобы влезло
                f1 = _font(font, W / 15 * W * 0.9 / tw)
            dr.text((W / 2, ty), title.strip(), font=f1, fill=fg, anchor="ma")
        if subtitle.strip():
            f2 = _font(font, W / 34)
            tw = dr.textlength(subtitle, font=f2)
            if tw > W * 0.9:
                f2 = _font(font, W / 34 * W * 0.9 / tw)
            sy = ty + int(W / 15 * 1.3) if title.strip() else ty + int(W * 0.02)
            dr.text((W / 2, sy), subtitle.strip(), font=f2, fill=fg2, anchor="ma")
    page = page.convert("RGB")
    # 200 dpi — чтобы программа печати/фотолабория поняла физический размер A4
    try:
        page.save(out_path, "PNG", dpi=(200, 200))
    except Exception:
        page.save(out_path, "PNG")
    return out_path, (W, H)
