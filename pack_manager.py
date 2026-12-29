"""
MorningAI — Livello 1: Pacchetti Dati Dichiarativi (`morningai_pack_v1`).
Sicuri, zero codice Python, validazione stretta e importazione idempotente.
"""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any

import catalog_lifecycle
import morning_core as mc

FORMAT_ID = "morningai_pack_v1"
MAX_PACK_BYTES = 2 * 1024 * 1024  # 2 MB

ALLOWED_KINDS = (
    "recipes",
    "workout_plans",
    "exercises",
    "crops",
    "maintenance_templates",
    "media_list",
    "advice_library",
    "rss_feeds",
)


def _plugin_conn(pid: str) -> sqlite3.Connection | None:
    p = mc.DATA_DIR / "plugins" / f"{pid}.db"
    if not p.is_file():
        return None
    c = sqlite3.connect(str(p), timeout=5.0)
    c.row_factory = sqlite3.Row
    return c


def export_pack(cfg: dict[str, Any], kind: str, domain: str = "", ids: list[Any] | None = None) -> dict[str, Any]:
    k = str(kind or "").strip().lower()
    if k not in ALLOWED_KINDS:
        return {"ok": False, "error": f"invalid_kind: {k}"}
    items: list[dict[str, Any]] = []
    meta: dict[str, Any] = {"exported_at": mc.utc_now_iso(), "domain": domain or k}

    if k == "recipes" and (c := _plugin_conn("cucina_dispensa")):
        try:
            rows = c.execute("SELECT id, title, cuisine, prep_min, servings, meal_type, tags_json, steps_it, description_it FROM recipes LIMIT 100").fetchall()
            for r in rows:
                if ids and r["id"] not in ids:
                    continue
                items.append({
                    "title": r["title"],
                    "cuisine": r["cuisine"],
                    "prep_min": int(r["prep_min"] or 20),
                    "servings": int(r["servings"] or 2),
                    "meal_type": r["meal_type"],
                    "tags": json.loads(r["tags_json"] or "[]"),
                    "description_it": r["description_it"] or "",
                    "steps_it": r["steps_it"] or "",
                })
        finally:
            c.close()
    elif k == "crops" and (c := _plugin_conn("orto")):
        try:
            rows = c.execute("SELECT name, family, min_pot_liters, spacing_cm, sun_needs, water_interval_days, notes_it FROM crops LIMIT 100").fetchall()
            items = [dict(r) for r in rows]
        finally:
            c.close()
    elif k == "advice_library" and (c := _plugin_conn("umore_mente")):
        try:
            rows = c.execute("SELECT category, target_states_json, title, author_or_source, duration_label, body_it FROM advice_library LIMIT 100").fetchall()
            for r in rows:
                items.append({
                    "category": r["category"],
                    "target_states": json.loads(r["target_states_json"] or "[]"),
                    "title": r["title"],
                    "author_or_source": r["author_or_source"] or "",
                    "duration_label": r["duration_label"] or "",
                    "body_it": r["body_it"] or "",
                })
        finally:
            c.close()
    elif k == "media_list":
        dom = domain if domain in ("film_serie", "libri", "backlog_giochi") else "film_serie"
        meta["domain"] = dom
        if (c := _plugin_conn(dom)):
            try:
                if dom == "film_serie":
                    rows = c.execute("SELECT title, original_title, media_type, year, genres_json, runtime_min, synopsis_it FROM media_items LIMIT 100").fetchall()
                    for r in rows:
                        items.append({
                            "title": r["title"], "original_title": r["original_title"], "media_type": r["media_type"],
                            "year": r["year"], "genres": json.loads(r["genres_json"] or "[]"), "runtime_min": r["runtime_min"],
                            "synopsis_it": r["synopsis_it"] or "",
                        })
                elif dom == "libri":
                    rows = c.execute("SELECT title, author, year, pages, genres_json, language, synopsis_it FROM books LIMIT 100").fetchall()
                    for r in rows:
                        items.append({
                            "title": r["title"], "author": r["author"], "year": r["year"], "pages": r["pages"],
                            "genres": json.loads(r["genres_json"] or "[]"), "language": r["language"], "synopsis_it": r["synopsis_it"] or "",
                        })
                else:
                    rows = c.execute("SELECT title, platform, genres_json, release_year, hltb_main_hours, notes_mechanics, synopsis_it FROM games LIMIT 100").fetchall()
                    for r in rows:
                        items.append({
                            "title": r["title"], "platform": r["platform"], "genres": json.loads(r["genres_json"] or "[]"),
                            "release_year": r["release_year"], "hltb_main_hours": r["hltb_main_hours"],
                            "notes_mechanics": r["notes_mechanics"] or "", "synopsis_it": r["synopsis_it"] or "",
                        })
            finally:
                c.close()
    elif k == "rss_feeds":
        feeds = ((cfg.get("modules") or {}).get("radar") or {}).get("feeds") or []
        for f in feeds:
            if isinstance(f, dict) and f.get("url"):
                items.append({"name": str(f.get("name") or ""), "url": str(f.get("url") or ""), "category": str(f.get("category") or "general")})
    elif k in ("workout_plans", "exercises") and (c := _plugin_conn("palestra")):
        try:
            tbl = "workout_plans" if k == "workout_plans" else "exercises"
            rows = c.execute(f"SELECT * FROM {tbl} LIMIT 100").fetchall()
            items = [dict(r) for r in rows]
        finally:
            c.close()
    elif k == "maintenance_templates":
        items = [
            {"title": "Tagliando auto", "category": "motore", "interval_days": 365, "priority": "alta"},
            {"title": "Pulizia filtri clima", "category": "filtri", "interval_days": 180, "priority": "media"},
            {"title": "Pulizia polvere PC", "category": "pulizia", "interval_days": 180, "priority": "bassa"},
        ]

    return {"ok": True, "pack": {"format": FORMAT_ID, "kind": k, "meta": meta, "items": items}}


