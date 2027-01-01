#!/usr/bin/env python3
"""Gera thumbnails 1080x1920 para Shorts com 3 variantes A/B/C.

Uso:
  .venv/bin/python thumbnails.py --dry-run
  .venv/bin/python thumbnails.py --run

Requer: Pillow (pip install Pillow)
Formato: 1080x1920 vertical, JPG ≤2MB, otimizado para Shorts
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
except ImportError:
    print("Instale Pillow: pip install Pillow")
    raise

BASE_DIR = Path(__file__).resolve().parent
FINAL_DIR = BASE_DIR.parent / "final"
STATE_PATH = BASE_DIR / "thumbnail_state.json"

# Fontes
FONT_CUSTOM = BASE_DIR / "assets" / "fonts" / "AsphalticGrain.ttf"
FONT_BOLD = "/usr/share/fonts/noto/NotoSerif-Bold.ttf"
FONT_BOLD_FALLBACK = "/usr/share/fonts/noto/NotoSans-Bold.ttf"


def get_font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(FONT_CUSTOM), size)
    except OSError:
        try:
            return ImageFont.truetype(FONT_BOLD, size)
        except OSError:
            try:
                return ImageFont.truetype(FONT_BOLD_FALLBACK, size)
            except OSError:
                return ImageFont.load_default()


def fit_font(text: str, base_size: int, max_width: int) -> ImageFont.FreeTypeFont:
    """Retorna uma fonte do tamanho base que cabe em max_width (reduz se precisar)."""
    probe = ImageDraw.Draw(Image.new("L", (10, 10)))
    size = base_size
    while size > 20:
        f = get_font(size)
        bbox = probe.textbbox((0, 0), text, font=f)
        if bbox[2] - bbox[0] <= max_width:
            return f
        size -= 4
    return get_font(size)


# Pool de frases dinâmicas - serão rotacionadas pelo índice do vídeo
PHRASES = [
    "DAVA PRA FUGIR?",
    "QUASE BATEU!",
    "OLHA ISSO!",
    "SUSTO NA MOTO!",
    "NIVELOU A ADRENALINA!",
    "ELE ME ROUBOU, MAS...",
    "ISSO PÔU ACABAR!",
    "VOCÊ TAMBÉM?",
    "FOI MAIS RÁPIDO QUE ELE",
    "PREPAREI PARA ISSO!",
]

# Variantes com cores e posicionamento inspirados na referência
# Baseado em frame preto com vinheta, texto 2 linhas, logo canto inferior direito
VARIANTS = [
    {
        "name": "A",
        "line2_color": (70, 170, 255),  # azul vibrante
        "line1_color": (255, 255, 255),  # branco
        "bg_overlay": 0.25,  # overlay escuro 25%
        "vignette_color": (0, 110, 255),  # vinheta azul
    },
    {
        "name": "B",
        "line2_color": (70, 230, 120),  # verde
        "line1_color": (255, 255, 255),
        "bg_overlay": 0.30,
        "vignette_color": (0, 200, 70),  # vinheta verde
    },
    {
        "name": "C",
        "line2_color": (255, 71, 87),  # vermelho vibrante
        "line1_color": (255, 255, 255),
        "bg_overlay": 0.22,
        "vignette_color": (255, 25, 25),  # vinheta vermelha
    },
    {
        "name": "D",
        "line2_color": (255, 220, 40),  # amarelo vibrante
        "line1_color": (255, 255, 255),
        "bg_overlay": 0.25,
        "vignette_color": (255, 215, 0),  # vinheta amarela
    },
]


def make_colored_vignette(size: tuple[int, int], color: tuple[int, int, int],
                          max_alpha: int = 150) -> Image.Image:
    """Cria vinheta colorida leve, apenas na borda, que desaparece no centro."""
    w, h = size
    # Gerar em baixa resolução (rápido) e depois redimensionar
    sw, sh = max(1, w // 8), max(1, h // 8)
    mask = Image.new("L", (sw, sh), 0)
    px = mask.load()
    for y in range(sh):
        for x in range(sw):
            # distância normalizada até a borda de cima/baixo (0 = borda, 0.5 = centro)
            dy = min(y / sh, (sh - 1 - y) / sh)
            # intensidade cai da borda para o centro (0.12 = faixa fina na borda)
            t = max(0.0, 1.0 - dy / 0.12)
            t = t ** 1.6
            px[x, y] = int(255 * t)
    mask = mask.resize((w, h), Image.BICUBIC)
    mask = mask.point(lambda v: int(v * max_alpha / 255))
    overlay = Image.new("RGBA", (w, h), color + (0,))
    overlay.putalpha(mask)
    return overlay

# Dimensões Shorts vertical (YouTube recomenda 1080x1920 para thumbs de Shorts)
THUMB_WIDTH = 1080
THUMB_HEIGHT = 1920

# Segurança: margem para evitar sobreposição com UI
SAFE_TOP = 0.10  # 10%
SAFE_BOTTOM = 0.20  # 20%
SAFE_SIDES = 0.05  # 5%


def extract_peak_frame(video: Path, pre_seconds: float = 4.0) -> Path | None:
    """Extrai o frame do pico do susto (aproximadamente pre_seconds do início do clique)."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True
    )
    try:
        duration = float(probe.stdout.strip())
        # O pico do susto costuma estar em pre_seconds após o início do clique
        timestamp = pre_seconds
        if timestamp > duration:
            timestamp = duration * 0.75
    except:
        timestamp = 5.0

    tmp = video.with_suffix(".peak_frame.jpg")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{timestamp:.3f}", "-i", str(video),
             "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,eq=contrast=1.15:saturation=1.2",
             "-frames:v", "1", str(tmp)],
            check=True,
            capture_output=True
        )
        return tmp if tmp.exists() else None
    except subprocess.CalledProcessError:
        return None


