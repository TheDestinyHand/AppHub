"""
MorningAI v2 — Registry modulare a plugin isolati.

Ogni modulo espone:
- `MODULE_KEY`: chiave in `config.json["modules"]` (se spenta, viene saltato)
- `run(ctx) -> list[dict]`: restituisce una lista di schede conformi a `make_card()`

Per riparare, disabilitare o rimuovere una funzione basta intervenire sul singolo
file del modulo o sul flag in `config.json`, senza toccare gli altri moduli.
"""

from __future__ import annotations

import importlib
import traceback
from dataclasses import dataclass, field
from typing import Any

import morning_core as mc


@dataclass
class ModuleContext:
    cfg: dict[str, Any]
    prefs: dict[str, Any]
    conn: Any
    llm: Any
    dry_run: bool = False
    no_news_day: bool = False
    force_audit: bool = False
    force_monthly: bool = False
    today: str = field(default_factory=mc.local_today_str)
    # Contenitore condiviso per export verso `data/latest_digest.json`
    exports: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)

    def enabled(self, module_key: str) -> bool:
        return mc.is_module_enabled(self.cfg, self.prefs, module_key)


# Ordine deterministico di esecuzione (ogni voce è rimovibile singolarmente)
DEFAULT_MODULES = [
    ("chiacchiere", "morning_modules.chiacchiere"),
    ("radar", "morning_modules.radar"),
    ("tutor", "morning_modules.tutor"),
    ("projects", "morning_modules.projects"),
    ("menu_day", "morning_modules.menu_day"),
    ("wellness_culture", "morning_modules.wellness_culture"),
    ("skills", "morning_modules.skills"),
    ("project_connections", "morning_modules.project_connections"),
    ("hygiene_reports", "morning_modules.hygiene_reports"),
]


def run_registered_modules(
    ctx: ModuleContext,
    module_specs: list[tuple[str, str]] | None = None,
    preempt_check=None,
) -> list[dict[str, Any]]:
    """
    Esegue ogni modulo in isolamento. Se un modulo va in errore, registra il
    guasto in `ctx.errors` e lascia proseguire tutti gli altri.
    """
    cards: list[dict[str, Any]] = []
    specs = module_specs or DEFAULT_MODULES

    for name, dotted_path in specs:
        if preempt_check is not None and preempt_check():
            ctx.exports.setdefault("preempted_before", []).append(name)
            break
        try:
            mod = importlib.import_module(dotted_path)
            mod_cards = mod.run(ctx) or []
            cards.extend(mod_cards)
        except Exception as exc:
            ctx.errors.append(
                {
                    "module": name,
                    "error": str(exc),
                    "traceback": traceback.format_exc(limit=4),
                }
            )
    return cards
