"""
Plugin autonomo `calendario_agenda` — Agenda leggera, Scadenze reali & Blocchi tempo.
DB dedicato: `data/plugins/calendario_agenda.db`.
Ponte bidirezionale:
- pubblica eventi/scadenze futuri come `deadline` su `core_events` (letti da `/api/v1/widget/summary`)
- calcola e pubblica `free_hours_today` (scarico / normale / carico) per il Menu di MorningAI
- importa in sola lettura (fault-isolated) Eventi Cucina e Ricorrenti Spese se i plugin sono attivi.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any

import morning_core as mc
import morning_plugins

VALID_CATEGORIES = ("progetto", "palestra", "cucina", "scadenza", "personale", "altro")
VALID_STATUSES = ("planned", "done", "skipped")
USABLE_DAY_HOURS = 8.0

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    start_time TEXT NOT NULL DEFAULT '',
    end_time TEXT NOT NULL DEFAULT '',
    duration_min INTEGER NOT NULL DEFAULT 60,
    category TEXT NOT NULL DEFAULT 'personale',
    all_day INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned',
    external_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cal_events_date ON events(event_date);
"""


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _parse_hhmm(t: str) -> int | None:
    s = (t or "").strip()
    if len(s) >= 4 and ":" in s:
        try:
            hh, mm = s.split(":", 1)
            return int(hh) * 60 + int(mm[:2])
        except Exception:
            return None
    return None


def _compute_duration(start_time: str, end_time: str, fallback: int, all_day: bool) -> int:
    if all_day:
        return 0
    s_min = _parse_hhmm(start_time)
    e_min = _parse_hhmm(end_time)
    if s_min is not None and e_min is not None and e_min > s_min:
        return int(e_min - s_min)
    return max(0, int(fallback or 60))


def _sync_deadline_to_core(ctx: dict[str, Any], ev: dict[str, Any], remove_only: bool = False) -> None:
    """Sincronizza o rimuove la scadenza in `core_events` così `/api/v1/widget/summary` è sempre aggiornato."""
    ev_id = int(ev.get("id") or 0)
    if ev_id <= 0:
        return
    try:
        cconn = ctx["connect_core_db"]()
        try:
            # Rimuovi eventuali vecchie righe core_events per questo event_id
            rows = cconn.execute(
                "SELECT id, payload_json FROM core_events WHERE event_type='deadline' AND source_plugin='calendario_agenda'"
            ).fetchall()
            for r in rows:
                try:
                    pl = json.loads(r["payload_json"] or "{}")
                    if int(pl.get("event_id") or 0) == ev_id:
                        cconn.execute("DELETE FROM core_events WHERE id=?", (r["id"],))
                except Exception:
                    pass
            today = _today_str()
            due_date = str(ev.get("event_date") or "")[:10]
            if (not remove_only) and ev.get("status") == "planned" and due_date and due_date >= today:
                payload = {
                    "event_id": ev_id,
                    "title": str(ev.get("title") or "Evento")[:60],
                    "due_date": due_date,
                    "category": str(ev.get("category") or "altro"),
                    "deep_link": "/#/app/calendario_agenda/scadenze" if ev.get("category") == "scadenza" else "/#/app/calendario_agenda/settimana",
                }
                cconn.execute(
                    "INSERT INTO core_events(event_type, source_plugin, payload_json, created_at) VALUES ('deadline', 'calendario_agenda', ?, ?)",
                    (json.dumps(payload, ensure_ascii=False), mc.utc_now_iso()),
                )
            cconn.commit()
        finally:
            cconn.close()
    except Exception:
        pass


