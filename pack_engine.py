"""
AppHub / MorningAI — Motore Pacchetti v1 (`pack_engine.py`).
Formato esteso `apphub_pack_v1` (retrocompatibile con `morningai_pack_v1`).
Solo Python 3 stdlib, zero eval/exec, periodo di prova 7gg e memoria scarti `discard_memory`.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import algo_engine
import morning_core as mc

VALID_DOMAINS = (
    "news_feeds", "cucina", "progetti", "film_serie", "libri",
    "backlog_giochi", "palestra", "orto", "armadio", "routine",
)
VALID_STATUSES = ("active", "paused", "trial")
VALID_POLLING = ("daily", "weekly", "manual")
VALID_REASONS = ("rumoroso", "fuori_tempo", "costoso", "non_interessa", "altro")
MAX_PACK_BYTES = 2 * 1024 * 1024

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS installed_packs (
    pack_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    version TEXT NOT NULL DEFAULT '1.0.0',
    source TEXT NOT NULL DEFAULT 'custom_local',
    status TEXT NOT NULL DEFAULT 'active',
    trial_ends_at TEXT DEFAULT NULL,
    polling_tier TEXT NOT NULL DEFAULT 'daily',
    size_kb REAL NOT NULL DEFAULT 0,
    items_count INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    installed_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_opened_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS discard_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    item_key TEXT NOT NULL,
    display_title TEXT NOT NULL DEFAULT '',
    reason_tag TEXT NOT NULL DEFAULT 'altro',
    created_at TEXT NOT NULL,
    UNIQUE(domain, item_key)
);
"""


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _norm_key(val: str) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip().lower()).rstrip("/")


