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
from unittest import mock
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
from klod import genready, updater, windialogs  # noqa: E402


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
        prompts = genbatch.scan({"kind": "t2i", "prompt": "кот на окне\n\nкомикс с роботом", "variants": 3})
        self.assertEqual((prompts["n"], prompts["est"]["units"]), (2, 6))
        self.assertEqual(prompts["items"][1]["prompt"], "комикс с роботом")
        self.assertEqual(prompts["items"][0]["type"], "prompt")

    def test_01b_t2i_unit_uses_line_prompt_and_saves_image(self):
        generated = os.path.join(self.tmp, "generated.png")
        Image.new("RGB", (64, 64), (20, 180, 90)).save(generated)
        engine = {"id": "fake", "name": "Fake", "family": "sdxl", "ckpt": "fake.safetensors", "multiple": 16, "max_mp": 1.1,
                  "default_mp": 0.8, "default_negative": "bad", "steps": 20, "cfg": 5.5, "magic": False}
        spec = {"kind": "t2i", "engine": "fake", "ratio": "1:1", "mp": 0.1, "negative": "", "steps": None, "variants": 1,
                "magic": False, "seed": 7, "output": {"format": "png", "quality": 95, "overwrite": False}}
        batch = {"id": "t2itest", "spec": spec, "items": [{"i": 0}]}
        item = {"i": 0, "stem": "prompt_001", "ext": "", "rel": "", "prompt": "отдельный промпт"}
        out = os.path.join(self.tmp, "t2i", "result.png")
        batch["out_dir"] = os.path.dirname(out)
        with mock.patch.object(gen, "engine_by_id", return_value=engine), \
                mock.patch.object(gen, "_unload_other_family", return_value=None), \
                mock.patch.object(gen, "submit_and_wait", return_value=([{"filename": "generated.png", "subfolder": ""}], None)) as submit, \
                mock.patch.object(genbatch, "cfg", side_effect=lambda key, default=None: self.tmp if key == "comfy_output" else default), \
                mock.patch.object(genbatch, "_target", return_value=out):
            result = genbatch._unit(batch, item, {"id": "job"}, 1)
        self.assertEqual(result, out)
        self.assertTrue(os.path.isfile(out))
        graph = submit.call_args.args[0]
        self.assertEqual(graph["4"]["inputs"]["text"], "отдельный промпт")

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

    def test_02b_real_collage_batch(self):
        out = os.path.join(self.tmp, "collages")
        bid = genbatch.start({"kind": "collage", "source": {"folder": self.src, "recursive": True},
                              "collage": {"layout": "grid", "style": "mint", "format": "sq", "font": "segoe",
                                          "title": "{имя}", "subtitle": "Проверка"},
                              "output": {"mode": "custom", "folder": out, "format": "jpg"}})
        for _ in range(200):
            view = genbatch.view(bid)
            if view["state"] in ("done", "paused", "stopped", "error"):
                break
            time.sleep(0.05)
        self.assertEqual(view["state"], "done", view)
        self.assertEqual(view["stats"]["ok"], 3, view)
        batch = genbatch._load(bid)
        paths = [p for item in batch["items"] for p in item["out"]]
        self.assertTrue(all(os.path.isfile(p) for p in paths))
        with Image.open(paths[0]) as im:
            self.assertEqual(im.size, (2400, 2400))
            self.assertEqual(im.format, "JPEG")

    def test_02c_batch_reader_and_writer_share_lock(self):
        state = {"id": "reader", "state": "running"}
        genbatch._save(state)
        reading, release, saving = threading.Event(), threading.Event(), threading.Event()
        real_load = json.load

        def held_reader(stream):
            reading.set()
            release.wait(3)
            return real_load(stream)

        def writer():
            saving.set()
            genbatch._save(dict(state, state="done"))

        from concurrent.futures import ThreadPoolExecutor
        with mock.patch.object(json, "load", held_reader), ThreadPoolExecutor(2) as pool:
            read = pool.submit(genbatch._load, state["id"])
            try:
                self.assertTrue(reading.wait(2))
                write = pool.submit(writer)
                self.assertTrue(saving.wait(2))
                acquired = genbatch.BL.acquire(blocking=False)
                if acquired:
                    genbatch.BL.release()
                self.assertFalse(acquired)
            finally:
                release.set()
            self.assertEqual(read.result()["state"], "running")
            write.result()
        self.assertEqual(genbatch._load(state["id"])["state"], "done")
        genbatch.remove(state["id"])

    def test_02d_batch_retry_only_windows_lock(self):
        state = {"id": "retry"}
        locked = PermissionError()
        locked.winerror = 5
        with mock.patch.object(os, "replace", wraps=os.replace, side_effect=[locked, locked, mock.DEFAULT]) as op:
            genbatch._save(state)
            self.assertEqual(op.call_count, 3)
        with mock.patch.object(os, "replace", side_effect=OSError(28, "disk full")) as op:
            with self.assertRaises(genbatch._SaveError):
                genbatch._save(state)
            self.assertEqual(op.call_count, 1)
        genbatch.remove("retry")

    @unittest.skipUnless(os.name == "nt", "Windows denies replacing an open file")
    def test_02e_batch_external_reader(self):
        state = {"id": "locked", "count": 0}
        genbatch._save(state)
        path = genbatch._state_path(state["id"])
        with open(path, encoding="utf-8") as reader:
            for count in (1, 2):
                genbatch._save(dict(state, count=count))
                self.assertEqual(genbatch._load("locked")["count"], count)
            self.assertEqual(json.load(reader)["count"], 0)
        self.assertEqual(genbatch._load("locked")["count"], 2)
        genbatch._save(dict(state, count=3))
        self.assertFalse(os.path.exists(path + ".pending"))
        self.assertEqual(genbatch._load("locked")["count"], 3)
        genbatch.remove("locked")

    def test_02f_batch_storage_failure_and_resume(self):
        replace = os.replace
        def full_disk(src, dst):
            if str(dst).endswith(".json") and os.path.exists(dst):
                raise OSError(28, "disk full")
            return replace(src, dst)

        for fail_at in (1, 4):
            out = os.path.join(self.tmp, "disk-%d" % fail_at)
            with mock.patch.object(genbatch, "_unit", wraps=genbatch._unit) as unit:
                with mock.patch.object(genbatch, "_launch"):
                    bid = genbatch.start({"kind": "color", "color": {"auto": True},
                                          "source": {"folder": self.src, "recursive": True},
                                          "output": {"mode": "custom", "folder": out, "overwrite": True}})
                calls = []
                def fault(src, dst):
                    if dst == genbatch._state_path(bid):
                        calls.append(dst)
                        if len(calls) >= fail_at:
                            return full_disk(src, dst)
                    return replace(src, dst)

                with mock.patch.object(os, "replace", fault):
                    genbatch._run(bid)
                    view = genbatch.view(bid)
                    self.assertEqual(view["state"], "paused")
                    self.assertTrue(view["resumable"])
                    self.assertIn("памяти", view["error"])
                    self.assertEqual(view["stats"]["err"], 0)
                    with self.assertRaises(genbatch._SaveError):
                        genbatch.resume(bid)
                    self.assertEqual(genbatch.view(bid)["state"], "paused")
                with mock.patch.object(genbatch, "_launch") as launch:
                    genbatch.resume(bid)
                    if launch.called:
                        genbatch._run(bid)
                self.assertEqual(unit.call_count, 3)
                self.assertEqual(genbatch._load(bid)["state"], "done")
                self.assertEqual(genbatch.view(bid)["stats"]["ok"], 3)
                genbatch.remove(bid)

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
        edit_ids = {g["id"] for g in genmodels.catalog("edit")["groups"]}
        self.assertTrue(edit_ids)
        self.assertNotIn("wan", edit_ids)
        self.assertNotIn("upscale", edit_ids)
        self.assertTrue(all("edit" in g["caps"] for g in genmodels.catalog("edit")["groups"]))
        self.assertEqual({g["id"] for g in genmodels.catalog("video")["groups"]}, {"wan"})
        self.assertEqual({g["id"] for g in genmodels.catalog("upscale")["groups"]}, {"upscale"})
        with self.assertRaises(gen.GenError):
            genmodels.catalog("unknown")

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

    def test_05b_ready_prompts_dialogs_and_updater(self):
        regular = genready.listing(adult=False)
        adult = genready.listing(adult=True)
        self.assertGreaterEqual(regular["total"], 20)
        self.assertFalse(any(x["adult"] for x in regular["items"]))
        self.assertTrue(any(x["adult"] for x in adult["items"]))
        self.assertTrue(all(x["prompt"] for x in adult["items"]))
        self.assertTrue(genready.preview("anime-sunset").startswith(b"<svg"))
        self.assertIsNone(genready.preview("missing"))
        cats = {x["id"] for x in adult["categories"]}
        self.assertTrue({"trends", "cartoons", "anime", "solo", "adult"} <= cats)

        completed = mock.Mock(returncode=0, stdout="D:\\Фото\\Свадьба\n", stderr="")
        with mock.patch.object(windialogs.subprocess, "run", return_value=completed) as run, \
                mock.patch.object(windialogs.os.path, "isdir", return_value=True):
            self.assertEqual(windialogs.pick_folder("D:\\Фото"), "D:\\Фото\\Свадьба")
        script = run.call_args.args[0][-1]
        self.assertIn("$owner.TopMost = $true", script)
        self.assertIn("$d.ShowDialog($owner)", script)
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertIn("UTF8Encoding", script)

        updater.CACHE.update(at=0, data=None)
        with mock.patch.object(updater, "_request", return_value=b'{"tag_name":"v99.0.0"}\n'):
            info = updater.check(force=True)
        self.assertTrue(info["available"])
        self.assertEqual(info["latest"], "99.0.0")
        with mock.patch.object(updater, "_request", return_value=b'{"tag_name":"v0.1.0"}\n'):
            older = updater.check(force=True)
        self.assertFalse(older["available"])
        self.assertTrue(older["newer_local"])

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
        self.assertNotIn("wan", {g["id"] for g in get("/api/gen/x/models/catalog?cap=edit")["groups"]})
        self.assertTrue(get("/api/gen/x/templates/list")["ok"])
        ready = get("/api/gen/x/ready/list?adult=1")
        self.assertTrue(ready["ok"] and ready["items"])
        with urllib.request.urlopen(base + "/api/gen/x/ready/preview?id=anime-sunset", timeout=20) as r:
            self.assertEqual(r.headers.get_content_type(), "image/svg+xml")
            self.assertTrue(r.read().startswith(b"<svg"))
        with urllib.request.urlopen(base + "/", timeout=20) as r:
            html = r.read().decode("utf-8")
        self.assertIn('id="gen-adult-global"', html)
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
        self.assertNotIn('{ id: "batch",', base_js)
        self.assertIn("GenExt.batchButton", base_js)
        self.assertIn("Работа модели — можно повторить", base_js)
        self.assertIn("Промпт и настройки этой работы", base_js)

    def test_99_config_untouched(self):
        self.assertEqual(file_md5(self.cfg), self.cfg_hash)


if __name__ == "__main__":
    unittest.main(verbosity=2)
