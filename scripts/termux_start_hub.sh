#!/usr/bin/env bash
# MorningAI — Launcher standalone completo su Android Termux (Opzione B).
# Avvia il proxy lazy PID-only (`scripts/termux_llama_ondemand.py`) e l'Hub (`start.py`)
# con `termux-wake-lock` e chiusura pulita di entrambi i PID figli su EXIT/INT/TERM.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

MODEL_PATH="${MODEL_PATH:-}"
MODELS_DIR="${MODELS_DIR:-}"
MMPROJ_PATH="${MMPROJ_PATH:-}"
LLAMA_BIN="${LLAMA_BIN:-llama-server}"
HUB_DATA_DIR="${HUB_DATA_DIR:-${ROOT_DIR}/data_mobile}"
HUB_PORT="${HUB_PORT:-8765}"
AI_PORT="${AI_PORT:-8082}"
IDLE_TIMEOUT="${IDLE_TIMEOUT:-90}"
CTX_SIZE="${CTX_SIZE:-4096}"
THREADS="${THREADS:-0}"

PROXY_PID=""
HUB_PID=""
WAKELOCK_HELD=0

cleanup() {
  local code=$?
  echo "[termux_start_hub] Chiusura pulita dei processi..."
  if [[ -n "${HUB_PID}" ]] && kill -0 "${HUB_PID}" 2>/dev/null; then
    kill -TERM "${HUB_PID}" 2>/dev/null || true
    wait "${HUB_PID}" 2>/dev/null || true
  fi
  if [[ -n "${PROXY_PID}" ]] && kill -0 "${PROXY_PID}" 2>/dev/null; then
    kill -TERM "${PROXY_PID}" 2>/dev/null || true
    wait "${PROXY_PID}" 2>/dev/null || true
  fi
  if [[ "${WAKELOCK_HELD}" -eq 1 ]] && command -v termux-wake-unlock >/dev/null 2>&1; then
    termux-wake-unlock || true
  fi
  exit "${code}"
}
trap cleanup EXIT INT TERM

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
  WAKELOCK_HELD=1
fi

mkdir -p "${HUB_DATA_DIR}"

if [[ -n "${MODELS_DIR}" ]]; then
  if [[ ! -d "${MODELS_DIR}" ]]; then
    echo "[termux_start_hub] ERRORE: MODELS_DIR non trovato: ${MODELS_DIR}" >&2
    exit 1
  fi
  PROXY_ARGS=(
    "${ROOT_DIR}/scripts/termux_llama_ondemand.py"
    --host 127.0.0.1
    --port "${AI_PORT}"
    --llama-bin "${LLAMA_BIN}"
    --models-dir "${MODELS_DIR}"
    --ctx-size "${CTX_SIZE}"
    --idle-timeout "${IDLE_TIMEOUT}"
  )
  if [[ "${THREADS}" -gt 0 ]]; then
    PROXY_ARGS+=(--threads "${THREADS}")
  fi
  if [[ -n "${MMPROJ_PATH}" ]]; then
    PROXY_ARGS+=(--mmproj "${MMPROJ_PATH}")
  fi
  echo "[termux_start_hub] Avvio proxy AI multi-modello su http://127.0.0.1:${AI_PORT} (dir=${MODELS_DIR}, idle=${IDLE_TIMEOUT}s)"
  python3 "${PROXY_ARGS[@]}" &
  PROXY_PID=$!
elif [[ -n "${MODEL_PATH}" ]]; then
  if [[ ! -f "${MODEL_PATH}" ]]; then
    echo "[termux_start_hub] ERRORE: MODEL_PATH non trovato: ${MODEL_PATH}" >&2
    exit 1
  fi
  PROXY_ARGS=(
    "${ROOT_DIR}/scripts/termux_llama_ondemand.py"
    --host 127.0.0.1
    --port "${AI_PORT}"
    --llama-bin "${LLAMA_BIN}"
    --model "${MODEL_PATH}"
    --ctx-size "${CTX_SIZE}"
    --idle-timeout "${IDLE_TIMEOUT}"
  )
  if [[ "${THREADS}" -gt 0 ]]; then
    PROXY_ARGS+=(--threads "${THREADS}")
  fi
  if [[ -n "${MMPROJ_PATH}" ]]; then
    PROXY_ARGS+=(--mmproj "${MMPROJ_PATH}")
  fi
  echo "[termux_start_hub] Avvio proxy AI on-demand su http://127.0.0.1:${AI_PORT} (idle=${IDLE_TIMEOUT}s)"
  python3 "${PROXY_ARGS[@]}" &
  PROXY_PID=$!
else
  echo "[termux_start_hub] MODEL_PATH non impostato: avvio Hub in modalità zero_ai."
fi

echo "[termux_start_hub] Avvio MorningAI Hub su http://127.0.0.1:${HUB_PORT} (data=${HUB_DATA_DIR})"
python3 "${ROOT_DIR}/start.py" --data-dir "${HUB_DATA_DIR}" --port "${HUB_PORT}" &
HUB_PID=$!

# Attendi il primo processo che termina
while true; do
  if ! kill -0 "${HUB_PID}" 2>/dev/null; then
    echo "[termux_start_hub] Hub terminato."
    break
  fi
  if [[ -n "${PROXY_PID}" ]] && ! kill -0 "${PROXY_PID}" 2>/dev/null; then
    echo "[termux_start_hub] Proxy AI terminato."
    break
  fi
  sleep 1
done
