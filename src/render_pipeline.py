import os
import re
import sys
import json
import math
import base64
import argparse
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

def _ensure_arabic_libs():
    try:
        import arabic_reshaper  # noqa: F401
        import bidi.algorithm  # noqa: F401
    except ImportError:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "arabic-reshaper", "python-bidi"],
            check=False,
        )

_ensure_arabic_libs()

W, H = 1080, 1920
FPS = 30

AR_FONT_PATH = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"
EN_FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

OFFICIAL_WHATSAPP = "01125224244"
BRAND_LABEL = "نيوورلد للاستثمار العقاري"

VOICE_PROFILES = {
    "male_deep_promo": {"gender": "male", "tone": "natural", "style": "promo", "edge_voice": "ar-EG-ShakirNeural", "rate": "+2%", "pitch": "+0Hz"},
    "male_news_sharp": {"gender": "male", "tone": "sharp", "style": "promo", "edge_voice": "ar-EG-ShakirNeural", "rate": "+5%", "pitch": "+2Hz"},
    "female_soft_promo": {"gender": "female", "tone": "natural", "style": "promo", "edge_voice": "ar-EG-SalmaNeural", "rate": "+2%", "pitch": "+0Hz"},
    "female_news_clear": {"gender": "female", "tone": "clear", "style": "promo", "edge_voice": "ar-EG-SalmaNeural", "rate": "+5%", "pitch": "+2Hz"},
}

def get_fonts(size: int):
    ar_font = ImageFont.truetype(AR_FONT_PATH, size) if os.path.exists(AR_FONT_PATH) else ImageFont.load_default()
    en_font = ImageFont.truetype(EN_FONT_PATH, size) if os.path.exists(EN_FONT_PATH) else ImageFont.load_default()
    return ar_font, en_font

