# -*- coding: utf-8 -*-
"""Тесты установщика без интернета и без реального железа: вердикт, ветки моделей, планы, config.json,
докачка с обрывами и проверкой sha256 (локальный HTTP-сервер), распаковка, оркестрация.

Запуск:  python -m unittest discover -s installer/tests -v
"""
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(HERE)
REPO = os.path.dirname(INSTALLER)
for p in (INSTALLER, REPO):
    if p not in sys.path:
        sys.path.insert(0, p)

import catalog  # noqa: E402
import core  # noqa: E402
import install  # noqa: E402
import models  # noqa: E402
import tasks  # noqa: E402
from klod import hardware as hwmod  # noqa: E402

ALL_MODELS = {m["id"] for m in models.MODELS}


def fake_hw(ram=32, vram=8, backend="cuda-12.4", variant="nvidia", gpu="NVIDIA GeForce RTX 3070 Ti"):
    g = [{"name": gpu, "vendor": "nvidia" if "nvidia" in gpu.lower() else "other", "vram_gb": vram or None,
          "integrated": False, "virtual": False, "driver": "621.40"}] if gpu else []
    return {"os": {"name": "Windows 11", "build": 22631}, "cpu": {"name": "12th Gen Intel(R) Core(TM) i5-12600K", "cores": 10, "threads": 16},
            "ram_gb": ram - 0.1, "ram_gb_round": ram, "ram_installed_gb": ram, "ram_avail_gb": ram / 2,
            "gpus": g, "gpu": gpu, "vram_gb": vram, "nvidia_driver": "621.40",
            "llama_backend": backend, "llama_reason": "", "comfy_variant": variant, "comfy_reason": "",
            "disks": [{"drive": "C:\\", "free_gb": 500, "total_gb": 1000, "media": "SSD"}]}


def opts(**kw):
    base = {"models": {"qwen3_4b", "qwen36_35b"}, "features": set(),
            "install_dir": os.path.join(tempfile.gettempdir(), "cc_test", "app"),
            "models_dir": os.path.join(tempfile.gettempdir(), "cc_test", "models"),
            "data_dir": os.path.join(tempfile.gettempdir(), "cc_test", "data"), "comfy_dir": ""}
    base.update(kw)
    return base


class HardwareAndVerdict(unittest.TestCase):
    def test_verdict_levels(self):
        for ram, vram, want in ((4, 0, 0), (8, 0, 0), (8, 6, 1), (12, 8, 1), (16, 0, 1), (16, 6, 2), (32, 8, 3),
                                (64, 16, 4), (96, 24, 5), (256, 32, 5), (32, 24, 3), (64, 8, 3)):
            self.assertEqual(hwmod.potential(fake_hw(ram, vram, gpu=("NVIDIA GeForce RTX 4090" if vram else "")))["level"], want, (ram, vram))
        P = hwmod.potential(fake_hw(4, 0, gpu=""))
        self.assertEqual(P["name"], "Ниже минимума")
        self.assertTrue(any("калькулятор" in x for x in P["points"]), P["points"])
        self.assertTrue(any("Картинки — нет" in x for x in P["points"]))
        P5 = hwmod.potential(fake_hw(256, 32))
        self.assertEqual(P5["name"], "Топ")
        self.assertTrue(all("{" not in x and "}" not in x for x in P5["points"]), "незаполненные шаблоны в тексте вердикта")
        for ram, vram, gpu in ((4, 0, ""), (8, 6, "NVIDIA GeForce GTX 1060 6GB"), (16, 0, ""), (32, 8, ""), (96, 24, "")):
            for x in hwmod.potential(fake_hw(ram, vram, gpu=gpu))["points"]:
                self.assertNotIn("{", x)
        P = hwmod.potential(fake_hw(32, 8))
        self.assertTrue(any("Qwen4-35B" in x for x in P["points"]))          # конкретика, а не общие слова
        low_disk = fake_hw(32, 8)
        low_disk["disks"] = [{"drive": "C:\\", "free_gb": 40, "total_gb": 100, "media": "HDD"}]
        pts = " ".join(hwmod.potential(low_disk)["points"])
        self.assertIn("40 ГБ", pts)
        self.assertIn("SSD не найден", pts)

    def test_cpu_score(self):
        cs = hwmod.cpu_score
        self.assertEqual(cs("12th Gen Intel(R) Core(TM) i5-12600K"), 2.3)
        self.assertEqual(cs("Intel(R) Core(TM) i7-8550U CPU @ 1.80GHz"), 1.8)
        self.assertEqual(cs("AMD Ryzen 9 7950X 16-Core Processor"), 3.3)
        self.assertEqual(cs("AMD Ryzen 3 3200G with Radeon Vega Graphics"), 1.2)
        self.assertEqual(cs("Intel(R) Celeron(R) CPU N3450 @ 1.10GHz"), 0.5)
        self.assertEqual(cs("Intel(R) Core(TM) Ultra 7 265K"), 2.7)
        self.assertIsNone(cs("Intel64 Family 6 Model 158 Stepping 10"))

    def test_backends(self):
        def g(name, driver="621.40"):
            return [{"name": name, "vendor": "nvidia", "vram_gb": 16, "integrated": False, "virtual": False, "driver": driver}]
        self.assertEqual(hwmod.llama_backend(g("NVIDIA GeForce RTX 3070 Ti"))[0], "cuda-12.4")
        self.assertEqual(hwmod.llama_backend(g("NVIDIA GeForce RTX 5090"))[0], "cuda-13.5")
        self.assertEqual(hwmod.llama_backend(g("NVIDIA GeForce RTX 5070", "572.16"))[0], "vulkan")
        self.assertEqual(hwmod.llama_backend(g("NVIDIA GeForce GTX 1060 6GB", "536.23"))[0], "vulkan")
        self.assertEqual(hwmod.llama_backend(g("NVIDIA GeForce GTX 1060 6GB"))[0], "cuda-12.4")
        amd = [{"name": "AMD Radeon RX 7900 XTX", "vendor": "amd", "vram_gb": 24, "integrated": False, "virtual": False, "driver": None}]
        self.assertEqual(hwmod.llama_backend(amd)[0], "vulkan")
        self.assertEqual(hwmod.comfy_variant(amd)[0], "amd")
        arc = [{"name": "Intel(R) Arc(TM) A770 Graphics", "vendor": "intel", "vram_gb": 16, "integrated": False, "virtual": False, "driver": None}]
        self.assertEqual(hwmod.comfy_variant(arc)[0], "intel")
        self.assertEqual(hwmod.llama_backend(arc)[0], "vulkan")
        self.assertEqual(hwmod.comfy_variant(g("NVIDIA GeForce GTX 1660 SUPER"))[0], "nvidia_cu126")
        self.assertEqual(hwmod.comfy_variant(g("NVIDIA GeForce RTX 4070"))[0], "nvidia")
        self.assertEqual(hwmod.llama_backend([])[0], "cpu")
        self.assertEqual(hwmod.comfy_variant([])[0], "nvidia")
        igpu = [{"name": "Intel(R) UHD Graphics 770", "vendor": "intel", "vram_gb": None, "integrated": True, "virtual": False, "driver": None}]
        self.assertTrue(igpu[0]["integrated"])
        self.assertEqual(hwmod.main_gpu(igpu)["name"], "Intel(R) UHD Graphics 770")

    def test_vendor_detection(self):
        self.assertEqual(hwmod._gpu_vendor("AMD Radeon RX 6800 XT", "pci\\ven_1002&dev_73bf"), "amd")
        self.assertEqual(hwmod._gpu_vendor("Intel(R) UHD Graphics 770", "pci\\ven_8086&dev_4680"), "intel")
        self.assertEqual(hwmod._gpu_vendor("NVIDIA GeForce RTX 4090", ""), "nvidia")
        self.assertEqual(hwmod._gpu_vendor("Microsoft Remote Display Adapter", ""), "other")
        self.assertTrue(hwmod._integrated("amd", "AMD Radeon(TM) Graphics"))
        self.assertFalse(hwmod._integrated("amd", "AMD Radeon RX 7800 XT"))
        self.assertFalse(hwmod._integrated("intel", "Intel(R) Arc(TM) A750 Graphics"))
        self.assertEqual(hwmod._nvidia_gen("NVIDIA GeForce RTX 5070 Ti"), 50)
        self.assertEqual(hwmod._nvidia_gen("NVIDIA RTX PRO 6000 Blackwell Workstation Edition"), 50)
        self.assertEqual(hwmod._nvidia_gen("NVIDIA RTX A4000"), 30)
        self.assertEqual(hwmod._nv_driver_from_reg("32.0.15.6140"), "561.40")

    def test_frozen_exe_gets_stdlib_of_payload(self):
        """klod/hardware.py едет в exe как данные: все её импорты должны быть явно импортированы
        в installer.py (PyInstaller не видит импорты файлов из payload)."""
        import ast
        import re
        hw = open(os.path.join(REPO, "klod", "hardware.py"), encoding="utf-8").read()
        tree = ast.parse(hw)
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        src = open(os.path.join(INSTALLER, "installer.py"), encoding="utf-8").read()
        m = re.search(r"_STDLIB_FOR_PAYLOAD = (\([^)]*\))", src)
        self.assertTrue(m, "в installer.py нет списка _STDLIB_FOR_PAYLOAD")
        listed = set(ast.literal_eval(m.group(1)))
        always = {"os", "sys", "re", "__future__"}
        missing = sorted(mods - listed - always)
        self.assertEqual(missing, [], "в klod/hardware.py появились импорты, которых нет в installer.py: %s" % missing)
        for mod in listed:
            self.assertIn("import %s" % mod, src, "модуль %s объявлен в списке, но не импортирован в installer.py" % mod)

    def test_detect_structure(self):
        hw = hwmod.detect()
        for k in ("os", "cpu", "ram_gb", "ram_gb_round", "gpus", "disks", "llama_backend", "comfy_variant"):
            self.assertIn(k, hw)
        self.assertTrue(hw["ram_gb"] > 0)
        self.assertTrue(len(hwmod.summary(hw)) >= 6)
        P = hwmod.potential(hw)
        self.assertTrue(0 <= P["level"] <= 5 and P["name"] and P["points"])

    def test_no_tiers_left(self):
        """Сэтапов больше нет: выбор — только галочки на моделях."""
        self.assertFalse(hasattr(hwmod, "TIERS"))
        src = open(os.path.join(INSTALLER, "installer.py"), encoding="utf-8").read()
        for bad in ("V[\"tier\"]", "_pg_tier", "_render_tiers", "V[\"engine\"]", "_render_features"):
            self.assertNotIn(bad, src, bad)


