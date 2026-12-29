"""
AppHub / MorningAI — Motore di regole locali no-code `Se X -> Y` (`rules_engine.py`).
Solo Python 3 stdlib, persistito in `<DATA_DIR>/local_rules.json`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import morning_core as mc

DEFAULT_RULES: list[dict[str, Any]] = [
    {
        "id": "cena_fuori",
        "label": "Calendario 'Cena fuori'",
        "description": "Salta il suggerimento cena in Cucina e pre-imposta smart_casual in Armadio.",
        "enabled": True,
        "trigger_event": "calendar_event",
        "actions": [{"target": "cucina_dispensa", "effect": "skip_dinner"}, {"target": "armadio", "effect": "preset_smart_casual"}],
    },
    {
        "id": "meteo_pioggia",
        "label": "Meteo pioggia",
        "description": "Spinge piatti caldi in Cucina e dà priorità ai task indoor.",
        "enabled": True,
        "trigger_event": "weather_update",
        "actions": [{"target": "cucina_dispensa", "effect": "prefer_warm_dishes"}, {"target": "menu", "effect": "prefer_indoor"}],
    },
    {
        "id": "palestra_pesante",
        "label": "Allenamento pesante Palestra",
        "description": "Spinge focus proteico in Cucina e suggerisce energia Scarica.",
        "enabled": True,
        "trigger_event": "workout_heavy",
        "actions": [{"target": "cucina_dispensa", "effect": "prefer_high_protein"}, {"target": "oggi", "effect": "suggest_energy_scarico"}],
    },
    {
        "id": "budget_alto",
        "label": "Spese > 80% budget",
        "description": "Spinge ricette basso budget e svuota-frigo.",
        "enabled": True,
        "trigger_event": "budget_alert",
        "actions": [{"target": "cucina_dispensa", "effect": "prefer_low_budget"}],
    },
    {
        "id": "solo_lettura_llm",
        "label": "Solo lettura / batteria bassa",
        "description": "Blocca l'avvio automatico dell'LLM locale.",
        "enabled": True,
        "trigger_event": "battery_low",
        "actions": [{"target": "compute_policy", "effect": "force_algo_only"}],
    },
]


def _rules_file() -> Path:
    return mc.DATA_DIR / "local_rules.json"


def load_rules() -> list[dict[str, Any]]:
    p = _rules_file()
    if p.is_file():
        try:
            saved = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(saved, list) and saved:
                return saved
        except Exception:
            pass
    return [dict(r) for r in DEFAULT_RULES]


def save_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    p = _rules_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rules, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return rules


def toggle_rule(rule_id: str, enabled: bool) -> dict[str, Any]:
    rules = load_rules()
    found = False
    for r in rules:
        if r.get("id") == rule_id:
            r["enabled"] = bool(enabled)
            found = True
    if not found:
        return {"ok": False, "error": "rule_not_found"}
    save_rules(rules)
    return {"ok": True, "rules": rules}


def evaluate_event(event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    pl = payload or {}
    rules = load_rules()
    triggered: list[dict[str, Any]] = []
    ev = str(event_type or "").strip().lower()
    for r in rules:
        if not r.get("enabled"):
            continue
        rid = r.get("id")
        match = False
        if rid == "cena_fuori" and ev == "calendar_event" and "cena fuori" in str(pl.get("title") or "").lower():
            match = True
        elif rid == "meteo_pioggia" and ev == "weather_update" and (pl.get("rain_prob_pct", 0) >= 60 or pl.get("rain") is True):
            match = True
        elif rid == "palestra_pesante" and ev == "workout_heavy":
            match = True
        elif rid == "budget_alto" and ev == "budget_alert" and float(pl.get("budget_pct") or 0) >= 80.0:
            match = True
        elif rid == "solo_lettura_llm" and ev in ("battery_low", "read_only") and pl.get("active", True):
            match = True
        if match:
            triggered.append({"rule_id": rid, "label": r["label"], "actions": r.get("actions") or []})
    return {"ok": True, "event_type": ev, "triggered": triggered}
