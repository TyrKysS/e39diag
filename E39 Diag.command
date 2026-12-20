#!/bin/bash
# Double-click on a Mac to start the app. Closing this window stops it.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
# Kept outside the project, so a .venv copied from Windows does no harm.
export UV_PROJECT_ENVIRONMENT="$HOME/Library/Caches/e39diag/venv"
URL="http://127.0.0.1:8039"

finish() {
  echo
  read -r -p "Stiskni Enter a okno zavři. " _
  exit "$1"
}

if curl -s -m 2 "$URL/api/status" 2>/dev/null | grep -q '"simulated"'; then
  echo "Appka už běží, otevírám ji v prohlížeči."
  open "$URL"
  exit 0
fi
if ! command -v uv >/dev/null; then
  echo "Chybí program uv. Nainstaluj ho příkazem:  brew install uv"
  echo "(Nemáš-li Homebrew, návod je na https://docs.astral.sh/uv/)"
  finish 1
fi
if [ ! -f data/private/dde.json ]; then
  echo "Chybí složka data/private. Zkopíruj ji celou z Windows PC vedle tohoto souboru."
  finish 1
fi
echo "Spouštím E39 Diag. Poprvé je potřeba internet a chvíli to trvá."
echo "Ukončíš ji klávesami Ctrl+C."
uv run e39diag app "$@"
code=$?
[ "$code" -eq 0 ] || [ "$code" -eq 130 ] || finish "$code"
