#!/bin/bash
cd /home/pietro/XracingClips

# Ativar venv
source .venv/bin/activate

# Processar novos vídeos
.venv/bin/python youtube_uploader/auto_process_queue.py --run

# Agendar para publicação automática (4 slots/dia)
.venv/bin/python youtube_uploader/schedule_queue.py --run --yes

exit 0
