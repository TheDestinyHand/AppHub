"""
Plugin autonomo `meteo_outfit` — Meteo giornaliero, Fasce orarie, Outfit adattivo & Check specchio Vision.
DB dedicato: `data/plugins/meteo_outfit.db`.
Posizione MAI cablata: salvata in `config.json` -> `meteo` (`location_name`, `lat`, `lon`, `timezone`, `cache_ttl_min`).
Vision: riusa `llama.exe` (porta 8081) + `mc.ModelSemaphore` con fallback pulito `no_vision_model`.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_llm

WIN_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _active_config_path() -> Path:
    """Risolve sempre config.json dalla data-dir attiva (con fallback compatibile PC)."""
    cand = mc.CONFIG_PATH
    if cand.is_file():
        return cand
    data_cfg = mc.DATA_DIR / "config.json"
    if data_cfg.is_file() or mc.DATA_DIR != (mc.BASE_DIR / "data"):
        return data_cfg
    base_cfg = mc.BASE_DIR / "config.json"
    if base_cfg.is_file():
        return base_cfg
    return data_cfg

WEIGHT_LABELS = {
    1: "Leggerissimo",
    2: "Leggero",
    3: "Medio",
    4: "Pesante",
    5: "Invernale forte",
}

WMO_IT = {
    0: ("Sereno", "sun"),
    1: ("Prevalentemente sereno", "sun"),
    2: ("Parzialmente nuvoloso", "partly"),
    3: ("Nuvoloso", "cloud"),
    45: ("Nebbia", "cloud"),
    48: ("Nebbia con brina", "cloud"),
    51: ("Pioviggine leggera", "rain"),
    53: ("Pioviggine moderata", "rain"),
    55: ("Pioviggine intensa", "rain"),
    61: ("Pioggia debole", "rain"),
    63: ("Pioggia moderata", "rain"),
    65: ("Pioggia forte", "rain"),
    71: ("Neve leggera", "snow"),
    73: ("Neve moderata", "snow"),
    75: ("Neve forte", "snow"),
    80: ("Rovesci deboli", "rain"),
    81: ("Rovesci moderati", "rain"),
    82: ("Rovesci forti", "rain"),
    95: ("Temporale", "storm"),
    96: ("Temporale con grandine", "storm"),
    99: ("Temporale forte", "storm"),
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS geocode_cache (
    query_norm TEXT PRIMARY KEY,
    results_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weather_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    location_name TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outfit_recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rec_date TEXT NOT NULL,
    period TEXT NOT NULL,
    temp_c REAL NOT NULL,
    apparent_temp_c REAL NOT NULL,
    rain_prob_pct REAL NOT NULL DEFAULT 0,
    wind_kmh REAL NOT NULL DEFAULT 0,
    humidity_pct REAL NOT NULL DEFAULT 0,
    thermal_swing_c REAL NOT NULL DEFAULT 0,
    weight_level INTEGER NOT NULL,
    weight_label TEXT NOT NULL,
    composition_json TEXT NOT NULL,
    notes_it TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outfit_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recommendation_id INTEGER DEFAULT NULL,
    feedback_date TEXT NOT NULL,
    period TEXT NOT NULL DEFAULT 'giornata',
    perceived_temp_c REAL DEFAULT NULL,
    weight_level_suggested INTEGER DEFAULT NULL,
    thermal_feeling TEXT NOT NULL DEFAULT 'perfetto',
    rating INTEGER DEFAULT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_thermal_profile (
    key TEXT PRIMARY KEY,
    value REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS wardrobe_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    layer TEXT NOT NULL DEFAULT 'mid',
    warmth_level INTEGER NOT NULL DEFAULT 3,
    rainproof INTEGER NOT NULL DEFAULT 0,
    color TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS mirror_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    period TEXT NOT NULL DEFAULT 'adesso',
    weather_context_json TEXT NOT NULL,
    verdict TEXT NOT NULL,
    analysis_json TEXT NOT NULL
);
"""


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS saved_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            country TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS travel_cache (
            cache_key TEXT PRIMARY KEY,
            fetched_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        )
        """
    )
    conn.execute("INSERT OR IGNORE INTO user_thermal_profile(key, value) VALUES ('personal_temp_offset_c', 0.0)")
    conn.execute("INSERT OR IGNORE INTO user_thermal_profile(key, value) VALUES ('rain_sensitivity', 1.0)")
    conn.execute("INSERT OR IGNORE INTO user_thermal_profile(key, value) VALUES ('wind_sensitivity', 1.0)")
    conn.commit()


def _match_armadio_garments(temp_c: float, rain_prob: float, wind_kmh: float) -> list[dict[str, Any]]:
    """Legge in sola lettura i capi puliti da armadio.db se il plugin è active (fault-isolated)."""
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        ar = plugs.get("armadio")
        if not ar or ar.get("season_status") != "active":
            return []
        db_p = mc.DATA_DIR / "plugins" / "armadio.db"
        if not db_p.is_file():
            return []
        con = sqlite3.connect(f"file:{db_p.resolve().as_posix()}?mode=ro", uri=True, timeout=3.0)
        con.row_factory = sqlite3.Row
        try:
            rows = [dict(r) for r in con.execute("SELECT id, name, category, primary_color, image_filename, warmth_level, rainproof, windproof FROM garments WHERE active=1 AND clean_status='pulito'").fetchall()]
        finally:
            con.close()
        if not rows:
            return []
        target_w = 5 if temp_c < 6 else (4 if temp_c < 12 else (3 if temp_c < 17 else 2))
        rain = rain_prob >= 45
        wind = wind_kmh >= 25
        picked: list[dict[str, Any]] = []
        for cat in ("base", "mid", "outer", "bottom", "shoes"):
            if cat == "mid" and temp_c > 19:
                continue
            if cat == "outer" and temp_c > 16 and not rain and not wind:
                continue
            pool = [r for r in rows if r["category"] == cat]
            if not pool:
                continue
            pool.sort(key=lambda g: (
                -(3 if (cat == "outer" and rain and g.get("rainproof")) else 0)
                -(2 if (cat == "outer" and wind and g.get("windproof")) else 0)
                + abs(int(g.get("warmth_level") or 2) - target_w)
            ))
            picked.append(pool[0])
        return picked
    except Exception:
        return []


def _get_profile(conn: sqlite3.Connection) -> dict[str, float]:
    rows = conn.execute("SELECT key, value FROM user_thermal_profile").fetchall()
    prof = {"personal_temp_offset_c": 0.0, "rain_sensitivity": 1.0, "wind_sensitivity": 1.0}
    for r in rows:
        prof[r["key"]] = float(r["value"])
    return prof


def _wmo_info(code: int | None) -> tuple[str, str]:
    return WMO_IT.get(int(code or 0), ("Variabile", "partly"))


def _save_location_to_config(name: str, lat: float, lon: float, tz: str = "auto") -> dict[str, Any]:
    cfg_path = _active_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    if cfg_path.is_file():
        raw_prev = cfg_path.read_text(encoding="utf-8")
        cfg = json.loads(raw_prev) if raw_prev.strip() else {}
        bak = cfg_path.with_suffix(".json.bak")
        bak.write_text(raw_prev, encoding="utf-8")
    else:
        cfg = {}
    old = dict(cfg.get("meteo") or {})
    old["location_name"] = name
    old["lat"] = round(float(lat), 5)
    old["lon"] = round(float(lon), 5)
    old["timezone"] = tz or "auto"
    old.setdefault("cache_ttl_min", 30)
    cfg["meteo"] = old
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(cfg_path)
    return old


def _pick_wardrobe(wardrobe: list[dict[str, Any]], layer: str, target_warmth: int, need_rain: bool = False) -> str | None:
    cands = [w for w in wardrobe if w["active"] and w["layer"] == layer]
    if not cands:
        return None
    if need_rain:
        rain_c = [w for w in cands if w["rainproof"]]
        if rain_c:
            cands = rain_c
    cands.sort(key=lambda w: abs(int(w["warmth_level"]) - target_warmth))
    w = cands[0]
    return f"{w['name']}" + (f" ({w['color']})" if w.get("color") else "")


def compute_outfit(
    *,
    temp_c: float,
    apparent_temp_c: float,
    rain_prob_pct: float = 0.0,
    wind_kmh: float = 0.0,
    thermal_swing_c: float = 0.0,
    personal_offset_c: float = 0.0,
    wardrobe: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Motore deterministico outfit adattivo:
    - `personal_offset_c < 0` => l'utente tende ad avere freddo (spinge verso capi più pesanti)
    - `personal_offset_c > 0` => l'utente tende ad avere caldo (spinge verso capi più leggeri)
    """
    w_list = wardrobe or []
    eff_temp = float(apparent_temp_c) + float(personal_offset_c)
    if wind_kmh >= 25:
        eff_temp -= 1.5
    elif wind_kmh >= 15:
        eff_temp -= 0.7
    need_rain = float(rain_prob_pct) >= 45.0
    if need_rain:
        eff_temp -= 0.5

    if eff_temp >= 26:
        level = 1
    elif eff_temp >= 20:
        level = 2
    elif eff_temp >= 14:
        level = 3
    elif eff_temp >= 7:
        level = 4
    else:
        level = 5

    defaults = {
        1: {"base": "T-shirt traspirante in cotone o lino", "mid": "Nessuno", "outer": "Nessuno", "bottom": "Shorts o pantaloni leggeri", "shoes": "Sneakers leggere o sandali", "accessories": "Occhiali da sole"},
        2: {"base": "T-shirt in cotone", "mid": "Camicia leggera o felpa sottile (opz.)", "outer": "Nessuno", "bottom": "Chino leggeri o jeans sottili", "shoes": "Sneakers traspiranti", "accessories": "Occhiali da sole"},
        3: {"base": "T-shirt o maglia leggera", "mid": "Felpa o maglione leggero", "outer": "Giacca leggera / bomber / denim", "bottom": "Jeans o chino", "shoes": "Sneakers chiuse", "accessories": ""},
        4: {"base": "Maglia manica lunga", "mid": "Maglione o felpa pesante", "outer": "Giacca imbottita o cappotto medio", "bottom": "Pantaloni pesanti o jeans", "shoes": "Scarpe chiuse / stivaletti", "accessories": "Sciarpa leggera"},
        5: {"base": "Intimo termico", "mid": "Maglione pesante o pile", "outer": "Piumino o cappotto invernale", "bottom": "Pantaloni spessi / termici", "shoes": "Stivaletti impermeabili caldi", "accessories": "Sciarpa, berretto e guanti"},
    }
    comp = dict(defaults[level])

    # Sostituisci con guardaroba personale se compilato
    for lyr in ("base", "mid", "outer", "bottom", "shoes"):
        picked = _pick_wardrobe(w_list, lyr, level, need_rain=(need_rain and lyr == "outer"))
        if picked:
            comp[lyr] = picked

    notes = []
    if need_rain:
        if level <= 2:
            comp["outer"] = _pick_wardrobe(w_list, "outer", level, need_rain=True) or "K-way o guscio antipioggia leggero"
        else:
            comp["outer"] = _pick_wardrobe(w_list, "outer", level, need_rain=True) or (comp["outer"] + " (impermeabile)")
        comp["accessories"] = (comp["accessories"] + (", " if comp["accessories"] else "") + "Ombrello").strip()
        notes.append(f"Alta probabilità di pioggia ({int(rain_prob_pct)}%): porta antipioggia/ombrello.")

    if wind_kmh >= 20:
        notes.append(f"Vento sostenuto ({int(wind_kmh)} km/h): preferisci strato esterno antivento.")

    onion_alert = float(thermal_swing_c) >= 7.0
    if onion_alert:
        notes.append(f"A cipolla: escursione termica di {thermal_swing_c:.1f}°C nella giornata — porta uno strato intermedio removibile.")

    return {
        "effective_temp_c": round(eff_temp, 1),
        "weight_level": level,
        "weight_label": WEIGHT_LABELS[level],
        "composition": comp,
        "onion_alert": onion_alert,
        "rain_alert": need_rain,
        "notes_it": " ".join(notes) if notes else "Condizioni regolari per questa fascia.",
    }


