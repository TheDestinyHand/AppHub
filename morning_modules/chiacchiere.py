"""
Modulo isolato: Chiacchiere a caso + ponte Livello 1 (`phone_4b`).

Regole:
- `raw_text` (`content`) NON viene mai sovrascritto dalle bozze del telefono.
- Input con link o testo lungo vengono instradati direttamente al PC (salta giudizi 4B).
- Report verifica mattutino: se Qwen4 coincide con la bozza 4B conferma in silenzio;
  se diverge mette il caso in cima (originale vs bozza 4B vs proposta Qwen4).
"""

from __future__ import annotations

import json
from typing import Any

import morning_core as mc
import morning_llm


def _heuristic_bucket(text: str) -> tuple[str, str]:
    low = text.lower()
    if any(k in low for k in ("lascia stare", "che nervoso", "bah", "sfogo", "che noia")):
        return "sfogo_da_buttare", "sfogo"
    if "http://" in low or "https://" in low or "cerca" in low or "controlla" in low:
        return "ricerca_link", "sicuro"
    if any(k in low for k in ("ero fermo", "briciola", "riprendere da")):
        return "briciola_pane", "sicuro"
    if any(k in low for k in ("idea", "potrei fare", "app", "script", "progetto")):
        return "idea_progetto", "dubbio"
    return "incerte_mistone", "dubbio"


def run(ctx) -> list[dict[str, Any]]:
    if not ctx.enabled("chiacchiere"):
        return []

    buckets = ctx.cfg.get("chiacchiere_buckets", [
        "idea_progetto", "ricerca_link", "task_veloce",
        "sfogo_da_buttare", "briciola_pane", "incerte_mistone",
    ])
    cards: list[dict[str, Any]] = []

    # 1. Smista raw_inputs non ancora processati
    raw_rows = ctx.conn.execute(
        "SELECT * FROM raw_inputs WHERE processed = 0 AND kind != 'link' ORDER BY created_at ASC LIMIT 20"
    ).fetchall()
    for r in raw_rows:
        raw_text = r["content"]
        skip_4b = mc.input_requires_pc(raw_text, r["kind"])
        phone_draft_bucket = ""
        if not skip_4b and r["draft_fragments_json"]:
            try:
                frags = json.loads(r["draft_fragments_json"])
                if isinstance(frags, list) and frags:
                    phone_draft_bucket = str(frags[0].get("bucket", ""))
            except json.JSONDecodeError:
                phone_draft_bucket = ""

        # Classificazione deterministica (o via Qwen4 se online e non dry_run)
        assigned_bucket, conf = _heuristic_bucket(raw_text)
        if not ctx.dry_run:
            llm_out = ctx.llm.chat(
                profile="deep",
                system=(
                    "Classifica questo pensiero in UNO solo di questi cassetti: "
                    f"{', '.join(buckets)}. Rispondi SOLO JSON: {{\"bucket\":\"...\",\"confidence\":\"sicuro|dubbio|sfogo\"}}"
                ),
                prompt=f"Frase originale: {raw_text}",
                task="chiacchiere_classify",
                max_tokens=120,
            )
            parsed = morning_llm.extract_json_object(llm_out or "")
            if isinstance(parsed, dict) and parsed.get("bucket") in buckets:
                assigned_bucket = parsed["bucket"]
                conf = parsed.get("confidence", conf)

        diverges = 1 if (phone_draft_bucket and phone_draft_bucket != assigned_bucket) else 0
        cid = mc.stable_item_id("chiac", f"{r['id']}:{raw_text[:40]}")
        now = mc.utc_now_iso()
        ctx.conn.execute(
            """
            INSERT OR IGNORE INTO chiacchiere(
                id, raw_input_id, original_text, bucket, confidence,
                phone_draft_bucket, diverges_from_phone, draft_tone,
                report_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid,
                r["id"],
                raw_text,  # MAI sovrascritto
                assigned_bucket,
                conf,
                phone_draft_bucket or None,
                diverges,
                r["draft_tone"],
                ctx.today,
                now,
                now,
            ),
        )
        ctx.conn.execute("UPDATE raw_inputs SET processed = 1 WHERE id = ?", (r["id"],))

    ctx.conn.commit()

    # 2. Report verifica mattutino: divergenze 4B vs Qwen4 SEMPRE in cima
    if ctx.enabled("chiacchiere_daily_report"):
        rows = ctx.conn.execute(
            """
            SELECT * FROM chiacchiere
            WHERE is_verified = 0 AND is_discarded = 0
            ORDER BY diverges_from_phone DESC, created_at DESC
            LIMIT 10
            """
        ).fetchall()
        divergent = [dict(r) for r in rows if r["diverges_from_phone"]]
        silent_matches = [dict(r) for r in rows if r["phone_draft_bucket"] and not r["diverges_from_phone"]]
        others = [dict(r) for r in rows if not r["phone_draft_bucket"]]

        ctx.exports["chiacchiere_report_summary"] = {
            "divergences": len(divergent),
            "silent_confirmed_matches": len(silent_matches),
            "pending_review": len(others),
        }

        if divergent or others:
            lines = []
            for item in divergent:
                lines.append(
                    f"- **DIVERGENZA** | \"{item['original_text']}\" -> 4B: `{item['phone_draft_bucket']}` vs PC: `{item['bucket']}`"
                )
            for item in others:
                lines.append(
                    f"- \"{item['original_text']}\" -> `{item['bucket']}` ({item['confidence']})"
                )
            card = mc.make_card(
                card_id=f"chiac_report_{ctx.today}",
                card_type="chiacchiera_report",
                title=f"Verifica chiacchiere ({len(divergent)} divergenze, {len(silent_matches)} conferme silenziose)",
                hook=f"{len(divergent)} casi in cui PC e bozza 4B divergono." if divergent else f"{len(others)} frammenti da confermare.",
                source="chiacchiere",
                body_md="\n".join(lines),
                confidence="dubbio" if divergent else "sicuro",
                priority=10 if divergent else 25,
                intent_bucket="utile",
                meta={
                    "divergent_items": divergent,
                    "silent_confirmed_count": len(silent_matches),
                },
            )
            mc.upsert_card(ctx.conn, card)
            cards.append(card)

    return cards
