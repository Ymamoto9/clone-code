# -*- coding: utf-8 -*-
"""Каталог моделей установщика: «ветки» (база, зрение, картинки, видео) — в каждой список моделей,
и каждая модель ставится отдельной галочкой.

ЧТО скачивать (файлы, источники) — catalog.py; СКОЛЬКО весит — catalog.json (живые API);
факты о моделях (оценки в тестах, цензура) — facts.json рядом (ключ = id модели; источники указаны там же).
Модель, которая не влезает в память, в мастере серая и некликабельная (см. core.model_status).
"""
import json
import os

import catalog

HERE = os.path.dirname(os.path.abspath(__file__))

BRANCHES = [
    {"id": "base", "icon": "🧠", "title": "База — языковые модели агента",
     "hint": "Хотя бы одну. «Быстрая» отвечает на простое за секунды, «мозг» решает сложное. "
             "Можно поставить несколько: самая большая станет мозгом, самая маленькая — быстрой, остальные появятся в меню моделей."},
    {"id": "vision", "icon": "👁", "title": "Зрение",
     "hint": "Агент видит картинки: читает скриншоты и сам проверяет то, что сгенерировал."},
    {"id": "image", "icon": "🎨", "title": "Студия — модели изображений",
     "hint": "Готовые решения, генерация по описанию и ИИ-правка используют эти модели. Локальные фильтры, съёмка, коллажи и обучение уже входят в приложение."},
    {"id": "video", "icon": "🎬", "title": "Генерация видео",
     "hint": "Оживляет картинку по описанию движения. Требует много видеопамяти и места на диске."},
    {"id": "extra", "icon": "🧩", "title": "Дополнительные функции",
     "hint": "Эти функции можно добавить позже через меню модели агента."},
]
BRANCH_BY_ID = {b["id"]: b for b in BRANCHES}

GB = 1024 ** 3

