"""
AppHub — Blueprint Personali Anonimizzati (`blueprint_manager.py`).
Formato `apphub_blueprint_v1` con allowlist rigorosa e backup automatico prima dell'import.
Solo Python 3 stdlib.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import morning_core as mc
import rules_engine
import social_shares


def export_blueprint(cfg: dict[str, Any], conn: sqlite3.Connection | None = None, *, name: str = "Il mio setup", description: str = "") -> dict[str, Any]:
    ap_file = mc.DATA_DIR / "appearance.json"
    appearance: dict[str, Any] = {}
    if ap_file.is_file():
        try:
            raw_ap = json.loads(ap_file.read_text(encoding="utf-8"))
            if isinstance(raw_ap, dict):
                for k in ("style", "theme", "accent", "custom_hex", "font_family", "density", "ai_tone", "home_blocks", "bottom_nav_order"):
                    if k in raw_ap:
                        appearance[k] = raw_ap[k]
        except Exception:
            pass

    plugins_state: dict[str, str] = {}
    ps_file = mc.DATA_DIR / "plugins_state.json"
    if ps_file.is_file():
        try:
            raw_ps = json.loads(ps_file.read_text(encoding="utf-8"))
            if isinstance(raw_ps, dict):
                for pid, st in raw_ps.items():
                    if isinstance(st, dict):
                        plugins_state[str(pid)] = str(st.get("season_status") or "active")
        except Exception:
            pass

    pack_ids: list[str] = []
    if conn is not None:
        try:
            tbl = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='installed_packs'").fetchone()
            if tbl:
                pack_ids = [str(r[0]) for r in conn.execute("SELECT pack_id FROM installed_packs ORDER BY pack_id ASC").fetchall()]
        except Exception:
            pass

    _ct, prof_json = social_shares.export_profile(cfg, include_feeds=True, fmt="json")
    public_feeds = json.loads(prof_json).get("feeds") or []
    rules = [{"id": r.get("id"), "enabled": bool(r.get("enabled"))} for r in rules_engine.load_rules()]

    return {
        "format": "apphub_blueprint_v1",
        "name": str(name or "Setup AppHub").strip()[:80],
        "description": str(description or "").strip()[:240],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "appearance": appearance,
        "plugins": plugins_state,
        "pack_ids": pack_ids,
        "rules": rules,
        "feeds": public_feeds,
    }


def import_blueprint(cfg_path: Path, data_dir: Path, bp: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(bp, dict) or bp.get("format") != "apphub_blueprint_v1":
        return {"ok": False, "error": "invalid_blueprint_format"}

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    bak_dir = data_dir / "backups" / f"pre_blueprint_{ts}"
    bak_dir.mkdir(parents=True, exist_ok=True)
    for fn in ("appearance.json", "local_rules.json", "plugins_state.json"):
        src = data_dir / fn
        if src.is_file():
            shutil.copy2(src, bak_dir / fn)

    applied: list[str] = []
    if isinstance(bp.get("appearance"), dict) and bp["appearance"]:
        ap_file = data_dir / "appearance.json"
        ap_file.parent.mkdir(parents=True, exist_ok=True)
        ap_file.write_text(json.dumps(bp["appearance"], indent=2, ensure_ascii=False), encoding="utf-8")
        applied.append("appearance")

    if isinstance(bp.get("rules"), list):
        cur_rules = rules_engine.load_rules()
        rmap = {str(r.get("id")): bool(r.get("enabled")) for r in bp["rules"] if isinstance(r, dict) and r.get("id")}
        for cr in cur_rules:
            if cr.get("id") in rmap:
                cr["enabled"] = rmap[cr["id"]]
        rules_engine.save_rules(cur_rules)
        applied.append("rules")

    feeds_added = 0
    if isinstance(bp.get("feeds"), list) and cfg_path.is_file():
        for f in bp["feeds"]:
            if isinstance(f, dict) and f.get("url"):
                res = social_shares.follow_feed(cfg_path, str(f["url"]), str(f.get("name") or ""), str(f.get("group") or "dev_build"))
                if res.get("ok") and not res.get("already_followed"):
                    feeds_added += 1
        if feeds_added:
            applied.append("feeds")

    return {"ok": True, "backup_dir": str(bak_dir), "applied": applied, "feeds_added": feeds_added}
