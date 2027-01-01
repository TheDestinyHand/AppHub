"""
MorningAI v2 — Core condiviso.

Modulo unico senza dipendenze esterne (solo Python stdlib) che gestisce:
- Risoluzione portabile dei percorsi e creazione automatica cartelle Library/
- Configurazione (config.json) e preferenze utente (data/preferences.json)
- Token locale app (data/app_token.txt)
- SQLite in modalità WAL + FTS5 con schema completo (inclusa coda `jobs`)
- Modello di scheda unificato per backend API-first, CLI e PWA swipe
- Semaforo cross-processo (un solo modello in memoria alla volta)
- Controllo preventivo RAM libera su Windows (evita swap su SSD SATA)
- Voti swipe 4 direzioni, promozione Markdown, cestino temporaneo e undo
- Import/sync offline da sync/votes*.json (Syncthing)
- Ricerca lampo FTS5 e statistiche anti-accumulo
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ["HUB_DATA_DIR"]).resolve() if os.environ.get("HUB_DATA_DIR") else (BASE_DIR / "data")
CONFIG_PATH = BASE_DIR / "config.json"


def set_runtime_paths(data_dir: str | Path | None = None, config_path: str | Path | None = None) -> None:
    """Configura dinamicamente `DATA_DIR` e `CONFIG_PATH` per supporto multi-profilo isolato (`--data-dir`, `--config`)."""
    global DATA_DIR, CONFIG_PATH
    if data_dir:
        DATA_DIR = Path(data_dir).resolve()
        for sub in ("", "plugins", "logs", "backups", "Library/Secchio", "Library/Archivio", "Library/DaProvare", "Library/Progetti/Attivi", "Library/Progetti/Cimitero", "Library/Progetti/Trofei", "Library/Chiacchiere"):
            (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)
    if config_path:
        CONFIG_PATH = Path(config_path).resolve()
    elif data_dir:
        cand = DATA_DIR / "config.json"
        if cand.is_file() or DATA_DIR != (BASE_DIR / "data"):
            CONFIG_PATH = cand.resolve()

# ---------------------------------------------------------------------------
# Costanti schema scheda unificato
# ---------------------------------------------------------------------------

VALID_CARD_TYPES = {
    "radar_ai_hw",
    "radar_dev_build",
    "link_check",
    "tutor",
    "idea",
    "chiacchiera_report",
    "menu",
    "checkin_recovery",
    "tribunale",
    "rimescolatore",
    "cimitero",
    "fuori_bolla",
    "lingue",
    "meta_audit",
    "urgent_result",
    "system_notice",
    "surgical_cleanup",
    "offscreen",
    "monthly_report",
    "stop_card",
    "twin_project",
    "idea_su_misura",
    "skill",
    "project_connection",
}

VALID_SWIPE_DIRS = {"right", "left", "up", "down"}
VALID_JOB_LANES = {"morning", "urgent"}
VALID_JOB_PROFILES = {"fast", "deep", "whisper"}
VALID_JOB_STATUSES = {
    "pending",
    "running",
    "paused",
    "done",
    "failed",
    "deferred_ram",
    "cancelled",
}

# ---------------------------------------------------------------------------
# Utility tempo e path
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def local_today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def current_week_id() -> str:
    iso = datetime.now().isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def resolve_path(rel_or_abs: str | Path) -> Path:
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p
    norm = str(rel_or_abs).replace("\\", "/").lstrip("./")
    if DATA_DIR != (BASE_DIR / "data"):
        if norm == "data":
            return DATA_DIR
        if norm.startswith("data/"):
            return (DATA_DIR / norm[5:]).resolve()
        if norm.startswith(("Library/", "logs/", "backups/")):
            return (DATA_DIR / norm).resolve()
    return (BASE_DIR / p).resolve()


def slugify(text: str, max_len: int = 64) -> str:
    s = text.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-") or "item"
    return s[:max_len]


def stable_item_id(prefix: str, key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"{prefix}_{digest}"


# ---------------------------------------------------------------------------
# Config, preferenze e token locale
# ---------------------------------------------------------------------------


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg: dict[str, Any], path: Path = CONFIG_PATH) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    tmp.replace(path)


def save_config_with_backup(cfg: dict[str, Any], path: Path = CONFIG_PATH) -> Path:
    """Scrittura atomica di config.json con backup preventivo .bak tollerante ai permessi."""
    bak = path.with_suffix(path.suffix + ".bak")
    if path.exists():
        try:
            # copyfile evita copystat/chmod che su alcuni storage Android danno PermissionError
            shutil.copyfile(str(path), str(bak))
        except (PermissionError, OSError) as exc:
            try:
                bdir = DATA_DIR / "backups"
                bdir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                bak = bdir / f"config_{ts}.json.bak"
                shutil.copyfile(str(path), str(bak))
            except Exception as exc2:
                print(f"[MorningAI] Warning backup config.json saltato: {exc} / {exc2}")
    save_config(cfg, path)
    return bak


def _norm_feed_url(url: str) -> str:
    """Normalizza URL RSS/Atom per confronti stabili (lowercase scheme/host, niente trailing slash)."""
    raw = (url or "").strip()
    if not raw:
        return ""
    m = re.match(r"^(https?)://([^/?#]+)(.*)$", raw, re.IGNORECASE)
    if not m:
        return raw.rstrip("/").lower()
    scheme, host, rest = m.group(1).lower(), m.group(2).lower(), m.group(3)
    return f"{scheme}://{host}{rest}".rstrip("/")


def add_feed_to_config(
    group: str,
    name: str,
    url: str,
    path: Path = CONFIG_PATH,
) -> dict[str, Any]:
    """Valida URL http/https, deduplica e aggiunge un feed RSS/Atom a config.json con backup .bak."""
    clean_url = (url or "").strip().rstrip("/")
    norm_url = _norm_feed_url(clean_url)
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Nome feed mancante")
    if not re.match(r"^https?://[^\s/$.?#].[^\s]*$", clean_url, re.IGNORECASE):
        raise ValueError("URL feed non valido (solo http/https)")

    cfg = load_config(path)
    feeds = cfg.setdefault("feeds", {})
    if group not in feeds:
        raise ValueError(f"Gruppo feed non valido: {group}")
    rss_list = feeds[group].setdefault("rss", [])
    if any(_norm_feed_url(f.get("url") or "") == norm_url for f in rss_list):
        return {"added": False, "reason": "duplicate", "group": group, "url": clean_url}

    rss_list.append({"name": clean_name, "url": clean_url, "enabled": True})
    bak = save_config_with_backup(cfg, path)
    return {"added": True, "group": group, "name": clean_name, "url": clean_url, "backup": str(bak)}


def is_feed_in_config(cfg: dict[str, Any], url: str) -> bool:
    target = _norm_feed_url(url)
    if not target:
        return False
    for group in (cfg.get("feeds") or {}).values():
        for f in group.get("rss", []):
            if _norm_feed_url(f.get("url") or "") == target:
                return True
    return False


def remove_feed_from_config(url: str, path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Rimuove un feed RSS/Atom da config.json in scrittura atomica con backup .bak."""
    target = _norm_feed_url(url)
    if not target:
        raise ValueError("URL feed mancante")
    cfg = load_config(path)
    removed = False
    for group in (cfg.get("feeds") or {}).values():
        rss_list = group.get("rss", [])
        new_list = [f for f in rss_list if _norm_feed_url(f.get("url") or "") != target]
        if len(new_list) != len(rss_list):
            group["rss"] = new_list
            removed = True
    if not removed:
        return {"removed": False, "url": url}
    bak = save_config_with_backup(cfg, path)
    return {"removed": True, "url": url, "backup": str(bak)}


def is_module_enabled(cfg: dict[str, Any], prefs: dict[str, Any] | None, module: str) -> bool:
    if prefs:
        overrides = prefs.get("module_overrides") or {}
        if module in overrides:
            return bool(overrides[module])
    return bool((cfg.get("modules") or {}).get(module, False))


def get_preferences_path(cfg: dict[str, Any]) -> Path:
    return resolve_path(cfg["paths"]["preferences"])


def load_preferences(cfg: dict[str, Any]) -> dict[str, Any]:
    p = get_preferences_path(cfg)
    if not p.exists():
        default_prefs = {
            "min_score": cfg.get("runtime", {}).get("min_score_default", 6.0),
            "boost_topics": [],
            "mute_topics": [],
            "disabled_feeds": [],
            "force_audit": False,
            "module_overrides": {},
            "updated_at": utc_now_iso(),
        }
        save_preferences(cfg, default_prefs)
        return default_prefs
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_preferences(cfg: dict[str, Any], prefs: dict[str, Any]) -> None:
    p = get_preferences_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    prefs["updated_at"] = utc_now_iso()
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(prefs, f, indent=2, ensure_ascii=False)
    tmp.replace(p)


def ensure_app_token(cfg: dict[str, Any]) -> str:
    token_rel = (cfg.get("app") or {}).get("token_file") or (cfg.get("paths") or {}).get("token_file") or "data/app_token.txt"
    token_path = resolve_path(token_rel)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    if token_path.exists():
        tok = token_path.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(24)
    token_path.write_text(tok, encoding="utf-8")
    return tok


# ---------------------------------------------------------------------------
# Cartelle Library / Briefings / sync / logs
# ---------------------------------------------------------------------------