def _is_arabic_char(ch: str) -> bool:
    return bool(re.match(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]', ch))

def _is_arabic_text(text: str) -> bool:
    return bool(re.search(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]', text))

def _shape_arabic_segment(seg: str) -> str:
    if not _is_arabic_text(seg):
        return seg
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        reshaped = arabic_reshaper.reshape(seg)
        return get_display(reshaped)
    except Exception:
        return seg

def _split_script_runs(line: str) -> list:
    visual_line = _shape_arabic_segment(line) if _is_arabic_text(line) else line
    runs = []
    cur = ""
    cur_is_ar = None
    for ch in visual_line:
        if ch.isspace():
            cur += ch
            continue
        ch_ar = _is_arabic_char(ch)
        if cur_is_ar is None:
            cur_is_ar = ch_ar
            cur = ch
        elif ch_ar == cur_is_ar:
            cur += ch
        else:
            runs.append((cur, cur_is_ar))
            cur = ch
            cur_is_ar = ch_ar
    if cur:
        runs.append((cur, bool(cur_is_ar)))
    return runs

def clean_n8n_script_and_brand(text: str, phone: str = OFFICIAL_WHATSAPP) -> str:
    if not text:
        return text
    cleaned = text
    # حذف أوامر التوجيه الصوتية الإنجليزية التي يرسلها n8n داخل النص
    cleaned = re.sub(r'(?i)\bsay\s+in\s+egyptian\s+arabic[^:\n]*:\s*', '', cleaned)
    cleaned = re.sub(r'(?i)\b(energetic|friendly|warm|professional)\s+advertising\s+tone\s*:?\s*', '', cleaned)
    cleaned = re.sub(r'\[[^\]]+\]', '', cleaned)
    # إصلاح أخطاء الكتابة الشائعة واستبدال اسم الشركة والرقم الرسمي
    cleaned = re.sub(r'(\d+)\s*g\b', r'\1', cleaned)
    cleaned = cleaned.replace("فرصة للتسويق العقاري", BRAND_LABEL)
    cleaned = cleaned.replace("مراسلة فرصة لتسويق العقارات", BRAND_LABEL)
    for bad in ["01125222444", "+201125222444", "01125224244", "+201000000000", "201000000000", "01000000000"]:
        cleaned = cleaned.replace(bad, phone)
    return re.sub(r'\s+', ' ', cleaned).strip()

def sanitize_phone(text: str, phone: str = OFFICIAL_WHATSAPP) -> str:
    return clean_n8n_script_and_brand(text, phone)

def _measure_mixed_line(draw: ImageDraw.ImageDraw, line: str, ar_font, en_font) -> tuple:
    runs = _split_script_runs(line)
    total_w = 0
    max_h = 0
    measured = []
    for seg, is_ar in runs:
        fnt = ar_font if is_ar else en_font
        bbox = draw.textbbox((0, 0), seg, font=fnt)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        measured.append((seg, fnt, w, h))
        total_w += w
        if h > max_h:
            max_h = h
    return measured, total_w, max_h

def _wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font_size: int, scale: float, max_width: int = 880) -> list:
    ar_font, en_font = get_fonts(max(16, int(font_size * scale)))
    words = text.split()
    if not words:
        return []

    lines = []
    current = []
    for w in words:
        candidate = " ".join(current + [w])
        _, cand_w, _ = _measure_mixed_line(draw, candidate, ar_font, en_font)
        if cand_w <= max_width or not current:
            current.append(w)
        else:
            lines.append(" ".join(current))
            current = [w]
    if current:
        lines.append(" ".join(current))
    return lines

def draw_mixed_text(
    draw: ImageDraw.ImageDraw,
    center_xy: tuple,
    text: str,
    size: int,
    fill: tuple,
    scale: float = 1.0,
    max_width: int = 880,
    line_spacing: int = 16,
    stroke_fill: tuple = (0, 0, 0, 235),
    stroke_width: int = 3,
):
    eff_size = max(16, int(size * scale))
    ar_font, en_font = get_fonts(eff_size)
    lines = _wrap_text_lines(draw, text, size, scale, max_width=max_width)
    if not lines:
        return

    cx, cy = center_xy
    prepared_lines = []
    line_heights = []
    for line in lines:
        measured, total_w, max_h = _measure_mixed_line(draw, line, ar_font, en_font)
        h = max(eff_size, max_h)
        prepared_lines.append((measured, total_w, h))
        line_heights.append(h)

    total_h = sum(line_heights) + line_spacing * (len(lines) - 1)
    cur_y = cy - total_h // 2 + line_heights[0] // 2

    for i, (measured, total_w, h) in enumerate(prepared_lines):
        cur_x = cx - total_w // 2
        for seg, fnt, seg_w, _ in measured:
            draw.text(
                (cur_x + seg_w // 2, cur_y),
                seg,
                fill=fill,
                font=fnt,
                anchor="mm",
                stroke_width=stroke_width,
                stroke_fill=stroke_fill,
            )
            cur_x += seg_w
        if i + 1 < len(prepared_lines):
            cur_y += h // 2 + line_spacing + line_heights[i + 1] // 2

def get_audio_duration(path: Path) -> float:
    if not path.exists():
        return 0.0
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]).decode().strip()
    return float(out or 0.0)

