"""
Plugin autonomo `libri` — Libreria virtuale & Suggeritore Libri.
Completamente separato da `film_serie`.
DB dedicato: `data/plugins/libri.db`.
Ponte read-only opzionale (fault-isolated) con `data/plugins/umore_mente.db` (`GET /books/from-umore`).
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
_spec = importlib.util.spec_from_file_location("libri_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

VALID_GENRES = (
    "narrativa", "saggistica", "sci-fi", "fantasy", "giallo", "thriller",
    "comico", "biografia", "storia", "psicologia", "tech", "filosofia",
)
VALID_STATUSES = ("to_read", "reading", "read", "dropped")
VALID_FORMATS = ("cartaceo", "ebook", "audiolibro")
NONFICTION_GENRES = {"saggistica", "biografia", "storia", "psicologia", "tech", "filosofia"}
FICTION_GENRES = {"narrativa", "sci-fi", "fantasy", "giallo", "thriller", "comico"}

MOOD_GENRE_MAP = {
    "comico": ["umoristico", "comico"],
    "umoristico": ["umoristico", "comico"],
    "ridere": ["umoristico", "comico"],
    "divertente": ["umoristico", "comico"],
    "ironico": ["comico", "umoristico"],
    "leggero": ["umoristico", "comico", "narrativa"],
    "giallo": ["giallo", "noir"],
    "thriller": ["thriller", "giallo"],
    "sci-fi": ["sci-fi", "fantascienza"],
    "fantascienza": ["sci-fi", "fantascienza"],
    "fantasy": ["fantasy"],
    "profondo": ["filosofia", "psicologia", "narrativa"],
    "saggio pratico": ["saggistica", "psicologia", "tech"],
    "pratico": ["saggistica", "tech", "psicologia"],
    "classico": ["narrativa", "filosofia", "storia"],
    "storia": ["storia", "storico"],
    "tech": ["tech"],
    "filosofia": ["filosofia"],
    "psicologia": ["psicologia"],
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    year INTEGER NOT NULL DEFAULT 0,
    pages INTEGER NOT NULL DEFAULT 0,
    genres_json TEXT NOT NULL DEFAULT '[]',
    language TEXT NOT NULL DEFAULT 'it',
    isbn TEXT NOT NULL DEFAULT '',
    format TEXT NOT NULL DEFAULT 'cartaceo',
    synopsis_it TEXT NOT NULL DEFAULT '',
    external_id TEXT NOT NULL DEFAULT '',
    external_source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_book_state (
    book_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'to_read',
    rating INTEGER DEFAULT NULL,
    current_page INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS book_quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    page_num INTEGER DEFAULT NULL,
    quote_text TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reading_goals (
    year INTEGER PRIMARY KEY,
    target_books INTEGER NOT NULL DEFAULT 12,
    target_pages INTEGER NOT NULL DEFAULT 3600
);

CREATE TABLE IF NOT EXISTS genre_preferences (
    genre TEXT PRIMARY KEY,
    weight REAL NOT NULL DEFAULT 1.0
);

CREATE TABLE IF NOT EXISTS suggestion_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    mood_override TEXT DEFAULT NULL,
    kind_filter TEXT NOT NULL DEFAULT 'tutti',
    suggested_title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    reason_it TEXT NOT NULL DEFAULT '',
    feedback INTEGER DEFAULT NULL
);
"""


