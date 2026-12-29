"""
Plugin autonomo `benchmark_ai` — Analisi prestazioni LLM locali.
Legge in sola lettura `llama_runs` da `data/state.db` (zero duplicazione dati)
e usa `data/plugins/benchmark_ai.db` solo per annotazioni/tag driver e benchmark manuali.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import statistics
from typing import Any

import morning_core as mc

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS run_notes (
    run_id INTEGER PRIMARY KEY,
    tag TEXT NOT NULL DEFAULT '',
    flags_note TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS manual_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_name TEXT NOT NULL,
    profile TEXT NOT NULL DEFAULT 'manual',
    task TEXT NOT NULL DEFAULT 'benchmark_manuale',
    prefill_tps REAL NOT NULL DEFAULT 0,
    decode_tps REAL NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    duration_sec REAL NOT NULL DEFAULT 0,
    free_ram_gb REAL NOT NULL DEFAULT 0,
    tag TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _init_db(conn) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _load_all_runs(conn, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    notes_map = {r["run_id"]: dict(r) for r in conn.execute("SELECT * FROM run_notes").fetchall()}
    runs: list[dict[str, Any]] = []

    # 1. Lettura read-only da data/state.db -> llama_runs
    state_db = mc.resolve_path(cfg["paths"]["db"])
    if state_db.is_file():
        try:
            scon = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True)
            scon.row_factory = sqlite3.Row
            rows = scon.execute("SELECT * FROM llama_runs ORDER BY id DESC LIMIT 500").fetchall()
            scon.close()
            for r in rows:
                n = notes_map.get(r["id"]) or {}
                runs.append({
                    "id": r["id"],
                    "source": "state_db",
                    "model_name": r["model_name"],
                    "profile": r["profile"],
                    "task": r["task"],
                    "prefill_tps": round(float(r["prefill_tps"] or 0), 2),
                    "decode_tps": round(float(r["decode_tps"] or 0), 2),
                    "prompt_tokens": int(r["prompt_tokens"] or 0),
                    "output_tokens": int(r["output_tokens"] or 0),
                    "duration_sec": round(float(r["duration_sec"] or 0), 2),
                    "free_ram_gb": round(float(r["free_ram_gb"] or 0), 2),
                    "tag": n.get("tag", ""),
                    "flags_note": n.get("flags_note", ""),
                    "notes": n.get("notes", ""),
                    "created_at": r["created_at"],
                })
        except Exception:
            pass

    # 2. Eventuali benchmark manuali in benchmark_ai.db
    for r in conn.execute("SELECT * FROM manual_runs ORDER BY id DESC").fetchall():
        runs.append({
            "id": -int(r["id"]),
            "source": "manual",
            "model_name": r["model_name"],
            "profile": r["profile"],
            "task": r["task"],
            "prefill_tps": round(float(r["prefill_tps"] or 0), 2),
            "decode_tps": round(float(r["decode_tps"] or 0), 2),
            "prompt_tokens": int(r["prompt_tokens"] or 0),
            "output_tokens": int(r["output_tokens"] or 0),
            "duration_sec": round(float(r["duration_sec"] or 0), 2),
            "free_ram_gb": round(float(r["free_ram_gb"] or 0), 2),
            "tag": r["tag"],
            "flags_note": "",
            "notes": r["notes"],
            "created_at": r["created_at"],
        })

    runs.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return runs


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(sorted_vals) - 1, f + 1)
    val = sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)
    return round(val, 2)


def _stat_summary(vals: list[float]) -> dict[str, float]:
    clean = sorted(float(v) for v in vals if v is not None and float(v) > 0)
    if not clean:
        return {"mean": 0.0, "median": 0.0, "p50": 0.0, "p90": 0.0, "p95": 0.0, "min": 0.0, "max": 0.0}
    return {
        "mean": round(statistics.mean(clean), 2),
        "median": round(statistics.median(clean), 2),
        "p50": _percentile(clean, 50),
        "p90": _percentile(clean, 90),
        "p95": _percentile(clean, 95),
        "min": round(clean[0], 2),
        "max": round(clean[-1], 2),
    }


def _compute_analytics(runs: list[dict[str, Any]]) -> dict[str, Any]:
    chron = list(reversed(runs))[-40:]
    by_model: dict[str, list[dict[str, Any]]] = {}
    by_tag: dict[str, list[dict[str, Any]]] = {}
    tot_prompt = 0
    tot_output = 0
    null_fields = 0
    complete_rows = 0
    for r in runs:
        by_model.setdefault(r["model_name"] or "sconosciuto", []).append(r)
        if r.get("tag"):
            by_tag.setdefault(r["tag"], []).append(r)
        tot_prompt += int(r.get("prompt_tokens") or 0)
        tot_output += int(r.get("output_tokens") or 0)
        is_comp = all(float(r.get(k) or 0) > 0 for k in ("prefill_tps", "decode_tps", "duration_sec"))
        if is_comp:
            complete_rows += 1
        else:
            null_fields += 1

    dec_stats = _stat_summary([r["decode_tps"] for r in runs])
    pre_stats = _stat_summary([r["prefill_tps"] for r in runs])
    dur_stats = _stat_summary([r["duration_sec"] for r in runs])
    ratio_pd = round(pre_stats["median"] / dec_stats["median"], 2) if dec_stats["median"] > 0 else 0.0
    est_1k_sec = round(1000.0 / dec_stats["median"], 1) if dec_stats["median"] > 0 else 0.0

    valid_dec = [r for r in runs if float(r.get("decode_tps") or 0) > 0]
    fastest = max(valid_dec, key=lambda r: r["decode_tps"]) if valid_dec else None
    slowest = min(valid_dec, key=lambda r: r["decode_tps"]) if valid_dec else None

    # Istogramma distribuzione decode_tps (6 fasce)
    dec_vals = [float(r["decode_tps"]) for r in valid_dec]
    hist = []
    if dec_vals:
        lo, hi = min(dec_vals), max(dec_vals)
        span = max(1.0, hi - lo)
        nb = 6
        step = span / nb
        for i in range(nb):
            a = lo + i * step
            b = lo + (i + 1) * step
            cnt = sum(1 for v in dec_vals if (a <= v <= b if i == nb - 1 else a <= v < b))
            hist.append({"label": f"{a:.0f}-{b:.0f}", "count": cnt})

    # Scatter prompt_tokens vs prefill_tps
    scatter_prefill = [
        {"prompt_tokens": int(r["prompt_tokens"]), "prefill_tps": float(r["prefill_tps"]), "model": r["model_name"]}
        for r in runs[:120]
        if int(r.get("prompt_tokens") or 0) > 0 and float(r.get("prefill_tps") or 0) > 0
    ]

    dates = [str(r.get("created_at") or "")[:10] for r in runs if r.get("created_at")]

    return {
        "total_runs": len(runs),
        "prefill": pre_stats,
        "decode": dec_stats,
        "duration": dur_stats,
        "prefill_decode_ratio": ratio_pd,
        "est_sec_per_1k_tokens": est_1k_sec,
        "total_prompt_tokens": tot_prompt,
        "total_output_tokens": tot_output,
        "fastest_run": {"id": fastest["id"], "model": fastest["model_name"], "decode_tps": fastest["decode_tps"]} if fastest else None,
        "slowest_run": {"id": slowest["id"], "model": slowest["model_name"], "decode_tps": slowest["decode_tps"]} if slowest else None,
        "decode_histogram": hist,
        "scatter_prefill": scatter_prefill,
        "dataset_quality": {
            "total_rows": len(runs),
            "complete_rows": complete_rows,
            "incomplete_rows": null_fields,
            "date_min": min(dates) if dates else "",
            "date_max": max(dates) if dates else "",
        },
        "trend": [
            {
                "id": r["id"],
                "date": str(r["created_at"] or "")[:16],
                "model": r["model_name"],
                "prefill_tps": r["prefill_tps"],
                "decode_tps": r["decode_tps"],
            }
            for r in chron
        ],
        "by_model": [
            {
                "model": m,
                "runs": len(lst),
                "decode_mean": _stat_summary([x["decode_tps"] for x in lst])["mean"],
                "decode_p50": _stat_summary([x["decode_tps"] for x in lst])["p50"],
                "prefill_mean": _stat_summary([x["prefill_tps"] for x in lst])["mean"],
            }
            for m, lst in sorted(by_model.items(), key=lambda kv: -len(kv[1]))
        ],
        "by_tag": [
            {
                "tag": t,
                "runs": len(lst),
                "decode_mean": _stat_summary([x["decode_tps"] for x in lst])["mean"],
                "decode_p50": _stat_summary([x["decode_tps"] for x in lst])["p50"],
                "prefill_mean": _stat_summary([x["prefill_tps"] for x in lst])["mean"],
            }
            for t, lst in sorted(by_tag.items(), key=lambda kv: -len(kv[1]))
        ],
    }


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        _init_db(conn)
        runs = _load_all_runs(conn, ctx["cfg"])

        if method == "GET" and subpath in {"", "/", "/summary"}:
            dec_count = 0
            try:
                sdb = mc.resolve_path(ctx["cfg"]["paths"]["db"])
                if sdb.is_file():
                    scon = sqlite3.connect(f"file:{sdb}?mode=ro", uri=True)
                    try:
                        tbl = scon.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_runs'").fetchone()
                        if tbl:
                            dec_count = int(scon.execute("SELECT COUNT(*) FROM decision_runs").fetchone()[0])
                    finally:
                        scon.close()
            except Exception:
                pass
            if not runs:
                return 200, {
                    "plugin": "benchmark_ai",
                    "headline": "0 run registrati",
                    "subline": f"Nessun benchmark LLM in archivio · {dec_count} decisioni",
                    "decision_runs_count": dec_count,
                }
            last = runs[0]
            return 200, {
                "plugin": "benchmark_ai",
                "headline": f"{len(runs)} run registrati · ultimo decode: {last['decode_tps']} t/s",
                "subline": f"Prefill: {last['prefill_tps']} t/s · {last['model_name'][:28]} · {dec_count} dec.",
                "decision_runs_count": dec_count,
            }

        if method == "GET" and subpath == "/runs":
            model_q = (query.get("model") or [""])[0].strip().lower()
            tag_q = (query.get("tag") or [""])[0].strip().lower()
            date_q = (query.get("date") or [""])[0].strip()
            filtered = []
            for r in runs:
                if model_q and model_q not in (r["model_name"] or "").lower():
                    continue
                if tag_q and tag_q not in (r["tag"] or "").lower():
                    continue
                if date_q and not str(r["created_at"] or "").startswith(date_q):
                    continue
                filtered.append(r)
            models = sorted({r["model_name"] for r in runs if r["model_name"]})
            tags = sorted({r["tag"] for r in runs if r["tag"]})
            return 200, {"runs": filtered[:100], "total": len(filtered), "models": models, "tags": tags}

        if method == "POST" and subpath == "/runs/note":
            run_id = int(body.get("run_id") or 0)
            if run_id <= 0:
                return 400, {"error": "run_id valido obbligatorio"}
            conn.execute(
                """
                INSERT INTO run_notes(run_id, tag, flags_note, notes, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    tag=excluded.tag, flags_note=excluded.flags_note,
                    notes=excluded.notes, updated_at=excluded.updated_at
                """,
                (run_id, str(body.get("tag") or "").strip(), str(body.get("flags_note") or "").strip(), str(body.get("notes") or "").strip(), mc.utc_now_iso()),
            )
            conn.commit()
            return 200, {"ok": True, "run_id": run_id}

        if method == "POST" and subpath == "/runs/manual":
            mname = str(body.get("model_name") or "").strip()
            if not mname:
                return 400, {"error": "model_name mancante"}
            cur = conn.execute(
                """
                INSERT INTO manual_runs(model_name, profile, task, prefill_tps, decode_tps, prompt_tokens, output_tokens, duration_sec, free_ram_gb, tag, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mname, str(body.get("profile") or "manual"), str(body.get("task") or "benchmark_manuale"),
                    float(body.get("prefill_tps") or 0), float(body.get("decode_tps") or 0),
                    int(body.get("prompt_tokens") or 0), int(body.get("output_tokens") or 0),
                    float(body.get("duration_sec") or 0), float(body.get("free_ram_gb") or 0),
                    str(body.get("tag") or ""), str(body.get("notes") or ""), mc.utc_now_iso(),
                ),
            )
            conn.commit()
            return 201, {"ok": True, "id": cur.lastrowid}

        if method == "GET" and subpath == "/analytics":
            return 200, _compute_analytics(runs)

        if method == "GET" and subpath == "/export.csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["id", "source", "created_at", "model_name", "profile", "task", "prefill_tps", "decode_tps", "prompt_tokens", "output_tokens", "duration_sec", "free_ram_gb", "tag", "flags_note", "notes"])
            for r in runs:
                w.writerow([r["id"], r["source"], r["created_at"], r["model_name"], r["profile"], r["task"], r["prefill_tps"], r["decode_tps"], r["prompt_tokens"], r["output_tokens"], r["duration_sec"], r["free_ram_gb"], r["tag"], r["flags_note"], r["notes"]])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"benchmark_ai_dataset_{mc.local_today_str()}.csv",
            }

        return 404, {"error": "not_found"}
    finally:
        conn.close()