# kind:  llm — языковая модель (llama.cpp)   vlm — зрение   image — картинка (ComfyUI)   video — видео
# role (для llm): fast — «быстрая»   brain — «мозг»
# tested: проверено автором в Clone Code на реальной установке
MODELS = [
    # ---------------------------------------------------------- база
    {"id": "qwen3_4b", "kind": "llm", "branch": "base", "role": "fast", "name": "Qwen3-4B-Instruct-2507", "vendor": "Alibaba Qwen",
     "items": ["llm_fast"], "params": "4B", "moe": False, "tested": True,
     "what": "Быстрая модель: роутер, простой чат, мелкие правки кода и файлов.",
     "best": "мгновенные ответы · простые задачи · слабое железо"},
    {"id": "qwen36_35b", "kind": "llm", "branch": "base", "role": "brain", "name": "Qwen3.6-35B-A3B", "vendor": "Alibaba Qwen",
     "items": ["llm_brain"], "params": "35B, активно 3B", "moe": True, "tested": True,
     "what": "«Мозг» агента: сложный код, длинные задачи, проекты. Эксперты считает из ОЗУ — работает даже на 8 ГБ видеопамяти.",
     "best": "код · файлы · долгие задачи — конфигурация автора"},
    {"id": "qwen4_35b", "kind": "llm", "branch": "base", "role": "brain", "name": "Qwen4-35B-A3B · Q4_K_M", "vendor": "Alibaba Qwen",
     "items": ["llm_qwen4_35b"], "params": "35B, активно 3B", "moe": True, "tested": False,
     "what": "Новейший и самый сильный открытый мозг: длинный контекст, сложные рассуждения, понимает картинки.",
     "best": "самые сложные задачи · контекст до 1M токенов"},
    {"id": "qwen4_35b_iq3", "kind": "llm", "branch": "base", "role": "brain", "name": "Qwen4-35B-A3B · IQ3_S (эконом)", "vendor": "Alibaba Qwen",
     "items": ["llm_qwen4_35b_iq3_p1", "llm_qwen4_35b_iq3_p2"], "params": "35B, активно 3B", "moe": True, "tested": False,
     "what": "Та же Qwen4, но ужата сильнее: на 6 ГБ меньше, качество чуть ниже.",
     "best": "Qwen4 на 32 ГБ оперативки"},
    {"id": "minicpm5_15b", "kind": "llm", "branch": "base", "role": "brain", "name": "MiniCPM5-15B-A2.5B", "vendor": "OpenBMB",
     "items": ["llm_minicpm5_15b"], "params": "15B, активно 2.5B", "moe": True, "tested": False,
     "what": "Компактный мозг: приличное качество при малом весе, очень длинный контекст.",
     "best": "ноутбуки · середина между 4B и 35B"},
    {"id": "inkling2_mini", "kind": "llm", "branch": "base", "role": "brain", "name": "Inkling-2-Mini · без цензуры", "vendor": "Thinking Machines",
     "items": ["llm_inkling2_mini"], "params": "26B MoE", "moe": True, "tested": False,
     "what": "Мозг-середняк с пониманием картинок и контекстом до 1M токенов. Здесь — версия без цензуры.",
     "best": "длинные документы · картинки в диалоге"},
    {"id": "gemma4_26b", "kind": "llm", "branch": "base", "role": "brain", "name": "Gemma 4 26B-A4B", "vendor": "Google",
     "items": ["llm_gemma4_26b"], "params": "26B, активно 4B", "moe": True, "tested": False,
     "what": "Мозг от Google: сильный на текстах, рассуждениях и мультимодальности.",
     "best": "тексты · рассуждения · 100+ языков"},
    {"id": "gemma4_31b", "kind": "llm", "branch": "base", "role": "brain", "name": "Gemma 4 31B", "vendor": "Google",
     "items": ["llm_gemma4_31b"], "params": "31B", "moe": False, "tested": False,
     "what": "Самый сильный мозг от Google: плотная 31B, топовые оценки в таблице Gemma 4. Медленнее MoE на слабом железе.",
     "best": "тексты · рассуждения · код · 100+ языков"},
    {"id": "gemma4_12b", "kind": "llm", "branch": "base", "role": "brain", "name": "Gemma 4 12B", "vendor": "Google",
     "items": ["llm_gemma4_12b"], "params": "12B", "moe": False, "tested": False,
     "what": "Плотная модель на 12B: качественнее маленьких, заметно медленнее MoE на слабом железе.",
     "best": "тексты и рассуждения без MoE"},
    {"id": "gemma4_e4b", "kind": "llm", "branch": "base", "role": "fast", "name": "Gemma 4 E4B", "vendor": "Google",
     "items": ["llm_gemma4_e4b"], "params": "эфф. 4B", "moe": False, "tested": False,
     "what": "Быстрая модель от Google с пониманием картинок.",
     "best": "быстрые ответы · картинки"},
    {"id": "gemma4_e2b", "kind": "llm", "branch": "base", "role": "fast", "name": "Gemma 4 E2B", "vendor": "Google",
     "items": ["llm_gemma4_e2b"], "params": "эфф. 2B", "moe": False, "tested": False,
     "what": "Самая лёгкая из Gemma: для очень слабых машин.",
     "best": "слабое железо · простой чат"},
    {"id": "nemotron_e4b", "kind": "llm", "branch": "base", "role": "fast", "name": "Nemotron-3.5-Bolt-E4B", "vendor": "NVIDIA",
     "items": ["llm_nemotron_e4b"], "params": "эфф. 4B", "moe": False, "tested": False,
     "what": "Быстрая модель NVIDIA с пониманием картинок.",
     "best": "быстрые ответы · картинки"},
    {"id": "nemotron_e2b", "kind": "llm", "branch": "base", "role": "fast", "name": "Nemotron-3.5-Bolt-E2B", "vendor": "NVIDIA",
     "items": ["llm_nemotron_e2b"], "params": "эфф. 2B", "moe": False, "tested": False,
     "what": "Лёгкая модель NVIDIA: шустрый чат на слабом железе.",
     "best": "слабое железо · простой чат"},
    {"id": "lfm3_17b", "kind": "llm", "branch": "base", "role": "fast", "name": "LFM3-1.7B · без цензуры", "vendor": "Liquid AI",
     "items": ["llm_lfm3_17b"], "params": "1.7B", "moe": False, "tested": False,
     "what": "Крошечная модель на 1 ГБ: выживет там, где больше ничего не запускается.",
     "best": "очень слабое железо · простой чат"},
    {"id": "nanbeige43_3b", "kind": "llm", "branch": "base", "role": "fast", "name": "Nanbeige4.3-3B", "vendor": "Nanbeige",
     "items": ["llm_nanbeige_3b"], "params": "3B", "moe": False, "tested": False,
     "what": "Небольшая модель для ролей и разговоров.",
     "best": "диалоги · ролевые игры"},

    # ---------------------------------------------------------- зрение
    {"id": "vlm_3b", "kind": "vlm", "branch": "vision", "name": "Qwen2.5-VL-3B", "vendor": "Alibaba Qwen",
     "items": ["vlm_3b", "vlm_3b_mmproj"], "params": "3B", "tested": True,
     "what": "Зрение на лёгкой модели: читает скриншоты, подписи, схемы.",
     "best": "скриншоты · документы · описание картинок"},
    {"id": "vlm_7b", "kind": "vlm", "branch": "vision", "name": "Qwen2.5-VL-7B", "vendor": "Alibaba Qwen",
     "items": ["vlm_7b", "vlm_7b_mmproj"], "params": "7B", "tested": False, "vram_rec": 8, "ram_min": 16,
     "what": "Зрение точнее: мелкий текст, таблицы, чертежи.",
     "best": "мелкий текст · таблицы · сложные сцены"},

    # ---------------------------------------------------------- картинки (engine = id в klod/gen.py)
    {"id": "animagine", "kind": "image", "branch": "image", "engine": "animagine", "name": "Animagine XL 4.0", "vendor": "Cagliostro Lab",
     "items": ["ckpt_animagine"], "style": "Аниме", "vram_min": 6, "vram_rec": 8, "cpu_ok": True, "tested": True,
     "what": "Аниме и манга: чистые линии, яркие цвета, персонажи.",
     "best": "аниме · манга · арты персонажей"},
    {"id": "noobai", "kind": "image", "branch": "image", "engine": "noobai", "name": "NoobAI-XL v1.1", "vendor": "Laxhar",
     "items": ["ckpt_noobai"], "style": "Аниме", "vram_min": 6, "vram_rec": 8, "cpu_ok": True, "tested": False,
     "what": "Аниме в разных стилях: знает больше персонажей и приёмов рисунка.",
     "best": "фан-арт · стили · портреты"},
    {"id": "sdxl", "kind": "image", "branch": "image", "engine": "sdxl", "name": "SDXL 1.0 base", "vendor": "Stability AI",
     "items": ["ckpt_sdxl_base"], "style": "Универсальная", "vram_min": 6, "vram_rec": 8, "cpu_ok": True, "tested": False,
     "what": "Базовая модель без специализации: понемногу всего, нейтральный стиль.",
     "best": "эксперименты · нейтральная картинка"},
    {"id": "juggernaut", "kind": "image", "branch": "image", "engine": "juggernaut", "name": "Juggernaut XL v9", "vendor": "RunDiffusion",
     "items": ["ckpt_juggernaut"], "style": "Фото", "vram_min": 6, "vram_rec": 8, "cpu_ok": True, "tested": False,
     "what": "Фотореализм на SDXL: люди, пейзажи, предметы как на снимке.",
     "best": "фото · портреты · концепты"},
    {"id": "ideogram", "kind": "image", "branch": "image", "engine": "ideogram", "name": "Ideogram 4.6", "vendor": "Ideogram",
     "items": ["ideo_dm", "ideo_vae", "ideo_magic", "te_qwen3vl"], "style": "Фото", "vram_min": 8, "vram_rec": 12, "ram_min": 32, "gated": True,
     "tested": True,
     "what": "Фотографичные картинки, надписи без ошибок, правка фото по описанию. Понимает русский. Нужен токен Hugging Face.",
     "best": "надписи на картинке · правка фото · реалистичные люди"},
    {"id": "qwen", "kind": "image", "branch": "image", "engine": "qwen", "name": "Qwen Image 2.1", "vendor": "Alibaba Qwen",
     "items": ["qwen_dm", "qwen_vae", "te_qwen3vl"], "style": "Фото", "vram_min": 8, "vram_rec": 12, "ram_min": 32, "tested": False,
     "what": "Реалистичные картинки и иллюстрации с плотными деталями. Понимает русский.",
     "best": "пейзажи · плакаты · детали"},
    {"id": "flux_schnell", "kind": "image", "branch": "image", "engine": "flux_schnell", "name": "FLUX.1 schnell", "vendor": "Black Forest Labs",
     "items": ["flux_schnell_fp8"], "style": "Фото", "vram_min": 8, "vram_rec": 12, "ram_min": 24, "tested": False,
     "what": "Самая быстрая из тяжёлых: картинка за 4 шага, хорошая композиция и анатомия.",
     "best": "быстрые наброски · серии картинок"},
    {"id": "flux_dev", "kind": "image", "branch": "image", "engine": "flux_dev", "name": "FLUX.1 dev", "vendor": "Black Forest Labs",
     "items": ["flux_dev_fp8"], "style": "Фото", "vram_min": 8, "vram_rec": 12, "ram_min": 24, "tested": False,
     "what": "Эталон качества FLUX: композиция, анатомия, следование промпту. Лицензия — только некоммерческое использование.",
     "best": "качество · сложные промпты · img2img"},

    # ---------------------------------------------------------- видео
    {"id": "wan22_i2v", "kind": "video", "branch": "video", "engine": "wan", "name": "Wan 2.2 · видео по кадру", "vendor": "Alibaba Wan",
     "items": ["wan_high", "wan_low", "wan_te", "wan_vae", "wan_lora_high", "wan_lora_low"], "nodes": ["node_ComfyUI-GGUF", "node_ComfyUI-WanLightx2vScheduler"],
     "vram_min": 8, "ram_min": 24, "tested": True,
     "what": "Оживляет картинку: 3 секунды движения по короткому описанию (560×720, 16 кадров/с).",
     "best": "плавные движения · камера · волосы и ткани на ветру"},
]
MODEL_BY_ID = {m["id"]: m for m in MODELS}

