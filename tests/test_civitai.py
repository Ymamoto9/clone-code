# -*- coding: utf-8 -*-
"""Civitai 18+: совместимость, метаданные, загрузка и разделение шаблонов без сети."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from klod import gen, gencivitai, genmodels, genprompts  # noqa: E402


def sample_model(model_id=100, version_id=200, base="Illustrious", **flags):
    model = {
        "id": model_id, "name": "Adult test checkpoint", "description": "<p>Studio portrait model</p>",
        "type": "Checkpoint", "nsfw": True, "minor": False, "poi": False, "sfwOnly": False,
        "allowCommercialUse": ["Image"], "allowDerivatives": True, "allowNoCredit": False,
        "creator": {"username": "tester"}, "tags": ["anime"], "stats": {"downloadCount": 1234, "thumbsUpCount": 42},
        "modelVersions": [{
            "id": version_id, "name": "v1", "baseModel": base, "availability": "Public", "trainedWords": ["portrait"],
            "files": [{
                "name": "Adult_Model.safetensors", "type": "Model", "primary": True, "sizeKB": 1024,
                "metadata": {"format": "SafeTensor"}, "pickleScanResult": "Success", "virusScanResult": "Success",
                "hashes": {"SHA256": "a" * 64}, "downloadUrl": "https://civitai.red/api/download/models/%d" % version_id,
            }],
            "downloadUrl": "https://civitai.red/api/download/models/%d" % version_id,
        }],
    }
    model.update(flags)
    return model


class CivitaiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="klod_civitai_test_")
        self.work = os.path.join(self.tmp, "work")
        self.models_dir = os.path.join(self.tmp, "models")
        os.makedirs(self.work)
        os.makedirs(os.path.join(self.models_dir, "checkpoints"))
        self.old = {
            "root": gen.gen_root, "models": gen.models_dir, "hardware": genmodels.hardware,
            "base": gencivitai._base,
        }
        gen.gen_root = lambda: self.work
        gen.models_dir = lambda: self.models_dir
        genmodels.hardware = lambda: {"ram": 32, "vram": 8}
        gencivitai._base = lambda: "https://civitai.red"
        gencivitai.CACHE.clear()
        gencivitai.VERSIONS.clear()
        genmodels.EXTERNAL.clear()
        genmodels.TASKS.clear()

    def tearDown(self):
        gen.gen_root = self.old["root"]
        gen.models_dir = self.old["models"]
        genmodels.hardware = self.old["hardware"]
        gencivitai._base = self.old["base"]
        gencivitai.CACHE.clear()
        gencivitai.VERSIONS.clear()
        genmodels.EXTERNAL.clear()
        genmodels.TASKS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def catalog(self, items, metadata=None):
        return mock.patch.object(gencivitai, "_request", return_value={"items": items, "metadata": metadata or {}})

    def test_model_compatibility_and_safety_filters(self):
        valid = sample_model()
        variants = [
            valid,
            sample_model(model_id=101, version_id=201, minor=True),
            sample_model(model_id=102, version_id=202, poi=True),
            sample_model(model_id=103, version_id=203, sfwOnly=True),
            sample_model(model_id=104, version_id=204, nsfw=False),
            sample_model(model_id=105, version_id=205, base="Flux.1 D"),
            dict(sample_model(model_id=106, version_id=206), type="LORA"),
        ]
        with self.catalog(variants) as request:
            data = gencivitai.models(query="portrait")
        self.assertEqual([x["id"] for x in data["items"]], [100])
        item = data["items"][0]
        self.assertEqual(item["base"], "Illustrious")
        self.assertTrue(item["downloadable"])
        self.assertFalse(item["installed"])
        self.assertEqual(item["download"]["sha256"], "a" * 64)
        self.assertFalse(item["download"]["auth"])
        self.assertEqual(item["usage"]["commercial"], "Image")
        params = dict(request.call_args.args[1])
        self.assertEqual(params["nsfw"], "true")
        self.assertEqual(params["types"], "Checkpoint")
        self.assertEqual(params["query"], "portrait")
        with self.assertRaises(gen.GenError):
            gencivitai.models(base="Flux.1 D")

    def test_model_requires_safe_file_and_hash_for_automatic_install(self):
        no_hash = sample_model()
        no_hash["modelVersions"][0]["files"][0]["hashes"] = {}
        unsafe = sample_model(model_id=101, version_id=201)
        unsafe["modelVersions"][0]["files"][0]["name"] = "../model.safetensors"
        with self.catalog([no_hash, unsafe]):
            data = gencivitai.models()
        self.assertEqual(len(data["items"]), 2, "basename не даёт выйти из checkpoints")
        self.assertFalse(data["items"][0]["downloadable"])
        self.assertEqual(data["items"][1]["file"], "model.safetensors")
        with self.assertRaises(gen.GenError):
            gencivitai.install(200)
        with self.assertRaises(gen.GenError):
            genmodels.register_external({"rel": "checkpoints/../../x.safetensors", "url": "https://example.com/x"})

    def test_install_registers_existing_downloader_and_adult_annotation(self):
        with self.catalog([sample_model()]):
            item = gencivitai.models()["items"][0]
        with mock.patch.object(genmodels, "start", return_value={"ok": True, "queued": True}) as start:
            result = gencivitai.install(200)
        self.assertTrue(result["queued"])
        start.assert_called_once_with("checkpoints/Adult_Model.safetensors")
        external = genmodels.item("checkpoints/Adult_Model.safetensors")
        self.assertFalse(external["auth"])
        self.assertEqual(genmodels._sha_expected(external), "a" * 64)
        with open(os.path.join(self.models_dir, "checkpoints", "Adult_Model.safetensors"), "wb") as f:
            f.write(b"test")
        engines = {e["id"]: e for e in gen.engines()}
        self.assertTrue(engines["ckpt:Adult_Model.safetensors"]["adult"])
        self.assertEqual(engines["ckpt:Adult_Model.safetensors"]["civitai_version"], 200)
        self.assertIn("civitai_models.json", os.listdir(self.work))

    def test_work_metadata_maps_to_supported_generation_spec(self):
        path = os.path.join(self.models_dir, "checkpoints", "Adult_Model.safetensors")
        with open(path, "wb") as f:
            f.write(b"test")
        with self.catalog([sample_model()]):
            gencivitai.models()
        raw = {
            "id": 500, "url": "https://image.civitai.com/adult.jpeg", "type": "image", "nsfw": True,
            "nsfwLevel": "X", "width": 832, "height": 1216, "username": "artist", "baseModel": "Illustrious",
            "stats": {"likeCount": 10}, "modelVersionIds": [200],
            "meta": {
                "prompt": "adult portrait, studio light", "negativePrompt": "blurry", "seed": 42,
                "steps": 28, "cfgScale": 5.5, "sampler": "DPM++ 2M", "Size": "832x1216",
                "civitaiResources": [{"type": "checkpoint", "modelVersionId": 200}, {"type": "lora", "modelVersionId": 999, "weight": 0.5}],
            },
        }
        no_meta = dict(raw, id=501, meta=None)
        ordinary = dict(raw, id=502, nsfw=False, nsfwLevel="None")
        minor = dict(raw, id=503, minor=True)
        with mock.patch.object(gencivitai, "_request", return_value={"items": [raw, no_meta, ordinary, minor], "metadata": {"nextCursor": "next"}}) as request:
            data = gencivitai.works()
        self.assertEqual([x["id"] for x in data["items"]], [500, 501])
        work = data["items"][0]
        self.assertTrue(work["has_prompt"])
        self.assertTrue(work["has_lora"])
        self.assertEqual(work["spec"]["engine"], "ckpt:Adult_Model.safetensors")
        self.assertEqual(work["spec"]["prompt"], "adult portrait, studio light")
        self.assertEqual(work["spec"]["negative"], "blurry")
        self.assertEqual(work["spec"]["seed"], 42)
        self.assertEqual(work["spec"]["steps"], 28)
        self.assertEqual(work["spec"]["ratio"], "2:3")
        self.assertTrue(work["spec"]["adult"])
        self.assertIn("только текст", work["note"])
        self.assertFalse(data["items"][1]["has_prompt"])
        self.assertEqual(data["next_cursor"], "next")
        params = dict(request.call_args.args[1])
        self.assertEqual(params["withMeta"], "true")
        self.assertEqual(params["nsfw"], "true")

    def test_video_work_and_http_routing(self):
        raw = {"id": 600, "url": "https://image.civitai.com/video.mp4", "type": "video", "nsfw": True,
               "nsfwLevel": "Mature", "meta": {"prompt": "slow camera movement", "seed": 7}}
        with mock.patch.object(gencivitai, "_request", return_value={"items": [raw], "metadata": {}}):
            data = gencivitai.works(media_type="video", model_id=100, version_id=200)
        self.assertEqual(data["items"][0]["spec"]["kind"], "video")
        self.assertEqual(data["items"][0]["spec"]["seed"], 7)

        class Handler:
            result = None
            def _json(self, value):
                self.result = value
                return value

        h = Handler()
        with mock.patch.object(gencivitai, "works", return_value={"ok": True, "items": []}) as endpoint:
            gencivitai.handle_get(h, "/api/gen/x/civitai/works", urllib.parse.urlparse("/api/gen/x/civitai/works?type=video&model_id=100"))
        self.assertTrue(h.result["ok"])
        endpoint.assert_called_once_with(100, 0, "video", "Most Reactions", "", True)

    def test_prompt_templates_are_separated_by_adult_flag(self):
        normal = genprompts.save({"name": "Обычный", "kind": "t2i", "prompt": "кот"})
        adult = genprompts.save({"name": "Взрослый", "kind": "t2i", "prompt": "adult portrait", "adult": True})
        self.assertEqual([x["id"] for x in genprompts.listing(adult=False)], [normal["id"]])
        self.assertEqual([x["id"] for x in genprompts.listing(adult=True)], [adult["id"]])
        renamed = genprompts.save({"id": adult["id"], "name": "Взрослый 2", "kind": "t2i", "prompt": "new"})
        self.assertTrue(renamed["adult"], "редактирование не сбрасывает старый признак")
        self.assertEqual(len(genprompts.listing()), 2, "API без фильтра сохраняет совместимость")

    def test_regular_catalog_and_original_version_download(self):
        safe = sample_model(nsfw=False)
        with self.catalog([safe, sample_model(model_id=101, version_id=201)]) as request:
            data = gencivitai.models(adult=False)
        self.assertEqual([x["id"] for x in data["items"]], [100])
        self.assertFalse(data["items"][0]["adult"])
        self.assertEqual(dict(request.call_args.args[1])["nsfw"], "false")

        raw_work = {"id": 700, "url": "https://image.civitai.com/safe.jpeg", "type": "image",
                    "nsfw": False, "nsfwLevel": "None", "modelVersionIds": [200],
                    "meta": {"prompt": "a cat on a windowsill", "seed": 11}}
        with mock.patch.object(gencivitai, "_request", return_value={"items": [raw_work], "metadata": {}}) as request:
            work = gencivitai.works(adult=False)["items"][0]
        self.assertFalse(work["adult"])
        self.assertEqual(work["version_id"], 200)
        self.assertEqual(dict(request.call_args.args[1])["nsfw"], "false")

        version = dict(safe["modelVersions"][0], modelId=safe["id"], model={"name": safe["name"], "type": "Checkpoint", "nsfw": False},
                       stats=safe["stats"], status="Published")
        with mock.patch.object(gencivitai, "_request", return_value=version):
            data = gencivitai.version(200, adult=False)
        self.assertEqual(data["item"]["version"], 200)
        self.assertEqual(data["item"]["fit"]["level"], "ok")
        self.assertTrue(data["item"]["downloadable"])
        self.assertFalse(data["item"]["adult"])

    def test_template_sources_and_ambiguous_version(self):
        raw = {"id": 123, "modelVersionIds": [9, 3], "width": 2048, "height": 2048,
               "meta": {"prompt": "forest", "width": 832, "height": 1216, "seed": 2**63 + 1,
                        "resources": [{"type": "LoRA"}], "Hires upscale": 2, "Mask blur": 4}}
        work = gencivitai._work(raw, False)
        self.assertEqual(work["version_id"], 0)
        self.assertEqual(work["spec"]["seed"], str(2**63 + 1))
        source = work["spec"]["civitai"]
        self.assertTrue(source["inpaint"] and source["upscale"] and source["lora"])
        self.assertEqual((source["width"], source["height"]), (832, 1216))
        raw["meta"] = {"prompt": "cat <lora:style:0.6>", "seed": -1}
        work = gencivitai._work(raw, False)
        self.assertTrue(work["has_lora"])
        self.assertIsNone(work["spec"]["seed"])

    def test_template_graph_and_size_limits(self):
        spec = gencivitai._work({"id": 10, "meta": {"prompt": "lake", "Size": "896x1216",
                                "sampler": "DPM++ 2M SDE Karras", "steps": 28, "seed": 0}}, False)["spec"]
        source = spec["civitai"]
        engine = dict(gen.engine_by_id("animagine"), available=True, max_mp=1.2)
        with mock.patch.object(gen, "engine_by_id", return_value=engine), \
                mock.patch.object(gen, "ensure_comfy"), mock.patch.object(gen, "free_llm"), \
                mock.patch.object(gen, "_unload_other_family"), mock.patch.object(gen, "_collect"), \
                mock.patch.object(gen, "submit_and_wait", return_value=([], None)) as submit:
            job = gen.new_job("t2i", "test")
            gen.run_t2i(job, spec)
        graph = submit.call_args.args[0]
        self.assertEqual(graph["5"]["inputs"]["text"], "")
        self.assertEqual(graph["7"]["inputs"]["sampler_name"], "dpmpp_2m_sde")
        self.assertEqual(graph["7"]["inputs"]["scheduler"], "karras")
        self.assertEqual(graph["7"]["inputs"]["seed"], 0)
        self.assertEqual((job["spec"]["w"], job["spec"]["h"]), (896, 1216))
        self.assertEqual(gen._template_sampler({"sampler": "unknown"}), ("euler_ancestral", "normal"))
        for ratio, mp in [("1:1", spec["mp"]), ("3:4", 0.6)]:
            self.assertEqual(gen._template_size(source, engine, ratio, mp),
                             gen.fit_size(ratio, mp, engine["multiple"], engine["max_mp"]))
        self.assertEqual(gen._template_size(dict(source, width=99999), engine, "3:4", spec["mp"]),
                         gen.fit_size("3:4", spec["mp"], engine["multiple"], engine["max_mp"]))

    def test_static_ui_and_ci_cover_the_extension(self):
        with open(os.path.join(ROOT, "web", "gen_ext.js"), encoding="utf-8") as f:
            js = f.read()
        with open(os.path.join(ROOT, "web", "gen.js"), encoding="utf-8") as f:
            base_js = f.read()
        self.assertIn("openCivitai", js)
        self.assertIn("civitai/install", js)
        self.assertIn("prompts/save", js)
        self.assertIn("18+ во всех режимах", base_js)
        self.assertIn("ensureEngine", base_js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