def create_thumbnail(base_img: Image.Image, phrase: str, variant: dict, caption_fade: bool = True) -> Image.Image:
    """Cria a thumbnail com estilo inspirado na referência:
    - Frame de vídeo como fundo com vinheta escura
    - Texto 2 linhas no terço superior (branco + cor destaque)
    - Texto com fade/disolve (caption_fade=True)
    - Logo canto inferior direito
    """
    img = base_img.copy()
    img = img.resize((THUMB_WIDTH, THUMB_HEIGHT), Image.LANCZOS)

    # Overlay escuro leve para contraste geral
    overlay = Image.new('RGBA', img.size, (0, 0, 0, int(100 * variant["bg_overlay"])))
    img_rgba = img.convert('RGBA')
    img_rgba = Image.alpha_composite(img_rgba, overlay)

    # Vinheta COLORIDA forte nas bordas (cor da variante)
    vig_color = variant.get("vignette_color", (0, 110, 255))
    vignette = make_colored_vignette(img.size, vig_color, max_alpha=150)
    img_rgba = Image.alpha_composite(img_rgba, vignette)
    img = img_rgba.convert('RGB')

    # Nitidez extra para match com referência
    img = img.filter(ImageFilter.UnsharpMask(radius=1.5, percent=200, threshold=2))
    
    # Aumentar contraste e saturação levemente
    enhancer = ImageEnhance.Contrast(img)
    img = enhancer.enhance(1.1)
    enhancer_sat = ImageEnhance.Color(img)
    img = enhancer_sat.enhance(1.05)

    draw = ImageDraw.Draw(img)

    # Dividir a frase em 2 partes (palavra-chave + complemento)
    words = phrase.split()
    mid = len(words) // 2
    line1 = " ".join(words[:mid])
    line2 = " ".join(words[mid:]) if mid > 0 else phrase

    # Fontes grandes com auto-ajuste para caber na largura
    max_text_width = int(THUMB_WIDTH * 0.92)
    fnt_big = fit_font(line1, 170, max_text_width)   # linha 1
    fnt_small = fit_font(line2, 120, max_text_width)  # linha 2

    bbox1 = draw.textbbox((0, 0), line1, font=fnt_big)
    bbox2 = draw.textbbox((0, 0), line2, font=fnt_small)
    tw1 = bbox1[2] - bbox1[0]
    tw2 = bbox2[2] - bbox2[0]

    x1 = (THUMB_WIDTH - tw1) // 2
    x2 = (THUMB_WIDTH - tw2) // 2

    # Linha 1 - mais alta, em cima, com SOMBRA PRETA atrás
    y1 = int(THUMB_HEIGHT * 0.22)
    shadow_offset = 10  # deslocamento da sombra
    shadow_color = (0, 0, 0)
    # Sombra preta (offsets em 360° para parecer uma sombra sólida)
    for dx, dy in [(-shadow_offset, shadow_offset), (0, shadow_offset),
                   (shadow_offset, shadow_offset), (shadow_offset, 0),
                   (shadow_offset, -shadow_offset), (0, -shadow_offset),
                   (-shadow_offset, -shadow_offset), (-shadow_offset, 0)]:
        draw.text((x1 + dx, y1 + dy), line1, font=fnt_big, fill=shadow_color)
    draw.text((x1, y1), line1, font=fnt_big, fill=variant["line1_color"], stroke_fill="black", stroke_width=8)

    # Linha 2 - logo abaixo, com SOMBRA PRETA atrás
    y2 = y1 + int(fnt_big.size * 0.95)
    for dx, dy in [(-shadow_offset, shadow_offset), (0, shadow_offset),
                   (shadow_offset, shadow_offset), (shadow_offset, 0),
                   (shadow_offset, -shadow_offset), (0, -shadow_offset),
                   (-shadow_offset, -shadow_offset), (-shadow_offset, 0)]:
        draw.text((x2 + dx, y2 + dy), line2, font=fnt_small, fill=shadow_color)
    draw.text((x2, y2), line2, font=fnt_small, fill=variant["line2_color"], stroke_fill="black", stroke_width=6, align="center")

    # Adicionar legenda "escuta, susto, moto" com fade no canto inferior
    if caption_fade:
        # Texto pequeno com fundo semitransparente que some visualmente
        draw_caption = get_font(36)
        caption = "ESCUTA / SUSTO / MOTO"
        bbox_c = draw.textbbox((0, 0), caption, font=draw_caption)
        cw = bbox_c[2] - bbox_c[0]
        ch = bbox_c[3] - bbox_c[1]
        
        caption_x = (THUMB_WIDTH - cw) // 2
        caption_y = THUMB_HEIGHT - 180  # 180px do final
        
        # Fundo com gradiente de opacidade (simula fade)
        caption_bg = Image.new('RGBA', (cw + 40, ch + 20), (0, 0, 0, 80))
        img_rgba = img.convert('RGBA')
        img_rgba.paste(caption_bg, (caption_x - 20, caption_y - 10), caption_bg)
        img = img_rgba.convert('RGB')
        
        draw2 = ImageDraw.Draw(img)
        draw2.text((caption_x, caption_y), caption, font=draw_caption, fill=(200, 200, 200), stroke_fill="black", stroke_width=2)

    # Logo no canto inferior direito (se existir)
    logo_path = BASE_DIR.parent / "Imagens" / "Logos" / "xracing-icon.png"
    if logo_path.exists():
        logo = Image.open(logo_path).convert("RGBA")
        logo = logo.resize((120, 120), Image.LANCZOS)
        img_w, img_h = img.size
        logo_x = img_w - logo.width - 40
        logo_y = img_h - logo.height - 40

        # Fundo circular preto para o logo
        mask = Image.new('L', (logo.width + 40, logo.height + 40), 0)
        draw_mask = ImageDraw.Draw(mask)
        draw_mask.ellipse((0, 0, logo.width + 40, logo.height + 40), fill=255)
        bg = Image.new('RGBA', (logo.width + 40, logo.height + 40), (0, 0, 0, 200))
        bg.paste(logo, (20, 20, 20 + logo.width, 20 + logo.height), logo.convert('RGBA'))
        img.paste(bg, (logo_x - 20, logo_y - 20), mask)

    return img


