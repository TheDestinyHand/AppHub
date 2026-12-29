"""
MorningAI — Router sicuro di azioni DB in linguaggio naturale (`intent_router.py`).
- Principio inderogabile: `route_intent()` NON scrive mai sui DB di dominio!
- Ogni esecuzione passa da `execute_intent()` con `confirmed: True` obbligatorio
  e whitelist chiusa di intenti (zero URL arbitrari).
- Strategia a 2 livelli (funziona al 100% anche in `zero_ai`):
  1. Parser deterministico rapido in italiano (regex su euro, 3x10, kg, ep, pag, oggi/domani/ore).
  2. Raffinamento opzionale via `decision_engine.decide_choice` e/o `models.function_caller`.
- Registra feedback in `decision_feedback` (`task_id = "route_intent"`) in `data/state.db`.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import decision_engine
import morning_core as mc

FEEDBACK_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS decision_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL DEFAULT 'route_intent',
    raw_text TEXT NOT NULL,
    predicted_intent TEXT NOT NULL,
    predicted_params_json TEXT DEFAULT '{}',
    final_intent TEXT DEFAULT '',
    final_params_json TEXT DEFAULT '{}',
    source_mode TEXT DEFAULT 'rules',
    confidence REAL DEFAULT 0,
    was_correct INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL
);
"""

# Whitelist chiusa degli intenti supportati
INTENT_CATALOG: list[dict[str, Any]] = [
    {
        "intent_id": "spese_budget.add_expense",
        "plugin_id": "spese_budget",
        "label_it": "Registra spesa",
        "execute_method": "POST",
        "execute_endpoint": "/api/p/spese_budget/expenses",
        "route": "#/app/spese_budget",
        "mutates_db": True,
    },
    {
        "intent_id": "palestra.log_set",
        "plugin_id": "palestra",
        "label_it": "Registra serie allenamento",
        "execute_method": "POST",
        "execute_endpoint": "/api/p/palestra/sets",
        "route": "#/app/palestra",
        "mutates_db": True,
    },
    {
        "intent_id": "film_serie.progress",
        "plugin_id": "film_serie",
        "label_it": "Aggiorna episodio serie/film",
        "execute_method": "POST",
        "execute_endpoint": "/api/p/film_serie/items/{id}/progress",
        "route": "#/app/film_serie",
        "mutates_db": True,
    },
    {
        "intent_id": "libri.progress",
        "plugin_id": "libri",
        "label_it": "Aggiorna pagina libro",
        "execute_method": "PATCH",
        "execute_endpoint": "/api/p/libri/books/{id}",
        "route": "#/app/libri",
        "mutates_db": True,
    },
    {
        "intent_id": "calendario_agenda.add_event",
        "plugin_id": "calendario_agenda",
        "label_it": "Aggiungi evento in agenda",
        "execute_method": "POST",
        "execute_endpoint": "/api/p/calendario_agenda/events",
        "route": "#/app/calendario_agenda",
        "mutates_db": True,
    },
    {
        "intent_id": "umore_mente.open_checkin",
        "plugin_id": "umore_mente",
        "label_it": "Apri check-in umore precompilato",
        "execute_method": "NAVIGATE",
        "execute_endpoint": "#/app/umore_mente",
        "route": "#/app/umore_mente",
        "mutates_db": False,
    },
    {
        "intent_id": "cucina_dispensa.craving",
        "plugin_id": "cucina_dispensa",
        "label_it": "Cerca ricetta per voglia/ingredienti",
        "execute_method": "NAVIGATE",
        "execute_endpoint": "#/app/cucina_dispensa",
        "route": "#/app/cucina_dispensa",
        "mutates_db": False,
    },
    {
        "intent_id": "armadio.suggest_outfit",
        "plugin_id": "armadio",
        "label_it": "Suggerisci outfit dall'armadio",
        "execute_method": "NAVIGATE",
        "execute_endpoint": "#/app/armadio",
        "route": "#/app/armadio",
        "mutates_db": False,
    },
    {
        "intent_id": "secchio.capture",
        "plugin_id": "morning_ai",
        "label_it": "Salva nota nel Secchio",
        "execute_method": "POST",
        "execute_endpoint": "/api/v1/capture",
        "route": "#/secchio",
        "mutates_db": True,
    },
]

_INTENT_MAP = {it["intent_id"]: it for it in INTENT_CATALOG}


def _ensure_feedback_table(conn: sqlite3.Connection) -> None:
    conn.executescript(FEEDBACK_SCHEMA_SQL)
    conn.commit()


