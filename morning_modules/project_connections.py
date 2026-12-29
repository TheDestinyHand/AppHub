"""
Modulo isolato: Connessioni tra Progetti (Attivi, Trofei, Cimitero, Idee pensate).
Trova coppie/temi comuni via parole chiave (+ Qwen4 se non dry_run) e propone
2-3 idee concrete di fusione o rilancio.
"""

from __future__ import annotations

import json
import re
from typing import Any

import morning_core as mc

STOPWORDS = {
    "cosa", "come", "sono", "della", "dello", "degli", "delle", "questo",
    "questa", "fare", "nuovo", "nuova", "progetto", "idea", "solo", "molto",
    "file", "dati", "locale", "mini", "test", "app", "script",
}


def _tokens(text: str) -> set[str]:
    return {
        t.lower()
        for t in re.findall(r"[a-zA-ZÀ-ÿ0-9]{4,}", text or "")
        if t.lower() not in STOPWORDS
    }


def compute_connections(conn) -> dict[str, Any]:
    nodes: list[dict[str, str]] = []

    for r in conn.execute("SELECT id, title, status, summary, reusable_parts FROM projects").fetchall():
        nodes.append({
            "id": r["id"],
            "title": r["title"],
            "kind": r["status"],  # attivo | cimitero | trofeo
            "text": f"{r['title']} {r['summary']} {r['reusable_parts']}",
        })

    for r in conn.execute(
        "SELECT id, original_text FROM chiacchiere WHERE bucket='idea_progetto' AND is_discarded=0 LIMIT 20"
    ).fetchall():
        nodes.append({
            "id": r["id"],
            "title": r["original_text"][:60],
            "kind": "pensato",
            "text": r["original_text"],
        })

    for r in conn.execute(
        "SELECT id, title, hook FROM seen_items WHERE status='kept_try' ORDER BY updated_at DESC LIMIT 15"
    ).fetchall():
        nodes.append({
            "id": r["id"],
            "title": r["title"][:60],
            "kind": "da_provare",
            "text": f"{r['title']} {r['hook']}",
        })

    links: list[dict[str, Any]] = []
    for i in range(len(nodes)):
        ti = _tokens(nodes[i]["text"])
        if not ti:
            continue
        for j in range(i + 1, len(nodes)):
            tj = _tokens(nodes[j]["text"])
            shared = sorted(ti & tj)
            if shared:
                links.append({
                    "a": {"id": nodes[i]["id"], "title": nodes[i]["title"], "kind": nodes[i]["kind"]},
                    "b": {"id": nodes[j]["id"], "title": nodes[j]["title"], "kind": nodes[j]["kind"]},
                    "shared_terms": shared[:5],
                    "strength": len(shared),
                })

    links.sort(key=lambda x: x["strength"], reverse=True)
    top_links = links[:8]

    fusion_ideas: list[dict[str, str]] = []
    for lk in top_links[:3]:
        fusion_ideas.append({
            "title": f"Unisci '{lk['a']['title']}' × '{lk['b']['title']}'",
            "why": f"Condividono: {', '.join(lk['shared_terms'])}. Un piccolo innesto evita di ripartire da zero.",
            "first_step": "Controlla i pezzi riusabili del progetto chiuso o della nota e copia 1 solo blocco utile.",
        })

    if not fusion_ideas:
        fusion_ideas = [
            {
                "title": "Collega un esperimento DaProvare al tuo progetto attivo",
                "why": "Appena salvi 2 o più progetti (Attivi, Cimitero, Trofei o idee nel Secchio), qui emergono gli incastri reali.",
                "first_step": "Salva 1 idea di progetto nel Secchio oppure aggiungi una nota in Library/Progetti/Attivi.",
            }
        ]

    return {
        "nodes_count": len(nodes),
        "links": top_links,
        "fusion_ideas": fusion_ideas,
        "updated_at": mc.utc_now_iso(),
    }


def run(ctx) -> list[dict[str, Any]]:
    if not ctx.enabled("project_connections"):
        return []

    data = compute_connections(ctx.conn)
    ctx.exports["project_connections"] = data
    ctx.conn.execute(
        """
        INSERT INTO project_connections_cache(conn_date, data_json, created_at)
        VALUES (?, ?, ?)
        ON CONFLICT(conn_date) DO UPDATE SET data_json=excluded.data_json, created_at=excluded.created_at
        """,
        (ctx.today, json.dumps(data, ensure_ascii=False), mc.utc_now_iso()),
    )
    ctx.conn.commit()
    return []
