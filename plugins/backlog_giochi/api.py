"""
Plugin autonomo `backlog_giochi` — Backlog Giochi, Suggeritore & Costo/ora.
DB dedicato: `data/plugins/backlog_giochi.db`.
Ponte opzionale (fault-isolated) con `data/plugins/spese_budget.db` (`send_to_budget`).
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import re
import sqlite3
import threading
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import catalog_lifecycle
import morning_core as mc
import morning_llm
import morning_plugins

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("backlog_giochi_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

VALID_PLATFORMS = ("PC", "Switch", "PS5", "Xbox", "Steam Deck", "Mobile", "Retro", "Altro")
VALID_GENRES = (
    "indie", "roguelike", "rpg", "strategia", "platform", "azione",
    "avventura", "puzzle", "co-op", "simulazione", "narrativo", "rilassante", "horror",
)
VALID_STATUSES = ("backlog", "playing", "finished", "dropped", "paused")

MOOD_GENRE_MAP = {
    "indie": ["indie"],
    "rilassante": ["rilassante", "simulazione"],
    "relax": ["rilassante", "simulazione"],
    "calmo": ["rilassante"],
    "co-op": ["co-op"],
    "coop": ["co-op"],
    "amici": ["co-op"],
    "sfida": ["roguelike", "platform", "azione"],
    "difficile": ["roguelike", "platform"],
    "narrativo": ["narrativo", "rpg", "avventura"],
    "storia": ["narrativo", "avventura"],
    "puzzle": ["puzzle"],
    "ragionare": ["puzzle", "strategia"],
    "strategia": ["strategia", "simulazione"],
    "roguelike": ["roguelike"],
    "rpg": ["rpg"],
    "gdr": ["rpg"],
    "horror": ["horror"],
    "azione": ["azione"],
    "platform": ["platform"],
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'PC',
    store TEXT NOT NULL DEFAULT 'Steam',
    genres_json TEXT NOT NULL DEFAULT '[]',
    release_year INTEGER NOT NULL DEFAULT 0,
    hltb_main_hours REAL NOT NULL DEFAULT 0,
    price_paid_eur REAL NOT NULL DEFAULT 0,
    is_coop INTEGER NOT NULL DEFAULT 0,
    notes_mechanics TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_game_state (
    game_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'backlog',
    hours_played REAL NOT NULL DEFAULT 0,
    rating INTEGER DEFAULT NULL,
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS play_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL,
    session_date TEXT NOT NULL,
    duration_min INTEGER NOT NULL DEFAULT 30,
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS genre_preferences (
    genre TEXT PRIMARY KEY,
    weight REAL NOT NULL DEFAULT 1.0
);

CREATE TABLE IF NOT EXISTS suggestion_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    mood_override TEXT DEFAULT NULL,
    platform_filter TEXT DEFAULT NULL,
    max_session_min INTEGER DEFAULT NULL,
    suggested_title TEXT NOT NULL,
    reason_it TEXT NOT NULL DEFAULT '',
    feedback INTEGER DEFAULT NULL
);
"""


def _init_and_seed(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recommendation_jobs (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'running',
            params_json TEXT DEFAULT '{}',
            result_json TEXT DEFAULT '',
            error TEXT DEFAULT ''
        )
        """
    )
    catalog_lifecycle.ensure_lifecycle_tables(conn)
    catalog_lifecycle.ensure_column(conn, "games", "synopsis_it", "TEXT DEFAULT ''")
    catalog_lifecycle.ensure_column(conn, "games", "synopsis_lang", "TEXT DEFAULT 'it'")
    catalog_lifecycle.ensure_column(conn, "games", "external_id", "TEXT DEFAULT ''")
    catalog_lifecycle.ensure_column(conn, "games", "is_auto_fresh", "INTEGER DEFAULT 0")
    catalog_lifecycle.ensure_column(conn, "games", "added_at", "TEXT DEFAULT ''")
    now = mc.utc_now_iso()
    for g in VALID_GENRES:
        conn.execute("INSERT OR IGNORE INTO genre_preferences(genre, weight) VALUES (?, 1.0)", (g,))

    existing = {str(r["title"]).strip().lower() for r in conn.execute("SELECT title FROM games").fetchall()}
    for g in seed_data.SEED_GAMES:
        if g["title"].strip().lower() in existing:
            continue
        item_key = catalog_lifecycle.normalize_item_key(g["title"], "gioco")
        if catalog_lifecycle.is_dismissed(conn, item_key):
            continue
        cur = conn.execute(
            """
            INSERT INTO games(
                title, platform, store, genres_json, release_year, hltb_main_hours,
                price_paid_eur, is_coop, notes_mechanics, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'seed', ?)
            """,
            (
                g["title"], g["platform"], g["store"],
                json.dumps(g["genres"], ensure_ascii=False),
                int(g["release_year"]), float(g["hltb_main_hours"]),
                float(g["price_paid_eur"]), int(g["is_coop"]),
                g["notes_mechanics"], now,
            ),
        )
        gid = cur.lastrowid
        conn.execute(
            """
            INSERT OR IGNORE INTO user_game_state(
                game_id, status, hours_played, rating, started_at, finished_at, review_notes, updated_at
            ) VALUES (?, 'backlog', 0, NULL, '', '', '', ?)
            """,
            (gid, now),
        )
        existing.add(g["title"].strip().lower())

    extra_path = _HERE / "catalog_extra.json"
    if extra_path.is_file():
        try:
            extra_games = json.loads(extra_path.read_text(encoding="utf-8"))
        except Exception:
            extra_games = []
        for g in extra_games:
            title = str(g.get("title") or "").strip()
            if not title:
                continue
            syn = str(g.get("synopsis_it") or "").strip()
            if title.lower() in existing:
                row_ex = conn.execute("SELECT id, synopsis_it FROM games WHERE lower(title)=?", (title.lower(),)).fetchone()
                if row_ex and len(str(row_ex["synopsis_it"] or "").strip()) < 70 and len(syn) >= 70:
                    conn.execute("UPDATE games SET synopsis_it=?, synopsis_lang='it' WHERE id=?", (syn, row_ex["id"]))
                continue
            if catalog_lifecycle.is_dismissed(conn, catalog_lifecycle.normalize_item_key(title, "gioco")):
                continue
            cur = conn.execute(
                """
                INSERT INTO games(
                    title, platform, store, genres_json, release_year, hltb_main_hours,
                    price_paid_eur, is_coop, notes_mechanics, synopsis_it, synopsis_lang,
                    external_id, source, is_auto_fresh, added_at, created_at
                ) VALUES (?, ?, '', ?, ?, ?, 0, ?, ?, ?, 'it', '', 'catalog_seed', 0, ?, ?)
                """,
                (
                    title, str(g.get("platform") or "PC"),
                    json.dumps(g.get("genres") or [], ensure_ascii=False),
                    int(g.get("release_year") or 0), float(g.get("hltb_main_hours") or 10),
                    int(g.get("is_coop") or 0), str(g.get("notes_mechanics") or ""),
                    syn, now, now,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO user_game_state(
                    game_id, status, hours_played, rating, started_at, finished_at, review_notes, updated_at
                ) VALUES (?, 'backlog', 0, NULL, '', '', '', ?)
                """,
                (cur.lastrowid, now),
            )
            existing.add(title.lower())
    conn.commit()


