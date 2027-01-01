#!/usr/bin/env python3
"""Responde automaticamente aos comentários do YouTube Shorts.

Uso:
  .venv/bin/python engage_comments.py --dry-run
  .venv/bin/python engage_comments.py --run

Requer escopo youtube.force-ssl (reauth com --auth).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import upload_shorts as up
except ImportError:
    print("Execute a partir do diretório youtube_uploader/")
    sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "engage_state.json"

# Comentários-pergunta padronizados (rotacionam)
COMMENT_TEMPLATES = [
    "Qual foi o susto mais assustador? 👇",
    "Você também teve um susto assim! Comenta aí!",
    "Assistiu até o final? Conta pra mim nos comentários!",
    "Nivelou a adrenalina! Quantos sustos você levou?",
    "Esse susto te deixou de mal? Fazemos mais vídeos assim!",
]

# Respostas automáticas (respostas a respostas)
REPLY_TEMPLATES = [
    "Valeu! Ficou top! 😱",
    "Que legal que curtiu! Continue comigo!",
    "Sustos são bestais, né? Assiste mais!",
    "Acertou! Foi mesmo assim!",
    "Obrigado pelo feedback! Curtiu o próximo?",
]


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except:
            pass
    return {"answered_video_ids": [], "last_run": None}


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2))


def get_recent_videos(days: int = 2) -> list[str]:
    """Retorna lista de video_ids publicados nos últimos N dias."""
    state_path = BASE_DIR / "upload_state.json"
    if not state_path.exists():
        return []
    state = json.loads(state_path.read_text(encoding="utf-8"))
    uploads = state.get("uploads", {})
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    result = []
    for fname, info in uploads.items():
        try:
            published = datetime.fromisoformat(info.get("uploaded_at", ""))
            if published.replace(tzinfo=timezone.utc) > cutoff:
                result.append(info.get("video_id"))
        except:
            pass
    return result


def fetch_comments(video_id: str, service, limit: int = 25):
    """Busca comentários de um vídeo."""
    from googleapiclient.errors import HttpError
    try:
        results = service.commentThreads().list(
            videoId=video_id,
            part="snippet",
            maxResults=limit,
            order="relevance"
        ).execute()
        return results.get("items", [])
    except HttpError as e:
        print(f"    Erro ao buscar comentários: {e}")
        return []


def post_comment(video_id: str, text: str, service) -> bool:
    """Posta um comentário."""
    from googleapiclient.errors import HttpError
    try:
        service.comments().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {"snippet": {"textOriginal": text}}
                }
            }
        ).execute()
        return True
    except HttpError as e:
        print(f"    Erro ao postar comentário: {e}")
        return False


def reply_to_comment(parent_id: str, text: str, service) -> bool:
    """Responde a um comentário."""
    from googleapiclient.errors import HttpError
    try:
        service.comments().insert(
            part="snippet",
            body={
                "snippet": {
                    "parentId": parent_id,
                    "textOriginal": text
                }
            }
        ).execute()
        return True
    except HttpError as e:
        print(f"    Erro ao responder: {e}")
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="Executa respostas")
    ap.add_argument("--dry-run", action="store_true", help="Apenas simula")
    ap.add_argument("--max-comments", type=int, default=20, help="Máximo de comentários a responder/dia")
    args = ap.parse_args(argv)
    do_run = args.run and not args.dry_run

    if not do_run:
        print("[dry-run] Modo de simulação habilitado")

    # Carregar estado
    state = load_state()
    if state.get("last_run"):
        last = datetime.fromisoformat(state["last_run"])
        since_last = datetime.now(timezone.utc) - last
        if since_last < timedelta(hours=1):
            print("Última execução foi há menos de 1h. Aguarde.")
            return 0

    # Obter vídeos recentes
    recent_ids = get_recent_videos(2)
    if not recent_ids:
        print("Nenhum vídeo recente encontrado.")
        return 0

    print(f"Vídeos recentes: {len(recent_ids)}")

    # Autenticar
    try:
        service = up.get_service(interactive=False)
    except Exception as e:
        print(f"Erro de autenticação: {e}")
        print("Faça reauth: python upload_shorts.py --auth")
        return 1

    answered = 0
    for vid in recent_ids:
        print(f"\n  Video: {vid}")
        comments = fetch_comments(vid, service, limit=25)

        if not comments:
            # Postar comentário-pergunta se não houver comentários
            if answered < args.max_comments:
                question = COMMENT_TEMPLATES[answered % len(COMMENT_TEMPLATES)]
                print(f"    Postando pergunta: {question[:40]}...")
                if do_run and post_comment(vid, question, service):
                    unanswered = state.get("answered_video_ids", [])
                    if vid not in unanswered:
                        unanswered.append(vid)
                        state["answered_video_ids"] = unanswered
                        answered += 1
            continue

        # Responder aos comentários não respondidos
        for item in comments:
            if answered >= args.max_comments:
                break
            comment = item["snippet"]["topLevelComment"]
            cid = comment["id"]
            author = comment["snippet"]["authorDisplayName"]
            text = comment["snippet"]["textDisplay"]

            # Verificar se já foi respondido
            reply_count = comment.get("snippet", {}).get("authorReplyCount", 0)

            if reply_count == 0 and not any(cid.startswith(a) for a in state.get("answered_comments", [])):
                reply_template = REPLY_TEMPLATES[answered % len(REPLY_TEMPLATES)]
                reply_text = f"@{author} {reply_template}"
                print(f"    Responder a @{author}: {reply_text[:40]}...")
                if do_run and reply_to_comment(cid, reply_text, service):
                    state.setdefault("answered_comments", []).append(cid)
                    answered += 1

            state["last_run"] = datetime.now(timezone.utc).isoformat()

    if do_run:
        save_state(state)
        print(f"\nComentários respondidos: {answered}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())