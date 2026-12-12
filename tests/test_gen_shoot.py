"""Изолированная проверка разбора, истории и экспорта без ComfyUI и личных фото."""
import csv
import hashlib
import io
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter

from klod import gen, genshoot as shoot


class ShootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "Моя съёмка"
        self.folder.mkdir()
        self.enterContext(patch.object(gen, "gen_root", return_value=str(self.root)))
        self.addCleanup(self.wait)
        photo = Image.new("RGB", (640, 480), "#506092")
        draw = ImageDraw.Draw(photo)
        for i in range(10, 620, 12):
            draw.line((i, 25, i, 455), fill="#e0e0e0", width=4)
        photo.save(self.folder / "кадр1.png")
        photo.filter(ImageFilter.GaussianBlur(2)).save(self.folder / "кадр2.png")
        shutil.copyfile(self.folder / "кадр1.png", self.folder / "кадр3.png")
        Image.new("RGB", (200, 320), "white").save(self.folder / "кадр10.jpg")

    def wait(self):
        end = time.monotonic() + 10
        while shoot.ACTIVE is not None and time.monotonic() < end:
            time.sleep(.005)
        self.assertIsNone(shoot.ACTIVE)

    def complete(self, s):
        shoot.launch(s)
        self.wait()
        self.assertEqual(s["state"], "ready", s.get("message"))
        return s

    def scan(self):
        return self.complete(shoot.create(self.folder))

    def test_native_focus_orientation_edges_and_privacy(self):
        src = self.folder / "portrait.png"
        photo = Image.new("RGB", (3200, 900))
        photo.putpixel((3199, 0), (1, 200, 15))
        photo.putpixel((3198, 0), (200, 1, 15))
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "private"
        photo.save(src, exif=exif)
        before = src.read_bytes()
        data = shoot.focus_tile(src, {"x": ["100000"], "y": ["100000"]})
        with Image.open(io.BytesIO(data)) as tile:
            self.assertEqual(tile.size, (768, 768))
            self.assertEqual(tile.getpixel((384, 384)), (1, 200, 15))
            self.assertEqual(tile.getpixel((384, 383)), (200, 1, 15))
            self.assertFalse(tile.getexif())
        self.assertEqual(before, src.read_bytes())

    def test_bad_focus_coordinates(self):
        for values in ([], ["-1"], ["nan"], ["100001"], ["0", "1"]):
            with self.assertRaises(gen.GenError):
                shoot.focus_tile(None, {"x": ["0"], "y": values})

    def original_hashes(self):
        return {p.name: hashlib.sha256(p.read_bytes()).digest() for p in self.folder.iterdir()}

    def test_analysis(self):
        before = self.original_hashes()
        s = self.scan()
        a, b, c, d = s["items"]
        self.assertEqual(a["group"], b["group"])
        self.assertGreater(a["detail"], b["detail"])
        self.assertEqual(a["mark"], "keep")
        self.assertEqual(c["duplicate"], 0)
        self.assertEqual(c["mark"], "alt")
        self.assertEqual(d["mark"], "check")
        self.assertEqual(d["highlights"], 1)
        self.assertNotIn("signature", shoot.view(s)["items"][0])
        self.assertEqual(self.original_hashes(), before)

    def test_group_settings_and_persistent_history(self):
        s = self.scan()
        shoot.edit(s, dict(index=0, mode="color", scope="group", color={"warmth": 10}))
        shoot.edit(s, dict(index=2, mode="mark", mark="keep"))
        s = shoot.load(s["id"])
        self.assertEqual(s["items"][1]["color"], {"warmth": 10})
        self.assertEqual(s["items"][3]["color"], {})
        shoot.edit(s, dict(mode="undo"))
        self.assertEqual(s["items"][2]["mark"], "alt")
        shoot.edit(s, dict(mode="undo"))
        self.assertEqual(s["items"][1]["color"], {})
        shoot.edit(s, dict(mode="redo"))
        self.assertEqual(s["items"][1]["color"], {"warmth": 10})
        shoot.edit(s, dict(index=0, mode="suggest", scope="selected"))
        self.assertEqual(s["items"][0]["color"], s["items"][0]["suggested_color"])
        self.assertFalse(s["redo"])

    def test_pause_resume_and_interrupted_state(self):
        s = shoot.create(self.folder)
        entered, release = threading.Event(), threading.Event()
        inspect = shoot.inspect_frame

        def slow(path):
            entered.set()
            release.wait(3)
            return inspect(path)

        with patch.object(shoot, "inspect_frame", side_effect=slow):
            shoot.launch(s)
            self.assertTrue(entered.wait(2))
            with self.assertRaises(gen.GenError):
                shoot.launch(shoot.create(self.folder))
            shoot.PAUSE.set()
            release.set()
            self.wait()
        self.assertEqual(s["state"], "paused")
        self.assertEqual(s["done"], 1)
        s["state"] = "running"
        shoot.save(s)
        resumed = shoot.load(s["id"])
        self.assertEqual(resumed["state"], "paused")
        with patch.object(shoot, "inspect_frame", wraps=inspect) as wrapped:
            self.complete(resumed)
            self.assertEqual(wrapped.call_count, 3)

    def test_scan_error_and_retry(self):
        broken = self.folder / "кадр4.jpg"
        broken.write_bytes(b"broken")
        s = self.scan()
        self.assertTrue(s["items"][3]["error"])
        shoot.edit(s, dict(index=0, mode="mark", mark="check"))
        Image.new("RGB", (64, 64), "green").save(broken)
        shoot.retry(s)
        self.assertEqual(s["queue"], [3])
        self.complete(s)
        self.assertNotIn("error", s["items"][3])
        self.assertEqual(s["items"][0]["mark"], "check")

    def test_sample_full_report_no_overwrite(self):
        before = self.original_hashes()
        s = self.scan()
        for i in range(4):
            shoot.edit(s, dict(index=i, mode="mark", mark="keep"))
        shoot.edit(s, dict(index=0, mode="color", color={"exposure": 20}))
        shoot.start_export(s, {"sample": True})
        out = Path(s["output"])
        existing = out / "0001_кадр1.jpg"
        existing.write_bytes(b"protected")
        self.complete(s)
        self.assertEqual(existing.read_bytes(), b"protected")
        self.assertEqual(sum(bool(x.get("copy")) for x in s["items"]), 3)
        with Image.open(out / s["items"][0]["copy"]) as im:
            self.assertEqual(im.size, (640, 480))
            self.assertGreater(im.getpixel((0, 0))[0], 80)
        with (out / s["report"]).open(encoding="utf-8-sig") as file:
            self.assertEqual(len(list(csv.reader(file, delimiter=";"))), 5)
        shoot.start_export(s, {})
        self.complete(s)
        self.assertNotEqual(out, Path(s["output"]))
        self.assertEqual(len(list(Path(s["output"]).glob("*.jpg"))), 4)
        self.assertEqual(before, self.original_hashes())

    def test_export_retry_missing_and_modified_source(self):
        s = self.scan()
        path = self.folder / "кадр1.png"
        moved = self.root / "missing.png"
        path.rename(moved)
        shoot.start_export(s, {})
        self.complete(s)
        self.assertIn("export_error", s["items"][0])
        moved.rename(path)
        shoot.retry(s)
        self.complete(s)
        self.assertIn("copy", s["items"][0])
        self.assertNotIn("export_error", s["items"][0])
        path.write_bytes(b"different")
        shoot.start_export(s, {})
        self.complete(s)
        self.assertIn("изменился", s["items"][0]["export_error"])
        self.assertFalse(list(Path(s["output"]).glob("*.jpg")))

    def test_bad_inputs(self):
        for invalid in ("", "none", "../test"):
            with self.assertRaises(gen.GenError):
                shoot.state_file(invalid)
        for invalid in ({"skin": 2}, {"contrast": 150}, {"unknown": 10}):
            with self.assertRaises(gen.GenError):
                shoot.correct(invalid)
        with self.assertRaises(gen.GenError):
            shoot.create("")
        with self.assertRaises(gen.GenError):
            shoot.create(self.root)

    def test_mask_is_local_and_scales(self):
        area = dict(x=.5, y=.5, radius=25, light=50)
        for side in (160, 800):
            im = Image.new("RGB", (side, side), (100, 100, 100))
            result = shoot.develop(im, dict(spots=[area]))
            self.assertGreater(result.getpixel((side//2, side//2))[0], 140)
            self.assertEqual(result.getpixel((side//4, side//2)), (100, 100, 100))
            self.assertEqual(im.getpixel((side//2, side//2)), (100, 100, 100))
        s = self.scan()
        shoot.edit(s, dict(index=0, mode="spots", spots=[area]))
        shoot.edit(s, dict(index=0, mode="color", scope="group", color={"warmth": 10}))
        self.assertNotIn("spots", s["items"][1])
        shoot.edit(s, dict(mode="undo"))
        shoot.edit(s, dict(mode="undo"))
        self.assertFalse(s["items"][0].get("spots"))
        for invalid in (dict(area, x=-1), dict(area, radius=999), dict(area, light=float("nan"))):
            with self.assertRaises(gen.GenError):
                shoot.spots([invalid])

    def test_export_interrupted_and_resumed(self):
        s = self.scan()
        for i in range(4):
            shoot.edit(s, dict(index=i, mode="mark", mark="keep"))
        shoot.start_export(s, {})
        original = shoot.export_one

        def pause_after_one(project, index):
            result = original(project, index)
            shoot.PAUSE.set()
            return result

        with patch.object(shoot, "export_one", side_effect=pause_after_one):
            shoot.launch(s)
            self.wait()
        self.assertEqual(s["done"], 1)
        self.assertEqual(s["state"], "paused")
        self.complete(shoot.load(s["id"]))
        self.assertEqual(len(list(Path(s["output"]).glob("*.jpg"))), 4)
