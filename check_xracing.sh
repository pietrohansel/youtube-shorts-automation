#!/bin/bash
cd /home/pietro/XracingClips

echo "=== Xracing Clips - Status ==="

# Verifica vídeos pendentes
pending=$(ls final/*.mp4 2>/dev/null | wc -l)
echo "Vídeos em final/: $pending"

# Verifica estado de upload
uploaded=$(source youtube_uploader/.venv/bin/activate && python3 -c "import json; d=json.load(open('youtube_uploader/upload_state.json')); print(len(d.get('uploads',{})))" 2>/dev/null || echo '0')
echo "Vídeos já enviados: $uploaded"

echo ""
echo "Para processar e agendar agora, execute:"
echo "  cd /home/pietro/XracingClips"
echo "  source youtube_uploader/.venv/bin/activate"
echo "  python youtube_uploader/auto_process_queue.py --run"
echo "  python youtube_uploader/schedule_queue.py --run --yes"
