"""
Modulo isolato: Tutor / Second Brain (SQLite FTS5, zero embedding extra)
+ export offline per `phone_4b`:
  - `tutor_quiz_pack` (domande, risposte canoniche e concetti dal solo testo fonte)
  - `waiting_room_candidates` (3-4 letture lunghe promosse)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import morning_core as mc


def _pick_reading_candidates(cfg: dict[str, Any], limit: int = 4) -> list[dict[str, str]]:
    lib = cfg["paths"]["library"]
    out: list[dict[str, str]] = []
    for key in ("inbox_lettura", "archivio"):
        d = mc.resolve_path(lib[key])
        if not d.exists():
            continue
        for fpath in sorted(d.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            out.append({
                "id": mc.stable_item_id("wait", str(fpath)),
                "title": fpath.stem.replace("_", " ").replace("-", " "),
                "source_folder": key,
                "path": str(fpath),
                "excerpt": text[:600].strip(),
            })
            if len(out) >= limit:
                return out
    return out


def run(ctx) -> list[dict[str, Any]]:
    if not ctx.enabled("tutor"):
        return []

    wait_limit = int(ctx.cfg.get("runtime", {}).get("offline_reading_cache_count", 4))
    waiting = _pick_reading_candidates(ctx.cfg, limit=wait_limit)
    ctx.exports["waiting_room_candidates"] = waiting

    seed_title = "Nessuna lettura in InboxLettura — usa un file .md in Library/InboxLettura"
    seed_excerpt = "Aggiungi note o articoli promossi per attivare flashcard mirate dal solo testo fonte."
    source_path = ""
    if waiting:
        seed_title = waiting[0]["title"]
        seed_excerpt = waiting[0]["excerpt"]
        source_path = waiting[0]["path"]

    # Pacchetto compatto per uso offline sul telefono (`phone_4b`)
    quiz_pack = {
        "source_title": seed_title,
        "source_path": source_path,
        "concepts": [w["title"] for w in waiting[:3]],
        "flashcards": [
            {
                "q": f"Qual è il concetto chiave di '{seed_title}'?",
                "a": seed_excerpt[:180] or "Rivedi il testo fonte in InboxLettura.",
            },
            {
                "q": "Quale micro-esperimento da 15 min puoi provare oggi?",
                "a": f"Applica un solo concetto di '{seed_title}' a un file reale o mini-script.",
            },
            {
                "q": "È teoria da ricordare o tool da provare?",
                "a": "Separa in Archivio/ (teoria) oppure DaProvare/ (esperimento pratico).",
            },
        ],
    }
    ctx.exports["tutor_quiz_pack"] = quiz_pack

    card = mc.make_card(
        card_id=f"tutor_{ctx.today}",
        card_type="tutor",
        title=f"Tutor: {seed_title[:90]}",
        hook=seed_excerpt[:180],
        source="tutor_fts5",
        body_md=(
            f"{seed_excerpt}\n\n"
            f"**Micro-esperimento (15 min):** {quiz_pack['flashcards'][1]['a']}"
        ),
        score=8.0,
        topic="tutor",
        tags=["tutor", "spaced-repetition"],
        priority=45,
        intent_bucket="utile",
        meta={"quiz_pack_ready": True, "source_path": source_path},
    )
    mc.upsert_card(ctx.conn, card)
    ctx.conn.commit()
    return [card]
