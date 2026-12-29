"""
MorningAI — Analisi di Fattibilità Idee/Progetti (`feasibility.py`).
Solo Python 3 stdlib, piena compatibilità `zero_ai` / `phone_standalone` / `pc_local`.
Tabella idempotente `feasibility_reports` in `data/state.db`.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

import morning_core as mc

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS feasibility_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL DEFAULT 'manual',
    target_id TEXT DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    input_text TEXT NOT NULL,
    score_overall INTEGER NOT NULL DEFAULT 50,
    verdict TEXT NOT NULL DEFAULT 'ridimensiona',
    est_hours_mvp REAL NOT NULL DEFAULT 4,
    est_hours_full REAL NOT NULL DEFAULT 16,
    skills_have_json TEXT DEFAULT '[]',
    skills_missing_json TEXT DEFAULT '[]',
    cost_hardware_note TEXT DEFAULT '',
    risks_json TEXT DEFAULT '[]',
    week1_drop_risk TEXT DEFAULT 'medio',
    mvp_2h_plan TEXT DEFAULT '',
    first_step_20min TEXT DEFAULT '',
    source_mode TEXT NOT NULL DEFAULT 'rules',
    created_at TEXT NOT NULL
);
"""


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _format_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    for k in ("skills_have", "skills_missing", "risks"):
        raw = d.pop(f"{k}_json", "[]")
        try:
            d[k] = json.loads(raw or "[]")
        except Exception:
            d[k] = []
    return d


def _analyze_rules(conn: sqlite3.Connection, title: str, text: str, max_active: int = 2) -> dict[str, Any]:
    low = f"{title} {text}".lower()
    active_count = 0
    try:
        active_count = int(conn.execute("SELECT COUNT(*) FROM active_projects WHERE status='attivo'").fetchone()[0])
    except Exception:
        pass

    score = 72
    risks: list[str] = []
    skills_have: list[str] = []
    skills_missing: list[str] = []
    cost_notes: list[str] = []
    est_mvp = 3.0
    est_full = 12.0

    # Segnali positivi (locale, Python, piccolo deliverable)
    for kw, lbl in (("python", "Python"), ("sqlite", "SQLite"), ("cli", "CLI"), ("script", "Scripting"), ("html", "Web vanilla"), ("js", "JavaScript"), ("godot", "Godot 2D"), ("duckdb", "DuckDB")):
        if kw in low:
            skills_have.append(lbl)
            score += 4
    if any(k in low for k in ("locale", "offline", "piccol", "mini", "micro", "mvp", "semplic", "2 ore", "veloce")):
        score += 8
        est_mvp = min(est_mvp, 2.0)

    # Segnali pesanti / rischi reali
    if any(k in low for k in ("cloud", "saas", "pagamento", "abbonament", "multi-tenant", "kubernetes", "aws", "azure", "gcp")):
        score -= 18
        est_mvp += 8
        est_full += 40
        risks.append("Infrastruttura cloud / manutenzione ricorrente elevata.")
        cost_notes.append("Possibili costi cloud o API a pagamento.")
    if any(k in low for k in ("a100", "h100", "cuda", "fine-tuning", "addestrare", "training", "miliardi di parametri", "70b", "cluster")):
        score -= 22
        est_mvp += 12
        est_full += 60
        risks.append("Richiede VRAM/GPU ben oltre il setup locale standard.")
        cost_notes.append("Hardware dedicato o noleggio GPU cloud necessario.")
        skills_missing.append("Training/fine-tuning su scala GPU")
    if any(k in low for k in ("mesi", "mese", "piattaforma", "ecosistema", "app mobile nativa", "ios", "marketplace", "social network", "completo")):
        score -= 16
        est_mvp += 6
        est_full += 35
        risks.append("Ambito troppo ampio per essere chiuso velocemente.")
    if any(k in low for k in ("api a pagamento", "openai api", "stripe", "fatturazion", "legale", "gdpr")):
        score -= 10
        risks.append("Dipendenze esterne o adempimenti legali/amministrativi.")
        cost_notes.append("Costi API terze parti o compliance.")

    if active_count >= max_active:
        score -= 12
        risks.append(f"Hai già {active_count} progetti attivi (soglia anti-accumulo: {max_active}).")

    if len(low.split()) < 6:
        risks.append("Idea ancora vaga: definisci un solo output verificabile.")
        score -= 6

    score = max(10, min(96, score))
    if score >= 70 and active_count < max_active:
        verdict = "fai_ora"
    elif score >= 48:
        verdict = "ridimensiona"
    elif score >= 28:
        verdict = "parcheggia"
    else:
        verdict = "scarta"

    drop_risk = "basso" if (score >= 72 and est_mvp <= 4) else ("alto" if (score < 48 or est_mvp >= 10) else "medio")
    short_title = (title or text[:48]).strip(" .")
    mvp_2h = f"Crea una sola versione CLI/pagina minima funzionante per '{short_title}' con dati di esempio in locale."
    step_20 = f"Scrivi 5 righe con l'input e l'output esatto di '{short_title}' e crea il file prototipo vuoto."

    return {
        "score_overall": int(score),
        "verdict": verdict,
        "est_hours_mvp": round(est_mvp, 1),
        "est_hours_full": round(est_full, 1),
        "skills_have": sorted(set(skills_have)),
        "skills_missing": sorted(set(skills_missing)),
        "cost_hardware_note": " ".join(cost_notes) if cost_notes else "Costo ~€0: girabile in locale su PC standard.",
        "risks": risks or ["Nessun blocco tecnico critico evidente: tieni lo scope stretto."],
        "week1_drop_risk": drop_risk,
        "mvp_2h_plan": mvp_2h,
        "first_step_20min": step_20,
        "source_mode": "rules",
    }


