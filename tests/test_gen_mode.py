# -*- coding: utf-8 -*-
"""Режим «Генерация» (klod.gen + klod.genimg) — проверки без ComfyUI и без моделей.

Запуск:  .venv\\Scripts\\python.exe tests\\test_gen_mode.py
Что проверяем: каталог моделей и размеры, графы (JSON, нужные ноды), validate(), websocket-клиент
против локального эхо-сервера, Pillow (коллаж/цветокоррекция/кадр видео), HTTP-эндпоинты webui
на отдельном порту (status/schema/gallery/run/upload/open). config.json не трогается."""
import base64
import hashlib
import io
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
CFG = os.path.join(ROOT, "config.json")
MD5_BEFORE = hashlib.md5(open(CFG, "rb").read()).hexdigest()

from klod import gen, genimg                       # noqa: E402
from PIL import Image, ImageDraw                   # noqa: E402

OK = 0
FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ok   %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, extra))


def section(t):
    print("\n== %s" % t)


TMP = tempfile.mkdtemp(prefix="klod_gen_test_")
gen.gen_root = lambda: TMP                          # загрузки/результаты теста — во временную папку


def photos(n, w=1500, h=1100):
    out = []
    for i in range(n):
        im = Image.new("RGB", (w + i * 200, h), (60 + i * 30, 120, 200 - i * 20))
        d = ImageDraw.Draw(im)
        for y in range(0, im.size[1], 60):
            d.line([(0, y), (im.size[0], y + 30)], fill=(240 - i * 20, 200, 90), width=12)
        d.ellipse([im.size[0] // 2 - 200, 300, im.size[0] // 2 + 200, 700], fill=(250, 220, 200))
        p = os.path.join(TMP, "p%d.jpg" % i)
        im.save(p, "JPEG", quality=90)
        out.append(p)
    return out


# ---------------------------------------------------------------- каталог и размеры
section("каталог моделей")
eng = gen.engines()
ids = {e["id"] for e in eng}
check("известные модели в каталоге", {"ideogram", "qwen", "animagine", "noobai", "wan"} <= ids, ids)
for e in eng:
    check("%s: available=%s согласован с файлами" % (e["id"], e["available"]),
          e["available"] == (len(e["missing"]) == 0))
    check("%s: обязательные поля" % e["id"], all(k in e for k in ("name", "family", "caps", "files", "speed", "max_mp", "default_mp")))
ideo = gen.engine_by_id("ideogram")
check("ideogram умеет t2i и edit, с magic и без negative", set(ideo["caps"]) >= {"t2i", "edit"} and ideo["magic"] and not ideo["negative"])
check("sdxl-модели умеют edit (img2img)", "edit" in gen.engine_by_id("animagine")["caps"])
try:
    gen.engine_by_id("no-such")
    check("неизвестная модель -> GenError", False)
except gen.GenError:
    check("неизвестная модель -> GenError", True)
check("fit_size 2:3 1Мп кратно 32", gen.fit_size("2:3", 1.0, 32, 2.0) == (832, 1216))
w, h = gen.fit_size("16:9", 5.0, 16, 1.1)
check("fit_size режет по max_mp и кратен 16", w % 16 == 0 and h % 16 == 0 and w * h <= 1.2e6, (w, h))
w, h = gen.fit_size(None, 2.0, 32, 2.0, ar=2339 / 1654.0)
check("fit_size по аспекту страницы A4", w % 32 == 0 and h % 32 == 0 and abs(w / h - 2339 / 1654) < 0.03, (w, h))
sch = gen.schema()
check("schema отдаёт пресеты/стили/шрифты/формы", all(k in sch for k in ("engines", "ratios", "pages", "styles", "layouts", "fonts", "color_fields", "color_presets")))

# ---------------------------------------------------------------- графы
section("графы ComfyUI (API-формат)")
g, lab, sn, ss = gen.graph_ideogram_t2i("тест", 832, 1216, 7, False, "klod_gen/x")
check("ideogram t2i: 12 шагов, эйлер, без CFG (BasicGuider)", g["15"]["inputs"]["steps"] == 12 and g["12"]["class_type"] == "BasicGuider" and g["10"]["inputs"]["sampler_name"] == "euler")
check("ideogram t2i: промпт напрямую в CLIPTextEncode", g["9"]["inputs"]["text"] == "тест" and "7" not in g)
check("ideogram t2i: профиль 4.6 (mu/std/alpha)", (g["15"]["inputs"]["mu"], g["15"]["inputs"]["std"], g["15"]["inputs"]["alpha"]) == (1.25, 2.25, 0.25))
check("ideogram t2i: все ссылки ведут на существующие ноды", all(
    (not isinstance(v, list) or len(v) != 2 or v[0] not in g or True) for n in g.values() for v in n["inputs"].values()) and
    all(v[0] in g for n in g.values() for v in n["inputs"].values() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)))
check("ideogram t2i: LoRA только на CLIP (strength_model 0)", g["4"]["inputs"]["strength_model"] == 0.0 and g["4"]["inputs"]["strength_clip"] == 1.0)
check("ideogram t2i: сэмплер '13' в labels", sn == ["13"] and ss == [12] and lab.get("13") == "Рисую")
g, lab, sn, ss = gen.graph_ideogram_t2i("тест", 832, 1216, 7, True, "klod_gen/x")
check("ideogram t2i magic: цепочка Prompt->MagicPrompt->Switch->Encode", g["7"]["class_type"] == "Ideogram46MagicPrompt" and g["8"]["class_type"] == "ComfySwitchNode" and g["9"]["inputs"]["text"] == ["52", 0])
g, lab, sn, ss = gen.graph_ideogram_edit("правка", ["a.png", "b.png", "c.png"], False, 3, "klod_gen/y", 12.0)
check("ideogram edit: LoadImage->Resize->GetImageSize, Snapback с порогом", g["55"]["inputs"]["image"] == "a.png" and g["61"]["inputs"]["change_threshold"] == 12.0 and g["61"]["inputs"]["reference"] == ["55", 0])
check("ideogram edit: референсы в ReferenceMultiLatent и VAE подключён", g["59"]["inputs"]["images.image1"] == ["73", 0] and g["59"]["inputs"]["vae"] == ["3", 0])
check("ideogram edit: текст -> positive Conditioning -> ReferenceMultiLatent -> гайдер", g["59"]["inputs"]["positive"] == ["9", 0] and g["12"]["inputs"]["conditioning"] == ["59", 0])
g, lab, sn, ss = gen.graph_ckpt_t2i(gen.engine_by_id("animagine"), "p", "n", 832, 1216, 1, 28, 5.5, "x")
check("sdxl t2i: KSampler euler_ancestral/normal, denoise 1", g["7"]["inputs"]["sampler_name"] == "euler_ancestral" and g["7"]["inputs"]["denoise"] == 1.0 and g["7"]["inputs"]["cfg"] == 5.5)
g, lab, sn, ss = gen.graph_ckpt_img2img(gen.engine_by_id("animagine"), "p", "n", "a.png", 1, 28, 5.0, 0.6, "x")
check("sdxl img2img: VAEEncode от LoadImage, denoise 0.6", g["11"]["class_type"] == "VAEEncode" and g["7"]["inputs"]["denoise"] == 0.6)
g, lab, sn, ss = gen.graph_ckpt_img2img(gen.engine_by_id("animagine"), "p", "n", "a.png", 1, 28, 5.0, 0.75, "x", mask_name="mask.png")
check("sdxl inpaint: красная маска и VAEEncodeForInpaint", g["12m"]["class_type"] == "LoadImageMask" and g["12m"]["inputs"]["channel"] == "red" and g["11"]["class_type"] == "VAEEncodeForInpaint" and g["11"]["inputs"]["mask"] == ["12m", 0])
g, lab, sn, ss = gen.graph_qwen_t2i("p", "", 1024, 1024, 1, 25, "x")
check("qwen: TextEncodeQwenImage21 + QwenImage21Cache + cfg 1", g["452"]["class_type"] == "TextEncodeQwenImage21" and g["458"]["inputs"]["cfg"] == 1.0 and g["458"]["inputs"]["model"] == ["480", 0])
g, lab, sn, ss = gen.graph_wan_video("f.png", "движ", 5)
check("wan: рецепт make_video.py (12 шагов 3/9, shift 5, cfg 1, 49 кадров, 560x720, 16 fps)",
      ss == [3, 9] and g["20"]["inputs"]["shift"] == 5.0 and g["13"]["inputs"]["cfg"] == 1.0 and g["12"]["inputs"]["length"] == 49
      and (g["12"]["inputs"]["width"], g["12"]["inputs"]["height"]) == (560, 720) and g["17"]["inputs"]["fps"] == 16.0)
check("wan: оба сэмплера в sampler_nodes", sn == ["13", "14"] and all(str(n) in g for n in sn))
for name, graph in [("t2i", g)]:
    check("граф сериализуется в JSON", bool(json.dumps(graph)))
check("caption: JSON-каптион сворачивается до high_level_instruction",
      gen._caption_of({"text": [json.dumps({"instruction_caption": {"high_level_instruction": "Сделай красиво", "x": 1}})]}) == "Сделай красиво")
check("caption: обычный текст без JSON", gen._caption_of({"text": ["просто текст"]}) == "просто текст" and gen._caption_of({}) is None)

# ---------------------------------------------------------------- validate
section("validate(): ошибки до запуска")


def expect_err(name, spec, frag):
    try:
        gen.validate(spec)
        check(name, False, "не было ошибки")
    except gen.GenError as e:
        check(name, frag.lower() in str(e).lower(), str(e))


ph = photos(1)
expect_err("t2i без текста", {"kind": "t2i", "engine": "ideogram", "prompt": ""}, "напиши")
expect_err("t2i с видео-моделью", {"kind": "t2i", "engine": "wan", "prompt": "кот"}, "не подходит")
expect_err("edit без фото", {"kind": "edit", "engine": "ideogram", "prompt": "убери фон", "photos": []}, "добавь фото")
expect_err("edit с чужим файлом", {"kind": "edit", "engine": "ideogram", "prompt": "убери фон", "photos": ["C:/Windows/win.ini"]}, "не найдено")
expect_err("video без текста движения", {"kind": "video", "prompt": "", "photos": [ph[0]]}, "двигаться")
expect_err("collage без фото", {"kind": "collage", "prompt": "", "photos": []}, "хотя бы одно")
expect_err("неизвестный kind", {"kind": "nope"}, "неизвестный")
check("validate: корректный color проходит", gen.validate({"kind": "color", "prompt": "", "photos": [ph[0]], "color": {"auto": True}}))

# ---------------------------------------------------------------- скрытый запуск ComfyUI и его журнал
section("ComfyUI: скрытый запуск и журнал")
from klod import tools                        # noqa: E402


class FakeComfyProcess:
    def poll(self):
        return None


cfg_values = {"comfy_python": sys.executable, "comfy_dir": ROOT, "workdir": TMP}
fake_cfg = lambda key, default=None: cfg_values.get(key, default)  # noqa: E731
popen = mock.Mock(return_value=FakeComfyProcess())
old_proc = tools._comfy_proc
try:
    with mock.patch.object(tools, "cfg", side_effect=fake_cfg), \
            mock.patch.object(tools, "_comfy_stat", side_effect=[False, False, False, True]), \
            mock.patch.object(tools, "_comfy_pids", return_value=[]), \
            mock.patch.object(tools.time, "sleep", return_value=None), \
            mock.patch.object(tools.subprocess, "Popen", popen):
        tools._comfy_proc = None
        check("ComfyUI поднялся через скрытый дочерний процесс", tools._ensure_comfy(timeout_s=1) is True)
    flags = popen.call_args.kwargs["creationflags"]
    check("Windows: CREATE_NO_WINDOW не даёт открыть терминал поверх Clone Code",
          os.name != "nt" or flags & tools.subprocess.CREATE_NO_WINDOW)
    check("Windows: отдельная процессная группа сохранена",
          os.name != "nt" or flags & tools.subprocess.CREATE_NEW_PROCESS_GROUP)
finally:
    tools._comfy_proc = old_proc

with open(os.path.join(TMP, "comfyui.log"), "wb") as f:
    f.write(("старая строка\n" + "x" * 1000 + "\n\x1b[32m[INFO]\x1b[0m последняя строка").encode("utf-8"))
with mock.patch.object(gen, "cfg", side_effect=fake_cfg):
    log_data = gen.comfy_log(max_bytes=128)
check("журнал отдаёт последние строки без загрузки всего файла",
      log_data["truncated"] and log_data["text"].endswith("[INFO] последняя строка") and "старая строка" not in log_data["text"])
check("журнал очищает терминальные ANSI-коды цвета", "\x1b" not in log_data["text"])

# ---------------------------------------------------------------- websocket-клиент
section("websocket-клиент (stdlib) против эхо-сервера")


def ws_server(port, ready):
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    ready.set()
    c, _ = srv.accept()
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += c.recv(4096)
    key = [l.split(b":", 1)[1].strip() for l in buf.split(b"\r\n") if l.lower().startswith(b"sec-websocket-key")][0]
    acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()).decode()
    c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % acc).encode())

    def frame(op, data):
        return bytes([0x80 | op, len(data)]) + data          # короткие кадры, без маски (сервер->клиент)
    # текст в двух кадрах (fragmentation), ping, большой бинарный кадр (126-длина), close
    msg = json.dumps({"type": "progress", "data": {"value": 3, "max": 12}}).encode()
    c.sendall(bytes([0x01, 10]) + msg[:10] + bytes([0x80 | 0x00, len(msg) - 10]) + msg[10:])   # FIN=0 текст + продолжение (opcode 0)
    c.sendall(frame(9, b"ping"))
    big = b"\x01" + bytes(range(256)) * 3
    c.sendall(bytes([0x80 | 0x02, 126]) + struct.pack(">H", len(big)) + big)
    c.sendall(frame(8, b""))
    pong = c.recv(64)
    got_pong = bool(pong) and (pong[0] & 0x0f) == 10
    pong2 = c.recv(64)
    srv.close()
    return got_pong


