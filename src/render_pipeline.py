import os
import json
import argparse
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1080, 1920
FPS = 30
FONT_PATH = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"

def get_font(size: int):
    if os.path.exists(FONT_PATH):
        return ImageFont.truetype(FONT_PATH, size)
    return ImageFont.load_default()

def format_arabic(text: str) -> str:
    """تشكيل وربط الحروف العربية للرسم الصحيح على الصور"""
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text))
    except ImportError:
        return text

def create_intro_frame(project_name: str, badge_text: str, intro_preset: str, out_path: Path):
    """إنشاء إطار الافتتاحية (دبوس خريطة / مفتاح / عد تنازلي)"""
    img = Image.new("RGB", (W, H), (18, 22, 28))
    draw = ImageDraw.Draw(img)

    # إطار ذهبي أنيق
    draw.rectangle([45, 45, W - 45, H - 45], outline=(212, 175, 55), width=4)

    badge_map = {
        "map_pin_intro": "📍 موقع استثماري مميز",
        "key_charm": "🔑 استلم وحدتك الآن",
        "countdown_321": "⏳ فرصة لفترة محدودة"
    }
    raw_badge = badge_text.strip() if badge_text.strip() else badge_map.get(intro_preset, "✨ عرض خاص")
    badge = format_arabic(raw_badge)
    title = format_arabic(project_name)

    draw.text((W // 2, H // 2 - 120), badge, fill=(212, 175, 55), font=get_font(50), anchor="mm")
    draw.text((W // 2, H // 2 + 20), title, fill=(255, 255, 255), font=get_font(76), anchor="mm")
    img.save(out_path)

def create_outro_frame(project_name: str, contacts: list, logo_path: Path, out_path: Path):
    """إنشاء كارت الختام الـ 3 ثواني ببيانات التواصل"""
    img = Image.new("RGB", (W, H), (14, 17, 22))
    draw = ImageDraw.Draw(img)

    # إطار ذهبي
    draw.rectangle([40, 40, W - 40, H - 40], outline=(212, 175, 55), width=5)

    # دائرة اللوجو في المنتصف العلوي
    cx, cy, r = W // 2, 520, 170
    draw.ellipse([cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8], outline=(212, 175, 55), width=6)

    if logo_path.exists():
        logo = Image.open(logo_path).convert("RGBA").resize((r * 2, r * 2))
        mask = Image.new("L", (r * 2, r * 2), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, r * 2, r * 2], fill=255)
        img.paste(logo, (cx - r, cy - r), mask)
    else:
        draw.text((cx, cy), format_arabic(project_name[:12]), fill=(212, 175, 55), font=get_font(44), anchor="mm")

    # عنوان التواصل
    cta = format_arabic("للحجز والاستفسار تواصل معنا الآن")
    draw.text((W // 2, 820), cta, fill=(255, 255, 255), font=get_font(54), anchor="mm")

    # رسم بطاقات التواصل الديناميكية
    y_pos = 960
    icons = {"whatsapp": "WhatsApp:", "facebook": "Facebook:", "tiktok": "TikTok:", "web": "Web:"}
    for c in contacts:
        ctype = c.get("type", "").lower()
        val = c.get("value", "")
        if len(val) > 34 and ctype == "facebook":
            val = "fb.com/TheFarmOfficial"
        label = f"{icons.get(ctype, '')} {val}"

        draw.rounded_rectangle([120, y_pos - 45, W - 120, y_pos + 45], radius=22, fill=(28, 34, 44), outline=(212, 175, 55), width=2)
        draw.text((W // 2, y_pos), label, fill=(240, 240, 240), font=get_font(40), anchor="mm")
        y_pos += 130

    img.save(out_path)

def fit_vertical_canvas(src_path: Path, dst_path: Path):
    """ضبط أي صورة (طولية أو عرضية) داخل مقاس 1080x1920 مع خلفية ضبابية أنيقة"""
    im = Image.open(src_path).convert("RGB")
    bg = im.resize((W, H)).filter(ImageFilter.GaussianBlur(28))

    im.thumbnail((W - 60, H - 300), Image.Resampling.LANCZOS)
    x = (W - im.width) // 2
    y = (H - im.height) // 2
    bg.paste(im, (x, y))
    bg.save(dst_path)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job_id", default="the_farm")
    parser.add_argument("--project", required=True)
    parser.add_argument("--badge", default="")
    parser.add_argument("--campaign", default="real_estate_shops")
    parser.add_argument("--contacts", default="[]")
    args = parser.parse_args()

    contacts = json.loads(args.contacts)
    with open("config/config/presets.json", "r", encoding="utf-8") as f:
        presets = json.load(f)
    preset = presets.get(args.campaign, presets["real_estate_shops"])

    assets_dir = Path(f"ad_media/{args.job_id}")
    assets_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path("build_tmp")
    out_dir = Path("output")
    work_dir.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)

    valid_exts = {".jpg", ".jpeg", ".png", ".webp"}
    raw_imgs = sorted([
        p for p in assets_dir.iterdir()
        if p.suffix.lower() in valid_exts and not p.name.startswith("logo")
    ])

    clips = []

    # أ) مشهد الافتتاحية (2.5 ثانية)
    intro_img = work_dir / "00_intro.jpg"
    intro_mp4 = work_dir / "00_intro.mp4"
    create_intro_frame(args.project, args.badge, preset["intro_preset"], intro_img)
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(intro_img),
        "-t", "2.5", "-vf", f"scale={W}:{H},format=yuv420p",
        "-c:v", "libx264", "-r", str(FPS), str(intro_mp4)
    ], check=True)
    clips.append(intro_mp4)

    # ب) مشاهد المشروع (3 ثواني لكل صورة مع حركة Zoom ناعمة)
    for idx, img_p in enumerate(raw_imgs, start=1):
        fitted = work_dir / f"scene_{idx:02d}.jpg"
        clip_mp4 = work_dir / f"scene_{idx:02d}.mp4"
        fit_vertical_canvas(img_p, fitted)
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", str(fitted),
            "-vf", f"zoompan=z='min(zoom+0.0012,1.12)':d={3*FPS}:s={W}x{H}:fps={FPS},format=yuv420p",
            "-t", "3", "-c:v", "libx264", str(clip_mp4)
        ], check=True)
        clips.append(clip_mp4)

    # ج) كارت الختام الـ 3 ثواني
    outro_img = work_dir / "99_outro.jpg"
    outro_mp4 = work_dir / "99_outro.mp4"
    logo_file = assets_dir / "logo.png"
    create_outro_frame(args.project, contacts, logo_file, outro_img)
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(outro_img),
        "-t", "3", "-vf", f"scale={W}:{H},format=yuv420p",
        "-c:v", "libx264", "-r", str(FPS), str(outro_mp4)
    ], check=True)
    clips.append(outro_mp4)

    # 2. دمج كل المقاطع في الفيديو النهائي
    concat_file = work_dir / "concat.txt"
    concat_file.write_text("\n".join([f"file '{c.resolve()}'" for c in clips]), encoding="utf-8")

    final_video = out_dir / "final_ad.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c", "copy", str(final_video)
    ], check=True)
    print(f"✅ Done! Video saved to {final_video}")

if __name__ == "__main__":
    main()