def _fetch_open_meteo(lat: float, lon: float, tz: str = "auto") -> dict[str, Any]:
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        f"&current=temperature_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m,relative_humidity_2m"
        f"&hourly=temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code,wind_speed_10m,relative_humidity_2m,uv_index"
        f"&daily=weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,uv_index_max,sunrise,sunset"
        f"&timezone={urllib.parse.quote(tz or 'auto')}&forecast_days=7"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "MorningAI/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _get_weather_payload(conn: sqlite3.Connection, cfg: dict[str, Any], force_refresh: bool = False) -> tuple[dict[str, Any] | None, bool, str]:
    mcfg = cfg.get("meteo") or {}
    lat = mcfg.get("lat")
    lon = mcfg.get("lon")
    loc_name = str(mcfg.get("location_name") or "").strip()
    ttl_min = int(mcfg.get("cache_ttl_min") or 30)
    if lat is None or lon is None:
        return None, False, "not_configured"

    last = conn.execute(
        "SELECT * FROM weather_cache WHERE abs(lat-?)<0.01 AND abs(lon-?)<0.01 ORDER BY id DESC LIMIT 1",
        (float(lat), float(lon)),
    ).fetchone()

    if last and not force_refresh:
        try:
            ft = datetime.fromisoformat(str(last["fetched_at"]).replace("Z", "+00:00"))
            age_min = (datetime.now(ft.tzinfo) - ft).total_seconds() / 60.0
            if age_min <= ttl_min:
                return json.loads(last["payload_json"]), False, ""
        except Exception:
            pass

    try:
        payload = _fetch_open_meteo(float(lat), float(lon), str(mcfg.get("timezone") or "auto"))
        conn.execute(
            "INSERT INTO weather_cache(fetched_at, lat, lon, location_name, payload_json) VALUES (?, ?, ?, ?, ?)",
            (mc.utc_now_iso(), float(lat), float(lon), loc_name, json.dumps(payload)),
        )
        conn.execute("DELETE FROM weather_cache WHERE id NOT IN (SELECT id FROM weather_cache ORDER BY id DESC LIMIT 10)")
        conn.commit()
        return payload, False, ""
    except Exception as exc:
        if last:
            return json.loads(last["payload_json"]), True, f"offline_cache: {exc}"
        return None, True, f"fetch_failed: {exc}"