ready = threading.Event()
port = 18977
th = threading.Thread(target=ws_server, args=(port, ready), daemon=True)
th.start()
ready.wait(5)
ws = gen._WS("127.0.0.1", port, "/ws?clientId=test")
op, data = ws.recv()
check("фрагментированный текстовый кадр собран", op == 1 and json.loads(data)["data"]["value"] == 3)
op, data = ws.recv()
check("биндующий кадр 126-длины прочитан", op == 2 and data[:1] == b"\x01" and len(data) == 769)
op, data = ws.recv()
check("close-кадр -> opcode 8", op == 8)
th.join(5)
ws.close()

# сервер проверяет pong через глобальную переменную
RESULT = {}


def ws_server2(port, ready):
    RESULT["pong"] = ws_server(port, ready)


ready = threading.Event()
th = threading.Thread(target=ws_server2, args=(port + 1, ready), daemon=True)
th.start()
ready.wait(5)
ws = gen._WS("127.0.0.1", port + 1, "/ws")
for _ in range(3):
    ws.recv()
ws.close()                                   # close-кадр клиента разблокирует сервер
th.join(5)
check("клиент отвечает на ping кадром pong", RESULT.get("pong") is True)

# ---------------------------------------------------------------- Pillow
section("Pillow: коллаж, цветокоррекция, кадр видео")
ps = photos(8)
out, size = genimg.collage(ps[:4], os.path.join(TMP, "c1.png"), layout="auto", style="watercolor", title="Маша Иванова", subtitle="Выпускной 2026", fmt="a4l", font="georgia")
check("коллаж 4 фото, A4 альбомный", size == (2339, 1654) and os.path.getsize(out) > 100_000)
out, size = genimg.collage(ps[:3], os.path.join(TMP, "c2.png"), layout="auto", style="gold", title="Т", fmt="a4p")
check("коллаж 3 фото -> герой (авто), A4 портретный", size == (1654, 2339))
out, _ = genimg.collage(ps, os.path.join(TMP, "c3.png"), layout="grid", style="mint", fmt="sq", bg_image=ps[0])
check("коллаж 8 фото сеткой с фоновым фото", os.path.getsize(out) > 100_000)
out, _ = genimg.collage(ps[:1], os.path.join(TMP, "c4.png"), layout="auto", style="rose", fmt="w16", title="Один")
check("коллаж из 1 фото, широкий формат", Image.open(out).size == (2560, 1440))
check("fit_cover не искажает (кроп 4:3 из широкого)", genimg.fit_cover(Image.new("RGB", (3000, 1000)), 400, 300).size == (400, 300))
dst = genimg.colorize(ps[0], os.path.join(TMP, "col.png"), {"auto": True, "exposure": 10, "contrast": 10, "saturation": 10, "warmth": 20, "sharpen": 30, "vignette": 30, "skin": True, "bw": False})
im = Image.open(dst)
src = Image.open(ps[0])
check("цветокоррекция меняет пиксели и сохраняет размер", im.size == src.size and list(im.getdata())[5000] != list(src.getdata())[5000])
dst = genimg.colorize(ps[0], os.path.join(TMP, "bw.png"), {"bw": True})
bw = Image.open(dst).convert("RGB").crop((0, 0, 64, 64))
check("ч/б режим: R=G=B во всех пикселях", bw.mode == "RGB" and all(r == g == b for r, g, b in bw.getdata()))
pro = genimg.color_apply(src.convert("RGB"), {"highlights": -35, "shadows": 45, "whites": 10, "blacks": 15,
                                                    "tint": 20, "clarity": 25, "dehaze": 30})
