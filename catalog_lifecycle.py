"""
MorningAI — Helper condiviso per ciclo di vita dei cataloghi (dismiss con tombstone,
auto-pulizia record auto_feed stantii, log aggiornamenti e pulizia/traduzione trame).

Zero dipendenze esterne (solo Python stdlib).
"""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

import morning_core as mc

DEFAULT_CATALOG_REFRESH: dict[str, Any] = {
    "enabled": True,
    "frequency": "weekly",
    "max_new_per_domain": 8,
    "stale_auto_prune_days": 30,
    "max_unrated_catalog_per_domain": 400,
    "auto_translate_synopses": True,
    "domains": {
        "cucina_dispensa": {"enabled": True, "frequency": "weekly"},
        "film_serie": {"enabled": True, "frequency": "daily"},
        "libri": {"enabled": True, "frequency": "weekly"},
        "backlog_giochi": {"enabled": True, "frequency": "weekly"},
    },
}

CATALOG_DOMAINS = ("cucina_dispensa", "film_serie", "libri", "backlog_giochi")

_EN_STOPWORDS = {
    "the", "and", "with", "from", "that", "this", "when", "into", "their", "about",
    "which", "while", "after", "before", "through", "where", "they", "have", "has",
    "was", "were", "will", "would", "story", "young", "world", "life", "love",
}


def get_catalog_config(cfg: dict[str, Any]) -> dict[str, Any]:
    raw = cfg.get("catalog_refresh") if isinstance(cfg.get("catalog_refresh"), dict) else {}
    out = json.loads(json.dumps(DEFAULT_CATALOG_REFRESH))
    for k in ("enabled", "frequency", "max_new_per_domain", "stale_auto_prune_days", "max_unrated_catalog_per_domain", "auto_translate_synopses"):
        if k in raw:
            out[k] = raw[k]
    raw_dom = raw.get("domains") if isinstance(raw.get("domains"), dict) else {}
    for d in CATALOG_DOMAINS:
        if isinstance(raw_dom.get(d), dict):
            if "enabled" in raw_dom[d]:
                out["domains"][d]["enabled"] = bool(raw_dom[d]["enabled"])
            if raw_dom[d].get("frequency") in ("daily", "weekly"):
                out["domains"][d]["frequency"] = raw_dom[d]["frequency"]
    return out


def ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl_type: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_type}")