class Catalog(unittest.TestCase):
    def test_every_model_has_files_facts_and_engine(self):
        ids = [m["id"] for m in models.MODELS]
        self.assertEqual(len(ids), len(set(ids)), "повторяющиеся id моделей")
        for m in models.MODELS:
            self.assertGreater(len(m["items"]), 0, m["id"])
            for iid in m["items"]:
                self.assertIn(iid, catalog.SPECS, "%s: нет файла %s" % (m["id"], iid))
                self.assertTrue(catalog.item(iid)["size"] > 0, "%s: не заполнен размер %s" % (m["id"], iid))
                self.assertEqual(len(catalog.item(iid)["sha256"]), 64, "%s: нет sha256 у %s" % (m["id"], iid))
            self.assertTrue(m.get("what") and m.get("best") and m.get("vendor"), m["id"])
            self.assertIn(m["branch"], {b["id"] for b in models.BRANCHES}, m["id"])
            if m["kind"] == "image":
                self.assertIn(m["engine"], catalog.ENGINE_ITEMS, m["id"])
                self.assertEqual(catalog.ENGINE_ITEMS[m["engine"]], [i for i in m["items"] if catalog.SPECS[i].get("engine")], m["id"])
            if m["kind"] == "llm":
                self.assertIn(m["role"], ("fast", "brain"))
            f = models.facts().get(m["id"]) or {}
            self.assertTrue(f.get("censor"), "%s: не указана цензура" % m["id"])
            self.assertIn(f.get("censor_level"), ("none", "light", "moderate", "strict", "unknown"), m["id"])
            self.assertTrue(f.get("src"), "%s: нет источников" % m["id"])
            if m.get("tested") and m["kind"] != "image":       # картинки-финеты SDXL в аренах не участвуют
                self.assertTrue(f.get("bench") or f.get("probe"), "%s: у проверенной модели должны быть оценки" % m["id"])
        # каждая ветка, кроме «Ещё», содержит модели; картинок и базы — много
        self.assertGreaterEqual(len(models.models_of("base")), 8)
        self.assertGreaterEqual(len(models.models_of("image")), 6)
        self.assertEqual([m["id"] for m in models.MODELS if m["kind"] == "video"], ["wan22_i2v"])

    def test_gen_engines_match_catalog(self):
        src = open(os.path.join(REPO, "klod", "gen.py"), encoding="utf-8").read()
        for eid in catalog.ENGINE_ITEMS:
            self.assertIn('"id": "%s"' % eid, src, "в klod/gen.py нет движка %s" % eid)


