"""
Plugin autonomo `umore_mente` — Diario umore, energia, stress, motivazione,
capsule dei giorni buoni, consigli adattivi, trascrizione vocale e correlazioni read-only.
DB dedicato: `data/plugins/umore_mente.db` (non modifica `data/state.db`).
"""

from __future__ import annotations

import base64
import csv
import importlib.util
import io
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_llm
import morning_plugins

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("umore_mente_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mood_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    entry_date TEXT NOT NULL,
    mood INTEGER NOT NULL,
    energy INTEGER NOT NULL,
    stress INTEGER NOT NULL,
    motivation INTEGER NOT NULL,
    emotions_json TEXT NOT NULL DEFAULT '[]',
    triggers_json TEXT NOT NULL DEFAULT '[]',
    note_raw TEXT NOT NULL DEFAULT '',
    input_mode TEXT NOT NULL DEFAULT 'text',
    fact_text TEXT NOT NULL DEFAULT '',
    hot_thought TEXT NOT NULL DEFAULT '',
    controllable_action TEXT NOT NULL DEFAULT '',
    let_go_text TEXT NOT NULL DEFAULT '',
    win_text TEXT NOT NULL DEFAULT '',
    followup_note TEXT NOT NULL DEFAULT '',
    followup_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS good_day_capsules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    message TEXT NOT NULL,
    shown_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS advice_library (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    target_states_json TEXT NOT NULL DEFAULT '[]',
    title TEXT NOT NULL,
    author_or_source TEXT NOT NULL DEFAULT '',
    duration_label TEXT NOT NULL DEFAULT '',
    body_it TEXT NOT NULL DEFAULT '',
    feedback_score INTEGER NOT NULL DEFAULT 0,
    times_shown INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'seed'
);

CREATE TABLE IF NOT EXISTS advice_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER DEFAULT NULL,
    advice_id TEXT NOT NULL,
    suggested_at TEXT NOT NULL,
    feedback INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(advice_id) REFERENCES advice_library(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS custom_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    UNIQUE(kind, label)
);

CREATE TABLE IF NOT EXISTS guided_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    duration_sec INTEGER NOT NULL DEFAULT 0,
    mood_before INTEGER DEFAULT NULL,
    mood_after INTEGER DEFAULT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS weekly_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    week_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    highlights TEXT NOT NULL DEFAULT '',
    drains TEXT NOT NULL DEFAULT '',
    lessons TEXT NOT NULL DEFAULT '',
    next_week_focus TEXT NOT NULL DEFAULT ''
);
"""


def _all_tags(conn) -> tuple[list[str], list[str]]:
    ems = list(seed_data.EMOTIONS)
    trs = list(seed_data.TRIGGERS)
    for r in conn.execute("SELECT kind, label FROM custom_tags ORDER BY label ASC").fetchall():
        if r["kind"] == "emotion" and r["label"] not in ems:
            ems.append(r["label"])
        elif r["kind"] == "trigger" and r["label"] not in trs:
            trs.append(r["label"])
    return ems, trs


def _compute_heatmap(conn, days: int = 365) -> dict[str, Any]:
    days = max(30, min(366, int(days or 365)))
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days - 1)
    rows = conn.execute(
        "SELECT entry_date, AVG(mood) AS avg_m, COUNT(*) AS cnt FROM mood_entries WHERE entry_date >= ? GROUP BY entry_date",
        (start.isoformat(),),
    ).fetchall()
    rmap = {r["entry_date"]: (round(float(r["avg_m"]), 2), int(r["cnt"])) for r in rows}
    grid = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        avg_m, cnt = rmap.get(d, (None, 0))
        grid.append({"date": d, "mood_avg": avg_m, "count": cnt})
    return {"days": days, "grid": grid}


def _compute_extended_correlations(conn, cfg: dict[str, Any], days: int = 90) -> dict[str, Any]:
    days = max(7, min(365, int(days or 90)))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = conn.execute("SELECT * FROM mood_entries WHERE entry_date >= ? ORDER BY entry_date ASC", (cutoff,)).fetchall()
    entries = [_format_entry(r) for r in rows]
    base = _compute_correlations_readonly(entries, cfg)

    # Correlazione read-only fault-isolated con spese_budget.db (giorni spese alte vs normali)
    spese_corr = None
    sp_db = morning_plugins.PLUGIN_DATA_DIR / "spese_budget.db"
    if sp_db.is_file() and entries:
        try:
            scon = sqlite3.connect(f"file:{sp_db}?mode=ro", uri=True)
            srows = scon.execute(
                "SELECT expense_date, SUM(amount_eur) AS tot FROM expenses WHERE expense_date >= ? GROUP BY expense_date",
                (cutoff,),
            ).fetchall()
            scon.close()
            high_spend_dates = {r[0] for r in srows if float(r[1] or 0) >= 30.0}
            hi_s, lo_s = [], []
            for e in entries:
                if e["entry_date"] in high_spend_dates:
                    hi_s.append(e["stress"])
                else:
                    lo_s.append(e["stress"])
            spese_corr = {
                "high_spend_days": len(hi_s),
                "other_days": len(lo_s),
                "stress_high_spend": round(sum(hi_s) / len(hi_s), 2) if hi_s else None,
                "stress_other": round(sum(lo_s) / len(lo_s), 2) if lo_s else None,
            }
        except Exception:
            spese_corr = None

    # Distribuzione per giorno della settimana
    wd_names = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]
    wd_buckets: dict[int, list[float]] = {i: [] for i in range(7)}
    for e in entries:
        try:
            wd = datetime.strptime(e["entry_date"], "%Y-%m-%d").weekday()
            wd_buckets[wd].append(float(e["mood"]))
        except Exception:
            pass
    by_weekday = [
        {"day": wd_names[i], "mood_avg": round(sum(wd_buckets[i]) / len(wd_buckets[i]), 2) if wd_buckets[i] else None, "count": len(wd_buckets[i])}
        for i in range(7)
    ]

    return {
        "days": days,
        "disclaimer": "Pattern osservati sui tuoi dati, non rapporti causali né indicazioni cliniche.",
        "palestra": base.get("palestra"),
        "morning_ai": base.get("morning_ai"),
        "spese_budget": spese_corr,
        "by_weekday": by_weekday,
    }


def _ensure_entry_columns(conn) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(mood_entries)").fetchall()}
    adds = [
        ("entry_time", "TEXT DEFAULT ''"),
        ("linked_event_id", "TEXT DEFAULT NULL"),
        ("linked_event_title", "TEXT DEFAULT ''"),
        ("linked_event_category", "TEXT DEFAULT ''"),
        ("linked_event_time", "TEXT DEFAULT ''"),
    ]
    for col, ddl in adds:
        if col not in cols:
            conn.execute(f"ALTER TABLE mood_entries ADD COLUMN {col} {ddl}")
    # Backfill sicuro di entry_time dalle righe storiche
    rows = conn.execute("SELECT id, created_at FROM mood_entries WHERE COALESCE(entry_time,'') = ''").fetchall()
    for r in rows:
        ca = str(r["created_at"] or "")
        m = re.search(r"T(\d{2}:\d{2})", ca)
        if m:
            conn.execute("UPDATE mood_entries SET entry_time=? WHERE id=?", (m.group(1), r["id"]))


def _load_calendar_options(date_str: str) -> dict[str, Any]:
    """Legge in sola lettura gli eventi di calendario_agenda per la data indicata (fault-isolated)."""
    try:
        import morning_plugins
        host = morning_plugins.PluginHost()
        plugs = {p["id"]: p for p in host.discover()}
        cal = plugs.get("calendario_agenda")
        if not cal or cal.get("season_status") != "active":
            return {"available": False, "date": date_str, "events": []}
        db_p = mc.DATA_DIR / "plugins" / "calendario_agenda.db"
        if not db_p.is_file():
            return {"available": False, "date": date_str, "events": []}
        con = sqlite3.connect(f"file:{db_p.resolve().as_posix()}?mode=ro", uri=True, timeout=3.0)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(
                """
                SELECT id, title, event_date, start_time, end_time, category, status
                FROM events
                WHERE event_date = ?
                ORDER BY COALESCE(start_time, '23:59') ASC, id ASC
                """,
                (date_str,),
            ).fetchall()
            return {"available": True, "date": date_str, "events": [dict(r) for r in rows]}
        finally:
            con.close()
    except Exception:
        return {"available": False, "date": date_str, "events": []}


def _hour_bucket(hhmm: str) -> str:
    try:
        h = int(str(hhmm or "12:00").split(":")[0])
    except Exception:
        h = 12
    if 5 <= h < 12:
        return "mattina"
    if 12 <= h < 18:
        return "pomeriggio"
    if 18 <= h < 23:
        return "sera"
    return "notte"


def _init_and_seed(conn) -> None:
    conn.executescript(SCHEMA_SQL)
    _ensure_entry_columns(conn)
    for row in seed_data.ADVICE_SEED:
        aid, cat, states, title, author, dur, body_it = row
        conn.execute(
            """
            INSERT OR IGNORE INTO advice_library(
                id, category, target_states_json, title, author_or_source,
                duration_label, body_it, feedback_score, times_shown, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 'seed')
            """,
            (aid, cat, json.dumps(states, ensure_ascii=False), title, author, dur, body_it),
        )
    conn.commit()


def _format_entry(r) -> dict[str, Any]:
    d = dict(r)
    d["emotions"] = json.loads(d.pop("emotions_json") or "[]")
    d["triggers"] = json.loads(d.pop("triggers_json") or "[]")
    return d


def _select_balanced_advice(conn, state: str = "", entry_id: int | None = None) -> list[dict[str, Any]]:
    st_low = (state or "").strip().lower()
    rows = conn.execute("SELECT * FROM advice_library").fetchall()
    items = []
    for r in rows:
        d = dict(r)
        targets = [str(t).lower() for t in json.loads(d.pop("target_states_json") or "[]")]
        d["target_states"] = targets
        match_bonus = 3 if (st_low and st_low in targets) else 0
        # Penalizza feedback_score < 0, premia score positivo e meno mostrati di recente
        score = match_bonus + int(d["feedback_score"] or 0) * 2 - min(3, int(d["times_shown"] or 0) * 0.25)
        if int(d["feedback_score"] or 0) < 0:
            score -= 5
        d["_rank"] = score
        items.append(d)

    def _pick_cat(cats: set[str], used_ids: set[str]):
        pool = [x for x in items if x["category"] in cats and x["id"] not in used_ids]
        pool.sort(key=lambda x: (-x["_rank"], x["times_shown"], x["title"]))
        return pool[0] if pool else None

    chosen = []
    used = set()
    for grp in ({"pratico"}, {"pausa", "azione_sistema"}, {"libro"}):
        pick = _pick_cat(grp, used)
        if pick:
            used.add(pick["id"])
            chosen.append(pick)

    now = mc.utc_now_iso()
    out = []
    for c in chosen:
        conn.execute("UPDATE advice_library SET times_shown = times_shown + 1 WHERE id=?", (c["id"],))
        conn.execute(
            "INSERT INTO advice_logs(entry_id, advice_id, suggested_at, feedback) VALUES (?, ?, ?, 0)",
            (entry_id, c["id"], now),
        )
        c.pop("_rank", None)
        out.append(c)
    conn.commit()
    return out


def _compute_correlations_readonly(entry_rows: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Correlazioni read-only fault-isolated con palestra.db e state.db (zero scritture)."""
    if not entry_rows:
        return {"disclaimer": "Pattern osservati sui tuoi dati (ancora pochi check-in).", "palestra": None, "morning_ai": None}

    by_date: dict[str, list[dict[str, Any]]] = {}
    for e in entry_rows:
        by_date.setdefault(e["entry_date"], []).append(e)

    def _avg(vals):
        return round(sum(vals) / len(vals), 2) if vals else None

    # 1. Correlazione read-only con data/plugins/palestra.db
    pal_corr = None
    pal_db = morning_plugins.PLUGIN_DATA_DIR / "palestra.db"
    if pal_db.is_file():
        try:
            pcon = sqlite3.connect(f"file:{pal_db}?mode=ro", uri=True)
            workout_dates = {r[0] for r in pcon.execute("SELECT workout_date FROM workouts").fetchall()}
            pcon.close()
            w_mood, nw_mood, w_stress, nw_stress = [], [], [], []
            for dt, lst in by_date.items():
                m_avg = sum(x["mood"] for x in lst) / len(lst)
                s_avg = sum(x["stress"] for x in lst) / len(lst)
                if dt in workout_dates:
                    w_mood.append(m_avg)
                    w_stress.append(s_avg)
                else:
                    nw_mood.append(m_avg)
                    nw_stress.append(s_avg)
            pal_corr = {
                "workout_days_count": len(w_mood),
                "rest_days_count": len(nw_mood),
                "mood_with_workout": _avg(w_mood),
                "mood_without_workout": _avg(nw_mood),
                "stress_with_workout": _avg(w_stress),
                "stress_without_workout": _avg(nw_stress),
            }
        except Exception:
            pal_corr = None

    # 2. Correlazione read-only con data/state.db (menu completati)
    mai_corr = None
    state_db = mc.resolve_path(cfg["paths"]["db"])
    if state_db.is_file():
        try:
            scon = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True)
            rows = scon.execute("SELECT key, value FROM kv WHERE key LIKE 'menu_progress_%'").fetchall()
            scon.close()
            done_dates = set()
            for k, v in rows:
                dt = k.replace("menu_progress_", "")
                try:
                    obj = json.loads(v or "{}")
                    if isinstance(obj, dict) and any(bool(val) for val in obj.values()):
                        done_dates.add(dt)
                except Exception:
                    pass
            d_mot, nd_mot = [], []
            for dt, lst in by_date.items():
                mot = sum(x["motivation"] for x in lst) / len(lst)
                if dt in done_dates:
                    d_mot.append(mot)
                else:
                    nd_mot.append(mot)
            mai_corr = {
                "menu_done_days": len(d_mot),
                "other_days": len(nd_mot),
                "motivation_with_menu_done": _avg(d_mot),
                "motivation_without_menu_done": _avg(nd_mot),
            }
        except Exception:
            mai_corr = None

    return {
        "disclaimer": "Pattern osservati sui tuoi dati (non relazioni causali né indicazioni cliniche).",
        "palestra": pal_corr,
        "morning_ai": mai_corr,
    }


