import os
import re
import json
import math
import argparse
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FPS = 30

AR_FONT_PATH = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"
EN_FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

VOICE_PROFILES = {
    "male_deep_promo": {"gender": "male", "tone": "deep", "style": "promo", "edge_voice": "ar-EG-ShakirNeural", "rate": "-6%", "pitch": "-12Hz"},
    "male_news_sharp": {"gender": "male", "tone": "sharp", "style": "news", "edge_voice": "ar-SA-HamedNeural", "rate": "+4%", "pitch": "+2Hz"},
    "female_soft_promo": {"gender": "female", "tone": "soft", "style": "promo", "edge_voice": "ar-EG-SalmaNeural", "rate": "-2%", "pitch": "+4Hz"},
    "female_news_clear": {"gender": "female", "tone": "clear", "style": "news", "edge_voice": "ar-AE-FatimaNeural", "rate": "+2%", "pitch": "+0Hz"},
}

def get_fonts(size: int):
    ar_font = ImageFont.truetype(AR_FONT_PATH, size) if os.path.exists(AR_FONT_PATH) else ImageFont.load_default()
    en_font = ImageFont.truetype(EN_FONT_PATH, size) if os.path.exists(EN_FONT_PATH) else ImageFont.load_default()
    return ar_font, en_font

def format_arabic_run(text: str) -> str:
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        reshaped = arabic_reshaper.reshape(text)
        return get_display(reshaped)
    except Exception:
        return text

