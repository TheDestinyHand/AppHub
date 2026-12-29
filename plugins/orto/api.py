"""
Plugin autonomo `orto` — Orto estivo in vasi, cassoni e terra piena.
DB dedicato: `data/plugins/orto.db`.
Ponti cross-app fault-isolated:
- raccolto -> `core_events` (`harvest_logged`) + `data/plugins/cucina_dispensa.db` (`pantry_items`, source='orto')
- spesa -> `core_events` (`orto_expense`) + `data/plugins/spese_budget.db` (`expenses`)
- raccolta stimata -> `core_events` (`deadline`) visibile in Widget / Oggi / Calendario.
"""

from __future__ import annotations

import csv
import importlib.util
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

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("orto_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

VALID_SPACE_TYPES = ("vaso", "cassone", "aiuola_terra")
VALID_SUN = ("pieno_sole", "mezz_ombra", "ombra")
VALID_STAGES = ("semina", "trapianto", "crescita", "fioritura", "pronto", "fine_ciclo")
VALID_ACTIONS = ("innaffiato", "concimato", "cimato", "trattamento", "problema", "raccolto", "spesa", "nota")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS crops (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    family TEXT NOT NULL DEFAULT '',
    min_pot_liters INTEGER NOT NULL DEFAULT 10,
    spacing_cm INTEGER NOT NULL DEFAULT 25,
    sun_needs TEXT NOT NULL DEFAULT 'pieno_sole',
    water_interval_days INTEGER NOT NULL DEFAULT 2,
    sow_months_json TEXT NOT NULL DEFAULT '[]',
    harvest_days_est INTEGER NOT NULL DEFAULT 60,
    good_companions_json TEXT NOT NULL DEFAULT '[]',
    bad_companions_json TEXT NOT NULL DEFAULT '[]',
    est_price_eur_kg REAL NOT NULL DEFAULT 3.0,
    notes_it TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS spaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    space_type TEXT NOT NULL DEFAULT 'vaso',
    width_cm REAL NOT NULL DEFAULT 30,
    length_cm REAL NOT NULL DEFAULT 30,
    depth_cm REAL NOT NULL DEFAULT 30,
    volume_liters REAL NOT NULL DEFAULT 0,
    area_sqm REAL NOT NULL DEFAULT 0,
    sun_exposure TEXT NOT NULL DEFAULT 'pieno_sole',
    grid_cols INTEGER NOT NULL DEFAULT 1,
    grid_rows INTEGER NOT NULL DEFAULT 1,
    position_index INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS plantings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL,
    cell_row INTEGER NOT NULL DEFAULT 0,
    cell_col INTEGER NOT NULL DEFAULT 0,
    crop_id TEXT NOT NULL,
    season_year INTEGER NOT NULL,
    plants_count INTEGER NOT NULL DEFAULT 1,
    planted_at TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'trapianto',
    expected_harvest_date TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'piantina',
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (space_id) REFERENCES spaces(id) ON DELETE CASCADE,
    FOREIGN KEY (crop_id) REFERENCES crops(id)
);

CREATE TABLE IF NOT EXISTS garden_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    planting_id INTEGER DEFAULT NULL,
    space_id INTEGER DEFAULT NULL,
    log_date TEXT NOT NULL,
    action_type TEXT NOT NULL DEFAULT 'nota',
    harvest_qty REAL NOT NULL DEFAULT 0,
    harvest_unit TEXT NOT NULL DEFAULT 'g',
    cost_eur REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    input_mode TEXT NOT NULL DEFAULT 'manual',
    FOREIGN KEY (planting_id) REFERENCES plantings(id) ON DELETE SET NULL,
    FOREIGN KEY (space_id) REFERENCES spaces(id) ON DELETE SET NULL
);
"""


def _init_and_seed(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    for c in seed_data.SEED_CROPS:
        conn.execute(
            """
            INSERT OR IGNORE INTO crops(
                id, name, family, min_pot_liters, spacing_cm, sun_needs,
                water_interval_days, sow_months_json, harvest_days_est,
                good_companions_json, bad_companions_json, est_price_eur_kg, notes_it
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                c["id"], c["name"], c["family"], int(c["min_pot_liters"]), int(c["spacing_cm"]),
                c["sun_needs"], int(c["water_interval_days"]),
                json.dumps(c["sow_months"]), int(c["harvest_days_est"]),
                json.dumps(c["good_companions"]), json.dumps(c["bad_companions"]),
                float(c["est_price_eur_kg"]), c["notes_it"],
            ),
        )
    conn.commit()