def generate_thumbnail_variant(frame_path: Path | None, video_name: str, phrase: str,
                                variant: dict, out_path: Path, dry_run: bool = False) -> None:
    """Gera uma thumbnail com frame de vídeo."""
    if dry_run:
        print(f"    thumbnail {variant['name']}: {out_path.name}")
        return

    if frame_path and frame_path.exists():
        base_img = Image.open(frame_path)
    else:
        # Fundo escuro sólido como fallback
        base_img = Image.new('RGB', (THUMB_WIDTH, THUMB_HEIGHT), (10, 10, 15))

    img = create_thumbnail(base_img, phrase, variant, caption_fade=True)
    img.save(out_path, quality=90, optimize=True)
    print(f"  thumbnail {variant['name']}: {out_path.name}")


def get_phrase_for_video(idx: int) -> str:
    """Retorna frase baseada no índice do vídeo para A/B testing."""
    return PHRASES[idx % len(PHRASES)]


def generate_thumbnails_for_video(mp4: Path, dry_run: bool = False) -> list[Path]:
    """Gera até 3 thumbnails para um vídeo."""
    outputs = []
    print(f"\n{mp4.name}:")

    # Extrair frame do pico do susto
    frame_path = None
    if not dry_run:
        frame_path = extract_peak_frame(mp4)
        if frame_path:
            print(f"  Frame extraído: {frame_path.name}")

    # Usar base_text do shorts_metadata ou gerar dinamicamente
    phrase = get_phrase_for_video(hash(mp4.name) % len(PHRASES))

    for v in VARIANTS:
        out = mp4.with_suffix(f".thumb_{v['name']}.jpg")
        generate_thumbnail_variant(frame_path, mp4.name, phrase, v, out, dry_run)
        outputs.append(out)

    # Limpar frame temporário
    if frame_path and frame_path.exists():
        frame_path.unlink(missing_ok=True)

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

    count = 0
    for mp4 in videos:
        if args.video and mp4.name != args.video:
            continue
        key = f"{mp4.stem}_thumbnails"
        print(f"\n{mp4.name}:")
        generate_thumbnails_for_video(mp4, dry_run=not do_run)
        if do_run:
            count += 1

    print(f"\n{'[dry-run]' if not do_run else ''}Total processado: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())