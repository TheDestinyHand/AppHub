"""Skeleton API minimo per un plugin Personal Hub."""

from __future__ import annotations


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL)"
        )
        conn.commit()
        if method == "GET" and subpath in ("", "/", "/summary"):
            cnt = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
            return 200, {"plugin": "esempio_plugin", "headline": f"{cnt} note esempio", "subline": "Plugin template pronto"}
        if method == "GET" and subpath == "/notes":
            rows = [dict(r) for r in conn.execute("SELECT * FROM notes ORDER BY id DESC").fetchall()]
            return 200, {"notes": rows}
        if method == "POST" and subpath == "/notes":
            txt = str(body.get("text") or "").strip()
            if not txt:
                return 400, {"error": "text_required"}
            conn.execute("INSERT INTO notes(text) VALUES (?)", (txt,))
            conn.commit()
            return 201, {"ok": True}
        return 404, {"error": "not_found"}
    finally:
        conn.close()
