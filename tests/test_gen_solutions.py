import json
import os
import tempfile
import unittest
from unittest.mock import patch

from klod import gen, genprompts, genready, gensolutions as solutions


class Solutions(unittest.TestCase):
    def setUp(self):
        self.p = dict.fromkeys(solutions.GROUPS, "auto")
        self.p.update(id="action", version=1, engine="ideogram", kind="edit", strength=65, seed=0)

    def test_roundtrip(self):
        class Handler:
            def _json(self, data):
                return json.loads(json.dumps(data))

        h = Handler()
        package = genready.handle_post(h, "/api/gen/x/ready/export", self.p)
        imported = genready.handle_post(h, "/api/gen/x/ready/import", package)
        self.assertEqual(imported["parameters"], self.p)
        for field in ("graph", "photos", "path", "description", "code"):
            with self.subTest(field=field), self.assertRaises(gen.GenError):
                genready.handle_post(h, "/api/gen/x/ready/import", dict(package, **{field: "private"}))

    def test_invalid_parameters(self):
        for change in (dict(version=True), dict(version=2), dict(kind="t2i"), dict(engine="wan"),
                       dict(engine="ckpt:private"), dict(seed=-1), dict(strength=101),
                       dict(pose=[]), dict(style="custom"), dict(photos=["private"])):
            with self.subTest(change=change), self.assertRaises(gen.GenError):
                solutions.package(dict(self.p, **change))

    def test_imported_action_uses_automatic_background(self):
        parameters = solutions.package(self.p)["parameters"]
        custom = solutions.prepare(dict(solution=parameters, description="Красный автомобиль"))
        self.assertNotIn("rain-soaked city street", custom["prompt"])
        for text in ("", "  "):
            task = solutions.prepare(dict(solution=parameters, description=text))
            self.assertIn("rain-soaked city street", task["prompt"])
            self.assertNotIn("Красный автомобиль", task["prompt"])

    def test_repeat_edit(self):
        first = solutions.prepare(dict(solution=self.p, description="Под дождём", photos=["first.jpg"],
                                       localHeal=True, mask="unused", engine="unknown"))
        second = solutions.prepare(dict(first, photos=["second.jpg"]))
        self.assertEqual(second, dict(first, photos=["second.jpg"]))
        self.assertEqual(second["engine"], "ideogram")
        self.assertEqual(second["seed"], 0)
        self.assertNotIn("mask", second)
        self.assertNotIn("localHeal", second)
        self.assertEqual(second["prompt"].count("Под дождём"), 1)
        self.assertLess(solutions.prepare(dict(solution=dict(self.p, strength=100)))["keep"], first["keep"])

    def test_urban(self):
        p = dict(self.p, id="urban", engine="animagine", light="neon")
        edit = solutions.prepare(dict(solution=p, photos=["test.png"]))
        self.assertIn("neon", edit["prompt"])
        self.assertIn("denoise", edit)
        text = solutions.prepare(dict(solution=dict(p, kind="t2i"), photos=["private.jpg"]))
        self.assertNotIn("photos", text)
        self.assertIn("courier", text["prompt"])
        j = gen.new_job("t2i", "test")
        engine = dict(gen.engine_by_id("animagine"), available=True)
        with patch.object(gen, "engine_by_id", return_value=engine), patch.object(
                gen, "ensure_comfy", side_effect=gen.GenError("offline")), self.assertRaisesRegex(gen.GenError, "offline"):
            gen.run_t2i(j, text)
        self.assertEqual(j["spec"]["solution"], text["solution"])
        self.assertEqual(j["spec"]["seed"], 0)
        self.assertGreater(j["spec"]["w"], 0)

    def test_topic_in_gallery(self):
        topic = dict(id="animals", text="Лес", values=dict(species="fox"))
        spec = dict(kind="t2i", engine="ideogram", prompt="Лес\nanimal portrait, fox", topic=topic)
        j = gen.new_job("t2i", "test")
        engine = dict(gen.engine_by_id("ideogram"), available=True)
        with patch.object(gen, "engine_by_id", return_value=engine), patch.object(
                gen, "ensure_comfy", side_effect=gen.GenError("offline")), self.assertRaisesRegex(gen.GenError, "offline"):
            gen.run_t2i(j, spec)
        with tempfile.TemporaryDirectory() as root, patch.object(gen, "gen_root", return_value=root):
            path = os.path.join(root, "frame.png")
            with open(path, "wb") as f:
                f.write(b"test")
            j.update(state="done", files=[dict(path=path)])
            gen._save_meta(j)
            self.assertEqual(gen.gallery()[0]["spec"]["topic"], topic)

    def test_template_and_gallery_coexist(self):
        with tempfile.TemporaryDirectory() as root, patch.object(gen, "gen_root", return_value=root):
            genprompts.save(dict(kind="edit", name="Вариант", opts={"solution": self.p}))
            path = os.path.join(root, "frame.png")
            with open(path, "wb") as f:
                f.write(b"test")
            j = gen.new_job("edit", "test")
            j.update(state="done", files=[dict(path=path)], spec=solutions.prepare(dict(solution=self.p)))
            gen._save_meta(j)
            self.assertEqual(gen.gallery()[0]["spec"]["solution"], self.p)
            self.assertEqual(genprompts.listing()[0]["opts"]["solution"], self.p)
