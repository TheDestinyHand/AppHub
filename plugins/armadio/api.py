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


def _parse_outfit_prompt(prompt_text: str, garments: list[dict[str, Any]]) -> dict[str, Any]:
    raw = str(prompt_text or "").strip()
    low = raw.lower()
    tags: list[str] = []
    out: dict[str, Any] = {
        "occasion": None,
        "rain": None,
        "wind": None,
        "temp_c": None,
        "wanted_colors": [],
        "avoid_colors": [],
        "mode": None,
        "pinned_ids": [],
        "tags": tags,
    }
    if not raw:
        return out

    occ_map = [
        ("elegante", ("elegant", "serata importante", "matrimoni", "cerimoni", "formale")),
        ("lavoro", ("lavor", "uffici", "riunion", "call", "client")),
        ("sport", ("sport", "palestr", "corsa", "allenament", "bici")),
        ("casa", ("casa", "divan", "relax", "smart working")),
        ("uscita", ("cena", "aperitiv", "stasera", "serata", "uscit", "bar", "ristorant")),
    ]
    for occ, kws in occ_map:
        if any(k in low for k in kws):
            out["occasion"] = occ
            tags.append(f"Occasione: {occ}")
            break

    if any(k in low for k in ("piove", "pioggia", "acquazzon", "umido")):
        out["rain"] = True
        tags.append("Clima: pioggia")
    if any(k in low for k in ("vento", "ventos")):
        out["wind"] = True
        tags.append("Clima: vento")
    if any(k in low for k in ("freddo", "gelo", "inverno")):
        out["temp_c"] = 8.0
        tags.append("Clima: freddo")
    elif any(k in low for k in ("caldo", "estate", "afa")):
        out["temp_c"] = 27.0
        tags.append("Clima: caldo")

    if any(k in low for k in ("dimenticat", "mai messo", "non metto mai", "poco usato")):
        out["mode"] = "rotate_forgotten"
        tags.append("Modalità: dimenticati")
    elif any(k in low for k in ("diverso", "nuovo", "novità", "cambiare", "provare qualcosa")):
        out["mode"] = "explore_new"
        tags.append("Modalità: novità")

    colors = ("nero", "bianco", "blu", "grigio", "verde", "rosso", "beige", "marrone", "giallo", "azzurro", "bordeaux", "kaki")
    for col in colors:
        stem = col[:-1] if len(col) > 4 else col
        if re.search(rf"\b(?:niente|senza|evita|no)\s+{stem}\w*", low):
            out["avoid_colors"].append(col)
            tags.append(f"Evita: {col}")
        elif re.search(rf"\b(?:col|con|in|sul|di)\s+{stem}\w*", low) or re.search(rf"\b{stem}[oaie]\b", low):
            if col not in out["avoid_colors"]:
                out["wanted_colors"].append(col)
                tags.append(f"Colore: {col}")

    # Match diretto/fuzzy sui nomi dei capi già in armadio
    for g in garments:
        gn = str(g.get("name") or "").strip().lower()
        if len(gn) >= 4 and gn in low:
            out["pinned_ids"].append(int(g["id"]))
            tags.append(f"Capo: {g['name']}")
    return out