def _calc_free_hours_today(conn: sqlite3.Connection, publish_ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    today = _today_str()
    rows = conn.execute(
        "SELECT duration_min, all_day, status FROM events WHERE event_date=? AND status != 'skipped'",
        (today,),
    ).fetchall()
    busy_min = 0
    for r in rows:
        if r["all_day"]:
            busy_min += 120
        else:
            busy_min += max(0, int(r["duration_min"] or 0))
    busy_hours = round(busy_min / 60.0, 2)
    free_hours = round(max(0.0, USABLE_DAY_HOURS - busy_hours), 2)
    if free_hours < 2.0:
        suggested_energy = "scarico"
    elif free_hours <= 3.5:
        suggested_energy = "normale"
    else:
        suggested_energy = "carico"
    info = {
        "date": today,
        "busy_hours": busy_hours,
        "free_hours_today": free_hours,
        "suggested_energy": suggested_energy,
        "events_today": len(rows),
    }
    if publish_ctx is not None:
        try:
            publish_ctx["publish_event"]("free_hours_today", info)
        except Exception:
            pass
    return info


def _ensure_hidden_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS hidden_external_events (
            external_ref TEXT PRIMARY KEY,
            source TEXT DEFAULT '',
            hidden_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _load_external_events(date_from: str = "", date_to: str = "", cal_conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    """Legge in sola lettura (fault-isolated) Eventi Cucina e Ricorrenti Spese solo se i plugin sono active."""
    out: list[dict[str, Any]] = []
    hidden: set[str] = set()
    if cal_conn is not None:
        try:
            _ensure_hidden_table(cal_conn)
            hidden = {str(r[0]) for r in cal_conn.execute("SELECT external_ref FROM hidden_external_events").fetchall()}
        except Exception:
            pass
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
    except Exception:
        return out

    # 1. Eventi Cucina (`cucina_dispensa`)
    cuc = plugs.get("cucina_dispensa")
    if cuc and cuc.get("season_status") == "active" and cuc.get("enabled"):
        try:
            db_p = morning_plugins.get_plugin_db_path("cucina_dispensa", cuc.get("db_name"))
            if db_p.is_file():
                scon = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
                scon.row_factory = sqlite3.Row
                q = "SELECT id, title, event_date, guests, theme, notes FROM events WHERE event_date != ''"
                params: list[Any] = []
                if date_from:
                    q += " AND substr(event_date,1,10) >= ?"
                    params.append(date_from)
                if date_to:
                    q += " AND substr(event_date,1,10) <= ?"
                    params.append(date_to)
                for r in scon.execute(q, params).fetchall():
                    out.append({
                        "id": f"cucina_{r['id']}",
                        "cucina_event_id": str(r["id"]),
                        "title": f"Cena/Evento: {r['title']} ({r['guests']} ospiti)",
                        "event_date": str(r["event_date"])[:10],
                        "start_time": "20:00",
                        "end_time": "22:30",
                        "duration_min": 150,
                        "category": "cucina",
                        "all_day": 0,
                        "notes": str(r["theme"] or r["notes"] or ""),
                        "status": "planned",
                        "external_ref": f"cucina:{r['id']}",
                        "readonly": True,
                        "source_plugin": "cucina_dispensa",
                    })
                scon.close()
        except Exception:
            pass

    # 2. Spese Ricorrenti (`spese_budget`)
    sp = plugs.get("spese_budget")
    if sp and sp.get("season_status") == "active" and sp.get("enabled"):
        try:
            db_p = morning_plugins.get_plugin_db_path("spese_budget", sp.get("db_name"))
            if db_p.is_file():
                scon = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
                scon.row_factory = sqlite3.Row
                q = "SELECT id, title, amount_eur, billing_cycle, next_due_date, notes FROM recurring_expenses WHERE active=1 AND next_due_date != ''"
                params2: list[Any] = []
                if date_from:
                    q += " AND substr(next_due_date,1,10) >= ?"
                    params2.append(date_from)
                if date_to:
                    q += " AND substr(next_due_date,1,10) <= ?"
                    params2.append(date_to)
                for r in scon.execute(q, params2).fetchall():
                    out.append({
                        "id": f"spese_{r['id']}",
                        "title": f"Rinnovo: {r['title']} (€{float(r['amount_eur'] or 0):.2f})",
                        "event_date": str(r["next_due_date"])[:10],
                        "start_time": "",
                        "end_time": "",
                        "duration_min": 0,
                        "category": "scadenza",
                        "all_day": 1,
                        "notes": f"Ciclo: {r['billing_cycle']}. {r['notes'] or ''}".strip(),
                        "status": "planned",
                        "external_ref": f"spese_rec:{r['id']}",
                        "readonly": True,
                        "source_plugin": "spese_budget",
                    })
                scon.close()
        except Exception:
            pass

    if hidden:
        out = [e for e in out if str(e.get("external_ref") or "") not in hidden]
    return out


def handle(
    method: str,
    subpath: str,
    query: dict[str, list[str]],
    body: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    conn = ctx["connect_db"]()
    try:
        _init_db(conn)
        _ensure_hidden_table(conn)
        sub = subpath.rstrip("/") or "/"

        if method == "POST" and sub == "/events/external/hide":
            ref = str(body.get("external_ref") or "").strip()
            src = str(body.get("source") or "").strip()
            if not ref:
                return 400, {"error": "external_ref_required"}
            conn.execute(
                "INSERT OR REPLACE INTO hidden_external_events(external_ref, source, hidden_at) VALUES (?, ?, ?)",
                (ref, src, mc.utc_now_iso()),
            )
            conn.commit()
            return 200, {"ok": True, "hidden": ref}

        if method == "DELETE" and sub == "/events/external/hide":
            ref = str((query.get("external_ref") or [body.get("external_ref") or ""])[0]).strip()
            if not ref:
                return 400, {"error": "external_ref_required"}
            conn.execute("DELETE FROM hidden_external_events WHERE external_ref=?", (ref,))
            conn.commit()
            return 200, {"ok": True, "restored": ref}

        m_cuc_del = re.match(r"^/events/external/cucina/([^/]+)$", sub)
        if method == "DELETE" and m_cuc_del:
            eid = m_cuc_del.group(1)
            db_p = mc.DATA_DIR / "plugins" / "cucina_dispensa.db"
            if not db_p.is_file():
                return 404, {"error": "cucina_db_missing"}
            ccon = sqlite3.connect(str(db_p), timeout=5.0)
            try:
                row = ccon.execute("SELECT 1 FROM events WHERE id=?", (eid,)).fetchone()
                if not row:
                    return 404, {"error": "cucina_event_not_found"}
                ccon.execute("DELETE FROM event_courses WHERE event_id=?", (eid,))
                ccon.execute("DELETE FROM events WHERE id=?", (eid,))
                ccon.commit()
            finally:
                ccon.close()
            conn.execute("DELETE FROM hidden_external_events WHERE external_ref=?", (f"cucina:{eid}",))
            conn.commit()
            return 200, {"ok": True, "deleted_cucina_event": eid}

        # GET /summary
        if method == "GET" and sub == "/summary":
            today = _today_str()
            free_info = _calc_free_hours_today(conn, publish_ctx=None)
            ext_today = [e for e in _load_external_events(today, today, cal_conn=conn)]
            total_today = free_info["events_today"] + len(ext_today)

            next_dl = conn.execute(
                "SELECT title, event_date FROM events WHERE status='planned' AND event_date >= ? ORDER BY CASE WHEN category='scadenza' THEN 0 ELSE 1 END, event_date ASC, start_time ASC LIMIT 1",
                (today,),
            ).fetchone()
            next_label = f"{next_dl['title']} ({next_dl['event_date']})" if next_dl else "nessuna"
            summary = f"Oggi: {total_today} eventi · Prossima scadenza: {next_label}"
            return 200, {
                "summary": summary,
                "today_count": total_today,
                "next_deadline": dict(next_dl) if next_dl else None,
                **free_info,
            }

        # GET /events
        if method == "GET" and sub == "/events":
            d_from = (query.get("from") or [""])[0].strip()[:10]
            d_to = (query.get("to") or [""])[0].strip()[:10]
            cat = (query.get("category") or [""])[0].strip().lower()
            status = (query.get("status") or [""])[0].strip().lower()
            inc_ext = (query.get("include_external") or ["1"])[0].strip() != "0"

            sql = "SELECT * FROM events WHERE 1=1"
            params: list[Any] = []
            if d_from:
                sql += " AND event_date >= ?"
                params.append(d_from)
            if d_to:
                sql += " AND event_date <= ?"
                params.append(d_to)
            if cat:
                sql += " AND category = ?"
                params.append(cat)
            if status:
                sql += " AND status = ?"
                params.append(status)
            sql += " ORDER BY event_date ASC, start_time ASC, id ASC"
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            for r in rows:
                r["readonly"] = False
                r["source_plugin"] = "calendario_agenda"

            if inc_ext and status in ("", "planned"):
                ext = _load_external_events(d_from, d_to, cal_conn=conn)
                if cat:
                    ext = [e for e in ext if e["category"] == cat]
                rows.extend(ext)
                rows.sort(key=lambda x: (x.get("event_date") or "", x.get("start_time") or "99:99", str(x.get("id") or "")))

            free_info = _calc_free_hours_today(conn, publish_ctx=None)
            return 200, {"events": rows, "today": _today_str(), **free_info}

        # GET /deadlines
        if method == "GET" and sub == "/deadlines":
            today = _today_str()
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM events WHERE status='planned' AND event_date >= ? AND (category='scadenza' OR all_day=1) ORDER BY event_date ASC, start_time ASC LIMIT 50",
                    (today,),
                ).fetchall()
            ]
            for r in rows:
                r["readonly"] = False
                r["source_plugin"] = "calendario_agenda"
            ext = [e for e in _load_external_events(today, "", cal_conn=conn) if e.get("category") in ("scadenza", "cucina")]
            rows.extend(ext)
            rows.sort(key=lambda x: (x.get("event_date") or "", str(x.get("id") or "")))
            return 200, {"deadlines": rows, "today": today}

        # POST /events
        if method == "POST" and sub == "/events":
            title = str(body.get("title") or "").strip()
            event_date = str(body.get("event_date") or _today_str()).strip()[:10]
            if not title:
                return 400, {"error": "title_required", "message": "Titolo obbligatorio."}
            if len(event_date) != 10:
                return 400, {"error": "invalid_date", "message": "Data non valida (YYYY-MM-DD)."}
            start_time = str(body.get("start_time") or "").strip()[:5]
            end_time = str(body.get("end_time") or "").strip()[:5]
            all_day = 1 if body.get("all_day") else 0
            dur = _compute_duration(start_time, end_time, int(body.get("duration_min") or 60), bool(all_day))
            cat = str(body.get("category") or "personale").strip().lower()
            if cat not in VALID_CATEGORIES:
                cat = "altro"
            status = str(body.get("status") or "planned").strip().lower()
            if status not in VALID_STATUSES:
                status = "planned"
            notes = str(body.get("notes") or "").strip()
            ext_ref = str(body.get("external_ref") or "").strip()
            now = mc.utc_now_iso()

            cur = conn.execute(
                """
                INSERT INTO events(title, event_date, start_time, end_time, duration_min, category, all_day, notes, status, external_ref, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (title, event_date, start_time, end_time, dur, cat, all_day, notes, status, ext_ref, now, now),
            )
            conn.commit()
            ev = dict(conn.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone())
            _sync_deadline_to_core(ctx, ev, remove_only=False)
            free_info = _calc_free_hours_today(conn, publish_ctx=ctx)
            return 201, {"ok": True, "event": ev, **free_info}

        # PATCH / PUT /events/{id}
        if method in ("PATCH", "PUT") and sub.startswith("/events/"):
            try:
                ev_id = int(sub.split("/")[2])
            except Exception:
                return 400, {"error": "invalid_id"}
            existing = conn.execute("SELECT * FROM events WHERE id=?", (ev_id,)).fetchone()
            if not existing:
                return 404, {"error": "not_found"}
            cur_ev = dict(existing)
            title = str(body.get("title", cur_ev["title"])).strip() or cur_ev["title"]
            event_date = str(body.get("event_date", cur_ev["event_date"])).strip()[:10]
            start_time = str(body.get("start_time", cur_ev["start_time"])).strip()[:5]
            end_time = str(body.get("end_time", cur_ev["end_time"])).strip()[:5]
            all_day = 1 if body.get("all_day", cur_ev["all_day"]) else 0
            dur_raw = body.get("duration_min", cur_ev["duration_min"])
            dur = _compute_duration(start_time, end_time, int(dur_raw or 60), bool(all_day))
            cat = str(body.get("category", cur_ev["category"])).strip().lower()
            if cat not in VALID_CATEGORIES:
                cat = cur_ev["category"]
            status = str(body.get("status", cur_ev["status"])).strip().lower()
            if status not in VALID_STATUSES:
                status = cur_ev["status"]
            notes = str(body.get("notes", cur_ev["notes"])).strip()
            now = mc.utc_now_iso()

            conn.execute(
                """
                UPDATE events
                SET title=?, event_date=?, start_time=?, end_time=?, duration_min=?, category=?, all_day=?, notes=?, status=?, updated_at=?
                WHERE id=?
                """,
                (title, event_date, start_time, end_time, dur, cat, all_day, notes, status, now, ev_id),
            )
            conn.commit()
            ev = dict(conn.execute("SELECT * FROM events WHERE id=?", (ev_id,)).fetchone())
            _sync_deadline_to_core(ctx, ev, remove_only=(status != "planned"))
            free_info = _calc_free_hours_today(conn, publish_ctx=ctx)
            return 200, {"ok": True, "event": ev, **free_info}

        # DELETE /events/{id}
        if method == "DELETE" and sub.startswith("/events/"):
            try:
                ev_id = int(sub.split("/")[2])
            except Exception:
                return 400, {"error": "invalid_id"}
            existing = conn.execute("SELECT * FROM events WHERE id=?", (ev_id,)).fetchone()
            if not existing:
                return 404, {"error": "not_found"}
            ev = dict(existing)
            conn.execute("DELETE FROM events WHERE id=?", (ev_id,))
            conn.commit()
            _sync_deadline_to_core(ctx, ev, remove_only=True)
            free_info = _calc_free_hours_today(conn, publish_ctx=ctx)
            return 200, {"ok": True, "deleted_id": ev_id, **free_info}

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
