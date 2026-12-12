"""Проверки редактора на синтетических кадрах, без GPU и сети."""
import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from klod import gen, genimg


def png(image):
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def encode(image):
    return "data:image/png;base64," + base64.b64encode(png(image)).decode()


class PhotoEditorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(gen, "gen_root", return_value=tmp.name))
        self.enterContext(patch.object(gen, "_EDIT_LAYER", None))
        self.orig = Image.new("RGB", (380, 420), "silver")
        ImageDraw.Draw(self.orig).ellipse((35, 40, 350, 370), fill="midnightblue")
        self.raw = Image.new("RGB", (192, 224), "red")
        self.src = str(self.root / "source.png")
        self.orig.save(self.src)
        self.spec = dict(kind="edit", photos=[self.src], prompt="Поменяй одежду на красную", engine="ideogram")
        self.mask = Image.new("L", self.orig.size)
        ImageDraw.Draw(self.mask).rectangle((130, 200, 290, 330), fill=255)

    def test_isolation_including_holes_and_one_pixel_border(self):
        ImageDraw.Draw(self.mask).ellipse((137, 210, 165, 250), fill=0)
        result = genimg.restore_edit(self.orig, self.raw, self.mask)
        delta = ImageChops.difference(self.orig, result)
        self.assertIsNotNone(delta.getbbox())
        delta.paste((0, 0, 0), mask=self.mask)
        self.assertIsNone(delta.getbbox())
        self.assertEqual(result.getpixel((190, 250)), (255, 0, 0))

    def test_unmasked_edit_does_not_resurrect_old_silhouette(self):
        generated = Image.new("RGB", self.orig.size, (198, 198, 198))
        self.assertIsNone(ImageChops.difference(generated, genimg.restore_edit(self.orig, generated)).getbbox())

    def test_masked_graph_skips_snapback(self):
        graph, *_ = gen.graph_ideogram_edit("test", ["image.png", "sample.png"], False, 8, "out", masked=True)
        self.assertNotIn("61", graph)
        self.assertEqual(graph["18"]["inputs"]["images"], ["14", 0])
        self.assertIn("images.image1", graph["59"]["inputs"])

    def test_require_nonempty_mask_and_respect_alpha(self):
        with self.assertRaisesRegex(gen.GenError, "выдели"):
            gen.validate(self.spec)
        with self.assertRaisesRegex(gen.GenError, "выдели"):
            gen.validate(dict(self.spec, prompt="Новая одежда", maskRequired=True))
        im = Image.new("RGBA", (30, 30), (255, 0, 0, 0))
        with self.assertRaises(gen.GenError):
            gen._decode_mask(encode(im))
        im.putpixel((10, 9), (255, 0, 0, 255))
        self.assertEqual(gen._decode_mask(encode(im)).getbbox(), (10, 9, 11, 10))

    def test_retouch_patch_without_model(self):
        overlay = Image.new("RGBA", self.orig.size)
        overlay.putpixel((22, 23), (20, 28, 35, 255))
        spec = dict(self.spec, localHeal=True, patch=encode(overlay))
        job = gen.new_job("edit", "brush")
        with patch.object(gen, "ensure_comfy", side_effect=AssertionError), patch.object(gen, "engine_by_id", side_effect=AssertionError):
            gen.validate(spec)
            gen.run_edit(job, spec)
        result = genimg.load(job["files"][0]["path"])
        self.assertEqual(ImageChops.difference(self.orig, result).getbbox(), (22, 23, 23, 24))
        self.assertNotIn("patch", job["spec"])
        self.assertEqual(Path(self.src).read_bytes(), png(self.orig))

    def test_refine_reuses_layer_and_seed(self):
        spec = dict(self.spec, mask=encode(self.mask), seed=49)
        generated = self.root / "generated.png"
        self.raw.save(generated)
        job = gen.new_job("edit", "edit")
        with patch.object(gen, "engine_by_id", return_value=dict(family="ideogram", available=True, caps=["edit"])), \
                patch.object(gen, "ensure_comfy"), patch.object(gen, "free_llm"), patch.object(gen, "_unload_other_family"), \
                patch.object(gen, "_stage", return_value="stage.png"), patch.object(gen, "submit_and_wait", return_value=([], None)), \
                patch.object(gen, "_collect", return_value=[dict(path=str(generated))]):
            gen.run_edit(job, spec)
        self.assertEqual(genimg.load(generated).getpixel((100, 160)), self.orig.getpixel((100, 160)))
        ImageDraw.Draw(self.mask).rectangle((80, 145, 210, 235), fill=255)
        new = gen.new_job("edit", "refine")
        with patch.object(gen, "ensure_comfy", side_effect=AssertionError):
            gen.run_edit(new, dict(spec, refine=job["id"], mask=encode(self.mask), seed=12))
        self.assertEqual(new["spec"]["seed"], 49)
        self.assertEqual(genimg.load(new["files"][0]["path"]).getpixel((100, 160)), (255, 0, 0))
        with self.assertRaises(gen.GenError):
            gen.validate(dict(spec, refine="unavailable"))

    def test_local_crop_at_edge_and_full_resolution_composite(self):
        original = Image.new("RGB", (1700, 1000), "silver")
        original.save(self.src)
        mask = Image.new("L", original.size)
        ImageDraw.Draw(mask).rectangle((1590, 300, 1699, 399), fill=255)
        generated = self.root / "tile.png"
        self.raw.save(generated)
        job = gen.new_job("edit", "crop")
        with patch.object(gen, "engine_by_id", return_value=dict(family="ideogram", available=True, caps=["edit"])), \
                patch.object(gen, "ensure_comfy"), patch.object(gen, "free_llm"), patch.object(gen, "_unload_other_family"), \
                patch.object(gen, "_comfy_input", return_value=str(self.root)), \
                patch.object(gen, "submit_and_wait", return_value=([], None)), \
                patch.object(gen, "_collect", return_value=[dict(path=str(generated))]):
            gen.run_edit(job, dict(self.spec, mask=encode(mask)))
        self.assertEqual(job["spec"]["edit_crop"], [1316, 158, 1700, 542])
        staged = self.root / ("klod_" + job["id"] + "_1.png")
        self.assertEqual(genimg.load(staged).size, (960, 960))
        result = genimg.load(generated)
        self.assertEqual(result.size, original.size)
        self.assertEqual(result.getpixel((1650, 350)), (255, 0, 0))
        delta = ImageChops.difference(original, result)
        delta.paste((0, 0, 0), mask=mask)
        self.assertIsNone(delta.getbbox())
        with Image.open(io.BytesIO(gen._edit_layer(job["id"])[2])) as full:
            self.assertEqual(full.size, original.size)
            self.assertEqual(full.getpixel((1400, 350)), (255, 0, 0))
            self.assertEqual(full.getpixel((100, 350)), original.getpixel((100, 350)))