def _build_periods_for_day(
    hourly: dict[str, list],
    day_str: str,
    thermal_swing_c: float,
    personal_offset_c: float,
    wardrobe: list[dict[str, Any]],
    day_offset: int = 0,
    is_stale: bool = False,
) -> dict[str, dict[str, Any]]:
    times = hourly.get("time") or []
    specs = [("mattina", 6, 12), ("pomeriggio", 12, 18), ("sera", 18, 24)]
    out: dict[str, dict[str, Any]] = {}
    for name, h_start, h_end in specs:
        idxs = []
        for i, t in enumerate(times):
            if str(t).startswith(day_str):
                try:
                    hh = int(str(t)[11:13])
                    if h_start <= hh < h_end:
                        idxs.append(i)
                except Exception:
                    pass
        if not idxs:
            continue
        avg = lambda key: round(sum(float((hourly.get(key) or [0])[i] or 0) for i in idxs) / len(idxs), 1)
        mx = lambda key: round(max(float((hourly.get(key) or [0])[i] or 0) for i in idxs), 1)
        temp_c = avg("temperature_2m")
        app_c = avg("apparent_temperature")
        rain_p = mx("precipitation_probability")
        rain_mm = round(sum(float((hourly.get("precipitation") or [0])[i] or 0) for i in idxs), 1)
        wind = mx("wind_speed_10m")
        hum = avg("relative_humidity_2m")
        codes = [int((hourly.get("weather_code") or [0])[i] or 0) for i in idxs]
        w_code = max(codes) if codes else 0
        cond, icon = _wmo_info(w_code)
        outfit = compute_outfit(
            temp_c=temp_c,
            apparent_temp_c=app_c,
            rain_prob_pct=rain_p,
            wind_kmh=wind,
            thermal_swing_c=thermal_swing_c,
            personal_offset_c=personal_offset_c,
            wardrobe=wardrobe,
        )
        rel_base = 64 if is_stale else max(52, 94 - (day_offset * 6))
        if rain_p >= 60 or wind >= 35:
            rel_base = max(45, rel_base - 6)
        out[name] = {
            "period": name,
            "temp_c": temp_c,
            "apparent_temp_c": app_c,
            "rain_prob_pct": rain_p,
            "rain_mm": rain_mm,
            "wind_kmh": wind,
            "humidity_pct": hum,
            "condition": cond,
            "icon": icon,
            "reliability_pct": int(rel_base),
            "outfit": outfit,
        }
    return out