CAPSULE_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "casual_neutro": [
        {"name": "T-shirt bianca cotone", "category": "base", "primary_color": "bianco", "color_family": "neutro", "warmth_level": 1, "formality": 1},
        {"name": "T-shirt nera cotone", "category": "base", "primary_color": "nero", "color_family": "neutro", "warmth_level": 1, "formality": 2},
        {"name": "T-shirt grigia melange", "category": "base", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 1, "formality": 1},
        {"name": "Polo blu scuro", "category": "base", "primary_color": "blu", "color_family": "scuro", "warmth_level": 2, "formality": 2},
        {"name": "Felpa girocollo grigia", "category": "mid", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 3, "formality": 1},
        {"name": "Maglione blu navy", "category": "mid", "primary_color": "blu", "color_family": "scuro", "warmth_level": 4, "formality": 3},
        {"name": "Giacca antipioggia nera", "category": "outer", "primary_color": "nero", "color_family": "scuro", "warmth_level": 3, "rainproof": True, "windproof": True, "formality": 2},
        {"name": "Giubbino denim", "category": "outer", "primary_color": "blu", "color_family": "neutro", "warmth_level": 3, "formality": 2},
        {"name": "Jeans blu regular", "category": "bottom", "primary_color": "blu", "color_family": "neutro", "warmth_level": 3, "formality": 2},
        {"name": "Chino beige", "category": "bottom", "primary_color": "beige", "color_family": "chiaro", "warmth_level": 2, "formality": 3},
        {"name": "Sneakers bianche", "category": "shoes", "primary_color": "bianco", "color_family": "neutro", "warmth_level": 2, "formality": 2},
        {"name": "Sneakers scure", "category": "shoes", "primary_color": "nero", "color_family": "scuro", "warmth_level": 3, "formality": 2},
    ],
    "ufficio_smart": [
        {"name": "Camicia bianca oxford", "category": "base", "primary_color": "bianco", "color_family": "chiaro", "warmth_level": 2, "formality": 3},
        {"name": "Camicia azzurra", "category": "base", "primary_color": "azzurro", "color_family": "chiaro", "warmth_level": 2, "formality": 3},
        {"name": "Maglia girocollo nera fine", "category": "base", "primary_color": "nero", "color_family": "scuro", "warmth_level": 2, "formality": 3},
        {"name": "Maglione merino grigio", "category": "mid", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 3, "formality": 3},
        {"name": "Cardigan blu scuro", "category": "mid", "primary_color": "blu", "color_family": "scuro", "warmth_level": 3, "formality": 3},
        {"name": "Blazer blu navy", "category": "outer", "primary_color": "blu", "color_family": "scuro", "warmth_level": 3, "formality": 4},
        {"name": "Trench impermeabile beige", "category": "outer", "primary_color": "beige", "color_family": "chiaro", "warmth_level": 3, "rainproof": True, "windproof": True, "formality": 4},
        {"name": "Pantalone chino grigio", "category": "bottom", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 3, "formality": 3},
        {"name": "Pantalone blu sartoriale", "category": "bottom", "primary_color": "blu", "color_family": "scuro", "warmth_level": 3, "formality": 4},
        {"name": "Stringate / mocassini marroni", "category": "shoes", "primary_color": "marrone", "color_family": "neutro", "warmth_level": 3, "formality": 4},
        {"name": "Sneakers minimal bianche", "category": "shoes", "primary_color": "bianco", "color_family": "neutro", "warmth_level": 2, "formality": 3},
    ],
    "sport_essenziale": [
        {"name": "Maglia tecnica nera", "category": "base", "primary_color": "nero", "color_family": "scuro", "warmth_level": 1, "formality": 1},
        {"name": "Maglia tecnica grigia", "category": "base", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 1, "formality": 1},
        {"name": "Canotta sportiva blu", "category": "base", "primary_color": "blu", "color_family": "neutro", "warmth_level": 1, "formality": 1},
        {"name": "Felpa sportiva zip", "category": "mid", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 3, "formality": 1},
        {"name": "Giacca antivento corsa", "category": "outer", "primary_color": "verde", "color_family": "freddo", "warmth_level": 2, "rainproof": True, "windproof": True, "formality": 1},
        {"name": "Pantaloncini palestra neri", "category": "bottom", "primary_color": "nero", "color_family": "scuro", "warmth_level": 1, "formality": 1},
        {"name": "Joggers cotone grigi", "category": "bottom", "primary_color": "grigio", "color_family": "neutro", "warmth_level": 3, "formality": 1},
        {"name": "Scarpe da corsa / training", "category": "shoes", "primary_color": "nero", "color_family": "scuro", "warmth_level": 2, "formality": 1},
    ],
}


