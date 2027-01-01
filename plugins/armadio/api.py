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
CREATE TABLE IF NOT EXISTS user_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    display_name TEXT DEFAULT '',
    height_cm REAL DEFAULT NULL,
    proportions_json TEXT DEFAULT '{}',
    scoring_weights_json TEXT DEFAULT '{"color":0.25,"style":0.25,"occasion":0.20,"season":0.15,"preference":0.15}',
    preferences_json TEXT DEFAULT '{}',
    updated_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS garment_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    garment_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'original',
    filename TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outfit_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    outfit_id INTEGER NOT NULL,
    garment_id INTEGER NOT NULL,
    slot TEXT DEFAULT 'base'
);
CREATE TABLE IF NOT EXISTS avatar_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT 'Principale',
    mode TEXT NOT NULL DEFAULT 'svg',
    height_cm REAL DEFAULT 175,
    proportions_json TEXT DEFAULT '{"shoulders":"normale","waist":"normale","hips":"normale"}',
    photo_path TEXT DEFAULT NULL,
    config_json TEXT DEFAULT '{}',
    is_active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inspirations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT DEFAULT 'Ispirazione',
    image_filename TEXT DEFAULT NULL,
    analysis_json TEXT DEFAULT '{}',
    matched_outfit_id INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vision_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT DEFAULT 'garment',
    ref_id INTEGER DEFAULT NULL,
    result_json TEXT DEFAULT '{}',
    provider_tier TEXT DEFAULT 'algo',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outfit_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    outfit_id INTEGER DEFAULT NULL,
    garment_ids_json TEXT DEFAULT '[]',
    worn_date TEXT NOT NULL,
    period TEXT DEFAULT 'giorno',
    occasion TEXT DEFAULT 'quotidiano',
    weather_json TEXT DEFAULT '{}',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wardrobe_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT DEFAULT 'outfit',
    event_date TEXT NOT NULL,
    title TEXT NOT NULL,
    outfit_id INTEGER DEFAULT NULL,
    payload_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    destination TEXT DEFAULT '',
    start_date TEXT DEFAULT '',
    end_date TEXT DEFAULT '',
    occasions_json TEXT DEFAULT '[]',
    packing_json TEXT DEFAULT '[]',
    outfits_json TEXT DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS style_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    palette_json TEXT DEFAULT '["nero","bianco","blu","grigio","beige"]',
    styles_json TEXT DEFAULT '["casual","smart_casual"]',
    capsule_name TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);