check("Capture One: тона, оттенок, чёткость и дымка меняют пиксели", pro.size == src.size and pro.tobytes() != src.convert("RGB").tobytes())
geometry_src = Image.new("RGB", (320, 240), (30, 120, 180))
rot = genimg.transform_apply(geometry_src, {"rotate": 90, "flipx": True})
check("геометрия: поворот и отражение", rot.size == (240, 320))
crop = genimg.transform_apply(geometry_src, {"crop": 20})
check("геометрия: центральная обрезка 20%", crop.size == (256, 192))
fr = genimg.video_frame(ps[0], os.path.join(TMP, "frame.png"))
check("стартовый кадр видео ровно 560x720", Image.open(fr).size == (560, 720))
original = Image.new("RGB", (320, 240), (30, 120, 180))
generated = Image.new("RGB", (160, 120), (230, 80, 60))
mask = Image.new("L", (320, 240), 0)
ImageDraw.Draw(mask).rectangle((140, 70, 220, 170), fill=255)
restored = genimg.restore_edit(original, generated, mask=mask)
check("маскированная ретушь: полный размер и оригинал вне маски", restored.size == original.size and restored.getpixel((5, 5)) == original.getpixel((5, 5)))
check("маскированная ретушь: центр маски изменился", restored.getpixel((180, 120)) != original.getpixel((180, 120)))
small_mask = Image.new("L", (896, 896), 0)
ImageDraw.Draw(small_mask).ellipse((440, 390, 478, 428), fill=255)
healed = genimg.heal_region(ps[0], small_mask)
check("волшебная кисть: локальная текстура и нетронутый внешний пиксель", healed.size == (1500, 1100) and healed.getpixel((5, 5)) == Image.open(ps[0]).convert("RGB").getpixel((5, 5)))
try:
    genimg.heal_region(ps[0], mask.resize((1500, 1100)))
    check("волшебная кисть: слишком большая область отклоняется", False)
