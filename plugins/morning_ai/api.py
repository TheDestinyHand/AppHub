"""Plugin `morning_ai` — API riassuntiva per l'Hub senza rompere /api/v1/..."""

from __future__ import annotations

import morning_core as mc


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    if method == "GET" and subpath in {"", "/", "/summary"}:
        conn = ctx["connect_core_db"]()
        try:
            wid = mc.current_week_id()
            unread_news = conn.execute(
                "SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND status='unread' AND summary_status != 'pending'",
                (wid,),
            ).fetchone()["c"]
            active_proj = conn.execute(
                "SELECT COUNT(*) AS c FROM active_projects WHERE status='attivo'"
            ).fetchone()["c"]
            skills_n = conn.execute("SELECT COUNT(*) AS c FROM skills").fetchone()["c"]
            stats = mc.get_stats(conn)
        finally:
            conn.close()
        return 200, {
            "plugin": "morning_ai",
            "headline": f"{unread_news} notizie pronte · {active_proj} progetti attivi",
            "subline": f"{skills_n} skill · {stats['pending_jobs']} job in coda",
        }
    return 404, {"error": "not_found"}