def _shift_months(months: list[int], shift: int) -> list[int]:
    if not shift:
        return months
    return [((m - 1 + shift) % 12) + 1 for m in months]


def _format_crop(r: sqlite3.Row, shift: int = 0) -> dict[str, Any]:
    d = dict(r)
    raw_m = json.loads(d.pop("sow_months_json", "[]") or "[]")
    d["sow_months"] = _shift_months(raw_m, shift)
    d["good_companions"] = json.loads(d.pop("good_companions_json", "[]") or "[]")
    d["bad_companions"] = json.loads(d.pop("bad_companions_json", "[]") or "[]")
    return d


def _qty_to_kg(qty: float, unit: str) -> float:
    u = (unit or "g").lower().strip()
    if u == "kg":
        return float(qty)
    if u == "g":
        return float(qty) / 1000.0
    # "pz" -> stima conservativa 0.15 kg/pz
    return float(qty) * 0.15


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", (s or "crop").strip().lower()).strip("_") or "crop"


def _check_planting(
    conn: sqlite3.Connection,
    space_id: int,
    cell_row: int,
    cell_col: int,
    crop_id: str,
    season_year: int,
) -> dict[str, Any]:
    sp = conn.execute("SELECT * FROM spaces WHERE id=?", (space_id,)).fetchone()
    cr = conn.execute("SELECT * FROM crops WHERE id=?", (crop_id,)).fetchone()
    if not sp or not cr:
        return {"ok": False, "warnings": ["Spazio o coltura non trovato."], "positives": []}

    crop = _format_crop(cr)
    warnings: list[str] = []
    positives: list[str] = []

    # 1. Idoneità vaso / contenitore
    if sp["space_type"] in ("vaso", "cassone") and float(sp["volume_liters"] or 0) > 0:
        if float(sp["volume_liters"]) < int(crop["min_pot_liters"]):
            warnings.append(
                f"Vaso piccolo per {crop['name']}: {sp['volume_liters']:.0f} L disponibili, consigliati almeno {crop['min_pot_liters']} L."
            )
        else:
            positives.append(f"Capacità contenitore adeguata ({sp['volume_liters']:.0f} L >= {crop['min_pot_liters']} L).")

    # 2. Esposizione sole
    if crop["sun_needs"] == "pieno_sole" and sp["sun_exposure"] in ("mezz_ombra", "ombra"):
        warnings.append(f"Esposizione ridotta: {crop['name']} preferisce pieno sole, questo spazio è in {sp['sun_exposure'].replace('_', ' ')}.")
    elif crop["sun_needs"] == "mezz_ombra" and sp["sun_exposure"] == "ombra":
        warnings.append(f"Ombra piena: {crop['name']} cresce meglio in mezz'ombra luminosa.")

    # 3. Rotazione (stessa famiglia nello stesso spazio l'anno precedente)
    prev_rows = conn.execute(
        """
        SELECT c.name, c.family FROM plantings p
        JOIN crops c ON c.id = p.crop_id
        WHERE p.space_id=? AND p.season_year=? AND c.family=?
        """,
        (space_id, season_year - 1, crop["family"]),
    ).fetchall()
    if prev_rows and crop["family"]:
        prev_names = sorted({r["name"] for r in prev_rows})
        warnings.append(
            f"Rotazione consigliata: nello stesso spazio nel {season_year - 1} c'era già la famiglia '{crop['family']}' ({', '.join(prev_names)})."
        )

    # 4. Consociazioni con celle adiacenti nella stessa stagione e spazio
    adj_rows = conn.execute(
        """
        SELECT p.cell_row, p.cell_col, p.crop_id, c.name, c.good_companions_json, c.bad_companions_json
        FROM plantings p
        JOIN crops c ON c.id = p.crop_id
        WHERE p.space_id=? AND p.season_year=? AND p.status='active'
        """,
        (space_id, season_year),
    ).fetchall()
    good_set = set(crop["good_companions"])
    bad_set = set(crop["bad_companions"])
    for ar in adj_rows:
        dist = abs(int(ar["cell_row"]) - cell_row) + abs(int(ar["cell_col"]) - cell_col)
        if dist > 1:
            continue
        if ar["crop_id"] == crop_id and dist == 0:
            continue
        other_good = set(json.loads(ar["good_companions_json"] or "[]"))
        other_bad = set(json.loads(ar["bad_companions_json"] or "[]"))
        if ar["crop_id"] in bad_set or crop_id in other_bad:
            warnings.append(f"Consociazione sconsigliata vicino a {ar['name']}.")
        elif ar["crop_id"] in good_set or crop_id in other_good:
            positives.append(f"Ottima consociazione vicino a {ar['name']}.")

    return {
        "ok": True,
        "compatible": len(warnings) == 0,
        "warnings": warnings,
        "positives": positives,
    }