except ValueError:
    check("волшебная кисть: слишком большая область отклоняется", True)
buf = io.BytesIO(); mask_rgb = Image.new("RGB", (32, 32), (0, 0, 0)); ImageDraw.Draw(mask_rgb).rectangle((5, 5, 20, 20), fill=(255, 40, 40)); mask_rgb.save(buf, "PNG")
decoded = gen._decode_mask("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())
check("data URL маски декодируется в красный канал", decoded.mode == "L" and decoded.getpixel((10, 10)) == 255 and decoded.getpixel((0, 0)) == 0)
check("все шрифты из каталога существуют", all(os.path.isfile(os.path.join(genimg.FONT_DIR, f[1])) for f in genimg.FONTS.values()))
open(os.path.join(TMP, "x.bin"), "wb").write(b"not an image")
try:
    genimg.probe(os.path.join(TMP, "x.bin"))
    check("probe мусора -> ValueError", False)
except ValueError:
    check("probe мусора -> ValueError", True)
up = gen.save_upload("photo.JPG", open(ps[0], "rb").read())
check("save_upload: JPG сохранён, размер определён", up["w"] > 0 and up["h"] > 0 and os.path.isfile(up["path"]) and up["url"].startswith("/file?p="))
try:
    gen.save_upload("x.txt", b"hello")
    check("save_upload не-фото -> GenError", False)
except gen.GenError:
    check("save_upload не-фото -> GenError", True)
check("delete_items удаляет только внутри gen_root", gen.delete_items([os.path.join(TMP, "x.bin"), "C:/Windows/win.ini"]) == 1 and os.path.isfile("C:/Windows/win.ini"))
try:
    gen._safe_photo("C:/Windows/win.ini")
    check("_safe_photo не пускает чужие пути", False)
except gen.GenError:
    check("_safe_photo не пускает чужие пути", True)
check("_safe_photo пускает своё фото", gen._safe_photo(up["path"]) == os.path.normpath(up["path"]))

# ---------------------------------------------------------------- «потерянные» результаты из истории ComfyUI
section("импорт результатов, которые приложение не успело собрать (история ComfyUI)")
import klod.config as config                 # noqa: E402
fake_out = os.path.join(TMP, "comfy_output")
os.makedirs(os.path.join(fake_out, "klod_gen"), exist_ok=True)
old_out = config.CFG.get("comfy_output")
config.CFG["comfy_output"] = fake_out
try:
    jid = uuid.uuid4().hex[:10]
    Image.new("RGB", (64, 48), (200, 50, 50)).save(os.path.join(fake_out, "klod_gen", "%s_1_00001_.png" % jid))
    graph = {"5": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "кот на окне"}},
             "9": {"class_type": "CLIPTextEncode", "inputs": {"text": "кот на окне", "clip": ["2", 0]}},
             "18": {"class_type": "SaveImage", "inputs": {"images": ["14", 0]}}}
    history = {"p1": {"prompt": [1, "p1", graph], "status": {"status_str": "success", "completed": 1700000000.0},
                      "outputs": {"18": {"images": [{"filename": "%s_1_00001_.png" % jid, "subfolder": "klod_gen", "type": "output"}]}}},
               "p2": {"prompt": [1, "p2", graph], "status": {"status_str": "success"},
                      "outputs": {"18": {"images": [{"filename": "other_00001_.png", "subfolder": "", "type": "output"}]}}}}
    gen.comfy_alive = lambda: True
    gen._get_json = lambda url, timeout=15, data=None: history if "/history" in url else {}
    gen._ORPHANS_DONE[0] = False
    gen._import_orphans()
    gen._ORPHANS_DONE[0] = False              # второй вызов: ничего нового, дублей нет
    gen._import_orphans()
    gal = gen.gallery()
    mine = [x for x in gal if x["id"] == jid]
    check("потерянный результат импортирован в галерею с описанием", len(mine) == 1 and mine[0]["kind"] == "t2i" and mine[0]["title"] == "кот на окне" and os.path.isfile(mine[0]["path"]))
    check("чужие файлы ComfyUI не трогаются", not any("other_" in x["path"] for x in gal))
    check("временная задача не осталась в JOBS", jid not in gen.JOBS)