def ensure_directories(cfg: dict[str, Any]) -> dict[str, Path]:
    paths_cfg = cfg["paths"]
    created: dict[str, Path] = {}

    for key in ("briefings", "sync_dir", "sync_processed_dir", "logs_dir"):
        if key not in paths_cfg:
            continue
        p = resolve_path(paths_cfg[key])
        p.mkdir(parents=True, exist_ok=True)
        created[key] = p

    data_dir = resolve_path(paths_cfg["db"]).parent
    data_dir.mkdir(parents=True, exist_ok=True)
    created["data"] = data_dir

    lib_cfg = paths_cfg["library"]
    for key, rel in lib_cfg.items():
        p = resolve_path(rel)
        p.mkdir(parents=True, exist_ok=True)
        created[f"library_{key}"] = p

    for extra in paths_cfg.get("monitored_readonly_dirs", []):
        p = resolve_path(extra)
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)

    return created


# ---------------------------------------------------------------------------
# Controllo RAM libera su Windows (evita paging su SSD SATA)
# ---------------------------------------------------------------------------


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_memory_status() -> dict[str, float]:
    """Ritorna RAM totale, disponibile e percentuale uso in GB (cross-platform via os_compat)."""
    import os_compat
    return os_compat.get_memory_status()


def can_run_model(cfg: dict[str, Any], profile: str) -> tuple[bool, dict[str, float], float]:
    """
    Verifica preventiva RAM libera per evitare swap su SSD SATA.
    Ritorna: (ok, mem_status, required_gb)
    """
    runtime = cfg.get("runtime", {})
    if profile == "deep":
        req = float(runtime.get("min_free_ram_gb", 14.0))
    elif profile == "fast":
        req = float(runtime.get("min_free_ram_fast_gb", 2.0))
    else:
        req = 1.5
    mem = get_memory_status()
    if mem["free_gb"] < 0:
        return True, mem, req
    return (mem["free_gb"] >= req), mem, req


# ---------------------------------------------------------------------------
# Schema scheda unificato
# ---------------------------------------------------------------------------


def make_card(
    *,
    card_id: str,
    card_type: str,
    title: str,
    hook: str,
    source: str = "",
    url: str = "",
    body_md: str = "",
    score: float = 0.0,
    topic: str = "",
    bucket: str = "",
    confidence: str = "",
    tags: list[str] | None = None,
    actions: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
    priority: int = 50,
    lane: str = "morning",
    intent_bucket: str = "utile",
) -> dict[str, Any]:
    """
    Contratto JSON unico condiviso da tutti i moduli (Radar, Tutor, Chiacchiere,
    Idee, Tribunale, Menu, Fuori Bolla, Lingue, Meta-Audit, risultati Subito).
    """
    if card_type not in VALID_CARD_TYPES:
        raise ValueError(f"card_type non valido: {card_type}")
    if intent_bucket not in {"utile", "sfizio", "offscreen"}:
        intent_bucket = "utile"
    return {
        "id": card_id,
        "type": card_type,
        "title": title.strip()[:200],
        "hook": hook.strip()[:900],
        "source": source.strip(),
        "url": url.strip(),
        "body_md": body_md.strip(),
        "score": round(float(score), 2),
        "topic": topic.strip(),
        "bucket": bucket.strip(),
        "confidence": confidence.strip(),
        "intent_bucket": intent_bucket,
        "tags": list(tags or []),
        "actions": actions or {
            "right": {"label": "Tieni", "modes": ["teoria", "da_provare"]},
            "left": {"label": "Scarta"},
            "up": {"label": "Approfondisci", "modes": ["morning", "urgent_fast", "urgent_deep"]},
            "down": {"label": "Dopo / Snooze", "days": [7, 30, 0]},
        },
        "meta": meta or {},
        "priority": int(priority),
        "lane": lane,
        "created_at": utc_now_iso(),
    }