def _call_mirror_vision(cfg: dict[str, Any], image_b64: str, context_txt: str) -> tuple[int, dict[str, Any]]:
    import morning_vision
    prompt = (
        f"Contesto meteo: {context_txt}\n"
        "Analizza la foto allo specchio dell'outfit rispetto al meteo. "
        'Rispondi SOLO JSON valido: {"verdict":"ci_sta|quasi|da_rivedere","detected_items":["..."],'
        '"weight_match":"adeguato|troppo_leggero|troppo_pesante","missing_items":["..."],'
        '"excess_items":["..."],"style_notes":"...","quick_fix":"..."}'
    )
    st_code, res = morning_vision.run_vision_prompt(
        cfg,
        image_b64,
        prompt,
        owner="meteo_mirror_vision",
        max_tokens=500,
        temperature=0.15,
    )
    if not res.get("ok"):
        return st_code, res
    parsed = res.get("parsed")
    if not isinstance(parsed, dict):
        return 200, {"ok": False, "reason": "invalid_vision_json", "hint": "Risposta non è un oggetto JSON."}
    return 200, {
        "ok": True,
        "analysis": parsed,
        "model_used": res.get("model_used"),
        "duration_sec": res.get("duration_sec"),
        "boot_sec": res.get("boot_sec"),
        "infer_sec": res.get("infer_sec"),
        "ram_gb": res.get("ram_gb"),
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
        cfg = ctx.get("cfg") or {}
        mcfg = cfg.get("meteo") or {}
        prof = _get_profile(conn)
        wardrobe = [dict(r) for r in conn.execute("SELECT * FROM wardrobe_items WHERE active=1").fetchall()]

        # GET /geocode?q=... (con cache SQLite TTL 24h)
        if method == "GET" and sub == "/geocode":
            q = (query.get("q") or [""])[0].strip()
            if len(q) < 2:
                return 200, {"ok": True, "results": [], "cached": False}
            q_norm = re.sub(r"\s+", " ", q.lower())
            cr = conn.execute("SELECT results_json, fetched_at FROM geocode_cache WHERE query_norm=?", (q_norm,)).fetchone()
            if cr:
                try:
                    age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(str(cr["fetched_at"]).replace("Z", "+00:00"))).total_seconds() / 3600.0
                    if age_h <= 24.0:
                        return 200, {"ok": True, "results": json.loads(cr["results_json"] or "[]"), "cached": True}
                except Exception:
                    pass
            try:
                url = f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(q)}&count=6&language=it&format=json"
                req = urllib.request.Request(url, headers={"User-Agent": "MorningAI/1.0"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                out = [
                    {
                        "name": f"{r.get('name', '')}" + (f", {r['admin1']}" if r.get("admin1") else "") + (f" ({r['country_code']})" if r.get("country_code") else ""),
                        "lat": r.get("latitude"),
                        "lon": r.get("longitude"),
                        "timezone": r.get("timezone") or "auto",
                        "country": r.get("country_code") or "",
                    }
                    for r in (data.get("results") or [])
                ]
                conn.execute(
                    "INSERT INTO geocode_cache(query_norm, results_json, fetched_at) VALUES (?, ?, ?) ON CONFLICT(query_norm) DO UPDATE SET results_json=excluded.results_json, fetched_at=excluded.fetched_at",
                    (q_norm, json.dumps(out, ensure_ascii=False), mc.utc_now_iso()),
                )
                conn.commit()
                return 200, {"ok": True, "results": out, "cached": False}
            except Exception as exc:
                return 200, {"ok": False, "results": [], "cached": False, "error": f"Geocoding offline o timeout: {exc}"}

        # POST /location
        if method == "POST" and sub == "/location":
            name = str(body.get("location_name") or "").strip()
            lat = body.get("lat")
            lon = body.get("lon")
            if not name or lat is None or lon is None:
                return 400, {"error": "location_required"}
            saved = _save_location_to_config(name, float(lat), float(lon), str(body.get("timezone") or "auto"))
            return 200, {"ok": True, "meteo": saved}

        # GET /summary (usato da Hub e dalla card compatta in Oggi)
        if method == "GET" and sub == "/summary":
            lat, lon = mcfg.get("lat"), mcfg.get("lon")
            if lat is None or lon is None:
                return 200, {
                    "configured": False,
                    "stale": False,
                    "summary": "Imposta località per meteo e outfit di oggi",
                    "location_name": "",
                }
            payload, is_stale, err = _get_weather_payload(conn, cfg, force_refresh=False)
            if not payload:
                return 200, {
                    "configured": True,
                    "stale": True,
                    "summary": f"{mcfg.get('location_name', '')} · meteo non disponibile offline",
                    "error": err,
                }
            cur = payload.get("current") or {}
            daily = payload.get("daily") or {}
            t_cur = round(float(cur.get("temperature_2m") or 0), 1)
            t_app = round(float(cur.get("apparent_temperature") or t_cur), 1)
            t_min = round(float((daily.get("temperature_2m_min") or [t_cur])[0] or t_cur), 1)
            t_max = round(float((daily.get("temperature_2m_max") or [t_cur])[0] or t_cur), 1)
            rain_p = int((daily.get("precipitation_probability_max") or [0])[0] or 0)
            wind = round(float(cur.get("wind_speed_10m") or 0), 1)
            cond, icon = _wmo_info(cur.get("weather_code"))
            outfit = compute_outfit(
                temp_c=t_cur,
                apparent_temp_c=t_app,
                rain_prob_pct=rain_p,
                wind_kmh=wind,
                thermal_swing_c=max(0.0, t_max - t_min),
                personal_offset_c=prof["personal_temp_offset_c"],
                wardrobe=wardrobe,
            )
            loc = str(mcfg.get("location_name") or "")
            return 200, {
                "configured": True,
                "stale": is_stale,
                "location_name": loc,
                "temp_c": t_cur,
                "apparent_temp_c": t_app,
                "temp_min": t_min,
                "temp_max": t_max,
                "rain_prob_pct": rain_p,
                "wind_kmh": wind,
                "condition": cond,
                "icon": icon,
                "weight_level": outfit["weight_level"],
                "weight_label": outfit["weight_label"],
                "onion_alert": outfit["onion_alert"],
                "reliability_pct": 62 if is_stale else (92 if payload.get("hourly") else 78),
                "reliability_note": "stima da cache" if is_stale else "dati freschi Open-Meteo",
                "summary": f"{loc}: {t_cur}°C ({t_min}/{t_max}°) · {cond} · {outfit['weight_label']}",
            }

        # GET /forecast (supporta opzionalmente lat/lon/name per località viaggio senza toccare config.json)
        if method == "GET" and sub == "/forecast":
            force = (query.get("refresh") or ["0"])[0] == "1"
            q_lat = (query.get("lat") or [""])[0].strip()
            q_lon = (query.get("lon") or [""])[0].strip()
            q_name = (query.get("name") or [""])[0].strip()
            is_travel = False
            if q_lat and q_lon:
                try:
                    t_lat, t_lon = float(q_lat), float(q_lon)
                    is_travel = True
                except ValueError:
                    return 400, {"error": "invalid_coordinates"}
            if is_travel:
                loc_label = q_name or f"{t_lat:.2f}, {t_lon:.2f}"
                ckey = f"{t_lat:.3f},{t_lon:.3f}"
                payload = None
                is_stale = False
                err = ""
                if not force:
                    cr = conn.execute("SELECT fetched_at, payload_json FROM travel_cache WHERE cache_key=?", (ckey,)).fetchone()
                    if cr:
                        try:
                            age_min = (datetime.now(timezone.utc) - datetime.fromisoformat(cr["fetched_at"].replace("Z", "+00:00"))).total_seconds() / 60.0
                            if age_min <= 30:
                                payload = json.loads(cr["payload_json"])
                        except Exception:
                            pass
                if not payload:
                    try:
                        payload = _fetch_open_meteo(t_lat, t_lon, "auto")
                        conn.execute(
                            "INSERT OR REPLACE INTO travel_cache(cache_key, fetched_at, payload_json) VALUES (?, ?, ?)",
                            (ckey, mc.utc_now_iso(), json.dumps(payload, ensure_ascii=False)),
                        )
                        conn.commit()
                    except Exception as exc:
                        err = str(exc)
                        is_stale = True
            else:
                loc_label = mcfg.get("location_name", "")
                if mcfg.get("lat") is None or mcfg.get("lon") is None:
                    return 200, {"configured": False, "days": [], "profile": prof, "location_name": ""}
                payload, is_stale, err = _get_weather_payload(conn, cfg, force_refresh=force)

            if not payload:
                return 200, {"configured": True, "is_travel": is_travel, "stale": True, "error": err, "days": [], "profile": prof, "location_name": loc_label}

            daily = payload.get("daily") or {}
            hourly = payload.get("hourly") or {}
            dates = daily.get("time") or []
            days_out = []
            for idx, ds in enumerate(dates[:7]):
                t_min = round(float((daily.get("temperature_2m_min") or [0])[idx] or 0), 1)
                t_max = round(float((daily.get("temperature_2m_max") or [0])[idx] or 0), 1)
                swing = round(max(0.0, t_max - t_min), 1)
                rain_p = float((daily.get("precipitation_probability_max") or [0])[idx] or 0)
                rain_mm = round(float((daily.get("precipitation_sum") or [0])[idx] or 0), 1)
                wind = round(float((daily.get("wind_speed_10m_max") or [0])[idx] or 0), 1)
                cond, icon = _wmo_info((daily.get("weather_code") or [0])[idx])
                periods = _build_periods_for_day(hourly, ds, swing, prof["personal_temp_offset_c"], wardrobe, day_offset=idx, is_stale=is_stale)
                day_rel = 62 if is_stale else max(48, 92 - (idx * 6) - (4 if rain_p >= 60 else 0))
                avg_t = round((t_min + t_max) / 2, 1)
                day_outfit = compute_outfit(
                    temp_c=avg_t,
                    apparent_temp_c=avg_t,
                    rain_prob_pct=rain_p,
                    wind_kmh=wind,
                    thermal_swing_c=swing,
                    personal_offset_c=prof["personal_temp_offset_c"],
                    wardrobe=wardrobe,
                )
                day_outfit["matched_garments"] = _match_armadio_garments(avg_t + prof["personal_temp_offset_c"], rain_p, wind)
                days_out.append({
                    "date": ds,
                    "temp_min": t_min,
                    "temp_max": t_max,
                    "thermal_swing_c": swing,
                    "rain_prob_pct": rain_p,
                    "rain_mm": rain_mm,
                    "wind_kmh": wind,
                    "condition": cond,
                    "icon": icon,
                    "sunrise": str((daily.get("sunrise") or [""])[idx])[-5:],
                    "sunset": str((daily.get("sunset") or [""])[idx])[-5:],
                    "reliability_pct": int(day_rel),
                    "day_outfit": day_outfit,
                    "periods": periods,
                })
            return 200, {
                "configured": True,
                "is_travel": is_travel,
                "home_location_name": mcfg.get("location_name", ""),
                "stale": is_stale,
                "location_name": loc_label,
                "reliability_pct": 62 if is_stale else (92 if hourly else 78),
                "reliability_note": "stima da cache" if is_stale else "dati freschi Open-Meteo",
                "current": {
                    **(payload.get("current") or {}),
                    "temp_c": round(float((payload.get("current") or {}).get("temperature_2m") if (payload.get("current") or {}).get("temperature_2m") is not None else ((days_out[0]["temp_max"] if days_out else 0))), 1),
                    "apparent_temp_c": round(float((payload.get("current") or {}).get("apparent_temperature") if (payload.get("current") or {}).get("apparent_temperature") is not None else ((payload.get("current") or {}).get("temperature_2m") if (payload.get("current") or {}).get("temperature_2m") is not None else (days_out[0]["temp_max"] if days_out else 0))), 1),
                    "wind_kmh": round(float((payload.get("current") or {}).get("wind_speed_10m") or 0), 1),
                    "condition": _wmo_info((payload.get("current") or {}).get("weather_code"))[0],
                    "icon": _wmo_info((payload.get("current") or {}).get("weather_code"))[1],
                },
                "profile": prof,
                "days": days_out,
            }

        if method == "GET" and sub == "/locations/saved":
            rows = [dict(r) for r in conn.execute("SELECT * FROM saved_locations ORDER BY id DESC").fetchall()]
            return 200, {"locations": rows}

        if method == "POST" and sub == "/locations/saved":
            nm = str(body.get("name") or "").strip()
            if not nm or body.get("lat") is None or body.get("lon") is None:
                return 400, {"error": "name_lat_lon_required"}
            lat_f, lon_f = float(body["lat"]), float(body["lon"])
            ex = conn.execute(
                "SELECT id FROM saved_locations WHERE lower(name)=? OR (abs(lat-?)<0.02 AND abs(lon-?)<0.02) LIMIT 1",
                (nm.lower(), lat_f, lon_f),
            ).fetchone()
            if ex:
                return 200, {"ok": True, "id": int(ex["id"]), "already_existed": True}
            cur = conn.execute(
                "INSERT INTO saved_locations(name, lat, lon, country, created_at) VALUES (?, ?, ?, ?, ?)",
                (nm, lat_f, lon_f, str(body.get("country") or ""), mc.utc_now_iso()),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid, "already_existed": False}

        m_sloc = re.match(r"^/locations/saved/(\d+)$", sub)
        if method == "DELETE" and m_sloc:
            conn.execute("DELETE FROM saved_locations WHERE id=?", (int(m_sloc.group(1)),))
            conn.commit()
            return 200, {"ok": True, "deleted": int(m_sloc.group(1))}

        # POST /simulate (test deterministico del motore outfit senza rete)
        if method == "POST" and sub == "/simulate":
            res = compute_outfit(
                temp_c=float(body.get("temp_c", 15)),
                apparent_temp_c=float(body.get("apparent_temp_c", body.get("temp_c", 15))),
                rain_prob_pct=float(body.get("rain_prob_pct", 0)),
                wind_kmh=float(body.get("wind_kmh", 0)),
                thermal_swing_c=float(body.get("thermal_swing_c", 0)),
                personal_offset_c=float(body.get("personal_offset_c", prof["personal_temp_offset_c"])),
                wardrobe=wardrobe,
            )
            return 200, {"ok": True, "outfit": res}

        # POST /feedback & DELETE /feedback/{id} & POST /profile/reset
        if method == "POST" and sub == "/feedback":
            feeling = str(body.get("thermal_feeling") or "perfetto").strip().lower()
            if feeling not in ("molto_freddo", "freddo", "perfetto", "caldo", "molto_caldo"):
                feeling = "perfetto"
            raw_r = body.get("rating")
            rating = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
            f_date = str(body.get("feedback_date") or mc.local_today_str())[:10]
            period = str(body.get("period") or "giornata")
            p_temp = float(body["perceived_temp_c"]) if body.get("perceived_temp_c") not in (None, "") else None
            wl = int(body["weight_level_suggested"]) if body.get("weight_level_suggested") not in (None, "") else None
            cur = conn.execute(
                """
                INSERT INTO outfit_feedback(recommendation_id, feedback_date, period, perceived_temp_c, weight_level_suggested, thermal_feeling, rating, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (body.get("recommendation_id"), f_date, period, p_temp, wl, feeling, rating, str(body.get("notes") or "").strip(), mc.utc_now_iso()),
            )
            # Aggiorna personal_temp_offset_c gradualmente e con clamp [-6.0, +6.0]
            delta_map = {"molto_freddo": -1.2, "freddo": -0.6, "perfetto": 0.0, "caldo": 0.6, "molto_caldo": 1.2}
            cur_off = prof["personal_temp_offset_c"]
            new_off = round(max(-6.0, min(6.0, cur_off + delta_map[feeling])), 2)
            conn.execute("UPDATE user_thermal_profile SET value=? WHERE key='personal_temp_offset_c'", (new_off,))
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid, "personal_temp_offset_c": new_off, "thermal_feeling": feeling}

        m_fb = re.match(r"^/feedback/(\d+)$", sub)
        if method == "DELETE" and m_fb:
            conn.execute("DELETE FROM outfit_feedback WHERE id=?", (int(m_fb.group(1)),))
            conn.commit()
            return 200, {"ok": True}

        if method == "POST" and sub == "/profile/reset":
            conn.execute("UPDATE user_thermal_profile SET value=0.0 WHERE key='personal_temp_offset_c'")
            conn.commit()
            return 200, {"ok": True, "personal_temp_offset_c": 0.0}

        # CRUD /wardrobe
        if method == "GET" and sub == "/wardrobe":
            rows = [dict(r) for r in conn.execute("SELECT * FROM wardrobe_items WHERE active=1 ORDER BY layer ASC, warmth_level ASC").fetchall()]
            armadio_items: list[dict[str, Any]] = []
            try:
                host = morning_plugins.PluginHost()
                plugs = {p["id"]: p for p in host.discover()}
                ar = plugs.get("armadio")
                db_p = mc.DATA_DIR / "plugins" / "armadio.db"
                if ar and ar.get("season_status") == "active" and db_p.is_file():
                    acon = sqlite3.connect(f"file:{db_p.resolve().as_posix()}?mode=ro", uri=True, timeout=3.0)
                    acon.row_factory = sqlite3.Row
                    try:
                        armadio_items = [dict(r) for r in acon.execute("SELECT id, name, category, subtype, primary_color, pattern, warmth_level, rainproof, windproof, clean_status, image_filename FROM garments WHERE active=1 ORDER BY category, name").fetchall()]
                    finally:
                        acon.close()
            except Exception:
                armadio_items = []
            return 200, {"items": rows, "armadio_items": armadio_items, "profile": prof, "location": mcfg}

        if method == "POST" and sub == "/wardrobe":
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name_required"}
            layer = str(body.get("layer") or "mid").strip().lower()
            if layer not in ("base", "mid", "outer", "bottom", "shoes", "accessory"):
                layer = "mid"
            cur = conn.execute(
                "INSERT INTO wardrobe_items(name, layer, warmth_level, rainproof, color, active) VALUES (?, ?, ?, ?, ?, 1)",
                (name, layer, max(1, min(5, int(body.get("warmth_level") or 3))), 1 if body.get("rainproof") else 0, str(body.get("color") or "").strip()),
            )
            conn.commit()
            return 201, {"ok": True, "item": dict(conn.execute("SELECT * FROM wardrobe_items WHERE id=?", (cur.lastrowid,)).fetchone())}

        m_wd = re.match(r"^/wardrobe/(\d+)$", sub)
        if method == "DELETE" and m_wd:
            conn.execute("DELETE FROM wardrobe_items WHERE id=?", (int(m_wd.group(1)),))
            conn.commit()
            return 200, {"ok": True}

        # POST /outfit-check (Vision locale allo specchio)
        if method == "POST" and sub == "/outfit-check":
            img_b64 = str(body.get("image_base64") or "").strip()
            if not img_b64:
                return 400, {"ok": False, "error": "image_missing"}
            period = str(body.get("period") or "adesso")
            ctx_txt = str(body.get("weather_context") or f"Fascia: {period}, offset utente: {prof['personal_temp_offset_c']}°C")
            st_code, res = _call_mirror_vision(cfg, img_b64, ctx_txt)
            if res.get("ok") and isinstance(res.get("analysis"), dict):
                verdict = str(res["analysis"].get("verdict") or "quasi")
                conn.execute(
                    "INSERT INTO mirror_checks(created_at, period, weather_context_json, verdict, analysis_json) VALUES (?, ?, ?, ?, ?)",
                    (mc.utc_now_iso(), period, json.dumps({"context": ctx_txt}), verdict, json.dumps(res["analysis"], ensure_ascii=False)),
                )
                conn.commit()
            return st_code, res

        # GET /analytics
        if method == "GET" and sub == "/analytics":
            fbs = [dict(r) for r in conn.execute("SELECT * FROM outfit_feedback ORDER BY id DESC LIMIT 100").fetchall()]
            checks = [dict(r) for r in conn.execute("SELECT id, created_at, period, verdict FROM mirror_checks ORDER BY id DESC LIMIT 20").fetchall()]
            total_fb = len(fbs)
            dist = {"perfetto": 0, "freddo": 0, "caldo": 0}
            scatter = []
            for f in fbs:
                fl = f["thermal_feeling"]
                if fl == "perfetto":
                    dist["perfetto"] += 1
                elif fl in ("freddo", "molto_freddo"):
                    dist["freddo"] += 1
                else:
                    dist["caldo"] += 1
                if f.get("perceived_temp_c") is not None and f.get("weight_level_suggested") is not None:
                    scatter.append({
                        "temp_c": float(f["perceived_temp_c"]),
                        "weight_level": int(f["weight_level_suggested"]),
                        "feeling": fl,
                    })

            hourly_24 = []
            days_7 = []
            payload, _, _ = _get_weather_payload(conn, cfg, force_refresh=False) if (mcfg.get("lat") is not None and mcfg.get("lon") is not None) else (None, False, "")
            if payload:
                hr = payload.get("hourly") or {}
                times = hr.get("time") or []
                for i in range(min(24, len(times))):
                    hourly_24.append({
                        "hour": str(times[i])[-5:],
                        "temp_c": float((hr.get("temperature_2m") or [0])[i] or 0),
                        "apparent_c": float((hr.get("apparent_temperature") or [0])[i] or 0),
                        "rain_prob": float((hr.get("precipitation_probability") or [0])[i] or 0),
                        "wind_kmh": float((hr.get("wind_speed_10m") or [0])[i] or 0),
                    })
                dy = payload.get("daily") or {}
                for i, ds in enumerate((dy.get("time") or [])[:7]):
                    tmin = float((dy.get("temperature_2m_min") or [0])[i] or 0)
                    tmax = float((dy.get("temperature_2m_max") or [0])[i] or 0)
                    days_7.append({"date": ds, "min": tmin, "max": tmax, "swing": round(max(0.0, tmax - tmin), 1)})

            return 200, {
                "profile": prof,
                "feedback_count": total_fb,
                "feedback_pct": {k: round((v / total_fb) * 100.0, 1) if total_fb else 0.0 for k, v in dist.items()},
                "thermal_scatter": scatter,
                "hourly_24": hourly_24,
                "days_7": days_7,
                "mirror_checks": checks,
            }

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
