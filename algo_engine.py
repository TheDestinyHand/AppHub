"""
AppHub / MorningAI — Motore Algoritmico Core (`algo_engine.py`).
100% Python 3 stdlib, zero dipendenze esterne, veloce e completamente offline-safe.

Contiene:
- `compute_policy` (`algo_only` | `hybrid_auto` | `prefer_llm`)
- NLP leggero IT/EN: tokenizer, `tfidf_vectors`, `cosine_sim`, `bm25_score`
- Deduplica & clustering: `jaccard_similarity`, `cluster_similar_items`
- Riassunto estrattivo: `extractive_summary` (scarta boilerplate cookie/newsletter)
- Diversità & esplorazione: `mmr_rerank`, `ucb_exploration_bonus`
- Classificatore incrementale SQLite: `NaiveBayesTextClassifier` (`nb_model_stats`)
- Utility statistiche: `pearson_corr`, `iqr_anomalies`, `ema_forecast`, `sm2_next_review`
"""

from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from collections import Counter
from typing import Any, Callable

VALID_COMPUTE_MODES = ("algo_only", "hybrid_auto", "prefer_llm")

_STOPWORDS = {
    # IT
    "il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "di", "del", "dello", "della",
    "dei", "degli", "delle", "a", "al", "allo", "alla", "ai", "agli", "alle", "da", "dal",
    "dallo", "dalla", "in", "nel", "nello", "nella", "su", "sul", "sulla", "con", "per",
    "tra", "fra", "e", "ed", "o", "od", "ma", "che", "chi", "cui", "non", "si", "se", "come",
    "piu", "più", "anche", "sono", "era", "sei", "siamo", "essere", "avere", "ho", "hai", "ha",
    "questo", "questa", "questi", "queste", "quello", "quella", "tutto", "tutti", "molto",
    # EN
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by",
    "from", "as", "is", "are", "was", "were", "be", "been", "being", "it", "this", "that",
    "these", "those", "not", "can", "will", "just", "more", "about", "into", "over", "after",
}

_BOILERPLATE_RE = re.compile(
    r"(iscriviti\s+alla\s+newsletter|accetta\s+i?\s*cookie|privacy\s+policy|"
    r"subscribe\s+to\s+our\s+newsletter|all\s+rights\s+reserved|tutti\s+i\s+diritti\s+riservati|"
    r"seguici\s+su|condividi\s+questo\s+articolo|clicca\s+qui|read\s+more\s+at|"
    r"terms\s+of\s+service|cookie\s+settings|manage\s+preferences|"
    r"back\s+to\s+articles|back\s+to\s+blog|skip\s+to\s+content|\bhidden\b|"
    r"\bcookie\b|\bnewsletter\b|\bsubscribe\b|read\s+more|share\s+this)",
    re.IGNORECASE,
)

_LEAD_PREFIX_RE = re.compile(
    r"^\s*(?:riassunto|prima\s+di\s+cominciare|summary|traduzione|ecco\s+la\s+traduzione)\s*:\s*",
    re.IGNORECASE,
)

_IT_STOPWORDS = {"di", "del", "della", "delle", "degli", "che", "per", "con", "una", "uno", "gli", "nel", "nella", "sono", "alla", "anche", "come", "questo", "questa", "stato", "stata", "dalla", "dallo", "sulla", "sullo"}
_EN_STOPWORDS = {"the", "and", "for", "with", "that", "this", "from", "are", "was", "have", "has", "will", "about", "into", "more", "which", "their", "they", "what", "when", "where"}