class Plans(unittest.TestCase):
    def test_default_cli_studio_and_explicit_models(self):
        import installer as gui
        hw = fake_hw(64, 24)
        with mock.patch.object(gui, "_existing_config", return_value=None), mock.patch.object(core, "free_gb", return_value=500):
            with mock.patch.object(core, "normalize_selection", side_effect=AssertionError):
                plan = core.build_plan(gui.opts_from_args({"unattended": True}, hw), hw)
            self.assertTrue(gui.describe_plan(plan, mock.Mock()))
            self.assertEqual(plan["order"], ["uv"])
            self.assertEqual([s["id"] for s in plan["steps"]], ["tools", "app", "config", "python", "shortcuts"])
            custom = core.build_plan(gui.opts_from_args({"models": "qwen3_4b"}, hw), hw)
            self.assertEqual(custom["models"], {"qwen3_4b"})

    def test_small_agent_only_downloads_nothing_extra(self):
        plan = core.build_plan(opts(models={"qwen3_4b"}), fake_hw(16, 4))
        ids = plan["order"]
        self.assertIn("llm_fast", ids)
        for i in ("llm_brain", "llm_gemma4_26b", "vlm_3b", "comfy_nvidia", "ckpt_animagine", "wan_high", "ffmpeg"):
            self.assertNotIn(i, ids, i)
        self.assertEqual(plan["llama_backend"], "cuda-12.4")
        self.assertIn("llama_cuda-12.4-cudart", ids)
        self.assertEqual((plan["brain"], plan["fast"]), ("qwen3_4b", "qwen3_4b"))
        self.assertEqual(plan["runtime"], {"n_ctx": 16384, "ngl": 999, "cpu_moe": False, "fast_ctx": 16384})
        self.assertEqual(plan["features"], {"agent"})
        self.assertAlmostEqual(plan["download_gb"] * tasks.GB, sum(plan["items"][i]["size"] for i in ids), places=3)
        self.assertEqual(plan["download_by_feature"]["image"], 0)

    def test_everything(self):
        plan = core.build_plan(opts(models=set(ALL_MODELS), features={"voice", "telegram"}), fake_hw(64, 24))
        ids = plan["order"]
        self.assertEqual(ids.count("te_qwen3vl"), 1, "общий текст-энкодер качается один раз")
        for i in ("llm_brain", "llm_qwen4_35b", "llm_qwen4_35b_iq3_p1", "llm_qwen4_35b_iq3_p2", "llm_minicpm5_15b", "llm_gemma4_26b",
                  "llm_gemma4_12b", "llm_lfm3_17b", "vlm_7b", "vlm_7b_mmproj", "comfy_nvidia", "ckpt_animagine", "ckpt_noobai",
                  "ckpt_sdxl_base", "ckpt_juggernaut", "flux_schnell_fp8", "flux_dev_fp8", "ideo_dm", "ideo_vae", "ideo_magic",
                  "qwen_dm", "qwen_vae", "wan_high", "wan_low", "wan_te", "wan_vae", "wan_lora_high", "wan_lora_low", "ffmpeg",
                  "node_ComfyUI-GGUF", "node_ComfyUI-WanLightx2vScheduler"):
            self.assertIn(i, ids, i)
        self.assertEqual(len(ids), len(set(ids)))
        engine_items = sum(plan["items"][i]["size"] for i in ids if i in ("uv", "ffmpeg") or i.startswith(("llama_", "comfy_")))
        self.assertAlmostEqual(sum(plan["download_by_model"].values()) * tasks.GB + engine_items, plan["download_gb"] * tasks.GB, places=3)
        self.assertAlmostEqual(sum(plan["download_by_feature"].values()), plan["download_gb"], places=5)
        self.assertEqual(plan["models"], ALL_MODELS, "на 64 ГБ ОЗУ и 24 ГБ VRAM доступно всё")
        titles = [s["id"] for s in plan["steps"]]
        for s in ("python", "app", "config", "shortcuts", "llama", "llm", "vlm", "comfy", "nodes", "models_image", "models_video"):
            self.assertIn(s, titles, s)
        items_in_steps = [i for s in plan["steps"] for i in s["items"]]
        self.assertEqual(sorted(items_in_steps), sorted(ids), "каждый файл ровно в одном шаге")
        fit = core.disk_fit(plan)
        self.assertTrue(fit["total_gb"] > plan["download_gb"], "на диске всегда больше, чем скачать (архивы, программа, запас)")

    def test_only_images_means_only_image_models(self):
        plan = core.build_plan(opts(models={"animagine"}), fake_hw(16, 8))
        ids = plan["order"]
        self.assertIn("ckpt_animagine", ids)
        self.assertIn("comfy_nvidia", ids)
        self.assertIn("llm_fast", ids, "без языковой модели агент не работает")
        self.assertTrue(any("Без языковой модели" in n for n in plan["notes"]))
        for i in ("wan_high", "wan_te", "ideo_dm", "qwen_dm", "ckpt_noobai", "vlm_7b", "llm_brain", "ffmpeg", "node_ComfyUI-GGUF", "flux_dev_fp8"):
            self.assertNotIn(i, ids, i)
        self.assertEqual(plan["download_by_feature"]["video"], 0)
        self.assertEqual(plan["download_by_feature"]["vision"], 0)

    def test_video_needs_image_and_nodes(self):
        plan = core.build_plan(opts(models={"wan22_i2v"}), fake_hw())
        self.assertEqual(plan["features"], {"agent", "image", "video"})
        self.assertIn("animagine", plan["models"])
        self.assertIn("node_ComfyUI-GGUF", plan["order"])
        self.assertIn("comfy_nvidia", plan["order"])
        self.assertTrue(plan["need_nodes_pip"])
        self.assertTrue(any("Для видео нужна модель картинок" in n for n in plan["notes"]))

    def test_blocked_by_hardware(self):
        hw = fake_hw(16, 4)
        msel, feats, notes = core.normalize_selection({"models": {"ideogram", "animagine", "wan22_i2v", "qwen4_35b", "qwen36_35b"}}, hw)
        for gone, name in (("ideogram", "Ideogram 4.6"), ("wan22_i2v", "Wan 2.2"), ("qwen4_35b", "Qwen4-35B-A3B"), ("qwen36_35b", "Qwen3.6-35B-A3B")):
            self.assertNotIn(gone, msel, gone)
            self.assertTrue(any(n.startswith(name) and "недоступна" in n for n in notes), (name, notes))
        self.assertIn("animagine", msel)
        self.assertIn("qwen3_4b", msel)
        st = core.model_status
        self.assertEqual(st("ideogram", fake_hw(16, 24))[0], "ok")          # 24 ГБ VRAM — энкодер в видеопамяти
        self.assertEqual(st("wan22_i2v", fake_hw(32, 8))[0], "warn")
        self.assertEqual(st("wan22_i2v", fake_hw(32, 12))[0], "ok")
        self.assertEqual(st("animagine", fake_hw(32, 4))[0], "warn")
        self.assertEqual(st("ideogram", fake_hw(32, 4))[0], "blocked")
        self.assertEqual(st("flux_schnell", fake_hw(32, 4))[0], "blocked")
        self.assertEqual(st("flux_schnell", fake_hw(32, 8))[0], "warn")
        # языковые: не влезают в ОЗУ — blocked; большая без видеокарты — warn (но доступна, если ОЗУ хватает)
        self.assertEqual(st("qwen36_35b", fake_hw(16, 8))[0], "blocked")
        self.assertEqual(st("qwen36_35b", fake_hw(32, 8))[0], "warn")
        self.assertEqual(st("qwen36_35b", fake_hw(64, 0, gpu=""))[0], "warn")
        self.assertEqual(st("qwen36_35b", fake_hw(32, 0, gpu=""))[0], "warn")     # влезает в ОЗУ, но без видеокарты
        self.assertEqual(st("qwen4_35b", fake_hw(32, 8))[0], "blocked")
        self.assertEqual(st("qwen4_35b_iq3", fake_hw(32, 8))[0], "warn")
        self.assertEqual(st("qwen4_35b", fake_hw(64, 24))[0], "ok")
        self.assertEqual(st("vlm_7b", fake_hw(8, 8))[0], "blocked")
        self.assertEqual(st("lfm3_17b", fake_hw(4, 0, gpu=""))[0], "ok")
        self.assertEqual(st("qwen3_4b", fake_hw(4, 0, gpu=""))[0], "blocked")
        # совсем слабая машина: картинки только на процессоре и только если ОЗУ >= 8
        cpu = fake_hw(4, 0, gpu="")
        self.assertEqual(st("animagine", cpu)[0], "blocked")
        self.assertEqual(st("animagine", fake_hw(16, 0, gpu=""))[0], "warn")
        self.assertIn("процессор", st("animagine", fake_hw(16, 0, gpu=""))[1])
        self.assertEqual(st("qwen3_4b", fake_hw(8, 6))[0], "ok")
        self.assertEqual(st("animagine", fake_hw(8, 6))[0], "warn")     # 6 ГБ VRAM — работает, но медленнее
        self.assertEqual(st("animagine", fake_hw(8, 8))[0], "ok")
        self.assertEqual(st("wan22_i2v", fake_hw(8, 6))[0], "blocked")

    def test_existing_comfy_and_bad_path(self):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "ComfyUI"))
            os.makedirs(os.path.join(tmp, "python_embeded"))
            open(os.path.join(tmp, "ComfyUI", "main.py"), "w").close()
            open(os.path.join(tmp, "python_embeded", "python.exe"), "w").close()
            plan = core.build_plan(opts(models={"qwen3_4b", "animagine"}, comfy_dir=tmp), fake_hw())
            self.assertTrue(plan["comfy_existing"])
            self.assertNotIn("comfy_nvidia", plan["order"])
            self.assertEqual(plan["items"]["ckpt_animagine"]["final_path"], os.path.join(tmp, "ComfyUI", "models", "checkpoints", "animagine-xl-4.0.safetensors"))
            with self.assertRaises(ValueError):
                core.build_plan(opts(comfy_dir=os.path.join(tmp, "nope")), fake_hw())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cpu_only_machine(self):
        plan = core.build_plan(opts(models={"qwen3_4b"}), fake_hw(16, 0, backend="cpu", gpu=""))
        self.assertIn("llama_cpu", plan["order"])
        self.assertNotIn("llama_cpu-cudart", plan["order"])
        self.assertEqual(plan["runtime"]["ngl"], 0)

    def test_roles_and_runtime(self):
        plan = core.build_plan(opts(models={"gemma4_26b", "qwen3_4b", "minicpm5_15b", "lfm3_17b"}), fake_hw())
        self.assertEqual((plan["brain"], plan["fast"]), ("gemma4_26b", "qwen3_4b"))
        self.assertEqual(sorted(plan["custom"]), ["lfm3_17b", "minicpm5_15b"])
        plan = core.build_plan(opts(models={"lfm3_17b", "qwen36_35b", "vlm_7b"}), fake_hw(64, 48))
        self.assertEqual((plan["brain"], plan["fast"]), ("qwen36_35b", "lfm3_17b"))
        self.assertEqual(plan["custom"], [])
        self.assertEqual((plan["runtime"]["n_ctx"], plan["runtime"]["cpu_moe"], plan["runtime"]["ngl"]), (65536, False, 999))
        plan = core.build_plan(opts(models={"qwen36_35b"}), fake_hw())
        self.assertEqual((plan["brain"], plan["fast"]), ("qwen36_35b", None))
        self.assertEqual((plan["runtime"]["n_ctx"], plan["runtime"]["cpu_moe"]), (32768, True))
        plan = core.build_plan(opts(models={"qwen36_35b"}), fake_hw(32, 2))
        self.assertEqual(plan["runtime"]["ngl"], 0)
        plan = core.build_plan(opts(models={"qwen4_35b"}), fake_hw(128, 32))
        self.assertEqual((plan["runtime"]["n_ctx"], plan["runtime"]["cpu_moe"]), (65536, False))

    def test_default_selection_follows_hardware(self):
        msel, feats = core.default_selection(fake_hw())
        self.assertEqual(msel, {"qwen3_4b", "qwen36_35b", "vlm_3b", "animagine"})
        self.assertEqual(feats, {"voice"})
        msel, _ = core.default_selection(fake_hw(8, 0, gpu=""))
        self.assertEqual(msel, {"qwen3_4b"}, "без видеокарты по умолчанию не подкладываем зрение и картинки на процессоре")
        msel, _ = core.default_selection(fake_hw(16, 6))
        self.assertEqual(msel, {"qwen3_4b", "vlm_3b"}, "16 ГБ ОЗУ: мозг не влезает; зрение без предупреждений — подкладываем, картинки с предупреждением — нет")
        msel, _ = core.default_selection(fake_hw(4, 0, gpu=""))
        self.assertEqual(msel, {"lfm3_17b"}, "на 4 ГБ ОЗУ остаётся только крошечная модель")
        for mid in msel:
            self.assertNotEqual(core.model_status(mid, fake_hw(8, 0, gpu=""))[0], "blocked")

    def test_ready_setups_and_unsupported_pc(self):
        self.assertEqual(core.recommended_setup(fake_hw(4, 0, gpu="")), "minimum")
        self.assertEqual(core.recommended_setup(fake_hw(16, 0, gpu="")), "office")
        self.assertEqual(core.recommended_setup(fake_hw(16, 8)), "mainstream")
        self.assertEqual(core.recommended_setup(fake_hw(32, 8)), "creator")
        self.assertEqual(core.recommended_setup(fake_hw(64, 16)), "studio")
        for setup in core.SETUPS:
            self.assertTrue(setup["models"])
            self.assertGreater(core.setup_status(setup["id"], fake_hw(96, 24))["models_gb"], 0)
        weak = fake_hw(2, 0, gpu="")
        self.assertIn("Обновите компьютер", core.unsupported_reason(weak))
        self.assertFalse(core.setup_status("minimum", weak)["available"])
        with self.assertRaisesRegex(ValueError, "Обновите компьютер"):
            core.build_plan(opts(models={"lfm3_17b"}), weak)
        pentium = fake_hw(4, 0, gpu="")
        pentium["cpu"]["name"] = "Intel(R) Pentium(R) CPU N4200"
        self.assertIn("не потянет", core.unsupported_reason(pentium))
        self.assertIn("ниже минимума", hwmod.potential(pentium)["head"])
        with self.assertRaisesRegex(ValueError, "не потянет"):
            core.build_plan(opts(models={"lfm3_17b"}), pentium)

    def test_drive_root_paths_get_subfolders(self):
        plan = core.build_plan(opts(install_dir="D:\\", models_dir="D:/", data_dir="D:\\"), fake_hw())
        expected = {"install_dir": os.path.join("D:\\", "CloneCode"),
                    "models_dir": os.path.join("D:\\", "CloneCode", "models"),
                    "data_dir": os.path.join("D:\\", "CloneCode", "data")}
        for key, want in expected.items():
            self.assertEqual(plan[key], want)
            self.assertEqual(core.path_problems(key, "D:\\"), [])
        custom = os.path.join("D:\\", "Apps", "CloneCode")
        self.assertEqual(core.normalize_dir("install_dir", custom), custom)

    def test_python_and_disk_check_follow_install_drive(self):
        plan = core.build_plan(opts(install_dir="B:\\CloneCode", models_dir="B:\\CloneCode\\models",
                                    data_dir="B:\\CloneCode\\data"), fake_hw())
        self.assertEqual(core.py_home_dir(plan["install_dir"]), os.path.join("B:\\CloneCode", "tools", "python"))
        with mock.patch.object(core, "free_gb", return_value=500.0):
            fit = core.disk_fit(plan)
        self.assertEqual(fit["drive_py"], fit["drive_program"])
        self.assertEqual(fit["drive_program"], "B:\\")
        self.assertTrue(fit["fits"])

    def test_same_drive_space_is_checked_as_a_sum(self):
        plan = core.build_plan(opts(install_dir="B:\\CloneCode", models_dir="B:\\CloneCode\\models"), fake_hw())
        plan["disk_models_gb"] = 40.0
        plan["disk_install_gb"] = 2.0
        with mock.patch.object(core, "free_gb", return_value=41.0):
            fit = core.disk_fit(plan)
        self.assertFalse(fit["fits"])
        self.assertGreater(fit["missing_gb"], 2.0)
        with mock.patch.object(core, "free_gb", return_value=44.0):
            self.assertTrue(core.disk_fit(plan)["fits"])

    def test_path_problems_and_disk_fit(self):
        plan = core.build_plan(opts(), fake_hw())
        with mock.patch.object(core, "free_gb", return_value=500.0):
            self.assertEqual(core.path_problems("install_dir", "C:\\", plan), [])
        self.assertTrue(core.path_problems("install_dir", "relative\\path", plan))
        self.assertTrue(core.path_problems("install_dir", "", plan))
        tmp = tempfile.gettempdir()
        fit = core.disk_fit(dict(plan, models_dir=os.path.join(tmp, "cc"), install_dir=os.path.join(tmp, "cc")))
        for k in ("models_gb", "need_models_gb", "program_gb", "py_gb", "free_models", "free_program", "free_py",
                  "drive_models", "drive_program", "ok_models", "ok_program", "ok_py", "fits", "missing_gb", "total_gb"):
            self.assertIn(k, fit)
        self.assertEqual(fit["fits"], fit["ok_models"] and fit["ok_program"] and fit["ok_py"])
        probs = core.path_problems("models_dir", os.path.join(tmp, "cc"), plan)
        self.assertEqual(bool(probs), not fit["ok_models"])
        self.assertEqual(core.path_problems("data_dir", os.path.join(tmp, "cc"), plan), [])
        # не хватает места — план не проходит и ошибка понятная
        fake = dict(fit, ok_models=False)
        try:
            real = core.free_gb
            core.free_gb = lambda p: 0.0
            probs = core.path_problems("models_dir", os.path.join(tmp, "cc"), plan)
            self.assertTrue(probs and "свободно" in probs[0] and "уберите модели" in probs[0], probs)
        finally:
            core.free_gb = real