def analyze_idea(
    cfg: dict[str, Any],
    conn: sqlite3.Connection,
    *,
    target_type: str = "manual",
    target_id: str = "",
    title: str = "",
    text: str = "",
    use_llm: bool = False,
) -> dict[str, Any]:
    ensure_tables(conn)
    clean_text = str(text or "").strip()
    clean_title = str(title or clean_text[:60]).strip()
    if not clean_text:
        return {"ok": False, "error": "text_required"}

    max_act = int(((cfg or {}).get("runtime") or {}).get("max_active_projects") or 2)
    res = _analyze_rules(conn, clean_title, clean_text, max_active=max_act)

    now = mc.utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO feasibility_reports(
            target_type, target_id, title, input_text, score_overall, verdict,
            est_hours_mvp, est_hours_full, skills_have_json, skills_missing_json,
            cost_hardware_note, risks_json, week1_drop_risk, mvp_2h_plan,
            first_step_20min, source_mode, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(target_type or "manual"),
            str(target_id or ""),
            clean_title,
            clean_text,
            res["score_overall"],
            res["verdict"],
            res["est_hours_mvp"],
            res["est_hours_full"],
            json.dumps(res["skills_have"], ensure_ascii=False),
            json.dumps(res["skills_missing"], ensure_ascii=False),
            res["cost_hardware_note"],
            json.dumps(res["risks"], ensure_ascii=False),
            res["week1_drop_risk"],
            res["mvp_2h_plan"],
            res["first_step_20min"],
            res["source_mode"],
            now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM feasibility_reports WHERE id=?", (cur.lastrowid,)).fetchone()
    return {"ok": True, "report": _format_row(row)}


def list_reports(conn: sqlite3.Connection, target_type: str = "", target_id: str = "", limit: int = 30) -> list[dict[str, Any]]:
    ensure_tables(conn)
    sql = "SELECT * FROM feasibility_reports WHERE 1=1"
    params: list[Any] = []
    if target_type:
        sql += " AND target_type=?"
        params.append(target_type)
    if target_id:
        sql += " AND target_id=?"
        params.append(target_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    return [_format_row(r) for r in conn.execute(sql, params).fetchall()]


def promote_step(conn: sqlite3.Connection, report_id: int) -> dict[str, Any]:
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM feasibility_reports WHERE id=?", (int(report_id),)).fetchone()
    if not row:
        return {"ok": False, "error": "not_found"}
    step_txt = f"[20 min] {row['first_step_20min']}"
    rid = mc.add_raw_input(conn, source="feasibility", lane="morning", raw_text=step_txt)
    return {"ok": True, "raw_input_id": rid, "text": step_txt}
