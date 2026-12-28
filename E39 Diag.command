#!/bin/bash
# Double-click on a Mac to start the app. Closing this window stops it.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
# Kept outside the project, so a .venv copied from Windows does no harm.
export UV_PROJECT_ENVIRONMENT="$HOME/Library/Caches/e39diag/venv"
URL="http://127.0.0.1:8039"

finish() {
  echo
  read -r -p "Press Enter and close the window. " _
  exit "$1"
}

if curl -s -m 2 "$URL/api/status" 2>/dev/null | grep -q '"simulated"'; then
  echo "The app is already running, opening it in the browser."
  open "$URL"
  exit 0
fi
if ! command -v uv >/dev/null; then
  echo "The program uv is missing. Install it with:  brew install uv"
  echo "(Without Homebrew, see https://docs.astral.sh/uv/)"
  finish 1
fi
echo "Starting E39 Diag. The first start needs the internet and takes a while."
echo "Ctrl+C stops it."
uv run e39diag app "$@"
code=$?
[ "$code" -eq 0 ] || [ "$code" -eq 130 ] || finish "$code"
