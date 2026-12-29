"""
Plugin autonomo `github_portfolio` — Bussola Portfolio GitHub.
DB dedicato: `data/plugins/github_portfolio.db` (zero tabelle aggiunte a state.db).
Token opzionale read-only salvato solo in `data/plugins/github_token.txt` (mai loggato né esposto).
"""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_plugins

TOKEN_FILE = morning_plugins.PLUGIN_DATA_DIR / "github_token.txt"

CATEGORIES = [
    "Python / Tool",
    "AI Locale",
    "Web / App",
    "Godot / Game Dev",
    "Data Analysis",
    "Altro",
]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS config_kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS repos (
    full_name TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    html_url TEXT NOT NULL,
    homepage TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    topics_json TEXT NOT NULL DEFAULT '[]',
    pushed_at TEXT NOT NULL DEFAULT '',
    stargazers_count INTEGER NOT NULL DEFAULT 0,
    forks_count INTEGER NOT NULL DEFAULT 0,
    is_private INTEGER NOT NULL DEFAULT 0,
    readme_len INTEGER NOT NULL DEFAULT 0,
    has_visual_demo INTEGER NOT NULL DEFAULT 0,
    recent_commits_ok INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'Altro',
    readiness_score INTEGER NOT NULL DEFAULT 0,
    missing_actions_json TEXT NOT NULL DEFAULT '[]',
    synced_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS followed_repos (
    full_name TEXT PRIMARY KEY,
    owner TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    stars INTEGER NOT NULL DEFAULT 0,
    pushed_at TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'starred',
    html_url TEXT NOT NULL DEFAULT '',
    topics_json TEXT NOT NULL DEFAULT '[]',
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suggested_repos (
    id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    stars INTEGER NOT NULL DEFAULT 0,
    topics_json TEXT NOT NULL DEFAULT '[]',
    html_url TEXT NOT NULL DEFAULT '',
    reason_it TEXT NOT NULL DEFAULT '',
    suggested_date TEXT NOT NULL,
    score_fit REAL NOT NULL DEFAULT 0,
    rating INTEGER DEFAULT NULL,
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new'
);

CREATE TABLE IF NOT EXISTS discovery_preferences (
    term TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'topic',
    weight REAL NOT NULL DEFAULT 1.0,
    updated_at TEXT NOT NULL
);
"""

SEED_DISCOVERY_PREFS = [
    ("python", "language", 2.0),
    ("duckdb", "topic", 2.0),
    ("sqlite", "topic", 1.8),
    ("godot", "topic", 1.8),
    ("llama.cpp", "keyword", 2.0),
    ("local-llm", "topic", 2.0),
    ("data-analysis", "topic", 1.8),
    ("intel-arc", "keyword", 1.6),
    ("pwa", "topic", 1.5),
]


def _init_db(conn) -> None:
    conn.executescript(SCHEMA_SQL)
    now = mc.utc_now_iso()
    for term, kind, w in SEED_DISCOVERY_PREFS:
        conn.execute(
            "INSERT OR IGNORE INTO discovery_preferences(term, kind, weight, updated_at) VALUES (?, ?, ?, ?)",
            (term, kind, w, now),
        )
    conn.commit()


def _kv_get(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM config_kv WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else default


def _kv_set(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO config_kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def _read_token() -> str:
    if not TOKEN_FILE.is_file():
        return ""
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _write_token(token: str) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not token.strip():
        TOKEN_FILE.unlink(missing_ok=True)
        return
    TOKEN_FILE.write_text(token.strip(), encoding="utf-8")


def _gh_get(url: str, token: str = "", timeout: float = 10.0) -> Any:
    headers = {
        "User-Agent": "MorningAI-GitHubPortfolio/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _classify_category(name: str, desc: str, lang: str, topics: list[str]) -> str:
    hay = f"{name} {desc} {lang} {' '.join(topics)}".lower()
    if any(k in hay for k in ("godot", "gdscript", "gamedev", "game-dev", "2d-game", "pygame", "unity")):
        return "Godot / Game Dev"
    if any(k in hay for k in ("llama", "ollama", "whisper", "gguf", "llm", "local-ai", "vulkan", "rag", "ai-local")):
        return "AI Locale"
    if any(k in hay for k in ("duckdb", "pandas", "polars", "jupyter", "notebook", "data-analysis", "analytics", "dataset", "sql")):
        return "Data Analysis"
    if any(k in hay for k in ("html", "css", "javascript", "typescript", "pwa", "web", "fastapi", "flask", "react", "vue")):
        return "Web / App"
    if "python" in hay or (lang or "").lower() == "python":
        return "Python / Tool"
    return "Altro"


def _evaluate_repo(
    *,
    description: str,
    topics: list[str],
    homepage: str,
    pushed_at: str,
    readme_text: str,
) -> tuple[int, list[str], bool, bool]:
    score = 0
    missing: list[str] = []

    if len((description or "").strip()) >= 20:
        score += 25
    else:
        missing.append("Scrivi una descrizione chiara (almeno 1 riga concreta) nelle impostazioni del repo.")

    rlen = len((readme_text or "").strip())
    if rlen >= 400:
        score += 25
    elif rlen > 0:
        score += 10
        missing.append("Estendi il README (aggiungi scopo, comandi d'avvio e risultati).")
    else:
        missing.append("Aggiungi un README.md leggibile con obiettivo e come avviarlo.")

    if len(topics) >= 2:
        score += 15
    else:
        missing.append("Imposta almeno 2–3 topic GitHub (es. `python`, `data-analysis`, `godot`).")

    has_visual = bool(
        (homepage or "").strip()
        or re.search(r"(!\[.*?\]\(.*?\)|<img\s|\.gif|\.png|\.jpg|demo|colab|notebook|itch\.io)", readme_text or "", re.IGNORECASE)
    )
    if has_visual:
        score += 20
    else:
        missing.append("Aggiungi almeno 1 screenshot, GIF, notebook o link demo/risultati.")

    recent_ok = False
    if pushed_at:
        try:
            dt = datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))
            recent_ok = (datetime.now(timezone.utc) - dt) <= timedelta(days=60)
        except ValueError:
            recent_ok = False
    if recent_ok:
        score += 15
    else:
        missing.append("Nessun commit negli ultimi 60 giorni: aggiorna o archivia se concluso.")

    return min(score, 100), missing[:3], has_visual, recent_ok


def _sync_repos(conn, username: str, token: str, mock_repos: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if mock_repos is not None:
        raw_repos = mock_repos
    else:
        if not username:
            raise ValueError("Imposta prima lo username GitHub.")
        url = (
            "https://api.github.com/user/repos?per_page=50&sort=pushed&affiliation=owner"
            if token
            else f"https://api.github.com/users/{username}/repos?per_page=50&sort=pushed&type=owner"
        )
        raw_repos = _gh_get(url, token=token)
        if not isinstance(raw_repos, list):
            raise ValueError("Risposta GitHub inattesa.")

    now = mc.utc_now_iso()
    synced = 0
    for r in raw_repos[:40]:
        if r.get("fork"):
            continue
        full_name = str(r.get("full_name") or f"{username}/{r.get('name','')}")
        name = str(r.get("name") or full_name.split("/")[-1])
        desc = str(r.get("description") or "").strip()
        lang = str(r.get("language") or "")
        topics = list(r.get("topics") or [])
        homepage = str(r.get("homepage") or "").strip()
        pushed_at = str(r.get("pushed_at") or "")
        html_url = str(r.get("html_url") or f"https://github.com/{full_name}")

        # README: usa mock se fornito, altrimenti fetch leggero API GitHub
        if "readme_text" in r:
            readme_text = str(r.get("readme_text") or "")
        else:
            readme_text = ""
            try:
                rd = _gh_get(f"https://api.github.com/repos/{full_name}/readme", token=token, timeout=6.0)
                if isinstance(rd, dict) and rd.get("content"):
                    readme_text = base64.b64decode(rd["content"]).decode("utf-8", errors="ignore")
            except Exception:
                readme_text = ""

        cat = _classify_category(name, desc, lang, topics)
        score, missing, has_vis, rec_ok = _evaluate_repo(
            description=desc,
            topics=topics,
            homepage=homepage,
            pushed_at=pushed_at,
            readme_text=readme_text,
        )

        conn.execute(
            """
            INSERT INTO repos(
                full_name, name, html_url, homepage, language, description,
                topics_json, pushed_at, stargazers_count, forks_count, is_private,
                readme_len, has_visual_demo, recent_commits_ok, category,
                readiness_score, missing_actions_json, synced_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(full_name) DO UPDATE SET
                homepage=excluded.homepage, language=excluded.language,
                description=excluded.description, topics_json=excluded.topics_json,
                pushed_at=excluded.pushed_at, stargazers_count=excluded.stargazers_count,
                forks_count=excluded.forks_count, is_private=excluded.is_private,
                readme_len=excluded.readme_len, has_visual_demo=excluded.has_visual_demo,
                recent_commits_ok=excluded.recent_commits_ok, category=excluded.category,
                readiness_score=excluded.readiness_score, missing_actions_json=excluded.missing_actions_json,
                synced_at=excluded.synced_at
            """,
            (
                full_name, name, html_url, homepage, lang, desc,
                json.dumps(topics, ensure_ascii=False), pushed_at,
                int(r.get("stargazers_count") or 0), int(r.get("forks_count") or 0),
                1 if r.get("private") else 0, len(readme_text),
                1 if has_vis else 0, 1 if rec_ok else 0, cat,
                score, json.dumps(missing, ensure_ascii=False), now,
            ),
        )
        synced += 1

    _kv_set(conn, "last_sync_at", now)
    # Sync best-effort anche di starred e following (fault-isolated su rate-limit)
    if mock_repos is None and username:
        try:
            starred = _gh_get(f"https://api.github.com/users/{username}/starred?per_page=30", token=token, timeout=8.0)
            if isinstance(starred, list):
                for sr in starred[:30]:
                    fn = str(sr.get("full_name") or "")
                    if not fn:
                        continue
                    conn.execute(
                        """
                        INSERT INTO followed_repos(full_name, owner, description, language, stars, pushed_at, source, html_url, topics_json, synced_at)
                        VALUES (?, ?, ?, ?, ?, ?, 'starred', ?, ?, ?)
                        ON CONFLICT(full_name) DO UPDATE SET
                            description=excluded.description, language=excluded.language,
                            stars=excluded.stars, pushed_at=excluded.pushed_at, synced_at=excluded.synced_at
                        """,
                        (
                            fn, str((sr.get("owner") or {}).get("login") or fn.split("/")[0]),
                            str(sr.get("description") or ""), str(sr.get("language") or ""),
                            int(sr.get("stargazers_count") or 0), str(sr.get("pushed_at") or ""),
                            str(sr.get("html_url") or f"https://github.com/{fn}"),
                            json.dumps(sr.get("topics") or [], ensure_ascii=False), now,
                        ),
                    )
        except Exception:
            pass
        try:
            following = _gh_get(f"https://api.github.com/users/{username}/following?per_page=8", token=token, timeout=8.0)
            if isinstance(following, list):
                for u in following[:6]:
                    login = str(u.get("login") or "").strip()
                    if not login:
                        continue
                    try:
                        urepos = _gh_get(f"https://api.github.com/users/{login}/repos?per_page=3&sort=pushed", token=token, timeout=6.0)
                        if isinstance(urepos, list):
                            for ur in urepos[:2]:
                                if ur.get("fork"):
                                    continue
                                fn = str(ur.get("full_name") or "")
                                if not fn:
                                    continue
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO followed_repos(full_name, owner, description, language, stars, pushed_at, source, html_url, topics_json, synced_at)
                                    VALUES (?, ?, ?, ?, ?, ?, 'following', ?, ?, ?)
                                    """,
                                    (
                                        fn, login, str(ur.get("description") or ""), str(ur.get("language") or ""),
                                        int(ur.get("stargazers_count") or 0), str(ur.get("pushed_at") or ""),
                                        str(ur.get("html_url") or f"https://github.com/{fn}"),
                                        json.dumps(ur.get("topics") or [], ensure_ascii=False), now,
                                    ),
                                )
                    except Exception:
                        continue
        except Exception:
            pass
    conn.commit()
    return {"synced": synced, "synced_at": now}


def _discover_repos(conn, token: str = "", mock_items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Discovery giornaliera guidata dai pesi di `discovery_preferences` (esclude già visti/starred)."""
    import urllib.parse

    prefs = conn.execute("SELECT term, kind, weight FROM discovery_preferences WHERE weight > 0 ORDER BY weight DESC LIMIT 8").fetchall()
    top_terms = [r["term"] for r in prefs[:4]] or ["python", "duckdb", "sqlite"]
    pref_map = {r["term"].lower(): float(r["weight"]) for r in prefs}

    known = {r["full_name"] for r in conn.execute("SELECT full_name FROM repos").fetchall()}
    known |= {r["full_name"] for r in conn.execute("SELECT full_name FROM followed_repos").fetchall()}
    known |= {r["full_name"] for r in conn.execute("SELECT full_name FROM suggested_repos").fetchall()}

    candidates = []
    if mock_items is not None:
        candidates = mock_items
    else:
        for term in top_terms[:2]:
            q = urllib.parse.quote(f"{term} stars:>30 pushed:>2025-01-01")
            try:
                res = _gh_get(f"https://api.github.com/search/repositories?q={q}&sort=updated&per_page=10", token=token, timeout=8.0)
                if isinstance(res, dict) and isinstance(res.get("items"), list):
                    candidates.extend(res["items"])
            except Exception:
                continue

    today = mc.local_today_str()
    added = 0
    seen_now = set()
    for it in candidates:
        fn = str(it.get("full_name") or "").strip()
        if not fn or fn in known or fn in seen_now:
            continue
        seen_now.add(fn)
        desc = str(it.get("description") or "").strip()
        lang = str(it.get("language") or "").strip()
        topics = [str(t).lower() for t in (it.get("topics") or [])]
        stars = int(it.get("stargazers_count") or it.get("stars") or 0)
        html_url = str(it.get("html_url") or f"https://github.com/{fn}")

        fit = 1.0
        matched_terms = []
        if lang.lower() in pref_map:
            fit += pref_map[lang.lower()]
            matched_terms.append(lang)
        for t in topics:
            if t in pref_map:
                fit += pref_map[t]
                matched_terms.append(t)
        for pt, pw in pref_map.items():
            if pt in f"{fn} {desc}".lower() and pt not in [x.lower() for x in matched_terms]:
                fit += pw * 0.7
                matched_terms.append(pt)

        reason = f"In linea con i tuoi interessi ({', '.join(matched_terms[:3]) or lang or 'dev'}) · {stars}★."
        sid = mc.stable_item_id("sugg", fn)
        conn.execute(
            """
            INSERT OR IGNORE INTO suggested_repos(id, full_name, description, language, stars, topics_json, html_url, reason_it, suggested_date, score_fit, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new')
            """,
            (sid, fn, desc, lang, stars, json.dumps(topics, ensure_ascii=False), html_url, reason, today, round(fit, 2)),
        )
        added += 1
        if added >= 8:
            break
    conn.commit()
    return {"ok": True, "added": added, "query_terms": top_terms}


def discover_daily(cfg: dict[str, Any]) -> dict[str, Any]:
    """Entrypoint fault-isolated richiamato dal batch mattutino di morning_agent.py."""
    try:
        host = morning_plugins.PluginHost()
        plugins = host.discover()
        gh = next((p for p in plugins if p["id"] == "github_portfolio"), None)
        if not gh or not gh.get("enabled") or gh.get("season_status") != "active":
            return {"skipped": "dormant"}
        code, res = host.dispatch_api("github_portfolio", "POST", "/discover", {}, {}, cfg)
        return {"status": code, "result": res}
    except Exception as exc:
        return {"skipped": str(exc)}


def _load_state_payload(conn) -> dict[str, Any]:
    rows = conn.execute("SELECT * FROM repos ORDER BY readiness_score ASC, pushed_at DESC").fetchall()
    repos = []
    cat_counts = {c: 0 for c in CATEGORIES}
    needs_polish = 0
    for r in rows:
        d = dict(r)
        d["topics"] = json.loads(d.pop("topics_json") or "[]")
        d["missing_actions"] = json.loads(d.pop("missing_actions_json") or "[]")
        repos.append(d)
        cat = d["category"] if d["category"] in cat_counts else "Altro"
        cat_counts[cat] += 1
        if d["readiness_score"] < 80:
            needs_polish += 1
    memory_hints = []
    try:
        state_db = mc.resolve_path("data/state.db")
        if state_db.is_file():
            import sqlite3
            scon = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True)
            memory_hints = [
                r[0]
                for r in scon.execute(
                    "SELECT insight_text FROM user_memory_insights WHERE active=1 ORDER BY weight DESC LIMIT 4"
                ).fetchall()
            ]
            scon.close()
    except Exception:
        memory_hints = []

    return {
        "username": _kv_get(conn, "username", ""),
        "has_token": bool(_read_token()),
        "last_sync_at": _kv_get(conn, "last_sync_at", ""),
        "total_repos": len(repos),
        "needs_polish": needs_polish,
        "categories": cat_counts,
        "repos": repos,
        "memory_hints": memory_hints,
    }


def _compute_analytics(conn) -> dict[str, Any]:
    st = _load_state_payload(conn)
    repos = st["repos"]
    today = datetime.now(timezone.utc).date()

    # 1. Heatmap ultime 16 settimane (112 giorni) basata su pushed_at
    day_counts: dict[str, int] = {}
    lang_counts: dict[str, int] = {}
    month_counts: dict[str, int] = {}
    for r in repos:
        lg = r.get("language") or "Altro"
        lang_counts[lg] = lang_counts.get(lg, 0) + 1
        pa = str(r.get("pushed_at") or "")
        if len(pa) >= 10:
            d_key = pa[:10]
            day_counts[d_key] = day_counts.get(d_key, 0) + 1
            m_key = pa[:7]
            month_counts[m_key] = month_counts.get(m_key, 0) + 1

    heatmap_16w = []
    start_day = today - timedelta(days=111)
    for i in range(112):
        d = start_day + timedelta(days=i)
        k = d.isoformat()
        heatmap_16w.append({"date": k, "count": day_counts.get(k, 0)})

    # 2. Barre score prontezza (dal più basso al più alto)
    readiness_bars = [
        {"full_name": r["full_name"], "name": r["name"], "score": int(r["readiness_score"] or 0), "html_url": r["html_url"]}
        for r in sorted(repos, key=lambda x: (int(x["readiness_score"] or 0), x["name"]))
    ]

    # 3. Trend mensile ultimi 6 mesi
    monthly_trend = []
    y, m = today.year, today.month
    for _ in range(6):
        mk = f"{y:04d}-{m:02d}"
        monthly_trend.append({"month": mk, "count": month_counts.get(mk, 0)})
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    monthly_trend.reverse()

    return {
        "heatmap_16w": heatmap_16w,
        "readiness_bars": readiness_bars,
        "categories": st["categories"],
        "languages": lang_counts,
        "monthly_trend_6m": monthly_trend,
    }


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        _init_db(conn)

        if method == "GET" and subpath in {"", "/", "/summary"}:
            st = _load_state_payload(conn)
            if st["total_repos"] == 0:
                headline = "Configura lo username GitHub per sincronizzare i repo"
                subline = "Nessun repo in cache"
            else:
                headline = f"{st['total_repos']} repo sincronizzati · {st['needs_polish']} da rifinire"
                gaps = [k for k, v in st["categories"].items() if v == 0 and k != "Altro"]
                subline = f"Buchi portfolio: {', '.join(gaps[:2])}" if gaps else "Tutte le categorie coperte"
            return 200, {"plugin": "github_portfolio", "headline": headline, "subline": subline}

        if method == "GET" and subpath == "/state":
            return 200, _load_state_payload(conn)

        if method == "GET" and subpath == "/analytics":
            return 200, _compute_analytics(conn)

        if method == "GET" and subpath == "/followed":
            rows = conn.execute("SELECT * FROM followed_repos ORDER BY stars DESC, pushed_at DESC LIMIT 80").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["topics"] = json.loads(d.pop("topics_json") or "[]")
                out.append(d)
            return 200, {"followed": out}

        if method == "GET" and subpath == "/suggested":
            rows = conn.execute("SELECT * FROM suggested_repos WHERE status != 'dismissed' ORDER BY suggested_date DESC, score_fit DESC LIMIT 40").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["topics"] = json.loads(d.pop("topics_json") or "[]")
                out.append(d)
            prefs = [dict(r) for r in conn.execute("SELECT term, kind, weight FROM discovery_preferences ORDER BY weight DESC LIMIT 15").fetchall()]
            return 200, {"suggested": out, "preferences": prefs}

        if method == "POST" and subpath == "/discover":
            mock_items = body.get("mock_items") if isinstance(body.get("mock_items"), list) else None
            return 200, _discover_repos(conn, token=_read_token(), mock_items=mock_items)

        m_srate = re.match(r"^/suggested/([^/]+)/rate$", subpath)
        if method == "POST" and m_srate:
            sid = m_srate.group(1)
            row = conn.execute("SELECT * FROM suggested_repos WHERE id=?", (sid,)).fetchone()
            if not row:
                return 404, {"error": "suggested_not_found"}
            raw_r = body.get("rating")
            new_r = None if (raw_r is None or raw_r == "" or str(raw_r) == "0") else (1 if int(raw_r) > 0 else -1)
            old_r = row["rating"]
            save_flag = bool(body.get("save", False))
            new_status = "saved" if save_flag else ("dismissed" if new_r == -1 else ("saved" if row["status"] == "saved" else "new"))
            conn.execute("UPDATE suggested_repos SET rating=?, status=? WHERE id=?", (new_r, new_status, sid))

            # Aggiorna pesi in discovery_preferences in base al delta del voto
            delta = (new_r or 0) - (old_r or 0)
            if delta != 0:
                now = mc.utc_now_iso()
                terms = []
                if row["language"]:
                    terms.append((row["language"].lower(), "language"))
                for t in json.loads(row["topics_json"] or "[]"):
                    terms.append((str(t).lower(), "topic"))
                for term, kind in terms[:6]:
                    cur = conn.execute("SELECT weight FROM discovery_preferences WHERE term=?", (term,)).fetchone()
                    new_w = round(max(0.1, min(10.0, (float(cur["weight"]) if cur else 1.0) + delta * 0.6)), 2)
                    conn.execute(
                        """
                        INSERT INTO discovery_preferences(term, kind, weight, updated_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(term) DO UPDATE SET weight=excluded.weight, updated_at=excluded.updated_at
                        """,
                        (term, kind, new_w, now),
                    )
            conn.commit()
            return 200, {"ok": True, "id": sid, "rating": new_r, "status": new_status}

        if method == "POST" and subpath == "/config":
            if "username" in body:
                _kv_set(conn, "username", str(body.get("username") or "").strip())
            if body.get("clear_token"):
                _write_token("")
            elif "token" in body and str(body.get("token") or "").strip():
                _write_token(str(body["token"]).strip())
            conn.commit()
            return 200, {"ok": True, "username": _kv_get(conn, "username"), "has_token": bool(_read_token())}

        if method == "POST" and subpath == "/sync":
            username = str(body.get("username") or _kv_get(conn, "username", "")).strip()
            if username:
                _kv_set(conn, "username", username)
                conn.commit()
            token = _read_token()
            mock_repos = body.get("mock_repos") if isinstance(body.get("mock_repos"), list) else None
            try:
                res = _sync_repos(conn, username, token, mock_repos=mock_repos)
            except urllib.error.HTTPError as exc:
                return 502, {"ok": False, "error": f"GitHub API HTTP {exc.code}"}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}
            state_out = _load_state_payload(conn)
            ctx["publish_event"](
                "github_portfolio_synced",
                {"total_repos": state_out["total_repos"], "needs_polish": state_out["needs_polish"]},
            )
            return 200, {"ok": True, **res, "state": state_out}

        if method == "POST" and subpath == "/import-active":
            full_name = str(body.get("full_name") or "").strip()
            pin_today = bool(body.get("pin_today"))
            row = conn.execute("SELECT * FROM repos WHERE full_name=?", (full_name,)).fetchone()
            if not row:
                return 404, {"error": "repo_not_found"}
            missing = json.loads(row["missing_actions_json"] or "[]")
            pid = mc.stable_item_id("gh", full_name)
            now = mc.utc_now_iso()
            core_conn = ctx["connect_core_db"]()
            try:
                core_conn.execute(
                    """
                    INSERT INTO active_projects(
                        id, title, status, original_idea, current_progress,
                        open_issues, whats_missing, stack, source_ref, updated_at
                    ) VALUES (?, ?, 'attivo', ?, ?, '', ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        whats_missing=excluded.whats_missing,
                        status='attivo',
                        updated_at=excluded.updated_at
                    """,
                    (
                        pid,
                        row["name"],
                        row["description"] or f"Repo GitHub {full_name}",
                        f"Score portfolio: {row['readiness_score']}/100 ({row['category']})",
                        " · ".join(missing) or "Rifinire README e demo per pubblicazione",
                        row["language"] or row["category"],
                        row["html_url"],
                        now,
                    ),
                )
                if pin_today:
                    mc.kv_set(core_conn, "menu_pinned_project_id", pid)
                    mc.enqueue_job(core_conn, job_type="rigenera_menu", lane="urgent", profile="fast", payload={"pinned_project_id": pid})
                core_conn.commit()
            finally:
                core_conn.close()
            ctx["publish_event"]("github_repo_linked", {"project_id": pid, "repo": full_name, "pin_today": pin_today})
            return 200, {"ok": True, "project_id": pid, "pinned_today": pin_today}

        return 404, {"error": "not_found"}
    finally:
        conn.close()
