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

# Comentários-pergunta padronizados (rotacionam por vídeo)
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
    return {"answered_video_ids": [], "last_run": None, "daily_count": 0, "daily_date": None}


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2))


def get_daily_limit() -> int:
    """Retorna limite diário de comentários (50 unidades cada, 10k/dia = 200)."""
    return 200  # Seguro, deixa margem


def check_daily_limit(state: dict) -> bool:
    """Verifica se ainda há cota disponível hoje."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state.get("daily_date") != today:
        state["daily_date"] = today
        state["daily_count"] = 0
    return state["daily_count"] < get_daily_limit()


def use_daily_quota(state: dict, count: int = 1) -> None:
    """Consumir quota diária."""
    state["daily_count"] = state.get("daily_count", 0) + count


def get_published_videos(service, days: int = 7) -> list[dict]:
    """Busca vídeos publicados (não rascunhos) nos últimos N dias."""
    from googleapiclient.errors import HttpError

    results = []
    try:
        # Listar playlists de uploads
        playlists = service.playlists().list(
            part="id,contentDetails",
            mine=True,
            maxResults=1
        ).execute()

        if not playlists.get("items"):
            return results

        playlist_id = playlists["items"][0]["id"]

        # Buscar vídeos da playlist (máx 50 por chamada)
        next_page = None
        while len(results) < 100:  # limite razoável
            resp = service.playlistItems().list(
                part="snippet,contentDetails",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=next_page
            ).execute()

            cutoff = datetime.now(timezone.utc) - timedelta(days=days)

            for item in resp.get("items", []):
                video_id = item["contentDetails"]["videoId"]
                published_at = item["contentDetails"]["videoPublishedAt"]

                # Verificar se foi publicado recentemente
                try:
                    pub_ts = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
                    if pub_ts > cutoff:
                        title = item["snippet"]["title"]
                        privacy = item["snippet"].get("privacyStatus", "public")
                        # Só considerar vídeos publicados (não rascunhos)
                        if privacy in ["public", "unlisted"]:
                            results.append({
                                "video_id": video_id,
                                "title": title,
                                "published_at": published_at
                            })
                except:
                    pass

            next_page = resp.get("nextPageToken")
            if not next_page:
                break

    except HttpError as e:
        print(f"Erro ao buscar vídeos: {e}")

    return results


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
        # 403 = comments disabled ou vídeo privado
        # 404 = vídeo não encontrado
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
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="Executa respostas")
    ap.add_argument("--dry-run", action="store_true", help="Apenas simula")
    ap.add_argument("--max-comments", type=int, default=20, help="Máximo de comentários a responder/hora")
    args = ap.parse_args(argv)
    do_run = args.run and not args.dry_run

    if not do_run:
        print("[dry-run] Modo de simulação habilitado")

    # Carregar estado
    state = load_state()

    # Rate limiting: não rodar mais de 1 vez a cada 30 min
    if state.get("last_run"):
        last = datetime.fromisoformat(state["last_run"])
        since_last = datetime.now(timezone.utc) - last
        if since_last < timedelta(minutes=30):
            print(f"Última execução foi há {int(since_last.total_seconds() // 60)} min. Aguarde.")
            return 0

    # Checar cota diária
    if not check_daily_limit(state):
        print("Limite diário de comentários atingido. Voltaremos amanhã.")
        return 0

    # Autenticar
    try:
        service = up.get_service(interactive=False)
    except Exception as e:
        print(f"Erro de autenticação: {e}")
        return 1

    # Obter vídeos publicados recentemente
    video_list = get_published_videos(service, days=7)
    print(f"Vídeos publicados (últimos 7 dias): {len(video_list)}")

    if not video_list:
        print("Nenhum vídeo publicado recentemente.")
        return 0

    answered = 0
    for video_info in video_list[:10]:  # limitar a 10 vídeos por execução
        video_id = video_info["video_id"]
        title = video_info["title"][:50]
        print(f"\n  Video: {video_id} - {title}...")
        
        comments = fetch_comments(video_id, service, limit=25)

        if not comments:
            # Postar comentário-pergunta se não houver comentários
            if answered < args.max_comments:
                question = COMMENT_TEMPLATES[answered % len(COMMENT_TEMPLATES)]
                print(f"    Postando pergunta: {question[:40]}...")
                if do_run and post_comment(video_id, question, service):
                    use_daily_quota(state, 1)
                    answered += 1
                    # Marcar que já postou pergunta
                    answered_vids = state.get("question_posted", {})
                    answered_vids[video_id] = True
                    state["question_posted"] = answered_vids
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

            if reply_count == 0 and cid not in state.get("answered_comments", []):
                reply_template = REPLY_TEMPLATES[answered % len(REPLY_TEMPLATES)]
                reply_text = f"@{author} {reply_template}"
                print(f"    Responder a @{author}: {reply_text[:40]}...")
                if do_run and reply_to_comment(cid, reply_text, service):
                    state.setdefault("answered_comments", []).append(cid)
                    use_daily_quota(state, 1)
                    answered += 1

            state["last_run"] = datetime.now(timezone.utc).isoformat()

    if do_run:
        save_state(state)
        print(f"\nComentários respondidos/atributos: {answered}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())