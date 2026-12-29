"""
AppHub — Intervista Onboarding Adattiva & Share Sheet Smart (`onboarding_recommender.py`).
Solo Python 3 stdlib,zero LLM richiesti.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import algo_engine
import pack_engine

INTEREST_PLUGINS: dict[str, list[str]] = {
    "tech_progetti": ["morning_ai", "github_portfolio", "benchmark_ai", "data_lab"],
    "casa_cucina": ["cucina_dispensa", "manutenzione_casa_auto", "orto"],
    "sport_energia": ["palestra", "cucina_dispensa", "umore_mente"],
    "media": ["film_serie", "libri", "backlog_giochi"],
    "budget_spese": ["spese_budget"],
    "benessere": ["umore_mente", "calendario_agenda"],
    "armadio": ["armadio", "meteo_outfit"],
    "orto": ["orto", "manutenzione_casa_auto"],
}


def apply_interview(data_dir: Path, cfg_path: Path, answers: dict[str, Any], catalog_dir: Path) -> dict[str, Any]:
    """Applica l'intervista solo dentro `data_dir` / `cfg_path` (usabile anche su dir temp)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    interests = list(answers.get("interests") or ["tech_progetti"])[:4]
    device = str(answers.get("device") or "phone_and_pc").strip()
    ai_choice = str(answers.get("ai_choice") or "zero_ai").strip()
    if ai_choice not in ("zero_ai", "phone_standalone", "pc_local", "hybrid_auto"):
        ai_choice = "zero_ai"
    time_budget = str(answers.get("time_budget") or "1h").strip()
    rhythm = str(answers.get("rhythm") or "mattina").strip()
    style = str(answers.get("style") or "modular").strip()
    theme = str(answers.get("theme") or "dark").strip()
    ai_tone = str(answers.get("ai_tone") or "asciutto").strip()
    pack_ids = [str(x) for x in (answers.get("pack_ids") or [])]
    trial_packs = bool(answers.get("trial_packs", False))

    active_plugins: set[str] = {"morning_ai"}
    for it in interests:
        for pid in INTEREST_PLUGINS.get(it, []):
            active_plugins.add(pid)

    # 1. Appearance
    appearance = {
        "style": style if style in ("modular", "swiss", "graphite", "paper", "bento") else "modular",
        "theme": theme if theme in ("dark", "light", "auto") else "dark",
        "accent": "swiss_red",
        "font_family": "serif" if style == "paper" else "sans",
        "density": "compact" if time_budget == "25m" else "balanced",
        "ai_tone": ai_tone if ai_tone in ("asciutto", "calmo", "coaching", "ironico") else "asciutto",
    }
    (data_dir / "appearance.json").write_text(json.dumps(appearance, indent=2, ensure_ascii=False), encoding="utf-8")

    # 2. Profile & interview metadata
    profile = {
        "onboarding_completed": True,
        "app_name": str(answers.get("app_name") or "AppHub"),
        "display_name": str(answers.get("display_name") or ""),
        "location_name": str(answers.get("location_name") or ""),
        "user_interview_profile": {
            "interests": interests,
            "device": device,
            "ai_choice": ai_choice,
            "time_budget": time_budget,
            "rhythm": rhythm,
        },
    }
    (data_dir / "profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

    # 3. Config AI profile & news_budget
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig")) if cfg_path.is_file() else {}
    cfg.setdefault("ai", {})["mode"] = "zero_ai" if ai_choice == "zero_ai" else ("android_phone" if ai_choice == "phone_standalone" else "local_pc")
    cfg.setdefault("ai_profiles", {})["active"] = ai_choice
    cfg.setdefault("news_budget", {})["max_llm_summaries_per_day"] = 0 if ai_choice == "zero_ai" else 8
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    # 4. Plugins state
    pstate = {pid: {"enabled": True, "season_status": "active"} for pid in sorted(active_plugins)}
    (data_dir / "plugins_state.json").write_text(json.dumps(pstate, indent=2, ensure_ascii=False), encoding="utf-8")

    # 5. Optional catalog packs
    installed: list[str] = []
    idx_file = catalog_dir / "pack_catalog.json"
    if pack_ids and idx_file.is_file():
        cat = json.loads(idx_file.read_text(encoding="utf-8"))
        c_map = {p["pack_id"]: p for p in cat.get("packs") or []}
        conn = sqlite3.connect(str(data_dir / "state.db"))
        conn.row_factory = sqlite3.Row
        try:
            pack_engine.ensure_tables(conn)
            for pid in pack_ids:
                ent = c_map.get(pid)
                if not ent:
                    continue
                pf = catalog_dir / str(ent["file"])
                if pf.is_file():
                    pobj = json.loads(pf.read_text(encoding="utf-8"))
                    res = pack_engine.install_pack(conn, pobj, status="trial" if trial_packs else "active", source="builtin")
                    if res.get("ok"):
                        installed.append(pid)
        finally:
            conn.close()

    return {
        "ok": True,
        "active_plugins": sorted(active_plugins),
        "installed_packs": installed,
        "ai_profile": ai_choice,
        "max_llm_summaries_per_day": cfg["news_budget"]["max_llm_summaries_per_day"],
        "appearance": appearance,
    }


def classify_inbox(conn: sqlite3.Connection, text: str, url: str = "") -> dict[str, Any]:
    raw = f"{text} {url}".strip()
    low = raw.lower()

    # 1. Regole veloci ad alta precisione
    if re.search(r"(\d+(?:[.,]\d{1,2})?)\s*(?:€|euro|eur)\b", low) or any(w in low for w in ("speso", "scontrino", "pagato", "comprato")):
        return {"ok": True, "bucket": "spese", "label_it": "Sembra una spesa -> Spese", "route": "#/app/spese_budget", "source_mode": "rules"}
    if "github.com/" in low or "gitlab.com/" in low:
        return {"ok": True, "bucket": "portfolio_news", "label_it": "Sembra un repo/articolo -> Notizie / Portfolio", "route": "#/app/github_portfolio", "source_mode": "rules"}
    if any(w in low for w in ("ricett", "ingredient", "giallozafferano", "cucin", "pasta", "risotto", "forno", "padella")):
        return {"ok": True, "bucket": "cucina", "label_it": "Sembra una ricetta -> Cucina", "route": "#/app/cucina_dispensa", "source_mode": "rules"}
    if any(w in low for w in ("idea:", "vorrei creare", "potrei fare", "progetto", "app che", "script per")):
        return {"ok": True, "bucket": "feasibility", "label_it": "Sembra un'idea -> Lancia Fattibilità", "route": "#/projects", "source_mode": "rules"}

    # 2. Naive Bayes locale incrementale
    nb = algo_engine.NaiveBayesTextClassifier(conn, "inbox_share")
    pred = nb.predict_proba(raw)
    if pred.get("label"):
        lbl = pred["label"]
        return {"ok": True, "bucket": lbl, "label_it": f"Suggerito ({lbl})", "confidence": pred["probabilities"].get(lbl, 0.5), "source_mode": "naive_bayes"}

    return {"ok": True, "bucket": "secchio", "label_it": "Salva nel Secchio", "route": "#/bucket", "source_mode": "rules"}


def learn_inbox_correction(conn: sqlite3.Connection, text: str, label: str) -> dict[str, Any]:
    nb = algo_engine.NaiveBayesTextClassifier(conn, "inbox_share")
    nb.train(text, label)
    return {"ok": True, "learned_label": label}
