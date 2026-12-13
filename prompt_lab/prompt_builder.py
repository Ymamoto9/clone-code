import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIBRARY_PATH = ROOT / "slider_prompts.json"


class PromptError(ValueError):
    pass


def load_library(path=None):
    source = Path(path) if path else LIBRARY_PATH
    return json.loads(source.read_text(encoding="utf-8"))


def option(library, control_id, option_id):
    control = library["controls"][control_id]
    for item in control.get("options", []):
        if item["id"] == option_id:
            return item
    raise PromptError(f"Неизвестное значение {option_id!r} для {control_id!r}.")


def normalize(values=None, library=None):
    library = library or load_library()
    values = values or {}
    unknown = set(values) - set(library["defaults"])
    if unknown:
        raise PromptError("Неизвестные параметры: " + ", ".join(sorted(unknown)))
    preset_id = values.get("character_preset", library["defaults"]["character_preset"])
    presets = {item["id"]: item for item in library["character_presets"]}
    if preset_id not in presets:
        raise PromptError(f"Неизвестный пресет персонажа: {preset_id!r}.")
    merged = dict(library["defaults"])
    merged.update(presets[preset_id].get("values", {}))
    merged.update(values)
    age = merged.get("age")
    if isinstance(age, bool) or not isinstance(age, int):
        raise PromptError("Возраст должен быть целым числом.")
    control = library["controls"]["age"]
    if not control["min"] <= age <= control["max"]:
        raise PromptError(f"Возраст должен быть от {control['min']} до {control['max']}.")
    for control_id, control in library["controls"].items():
        if control.get("type") == "range":
            continue
        option(library, control_id, merged[control_id])
    species = option(library, "species", merged["species"])
    if merged["content_mode"] == "nsfw" and age < library["controls"]["age"]["nsfw_min"] and species.get("age_relevance", True):
        raise PromptError("Режим NSFW доступен только для взрослых людей и гуманоидных персонажей. "
                          "Выбери обычный режим или укажи возраст взрослого персонажа от 18 лет.")
    return merged


def is_visible(control_id, values, library=None):
    library = library or load_library()
    values = normalize(values, library) if set(values or {}) != set(library["defaults"]) else values
    control = library["controls"][control_id]
    species = option(library, "species", values["species"])
    if not species.get("humanoid", True) and control_id in {"breast", "penis"}:
        return False
    if values["age"] < control.get("min_age", 0):
        return False
    for key, allowed in control.get("visible_when", {}).items():
        if values[key] not in allowed:
            return False
    return True


def visible_controls(values, library=None):
    library = library or load_library()
    normalized = normalize(values, library)
    return [key for key in library["controls"] if is_visible(key, normalized, library)]


def age_prompt(values, library):
    age = values["age"]
    species = option(library, "species", values["species"])
    if not species.get("age_relevance", True):
        return "non-humanoid subject"
    if age == 0:
        return "newborn infant"
    if age < 3:
        return f"{age}-year-old toddler"
    if age < 13:
        return f"{age}-year-old child"
    if age < 18:
        return f"{age}-year-old teenager"
    text = f"{age}-year-old adult"
    if values["species"] != "human":
        text += ", chronological age, mature adult body"
    elif age >= 65:
        elderly = "elderly man" if values["gender"] == "male" else "elderly woman" if values["gender"] == "female" else "elderly adult"
        text += f", {elderly}, old age, natural wrinkles, wrinkled face, aged skin, mature facial lines, gray hair"
    return text


def _body_prompt(values, library):
    species = option(library, "species", values["species"])
    if not species.get("humanoid", True):
        return "non-humanoid form"
    item = option(library, "body", values["body"])
    if values["age"] < 18:
        return "healthy age-appropriate build"
    if values["gender"] == "male":
        return item.get("prompt_male", item["prompt"])
    return item["prompt"]


def _breast_prompt(values, library):
    item = option(library, "breast", values["breast"])
    if values["content_mode"] == "nsfw":
        return item["prompt"]
    neutral = {
        "flat": "flat chest",
        "small": "small bust",
        "medium": "medium bust",
        "large": "large bust",
        "very_large": "very full bust",
        "huge": "extremely full bust",
    }
    return neutral[values["breast"]] + ", covered bust"


def _skin_prompt(values, library):
    skin_control = library["controls"]["skin"]
    index = next(i for i, item in enumerate(skin_control["options"]) if item["id"] == values["skin"])
    species = option(library, "species", values["species"])
    prompts = species.get("skin_prompts")
    if prompts:
        return prompts[min(index, len(prompts) - 1)]
    return skin_control["options"][index]["prompt"]


