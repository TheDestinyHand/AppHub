"""
Launcher portabile per MorningAI (Windows, Linux, macOS, Termux Android).
Uso:
  python start.py
  python start.py --data-dir ./profilo_test --config ./profilo_test/config.json --port 8766
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser(description="Avvio portabile MorningAI")
    ap.add_argument("--data-dir", default="", help="Directory dati isolata per profilo")
    ap.add_argument("--config", default="", help="Percorso config.json personalizzato")
    ap.add_argument("--port", type=int, default=0, help="Override porta HTTP")
    args = ap.parse_args()

    data_dir = Path(args.data_dir).resolve() if args.data_dir else (BASE_DIR / "data")
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "plugins").mkdir(parents=True, exist_ok=True)

    cfg_path = Path(args.config).resolve() if args.config else (data_dir / "config.json" if args.data_dir else BASE_DIR / "config.json")
    if not cfg_path.is_file():
        example = BASE_DIR / "config.example.json"
        if example.is_file():
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(example, cfg_path)
            print(f"[start.py] Creato config iniziale da template: {cfg_path}")

    cmd = [sys.executable, str(BASE_DIR / "morning_app.py")]
    if args.data_dir:
        cmd += ["--data-dir", str(data_dir)]
    if args.config or args.data_dir:
        cmd += ["--config", str(cfg_path)]
    if args.port > 0:
        cmd += ["--port", str(args.port)]

    port_display = args.port if args.port > 0 else 8765
    print(f"[start.py] Python: {sys.executable}")
    print(f"[start.py] Data dir: {data_dir}")
    print(f"[start.py] Config: {cfg_path}")
    print(f"[start.py] URL locale: http://127.0.0.1:{port_display}/")
    return subprocess.call(cmd, cwd=str(BASE_DIR))


if __name__ == "__main__":
    raise SystemExit(main())