class Config(unittest.TestCase):
    def test_studio_update_preserves_image_only_installation(self):
        fresh = core.make_config(core.build_plan(opts(local_only=True, tg_token="unused"), fake_hw()))
        self.assertFalse(fresh["telegram_token"])
        existing = dict(fresh, comfy_dir="portable", features={"agent": False, "image": True},
                        installed={"models": ["animagine"], "version": "old"})
        updated = core.merge_config(existing, fresh)
        self.assertEqual(updated["features"], existing["features"])
        self.assertEqual(updated["comfy_dir"], "portable")
        self.assertEqual(updated["installed"]["models"], ["animagine"])
        self.assertEqual(updated["installed"]["version"], catalog.APP_VERSION)

    def test_fresh_config(self):
        plan = core.build_plan(opts(models={"qwen3_4b", "qwen36_35b", "vlm_3b", "animagine", "wan22_i2v"}, features={"telegram"}, tg_token="123:ABC"), fake_hw())
        cfg = core.make_config(plan)
        self.assertTrue(os.path.isabs(cfg["llama_server"]))
        self.assertTrue(cfg["llama_server"].endswith(os.path.join("llama.cpp", "llama-server.exe")))
        self.assertEqual(cfg["fast_model"], plan["items"]["llm_fast"]["final_path"])
        self.assertEqual(cfg["brain_model"], plan["items"]["llm_brain"]["final_path"])
        self.assertEqual(cfg["n_ctx"], 32768)
        self.assertTrue(cfg["brain_cpu_moe"])
        self.assertEqual(cfg["ngl"], 999)
        self.assertEqual(cfg["image_checkpoint"], "animagine-xl-4.0.safetensors")
        self.assertEqual(cfg["telegram_token"], "123:ABC")
        self.assertEqual(cfg["features"], {"agent": True, "vision": True, "image": True, "video": True, "voice": False, "telegram": True})
        self.assertEqual(cfg["projects"]["main"]["path"], plan["data_dir"])
        self.assertFalse(cfg["telegram_public"])
        self.assertEqual(cfg["civitai_api"], "https://civitai.red")
        self.assertEqual(cfg["installed"]["models"], sorted(["qwen3_4b", "qwen36_35b", "vlm_3b", "animagine", "wan22_i2v"]))
        self.assertEqual(cfg["installed"]["brain"], "Qwen3.6-35B-A3B")
        self.assertEqual(cfg["installed"]["fast"], "Qwen3-4B-Instruct-2507")
        self.assertNotIn("tier", cfg["installed"])
        self.assertEqual(cfg["custom_models"], {})

    def test_small_config_custom_models_and_big_vram(self):
        plan = core.build_plan(opts(models={"qwen3_4b", "vlm_7b"}), fake_hw())
        cfg = core.make_config(plan)
        self.assertEqual(cfg["brain_model"], cfg["fast_model"], "одна модель: мозг = быстрая")
        self.assertIn("Qwen2.5-VL-7B", cfg["vlm_model"])
        self.assertEqual(cfg["image_checkpoint"], "")
        self.assertEqual(cfg["n_ctx"], 16384)
        self.assertFalse(cfg["brain_cpu_moe"])
        self.assertFalse(cfg["features"]["image"])
        plan = core.build_plan(opts(models={"gemma4_26b", "qwen3_4b", "minicpm5_15b"}), fake_hw())
        cfg = core.make_config(plan)
        self.assertEqual(list(cfg["custom_models"]), ["MiniCPM5-15B-A2.5B"])
        self.assertTrue(os.path.isfile(cfg["custom_models"]["MiniCPM5-15B-A2.5B"]) or cfg["custom_models"]["MiniCPM5-15B-A2.5B"].endswith("MiniCPM5-15B-A2.5B-Q4_K_M.gguf"))
        self.assertEqual(cfg["features"]["vision"], False)
        plan = core.build_plan(opts(models={"qwen4_35b"}), fake_hw(128, 32))
        cfg = core.make_config(plan)
        self.assertFalse(cfg["brain_cpu_moe"])
        self.assertEqual(cfg["n_ctx"], 65536)
        self.assertEqual(cfg["fast_model"], "", "быстрая модель не отмечена — агент работает только на мозге")

    def test_merge_keeps_personal(self):
        plan = core.build_plan(opts(), fake_hw())
        fresh = core.make_config(plan)
        old = dict(fresh, telegram_token="T", owner_id=42, telegram_public=True, model_mode="brain",
                   projects={"main": {"path": "x"}, "work": {"path": "y"}}, active_project="work", brain_model="OLD")
        out = core.merge_config(old, core.make_config(core.build_plan(opts(models={"qwen3_4b"}), fake_hw())))
        self.assertEqual(out["telegram_token"], "T")
        self.assertEqual(out["owner_id"], 42)
        self.assertEqual(out["projects"], old["projects"])
        self.assertEqual(out["active_project"], "work")
        self.assertNotEqual(out["brain_model"], "OLD", "пути моделей — из нового плана")
        self.assertFalse(out["features"]["vision"], "функции — из нового плана")