def fetch_pack_from_url(url: str) -> dict[str, Any]:
    u = str(url or "").strip()
    if not u.startswith("https://"):
        raise ValueError("Solo URL https:// consentiti per i pacchetti dati.")
    req = urllib.request.Request(u, headers={"User-Agent": "MorningAI-Pack/1.0"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        raw = resp.read(MAX_PACK_BYTES + 1)
    if len(raw) > MAX_PACK_BYTES:
        raise ValueError("Pacchetto troppo grande (limite 2 MB).")
    return json.loads(raw.decode("utf-8"))


def import_pack(cfg: dict[str, Any], pack: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(pack, dict) or pack.get("format") != FORMAT_ID:
        return {"ok": False, "imported": 0, "skipped": 0, "errors": ["Formato pacchetto non valido (atteso morningai_pack_v1)."]}
    kind = str(pack.get("kind") or "").strip().lower()
    items = pack.get("items")
    if kind not in ALLOWED_KINDS or not isinstance(items, list):
        return {"ok": False, "imported": 0, "skipped": 0, "errors": ["Campi kind/items non validi."]}

    imported = 0
    skipped = 0
    errors: list[str] = []
    now = mc.utc_now_iso()

    if kind == "recipes":
        c = _plugin_conn("cucina_dispensa")
        if not c:
            return {"ok": False, "imported": 0, "skipped": 0, "errors": ["DB cucina_dispensa non disponibile."]}
        try:
            catalog_lifecycle.ensure_lifecycle_tables(c)
            for it in items[:200]:
                if not isinstance(it, dict):
                    skipped += 1
                    continue
                title = str(it.get("title") or "").strip()[:160]
                if not title:
                    skipped += 1
                    continue
                if catalog_lifecycle.is_dismissed(c, catalog_lifecycle.normalize_item_key(title, "ricetta")):
                    skipped += 1
                    continue
                exists = c.execute("SELECT 1 FROM recipes WHERE lower(title)=?", (title.lower(),)).fetchone()
                if exists:
                    skipped += 1
                    continue
                rid = mc.stable_item_id("packrec", title)
                c.execute(
                    """
                    INSERT OR IGNORE INTO recipes(
                        id, title, cuisine, prep_min, servings, meal_type, tags_json, steps_it,
                        description_it, synopsis_lang, source, is_auto_fresh, added_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'it', 'pack', 0, ?)
                    """,
                    (
                        rid, title, str(it.get("cuisine") or "italiana")[:40],
                        max(1, int(it.get("prep_min") or 20)), max(1, int(it.get("servings") or 2)),
                        str(it.get("meal_type") or "cena")[:20],
                        json.dumps([str(t)[:40] for t in (it.get("tags") or [])[:10]], ensure_ascii=False),
                        str(it.get("steps_it") or "")[:3000],
                        str(it.get("description_it") or "")[:600], now,
                    ),
                )
                imported += 1
            c.commit()
        except Exception as exc:
            errors.append(str(exc))
        finally:
            c.close()
    elif kind == "media_list":
        dom = str((pack.get("meta") or {}).get("domain") or "film_serie")
        if dom not in ("film_serie", "libri", "backlog_giochi"):
            dom = "film_serie"
        c = _plugin_conn(dom)
        if not c:
            return {"ok": False, "imported": 0, "skipped": 0, "errors": [f"DB {dom} non disponibile."]}
        try:
            catalog_lifecycle.ensure_lifecycle_tables(c)
            for it in items[:200]:
                if not isinstance(it, dict):
                    skipped += 1
                    continue
                title = str(it.get("title") or "").strip()[:160]
                if not title:
                    skipped += 1
                    continue
                if dom == "film_serie":
                    mt = "serie" if it.get("media_type") == "serie" else "film"
                    if catalog_lifecycle.is_dismissed(c, catalog_lifecycle.normalize_item_key(title, mt)):
                        skipped += 1
                        continue
                    if c.execute("SELECT 1 FROM media_items WHERE lower(title)=? AND media_type=?", (title.lower(), mt)).fetchone():
                        skipped += 1
                        continue
                    cur = c.execute(
                        "INSERT INTO media_items(title, original_title, media_type, year, genres_json, runtime_min, synopsis_it, synopsis_lang, external_source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'it', 'pack', ?)",
                        (title, str(it.get("original_title") or title)[:160], mt, int(it.get("year") or 0), json.dumps(it.get("genres") or [], ensure_ascii=False), int(it.get("runtime_min") or 90), str(it.get("synopsis_it") or "")[:800], now),
                    )
                    c.execute("INSERT OR IGNORE INTO user_media_state(media_id, status, updated_at) VALUES (?, 'watchlist', ?)", (cur.lastrowid, now))
                    imported += 1
                elif dom == "libri":
                    if catalog_lifecycle.is_dismissed(c, catalog_lifecycle.normalize_item_key(title, "libro")):
                        skipped += 1
                        continue
                    if c.execute("SELECT 1 FROM books WHERE lower(title)=?", (title.lower(),)).fetchone():
                        skipped += 1
                        continue
                    cur = c.execute(
                        "INSERT INTO books(title, author, year, pages, genres_json, language, synopsis_it, synopsis_lang, external_source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'it', 'pack', ?)",
                        (title, str(it.get("author") or "")[:120], int(it.get("year") or 0), int(it.get("pages") or 200), json.dumps(it.get("genres") or [], ensure_ascii=False), str(it.get("language") or "it")[:8], str(it.get("synopsis_it") or "")[:800], now),
                    )
                    c.execute("INSERT OR IGNORE INTO user_book_state(book_id, status, updated_at) VALUES (?, 'to_read', ?)", (cur.lastrowid, now))
                    imported += 1
                else:
                    if catalog_lifecycle.is_dismissed(c, catalog_lifecycle.normalize_item_key(title, "gioco")):
                        skipped += 1
                        continue
                    if c.execute("SELECT 1 FROM games WHERE lower(title)=?", (title.lower(),)).fetchone():
                        skipped += 1
                        continue
                    cur = c.execute(
                        "INSERT INTO games(title, platform, genres_json, release_year, hltb_main_hours, notes_mechanics, synopsis_it, synopsis_lang, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'it', 'pack', ?)",
                        (title, str(it.get("platform") or "PC")[:30], json.dumps(it.get("genres") or [], ensure_ascii=False), int(it.get("release_year") or 0), float(it.get("hltb_main_hours") or 10), str(it.get("notes_mechanics") or "")[:500], str(it.get("synopsis_it") or "")[:800], now),
                    )
                    c.execute("INSERT OR IGNORE INTO user_game_state(game_id, status, updated_at) VALUES (?, 'backlog', ?)", (cur.lastrowid, now))
                    imported += 1
            c.commit()
        except Exception as exc:
            errors.append(str(exc))
        finally:
            c.close()
    elif kind == "advice_library":
        c = _plugin_conn("umore_mente")
        if c:
            try:
                for it in items[:100]:
                    title = str(it.get("title") or "").strip()[:140]
                    if not title:
                        skipped += 1
                        continue
                    if c.execute("SELECT 1 FROM advice_library WHERE lower(title)=?", (title.lower(),)).fetchone():
                        skipped += 1
                        continue
                    aid = mc.stable_item_id("packadv", title)
                    c.execute(
                        "INSERT OR IGNORE INTO advice_library(id, category, target_states_json, title, author_or_source, duration_label, body_it, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'pack')",
                        (aid, str(it.get("category") or "pratico"), json.dumps(it.get("target_states") or [], ensure_ascii=False), title, str(it.get("author_or_source") or ""), str(it.get("duration_label") or ""), str(it.get("body_it") or "")[:1000]),
                    )
                    imported += 1
                c.commit()
            finally:
                c.close()
    else:
        errors.append(f"Import automatico non ancora mappato per kind='{kind}'.")

    return {"ok": len(errors) == 0, "kind": kind, "imported": imported, "skipped": skipped, "errors": errors}
