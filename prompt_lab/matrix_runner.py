import argparse
import json
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from prompt_lab.prompt_builder import build_prompt, load_library

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
PLAN_PATH = ROOT / "matrix_plan.json"
BASE_URL = "http://127.0.0.1:8188"


def matrix_cases(library=None):
    library = library or load_library()
    cases = []

    def add(case_id, group, engine, values, seed):
        cases.append({"id": case_id, "group": group, "engine": engine, "values": values, "seed": seed})

    for index, style in enumerate(library["controls"]["style"]["options"], 1):
        add(
            f"style_{index:02d}_{style['id']}",
            "styles",
            style["recommended_engines"][0],
            {"character_preset": "elf_proven", "style": style["id"], "pose": "standing_front", "location": "studio_white"},
            410000 + index,
        )

    combinations = [
        ("baseline", "custom", {}),
        ("elf_18", "elf_proven", {"age": 18, "pose": "standing_front", "location": "forest"}),
        ("elf_999", "elf_proven", {"age": 999, "pose": "walking", "location": "moon_forest"}),
        ("redhead_hotel", "redhead_proven", {"pose": "reclining", "location": "luxury_bedroom"}),
        ("pink_office", "pink_proven", {"pose": "sitting", "location": "office"}),
        ("lizard_grotto", "lizard_proven", {"pose": "side", "location": "grotto"}),
        ("male_tpose", "male_custom", {"pose": "t_pose", "location": "studio_white"}),
        ("male_65", "male_custom", {"age": 65, "body": "full", "pose": "hands_hips", "location": "office"}),
        ("slim_meadow", "custom", {"age": 22, "body": "very_slim", "breast": "small", "skin": "porcelain", "outfit": "sundress", "pose": "three_quarter", "location": "meadow"}),
        ("full_city", "custom", {"age": 45, "body": "very_full", "breast": "huge", "skin": "deep", "outfit": "evening", "pose": "portrait", "location": "night_city"}),
        ("male_rooftop", "male_custom", {"age": 30, "body": "very_full", "skin": "brown", "pose": "running", "location": "rooftop"}),
        ("intersex_safe", "custom", {"age": 35, "gender": "intersex", "body": "curvy", "breast": "large", "penis": "huge", "pose": "leaning_wall", "location": "library"}),
        ("demon_balcony", "custom", {"age": 300, "species": "demon", "skin": "medium", "outfit": "fantasy", "pose": "back", "location": "balcony"}),
        ("vampire_museum", "male_custom", {"age": 999, "species": "vampire", "skin": "porcelain", "pose": "portrait", "location": "museum"}),
        ("android_city", "custom", {"age": 24, "species": "android", "body": "slim", "pose": "portrait", "location": "night_city"}),
        ("catfolk_arcade", "custom", {"age": 21, "species": "catfolk", "outfit": "hoodie", "pose": "dancing", "location": "arcade"}),
        ("orc_forest", "male_custom", {"age": 50, "species": "orc", "body": "athletic", "skin": "medium", "pose": "arms_crossed", "location": "forest"}),
        ("mermaid_beach", "custom", {"age": 30, "species": "mermaid", "pose": "sitting", "location": "beach"}),
        ("angel_meadow", "custom", {"age": 27, "species": "angel", "outfit": "fantasy", "pose": "jumping", "location": "meadow"}),
        ("fairy_library", "custom", {"age": 19, "species": "fairy", "outfit": "sundress", "pose": "three_quarter", "location": "library"}),
        ("dark_elf_80", "elf_proven", {"age": 80, "species": "dark_elf", "pose": "kneeling", "location": "cozy_bedroom"}),
        ("human_18_cafe", "male_custom", {"age": 18, "pose": "walking", "location": "rain_cafe"}),
        ("human_90_library", "custom", {"age": 90, "body": "very_full", "outfit": "winter", "pose": "portrait", "location": "library"}),
        ("adult_nsfw", "elf_proven", {"age": 300, "content_mode": "nsfw", "pose": "standing_front", "location": "grotto"}),
    ]
    for index, (name, preset, overrides) in enumerate(combinations, 1):
        values = {"character_preset": preset, "style": "neon_veil_gloss"}
        values.update(overrides)
        add(f"combo_{index:02d}_{name}", "combinations", "animagine", values, 420000 + index)

    identity_poses = ["standing_front", "sitting", "walking"]
    identity_locations = ["rain_cafe", "meadow", "luxury_bedroom"]
    for preset_index, preset in enumerate(("elf_proven", "redhead_proven", "pink_proven"), 1):
        index = 0
        for pose in identity_poses:
            for location in identity_locations:
                index += 1
                add(
                    f"identity_{preset}_{index:02d}_{pose}_{location}",
                    f"identity_{preset}",
                    "animagine",
                    {"character_preset": preset, "style": "neon_veil_gloss", "pose": pose, "location": location},
                    430000 + preset_index,
                )

    model_scenarios = [
        ("neon", {"character_preset": "elf_proven", "style": "neon_veil_gloss", "pose": "three_quarter", "location": "rain_cafe"}),
        ("photo", {"character_preset": "redhead_proven", "style": "photorealism", "pose": "portrait", "location": "night_city"}),
        ("comic", {"character_preset": "male_custom", "style": "comic", "pose": "hands_hips", "location": "rooftop"}),
    ]
    for scenario_index, (name, values) in enumerate(model_scenarios, 1):
        for engine in ("animagine", "noobai", "ideogram", "qwen"):
            add(f"model_{name}_{engine}", f"models_{name}", engine, values, 440000 + scenario_index)

    if len(cases) != 83 or len({case["id"] for case in cases}) != 83:
        raise RuntimeError("Матрица должна содержать 83 уникальных случая.")
    return cases


