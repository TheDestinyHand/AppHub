"""
Plugin autonomo `palestra` — Catalogo muscoli SVG, Schede/Routine con mappa muscoli,
Peso kg, Grafici SVG Analytics, Dieta collegata a `cucina_dispensa` e Coach RAG locale.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_llm
import morning_plugins

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("palestra_seed", str(_HERE / "seed_data.py"))
seed_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_data)

WEIGHTED_EQUIPMENT = {"bilanciere", "manubri", "macchine", "cavi", "kettlebell"}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS muscles (
    id TEXT PRIMARY KEY,
    name_it TEXT NOT NULL,
    side TEXT NOT NULL,
    grp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS equipment (
    id TEXT PRIMARY KEY,
    name_it TEXT NOT NULL,
    context TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exercises (
    id TEXT PRIMARY KEY,
    name_it TEXT NOT NULL,
    primary_muscle_id TEXT NOT NULL,
    secondary_muscles_json TEXT NOT NULL DEFAULT '[]',
    equipment_required_json TEXT NOT NULL DEFAULT '[]',
    environment_tags_json TEXT NOT NULL DEFAULT '[]',
    difficulty TEXT NOT NULL DEFAULT 'base',
    instructions_it TEXT NOT NULL DEFAULT '',
    common_mistakes_it TEXT NOT NULL DEFAULT '',
    cues_it TEXT NOT NULL DEFAULT '',
    movement_pattern TEXT NOT NULL DEFAULT 'push_horizontal',
    illustration_key TEXT NOT NULL DEFAULT '',
    requires_weight INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS user_equipment (
    equipment_id TEXT PRIMARY KEY,
    owned INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS workouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workout_date TEXT NOT NULL UNIQUE,
    env TEXT NOT NULL DEFAULT 'palestra',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workout_sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workout_id INTEGER NOT NULL,
    exercise_id TEXT NOT NULL,
    reps INTEGER NOT NULL,
    weight_kg REAL NOT NULL DEFAULT 0,
    rir_rpe TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY(workout_id) REFERENCES workouts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS coach_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_prompt TEXT NOT NULL,
    input_json TEXT NOT NULL,
    output_json TEXT NOT NULL,
    model_used TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workout_plans (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    env TEXT NOT NULL DEFAULT 'palestra',
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workout_plan_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL,
    item_order INTEGER NOT NULL DEFAULT 1,
    exercise_id TEXT NOT NULL,
    sets INTEGER NOT NULL DEFAULT 3,
    reps TEXT NOT NULL DEFAULT '8-12',
    target_weight_kg REAL NOT NULL DEFAULT 0,
    FOREIGN KEY(plan_id) REFERENCES workout_plans(id) ON DELETE CASCADE,
    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS diet_targets (
    day_type TEXT PRIMARY KEY,
    kcal_target INTEGER NOT NULL,
    protein_target INTEGER NOT NULL,
    carbs_target INTEGER NOT NULL,
    fat_target INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS diet_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date TEXT NOT NULL,
    day_type TEXT NOT NULL DEFAULT 'on',
    meal_type TEXT NOT NULL DEFAULT 'pranzo',
    recipe_id TEXT DEFAULT NULL,
    title TEXT NOT NULL,
    servings REAL NOT NULL DEFAULT 1,
    kcal REAL NOT NULL DEFAULT 0,
    protein_g REAL NOT NULL DEFAULT 0,
    carbs_g REAL NOT NULL DEFAULT 0,
    fat_g REAL NOT NULL DEFAULT 0,
    cost_eur REAL NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'manuale',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS body_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    measured_at TEXT NOT NULL,
    weight_kg REAL NOT NULL,
    waist_cm REAL DEFAULT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _init_and_seed(conn) -> None:
    conn.executescript(SCHEMA_SQL)
    ex_cols = {r["name"] for r in conn.execute("PRAGMA table_info(exercises)").fetchall()}
    if "movement_pattern" not in ex_cols:
        conn.execute("ALTER TABLE exercises ADD COLUMN movement_pattern TEXT NOT NULL DEFAULT 'push_horizontal'")
    if "illustration_key" not in ex_cols:
        conn.execute("ALTER TABLE exercises ADD COLUMN illustration_key TEXT NOT NULL DEFAULT ''")
    if "requires_weight" not in ex_cols:
        conn.execute("ALTER TABLE exercises ADD COLUMN requires_weight INTEGER NOT NULL DEFAULT 0")

    conn.executemany("INSERT OR IGNORE INTO muscles(id, name_it, side, grp) VALUES (?, ?, ?, ?)", seed_data.MUSCLES)
    conn.executemany("INSERT OR IGNORE INTO equipment(id, name_it, context) VALUES (?, ?, ?)", seed_data.EQUIPMENT)
    if conn.execute("SELECT COUNT(*) FROM user_equipment").fetchone()[0] == 0:
        for eid in ("corpo_libero", "manubri", "elastici"):
            conn.execute("INSERT OR IGNORE INTO user_equipment(equipment_id, owned) VALUES (?, 1)", (eid,))

    # Target Dieta default (ON / OFF)
    conn.execute("INSERT OR IGNORE INTO diet_targets(day_type, kcal_target, protein_target, carbs_target, fat_target) VALUES ('on', 2400, 160, 280, 70)")
    conn.execute("INSERT OR IGNORE INTO diet_targets(day_type, kcal_target, protein_target, carbs_target, fat_target) VALUES ('off', 2000, 150, 200, 65)")

    for ex in seed_data.EXERCISES:
        eid, name_it, prim, sec, eq_req, envs, diff, instr, mistakes, cues = ex[:10]
        mpat = ex[10] if len(ex) > 10 else "push_horizontal"
        ikey = ex[11] if len(ex) > 11 else eid
        req_w = 1 if any(e in WEIGHTED_EQUIPMENT for e in eq_req) else 0
        conn.execute(
            """
            INSERT INTO exercises(
                id, name_it, primary_muscle_id, secondary_muscles_json,
                equipment_required_json, environment_tags_json, difficulty,
                instructions_it, common_mistakes_it, cues_it,
                movement_pattern, illustration_key, requires_weight
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name_it=excluded.name_it,
                primary_muscle_id=excluded.primary_muscle_id,
                secondary_muscles_json=excluded.secondary_muscles_json,
                equipment_required_json=excluded.equipment_required_json,
                environment_tags_json=excluded.environment_tags_json,
                difficulty=excluded.difficulty,
                instructions_it=excluded.instructions_it,
                common_mistakes_it=excluded.common_mistakes_it,
                cues_it=excluded.cues_it,
                movement_pattern=excluded.movement_pattern,
                illustration_key=excluded.illustration_key,
                requires_weight=excluded.requires_weight
            """,
            (
                eid, name_it, prim,
                json.dumps(sec, ensure_ascii=False),
                json.dumps(eq_req, ensure_ascii=False),
                json.dumps(envs, ensure_ascii=False),
                diff, instr, mistakes, cues, mpat, ikey, req_w,
            ),
        )
    conn.commit()


def _get_owned_equipment(conn) -> set[str]:
    rows = conn.execute("SELECT equipment_id FROM user_equipment WHERE owned=1").fetchall()
    owned = {r["equipment_id"] for r in rows}
    owned.add("corpo_libero")
    return owned


def _last_weights_map(conn) -> dict[str, float]:
    rows = conn.execute(
        """
        SELECT exercise_id, weight_kg FROM workout_sets
        WHERE id IN (SELECT MAX(id) FROM workout_sets GROUP BY exercise_id)
        """
    ).fetchall()
    return {r["exercise_id"]: float(r["weight_kg"] or 0) for r in rows}


def _filter_exercises(conn, env: str, muscle_id: str | None = None) -> list[dict[str, Any]]:
    owned = _get_owned_equipment(conn)
    last_w = _last_weights_map(conn)
    rows = conn.execute("SELECT * FROM exercises ORDER BY name_it ASC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        sec = json.loads(d.pop("secondary_muscles_json") or "[]")
        eq_req = json.loads(d.pop("equipment_required_json") or "[]")
        envs = json.loads(d.pop("environment_tags_json") or "[]")
        d["secondary_muscles"] = sec
        d["equipment_required"] = eq_req
        d["environment_tags"] = envs
        d["requires_weight"] = bool(d.get("requires_weight"))
        d["last_weight_kg"] = last_w.get(d["id"], 0.0)

        if env == "corpo_libero":
            if eq_req != ["corpo_libero"]:
                continue
        elif env == "casa":
            if not all(e in owned for e in eq_req):
                continue

        if muscle_id:
            if d["primary_muscle_id"] == muscle_id:
                d["match_role"] = "primario"
            elif muscle_id in sec:
                d["match_role"] = "secondario"
            else:
                continue
        out.append(d)
    if muscle_id:
        out.sort(key=lambda x: (0 if x.get("match_role") == "primario" else 1, x["name_it"]))
    return out


def _compute_recovery_and_stats(conn) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cut_48h = (now - timedelta(hours=48)).replace(microsecond=0).isoformat()
    cut_7d = (now - timedelta(days=7)).strftime("%Y-%m-%d")

    ex_map = {r["id"]: r["primary_muscle_id"] for r in conn.execute("SELECT id, primary_muscle_id FROM exercises").fetchall()}
    recent_sets = conn.execute(
        "SELECT exercise_id, reps, weight_kg, created_at FROM workout_sets WHERE created_at >= ?",
        (cut_48h,),
    ).fetchall()
    fatigued_counts: dict[str, int] = {}
    for s in recent_sets:
        m = ex_map.get(s["exercise_id"])
        if m:
            fatigued_counts[m] = fatigued_counts.get(m, 0) + 1

    recovery = {}
    for m_id, _, _, _ in seed_data.MUSCLES:
        cnt = fatigued_counts.get(m_id, 0)
        recovery[m_id] = "affaticato" if cnt >= 3 else ("recupero" if cnt >= 1 else "riposato")

    week_rows = conn.execute(
        """
        SELECT ws.exercise_id, e.name_it, e.primary_muscle_id, ws.reps, ws.weight_kg
        FROM workout_sets ws
        JOIN workouts w ON w.id = ws.workout_id
        JOIN exercises e ON e.id = ws.exercise_id
        WHERE w.workout_date >= ?
        """,
        (cut_7d,),
    ).fetchall()

    weekly_sets_by_muscle: dict[str, int] = {}
    best_e1rm: dict[str, dict[str, Any]] = {}
    for r in week_rows:
        m = r["primary_muscle_id"]
        weekly_sets_by_muscle[m] = weekly_sets_by_muscle.get(m, 0) + 1
        w = float(r["weight_kg"] or 0)
        reps = int(r["reps"] or 0)
        if w > 0 and reps > 0:
            e1rm = round(w * (1.0 + reps / 30.0), 1)
            prev = best_e1rm.get(r["exercise_id"])
            if not prev or e1rm > prev["e1rm"]:
                best_e1rm[r["exercise_id"]] = {"name": r["name_it"], "e1rm": e1rm, "weight_kg": w, "reps": reps}

    last_w = conn.execute("SELECT workout_date FROM workouts ORDER BY workout_date DESC LIMIT 1").fetchone()
    days_ago = None
    if last_w:
        try:
            d0 = datetime.strptime(last_w["workout_date"], "%Y-%m-%d").date()
            days_ago = (datetime.now().date() - d0).days
        except ValueError:
            days_ago = None

    return {
        "recovery": recovery,
        "weekly_sets_by_muscle": weekly_sets_by_muscle,
        "weekly_total_sets": len(week_rows),
        "days_since_last_workout": days_ago,
        "top_e1rm": sorted(best_e1rm.values(), key=lambda x: x["e1rm"], reverse=True)[:5],
    }


def _enrich_plan(conn, plan_row) -> dict[str, Any]:
    p = dict(plan_row)
    items_rows = conn.execute(
        """
        SELECT pi.*, e.name_it, e.primary_muscle_id, e.secondary_muscles_json, e.requires_weight
        FROM workout_plan_items pi
        JOIN exercises e ON e.id = pi.exercise_id
        WHERE pi.plan_id=?
        ORDER BY pi.item_order ASC, pi.id ASC
        """,
        (p["id"],),
    ).fetchall()
    last_w = _last_weights_map(conn)
    primary_sets: dict[str, int] = {}
    secondary_sets: dict[str, int] = {}
    items = []
    for r in items_rows:
        sec = json.loads(r["secondary_muscles_json"] or "[]")
        s_cnt = int(r["sets"] or 3)
        pm = r["primary_muscle_id"]
        primary_sets[pm] = primary_sets.get(pm, 0) + s_cnt
        for sm in sec:
            if sm != pm:
                secondary_sets[sm] = secondary_sets.get(sm, 0) + s_cnt
        items.append({
            "id": r["id"],
            "item_order": r["item_order"],
            "exercise_id": r["exercise_id"],
            "name_it": r["name_it"],
            "primary_muscle_id": pm,
            "secondary_muscles": sec,
            "requires_weight": bool(r["requires_weight"]),
            "sets": s_cnt,
            "reps": r["reps"],
            "target_weight_kg": float(r["target_weight_kg"] or last_w.get(r["exercise_id"], 0.0)),
        })
    p["items"] = items
    p["muscle_map"] = {
        "primary_sets": primary_sets,
        "secondary_sets": secondary_sets,
    }
    return p


def _compute_analytics(conn, exercise_id: str | None = None) -> dict[str, Any]:
    cut_7d = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    rows = conn.execute(
        """
        SELECT w.workout_date, ws.exercise_id, e.name_it, e.primary_muscle_id, ws.reps, ws.weight_kg
        FROM workout_sets ws
        JOIN workouts w ON w.id = ws.workout_id
        JOIN exercises e ON e.id = ws.exercise_id
        ORDER BY w.workout_date ASC, ws.id ASC
        """
    ).fetchall()

    by_ex_date: dict[str, dict[str, dict[str, Any]]] = {}
    ex_names: dict[str, str] = {}
    weekly_vol: dict[str, dict[str, float]] = {}

    for r in rows:
        eid = r["exercise_id"]
        ex_names[eid] = r["name_it"]
        dt = r["workout_date"]
        w = float(r["weight_kg"] or 0.0)
        reps = int(r["reps"] or 0)
        vol = round(reps * (w if w > 0 else 1.0), 1)
        e1rm = round(w * (1.0 + reps / 30.0), 1) if w > 0 else float(reps)

        dmap = by_ex_date.setdefault(eid, {})
        day = dmap.setdefault(dt, {"date": dt, "max_weight_kg": 0.0, "best_e1rm": 0.0, "volume": 0.0, "sets": 0})
        day["max_weight_kg"] = max(day["max_weight_kg"], w)
        day["best_e1rm"] = max(day["best_e1rm"], e1rm)
        day["volume"] = round(day["volume"] + vol, 1)
        day["sets"] += 1

        if dt >= cut_7d:
            m = r["primary_muscle_id"]
            mv = weekly_vol.setdefault(m, {"sets": 0, "volume_kg": 0.0})
            mv["sets"] += 1
            mv["volume_kg"] = round(mv["volume_kg"] + (reps * w if w > 0 else 0.0), 1)

    prs = []
    for eid, dmap in by_ex_date.items():
        series = [dmap[k] for k in sorted(dmap.keys())]
        best = max(series, key=lambda x: x["best_e1rm"])
        stall = False
        if len(series) >= 3:
            last3 = [s["best_e1rm"] for s in series[-3:]]
            stall = last3[2] <= last3[1] and last3[1] <= last3[0]
        prs.append({
            "exercise_id": eid,
            "name": ex_names[eid],
            "max_weight_kg": max(s["max_weight_kg"] for s in series),
            "best_e1rm": best["best_e1rm"],
            "date": best["date"],
            "sessions": len(series),
            "stall": stall,
        })
    prs.sort(key=lambda x: -x["best_e1rm"])

    chosen_id = exercise_id if (exercise_id and exercise_id in by_ex_date) else (prs[0]["exercise_id"] if prs else None)
    progression = []
    chosen_stall = False
    if chosen_id:
        dmap = by_ex_date[chosen_id]
        progression = [dmap[k] for k in sorted(dmap.keys())][-12:]
        if len(progression) >= 3:
            l3 = [s["best_e1rm"] for s in progression[-3:]]
            chosen_stall = l3[2] <= l3[1] and l3[1] <= l3[0]

    # Bilanciamento Spinta vs Tirata & Upper vs Lower (7gg e 30gg)
    def _calc_balance(days_n: int) -> dict[str, Any]:
        cut = (datetime.now(timezone.utc) - timedelta(days=days_n)).strftime("%Y-%m-%d")
        push_v = pull_v = upper_v = lower_v = 0.0
        push_s = pull_s = upper_s = lower_s = 0
        for r in conn.execute(
            """
            SELECT w.workout_date, ws.reps, ws.weight_kg, e.primary_muscle_id, e.movement_pattern
            FROM workout_sets ws
            JOIN workouts w ON w.id = ws.workout_id
            JOIN exercises e ON e.id = ws.exercise_id
            WHERE w.workout_date >= ?
            """,
            (cut,),
        ).fetchall():
            vol = float(r["reps"] or 0) * float(r["weight_kg"] or 0)
            pm = str(r["primary_muscle_id"] or "").lower()
            mp = str(r["movement_pattern"] or "").lower()
            if "push" in mp or pm in ("petto", "spalle", "tricipiti"):
                push_v += vol
                push_s += 1
            elif "pull" in mp or "row" in mp or pm in ("dorsali", "bicipiti", "avambracci", "lombari"):
                pull_v += vol
                pull_s += 1
            if pm in ("quadricipiti", "femorali", "glutei", "polpacci"):
                lower_v += vol
                lower_s += 1
            elif pm in ("petto", "dorsali", "spalle", "bicipiti", "tricipiti", "avambracci", "addome"):
                upper_v += vol
                upper_s += 1
        pp_tot = push_v + pull_v
        ul_tot = upper_v + lower_v
        pp_diff = round(abs(push_v - pull_v) / pp_tot * 100.0, 1) if pp_tot > 0 else 0.0
        ul_diff = round(abs(upper_v - lower_v) / ul_tot * 100.0, 1) if ul_tot > 0 else 0.0
        return {
            "days": days_n,
            "push_vol": round(push_v, 1),
            "pull_vol": round(pull_v, 1),
            "push_sets": push_s,
            "pull_sets": pull_s,
            "push_pull_imbalance_pct": pp_diff,
            "push_pull_alert": pp_diff > 25.0 and pp_tot > 0,
            "upper_vol": round(upper_v, 1),
            "lower_vol": round(lower_v, 1),
            "upper_sets": upper_s,
            "lower_sets": lower_s,
            "upper_lower_imbalance_pct": ul_diff,
            "upper_lower_alert": ul_diff > 25.0 and ul_tot > 0,
        }

    # Correlazione peso corporeo vs kcal/giorno con media mobile 7gg
    bm_rows = conn.execute("SELECT measured_at, weight_kg FROM body_metrics ORDER BY measured_at ASC LIMIT 60").fetchall()
    de_rows = conn.execute("SELECT entry_date, SUM(kcal) AS k FROM diet_entries GROUP BY entry_date ORDER BY entry_date ASC LIMIT 60").fetchall()
    kcal_by_d = {str(r["entry_date"])[:10]: round(float(r["k"] or 0), 0) for r in de_rows}
    w_by_d = {str(r["measured_at"])[:10]: round(float(r["weight_kg"] or 0), 2) for r in bm_rows}
    all_d = sorted(set(list(kcal_by_d.keys()) + list(w_by_d.keys())))[-30:]
    weight_vs_kcal = []
    w_hist: list[float] = []
    k_hist: list[float] = []
    for ds in all_d:
        wv = w_by_d.get(ds)
        kv = kcal_by_d.get(ds)
        if wv is not None:
            w_hist.append(wv)
        if kv is not None:
            k_hist.append(kv)
        weight_vs_kcal.append({
            "date": ds,
            "weight_kg": wv,
            "weight_ma7": round(sum(w_hist[-7:]) / len(w_hist[-7:]), 2) if w_hist else None,
            "kcal": kv,
            "kcal_ma7": round(sum(k_hist[-7:]) / len(k_hist[-7:]), 0) if k_hist else None,
        })

    return {
        "logged_exercises": [{"id": eid, "name": ex_names[eid]} for eid in sorted(ex_names.keys(), key=lambda k: ex_names[k])],
        "selected_exercise_id": chosen_id,
        "selected_exercise_name": ex_names.get(chosen_id, "") if chosen_id else "",
        "selected_stall": chosen_stall,
        "progression": progression,
        "weekly_volume_by_muscle": weekly_vol,
        "prs": prs[:10],
        "balance_7d": _calc_balance(7),
        "balance_30d": _calc_balance(30),
        "weight_vs_kcal": weight_vs_kcal,
    }


def _fetch_cucina_recipes_safe(cfg: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    """Legge le ricette da `cucina_dispensa` solo se attivo (fault-isolated)."""
    try:
        host = morning_plugins.PluginHost()
        plugins = host.discover()
        cuc = next((p for p in plugins if p["id"] == "cucina_dispensa"), None)
        if not cuc or not cuc.get("enabled") or cuc.get("season_status") != "active":
            return False, []
        code, data = host.dispatch_api("cucina_dispensa", "GET", "/match", {}, {}, cfg)
        if code != 200 or not isinstance(data, dict):
            return False, []
        compact = [
            {
                "id": r["id"],
                "title": r["title"],
                "meal_type": r["meal_type"],
                "servings": r["servings"],
                "kcal_per_serving": r.get("kcal_per_serving") or r.get("calories_est") or 0,
                "protein_g": r.get("protein_g") or 0,
                "carbs_g": r.get("carbs_g") or 0,
                "fat_g": r.get("fat_g") or 0,
                "cost_per_serving": r.get("cost_per_serving") or 0,
            }
            for r in (data.get("all") or [])
        ]
        return True, compact
    except Exception:
        return False, []


def _run_coach_rag(conn, cfg: dict[str, Any], user_prompt: str, env: str, target_muscles: list[str]) -> dict[str, Any]:
    candidates = _filter_exercises(conn, env=env)
    if target_muscles:
        tm = set(target_muscles)
        filtered = [e for e in candidates if e["primary_muscle_id"] in tm or bool(set(e["secondary_muscles"]) & tm)]
        if filtered:
            candidates = filtered

    valid_map = {e["id"]: e for e in candidates}
    short_list = [{"id": e["id"], "name": e["name_it"], "muscle": e["primary_muscle_id"]} for e in candidates[:30]]
    stats = _compute_recovery_and_stats(conn)

    input_struct = {
        "env": env,
        "target_muscles": target_muscles,
        "recovery": stats["recovery"],
        "valid_exercises": short_list,
        "request": user_prompt,
    }

    validated_plan: list[dict[str, Any]] = []
    coach_note = ""
    model_used = "deterministic_fallback"

    try:
        with mc.ModelSemaphore(cfg, owner="palestra_coach", profile="fast", timeout_sec=5.0):
            core_conn = mc.connect_db(cfg)
            try:
                llm = morning_llm.LLMRunner(cfg, core_conn, dry_run=False)
                llm_out = llm.chat(
                    profile="fast",
                    system=(
                        "Sei un personal trainer pragmatico in italiano. "
                        "PUOI scegliere SOLO esercizi presenti nella lista JSON `valid_exercises` usando esattamente il loro `id`. "
                        "NON inventare MAI nuovi ID. Rispondi SOLO JSON: "
                        "{\"note\":\"2 righe pratiche\",\"plan\":[{\"exercise_id\":\"...\",\"sets\":3,\"reps\":\"8-12\",\"why\":\"...\"}]}"
                    ),
                    prompt=json.dumps(input_struct, ensure_ascii=False),
                    task="palestra_coach_rag",
                    max_tokens=500,
                )
                llm.close()
            finally:
                core_conn.close()
            parsed = morning_llm.extract_json_object(llm_out or "")
            if isinstance(parsed, dict) and isinstance(parsed.get("plan"), list):
                model_used = cfg["models"]["fast"]["name"]
                coach_note = str(parsed.get("note") or "")
                for item in parsed["plan"]:
                    eid = str(item.get("exercise_id") or "")
                    if eid in valid_map:
                        validated_plan.append({
                            "exercise_id": eid,
                            "name": valid_map[eid]["name_it"],
                            "muscle": valid_map[eid]["primary_muscle_id"],
                            "sets": int(item.get("sets") or 3),
                            "reps": str(item.get("reps") or "8-12"),
                            "why": str(item.get("why") or ""),
                        })
    except Exception:
        pass

    if not validated_plan:
        for e in candidates[:4]:
            validated_plan.append({
                "exercise_id": e["id"],
                "name": e["name_it"],
                "muscle": e["primary_muscle_id"],
                "sets": 3,
                "reps": "8-12",
                "why": f"Compatibile con ambiente '{env}' e muscolo {e['primary_muscle_id']}.",
            })
        if not coach_note:
            coach_note = "Proposta deterministica dal catalogo locale."

    output_struct = {"note": coach_note, "plan": validated_plan, "model_used": model_used}
    conn.execute(
        "INSERT INTO coach_logs(user_prompt, input_json, output_json, model_used, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_prompt, json.dumps(input_struct, ensure_ascii=False), json.dumps(output_struct, ensure_ascii=False), model_used, mc.utc_now_iso()),
    )
    conn.commit()
    return output_struct


def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict):
    conn = ctx["connect_db"]()
    try:
        _init_and_seed(conn)

        if method == "GET" and subpath in {"", "/", "/summary"}:
            st = _compute_recovery_and_stats(conn)
            d = st["days_since_last_workout"]
            last_txt = "mai registrato" if d is None else ("oggi" if d == 0 else f"{d} gg fa")
            return 200, {
                "plugin": "palestra",
                "headline": f"Ultimo allenamento: {last_txt} · {st['weekly_total_sets']} serie questa settimana",
                "subline": f"{len(seed_data.EXERCISES)} esercizi · Schede, Grafici & Dieta",
            }

        if method == "GET" and subpath == "/catalog":
            env = (query.get("env") or ["palestra"])[0].lower().strip()
            muscle = (query.get("muscle") or [""])[0].lower().strip() or None
            stats = _compute_recovery_and_stats(conn)
            return 200, {
                "env": env,
                "muscles": [dict(r) for r in conn.execute("SELECT * FROM muscles").fetchall()],
                "equipment": [dict(r) for r in conn.execute("SELECT * FROM equipment").fetchall()],
                "user_equipment": sorted(_get_owned_equipment(conn)),
                "exercises": _filter_exercises(conn, env=env, muscle_id=muscle),
                "stats": stats,
            }

        if method == "GET" and subpath == "/analytics":
            ex_id = (query.get("exercise_id") or [""])[0].strip() or None
            return 200, _compute_analytics(conn, exercise_id=ex_id)

        # Schede / Routine CRUD
        if method == "GET" and subpath == "/plans":
            rows = conn.execute("SELECT * FROM workout_plans ORDER BY updated_at DESC").fetchall()
            return 200, {"plans": [_enrich_plan(conn, r) for r in rows]}

        if method == "POST" and subpath == "/plans":
            title = str(body.get("title") or "").strip()
            if not title:
                return 400, {"error": "title mancante"}
            pid = mc.stable_item_id("plan", f"{title}:{mc.utc_now_iso()}")
            now = mc.utc_now_iso()
            conn.execute(
                "INSERT INTO workout_plans(id, title, env, notes, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pid, title, str(body.get("env") or "palestra"), str(body.get("notes") or ""), str(body.get("source") or "manual"), now, now),
            )
            for idx, it in enumerate(body.get("items") or [], start=1):
                eid = str(it.get("exercise_id") or "").strip()
                if not eid:
                    continue
                conn.execute(
                    "INSERT INTO workout_plan_items(plan_id, item_order, exercise_id, sets, reps, target_weight_kg) VALUES (?, ?, ?, ?, ?, ?)",
                    (pid, int(it.get("item_order") or idx), eid, int(it.get("sets") or 3), str(it.get("reps") or "8-12"), float(it.get("target_weight_kg") or 0)),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM workout_plans WHERE id=?", (pid,)).fetchone()
            return 201, {"ok": True, "plan": _enrich_plan(conn, row)}

        m_dup = re.match(r"^/plans/([^/]+)/duplicate$", subpath)
        if method == "POST" and m_dup:
            src_id = m_dup.group(1)
            row = conn.execute("SELECT * FROM workout_plans WHERE id=?", (src_id,)).fetchone()
            if not row:
                return 404, {"error": "plan_not_found"}
            new_title = str(body.get("title") or f"{row['title']} (copia)").strip()
            new_pid = mc.stable_item_id("plan", f"{new_title}:{time.time_ns()}")
            now = mc.utc_now_iso()
            conn.execute(
                "INSERT INTO workout_plans(id, title, env, notes, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (new_pid, new_title, row["env"], row["notes"], row["source"], now, now),
            )
            items = conn.execute("SELECT * FROM workout_plan_items WHERE plan_id=? ORDER BY item_order ASC", (src_id,)).fetchall()
            for it in items:
                conn.execute(
                    "INSERT INTO workout_plan_items(plan_id, item_order, exercise_id, sets, reps, target_weight_kg) VALUES (?, ?, ?, ?, ?, ?)",
                    (new_pid, it["item_order"], it["exercise_id"], it["sets"], it["reps"], it["target_weight_kg"]),
                )
            conn.commit()
            new_row = conn.execute("SELECT * FROM workout_plans WHERE id=?", (new_pid,)).fetchone()
            return 201, {"ok": True, "plan": _enrich_plan(conn, new_row)}

        m_plan = re.match(r"^/plans/([^/]+)$", subpath)
        if m_plan:
            pid = m_plan.group(1)
            row = conn.execute("SELECT * FROM workout_plans WHERE id=?", (pid,)).fetchone()
            if not row:
                return 404, {"error": "plan_not_found"}
            if method == "DELETE":
                conn.execute("DELETE FROM workout_plans WHERE id=?", (pid,))
                conn.commit()
                return 200, {"ok": True, "deleted": pid}
            if method == "PUT":
                now = mc.utc_now_iso()
                conn.execute(
                    "UPDATE workout_plans SET title=?, env=?, notes=?, updated_at=? WHERE id=?",
                    (str(body.get("title") or row["title"]), str(body.get("env") or row["env"]), str(body.get("notes") if body.get("notes") is not None else row["notes"]), now, pid),
                )
                if isinstance(body.get("items"), list):
                    conn.execute("DELETE FROM workout_plan_items WHERE plan_id=?", (pid,))
                    for idx, it in enumerate(body["items"], start=1):
                        eid = str(it.get("exercise_id") or "").strip()
                        if not eid:
                            continue
                        conn.execute(
                            "INSERT INTO workout_plan_items(plan_id, item_order, exercise_id, sets, reps, target_weight_kg) VALUES (?, ?, ?, ?, ?, ?)",
                            (pid, int(it.get("item_order") or idx), eid, int(it.get("sets") or 3), str(it.get("reps") or "8-12"), float(it.get("target_weight_kg") or 0)),
                        )
                conn.commit()
                updated = conn.execute("SELECT * FROM workout_plans WHERE id=?", (pid,)).fetchone()
                return 200, {"ok": True, "plan": _enrich_plan(conn, updated)}

        # Dieta <-> Cucina
        if method == "GET" and subpath == "/diet":
            date_str = (query.get("date") or [mc.local_today_str()])[0].strip() or mc.local_today_str()
            entries = [dict(r) for r in conn.execute("SELECT * FROM diet_entries WHERE entry_date=? ORDER BY id ASC", (date_str,)).fetchall()]
            targets = {r["day_type"]: dict(r) for r in conn.execute("SELECT * FROM diet_targets").fetchall()}
            day_type = entries[0]["day_type"] if entries else (query.get("day_type") or ["on"])[0]
            totals = {
                "kcal": round(sum(float(e["kcal"] or 0) for e in entries), 0),
                "protein_g": round(sum(float(e["protein_g"] or 0) for e in entries), 1),
                "carbs_g": round(sum(float(e["carbs_g"] or 0) for e in entries), 1),
                "fat_g": round(sum(float(e["fat_g"] or 0) for e in entries), 1),
                "cost_eur": round(sum(float(e["cost_eur"] or 0) for e in entries), 2),
            }
            metrics = [dict(r) for r in conn.execute("SELECT * FROM body_metrics ORDER BY measured_at ASC, id ASC LIMIT 20").fetchall()]
            cuc_ok, cuc_recs = _fetch_cucina_recipes_safe(ctx["cfg"])
            return 200, {
                "date": date_str,
                "day_type": day_type,
                "targets": targets,
                "entries": entries,
                "totals": totals,
                "body_metrics": metrics,
                "cucina_available": cuc_ok,
                "cucina_recipes": cuc_recs,
            }

        if method == "POST" and subpath == "/diet/entries":
            entry_date = str(body.get("entry_date") or mc.local_today_str())
            day_type = str(body.get("day_type") or "on")
            meal_type = str(body.get("meal_type") or "pranzo")
            servings = max(0.25, float(body.get("servings") or 1))
            recipe_id = str(body.get("recipe_id") or "").strip() or None
            title = str(body.get("title") or "").strip()
            kcal = float(body.get("kcal") or 0)
            prot = float(body.get("protein_g") or 0)
            carbs = float(body.get("carbs_g") or 0)
            fat = float(body.get("fat_g") or 0)
            cost = float(body.get("cost_eur") or 0)
            source = "cucina" if recipe_id else "manuale"

            if recipe_id and not title:
                cuc_ok, cuc_recs = _fetch_cucina_recipes_safe(ctx["cfg"])
                match = next((r for r in cuc_recs if r["id"] == recipe_id), None) if cuc_ok else None
                if match:
                    title = match["title"]
                    kcal = round(float(match["kcal_per_serving"] or 0) * servings, 0)
                    prot = round(float(match["protein_g"] or 0) * servings, 1)
                    carbs = round(float(match["carbs_g"] or 0) * servings, 1)
                    fat = round(float(match["fat_g"] or 0) * servings, 1)
                    cost = round(float(match["cost_per_serving"] or 0) * servings, 2)
            if not title:
                return 400, {"error": "title o recipe_id valido obbligatorio"}

            now = mc.utc_now_iso()
            cur = conn.execute(
                """
                INSERT INTO diet_entries(entry_date, day_type, meal_type, recipe_id, title, servings, kcal, protein_g, carbs_g, fat_g, cost_eur, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (entry_date, day_type, meal_type, recipe_id, title, servings, kcal, prot, carbs, fat, cost, source, now),
            )
            conn.commit()

            # Ponte verso Cucina & core_events
            pantry_scaled = False
            if recipe_id and bool(body.get("scale_pantry", False)):
                try:
                    host = morning_plugins.PluginHost()
                    host.discover()
                    c_code, _ = host.dispatch_api(
                        "cucina_dispensa", "POST", "/cook", {},
                        {"recipe_id": recipe_id, "servings": max(1, int(round(servings))), "mark_low": True},
                        ctx["cfg"],
                    )
                    pantry_scaled = (c_code == 200)
                except Exception:
                    pantry_scaled = False

            ctx["publish_event"](
                "meal_logged_from_palestra",
                {"entry_id": cur.lastrowid, "entry_date": entry_date, "recipe_id": recipe_id, "title": title, "kcal": kcal, "cost_eur": cost, "pantry_scaled": pantry_scaled},
            )
            return 201, {"ok": True, "id": cur.lastrowid, "title": title, "kcal": kcal, "cost_eur": cost, "pantry_scaled": pantry_scaled}

        m_de = re.match(r"^/diet/entries/(\d+)$", subpath)
        if method == "DELETE" and m_de:
            conn.execute("DELETE FROM diet_entries WHERE id=?", (int(m_de.group(1)),))
            conn.commit()
            return 200, {"ok": True}

        if method == "POST" and subpath == "/diet/targets":
            dt = str(body.get("day_type") or "on")
            if dt not in {"on", "off"}:
                dt = "on"
            conn.execute(
                """
                INSERT INTO diet_targets(day_type, kcal_target, protein_target, carbs_target, fat_target)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(day_type) DO UPDATE SET
                    kcal_target=excluded.kcal_target, protein_target=excluded.protein_target,
                    carbs_target=excluded.carbs_target, fat_target=excluded.fat_target
                """,
                (dt, int(body.get("kcal_target") or 2200), int(body.get("protein_target") or 150), int(body.get("carbs_target") or 240), int(body.get("fat_target") or 65)),
            )
            conn.commit()
            return 200, {"ok": True, "day_type": dt}

        if method == "POST" and subpath == "/diet/metrics":
            w_kg = float(body.get("weight_kg") or 0)
            if w_kg <= 0:
                return 400, {"error": "weight_kg obbligatorio"}
            waist = float(body["waist_cm"]) if body.get("waist_cm") not in (None, "") else None
            conn.execute(
                "INSERT INTO body_metrics(measured_at, weight_kg, waist_cm, notes, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(body.get("measured_at") or mc.local_today_str()), w_kg, waist, str(body.get("notes") or ""), mc.utc_now_iso()),
            )
            conn.commit()
            return 201, {"ok": True, "weight_kg": w_kg}

        if method == "POST" and subpath == "/equipment":
            owned_list = body.get("owned") or []
            conn.execute("UPDATE user_equipment SET owned=0")
            for eid in set(list(owned_list) + ["corpo_libero"]):
                conn.execute(
                    "INSERT INTO user_equipment(equipment_id, owned) VALUES (?, 1) ON CONFLICT(equipment_id) DO UPDATE SET owned=1",
                    (str(eid),),
                )
            conn.commit()
            return 200, {"ok": True, "user_equipment": sorted(_get_owned_equipment(conn))}

        if method == "POST" and subpath == "/sets":
            eid = str(body.get("exercise_id") or "").strip()
            ex = conn.execute("SELECT id, name_it, primary_muscle_id FROM exercises WHERE id=?", (eid,)).fetchone()
            if not ex:
                return 404, {"error": "exercise_not_found"}
            reps = max(1, int(body.get("reps") or 10))
            weight = max(0.0, float(body.get("weight_kg") or 0.0))
            env = str(body.get("env") or "palestra")
            today = mc.local_today_str()
            now = mc.utc_now_iso()
            wrow = conn.execute("SELECT id FROM workouts WHERE workout_date=?", (today,)).fetchone()
            if wrow:
                wid = wrow["id"]
            else:
                cur = conn.execute("INSERT INTO workouts(workout_date, env, created_at) VALUES (?, ?, ?)", (today, env, now))
                wid = cur.lastrowid
            conn.execute(
                "INSERT INTO workout_sets(workout_id, exercise_id, reps, weight_kg, rir_rpe, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (wid, eid, reps, weight, str(body.get("rir_rpe") or ""), str(body.get("notes") or ""), now),
            )
            conn.commit()
            stats = _compute_recovery_and_stats(conn)
            ctx["publish_event"](
                "palestra_fatigue_updated",
                {"muscle": ex["primary_muscle_id"], "weekly_total_sets": stats["weekly_total_sets"]},
            )
            return 201, {"ok": True, "exercise": ex["name_it"], "reps": reps, "weight_kg": weight, "stats": stats}

        if method == "GET" and subpath == "/export.csv":
            rows = conn.execute(
                """
                SELECT w.workout_date, w.env, e.id AS exercise_id, e.name_it, e.primary_muscle_id,
                       ws.reps, ws.weight_kg, ws.rir_rpe, ws.notes, ws.created_at
                FROM workout_sets ws
                JOIN workouts w ON w.id = ws.workout_id
                JOIN exercises e ON e.id = ws.exercise_id
                ORDER BY w.workout_date DESC, ws.id DESC
                """
            ).fetchall()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["date", "env", "exercise_id", "exercise_name", "primary_muscle", "reps", "weight_kg", "volume", "e1rm_epley", "rir_rpe", "notes", "created_at"])
            for r in rows:
                w = float(r["weight_kg"] or 0)
                reps = int(r["reps"] or 0)
                vol = round(reps * w, 1)
                e1rm = round(w * (1.0 + reps / 30.0), 1) if w > 0 and reps > 0 else 0.0
                writer.writerow([r["workout_date"], r["env"], r["exercise_id"], r["name_it"], r["primary_muscle_id"], reps, w, vol, e1rm, r["rir_rpe"], r["notes"], r["created_at"]])
            return 200, {
                "_raw_bytes": buf.getvalue().encode("utf-8"),
                "_content_type": "text/csv; charset=utf-8",
                "_filename": f"palestra_allenamenti_{mc.local_today_str()}.csv",
            }

        if method == "GET" and subpath == "/coach-logs/export.jsonl":
            rows = conn.execute("SELECT * FROM coach_logs ORDER BY id ASC").fetchall()
            lines = []
            for r in rows:
                try:
                    inp = json.loads(r["input_json"] or "{}")
                except Exception:
                    inp = {}
                try:
                    out = json.loads(r["output_json"] or "{}")
                except Exception:
                    out = {}
                rec = {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "model_used": r["model_used"],
                    "prompt": r["user_prompt"],
                    "input": inp,
                    "output": out,
                }
                lines.append(json.dumps(rec, ensure_ascii=False))
            raw_jsonl = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
            return 200, {
                "_raw_bytes": raw_jsonl,
                "_content_type": "application/x-ndjson; charset=utf-8",
                "_filename": f"palestra_coach_logs_{mc.local_today_str()}.jsonl",
            }

        if method == "POST" and subpath == "/coach":
            prompt = str(body.get("prompt") or "").strip()
            if not prompt:
                return 400, {"error": "prompt mancante"}
            env = str(body.get("env") or "palestra").lower().strip()
            targets = list(body.get("target_muscles") or [])
            res = _run_coach_rag(conn, ctx["cfg"], prompt, env, targets)
            return 200, {"ok": True, **res}

        return 404, {"error": "not_found"}
    finally:
        conn.close()
