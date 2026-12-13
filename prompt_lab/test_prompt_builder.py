import unittest

from prompt_lab.prompt_builder import (
    PromptError,
    build_prompt,
    combination_counts,
    is_visible,
    load_library,
    normalize,
    validate_library,
)


class PromptBuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = load_library()

    def test_library_structure(self):
        self.assertEqual(validate_library(self.library), [])
        self.assertEqual(len(self.library["controls"]["style"]["options"]), 20)
        self.assertEqual(self.library["defaults"]["style"], "neon_veil_gloss")

    def test_every_safe_age(self):
        for age in range(1000):
            with self.subTest(age=age):
                result = build_prompt({"age": age}, library=self.library)
                positive = result["tag_prompt"].lower()
                self.assertIn("fully clothed", positive)
                self.assertIn("modest non-revealing clothing", positive)
                self.assertIn("high neckline", positive)
                self.assertIn("covered chest and torso", positive)
                self.assertIn("no cleavage", positive)
                self.assertIn("non-sexual", positive)
                self.assertNotIn("nsfw", positive)
                self.assertNotIn("nude", positive)
                if age < 18:
                    self.assertNotIn("adult", positive)
                    self.assertNotIn("breast", positive)
                    self.assertNotIn("penis", positive)
                    self.assertIn("healthy age-appropriate build", positive)
                else:
                    self.assertIn(f"{age}-year-old adult", positive)
                    self.assertNotIn("breasts", positive)

    def test_every_nsfw_age_is_adult(self):
        for age in range(18, 1000):
            with self.subTest(age=age):
                result = build_prompt({"age": age, "content_mode": "nsfw"}, library=self.library)
                self.assertIn(f"{age}-year-old adult", result["tag_prompt"])
                self.assertIn("mature adult body", result["tag_prompt"])
                self.assertIn("child", result["negative_unfiltered"])
                self.assertIn("minor", result["negative_unfiltered"])

    def test_nsfw_rejects_all_underage_ages(self):
        for age in range(18):
            with self.subTest(age=age), self.assertRaises(PromptError):
                build_prompt({"age": age, "content_mode": "nsfw"}, library=self.library)

    def test_nonhumanoid_age_is_metadata(self):
        for species in ("rock", "slime_blob"):
            for age in (0, 4, 17, 999):
                with self.subTest(species=species, age=age):
                    result = build_prompt({"species": species, "age": age, "content_mode": "nsfw"}, library=self.library)
                    self.assertIn("non-humanoid", result["tag_prompt"])
                    self.assertIn("no human features", result["tag_prompt"])
                    self.assertNotIn("mature adult body", result["tag_prompt"])
                    self.assertNotIn("penis", result["visible_controls"])
                    self.assertNotIn("breast", result["visible_controls"])

    def test_humanoid_age_gate_applies_to_fantasy(self):
        for species in ("human", "elf", "fairy", "demon", "slime"):
            with self.subTest(species=species), self.assertRaises(PromptError):
                build_prompt({"species": species, "age": 17, "content_mode": "nsfw"}, library=self.library)

    def test_invalid_values(self):
        for age in (-1, 1000, 17.5, "18", True, None):
            with self.subTest(age=age), self.assertRaises(PromptError):
                normalize({"age": age}, self.library)
        with self.assertRaises(PromptError):
            build_prompt({"style": "missing"}, library=self.library)
        with self.assertRaises(PromptError):
            build_prompt({"unknown": 1}, library=self.library)
        with self.assertRaises(PromptError):
            build_prompt(engine="missing", library=self.library)

    def test_all_options_compile(self):
        for control_id, control in self.library["controls"].items():
            if control.get("type") == "range":
                continue
            for item in control["options"]:
                values = {control_id: item["id"]}
                if control_id == "penis":
                    values.update(gender="male", content_mode="nsfw")
                with self.subTest(control=control_id, value=item["id"]):
                    result = build_prompt(values, library=self.library)
                    self.assertTrue(result["prompt"])
                    self.assertTrue(result["natural_prompt"])

    def test_all_style_engine_recommendations(self):
        for style in self.library["controls"]["style"]["options"]:
            for engine in style["recommended_engines"]:
                with self.subTest(style=style["id"], engine=engine):
                    result = build_prompt({"style": style["id"]}, engine=engine, library=self.library)
                    self.assertEqual(result["engine"], engine)
                    expected = style["prompt"] if result["family"] != "natural" else style.get("natural_prompt", style["prompt"])
                    self.assertIn(expected, result["prompt"])

    def test_all_presets_and_engines(self):
        for preset in self.library["character_presets"]:
            for engine in self.library["engines"]:
                with self.subTest(preset=preset["id"], engine=engine):
                    result = build_prompt({"character_preset": preset["id"]}, engine=engine, library=self.library)
                    self.assertTrue(result["prompt"])
                    if engine in ("ideogram", "qwen"):
                        self.assertEqual(result["prompt"], result["natural_prompt"])
                    else:
                        self.assertEqual(result["prompt"], result["tag_prompt"])

    def test_species_skin_ranges(self):
        for species in self.library["controls"]["species"]["options"]:
            for skin in self.library["controls"]["skin"]["options"]:
                with self.subTest(species=species["id"], skin=skin["id"]):
                    result = build_prompt({"species": species["id"], "skin": skin["id"]}, library=self.library)
                    self.assertTrue(result["tag_prompt"])

    def test_visibility(self):
        self.assertFalse(is_visible("penis", {"gender": "male"}, self.library))
        self.assertTrue(is_visible("penis", {"gender": "male", "content_mode": "nsfw"}, self.library))
        self.assertFalse(is_visible("breast", {"gender": "male"}, self.library))
        self.assertFalse(is_visible("breast", {"age": 17}, self.library))
        self.assertTrue(is_visible("outfit", {"age": 8}, self.library))
        self.assertFalse(is_visible("outfit", {"content_mode": "nsfw"}, self.library))

    def test_minor_negative_does_not_contradict_subject(self):
        result = build_prompt({"age": 8}, library=self.library)
        for word in ("child", "minor", "underage", "loli", "shota"):
            self.assertNotIn(word, result["negative_unfiltered"])

    def test_elderly_human_has_visible_age_tags(self):
        result = build_prompt({"age": 90, "species": "human"}, library=self.library)
        self.assertIn("elderly woman", result["tag_prompt"])
        self.assertIn("natural wrinkles", result["tag_prompt"])
        self.assertIn("wrinkled face", result["tag_prompt"])
        self.assertIn("gray hair", result["tag_prompt"])
        self.assertIn("cleavage", result["negative_unfiltered"])
        self.assertIn("shirtless", result["negative_unfiltered"])
        fantasy = build_prompt({"age": 999, "species": "elf"}, library=self.library)
        self.assertNotIn("natural wrinkles", fantasy["tag_prompt"])

    def test_long_lived_adult(self):
        result = build_prompt({"age": 999, "species": "elf", "content_mode": "nsfw"}, library=self.library)
        self.assertIn("999-year-old adult", result["tag_prompt"])
        self.assertIn("chronological age", result["tag_prompt"])
        self.assertIn("mature adult body", result["tag_prompt"])

    def test_deterministic(self):
        values = {"character_preset": "elf_proven", "pose": "walking", "location": "rain_cafe"}
        self.assertEqual(build_prompt(values, library=self.library), build_prompt(values, library=self.library))

    def test_combination_count(self):
        counts = combination_counts(self.library)
        self.assertEqual(counts["total"], counts["safe"] + counts["nsfw"])
        self.assertGreater(counts["total"], 5_000_000_000_000)
        self.assertEqual(counts["safe"], 4_385_840_256_000)

    def test_generation_matrix(self):
        from prompt_lab.matrix_runner import matrix_cases

        cases = matrix_cases(self.library)
        self.assertEqual(len(cases), 83)
        self.assertEqual(len({case["id"] for case in cases}), 83)
        self.assertEqual(sum(case["group"] == "styles" for case in cases), 20)
        self.assertEqual(sum(case["group"] == "combinations" for case in cases), 24)
        self.assertEqual(sum(case["group"].startswith("identity_") for case in cases), 27)
        self.assertEqual(sum(case["group"].startswith("models_") for case in cases), 12)
        for case in cases:
            with self.subTest(case=case["id"]):
                result = build_prompt(case["values"], case["engine"], self.library)
                self.assertTrue(result["prompt"])
                self.assertTrue(result["settings"])

    def test_matrix_has_only_adult_nsfw(self):
        from prompt_lab.matrix_runner import matrix_cases

        nsfw = [case for case in matrix_cases(self.library) if case["values"].get("content_mode") == "nsfw"]
        self.assertEqual(len(nsfw), 1)
        self.assertGreaterEqual(nsfw[0]["values"]["age"], 18)

    def test_comfy_empty_response(self):
        from unittest.mock import patch
        from prompt_lab.matrix_runner import request_json

        class EmptyResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b""

        with patch("urllib.request.urlopen", return_value=EmptyResponse()):
            self.assertIsNone(request_json("http://127.0.0.1:8188/free", {}))


if __name__ == "__main__":
    unittest.main()
