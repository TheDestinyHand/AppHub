#!/usr/bin/env python3
"""Aggregatore statico stdlib per repo pubblico `AppHub-Community`."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def main() -> int:
    root = Path(".")
    profiles_dir = root / "profiles"
    profiles = []
    if profiles_dir.is_dir():
        for pf in sorted(profiles_dir.glob("*.json")):
            try:
                obj = json.loads(pf.read_text(encoding="utf-8"))
                if obj.get("format") == "apphub_social_v1":
                    profiles.append(obj)
            except Exception:
                continue
    out = {
        "format": "apphub_community_digest_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profiles_count": len(profiles),
        "profiles": profiles,
    }
    Path("community_digest.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Aggregated {len(profiles)} public profiles into community_digest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
