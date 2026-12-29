"""
Plugin autonomo `film_serie` — Videoteca virtuale & Suggeritore Film / Serie TV.
DB dedicato: `data/plugins/film_serie.db`.
Token TMDB opzionale (mai loggato né esposto): `data/plugins/tmdb_token.txt`.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import re
import sqlite3
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import catalog_lifecycle
import morning_core as mc
import morning_llm
import morning_plugins

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("film_serie_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

TMDB_TOKEN_FILE = morning_plugins.PLUGIN_DATA_DIR / "tmdb_token.txt"

VALID_GENRES = (
    "comico", "fantascienza", "thriller", "drammatico", "azione",
    "animazione", "documentario", "horror", "fantasy", "storico",
)
VALID_STATUSES = ("watchlist", "watching", "watched", "dropped")

MOOD_GENRE_MAP = {
    "comico": ["comico", "commedia", "satira", "ironico", "comedy"],
    "commedia": ["comico", "commedia", "satira", "ironico", "comedy"],
    "comedy": ["comico", "commedia", "satira", "ironico", "comedy"],
    "ridere": ["comico", "commedia", "satira", "ironico"],
    "divertente": ["comico", "commedia", "satira", "ironico"],
    "leggero": ["comico", "commedia", "animazione", "romantico"],
    "senza impegno": ["comico", "commedia", "animazione"],
    "satira": ["satira", "commedia", "comico"],
    "sci-fi": ["sci-fi", "fantascienza", "cyberpunk", "distopia"],
    "scifi": ["sci-fi", "fantascienza", "cyberpunk", "distopia"],
    "fantascienza": ["sci-fi", "fantascienza", "cyberpunk", "distopia"],
    "spazio": ["sci-fi", "fantascienza"],
    "mind-bending": ["sci-fi", "fantascienza", "thriller", "mistero"],
    "thriller": ["thriller", "giallo", "crime", "mistero", "noir"],
    "giallo": ["thriller", "giallo", "crime", "mistero", "noir"],
    "crime": ["crime", "thriller", "giallo", "noir"],
    "mistero": ["mistero", "giallo", "thriller"],
    "suspense": ["thriller", "giallo", "mistero"],
    "tensione": ["thriller", "horror", "crime"],
    "dramma": ["drammatico", "drama"],
    "drammatico": ["drammatico", "drama"],
    "azione": ["azione", "action", "avventura"],
    "adrenalina": ["azione", "thriller"],
    "avventura": ["avventura", "azione", "fantasy"],
    "animazione": ["animazione", "anime", "animation"],
    "anime": ["animazione", "anime"],
    "documentario": ["documentario", "documentary"],
    "horror": ["horror", "thriller"],
    "paura": ["horror", "thriller"],
    "fantasy": ["fantasy", "avventura"],
    "storico": ["storico", "history", "biografico"],
    "biografico": ["biografico", "storico", "drammatico"],
    "romantico": ["romantico", "romance", "commedia"],
    "amore": ["romantico", "drammatico"],
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS media_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    original_title TEXT NOT NULL DEFAULT '',
    media_type TEXT NOT NULL DEFAULT 'film',
    year INTEGER NOT NULL DEFAULT 0,
    genres_json TEXT NOT NULL DEFAULT '[]',
    runtime_min INTEGER NOT NULL DEFAULT 0,
    seasons_count INTEGER NOT NULL DEFAULT 0,
    episodes_total INTEGER NOT NULL DEFAULT 0,
    director_or_creator TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    synopsis_it TEXT NOT NULL DEFAULT '',
    external_id TEXT NOT NULL DEFAULT '',
    external_source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_media_state (
    media_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'watchlist',
    rating INTEGER DEFAULT NULL,
    current_season INTEGER NOT NULL DEFAULT 1,
    current_episode INTEGER NOT NULL DEFAULT 0,
    rewatch_count INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    mood_tags_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (media_id) REFERENCES media_items(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS suggestion_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'entrambi',
    mood_override TEXT DEFAULT NULL,
    suggested_title TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'film',
    reason_it TEXT NOT NULL DEFAULT '',
    feedback INTEGER DEFAULT NULL,
    media_id INTEGER DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS genre_preferences (
    genre TEXT PRIMARY KEY,
    weight REAL NOT NULL DEFAULT 1.0
);
"""


