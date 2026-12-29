"""
Modulo isolato: Menu del giorno adattivo (Scarico 1–2h / Normale 2–3h / Carico 3–4h+)
Step 7.5:
- La rigenerazione (`menu_regen_seed`) cambia TUTTE e 4 le caselle (`piatto`, `contorno`, `dessert`, `bonus`),
  rispettando eventuali notizie segnate con `today_slot='piatto' | 'contorno'`.
"""

from __future__ import annotations

import json
from typing import Any

import morning_core as mc


def _energy_from_tone(draft_tone: str) -> str:
    tone = (draft_tone or "").strip().lower()
    if tone in {"stanco", "stufo"}:
        return "scarico"
    if tone in {"carico"}:
        return "carico"
    return "normale"


def _slot(
    title: str,
    azione: str,
    tempo: str,
    milestones: list[dict[str, str]] | None = None,
    checkpoint: str = "",
    url: str = "",
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "title": title,
        "azione_specifica": azione,
        "tempo_stimato": tempo,
    }
    if milestones:
        out["milestones"] = milestones
    if checkpoint:
        out["checkpoint"] = checkpoint
    if url:
        out["url"] = url
    return out


def _pick_news_for_slot(conn, slot: str) -> dict[str, Any] | None:
    wid = mc.current_week_id()
    row = conn.execute(
        "SELECT * FROM news_items WHERE week_id=? AND today_slot=? ORDER BY created_at DESC LIMIT 1",
        (wid, slot),
    ).fetchone()
    return dict(row) if row else None


def _pick_piatto_project(conn, seed: int) -> tuple[str, str, str]:
    # 1. Priorità a progetto attivo pinnato manualmente oggi ("Metti come Piatto principale oggi")
    pinned_id = mc.kv_get(conn, "menu_pinned_project_id", "") or ""
    if pinned_id:
        pr = conn.execute("SELECT * FROM active_projects WHERE id=? AND status='attivo'", (pinned_id,)).fetchone()
        if pr:
            azione = pr["whats_missing"] or pr["open_issues"] or pr["current_progress"] or pr["original_idea"]
            return pr["title"], azione, ""

    # 2. Notizia segnata today_slot='piatto'
    news_p = _pick_news_for_slot(conn, "piatto")
    if news_p:
        return news_p["title"], (news_p["summary_it"][:240]), news_p["url"]

    # 3. Progetti Attivi reali (tabella `active_projects` con current_progress/open_issues/whats_missing)
    ap_rows = conn.execute("SELECT * FROM active_projects WHERE status='attivo' ORDER BY updated_at DESC").fetchall()
    pool: list[tuple[str, str, str]] = []
    for pr in ap_rows:
        parts = []
        if pr["current_progress"]:
            parts.append(f"Eri fermo a: {pr['current_progress']}.")
        if pr["open_issues"]:
            parts.append(f"Blocco aperto: {pr['open_issues']}.")
        if pr["whats_missing"]:
            parts.append(f"Prossimo passo: {pr['whats_missing']}")
        azione = " ".join(parts) or pr["original_idea"] or f"Porta avanti {pr['title']}."
        pool.append((pr["title"], azione, ""))

    fallback_projects = [
        (
            "Portfolio Godot 2D: vertical slice giocabile",
            "Chiudi una feature pubblicabile (scena + screenshot/GIF + README breve) pronta da mostrare su GitHub/itch.io.",
            "",
        ),
        (
            "Portfolio AI Locale: benchmark & README riproducibile",
            "Pulisci lo script di benchmark `llama.cpp` su Intel Arc B570, aggiungi tabella risultati reali e grafico SVG per il README.",
            "",
        ),
        (
            "Portfolio Data Analysis: mini-studio DuckDB + SQLite",
            "Pulisci un dataset reale, scrivi 3 query analitiche riproducibili e pubblica notebook/report Markdown con conclusioni chiare.",
            "",
        ),
        (
            "Portfolio Tool Web/Python: demo e test end-to-end",
            "Aggiungi test automatici, screenshot mobile e guida avvio 1-comando a un tuo micro-tool locale.",
            "",
        ),
    ]
    for t, a, u in fallback_projects:
        pool.append((t, a, u))

    # Escludi i titoli del giorno precedente (salvo pin esplicito dell'utente)
    if not mc.kv_get(conn, "menu_pinned_project_id", ""):
        prev_row = conn.execute(
            "SELECT main_dish_json FROM daily_menu WHERE menu_date < ? ORDER BY menu_date DESC LIMIT 1",
            (mc.local_today_str(),),
        ).fetchone()
        if prev_row and prev_row["main_dish_json"]:
            try:
                prev_d = json.loads(prev_row["main_dish_json"])
                prev_title = str((prev_d.get("piatto") or prev_d).get("title") or "").strip().lower()
                filtered = [x for x in pool if x[0].strip().lower() != prev_title]
                if filtered:
                    pool = filtered
            except Exception:
                pass
    return pool[seed % len(pool)]


