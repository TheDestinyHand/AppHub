"""
Plugin autonomo `armadio` — Guardaroba digitale con foto locali, auto-tag Vision
(`morning_vision.py`), suggeritore outfit deterministico e statistiche CPW.

DB: `<DATA_DIR>/plugins/armadio.db`
Media: `<DATA_DIR>/plugins/armadio_media/<uuid>.jpg`
"""

from __future__ import annotations

import base64
import json
import random
import re
import sqlite3
import tempfile
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_vision

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS garments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'base',
    subtype TEXT DEFAULT '',
    primary_color TEXT DEFAULT '',
    secondary_color TEXT DEFAULT '',
    color_family TEXT DEFAULT 'neutro',
    pattern TEXT DEFAULT 'tinta_unita',
    fit TEXT DEFAULT 'regular',
    warmth_level INTEGER DEFAULT 2,
    rainproof INTEGER DEFAULT 0,
    windproof INTEGER DEFAULT 0,
    formality INTEGER DEFAULT 2,
    seasons_json TEXT DEFAULT '["primavera","estate","autunno","inverno"]',
    brand TEXT DEFAULT '',
    size TEXT DEFAULT '',
    price_eur REAL DEFAULT NULL,
    clean_status TEXT DEFAULT 'pulito',
    favorite INTEGER DEFAULT 0,
    times_worn INTEGER DEFAULT 0,
    last_worn_at TEXT DEFAULT '',
    image_filename TEXT DEFAULT NULL,
    tags_source TEXT DEFAULT 'manual',
    rating INTEGER DEFAULT NULL,
    notes TEXT DEFAULT '',
    active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS saved_outfits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    occasion TEXT DEFAULT 'quotidiano',
    garment_ids_json TEXT DEFAULT '[]',
    season_hint TEXT DEFAULT 'auto',
    weather_note TEXT DEFAULT '',
    rating INTEGER DEFAULT NULL,
    times_worn INTEGER DEFAULT 0,
    source TEXT DEFAULT 'auto',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wear_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worn_date TEXT NOT NULL,
    outfit_id INTEGER DEFAULT NULL,
    garment_ids_json TEXT DEFAULT '[]',
    occasion TEXT DEFAULT 'quotidiano',
    temp_c REAL DEFAULT NULL,
    notes TEXT DEFAULT ''
);
"""

VALID_CATEGORIES = ("base", "mid", "outer", "bottom", "shoes", "accessory")
VALID_CLEAN = ("pulito", "indossato", "lavatrice")


def _media_dir() -> Path:
    d = mc.DATA_DIR / "plugins" / "armadio_media"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_filename(name: str) -> str | None:
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    if not re.fullmatch(r"[a-zA-Z0-9._-]+\.(jpg|jpeg|png|webp)", name):
        return None
    return name


def _format_garment(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    try:
        d["seasons"] = json.loads(d.pop("seasons_json") or '["primavera","estate","autunno","inverno"]')
    except Exception:
        d["seasons"] = ["primavera", "estate", "autunno", "inverno"]
    d["rainproof"] = bool(d.get("rainproof"))
    d["windproof"] = bool(d.get("windproof"))
    d["favorite"] = bool(d.get("favorite"))
    price = d.get("price_eur")
    worn = int(d.get("times_worn") or 0)
    d["cost_per_wear"] = round(float(price) / worn, 2) if (price and worn > 0) else None
    return d


def _init_and_migrate(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    # Migrazione idempotente da meteo_outfit.wardrobe_items (solo se esiste)
    try:
        mo_db = mc.DATA_DIR / "plugins" / "meteo_outfit.db"
        if mo_db.is_file():
            existing_names = {str(r["name"]).strip().lower() for r in conn.execute("SELECT name FROM garments").fetchall()}
            mcon = sqlite3.connect(f"file:{mo_db.resolve().as_posix()}?mode=ro", uri=True, timeout=3.0)
            mcon.row_factory = sqlite3.Row
            try:
                tbls = {r[0] for r in mcon.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "wardrobe_items" in tbls:
                    now = mc.utc_now_iso()
                    for wi in mcon.execute("SELECT * FROM wardrobe_items").fetchall():
                        nm = str(wi["name"] if "name" in wi.keys() else "").strip()
                        if not nm or nm.lower() in existing_names:
                            continue
                        cat = str(wi["category"] if "category" in wi.keys() else "base").lower()
                        if cat not in VALID_CATEGORIES:
                            cat = "base"
                        conn.execute(
                            """
                            INSERT INTO garments(name, category, primary_color, warmth_level, rainproof, windproof, notes, tags_source, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, 'Migrato da Meteo & Outfit', 'manual', ?)
                            """,
                            (
                                nm, cat,
                                str(wi["color"] if "color" in wi.keys() else ""),
                                int(wi["weight_level"] if "weight_level" in wi.keys() else 2),
                                int(wi["rainproof"] if "rainproof" in wi.keys() else 0),
                                int(wi["windproof"] if "windproof" in wi.keys() else 0),
                                now,
                            ),
                        )
                        existing_names.add(nm.lower())
            finally:
                mcon.close()
    except Exception:
        pass
    conn.commit()


def _infer_season(temp_c: float | None, requested: str) -> str:
    s = (requested or "auto").strip().lower()
    if s in ("primavera", "estate", "autunno", "inverno"):
        return s
    if temp_c is not None:
        if temp_c >= 23:
            return "estate"
        if temp_c >= 16:
            return "primavera"
        if temp_c >= 10:
            return "autunno"
        return "inverno"
    return "primavera"


def _suggest_outfit(conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    occasion = str(body.get("occasion") or "quotidiano").strip().lower()
    temp_raw = body.get("target_temp_c")
    temp_c = float(temp_raw) if temp_raw not in (None, "", "null") else 18.0
    rain = bool(body.get("rain_expected", False))
    wind = bool(body.get("wind_expected", False))
    only_clean = bool(body.get("only_clean", True))
    season = _infer_season(temp_c, str(body.get("season") or "auto"))
    exclude_keys = set(str(x) for x in (body.get("exclude_outfit_keys") or []))

    occ_formality = {
        "casa": (1, 2),
        "sport": (1, 1),
        "quotidiano": (1, 3),
        "uscita": (2, 4),
        "lavoro": (2, 4),
        "elegante": (3, 4),
    }
    f_min, f_max = occ_formality.get(occasion, (1, 4))

    rows = conn.execute("SELECT * FROM garments WHERE active=1").fetchall()
    garments = [_format_garment(r) for r in rows]
    if only_clean:
        garments = [g for g in garments if g.get("clean_status") == "pulito"]

    def _eligible(g: dict[str, Any], cat: str) -> bool:
        if g["category"] != cat:
            return False
        fm = int(g.get("formality") or 2)
        if not (f_min <= fm <= f_max):
            return False
        if season not in (g.get("seasons") or []):
            return False
        return True

    def _score_color(chosen: list[dict[str, Any]], cand: dict[str, Any]) -> float:
        brights = sum(1 for x in chosen if x.get("color_family") in ("caldo", "freddo"))
        if cand.get("color_family") in ("caldo", "freddo") and brights >= 2:
            return -2.5
        if cand.get("color_family") == "neutro":
            return 1.2
        return 0.4

    def _pick(cat: str, chosen: list[dict[str, Any]], require_weather: bool = False) -> dict[str, Any] | None:
        pool = [g for g in garments if _eligible(g, cat)]
        if not pool:
            # Fallback rilassato su categoria
            pool = [g for g in garments if g["category"] == cat]
        if not pool:
            return None
        scored = []
        for g in pool:
            sc = _score_color(chosen, g)
            if g.get("favorite"):
                sc += 0.6
            if require_weather:
                if rain and g.get("rainproof"):
                    sc += 3.0
                if wind and g.get("windproof"):
                    sc += 2.0
                target_w = 5 if temp_c < 6 else (4 if temp_c < 12 else (3 if temp_c < 17 else 2))
                sc -= abs(int(g.get("warmth_level") or 2) - target_w) * 0.5
            sc += random.uniform(0.0, 1.5)
            scored.append((sc, g))
        scored.sort(key=lambda x: -x[0])
        return scored[0][1]

    best_items: list[dict[str, Any]] = []
    missing: list[str] = []
    outfit_key = ""
    for _ in range(6):
        chosen: list[dict[str, Any]] = []
        base = _pick("base", chosen)
        if base:
            chosen.append(base)
        if temp_c <= 19:
            mid = _pick("mid", chosen)
            if mid:
                chosen.append(mid)
        if temp_c <= 16 or rain or wind:
            outer = _pick("outer", chosen, require_weather=True)
            if outer:
                chosen.append(outer)
        bottom = _pick("bottom", chosen)
        if bottom:
            chosen.append(bottom)
        shoes = _pick("shoes", chosen)
        if shoes:
            chosen.append(shoes)
        key = ",".join(str(x["id"]) for x in sorted(chosen, key=lambda z: z["id"]))
        if key not in exclude_keys or not exclude_keys:
            best_items = chosen
            outfit_key = key
            break
        best_items = chosen
        outfit_key = key

    cats_present = {x["category"] for x in best_items}
    if "base" not in cats_present:
        missing.append("Aggiungi almeno una maglia/t-shirt (categoria `base`).")
    if "bottom" not in cats_present:
        missing.append("Aggiungi almeno un pantalone/jeans (categoria `bottom`).")
    if "shoes" not in cats_present:
        missing.append("Aggiungi un paio di scarpe (categoria `shoes`).")
    if rain and not any(x.get("rainproof") for x in best_items):
        missing.append("Manca un `outer` impermeabile per la pioggia.")
    if wind and not any(x.get("windproof") for x in best_items):
        missing.append("Manca un `outer` antivento.")

    rationale = f"Outfit {occasion} per {season} (~{round(temp_c)}°C)"
    if rain:
        rationale += " con pioggia prevista"
    if wind:
        rationale += " e vento"
    rationale += ". Colori bilanciati su base neutra."

    return {
        "ok": True,
        "outfit_key": outfit_key,
        "occasion": occasion,
        "season": season,
        "target_temp_c": temp_c,
        "items": best_items,
        "rationale_it": rationale,
        "missing_suggestions": missing,
    }


def _compute_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1").fetchall()]
    by_cat = Counter(g["category"] for g in rows)
    by_color = Counter(g.get("primary_color") or "non_spec" for g in rows)
    most_worn = sorted([{"id": g["id"], "name": g["name"], "times_worn": g["times_worn"]} for g in rows if g["times_worn"] > 0], key=lambda x: -x["times_worn"])[:8]
    never_worn = [{"id": g["id"], "name": g["name"], "category": g["category"]} for g in rows if (g["times_worn"] or 0) == 0][:10]
    cpw = sorted([{"id": g["id"], "name": g["name"], "price_eur": g["price_eur"], "times_worn": g["times_worn"], "cost_per_wear": g["cost_per_wear"]} for g in rows if g["cost_per_wear"] is not None], key=lambda x: x["cost_per_wear"])[:8]
    return {
        "total_garments": len(rows),
        "clean_count": sum(1 for g in rows if g["clean_status"] == "pulito"),
        "laundry_count": sum(1 for g in rows if g["clean_status"] == "lavatrice"),
        "by_category": dict(by_cat),
        "by_color": dict(by_color.most_common(10)),
        "most_worn": most_worn,
        "never_worn": never_worn,
        "cost_per_wear": cpw,
    }


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    sub = subpath or "/"
    conn = ctx["connect_db"]()
    try:
        _init_and_migrate(conn)

        if method == "GET" and sub in ("/", "/summary"):
            tot = int(conn.execute("SELECT COUNT(*) FROM garments WHERE active=1").fetchone()[0])
            clean = int(conn.execute("SELECT COUNT(*) FROM garments WHERE active=1 AND clean_status='pulito'").fetchone()[0])
            return 200, {
                "plugin": "armadio",
                "headline": f"{tot} capi nel guardaroba · {clean} puliti",
                "subline": "Foto Vision & outfit intelligenti",
                "total": tot,
                "clean": clean,
            }

        m_media = re.match(r"^/media/([^/]+)$", sub)
        if method == "GET" and m_media:
            fname = _safe_filename(m_media.group(1))
            if not fname:
                return 400, {"error": "invalid_filename"}
            p = _media_dir() / fname
            if not p.is_file():
                return 404, {"error": "not_found"}
            ctype = "image/png" if fname.endswith(".png") else ("image/webp" if fname.endswith(".webp") else "image/jpeg")
            return 200, {"_raw_bytes": p.read_bytes(), "_content_type": ctype}

        if method == "GET" and sub == "/items":
            cat = (query.get("category") or [""])[0].strip().lower()
            clean = (query.get("clean_status") or [""])[0].strip().lower()
            season = (query.get("season") or [""])[0].strip().lower()
            q = (query.get("q") or [""])[0].strip().lower()
            rows = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1 ORDER BY favorite DESC, id DESC").fetchall()]
            if cat in VALID_CATEGORIES:
                rows = [g for g in rows if g["category"] == cat]
            if clean in VALID_CLEAN:
                rows = [g for g in rows if g["clean_status"] == clean]
            if season:
                rows = [g for g in rows if season in (g.get("seasons") or [])]
            if q:
                rows = [g for g in rows if q in g["name"].lower() or q in (g.get("primary_color") or "").lower() or q in (g.get("subtype") or "").lower()]
            return 200, {"items": rows, "total": len(rows)}

        if method == "POST" and sub == "/items":
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name_required"}
            cat = str(body.get("category") or "base").strip().lower()
            if cat not in VALID_CATEGORIES:
                cat = "base"
            img_fname = None
            b64 = str(body.get("image_base64") or "").strip()
            if b64:
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                try:
                    raw = base64.b64decode(b64)
                    if len(raw) <= 6 * 1024 * 1024:
                        img_fname = f"{uuid.uuid4().hex}.jpg"
                        (_media_dir() / img_fname).write_bytes(raw)
                except Exception:
                    img_fname = None
            seasons = body.get("seasons") if isinstance(body.get("seasons"), list) else ["primavera", "estate", "autunno", "inverno"]
            price_val = body.get("price_eur")
            price = float(price_val) if price_val not in (None, "", "null") else None
            now = mc.utc_now_iso()
            cur = conn.execute(
                """
                INSERT INTO garments(
                    name, category, subtype, primary_color, secondary_color, color_family,
                    pattern, fit, warmth_level, rainproof, windproof, formality, seasons_json,
                    brand, size, price_eur, clean_status, favorite, image_filename, tags_source,
                    rating, notes, active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    name, cat, str(body.get("subtype") or ""), str(body.get("primary_color") or ""),
                    str(body.get("secondary_color") or ""), str(body.get("color_family") or "neutro"),
                    str(body.get("pattern") or "tinta_unita"), str(body.get("fit") or "regular"),
                    max(1, min(5, int(body.get("warmth_level") or 2))),
                    1 if body.get("rainproof") else 0, 1 if body.get("windproof") else 0,
                    max(1, min(4, int(body.get("formality") or 2))),
                    json.dumps(seasons, ensure_ascii=False),
                    str(body.get("brand") or ""), str(body.get("size") or ""), price,
                    str(body.get("clean_status") or "pulito") if body.get("clean_status") in VALID_CLEAN else "pulito",
                    1 if body.get("favorite") else 0, img_fname,
                    str(body.get("tags_source") or "manual"),
                    int(body["rating"]) if body.get("rating") in (1, 2, 3, 4, 5) else None,
                    str(body.get("notes") or ""), now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM garments WHERE id=?", (cur.lastrowid,)).fetchone()
            return 201, {"ok": True, "item": _format_garment(row)}

        m_item = re.match(r"^/items/(\d+)$", sub)
        if m_item:
            gid = int(m_item.group(1))
            row = conn.execute("SELECT * FROM garments WHERE id=?", (gid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                if row["image_filename"]:
                    sf = _safe_filename(row["image_filename"])
                    if sf:
                        (_media_dir() / sf).unlink(missing_ok=True)
                conn.execute("DELETE FROM garments WHERE id=?", (gid,))
                conn.commit()
                return 200, {"ok": True, "deleted": gid}
            if method in ("PATCH", "PUT"):
                clean = body.get("clean_status", row["clean_status"])
                if clean not in VALID_CLEAN:
                    clean = row["clean_status"]
                fav = (1 if body["favorite"] else 0) if "favorite" in body else row["favorite"]
                rating = row["rating"]
                if "rating" in body:
                    rv = body["rating"]
                    rating = None if rv in (None, 0, "") else max(1, min(5, int(rv)))
                name = str(body.get("name") or row["name"]).strip()
                notes = str(body.get("notes") if body.get("notes") is not None else row["notes"])
                conn.execute(
                    "UPDATE garments SET name=?, clean_status=?, favorite=?, rating=?, notes=? WHERE id=?",
                    (name, clean, fav, rating, notes, gid),
                )
                conn.commit()
                return 200, {"ok": True, "item": _format_garment(conn.execute("SELECT * FROM garments WHERE id=?", (gid,)).fetchone())}

        if method == "POST" and sub == "/items/analyze-photo":
            b64 = str(body.get("image_base64") or "").strip()
            if not b64:
                return 400, {"ok": False, "error": "image_base64_required"}
            prompt = (
                "Analizza questo singolo capo d'abbigliamento e rispondi SOLO con JSON valido: "
                '{"name_suggested":"...","category":"base|mid|outer|bottom|shoes|accessory",'
                '"subtype":"...","primary_color":"...","secondary_color":"",'
                '"color_family":"neutro|scuro|chiaro|caldo|freddo","pattern":"tinta_unita|righe|quadri|stampa|fantasia",'
                '"fit":"slim|regular|oversize","warmth_level":2,"rainproof":false,"windproof":false,'
                '"formality":2,"seasons":["primavera","autunno"],"notes_it":"..."}'
            )
            st, res = morning_vision.run_vision_json(ctx["cfg"], b64, prompt, owner="armadio_tag", max_tokens=450)
            if st != 200 or not res.get("ok"):
                err = res.get("error") or "no_vision_model"
                return 200, {"ok": False, "error": err, "message": "Vision locale non disponibile: compila i campi manualmente."}
            return 200, {"ok": True, "tags": res.get("data") or {}}

        if method == "POST" and sub == "/suggest-outfit":
            return 200, _suggest_outfit(conn, body)

        if method == "GET" and sub == "/outfits":
            rows = conn.execute("SELECT * FROM saved_outfits ORDER BY id DESC LIMIT 40").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["garment_ids"] = json.loads(d.pop("garment_ids_json") or "[]")
                out.append(d)
            return 200, {"outfits": out}

        if method == "POST" and sub == "/outfits":
            name = str(body.get("name") or "Outfit salvato").strip()
            gids = body.get("garment_ids") if isinstance(body.get("garment_ids"), list) else []
            now = mc.utc_now_iso()
            cur = conn.execute(
                """
                INSERT INTO saved_outfits(name, occasion, garment_ids_json, season_hint, weather_note, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, str(body.get("occasion") or "quotidiano"), json.dumps(gids), str(body.get("season_hint") or "auto"), str(body.get("weather_note") or ""), str(body.get("source") or "manual"), now),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid}

        if method == "POST" and sub == "/outfits/wear":
            gids = [int(x) for x in (body.get("garment_ids") or []) if str(x).isdigit()]
            outfit_id = body.get("outfit_id")
            mark_status = str(body.get("mark_status") or "").strip().lower()
            today = str(body.get("worn_date") or mc.local_today_str())
            conn.execute(
                "INSERT INTO wear_logs(worn_date, outfit_id, garment_ids_json, occasion, temp_c, notes) VALUES (?, ?, ?, ?, ?, ?)",
                (today, int(outfit_id) if outfit_id else None, json.dumps(gids), str(body.get("occasion") or "quotidiano"), body.get("temp_c"), str(body.get("notes") or "")),
            )
            for gid in gids:
                if mark_status in ("indossato", "lavatrice"):
                    conn.execute("UPDATE garments SET times_worn = times_worn + 1, last_worn_at=?, clean_status=? WHERE id=?", (today, mark_status, gid))
                else:
                    conn.execute("UPDATE garments SET times_worn = times_worn + 1, last_worn_at=? WHERE id=?", (today, gid))
            if outfit_id:
                conn.execute("UPDATE saved_outfits SET times_worn = times_worn + 1 WHERE id=?", (int(outfit_id),))
            conn.commit()
            return 200, {"ok": True, "worn_date": today, "garments_updated": len(gids)}

        if method == "GET" and sub == "/analytics":
            return 200, _compute_analytics(conn)

        return 404, {"error": "not_found"}
    finally:
        conn.close()