class RangeHandler(http.server.BaseHTTPRequestHandler):
    payload = b""
    sha = ""
    drop_after = None            # (байт, число обрывов): оборвать первые GET после N байт
    no_etag = False
    cdn_etag = None              # имитация Hugging Face: /resolve -> 302 с X-Linked-Etag, /cdn -> другой ETag
    plain_etag = None           # имитация codeload.github.com: обычный ETag (64 hex), не равный sha256
    dropped = 0
    gated = False
    ranges = []
    hits = 0

    def log_message(self, *a):
        pass

    def _headers(self, code, length):
        self.send_response(code)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(length))
        if self.cdn_etag:
            self.send_header("ETag", '"%s"' % self.cdn_etag)      # как у CDN Hugging Face: другой хеш
        elif self.plain_etag:
            self.send_header("ETag", '"%s"' % self.plain_etag)    # как у codeload.github.com: хеш представления
        elif not self.no_etag:
            self.send_header("X-Linked-Etag", '"%s"' % self.sha)  # как у huggingface.co: sha256 LFS-файла
            self.send_header("ETag", '"%s"' % ("cd" * 32))        # обычный ETag — НЕ sha256, проверке не подлежит
        if self.gated:
            self.send_header("X-Error-Code", "GatedRepo")
        self.end_headers()

    def do_HEAD(self):
        if self.gated:
            self._headers(401, 0)
            return
        if self.cdn_etag and self.path == "/resolve":
            self.send_response(302)
            self.send_header("Location", "/cdn")
            self.send_header("X-Linked-Etag", '"%s"' % self.sha)
            self.send_header("X-Linked-Size", str(len(self.payload)))
            self.end_headers()
            return
        self._headers(200, len(self.payload))

    def do_GET(self):
        type(self).hits += 1
        if self.gated:
            self._headers(401, 0)
            return
        rng = self.headers.get("Range")
        start = 0
        if rng:
            type(self).ranges.append(rng)
            start = int(rng.split("=")[1].split("-")[0])
        body = self.payload[start:]
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        if rng:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(self.payload) - 1, len(self.payload)))
        self.end_headers()
        if self.drop_after is not None and type(self).dropped < self.drop_after[1]:
            type(self).dropped += 1
            self.wfile.write(body[:self.drop_after[0]])
            self.wfile.flush()
            self.close_connection = True
            return
        self.wfile.write(body)


class Server:
    def __init__(self):
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), RangeHandler)
        self.port = self.srv.server_address[1]
        self.url = "http://127.0.0.1:%d/file.bin" % self.port
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.t.start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