def _pick_contorno(conn, tempo: str, seed: int) -> dict[str, Any]:
    news_c = _pick_news_for_slot(conn, "contorno")
    if news_c:
        return _slot(
            f"Da Notizie: {news_c['title'][:60]}",
            news_c["summary_it"][:220],
            tempo,
            url=news_c["url"],
        )
    pool = [
        (
            "Modulo helper riutilizzabile (Python)",
            "Estrai una utility pulita (I/O JSON atomico, logging o ETL CSV→SQLite) con 2 test pronti da riusare su altri repo.",
        ),
        (
            "Script ETL / pulizia dati riutilizzabile",
            "Crea uno script leggero che valida e normalizza file CSV/JSON in SQLite o DuckDB per i tuoi progetti Data Analysis.",
        ),
        (
            "Componente UI / Godot riutilizzabile",
            "Isola un modulo UI pulito (card, dialog o barra progresso) esportabile senza dipendenze in più progetti.",
        ),
        (
            "Template README & demo portfolio",
            "Prepara un template README con sezione architettura, screenshot e comandi PowerShell riutilizzabile per ogni nuovo repo.",
        ),
    ]
    t, a = pool[seed % len(pool)]
    return _slot(t, a, tempo)


def _pick_dessert(conn, tempo: str, seed: int) -> dict[str, Any]:
    raw_rows = conn.execute(
        "SELECT content, kind FROM raw_inputs WHERE processed=0 ORDER BY created_at DESC LIMIT 6"
    ).fetchall()
    tut_rows = conn.execute(
        "SELECT title FROM seen_items WHERE type='tutor' OR status='kept_theory' ORDER BY updated_at DESC LIMIT 6"
    ).fetchall()

    pool: list[tuple[str, str]] = []
    for r in raw_rows:
        pool.append(("Smista 1 nota dal Secchio", f"Rileggi e decidi il destino di: \"{r['content'][:90]}\""))
    for r in tut_rows:
        pool.append((f"Ripasso Tutor: {r['title'][:52]}", "Apri Allenati offline e rispondi a voce a 3 flashcard sul testo fonte."))
    if not pool:
        pool = [
            ("Ripasso Tutor attivo", "Ripassa 3 flashcard senza sbirciare la risposta."),
            ("Svuota 2 pensieri dal Secchio", "Assegna un cassetto chiaro o scarta ciò che non ti serve più."),
            ("Sparring Lingue", "Spiega in inglese un tema interessante della giornata in 3 frasi."),
        ]
    t, a = pool[seed % len(pool)]
    return _slot(t, a, tempo)


def _pick_bonus(conn, tempo: str, seed: int) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT title, status, reusable_parts FROM projects WHERE status IN ('cimitero', 'trofeo', 'attivo') ORDER BY updated_at DESC LIMIT 10"
    ).fetchall()
    if len(rows) >= 2:
        a = rows[seed % len(rows)]
        b = rows[(seed + 1) % len(rows)]
        return _slot(
            f"Rimescolatura: {a['title'][:26]} × {b['title'][:26]}",
            f"Incrocia '{a['reusable_parts'] or a['title']}' con '{b['title']}' in una variante sperimentale.",
            tempo,
        )
    fallback = [
        ("Rimescolatura: AI locale × Godot", "Immagina un piccolo gioco a scelte testuali alimentato dai tuoi dati locali."),
        ("Rimescolatura: Secchio × Automazione", "Combina note sparse e regole semplici per ridurre un attrito quotidiano."),
        ("Rimescolatura: Cimitero × Nuova idea", "Recupera un pezzo di codice già scritto in passato e adattalo a un nuovo test."),
    ]
    t, a = fallback[seed % len(fallback)]
    return _slot(t, a, tempo)


def _pick_random_project_nudge(conn, seed: int) -> dict[str, str]:
    rows = conn.execute(
        "SELECT id, title, status, miccia_5min, reusable_parts FROM projects WHERE status IN ('attivo', 'cimitero', 'trofeo')"
    ).fetchall()
    if not rows:
        return {
            "id": "",
            "title": "Nessun progetto salvato ancora",
            "status": "vuoto",
            "prompt": "Promuovi una Idea su misura a progetto attivo o segna una notizia con 'Usa per oggi'.",
        }
    r = rows[seed % len(rows)]
    if r["status"] == "attivo":
        prompt = r["miccia_5min"] or f"Qual è il singolo blocco di '{r['title']}' da portare avanti oggi?"
    elif r["status"] == "cimitero":
        prompt = f"Pezzo riusabile da recuperare: {r['reusable_parts'] or 'struttura base'}."
    else:
        prompt = f"Hai già chiuso '{r['title']}': puoi riciclarne uno snippet oggi?"
    return {"id": r["id"], "title": r["title"], "status": r["status"], "prompt": prompt}