def synthesize_voiceover(text: str, profile_key: str, out_mp3: Path, out_timings: Path):
    profile = VOICE_PROFILES.get(profile_key, VOICE_PROFILES["male_deep_promo"])
    clean_text = clean_n8n_script_and_brand(text)
    words = [w for w in clean_text.split() if w.strip()]
    generated = False

    try:
        import asyncio
        import edge_tts

        async def _run():
            communicate = edge_tts.Communicate(
                text=clean_text,
                voice=profile["edge_voice"],
                rate=profile["rate"],
                pitch=profile["pitch"],
            )
            word_events = []
            with open(out_mp3, "wb") as f:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        start = chunk["offset"] / 10_000_000.0
                        dur = chunk["duration"] / 10_000_000.0
                        word_events.append({"word": chunk["text"], "start": start, "end": start + dur})
            return word_events

        events = asyncio.run(_run())
        if out_mp3.exists() and out_mp3.stat().st_size > 1000:
            generated = True
            if not events and words:
                dur = max(2.0, get_audio_duration(out_mp3))
                step = dur / len(words)
                events = [{"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(words)]
            out_timings.write_text(json.dumps(events, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[TTS Fallback] {e}")

    if not generated:
        dur = max(2.5, len(words) * 0.42)
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-t", str(dur), "-q:a", "9", str(out_mp3)
        ], check=True)
        step = dur / max(1, len(words))
        events = [{"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(words)]
        out_timings.write_text(json.dumps(events, ensure_ascii=False), encoding="utf-8")

def find_project_images(job_id: str) -> list:
    valid_exts = {".jpg", ".jpeg", ".png", ".webp"}
    assets_dir = Path(f"ad_media/{job_id}")
    if assets_dir.exists() and assets_dir.is_dir():
        imgs = sorted([
            p for p in assets_dir.iterdir()
            if p.is_file() and p.suffix.lower() in valid_exts and not p.name.startswith("logo")
        ])
        if imgs:
            return imgs

    # في حالة عدم وجود صور في المجلد المطلوب، جلب أحدث مجلد صور مشروع متاح في ad_media
    media_root = Path("ad_media")
    if media_root.exists() and media_root.is_dir():
        subdirs = sorted([d for d in media_root.iterdir() if d.is_dir()], key=lambda d: d.name, reverse=True)
        for d in subdirs:
            imgs = sorted([
                p for p in d.iterdir()
                if p.is_file() and p.suffix.lower() in valid_exts and not p.name.startswith("logo")
            ])
            if imgs:
                return imgs
    return []

def generate_fallback_backgrounds(target_dir: Path, count: int = 4) -> list:
    target_dir.mkdir(parents=True, exist_ok=True)
    palettes = [
        ((14, 17, 22), (34, 48, 72)),
        ((20, 18, 14), (62, 46, 24)),
        ((14, 24, 22), (26, 62, 54)),
        ((18, 18, 24), (48, 44, 66)),
    ]
    paths = []
    for i in range(count):
        top_c, bot_c = palettes[i % len(palettes)]
        img = Image.new("RGB", (W, H), top_c)
        draw = ImageDraw.Draw(img)
        for y in range(H):
            ratio = y / max(1, H - 1)
            r = int(top_c[0] + (bot_c[0] - top_c[0]) * ratio)
            g = int(top_c[1] + (bot_c[1] - top_c[1]) * ratio)
            b = int(top_c[2] + (bot_c[2] - top_c[2]) * ratio)
            draw.line([(0, y), (W, y)], fill=(r, g, b))
        draw.rectangle([56, 56, W - 56, H - 56], outline=(212, 175, 55), width=4)
        out_p = target_dir / f"fallback_{i + 1:02d}.png"
        img.save(out_p, quality=92)
        paths.append(out_p)
    return paths

def prepare_vertical_canvas_with_blurred_bg(base_img: Path) -> Image.Image:
    im = Image.open(base_img).convert("RGB")
    im = im.crop((0, 0, im.width, int(im.height * 0.94)))
    target_ratio = W / H
    src_ratio = im.width / max(1, im.height)

    if abs(src_ratio - target_ratio) < 0.18:
        if src_ratio > target_ratio:
            new_w = int(im.height * target_ratio)
            left = (im.width - new_w) // 2
            im = im.crop((left, 0, left + new_w, im.height))
        else:
            new_h = int(im.width / target_ratio)
            top = (im.height - new_h) // 2
            im = im.crop((0, top, im.width, top + new_h))
        return im.resize((W, H), Image.Resampling.LANCZOS)

    bg = im.resize((W, H), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=28))
    dark_tint = Image.new("RGBA", (W, H), (10, 14, 20, 95))
    bg = Image.alpha_composite(bg.convert("RGBA"), dark_tint).convert("RGB")

    fg_w = W
    fg_h = int(W / max(0.1, src_ratio))
    if fg_h > int(H * 0.72):
        fg_h = int(H * 0.72)
        fg_w = int(fg_h * src_ratio)
    fg = im.resize((fg_w, fg_h), Image.Resampling.LANCZOS)
    px = (W - fg_w) // 2
    py = (H - fg_h) // 2 - 40
    bg.paste(fg, (px, max(180, py)))
    return bg

def pick_caption_color(phrase: str, alpha: int) -> tuple:
    if any(k in phrase for k in ["واتساب", "011", "تواصل", "احجز", "كلمنا", "ابعتلنا", "سجل"]):
        return (34, 197, 94, alpha)
    if any(ch.isdigit() for ch in phrase) or any(k in phrase for k in ["مقدم", "تقسيط", "سنين", "سنوات", "متر", "خصم", "سعر", "قسط", "ألف"]):
        return (250, 204, 21, alpha)
    return (255, 255, 255, alpha)

def build_kinetic_scene(base_img: Path, phrases: list, timings: list, duration: float, motion_type: str, out_mp4: Path, work_dir: Path, badge_text: str = ""):
    frames_dir = work_dir / f"frames_{out_mp4.stem}"
    frames_dir.mkdir(parents=True, exist_ok=True)
    total_frames = max(1, int(math.ceil(duration * FPS)))

    if not base_img.exists():
        base_img = generate_fallback_backgrounds(work_dir / "fallback_media", count=1)[0]

    im = prepare_vertical_canvas_with_blurred_bg(base_img)

    n_phrases = max(1, len(phrases))
    seg_dur = duration / n_phrases
    clean_badge = clean_n8n_script_and_brand(badge_text)
    if not clean_badge or "http" in clean_badge.lower() or len(clean_badge) > 42:
        clean_badge = f"{BRAND_LABEL} | {OFFICIAL_WHATSAPP}"

    for f_idx in range(total_frames):
        t = f_idx / FPS
        progress = t / max(0.1, duration)
        zoom = 1.0 + 0.15 * progress
        zw, zh = int(W * zoom), int(H * zoom)
        bg = im.resize((zw, zh), Image.Resampling.LANCZOS)
        gx = (zw - W) // 2
        gy = (zh - H) // 2
        frame = bg.crop((gx, gy, gx + W, gy + H)).convert("RGBA")

        p_idx = min(n_phrases - 1, int(t / max(0.01, seg_dur)))
        local_t = t - (p_idx * seg_dur)
        phrase = phrases[p_idx]

        alpha = 1.0
        if local_t < 0.18:
            alpha = local_t / 0.18
        elif local_t > seg_dur - 0.18:
            alpha = max(0.0, (seg_dur - local_t) / 0.18)

        pop_progress = min(1.0, local_t / 0.25)
        pop_scale = 0.90 + 0.12 * math.sin(pop_progress * (math.pi * 0.65))
        offset_x = 0
        if motion_type == "slide_left":
            offset_x = int((1.0 - min(1.0, local_t / 0.35)) * 180)
        elif motion_type == "slide_right":
            offset_x = int(-(1.0 - min(1.0, local_t / 0.35)) * 180)

        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)

        odraw.rounded_rectangle([90, 82, W - 90, 156], radius=32, fill=(14, 17, 22, 215), outline=(250, 204, 21, 230), width=3)
        draw_mixed_text(odraw, (W // 2, 119), clean_badge, size=28, fill=(250, 204, 21, 255), max_width=840, stroke_width=2)

        box_a = int(205 * alpha)
        odraw.rounded_rectangle(
            [68 + offset_x, H - 390, W - 68 + offset_x, H - 155],
            radius=28, fill=(12, 15, 20, box_a), outline=(250, 204, 21, int(235 * alpha)), width=3
        )
        caption_fill = pick_caption_color(phrase, int(255 * alpha))
        draw_mixed_text(
            odraw, (W // 2 + offset_x, H - 272), phrase, size=42,
            fill=caption_fill, scale=pop_scale, max_width=880, stroke_width=3
        )

        active_word = ""
        for ev in timings:
            if ev.get("start", 0) <= t <= ev.get("end", 0) + 0.08:
                active_word = ev.get("word", "")
                break
        if active_word:
            draw_mixed_text(odraw, (W // 2, 235), active_word, size=54, fill=(250, 204, 21, 245), scale=1.04, max_width=880, stroke_width=4)

        frame = Image.alpha_composite(frame, overlay).convert("RGB")
        frame.save(frames_dir / f"f_{f_idx:05d}.jpg", quality=90)

    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(FPS),
        "-i", str(frames_dir / "f_%05d.jpg"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_mp4)
    ], check=True)

def draw_social_icon(draw: ImageDraw.ImageDraw, ctype: str, cx: int, cy: int, r: int = 54):
    colors = {
        "whatsapp": (37, 211, 102),
        "facebook": (24, 119, 242),
        "tiktok": (255, 0, 80),
        "youtube": (255, 0, 0),
        "email": (234, 67, 53),
        "web": (212, 175, 55),
    }
    col = colors.get(ctype.lower(), (212, 175, 55))
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col, outline=(255, 255, 255), width=3)
    labels = {"whatsapp": "WA", "facebook": "f", "tiktok": "TT", "youtube": "YT", "email": "@", "web": "WWW"}
    draw_mixed_text(draw, (cx, cy), labels.get(ctype.lower(), "LINK"), size=34, fill=(255, 255, 255))

def build_sequential_outro(project_name: str, contacts: list, logo_path: Path, out_mp4: Path, work_dir: Path, duration: float = 7.5):
    total_dur = max(7.0, duration)
    total_frames = int(total_dur * FPS)
    frames_dir = work_dir / "outro_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    for f_idx in range(total_frames):
        t = f_idx / FPS
        img = Image.new("RGBA", (W, H), (11, 15, 22, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 40, W - 40, H - 40], outline=(250, 204, 21, 255), width=5)

        if logo_path.exists():
            logo = Image.open(logo_path).convert("RGBA").resize((230, 230))
            mask = Image.new("L", (230, 230), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, 230, 230], fill=255)
            img.paste(logo, (W // 2 - 115, 210), mask)

        draw_mixed_text(draw, (W // 2, 510), project_name, size=58, fill=(255, 255, 255, 255), max_width=900)
        draw_mixed_text(draw, (W // 2, 600), BRAND_LABEL, size=42, fill=(250, 204, 21, 255), max_width=900)
        draw_mixed_text(draw, (W // 2, 680), "تواصل معنا الآن عبر واتساب", size=38, fill=(34, 197, 94, 255), max_width=900)

        card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(card)

        for idx, item in enumerate(contacts[:3]):
            delay = idx * 0.35
            local_t = max(0.0, t - delay)
            alpha = min(1.0, local_t / 0.35)
            slide_y = int((1.0 - alpha) * 90)
            cy = 880 + idx * 245 + slide_y
            ctype = item.get("type", "whatsapp")
            val = clean_n8n_script_and_brand(str(item.get("value", OFFICIAL_WHATSAPP)))
            border_col = (34, 197, 94, int(255 * alpha)) if ctype == "whatsapp" else (250, 204, 21, int(255 * alpha))

            cdraw.rounded_rectangle(
                [90, cy - 95, W - 90, cy + 95],
                radius=34, fill=(22, 28, 38, int(245 * alpha)), outline=border_col, width=4
            )
            draw_social_icon(cdraw, ctype, 195, cy, r=52)
            draw_mixed_text(cdraw, (W // 2 + 65, cy - 26), ctype.upper(), size=30, fill=(250, 204, 21, int(255 * alpha)), max_width=640)
            draw_mixed_text(cdraw, (W // 2 + 65, cy + 28), val, size=38, fill=(255, 255, 255, int(255 * alpha)), max_width=640)

        img = Image.alpha_composite(img, card).convert("RGB")
        img.save(frames_dir / f"o_{f_idx:05d}.jpg", quality=90)

    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(FPS),
        "-i", str(frames_dir / "o_%05d.jpg"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_mp4)
    ], check=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job_id", "--job-id", dest="job_id", default="the_farm")
    parser.add_argument("--project", "--title", dest="project", default="The Farm - ذا فارم")
    parser.add_argument("--badge", default="")
    parser.add_argument("--campaign", default="real_estate_shops")
    parser.add_argument("--contacts", default="[]")
    parser.add_argument("--voice_profile", "--voice-profile", dest="voice_profile", default="male_deep_promo")
    parser.add_argument("--music_file", "--music-file", dest="music_file", default="assets/music/bg_music.mp3")

    parser.add_argument("--price_line", "--price-plan", dest="price_line", default="")
    parser.add_argument("--whatsapp", default=OFFICIAL_WHATSAPP)
    parser.add_argument("--description", "--features", dest="description", default="")
    parser.add_argument("--min_duration_sec", "--min-duration", dest="min_duration_sec", type=float, default=60.0)
    parser.add_argument("--scenes_count", type=int, default=4)
    parser.add_argument("--intro_style", default="auto")
    parser.add_argument("--motion_preset", "--motion-preset", dest="motion_preset", default="forum_reels_zoom_v1")
    parser.add_argument("--caption_style", "--caption-style", dest="caption_style", default="pop_zoom_highlight")
    parser.add_argument("--outro_card", "--outro-card", dest="outro_card", default="true")
    parser.add_argument("--voiceover_b64", default="")
    parser.add_argument("--uploaded_files", default="")

    args, _ = parser.parse_known_args()

    if args.voice_profile not in VOICE_PROFILES:
        args.voice_profile = "male_deep_promo"

    official_phone = clean_n8n_script_and_brand(args.whatsapp.strip() or OFFICIAL_WHATSAPP, OFFICIAL_WHATSAPP)

    try:
        raw_contacts = json.loads(args.contacts) if args.contacts else []
        if not isinstance(raw_contacts, list):
            raw_contacts = []
    except Exception:
        raw_contacts = []

    placeholder_tokens = ["yourpage", "yourchannel", "example.com", "1000000000", "فرصة"]
    cleaned_contacts = [{"type": "whatsapp", "value": official_phone}]
    for c in raw_contacts:
        if not isinstance(c, dict):
            continue
        ctype = str(c.get("type", "")).lower().strip()
        val = str(c.get("value", "")).strip()
        if not val or ctype == "whatsapp" or any(tok in val.lower() for tok in placeholder_tokens):
            continue
        cleaned_contacts.append({"type": ctype or "web", "value": clean_n8n_script_and_brand(val, official_phone)})

    if len(cleaned_contacts) == 1:
        cleaned_contacts.append({"type": "facebook", "value": BRAND_LABEL})

    assets_dir = Path(f"ad_media/{args.job_id}")
    work_dir = Path("build_tmp")
    out_dir = Path("output")
    work_dir.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)

    raw_imgs = find_project_images(args.job_id)
    if not raw_imgs:
        raw_imgs = generate_fallback_backgrounds(work_dir / "fallback_media", count=4)

    custom_vo_text = ""
    if args.voiceover_b64:
        try:
            custom_vo_text = base64.b64decode(args.voiceover_b64).decode("utf-8").strip()
        except Exception:
            custom_vo_text = ""

    desc_line = clean_n8n_script_and_brand(args.description.strip(), official_phone) or "واجهات مودرن، ومساحات تجارية، وعيادات طبية، ومكاتب إدارية في أميز موقع استثماري."
    price_line = clean_n8n_script_and_brand(args.price_line.strip(), official_phone) or "بمقدم 10% بس، وقسط الباقي براحتك لحد 8 سنين من غير فوايد."

    if custom_vo_text:
        # تقسيم حسب الفقرات أو الجمل بعد تنظيف أوامر التوجيه الإنجليزية
        raw_blocks = [b.strip() for b in re.split(r'\n+', custom_vo_text) if b.strip()]
        cleaned_blocks = [clean_n8n_script_and_brand(b, official_phone) for b in raw_blocks]
        cleaned_blocks = [b for b in cleaned_blocks if b]
        if len(cleaned_blocks) >= 2:
            scripts = cleaned_blocks
        else:
            full_clean = " ".join(cleaned_blocks)
            parts = [s.strip() for s in re.split(r'[.!؟]+', full_clean) if s.strip()]
            n_scenes = max(3, min(6, args.scenes_count or 4))
            chunk_size = max(1, math.ceil(len(parts) / n_scenes))
            scripts = [". ".join(parts[i:i + chunk_size]) + "." for i in range(0, len(parts), chunk_size)]
    else:
        scripts = [
            f"لو بتدور على استثمار مضمون بعائد حقيقي! يبقى لازم تشوف مشروع {args.project}. موقع حيوي وتصميم عالمي يشد أي عميل.",
            f"{desc_line}",
            f"والأحلى إن أنظمة السداد معمولة عشان تناسبك. {price_line}",
            f"ما تضيعش الفرصة، والحق احجز وحدتك دلوقتي مع {BRAND_LABEL}. كلمنا أو ابعتلنا واتساب على {official_phone}."
        ]

    scripts = [clean_n8n_script_and_brand(s, official_phone) for s in scripts if clean_n8n_script_and_brand(s, official_phone)]
    motions = ["zoom_in", "slide_left", "slide_right", "zoom_in"]

    outro_enabled = str(args.outro_card).lower() != "false"
    outro_dur = 7.5 if outro_enabled else 0.0
    min_total_dur = max(60.0, float(args.min_duration_sec or 60.0))
    target_scenes_total = max(30.0, min_total_dur - outro_dur)
    min_per_scene = target_scenes_total / max(1, len(scripts))

    video_clips = []
    voice_clips = []

    for i, text in enumerate(scripts):
        img_p = raw_imgs[i % len(raw_imgs)]
        vo_mp3 = work_dir / f"vo_{i:02d}.mp3"
        vo_json = work_dir / f"vo_{i:02d}.json"
        synthesize_voiceover(text, args.voice_profile, vo_mp3, vo_json)
        raw_vo_dur = get_audio_duration(vo_mp3)
        dur = max(min_per_scene, raw_vo_dur + 0.6)

        if raw_vo_dur < dur:
            padded_vo = work_dir / f"vo_{i:02d}_pad.mp3"
            pad_sec = dur - raw_vo_dur
            subprocess.run([
                "ffmpeg", "-y", "-i", str(vo_mp3),
                "-af", f"apad=pad_dur={pad_sec:.3f}",
                "-t", str(dur), "-c:a", "libmp3lame", "-q:a", "4", str(padded_vo)
            ], check=True)
            vo_mp3 = padded_vo

        timings = json.loads(vo_json.read_text(encoding="utf-8"))
        phrases = [s.strip() for s in re.split(r'[.،!؟]+', text) if s.strip()]

        clip_mp4 = work_dir / f"scene_{i:02d}.mp4"
        build_kinetic_scene(img_p, phrases, timings, dur, motions[i % len(motions)], clip_mp4, work_dir, badge_text=args.badge)
        video_clips.append(clip_mp4)
        voice_clips.append(vo_mp3)

    if outro_enabled:
        outro_vo_mp3 = work_dir / "vo_outro.mp3"
        outro_vo_json = work_dir / "vo_outro.json"
        synthesize_voiceover(
            f"مستني إيه؟ ابعتلنا دلوقتي على واتساب على رقم {official_phone}، واحجز وحدتك مع {BRAND_LABEL}.",
            args.voice_profile,
            outro_vo_mp3,
            outro_vo_json,
        )
        outro_vo_dur = get_audio_duration(outro_vo_mp3)
        final_outro_dur = max(outro_dur, outro_vo_dur + 0.8)

        outro_mp4 = work_dir / "99_outro.mp4"
        build_sequential_outro(args.project, cleaned_contacts, assets_dir / "logo.png", outro_mp4, work_dir, duration=final_outro_dur)
        video_clips.append(outro_mp4)

        if outro_vo_dur < final_outro_dur:
            padded_outro_vo = work_dir / "vo_outro_pad.mp3"
            pad_sec = final_outro_dur - outro_vo_dur
            subprocess.run([
                "ffmpeg", "-y", "-i", str(outro_vo_mp3),
                "-af", f"apad=pad_dur={pad_sec:.3f}",
                "-t", str(final_outro_dur), "-c:a", "libmp3lame", "-q:a", "4", str(padded_outro_vo)
            ], check=True)
            outro_vo_mp3 = padded_outro_vo
        voice_clips.append(outro_vo_mp3)

    concat_v = work_dir / "concat_v.txt"
    concat_v.write_text("\n".join([f"file '{c.resolve()}'" for c in video_clips]), encoding="utf-8")
    merged_video = work_dir / "merged_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_v), "-c", "copy", str(merged_video)], check=True)

    concat_a = work_dir / "concat_a.txt"
    concat_a.write_text("\n".join([f"file '{a.resolve()}'" for a in voice_clips]), encoding="utf-8")
    merged_voice = work_dir / "merged_voice.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_a), "-ar", "44100", "-ac", "1", str(merged_voice)], check=True)

    final_video = out_dir / "final_ad.mp4"
    music_path = Path(args.music_file)
    if music_path.exists():
        subprocess.run([
            "ffmpeg", "-y",
            "-i", str(merged_video),
            "-stream_loop", "-1", "-i", str(music_path),
            "-i", str(merged_voice),
            "-filter_complex",
            "[1:a]volume=0.35[bg];[2:a]asplit=2[vo_out][vo_sc];[bg][vo_sc]sidechaincompress=threshold=0.03:ratio=8:attack=50:release=400[ducked];[vo_out][ducked]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-shortest", str(final_video)
        ], check=True)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-i", str(merged_video), "-i", str(merged_voice),
            "-c:v", "copy", "-c:a", "aac", "-shortest", str(final_video)
        ], check=True)

    print(f"Done! Saved to {final_video} (Duration: {get_audio_duration(final_video):.2f}s)")

if __name__ == "__main__":
    main()
