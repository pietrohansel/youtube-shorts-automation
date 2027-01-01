#!/usr/bin/env python3
"""Sincroniza thumbnails: cria arquivos thumb_{A,B,C}.jpg com ID do vídeo.

Uso:
  .venv/bin/python sync_thumbnails.py --variant=A

Isso cria arquivos thumb_A.jpg, thumb_B.jpg, thumb_C.jpg com o nome do ID
do vídeo agendado para cada thumbnail gerada.
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "upload_state.json"

# O diretório final está no mesmo nível que youtube_uploader/
# Se este script estiver sendo executado via symlink, usar o diretório real
FINAL_DIR = Path("/home/pietro/Automações/Xracing Clips/final")
if not FINAL_DIR.exists():
    FINAL_DIR = BASE_DIR.parent / "final"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["A", "B", "C"], required=True)
    args = ap.parse_args(argv)

    if not STATE_PATH.exists():
        print("upload_state.json não encontrado")
        return 1

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    uploads = state.get("uploads", {})

    if not FINAL_DIR.exists():
        print("Diretório final/ não encontrado")
        return 1

    # Encontrar thumbnails já geradas (não importa o nome)
    existing_thumbs = list(FINAL_DIR.glob(f"*.thumb_{args.variant}.jpg"))
    if not existing_thumbs:
        print(f"Nenhuma thumb_{args.variant}.jpg encontrada em final/")
        return 0

    # Usar a primeira como template
    template = existing_thumbs[0]
    print(f"Template: {template.name}")

    now = datetime.now(timezone.utc)
    created = 0

    for fname, info in uploads.items():
        video_id = info.get("video_id")
        publish_at = info.get("publish_at", "")

        if not video_id or not publish_at:
            continue

        try:
            scheduled = datetime.fromisoformat(publish_at)
            if scheduled > now:
                dest = FINAL_DIR / f"{video_id}.thumb_{args.variant}.jpg"
                if not dest.exists():
                    shutil.copy(template, dest)
                    print(f"Criado: {dest.name}")
                    created += 1
        except:
            pass

    print(f"\nTotal criados: {created}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())