def run(ctx) -> list[dict[str, Any]]:
    if not ctx.enabled("menu_3_caselle"):
        return []

    budgets = (ctx.cfg.get("menu") or {}).get("energy_budgets") or {}
    b_sc = budgets.get("scarico", {"total": "1–2 ore", "piatto": "45–60 min", "contorno": "20–30 min", "dessert": "15–20 min"})
    b_no = budgets.get("normale", {"total": "2–3 ore", "piatto": "90–120 min", "contorno": "30–45 min", "dessert": "20–30 min", "bonus": "20–30 min"})
    b_ca = budgets.get("carico", {"total": "3–4+ ore", "piatto": "3–4 ore", "contorno": "45–60 min", "dessert": "30–45 min", "bonus": "30–45 min"})

    seed = int(mc.kv_get(ctx.conn, "menu_regen_seed", "0") or "0")
    lead_project, lead_azione, lead_url = _pick_piatto_project(ctx.conn, seed)
    recent_tone = mc.get_latest_draft_tone(ctx.conn)
    live_sig = mc.compute_live_energy_signal(ctx.conn, ctx.today)
    suggested_energy = live_sig["suggested_energy"] if live_sig else _energy_from_tone(recent_tone)
    suggested_energy_reason = live_sig["reason"] if live_sig else (f"{suggested_energy} · da tono recente" if recent_tone else "")
    memory_block = mc.get_user_memory_prompt_block(ctx.conn, max_items=4)
    if memory_block and "milestone" in memory_block.lower():
        lead_azione = f"{lead_azione} (spezza in blocchi sotto 60 min)"

    base_milestones = [
        {"id": "m1", "label": f"M1 — Contesto & obiettivo su: {lead_project[:42]}", "time": "45 min"},
        {"id": "m2", "label": "M2 — Implementazione blocco principale funzionante", "time": "60 min"},
        {"id": "m3", "label": "M3 — Rifinitura, test reale e gestione errori", "time": "45–60 min"},
        {"id": "m4", "label": "M4 — Checkpoint finale e briciola per domani", "time": "30 min"},
    ]

    p_no_title, p_no_azione, p_no_url = _pick_piatto_project(ctx.conn, seed + 1)
    p_ca_title, p_ca_azione, p_ca_url = _pick_piatto_project(ctx.conn, seed + 2)

    variants = {
        "scarico": {
            "budget_total": b_sc["total"],
            "piatto": _slot(lead_project, lead_azione, b_sc["piatto"], milestones=base_milestones[:2], checkpoint="Lascia il file funzionante e annota 1 riga in 'Sto staccando'.", url=lead_url),
            "contorno": _pick_contorno(ctx.conn, b_sc["contorno"], seed),
            "dessert": _pick_dessert(ctx.conn, b_sc["dessert"], seed),
        },
        "normale": {
            "budget_total": b_no["total"],
            "piatto": _slot(p_no_title, p_no_azione, b_no["piatto"], milestones=base_milestones[:3], checkpoint="Verifica il test principale prima di chiudere.", url=p_no_url),
            "contorno": _pick_contorno(ctx.conn, b_no["contorno"], seed + 1),
            "dessert": _pick_dessert(ctx.conn, b_no["dessert"], seed + 1),
            "bonus": _pick_bonus(ctx.conn, b_no.get("bonus", "20–30 min"), seed),
        },
        "carico": {
            "budget_total": b_ca["total"],
            "piatto": _slot(p_ca_title, p_ca_azione, b_ca["piatto"], milestones=base_milestones, checkpoint=f"Lascia {p_ca_title[:40]} in stato eseguibile con backup/briciola.", url=p_ca_url),
            "contorno": _pick_contorno(ctx.conn, b_ca["contorno"], seed + 2),
            "dessert": _pick_dessert(ctx.conn, b_ca["dessert"], seed + 2),
            "bonus": _pick_bonus(ctx.conn, b_ca.get("bonus", "30–45 min"), seed + 1),
        },
    }

    alternatives = {
        "piatto": [
            _slot("Refactoring mirato", "Semplifica un modulo Python esistente eliminando codice duplicato.", "60 min"),
            _slot("Prototipo Godot 2D", "Costruisci una mini-scena interattiva con segnali, Tween e input reale.", "90 min"),
            _slot("Pipeline dati locale", "Crea uno script che riassume i tuoi file JSON/SQLite in Markdown.", "60 min"),
        ],
        "contorno": [
            _slot("Helper CLI riutilizzabile", "Scrivi un piccolo comando riutilizzabile per backup o ricerca file.", "30 min"),
            _slot("Template progetto base", "Salva una struttura cartelle/boilerplate pulita da clonare nei prossimi test.", "30 min"),
            _slot("Pulizia rapida Libreria", "Sposta file obsoleti in CestinoTemp/ senza toccare Archivio o Trofei.", "20 min"),
        ],
        "dessert": [
            _slot("Ripasso 3 flashcard Tutor", "Apri Allenati offline e rispondi a voce prima di controllare la risposta.", "15 min"),
            _slot("Smistamento Secchio", "Svuota 2–3 pensieri sparsi nel Secchio assegnando un cassetto chiaro.", "20 min"),
            _slot("Sparring Lingue", "Spiega in inglese un tema tenuto oggi usando il lang_sparring_pack.", "15 min"),
        ],
    }

    reset_menu = {
        "label": "Reset pomeridiano (nessun debito)",
        "budget_total": "45–60 min",
        "piatto": _slot(f"Salvataggio punto su {lead_project[:42]}", "Chiudi il file aperto lasciandolo pulito e scrivi 1 briciola in 'Sto staccando'.", "20 min"),
        "contorno": _slot("Controllo rapido script/coda", "Evadi solo le eventuali divergenze chiacchiere e 2 carte leggere.", "15 min"),
        "dessert": _slot("Ripasso leggero", "Leggi 1 nota dal Secchio o chiudi serenamente.", "10 min"),
    }

    night_fallback_menu = {
        "label": "Menu di riserva offline (PC spento)",
        "budget_total": "45–60 min",
        "piatto": _slot("Lettura in Sala d'attesa", "Leggi per intero 1 articolo salvato offline sul telefono.", "25 min"),
        "contorno": _slot("Quiz Tutor offline", "Ripassa il tutor_quiz_pack in cache.", "15 min"),
        "dessert": _slot("Cattura idee al volo", "Salva 1–2 briciole o vocali nel Secchio offline.", "10 min"),
    }

    nudge = _pick_random_project_nudge(ctx.conn, seed)
    menu_bundle = {
        "date": ctx.today,
        "regen_seed": seed,
        "suggested_energy": suggested_energy,
        "suggested_energy_reason": suggested_energy_reason,
        "source_draft_tone": recent_tone,
        "variants": variants,
        "alternatives": alternatives,
        "reset_menu": reset_menu,
        "night_fallback_menu": night_fallback_menu,
        "random_project_nudge": nudge,
        "regenerated_at": mc.utc_now_iso(),
    }
    ctx.exports["menus"] = menu_bundle

    now = mc.utc_now_iso()
    chosen = variants[suggested_energy]
    ctx.conn.execute(
        """
        INSERT INTO daily_menu(
            menu_date, main_dish_json, side_dish_json, dessert_json,
            afternoon_reset_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(menu_date) DO UPDATE SET
            main_dish_json=excluded.main_dish_json,
            side_dish_json=excluded.side_dish_json,
            dessert_json=excluded.dessert_json,
            afternoon_reset_json=excluded.afternoon_reset_json,
            updated_at=excluded.updated_at
        """,
        (
            ctx.today,
            json.dumps({"piatto": chosen["piatto"], "variants": variants, "alternatives": alternatives, "suggested_energy": suggested_energy, "random_project_nudge": nudge}, ensure_ascii=False),
            json.dumps({"contorno": chosen["contorno"]}, ensure_ascii=False),
            json.dumps({"dessert": chosen["dessert"]}, ensure_ascii=False),
            json.dumps({"reset_menu": reset_menu, "night_fallback_menu": night_fallback_menu}, ensure_ascii=False),
            now,
            now,
        ),
    )
    ctx.conn.commit()

    card = mc.make_card(
        card_id=f"menu_{ctx.today}",
        card_type="menu",
        title=f"Menu di oggi ({suggested_energy.capitalize()} · {chosen.get('budget_total', '2–3 ore')})",
        hook=f"Piatto: {chosen['piatto']['title']} ({chosen['piatto']['tempo_stimato']})",
        source="menu_3_caselle",
        body_md=f"Azione: {chosen['piatto']['azione_specifica']}",
        priority=15,
        intent_bucket="utile",
        meta=menu_bundle,
    )
    return [card]