def _compute_analytics(conn, cfg: dict[str, Any], days: int = 30) -> dict[str, Any]:
    days = max(7, min(180, int(days or 30)))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = conn.execute("SELECT * FROM mood_entries WHERE entry_date >= ? ORDER BY entry_date ASC, id ASC", (cutoff,)).fetchall()
    entries = [_format_entry(r) for r in rows]

    daily: dict[str, dict[str, Any]] = {}
    em_freq: dict[str, int] = {}
    tr_freq: dict[str, int] = {}
    for e in entries:
        dt = e["entry_date"]
        cur = daily.setdefault(dt, {"date": dt, "mood": [], "energy": [], "stress": [], "motivation": []})
        cur["mood"].append(e["mood"])
        cur["energy"].append(e["energy"])
        cur["stress"].append(e["stress"])
        cur["motivation"].append(e["motivation"])
        for em in e["emotions"]:
            em_freq[em] = em_freq.get(em, 0) + 1
        for tr in e["triggers"]:
            tr_freq[tr] = tr_freq.get(tr, 0) + 1

    series = []
    for dt in sorted(daily.keys()):
        d = daily[dt]
        series.append({
            "date": dt,
            "mood": round(sum(d["mood"]) / len(d["mood"]), 2),
            "energy": round(sum(d["energy"]) / len(d["energy"]), 2),
            "stress": round(sum(d["stress"]) / len(d["stress"]), 2),
            "motivation": round(sum(d["motivation"]) / len(d["motivation"]), 2),
        })

    today = mc.local_today_str()
    intraday_today = [
        {
            "id": e["id"],
            "entry_time": e.get("entry_time") or "",
            "mood": e["mood"],
            "energy": e["energy"],
            "stress": e["stress"],
            "linked_event_title": e.get("linked_event_title") or "",
            "linked_event_category": e.get("linked_event_category") or "",
        }
        for e in sorted([x for x in entries if x["entry_date"] == today], key=lambda z: z.get("entry_time") or "")
    ]

    bh: dict[str, list[dict[str, Any]]] = {"mattina": [], "pomeriggio": [], "sera": [], "notte": []}
    by_cal: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        b = _hour_bucket(e.get("entry_time") or "")
        bh[b].append(e)
        cat = str(e.get("linked_event_category") or "").strip().lower()
        if cat:
            by_cal.setdefault(cat, []).append(e)

    def _avg(lst: list[dict[str, Any]], key: str) -> float | None:
        if not lst:
            return None
        return round(sum(float(x.get(key) or 0) for x in lst) / len(lst), 2)

    by_hour = {
        b: {"count": len(lst), "avg_mood": _avg(lst, "mood"), "avg_stress": _avg(lst, "stress")}
        for b, lst in bh.items()
    }
    by_calendar_category = [
        {"category": c, "count": len(lst), "avg_mood": _avg(lst, "mood"), "avg_stress": _avg(lst, "stress"), "note": "pattern osservato sui tuoi dati, non causale"}
        for c, lst in sorted(by_cal.items(), key=lambda kv: -len(kv[1]))
    ]

    return {
        "days": days,
        "entries_count": len(entries),
        "series": series,
        "intraday_today": intraday_today,
        "by_hour": by_hour,
        "by_calendar_category": by_calendar_category,
        "top_emotions": sorted([{"name": k, "count": v} for k, v in em_freq.items()], key=lambda x: -x["count"])[:8],
        "top_triggers": sorted([{"name": k, "count": v} for k, v in tr_freq.items()], key=lambda x: -x["count"])[:8],
        "correlations": _compute_correlations_readonly(entries, cfg),
    }


