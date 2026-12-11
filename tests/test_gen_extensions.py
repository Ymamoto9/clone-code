# -*- coding: utf-8 -*-
"""Расширения студии: пакет, докачка, ComfyUI-шаблоны, свои промпты и HTTP.

Работает на временных папках, без ComfyUI, сети и изменения config.json.
Запуск: .venv\\Scripts\\python.exe -m unittest tests.test_gen_extensions -v
"""
import hashlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)


def file_md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


from PIL import Image  # noqa: E402
from klod import gen, genbatch, genmodels, genprompts, gentemplates, webui  # noqa: E402


class GenExtensionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="klod_ext_test_")
        cls.cfg = os.path.join(ROOT, "config.json")
        cls.cfg_hash = file_md5(cls.cfg)
        cls.old = {
            "root": gen.gen_root, "models": gen.models_dir, "listener": gen.ensure_listener,
            "alive": gen.comfy_alive, "hardware": genmodels.hardware, "start": gen.start_comfy,
            "tpl_roots": gentemplates.roots,
        }
        cls.work = os.path.join(cls.tmp, "work")
        cls.models = os.path.join(cls.tmp, "models")
        os.makedirs(cls.work)
        os.makedirs(cls.models)
        gen.gen_root = lambda: cls.work
        gen.models_dir = lambda: cls.models
        gen.ensure_listener = lambda: None
        gen.comfy_alive = lambda: False
        genmodels.hardware = lambda: {"ram": 4, "vram": 0}
        gen.start_comfy = lambda: {"starting": True}

        cls.src = os.path.join(cls.tmp, "photos")
        os.makedirs(os.path.join(cls.src, "nested"))
        for i, rel in enumerate(("IMG_10.jpg", "IMG_2.jpg", os.path.join("nested", "IMG_1.png"))):
            Image.new("RGB", (320 + i, 240), (40 + i * 50, 100, 160)).save(os.path.join(cls.src, rel))
        with open(os.path.join(cls.src, "note.txt"), "w") as f:
            f.write("not an image")

        cls.templates = os.path.join(cls.tmp, "templates")
        os.makedirs(cls.templates)
        index = [{"moduleName": "media-image", "title": "Images", "category": "Basics", "type": "image", "icon": "image",
                  "templates": [
                      {"name": "local_test", "title": "Local", "description": "Local workflow", "tags": ["test"], "models": ["test.safetensors"], "size": 1000},
                      {"name": "api_test", "title": "API", "description": "Cloud", "tags": [], "models": [], "size": 0},
                  ]}]
        with open(os.path.join(cls.templates, "index.json"), "w", encoding="utf-8") as f:
            json.dump(index, f)
        with open(os.path.join(cls.templates, "index.ru.json"), "w", encoding="utf-8") as f:
            json.dump([dict(index[0], title="Картинки", templates=[
                {"name": "local_test", "title": "Локальный тест", "description": "Проверка схемы", "tags": ["тест"]},
                {"name": "api_test", "title": "API тест", "description": "Облако"},
            ])], f, ensure_ascii=False)
        graph = {"nodes": [
            {"id": 1, "type": "CLIPTextEncode", "widgets_values": ["портрет у окна"]},
            {"id": 2, "type": "CheckpointLoaderSimple", "widgets_values": ["test.safetensors"]},
            {"id": 3, "type": "Note", "widgets_values": ["note"]},
        ]}
        with open(os.path.join(cls.templates, "local_test.json"), "w", encoding="utf-8") as f:
            json.dump(graph, f, ensure_ascii=False)
        with open(os.path.join(cls.templates, "api_test.json"), "w", encoding="utf-8") as f:
            json.dump(graph, f)
        Image.new("RGB", (32, 32), (200, 100, 50)).save(os.path.join(cls.templates, "local_test-1.webp"), "WEBP")
        gentemplates.roots = lambda: (cls.templates, cls.templates, cls.templates)
        for cache in (gentemplates.CACHE, gentemplates.ANA, gentemplates.MEDIA, gentemplates.REG, gentemplates.OI):
            cache.clear()
        gentemplates.CACHE.update(key=None, data=None)
        gentemplates.ANA.update(done=False, thread=None, map={})
        gentemplates.MEDIA.update(key=None, map=None)
        gentemplates.REG.update(t=0, map=None)
        gentemplates.OI.update(t=0, set=None)
        gentemplates.TH.clear()

    @classmethod
    def tearDownClass(cls):
        gen.gen_root = cls.old["root"]
        gen.models_dir = cls.old["models"]
        gen.ensure_listener = cls.old["listener"]
        gen.comfy_alive = cls.old["alive"]
        genmodels.hardware = cls.old["hardware"]
        gen.start_comfy = cls.old["start"]
        gentemplates.roots = cls.old["tpl_roots"]
        gen.ACTIVE = None
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_01_scan_and_estimate(self):
        meta = genbatch.scan({"kind": "edit", "source": {"folder": self.src, "recursive": True}, "variants": 2})
        self.assertEqual((meta["n"], meta["images"], meta["videos"]), (3, 3, 0))
        self.assertEqual(meta["est"]["units"], 6)
        self.assertEqual([os.path.basename(x["path"]) for x in meta["items"]], ["IMG_2.jpg", "IMG_10.jpg", "IMG_1.png"])
        self.assertTrue(any(x["rel"] == "nested" for x in meta["items"]))
        skipped = genbatch.scan({"kind": "edit", "source": {"folder": self.src, "recursive": False}})
        self.assertEqual(skipped["n"], 2)

    def test_02_real_color_batch_and_history(self):
        out = os.path.join(self.tmp, "output")
        bid = genbatch.start({"kind": "color", "negative": "водяной знак", "source": {"folder": self.src, "recursive": True},
                              "color": {"auto": True, "warmth": 10}, "output": {"mode": "custom", "folder": out}})
        view = None
        for _ in range(150):
            view = genbatch.view(bid)
            if view["state"] in ("done", "paused", "stopped", "error"):
                break
            time.sleep(0.05)
        self.assertEqual(view["state"], "done", view)
        self.assertEqual((view["pct"], view["units"], view["stats"]["done"]), (100, 3, 3))
        batch = genbatch._load(bid)
        paths = [p for item in batch["items"] for p in item["out"]]
        self.assertEqual(len(paths), 3)
        self.assertTrue(all(os.path.isfile(p) for p in paths))
        self.assertTrue(any(os.path.basename(os.path.dirname(p)) == "nested" for p in paths))
        self.assertEqual(batch["spec"]["negative"], "водяной знак")
        self.assertTrue(os.path.isfile(os.path.join(out, "отчёт.txt")))
        with open(os.path.join(out, "отчёт.txt"), encoding="utf-8-sig") as f:
            self.assertIn("Негативный промпт: водяной знак", f.read())
        gallery = [x for x in gen.gallery() if x["id"] == bid]
        self.assertEqual(len(gallery), 1)
        self.assertEqual(gallery[0]["spec"]["kind"], "batch")
        self.assertEqual(gallery[0]["spec"]["batch"]["negative"], "водяной знак")
        self.assertTrue(any(d.lower().startswith(out.lower()) for d in genbatch.serving_dirs()))
        self.assertTrue(genbatch.thumb(paths[0], 100).startswith(b"\xff\xd8"))
        with self.assertRaises(gen.GenError):
            genbatch.resume(bid)
        genbatch.remove(bid)
        self.assertIsNone(genbatch._load(bid))

    def test_03_prompt_crud(self):
        t = genprompts.save({"name": "  Портрет ", "kind": "edit", "prompt": "Тёплый свет", "negative": "размытие",
                             "engine": "animagine", "opts": {"seed": 42, "denoise": 0.6}})
        self.assertEqual(t["name"], "Портрет")
        t2 = genprompts.save({"id": t["id"], "name": "Портрет v2", "kind": "edit", "prompt": "Холодный свет",
                              "negative": "текст", "engine": "animagine", "opts": {"seed": 42}})
        self.assertEqual((t2["id"], t2["prompt"], t2["negative"]), (t["id"], "Холодный свет", "текст"))
        self.assertEqual(genprompts.rename(t["id"], "Мой рецепт")["name"], "Мой рецепт")
        self.assertEqual(genprompts.touch(t["id"])["used"], 1)
        listed = genprompts.listing("edit")
        self.assertEqual((listed[0]["used"], listed[0]["opts"]["seed"]), (1, 42))
        genprompts.delete(t["id"])
        self.assertFalse(any(x["id"] == t["id"] for x in genprompts.listing()))
        with self.assertRaises(gen.GenError):
            genprompts.save({"name": ""})

    def test_04_model_catalog_is_complete_and_honest(self):
        data = genmodels.catalog()
        ids = {g["id"] for g in data["groups"]}
        self.assertTrue({"ideogram", "qwen", "animagine", "noobai", "juggernaut", "sdxl", "flux_schnell", "flux_dev", "wan", "upscale"} <= ids)
        self.assertTrue(all(g["fit"]["level"] in ("ok", "tight", "no") for g in data["groups"]))
        self.assertTrue(any(g["fit"]["level"] == "no" for g in data["groups"]), "на 4 ГБ без GPU тяжёлые модели блокируются")
        missing_sources = [f for e in gen.ENGINES for f in e["files"] if not genmodels._src(f)]
        self.assertEqual(missing_sources, [])
        with self.assertRaises(gen.GenError):
            genmodels.start("unknown/model.safetensors")

    def test_05_comfy_templates_and_negative_probe_cache(self):
        data = gentemplates.listing()
        self.assertTrue(data["ok"])
        for _ in range(100):
            if data["ready"]:
                break
            time.sleep(0.05)
            data = gentemplates.listing()
        self.assertTrue(data["ready"])
        self.assertEqual(data["total"], 2)
        self.assertEqual(len(data["items"]), 1, "API-шаблоны скрыты по умолчанию")
        item = data["items"][0]
        self.assertEqual(item["title"], "Локальный тест")
        self.assertEqual(item["missing"], ["test.safetensors"])
        detail = gentemplates.detail("local_test")
        self.assertEqual(detail["prompts"], ["портрет у окна"])
        self.assertIn("template=local_test", detail["url"])
        ct, payload = gentemplates.thumb("local_test")
        self.assertEqual(ct, "image/webp")
        self.assertGreater(len(payload), 20)
        self.assertTrue(gentemplates.open_template("local_test")["starting"])
        with_api = gentemplates.listing(api=True)
        self.assertEqual(len(with_api["items"]), 2)

        calls = [0]
        def offline():
            calls[0] += 1
            return False
        gentemplates.gen.comfy_alive = offline
        gentemplates.OI.update(t=0, set=None)
        self.assertIsNone(gentemplates._node_names())
        self.assertIsNone(gentemplates._node_names())
        self.assertEqual(calls[0], 1, "выключенный ComfyUI тоже кэшируется, без сотен повторных проб")

    def test_06_http_extensions_and_static_ui(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        threading.Thread(target=webui.run_server, args=(port,), daemon=True).start()
        base = "http://127.0.0.1:%d" % port
        for _ in range(100):
            try:
                with urllib.request.urlopen(base + "/api/gen/x/prompts/list", timeout=2) as r:
                    self.assertTrue(json.load(r)["ok"])
                break
            except Exception:
                time.sleep(0.05)

        def get(path):
            with urllib.request.urlopen(base + path, timeout=20) as r:
                return json.load(r)

        def post(path, obj):
            req = urllib.request.Request(base + path, data=json.dumps(obj).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)

        scan = post("/api/gen/x/batch/scan", {"kind": "edit", "source": {"folder": self.src, "recursive": True}})
        self.assertEqual(scan["n"], 3)
        saved = post("/api/gen/x/prompts/save", {"name": "HTTP", "kind": "t2i", "prompt": "кот", "negative": "текст"})
        self.assertEqual(saved["tpl"]["name"], "HTTP")
        tid = saved["tpl"]["id"]
        self.assertEqual(post("/api/gen/x/prompts/rename", {"id": tid, "name": "HTTP 2"})["tpl"]["name"], "HTTP 2")
        self.assertTrue(post("/api/gen/x/prompts/delete", {"id": tid})["ok"])
        self.assertTrue(get("/api/gen/x/models/catalog")["groups"])
        self.assertTrue(get("/api/gen/x/templates/list")["ok"])
        with urllib.request.urlopen(base + "/", timeout=20) as r:
            html = r.read().decode("utf-8")
        self.assertIn('/gen_ext.js', html)
        self.assertIn('/gen_ext.css', html)
        with urllib.request.urlopen(base + "/gen_ext.js", timeout=20) as r:
            js = r.read().decode("utf-8")
        self.assertIn("window.GenExt = GenExt", js)
        self.assertIn("batch/pickfolder", js)
        with urllib.request.urlopen(base + "/gen.js", timeout=20) as r:
            base_js = r.read().decode("utf-8")
        self.assertNotIn("Готовые примеры", base_js)
        self.assertNotIn("Готовые рецепты", base_js)
        self.assertIn("Негативный промпт", base_js)
        self.assertIn("Работа модели — можно повторить", base_js)
        self.assertIn("Промпт и настройки этой работы", base_js)

    def test_99_config_untouched(self):
        self.assertEqual(file_md5(self.cfg), self.cfg_hash)


if __name__ == "__main__":
    unittest.main(verbosity=2)