EXTRAS = [
    {"id": "voice", "icon": "🎤", "name": "Голосовой ввод", "requires_models": "base",
     "desc": "Кнопка микрофона в окне (модель распознавания скачается при первом нажатии) и голосовые сообщения в Telegram."},
    {"id": "telegram", "icon": "✈️", "name": "Telegram-бот", "requires_models": "base",
     "desc": "Пиши агенту из телефона. Токен бота можно вставить сейчас или позже в config.json."},
]

# Общие файлы: считаются один раз, что бы ни было отмечено
SHARED_ITEMS = {"te_qwen3vl"}
COMFY_ITEMS = ["comfy_nvidia", "comfy_nvidia_cu126", "comfy_amd", "comfy_intel"]

_FACTS = None


def facts():
    """facts.json: {model_id: {bench: [...], index: "...", censor: "...", censor_level: "...", src: [...]}}."""
    global _FACTS
    if _FACTS is None:
        _FACTS = {}
        try:
            with open(os.path.join(HERE, "facts.json"), encoding="utf-8") as f:
                _FACTS = json.load(f)
        except (OSError, ValueError):
            _FACTS = {}
    return _FACTS


def popularity(repo):
    """Лайки и скачивания за месяц на Hugging Face (из catalog.json; 0, если данных нет)."""
    st = catalog.data().get("hf_stats", {}).get(repo) or {}
    return int(st.get("likes") or 0), int(st.get("downloads") or 0)


def model(mid):
    """Модель + живые данные: size (байты), facts, pop (лайки, скачивания/мес)."""
    m = dict(MODEL_BY_ID[mid])
    m["size"] = sum(catalog.item(i)["size"] for i in m["items"])
    m["facts"] = facts().get(mid) or {}
    m["pop"] = popularity(catalog.SPECS[m["items"][0]]["repo"])
    return m


def models_of(branch, hw=None):
    return [m for m in MODELS if m["branch"] == branch]
