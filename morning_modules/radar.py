"""
Modulo isolato: Radar Informativi (`ai_hw`, `dev_build`) + Pool settimanale `news_items`.
Step 8:
- Zero pool di frasi generiche finte e zero dump inglesi troncati
- Fetch rapido (5s) della pagina originale se il feed RSS ha troppo poco testo
- Unico passaggio LLM (`mimo-v2.6:9b`, fallback `Qwen4-35B-A3B` se Ollama è spento)
- Formato fisso: `riassunto` (max 4-5 righe, mai nominare fonte/autore), `pro`, `contro`, `posso_farlo`
- Coda incrementale (`summary_status = 'pending' | 'ready' | 'insufficient'`)
"""

from __future__ import annotations

import html
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

import morning_core as mc
import morning_llm

_NOISE_TITLE_RE = re.compile(
    r"^(b\d{4,6}|v?\d+\.\d+\.\d+(-?(rc|alpha|beta|pre|dev)\d*)?|nightly|release\s+v?\d)",
    re.IGNORECASE,
)

INSUFFICIENT_MSG = "Contenuto nel feed troppo breve per un riassunto affidabile."


def clean_html_text(raw: str) -> str:
    """Rimuove completamente tag HTML, script, commenti, entità e spazi sporchi."""
    if not raw:
        return ""
    s = html.unescape(raw)
    s = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<!--.*?-->", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def trim_sentence_boundary(text: str, max_len: int = 4500) -> str:
    """Taglia sempre a fine frase (./!/?), mai a metà parola."""
    t = clean_html_text(text)
    if len(t) <= max_len:
        if t and t[-1] not in ".!?":
            return t + "."
        return t
    window = t[:max_len]
    last_end = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if last_end >= int(max_len * 0.4):
        return window[: last_end + 1].strip()
    cut = window.rsplit(" ", 1)[0].strip().rstrip(",;:")
    return (cut or window).rstrip(".!?") + "."


def _is_noisy_release(title: str, source: str) -> bool:
    if _NOISE_TITLE_RE.match(title.strip()):
        return True
    if "releases" in source.lower() and re.search(r"(bump|rc\d|pre-release|build fix)", title, re.IGNORECASE):
        return True
    return False


def _fetch_page_text(url: str, timeout: float = 3.0) -> str:
    """Fetch del testo leggibile dalla pagina originale con User-Agent realistico e redirect."""
    if not url or not url.startswith(("http://", "https://")):
        return ""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,it;q=0.8",
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "html" not in ctype and "text" not in ctype and "xml" not in ctype:
                return ""
            raw = resp.read(350_000).decode("utf-8", errors="ignore")
    except (urllib.error.URLError, TimeoutError, OSError):
        return ""

    # Prova contenitori semantici principali prima del fallback sul body completo
    body = ""
    for pat in (
        r"(?is)<article[^>]*>(.*?)</article>",
        r"(?is)<main[^>]*>(.*?)</main>",
        r"(?is)<div[^>]+class=[\"'][^\"']*post-content[^\"']*[\"'][^>]*>(.*?)</div>",
        r"(?is)<div[^>]+id=[\"']content[\"'][^>]*>(.*?)</div>",
    ):
        m = re.search(pat, raw)
        if m and len(clean_html_text(m.group(1))) >= 200:
            body = m.group(1)
            break
    if not body:
        m_body = re.search(r"(?is)<body[^>]*>(.*?)</body>", raw)
        body = m_body.group(1) if m_body else raw
    return trim_sentence_boundary(body, 4500)


