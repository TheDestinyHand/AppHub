"""
Plugin autonomo `cucina_dispensa` — Ricettario, Dispensa, Stelline, Craving,
Macro/Kcal, Prezzi (stima_base + online + scontrino Vision + alert overpay) ed Eventi.
DB dedicato: `data/plugins/cucina_dispensa.db`.
"""

from __future__ import annotations

import base64
import csv
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import catalog_lifecycle
import morning_core as mc
import morning_llm
import morning_plugins

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("cucina_dispensa_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

VISION_TMP_DIR = morning_plugins.PLUGIN_DATA_DIR / "vision_tmp"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ingredients (
    id TEXT PRIMARY KEY,
    name_it TEXT NOT NULL UNIQUE,
    synonyms_json TEXT NOT NULL DEFAULT '[]',
    category TEXT NOT NULL DEFAULT 'dispensa',
    unit_default TEXT NOT NULL DEFAULT 'pz'
);

CREATE TABLE IF NOT EXISTS pantry_items (
    ingredient_id TEXT PRIMARY KEY,
    qty REAL NOT NULL DEFAULT 1,
    unit TEXT NOT NULL DEFAULT 'pz',
    status TEXT NOT NULL DEFAULT 'presente',
    expires_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    FOREIGN KEY(ingredient_id) REFERENCES ingredients(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS recipes (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    cuisine TEXT NOT NULL DEFAULT 'italiana',
    prep_min INTEGER NOT NULL DEFAULT 15,
    servings INTEGER NOT NULL DEFAULT 2,
    meal_type TEXT NOT NULL DEFAULT 'pranzo',
    tags_json TEXT NOT NULL DEFAULT '[]',
    steps_it TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    calories_est INTEGER DEFAULT NULL,
    source TEXT NOT NULL DEFAULT 'seed',
    rating INTEGER DEFAULT NULL,
    times_cooked INTEGER NOT NULL DEFAULT 0,
    kcal_per_serving REAL DEFAULT NULL,
    protein_g REAL DEFAULT NULL,
    carbs_g REAL DEFAULT NULL,
    fat_g REAL DEFAULT NULL,
    macros_source TEXT NOT NULL DEFAULT 'stima_base'
);

CREATE TABLE IF NOT EXISTS recipe_ingredients (
    recipe_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    qty REAL NOT NULL DEFAULT 1,
    unit TEXT NOT NULL DEFAULT 'pz',
    optional INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (recipe_id, ingredient_id),
    FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE,
    FOREIGN KEY(ingredient_id) REFERENCES ingredients(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cooking_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cooked_date TEXT NOT NULL,
    recipe_id TEXT NOT NULL,
    servings_made INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vision_scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_date TEXT NOT NULL,
    image_path TEXT NOT NULL DEFAULT '',
    model_used TEXT NOT NULL DEFAULT '',
    raw_detected_json TEXT NOT NULL DEFAULT '[]',
    confirmed_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shopping_list (
    ingredient_id TEXT PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    checked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingredient_prices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingredient_id TEXT NOT NULL,
    store_name TEXT NOT NULL DEFAULT '',
    price_eur REAL NOT NULL,
    pack_qty REAL NOT NULL DEFAULT 1,
    unit TEXT NOT NULL DEFAULT 'kg',
    price_per_base_unit REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'stima_base',
    confidence TEXT NOT NULL DEFAULT 'media',
    captured_at TEXT NOT NULL,
    FOREIGN KEY(ingredient_id) REFERENCES ingredients(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_name TEXT NOT NULL DEFAULT '',
    purchased_at TEXT NOT NULL,
    total_eur REAL NOT NULL DEFAULT 0,
    raw_ocr_json TEXT NOT NULL DEFAULT '{}',
    items_json TEXT NOT NULL DEFAULT '[]',
    overpay_summary_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_refresh_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ran_at TEXT NOT NULL,
    status TEXT NOT NULL,
    updated_count INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL DEFAULT '',
    theme TEXT NOT NULL DEFAULT '',
    guests INTEGER NOT NULL DEFAULT 4,
    budget_per_guest_eur REAL NOT NULL DEFAULT 15.0,
    notes TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    course_order INTEGER NOT NULL DEFAULT 1,
    course_type TEXT NOT NULL DEFAULT 'primo',
    recipe_id TEXT DEFAULT NULL,
    custom_title TEXT NOT NULL DEFAULT '',
    servings INTEGER NOT NULL DEFAULT 4,
    prep_offset_min INTEGER NOT NULL DEFAULT 30,
    FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE
);
"""

_SOURCE_PRIORITY = {"scontrino": 4, "manuale": 3, "online": 2, "stima_base": 1}
_SOURCE_BADGE = {"scontrino": "scontrino", "manuale": "manuale", "online": "online", "stima_base": "stimato"}


def _unit_to_grams_and_base(ing_id: str, qty: float, unit: str) -> tuple[float, float, str]:
    """Converte (qty, unit) in (grammi_o_ml, qty_in_base_unit, base_unit)."""
    meta = getattr(seed_data, "INGREDIENT_META", {}).get(ing_id)
    base_unit = meta[1] if meta else "kg"
    unit_wt = float(meta[6]) if meta else 50.0
    u = (unit or "g").strip().lower()

    if u in {"g", "gr", "grammi"}:
        grams = float(qty)
    elif u in {"kg"}:
        grams = float(qty) * 1000.0
    elif u in {"ml"}:
        grams = float(qty)
    elif u in {"l", "lt", "litri"}:
        grams = float(qty) * 1000.0
    elif u == "qb":
        grams = max(2.0, unit_wt)
    elif u in {"cucchiai", "cucchiaio"}:
        grams = float(qty) * (unit_wt if unit_wt > 1 else 12.0)
    elif u in {"cucchiaini", "cucchiaino"}:
        grams = float(qty) * (unit_wt if unit_wt > 1 else 5.0)
    else:
        grams = float(qty) * (unit_wt if unit_wt > 1 else 60.0)

    if base_unit == "pz":
        if u in {"pz", "scatolette", "bustine", "fogli", "fette"}:
            qty_base = float(qty)
        else:
            qty_base = grams / max(1.0, unit_wt)
    else:
        qty_base = grams / 1000.0
    return grams, qty_base, base_unit


def _compute_recipe_macros(ings: list[tuple[str, float, str, int]], servings: int) -> tuple[float, float, float, float]:
    meta_map = getattr(seed_data, "INGREDIENT_META", {})
    tot_k = tot_p = tot_c = tot_f = 0.0
    for ing_id, qty, unit, _opt in ings:
        meta = meta_map.get(ing_id)
        if not meta:
            continue
        grams, _, _ = _unit_to_grams_and_base(ing_id, float(qty), unit)
        factor = grams / 100.0
        tot_k += meta[2] * factor
        tot_p += meta[3] * factor
        tot_c += meta[4] * factor
        tot_f += meta[5] * factor
    sv = max(1, int(servings or 1))
    return (
        round(tot_k / sv, 0),
        round(tot_p / sv, 1),
        round(tot_c / sv, 1),
        round(tot_f / sv, 1),
    )


def _ensure_step_timings(steps_it: str, prep_min: int) -> str:
    """Garantisce che ogni ricetta seed abbia almeno 2 tempi espliciti realistici negli step per i timer di Cook Mode."""
    lines = [l.strip() for l in str(steps_it or "").split("\n") if l.strip()]
    if not lines:
        return steps_it
    time_re = re.compile(r"\b\d+(?:\s*[-–]\s*\d+)?\s*(?:min|minuti|minuto|sec|secondi|ora|ore)\b", re.IGNORECASE)
    found = sum(1 for l in lines if time_re.search(l))
    if found >= 2:
        return "\n".join(lines)

    p = max(5, int(prep_min or 15))
    # Aggiunge tempi realistici e coerenti ai passaggi che ne sono privi
    for idx, l in enumerate(lines):
        if found >= 2:
            break
        if time_re.search(l):
            continue
        low = l.lower()
        if any(k in low for k in ("pasta", "riso", "noodles", "gnocchi", "lessa", "bollore", "vapore")):
            dur = f"{max(3, min(12, p // 2))} min"
        elif any(k in low for k in ("soffrigg", "rosol", "salta", "padella", "tosta", "grigli")):
            dur = f"{max(2, min(6, p // 3))} min"
        elif any(k in low for k in ("mantec", "mescol", "ripos", "servi", "copri", "filare")):
            dur = "2 min"
        else:
            dur = f"{max(2, min(8, p // 3))} min"
        lines[idx] = l.rstrip(".") + f" ({dur})."
        found += 1
    return "\n".join(lines)


def _init_and_seed(conn) -> None:
    conn.executescript(SCHEMA_SQL)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(recipes)").fetchall()}
    migrations = [
        ("cuisine", "ALTER TABLE recipes ADD COLUMN cuisine TEXT NOT NULL DEFAULT 'italiana'"),
        ("rating", "ALTER TABLE recipes ADD COLUMN rating INTEGER DEFAULT NULL"),
        ("times_cooked", "ALTER TABLE recipes ADD COLUMN times_cooked INTEGER NOT NULL DEFAULT 0"),
        ("kcal_per_serving", "ALTER TABLE recipes ADD COLUMN kcal_per_serving REAL DEFAULT NULL"),
        ("protein_g", "ALTER TABLE recipes ADD COLUMN protein_g REAL DEFAULT NULL"),
        ("carbs_g", "ALTER TABLE recipes ADD COLUMN carbs_g REAL DEFAULT NULL"),
        ("fat_g", "ALTER TABLE recipes ADD COLUMN fat_g REAL DEFAULT NULL"),
        ("macros_source", "ALTER TABLE recipes ADD COLUMN macros_source TEXT NOT NULL DEFAULT 'stima_base'"),
    ]
    for col, sql in migrations:
        if col not in cols:
            conn.execute(sql)
    catalog_lifecycle.ensure_lifecycle_tables(conn)
    catalog_lifecycle.ensure_column(conn, "recipes", "description_it", "TEXT DEFAULT ''")
    catalog_lifecycle.ensure_column(conn, "recipes", "synopsis_lang", "TEXT DEFAULT 'it'")
    catalog_lifecycle.ensure_column(conn, "recipes", "is_auto_fresh", "INTEGER DEFAULT 0")
    catalog_lifecycle.ensure_column(conn, "recipes", "added_at", "TEXT DEFAULT ''")
    catalog_lifecycle.ensure_column(conn, "recipes", "external_id", "TEXT DEFAULT ''")

    for iid, name, syns, cat, unit in seed_data.INGREDIENTS:
        conn.execute(
            "INSERT OR IGNORE INTO ingredients(id, name_it, synonyms_json, category, unit_default) VALUES (?, ?, ?, ?, ?)",
            (iid, name, json.dumps(syns, ensure_ascii=False), cat, unit),
        )

    # Seed idempotente prezzi stima_base
    now = mc.utc_now_iso()
    existing_base = {
        r["ingredient_id"]
        for r in conn.execute("SELECT ingredient_id FROM ingredient_prices WHERE source='stima_base'").fetchall()
    }
    for iid, meta in getattr(seed_data, "INGREDIENT_META", {}).items():
        if iid not in existing_base:
            price_u, base_u = float(meta[0]), str(meta[1])
            conn.execute(
                """
                INSERT INTO ingredient_prices(ingredient_id, store_name, price_eur, pack_qty, unit, price_per_base_unit, source, confidence, captured_at)
                VALUES (?, 'Listino medio IT', ?, 1, ?, ?, 'stima_base', 'media', ?)
                """,
                (iid, price_u, base_u, price_u, now),
            )

    # Seed idempotente ricette (preserva rating, times_cooked e ricette user/llm)
    for r in seed_data.RECIPES:
        rid, title, cuisine, pmin, serv, mtype, tags, kcal, raw_steps, ings = r
        steps = _ensure_step_timings(raw_steps, pmin)
        k_s, p_s, c_s, f_s = _compute_recipe_macros(ings, serv)
        if k_s <= 0 and kcal:
            k_s = float(kcal)
        exists = conn.execute("SELECT source, macros_source FROM recipes WHERE id=?", (rid,)).fetchone()
        if not exists and catalog_lifecycle.is_dismissed(conn, catalog_lifecycle.normalize_item_key(title, "ricetta")):
            continue
        if not exists:
            conn.execute(
                """
                INSERT INTO recipes(
                    id, title, cuisine, prep_min, servings, meal_type, tags_json, steps_it,
                    calories_est, source, kcal_per_serving, protein_g, carbs_g, fat_g, macros_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'seed', ?, ?, ?, ?, 'stima_base')
                """,
                (rid, title, cuisine, pmin, serv, mtype, json.dumps(tags, ensure_ascii=False), steps, int(k_s), k_s, p_s, c_s, f_s),
            )
            for ing_id, qty, unit, opt in ings:
                conn.execute(
                    "INSERT OR IGNORE INTO recipe_ingredients(recipe_id, ingredient_id, qty, unit, optional) VALUES (?, ?, ?, ?, ?)",
                    (rid, ing_id, float(qty), unit, int(opt)),
                )
        elif exists["source"] == "seed":
            conn.execute(
                """
                UPDATE recipes
                SET title=?, cuisine=?, prep_min=?, servings=?, meal_type=?, tags_json=?, steps_it=?, calories_est=?
                WHERE id=? AND source='seed'
                """,
                (title, cuisine, pmin, serv, mtype, json.dumps(tags, ensure_ascii=False), steps, int(k_s), rid),
            )
            if exists["macros_source"] != "manuale":
                conn.execute(
                    "UPDATE recipes SET kcal_per_serving=?, protein_g=?, carbs_g=?, fat_g=?, macros_source='stima_base' WHERE id=?",
                    (k_s, p_s, c_s, f_s, rid),
                )
            conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
            for ing_id, qty, unit, opt in ings:
                conn.execute(
                    "INSERT OR IGNORE INTO recipe_ingredients(recipe_id, ingredient_id, qty, unit, optional) VALUES (?, ?, ?, ?, ?)",
                    (rid, ing_id, float(qty), unit, int(opt)),
                )

    # Caricamento idempotente catalog_extra.json (98+ ricette aggiuntive)
    extra_rec_path = _HERE / "catalog_extra.json"
    if extra_rec_path.is_file():
        try:
            extra_recs = json.loads(extra_rec_path.read_text(encoding="utf-8"))
        except Exception:
            extra_recs = []
        for er in extra_recs:
            rid = str(er.get("id") or "").strip()
            title = str(er.get("title") or "").strip()
            if not rid or not title:
                continue
            exists = conn.execute("SELECT id, source, description_it FROM recipes WHERE id=? OR lower(title)=?", (rid, title.lower())).fetchone()
            desc = str(er.get("description_it") or "").strip()
            if exists:
                if not str(exists["description_it"] or "").strip() and desc:
                    conn.execute("UPDATE recipes SET description_it=?, synopsis_lang='it' WHERE id=?", (desc, exists["id"]))
                continue
            if catalog_lifecycle.is_dismissed(conn, catalog_lifecycle.normalize_item_key(title, "ricetta")):
                continue
            cuisine = str(er.get("cuisine") or "italiana").strip().lower()
            pmin = int(er.get("prep_min") or 20)
            serv = int(er.get("servings") or 2)
            mtype = str(er.get("meal_type") or "cena").strip().lower()
            tags = list(er.get("tags") or [])
            role = str(er.get("course_role") or "").strip().lower()
            if role and role not in tags:
                tags.append(role)
            steps = _ensure_step_timings(str(er.get("steps_it") or ""), pmin)
            raw_ings = er.get("ingredients") or []
            norm_ings = []
            for ri in raw_ings:
                if len(ri) < 3:
                    continue
                iid = _normalize_ingredient(conn, str(ri[0]), unit=str(ri[2]))
                norm_ings.append((iid, float(ri[1]), str(ri[2]), 0))
            k_s, p_s, c_s, f_s = _compute_recipe_macros(norm_ings, serv)
            if k_s <= 0 and er.get("kcal"):
                k_s = float(er["kcal"])
            conn.execute(
                """
                INSERT INTO recipes(
                    id, title, cuisine, prep_min, servings, meal_type, tags_json, steps_it,
                    calories_est, source, kcal_per_serving, protein_g, carbs_g, fat_g, macros_source,
                    description_it, synopsis_lang, is_auto_fresh, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'catalog_seed', ?, ?, ?, ?, 'stima_base', ?, 'it', 0, ?)
                """,
                (rid, title, cuisine, pmin, serv, mtype, json.dumps(tags, ensure_ascii=False), steps, int(k_s), k_s, p_s, c_s, f_s, desc, now),
            )
            for iid, qty, unit, opt in norm_ings:
                conn.execute(
                    "INSERT OR IGNORE INTO recipe_ingredients(recipe_id, ingredient_id, qty, unit, optional) VALUES (?, ?, ?, ?, ?)",
                    (rid, iid, qty, unit, opt),
                )

    # Backfill tempi e macro su eventuali ricette seed preesistenti
    for r in conn.execute("SELECT id, servings, prep_min, steps_it, protein_g, source FROM recipes").fetchall():
        if r["source"] == "seed":
            fixed_steps = _ensure_step_timings(r["steps_it"], int(r["prep_min"] or 15))
            if fixed_steps != r["steps_it"]:
                conn.execute("UPDATE recipes SET steps_it=? WHERE id=? AND source='seed'", (fixed_steps, r["id"]))
        if r["protein_g"] is None:
            ri = conn.execute("SELECT ingredient_id, qty, unit, optional FROM recipe_ingredients WHERE recipe_id=?", (r["id"],)).fetchall()
            if ri:
                k_s, p_s, c_s, f_s = _compute_recipe_macros([(x["ingredient_id"], x["qty"], x["unit"], x["optional"]) for x in ri], int(r["servings"] or 1))
                if k_s > 0:
                    conn.execute(
                        "UPDATE recipes SET kcal_per_serving=?, protein_g=?, carbs_g=?, fat_g=?, calories_est=? WHERE id=?",
                        (k_s, p_s, c_s, f_s, int(k_s), r["id"]),
                    )
    conn.commit()


def _best_price_map(conn) -> dict[str, dict[str, Any]]:
    """Per ogni ingredient_id restituisce il miglior record prezzo (priorità: scontrino > manuale > online > stima_base, più recente)."""
    rows = conn.execute(
        "SELECT ingredient_id, store_name, price_per_base_unit, unit, source, captured_at FROM ingredient_prices ORDER BY captured_at DESC, id DESC"
    ).fetchall()
    best: dict[str, dict[str, Any]] = {}
    for r in rows:
        iid = r["ingredient_id"]
        prio = _SOURCE_PRIORITY.get(r["source"], 0)
        cur = best.get(iid)
        if not cur or prio > cur["_prio"]:
            best[iid] = {
                "price_per_base_unit": float(r["price_per_base_unit"]),
                "unit": r["unit"],
                "source": r["source"],
                "store_name": r["store_name"],
                "captured_at": r["captured_at"],
                "_prio": prio,
            }
    return best


def _recipe_cost_per_serving(req_rows, servings: int, price_map: dict[str, dict[str, Any]]) -> tuple[float, str]:
    total = 0.0
    best_src = "stima_base"
    best_prio = 0
    for x in req_rows:
        iid = x["ingredient_id"]
        pinfo = price_map.get(iid)
        if not pinfo:
            continue
        _, qty_base, _ = _unit_to_grams_and_base(iid, float(x["qty"]), x["unit"])
        total += qty_base * pinfo["price_per_base_unit"]
        pr = _SOURCE_PRIORITY.get(pinfo["source"], 1)
        if pr > best_prio:
            best_prio = pr
            best_src = pinfo["source"]
    sv = max(1, int(servings or 1))
    return round(total / sv, 2), _SOURCE_BADGE.get(best_src, "stimato")


def _normalize_ingredient(conn, raw_name: str, category: str = "dispensa", unit: str = "pz") -> str:
    clean = (raw_name or "").strip().lower()
    if not clean:
        raise ValueError("Nome ingrediente vuoto")
    rows = conn.execute("SELECT id, name_it, synonyms_json FROM ingredients").fetchall()
    for r in rows:
        if r["id"] == clean or r["name_it"].lower() == clean:
            return r["id"]
        syns = [str(s).lower() for s in json.loads(r["synonyms_json"] or "[]")]
        if clean in syns:
            return r["id"]
    # Match parziale dolce per scontrini (es. "petto di pollo fileni" -> "pollo")
    for r in rows:
        nm = r["name_it"].lower()
        if len(nm) >= 4 and nm in clean:
            return r["id"]
        for s in json.loads(r["synonyms_json"] or "[]"):
            sl = str(s).lower()
            if len(sl) >= 4 and sl in clean:
                return r["id"]
    new_id = mc.slugify(clean, 36).replace("-", "_")
    conn.execute(
        "INSERT OR IGNORE INTO ingredients(id, name_it, synonyms_json, category, unit_default) VALUES (?, ?, '[]', ?, ?)",
        (new_id, raw_name.strip().capitalize(), category, unit),
    )
    return new_id


def _purge_old_vision_files() -> None:
    if not VISION_TMP_DIR.exists():
        return
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    for f in VISION_TMP_DIR.glob("*"):
        try:
            if f.is_file() and datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc) < cutoff:
                f.unlink(missing_ok=True)
        except OSError:
            pass


def _compute_matches(
    conn,
    max_min: int | None = None,
    meal_type: str | None = None,
    cuisine: str | None = None,
    q: str = "",
    min_rating: int | None = None,
) -> dict[str, Any]:
    pantry_rows = conn.execute(
        "SELECT ingredient_id, status FROM pantry_items WHERE status IN ('presente', 'in_esaurimento')"
    ).fetchall()
    present_ids = {r["ingredient_id"] for r in pantry_rows}
    ing_names = {r["id"]: r["name_it"] for r in conn.execute("SELECT id, name_it FROM ingredients").fetchall()}
    price_map = _best_price_map(conn)

    recipes = conn.execute("SELECT * FROM recipes ORDER BY prep_min ASC, title ASC").fetchall()
    ready: list[dict[str, Any]] = []
    almost: list[dict[str, Any]] = []
    all_list: list[dict[str, Any]] = []
    q_low = q.strip().lower()
    c_low = (cuisine or "").strip().lower()
    oriental_set = {"giapponese", "cinese", "coreana", "thai_viet"}

    for r in recipes:
        rc = (r["cuisine"] or "italiana").lower()
        rating = r["rating"]
        if min_rating and (rating is None or int(rating) < min_rating):
            continue
        if max_min and int(r["prep_min"]) > max_min:
            continue
        if meal_type and meal_type != "tutti" and r["meal_type"] != meal_type:
            continue
        if c_low and c_low != "tutte":
            if c_low == "orientale":
                if rc not in oriental_set:
                    continue
            elif rc != c_low:
                continue

        req_rows = conn.execute(
            "SELECT ingredient_id, qty, unit, optional FROM recipe_ingredients WHERE recipe_id=?",
            (r["id"],),
        ).fetchall()
        ing_objs = [
            {
                "id": x["ingredient_id"],
                "name": ing_names.get(x["ingredient_id"], x["ingredient_id"]),
                "qty": x["qty"],
                "unit": x["unit"],
                "optional": bool(x["optional"]),
                "have": x["ingredient_id"] in present_ids,
            }
            for x in req_rows
        ]
        if q_low:
            hay = " ".join([r["title"], r["tags_json"] or "", rc] + [i["name"] for i in ing_objs]).lower()
            if q_low not in hay:
                continue

        required = [x for x in req_rows if not x["optional"]]
        missing_req = [
            {"id": x["ingredient_id"], "name": ing_names.get(x["ingredient_id"], x["ingredient_id"])}
            for x in required
            if x["ingredient_id"] not in present_ids
        ]
        cost_srv, price_src = _recipe_cost_per_serving(req_rows, int(r["servings"] or 1), price_map)
        kcal_srv = r["kcal_per_serving"] if r["kcal_per_serving"] is not None else r["calories_est"]
        item = {
            "id": r["id"],
            "title": r["title"],
            "cuisine": rc,
            "prep_min": r["prep_min"],
            "servings": r["servings"],
            "meal_type": r["meal_type"],
            "tags": json.loads(r["tags_json"] or "[]"),
            "steps_it": r["steps_it"],
            "calories_est": int(kcal_srv) if kcal_srv else None,
            "kcal_per_serving": round(float(kcal_srv), 0) if kcal_srv else None,
            "protein_g": r["protein_g"],
            "carbs_g": r["carbs_g"],
            "fat_g": r["fat_g"],
            "macros_source": r["macros_source"] or "stima_base",
            "cost_per_serving": cost_srv,
            "price_source": price_src,
            "rating": rating,
            "times_cooked": int(r["times_cooked"] or 0),
            "source": r["source"],
            "ingredients": ing_objs,
            "missing_required": missing_req,
            "missing_count": len(missing_req),
        }
        all_list.append(item)
        if len(missing_req) == 0 and len(required) > 0:
            ready.append(item)
        elif 1 <= len(missing_req) <= 2:
            almost.append(item)

    def _rank_key(x):
        rt = x.get("rating")
        tier = 0 if (rt is not None and rt >= 4) else (2 if (rt is not None and rt <= 2) else 1)
        return (tier, -(rt or 0), x["missing_count"], x["prep_min"])

    ready.sort(key=_rank_key)
    almost.sort(key=_rank_key)
    all_list.sort(key=lambda x: (0 if (x.get("rating") or 0) >= 4 else (2 if (x.get("rating") is not None and x["rating"] <= 2) else 1), -(x.get("rating") or 0), x["prep_min"], x["title"]))
    fastest = sorted(all_list, key=lambda x: (x["prep_min"], x["missing_count"]))[:8]
    return {
        "ready": ready,
        "almost": almost,
        "all": all_list,
        "fastest": fastest,
        "pantry_count": len(present_ids),
        "total_recipes": len(all_list),
    }


def _call_vision_llama_cpp(vcfg: dict[str, Any], image_b64: str, prompt_text: str, max_tokens: int = 700) -> Any:
    exe = str(vcfg.get("executable") or "").strip()
    if not exe or not Path(exe).is_file():
        raise RuntimeError(f"llama.exe non trovato: {exe}")

    base_url = str(vcfg.get("base_url") or "http://127.0.0.1:8081").rstrip("/")
    port = base_url.rsplit(":", 1)[-1]
    hf_repo = str(vcfg.get("hf_repo") or "").strip()
    model_path = str(vcfg.get("model_path") or "").strip()
    mmproj_path = str(vcfg.get("mmproj_path") or "").strip()

    cmd = [
        exe, "serve-child",
        "--host", "127.0.0.1",
        "--port", str(port),
        "--log-colors", "off",
        "--ctx-size", str(int(vcfg.get("ctx_size") or 4096)),
        "--flash-attn", "on",
        "--threads", str(int(vcfg.get("threads") or 6)),
        "--parallel", "1",
    ]
    if hf_repo:
        cmd.extend(["--hf-repo", hf_repo, "--mmproj-auto", "--mmproj-offload"])
    else:
        cmd.extend(["-m", model_path])
        if mmproj_path:
            cmd.extend(["--mmproj", mmproj_path, "--mmproj-offload"])

    log_path = mc.resolve_path("logs/vision_llama.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    win_no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    proc = None
    owns_proc = False
    log_fh = None
    try:
        if not (morning_llm._is_url_alive(f"{base_url}/health") or morning_llm._is_url_alive(f"{base_url}/v1/models")):
            log_fh = log_path.open("a", encoding="utf-8")
            proc = subprocess.Popen(
                cmd,
                cwd=str(vcfg.get("cwd") or Path(exe).parent),
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                creationflags=win_no_win,
            )
            owns_proc = True
            deadline = time.monotonic() + float(vcfg.get("startup_timeout_sec", 120))
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"llama.exe vision terminato prematuramente (exit={proc.returncode})")
                if morning_llm._is_url_alive(f"{base_url}/health") or morning_llm._is_url_alive(f"{base_url}/v1/models"):
                    ready = True
                    break
                time.sleep(1.0)
            if not ready:
                raise RuntimeError("Timeout avvio llama.exe vision")

        payload = {
            "model": hf_repo or Path(model_path).name,
            "temperature": 0.1,
            "max_tokens": max_tokens,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_text},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                    ],
                }
            ],
        }
        req = urllib.request.Request(
            f"{base_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=float(vcfg.get("timeout_sec", 120))) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        choices = data.get("choices") or []
        txt = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
        return morning_llm.extract_json_object(txt)
    finally:
        if owns_proc and proc is not None:
            morning_llm._kill_own_pid(proc)
        if log_fh is not None:
            try:
                log_fh.close()
            except Exception:
                pass


def _run_vision_generic(conn, cfg: dict[str, Any], image_b64: str, prompt_text: str, owner: str) -> tuple[int, dict[str, Any]]:
    _purge_old_vision_files()
    import morning_vision
    st_code, res = morning_vision.run_vision_prompt(
        cfg,
        image_b64,
        prompt_text,
        owner=owner,
        max_tokens=700,
        temperature=0.15,
    )
    if not res.get("ok"):
        return st_code, res
    v_model = str(res.get("model_used") or "")
    parsed = res.get("parsed")
    cur = conn.execute(
        "INSERT INTO vision_scans(scan_date, image_path, model_used, raw_detected_json, created_at) VALUES (?, '', ?, ?, ?)",
        (mc.local_today_str(), v_model, json.dumps(parsed, ensure_ascii=False), mc.utc_now_iso()),
    )
    conn.commit()
    return 200, {
        "ok": True,
        "scan_id": cur.lastrowid,
        "model_used": v_model,
        "parsed": parsed,
        "duration_sec": res.get("duration_sec"),
        "boot_sec": res.get("boot_sec"),
        "infer_sec": res.get("infer_sec"),
        "ram_gb": res.get("ram_gb"),
    }


def _handle_craving(conn, cfg: dict[str, Any], text: str) -> dict[str, Any]:
    q = (text or "").strip().lower()
    m = _compute_matches(conn)
    all_recs = m["all"]
    tokens = [t for t in re.findall(r"[a-zàèéìòù0-9]+", q) if len(t) >= 3]

    # Mapping rapido parole chiave -> boost cucina/tag/tempo
    want_fast = any(w in q for w in ("veloce", "rapido", "rapida", "subito", "poco sbattimento", "10 min", "15 min"))
    want_oriental = any(w in q for w in ("orientale", "asiatico", "giapponese", "cinese", "coreano", "thai", "vietnam", "soia", "ramen", "udon", "curry"))
    want_spicy = any(w in q for w in ("piccante", "spicy", "peperoncino", "gochujang"))
    want_warm = any(w in q for w in ("caldo", "calda", "cremoso", "cremosa", "comfort", "zuppa", "brodo", "inverno"))
    want_fresh = any(w in q for w in ("fresco", "fresca", "freddo", "leggero", "leggera", "estivo", "insalata"))
    want_sweet = any(w in q for w in ("dolce", "colazione", "merenda", "torta", "snack"))

    scored = []
    for r in all_recs:
        if r.get("rating") is not None and int(r["rating"]) <= 2:
            continue  # Escludi ricette 1-2 stelle
        score = 0.0
        hay = " ".join([r["title"], r["cuisine"], r["meal_type"], " ".join(r.get("tags") or []), " ".join(i["name"] for i in r.get("ingredients") or [])]).lower()
        for tok in tokens:
            if tok in hay:
                score += 2.5
        if want_fast and r["prep_min"] <= 20:
            score += 3.0
        if want_oriental and r["cuisine"] in {"giapponese", "cinese", "coreana", "thai_viet"}:
            score += 4.0
        if want_spicy and ("piccante" in hay or "peperoncino" in hay or "gochujang" in hay):
            score += 3.5
        if want_warm and any(k in hay for k in ("comfort", "cremosa", "zuppa", "ramen", "risotto", "brodo", "curry")):
            score += 3.0
        if want_fresh and any(k in hay for k in ("fresca", "zero-fuochi", "leggera", "insalata", "cetriolo")):
            score += 3.0
        if want_sweet and (r["meal_type"] in {"colazione", "snack"} or "dolce" in hay):
            score += 3.0
        if r.get("rating") is not None and int(r["rating"]) >= 4:
            score += 2.5
        if r["missing_count"] == 0:
            score += 1.5
        if score > 0:
            scored.append((score, r))

    scored.sort(key=lambda x: (-x[0], x[1]["missing_count"], x[1]["prep_min"]))
    from_book = [r for _, r in scored[:6]]

    # Proposte nuove via LLM locale (solo dispensa confermata + top/flop stelline)
    pantry_names = [
        r["name_it"]
        for r in conn.execute(
            "SELECT i.name_it FROM pantry_items p JOIN ingredients i ON i.id=p.ingredient_id WHERE p.status IN ('presente','in_esaurimento')"
        ).fetchall()
    ]
    top_rated = [r["title"] for r in all_recs if (r.get("rating") or 0) >= 4][:6]
    low_rated = [r["title"] for r in all_recs if r.get("rating") is not None and r["rating"] <= 2][:6]

    new_proposals: list[dict[str, Any]] = []
    llm_used = False
    try:
        with mc.ModelSemaphore(cfg, owner="cucina_craving", profile="fast", timeout_sec=5.0):
            core_conn = mc.connect_db(cfg)
            try:
                llm = morning_llm.LLMRunner(cfg, core_conn, dry_run=False)
                out = llm.chat(
                    profile="fast",
                    system=(
                        "Sei uno chef pragmatico. Proponi 2 ricette NUOVE in italiano in base alla voglia dell'utente. "
                        "Usa preferibilmente gli ingredienti in dispensa e tieni conto dei gusti (top/flop). "
                        "Rispondi SOLO JSON array valido: "
                        "[{\"title\":\"...\",\"cuisine\":\"italiana|giapponese|cinese|coreana|thai_viet|altro\",\"prep_min\":20,\"servings\":2,\"meal_type\":\"pranzo|cena|snack|colazione\",\"steps_it\":\"1. ...\\n2. ...\",\"ingredients\":[\"...\"]}]"
                    ),
                    prompt=(
                        f"Voglia: {text}\n"
                        f"Dispensa confermata: {', '.join(pantry_names) or 'vuota'}\n"
                        f"Piatti preferiti (4-5 stelle): {', '.join(top_rated) or 'nessuno'}\n"
                        f"Piatti da evitare (1-2 stelle): {', '.join(low_rated) or 'nessuno'}"
                    ),
                    task="cucina_craving",
                    max_tokens=650,
                )
                llm.close()
            finally:
                core_conn.close()
            parsed = morning_llm.extract_json_object(out or "")
            if isinstance(parsed, list):
                new_proposals = parsed[:3]
                llm_used = True
    except Exception:
        pass

    return {
        "ok": True,
        "query": text,
        "from_book": from_book,
        "new_proposals": new_proposals,
        "llm_used": llm_used,
    }


def _confirm_receipt(conn, cfg: dict[str, Any], body: dict[str, Any], publish_event) -> dict[str, Any]:
    scan_id = body.get("scan_id")
    store_name = str(body.get("store_name") or "Supermercato").strip()
    purchased_at = str(body.get("purchased_at") or mc.local_today_str()).strip()
    items = body.get("items") or []
    now = mc.utc_now_iso()

    pricing_cfg = ((cfg.get("cucina") or {}).get("pricing") or {})
    threshold_pct = float(pricing_cfg.get("overpay_threshold_pct", 15))

    # Calcola prezzi di riferimento PRIMA di inserire il nuovo scontrino
    ref_online = {}
    for r in conn.execute(
        "SELECT ingredient_id, MIN(price_per_base_unit) AS min_p FROM ingredient_prices WHERE source='online' GROUP BY ingredient_id"
    ).fetchall():
        ref_online[r["ingredient_id"]] = float(r["min_p"])

    ref_hist = {}
    for r in conn.execute(
        "SELECT ingredient_id, AVG(price_per_base_unit) AS avg_p FROM ingredient_prices WHERE source='scontrino' GROUP BY ingredient_id"
    ).fetchall():
        ref_hist[r["ingredient_id"]] = float(r["avg_p"])

    ref_base = {}
    for r in conn.execute(
        "SELECT ingredient_id, price_per_base_unit FROM ingredient_prices WHERE source='stima_base'"
    ).fetchall():
        ref_base[r["ingredient_id"]] = float(r["price_per_base_unit"])

    confirmed_items = []
    overpay_alerts = []
    total_calc = 0.0

    for it in items:
        raw_nm = str(it.get("matched_ingredient_guess") or it.get("raw_name") or it.get("name") or "").strip()
        if not raw_nm:
            continue
        qty = max(0.01, float(it.get("qty") or 1))
        unit = str(it.get("unit") or "pz").strip()
        price_paid = max(0.0, float(it.get("price_paid_eur") or 0))
        total_calc += price_paid

        iid = _normalize_ingredient(conn, raw_nm)
        _, qty_base, base_unit = _unit_to_grams_and_base(iid, qty, unit)
        price_per_base = round(price_paid / max(0.001, qty_base), 2) if price_paid > 0 else 0.0

        # 1. Aggiorna dispensa
        conn.execute(
            """
            INSERT INTO pantry_items(ingredient_id, qty, unit, status, updated_at, source)
            VALUES (?, ?, ?, 'presente', ?, 'vision')
            ON CONFLICT(ingredient_id) DO UPDATE SET status='presente', updated_at=excluded.updated_at, source='vision'
            """,
            (iid, qty, unit, now),
        )
        conn.execute("DELETE FROM shopping_list WHERE ingredient_id=?", (iid,))

        # 2. Confronto overpay
        ref_price = None
        ref_source = ""
        if iid in ref_online:
            ref_price, ref_source = ref_online[iid], "online"
        elif iid in ref_hist:
            ref_price, ref_source = ref_hist[iid], "media scontrini"
        elif iid in ref_base:
            ref_price, ref_source = ref_base[iid], "listino base"

        overpay_pct = None
        is_overpay = False
        if ref_price and ref_price > 0 and price_per_base > 0:
            overpay_pct = round(((price_per_base - ref_price) / ref_price) * 100.0, 1)
            if overpay_pct >= threshold_pct:
                is_overpay = True
                overpay_alerts.append({
                    "ingredient_id": iid,
                    "name": raw_nm,
                    "paid_per_base": price_per_base,
                    "ref_per_base": round(ref_price, 2),
                    "base_unit": base_unit,
                    "ref_source": ref_source,
                    "overpay_pct": overpay_pct,
                })

        # 3. Salva nuovo prezzo da scontrino
        if price_per_base > 0:
            conn.execute(
                """
                INSERT INTO ingredient_prices(ingredient_id, store_name, price_eur, pack_qty, unit, price_per_base_unit, source, confidence, captured_at)
                VALUES (?, ?, ?, ?, ?, ?, 'scontrino', 'alta', ?)
                """,
                (iid, store_name, price_paid, qty, base_unit, price_per_base, now),
            )

        confirmed_items.append({
            "ingredient_id": iid,
            "raw_name": str(it.get("raw_name") or raw_nm),
            "qty": qty,
            "unit": unit,
            "price_paid_eur": price_paid,
            "price_per_base_unit": price_per_base,
            "base_unit": base_unit,
            "overpay_pct": overpay_pct,
            "is_overpay": is_overpay,
        })

    total_eur = float(body.get("total_eur") or round(total_calc, 2))
    cur = conn.execute(
        """
        INSERT INTO receipts(store_name, purchased_at, total_eur, raw_ocr_json, items_json, overpay_summary_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            store_name, purchased_at, total_eur,
            json.dumps(body.get("raw_ocr") or {}, ensure_ascii=False),
            json.dumps(confirmed_items, ensure_ascii=False),
            json.dumps(overpay_alerts, ensure_ascii=False),
            now,
        ),
    )

    # 4. Elimina immagine temporanea se presente
    if scan_id:
        row = conn.execute("SELECT image_path FROM vision_scans WHERE id=?", (int(scan_id),)).fetchone()
        if row and row["image_path"]:
            Path(row["image_path"]).unlink(missing_ok=True)
        conn.execute(
            "UPDATE vision_scans SET confirmed_json=?, image_path='' WHERE id=?",
            (json.dumps(confirmed_items, ensure_ascii=False), int(scan_id)),
        )
    conn.commit()

    # 5. Pubblica evento `receipt_confirmed` su core_events per futuro `spese_budget`
    publish_event(
        "receipt_confirmed",
        {
            "receipt_id": cur.lastrowid,
            "store_name": store_name,
            "purchased_at": purchased_at,
            "total_eur": total_eur,
            "items_count": len(confirmed_items),
            "overpay_count": len(overpay_alerts),
            "items": confirmed_items,
        },
    )
    return {
        "ok": True,
        "receipt_id": cur.lastrowid,
        "store_name": store_name,
        "total_eur": total_eur,
        "items": confirmed_items,
        "overpay_alerts": overpay_alerts,
    }


def _refresh_online_prices(conn, cfg: dict[str, Any]) -> dict[str, Any]:
    pricing_cfg = ((cfg.get("cucina") or {}).get("pricing") or {})
    sources = list(pricing_cfg.get("online_sources") or [])
    now = mc.utc_now_iso()
    if not sources:
        note = "Nessuna fonte in config.json -> cucina.pricing.online_sources. Usa 'Importa CSV/JSON' o aggiungi URL pubblici."
        conn.execute("INSERT INTO price_refresh_log(ran_at, status, updated_count, note) VALUES (?, 'skipped', 0, ?)", (now, note))
        conn.commit()
        return {"ok": True, "status": "skipped", "updated_count": 0, "note": note}

    updated = 0
    errors = []
    for src in sources:
        url = str(src.get("url") if isinstance(src, dict) else src).strip()
        store = str(src.get("store_name") if isinstance(src, dict) else "Online").strip() or "Online"
        if not url:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 MorningAI/2.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            # Supporta feed JSON diretto [{name, price_per_base_unit, unit}] oppure testo da normalizzare via LLM
            parsed = None
            try:
                parsed = json.loads(raw)
            except Exception:
                clean_txt = re.sub(r"<[^>]+>", " ", raw)
                clean_txt = re.sub(r"\s+", " ", clean_txt)[:4000]
                with mc.ModelSemaphore(cfg, owner="cucina_price_norm", profile="fast", timeout_sec=5.0):
                    core_conn = mc.connect_db(cfg)
                    try:
                        llm = morning_llm.LLMRunner(cfg, core_conn, dry_run=False)
                        out = llm.chat(
                            profile="fast",
                            system="Estrai SOLO prezzi alimentari reali trovati nel testo (NON inventare mai). JSON array: [{\"name\":\"...\",\"price_per_base_unit\":2.5,\"unit\":\"kg|l|pz\"}]",
                            prompt=clean_txt,
                            task="cucina_price_norm",
                            max_tokens=500,
                        )
                        llm.close()
                    finally:
                        core_conn.close()
                    parsed = morning_llm.extract_json_object(out or "")
            if isinstance(parsed, list):
                for it in parsed:
                    nm = str(it.get("name") or "").strip()
                    p_val = float(it.get("price_per_base_unit") or 0)
                    u_val = str(it.get("unit") or "kg").strip()
                    if not nm or p_val <= 0:
                        continue
                    iid = _normalize_ingredient(conn, nm)
                    conn.execute(
                        """
                        INSERT INTO ingredient_prices(ingredient_id, store_name, price_eur, pack_qty, unit, price_per_base_unit, source, confidence, captured_at)
                        VALUES (?, ?, ?, 1, ?, ?, 'online', 'media', ?)
                        """,
                        (iid, store, p_val, u_val, p_val, now),
                    )
                    updated += 1
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    status = "ok" if updated > 0 else ("partial_error" if errors else "empty")
    note = f"Aggiornati {updated} prezzi." + (f" Errori/blocchi: {'; '.join(errors[:2])}" if errors else "")
    conn.execute("INSERT INTO price_refresh_log(ran_at, status, updated_count, note) VALUES (?, ?, ?, ?)", (now, status, updated, note))
    conn.commit()
    return {"ok": True, "status": status, "updated_count": updated, "note": note}


def _enrich_event(conn, ev_row) -> dict[str, Any]:
    ev = dict(ev_row)
    guests = max(1, int(ev.get("guests") or 2))
    courses_rows = conn.execute(
        "SELECT * FROM event_courses WHERE event_id=? ORDER BY course_order ASC, id ASC",
        (ev["id"],),
    ).fetchall()
    price_map = _best_price_map(conn)
    present_ids = {
        r["ingredient_id"]
        for r in conn.execute("SELECT ingredient_id FROM pantry_items WHERE status IN ('presente','in_esaurimento')").fetchall()
    }
    ing_names = {r["id"]: r["name_it"] for r in conn.execute("SELECT id, name_it FROM ingredients").fetchall()}

    courses = []
    tot_cost = 0.0
    tot_kcal_guest = 0.0
    agg_ings: dict[str, dict[str, Any]] = {}

    for c in courses_rows:
        cd = dict(c)
        rec_cost = 0.0
        rec_kcal = 0.0
        if cd.get("recipe_id"):
            rec = conn.execute("SELECT * FROM recipes WHERE id=?", (cd["recipe_id"],)).fetchone()
            if rec:
                cd["title"] = cd["custom_title"] or rec["title"]
                cd["prep_min"] = rec["prep_min"]
                req_rows = conn.execute(
                    "SELECT ingredient_id, qty, unit, optional FROM recipe_ingredients WHERE recipe_id=?",
                    (rec["id"],),
                ).fetchall()
                cost_srv, _ = _recipe_cost_per_serving(req_rows, int(rec["servings"] or 1), price_map)
                c_serv = max(1, int(cd.get("servings") or guests))
                rec_cost = round(cost_srv * c_serv, 2)
                rec_kcal = float(rec["kcal_per_serving"] or rec["calories_est"] or 0)
                scale = c_serv / max(1, int(rec["servings"] or 1))
                for x in req_rows:
                    if x["optional"]:
                        continue
                    iid = x["ingredient_id"]
                    if iid in present_ids:
                        continue
                    cur = agg_ings.get(iid)
                    if not cur:
                        agg_ings[iid] = {
                            "id": iid,
                            "name": ing_names.get(iid, iid),
                            "qty": round(float(x["qty"]) * scale, 1),
                            "unit": x["unit"],
                        }
                    elif cur["unit"] == x["unit"]:
                        cur["qty"] = round(cur["qty"] + float(x["qty"]) * scale, 1)
        else:
            cd["title"] = cd["custom_title"] or "Portata personalizzata"
            cd["prep_min"] = 20
        cd["cost_total_eur"] = rec_cost
        cd["kcal_per_serving"] = round(rec_kcal, 0)
        tot_cost += rec_cost
        tot_kcal_guest += rec_kcal
        courses.append(cd)

    timeline = sorted(
        [{"offset_min": c["prep_offset_min"], "course_type": c["course_type"], "title": c["title"], "prep_min": c.get("prep_min", 20)} for c in courses],
        key=lambda x: -int(x["offset_min"]),
    )
    ev["courses"] = courses
    ev["total_cost_eur"] = round(tot_cost, 2)
    ev["cost_per_guest_eur"] = round(tot_cost / guests, 2)
    ev["kcal_per_guest"] = round(tot_kcal_guest, 0)
    ev["shopping_needed"] = sorted(agg_ings.values(), key=lambda x: x["name"])
    ev["timeline"] = timeline
    return ev


def _theme_score_recipe(r: dict[str, Any], theme_low: str, budget_per_guest: float) -> float:
    hay = " ".join([
        r["title"], r["cuisine"], r["meal_type"],
        " ".join(r.get("tags") or []),
        " ".join(i["name"] for i in (r.get("ingredients") or [])),
    ]).lower()
    score = 1.0
    if any(k in theme_low for k in ("giappon", "sushi", "ramen", "japan")):
        score += 8.0 if r["cuisine"] == "giapponese" else -2.0
    elif any(k in theme_low for k in ("cines", "wok")):
        score += 8.0 if r["cuisine"] == "cinese" else -2.0
    elif any(k in theme_low for k in ("corean", "kimchi")):
        score += 8.0 if r["cuisine"] == "coreana" else -2.0
    elif any(k in theme_low for k in ("thai", "viet")):
        score += 8.0 if r["cuisine"] == "thai_viet" else -2.0
    elif any(k in theme_low for k in ("oriental", "asiat")):
        score += 7.0 if r["cuisine"] in {"giapponese", "cinese", "coreana", "thai_viet"} else -2.0
    elif any(k in theme_low for k in ("natale", "cenone", "festa", "capodanno", "domenica")):
        if r["cuisine"] == "italiana":
            score += 4.0
        if any(k in hay for k in ("lasagna", "risotto", "spezzatino", "ragù", "tiramis", "polpette", "saltimbocca", "salmone", "pesce", "gamberi", "parmigiana")):
            score += 6.0
    elif any(k in theme_low for k in ("estiv", "legger", "mare", "pesce", "fresc")):
        if any(k in hay for k in ("fresca", "zero-fuochi", "leggera", "pesce", "salmone", "gamberi", "tonno", "caprese", "panzanella", "limone", "involtini")):
            score += 6.5
    elif any(k in theme_low for k in ("comfort", "invern", "caldo", "autunn")):
        if any(k in hay for k in ("comfort", "zuppa", "ramen", "curry", "minestrone", "spezzatino", "fagioli", "ceci", "risotto", "lasagna")):
            score += 6.0
    elif any(k in theme_low for k in ("econom", "student", "risparm")):
        if (r.get("cost_per_serving") or 5.0) <= 2.5 or "economica" in hay:
            score += 6.0
    elif any(k in theme_low for k in ("vegetar", "veg")):
        if any(m in hay for m in ("pollo", "manzo", "maiale", "guanciale", "prosciutto", "tonno", "salmone", "pesce", "gamberi")):
            score -= 10.0
        else:
            score += 5.0
    elif any(k in theme_low for k in ("piccant", "spicy")):
        if any(k in hay for k in ("piccante", "peperoncino", "gochujang", "curry", "kimchi")):
            score += 7.0
    elif any(k in theme_low for k in ("romant", "elegant")):
        if any(k in hay for k in ("risotto", "salmone", "gamberi", "saltimbocca", "tiramis", "caprese", "gnocchi")):
            score += 5.5
    elif any(k in theme_low for k in ("grigliat", "rustic")):
        if any(k in hay for k in ("manzo", "pollo", "patat", "bruschett", "melanzan", "peperon", "bulgogi")):
            score += 5.5
    elif any(k in theme_low for k in ("veloc", "rapid", "last")):
        if int(r.get("prep_min") or 30) <= 20:
            score += 5.0

    # Budget e rating
    if (r.get("cost_per_serving") or 0) <= max(2.0, budget_per_guest / 3.0):
        score += 1.5
    if (r.get("rating") or 0) >= 4:
        score += 2.0
    return max(0.2, score)


_SWEET_TITLE_KEYS = (
    "tiramis", "torta", "bowl yogurt", "porridge", "macedonia",
    "frutta", "banana con burro", "crostata", "cheesecake", "mousse",
    "gelato", "panna cotta", "budino", "biscott",
)
_ANTIPASTO_TITLE_KEYS = (
    "bruschett", "caprese", "panzanella", "edamame", "onigiri",
    "involtini", "cetrioli", "pajeon", "uova marinate", "tamagoyaki",
    "zuppa di miso", "zuppa agro-piccante", "pane tostato con ricotta e salmone",
)
_PRIMO_TITLE_KEYS = (
    "pasta", "spaghetti", "bucatini", "tonnarelli", "gnocchi", "lasagna",
    "risotto", "riso ", "ramen", "udon", "noodles", "chow mein", "pad thai",
    "pho ", "bibimbap", "oyakodon", "gyudon", "tteokbokki", "minestrone",
)
_CASUAL_EXCLUDED_IN_FORMAL = (
    "piadina", "wrap", "toast", "pane tostato", "porridge",
    "bowl yogurt", "banana con burro", "uova strapazzate", "svuotafrigo",
    "insalata fredda", "fagioli, tonno",
)
_MAIN_PROTEINS = (
    "tonno", "pollo", "manzo", "maiale", "salmone", "gamberi", "pesce", "prosciutto", "guanciale",
)


def _classify_course_role(r: dict[str, Any]) -> str:
    title_l = str(r.get("title") or "").lower()
    tags = {str(t).lower() for t in (r.get("tags") or [])}
    mt = str(r.get("meal_type") or "").lower()
    if "dolce" in tags or any(k in title_l for k in _SWEET_TITLE_KEYS):
        return "dolce"
    if mt == "snack" or any(k in title_l for k in _ANTIPASTO_TITLE_KEYS):
        return "antipasto"
    if mt == "colazione":
        return "colazione"
    if any(k in title_l for k in _PRIMO_TITLE_KEYS):
        return "primo"
    return "secondo"


def _extract_main_proteins(r: dict[str, Any]) -> set[str]:
    hay = (
        str(r.get("title") or "").lower()
        + " "
        + " ".join(str(i.get("name") or "").lower() for i in (r.get("ingredients") or []))
    )
    found: set[str] = set()
    for prot in _MAIN_PROTEINS:
        if prot in hay:
            found.add(prot)
    return found


def _required_cuisines_for_theme(theme_low: str) -> set[str] | None:
    if any(k in theme_low for k in ("giappon", "sushi", "ramen", "japan")):
        return {"giapponese"}
    if any(k in theme_low for k in ("cines", "wok")):
        return {"cinese"}
    if any(k in theme_low for k in ("corean", "kimchi")):
        return {"coreana"}
    if any(k in theme_low for k in ("thai", "viet")):
        return {"thai_viet"}
    if any(k in theme_low for k in ("oriental", "asiat")):
        return {"giapponese", "cinese", "coreana", "thai_viet"}
    if any(k in theme_low for k in ("natale", "cenone", "capodanno", "italian")):
        return {"italiana"}
    return None


def _is_formal_theme(theme_low: str) -> bool:
    return any(k in theme_low for k in ("natale", "cenone", "capodanno", "romant", "elegant", "festa"))


def _pick_course_candidate(
    recs: list[dict[str, Any]],
    course_type: str,
    theme_low: str,
    budget: float,
    excluded_ids: set[str],
    recent_ids: set[str],
    rng,
    used_proteins: set[str] | None = None,
) -> dict[str, Any] | None:
    req_cuisines = _required_cuisines_for_theme(theme_low)
    formal = _is_formal_theme(theme_low)
    used_prot = used_proteins or set()

    def _matches_course(r: dict[str, Any]) -> bool:
        role = _classify_course_role(r)
        title_l = str(r.get("title") or "").lower()
        tags = {str(t).lower() for t in (r.get("tags") or [])}
        if formal and any(k in title_l or k in tags for k in _CASUAL_EXCLUDED_IN_FORMAL):
            return False
        if req_cuisines is not None and str(r.get("cuisine") or "").lower() not in req_cuisines:
            return False
        if course_type == "contorno":
            return role == "antipasto" or "fresca" in tags or "vegetariana" in tags
        return role == course_type

    # Passaggi ordinati: 1) no recent + no protein dup, 2) allow recent + no protein dup, 3) allow protein dup only if no alternative
    for allow_recent, allow_prot_dup in ((False, False), (True, False), (True, True)):
        pool = []
        for r in recs:
            if r["id"] in excluded_ids:
                continue
            if not allow_recent and r["id"] in recent_ids:
                continue
            if not _matches_course(r):
                continue
            if not allow_prot_dup and used_prot and (_extract_main_proteins(r) & used_prot):
                continue
            w = _theme_score_recipe(r, theme_low, budget)
            pool.append((w, r))
        if pool:
            pool.sort(key=lambda x: -x[0])
            top = pool[:min(6, len(pool))]
            weights = [x[0] for x in top]
            return rng.choices([x[1] for x in top], weights=weights, k=1)[0]

    # Nessuna ricetta coerente col tema/portata -> restituisce None invece di infilare un piatto fuori tema!
    return None


def _generate_event(conn, cfg: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    import random
    title = str(body.get("title") or body.get("theme") or "Cena speciale").strip()
    theme = str(body.get("theme") or title).strip()
    event_date = str(body.get("event_date") or mc.local_today_str()).strip()
    guests = max(1, int(body.get("guests") or 4))
    budget = float(body.get("budget_per_guest_eur") or 15.0)
    notes = str(body.get("notes") or "").strip()
    replace_id = str(body.get("replace_event_id") or "").strip()
    seed_val = body.get("variation_seed")
    rng = random.Random(seed_val if seed_val is not None else f"{time.time_ns()}:{theme}")

    m = _compute_matches(conn)
    recs = [r for r in m["all"] if not (r.get("rating") is not None and r["rating"] <= 2)]
    t_low = theme.lower()

    excluded = {str(x) for x in (body.get("exclude_recipe_ids") or []) if x}
    recent_rows = conn.execute(
        """
        SELECT ec.recipe_id FROM event_courses ec
        JOIN events e ON e.id = ec.event_id
        WHERE ec.recipe_id IS NOT NULL
        ORDER BY e.created_at DESC LIMIT 10
        """
    ).fetchall()
    recent_ids = {r["recipe_id"] for r in recent_rows if r["recipe_id"]}

    chosen_map: dict[str, dict[str, Any]] = {}
    used_now = set(excluded)
    used_proteins: set[str] = set()
    warnings: list[str] = []
    req_cuisines = _required_cuisines_for_theme(t_low)
    course_specs = [("antipasto", 20), ("primo", 45), ("secondo", 60), ("dolce", 120)]
    for ctype, _off in course_specs:
        pick = _pick_course_candidate(recs, ctype, t_low, budget, used_now, recent_ids, rng, used_proteins=used_proteins)
        if pick:
            chosen_map[ctype] = pick
            used_now.add(pick["id"])
            used_proteins.update(_extract_main_proteins(pick))
        else:
            c_lbl = "/".join(sorted(req_cuisines)) if req_cuisines else theme
            warnings.append(f"Portata '{ctype}' omessa: copertura insufficiente nel DB per il tema '{c_lbl}'.")

    full_notes = notes
    if warnings:
        warn_str = " | ".join(warnings)
        full_notes = f"{notes}\n{warn_str}".strip() if notes else warn_str

    now = mc.utc_now_iso()
    if replace_id and conn.execute("SELECT id FROM events WHERE id=?", (replace_id,)).fetchone():
        eid = replace_id
        conn.execute(
            "UPDATE events SET title=?, event_date=?, theme=?, guests=?, budget_per_guest_eur=?, notes=? WHERE id=?",
            (title, event_date, theme, guests, budget, full_notes, eid),
        )
        conn.execute("DELETE FROM event_courses WHERE event_id=?", (eid,))
    else:
        eid = mc.stable_item_id("ev", f"{title}:{time.time_ns()}")
        conn.execute(
            """
            INSERT INTO events(id, title, event_date, theme, guests, budget_per_guest_eur, notes, mode, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'auto', ?)
            """,
            (eid, title, event_date, theme, guests, budget, full_notes, now),
        )

    for order, (ctype, offset) in enumerate(course_specs, start=1):
        rec = chosen_map.get(ctype)
        if rec:
            conn.execute(
                """
                INSERT INTO event_courses(event_id, course_order, course_type, recipe_id, custom_title, servings, prep_offset_min)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, order, ctype, rec["id"], rec["title"], guests, offset),
            )
    conn.commit()
    row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    enriched = _enrich_event(conn, row)
    enriched["warnings"] = warnings
    return enriched


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        _init_and_seed(conn)

        if method == "GET" and subpath in {"", "/", "/summary"}:
            m = _compute_matches(conn)
            return 200, {
                "plugin": "cucina_dispensa",
                "headline": f"{m['pantry_count']} ingredienti in dispensa · {len(m['ready'])} ricette pronte subito",
                "subline": f"{m['total_recipes']} ricette totali · {len(m['almost'])} quasi pronte",
            }

        if method == "GET" and subpath == "/analytics/extra":
            m = _compute_matches(conn)
            scatter_points = [
                {
                    "id": r["id"],
                    "title": r["title"],
                    "cuisine": r.get("cuisine", ""),
                    "cost_eur": round(float(r.get("cost_per_serving") or 0), 2),
                    "kcal": round(float(r.get("kcal_per_serving") or 0), 0),
                    "prep_min": int(r.get("prep_min") or 0),
                    "rating": r.get("rating"),
                }
                for r in m["all"]
            ]
            # Andamento prezzi storici per ingrediente (>=2 rilevazioni)
            p_rows = conn.execute(
                """
                SELECT p.ingredient_id, i.name_it, p.price_per_base_unit, p.captured_at
                FROM ingredient_prices p
                JOIN ingredients i ON i.id = p.ingredient_id
                ORDER BY p.captured_at ASC, p.id ASC
                """
            ).fetchall()
            grouped: dict[str, dict[str, Any]] = {}
            for pr in p_rows:
                iid = pr["ingredient_id"]
                if iid not in grouped:
                    grouped[iid] = {"ingredient_id": iid, "name": pr["name_it"], "points": []}
                grouped[iid]["points"].append({
                    "date": str(pr["captured_at"] or "")[:10],
                    "price": round(float(pr["price_per_base_unit"] or 0), 2),
                })
            price_trends = []
            for item in grouped.values():
                pts = item["points"]
                if len(pts) >= 2:
                    p0, p1 = pts[0]["price"], pts[-1]["price"]
                    delta_pct = round(((p1 - p0) / p0) * 100.0, 1) if p0 > 0 else 0.0
                    item["delta_pct"] = delta_pct
                    price_trends.append(item)
            return 200, {
                "scatter_recipes": scatter_points,
                "price_trends": price_trends,
                "has_price_history": len(price_trends) > 0,
            }

        if method == "GET" and subpath == "/match":
            max_min = int((query.get("max_min") or ["0"])[0] or "0") or None
            meal_type = (query.get("meal_type") or [""])[0] or None
            cuisine = (query.get("cuisine") or [""])[0] or None
            q = (query.get("q") or [""])[0]
            min_rating = int((query.get("min_rating") or ["0"])[0] or "0") or None
            return 200, _compute_matches(conn, max_min=max_min, meal_type=meal_type, cuisine=cuisine, q=q, min_rating=min_rating)

        if method == "POST" and subpath == "/craving":
            text = str(body.get("text") or body.get("query") or "").strip()
            if not text:
                return 400, {"error": "Scrivi di cosa hai voglia"}
            return 200, _handle_craving(conn, ctx["cfg"], text)

        if method == "POST" and subpath == "/pantry/load-basic":
            now = mc.utc_now_iso()
            added = 0
            for iid in seed_data.BASIC_PANTRY_IDS:
                row = conn.execute("SELECT unit_default FROM ingredients WHERE id=?", (iid,)).fetchone()
                if not row:
                    continue
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO pantry_items(ingredient_id, qty, unit, status, expires_at, updated_at, source)
                    VALUES (?, 1, ?, 'presente', '', ?, 'manual')
                    """,
                    (iid, row["unit_default"], now),
                )
                added += cur.rowcount
            conn.commit()
            return 200, {"ok": True, "added": added, "total_basic": len(seed_data.BASIC_PANTRY_IDS)}

        if method == "POST" and subpath == "/shopping/bulk":
            items = body.get("items") or []
            now = mc.utc_now_iso()
            added = 0
            for raw in items:
                nm = str(raw.get("name") or raw) if isinstance(raw, dict) else str(raw)
                if not nm.strip():
                    continue
                iid = _normalize_ingredient(conn, nm)
                conn.execute(
                    "INSERT OR REPLACE INTO shopping_list(ingredient_id, note, checked, created_at) VALUES (?, '', 0, ?)",
                    (iid, now),
                )
                added += 1
            conn.commit()
            return 200, {"ok": True, "added": added}

        if method == "GET" and subpath == "/pantry":
            pantry = conn.execute(
                """
                SELECT p.*, i.name_it, i.category
                FROM pantry_items p
                JOIN ingredients i ON i.id = p.ingredient_id
                ORDER BY i.category, i.name_it
                """
            ).fetchall()
            catalog = conn.execute("SELECT id, name_it, category, unit_default FROM ingredients ORDER BY category, name_it").fetchall()
            shop = conn.execute(
                """
                SELECT s.ingredient_id, i.name_it, s.note, s.checked
                FROM shopping_list s
                JOIN ingredients i ON i.id = s.ingredient_id
                ORDER BY s.checked, i.name_it
                """
            ).fetchall()
            return 200, {
                "pantry": [dict(r) for r in pantry],
                "ingredients_catalog": [dict(r) for r in catalog],
                "shopping_list": [dict(r) for r in shop],
            }

        if method == "POST" and subpath == "/pantry":
            action = str(body.get("action") or "upsert").lower()
            raw_name = str(body.get("name") or body.get("ingredient_id") or "").strip()
            if action == "remove":
                iid = _normalize_ingredient(conn, raw_name)
                conn.execute("DELETE FROM pantry_items WHERE ingredient_id=?", (iid,))
                conn.commit()
                return 200, {"ok": True, "removed": iid}
            iid = _normalize_ingredient(conn, raw_name, str(body.get("category") or "dispensa"), str(body.get("unit") or "pz"))
            status = str(body.get("status") or "presente")
            if status not in {"presente", "in_esaurimento"}:
                status = "presente"
            conn.execute(
                """
                INSERT INTO pantry_items(ingredient_id, qty, unit, status, expires_at, updated_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ingredient_id) DO UPDATE SET
                    qty=excluded.qty, unit=excluded.unit, status=excluded.status,
                    expires_at=excluded.expires_at, updated_at=excluded.updated_at
                """,
                (iid, float(body.get("qty") or 1), str(body.get("unit") or "pz"), status, str(body.get("expires_at") or ""), mc.utc_now_iso(), str(body.get("source") or "manual")),
            )
            conn.execute("DELETE FROM shopping_list WHERE ingredient_id=?", (iid,))
            conn.commit()
            return 200, {"ok": True, "ingredient_id": iid, "status": status}

        if method == "POST" and subpath == "/cook":
            rid = str(body.get("recipe_id") or "").strip()
            rec = conn.execute("SELECT id, title FROM recipes WHERE id=?", (rid,)).fetchone()
            if not rec:
                return 404, {"error": "recipe_not_found"}
            servings = max(1, int(body.get("servings") or 1))
            mark_low = bool(body.get("mark_low", True))
            now = mc.utc_now_iso()
            conn.execute(
                "INSERT INTO cooking_log(cooked_date, recipe_id, servings_made, created_at) VALUES (?, ?, ?, ?)",
                (mc.local_today_str(), rid, servings, now),
            )
            conn.execute("UPDATE recipes SET times_cooked = COALESCE(times_cooked, 0) + 1 WHERE id=?", (rid,))
            updated_ing = 0
            if mark_low:
                ings = conn.execute("SELECT ingredient_id FROM recipe_ingredients WHERE recipe_id=? AND optional=0", (rid,)).fetchall()
                for x in ings:
                    cur = conn.execute(
                        "UPDATE pantry_items SET status='in_esaurimento', updated_at=? WHERE ingredient_id=?",
                        (now, x["ingredient_id"]),
                    )
                    updated_ing += cur.rowcount
            conn.commit()
            return 200, {"ok": True, "recipe": rec["title"], "updated_ingredients": updated_ing}

        if method == "POST" and subpath == "/shopping":
            action = str(body.get("action") or "add").lower()
            raw_name = str(body.get("name") or body.get("ingredient_id") or "").strip()
            iid = _normalize_ingredient(conn, raw_name)
            if action == "remove":
                conn.execute("DELETE FROM shopping_list WHERE ingredient_id=?", (iid,))
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO shopping_list(ingredient_id, note, checked, created_at) VALUES (?, ?, 0, ?)",
                    (iid, str(body.get("note") or ""), mc.utc_now_iso()),
                )
            conn.commit()
            return 200, {"ok": True, "ingredient_id": iid}

        # Stelline 1-5 o rimozione (null / 0): POST /recipes/{id}/rate
        m_rate = re.match(r"^/recipes/([^/]+)/rate$", subpath)
        if method == "POST" and m_rate:
            rid = m_rate.group(1)
            rec = conn.execute("SELECT id FROM recipes WHERE id=?", (rid,)).fetchone()
            if not rec:
                return 404, {"error": "recipe_not_found"}
            raw_r = body.get("rating")
            if raw_r is None or raw_r == "" or str(raw_r) == "0":
                rating = None
            else:
                rating = max(1, min(5, int(raw_r)))
            conn.execute("UPDATE recipes SET rating=? WHERE id=?", (rating, rid))
            conn.commit()
            return 200, {"ok": True, "id": rid, "rating": rating}

        # Modifica ricetta: PUT /recipes/{id}
        m_rec = re.match(r"^/recipes/([^/]+)$", subpath)
        if method == "PUT" and m_rec:
            rid = m_rec.group(1)
            rec = conn.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
            if not rec:
                return 404, {"error": "recipe_not_found"}
            title = str(body.get("title") or rec["title"]).strip()
            servings = max(1, int(body.get("servings") or rec["servings"] or 2))
            prep_min = max(1, int(body.get("prep_min") or rec["prep_min"] or 15))
            cuisine = str(body.get("cuisine") or rec["cuisine"] or "italiana")
            meal_type = str(body.get("meal_type") or rec["meal_type"] or "pranzo")
            steps_it = str(body.get("steps_it") if body.get("steps_it") is not None else rec["steps_it"])
            conn.execute(
                "UPDATE recipes SET title=?, cuisine=?, prep_min=?, servings=?, meal_type=?, steps_it=? WHERE id=?",
                (title, cuisine, prep_min, servings, meal_type, steps_it, rid),
            )
            if isinstance(body.get("ingredients"), list):
                conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
                ing_tuples = []
                for ing in body["ingredients"]:
                    if isinstance(ing, dict):
                        name = str(ing.get("name") or "").strip()
                        qty = float(ing.get("qty") or 100)
                        unit = str(ing.get("unit") or "g")
                        opt = int(bool(ing.get("optional", False)))
                    else:
                        name, qty, unit, opt = str(ing).strip(), 100.0, "g", 0
                    if not name:
                        continue
                    iid = _normalize_ingredient(conn, name)
                    conn.execute(
                        "INSERT OR IGNORE INTO recipe_ingredients(recipe_id, ingredient_id, qty, unit, optional) VALUES (?, ?, ?, ?, ?)",
                        (rid, iid, qty, unit, opt),
                    )
                    ing_tuples.append((iid, qty, unit, opt))
                k_s, p_s, c_s, f_s = _compute_recipe_macros(ing_tuples, servings)
                conn.execute(
                    "UPDATE recipes SET kcal_per_serving=?, protein_g=?, carbs_g=?, fat_g=?, calories_est=? WHERE id=?",
                    (k_s, p_s, c_s, f_s, int(k_s), rid),
                )
            conn.commit()
            return 200, {"ok": True, "id": rid, "servings": servings}

        if method == "POST" and subpath == "/recipes":
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title mancante"}
            servings = max(1, int(body.get("servings") or 2))
            rid = mc.stable_item_id("rec", f"{title}:{mc.utc_now_iso()}")
            ing_tuples = []
            for ing in (body.get("ingredients") or []):
                if isinstance(ing, dict):
                    name = str(ing.get("name") or "").strip()
                    qty = float(ing.get("qty") or 100)
                    unit = str(ing.get("unit") or "g")
                    opt = int(bool(ing.get("optional", False)))
                else:
                    name, qty, unit, opt = str(ing).strip(), 100.0, "g", 0
                if not name:
                    continue
                iid = _normalize_ingredient(conn, name)
                ing_tuples.append((iid, qty, unit, opt))

            k_s, p_s, c_s, f_s = _compute_recipe_macros(ing_tuples, servings)
            kcal_final = float(body.get("kcal_per_serving") or body.get("calories_est") or k_s or 0) or None
            conn.execute(
                """
                INSERT INTO recipes(
                    id, title, cuisine, prep_min, servings, meal_type, tags_json, steps_it,
                    calories_est, source, kcal_per_serving, protein_g, carbs_g, fat_g, macros_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid, title, str(body.get("cuisine") or "italiana"), int(body.get("prep_min") or 15), servings,
                    str(body.get("meal_type") or "pranzo"), json.dumps(body.get("tags") or [], ensure_ascii=False),
                    str(body.get("steps_it") or ""), int(kcal_final) if kcal_final else None, str(body.get("source") or "user"),
                    kcal_final, p_s, c_s, f_s, "stima_base",
                ),
            )
            for iid, qty, unit, opt in ing_tuples:
                conn.execute(
                    "INSERT OR IGNORE INTO recipe_ingredients(recipe_id, ingredient_id, qty, unit, optional) VALUES (?, ?, ?, ?, ?)",
                    (rid, iid, qty, unit, opt),
                )
            conn.commit()
            return 201, {"ok": True, "id": rid, "title": title, "servings": servings}

        # Prezzi: GET /prices, POST /prices/refresh, POST /prices/import
        if method == "GET" and subpath == "/prices":
            pmap = _best_price_map(conn)
            ing_names = {r["id"]: r["name_it"] for r in conn.execute("SELECT id, name_it FROM ingredients").fetchall()}
            logs = [dict(r) for r in conn.execute("SELECT * FROM price_refresh_log ORDER BY id DESC LIMIT 5").fetchall()]
            items = [
                {"ingredient_id": iid, "name": ing_names.get(iid, iid), **{k: v for k, v in info.items() if k != "_prio"}}
                for iid, info in sorted(pmap.items(), key=lambda kv: ing_names.get(kv[0], kv[0]))
            ]
            return 200, {"prices": items, "refresh_log": logs, "config": ((ctx["cfg"].get("cucina") or {}).get("pricing") or {})}

        if method == "POST" and subpath == "/prices/refresh":
            return 200, _refresh_online_prices(conn, ctx["cfg"])

        if method == "POST" and subpath == "/prices/import":
            fmt = str(body.get("format") or "json").lower()
            store = str(body.get("store_name") or "Import manuale").strip()
            now = mc.utc_now_iso()
            imported = 0
            rows_in = []
            if fmt == "csv":
                csv_text = str(body.get("csv_text") or "")
                for r in csv.DictReader(io.StringIO(csv_text)):
                    rows_in.append(r)
            else:
                rows_in = body.get("items") or []
            for r in rows_in:
                nm = str(r.get("name") or r.get("ingredient") or "").strip()
                p_val = float(r.get("price_per_base_unit") or r.get("price_eur") or 0)
                u_val = str(r.get("unit") or "kg").strip()
                if not nm or p_val <= 0:
                    continue
                iid = _normalize_ingredient(conn, nm)
                conn.execute(
                    """
                    INSERT INTO ingredient_prices(ingredient_id, store_name, price_eur, pack_qty, unit, price_per_base_unit, source, confidence, captured_at)
                    VALUES (?, ?, ?, 1, ?, ?, 'online', 'alta', ?)
                    """,
                    (iid, store, p_val, u_val, p_val, now),
                )
                imported += 1
            conn.execute("INSERT INTO price_refresh_log(ran_at, status, updated_count, note) VALUES (?, 'import', ?, ?)", (now, imported, f"Import {fmt} ({store})"))
            conn.commit()
            return 200, {"ok": True, "imported": imported}

        # Vision Dispensa & Scontrini
        if method == "POST" and subpath == "/scan":
            img_b64 = str(body.get("image_base64") or "").strip()
            if not img_b64:
                return 400, {"ok": False, "reason": "empty_image", "hint": "Nessuna immagine inviata."}
            code, res = _run_vision_generic(
                conn, ctx["cfg"], img_b64,
                "Elenca gli alimenti/ingredienti visibili in questa foto di frigo o dispensa. "
                "Rispondi SOLO JSON array valido: [{\"nome\":\"...\",\"quantita_stimata\":\"...\",\"confidenza\":\"alta|media|bassa\"}]",
                owner="cucina_vision",
            )
            if res.get("ok"):
                det = res.pop("parsed")
                res["detected"] = det if isinstance(det, list) else []
            return code, res

        if method == "POST" and subpath == "/scan/confirm":
            scan_id = body.get("scan_id")
            confirmed = body.get("items") or []
            added = 0
            now = mc.utc_now_iso()
            for it in confirmed:
                nm = str(it.get("nome") or it.get("name") or "").strip()
                if not nm:
                    continue
                iid = _normalize_ingredient(conn, nm)
                conn.execute(
                    """
                    INSERT INTO pantry_items(ingredient_id, qty, unit, status, updated_at, source)
                    VALUES (?, 1, 'pz', 'presente', ?, 'vision')
                    ON CONFLICT(ingredient_id) DO UPDATE SET status='presente', updated_at=excluded.updated_at, source='vision'
                    """,
                    (iid, now),
                )
                added += 1
            if scan_id:
                row = conn.execute("SELECT image_path FROM vision_scans WHERE id=?", (int(scan_id),)).fetchone()
                if row and row["image_path"]:
                    Path(row["image_path"]).unlink(missing_ok=True)
                conn.execute("UPDATE vision_scans SET confirmed_json=?, image_path='' WHERE id=?", (json.dumps(confirmed, ensure_ascii=False), int(scan_id)))
            conn.commit()
            return 200, {"ok": True, "added": added}

        if method == "POST" and subpath == "/receipt/scan":
            img_b64 = str(body.get("image_base64") or "").strip()
            if not img_b64:
                return 400, {"ok": False, "reason": "empty_image", "hint": "Nessuna foto scontrino inviata."}
            code, res = _run_vision_generic(
                conn, ctx["cfg"], img_b64,
                "Leggi questo scontrino della spesa. Rispondi SOLO JSON valido: "
                "{\"store_name\":\"...\",\"purchased_at\":\"YYYY-MM-DD\",\"total_eur\":0.0,"
                "\"items\":[{\"raw_name\":\"...\",\"matched_ingredient_guess\":\"...\",\"qty\":1,\"unit\":\"kg|g|l|ml|pz\",\"price_paid_eur\":0.0}]}",
                owner="cucina_receipt",
            )
            if res.get("ok"):
                parsed = res.pop("parsed")
                res["receipt"] = parsed if isinstance(parsed, dict) else {"store_name": "", "purchased_at": mc.local_today_str(), "total_eur": 0, "items": []}
            return code, res

        if method == "POST" and subpath == "/receipt/confirm":
            return 200, _confirm_receipt(conn, ctx["cfg"], body, ctx["publish_event"])

        if method == "GET" and subpath == "/receipts":
            rows = conn.execute("SELECT * FROM receipts ORDER BY id DESC LIMIT 15").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["items"] = json.loads(d.pop("items_json") or "[]")
                d["overpay_alerts"] = json.loads(d.pop("overpay_summary_json") or "[]")
                d.pop("raw_ocr_json", None)
                out.append(d)
            return 200, {"receipts": out}

        # Eventi & Menu speciali
        if method == "GET" and subpath == "/events":
            rows = conn.execute("SELECT * FROM events ORDER BY event_date DESC, created_at DESC").fetchall()
            return 200, {"events": [_enrich_event(conn, r) for r in rows]}

        if method == "POST" and subpath == "/events/generate":
            return 201, {"ok": True, "event": _generate_event(conn, ctx["cfg"], body)}

        if method == "POST" and subpath == "/events":
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title mancante"}
            eid = mc.stable_item_id("ev", f"{title}:{mc.utc_now_iso()}")
            guests = max(1, int(body.get("guests") or 4))
            conn.execute(
                """
                INSERT INTO events(id, title, event_date, theme, guests, budget_per_guest_eur, notes, mode, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'manual', ?)
                """,
                (eid, title, str(body.get("event_date") or mc.local_today_str()), str(body.get("theme") or ""), guests, float(body.get("budget_per_guest_eur") or 15.0), str(body.get("notes") or ""), mc.utc_now_iso()),
            )
            for idx, c in enumerate(body.get("courses") or [], start=1):
                conn.execute(
                    """
                    INSERT INTO event_courses(event_id, course_order, course_type, recipe_id, custom_title, servings, prep_offset_min)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (eid, int(c.get("course_order") or idx), str(c.get("course_type") or "primo"), c.get("recipe_id") or None, str(c.get("custom_title") or ""), int(c.get("servings") or guests), int(c.get("prep_offset_min") or 30)),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            return 201, {"ok": True, "event": _enrich_event(conn, row)}

        m_swap = re.match(r"^/events/([^/]+)/swap-course$", subpath)
        if method == "POST" and m_swap:
            import random
            eid = m_swap.group(1)
            ev_row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            if not ev_row:
                return 404, {"error": "event_not_found"}
            course_id = body.get("course_id")
            c_row = conn.execute("SELECT * FROM event_courses WHERE event_id=? AND id=?", (eid, int(course_id))).fetchone()
            if not c_row:
                return 404, {"error": "course_not_found"}
            cur_ids = {
                r["recipe_id"]
                for r in conn.execute("SELECT recipe_id FROM event_courses WHERE event_id=? AND recipe_id IS NOT NULL", (eid,)).fetchall()
            }
            m = _compute_matches(conn)
            recs = [r for r in m["all"] if not (r.get("rating") is not None and r["rating"] <= 2)]
            rec_by_id = {r["id"]: r for r in recs}
            other_ids = {
                r["recipe_id"]
                for r in conn.execute("SELECT recipe_id FROM event_courses WHERE event_id=? AND id!=? AND recipe_id IS NOT NULL", (eid, c_row["id"])).fetchall()
            }
            used_proteins: set[str] = set()
            for oid in other_ids:
                if oid in rec_by_id:
                    used_proteins.update(_extract_main_proteins(rec_by_id[oid]))
            rng = random.Random(time.time_ns())
            pick = _pick_course_candidate(
                recs, c_row["course_type"], str(ev_row["theme"] or "").lower(),
                float(ev_row["budget_per_guest_eur"] or 15), cur_ids, set(), rng, used_proteins=used_proteins,
            )
            swapped = False
            if pick:
                conn.execute(
                    "UPDATE event_courses SET recipe_id=?, custom_title=? WHERE id=?",
                    (pick["id"], pick["title"], c_row["id"]),
                )
                conn.commit()
                swapped = True
            updated = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            return 200, {
                "ok": True,
                "swapped": swapped,
                "warning": "" if swapped else f"Nessuna alternativa coerente per '{c_row['course_type']}' in questo tema.",
                "event": _enrich_event(conn, updated),
            }

        m_ev = re.match(r"^/events/([^/]+)$", subpath)
        if m_ev:
            eid = m_ev.group(1)
            row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            if not row:
                return 404, {"error": "event_not_found"}
            if method == "GET":
                return 200, {"event": _enrich_event(conn, row)}
            if method == "DELETE":
                conn.execute("DELETE FROM events WHERE id=?", (eid,))
                conn.commit()
                return 200, {"ok": True, "deleted": eid}
            if method == "PUT":
                guests = max(1, int(body.get("guests") or row["guests"]))
                conn.execute(
                    "UPDATE events SET title=?, event_date=?, theme=?, guests=?, budget_per_guest_eur=?, notes=? WHERE id=?",
                    (
                        str(body.get("title") or row["title"]),
                        str(body.get("event_date") or row["event_date"]),
                        str(body.get("theme") if body.get("theme") is not None else row["theme"]),
                        guests,
                        float(body.get("budget_per_guest_eur") or row["budget_per_guest_eur"]),
                        str(body.get("notes") if body.get("notes") is not None else row["notes"]),
                        eid,
                    ),
                )
                if isinstance(body.get("courses"), list):
                    conn.execute("DELETE FROM event_courses WHERE event_id=?", (eid,))
                    for idx, c in enumerate(body["courses"], start=1):
                        conn.execute(
                            """
                            INSERT INTO event_courses(event_id, course_order, course_type, recipe_id, custom_title, servings, prep_offset_min)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (eid, int(c.get("course_order") or idx), str(c.get("course_type") or "primo"), c.get("recipe_id") or None, str(c.get("custom_title") or ""), int(c.get("servings") or guests), int(c.get("prep_offset_min") or 30)),
                        )
                conn.commit()
                updated = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
                return 200, {"ok": True, "event": _enrich_event(conn, updated)}

        if method == "POST" and subpath == "/suggest":
            pantry_rows = conn.execute(
                "SELECT i.name_it FROM pantry_items p JOIN ingredients i ON i.id=p.ingredient_id WHERE p.status IN ('presente','in_esaurimento')"
            ).fetchall()
            avail = [r["name_it"] for r in pantry_rows]
            if not avail:
                return 200, {"ok": False, "error": "Aggiungi prima qualche ingrediente in Dispensa."}
            max_min = int(body.get("max_min") or 20)
            note = str(body.get("note") or "")
            suggestions = []
            try:
                with mc.ModelSemaphore(ctx["cfg"], owner="cucina_suggest", profile="fast", timeout_sec=5.0):
                    core_conn = mc.connect_db(cfg=ctx["cfg"])
                    try:
                        llm = morning_llm.LLMRunner(ctx["cfg"], core_conn, dry_run=False)
                        out = llm.chat(
                            profile="fast",
                            system=(
                                "Proponi 1-2 ricette semplici in italiano usando SOLO questi ingredienti confermati. "
                                "Rispondi SOLO JSON array: [{\"title\":\"...\",\"prep_min\":15,\"servings\":2,\"steps_it\":\"...\",\"ingredients\":[\"...\"]}]"
                            ),
                            prompt=f"Ingredienti disponibili: {', '.join(avail)}\nTempo max: {max_min} min\nNote: {note}",
                            task="cucina_suggest",
                            max_tokens=450,
                        )
                        llm.close()
                    finally:
                        core_conn.close()
                    parsed = morning_llm.extract_json_object(out or "")
                    if isinstance(parsed, list):
                        suggestions = parsed
            except Exception:
                pass
            if not suggestions:
                suggestions = [{
                    "title": f"Piatto rapido con {', '.join(avail[:3])}",
                    "prep_min": min(max_min, 15),
                    "servings": 2,
                    "steps_it": f"Combina in padella o a freddo {', '.join(avail[:4])} con un filo d'olio e sale.",
                    "ingredients": avail[:4],
                }]
            return 200, {"ok": True, "suggestions": suggestions}

        if method == "POST" and subpath == "/catalog/dismiss":
            rid = str(body.get("id") or "").strip()
            force = bool(body.get("force", False))
            reason = str(body.get("reason") or "not_interested").strip()
            if rid:
                row = conn.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
                if not row:
                    return 404, {"error": "recipe_not_found"}
                if not force and (row["rating"] is not None or int(row["times_cooked"] or 0) > 0):
                    return 409, {"error": "protected_state", "message": "Ricetta già valutata o cucinata: passa force=true per confermare."}
                ikey = catalog_lifecycle.normalize_item_key(row["title"], "ricetta")
                tags = []
                try:
                    tags = json.loads(row["tags_json"] or "[]")
                except Exception:
                    pass
                catalog_lifecycle.record_dismissal(conn, ikey, row["title"], str(row["external_id"] or "") if "external_id" in row.keys() else "", str(row["source"] or ""), tags, reason)
                conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
                conn.execute("DELETE FROM recipes WHERE id=?", (rid,))
                conn.commit()
                return 200, {"ok": True, "item_key": ikey, "deleted_id": rid}
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_or_id_required"}
            ikey = catalog_lifecycle.normalize_item_key(title, "ricetta")
            catalog_lifecycle.record_dismissal(conn, ikey, title, str(body.get("external_id") or ""), str(body.get("external_source") or ""), [], reason)
            conn.commit()
            return 200, {"ok": True, "item_key": ikey}

        if method == "GET" and subpath == "/catalog/dismissed":
            return 200, {"items": catalog_lifecycle.list_dismissed(conn)}

        if method == "POST" and subpath == "/catalog/dismissed/restore":
            ikey = str(body.get("item_key") or "").strip()
            if not ikey:
                return 400, {"error": "item_key_required"}
            ok = catalog_lifecycle.remove_dismissal(conn, ikey)
            conn.commit()
            return 200, {"ok": ok, "item_key": ikey}

        if method == "POST" and subpath == "/catalog/refresh":
            cfg = ctx["cfg"]
            ccfg = catalog_lifecycle.get_catalog_config(cfg)
            max_new = max(1, int(ccfg.get("max_new_per_domain", 8)))
            added = 0
            skipped_dismissed = 0
            skipped_existing = 0
            notes: list[str] = []
            existing_titles = {str(r["title"]).strip().lower() for r in conn.execute("SELECT title FROM recipes").fetchall()}
            now = mc.utc_now_iso()
            # TheMealDB pubblica (piatti casuali/internazionali)
            for _ in range(min(max_new + 2, 10)):
                if added >= max_new:
                    break
                try:
                    data = catalog_lifecycle.http_get_json("https://www.themealdb.com/api/json/v1/1/random.php", timeout=6.0)
                    meals = data.get("meals") or []
                    if not meals:
                        continue
                    meal = meals[0]
                    title = str(meal.get("strMeal") or "").strip()
                    if not title:
                        continue
                    ext_id = f"themealdb:{meal.get('idMeal')}"
                    ikey = catalog_lifecycle.normalize_item_key(title, "ricetta")
                    if catalog_lifecycle.is_dismissed(conn, ikey, ext_id):
                        skipped_dismissed += 1
                        continue
                    if title.lower() in existing_titles:
                        skipped_existing += 1
                        continue
                    desc_raw = str(meal.get("strInstructions") or "")
                    desc, lang = catalog_lifecycle.translate_or_clean_synopsis(desc_raw, "ricetta", cfg)
                    area = str(meal.get("strArea") or "internazionale").lower()
                    rid = mc.stable_item_id("rec", f"{ext_id}:{title}")
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO recipes(
                            id, title, cuisine, prep_min, servings, meal_type, tags_json, steps_it,
                            notes, calories_est, source, description_it, synopsis_lang, external_id, is_auto_fresh, added_at
                        ) VALUES (?, ?, ?, 30, 2, 'cena', ?, ?, ?, NULL, 'auto_feed', ?, ?, ?, 1, ?)
                        """,
                        (rid, title, area, json.dumps([area, "auto_feed"], ensure_ascii=False), desc, f"Da TheMealDB ({area})", desc, lang, ext_id, now),
                    )
                    existing_titles.add(title.lower())
                    added += 1
                except Exception as exc:
                    notes.append(f"themealdb_err:{exc}")
                    break
            if added > 0:
                notes.append("themealdb_ok")
            conn.commit()
            used_ids = {r["recipe_id"] for r in conn.execute("SELECT DISTINCT recipe_id FROM cooking_log").fetchall()}
            try:
                used_ids.update(r["recipe_id"] for r in conn.execute("SELECT DISTINCT recipe_id FROM event_courses WHERE recipe_id IS NOT NULL").fetchall())
            except Exception:
                pass
            pruned = catalog_lifecycle.prune_stale_auto_items(
                conn, "recipes", "source", "added_at", cfg, extra_protected_ids=used_ids
            )
            catalog_lifecycle.log_refresh(conn, "manual_or_scheduled", added, pruned, skipped_dismissed, skipped_existing, ";".join(notes))
            return 200, {"ok": True, "added": added, "pruned": pruned, "skipped_dismissed": skipped_dismissed, "skipped_existing": skipped_existing, "note": ";".join(notes)}

        return 404, {"error": "not_found"}
    finally:
        conn.close()