def _row_to_pack(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    try:
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
    except Exception:
        d["payload"] = {}
    return d


def add_discard_memory(conn: sqlite3.Connection, domain: str, item_key: str, display_title: str = "", reason_tag: str = "altro") -> dict[str, Any]:
    ensure_tables(conn)
    rt = reason_tag if reason_tag in VALID_REASONS else "altro"
    nk = _norm_key(item_key)
    if not nk:
        return {"ok": False, "error": "item_key_required"}
    now = mc.utc_now_iso()
    conn.execute(
        """
        INSERT INTO discard_memory(domain, item_key, display_title, reason_tag, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(domain, item_key) DO UPDATE SET
            display_title=excluded.display_title,
            reason_tag=excluded.reason_tag,
            created_at=excluded.created_at
        """,
        (str(domain), nk, str(display_title or item_key), rt, now),
    )
    conn.commit()
    return {"ok": True, "domain": domain, "item_key": nk, "reason_tag": rt}


def list_discard_memory(conn: sqlite3.Connection, domain: str = "") -> list[dict[str, Any]]:
    ensure_tables(conn)
    if domain:
        return [dict(r) for r in conn.execute("SELECT * FROM discard_memory WHERE domain=? ORDER BY id DESC", (domain,)).fetchall()]
    return [dict(r) for r in conn.execute("SELECT * FROM discard_memory ORDER BY id DESC LIMIT 200").fetchall()]


def install_pack(
    conn: sqlite3.Connection,
    pack_obj: dict[str, Any],
    *,
    status: str = "active",
    source: str = "custom_local",
    polling_tier: str = "daily",
) -> dict[str, Any]:
    ensure_tables(conn)
    raw = json.dumps(pack_obj, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PACK_BYTES:
        return {"ok": False, "error": "pack_too_large"}

    domain = str(pack_obj.get("domain") or pack_obj.get("kind") or "news_feeds").strip()
    if domain not in VALID_DOMAINS:
        domain = "news_feeds"
    name = str(pack_obj.get("name") or pack_obj.get("meta", {}).get("name") or "Pacchetto").strip()
    pid = str(pack_obj.get("pack_id") or pack_obj.get("id") or f"pk_{mc.slugify(name, 20)}_{uuid.uuid4().hex[:6]}").strip()
    st = status if status in VALID_STATUSES else "active"
    pt = polling_tier if polling_tier in VALID_POLLING else "daily"
    items = list(pack_obj.get("items") or [])

    # Controllo discard_memory: segnala voci già scartate in passato
    dm_map = {r["item_key"]: r["reason_tag"] for r in list_discard_memory(conn, domain)}
    previously_discarded = []
    for it in items:
        k = _norm_key(it.get("url") or it.get("title") or it.get("name") or str(it))
        if k in dm_map:
            previously_discarded.append({"key": k, "reason_tag": dm_map[k]})

    now = mc.utc_now_iso()
    trial_ends = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat() if st == "trial" else None
    conn.execute(
        """
        INSERT INTO installed_packs(
            pack_id, domain, name, description, version, source, status, trial_ends_at,
            polling_tier, size_kb, items_count, payload_json, installed_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(pack_id) DO UPDATE SET
            name=excluded.name, description=excluded.description, status=excluded.status,
            trial_ends_at=excluded.trial_ends_at, polling_tier=excluded.polling_tier,
            size_kb=excluded.size_kb, items_count=excluded.items_count,
            payload_json=excluded.payload_json, updated_at=excluded.updated_at
        """,
        (
            pid, domain, name, str(pack_obj.get("description") or ""),
            str(pack_obj.get("version") or "1.0.0"), str(source), st, trial_ends,
            pt, round(len(raw) / 1024.0, 2), len(items),
            json.dumps(pack_obj, ensure_ascii=False), now, now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM installed_packs WHERE pack_id=?", (pid,)).fetchone()
    return {"ok": True, "pack": _row_to_pack(row), "previously_discarded": previously_discarded}


def list_packs(conn: sqlite3.Connection) -> dict[str, Any]:
    ensure_tables(conn)
    packs = [_row_to_pack(r) for r in conn.execute("SELECT * FROM installed_packs ORDER BY updated_at DESC").fetchall()]
    dm_count = int(conn.execute("SELECT COUNT(*) FROM discard_memory").fetchone()[0])
    return {"ok": True, "packs": packs, "discard_memory_count": dm_count}


def set_pack_status(conn: sqlite3.Connection, pack_id: str, status: str = "", polling_tier: str = "") -> dict[str, Any]:
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM installed_packs WHERE pack_id=?", (pack_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "pack_not_found"}
    new_st = status if status in VALID_STATUSES else row["status"]
    new_pt = polling_tier if polling_tier in VALID_POLLING else row["polling_tier"]
    trial_ends = row["trial_ends_at"]
    if new_st == "active":
        trial_ends = None
    elif new_st == "trial" and not trial_ends:
        trial_ends = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    conn.execute(
        "UPDATE installed_packs SET status=?, polling_tier=?, trial_ends_at=?, updated_at=? WHERE pack_id=?",
        (new_st, new_pt, trial_ends, mc.utc_now_iso(), pack_id),
    )
    conn.commit()
    return {"ok": True, "pack": _row_to_pack(conn.execute("SELECT * FROM installed_packs WHERE pack_id=?", (pack_id,)).fetchone())}


def uninstall_pack(conn: sqlite3.Connection, pack_id: str, reason_tag: str = "") -> dict[str, Any]:
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM installed_packs WHERE pack_id=?", (pack_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "pack_not_found"}
    if reason_tag:
        add_discard_memory(conn, row["domain"], row["pack_id"], row["name"], reason_tag)
    conn.execute("DELETE FROM installed_packs WHERE pack_id=?", (pack_id,))
    conn.commit()
    return {"ok": True, "removed": pack_id}


def trials_due(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    ensure_tables(conn)
    now_iso = datetime.now(timezone.utc).isoformat()
    rows = conn.execute(
        "SELECT * FROM installed_packs WHERE status='trial' AND trial_ends_at IS NOT NULL AND trial_ends_at <= ?",
        (now_iso,),
    ).fetchall()
    return [_row_to_pack(r) for r in rows]


def trial_decision(conn: sqlite3.Connection, pack_id: str, decision: str, reason_tag: str = "altro") -> dict[str, Any]:
    dec = str(decision or "").strip().lower()
    if dec == "keep":
        return set_pack_status(conn, pack_id, status="active")
    if dec == "pause":
        return set_pack_status(conn, pack_id, status="paused")
    if dec == "uninstall":
        return uninstall_pack(conn, pack_id, reason_tag=reason_tag)
    return {"ok": False, "error": "invalid_decision"}


def suggest_items(conn: sqlite3.Connection, pack_id: str) -> dict[str, Any]:
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM installed_packs WHERE pack_id=?", (pack_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "pack_not_found"}
    p = _row_to_pack(row)
    items = p.get("payload", {}).get("items") or []
    seed_txt = " ".join(str(x.get("title") or x.get("name") or x) for x in items[:8])
    toks = algo_engine.tokenize(seed_txt)[:5]
    suggestions = [{"title": f"Approfondimento su {t}", "source": "algo_engine"} for t in toks]
    return {"ok": True, "pack_id": pack_id, "mode": "algo_only", "suggestions": suggestions}
