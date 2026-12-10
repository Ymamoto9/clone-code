# -*- coding: utf-8 -*-
"""
ФИНАЛЬНЫЙ КОНВЕЙЕР Wan 2.2 i2v (обкатан 2026-11-10, кейс «Макима»)
Запуск:  python make_video.py <стартовый_кадр.png> [имя_ролика]
Требует рядом: промпт_движение.txt (короткий промпт ТОЛЬКО движения)
Все проверенные настройки зашиты — НЕ МЕНЯТЬ без QC-теста.
"""
import json, os, sys, shutil, time, glob, urllib.request

# ====== ПРОВЕРЕННЫЕ НАСТРОЙКИ (зафиксированы послеQC-цикла 12.11.10) ======
W, H      = 560, 720     # аспект 0.778 как у референса
LENGTH    = 49           # 49 кадров = 3 сек. Дольше = движение разгоняется и шумит
STEPS     = 12           # split 3/9. 8 шагов = зернисто, 20 шагов = месиво (НЕ ИСПОЛЬЗОВАТЬ)
SPLIT     = 3            # high 0-3, low 3-12
CFG       = 1.0          # lightning
SHIFT     = 5.0          # ModelSamplingSD3 (ОБЯЗАТЕЛЬНО, без неё месиво)
FPS       = 16           # финал в 16 fps. НЕ интерполировать (minterpolate/RIFE жуёт картинку)
LORA_MAIN = "DR34ML4Y_I2V_14B_{HD}_V2.safetensors"  # HD = HIGH / LOW, strength 0.7
LORA_MAIN_STRENGTH = 0.7
LORA_SPEED_HIGH = "wan2.2_i2v_lightning_4step_high.safetensors"   # опционально (ускорение)
LORA_SPEED_LOW  = "wan2.2_i2v_lightning_4step_low.safetensors"
# НЕ ИСПОЛЬЗОВАТЬ: RIFE (сломан), minterpolate (жуёт), 20 шагов (месиво), 8 шагов (зернисто)
# =========================================================================

# Адрес и папка ComfyUI приходят от агента через окружение (KLOD_COMFY_URL / KLOD_COMFY_DIR
# из config.json), поэтому конвейер работает на любой машине. При запуске руками —
# положи рядом файл comfy_dir.txt с путём к папке portable или задай переменные сам.
HERE = os.path.dirname(os.path.abspath(__file__))
COMFY = os.environ.get("KLOD_COMFY_URL") or "http://127.0.0.1:8188"
def read_text(p, default):
    if os.path.exists(p):
        for enc in ("utf-8-sig", "utf-8", "cp1251"):
            try: return open(p, encoding=enc).read().strip()
            except Exception: pass
    return default

_cfg_file = os.path.join(HERE, "comfy_dir.txt")
COMFY_DIR = (os.environ.get("KLOD_COMFY_DIR")
             or (read_text(_cfg_file, "") if os.path.exists(_cfg_file) else ""))

INPUT_DIR = os.path.join(COMFY_DIR, "ComfyUI", "input")
O_DIR = os.path.join(COMFY_DIR, "ComfyUI", "output", "video")

POS = read_text(os.path.join(HERE, "промпт_движение.txt"), "")
NEG = ("色调艳丽，过曝，细节模糊不清，字幕，最差质量，低质量，丑陋，多余的手指，肢体不良，变形，抖动，闪烁，"
       "加速运动，肢体穿透，disappearing penis, deformed genitals, mutated penis, fused penis, morphing, "
       "accelerating motion, static frame, censored, mosaic censoring, bar censor, blurred genitals")

if len(sys.argv) < 2:
    print("Использование: python make_video.py <стартовый_кадр.png> [имя]")
    sys.exit(1)
src = sys.argv[1]
tag = sys.argv[2] if len(sys.argv) > 2 else str(int(time.time()))
if not os.path.exists(src):
    print("НЕТ ФАЙЛА:", src); sys.exit(1)
if not POS:
    print("НЕТ ПРОМПТА: создай промпт_движение.txt (коротко, только движение!)"); sys.exit(1)

