#!/usr/bin/env python3
"""Processa fila de links: baixa, gera Shorts automáticos e salva em final/.

Uso:
  .venv/bin/python auto_process_queue.py --dry-run
  .venv/bin/python auto_process_queue.py --run

Depois o schedule_queue.py (timer) agenda/publica os MP4 gerados.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LINKS_FILE = BASE_DIR.parent / "pasta do youtube" / "fila" / "links.txt"
WORK_DIR = BASE_DIR.parent / "trabalho" / "auto"
FINAL_DIR = BASE_DIR.parent / "final"
STATE_FILE = BASE_DIR / "auto_process_state.json"

CONFIG = {
    "clips_per_video": 3,
    "clip_seconds": 20,
    "pre_seconds": 5,
    "min_gap_seconds": 25,
    "skip_start_seconds": 10,
    "skip_end_seconds": 45,
    "captions_enabled": False,  # False = SEM legenda sobreposta na edição
    "caption_text": "SUSTO NA MOTO! 😱",
    "title_prefix": "Susto na moto",
    "cold_open_seconds": 0.0,  # 0 = desativado; 0.8–1.0 testado em A/B
    "cold_open_enabled": False,
}


def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str], *, check=True, capture=False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, text=True, capture_output=capture)


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"processed": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_links() -> list[str]:
    if not LINKS_FILE.exists():
        return []
    links = []
    for line in LINKS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        links.append(line)
    return links


def write_links(links: list[str]) -> None:
    header = "# Cole 1 link por linha. Linhas começando com # são ignoradas.\n# Exemplo:\n# https://www.youtube.com/watch?v=XXXXXXXXXXX\n"
    body = "".join(l + "\n" for l in links)
    LINKS_FILE.write_text(header + body, encoding="utf-8")


def ffprobe_duration(path: Path) -> float:
    p = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture=True)
    return float(p.stdout.strip())


def download(url: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    # get id first
    idp = run(["yt-dlp", "--no-playlist", "--print", "%(id)s", "--skip-download", url], capture=True)
    vid = idp.stdout.strip().splitlines()[-1]
    out = out_dir / f"{vid}.mp4"
    if out.exists() and out.stat().st_size > 100000:
        log(f"  download já existe: {out.name}")
        return out
    cmd = [
        "yt-dlp", "--no-playlist", "-f",
        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "-o", str(out_dir / "%(id)s.%(ext)s"),
        "--merge-output-format", "mp4",
        url,
    ]
    log(f"  baixando: {url}")
    run(cmd)
    # yt-dlp may choose different ext; find it
    candidates = sorted(out_dir.glob(f"{vid}.*"))
    for c in candidates:
        if c.suffix.lower() in {".mp4", ".mkv", ".webm"} and c.stat().st_size > 100000:
            if c != out:
                # normalize to mp4 path
                if c.suffix.lower() != ".mp4":
                    out = out_dir / f"{vid}.mp4"
                    run(["ffmpeg", "-v", "error", "-y", "-i", str(c), "-map_metadata", "-1", "-map_chapters", "-1", "-c", "copy", "-movflags", "+faststart", str(out)])
                else:
                    out = c
            return out
    raise RuntimeError(f"Download não encontrado para {vid}")


def remux_clean(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 100000:
        return dst
    # keep only first video + first audio, drop attached pic/data streams
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-i", str(src),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-c", "copy", "-movflags", "+faststart",
        str(dst),
    ]
    run(cmd)
    return dst


def detect_peaks(clean: Path, duration: float, cfg: dict) -> list[float]:
    import array, math, wave

    wav = clean.with_suffix(".wav")
    if not wav.exists():
        run(["ffmpeg", "-v", "error", "-y", "-i", str(clean), "-ac", "1", "-ar", "16000", "-vn", str(wav)])
    with wave.open(str(wav), "rb") as wf:
        nframes = wf.getnframes()
        sr = wf.getframerate()
        data = wf.readframes(nframes)
    audio = array.array("h")
    audio.frombytes(data[: (len(data) // 2) * 2])
    if len(audio) == 0:
        return [duration / 2]
    win = sr
    n = len(audio) // win
    if n < 3:
        return [duration / 2]
    rms = []
    for i in range(n):
        chunk = audio[i * win:(i + 1) * win]
        s = 0.0
        for v in chunk:
            fv = float(v)
            s += fv * fv
        rms.append(math.sqrt(s / len(chunk)) + 1e-9)
    lo, hi = min(rms), max(rms)
    span = (hi - lo) + 1e-9
    rms = [(v - lo) / span for v in rms]

    skip_start = int(cfg["skip_start_seconds"])
    skip_end = max(skip_start + 1, n - int(cfg["skip_end_seconds"]))
    candidates = []
    for i in range(skip_start, min(skip_end, n)):
        deriv = (rms[i + 1] - rms[i - 1]) if 0 < i < n - 1 else 0.0
        score = rms[i] + 0.3 * deriv
        candidates.append((score, i))
    candidates.sort(reverse=True)

    picked: list[int] = []
    min_gap = int(cfg["min_gap_seconds"])
    for score, idx in candidates:
        if all(abs(idx - p) >= min_gap for p in picked):
            picked.append(idx)
        if len(picked) >= int(cfg["clips_per_video"]):
            break
    picked.sort()
    if not picked:
        usable_start = cfg["skip_start_seconds"]
        usable_end = max(usable_start + cfg["clip_seconds"], duration - cfg["skip_end_seconds"])
        span2 = usable_end - usable_start
        count = int(cfg["clips_per_video"])
        for k in range(count):
            picked.append(int(usable_start + span2 * (k + 0.5) / count))
    return [float(p) for p in picked]


def make_clip(clean: Path, start: float, duration: float, caption: str, out: Path,
              cold_open: float = 0.0, captions_enabled: bool = False) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    # escape for drawtext
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace("%", "\\%")

    vf = "scale=-2:1920,crop=1080:1920"
    if captions_enabled and caption:
        txt = esc(caption)
        vf += (
            f",drawtext=text='{txt}':font='DejaVu Sans':fontcolor=yellow:fontsize=72:"
            "borderw=4:bordercolor=black:shadowcolor=black@0.6:shadowx=2:shadowy=2:"
            "x=(w-text_w)/2:y=h*0.72"
        )
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
        "-i", str(clean),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        "-pix_fmt", "yuv420p",
        str(out),
    ]
    if cold_open and cold_open > 0:
        # cold-open: extrair um flash rápido do pico (antes do susto) e colocar no início
        flash_dur = min(0.8, duration)  # flash máximo 0.8s
        tmp1 = out.with_suffix(".part1.mp4")
        tmp_flash = out.with_suffix(".flash.mp4")
        tmp_out = out.with_suffix(".tmp.mp4")
        # extrair o trecho normal com drawtext
        run(cmd)
        # extrair flash: 0.5–1.5s antes do início do clique (momento do susto)
        flash_start = max(0, start + 1.0)
        run([
            "ffmpeg", "-v", "error", "-y",
            "-ss", f"{flash_start:.3f}", "-t", f"{flash_dur:.3f}",
            "-i", str(clean),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            str(tmp_flash),
        ])
        # concatenar: flash + clip normal
        concat_list = out.parent / "concat_list.txt"
        concat_list.write_text(f"file '{tmp1}'\nfile '{tmp_flash}'\n", encoding="utf-8")
        run([
            "ffmpeg", "-v", "error", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy", str(tmp_out),
        ])
        tmp_out.replace(out)
        # limpar temporários
        for t in [tmp1, tmp_flash, concat_list]:
            t.unlink(missing_ok=True)
    else:
        run(cmd)


def normalize_audio_inplace(path: Path) -> None:
    # two-pass loudnorm; on failure keep original
    tmp = path.with_suffix(".norm.mp4")
    try:
        p1 = run([
            "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-"
        ], capture=True)
        m = re.search(r"\{[\s\S]*?\"input_i\"[\s\S]*?\}", p1.stderr)
        if not m:
            return
        d = json.loads(m.group(0))
        af = (
            "loudnorm=I=-14:TP=-1.5:LRA=11:"
            f"measured_I={d['input_i']}:measured_TP={d['input_tp']}:"
            f"measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}:"
            f"offset={d['target_offset']}:linear=true:print_format=summary"
        )
        run([
            "ffmpeg", "-v", "error", "-y", "-i", str(path),
            "-map", "0:v:0", "-map", "0:a:0?",
            "-map_metadata", "-1", "-map_chapters", "-1",
            "-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart", str(tmp)
        ])
        if tmp.exists() and tmp.stat().st_size > 10000:
            tmp.replace(path)
    except Exception as e:
        log(f"    aviso: normalização falhou ({e}); mantendo áudio original")
        if tmp.exists():
            tmp.unlink()


def video_title(url: str, src: Path) -> str:
    try:
        p = run(["yt-dlp", "--no-playlist", "--print", "%(title)s", "--skip-download", url], capture=True, check=False)
        t = (p.stdout or "").strip().splitlines()[-1].strip()
        return t or src.stem
    except Exception:
        return src.stem


def register_metadata(outputs: list[Path], source_title: str, cfg: dict) -> None:
    meta_path = BASE_DIR / "shorts_metadata.json"
    if not meta_path.exists():
        return
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    videos = meta.setdefault("videos", [])
    existing = {v.get("file") for v in videos if isinstance(v, dict)}
    changed = False
    # templates de título variados
    title_templates = [
        "MUITO GROSO! {title} 😱 #{num} #Shorts",
        "Quase bateu! 🚨 {title} #{num} #Shorts",
        "OLHA ISSO! 🔥 {title} #{num} #Shorts",
        "Ele perguntou se tava filmando… e esqueceu da curva 🤣 {title} #{num} #Shorts",
    ]
    # hashtags otimizadas (nicho moto/trânsito)
    default_tags = ["moto", "sustosdemoto", "motovlog", "transito", "shorts", "duasrodas", "duasrodasbrasil", "pilotagemurbana"]

    for i, out in enumerate(outputs, start=1):
        if out.name in existing:
            continue
        base = source_title.strip() or "Susto na moto"
        # limitar base a 45 chars para ajustar no título
        if len(base) > 45:
            base = base[:45].rsplit(" ", 1)[0] + "..."
        title_tmpl = title_templates[(i - 1) % len(title_templates)]
        title = title_tmpl.format(title=base, num=i)
        if len(title) > 100:
            title = f"Susto na moto 😱 #{i} #Shorts"
        videos.append({
            "file": out.name,
            "title": title,
            "description": meta.get("defaults", {}).get("description") or "Sustos de moto. #shorts",
            "tags": default_tags,
            "publish_at": None
        })
        changed = True
    if changed:
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log(f"  metadata atualizada: {meta_path.name}")


def process_url(url: str, cfg: dict, *, do_run: bool) -> list[Path]:
    dl_dir = WORK_DIR / "downloads"
    src = download(url, dl_dir)
    vid = src.stem
    clean = remux_clean(src, WORK_DIR / "clean" / f"{vid}.clean.mp4")
    duration = ffprobe_duration(clean)
    log(f"  duração: {duration:.1f}s")
    source_title = video_title(url, src)
    log(f"  título fonte: {source_title}")

    peaks = detect_peaks(clean, duration, cfg)
    log(f"  picos escolhidos (s): {[round(p,1) for p in peaks]}")

    outputs: list[Path] = []
    clip_dur = float(cfg["clip_seconds"])
    pre = float(cfg["pre_seconds"])
    for i, peak in enumerate(peaks, start=1):
        start = max(0.0, peak - pre)
        if start + clip_dur > duration:
            start = max(0.0, duration - clip_dur)
        out = FINAL_DIR / f"auto_{vid}_{i:02d}.mp4"
        if out.exists() and out.stat().st_size > 10000:
            log(f"  já existe: {out.name}")
            outputs.append(out)
            continue
        log(f"  gerando clip {i}/{len(peaks)}: start={start:.1f}s dur={clip_dur:.1f}s -> {out.name}")
        if do_run:
            make_clip(clean, start, clip_dur, str(cfg["caption_text"]), out,
                      captions_enabled=bool(cfg.get("captions_enabled", False)))
            normalize_audio_inplace(out)
            size = out.stat().st_size / (1024 * 1024)
            log(f"    ok: {size:.1f} MB")
        outputs.append(out)
    if do_run and outputs:
        register_metadata(outputs, source_title, cfg)
    return outputs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="Executa de verdade")
    ap.add_argument("--dry-run", action="store_true", help="Só mostra o que faria")
    ap.add_argument("--max-links", type=int, default=None, help="Limite máximo de links a processar")
    args = ap.parse_args(argv)
    do_run = args.run
    if not args.run and not args.dry_run:
        ap.print_help()
        return 0

    links = read_links()
    if not links:
        log("Nenhum link na fila.")
        return 0

    state = load_state()
    remaining: list[str] = []
    processed_count = 0
    for url in links:
        if args.max_links and processed_count >= args.max_links:
            log(f"\nLímite de {args.max_links} links atingido; parando.")
            break
        log(f"\nLink: {url}")
        if url in state.get("processed", {}):
            log("  já processado; removendo da fila")
            continue
        try:
            outputs = process_url(url, CONFIG, do_run=do_run)
            if do_run:
                processed_count += 1
                state.setdefault("processed", {})[url] = {
                    "outputs": [str(p) for p in outputs],
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                }
                save_state(state)
                log(f"  concluído ({processed_count}/{len(links)}); link removido da fila")
            else:
                log("  dry-run: link NÃO removido")
                remaining.append(url)
        except Exception as e:
            log(f"  ERRO: {e}")
            remaining.append(url)

    if do_run:
        # keep only links that failed / were not processed
        write_links(remaining)
        log(f"\nFila atualizada. Restantes: {len(remaining)}")
    else:
        log("\nDry-run: nada foi baixado/gerado/removido.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
