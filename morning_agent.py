"""
MorningAI v2 — Orchestratore unico (corsia Mattina + corsia Subito).

Flag CLI supportati:
  --dry-run        Nessun avvio di llama.exe, Ollama o Whisper; nessuna chiamata rete
  --only-urgent    Evade solo la coda job urgenti (`lane='urgent'`)
  --no-news-day    Giornata "Nessuna novità" (spegne i Radar, focus su Rimescolatore/Tribunale/Tutor)
  --force-audit    Forza il Meta-Audit settimanale (con suggerimenti nuovi feed)
  --force-monthly  Forza la scheda mensile "Cosa hai evitato e cosa hai chiuso"
  --skip-pdf       Salta la generazione PDF via Edge headless
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_llm
import morning_modules
import morning_pdf


def _run_phase_zero(cfg: dict[str, Any], conn, dry_run: bool) -> dict[str, Any]:
    sync_stats = mc.import_sync_files(cfg, conn)
    purged = mc.purge_expired_trash(cfg, conn)
    fts_stats = mc.sync_library_fts(cfg, conn)
    whisper_status = morning_llm.check_whisper_availability(cfg)

    transcribed = 0
    if not dry_run and whisper_status.get("ready"):
        rows = conn.execute(
            "SELECT id, file_path FROM raw_inputs WHERE kind='audio' AND processed=0 AND file_path IS NOT NULL LIMIT 5"
        ).fetchall()
        for r in rows:
            p = mc.resolve_path(r["file_path"])
            if p.exists():
                text = morning_llm.transcribe_audio_file(cfg, p, dry_run=dry_run)
                if text:
                    conn.execute(
                        "UPDATE raw_inputs SET content=? WHERE id=?",
                        (text, r["id"]),
                    )
                    transcribed += 1
        conn.commit()

    return {
        "sync": sync_stats,
        "trash_purged": purged,
        "fts": fts_stats,
        "whisper": whisper_status,
        "audio_transcribed": transcribed,
    }


def _log_urgent(cfg: dict[str, Any], message: str) -> None:
    log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "urgent_worker.log"
    line = f"[{mc.utc_now_iso()}] {message}\n"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line)


def _execute_urgent_jobs(cfg: dict[str, Any], conn, llm: morning_llm.LLMRunner, dry_run: bool) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    allow_fallback = bool(cfg.get("runtime", {}).get("urgent_fallback_to_deep", True))
    while True:
        job = mc.claim_next_job(conn, allow_morning=False)
        if not job:
            break
        jid = job["id"]
        profile = job["profile"]
        payload = job["payload"]

        if dry_run:
            # In dry_run lasciamo i job reali in coda senza consumarli
            conn.execute("UPDATE jobs SET status='pending', attempts=attempts-1 WHERE id=?", (jid,))
            conn.commit()
            results.append({"job_id": jid, "status": "dry_run_skipped"})
            break

        _log_urgent(cfg, f"START job #{jid} type={job['job_type']} profile={profile}")

        # Caso speciale: rigenerazione Menu immediata (zero LLM richiesto, aggiorna TUTTE e 4 le caselle)
        if job["job_type"] in {"rigenera_menu", "regenerate_menu_now"}:
            try:
                cur_seed = int(mc.kv_get(conn, "menu_regen_seed", "0") or "0")
                mc.kv_set(conn, "menu_regen_seed", str(cur_seed + 1))
                conn.commit()
                prefs = mc.load_preferences(cfg)
                mctx = morning_modules.ModuleContext(cfg=cfg, prefs=prefs, conn=conn, llm=llm, dry_run=False)
                menu_mod = morning_modules.importlib.import_module("morning_modules.menu_day")
                menu_cards = menu_mod.run(mctx)
                menus_bundle = mctx.exports.get("menus", {})
                dig_path = mc.resolve_path(cfg["paths"]["latest_digest"])
                if dig_path.exists():
                    dig = json.loads(dig_path.read_text(encoding="utf-8"))
                else:
                    dig = {"version": "2.3", "date": mc.local_today_str(), "cards": []}
                dig["menus"] = menus_bundle
                other_cards = [c for c in dig.get("cards", []) if c.get("type") != "menu"]
                dig["cards"] = (menu_cards + other_cards) if menu_cards else other_cards
                dig["card_count"] = len(dig["cards"])
                dig["generated_at"] = mc.utc_now_iso()
                _write_digest(cfg, dig)
                res = {"ok": True, "job_type": job["job_type"], "profile": "deterministic", "text": "Menu rigenerato con i progetti e le notizie scelte per oggi."}
                mc.complete_job(conn, jid, res)
                _log_urgent(cfg, f"DONE job #{jid} rigenera_menu ok")
                results.append({"job_id": jid, "status": "done", "profile": "deterministic"})
            except Exception as exc:
                mc.fail_job(conn, jid, str(exc))
                _log_urgent(cfg, f"EXCEPTION job #{jid} rigenera_menu: {exc}")
                results.append({"job_id": jid, "status": "failed", "error": str(exc)})
            continue

        ok_ram, mem, req_gb = mc.can_run_model(cfg, profile)
        if not ok_ram:
            mc.defer_job_for_ram(conn, jid, mem["free_gb"], req_gb)
            _log_urgent(cfg, f"DEFER job #{jid} RAM={mem['free_gb']}GB < {req_gb}GB")
            results.append({"job_id": jid, "status": "deferred_ram", "free_gb": mem["free_gb"]})
            continue

        try:
            text_in = payload.get("text") or payload.get("body_md") or payload.get("hook") or payload.get("url") or json.dumps(payload, ensure_ascii=False)
            used_profile = profile
            deepen_sys = (
                "Sei MorningAI, assistente locale pragmatico. Rispondi in italiano semplice e diretto "
                "(massimo 15–20 righe complete, chiudendo sempre l'ultima frase con un punto), "
                "senza HTML né frasi introduttive vuote, spiegando cosa cambia in concreto e con un breve esempio pratico."
            )
            out = llm.chat(
                profile=profile,
                system=deepen_sys,
                prompt=f"Approfondisci questa voce in modo chiaro e conciso:\n{text_in[:5500]}",
                task=f"urgent_{job['job_type']}",
                max_tokens=2048,
            )
            if out is None and profile == "fast":
                first_err = llm.last_error or "Ollama non raggiungibile"
                _log_urgent(cfg, f"WARN job #{jid} fast fallito: {first_err}")
                if allow_fallback:
                    ok_deep, mem_d, req_d = mc.can_run_model(cfg, "deep")
                    if ok_deep:
                        _log_urgent(cfg, f"FALLBACK job #{jid} fast -> deep (Qwen4-35B-A3B, free_ram={mem_d['free_gb']}GB)")
                        used_profile = "deep"
                        out = llm.chat(
                            profile="deep",
                            system="Sei MorningAI, assistente locale pragmatico. Rispondi in italiano semplice, chiaro e completo (chiudendo sempre l'ultima frase con un punto), senza HTML né frasi introduttive vuote, spiegando cosa cambia in concreto e con un esempio pratico.",
                            prompt=f"Approfondisci questa voce in modo chiaro e completo:\n{text_in[:5500]}",
                            task=f"urgent_{job['job_type']}_fallback_deep",
                            max_tokens=2048,
                        )
                        if out is None:
                            _log_urgent(cfg, f"FAIL_FALLBACK job #{jid} deep: {llm.last_error}")
                    else:
                        _log_urgent(cfg, f"SKIP_FALLBACK job #{jid} deep RAM insufficiente ({mem_d['free_gb']}GB < {req_d}GB)")
            elif out is None and profile == "deep":
                first_err = llm.last_error or "llama.exe non disponibile"
                _log_urgent(cfg, f"WARN job #{jid} deep fallito: {first_err}")
                if allow_fallback:
                    _log_urgent(cfg, f"FALLBACK job #{jid} deep -> fast (Ollama)")
                    used_profile = "fast"
                    out = llm.chat(
                        profile="fast",
                        system="Sei MorningAI, assistente locale pragmatico. Rispondi in italiano semplice, chiaro e completo (chiudendo sempre l'ultima frase con un punto), senza HTML né frasi introduttive vuote, spiegando cosa cambia in concreto e con un esempio pratico.",
                        prompt=f"Approfondisci questa voce in modo chiaro e completo:\n{text_in[:5500]}",
                        task=f"urgent_{job['job_type']}_fallback_fast",
                        max_tokens=2048,
                    )
                    if out is None:
                        _log_urgent(cfg, f"FAIL_FALLBACK job #{jid} fast: {llm.last_error}")

            if out is None:
                err_msg = llm.last_error or "Nessuna risposta dal modello locale"
                mc.fail_job(conn, jid, err_msg)
                _log_urgent(cfg, f"FAIL job #{jid} error={err_msg}")
                results.append({"job_id": jid, "status": "failed", "error": err_msg})
                continue

            res = {"text": out, "profile": used_profile, "requested_profile": profile, "job_type": job["job_type"]}
            mc.complete_job(conn, jid, res)
            _log_urgent(cfg, f"DONE job #{jid} profile={used_profile} chars={len(out)}")
            results.append({"job_id": jid, "status": "done", "profile": used_profile})

            if cfg.get("integrations", {}).get("ntfy", {}).get("notify_on_urgent_done", True):
                morning_pdf.send_ntfy(
                    cfg,
                    title=f"MorningAI Subito: {job['job_type']}",
                    message=out[:280],
                    dry_run=dry_run,
                )
        except Exception as exc:
            mc.fail_job(conn, jid, str(exc))
            _log_urgent(cfg, f"EXCEPTION job #{jid} {exc}")
            results.append({"job_id": jid, "status": "failed", "error": str(exc)})

    return results


def _write_digest(cfg: dict[str, Any], digest: dict[str, Any]) -> None:
    path = mc.resolve_path(cfg["paths"]["latest_digest"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(digest, f, indent=2, ensure_ascii=False)
    tmp.replace(path)


def _log_news_worker(cfg: dict[str, Any], message: str) -> None:
    log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "news_summary_worker.log"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"[{mc.utc_now_iso()}] {message}\n")


def run_agent(args: argparse.Namespace) -> dict[str, Any]:
    data_dir = Path(args.data_dir).resolve() if getattr(args, "data_dir", None) else None
    cfg_path = Path(args.config).resolve() if getattr(args, "config", None) else None
    if data_dir is not None or cfg_path is not None:
        mc.set_runtime_paths(config_path=cfg_path, data_dir=data_dir)
        if data_dir is not None and cfg_path is None:
            cand = data_dir / "config.json"
            if cand.is_file():
                mc.set_runtime_paths(config_path=cand, data_dir=data_dir)
    cfg = mc.load_config()
    prefs = mc.load_preferences(cfg)
    mc.init_db(cfg)
    conn = mc.connect_db(cfg)

    if getattr(args, "drain_pending_news", False):
        llm = morning_llm.LLMRunner(cfg, conn, dry_run=args.dry_run)
        try:
            with mc.ModelSemaphore(cfg, owner="news_summary_worker", profile="auto", timeout_sec=10.0):
                from morning_modules import radar as radar_mod
                res = radar_mod.drain_pending_news(
                    cfg,
                    conn,
                    llm,
                    include_insufficient=True,
                    max_items=50,
                    log_fn=lambda m: _log_news_worker(cfg, m),
                )
            return {"mode": "drain_pending_news", "result": res}
        except mc.ModelSemaphoreError as exc:
            _log_news_worker(cfg, f"SKIP semaforo occupato: {exc}")
            return {"mode": "drain_pending_news", "skipped": str(exc)}
        finally:
            llm.close()
            conn.close()

    if args.force_news_day:
        no_news_day = False
    else:
        no_news_day = bool(args.no_news_day) or (
            datetime.now().weekday() == int(cfg.get("runtime", {}).get("no_news_weekday", 6))
        )

    llm = morning_llm.LLMRunner(cfg, conn, dry_run=args.dry_run)
    try:
        phase0 = _run_phase_zero(cfg, conn, dry_run=args.dry_run)

        if args.dry_run:
            # In dry-run non acquisiamo il semaforo né tocchiamo processi LLM
            urgent_results: list[dict[str, Any]] = []
        else:
            with mc.ModelSemaphore(cfg, owner="morning_agent", profile="auto", timeout_sec=10.0):
                urgent_results = _execute_urgent_jobs(cfg, conn, llm, dry_run=False)

        if args.only_urgent:
            return {
                "mode": "only_urgent",
                "dry_run": args.dry_run,
                "phase0": phase0,
                "urgent_results": urgent_results,
            }

        try:
            mc.rebuild_user_memory(conn, cfg)
        except Exception:
            pass
        if not args.dry_run:
            try:
                import importlib.util
                gh_path = mc.BASE_DIR / "plugins" / "github_portfolio" / "api.py"
                if gh_path.is_file():
                    sp = importlib.util.spec_from_file_location("gh_discover_hook", str(gh_path))
                    gh_mod = importlib.util.module_from_spec(sp)
                    sp.loader.exec_module(gh_mod)
                    gh_mod.discover_daily(cfg)
            except Exception:
                pass

        ctx = morning_modules.ModuleContext(
            cfg=cfg,
            prefs=prefs,
            conn=conn,
            llm=llm,
            dry_run=args.dry_run,
            no_news_day=no_news_day,
            force_audit=args.force_audit,
            force_monthly=args.force_monthly,
        )

        def _preempt() -> bool:
            return (not args.dry_run) and mc.has_pending_urgent_job(conn)

        if args.dry_run:
            cards = morning_modules.run_registered_modules(ctx, preempt_check=None)
        else:
            with mc.ModelSemaphore(cfg, owner="morning_agent", profile="deep", timeout_sec=15.0):
                cards = morning_modules.run_registered_modules(ctx, preempt_check=_preempt)

        cards.sort(key=lambda c: (int(c.get("priority", 50)), c.get("id", "")))
        deck_limit = int(cfg.get("runtime", {}).get("morning_deck_limit", 12))
        stop_card = ctx.exports.get("stop_card")
        deck = cards[:deck_limit]
        if stop_card:
            deck.append(stop_card)

        digest = {
            "version": "2.1",
            "date": ctx.today,
            "generated_at": mc.utc_now_iso(),
            "dry_run": args.dry_run,
            "no_news_day": no_news_day,
            "phase0": phase0,
            "urgent_results": urgent_results,
            "card_count": len(deck),
            "cards": deck,
            "menus": ctx.exports.get("menus", {}),
            "tutor_quiz_pack": ctx.exports.get("tutor_quiz_pack", {}),
            "lang_sparring_pack": ctx.exports.get("lang_sparring_pack", {}),
            "waiting_room_candidates": ctx.exports.get("waiting_room_candidates", []),
            "active_projects_status": ctx.exports.get("active_projects_status", {}),
            "chiacchiere_report_summary": ctx.exports.get("chiacchiere_report_summary", {}),
            "audit": ctx.exports.get("audit"),
            "monthly_report": ctx.exports.get("monthly_report"),
            "skills_summary": ctx.exports.get("skills_summary", {}),
            "project_connections": ctx.exports.get("project_connections", {}),
            "news_pool_count": ctx.exports.get("news_pool_count", 0),
            "news_week_id": ctx.exports.get("news_week_id", mc.current_week_id()),
            "stop_card": stop_card,
            "module_errors": ctx.errors,
            "stats": mc.get_stats(conn),
        }

        _write_digest(cfg, digest)

        catalog_refresh_res = {}
        if not args.dry_run:
            try:
                import catalog_lifecycle
                import morning_plugins
                host = morning_plugins.PluginHost()
                active_ids = {p["id"] for p in host.discover() if p.get("season_status") == "active"}
                for dom in catalog_lifecycle.CATALOG_DOMAINS:
                    if dom not in active_ids:
                        continue
                    try:
                        db_p = mc.DATA_DIR / "plugins" / f"{dom}.db"
                        if not db_p.is_file():
                            continue
                        import sqlite3 as _sq
                        dc = _sq.connect(str(db_p), timeout=5.0)
                        dc.row_factory = _sq.Row
                        try:
                            due = catalog_lifecycle.is_domain_due(dc, cfg, dom)
                        finally:
                            dc.close()
                        if due:
                            st, payload = host.dispatch_api(dom, "POST", "/catalog/refresh", {}, {}, cfg)
                            catalog_refresh_res[dom] = {"status": st, "result": payload}
                    except Exception as exc:
                        catalog_refresh_res[dom] = {"error": str(exc)}
            except Exception as exc:
                catalog_refresh_res = {"error": str(exc)}
        digest["catalog_refresh"] = catalog_refresh_res

        pdf_path = None
        if not args.dry_run and not args.skip_pdf:
            pdf_path = morning_pdf.generate_pdf_briefing(cfg, digest, skip=False)

        ntfy_res = {"sent": False, "reason": "skipped"}
        if not args.dry_run and cfg.get("integrations", {}).get("ntfy", {}).get("notify_on_morning_done", True):
            ntfy_res = morning_pdf.send_ntfy(
                cfg,
                title=f"MorningAI pronto ({ctx.today})",
                message=f"{len(cards)} schede pronte" + (" · giornata senza novità" if no_news_day else ""),
                dry_run=args.dry_run,
            )

        mc.kv_set(conn, "last_morning_run", mc.utc_now_iso())
        conn.commit()

        digest["pdf_path"] = str(pdf_path) if pdf_path else None
        digest["ntfy"] = ntfy_res
        return digest
    finally:
        llm.close()
        conn.close()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="MorningAI v2 — Orchestratore")
    p.add_argument("--data-dir", default=os.environ.get("HUB_DATA_DIR") or None, help="Directory isolata per DB, Library, log e backup")
    p.add_argument("--config", default=None, help="Percorso config.json")
    p.add_argument("--dry-run", action="store_true", help="Zero avvii LLM/Whisper, zero chiamate rete")
    p.add_argument("--only-urgent", action="store_true", help="Evade solo la coda urgent")
    p.add_argument("--drain-pending-news", action="store_true", help="Drena tutte le notizie pending in background")
    p.add_argument("--no-news-day", action="store_true", help="Spegne i Radar e punta su focus/pulizia")
    p.add_argument("--force-news-day", action="store_true", help="Forza i Radar anche nel giorno senza novità")
    p.add_argument("--force-audit", action="store_true", help="Forza Meta-Audit settimanale")
    p.add_argument("--force-monthly", action="store_true", help="Forza report mensile")
    p.add_argument("--skip-pdf", action="store_true", help="Salta generazione PDF")
    return p.parse_args()


if __name__ == "__main__":
    summary = run_agent(parse_args())
    print(json.dumps({
        "date": summary.get("date"),
        "dry_run": summary.get("dry_run"),
        "no_news_day": summary.get("no_news_day"),
        "card_count": summary.get("card_count"),
        "module_errors": summary.get("module_errors"),
        "whisper_ready": (summary.get("phase0") or {}).get("whisper", {}).get("ready"),
        "whisper_reason": (summary.get("phase0") or {}).get("whisper", {}).get("reason"),
        "has_menus": bool(summary.get("menus")),
        "has_tutor_quiz_pack": bool(summary.get("tutor_quiz_pack")),
        "has_lang_sparring_pack": bool(summary.get("lang_sparring_pack")),
        "has_audit": bool(summary.get("audit")),
        "has_monthly_report": bool(summary.get("monthly_report")),
        "feed_suggestions": ((summary.get("audit") or {}).get("weekly_feed_suggestions") or []),
        "pdf_path": summary.get("pdf_path"),
        "ntfy": summary.get("ntfy"),
    }, indent=2, ensure_ascii=False))