def _parse_relative_date(text_low: str, base_date: date) -> str:
    if "dopodomani" in text_low:
        return (base_date + timedelta(days=2)).isoformat()
    if "domani" in text_low:
        return (base_date + timedelta(days=1)).isoformat()
    m_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text_low)
    if m_iso:
        return m_iso.group(1)
    m_it = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", text_low)
    if m_it:
        d_i = int(m_it.group(1))
        m_i = int(m_it.group(2))
        y_raw = m_it.group(3)
        y_i = int(y_raw) + 2000 if (y_raw and len(y_raw) == 2) else (int(y_raw) if y_raw else base_date.year)
        try:
            return date(y_i, m_i, d_i).isoformat()
        except ValueError:
            pass
    return base_date.isoformat()


def _guess_expense_category(low: str) -> str:
    if any(k in low for k in ("supermercat", "conad", "lidl", "coop", "esselunga", "panettier", "spesa", "alimentar", "frutt", "pane")):
        return "spesa_casa"
    if any(k in low for k in ("caffè", "caffe", "bar", "pizz", "ristorant", "cena", "pranzo", "sushi", "birra", "aperitiv")):
        return "ristoranti"
    if any(k in low for k in ("palestr", "integrator", "protein", "piscin")):
        return "palestra"
    if any(k in low for k in ("benzina", "treno", "bus", "metro", "parchegg", "taxi", "pedagg", "autostrad")):
        return "trasporti"
    if any(k in low for k in ("abbonament", "netflix", "spotify", "icloud", "fibra")):
        return "abbonamenti"
    if any(k in low for k in ("amazon", "cavo", "ssd", "gpu", "pc", "mouse", "tastier", "software")):
        return "tech"
    return "altro"


def _find_unique_media_match(query: str) -> dict[str, Any] | None:
    db_p = mc.DATA_DIR / "plugins" / "film_serie.db"
    if not db_p.is_file() or not query.strip():
        return None
    try:
        c = sqlite3.connect(f"file:{db_p.resolve().as_posix()}?mode=ro", uri=True, timeout=2.0)
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT id, title, media_type FROM media_items WHERE lower(title) LIKE ? LIMIT 5",
            (f"%{query.strip().lower()}%",),
        ).fetchall()
        c.close()
        if len(rows) == 1:
            return dict(rows[0])
        exact = [dict(r) for r in rows if r["title"].strip().lower() == query.strip().lower()]
        return exact[0] if len(exact) == 1 else None
    except Exception:
        return None


def _find_unique_book_match(query: str) -> dict[str, Any] | None:
    db_p = mc.DATA_DIR / "plugins" / "libri.db"
    if not db_p.is_file() or not query.strip():
        return None
    try:
        c = sqlite3.connect(f"file:{db_p.resolve().as_posix()}?mode=ro", uri=True, timeout=2.0)
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT id, title, author, pages FROM books WHERE lower(title) LIKE ? LIMIT 5",
            (f"%{query.strip().lower()}%",),
        ).fetchall()
        c.close()
        if len(rows) == 1:
            return dict(rows[0])
        exact = [dict(r) for r in rows if r["title"].strip().lower() == query.strip().lower()]
        return exact[0] if len(exact) == 1 else None
    except Exception:
        return None


def _active_plugin_ids(plugins_host: Any) -> set[str]:
    active = {"morning_ai"}
    try:
        for p in plugins_host.discover():
            if p.get("enabled") and p.get("season_status", "active") == "active":
                active.add(str(p.get("id")))
    except Exception:
        # Se non disponibile, consenti gli intenti base
        for it in INTENT_CATALOG:
            active.add(it["plugin_id"])
    return active