# Проверка аспекта (должен быть 0.778 = как референс)
from PIL import Image
im = Image.open(src)
aspect = im.width / im.height
print(f"Кадр: {im.width}x{im.height} aspect={aspect:.3f} (нужно ~0.778)")
if abs(aspect - 0.778) > 0.05:
    print("ВНИМАНИЕ: аспект кадра не совпадает с референсом! Кадр будет искажён.")
img_name = "pipe_%s.png" % tag
shutil.copy2(src, os.path.join(INPUT_DIR, img_name))

g = {
 "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"}},
 "2": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf"}},
 "3": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0],
        "lora_name": LORA_MAIN.format(HD="HIGH"), "strength_model": LORA_MAIN_STRENGTH}},
 "4": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["2", 0],
        "lora_name": LORA_MAIN.format(HD="LOW"), "strength_model": LORA_MAIN_STRENGTH}},
 "20": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": SHIFT}},
 "21": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["4", 0], "shift": SHIFT}},
 "7": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "type": "wan", "device": "default"}},
 "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["7", 0], "text": POS}},
 "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["7", 0], "text": NEG}},
 "10": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae_bf16.safetensors"}},
 "11": {"class_type": "LoadImage", "inputs": {"image": img_name}},
 "12": {"class_type": "WanImageToVideo", "inputs": {"positive": ["8", 0], "negative": ["9", 0], "vae": ["10", 0],
        "width": W, "height": H, "length": LENGTH, "batch_size": 1, "start_image": ["11", 0]}},
 "40": {"class_type": "WanLightx2vSchedulerBasic", "inputs": {"steps": STEPS, "sigma_max": 1.0,
        "sigma_min": 0.0, "shift": SHIFT}},
 "13": {"class_type": "KSamplerAdvancedPartialSigmas", "inputs": {"model": ["20", 0], "positive": ["12", 0],
        "negative": ["9", 0], "latent_image": ["12", 2], "sampler_name": "euler", "sigmas": ["40", 0],
        "cfg": CFG, "steps": SPLIT, "add_noise": True, "noise_seed": 555}},
 "14": {"class_type": "KSamplerAdvancedPartialSigmas", "inputs": {"model": ["21", 0], "positive": ["12", 0],
        "negative": ["9", 0], "latent_image": ["13", 0], "sampler_name": "euler", "sigmas": ["13", 2],
        "cfg": CFG, "steps": STEPS - SPLIT, "add_noise": False, "noise_seed": 0}},
 "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["10", 0]}},
 "17": {"class_type": "CreateVideo", "inputs": {"images": ["15", 0], "fps": float(FPS), "codec": "none"}},
 "18": {"class_type": "SaveVideo", "inputs": {"video": ["17", 0], "filename_prefix": f"video/pipe_{tag}",
        "format": "auto"}}
}
req = urllib.request.Request(COMFY + "/prompt",
    data=json.dumps({"prompt": g}).encode(), headers={"Content-Type": "application/json"})
try:
    pid = json.loads(urllib.request.urlopen(req, timeout=30).read()).get("prompt_id")
    print("ПРИНЯТО:", pid)
except Exception as e:
    print("ComfyUI не отвечает. Запусти ComfyUI.bat. Детали:", e); sys.exit(1)

t0 = time.time()
while True:
    time.sleep(30)
    m, s = divmod(int(time.time() - t0), 60)
    try:
        h = json.loads(urllib.request.urlopen(COMFY + "/history/" + pid, timeout=15).read())
    except Exception:
        h = {}
    if pid in h:
        st = h[pid].get("status", {})
        print(f"\nГОТОВО за {m:02d}:{s:02d}, status={st.get('status_str','?')}")
        for node, val in h[pid].get("outputs", {}).items():
            for im_ in val.get("images", []):
                print("ФАЙЛ:", os.path.join(O_DIR, im_["subfolder"], im_["filename"]))
        break
    print(f"  [{m:02d}:{s:02d}] рендер идёт...", flush=True)
