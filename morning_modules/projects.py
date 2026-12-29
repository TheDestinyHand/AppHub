"""
Modulo isolato: Anti-dispersione, Progetti, Cimitero Utile, Rimescolatore e Tribunale.

Garanzie deterministiche (Python puro, indipendenti dall'LLM):
- Tetto rigido a `max_active_projects` (default 2): marca nuove proposte con `active_cap_blocked: true`.
- Progetto gemello (`twin_project_ref`): confronta nuove idee con Attivi e Cimitero.
- Autopsia pronta a 3 righe fisse nel Cimitero Utile.
- Eutanasia dopo 3 snooze (`max_snoozes_before_euthanasia: 3`): `final_decision_only: true`.
"""

from __future__ import annotations

from typing import Any

import morning_core as mc


def _ensure_autopsy_lines(conn) -> int:
    """Compila le 3 righe fisse per progetti in Cimitero privi di autopsia."""
    rows = conn.execute(
        """
        SELECT id, title, summary, close_reason, reusable_parts
        FROM projects
        WHERE status = 'cimitero'
          AND (autopsy_problem = '' OR autopsy_last_crumb = '' OR autopsy_reusable = '')
        """
    ).fetchall()
    updated = 0
    for r in rows:
        prob = r["summary"] or f"Obiettivo iniziale di '{r['title']}'"
        crumb = f"Chiuso per: {r['close_reason'] or 'non specificato'}"
        reus = r["reusable_parts"] or "Struttura/codice base riutilizzabile nel Rimescolatore"
        conn.execute(
            """
            UPDATE projects
            SET autopsy_problem=?, autopsy_last_crumb=?, autopsy_reusable=?, updated_at=?
            WHERE id=?
            """,
            (prob, crumb, reus, mc.utc_now_iso(), r["id"]),
        )
        updated += 1
    if updated:
        conn.commit()
    return updated