def _parse_deterministic(text: str, base_date: date, active_plugins: set[str]) -> tuple[str, float, dict[str, Any], dict[str, Any] | None]:
    raw = str(text or "").strip()
    low = raw.lower()

    # 1. Spese: "speso 14.50 euro dal panettiere", "comprato caffè 1.30"
    if "spese_budget" in active_plugins:
        m_sp = re.search(r"\b(speso|pagato|comprato|acquistato)\b", low)
        m_amt = re.search(r"(\d+(?:[.,]\d{1,2})?)\s*(?:€|euro|eur)?", low)
        has_money = bool(re.search(r"(?:€|euro|eur)", low)) or bool(m_sp)
        if m_sp and m_amt and has_money:
            amount = float(m_amt.group(1).replace(",", "."))
            # Estrai negozio / descrizione
            store = ""
            m_st = re.search(r"\b(?:al|all'|alla|dal|dalla|da|in|presso)\s+([a-zA-ZÀ-ÿ0-9 '\-]+?)(?:\s+(?:oggi|domani|\d)|$)", raw, re.IGNORECASE)
            if m_st:
                store = m_st.group(1).strip(" .,")
            if not store:
                store = re.sub(r"\b(speso|pagato|comprato|acquistato|euro|eur)\b|€|\d+(?:[.,]\d{1,2})?", "", raw, flags=re.IGNORECASE).strip(" .,")
            return (
                "spese_budget.add_expense",
                0.93,
                {
                    "title": store or "Spesa",
                    "store_name": store or "Generico",
                    "amount_eur": round(amount, 2),
                    "category": _guess_expense_category(low),
                    "expense_date": _parse_relative_date(low, base_date),
                    "notes": raw,
                },
                None,
            )

    # 2. Palestra: "ho fatto 3x10 di panca piana a 60kg"
    if "palestra" in active_plugins:
        m_sets = re.search(r"\b(\d+)\s*[xX×]\s*(\d+)\b", raw)
        m_kg = re.search(r"(\d+(?:[.,]\d+)?)\s*kg\b", low)
        if m_sets or ("panca" in low or "squat" in low or "stacco" in low or "serie" in low):
            sets_n = int(m_sets.group(1)) if m_sets else 1
            reps_n = int(m_sets.group(2)) if m_sets else 10
            weight = float(m_kg.group(1).replace(",", ".")) if m_kg else 0.0
            ex_q = raw
            m_ex = re.search(r"\b(?:di|per)\s+([a-zA-ZÀ-ÿ0-9 '\-]+?)(?:\s+(?:a|con|da)\s+\d|\s+\d+kg|$)", raw, re.IGNORECASE)
            if m_ex:
                ex_q = m_ex.group(1).strip(" .,")
            return (
                "palestra.log_set",
                0.92 if m_sets else 0.72,
                {
                    "exercise_query": ex_q,
                    "sets": sets_n,
                    "reps": reps_n,
                    "weight_kg": weight,
                    "notes": raw,
                },
                None,
            )

    # 3. Film & Serie: "finito episodio 3 di Severance" / "visto ep 4 di ..."
    if "film_serie" in active_plugins:
        m_ep = re.search(r"\b(?:episodio|ep\.?|puntata)\s*(\d+)\s+(?:di|della|del)?\s*(.+)$", raw, re.IGNORECASE)
        if m_ep:
            ep_num = int(m_ep.group(1))
            title_q = m_ep.group(2).strip(" .,")
            matched = _find_unique_media_match(title_q)
            return (
                "film_serie.progress",
                0.9 if matched else 0.68,
                {"title_query": title_q, "current_episode": ep_num, "media_id": matched["id"] if matched else None},
                matched,
            )

    # 4. Libri: "sono a pagina 120 di Dune" / "pag 120 di Dune"
    if "libri" in active_plugins:
        m_pg = re.search(r"\b(?:pagina|pag\.?|p\.)\s*(\d+)\s+(?:di|del|della)?\s*(.+)$", raw, re.IGNORECASE)
        if m_pg:
            pg_num = int(m_pg.group(1))
            title_q = m_pg.group(2).strip(" .,")
            matched = _find_unique_book_match(title_q)
            return (
                "libri.progress",
                0.9 if matched else 0.68,
                {"title_query": title_q, "current_page": pg_num, "book_id": matched["id"] if matched else None},
                matched,
            )

    # 5. Calendario / Agenda: "riunione domani alle 15" / "aggiungi appuntamento domani 10:30"
    if "calendario_agenda" in active_plugins:
        m_time = re.search(r"\b(?:alle|ore)?\s*(\d{1,2})(?::(\d{2}))\b|\balle\s+(\d{1,2})\b", low)
        has_date = any(w in low for w in ("oggi", "domani", "dopodomani")) or bool(re.search(r"\b\d{1,2}/\d{1,2}\b", low))
        has_ev_word = any(w in low for w in ("riunione", "appuntamento", "call", "dentista", "visita", "evento", "scadenza", "ricordami"))
        if has_ev_word or (has_date and m_time):
            start_time = "09:00"
            if m_time:
                hh = int(m_time.group(1) or m_time.group(3))
                mm = int(m_time.group(2) or 0)
                if 0 <= hh <= 23 and 0 <= mm <= 59:
                    start_time = f"{hh:02d}:{mm:02d}"
            title = re.sub(r"\b(aggiungi|segna|crea|ricordami|evento|domani|dopodomani|oggi)\b|\balle\s+\d{1,2}(?::\d{2})?\b|\b\d{1,2}:\d{2}\b", "", raw, flags=re.IGNORECASE).strip(" .,-")
            return (
                "calendario_agenda.add_event",
                0.88 if (has_date and m_time) else 0.72,
                {
                    "title": title or raw,
                    "event_date": _parse_relative_date(low, base_date),
                    "start_time": start_time,
                    "duration_min": 60,
                    "category": "personale",
                },
                None,
            )

    # 6. Cucina craving: "cosa cucino veloce col pollo" / "cosa mangio..."
    if "cucina_dispensa" in active_plugins and any(k in low for k in ("cosa cucin", "cosa mangi", "ricett", "ho voglia di")):
        return (
            "cucina_dispensa.craving",
            0.88,
            {"query": raw, "max_minutes": 30 if "veloc" in low else 60},
            None,
        )

    # 7. Armadio outfit: "cosa mi metto stasera elegante"
    if "armadio" in active_plugins and any(k in low for k in ("cosa mi metto", "cosa metto", "outfit", "come mi vest")):
        occasion = "elegante" if "elegant" in low else ("casual" if "casual" in low else ("sport" if "sport" in low else "quotidiano"))
        return (
            "armadio.suggest_outfit",
            0.86,
            {"query": raw, "occasion": occasion},
            None,
        )

    # 8. Umore check-in: "sono stanco ma sereno" / "mi sento..."
    if "umore_mente" in active_plugins and any(k in low for k in ("mi sento", "sono stanc", "sono stressat", "sono seren", "sono felice", "sono ansios", "sono trist")):
        tags = [t for t in ("stanco", "sereno", "stressato", "felice", "ansioso", "triste", "calmo", "rabbia") if t in low]
        return (
            "umore_mente.open_checkin",
            0.8,
            {"note_raw": raw, "tags": tags},
            None,
        )

    # Fallback sicuro: Secchio
    return ("secchio.capture", 0.45, {"raw_text": raw, "lane": "morning"}, None)


