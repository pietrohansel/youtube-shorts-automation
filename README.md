# YouTube Shorts Automation

Automação em Python para transformar uma fila de links de vídeos em Shorts verticais e agendar os uploads no YouTube.

## O que este projeto faz

1. Lê links de vídeo de uma fila (`pasta do youtube/fila/links.txt`).
2. Baixa a fonte com `yt-dlp`, extrai trechos e gera clipes verticais 9:16 com `ffmpeg` (`auto_process_queue.py`).
3. Envia/agenda os MP4 gerados no YouTube via **YouTube Data API v3** (`upload_shorts.py` e `schedule_queue.py`).
4. Pode rodar em Docker com um agendador diário (`docker/run_daily.py`) ou via cron.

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
    ├── schedule_config.json
    ├── shorts_metadata.example.json
    ├── requirements.txt
    ├── setup.sh
    └── README.md
```

Pastas criadas em tempo de execução (fora do Git): `final/`, `trabalho/`, `backups/`.

## Requisitos

- Python 3.11+ e `ffmpeg`/`ffprobe`
- `yt-dlp` (instalado no Docker ou via `pip install yt-dlp`)
- Um projeto no Google Cloud com a **YouTube Data API v3** ativada e um OAuth Client do tipo **Desktop app**

## Instalação

```bash
cd youtube_uploader
bash setup.sh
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

# Agendar os Shorts da pasta final/ nos horários configurados
.venv/bin/python schedule_queue.py --dry-run
.venv/bin/python schedule_queue.py --run --yes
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
- `upload_state.json`, `schedule_state.json`, `auto_process_state.json`, logs
- `pasta do youtube/fila/links.txt` real
- MP4s e arquivos em `final/`, `trabalho/` e `backups/`

O `.gitignore` já cobre esses arquivos. Use `shorts_metadata.example.json` e `links.example.txt` como modelos.

## Aviso

Use apenas conteúdo que você tenha direito de publicar. O uploader usa o escopo mínimo `youtube.upload` e não apaga, altera nem lê o canal além do necessário para enviar/agendar os vídeos.