class Download(unittest.TestCase):
    def setUp(self):
        tasks._sleep = lambda *a: None            # без пауз между попытками
        self.data = os.urandom(3 * 1024 * 1024 + 123)
        RangeHandler.payload = self.data
        RangeHandler.sha = hashlib.sha256(self.data).hexdigest()
        RangeHandler.drop_after = None
        RangeHandler.dropped = 0
        RangeHandler.no_etag = False
        RangeHandler.cdn_etag = None
        RangeHandler.plain_etag = None
        RangeHandler.gated = False
        RangeHandler.ranges = []
        RangeHandler.hits = 0
        self.srv = Server()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def src(self, sha=True, size=True):
        return [{"url": self.srv.url, "size": len(self.data) if size else 0, "sha256": RangeHandler.sha if sha else ""}]

    def test_plain_download_with_hash(self):
        dest = os.path.join(self.tmp, "a", "file.bin")
        prog = []
        n, new = tasks.download(self.src(), dest, progress=lambda d, t, s, **k: prog.append(d))
        self.assertTrue(new)
        self.assertEqual(n, len(self.data))
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)
        self.assertFalse(os.path.exists(dest + ".part"))
        self.assertEqual(prog[-1], len(self.data))
        n2, new2 = tasks.download(self.src(), dest)
        self.assertFalse(new2, "повторно не качает")
        n3, new3 = tasks.download(self.src(), dest, verify_existing=True)
        self.assertFalse(new3)

    def test_probe_connection_reset_is_retried(self):
        dest = os.path.join(self.tmp, "file.bin")
        real_probe = tasks.probe
        calls = []

        def flaky_probe(url, headers=None, timeout=40):
            calls.append(url)
            if len(calls) <= 2:
                raise urllib.error.URLError(ConnectionResetError(10054, "Удалённый хост принудительно разорвал подключение"))
            return real_probe(url, headers, timeout)

        with mock.patch.object(tasks, "probe", side_effect=flaky_probe):
            n, new = tasks.download(self.src(), dest)
        self.assertTrue(new)
        self.assertEqual(n, len(self.data))
        self.assertEqual(len(calls), 2)
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_download_failure_switches_source_and_resumes(self):
        dest = os.path.join(self.tmp, "file.bin")
        RangeHandler.drop_after = (len(self.data) // 3, 1)
        src = self.src()[0]
        n, new = tasks.download([src, dict(src)], dest, attempts=1)
        self.assertTrue(new)
        self.assertEqual(n, len(self.data))
        self.assertEqual(RangeHandler.dropped, 1)
        self.assertEqual(RangeHandler.ranges, ["bytes=%d-" % (len(self.data) // 3)])
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_windows_fallback_resumes_and_checks_hash(self):
        src = dict(self.src()[0], url=catalog.item("llm_brain")["url"])
        dest = Path(self.tmp) / "model.gguf"
        part = Path(str(dest) + ".part")
        part.write_bytes(self.data[:137])
        def resume(url, path, total, *args):
            self.assertEqual(url, src["url"])
            self.assertEqual(Path(path).read_bytes(), self.data[:137])
            with open(path, "ab") as f:
                f.write(self.data[137:])
            return True
        reset = urllib.error.URLError(ConnectionResetError(10054, "reset"))
        with mock.patch.object(tasks, "_open", side_effect=reset), \
                mock.patch.object(tasks, "_windows_download", side_effect=resume) as fallback:
            tasks.download([src], str(dest))
        fallback.assert_called_once()
        self.assertEqual(dest.read_bytes(), self.data)

    def test_double_reset_stops_each_host_without_losing_partial(self):
        src = dict(self.src()[0], url=catalog.item("llm_brain")["url"])
        dest = os.path.join(self.tmp, "model.gguf")
        part = Path(dest + ".part")
        part.write_bytes(self.data[:137])
        reset = urllib.error.URLError(ConnectionResetError(10054, "reset"))
        with mock.patch.object(tasks, "HF_MIRROR", "https://hf-mirror.com"), \
                mock.patch.object(tasks, "_open", side_effect=reset) as requests, \
                mock.patch.object(tasks, "_windows_download", return_value=False) as fallback:
            for token, count in (("", 4), ("private", 2)):
                requests.reset_mock()
                with self.assertRaisesRegex(tasks.InstallError, "10054"):
                    tasks.download([src], dest, token=token)
                self.assertEqual(sum(call.args[0].get_method() == "GET" for call in requests.call_args_list), count)
                self.assertEqual(part.read_bytes(), self.data[:137])
        fallback.assert_called_once()

    def test_import_offline_checks_content_and_keeps_partial(self):
        dest = Path(self.tmp) / "model.gguf"
        source = Path(self.tmp) / "модель.gguf"
        part = Path(str(dest) + ".part")
        part.write_bytes(b"partial")
        item = dict(catalog.item("llm_brain"), size=len(self.data), sha256=RangeHandler.sha, final_path=str(dest))
        job = install.Installer({"items": {"llm_brain": item}},
                                options={"local_files": {"llm_brain": str(source)}})
        with mock.patch.object(tasks, "download", side_effect=AssertionError):
            source.write_bytes(bytes(len(self.data)))
            with self.assertRaisesRegex(tasks.InstallError, "SHA-256"):
                job.fetch_items(["llm_brain"])
            self.assertFalse(dest.exists())
            self.assertEqual(part.read_bytes(), b"partial")
            source.write_bytes(self.data)
            job.fetch_items(["llm_brain"])
        self.assertEqual(dest.read_bytes(), source.read_bytes())
        self.assertEqual(job.downloaded, 0)

    def test_public_hf_mirror_never_gets_token(self):
        src = {"url": "https://huggingface.co/owner/model/resolve/main/file.gguf", "size": 10, "sha256": "a" * 64}
        with mock.patch.object(tasks, "HF_MIRROR", "https://hf-mirror.com"):
            public = tasks._with_hf_mirror([src], "")
            private = tasks._with_hf_mirror([src], "secret")
        self.assertEqual([s["url"] for s in public], [src["url"], src["url"].replace("huggingface.co", "hf-mirror.com")])
        self.assertEqual(private, [src])
        self.assertNotIn("Authorization", str(public))

    def test_studio_without_hugging_face(self):
        for ram in (8, 16, 32):
            plan = core.build_plan(opts(local_only=True), fake_hw(ram))
            self.assertEqual(plan["order"], ["uv"])
            self.assertFalse(plan["models"])
            config = core.make_config(plan)
            self.assertFalse(config["features"]["agent"])
            self.assertFalse(config["brain_model"])
            self.assertFalse(core.merge_config({"brain_model": "missing.gguf"}, config)["brain_model"])
            self.assertEqual(core.merge_config({"brain_model": __file__}, config)["brain_model"], __file__)

    def test_head_reset_then_interrupted_get(self):
        dest = os.path.join(self.tmp, "file.bin")
        RangeHandler.drop_after = (len(self.data) // 3, 1)
        with mock.patch.object(tasks, "probe", side_effect=urllib.error.URLError("reset")):
            tasks.download(self.src(), dest, attempts=2)
        with open(dest, "rb") as file:
            self.assertEqual(file.read(), self.data)
        self.assertEqual(RangeHandler.hits, 2)

    def test_head_reset_falls_back_to_direct_get(self):
        dest = os.path.join(self.tmp, "file.bin")
        with mock.patch.object(tasks, "probe", side_effect=urllib.error.URLError(
                ConnectionResetError(10054, "Удалённый хост принудительно разорвал подключение"))):
            n, new = tasks.download(self.src(), dest, attempts=1)
        self.assertTrue(new)
        self.assertEqual(n, len(self.data))
        self.assertEqual(RangeHandler.hits, 1)
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_resume_after_connection_drop(self):
        dest = os.path.join(self.tmp, "file.bin")
        RangeHandler.drop_after = (len(self.data) // 3, 2)      # оборвать первые 2 попытки
        n, new = tasks.download(self.src(), dest)
        self.assertEqual(n, len(self.data))
        self.assertEqual(RangeHandler.dropped, 2)
        self.assertEqual(len(RangeHandler.ranges), 2, "после обрыва — докачка с места (Range)")
        self.assertEqual(RangeHandler.ranges[0], "bytes=%d-" % (len(self.data) // 3))
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_cancel_keeps_part_and_resumes(self):
        dest = os.path.join(self.tmp, "file.bin")
        RangeHandler.payload = os.urandom(24 * 1024 * 1024)
        RangeHandler.sha = hashlib.sha256(RangeHandler.payload).hexdigest()
        part = dest + ".part"

        def cancel():                      # как только на диске появились байты — стоп
            return os.path.isfile(part) and os.path.getsize(part) > 0

        with self.assertRaises(tasks.Cancelled):
            tasks.download(self.src(), dest, cancel=cancel)
        have = os.path.getsize(part)
        self.assertGreater(have, 0)
        self.assertLess(have, len(RangeHandler.payload))
        n, new = tasks.download(self.src(), dest)
        self.assertTrue(new)
        self.assertEqual(n, len(RangeHandler.payload))
        self.assertEqual(RangeHandler.ranges, ["bytes=%d-" % have])
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_stale_catalog_fails_fast(self):
        dest = os.path.join(self.tmp, "file.bin")
        bad = [{"url": self.srv.url, "size": len(self.data), "sha256": "0" * 64}]
        with self.assertRaises(tasks.InstallError) as cm:
            tasks.download(bad, dest)
        self.assertIn("изменился", str(cm.exception))
        self.assertEqual(RangeHandler.hits, 0, "сравнение по ETag до загрузки — трафик не тратится")

    def test_hash_mismatch_redownloads_once(self):
        dest = os.path.join(self.tmp, "file.bin")
        RangeHandler.no_etag = True
        bad = [{"url": self.srv.url, "size": len(self.data), "sha256": "0" * 64}]
        with self.assertRaises(tasks.InstallError):
            tasks.download(bad, dest)
        self.assertEqual(RangeHandler.hits, 2, "хеш не сошёлся — одна повторная попытка с нуля, затем ошибка")
        self.assertFalse(os.path.exists(dest))
        self.assertFalse(os.path.exists(dest + ".part"))

    def test_wrong_catalog_size_ok_if_sha_matches(self):
        dest = os.path.join(self.tmp, "file.bin")
        n, _ = tasks.download([{"url": self.srv.url, "size": 1, "sha256": RangeHandler.sha}], dest)
        self.assertEqual(n, len(self.data))

    def test_gated_without_token(self):
        RangeHandler.gated = True
        with self.assertRaises(tasks.GatedError) as cm:
            tasks.download(self.src(), os.path.join(self.tmp, "g.bin"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "g.bin")))
        self.assertIsInstance(cm.exception.page, str)

    def test_hf_style_redirect_uses_linked_etag(self):
        """Hugging Face: на /resolve приходит X-Linked-Etag (sha256 LFS), на CDN — другой хеш (xet).
        Каталог сверяется именно с sha256, иначе любая модель «изменилась»."""
        RangeHandler.cdn_etag = "ab" * 32
        url = self.srv.url.replace("/file.bin", "/resolve")
        dest = os.path.join(self.tmp, "file.bin")
        n, new = tasks.download([{"url": url, "size": len(self.data), "sha256": RangeHandler.sha}], dest)
        self.assertTrue(new)
        self.assertEqual(n, len(self.data))
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_generic_etag_is_not_a_checksum(self):
        """codeload.github.com (архивы нод) отдаёт ETag — хеш представления, а не sha256 содержимого.
        Если принять его за контрольную сумму, архив «повреждён» после каждой загрузки."""
        dest = os.path.join(self.tmp, "node.zip")
        RangeHandler.plain_etag = "ab" * 32
        n, new = tasks.download(self.src(), dest)
        self.assertTrue(new)
        self.assertEqual(n, len(self.data))
        with open(dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), RangeHandler.sha)

    def test_all_sources_dead(self):
        dead = [{"url": "http://127.0.0.1:9/x.bin", "size": 0, "sha256": ""}]
        with mock.patch.object(tasks, "_open", side_effect=ConnectionRefusedError()), self.assertRaises(tasks.InstallError):
            tasks.download(dead, os.path.join(self.tmp, "d.bin"))


class ExtractAndRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_zip_strip_top(self):
        src = os.path.join(self.tmp, "repo-sha")
        os.makedirs(os.path.join(src, "sub"))
        with open(os.path.join(src, "a.txt"), "w") as f:
            f.write("hi")
        with open(os.path.join(src, "sub", "b.txt"), "w") as f:
            f.write("bb")
        arc = os.path.join(self.tmp, "t.zip")
        with zipfile.ZipFile(arc, "w") as z:
            for dp, dn, fn in os.walk(src):
                for f in fn:
                    z.write(os.path.join(dp, f), os.path.relpath(os.path.join(dp, f), self.tmp))
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        tasks.extract_zip(arc, out, strip_top=True)
        self.assertTrue(os.path.isfile(os.path.join(out, "a.txt")))
        self.assertTrue(os.path.isfile(os.path.join(out, "sub", "b.txt")))
        self.assertFalse(os.path.isdir(os.path.join(out, "repo-sha")))
        bad = os.path.join(self.tmp, "bad.zip")
        with open(bad, "wb") as f:
            f.write(b"PK\x03\x04garbage")
        with self.assertRaises(tasks.InstallError):
            tasks.extract_zip(bad, os.path.join(self.tmp, "o2"))

    @unittest.skipUnless(os.name == "nt", "7zr.exe — только Windows")
    def test_7z_roundtrip_and_corrupt(self):
        exe = install.Installer({"steps": [], "install_dir": self.tmp}).sevenzip()
        self.assertTrue(os.path.isfile(exe), exe)
        src = os.path.join(self.tmp, "src", "папка")
        os.makedirs(src)
        with open(os.path.join(src, "файл.txt"), "wb") as f:
            f.write(os.urandom(50000))
        arc = os.path.join(self.tmp, "t.7z")
        r = subprocess.run([exe, "a", "-bso0", "-bsp0", arc, os.path.join(src, "*")], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        out = os.path.join(self.tmp, "out")
        tasks.extract_7z(arc, out, exe)
        with open(os.path.join(out, "файл.txt"), "rb") as f1, open(os.path.join(src, "файл.txt"), "rb") as f2:
            self.assertEqual(f1.read(), f2.read())
        with open(arc, "rb") as f:
            head = f.read(1500)
        bad = os.path.join(self.tmp, "bad.7z")
        with open(bad, "wb") as f:
            f.write(head)
        with self.assertRaises(tasks.InstallError):
            tasks.extract_7z(bad, os.path.join(self.tmp, "o2"), exe)

    def test_setup_python_uses_only_install_dir(self):
        install_dir = os.path.join(self.tmp, "chosen")
        calls = []

        def fake_run(cmd, **kw):
            calls.append((cmd, kw))
            if "venv" in cmd:
                py = os.path.join(install_dir, ".venv", "Scripts", "python.exe")
                os.makedirs(os.path.dirname(py), exist_ok=True)
                open(py, "w").close()
            return 0, []

        with mock.patch.object(tasks, "run_cmd", side_effect=fake_run):
            py = tasks.setup_python(os.path.join(self.tmp, "uv.exe"), install_dir)
        self.assertTrue(py.startswith(install_dir))
        install_cmd = calls[0][0]
        self.assertIn("--no-bin", install_cmd)
        self.assertIn("--no-registry", install_cmd)
        self.assertIn("--managed-python", calls[1][0])
        for cmd, kw in calls:
            env = kw["env"]
            for key in ("UV_PYTHON_INSTALL_DIR", "UV_CACHE_DIR", "TMP", "TEMP"):
                self.assertTrue(env[key].startswith(install_dir), (cmd, key, env[key]))
        self.assertNotIn("%APPDATA%", str(calls))

    def test_run_cmd_and_cancel(self):
        rc, out = tasks.run_cmd([sys.executable, "-c", "import sys; print('привет'); sys.exit(3)"])
        self.assertEqual(rc, 3)
        self.assertEqual(out[-1], "привет")
        flag = {"v": False}

        def cancel():
            flag["v"] = not flag["v"]       # сработает на первом же опросе
            return flag["v"]

        with self.assertRaises(tasks.Cancelled):
            tasks.run_cmd([sys.executable, "-c", "import time; time.sleep(30)"], cancel=cancel)
        with self.assertRaises(tasks.InstallError):
            tasks.run_cmd([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
        self.assertTrue(all(ord(c) < 128 for c in tasks._PS_SHORTCUT), "ps1 — только ASCII")
        f = tasks.shell_folders()
        self.assertTrue(os.path.isdir(f["desktop"]))
        self.assertIn("Startup", f["startup"])

    def test_marker_exists(self):
        base = {"src": "hf", "size": 10}
        it = dict(base, kind="file", final_path=os.path.join(self.tmp, "m.bin"))
        self.assertFalse(tasks.marker_exists(it))
        with open(it["final_path"], "wb") as f:
            f.write(b"0123456789")
        self.assertTrue(tasks.marker_exists(it))
        with open(it["final_path"], "wb") as f:
            f.write(b"012345678")
        self.assertFalse(tasks.marker_exists(it), "не тот размер — файл битый/недокачанный")
        it = dict(base, kind="zip", dest="llama", dest_path=os.path.join(self.tmp, "llama"))
        os.makedirs(it["dest_path"])
        self.assertFalse(tasks.marker_exists(it))
        open(os.path.join(it["dest_path"], "llama-server.exe"), "w").close()
        self.assertTrue(tasks.marker_exists(it))


class Orchestration(unittest.TestCase):
    """Весь прогон Installer с подменённой сетью/Python/распаковкой: порядок шагов, config.json, payload."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.calls = []
        folders = {k: os.path.join(self.tmp, k) for k in ("desktop", "programs", "startup")}
        self.enterContext(mock.patch.object(tasks, "shell_folders", return_value=folders))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_shortcut_icon_follows_content(self):
        plan = {"install_dir": self.tmp, "features": {"agent"}}
        with mock.patch.object(tasks, "make_shortcut") as shortcut:
            paths = []
            for content in (b"original", b"original", b"changed"):
                with open(os.path.join(self.tmp, "icon.ico"), "wb") as icon:
                    icon.write(content)
                install.Installer(plan).step_shortcuts({})
                self.assertEqual(shortcut.call_count, 2)
                desktop, menu = shortcut.call_args_list
                self.assertEqual(desktop.args[4], menu.args[4])
                paths.append(desktop.args[4])
                with open(paths[-1], "rb") as saved:
                    self.assertEqual(saved.read(), content)
                shortcut.reset_mock()
            self.assertEqual(paths[0], paths[1])
            self.assertNotEqual(paths[1], paths[2])

    def test_local_reinstall_preserves_telegram_shortcuts(self):
        plan = {"install_dir": self.tmp, "features": set()}
        with mock.patch.object(tasks, "make_shortcut"), mock.patch.object(tasks, "remove_file") as remove:
            install.Installer(plan).step_shortcuts({})
            remove.assert_not_called()

    def test_full_run_offline(self):
        plan = core.build_plan(opts(models={"qwen3_4b", "vlm_3b", "animagine"},
                                   install_dir=os.path.join(self.tmp, "app"), models_dir=os.path.join(self.tmp, "models"),
                                   data_dir=os.path.join(self.tmp, "data"), tg_token=""), fake_hw(16, 8))
        inst = install.Installer(plan, ui=install.NullUI(), options={"shortcuts_desktop": False, "shortcuts_startmenu": False})
        orig = (tasks.download, tasks.extract_zip, tasks.extract_7z, tasks.setup_python)
        self.dl, self.ex = [], []

        def fake_download(sources, dest, **kw):
            self.dl.append(os.path.basename(dest))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(b"x" * 16)
            return 16, True

        def marker(dest, names):
            os.makedirs(os.path.dirname(os.path.join(dest, names[0])), exist_ok=True)
            for n in names:
                open(os.path.join(dest, n), "w").close()

        def fake_extract(arc, dest, *_a, **kw):
            self.ex.append(os.path.basename(dest))
            if "cudart" in os.path.basename(arc):
                marker(dest, ["cudart64_12.dll"])
            elif os.path.basename(dest) == "llama.cpp":
                marker(dest, ["llama-server.exe"])
            elif os.path.basename(dest) == "uv":
                marker(dest, ["uv.exe"])
            else:
                marker(dest, [os.path.join("ComfyUI_windows_portable", "ComfyUI", "main.py")])

        def fake_python(uv, install_dir, **kw):
            self.ex.append("python")
            return os.path.join(install_dir, ".venv", "Scripts", "python.exe")

        tasks.download, tasks.extract_zip, tasks.extract_7z, tasks.setup_python = fake_download, fake_extract, fake_extract, fake_python
        try:
            res = inst.run()
        finally:
            tasks.download, tasks.extract_zip, tasks.extract_7z, tasks.setup_python = orig
        # порядок: инструменты -> Python -> приложение -> config -> движки -> модели
        self.assertEqual(self.ex[0], "uv")
        self.assertEqual(self.ex[1], "python")
        self.assertEqual(self.ex[2:], ["llama.cpp", "llama.cpp", "ComfyUI"])
        # отмечены агент + зрение + одна модель картинок — скачано только это
        self.assertEqual([d for d in self.dl if not d.startswith("_dl_")], ["Huihui-Qwen3-4B-Instruct-2507-abliterated-Q4_K_M.gguf",
                                   "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf", "mmproj-f16.gguf", "animagine-xl-4.0.safetensors"])
        self.assertFalse(any(n.startswith("Wan") or "ideogram" in n or "35B" in n or "flux" in n for n in self.dl))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "app", "klod.py")))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "app", "web")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "app", "vendor", "make_video.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "app", "config.example.json")))
        self.assertFalse(os.path.isfile(os.path.join(self.tmp, "app", "tests", "x")))
        with open(os.path.join(self.tmp, "app", "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual(cfg["installed"]["models"], ["animagine", "qwen3_4b", "vlm_3b"])
        self.assertNotIn("tier", cfg["installed"])
        self.assertTrue(cfg["features"]["image"])
        self.assertFalse(cfg["features"]["voice"])
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "data", "sessions")))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "models", "ComfyUI", "ComfyUI_windows_portable", "ComfyUI", "models", "loras")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "app", "Uninstall Clone Code.bat")))
        self.assertEqual(res["models"], ["animagine", "qwen3_4b", "vlm_3b"])
        self.assertEqual(res["features"], ["agent", "image", "vision"])

    def test_rerun_skips_existing(self):
        plan = core.build_plan(opts(models={"qwen3_4b"}, install_dir=os.path.join(self.tmp, "app"),
                                   models_dir=os.path.join(self.tmp, "models"), data_dir=os.path.join(self.tmp, "data")), fake_hw(16, 8))
        inst = install.Installer(plan, ui=install.NullUI(), options={"shortcuts_desktop": False, "shortcuts_startmenu": False})
        seen = []

        def fake_download(sources, dest, **kw):
            seen.append(os.path.basename(dest))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            size = sources[0].get("size") or 16
            with open(dest, "wb") as f:            # разреженный файл нужного размера (как после докачки)
                if size > 16:
                    f.seek(size - 1)
                f.write(b"\0")
            return size, True

        def fake_extract(arc, dest, *_a, **kw):
            seen.append(os.path.basename(dest))
            os.makedirs(dest, exist_ok=True)
            arcname = os.path.basename(arc)
            for m in (("cudart64_12.dll",) if "cudart" in arcname else ("llama-server.exe",) if arcname.startswith("_dl_llama") else ("uv.exe",)):
                open(os.path.join(dest, m), "w").close()

        with mock.patch.multiple(tasks, download=fake_download, extract_zip=fake_extract, extract_7z=fake_extract,
                                 setup_python=lambda *a, **k: "py"):
            first = inst.run()
            seen.clear()
            second = install.Installer(plan, ui=install.NullUI(), options={"shortcuts_desktop": False, "shortcuts_startmenu": False}).run()
        self.assertEqual(first["skipped"], 0)
        self.assertGreater(second["skipped"], 0)
        self.assertEqual(seen, [], "при повторном прогоне ничего не скачивается заново")


if __name__ == "__main__":
    unittest.main()