def _sync_planting_deadline(ctx: dict[str, Any], planting_id: int, crop_name: str, due_date: str, remove_only: bool = False) -> None:
    try:
        cconn = ctx["connect_core_db"]()
        try:
            rows = cconn.execute(
                "SELECT id, payload_json FROM core_events WHERE event_type='deadline' AND source_plugin='orto'"
            ).fetchall()
            for r in rows:
                try:
                    pl = json.loads(r["payload_json"] or "{}")
                    if int(pl.get("planting_id") or 0) == planting_id:
                        cconn.execute("DELETE FROM core_events WHERE id=?", (r["id"],))
                except Exception:
                    pass
            today = mc.local_today_str()
            if (not remove_only) and due_date and due_date[:10] >= today:
                pl = {
                    "planting_id": planting_id,
                    "title": f"Raccolta stimata: {crop_name}"[:60],
                    "due_date": due_date[:10],
                    "deep_link": "/#/app/orto/oggi",
                }
                cconn.execute(
                    "INSERT INTO core_events(event_type, source_plugin, payload_json, created_at) VALUES ('deadline', 'orto', ?, ?)",
                    (json.dumps(pl, ensure_ascii=False), mc.utc_now_iso()),
                )
            cconn.commit()
        finally:
            cconn.close()
    except Exception:
        pass


def _bridge_harvest_to_kitchen(crop_name: str, qty: float, unit: str) -> dict[str, Any]:
    """Aggiunge il raccolto dell'orto in `cucina_dispensa.db` (`pantry_items`, source='orto', €0) se attivo."""
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        cuc = plugs.get("cucina_dispensa")
        if not cuc or cuc.get("season_status") != "active" or not cuc.get("enabled"):
            return {"sent": False, "reason": "cucina_dispensa_dormant"}
        kconn = morning_plugins.connect_plugin_db("cucina_dispensa", cuc.get("db_name"))
        try:
            base_word = crop_name.split()[0].lower()
            ing = kconn.execute(
                "SELECT id, name_it, unit_default FROM ingredients WHERE lower(name_it)=? OR lower(name_it) LIKE ? LIMIT 1",
                (crop_name.lower(), f"%{base_word}%"),
            ).fetchone()
            if not ing:
                iid = f"orto_{_slug(crop_name)}"
                kconn.execute(
                    "INSERT OR IGNORE INTO ingredients(id, name_it, synonyms_json, category, unit_default) VALUES (?, ?, '[]', 'freschi', ?)",
                    (iid, crop_name, unit or "g"),
                )
                ing_id = iid
            else:
                ing_id = ing["id"]
            now = mc.utc_now_iso()
            kconn.execute(
                """
                INSERT INTO pantry_items(ingredient_id, qty, unit, status, expires_at, updated_at, source)
                VALUES (?, ?, ?, 'presente', '', ?, 'orto')
                ON CONFLICT(ingredient_id) DO UPDATE SET
                    qty = pantry_items.qty + excluded.qty,
                    status = 'presente',
                    updated_at = excluded.updated_at,
                    source = 'orto'
                """,
                (ing_id, float(qty or 1), unit or "g", now),
            )
            kconn.commit()
            return {"sent": True, "ingredient_id": ing_id}
        finally:
            kconn.close()
    except Exception as exc:
        return {"sent": False, "reason": str(exc)}


def _bridge_expense_to_budget(log_id: int, log_date: str, cost_eur: float, notes: str) -> dict[str, Any]:
    """Importa opzionalmente una spesa orto in `spese_budget.db` se il plugin è attivo."""
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        sp = plugs.get("spese_budget")
        if not sp or sp.get("season_status") != "active" or not sp.get("enabled"):
            return {"sent": False, "reason": "spese_budget_dormant"}
        sconn = morning_plugins.connect_plugin_db("spese_budget", sp.get("db_name"))
        try:
            ext_ref = f"orto_log:{log_id}"
            sconn.execute(
                """
                INSERT OR IGNORE INTO expenses(expense_date, category, store_name, amount_eur, source, external_ref, notes, created_at)
                VALUES (?, 'altro', 'Orto', ?, 'manuale', ?, ?, ?)
                """,
                (log_date[:10], float(cost_eur), ext_ref, f"[Orto] {notes}".strip(), mc.utc_now_iso()),
            )
            sconn.commit()
            return {"sent": True, "external_ref": ext_ref}
        finally:
            sconn.close()
    except Exception as exc:
        return {"sent": False, "reason": str(exc)}


