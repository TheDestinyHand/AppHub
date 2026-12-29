"""
Caricamento e rimozione pulita dei dati demo ([DEMO]) tracciati in `demo_records`
dentro `<DATA_DIR>/state.db`. Copre tutti i moduli principali senza toccare dati reali
né cataloghi seed.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import morning_core as mc


def _ensure_tracker(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS demo_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            db_name TEXT NOT NULL,
            table_name TEXT NOT NULL,
            record_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(db_name, table_name, record_id)
        )
        """
    )
    conn.commit()


def _track(tracker: sqlite3.Connection, db_name: str, table_name: str, record_id: Any) -> None:
    tracker.execute(
        "INSERT OR IGNORE INTO demo_records(db_name, table_name, record_id, created_at) VALUES (?, ?, ?, ?)",
        (db_name, table_name, str(record_id), mc.utc_now_iso()),
    )


def _open_plugin_db(data_dir: Path, pid: str) -> sqlite3.Connection | None:
    p = data_dir / "plugins" / f"{pid}.db"
    if not p.is_file():
        return None
    c = sqlite3.connect(str(p), timeout=5.0)
    c.row_factory = sqlite3.Row
    return c


def load_demo_data(data_dir: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    tracker = mc.connect_db(cfg)
    _ensure_tracker(tracker)
    counts: dict[str, int] = {}
    today = mc.local_today_str()
    now = mc.utc_now_iso()

    def _safe_plugin_init(pid: str) -> None:
        try:
            import morning_plugins
            host = morning_plugins.PluginHost()
            host.dispatch_api(pid, "GET", "/summary", {}, {}, cfg)
        except Exception:
            pass

    def _cols(c: sqlite3.Connection, tbl: str) -> set[str]:
        return {r[1] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}

    # 1. spese_budget
    _safe_plugin_init("spese_budget")
    if (c := _open_plugin_db(data_dir, "spese_budget")):
        try:
            cols = _cols(c, "expenses")
            if cols:
                data_map = {
                    "expense_date": today, "spent_date": today,
                    "amount_eur": 28.50, "category": "alimentari",
                    "merchant": "[DEMO] Supermercato", "store": "[DEMO] Supermercato",
                    "description": "[DEMO] Spesa esempio", "notes": "[DEMO] Spesa esempio",
                    "source": "demo", "created_at": now,
                }
                use_cols = [k for k in data_map if k in cols]
                ph = ",".join("?" for _ in use_cols)
                cur = c.execute(f"INSERT INTO expenses({','.join(use_cols)}) VALUES ({ph})", [data_map[k] for k in use_cols])
                _track(tracker, "spese_budget.db", "expenses", cur.lastrowid)
                c.commit()
                counts["spese_budget"] = 1
        except Exception:
            pass
        finally:
            c.close()

    # 2. umore_mente
    _safe_plugin_init("umore_mente")
    if (c := _open_plugin_db(data_dir, "umore_mente")):
        try:
            cols = _cols(c, "mood_entries")
            n = 0
            for hh, m, e, s, note in (("09:15", 4, 4, 2, "[DEMO] Buon inizio giornata"), ("18:30", 3, 2, 3, "[DEMO] Leggera stanchezza serale")):
                dm = {"created_at": now, "entry_date": today, "entry_time": hh, "mood": m, "energy": e, "stress": s, "motivation": 3, "note_raw": note}
                uc = [k for k in dm if k in cols]
                ph = ",".join("?" for _ in uc)
                cur = c.execute(f"INSERT INTO mood_entries({','.join(uc)}) VALUES ({ph})", [dm[k] for k in uc])
                _track(tracker, "umore_mente.db", "mood_entries", cur.lastrowid)
                n += 1
            c.commit()
            counts["umore_mente"] = n
        except Exception:
            pass
        finally:
            c.close()

    # 3. calendario_agenda
    _safe_plugin_init("calendario_agenda")
    if (c := _open_plugin_db(data_dir, "calendario_agenda")):
        try:
            cols = _cols(c, "events")
            dm = {"title": "[DEMO] Sessione progetto", "event_date": today, "start_time": "10:00", "end_time": "11:30", "duration_min": 90, "category": "progetto", "notes": "[DEMO] Evento di esempio", "status": "planned", "created_at": now}
            uc = [k for k in dm if k in cols]
            ph = ",".join("?" for _ in uc)
            cur = c.execute(f"INSERT INTO events({','.join(uc)}) VALUES ({ph})", [dm[k] for k in uc])
            _track(tracker, "calendario_agenda.db", "events", cur.lastrowid)
            c.commit()
            counts["calendario_agenda"] = 1
        except Exception:
            pass
        finally:
            c.close()

    # 4. palestra
    _safe_plugin_init("palestra")
    if (c := _open_plugin_db(data_dir, "palestra")):
        try:
            cols = _cols(c, "workout_plans")
            if cols:
                dm = {"title": "[DEMO] Full Body Base", "name": "[DEMO] Full Body Base", "env": "casa", "notes": "[DEMO] Scheda di esempio", "created_at": now}
                uc = [k for k in dm if k in cols]
                ph = ",".join("?" for _ in uc)
                cur = c.execute(f"INSERT INTO workout_plans({','.join(uc)}) VALUES ({ph})", [dm[k] for k in uc])
                _track(tracker, "palestra.db", "workout_plans", cur.lastrowid)
                c.commit()
                counts["palestra"] = 1
        except Exception:
            pass
        finally:
            c.close()

    # 5. armadio
    _safe_plugin_init("armadio")
    if (c := _open_plugin_db(data_dir, "armadio")):
        try:
            n = 0
            for nm, cat, col, w in (("[DEMO] T-shirt bianca", "base", "bianco", 1), ("[DEMO] Jeans scuri", "bottom", "blu", 3)):
                cur = c.execute(
                    "INSERT INTO garments(name, category, primary_color, warmth_level, rainproof, windproof, tags_source, created_at) VALUES (?, ?, ?, ?, 0, 0, 'manual', ?)",
                    (nm, cat, col, w, now),
                )
                _track(tracker, "armadio.db", "garments", cur.lastrowid)
                n += 1
            c.commit()
            counts["armadio"] = n
        except Exception:
            pass
        finally:
            c.close()

    # 6. orto
    _safe_plugin_init("orto")
    if (c := _open_plugin_db(data_dir, "orto")):
        try:
            cols = _cols(c, "spaces")
            if cols:
                dm = {"name": "[DEMO] Vaso balcone basilico", "space_type": "vaso", "volume_liters": 12, "sun_exposure": "pieno_sole", "grid_cols": 1, "grid_rows": 1, "active": 1, "notes": "[DEMO] Spazio di esempio"}
                uc = [k for k in dm if k in cols]
                ph = ",".join("?" for _ in uc)
                cur = c.execute(f"INSERT INTO spaces({','.join(uc)}) VALUES ({ph})", [dm[k] for k in uc])
                _track(tracker, "orto.db", "spaces", cur.lastrowid)
                c.commit()
                counts["orto"] = 1
        except Exception:
            pass
        finally:
            c.close()

    # 7. film_serie
    _safe_plugin_init("film_serie")
    if (c := _open_plugin_db(data_dir, "film_serie")):
        try:
            cur = c.execute(
                "INSERT INTO media_items(title, original_title, media_type, year, genres_json, runtime_min, synopsis_it, synopsis_lang, external_source, created_at) VALUES ('[DEMO] Film di esempio', 'Demo Film', 'film', 2025, '[\"comico\"]', 95, 'Titolo dimostrativo rimovibile in qualsiasi momento da Impostazioni.', 'it', 'demo', ?)",
                (now,),
            )
            mid = cur.lastrowid
            c.execute("INSERT OR IGNORE INTO user_media_state(media_id, status, updated_at) VALUES (?, 'watchlist', ?)", (mid, now))
            _track(tracker, "film_serie.db", "media_items", mid)
            c.commit()
            counts["film_serie"] = 1
        except Exception:
            pass
        finally:
            c.close()

    # 8. libri
    _safe_plugin_init("libri")
    if (c := _open_plugin_db(data_dir, "libri")):
        try:
            cur = c.execute(
                "INSERT INTO books(title, author, year, pages, genres_json, language, synopsis_it, synopsis_lang, external_source, created_at) VALUES ('[DEMO] Libro di esempio', 'Autore Demo', 2025, 210, '[\"umoristico\",\"comico\"]', 'it', 'Libro dimostrativo rimovibile in qualsiasi momento da Impostazioni.', 'it', 'demo', ?)",
                (now,),
            )
            bid = cur.lastrowid
            c.execute("INSERT OR IGNORE INTO user_book_state(book_id, status, updated_at) VALUES (?, 'to_read', ?)", (bid, now))
            _track(tracker, "libri.db", "books", bid)
            c.commit()
            counts["libri"] = 1
        except Exception:
            pass
        finally:
            c.close()

    # 9. backlog_giochi
    _safe_plugin_init("backlog_giochi")
    if (c := _open_plugin_db(data_dir, "backlog_giochi")):
        try:
            cur = c.execute(
                "INSERT INTO games(title, platform, genres_json, release_year, hltb_main_hours, synopsis_it, synopsis_lang, source, created_at) VALUES ('[DEMO] Indie di esempio', 'PC', '[\"indie\",\"rilassante\"]', 2025, 6, 'Gioco dimostrativo rimovibile in qualsiasi momento da Impostazioni.', 'it', 'demo', ?)",
                (now,),
            )
            gid = cur.lastrowid
            c.execute("INSERT OR IGNORE INTO user_game_state(game_id, status, updated_at) VALUES (?, 'backlog', ?)", (gid, now))
            _track(tracker, "backlog_giochi.db", "games", gid)
            c.commit()
            counts["backlog_giochi"] = 1
        except Exception:
            pass
        finally:
            c.close()

    tracker.commit()
    tracker.close()
    return {"ok": True, "loaded": counts, "total_loaded": sum(counts.values())}


def clear_demo_data(data_dir: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    tracker = mc.connect_db(cfg)
    _ensure_tracker(tracker)
    rows = tracker.execute("SELECT id, db_name, table_name, record_id FROM demo_records").fetchall()
    removed = 0
    by_db: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        by_db.setdefault(r["db_name"], []).append(r)

    fk_cleanup = {
        ("film_serie.db", "media_items"): ("user_media_state", "media_id"),
        ("libri.db", "books"): ("user_book_state", "book_id"),
        ("backlog_giochi.db", "games"): ("user_game_state", "game_id"),
    }

    for db_name, recs in by_db.items():
        p = data_dir / "plugins" / db_name if db_name != "state.db" else data_dir / "state.db"
        if not p.is_file():
            continue
        c = sqlite3.connect(str(p), timeout=5.0)
        try:
            for r in recs:
                tbl = r["table_name"]
                if not tbl.replace("_", "").isalnum():
                    continue
                try:
                    fk = fk_cleanup.get((db_name, tbl))
                    if fk:
                        c.execute(f"DELETE FROM {fk[0]} WHERE {fk[1]}=?", (r["record_id"],))
                    cur = c.execute(f"DELETE FROM {tbl} WHERE id=?", (r["record_id"],))
                    removed += cur.rowcount
                except Exception:
                    pass
            c.commit()
        finally:
            c.close()

    tracker.execute("DELETE FROM demo_records")
    tracker.commit()
    tracker.close()
    return {"ok": True, "removed": removed}
