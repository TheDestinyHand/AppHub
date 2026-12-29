"""
Modulo isolato: Skill tracker (`da_imparare` / `da_approfondire` / `assimilata`).
Popola seed iniziali puliti e propone skill emerse da Archivio / Trofei / Cimitero.
"""

from __future__ import annotations

from typing import Any

import morning_core as mc

SEED_SKILLS = [
    ("SQLite WAL & FTS5", "data", "assimilata", "Implementato in MorningAI core", "Esplora ranking BM25 avanzato"),
    ("DuckDB locale per CSV/Parquet", "data", "da_approfondire", "Radar dev_build", "Prova una query join su file locali reali"),
    ("llama.cpp Vulkan tuning (Intel Arc)", "ai_hw", "da_approfondire", "Qwen4-35B-A3B", "Confronta tempi prefill/decode dopo update driver"),
    ("faster-whisper su CPU", "ai_hw", "da_imparare", "Secchio vocale", "Testa una trascrizione reale da 20 secondi"),
    ("Godot 2D UI & gesture swipe", "gamedev", "da_imparare", "Idea su misura", "Crea una scena vuota con nodo trascinabile"),
]


def _guess_category(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("vulkan", "ollama", "llama", "gguf", "arc", "whisper", "llm")):
        return "ai_hw"
    if any(k in low for k in ("duckdb", "sqlite", "polars", "pandas", "sql")):
        return "data"
    if any(k in low for k in ("godot", "2d", "sprite", "game")):
        return "gamedev"
    if any(k in low for k in ("python", "cli", "mcp", "script")):
        return "python"
    return "altro"


def run(ctx) -> list[dict[str, Any]]:
    if not ctx.enabled("skills"):
        return []

    now = mc.utc_now_iso()
    existing_count = ctx.conn.execute("SELECT COUNT(*) AS c FROM skills").fetchone()["c"]
    if existing_count == 0:
        for name, cat, status, ref, nxt in SEED_SKILLS:
            ctx.conn.execute(
                """
                INSERT OR IGNORE INTO skills(id, name, category, status, source_ref, notes, next_step, updated_at)
                VALUES (?, ?, ?, ?, ?, '', ?, ?)
                """,
                (mc.stable_item_id("sk", name), name, cat, status, ref, nxt, now),
            )
        ctx.conn.commit()

    # Proposta leggera da ultimi elementi promossi o trofei (senza duplicati)
    rows = ctx.conn.execute(
        "SELECT id, title, topic FROM seen_items WHERE status IN ('kept_theory', 'kept_try') ORDER BY updated_at DESC LIMIT 3"
    ).fetchall()
    for r in rows:
        label = r["title"].strip()[:48]
        if not label:
            continue
        ctx.conn.execute(
            """
            INSERT OR IGNORE INTO skills(id, name, category, status, source_ref, notes, next_step, updated_at)
            VALUES (?, ?, ?, 'da_imparare', ?, 'Emersa da scheda promossa', 'Apri la fonte e annota 1 concetto chiave', ?)
            """,
            (mc.stable_item_id("sk", label), label, _guess_category(f"{label} {r['topic']}"), r["id"], now),
        )
    ctx.conn.commit()

    counts = {
        r["status"]: int(r["c"])
        for r in ctx.conn.execute("SELECT status, COUNT(*) AS c FROM skills GROUP BY status").fetchall()
    }
    ctx.exports["skills_summary"] = {
        "da_imparare": counts.get("da_imparare", 0),
        "da_approfondire": counts.get("da_approfondire", 0),
        "assimilata": counts.get("assimilata", 0),
    }
    return []
