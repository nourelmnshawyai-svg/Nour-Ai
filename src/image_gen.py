import os
import json
import base64
import urllib.parse
import requests
from pathlib import Path

def generate_with_gemini(prompt: str, output_path: Path, api_key: str) -> bool:
    if not api_key:
        return False
    url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={api_key}"
    payload = {
        "instances": [{"prompt": prompt}],
        "parameters": {"sampleCount": 1, "aspectRatio": "9:16"}
    }
    try:
        resp = requests.post(url, json=payload, timeout=45)
        if resp.status_code == 200:
            b64_img = resp.json()["predictions"][0]["bytesBase64Encoded"]
            output_path.write_bytes(base64.b64decode(b64_img))
            print(f"[Gemini] Generated: {output_path.name}")
            return True
    except Exception as e:
        print(f"[Gemini Error] {e}")
    return False

def generate_with_pollinations(prompt: str, output_path: Path, seed: int = 42) -> bool:
    encoded_prompt = urllib.parse.quote(prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1080&height=1920&nologo=true&seed={seed}"
    try:
        resp = requests.get(url, timeout=60)
        if resp.status_code == 200 and len(resp.content) > 5000:
            output_path.write_bytes(resp.content)
            print(f"[Pollinations Fallback] Generated: {output_path.name}")
            return True
    except Exception as e:
        print(f"[Pollinations Error] {e}")
    return False

def run_smart_generation(prompt: str, out_file: Path, provider: str, gemini_key: str, seed: int) -> bool:
    if provider == "gemini":
        if generate_with_gemini(prompt, out_file, gemini_key):
            return True
        print("Falling back to Pollinations...")
        return generate_with_pollinations(prompt, out_file, seed)
    else:
        if generate_with_pollinations(prompt, out_file, seed):
            return True
        return generate_with_gemini(prompt, out_file, gemini_key)

def prepare_campaign_images(
    assets_dir: str,
    campaign_type: str,
    presets_path: str = "config/config/presets.json",
    source_mode: str = "uploaded_only",
    custom_prompt: str = "",
    provider: str = "gemini"
) -> list:
    assets_path = Path(assets_dir)
    assets_path.mkdir(parents=True, exist_ok=True)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    valid_exts = {".jpg", ".jpeg", ".png", ".webp"}
    existing_images = sorted([
        p for p in assets_path.iterdir()
        if p.suffix.lower() in valid_exts and not p.name.startswith(("logo", "outro", "gen_"))
    ])

    if source_mode == "uploaded_only":
        return [str(p) for p in existing_images]

    generated_files = []

    if source_mode == "add_custom_shot":
        if custom_prompt.strip():
            custom_list = [p.strip() for p in custom_prompt.split("|") if p.strip()]
            for i, p_text in enumerate(custom_list):
                out_file = assets_path / f"gen_custom_{i+1:02d}.jpg"
                full_prompt = f"{p_text}, photorealistic, vertical 9:16 composition, no text"
                if run_smart_generation(full_prompt, out_file, provider, gemini_key, seed=200 + i):
                    generated_files.append(out_file)
        return [str(p) for p in existing_images] + [str(p) for p in generated_files]

    with open(presets_path, "r", encoding="utf-8") as f:
        presets = json.load(f)
    preset = presets.get(campaign_type, presets["real_estate_shops"])
    target_count = preset.get("target_image_count", 5)
    prompts = preset.get("image_prompts", [])

    if source_mode == "generate_all":
        existing_images = []

    needed = max(0, target_count - len(existing_images))
    for i in range(needed):
        prompt = custom_prompt.strip() if (custom_prompt.strip() and i == 0) else prompts[i % len(prompts)]
        out_file = assets_path / f"gen_scene_{i+1:02d}.jpg"
        if run_smart_generation(prompt, out_file, provider, gemini_key, seed=100 + i):
            generated_files.append(out_file)

    return [str(p) for p in existing_images] + [str(p) for p in generated_files]
