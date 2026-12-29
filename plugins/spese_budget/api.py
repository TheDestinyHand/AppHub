"""
Plugin autonomo `spese_budget` — Spese alimentari da scontrini Cucina + spese extra + budget mensili.
DB dedicato: `data/plugins/spese_budget.db`.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

import morning_core as mc
import morning_plugins

CATEGORIES = ["spesa_casa", "ristoranti", "palestra", "tech", "trasporti", "abbonamenti", "altro"]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expense_date TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'altro',
    store_name TEXT NOT NULL DEFAULT '',
    amount_eur REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'manuale',
    external_ref TEXT UNIQUE DEFAULT NULL,
    overpay_pct_avg REAL DEFAULT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budgets (
    month_id TEXT NOT NULL,
    category TEXT NOT NULL,
    limit_eur REAL NOT NULL,
    PRIMARY KEY (month_id, category)
);

CREATE TABLE IF NOT EXISTS recurring_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'abbonamenti',
    amount_eur REAL NOT NULL,
    billing_cycle TEXT NOT NULL DEFAULT 'mensile',
    next_due_date TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    color_hint TEXT NOT NULL DEFAULT ''
);
"""


def _all_categories(conn) -> list[str]:
    custom = [r["slug"] for r in conn.execute("SELECT slug FROM custom_categories ORDER BY name ASC").fetchall()]
    out = list(CATEGORIES)
    for c in custom:
        if c not in out:
            out.append(c)
    return out


def _advance_due_date(date_str: str, cycle: str) -> str:
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
    except ValueError:
        d = datetime.now(timezone.utc).date()
    if cycle == "settimanale":
        from datetime import timedelta
        return (d + timedelta(days=7)).isoformat()
    if cycle == "annuale":
        try:
            return d.replace(year=d.year + 1).isoformat()
        except ValueError:
            return d.replace(year=d.year + 1, day=28).isoformat()
    # mensile
    y, m = d.year, d.month + 1
    if m > 12:
        m = 1
        y += 1
    day = min(d.day, 28)
    return f"{y:04d}-{m:02d}-{day:02d}"


def _prev_month_id(month_id: str) -> str:
    try:
        y, m = int(month_id[:4]), int(month_id[5:7])
    except Exception:
        t = datetime.now(timezone.utc).date()
        y, m = t.year, t.month
    m -= 1
    if m == 0:
        m = 12
        y -= 1
    return f"{y:04d}-{m:02d}"


def _compute_forecast(conn, month_id: str) -> dict[str, Any]:
    import calendar
    an = _compute_analytics(conn, month_id)
    prev_m = _prev_month_id(month_id)
    prev_spent = float(
        conn.execute("SELECT COALESCE(SUM(amount_eur), 0) FROM expenses WHERE substr(expense_date,1,7)=?", (prev_m,)).fetchone()[0] or 0
    )
    try:
        y, m = int(month_id[:4]), int(month_id[5:7])
        days_in_month = calendar.monthrange(y, m)[1]
    except Exception:
        days_in_month = 30
    today = datetime.now(timezone.utc).date()
    if month_id == today.strftime("%Y-%m"):
        days_elapsed = max(1, today.day)
    else:
        days_elapsed = days_in_month

    spent = float(an["total_spent_month"])
    budget = float(an["total_budget_month"])
    daily_avg = round(spent / days_elapsed, 2)

    # Spese ricorrenti ancora in scadenza nel mese
    today_s = mc.local_today_str()
    rec_due_rows = conn.execute(
        "SELECT amount_eur FROM recurring_expenses WHERE active=1 AND substr(next_due_date,1,7)=? AND next_due_date >= ?",
        (month_id, today_s),
    ).fetchall()
    upcoming_rec = round(sum(float(r["amount_eur"] or 0) for r in rec_due_rows), 2)
    remaining_days = max(0, days_in_month - days_elapsed)
    projected = round(spent + (daily_avg * remaining_days) + upcoming_rec, 2)

    # Serie cumulata giornaliera del mese
    d_rows = conn.execute(
        "SELECT substr(expense_date,9,2) AS dd, SUM(amount_eur) AS tot FROM expenses WHERE substr(expense_date,1,7)=? GROUP BY dd ORDER BY dd ASC",
        (month_id,),
    ).fetchall()
    day_map = {int(r["dd"]): float(r["tot"] or 0) for r in d_rows if str(r["dd"]).isdigit()}
    cum = 0.0
    daily_cum = []
    for d_idx in range(1, days_elapsed + 1):
        cum = round(cum + day_map.get(d_idx, 0.0), 2)
        daily_cum.append({"day": d_idx, "cum_eur": cum})

    delta_prev = round(spent - prev_spent, 2)
    return {
        "month_id": month_id,
        "days_elapsed": days_elapsed,
        "days_in_month": days_in_month,
        "spent_eur": spent,
        "budget_eur": budget,
        "budget_remaining_eur": round(budget - spent, 2) if budget > 0 else 0.0,
        "daily_avg_eur": daily_avg,
        "upcoming_recurring_eur": upcoming_rec,
        "projected_end_eur": projected,
        "prev_month_id": prev_m,
        "prev_month_spent_eur": round(prev_spent, 2),
        "delta_vs_prev_eur": delta_prev,
        "daily_cumulative": daily_cum,
    }