def write_plan(library=None):
    library = library or load_library()
    plan = []
    for case in matrix_cases(library):
        built = build_prompt(case["values"], case["engine"], library)
        plan.append(dict(case, prompt=built["prompt"], tag_prompt=built["tag_prompt"], natural_prompt=built["natural_prompt"],
                         negative=built["negative"], negative_unfiltered=built["negative_unfiltered"], settings=built["settings"]))
    PLAN_PATH.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def request_json(url, data=None, timeout=90):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
    return json.loads(body) if body else None


def wait_queue(base_url):
    while True:
        queue = request_json(base_url + "/queue")
        if not queue.get("queue_running") and not queue.get("queue_pending"):
            return
        print("ComfyUI занят другой задачей; жду освобождения очереди.", flush=True)
        time.sleep(10)


def graph_for(case):
    from klod import gen

    settings = case["settings"]
    width = settings.get("width", 832)
    height = settings.get("height", 1216)
    prefix = "prompt_lab/" + case["id"]
    family = settings["family"]
    if family == "sdxl":
        engine = {"ckpt": settings["checkpoint"], "load_text": "Загружаю SDXL"}
        graph, _, _, _ = gen.graph_ckpt_t2i(engine, case["prompt"], case["negative"], width, height, case["seed"],
                                            settings["steps"], settings["cfg"], prefix)
    elif case["engine"] == "qwen":
        graph, _, _, _ = gen.graph_qwen_t2i(case["prompt"], case["negative"], width, height, case["seed"], settings["steps"], prefix)
    elif case["engine"] == "ideogram":
        graph, _, _, _ = gen.graph_ideogram_t2i(case["prompt"], width, height, case["seed"], False, prefix)
    else:
        raise RuntimeError(f"Неизвестное семейство: {family}")
    return graph


def download_image(base_url, image):
    query = urllib.parse.urlencode({"filename": image["filename"], "subfolder": image.get("subfolder", ""),
                                    "type": image.get("type", "output")})
    with urllib.request.urlopen(base_url + "/view?" + query, timeout=90) as response:
        return response.read()


def run_case(case, base_url):
    wait_queue(base_url)
    started = time.monotonic()
    response = request_json(base_url + "/prompt", {"prompt": graph_for(case)})
    prompt_id = response["prompt_id"]
    deadline = started + 1800
    while time.monotonic() < deadline:
        history = request_json(base_url + "/history/" + prompt_id)
        if prompt_id in history:
            entry = history[prompt_id]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(json.dumps(status, ensure_ascii=False))
            if status.get("completed"):
                break
        time.sleep(1)
    else:
        raise TimeoutError("Превышено 30 минут ожидания: " + case["id"])
    images = []
    for node_output in entry.get("outputs", {}).values():
        images.extend(node_output.get("images", []))
    if not images:
        raise RuntimeError("ComfyUI не вернул изображение: " + case["id"])
    target = OUTPUT / (case["id"] + ".png")
    target.write_bytes(download_image(base_url, images[0]))
    return {"id": case["id"], "group": case["group"], "engine": case["engine"], "status": "done",
            "file": target.name, "prompt_id": prompt_id, "seconds": round(time.monotonic() - started, 2)}


