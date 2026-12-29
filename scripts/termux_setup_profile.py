#!/usr/bin/env python3
"""
Setup rapido profilo `phone_standalone` per Termux Android (solo Python 3 stdlib).
Scrive ESCLUSIVAMENTE dentro `--data-dir/config.json` senza toccare il profilo del PC.

Uso:
  python scripts/termux_setup_profile.py --ram-gb 8 --data-dir ./data_mobile
  python scripts/termux_setup_profile.py --ram-gb 12 --with-vision --data-dir ./data_mobile
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


def recommend_for_ram(ram_gb: float, with_vision: bool) -> dict[str, str]:
    if ram_gb <= 6:
        return {
            "profile": "zero_ai",
            "model_class": "zero_ai (con <= 6 GB Android occupa ~3-4 GB)",
            "ctx_size": "0",
            "vision_note": "Vision disattivata (RAM insufficiente).",
        }
    if ram_gb <= 8:
        return {
            "profile": "phone_standalone",
            "model_class": "1.5B-3B Q4_K_M (~1.2-2.0 GB RAM)",
            "ctx_size": "2048",
            "vision_note": "VLM ultra-compatto (LFM2.5-VL-450M / SmolVLM2) opzionale." if with_vision else "Vision disattivata (usa bozza manuale/dHash).",
        }
    if ram_gb <= 12:
        return {
            "profile": "phone_standalone",
            "model_class": "3B-4B Q4_K_M (~2.2-3.0 GB RAM)",
            "ctx_size": "4096",
            "vision_note": "VLM compatto (1.6B-2B + mmproj) fattibile per bozze rapide." if with_vision else "Vision disattivata.",
        }
    return {
        "profile": "phone_standalone",
        "model_class": "4B-7B Q4_K_M (sessioni brevi, attenzione calore/batteria)",
        "ctx_size": "4096",
        "vision_note": "VLM compatto supportato." if with_vision else "Vision disattivata.",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Genera config.json phone_standalone in --data-dir per Termux")
    ap.add_argument("--ram-gb", type=float, required=True, help="RAM fisica totale del telefono in GB")
    ap.add_argument("--with-vision", action="store_true", help="Abilita slot Vision compatto")
    ap.add_argument("--data-dir", required=True, help="Directory dati isolata (non tocca il PC)")
    ap.add_argument("--model-path", default="", help="Percorso opzionale al file .gguf")
    ap.add_argument("--mmproj-path", default="", help="Percorso opzionale al file mmproj .gguf")
    args = ap.parse_args()

    rec = recommend_for_ram(args.ram_gb, args.with_vision)
    data_dir = Path(args.data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = data_dir / "config.json"

    cfg = {
        "version": "2.0",
        "app": {"name": "AppHub Mobile", "bind_host": "127.0.0.1", "port": 8765, "auth_mode": "none_on_private"},
        "ai": {
            "mode": "zero_ai" if rec["profile"] == "zero_ai" else "android_phone",
            "provider": "none" if rec["profile"] == "zero_ai" else "llama_cpp",
            "base_url": "" if rec["profile"] == "zero_ai" else "http://127.0.0.1:8082",
            "model": Path(args.model_path).name if args.model_path else rec["model_class"],
            "whisper_enabled": False,
        },
        "ai_profiles": {
            "active": rec["profile"],
            "phone_standalone": {
                "base_url": "http://127.0.0.1:8082",
                "model": Path(args.model_path).name if args.model_path else rec["model_class"],
                "model_path": args.model_path,
                "mmproj_path": args.mmproj_path,
                "vision_enabled": bool(args.with_vision and rec["profile"] != "zero_ai"),
                "ctx_size": int(rec["ctx_size"]) if int(rec["ctx_size"]) > 0 else 2048,
            },
        },
        "decision_engine": {"enabled": True, "backend": "logits" if rec["profile"] != "zero_ai" else "rules", "fallback_to_rules": True},
    }
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    has_llama = shutil.which("llama-server") is not None
    print(f"[OK] Scritto {cfg_path}")
    print(f"Profilo consigliato: {rec['profile']} ({rec['model_class']})")
    print(f"Vision: {rec['vision_note']}")
    print(f"Check: python={sys.executable}, llama-server={'OK' if has_llama else 'assente'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