def _compute_today(conn: sqlite3.Connection) -> dict[str, Any]:
    today = datetime.now().date()
    today_s = today.strftime("%Y-%m-%d")
    in_7d = (today + timedelta(days=7)).strftime("%Y-%m-%d")
    cut_14d = (today - timedelta(days=14)).strftime("%Y-%m-%d")

    water_tasks = []
    harvest_tasks = []
    plantings = conn.execute(
        """
        SELECT p.*, s.name AS space_name, s.space_type, c.name AS crop_name, c.water_interval_days
        FROM plantings p
        JOIN spaces s ON s.id = p.space_id
        JOIN crops c ON c.id = p.crop_id
        WHERE p.status = 'active'
        """
    ).fetchall()

    # Raggruppa per spazio il water_interval minimo tra le colture attive
    space_min_interval: dict[int, tuple[str, int]] = {}
    for p in plantings:
        sid = int(p["space_id"])
        iv = max(1, int(p["water_interval_days"] or 2))
        if sid not in space_min_interval or iv < space_min_interval[sid][1]:
            space_min_interval[sid] = (p["space_name"], iv)

        ehd = str(p["expected_harvest_date"] or "")[:10]
        if p["stage"] == "pronto" or (ehd and ehd <= in_7d):
            harvest_tasks.append({
                "planting_id": p["id"],
                "space_name": p["space_name"],
                "crop_name": p["crop_name"],
                "stage": p["stage"],
                "expected_harvest_date": ehd,
            })

    for sid, (sname, interval) in space_min_interval.items():
        last_w = conn.execute(
            "SELECT MAX(log_date) AS d FROM garden_logs WHERE space_id=? AND action_type='innaffiato'",
            (sid,),
        ).fetchone()["d"]
        needs_water = True
        days_since = None
        if last_w:
            try:
                days_since = (today - datetime.strptime(last_w[:10], "%Y-%m-%d").date()).days
                needs_water = days_since >= interval
            except Exception:
                needs_water = True
        if needs_water:
            water_tasks.append({
                "space_id": sid,
                "space_name": sname,
                "interval_days": interval,
                "last_watered": last_w or "mai",
                "days_since": days_since,
            })

    problems = [
        dict(r)
        for r in conn.execute(
            """
            SELECT l.*, s.name AS space_name
            FROM garden_logs l
            LEFT JOIN spaces s ON s.id = l.space_id
            WHERE l.action_type='problema' AND l.log_date >= ?
            ORDER BY l.log_date DESC, l.id DESC LIMIT 10
            """,
            (cut_14d,),
        ).fetchall()
    ]
    return {
        "today": today_s,
        "water_tasks": water_tasks,
        "harvest_tasks": harvest_tasks,
        "open_problems": problems,
    }


