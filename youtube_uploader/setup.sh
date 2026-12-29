#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! python3 -c "import venv" >/dev/null 2>&1; then
  echo "python3-venv não está disponível. Instale o pacote python3-venv e rode novamente." >&2
  exit 1
fi

python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo
echo "Ambiente pronto. Ative com: source .venv/bin/activate"