def ensure_lifecycle_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dismissed_catalog (
            item_key TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            external_id TEXT DEFAULT '',
            external_source TEXT DEFAULT '',
            genres_json TEXT DEFAULT '[]',
            reason TEXT DEFAULT '',
            dismissed_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS catalog_refresh_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ran_at TEXT NOT NULL,
            source_mode TEXT NOT NULL,
            added_count INTEGER DEFAULT 0,
            pruned_count INTEGER DEFAULT 0,
            skipped_dismissed INTEGER DEFAULT 0,
            skipped_existing INTEGER DEFAULT 0,
            note TEXT DEFAULT ''
        )
        """
    )
    conn.commit()


def normalize_item_key(title: str, kind: str = "") -> str:
    base = re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")
    k = re.sub(r"[^a-z0-9]+", "", str(kind or "").lower())
    return f"{base}|{k}" if k else base


def is_dismissed(conn: sqlite3.Connection, item_key: str, external_id: str = "") -> bool:
    ensure_lifecycle_tables(conn)
    row = conn.execute("SELECT 1 FROM dismissed_catalog WHERE item_key=? LIMIT 1", (item_key,)).fetchone()
    if row:
        return True
    ext = str(external_id or "").strip()
    if ext:
        row2 = conn.execute("SELECT 1 FROM dismissed_catalog WHERE external_id=? AND external_id!='' LIMIT 1", (ext,)).fetchone()
        if row2:
            return True
    return False


def record_dismissal(
    conn: sqlite3.Connection,
    item_key: str,
    title: str,
    external_id: str = "",
    external_source: str = "",
    genres: list[str] | None = None,
    reason: str = "not_interested",
) -> None:
    ensure_lifecycle_tables(conn)
    conn.execute(
        """
        INSERT INTO dismissed_catalog(item_key, title, external_id, external_source, genres_json, reason, dismissed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_key) DO UPDATE SET
            title=excluded.title,
            external_id=CASE WHEN excluded.external_id!='' THEN excluded.external_id ELSE dismissed_catalog.external_id END,
            external_source=CASE WHEN excluded.external_source!='' THEN excluded.external_source ELSE dismissed_catalog.external_source END,
            genres_json=excluded.genres_json,
            reason=excluded.reason,
            dismissed_at=excluded.dismissed_at
        """,
        (
            item_key,
            str(title or "").strip(),
            str(external_id or "").strip(),
            str(external_source or "").strip(),
            json.dumps(genres or [], ensure_ascii=False),
            str(reason or "not_interested").strip(),
            mc.utc_now_iso(),
        ),
    )


def remove_dismissal(conn: sqlite3.Connection, item_key: str) -> bool:
    ensure_lifecycle_tables(conn)
    cur = conn.execute("DELETE FROM dismissed_catalog WHERE item_key=?", (item_key,))
    return cur.rowcount > 0


def list_dismissed(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    ensure_lifecycle_tables(conn)
    rows = conn.execute(
        "SELECT item_key, title, external_id, external_source, genres_json, reason, dismissed_at FROM dismissed_catalog ORDER BY dismissed_at DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        try:
            d["genres"] = json.loads(d.get("genres_json") or "[]")
        except Exception:
            d["genres"] = []
        out.append(d)
    return out


def log_refresh(
    conn: sqlite3.Connection,
    source_mode: str,
    added_count: int = 0,
    pruned_count: int = 0,
    skipped_dismissed: int = 0,
    skipped_existing: int = 0,
    note: str = "",
) -> None:
    ensure_lifecycle_tables(conn)
    conn.execute(
        """
        INSERT INTO catalog_refresh_log(ran_at, source_mode, added_count, pruned_count, skipped_dismissed, skipped_existing, note)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (mc.utc_now_iso(), source_mode, int(added_count), int(pruned_count), int(skipped_dismissed), int(skipped_existing), str(note or "")[:500]),
    )
    conn.commit()


