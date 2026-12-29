#!/usr/bin/env sh
# Wrapper minimale Linux / macOS / Termux Android per MorningAI
set -e
DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$DIR"
PY="$(command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "Errore: python3 non trovato." >&2
  exit 1
fi
exec "$PY" start.py "$@"
