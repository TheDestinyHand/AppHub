"""
MorningAI — Decision Layer locale sui DB (`decision_engine.py`).
Architettura a 2 stadi:
1. SQL filtra sempre prima 10–30 candidati plausibili (rispettando `dismissed_catalog`,
   `mood_override`, dispensa, budget e voti).
2. `decision_engine.py` valuta solo quei candidati con domande tipizzate:
   - `choice`: scelta discreta tra etichette (`A`, `B`, `C`, ...)
   - `score`: punteggio calibrato su scala discreta (es. `1..5`)
   - `noul`: decisione binaria sì/no (`SI` / `NO`)
   - `rank`: reranking rapido di un pool ristretto (max 30 candidati)

Backend supportati via `config.json -> decision_engine`:
- `logits` (default): interroga un endpoint OpenAI-compatible / `llama.cpp` con
  `logprobs: true`, `top_logprobs: 10`, `max_tokens: 1`, `temperature: 0.0`,
  `enable_thinking: false` per ottenere distribuzioni calibrate sui token consentiti.
- `decider_gguf`: adapter opzionale per `decider-2b-GGUF` (default porta `8083`).
- `laya`: hook HTTP opzionale con soglia `min_confidence`.
- `rules` (fallback deterministico sempre disponibile, compatibile con `zero_ai`).

Zero dipendenze pesanti obbligatorie nel core (solo Python 3 stdlib).
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import morning_core as mc
import os_compat

MAX_CANDIDATES = 30
CHOICE_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234"

DECISION_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS decision_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task TEXT NOT NULL,
    kind TEXT NOT NULL,
    backend_used TEXT NOT NULL,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 0,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""

_DECIDER_LOCK = threading.Lock()
_DECIDER_PROC: subprocess.Popen[Any] | None = None
_DECIDER_OWNS = False
_DECIDER_LAST_USED = 0.0


def get_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    raw = (cfg or {}).get("decision_engine") if isinstance(cfg, dict) else {}
    if not isinstance(raw, dict):
        raw = {}
    dec_raw = raw.get("decider_gguf") if isinstance(raw.get("decider_gguf"), dict) else {}
    laya_raw = raw.get("laya") if isinstance(raw.get("laya"), dict) else {}

    backend = str(raw.get("backend") or "logits").strip().lower()
    if backend not in ("logits", "decider_gguf", "laya", "rules"):
        backend = "logits"

    return {
        "enabled": bool(raw.get("enabled", True)),
        "backend": backend,
        "fallback_to_rules": bool(raw.get("fallback_to_rules", True)),
        "decider_gguf": {
            "enabled": bool(dec_raw.get("enabled", False)),
            "model_path": str(dec_raw.get("model_path") or "").strip(),
            "mmproj_path": str(dec_raw.get("mmproj_path") or "").strip(),
            "base_url": str(dec_raw.get("base_url") or "http://127.0.0.1:8083").strip().rstrip("/"),
            "ctx_size": int(dec_raw.get("ctx_size") or 4096),
            "idle_unload_sec": int(dec_raw.get("idle_unload_sec") or 0),
        },
        "laya": {
            "enabled": bool(laya_raw.get("enabled", False)),
            "endpoint_url": str(laya_raw.get("endpoint_url") or "").strip().rstrip("/"),
            "model_id": str(laya_raw.get("model_id") or "").strip(),
            "min_confidence": float(laya_raw.get("min_confidence", 0.55)),
        },
    }


def _probe_http(url: str, timeout: float = 0.6) -> bool:
    if not url:
        return False
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except Exception:
        return False


def _resolve_logits_endpoint(cfg: dict[str, Any], dcfg: dict[str, Any]) -> tuple[str, str, bool]:
    """
    Restituisce `(base_url, model_name, is_live)`.
    Non avvia mai processi pesanti automaticamente durante una chiamata di ranking interattiva
    (usa solo server già attivi, salvo `decider_gguf` esplicitamente abilitato con file valido).
    """
    ai_cfg = (cfg or {}).get("ai") or {}
    if str(ai_cfg.get("mode") or "") == "zero_ai":
        return "", "", False

    candidates: list[tuple[str, str]] = []
    dec = dcfg["decider_gguf"]
    if dec["enabled"] and dec["base_url"]:
        candidates.append((dec["base_url"], Path(dec["model_path"]).name if dec["model_path"] else "decider-2b-gguf"))

    models = (cfg or {}).get("models") or {}
    fast = models.get("fast") or {}
    if fast.get("base_url"):
        candidates.append((str(fast["base_url"]).rstrip("/"), str(fast.get("name") or "fast")))
    deep = models.get("deep") or {}
    if deep.get("base_url"):
        candidates.append((str(deep["base_url"]).rstrip("/"), str(deep.get("alias") or "deep")))
    if ai_cfg.get("base_url") and ai_cfg.get("provider") not in ("none", "ollama"):
        candidates.append((str(ai_cfg["base_url"]).rstrip("/"), str(ai_cfg.get("model") or "ai")))

    for url, model in candidates:
        if _probe_http(f"{url}/health", timeout=0.45) or _probe_http(f"{url}/v1/models", timeout=0.45):
            return url, model, True
    return (candidates[0][0], candidates[0][1], False) if candidates else ("", "", False)


def status(cfg: dict[str, Any] | None) -> dict[str, Any]:
    dcfg = get_config(cfg)
    ai_mode = str(((cfg or {}).get("ai") or {}).get("mode") or "local_pc")
    base_url, model_name, live = _resolve_logits_endpoint(cfg or {}, dcfg)
    dec = dcfg["decider_gguf"]
    dec_model_ok = bool(dec["model_path"]) and Path(dec["model_path"]).is_file()
    laya = dcfg["laya"]
    laya_ready = bool(laya["enabled"] and laya["endpoint_url"])

    if not dcfg["enabled"]:
        eff = "disabled"
    elif ai_mode == "zero_ai":
        eff = "rules (zero_ai)"
    elif dcfg["backend"] == "laya" and laya_ready:
        eff = "laya"
    elif dcfg["backend"] == "decider_gguf" and dec["enabled"] and (live or dec_model_ok):
        eff = "decider_gguf"
    elif dcfg["backend"] in ("logits", "decider_gguf") and live:
        eff = "logits"
    else:
        eff = "rules_fallback" if dcfg["fallback_to_rules"] else "unavailable"

    return {
        "ok": True,
        "enabled": dcfg["enabled"],
        "backend": dcfg["backend"],
        "effective_mode": eff,
        "fallback_to_rules": dcfg["fallback_to_rules"],
        "logits_endpoint": base_url,
        "logits_model": model_name,
        "logits_live": live,
        "decider_gguf": {
            "enabled": dec["enabled"],
            "model_exists": dec_model_ok,
            "base_url": dec["base_url"],
            "ctx_size": dec["ctx_size"],
            "idle_unload_sec": dec["idle_unload_sec"],
        },
        "laya": {
            "enabled": laya["enabled"],
            "configured": bool(laya["endpoint_url"]),
            "model_id": laya["model_id"],
            "min_confidence": laya["min_confidence"],
        },
    }


def _record_run(
    cfg: dict[str, Any] | None,
    task: str,
    kind: str,
    backend_used: str,
    candidate_count: int,
    confidence: float,
    fallback_used: bool,
    latency_ms: int,
) -> None:
    try:
        db_rel = ((cfg or {}).get("paths") or {}).get("db") or "data/state.db"
        db_path = mc.resolve_path(db_rel)
        if not db_path.parent.is_dir():
            return
        conn = sqlite3.connect(str(db_path), timeout=2.0)
        try:
            conn.executescript(DECISION_SCHEMA_SQL)
            conn.execute(
                """
                INSERT INTO decision_runs(
                    task, kind, backend_used, candidate_count, confidence,
                    fallback_used, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(task or "decision"),
                    str(kind),
                    str(backend_used),
                    int(candidate_count),
                    round(float(confidence), 4),
                    1 if fallback_used else 0,
                    int(latency_ms),
                    mc.utc_now_iso(),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def _ensure_decider_if_configured(cfg: dict[str, Any], dcfg: dict[str, Any]) -> tuple[str, str, bool]:
    """Avvia `decider_gguf` solo se esplicitamente abilitato e `model_path` esiste."""
    global _DECIDER_PROC, _DECIDER_OWNS, _DECIDER_LAST_USED
    dec = dcfg["decider_gguf"]
    if not (dec["enabled"] and dec["base_url"]):
        return _resolve_logits_endpoint(cfg, dcfg)
    if _probe_http(f"{dec['base_url']}/health", timeout=0.5) or _probe_http(f"{dec['base_url']}/v1/models", timeout=0.5):
        _DECIDER_LAST_USED = time.monotonic()
        return dec["base_url"], Path(dec["model_path"]).name or "decider-2b-gguf", True
    model_path = dec["model_path"]
    if not model_path or not Path(model_path).is_file():
        return _resolve_logits_endpoint(cfg, dcfg)

    exe = str(((cfg.get("models") or {}).get("fast") or {}).get("executable") or "llama-server").strip()
    if not exe:
        return _resolve_logits_endpoint(cfg, dcfg)

    port = dec["base_url"].split(":")[-1].split("/")[0] or "8083"
    with _DECIDER_LOCK:
        if _DECIDER_PROC is not None and _DECIDER_PROC.poll() is None:
            _DECIDER_LAST_USED = time.monotonic()
            return dec["base_url"], Path(model_path).name, True
        cmd = [exe, "serve-child", "-m", model_path, "--host", "127.0.0.1", "--port", port, "-c", str(dec["ctx_size"])]
        if dec["mmproj_path"] and Path(dec["mmproj_path"]).is_file():
            cmd += ["--mmproj", dec["mmproj_path"]]
        popen_kw: dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kw["creationflags"] = os_compat.subprocess_no_window_flag()
        try:
            _DECIDER_PROC = subprocess.Popen(cmd, **popen_kw)
            _DECIDER_OWNS = True
        except Exception:
            return _resolve_logits_endpoint(cfg, dcfg)

        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if _DECIDER_PROC.poll() is not None:
                break
            if _probe_http(f"{dec['base_url']}/health", timeout=0.5):
                _DECIDER_LAST_USED = time.monotonic()
                return dec["base_url"], Path(model_path).name, True
            time.sleep(0.35)
    return _resolve_logits_endpoint(cfg, dcfg)


def shutdown_owned_decider() -> None:
    """Termina solo l'eventuale PID `decider_gguf` avviato da `decision_engine.py`."""
    global _DECIDER_PROC, _DECIDER_OWNS
    with _DECIDER_LOCK:
        if _DECIDER_OWNS and _DECIDER_PROC is not None and _DECIDER_PROC.poll() is None:
            os_compat.kill_pid_tree(_DECIDER_PROC.pid)
        _DECIDER_PROC = None
        _DECIDER_OWNS = False


def _softmax(logprobs: dict[str, float]) -> dict[str, float]:
    if not logprobs:
        return {}
    mx = max(logprobs.values())
    exps = {k: math.exp(max(-30.0, min(0.0, v - mx))) for k, v in logprobs.items()}
    s = sum(exps.values()) or 1.0
    return {k: round(v / s, 4) for k, v in exps.items()}


def _call_logits(
    base_url: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    allowed_tokens: list[str],
    timeout: float = 8.0,
) -> tuple[dict[str, float], str]:
    """
    Chiama `/v1/chat/completions` con `logprobs: true`, `top_logprobs: 10`,
    `max_tokens: 1`, `temperature: 0.0`, `enable_thinking: false`.
    Restituisce `(prob_map, raw_token)`.
    """
    payload = {
        "model": model_name or "local",
        "stream": False,
        "temperature": 0.0,
        "max_tokens": 1,
        "logprobs": True,
        "top_logprobs": 10,
        "n_probs": 10,
        "enable_thinking": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        f"{base_url}/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))

    choices = data.get("choices") or []
    if not choices:
        return {}, ""
    c0 = choices[0]
    raw_tok = str(((c0.get("message") or {}).get("content")) or "").strip()
    allowed_upper = {t.upper(): t for t in allowed_tokens}
    lp_map: dict[str, float] = {}

    # Estrae top_logprobs compatibile OpenAI / llama.cpp
    lp_content = ((c0.get("logprobs") or {}).get("content")) or []
    if lp_content and isinstance(lp_content[0], dict):
        for entry in lp_content[0].get("top_logprobs") or []:
            tok = str(entry.get("token") or "").strip().upper()
            if tok in allowed_upper:
                key = allowed_upper[tok]
                val = float(entry.get("logprob", -10.0))
                if key not in lp_map or val > lp_map[key]:
                    lp_map[key] = val
    # Fallback se il modello ha risposto solo con il token secco
    if not lp_map and raw_tok.upper() in allowed_upper:
        lp_map[allowed_upper[raw_tok.upper()]] = 0.0

    probs = _softmax(lp_map)
    return probs, raw_tok


def _call_laya(laya_cfg: dict[str, Any], payload: dict[str, Any], timeout: float = 6.0) -> dict[str, Any] | None:
    if not (laya_cfg.get("enabled") and laya_cfg.get("endpoint_url")):
        return None
    body = dict(payload)
    if laya_cfg.get("model_id"):
        body["model_id"] = laya_cfg["model_id"]
    try:
        req = urllib.request.Request(
            laya_cfg["endpoint_url"],
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def _summarize_candidate(c: dict[str, Any], idx: int) -> str:
    label = CHOICE_LABELS[idx]
    title = str(c.get("title") or c.get("name") or c.get("id") or f"item_{idx+1}").strip()
    meta = str(c.get("meta") or c.get("summary") or c.get("genres") or "").strip()
    if isinstance(c.get("genres"), list):
        meta = ", ".join(str(g) for g in c["genres"][:4])
    sc = c.get("rule_score")
    sc_txt = f" [sql={sc:.2f}]" if isinstance(sc, (int, float)) else ""
    return f"{label}) {title}{(' — ' + meta[:120]) if meta else ''}{sc_txt}"


def _rule_rank_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scored = []
    for i, c in enumerate(candidates):
        base = c.get("rule_score")
        val = float(base) if isinstance(base, (int, float)) else float(len(candidates) - i)
        scored.append((val, i, c))
    scored.sort(key=lambda x: (-x[0], x[1]))
    mx = max((s[0] for s in scored), default=1.0) or 1.0
    mn = min((s[0] for s in scored), default=0.0)
    span = max(0.001, mx - mn)
    out = []
    for rank_idx, (val, _i, c) in enumerate(scored):
        conf = round(0.55 + 0.4 * ((val - mn) / span), 3) if len(scored) > 1 else 0.85
        item = dict(c)
        item["decision_rank"] = rank_idx + 1
        item["decision_confidence"] = conf
        item["decision_backend"] = "rules"
        out.append(item)
    return out


def decide_choice(
    cfg: dict[str, Any] | None,
    question: str,
    candidates: list[dict[str, Any]],
    context: str | None = None,
    task: str = "decision_choice",
) -> dict[str, Any]:
    t0 = time.monotonic()
    dcfg = get_config(cfg)
    pool = list(candidates or [])[:MAX_CANDIDATES]
    if not pool:
        return {"ok": False, "error": "empty_candidates", "backend_used": "none"}

    labels = [CHOICE_LABELS[i] for i in range(len(pool))]
    ranked_rules = _rule_rank_candidates(pool)

    # 1. Prova hook opzionale Laya
    if dcfg["enabled"] and dcfg["backend"] == "laya" and dcfg["laya"]["enabled"]:
        lres = _call_laya(dcfg["laya"], {"kind": "choice", "question": question, "context": context or "", "candidates": pool})
        if isinstance(lres, dict) and float(lres.get("confidence") or 0) >= dcfg["laya"]["min_confidence"]:
            lat = int((time.monotonic() - t0) * 1000)
            _record_run(cfg, task, "choice", "laya", len(pool), float(lres.get("confidence") or 0), False, lat)
            return {"ok": True, "backend_used": "laya", "fallback_used": False, "latency_ms": lat, **lres}

    # 2. Prova logits / decider_gguf
    if dcfg["enabled"] and dcfg["backend"] in ("logits", "decider_gguf"):
        base_url, model_name, live = (
            _ensure_decider_if_configured(cfg or {}, dcfg)
            if dcfg["backend"] == "decider_gguf"
            else _resolve_logits_endpoint(cfg or {}, dcfg)
        )
        if live and base_url:
            lines = "\n".join(_summarize_candidate(c, i) for i, c in enumerate(pool))
            sys_p = f"Rispondi con UNA SOLA lettera tra {', '.join(labels)}. Nessuna spiegazione."
            usr_p = f"Domanda: {question}\n" + (f"Contesto: {context}\n" if context else "") + f"Opzioni:\n{lines}"
            try:
                probs, _raw = _call_logits(base_url, model_name, sys_p, usr_p, labels)
                if probs:
                    best_lbl = max(probs.items(), key=lambda kv: kv[1])[0]
                    best_idx = labels.index(best_lbl)
                    conf = float(probs[best_lbl])
                    lat = int((time.monotonic() - t0) * 1000)
                    backend_used = "decider_gguf" if dcfg["backend"] == "decider_gguf" else "logits"
                    _record_run(cfg, task, "choice", backend_used, len(pool), conf, False, lat)
                    return {
                        "ok": True,
                        "backend_used": backend_used,
                        "fallback_used": False,
                        "choice_index": best_idx,
                        "choice_id": pool[best_idx].get("id"),
                        "choice_label": best_lbl,
                        "confidence": round(conf, 4),
                        "probabilities": probs,
                        "latency_ms": lat,
                    }
            except Exception:
                pass

    # 3. Fallback deterministico (sempre disponibile / zero_ai)
    lat = int((time.monotonic() - t0) * 1000)
    top = ranked_rules[0]
    top_idx = pool.index(next(c for c in pool if c.get("id") == top.get("id"))) if top.get("id") is not None else 0
    _record_run(cfg, task, "choice", "rules", len(pool), float(top["decision_confidence"]), True, lat)
    return {
        "ok": dcfg["fallback_to_rules"] or not dcfg["enabled"],
        "backend_used": "rules",
        "fallback_used": True,
        "choice_index": top_idx,
        "choice_id": top.get("id"),
        "choice_label": labels[top_idx],
        "confidence": top["decision_confidence"],
        "latency_ms": lat,
        "reason": "rules_fallback",
    }


def decide_score(
    cfg: dict[str, Any] | None,
    question: str,
    candidate: dict[str, Any],
    scale: tuple[int, int] = (1, 5),
    context: str | None = None,
    task: str = "decision_score",
) -> dict[str, Any]:
    t0 = time.monotonic()
    dcfg = get_config(cfg)
    lo, hi = int(scale[0]), int(scale[1])
    labels = [str(n) for n in range(lo, hi + 1)]

    if dcfg["enabled"] and dcfg["backend"] in ("logits", "decider_gguf"):
        base_url, model_name, live = _resolve_logits_endpoint(cfg or {}, dcfg)
        if live and base_url:
            sys_p = f"Rispondi con UN SOLO numero intero da {lo} a {hi}. Nessuna spiegazione."
            usr_p = f"Domanda: {question}\n" + (f"Contesto: {context}\n" if context else "") + f"Candidato: {_summarize_candidate(candidate, 0)}"
            try:
                probs, _raw = _call_logits(base_url, model_name, sys_p, usr_p, labels)
                if probs:
                    exp_score = sum(float(k) * float(v) for k, v in probs.items())
                    conf = max(probs.values())
                    lat = int((time.monotonic() - t0) * 1000)
                    _record_run(cfg, task, "score", dcfg["backend"], 1, float(conf), False, lat)
                    return {
                        "ok": True,
                        "backend_used": dcfg["backend"],
                        "fallback_used": False,
                        "score": round(exp_score, 2),
                        "confidence": round(float(conf), 4),
                        "distribution": probs,
                        "latency_ms": lat,
                    }
            except Exception:
                pass

    lat = int((time.monotonic() - t0) * 1000)
    rs = candidate.get("rule_score")
    fallback_score = round(max(lo, min(hi, float(rs))) if isinstance(rs, (int, float)) and lo <= rs <= hi else (lo + hi) / 2.0, 2)
    _record_run(cfg, task, "score", "rules", 1, 0.55, True, lat)
    return {
        "ok": True,
        "backend_used": "rules",
        "fallback_used": True,
        "score": fallback_score,
        "confidence": 0.55,
        "distribution": {},
        "latency_ms": lat,
    }


def decide_noul(
    cfg: dict[str, Any] | None,
    question: str,
    candidate: dict[str, Any],
    context: str | None = None,
    task: str = "decision_noul",
) -> dict[str, Any]:
    t0 = time.monotonic()
    dcfg = get_config(cfg)

    if dcfg["enabled"] and dcfg["backend"] in ("logits", "decider_gguf"):
        base_url, model_name, live = _resolve_logits_endpoint(cfg or {}, dcfg)
        if live and base_url:
            sys_p = "Rispondi SOLO con 'SI' oppure 'NO'."
            usr_p = f"Domanda: {question}\n" + (f"Contesto: {context}\n" if context else "") + f"Candidato: {_summarize_candidate(candidate, 0)}"
            try:
                probs, _raw = _call_logits(base_url, model_name, sys_p, usr_p, ["SI", "NO"])
                if probs:
                    p_yes = float(probs.get("SI", 0.0))
                    ans = "si" if p_yes >= 0.5 else "no"
                    conf = max(p_yes, 1.0 - p_yes)
                    lat = int((time.monotonic() - t0) * 1000)
                    _record_run(cfg, task, "noul", dcfg["backend"], 1, conf, False, lat)
                    return {
                        "ok": True,
                        "backend_used": dcfg["backend"],
                        "fallback_used": False,
                        "answer": ans,
                        "prob_yes": round(p_yes, 4),
                        "confidence": round(conf, 4),
                        "latency_ms": lat,
                    }
            except Exception:
                pass

    lat = int((time.monotonic() - t0) * 1000)
    rs = candidate.get("rule_score")
    p_yes = 0.7 if (isinstance(rs, (int, float)) and rs >= 1.0) else 0.5
    _record_run(cfg, task, "noul", "rules", 1, p_yes, True, lat)
    return {
        "ok": True,
        "backend_used": "rules",
        "fallback_used": True,
        "answer": "si" if p_yes >= 0.5 else "no",
        "prob_yes": p_yes,
        "confidence": p_yes,
        "latency_ms": lat,
    }


def rank_candidates(
    cfg: dict[str, Any] | None,
    question: str,
    candidates: list[dict[str, Any]],
    context: str | None = None,
    top_k: int = 5,
    task: str = "decision_rank",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Stadio 2 sui candidati già filtrati da SQL (max 30).
    Promuove in cima il candidato preferito dai logits/Laya mantenendo intatto il fallback deterministico.
    """
    t0 = time.monotonic()
    pool = list(candidates or [])[:MAX_CANDIDATES]
    if not pool:
        return [], {"backend": "none", "fallback_used": True, "candidate_count": 0, "latency_ms": 0}

    choice = decide_choice(cfg, question, pool, context=context, task=task)
    ranked = _rule_rank_candidates(pool)
    if not choice.get("fallback_used") and choice.get("choice_index") is not None:
        idx = int(choice["choice_index"])
        if 0 <= idx < len(pool):
            winner = dict(pool[idx])
            winner["decision_confidence"] = choice.get("confidence", 0.0)
            winner["decision_backend"] = choice.get("backend_used", "logits")
            rest = [c for j, c in enumerate(ranked) if c.get("id") != winner.get("id")]
            ordered = [winner] + rest
            for k, item in enumerate(ordered):
                item["decision_rank"] = k + 1
            ranked = ordered

    meta = {
        "backend": choice.get("backend_used", "rules"),
        "fallback_used": bool(choice.get("fallback_used", True)),
        "candidate_count": len(pool),
        "top_confidence": choice.get("confidence", 0.0),
        "latency_ms": int((time.monotonic() - t0) * 1000),
    }
    return ranked[: max(1, int(top_k))], meta


def test_engine(cfg: dict[str, Any] | None) -> dict[str, Any]:
    sample = [
        {"id": 1, "title": "Pasta rapida al pesto", "meta": "15 min, italiana", "rule_score": 2.4},
        {"id": 2, "title": "Ramen miso fatto in casa", "meta": "40 min, giapponese", "rule_score": 1.8},
        {"id": 3, "title": "Insalata di ceci e tonno", "meta": "10 min, veloce", "rule_score": 2.1},
    ]
    res = decide_choice(cfg, "Quale piatto è più rapido e leggero?", sample, task="decision_selftest")
    return {"status": status(cfg), "selftest_choice": res}
