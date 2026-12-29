"""
AppHub — Helper algoritmici spiegabili per i plugin (`algo_insights.py`).
Riusa `algo_engine.py` (100% Python 3 stdlib, zero LLM richiesti).
"""

from __future__ import annotations

import sqlite3
from typing import Any

import algo_engine


def recommend_hybrid(
    candidates: list[dict[str, Any]],
    liked_texts: list[str],
    discarded_keys: set[str] | None = None,
    shown_counts: dict[str, int] | None = None,
    top_k: int = 6,
) -> list[dict[str, Any]]:
    """Scoring ibrido TF-IDF/coseno + penalità scarti + esplorazione UCB1 + diversità MMR."""
    disc = {k.lower() for k in (discarded_keys or set())}
    shown = shown_counts or {}
    total_shown = sum(shown.values()) or 1
    filtered = [c for c in candidates if str(c.get("title") or "").lower() not in disc]
    if not filtered:
        return []

    like_doc = " ".join(liked_texts)
    docs = [like_doc] + [f"{c.get('title') or ''} {' '.join(c.get('tags') or c.get('genres') or [])}" for c in filtered]
    vecs, _ = algo_engine.tfidf_vectors(docs)
    like_vec = vecs[0] if vecs else {}
    item_vecs = vecs[1:]

    scored = []
    for c, v in zip(filtered, item_vecs):
        sim = algo_engine.cosine_sim(like_vec, v) if like_doc.strip() else 0.3
        ucb = algo_engine.ucb_exploration_bonus(int(shown.get(str(c.get("id")), 0)), total_shown)
        tot = round(sim + ucb, 4)
        copy_c = dict(c)
        copy_c["_vec"] = v
        copy_c["_score"] = tot
        copy_c["compute_mode_used"] = "algo_only"
        copy_c["reason_it"] = f"Affinità {round(sim * 100)}% + esplorazione {ucb:.2f}"
        scored.append(copy_c)

    ranked = algo_engine.mmr_rerank(
        scored,
        score_fn=lambda x: x["_score"],
        sim_fn=lambda a, b: algo_engine.cosine_sim(a["_vec"], b["_vec"]),
        top_k=top_k,
        lambda_div=0.72,
    )
    for r in ranked:
        r.pop("_vec", None)
    return ranked


def palestra_double_progression(sets: list[dict[str, Any]], target_reps: int = 10) -> dict[str, Any]:
    """Calcola e1RM (Epley) e suggerisce doppia progressione deterministica (+2.5% o +1 rep)."""
    if not sets:
        return {"e1rm_kg": 0.0, "suggestion": "Registra la prima serie per attivare la progressione."}
    best_e1rm = 0.0
    last = sets[0]
    for s in sets:
        w = float(s.get("weight_kg") or 0.0)
        r = int(s.get("reps") or 0)
        e1 = w * (1.0 + r / 30.0) if (w > 0 and r > 0) else 0.0
        if e1 > best_e1rm:
            best_e1rm = e1
    w_last = float(last.get("weight_kg") or 0.0)
    r_last = int(last.get("reps") or 0)
    if r_last >= target_reps and w_last > 0:
        next_w = round((w_last * 1.025) * 2.0) / 2.0
        msg = f"Target {target_reps} rep raggiunto: prova {next_w} kg (+2.5%)."
    else:
        msg = f"Mantieni {w_last} kg e punta a {r_last + 1} rep."
    return {"e1rm_kg": round(best_e1rm, 1), "suggestion": msg}


def spese_insights(expenses: list[dict[str, Any]], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """Previsione EMA, anomalie IQR e classificazione esercenti via Naive Bayes."""
    amounts = [float(e.get("amount_eur") or 0.0) for e in expenses if float(e.get("amount_eur") or 0.0) > 0]
    anom_idx = algo_engine.iqr_anomalies(amounts)
    anomalies = [expenses[i] for i in anom_idx if i < len(expenses)]
    forecast = algo_engine.ema_forecast(amounts)
    nb_ready = False
    if conn is not None:
        nb = algo_engine.NaiveBayesTextClassifier(conn, "spese_cat")
        for e in expenses:
            st_n = str(e.get("store_name") or "").strip()
            cat = str(e.get("category") or "").strip()
            if st_n and cat:
                nb.train(st_n, cat)
                nb_ready = True
    return {"ema_next_eur": forecast, "anomalies_count": len(anomalies), "anomalies": anomalies[:5], "nb_ready": nb_ready}


def umore_lag_correlations(mood_vals: list[float], factor_vals: list[float]) -> dict[str, Any]:
    """Correlazioni di Pearson lag 0 e lag 1 giorno con guardia campione minimo (n >= 5)."""
    n = min(len(mood_vals), len(factor_vals))
    if n < 5:
        return {"sufficient": False, "n": n, "lag0": 0.0, "lag1": 0.0}
    lag0 = algo_engine.pearson_corr(mood_vals[:n], factor_vals[:n])
    lag1 = algo_engine.pearson_corr(mood_vals[1:n], factor_vals[: n - 1]) if n >= 6 else 0.0
    return {"sufficient": True, "n": n, "lag0": lag0, "lag1": lag1}