def _suggested_energy_from_checkin(mood: int, energy: int, stress: int) -> str:
    if stress >= 4 or mood <= 2 or energy <= 2:
        return "scarico"
    if mood >= 4 and energy >= 4 and stress <= 2:
        return "carico"
    return "normale"


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        _init_and_seed(conn)

        if method == "GET" and subpath in {"", "/", "/summary"}:
            last = conn.execute("SELECT * FROM mood_entries ORDER BY id DESC LIMIT 1").fetchone()
            if not last:
                return 200, {
                    "plugin": "umore_mente",
                    "headline": "Nessun check-in registrato",
                    "subline": "Fai il primo check-in rapido (10 sec)",
                }
            today = mc.local_today_str()
            when = "oggi" if last["entry_date"] == today else last["entry_date"]
            cut_7 = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
            recent = [r["mood"] for r in conn.execute("SELECT mood FROM mood_entries WHERE entry_date >= ? ORDER BY id ASC", (cut_7,)).fetchall()]
            trend = "stabile"
            if len(recent) >= 3:
                if recent[-1] > recent[0]:
                    trend = "in salita"
                elif recent[-1] < recent[0]:
                    trend = "in calo"
            return 200, {
                "plugin": "umore_mente",
                "headline": f"Ultimo check: {when} · Umore {last['mood']}/5 · Trend 7gg: {trend}",
                "subline": f"Energia {last['energy']}/5 · Stress {last['stress']}/5 · Motivazione {last['motivation']}/5",
            }

        if method == "GET" and subpath == "/calendar-options":
            d_str = str((query.get("date") or [mc.local_today_str()])[0] or mc.local_today_str()).strip()
            return 200, _load_calendar_options(d_str)

        if method == "GET" and subpath == "/entries":
            limit = min(200, max(1, int((query.get("limit") or ["60"])[0] or "60")))
            emotion = (query.get("emotion") or [""])[0].strip().lower()
            trigger = (query.get("trigger") or [""])[0].strip().lower()
            rows = conn.execute("SELECT * FROM mood_entries ORDER BY entry_date DESC, id DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for r in rows:
                e = _format_entry(r)
                if emotion and emotion not in [x.lower() for x in e["emotions"]]:
                    continue
                if trigger and trigger not in [x.lower() for x in e["triggers"]]:
                    continue
                out.append(e)
            ems_cat, trs_cat = _all_tags(conn)
            return 200, {"entries": out, "emotions_catalog": ems_cat, "triggers_catalog": trs_cat}

        if method == "POST" and subpath == "/entries":
            mood = max(1, min(5, int(body.get("mood") or 3)))
            energy = max(1, min(5, int(body.get("energy") or 3)))
            stress = max(1, min(5, int(body.get("stress") or 3)))
            motivation = max(1, min(5, int(body.get("motivation") or 3)))
            emotions = [str(x).strip().lower() for x in (body.get("emotions") or []) if str(x).strip()]
            triggers = [str(x).strip().lower() for x in (body.get("triggers") or []) if str(x).strip()]
            now = mc.utc_now_iso()
            entry_date = str(body.get("entry_date") or mc.local_today_str())
            entry_time = str(body.get("entry_time") or datetime.now().strftime("%H:%M")).strip()[:5]
            le_id = str(body.get("linked_event_id") or "").strip() or None
            le_title = str(body.get("linked_event_title") or "").strip()
            le_cat = str(body.get("linked_event_category") or "").strip()
            le_time = str(body.get("linked_event_time") or "").strip()
            if le_id and not le_title:
                cal_opts = _load_calendar_options(entry_date)
                for ev in (cal_opts.get("events") or []):
                    if str(ev.get("id")) == le_id:
                        le_title = str(ev.get("title") or "")
                        le_cat = str(ev.get("category") or "")
                        le_time = str(ev.get("start_time") or "")
                        break
            cur = conn.execute(
                """
                INSERT INTO mood_entries(
                    created_at, entry_date, entry_time, mood, energy, stress, motivation,
                    emotions_json, triggers_json, note_raw, input_mode,
                    fact_text, hot_thought, controllable_action, let_go_text, win_text,
                    linked_event_id, linked_event_title, linked_event_category, linked_event_time
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now, entry_date, entry_time, mood, energy, stress, motivation,
                    json.dumps(emotions, ensure_ascii=False),
                    json.dumps(triggers, ensure_ascii=False),
                    str(body.get("note_raw") or ""),
                    str(body.get("input_mode") or "text"),
                    str(body.get("fact_text") or ""),
                    str(body.get("hot_thought") or ""),
                    str(body.get("controllable_action") or ""),
                    str(body.get("let_go_text") or ""),
                    str(body.get("win_text") or ""),
                    le_id, le_title, le_cat, le_time,
                ),
            )
            conn.commit()
            eid = cur.lastrowid
            sugg_energy = _suggested_energy_from_checkin(mood, energy, stress)
            primary_em = emotions[0] if emotions else ("stress" if stress >= 4 else ("stanchezza" if energy <= 2 else "calma"))
            ctx["publish_event"](
                "mood_checkin",
                {
                    "entry_id": eid,
                    "entry_date": entry_date,
                    "mood": mood,
                    "energy": energy,
                    "stress": stress,
                    "motivation": motivation,
                    "primary_emotion": primary_em,
                    "suggested_energy": sugg_energy,
                },
            )
            row = conn.execute("SELECT * FROM mood_entries WHERE id=?", (eid,)).fetchone()
            return 201, {"ok": True, "entry": _format_entry(row), "suggested_energy": sugg_energy}

        m_ent = re.match(r"^/entries/(\d+)$", subpath)
        if m_ent:
            eid = int(m_ent.group(1))
            row = conn.execute("SELECT * FROM mood_entries WHERE id=?", (eid,)).fetchone()
            if not row:
                return 404, {"error": "entry_not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM mood_entries WHERE id=?", (eid,))
                conn.commit()
                return 200, {"ok": True, "deleted": eid}
            if method in {"PATCH", "PUT"}:
                fn = str(body.get("followup_note") if body.get("followup_note") is not None else row["followup_note"])
                fa = mc.utc_now_iso() if body.get("followup_note") is not None else row["followup_at"]
                et = str(body.get("entry_time") if body.get("entry_time") is not None else (row["entry_time"] or ""))[:5]
                le_id = body.get("linked_event_id") if "linked_event_id" in body else row["linked_event_id"]
                le_title = str(body.get("linked_event_title") if "linked_event_title" in body else (row["linked_event_title"] or ""))
                le_cat = str(body.get("linked_event_category") if "linked_event_category" in body else (row["linked_event_category"] or ""))
                le_time = str(body.get("linked_event_time") if "linked_event_time" in body else (row["linked_event_time"] or ""))
                conn.execute(
                    """
                    UPDATE mood_entries
                    SET followup_note=?, followup_at=?, entry_time=?,
                        linked_event_id=?, linked_event_title=?, linked_event_category=?, linked_event_time=?
                    WHERE id=?
                    """,
                    (fn, fa, et, str(le_id) if le_id not in (None, "") else None, le_title, le_cat, le_time, eid),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM mood_entries WHERE id=?", (eid,)).fetchone()
                return 200, {"ok": True, "entry": _format_entry(updated)}

        if method == "POST" and subpath == "/transcribe":
            b64 = str(body.get("audio_base64") or "").strip()
            mime = str(body.get("mime_type") or "audio/webm").lower()
            if not b64:
                return 400, {"ok": False, "error": "audio_base64 mancante"}
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            ext = ".m4a" if "mp4" in mime else (".ogg" if "ogg" in mime else ".webm")
            fd, tmp_name = tempfile.mkstemp(prefix="umore_audio_", suffix=ext)
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                tmp_path.write_bytes(base64.b64decode(b64))
                text = morning_llm.transcribe_audio_if_enabled(ctx["cfg"], tmp_path)
                return 200, {"ok": bool(text), "text": text or "", "error": "" if text else "Nessuna parola rilevata"}
            except Exception as exc:
                return 500, {"ok": False, "text": "", "error": str(exc)}
            finally:
                tmp_path.unlink(missing_ok=True)

        if method == "GET" and subpath == "/capsules":
            rows = [dict(r) for r in conn.execute("SELECT * FROM good_day_capsules ORDER BY id DESC LIMIT 50").fetchall()]
            return 200, {"capsules": rows}

        if method == "GET" and subpath == "/heatmap":
            days = int((query.get("days") or ["365"])[0] or "365")
            return 200, _compute_heatmap(conn, days=days)

        if method == "GET" and subpath == "/correlations":
            days = int((query.get("days") or ["90"])[0] or "90")
            return 200, _compute_extended_correlations(conn, ctx["cfg"], days=days)

        if method == "GET" and subpath == "/tags":
            ems, trs = _all_tags(conn)
            return 200, {"emotions": ems, "triggers": trs}

        if method == "POST" and subpath == "/tags":
            kind = str(body.get("kind") or "emotion").strip().lower()
            label = str(body.get("label") or "").strip().lower()
            if kind not in {"emotion", "trigger"} or not label:
                return 400, {"error": "kind (emotion|trigger) e label obbligatori"}
            conn.execute("INSERT OR IGNORE INTO custom_tags(kind, label) VALUES (?, ?)", (kind, label))
            conn.commit()
            ems, trs = _all_tags(conn)
            return 201, {"ok": True, "emotions": ems, "triggers": trs}

        if method == "GET" and subpath == "/guided-sessions":
            rows = [dict(r) for r in conn.execute("SELECT * FROM guided_sessions ORDER BY id DESC LIMIT 40").fetchall()]
            return 200, {"sessions": rows}

        if method == "POST" and subpath == "/guided-sessions":
            kind = str(body.get("kind") or "breathing_4444").strip()
            cur = conn.execute(
                """
                INSERT INTO guided_sessions(created_at, kind, duration_sec, mood_before, mood_after, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    mc.utc_now_iso(), kind, int(body.get("duration_sec") or 0),
                    int(body["mood_before"]) if body.get("mood_before") not in (None, "") else None,
                    int(body["mood_after"]) if body.get("mood_after") not in (None, "") else None,
                    str(body.get("notes") or "").strip(),
                ),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid}

        if method == "GET" and subpath == "/weekly-reviews":
            reviews = [dict(r) for r in conn.execute("SELECT * FROM weekly_reviews ORDER BY week_id DESC LIMIT 20").fetchall()]
            # Precompilazione automatica dagli ultimi 7 giorni
            cut = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
            recent = [_format_entry(r) for r in conn.execute("SELECT * FROM mood_entries WHERE entry_date >= ? ORDER BY id DESC", (cut,)).fetchall()]
            wins = [e["win_text"] for e in recent if e.get("win_text")]
            drains = sorted({t for e in recent if e["stress"] >= 4 for t in (e.get("triggers") or [])})
            iso_y, iso_w, _ = datetime.now(timezone.utc).isocalendar()
            cur_week = f"{iso_y}-W{iso_w:02d}"
            return 200, {
                "current_week_id": cur_week,
                "prefill": {
                    "highlights": " · ".join(wins[:4]),
                    "drains": ", ".join(drains[:4]),
                },
                "reviews": reviews,
            }

        if method == "POST" and subpath == "/weekly-reviews":
            iso_y, iso_w, _ = datetime.now(timezone.utc).isocalendar()
            wid = str(body.get("week_id") or f"{iso_y}-W{iso_w:02d}").strip()
            conn.execute(
                """
                INSERT INTO weekly_reviews(week_id, created_at, highlights, drains, lessons, next_week_focus)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(week_id) DO UPDATE SET
                    highlights=excluded.highlights, drains=excluded.drains,
                    lessons=excluded.lessons, next_week_focus=excluded.next_week_focus
                """,
                (wid, mc.utc_now_iso(), str(body.get("highlights") or ""), str(body.get("drains") or ""), str(body.get("lessons") or ""), str(body.get("next_week_focus") or "")),
            )
            conn.commit()
            return 201, {"ok": True, "week_id": wid}

        if method == "GET" and subpath == "/advice/library":
            cat_f = (query.get("category") or [""])[0].strip().lower()
            st_f = (query.get("state") or [""])[0].strip().lower()
            q = (query.get("q") or [""])[0].strip().lower()
            rows = conn.execute("SELECT * FROM advice_library ORDER BY feedback_score DESC, category ASC, title ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                targets = [str(x).lower() for x in json.loads(d.pop("target_states_json") or "[]")]
                d["target_states"] = targets
                if cat_f and cat_f != "tutte" and d["category"] != cat_f:
                    continue
                if st_f and st_f not in targets:
                    continue
                if q and q not in f"{d['title']} {d['author_or_source']} {d['body_it']}".lower():
                    continue
                out.append(d)
            return 200, {"items": out}

        if method == "POST" and subpath == "/advice/library":
            title = str(body.get("title") or "").strip()
            body_it = str(body.get("body_it") or "").strip()
            if not title or not body_it:
                return 400, {"error": "title e body_it obbligatori"}
            cat = str(body.get("category") or "libro").strip().lower()
            if cat not in {"pratico", "pausa", "libro", "azione_sistema"}:
                cat = "pratico"
            aid = mc.stable_item_id("adv", f"{title}:{mc.utc_now_iso()}")
            states = [str(x).strip().lower() for x in (body.get("target_states") or ["stress"]) if str(x).strip()]
            conn.execute(
                """
                INSERT INTO advice_library(id, category, target_states_json, title, author_or_source, duration_label, body_it, feedback_score, times_shown, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, 'user')
                """,
                (aid, cat, json.dumps(states, ensure_ascii=False), title, str(body.get("author_or_source") or "Personale"), str(body.get("duration_label") or ""), body_it),
            )
            conn.commit()
            return 201, {"ok": True, "id": aid}

        if method == "GET" and subpath == "/capsules/random":
            row = conn.execute("SELECT * FROM good_day_capsules ORDER BY shown_count ASC, RANDOM() LIMIT 1").fetchone()
            if not row:
                return 200, {"capsule": None}
            conn.execute("UPDATE good_day_capsules SET shown_count = shown_count + 1 WHERE id=?", (row["id"],))
            conn.commit()
            return 200, {"capsule": dict(row)}

        if method == "POST" and subpath == "/capsules":
            msg = str(body.get("message") or "").strip()
            if not msg:
                return 400, {"error": "message mancante"}
            cur = conn.execute("INSERT INTO good_day_capsules(created_at, message, shown_count) VALUES (?, ?, 0)", (mc.utc_now_iso(), msg))
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid, "message": msg}

        if method == "GET" and subpath == "/advice":
            state_q = (query.get("state") or [""])[0].strip()
            eid_raw = (query.get("entry_id") or [""])[0].strip()
            eid = int(eid_raw) if eid_raw.isdigit() else None
            if not state_q:
                last = conn.execute("SELECT emotions_json, stress, energy, motivation FROM mood_entries ORDER BY id DESC LIMIT 1").fetchone()
                if last:
                    ems = json.loads(last["emotions_json"] or "[]")
                    if ems:
                        state_q = ems[0]
                    elif last["stress"] >= 4:
                        state_q = "stress"
                    elif last["motivation"] <= 2:
                        state_q = "demotivazione"
                    elif last["energy"] <= 2:
                        state_q = "stanchezza"
            items = _select_balanced_advice(conn, state=state_q, entry_id=eid)
            return 200, {"state": state_q or "generale", "advice": items}

        m_fb = re.match(r"^/advice/([^/]+)/feedback$", subpath)
        if method == "POST" and m_fb:
            aid = m_fb.group(1)
            val = 1 if int(body.get("feedback") or 0) >= 0 else -1
            row = conn.execute("SELECT id, feedback_score FROM advice_library WHERE id=?", (aid,)).fetchone()
            if not row:
                return 404, {"error": "advice_not_found"}
            new_score = int(row["feedback_score"] or 0) + val
            conn.execute("UPDATE advice_library SET feedback_score=? WHERE id=?", (new_score, aid))
            conn.execute(
                "INSERT INTO advice_logs(entry_id, advice_id, suggested_at, feedback) VALUES (?, ?, ?, ?)",
                (body.get("entry_id"), aid, mc.utc_now_iso(), val),
            )
            conn.commit()
            return 200, {"ok": True, "id": aid, "feedback_score": new_score}

        if method == "POST" and subpath == "/advice/custom":
            note = str(body.get("note") or "").strip()
            state_txt = str(body.get("state") or "").strip()
            if not note and not state_txt:
                last = conn.execute("SELECT note_raw, emotions_json, stress, mood FROM mood_entries ORDER BY id DESC LIMIT 1").fetchone()
                if last:
                    note = last["note_raw"] or ""
                    state_txt = f"mood {last['mood']}/5, stress {last['stress']}/5, emozioni {last['emotions_json']}"
            suggestion = ""
            model_used = "fallback"
            try:
                with mc.ModelSemaphore(ctx["cfg"], owner="umore_advice", profile="fast", timeout_sec=5.0):
                    core_conn = mc.connect_db(ctx["cfg"])
                    try:
                        llm = morning_llm.LLMRunner(ctx["cfg"], core_conn, dry_run=False)
                        out = llm.chat(
                            profile="fast",
                            system=(
                                "Sei un assistente pragmatico di auto-riflessione in italiano (NON un medico né terapeuta). "
                                "Dai un solo consiglio concreto, sobrio e realistico in 3-4 righe per sbloccare la situazione adesso."
                            ),
                            prompt=f"Stato: {state_txt}\nNota utente: {note}",
                            task="umore_custom_advice",
                            max_tokens=300,
                        )
                        llm.close()
                    finally:
                        core_conn.close()
                    if out and out.strip():
                        suggestion = out.strip()
                        model_used = ctx["cfg"]["models"]["fast"]["name"]
            except Exception:
                pass
            if not suggestion:
                suggestion = "Scegli una sola azione minuscola da 5 minuti sotto il tuo controllo diretto, fai 4 respiri lenti e rimanda ogni giudizio a domani."
            return 200, {
                "ok": True,
                "suggestion": suggestion,
                "model_used": model_used,
                "disclaimer": "Strumento personale di auto-riflessione, non sostituisce supporto medico o psicologico.",
            }

        if method == "GET" and subpath == "/analytics":
            days = int((query.get("days") or ["30"])[0] or "30")
            return 200, _compute_analytics(conn, ctx["cfg"], days=days)

        if method == "GET" and subpath == "/export.csv":
            rows = conn.execute("SELECT * FROM mood_entries ORDER BY entry_date DESC, id DESC").fetchall()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow([
                "id", "entry_date", "entry_time", "created_at", "mood", "energy", "stress", "motivation",
                "emotions", "triggers", "linked_event_title", "linked_event_category",
                "input_mode", "note_raw", "fact_text", "hot_thought",
                "controllable_action", "let_go_text", "win_text", "followup_note", "followup_at",
            ])
            for r in rows:
                writer.writerow([
                    r["id"], r["entry_date"], r["entry_time"] or "", r["created_at"], r["mood"], r["energy"], r["stress"], r["motivation"],
                    ",".join(json.loads(r["emotions_json"] or "[]")),
                    ",".join(json.loads(r["triggers_json"] or "[]")),
                    r["linked_event_title"] or "", r["linked_event_category"] or "",
                    r["input_mode"], r["note_raw"], r["fact_text"], r["hot_thought"],
                    r["controllable_action"], r["let_go_text"], r["win_text"], r["followup_note"], r["followup_at"],
                ])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"umore_mente_{mc.local_today_str()}.csv",
            }

        return 404, {"error": "not_found"}
    finally:
        conn.close()
