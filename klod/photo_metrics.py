# -*- coding: utf-8 -*-
"""Технические показатели для сравнения похожих кадров.

Это не вердикт о качестве фотографии и не основание удалять фото. Модуль
не удаляет и не ранжирует изображения и не выполняет оценку лиц.
"""
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError


_FORMATS = {"JPEG", "PNG", "WEBP"}
_MAX_SIDE = 1024


class _UnsupportedFormatError(ValueError):
    pass


def analyze_photo(path: str | Path) -> dict:
    """Вернуть JSON-совместимые технические показатели JPEG, PNG или WebP."""
    try:
        return _analyze(path)
    except FileNotFoundError as exc:
        raise ValueError(f"Файл не найден: {path}") from exc
    except _UnsupportedFormatError:
        raise
    except Image.DecompressionBombError as exc:
        raise ValueError("Изображение слишком велико для безопасной обработки.") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ValueError(
            "Не удалось прочитать изображение: файл повреждён или имеет неподдерживаемую структуру."
        ) from exc


def _analyze(path: str | Path) -> dict:
    with Image.open(path) as source:
        if source.format not in _FORMATS:
            raise _UnsupportedFormatError(
                f"Неподдерживаемый формат изображения: {source.format or 'неизвестен'}. "
                "Поддерживаются JPEG, PNG и WebP."
            )
        with ExitStack() as images:
            oriented = images.enter_context(ImageOps.exif_transpose(source))
            width, height = (int(value) for value in oriented.size)
            has_alpha = "A" in oriented.getbands() or "transparency" in oriented.info
            if has_alpha:
                rgba = images.enter_context(oriented.convert("RGBA"))
                background = images.enter_context(Image.new("RGBA", rgba.size, (255, 255, 255, 255)))
                background.alpha_composite(rgba)
                rgb = images.enter_context(background.convert("RGB"))
            else:
                rgb = images.enter_context(oriented.convert("RGB"))
            rgb.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.Resampling.LANCZOS)
            luma = images.enter_context(rgb.convert("L"))
            return _metrics(luma, width, height)


def _metrics(luma: Image.Image, width: int, height: int) -> dict:
    histogram = luma.histogram()
    pixel_count = width * height if luma.size == (width, height) else luma.width * luma.height
    pixels = np.asarray(luma, dtype=np.int16)
    if luma.width < 3 or luma.height < 3:
        sharpness = 0.0
    else:
        laplacian = (
            4 * pixels[1:-1, 1:-1]
            - pixels[:-2, 1:-1]
            - pixels[2:, 1:-1]
            - pixels[1:-1, :-2]
            - pixels[1:-1, 2:]
        )
        sharpness = float(np.var(laplacian, dtype=np.float64))
    return {
        "width": width,
        "height": height,
        "mean_luma": float(ImageStat.Stat(luma).mean[0]),
        "dark_fraction": float(sum(histogram[:6]) / pixel_count),
        "bright_fraction": float(sum(histogram[250:]) / pixel_count),
        "sharpness": sharpness,
    }
