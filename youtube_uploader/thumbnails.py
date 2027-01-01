#!/usr/bin/env python3
"""Gera thumbnails 1280x720 para Shorts com 3 variantes A/B/C.

Uso:
  .venv/bin/python thumbnails.py --dry-run
  .venv/bin/python thumbnails.py --run

Requer: Pillow (pip install Pillow)
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("Instale Pillow: pip install Pillow")
    raise

BASE_DIR = Path(__file__).resolve().parent
FINAL_DIR = BASE_DIR.parent / "final"
STATE_PATH = BASE_DIR / "thumbnail_state.json"

# Fonts disponíveis no sistema
FONT_BOLD = "/usr/share/fonts/noto/NotoSerifTest-Bold.ttf"
FONT_BOLD_FALLBACK = "/usr/share/fonts/noto/NotoSans-Bold.ttf"


def get_font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT_BOLD, size)
    except OSError:
        try:
            return ImageFont.truetype(FONT_BOLD_FALLBACK, size)
        except OSError:
            return ImageFont.load_default()


VARIANTS = [
    {
        "name": "A",
        "bg_color": "#1a1a1a",
        "fg_color": "#FFD700",  # dourado
        "accent": "#FF4757",  # vermelho vibrante
        "emoji": "😱",
        "template": "{emoji} {text}",
    },
    {
        "name": "B",
        "bg_color": "#0c0c0c",
        "fg_color": "#FFFFFF",
        "accent": "#FF6B35",  # laranja
        "emoji": "🚨",
        "template": "{emoji} {text}",
    },
    {
        "name": "C",
        "bg_color": "#0d0d0d",
        "fg_color": "#FFA500",  # laranja
        "accent": "#FF1E56",  # fucsia
        "emoji": "🔥",
        "template": "{emoji} {text}",
    },
]

BASE_TEXT = "SUSTO NA MOTO!"
BASE_WIDTH = 1280
BASE_HEIGHT = 720


def generate_thumbnail_variant(base_image: Path, variant: dict, out_path: Path) -> None:
    """Gera uma thumbnail com overlay de texto e cor de fundo."""
    # Carregar imagem de fundo (ou criar se não existir)
    if base_image.exists():
        img = Image.open(base_image).convert("RGB")
        img = img.resize((BASE_WIDTH, BASE_HEIGHT), Image.LANCZOS)
    else:
        img = Image.new("RGB", (BASE_WIDTH, BASE_HEIGHT), variant["bg_color"])

    draw = ImageDraw.Draw(img)
    fnt = get_font(96)
    fnt_small = get_font(48)

    text = variant["template"].format(emoji=variant["emoji"], text=BASE_TEXT)

    # Texto principal centralizado
    bbox = draw.textbbox((0, 0), text, font=fnt)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = (BASE_WIDTH - tw) // 2
    y = (BASE_HEIGHT - th) // 2 - 60

    # Sombra
    draw.text((x + 3, y + 3), text, font=fnt, fill="black")

    # Texto principal
    draw.text((x, y), text, font=fnt, fill=variant["fg_color"])

    # Hashtags menores embaixo
    hashtags = "#Shorts #Moto #SustoNaMoto"
    draw.text((40, BASE_HEIGHT - 80), hashtags, font=fnt_small, fill=variant["accent"])

    img.save(out_path, quality=95)


def extract_frame_ffmpeg(video: Path, out_frame: Path) -> None:
    """Extrai um frame representativo do vídeo (meio)."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True
    )
    try:
        duration = float(probe.stdout.strip())
        timestamp = duration * 0.5
    except:
        timestamp = 5.0

    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{timestamp:.3f}", "-i", str(video),
        "-frames:v", "1", str(out_frame),
        check=True,
    ], check=True)


def generate_thumbnails_for_video(mp4: Path, dry_run: bool = False) -> list[Path]:
    """Gera até 3 thumbnails para um vídeo."""
    outputs = []
    with tempfile.TemporaryDirectory() as tmpdir:
        frame_path = Path(tmpdir) / "frame.jpg"
        if not dry_run:
            try:
                extract_frame_ffmpeg(mp4, frame_path)
            except:
                pass  # usa fundo sólido

        for v in VARIANTS:
            out = mp4.with_suffix(f".thumb_{v['name']}.jpg")
            if not dry_run:
                generate_thumbnail_variant(frame_path if frame_path.exists() else None, v, out)
                print(f"  thumbnail {v['name']}: {out.name}")
            else:
                print(f"  [dry-run] thumbnail {v['name']} -> {out.name}")
            outputs.append(out)
    return outputs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="Gera thumbnails")
    ap.add_argument("--dry-run", action="store_true", help="Apenas simula")
    ap.add_argument("--video", help="Nome do vídeo específico")
    args = ap.parse_args(argv)
    do_run = args.run and not args.dry_run

    videos = list(FINAL_DIR.glob("*.mp4"))
    if args.video:
        videos = [FINAL_DIR / args.video]

    if not videos:
        print("Nenhum vídeo em final/")
        return 0

    # Carregar estado
    state = {"generated": {}}
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except:
            pass

    count = 0
    for mp4 in videos:
        if args.video and mp4.name != args.video:
            continue
        key = f"{mp4.stem}_thumbnails"
        if key in state.get("generated", {}) and state["generated"][key] == "A":  # já gerado
            continue
        print(f"\n{mp4.name}:")
        generate_thumbnails_for_video(mp4, dry_run=not do_run)
        if do_run:
            state.setdefault("generated", {})[key] = "A"
            count += 1

    if do_run:
        STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2))

    print(f"\n{'[dry-run]' if not do_run else ''}Total processado: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())