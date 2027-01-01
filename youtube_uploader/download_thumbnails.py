#!/usr/bin/env python3
"""Baixa thumbnails dos vídeos agendados para revisão.

Uso:
  .venv/bin/python download_thumbnails.py --variant=A

Isso baixa as thumbnails para review - você pode escolher a melhor
e colocar manualmente no YouTube Studio.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

try:
    import upload_shorts as up
except ImportError:
    print("Execute a partir do diretório youtube_uploader/")
    exit(1)

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "upload_state.json"


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"uploads": {}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["A", "B", "C"], required=True)
    args = ap.parse_args(argv)

    state = load_state()
    uploads = state.get("uploads", {})

    try:
        service = up.get_service(interactive=False)
    except Exception as e:
        print(f"Erro de autenticação: {e}")
        return 1

    final_dir = BASE_DIR.parent / "final"
    final_dir.mkdir(exist_ok=True)

    now = datetime.now(timezone.utc)
    count = 0

    for fname, info in uploads.items():
        video_id = info.get("video_id")
        publish_at = info.get("publish_at", "")

        if not video_id or not publish_at:
            continue

        try:
            scheduled = datetime.fromisoformat(publish_at)
            if scheduled > now:
                # Check if local thumb exists
                thumb_file = final_dir / f"{video_id}.thumb_{args.variant}.jpg"
                if thumb_file.exists():
                    size_kb = thumb_file.stat().st_size / 1024
                    print(f"{video_id}: {thumb_file.name} ({size_kb:.0f}KB)")
                    count += 1
                else:
                    print(f"{video_id}: sem thumbnail local")
        except:
            pass

    print(f"\nTotal: {count} thumbnails")
    print(f"\nPara definir manualmente:\n1. Acesse YouTube Studio → Conteúdo\n2. Clique em cada vídeo agendado\n3. Carregue a thumbnail desejada (A, B ou C)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())