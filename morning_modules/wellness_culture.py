"""
Modulo isolato: Carte di respiro (Fuori bolla, Lingue + `lang_sparring_pack`,
`idea_su_misura` tecnica e approfondita con anti-ripetizione) e `stop_card`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import morning_core as mc
import morning_llm

FUORI_BOLLA_POOL = [
    ("La regola del 50% nei giochi arcade", "Come il game design classico usa ricompense brevi per evitare la noia senza frustrare."),
    ("L'effetto Zeigarnik", "I task interrotti restano in mente molto più di quelli chiusi: ecco perché una 'briciola' aiuta a staccare."),
    ("Il paradosso della scelta", "Ridurre le opzioni da 20 a 3 aumenta la soddisfazione e la probabilità di agire subito."),
    ("Architettura del silenzio", "Spazi con meno rumore visivo riducono la fatica decisionale nelle prime ore del giorno."),
]

IDEA_SU_MISURA_POOL = [
    {
        "title": "Mazzo decisionale Godot 2D riutilizzabile",
        "why_interesting": "Trasforma la meccanica swipe di MorningAI in un componente Godot pulito da riusare per mini-giochi narrativi o gestionali a carte.",
        "architettura_minima": "CardData (Resource: titolo, testo, effetti left/right) -> CardView (Control con _gui_input + Tween per snap/rotazione) -> DeckManager (Node che emette signal `card_decided(data, dir)`).",
        "esempio_concreto": (
            "# CardView.gd (Godot 4)\n"
            "extends Control\n"
            "signal swiped(direction: String)\n"
            "var _start := Vector2.ZERO\n"
            "func _gui_input(ev: InputEvent) -> void:\n"
            "    if ev is InputEventMouseButton and ev.pressed:\n"
            "        _start = ev.position\n"
            "    elif ev is InputEventMouseButton and not ev.pressed:\n"
            "        var dx := ev.position.x - _start.x\n"
            "        if abs(dx) > 110:\n"
            "            swiped.emit('right' if dx > 0 else 'left')\n"
            "        else:\n"
            "            create_tween().tween_property(self, 'position', Vector2.ZERO, 0.15)"
        ),
        "passi": [
            "1) Definisci `CardData.gd` (Resource con title, hook, left_delta, right_delta) — 15 min",
            "2) Crea `CardView.tscn` (Control + Label) con `_gui_input` e `Tween` di ritorno — 30 min",
            "3) Collega `DeckManager.gd` a 5 carte JSON e 2 barre risorsa (Energia/Focus) — 45 min",
        ],
        "variazioni": [
            "Aggiungi un secondo asse verticale (su/giù) per scelte di approfondimento o rinvio.",
            "Esporta i pacchetti carte direttamente da `data/latest_digest.json`.",
        ],
    },
    {
        "title": "CLI `peekdb` per interrogare SQLite/CSV/JSON con DuckDB",
        "why_interesting": "Un solo comando PowerShell per esplorare `state.db`, export JSON e log CSV senza aprire fogli pesanti né scrivere boilerplate.",
        "architettura_minima": "`peekdb.py` (argparse + duckdb in-memory): legge estensione input -> registra vista SQL -> esegue query -> stampa tabella compatta o export Markdown.",
        "esempio_concreto": (
            "import duckdb, sys\n"
            "src = sys.argv[1]\n"
            "sql = sys.argv[2] if len(sys.argv) > 2 else 'SELECT * FROM t LIMIT 10'\n"
            "con = duckdb.connect()\n"
            "if src.endswith('.db'):\n"
            "    con.execute(f\"ATTACH '{src}' AS s (TYPE SQLITE, READ_ONLY)\")\n"
            "    print(con.execute(sql).df().to_string(index=False))\n"
            "else:\n"
            "    con.execute(f\"CREATE VIEW t AS SELECT * FROM '{src}'\")\n"
            "    print(con.execute(sql).df().to_string(index=False))"
        ),
        "passi": [
            "1) Scrivi `peekdb.py` con supporto `.csv`, `.json` e `.db` SQLite sola lettura — 20 min",
            "2) Aggiungi flag `--md` per copiare la tabella in Markdown nel Secchio — 20 min",
            "3) Crea una query salvata che mostra i 5 argomenti più promossi di `MorningAI` — 20 min",
        ],
        "variazioni": [
            "Integra `duckdb` nel Meta-Audit per calcolare trend multi-settimana più puliti.",
            "Aggiungi autocomplete dei nomi tabella SQLite.",
        ],
    },
    {
        "title": "Benchmark automatico driver Intel Arc + llama.cpp",
        "why_interesting": "Misura in 2 minuti se un nuovo driver Vulkan o un nuovo quant di `Qwen4` migliora davvero prefill/decode t/s sul tuo PC.",
        "architettura_minima": "`bench_llama.py` -> prompt fisso (short + long context) -> `POST /v1/chat/completions` -> estrae `timings` -> confronta con media `llama_runs` in `state.db`.",
        "esempio_concreto": (
            "import json, urllib.request, morning_core as mc\n"
            "req = urllib.request.Request(\n"
            "    'http://127.0.0.1:8080/v1/chat/completions',\n"
            "    data=json.dumps({'model':'unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL','max_tokens':128,'messages':[{'role':'user','content':'Riassumi Vulkan in 3 righe.'}]}).encode(),\n"
            "    headers={'Content-Type':'application/json'}\n"
            ")\n"
            "res = json.loads(urllib.request.urlopen(req, timeout=120).read())\n"
            "t = res.get('timings', {})\n"
            "print(f\"prefill={t.get('prompt_per_second'):.1f} t/s | decode={t.get('predicted_per_second'):.1f} t/s\")"
        ),
        "passi": [
            "1) Fissa 2 prompt standard (corto 60 tok, lungo 1500 tok) in `bench_prompts.json` — 15 min",
            "2) Registra `prefill_tps`, `decode_tps` e `free_ram_gb` in `llama_runs` — 25 min",
            "3) Stampa delta % rispetto al miglior run storico prima di chiudere il server — 20 min",
        ],
        "variazioni": [
            "Aggiungi un flag `--compare-ollama` per misurare il gap tra `mimo-v2.6:9b` e `Qwen4`.",
            "Salva automaticamente i risultati in una nota Markdown mensile.",
        ],
    },
    {
        "title": "Estrattore locale URL → Markdown pulito per `InboxLettura`",
        "why_interesting": "Elimina le tab aperte nel browser: incolli un URL e salvi solo testo leggibile offline pronto per la Sala d'attesa e il Tutor.",
        "architettura_minima": "`clip2md.py`: `urllib.request` -> parser HTML stdlib (`HTMLParser` che scarta `script`/`style`/`nav`) -> frontmatter YAML -> salvataggio in `Library/InboxLettura/`.",
        "esempio_concreto": (
            "from html.parser import HTMLParser\n"
            "class TextExtractor(HTMLParser):\n"
            "    def __init__(self):\n"
            "        super().__init__()\n"
            "        self.skip = False; self.parts = []\n"
            "    def handle_starttag(self, tag, attrs):\n"
            "        if tag in ('script','style','nav'): self.skip = True\n"
            "    def handle_endtag(self, tag):\n"
            "        if tag in ('script','style','nav'): self.skip = False\n"
            "    def handle_data(self, data):\n"
            "        if not self.skip and data.strip(): self.parts.append(data.strip())\n"
            "# Output -> Library/InboxLettura/2026-12-27_titolo.md"
        ),
        "passi": [
            "1) Implementa `TextExtractor` stdlib che conserva titoli e paragrafi — 20 min",
            "2) Aggiungi frontmatter con `url`, `saved_at` e stima minuti di lettura — 20 min",
            "3) Collegalo a `POST /api/v1/capture` quando `kind=='link'` — 30 min",
        ],
        "variazioni": [
            "Genera automaticamente 3 flashcard base sul solo testo estratto.",
            "Supporta bookmarklet 1-click da browser desktop.",
        ],
    },
]


def _recent_idea_titles(conn, limit: int = 7) -> set[str]:
    rows = conn.execute(
        "SELECT title FROM seen_items WHERE type='idea_su_misura' ORDER BY updated_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return {r["title"].replace("Idea su misura:", "").strip().lower() for r in rows}


def _build_idea_su_misura(ctx, day_num: int) -> dict[str, Any]:
    recent_titles = _recent_idea_titles(ctx.conn)
    candidates = [x for x in IDEA_SU_MISURA_POOL if x["title"].strip().lower() not in recent_titles]
    if not candidates:
        candidates = IDEA_SU_MISURA_POOL
    base = dict(candidates[day_num % len(candidates)])

    kept_row = ctx.conn.execute(
        "SELECT title, topic FROM seen_items WHERE status IN ('kept_theory', 'kept_try') ORDER BY updated_at DESC LIMIT 1"
    ).fetchone()

    if not ctx.dry_run and kept_row:
        avoid = ", ".join(sorted(recent_titles)[:5]) or "nessuna"
        mem_block = mc.get_user_memory_prompt_block(ctx.conn)
        llm_out = ctx.llm.chat(
            profile="deep",
            system=(
                "Proponi UNA idea di progetto pubblicabile per portfolio misto (Python / AI locale Intel Arc Vulkan / tool web / Godot 2D / Data Analysis DuckDB-SQLite). "
                "Deve produrre un deliverable concreto e mostrabile su GitHub/itch.io (demo, benchmark, dataset pulito, test o README con screenshot), NON un micro-esercizio fine a se stesso. "
                "NON ripetere idee già usate. Rispondi SOLO JSON valido con chiavi: "
                "{\"title\":\"...\",\"why_interesting\":\"1-2 righe sul valore portfolio\",\"architettura_minima\":\"componenti/nodi/file e flusso\",\"esempio_concreto\":\"snippet reale 8-15 righe\",\"passi\":[\"step 1 — min\",\"step 2 — min\",\"step 3 — min\"],\"variazioni\":[\"estensione 1\",\"estensione 2\"]}"
                + (f"\n\n{mem_block}" if mem_block else "")
            ),
            prompt=f"Tema recente apprezzato: {kept_row['title']} ({kept_row['topic']}). Evita titoli simili a: {avoid}",
            task="idea_su_misura",
            max_tokens=700,
        )
        parsed = morning_llm.extract_json_object(llm_out or "")
        if isinstance(parsed, dict) and parsed.get("title") and parsed.get("architettura_minima") and parsed.get("esempio_concreto"):
            base = {
                "title": str(parsed["title"]),
                "why_interesting": str(parsed.get("why_interesting") or base["why_interesting"]),
                "architettura_minima": str(parsed["architettura_minima"]),
                "esempio_concreto": str(parsed["esempio_concreto"]),
                "passi": list(parsed.get("passi") or base["passi"]),
                "variazioni": list(parsed.get("variazioni") or base["variazioni"]),
            }

    active = mc.get_active_projects(ctx.conn)
    max_active = int(ctx.cfg.get("runtime", {}).get("max_active_projects", 2))
    cap_blocked = len(active) >= max_active

    passi_md = "\n".join(f"- {p}" for p in base["passi"])
    var_md = "\n".join(f"- {v}" for v in base["variazioni"])
    body_md = (
        f"**Architettura minima:**\n{base['architettura_minima']}\n\n"
        f"**Esempio concreto:**\n```\n{base['esempio_concreto']}\n```\n\n"
        f"**Passi operativi:**\n{passi_md}\n\n"
        f"**Variazioni future:**\n{var_md}"
    )

    card = mc.make_card(
        card_id=f"idea_misura_{ctx.today}",
        card_type="idea_su_misura",
        title=f"Idea su misura: {base['title']}",
        hook=base["why_interesting"],
        source="idea_su_misura",
        body_md=body_md,
        score=8.4,
        topic="idea_su_misura",
        tags=["idea_su_misura", "custom"],
        priority=36,
        intent_bucket="sfizio",
        meta={
            "why_interesting": base["why_interesting"],
            "architettura_minima": base["architettura_minima"],
            "esempio_concreto": base["esempio_concreto"],
            "passi": base["passi"],
            "variazioni": base["variazioni"],
            "first_step_15min": base["passi"][0] if base["passi"] else "",
            "shuffle_variant": base["variazioni"][0] if base["variazioni"] else "",
            "active_cap_blocked": cap_blocked,
            "active_to_pause": [p["title"] for p in active[:max_active]] if cap_blocked else [],
        },
    )
    mc.upsert_card(ctx.conn, card)
    return card


def run(ctx) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    day_num = datetime.now().timetuple().tm_yday

    # 1. Fuori dalla bolla
    if ctx.enabled("fuori_bolla"):
        t, h = FUORI_BOLLA_POOL[day_num % len(FUORI_BOLLA_POOL)]
        card = mc.make_card(
            card_id=f"bolla_{ctx.today}",
            card_type="fuori_bolla",
            title=f"Fuori bolla: {t}",
            hook=h,
            source="fuori_bolla",
            body_md=h,
            score=7.0,
            topic="respiro",
            priority=70,
            intent_bucket="sfizio",
        )
        mc.upsert_card(ctx.conn, card)
        cards.append(card)

    # 2. Pillola di Lingue + `lang_sparring_pack` offline per phone_4b
    if ctx.enabled("lingue"):
        row = ctx.conn.execute(
            "SELECT title, hook FROM seen_items WHERE status IN ('kept_theory', 'kept_try') ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        seed_topic = row["title"] if row else "local AI workflow"
        seed_hook = row["hook"] if row else "Short focused sessions beat long unfinished plans."

        lang_pack = {
            "topic": seed_topic,
            "target_lang": "en",
            "duration_min": 5,
            "starter_prompt": f"Explain '{seed_topic}' in 3 simple English sentences.",
            "key_phrases": [
                "keep it simple and concrete",
                "break it down into a five-minute step",
                "decide whether to build it or drop it",
            ],
            "context_line": seed_hook[:180],
        }
        ctx.exports["lang_sparring_pack"] = lang_pack

        card = mc.make_card(
            card_id=f"lingue_{ctx.today}",
            card_type="lingue",
            title=f"Lingue (5 min): {seed_topic[:60]}",
            hook=lang_pack["starter_prompt"],
            source="lingue",
            body_md="\n".join(f"- {p}" for p in lang_pack["key_phrases"]),
            score=6.8,
            topic="lingue",
            priority=75,
            intent_bucket="sfizio",
            meta={"lang_sparring_pack": lang_pack},
        )
        mc.upsert_card(ctx.conn, card)
        cards.append(card)

    # 3. Idea su misura approfondita (con anti-ripetizione)
    if ctx.enabled("idea_su_misura"):
        cards.append(_build_idea_su_misura(ctx, day_num))

    # 4. Stop card di chiusura mazzo
    stop_card = mc.make_card(
        card_id=f"stop_{ctx.today}",
        card_type="stop_card",
        title="Fatto per oggi. Chiudi.",
        hook="Il mazzo è finito. Non cercare altro da scorrere: scegli la prima micro-mossa o stacca.",
        source="system",
        body_md="Fatto per oggi. Chiudi.",
        score=10.0,
        topic="stop",
        priority=999,
        intent_bucket="utile",
        actions={"right": {"label": "Chiudi"}, "left": {"label": "Chiudi"}},
    )
    ctx.exports["stop_card"] = stop_card
    ctx.conn.commit()
    return cards