def _init_and_seed(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    catalog_lifecycle.ensure_lifecycle_tables(conn)
    catalog_lifecycle.ensure_column(conn, "media_items", "synopsis_lang", "TEXT DEFAULT 'it'")
    catalog_lifecycle.ensure_column(conn, "media_items", "is_auto_fresh", "INTEGER DEFAULT 0")
    catalog_lifecycle.ensure_column(conn, "media_items", "added_at", "TEXT DEFAULT ''")
    now = mc.utc_now_iso()
    for g in VALID_GENRES:
        conn.execute("INSERT OR IGNORE INTO genre_preferences(genre, weight) VALUES (?, 1.0)", (g,))

    existing_pairs = {
        (str(r["title"]).strip().lower(), str(r["media_type"]).strip().lower())
        for r in conn.execute("SELECT title, media_type FROM media_items").fetchall()
    }
    for item in seed_data.SEED_MEDIA:
        mt_i = str(item.get("media_type", "film")).strip().lower()
        pair = (item["title"].strip().lower(), mt_i)
        if pair in existing_pairs:
            continue
        item_key = catalog_lifecycle.normalize_item_key(item["title"], mt_i)
        if catalog_lifecycle.is_dismissed(conn, item_key):
            continue
        cur = conn.execute(
            """
            INSERT INTO media_items(
                title, original_title, media_type, year, genres_json, runtime_min,
                seasons_count, episodes_total, director_or_creator, country,
                synopsis_it, external_id, external_source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'seed', ?)
            """,
            (
                item["title"],
                item["original_title"],
                mt_i,
                int(item["year"]),
                json.dumps(item["genres"], ensure_ascii=False),
                int(item["runtime_min"]),
                int(item["seasons_count"]),
                int(item["episodes_total"]),
                item["director_or_creator"],
                item["country"],
                item["synopsis_it"],
                now,
            ),
        )
        mid = cur.lastrowid
        conn.execute(
            """
            INSERT OR IGNORE INTO user_media_state(
                media_id, status, rating, current_season, current_episode, rewatch_count,
                started_at, finished_at, notes, mood_tags_json, updated_at
            ) VALUES (?, 'watchlist', NULL, 1, 0, 0, '', '', '', '[]', ?)
            """,
            (mid, now),
        )
        existing_pairs.add(pair)

    # Caricamento idempotente catalog_extra.json (250+ titoli reali)
    extra_path = _HERE / "catalog_extra.json"
    if extra_path.is_file():
        try:
            extra_items = json.loads(extra_path.read_text(encoding="utf-8"))
        except Exception:
            extra_items = []
        for item in extra_items:
            title = str(item.get("title") or "").strip()
            mt_i = str(item.get("media_type") or "film").strip().lower()
            if not title or mt_i not in ("film", "serie"):
                continue
            pair = (title.lower(), mt_i)
            syn = str(item.get("synopsis_it") or "").strip()
            if pair in existing_pairs:
                # Backfill solo se vecchia sinossi vuota o troppo corta
                row_ex = conn.execute("SELECT id, synopsis_it FROM media_items WHERE lower(title)=? AND media_type=?", (pair[0], pair[1])).fetchone()
                if row_ex and len(str(row_ex["synopsis_it"] or "").strip()) < 70 and len(syn) >= 70:
                    conn.execute("UPDATE media_items SET synopsis_it=?, synopsis_lang='it' WHERE id=?", (syn, row_ex["id"]))
                continue
            item_key = catalog_lifecycle.normalize_item_key(title, mt_i)
            if catalog_lifecycle.is_dismissed(conn, item_key):
                continue
            cur = conn.execute(
                """
                INSERT INTO media_items(
                    title, original_title, media_type, year, genres_json, runtime_min,
                    seasons_count, episodes_total, director_or_creator, country,
                    synopsis_it, synopsis_lang, external_id, external_source, is_auto_fresh, added_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'it', '', 'catalog_seed', 0, ?, ?)
                """,
                (
                    title,
                    str(item.get("original_title") or title),
                    mt_i,
                    int(item.get("year") or 0),
                    json.dumps(item.get("genres") or [], ensure_ascii=False),
                    int(item.get("runtime_min") or 90),
                    int(item.get("seasons_count") or 1),
                    int(item.get("episodes_total") or 1),
                    str(item.get("director_or_creator") or ""),
                    str(item.get("country") or ""),
                    syn,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO user_media_state(
                    media_id, status, rating, current_season, current_episode, rewatch_count,
                    started_at, finished_at, notes, mood_tags_json, updated_at
                ) VALUES (?, 'watchlist', NULL, 1, 0, 0, '', '', '', '[]', ?)
                """,
                (cur.lastrowid, now),
            )
            existing_pairs.add(pair)
    conn.commit()


def _format_item(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["genres"] = json.loads(d.pop("genres_json", "[]") or "[]")
    d["mood_tags"] = json.loads(d.pop("mood_tags_json", "[]") or "[]")
    return d


def _get_item(conn: sqlite3.Connection, mid: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT m.*, s.status, s.rating, s.current_season, s.current_episode,
               s.rewatch_count, s.started_at, s.finished_at, s.notes, s.mood_tags_json, s.updated_at
        FROM media_items m
        LEFT JOIN user_media_state s ON s.media_id = m.id
        WHERE m.id = ?
        """,
        (mid,),
    ).fetchone()
    return _format_item(row) if row else None


def _recalculate_genre_preferences(conn: sqlite3.Connection) -> dict[str, float]:
    weights: dict[str, float] = {g: 1.0 for g in VALID_GENRES}
    rows = conn.execute(
        """
        SELECT m.genres_json, s.rating, s.status
        FROM media_items m
        JOIN user_media_state s ON s.media_id = m.id
        WHERE s.rating IS NOT NULL OR s.status = 'dropped'
        """
    ).fetchall()
    for r in rows:
        genres = json.loads(r["genres_json"] or "[]")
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
        for g in genres:
            gl = str(g).lower().strip()
            weights[gl] = round(max(0.1, min(5.0, weights.get(gl, 1.0) + delta)), 3)

    # Considera anche feedback dai suggestion_logs collegati a media_items
    frows = conn.execute(
        """
        SELECT sl.feedback, m.genres_json
        FROM suggestion_logs sl
        JOIN media_items m ON m.id = sl.media_id
        WHERE sl.feedback IN (1, -1)
        """
    ).fetchall()
    for fr in frows:
        delta = 0.25 if fr["feedback"] == 1 else -0.25
        for g in json.loads(fr["genres_json"] or "[]"):
            gl = str(g).lower().strip()
            weights[gl] = round(max(0.1, min(5.0, weights.get(gl, 1.0) + delta)), 3)

    for g, w in weights.items():
        conn.execute(
            "INSERT INTO genre_preferences(genre, weight) VALUES (?, ?) ON CONFLICT(genre) DO UPDATE SET weight=excluded.weight",
            (g, w),
        )
    conn.commit()
    return weights


def _parse_mood_override(mood_raw: str) -> tuple[set[str], int | None]:
    """Estrae i generi richiesti e eventuale limite durata da `mood_override`."""
    m = (mood_raw or "").strip().lower()
    if not m:
        return set(), None
    target_genres: set[str] = set()
    max_rt: int | None = None
    if any(k in m for k in ("corto", "breve", "100m", "veloce", "90m")):
        max_rt = 105
    for k, gs in MOOD_GENRE_MAP.items():
        if k in m:
            target_genres.update(gs)
    for g in VALID_GENRES:
        if g in m:
            target_genres.add(g)
    return target_genres, max_rt


def _llm_discover_titles(
    cfg: dict[str, Any],
    mode: str,
    mood_override: str,
    target_genres: set[str],
    top_genres: list[str],
    exclude_titles: set[str],
    max_runtime_min: int | None,
) -> list[dict[str, Any]]:
    """Genera fino a 3 nuove scoperte via modello locale sotto ModelSemaphore, con fallback pulito."""
    try:
        sem = morning_llm.ModelSemaphore(mc.resolve_path(cfg["paths"]["model_lock"]))
        if not sem.acquire(timeout_sec=2.0):
            return []
        try:
            want_type = "solo film" if mode == "film" else ("solo serie TV" if mode == "serie" else "mix di film e serie TV")
            excl_list = ", ".join(sorted(list(exclude_titles))[:35])
            constraint = (
                f"VINCOLO ASSOLUTO VOGLIA DEL MOMENTO: {mood_override} (generi ammessi: {', '.join(sorted(target_genres)) or mood_override}). "
                "Non suggerire nulla fuori da questa richiesta."
                if mood_override
                else f"Generi preferiti dall'utente: {', '.join(top_genres[:4]) or 'vari'}."
            )
            rt_note = f" Durata massima: {max_runtime_min} minuti." if max_runtime_min else ""
            prompt = (
                f"Suggerisci esattamente 3 titoli reali ({want_type}). {constraint}{rt_note}\n"
                f"NON suggerire nessuno di questi titoli già visti o presenti: {excl_list}.\n"
                'Rispondi SOLO con JSON valido: {"suggestions": [{"title": "...", "media_type": "film|serie", "year": 2020, '
                '"genres": ["comico"], "runtime_min": 100, "seasons_count": 0, "episodes_total": 0, '
                '"director_or_creator": "...", "reason_it": "1 frase concreta in italiano"}]}'
            )
            raw = morning_llm.call_ollama_fast(cfg, prompt, timeout=25)
            if not raw:
                return []
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if not m:
                return []
            parsed = json.loads(m.group(0))
            out = []
            for s in (parsed.get("suggestions") or [])[:3]:
                t = str(s.get("title") or "").strip()
                if not t or t.lower() in exclude_titles:
                    continue
                mt = str(s.get("media_type") or ("serie" if mode == "serie" else "film")).lower().strip()
                if mt not in ("film", "serie"):
                    mt = "serie" if mode == "serie" else "film"
                if mode in ("film", "serie") and mt != mode:
                    continue
                gs = [str(x).lower().strip() for x in (s.get("genres") or []) if str(x).strip()]
                if target_genres and not (set(gs) & target_genres):
                    continue
                out.append({
                    "title": t,
                    "media_type": mt,
                    "year": int(s.get("year") or 0),
                    "genres": gs or (list(target_genres)[:1] if target_genres else ["drammatico"]),
                    "runtime_min": int(s.get("runtime_min") or (105 if mt == "film" else 42)),
                    "seasons_count": int(s.get("seasons_count") or (1 if mt == "serie" else 0)),
                    "episodes_total": int(s.get("episodes_total") or (8 if mt == "serie" else 0)),
                    "director_or_creator": str(s.get("director_or_creator") or ""),
                    "reason_it": str(s.get("reason_it") or "Nuova proposta compatibile con i tuoi gusti."),
                    "source": "llm",
                })
            return out
        finally:
            sem.release()
    except Exception:
        return []


def _search_external(q: str, media_type: str) -> dict[str, Any]:
    q_clean = (q or "").strip()
    if not q_clean:
        return {"results": [], "source": "none", "note": "Query vuota"}

    results: list[dict[str, Any]] = []
    # 1. TMDB se token presente
    tmdb_tok = TMDB_TOKEN_FILE.read_text(encoding="utf-8").strip() if TMDB_TOKEN_FILE.is_file() else ""
    if tmdb_tok:
        try:
            endpoint = "movie" if media_type == "film" else "tv"
            url = f"https://api.themoviedb.org/3/search/{endpoint}?query={urllib.parse.quote(q_clean)}&language=it-IT"
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tmdb_tok}", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            for r in (data.get("results") or [])[:8]:
                title = r.get("title") or r.get("name") or ""
                orig = r.get("original_title") or r.get("original_name") or title
                date_s = str(r.get("release_date") or r.get("first_air_date") or "")
                yr = int(date_s[:4]) if len(date_s) >= 4 and date_s[:4].isdigit() else 0
                results.append({
                    "title": title,
                    "original_title": orig,
                    "media_type": media_type,
                    "year": yr,
                    "genres": [],
                    "runtime_min": 110 if media_type == "film" else 45,
                    "seasons_count": 0 if media_type == "film" else 1,
                    "episodes_total": 0 if media_type == "film" else 10,
                    "director_or_creator": "",
                    "country": "",
                    "synopsis_it": str(r.get("overview") or "")[:360],
                    "external_id": str(r.get("id") or ""),
                    "external_source": "tmdb",
                })
            return {"results": results, "source": "tmdb", "note": ""}
        except Exception as exc:
            # Fallback pulito a TVMaze se serie
            if media_type != "serie":
                return {"results": [], "source": "tmdb", "note": f"TMDB non raggiungibile: {exc}"}

    # 2. TVMaze (senza chiave) per le serie
    if media_type == "serie":
        try:
            url = f"https://api.tvmaze.com/search/shows?q={urllib.parse.quote(q_clean)}"
            req = urllib.request.Request(url, headers={"User-Agent": "MorningAI/1.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                arr = json.loads(resp.read().decode("utf-8", errors="replace"))
            en_to_it = {
                "comedy": "comico", "science-fiction": "fantascienza", "thriller": "thriller",
                "drama": "drammatico", "action": "azione", "anime": "animazione",
                "documentary": "documentario", "horror": "horror", "fantasy": "fantasy", "history": "storico",
            }
            for item in (arr or [])[:8]:
                sh = item.get("show") or {}
                prem = str(sh.get("premiered") or "")
                yr = int(prem[:4]) if len(prem) >= 4 and prem[:4].isdigit() else 0
                raw_sum = re.sub(r"<[^>]+>", "", str(sh.get("summary") or "")).strip()
                gs = [en_to_it[g.lower()] for g in (sh.get("genres") or []) if g.lower() in en_to_it]
                results.append({
                    "title": str(sh.get("name") or ""),
                    "original_title": str(sh.get("name") or ""),
                    "media_type": "serie",
                    "year": yr,
                    "genres": gs or ["drammatico"],
                    "runtime_min": int(sh.get("averageRuntime") or sh.get("runtime") or 45),
                    "seasons_count": 1,
                    "episodes_total": 10,
                    "director_or_creator": "",
                    "country": str(((sh.get("network") or {}).get("country") or {}).get("name") or ""),
                    "synopsis_it": raw_sum[:360],
                    "external_id": str(sh.get("id") or ""),
                    "external_source": "tvmaze",
                })
            return {"results": results, "source": "tvmaze", "note": ""}
        except Exception as exc:
            return {"results": [], "source": "tvmaze", "note": f"TVMaze non raggiungibile o offline: {exc}"}

    return {
        "results": [],
        "source": "none",
        "note": "Per cercare film esterni imposta il token TMDB opzionale in Impostazioni (o inserisci il titolo manualmente).",
    }


def _compute_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = [
        _format_item(r)
        for r in conn.execute(
            """
            SELECT m.*, s.status, s.rating, s.current_season, s.current_episode,
                   s.rewatch_count, s.started_at, s.finished_at, s.notes, s.mood_tags_json, s.updated_at
            FROM media_items m
            JOIN user_media_state s ON s.media_id = m.id
            """
        ).fetchall()
    ]
    films_watched = 0
    series_completed = 0
    series_watching = 0
    episodes_watched = 0
    total_minutes = 0
    dropped_count = 0
    ratings: list[int] = []
    rating_dist = {str(i): 0 for i in range(1, 6)}
    genre_counter: Counter[str] = Counter()
    decade_counter: Counter[str] = Counter()
    director_counter: Counter[str] = Counter()
    monthly_counter: Counter[str] = Counter()
    daily_counter: Counter[str] = Counter()

    for it in rows:
        st = it.get("status") or "watchlist"
        mt = it.get("media_type") or "film"
        rt = int(it.get("runtime_min") or (105 if mt == "film" else 42))
        rw = int(it.get("rewatch_count") or 0)

        if st == "dropped":
            dropped_count += 1
        if mt == "film" and st == "watched":
            films_watched += 1
            total_minutes += rt * (1 + rw)
        elif mt == "serie":
            if st == "watched":
                series_completed += 1
                eps = max(int(it.get("episodes_total") or 0), int(it.get("current_episode") or 0))
                episodes_watched += eps * (1 + rw)
                total_minutes += eps * rt * (1 + rw)
            elif st in ("watching", "dropped"):
                if st == "watching":
                    series_watching += 1
                eps = int(it.get("current_episode") or 0)
                episodes_watched += eps
                total_minutes += eps * rt

        if it.get("rating") is not None:
            rv = int(it["rating"])
            if 1 <= rv <= 5:
                ratings.append(rv)
                rating_dist[str(rv)] += 1

        if st in ("watched", "watching"):
            for g in it.get("genres") or []:
                genre_counter[g] += 1
            yr = int(it.get("year") or 0)
            if yr >= 1920:
                dec = f"{(yr // 10) * 10}s"
                decade_counter[dec] += 1
            dc = str(it.get("director_or_creator") or "").strip()
            if dc:
                director_counter[dc] += 1

        act_date = str(it.get("finished_at") or it.get("updated_at") or "")[:10]
        if st in ("watched", "watching") and len(act_date) == 10:
            monthly_counter[act_date[:7]] += 1
            daily_counter[act_date] += 1

    # Ultimi 12 mesi ordinati
    now = datetime.now()
    months_12 = []
    for i in range(11, -1, -1):
        dt = (now.replace(day=1) - timedelta(days=i * 30))
        ym = dt.strftime("%Y-%m")
        if not any(m["month"] == ym for m in months_12):
            months_12.append({"month": ym, "count": monthly_counter.get(ym, 0)})

    # Heatmap ultimi 90 giorni
    heatmap_90 = []
    for i in range(89, -1, -1):
        ds = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        heatmap_90.append({"date": ds, "count": daily_counter.get(ds, 0)})

    finished_total = films_watched + series_completed
    comp_denom = finished_total + dropped_count
    completion_rate = round((finished_total / comp_denom) * 100.0, 1) if comp_denom else 100.0

    return {
        "total_items": len(rows),
        "films_watched": films_watched,
        "series_completed": series_completed,
        "series_watching": series_watching,
        "episodes_watched": episodes_watched,
        "total_hours": round(total_minutes / 60.0, 1),
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0.0,
        "rated_count": len(ratings),
        "dropped_count": dropped_count,
        "completion_rate_pct": completion_rate,
        "rating_distribution": [{"stars": int(k), "count": v} for k, v in rating_dist.items()],
        "by_genre": [{"genre": k, "count": v} for k, v in genre_counter.most_common(10)],
        "by_decade": [{"decade": k, "count": v} for k, v in sorted(decade_counter.items())],
        "top_directors": [{"name": k, "count": v} for k, v in director_counter.most_common(6)],
        "monthly_trend": months_12,
        "heatmap": heatmap_90,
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

        # GET /summary
        if method == "GET" and sub == "/summary":
            fw = conn.execute(
                "SELECT COUNT(*) AS c FROM media_items m JOIN user_media_state s ON s.media_id=m.id WHERE m.media_type='film' AND s.status='watched'"
            ).fetchone()["c"]
            sw = conn.execute(
                "SELECT COUNT(*) AS c FROM media_items m JOIN user_media_state s ON s.media_id=m.id WHERE m.media_type='serie' AND s.status='watched'"
            ).fetchone()["c"]
            ing = conn.execute(
                "SELECT COUNT(*) AS c FROM user_media_state WHERE status='watching'"
            ).fetchone()["c"]
            return 200, {
                "summary": f"Visti: {fw} film · {sw} serie · In corso: {ing}",
                "films_watched": fw,
                "series_watched": sw,
                "watching": ing,
            }

        # GET /items
        if method == "GET" and sub == "/items":
            mt = (query.get("media_type") or ["all"])[0].strip().lower()
            st_f = (query.get("status") or [""])[0].strip().lower()
            genre_f = (query.get("genre") or [""])[0].strip().lower()
            min_r = (query.get("min_rating") or [""])[0].strip()
            q = (query.get("q") or [""])[0].strip().lower()
            sort = (query.get("sort") or ["updated"])[0].strip().lower()
            scope = (query.get("scope") or ["all"])[0].strip().lower()

            sql = """
                SELECT m.*, s.status, s.rating, s.current_season, s.current_episode,
                       s.rewatch_count, s.started_at, s.finished_at, s.notes, s.mood_tags_json, s.updated_at
                FROM media_items m
                LEFT JOIN user_media_state s ON s.media_id = m.id
                WHERE 1=1
            """
            params: list[Any] = []
            if scope == "mine":
                sql += " AND (m.external_source != 'catalog_seed' OR s.rating IS NOT NULL OR s.status IN ('watching','watched','dropped') OR COALESCE(s.notes,'') != '')"
            elif scope == "catalog":
                sql += " AND m.external_source IN ('catalog_seed', 'auto_feed', 'seed')"
            if mt in ("film", "serie"):
                sql += " AND m.media_type = ?"
                params.append(mt)
            if st_f in VALID_STATUSES:
                sql += " AND s.status = ?"
                params.append(st_f)
            if min_r.isdigit():
                sql += " AND s.rating >= ?"
                params.append(int(min_r))

            order_map = {
                "updated": "s.updated_at DESC, m.id DESC",
                "rating": "COALESCE(s.rating, 0) DESC, m.title ASC",
                "year": "m.year DESC, m.title ASC",
                "title": "m.title ASC",
            }
            sql += f" ORDER BY {order_map.get(sort, order_map['updated'])}"
            items = [_format_item(r) for r in conn.execute(sql, params).fetchall()]
            if genre_f:
                items = [x for x in items if genre_f in [g.lower() for g in x["genres"]]]
            if q:
                items = [
                    x for x in items
                    if q in x["title"].lower()
                    or q in x["original_title"].lower()
                    or q in x["director_or_creator"].lower()
                    or q in x["synopsis_it"].lower()
                ]
            return 200, {"items": items, "total": len(items)}

        # POST /items
        if method == "POST" and sub == "/items":
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_required", "message": "Titolo obbligatorio."}
            mt = str(body.get("media_type") or "film").strip().lower()
            if mt not in ("film", "serie"):
                mt = "film"
            genres = body.get("genres") or []
            if isinstance(genres, str):
                genres = [x.strip().lower() for x in genres.split(",") if x.strip()]
            else:
                genres = [str(x).strip().lower() for x in genres if str(x).strip()]
            status = str(body.get("status") or "watchlist").strip().lower()
            if status not in VALID_STATUSES:
                status = "watchlist"
            rating_raw = body.get("rating")
            rating = int(rating_raw) if rating_raw not in (None, "", 0, "0") else None
            if rating is not None:
                rating = max(1, min(5, rating))
            now = mc.utc_now_iso()
            today = mc.local_today_str()

            cur = conn.execute(
                """
                INSERT INTO media_items(
                    title, original_title, media_type, year, genres_json, runtime_min,
                    seasons_count, episodes_total, director_or_creator, country,
                    synopsis_it, external_id, external_source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title,
                    str(body.get("original_title") or title).strip(),
                    mt,
                    int(body.get("year") or 0),
                    json.dumps(genres, ensure_ascii=False),
                    int(body.get("runtime_min") or (105 if mt == "film" else 42)),
                    int(body.get("seasons_count") or (1 if mt == "serie" else 0)),
                    int(body.get("episodes_total") or (10 if mt == "serie" else 0)),
                    str(body.get("director_or_creator") or "").strip(),
                    str(body.get("country") or "").strip(),
                    str(body.get("synopsis_it") or "").strip(),
                    str(body.get("external_id") or "").strip(),
                    str(body.get("external_source") or "manual").strip(),
                    now,
                ),
            )
            mid = cur.lastrowid
            started_at = today if status in ("watching", "watched") else ""
            finished_at = today if status == "watched" else ""
            conn.execute(
                """
                INSERT INTO user_media_state(
                    media_id, status, rating, current_season, current_episode, rewatch_count,
                    started_at, finished_at, notes, mood_tags_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid, status, rating,
                    int(body.get("current_season") or 1),
                    int(body.get("current_episode") or 0),
                    int(body.get("rewatch_count") or 0),
                    started_at, finished_at,
                    str(body.get("notes") or "").strip(),
                    json.dumps(body.get("mood_tags") or [], ensure_ascii=False),
                    now,
                ),
            )
            conn.commit()
            if rating is not None or status == "dropped":
                _recalculate_genre_preferences(conn)
            return 201, {"ok": True, "item": _get_item(conn, mid)}

        # POST /items/{id}/rate
        m_rate = re.match(r"^/items/(\d+)/rate$", sub)
        if method == "POST" and m_rate:
            mid = int(m_rate.group(1))
            if not _get_item(conn, mid):
                return 404, {"error": "not_found"}
            raw_r = body.get("rating")
            new_rating = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
            now = mc.utc_now_iso()
            conn.execute(
                "UPDATE user_media_state SET rating=?, updated_at=? WHERE media_id=?",
                (new_rating, now, mid),
            )
            conn.commit()
            prefs = _recalculate_genre_preferences(conn)
            return 200, {"ok": True, "item": _get_item(conn, mid), "genre_preferences": prefs}

        # POST /items/{id}/progress
        m_prog = re.match(r"^/items/(\d+)/progress$", sub)
        if method == "POST" and m_prog:
            mid = int(m_prog.group(1))
            it = _get_item(conn, mid)
            if not it:
                return 404, {"error": "not_found"}
            delta = int(body.get("delta") if body.get("delta") is not None else 1)
            cur_ep = max(0, int(it.get("current_episode") or 0) + delta)
            ep_tot = int(it.get("episodes_total") or 0)
            seasons = max(1, int(it.get("seasons_count") or 1))
            if ep_tot > 0:
                cur_ep = min(ep_tot, cur_ep)
            ep_per_season = max(1, ep_tot // seasons) if ep_tot > 0 else 10
            cur_season = min(seasons, max(1, ((cur_ep - 1) // ep_per_season) + 1)) if cur_ep > 0 else 1

            now = mc.utc_now_iso()
            today = mc.local_today_str()
            new_status = it.get("status") or "watching"
            started_at = it.get("started_at") or today
            finished_at = it.get("finished_at") or ""
            completed_now = False
            if ep_tot > 0 and cur_ep >= ep_tot:
                new_status = "watched"
                finished_at = finished_at or today
                completed_now = True
            elif cur_ep > 0 and new_status == "watchlist":
                new_status = "watching"

            conn.execute(
                """
                UPDATE user_media_state
                SET current_season=?, current_episode=?, status=?, started_at=?, finished_at=?, updated_at=?
                WHERE media_id=?
                """,
                (cur_season, cur_ep, new_status, started_at, finished_at, now, mid),
            )
            conn.commit()
            return 200, {"ok": True, "completed": completed_now, "item": _get_item(conn, mid)}

        # PUT / PATCH / DELETE /items/{id}
        m_item = re.match(r"^/items/(\d+)$", sub)
        if m_item:
            mid = int(m_item.group(1))
            it = _get_item(conn, mid)
            if not it:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM media_items WHERE id=?", (mid,))
                conn.commit()
                _recalculate_genre_preferences(conn)
                return 200, {"ok": True, "deleted_id": mid}
            if method in ("PUT", "PATCH"):
                now = mc.utc_now_iso()
                today = mc.local_today_str()
                if any(k in body for k in ("title", "year", "genres", "runtime_min", "seasons_count", "episodes_total", "director_or_creator", "synopsis_it")):
                    genres = body.get("genres", it["genres"])
                    if isinstance(genres, str):
                        genres = [x.strip().lower() for x in genres.split(",") if x.strip()]
                    conn.execute(
                        """
                        UPDATE media_items
                        SET title=?, year=?, genres_json=?, runtime_min=?, seasons_count=?, episodes_total=?, director_or_creator=?, synopsis_it=?
                        WHERE id=?
                        """,
                        (
                            str(body.get("title", it["title"])).strip() or it["title"],
                            int(body.get("year", it["year"]) or 0),
                            json.dumps(genres, ensure_ascii=False),
                            int(body.get("runtime_min", it["runtime_min"]) or 0),
                            int(body.get("seasons_count", it["seasons_count"]) or 0),
                            int(body.get("episodes_total", it["episodes_total"]) or 0),
                            str(body.get("director_or_creator", it["director_or_creator"])).strip(),
                            str(body.get("synopsis_it", it["synopsis_it"])).strip(),
                            mid,
                        ),
                    )
                new_status = str(body.get("status", it["status"])).strip().lower()
                if new_status not in VALID_STATUSES:
                    new_status = it["status"]
                started_at = it.get("started_at") or (today if new_status in ("watching", "watched") else "")
                finished_at = it.get("finished_at") or (today if new_status == "watched" else "")
                if new_status != "watched":
                    finished_at = ""
                raw_r = body.get("rating", it["rating"])
                new_rating = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
                conn.execute(
                    """
                    UPDATE user_media_state
                    SET status=?, rating=?, current_season=?, current_episode=?, rewatch_count=?, started_at=?, finished_at=?, notes=?, updated_at=?
                    WHERE media_id=?
                    """,
                    (
                        new_status,
                        new_rating,
                        int(body.get("current_season", it["current_season"]) or 1),
                        int(body.get("current_episode", it["current_episode"]) or 0),
                        int(body.get("rewatch_count", it["rewatch_count"]) or 0),
                        started_at,
                        finished_at,
                        str(body.get("notes", it["notes"])).strip(),
                        now,
                        mid,
                    ),
                )
                conn.commit()
                _recalculate_genre_preferences(conn)
                return 200, {"ok": True, "item": _get_item(conn, mid)}

        # POST /recommend
        if method == "POST" and sub == "/recommend":
            import time as _t_rec
            _t0_rec = _t_rec.monotonic()
            mode = str(body.get("media_type") or "entrambi").strip().lower()
            if mode == "movie":
                mode = "film"
            elif mode == "series":
                mode = "serie"
            if mode not in ("film", "serie", "entrambi"):
                mode = "entrambi"
            compute_mode = str(body.get("mode") or "algo_only").strip().lower()
            use_llm = (compute_mode == "prefer_llm") or (body.get("use_llm") is True)
            mood_override = str(body.get("mood_override") or "").strip()
            max_rt_body = body.get("max_runtime_min")
            max_rt = int(max_rt_body) if max_rt_body not in (None, "", 0, "0") else None
            yf_raw = body.get("year_min") if body.get("year_min") not in (None, "", 0, "0") else body.get("year_from")
            yt_raw = body.get("year_max") if body.get("year_max") not in (None, "", 0, "0") else body.get("year_to")
            year_from = int(yf_raw) if yf_raw not in (None, "", 0, "0") else None
            year_to = int(yt_raw) if yt_raw not in (None, "", 0, "0") else None
            origin_f = str(body.get("origin") or "").strip().lower()
            source_scope = str(body.get("source_scope") or "all").strip().lower()
            exclude_titles = {str(t).strip().lower() for t in (body.get("exclude_titles") or []) if str(t).strip()}

            # Escludi anche suggerimenti bocciati (feedback = -1)
            for dr in conn.execute("SELECT suggested_title FROM suggestion_logs WHERE feedback = -1").fetchall():
                exclude_titles.add(str(dr["suggested_title"]).strip().lower())

            target_genres, mood_rt = _parse_mood_override(mood_override)
            if mood_rt and (max_rt is None or mood_rt < max_rt):
                max_rt = mood_rt

            prefs = {r["genre"]: float(r["weight"]) for r in conn.execute("SELECT genre, weight FROM genre_preferences").fetchall()}
            all_items = [
                _format_item(r)
                for r in conn.execute(
                    """
                    SELECT m.*, s.status, s.rating, s.current_season, s.current_episode,
                           s.rewatch_count, s.started_at, s.finished_at, s.notes, s.mood_tags_json, s.updated_at
                    FROM media_items m
                    JOIN user_media_state s ON s.media_id = m.id
                    """
                ).fetchall()
            ]
            # Registi preferiti da voti 4-5★
            fav_directors = {
                it["director_or_creator"].lower()
                for it in all_items
                if (it.get("rating") or 0) >= 4 and it.get("director_or_creator")
            }

            all_seen_or_excl = set(exclude_titles)
            candidates: list[tuple[float, dict[str, Any]]] = []
            for it in all_items:
                t_low = it["title"].strip().lower()
                ikey = catalog_lifecycle.normalize_item_key(it["title"], it.get("media_type", ""))
                if catalog_lifecycle.is_dismissed(conn, ikey, str(it.get("external_id") or "")):
                    continue
                if it["status"] in ("watched", "dropped"):
                    all_seen_or_excl.add(t_low)
                    continue
                if it.get("rating") is not None and int(it["rating"]) <= 2:
                    continue
                if t_low in exclude_titles:
                    continue
                if mode in ("film", "serie") and it["media_type"] != mode:
                    continue
                if max_rt and int(it.get("runtime_min") or 0) > max_rt:
                    continue
                iy = int(it.get("year") or 0)
                if year_from and (iy == 0 or iy < year_from):
                    continue
                if year_to and (iy == 0 or iy > year_to):
                    continue
                if origin_f == "it" and str(it.get("country") or "").upper() != "IT":
                    continue
                if origin_f == "jp" and str(it.get("country") or "").upper() != "JP":
                    continue
                if source_scope == "fresh" and not it.get("is_auto_fresh"):
                    continue

                item_genres = {g.lower() for g in it["genres"]}
                if mood_override:
                    if target_genres:
                        if not (item_genres & target_genres):
                            continue
                        score = 10.0 + len(item_genres & target_genres)
                    else:
                        hay = f"{it['title']} {it['synopsis_it']} {' '.join(it['genres'])}".lower()
                        if mood_override.lower() not in hay:
                            continue
                        score = 10.0
                else:
                    g_weights = [prefs.get(g, 1.0) for g in item_genres] or [1.0]
                    score = sum(g_weights) / len(g_weights)
                    if it.get("director_or_creator", "").lower() in fav_directors:
                        score += 1.2
                    if it["status"] == "watching":
                        score += 0.4

                candidates.append((score, it))

            import random as _rnd
            pool_matched_count = len(candidates)
            # Entropia controllata sui migliori candidati così Rigenera varia sempre
            candidates.sort(key=lambda x: (-x[0], -int(x[1].get("year") or 0)))
            top_pool = candidates[: max(18, min(len(candidates), 40))]
            _rnd.shuffle(top_pool)
            top_pool.sort(key=lambda x: -(x[0] + _rnd.uniform(0.0, 1.35)))
            selected = top_pool[:6]
            decision_meta = {"backend": "algo_only", "fallback_used": False, "candidate_count": len(top_pool)}
            if use_llm and top_pool:
                try:
                    import decision_engine as _de
                    _cands_de = [
                        {
                            "id": it["id"],
                            "title": it["title"],
                            "genres": it.get("genres") or [],
                            "rule_score": float(sc),
                            "_pair": (sc, it),
                        }
                        for sc, it in top_pool[:20]
                    ]
                    _q_de = f"Quale titolo scegliere ora{(' per voglia ' + mood_override) if mood_override else ''}?"
                    _ranked, decision_meta = _de.rank_candidates(ctx["cfg"], _q_de, _cands_de, top_k=6, task="film_serie_recommend")
                    if _ranked:
                        selected = [r["_pair"] for r in _ranked if "_pair" in r][:6]
                except Exception:
                    pass

            watchlist_picks = []
            now = mc.utc_now_iso()
            for sc, it in selected:
                reason = (
                    f"Coerente con la tua voglia '{mood_override}' ({', '.join(it['genres'])})."
                    if mood_override
                    else f"In linea con i tuoi gusti ({', '.join(it['genres'])})."
                )
                cur = conn.execute(
                    """
                    INSERT INTO suggestion_logs(created_at, mode, mood_override, suggested_title, media_type, reason_it, feedback, media_id)
                    VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (now, mode, mood_override or None, it["title"], it["media_type"], reason, it["id"]),
                )
                watchlist_picks.append({
                    "log_id": cur.lastrowid,
                    "media_id": it["id"],
                    "title": it["title"],
                    "media_type": it["media_type"],
                    "year": it["year"],
                    "genres": it["genres"],
                    "runtime_min": it["runtime_min"],
                    "seasons_count": it["seasons_count"],
                    "episodes_total": it["episodes_total"],
                    "director_or_creator": it["director_or_creator"],
                    "synopsis_it": it["synopsis_it"],
                    "synopsis_lang": it.get("synopsis_lang") or "it",
                    "is_auto_fresh": bool(it.get("is_auto_fresh")),
                    "reason_it": reason,
                    "source": it.get("external_source") or "catalogo_locale",
                })
                all_seen_or_excl.add(it["title"].strip().lower())

            source_mode = "catalogo_locale"
            llm_picks = []
            ai_mode = str((ctx["cfg"].get("ai") or {}).get("mode") or "")
            if use_llm and ai_mode != "zero_ai" and len(watchlist_picks) < 6:
                try:
                    top_genres = [k for k, _ in sorted(prefs.items(), key=lambda x: -x[1])]
                    raw_llm = _llm_discover_titles(ctx["cfg"], mode, mood_override, target_genres, top_genres, all_seen_or_excl, max_rt)
                    for p in (raw_llm or [])[:2]:
                        if not str(p.get("synopsis_it") or "").strip():
                            continue
                        cur = conn.execute(
                            """
                            INSERT INTO suggestion_logs(created_at, mode, mood_override, suggested_title, media_type, reason_it, feedback, media_id)
                            VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)
                            """,
                            (now, mode, mood_override or None, p["title"], p["media_type"], p["reason_it"]),
                        )
                        p["log_id"] = cur.lastrowid
                        p["synopsis_lang"] = "it"
                        llm_picks.append(p)
                    if llm_picks:
                        source_mode = "catalogo+llm"
                except Exception:
                    pass
            conn.commit()
            _lat_ms = int((_t_rec.monotonic() - _t0_rec) * 1000)
            return 200, {
                "ok": True,
                "mode": mode,
                "compute_mode_used": "llm" if (use_llm and not decision_meta.get("fallback_used")) else "algo_only",
                "latency_ms": _lat_ms,
                "mood_override": mood_override,
                "source_mode": source_mode,
                "pool_matched_count": pool_matched_count,
                "watchlist_picks": watchlist_picks,
                "discoveries": llm_picks,
                "decision_meta": decision_meta,
            }

        # POST /metadata/backfill (TVMaze pubblica, batch max 15 serie)
        if method == "POST" and sub == "/metadata/backfill":
            cols = {r[1] for r in conn.execute("PRAGMA table_info(media_items)").fetchall()}
            if "poster_url" not in cols:
                conn.execute("ALTER TABLE media_items ADD COLUMN poster_url TEXT DEFAULT ''")
            if "poster_local" not in cols:
                conn.execute("ALTER TABLE media_items ADD COLUMN poster_local TEXT DEFAULT ''")
            conn.commit()

            lim = max(1, min(15, int(body.get("limit") or 5)))
            rows = conn.execute(
                "SELECT id, title, year, episodes_total, seasons_count, poster_url FROM media_items WHERE media_type='serie' AND (episodes_total <= 0 OR poster_url = '' OR poster_url IS NULL) ORDER BY id ASC LIMIT ?",
                (lim,),
            ).fetchall()
            cache_dir = mc.DATA_DIR / "plugins" / "media_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            updated = 0
            details = []
            for r in rows:
                try:
                    t_url = f"https://api.tvmaze.com/singlesearch/shows?q={urllib.parse.quote(str(r['title']))}&embed=episodes"
                    req = urllib.request.Request(t_url, headers={"User-Agent": "AppHub/1.0"})
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    eps = ((data.get("_embedded") or {}).get("episodes")) or []
                    ep_cnt = len(eps)
                    seasons_n = len({e.get("season") for e in eps if isinstance(e, dict) and e.get("season")})
                    img_url = str(((data.get("image") or {}).get("medium")) or "")
                    prem = str(data.get("premiered") or "")
                    yr = int(prem[:4]) if len(prem) >= 4 and prem[:4].isdigit() else int(r["year"] or 0)
                    local_f = ""
                    if img_url.startswith("https://"):
                        try:
                            ireq = urllib.request.Request(img_url, headers={"User-Agent": "AppHub/1.0"})
                            with urllib.request.urlopen(ireq, timeout=5.0) as ir:
                                raw_img = ir.read(512 * 1024)
                            if raw_img:
                                local_f = f"fs_{r['id']}.jpg"
                                (cache_dir / local_f).write_bytes(raw_img)
                        except Exception:
                            local_f = ""
                    conn.execute(
                        "UPDATE media_items SET episodes_total=?, seasons_count=?, year=?, poster_url=?, poster_local=? WHERE id=?",
                        (ep_cnt or int(r["episodes_total"] or 0), seasons_n or int(r["seasons_count"] or 0), yr, img_url, local_f, r["id"]),
                    )
                    updated += 1
                    details.append({"id": r["id"], "title": r["title"], "episodes_total": ep_cnt, "seasons_count": seasons_n, "poster": bool(img_url)})
                except Exception as exc:
                    details.append({"id": r["id"], "title": r["title"], "error": str(exc)[:80]})
            conn.commit()
            return 200, {"ok": True, "checked": len(rows), "updated": updated, "details": details}

        # POST /recommend/feedback
        if method == "POST" and sub == "/recommend/feedback":
            log_id = int(body.get("log_id") or 0)
            fb = int(body.get("feedback") or 0)
            if fb not in (-1, 0, 1):
                return 400, {"error": "invalid_feedback"}
            conn.execute("UPDATE suggestion_logs SET feedback=? WHERE id=?", (fb, log_id))
            conn.commit()
            prefs = _recalculate_genre_preferences(conn)
            return 200, {"ok": True, "log_id": log_id, "feedback": fb, "genre_preferences": prefs}

        # GET /search-external
        if method == "GET" and sub == "/search-external":
            q = (query.get("q") or [""])[0]
            mt = (query.get("type") or ["serie"])[0].strip().lower()
            if mt not in ("film", "serie"):
                mt = "serie"
            return 200, _search_external(q, mt)

        # GET /analytics
        if method == "GET" and sub == "/analytics":
            return 200, _compute_analytics(conn)

        # GET /settings & POST /tmdb-token
        if method == "GET" and sub == "/settings":
            prefs = [dict(r) for r in conn.execute("SELECT genre, weight FROM genre_preferences ORDER BY weight DESC, genre ASC").fetchall()]
            return 200, {
                "has_tmdb_token": TMDB_TOKEN_FILE.is_file() and bool(TMDB_TOKEN_FILE.read_text(encoding="utf-8").strip()),
                "genre_preferences": prefs,
            }

        if method == "POST" and sub == "/tmdb-token":
            tok = str(body.get("token") or "").strip()
            TMDB_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            if tok:
                TMDB_TOKEN_FILE.write_text(tok, encoding="utf-8")
            elif TMDB_TOKEN_FILE.is_file():
                TMDB_TOKEN_FILE.unlink()
            return 200, {"ok": True, "has_tmdb_token": bool(tok)}

        # GET /export.csv
        if method == "GET" and sub == "/export.csv":
            rows = [
                _format_item(r)
                for r in conn.execute(
                    """
                    SELECT m.*, s.status, s.rating, s.current_season, s.current_episode,
                           s.rewatch_count, s.started_at, s.finished_at, s.notes, s.mood_tags_json, s.updated_at
                    FROM media_items m
                    LEFT JOIN user_media_state s ON s.media_id = m.id
                    ORDER BY m.media_type ASC, m.title ASC
                    """
                ).fetchall()
            ]
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow([
                "id", "title", "original_title", "media_type", "year", "genres",
                "runtime_min", "seasons_count", "episodes_total", "director_or_creator",
                "country", "status", "rating", "current_season", "current_episode",
                "rewatch_count", "started_at", "finished_at", "notes",
            ])
            for it in rows:
                w.writerow([
                    it["id"], it["title"], it["original_title"], it["media_type"], it["year"],
                    "|".join(it["genres"]), it["runtime_min"], it["seasons_count"], it["episodes_total"],
                    it["director_or_creator"], it["country"], it["status"],
                    "" if it["rating"] is None else it["rating"],
                    it["current_season"], it["current_episode"], it["rewatch_count"],
                    it["started_at"], it["finished_at"], it["notes"],
                ])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"film_serie_videoteca_{mc.local_today_str()}.csv",
            }

        if method == "POST" and sub == "/catalog/dismiss":
            item_id = body.get("id")
            force = bool(body.get("force", False))
            reason = str(body.get("reason") or "not_interested").strip()
            if item_id is not None:
                try:
                    mid = int(item_id)
                except (TypeError, ValueError):
                    return 400, {"error": "invalid_id"}
                row = _get_item(conn, mid)
                if not row:
                    return 404, {"error": "not_found"}
                if not force and (row.get("rating") is not None or row.get("status") in ("watching", "watched")):
                    return 409, {"error": "protected_state", "message": "Titolo già valutato o in visione/visto: passa force=true per confermare."}
                ikey = catalog_lifecycle.normalize_item_key(row["title"], row.get("media_type", ""))
                genres = row.get("genres") or []
                catalog_lifecycle.record_dismissal(conn, ikey, row["title"], str(row.get("external_id") or ""), str(row.get("external_source") or ""), genres, reason)
                conn.execute("DELETE FROM user_media_state WHERE media_id=?", (mid,))
                conn.execute("DELETE FROM media_items WHERE id=?", (mid,))
                for g in genres:
                    conn.execute("UPDATE genre_preferences SET weight = MAX(0.2, weight - 0.1) WHERE genre=?", (g,))
                conn.commit()
                return 200, {"ok": True, "item_key": ikey, "deleted_id": mid}
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_or_id_required"}
            mtype = str(body.get("media_type") or body.get("kind") or "film").strip().lower()
            genres = body.get("genres") if isinstance(body.get("genres"), list) else []
            ikey = catalog_lifecycle.normalize_item_key(title, mtype)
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
            existing_titles = {str(r["title"]).strip().lower() for r in conn.execute("SELECT title FROM media_items").fetchall()}
            existing_ext = {str(r["external_id"]).strip() for r in conn.execute("SELECT external_id FROM media_items WHERE external_id!=''").fetchall()}
            now = mc.utc_now_iso()

            # TVMaze pubblica (serie TV recenti)
            try:
                shows = catalog_lifecycle.http_get_json("https://api.tvmaze.com/shows?page=0", timeout=8.0)
                if isinstance(shows, list):
                    for sh in shows:
                        if added >= max_new:
                            break
                        title = str(sh.get("name") or "").strip()
                        if not title:
                            continue
                        ext_id = f"tvmaze:{sh.get('id')}"
                        ikey = catalog_lifecycle.normalize_item_key(title, "serie")
                        if catalog_lifecycle.is_dismissed(conn, ikey, ext_id):
                            skipped_dismissed += 1
                            continue
                        if title.lower() in existing_titles or ext_id in existing_ext:
                            skipped_existing += 1
                            continue
                        syn_raw = catalog_lifecycle.strip_html(sh.get("summary") or "")
                        syn, lang = catalog_lifecycle.translate_or_clean_synopsis(syn_raw, "serie TV", cfg)
                        prem = str(sh.get("premiered") or "")
                        year = int(prem[:4]) if prem[:4].isdigit() else 0
                        raw_genres = [str(g).lower() for g in (sh.get("genres") or [])]
                        cur = conn.execute(
                            """
                            INSERT INTO media_items(
                                title, original_title, media_type, year, genres_json, runtime_min,
                                seasons_count, episodes_total, director_or_creator, country,
                                synopsis_it, synopsis_lang, external_id, external_source, is_auto_fresh, added_at, created_at
                            ) VALUES (?, ?, 'serie', ?, ?, ?, 1, 0, '', '', ?, ?, ?, 'auto_feed', 1, ?, ?)
                            """,
                            (title, title, year, json.dumps(raw_genres, ensure_ascii=False), int(sh.get("runtime") or 45), syn, lang, ext_id, now, now),
                        )
                        conn.execute(
                            "INSERT OR IGNORE INTO user_media_state(media_id, status, rating, current_season, current_episode, rewatch_count, started_at, finished_at, notes, mood_tags_json, updated_at) VALUES (?, 'watchlist', NULL, 1, 0, 0, '', '', '', '[]', ?)",
                            (cur.lastrowid, now),
                        )
                        existing_titles.add(title.lower())
                        existing_ext.add(ext_id)
                        added += 1
                    notes.append("tvmaze_ok")
            except Exception as exc:
                notes.append(f"tvmaze_err:{exc}")

            # TMDB opzionale se esiste data/plugins/tmdb_token.txt
            tok_file = mc.DATA_DIR / "plugins" / "tmdb_token.txt"
            if added < max_new and tok_file.is_file():
                try:
                    tok = tok_file.read_text(encoding="utf-8").strip()
                    if tok:
                        tdata = catalog_lifecycle.http_get_json(
                            "https://api.themoviedb.org/3/trending/all/week?language=it-IT",
                            headers={"Authorization": f"Bearer {tok}"},
                            timeout=8.0,
                        )
                        for it in (tdata.get("results") or []):
                            if added >= max_new:
                                break
                            title = str(it.get("title") or it.get("name") or "").strip()
                            mtype = "serie" if it.get("media_type") == "tv" else "film"
                            if not title:
                                continue
                            ext_id = f"tmdb:{mtype}:{it.get('id')}"
                            ikey = catalog_lifecycle.normalize_item_key(title, mtype)
                            if catalog_lifecycle.is_dismissed(conn, ikey, ext_id):
                                skipped_dismissed += 1
                                continue
                            if title.lower() in existing_titles or ext_id in existing_ext:
                                skipped_existing += 1
                                continue
                            syn, lang = catalog_lifecycle.translate_or_clean_synopsis(str(it.get("overview") or ""), mtype, cfg)
                            rd = str(it.get("release_date") or it.get("first_air_date") or "")
                            year = int(rd[:4]) if rd[:4].isdigit() else 0
                            cur = conn.execute(
                                """
                                INSERT INTO media_items(
                                    title, original_title, media_type, year, genres_json, runtime_min,
                                    seasons_count, episodes_total, director_or_creator, country,
                                    synopsis_it, synopsis_lang, external_id, external_source, is_auto_fresh, added_at, created_at
                                ) VALUES (?, ?, ?, ?, '[]', 100, 1, 0, '', '', ?, ?, ?, 'auto_feed', 1, ?, ?)
                                """,
                                (title, title, mtype, year, syn, lang, ext_id, now, now),
                            )
                            conn.execute(
                                "INSERT OR IGNORE INTO user_media_state(media_id, status, rating, current_season, current_episode, rewatch_count, started_at, finished_at, notes, mood_tags_json, updated_at) VALUES (?, 'watchlist', NULL, 1, 0, 0, '', '', '', '[]', ?)",
                                (cur.lastrowid, now),
                            )
                            existing_titles.add(title.lower())
                            existing_ext.add(ext_id)
                            added += 1
                        notes.append("tmdb_ok")
                except Exception as exc:
                    notes.append(f"tmdb_err:{exc}")

            conn.commit()
            pruned = catalog_lifecycle.prune_stale_auto_items(
                conn, "media_items", "external_source", "created_at", cfg,
                state_table="user_media_state", state_fk="media_id",
                protected_statuses=("watching", "watched", "saved"),
            )
            catalog_lifecycle.log_refresh(conn, "manual_or_scheduled", added, pruned, skipped_dismissed, skipped_existing, ";".join(notes))
            return 200, {"ok": True, "added": added, "pruned": pruned, "skipped_dismissed": skipped_dismissed, "skipped_existing": skipped_existing, "note": ";".join(notes)}

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
