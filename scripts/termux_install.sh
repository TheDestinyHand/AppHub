#!/usr/bin/env bash
# AppHub — Installazione autonoma rapida su Android Termux (LF only)
set -euo pipefail

RAM_GB="${1:-8}"
DATA_DIR="${HOME}/apphub_data"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[AppHub Termux] Aggiornamento pacchetti base..."
pkg update -y && pkg install -y python git

python3 "${REPO_DIR}/scripts/termux_setup_profile.py" --ram-gb "${RAM_GB}" --data-dir "${DATA_DIR}"

cat > "${HOME}/start-apphub.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
cd "${REPO_DIR}"
HUB_DATA_DIR="${DATA_DIR}" ./scripts/termux_start_hub.sh
EOF
chmod +x "${HOME}/start-apphub.sh"

echo ""
echo "[OK] Installazione completata."
echo "1. Disattiva il risparmio batteria (Doze Mode) per Termux: Impostazioni -> App -> Termux -> Batteria -> Nessuna restrizione."
echo "2. Avvia con: ~/start-apphub.sh"
echo "3. Apri nel browser: http://127.0.0.1:8765/"