def route_intent(cfg: dict[str, Any], plugins_host: Any, text: str, current_date: str | None = None) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {"ok": False, "error": "empty_text"}

    try:
        base_d = date.fromisoformat(str(current_date)[:10]) if current_date else date.today()
    except ValueError:
        base_d = date.today()

    active_plugins = _active_plugin_ids(plugins_host)
    intent_id, conf, params, matched = _parse_deterministic(raw, base_d, active_plugins)
    source_mode = "rules"

    # Livello 2: raffinamento opzionale via decision_engine solo se ambigua / bassa confidenza
    if conf < 0.7:
        eligible = [it for it in INTENT_CATALOG if it["plugin_id"] in active_plugins]
        if eligible:
            de_cands = [{"id": it["intent_id"], "title": it["label_it"], "meta": it["intent_id"], "rule_score": 2.0 if it["intent_id"] == intent_id else 1.0} for it in eligible]
            de_res = decision_engine.decide_choice(cfg, f"Quale azione corrisponde alla frase: '{raw}'?", de_cands, task="route_intent")
            if de_res.get("ok") and not de_res.get("fallback_used") and de_res.get("choice_id") in _INTENT_MAP:
                intent_id = str(de_res["choice_id"])
                conf = float(de_res.get("confidence") or conf)
                source_mode = "decision_engine"

    meta = _INTENT_MAP.get(intent_id) or _INTENT_MAP["secchio.capture"]
    exec_ep = meta["execute_endpoint"]
    if matched and "{id}" in exec_ep:
        exec_ep = exec_ep.replace("{id}", str(matched["id"]))

    # Salva solo traccia di routing in decision_feedback (zero scritture sui DB di dominio!)
    log_id = None
    try:
        conn = mc.connect_db(cfg)
        try:
            _ensure_feedback_table(conn)
            cur = conn.execute(
                """
                INSERT INTO decision_feedback(
                    task_id, raw_text, predicted_intent, predicted_params_json,
                    source_mode, confidence, was_correct, created_at
                ) VALUES ('route_intent', ?, ?, ?, ?, ?, NULL, ?)
                """,
                (raw, intent_id, json.dumps(params, ensure_ascii=False), source_mode, round(conf, 3), mc.utc_now_iso()),
            )
            conn.commit()
            log_id = cur.lastrowid
        finally:
            conn.close()
    except Exception:
        pass

    return {
        "ok": True,
        "intent_id": meta["intent_id"],
        "plugin_id": meta["plugin_id"],
        "confidence": round(conf, 3),
        "source_mode": source_mode,
        "label_it": meta["label_it"],
        "params_draft": params,
        "matched_entity": matched,
        "confirm_required": True,
        "execute_endpoint": exec_ep,
        "execute_method": meta["execute_method"],
        "route": meta["route"],
        "decision_log_id": log_id,
    }