def run(ctx) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    max_active = int(ctx.cfg.get("runtime", {}).get("max_active_projects", 2))
    max_snoozes = int(ctx.cfg.get("runtime", {}).get("max_snoozes_before_euthanasia", 3))

    active_projects = mc.get_active_projects(ctx.conn)
    active_cap_reached = len(active_projects) >= max_active
    active_names = [p["title"] for p in active_projects[:max_active]]

    ctx.exports["active_projects_status"] = {
        "count": len(active_projects),
        "max_active": max_active,
        "cap_reached": active_cap_reached,
        "active_titles": active_names,
    }

    # 1. La Miccia (5 min) per ogni progetto attivo
    if ctx.enabled("miccia_5min"):
        for p in active_projects[:max_active]:
            miccia = p.get("miccia_5min") or f"Apri '{p['title']}' e lavora 5 minuti su un solo file."
            card = mc.make_card(
                card_id=f"miccia_{p['id']}_{ctx.today}",
                card_type="idea",
                title=f"Miccia (5 min): {p['title']}",
                hook=miccia,
                source="progetti_attivi",
                body_md=f"**Micro-mossa:** {miccia}\n\n{p.get('summary', '')}",
                score=8.5,
                topic="focus",
                priority=22,
                intent_bucket="utile",
                meta={"project_id": p["id"], "active_cap_blocked": False},
            )
            mc.upsert_card(ctx.conn, card)
            cards.append(card)

    # 2. Controllo "Progetto gemello" + tetto rigido su nuove idee chiacchiere
    if ctx.enabled("idee_approfondimento"):
        idea_rows = ctx.conn.execute(
            "SELECT * FROM chiacchiere WHERE bucket = 'idea_progetto' AND is_discarded = 0 ORDER BY created_at DESC LIMIT 3"
        ).fetchall()
        for r in idea_rows:
            twins = mc.find_twin_projects(ctx.conn, r["original_text"], limit=1)
            twin_ref = twins[0] if twins else None
            cid = mc.stable_item_id("idea_chk", r["id"])
            if twin_ref:
                card = mc.make_card(
                    card_id=cid,
                    card_type="twin_project",
                    title=f"Progetto gemello: {twin_ref['title']}",
                    hook=f"La nuova idea assomiglia a '{twin_ref['title']}' ({twin_ref['status']}). Integra, fondi o cestina?",
                    source="anti_dispersione",
                    body_md=(
                        f"**Nuova idea:** {r['original_text']}\n\n"
                        f"**Gemello trovato:** {twin_ref['title']} (`{twin_ref['status']}`)\n"
                        f"**Pezzi riusabili:** {twin_ref.get('reusable_parts') or '-'}"
                    ),
                    score=7.8,
                    topic="anti_dispersione",
                    priority=28,
                    intent_bucket="utile",
                    actions={
                        "right": {"label": "Integra nel gemello"},
                        "left": {"label": "Cestina duplicato"},
                        "up": {"label": "Fondi / Approfondisci"},
                        "down": {"label": "Dopo"},
                    },
                    meta={
                        "twin_project_ref": twin_ref["id"],
                        "active_cap_blocked": active_cap_reached,
                        "active_to_pause": active_names if active_cap_reached else [],
                    },
                )
            else:
                hook = (
                    f"Tetto 2 progetti raggiunto ({', '.join(active_names)}). Mettine in pausa uno prima."
                    if active_cap_reached
                    else f"Nuova idea dal Secchio: {r['original_text'][:180]}"
                )
                card = mc.make_card(
                    card_id=cid,
                    card_type="idea",
                    title=f"Idea: {r['original_text'][:70]}",
                    hook=hook,
                    source="chiacchiere",
                    body_md=r["original_text"],
                    score=7.0,
                    topic="idee",
                    priority=35,
                    intent_bucket="utile",
                    meta={
                        "twin_project_ref": None,
                        "active_cap_blocked": active_cap_reached,
                        "active_to_pause": active_names if active_cap_reached else [],
                    },
                )
            mc.upsert_card(ctx.conn, card)
            ctx.conn.execute(
                "UPDATE seen_items SET twin_project_ref=?, active_cap_blocked=? WHERE id=?",
                (twin_ref["id"] if twin_ref else None, 1 if active_cap_reached else 0, cid),
            )
            cards.append(card)

    # 3. Autopsia pronta nel Cimitero Utile
    if ctx.enabled("cimitero_trofei"):
        autopsies_fixed = _ensure_autopsy_lines(ctx.conn)
        ctx.exports["cimitero_autopsies_filled"] = autopsies_fixed

    # 4. Rimescolatore (più forte nel no_news_day)
    if ctx.enabled("rimescolatore"):
        pool = ctx.conn.execute(
            "SELECT title, status, reusable_parts FROM projects WHERE status IN ('cimitero', 'trofeo') ORDER BY RANDOM() LIMIT 2"
        ).fetchall()
        if len(pool) == 2:
            title = f"Rimescolatore: {pool[0]['title']} × {pool[1]['title']}"
            hook = "Un solo esperimento da 15 min combinando i pezzi già fatti senza ripartire da zero."
            body = (
                f"- **A ({pool[0]['status']}):** {pool[0]['title']} — {pool[0]['reusable_parts'] or 'pezzi base'}\n"
                f"- **B ({pool[1]['status']}):** {pool[1]['title']} — {pool[1]['reusable_parts'] or 'pezzi base'}"
            )
        else:
            title = "Rimescolatore: ricicla un pezzo già chiuso"
            hook = "Quando popolerai Cimitero/Trofei, qui apparirà un mashup pronto di 2 vecchie idee."
            body = hook
        card = mc.make_card(
            card_id=f"mashup_{ctx.today}",
            card_type="rimescolatore",
            title=title,
            hook=hook,
            source="rimescolatore",
            body_md=body,
            score=7.2,
            topic="mashup",
            priority=32 if ctx.no_news_day else 55,
            intent_bucket="sfizio",
        )
        mc.upsert_card(ctx.conn, card)
        cards.append(card)

    # 5. Tribunale + eutanasia dopo 3 snooze
    if ctx.enabled("tribunale"):
        rows = ctx.conn.execute(
            """
            SELECT * FROM seen_items
            WHERE status = 'tribunale' OR snooze_count >= ?
            ORDER BY snooze_count DESC, updated_at ASC
            LIMIT 5
            """,
            (max_snoozes,),
        ).fetchall()
        for r in rows:
            final_only = int(r["snooze_count"]) >= max_snoozes or bool(r["final_decision_only"])
            actions = (
                {
                    "right": {"label": "Fallo oggi"},
                    "left": {"label": "Brucialo"},
                }
                if final_only
                else {
                    "right": {"label": "Apri oggi"},
                    "left": {"label": "Brucia"},
                    "up": {"label": "Manda al Tutor"},
                    "down": {"label": "Snooze"},
                }
            )
            card = mc.make_card(
                card_id=f"trib_{r['id']}_{ctx.today}",
                card_type="tribunale",
                title=f"{'DECISIONE FINALE' if final_only else 'Tribunale'}: {r['title'][:80]}",
                hook=(
                    f"Rimandata {r['snooze_count']} volte: niente più snooze. Fallo oggi o brucialo."
                    if final_only
                    else r["hook"] or "Vecchia voce in sospeso."
                ),
                source=r["source"],
                url=r["url"],
                body_md=r["body_md"],
                priority=18 if final_only else 38,
                intent_bucket="utile",
                actions=actions,
                meta={"final_decision_only": final_only, "snooze_count": int(r["snooze_count"])},
            )
            cards.append(card)

    ctx.conn.commit()
    return cards
