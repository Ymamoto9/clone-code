import tempfile
import unittest
from unittest.mock import patch

from klod import gen, genlab, genprompts
from prompt_lab.prompt_builder import build_prompt, visible_controls


class LabTests(unittest.TestCase):
    def setUp(self):
        self.body = dict(kind="t2i", engine="animagine", seed=0,
                         lab=dict(character_preset="elf_proven", age=300, location="moon_forest"))

    def test_schema_and_package(self):
        schema = genlab.schema()
        self.assertIn("character_preset", schema["controls"])
        self.assertEqual(len(schema["controls"]["style"]["options"]), 20)
        self.assertIn("NSFW", schema["warnings"]["nsfw"])
        import sys
        from pathlib import Path
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "installer"), *sys.path]):
            from installer import core
        self.assertEqual(sorted(p for p in core.PAYLOAD_FILES if p.startswith("prompt_lab/")),
                         ["prompt_lab/__init__.py", "prompt_lab/prompt_builder.py", "prompt_lab/slider_prompts.json"])
        self.assertNotIn("prompt_lab", core.PAYLOAD_DIRS)

    def test_invalid_requests_never_start(self):
        cases = [dict(seed=s) for s in (-1, True, 2**53, None, "42")]
        cases += [dict(lab=[]), dict(engine="missing"), dict(lab={"style":"missing"}),
                  dict(lab={"character_preset":[]}), dict(solution={}), dict(kind="edit"),
                  dict(lab=dict(content_mode="nsfw", age=17), adult=True),
                  dict(lab=dict(content_mode="nsfw", age=28), adult=False),
                  dict(lab=dict(content_mode="nsfw", style="photorealism"), adult=True),
                  dict(lab=dict(content_mode="nsfw"), engine="ideogram", adult=True)]
        with patch.object(gen, "_start_job") as start:
            for override in cases:
                with self.subTest(override=override), self.assertRaises(gen.GenError):
                    gen.run({**self.body, **override})
            start.assert_not_called()

    def test_visibility_and_hidden_options(self):
        for values, hidden, changes in [
            (dict(gender="male"), "breast", dict(breast="huge")),
            (dict(age=17), "breast", dict(breast="large")),
            (dict(content_mode="nsfw", gender="male"), "outfit", dict(outfit="winter")),
            (dict(content_mode="nsfw", species="rock", age=0), "penis", dict(penis="large")),
        ]:
            with self.subTest(values=values):
                r = genlab.preview(dict(self.body, lab=values))
                self.assertEqual(r["visible_controls"], visible_controls(values))
                self.assertNotIn(hidden, r["visible_controls"])
                changed = genlab.prepare(dict(self.body, lab={**values, **changes}, adult=r["adult"]))
                self.assertEqual(changed["prompt"], r["prompt"])
                self.assertEqual(changed["negative"], r["negative"])

    def test_age_is_metadata_for_objects_and_overrides_preset(self):
        for species in ("rock", "slime_blob"):
            for engine in ("animagine", "qwen"):
                prompts = [build_prompt(dict(species=species, age=age), engine)["prompt"] for age in (0, 999)]
                self.assertEqual(prompts[0], prompts[1])
                self.assertNotIn("hair", prompts[0])
        for preset in ("male_custom", "redhead_proven", "pink_proven"):
            result = build_prompt(dict(character_preset=preset, age=10))
            self.assertNotIn("adult", result["prompt"])
            self.assertNotIn("adult", result["natural_prompt"])

    def test_template_roundtrip(self):
        with tempfile.TemporaryDirectory() as root, patch.object(gen, "gen_root", return_value=root):
            spec = genlab.prepare(self.body)
            genprompts.save(dict(kind="t2i", engine="animagine", name="Лес", prompt="ignored",
                                 opts=dict(lab=spec["lab"], seed=0)))
            saved, = genprompts.listing(adult=False)
            self.assertEqual(saved["prompt"], spec["prompt"])
            self.assertEqual(genlab.prepare({**saved, **saved["opts"]}), spec)
            self.assertEqual(genprompts.listing(adult=True), [])

    def test_graphs_and_replay(self):
        with patch.object(gen, "ensure_comfy"), patch.object(gen, "free_llm"), \
                patch.object(gen, "_unload_other_family"), patch.object(gen, "_out_dir"), \
                patch.object(gen, "submit_and_wait", return_value=([], None)) as submit:
            for engine in genlab.schema()["engines"]:
                with self.subTest(engine=engine):
                    eng = next(e for e in gen.ENGINES if e["id"] == engine)
                    expected = build_prompt(self.body["lab"], engine)
                    j = dict(id="lab", files=[])
                    with patch.object(gen, "engine_by_id", return_value=dict(eng, available=True)):
                        gen.run_t2i(j, dict(self.body, engine=engine, prompt="ignored", negative="ignored",
                                            magic=True, settings={}, steps=1, count=4))
                    spec = j["spec"]
                    self.assertEqual((spec["w"], spec["h"], spec["seed"], spec["count"]), (832, 1216, 0, 1))
                    self.assertEqual(spec["lab"], expected["values"])
                    self.assertEqual(spec["steps"], expected["settings"]["steps"])
                    self.assertEqual(spec["cfg"], expected["settings"].get("cfg"))
                    self.assertEqual(spec["negative"], expected["negative"])
                    self.assertEqual(spec["prompt"], expected["prompt"])
                    self.assertEqual(genlab.prepare(spec)["prompt"], expected["prompt"])
                    graph = submit.call_args.args[0]
                    self.assertIn(expected["prompt"], [v for node in graph.values() for v in node["inputs"].values()])
                    if expected["family"] == "sdxl":
                        for key, field in (("sampler_name","sampler"),("scheduler","scheduler"),("cfg","cfg")):
                            self.assertEqual(graph["7"]["inputs"][key],expected["settings"][field])
                        self.assertEqual(graph["3"]["inputs"]["ckpt_name"],expected["settings"]["checkpoint"])
            self.assertEqual(submit.call_count,4)
