"""
Plugin autonomo `manutenzione_casa_auto` — Scadenze casa, auto, PC & garanzie.
DB dedicato: `data/plugins/manutenzione_casa_auto.db`.
Ponte `core_events` (`deadline`) -> `/api/v1/widget/summary`, `Oggi` e `calendario_agenda`.
Ponte opzionale `send_to_budget` -> `data/plugins/spese_budget.db`.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_plugins

VALID_ASSET_TYPES = ("auto", "moto", "casa", "pc", "elettrodomestico", "altro")
VALID_CATEGORIES = ("fiscale", "sicurezza", "filtri", "motore", "pulizia", "ricambi", "garanzia", "altro")
VALID_PRIORITIES = ("alta", "media", "bassa")

TEMPLATES: list[dict[str, Any]] = [
    {"id": "bollo_auto", "title": "Bollo auto", "asset_type": "auto", "category": "fiscale", "interval_days": 365, "interval_km": None, "estimated_cost_eur": 180.0, "reminder_days_before": 21, "priority": "alta", "notes": "Scadenza annuale tassa automobilistica."},
    {"id": "revisione_auto", "title": "Revisione periodica", "asset_type": "auto", "category": "sicurezza", "interval_days": 730, "interval_km": None, "estimated_cost_eur": 79.0, "reminder_days_before": 30, "priority": "alta", "notes": "Controllo ministeriale ogni 2 anni (4 anni la prima)."},
    {"id": "tagliando_auto", "title": "Tagliando completo", "asset_type": "auto", "category": "motore", "interval_days": 365, "interval_km": 15000, "estimated_cost_eur": 280.0, "reminder_days_before": 21, "priority": "alta", "notes": "Olio motore, filtri olio/aria/abitacolo e controlli generali."},
    {"id": "cambio_gomme", "title": "Cambio gomme stagionale", "asset_type": "auto", "category": "sicurezza", "interval_days": 180, "interval_km": None, "estimated_cost_eur": 45.0, "reminder_days_before": 14, "priority": "media", "notes": "Estive/invernali (15 aprile / 15 novembre)."},
    {"id": "pressione_gomme", "title": "Controllo pressione gomme", "asset_type": "auto", "category": "sicurezza", "interval_days": 30, "interval_km": 1500, "estimated_cost_eur": 0.0, "reminder_days_before": 5, "priority": "bassa", "notes": "Verifica a freddo inclusa eventuale ruota di scorta."},
    {"id": "filtri_clima", "title": "Pulizia filtri climatizzatore", "asset_type": "casa", "category": "filtri", "interval_days": 180, "interval_km": None, "estimated_cost_eur": 0.0, "reminder_days_before": 14, "priority": "media", "notes": "Lavare i filtri prima della stagione estiva/invernale."},
    {"id": "filtro_acqua", "title": "Sostituzione filtro acqua/caraffa", "asset_type": "casa", "category": "filtri", "interval_days": 30, "interval_km": None, "estimated_cost_eur": 6.0, "reminder_days_before": 5, "priority": "bassa", "notes": "Cambio cartuccia mensile."},
    {"id": "caldaia", "title": "Manutenzione caldaia", "asset_type": "casa", "category": "sicurezza", "interval_days": 365, "interval_km": None, "estimated_cost_eur": 110.0, "reminder_days_before": 30, "priority": "alta", "notes": "Pulizia annuale e controllo fumi periodico."},
    {"id": "estintore_allarme", "title": "Verifica estintore / rilevatori", "asset_type": "casa", "category": "sicurezza", "interval_days": 180, "interval_km": None, "estimated_cost_eur": 0.0, "reminder_days_before": 14, "priority": "alta", "notes": "Controllo pressione, scadenza e batterie allarmi."},
    {"id": "pulizia_pc", "title": "Pulizia polvere & pasta termica PC", "asset_type": "pc", "category": "pulizia", "interval_days": 180, "interval_km": None, "estimated_cost_eur": 10.0, "reminder_days_before": 14, "priority": "media", "notes": "Soffiare filtri antipolvere; controllare temperature CPU/GPU."},
    {"id": "backup_esterno", "title": "Backup disco esterno", "asset_type": "pc", "category": "altro", "interval_days": 30, "interval_km": None, "estimated_cost_eur": 0.0, "reminder_days_before": 7, "priority": "alta", "notes": "Copia offline di progetti, foto e backup MorningAI."},
]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'altro',
    odometer_km INTEGER DEFAULT NULL,
    purchase_date TEXT DEFAULT NULL,
    warranty_until TEXT DEFAULT NULL,
    notes TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS maintenance_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'altro',
    interval_days INTEGER DEFAULT NULL,
    interval_km INTEGER DEFAULT NULL,
    last_done_date TEXT DEFAULT NULL,
    last_done_km INTEGER DEFAULT NULL,
    next_due_date TEXT DEFAULT NULL,
    next_due_km INTEGER DEFAULT NULL,
    estimated_cost_eur REAL DEFAULT NULL,
    reminder_days_before INTEGER NOT NULL DEFAULT 14,
    priority TEXT NOT NULL DEFAULT 'media',
    active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS maintenance_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER DEFAULT NULL,
    asset_id INTEGER NOT NULL,
    done_date TEXT NOT NULL,
    odometer_km INTEGER DEFAULT NULL,
    actual_cost_eur REAL NOT NULL DEFAULT 0,
    vendor_name TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES maintenance_tasks(id) ON DELETE SET NULL,
    FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE CASCADE
);
"""


