# YouTube Shorts Automation

Automação em Python para transformar uma fila de links de vídeos em Shorts verticais e agendar os uploads no YouTube.

## O que este projeto faz

1. Lê links de vídeo de uma fila (`pasta do youtube/fila/links.txt`).
2. Baixa a fonte com `yt-dlp`, extrai trechos e gera clipes verticais 9:16 com `ffmpeg` (`auto_process_queue.py`).
3. Envia/agenda os MP4 gerados no YouTube via **YouTube Data API v3** (`upload_shorts.py` e `schedule_queue.py`).
4. Pode rodar em Docker com um agendador diário (`docker/run_daily.py`) ou via systemd timer.

## Estrutura

```
.
├── docker/
│   ├── Dockerfile
│   └── run_daily.py
├── docker-compose.yml
├── pasta do youtube/
│   ├── README.txt
│   └── fila/
│       └── links.example.txt
└── youtube_uploader/
    ├── auto_process_queue.py
    ├── schedule_queue.py
    ├── upload_shorts.py
    ├── thumbnails.py           # ← novos: geração A/B/C de thumbnails
    ├── set_thumbnail.py        # ← novo: define thumbnails via API
    ├── engage_comments.py      # ← novos: respostas automáticas a comentários
    ├── schedule_config.json
    ├── shorts_metadata.example.json
    ├── requirements.txt
    ├── setup.sh
    └── README.md
```

Pastas criadas em tempo de execução (fora do Git): `final/`, `trabalho/`, `backups/`.

## Configurações otimizadas (dados de analytics)

### Horários de postagem
- **6:43, 14:29, 18:58, 22:30** (BRT) - baseado em heatmap de público ativo
- Editar em `youtube_uploader/schedule_config.json`

### Gancho/retensão
- `pre_seconds`: 5 (antes: 8) - susto começa antes do primeiro corte
- `skip_start_seconds`: 10 - evita vazamento inicial
- `cold_open_seconds`: 0 (ativar com `cold_open_enabled: True` para flash de susto no início)

### Títulos (templates variados)
- "MUITO GROSO! {title} 😱 #{n} #Shorts"
- "Quase bateu! 🚨 {title} #{n} #Shorts"
- "OLHA ISSO! 🔥 {title} #{n} #Shorts"

### Hashtags (nicho moto/trânsito)
- `#shorts #moto #sustosdemoto #motovlog #transito #duasrodas #duasrodasbrasil #pilotagemurbana`

## Requisitos

- Python 3.11+ e `ffmpeg`/`ffprobe`
- `yt-dlp` (instalado no Docker ou via `pip install yt-dlp`)
- Pillow para thumbnails (`pip install Pillow`)
- Um projeto no Google Cloud com a **YouTube Data API v3** ativada e um OAuth Client do tipo **Desktop app**
- Para resposta automática de comentários, escopo `youtube.force-ssl` (reauth)

## Instalação

```bash
cd youtube_uploader
bash setup.sh
.venv/bin/pip install Pillow -q  # opcional: thumbnails
```

Depois:

1. Salve o JSON do OAuth Client como `youtube_uploader/client_secret.json` (não versionar).
2. Copie o exemplo de metadados e edite para os seus vídeos:
   ```bash
   cp youtube_uploader/shorts_metadata.example.json youtube_uploader/shorts_metadata.json
   ```
3. Copie o exemplo de fila e adicione seus links:
   ```bash
   cp "pasta do youtube/fila/links.example.txt" "pasta do youtube/fila/links.txt"
   ```
4. Autorize o canal uma vez:
   ```bash
   cd youtube_uploader
   .venv/bin/python upload_shorts.py --auth
   ```

O passo a passo detalhado da API do YouTube está em [`youtube_uploader/README.md`](youtube_uploader/README.md).

## Uso rápido

```bash
cd youtube_uploader

# Validar metadados e arquivos sem enviar
.venv/bin/python upload_shorts.py --dry-run

# Processar a fila de links (baixar + gerar Shorts)
.venv/bin/python auto_process_queue.py --dry-run
.venv/bin/python auto_process_queue.py --run

# Gerar thumbnails A/B/C
.venv/bin/python thumbnails.py --run

# ⚠️ NOTA: Definição automática de thumbnails requer escopo 'youtube'
# Se der erro de permissão, use as thumbnails geradas manualmente:
# 1. Abra YouTube Studio → Conteúdo
# 2. Para cada vídeo agendado, carregue: final/{video_id}.thumb_A.jpg, thumb_B.jpg ou thumb_C.jpg
# 3. Variantes: A (dourado/vermelho), B (branco/laranja), C (laranja/fucsia)

# Agendar os Shorts da pasta final/ nos horários configurados
.venv/bin/python schedule_queue.py --dry-run
.venv/bin/python schedule_queue.py --run --yes

# Responder comentários (requer reauth com youtube.force-ssl)
.venv/bin/python engage_comments.py --run --max-comments 20

# Timer de comentários (executa a cada 30 min)
systemctl --user enable --now xracing-engage.timer
journalctl --user -u xracing-engage -f  # logs
```

## Systemd timer (local)

```bash
# Os scripts estão em /home/pietro/XracingClips/
systemctl --user enable --now xracing-check.timer
journalctl --user -u xracing-check -f  # logs
```

## Docker

O `docker-compose.yml` monta a pasta do projeto e executa o agendador diário (`docker/run_daily.py`). Antes de subir, garanta que existem `youtube_uploader/client_secret.json`, `youtube_uploader/token.json` e `youtube_uploader/shorts_metadata.json`.

```bash
docker compose up -d --build
docker compose logs -f
```

## Segurança e dados locais

Nunca versionar:

- `youtube_uploader/client_secret.json`
- `youtube_uploader/token.json`
- `youtube_uploader/shorts_metadata.json` (dados reais dos seus vídeos)
- `engage_state.json`, `thumbnail_state.json`, `upload_state.json`, `schedule_state.json`, `auto_process_state.json`, logs
- `pasta do youtube/fila/links.txt` real
- MP4s e arquivos em `final/`, `trabalho/` e `backups/`

O `.gitignore` já cobre esses arquivos. Use `shorts_metadata.example.json` e `links.example.txt` como modelos.

## Aviso

Use apenas conteúdo que você tenha direito de publicar. O uploader usa o escopo mínimo `youtube.upload` e não apaga, altera nem lê o canal além do necessário para enviar/agendar os vídeos.