def execute_intent(cfg: dict[str, Any], plugins_host: Any, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """
    Esegue SOLO un intento nella whitelist chiusa e SOLO con `confirmed: True`.
    """
    if not body.get("confirmed"):
        return 400, {"ok": False, "error": "confirmation_required", "message": "Conferma esplicita dell'utente obbligatoria."}

    intent_id = str(body.get("intent_id") or "").strip()
    if intent_id not in _INTENT_MAP:
        return 400, {"ok": False, "error": "intent_not_allowed"}

    meta = _INTENT_MAP[intent_id]
    params = dict(body.get("params") or {})
    was_corrected = bool(body.get("was_corrected"))
    log_id = body.get("decision_log_id")
    status_code = 200
    result: dict[str, Any] = {}

    if intent_id == "spese_budget.add_expense":
        st, res = plugins_host.dispatch_api(
            "spese_budget", "POST", "/expenses", {},
            {
                "expense_date": str(params.get("expense_date") or mc.local_today_str())[:10],
                "category": str(params.get("category") or "altro"),
                "store_name": str(params.get("store_name") or params.get("title") or "").strip(),
                "amount_eur": float(params.get("amount_eur") or 0),
                "notes": str(params.get("notes") or "").strip(),
            },
            cfg,
        )
        status_code, result = st, res
    elif intent_id == "palestra.log_set":
        st, res = plugins_host.dispatch_api(
            "palestra", "POST", "/sets", {},
            {
                "exercise_id": params.get("exercise_id") or "",
                "exercise_name": str(params.get("exercise_query") or ""),
                "reps": int(params.get("reps") or 10),
                "weight_kg": float(params.get("weight_kg") or 0),
                "notes": str(params.get("notes") or ""),
            },
            cfg,
        )
        status_code, result = st, res
    elif intent_id == "film_serie.progress":
        mid = params.get("media_id")
        if not mid:
            return 400, {"ok": False, "error": "media_id_required"}
        st, res = plugins_host.dispatch_api(
            "film_serie", "POST", f"/items/{int(mid)}/progress", {},
            {"current_episode": int(params.get("current_episode") or 1)},
            cfg,
        )
        status_code, result = st, res
    elif intent_id == "libri.progress":
        bid = params.get("book_id")
        if not bid:
            return 400, {"ok": False, "error": "book_id_required"}
        st, res = plugins_host.dispatch_api(
            "libri", "PATCH", f"/books/{int(bid)}", {},
            {"current_page": int(params.get("current_page") or 0)},
            cfg,
        )
        status_code, result = st, res
    elif intent_id == "calendario_agenda.add_event":
        st, res = plugins_host.dispatch_api(
            "calendario_agenda", "POST", "/events", {},
            {
                "title": str(params.get("title") or "").strip(),
                "event_date": str(params.get("event_date") or mc.local_today_str())[:10],
                "start_time": str(params.get("start_time") or "09:00"),
                "duration_min": int(params.get("duration_min") or 60),
                "category": str(params.get("category") or "personale"),
            },
            cfg,
        )
        status_code, result = st, res
    elif intent_id == "secchio.capture":
        raw_t = str(params.get("raw_text") or "").strip()
        if not raw_t:
            return 400, {"ok": False, "error": "empty_text"}
        conn = mc.connect_db(cfg)
        try:
            rid = mc.add_raw_input(conn, source="intent_router", lane=str(params.get("lane") or "morning"), raw_text=raw_t)
            result = {"ok": True, "raw_input_id": rid}
        finally:
            conn.close()
    else:
        # Intenti di sola navigazione / deep-link
        result = {"ok": True, "navigate": meta["route"], "params": params}

    # Aggiorna feedback
    if log_id:
        try:
            conn = mc.connect_db(cfg)
            try:
                _ensure_feedback_table(conn)
                conn.execute(
                    """
                    UPDATE decision_feedback
                    SET final_intent=?, final_params_json=?, was_correct=?
                    WHERE id=?
                    """,
                    (intent_id, json.dumps(params, ensure_ascii=False), 0 if was_corrected else 1, int(log_id)),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass

    return status_code, {
        "ok": 200 <= status_code < 300,
        "intent_id": intent_id,
        "route": meta["route"],
        "result": result,
    }