def _init_db(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _today() -> datetime.date:
    return datetime.now().date()


def _enrich_task(r: sqlite3.Row, today: datetime.date) -> dict[str, Any]:
    d = dict(r)
    due_d = str(d.get("next_due_date") or "")[:10]
    days_left = None
    if len(due_d) == 10:
        try:
            days_left = (datetime.strptime(due_d, "%Y-%m-%d").date() - today).days
        except Exception:
            days_left = None
    km_left = None
    if d.get("next_due_km") is not None and d.get("asset_odometer_km") is not None:
        km_left = int(d["next_due_km"]) - int(d["asset_odometer_km"])

    overdue = (days_left is not None and days_left < 0) or (km_left is not None and km_left < 0)
    due_soon = (not overdue) and (
        (days_left is not None and days_left <= 30) or (km_left is not None and km_left <= 1000)
    )
    d["days_left"] = days_left
    d["km_left"] = km_left
    d["urgency"] = "overdue" if overdue else ("soon" if due_soon else "upcoming")
    return d


def _sync_core_deadlines(conn: sqlite3.Connection, ctx: dict[str, Any]) -> None:
    """Sincronizza tutte le scadenze entro 45 giorni (o scadute) e le garanzie in scadenza su `core_events`."""
    try:
        today = _today()
        today_s = today.strftime("%Y-%m-%d")
        cut_45 = (today + timedelta(days=45)).strftime("%Y-%m-%d")
        desired: dict[str, dict[str, Any]] = {}

        t_rows = conn.execute(
            """
            SELECT t.id, t.title, t.next_due_date, a.name AS asset_name
            FROM maintenance_tasks t
            JOIN assets a ON a.id = t.asset_id
            WHERE t.active=1 AND a.active=1 AND t.next_due_date IS NOT NULL AND t.next_due_date != ''
            """
        ).fetchall()
        for r in t_rows:
            dd = str(r["next_due_date"])[:10]
            if dd <= cut_45:
                ref = f"maint_task:{r['id']}"
                desired[ref] = {
                    "external_ref": ref,
                    "title": f"{r['title']} ({r['asset_name']})"[:60],
                    "due_date": max(dd, today_s),
                    "deep_link": "/#/app/manutenzione_casa_auto/scadenze",
                }

        w_rows = conn.execute(
            "SELECT id, name, warranty_until FROM assets WHERE active=1 AND warranty_until IS NOT NULL AND warranty_until != ''"
        ).fetchall()
        for wr in w_rows:
            dd = str(wr["warranty_until"])[:10]
            if today_s <= dd <= cut_45:
                ref = f"maint_warranty:{wr['id']}"
                desired[ref] = {
                    "external_ref": ref,
                    "title": f"Garanzia in scadenza: {wr['name']}"[:60],
                    "due_date": dd,
                    "deep_link": "/#/app/manutenzione_casa_auto/asset",
                }

        cconn = ctx["connect_core_db"]()
        try:
            cconn.execute("DELETE FROM core_events WHERE event_type='deadline' AND source_plugin='manutenzione_casa_auto'")
            now = mc.utc_now_iso()
            for pl in desired.values():
                cconn.execute(
                    "INSERT INTO core_events(event_type, source_plugin, payload_json, created_at) VALUES ('deadline', 'manutenzione_casa_auto', ?, ?)",
                    (json.dumps(pl, ensure_ascii=False), now),
                )
            cconn.commit()
        finally:
            cconn.close()
    except Exception:
        pass


def _bridge_expense_to_budget(log_id: int, done_date: str, amount_eur: float, vendor: str, title: str) -> dict[str, Any]:
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        sp = plugs.get("spese_budget")
        if not sp or sp.get("season_status") != "active" or not sp.get("enabled"):
            return {"sent": False, "reason": "spese_budget_dormant"}
        sconn = morning_plugins.connect_plugin_db("spese_budget", sp.get("db_name"))
        try:
            ext_ref = f"maint_log:{log_id}"
            sconn.execute(
                """
                INSERT OR IGNORE INTO expenses(expense_date, category, store_name, amount_eur, source, external_ref, notes, created_at)
                VALUES (?, 'altro', ?, ?, 'manuale', ?, ?, ?)
                """,
                (done_date[:10], vendor or "Manutenzione", float(amount_eur), ext_ref, f"[Manutenzione] {title}".strip(), mc.utc_now_iso()),
            )
            sconn.commit()
            return {"sent": True, "external_ref": ext_ref}
        finally:
            sconn.close()
    except Exception as exc:
        return {"sent": False, "reason": str(exc)}


def _compute_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    today = _today()
    cur_yr = str(today.year)
    in_90 = (today + timedelta(days=90)).strftime("%Y-%m-%d")

    logs = conn.execute(
        """
        SELECT l.*, a.name AS asset_name, t.estimated_cost_eur
        FROM maintenance_logs l
        LEFT JOIN assets a ON a.id = l.asset_id
        LEFT JOIN maintenance_tasks t ON t.id = l.task_id
        ORDER BY l.done_date ASC
        """
    ).fetchall()

    spent_year = 0.0
    spent_total = 0.0
    est_vs_act_est = 0.0
    est_vs_act_real = 0.0
    by_asset: dict[str, float] = defaultdict(float)
    monthly: dict[str, float] = defaultdict(float)

    for r in logs:
        c = float(r["actual_cost_eur"] or 0.0)
        spent_total += c
        d = str(r["done_date"] or "")
        if d.startswith(cur_yr):
            spent_year += c
        if len(d) >= 7:
            monthly[d[:7]] += c
        by_asset[r["asset_name"] or "Altro"] += c
        if r["estimated_cost_eur"] is not None:
            est_vs_act_est += float(r["estimated_cost_eur"])
            est_vs_act_real += c

    tasks = [
        _enrich_task(r, today)
        for r in conn.execute(
            "SELECT t.*, a.name AS asset_name, a.odometer_km AS asset_odometer_km FROM maintenance_tasks t JOIN assets a ON a.id = t.asset_id WHERE t.active=1 AND a.active=1"
        ).fetchall()
    ]
    overdue_cnt = sum(1 for t in tasks if t["urgency"] == "overdue")
    proj_90 = sum(
        float(t.get("estimated_cost_eur") or 0.0)
        for t in tasks
        if t.get("next_due_date") and str(t["next_due_date"])[:10] <= in_90
    )

    now = datetime.now()
    months_12 = []
    for i in range(11, -1, -1):
        ym = (now.replace(day=1) - timedelta(days=i * 30)).strftime("%Y-%m")
        if not any(m["month"] == ym for m in months_12):
            months_12.append({"month": ym, "cost_eur": round(monthly.get(ym, 0.0), 2)})

    return {
        "spent_year_eur": round(spent_year, 2),
        "spent_total_eur": round(spent_total, 2),
        "projected_90d_eur": round(proj_90, 2),
        "completed_count": len(logs),
        "overdue_count": overdue_cnt,
        "estimated_vs_actual": {
            "estimated_eur": round(est_vs_act_est, 2),
            "actual_eur": round(est_vs_act_real, 2),
        },
        "by_asset": [{"asset": k, "cost_eur": round(v, 2)} for k, v in sorted(by_asset.items(), key=lambda x: -x[1])],
        "monthly_trend": months_12,
        "upcoming_timeline": [
            {"title": t["title"], "asset_name": t["asset_name"], "due_date": t["next_due_date"], "days_left": t["days_left"], "urgency": t["urgency"]}
            for t in sorted([x for x in tasks if x.get("next_due_date")], key=lambda x: x["next_due_date"])[:8]
        ],
    }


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
        sub = subpath.rstrip("/") or "/"
        today = _today()

        # GET /summary
        if method == "GET" and sub == "/summary":
            rows = conn.execute(
                "SELECT t.*, a.name AS asset_name, a.odometer_km AS asset_odometer_km FROM maintenance_tasks t JOIN assets a ON a.id=t.asset_id WHERE t.active=1 AND a.active=1"
            ).fetchall()
            enriched = [_enrich_task(r, today) for r in rows]
            overdue_n = sum(1 for t in enriched if t["urgency"] == "overdue")
            with_date = sorted([t for t in enriched if t["days_left"] is not None], key=lambda x: x["days_left"])
            if with_date:
                nxt = with_date[0]
                dl_txt = f"{nxt['title']} tra {nxt['days_left']} gg" if nxt["days_left"] >= 0 else f"{nxt['title']} (scaduta)"
            else:
                dl_txt = "nessuna"
            return 200, {
                "summary": f"Prossima: {dl_txt} · Scadute: {overdue_n}",
                "overdue_count": overdue_n,
                "active_tasks": len(enriched),
            }

        # GET /templates
        if method == "GET" and sub == "/templates":
            return 200, {"templates": TEMPLATES}

        # CRUD /assets
        if method == "GET" and sub == "/assets":
            rows = [dict(r) for r in conn.execute("SELECT * FROM assets WHERE active=1 ORDER BY id ASC").fetchall()]
            return 200, {"assets": rows}

        if method == "POST" and sub == "/assets":
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name_required"}
            at = str(body.get("asset_type") or "altro").strip().lower()
            if at not in VALID_ASSET_TYPES:
                at = "altro"
            odo = int(body["odometer_km"]) if body.get("odometer_km") not in (None, "") else None
            cur = conn.execute(
                "INSERT INTO assets(name, asset_type, odometer_km, purchase_date, warranty_until, notes, active) VALUES (?, ?, ?, ?, ?, ?, 1)",
                (
                    name, at, odo,
                    (str(body.get("purchase_date")).strip()[:10] if body.get("purchase_date") else None),
                    (str(body.get("warranty_until")).strip()[:10] if body.get("warranty_until") else None),
                    str(body.get("notes") or "").strip(),
                ),
            )
            conn.commit()
            _sync_core_deadlines(conn, ctx)
            row = dict(conn.execute("SELECT * FROM assets WHERE id=?", (cur.lastrowid,)).fetchone())
            return 201, {"ok": True, "asset": row}

        m_odo = re.match(r"^/assets/(\d+)/odometer$", sub)
        if method == "POST" and m_odo:
            aid = int(m_odo.group(1))
            if not conn.execute("SELECT id FROM assets WHERE id=?", (aid,)).fetchone():
                return 404, {"error": "not_found"}
            km = max(0, int(body.get("odometer_km") or 0))
            conn.execute("UPDATE assets SET odometer_km=? WHERE id=?", (km, aid))
            conn.commit()
            _sync_core_deadlines(conn, ctx)
            row = dict(conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone())
            return 200, {"ok": True, "asset": row}

        m_as = re.match(r"^/assets/(\d+)$", sub)
        if m_as:
            aid = int(m_as.group(1))
            row = conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM assets WHERE id=?", (aid,))
                conn.commit()
                _sync_core_deadlines(conn, ctx)
                return 200, {"ok": True, "deleted_id": aid}
            if method in ("PUT", "PATCH"):
                odo = int(body["odometer_km"]) if body.get("odometer_km", row["odometer_km"]) not in (None, "") else None
                conn.execute(
                    "UPDATE assets SET name=?, asset_type=?, odometer_km=?, warranty_until=?, notes=? WHERE id=?",
                    (
                        str(body.get("name", row["name"])).strip(),
                        str(body.get("asset_type", row["asset_type"])).strip().lower(),
                        odo,
                        body.get("warranty_until", row["warranty_until"]) or None,
                        str(body.get("notes", row["notes"])).strip(),
                        aid,
                    ),
                )
                conn.commit()
                _sync_core_deadlines(conn, ctx)
                return 200, {"ok": True, "asset": dict(conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone())}

        # CRUD /tasks
        if method == "GET" and sub == "/tasks":
            rows = conn.execute(
                """
                SELECT t.*, a.name AS asset_name, a.asset_type, a.odometer_km AS asset_odometer_km
                FROM maintenance_tasks t
                JOIN assets a ON a.id = t.asset_id
                WHERE t.active=1 AND a.active=1
                """
            ).fetchall()
            items = [_enrich_task(r, today) for r in rows]
            items.sort(key=lambda x: (
                0 if x["urgency"] == "overdue" else (1 if x["urgency"] == "soon" else 2),
                x["days_left"] if x["days_left"] is not None else 99999,
            ))
            return 200, {"tasks": items}

        if method == "POST" and sub == "/tasks":
            aid = int(body.get("asset_id") or 0)
            title = str(body.get("title") or "").strip()
            if not aid or not title:
                return 400, {"error": "asset_id_and_title_required"}
            cat = str(body.get("category") or "altro").strip().lower()
            if cat not in VALID_CATEGORIES:
                cat = "altro"
            prio = str(body.get("priority") or "media").strip().lower()
            if prio not in VALID_PRIORITIES:
                prio = "media"
            iv_d = int(body["interval_days"]) if body.get("interval_days") not in (None, "", 0, "0") else None
            iv_km = int(body["interval_km"]) if body.get("interval_km") not in (None, "", 0, "0") else None
            nd_d = str(body.get("next_due_date")).strip()[:10] if body.get("next_due_date") else None
            if not nd_d and iv_d:
                nd_d = (today + timedelta(days=iv_d)).strftime("%Y-%m-%d")
            nd_km = int(body["next_due_km"]) if body.get("next_due_km") not in (None, "") else None
            est_c = float(body["estimated_cost_eur"]) if body.get("estimated_cost_eur") not in (None, "") else None
            cur = conn.execute(
                """
                INSERT INTO maintenance_tasks(
                    asset_id, title, category, interval_days, interval_km,
                    last_done_date, last_done_km, next_due_date, next_due_km,
                    estimated_cost_eur, reminder_days_before, priority, active, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    aid, title, cat, iv_d, iv_km,
                    body.get("last_done_date") or None,
                    int(body["last_done_km"]) if body.get("last_done_km") not in (None, "") else None,
                    nd_d, nd_km, est_c,
                    int(body.get("reminder_days_before") or 14), prio,
                    str(body.get("notes") or "").strip(),
                ),
            )
            conn.commit()
            _sync_core_deadlines(conn, ctx)
            row = conn.execute(
                "SELECT t.*, a.name AS asset_name, a.odometer_km AS asset_odometer_km FROM maintenance_tasks t JOIN assets a ON a.id=t.asset_id WHERE t.id=?",
                (cur.lastrowid,),
            ).fetchone()
            return 201, {"ok": True, "task": _enrich_task(row, today)}

        # POST /tasks/{id}/complete
        m_comp = re.match(r"^/tasks/(\d+)/complete$", sub)
        if method == "POST" and m_comp:
            tid = int(m_comp.group(1))
            trow = conn.execute(
                "SELECT t.*, a.odometer_km AS asset_odometer_km FROM maintenance_tasks t JOIN assets a ON a.id=t.asset_id WHERE t.id=?",
                (tid,),
            ).fetchone()
            if not trow:
                return 404, {"error": "not_found"}
            done_date = str(body.get("done_date") or mc.local_today_str())[:10]
            odo_raw = body.get("odometer_km")
            odo = int(odo_raw) if odo_raw not in (None, "") else trow["asset_odometer_km"]
            actual_cost = float(body.get("actual_cost_eur") if body.get("actual_cost_eur") not in (None, "") else (trow["estimated_cost_eur"] or 0.0))
            vendor = str(body.get("vendor_name") or "").strip()
            notes = str(body.get("notes") or "").strip()

            cur_l = conn.execute(
                "INSERT INTO maintenance_logs(task_id, asset_id, done_date, odometer_km, actual_cost_eur, vendor_name, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, trow["asset_id"], done_date, odo, actual_cost, vendor, notes, mc.utc_now_iso()),
            )
            log_id = cur_l.lastrowid

            # Calcola automaticamente next_due_date e next_due_km
            next_due_date = None
            if trow["interval_days"]:
                try:
                    next_due_date = (datetime.strptime(done_date, "%Y-%m-%d").date() + timedelta(days=int(trow["interval_days"]))).strftime("%Y-%m-%d")
                except Exception:
                    next_due_date = None
            next_due_km = (int(odo) + int(trow["interval_km"])) if (trow["interval_km"] and odo is not None) else None

            conn.execute(
                "UPDATE maintenance_tasks SET last_done_date=?, last_done_km=?, next_due_date=?, next_due_km=? WHERE id=?",
                (done_date, odo, next_due_date, next_due_km, tid),
            )
            if odo is not None and (trow["asset_odometer_km"] is None or int(odo) > int(trow["asset_odometer_km"])):
                conn.execute("UPDATE assets SET odometer_km=? WHERE id=?", (int(odo), trow["asset_id"]))
            conn.commit()
            _sync_core_deadlines(conn, ctx)

            budget_res = None
            if body.get("send_to_budget") and actual_cost > 0:
                budget_res = _bridge_expense_to_budget(log_id, done_date, actual_cost, vendor, trow["title"])

            upd = conn.execute(
                "SELECT t.*, a.name AS asset_name, a.odometer_km AS asset_odometer_km FROM maintenance_tasks t JOIN assets a ON a.id=t.asset_id WHERE t.id=?",
                (tid,),
            ).fetchone()
            return 200, {"ok": True, "log_id": log_id, "task": _enrich_task(upd, today), "budget_bridge": budget_res}

        m_tk = re.match(r"^/tasks/(\d+)$", sub)
        if m_tk:
            tid = int(m_tk.group(1))
            if not conn.execute("SELECT id FROM maintenance_tasks WHERE id=?", (tid,)).fetchone():
                return 404, {"error": "not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM maintenance_tasks WHERE id=?", (tid,))
                conn.commit()
                _sync_core_deadlines(conn, ctx)
                return 200, {"ok": True, "deleted_id": tid}

        # GET /logs
        if method == "GET" and sub == "/logs":
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT l.*, a.name AS asset_name, t.title AS task_title FROM maintenance_logs l LEFT JOIN assets a ON a.id=l.asset_id LEFT JOIN maintenance_tasks t ON t.id=l.task_id ORDER BY l.done_date DESC, l.id DESC LIMIT 100"
                ).fetchall()
            ]
            return 200, {"logs": rows}

        # GET /analytics
        if method == "GET" and sub == "/analytics":
            return 200, _compute_analytics(conn)

        # GET /export.csv
        if method == "GET" and sub == "/export.csv":
            rows = conn.execute(
                "SELECT l.id, l.done_date, a.name AS asset_name, a.asset_type, t.title AS task_title, t.category, t.estimated_cost_eur, l.actual_cost_eur, l.odometer_km, l.vendor_name, l.notes FROM maintenance_logs l LEFT JOIN assets a ON a.id=l.asset_id LEFT JOIN maintenance_tasks t ON t.id=l.task_id ORDER BY l.done_date DESC, l.id DESC"
            ).fetchall()
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["id", "done_date", "asset_name", "asset_type", "task_title", "category", "estimated_cost_eur", "actual_cost_eur", "odometer_km", "vendor_name", "notes"])
            for r in rows:
                w.writerow([r["id"], r["done_date"], r["asset_name"] or "", r["asset_type"] or "", r["task_title"] or "", r["category"] or "", "" if r["estimated_cost_eur"] is None else r["estimated_cost_eur"], r["actual_cost_eur"], "" if r["odometer_km"] is None else r["odometer_km"], r["vendor_name"], r["notes"]])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"manutenzione_storico_{mc.local_today_str()}.csv",
            }

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