# ---------------------------------------------------------------------------
# SQLite WAL + FTS5
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta_kv (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seen_items (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    hook TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL DEFAULT 0,
    body_md TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    meta_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'new',          -- new|kept_theory|kept_try|discarded|snoozed|tribunale|opened|done
    vote_dir TEXT,                               -- right|left|up|down
    vote_mode TEXT,                              -- teoria|da_provare|morning|urgent_fast|urgent_deep|trash
    snooze_until TEXT,
    trash_path TEXT,
    trash_delete_after TEXT,
    promoted_path TEXT,
    opened_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_seen_status ON seen_items(status);
CREATE INDEX IF NOT EXISTS idx_seen_type ON seen_items(type);
CREATE INDEX IF NOT EXISTS idx_seen_snooze ON seen_items(snooze_until);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane TEXT NOT NULL,                          -- morning|urgent
    profile TEXT NOT NULL,                       -- fast|deep|whisper
    job_type TEXT NOT NULL,                      -- smista_chiacchiera|verifica_link|approfondisci_idea|rigenera_menu|radar_batch|tutor_batch|meta_audit|whisper_transcribe
    priority INTEGER NOT NULL DEFAULT 50,        -- valore più basso = priorità più alta
    status TEXT NOT NULL DEFAULT 'pending',      -- pending|running|paused|done|failed|deferred_ram|cancelled
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    ntfy_sent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(status, lane, priority, created_at);

CREATE TABLE IF NOT EXISTS raw_inputs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,                          -- text|link|audio|breadcrumb
    content TEXT NOT NULL,
    file_path TEXT,
    lane TEXT NOT NULL DEFAULT 'morning',
    profile TEXT NOT NULL DEFAULT 'fast',
    processed INTEGER NOT NULL DEFAULT 0,
    cleaned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chiacchiere (
    id TEXT PRIMARY KEY,
    raw_input_id TEXT,
    original_text TEXT NOT NULL,
    bucket TEXT NOT NULL,
    secondary_tag TEXT NOT NULL DEFAULT '',
    confidence TEXT NOT NULL DEFAULT 'dubbio',   -- sicuro|dubbio|sfogo
    corrected_bucket TEXT,
    is_verified INTEGER NOT NULL DEFAULT 0,
    is_discarded INTEGER NOT NULL DEFAULT 0,
    report_date TEXT,
    md_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chiacchiere_report ON chiacchiere(report_date, is_verified);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'attivo',       -- attivo|cimitero|trofeo
    miccia_5min TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    close_reason TEXT NOT NULL DEFAULT '',       -- noia|troppo_grosso|muro_tecnico|idea_superata|completato
    reusable_parts TEXT NOT NULL DEFAULT '',
    md_path TEXT,
    last_touched_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_menu (
    menu_date TEXT PRIMARY KEY,
    main_dish_json TEXT NOT NULL DEFAULT '{}',
    side_dish_json TEXT NOT NULL DEFAULT '{}',
    dessert_json TEXT NOT NULL DEFAULT '{}',
    afternoon_reset_json TEXT NOT NULL DEFAULT '{}',
    reset_triggered INTEGER NOT NULL DEFAULT 0,
    evening_checkin_json TEXT,
    recovery_shown INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llama_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_name TEXT NOT NULL,
    profile TEXT NOT NULL,
    task TEXT NOT NULL,
    prefill_tps REAL,
    decode_tps REAL,
    prompt_tokens INTEGER,
    output_tokens INTEGER,
    duration_sec REAL,
    free_ram_gb REAL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    week_key TEXT NOT NULL UNIQUE,
    summary_json TEXT NOT NULL DEFAULT '{}',
    feed_suggestions_json TEXT NOT NULL DEFAULT '[]',
    applied_actions_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vote_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    prev_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    vote_dir TEXT NOT NULL,
    vote_mode TEXT,
    prev_trash_path TEXT,
    new_trash_path TEXT,
    source TEXT NOT NULL DEFAULT 'app',          -- app|cli|sync
    undone INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    doc_id UNINDEXED,
    kind,
    title,
    body,
    tags,
    path UNINDEXED
);
"""


def connect_db(cfg: dict[str, Any]) -> sqlite3.Connection:
    db_path = resolve_path(cfg["paths"]["db"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def migrate_db(conn: sqlite3.Connection) -> list[str]:
    """
    Migrazioni incrementali idempotenti (non distrugge mai dati esistenti).
    Ritorna l'elenco delle modifiche effettivamente applicate.
    """
    applied: list[str] = []
    additions: dict[str, list[tuple[str, str]]] = {
        "seen_items": [
            ("snooze_count", "INTEGER NOT NULL DEFAULT 0"),
            ("intent_bucket", "TEXT NOT NULL DEFAULT 'utile'"),
            ("final_decision_only", "INTEGER NOT NULL DEFAULT 0"),
            ("twin_project_ref", "TEXT"),
            ("active_cap_blocked", "INTEGER NOT NULL DEFAULT 0"),
        ],
        "raw_inputs": [
            ("phone_pre_processed", "INTEGER NOT NULL DEFAULT 0"),
            ("draft_fragments_json", "TEXT"),
            ("draft_tone", "TEXT"),
            ("devil_advocate_qa_json", "TEXT"),
            ("quick_discard_reason", "TEXT"),
        ],
        "chiacchiere": [
            ("phone_draft_bucket", "TEXT"),
            ("diverges_from_phone", "INTEGER NOT NULL DEFAULT 0"),
            ("draft_tone", "TEXT"),
        ],
        "projects": [
            ("autopsy_problem", "TEXT NOT NULL DEFAULT ''"),
            ("autopsy_last_crumb", "TEXT NOT NULL DEFAULT ''"),
            ("autopsy_reusable", "TEXT NOT NULL DEFAULT ''"),
        ],
        "news_items": [
            ("summary_pro", "TEXT NOT NULL DEFAULT ''"),
            ("summary_con", "TEXT NOT NULL DEFAULT ''"),
            ("feasibility_label", "TEXT NOT NULL DEFAULT ''"),
            ("feasibility_note", "TEXT NOT NULL DEFAULT ''"),
            ("summary_status", "TEXT NOT NULL DEFAULT 'ready'"),
            ("summary_tier", "TEXT NOT NULL DEFAULT 'full'"),
            ("summary_algo", "TEXT NOT NULL DEFAULT ''"),
            ("pro_algo", "TEXT NOT NULL DEFAULT ''"),
            ("contro_algo", "TEXT NOT NULL DEFAULT ''"),
            ("feasible_algo", "TEXT NOT NULL DEFAULT ''"),
            ("summary_mode", "TEXT NOT NULL DEFAULT 'algo'"),
            ("full_translation_it", "TEXT NOT NULL DEFAULT ''"),
            ("deepen_status", "TEXT NOT NULL DEFAULT ''"),
            ("deepen_result_md", "TEXT NOT NULL DEFAULT ''"),
            ("deepen_updated_at", "TEXT NOT NULL DEFAULT ''"),
            ("user_action_json", "TEXT NOT NULL DEFAULT '{}'"),
        ],
        "active_projects": [
            ("due_date", "TEXT NOT NULL DEFAULT ''"),
        ],
    }

    for table, cols in additions.items():
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        existing = _table_columns(conn, table)
        for col_name, col_def in cols:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                applied.append(f"{table}.{col_name}")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS monthly_reports (
            month_key TEXT PRIMARY KEY,
            summary_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sync_events (
            client_event_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    # Step 5 (v2.2): Skills, tempi reali Menu, cache connessioni progetti
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS skills (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            category TEXT NOT NULL DEFAULT 'altro',
            status TEXT NOT NULL DEFAULT 'da_imparare',
            source_ref TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            next_step TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS menu_time_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            menu_date TEXT NOT NULL,
            slot TEXT NOT NULL,
            energy TEXT NOT NULL,
            actual_minutes INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS project_connections_cache (
            conn_date TEXT PRIMARY KEY,
            data_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    # Step 7 (v2.3): Pool settimanale notizie persistenti
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS news_items (
            id TEXT PRIMARY KEY,
            week_id TEXT NOT NULL,
            url TEXT NOT NULL,
            title TEXT NOT NULL,
            summary_it TEXT NOT NULL DEFAULT '',
            summary_pro TEXT NOT NULL DEFAULT '',
            summary_con TEXT NOT NULL DEFAULT '',
            feasibility_label TEXT NOT NULL DEFAULT '',
            feasibility_note TEXT NOT NULL DEFAULT '',
            summary_status TEXT NOT NULL DEFAULT 'ready',
            summary_tier TEXT NOT NULL DEFAULT 'full',
            summary_algo TEXT NOT NULL DEFAULT '',
            pro_algo TEXT NOT NULL DEFAULT '',
            contro_algo TEXT NOT NULL DEFAULT '',
            feasible_algo TEXT NOT NULL DEFAULT '',
            summary_mode TEXT NOT NULL DEFAULT 'algo',
            full_translation_it TEXT NOT NULL DEFAULT '',
            deepen_status TEXT NOT NULL DEFAULT '',
            deepen_result_md TEXT NOT NULL DEFAULT '',
            deepen_updated_at TEXT NOT NULL DEFAULT '',
            user_action_json TEXT NOT NULL DEFAULT '{}',
            source TEXT NOT NULL DEFAULT '',
            group_tag TEXT NOT NULL DEFAULT '',
            score REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'unread',
            today_slot TEXT NOT NULL DEFAULT 'none',
            esempio_pratico TEXT NOT NULL DEFAULT '',
            dove_applicarlo TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_news_week_status ON news_items(week_id, status)")
    # Assicura che tutte le colonne aggiunte esistano anche su DB appena creati o legacy
    for table, cols in additions.items():
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        existing = _table_columns(conn, table)
        for col_name, col_def in cols:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                applied.append(f"{table}.{col_name}")
    # Step 8 (v2.4): Tabella dedicata Progetti Attivi con recap a 4 blocchi
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS active_projects (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'attivo',
            original_idea TEXT NOT NULL DEFAULT '',
            current_progress TEXT NOT NULL DEFAULT '',
            open_issues TEXT NOT NULL DEFAULT '',
            whats_missing TEXT NOT NULL DEFAULT '',
            stack TEXT NOT NULL DEFAULT '',
            source_ref TEXT NOT NULL DEFAULT '',
            due_date TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    # Import iniziale idempotente dai progetti attivi esistenti se la tabella è vuota
    ap_cnt = conn.execute("SELECT COUNT(*) AS c FROM active_projects").fetchone()["c"]
    if ap_cnt == 0:
        old_rows = conn.execute("SELECT * FROM projects WHERE status = 'attivo'").fetchall()
        for r in old_rows:
            conn.execute(
                """
                INSERT OR IGNORE INTO active_projects(
                    id, title, status, original_idea, current_progress,
                    open_issues, whats_missing, stack, source_ref, updated_at
                ) VALUES (?, ?, 'attivo', ?, ?, '', ?, '', '', ?)
                """,
                (r["id"], r["title"], r["summary"] or r["title"], "Avviato", r["miccia_5min"] or "", r["updated_at"]),
            )
    # Step 8.5 (v2.5): Persistenza checkbox Menu per data (sync PC <-> telefono)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS menu_progress (
            menu_date TEXT PRIMARY KEY,
            checks_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        )
        """
    )
    # Step 9 (v2.6): Event bus leggero tra plugin (`core_events`)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS core_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            source_plugin TEXT NOT NULL DEFAULT 'core',
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_core_events_type ON core_events(event_type, created_at)")
    # Step 10 (v2.8): Memoria IA trasparente (`user_memory_insights`)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_memory_insights (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            insight_text TEXT NOT NULL,
            evidence_summary TEXT NOT NULL DEFAULT '',
            weight REAL NOT NULL DEFAULT 1.0,
            active INTEGER NOT NULL DEFAULT 1,
            source TEXT NOT NULL DEFAULT 'auto',
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS news_summary_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            news_id TEXT NOT NULL,
            engine_used TEXT NOT NULL,
            rating INTEGER NOT NULL,
            reason_tag TEXT,
            note TEXT,
            summary_snapshot TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_news_fb_engine ON news_summary_feedback(engine_used, created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS algo_feedback_weights (
            pattern TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'reason',
            penalty REAL NOT NULL DEFAULT 0.0,
            hit_count INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        )
        """
    )
    kv_set(conn, "schema_version", "2.9")
    conn.commit()
    return applied


def init_db(cfg: dict[str, Any]) -> Path:
    ensure_directories(cfg)
    conn = connect_db(cfg)
    try:
        conn.executescript(SCHEMA_SQL)
        migrate_db(conn)
        conn.execute(
            "INSERT OR IGNORE INTO meta_kv(key, value, updated_at) VALUES (?, ?, ?)",
            ("schema_version", "2.1", utc_now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
    return resolve_path(cfg["paths"]["db"])


def kv_get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta_kv WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta_kv(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, utc_now_iso()),
    )


# ---------------------------------------------------------------------------
# Semaforo unico per modelli locali (un solo modello alla volta in memoria)
# ---------------------------------------------------------------------------


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class ModelSemaphoreError(RuntimeError):
    """Sollevato se il semaforo modello è occupato."""


class ModelSemaphore:
    """
    Lock file atomico + stato in SQLite `meta_kv`.
    Garantisce che `mimo-v2.6:9b` (Ollama), `Qwen4-35B-A3B` (llama.exe) e `whisper`
    non siano mai caricati in memoria contemporaneamente.
    """

    def __init__(self, cfg: dict[str, Any], owner: str, profile: str, timeout_sec: float = 0.0):
        self.cfg = cfg
        self.owner = owner
        self.profile = profile
        self.timeout_sec = timeout_sec
        self.lock_path = resolve_path(cfg["paths"]["lock_file"])
        self._acquired = False

    def _try_acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "pid": os.getpid(),
                "owner": self.owner,
                "profile": self.profile,
                "acquired_at": utc_now_iso(),
            }
        )
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            return True
        except FileExistsError:
            # Recupero automatico se il processo proprietario è morto
            try:
                info = json.loads(self.lock_path.read_text(encoding="utf-8"))
                old_pid = int(info.get("pid", 0))
                if not _is_pid_alive(old_pid):
                    self.lock_path.unlink(missing_ok=True)
                    return self._try_acquire()
            except Exception:
                pass
            return False

    def acquire(self) -> None:
        deadline = time.monotonic() + self.timeout_sec
        while True:
            if self._try_acquire():
                self._acquired = True
                conn = connect_db(self.cfg)
                try:
                    kv_set(conn, "semaphore_owner", f"{self.owner}:{self.profile}:{os.getpid()}")
                    kv_set(conn, "last_model_profile", self.profile)
                    conn.commit()
                finally:
                    conn.close()
                return
            if time.monotonic() >= deadline:
                raise ModelSemaphoreError(f"Semaforo occupato: impossibile acquisire per '{self.owner}'")
            time.sleep(0.5)

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            self.lock_path.unlink(missing_ok=True)
        finally:
            self._acquired = False
            conn = connect_db(self.cfg)
            try:
                kv_set(conn, "semaphore_owner", "")
                conn.commit()
            finally:
                conn.close()

    def __enter__(self) -> "ModelSemaphore":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def get_semaphore_status(cfg: dict[str, Any]) -> dict[str, Any]:
    lock_path = resolve_path(cfg["paths"]["lock_file"])
    if not lock_path.exists():
        return {"locked": False, "owner": None, "profile": None, "pid": None}
    try:
        info = json.loads(lock_path.read_text(encoding="utf-8"))
        alive = _is_pid_alive(int(info.get("pid", 0)))
        if not alive:
            return {"locked": False, "stale": True, "owner": info.get("owner"), "profile": info.get("profile")}
        return {"locked": True, **info}
    except Exception:
        return {"locked": True, "owner": "unknown"}


# ---------------------------------------------------------------------------
# Coda Job doppia corsia (Mattina vs Subito)
# ---------------------------------------------------------------------------


def enqueue_job(
    conn: sqlite3.Connection,
    *,
    job_type: str,
    payload: dict[str, Any],
    lane: str = "urgent",
    profile: str = "fast",
    priority: int | None = None,
) -> int:
    if lane not in VALID_JOB_LANES:
        raise ValueError(f"lane non valida: {lane}")
    if profile not in VALID_JOB_PROFILES:
        raise ValueError(f"profile non valido: {profile}")
    if priority is None:
        priority = 10 if lane == "urgent" else 50
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO jobs(lane, profile, job_type, priority, status, payload_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
        """,
        (lane, profile, job_type, int(priority), json.dumps(payload, ensure_ascii=False), now, now),
    )
    conn.commit()
    return int(cur.lastrowid)


def has_pending_urgent_job(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM jobs WHERE lane='urgent' AND status IN ('pending', 'paused') LIMIT 1"
    ).fetchone()
    return row is not None


def claim_next_job(conn: sqlite3.Connection, allow_morning: bool = True) -> dict[str, Any] | None:
    """
    Estrae il prossimo job eseguibile dando sempre precedenza assoluta a `urgent`.
    """
    lane_clause = "" if allow_morning else "AND lane = 'urgent'"
    row = conn.execute(
        f"""
        SELECT * FROM jobs
        WHERE status IN ('pending', 'paused', 'deferred_ram') {lane_clause}
        ORDER BY
            CASE lane WHEN 'urgent' THEN 0 ELSE 1 END,
            priority ASC,
            created_at ASC
        LIMIT 1
        """
    ).fetchone()
    if not row:
        return None
    now = utc_now_iso()
    conn.execute(
        "UPDATE jobs SET status='running', attempts=attempts+1, started_at=?, updated_at=? WHERE id=?",
        (now, now, row["id"]),
    )
    conn.commit()
    d = dict(row)
    d["payload"] = json.loads(d.pop("payload_json") or "{}")
    d["result"] = json.loads(d.pop("result_json")) if d.get("result_json") else None
    return d


def complete_job(conn: sqlite3.Connection, job_id: int, result: dict[str, Any]) -> None:
    now = utc_now_iso()
    conn.execute(
        "UPDATE jobs SET status='done', result_json=?, error=NULL, finished_at=?, updated_at=? WHERE id=?",
        (json.dumps(result, ensure_ascii=False), now, now, job_id),
    )
    conn.commit()


def defer_job_for_ram(conn: sqlite3.Connection, job_id: int, free_gb: float, required_gb: float) -> None:
    now = utc_now_iso()
    msg = f"RAM libera insufficiente: {free_gb:.1f} GB < {required_gb:.1f} GB richiesti"
    conn.execute(
        "UPDATE jobs SET status='deferred_ram', error=?, updated_at=? WHERE id=?",
        (msg, now, job_id),
    )
    conn.commit()


def fail_job(conn: sqlite3.Connection, job_id: int, error: str) -> None:
    now = utc_now_iso()
    conn.execute(
        "UPDATE jobs SET status='failed', error=?, finished_at=?, updated_at=? WHERE id=?",
        (error[:2000], now, now, job_id),
    )
    conn.commit()


def list_jobs(conn: sqlite3.Connection, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    if status:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status=? ORDER BY created_at DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        d["result"] = json.loads(d.pop("result_json")) if d.get("result_json") else None
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# Salvataggio item, voti swipe 4 direzioni, cestino temporaneo e undo
# ---------------------------------------------------------------------------


def upsert_card(conn: sqlite3.Connection, card: dict[str, Any]) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO seen_items(
            id, type, title, hook, source, url, topic, score, body_md,
            tags_json, meta_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            title=excluded.title,
            hook=excluded.hook,
            score=excluded.score,
            body_md=excluded.body_md,
            tags_json=excluded.tags_json,
            meta_json=excluded.meta_json,
            updated_at=excluded.updated_at
        """,
        (
            card["id"],
            card["type"],
            card["title"],
            card.get("hook", ""),
            card.get("source", ""),
            card.get("url", ""),
            card.get("topic", ""),
            float(card.get("score", 0.0)),
            card.get("body_md", ""),
            json.dumps(card.get("tags", []), ensure_ascii=False),
            json.dumps(card.get("meta", {}), ensure_ascii=False),
            card.get("created_at", now),
            now,
        ),
    )


def _write_markdown_card(target_dir: Path, item_row: sqlite3.Row) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{local_today_str()}_{slugify(item_row['title'], 50)}_{item_row['id'][-6:]}.md"
    out_path = target_dir / fname
    tags = json.loads(item_row["tags_json"] or "[]")
    lines = [
        "---",
        f"id: {item_row['id']}",
        f"type: {item_row['type']}",
        f"source: {item_row['source']}",
        f"url: {item_row['url']}",
        f"topic: {item_row['topic']}",
        f"score: {item_row['score']}",
        f"tags: {json.dumps(tags, ensure_ascii=False)}",
        f"saved_at: {utc_now_iso()}",
        "---",
        "",
        f"# {item_row['title']}",
        "",
        f"> {item_row['hook']}" if item_row["hook"] else "",
        "",
        item_row["body_md"] or "",
    ]
    out_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return out_path


def index_fts_doc(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    kind: str,
    title: str,
    body: str,
    tags: list[str] | str = "",
    path: str = "",
) -> None:
    tag_str = " ".join(tags) if isinstance(tags, list) else str(tags)
    conn.execute("DELETE FROM notes_fts WHERE doc_id = ?", (doc_id,))
    conn.execute(
        "INSERT INTO notes_fts(doc_id, kind, title, body, tags, path) VALUES (?, ?, ?, ?, ?, ?)",
        (doc_id, kind, title, body, tag_str, path),
    )


def search_fts(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[dict[str, Any]]:
    q = query.strip()
    if not q:
        return []
    # Sanitizzazione leggera per evitare errori di sintassi FTS5
    safe_terms = [re.sub(r'["\'\*\(\):]', "", t) for t in q.split() if t.strip()]
    if not safe_terms:
        return []
    fts_expr = " AND ".join(f'"{t}"*' for t in safe_terms)
    rows = conn.execute(
        """
        SELECT doc_id, kind, title, snippet(notes_fts, 3, '[', ']', '…', 20) AS snippet, tags, path
        FROM notes_fts
        WHERE notes_fts MATCH ?
        ORDER BY rank
        LIMIT ?
        """,
        (fts_expr, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def apply_vote(
    cfg: dict[str, Any],
    conn: sqlite3.Connection,
    *,
    item_id: str,
    direction: str,
    mode: str = "",
    snooze_days: int = 7,
    source: str = "app",
) -> dict[str, Any]:
    if direction not in VALID_SWIPE_DIRS:
        raise ValueError(f"Direzione swipe non valida: {direction}")

    row = conn.execute("SELECT * FROM seen_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise KeyError(f"Scheda non trovata: {item_id}")

    prev_status = row["status"]
    prev_trash_path = row["trash_path"]
    now_dt = datetime.now(timezone.utc)
    now = now_dt.replace(microsecond=0).isoformat()
    lib = cfg["paths"]["library"]

    new_status = prev_status
    promoted_path = row["promoted_path"]
    trash_path = prev_trash_path
    trash_delete_after = row["trash_delete_after"]
    snooze_until = None
    enqueued_job_id = None

    if direction == "right":
        if mode == "da_provare":
            new_status = "kept_try"
            md = _write_markdown_card(resolve_path(lib["da_provare"]), row)
            promoted_path = str(md)
            index_fts_doc(
                conn,
                doc_id=item_id,
                kind="da_provare",
                title=row["title"],
                body=f"{row['hook']}\n{row['body_md']}",
                tags=json.loads(row["tags_json"] or "[]"),
                path=str(md),
            )
        else:
            new_status = "kept_theory"
            mode = mode or "teoria"
            md = _write_markdown_card(resolve_path(lib["archivio"]), row)
            promoted_path = str(md)
            index_fts_doc(
                conn,
                doc_id=item_id,
                kind="archivio",
                title=row["title"],
                body=f"{row['hook']}\n{row['body_md']}",
                tags=json.loads(row["tags_json"] or "[]"),
                path=str(md),
            )

    elif direction == "left":
        new_status = "discarded"
        mode = "trash"
        retention = int(cfg.get("runtime", {}).get("trash_retention_days", 7))
        trash_delete_after = (now_dt + timedelta(days=retention)).replace(microsecond=0).isoformat()
        md = _write_markdown_card(resolve_path(lib["cestino_temp"]), row)
        trash_path = str(md)

    elif direction == "up":
        if mode in ("urgent_fast", "urgent_deep"):
            lane = "urgent"
            profile = "fast" if mode == "urgent_fast" else "deep"
        else:
            lane = "morning"
            profile = "deep"
            mode = "morning"
        # Mantiene la scheda visibile nel mazzo finché non viene votata destra/sinistra/giù
        new_status = prev_status if prev_status in {"new", "tribunale"} else "new"
        meta_obj = json.loads(row["meta_json"] or "{}") if "meta_json" in row.keys() else {}
        full_src = meta_obj.get("full_source_text") or row["body_md"] or row["hook"]
        enqueued_job_id = enqueue_job(
            conn,
            job_type="approfondisci_idea",
            lane=lane,
            profile=profile,
            payload={
                "item_id": item_id,
                "title": row["title"],
                "url": row["url"],
                "hook": row["hook"],
                "body_md": row["body_md"],
                "text": f"Titolo: {row['title']}\nURL: {row['url']}\nRiassunto: {row['hook']}\nDettagli:\n{full_src}",
            },
        )

    elif direction == "down":
        max_snoozes = int(cfg.get("runtime", {}).get("max_snoozes_before_euthanasia", 3))
        prev_snooze_count = int(row["snooze_count"]) if "snooze_count" in row.keys() else 0
        new_snooze_count = prev_snooze_count + 1
        final_only = 1 if new_snooze_count >= max_snoozes else 0
        if snooze_days <= 0 or final_only:
            new_status = "tribunale"
            mode = "tribunale_final" if final_only else "tribunale"
        else:
            new_status = "snoozed"
            mode = f"snooze_{snooze_days}d"
            snooze_until = (now_dt + timedelta(days=int(snooze_days))).replace(microsecond=0).isoformat()
        conn.execute(
            "UPDATE seen_items SET snooze_count=?, final_decision_only=? WHERE id=?",
            (new_snooze_count, final_only, item_id),
        )

    conn.execute(
        """
        UPDATE seen_items
        SET status=?, vote_dir=?, vote_mode=?, snooze_until=?, trash_path=?,
            trash_delete_after=?, promoted_path=?, updated_at=?
        WHERE id=?
        """,
        (new_status, direction, mode, snooze_until, trash_path, trash_delete_after, promoted_path, now, item_id),
    )
    conn.execute(
        """
        INSERT INTO vote_history(item_id, prev_status, new_status, vote_dir, vote_mode, prev_trash_path, new_trash_path, source, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (item_id, prev_status, new_status, direction, mode, prev_trash_path, trash_path, source, now),
    )
    conn.commit()
    return {
        "item_id": item_id,
        "status": new_status,
        "vote_dir": direction,
        "vote_mode": mode,
        "promoted_path": promoted_path,
        "trash_path": trash_path,
        "job_id": enqueued_job_id,
        "enqueued_job_id": enqueued_job_id,
    }


def undo_last_vote(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM vote_history WHERE undone = 0 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not row:
        return None
    now = utc_now_iso()
    conn.execute(
        "UPDATE seen_items SET status=?, trash_path=?, updated_at=? WHERE id=?",
        (row["prev_status"], row["prev_trash_path"], now, row["item_id"]),
    )
    conn.execute("UPDATE vote_history SET undone = 1 WHERE id=?", (row["id"],))
    conn.commit()
    return {"item_id": row["item_id"], "restored_status": row["prev_status"]}


def purge_expired_trash(cfg: dict[str, Any], conn: sqlite3.Connection) -> int:
    now = utc_now_iso()
    rows = conn.execute(
        "SELECT id, trash_path FROM seen_items WHERE status='discarded' AND trash_delete_after IS NOT NULL AND trash_delete_after <= ?",
        (now,),
    ).fetchall()
    removed = 0
    for r in rows:
        tp = r["trash_path"]
        if tp:
            p = Path(tp)
            if p.exists():
                p.unlink(missing_ok=True)
                removed += 1
        conn.execute("UPDATE seen_items SET trash_path=NULL, trash_delete_after=NULL WHERE id=?", (r["id"],))
    if rows:
        conn.commit()
    return removed


# ---------------------------------------------------------------------------
# Sync offline (Syncthing: sync/votes*.json -> sync/processed/)
# ---------------------------------------------------------------------------


def import_sync_files(cfg: dict[str, Any], conn: sqlite3.Connection) -> dict[str, int]:
    sync_cfg = cfg.get("integrations", {}).get("syncthing", {})
    if not sync_cfg.get("enabled", False):
        return {"files": 0, "votes": 0, "inputs": 0}

    sync_dir = resolve_path(sync_cfg.get("sync_dir", cfg["paths"]["sync_dir"]))
    proc_dir = resolve_path(sync_cfg.get("processed_dir", cfg["paths"]["sync_processed_dir"]))
    proc_dir.mkdir(parents=True, exist_ok=True)
    pattern = sync_cfg.get("vote_glob", "votes*.json")

    stats = {"files": 0, "votes": 0, "inputs": 0}
    for fpath in sorted(sync_dir.glob(pattern)):
        if not fpath.is_file():
            continue
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue

        for v in data.get("votes", []):
            try:
                apply_vote(
                    cfg,
                    conn,
                    item_id=v["item_id"],
                    direction=v["direction"],
                    mode=v.get("mode", ""),
                    snooze_days=int(v.get("snooze_days", 7)),
                    source="sync",
                )
                stats["votes"] += 1
            except (KeyError, ValueError):
                continue

        for inp in data.get("inputs", []):
            rid = inp.get("id") or stable_item_id("raw", f"{utc_now_iso()}:{inp.get('content','')}")
            # Regola "bozza provvisoria": raw_text/content non viene mai sovrascritto dal phone_4b
            raw_content = inp.get("raw_text") or inp.get("content", "")
            phone_pre = 1 if inp.get("phone_pre_processed") else 0
            draft_frags = json.dumps(inp.get("draft_fragments"), ensure_ascii=False) if inp.get("draft_fragments") is not None else None
            draft_tone = inp.get("draft_tone")
            da_qa = json.dumps(inp.get("devil_advocate_qa"), ensure_ascii=False) if inp.get("devil_advocate_qa") is not None else None
            quick_discard = inp.get("quick_discard_reason")

            conn.execute(
                """
                INSERT OR IGNORE INTO raw_inputs(
                    id, kind, content, lane, profile,
                    phone_pre_processed, draft_fragments_json, draft_tone,
                    devil_advocate_qa_json, quick_discard_reason, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    inp.get("kind", "text"),
                    raw_content,
                    inp.get("lane", "morning"),
                    inp.get("profile", "fast"),
                    phone_pre,
                    draft_frags,
                    draft_tone,
                    da_qa,
                    quick_discard,
                    utc_now_iso(),
                ),
            )
            stats["inputs"] += 1

        dest = proc_dir / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{fpath.name}"
        shutil.move(str(fpath), str(dest))
        stats["files"] += 1

    kv_set(conn, "last_sync_at", utc_now_iso())
    conn.commit()
    return stats


# ---------------------------------------------------------------------------
# Indicizzazione tollerante ai file esterni eliminati
# ---------------------------------------------------------------------------


def sync_library_fts(cfg: dict[str, Any], conn: sqlite3.Connection) -> dict[str, int]:
    """
    Reindicizza le poche cartelle monitorate. Se un file esterno sparisce,
    viene rimosso silenziosamente da FTS5 senza errori né riferimenti rotti.
    """
    indexed = 0
    pruned = 0
    valid_doc_ids: set[str] = set()

    for rel_dir in cfg["paths"].get("monitored_readonly_dirs", []):
        d = resolve_path(rel_dir)
        if not d.exists():
            continue
        kind = d.name.lower()
        for fpath in d.rglob("*"):
            if not fpath.is_file() or fpath.suffix.lower() not in {".md", ".txt"}:
                continue
            try:
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            doc_id = stable_item_id("fs", str(fpath))
            valid_doc_ids.add(doc_id)
            title = fpath.stem.replace("_", " ").replace("-", " ")
            index_fts_doc(conn, doc_id=doc_id, kind=kind, title=title, body=content[:20000], path=str(fpath))
            indexed += 1

    rows = conn.execute("SELECT doc_id FROM notes_fts WHERE doc_id LIKE 'fs_%'").fetchall()
    for r in rows:
        if r["doc_id"] not in valid_doc_ids:
            conn.execute("DELETE FROM notes_fts WHERE doc_id = ?", (r["doc_id"],))
            pruned += 1

    conn.commit()
    return {"indexed": indexed, "pruned": pruned}


# ---------------------------------------------------------------------------
# Statistiche & contatore anti-accumulo
# ---------------------------------------------------------------------------


def get_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    def _safe_count(sql: str) -> int:
        try:
            row = conn.execute(sql).fetchone()
            return int(row["c"]) if row else 0
        except sqlite3.OperationalError:
            return 0

    kept = _safe_count("SELECT COUNT(*) AS c FROM seen_items WHERE status IN ('kept_theory', 'kept_try')")
    opened = _safe_count("SELECT COUNT(*) AS c FROM seen_items WHERE opened_at IS NOT NULL OR status = 'done'")
    discarded = _safe_count("SELECT COUNT(*) AS c FROM seen_items WHERE status = 'discarded'")
    pending_jobs = _safe_count("SELECT COUNT(*) AS c FROM jobs WHERE status IN ('pending', 'paused', 'deferred_ram')")
    urgent_pending = _safe_count("SELECT COUNT(*) AS c FROM jobs WHERE lane='urgent' AND status IN ('pending', 'paused', 'deferred_ram')")
    return {
        "kept_total": kept,
        "opened_or_done": opened,
        "discarded_total": discarded,
        "accumulation_ratio": round(opened / kept, 2) if kept > 0 else 1.0,
        "pending_jobs": pending_jobs,
        "urgent_pending_jobs": urgent_pending,
    }


# ---------------------------------------------------------------------------
# Helper anti-dispersione & ponte phone_4b (Step 2 incrementale)
# ---------------------------------------------------------------------------


def input_requires_pc(raw_text: str, kind: str = "text") -> bool:
    """
    Se l'input contiene un link, testo lungo o verifica web/anti-fuffa,
    instrada direttamente al PC (mimo/Qwen4) saltando giudizi del 4B.
    """
    if kind == "link":
        return True
    if re.search(r"https?://\S+", raw_text or "", re.IGNORECASE):
        return True
    if len((raw_text or "").strip()) > 600:
        return True
    return False


def get_active_projects(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM projects WHERE status = 'attivo' ORDER BY last_touched_at DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def find_twin_projects(conn: sqlite3.Connection, text: str, limit: int = 3) -> list[dict[str, Any]]:
    """
    Cerca progetti gemelli tra Attivi e Cimitero usando match su parole chiave + FTS5.
    """
    tokens = {
        t.lower()
        for t in re.findall(r"[a-zA-ZÀ-ÿ0-9]{4,}", text or "")
        if t.lower() not in {"fare", "cosa", "idea", "nuovo", "nuova", "progetto", "come", "sono", "alla", "dello", "della"}
    }
    if not tokens:
        return []
    rows = conn.execute(
        "SELECT id, title, status, summary, close_reason, reusable_parts FROM projects WHERE status IN ('attivo', 'cimitero')"
    ).fetchall()
    matches: list[tuple[int, dict[str, Any]]] = []
    for r in rows:
        hay = f"{r['title']} {r['summary']} {r['reusable_parts']}".lower()
        overlap = sum(1 for tok in tokens if tok in hay)
        if overlap >= 1:
            matches.append((overlap, dict(r)))
    matches.sort(key=lambda x: x[0], reverse=True)
    return [m[1] for m in matches[:limit]]


def get_latest_draft_tone(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT draft_tone FROM raw_inputs WHERE draft_tone IS NOT NULL AND draft_tone != '' ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    return str(row["draft_tone"]) if row else ""


def compute_live_energy_signal(conn: sqlite3.Connection, today: str | None = None) -> dict[str, Any] | None:
    """
    Legge in modo fault-isolated gli ultimi eventi di oggi da `core_events`:
    - `mood_checkin` (da `umore_mente`)
    - `free_hours_today` (da `calendario_agenda`)
    Restituisce `{"suggested_energy", "reason", "source", ...}` oppure None se non ci sono segnali oggi.
    """
    today_s = (today or local_today_str())[:10]
    mood_pl: dict[str, Any] | None = None
    cal_pl: dict[str, Any] | None = None
    try:
        rows = conn.execute(
            "SELECT event_type, payload_json, created_at FROM core_events WHERE event_type IN ('mood_checkin', 'free_hours_today') ORDER BY id DESC LIMIT 30"
        ).fetchall()
        for r in rows:
            et = str(r["event_type"] or "")
            try:
                pl = json.loads(r["payload_json"] or "{}")
            except Exception:
                continue
            ev_date = str(pl.get("entry_date") or pl.get("date") or r["created_at"] or "")[:10]
            if ev_date != today_s:
                continue
            if et == "mood_checkin" and mood_pl is None:
                mood_pl = pl
            elif et == "free_hours_today" and cal_pl is None:
                cal_pl = pl
            if mood_pl is not None and cal_pl is not None:
                break
    except Exception:
        return None

    valid = {"scarico", "normale", "carico"}
    m_e = str((mood_pl or {}).get("suggested_energy") or "").lower()
    if m_e not in valid:
        m_e = ""
    c_e = str((cal_pl or {}).get("suggested_energy") or "").lower()
    if c_e not in valid:
        c_e = ""

    if not m_e and not c_e:
        return None

    m_part = ""
    if m_e and mood_pl:
        stress = mood_pl.get("stress")
        mood_v = mood_pl.get("mood")
        en_v = mood_pl.get("energy")
        if stress is not None and int(stress) >= 4:
            m_part = f"da Umore (stress {stress}/5)"
        elif mood_v is not None and en_v is not None:
            m_part = f"da Umore (umore {mood_v}/5, energia {en_v}/5)"
        else:
            m_part = "da Umore"

    c_part = ""
    if c_e and cal_pl:
        fh = cal_pl.get("free_hours_today")
        c_part = f"{fh}h libere in Calendario" if fh is not None else "da Calendario"

    if m_e and c_e:
        # Regola anti-sovraccarico: se uno dei due indica scarico, vince scarico
        final_e = "scarico" if (m_e == "scarico" or c_e == "scarico") else m_e
        return {
            "suggested_energy": final_e,
            "reason": f"{final_e} · {m_part} + {c_part}",
            "source": "combined",
            "date": today_s,
        }
    if m_e:
        return {
            "suggested_energy": m_e,
            "reason": f"{m_e} · {m_part}",
            "source": "mood_checkin",
            "date": today_s,
        }
    return {
        "suggested_energy": c_e,
        "reason": f"{c_e} · {c_part}",
        "source": "free_hours_today",
        "date": today_s,
    }


def reset_old_week_news(conn: sqlite3.Connection, week_id: str | None = None) -> int:
    """Pulisce le notizie unread/seen delle settimane precedenti senza toccare quelle 'saved'."""
    wid = week_id or current_week_id()
    cur = conn.execute(
        "DELETE FROM news_items WHERE week_id != ? AND status IN ('unread', 'seen', 'discarded')",
        (wid,),
    )
    conn.commit()
    return cur.rowcount


def insert_raw_capture(
    conn: sqlite3.Connection,
    *,
    raw_text: str,
    kind: str = "text",
    lane: str = "morning",
    profile: str = "fast",
    url: str = "",
    is_breadcrumb: bool = False,
    phone_pre_processed: bool = False,
    draft_fragments: Any = None,
    draft_tone: str = "",
    devil_advocate_qa: Any = None,
    quick_discard_reason: str = "",
    item_id: str | None = None,
) -> dict[str, Any]:
    """
    Salva un elemento nel Secchio preservando sempre `raw_text` intatto.
    Se contiene link o testo lungo, forza `routed_pc_skip_4b = True`.
    """
    text_val = (raw_text or "").strip()
    url_val = (url or "").strip()
    content = text_val if text_val else url_val
    if url_val and url_val not in content:
        content = f"{content}\n{url_val}".strip()

    eff_kind = "breadcrumb" if is_breadcrumb else (kind if kind in {"text", "link", "audio", "breadcrumb"} else "text")
    if url_val and not is_breadcrumb and eff_kind == "text":
        eff_kind = "link"

    force_pc = input_requires_pc(content, eff_kind)
    rid = item_id or stable_item_id("raw", f"{utc_now_iso()}:{secrets.token_hex(4)}:{content[:64]}")
    now = utc_now_iso()

    conn.execute(
        """
        INSERT OR IGNORE INTO raw_inputs(
            id, kind, content, lane, profile,
            phone_pre_processed, draft_fragments_json, draft_tone,
            devil_advocate_qa_json, quick_discard_reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rid,
            eff_kind,
            content,
            lane if lane in VALID_JOB_LANES else "morning",
            profile if profile in VALID_JOB_PROFILES else "fast",
            0 if force_pc else (1 if phone_pre_processed else 0),
            None if (force_pc or draft_fragments is None) else json.dumps(draft_fragments, ensure_ascii=False),
            None if (force_pc or not draft_tone) else draft_tone.strip(),
            None if (force_pc or devil_advocate_qa is None) else json.dumps(devil_advocate_qa, ensure_ascii=False),
            None if (force_pc or not quick_discard_reason) else quick_discard_reason.strip(),
            now,
        ),
    )
    conn.commit()
    return {
        "id": rid,
        "kind": eff_kind,
        "raw_text": content,
        "lane": lane,
        "profile": profile,
        "routed_pc_skip_4b": force_pc,
        "created_at": now,
    }


if __name__ == "__main__":
    config = load_config()
    dirs = ensure_directories(config)
    db_file = init_db(config)
    tok = ensure_app_token(config)
    mem = get_memory_status()
    ok_deep, _, req_deep = can_run_model(config, "deep")
    print(f"[MorningAI Core v2] OK")
    print(f"  Base dir : {BASE_DIR}")
    print(f"  DB       : {db_file}")
    print(f"  Cartelle : {len(dirs)} verificate/create")
    print(f"  Token    : {'ok' if tok else 'mancante'} ({len(tok)} caratteri)")
    print(f"  RAM      : {mem['free_gb']} GB liberi / {mem['total_gb']} GB totali (uso {mem['used_pct']}%)")
    print(f"  Deep OK  : {ok_deep} (soglia {req_deep} GB)")


# ==============================================================================
# Memoria IA trasparente (`user_memory_insights`) + Reset selettivo reversibile
# ==============================================================================

RESET_VALID_SCOPES = {
    "skills",
    "archivio",
    "daprovare",
    "progetti_attivi",
    "cimitero",
    "trofei",
    "chiacchiere",
    "storico_voti",
}


_NEWS_FB_RULES: dict[str, str] = {
    "pro_contro_finti": "Non inventare pro o contro generici né placeholder: lascia pro=[] e contro=[] se non ci sono evidenze reali nel testo.",
    "posso_farlo_inutile": "Se la notizia è informativa (policy, business, retro-hardware, annunci), imposta feasible=null e feasible_reason=''.",
    "troppo_generico": "Evita frasi vaghe: cita fatti concreti, numeri, versioni o nomi tecnici presenti nel testo.",
    "troppo_tecnico": "Usa un italiano semplice e comprensibile, spiegando brevemente eventuali sigle tecniche.",
}


def get_news_feedback_prompt_block(conn: sqlite3.Connection, engine_used: str | None = None) -> str:
    """Costruisce un blocco di istruzioni negative + 1 esempio positivo dai voti reali dell'utente."""
    try:
        if engine_used:
            neg_rows = conn.execute(
                """
                SELECT reason_tag, COUNT(*) AS c
                FROM news_summary_feedback
                WHERE engine_used = ? AND rating = -1 AND reason_tag IS NOT NULL AND reason_tag != ''
                GROUP BY reason_tag
                ORDER BY c DESC
                LIMIT 4
                """,
                (engine_used,),
            ).fetchall()
            pos_row = conn.execute(
                """
                SELECT summary_snapshot FROM news_summary_feedback
                WHERE engine_used = ? AND rating = 1 AND summary_snapshot IS NOT NULL AND summary_snapshot != ''
                ORDER BY created_at DESC LIMIT 1
                """,
                (engine_used,),
            ).fetchone()
        else:
            neg_rows = conn.execute(
                """
                SELECT reason_tag, COUNT(*) AS c
                FROM news_summary_feedback
                WHERE rating = -1 AND reason_tag IS NOT NULL AND reason_tag != ''
                GROUP BY reason_tag
                ORDER BY c DESC
                LIMIT 4
                """
            ).fetchall()
            pos_row = conn.execute(
                """
                SELECT summary_snapshot FROM news_summary_feedback
                WHERE rating = 1 AND summary_snapshot IS NOT NULL AND summary_snapshot != ''
                ORDER BY created_at DESC LIMIT 1
                """
            ).fetchone()
    except sqlite3.OperationalError:
        return ""

    rules: list[str] = []
    for r in neg_rows:
        tag = str(r["reason_tag"] or "").strip()
        if tag in _NEWS_FB_RULES:
            rules.append(f"- {_NEWS_FB_RULES[tag]}")
    if not rules and not pos_row:
        return ""
    lines = ["Regole apprese dai feedback utente:"] + rules
    if pos_row and str(pos_row["summary_snapshot"] or "").strip():
        snap = str(pos_row["summary_snapshot"]).strip()[:220]
        lines.append(f"Esempio di sintesi apprezzata (solo stile, non copiare il contenuto): \"{snap}\"")
    return "\n".join(lines)


def get_news_feedback_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """Restituisce statistiche aggregate per motore (algo, pc_local, android_phone)."""
    engines: dict[str, dict[str, Any]] = {}
    for eng in ("algo", "pc_local", "android_phone"):
        engines[eng] = {"total": 0, "positive": 0, "negative": 0, "positive_pct": None, "top_reasons": []}
    try:
        rows = conn.execute(
            "SELECT engine_used, rating, COUNT(*) AS c FROM news_summary_feedback GROUP BY engine_used, rating"
        ).fetchall()
        for r in rows:
            eng = str(r["engine_used"] or "algo")
            if eng not in engines:
                engines[eng] = {"total": 0, "positive": 0, "negative": 0, "positive_pct": None, "top_reasons": []}
            c = int(r["c"])
            engines[eng]["total"] += c
            if int(r["rating"]) > 0:
                engines[eng]["positive"] += c
            else:
                engines[eng]["negative"] += c
        for eng, st in engines.items():
            if st["total"] > 0:
                st["positive_pct"] = round((st["positive"] / st["total"]) * 100)
            rs = conn.execute(
                """
                SELECT reason_tag, COUNT(*) AS c FROM news_summary_feedback
                WHERE engine_used = ? AND rating = -1 AND reason_tag IS NOT NULL AND reason_tag != ''
                GROUP BY reason_tag ORDER BY c DESC LIMIT 3
                """,
                (eng,),
            ).fetchall()
            st["top_reasons"] = [{"tag": str(x["reason_tag"]), "count": int(x["c"])} for x in rs]
    except sqlite3.OperationalError:
        pass
    return {
        "engines": engines,
        "prompt_block_pc": get_news_feedback_prompt_block(conn, "pc_local"),
        "prompt_block_phone": get_news_feedback_prompt_block(conn, "android_phone"),
    }


def get_user_memory_prompt_block(conn: sqlite3.Connection, max_items: int = 8) -> str:
    """Restituisce un blocco testuale compatto con le sole deduzioni `active=1` da iniettare nei prompt LLM."""
    try:
        rows = conn.execute(
            """
            SELECT category, insight_text, evidence_summary
            FROM user_memory_insights
            WHERE active=1
            ORDER BY weight DESC, updated_at DESC
            LIMIT ?
            """,
            (max_items,),
        ).fetchall()
    except Exception:
        return ""
    if not rows:
        return ""
    lines = ["Profilo personale osservato (usalo per calibrare proposte, dimensione e tono):"]
    for r in rows:
        ev = f" [{r['evidence_summary']}]" if r["evidence_summary"] else ""
        lines.append(f"- ({r['category']}) {r['insight_text']}{ev}")
    return "\n".join(lines)


def rebuild_user_memory(conn: sqlite3.Connection, cfg: dict[str, Any], llm=None) -> dict[str, Any]:
    """Ricostruisce le deduzioni automatiche `source='auto'` da Cimitero, Chiacchiere, DaProvare e voti (conserva `manual`)."""
    now = utc_now_iso()
    generated: list[tuple[str, str, str, str, float]] = []

    # 1. Pattern di abbandono dal Cimitero
    cem_rows = conn.execute("SELECT title, close_reason, summary FROM projects WHERE status='cimitero'").fetchall()
    if cem_rows:
        reason_counts: dict[str, int] = {}
        for r in cem_rows:
            hay = f"{r['close_reason'] or ''} {r['summary'] or ''}".lower()
            if any(k in hay for k in ("grosso", "scope", "compless", "lungo", "tropp")):
                reason_counts["troppo grosso"] = reason_counts.get("troppo grosso", 0) + 1
            elif any(k in hay for k in ("noia", "interesse", "stuf", "motiv")):
                reason_counts["noia / calo interesse"] = reason_counts.get("noia / calo interesse", 0) + 1
            elif any(k in hay for k in ("muro", "bug", "errore", "blocco", "tecnic")):
                reason_counts["muro tecnico"] = reason_counts.get("muro tecnico", 0) + 1
            elif any(k in hay for k in ("superat", "alternativ", "obsolet")):
                reason_counts["superato"] = reason_counts.get("superato", 0) + 1
            else:
                reason_counts["altro"] = reason_counts.get("altro", 0) + 1
        top_reason, top_cnt = max(reason_counts.items(), key=lambda kv: kv[1])
        if top_reason == "troppo grosso":
            txt = "Spezza ogni progetto in milestone chiudibili sotto i 60 minuti: il rischio principale è partire con uno scope troppo largo."
        elif top_reason == "noia / calo interesse":
            txt = "Dai priorità a deliverable visibili e usabili già nella prima sessione per evitare cali di slancio."
        elif top_reason == "muro tecnico":
            txt = "Isola subito il rischio tecnico principale con un mini-prototipo da 20 minuti prima di costruire il resto."
        else:
            txt = f"Monitora il motivo ricorrente di chiusura nel Cimitero ({top_reason}) prima di aprire nuovi progetti."
        generated.append((
            "auto_cimitero_pattern",
            "pattern_abbandono",
            txt,
            f"{top_cnt}/{len(cem_rows)} progetti nel Cimitero chiusi per '{top_reason}'",
            3.0,
        ))

    # 2. Interessi forti vs temi da evitare da vote_history / seen_items
    kept_sources = conn.execute(
        "SELECT source, COUNT(*) AS c FROM seen_items WHERE status IN ('kept','archived','daprovare') AND TRIM(source)!='' GROUP BY source ORDER BY c DESC LIMIT 3"
    ).fetchall()
    if kept_sources:
        top_s = ", ".join(f"{r['source']} ({r['c']})" for r in kept_sources)
        generated.append((
            "auto_interessi_fonti",
            "interesse_forte",
            f"Le fonti che tieni più spesso sono {kept_sources[0]['source']}: premia contenuti pratici simili e con applicazione diretta.",
            f"Top fonti tenute: {top_s}",
            2.4,
        ))

    disc_sources = conn.execute(
        "SELECT source, COUNT(*) AS c FROM seen_items WHERE status='discarded' AND TRIM(source)!='' GROUP BY source ORDER BY c DESC LIMIT 3"
    ).fetchall()
    if disc_sources and disc_sources[0]["c"] >= 3:
        top_d = ", ".join(f"{r['source']} ({r['c']})" for r in disc_sources)
        generated.append((
            "auto_evitare_fonti",
            "evitare",
            f"Scarti frequentemente contenuti da {disc_sources[0]['source']}: filtra prima il rumore generico e tieni solo novità ad alto impatto.",
            f"Fonti più scartate: {top_d}",
            2.0,
        ))

    # 3. Preferenze da Chiacchiere approvate e correzioni manuali
    ch_rows = conn.execute("SELECT bucket, corrected_bucket FROM chiacchiere").fetchall()
    if ch_rows:
        b_counts: dict[str, int] = {}
        corr_cnt = 0
        for r in ch_rows:
            b = (r["corrected_bucket"] or r["bucket"] or "altro").strip()
            b_counts[b] = b_counts.get(b, 0) + 1
            if r["corrected_bucket"]:
                corr_cnt += 1
        top_b, tb_cnt = max(b_counts.items(), key=lambda kv: kv[1])
        generated.append((
            "auto_chiacchiere_pref",
            "preferenza_chiacchiere",
            f"Nelle tue note libere ricorre spesso il bucket '{top_b}': collega nuove idee a questo filone invece di aprire rami scollegati.",
            f"{tb_cnt}/{len(ch_rows)} chiacchiere in '{top_b}' ({corr_cnt} correzioni manuali)",
            2.2,
        ))

    # 4. DaProvare accumulati vs progetti attivi
    dp_dir = resolve_path((cfg.get("paths") or {}).get("daprovare_dir") or (cfg.get("paths") or {}).get("library_daprovare") or "Library/DaProvare")
    dp_count = len(list(dp_dir.glob("*.md"))) if dp_dir.exists() else 0
    if dp_count >= 4:
        generated.append((
            "auto_daprovare_stile",
            "stile_lavoro",
            "Hai diversi esperimenti accumulati in DaProvare: inserisci piccoli test da 20–30 minuti nel Contorno invece di aggiungere nuovi tool.",
            f"{dp_count} note in Library/DaProvare",
            1.8,
        ))

    # Fallback costruttivo se il DB è ancora giovane
    if not generated:
        generated.append((
            "auto_stile_base",
            "stile_lavoro",
            "Preferisci deliverable concreti e brevi (45–90 min) con primo passo subito eseguibile e zero attrito.",
            "Profilo iniziale basato sulla configurazione MorningAI",
            1.2,
        ))

    # Upsert idempotente preservando stato `active` se l'utente ha disattivato una deduzione auto
    kept_auto_ids = set()
    for iid, cat, txt, ev, wt in generated:
        kept_auto_ids.add(iid)
        existing = conn.execute("SELECT active, source FROM user_memory_insights WHERE id=?", (iid,)).fetchone()
        if existing and existing["source"] == "manual":
            continue
        act = int(existing["active"]) if existing is not None else 1
        conn.execute(
            """
            INSERT INTO user_memory_insights(id, category, insight_text, evidence_summary, weight, active, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'auto', ?)
            ON CONFLICT(id) DO UPDATE SET
                category=excluded.category,
                insight_text=excluded.insight_text,
                evidence_summary=excluded.evidence_summary,
                weight=excluded.weight,
                updated_at=excluded.updated_at
            """,
            (iid, cat, txt, ev, wt, act, now),
        )
    conn.commit()
    rows = conn.execute("SELECT * FROM user_memory_insights ORDER BY weight DESC, updated_at DESC").fetchall()
    return {"ok": True, "rebuilt_auto": len(generated), "insights": [dict(r) for r in rows]}


def selective_system_reset(
    cfg: dict[str, Any],
    scopes: list[str],
    *,
    db_path_override: Path | None = None,
    library_root_override: Path | None = None,
    backups_root_override: Path | None = None,
) -> dict[str, Any]:
    """
    Esegue un reset selettivo e reversibile degli scope richiesti:
    1. Backup obbligatorio di state.db (API SQLite backup sicura in WAL) + cartelle Library selezionate.
    2. Pulizia granulare dei soli scope richiesti.
    3. Ricostruzione di notes_fts.
    Non tocca MAI config.json, feed RSS, news_items né data/plugins/*.db.
    """
    import shutil

    clean_scopes = [s.strip().lower() for s in scopes if s and s.strip().lower() in RESET_VALID_SCOPES]
    if not clean_scopes:
        raise ValueError("Nessuno scope valido selezionato.")

    db_path = db_path_override or resolve_path(cfg["paths"]["db"])
    lib_root = library_root_override or resolve_path("Library")
    backups_root = backups_root_override or resolve_path("backups")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = backups_root / f"pre_reset_{ts}"
    backup_dir.mkdir(parents=True, exist_ok=True)

    # 1. Backup sicuro di state.db via SQLite online backup API
    if db_path.is_file():
        src_con = sqlite3.connect(str(db_path))
        dst_con = sqlite3.connect(str(backup_dir / "state.db"))
        try:
            src_con.backup(dst_con)
        finally:
            dst_con.close()
            src_con.close()

    scope_dirs = {
        "archivio": lib_root / "Archivio",
        "daprovare": lib_root / "DaProvare",
        "progetti_attivi": lib_root / "Progetti" / "Attivi",
        "cimitero": lib_root / "Progetti" / "Cimitero",
        "trofei": lib_root / "Progetti" / "Trofei",
        "chiacchiere": lib_root / "Chiacchiere",
    }

    for sc in clean_scopes:
        d = scope_dirs.get(sc)
        if d and d.exists():
            rel = d.relative_to(lib_root)
            shutil.copytree(d, backup_dir / "Library" / rel, dirs_exist_ok=True)

    removed: dict[str, dict[str, int]] = {}

    def _wipe_md_files(folder: Path) -> int:
        if not folder.exists():
            return 0
        cnt = 0
        for f in folder.rglob("*"):
            if f.is_file():
                f.unlink(missing_ok=True)
                cnt += 1
        return cnt

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        for sc in clean_scopes:
            db_del = 0
            files_del = 0
            if sc == "skills":
                db_del += conn.execute("DELETE FROM skills").rowcount
            elif sc == "archivio":
                files_del += _wipe_md_files(scope_dirs["archivio"])
                db_del += conn.execute("DELETE FROM seen_items WHERE status IN ('kept','archived')").rowcount
                db_del += conn.execute("DELETE FROM notes_fts WHERE kind='archivio'").rowcount
            elif sc == "daprovare":
                files_del += _wipe_md_files(scope_dirs["daprovare"])
                db_del += conn.execute("DELETE FROM seen_items WHERE status='daprovare'").rowcount
                db_del += conn.execute("DELETE FROM notes_fts WHERE kind='daprovare'").rowcount
            elif sc == "progetti_attivi":
                files_del += _wipe_md_files(scope_dirs["progetti_attivi"])
                db_del += conn.execute("DELETE FROM active_projects").rowcount
                db_del += conn.execute("DELETE FROM projects WHERE status='attivo'").rowcount
                kv_set(conn, "menu_pinned_project_id", "")
            elif sc == "cimitero":
                files_del += _wipe_md_files(scope_dirs["cimitero"])
                db_del += conn.execute("DELETE FROM projects WHERE status='cimitero'").rowcount
                db_del += conn.execute("DELETE FROM notes_fts WHERE kind='cimitero'").rowcount
            elif sc == "trofei":
                files_del += _wipe_md_files(scope_dirs["trofei"])
                db_del += conn.execute("DELETE FROM projects WHERE status='trofeo'").rowcount
                db_del += conn.execute("DELETE FROM notes_fts WHERE kind='trofeo'").rowcount
            elif sc == "chiacchiere":
                files_del += _wipe_md_files(scope_dirs["chiacchiere"])
                db_del += conn.execute("DELETE FROM chiacchiere").rowcount
                db_del += conn.execute("DELETE FROM raw_inputs WHERE kind='chiacchiera' OR source='secchio'").rowcount
                db_del += conn.execute("DELETE FROM notes_fts WHERE kind='chiacchiera'").rowcount
            elif sc == "storico_voti":
                db_del += conn.execute("DELETE FROM vote_history").rowcount
                db_del += conn.execute("DELETE FROM seen_items WHERE status IN ('discarded','snoozed','tribunale')").rowcount
            removed[sc] = {"db_rows": db_del, "files": files_del}

        try:
            conn.execute("INSERT INTO notes_fts(notes_fts) VALUES('rebuild')")
        except Exception:
            pass
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "backup_dir": str(backup_dir),
        "scopes": clean_scopes,
        "removed": removed,
    }
