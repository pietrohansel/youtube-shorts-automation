#!/usr/bin/env python3
"""Upload Shorts para o YouTube via Data API v3 (OAuth desktop).

Fluxo seguro:
  1. `--dry-run` valida metadados e arquivos sem tocar no YouTube.
  2. `--auth` autoriza uma vez e salva o token local.
  3. `--upload` envia os arquivos ainda não enviados (privados por padrão).
  4. `--publish-at` (ou "publish_at" no JSON) agenda a publicação automática.

O escopo usado é somente `youtube.upload`. O token fica em token.json e nunca
deve ser compartilhado.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_VIDEOS_DIR = BASE_DIR.parent / "final"
ACTIVE_VIDEOS_DIR = BASE_DIR / "active_videos"
METADATA_PATH = BASE_DIR / "shorts_metadata.json"
CLIENT_SECRETS_PATH = BASE_DIR / "client_secret.json"
TOKEN_PATH = BASE_DIR / "token.json"
STATE_PATH = BASE_DIR / "upload_state.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

PRIVACY_CHOICES = ("private", "unlisted", "public")
DEFAULT_CATEGORY_ID = "2"  # Autos & Vehicles
MAX_TITLE = 100
MAX_DESCRIPTION = 5000
MAX_TAGS_TOTAL = 500


class ConfigError(Exception):
    """Erro de configuração/metadados que deve ser mostrado sem traceback."""


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"Arquivo não encontrado: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"JSON inválido em {path}: {exc}") from exc


def save_json(path: Path, data: dict[str, Any], mode: int = 0o600) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(tmp, mode)
    tmp.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_publish_at(value: str | None) -> str | None:
    """Valida ISO 8601 com timezone e devolve no formato aceito pelo YouTube."""
    if value is None or str(value).strip() == "":
        return None
    raw = str(value).strip()
    normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ConfigError(
            "publish_at inválido. Use ISO 8601 com timezone, por exemplo "
            "\"2026-12-21T18:00:00-03:00\"."
        ) from exc
    if parsed.tzinfo is None:
        raise ConfigError(
            "publish_at precisa ter timezone, por exemplo -03:00 ou Z."
        )
    return raw


def publish_at_in_future(value: str) -> bool:
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    return datetime.fromisoformat(normalized) > datetime.now(timezone.utc)


def resolve_videos_dir(raw_dir: str | None) -> Path:
    if raw_dir:
        return Path(raw_dir).expanduser().resolve()
    # Preferência: pasta com os 9 arquivos finais. Se só existirem cópias em
    # active_videos (usado para testes/dry-run), usa ela.
    if DEFAULT_VIDEOS_DIR.exists() and any(DEFAULT_VIDEOS_DIR.glob("*.mp4")):
        return DEFAULT_VIDEOS_DIR
    return ACTIVE_VIDEOS_DIR


def load_metadata() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = load_json(METADATA_PATH)
    videos = data.get("videos")
    if not isinstance(videos, list) or not videos:
        raise ConfigError("shorts_metadata.json precisa conter uma lista 'videos' não vazia.")
    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ConfigError("'defaults' em shorts_metadata.json precisa ser um objeto.")
    return defaults, videos


def select_videos(
    videos: list[dict[str, Any]], only: list[str] | None
) -> list[dict[str, Any]]:
    if not only:
        return videos
    selectors = [token.strip() for token in only if token.strip()]
    selected: list[dict[str, Any]] = []
    for item in videos:
        name = str(item.get("file", ""))
        if any(name == sel or name.startswith(sel) for sel in selectors):
            selected.append(item)
    if not selected:
        raise ConfigError(
            "Nenhum vídeo corresponde a --only " + ", ".join(selectors)
        )
    return selected


def build_plan(
    videos: list[dict[str, Any]],
    defaults: dict[str, Any],
    videos_dir: Path,
    *,
    privacy_override: str | None = None,
    publish_at_override: str | None = None,
    force: bool = False,
    require_future: bool = False,
) -> list[dict[str, Any]]:
    state = load_state()
    uploads = state.get("uploads", {})
    plan: list[dict[str, Any]] = []
    seen_files: set[str] = set()

    for index, item in enumerate(videos, start=1):
        if not isinstance(item, dict):
            raise ConfigError(f"Entrada #{index} de videos precisa ser um objeto.")
        filename = str(item.get("file", "")).strip()
        if not filename:
            raise ConfigError(f"Entrada #{index} sem campo 'file'.")
        if "/" in filename or "\\" in filename or filename in (".", ".."):
            raise ConfigError(f"'file' inválido: {filename!r}")
        if filename in seen_files:
            raise ConfigError(f"Arquivo duplicado nos metadados: {filename}")
        seen_files.add(filename)

        path = videos_dir / filename
        if not path.is_file():
            raise ConfigError(f"Arquivo não encontrado: {path}")

        title = str(item.get("title", "")).strip()
        description = str(item.get("description") or defaults.get("description") or "").strip()
        tags_raw = item.get("tags", [])
        if not title:
            raise ConfigError(f"{filename}: 'title' vazio.")
        if len(title) > MAX_TITLE:
            raise ConfigError(
                f"{filename}: título tem {len(title)} caracteres (máx. {MAX_TITLE})."
            )
        if len(description) > MAX_DESCRIPTION:
            raise ConfigError(
                f"{filename}: descrição tem {len(description)} caracteres (máx. {MAX_DESCRIPTION})."
            )
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ConfigError(f"{filename}: 'tags' precisa ser uma lista de strings.")
        tags = [t.strip() for t in tags_raw if t.strip()]
        tags_total = sum(len(t) for t in tags) + max(0, len(tags) - 1)
        if tags_total > MAX_TAGS_TOTAL:
            raise ConfigError(
                f"{filename}: tags somam {tags_total} caracteres (máx. {MAX_TAGS_TOTAL})."
            )

        category_id = str(item.get("category_id", defaults.get("category_id", DEFAULT_CATEGORY_ID)))
        privacy_status = (
            privacy_override
            or str(item.get("privacy", defaults.get("privacy", "private")))
        )
        if privacy_status not in PRIVACY_CHOICES:
            raise ConfigError(
                f"{filename}: privacy inválida {privacy_status!r}; use {PRIVACY_CHOICES}."
            )

        publish_at = normalize_publish_at(
            publish_at_override
            if publish_at_override is not None
            else item.get("publish_at")
        )
        if publish_at and privacy_status != "private":
            raise ConfigError(
                f"{filename}: publish_at exige privacy='private' (o YouTube "
                "torna o vídeo público no horário agendado)."
            )
        if publish_at and require_future and not publish_at_in_future(publish_at):
            raise ConfigError(
                f"{filename}: publish_at {publish_at} já passou. Use um horário futuro."
            )

        digest = sha256_file(path)
        previous = uploads.get(filename)
        already_uploaded = bool(
            previous
            and previous.get("sha256") == digest
            and not force
        )

        plan.append(
            {
                "file": filename,
                "path": path,
                "title": title,
                "description": description,
                "tags": tags,
                "category_id": category_id,
                "privacy": privacy_status,
                "publish_at": publish_at,
                "sha256": digest,
                "size_bytes": path.stat().st_size,
                "already_uploaded": already_uploaded,
                "previous_video_id": previous.get("video_id") if previous else None,
                "force": force,
            }
        )
    return plan


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"schema_version": 1, "uploads": {}}
    state = load_json(STATE_PATH)
    if not isinstance(state.get("uploads"), dict):
        state["uploads"] = {}
    return state


def video_body(entry: dict[str, Any]) -> dict[str, Any]:
    snippet: dict[str, Any] = {
        "title": entry["title"],
        "description": entry["description"],
        "categoryId": entry["category_id"],
    }
    if entry["tags"]:
        snippet["tags"] = entry["tags"]

    status: dict[str, Any] = {
        "privacyStatus": entry["privacy"],
        "selfDeclaredMadeForKids": False,
    }
    if entry.get("publish_at"):
        status["publishAt"] = entry["publish_at"]
    return {"snippet": snippet, "status": status}


def print_plan(plan: list[dict[str, Any]]) -> None:
    total_mb = sum(p["size_bytes"] for p in plan) / (1024 * 1024)
    print(f"Vídeos selecionados: {len(plan)} ({total_mb:.1f} MB)")
    for entry in plan:
        size_mb = entry["size_bytes"] / (1024 * 1024)
        status = "JÁ ENVIADO" if entry["already_uploaded"] else "PENDENTE"
        schedule = entry["publish_at"] or "-"
        print(
            f"  [{status}] {entry['file']} | {size_mb:.1f} MB | "
            f"privacidade={entry['privacy']} | agendar={schedule}"
        )
        print(f"    título: {entry['title']}")


def get_credentials(*, interactive: bool = True):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if TOKEN_PATH.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
        except Exception as exc:  # token corrompido/antigo
            if not interactive:
                raise ConfigError(
                    f"token.json inválido ({exc}). Rode `--auth` novamente."
                ) from exc
            creds = None
        if creds is not None:
            if creds.valid:
                return creds
            if creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except RefreshError as exc:
                    print(
                        "Token expirado/revogado (em modo Testing o refresh token "
                        "costuma expirar em ~7 dias). Vou pedir uma nova autorização.",
                        file=sys.stderr,
                    )
                    if not interactive:
                        raise ConfigError(
                            "Token expirado/revogado. Rode `--auth` novamente."
                        ) from exc
                else:
                    save_token(creds)
                    return creds

    if not interactive:
        raise ConfigError("Sem token válido. Rode `--auth` primeiro.")
    return authorize()


def save_token(creds) -> None:
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(TOKEN_PATH, 0o600)


def authorize():
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CLIENT_SECRETS_PATH.exists():
        raise ConfigError(
            f"Coloque o client_secret.json do Google Cloud em: {CLIENT_SECRETS_PATH}\n"
            "Veja o README.md para o passo a passo."
        )
    flow = InstalledAppFlow.from_client_secrets_file(
        str(CLIENT_SECRETS_PATH), SCOPES
    )
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
        open_browser=True,
    )
    save_token(creds)
    print(f"Autorização salva em {TOKEN_PATH} (permissão 600).")
    return creds


def get_service(*, interactive: bool = True):
    from googleapiclient.discovery import build

    creds = get_credentials(interactive=interactive)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload_one(service, entry: dict[str, Any]) -> dict[str, Any]:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(
        str(entry["path"]),
        mimetype="video/mp4",
        chunksize=4 * 1024 * 1024,
        resumable=True,
    )
    request = service.videos().insert(
        part="snippet,status",
        body=video_body(entry),
        media_body=media,
        notifySubscribers=True,
    )
    print(f"Enviando {entry['file']} ({entry['size_bytes'] / (1024 * 1024):.1f} MB)...")
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  progresso: {int(status.progress() * 100)}%")
    video_id = response["id"]
    print(f"  OK: https://www.youtube.com/shorts/{video_id}")
    return response


def record_upload(entry: dict[str, Any], response: dict[str, Any]) -> None:
    state = load_state()
    video_id = response["id"]
    state.setdefault("uploads", {})[entry["file"]] = {
        "video_id": video_id,
        "url": f"https://www.youtube.com/shorts/{video_id}",
        "watch_url": f"https://www.youtube.com/watch?v={video_id}",
        "title": entry["title"],
        "privacy": entry["privacy"],
        "publish_at": entry["publish_at"],
        "sha256": entry["sha256"],
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    state["last_updated"] = datetime.now(timezone.utc).isoformat()
    save_json(STATE_PATH, state)
    os.chmod(STATE_PATH, 0o600)


def cmd_list(plan: list[dict[str, Any]], state: dict[str, Any]) -> None:
    uploads = state.get("uploads", {})
    print(f"Metadados: {METADATA_PATH}")
    print(f"Pasta de vídeos: {plan[0]['path'].parent if plan else '(vazia)'}")
    print()
    for entry in plan:
        info = uploads.get(entry["file"])
        if entry["already_uploaded"] and info:
            print(
                f"[ENVIADO] {entry['file']} -> {info.get('url')} "
                f"(privacidade={info.get('privacy')}, agendado={info.get('publish_at') or '-'})"
            )
        else:
            print(f"[PENDENTE] {entry['file']} | {entry['title']}")


def confirm_or_abort(plan: list[dict[str, Any]], yes: bool) -> None:
    pending = [p for p in plan if not p["already_uploaded"]]
    if not pending:
        return
    goes_public = [
        p for p in pending if p["privacy"] == "public" or p.get("publish_at")
    ]
    if not goes_public or yes:
        return
    print()
    print("ATENÇÃO: estes vídeos serão publicados publicamente (agora ou no horário agendado):")
    for p in goes_public:
        when = p["publish_at"] or "imediatamente"
        print(f"  - {p['file']} -> {when}")
    if not sys.stdin.isatty():
        raise ConfigError(
            "Upload público/agendado em modo não interativo exige a flag --yes."
        )
    answer = input("Digite 'sim' para confirmar: ").strip().lower()
    if answer not in ("sim", "s", "yes", "y"):
        raise ConfigError("Upload cancelado pelo usuário.")


def cmd_upload(plan: list[dict[str, Any]], args: argparse.Namespace) -> int:
    pending = [p for p in plan if not p["already_uploaded"]]
    confirm_or_abort(plan, args.yes)
    if not pending:
        print("Nada para enviar: todos os vídeos selecionados já estão no upload_state.json.")
        return 0

    from googleapiclient.errors import HttpError

    try:
        service = get_service(interactive=True)
    except ConfigError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    failures = 0
    for entry in pending:
        try:
            response = upload_one(service, entry)
        except HttpError as exc:
            failures += 1
            status = getattr(exc.resp, "status", "?")
            print(f"  FALHA ({status}) em {entry['file']}: {exc}", file=sys.stderr)
            if str(status) == "403" and "quota" in str(exc).lower():
                print(
                    "  A cota diária de uploads pode ter acabado (100/dia por projeto, "
                    "reset à meia-noite do Pacífico).",
                    file=sys.stderr,
                )
            if str(status) == "401":
                print(
                    "  Autorização inválida/expirada. Rode `--auth` novamente.",
                    file=sys.stderr,
                )
                break
        except Exception as exc:
            failures += 1
            print(f"  FALHA em {entry['file']}: {exc}", file=sys.stderr)
        else:
            record_upload(entry, response)
            print(
                "  Registrado em upload_state.json. "
                f"Privacidade={entry['privacy']}"
                + (f", publicação agendada para {entry['publish_at']}" if entry["publish_at"] else "")
            )
    print()
    print(f"Concluído: {len(pending) - failures} enviado(s), {failures} falha(s).")
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Envia Shorts do Kinocut para o YouTube via Data API v3."
    )
    parser.add_argument("--auth", action="store_true", help="Faz login OAuth e salva token.json.")
    parser.add_argument("--upload", action="store_true", help="Envia os vídeos pendentes.")
    parser.add_argument("--dry-run", action="store_true", help="Só valida e mostra o plano (sem rede).")
    parser.add_argument("--list", action="store_true", help="Lista vídeos e status de upload.")
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="PREFIXO",
        help="Seleciona arquivos por prefixo/nome, ex.: --only 01 02 ou --only 09_top3.",
    )
    parser.add_argument(
        "--privacy",
        choices=PRIVACY_CHOICES,
        help="Sobrescreve a privacidade de todos os selecionados (padrão: private).",
    )
    parser.add_argument(
        "--publish-at",
        metavar="ISO8601",
        help=(
            "Agenda publicação automática para todos os selecionados, ex.: "
            "2026-12-21T18:00:00-03:00. Exige privacidade private."
        ),
    )
    parser.add_argument(
        "--videos-dir",
        help="Pasta dos MP4 (padrão: ../final, ou active_videos se ../final não tiver MP4).",
    )
    parser.add_argument("--force", action="store_true", help="Reenvia mesmo que o hash já esteja registrado.")
    parser.add_argument("--yes", action="store_true", help="Confirma automaticamente upload público/agendado.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        defaults, videos = load_metadata()
        videos = select_videos(videos, args.only)
        videos_dir = resolve_videos_dir(args.videos_dir)
        plan = build_plan(
            videos,
            defaults,
            videos_dir,
            privacy_override=args.privacy,
            publish_at_override=args.publish_at,
            force=args.force,
            require_future=False,
        )
    except ConfigError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    state = load_state()

    if args.list:
        cmd_list(plan, state)
        return 0

    if args.auth:
        try:
            authorize()
        except ConfigError as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.dry_run:
        print_plan(plan)
        print("\nDry-run OK: nenhum upload foi feito.")
        return 0

    if args.upload:
        # Revalida publish_at exigindo horário futuro só na hora de enviar.
        try:
            _, videos_all = load_metadata()
            videos = select_videos(videos_all, args.only)
            plan = build_plan(
                videos,
                defaults,
                videos_dir,
                privacy_override=args.privacy,
                publish_at_override=args.publish_at,
                force=args.force,
                require_future=True,
            )
        except ConfigError as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 2
        return cmd_upload(plan, args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