def _compute_analytics(conn: sqlite3.Connection, year: int) -> dict[str, Any]:
    yr_s = str(year)
    logs = conn.execute(
        """
        SELECT l.*, p.crop_id, p.plants_count, s.space_type, s.area_sqm,
               c.name AS crop_name, c.est_price_eur_kg
        FROM garden_logs l
        LEFT JOIN plantings p ON p.id = l.planting_id
        LEFT JOIN spaces s ON s.id = COALESCE(l.space_id, p.space_id)
        LEFT JOIN crops c ON c.id = p.crop_id
        ORDER BY l.log_date ASC
        """
    ).fetchall()

    by_crop_kg: dict[str, float] = defaultdict(float)
    by_space_type_kg: dict[str, float] = defaultdict(float)
    monthly_kg: dict[str, float] = defaultdict(float)
    by_year_kg: dict[str, float] = defaultdict(float)
    by_year_cost: dict[str, float] = defaultdict(float)

    total_kg = 0.0
    total_value_eur = 0.0
    total_cost_eur = 0.0

    for r in logs:
        ly = str(r["log_date"] or "")[:4]
        if r["action_type"] == "raccolto":
            kg = _qty_to_kg(float(r["harvest_qty"] or 0), r["harvest_unit"])
            by_year_kg[ly] += kg
            if ly == yr_s:
                total_kg += kg
                cname = r["crop_name"] or "Altro"
                by_crop_kg[cname] += kg
                st_type = r["space_type"] or "vaso"
                by_space_type_kg[st_type] += kg
                monthly_kg[str(r["log_date"])[:7]] += kg
                price = float(r["est_price_eur_kg"] or 3.0)
                total_value_eur += kg * price
        elif r["action_type"] == "spesa":
            c_eur = float(r["cost_eur"] or 0)
            by_year_cost[ly] += c_eur
            if ly == yr_s:
                total_cost_eur += c_eur

    # Resa kg/pianta e kg/m² nell'anno selezionato
    plants_tot = conn.execute(
        "SELECT COALESCE(SUM(plants_count), 0) AS s FROM plantings WHERE season_year=?",
        (year,),
    ).fetchone()["s"] or 0
    area_tot = conn.execute(
        "SELECT COALESCE(SUM(area_sqm), 0) AS s FROM spaces WHERE active=1"
    ).fetchone()["s"] or 0.0

    kg_per_plant = round(total_kg / plants_tot, 2) if plants_tot > 0 else 0.0
    kg_per_sqm = round(total_kg / area_tot, 2) if area_tot > 0 else 0.0

    seasons = sorted(set(list(by_year_kg.keys()) + list(by_year_cost.keys()) + [yr_s]))
    season_compare = [
        {"year": y, "kg": round(by_year_kg.get(y, 0.0), 2), "cost_eur": round(by_year_cost.get(y, 0.0), 2)}
        for y in seasons if y
    ]

    return {
        "year": year,
        "total_kg": round(total_kg, 2),
        "est_value_eur": round(total_value_eur, 2),
        "total_cost_eur": round(total_cost_eur, 2),
        "net_balance_eur": round(total_value_eur - total_cost_eur, 2),
        "kg_per_plant": kg_per_plant,
        "kg_per_sqm": kg_per_sqm,
        "by_crop": [{"crop": k, "kg": round(v, 2)} for k, v in sorted(by_crop_kg.items(), key=lambda x: -x[1])],
        "by_space_type": [
            {"space_type": st_t, "kg": round(by_space_type_kg.get(st_t, 0.0), 2)}
            for st_t in VALID_SPACE_TYPES
        ],
        "monthly_harvest": [{"month": m, "kg": round(v, 2)} for m, v in sorted(monthly_kg.items())],
        "season_compare": season_compare,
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
        _init_and_seed(conn)
        sub = subpath.rstrip("/") or "/"
        orto_cfg = (ctx.get("cfg") or {}).get("orto") or {}
        month_shift = int(orto_cfg.get("season_months_shift") or 0)
        cur_year = datetime.now().year

        # GET /summary
        if method == "GET" and sub == "/summary":
            act = conn.execute("SELECT COUNT(*) AS c FROM plantings WHERE status='active'").fetchone()["c"]
            vasi = conn.execute("SELECT COUNT(*) AS c FROM spaces WHERE active=1 AND space_type IN ('vaso','cassone')").fetchone()["c"]
            terra = conn.execute("SELECT COUNT(*) AS c FROM spaces WHERE active=1 AND space_type='aiuola_terra'").fetchone()["c"]
            an = _compute_analytics(conn, cur_year)
            return 200, {
                "summary": f"Attive: {act} colture ({vasi} vasi · {terra} terra) · Raccolto stagione: {an['total_kg']} kg",
                "active_plantings": act,
                "pots_count": vasi,
                "ground_count": terra,
                "season_kg": an["total_kg"],
            }

        # GET / POST /crops
        if method == "GET" and sub == "/crops":
            rows = conn.execute("SELECT * FROM crops ORDER BY name ASC").fetchall()
            return 200, {"crops": [_format_crop(r, month_shift) for r in rows], "orto_config": orto_cfg}

        if method == "POST" and sub == "/crops":
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name_required"}
            cid = str(body.get("id") or _slug(name))
            conn.execute(
                """
                INSERT INTO crops(
                    id, name, family, min_pot_liters, spacing_cm, sun_needs,
                    water_interval_days, sow_months_json, harvest_days_est,
                    good_companions_json, bad_companions_json, est_price_eur_kg, notes_it
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid, name, str(body.get("family") or "").strip().lower(),
                    int(body.get("min_pot_liters") or 12), int(body.get("spacing_cm") or 25),
                    str(body.get("sun_needs") or "pieno_sole"), int(body.get("water_interval_days") or 2),
                    json.dumps(body.get("sow_months") or [4, 5]), int(body.get("harvest_days_est") or 60),
                    json.dumps(body.get("good_companions") or []), json.dumps(body.get("bad_companions") or []),
                    float(body.get("est_price_eur_kg") or 3.0), str(body.get("notes_it") or "").strip(),
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM crops WHERE id=?", (cid,)).fetchone()
            return 201, {"ok": True, "crop": _format_crop(row, month_shift)}

        # CRUD /spaces
        if method == "GET" and sub == "/spaces":
            rows = [dict(r) for r in conn.execute("SELECT * FROM spaces WHERE active=1 ORDER BY position_index ASC, id ASC").fetchall()]
            return 200, {"spaces": rows}

        if method == "POST" and sub == "/spaces":
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name_required"}
            st_t = str(body.get("space_type") or "vaso").strip().lower()
            if st_t not in VALID_SPACE_TYPES:
                st_t = "vaso"
            sun = str(body.get("sun_exposure") or "pieno_sole").strip().lower()
            if sun not in VALID_SUN:
                sun = "pieno_sole"
            w_cm = float(body.get("width_cm") or (30 if st_t == "vaso" else 100))
            l_cm = float(body.get("length_cm") or (30 if st_t == "vaso" else 120))
            d_cm = float(body.get("depth_cm") or (30 if st_t == "vaso" else 40))
            vol = float(body.get("volume_liters") or (round((w_cm * l_cm * d_cm) / 1000.0, 1) if st_t in ("vaso", "cassone") else 0))
            area = float(body.get("area_sqm") or round((w_cm * l_cm) / 10000.0, 2))
            cols = max(1, int(body.get("grid_cols") or (1 if st_t == "vaso" else 3)))
            rows_n = max(1, int(body.get("grid_rows") or (1 if st_t == "vaso" else 2)))
            cur = conn.execute(
                """
                INSERT INTO spaces(name, space_type, width_cm, length_cm, depth_cm, volume_liters, area_sqm, sun_exposure, grid_cols, grid_rows, position_index, active, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (name, st_t, w_cm, l_cm, d_cm, vol, area, sun, cols, rows_n, int(body.get("position_index") or 0), str(body.get("notes") or "").strip()),
            )
            conn.commit()
            row = dict(conn.execute("SELECT * FROM spaces WHERE id=?", (cur.lastrowid,)).fetchone())
            return 201, {"ok": True, "space": row}

        m_sp = re.match(r"^/spaces/(\d+)$", sub)
        if m_sp:
            sid = int(m_sp.group(1))
            row = conn.execute("SELECT * FROM spaces WHERE id=?", (sid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                # Rimuovi eventuali deadline core_events dei plantings di questo spazio
                for pr in conn.execute("SELECT id FROM plantings WHERE space_id=?", (sid,)).fetchall():
                    _sync_planting_deadline(ctx, pr["id"], "", "", remove_only=True)
                conn.execute("DELETE FROM spaces WHERE id=?", (sid,))
                conn.commit()
                return 200, {"ok": True, "deleted_id": sid}
            if method in ("PUT", "PATCH"):
                conn.execute(
                    "UPDATE spaces SET name=?, sun_exposure=?, volume_liters=?, area_sqm=?, grid_cols=?, grid_rows=?, notes=? WHERE id=?",
                    (
                        str(body.get("name", row["name"])).strip(),
                        str(body.get("sun_exposure", row["sun_exposure"])),
                        float(body.get("volume_liters", row["volume_liters"])),
                        float(body.get("area_sqm", row["area_sqm"])),
                        max(1, int(body.get("grid_cols", row["grid_cols"]))),
                        max(1, int(body.get("grid_rows", row["grid_rows"]))),
                        str(body.get("notes", row["notes"])).strip(),
                        sid,
                    ),
                )
                conn.commit()
                return 200, {"ok": True, "space": dict(conn.execute("SELECT * FROM spaces WHERE id=?", (sid,)).fetchone())}

        # POST /plantings/check
        if method == "POST" and sub == "/plantings/check":
            res = _check_planting(
                conn,
                int(body.get("space_id") or 0),
                int(body.get("cell_row") or 0),
                int(body.get("cell_col") or 0),
                str(body.get("crop_id") or "").strip(),
                int(body.get("season_year") or cur_year),
            )
            return 200, res

        # CRUD /plantings
        if method == "GET" and sub == "/plantings":
            yr = int((query.get("year") or [str(cur_year)])[0] or cur_year)
            st_f = (query.get("status") or ["active"])[0].strip().lower()
            sql = """
                SELECT p.*, c.name AS crop_name, c.family AS crop_family, s.name AS space_name, s.space_type
                FROM plantings p
                JOIN crops c ON c.id = p.crop_id
                JOIN spaces s ON s.id = p.space_id
                WHERE p.season_year = ?
            """
            params: list[Any] = [yr]
            if st_f in ("active", "closed"):
                sql += " AND p.status = ?"
                params.append(st_f)
            sql += " ORDER BY p.space_id ASC, p.cell_row ASC, p.cell_col ASC"
            return 200, {"plantings": [dict(r) for r in conn.execute(sql, params).fetchall()], "year": yr}

        if method == "POST" and sub == "/plantings":
            sid = int(body.get("space_id") or 0)
            cid = str(body.get("crop_id") or "").strip()
            cr = conn.execute("SELECT * FROM crops WHERE id=?", (cid,)).fetchone()
            if not sid or not cr:
                return 400, {"error": "invalid_space_or_crop"}
            yr = int(body.get("season_year") or cur_year)
            planted_at = str(body.get("planted_at") or mc.local_today_str())[:10]
            ehd = str(body.get("expected_harvest_date") or "").strip()[:10]
            if not ehd:
                try:
                    dt = datetime.strptime(planted_at, "%Y-%m-%d") + timedelta(days=int(cr["harvest_days_est"] or 60))
                    ehd = dt.strftime("%Y-%m-%d")
                except Exception:
                    ehd = ""
            stage = str(body.get("stage") or "trapianto").strip().lower()
            if stage not in VALID_STAGES:
                stage = "trapianto"
            chk = _check_planting(conn, sid, int(body.get("cell_row") or 0), int(body.get("cell_col") or 0), cid, yr)
            cur = conn.execute(
                """
                INSERT INTO plantings(space_id, cell_row, cell_col, crop_id, season_year, plants_count, planted_at, stage, expected_harvest_date, source, status, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid, int(body.get("cell_row") or 0), int(body.get("cell_col") or 0), cid, yr,
                    max(1, int(body.get("plants_count") or 1)), planted_at, stage, ehd,
                    str(body.get("source") or "piantina"), str(body.get("status") or "active"),
                    str(body.get("notes") or "").strip(),
                ),
            )
            conn.commit()
            pid = cur.lastrowid
            if ehd and str(body.get("status") or "active") == "active":
                _sync_planting_deadline(ctx, pid, cr["name"], ehd, remove_only=False)
            row = dict(conn.execute("SELECT * FROM plantings WHERE id=?", (pid,)).fetchone())
            return 201, {"ok": True, "planting": row, "check": chk}

        m_pl = re.match(r"^/plantings/(\d+)$", sub)
        if m_pl:
            pid = int(m_pl.group(1))
            row = conn.execute("SELECT * FROM plantings WHERE id=?", (pid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM plantings WHERE id=?", (pid,))
                conn.commit()
                _sync_planting_deadline(ctx, pid, "", "", remove_only=True)
                return 200, {"ok": True, "deleted_id": pid}
            if method in ("PUT", "PATCH"):
                new_stage = str(body.get("stage", row["stage"])).strip().lower()
                if new_stage not in VALID_STAGES:
                    new_stage = row["stage"]
                new_status = str(body.get("status", row["status"])).strip().lower()
                if new_stage == "fine_ciclo" and "status" not in body:
                    new_status = "closed"
                conn.execute(
                    "UPDATE plantings SET stage=?, status=?, plants_count=?, notes=? WHERE id=?",
                    (new_stage, new_status, max(1, int(body.get("plants_count", row["plants_count"]))), str(body.get("notes", row["notes"])).strip(), pid),
                )
                conn.commit()
                if new_status != "active":
                    _sync_planting_deadline(ctx, pid, "", "", remove_only=True)
                return 200, {"ok": True, "planting": dict(conn.execute("SELECT * FROM plantings WHERE id=?", (pid,)).fetchone())}

        # CRUD /logs (+ cross-app bridges)
        if method == "GET" and sub == "/logs":
            limit = min(200, max(1, int((query.get("limit") or ["60"])[0] or 60)))
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT l.*, s.name AS space_name, c.name AS crop_name
                    FROM garden_logs l
                    LEFT JOIN plantings p ON p.id = l.planting_id
                    LEFT JOIN spaces s ON s.id = COALESCE(l.space_id, p.space_id)
                    LEFT JOIN crops c ON c.id = p.crop_id
                    ORDER BY l.log_date DESC, l.id DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            ]
            return 200, {"logs": rows}

        if method == "POST" and sub == "/logs":
            act = str(body.get("action_type") or "nota").strip().lower()
            if act not in VALID_ACTIONS:
                act = "nota"
            log_date = str(body.get("log_date") or mc.local_today_str())[:10]
            pl_id = int(body["planting_id"]) if body.get("planting_id") not in (None, "", 0, "0") else None
            sp_id = int(body["space_id"]) if body.get("space_id") not in (None, "", 0, "0") else None
            crop_name = str(body.get("crop_name") or "").strip()
            if pl_id and (not sp_id or not crop_name):
                pr = conn.execute(
                    "SELECT p.space_id, c.name FROM plantings p JOIN crops c ON c.id=p.crop_id WHERE p.id=?",
                    (pl_id,),
                ).fetchone()
                if pr:
                    sp_id = sp_id or pr["space_id"]
                    crop_name = crop_name or pr["name"]

            h_qty = float(body.get("harvest_qty") or 0)
            h_unit = str(body.get("harvest_unit") or "g").strip().lower()
            if h_unit not in ("g", "kg", "pz"):
                h_unit = "g"
            cost = float(body.get("cost_eur") or 0)
            notes = str(body.get("notes") or "").strip()
            cur = conn.execute(
                """
                INSERT INTO garden_logs(planting_id, space_id, log_date, action_type, harvest_qty, harvest_unit, cost_eur, notes, input_mode)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pl_id, sp_id, log_date, act, h_qty, h_unit, cost, notes, str(body.get("input_mode") or "manual")),
            )
            conn.commit()
            lid = cur.lastrowid

            bridges: dict[str, Any] = {}
            if act == "raccolto" and body.get("send_to_kitchen"):
                target_crop = crop_name or notes or "Raccolto orto"
                ctx["publish_event"]("harvest_logged", {"log_id": lid, "crop": target_crop, "qty": h_qty, "unit": h_unit, "date": log_date})
                bridges["kitchen"] = _bridge_harvest_to_kitchen(target_crop, h_qty, h_unit)
            if act == "spesa" and cost > 0 and body.get("send_to_budget"):
                ctx["publish_event"]("orto_expense", {"log_id": lid, "amount_eur": cost, "date": log_date, "notes": notes})
                bridges["budget"] = _bridge_expense_to_budget(lid, log_date, cost, notes)

            row = dict(conn.execute("SELECT * FROM garden_logs WHERE id=?", (lid,)).fetchone())
            return 201, {"ok": True, "log": row, "bridges": bridges}

        m_lg = re.match(r"^/logs/(\d+)$", sub)
        if method == "DELETE" and m_lg:
            conn.execute("DELETE FROM garden_logs WHERE id=?", (int(m_lg.group(1)),))
            conn.commit()
            return 200, {"ok": True}

        # GET /today
        if method == "GET" and sub == "/today":
            return 200, _compute_today(conn)

        # GET /analytics
        if method == "GET" and sub == "/analytics":
            yr = int((query.get("year") or [str(cur_year)])[0] or cur_year)
            return 200, _compute_analytics(conn, yr)

        # GET /export.csv
        if method == "GET" and sub == "/export.csv":
            rows = conn.execute(
                """
                SELECT l.id, l.log_date, l.action_type, s.name AS space_name, s.space_type,
                       c.name AS crop_name, c.family, l.harvest_qty, l.harvest_unit,
                       l.cost_eur, l.notes, l.input_mode
                FROM garden_logs l
                LEFT JOIN plantings p ON p.id = l.planting_id
                LEFT JOIN spaces s ON s.id = COALESCE(l.space_id, p.space_id)
                LEFT JOIN crops c ON c.id = p.crop_id
                ORDER BY l.log_date DESC, l.id DESC
                """
            ).fetchall()
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["id", "log_date", "action_type", "space_name", "space_type", "crop_name", "family", "harvest_qty", "harvest_unit", "harvest_kg", "cost_eur", "notes", "input_mode"])
            for r in rows:
                kg = round(_qty_to_kg(float(r["harvest_qty"] or 0), r["harvest_unit"]), 3) if r["action_type"] == "raccolto" else 0.0
                w.writerow([r["id"], r["log_date"], r["action_type"], r["space_name"] or "", r["space_type"] or "", r["crop_name"] or "", r["family"] or "", r["harvest_qty"], r["harvest_unit"], kg, r["cost_eur"], r["notes"], r["input_mode"]])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"orto_diario_{mc.local_today_str()}.csv",
            }

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