def _format_game(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["genres"] = json.loads(d.pop("genres_json", "[]") or "[]")
    price = float(d.get("price_paid_eur") or 0.0)
    hrs = float(d.get("hours_played") or 0.0)
    d["eur_per_hour"] = round(price / hrs, 2) if (price > 0 and hrs > 0) else (0.0 if price == 0 else None)
    return d


def _get_game(conn: sqlite3.Connection, gid: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT g.*, s.status, s.hours_played, s.rating, s.started_at, s.finished_at, s.review_notes, s.updated_at
        FROM games g
        LEFT JOIN user_game_state s ON s.game_id = g.id
        WHERE g.id = ?
        """,
        (gid,),
    ).fetchone()
    return _format_game(row) if row else None


def _recalculate_genre_preferences(conn: sqlite3.Connection) -> dict[str, float]:
    weights: dict[str, float] = {g: 1.0 for g in VALID_GENRES}
    rows = conn.execute(
        """
        SELECT g.genres_json, s.rating, s.status
        FROM games g
        JOIN user_game_state s ON s.game_id = g.id
        WHERE s.rating IS NOT NULL OR s.status = 'dropped'
        """
    ).fetchall()
    for r in rows:
        rt = r["rating"]
        st = r["status"]
        delta = 0.0
        if rt is not None:
            if rt >= 5:
                delta = 0.65
            elif rt == 4:
                delta = 0.35
            elif rt == 2:
                delta = -0.35
            elif rt <= 1:
                delta = -0.60
        elif st == "dropped":
            delta = -0.25
        for g in json.loads(r["genres_json"] or "[]"):
            gl = str(g).lower().strip()
            weights[gl] = round(max(0.1, min(5.0, weights.get(gl, 1.0) + delta)), 3)

    for g, w in weights.items():
        conn.execute(
            "INSERT INTO genre_preferences(genre, weight) VALUES (?, ?) ON CONFLICT(genre) DO UPDATE SET weight=excluded.weight",
            (g, w),
        )
    conn.commit()
    return weights


def _parse_mood_override(mood_raw: str) -> tuple[set[str], bool, bool]:
    """Ritorna (target_genres, want_coop, short_session_30m)."""
    m = (mood_raw or "").strip().lower()
    if not m:
        return set(), False, False
    target_genres: set[str] = set()
    want_coop = any(k in m for k in ("co-op", "coop", "amici"))
    short_session = any(k in m for k in ("30 min", "veloce", "breve", "pausa", "partita corta"))
    for k, gs in MOOD_GENRE_MAP.items():
        if k in m:
            target_genres.update(gs)
    for g in VALID_GENRES:
        if g in m:
            target_genres.add(g)
    return target_genres, want_coop, short_session


def _bridge_expense_to_budget(game_id: int, title: str, price_eur: float, store: str) -> dict[str, Any]:
    """Importa opzionalmente l'acquisto del gioco in `spese_budget.db` se attivo."""
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        sp = plugs.get("spese_budget")
        if not sp or sp.get("season_status") != "active" or not sp.get("enabled"):
            return {"sent": False, "reason": "spese_budget_dormant"}
        sconn = morning_plugins.connect_plugin_db("spese_budget", sp.get("db_name"))
        try:
            ext_ref = f"backlog_giochi:{game_id}"
            sconn.execute(
                """
                INSERT OR IGNORE INTO expenses(expense_date, category, store_name, amount_eur, source, external_ref, notes, created_at)
                VALUES (?, 'tech', ?, ?, 'manuale', ?, ?, ?)
                """,
                (mc.local_today_str(), store or "Store", float(price_eur), ext_ref, f"[Gioco] {title}", mc.utc_now_iso()),
            )
            sconn.commit()
            return {"sent": True, "external_ref": ext_ref}
        finally:
            sconn.close()
    except Exception as exc:
        return {"sent": False, "reason": str(exc)}


def _llm_discover_games(
    cfg: dict[str, Any],
    platform: str,
    mood_override: str,
    target_genres: set[str],
    top_genres: list[str],
    exclude_titles: set[str],
    max_hours: float | None,
) -> list[dict[str, Any]]:
    try:
        with mc.ModelSemaphore(cfg, owner="backlog_giochi_rec", profile="fast", timeout_sec=3.0):
            core_conn = mc.connect_db(cfg)
            try:
                llm = morning_llm.LLMRunner(cfg, core_conn, dry_run=False)
                excl = ", ".join(sorted(list(exclude_titles))[:35])
                constraint = (
                    f"VINCOLO ASSOLUTO VOGLIA DEL MOMENTO: {mood_override} (generi ammessi: {', '.join(sorted(target_genres)) or mood_override})."
                    if mood_override
                    else f"Generi preferiti: {', '.join(top_genres[:4]) or 'vari'}."
                )
                plat_note = f"Piattaforma: {platform}." if platform else ""
                hrs_note = f" Durata principale max: {max_hours}h." if max_hours else ""
                out_raw = llm.chat(
                    profile="fast",
                    system=(
                        "Sei un curatore di videogiochi pragmatico in italiano. "
                        "Rispondi SOLO con JSON valido: "
                        '{"suggestions":[{"title":"...","platform":"PC","genres":["indie","rilassante"],'
                        '"hltb_main_hours":12,"reason_it":"1 frase concreta in italiano"}]}'
                    ),
                    prompt=f"Suggerisci 3 giochi reali. {constraint} {plat_note}{hrs_note}\nNON suggerire: {excl}.",
                    task="backlog_giochi_recommend",
                    max_tokens=450,
                )
                llm.close()
            finally:
                core_conn.close()
            parsed = morning_llm.extract_json_object(out_raw or "")
            if not isinstance(parsed, dict):
                return []
            out = []
            for s in (parsed.get("suggestions") or [])[:3]:
                t = str(s.get("title") or "").strip()
                if not t or t.lower() in exclude_titles:
                    continue
                gs = [str(x).lower().strip() for x in (s.get("genres") or []) if str(x).strip()]
                if target_genres and not (set(gs) & target_genres):
                    continue
                out.append({
                    "title": t,
                    "platform": str(s.get("platform") or platform or "PC"),
                    "genres": gs or (list(target_genres)[:2] if target_genres else ["indie"]),
                    "hltb_main_hours": float(s.get("hltb_main_hours") or 12.0),
                    "reason_it": str(s.get("reason_it") or "Scoperta in linea con i tuoi gusti."),
                    "source": "llm",
                })
            return out
    except Exception:
        return []


def _compute_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = [
        _format_game(r)
        for r in conn.execute(
            """
            SELECT g.*, s.status, s.hours_played, s.rating, s.started_at, s.finished_at, s.review_notes, s.updated_at
            FROM games g JOIN user_game_state s ON s.game_id = g.id
            """
        ).fetchall()
    ]
    total_hours = sum(float(x.get("hours_played") or 0.0) for x in rows)
    total_spent = sum(float(x.get("price_paid_eur") or 0.0) for x in rows)
    avg_eur_per_hour = round(total_spent / total_hours, 2) if total_hours > 0 else 0.0

    finished = sum(1 for x in rows if x.get("status") == "finished")
    dropped = sum(1 for x in rows if x.get("status") == "dropped")
    comp_denom = finished + dropped
    completion_rate = round((finished / comp_denom) * 100.0, 1) if comp_denom > 0 else 100.0

    ratings = [int(x["rating"]) for x in rows if x.get("rating") is not None]
    rating_dist = {str(i): 0 for i in range(1, 6)}
    for rv in ratings:
        if 1 <= rv <= 5:
            rating_dist[str(rv)] += 1

    plat_counter: Counter[str] = Counter()
    genre_counter: Counter[str] = Counter()
    scatter_points = []
    for x in rows:
        plat_counter[x.get("platform") or "Altro"] += 1
        for g in x.get("genres") or []:
            genre_counter[g] += 1
        if float(x.get("price_paid_eur") or 0) > 0 or float(x.get("hours_played") or 0) > 0:
            scatter_points.append({
                "id": x["id"],
                "title": x["title"],
                "price_eur": round(float(x.get("price_paid_eur") or 0), 2),
                "hours": round(float(x.get("hours_played") or 0), 2),
                "eur_per_hour": x.get("eur_per_hour"),
            })

    # Trend mensile ore da play_sessions + giochi finiti (12 mesi)
    monthly_hours: dict[str, float] = defaultdict(float)
    for sr in conn.execute("SELECT session_date, duration_min FROM play_sessions").fetchall():
        ym = str(sr["session_date"] or "")[:7]
        if len(ym) == 7:
            monthly_hours[ym] += float(sr["duration_min"] or 0) / 60.0

    monthly_finished: Counter[str] = Counter()
    for x in rows:
        if x.get("status") == "finished" and len(str(x.get("finished_at") or "")) >= 7:
            monthly_finished[str(x["finished_at"])[:7]] += 1

    now = datetime.now()
    months_12 = []
    for i in range(11, -1, -1):
        ym = (now.replace(day=1) - timedelta(days=i * 30)).strftime("%Y-%m")
        if not any(m["month"] == ym for m in months_12):
            months_12.append({
                "month": ym,
                "hours": round(monthly_hours.get(ym, 0.0), 1),
                "finished": monthly_finished.get(ym, 0),
            })

    best_value = sorted(
        [p for p in scatter_points if p["eur_per_hour"] is not None and p["hours"] > 0],
        key=lambda x: x["eur_per_hour"],
    )[:5]

    return {
        "total_games": len(rows),
        "total_hours": round(total_hours, 1),
        "total_spent_eur": round(total_spent, 2),
        "avg_eur_per_hour": avg_eur_per_hour,
        "finished_count": finished,
        "dropped_count": dropped,
        "completion_rate_pct": completion_rate,
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0.0,
        "rating_distribution": [{"stars": int(k), "count": v} for k, v in rating_dist.items()],
        "by_platform": [{"platform": k, "count": v} for k, v in plat_counter.most_common()],
        "by_genre": [{"genre": k, "count": v} for k, v in genre_counter.most_common(10)],
        "scatter_price_hours": scatter_points,
        "best_value": best_value,
        "monthly_trend": months_12,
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
        cur_year = datetime.now().year

        # GET /summary
        if method == "GET" and sub == "/summary":
            playing = conn.execute("SELECT COUNT(*) AS c FROM user_game_state WHERE status='playing'").fetchone()["c"]
            fin_yr = conn.execute(
                "SELECT COUNT(*) AS c FROM user_game_state WHERE status='finished' AND substr(COALESCE(NULLIF(finished_at,''), updated_at), 1, 4) = ?",
                (str(cur_year),),
            ).fetchone()["c"]
            hrs = conn.execute("SELECT COALESCE(SUM(hours_played), 0) AS h FROM user_game_state").fetchone()["h"] or 0.0
            return 200, {
                "summary": f"In corso: {playing} · Finiti quest'anno: {fin_yr} · Ore: {round(hrs, 1)}",
                "playing": playing,
                "finished_this_year": fin_yr,
                "total_hours": round(hrs, 1),
            }

        # GET /games
        if method == "GET" and sub == "/games":
            st_f = (query.get("status") or [""])[0].strip().lower()
            plat_f = (query.get("platform") or [""])[0].strip()
            genre_f = (query.get("genre") or [""])[0].strip().lower()
            q = (query.get("q") or [""])[0].strip().lower()

            sql = """
                SELECT g.*, s.status, s.hours_played, s.rating, s.started_at, s.finished_at, s.review_notes, s.updated_at
                FROM games g LEFT JOIN user_game_state s ON s.game_id = g.id
                WHERE 1=1
            """
            params: list[Any] = []
            scope = (query.get("scope") or ["all"])[0].strip().lower()
            if scope == "mine":
                sql += " AND (g.source != 'catalog_seed' OR s.rating IS NOT NULL OR s.hours_played > 0 OR s.status IN ('playing','finished','dropped','paused') OR COALESCE(s.review_notes,'') != '')"
            elif scope == "catalog":
                sql += " AND g.source IN ('catalog_seed', 'auto_feed', 'seed')"
            if st_f in VALID_STATUSES:
                sql += " AND s.status = ?"
                params.append(st_f)
            if plat_f:
                sql += " AND g.platform = ?"
                params.append(plat_f)
            sql += " ORDER BY CASE s.status WHEN 'playing' THEN 0 WHEN 'paused' THEN 1 WHEN 'backlog' THEN 2 WHEN 'finished' THEN 3 ELSE 4 END, s.updated_at DESC, g.id DESC"
            items = [_format_game(r) for r in conn.execute(sql, params).fetchall()]
            if genre_f:
                items = [x for x in items if genre_f in [g.lower() for g in x["genres"]]]
            if q:
                items = [x for x in items if q in x["title"].lower() or q in x["notes_mechanics"].lower() or q in x["store"].lower()]
            return 200, {"games": items, "total": len(items)}

        # POST /games
        if method == "POST" and sub == "/games":
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_required", "message": "Titolo obbligatorio."}
            platform = str(body.get("platform") or "PC").strip()
            if platform not in VALID_PLATFORMS:
                platform = "Altro"
            genres = body.get("genres") or ["indie"]
            if isinstance(genres, str):
                genres = [x.strip().lower() for x in genres.split(",") if x.strip()]
            else:
                genres = [str(x).strip().lower() for x in genres if str(x).strip()]
            status = str(body.get("status") or "backlog").strip().lower()
            if status not in VALID_STATUSES:
                status = "backlog"
            raw_r = body.get("rating")
            rating = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
            price = max(0.0, float(body.get("price_paid_eur") or 0.0))
            hrs = max(0.0, float(body.get("hours_played") or 0.0))
            now = mc.utc_now_iso()
            today = mc.local_today_str()

            cur = conn.execute(
                """
                INSERT INTO games(
                    title, platform, store, genres_json, release_year, hltb_main_hours,
                    price_paid_eur, is_coop, notes_mechanics, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title, platform, str(body.get("store") or "Steam").strip(),
                    json.dumps(genres, ensure_ascii=False), int(body.get("release_year") or 0),
                    float(body.get("hltb_main_hours") or 0.0), price,
                    1 if body.get("is_coop") or "co-op" in genres else 0,
                    str(body.get("notes_mechanics") or "").strip(),
                    str(body.get("source") or "manual").strip(), now,
                ),
            )
            gid = cur.lastrowid
            conn.execute(
                """
                INSERT INTO user_game_state(
                    game_id, status, hours_played, rating, started_at, finished_at, review_notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    gid, status, hrs, rating,
                    today if status in ("playing", "finished") else "",
                    today if status == "finished" else "",
                    str(body.get("review_notes") or "").strip(), now,
                ),
            )
            conn.commit()
            if rating is not None or status == "dropped":
                _recalculate_genre_preferences(conn)
            budget_res = None
            if body.get("send_to_budget") and price > 0:
                budget_res = _bridge_expense_to_budget(gid, title, price, str(body.get("store") or ""))
            return 201, {"ok": True, "game": _get_game(conn, gid), "budget_bridge": budget_res}

        # POST /games/{id}/rate
        m_rate = re.match(r"^/games/(\d+)/rate$", sub)
        if method == "POST" and m_rate:
            gid = int(m_rate.group(1))
            if not _get_game(conn, gid):
                return 404, {"error": "not_found"}
            raw_r = body.get("rating")
            new_r = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
            conn.execute("UPDATE user_game_state SET rating=?, updated_at=? WHERE game_id=?", (new_r, mc.utc_now_iso(), gid))
            conn.commit()
            prefs = _recalculate_genre_preferences(conn)
            return 200, {"ok": True, "game": _get_game(conn, gid), "genre_preferences": prefs}

        # POST /games/{id}/session
        m_sess = re.match(r"^/games/(\d+)/session$", sub)
        if method == "POST" and m_sess:
            gid = int(m_sess.group(1))
            g = _get_game(conn, gid)
            if not g:
                return 404, {"error": "not_found"}
            dur_min = max(1, int(body.get("duration_min") or 30))
            sess_date = str(body.get("session_date") or mc.local_today_str())[:10]
            notes = str(body.get("notes") or "").strip()
            conn.execute(
                "INSERT INTO play_sessions(game_id, session_date, duration_min, notes) VALUES (?, ?, ?, ?)",
                (gid, sess_date, dur_min, notes),
            )
            new_hrs = round(float(g.get("hours_played") or 0.0) + dur_min / 60.0, 2)
            new_st = g.get("status") or "playing"
            if new_st == "backlog":
                new_st = "playing"
            started = g.get("started_at") or sess_date
            conn.execute(
                "UPDATE user_game_state SET hours_played=?, status=?, started_at=?, updated_at=? WHERE game_id=?",
                (new_hrs, new_st, started, mc.utc_now_iso(), gid),
            )
            conn.commit()
            return 201, {"ok": True, "game": _get_game(conn, gid)}

        # PUT / PATCH / DELETE /games/{id}
        m_g = re.match(r"^/games/(\d+)$", sub)
        if m_g:
            gid = int(m_g.group(1))
            g = _get_game(conn, gid)
            if not g:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM games WHERE id=?", (gid,))
                conn.commit()
                _recalculate_genre_preferences(conn)
                return 200, {"ok": True, "deleted_id": gid}
            if method in ("PUT", "PATCH"):
                now = mc.utc_now_iso()
                today = mc.local_today_str()
                if any(k in body for k in ("title", "platform", "store", "genres", "release_year", "hltb_main_hours", "price_paid_eur", "is_coop", "notes_mechanics")):
                    gs = body.get("genres", g["genres"])
                    if isinstance(gs, str):
                        gs = [x.strip().lower() for x in gs.split(",") if x.strip()]
                    conn.execute(
                        "UPDATE games SET title=?, platform=?, store=?, genres_json=?, release_year=?, hltb_main_hours=?, price_paid_eur=?, is_coop=?, notes_mechanics=? WHERE id=?",
                        (
                            str(body.get("title", g["title"])).strip() or g["title"],
                            str(body.get("platform", g["platform"])),
                            str(body.get("store", g["store"])),
                            json.dumps(gs, ensure_ascii=False),
                            int(body.get("release_year", g["release_year"]) or 0),
                            float(body.get("hltb_main_hours", g["hltb_main_hours"]) or 0),
                            float(body.get("price_paid_eur", g["price_paid_eur"]) or 0),
                            1 if body.get("is_coop", g["is_coop"]) else 0,
                            str(body.get("notes_mechanics", g["notes_mechanics"])).strip(),
                            gid,
                        ),
                    )
                new_st = str(body.get("status", g["status"])).strip().lower()
                if new_st not in VALID_STATUSES:
                    new_st = g["status"]
                started = str(body.get("started_at", g.get("started_at") or (today if new_st in ("playing", "finished") else "")) or "")
                finished = str(body.get("finished_at", g.get("finished_at") or (today if new_st == "finished" else "")) or "")
                if new_st != "finished" and "finished_at" not in body:
                    finished = ""
                raw_r = body.get("rating", g["rating"])
                new_r = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
                conn.execute(
                    "UPDATE user_game_state SET status=?, hours_played=?, rating=?, started_at=?, finished_at=?, review_notes=?, updated_at=? WHERE game_id=?",
                    (
                        new_st, float(body.get("hours_played", g["hours_played"]) or 0), new_r,
                        started, finished, str(body.get("review_notes", g["review_notes"])).strip(), now, gid,
                    ),
                )
                conn.commit()
                _recalculate_genre_preferences(conn)
                return 200, {"ok": True, "game": _get_game(conn, gid)}

        # POST /recommend
        if method == "POST" and sub == "/recommend/start":
            jid = f"rec_{uuid.uuid4().hex[:12]}"
            now = mc.utc_now_iso()
            conn.execute(
                "INSERT INTO recommendation_jobs(id, created_at, updated_at, status, params_json) VALUES (?, ?, ?, 'running', ?)",
                (jid, now, now, json.dumps(body or {}, ensure_ascii=False)),
            )
            conn.commit()
            params_copy = dict(body or {})
            cfg_copy = ctx["cfg"]
            connect_fn = ctx["connect_db"]

            def _bg_worker() -> None:
                wconn = connect_fn()
                try:
                    wctx = {"cfg": cfg_copy, "connect_db": connect_fn, "publish_event": lambda *a, **k: None}
                    st_r, res_r = handle("POST", "/recommend", {}, params_copy, wctx)
                    status_str = "done" if st_r == 200 else "failed"
                    wconn.execute(
                        "UPDATE recommendation_jobs SET status=?, result_json=?, error=?, updated_at=? WHERE id=?",
                        (status_str, json.dumps(res_r, ensure_ascii=False), "" if status_str == "done" else str(res_r), mc.utc_now_iso(), jid),
                    )
                    wconn.commit()
                except Exception as exc:
                    try:
                        wconn.execute(
                            "UPDATE recommendation_jobs SET status='failed', error=?, updated_at=? WHERE id=?",
                            (str(exc), mc.utc_now_iso(), jid),
                        )
                        wconn.commit()
                    except Exception:
                        pass
                finally:
                    wconn.close()

            threading.Thread(target=_bg_worker, daemon=True).start()
            return 202, {"ok": True, "job_id": jid, "status": "running"}

        if method == "GET" and sub == "/recommend/status":
            jid = str((query.get("job_id") or [""])[0] or "").strip()
            if jid:
                row = conn.execute("SELECT * FROM recommendation_jobs WHERE id=?", (jid,)).fetchone()
            else:
                row = conn.execute("SELECT * FROM recommendation_jobs ORDER BY CASE WHEN status='running' THEN 0 ELSE 1 END, created_at DESC LIMIT 1").fetchone()
            if not row:
                return 200, {"ok": True, "job": None}
            res_obj = None
            if row["result_json"]:
                try:
                    res_obj = json.loads(row["result_json"])
                except Exception:
                    res_obj = None
            return 200, {
                "ok": True,
                "job": {
                    "job_id": row["id"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "result": res_obj,
                    "error": row["error"] or "",
                },
            }

        if method == "POST" and sub == "/recommend":
            platform = str(body.get("platform") or "").strip()
            mood_override = str(body.get("mood_override") or "").strip()
            max_h_raw = body.get("max_hours")
            max_hours = float(max_h_raw) if max_h_raw not in (None, "", 0, "0") else None
            include_new = bool(body.get("include_new", True))
            exclude_titles = {str(t).strip().lower() for t in (body.get("exclude_titles") or []) if str(t).strip()}

            for dr in conn.execute("SELECT suggested_title FROM suggestion_logs WHERE feedback = -1").fetchall():
                exclude_titles.add(str(dr["suggested_title"]).strip().lower())

            target_genres, want_coop, short_sess = _parse_mood_override(mood_override)
            prefs = {r["genre"]: float(r["weight"]) for r in conn.execute("SELECT genre, weight FROM genre_preferences").fetchall()}
            all_games = [
                _format_game(r)
                for r in conn.execute(
                    "SELECT g.*, s.status, s.hours_played, s.rating, s.started_at, s.finished_at, s.review_notes, s.updated_at FROM games g JOIN user_game_state s ON s.game_id = g.id"
                ).fetchall()
            ]
            all_excl = set(exclude_titles)
            cands: list[tuple[float, dict[str, Any]]] = []
            for gm in all_games:
                tl = gm["title"].strip().lower()
                if gm["status"] in ("finished", "dropped"):
                    all_excl.add(tl)
                    continue
                if tl in exclude_titles:
                    continue
                if platform and gm["platform"].lower() != platform.lower():
                    continue
                if max_hours and float(gm.get("hltb_main_hours") or 0) > max_hours:
                    continue
                g_set = {x.lower() for x in gm["genres"]}
                if mood_override:
                    if want_coop and not gm.get("is_coop") and "co-op" not in g_set:
                        continue
                    if target_genres and not (g_set & target_genres):
                        continue
                    if short_sess and not (g_set & {"roguelike", "puzzle", "platform", "rilassante"}):
                        continue
                    sc = 10.0 + len(g_set & target_genres)
                else:
                    gw = [prefs.get(x, 1.0) for x in g_set] or [1.0]
                    sc = sum(gw) / len(gw)
                    if gm["status"] == "playing":
                        sc += 0.5
                cands.append((sc, gm))

            cands.sort(key=lambda x: (-x[0], float(x[1].get("hltb_main_hours") or 999)))
            decision_meta = {"backend": "rules", "fallback_used": True, "candidate_count": len(cands)}
            selected_games = cands[:5]
            try:
                import decision_engine as _de
                if cands:
                    _cands_de = [
                        {
                            "id": gm["id"],
                            "title": gm["title"],
                            "genres": gm.get("genres") or [],
                            "rule_score": float(sc),
                            "_pair": (sc, gm),
                        }
                        for sc, gm in cands[:20]
                    ]
                    _q_de = f"Quale gioco consigliare ora{(' per voglia ' + mood_override) if mood_override else ''}?"
                    _ranked, decision_meta = _de.rank_candidates(ctx["cfg"], _q_de, _cands_de, top_k=5, task="backlog_giochi_recommend")
                    if _ranked:
                        selected_games = [r["_pair"] for r in _ranked if "_pair" in r][:5]
            except Exception:
                pass
            now = mc.utc_now_iso()
            backlog_picks = []
            for _sc, gm in selected_games:
                reason = (
                    f"Coerente con la tua voglia '{mood_override}' ({', '.join(gm['genres'])})."
                    if mood_override
                    else f"In linea con i tuoi generi preferiti ({', '.join(gm['genres'])})."
                )
                cur = conn.execute(
                    "INSERT INTO suggestion_logs(created_at, mood_override, platform_filter, max_session_min, suggested_title, reason_it, feedback) VALUES (?, ?, ?, ?, ?, ?, NULL)",
                    (now, mood_override or None, platform or None, 30 if short_sess else None, gm["title"], reason),
                )
                backlog_picks.append({
                    "log_id": cur.lastrowid,
                    "game_id": gm["id"],
                    "title": gm["title"],
                    "platform": gm["platform"],
                    "genres": gm["genres"],
                    "hltb_main_hours": gm["hltb_main_hours"],
                    "is_coop": bool(gm["is_coop"]),
                    "notes_mechanics": gm["notes_mechanics"],
                    "synopsis_it": gm.get("synopsis_it") or "",
                    "synopsis_lang": gm.get("synopsis_lang") or "it",
                    "is_auto_fresh": bool(gm.get("is_auto_fresh")),
                    "reason_it": reason,
                    "source": gm.get("source") or "backlog",
                })
                all_excl.add(gm["title"].strip().lower())

            discoveries = []
            if include_new:
                top_g = [k for k, _ in sorted(prefs.items(), key=lambda x: -x[1])]
                for p in _llm_discover_games(ctx["cfg"], platform, mood_override, target_genres, top_g, all_excl, max_hours):
                    cur = conn.execute(
                        "INSERT INTO suggestion_logs(created_at, mood_override, platform_filter, max_session_min, suggested_title, reason_it, feedback) VALUES (?, ?, ?, ?, ?, ?, NULL)",
                        (now, mood_override or None, platform or None, 30 if short_sess else None, p["title"], p["reason_it"]),
                    )
                    p["log_id"] = cur.lastrowid
                    discoveries.append(p)
            conn.commit()
            return 200, {
                "ok": True,
                "mood_override": mood_override,
                "backlog_picks": backlog_picks,
                "discoveries": discoveries,
                "decision_meta": decision_meta,
            }

        # POST /recommend/feedback
        if method == "POST" and sub == "/recommend/feedback":
            lid = int(body.get("log_id") or 0)
            fb = int(body.get("feedback") or 0)
            if fb not in (-1, 0, 1):
                return 400, {"error": "invalid_feedback"}
            conn.execute("UPDATE suggestion_logs SET feedback=? WHERE id=?", (fb, lid))
            conn.commit()
            return 200, {"ok": True, "log_id": lid, "feedback": fb}

        # GET /analytics
        if method == "GET" and sub == "/analytics":
            return 200, _compute_analytics(conn)

        # GET /export.csv
        if method == "GET" and sub == "/export.csv":
            rows = [
                _format_game(r)
                for r in conn.execute(
                    "SELECT g.*, s.status, s.hours_played, s.rating, s.started_at, s.finished_at, s.review_notes, s.updated_at FROM games g LEFT JOIN user_game_state s ON s.game_id = g.id ORDER BY g.title ASC"
                ).fetchall()
            ]
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow([
                "id", "title", "platform", "store", "genres", "release_year", "hltb_main_hours",
                "price_paid_eur", "hours_played", "eur_per_hour", "is_coop", "status", "rating",
                "started_at", "finished_at", "notes_mechanics",
            ])
            for gm in rows:
                w.writerow([
                    gm["id"], gm["title"], gm["platform"], gm["store"], "|".join(gm["genres"]),
                    gm["release_year"], gm["hltb_main_hours"], gm["price_paid_eur"],
                    gm["hours_played"], "" if gm["eur_per_hour"] is None else gm["eur_per_hour"],
                    gm["is_coop"], gm["status"], "" if gm["rating"] is None else gm["rating"],
                    gm["started_at"], gm["finished_at"], gm["notes_mechanics"],
                ])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"backlog_giochi_{mc.local_today_str()}.csv",
            }

        if method == "POST" and sub == "/catalog/dismiss":
            item_id = body.get("id")
            force = bool(body.get("force", False))
            reason = str(body.get("reason") or "not_interested").strip()
            if item_id is not None:
                try:
                    gid = int(item_id)
                except (TypeError, ValueError):
                    return 400, {"error": "invalid_id"}
                row = _get_game(conn, gid)
                if not row:
                    return 404, {"error": "not_found"}
                if not force and (row.get("rating") is not None or row.get("status") in ("playing", "finished")):
                    return 409, {"error": "protected_state", "message": "Gioco già valutato o in corso/finito: passa force=true per confermare."}
                ikey = catalog_lifecycle.normalize_item_key(row["title"], "gioco")
                genres = row.get("genres") or []
                catalog_lifecycle.record_dismissal(conn, ikey, row["title"], str(row.get("external_id") or ""), str(row.get("source") or ""), genres, reason)
                conn.execute("DELETE FROM play_sessions WHERE game_id=?", (gid,))
                conn.execute("DELETE FROM user_game_state WHERE game_id=?", (gid,))
                conn.execute("DELETE FROM games WHERE id=?", (gid,))
                for g in genres:
                    conn.execute("UPDATE genre_preferences SET weight = MAX(0.2, weight - 0.1) WHERE genre=?", (g,))
                conn.commit()
                return 200, {"ok": True, "item_key": ikey, "deleted_id": gid}
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_or_id_required"}
            genres = body.get("genres") if isinstance(body.get("genres"), list) else []
            ikey = catalog_lifecycle.normalize_item_key(title, "gioco")
            catalog_lifecycle.record_dismissal(conn, ikey, title, str(body.get("external_id") or ""), str(body.get("external_source") or ""), genres, reason)
            for g in genres:
                conn.execute("UPDATE genre_preferences SET weight = MAX(0.2, weight - 0.1) WHERE genre=?", (g,))
            conn.commit()
            return 200, {"ok": True, "item_key": ikey}

        if method == "GET" and sub == "/catalog/dismissed":
            return 200, {"items": catalog_lifecycle.list_dismissed(conn)}

        if method == "POST" and sub == "/catalog/dismissed/restore":
            ikey = str(body.get("item_key") or "").strip()
            if not ikey:
                return 400, {"error": "item_key_required"}
            ok = catalog_lifecycle.remove_dismissal(conn, ikey)
            conn.commit()
            return 200, {"ok": ok, "item_key": ikey}

        if method == "POST" and sub == "/catalog/refresh":
            cfg = ctx["cfg"]
            ccfg = catalog_lifecycle.get_catalog_config(cfg)
            max_new = max(1, int(ccfg.get("max_new_per_domain", 8)))
            added = 0
            skipped_dismissed = 0
            skipped_existing = 0
            notes: list[str] = []
            existing_titles = {str(r["title"]).strip().lower() for r in conn.execute("SELECT title FROM games").fetchall()}
            existing_ext = {str(r["external_id"]).strip() for r in conn.execute("SELECT external_id FROM games WHERE external_id!=''").fetchall()}
            now = mc.utc_now_iso()
            # Steam Store pubblica (featured categories)
            try:
                sdata = catalog_lifecycle.http_get_json("https://store.steampowered.com/api/featuredcategories?cc=IT&l=italian", timeout=8.0)
                pool = []
                for sec in ("top_sellers", "new_releases", "specials"):
                    pool.extend(((sdata.get(sec) or {}).get("items") or []))
                for it in pool:
                    if added >= max_new:
                        break
                    title = str(it.get("name") or "").strip()
                    if not title:
                        continue
                    ext_id = f"steam:{it.get('id')}"
                    ikey = catalog_lifecycle.normalize_item_key(title, "gioco")
                    if catalog_lifecycle.is_dismissed(conn, ikey, ext_id):
                        skipped_dismissed += 1
                        continue
                    if title.lower() in existing_titles or ext_id in existing_ext:
                        skipped_existing += 1
                        continue
                    price = round(float(it.get("final_price") or 0) / 100.0, 2)
                    cur = conn.execute(
                        """
                        INSERT INTO games(
                            title, platform, store, genres_json, release_year, hltb_main_hours,
                            price_paid_eur, is_coop, notes_mechanics, synopsis_it, synopsis_lang,
                            external_id, source, is_auto_fresh, added_at, created_at
                        ) VALUES (?, 'PC', 'Steam', '[]', 0, 0, ?, 0, '', '', 'it', ?, 'auto_feed', 1, ?, ?)
                        """,
                        (title, price, ext_id, now, now),
                    )
                    conn.execute(
                        "INSERT OR IGNORE INTO user_game_state(game_id, status, hours_played, rating, started_at, finished_at, review_notes, updated_at) VALUES (?, 'backlog', 0, NULL, '', '', '', ?)",
                        (cur.lastrowid, now),
                    )
                    existing_titles.add(title.lower())
                    existing_ext.add(ext_id)
                    added += 1
                notes.append("steam_ok")
            except Exception as exc:
                notes.append(f"steam_err:{exc}")

            conn.commit()
            pruned = catalog_lifecycle.prune_stale_auto_items(
                conn, "games", "source", "created_at", cfg,
                state_table="user_game_state", state_fk="game_id",
                protected_statuses=("playing", "finished", "saved"),
            )
            catalog_lifecycle.log_refresh(conn, "manual_or_scheduled", added, pruned, skipped_dismissed, skipped_existing, ";".join(notes))
            return 200, {"ok": True, "added": added, "pruned": pruned, "skipped_dismissed": skipped_dismissed, "skipped_existing": skipped_existing, "note": ";".join(notes)}

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