def _fetch_feed_entries(url: str, source_name: str, limit: int = 12, timeout: float = 5.0, errors_out: list[str] | None = None) -> list[dict[str, str]]:
    req = urllib.request.Request(url, headers={"User-Agent": "MorningAI/2.0 (local)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            xml_bytes = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if errors_out is not None:
            errors_out.append(f"{source_name}: {type(exc).__name__}")
        return []

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        if errors_out is not None:
            errors_out.append(f"{source_name}: ParseError")
        return []

    entries: list[dict[str, str]] = []
    for item in root.findall(".//item")[:limit]:
        title = clean_html_text(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        desc = clean_html_text(item.findtext("description") or "")
        if title and link and not _is_noisy_release(title, source_name):
            entries.append({"title": title, "url": link, "summary": desc, "source": source_name})

    if not entries:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//a:entry", ns)[:limit]:
            title = clean_html_text(entry.findtext("a:title", default="", namespaces=ns) or "")
            link_el = entry.find("a:link", ns)
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            raw_sum = entry.findtext("a:summary", default="", namespaces=ns) or entry.findtext("a:content", default="", namespaces=ns) or ""
            summary = clean_html_text(raw_sum)
            if title and link and not _is_noisy_release(title, source_name):
                entries.append({"title": title, "url": link, "summary": summary, "source": source_name})
    return entries


def _score_entry(
    entry: dict[str, str],
    boost: list[str],
    mute: list[str],
    pref_boost: list[str],
    pref_mute: list[str],
) -> tuple[float, bool]:
    text = f"{entry['title']} {entry['summary']}".lower()
    for m in [*mute, *pref_mute]:
        if m.lower() in text:
            return 0.0, True
    score = 5.0
    for b in [*boost, *pref_boost]:
        if b.lower() in text:
            score += 1.2
    if "releases" in entry["source"].lower():
        score -= 1.0
    return min(max(round(score, 2), 1.0), 10.0), False


def _normalize_feasibility(label: str) -> str:
    low = (label or "").strip().lower()
    if low.startswith("s") or "si" in low:
        return "Sì"
    if "parz" in low:
        return "Parziale"
    if low.startswith("n"):
        return "No"
    return "Parziale"


def _extractive_summary_zero_llm(title: str, raw_text: str, tier: str = "full") -> dict[str, Any]:
    """
    Riassunto estrattivo pulito + Pro/Contro/Fattibilità euristici (Zero-LLM, zero frasi finte).
    Usa frequenza termini + posizione frase e taglia sempre a fine frase.
    """
    is_brief = str(tier or "full").lower() == "brief"
    cleaned = clean_html_text(raw_text)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if 35 <= len(s.strip()) <= 360]
    if not sents:
        sents = [trim_sentence_boundary(cleaned, 480 if is_brief else 650)]

    # Calcola densità informativa per frequenza termini (esclude stopword comuni EN/IT)
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "have", "has", "not", "but", "you", "can", "will", "more", "into",
        "della", "delle", "degli", "nella", "nelle", "sono", "come", "anche", "per", "con", "che", "una", "uno", "gli", "del", "sul", "sulla",
    }
    tf: dict[str, int] = {}
    for s in sents:
        for w in re.findall(r"[a-zA-Z0-9àèéìòù_-]{3,}", s.lower()):
            if w not in stop:
                tf[w] = tf.get(w, 0) + 1

    scored: list[tuple[float, int, str]] = []
    for idx, s in enumerate(sents):
        words = [w for w in re.findall(r"[a-zA-Z0-9àèéìòù_-]{3,}", s.lower()) if w not in stop]
        if not words:
            continue
        score = sum(tf.get(w, 0) for w in words) / max(len(words), 1)
        if idx == 0:
            score *= 1.35
        elif idx < 3:
            score *= 1.15
        scored.append((score, idx, s))

    k = 3 if is_brief else 4
    picked = sorted(sorted(scored, key=lambda x: x[0], reverse=True)[:k], key=lambda x: x[1])
    summary = " ".join(x[2] for x in picked) if picked else sents[0]
    summary = trim_sentence_boundary(summary, 480 if is_brief else 680)

    import algo_engine as _ae
    ev = _ae.evaluate_algo_news_meta(title, cleaned)
    pros = list(ev.get("pros") or [])
    cons = list(ev.get("cons") or [])
    feas_label = str(ev.get("feasibility_label") or "")
    feas_note = str(ev.get("feasibility_note") or "")

    return {
        "summary_status": "ready",
        "summary_tier": "brief" if is_brief else "full",
        "summary_mode": "algo",
        "title_it": clean_html_text(title),
        "riassunto": summary,
        "pro": "" if is_brief else (pros[0] if pros else ""),
        "contro": "" if is_brief else (cons[0] if cons else ""),
        "feasibility_label": feas_label,
        "feasibility_note": feas_note,
        "is_actionable": bool(ev.get("is_actionable")),
        "full_source_text": trim_sentence_boundary(cleaned, 2800 if is_brief else 4500),
    }


_PLACEHOLDER_PATTERNS = (
    "punto di forza breve",
    "limite o rischio breve",
    "1 frase breve",
    "frase breve",
    "inserisci qui",
    "sì|forse|no",
    "si|forse|no",
    "sì|parziale|no",
    "si|parziale|no",
    "1 riga concreta",
    "1 riga onesta",
    "titolo chiaro in italiano",
    "sintesi chiara in",
)
_EXACT_PLACEHOLDERS = {"", "n/a", "na", "none", "null", "nil", "-", "—", "tbd"}


def _clean_analysis_text(val: Any) -> str:
    s = clean_html_text(str(val or "")).strip()
    low = s.lower()
    if low in _EXACT_PLACEHOLDERS:
        return ""
    if any(p in low for p in _PLACEHOLDER_PATTERNS):
        return ""
    return s


def _clean_analysis_list(val: Any) -> list[str]:
    items = val if isinstance(val, list) else ([val] if val not in (None, "") else [])
    out: list[str] = []
    for x in items:
        c = _clean_analysis_text(x)
        if c and c not in out:
            out.append(c)
    return out


def sanitize_news_analysis(obj: dict[str, Any]) -> dict[str, Any]:
    """
    Pulisce eventuali segnaposto letterali copiati dall'LLM in pro, contro,
    feasible e feasible_reason. Restituisce:
      pro: list[str], contro: list[str], feasible: "SÌ"|"FORSE"|"NO"|None, feasible_reason: str
    """
    if not isinstance(obj, dict):
        return {"pro": [], "contro": [], "feasible": None, "feasible_reason": ""}
    pros = _clean_analysis_list(obj.get("pro") if "pro" in obj else obj.get("summary_pro"))
    cons = _clean_analysis_list(obj.get("contro") if "contro" in obj else obj.get("summary_con"))
    raw_f = obj.get("feasible") if "feasible" in obj else (obj.get("feasibility_label") if "feasibility_label" in obj else obj.get("posso_farlo_label"))
    f_low = str(raw_f or "").strip().lower()
    if f_low in ("sì", "si", "yes"):
        feas: str | None = "SÌ"
    elif f_low in ("forse", "parziale", "maybe", "partial"):
        feas = "FORSE"
    elif f_low in ("no",):
        feas = "NO"
    else:
        feas = None
    raw_reason = obj.get("feasible_reason") if "feasible_reason" in obj else (obj.get("feasibility_note") if "feasibility_note" in obj else obj.get("posso_farlo_note"))
    reason = _clean_analysis_text(raw_reason) if feas is not None else ""
    return {
        "pro": pros,
        "contro": cons,
        "feasible": feas,
        "feasible_reason": reason,
    }


def _summarize_news_llm(ctx, entry: dict[str, str], llm_profile: str | None, tier: str = "full") -> dict[str, Any]:
    """
    Unico passaggio LLM per riassunto strutturato:
    - tier='full': max 5 righe + Pro/Contro + Posso farlo?
    - tier='brief': max 3-4 righe + solo Posso farlo? (pro/contro vuoti)
    In modalità Zero-LLM / server spento usa riassunto estrattivo pulito + euristiche.
    """
    is_brief = str(tier or "full").lower() == "brief"
    raw_text = clean_html_text(entry.get("summary", ""))
    if len(raw_text) < 220 and not ctx.dry_run:
        fetched = _fetch_page_text(entry.get("url", ""), timeout=3.0)
        if len(fetched) > len(raw_text):
            raw_text = fetched

    if len(raw_text) < 120:
        return {
            "summary_status": "insufficient",
            "summary_tier": "brief" if is_brief else "full",
            "title_it": clean_html_text(entry["title"]),
            "riassunto": INSUFFICIENT_MSG,
            "pro": "",
            "contro": "",
            "feasibility_label": "",
            "feasibility_note": "",
            "full_source_text": raw_text,
        }

    input_text = trim_sentence_boundary(raw_text, 2800 if is_brief else 4500)
    if not llm_profile or ctx.dry_run:
        if ctx.dry_run:
            return {
                "summary_status": "pending",
                "summary_tier": "brief" if is_brief else "full",
                "title_it": clean_html_text(entry["title"]),
                "riassunto": "",
                "pro": "",
                "contro": "",
                "feasibility_label": "",
                "feasibility_note": "",
                "full_source_text": input_text,
            }
        return _extractive_summary_zero_llm(entry["title"], input_text, tier=tier)

    if is_brief:
        system_prompt = (
            "Riassumi in italiano naturale e diretto (mantieni in inglese solo nomi propri, librerie e sigle tecniche). "
            "VIETATO nominare chi ha pubblicato la notizia, l'autore o il blog. Vai dritto al contenuto. "
            "Setup utente: Windows, Ryzen 5 5600, 32GB RAM, Intel Arc B570 10GB VRAM, Python, SQLite, Godot 2D. "
            "Rispondi SOLO con un oggetto JSON valido con questi campi (compila posso_farlo_label solo se la notizia è uno strumento/libreria/script provabile; "
            "se è puramente informativa lascia null e stringa vuota):\n"
            "{\"title_it\": \"\", \"riassunto\": \"\", \"posso_farlo_label\": null, \"posso_farlo_note\": \"\"}\n"
            "Valori ammessi per posso_farlo_label: \"SÌ\", \"FORSE\", \"NO\" oppure null."
        )
    else:
        system_prompt = (
            "Riassumi in italiano naturale e diretto (mantieni in inglese solo nomi propri, librerie e sigle tecniche come SQLite, DuckDB, Vulkan, Python, Godot). "
            "VIETATO nominare chi ha pubblicato la notizia, l'autore, il nome del blog o usare formule come 'In questo articolo'. Vai dritto al contenuto. "
            "Setup utente: Windows, Ryzen 5 5600, 32GB RAM, Intel Arc B570 10GB VRAM, Python, SQLite, Godot 2D. "
            "Rispondi SOLO con un oggetto JSON valido (pro/contro sono array di stringhe; posso_farlo_label è \"SÌ\", \"FORSE\", \"NO\" oppure null). "
            "Compila pro, contro e posso_farlo solo se presenti davvero nel testo dell'articolo; se assenti o se la notizia è puramente informativa lascia vuoto:\n"
            "{\"title_it\": \"\", \"riassunto\": \"\", \"pro\": [], \"contro\": [], \"posso_farlo_label\": null, \"posso_farlo_note\": \"\"}"
        )

    mem_block = mc.get_user_memory_prompt_block(ctx.conn)
    fb_block = mc.get_news_feedback_prompt_block(ctx.conn, engine_used="pc_local")
    parts = [system_prompt]
    if mem_block:
        parts.append(mem_block)
    if fb_block:
        parts.append(fb_block)
    full_system = "\n\n".join(parts)
    llm_out = ctx.llm.chat(
        profile=llm_profile,
        system=full_system,
        prompt=f"Titolo originale: {entry['title']}\n\nTesto:\n{input_text}",
        task="news_summary_brief" if is_brief else "news_summary_v8",
        max_tokens=(380 if is_brief else 650) if llm_profile == "fast" else (700 if is_brief else 1400),
    )
    parsed = morning_llm.extract_json_object(llm_out or "")
    if isinstance(parsed, dict) and parsed.get("riassunto"):
        riass = trim_sentence_boundary(str(parsed["riassunto"]), 480 if is_brief else 680)
        return {
            "summary_status": "ready",
            "summary_tier": "brief" if is_brief else "full",
            "title_it": clean_html_text(str(parsed.get("title_it") or entry["title"])),
            "riassunto": riass,
            "pro": "" if is_brief else clean_html_text(str(parsed.get("pro") or "")),
            "contro": "" if is_brief else clean_html_text(str(parsed.get("contro") or "")),
            "feasibility_label": _normalize_feasibility(str(parsed.get("posso_farlo_label") or "")),
            "feasibility_note": clean_html_text(str(parsed.get("posso_farlo_note") or "")),
            "full_source_text": input_text,
        }

    return {
        "summary_status": "pending",
        "summary_tier": "brief" if is_brief else "full",
        "title_it": clean_html_text(entry["title"]),
        "riassunto": "",
        "pro": "",
        "contro": "",
        "feasibility_label": "",
        "feasibility_note": "",
        "full_source_text": input_text,
    }


def _purge_noisy_or_legacy_news(conn) -> int:
    rows = conn.execute("SELECT id, title, source, summary_it FROM news_items WHERE status != 'saved'").fetchall()
    removed = 0
    for r in rows:
        if "Notizia pubblicata da" in (r["summary_it"] or "") or _is_noisy_release(r["title"], r["source"]):
            conn.execute("DELETE FROM news_items WHERE id=?", (r["id"],))
            removed += 1
    if removed:
        conn.commit()
    return removed


def drain_pending_news(
    cfg: dict[str, Any],
    conn,
    llm,
    *,
    include_insufficient: bool = True,
    max_items: int = 50,
    log_fn=None,
) -> dict[str, int]:
    """
    Worker sequenziale che drena tutte le notizie `pending` (e opzionalmente ritenta
    le `insufficient` con il nuovo fetch pagina) senza bloccare il server HTTP.
    """
    wid = mc.current_week_id()
    f_url = cfg["models"]["fast"].get("base_url", "http://127.0.0.1:11434").rstrip("/")
    llm_profile: str | None = None
    if morning_llm._is_url_alive(f"{f_url}/api/tags", timeout=1.5):
        llm_profile = "fast"
    else:
        ok_deep, _, _ = mc.can_run_model(cfg, "deep")
        if ok_deep:
            llm_profile = "deep"

    if not llm_profile:
        if log_fn:
            log_fn("ABORT drain_pending_news: nessun modello disponibile (Ollama spento e RAM insufficiente per deep)")
        return {"processed": 0, "ready": 0, "insufficient": 0, "still_pending": 0}

    statuses = ("pending", "insufficient") if include_insufficient else ("pending",)
    placeholders = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"""
        SELECT id, url, title, source, summary_it
        FROM news_items
        WHERE week_id=? AND (summary_status IN ({placeholders}) OR summary_pro = '')
        ORDER BY score DESC, created_at DESC
        LIMIT ?
        """,
        (wid, *statuses, int(max_items)),
    ).fetchall()

    class _MiniCtx:
        dry_run = False
        def __init__(self, c, l, db_conn):
            self.cfg = c
            self.llm = l
            self.conn = db_conn

    mctx = _MiniCtx(cfg, llm, conn)
    stats = {"processed": 0, "ready": 0, "insufficient": 0, "still_pending": 0}
    if log_fn:
        log_fn(f"START drain_pending_news profile={llm_profile} queue={len(rows)}")

    for r in rows:
        entry = {"url": r["url"], "title": r["title"], "source": r["source"], "summary": ""}
        enriched = _summarize_news_llm(mctx, entry, llm_profile=llm_profile)
        st = enriched["summary_status"]
        item_st = "unread" if st in {"ready", "insufficient"} else "pending_summary"
        conn.execute(
            """
            UPDATE news_items
            SET title=?, summary_it=?, summary_pro=?, summary_con=?,
                feasibility_label=?, feasibility_note=?, summary_status=?,
                status=CASE WHEN status IN ('saved','discarded','seen') THEN status ELSE ? END
            WHERE id=?
            """,
            (
                enriched["title_it"],
                enriched["riassunto"],
                enriched["pro"],
                enriched["contro"],
                enriched["feasibility_label"],
                enriched["feasibility_note"],
                st,
                item_st,
                r["id"],
            ),
        )
        conn.commit()
        stats["processed"] += 1
        if st == "ready":
            stats["ready"] += 1
        elif st == "insufficient":
            stats["insufficient"] += 1
        else:
            stats["still_pending"] += 1
        if log_fn:
            log_fn(f"ITEM {stats['processed']}/{len(rows)} id={r['id']} status={st} title={enriched['title_it'][:50]}")

    if log_fn:
        log_fn(f"DONE drain_pending_news {stats}")
    return stats


