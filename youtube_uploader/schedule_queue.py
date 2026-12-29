#!/usr/bin/env python3
"""Agenda Shorts prontos no YouTube nos horários configurados (padrão: 4x/dia).

Uso:
  .venv/bin/python schedule_queue.py --dry-run
  .venv/bin/python schedule_queue.py --run

Lê MP4 da pasta configurada (padrão: ../final), ignora os que já estão no
upload_state.json, agenda os pendentes com publishAt (privado + data/hora) e,
após sucesso, move/apaga o arquivo local conforme configuração.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import upload_shorts as up

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "schedule_config.json"
SCHEDULE_STATE_PATH = BASE_DIR / "schedule_state.json"

DEFAULT_CONFIG = {
    "videos_dir": "../final",
    "times": ["07:00", "12:00", "19:00"],
    "timezone": "-03:00",
    "start_date": None,
    "delete_after_schedule": True,
    "move_to_dir": "../trabalho/enviados",
    "default_privacy": "private",
    "category_id": "2",
    "description": None,
    "title_suffix": " #Shorts",
}


def load_config() -> dict[str, Any]:
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        cfg = {}
    merged = {**DEFAULT_CONFIG, **cfg}
    if not isinstance(merged.get("times"), list) or len(merged["times"]) == 0:
        raise up.ConfigError("schedule_config.json: 'times' precisa ser uma lista com pelo menos 1 horário.")
    norm_times = []
    for t in merged["times"]:
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(t).strip())
        if not m:
            raise up.ConfigError(f"Horário inválido: {t!r}. Use HH:MM.")
        hh, mm = int(m.group(1)), int(m.group(2))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise up.ConfigError(f"Horário inválido: {t!r}.")
        norm_times.append(f"{hh:02d}:{mm:02d}")
    merged["times"] = sorted(norm_times)
    tz = str(merged["timezone"]).strip()
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", tz)
    if not m:
        raise up.ConfigError("timezone inválido. Use formato -03:00 ou +00:00.")
    sign = 1 if m.group(1) == "+" else -1
    merged["tzinfo"] = timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))
    merged["tz_str"] = tz
    return merged


def load_schedule_state() -> dict[str, Any]:
    if not SCHEDULE_STATE_PATH.exists():
        return {"schema_version": 1, "last_scheduled_publish_at": None, "runs": []}
    return json.loads(SCHEDULE_STATE_PATH.read_text(encoding="utf-8"))


def save_schedule_state(state: dict[str, Any]) -> None:
    up.save_json(SCHEDULE_STATE_PATH, state)


def parse_local_dt(value: str, tzinfo: timezone) -> datetime:
    raw = value.strip()
    normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tzinfo)
    return dt.astimezone(tzinfo)


def next_slots(cfg: dict[str, Any], count: int, now: datetime) -> list[datetime]:
    tzinfo = cfg["tzinfo"]
    now_local = now.astimezone(tzinfo)
    state = load_schedule_state()
    last = state.get("last_scheduled_publish_at")
    if last:
        cursor = parse_local_dt(last, tzinfo)
        # começa no slot seguinte ao último agendado
        base_date = cursor.date()
        start_from_last = True
    else:
        start_date = cfg.get("start_date")
        if start_date:
            base_date = datetime.strptime(str(start_date), "%Y-%m-%d").date()
        else:
            base_date = now_local.date()
        start_from_last = False

    slots: list[datetime] = []
    day = base_date
    # gera slots a partir do dia base
    guard = 0
    while len(slots) < count and guard < 5000:
        guard += 1
        for t in cfg["times"]:
            hh, mm = map(int, t.split(":"))
            candidate = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tzinfo)
            if start_from_last and last:
                if candidate <= parse_local_dt(last, tzinfo):
                    continue
            # precisa estar no futuro (margem de 10 min)
            if candidate <= now_local + timedelta(minutes=10):
                continue
            slots.append(candidate)
            if len(slots) >= count:
                break
        day = day + timedelta(days=1)
    if len(slots) < count:
        raise up.ConfigError("Não consegui calcular slots suficientes; verifique a configuração.")
    return slots


def title_from_filename(filename: str, suffix: str) -> str:
    stem = Path(filename).stem
    # remove prefixo numérico comum: 01_nome -> nome
    stem = re.sub(r"^\d+[_\-\s]+", "", stem)
    stem = stem.replace("_", " ").replace("-", " ").strip()
    stem = re.sub(r"\s+", " ", stem)
    if not stem:
        stem = Path(filename).stem
    # capitaliza de forma simples, mantendo siglas curtas
    titled = stem[:1].upper() + stem[1:]
    title = (titled + suffix).strip()
    if len(title) > up.MAX_TITLE:
        title = title[: up.MAX_TITLE - 1].rstrip() + "…"
    return title


def discover_pending(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    videos_dir = (BASE_DIR / cfg["videos_dir"]).resolve() if not os.path.isabs(cfg["videos_dir"]) else Path(cfg["videos_dir"])
    if not videos_dir.exists():
        raise up.ConfigError(f"Pasta de vídeos não encontrada: {videos_dir}")
    state = up.load_state()
    uploads = state.get("uploads", {})
    defaults, metadata_videos = up.load_metadata()
    meta_by_file = {str(v.get("file")): v for v in metadata_videos if isinstance(v, dict)}
    default_desc = cfg.get("description") or defaults.get("description") or ""

    items: list[dict[str, Any]] = []
    for path in sorted(videos_dir.glob("*.mp4")):
        if path.name.startswith("."):
            continue
        digest = up.sha256_file(path)
        prev = uploads.get(path.name)
        if prev and prev.get("sha256") == digest:
            continue  # já enviado
        meta = meta_by_file.get(path.name, {})
        title = str(meta.get("title") or title_from_filename(path.name, str(cfg.get("title_suffix") or ""))).strip()
        description = str(meta.get("description") or default_desc).strip()
        tags = meta.get("tags") or []
        if not isinstance(tags, list):
            tags = []
        items.append({
            "file": path.name,
            "path": path,
            "title": title,
            "description": description,
            "tags": [str(t) for t in tags],
            "category_id": str(meta.get("category_id") or cfg.get("category_id") or up.DEFAULT_CATEGORY_ID),
            "privacy": "private",  # exigido pelo publishAt
            "sha256": digest,
            "size_bytes": path.stat().st_size,
        })
    return items


def plan_schedule(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    pending = discover_pending(cfg)
    if not pending:
        return []
    slots = next_slots(cfg, len(pending), datetime.now(timezone.utc))
    plan = []
    for item, slot in zip(pending, slots):
        entry = dict(item)
        entry["publish_at"] = slot.isoformat()
        entry["publish_at_local"] = slot.strftime("%Y-%m-%d %H:%M:%S %z")
        plan.append(entry)
    return plan


def print_plan(plan: list[dict[str, Any]], cfg: dict[str, Any]) -> None:
    if not plan:
        print("Nenhum vídeo pendente para agendar.")
        return
    print(f"Vídeos pendentes: {len(plan)}")
    print(f"Horários: {', '.join(cfg['times'])} ({cfg['tz_str']})")
    print(f"Após agendar: {'APAGAR arquivo' if cfg['delete_after_schedule'] else 'mover para ' + str(cfg['move_to_dir'])}")
    for e in plan:
        print(f"  - {e['file']}")
        print(f"    título: {e['title']}")
        print(f"    publica em: {e['publish_at_local']}")


def move_or_delete(path: Path, cfg: dict[str, Any]) -> str:
    if cfg.get("delete_after_schedule"):
        path.unlink(missing_ok=True)
        return "deleted"
    dest_dir = (BASE_DIR / cfg["move_to_dir"]).resolve() if not os.path.isabs(str(cfg["move_to_dir"])) else Path(cfg["move_to_dir"])
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    if dest.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = dest_dir / f"{path.stem}.{stamp}{path.suffix}"
    path.replace(dest)
    return str(dest)


def run(plan: list[dict[str, Any]], cfg: dict[str, Any], yes: bool) -> int:
    if not plan:
        print("Nada para agendar.")
        return 0
    print_plan(plan, cfg)
    print()
    if not yes:
        if not sys.stdin.isatty():
            raise up.ConfigError("Confirmação necessária. Rode com --yes em modo não interativo.")
        answer = input("Digite 'sim' para agendar esses uploads: ").strip().lower()
        if answer not in ("sim", "s", "yes", "y"):
            raise up.ConfigError("Cancelado pelo usuário.")

    service = up.get_service(interactive=True)
    failures = 0
    sched_state = load_schedule_state()
    for entry in plan:
        try:
            response = up.upload_one(service, entry)
        except Exception as exc:
            failures += 1
            msg = str(exc)
            print(f"  FALHA em {entry['file']}: {exc}", file=sys.stderr)
            # Limite diário do YouTube: para por aqui, mas não marca o job como erro.
            if "uploadLimitExceeded" in msg or "quotaExceeded" in msg:
                print("  Limite de upload do YouTube atingido. Vou tentar de novo na próxima execução.")
                failures = 0  # soft stop
            break
        up.record_upload(entry, response)
        disposition = move_or_delete(entry["path"], cfg)
        sched_state["last_scheduled_publish_at"] = entry["publish_at"]
        sched_state.setdefault("runs", []).append({
            "file": entry["file"],
            "video_id": response.get("id"),
            "publish_at": entry["publish_at"],
            "disposition": disposition,
            "at": datetime.now(timezone.utc).isoformat(),
        })
        save_schedule_state(sched_state)
        print(f"  Agendado: {entry['publish_at_local']} | arquivo: {disposition}")
    print()
    print(f"Concluído: {len(plan) - failures} agendado(s), {failures} falha(s).")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agenda Shorts da pasta nos horários configurados.")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o plano sem enviar.")
    parser.add_argument("--run", action="store_true", help="Envia e agenda no YouTube.")
    parser.add_argument("--yes", action="store_true", help="Confirma sem prompt.")
    args = parser.parse_args(argv)

    try:
        cfg = load_config()
        plan = plan_schedule(cfg)
    except up.ConfigError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    if args.run:
        try:
            return run(plan, cfg, args.yes)
        except up.ConfigError as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 2
    # default: dry-run
    print_plan(plan, cfg)
    if plan:
        print("\nDry-run: nada foi enviado. Use --run --yes para agendar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
