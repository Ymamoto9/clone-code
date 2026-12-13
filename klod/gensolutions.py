"""Локальные решения v1. Файл описывает выбор пользователя, граф строит только gen."""
from . import gen, genmodels


RECIPES = {
    "action": dict(title="Кадр из боевика", modes=["edit"], preview="action-421.png",
                   engines=["ideogram", "juggernaut", "sdxl"],
                   example="Герой уходит от погони под дождём",
                   base="live action chase sequence, dramatic low angle, driving rain, headlights streak through mist behind the sharp subject, windblown debris, cinematic shadows"),
    "urban": dict(title="Городское аниме", modes=["t2i", "edit"], preview="urban-421.png",
                  engines=["animagine", "ideogram", "sdxl"],
                  example="Взрослая велокурьерка в жёлтом плаще над вечерним городом",
                  base="original anime character, cinematic composition, muted colors, expressive hand drawn ink lines, dramatic contrast, detailed city skyline"),
}
GROUPS = {
    "style": ("Стиль", {"film": ("🎞 Плёнка", "35mm film grain"), "noir": ("◐ Нуар", "monochrome noir")}),
    "pose": ("Поза", {"run": ("🏃 Бег", "running"), "turn": ("↶ Вполоборота", "looking over shoulder")}),
    "shot": ("План", {"close": ("👤 Крупный", "close-up portrait"), "wide": ("▭ Общий", "wide establishing shot")}),
    "light": ("Свет", {"rim": ("☀ Контровой", "warm rim light"), "neon": ("🟣 Неон", "magenta and cyan neon lighting")}),
    "background": ("Фон", {"roof": ("🏙 Крыша", "on a rooftop"), "street": ("🌆 Улица", "wet city street")}),
}


def catalog():
    sizes = {}
    for engine in gen.engines():
        if any(engine["id"] in r["engines"] for r in RECIPES.values()):
            sizes[engine["id"]] = sum(genmodels.remaining_bytes(genmodels.item(f)) for f in engine["missing"])
    return {"recipes": RECIPES, "groups": GROUPS, "missing_bytes": sizes}


def check(condition):
    if not condition:
        raise gen.GenError("Проверь формат решения v1, модель и значения настроек.")


def validate(p):
    check(isinstance(p, dict) and set(p) == {"id", "version", "kind", "engine", "seed", "strength", *GROUPS})
    check(type(p["version"]) is int and p["version"] == 1 and isinstance(p["id"], str))
    r = RECIPES.get(p["id"])
    check(r and p["kind"] in r["modes"] and p["engine"] in r["engines"])
    check(type(p["strength"]) is int and 0 <= p["strength"] <= 100)
    check(type(p["seed"]) is int and 0 <= p["seed"] < 2**31)
    for key, (_, choices) in GROUPS.items():
        check(isinstance(p[key], str) and (p[key] == "auto" or p[key] in choices))
    return r


def package(p):
    r = validate(p)
    e = gen.engine_by_id(p["engine"])
    deps = [genmodels.item(f) for f in e["files"]]
    return dict(format="clone-code.solution", version=1, title=r["title"], author="Clone Code",
                examples=[r["example"]], inputs=["photo"] if p["kind"] == "edit" else ["text"],
                engines=r["engines"], dependencies=[d["file"] for d in deps],
                licenses=[d["license"] for d in deps],
                tested=[{"comfyui": "0.48.1", "engine": "ideogram", "modes": ["edit"]}]
                if p["id"] == "action" else [{"comfyui": "0.48.1", "engine": "animagine", "modes": ["t2i", "edit"]}],
                limits=["Поза и сходство приблизительны"], editable=list(GROUPS) + ["engine", "seed", "strength"],
                parameters=p, reproduction={"steps": e["steps"], "cfg": e.get("cfg"), "graph": 1})


def prepare(spec):
    p = spec["solution"]
    r = validate(p)
    e = gen.engine_by_id(p["engine"])
    text = spec.get("description", "")
    check(isinstance(text, str) and len(text) <= 1500)
    edit = p["kind"] == "edit"
    parts = [r["base"]]
    if edit and e["family"] == "ideogram":
        parts.insert(0, "Restyle the reference as follows, preserve the subject's identity")
    if p["id"] == "action" and p["background"] == "auto" and not text.strip():
        parts.append("replace the entire background with a rain-soaked city street at night, speeding cars in pursuit")
    if not edit and not text.strip():
        parts.append("adult bicycle courier in a yellow raincoat above the city at dusk")
    parts.extend(choices[p[k]][1] for k, (_, choices) in GROUPS.items() if p[k] != "auto")
    if text.strip():
        parts.append(text.strip())
    task = dict(kind=p["kind"], engine=e["id"], prompt=", ".join(parts), description=text, solution_title=r["title"],
                solution=p, seed=p["seed"], steps=e["steps"], cfg=e.get("cfg"), magic=False)
    if edit:
        task["photos"] = (spec.get("photos") or [])[:1]
        task["keep"] = round(35 - .32 * p["strength"], 2)
        if e["family"] != "ideogram":
            task.update(denoise=round(.2 + .0075 * p["strength"], 4), negative=e.get("default_negative", ""))
    else:
        task.update(ratio="2:3", mp=e["default_mp"], count=1)
    return task
