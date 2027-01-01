#!/usr/bin/env python3
"""Define thumbnails automatizados para vídeos agendados.

Uso:
  .venv/bin/python set_thumbnail.py --variant=A   # usa thumb_A.jpg (azul)
  .venv/bin/python set_thumbnail.py --variant=B   # usa thumb_B.jpg (verde)  
  .venv/bin/python set_thumbnail.py --variant=C   # usa thumb_C.jpg (vermelho)
  .venv/bin/python set_thumbnail.py --list       # lista vídeos agendados

Requer escopo youtube.force-ssl (token já contém).
Rate limiting: max 10 thumbnails/10min (YouTube limit)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import upload_shorts as up
except ImportError:
    print("Execute a partir do diretório youtube_uploader/")
    sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "upload_state.json"

# O diretório final está no mesmo nível que youtube_uploader/
# Se este script estiver sendo executado via symlink, usar o diretório real
FINAL_DIR = Path("/home/pietro/Automações/Xracing Clips/final")
if not FINAL_DIR.exists():
    FINAL_DIR = BASE_DIR.parent / "final"

# Rate limiting: YouTube permite ~10 thumbnails a cada 10 minutos
MAX_PERIOD = 10  # thumbnails
RATE_WINDOW = 600  # 10 minutos em segundos
BACKOFF_BASE = 60  # 1 minuto entre tentativas após 429


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"uploads": {}}


def get_scheduled_videos(service) -> list:
    """Busca vídeos agendados que ainda não têm thumbnail definida."""
    from googleapiclient.errors import HttpError

    results = []
    try:
        page_token = None
        while True:
            resp = service.search().list(
                part="id,snippet",
                forUsername=None,
                relatedToVideoId=None,
                channelId=None,
                order="date",
                pageToken=page_token,
                maxResults=50,
            ).execute()

            for item in resp.get("items", []):
                if item.get("snippet", {}).get("scheduledTime"):
                    vid_id = item["id"]["videoId"]
                    results.append({
                        "video_id": vid_id,
                        "title": item.get("snippet", {}).get("title", ""),
                        "scheduled": item.get("snippet", {}).get("scheduledTime", ""),
                    })

            page_token = resp.get("nextPageToken")
            if not page_token:
                break
    except HttpError as e:
        print(f"Erro ao buscar vídeos: {e}")

    return results


def set_thumbnail(video_id: str, thumb_path: Path, service, dry_run: bool = False) -> bool:
    """Define thumbnail para um vídeo."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    import time

    if not thumb_path.exists():
        print(f"  Thumbnail não encontrado: {thumb_path}")
        return False

    if dry_run:
        print(f"  [dry-run] Setaria: {video_id} → {thumb_path.name}")
        return True

    # Rate limiting: verificar se já passamos do limite
    rate_state_path = BASE_DIR / "thumb_rate_state.json"
    rate_state = {"uploads": [], "last_reset": datetime.now(timezone.utc).isoformat()}
    if rate_state_path.exists():
        try:
            rate_state = json.loads(rate_state_path.read_text(encoding="utf-8"))
        except:
            pass

    now = datetime.now(timezone.utc)
    window_start = now - timedelta(seconds=RATE_WINDOW)

    # Limpar uploads fora da janela
    rate_state["uploads"] = [u for u in rate_state.get("uploads", []) 
                              if datetime.fromisoformat(u.get("timestamp", "")) > window_start]

    if len(rate_state["uploads"]) >= MAX_PERIOD:
        next_available = max([datetime.fromisoformat(u["timestamp"]) for u in rate_state["uploads"]] + [now])
        wait_sec = (next_available + timedelta(seconds=RATE_WINDOW) - now).total_seconds()
        print(f"  ⚠️ Rate limit atingido. Aguardar {int(wait_sec)}s...")
        time.sleep(max(10, wait_sec + 5))
        # Reset janela
        rate_state["uploads"] = []

    # Retry com backoff
    max_retries = 3
    for attempt in range(max_retries):
        try:
            media = MediaFileUpload(str(thumb_path), mimetype="image/jpeg")
            service.thumbnails().set(
                videoId=video_id,
                media_body=media
            ).execute()
            
            # Registrar upload
            rate_state.setdefault("uploads", []).append({
                "video_id": video_id,
                "timestamp": datetime.now(timezone.utc).isoformat()
            })
            rate_state_path.write_text(json.dumps(rate_state, ensure_ascii=False, indent=2))
            
            print(f"  ✓ Thumbnail definido: {thumb_path.name}")
            return True
        except HttpError as e:
            if e.resp.status == 429:  # Rate limit
                wait = BACKOFF_BASE * (2 ** attempt)  # Backoff exponencial
                print(f"  Rate limit ({e.resp.status}). Aguardar {wait}s...")
                time.sleep(wait)
            else:
                print(f"  ✗ Erro: {e}")
                return False
        except Exception as e:
            print(f"  ✗ Erro inesperado: {e}")
            return False
    
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["A", "B", "C", "D"], help="Variante da thumbnail")
    ap.add_argument("--list", action="store_true", help="Lista vídeos agendados")
    ap.add_argument("--dry-run", action="store_true", help="Apenas simula")
    ap.add_argument("--video-id", help="ID do vídeo específico")
    args = ap.parse_args(argv)

    if not args.variant and not args.list:
        ap.print_help()
        return 1

    # Carregar estado de uploads
    state = load_state()
    uploads = state.get("uploads", {})

    if args.list:
        print("Vídeos agendados (com prazo futuro):")
        now = datetime.now(timezone.utc)
        for fname, info in sorted(uploads.items(), key=lambda x: x[1].get("publish_at", "")):
            pub_at = info.get("publish_at", "")
            if pub_at:
                try:
                    scheduled = datetime.fromisoformat(pub_at)
                    if scheduled > now:
                        print(f"  {info.get('video_id')}: {info.get('title', '')[:50]}...")
                except:
                    pass
        return 0

    if not args.variant:
        print("Especifique --variant A, B, C ou D")
        return 1

    # Autenticar
    try:
        service = up.get_service(interactive=False)
    except Exception as e:
        print(f"Erro de autenticação: {e}")
        return 1

    # Processar
    processed = 0
    for fname, info in uploads.items():
        video_id = info.get("video_id")
        publish_at = info.get("publish_at", "")

        if not video_id or not publish_at:
            continue

        # Verificar se ainda não foi publicado
        try:
            scheduled = datetime.fromisoformat(publish_at)
            if scheduled > datetime.now(timezone.utc):
                # Procurar thumbnail pelo ID do vídeo
                thumb_file = FINAL_DIR / f"{video_id}.thumb_{args.variant}.jpg"
                
                if not thumb_file.exists():
                    thumb_file = FINAL_DIR / f"{fname.stem}.thumb_{args.variant}.jpg"
                
                if thumb_file.exists() and (args.video_id is None or args.video_id == video_id):
                    print(f"\n{fname}:")
                    if set_thumbnail(video_id, thumb_file, service, dry_run=args.dry_run):
                        processed += 1
                    if args.video_id == video_id:
                        break
                elif args.video_id == video_id:
                    print(f"Nenhuma thumbnail encontrada para {fname}")
        except Exception as e:
            if args.video_id:
                print(f"Erro: {e}")

    print(f"\nTotal definidos: {processed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())