def jaccard_similarity(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9àèéìòù]{2,}", str(a or "").lower()))
    tb = set(re.findall(r"[a-z0-9àèéìòù]{2,}", str(b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def looks_italian(text: str) -> bool:
    toks = re.findall(r"[a-zàèéìòù]{2,}", str(text or "").lower())
    if len(toks) < 6:
        return False
    it_hits = sum(1 for t in toks if t in _IT_STOPWORDS)
    en_hits = sum(1 for t in toks if t in _EN_STOPWORDS)
    return it_hits >= max(2, en_hits + 1)

NB_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS nb_model_stats (
    model_name TEXT NOT NULL,
    label TEXT NOT NULL,
    token TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (model_name, label, token)
);
CREATE TABLE IF NOT EXISTS nb_label_counts (
    model_name TEXT NOT NULL,
    label TEXT NOT NULL,
    doc_count INTEGER NOT NULL DEFAULT 0,
    token_total INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (model_name, label)
);
"""


# ---------------------------------------------------------------------------
# Politica di calcolo unificata
# ---------------------------------------------------------------------------

def get_compute_policy(cfg: dict[str, Any] | None) -> dict[str, Any]:
    raw = (cfg or {}).get("compute_policy") if isinstance(cfg, dict) else {}
    if not isinstance(raw, dict):
        raw = {}
    default_mode = str(raw.get("default_mode") or "hybrid_auto").strip().lower()
    if default_mode not in VALID_COMPUTE_MODES:
        default_mode = "hybrid_auto"
    tasks_raw = raw.get("tasks") if isinstance(raw.get("tasks"), dict) else {}
    tasks = {}
    for t in ("news_summary", "triage", "rerank", "feasibility"):
        v = str(tasks_raw.get(t) or default_mode).strip().lower()
        tasks[t] = v if v in VALID_COMPUTE_MODES else default_mode
    return {"default_mode": default_mode, "tasks": tasks}


def resolve_mode(cfg: dict[str, Any] | None, task: str = "", override: str = "") -> str:
    ov = str(override or "").strip().lower()
    if ov in VALID_COMPUTE_MODES:
        return ov
    pol = get_compute_policy(cfg)
    if task and task in pol["tasks"]:
        return pol["tasks"][task]
    return pol["default_mode"]


# ---------------------------------------------------------------------------
# NLP leggero IT/EN
# ---------------------------------------------------------------------------

def _strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


def tokenize(text: str, *, remove_stopwords: bool = True, min_len: int = 2) -> list[str]:
    clean = _strip_accents(str(text or "").lower())
    raw_toks = re.findall(r"[a-z0-9]{%d,}" % max(1, int(min_len)), clean)
    if not remove_stopwords:
        return raw_toks
    return [t for t in raw_toks if t not in _STOPWORDS]


def tfidf_vectors(docs: list[str]) -> tuple[list[dict[str, float]], dict[str, float]]:
    if not docs:
        return [], {}
    toks_per_doc = [tokenize(d) for d in docs]
    n_docs = len(docs)
    df: Counter[str] = Counter()
    for toks in toks_per_doc:
        for t in set(toks):
            df[t] += 1
    idf = {t: math.log((n_docs + 1.0) / (c + 1.0)) + 1.0 for t, c in df.items()}
    vecs: list[dict[str, float]] = []
    for toks in toks_per_doc:
        if not toks:
            vecs.append({})
            continue
        tf = Counter(toks)
        total = float(len(toks))
        v = {t: (c / total) * idf.get(t, 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(val * val for val in v.values())) or 1.0
        vecs.append({t: val / norm for t, val in v.items()})
    return vecs, idf


def cosine_sim(v1: dict[str, float], v2: dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    return round(sum(val * v2.get(k, 0.0) for k, val in v1.items()), 6)


def bm25_score(query_tokens: list[str], doc_tokens: list[str], avgdl: float = 40.0, k1: float = 1.5, b: float = 0.75) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    dl = float(len(doc_tokens))
    tf = Counter(doc_tokens)
    score = 0.0
    denom_base = k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
    for qt in set(query_tokens):
        f = tf.get(qt, 0)
        if f > 0:
            score += (f * (k1 + 1.0)) / (f + denom_base)
    return round(score, 4)


# ---------------------------------------------------------------------------
# Deduplica & Clustering notizie
# ---------------------------------------------------------------------------

def jaccard_similarity(text_a: str, text_b: str, *, use_trigrams: bool = False) -> float:
    if use_trigrams:
        na = _strip_accents(str(text_a or "").lower())
        nb = _strip_accents(str(text_b or "").lower())
        sa = {na[i : i + 3] for i in range(max(0, len(na) - 2))}
        sb = {nb[i : i + 3] for i in range(max(0, len(nb) - 2))}
    else:
        sa = set(tokenize(text_a))
        sb = set(tokenize(text_b))
    if not sa or not sb:
        return 0.0
    return round(len(sa & sb) / float(len(sa | sb)), 4)


def cluster_similar_items(items: list[dict[str, Any]], threshold: float = 0.42) -> list[dict[str, Any]]:
    """
    Raggruppa articoli simili sotto una card principale con `related_sources: [...]`.
    Pre-calcola i token set una sola volta per restare veloce anche su 250+ articoli.
    """
    clusters: list[dict[str, Any]] = []
    tok_sets: list[set[str]] = []
    for it in items:
        t = f"{it.get('title') or ''} {it.get('summary') or it.get('summary_it') or ''}"
        sa = set(tokenize(t))
        matched_idx = -1
        if sa:
            len_a = len(sa)
            for i, sb in enumerate(tok_sets):
                if not sb:
                    continue
                inter = len(sa & sb)
                if not inter:
                    continue
                union = len_a + len(sb) - inter
                if (inter / union) >= threshold:
                    matched_idx = i
                    break
        if matched_idx >= 0:
            lead = clusters[matched_idx]
            lead.setdefault("related_sources", []).append({
                "title": it.get("title") or "",
                "source": it.get("source") or it.get("feed_name") or "",
                "url": it.get("url") or "",
            })
        else:
            copy_it = dict(it)
            copy_it.setdefault("related_sources", [])
            clusters.append(copy_it)
            tok_sets.append(sa)
    return clusters


# ---------------------------------------------------------------------------
# Riassunto estrattivo (zero allucinazioni, ~1-5 ms)
# ---------------------------------------------------------------------------

def extractive_summary(text: str, max_sentences: int = 3, title: str = "") -> str:
    raw = re.sub(r"<[^>]+>", " ", str(text or ""))
    raw = re.sub(r"\s+", " ", raw).strip()
    raw = _LEAD_PREFIX_RE.sub("", raw).strip()
    if not raw:
        return ""
    sents = [_LEAD_PREFIX_RE.sub("", s.strip()).strip() for s in re.split(r"(?<=[.!?])\s+", raw) if len(s.strip()) >= 22]
    clean_sents = []
    for s in sents:
        if _BOILERPLATE_RE.search(s):
            continue
        if title and jaccard_similarity(s, title) >= 0.75:
            continue
        clean_sents.append(s)
    if not clean_sents:
        clean_sents = [s for s in sents if not (title and jaccard_similarity(s, title) >= 0.85)] or sents or [raw]
    if len(clean_sents) <= max_sentences:
        return " ".join(clean_sents)

    vecs, _ = tfidf_vectors(clean_sents)
    scored: list[tuple[float, int, str]] = []
    for idx, (s, vec) in enumerate(zip(clean_sents, vecs)):
        tfidf_strength = sum(vec.values())
        pos_bonus = 0.6 if idx == 0 else (0.3 if idx == 1 else 0.0)
        num_bonus = 0.35 if re.search(r"\b\d+(?:[.,]\d+)?%?\b", s) else 0.0
        len_penalty = -0.25 if len(s) > 280 else 0.0
        scored.append((tfidf_strength + pos_bonus + num_bonus + len_penalty, idx, s))

    top = sorted(sorted(scored, key=lambda x: -x[0])[:max_sentences], key=lambda x: x[1])
    return " ".join(s for _, _, s in top)


# ---------------------------------------------------------------------------
# Valutazione euristica Notizie (zero frasi template finte)
# ---------------------------------------------------------------------------

_NON_ACTIONABLE_TERMS = (
    "guidelines", "guideline", "policy", "policies", "eshop", "nintendo eshop",
    "lawsuit", "sues", "sued", "court", "antitrust", "acquisition", "acquires",
    "acquired", "merger", "layoff", "layoffs", "earnings", "revenue", "ipo",
    "ban ", "banned", "regulation", "regulatory", "fine ", "fined", "rumor",
    "leak ", "apple ii", "nes/snes", "snes controller", "nes controller",
    "commodore", "atari", "amiga", "museum", "retro hardware", "vintage",
    "history of", "interview:", "opinion:", "obituary",
)

_ACTIONABLE_TERMS = (
    "open source", "open-source", "github", "gitlab", "repository", "repo ",
    "cli ", " cli", "library", "framework", "package", "sdk", "tutorial",
    "how to", "guide:", "script", "plugin", "extension", "download",
    "release", "v0.", "v1.", "v2.", "v3.", "pip install", "npm install",
    "cargo ", "docker", "sqlite", "duckdb", "python", "rust", "godot",
    "gguf", "llama.cpp", "ollama", "model weights", "weights", "checkpoint",
    "benchmark", "tool ", "utility", "app ", "self-hosted",
)

_LOCAL_STACK_TERMS = (
    "python", "sqlite", "duckdb", "godot", "local", "offline", "vulkan",
    "windows", "linux", "llama", "gguf", "self-hosted", "cli", "docker",
)


def evaluate_algo_news_meta(title: str, text: str) -> dict[str, Any]:
    """
    Estrae Pro, Contro e fattibilità ('Posso farlo?') solo da segnali concreti
    presenti nel testo reale. Niente frasi template generiche ripetute.
    """
    full = f"{title or ''}. {text or ''}".strip()
    low = full.lower()
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(text or "").strip()) if len(s.strip()) >= 18]

    def _find_sent(*patterns: str) -> str:
        for s in sents:
            sl = s.lower()
            if any(re.search(p, sl) for p in patterns):
                return (s[:177] + "…") if len(s) > 180 else s
        return ""

    # 1. Pro solo da evidenze concrete (licenza esplicita, numeri/benchmark, offline reale)
    pros: list[str] = []
    m_lic = re.search(r"\b(MIT|Apache[- ]?2\.0|GPLv?[23]?|AGPL|BSD(?:[- ]?\d)?|ISC|MPL[- ]?2\.0)\b(?:\s+licen[cs]e)?", full, re.IGNORECASE)
    if m_lic:
        pros.append(f"Licenza esplicita citata: {m_lic.group(1)}.")
    m_bench = re.search(r"\b(\d+(?:\.\d+)?x\s+(?:faster|speedup|smaller|less|lower|più veloce)|(?:up to\s+)?\d{1,3}%\s+(?:faster|smaller|reduction|less memory|più veloce|meno memoria))", full, re.IGNORECASE)
    if m_bench:
        pros.append(f"Dato dichiarato: {m_bench.group(1)}.")
    elif not pros:
        s_off = _find_sent(r"\bself-hosted\b", r"\boffline[- ]first\b", r"\bruns? locally\b", r"\bno cloud\b", r"\bzero dependencies\b", r"\bzero dipendenze\b")
        if s_off:
            pros.append(s_off)

    # 2. Contro solo da limiti/costi/requisiti espliciti nel testo reale
    cons: list[str] = []
    s_cost = _find_sent(r"\$\d+", r"\bpricing\b", r"\bpaid plan\b", r"\bsubscription required\b", r"\bcloud[- ]only\b", r"\bwaitlist\b", r"\babbonamento\b", r"\bpaywall\b")
    if s_cost:
        cons.append(s_cost)
    s_hw = _find_sent(r"\bh100\b", r"\bmulti[- ]gpu\b", r"\b\d{2,3}b\s+param", r"\b\d{2,3}\s*gb\s+vram\b", r"\bcuda[- ]only\b", r"\bmacos[- ]only\b")
    if s_hw and s_hw not in cons:
        cons.append(s_hw)
    s_brk = _find_sent(r"\bbreaking change\b", r"\bdeprecated\b", r"\bno longer supported\b", r"\bknown issue\b")
    if s_brk and s_brk not in cons:
        cons.append(s_brk)

    # 3. Classificazione is_actionable per "Posso farlo?"
    is_non_actionable = any(t in low for t in _NON_ACTIONABLE_TERMS)
    has_actionable_signal = any(t in low for t in _ACTIONABLE_TERMS)
    is_actionable = (not is_non_actionable) and has_actionable_signal

    feas_label: str | None = None
    feas_note = ""
    if is_actionable:
        if any(t in low for t in ("h100", "cluster", "405b", "multi-gpu", "cuda-only", "cuda only", "macos-only", "macos only")):
            feas_label = "No"
            feas_note = "Richiede hardware dedicato o piattaforma specifica."
        elif any(t in low for t in _LOCAL_STACK_TERMS):
            feas_label = "Sì"
            feas_note = "Strumento/tecnologia usabile in locale."
        else:
            feas_label = "Forse"
            feas_note = "Verifica requisiti e licenza prima di provarlo."

    return {
        "is_actionable": is_actionable,
        "pros": pros[:2],
        "cons": cons[:2],
        "pro": pros[0] if pros else "",
        "contro": cons[0] if cons else "",
        "feasibility_label": feas_label or "",
        "feasibility_note": feas_note,
        "feasible": feas_label,
    }


# ---------------------------------------------------------------------------
# Diversità MMR & Esplorazione UCB1
# ---------------------------------------------------------------------------

def mmr_rerank(
    candidates: list[Any],
    score_fn: Callable[[Any], float],
    sim_fn: Callable[[Any, Any], float],
    top_k: int = 10,
    lambda_div: float = 0.72,
) -> list[Any]:
    pool = list(candidates)
    selected: list[Any] = []
    limit = max(0, min(int(top_k), len(pool)))
    while len(selected) < limit and pool:
        best_idx = 0
        best_val = -1e18
        for i, cand in enumerate(pool):
            rel = float(score_fn(cand))
            if not selected:
                mmr_val = rel
            else:
                max_sim = max(float(sim_fn(cand, s)) for s in selected)
                mmr_val = lambda_div * rel - (1.0 - lambda_div) * max_sim
            if mmr_val > best_val:
                best_val = mmr_val
                best_idx = i
        selected.append(pool.pop(best_idx))
    return selected


def ucb_exploration_bonus(shown_count: int, total_shown: int, base_weight: float = 0.18) -> float:
    n_i = max(0, int(shown_count))
    n_tot = max(1, int(total_shown))
    if n_i == 0:
        return round(base_weight * math.sqrt(math.log(n_tot + 2.0)), 4)
    return round(base_weight * math.sqrt(math.log(n_tot + 1.0) / float(n_i)), 4)


# ---------------------------------------------------------------------------
# Classificatore incrementale Naive Bayes persistito su SQLite
# ---------------------------------------------------------------------------

class NaiveBayesTextClassifier:
    def __init__(self, conn: sqlite3.Connection, model_name: str = "default") -> None:
        self.conn = conn
        self.model_name = str(model_name or "default")
        self.conn.executescript(NB_SCHEMA_SQL)
        self.conn.commit()

    def train(self, text: str, label: str) -> None:
        lbl = str(label or "").strip().lower()
        toks = tokenize(text)
        if not lbl or not toks:
            return
        self.conn.execute(
            """
            INSERT INTO nb_label_counts(model_name, label, doc_count, token_total)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(model_name, label) DO UPDATE SET
                doc_count = doc_count + 1,
                token_total = token_total + excluded.token_total
            """,
            (self.model_name, lbl, len(toks)),
        )
        for t in toks:
            self.conn.execute(
                """
                INSERT INTO nb_model_stats(model_name, label, token, count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(model_name, label, token) DO UPDATE SET count = count + 1
                """,
                (self.model_name, lbl, t),
            )
        self.conn.commit()

    def predict_proba(self, text: str) -> dict[str, Any]:
        toks = tokenize(text)
        lbl_rows = self.conn.execute(
            "SELECT label, doc_count, token_total FROM nb_label_counts WHERE model_name=?",
            (self.model_name,),
        ).fetchall()
        if not lbl_rows:
            return {"label": "", "probabilities": {}, "top_terms": []}
        vocab_n = int(
            self.conn.execute(
                "SELECT COUNT(DISTINCT token) FROM nb_model_stats WHERE model_name=?",
                (self.model_name,),
            ).fetchone()[0]
            or 1
        )
        total_docs = sum(int(r[1]) for r in lbl_rows) or 1
        log_scores: dict[str, float] = {}
        term_contrib: dict[str, dict[str, float]] = {}

        for r in lbl_rows:
            lbl, dc, tt = str(r[0]), int(r[1]), int(r[2])
            ls = math.log(dc / float(total_docs))
            tc: dict[str, float] = {}
            for t in toks:
                cr = self.conn.execute(
                    "SELECT count FROM nb_model_stats WHERE model_name=? AND label=? AND token=?",
                    (self.model_name, lbl, t),
                ).fetchone()
                cnt = int(cr[0]) if cr else 0
                lp = math.log((cnt + 1.0) / float(tt + vocab_n))
                ls += lp
                tc[t] = tc.get(t, 0.0) + (lp - math.log(1.0 / float(tt + vocab_n)))
            log_scores[lbl] = ls
            term_contrib[lbl] = tc

        mx = max(log_scores.values())
        exps = {k: math.exp(max(-30.0, v - mx)) for k, v in log_scores.items()}
        sm = sum(exps.values()) or 1.0
        probs = {k: round(v / sm, 4) for k, v in sorted(exps.items(), key=lambda kv: -kv[1])}
        best_lbl = next(iter(probs.keys()))
        top_terms = [t for t, w in sorted(term_contrib.get(best_lbl, {}).items(), key=lambda kv: -kv[1]) if w > 0][:5]
        return {"label": best_lbl, "probabilities": probs, "top_terms": top_terms}


# ---------------------------------------------------------------------------
# Utility statistiche (pronte per Fasi 3-6)
# ---------------------------------------------------------------------------

def pearson_corr(xs: list[float], ys: list[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    x = [float(xs[i]) for i in range(n)]
    y = [float(ys[i]) for i in range(n)]
    mx = sum(x) / n
    my = sum(y) / n
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    dx = math.sqrt(sum((a - mx) ** 2 for a in x))
    dy = math.sqrt(sum((b - my) ** 2 for b in y))
    if dx == 0 or dy == 0:
        return 0.0
    return round(num / (dx * dy), 4)


def iqr_anomalies(values: list[float], k: float = 1.5) -> list[int]:
    """Restituisce gli indici dei valori anomali secondo il metodo IQR."""
    if len(values) < 4:
        return []
    sv = sorted(float(v) for v in values)
    q1 = sv[len(sv) // 4]
    q3 = sv[(len(sv) * 3) // 4]
    iqr = q3 - q1
    if iqr == 0:
        return []
    lo = q1 - k * iqr
    hi = q3 + k * iqr
    return [i for i, v in enumerate(values) if float(v) < lo or float(v) > hi]


def ema_forecast(values: list[float], alpha: float = 0.35) -> float:
    if not values:
        return 0.0
    ema = float(values[0])
    for v in values[1:]:
        ema = alpha * float(v) + (1.0 - alpha) * ema
    return round(ema, 3)


def sm2_next_review(quality: int, repetitions: int = 0, ease_factor: float = 2.5, interval_days: int = 0) -> dict[str, Any]:
    """Algoritmo SuperMemo SM-2 per ripetizione spaziata."""
    q = max(0, min(5, int(quality)))
    ef = float(ease_factor)
    rep = int(repetitions)
    iv = int(interval_days)
    if q < 3:
        rep = 0
        iv = 1
    else:
        if rep == 0:
            iv = 1
        elif rep == 1:
            iv = 6
        else:
            iv = max(1, round(iv * ef))
        rep += 1
    ef = max(1.3, ef + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)))
    return {"repetitions": rep, "ease_factor": round(ef, 3), "interval_days": iv}