def _suggest_outfit(conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    from datetime import date, timedelta
    all_rows = conn.execute("SELECT * FROM garments WHERE active=1").fetchall()
    all_garments = [_format_garment(r) for r in all_rows]

    prompt_text = str(body.get("prompt_text") or "").strip()
    parsed = _parse_outfit_prompt(prompt_text, all_garments)

    occasion = str(parsed["occasion"] or body.get("occasion") or "quotidiano").strip().lower()
    temp_raw = body.get("target_temp_c")
    temp_c = float(parsed["temp_c"] if parsed["temp_c"] is not None else (temp_raw if temp_raw not in (None, "", "null") else 18.0))
    rain = bool(parsed["rain"] if parsed["rain"] is not None else body.get("rain_expected", False))
    wind = bool(parsed["wind"] if parsed["wind"] is not None else body.get("wind_expected", False))
    mode = str(parsed["mode"] or body.get("mode") or "standard").strip().lower()
    only_clean = bool(body.get("only_clean", False))
    season = _infer_season(temp_c, str(body.get("season") or "auto"))
    exclude_keys = set(str(x) for x in (body.get("exclude_outfit_keys") or []))
    avoid_colors = set(parsed["avoid_colors"])
    wanted_colors = set(parsed["wanted_colors"])
    pinned_ids = set(parsed["pinned_ids"])

    # Cooldown combo recenti (ultimi 14 giorni)
    cutoff_14 = (date.today() - timedelta(days=14)).isoformat()
    cutoff_21 = (date.today() - timedelta(days=21)).isoformat()
    recent_combos: set[str] = set()
    for wl in conn.execute("SELECT garment_ids_json FROM wear_logs WHERE worn_date >= ?", (cutoff_14,)).fetchall():
        try:
            ids = sorted(int(x) for x in json.loads(wl["garment_ids_json"] or "[]"))
            if ids:
                recent_combos.add(",".join(str(i) for i in ids))
        except Exception:
            pass

    occ_formality = {
        "casa": (1, 2),
        "sport": (1, 1),
        "quotidiano": (1, 3),
        "uscita": (2, 4),
        "lavoro": (2, 4),
        "elegante": (3, 4),
    }
    f_min, f_max = occ_formality.get(occasion, (1, 4))

    # Zero attrito bucato: di default esclude solo "lavatrice"
    if only_clean:
        garments = [g for g in all_garments if g.get("clean_status") == "pulito"]
    else:
        garments = [g for g in all_garments if g.get("clean_status") != "lavatrice"]

    def _color_match(g: dict[str, Any], col_set: set[str]) -> bool:
        if not col_set:
            return False
        pc = str(g.get("primary_color") or "").lower()
        nm = str(g.get("name") or "").lower()
        return any((c[:-1] if len(c) > 4 else c) in pc or (c[:-1] if len(c) > 4 else c) in nm for c in col_set)

    def _eligible(g: dict[str, Any], cat: str) -> bool:
        if g["category"] != cat:
            return False
        if avoid_colors and _color_match(g, avoid_colors):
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
        pinned_cat = [g for g in garments if g["category"] == cat and int(g["id"]) in pinned_ids]
        if pinned_cat:
            return pinned_cat[0]
        pool = [g for g in garments if _eligible(g, cat)]
        if not pool:
            pool = [g for g in garments if g["category"] == cat and not (avoid_colors and _color_match(g, avoid_colors))]
        if not pool:
            pool = [g for g in garments if g["category"] == cat]
        if not pool:
            return None
        scored = []
        for g in pool:
            sc = _score_color(chosen, g)
            if g.get("favorite"):
                sc += 0.6
            if wanted_colors and _color_match(g, wanted_colors):
                sc += 2.6
            # Bonus anti-abbandono per capi dimenticati (>21 gg o mai messi)
            worn_n = int(g.get("times_worn") or 0)
            lw = str(g.get("last_worn_at") or "")
            if mode in ("explore_new", "rotate_forgotten"):
                if worn_n == 0:
                    sc += 3.2
                elif lw and lw[:10] < cutoff_21:
                    sc += 2.2
            else:
                if worn_n == 0:
                    sc += 0.8
            if require_weather:
                if rain and g.get("rainproof"):
                    sc += 3.0
                if wind and g.get("windproof"):
                    sc += 2.0
                target_w = 5 if temp_c < 6 else (4 if temp_c < 12 else (3 if temp_c < 17 else 2))
                sc -= abs(int(g.get("warmth_level") or 2) - target_w) * 0.5
            sc += random.uniform(0.0, 1.8)
            scored.append((sc, g))
        scored.sort(key=lambda x: -x[0])
        return scored[0][1]

    best_items: list[dict[str, Any]] = []
    missing: list[str] = []
    outfit_key = ""
    cooldown_avoided = 0
    for _ in range(10):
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
        if key in recent_combos:
            cooldown_avoided += 1
            best_items = chosen
            outfit_key = key
            continue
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
    if mode == "rotate_forgotten":
        rationale += " dando priorità a capi poco usati"
    elif mode == "explore_new":
        rationale += " esplorando combinazioni diverse dal solito"
    rationale += "."
    if cooldown_avoided > 0:
        rationale += f" Evitate {cooldown_avoided} combo già indossate negli ultimi 14 gg."

    return {
        "ok": True,
        "outfit_key": outfit_key,
        "occasion": occasion,
        "season": season,
        "mode": mode,
        "target_temp_c": temp_c,
        "items": best_items,
        "rationale_it": rationale,
        "interpretation_tags": parsed["tags"],
        "cooldown_avoided_count": cooldown_avoided,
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

        if method == "GET" and sub == "/weekly-challenge":
            rows = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1 AND clean_status != 'lavatrice'").fetchall()]
            if not rows:
                return 200, {"ok": True, "challenge": None}
            rows.sort(key=lambda g: (int(g.get("times_worn") or 0), str(g.get("last_worn_at") or ""), int(g["id"])))
            week_idx = int(mc.local_today_str().replace("-", "")) // 7
            hero = rows[week_idx % min(len(rows), 5)]
            others = [g for g in rows if g["id"] != hero["id"] and g["category"] != hero["category"]]
            pairings = []
            for p_i in range(2):
                cand = [hero]
                seen_c = {hero["category"]}
                shuffled = list(others)
                random.Random(week_idx + p_i * 17).shuffle(shuffled)
                for g in shuffled:
                    if g["category"] not in seen_c and g["category"] in ("base", "mid", "outer", "bottom", "shoes"):
                        cand.append(g)
                        seen_c.add(g["category"])
                if len(cand) >= 2:
                    pairings.append(cand)
            return 200, {"ok": True, "challenge": {"hero": hero, "pairings": pairings}}

        if method == "POST" and sub == "/outfits/swap-piece":
            replace_id = int(body.get("replace_id") or 0)
            current_ids = [int(x) for x in (body.get("current_ids") or []) if str(x).isdigit()]
            rows = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1 AND clean_status != 'lavatrice'").fetchall()]
            old_item = next((g for g in rows if int(g["id"]) == replace_id), None)
            if not old_item:
                return 404, {"ok": False, "error": "garment_not_found"}
            pool = [g for g in rows if g["category"] == old_item["category"] and int(g["id"]) not in current_ids]
            if not pool:
                return 200, {"ok": False, "error": "no_alternative", "message": "Nessun altro capo alternativo in questa categoria."}
            pool.sort(key=lambda g: (int(g.get("times_worn") or 0), random.random()))
            return 200, {"ok": True, "replaced_id": replace_id, "new_item": pool[0]}

        if method == "POST" and sub == "/seed-capsule":
            tpl_id = str(body.get("template") or "casual_neutro").strip()
            items_tpl = CAPSULE_TEMPLATES.get(tpl_id)
            if not items_tpl:
                return 400, {"ok": False, "error": "unknown_template", "available": list(CAPSULE_TEMPLATES.keys())}
            existing = {str(r["name"]).strip().lower() for r in conn.execute("SELECT name FROM garments WHERE active=1").fetchall()}
            now = mc.utc_now_iso()
            added = 0
            for it in items_tpl:
                if it["name"].lower() in existing:
                    continue
                conn.execute(
                    """
                    INSERT INTO garments(name, category, primary_color, color_family, warmth_level, rainproof, windproof, formality, clean_status, tags_source, active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pulito', 'capsule_template', 1, ?)
                    """,
                    (
                        it["name"], it["category"], it.get("primary_color", ""), it.get("color_family", "neutro"),
                        int(it.get("warmth_level", 2)), 1 if it.get("rainproof") else 0, 1 if it.get("windproof") else 0,
                        int(it.get("formality", 2)), now,
                    ),
                )
                existing.add(it["name"].lower())
                added += 1
            conn.commit()
            return 201, {"ok": True, "template": tpl_id, "added": added}

        if method == "POST" and sub == "/items/bulk":
            items_in = body.get("items") if isinstance(body.get("items"), list) else []
            existing = {str(r["name"]).strip().lower() for r in conn.execute("SELECT name FROM garments WHERE active=1").fetchall()}
            now = mc.utc_now_iso()
            saved = 0
            skipped = 0
            for it in items_in[:40]:
                if not isinstance(it, dict):
                    continue
                nm = str(it.get("name") or it.get("name_suggested") or "").strip()
                if not nm:
                    continue
                if nm.lower() in existing:
                    skipped += 1
                    continue
                cat = str(it.get("category") or "base").strip().lower()
                if cat not in VALID_CATEGORIES:
                    cat = "base"
                img_fname = None
                b64 = str(it.get("image_base64") or "").strip()
                if b64:
                    if "," in b64:
                        b64 = b64.split(",", 1)[1]
                    try:
                        raw = base64.b64decode(b64)
                        if len(raw) <= 4 * 1024 * 1024:
                            img_fname = f"{uuid.uuid4().hex}.jpg"
                            (_media_dir() / img_fname).write_bytes(raw)
                    except Exception:
                        img_fname = None
                conn.execute(
                    """
                    INSERT INTO garments(name, category, subtype, primary_color, color_family, warmth_level, formality, clean_status, image_filename, tags_source, active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pulito', ?, ?, 1, ?)
                    """,
                    (
                        nm, cat, str(it.get("subtype") or ""), str(it.get("primary_color") or ""),
                        str(it.get("color_family") or "neutro"), max(1, min(5, int(it.get("warmth_level") or 2))),
                        max(1, min(4, int(it.get("formality") or 2))), img_fname,
                        str(it.get("tags_source") or "video_scan"), now,
                    ),
                )
                existing.add(nm.lower())
                saved += 1
            conn.commit()
            return 201, {"ok": True, "saved": saved, "skipped": skipped}

        if method == "POST" and sub == "/items/analyze-batch":
            frames = body.get("frames") if isinstance(body.get("frames"), list) else []
            if not frames:
                return 400, {"ok": False, "error": "frames_required", "items": []}
            v_status = morning_vision.get_vision_status(ctx["cfg"])
            existing = {str(r["name"]).strip().lower() for r in conn.execute("SELECT name FROM garments WHERE active=1").fetchall()}
            extracted: list[dict[str, Any]] = []
            vision_used = bool(v_status.get("files_found"))
            for idx, fr in enumerate(frames[:12]):
                b64 = fr.get("dataUrl") if isinstance(fr, dict) else str(fr)
                if not b64:
                    continue
                if vision_used:
                    prompt = (
                        "Identifica tutti i capi d'abbigliamento distinti visibili in questo frame (ignora sfondi). "
                        'Rispondi SOLO con JSON array: [{"name_suggested":"...","category":"base|mid|outer|bottom|shoes|accessory",'
                        '"subtype":"...","primary_color":"...","color_family":"neutro|scuro|chiaro|caldo|freddo","warmth_level":2,"formality":2}]'
                    )
                    st_v, res_v = morning_vision.run_vision_prompt(ctx["cfg"], b64, prompt, owner="armadio_batch", max_tokens=500)
                    if st_v == 200 and res_v.get("ok") and isinstance(res_v.get("parsed"), list):
                        for cand in res_v["parsed"]:
                            if isinstance(cand, dict) and cand.get("name_suggested"):
                                nm = str(cand["name_suggested"]).strip()
                                extracted.append({**cand, "name_suggested": nm, "duplicate": nm.lower() in existing, "frame_idx": idx, "image_base64": b64})
                        continue
                # Fallback pulito senza Vision: prepara il frame per etichettatura rapida in blocco
                extracted.append({
                    "name_suggested": f"Capo da video #{idx + 1}",
                    "category": "base",
                    "primary_color": "",
                    "color_family": "neutro",
                    "warmth_level": 2,
                    "formality": 2,
                    "duplicate": False,
                    "frame_idx": idx,
                    "image_base64": b64,
                })
            return 200, {
                "ok": True,
                "vision_used": vision_used,
                "reason": "" if vision_used else "no_vision_model",
                "items": extracted,
            }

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