def _compute_price_comparison() -> dict[str, Any]:
    """Legge in sola lettura ingredient_prices e receipts da cucina_dispensa.db (fault-isolated)."""
    cuc_db = morning_plugins.PLUGIN_DATA_DIR / "cucina_dispensa.db"
    if not cuc_db.is_file():
        return {"available": False, "items": [], "note": "DB cucina_dispensa non trovato."}
    try:
        rcon = sqlite3.connect(f"file:{cuc_db}?mode=ro", uri=True)
        rcon.row_factory = sqlite3.Row
        rows = rcon.execute(
            """
            SELECT p.ingredient_id, i.name_it, p.store_name, p.price_per_base_unit, p.unit, p.source, p.captured_at
            FROM ingredient_prices p
            JOIN ingredients i ON i.id = p.ingredient_id
            ORDER BY i.name_it ASC, p.price_per_base_unit ASC
            """
        ).fetchall()
        rcon.close()
    except Exception as exc:
        return {"available": False, "items": [], "note": str(exc)}

    grouped: dict[str, dict[str, Any]] = {}
    for r in rows:
        iid = r["ingredient_id"]
        g = grouped.setdefault(iid, {"ingredient_id": iid, "name": r["name_it"], "unit": r["unit"], "entries": []})
        g["entries"].append({
            "store_name": r["store_name"] or r["source"],
            "price": round(float(r["price_per_base_unit"] or 0), 2),
            "source": r["source"],
            "captured_at": r["captured_at"],
        })

    items = []
    for g in grouped.values():
        prices = [e["price"] for e in g["entries"] if e["price"] > 0]
        if not prices:
            continue
        p_min, p_max = min(prices), max(prices)
        p_avg = round(sum(prices) / len(prices), 2)
        spread_pct = round(((p_max - p_min) / p_min) * 100.0, 1) if p_min > 0 else 0.0
        has_real = any(e["source"] in {"scontrino", "online"} for e in g["entries"])
        max_store = max(g["entries"], key=lambda e: e["price"])["store_name"]
        min_store = min(g["entries"], key=lambda e: e["price"])["store_name"]
        items.append({
            "ingredient_id": g["ingredient_id"],
            "name": g["name"],
            "unit": g["unit"],
            "min_price": p_min,
            "max_price": p_max,
            "avg_price": p_avg,
            "min_store": min_store,
            "max_store": max_store,
            "spread_pct": spread_pct,
            "has_real_price": has_real,
            "samples": len(prices),
        })
    items.sort(key=lambda x: (0 if x["has_real_price"] else 1, -x["spread_pct"], x["name"]))
    return {"available": True, "items": items}


def _init_db(conn) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _current_month_id() -> str:
    return mc.local_today_str()[:7]


