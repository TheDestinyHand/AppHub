"""
Motore GPS (Goal -> Plan -> System) per AppHub.
Traduce un Goal utente ('fast' | 'balanced' | 'quality') e un eventuale override
('none' | 'algo_only' | 'android_phone' | 'pc_local') in un piano eseguibile
device-aware ('pc_host' vs 'android_termux').
100% Python stdlib, zero chiamate bloccanti quando probe=False.
"""

from __future__ import annotations

import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import ai_provider
import os_compat

VALID_GOALS = ("fast", "balanced", "quality")
VALID_OVERRIDES = ("none", "algo_only", "android_phone", "pc_local")

GOAL_LABELS = {
    "fast": "Veloce / Risparmio",
    "balanced": "Bilanciato",
    "quality": "Qualità massima",
}

_gps_lock = threading.Lock()
_gps_history: list[dict[str, Any]] = []


def record_gps_event(
    goal: str,
    engine_chosen: str,
    outcome: str = "ok",
    duration_ms: int = 0,
    note: str = "",
) -> dict[str, Any]:
    evt = {
        "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "goal": str(goal or "balanced"),
        "engine": str(engine_chosen or "algo"),
        "outcome": str(outcome or "ok"),
        "duration_ms": max(0, int(duration_ms or 0)),
        "note": str(note or "")[:140],
    }
    with _gps_lock:
        _gps_history.append(evt)
        if len(_gps_history) > 10:
            del _gps_history[:-10]
    return evt


def get_gps_history() -> list[dict[str, Any]]:
    with _gps_lock:
        return list(reversed(_gps_history))


def _quick_get(url: str, timeout: float = 1.2) -> bool:
    try:
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "AppHub-GPS/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= getattr(r, "status", 200) < 400
    except Exception:
        return False


def _free_ram_gb() -> float | None:
    try:
        if hasattr(os_compat, "get_ram_info"):
            info = os_compat.get_ram_info() or {}
            v = info.get("free_gb")
            return float(v) if v is not None else None
    except Exception:
        pass
    return None


def _engine_display(eng: str) -> str:
    return {
        "pc_local": "PC Locale",
        "android_phone": "Telefono",
        "algo": "Algoritmo",
        "algo_only": "Algoritmo",
    }.get(eng, eng)


