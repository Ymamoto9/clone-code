# -*- coding: utf-8 -*-
"""Каталог установщика: ЧТО скачивать, ОТКУДА и КУДА класть.

Логика (id -> назначение, папка, функция) живёт здесь. Размеры, sha256 и прямые ссылки
лежат в catalog.json — их снимает с живых API команда `python installer/update_catalog.py`
(GitHub Releases + Hugging Face), чтобы в каталоге не было цифр, записанных руками.

Ссылки на модели — официальные страницы Hugging Face; каждая модель распространяется
по своей лицензии (см. README, раздел «Лицензии моделей»).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
APP_VERSION = "4.3.0"          # версия приложения/установщика (совпадает с тегом релиза GitHub)
PYTHON_VERSION = "3.14"        # версия Python, которую ставит установщик через uv

LLAMA_TAG = "b13146"           # сборка llama.cpp (ggml-org/llama.cpp)
COMFY_TAG = "v0.48.0"          # релиз ComfyUI portable (comfyanonymous/ComfyUI)
UV_TAG = "0.13.14"             # uv (astral-sh/uv)
FFMPEG_TAG = "9.1"             # ffmpeg (GyanD/codexffmpeg)

# Кастомные ноды ComfyUI (без GGUF-загрузчика не считается видео, без планировщика — рецепт Wan)
NODES = {
    "ComfyUI-GGUF": ("city96/ComfyUI-GGUF", "6ea2651e7df66d7585f6ffee804b20e92fb38b8a"),
    "ComfyUI-WanLightx2vScheduler": ("opparco/ComfyUI-WanLightx2vScheduler", "0eaef6301d61b64533c29be5b67b476d386f3c36"),
}

LLAMA_BACKENDS = {
    "cuda-12.4": ("llama-b13146-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"),
    "cuda-13.5": ("llama-b13146-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"),
    "vulkan": ("llama-b13146-bin-win-vulkan-x64.zip",),
    "cpu": ("llama-b13146-bin-win-cpu-x64.zip",),
}
LLAMA_TITLES = {"cuda-12.4": "llama.cpp · CUDA 12.4", "cuda-13.5": "llama.cpp · CUDA 13.5",
                "vulkan": "llama.cpp · Vulkan", "cpu": "llama.cpp · процессор"}

COMFY_VARIANTS = {
    "nvidia": "ComfyUI_windows_portable_nvidia.7z",
    "nvidia_cu126": "ComfyUI_windows_portable_nvidia_cu126.7z",
    "amd": "ComfyUI_windows_portable_amd.7z",
    "intel": "ComfyUI_windows_portable_intel.7z",
}
COMFY_TITLES = {"nvidia": "ComfyUI portable · NVIDIA CUDA", "nvidia_cu126": "ComfyUI portable · NVIDIA (старые карты)",
                "amd": "ComfyUI portable · AMD", "intel": "ComfyUI portable · Intel Arc"}

IDEOGRAM_REPO = "ideogram-ai/Ideogram-4.6-dev-Comfy"      # gated: нужен токен Hugging Face

# ---------------------------------------------------------------- сами файлы
# src:  github = ассет релиза GitHub   ghzip = архив ветки/коммита GitHub
#       hf    = файл репозитория Hugging Face
# kind: file | zip | 7z  (zip/7z распаковываются)
# dest: tools/<имя> | llama | llm | vlm | comfy | comfy_models/<подпапка> | comfy_node:<Имя>
# disk_gb: сколько места займёт после распаковки (для zip/7z), сверх самого архива
SPECS = {
    # --- инструменты
    "uv": {"src": "github", "repo": "astral-sh/uv", "tag": UV_TAG,
           "asset": "uv-x86_64-pc-windows-msvc.zip", "kind": "zip", "dest": "tools/uv",
           "title": "uv — ставит Python %s и зависимости" % PYTHON_VERSION, "disk_gb": 0.1},
    "ffmpeg": {"src": "github", "repo": "GyanD/codexffmpeg", "tag": FFMPEG_TAG,
               "asset": "ffmpeg-9.1-essentials_build.zip", "kind": "zip", "dest": "tools/ffmpeg",
               "strip_top": True, "title": "ffmpeg — голосовые сообщения в Telegram", "disk_gb": 0.5,
               "feature": "voice"},
    "node_ComfyUI-GGUF": {"src": "ghzip", "repo": NODES["ComfyUI-GGUF"][0], "ref": NODES["ComfyUI-GGUF"][1],
                          "kind": "zip", "dest": "comfy_node:ComfyUI-GGUF", "strip_top": True,
                          "title": "Ноды ComfyUI-GGUF (модели видео в GGUF)", "pip_requirements": True,
                          "disk_gb": 0.02, "feature": "video"},
    "node_ComfyUI-WanLightx2vScheduler": {"src": "ghzip", "repo": NODES["ComfyUI-WanLightx2vScheduler"][0],
                                          "ref": NODES["ComfyUI-WanLightx2vScheduler"][1],
                                          "kind": "zip", "dest": "comfy_node:ComfyUI-WanLightx2vScheduler",
                                          "strip_top": True, "title": "Ноды WanLightx2v (планировщик видео)",
                                          "disk_gb": 0.01, "feature": "video"},

    # --- llama.cpp (движок языковых моделей)
    "llama_cuda-12.4": {"src": "github", "repo": "ggml-org/llama.cpp", "tag": LLAMA_TAG,
                        "asset": LLAMA_BACKENDS["cuda-12.4"][0], "kind": "zip", "dest": "llama",
                        "title": LLAMA_TITLES["cuda-12.4"], "disk_gb": 0.85},
    "llama_cuda-12.4-cudart": {"src": "github", "repo": "ggml-org/llama.cpp", "tag": LLAMA_TAG,
                               "asset": LLAMA_BACKENDS["cuda-12.4"][1], "kind": "zip", "dest": "llama",
                               "title": "CUDA runtime 12.4 (библиотеки для llama.cpp)", "disk_gb": 0.55,
                               "marker": "cudart64_12.dll"},
    "llama_cuda-13.5": {"src": "github", "repo": "ggml-org/llama.cpp", "tag": LLAMA_TAG,
                        "asset": LLAMA_BACKENDS["cuda-13.5"][0], "kind": "zip", "dest": "llama",
                        "title": LLAMA_TITLES["cuda-13.5"], "disk_gb": 0.3},
    "llama_cuda-13.5-cudart": {"src": "github", "repo": "ggml-org/llama.cpp", "tag": LLAMA_TAG,
                               "asset": LLAMA_BACKENDS["cuda-13.5"][1], "kind": "zip", "dest": "llama",
                               "title": "CUDA runtime 13.5 (библиотеки для llama.cpp)", "disk_gb": 0.55,
                               "marker": "cudart64_13.dll"},
    "llama_vulkan": {"src": "github", "repo": "ggml-org/llama.cpp", "tag": LLAMA_TAG,
                     "asset": LLAMA_BACKENDS["vulkan"][0], "kind": "zip", "dest": "llama",
                     "title": LLAMA_TITLES["vulkan"], "disk_gb": 0.2},
    "llama_cpu": {"src": "github", "repo": "ggml-org/llama.cpp", "tag": LLAMA_TAG,
                  "asset": LLAMA_BACKENDS["cpu"][0], "kind": "zip", "dest": "llama",
                  "title": LLAMA_TITLES["cpu"], "disk_gb": 0.1},

    # --- языковые модели (GGUF)
    "llm_fast": {"src": "hf", "repo": "mahdisml/Huihui-Qwen3-4B-Instruct-2507-abliterated-Q4_K_M-GGUF",
                 "path": "huihui-qwen3-4b-instruct-2507-abliterated-q4_k_m.gguf",
                 "save_as": "Huihui-Qwen3-4B-Instruct-2507-abliterated-Q4_K_M.gguf",
                 "alt": [{"repo": "Yolozh/Huihui-Qwen3-4B-Instruct-2507-abliterated-Q4_K_M-GGUF",
                          "path": "huihui-qwen3-4b-instruct-2507-abliterated-q4_k_m.gguf"}],
                 "kind": "file", "dest": "llm", "title": "Qwen3-4B — быстрая модель агента",
                 "page": "https://huggingface.co/mahdisml/Huihui-Qwen3-4B-Instruct-2507-abliterated-Q4_K_M-GGUF",
                 "license": "Apache-2.0 (Qwen3-4B, abliterated-версия huihui-ai)"},
    "llm_brain": {"src": "hf", "repo": "huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF",
                  "path": "Huihui-Qwen3.6-35B-A3B-abliterated-ggml-model-Q4_K.gguf",
                  "save_as": "Huihui-Qwen3.6-35B-A3B-abliterated-Q4_K.gguf",
                  "kind": "file", "dest": "llm", "title": "Qwen3.6-35B-A3B — «мозг» агента",
                  "page": "https://huggingface.co/huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF",
                  "license": "Apache-2.0 (Qwen3.6-35B-A3B, abliterated-версия huihui-ai)"},
    "vlm_7b": {"src": "hf", "repo": "ggml-org/Qwen2.5-VL-7B-Instruct-GGUF",
               "path": "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf", "kind": "file", "dest": "vlm",
               "title": "Qwen2.5-VL-7B — зрение (глаза агента)",
               "page": "https://huggingface.co/ggml-org/Qwen2.5-VL-7B-Instruct-GGUF", "license": "Apache-2.0"},
    "vlm_7b_mmproj": {"src": "hf", "repo": "ggml-org/Qwen2.5-VL-7B-Instruct-GGUF",
                      "path": "mmproj-Qwen2.5-VL-7B-Instruct-f16.gguf", "save_as": "mmproj-f16.gguf",
                      "kind": "file", "dest": "vlm", "title": "Qwen2.5-VL-7B — проектор изображений",
                      "page": "https://huggingface.co/ggml-org/Qwen2.5-VL-7B-Instruct-GGUF", "license": "Apache-2.0"},
    "vlm_3b": {"src": "hf", "repo": "ggml-org/Qwen2.5-VL-3B-Instruct-GGUF",
               "path": "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf", "kind": "file", "dest": "vlm",
               "title": "Qwen2.5-VL-3B — зрение (глаза агента, лёгкая)",
               "page": "https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF", "license": "Qwen Research License (некоммерческая)"},
    "vlm_3b_mmproj": {"src": "hf", "repo": "ggml-org/Qwen2.5-VL-3B-Instruct-GGUF",
                      "path": "mmproj-Qwen2.5-VL-3B-Instruct-f16.gguf", "save_as": "mmproj-f16.gguf",
                      "kind": "file", "dest": "vlm", "title": "Qwen2.5-VL-3B — проектор изображений",
                      "page": "https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF", "license": "Qwen Research License (некоммерческая)"},

    # --- ComfyUI portable (движок картинок и видео)
    "comfy_nvidia": {"src": "github", "repo": "comfyanonymous/ComfyUI", "tag": COMFY_TAG,
                     "asset": COMFY_VARIANTS["nvidia"], "kind": "7z", "dest": "comfy",
                     "title": COMFY_TITLES["nvidia"], "disk_gb": 4.9},
    "comfy_nvidia_cu126": {"src": "github", "repo": "comfyanonymous/ComfyUI", "tag": COMFY_TAG,
                           "asset": COMFY_VARIANTS["nvidia_cu126"], "kind": "7z", "dest": "comfy",
                           "title": COMFY_TITLES["nvidia_cu126"], "disk_gb": 4.9},
    "comfy_amd": {"src": "github", "repo": "comfyanonymous/ComfyUI", "tag": COMFY_TAG,
                  "asset": COMFY_VARIANTS["amd"], "kind": "7z", "dest": "comfy",
                  "title": COMFY_TITLES["amd"], "disk_gb": 4.9},
    "comfy_intel": {"src": "github", "repo": "comfyanonymous/ComfyUI", "tag": COMFY_TAG,
                    "asset": COMFY_VARIANTS["intel"], "kind": "7z", "dest": "comfy",
                    "title": COMFY_TITLES["intel"], "disk_gb": 4.9},

    # --- модели картинок (в <ComfyUI>/ComfyUI/models/)
    "ckpt_animagine": {"src": "hf", "repo": "cagliostrolab/animagine-xl-4.0", "path": "animagine-xl-4.0.safetensors",
                       "kind": "file", "dest": "comfy_models/checkpoints", "engine": "animagine",
                       "title": "Animagine XL 4.0 — аниме",
                       "page": "https://huggingface.co/cagliostrolab/animagine-xl-4.0", "license": "AGPL-3.0"},
    "ckpt_noobai": {"src": "hf", "repo": "Laxhar/noobai-XL-1.1", "path": "NoobAI-XL-v1.1.safetensors",
                    "kind": "file", "dest": "comfy_models/checkpoints", "engine": "noobai",
                    "title": "NoobAI-XL v1.1 — аниме и арт",
                    "page": "https://huggingface.co/Laxhar/noobai-XL-1.1", "license": "Fair AI Public Use 1.0-SD"},
    "ideo_dm": {"src": "hf", "repo": IDEOGRAM_REPO, "path": "diffusion_models/ideogram_4.6_int8_convrot.safetensors",
                "kind": "file", "dest": "comfy_models/diffusion_models", "engine": "ideogram", "gated": True,
                "title": "Ideogram 4.6 — модель (фото, надписи, правка)",
                "page": "https://huggingface.co/" + IDEOGRAM_REPO, "license": "Ideogram Community License (нужен токен HF)"},
    "ideo_vae": {"src": "hf", "repo": IDEOGRAM_REPO, "path": "vae/flux2-vae.safetensors",
                 "kind": "file", "dest": "comfy_models/vae", "engine": "ideogram", "gated": True,
                 "title": "Ideogram 4.6 — VAE",
                 "page": "https://huggingface.co/" + IDEOGRAM_REPO, "license": "Ideogram Community License (нужен токен HF)"},
    "ideo_magic": {"src": "hf", "repo": IDEOGRAM_REPO, "path": "loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors",
                   "kind": "file", "dest": "comfy_models/loras", "engine": "ideogram", "gated": True,
                   "title": "Ideogram 4.6 — LoRA «magic prompt» (обязательна для её графа)",
                   "page": "https://huggingface.co/" + IDEOGRAM_REPO, "license": "Ideogram Community License (нужен токен HF)"},
    "te_qwen3vl": {"src": "hf", "repo": "Comfy-Org/Qwen-Image-2.1", "path": "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
                   "kind": "file", "dest": "comfy_models/text_encoders", "engine": "*",
                   "title": "Qwen3-VL-8B — понимание текста (Ideogram и Qwen Image)",
                   "page": "https://huggingface.co/Comfy-Org/Qwen-Image-2.1", "license": "Qwen Research License (некоммерческая)"},
    "qwen_dm": {"src": "hf", "repo": "Comfy-Org/Qwen-Image-2.1", "path": "diffusion_models/qwen_image_2.1_int8_convrot.safetensors",
                "kind": "file", "dest": "comfy_models/diffusion_models", "engine": "qwen",
                "title": "Qwen Image 2.1 — модель (фото и иллюстрации)",
                "page": "https://huggingface.co/Comfy-Org/Qwen-Image-2.1", "license": "Qwen Research License (некоммерческая)"},
    "qwen_vae": {"src": "hf", "repo": "Comfy-Org/Qwen-Image-2.1", "path": "vae/qwen_image_2.1_vae_bf16.safetensors",
                 "kind": "file", "dest": "comfy_models/vae", "engine": "qwen",
                 "title": "Qwen Image 2.1 — VAE",
                 "page": "https://huggingface.co/Comfy-Org/Qwen-Image-2.1", "license": "Qwen Research License (некоммерческая)"},

    # --- модели видео (Wan 2.2, рецепт из vendor/make_video.py)
    "wan_high": {"src": "hf", "repo": "QuantStack/Wan2.2-I2V-A14B-GGUF", "path": "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf",
                 "kind": "file", "dest": "comfy_models/diffusion_models", "title": "Wan 2.2 — модель движения (HighNoise)",
                 "page": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF", "license": "Apache-2.0"},
    "wan_low": {"src": "hf", "repo": "QuantStack/Wan2.2-I2V-A14B-GGUF", "path": "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf",
                "kind": "file", "dest": "comfy_models/diffusion_models", "title": "Wan 2.2 — модель деталей (LowNoise)",
                "page": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF", "license": "Apache-2.0"},
    "wan_te": {"src": "hf", "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged", "path": "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
               "kind": "file", "dest": "comfy_models/text_encoders", "title": "Wan — понимание текста (umt5)",
               "page": "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged", "license": "Apache-2.0"},
    "wan_vae": {"src": "hf", "repo": "Kijai/WanVideo_comfy", "path": "Wan2_1_VAE_bf16.safetensors",
                "save_as": "wan_2.1_vae_bf16.safetensors",
                "kind": "file", "dest": "comfy_models/vae", "title": "Wan — VAE",
                "page": "https://huggingface.co/Kijai/WanVideo_comfy", "license": "Apache-2.0"},
    "wan_lora_high": {"src": "hf", "repo": "luoruikun/Wan2.2-I2V_DR34ML4Y-LoRA", "path": "DR34ML4Y_I2V_14B_HIGH_V2.safetensors",
                      "kind": "file", "dest": "comfy_models/loras", "title": "Wan — LoRA движения (HighNoise)",
                      "page": "https://huggingface.co/luoruikun/Wan2.2-I2V_DR34ML4Y-LoRA", "license": "Civitai: DR34ML4Y (DeepDream)"},
    "wan_lora_low": {"src": "hf", "repo": "luoruikun/Wan2.2-I2V_DR34ML4Y-LoRA", "path": "DR34ML4Y_I2V_14B_LOW_V2.safetensors",
                     "kind": "file", "dest": "comfy_models/loras", "title": "Wan — LoRA движения (LowNoise)",
                     "page": "https://huggingface.co/luoruikun/Wan2.2-I2V_DR34ML4Y-LoRA", "license": "Civitai: DR34ML4Y (DeepDream)"},

    # --- остальные языковые модели (GGUF; все архитектуры поддерживаются сборкой llama.cpp из каталога)
    "llm_qwen4_35b": {"src": "hf", "repo": "dealignai/Qwen4-35B-A3B-UNCENSORED-GGUF", "path": "Qwen4-35B-A3B-Q4_K_M.gguf",
                      "kind": "file", "dest": "llm", "title": "Qwen4-35B-A3B без цензуры — Q4_K_M",
                      "page": "https://huggingface.co/Qwen/Qwen4-35B-A3B", "license": "Apache-2.0 (Qwen4-35B-A3B); сборка без цензуры — dealignai, DealignAI Community License v0.3"},
    "llm_qwen4_35b_iq3_p1": {"src": "hf", "repo": "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF",
                             "path": "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf",
                             "kind": "file", "dest": "llm", "title": "Qwen4-35B-A3B без цензуры — IQ3_S (часть 1 из 2)",
                             "page": "https://huggingface.co/Qwen/Qwen4-35B-A3B", "license": "Apache-2.0 (Qwen4-35B-A3B); сборка без цензуры — AtomicChat"},
    "llm_qwen4_35b_iq3_p2": {"src": "hf", "repo": "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF",
                             "path": "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00002-of-00002.gguf",
                             "kind": "file", "dest": "llm", "title": "Qwen4-35B-A3B без цензуры — IQ3_S (часть 2 из 2)",
                             "page": "https://huggingface.co/Qwen/Qwen4-35B-A3B", "license": "Apache-2.0 (Qwen4-35B-A3B); сборка без цензуры — AtomicChat"},
    "llm_minicpm5_15b": {"src": "hf", "repo": "openbmb/MiniCPM5-15B-A2.5B-GGUF", "path": "MiniCPM5-15B-A2.5B-Q4_K_M.gguf",
                         "kind": "file", "dest": "llm", "title": "MiniCPM5-15B-A2.5B — Q4_K_M",
                         "page": "https://huggingface.co/openbmb/MiniCPM5-15B-A2.5B", "license": "Apache-2.0"},
    "llm_inkling2_mini": {"src": "hf", "repo": "AtomicChat/Inkling-2-Mini-Uncensored-GGUF", "path": "Inkling-2-Mini-Uncensored-AD-IQ4_XS.gguf",
                          "kind": "file", "dest": "llm", "title": "Inkling-2-Mini без цензуры — IQ4_XS",
                          "page": "https://huggingface.co/thinkingmachines/Inkling-2-Mini", "license": "Apache-2.0 (Inkling-2-Mini; GGUF без цензуры — AtomicChat)"},
    "llm_gemma4_26b": {"src": "hf", "repo": "unsloth/gemma-4-26B-A4B-it-GGUF", "path": "gemma-4-26B-A4B-it-UD-Q4_K_M.gguf",
                       "kind": "file", "dest": "llm", "title": "Gemma 4 26B-A4B it — UD-Q4_K_M",
                       "page": "https://huggingface.co/google/gemma-4-26B-A4B-it", "license": "Apache-2.0 + условия использования Gemma 4 (Google); GGUF — unsloth"},
    "llm_gemma4_31b": {"src": "hf", "repo": "unsloth/gemma-4-31B-it-GGUF", "path": "gemma-4-31B-it-Q4_K_M.gguf",
                       "kind": "file", "dest": "llm", "title": "Gemma 4 31B it — Q4_K_M",
                       "page": "https://huggingface.co/google/gemma-4-31B-it", "license": "Apache-2.0 + условия использования Gemma 4 (Google); GGUF — unsloth"},
    "llm_gemma4_12b": {"src": "hf", "repo": "unsloth/gemma-4-12b-it-GGUF", "path": "gemma-4-12b-it-Q4_K_M.gguf",
                       "kind": "file", "dest": "llm", "title": "Gemma 4 12B it — Q4_K_M",
                       "page": "https://huggingface.co/google/gemma-4-12B-it", "license": "Apache-2.0 + условия использования Gemma 4 (Google); GGUF — unsloth"},
    "llm_gemma4_e4b": {"src": "hf", "repo": "unsloth/gemma-4-E4B-it-GGUF", "path": "gemma-4-E4B-it-Q4_K_M.gguf",
                       "kind": "file", "dest": "llm", "title": "Gemma 4 E4B it — Q4_K_M",
                       "page": "https://huggingface.co/google/gemma-4-E4B-it", "license": "Apache-2.0 + условия использования Gemma 4 (Google); GGUF — unsloth"},
    "llm_gemma4_e2b": {"src": "hf", "repo": "unsloth/gemma-4-E2B-it-GGUF", "path": "gemma-4-E2B-it-Q4_K_M.gguf",
                       "kind": "file", "dest": "llm", "title": "Gemma 4 E2B it — Q4_K_M",
                       "page": "https://huggingface.co/google/gemma-4-E2B-it", "license": "Apache-2.0 + условия использования Gemma 4 (Google); GGUF — unsloth"},
    "llm_nemotron_e4b": {"src": "hf", "repo": "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB", "path": "Nemotron-3.5-Bolt-E4B-Q4_K_M.gguf",
                         "kind": "file", "dest": "llm", "title": "Nemotron-3.5-Bolt-E4B — Q4_K_M",
                         "page": "https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB", "license": "OpenMDW-1.1 (NVIDIA); базовая Gemma 4 — Apache-2.0"},
    "llm_nemotron_e2b": {"src": "hf", "repo": "nvidia/NVIDIA-Nemotron-3.5-Bolt-E2B-2GB", "path": "Nemotron-3.5-Bolt-E2B-Q4_K_M.gguf",
                         "kind": "file", "dest": "llm", "title": "Nemotron-3.5-Bolt-E2B — Q4_K_M",
                         "page": "https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E2B-2GB", "license": "OpenMDW-1.1 (NVIDIA); базовая Gemma 4 — Apache-2.0"},
    "llm_lfm3_17b": {"src": "hf", "repo": "AtomicChat/LFM3-1.7B-Uncensored-GGUF", "path": "LFM3-1.7B-Uncensored-AD-Q4_K_M.gguf",
                     "kind": "file", "dest": "llm", "title": "LFM3-1.7B без цензуры — Q4_K_M",
                     "page": "https://huggingface.co/LiquidAI/LFM3-1.7B", "license": "LFM Open License v1.0 (Liquid AI); сборка без цензуры — AtomicChat"},
    "llm_nanbeige_3b": {"src": "hf", "repo": "Nanbeige/Nanbeige4.3-3B-GGUF", "path": "Nanbeige4.3-3B-Q4_K_M.gguf",
                        "kind": "file", "dest": "llm", "title": "Nanbeige4.3-3B — Q4_K_M",
                        "page": "https://huggingface.co/Nanbeige/Nanbeige4.3-3B", "license": "Apache-2.0"},

    # --- ещё модели картинок
    "ckpt_sdxl_base": {"src": "hf", "repo": "stabilityai/stable-diffusion-xl-base-1.0", "path": "sd_xl_base_1.0.safetensors",
                       "kind": "file", "dest": "comfy_models/checkpoints", "engine": "sdxl",
                       "title": "SDXL 1.0 base — универсальная",
                       "page": "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0", "license": "CreativeML Open RAIL++-M"},
    "ckpt_juggernaut": {"src": "hf", "repo": "RunDiffusion/Juggernaut-XL-v9", "path": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
                        "kind": "file", "dest": "comfy_models/checkpoints", "engine": "juggernaut",
                        "title": "Juggernaut XL v9 — фотореализм (SDXL)",
                        "page": "https://huggingface.co/RunDiffusion/Juggernaut-XL-v9", "license": "CreativeML Open RAIL-M"},
    "flux_schnell_fp8": {"src": "hf", "repo": "Comfy-Org/flux1-schnell", "path": "flux1-schnell-fp8.safetensors",
                         "kind": "file", "dest": "comfy_models/checkpoints", "engine": "flux_schnell",
                         "title": "FLUX.1 schnell fp8 — всё в одном файле (модель + энкодеры + VAE)",
                         "page": "https://huggingface.co/black-forest-labs/FLUX.1-schnell", "license": "Apache-2.0 (Black Forest Labs); сборка для ComfyUI — Comfy-Org"},
    "flux_dev_fp8": {"src": "hf", "repo": "Comfy-Org/flux1-dev", "path": "flux1-dev-fp8.safetensors",
                     "kind": "file", "dest": "comfy_models/checkpoints", "engine": "flux_dev",
                     "title": "FLUX.1 dev fp8 — всё в одном файле (модель + энкодеры + VAE)",
                     "page": "https://huggingface.co/black-forest-labs/FLUX.1-dev", "license": "FLUX.1-dev Non-Commercial License (Black Forest Labs); сборка для ComfyUI — Comfy-Org"},
}

# Идентификаторы движков картинок в klod/gen.py (ENGINES) -> какие файлы нужны
ENGINE_ITEMS = {
    "animagine": ["ckpt_animagine"],
    "noobai": ["ckpt_noobai"],
    "ideogram": ["ideo_dm", "ideo_vae", "ideo_magic", "te_qwen3vl"],
    "qwen": ["qwen_dm", "qwen_vae", "te_qwen3vl"],
    "sdxl": ["ckpt_sdxl_base"],
    "juggernaut": ["ckpt_juggernaut"],
    "flux_schnell": ["flux_schnell_fp8"],
    "flux_dev": ["flux_dev_fp8"],
}
ENGINE_META = [   # порядок во вкладке «Картинки» — как в klod/gen.py
    {"id": "animagine", "name": "Animagine XL 4.0", "style": "Аниме",
     "desc": "Японские иллюстрации и аниме-персонажи", "vram_min": 6, "vram_rec": 8},
    {"id": "noobai", "name": "NoobAI-XL v1.1", "style": "Аниме",
     "desc": "Аниме и арт в разных стилях, фан-арт", "vram_min": 6, "vram_rec": 8},
    {"id": "ideogram", "name": "Ideogram 4.6", "style": "Фото",
     "desc": "Фотографичные картинки, надписи без ошибок, правка фото по описанию. Нужен токен Hugging Face",
     "vram_min": 8, "vram_rec": 12, "ram_min": 32, "gated": True},
    {"id": "qwen", "name": "Qwen Image 2.1", "style": "Фото",
     "desc": "Реалистичные картинки и иллюстрации, хорошо держит детали", "vram_min": 8, "vram_rec": 12, "ram_min": 32},
]

_DATA = None


def data():
    """catalog.json: {generated, items: {id: {url, size, sha256}}, alt: {id: [{url, size, sha256}]}}."""
    global _DATA
    if _DATA is None:
        with open(os.path.join(HERE, "catalog.json"), encoding="utf-8") as f:
            _DATA = json.load(f)
    return _DATA


def item(iid):
    """Спецификация + живые данные (url, size, sha256, alt)."""
    spec = dict(SPECS[iid])
    live = data()["items"].get(iid, {})
    spec["id"] = iid
    spec["url"] = live.get("url", "")
    spec["size"] = live.get("size") or 0
    spec["sha256"] = live.get("sha256") or ""
    spec["alt"] = data().get("alt", {}).get(iid, [])
    return spec


def urls(it):
    """Все источники файла: основной + запасные зеркала."""
    out = [{"url": it["url"], "size": it.get("size") or 0, "sha256": it.get("sha256") or ""}]
    out += [dict(a) for a in it.get("alt", [])]
    return out


def gb(nbytes):
    return nbytes / 1024.0 ** 3


def hf_url(repo, path, endpoint=None):
    ep = (endpoint or "https://huggingface.co").rstrip("/")
    import urllib.parse
    return "%s/%s/resolve/main/%s" % (ep, repo, urllib.parse.quote(path))


def gh_url(repo, tag, asset):
    return "https://github.com/%s/releases/download/%s/%s" % (repo, tag, asset)


def ghzip_url(repo, ref):
    return "https://codeload.github.com/%s/zip/%s" % (repo, ref)