def _sync_receipts_from_cucina(conn, cfg: dict[str, Any]) -> dict[str, Any]:
    """Importa in modo idempotente gli scontrini confermati da cucina_dispensa.db (o core_events)."""
    imported = 0
    skipped = 0
    now = mc.utc_now_iso()

    # Controlla se cucina_dispensa è attivo (degrada pulito se dormant)
    host = morning_plugins.PluginHost()
    plugins = host.discover()
    cuc = next((p for p in plugins if p["id"] == "cucina_dispensa"), None)
    if not cuc or not cuc.get("enabled") or cuc.get("season_status") != "active":
        return {"ok": True, "cucina_active": False, "imported": 0, "skipped": 0, "note": "Plugin cucina_dispensa dormiente o non attivo."}

    cuc_db = morning_plugins.PLUGIN_DATA_DIR / "cucina_dispensa.db"
    if cuc_db.is_file():
        try:
            rcon = sqlite3.connect(f"file:{cuc_db}?mode=ro", uri=True)
            rcon.row_factory = sqlite3.Row
            rows = rcon.execute("SELECT id, store_name, purchased_at, total_eur, overpay_summary_json FROM receipts ORDER BY id ASC").fetchall()
            rcon.close()
            for r in rows:
                ext_ref = f"cucina_receipt_{r['id']}"
                alerts = json.loads(r["overpay_summary_json"] or "[]")
                ov_avg = round(sum(float(a.get("overpay_pct") or 0) for a in alerts) / len(alerts), 1) if alerts else None
                note = f"{len(alerts)} alert sovrapprezzo" if alerts else "Importato da Cucina"
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO expenses(
                        expense_date, category, store_name, amount_eur, source,
                        external_ref, overpay_pct_avg, notes, created_at
                    ) VALUES (?, 'spesa_casa', ?, ?, 'scontrino_cucina', ?, ?, ?, ?)
                    """,
                    (str(r["purchased_at"] or mc.local_today_str())[:10], r["store_name"] or "Supermercato", float(r["total_eur"] or 0), ext_ref, ov_avg, note, now),
                )
                if cur.rowcount > 0:
                    imported += 1
                else:
                    skipped += 1
            conn.commit()
        except Exception as exc:
            return {"ok": False, "cucina_active": True, "imported": imported, "skipped": skipped, "error": str(exc)}

    return {"ok": True, "cucina_active": True, "imported": imported, "skipped": skipped}


def _compute_analytics(conn, month_id: str) -> dict[str, Any]:
    # Speso nel mese corrente per categoria
    month_rows = conn.execute(
        "SELECT category, SUM(amount_eur) AS tot FROM expenses WHERE substr(expense_date, 1, 7) = ? GROUP BY category",
        (month_id,),
    ).fetchall()
    spent_by_cat = {c: 0.0 for c in CATEGORIES}
    for r in month_rows:
        cat = r["category"] if r["category"] in spent_by_cat else "altro"
        spent_by_cat[cat] = round(spent_by_cat[cat] + float(r["tot"] or 0), 2)

    bud_rows = conn.execute("SELECT category, limit_eur FROM budgets WHERE month_id=?", (month_id,)).fetchall()
    budget_by_cat = {r["category"]: float(r["limit_eur"] or 0) for r in bud_rows}

    total_spent_month = round(sum(spent_by_cat.values()), 2)
    total_budget_month = round(sum(budget_by_cat.values()), 2)

    cat_comparison = [
        {
            "category": c,
            "spent": spent_by_cat[c],
            "budget": budget_by_cat.get(c, 0.0),
        }
        for c in CATEGORIES
    ]

    # Trend ultimi 6 mesi
    today = datetime.now(timezone.utc).date()
    y, m = today.year, today.month
    months_keys = []
    for _ in range(6):
        months_keys.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months_keys.reverse()

    m_rows = conn.execute(
        "SELECT substr(expense_date, 1, 7) AS mid, SUM(amount_eur) AS tot FROM expenses GROUP BY mid"
    ).fetchall()
    m_map = {r["mid"]: round(float(r["tot"] or 0), 2) for r in m_rows}
    monthly_trend = [{"month": mk, "spent": m_map.get(mk, 0.0)} for mk in months_keys]

    # Classifica negozi (totale speso + media sovrapprezzo rilevata dagli scontrini)
    st_rows = conn.execute(
        """
        SELECT store_name, COUNT(*) AS visits, SUM(amount_eur) AS tot, AVG(overpay_pct_avg) AS avg_ov
        FROM expenses
        WHERE TRIM(store_name) != ''
        GROUP BY store_name
        ORDER BY tot DESC
        LIMIT 10
        """
    ).fetchall()
    stores = [
        {
            "store_name": r["store_name"],
            "visits": int(r["visits"]),
            "total_eur": round(float(r["tot"] or 0), 2),
            "avg_overpay_pct": round(float(r["avg_ov"]), 1) if r["avg_ov"] is not None else None,
        }
        for r in st_rows
    ]

    return {
        "month_id": month_id,
        "total_spent_month": total_spent_month,
        "total_budget_month": total_budget_month,
        "cat_comparison": cat_comparison,
        "monthly_trend_6m": monthly_trend,
        "stores": stores,
    }


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        _init_db(conn)
        month_id = (query.get("month") or [_current_month_id()])[0].strip() or _current_month_id()

        if method == "GET" and subpath in {"", "/", "/summary"}:
            an = _compute_analytics(conn, _current_month_id())
            bud_txt = f" / €{an['total_budget_month']:.0f}" if an["total_budget_month"] > 0 else " (imposta budget)"
            return 200, {
                "plugin": "spese_budget",
                "headline": f"Questo mese: €{an['total_spent_month']:.2f}{bud_txt}",
                "subline": f"{len(an['stores'])} negozi tracciati · sync scontrini pronto",
            }

        if method == "GET" and subpath == "/expenses":
            cat_f = (query.get("category") or [""])[0].strip()
            sql = "SELECT * FROM expenses WHERE substr(expense_date,1,7)=?"
            params: list[Any] = [month_id]
            if cat_f and cat_f != "tutte":
                sql += " AND category=?"
                params.append(cat_f)
            sql += " ORDER BY expense_date DESC, id DESC LIMIT 150"
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            cats = _all_categories(conn)
            return 200, {"month_id": month_id, "categories": cats, "expenses": rows}

        if method == "POST" and subpath == "/expenses":
            amount = float(body.get("amount_eur") or 0)
            if amount <= 0:
                return 400, {"error": "amount_eur deve essere > 0"}
            cats = _all_categories(conn)
            cat = str(body.get("category") or "altro").strip().lower()
            if cat not in cats:
                cat = "altro"
            cur = conn.execute(
                """
                INSERT INTO expenses(expense_date, category, store_name, amount_eur, source, notes, created_at)
                VALUES (?, ?, ?, ?, 'manuale', ?, ?)
                """,
                (
                    str(body.get("expense_date") or mc.local_today_str())[:10],
                    cat,
                    str(body.get("store_name") or "").strip(),
                    round(amount, 2),
                    str(body.get("notes") or "").strip(),
                    mc.utc_now_iso(),
                ),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid}

        m_ex = re.match(r"^/expenses/(\d+)$", subpath)
        if m_ex:
            eid = int(m_ex.group(1))
            if method == "DELETE":
                conn.execute("DELETE FROM expenses WHERE id=?", (eid,))
                conn.commit()
                return 200, {"ok": True}
            if method == "PUT":
                row = conn.execute("SELECT * FROM expenses WHERE id=?", (eid,)).fetchone()
                if not row:
                    return 404, {"error": "expense_not_found"}
                conn.execute(
                    "UPDATE expenses SET expense_date=?, category=?, store_name=?, amount_eur=?, notes=? WHERE id=?",
                    (
                        str(body.get("expense_date") or row["expense_date"])[:10],
                        str(body.get("category") or row["category"]).strip().lower(),
                        str(body.get("store_name") if body.get("store_name") is not None else row["store_name"]).strip(),
                        round(float(body.get("amount_eur") or row["amount_eur"]), 2),
                        str(body.get("notes") if body.get("notes") is not None else row["notes"]).strip(),
                        eid,
                    ),
                )
                conn.commit()
                return 200, {"ok": True, "id": eid}

        if method == "GET" and subpath == "/categories":
            custom = [dict(r) for r in conn.execute("SELECT * FROM custom_categories ORDER BY name ASC").fetchall()]
            return 200, {"categories": _all_categories(conn), "custom": custom}

        if method == "POST" and subpath == "/categories":
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name mancante"}
            slug = mc.slugify(name, 30).replace("-", "_")
            conn.execute(
                "INSERT OR IGNORE INTO custom_categories(name, slug, color_hint) VALUES (?, ?, ?)",
                (name, slug, str(body.get("color_hint") or "")),
            )
            conn.commit()
            return 201, {"ok": True, "slug": slug, "categories": _all_categories(conn)}

        if method == "GET" and subpath == "/recurring":
            rows = [dict(r) for r in conn.execute("SELECT * FROM recurring_expenses ORDER BY active DESC, next_due_date ASC").fetchall()]
            monthly_tot = 0.0
            for r in rows:
                if not r["active"]:
                    continue
                amt = float(r["amount_eur"] or 0)
                cy = r["billing_cycle"]
                monthly_tot += amt * 4.33 if cy == "settimanale" else (amt / 12.0 if cy == "annuale" else amt)
            return 200, {"recurring": rows, "monthly_equivalent_eur": round(monthly_tot, 2)}

        if method == "POST" and subpath == "/recurring":
            title = str(body.get("title") or "").strip()
            amt = float(body.get("amount_eur") or 0)
            if not title or amt <= 0:
                return 400, {"error": "title e amount_eur > 0 obbligatori"}
            due = str(body.get("next_due_date") or mc.local_today_str())[:10]
            cy = str(body.get("billing_cycle") or "mensile").lower()
            if cy not in {"mensile", "annuale", "settimanale"}:
                cy = "mensile"
            cur = conn.execute(
                """
                INSERT INTO recurring_expenses(title, category, amount_eur, billing_cycle, next_due_date, active, notes, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (title, str(body.get("category") or "abbonamenti"), round(amt, 2), cy, due, str(body.get("notes") or ""), mc.utc_now_iso()),
            )
            conn.commit()
            # Pubblica scadenza su core_events per il widget
            ctx["publish_event"]("deadline", {"id": f"rec_exp_{cur.lastrowid}", "title": f"{title} (€{amt:.2f})", "due_date": due, "source": "spese_budget", "deep_link": "/apps/spese/"})
            return 201, {"ok": True, "id": cur.lastrowid}

        m_rec_exp = re.match(r"^/recurring/(\d+)$", subpath)
        if m_rec_exp:
            rid = int(m_rec_exp.group(1))
            if method == "DELETE":
                conn.execute("DELETE FROM recurring_expenses WHERE id=?", (rid,))
                conn.commit()
                return 200, {"ok": True}
            if method in {"PUT", "PATCH"}:
                row = conn.execute("SELECT * FROM recurring_expenses WHERE id=?", (rid,)).fetchone()
                if not row:
                    return 404, {"error": "recurring_not_found"}
                conn.execute(
                    "UPDATE recurring_expenses SET title=?, category=?, amount_eur=?, billing_cycle=?, next_due_date=?, active=?, notes=? WHERE id=?",
                    (
                        str(body.get("title") or row["title"]),
                        str(body.get("category") or row["category"]),
                        round(float(body.get("amount_eur") or row["amount_eur"]), 2),
                        str(body.get("billing_cycle") or row["billing_cycle"]),
                        str(body.get("next_due_date") or row["next_due_date"])[:10],
                        int(bool(body["active"])) if "active" in body else int(row["active"]),
                        str(body.get("notes") if body.get("notes") is not None else row["notes"]),
                        rid,
                    ),
                )
                conn.commit()
                return 200, {"ok": True}

        if method == "POST" and subpath == "/recurring/apply-due":
            today_s = mc.local_today_str()
            now = mc.utc_now_iso()
            due_rows = conn.execute("SELECT * FROM recurring_expenses WHERE active=1 AND next_due_date <= ?", (today_s,)).fetchall()
            applied = 0
            for r in due_rows:
                ext_ref = f"recurring_{r['id']}_{r['next_due_date']}"
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO expenses(expense_date, category, store_name, amount_eur, source, external_ref, notes, created_at)
                    VALUES (?, ?, ?, ?, 'ricorrente', ?, ?, ?)
                    """,
                    (r["next_due_date"], r["category"], r["title"], float(r["amount_eur"]), ext_ref, r["notes"], now),
                )
                if cur.rowcount > 0:
                    applied += 1
                nxt = _advance_due_date(r["next_due_date"], r["billing_cycle"])
                conn.execute("UPDATE recurring_expenses SET next_due_date=? WHERE id=?", (nxt, r["id"]))
            conn.commit()
            return 200, {"ok": True, "applied": applied}

        if method == "GET" and subpath == "/price-comparison":
            return 200, _compute_price_comparison()

        if method == "GET" and subpath == "/analytics/extra":
            fc = _compute_forecast(conn, month_id)
            budget_tot = float(fc.get("total_budget") or 0.0)
            # Mese precedente YYYY-MM
            try:
                y, m = int(month_id[:4]), int(month_id[5:7])
                prev_m = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
            except Exception:
                prev_m = month_id

            def _month_split(mid: str) -> dict[str, float]:
                rows = conn.execute(
                    "SELECT category, source, amount_eur FROM expenses WHERE substr(expense_date,1,7)=?",
                    (mid,),
                ).fetchall()
                fixed = home_food = variable = 0.0
                for r in rows:
                    amt = float(r["amount_eur"] or 0.0)
                    cat = str(r["category"] or "").lower()
                    src = str(r["source"] or "").lower()
                    if src == "ricorrente" or cat == "abbonamenti":
                        fixed += amt
                    elif cat == "spesa_casa":
                        home_food += amt
                    else:
                        variable += amt
                return {
                    "fixed": round(fixed, 2),
                    "home_food": round(home_food, 2),
                    "variable": round(variable, 2),
                    "total_variable": round(home_food + variable, 2),
                    "total": round(fixed + home_food + variable, 2),
                }

            cur_s = _month_split(month_id)
            prev_s = _month_split(prev_m)
            residual = round(budget_tot - cur_s["total"], 2) if budget_tot > 0 else 0.0
            tot_cur = cur_s["total"] or 1.0
            return 200, {
                "month": month_id,
                "prev_month": prev_m,
                "waterfall": {
                    "budget_initial": round(budget_tot, 2),
                    "fixed": cur_s["fixed"],
                    "home_food": cur_s["home_food"],
                    "variable": cur_s["variable"],
                    "residual": residual,
                    "over_budget": budget_tot > 0 and residual < 0,
                },
                "fixed_vs_variable": {
                    "fixed_eur": cur_s["fixed"],
                    "fixed_pct": round((cur_s["fixed"] / tot_cur) * 100.0, 1) if cur_s["total"] > 0 else 0.0,
                    "variable_eur": cur_s["total_variable"],
                    "variable_pct": round((cur_s["total_variable"] / tot_cur) * 100.0, 1) if cur_s["total"] > 0 else 0.0,
                    "prev_fixed_eur": prev_s["fixed"],
                    "prev_variable_eur": prev_s["total_variable"],
                    "delta_fixed_eur": round(cur_s["fixed"] - prev_s["fixed"], 2),
                    "delta_variable_eur": round(cur_s["total_variable"] - prev_s["total_variable"], 2),
                },
            }

        if method == "GET" and subpath == "/forecast":
            return 200, _compute_forecast(conn, month_id)

        if method == "GET" and subpath == "/monthly-compare":
            m1 = (query.get("m1") or [month_id])[0].strip() or month_id
            m2 = (query.get("m2") or [_prev_month_id(m1)])[0].strip() or _prev_month_id(m1)
            a1 = _compute_analytics(conn, m1)
            a2 = _compute_analytics(conn, m2)
            map1 = {c["category"]: c["spent"] for c in a1["cat_comparison"]}
            map2 = {c["category"]: c["spent"] for c in a2["cat_comparison"]}
            cats = _all_categories(conn)
            rows_cmp = [
                {"category": c, "m1_spent": map1.get(c, 0.0), "m2_spent": map2.get(c, 0.0), "delta": round(map1.get(c, 0.0) - map2.get(c, 0.0), 2)}
                for c in cats
            ]
            return 200, {"m1": m1, "m2": m2, "m1_total": a1["total_spent_month"], "m2_total": a2["total_spent_month"], "categories": rows_cmp}

        if method == "POST" and subpath == "/budgets":
            mid = str(body.get("month_id") or _current_month_id())
            cat = str(body.get("category") or "spesa_casa").strip().lower()
            lim = max(0.0, float(body.get("limit_eur") or 0))
            conn.execute(
                "INSERT INTO budgets(month_id, category, limit_eur) VALUES (?, ?, ?) ON CONFLICT(month_id, category) DO UPDATE SET limit_eur=excluded.limit_eur",
                (mid, cat, lim),
            )
            conn.commit()
            return 200, {"ok": True, "month_id": mid, "category": cat, "limit_eur": lim}

        if method == "POST" and subpath == "/sync-receipts":
            return 200, _sync_receipts_from_cucina(conn, ctx["cfg"])

        if method == "GET" and subpath == "/analytics":
            return 200, _compute_analytics(conn, month_id)

        if method == "GET" and subpath == "/export.csv":
            rows = conn.execute("SELECT * FROM expenses ORDER BY expense_date DESC, id DESC").fetchall()
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["id", "expense_date", "category", "store_name", "amount_eur", "source", "overpay_pct_avg", "notes", "created_at"])
            for r in rows:
                w.writerow([r["id"], r["expense_date"], r["category"], r["store_name"], r["amount_eur"], r["source"], r["overpay_pct_avg"], r["notes"], r["created_at"]])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"spese_budget_{mc.local_today_str()}.csv",
            }

        return 404, {"error": "not_found"}
    finally:
        conn.close()
