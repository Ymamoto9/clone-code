# -*- coding: utf-8 -*-
"""Изолированные проверки докачивания моделей и компонентов."""
import hashlib
import http.server
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

from klod import gen, genaddons, genmodels


class GenAddonsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="klod_addons_test_")
        self.root = os.path.join(self.tmp, "models")
        self.comfy = os.path.join(self.root, "ComfyUI", "ComfyUI_windows_portable")
        self.values = {
            "llama_server": os.path.join(self.root, "llama.cpp", "llama-server.exe"),
            "brain_model": os.path.join(self.root, "llm", "existing.gguf"),
            "fast_model": "",
            "custom_models": {},
            "comfy_dir": self.comfy,
            "comfy_python": os.path.join(self.comfy, "python_embeded", "python.exe"),
            "installed": {},
        }
        self.feature_values = {k: False for k in ("agent", "vision", "image", "video", "voice", "telegram")}
        self.changes = []
        os.makedirs(os.path.dirname(self.values["brain_model"]))
        with open(self.values["brain_model"], "wb") as f:
            f.write(b"existing")
        self.patches = [
            mock.patch.object(genaddons, "models_root", side_effect=lambda: self.root),
            mock.patch.object(genaddons, "_hardware", side_effect=self.fake_hw),
            mock.patch.object(genaddons, "_runtime_items", side_effect=lambda hwd=None: ["llama_cpu"]),
            mock.patch.object(genaddons, "cfg", side_effect=lambda key, default=None: self.values.get(key, default)),
            mock.patch.object(genaddons, "features", side_effect=lambda: dict(self.feature_values)),
            mock.patch.object(genaddons, "update_cfg", side_effect=self.update),
            mock.patch.object(gen, "models_dir", side_effect=lambda: os.path.join(self.comfy, "ComfyUI", "models")),
            mock.patch.object(genmodels, "hardware", side_effect=lambda: {"ram": 4, "vram": 0}),
        ]
        for p in self.patches:
            p.start()

    def fake_hw(self):
        return {"ram_gb_round": 4, "vram_gb": 0, "gpus": [], "llama_backend": "cpu", "comfy_variant": "nvidia"}

    def update(self, changes):
        self.changes.append(dict(changes))
        self.values.update(changes)
        if "features" in changes:
            self.feature_values.update(changes["features"])

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        genmodels.TASKS.clear()
        genmodels.PUMP[0] = False
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pick_comfy_cancel_invalid_busy_and_success(self):
        from klod import windialogs
        root = os.path.join(self.tmp, "Другая установка")
        with mock.patch.object(windialogs, "pick_folder", return_value="") as pick, \
                mock.patch.object(gen, "comfy_alive", return_value=False) as alive:
            self.assertFalse(genmodels.pick_comfy()["changed"])
            pick.return_value = root
            with self.assertRaisesRegex(gen.GenError, "Portable"):
                genmodels.pick_comfy()
            for rel in ("ComfyUI/main.py", "python_embeded/python.exe"):
                path = os.path.join(root, rel)
                os.makedirs(os.path.dirname(path))
                with open(path, "wb"):
                    pass
            pick.return_value = os.path.join(root, "ComfyUI", "models")
            alive.return_value = True
            with self.assertRaisesRegex(gen.GenError, "закрой"):
                genmodels.pick_comfy()
            alive.return_value = False
            genmodels.TASKS["model"] = {"state": "queued"}
            with self.assertRaisesRegex(gen.GenError, "паузу"):
                genmodels.pick_comfy()
            self.assertEqual(self.changes, [])
            genmodels.TASKS["model"]["state"] = "paused"
            genmodels.TASKS["addon:llama_cpu"] = {"state": "done"}
            self.assertTrue(genmodels.pick_comfy()["changed"])
            self.assertEqual(list(genmodels.TASKS), ["addon:llama_cpu"])
            self.assertEqual(self.values["comfy_dir"], root)
            self.assertEqual(self.values["comfy_input"], os.path.join(root, "ComfyUI", "input"))
            self.assertTrue(self.feature_values["image"])
            self.assertNotIn("brain_model", self.changes[-1])

    def test_solution_catalog_partial_and_removed_model(self):
        from klod import gensolutions
        rel = gen.engine_by_id("animagine")["files"][0]
        it = genmodels.item(rel)
        os.makedirs(os.path.dirname(it["path"]))
        with open(it["path"] + ".part", "wb") as part:
            part.write(b"x" * 137)
        key = it["key"]
        genmodels.TASKS[key] = dict(key=key, state="done", token="test", got=1, total=1)
        self.assertNotIn("token", genmodels.item(rel)["dl"])
        self.assertEqual(gensolutions.catalog()["missing_bytes"]["animagine"], it["size"] - 137)
        with mock.patch.object(threading.Thread, "start"):
            self.assertTrue(genmodels.start(key)["queued"])
        self.assertEqual(genmodels.TASKS[key]["got"], 0)

    def test_catalog_contains_agent_vision_and_components(self):
        agent = genmodels.catalog("agent")["groups"]
        vision = genmodels.catalog("vision")["groups"]
        features = genmodels.catalog("features")["groups"]
        self.assertEqual(len(agent), 15)
        self.assertEqual({g["id"] for g in vision}, {"vlm_3b", "vlm_7b"})
        self.assertEqual({g["id"] for g in features}, {"component_llama", "component_comfy", "voice", "telegram"})
        qwen = next(g for g in agent if g["id"] == "qwen3_4b")
        self.assertEqual([x["iid"] for x in qwen["items"]], ["llama_cpu", "llm_fast"])
        self.assertEqual(qwen["need"], genaddons.item("llm_fast")["size"])
        self.assertEqual(qwen["fit"]["level"], "no")
        light = next(g for g in agent if g["id"] == "lfm3_17b")
        self.assertNotEqual(light["fit"]["level"], "no")

    def test_addon_download_need_subtracts_partial_file(self):
        it = genaddons.item("llm_fast")
        os.makedirs(os.path.dirname(it["path"]), exist_ok=True)
        with open(it["path"] + ".part", "wb") as f:
            f.write(b"x" * 137)
        qwen = next(g for g in genmodels.catalog("agent")["groups"] if g["id"] == "qwen3_4b")
        self.assertEqual(qwen["need"], it["size"] - 137)
        self.assertEqual(genmodels.remaining_bytes(it), it["size"] - 137)

    def test_addon_status_has_progress_and_hides_token(self):
        key = "addon:llm_fast"
        genmodels.TASKS[key] = {"key": key, "state": "downloading", "got": 25, "total": 100,
                                "speed": 10.0, "token": "secret", "error": None, "verify": False}
        view = genmodels.item(key)["dl"]
        self.assertEqual(view["pct"], 25)
        self.assertEqual(view["speed"], 10.0)
        self.assertNotIn("token", view)

    def test_pump_restarts_for_task_queued_during_shutdown(self):
        from collections import OrderedDict

        class LateQueue(OrderedDict):
            def __init__(self):
                super().__init__()
                self.scans = 0

            def values(self):
                self.scans += 1
                snapshot = list(super().values())

                def iterate():
                    yield from snapshot
                    if self.scans == 2:
                        self["late"] = {"key": "late", "state": "queued", "got": 0, "total": 1}

                return iterate()

        tasks = LateQueue()
        tasks["first"] = {"key": "first", "state": "queued", "got": 0, "total": 1}
        genmodels.PUMP[0] = False
        with mock.patch.object(genmodels, "TASKS", tasks), \
                mock.patch.object(genmodels, "item", return_value={}), \
                mock.patch.object(genmodels, "_download", side_effect=lambda t, it: t.update(state="done")), \
                mock.patch.object(genmodels, "_ensure_pump") as restart:
            genmodels._pump()
        restart.assert_called_once_with()
        self.assertEqual(tasks["late"]["state"], "queued")

    def test_llm_is_registered_without_replacing_active_brain(self):
        genaddons.finish_group("qwen4_35b")
        custom = self.values["custom_models"]
        self.assertIn("Qwen4-35B-A3B · Q4_K_M", custom)
        self.assertTrue(custom["Qwen4-35B-A3B · Q4_K_M"].endswith("Qwen4-35B-A3B-Q4_K_M.gguf"))
        self.assertEqual(self.values["brain_model"], os.path.join(self.root, "llm", "existing.gguf"))
        self.assertTrue(self.feature_values["agent"])

    def test_fast_and_vision_paths_are_connected_when_empty(self):
        genaddons.finish_group("lfm3_17b")
        self.assertTrue(self.values["fast_model"].endswith("LFM3-1.7B-Uncensored-AD-Q4_K_M.gguf"))
        genaddons.finish_group("vlm_3b")
        self.assertTrue(self.values["vlm_model"].endswith("Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"))
        self.assertTrue(self.values["vlm_mmproj"].endswith("mmproj-f16.gguf"))
        self.assertTrue(self.feature_values["vision"])

    def test_telegram_needs_no_download_and_voice_sets_ffmpeg(self):
        result = genmodels.start_group("telegram")
        self.assertTrue(result["ok"])
        self.assertEqual(result["n"], 0)
        self.assertTrue(self.feature_values["telegram"])
        genaddons.finish_group("voice")
        self.assertTrue(self.feature_values["voice"])
        self.assertTrue(self.values["ffmpeg"].endswith(os.path.join("bin", "ffmpeg.exe")))

    def test_zip_component_is_downloaded_and_extracted(self):
        _, _, _, tasks = genaddons._modules()
        item = genaddons.item("node_ComfyUI-GGUF")

        def fake_download(sources, dest, **kwargs):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zipfile.ZipFile(dest, "w") as z:
                z.writestr("ComfyUI-GGUF-commit/__init__.py", "# test node\n")
            return os.path.getsize(dest), True

        task = {"state": "downloading", "got": 0, "total": 0, "error": None}
        with mock.patch.object(tasks, "download", side_effect=fake_download), \
                mock.patch.object(genaddons, "finish_item") as finish:
            genaddons.download(task, item)
        self.assertEqual(task["state"], "done")
        self.assertTrue(os.path.isfile(os.path.join(item["dest_path"], "__init__.py")))
        self.assertFalse(os.path.isfile(os.path.join(item["dest_path"], "_dl_ComfyUI-GGUF-6ea2651e.zip")))
        finish.assert_called_once_with("node_ComfyUI-GGUF")

    def test_pause_keeps_partial_file(self):
        _, _, _, tasks = genaddons._modules()
        item = genaddons.item("llm_fast")

        def interrupted(sources, dest, **kwargs):
            with open(dest + ".part", "wb") as f:
                f.write(b"partial")
            raise tasks.Cancelled()

        task = {"state": "pausing", "got": 0, "total": item["size"], "error": None}
        with mock.patch.object(tasks, "download", side_effect=interrupted):
            genaddons.download(task, item)
        self.assertEqual(task["state"], "paused")
        self.assertTrue(os.path.isfile(item["path"] + ".part"))

    def test_cancel_removes_only_partial_file(self):
        _, _, _, tasks = genaddons._modules()
        item = genaddons.item("llm_fast")
        os.makedirs(os.path.dirname(item["path"]), exist_ok=True)
        with open(item["path"], "wb") as f:
            f.write(b"installed")

        def interrupted(sources, dest, **kwargs):
            with open(dest + ".part", "wb") as f:
                f.write(b"partial")
            raise tasks.Cancelled()

        task = {"state": "cancelled", "got": 0, "total": item["size"], "error": None}
        with mock.patch.object(tasks, "download", side_effect=interrupted):
            genaddons.download(task, item)
        self.assertEqual(task["state"], "cancelled")
        self.assertFalse(os.path.isfile(item["path"] + ".part"))
        with open(item["path"], "rb") as f:
            self.assertEqual(f.read(), b"installed")

    def test_queue_resumes_over_http_and_registers_model(self):
        self.values["brain_model"] = ""
        payload = (b"local-model-payload-" * 16384) + b"done"
        ranges = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()

            def do_GET(self):
                start = 0
                header = self.headers.get("Range") or ""
                if header.startswith("bytes="):
                    start = int(header[6:].split("-", 1)[0])
                    ranges.append(header)
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(payload) - start))
                self.send_header("Accept-Ranges", "bytes")
                if start:
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(payload) - 1, len(payload)))
                self.end_headers()
                self.wfile.write(payload[start:])

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        original = genaddons.item

        def local_item(iid):
            data = original(iid)
            if data["iid"] == "llm_fast":
                data["spec"] = dict(data["spec"], url="http://127.0.0.1:%d/model.gguf" % server.server_port,
                                    size=len(payload), sha256=hashlib.sha256(payload).hexdigest(), alt=[])
                data["url"] = data["spec"]["url"]
                data["size"] = len(payload)
                data["installed"] = os.path.isfile(data["path"]) and os.path.getsize(data["path"]) == len(payload)
            return data

        os.makedirs(os.path.join(self.root, "llama.cpp"), exist_ok=True)
        with open(os.path.join(self.root, "llama.cpp", "llama-server.exe"), "wb") as f:
            f.write(b"llama")
        os.makedirs(os.path.dirname(original("llm_fast")["path"]), exist_ok=True)
        with open(original("llm_fast")["path"] + ".part", "wb") as f:
            f.write(payload[:137])
        try:
            with mock.patch.object(genaddons, "item", side_effect=local_item):
                result = genmodels.start("addon:llm_fast")
                self.assertTrue(result["queued"])
                for _ in range(200):
                    task = genmodels.TASKS.get("addon:llm_fast")
                    if task and task["state"] in ("done", "error"):
                        break
                    time.sleep(0.02)
                self.assertEqual(task["state"], "done", task)
            with open(original("llm_fast")["path"], "rb") as f:
                self.assertEqual(f.read(), payload)
            self.assertEqual(ranges, ["bytes=137-"])
            self.assertIn("Qwen3-4B-Instruct-2507", self.values["custom_models"])
            self.assertEqual(self.values["brain_model"], original("llm_fast")["path"])
            self.assertTrue(self.feature_values["agent"])
            self.assertFalse(self.feature_values["image"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