"""

DEFAULT_SCORING_WEIGHTS = {
    "color": 0.25,
    "style": 0.25,
    "occasion": 0.20,
    "season": 0.15,
    "preference": 0.15,
}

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


def _get_scoring_weights(conn: sqlite3.Connection) -> dict[str, float]:
    row = conn.execute("SELECT scoring_weights_json FROM user_profile WHERE id=1").fetchone()
    if row and row["scoring_weights_json"]:
        try:
            raw = json.loads(row["scoring_weights_json"])
            out = {}
            for k, dv in DEFAULT_SCORING_WEIGHTS.items():
                out[k] = max(0.0, float(raw.get(k, dv)))
            s = sum(out.values())
            if s > 0:
                return {k: round(v / s, 4) for k, v in out.items()}
        except Exception:
            pass
    return dict(DEFAULT_SCORING_WEIGHTS)


def _score_outfit_combo(
    items: list[dict[str, Any]],
    *,
    weights: dict[str, float],
    occasion: str = "quotidiano",
    season: str = "auto",
    temp_c: float | None = 18.0,
    rain: bool = False,
) -> dict[str, Any]:
    if not items:
        return {
            "total_score": 0,
            "breakdown": {k: 0 for k in DEFAULT_SCORING_WEIGHTS},
            "weights": weights,
            "notes": ["Seleziona almeno un capo per calcolare il punteggio."],
        }
    eff_season = _infer_season(temp_c, season)
    # 1. Color harmony (0..100)
    fams = [str(g.get("color_family") or "neutro").lower() for g in items]
    neutrals = sum(1 for f in fams if f in ("neutro", "scuro", "chiaro"))
    brights = sum(1 for f in fams if f in ("caldo", "freddo"))
    if brights <= 1:
        color_sc = 92 if neutrals >= 1 else 84
    elif brights == 2:
        color_sc = 74
    else:
        color_sc = 52
    # 2. Style / formality consistency (0..100)
    forms = [int(g.get("formality") or 2) for g in items]
    spread = (max(forms) - min(forms)) if forms else 0
    style_sc = max(45, 96 - spread * 16)
    # 3. Occasion fit (0..100)
    occ_target = {"casa": 1, "sport": 1, "quotidiano": 2, "uscita": 3, "lavoro": 3, "elegante": 4}.get(occasion, 2)
    avg_f = sum(forms) / max(1, len(forms))
    occ_sc = max(40, round(100 - abs(avg_f - occ_target) * 26))
    # 4. Season / weather fit (0..100)
    sea_hits = sum(1 for g in items if eff_season in (g.get("seasons") or []))
    sea_sc = round((sea_hits / max(1, len(items))) * 100)
    if rain and not any(g.get("rainproof") for g in items):
        sea_sc = max(35, sea_sc - 20)
    # 5. Preference (favorites + rating + clean) (0..100)
    fav_hits = sum(1 for g in items if g.get("favorite"))
    clean_hits = sum(1 for g in items if g.get("clean_status") == "pulito")
    pref_sc = min(100, round(58 + (fav_hits / max(1, len(items))) * 28 + (clean_hits / max(1, len(items))) * 14))

    bd = {"color": color_sc, "style": style_sc, "occasion": occ_sc, "season": sea_sc, "preference": pref_sc}
    total = round(sum(bd[k] * weights.get(k, DEFAULT_SCORING_WEIGHTS[k]) for k in DEFAULT_SCORING_WEIGHTS))
    notes = []
    if brights >= 3:
        notes.append("Tanti colori accesi insieme: valuta di bilanciare con un neutro.")
    if spread >= 2:
        notes.append("Contrasto di formalità tra i capi selezionati.")
    if rain and not any(g.get("rainproof") for g in items):
        notes.append("Pioggia prevista: manca un capo impermeabile.")
    if not notes:
        notes.append(f"Combinazione equilibrata per {occasion} ({eff_season}).")
    return {"total_score": total, "breakdown": bd, "weights": weights, "season": eff_season, "notes": notes}


def _read_meteo_weather(day: str = "today") -> dict[str, Any]:
    """Legge meteo in modo fault-isolated dalla cache/DB di meteo_outfit se presente."""
    fallback = {"temp_c": 18.0, "rain": False, "wind": False, "condition": "N/D", "city": "", "source": "fallback"}
    try:
        cache_p = mc.DATA_DIR / "plugins" / "meteo_outfit_cache.json"
        if cache_p.is_file():
            raw = json.loads(cache_p.read_text(encoding="utf-8", errors="ignore"))
            cur = raw.get("tomorrow") if (day == "tomorrow" and isinstance(raw.get("tomorrow"), dict)) else (raw.get("current") or raw)
            temp = cur.get("temp_c") or cur.get("temperature") or cur.get("temp_max")
            if temp is not None:
                return {
                    "temp_c": float(temp),
                    "rain": bool(cur.get("rain") or (float(cur.get("precip_prob") or cur.get("rain_prob") or 0) >= 40)),
                    "wind": bool(cur.get("wind") or (float(cur.get("wind_kmh") or 0) >= 25)),
                    "condition": str(cur.get("condition") or cur.get("summary") or "Stabile"),
                    "city": str(raw.get("city") or cur.get("city") or ""),
                    "source": "meteo_outfit_cache",
                }
    except Exception:
        pass
    return fallback


def _compute_gap_analysis(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1").fetchall()]
    by_cat = Counter(g["category"] for g in rows)
    targets = {"base": 5, "mid": 3, "outer": 2, "bottom": 3, "shoes": 2, "accessory": 2}
    gaps = []
    for cat, target in targets.items():
        have = int(by_cat.get(cat, 0))
        if have < target:
            gaps.append({"category": cat, "have": have, "target": target, "missing": target - have, "priority": "alta" if have == 0 else "media"})
    if not any(g.get("rainproof") for g in rows):
        gaps.append({"category": "outer", "have": 0, "target": 1, "missing": 1, "priority": "alta", "note": "Manca un capo antipioggia"})
    cpw_items = sorted(
        [{"id": g["id"], "name": g["name"], "category": g["category"], "price_eur": g["price_eur"], "times_worn": g["times_worn"], "cost_per_wear": g["cost_per_wear"]}
         for g in rows if g["cost_per_wear"] is not None],
        key=lambda x: x["cost_per_wear"],
    )
    return {
        "total_garments": len(rows),
        "by_category": dict(by_cat),
        "targets": targets,
        "gaps": gaps,
        "cpw_best": cpw_items[:6],
        "cpw_worst": list(reversed(cpw_items[-6:])) if len(cpw_items) > 3 else [],
    }


def _match_inspiration(conn: sqlite3.Connection, elements: list[dict[str, Any]]) -> dict[str, Any]:
    garments = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1").fetchall()]
    matches = []
    used_ids: set[int] = set()
    total_pct = 0
    for el in elements:
        cat = str(el.get("category") or "base").strip().lower()
        col = str(el.get("color") or el.get("primary_color") or "").strip().lower()
        sub = str(el.get("subtype") or el.get("label") or "").strip().lower()
        best = None
        best_sc = -1
        for g in garments:
            if int(g["id"]) in used_ids:
                continue
            sc = 0
            if g["category"] == cat:
                sc += 50
            g_col = str(g.get("primary_color") or "").lower()
            if col and col in g_col:
                sc += 35
            elif col and g.get("color_family") == "neutro":
                sc += 15
            if sub and (sub in g["name"].lower() or sub in str(g.get("subtype") or "").lower()):
                sc += 15
            if sc > best_sc:
                best_sc = sc
                best = g
        pct = min(100, max(0, best_sc)) if best else 0
        total_pct += pct
        if pct >= 80:
            match_status = "corrispondente"
        elif pct >= 55:
            match_status = "simile"
        elif pct >= 35:
            match_status = "alternativa"
        else:
            match_status = "non disponibile"
        if best and pct >= 35:
            used_ids.add(int(best["id"]))
        matches.append({
            "element": el,
            "matched_garment": best if pct >= 35 else None,
            "match_pct": pct,
            "status": match_status,
        })
    avg_pct = round(total_pct / max(1, len(elements))) if elements else 0
    return {"matches": matches, "overall_match_pct": avg_pct}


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

        # ---- v2.1.0 Personal Wardrobe Intelligence endpoints ----
        if method == "GET" and sub == "/scoring-weights":
            return 200, {"ok": True, "weights": _get_scoring_weights(conn)}

        if method in ("PATCH", "PUT") and sub == "/scoring-weights":
            raw = body.get("weights") if isinstance(body.get("weights"), dict) else body
            cur_w = _get_scoring_weights(conn)
            for k in DEFAULT_SCORING_WEIGHTS:
                if k in raw:
                    cur_w[k] = max(0.0, float(raw[k]))
            s = sum(cur_w.values()) or 1.0
            norm_w = {k: round(v / s, 4) for k, v in cur_w.items()}
            now = mc.utc_now_iso()
            conn.execute(
                "INSERT INTO user_profile(id, scoring_weights_json, updated_at) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET scoring_weights_json=excluded.scoring_weights_json, updated_at=excluded.updated_at",
                (json.dumps(norm_w), now),
            )
            conn.commit()
            return 200, {"ok": True, "weights": norm_w}

        if method == "GET" and sub == "/look-today":
            day = (query.get("day") or ["today"])[0].strip().lower()
            occ = (query.get("occasion") or ["quotidiano"])[0].strip().lower()
            weather = _read_meteo_weather(day)
            weights = _get_scoring_weights(conn)
            proposals = []
            excl: list[str] = []
            for idx in range(3):
                res_o = _suggest_outfit(conn, {
                    "occasion": occ,
                    "temp_c": weather["temp_c"],
                    "rain_expected": weather["rain"],
                    "wind_expected": weather["wind"],
                    "exclude_outfit_keys": excl,
                    "mode": "standard" if idx == 0 else ("rotate_forgotten" if idx == 1 else "explore_new"),
                })
                if res_o.get("outfit_key"):
                    excl.append(res_o["outfit_key"])
                sc = _score_outfit_combo(
                    res_o.get("items") or [],
                    weights=weights,
                    occasion=occ,
                    season=res_o.get("season", "auto"),
                    temp_c=weather["temp_c"],
                    rain=weather["rain"],
                )
                proposals.append({**res_o, "score": sc})
            return 200, {
                "ok": True,
                "day": "tomorrow" if day == "tomorrow" else "today",
                "occasion": occ,
                "weather": weather,
                "recommended": proposals[0] if proposals else None,
                "alternatives": proposals[1:],
                "missing_suggestions": (proposals[0].get("missing_suggestions") if proposals else []) or [],
                "weights": weights,
            }

        if method == "POST" and sub == "/outfit/score":
            gids = [int(x) for x in (body.get("garment_ids") or []) if str(x).isdigit()]
            rows = [_format_garment(r) for r in conn.execute("SELECT * FROM garments WHERE active=1").fetchall()]
            chosen = [g for g in rows if int(g["id"]) in gids]
            weights = _get_scoring_weights(conn)
            sc = _score_outfit_combo(
                chosen,
                weights=weights,
                occasion=str(body.get("occasion") or "quotidiano"),
                season=str(body.get("season") or "auto"),
                temp_c=float(body["temp_c"]) if body.get("temp_c") not in (None, "", "null") else 18.0,
                rain=bool(body.get("rain_expected", False)),
            )
            return 200, {"ok": True, **sc}

        if method == "POST" and sub == "/outfit/mark-worn":
            gids = [int(x) for x in (body.get("garment_ids") or []) if str(x).isdigit()]
            outfit_id = int(body["outfit_id"]) if body.get("outfit_id") else None
            worn_date = str(body.get("worn_date") or mc.local_today_str())
            period = str(body.get("period") or "giorno")
            occasion = str(body.get("occasion") or "quotidiano")
            weather_j = json.dumps(body.get("weather") or {}, ensure_ascii=False)
            notes = str(body.get("notes") or "")
            now = mc.utc_now_iso()
            conn.execute(
                "INSERT INTO outfit_history(outfit_id, garment_ids_json, worn_date, period, occasion, weather_json, notes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (outfit_id, json.dumps(gids), worn_date, period, occasion, weather_j, notes, now),
            )
            conn.execute(
                "INSERT INTO wear_logs(worn_date, outfit_id, garment_ids_json, occasion, temp_c, notes) VALUES (?, ?, ?, ?, ?, ?)",
                (worn_date, outfit_id, json.dumps(gids), occasion, (body.get("weather") or {}).get("temp_c"), notes),
            )
            for gid in gids:
                conn.execute("UPDATE garments SET times_worn = times_worn + 1, last_worn_at=? WHERE id=?", (worn_date, gid))
            if outfit_id:
                conn.execute("UPDATE saved_outfits SET times_worn = times_worn + 1 WHERE id=?", (outfit_id,))
            conn.commit()
            return 200, {"ok": True, "worn_date": worn_date, "garments_updated": len(gids)}

        if method == "GET" and sub == "/history":
            rows = conn.execute("SELECT * FROM outfit_history ORDER BY id DESC LIMIT 40").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["garment_ids"] = json.loads(d.pop("garment_ids_json") or "[]")
                d["weather"] = json.loads(d.pop("weather_json") or "{}")
                out.append(d)
            return 200, {"ok": True, "history": out}

        if method == "GET" and sub == "/inspirations":
            rows = conn.execute("SELECT * FROM inspirations ORDER BY id DESC LIMIT 30").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["analysis"] = json.loads(d.pop("analysis_json") or "{}")
                out.append(d)
            return 200, {"ok": True, "inspirations": out}

        if method == "POST" and sub == "/inspirations":
            title = str(body.get("title") or "Ispirazione").strip()
            img_fname = None
            b64 = str(body.get("image_base64") or "").strip()
            if b64:
                raw_b64 = b64.split(",", 1)[1] if "," in b64 else b64
                try:
                    raw = base64.b64decode(raw_b64)
                    if len(raw) <= 6 * 1024 * 1024:
                        img_fname = f"insp_{uuid.uuid4().hex}.jpg"
                        (_media_dir() / img_fname).write_bytes(raw)
                except Exception:
                    img_fname = None
            analysis = body.get("analysis") if isinstance(body.get("analysis"), dict) else {}
            now = mc.utc_now_iso()
            cur = conn.execute(
                "INSERT INTO inspirations(title, image_filename, analysis_json, matched_outfit_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (title, img_fname, json.dumps(analysis, ensure_ascii=False), body.get("matched_outfit_id"), now),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid, "image_filename": img_fname}

        if method == "POST" and sub == "/inspirations/match":
            elements = body.get("elements") if isinstance(body.get("elements"), list) else []
            provider_tier = "algo"
            if not elements and body.get("image_base64"):
                b64 = str(body.get("image_base64"))
                prompt = (
                    "Elenca i capi d'abbigliamento principali in questa foto ispirazione. "
                    'Rispondi SOLO con JSON array: [{"category":"base|mid|outer|bottom|shoes|accessory","color":"...","subtype":"..."}]'
                )
                st_v, res_v = morning_vision.run_vision_prompt(ctx["cfg"], b64, prompt, owner="armadio_insp", max_tokens=400)
                if st_v == 200 and res_v.get("ok") and isinstance(res_v.get("parsed"), list):
                    elements = res_v["parsed"]
                    provider_tier = "pc_llm"
            if not elements:
                elements = [
                    {"category": "outer", "color": "nero", "subtype": "giacca"},
                    {"category": "base", "color": "bianco", "subtype": "t-shirt"},
                    {"category": "bottom", "color": "blu", "subtype": "jeans"},
                    {"category": "shoes", "color": "bianco", "subtype": "sneakers"},
                ]
            res_m = _match_inspiration(conn, elements)
            conn.execute(
                "INSERT INTO vision_analyses(kind, result_json, provider_tier, created_at) VALUES ('inspiration', ?, ?, ?)",
                (json.dumps(res_m, ensure_ascii=False), provider_tier, mc.utc_now_iso()),
            )
            conn.commit()
            return 200, {"ok": True, "provider_tier": provider_tier, **res_m}

        if method == "GET" and sub == "/avatar/profiles":
            rows = conn.execute("SELECT * FROM avatar_profiles ORDER BY is_active DESC, id ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["proportions"] = json.loads(d.pop("proportions_json") or "{}")
                d["config"] = json.loads(d.pop("config_json") or "{}")
                d["is_active"] = bool(d.get("is_active"))
                out.append(d)
            return 200, {"ok": True, "profiles": out}

        if method == "POST" and sub == "/avatar/profiles":
            name = str(body.get("name") or "Profilo").strip()
            mode = "photo" if body.get("mode") == "photo" else "svg"
            height_cm = float(body.get("height_cm") or 175)
            props = body.get("proportions") if isinstance(body.get("proportions"), dict) else {}
            cfg_j = body.get("config") if isinstance(body.get("config"), dict) else {}
            photo_path = None
            b64 = str(body.get("photo_base64") or "").strip()
            if b64:
                raw_b64 = b64.split(",", 1)[1] if "," in b64 else b64
                try:
                    raw = base64.b64decode(raw_b64)
                    if len(raw) <= 6 * 1024 * 1024:
                        photo_path = f"avatar_{uuid.uuid4().hex}.jpg"
                        (_media_dir() / photo_path).write_bytes(raw)
                except Exception:
                    photo_path = None
            if body.get("is_active", True):
                conn.execute("UPDATE avatar_profiles SET is_active=0")
            cur = conn.execute(
                "INSERT INTO avatar_profiles(name, mode, height_cm, proportions_json, photo_path, config_json, is_active, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, mode, height_cm, json.dumps(props, ensure_ascii=False), photo_path, json.dumps(cfg_j, ensure_ascii=False), 1 if body.get("is_active", True) else 0, mc.utc_now_iso()),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid, "photo_path": photo_path}

        m_av = re.match(r"^/avatar/profiles/(\d+)$", sub)
        if m_av and method in ("PATCH", "PUT"):
            aid = int(m_av.group(1))
            row = conn.execute("SELECT * FROM avatar_profiles WHERE id=?", (aid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            photo_path = row["photo_path"]
            if body.get("delete_photo") and photo_path:
                fp = _media_dir() / str(photo_path)
                if fp.is_file():
                    try:
                        fp.unlink()
                    except Exception:
                        pass
                stem = Path(str(photo_path)).stem
                for deriv in _media_dir().glob(f"{stem}*"):
                    try:
                        deriv.unlink()
                    except Exception:
                        pass
                photo_path = None
            b64 = str(body.get("photo_base64") or "").strip()
            if b64:
                raw_b64 = b64.split(",", 1)[1] if "," in b64 else b64
                try:
                    raw = base64.b64decode(raw_b64)
                    if len(raw) <= 6 * 1024 * 1024:
                        new_fn = f"avatar_{uuid.uuid4().hex}.jpg"
                        (_media_dir() / new_fn).write_bytes(raw)
                        if photo_path:
                            old_fp = _media_dir() / str(photo_path)
                            if old_fp.is_file():
                                try:
                                    old_fp.unlink()
                                except Exception:
                                    pass
                        photo_path = new_fn
                except Exception:
                    pass
            if body.get("is_active"):
                conn.execute("UPDATE avatar_profiles SET is_active=0")
            new_mode = "photo" if (body.get("mode", row["mode"]) == "photo" and photo_path) else ("svg" if body.get("delete_photo") else ("photo" if body.get("mode", row["mode"]) == "photo" else "svg"))
            conn.execute(
                "UPDATE avatar_profiles SET name=?, mode=?, height_cm=?, proportions_json=?, photo_path=?, config_json=?, is_active=? WHERE id=?",
                (
                    str(body.get("name") or row["name"]),
                    new_mode,
                    float(body.get("height_cm", row["height_cm"] or 175)),
                    json.dumps(body["proportions"], ensure_ascii=False) if isinstance(body.get("proportions"), dict) else row["proportions_json"],
                    photo_path,
                    json.dumps(body["config"], ensure_ascii=False) if isinstance(body.get("config"), dict) else row["config_json"],
                    1 if body.get("is_active", row["is_active"]) else 0,
                    aid,
                ),
            )
            conn.commit()
            return 200, {"ok": True, "id": aid, "photo_path": photo_path, "mode": new_mode}

        if m_av and method == "DELETE":
            aid = int(m_av.group(1))
            row = conn.execute("SELECT * FROM avatar_profiles WHERE id=?", (aid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            deleted_files = 0
            pp = row["photo_path"]
            if pp:
                stem = Path(str(pp)).stem
                for f in list(_media_dir().glob(f"{stem}*")):
                    try:
                        f.unlink()
                        deleted_files += 1
                    except Exception:
                        pass
            conn.execute("DELETE FROM avatar_profiles WHERE id=?", (aid,))
            conn.commit()
            return 200, {"ok": True, "deleted_id": aid, "deleted_files": deleted_files}

        if method == "GET" and sub == "/trips":
            rows = conn.execute("SELECT * FROM trips ORDER BY id DESC LIMIT 30").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["occasions"] = json.loads(d.pop("occasions_json") or "[]")
                d["packing"] = json.loads(d.pop("packing_json") or "[]")
                d["outfits"] = json.loads(d.pop("outfits_json") or "[]")
                out.append(d)
            return 200, {"ok": True, "trips": out}

        if method == "POST" and sub == "/trips":
            nm = str(body.get("name") or "Viaggio").strip()
            cur = conn.execute(
                "INSERT INTO trips(name, destination, start_date, end_date, occasions_json, packing_json, outfits_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    nm, str(body.get("destination") or ""), str(body.get("start_date") or ""), str(body.get("end_date") or ""),
                    json.dumps(body.get("occasions") or [], ensure_ascii=False),
                    json.dumps(body.get("packing") or [], ensure_ascii=False),
                    json.dumps(body.get("outfits") or [], ensure_ascii=False),
                    mc.utc_now_iso(),
                ),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid}

        m_trip = re.match(r"^/trips/(\d+)$", sub)
        if m_trip and method in ("PATCH", "PUT"):
            tid = int(m_trip.group(1))
            row = conn.execute("SELECT * FROM trips WHERE id=?", (tid,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            conn.execute(
                "UPDATE trips SET name=?, destination=?, start_date=?, end_date=?, occasions_json=?, packing_json=?, outfits_json=? WHERE id=?",
                (
                    str(body.get("name", row["name"])),
                    str(body.get("destination", row["destination"] or "")),
                    str(body.get("start_date", row["start_date"] or "")),
                    str(body.get("end_date", row["end_date"] or "")),
                    json.dumps(body["occasions"], ensure_ascii=False) if isinstance(body.get("occasions"), list) else row["occasions_json"],
                    json.dumps(body["packing"], ensure_ascii=False) if isinstance(body.get("packing"), list) else row["packing_json"],
                    json.dumps(body["outfits"], ensure_ascii=False) if isinstance(body.get("outfits"), list) else row["outfits_json"],
                    tid,
                ),
            )
            conn.commit()
            return 200, {"ok": True, "id": tid}

        if method == "GET" and sub == "/gap-analysis":
            return 200, {"ok": True, **_compute_gap_analysis(conn)}

        if method == "GET" and sub == "/style-profile":
            r = conn.execute("SELECT * FROM style_profile WHERE id=1").fetchone()
            if not r:
                return 200, {"ok": True, "profile": {"palette": ["nero", "bianco", "blu", "grigio", "beige"], "styles": ["casual", "smart_casual"], "capsule_name": "", "notes": ""}}
            return 200, {"ok": True, "profile": {
                "palette": json.loads(r["palette_json"] or "[]"),
                "styles": json.loads(r["styles_json"] or "[]"),
                "capsule_name": r["capsule_name"] or "",
                "notes": r["notes"] or "",
            }}

        if method in ("PATCH", "PUT") and sub == "/style-profile":
            conn.execute(
                "INSERT INTO style_profile(id, palette_json, styles_json, capsule_name, notes, updated_at) VALUES (1, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET palette_json=excluded.palette_json, styles_json=excluded.styles_json, "
                "capsule_name=excluded.capsule_name, notes=excluded.notes, updated_at=excluded.updated_at",
                (
                    json.dumps(body.get("palette") or ["nero", "bianco", "blu"], ensure_ascii=False),
                    json.dumps(body.get("styles") or ["casual"], ensure_ascii=False),
                    str(body.get("capsule_name") or ""),
                    str(body.get("notes") or ""),
                    mc.utc_now_iso(),
                ),
            )
            conn.commit()
            return 200, {"ok": True}

        if method == "GET" and sub == "/events":
            rows = conn.execute("SELECT * FROM wardrobe_events ORDER BY event_date DESC, id DESC LIMIT 40").fetchall()
            return 200, {"ok": True, "events": [{**dict(r), "payload": json.loads(r["payload_json"] or "{}")} for r in rows]}

        if method == "POST" and sub == "/events":
            title = str(body.get("title") or "Evento").strip()
            ed = str(body.get("event_date") or mc.local_today_str())
            cur = conn.execute(
                "INSERT INTO wardrobe_events(event_type, event_date, title, outfit_id, payload_json) VALUES (?, ?, ?, ?, ?)",
                (str(body.get("event_type") or "outfit"), ed, title, body.get("outfit_id"), json.dumps(body.get("payload") or {}, ensure_ascii=False)),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid}

        m_gimgs = re.match(r"^/items/(\d+)/images$", sub)
        if m_gimgs:
            gid = int(m_gimgs.group(1))
            if method == "GET":
                rows = conn.execute("SELECT * FROM garment_images WHERE garment_id=? ORDER BY id DESC", (gid,)).fetchall()
                return 200, {"ok": True, "images": [dict(r) for r in rows]}
            if method == "POST":
                b64 = str(body.get("image_base64") or "").strip()
                kind = str(body.get("kind") or "original")
                if kind not in ("original", "cutout", "mask", "thumb", "avatar_asset"):
                    kind = "original"
                if not b64:
                    return 400, {"ok": False, "error": "image_base64_required"}
                raw_b64 = b64.split(",", 1)[1] if "," in b64 else b64
                raw = base64.b64decode(raw_b64)
                fn = f"g{gid}_{uuid.uuid4().hex[:10]}.jpg"
                (_media_dir() / fn).write_bytes(raw)
                cur = conn.execute(
                    "INSERT INTO garment_images(garment_id, kind, filename, created_at) VALUES (?, ?, ?, ?)",
                    (gid, kind, fn, mc.utc_now_iso()),
                )
                conn.commit()
                return 201, {"ok": True, "id": cur.lastrowid, "filename": fn, "kind": kind}

        return 404, {"error": "not_found"}
    finally:
        conn.close()