def run(ctx) -> list[dict[str, Any]]:
    week_id = mc.current_week_id()
    removed_old = mc.reset_old_week_news(ctx.conn, week_id)
    _purge_noisy_or_legacy_news(ctx.conn)
    if removed_old:
        ctx.exports["news_week_reset_removed"] = removed_old

    if ctx.no_news_day:
        ctx.exports["radar_status"] = "skipped_no_news_day"
        return []

    disabled_feeds = {f.lower() for f in (ctx.prefs.get("disabled_feeds") or [])}
    min_score = float(ctx.prefs.get("min_score", ctx.cfg.get("runtime", {}).get("min_score_default", 6.0)))
    max_cards_per_topic = int(ctx.cfg.get("runtime", {}).get("max_per_topic", 3))
    pref_boost = list(ctx.prefs.get("boost_topics") or [])
    pref_mute = list(ctx.prefs.get("mute_topics") or [])

    nb_cfg = ctx.cfg.get("news_budget") or {}
    full_per_source = max(0, min(30, int(nb_cfg.get("full_per_source", 10))))
    brief_per_source = max(0, min(50, int(nb_cfg.get("brief_per_source", 15))))
    per_source_limit = full_per_source + brief_per_source

    cards: list[dict[str, Any]] = []
    borderline_rejects: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    pool_selected: list[dict[str, Any]] = []
    progress_cb = getattr(ctx, "progress_cb", None)
    algo_only = bool(getattr(ctx, "algo_only", False))
    feed_errors: list[str] = []

    active_feeds: list[tuple[str, str, dict[str, Any], list[str], list[str]]] = []
    for radar_key, mod_key, card_type in (
        ("ai_hw", "radar_ai_hw", "radar_ai_hw"),
        ("dev_build", "radar_dev_build", "radar_dev_build"),
    ):
        if not ctx.enabled(mod_key):
            continue
        feed_group = (ctx.cfg.get("feeds") or {}).get(radar_key, {})
        filters = (ctx.cfg.get("filters") or {}).get(radar_key, {})
        boost = list(filters.get("boost") or [])
        mute = list(filters.get("mute") or [])
        if ctx.dry_run:
            ctx.exports.setdefault("radar_dry_run_feeds", {})[radar_key] = len(feed_group.get("rss", []))
            continue
        for f in feed_group.get("rss", []):
            if not f.get("enabled", True) or f.get("name", "").lower() in disabled_feeds:
                continue
            active_feeds.append((radar_key, card_type, f, boost, mute))

    feeds_total = len(active_feeds)
    feeds_done = 0
    if progress_cb:
        progress_cb(
            phase="starting",
            progress_pct=0,
            feeds_total=feeds_total,
            feeds_done=0,
            current_source="",
            fetched_count=0,
            inserted_count=0,
            skipped_count=0,
            last_message=f"Avvio scansione di {feeds_total} feed…" if feeds_total else "Nessun feed attivo",
        )

    def _process_and_save_item(c: dict[str, Any], use_prof: str | None) -> tuple[str, bool, bool]:
        """Elabora e salva subito un singolo articolo. Ritorna (sum_status, is_new, used_llm)."""
        nid = mc.stable_item_id("news", c["url"])
        existing = ctx.conn.execute(
            """
            SELECT title, summary_it, summary_pro, summary_con,
                   feasibility_label, feasibility_note, summary_status, status
            FROM news_items WHERE id=?
            """,
            (nid,),
        ).fetchone()
        is_new = existing is None
        tier = str(c.get("summary_tier") or "full")
        raw_for_algo = clean_html_text(c.get("summary", ""))
        algo_res = _extractive_summary_zero_llm(c["title"], raw_for_algo or c["title"], tier=tier) if len(raw_for_algo) >= 120 else {
            "summary_status": "insufficient",
            "summary_tier": tier,
            "summary_mode": "algo",
            "title_it": clean_html_text(c["title"]),
            "riassunto": INSUFFICIENT_MSG,
            "pro": "",
            "contro": "",
            "feasibility_label": "",
            "feasibility_note": "",
            "full_source_text": raw_for_algo,
        }
        used_llm = False
        if existing and existing["summary_status"] == "ready" and existing["summary_it"] and (tier == "brief" or existing["summary_pro"]):
            enriched = {
                "summary_status": "ready",
                "summary_tier": tier,
                "summary_mode": "llm" if existing["summary_pro"] else "algo",
                "title_it": existing["title"],
                "riassunto": existing["summary_it"],
                "pro": "" if tier == "brief" else existing["summary_pro"],
                "contro": "" if tier == "brief" else existing["summary_con"],
                "feasibility_label": existing["feasibility_label"],
                "feasibility_note": existing["feasibility_note"],
                "full_source_text": trim_sentence_boundary(c.get("summary", ""), 2800 if tier == "brief" else 4500),
            }
        else:
            enriched = _summarize_news_llm(ctx, c, llm_profile=use_prof, tier=tier)
            if use_prof and enriched["summary_status"] == "ready" and enriched.get("summary_mode") != "algo":
                enriched["summary_mode"] = "llm"
                used_llm = True
            elif enriched.get("summary_mode") == "algo":
                algo_res = enriched

        sum_status = enriched["summary_status"]
        sum_mode = str(enriched.get("summary_mode") or ("llm" if use_prof else "algo"))
        item_status = "unread" if sum_status in {"ready", "insufficient"} else "pending_summary"
        ctx.conn.execute(
            """
            INSERT INTO news_items(
                id, week_id, url, title, summary_it, source, group_tag,
                score, status, today_slot, esempio_pratico, dove_applicarlo,
                summary_pro, summary_con, feasibility_label, feasibility_note,
                summary_status, summary_tier, summary_algo, pro_algo, contro_algo, feasible_algo, summary_mode, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'none', '', '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                summary_it=CASE WHEN excluded.summary_it != '' THEN excluded.summary_it ELSE news_items.summary_it END,
                summary_pro=CASE WHEN excluded.summary_tier='brief' THEN '' WHEN excluded.summary_pro != '' THEN excluded.summary_pro ELSE news_items.summary_pro END,
                summary_con=CASE WHEN excluded.summary_tier='brief' THEN '' WHEN excluded.summary_con != '' THEN excluded.summary_con ELSE news_items.summary_con END,
                feasibility_label=CASE WHEN excluded.feasibility_label != '' THEN excluded.feasibility_label ELSE news_items.feasibility_label END,
                feasibility_note=CASE WHEN excluded.feasibility_note != '' THEN excluded.feasibility_note ELSE news_items.feasibility_note END,
                summary_status=excluded.summary_status,
                summary_tier=excluded.summary_tier,
                summary_algo=CASE WHEN excluded.summary_algo != '' THEN excluded.summary_algo ELSE news_items.summary_algo END,
                pro_algo=CASE WHEN excluded.pro_algo != '' THEN excluded.pro_algo ELSE news_items.pro_algo END,
                contro_algo=CASE WHEN excluded.contro_algo != '' THEN excluded.contro_algo ELSE news_items.contro_algo END,
                feasible_algo=CASE WHEN excluded.feasible_algo != '' THEN excluded.feasible_algo ELSE news_items.feasible_algo END,
                summary_mode=excluded.summary_mode,
                status=CASE
                    WHEN news_items.status IN ('saved', 'discarded', 'seen') THEN news_items.status
                    ELSE excluded.status
                END,
                score=excluded.score
            """,
            (
                nid, week_id, c["url"], enriched["title_it"], enriched["riassunto"],
                c["source"], c["topic"], c["score"], item_status,
                enriched["pro"], enriched["contro"], enriched["feasibility_label"], enriched["feasibility_note"],
                sum_status, tier, algo_res["riassunto"], algo_res["pro"], algo_res["contro"],
                algo_res["feasibility_label"], sum_mode, mc.utc_now_iso(),
            ),
        )
        ctx.conn.commit()
        cnt = topic_card_counts.get(c["topic"], 0)
        if sum_status == "ready" and c["score"] >= min_score and cnt < max_cards_per_topic:
            topic_card_counts[c["topic"]] = cnt + 1
            card = mc.make_card(
                card_id=nid, card_type=c["card_type"], title=enriched["title_it"],
                hook=enriched["riassunto"], source=c["source"], url=c["url"],
                body_md="", score=c["score"], topic=c["topic"],
                tags=[c["topic"], c["source"].lower().replace(" ", "-")],
                priority=40, intent_bucket="utile",
                meta={
                    "original_title": c["title"], "pro": enriched["pro"],
                    "contro": enriched["contro"], "feasibility_label": enriched["feasibility_label"],
                    "feasibility_note": enriched["feasibility_note"],
                    "full_source_text": enriched["full_source_text"],
                },
            )
            mc.upsert_card(ctx.conn, card)
            cards.append(card)
        return sum_status, is_new, used_llm

    llm_calls_done = 0
    topic_card_counts: dict[str, int] = {}
    inserted_new = 0
    skipped_existing = 0

    if algo_only:
        # Pipeline unificata per singolo feed: scarica -> elabora -> salva subito
        for i, (radar_key, card_type, f, boost, mute) in enumerate(active_feeds):
            fname = str(f.get("name") or f.get("url") or "feed")
            pct_start = round((i / max(1, feeds_total)) * 100)
            if progress_cb:
                progress_cb(
                    phase="fetching",
                    progress_pct=min(99, pct_start),
                    feeds_total=feeds_total,
                    feeds_done=i,
                    current_source=fname,
                    fetched_count=len(pool_selected),
                    inserted_count=inserted_new,
                    skipped_count=skipped_existing,
                    last_message=f"Feed {i}/{feeds_total} ({fname}): scarico…",
                )
            src_items: list[dict[str, Any]] = []
            feed_errs_local: list[str] = []
            for entry in _fetch_feed_entries(f["url"], fname, limit=max(1, per_source_limit), timeout=5.0, errors_out=feed_errs_local):
                norm_url = entry["url"].strip().lower().rstrip("/")
                if norm_url in seen_urls:
                    continue
                seen_urls.add(norm_url)
                score, muted = _score_entry(entry, boost, mute, pref_boost, pref_mute)
                if muted:
                    continue
                item = {**entry, "score": score, "topic": radar_key, "card_type": card_type}
                src_items.append(item)
                if (min_score - 1.5) <= score < min_score:
                    borderline_rejects.append(item)
            if feed_errs_local:
                feed_errors.extend(feed_errs_local)

            src_items.sort(key=lambda x: x["score"], reverse=True)
            chosen = src_items[:per_source_limit]
            for idx, it in enumerate(chosen):
                it["summary_tier"] = "full" if idx < full_per_source else "brief"
                pool_selected.append(it)

            if chosen and progress_cb:
                progress_cb(
                    phase="processing",
                    progress_pct=min(99, pct_start),
                    feeds_total=feeds_total,
                    feeds_done=i,
                    current_source=fname,
                    fetched_count=len(pool_selected),
                    inserted_count=inserted_new,
                    skipped_count=skipped_existing,
                    errors=feed_errors[:12],
                    last_message=f"Feed {i}/{feeds_total} ({fname}): elaboro {len(chosen)} articoli…",
                )

            for it in chosen:
                _st, is_new, _u = _process_and_save_item(it, use_prof=None)
                if is_new:
                    inserted_new += 1
                else:
                    skipped_existing += 1
                if progress_cb:
                    progress_cb(
                        phase="processing",
                        fetched_count=len(pool_selected),
                        inserted_count=inserted_new,
                        skipped_count=skipped_existing,
                        current_source=fname,
                        last_message=f"Feed {i}/{feeds_total} ({fname}) · +{inserted_new} nuove",
                    )

            feeds_done = i + 1
            pct_done = min(99, round((feeds_done / max(1, feeds_total)) * 100))
            if progress_cb:
                progress_cb(
                    phase="fetching" if feeds_done < feeds_total else "finishing",
                    progress_pct=pct_done,
                    feeds_total=feeds_total,
                    feeds_done=feeds_done,
                    current_source=fname,
                    fetched_count=len(pool_selected),
                    inserted_count=inserted_new,
                    skipped_count=skipped_existing,
                    errors=feed_errors[:12],
                    last_message=f"Feed {feeds_done}/{feeds_total} ({fname}) · +{inserted_new} nuove",
                )
    else:
        for i, (radar_key, card_type, f, boost, mute) in enumerate(active_feeds):
            fname = str(f.get("name") or f.get("url") or "feed")
            src_items = []
            feed_errs_local = []
            for entry in _fetch_feed_entries(f["url"], fname, limit=max(1, per_source_limit), timeout=5.0, errors_out=feed_errs_local):
                norm_url = entry["url"].strip().lower().rstrip("/")
                if norm_url in seen_urls:
                    continue
                seen_urls.add(norm_url)
                score, muted = _score_entry(entry, boost, mute, pref_boost, pref_mute)
                if muted:
                    continue
                item = {**entry, "score": score, "topic": radar_key, "card_type": card_type}
                src_items.append(item)
                if (min_score - 1.5) <= score < min_score:
                    borderline_rejects.append(item)
            if feed_errs_local:
                feed_errors.extend(feed_errs_local)
            src_items.sort(key=lambda x: x["score"], reverse=True)
            for idx, it in enumerate(src_items[:per_source_limit]):
                it["summary_tier"] = "full" if idx < full_per_source else "brief"
                pool_selected.append(it)
            feeds_done = i + 1

        pool_selected.sort(key=lambda x: (0 if x.get("summary_tier") == "full" else 1, -x["score"]))

        llm_profile: str | None = None
        max_new_llm_per_run = 0
        if not ctx.dry_run:
            f_url = ctx.cfg["models"]["fast"].get("base_url", "http://127.0.0.1:11434").rstrip("/")
            if morning_llm._is_url_alive(f"{f_url}/api/tags", timeout=1.5):
                llm_profile = "fast"
                max_new_llm_per_run = 36
            else:
                ok_deep, _, _ = mc.can_run_model(ctx.cfg, "deep")
                if ok_deep:
                    llm_profile = "deep"
                    max_new_llm_per_run = 12

        for c in pool_selected:
            use_prof = llm_profile if llm_calls_done < max_new_llm_per_run else None
            _st, is_new, used_llm = _process_and_save_item(c, use_prof=use_prof)
            if used_llm:
                llm_calls_done += 1
            if is_new:
                inserted_new += 1
            else:
                skipped_existing += 1

    llm_profile = locals().get("llm_profile", None)
    if borderline_rejects:
        ctx.exports["borderline_rejects"] = borderline_rejects[:4]

    ready_cnt = ctx.conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND summary_status='ready'", (week_id,)).fetchone()["c"]
    pend_cnt = ctx.conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND summary_status='pending'", (week_id,)).fetchone()["c"]
    ctx.exports["news_pool_count"] = int(ready_cnt)
    ctx.exports["news_pending_count"] = int(pend_cnt)
    ctx.exports["news_fetched_count"] = len(pool_selected)
    ctx.exports["news_inserted_count"] = inserted_new
    ctx.exports["news_skipped_count"] = skipped_existing
    ctx.exports["news_feed_errors"] = feed_errors[:12]
    ctx.exports["news_week_id"] = week_id
    ctx.exports["news_llm_profile_used"] = llm_profile or "none"

    ctx.conn.commit()
    return cards