def run_matrix(plan, only=None, groups=None, limit=None, base_url=BASE_URL):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest_path = OUTPUT / "manifest.json"
    if manifest_path.exists():
        results = {item["id"]: item for item in json.loads(manifest_path.read_text(encoding="utf-8"))}
    else:
        results = {}
    selected = [case for case in plan if (not only or case["id"] in only) and (not groups or case["group"] in groups)]
    selected.sort(key=lambda case: case["engine"])
    if limit:
        selected = selected[:limit]
    previous_engine = None
    for index, case in enumerate(selected, 1):
        target = OUTPUT / (case["id"] + ".png")
        if target.exists() and results.get(case["id"], {}).get("status") == "done":
            print(f"[{index}/{len(selected)}] Пропуск готового {case['id']}", flush=True)
            continue
        if previous_engine is not None and case["engine"] != previous_engine:
            wait_queue(base_url)
            request_json(base_url + "/free", {"unload_models": True, "free_memory": False})
        previous_engine = case["engine"]
        print(f"[{index}/{len(selected)}] {case['id']} ({case['engine']})", flush=True)
        try:
            result = run_case(case, base_url)
        except Exception as exc:
            result = {"id": case["id"], "group": case["group"], "engine": case["engine"], "status": "error", "error": str(exc)}
            print("ОШИБКА: " + str(exc), flush=True)
        results[case["id"]] = result
        ordered = [results[item["id"]] for item in plan if item["id"] in results]
        manifest_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")
        if result["status"] == "done":
            print(f"Готово за {result['seconds']} с: {target.name}", flush=True)
    return results


def contact_sheets(plan):
    from PIL import Image, ImageDraw, ImageFont

    destination = OUTPUT / "contacts"
    destination.mkdir(parents=True, exist_ok=True)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 14)
    except OSError:
        font = ImageFont.load_default()
    grouped = defaultdict(list)
    for case in plan:
        grouped[case["group"]].append(case)
    for group, cases in grouped.items():
        missing = [case["id"] for case in cases if not (OUTPUT / (case["id"] + ".png")).exists()]
        if missing:
            print(f"Контактный лист {group}: пропущено {len(missing)} отсутствующих изображений.")
            continue
        columns = 5 if group == "styles" else 6 if group == "combinations" else 2 if group.startswith("models_") else 3
        thumb_w, thumb_h, label_h = (320, 480, 34) if group.startswith("models_") else (208, 312, 34)
        rows = (len(cases) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * thumb_w, rows * (thumb_h + label_h)), "#171923")
        draw = ImageDraw.Draw(sheet)
        for index, case in enumerate(cases):
            image = Image.open(OUTPUT / (case["id"] + ".png")).convert("RGB")
            image.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
            x = (index % columns) * thumb_w
            y = (index // columns) * (thumb_h + label_h)
            sheet.paste(image, (x + (thumb_w - image.width) // 2, y + (thumb_h - image.height) // 2))
            label = case["id"].replace(group + "_", "")
            draw.text((x + 4, y + thumb_h + 8), label[:42], fill="white", font=font)
        target = destination / (group + ".jpg")
        sheet.save(target, quality=92)
        print(target, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--contacts-only", action="store_true")
    parser.add_argument("--case", action="append", dest="only")
    parser.add_argument("--group", action="append", dest="groups")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--url", default=BASE_URL)
    args = parser.parse_args()
    plan = write_plan()
    print(f"Матрица: {len(plan)} случаев; файл {PLAN_PATH}", flush=True)
    if args.plan_only:
        return
    if args.contacts_only:
        contact_sheets(plan)
        return
    results = run_matrix(plan, args.only, args.groups, args.limit, args.url)
    errors = [item for item in results.values() if item["status"] == "error"]
    print(f"Итог: {sum(item['status'] == 'done' for item in results.values())} готово, {len(errors)} ошибок.", flush=True)
    contact_sheets(plan)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