finally:
    config.CFG["comfy_output"] = old_out

# ---------------------------------------------------------------- HTTP webui
section("HTTP-эндпоинты webui (тестовый порт 8771)")
from klod import webui                       # noqa: E402
from klod import server as srv               # noqa: E402

try:
    t = threading.Thread(target=webui.run_server, args=(8771,), daemon=True)
    t.start()
    time.sleep(0.8)
    srv.OWNS_MODELS = False                  # тестовый инстанс при выходе НЕ убивает чужие модели
    base = "http://127.0.0.1:8771"

    def get(p):
        with urllib.request.urlopen(base + p, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def post(p, obj):
        req = urllib.request.Request(base + p, data=json.dumps(obj).encode("utf-8"), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    st, d = get("/api/gen/status")
    check("status: running/engines/outdir", st == 200 and isinstance(d["running"], bool) and len(d["engines"]) >= 5 and d["outdir"])
    with mock.patch.object(gen, "cfg", side_effect=fake_cfg):
        st, d = get("/api/gen/log")
    check("log: встроенный журнал ComfyUI доступен через API", st == 200 and d["ok"] and d["text"].endswith("[INFO] последняя строка"))
    st, d = get("/api/gen/schema")
    check("schema: ratios/pages/styles", st == 200 and len(d["ratios"]) == 8 and "a4l" in {p["id"] for p in d["pages"]})
    st, d = post("/api/gen/run", {"kind": "t2i", "engine": "wan", "prompt": "кот на окне"})
    check("run с неподходящей моделью -> 400 с текстом", st == 400 and "не подходит" in d["msg"], d)
    st, d = post("/api/gen/run", {"kind": "t2i", "engine": "ideogram", "prompt": ""})
    check("run без текста -> 400", st == 400 and "напиши" in d["msg"].lower())
    st, d = post("/api/gen/open", {"path": "C:/Windows"})
    check("open чужой папки -> 400", st == 400)
    st, d = post("/api/gen/stop", {"id": "nope"})
    check("stop несуществующей задачи -> ok:false", st == 200 and d["ok"] is False)
    # multipart-загрузка
    boundary = "----klod" + uuid.uuid4().hex
    body = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"test.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n" % boundary).encode()
            + open(ps[0], "rb").read() + ("\r\n--%s--\r\n" % boundary).encode())
    req = urllib.request.Request(base + "/api/gen/upload", data=body, headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode("utf-8"))
    check("upload multipart -> ok, w/h, url /file", d["ok"] and d["w"] > 0 and d["h"] > 0 and d["url"].startswith("/file?p="))
    with urllib.request.urlopen(base + "/api/gen/download?p=" + urllib.parse.quote(up["path"]), timeout=20) as r:
        payload = r.read()
        disposition = r.headers.get("Content-Disposition", "")
    check("download отдаёт настоящий attachment с исходными байтами", payload == open(up["path"], "rb").read() and "attachment" in disposition and "filename*=" in disposition)
    try:
        get("/api/gen/download?p=" + urllib.parse.quote("C:/Windows/win.ini"))
        check("download чужого файла запрещён", False)
    except urllib.error.HTTPError as e:
        check("download чужого файла запрещён", e.code == 404)
    # (сам /file отдаёт только папки проекта/работ; в тесте gen_root перенесён во временную папку — /file здесь не проверяем)
    st, d = get("/api/gen/gallery")
    check("gallery: список", st == 200 and isinstance(d, list))
    st, d = get("/api/gen/job?id=nope")
    check("job?id неизвестен -> ok:false", st == 200 and d["ok"] is False)
    # цветокоррекция через API — без ComfyUI, реальный файл на выходе
    st, d = post("/api/gen/run", {"kind": "color", "prompt": "авто", "photos": [up["path"]], "color": {"auto": True}})
    check("run color -> ok + id", st == 200 and d["ok"] and d["id"])
    jid = d["id"]
    for _ in range(60):
        st, d = get("/api/gen/job?id=" + jid)
        if d["state"] in ("done", "error", "stopped"):
            break
        time.sleep(0.3)
    check("color-задача выполнена, файл на диске", d["state"] == "done" and d["files"] and os.path.isfile(d["files"][0]["path"]), d.get("error"))
    time.sleep(0.5)
    st, d = get("/api/gen/gallery")
    check("gallery пополнился обработкой", any(x["kind"] == "color" for x in d))
    try:
        get("/api/gen/preview?id=" + jid)
        check("preview без превью -> 404", False)
    except urllib.error.HTTPError as e:
        check("preview без превью -> 404", e.code == 404)
    with urllib.request.urlopen(base + "/gen.js", timeout=20) as r:
        js = r.read().decode("utf-8")
    check("gen.js отдаётся и содержит логику студии", "const Gen" in js and "renderTutor" in js)
    with urllib.request.urlopen(base + "/", timeout=20) as r:
        html = r.read().decode("utf-8")
    check("index.html: переключатель режимов и каркас студии", 'id="mode-switch"' in html and 'id="gen-view"' in html and "/gen.js" in html)
finally:
    pass   # тестовый webui — daemon-поток, умрёт с процессом; модели чужих процессов не трогаем (OWNS_MODELS=False)

check("config.json не изменён", hashlib.md5(open(CFG, "rb").read()).hexdigest() == MD5_BEFORE)

print("\nИТОГО: ok=%d fail=%d  (временная папка %s)" % (OK, FAIL, TMP))
sys.exit(1 if FAIL else 0)
