"""
Modulo isolato: Igiene & Report (zero dipendenze dagli altri moduli).
- Pulizia chirurgica settimanale (Python puro, zero LLM, esclude Archivio/Trofei/protetti)
- Meta-Audit settimanale (`weekly_feed_suggestions: true`)
- Scheda mensile "Cosa hai evitato e cosa hai chiuso" (`--force-monthly`)
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import morning_core as mc

PROTECTED_PARTS = {"archivio", "trofei", "cestinotemp"}
PROTECTED_NAMES = {"readme.md", ".gitkeep", "state.db", "config.json"}


def _pick_stale_file(cfg: dict[str, Any], stale_days: int) -> dict[str, Any] | None:
    cutoff = time.time() - (stale_days * 86400)
    for rel_dir in cfg["paths"].get("monitored_readonly_dirs", []):
        d = mc.resolve_path(rel_dir)
        if not d.exists():
            continue
        if any(part.lower() in PROTECTED_PARTS for part in d.parts):
            continue
        for fpath in sorted(d.rglob("*")):
            if not fpath.is_file():
                continue
            if fpath.name.lower() in PROTECTED_NAMES:
                continue
            if any(part.lower() in PROTECTED_PARTS for part in fpath.parts):
                continue
            try:
                mtime = fpath.stat().st_mtime
            except OSError:
                continue
            if mtime <= cutoff:
                age_days = int((time.time() - mtime) / 86400)
                return {"path": str(fpath), "name": fpath.name, "age_days": age_days}
    return None


def _build_weekly_feed_suggestions(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = [
        {"group": "ai_hw", "name": "LM Studio Blog", "site_url": "https://lmstudio.ai/blog", "url": "https://lmstudio.ai/blog/rss.xml", "why": "Confronti pratici quantizzazione/Vulkan su GPU consumer."},
        {"group": "dev_build", "name": "Polars Blog", "site_url": "https://pola.rs/posts/", "url": "https://pola.rs/posts/index.xml", "why": "Ottimizzazioni Python/dati locali ad alte prestazioni."},
        {"group": "dev_build", "name": "Simon Willison TIL", "site_url": "https://til.simonwillison.net/", "url": "https://til.simonwillison.net/atom/all", "why": "Micro-appunti pragmatici SQLite/CLI/Python."},
        {"group": "ai_hw", "name": "Intel OpenVINO Blog", "site_url": "https://blog.openvino.ai/", "url": "https://blog.openvino.ai/feed", "why": "Aggiornamenti Xe2/Arc e inferenza locale."},
    ]
    out: list[dict[str, Any]] = []
    for c in candidates:
        out.append({**c, "already_added": mc.is_feed_in_config(cfg, c["url"])})
    return out[:2]


def run(ctx) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    now_dt = datetime.now()

    # 1. Carta "Pulizia chirurgica" (Python puro, zero LLM, 1 volta/settimana)
    if ctx.enabled("surgical_cleanup"):
        is_cleanup_day = now_dt.weekday() == 6 or ctx.force_audit or ctx.no_news_day
        if is_cleanup_day:
            stale_days = int(ctx.cfg.get("runtime", {}).get("surgical_cleanup_stale_days", 30))
            stale = _pick_stale_file(ctx.cfg, stale_days)
            if stale:
                card = mc.make_card(
                    card_id=f"cleanup_{ctx.today}",
                    card_type="surgical_cleanup",
                    title=f"Pulizia chirurgica: {stale['name']}",
                    hook=f"Fermo da {stale['age_days']} giorni. Lo spostiamo in CestinoTemp/ o lo teniamo?",
                    source="pulizia_python",
                    body_md=f"Percorso: `{stale['path']}`\nEtà: **{stale['age_days']} giorni**",
                    priority=65,
                    intent_bucket="utile",
                    actions={
                        "right": {"label": "Tieni ancora"},
                        "left": {"label": "Sposta in CestinoTemp/"},
                    },
                    meta={"file_path": stale["path"], "age_days": stale["age_days"]},
                )
                cards.append(card)
            else:
                ctx.exports["surgical_cleanup"] = f"nessun_file_oltre_{stale_days}_giorni"

    # 2. Meta-Audit settimanale (con suggerimenti nuovi feed)
    should_audit = (
        ctx.force_audit
        or bool(ctx.prefs.get("force_audit"))
        or now_dt.weekday() == 6
    )
    if ctx.enabled("meta_audit") and should_audit:
        week_key = f"{now_dt.isocalendar().year}-W{now_dt.isocalendar().week:02d}"
        stats = mc.get_stats(ctx.conn)
        llama_rows = ctx.conn.execute(
            "SELECT ROUND(AVG(prefill_tps),1) AS avg_pre, ROUND(AVG(decode_tps),1) AS avg_dec, COUNT(*) AS n FROM llama_runs"
        ).fetchone()
        chiac_err = ctx.conn.execute(
            "SELECT COUNT(*) AS n FROM chiacchiere WHERE diverges_from_phone = 1"
        ).fetchone()["n"]

        feed_suggestions = (
            _build_weekly_feed_suggestions(ctx.cfg)
            if ctx.enabled("weekly_feed_suggestions")
            else []
        )
        summary = {
            "week_key": week_key,
            "stats": stats,
            "llama_trend": {
                "runs": int(llama_rows["n"] or 0),
                "avg_prefill_tps": llama_rows["avg_pre"],
                "avg_decode_tps": llama_rows["avg_dec"],
            },
            "chiacchiere_phone_divergences": int(chiac_err or 0),
            "borderline_rejects": ctx.exports.get("borderline_rejects", []),
            "weekly_feed_suggestions": feed_suggestions,
        }
        ctx.exports["audit"] = summary
        ctx.conn.execute(
            """
            INSERT INTO meta_audits(week_key, summary_json, feed_suggestions_json, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(week_key) DO UPDATE SET
                summary_json=excluded.summary_json,
                feed_suggestions_json=excluded.feed_suggestions_json
            """,
            (week_key, json.dumps(summary, ensure_ascii=False), json.dumps(feed_suggestions, ensure_ascii=False), mc.utc_now_iso()),
        )
        ctx.conn.commit()

        card = mc.make_card(
            card_id=f"audit_{week_key}",
            card_type="meta_audit",
            title=f"Meta-Audit {week_key}",
            hook=f"Nuovi feed proposti: {len(feed_suggestions)}",
            source="meta_audit",
            body_md="",
            priority=60,
            intent_bucket="utile",
            meta=summary,
        )
        cards.append(card)

    # 3. Scheda mensile "Cosa hai evitato e cosa hai chiuso"
    monthly_day = int(ctx.cfg.get("runtime", {}).get("monthly_report_day", 1))
    should_monthly = ctx.force_monthly or now_dt.day == monthly_day
    if ctx.enabled("monthly_report") and should_monthly:
        month_key = now_dt.strftime("%Y-%m")
        trophies = ctx.conn.execute("SELECT COUNT(*) AS c FROM projects WHERE status = 'trofeo'").fetchone()["c"]
        cemetery = ctx.conn.execute("SELECT COUNT(*) AS c FROM projects WHERE status = 'cimitero'").fetchone()["c"]
        avoided = ctx.conn.execute("SELECT COUNT(*) AS c FROM seen_items WHERE status = 'discarded'").fetchone()["c"]
        report = {
            "month_key": month_key,
            "trofei_chiusi": int(trophies),
            "autopsie_cimitero": int(cemetery),
            "fuffa_evitata": int(avoided),
            "title": "Cosa hai evitato e cosa hai chiuso",
        }
        ctx.exports["monthly_report"] = report
        ctx.conn.execute(
            """
            INSERT INTO monthly_reports(month_key, summary_json, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(month_key) DO UPDATE SET summary_json=excluded.summary_json
            """,
            (month_key, json.dumps(report, ensure_ascii=False), mc.utc_now_iso()),
        )
        ctx.conn.commit()
        card = mc.make_card(
            card_id=f"monthly_{month_key}",
            card_type="monthly_report",
            title=f"Report mensile {month_key}: cosa hai evitato e chiuso",
            hook=f"Trofei: {trophies} · Autopsie Cimitero: {cemetery} · Scarti/fuffa evitata: {avoided}",
            source="monthly_report",
            body_md=(
                f"- **Trofei chiusi:** {trophies}\n"
                f"- **Autopsie Cimitero Utile:** {cemetery}\n"
                f"- **Fuffa / rumore schivato:** {avoided}\n"
            ),
            priority=62,
            intent_bucket="utile",
            meta=report,
        )
        cards.append(card)

    return cards
