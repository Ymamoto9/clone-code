# -*- coding: utf-8 -*-
"""Изолированные проверки технических показателей синтетических снимков."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from klod.photo_metrics import analyze_photo  # noqa: E402


class PhotoMetricsTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def _checker(self, size, block=1):
        width, height = size
        data = bytes(
            255 if (x // block + y // block) % 2 else 0
            for y in range(height)
            for x in range(width)
        )
        return Image.frombytes("L", size, data)

    def _analyze(self, path):
        original = path.read_bytes()
        result = analyze_photo(path)
        self.assertEqual(analyze_photo(path), result)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(set(result), {
            "width", "height", "mean_luma", "dark_fraction", "bright_fraction", "sharpness",
        })
        for key in ("width", "height"):
            self.assertIs(type(result[key]), int)
            self.assertGreater(result[key], 0)
        for key in ("mean_luma", "dark_fraction", "bright_fraction", "sharpness"):
            self.assertIs(type(result[key]), float)
            self.assertTrue(math.isfinite(result[key]))
        self.assertGreaterEqual(result["mean_luma"], 0.0)
        self.assertLessEqual(result["mean_luma"], 255.0)
        for key in ("dark_fraction", "bright_fraction"):
            self.assertGreaterEqual(result[key], 0.0)
            self.assertLessEqual(result[key], 1.0)
        self.assertLessEqual(result["dark_fraction"] + result["bright_fraction"], 1.0)
        self.assertGreaterEqual(result["sharpness"], 0.0)
        json.dumps(result, allow_nan=False)
        return result

    def test_white_black_and_gray_frames(self):
        expected = {
            "white": (255.0, 0.0, 1.0),
            "black": (0.0, 1.0, 0.0),
            "gray": (128.0, 0.0, 0.0),
        }
        colors = {"white": 255, "black": 0, "gray": 128}
        for name, color in colors.items():
            with self.subTest(frame=name):
                path = self.root / f"{name}.png"
                Image.new("RGB", (32, 20), (color, color, color)).save(path)
                result = self._analyze(path)
                self.assertEqual((result["width"], result["height"]), (32, 20))
                self.assertEqual(result["mean_luma"], expected[name][0])
                self.assertEqual(result["dark_fraction"], expected[name][1])
                self.assertEqual(result["bright_fraction"], expected[name][2])
                self.assertEqual(result["sharpness"], 0.0)

    def test_laplacian_variance_without_uint8_overflow(self):
        path = self.root / "checker.png"
        self._checker((4, 4)).convert("RGB").save(path)
        result = self._analyze(path)
        self.assertEqual(result["mean_luma"], 127.5)
        self.assertEqual(result["dark_fraction"], 0.5)
        self.assertEqual(result["bright_fraction"], 0.5)
        self.assertEqual(result["sharpness"], 1040400.0)

    def test_sharp_frame_has_higher_sharpness_than_blurred_copy(self):
        sharp_path = self.root / "sharp.png"
        blurred_path = self.root / "blurred.png"
        sharp = self._checker((128, 128), block=4).convert("RGB")
        sharp.save(sharp_path)
        sharp.filter(ImageFilter.GaussianBlur(2)).save(blurred_path)
        sharp_result = self._analyze(sharp_path)
        blurred_result = self._analyze(blurred_path)
        self.assertGreater(blurred_result["sharpness"], 0.0)
        self.assertGreater(sharp_result["sharpness"], blurred_result["sharpness"])

    def test_tiny_frames_return_zero_sharpness(self):
        for index, size in enumerate(((1, 1), (2, 7), (7, 2))):
            with self.subTest(size=size):
                path = self.root / f"tiny_{index}.png"
                self._checker(size).convert("RGB").save(path)
                result = self._analyze(path)
                self.assertEqual((result["width"], result["height"]), size)
                self.assertEqual(result["sharpness"], 0.0)

    def test_alpha_is_composited_on_white(self):
        path = self.root / "transparent.png"
        Image.new("RGBA", (20, 10), (0, 0, 0, 0)).save(path)
        result = self._analyze(path)
        self.assertEqual(result["mean_luma"], 255.0)
        self.assertEqual(result["dark_fraction"], 0.0)
        self.assertEqual(result["bright_fraction"], 1.0)
        self.assertEqual(result["sharpness"], 0.0)

    def test_large_frame_metrics_use_downscaled_rgb_copy(self):
        large_path = self.root / "large.png"
        small_path = self.root / "large_reference.png"
        large = Image.new("RGB", (1600, 900), "white")
        draw = ImageDraw.Draw(large)
        for left in range(0, 1600, 100):
            draw.rectangle((left, 0, left + 49, 899), fill=(20, 80, 160))
        large.save(large_path)
        reference = large.copy()
        reference.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        reference.save(small_path)
        result = self._analyze(large_path)
        reference_result = self._analyze(small_path)
        self.assertEqual((result["width"], result["height"]), (1600, 900))
        self.assertEqual((reference_result["width"], reference_result["height"]), (1024, 576))
        for key in ("mean_luma", "dark_fraction", "bright_fraction", "sharpness"):
            self.assertEqual(result[key], reference_result[key])

    def test_exif_orientation_changes_reported_dimensions(self):
        path = self.root / "oriented.jpg"
        image = Image.new("RGB", (40, 20), "black")
        ImageDraw.Draw(image).rectangle((0, 0, 19, 19), fill="white")
        exif = Image.Exif()
        exif[274] = 6
        image.save(path, "JPEG", quality=100, subsampling=0, exif=exif)
        result = self._analyze(path)
        self.assertEqual((result["width"], result["height"]), (20, 40))
        self.assertGreater(result["mean_luma"], 0.0)
        self.assertLess(result["mean_luma"], 255.0)

    def test_formats_cyrillic_paths_and_string_input(self):
        cases = (("jpg", "JPEG", {}), ("png", "PNG", {}), ("webp", "WEBP", {"lossless": True}))
        for index, (extension, image_format, options) in enumerate(cases):
            with self.subTest(format=image_format):
                path = self.root / f"кадр с пробелами {index}.{extension}"
                self._checker((31, 17), block=3).convert("RGB").save(path, image_format, **options)
                original = path.read_bytes()
                result = self._analyze(path)
                self.assertEqual(analyze_photo(str(path)), result)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual((result["width"], result["height"]), (31, 17))

    def test_missing_file_has_clear_error(self):
        path = self.root / "отсутствующий кадр.jpg"
        with self.assertRaisesRegex(ValueError, "Файл не найден"):
            analyze_photo(path)

    def test_corrupted_file_has_clear_error(self):
        path = self.root / "broken.png"
        path.write_bytes(b"not a png image")
        with self.assertRaisesRegex(ValueError, "поврежд"):
            analyze_photo(path)

    def test_unsupported_format_has_clear_error(self):
        path = self.root / "unsupported.bmp"
        Image.new("RGB", (8, 8), "white").save(path, "BMP")
        with self.assertRaisesRegex(ValueError, "Неподдерживаемый формат"):
            analyze_photo(path)

    def test_file_can_be_deleted_after_analysis(self):
        path = self.root / "closed.webp"
        self._checker((16, 12)).convert("RGB").save(path, "WEBP", lossless=True)
        self._analyze(path)
        path.unlink()
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