def resolve_gps_plan(
    goal: str | None = None,
    override: str | None = None,
    cfg: dict[str, Any] | None = None,
    probe: bool = False,
    runtime_role: str | None = None,
) -> dict[str, Any]:
    """
    Traduce (goal, override, cfg, runtime_role) in un piano completo GPS:
    goal, goal_label, override, runtime_role, primary_engine, fallback_chain,
    via_sync_delegate, explanation_it, pill_label, pc_sync_configured, free_ram_gb.
    """
    cfg = cfg or {}
    role = runtime_role or ai_provider.get_runtime_role()
    g = str(goal or "balanced").strip().lower()
    if g not in VALID_GOALS:
        g = "balanced"
    ov = str(override or "none").strip().lower()
    if ov not in VALID_OVERRIDES:
        ov = "none"

    sync_url = ai_provider._get_pc_sync_url(cfg)
    pc_sync_configured = bool(sync_url)
    free_ram = _free_ram_gb()

    pc_alive = False
    ap_alive = False
    if probe:
        if role == "pc_host":
            fast_u = str(((cfg.get("models") or {}).get("fast") or {}).get("base_url") or "http://127.0.0.1:8082").rstrip("/")
            if ".ts.net" in fast_u.lower() or ":11434" in fast_u:
                fast_u = "http://127.0.0.1:8082"
            pc_alive = _quick_get(f"{fast_u}/v1/models", timeout=1.2)
            ap_alive = False
        else:
            ap_alive = _quick_get("http://127.0.0.1:8082/v1/models", timeout=1.2)
            if pc_sync_configured:
                pc_alive = _quick_get(f"{sync_url}/api/v1/health", timeout=1.5)

    via_sync_delegate = False
    explanation_it = ""
    fallback_chain: list[str] = []
    primary = "algo"

    # 1. Override manuale (modalità Esperto)
    if ov == "algo_only":
        primary = "algo"
        fallback_chain = ["algo"]
        explanation_it = "Override manuale attivo: uso solo Algoritmo locale (zero LLM, risposta immediata)."
        pill = "⚡ Manuale · Algo"
    elif ov == "pc_local":
        primary = "pc_local"
        if role == "android_termux":
            via_sync_delegate = True
            fallback_chain = ["pc_local", "algo"]
            explanation_it = (
                "Override manuale: delego a PC Locale tramite Sync, con fallback su Algoritmo."
                if pc_sync_configured
                else "Override manuale su PC Locale, ma pc_sync.base_url non è ancora configurato."
            )
            pill = "🎯 Sync → PC"
        else:
            fallback_chain = ["pc_local", "algo"]
            explanation_it = "Override manuale: uso PC Locale (llama.exe on-demand su 127.0.0.1:8082)."
            pill = "🎯 Manuale · PC"
    elif ov == "android_phone":
        primary = "android_phone"
        fallback_chain = ["android_phone", "algo"]
        if role == "pc_host":
            explanation_it = "Override su Telefono (Termux): non raggiungibile direttamente dal PC; usalo dall'app sul telefono."
            pill = "📱 Termux (remoto)"
        else:
            explanation_it = "Override manuale: uso il modello locale su Telefono (Termux 127.0.0.1:8082)."
            pill = "✨ Manuale · Termux"
    # 2. Automatico dal Goal
    elif g == "fast":
        primary = "algo"
        fallback_chain = ["algo"]
        explanation_it = "Modalità Veloce: uso Algoritmo immediato (zero attese LLM, zero batteria)."
        pill = "⚡ Veloce · Algo"
    elif g == "balanced":
        if role == "pc_host":
            primary = "pc_local" if (pc_alive or not probe) else "algo"
            fallback_chain = ["pc_local", "algo"]
            explanation_it = (
                "Sei sul PC: uso PC Locale (llama.exe), se non risponde ripiego su Algoritmo."
                if primary == "pc_local"
                else "Sei sul PC e llama.exe è spento: ripiego subito su Algoritmo per restare veloce."
            )
            pill = "🎯 Auto → PC" if primary == "pc_local" else "🎯 Auto · Algo"
        else:
            if pc_sync_configured and (pc_alive or not probe):
                primary = "pc_local"
                via_sync_delegate = True
                fallback_chain = ["pc_local", "android_phone", "algo"]
                explanation_it = "Sei sul telefono e il PC Sync è configurato: delego a PC Locale, se cade ripiego su Telefono poi Algoritmo."
                pill = "🎯 Auto → PC"
            elif ap_alive:
                primary = "android_phone"
                fallback_chain = ["android_phone", "algo"]
                explanation_it = "PC offline: uso il modello locale su Telefono (Termux), con fallback su Algoritmo."
                pill = "🎯 Auto · Termux"
            else:
                primary = "algo"
                fallback_chain = ["android_phone", "algo"]
                explanation_it = "Nessun LLM pronto in questo momento: uso Algoritmo immediato (puoi attivare Termux o accendere il PC)."
                pill = "🎯 Auto · Algo"
    else:  # quality
        if role == "pc_host":
            primary = "pc_local"
            fallback_chain = ["pc_local", "algo"]
            explanation_it = "Qualità massima su PC: avvio PC Locale (llama.exe on-demand con fallback RAM) e ripiego su Algoritmo solo se fallisce."
            pill = "✨ Qualità · PC"
        else:
            if pc_sync_configured:
                primary = "pc_local"
                via_sync_delegate = True
                fallback_chain = ["pc_local", "android_phone", "algo"]
                explanation_it = "Qualità massima da telefono: delego a PC Locale (con avvio on-demand), poi Telefono (Termux), ultimo paracadute Algoritmo."
                pill = "✨ Qualità → PC"
            else:
                primary = "android_phone"
                fallback_chain = ["android_phone", "algo"]
                explanation_it = "Qualità massima solo telefono: uso il modello locale Termux (127.0.0.1:8082), ultimo paracadute Algoritmo."
                pill = "✨ Qualità · Termux"

    return {
        "goal": g,
        "goal_label": GOAL_LABELS[g],
        "override": ov,
        "runtime_role": role,
        "primary_engine": primary,
        "primary_engine_label": _engine_display(primary),
        "fallback_chain": fallback_chain,
        "fallback_chain_label": " → ".join(_engine_display(x) for x in fallback_chain),
        "via_sync_delegate": via_sync_delegate,
        "explanation_it": explanation_it,
        "pill_label": pill,
        "pc_sync_configured": pc_sync_configured,
        "free_ram_gb": free_ram,
        "probed": bool(probe),
        "pc_alive": pc_alive if probe else None,
        "phone_alive": ap_alive if probe else None,
    }