def last_refresh_row(conn: sqlite3.Connection) -> dict[str, Any] | None:
    ensure_lifecycle_tables(conn)
    r = conn.execute(
        "SELECT ran_at, source_mode, added_count, pruned_count, skipped_dismissed, skipped_existing, note FROM catalog_refresh_log ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return dict(r) if r else None


def is_domain_due(conn: sqlite3.Connection, cfg: dict[str, Any], domain: str) -> bool:
    ccfg = get_catalog_config(cfg)
    if not ccfg.get("enabled", True):
        return False
    dcfg = (ccfg.get("domains") or {}).get(domain) or {}
    if not dcfg.get("enabled", True):
        return False
    freq = dcfg.get("frequency") or ccfg.get("frequency", "weekly")
    min_hours = 20 if freq == "daily" else 144
    last = last_refresh_row(conn)
    if not last or not last.get("ran_at"):
        return True
    try:
        dt = datetime.fromisoformat(str(last["ran_at"]).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
        return age_hours >= min_hours
    except Exception:
        return True


def prune_stale_auto_items(
    conn: sqlite3.Connection,
    table: str,
    source_col: str,
    date_col: str,
    cfg: dict[str, Any],
    state_table: str | None = None,
    state_fk: str | None = None,
    protected_statuses: tuple[str, ...] = ("watching", "watched", "reading", "read", "playing", "finished", "saved"),
    extra_protected_ids: set[Any] | None = None,
) -> int:
    """Rimuove fisicamente solo record `auto_feed` vecchi o oltre il cap e privi di stato utente."""
    ccfg = get_catalog_config(cfg)
    stale_days = max(1, int(ccfg.get("stale_auto_prune_days", 30)))
    max_unrated = max(20, int(ccfg.get("max_unrated_catalog_per_domain", 400)))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=stale_days)).isoformat(timespec="seconds")

    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    has_rating_on_table = "rating" in cols

    if state_table and state_fk:
        ph = ",".join("?" for _ in protected_statuses)
        rows = conn.execute(
            f"""
            SELECT t.id, t.{date_col} AS dt
            FROM {table} t
            LEFT JOIN {state_table} s ON s.{state_fk} = t.id
            WHERE t.{source_col} = 'auto_feed'
              AND (s.rating IS NULL)
              AND (s.status IS NULL OR s.status NOT IN ({ph}))
            ORDER BY COALESCE(t.{date_col}, '') ASC
            """,
            protected_statuses,
        ).fetchall()
    elif has_rating_on_table:
        rows = conn.execute(
            f"""
            SELECT id, {date_col} AS dt
            FROM {table}
            WHERE {source_col} = 'auto_feed' AND rating IS NULL
            ORDER BY COALESCE({date_col}, '') ASC
            """
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT id, {date_col} AS dt
            FROM {table}
            WHERE {source_col} = 'auto_feed'
            ORDER BY COALESCE({date_col}, '') ASC
            """
        ).fetchall()

    prot = extra_protected_ids or set()
    candidates = [r for r in rows if r["id"] not in prot]
    to_delete: list[Any] = []

    for r in candidates:
        dt_val = str(r["dt"] or "")
        if dt_val and dt_val < cutoff:
            to_delete.append(r["id"])

    remaining = [r for r in candidates if r["id"] not in to_delete]
    if len(remaining) > max_unrated:
        overflow = len(remaining) - max_unrated
        for r in remaining[:overflow]:
            to_delete.append(r["id"])

    if not to_delete:
        return 0

    for item_id in to_delete:
        if state_table and state_fk:
            conn.execute(f"DELETE FROM {state_table} WHERE {state_fk}=?", (item_id,))
        conn.execute(f"DELETE FROM {table} WHERE id=?", (item_id,))
    if len(to_delete) >= 10:
        try:
            conn.execute("PRAGMA optimize")
        except Exception:
            pass
    conn.commit()
    return len(to_delete)


def strip_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", str(raw or ""))
    txt = txt.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")
    return re.sub(r"\s+", " ", txt).strip()


def trim_sentence(text: str, max_chars: int = 380) -> str:
    clean = strip_html(text)
    if len(clean) <= max_chars:
        return clean
    cut = clean[:max_chars]
    m = list(re.finditer(r"[.!?](?:\s|$)", cut))
    if m and m[-1].start() >= int(max_chars * 0.45):
        return cut[: m[-1].start() + 1].strip()
    sp = cut.rfind(" ")
    if sp > 0:
        return cut[:sp].rstrip(",;:") + "…"
    return cut + "…"


def looks_english(text: str) -> bool:
    words = re.findall(r"[a-zA-Z]+", str(text or "").lower())
    if len(words) < 6:
        return False
    hits = sum(1 for w in words if w in _EN_STOPWORDS)
    return hits >= max(2, int(len(words) * 0.12))


def translate_or_clean_synopsis(text: str, kind: str, cfg: dict[str, Any]) -> tuple[str, str]:
    """Restituisce `(testo_pulito, 'it'|'en')`. Non genera mai frasi finte."""
    cleaned = trim_sentence(text, 460)
    if not cleaned:
        return "", "it"
    lang = "en" if looks_english(cleaned) else "it"
    ccfg = get_catalog_config(cfg)
    if not ccfg.get("auto_translate_synopses", True) or lang == "it":
        return cleaned, lang

    # Se modalità zero_ai, evita chiamate LLM
    ai_mode = str((cfg.get("ai") or {}).get("mode") or "")
    if ai_mode == "zero_ai":
        return cleaned, "en"

    try:
        import morning_llm
        prompt = (
            f"Traduci e riassumi in italiano naturale (2-3 frasi brevi, massimo 320 caratteri, SENZA spoiler) "
            f"questa trama di {kind}. Rispondi solo con il testo tradotto:\n\n{cleaned}"
        )
        conn = mc.connect_db(cfg)
        try:
            runner = morning_llm.LLMRunner(cfg, conn, dry_run=False)
            try:
                out = (runner.generate(prompt, profile="fast", max_tokens=200, temperature=0.2) or "").strip()
            finally:
                runner.close()
        finally:
            conn.close()
        if out and len(out) >= 25 and not looks_english(out):
            return trim_sentence(out, 420), "it"
    except Exception:
        pass
    return cleaned, "en"


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 8.0) -> Any:
    req_headers = {"User-Agent": "MorningAI/2.0 (local catalog refresh)"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))