def build_prompt(values=None, engine="animagine", library=None):
    library = library or load_library()
    values = normalize(values, library)
    if engine not in library["engines"]:
        raise PromptError(f"Неизвестный движок: {engine!r}.")
    preset = next(item for item in library["character_presets"] if item["id"] == values["character_preset"])
    quality = library["quality"]
    parts = [quality["tags"], age_prompt(values, library)]
    natural = ["highly detailed polished professional illustration, coherent anatomy", age_prompt(values, library)]
    gender = option(library, "gender", values["gender"])
    species = option(library, "species", values["species"])
    if species.get("humanoid", True):
        parts.append(gender.get("prompt_minor" if values["age"] < 18 else "prompt", gender["prompt"]))
        natural.append(gender["natural_prompt"])
    else:
        parts.append("solo")
        natural.append("one non-humanoid character")
    for control_id in ("species", "ethnicity", "body", "skin"):
        if not species.get("humanoid", True) and control_id == "ethnicity":
            continue
        if control_id == "body":
            text = _body_prompt(values, library)
        elif control_id == "skin":
            text = _skin_prompt(values, library)
        else:
            text = option(library, control_id, values[control_id])["prompt"]
        if text:
            parts.append(text)
            natural.append(text)
    if preset.get("identity") and species.get("humanoid", True):
        identity = preset["identity"]
        if values["age"] < 18:
            identity = identity.replace("adult face", "face")
        parts.append(identity)
        natural.append(identity)
    for control_id in ("breast", "penis", "pose", "location", "content_mode", "outfit"):
        if not is_visible(control_id, values, library):
            continue
        item = option(library, control_id, values[control_id])
        if control_id == "breast":
            text = _breast_prompt(values, library)
            parts.append(text)
            natural.append(text)
        elif control_id == "content_mode" and values["content_mode"] == "nsfw" and not species.get("humanoid", True):
            text = "nsfw, non-humanoid subject, no human features, no childlike features"
            parts.append(text)
            natural.append(text)
        else:
            parts.append(item["prompt"])
            natural.append(item.get("natural_prompt", item["prompt"]))
    style = option(library, "style", values["style"])
    face = quality["face"] if species.get("humanoid", True) else ""
    object_style = style.get("object_prompt") if not species.get("humanoid", True) else None
    parts.extend([object_style or style["prompt"], face])
    natural.extend([object_style or style.get("natural_prompt", style["prompt"]), face])
    negative_extra = quality["negative_safe_extra"] if values["content_mode"] == "safe" else quality["negative_nsfw_extra"]
    negative = ", ".join([quality["negative"], negative_extra])
    engine_settings = dict(library["engines"][engine])
    prompt = ", ".join(item for item in parts if item)
    natural_prompt = "Single standalone image, one character only. " + ", ".join(item for item in natural if item)
    natural_prompt += ". No text, watermark, collage, or multiple views."
    family = engine_settings["family"]
    return {
        "values": values,
        "engine": engine,
        "family": family,
        "prompt": natural_prompt if family == "natural" else prompt,
        "tag_prompt": prompt,
        "natural_prompt": natural_prompt,
        "negative": negative if engine_settings.get("negative") else "",
        "negative_unfiltered": negative,
        "settings": engine_settings,
        "visible_controls": visible_controls(values, library),
    }


def check_studio_mode(result):
    """Режим 18+ в Студии предназначен для рисованных персонажей."""
    values = result["values"]
    if values["content_mode"] == "nsfw" and (
        result["family"] != "sdxl" or values["style"] in {
            "photorealism", "semi_real", "orange_3d", "disney_3d", "game_cg"
        }
    ):
        raise PromptError("Для NSFW выбери рисованный стиль и Animagine или NoobAI "
                          "либо вернись в обычный режим.")


def combination_counts(library=None):
    library = library or load_library()
    excluded = {"age", "gender", "breast", "penis", "content_mode", "outfit", "character_preset", "species"}
    base = math.prod(
        len(control.get("options", []))
        for key, control in library["controls"].items()
        if key not in excluded and control.get("type") != "range"
    )
    age = library["controls"]["age"]
    outfit_count = len(library["controls"]["outfit"]["options"])
    breast_count = len(library["controls"]["breast"]["options"])
    penis_count = len(library["controls"]["penis"]["options"])
    safe_variants = 0
    nsfw_variants = 0
    for species in library["controls"]["species"]["options"]:
        humanoid = species.get("humanoid", True)
        for value in range(age["min"], age["max"] + 1):
            adult = value >= age["nsfw_min"]
            for gender in library["controls"]["gender"]["options"]:
                breast = breast_count if humanoid and adult and gender["id"] in ("female", "intersex") else 1
                penis = penis_count if humanoid and adult and gender["id"] in ("male", "intersex") else 1
                safe_variants += outfit_count * breast
                if adult or not species.get("age_relevance", True):
                    nsfw_variants += breast * penis
    safe = base * safe_variants
    nsfw = base * nsfw_variants
    return {"safe": safe, "nsfw": nsfw, "total": safe + nsfw}


def validate_library(library=None):
    library = library or load_library()
    errors = []
    for control_id, control in library["controls"].items():
        ids = [item["id"] for item in control.get("options", [])]
        if len(ids) != len(set(ids)):
            errors.append(f"Дубли значений в {control_id}")
        for item in control.get("options", []):
            for engine in item.get("recommended_engines", []):
                if engine not in library["engines"]:
                    errors.append(f"Неизвестный движок {engine} в {control_id}/{item['id']}")
        if control.get("type") != "range":
            try:
                option(library, control_id, library["defaults"][control_id])
            except PromptError as exc:
                errors.append(str(exc))
    try:
        build_prompt(library=library)
    except PromptError as exc:
        errors.append(str(exc))
    return errors