def _is_arabic_text(text: str) -> bool:
    return bool(re.search(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]', text))

def _prepare_display_line(line: str) -> str:
    if not _is_arabic_text(line):
        return line
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        shaped = arabic_reshaper.reshape(line)
        return get_display(shaped, base_dir="R")
    except Exception:
        return line

def _wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font_size: int, scale: float, max_width: int = 900) -> list:
    ar_font, en_font = get_fonts(max(16, int(font_size * scale)))
    words = text.split()
    if not words:
        return []

    lines = []
    current = []
    for w in words:
        candidate = " ".join(current + [w])
        fnt = ar_font if _is_arabic_text(candidate) else en_font
        prepared = _prepare_display_line(candidate)
        bbox = draw.textbbox((0, 0), prepared, font=fnt)
        if (bbox[2] - bbox[0]) <= max_width or not current:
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
    max_width: int = 900,
    line_spacing: int = 12,
):
    eff_size = max(16, int(size * scale))
    ar_font, en_font = get_fonts(eff_size)
    lines = _wrap_text_lines(draw, text, size, scale, max_width=max_width)
    if not lines:
        return

    cx, cy = center_xy
    line_heights = []
    prepared_lines = []
    for line in lines:
        is_ar = _is_arabic_text(line)
        fnt = ar_font if is_ar else en_font
        disp = _prepare_display_line(line)
        bbox = draw.textbbox((0, 0), disp, font=fnt)
        h = max(eff_size, bbox[3] - bbox[1])
        prepared_lines.append((disp, fnt, h))
        line_heights.append(h)

    total_h = sum(line_heights) + line_spacing * (len(lines) - 1)
    cur_y = cy - total_h // 2 + line_heights[0] // 2

    for i, (disp, fnt, h) in enumerate(prepared_lines):
        draw.text((cx, cur_y), disp, fill=fill, font=fnt, anchor="mm")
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
    words = [w for w in text.split() if w.strip()]
    generated = False

    try:
        import asyncio
        import edge_tts

        async def _run():
            communicate = edge_tts.Communicate(
                text=text,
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

def build_kinetic_scene(base_img: Path, phrases: list, timings: list, duration: float, motion_type: str, out_mp4: Path, work_dir: Path):
    frames_dir = work_dir / f"frames_{out_mp4.stem}"
    frames_dir.mkdir(parents=True, exist_ok=True)
    total_frames = max(1, int(math.ceil(duration * FPS)))

    if not base_img.exists():
        base_img = generate_fallback_backgrounds(work_dir / "fallback_media", count=1)[0]

    im = Image.open(base_img).convert("RGB")
    im = im.crop((0, 0, im.width, int(im.height * 0.95)))
    target_ratio = W / H
    src_ratio = im.width / im.height
    if src_ratio > target_ratio:
        new_w = int(im.height * target_ratio)
        left = (im.width - new_w) // 2
        im = im.crop((left, 0, left + new_w, im.height))
    else:
        new_h = int(im.width / target_ratio)
        top = (im.height - new_h) // 2
        im = im.crop((0, top, im.width, top + new_h))
    im = im.resize((W, H), Image.Resampling.LANCZOS)

    n_phrases = max(1, len(phrases))
    seg_dur = duration / n_phrases

    for f_idx in range(total_frames):
        t = f_idx / FPS
        zoom = 1.0 + 0.10 * (t / max(0.1, duration))
        zw, zh = int(W * zoom), int(H * zoom)
        bg = im.resize((zw, zh), Image.Resampling.LANCZOS)
        gx = (zw - W) // 2
        gy = (zh - H) // 2
        frame = bg.crop((gx, gy, gx + W, gy + H)).convert("RGBA")

        p_idx = min(n_phrases - 1, int(t / max(0.01, seg_dur)))
        local_t = t - (p_idx * seg_dur)
        phrase = phrases[p_idx]

        alpha = 1.0
        if local_t < 0.22:
            alpha = local_t / 0.22
        elif local_t > seg_dur - 0.22:
            alpha = max(0.0, (seg_dur - local_t) / 0.22)

        offset_x = 0
        scale = 1.0
        if motion_type == "zoom_pulse":
            scale = 0.92 + 0.14 * math.sin(min(1.0, local_t / max(0.1, seg_dur)) * math.pi)
        elif motion_type == "slide_left":
            offset_x = int((1.0 - min(1.0, local_t / 0.45)) * 260)
        elif motion_type == "slide_right":
            offset_x = int(-(1.0 - min(1.0, local_t / 0.45)) * 260)
        else:
            scale = 0.95 + 0.08 * min(1.0, local_t / 0.5)

        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        box_a = int(215 * alpha)
        odraw.rounded_rectangle(
            [70 + offset_x, H - 320, W - 70 + offset_x, H - 150],
            radius=28, fill=(14, 17, 22, box_a), outline=(212, 175, 55, int(255 * alpha)), width=4
        )
        draw_mixed_text(
            odraw, (W // 2 + offset_x, H - 235), phrase, size=44,
            fill=(255, 255, 255, int(255 * alpha)), scale=scale
        )

        active_word = ""
        for ev in timings:
            if ev.get("start", 0) <= t <= ev.get("end", 0) + 0.08:
                active_word = ev.get("word", "")
                break
        if active_word:
            draw_mixed_text(odraw, (W // 2, 210), active_word, size=56, fill=(212, 175, 55, 235))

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

def build_sequential_outro(project_name: str, contacts: list, logo_path: Path, out_mp4: Path, work_dir: Path):
    if not contacts:
        contacts = [{"type": "web", "value": "contact"}]
    per_item = 1.6
    total_dur = len(contacts) * per_item
    total_frames = int(total_dur * FPS)
    frames_dir = work_dir / "outro_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    for f_idx in range(total_frames):
        t = f_idx / FPS
        idx = min(len(contacts) - 1, int(t / per_item))
        local_t = t - idx * per_item
        item = contacts[idx]
        ctype = item.get("type", "web")
        val = item.get("value", "")

        alpha = 1.0
        if local_t < 0.25:
            alpha = local_t / 0.25
        elif local_t > per_item - 0.25:
            alpha = max(0.0, (per_item - local_t) / 0.25)

        img = Image.new("RGBA", (W, H), (14, 17, 22, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 40, W - 40, H - 40], outline=(212, 175, 55, 255), width=5)

        if logo_path.exists():
            logo = Image.open(logo_path).convert("RGBA").resize((240, 240))
            mask = Image.new("L", (240, 240), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, 240, 240], fill=255)
            img.paste(logo, (W // 2 - 120, 260), mask)

        draw_mixed_text(draw, (W // 2, 580), project_name, size=62, fill=(255, 255, 255, 255))
        draw_mixed_text(draw, (W // 2, 680), "تواصل معنا الآن", size=44, fill=(212, 175, 55, 255))

        card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(card)
        slide_y = int((1.0 - min(1.0, local_t / 0.35)) * 120)
        cy = 1040 + slide_y
        cdraw.rounded_rectangle([90, cy - 110, W - 90, cy + 110], radius=36, fill=(26, 32, 42, int(240 * alpha)), outline=(212, 175, 55, int(255 * alpha)), width=4)
        draw_social_icon(cdraw, ctype, 200, cy, r=58)
        draw_mixed_text(cdraw, (W // 2 + 70, cy - 28), ctype.upper(), size=34, fill=(212, 175, 55, int(255 * alpha)))
        draw_mixed_text(cdraw, (W // 2 + 70, cy + 32), val, size=38, fill=(255, 255, 255, int(255 * alpha)))

        img = Image.alpha_composite(img, card).convert("RGB")
        img.save(frames_dir / f"o_{f_idx:05d}.jpg", quality=90)

    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(FPS),
        "-i", str(frames_dir / "o_%05d.jpg"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_mp4)
    ], check=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job_id", default="the_farm")
    parser.add_argument("--project", required=True)
    parser.add_argument("--badge", default="")
    parser.add_argument("--campaign", default="real_estate_shops")
    parser.add_argument("--contacts", default="[]")
    parser.add_argument("--voice_profile", default="male_deep_promo", choices=list(VOICE_PROFILES.keys()))
    parser.add_argument("--music_file", default="assets/music/bg_music.mp3")
    args = parser.parse_args()

    try:
        contacts = json.loads(args.contacts) if args.contacts else []
        if not isinstance(contacts, list):
            contacts = []
    except Exception:
        contacts = []

    assets_dir = Path(f"ad_media/{args.job_id}")
    work_dir = Path("build_tmp")
    out_dir = Path("output")
    work_dir.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)

    valid_exts = {".jpg", ".jpeg", ".png", ".webp"}
    if assets_dir.exists() and assets_dir.is_dir():
        raw_imgs = sorted([
            p for p in assets_dir.iterdir()
            if p.is_file() and p.suffix.lower() in valid_exts and not p.name.startswith("logo")
        ])
    else:
        raw_imgs = generate_fallback_backgrounds(assets_dir, count=4)

    if not raw_imgs:
        raw_imgs = generate_fallback_backgrounds(work_dir / "fallback_media", count=4)

    scripts = [
        f"نقدم لكم مشروع {args.project}. موقع استثماري مميز. تصميم عصري متكامل.",
        "واجهات زجاجية عصرية. مساحات تجارية تناسب كبرى العلامات.",
        "عيادات طبية ومراكز مجهزة. مكاتب إدارية بإطلالات مميزة.",
        "تواصل معنا الآن عبر منصاتنا لحجز وحدتك."
    ]
    motions = ["zoom_pulse", "slide_left", "slide_right", "zoom_in"]

    video_clips = []
    voice_clips = []

    for i, text in enumerate(scripts):
        img_p = raw_imgs[i % len(raw_imgs)]
        vo_mp3 = work_dir / f"vo_{i:02d}.mp3"
        vo_json = work_dir / f"vo_{i:02d}.json"
        synthesize_voiceover(text, args.voice_profile, vo_mp3, vo_json)
        dur = max(3.0, get_audio_duration(vo_mp3) + 0.4)
        timings = json.loads(vo_json.read_text(encoding="utf-8"))
        phrases = [s.strip() for s in re.split(r'[.،]+', text) if s.strip()]

        clip_mp4 = work_dir / f"scene_{i:02d}.mp4"
        build_kinetic_scene(img_p, phrases, timings, dur, motions[i % len(motions)], clip_mp4, work_dir)
        video_clips.append(clip_mp4)
        voice_clips.append(vo_mp3)

    outro_mp4 = work_dir / "99_outro.mp4"
    build_sequential_outro(args.project, contacts, assets_dir / "logo.png", outro_mp4, work_dir)
    video_clips.append(outro_mp4)

    outro_dur = max(1.6, get_audio_duration(outro_mp4))
    outro_vo_mp3 = work_dir / "vo_outro.mp3"
    outro_vo_json = work_dir / "vo_outro.json"
    synthesize_voiceover(f"تواصل معنا الآن لحجز وحدتك في {args.project}.", args.voice_profile, outro_vo_mp3, outro_vo_json)
    outro_vo_dur = get_audio_duration(outro_vo_mp3)
    if outro_vo_dur < outro_dur:
        padded_outro_vo = work_dir / "vo_outro_pad.mp3"
        pad_sec = outro_dur - outro_vo_dur
        subprocess.run([
            "ffmpeg", "-y", "-i", str(outro_vo_mp3),
            "-af", f"apad=pad_dur={pad_sec:.3f}",
            "-t", str(outro_dur), "-c:a", "libmp3lame", "-q:a", "4", str(padded_outro_vo)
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

    print(f"Done! Saved to {final_video}")

if __name__ == "__main__":
    main()
