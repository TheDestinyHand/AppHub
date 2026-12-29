#!/usr/bin/env python3
"""
Benchmark leggero stdlib: `algo_only` vs `llm` (se già caldo su localhost).
Non avvia né chiude MAI processi `llama.exe` manuali.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import algo_engine as ae
import algo_insights as ai
import feasibility as fz
import onboarding_recommender as obr
import plugins.armadio.api as arm


def _probe_warm_llm() -> str:
    for url in ("http://127.0.0.1:8082", "http://127.0.0.1:8080"):
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=0.6) as resp:
                if 200 <= resp.status < 300:
                    return url
        except Exception:
            pass
    return ""


def _run_llm_chat(base_url: str, prompt: str) -> tuple[bool, int]:
    t0 = time.monotonic()
    try:
        body = json.dumps({
            "model": "local",
            "stream": False,
            "max_tokens": 60,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(f"{base_url}/v1/chat/completions", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            ok = resp.status == 200
        return ok, int((time.monotonic() - t0) * 1000)
    except Exception:
        return False, int((time.monotonic() - t0) * 1000)


def main() -> int:
    warm_url = _probe_warm_llm()
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE active_projects (id TEXT PRIMARY KEY, status TEXT)")
    conn.execute("CREATE TABLE raw_inputs (id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, lane TEXT, raw_text TEXT, created_at TEXT)")
    fz.ensure_tables(conn)

    tasks = [
        (
            "news_cluster_summary",
            lambda: bool(ae.extractive_summary("Accetta i cookie. SQLite 3.50 riduce del 35% la latenza JSON su mobile. Tutti i diritti riservati.", 2)),
            "Riassumi in 1 frase: SQLite 3.50 riduce del 35% la latenza JSON su mobile.",
        ),
        (
            "inbox_triage",
            lambda: obr.classify_inbox(conn, "speso 12.50 euro dal panettiere")["bucket"] == "spese",
            "Classifica in una parola (spese/cucina/idea): speso 12.50 euro dal panettiere",
        ),
        (
            "recommend_hybrid",
            lambda: len(ai.recommend_hybrid([{"id": 1, "title": "Pasta veloce", "tags": ["italiana"]}, {"id": 2, "title": "Ramen", "tags": ["giapponese"]}], ["italiana"], top_k=2)) == 2,
            "Scegli il più affine a 'italiana': Pasta veloce, Ramen",
        ),
        (
            "feasibility",
            lambda: fz.analyze_idea({"runtime": {"max_active_projects": 2}}, conn, title="Mini CLI Python", text="Piccolo script Python locale SQLite")["report"]["verdict"] == "fai_ora",
            "Valuta fattibilità (fai_ora/scarta): piccolo script Python locale SQLite",
        ),
        (
            "armadio_prompt",
            lambda: arm._parse_outfit_prompt("cena elegante ma niente nero", [])["occasion"] == "elegante",
            "Estrai occasione: cena elegante ma niente nero",
        ),
    ]

    print(f"Warm LLM detected: {warm_url or 'none (algo_only benchmark)'}")
    print(f"{'task':<22} | {'algo_ms':>8} | {'algo_ok':<7} | {'llm_ms':>8} | {'llm_ok':<6}")
    print("-" * 64)
    for name, fn, llm_prompt in tasks:
        t0 = time.perf_counter()
        ok = bool(fn())
        algo_ms = (time.perf_counter() - t0) * 1000.0
        if warm_url:
            lok, lms = _run_llm_chat(warm_url, llm_prompt)
            l_ms_s, l_ok_s = str(lms), str(lok)
        else:
            l_ms_s, l_ok_s = "-", "skip"
        print(f"{name:<22} | {algo_ms:>7.2f}  | {str(ok):<7} | {l_ms_s:>8} | {l_ok_s:<6}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