def _init_and_seed(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    catalog_lifecycle.ensure_lifecycle_tables(conn)
    catalog_lifecycle.ensure_column(conn, "books", "synopsis_lang", "TEXT DEFAULT 'it'")
    catalog_lifecycle.ensure_column(conn, "books", "is_auto_fresh", "INTEGER DEFAULT 0")
    catalog_lifecycle.ensure_column(conn, "books", "added_at", "TEXT DEFAULT ''")
    now = mc.utc_now_iso()
    cur_year = datetime.now().year
    conn.execute(
        "INSERT OR IGNORE INTO reading_goals(year, target_books, target_pages) VALUES (?, 12, 3600)",
        (cur_year,),
    )
    for g in VALID_GENRES:
        conn.execute("INSERT OR IGNORE INTO genre_preferences(genre, weight) VALUES (?, 1.0)", (g,))

    existing_pairs = {(str(r["title"]).strip().lower(), str(r["author"]).strip().lower()) for r in conn.execute("SELECT title, author FROM books").fetchall()}
    for b in seed_data.SEED_BOOKS:
        pair = (b["title"].strip().lower(), b["author"].strip().lower())
        if pair in existing_pairs:
            continue
        item_key = catalog_lifecycle.normalize_item_key(b["title"], "libro")
        if catalog_lifecycle.is_dismissed(conn, item_key):
            continue
        cur = conn.execute(
            """
            INSERT INTO books(
                title, author, year, pages, genres_json, language, isbn, format,
                synopsis_it, external_id, external_source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'seed', ?)
            """,
            (
                b["title"], b["author"], int(b["year"]), int(b["pages"]),
                json.dumps(b["genres"], ensure_ascii=False), b["language"], b["isbn"],
                b["format"], b["synopsis_it"], now,
            ),
        )
        bid = cur.lastrowid
        conn.execute(
            """
            INSERT OR IGNORE INTO user_book_state(
                book_id, status, rating, current_page, started_at, finished_at, review_notes, updated_at
            ) VALUES (?, 'to_read', NULL, 0, '', '', '', ?)
            """,
            (bid, now),
        )
        existing_pairs.add(pair)

    extra_path = _HERE / "catalog_extra.json"
    if extra_path.is_file():
        try:
            extra_books = json.loads(extra_path.read_text(encoding="utf-8"))
        except Exception:
            extra_books = []
        for b in extra_books:
            title = str(b.get("title") or "").strip()
            author = str(b.get("author") or "").strip()
            if not title:
                continue
            pair = (title.lower(), author.lower())
            syn = str(b.get("synopsis_it") or "").strip()
            if pair in existing_pairs:
                row_ex = conn.execute("SELECT id, synopsis_it FROM books WHERE lower(title)=? AND lower(author)=?", pair).fetchone()
                if row_ex and len(str(row_ex["synopsis_it"] or "").strip()) < 70 and len(syn) >= 70:
                    conn.execute("UPDATE books SET synopsis_it=?, synopsis_lang='it' WHERE id=?", (syn, row_ex["id"]))
                continue
            if catalog_lifecycle.is_dismissed(conn, catalog_lifecycle.normalize_item_key(title, "libro")):
                continue
            cur = conn.execute(
                """
                INSERT INTO books(
                    title, author, year, pages, genres_json, language, isbn, format,
                    synopsis_it, synopsis_lang, external_id, external_source, is_auto_fresh, added_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, '', 'cartaceo', ?, 'it', '', 'catalog_seed', 0, ?, ?)
                """,
                (
                    title, author, int(b.get("year") or 0), int(b.get("pages") or 240),
                    json.dumps(b.get("genres") or [], ensure_ascii=False),
                    str(b.get("language") or "it"), syn, now, now,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO user_book_state(
                    book_id, status, rating, current_page, started_at, finished_at, review_notes, updated_at
                ) VALUES (?, 'to_read', NULL, 0, '', '', '', ?)
                """,
                (cur.lastrowid, now),
            )
            existing_pairs.add(pair)
    conn.commit()


def _format_book(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["genres"] = json.loads(d.pop("genres_json", "[]") or "[]")
    pages = int(d.get("pages") or 0)
    cur_p = int(d.get("current_page") or 0)
    d["progress_pct"] = round(min(100.0, (cur_p / pages) * 100.0), 1) if pages > 0 else 0.0
    return d


def _get_book(conn: sqlite3.Connection, bid: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT b.*, s.status, s.rating, s.current_page, s.started_at, s.finished_at, s.review_notes, s.updated_at
        FROM books b
        LEFT JOIN user_book_state s ON s.book_id = b.id
        WHERE b.id = ?
        """,
        (bid,),
    ).fetchone()
    return _format_book(row) if row else None


def _recalculate_genre_preferences(conn: sqlite3.Connection) -> dict[str, float]:
    weights: dict[str, float] = {g: 1.0 for g in VALID_GENRES}
    rows = conn.execute(
        """
        SELECT b.genres_json, s.rating, s.status
        FROM books b
        JOIN user_book_state s ON s.book_id = b.id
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


def _matches_kind(genres: list[str], kind: str) -> bool:
    if kind == "tutti":
        return True
    gs = {g.lower() for g in genres}
    if kind == "saggistica":
        return bool(gs & NONFICTION_GENRES)
    if kind == "narrativa":
        return bool(gs & FICTION_GENRES)
    return True


def _parse_mood_override(mood_raw: str) -> tuple[set[str], int | None]:
    m = (mood_raw or "").strip().lower()
    if not m:
        return set(), None
    target_genres: set[str] = set()
    max_pages: int | None = None
    if any(k in m for k in ("breve", "corto", "200 pag", "≤200")):
        max_pages = 220
    for k, gs in MOOD_GENRE_MAP.items():
        if k in m:
            target_genres.update(gs)
    for g in VALID_GENRES:
        if g in m:
            target_genres.add(g)
    return target_genres, max_pages


def _llm_discover_books(
    cfg: dict[str, Any],
    kind: str,
    mood_override: str,
    target_genres: set[str],
    top_genres: list[str],
    exclude_titles: set[str],
    max_pages: int | None,
) -> list[dict[str, Any]]:
    try:
        sem = morning_llm.ModelSemaphore(mc.resolve_path(cfg["paths"]["model_lock"]))
        if not sem.acquire(timeout_sec=2.0):
            return []
        try:
            kind_txt = "solo saggistica" if kind == "saggistica" else ("solo narrativa" if kind == "narrativa" else "narrativa o saggistica")
            excl = ", ".join(sorted(list(exclude_titles))[:35])
            constraint = (
                f"VINCOLO ASSOLUTO VOGLIA DEL MOMENTO: {mood_override} (generi ammessi: {', '.join(sorted(target_genres)) or mood_override})."
                if mood_override
                else f"Generi preferiti: {', '.join(top_genres[:4]) or 'vari'}."
            )
            pg_note = f" Massimo {max_pages} pagine." if max_pages else ""
            prompt = (
                f"Suggerisci esattamente 3 libri reali e verificati ({kind_txt}). {constraint}{pg_note}\n"
                f"NON suggerire nessuno di questi titoli già presenti o letti: {excl}.\n"
                'Rispondi SOLO con JSON valido: {"suggestions": [{"title": "...", "author": "...", "year": 2015, '
                '"pages": 250, "genres": ["comico", "narrativa"], "reason_it": "1 frase concreta in italiano"}]}'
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
                gs = [str(x).lower().strip() for x in (s.get("genres") or []) if str(x).strip()]
                if target_genres and not (set(gs) & target_genres):
                    continue
                if not _matches_kind(gs, kind):
                    continue
                out.append({
                    "title": t,
                    "author": str(s.get("author") or "").strip(),
                    "year": int(s.get("year") or 0),
                    "pages": int(s.get("pages") or 240),
                    "genres": gs or (list(target_genres)[:1] if target_genres else ["narrativa"]),
                    "reason_it": str(s.get("reason_it") or "Nuova proposta in linea con la tua ricerca."),
                    "source": "llm",
                })
            return out
        finally:
            sem.release()
    except Exception:
        return []


def _search_openlibrary(q: str) -> dict[str, Any]:
    q_clean = (q or "").strip()
    if not q_clean:
        return {"results": [], "source": "openlibrary", "note": "Query vuota"}
    try:
        url = f"https://openlibrary.org/search.json?q={urllib.parse.quote(q_clean)}&limit=8"
        req = urllib.request.Request(url, headers={"User-Agent": "MorningAI/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        results = []
        for doc in (data.get("docs") or [])[:8]:
            title = str(doc.get("title") or "").strip()
            if not title:
                continue
            authors = doc.get("author_name") or []
            isbns = doc.get("isbn") or []
            subs = [str(x).lower() for x in (doc.get("subject") or [])[:5]]
            results.append({
                "title": title,
                "author": ", ".join(authors[:2]),
                "year": int(doc.get("first_publish_year") or 0),
                "pages": int(doc.get("number_of_pages_median") or 240),
                "isbn": str(isbns[0]) if isbns else "",
                "genres": ["narrativa"],
                "subjects": subs,
                "external_id": str(doc.get("key") or ""),
                "external_source": "openlibrary",
            })
        return {"results": results, "source": "openlibrary", "note": ""}
    except Exception as exc:
        return {"results": [], "source": "openlibrary", "note": f"Open Library non raggiungibile o offline: {exc}"}


def _read_books_from_umore() -> dict[str, Any]:
    """Ponte read-only fault-isolated verso `data/plugins/umore_mente.db` (categoria='libro')."""
    try:
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        um = plugs.get("umore_mente")
        if not um or um.get("season_status") != "active" or not um.get("enabled"):
            return {"books": [], "available": False, "note": "Plugin umore_mente non attivo."}
        db_p = morning_plugins.get_plugin_db_path("umore_mente", um.get("db_name"))
        if not db_p.is_file():
            return {"books": [], "available": False, "note": "DB umore_mente non trovato."}
        scon = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
        scon.row_factory = sqlite3.Row
        rows = scon.execute(
            "SELECT id, title, author_or_source, body_it FROM advice_library WHERE category='libro' ORDER BY feedback_score DESC, id ASC"
        ).fetchall()
        scon.close()
        out = [
            {
                "umore_id": r["id"],
                "title": r["title"],
                "author": r["author_or_source"] or "",
                "synopsis_it": r["body_it"] or "",
            }
            for r in rows
        ]
        return {"books": out, "available": True, "note": ""}
    except Exception as exc:
        return {"books": [], "available": False, "note": f"Lettura umore_mente non riuscita: {exc}"}


def _compute_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    cur_year = datetime.now().year
    g_row = conn.execute("SELECT * FROM reading_goals WHERE year=?", (cur_year,)).fetchone()
    goal = dict(g_row) if g_row else {"year": cur_year, "target_books": 12, "target_pages": 3600}

    rows = [
        _format_book(r)
        for r in conn.execute(
            """
            SELECT b.*, s.status, s.rating, s.current_page, s.started_at, s.finished_at, s.review_notes, s.updated_at
            FROM books b
            JOIN user_book_state s ON s.book_id = b.id
            """
        ).fetchall()
    ]
    quotes_count = conn.execute("SELECT COUNT(*) AS c FROM book_quotes").fetchone()["c"]

    read_total = 0
    read_this_year = 0
    reading_now = 0
    pages_total = 0
    read_pages_list: list[int] = []
    days_list: list[int] = []
    ratings: list[int] = []
    rating_dist = {str(i): 0 for i in range(1, 6)}
    genre_counter: Counter[str] = Counter()
    format_counter: Counter[str] = Counter()
    author_counter: Counter[str] = Counter()
    monthly_books: Counter[str] = Counter()
    monthly_pages: Counter[str] = Counter()

    for b in rows:
        st = b.get("status") or "to_read"
        pg = int(b.get("pages") or 0)
        cur_p = int(b.get("current_page") or 0)
        fmt = b.get("format") or "cartaceo"

        if st == "read":
            read_total += 1
            eff_pg = max(pg, cur_p)
            pages_total += eff_pg
            if eff_pg > 0:
                read_pages_list.append(eff_pg)
            fin = str(b.get("finished_at") or b.get("updated_at") or "")[:10]
            if fin.startswith(str(cur_year)):
                read_this_year += 1
            if len(fin) == 10:
                monthly_books[fin[:7]] += 1
                monthly_pages[fin[:7]] += eff_pg
            st_dt = str(b.get("started_at") or "")[:10]
            if len(st_dt) == 10 and len(fin) == 10:
                try:
                    d_diff = (datetime.strptime(fin, "%Y-%m-%d") - datetime.strptime(st_dt, "%Y-%m-%d")).days
                    if 0 <= d_diff <= 365:
                        days_list.append(max(1, d_diff))
                except Exception:
                    pass
            format_counter[fmt] += 1
            for g in b.get("genres") or []:
                genre_counter[g] += 1
            if b.get("author"):
                author_counter[b["author"]] += 1
        elif st == "reading":
            reading_now += 1
            pages_total += cur_p
            format_counter[fmt] += 1

        if b.get("rating") is not None:
            rv = int(b["rating"])
            if 1 <= rv <= 5:
                ratings.append(rv)
                rating_dist[str(rv)] += 1

    now = datetime.now()
    months_12 = []
    for i in range(11, -1, -1):
        ym = (now.replace(day=1) - timedelta(days=i * 30)).strftime("%Y-%m")
        if not any(m["month"] == ym for m in months_12):
            months_12.append({"month": ym, "books": monthly_books.get(ym, 0), "pages": monthly_pages.get(ym, 0)})

    return {
        "goal": goal,
        "read_this_year": read_this_year,
        "read_total": read_total,
        "reading_now": reading_now,
        "pages_total": pages_total,
        "avg_pages_per_book": round(sum(read_pages_list) / len(read_pages_list), 1) if read_pages_list else 0.0,
        "avg_days_per_book": round(sum(days_list) / len(days_list), 1) if days_list else 0.0,
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0.0,
        "quotes_count": quotes_count,
        "rating_distribution": [{"stars": int(k), "count": v} for k, v in rating_dist.items()],
        "by_genre": [{"genre": k, "count": v} for k, v in genre_counter.most_common(10)],
        "by_format": [{"format": k, "count": v} for k, v in format_counter.most_common()],
        "top_authors": [{"author": k, "count": v} for k, v in author_counter.most_common(6)],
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

        # GET /summary
        if method == "GET" and sub == "/summary":
            cur_year = datetime.now().year
            g_row = conn.execute("SELECT target_books FROM reading_goals WHERE year=?", (cur_year,)).fetchone()
            target = int(g_row["target_books"]) if g_row else 12
            read_yr = conn.execute(
                "SELECT COUNT(*) AS c FROM user_book_state WHERE status='read' AND substr(COALESCE(NULLIF(finished_at,''), updated_at), 1, 4) = ?",
                (str(cur_year),),
            ).fetchone()["c"]
            reading = conn.execute("SELECT COUNT(*) AS c FROM user_book_state WHERE status='reading'").fetchone()["c"]
            return 200, {
                "summary": f"Letti quest'anno: {read_yr}/{target} · In lettura: {reading}",
                "read_this_year": read_yr,
                "target_books": target,
                "reading_now": reading,
            }

        # GET /books/from-umore
        if method == "GET" and sub == "/books/from-umore":
            return 200, _read_books_from_umore()

        # GET /books
        if method == "GET" and sub == "/books":
            st_f = (query.get("status") or [""])[0].strip().lower()
            genre_f = (query.get("genre") or [""])[0].strip().lower()
            fmt_f = (query.get("format") or [""])[0].strip().lower()
            min_r = (query.get("min_rating") or [""])[0].strip()
            q = (query.get("q") or [""])[0].strip().lower()

            sql = """
                SELECT b.*, s.status, s.rating, s.current_page, s.started_at, s.finished_at, s.review_notes, s.updated_at
                FROM books b
                LEFT JOIN user_book_state s ON s.book_id = b.id
                WHERE 1=1
            """
            params: list[Any] = []
            scope = (query.get("scope") or ["all"])[0].strip().lower()
            if scope == "mine":
                sql += " AND (b.external_source != 'catalog_seed' OR s.rating IS NOT NULL OR s.status IN ('reading','read','dropped') OR COALESCE(s.review_notes,'') != '')"
            elif scope == "catalog":
                sql += " AND b.external_source IN ('catalog_seed', 'auto_feed', 'seed')"
            if st_f in VALID_STATUSES:
                sql += " AND s.status = ?"
                params.append(st_f)
            if fmt_f in VALID_FORMATS:
                sql += " AND b.format = ?"
                params.append(fmt_f)
            if min_r.isdigit():
                sql += " AND s.rating >= ?"
                params.append(int(min_r))
            sql += " ORDER BY CASE s.status WHEN 'reading' THEN 0 WHEN 'to_read' THEN 1 WHEN 'read' THEN 2 ELSE 3 END, s.updated_at DESC, b.id DESC"
            items = [_format_book(r) for r in conn.execute(sql, params).fetchall()]
            if genre_f:
                items = [x for x in items if genre_f in [g.lower() for g in x["genres"]]]
            if q:
                items = [x for x in items if q in x["title"].lower() or q in x["author"].lower() or q in x["synopsis_it"].lower()]
            return 200, {"books": items, "total": len(items)}

        # POST /books
        if method == "POST" and sub == "/books":
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_required", "message": "Titolo obbligatorio."}
            genres = body.get("genres") or ["narrativa"]
            if isinstance(genres, str):
                genres = [x.strip().lower() for x in genres.split(",") if x.strip()]
            else:
                genres = [str(x).strip().lower() for x in genres if str(x).strip()]
            fmt = str(body.get("format") or "cartaceo").strip().lower()
            if fmt not in VALID_FORMATS:
                fmt = "cartaceo"
            status = str(body.get("status") or "to_read").strip().lower()
            if status not in VALID_STATUSES:
                status = "to_read"
            raw_r = body.get("rating")
            rating = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
            now = mc.utc_now_iso()
            today = mc.local_today_str()
            pages = max(0, int(body.get("pages") or 0))
            cur_page = max(0, int(body.get("current_page") or (pages if status == "read" else 0)))

            cur = conn.execute(
                """
                INSERT INTO books(
                    title, author, year, pages, genres_json, language, isbn, format,
                    synopsis_it, external_id, external_source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title, str(body.get("author") or "").strip(), int(body.get("year") or 0),
                    pages, json.dumps(genres, ensure_ascii=False), str(body.get("language") or "it").strip(),
                    str(body.get("isbn") or "").strip(), fmt, str(body.get("synopsis_it") or "").strip(),
                    str(body.get("external_id") or "").strip(), str(body.get("external_source") or "manual").strip(), now,
                ),
            )
            bid = cur.lastrowid
            conn.execute(
                """
                INSERT INTO user_book_state(
                    book_id, status, rating, current_page, started_at, finished_at, review_notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bid, status, rating, cur_page,
                    today if status in ("reading", "read") else "",
                    today if status == "read" else "",
                    str(body.get("review_notes") or "").strip(),
                    now,
                ),
            )
            conn.commit()
            if rating is not None or status == "dropped":
                _recalculate_genre_preferences(conn)
            return 201, {"ok": True, "book": _get_book(conn, bid)}

        # POST /books/{id}/rate
        m_rate = re.match(r"^/books/(\d+)/rate$", sub)
        if method == "POST" and m_rate:
            bid = int(m_rate.group(1))
            if not _get_book(conn, bid):
                return 404, {"error": "not_found"}
            raw_r = body.get("rating")
            new_r = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
            conn.execute("UPDATE user_book_state SET rating=?, updated_at=? WHERE book_id=?", (new_r, mc.utc_now_iso(), bid))
            conn.commit()
            prefs = _recalculate_genre_preferences(conn)
            return 200, {"ok": True, "book": _get_book(conn, bid), "genre_preferences": prefs}

        # POST /books/{id}/progress
        m_prog = re.match(r"^/books/(\d+)/progress$", sub)
        if method == "POST" and m_prog:
            bid = int(m_prog.group(1))
            b = _get_book(conn, bid)
            if not b:
                return 404, {"error": "not_found"}
            pages = int(b.get("pages") or 0)
            if body.get("current_page") is not None:
                cur_p = max(0, int(body.get("current_page") or 0))
            else:
                cur_p = max(0, int(b.get("current_page") or 0) + int(body.get("delta") or 10))
            if pages > 0:
                cur_p = min(pages, cur_p)
            now = mc.utc_now_iso()
            today = mc.local_today_str()
            new_st = b.get("status") or "reading"
            started_at = b.get("started_at") or today
            finished_at = b.get("finished_at") or ""
            completed = False
            if pages > 0 and cur_p >= pages:
                new_st = "read"
                finished_at = finished_at or today
                completed = True
            elif cur_p > 0 and new_st == "to_read":
                new_st = "reading"
            conn.execute(
                "UPDATE user_book_state SET current_page=?, status=?, started_at=?, finished_at=?, updated_at=? WHERE book_id=?",
                (cur_p, new_st, started_at, finished_at, now, bid),
            )
            conn.commit()
            return 200, {"ok": True, "completed": completed, "book": _get_book(conn, bid)}

        # GET / POST /books/{id}/quotes
        m_q = re.match(r"^/books/(\d+)/quotes$", sub)
        if m_q:
            bid = int(m_q.group(1))
            if not _get_book(conn, bid):
                return 404, {"error": "not_found"}
            if method == "GET":
                rows = [dict(r) for r in conn.execute("SELECT * FROM book_quotes WHERE book_id=? ORDER BY id DESC", (bid,)).fetchall()]
                return 200, {"quotes": rows}
            if method == "POST":
                qtxt = str(body.get("quote_text") or "").strip()
                if not qtxt:
                    return 400, {"error": "quote_required"}
                pnum = body.get("page_num")
                pnum_i = int(pnum) if pnum not in (None, "") else None
                cur = conn.execute(
                    "INSERT INTO book_quotes(book_id, page_num, quote_text, note, created_at) VALUES (?, ?, ?, ?, ?)",
                    (bid, pnum_i, qtxt, str(body.get("note") or "").strip(), mc.utc_now_iso()),
                )
                conn.commit()
                row = dict(conn.execute("SELECT * FROM book_quotes WHERE id=?", (cur.lastrowid,)).fetchone())
                return 201, {"ok": True, "quote": row}

        # DELETE /quotes/{id} & GET /quotes (bacheca globale)
        m_qd = re.match(r"^/quotes/(\d+)$", sub)
        if method == "DELETE" and m_qd:
            conn.execute("DELETE FROM book_quotes WHERE id=?", (int(m_qd.group(1)),))
            conn.commit()
            return 200, {"ok": True}

        if method == "GET" and sub == "/quotes":
            q = (query.get("q") or [""])[0].strip().lower()
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT q.*, b.title AS book_title, b.author AS book_author
                    FROM book_quotes q
                    JOIN books b ON b.id = q.book_id
                    ORDER BY q.id DESC LIMIT 200
                    """
                ).fetchall()
            ]
            if q:
                rows = [r for r in rows if q in r["quote_text"].lower() or q in r["book_title"].lower() or q in r["book_author"].lower() or q in r["note"].lower()]
            return 200, {"quotes": rows}

        # PUT / PATCH / DELETE /books/{id}
        m_bk = re.match(r"^/books/(\d+)$", sub)
        if m_bk:
            bid = int(m_bk.group(1))
            b = _get_book(conn, bid)
            if not b:
                return 404, {"error": "not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM books WHERE id=?", (bid,))
                conn.commit()
                _recalculate_genre_preferences(conn)
                return 200, {"ok": True, "deleted_id": bid}
            if method in ("PUT", "PATCH"):
                now = mc.utc_now_iso()
                today = mc.local_today_str()
                if any(k in body for k in ("title", "author", "year", "pages", "genres", "language", "isbn", "format", "synopsis_it")):
                    gs = body.get("genres", b["genres"])
                    if isinstance(gs, str):
                        gs = [x.strip().lower() for x in gs.split(",") if x.strip()]
                    new_pages = max(0, int(body.get("pages", b["pages"]) or 0))
                    conn.execute(
                        "UPDATE books SET title=?, author=?, year=?, pages=?, genres_json=?, language=?, isbn=?, format=?, synopsis_it=? WHERE id=?",
                        (
                            str(body.get("title", b["title"])).strip() or b["title"],
                            str(body.get("author", b["author"])).strip(),
                            int(body.get("year", b["year"]) or 0),
                            new_pages,
                            json.dumps(gs, ensure_ascii=False),
                            str(body.get("language", b.get("language", "it"))).strip(),
                            str(body.get("isbn", b.get("isbn", ""))).strip(),
                            str(body.get("format", b["format"])).strip().lower(),
                            str(body.get("synopsis_it", b["synopsis_it"])).strip(),
                            bid,
                        ),
                    )
                else:
                    new_pages = int(b.get("pages") or 0)
                new_st = str(body.get("status", b["status"])).strip().lower()
                if new_st not in VALID_STATUSES:
                    new_st = b["status"]
                started_at = str(body.get("started_at", b.get("started_at") or (today if new_st in ("reading", "read") else "")) or "")
                finished_at = str(body.get("finished_at", b.get("finished_at") or (today if new_st == "read" else "")) or "")
                if new_st != "read" and "finished_at" not in body:
                    finished_at = ""
                raw_r = body.get("rating", b["rating"])
                new_r = None if raw_r in (None, "", 0, "0") else max(1, min(5, int(raw_r)))
                cur_p = max(0, int(body.get("current_page", b["current_page"]) or 0))
                if new_pages > 0 and cur_p > new_pages:
                    cur_p = new_pages
                if new_st == "read" and new_pages > 0 and cur_p == 0:
                    cur_p = new_pages
                conn.execute(
                    "UPDATE user_book_state SET status=?, rating=?, current_page=?, started_at=?, finished_at=?, review_notes=?, updated_at=? WHERE book_id=?",
                    (new_st, new_r, cur_p, started_at, finished_at, str(body.get("review_notes", b["review_notes"])).strip(), now, bid),
                )
                conn.commit()
                _recalculate_genre_preferences(conn)
                return 200, {"ok": True, "book": _get_book(conn, bid)}

        # POST /recommend
        if method == "POST" and sub == "/recommend":
            kind = str(body.get("kind") or "tutti").strip().lower()
            if kind not in ("tutti", "narrativa", "saggistica"):
                kind = "tutti"
            mood_override = str(body.get("mood_override") or "").strip()
            max_p_raw = body.get("max_pages")
            min_p_raw = body.get("min_pages")
            max_pages = int(max_p_raw) if max_p_raw not in (None, "", 0, "0") else None
            min_pages = int(min_p_raw) if min_p_raw not in (None, "", 0, "0") else None
            year_from = int(body["year_from"]) if body.get("year_from") not in (None, "", 0, "0") else None
            year_to = int(body["year_to"]) if body.get("year_to") not in (None, "", 0, "0") else None
            lang_f = str(body.get("language") or "").strip().lower()
            fmt_f = str(body.get("format") or "").strip().lower()
            source_scope = str(body.get("source_scope") or "all").strip().lower()
            use_llm = bool(body.get("use_llm", True))
            exclude_titles = {str(t).strip().lower() for t in (body.get("exclude_titles") or []) if str(t).strip()}

            for dr in conn.execute("SELECT suggested_title FROM suggestion_logs WHERE feedback = -1").fetchall():
                exclude_titles.add(str(dr["suggested_title"]).strip().lower())

            target_genres, mood_max_p = _parse_mood_override(mood_override)
            if mood_max_p and (max_pages is None or mood_max_p < max_pages):
                max_pages = mood_max_p

            prefs = {r["genre"]: float(r["weight"]) for r in conn.execute("SELECT genre, weight FROM genre_preferences").fetchall()}
            all_books = [
                _format_book(r)
                for r in conn.execute(
                    """
                    SELECT b.*, s.status, s.rating, s.current_page, s.started_at, s.finished_at, s.review_notes, s.updated_at
                    FROM books b JOIN user_book_state s ON s.book_id = b.id
                    """
                ).fetchall()
            ]
            fav_authors = {b["author"].lower() for b in all_books if (b.get("rating") or 0) >= 4 and b.get("author")}

            all_excl = set(exclude_titles)
            cands: list[tuple[float, dict[str, Any]]] = []
            for b in all_books:
                tl = b["title"].strip().lower()
                if b["status"] in ("read", "dropped"):
                    all_excl.add(tl)
                    continue
                if tl in exclude_titles:
                    continue
                if not _matches_kind(b["genres"], kind):
                    continue
                if max_pages and int(b.get("pages") or 0) > max_pages:
                    continue
                if min_pages and int(b.get("pages") or 0) < min_pages:
                    continue
                by = int(b.get("year") or 0)
                if year_from and (by == 0 or by < year_from):
                    continue
                if year_to and (by == 0 or by > year_to):
                    continue
                if lang_f and str(b.get("language") or "").lower() != lang_f:
                    continue
                if fmt_f and str(b.get("format") or "").lower() != fmt_f:
                    continue
                if source_scope == "fresh" and not b.get("is_auto_fresh"):
                    continue
                b_genres = {g.lower() for g in b["genres"]}
                if mood_override:
                    if target_genres:
                        if not (b_genres & target_genres):
                            continue
                        if mood_override.lower() in ("comico", "umoristico", "ridere", "divertente"):
                            if (b_genres & {"distopia", "satira", "giallo", "noir", "saggistica", "thriller", "filosofia"}) and "umoristico" not in b_genres:
                                continue
                            sc = 12.0 if "umoristico" in b_genres else 8.0
                        else:
                            sc = 10.0 + len(b_genres & target_genres)
                    else:
                        hay = f"{b['title']} {b['author']} {b['synopsis_it']} {' '.join(b['genres'])}".lower()
                        if mood_override.lower() not in hay:
                            continue
                        sc = 10.0
                else:
                    gw = [prefs.get(g, 1.0) for g in b_genres] or [1.0]
                    sc = sum(gw) / len(gw)
                    if b.get("author", "").lower() in fav_authors:
                        sc += 1.2
                cands.append((sc, b))

            cands.sort(key=lambda x: (-x[0], int(x[1].get("pages") or 999)))
            decision_meta = {"backend": "rules", "fallback_used": True, "candidate_count": len(cands)}
            selected_books = cands[:5]
            try:
                import decision_engine as _de
                if cands:
                    _cands_de = [
                        {
                            "id": b["id"],
                            "title": b["title"],
                            "genres": b.get("genres") or [],
                            "rule_score": float(sc),
                            "_pair": (sc, b),
                        }
                        for sc, b in cands[:20]
                    ]
                    _q_de = f"Quale libro consigliare ora{(' per voglia ' + mood_override) if mood_override else ''}?"
                    _ranked, decision_meta = _de.rank_candidates(ctx["cfg"], _q_de, _cands_de, top_k=5, task="libri_recommend")
                    if _ranked:
                        selected_books = [r["_pair"] for r in _ranked if "_pair" in r][:5]
            except Exception:
                pass
            now = mc.utc_now_iso()
            to_read_picks = []
            for _sc, b in selected_books:
                reason = (
                    f"Coerente con la tua voglia '{mood_override}' ({', '.join(b['genres'])})."
                    if mood_override
                    else f"In linea con i tuoi generi preferiti ({', '.join(b['genres'])})."
                )
                cur = conn.execute(
                    "INSERT INTO suggestion_logs(created_at, mood_override, kind_filter, suggested_title, author, reason_it, feedback) VALUES (?, ?, ?, ?, ?, ?, NULL)",
                    (now, mood_override or None, kind, b["title"], b["author"], reason),
                )
                to_read_picks.append({
                    "log_id": cur.lastrowid,
                    "book_id": b["id"],
                    "title": b["title"],
                    "author": b["author"],
                    "year": b["year"],
                    "pages": b["pages"],
                    "genres": b["genres"],
                    "synopsis_it": b["synopsis_it"],
                    "reason_it": reason,
                    "source": "to_read",
                })
                all_excl.add(b["title"].strip().lower())

            discoveries = []
            if use_llm:
                top_g = [k for k, _ in sorted(prefs.items(), key=lambda x: -x[1])]
                for p in _llm_discover_books(ctx["cfg"], kind, mood_override, target_genres, top_g, all_excl, max_pages):
                    cur = conn.execute(
                        "INSERT INTO suggestion_logs(created_at, mood_override, kind_filter, suggested_title, author, reason_it, feedback) VALUES (?, ?, ?, ?, ?, ?, NULL)",
                        (now, mood_override or None, kind, p["title"], p["author"], p["reason_it"]),
                    )
                    p["log_id"] = cur.lastrowid
                    discoveries.append(p)
            conn.commit()
            return 200, {
                "ok": True,
                "kind": kind,
                "mood_override": mood_override,
                "to_read_picks": to_read_picks,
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

        # GET /search-external
        if method == "GET" and sub == "/search-external":
            q = (query.get("q") or [""])[0]
            return 200, _search_openlibrary(q)

        # GET /analytics
        if method == "GET" and sub == "/analytics":
            return 200, _compute_analytics(conn)

        # GET / POST /goals
        if method == "GET" and sub == "/goals":
            rows = [dict(r) for r in conn.execute("SELECT * FROM reading_goals ORDER BY year DESC").fetchall()]
            return 200, {"goals": rows}

        if method == "POST" and sub == "/goals":
            yr = int(body.get("year") or datetime.now().year)
            tb = max(1, int(body.get("target_books") or 12))
            tp = max(100, int(body.get("target_pages") or tb * 300))
            conn.execute(
                "INSERT INTO reading_goals(year, target_books, target_pages) VALUES (?, ?, ?) ON CONFLICT(year) DO UPDATE SET target_books=excluded.target_books, target_pages=excluded.target_pages",
                (yr, tb, tp),
            )
            conn.commit()
            return 200, {"ok": True, "goal": {"year": yr, "target_books": tb, "target_pages": tp}}

        # GET /export.csv
        if method == "GET" and sub == "/export.csv":
            rows = [
                _format_book(r)
                for r in conn.execute(
                    """
                    SELECT b.*, s.status, s.rating, s.current_page, s.started_at, s.finished_at, s.review_notes, s.updated_at
                    FROM books b LEFT JOIN user_book_state s ON s.book_id = b.id
                    ORDER BY b.title ASC
                    """
                ).fetchall()
            ]
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow([
                "id", "title", "author", "year", "pages", "genres", "language", "isbn",
                "format", "status", "rating", "current_page", "started_at", "finished_at", "review_notes",
            ])
            for b in rows:
                w.writerow([
                    b["id"], b["title"], b["author"], b["year"], b["pages"], "|".join(b["genres"]),
                    b["language"], b["isbn"], b["format"], b["status"],
                    "" if b["rating"] is None else b["rating"],
                    b["current_page"], b["started_at"], b["finished_at"], b["review_notes"],
                ])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"libri_libreria_{mc.local_today_str()}.csv",
            }

        if method == "POST" and sub == "/catalog/dismiss":
            item_id = body.get("id")
            force = bool(body.get("force", False))
            reason = str(body.get("reason") or "not_interested").strip()
            if item_id is not None:
                try:
                    bid = int(item_id)
                except (TypeError, ValueError):
                    return 400, {"error": "invalid_id"}
                row = _get_book(conn, bid)
                if not row:
                    return 404, {"error": "not_found"}
                if not force and (row.get("rating") is not None or row.get("status") in ("reading", "read")):
                    return 409, {"error": "protected_state", "message": "Libro già valutato o in lettura/letto: passa force=true per confermare."}
                ikey = catalog_lifecycle.normalize_item_key(row["title"], "libro")
                genres = row.get("genres") or []
                catalog_lifecycle.record_dismissal(conn, ikey, row["title"], str(row.get("external_id") or ""), str(row.get("external_source") or ""), genres, reason)
                conn.execute("DELETE FROM book_quotes WHERE book_id=?", (bid,))
                conn.execute("DELETE FROM user_book_state WHERE book_id=?", (bid,))
                conn.execute("DELETE FROM books WHERE id=?", (bid,))
                for g in genres:
                    conn.execute("UPDATE genre_preferences SET weight = MAX(0.2, weight - 0.1) WHERE genre=?", (g,))
                conn.commit()
                return 200, {"ok": True, "item_key": ikey, "deleted_id": bid}
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title_or_id_required"}
            genres = body.get("genres") if isinstance(body.get("genres"), list) else []
            ikey = catalog_lifecycle.normalize_item_key(title, "libro")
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
            existing_titles = {str(r["title"]).strip().lower() for r in conn.execute("SELECT title FROM books").fetchall()}
            existing_ext = {str(r["external_id"]).strip() for r in conn.execute("SELECT external_id FROM books WHERE external_id!=''").fetchall()}
            top_g_row = conn.execute("SELECT genre FROM genre_preferences ORDER BY weight DESC LIMIT 1").fetchone()
            subject = str(top_g_row["genre"] if top_g_row else "fiction").replace("-", "_")
            now = mc.utc_now_iso()
            try:
                import urllib.parse
                url = f"https://openlibrary.org/search.json?q={urllib.parse.quote(subject)}&sort=new&limit=16"
                data = catalog_lifecycle.http_get_json(url, timeout=8.0)
                for doc in (data.get("docs") or []):
                    if added >= max_new:
                        break
                    title = str(doc.get("title") or "").strip()
                    if not title:
                        continue
                    wkey = str(doc.get("key") or "").strip()
                    ext_id = f"ol:{wkey}" if wkey else ""
                    ikey = catalog_lifecycle.normalize_item_key(title, "libro")
                    if catalog_lifecycle.is_dismissed(conn, ikey, ext_id):
                        skipped_dismissed += 1
                        continue
                    if title.lower() in existing_titles or (ext_id and ext_id in existing_ext):
                        skipped_existing += 1
                        continue
                    author = ", ".join(doc.get("author_name") or [])[:120]
                    year = int(doc.get("first_publish_year") or 0)
                    pages = int(doc.get("number_of_pages_median") or 0)
                    isbn = str((doc.get("isbn") or [""])[0])
                    syn_raw = ""
                    if wkey.startswith("/works/"):
                        try:
                            wd = catalog_lifecycle.http_get_json(f"https://openlibrary.org{wkey}.json", timeout=5.0)
                            desc = wd.get("description")
                            if isinstance(desc, dict):
                                syn_raw = str(desc.get("value") or "")
                            elif isinstance(desc, str):
                                syn_raw = desc
                        except Exception:
                            pass
                    syn, lang = catalog_lifecycle.translate_or_clean_synopsis(syn_raw, "libro", cfg)
                    cur = conn.execute(
                        """
                        INSERT INTO books(
                            title, author, year, pages, genres_json, language, isbn, format,
                            synopsis_it, synopsis_lang, external_id, external_source, is_auto_fresh, added_at, created_at
                        ) VALUES (?, ?, ?, ?, ?, 'it', ?, 'cartaceo', ?, ?, ?, 'auto_feed', 1, ?, ?)
                        """,
                        (title, author, year, pages, json.dumps([subject], ensure_ascii=False), isbn, syn, lang, ext_id, now, now),
                    )
                    conn.execute(
                        "INSERT OR IGNORE INTO user_book_state(book_id, status, rating, current_page, started_at, finished_at, review_notes, updated_at) VALUES (?, 'to_read', NULL, 0, '', '', '', ?)",
                        (cur.lastrowid, now),
                    )
                    existing_titles.add(title.lower())
                    if ext_id:
                        existing_ext.add(ext_id)
                    added += 1
                notes.append("openlibrary_ok")
            except Exception as exc:
                notes.append(f"openlibrary_err:{exc}")

            conn.commit()
            pruned = catalog_lifecycle.prune_stale_auto_items(
                conn, "books", "external_source", "created_at", cfg,
                state_table="user_book_state", state_fk="book_id",
                protected_statuses=("reading", "read", "saved"),
            )
            catalog_lifecycle.log_refresh(conn, "manual_or_scheduled", added, pruned, skipped_dismissed, skipped_existing, ";".join(notes))
            return 200, {"ok": True, "added": added, "pruned": pruned, "skipped_dismissed": skipped_dismissed, "skipped_existing": skipped_existing, "note": ";".join(notes)}

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
