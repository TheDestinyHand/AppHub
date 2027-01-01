"""
MorningAI v2 — Server API-first (/api/v1/...) + Web App / PWA statica (web/).

Zero dipendenze esterne (Python 3.14 stdlib: ThreadingHTTPServer).
Supporta:
- Autenticazione locale via cookie sessione (`HttpOnly; SameSite=Lax`) o `Authorization: Bearer <token>`
- Protezione CSRF su mutazioni via cookie (`X-MorningAI-CSRF: 1` o Origin same-origin)
- Scrittura atomica con backup .bak su config.json quando si aggiungono `weekly_feed_suggestions`
- Idempotenza garantita via `client_event_id` su `POST /api/v1/sync`
- Auto-spawn opzionale di `morning_agent.py --only-urgent` senza mai toccare PID `llama.exe` altrui
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import ai_provider
import algo_engine
import blueprint_manager
import catalog_lifecycle
import decision_engine
import demo_loader
import gps_router
import theme_manager
import version_manager
import feasibility
import intent_router
import morning_core as mc
import onboarding_recommender
import pack_engine
import pack_manager
import plugin_installer
import rules_engine
import social_shares
import vision_learning
import morning_llm
import morning_plugins
import morning_vision
import os_compat
from morning_modules import project_connections as proj_conn_mod
from morning_modules import radar as radar_mod

WEB_DIR = mc.BASE_DIR / "web"

API_DOCS = {
    "version": "1.0",
    "base_path": "/api/v1",
    "auth": "Cookie sessione (HttpOnly, SameSite=Lax) oppure Authorization: Bearer <token>",
    "endpoints": [
        {"method": "GET", "path": "/api/v1/health", "auth": False, "desc": "Stato server, RAM libera, deep_ok, coda, lock, Whisper."},
        {"method": "GET", "path": "/api/v1/docs", "auth": False, "desc": "Schema leggero degli endpoint REST."},
        {"method": "POST", "path": "/api/v1/auth/login", "auth": False, "desc": "Imposta cookie di sessione validando app_token."},
        {"method": "POST", "path": "/api/v1/auth/logout", "auth": True, "desc": "Invalida cookie di sessione."},
        {"method": "GET", "path": "/api/v1/config/public", "auth": True, "desc": "Toggle moduli e flag sicuri (mai token né ntfy_url)."},
        {"method": "GET", "path": "/api/v1/digest", "auth": True, "desc": "Digest corrente, conteggio mazzo, progetti attivi e fallback."},
        {"method": "POST", "path": "/api/v1/deck/more", "auth": True, "desc": "Sblocca altre N carte oltre il tetto giornaliero."},
        {"method": "POST", "path": "/api/v1/vote", "auth": True, "desc": "Swipe 4 direzioni + final_decision_only + twin_project + active_cap_blocked."},
        {"method": "POST", "path": "/api/v1/vote/undo", "auth": True, "desc": "Annulla ultimo voto via vote_history."},
        {"method": "POST", "path": "/api/v1/capture", "auth": True, "desc": "Secchio unico (raw_text intatto + bozze opzionali phone_4b)."},
        {"method": "GET", "path": "/api/v1/jobs", "auth": True, "desc": "Elenco coda job mattutini e urgenti."},
        {"method": "GET", "path": "/api/v1/jobs/{id}", "auth": True, "desc": "Dettaglio e risultato di un singolo job."},
        {"method": "POST", "path": "/api/v1/jobs", "auth": True, "desc": "Accoda un job urgente (es. regenerate_menu_now)."},
        {"method": "GET", "path": "/api/v1/chiacchiere/report", "auth": True, "desc": "Report verifica chiacchiere (divergenze phone_4b/Qwen4 in cima)."},
        {"method": "POST", "path": "/api/v1/chiacchiere/correct", "auth": True, "desc": "Correzione 1-tap di una chiacchiera."},
        {"method": "GET", "path": "/api/v1/search?q=...", "auth": True, "desc": "Ricerca unica FTS5."},
        {"method": "GET", "path": "/api/v1/reading/{id}", "auth": True, "desc": "Contenuto completo lettura Sala d'attesa."},
        {"method": "GET", "path": "/api/v1/audit", "auth": True, "desc": "Ultimo Meta-Audit settimanale."},
        {"method": "POST", "path": "/api/v1/audit/apply", "auth": True, "desc": "Applica preferenze e/o aggiunge weekly_feed_suggestions in config.json."},
        {"method": "GET", "path": "/api/v1/monthly", "auth": True, "desc": "Scheda mensile 'Cosa hai evitato e cosa hai chiuso'."},
        {"method": "GET", "path": "/api/v1/briefings", "auth": True, "desc": "Lista PDF generati in Briefings/."},
        {"method": "GET", "path": "/api/v1/briefings/latest.pdf", "auth": True, "desc": "Scarica l'ultimo briefing PDF."},
        {"method": "GET", "path": "/api/v1/preferences", "auth": True, "desc": "Legge preferences.json."},
        {"method": "PATCH", "path": "/api/v1/preferences", "auth": True, "desc": "Aggiorna preferences.json."},
        {"method": "POST", "path": "/api/v1/reset/absent", "auth": True, "desc": "Sono stato assente / Azzera arretrati."},
        {"method": "POST", "path": "/api/v1/menu/reset", "auth": True, "desc": "Attiva reset_menu pomeridiano o rigenera Subito."},
        {"method": "POST", "path": "/api/v1/sync", "auth": True, "desc": "Sync batch offline idempotente via client_event_id."},
    ],
}


_CURATED_GGUF_MODELS: list[dict[str, Any]] = [
    {
        "id": "qwen2.5-1.5b-instruct-q4_k_m",
        "name": "Qwen2.5 1.5B Instruct (Q4_K_M)",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "size_gb": 1.12,
        "approx_bytes": 1200000000,
        "ram_hint": "4–6 GB RAM",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
    },
    {
        "id": "opus_mt_en_it",
        "name": "Traduttore offline EN→IT (OPUS-MT)",
        "type": "translator",
        "size_mb": 300,
        "size_gb": 0.30,
        "approx_bytes": 310000000,
        "dest_dir": "models/opus_en_it",
        "ram_hint": "~300 MB · solo traduzione",
        "files": [
            {"filename": "encoder_model_quantized.onnx", "url": "https://huggingface.co/Xenova/opus-mt-en-it/resolve/main/onnx/encoder_model_quantized.onnx"},
            {"filename": "decoder_model_quantized.onnx", "url": "https://huggingface.co/Xenova/opus-mt-en-it/resolve/main/onnx/decoder_model_quantized.onnx"},
            {"filename": "vocab.json", "url": "https://huggingface.co/Xenova/opus-mt-en-it/resolve/main/vocab.json"},
        ],
    },
    {
        "id": "qwen2.5-3b-instruct-q4_k_m",
        "name": "Qwen2.5 3B Instruct (Q4_K_M)",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "size_gb": 2.10,
        "approx_bytes": 2250000000,
        "ram_hint": "8+ GB RAM",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
    },
]
_model_dl_lock = threading.Lock()
_model_dl_cancel = threading.Event()
_model_dl_state: dict[str, Any] = {
    "status": "idle",
    "model_id": "",
    "filename": "",
    "downloaded_bytes": 0,
    "total_bytes": 0,
    "progress_pct": 0.0,
    "percent": 0.0,
    "speed_mb_s": 0.0,
    "dest_path": "",
    "error": "",
}


def _local_models_dir() -> Path:
    if ai_provider.get_runtime_role() == "pc_host":
        d = mc.BASE_DIR / "models_gguf"
    else:
        # Preferisci filesDir/models/ (mai dentro app_code/, garantito senza permessi extra su Android 15)
        d = mc.DATA_DIR.parent / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _list_installed_gguf_models() -> list[dict[str, Any]]:
    dirs: list[tuple[Path, str]] = [(_local_models_dir(), "internal")]
    if ai_provider.get_runtime_role() != "pc_host":
        ext_dir = Path("/storage/emulated/0/Download/AppHub/models")
        if ext_dir.is_dir():
            dirs.append((ext_dir, "downloads"))
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for d, src_lbl in dirs:
        if not d.is_dir():
            continue
        try:
            files = sorted(d.glob("*.gguf"), key=lambda p: p.name.lower())
        except OSError:
            continue
        for f in files:
            if "mmproj" in f.name.lower():
                continue
            key = f.name.lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                out.append({"name": f.name, "size_bytes": f.stat().st_size, "source": src_lbl})
            except OSError:
                continue
    return out


def _pick_latest_github_apk_release(slug: str, tok: str = "") -> dict[str, Any] | None:
    """Seleziona la release GitHub più recente contenente un asset .apk (priorità a tag apk-v*)."""
    clean_tok = str(tok or "").strip() or version_manager.get_github_token(mc.DATA_DIR)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "AppHub-Updater"}
    if clean_tok:
        headers["Authorization"] = f"Bearer {clean_tok}"
    url = f"https://api.github.com/repos/{slug}/releases?per_page=30"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            rels = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        try:
            log_p = mc.DATA_DIR.parent / "logs" / "app.log"
            log_p.parent.mkdir(parents=True, exist_ok=True)
            with log_p.open("a", encoding="utf-8") as lf:
                lf.write(f"[apk_latest] GitHub Releases error on {slug}: {type(exc).__name__}: {exc}\n")
        except Exception:
            pass
        raise
    if not isinstance(rels, list):
        return None

    candidates: list[dict[str, Any]] = []
    for rel in rels:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        apk_asset = next((a for a in (rel.get("assets") or []) if str(a.get("name") or "").lower().endswith(".apk")), None)
        if not apk_asset or not apk_asset.get("id"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        is_apk_pref = tag.lower().startswith("apk-v")
        ver_str = tag[5:] if is_apk_pref else tag.lstrip("vV")
        sem = version_manager.parse_semver(ver_str) or (0, 0, 0, 0, ())
        pub = str(rel.get("published_at") or rel.get("created_at") or "")
        candidates.append({
            "is_apk_pref": 1 if is_apk_pref else 0,
            "semver": sem,
            "published_at": pub,
            "tag": tag,
            "version_name": ver_str,
            "asset_id": str(apk_asset["id"]),
            "asset_name": str(apk_asset.get("name") or "AppHub.apk"),
            "remote_url": str(apk_asset.get("browser_download_url") or ""),
            "size_bytes": int(apk_asset.get("size") or 0),
            "notes": str(rel.get("body") or "")[:400],
        })

    if not candidates:
        return None
    # Preferisci apk-v* se presenti, poi ordina per SemVer e data pubblicazione decrescenti
    has_apk_pref = any(c["is_apk_pref"] == 1 for c in candidates)
    pool = [c for c in candidates if c["is_apk_pref"] == 1] if has_apk_pref else candidates
    pool.sort(key=lambda c: (c["semver"], c["published_at"]), reverse=True)
    return pool[0]


def _start_gguf_download(model_entry: dict[str, Any]) -> dict[str, Any]:
    with _model_dl_lock:
        if _model_dl_state.get("status") == "downloading":
            return {"ok": True, "already_running": True, "state": dict(_model_dl_state)}
        base_models_dir = _local_models_dir()
        files_spec = model_entry.get("files") if isinstance(model_entry.get("files"), list) else None
        if files_spec:
            sub_dir = str(model_entry.get("dest_dir") or f"models/{model_entry['id']}").strip().lstrip("/")
            if sub_dir.startswith("models/"):
                sub_dir = sub_dir[len("models/"):]
            dst_dir = base_models_dir / sub_dir
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst_label = f"{sub_dir} ({len(files_spec)} file)"
            dst_path = dst_dir
        else:
            dst_dir = base_models_dir
            dst_label = str(model_entry["filename"])
            dst_path = dst_dir / dst_label
        approx = int(model_entry.get("approx_bytes") or 0)
        try:
            free_b = shutil.disk_usage(str(dst_dir)).free
            if approx > 0 and free_b < int(approx * 1.1):
                return {"ok": False, "error": f"Spazio insufficiente ({free_b / (1024**3):.2f} GB liberi)."}
        except Exception:
            pass
        _model_dl_cancel.clear()
        _model_dl_state.update({
            "status": "downloading",
            "model_id": model_entry["id"],
            "filename": dst_label,
            "downloaded_bytes": 0,
            "total_bytes": approx,
            "progress_pct": 0.0,
            "percent": 0.0,
            "speed_mb_s": 0.0,
            "dest_path": str(dst_path),
            "error": "",
        })

    def _worker_multi() -> None:
        t0 = time.monotonic()
        done_total = 0
        est_total = max(1, approx)
        part_files: list[Path] = []
        try:
            for idx_f, fspec in enumerate(files_spec or [], 1):
                fname = str(fspec["filename"]).strip()
                furl = str(fspec["url"]).strip()
                f_dst = dst_dir / fname
                f_part = f_dst.with_suffix(f_dst.suffix + ".part")
                part_files.append(f_part)
                with _model_dl_lock:
                    _model_dl_state["filename"] = f"{fname} ({idx_f}/{len(files_spec or [])})"
                req = urllib.request.Request(furl, headers={"User-Agent": "AppHub-ModelDownloader/1.0"})
                with urllib.request.urlopen(req, timeout=45.0) as resp:
                    with f_part.open("wb") as pf:
                        while True:
                            if _model_dl_cancel.is_set():
                                raise InterruptedError("cancelled")
                            chunk = resp.read(262144)
                            if not chunk:
                                break
                            pf.write(chunk)
                            done_total += len(chunk)
                            dt = max(0.1, time.monotonic() - t0)
                            pct_capped = min(99.9, round((done_total / max(est_total, done_total)) * 100.0, 1))
                            with _model_dl_lock:
                                _model_dl_state["downloaded_bytes"] = done_total
                                _model_dl_state["progress_pct"] = pct_capped
                                _model_dl_state["percent"] = pct_capped
                                _model_dl_state["speed_mb_s"] = round((done_total / (1024 * 1024)) / dt, 2)
                f_part.replace(f_dst)
            with _model_dl_lock:
                _model_dl_state.update({
                    "status": "done",
                    "progress_pct": 100.0,
                    "percent": 100.0,
                    "downloaded_bytes": done_total,
                    "total_bytes": done_total,
                    "filename": dst_label,
                    "error": "",
                })
        except InterruptedError:
            for pf in part_files:
                try:
                    pf.unlink(missing_ok=True)
                except Exception:
                    pass
            with _model_dl_lock:
                _model_dl_state.update({"status": "cancelled", "error": "Download annullato."})
        except Exception as exc:
            for pf in part_files:
                try:
                    pf.unlink(missing_ok=True)
                except Exception:
                    pass
            with _model_dl_lock:
                _model_dl_state.update({"status": "error", "error": f"{type(exc).__name__}: {exc}"})

    if files_spec:
        threading.Thread(target=_worker_multi, name="apphub-opus-dl", daemon=True).start()
        return {"ok": True, "state": dict(_model_dl_state)}

    def _worker() -> None:
        dst = dst_path
        part = dst.with_suffix(dst.suffix + ".part")
        t0 = time.monotonic()
        done = 0
        try:
            req = urllib.request.Request(model_entry["url"], headers={"User-Agent": "AppHub-ModelDownloader/1.0"})
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if (cl and str(cl).isdigit()) else int(model_entry.get("approx_bytes") or 0)
                with _model_dl_lock:
                    _model_dl_state["total_bytes"] = total
                with part.open("wb") as pf:
                    while True:
                        if _model_dl_cancel.is_set():
                            raise InterruptedError("cancelled")
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        pf.write(chunk)
                        done += len(chunk)
                        dt = max(0.1, time.monotonic() - t0)
                        pct = round((done / total) * 100.0, 1) if total > 0 else 0.0
                        pct_capped = min(99.9, pct)
                        with _model_dl_lock:
                            _model_dl_state["downloaded_bytes"] = done
                            _model_dl_state["progress_pct"] = pct_capped
                            _model_dl_state["percent"] = pct_capped
                            _model_dl_state["speed_mb_s"] = round((done / (1024 * 1024)) / dt, 2)
            part.replace(dst)
            with _model_dl_lock:
                _model_dl_state.update({
                    "status": "done",
                    "progress_pct": 100.0,
                    "percent": 100.0,
                    "downloaded_bytes": done,
                    "error": "",
                })
        except InterruptedError:
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
            with _model_dl_lock:
                _model_dl_state.update({"status": "cancelled", "error": "Download annullato."})
        except Exception as exc:
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
            with _model_dl_lock:
                _model_dl_state.update({"status": "error", "error": f"{type(exc).__name__}: {exc}"})

    threading.Thread(target=_worker, name="apphub-gguf-dl", daemon=True).start()
    return {"ok": True, "state": dict(_model_dl_state)}


def _is_private_client(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip.is_loopback or ip.is_private:
        return True
    # Tailscale CGNAT range 100.64.0.0/10
    if isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("100.64.0.0/10"):
        return True
    return False


def _due_label(due_iso: str) -> str:
    try:
        d = datetime.strptime(due_iso[:10], "%Y-%m-%d").date()
        delta = (d - datetime.now().date()).days
        if delta < 0:
            return f"scaduto da {abs(delta)}g"
        if delta == 0:
            return "oggi"
        if delta == 1:
            return "domani"
        return f"tra {delta}g"
    except Exception:
        return due_iso[:10]


def _build_widget_summary(cfg: dict[str, Any], plugins_host: morning_plugins.PluginHost) -> dict[str, Any]:
    today_dt = datetime.now().date()
    today_str = today_dt.strftime("%Y-%m-%d")
    in_7d_str = (today_dt + timedelta(days=7)).strftime("%Y-%m-%d")
    wid = mc.current_week_id()
    deadlines: list[dict[str, str]] = []

    conn = mc.connect_db(cfg)
    try:
        # 1. Progetti attivi con `due_date`
        try:
            rows = conn.execute(
                "SELECT id, title, due_date FROM active_projects WHERE status='attivo' AND due_date != '' ORDER BY due_date ASC LIMIT 5"
            ).fetchall()
            for r in rows:
                deadlines.append({
                    "id": f"proj_{r['id']}",
                    "title": r["title"],
                    "due_date": r["due_date"][:10],
                    "due_label": _due_label(r["due_date"]),
                    "source": "progetti",
                    "deep_link": "/?tab=projects",
                })
        except Exception:
            pass

        # 3. Elementi snooze in scadenza / final_decision_only
        try:
            rows = conn.execute(
                """
                SELECT id, title, snooze_until, final_decision_only
                FROM seen_items
                WHERE final_decision_only = 1 OR (status='snoozed' AND snooze_until IS NOT NULL AND substr(snooze_until,1,10) <= ?)
                ORDER BY final_decision_only DESC, snooze_until ASC
                LIMIT 3
                """,
                (in_7d_str,),
            ).fetchall()
            for r in rows:
                due_d = (r["snooze_until"] or today_str)[:10]
                deadlines.append({
                    "id": f"item_{r['id']}",
                    "title": r["title"][:60],
                    "due_date": due_d,
                    "due_label": "decisione finale" if r["final_decision_only"] else _due_label(due_d),
                    "source": "tribunale",
                    "deep_link": "/?tab=deck",
                })
        except Exception:
            pass

        # 4. Promemoria fine settimana (Ven–Dom) se restano notizie unread prima del reset di lunedì
        unread_news = conn.execute(
            "SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND status='unread' AND summary_status != 'pending'",
            (wid,),
        ).fetchone()["c"]
        if datetime.now().weekday() >= 4 and unread_news > 0:
            days_to_mon = 7 - datetime.now().weekday()
            mon_str = (today_dt + timedelta(days=days_to_mon)).strftime("%Y-%m-%d")
            deadlines.append({
                "id": f"news_reset_{wid}",
                "title": f"{unread_news} notizie non lette prima del reset",
                "due_date": mon_str,
                "due_label": _due_label(mon_str),
                "source": "notizie",
                "deep_link": "/?tab=news",
            })

        # 5. Eventi futuri di tipo `deadline` pubblicati su `core_events`
        try:
            ev_rows = conn.execute(
                "SELECT id, source_plugin, payload_json FROM core_events WHERE event_type='deadline' ORDER BY id DESC LIMIT 10"
            ).fetchall()
            for er in ev_rows:
                pl = json.loads(er["payload_json"] or "{}")
                dd = str(pl.get("due_date") or "")[:10]
                if dd and dd >= today_str:
                    deadlines.append({
                        "id": f"ev_{er['id']}",
                        "title": str(pl.get("title") or "Scadenza")[:60],
                        "due_date": dd,
                        "due_label": _due_label(dd),
                        "source": er["source_plugin"],
                        "deep_link": str(pl.get("deep_link") or "/"),
                    })
        except Exception:
            pass

        active_proj_cnt = conn.execute("SELECT COUNT(*) AS c FROM active_projects WHERE status='attivo'").fetchone()["c"]
        stats = mc.get_stats(conn)
    finally:
        conn.close()

    # 2. Alimenti in scadenza (prossimi 7 gg) da `cucina_dispensa.db` solo se plugin attivo (fault-isolated)
    try:
        plugs = {p["id"]: p for p in plugins_host.discover()}
        cuc = plugs.get("cucina_dispensa")
        if cuc and cuc.get("season_status") == "active" and cuc.get("enabled"):
            pconn = morning_plugins.connect_plugin_db("cucina_dispensa", cuc.get("db_name"))
            try:
                rows = pconn.execute(
                    """
                    SELECT p.ingredient_id, i.name_it, p.expires_at
                    FROM pantry_items p
                    JOIN ingredients i ON i.id = p.ingredient_id
                    WHERE p.expires_at != '' AND substr(p.expires_at,1,10) <= ?
                    ORDER BY p.expires_at ASC
                    LIMIT 5
                    """,
                    (in_7d_str,),
                ).fetchall()
                for r in rows:
                    dd = r["expires_at"][:10]
                    deadlines.append({
                        "id": f"food_{r['ingredient_id']}",
                        "title": f"In scadenza: {r['name_it']}",
                        "due_date": dd,
                        "due_label": _due_label(dd),
                        "source": "cucina_dispensa",
                        "deep_link": "/?tab=hub",
                    })
            finally:
                pconn.close()
    except Exception:
        pass

    deadlines.sort(key=lambda x: (x.get("due_date") or "9999-12-31", x.get("id") or ""))
    return {
        "generated_at": mc.utc_now_iso(),
        "secchio_urls": {
            "text": "/?action=secchio",
            "voice": "/?action=secchio&mode=voice",
        },
        "deadlines": deadlines[:5],
        "counts": {
            "news_unread": int(unread_news),
            "active_projects": int(active_proj_cnt),
            "pending_jobs": int(stats["pending_jobs"]),
        },
    }


def _global_search(cfg: dict[str, Any], plugins_host: morning_plugins.PluginHost, q: str, scope: str = "all", limit: int = 30) -> dict[str, Any]:
    """Ricerca read-only fault-isolated cross-app su `state.db` e sui plugin DB attivi."""
    q_clean = (q or "").strip()
    if not q_clean:
        return {"query": "", "scope": scope, "results": [], "counts_by_app": {}, "searched_apps": [], "skipped_dormant": []}

    q_low = q_clean.lower()
    like = f"%{q_low}%"
    lim_total = max(5, min(100, int(limit or 30)))
    scope_l = (scope or "all").strip().lower()

    results: list[dict[str, Any]] = []
    searched_apps: list[str] = []
    skipped_dormant: list[str] = []

    def _score(title: str, snippet: str = "") -> int:
        tl = (title or "").strip().lower()
        if tl == q_low:
            return 100
        if tl.startswith(q_low):
            return 80
        if q_low in tl:
            return 60
        if q_low in (snippet or "").lower():
            return 30
        return 10

    def _add(app_id: str, app_label: str, kind: str, item_id: Any, title: str, snippet: str, meta: str, route: str) -> None:
        t_s = str(title or "").strip()
        if not t_s:
            return
        sn_s = str(snippet or "").strip().replace("\n", " ")[:140]
        results.append({
            "app_id": app_id,
            "app_label": app_label,
            "kind": kind,
            "id": str(item_id),
            "title": t_s,
            "snippet": sn_s,
            "meta": str(meta or ""),
            "route": route,
            "_score": _score(t_s, sn_s),
        })

    def _ro_conn(db_path: Path) -> sqlite3.Connection | None:
        if not db_path.is_file():
            return None
        try:
            con = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True, timeout=2.0)
            con.row_factory = sqlite3.Row
            return con
        except Exception:
            return None

    # 1. Core: morning_ai (state.db)
    if scope_l in ("all", "morning_ai"):
        searched_apps.append("morning_ai")
        ccon = _ro_conn(mc.resolve_path(cfg["paths"]["db"]))
        if ccon:
            try:
                try:
                    for r in ccon.execute(
                        "SELECT id, title, summary_it, source FROM news_items WHERE lower(title) LIKE ? OR lower(COALESCE(summary_it,'')) LIKE ? LIMIT 8",
                        (like, like),
                    ).fetchall():
                        _add("morning_ai", "MorningAI", "notizia", r["id"], r["title"], r["summary_it"] or "", r["source"] or "", f"#/notizia/{r['id']}")
                except Exception:
                    pass
                try:
                    for r in ccon.execute(
                        "SELECT id, title, status, miccia_5min FROM active_projects WHERE lower(title) LIKE ? OR lower(COALESCE(miccia_5min,'')) LIKE ? LIMIT 6",
                        (like, like),
                    ).fetchall():
                        _add("morning_ai", "MorningAI", "progetto", r["id"], r["title"], r["miccia_5min"] or "", r["status"] or "", "#/app/morning_ai/progetti")
                except Exception:
                    pass
                try:
                    for r in ccon.execute(
                        "SELECT id, raw_text, summary_it FROM chiacchiere WHERE lower(COALESCE(raw_text,'')) LIKE ? OR lower(COALESCE(summary_it,'')) LIKE ? LIMIT 6",
                        (like, like),
                    ).fetchall():
                        _add("morning_ai", "MorningAI", "chiacchiera", r["id"], (r["summary_it"] or r["raw_text"] or "")[:70], r["raw_text"] or "", "", "#/app/morning_ai/libreria")
                except Exception:
                    pass
                try:
                    fts_res = mc.search_fts(ccon, q_clean, limit=6)
                    for fr in fts_res:
                        _add("morning_ai", "MorningAI", "nota", fr.get("item_id") or fr.get("id") or "", fr.get("title") or "Nota", fr.get("snippet") or "", fr.get("source") or "", "#/app/morning_ai/libreria")
                except Exception:
                    pass
            finally:
                ccon.close()

    # 2. Plugin DBs (fault-isolated, skip dormant)
    plugs = {p["id"]: p for p in plugins_host.discover()}

    def _active_plugin_conn(pid: str) -> sqlite3.Connection | None:
        if scope_l not in ("all", pid):
            return None
        meta = plugs.get(pid)
        if not meta or meta.get("season_status") != "active" or not meta.get("enabled"):
            if scope_l in ("all", pid) and meta:
                skipped_dormant.append(pid)
            return None
        con = _ro_conn(morning_plugins.get_plugin_db_path(pid, meta.get("db_name")))
        if con:
            searched_apps.append(pid)
        return con

    # cucina_dispensa
    if (con := _active_plugin_conn("cucina_dispensa")):
        try:
            for r in con.execute(
                "SELECT id, title, cuisine, meal_type, steps_it, COALESCE(description_it,'') AS description_it FROM recipes WHERE lower(title) LIKE ? OR lower(cuisine) LIKE ? OR lower(COALESCE(description_it,'')) LIKE ? OR lower(steps_it) LIKE ? LIMIT 8",
                (like, like, like, like),
            ).fetchall():
                _add("cucina_dispensa", "Cucina", "ricetta", r["id"], r["title"], r["description_it"] or r["steps_it"] or "", f"{r['cuisine']} · {r['meal_type']}", "#/app/cucina_dispensa/ricettario")
            for r in con.execute(
                "SELECT p.ingredient_id, i.name_it, p.qty, p.unit FROM pantry_items p JOIN ingredients i ON i.id=p.ingredient_id WHERE lower(i.name_it) LIKE ? LIMIT 6",
                (like,),
            ).fetchall():
                _add("cucina_dispensa", "Cucina", "dispensa", r["ingredient_id"], r["name_it"], f"{r['qty']} {r['unit']}", "in dispensa", "#/app/cucina_dispensa/dispensa")
        except Exception:
            pass
        finally:
            con.close()

    # palestra
    if (con := _active_plugin_conn("palestra")):
        try:
            for r in con.execute(
                "SELECT id, name_it, primary_muscle_id, instructions_it FROM exercises WHERE lower(name_it) LIKE ? OR lower(primary_muscle_id) LIKE ? OR lower(instructions_it) LIKE ? LIMIT 8",
                (like, like, like),
            ).fetchall():
                _add("palestra", "Palestra", "esercizio", r["id"], r["name_it"], r["instructions_it"] or "", r["primary_muscle_id"] or "", "#/app/palestra/esercizi")
            for r in con.execute(
                "SELECT id, title, env, notes FROM workout_plans WHERE lower(title) LIKE ? OR lower(notes) LIKE ? LIMIT 5",
                (like, like),
            ).fetchall():
                _add("palestra", "Palestra", "scheda", r["id"], r["title"], r["notes"] or "", r["env"] or "", "#/app/palestra/schede")
        except Exception:
            pass
        finally:
            con.close()

    # umore_mente
    if (con := _active_plugin_conn("umore_mente")):
        try:
            for r in con.execute(
                "SELECT id, entry_date, mood, note_raw FROM mood_entries WHERE lower(COALESCE(note_raw,'')) LIKE ? OR lower(COALESCE(fact_text,'')) LIKE ? LIMIT 6",
                (like, like),
            ).fetchall():
                _add("umore_mente", "Umore & Mente", "check-in", r["id"], f"Check-in {r['entry_date']}", r["note_raw"] or "", f"umore {r['mood']}/5", "#/app/umore_mente")
            for r in con.execute(
                "SELECT id, title, author_or_source, body_it FROM advice_library WHERE lower(title) LIKE ? OR lower(COALESCE(author_or_source,'')) LIKE ? OR lower(body_it) LIKE ? LIMIT 6",
                (like, like, like),
            ).fetchall():
                _add("umore_mente", "Umore & Mente", "consiglio", r["id"], r["title"], r["body_it"] or "", r["author_or_source"] or "", "#/app/umore_mente")
        except Exception:
            pass
        finally:
            con.close()

    # film_serie
    if (con := _active_plugin_conn("film_serie")):
        try:
            for r in con.execute(
                "SELECT id, title, media_type, year, synopsis_it FROM media_items WHERE lower(title) LIKE ? OR lower(COALESCE(director_or_creator,'')) LIKE ? OR lower(synopsis_it) LIKE ? LIMIT 8",
                (like, like, like),
            ).fetchall():
                _add("film_serie", "Film & Serie", r["media_type"], r["id"], r["title"], r["synopsis_it"] or "", str(r["year"] or ""), "#/app/film_serie/videoteca")
        except Exception:
            pass
        finally:
            con.close()

    # libri
    if (con := _active_plugin_conn("libri")):
        try:
            for r in con.execute(
                "SELECT id, title, author, year, synopsis_it FROM books WHERE lower(title) LIKE ? OR lower(author) LIKE ? OR lower(synopsis_it) LIKE ? LIMIT 8",
                (like, like, like),
            ).fetchall():
                _add("libri", "Libri", "libro", r["id"], r["title"], r["synopsis_it"] or "", f"{r['author']} ({r['year']})", "#/app/libri/libreria")
            for r in con.execute(
                "SELECT q.id, q.quote_text, b.title FROM book_quotes q JOIN books b ON b.id=q.book_id WHERE lower(q.quote_text) LIKE ? LIMIT 6",
                (like,),
            ).fetchall():
                _add("libri", "Libri", "citazione", r["id"], f"“{r['quote_text'][:60]}”", r["quote_text"], r["title"], "#/app/libri/citazioni")
        except Exception:
            pass
        finally:
            con.close()

    # backlog_giochi
    if (con := _active_plugin_conn("backlog_giochi")):
        try:
            for r in con.execute(
                "SELECT id, title, platform, genres_json, notes_mechanics, COALESCE(synopsis_it,'') AS synopsis_it FROM games WHERE lower(title) LIKE ? OR lower(COALESCE(synopsis_it,'')) LIKE ? OR lower(notes_mechanics) LIKE ? OR lower(genres_json) LIKE ? LIMIT 8",
                (like, like, like, like),
            ).fetchall():
                _add("backlog_giochi", "Giochi", "gioco", r["id"], r["title"], r["synopsis_it"] or r["notes_mechanics"] or "", r["platform"] or "", "#/app/backlog_giochi/libreria")
        except Exception:
            pass
        finally:
            con.close()

    # armadio
    if (con := _active_plugin_conn("armadio")):
        try:
            for r in con.execute(
                "SELECT id, name, category, primary_color, notes FROM garments WHERE active=1 AND (lower(name) LIKE ? OR lower(category) LIKE ? OR lower(COALESCE(primary_color,'')) LIKE ? OR lower(COALESCE(notes,'')) LIKE ?) LIMIT 8",
                (like, like, like, like),
            ).fetchall():
                _add("armadio", "Armadio", "capo", r["id"], r["name"], r["notes"] or "", f"{r['category']} · {r['primary_color'] or ''}", "#/app/armadio")
        except Exception:
            pass
        finally:
            con.close()

    # orto
    if (con := _active_plugin_conn("orto")):
        try:
            for r in con.execute(
                "SELECT id, name, family, notes_it FROM crops WHERE lower(name) LIKE ? OR lower(family) LIKE ? OR lower(notes_it) LIKE ? LIMIT 6",
                (like, like, like),
            ).fetchall():
                _add("orto", "Orto", "coltura", r["id"], r["name"], r["notes_it"] or "", r["family"] or "", "#/app/orto/catalogo")
            for r in con.execute(
                "SELECT id, name, space_type, notes FROM spaces WHERE lower(name) LIKE ? OR lower(notes) LIKE ? LIMIT 5",
                (like, like),
            ).fetchall():
                _add("orto", "Orto", "spazio", r["id"], r["name"], r["notes"] or "", r["space_type"] or "", "#/app/orto/mappa")
            for r in con.execute(
                "SELECT id, action_type, log_date, notes FROM garden_logs WHERE lower(COALESCE(notes,'')) LIKE ? LIMIT 5",
                (like,),
            ).fetchall():
                _add("orto", "Orto", "log", r["id"], f"{r['action_type']} ({r['log_date']})", r["notes"] or "", "", "#/app/orto/oggi")
        except Exception:
            pass
        finally:
            con.close()

    # manutenzione_casa_auto
    if (con := _active_plugin_conn("manutenzione_casa_auto")):
        try:
            for r in con.execute(
                "SELECT id, name, asset_type, notes FROM assets WHERE lower(name) LIKE ? OR lower(asset_type) LIKE ? OR lower(notes) LIKE ? LIMIT 5",
                (like, like, like),
            ).fetchall():
                _add("manutenzione_casa_auto", "Manutenzione", "asset", r["id"], r["name"], r["notes"] or "", r["asset_type"] or "", "#/app/manutenzione_casa_auto/asset")
            for r in con.execute(
                "SELECT id, title, category, next_due_date, notes FROM maintenance_tasks WHERE lower(title) LIKE ? OR lower(category) LIKE ? OR lower(notes) LIKE ? LIMIT 6",
                (like, like, like),
            ).fetchall():
                _add("manutenzione_casa_auto", "Manutenzione", "scadenza", r["id"], r["title"], r["notes"] or "", r["next_due_date"] or r["category"] or "", "#/app/manutenzione_casa_auto/scadenze")
        except Exception:
            pass
        finally:
            con.close()

    # github_portfolio
    if (con := _active_plugin_conn("github_portfolio")):
        try:
            for tbl, knd, route in (
                ("repos", "repo", "#/app/github_portfolio/repo"),
                ("followed_repos", "seguito", "#/app/github_portfolio/seguiti"),
                ("suggested_repos", "suggerito", "#/app/github_portfolio/scopri"),
            ):
                try:
                    for r in con.execute(
                        f"SELECT full_name, description, language FROM {tbl} WHERE lower(full_name) LIKE ? OR lower(COALESCE(description,'')) LIKE ? LIMIT 6",
                        (like, like),
                    ).fetchall():
                        _add("github_portfolio", "GitHub", knd, r["full_name"], r["full_name"], r["description"] or "", r["language"] or "", route)
                except Exception:
                    pass
        finally:
            con.close()

    # calendario_agenda
    if (con := _active_plugin_conn("calendario_agenda")):
        try:
            for r in con.execute(
                "SELECT id, title, event_date, category, notes FROM events WHERE lower(title) LIKE ? OR lower(COALESCE(notes,'')) LIKE ? LIMIT 6",
                (like, like),
            ).fetchall():
                _add("calendario_agenda", "Calendario", "evento", r["id"], r["title"], r["notes"] or "", f"{r['event_date']} · {r['category']}", "#/app/calendario_agenda/settimana")
        except Exception:
            pass
        finally:
            con.close()

    # spese_budget
    if (con := _active_plugin_conn("spese_budget")):
        try:
            for r in con.execute(
                "SELECT id, expense_date, category, store_name, amount_eur, notes FROM expenses WHERE lower(COALESCE(store_name,'')) LIKE ? OR lower(COALESCE(notes,'')) LIKE ? OR lower(category) LIKE ? LIMIT 6",
                (like, like, like),
            ).fetchall():
                _add("spese_budget", "Spese", "spesa", r["id"], f"{r['store_name'] or r['category']} (€{float(r['amount_eur'] or 0):.2f})", r["notes"] or "", r["expense_date"] or "", "#/app/spese_budget")
            for r in con.execute(
                "SELECT id, title, amount_eur, next_due_date FROM recurring_expenses WHERE lower(title) LIKE ? OR lower(COALESCE(notes,'')) LIKE ? LIMIT 5",
                (like, like),
            ).fetchall():
                _add("spese_budget", "Spese", "ricorrente", r["id"], r["title"], f"€{float(r['amount_eur'] or 0):.2f}", r["next_due_date"] or "", "#/app/spese_budget")
        except Exception:
            pass
        finally:
            con.close()

    results.sort(key=lambda x: (-x["_score"], x["title"].lower()))
    trimmed = results[:lim_total]
    counts_by_app: dict[str, int] = {}
    for item in trimmed:
        item.pop("_score", None)
        aid = item["app_id"]
        counts_by_app[aid] = counts_by_app.get(aid, 0) + 1

    return {
        "query": q_clean,
        "scope": scope_l,
        "total": len(trimmed),
        "results": trimmed,
        "counts_by_app": counts_by_app,
        "searched_apps": searched_apps,
        "skipped_dormant": skipped_dormant,
    }


def _life_overview(cfg: dict[str, Any], plugins_host: morning_plugins.PluginHost, days: int = 90) -> dict[str, Any]:
    """Aggregatore read-only cross-app settimanale (~13 punti su 90 giorni), fault-isolated."""
    d_n = max(14, min(365, int(days or 90)))
    today = datetime.now().date()
    start_date = today - timedelta(days=d_n - 1)
    # Buckets settimanali (lunedì ISO)
    week_starts: list[str] = []
    cur = start_date - timedelta(days=start_date.weekday())
    while cur <= today:
        week_starts.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=7)

    def _wk_of(ds: str) -> str | None:
        s = str(ds or "")[:10]
        if len(s) != 10:
            return None
        try:
            dt = datetime.strptime(s, "%Y-%m-%d").date()
            w = (dt - timedelta(days=dt.weekday())).strftime("%Y-%m-%d")
            return w if w in week_starts else None
        except Exception:
            return None

    def _ro(path: Path) -> sqlite3.Connection | None:
        if not path.is_file():
            return None
        try:
            c = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True, timeout=2.0)
            c.row_factory = sqlite3.Row
            return c
        except Exception:
            return None

    plugs = {p["id"]: p for p in plugins_host.discover()}

    def _p_ro(pid: str) -> sqlite3.Connection | None:
        m = plugs.get(pid)
        if not m or m.get("season_status") != "active" or not m.get("enabled"):
            return None
        return _ro(morning_plugins.get_plugin_db_path(pid, m.get("db_name")))

    series_map: dict[str, dict[str, float]] = {}
    available_apps: list[str] = []
    skipped_apps: list[str] = []

    def _blank() -> dict[str, float]:
        return {w: 0.0 for w in week_starts}

    # 1. MorningAI (menu_progress + jobs/projects chiusi)
    available_apps.append("morning_ai")
    mai_pts = _blank()
    if (c := _ro(mc.resolve_path(cfg["paths"]["db"]))):
        try:
            for r in c.execute("SELECT menu_date, checks_json FROM menu_progress").fetchall():
                wk = _wk_of(r["menu_date"])
                if wk:
                    try:
                        chk = json.loads(r["checks_json"] or "{}")
                        mai_pts[wk] += sum(1 for v in chk.values() if v)
                    except Exception:
                        pass
            for r in c.execute("SELECT created_at FROM vote_history WHERE undone=0 AND vote_dir IN ('keep','done','archive')").fetchall():
                wk = _wk_of(r["created_at"])
                if wk:
                    mai_pts[wk] += 1
        except Exception:
            pass
        finally:
            c.close()
    series_map["morning_ai"] = mai_pts

    # 2. Palestra (volume kg settimanale)
    pal_pts = _blank()
    if (c := _p_ro("palestra")):
        available_apps.append("palestra")
        try:
            for r in c.execute(
                "SELECT w.workout_date, ws.reps, ws.weight_kg FROM workout_sets ws JOIN workouts w ON w.id=ws.workout_id"
            ).fetchall():
                wk = _wk_of(r["workout_date"])
                if wk:
                    pal_pts[wk] += float(r["reps"] or 0) * float(r["weight_kg"] or 0)
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("palestra")
    series_map["palestra"] = {k: round(v, 1) for k, v in pal_pts.items()}

    # 3. Spese (€ settimanali)
    sp_pts = _blank()
    if (c := _p_ro("spese_budget")):
        available_apps.append("spese_budget")
        try:
            for r in c.execute("SELECT expense_date, amount_eur FROM expenses").fetchall():
                wk = _wk_of(r["expense_date"])
                if wk:
                    sp_pts[wk] += float(r["amount_eur"] or 0)
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("spese_budget")
    series_map["spese_budget"] = {k: round(v, 2) for k, v in sp_pts.items()}

    # 4. Umore (media settimanale mood & stress)
    um_mood: dict[str, list[float]] = {w: [] for w in week_starts}
    um_stress: dict[str, list[float]] = {w: [] for w in week_starts}
    if (c := _p_ro("umore_mente")):
        available_apps.append("umore_mente")
        try:
            for r in c.execute("SELECT entry_date, mood, stress FROM mood_entries").fetchall():
                wk = _wk_of(r["entry_date"])
                if wk:
                    if r["mood"] is not None:
                        um_mood[wk].append(float(r["mood"]))
                    if r["stress"] is not None:
                        um_stress[wk].append(float(r["stress"]))
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("umore_mente")
    series_map["umore_mood"] = {w: round(sum(v) / len(v), 2) if v else 0.0 for w, v in um_mood.items()}
    series_map["umore_stress"] = {w: round(sum(v) / len(v), 2) if v else 0.0 for w, v in um_stress.items()}

    # 5. Film & Serie (titoli finiti)
    fs_pts = _blank()
    if (c := _p_ro("film_serie")):
        available_apps.append("film_serie")
        try:
            for r in c.execute("SELECT finished_at, updated_at FROM user_media_state WHERE status='watched'").fetchall():
                wk = _wk_of(r["finished_at"] or r["updated_at"])
                if wk:
                    fs_pts[wk] += 1
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("film_serie")
    series_map["film_serie"] = fs_pts

    # 6. Libri (libri letti)
    lb_pts = _blank()
    if (c := _p_ro("libri")):
        available_apps.append("libri")
        try:
            for r in c.execute("SELECT finished_at, updated_at FROM user_book_state WHERE status='read'").fetchall():
                wk = _wk_of(r["finished_at"] or r["updated_at"])
                if wk:
                    lb_pts[wk] += 1
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("libri")
    series_map["libri"] = lb_pts

    # 7. Backlog Giochi (ore giocate)
    bg_pts = _blank()
    if (c := _p_ro("backlog_giochi")):
        available_apps.append("backlog_giochi")
        try:
            for r in c.execute("SELECT session_date, duration_min FROM play_sessions").fetchall():
                wk = _wk_of(r["session_date"])
                if wk:
                    bg_pts[wk] += float(r["duration_min"] or 0) / 60.0
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("backlog_giochi")
    series_map["backlog_giochi"] = {k: round(v, 1) for k, v in bg_pts.items()}

    # 8. Orto (kg raccolti)
    or_pts = _blank()
    if (c := _p_ro("orto")):
        available_apps.append("orto")
        try:
            for r in c.execute("SELECT log_date, harvest_qty, harvest_unit FROM garden_logs WHERE action_type='raccolto'").fetchall():
                wk = _wk_of(r["log_date"])
                if wk:
                    q = float(r["harvest_qty"] or 0)
                    u = str(r["harvest_unit"] or "g").lower()
                    or_pts[wk] += q if u == "kg" else (q / 1000.0 if u == "g" else q * 0.15)
        except Exception:
            pass
        finally:
            c.close()
    else:
        skipped_apps.append("orto")
    series_map["orto"] = {k: round(v, 2) for k, v in or_pts.items()}

    def _pack(key: str, label: str, unit: str) -> dict[str, Any]:
        vals = [series_map[key][w] for w in week_starts]
        last = vals[-1] if vals else 0.0
        prev = vals[-2] if len(vals) >= 2 else 0.0
        return {
            "key": key,
            "label": label,
            "unit": unit,
            "values": vals,
            "latest": last,
            "delta": round(last - prev, 2),
        }

    metrics = [
        _pack("morning_ai", "MorningAI (azioni)", ""),
        _pack("palestra", "Palestra (volume)", "kg"),
        _pack("spese_budget", "Spese", "€"),
        _pack("umore_mood", "Umore medio", "/5"),
        _pack("umore_stress", "Stress medio", "/5"),
        _pack("film_serie", "Film & Serie finiti", ""),
        _pack("libri", "Libri letti", ""),
        _pack("backlog_giochi", "Giochi (ore)", "h"),
        _pack("orto", "Orto (raccolto)", "kg"),
    ]
    return {
        "days": d_n,
        "weeks": week_starts,
        "metrics": metrics,
        "available_apps": available_apps,
        "skipped_apps": skipped_apps,
    }


def _deep_stats(cfg: dict[str, Any]) -> dict[str, Any]:
    """Statistiche profonde di MorningAI Core: Tenuti vs Fatti, motivi Cimitero, ore cattura Secchio."""
    conn = mc.connect_db(cfg)
    try:
        # 1. Tenuti vs Fatti davvero (mensile ultimi 6-12 mesi)
        kept_by_m: dict[str, int] = {}
        done_by_m: dict[str, int] = {}
        for r in conn.execute("SELECT vote_dir, created_at FROM vote_history WHERE undone=0").fetchall():
            ym = str(r["created_at"] or "")[:7]
            if len(ym) != 7:
                continue
            vd = str(r["vote_dir"] or "").lower()
            if vd in ("keep", "like", "right", "save", "utile"):
                kept_by_m[ym] = kept_by_m.get(ym, 0) + 1
            elif vd in ("done", "complete", "archive", "trofeo"):
                done_by_m[ym] = done_by_m.get(ym, 0) + 1
        for r in conn.execute("SELECT menu_date, checks_json FROM menu_progress").fetchall():
            ym = str(r["menu_date"] or "")[:7]
            if len(ym) == 7:
                try:
                    chk = json.loads(r["checks_json"] or "{}")
                    cnt = sum(1 for v in chk.values() if v)
                    if cnt:
                        done_by_m[ym] = done_by_m.get(ym, 0) + cnt
                except Exception:
                    pass
        months = sorted(set(list(kept_by_m.keys()) + list(done_by_m.keys())))[-12:]
        kept_vs_done = [
            {"month": m, "kept": kept_by_m.get(m, 0), "done": done_by_m.get(m, 0)}
            for m in months
        ]

        # 2. Distribuzione motivi Cimitero
        reasons_map: dict[str, int] = {}
        total_cem = 0
        for r in conn.execute("SELECT close_reason, autopsy_problem FROM projects WHERE status IN ('cimitero','abbandonato','closed')").fetchall():
            total_cem += 1
            raw = str(r["close_reason"] or r["autopsy_problem"] or "").strip().lower()
            if any(k in raw for k in ("grosso", "grande", "lungo", "scope")):
                cat = "troppo grosso"
            elif any(k in raw for k in ("noia", "interesse", "stuf")):
                cat = "noia"
            elif any(k in raw for k in ("muro", "tecnic", "bug", "bloc")):
                cat = "muro tecnico"
            elif any(k in raw for k in ("superat", "vecch", "obsolet")):
                cat = "superato"
            else:
                cat = "altro"
            reasons_map[cat] = reasons_map.get(cat, 0) + 1
        cemetery_reasons = [
            {
                "reason": k,
                "count": v,
                "pct": round((v / total_cem) * 100.0, 1) if total_cem else 0.0,
            }
            for k, v in sorted(reasons_map.items(), key=lambda x: -x[1])
        ]

        # 3. Mappa orari cattura Secchio (00-23)
        hours = [0] * 24
        for r in conn.execute("SELECT created_at FROM raw_inputs").fetchall():
            ts = str(r["created_at"] or "")
            if len(ts) >= 13:
                try:
                    hh = int(ts[11:13])
                    if 0 <= hh <= 23:
                        hours[hh] += 1
                except Exception:
                    pass
        capture_hours = [{"hour": f"{h:02d}", "count": hours[h]} for h in range(24)]

        return {
            "kept_vs_done": kept_vs_done,
            "cemetery_total": total_cem,
            "cemetery_reasons": cemetery_reasons,
            "capture_hours": capture_hours,
        }
    finally:
        conn.close()


def _safe_digest(cfg: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    p = mc.resolve_path(cfg["paths"]["latest_digest"])
    if not p.exists():
        return None, True
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None, True
    is_stale = data.get("date") != mc.local_today_str()
    return data, is_stale


def _fallback_menu() -> dict[str, Any]:
    return {
        "label": "Menu di riserva offline (PC spento)",
        "piatto": "Apri 1 lettura già salvata nella sala d'attesa",
        "contorno": "Rivedi 3 flashcard del tutor_quiz_pack sul telefono",
        "dessert": "Pausa fuori dallo schermo",
    }


def _safe_filename(name: str) -> bool:
    if not name or "/" in name or "\\" in name or ".." in name:
        return False
    return bool(re.match(r"^[A-Za-z0-9._-]+$", name))


def _apply_vote_extended(
    cfg: dict[str, Any],
    conn,
    payload: dict[str, Any],
    source: str = "app",
) -> dict[str, Any]:
    item_id = str(payload.get("item_id") or "").strip()
    raw_dir = str(payload.get("direction") or payload.get("action") or "").strip().lower()
    if not item_id:
        raise ValueError("item_id mancante")

    dir_map = {
        "keep": "right",
        "right": "right",
        "discard": "left",
        "burn": "left",
        "left": "left",
        "deepen": "up",
        "up": "up",
        "snooze": "down",
        "down": "down",
    }
    direction = dir_map.get(raw_dir)
    if not direction:
        raise ValueError(f"Direzione/azione non valida: {raw_dir}")

    row = conn.execute("SELECT * FROM seen_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise KeyError(f"Scheda non trovata: {item_id}")

    # Eutanasia dopo 3 snooze: blocca altri snooze
    final_only = bool(row["final_decision_only"]) if "final_decision_only" in row.keys() else False
    if final_only and direction == "down":
        raise ValueError("final_decision_only: snooze non più consentito (solo 'Fallo oggi' o 'Brucialo')")

    # Se active_cap_blocked e si vuole promuovere/mettere attivo un progetto, gestisce pausa/cimitero del progetto scelto
    pause_project_id = str(payload.get("pause_project_id") or "").strip()
    pause_target = str(payload.get("pause_target") or "cimitero").strip().lower()
    paused_info = None
    if pause_project_id and pause_target in {"cimitero", "pausa"}:
        new_proj_status = "cimitero" if pause_target == "cimitero" else "cimitero"
        conn.execute(
            "UPDATE projects SET status=?, close_reason=?, updated_at=? WHERE id=?",
            (new_proj_status, f"messo in {pause_target} per tetto 2 attivi", mc.utc_now_iso(), pause_project_id),
        )
        conn.commit()
        paused_info = {"project_id": pause_project_id, "new_status": new_proj_status}

    # Normalizza mode ("tutor"/"teoria" -> "teoria", "daprovare"/"da_provare" -> "da_provare")
    raw_mode = str(payload.get("mode") or payload.get("target") or "").strip().lower()
    if raw_mode in {"tutor", "teoria"}:
        mode = "teoria"
    elif raw_mode in {"daprovare", "da_provare"}:
        mode = "da_provare"
    elif raw_mode in {"morning", "urgent_fast", "urgent_deep", "integra", "fondi", "cestina"}:
        mode = raw_mode
    else:
        mode = ""

    snooze_days = payload.get("snooze_days", 7)
    if isinstance(snooze_days, str):
        sd_low = snooze_days.lower().strip()
        if sd_low in {"tribunale", "0", "0d"}:
            snooze_days = 0
        elif sd_low.endswith("d") and sd_low[:-1].isdigit():
            snooze_days = int(sd_low[:-1])
        else:
            snooze_days = 7
    else:
        snooze_days = int(snooze_days)

    res = mc.apply_vote(
        cfg,
        conn,
        item_id=item_id,
        direction=direction,
        mode=mode if mode not in {"integra", "fondi", "cestina"} else ("teoria" if mode != "cestina" else "trash"),
        snooze_days=snooze_days,
        source=source,
    )
    if paused_info:
        res["paused_project"] = paused_info
    if mode in {"integra", "fondi", "cestina"}:
        res["twin_action"] = mode
    return res


def _derive_site_url(feed_url: str) -> str:
    try:
        p = urllib.parse.urlsplit(feed_url)
        if p.scheme in {"http", "https"} and p.netloc:
            return f"{p.scheme}://{p.netloc}"
    except Exception:
        pass
    return ""


def _enrich_feed_suggestions(suggestions: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    out = []
    for s in suggestions or []:
        item = dict(s)
        if not item.get("site_url") and item.get("url"):
            item["site_url"] = _derive_site_url(str(item["url"]))
        if cfg is not None and item.get("url"):
            item["already_added"] = mc.is_feed_in_config(cfg, str(item["url"]))
        out.append(item)
    return out


def _maybe_spawn_news_summary_worker(cfg: dict[str, Any]) -> bool:
    sem = mc.get_semaphore_status(cfg)
    if sem.get("locked"):
        return False
    agent_py = mc.BASE_DIR / "morning_agent.py"
    if not agent_py.exists():
        return False
    log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "news_summary_worker.log"
    creationflags = os_compat.subprocess_no_window_flag()
    cmd = [sys.executable, str(agent_py), "--drain-pending-news"]
    if mc.DATA_DIR != (mc.BASE_DIR / "data").resolve():
        cmd.extend(["--data-dir", str(mc.DATA_DIR)])
    if mc.CONFIG_PATH != (mc.BASE_DIR / "config.json").resolve():
        cmd.extend(["--config", str(mc.CONFIG_PATH)])
    with log_path.open("a", encoding="utf-8") as lf:
        lf.write(f"[{mc.utc_now_iso()}] SPAWN morning_agent.py --drain-pending-news\n")
        subprocess.Popen(
            cmd,
            cwd=str(mc.BASE_DIR),
            stdout=lf,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
    return True


def _maybe_spawn_urgent_worker(cfg: dict[str, Any]) -> bool:
    if not cfg.get("app", {}).get("auto_spawn_urgent_worker", True):
        return False
    sem = mc.get_semaphore_status(cfg)
    if sem.get("locked"):
        return False
    agent_py = mc.BASE_DIR / "morning_agent.py"
    if not agent_py.exists():
        return False
    log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "urgent_worker.log"
    creationflags = os_compat.subprocess_no_window_flag()
    cmd = [sys.executable, str(agent_py), "--only-urgent"]
    if mc.DATA_DIR != (mc.BASE_DIR / "data").resolve():
        cmd.extend(["--data-dir", str(mc.DATA_DIR)])
    if mc.CONFIG_PATH != (mc.BASE_DIR / "config.json").resolve():
        cmd.extend(["--config", str(mc.CONFIG_PATH)])
    with log_path.open("a", encoding="utf-8") as lf:
        lf.write(f"[{mc.utc_now_iso()}] SPAWN morning_agent.py --only-urgent\n")
        subprocess.Popen(
            cmd,
            cwd=str(mc.BASE_DIR),
            stdout=lf,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
    return True


def _record_sync_event(conn, event_id: str, kind: str) -> bool:
    """Ritorna True se è un nuovo evento, False se già elaborato (idempotenza)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO sync_events(client_event_id, kind, applied_at) VALUES (?, ?, ?)",
        (event_id, kind, mc.utc_now_iso()),
    )
    return cur.rowcount > 0


_algo_fetch_lock = threading.Lock()
_algo_fetch_state: dict[str, Any] = {
    "status": "idle",
    "phase": "idle",
    "progress_pct": 0,
    "started_at": "",
    "started_mono": None,
    "elapsed_sec": 0,
    "feeds_total": 0,
    "feeds_done": 0,
    "current_source": "",
    "fetched_count": 0,
    "inserted_count": 0,
    "skipped_count": 0,
    "errors": [],
    "last_message": "",
    "finished_at": "",
}


def _get_algo_fetch_snapshot_unlocked() -> dict[str, Any]:
    snap = {k: v for k, v in _algo_fetch_state.items() if k != "started_mono"}
    if snap.get("status") == "running" and _algo_fetch_state.get("started_mono") is not None:
        snap["elapsed_sec"] = max(0, int(time.monotonic() - _algo_fetch_state["started_mono"]))
    snap["ok"] = snap.get("status") != "error"
    return snap


def _get_algo_fetch_snapshot() -> dict[str, Any]:
    with _algo_fetch_lock:
        return _get_algo_fetch_snapshot_unlocked()


_algo_upgrade_lock = threading.Lock()
_algo_upgrade_state: dict[str, Any] = {
    "status": "idle",
    "started_at": "",
    "started_mono": None,
    "elapsed_sec": 0,
    "total": 0,
    "done": 0,
    "eta_sec": None,
    "current_title": "",
    "engine_used": "",
    "engine_label": "",
    "errors": [],
    "last_message": "",
    "finished_at": "",
}


def _get_algo_upgrade_snapshot_unlocked() -> dict[str, Any]:
    snap = {k: v for k, v in _algo_upgrade_state.items() if k not in ("started_mono", "item_started_mono")}
    if snap.get("status") == "running":
        sm = _algo_upgrade_state.get("started_mono")
        if sm is not None:
            snap["elapsed_sec"] = max(0, int(time.monotonic() - sm))
        elif snap.get("started_at"):
            try:
                dt = datetime.fromisoformat(str(snap["started_at"]).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                snap["elapsed_sec"] = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
            except Exception:
                pass
        ism = _algo_upgrade_state.get("item_started_mono")
        snap["item_elapsed_sec"] = max(0, int(time.monotonic() - ism)) if ism is not None else 0
        done_i = int(snap.get("done") or 0)
        tot_i = int(snap.get("total") or 0)
        el_i = int(snap.get("elapsed_sec") or 0)
        if done_i > 0 and tot_i > done_i and el_i > 0:
            snap["eta_sec"] = max(1, int(round((el_i / done_i) * (tot_i - done_i))))
        else:
            snap["eta_sec"] = None
    else:
        snap.setdefault("item_elapsed_sec", 0)
    snap.setdefault("last_prompt_tokens", None)
    snap.setdefault("last_gen_tokens", None)
    snap.setdefault("last_tps", None)
    snap["ok"] = snap.get("status") != "error"
    return snap


def _get_algo_upgrade_snapshot() -> dict[str, Any]:
    with _algo_upgrade_lock:
        return _get_algo_upgrade_snapshot_unlocked()


def consume_schedule_skip_if_due(cfg: dict[str, Any], cfg_path: Path, today_str: str | None = None) -> bool:
    """
    Se `news_upgrade_schedule.skip_next_date` coincide con oggi (YYYY-MM-DD),
    azzera `skip_next_date = None`, salva `config.json` e ritorna True (salta questo giro).
    """
    today = today_str or datetime.now().strftime("%Y-%m-%d")
    sched = cfg.get("news_upgrade_schedule")
    if not isinstance(sched, dict):
        return False
    if str(sched.get("skip_next_date") or "").strip() == today:
        sched["skip_next_date"] = None
        cfg["news_upgrade_schedule"] = sched
        tmp = cfg_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cfg_path)
        return True
    return False


class AppState:
    def __init__(self, config_path: Path):
        self.config_path = config_path
        self.cfg = mc.load_config(config_path)
        try:
            mc.init_db(self.cfg)
        except Exception as _db_exc:
            if "locked" not in str(_db_exc).lower():
                raise
            print(f"[MorningApp] DB momentaneamente bloccato (migrazione rinviata): {_db_exc}", flush=True)
        self.token = mc.ensure_app_token(self.cfg)
        self.cookie_name = self.cfg.get("app", {}).get("session_cookie_name", "morningai_session")
        self.sessions: set[str] = set()
        self.plugins = morning_plugins.PluginHost()

    def reload_cfg(self) -> dict[str, Any]:
        self.cfg = mc.load_config(self.config_path)
        return self.cfg

    def verify_token(self, candidate: str) -> bool:
        if not candidate:
            return False
        return hmac.compare_digest(candidate.encode("utf-8"), self.token.encode("utf-8"))

    def create_session(self) -> str:
        sid = hashlib.sha256(f"{secrets.token_hex(24)}:{self.token}".encode("utf-8")).hexdigest()
        self.sessions.add(sid)
        return sid

    def revoke_session(self, sid: str) -> None:
        self.sessions.discard(sid)


def make_handler(state: AppState):
    class MorningHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:
            # Log essenziali senza mai stampare query string o token
            path_only = urllib.parse.urlsplit(self.path).path
            sys.stderr.write(f"[MorningApp] {self.address_string()} {self.command} {path_only}\n")

        def _send_json(
            self,
            status: int,
            data: Any,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            if length > 2 * 1024 * 1024:
                raise ValueError("Payload troppo grande")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise ValueError("JSON oggetto richiesto")
            return obj

        def _session_id_from_cookie(self) -> str:
            raw_cookie = self.headers.get("Cookie")
            if not raw_cookie:
                return ""
            c = SimpleCookie()
            try:
                c.load(raw_cookie)
            except Exception:
                return ""
            morsel = c.get(state.cookie_name)
            return morsel.value if morsel else ""

        def _auth_method(self) -> str | None:
            auth_h = self.headers.get("Authorization") or ""
            if auth_h.lower().startswith("bearer "):
                tok = auth_h[7:].strip()
                if state.verify_token(tok):
                    return "bearer"
            sid = self._session_id_from_cookie()
            if sid and sid in state.sessions:
                return "cookie"
            # Modalità senza attrito su localhost / LAN Private / Tailscale
            auth_mode = str(state.cfg.get("app", {}).get("auth_mode", "token")).lower()
            if auth_mode == "none_on_private" and _is_private_client(self.client_address[0]):
                return "private_bypass"
            return None

        def _check_csrf(self) -> bool:
            if self.headers.get("X-MorningAI-CSRF") == "1":
                return True
            origin = self.headers.get("Origin") or ""
            host = self.headers.get("Host") or ""
            if origin and host:
                parsed = urllib.parse.urlsplit(origin)
                if parsed.netloc == host:
                    return True
            return False

        def _require_auth(self, mutating: bool = False) -> bool:
            method = self._auth_method()
            if not method:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized", "message": "Token richiesto"})
                return False
            if mutating and method == "cookie" and not self._check_csrf():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "csrf_blocked", "message": "Header CSRF o Origin mancante"})
                return False
            return True

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            if ".." in clean or "\\" in clean:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_path"})
                return
            target = (WEB_DIR / clean).resolve()
            if str(target).startswith(str(WEB_DIR.resolve())) and target.is_dir():
                idx = (target / "index.html").resolve()
                if idx.is_file():
                    target = idx
            if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
                # Fallback SPA solo per percorsi senza estensione
                if "." not in Path(clean).name:
                    target = (WEB_DIR / "index.html").resolve()
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                    return
            mime, _ = mimetypes.guess_type(str(target))
            ctype = mime or "application/octet-stream"
            if ctype.startswith("text/") or ctype in {"application/javascript", "application/json", "application/manifest+json"}:
                ctype += "; charset=utf-8"
            raw = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if target.name == "sw.js":
                self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(raw)

        # ------------------------------------------------------------------
        # GET
        # ------------------------------------------------------------------
        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path.startswith("/plugins/"):
                # Serve asset frontend dei plugin (.js, .css, .svg, .webp, .png) con check anti path-traversal
                parts = path[len("/plugins/"):].split("/", 1)
                if len(parts) == 2 and _safe_filename(parts[0]) and ".." not in parts[1]:
                    rel = parts[1].lstrip("/")
                    ext = Path(rel).suffix.lower()
                    mime_map = {
                        ".js": "application/javascript; charset=utf-8",
                        ".css": "text/css; charset=utf-8",
                        ".svg": "image/svg+xml",
                        ".webp": "image/webp",
                        ".png": "image/png",
                    }
                    if ext in mime_map:
                        plugin_root = (morning_plugins.PLUGINS_DIR / parts[0]).resolve()
                        target = (plugin_root / rel).resolve()
                        if str(target).startswith(str(plugin_root)) and target.is_file():
                            raw = target.read_bytes()
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", mime_map[ext])
                            self.send_header("Content-Length", str(len(raw)))
                            self.send_header("Cache-Control", "no-cache")
                            self.end_headers()
                            self.wfile.write(raw)
                            return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "plugin_asset_not_found"})
                return

            if not path.startswith("/api/"):
                self._serve_static(path)
                return

            cfg = state.reload_cfg()

            # Plugin API mount: /api/p/<id>/...
            if path.startswith("/api/p/"):
                if not self._require_auth(mutating=False):
                    return
                rest = path[len("/api/p/"):]
                parts = rest.split("/", 1)
                pid = parts[0]
                sub = "/" + parts[1] if len(parts) > 1 else "/"
                st, payload = state.plugins.dispatch_api(pid, "GET", sub, qs, {}, cfg)
                if isinstance(payload, dict) and "_raw_bytes" in payload:
                    raw_b = payload["_raw_bytes"]
                    self.send_response(st)
                    self.send_header("Content-Type", payload.get("_content_type", "application/octet-stream"))
                    if payload.get("_filename"):
                        self.send_header("Content-Disposition", f'attachment; filename="{payload["_filename"]}"')
                    self.send_header("Content-Length", str(len(raw_b)))
                    self.end_headers()
                    self.wfile.write(raw_b)
                    return
                self._send_json(st, payload)
                return

            # Public endpoints
            if path == "/api/v1/system/features":
                conn = mc.connect_db(cfg)
                try:
                    def _tbl_cnt(name: str) -> int:
                        try:
                            r = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
                            return int(conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]) if r else 0
                        except Exception:
                            return 0
                    feeds_n = sum(len(g.get("rss") or []) for g in (cfg.get("feeds") or {}).values() if isinstance(g, dict))
                    packs_n = _tbl_cnt("installed_packs")
                    follows_n = _tbl_cnt("social_follows")
                    feas_n = _tbl_cnt("feasibility_reports")
                    rules_n = len(rules_engine.load_rules())
                finally:
                    conn.close()
                features = [
                    {"id": "news_sources", "label": "Fonti Notizie & Budget", "status": "Attiva" if feeds_n > 0 else "Dati vuoti", "where": "Notizie → + Fonti", "route": "#/notizie/fonti", "detail": f"{feeds_n} feed configurati"},
                    {"id": "social_circle", "label": "Cerchia & Condividi (OPML/JSON)", "status": "Attiva" if follows_n > 0 else "Non ancora usata", "where": "Notizie → Cerchia", "route": "#/notizie/cerchia", "detail": f"{follows_n} profili seguiti"},
                    {"id": "blueprints", "label": "Setup & Blueprint anonimizzati", "status": "Attiva", "where": "Impostazioni → Blueprint", "route": "#/impostazioni/blueprint", "detail": "Export/Import con backup"},
                    {"id": "packs", "label": "Gestore Pacchetti & Pack Builder", "status": "Attiva" if packs_n > 0 else "Non ancora usata", "where": "Hub → Gestisci moduli", "route": "#/hub", "detail": f"{packs_n} pacchetti installati · 38 in catalogo"},
                    {"id": "feasibility", "label": "Analisi di Fattibilità", "status": "Attiva" if feas_n > 0 else "Non ancora usata", "where": "Progetti / API", "route": "#/app/morning_ai/progetti", "detail": f"{feas_n} analisi salvate"},
                    {"id": "rules", "label": "Regole locali Se X → Y", "status": "Attiva", "where": "Impostazioni", "route": "#/impostazioni", "detail": f"{rules_n} regole pronte"},
                    {"id": "armadio", "label": "Armadio (Prompt + Video Scan)", "status": "Attiva", "where": "Hub → Armadio", "route": "#/app/armadio/outfit", "detail": "Prompt libero, cooldown 14gg, Kit Capsula"},
                    {"id": "meteo_luoghi", "label": "Meteo & Luoghi salvati", "status": "Attiva", "where": "Hub → Meteo → Luoghi", "route": "#/app/meteo_outfit/luoghi", "detail": "Tendina singola località + cache offline"},
                    {"id": "film_serie", "label": "Film & Serie (Videoteca)", "status": "Attiva", "where": "Hub → Film & Serie", "route": "#/app/film_serie", "detail": "Raccomandazioni 2 stadi SQL + Decision Engine"},
                    {"id": "plugin_store", "label": "Store Plugin Visuale", "status": "Attiva", "where": "Hub → Gestisci moduli → Apri visuale", "route": "#/hub", "detail": "Registry HTTPS + pre-prompt AI"},
                    {"id": "ai_profiles", "label": "Profili AI Dual-Mode (6 slot)", "status": "Attiva", "where": "Impostazioni → Motore AI", "route": "#/impostazioni", "detail": "Zero-IA / Telefono / PC / Ibrido Auto"},
                    {"id": "offline_sw", "label": "Modalità Offline & Cache", "status": "Attiva", "where": "Service Worker", "route": "#/oggi", "detail": "Stale-while-revalidate + fallback istantaneo"},
                ]
                self._send_json(HTTPStatus.OK, {"ok": True, "features": features})
                return

            if path == "/api/v1/health":
                mem = mc.get_memory_status()
                ok_deep, _, req_deep = mc.can_run_model(cfg, "deep")
                sem = mc.get_semaphore_status(cfg)
                whisper = morning_llm.check_whisper_availability(cfg)
                ai_cfg = ai_provider.resolve_ai_config(cfg, mc.DATA_DIR)
                ram_free_out = mem.get("free_gb")
                ram_total_out = mem.get("total_gb")
                ram_source = "local"
                remote_base = str(ai_cfg.get("base_url") or "").strip().rstrip("/")
                if remote_base and ai_provider._is_remote_base_url(remote_base):
                    now_ts = time.time()
                    cache = getattr(AppState, "_remote_ram_cache", None)
                    if isinstance(cache, dict) and cache.get("url") == remote_base and (now_ts - float(cache.get("ts") or 0)) < 20.0:
                        if cache.get("free_gb") is not None:
                            ram_free_out = cache["free_gb"]
                            ram_total_out = cache.get("total_gb", ram_total_out)
                            ram_source = "remote_pc"
                        else:
                            ram_source = "local_fallback"
                    else:
                        try:
                            _h_req = urllib.request.Request(f"{remote_base}/api/v1/health", method="GET")
                            with urllib.request.urlopen(_h_req, timeout=2.0) as _hr:
                                _hd = json.loads(_hr.read().decode("utf-8", errors="replace"))
                            if isinstance(_hd, dict) and _hd.get("pc_ram_free_gb") is not None:
                                ram_free_out = _hd["pc_ram_free_gb"]
                                ram_total_out = _hd.get("pc_ram_total_gb", ram_total_out)
                                ram_source = "remote_pc"
                                AppState._remote_ram_cache = {"url": remote_base, "ts": now_ts, "free_gb": ram_free_out, "total_gb": ram_total_out}
                            else:
                                ram_source = "local_fallback"
                                AppState._remote_ram_cache = {"url": remote_base, "ts": now_ts, "free_gb": None}
                        except Exception:
                            ram_source = "local_fallback"
                            AppState._remote_ram_cache = {"url": remote_base, "ts": now_ts, "free_gb": None}
                try:
                    import morning_vision as _mv
                    _vs = _mv.get_vision_status(cfg)
                    if not _vs.get("configured"):
                        vision_info = {"state": "disabled_on_device", "ready": False, "model_label": ""}
                    elif _vs.get("files_found") and _vs.get("exe_found"):
                        vision_info = {"state": "ready", "ready": True, "model_label": _vs.get("model_label", ""), "base_url": _vs.get("base_url", "")}
                    else:
                        vision_info = {"state": "missing_model", "ready": False, "model_label": _vs.get("model_label", ""), "exe_found": bool(_vs.get("exe_found")), "files_found": bool(_vs.get("files_found"))}
                except Exception:
                    vision_info = {"state": "disabled_on_device", "ready": False, "model_label": ""}
                conn = mc.connect_db(cfg)
                try:
                    stats = mc.get_stats(conn)
                finally:
                    conn.close()
                pc_on_h = bool((ai_cfg.get("pc_local") or {}).get("enabled"))
                tm_on_h = bool((ai_cfg.get("android_phone") or {}).get("enabled"))
                if pc_on_h and tm_on_h:
                    ai_mode_label = "IBRIDO (PC → ANDROID)"
                elif pc_on_h:
                    ai_mode_label = "PC LOCALE"
                elif tm_on_h:
                    ai_mode_label = "ANDROID (TERMUX)"
                else:
                    ai_mode_label = "ZERO-IA"
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "env": ai_cfg["env"],
                        "runtime_role": ai_provider.get_runtime_role(),
                        **{k: v for k, v in version_manager.read_current_version(mc.BASE_DIR, mc.DATA_DIR).items() if k in ("version", "channel", "display_label", "schema_version", "commit", "previous_version", "update_channel_preference")},
                        "ai_mode": ai_cfg["mode"],
                        "ai_mode_label": ai_mode_label,
                        "ai_model_label": ai_cfg["model_label"],
                        "pc_local_enabled": pc_on_h,
                        "android_phone_enabled": tm_on_h,
                        "preferred_llm_target": ai_cfg.get("preferred_llm_target", "auto"),
                        "auto_upgrade_algo": bool(ai_cfg.get("auto_upgrade_algo", False)),
                        "pc_ram_free_gb": ram_free_out,
                        "pc_ram_total_gb": ram_total_out,
                        "ram_source": ram_source,
                        "deep_ok": ok_deep,
                        "deep_min_ram_gb": req_deep,
                        "model_lock": sem,
                        "whisper_ready": bool(whisper.get("ready")),
                        "whisper_standby": not bool(whisper.get("ready")),
                        "vision": vision_info,
                        "auth_mode": cfg.get("app", {}).get("auth_mode", "token"),
                        "pending_jobs": stats["pending_jobs"],
                        "urgent_pending_jobs": stats["urgent_pending_jobs"],
                        "time": mc.utc_now_iso(),
                    },
                )
                return

            if path == "/api/v1/docs":
                self._send_json(HTTPStatus.OK, API_DOCS)
                return

            # Auth required below
            if not self._require_auth(mutating=False):
                return

            if path == "/api/v1/ai/config":
                self._send_json(HTTPStatus.OK, ai_provider.resolve_ai_config(cfg, mc.DATA_DIR))
                return

            if path == "/api/v1/ai/models/catalog":
                with _model_dl_lock:
                    dl_snap = dict(_model_dl_state)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "models_dir": str(_local_models_dir()),
                        "catalog": _CURATED_GGUF_MODELS,
                        "installed": _list_installed_gguf_models(),
                        "download": dl_snap,
                    },
                )
                return

            if path == "/api/v1/ai/models/download/status":
                with _model_dl_lock:
                    dl_snap = dict(_model_dl_state)
                self._send_json(HTTPStatus.OK, {"ok": True, **dl_snap})
                return

            if path == "/api/v1/ai/profiles":
                probe = (qs.get("probe") or ["0"])[0] == "1"
                self._send_json(HTTPStatus.OK, ai_provider.resolve_ai_profiles(cfg, mc.DATA_DIR, probe_live=probe))
                return

            if path == "/api/v1/decision/status":
                self._send_json(HTTPStatus.OK, decision_engine.status(cfg))
                return

            if path == "/api/v1/apk/download":
                src_q = (qs.get("source") or [""])[0].strip().lower()
                asset_id_q = (qs.get("asset_id") or [""])[0].strip()
                local_apk = mc.BASE_DIR / "android_wrapper" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
                use_github = src_q == "github" or bool(asset_id_q) or (src_q != "local" and not local_apk.is_file())

                if not use_github:
                    if not local_apk.is_file():
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "available": False, "error": "APK locale non ancora compilata."})
                        return
                    apk_size = local_apk.stat().st_size
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/vnd.android.package-archive")
                    self.send_header("Content-Disposition", 'attachment; filename="AppHub-debug.apk"')
                    self.send_header("Content-Length", str(apk_size))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    with local_apk.open("rb") as af:
                        while True:
                            chunk = af.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                    return

                # Proxy autenticato da GitHub Release privata
                u_cfg = version_manager.get_updates_config(mc.BASE_DIR, mc.DATA_DIR)
                slug = u_cfg["repo_slug"] or "TheDestinyHand/AppHub"
                tok = version_manager.get_github_token(mc.DATA_DIR)
                asset_id = asset_id_q
                asset_name = "AppHub.apk"

                if not asset_id:
                    try:
                        picked = _pick_latest_github_apk_release(slug, tok)
                        if picked:
                            asset_id = picked["asset_id"]
                            asset_name = picked["asset_name"]
                    except urllib.error.HTTPError as exc:
                        status_out = HTTPStatus.UNAUTHORIZED if exc.code == 401 else (HTTPStatus.NOT_FOUND if exc.code == 404 else HTTPStatus.BAD_GATEWAY)
                        msg_err = f"Accesso GitHub non riuscito (HTTP {exc.code})." if exc.code in (401, 403) else f"Errore GitHub Releases: HTTP {exc.code}."
                        self._send_json(status_out, {"ok": False, "error": msg_err})
                        return
                    except Exception as exc:
                        self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": f"Errore rete GitHub Releases: {type(exc).__name__}"})
                        return

                if not asset_id or not asset_id.isdigit():
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        {"ok": False, "error": "Nessun asset APK trovato su GitHub Releases."},
                    )
                    return

                asset_api_url = f"https://api.github.com/repos/{slug}/releases/assets/{asset_id}"
                a_hdrs = {
                    "Accept": "application/octet-stream",
                    "User-Agent": "AppHub-Updater",
                }
                if tok:
                    a_hdrs["Authorization"] = f"Bearer {tok}"

                class _NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, req, fp, code, msg, headers, newurl):
                        return None

                safe_name = re.sub(r'[^A-Za-z0-9._-]', "_", asset_name) or "AppHub.apk"
                opener = urllib.request.build_opener(_NoRedirect())
                try:
                    a_req = urllib.request.Request(asset_api_url, headers=a_hdrs)
                    try:
                        dl_resp = opener.open(a_req, timeout=15.0)
                    except urllib.error.HTTPError as redir_exc:
                        if redir_exc.code in (301, 302, 303, 307, 308) and redir_exc.headers.get("Location"):
                            signed_url = redir_exc.headers["Location"]
                            redir_exc.close()
                            # Segue il redirect sull'host firmato esterno SENZA inviare Authorization
                            s_req = urllib.request.Request(signed_url, headers={"User-Agent": "AppHub-Updater"})
                            dl_resp = urllib.request.urlopen(s_req, timeout=30.0)
                        else:
                            status_out = HTTPStatus.UNAUTHORIZED if redir_exc.code in (401, 403) else (HTTPStatus.NOT_FOUND if redir_exc.code == 404 else HTTPStatus.BAD_GATEWAY)
                            self._send_json(status_out, {"ok": False, "error": f"Download asset GitHub fallito (HTTP {redir_exc.code})."})
                            return

                    with dl_resp:
                        cl = dl_resp.headers.get("Content-Length")
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "application/vnd.android.package-archive")
                        self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
                        if cl and str(cl).isdigit():
                            self.send_header("Content-Length", str(cl))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        while True:
                            chunk = dl_resp.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                except BrokenPipeError:
                    return
                except ConnectionResetError:
                    return
                except Exception as exc:
                    try:
                        self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": f"Errore streaming APK da GitHub: {type(exc).__name__}"})
                    except Exception:
                        pass
                return

            if path == "/api/v1/apk/latest":
                # Controlla sempre anche l'ultima release APK su GitHub (priorità apk-v*, mai downgrade alla .20)
                u_cfg = version_manager.get_updates_config(mc.BASE_DIR, mc.DATA_DIR)
                slug = u_cfg["repo_slug"] or "TheDestinyHand/AppHub"
                tok = version_manager.get_github_token(mc.DATA_DIR)
                gh_picked: dict[str, Any] | None = None
                try:
                    gh_picked = _pick_latest_github_apk_release(slug, tok)
                except Exception:
                    gh_picked = None

                # 1) APK locale (PC)
                local_apk = mc.BASE_DIR / "android_wrapper" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
                local_info: dict[str, Any] | None = None
                if local_apk.is_file():
                    apk_vc = 0
                    apk_vn = ""
                    gradle_f = mc.BASE_DIR / "android_wrapper" / "app" / "build.gradle.kts"
                    if gradle_f.is_file():
                        try:
                            gt = gradle_f.read_text(encoding="utf-8", errors="replace")
                            m_vc = re.search(r"\bversionCode\s*=\s*(\d+)", gt)
                            m_vn = re.search(r'\bversionName\s*=\s*"([^"]+)"', gt)
                            if m_vc:
                                apk_vc = int(m_vc.group(1))
                            if m_vn:
                                apk_vn = m_vn.group(1).strip()
                        except Exception:
                            pass
                    local_info = {
                        "ok": True,
                        "available": True,
                        "source": "local_apk",
                        "version_code": apk_vc,
                        "version_name": apk_vn,
                        "apk_version_code": apk_vc,
                        "apk_version_name": apk_vn,
                        "download_url": "/api/v1/apk/download",
                        "size_bytes": local_apk.stat().st_size,
                        "notes": "APK locale pronta in android_wrapper/app/build/outputs/apk/debug/app-debug.apk.",
                    }

                # Se esiste una release GitHub con APK più recente di quella locale, preferiscila sempre
                if gh_picked:
                    gh_resp = {
                        "ok": True,
                        "available": True,
                        "source": "github_release",
                        "version_code": 0,
                        "version_name": gh_picked["version_name"],
                        "apk_version_code": 0,
                        "apk_version_name": gh_picked["version_name"],
                        "tag": gh_picked["tag"],
                        "asset_id": gh_picked["asset_id"],
                        "asset_name": gh_picked["asset_name"],
                        "download_url": f"/api/v1/apk/download?source=github&asset_id={gh_picked['asset_id']}",
                        "remote_url": gh_picked["remote_url"],
                        "size_bytes": gh_picked["size_bytes"],
                        "notes": gh_picked["notes"],
                    }
                    if (
                        local_info is None
                        or gh_picked.get("is_apk_pref") == 1
                        or version_manager.compare_semver(gh_picked["version_name"], local_info["apk_version_name"]) >= 0
                    ):
                        self._send_json(HTTPStatus.OK, gh_resp)
                        return

                if local_info is not None:
                    self._send_json(HTTPStatus.OK, local_info)
                    return

                # 2) Fallback PC Sync (Android -> PC)
                sync_u = ai_provider._get_pc_sync_url(cfg)
                if sync_u:
                    s_hdrs = {"User-Agent": "AppHub/1.0"}
                    pc_tok = str((cfg.get("pc_sync") or {}).get("token") or (cfg.get("sync") or {}).get("token") or "").strip()
                    if pc_tok:
                        s_hdrs["Authorization"] = f"Bearer {pc_tok}"
                    try:
                        s_req = urllib.request.Request(f"{sync_u}/api/v1/apk/latest?_t={int(time.time() * 1000)}", headers=s_hdrs)
                        with urllib.request.urlopen(s_req, timeout=4.0) as s_resp:
                            if s_resp.status == 200:
                                s_data = json.loads(s_resp.read().decode("utf-8", errors="replace"))
                                if isinstance(s_data, dict) and s_data.get("available"):
                                    dl = str(s_data.get("download_url") or "/api/v1/apk/download")
                                    if dl.startswith("/"):
                                        s_data["download_url"] = f"{sync_u}{dl}"
                                    s_data["source"] = "pc_sync"
                                    s_data.setdefault("apk_version_code", s_data.get("version_code", 0))
                                    s_data.setdefault("apk_version_name", s_data.get("version_name", ""))
                                    self._send_json(HTTPStatus.OK, s_data)
                                    return
                    except Exception:
                        pass

                # 3) Mai HTTP 404: risposta 200 OK pulita
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "available": False,
                        "source": "none",
                        "download_url": "",
                        "version_name": "",
                        "apk_version_code": 0,
                        "apk_version_name": "",
                        "message": "Nessun rilascio APK disponibile. Le modifiche web/Python si aggiornano da Versioni & Aggiornamenti.",
                    },
                )
                return

            if path == "/api/v1/themes/remote":
                force = (qs.get("force") or ["0"])[0] == "1"
                ch_q = (qs.get("channel") or [""])[0].strip()
                res = theme_manager.fetch_remote_themes(mc.BASE_DIR, mc.DATA_DIR, channel=ch_q, force=force)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/themes":
                ap_file = mc.DATA_DIR / "appearance.json"
                ap_obj: dict[str, Any] = {}
                if ap_file.is_file():
                    try:
                        ap_obj = json.loads(ap_file.read_text(encoding="utf-8"))
                    except Exception:
                        ap_obj = {}
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "themes": theme_manager.list_themes(mc.DATA_DIR),
                        "global_theme_pack": str(ap_obj.get("global_theme_pack") or "m3_expressive"),
                        "plugin_themes": ap_obj.get("plugin_themes") if isinstance(ap_obj.get("plugin_themes"), dict) else {},
                        "day_night_themes": ap_obj.get("day_night_themes") if isinstance(ap_obj.get("day_night_themes"), dict) else {
                            "enabled": False, "day_theme": "carta_calda", "night_theme": "m3_expressive", "day_start": "07:00", "night_start": "19:00"
                        },
                    },
                )
                return

            if path == "/api/v1/version":
                cur_v = version_manager.read_current_version(mc.BASE_DIR, mc.DATA_DIR)
                raw_v = version_manager._read_json(mc.BASE_DIR / "version.json", {}) or {}
                out_v = {**raw_v, **cur_v, "ok": True}
                self._send_json(HTTPStatus.OK, out_v)
                return

            if path == "/api/v1/sync/config":
                ps = cfg.get("pc_sync") if isinstance(cfg.get("pc_sync"), dict) else {}
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "base_url": str(ps.get("base_url") or "").strip().rstrip("/"),
                        "has_token": bool(str(ps.get("token") or "").strip()),
                        "enabled": bool(ps.get("enabled", bool(ps.get("base_url")))),
                    },
                )
                return

            if path == "/api/v1/updates/config":
                self._send_json(HTTPStatus.OK, version_manager.get_updates_config(mc.BASE_DIR, mc.DATA_DIR))
                return

            if path == "/api/v1/updates/check":
                ch = (qs.get("channel") or [""])[0].strip().lower() or None
                force = str((qs.get("force") or ["0"])[0]).strip() in ("1", "true", "yes")
                res = version_manager.check_updates(mc.BASE_DIR, mc.DATA_DIR, channel=ch, force=force)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/appearance":
                ap_file = mc.DATA_DIR / "appearance.json"
                defaults: dict[str, Any] = {
                    "style": "modular",
                    "theme": "dark",
                    "accent": "swiss_red",
                    "custom_hex": "#D52B1E",
                    "font_family": "sans",
                    "density": "compact",
                    "ai_tone": "asciutto",
                    "compute_mode": "best",
                    "home_grid_plugins": [
                        "meteo_outfit",
                        "cucina_dispensa",
                        "palestra",
                        "armadio",
                        "calendario_agenda",
                        "spese_budget",
                        "film_serie",
                    ],
                    "home_blocks": [
                        {"id": "hero_focus", "visible": True, "size": "L"},
                        {"id": "meteo", "visible": True, "size": "S"},
                        {"id": "menu_next", "visible": True, "size": "M"},
                        {"id": "quick_bucket", "visible": True, "size": "S"},
                        {"id": "news_digest", "visible": True, "size": "M"},
                        {"id": "deadlines", "visible": True, "size": "S"},
                        {"id": "trial_packs", "visible": True, "size": "M"},
                    ],
                    "bottom_nav_order": ["oggi", "news", "menu", "hub"],
                }
                if ap_file.is_file():
                    try:
                        loaded = json.loads(ap_file.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            for k in ("style", "theme", "accent", "custom_hex", "font_family", "density", "ai_tone"):
                                if isinstance(loaded.get(k), str) and loaded[k].strip():
                                    defaults[k] = loaded[k].strip()
                            if isinstance(loaded.get("home_blocks"), list) and loaded["home_blocks"]:
                                defaults["home_blocks"] = loaded["home_blocks"]
                            if isinstance(loaded.get("bottom_nav_order"), list) and loaded["bottom_nav_order"]:
                                defaults["bottom_nav_order"] = loaded["bottom_nav_order"]
                    except Exception:
                        pass
                self._send_json(HTTPStatus.OK, defaults)
                return

            if path == "/api/v1/profile":
                pf = mc.DATA_DIR / "profile.json"
                prof = {
                    "onboarding_completed": False,
                    "app_name": "Personal Hub",
                    "display_name": "",
                    "locale": "it",
                    "currency": "EUR",
                    "timezone": "auto",
                    "location_name": "",
                    "lat": None,
                    "lon": None,
                    "climate_zone": "",
                    "pricing_area": "",
                    "pricing_cap": "",
                    "rss_preset": "neutral_tech",
                    "active_preset": "all",
                    "demo_loaded": False,
                }
                if pf.is_file():
                    try:
                        loaded = json.loads(pf.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            prof.update(loaded)
                    except Exception:
                        pass
                else:
                    # Auto-migrazione: se state.db contiene già dati reali, evita un wizard inatteso
                    try:
                        conn = mc.connect_db(cfg)
                        try:
                            n_seen = int(conn.execute("SELECT COUNT(*) FROM seen_items").fetchone()[0])
                            n_news = int(conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0])
                            if n_seen > 0 or n_news > 0:
                                prof["onboarding_completed"] = True
                                prof["app_name"] = cfg.get("app", {}).get("name", "MorningAI")
                                pf.parent.mkdir(parents=True, exist_ok=True)
                                pf.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
                        finally:
                            conn.close()
                    except Exception:
                        pass
                self._send_json(HTTPStatus.OK, prof)
                return

            if path == "/api/v1/catalog/status":
                ccfg = catalog_lifecycle.get_catalog_config(cfg)
                domains_out = {}
                for dom in catalog_lifecycle.CATALOG_DOMAINS:
                    db_p = mc.DATA_DIR / "plugins" / f"{dom}.db"
                    info = {
                        "enabled": bool((ccfg.get("domains") or {}).get(dom, {}).get("enabled", True)),
                        "frequency": (ccfg.get("domains") or {}).get(dom, {}).get("frequency", ccfg.get("frequency", "weekly")),
                        "db_exists": db_p.is_file(),
                        "dismissed_count": 0,
                        "last_refresh": None,
                        "due": False,
                    }
                    if db_p.is_file():
                        try:
                            c = sqlite3.connect(f"file:{db_p.resolve().as_posix()}?mode=ro", uri=True, timeout=3.0)
                            c.row_factory = sqlite3.Row
                            try:
                                tbls = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                                if "dismissed_catalog" in tbls:
                                    info["dismissed_count"] = int(c.execute("SELECT COUNT(*) FROM dismissed_catalog").fetchone()[0])
                                if "catalog_refresh_log" in tbls:
                                    lr = c.execute("SELECT ran_at, source_mode, added_count, pruned_count, skipped_dismissed, skipped_existing, note FROM catalog_refresh_log ORDER BY id DESC LIMIT 1").fetchone()
                                    if lr:
                                        info["last_refresh"] = dict(lr)
                            finally:
                                c.close()
                        except Exception:
                            pass
                    domains_out[dom] = info
                self._send_json(HTTPStatus.OK, {"settings": ccfg, "domains": domains_out})
                return

            if path == "/api/v1/config/public":
                ai_cfg = ai_provider.resolve_ai_config(cfg, mc.DATA_DIR)
                ram_free_out = mem.get("free_gb")
                ram_total_out = mem.get("total_gb")
                ram_source = "local"
                remote_base = str(ai_cfg.get("base_url") or "").strip().rstrip("/")
                if remote_base and ai_provider._is_remote_base_url(remote_base):
                    now_ts = time.time()
                    cache = getattr(AppState, "_remote_ram_cache", None)
                    if isinstance(cache, dict) and cache.get("url") == remote_base and (now_ts - float(cache.get("ts") or 0)) < 20.0:
                        if cache.get("free_gb") is not None:
                            ram_free_out = cache["free_gb"]
                            ram_total_out = cache.get("total_gb", ram_total_out)
                            ram_source = "remote_pc"
                        else:
                            ram_source = "local_fallback"
                    else:
                        try:
                            _h_req = urllib.request.Request(f"{remote_base}/api/v1/health", method="GET")
                            with urllib.request.urlopen(_h_req, timeout=2.0) as _hr:
                                _hd = json.loads(_hr.read().decode("utf-8", errors="replace"))
                            if isinstance(_hd, dict) and _hd.get("pc_ram_free_gb") is not None:
                                ram_free_out = _hd["pc_ram_free_gb"]
                                ram_total_out = _hd.get("pc_ram_total_gb", ram_total_out)
                                ram_source = "remote_pc"
                                AppState._remote_ram_cache = {"url": remote_base, "ts": now_ts, "free_gb": ram_free_out, "total_gb": ram_total_out}
                            else:
                                ram_source = "local_fallback"
                                AppState._remote_ram_cache = {"url": remote_base, "ts": now_ts, "free_gb": None}
                        except Exception:
                            ram_source = "local_fallback"
                            AppState._remote_ram_cache = {"url": remote_base, "ts": now_ts, "free_gb": None}
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "version": cfg.get("version"),
                        "app_name": cfg.get("app", {}).get("name", "MorningAI"),
                        "auth_mode": cfg.get("app", {}).get("auth_mode", "token"),
                        "env": ai_cfg["env"],
                        "ai_mode": ai_cfg["mode"],
                        "ai_model_label": ai_cfg["model_label"],
                        "lan_port": cfg.get("app", {}).get("port", 8765),
                        "modules": cfg.get("modules", {}),
                        "chiacchiere_buckets": cfg.get("chiacchiere_buckets", []),
                        "runtime": {
                            "morning_deck_limit": cfg.get("runtime", {}).get("morning_deck_limit", 12),
                            "extra_deck_batch": cfg.get("runtime", {}).get("extra_deck_batch", 5),
                            "max_active_projects": cfg.get("runtime", {}).get("max_active_projects", 2),
                            "max_snoozes_before_euthanasia": cfg.get("runtime", {}).get("max_snoozes_before_euthanasia", 3),
                            "no_news_weekday": cfg.get("runtime", {}).get("no_news_weekday", 6),
                            "surgical_cleanup_stale_days": cfg.get("runtime", {}).get("surgical_cleanup_stale_days", 30),
                        },
                        "integrations": {
                            "ntfy_enabled": bool(cfg.get("integrations", {}).get("ntfy", {}).get("enabled")),
                            "syncthing_enabled": bool(cfg.get("integrations", {}).get("syncthing", {}).get("enabled")),
                            "tailscale_serve_enabled": bool(cfg.get("integrations", {}).get("tailscale_serve", {}).get("enabled")),
                        },
                    },
                )
                return

            if path == "/api/v1/digest":
                digest, is_stale = _safe_digest(cfg)
                conn = mc.connect_db(cfg)
                try:
                    active = mc.get_active_projects(conn)
                    max_act = int(cfg.get("runtime", {}).get("max_active_projects", 2))
                    active_status = {
                        "count": len(active),
                        "max_active": max_act,
                        "cap_reached": len(active) >= max_act,
                        "active_projects": [{"id": p["id"], "title": p["title"], "miccia_5min": p.get("miccia_5min", "")} for p in active],
                    }
                    # Mappa l'ultimo job di approfondimento per ogni card_id (persistenza inline anche dopo F5)
                    deepen_map: dict[str, dict[str, Any]] = {}
                    j_rows = conn.execute(
                        "SELECT id, status, payload_json, result_json, error FROM jobs WHERE job_type='approfondisci_idea' ORDER BY id DESC LIMIT 100"
                    ).fetchall()
                    for jr in j_rows:
                        try:
                            pl = json.loads(jr["payload_json"] or "{}")
                        except Exception:
                            continue
                        tid = str(pl.get("item_id") or "")
                        if tid and tid not in deepen_map:
                            res_obj = json.loads(jr["result_json"]) if jr["result_json"] else {}
                            deepen_map[tid] = {
                                "job_id": jr["id"],
                                "status": jr["status"],
                                "text": (res_obj or {}).get("text", ""),
                                "error": jr["error"] or "",
                            }

                    # Filtra carte già votate se richiesto
                    cards = (digest or {}).get("cards", [])
                    remaining_cards = []
                    for c in cards:
                        if c.get("type") == "meta_audit":
                            c_copy = dict(c)
                            m_copy = dict(c_copy.get("meta") or {})
                            if "weekly_feed_suggestions" in m_copy:
                                m_copy["weekly_feed_suggestions"] = _enrich_feed_suggestions(m_copy["weekly_feed_suggestions"], cfg)
                            c_copy["meta"] = m_copy
                            remaining_cards.append(c_copy)
                            continue
                        if c.get("type") in {"menu", "stop_card"}:
                            remaining_cards.append(c)
                            continue
                        row = conn.execute("SELECT status, snooze_count, final_decision_only FROM seen_items WHERE id=?", (c["id"],)).fetchone()
                        if row and row["status"] not in {"new", "tribunale"}:
                            continue
                        c_copy = dict(c)
                        c_copy.setdefault("meta", {})
                        if row:
                            c_copy["meta"]["snooze_count"] = int(row["snooze_count"])
                            c_copy["meta"]["final_decision_only"] = bool(row["final_decision_only"])
                        if c["id"] in deepen_map:
                            c_copy["meta"]["latest_deepen"] = deepen_map[c["id"]]
                        remaining_cards.append(c_copy)
                    stats = mc.get_stats(conn)
                    live_energy = mc.compute_live_energy_signal(conn)
                finally:
                    conn.close()
                if live_energy and isinstance(digest, dict):
                    digest = dict(digest)
                    m_obj = dict(digest.get("menus") or {})
                    m_obj["suggested_energy"] = live_energy["suggested_energy"]
                    m_obj["suggested_energy_reason"] = live_energy["reason"]
                    digest["menus"] = m_obj
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "digest": digest,
                        "stale_or_missing": is_stale,
                        "remaining_count": len([c for c in remaining_cards if c.get("type") != "stop_card"]),
                        "cards": remaining_cards,
                        "active_projects_status": active_status,
                        "night_fallback_menu": ((digest or {}).get("menus") or {}).get("night_fallback_menu") or _fallback_menu(),
                        "live_energy": live_energy,
                        "stats": stats,
                    },
                )
                return

            if path == "/api/v1/jobs":
                conn = mc.connect_db(cfg)
                try:
                    status_f = (qs.get("status") or [None])[0]
                    target_id = (qs.get("target_id") or [None])[0]
                    jobs = mc.list_jobs(conn, status=status_f, limit=80)
                    if target_id:
                        jobs = [j for j in jobs if str((j.get("payload") or {}).get("item_id") or "") == target_id]
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"jobs": jobs[:50]})
                return

            if path == "/api/v1/menu":
                digest, is_stale = _safe_digest(cfg)
                today = mc.local_today_str()
                conn = mc.connect_db(cfg)
                try:
                    prow = conn.execute("SELECT checks_json FROM menu_progress WHERE menu_date=?", (today,)).fetchone()
                    checks = json.loads(prow["checks_json"]) if prow else {}
                    live_energy = mc.compute_live_energy_signal(conn, today)
                finally:
                    conn.close()
                menus = dict((digest or {}).get("menus") or {"night_fallback_menu": _fallback_menu(), "date": today})
                if live_energy:
                    menus["suggested_energy"] = live_energy["suggested_energy"]
                    menus["suggested_energy_reason"] = live_energy["reason"]
                self._send_json(HTTPStatus.OK, {"date": today, "stale": is_stale, "menus": menus, "progress": checks, "live_energy": live_energy})
                return

            if path == "/api/v1/jobs/active":
                conn = mc.connect_db(cfg)
                active_out: list[dict[str, Any]] = []
                now_utc = datetime.now(timezone.utc)
                try:
                    rows = conn.execute(
                        "SELECT id, lane, profile, job_type, payload_json, started_at, created_at FROM jobs WHERE status='running' ORDER BY started_at ASC"
                    ).fetchall()
                    for r in rows:
                        st_iso = str(r["started_at"] or r["created_at"] or "")
                        elapsed = 0
                        if st_iso:
                            try:
                                dt = datetime.fromisoformat(st_iso.replace("Z", "+00:00"))
                                if dt.tzinfo is None:
                                    dt = dt.replace(tzinfo=timezone.utc)
                                elapsed = max(0, int((now_utc - dt).total_seconds()))
                            except Exception:
                                elapsed = 0
                        pl = {}
                        try:
                            pl = json.loads(r["payload_json"] or "{}")
                        except Exception:
                            pl = {}
                        lbl = str(r["job_type"] or "llm_job").replace("_", " ").capitalize()
                        active_out.append({
                            "id": r["id"],
                            "kind": str(r["job_type"] or ""),
                            "profile": str(r["profile"] or ""),
                            "target_id": str(pl.get("news_id") or pl.get("card_id") or ""),
                            "label": lbl,
                            "started_at": st_iso,
                            "elapsed_sec": elapsed,
                        })
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "active_jobs": active_out})
                return

            if path.startswith("/api/v1/jobs/"):
                raw_id = path.split("/")[-1]
                if not raw_id.isdigit():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_job_id"})
                    return
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM jobs WHERE id=?", (int(raw_id),)).fetchone()
                finally:
                    conn.close()
                if not row:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "job_not_found"})
                    return
                d = dict(row)
                d["payload"] = json.loads(d.pop("payload_json") or "{}")
                d["result"] = json.loads(d.pop("result_json")) if d.get("result_json") else None
                self._send_json(HTTPStatus.OK, d)
                return

            if path == "/api/v1/chiacchiere/report":
                conn = mc.connect_db(cfg)
                try:
                    rows = conn.execute(
                        """
                        SELECT * FROM chiacchiere
                        WHERE is_verified = 0 AND is_discarded = 0
                        ORDER BY diverges_from_phone DESC, created_at DESC
                        LIMIT 40
                        """
                    ).fetchall()
                finally:
                    conn.close()
                items = [dict(r) for r in rows]
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "divergent_count": sum(1 for i in items if i.get("diverges_from_phone")),
                        "items": items,
                        "buckets": cfg.get("chiacchiere_buckets", []),
                    },
                )
                return

            if path == "/api/v1/life-overview":
                days_s = (qs.get("days") or ["90"])[0]
                d_val = int(days_s) if days_s.isdigit() else 90
                self._send_json(HTTPStatus.OK, _life_overview(cfg, state.plugins, days=d_val))
                return

            if path == "/api/v1/stats/deep":
                self._send_json(HTTPStatus.OK, _deep_stats(cfg))
                return

            if path == "/api/v1/vision/status":
                self._send_json(HTTPStatus.OK, morning_vision.get_vision_status(cfg))
                return

            if path == "/api/v1/vision/client-cache":
                conn = mc.connect_db(cfg)
                try:
                    self._send_json(HTTPStatus.OK, vision_learning.get_client_cache(conn))
                finally:
                    conn.close()
                return

            if path == "/api/v1/vision/queue":
                conn = mc.connect_db(cfg)
                try:
                    vision_learning.ensure_tables(conn)
                    rows = [dict(r) for r in conn.execute("SELECT * FROM vision_queue ORDER BY id DESC LIMIT 100").fetchall()]
                    counts = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) AS n FROM vision_queue GROUP BY status").fetchall()}
                    fp_cnt = int(conn.execute("SELECT COUNT(*) FROM visual_fingerprints").fetchone()[0])
                    corr_cnt = int(conn.execute("SELECT COUNT(*) FROM vision_corrections").fetchone()[0])
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "counts": counts,
                        "fingerprints_count": fp_cnt,
                        "corrections_count": corr_cnt,
                        "items": rows,
                    })
                finally:
                    conn.close()
                return

            if path == "/api/v1/vision/corrections":
                conn = mc.connect_db(cfg)
                try:
                    vision_learning.ensure_tables(conn)
                    rows = [dict(r) for r in conn.execute("SELECT * FROM vision_corrections ORDER BY hits_count DESC, last_seen_at DESC LIMIT 200").fetchall()]
                    self._send_json(HTTPStatus.OK, {"ok": True, "corrections": rows})
                finally:
                    conn.close()
                return

            if path == "/api/v1/vision/export-dataset":
                conn = mc.connect_db(cfg)
                try:
                    jsonl = vision_learning.export_dataset_jsonl(conn)
                finally:
                    conn.close()
                data = jsonl.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="vision_dataset.jsonl"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/api/v1/search/global":
                q = (qs.get("q") or [""])[0]
                scope = (qs.get("scope") or ["all"])[0]
                limit_s = (qs.get("limit") or ["30"])[0]
                lim = int(limit_s) if limit_s.isdigit() else 30
                self._send_json(HTTPStatus.OK, _global_search(cfg, state.plugins, q, scope=scope, limit=lim))
                return

            if path == "/api/v1/search":
                q = (qs.get("q") or [""])[0]
                conn = mc.connect_db(cfg)
                try:
                    results = mc.search_fts(conn, q, limit=25) if q.strip() else []
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"query": q, "results": results})
                return

            if path.startswith("/api/v1/reading/"):
                rid = path.split("/")[-1]
                digest, _ = _safe_digest(cfg)
                candidates = (digest or {}).get("waiting_room_candidates", [])
                match = next((c for c in candidates if c.get("id") == rid), None)
                if match and match.get("path"):
                    p = Path(match["path"]).resolve()
                    lib_root = mc.resolve_path(cfg["paths"]["library"]["root"]).resolve()
                    if str(p).startswith(str(lib_root)) and p.is_file():
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "id": rid,
                                "title": match.get("title"),
                                "content": p.read_text(encoding="utf-8", errors="ignore"),
                            },
                        )
                        return
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT id, title, hook, body_md, url FROM seen_items WHERE id=?", (rid,)).fetchone()
                finally:
                    conn.close()
                if not row:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "reading_not_found"})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {"id": row["id"], "title": row["title"], "content": row["body_md"] or row["hook"], "url": row["url"]},
                )
                return

            if path == "/api/v1/audit":
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM meta_audits ORDER BY created_at DESC LIMIT 1").fetchone()
                finally:
                    conn.close()
                if not row:
                    self._send_json(HTTPStatus.OK, {"audit": None})
                    return
                suggs = _enrich_feed_suggestions(json.loads(row["feed_suggestions_json"] or "[]"), cfg)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "audit": {
                            "week_key": row["week_key"],
                            "summary": json.loads(row["summary_json"] or "{}"),
                            "weekly_feed_suggestions": suggs,
                            "feed_suggestions": suggs,
                            "applied_actions": json.loads(row["applied_actions_json"] or "[]"),
                            "created_at": row["created_at"],
                        }
                    },
                )
                return

            if path == "/api/v1/monthly":
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM monthly_reports ORDER BY created_at DESC LIMIT 1").fetchone()
                finally:
                    conn.close()
                if not row:
                    self._send_json(HTTPStatus.OK, {"monthly_report": None})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "monthly_report": {
                            "month_key": row["month_key"],
                            **json.loads(row["summary_json"] or "{}"),
                            "created_at": row["created_at"],
                        }
                    },
                )
                return

            if path == "/api/v1/briefings":
                bdir = mc.resolve_path(cfg["paths"]["briefings"])
                files = sorted(bdir.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True) if bdir.exists() else []
                self._send_json(
                    HTTPStatus.OK,
                    {"briefings": [{"name": f.name, "size_bytes": f.stat().st_size} for f in files]},
                )
                return

            if path.startswith("/api/v1/briefings/"):
                fname = urllib.parse.unquote(path[len("/api/v1/briefings/"):])
                bdir = mc.resolve_path(cfg["paths"]["briefings"]).resolve()
                if fname == "latest.pdf":
                    files = sorted(bdir.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True) if bdir.exists() else []
                    target = files[0].resolve() if files else None
                else:
                    if not _safe_filename(fname) or not fname.lower().endswith(".pdf"):
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_filename"})
                        return
                    target = (bdir / fname).resolve()
                if not target or not str(target).startswith(str(bdir)) or not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "briefing_not_found"})
                    return
                raw = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'inline; filename="{target.name}"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/v1/gps/status":
                probe_q = str((qs.get("probe") or ["0"])[0]).strip() in ("1", "true", "yes")
                pr = mc.load_preferences(cfg)
                plan = gps_router.resolve_gps_plan(
                    goal=pr.get("gps_goal"),
                    override=pr.get("gps_override"),
                    cfg=cfg,
                    probe=probe_q,
                )
                hist = gps_router.get_gps_history()
                self._send_json(HTTPStatus.OK, {"ok": True, **plan, "last_plan_event": hist[0] if hist else None})
                return

            if path == "/api/v1/debug/snapshot":
                import socket as _sock
                def _port_open(p: int) -> bool:
                    try:
                        with _sock.create_connection(("127.0.0.1", p), timeout=0.35):
                            return True
                    except Exception:
                        return False
                ram_info = os_compat.get_ram_info() if hasattr(os_compat, "get_ram_info") else {}
                cur_v = version_manager.read_current_version(mc.BASE_DIR, mc.DATA_DIR)
                log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
                uw_log = log_dir / "urgent_worker.log"
                safe_lines: list[str] = []
                if uw_log.is_file():
                    raw_lines = uw_log.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
                    for ln in raw_lines:
                        s = re.sub(r"(?i)(bearer\s+|token[=:\s]+|api[_-]?key[=:\s]+)[^\s,;\"']+", r"\1[REDACTED]", ln)
                        s = re.sub(r"https?://[a-zA-Z0-9.-]+\.ts\.net[^\s\"']*", "[TS_URL]", s)
                        safe_lines.append(s[:220])
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "runtime_role": ai_provider.get_runtime_role(),
                        "env": os_compat.detect_env(),
                        "version": cur_v["version"],
                        "display_label": cur_v["display_label"],
                        "schema_version": cur_v["schema_version"],
                        "ports": {str(p): _port_open(p) for p in (8765, 8082, 8080, 8081)},
                        "ram": {
                            "free_gb": ram_info.get("free_gb"),
                            "total_gb": ram_info.get("total_gb"),
                        },
                        "algo_fetch": {
                            "status": _algo_fetch_state.get("status"),
                            "feeds_done": _algo_fetch_state.get("feeds_done"),
                            "feeds_total": _algo_fetch_state.get("feeds_total"),
                        },
                        "algo_upgrade": {
                            "status": _algo_upgrade_state.get("status"),
                            "done": _algo_upgrade_state.get("done"),
                            "total": _algo_upgrade_state.get("total"),
                            "engine_used": _algo_upgrade_state.get("engine_used"),
                        },
                        "gps_plan": gps_router.resolve_gps_plan(
                            goal=(mc.load_preferences(cfg) or {}).get("gps_goal"),
                            override=(mc.load_preferences(cfg) or {}).get("gps_override"),
                            cfg=cfg,
                            probe=False,
                        ),
                        "gps_history": gps_router.get_gps_history(),
                        "log_tail": safe_lines,
                    },
                )
                return

            if path == "/api/v1/preferences":
                pr = mc.load_preferences(cfg)
                pr.setdefault("ui_mode", "basic")
                pr.setdefault("debug_mode", False)
                pr.setdefault("haptics_enabled", False)
                self._send_json(HTTPStatus.OK, pr)
                return

            if path == "/api/v1/memory":
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    rows = conn.execute("SELECT * FROM user_memory_insights ORDER BY weight DESC, updated_at DESC").fetchall()
                    prompt_block = mc.get_user_memory_prompt_block(conn)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"insights": [dict(r) for r in rows], "prompt_block": prompt_block})
                return

            if path == "/api/v1/breadcrumb/latest":
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute(
                        "SELECT id, content, created_at FROM raw_inputs WHERE kind='breadcrumb' ORDER BY created_at DESC LIMIT 1"
                    ).fetchone()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"breadcrumb": dict(row) if row else None})
                return

            if path == "/api/v1/widget/summary":
                self._send_json(HTTPStatus.OK, _build_widget_summary(cfg, state.plugins))
                return

            if path == "/api/v1/plugins":
                self._send_json(HTTPStatus.OK, {"plugins": state.plugins.discover()})
                return

            if path == "/api/v1/hub/summaries":
                plugins_list = state.plugins.discover()
                summaries: dict[str, dict[str, Any]] = {}
                for p in plugins_list:
                    if p.get("season_status") != "active" or not p.get("enabled"):
                        continue
                    pid = str(p.get("id") or "")
                    ep = str(p.get("home_summary_endpoint") or "")
                    if not pid or not ep:
                        continue
                    try:
                        # Estrae il subpath relativo dopo /api/p/<pid>
                        prefix = f"/api/p/{pid}"
                        sub = ep[len(prefix):] if ep.startswith(prefix) else "/summary"
                        if not sub.startswith("/"):
                            sub = "/" + sub
                        st_code, payload = state.plugins.dispatch_api(pid, "GET", sub, {}, {}, cfg)
                        if 200 <= st_code < 300 and isinstance(payload, dict):
                            summaries[pid] = {
                                "headline": payload.get("headline") or p.get("description") or "",
                                "subline": payload.get("subline") or "",
                            }
                    except Exception:
                        summaries[pid] = {"headline": p.get("description") or "", "subline": ""}
                self._send_json(HTTPStatus.OK, {"ok": True, "plugins": plugins_list, "summaries": summaries})
                return

            if path == "/api/v1/plugins/ai-prompt":
                pp = mc.BASE_DIR / "docs" / "AI_PLUGIN_PROMPT.md"
                if not pp.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "prompt_not_found"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "markdown": pp.read_text(encoding="utf-8")})
                return

            if path == "/api/v1/plugins/registry":
                src = (qs.get("url") or [""])[0].strip() or str((cfg.get("plugins") or {}).get("registry_url") or "")
                if not src:
                    res = plugin_installer.read_registry("registry.example.json")
                    res["fallback"] = True
                    res["note"] = "Nessun registry_url impostato: mostrato registry.example.json locale."
                    self._send_json(HTTPStatus.OK, res)
                    return
                try:
                    res = plugin_installer.read_registry(src)
                    if not res.get("ok"):
                        fb = plugin_installer.read_registry("registry.example.json")
                        fb["fallback"] = True
                        fb["note"] = f"Registry non raggiungibile ({res.get('error')}): mostrato esempio locale."
                        self._send_json(HTTPStatus.OK, fb)
                        return
                    self._send_json(HTTPStatus.OK, res)
                except Exception as exc:
                    fb = plugin_installer.read_registry("registry.example.json")
                    fb["fallback"] = True
                    fb["note"] = f"Errore registry remoto ({exc}): mostrato esempio locale."
                    self._send_json(HTTPStatus.OK, fb)
                return

            if path == "/api/v1/events":
                et = (qs.get("type") or [None])[0]
                self._send_json(HTTPStatus.OK, {"events": morning_plugins.recent_events(cfg, et, limit=25)})
                return

            if path == "/api/v1/news/settings":
                nb = cfg.get("news_budget") or {}
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "full_per_source": max(0, min(30, int(nb.get("full_per_source", 10)))),
                        "brief_per_source": max(0, min(50, int(nb.get("brief_per_source", 15)))),
                        "max_llm_summaries_per_day": int(nb.get("max_llm_summaries_per_day", 8)),
                    },
                )
                return

            if path == "/api/v1/news/fetch-algo/status":
                self._send_json(HTTPStatus.OK, _get_algo_fetch_snapshot())
                return

            if path == "/api/v1/news/upgrade-algo-to-llm/status":
                snap_local = _get_algo_upgrade_snapshot()
                # Se gira su Android/Termux e il job è delegato al PC, inoltra il polling di stato al PC
                if snap_local.get("status") == "delegated" or (
                    ai_provider.get_runtime_role() == "android_termux" and snap_local.get("status") in ("idle", "delegated")
                ):
                    sync_u = ai_provider._get_pc_sync_url(cfg)
                    if sync_u and snap_local.get("status") == "delegated":
                        d_url = f"{sync_u}/api/v1/news/upgrade-algo-to-llm/status?_t={int(time.time() * 1000)}"
                        d_hdrs = {}
                        pc_tok = str((cfg.get("pc_sync") or {}).get("token") or (cfg.get("sync") or {}).get("token") or "").strip()
                        if pc_tok:
                            d_hdrs["Authorization"] = f"Bearer {pc_tok}"
                        try:
                            with urllib.request.urlopen(urllib.request.Request(d_url, headers=d_hdrs), timeout=5.0) as d_r:
                                d_snap = json.loads(d_r.read().decode("utf-8", errors="replace"))
                                d_snap.setdefault("route_label", "PC Locale (via Sync)")
                                if d_snap.get("status") in ("done", "error"):
                                    with _algo_upgrade_lock:
                                        _algo_upgrade_state["status"] = d_snap["status"]
                                        _algo_upgrade_state["last_message"] = d_snap.get("last_message", "")
                                self._send_json(HTTPStatus.OK, d_snap)
                                return
                        except Exception:
                            pass
                self._send_json(HTTPStatus.OK, snap_local)
                return

            if path == "/api/v1/news/feedback/stats":
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    stats = mc.get_news_feedback_stats(conn)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, **stats})
                return

            if path == "/api/v1/news/upgrade-schedule":
                sched = dict(cfg.get("news_upgrade_schedule") or {})
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "enabled": bool(sched.get("enabled", False)),
                        "time": str(sched.get("time") or "08:30"),
                        "limit": sched.get("limit", "all"),
                        "target_engine": str(sched.get("target_engine") or "auto"),
                        "last_run_date": sched.get("last_run_date"),
                        "skip_next_date": sched.get("skip_next_date"),
                    },
                )
                return

            if path == "/api/v1/batch/status":
                bp = getattr(AppState, "_manual_batch_proc", None)
                meta = getattr(AppState, "_manual_batch_meta", {"status": "idle", "last_run": ""})
                if bp is not None:
                    rc = bp.poll()
                    if rc is None:
                        meta = {**meta, "status": "running", "pid": bp.pid}
                    else:
                        meta = {**meta, "status": "done" if rc == 0 else "error", "exit_code": rc}
                        AppState._manual_batch_proc = None
                        AppState._manual_batch_meta = meta
                self._send_json(HTTPStatus.OK, {"ok": True, **meta})
                return

            if path == "/api/v1/news/sources-catalog":
                feeds_dir = mc.BASE_DIR / "catalog_packs" / "news_feeds"
                categories: list[dict[str, Any]] = []
                if feeds_dir.is_dir():
                    for fp in sorted(feeds_dir.glob("*.json")):
                        try:
                            pk = json.loads(fp.read_text(encoding="utf-8"))
                            items_cat = []
                            for it in (pk.get("items") or []):
                                u = str(it.get("url") or "").strip()
                                if not u:
                                    continue
                                items_cat.append({
                                    "name": str(it.get("name") or u),
                                    "url": u,
                                    "installed": mc.is_feed_in_config(cfg, u),
                                })
                            if items_cat:
                                inst_cnt = sum(1 for x in items_cat if x["installed"])
                                categories.append({
                                    "pack_id": str(pk.get("pack_id") or fp.stem),
                                    "name": str(pk.get("name") or fp.stem),
                                    "description": str(pk.get("description") or ""),
                                    "installed_count": inst_cnt,
                                    "total_count": len(items_cat),
                                    "items": items_cat,
                                })
                        except Exception:
                            pass
                # Eventuali feed manuali in config.json non presenti nei pack
                known_urls = {mc._norm_feed_url(it["url"]) for c in categories for it in c["items"]}
                custom_items = []
                for grp_val in (cfg.get("feeds") or {}).values():
                    for f in (grp_val.get("rss") or []):
                        fu = str(f.get("url") or "").strip()
                        nf = mc._norm_feed_url(fu)
                        if nf and nf not in known_urls:
                            custom_items.append({"name": str(f.get("name") or fu), "url": fu, "installed": True})
                            known_urls.add(nf)
                if custom_items:
                    categories.append({
                        "pack_id": "custom",
                        "name": "Fonti personalizzate",
                        "description": "Feed già salvati nella tua configurazione.",
                        "installed_count": len(custom_items),
                        "total_count": len(custom_items),
                        "items": custom_items,
                    })
                self._send_json(HTTPStatus.OK, {"ok": True, "categories": categories})
                return

            if path.startswith("/api/v1/news/") and not path.endswith("/action") and not path.endswith("/translate"):
                nid = path.split("/")[-1]
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM news_items WHERE id=?", (nid,)).fetchone()
                finally:
                    conn.close()
                if not row:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "news_not_found"})
                    return
                self._send_json(HTTPStatus.OK, {"item": dict(row)})
                return

            if path == "/api/v1/feasibility":
                tt = (qs.get("target_type") or [""])[0].strip()
                tid = (qs.get("target_id") or [""])[0].strip()
                conn = mc.connect_db(cfg)
                try:
                    self._send_json(HTTPStatus.OK, {"ok": True, "reports": feasibility.list_reports(conn, tt, tid)})
                finally:
                    conn.close()
                return

            if path == "/api/v1/social/export-profile":
                fmt = (qs.get("format") or ["json"])[0].strip().lower()
                inc_feeds = (qs.get("include_feeds") or ["1"])[0] != "0"
                handle = (qs.get("handle") or [""])[0]
                bio = (qs.get("bio") or [""])[0]
                ctype, body_txt = social_shares.export_profile(cfg, include_feeds=inc_feeds, handle=handle, bio=bio, fmt=fmt)
                data = body_txt.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/api/v1/social/follows":
                conn = mc.connect_db(cfg)
                try:
                    social_shares.ensure_tables(conn)
                    rows = []
                    cur_urls = social_shares._current_feed_urls(cfg)
                    for r in conn.execute("SELECT * FROM social_follows ORDER BY id DESC").fetchall():
                        d = dict(r)
                        try:
                            p = json.loads(d.pop("cached_payload_json") or "{}")
                        except Exception:
                            p = {}
                        for f in p.get("feeds") or []:
                            f["already_followed"] = str(f.get("url") or "").lower().rstrip("/") in cur_urls
                        d["payload"] = p
                        rows.append(d)
                    self._send_json(HTTPStatus.OK, {"ok": True, "follows": rows})
                finally:
                    conn.close()
                return

            if path == "/api/v1/compute-policy":
                self._send_json(HTTPStatus.OK, {
                    "ok": True,
                    "compute_policy": algo_engine.get_compute_policy(cfg),
                    "news_budget": cfg.get("news_budget") or {},
                })
                return

            if path == "/api/v1/blueprints/example":
                bf = mc.BASE_DIR / "blueprints.example.json"
                if not bf.is_file():
                    self._send_json(HTTPStatus.OK, {"ok": True, "blueprints": []})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, **json.loads(bf.read_text(encoding="utf-8"))})
                return

            if path == "/api/v1/blueprints/export":
                conn = mc.connect_db(cfg)
                try:
                    bp = blueprint_manager.export_blueprint(cfg, conn, name=(qs.get("name") or ["Il mio setup"])[0])
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "blueprint": bp})
                return

            if path == "/api/v1/packs/catalog":
                cp_file = mc.BASE_DIR / "catalog_packs" / "pack_catalog.json"
                if not cp_file.is_file():
                    self._send_json(HTTPStatus.OK, {"ok": True, "count": 0, "packs": []})
                    return
                dom_f = (qs.get("domain") or [""])[0].strip()
                q_f = (qs.get("q") or [""])[0].strip().lower()
                cat_data = json.loads(cp_file.read_text(encoding="utf-8"))
                packs_list = list(cat_data.get("packs") or [])
                if dom_f and dom_f != "all":
                    packs_list = [p for p in packs_list if p.get("domain") == dom_f]
                if q_f:
                    packs_list = [p for p in packs_list if q_f in str(p.get("name") or "").lower() or q_f in str(p.get("description") or "").lower()]
                self._send_json(HTTPStatus.OK, {"ok": True, "count": len(packs_list), "packs": packs_list})
                return

            if path == "/api/v1/packs":
                conn = mc.connect_db(cfg)
                try:
                    self._send_json(HTTPStatus.OK, pack_engine.list_packs(conn))
                finally:
                    conn.close()
                return

            if path == "/api/v1/packs/trials-due":
                conn = mc.connect_db(cfg)
                try:
                    self._send_json(HTTPStatus.OK, {"ok": True, "trials": pack_engine.trials_due(conn)})
                finally:
                    conn.close()
                return

            if path == "/api/v1/quick-checkin":
                today = mc.local_today_str()
                conn = mc.connect_db(cfg)
                try:
                    done_today = mc.kv_get(conn, f"quick_checkin_done_{today}", "") == "1"
                    questions: list[dict[str, Any]] = []
                    if not done_today:
                        try:
                            pr = conn.execute("SELECT id, title FROM active_projects WHERE status='attivo' ORDER BY updated_at ASC LIMIT 1").fetchone()
                            if pr:
                                questions.append({"id": f"proj_{pr['id']}", "kind": "project_active", "text": f"Il progetto '{pr['title']}' è ancora attivo?"})
                        except Exception:
                            pass
                        try:
                            tr = pack_engine.trials_due(conn)
                            if tr:
                                questions.append({"id": f"trial_{tr[0]['pack_id']}", "kind": "trial_due", "text": f"Ti è servito il pacchetto '{tr[0]['name']}'?"})
                        except Exception:
                            pass
                        if len(questions) < 3:
                            questions.append({"id": "energy_check", "kind": "energy", "text": "Ti senti abbastanza carico per un task principale oggi?"})
                    self._send_json(HTTPStatus.OK, {"ok": True, "done_today": done_today, "questions": questions[:3]})
                finally:
                    conn.close()
                return

            if path == "/api/v1/pause-mode":
                conn = mc.connect_db(cfg)
                try:
                    until = mc.kv_get(conn, "pause_mode_until", "")
                    active = bool(until and until >= mc.local_today_str())
                    self._send_json(HTTPStatus.OK, {"ok": True, "active": active, "until": until if active else ""})
                finally:
                    conn.close()
                return

            if path == "/api/v1/rules":
                self._send_json(HTTPStatus.OK, {"ok": True, "rules": rules_engine.load_rules()})
                return

            if path == "/api/v1/discard-memory":
                dom = (qs.get("domain") or [""])[0].strip()
                conn = mc.connect_db(cfg)
                try:
                    self._send_json(HTTPStatus.OK, {"ok": True, "items": pack_engine.list_discard_memory(conn, dom)})
                finally:
                    conn.close()
                return

            if path == "/api/v1/news":
                flt = (qs.get("filter") or ["unread"])[0].lower().strip()
                lim_raw = (qs.get("limit") or ["30"])[0].strip()
                off_raw = (qs.get("offset") or ["0"])[0].strip()
                try:
                    lim = int(lim_raw) if lim_raw else 30
                except ValueError:
                    lim = 30
                lim = max(1, min(100, lim))
                try:
                    off = int(off_raw) if off_raw else 0
                except ValueError:
                    off = 0
                off = max(0, off)
                wid = mc.current_week_id()
                compact_cols = (
                    "id, week_id, url, title, summary_it, source, group_tag, score, status, "
                    "today_slot, created_at, summary_pro, summary_con, feasibility_label, "
                    "feasibility_note, summary_status, summary_tier, summary_algo, pro_algo, "
                    "contro_algo, feasible_algo, summary_mode"
                )
                conn = mc.connect_db(cfg)
                try:
                    mc.reset_old_week_news(conn, wid)
                    if flt == "today":
                        rows = conn.execute(
                            f"SELECT {compact_cols} FROM news_items WHERE week_id=? AND today_slot != 'none' ORDER BY score DESC, created_at DESC",
                            (wid,),
                        ).fetchall()
                    elif flt == "all":
                        rows = conn.execute(
                            f"SELECT {compact_cols} FROM news_items WHERE week_id=? AND status NOT IN ('discarded', 'pending_summary') AND summary_status != 'pending' ORDER BY score DESC, created_at DESC",
                            (wid,),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            f"SELECT {compact_cols} FROM news_items WHERE week_id=? AND status = 'unread' AND summary_status != 'pending' ORDER BY score DESC, created_at DESC",
                            (wid,),
                        ).fetchall()
                    total = conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND status NOT IN ('discarded', 'pending_summary') AND summary_status != 'pending'", (wid,)).fetchone()["c"]
                    seen_cnt = conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND status IN ('seen','saved')", (wid,)).fetchone()["c"]
                    pend_cnt = conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND (status='pending_summary' OR summary_status='pending')", (wid,)).fetchone()["c"]
                finally:
                    conn.close()
                items_all = [dict(r) for r in rows]
                nb = cfg.get("news_budget") or {}
                if nb.get("enable_clustering", True) and items_all:
                    items_all = algo_engine.cluster_similar_items(items_all, threshold=0.45)
                from morning_modules import radar as _radar_san
                if nb.get("enable_extractive_fallback", True):
                    for it in items_all:
                        if not str(it.get("summary_it") or "").strip():
                            it["summary_it"] = algo_engine.extractive_summary(str(it.get("summary_algo") or it.get("title") or ""))
                            it["summary_mode"] = "extractive"
                        else:
                            it.setdefault("summary_mode", "llm")
                for it in items_all:
                    san = _radar_san.sanitize_news_analysis(it)
                    it["summary_pro"] = san["pro"][0] if san["pro"] else ""
                    it["summary_con"] = san["contro"][0] if san["contro"] else ""
                    it["feasibility_label"] = san["feasible"] or ""
                    it["feasibility_note"] = san["feasible_reason"]
                filtered_total = len(items_all)
                items_page = items_all[off : off + lim]
                has_more = (off + len(items_page)) < filtered_total
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "week_id": wid,
                        "filter": flt,
                        "seen_count": int(seen_cnt),
                        "total_count": int(total),
                        "total": int(filtered_total),
                        "pending_count": int(pend_cnt),
                        "limit": lim,
                        "offset": off,
                        "has_more": bool(has_more),
                        "items": items_page,
                    },
                )
                return

            if path == "/api/v1/library":
                section = (qs.get("section") or ["archivio"])[0].lower().strip()
                conn = mc.connect_db(cfg)
                try:
                    items = []
                    spare_parts = []
                    if section == "archivio":
                        rows = conn.execute("SELECT id, title, hook, source, url, updated_at FROM seen_items WHERE status='kept_theory' ORDER BY updated_at DESC LIMIT 40").fetchall()
                        items = [dict(r) for r in rows]
                    elif section == "daprovare":
                        rows = conn.execute("SELECT id, title, hook, source, url, updated_at FROM seen_items WHERE status='kept_try' ORDER BY updated_at DESC LIMIT 40").fetchall()
                        items = [dict(r) for r in rows]
                    elif section in {"attivi", "cimitero", "trofei"}:
                        status_map = {"attivi": "attivo", "cimitero": "cimitero", "trofei": "trofeo"}
                        rows = conn.execute("SELECT * FROM projects WHERE status=? ORDER BY updated_at DESC LIMIT 40", (status_map[section],)).fetchall()
                        items = [dict(r) for r in rows]
                        if section == "cimitero":
                            spare_parts = [
                                {"project_id": r["id"], "title": r["title"], "reusable": r["autopsy_reusable"] or r["reusable_parts"]}
                                for r in rows
                                if (r["autopsy_reusable"] or r["reusable_parts"])
                            ]
                    elif section == "chiacchiere":
                        rows = conn.execute("SELECT id, original_text AS title, bucket AS source, confidence AS hook, updated_at FROM chiacchiere WHERE is_discarded=0 ORDER BY updated_at DESC LIMIT 40").fetchall()
                        items = [dict(r) for r in rows]
                    else:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "sezione non valida"})
                        return
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"section": section, "items": items, "spare_parts": spare_parts})
                return

            if path == "/api/v1/skills":
                conn = mc.connect_db(cfg)
                try:
                    rows = conn.execute("SELECT * FROM skills ORDER BY updated_at DESC").fetchall()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"skills": [dict(r) for r in rows]})
                return

            if path == "/api/v1/projects/active":
                conn = mc.connect_db(cfg)
                try:
                    rows = conn.execute(
                        "SELECT * FROM active_projects WHERE status != 'chiuso' ORDER BY CASE status WHEN 'attivo' THEN 0 ELSE 1 END, updated_at DESC"
                    ).fetchall()
                    pinned_id = mc.kv_get(conn, "menu_pinned_project_id", "") or ""
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"projects": [dict(r) for r in rows], "pinned_id": pinned_id})
                return

            if path == "/api/v1/projects/connections":
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT data_json FROM project_connections_cache ORDER BY conn_date DESC LIMIT 1").fetchone()
                    if row:
                        data = json.loads(row["data_json"] or "{}")
                    else:
                        data = proj_conn_mod.compute_connections(conn)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, data)
                return

            if path == "/api/v1/stats/overview":
                conn = mc.connect_db(cfg)
                try:
                    proj_counts = {
                        r["status"]: int(r["c"])
                        for r in conn.execute("SELECT status, COUNT(*) AS c FROM projects GROUP BY status").fetchall()
                    }
                    ideas_cnt = conn.execute("SELECT COUNT(*) AS c FROM chiacchiere WHERE bucket='idea_progetto' AND is_discarded=0").fetchone()["c"]
                    skill_counts = {
                        r["status"]: int(r["c"])
                        for r in conn.execute("SELECT status, COUNT(*) AS c FROM skills GROUP BY status").fetchall()
                    }
                    dec_counts = {
                        r["status"]: int(r["c"])
                        for r in conn.execute(
                            "SELECT status, COUNT(*) AS c FROM seen_items WHERE updated_at >= datetime('now', '-30 days') GROUP BY status"
                        ).fetchall()
                    }
                    time_row = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(actual_minutes),0) AS tot FROM menu_time_logs").fetchone()
                    llama_rows = conn.execute(
                        "SELECT model_name, prefill_tps, decode_tps, duration_sec, created_at FROM llama_runs ORDER BY id DESC LIMIT 10"
                    ).fetchall()
                    llama_list = [dict(r) for r in reversed(llama_rows)]
                finally:
                    conn.close()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "projects": {
                            "attivi": proj_counts.get("attivo", 0),
                            "trofei": proj_counts.get("trofeo", 0),
                            "cimitero": proj_counts.get("cimitero", 0),
                            "idee_pensate": int(ideas_cnt),
                        },
                        "skills": {
                            "da_imparare": skill_counts.get("da_imparare", 0),
                            "da_approfondire": skill_counts.get("da_approfondire", 0),
                            "assimilata": skill_counts.get("assimilata", 0),
                        },
                        "decisions_30d": {
                            "promossi": dec_counts.get("kept_theory", 0) + dec_counts.get("kept_try", 0),
                            "scartati": dec_counts.get("discarded", 0),
                            "snooze_tribunale": dec_counts.get("snoozed", 0) + dec_counts.get("tribunale", 0),
                        },
                        "menu_time": {
                            "entries": int(time_row["n"] or 0),
                            "total_minutes": int(time_row["tot"] or 0),
                        },
                        "llama_runs": llama_list,
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        # ------------------------------------------------------------------
        # POST / PATCH
        # ------------------------------------------------------------------
        def do_POST(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            cfg = state.reload_cfg()

            if path == "/api/v1/audio/transcribe":
                if not self._require_auth(mutating=True):
                    return
                log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
                log_dir.mkdir(parents=True, exist_ok=True)
                audio_log = log_dir / "audio_capture.log"

                def _dlog(msg: str) -> None:
                    with audio_log.open("a", encoding="utf-8") as lf:
                        lf.write(f"[{mc.utc_now_iso()}] [DICTATION] {msg}\n")

                content_type = (self.headers.get("Content-Type") or "").lower()
                mime_hint = (self.headers.get("X-Audio-Mime") or content_type).lower()
                voice_mode = (self.headers.get("X-Voice-Mode") or "text").strip().lower()
                length = int(self.headers.get("Content-Length") or "0")
                _dlog(f"REQ mime={mime_hint!r} mode={voice_mode!r} bytes={length}")
                if length <= 0 or length > 20 * 1024 * 1024:
                    _dlog(f"ERR invalid size: {length}")
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "text": "", "duration_sec": 0.0, "error": "Audio vuoto o troppo grande (max 20 MB)"})
                    return

                raw_bytes = self.rfile.read(length)
                if "application/json" in content_type:
                    try:
                        jobj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                        b64 = str(jobj.get("audio_base64") or "")
                        if "," in b64:
                            b64 = b64.split(",", 1)[1]
                        raw_bytes = base64.b64decode(b64)
                        mime_hint = str(jobj.get("mime_type") or mime_hint).lower()
                        if jobj.get("voice_mode"):
                            voice_mode = str(jobj.get("voice_mode")).strip().lower()
                    except Exception as exc:
                        _dlog(f"ERR base64 decode: {exc}")
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "text": "", "duration_sec": 0.0, "error": f"JSON audio non valido: {exc}"})
                        return

                if not raw_bytes:
                    _dlog("ERR decoded audio is 0 bytes")
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "text": "", "duration_sec": 0.0, "error": "Audio vuoto (0 byte)"})
                    return

                if "wav" in mime_hint:
                    suffix = ".wav"
                elif "mp4" in mime_hint or "m4a" in mime_hint:
                    suffix = ".m4a"
                elif "mpeg" in mime_hint or "mp3" in mime_hint:
                    suffix = ".mp3"
                elif "ogg" in mime_hint:
                    suffix = ".ogg"
                else:
                    suffix = ".webm"

                fd, tmp_name = tempfile.mkstemp(prefix="dictation_", suffix=suffix)
                os.close(fd)
                tmp_path = Path(tmp_name)
                t0 = time.monotonic()
                try:
                    tmp_path.write_bytes(raw_bytes)
                    wstat = morning_llm.check_whisper_availability(cfg)
                    if not wstat.get("ready"):
                        err = wstat.get("reason", "Whisper non disponibile")
                        _dlog(f"ERR whisper not ready: {err}")
                        self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "text": "", "duration_sec": 0.0, "error": err})
                        return
                    transcript = (morning_llm.transcribe_audio_file(cfg, tmp_path, dry_run=False) or "").strip()
                    if voice_mode in {"search", "short"} and transcript.endswith(".") and not transcript.endswith(".."):
                        transcript = transcript[:-1].rstrip()
                    dur = round(time.monotonic() - t0, 2)
                    _dlog(f"OK dur={dur}s chars={len(transcript)} mode={voice_mode} text={transcript[:120]!r}")
                except Exception as exc:
                    dur = round(time.monotonic() - t0, 2)
                    _dlog(f"EXCEPTION dur={dur}s: {exc}\n{traceback.format_exc()}")
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "text": "", "duration_sec": dur, "error": f"Errore trascrizione: {exc}"})
                    return
                finally:
                    tmp_path.unlink(missing_ok=True)

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "text": transcript,
                        "duration_sec": dur,
                        "error": "" if transcript else "Nessuna parola rilevata nell'audio.",
                    },
                )
                return

            if path == "/api/v1/capture/audio":
                if not self._require_auth(mutating=True):
                    return
                log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
                log_dir.mkdir(parents=True, exist_ok=True)
                audio_log = log_dir / "audio_capture.log"

                def _alog(msg: str) -> None:
                    with audio_log.open("a", encoding="utf-8") as lf:
                        lf.write(f"[{mc.utc_now_iso()}] {msg}\n")

                content_type = (self.headers.get("Content-Type") or "").lower()
                mime_hint = (self.headers.get("X-Audio-Mime") or content_type).lower()
                length = int(self.headers.get("Content-Length") or "0")
                _alog(f"REQ Content-Type={content_type!r} X-Audio-Mime={mime_hint!r} bytes={length}")
                if length <= 0 or length > 20 * 1024 * 1024:
                    _alog(f"ERR invalid size: {length}")
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "text": "", "duration_sec": 0.0, "error": "Audio vuoto o troppo grande (max 20 MB)"})
                    return

                raw_bytes = self.rfile.read(length)
                # Supporta sia payload binario grezzo sia JSON base64
                if "application/json" in content_type:
                    try:
                        jobj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                        b64 = str(jobj.get("audio_base64") or "")
                        if "," in b64:
                            b64 = b64.split(",", 1)[1]
                        raw_bytes = base64.b64decode(b64)
                        mime_hint = str(jobj.get("mime_type") or mime_hint).lower()
                    except Exception as exc:
                        _alog(f"ERR base64 decode: {exc}")
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "text": "", "duration_sec": 0.0, "error": f"JSON audio non valido: {exc}"})
                        return

                if not raw_bytes:
                    _alog("ERR decoded audio is 0 bytes")
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "text": "", "duration_sec": 0.0, "error": "Audio vuoto (0 byte)"})
                    return

                if "wav" in mime_hint:
                    suffix = ".wav"
                elif "mp4" in mime_hint or "m4a" in mime_hint:
                    suffix = ".m4a"
                elif "mpeg" in mime_hint or "mp3" in mime_hint:
                    suffix = ".mp3"
                elif "ogg" in mime_hint:
                    suffix = ".ogg"
                else:
                    suffix = ".webm"

                raw_dir = mc.resolve_path(cfg["paths"]["library"]["raw_secchio"])
                raw_dir.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(prefix="voice_", suffix=suffix, dir=str(raw_dir))
                os.close(fd)
                tmp_path = Path(tmp_name)
                t0 = time.monotonic()
                try:
                    tmp_path.write_bytes(raw_bytes)
                    _alog(f"SAVED {tmp_path.name} ({len(raw_bytes)} bytes)")
                    wstat = morning_llm.check_whisper_availability(cfg)
                    if not wstat.get("ready"):
                        err = wstat.get("reason", "Whisper non disponibile")
                        _alog(f"ERR whisper not ready: {err}")
                        self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "text": "", "duration_sec": 0.0, "error": err})
                        return
                    transcript = (morning_llm.transcribe_audio_file(cfg, tmp_path, dry_run=False) or "").strip()
                    dur = round(time.monotonic() - t0, 2)
                    _alog(f"TRANSCRIBED dur={dur}s chars={len(transcript)} text={transcript[:120]!r}")
                    saved_id = None
                    if transcript:
                        conn = mc.connect_db(cfg)
                        try:
                            rec = mc.insert_raw_capture(conn, raw_text=transcript, kind="audio", lane="morning", profile="fast")
                            saved_id = rec["id"]
                        finally:
                            conn.close()
                except Exception as exc:
                    dur = round(time.monotonic() - t0, 2)
                    _alog(f"EXCEPTION dur={dur}s: {exc}\n{traceback.format_exc()}")
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "text": "", "duration_sec": dur, "error": f"Errore trascrizione: {exc}"})
                    return
                finally:
                    tmp_path.unlink(missing_ok=True)

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "text": transcript,
                        "transcript": transcript,
                        "raw_input_id": saved_id,
                        "duration_sec": dur,
                        "error": "" if transcript else "Nessuna parola rilevata nell'audio.",
                    },
                )
                return

            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json", "message": str(exc)})
                return

            if path == "/api/v1/auth/login":
                candidate = str(body.get("token") or "").strip()
                if not state.verify_token(candidate):
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "invalid_token"})
                    return
                sid = state.create_session()
                cookie_val = f"{state.cookie_name}={sid}; HttpOnly; SameSite=Lax; Path=/"
                self._send_json(HTTPStatus.OK, {"ok": True}, extra_headers={"Set-Cookie": cookie_val})
                return

            if not self._require_auth(mutating=True):
                return

            if path == "/api/v1/auth/logout":
                sid = self._session_id_from_cookie()
                if sid:
                    state.revoke_session(sid)
                cookie_val = f"{state.cookie_name}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
                self._send_json(HTTPStatus.OK, {"ok": True}, extra_headers={"Set-Cookie": cookie_val})
                return

            if path == "/api/v1/deck/more":
                limit = int(body.get("limit") or cfg.get("runtime", {}).get("extra_deck_batch", 5))
                limit = max(1, min(limit, 20))
                conn = mc.connect_db(cfg)
                try:
                    rows = conn.execute(
                        "SELECT * FROM seen_items WHERE status IN ('new', 'tribunale') ORDER BY score DESC, updated_at DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                finally:
                    conn.close()
                cards = []
                for r in rows:
                    cards.append({
                        "id": r["id"],
                        "type": r["type"],
                        "title": r["title"],
                        "hook": r["hook"],
                        "source": r["source"],
                        "url": r["url"],
                        "body_md": r["body_md"],
                        "score": r["score"],
                        "topic": r["topic"],
                        "intent_bucket": r["intent_bucket"] if "intent_bucket" in r.keys() else "utile",
                        "tags": json.loads(r["tags_json"] or "[]"),
                        "meta": {
                            **json.loads(r["meta_json"] or "{}"),
                            "snooze_count": int(r["snooze_count"]),
                            "final_decision_only": bool(r["final_decision_only"]),
                            "twin_project_ref": r["twin_project_ref"],
                            "active_cap_blocked": bool(r["active_cap_blocked"]),
                        },
                    })
                self._send_json(HTTPStatus.OK, {"cards": cards, "count": len(cards)})
                return

            if path == "/api/v1/vote":
                conn = mc.connect_db(cfg)
                try:
                    res = _apply_vote_extended(cfg, conn, body, source="app")
                    if res.get("enqueued_job_id"):
                        res["worker_spawned"] = _maybe_spawn_urgent_worker(cfg)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/vote/undo":
                conn = mc.connect_db(cfg)
                try:
                    res = mc.undo_last_vote(conn)
                finally:
                    conn.close()
                if not res:
                    self._send_json(HTTPStatus.OK, {"ok": False, "message": "Nessun voto da annullare"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path == "/api/v1/capture":
                lane_in = str(body.get("lane") or "morning").strip().lower()
                if lane_in == "urgent_fast":
                    lane, profile = "urgent", "fast"
                elif lane_in == "urgent_deep":
                    lane, profile = "urgent", "deep"
                else:
                    lane, profile = "morning", "fast"

                conn = mc.connect_db(cfg)
                try:
                    saved = mc.insert_raw_capture(
                        conn,
                        raw_text=str(body.get("raw_text") or body.get("content") or ""),
                        kind=str(body.get("kind") or "text"),
                        lane=lane,
                        profile=profile,
                        url=str(body.get("url") or ""),
                        is_breadcrumb=bool(body.get("is_breadcrumb")),
                        phone_pre_processed=bool(body.get("phone_pre_processed")),
                        draft_fragments=body.get("draft_fragments"),
                        draft_tone=str(body.get("draft_tone") or ""),
                        devil_advocate_qa=body.get("devil_advocate_qa"),
                        quick_discard_reason=str(body.get("quick_discard_reason") or ""),
                    )
                    job_id = None
                    worker_spawned = False
                    if lane == "urgent":
                        job_id = mc.enqueue_job(
                            conn,
                            job_type="smista_chiacchiera" if not saved["routed_pc_skip_4b"] else "verifica_link",
                            lane="urgent",
                            profile=profile,
                            payload={"raw_input_id": saved["id"], "text": saved["raw_text"], "url": body.get("url") or ""},
                        )
                        worker_spawned = _maybe_spawn_urgent_worker(cfg)
                finally:
                    conn.close()
                self._send_json(
                    HTTPStatus.CREATED,
                    {**saved, "enqueued_job_id": job_id, "worker_spawned": worker_spawned},
                )
                return

            if path == "/api/v1/jobs":
                job_type = str(body.get("job_type") or "approfondisci_idea").strip()
                lane = str(body.get("lane") or "urgent").strip()
                profile = str(body.get("profile") or "fast").strip()
                if job_type == "regenerate_menu_now":
                    lane = "urgent"
                    profile = "fast"
                conn = mc.connect_db(cfg)
                try:
                    jid = mc.enqueue_job(
                        conn,
                        job_type=job_type,
                        lane=lane if lane in mc.VALID_JOB_LANES else "urgent",
                        profile=profile if profile in mc.VALID_JOB_PROFILES else "fast",
                        payload=body.get("payload") or {},
                    )
                    worker_spawned = _maybe_spawn_urgent_worker(cfg) if lane == "urgent" else False
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED, {"job_id": jid, "lane": lane, "profile": profile, "worker_spawned": worker_spawned})
                return

            if path == "/api/v1/chiacchiere/correct":
                cid = str(body.get("id") or "").strip()
                new_bucket = str(body.get("bucket") or "").strip()
                discard = bool(body.get("discard"))
                if not cid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "id mancante"})
                    return
                conn = mc.connect_db(cfg)
                try:
                    if discard:
                        conn.execute(
                            "UPDATE chiacchiere SET is_discarded=1, is_verified=1, updated_at=? WHERE id=?",
                            (mc.utc_now_iso(), cid),
                        )
                    else:
                        conn.execute(
                            "UPDATE chiacchiere SET corrected_bucket=?, bucket=?, is_verified=1, updated_at=? WHERE id=?",
                            (new_bucket, new_bucket, mc.utc_now_iso(), cid),
                        )
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "id": cid, "bucket": new_bucket, "discarded": discard})
                return

            if path == "/api/v1/audit/feed/remove":
                url = str(body.get("url") or "").strip()
                if not url:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "url mancante"})
                    return
                try:
                    res = mc.remove_feed_from_config(url, path=state.config_path)
                    state.reload_cfg()
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, **res, "already_added": False})
                return

            if path == "/api/v1/audit/apply":
                applied: list[str] = []
                # 1. Aggiunta / rimozione feed suggerito in config.json (atomica + .bak)
                action = str(body.get("action") or "add").lower().strip()
                if body.get("remove_feed"):
                    f = body["remove_feed"]
                    res = mc.remove_feed_from_config(str(f.get("url") or ""), path=state.config_path)
                    state.reload_cfg()
                    applied.append(f"feed_removed:{f.get('url')}:{res.get('removed')}")
                elif body.get("add_feed"):
                    f = body["add_feed"]
                    try:
                        if action == "remove":
                            res = mc.remove_feed_from_config(str(f.get("url") or ""), path=state.config_path)
                            applied.append(f"feed_removed:{f.get('url')}:{res.get('removed')}")
                        else:
                            res = mc.add_feed_to_config(
                                group=str(f.get("group") or "dev_build"),
                                name=str(f.get("name") or ""),
                                url=str(f.get("url") or ""),
                                path=state.config_path,
                            )
                            applied.append(f"feed:{f.get('url')}:{res.get('added')}")
                        state.reload_cfg()
                    except ValueError as exc:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                        return

                # 2. Applicazione suggerimenti su preferences.json
                pref_patch = body.get("preferences")
                if isinstance(pref_patch, dict):
                    prefs = mc.load_preferences(cfg)
                    for k in ("min_score", "boost_topics", "mute_topics", "disabled_feeds", "force_audit"):
                        if k in pref_patch:
                            prefs[k] = pref_patch[k]
                    mc.save_preferences(cfg, prefs)
                    applied.append("preferences_updated")

                self._send_json(HTTPStatus.OK, {"ok": True, "applied": applied})
                return

            if path == "/api/v1/system/reset":
                confirm = str(body.get("confirm_text") or "").strip()
                scopes = list(body.get("scopes") or [])
                if confirm != "RESET":
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Scrivi esattamente RESET per confermare."})
                    return
                if not scopes:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Seleziona almeno uno scope da pulire."})
                    return
                try:
                    res = mc.selective_system_reset(cfg, scopes)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/memory/rebuild":
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    res = mc.rebuild_user_memory(conn, cfg)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/memory":
                txt = str(body.get("insight_text") or "").strip()
                if not txt:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "insight_text obbligatorio"})
                    return
                cat = str(body.get("category") or "stile_lavoro").strip()
                ev = str(body.get("evidence_summary") or "Aggiunto manualmente").strip()
                iid = mc.stable_item_id("mem", f"{txt}:{mc.utc_now_iso()}")
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    conn.execute(
                        """
                        INSERT INTO user_memory_insights(id, category, insight_text, evidence_summary, weight, active, source, updated_at)
                        VALUES (?, ?, ?, ?, 2.5, 1, 'manual', ?)
                        """,
                        (iid, cat, txt, ev, mc.utc_now_iso()),
                    )
                    conn.commit()
                    row = conn.execute("SELECT * FROM user_memory_insights WHERE id=?", (iid,)).fetchone()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED, {"ok": True, "insight": dict(row)})
                return

            if path == "/api/v1/reset/absent":
                conn = mc.connect_db(cfg)
                try:
                    now = mc.utc_now_iso()
                    cur = conn.execute(
                        "UPDATE seen_items SET status='tribunale', snooze_until=NULL, updated_at=? WHERE status='new'",
                        (now,),
                    )
                    conn.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE lane='morning' AND status='pending'", (now,))
                    mc.kv_set(conn, "last_absent_reset", now)
                    conn.commit()
                    moved = cur.rowcount
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "moved_to_tribunale": moved})
                return

            if path.startswith("/api/p/"):
                if not self._require_auth(mutating=True):
                    return
                rest = path[len("/api/p/"):]
                parts = rest.split("/", 1)
                pid = parts[0]
                sub = "/" + parts[1] if len(parts) > 1 else "/"
                st, payload = state.plugins.dispatch_api(pid, "POST", sub, {}, body, cfg)
                self._send_json(st, payload)
                return

            if path == "/api/v1/events":
                et = str(body.get("event_type") or "").strip()
                if not et:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "event_type mancante"})
                    return
                eid = morning_plugins.publish_event(cfg, et, body.get("payload") or {}, source_plugin=str(body.get("source") or "shell"))
                self._send_json(HTTPStatus.CREATED, {"ok": True, "id": eid})
                return

            if path.startswith("/api/v1/news/") and path.endswith("/translate"):
                nid = path.split("/")[-2]
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM news_items WHERE id=?", (nid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Notizia non trovata"})
                        return
                    if row["full_translation_it"] and not body.get("force"):
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "cached": True,
                            "deepen_status": "done",
                            "full_translation_it": row["full_translation_it"],
                        })
                        return
                    r_dict = dict(row)
                    ai_mode = str(cfg.get("ai_mode") or (cfg.get("ai") or {}).get("mode") or "").strip().lower()
                    pr_tr = mc.load_preferences(cfg)
                    is_zero_ai = ai_mode in ("zero_ai", "algo", "none") or str(pr_tr.get("gps_goal") or "").strip().lower() == "algo"
                    fallback_txt = str(r_dict.get("summary_it") or r_dict.get("summary") or r_dict.get("snippet") or r_dict.get("title") or "").strip()
                    if is_zero_ai:
                        msg_algo = "Modalità algoritmo: traduzione estesa non disponibile senza LLM, mostrato testo originale/estratto."
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "cached": False,
                            "fallback_algo": True,
                            "deepen_status": "algo_fallback",
                            "message": msg_algo,
                            "full_translation_it": f"_{msg_algo}_\n\n{fallback_txt}",
                        })
                        return
                    now_iso = mc.utc_now_iso()
                    conn.execute(
                        "UPDATE news_items SET deepen_status='running', deepen_updated_at=? WHERE id=?",
                        (now_iso, nid),
                    )
                    conn.commit()
                    article_text = fallback_txt
                    try:
                        fetched = radar_mod._fetch_page_text(r_dict.get("url") or "", timeout=8.0)
                        if fetched and len(fetched) >= 120:
                            article_text = fetched
                    except Exception:
                        pass
                    out = ""
                    llm_err = ""
                    llm = None
                    try:
                        llm = morning_llm.LLMRunner(cfg, conn, dry_run=False)
                        f_url = str((cfg.get("models") or {}).get("fast", {}).get("base_url") or "http://127.0.0.1:8082").rstrip("/")
                        prof = "fast" if morning_llm._is_url_alive(f"{f_url}/v1/models", timeout=1.5) or morning_llm._is_url_alive(f"{f_url}/api/tags", timeout=1.5) else "deep"
                        out = llm.chat(
                            profile=prof,
                            system=(
                                "Traduci e spiega in italiano chiaro, completo e leggibile questo articolo tecnico "
                                "(mantieni in inglese solo nomi propri e sigle tecniche). "
                                "Usa paragrafi brevi e punti elenco essenziali. Zero HTML, zero frasi tipo 'In questo articolo'."
                            ),
                            prompt=f"Titolo: {r_dict.get('title') or ''}\n\nTesto estratto:\n{article_text[:5500]}",
                            task="news_full_translate",
                            max_tokens=2048,
                        )
                        if not out:
                            llm_err = str(llm.last_error or "Modello locale non disponibile")
                    except Exception as exc:
                        llm_err = f"{type(exc).__name__}: {exc}"
                    finally:
                        if llm is not None:
                            try:
                                llm.close()
                            except Exception:
                                pass
                    if not out:
                        conn.execute(
                            "UPDATE news_items SET deepen_status='failed', deepen_updated_at=? WHERE id=?",
                            (mc.utc_now_iso(), nid),
                        )
                        conn.commit()
                        msg_fb = f"LLM non raggiungibile ({llm_err[:120]}): mostrato testo estratto locale."
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "cached": False,
                            "fallback_algo": True,
                            "deepen_status": "algo_fallback",
                            "message": msg_fb,
                            "error_detail": llm_err,
                            "full_translation_it": f"_{msg_fb}_\n\n{article_text[:3000]}",
                        })
                        return
                    try:
                        ua = json.loads(r_dict.get("user_action_json") or "{}")
                    except Exception:
                        ua = {}
                    ua["translated"] = True
                    ua["deepened"] = True
                    ua["updated_at"] = mc.utc_now_iso()
                    conn.execute(
                        """
                        UPDATE news_items
                        SET full_translation_it=?,
                            deepen_status='done',
                            deepen_result_md=?,
                            deepen_updated_at=?,
                            user_action_json=?,
                            status=CASE WHEN status='unread' THEN 'seen' ELSE status END
                        WHERE id=?
                        """,
                        (out, out, mc.utc_now_iso(), json.dumps(ua, ensure_ascii=False), nid),
                    )
                    conn.commit()
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {
                        "ok": False,
                        "deepen_status": "failed",
                        "error": f"Errore interno traduzione: {type(exc).__name__}: {exc}",
                    })
                    return
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {
                    "ok": True,
                    "cached": False,
                    "deepen_status": "done",
                    "full_translation_it": out,
                })
                return

            if path == "/api/v1/ai/probe":
                raw_url = str(body.get("url") or "").strip().rstrip("/")
                prov_hint = str(body.get("provider") or "").strip().lower()
                target_url = raw_url
                if target_url and not target_url.lower().startswith(("http://", "https://")):
                    target_url = "http://" + target_url
                if target_url:
                    parsed_u = urllib.parse.urlparse(target_url)
                    host_l = (parsed_u.hostname or "").lower()
                    is_ts = host_l.endswith(".ts.net")
                    if parsed_u.scheme == "https" or is_ts:
                        # Rispetta https:// e *.ts.net senza forzare porte di default (rimuove solo :8082 residuo su *.ts.net)
                        if is_ts and parsed_u.port == 8082:
                            target_url = f"{parsed_u.scheme}://{parsed_u.hostname}{parsed_u.path}".rstrip("/")
                    elif host_l and not parsed_u.port:
                        default_port = 11434 if prov_hint == "ollama" else 8082
                        target_url = f"{parsed_u.scheme}://{parsed_u.hostname}:{default_port}{parsed_u.path}".rstrip("/")
                candidates = []
                if target_url:
                    candidates.append(target_url)
                for p in (8082, 8080, 1234):
                    u = f"http://127.0.0.1:{p}"
                    if u not in candidates:
                        candidates.append(u)
                checked = []
                found = None
                for base in candidates:
                    for ep, kind in (("/v1/models", "openai_compat"), ("/api/tags", "ollama")):
                        probe_u = base + ep
                        try:
                            req = urllib.request.Request(probe_u, method="GET")
                            with urllib.request.urlopen(req, timeout=1.5) as resp:
                                raw = resp.read().decode("utf-8", errors="replace")
                                data = json.loads(raw)
                                models_list: list[str] = []
                                if kind == "openai_compat":
                                    arr = data.get("data") or []
                                    models_list = [str(m.get("id") or "") for m in arr if isinstance(m, dict) and m.get("id")]
                                else:
                                    arr = data.get("models") or []
                                    models_list = [str(m.get("name") or m.get("model") or "") for m in arr if isinstance(m, dict) and (m.get("name") or m.get("model"))]
                                model_name = models_list[0] if models_list else ""
                                checked.append({"url": probe_u, "ok": True, "model": model_name, "models": models_list})
                                found = {
                                    "base_url": base,
                                    "provider": "ollama" if kind == "ollama" else "llama_cpp",
                                    "model": model_name,
                                    "models": models_list,
                                    "endpoint": probe_u,
                                }
                                break
                        except Exception as exc:
                            checked.append({"url": probe_u, "ok": False, "error": str(exc)[:100]})
                    if found:
                        break
                self._send_json(HTTPStatus.OK, {"ok": True, "found": found, "checked": checked})
                return

            if path == "/api/v1/news/import":
                raw_items = body.get("items") or []
                if not isinstance(raw_items, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "items deve essere una lista"})
                    return
                imported = 0
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    cur_wid = mc.current_week_id()
                    for it in raw_items:
                        if not isinstance(it, dict):
                            continue
                        nid = str(it.get("id") or "").strip()
                        url = str(it.get("url") or "").strip()
                        title = str(it.get("title") or "").strip()
                        if not nid or not url or not title:
                            continue
                        sum_st = str(it.get("summary_status") or "ready")
                        in_st = str(it.get("status") or "unread")
                        if sum_st == "ready" and in_st == "pending_summary":
                            in_st = "unread"
                        conn.execute(
                            """
                            INSERT INTO news_items(
                                id, week_id, url, title, summary_it, source, group_tag,
                                score, status, today_slot, esempio_pratico, dove_applicarlo,
                                summary_pro, summary_con, feasibility_label, feasibility_note,
                                summary_status, summary_tier, full_translation_it, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(id) DO UPDATE SET
                                week_id=excluded.week_id,
                                title=excluded.title,
                                summary_it=CASE WHEN excluded.summary_it != '' THEN excluded.summary_it ELSE news_items.summary_it END,
                                summary_pro=CASE WHEN excluded.summary_pro != '' THEN excluded.summary_pro ELSE news_items.summary_pro END,
                                summary_con=CASE WHEN excluded.summary_con != '' THEN excluded.summary_con ELSE news_items.summary_con END,
                                feasibility_label=CASE WHEN excluded.feasibility_label != '' THEN excluded.feasibility_label ELSE news_items.feasibility_label END,
                                feasibility_note=CASE WHEN excluded.feasibility_note != '' THEN excluded.feasibility_note ELSE news_items.feasibility_note END,
                                summary_status=excluded.summary_status,
                                summary_tier=excluded.summary_tier,
                                full_translation_it=CASE WHEN excluded.full_translation_it != '' THEN excluded.full_translation_it ELSE news_items.full_translation_it END,
                                status=CASE WHEN news_items.status IN ('saved','discarded','seen') THEN news_items.status ELSE excluded.status END
                            """,
                            (
                                nid,
                                str(it.get("week_id") or cur_wid),
                                url,
                                title,
                                str(it.get("summary_it") or ""),
                                str(it.get("source") or ""),
                                str(it.get("group_tag") or ""),
                                float(it.get("score") or 0),
                                in_st,
                                str(it.get("today_slot") or "none"),
                                str(it.get("esempio_pratico") or ""),
                                str(it.get("dove_applicarlo") or ""),
                                str(it.get("summary_pro") or ""),
                                str(it.get("summary_con") or ""),
                                str(it.get("feasibility_label") or ""),
                                str(it.get("feasibility_note") or ""),
                                str(it.get("summary_status") or "ready"),
                                str(it.get("summary_tier") or "full"),
                                str(it.get("full_translation_it") or ""),
                                str(it.get("created_at") or mc.utc_now_iso()),
                            ),
                        )
                        imported += 1
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "imported": imported})
                return

            if path == "/api/v1/news/fetch-algo":
                with _algo_fetch_lock:
                    if _algo_fetch_state.get("status") == "running":
                        snap = _get_algo_fetch_snapshot_unlocked()
                        self._send_json(HTTPStatus.CONFLICT, {"ok": False, "status": "already_running", "progress": snap})
                        return
                    now_ts = time.monotonic()
                    now_iso = datetime.now(timezone.utc).isoformat()
                    _algo_fetch_state.clear()
                    _algo_fetch_state.update({
                        "status": "running",
                        "phase": "starting",
                        "progress_pct": 0,
                        "started_at": now_iso,
                        "started_mono": now_ts,
                        "elapsed_sec": 0,
                        "feeds_total": 0,
                        "feeds_done": 0,
                        "current_source": "",
                        "fetched_count": 0,
                        "inserted_count": 0,
                        "skipped_count": 0,
                        "errors": [],
                        "last_message": "Avvio scansione algoritmica…",
                        "finished_at": "",
                    })

                def _algo_worker(worker_cfg: dict[str, Any]) -> None:
                    from morning_modules import radar as _radar
                    conn = mc.connect_db(worker_cfg)
                    try:
                        mc.migrate_db(conn)
                        wid = mc.current_week_id()
                        before_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=?", (wid,)).fetchone()["c"])

                        def _prog(**kw: Any) -> None:
                            with _algo_fetch_lock:
                                for k, v in kw.items():
                                    if k in _algo_fetch_state:
                                        _algo_fetch_state[k] = v
                                st_m = _algo_fetch_state.get("started_mono")
                                if st_m is not None:
                                    _algo_fetch_state["elapsed_sec"] = max(0, int(time.monotonic() - st_m))

                        class _AlgoOnlyCtx:
                            def __init__(self, c, cf):
                                self.conn = c
                                self.cfg = cf
                                self.prefs = mc.load_preferences(cf)
                                self.dry_run = False
                                self.no_news_day = False
                                self.llm = None
                                self.algo_only = True
                                self.progress_cb = _prog
                                self.exports: dict[str, Any] = {}
                            def enabled(self, _k: str) -> bool:
                                return True

                        _ctx = _AlgoOnlyCtx(conn, worker_cfg)
                        _radar.run(_ctx)
                        conn.commit()
                        after_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM news_items WHERE week_id=?", (wid,)).fetchone()["c"])
                        fetched_cnt = int(_ctx.exports.get("news_fetched_count") or _ctx.exports.get("news_pool_count") or 0)
                        inserted_cnt = int(_ctx.exports.get("news_inserted_count") if "news_inserted_count" in _ctx.exports else max(0, after_cnt - before_cnt))
                        skipped_cnt = int(_ctx.exports.get("news_skipped_count") or 0)
                        feed_errs = list(_ctx.exports.get("news_feed_errors") or [])
                        with _algo_fetch_lock:
                            elapsed = max(0, int(time.monotonic() - (_algo_fetch_state.get("started_mono") or time.monotonic())))
                            _algo_fetch_state.update({
                                "status": "done",
                                "phase": "done",
                                "progress_pct": 100,
                                "elapsed_sec": elapsed,
                                "fetched_count": fetched_cnt,
                                "inserted_count": inserted_cnt,
                                "skipped_count": skipped_cnt,
                                "total_week": after_cnt,
                                "errors": feed_errs[:12],
                                "current_source": "",
                                "finished_at": datetime.now(timezone.utc).isoformat(),
                                "last_message": f"Completato: {fetched_cnt} analizzate, +{inserted_cnt} nuove",
                            })
                    except Exception as exc:
                        with _algo_fetch_lock:
                            elapsed = max(0, int(time.monotonic() - (_algo_fetch_state.get("started_mono") or time.monotonic())))
                            errs = list(_algo_fetch_state.get("errors") or [])
                            errs.append(f"{type(exc).__name__}: {exc}")
                            _algo_fetch_state.update({
                                "status": "error",
                                "elapsed_sec": elapsed,
                                "errors": errs[:12],
                                "current_source": "",
                                "finished_at": datetime.now(timezone.utc).isoformat(),
                                "last_message": f"Errore: {exc}",
                            })
                    finally:
                        conn.close()

                threading.Thread(target=_algo_worker, args=(cfg,), daemon=True, name="algo-fetch-worker").start()
                self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "running", "progress": _get_algo_fetch_snapshot()})
                return

            if path == "/api/v1/themes/remote/install":
                try:
                    tid = str((body or {}).get("id") or "").strip().lower()
                    ch_b = str((body or {}).get("channel") or "").strip()
                    installed = theme_manager.install_remote_theme(mc.BASE_DIR, mc.DATA_DIR, theme_id=tid, channel=ch_b)
                    self._send_json(HTTPStatus.OK, {"ok": True, "theme": installed})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                return

            if path == "/api/v1/themes/install":
                try:
                    t_url = str((body or {}).get("url") or "").strip()
                    t_obj = (body or {}).get("theme") if isinstance((body or {}).get("theme"), dict) else (body if (body or {}).get("format") == theme_manager.THEME_FORMAT else None)
                    installed = theme_manager.install_theme(mc.DATA_DIR, payload=t_obj, url=t_url)
                    self._send_json(HTTPStatus.OK, {"ok": True, "theme": installed})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                return

            m_th_dup = re.match(r"^/api/v1/themes/([a-z0-9_-]+)/duplicate$", path)
            if m_th_dup:
                try:
                    new_name = str((body or {}).get("name") or "").strip()
                    created = theme_manager.duplicate_theme(mc.DATA_DIR, m_th_dup.group(1), new_name=new_name)
                    self._send_json(HTTPStatus.OK, {"ok": True, "theme": created})
                except ValueError as ve:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(ve)})
                return

            if path == "/api/v1/updates/apply":
                tag = str((body or {}).get("tag") or "").strip()
                confirmed = bool((body or {}).get("confirmed", False))
                res = version_manager.apply_update(mc.BASE_DIR, mc.DATA_DIR, tag=tag, confirmed=confirmed)
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/updates/rollback":
                res = version_manager.rollback_update(mc.BASE_DIR, mc.DATA_DIR)
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/news/clear":
                scope = str((body or {}).get("scope") or "algo_only").strip().lower()
                if scope not in ("algo_only", "unseen", "all"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "scope non valido (usa algo_only, unseen o all)"})
                    return
                preserve_saved = bool(body.get("preserve_saved", True))
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    if scope == "algo_only":
                        cur = conn.execute("DELETE FROM news_items WHERE summary_mode = 'algo'")
                    elif scope == "unseen":
                        cur = conn.execute("DELETE FROM news_items WHERE status IN ('unread', 'seen')")
                    else:
                        if preserve_saved:
                            cur = conn.execute("DELETE FROM news_items WHERE status != 'saved' AND today_slot = 'none'")
                        else:
                            cur = conn.execute("DELETE FROM news_items")
                    deleted = int(cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0)
                    remaining = int(conn.execute("SELECT COUNT(*) AS c FROM news_items").fetchone()["c"])
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "scope": scope, "deleted": deleted, "remaining": remaining})
                return

            if path.startswith("/api/v1/news/") and path.endswith("/feedback"):
                nid = path.split("/")[-2]
                eng = str((body or {}).get("engine_used") or "algo").strip().lower()
                if eng not in ("algo", "pc_local", "android_phone"):
                    eng = "algo"
                try:
                    rating = 1 if int((body or {}).get("rating") or 1) > 0 else -1
                except (TypeError, ValueError):
                    rating = 1
                reason_tag = str((body or {}).get("reason_tag") or "").strip().lower()[:60]
                note = str((body or {}).get("note") or "").strip()[:300]
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    row = conn.execute("SELECT title, summary_it, summary_algo, summary_pro, summary_con FROM news_items WHERE id=?", (nid,)).fetchone()
                    snap = ""
                    if row:
                        snap = str(row["summary_it"] or row["summary_algo"] or row["title"] or "")[:240]
                    now_iso = mc.utc_now_iso()
                    conn.execute(
                        "INSERT INTO news_summary_feedback(news_id, engine_used, rating, reason_tag, note, summary_snapshot, created_at) VALUES (?,?,?,?,?,?,?)",
                        (nid, eng, rating, reason_tag, note, snap, now_iso),
                    )
                    if eng == "algo" and rating == -1 and reason_tag in ("pro_contro_finti", "posso_farlo_inutile"):
                        conn.execute(
                            """
                            INSERT INTO algo_feedback_weights(pattern, kind, penalty, hit_count, updated_at)
                            VALUES (?, 'reason', 0.25, 1, ?)
                            ON CONFLICT(pattern) DO UPDATE SET
                                penalty = MIN(2.0, algo_feedback_weights.penalty + 0.25),
                                hit_count = algo_feedback_weights.hit_count + 1,
                                updated_at = excluded.updated_at
                            """,
                            (reason_tag, now_iso),
                        )
                    conn.commit()
                    stats = mc.get_news_feedback_stats(conn)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "news_id": nid, "engine_used": eng, "rating": rating, "stats": stats})
                return

            if path == "/api/v1/news/upgrade-algo-to-llm":
                raw_lim = (body or {}).get("limit", "all")
                if raw_lim is None or str(raw_lim).strip().lower() in ("all", "", "0"):
                    limit_sql: int | None = None
                    limit_send: Any = "all"
                else:
                    try:
                        parsed_lim = int(raw_lim)
                        if parsed_lim <= 0:
                            limit_sql = None
                            limit_send = "all"
                        else:
                            limit_sql = parsed_lim
                            limit_send = parsed_lim
                    except (TypeError, ValueError):
                        limit_sql = None
                        limit_send = "all"
                req_target = str((body or {}).get("target_engine") or "").strip().lower() or None
                with _algo_upgrade_lock:
                    if _algo_upgrade_state.get("status") == "running":
                        self._send_json(HTTPStatus.CONFLICT, {"ok": False, "status": "already_running", "progress": _get_algo_upgrade_snapshot_unlocked()})
                        return
                pr_gps = mc.load_preferences(cfg)
                if not req_target or req_target == "auto":
                    gps_p = gps_router.resolve_gps_plan(goal=pr_gps.get("gps_goal"), override=pr_gps.get("gps_override"), cfg=cfg, probe=False)
                    gps_router.record_gps_event(gps_p["goal"], gps_p["primary_engine"], outcome="planned", note=gps_p["pill_label"])
                    if gps_p["primary_engine"] == "algo":
                        self._send_json(HTTPStatus.OK, {"ok": True, "status": "skipped_algo_goal", "gps_plan": gps_p, "message": gps_p["explanation_it"]})
                        return
                    req_target = gps_p["primary_engine"]
                route = ai_provider.resolve_llm_route(req_target or "pc_local", cfg)
                if not route.get("reachable"):
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": route.get("reason") or "Motore LLM non raggiungibile", "route": route})
                    return
                if route.get("delegate") and route.get("delegate_base_url"):
                    deleg_url = f"{route['delegate_base_url'].rstrip('/')}/api/v1/news/upgrade-algo-to-llm"
                    d_hdrs = {"Content-Type": "application/json", "X-MorningAI-CSRF": "1"}
                    pc_tok = str((cfg.get("pc_sync") or {}).get("token") or (cfg.get("sync") or {}).get("token") or "").strip()
                    if pc_tok:
                        d_hdrs["Authorization"] = f"Bearer {pc_tok}"
                    d_payload = {
                        "limit": limit_send,
                        "target_engine": "pc_local",
                        "delegated_from": "android_termux",
                    }
                    d_req = urllib.request.Request(
                        deleg_url,
                        data=json.dumps(d_payload).encode("utf-8"),
                        headers=d_hdrs,
                        method="POST",
                    )
                    deleg_failed_err = ""
                    try:
                        with urllib.request.urlopen(d_req, timeout=10.0) as d_resp:
                            d_body = json.loads(d_resp.read().decode("utf-8", errors="replace"))
                            d_body.setdefault("route_label", route.get("route_label"))
                            if d_resp.status == 202:
                                with _algo_upgrade_lock:
                                    _algo_upgrade_state.update({
                                        "status": "delegated",
                                        "started_at": datetime.now(timezone.utc).isoformat(),
                                        "started_mono": time.monotonic(),
                                        "elapsed_sec": 0,
                                        "engine_used": "pc_local",
                                        "engine_label": "PC Locale (via Sync)",
                                        "last_message": "Delegato al PC…",
                                    })
                            self._send_json(d_resp.status, d_body)
                            return
                    except urllib.error.HTTPError as exc:
                        raw_err = ""
                        try:
                            raw_err = exc.read().decode("utf-8", errors="replace")
                        except Exception:
                            raw_err = ""
                        err_msg = raw_err[:360] or str(exc.reason)
                        try:
                            ej = json.loads(raw_err)
                            if isinstance(ej, dict) and ej.get("error"):
                                err_msg = str(ej["error"])
                        except Exception:
                            pass
                        deleg_failed_err = f"PC ({deleg_url}) HTTP {exc.code}: {err_msg}"
                    except Exception as exc:
                        deleg_failed_err = f"Delega al PC fallita su {deleg_url} ({type(exc).__name__}: {exc})"
                    # Fallback automatico ad AI del Telefono se abilitata e raggiungibile
                    ap_cfg = ((cfg.get("ai") or {}).get("android_phone") or {})
                    if ap_cfg.get("enabled"):
                        ap_route = ai_provider.resolve_llm_route("android_phone", cfg)
                        ap_target = ai_provider.resolve_llm_target(cfg, mc.DATA_DIR, target_engine="android_phone", probe_live=True) if ap_route.get("reachable") else {"ok": False}
                        if ap_route.get("reachable") and ap_target.get("ok"):
                            req_target = "android_phone"
                            route = ap_route
                            with _algo_upgrade_lock:
                                _algo_upgrade_state["last_message"] = "PC non raggiungibile: passaggio automatico ad AI del Telefono"
                        else:
                            self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": deleg_failed_err, "route": route})
                            return
                    else:
                        self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": deleg_failed_err, "route": route})
                        return
                is_pc_local_ondemand = (route.get("runtime_role") == "pc_host" and route.get("target_engine") == "pc_local" and not route.get("delegate"))
                target = ai_provider.resolve_llm_target(cfg, mc.DATA_DIR, target_engine=req_target, probe_live=not is_pc_local_ondemand)
                if not target.get("ok"):
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": target.get("error") or "Motore LLM non disponibile", "target": target})
                    return
                conn_q = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn_q)
                    if limit_sql is None:
                        rows = conn_q.execute(
                            """
                            SELECT id, title, url, source, summary_algo, summary_it
                            FROM news_items
                            WHERE summary_mode = 'algo' AND status NOT IN ('discarded')
                            ORDER BY CASE WHEN status='unread' THEN 0 ELSE 1 END, created_at DESC
                            """
                        ).fetchall()
                    else:
                        rows = conn_q.execute(
                            """
                            SELECT id, title, url, source, summary_algo, summary_it
                            FROM news_items
                            WHERE summary_mode = 'algo' AND status NOT IN ('discarded')
                            ORDER BY CASE WHEN status='unread' THEN 0 ELSE 1 END, created_at DESC
                            LIMIT ?
                            """,
                            (limit_sql,),
                        ).fetchall()
                    todo = [dict(r) for r in rows]
                finally:
                    conn_q.close()
                now_ts = time.monotonic()
                now_iso = datetime.now(timezone.utc).isoformat()
                with _algo_upgrade_lock:
                    _algo_upgrade_state.clear()
                    _algo_upgrade_state.update({
                        "status": "running" if todo else "done",
                        "started_at": now_iso,
                        "started_mono": now_ts,
                        "elapsed_sec": 0,
                        "total": len(todo),
                        "done": 0,
                        "current_title": "Avvio modello locale (llama.exe)..." if (todo and is_pc_local_ondemand) else "",
                        "engine_used": target["engine"],
                        "engine_label": target["engine_label"],
                        "errors": [],
                        "last_message": (
                            "Avvio modello locale (llama.exe)..." if (todo and is_pc_local_ondemand)
                            else (f"Avvio sintesi LLM su {len(todo)} bozze ({target['engine_label']})…" if todo else "Nessuna bozza algoritmo da sintetizzare.")
                        ),
                        "finished_at": "" if todo else now_iso,
                    })
                if not todo:
                    self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "done", "progress": _get_algo_upgrade_snapshot()})
                    return

                def _upgrade_worker(worker_cfg: dict[str, Any], worker_target: dict[str, Any], items_todo: list[dict[str, Any]], allow_ondemand: bool) -> None:
                    from morning_modules import radar as _radar_san
                    import morning_llm as _mllm
                    api_key = ai_provider.get_api_key(mc.DATA_DIR)
                    log_dir = mc.resolve_path(worker_cfg["paths"]["logs_dir"])
                    log_dir.mkdir(parents=True, exist_ok=True)
                    uw_log = log_dir / "urgent_worker.log"
                    def _log_uw(msg: str) -> None:
                        try:
                            with uw_log.open("a", encoding="utf-8") as lf:
                                lf.write(f"[{mc.utc_now_iso()}] [UPGRADE_LLM] {msg}\n")
                        except Exception:
                            pass
                    conn_w = mc.connect_db(worker_cfg)
                    llm_runner = None
                    done_cnt = 0
                    errs: list[str] = []
                    try:
                        if allow_ondemand:
                            alive_now, _, _ = ai_provider._is_engine_alive(
                                {"provider": "llama_cpp", "base_url": worker_target.get("base_url")}, timeout=1.5
                            )
                            if not alive_now:
                                with _algo_upgrade_lock:
                                    _algo_upgrade_state["current_title"] = "Avvio modello locale (llama.exe)..."
                                    _algo_upgrade_state["last_message"] = "Avvio modello locale (llama.exe)..."
                                _log_uw("Porta 8082 spenta: avvio on-demand llama.exe fast")
                                llm_runner = _mllm.LLMRunner(worker_cfg, conn_w)
                                ok_boot, boot_msg = llm_runner.ensure_fast_llama_server()
                                if getattr(llm_runner, "used_ram_fallback", False):
                                    _log_uw(getattr(llm_runner, "last_ram_note", "[RAM_FALLBACK]"))
                                    with _algo_upgrade_lock:
                                        _algo_upgrade_state["engine_used"] = f"pc_local:{getattr(llm_runner, 'selected_model_name', 'fallback')}"
                                _log_uw(f"ensure_fast_llama_server -> ok={ok_boot} msg={boot_msg}")
                                if not ok_boot:
                                    with _algo_upgrade_lock:
                                        elapsed = max(0, int(time.monotonic() - (_algo_upgrade_state.get("started_mono") or time.monotonic())))
                                        _algo_upgrade_state.update({
                                            "status": "error",
                                            "done": 0,
                                            "current_title": "",
                                            "elapsed_sec": elapsed,
                                            "errors": [f"Avvio llama.exe fallito: {boot_msg}"],
                                            "finished_at": datetime.now(timezone.utc).isoformat(),
                                            "last_message": f"Avvio llama.exe fallito: {boot_msg}",
                                        })
                                    return

                        fb_block = mc.get_news_feedback_prompt_block(conn_w, engine_used=worker_target["engine"])
                        sys_p = (
                            "Sei un assistente editoriale italiano. Rispondi SOLO con un oggetto JSON valido con questi campi:\n"
                            '{"summary_it": "", "pro": [], "contro": [], "feasible": null, "feasible_reason": ""}\n'
                            "Regole: scrivi summary_it in 2-3 frasi italiane chiare basate solo sul testo fornito. "
                            "pro e contro sono array di brevi frasi: compilali solo se presenti davvero nel testo dell'articolo, altrimenti lascia []. "
                            "feasible può essere solo \"SÌ\", \"FORSE\", \"NO\" oppure null (lascia null se la notizia è puramente informativa). "
                            "Se feasible è null lascia feasible_reason vuoto (\"\")."
                        )
                        if fb_block:
                            sys_p = f"{sys_p}\n\n{fb_block}"
                        def _clean_plain_summary(txt: str, max_chars: int = 350) -> str:
                            t = (txt or "").strip()
                            if t.startswith("```"):
                                ls = t.splitlines()
                                if ls and ls[0].strip().startswith("```"):
                                    ls = ls[1:]
                                if ls and ls[-1].strip().startswith("```"):
                                    ls = ls[:-1]
                                t = "\n".join(ls).strip()
                            t = re.sub(r"\s+", " ", t).strip().strip('"\'`')
                            if len(t) > max_chars:
                                cut = t[:max_chars]
                                for sep in (". ", "! ", "? "):
                                    pos = cut.rfind(sep)
                                    if pos >= 80:
                                        return cut[: pos + 1].strip()
                                return cut.rsplit(" ", 1)[0].strip() + "…"
                            return t

                        is_phone_llm = worker_target["engine"] == "android_phone"
                        call_timeout = 60.0 if is_phone_llm else 75.0
                        src_limit = 600 if is_phone_llm else 2400
                        short_url = str(worker_target.get("base_url") or "127.0.0.1:8082").replace("http://", "").replace("https://", "")
                        phone_sys_p = "Traduci fedelmente in italiano le frasi seguenti. Non aggiungere commenti, titoli o preamboli. Restituisci solo la traduzione."
                        def _sanitize_translated_out(raw_out: str, orig_txt: str, title_txt: str) -> str:
                            t = _clean_plain_summary(raw_out, 520)
                            t = re.sub(r"^\s*(?:traduzione|ecco\s+la\s+traduzione|riassunto)\s*:\s*", "", t, flags=re.IGNORECASE).strip()
                            if not t:
                                return ""
                            if orig_txt and len(t) < max(20, int(len(orig_txt) * 0.35)):
                                return ""
                            parts = [p.strip().lower() for p in re.split(r"(?<=[.!?])\s+", t) if len(p.strip()) >= 12]
                            if parts:
                                counts: dict[str, int] = {}
                                for p in parts:
                                    counts[p] = counts.get(p, 0) + 1
                                    if counts[p] > 2:
                                        return ""
                            t_low = (title_txt or "").strip().lower()
                            if t_low and len(t_low) >= 12 and t.lower().count(t_low) > 2:
                                return ""
                            return _clean_plain_summary(t, 420)
                        for idx_it, it in enumerate(items_todo, 1):
                            title_short = str(it.get("title") or "")[:70]
                            src_raw = str(it.get("summary_algo") or it.get("summary_it") or "")
                            extr_clean = algo_engine.extractive_summary(src_raw, max_sentences=3, title=str(it.get("title") or ""))
                            u_p = extr_clean if is_phone_llm else f"Titolo: {it.get('title')}\nFonte: {it.get('source')}\nTesto base:\n{src_raw[:src_limit]}"
                            with _algo_upgrade_lock:
                                el_now = max(0, int(time.monotonic() - (_algo_upgrade_state.get("started_mono") or time.monotonic())))
                                _algo_upgrade_state["item_started_mono"] = time.monotonic()
                                _algo_upgrade_state["current_title"] = title_short
                                _algo_upgrade_state["elapsed_sec"] = el_now
                                _algo_upgrade_state["last_message"] = (
                                    f"Traduzione su {short_url} ({len(u_p)} char)…"
                                    if is_phone_llm else f"Invio a {short_url} (prompt {len(u_p)} char)…"
                                )
                            try:
                                s_it = ""
                                pro = ""
                                con = ""
                                feas = ""
                                fnote = ""
                                if is_phone_llm:
                                    # Se vuoto o già in italiano, mantiene direttamente il riassunto estrattivo deterministico
                                    if not extr_clean or algo_engine.looks_italian(extr_clean):
                                        final_txt = extr_clean or str(it.get("summary_algo") or it.get("summary_it") or "").strip()
                                        if final_txt:
                                            conn_w.execute(
                                                "UPDATE news_items SET summary_it=?, summary_algo=?, summary_mode='algo', summary_status='ready' WHERE id=?",
                                                (final_txt, final_txt, it["id"]),
                                            )
                                            conn_w.commit()
                                            done_cnt += 1
                                        continue
                                    # Se OPUS-MT EN->IT locale è pronto su 127.0.0.1:8082, usalo prima dell'LLM!
                                    opus_used = False
                                    try:
                                        base_ph = str(worker_target.get("base_url") or "http://127.0.0.1:8082").rstrip("/")
                                        with urllib.request.urlopen(f"{base_ph}/v1/translate/status", timeout=2.0) as r_st:
                                            st_opus = json.loads(r_st.read().decode("utf-8", errors="replace"))
                                        if st_opus.get("ready"):
                                            tr_b = json.dumps({"text": extr_clean, "src": "en", "tgt": "it"}, ensure_ascii=False).encode("utf-8")
                                            req_tr = urllib.request.Request(
                                                f"{base_ph}/v1/translate",
                                                data=tr_b,
                                                headers={"Content-Type": "application/json", "Content-Length": str(len(tr_b)), "Connection": "close"},
                                                method="POST",
                                            )
                                            with urllib.request.urlopen(req_tr, timeout=25.0) as r_tr:
                                                tr_j = json.loads(r_tr.read().decode("utf-8", errors="replace"))
                                            tr_txt = _sanitize_translated_out(str(tr_j.get("translated_text") or ""), extr_clean, str(it.get("title") or ""))
                                            if tr_txt:
                                                conn_w.execute(
                                                    "UPDATE news_items SET summary_it=?, summary_algo=?, summary_mode='algo', summary_status='ready' WHERE id=?",
                                                    (tr_txt, extr_clean, it["id"]),
                                                )
                                                conn_w.commit()
                                                done_cnt += 1
                                                opus_used = True
                                    except Exception:
                                        opus_used = False
                                    if opus_used:
                                        continue
                                    ep = f"{str(worker_target.get('base_url') or 'http://127.0.0.1:8082').rstrip('/')}/v1/chat/completions"
                                    p_bytes = json.dumps({
                                        "model": str(worker_target.get("model") or ""),
                                        "messages": [
                                            {"role": "system", "content": phone_sys_p},
                                            {"role": "user", "content": extr_clean},
                                        ],
                                        "temperature": 0.1,
                                        "repeat_penalty": 1.25,
                                        "max_tokens": 220,
                                        "stream": False,
                                    }, ensure_ascii=False).encode("utf-8")
                                    req_ph = urllib.request.Request(
                                        ep,
                                        data=p_bytes,
                                        headers={
                                            "Content-Type": "application/json",
                                            "Content-Length": str(len(p_bytes)),
                                            "Connection": "close",
                                        },
                                        method="POST",
                                    )
                                    with urllib.request.urlopen(req_ph, timeout=call_timeout) as r_ph:
                                        raw_ph = json.loads(r_ph.read().decode("utf-8", errors="replace"))
                                    ch_ph = raw_ph.get("choices") or []
                                    raw_txt_ph = str((((ch_ph[0] if ch_ph else {}).get("message") or {}).get("content")) or "")
                                    usage_ph = raw_ph.get("usage") or {}
                                    timings_ph = raw_ph.get("timings") or {}
                                    with _algo_upgrade_lock:
                                        if usage_ph.get("prompt_tokens") is not None:
                                            _algo_upgrade_state["last_prompt_tokens"] = int(usage_ph["prompt_tokens"])
                                        if usage_ph.get("completion_tokens") is not None:
                                            _algo_upgrade_state["last_gen_tokens"] = int(usage_ph["completion_tokens"])
                                        if timings_ph.get("tokens_per_sec") is not None:
                                            _algo_upgrade_state["last_tps"] = float(timings_ph["tokens_per_sec"])
                                    san_tr = _sanitize_translated_out(raw_txt_ph, extr_clean, str(it.get("title") or ""))
                                    if san_tr:
                                        conn_w.execute(
                                            "UPDATE news_items SET summary_it=?, summary_algo=?, summary_mode='llm', summary_status='ready' WHERE id=?",
                                            (san_tr, extr_clean, it["id"]),
                                        )
                                    else:
                                        # Scarta output LLM in loop / troppo corto e conserva summary_algo deterministico
                                        conn_w.execute(
                                            "UPDATE news_items SET summary_it=?, summary_algo=?, summary_mode='algo', summary_status='ready' WHERE id=?",
                                            (extr_clean, extr_clean, it["id"]),
                                        )
                                    conn_w.commit()
                                    done_cnt += 1
                                else:
                                    try:
                                        parsed_j = ai_provider.call_llm_json(worker_target, sys_p, u_p, api_key=api_key, timeout=call_timeout)
                                        s_it = str(parsed_j.get("summary_it") or "").strip()
                                        if not s_it:
                                            raise ValueError("Risposta LLM priva di summary_it")
                                        san = _radar_san.sanitize_news_analysis(parsed_j)
                                        pro = san["pro"][0] if san["pro"] else ""
                                        con = san["contro"][0] if san["contro"] else ""
                                        feas = san["feasible"] or ""
                                        fnote = san["feasible_reason"]
                                        conn_w.execute(
                                            """
                                            UPDATE news_items
                                            SET summary_it=?, summary_pro=?, summary_con=?, feasibility_label=?, feasibility_note=?,
                                                summary_mode='llm', summary_status='ready'
                                            WHERE id=?
                                            """,
                                            (s_it, pro, con, feas, fnote, it["id"]),
                                        )
                                        conn_w.commit()
                                        done_cnt += 1
                                    except Exception as j_exc:
                                        je = str(j_exc)
                                        if "snippet:" in je and "Nessun JSON valido" in je:
                                            snip = _clean_plain_summary(je.split("snippet:", 1)[1], 350)
                                            if snip:
                                                conn_w.execute(
                                                    """
                                                    UPDATE news_items
                                                    SET summary_it=?, summary_mode='llm', summary_status='ready'
                                                    WHERE id=?
                                                    """,
                                                    (snip, it["id"]),
                                                )
                                                conn_w.commit()
                                                done_cnt += 1
                                            else:
                                                raise
                                        else:
                                            raise
                            except Exception as exc:
                                err_str = str(exc)
                                if "timed out" in err_str.lower() or "timeout" in err_str.lower():
                                    err_str = f"timeout {int(call_timeout)}s su {short_url}"
                                detail = f"{title_short[:35]}: {err_str}"
                                errs.append(detail[:240])
                                _log_uw(f"FAIL engine={worker_target['engine']} url={worker_target.get('base_url')} id={it.get('id')} err={err_str}")
                            with _algo_upgrade_lock:
                                _algo_upgrade_state.update({
                                    "done": done_cnt,
                                    "errors": errs[:12],
                                    "elapsed_sec": max(0, int(time.monotonic() - (_algo_upgrade_state.get("started_mono") or time.monotonic()))),
                                    "last_message": (
                                        f"{done_cnt}/{len(items_todo)} convertite ({worker_target['engine_label']})"
                                        + (f" · ultimo err: {errs[-1][:70]}" if errs else "")
                                    ),
                                })
                        with _algo_upgrade_lock:
                            elapsed = max(0, int(time.monotonic() - (_algo_upgrade_state.get("started_mono") or time.monotonic())))
                            final_msg = (
                                f"Convertite {done_cnt}/{len(items_todo)} con {worker_target['engine_label']}"
                                if (done_cnt > 0 or not errs)
                                else f"Errore su {worker_target['engine_label']}: {errs[0]}"
                            )
                            _algo_upgrade_state.update({
                                "status": "done" if done_cnt > 0 or not errs else "error",
                                "done": done_cnt,
                                "current_title": "",
                                "elapsed_sec": elapsed,
                                "errors": errs[:12],
                                "finished_at": datetime.now(timezone.utc).isoformat(),
                                "last_message": final_msg,
                            })
                    finally:
                        if llm_runner is not None:
                            try:
                                llm_runner.shutdown_fast_server()
                                _log_uw("shutdown_fast_server completato (solo PID proprio)")
                            except Exception as exc_sh:
                                _log_uw(f"shutdown_fast_server err={exc_sh}")
                        conn_w.close()

                threading.Thread(target=_upgrade_worker, args=(cfg, target, todo, is_pc_local_ondemand), daemon=True, name="algo-upgrade-worker").start()
                self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "running", "progress": _get_algo_upgrade_snapshot()})
                return

            if path == "/api/v1/batch/run":
                bp = getattr(AppState, "_manual_batch_proc", None)
                if bp is not None and bp.poll() is None:
                    self._send_json(HTTPStatus.CONFLICT, {"ok": False, "status": "already_running", "pid": bp.pid})
                    return
                log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
                log_dir.mkdir(parents=True, exist_ok=True)
                log_file = log_dir / "manual_batch.log"
                cmd = [sys.executable, str(mc.BASE_DIR / "morning_agent.py"), "--force-news-day", "--skip-pdf"]
                if mc.DATA_DIR != (mc.BASE_DIR / "data"):
                    cmd.extend(["--data-dir", str(mc.DATA_DIR)])
                if mc.CONFIG_PATH != (mc.BASE_DIR / "config.json").resolve():
                    cmd.extend(["--config", str(mc.CONFIG_PATH)])
                popen_kw: dict[str, Any] = {
                    "cwd": str(mc.BASE_DIR),
                    "stdout": log_file.open("a", encoding="utf-8"),
                    "stderr": subprocess.STDOUT,
                }
                if sys.platform == "win32":
                    popen_kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.Popen(cmd, **popen_kw)
                AppState._manual_batch_proc = proc
                AppState._manual_batch_meta = {"status": "running", "last_run": mc.utc_now_iso(), "pid": proc.pid, "log": str(log_file)}
                self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "running", "pid": proc.pid, "last_run": AppState._manual_batch_meta["last_run"]})
                return

            if path == "/api/v1/news/sources-toggle":
                url = str(body.get("url") or "").strip()
                name = str(body.get("name") or url).strip()
                action = str(body.get("action") or "toggle").strip().lower()
                if not url:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "url_required"})
                    return
                try:
                    currently = mc.is_feed_in_config(cfg, url)
                    want_add = (action == "add") or (action == "toggle" and not currently)
                    if want_add:
                        # Scegli un gruppo valido esistente in config.json -> feeds
                        feeds_dict = cfg.get("feeds") or {}
                        target_grp = next(iter(feeds_dict.keys()), "dev_build")
                        if "news" in feeds_dict:
                            target_grp = "news"
                        elif "ai_hw" in feeds_dict:
                            target_grp = "ai_hw"
                        if target_grp not in feeds_dict:
                            cfg.setdefault("feeds", {})[target_grp] = {"rss": []}
                            mc.save_config_with_backup(cfg, mc.CONFIG_PATH)
                        res = mc.add_feed_to_config(target_grp, name, url, mc.CONFIG_PATH)
                        installed = True
                    else:
                        res = mc.remove_feed_from_config(url, mc.CONFIG_PATH)
                        installed = False
                    # Ricarica cfg in memoria
                    state.cfg = mc.load_config(mc.CONFIG_PATH)
                    self._send_json(HTTPStatus.OK, {"ok": True, "installed": installed, "url": url, "detail": res})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/v1/news/summarize-pending":
                spawned = _maybe_spawn_news_summary_worker(cfg)
                conn = mc.connect_db(cfg)
                try:
                    wid = mc.current_week_id()
                    pend = conn.execute(
                        "SELECT COUNT(*) AS c FROM news_items WHERE week_id=? AND (summary_status='pending' OR summary_pro='')",
                        (wid,),
                    ).fetchone()["c"]
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "worker_spawned": spawned, "pending_count": int(pend)})
                return

            if path.startswith("/api/v1/news/") and path.endswith("/action"):
                nid = path.split("/")[-2]
                new_status = str(body.get("status") or "").strip().lower()
                today_slot = str(body.get("today_slot") or "").strip().lower()
                archived_id = None
                lib_rel_path = ""
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM news_items WHERE id=?", (nid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "news_not_found"})
                        return
                    if new_status in {"unread", "seen", "discarded", "saved"}:
                        conn.execute("UPDATE news_items SET status=? WHERE id=?", (new_status, nid))
                    if today_slot in {"none", "piatto", "contorno"}:
                        if today_slot in {"piatto", "contorno"}:
                            # Un solo elemento attivo per slot nella settimana corrente
                            conn.execute(
                                "UPDATE news_items SET today_slot='none' WHERE week_id=? AND today_slot=?",
                                (row["week_id"], today_slot),
                            )
                        conn.execute("UPDATE news_items SET today_slot=?, status='saved' WHERE id=?", (today_slot, nid))
                    if new_status == "saved":
                        r_dict = dict(row)
                        now_iso = mc.utc_now_iso()
                        archived_id = f"news_arch_{nid}"
                        title_txt = str(r_dict.get("title_it") or r_dict.get("title") or "Notizia archiviata").strip()
                        hook_txt = str(r_dict.get("summary_it") or r_dict.get("summary") or r_dict.get("snippet") or "").strip()
                        src_txt = str(r_dict.get("source") or r_dict.get("feed_name") or "Notizie").strip()
                        url_txt = str(r_dict.get("url") or "").strip()
                        topic_txt = str(r_dict.get("topic") or "notizie").strip()
                        score_val = float(r_dict.get("score") or 0.0)
                        body_md = (
                            f"# {title_txt}\n\n"
                            f"- Fonte: {src_txt}\n"
                            + (f"- Link: {url_txt}\n" if url_txt else "")
                            + f"- Salvata il: {now_iso}\n\n"
                            + (f"{hook_txt}\n" if hook_txt else "")
                        )
                        try:
                            safe_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", archived_id)[:80]
                            lib_dir = mc.DATA_DIR / "Library" / "Archivio"
                            lib_dir.mkdir(parents=True, exist_ok=True)
                            lib_fp = lib_dir / f"{safe_slug}.md"
                            tmp_fp = lib_fp.with_suffix(".md.tmp")
                            tmp_fp.write_text(body_md, encoding="utf-8")
                            tmp_fp.replace(lib_fp)
                            lib_rel_path = f"Library/Archivio/{safe_slug}.md"
                        except Exception:
                            lib_rel_path = ""
                        conn.execute(
                            """
                            INSERT INTO seen_items (
                                id, type, title, hook, source, url, topic, score, body_md,
                                tags_json, meta_json, status, vote_dir, vote_mode, promoted_path,
                                created_at, updated_at
                            ) VALUES (?, 'news', ?, ?, ?, ?, ?, ?, ?, '["notizie","archivio"]', ?, 'kept_theory', 'right', 'teoria', ?, ?, ?)
                            ON CONFLICT(id) DO UPDATE SET
                                title=excluded.title,
                                hook=excluded.hook,
                                source=excluded.source,
                                url=excluded.url,
                                body_md=excluded.body_md,
                                status='kept_theory',
                                vote_mode='teoria',
                                promoted_path=excluded.promoted_path,
                                updated_at=excluded.updated_at
                            """,
                            (
                                archived_id,
                                title_txt,
                                hook_txt,
                                src_txt,
                                url_txt,
                                topic_txt,
                                score_val,
                                body_md,
                                json.dumps({"news_id": nid, "archived_from": "news"}, ensure_ascii=False),
                                lib_rel_path,
                                now_iso,
                                now_iso,
                            ),
                        )
                        try:
                            conn.execute("DELETE FROM notes_fts WHERE doc_id=?", (archived_id,))
                            conn.execute(
                                "INSERT INTO notes_fts(doc_id, kind, title, body, tags, path) VALUES (?, 'archivio', ?, ?, ?, ?)",
                                (archived_id, title_txt, hook_txt or body_md, f"notizie archivio {topic_txt}", lib_rel_path),
                            )
                        except Exception:
                            pass
                    conn.commit()
                    updated = dict(conn.execute("SELECT * FROM news_items WHERE id=?", (nid,)).fetchone())
                finally:
                    conn.close()
                payload_out: dict[str, Any] = {"ok": True, "item": updated}
                if new_status == "saved":
                    payload_out["archived"] = True
                    payload_out["id"] = archived_id
                    if lib_rel_path:
                        payload_out["library_path"] = lib_rel_path
                self._send_json(HTTPStatus.OK, payload_out)
                return

            if path == "/api/v1/ai/test":
                override_u = str((body if isinstance(body, dict) else {}).get("base_url") or "").strip()
                res = ai_provider.test_ai_connection(cfg, mc.DATA_DIR, override_url=override_u)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/ai/local-selftest":
                ap_cfg = ((cfg.get("ai") or {}).get("android_phone") or {})
                base_u = str((body or {}).get("base_url") or ap_cfg.get("base_url") or "http://127.0.0.1:8082").strip().rstrip("/")
                if not base_u:
                    base_u = "http://127.0.0.1:8082"
                target_url = f"{base_u}/v1/chat/completions"
                payload_obj = {
                    "model": str(ap_cfg.get("model") or ""),
                    "messages": [{"role": "user", "content": "Rispondi solo con: OK"}],
                    "max_tokens": 16,
                    "stream": False,
                }
                payload_bytes = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
                req = urllib.request.Request(
                    target_url,
                    data=payload_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(payload_bytes)),
                        "Connection": "close",
                    },
                    method="POST",
                )
                t0 = time.monotonic()
                http_status: int | None = None
                resp_text = ""
                prompt_tok: int | None = None
                comp_tok: int | None = None
                tps_val: float | None = None
                err_msg: str | None = None
                ok_flag = False
                try:
                    with urllib.request.urlopen(req, timeout=25.0) as r:
                        http_status = int(getattr(r, "status", 200) or 200)
                        raw_b = r.read().decode("utf-8", errors="replace")
                    if not raw_b.strip():
                        err_msg = "empty body"
                    else:
                        data = json.loads(raw_b)
                        choices = data.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            resp_text = str(((choices[0].get("message") or {}).get("content")) or "")[:200]
                        usage = data.get("usage") or {}
                        timings = data.get("timings") or {}
                        if usage.get("prompt_tokens") is not None:
                            prompt_tok = int(usage["prompt_tokens"])
                        if usage.get("completion_tokens") is not None:
                            comp_tok = int(usage["completion_tokens"])
                        if timings.get("tokens_per_sec") is not None:
                            tps_val = float(timings["tokens_per_sec"])
                        elif timings.get("predicted_per_second") is not None:
                            tps_val = round(float(timings["predicted_per_second"]), 2)
                        ok_flag = bool(resp_text.strip())
                        if not ok_flag:
                            err_msg = "empty assistant content"
                except urllib.error.HTTPError as exc:
                    http_status = int(exc.code)
                    try:
                        eb = exc.read().decode("utf-8", errors="replace")[:260]
                    except Exception:
                        eb = str(exc.reason)
                    err_msg = f"HTTP {exc.code}: {eb}"
                except TimeoutError:
                    err_msg = "timeout 25s"
                except Exception as exc:
                    em = str(exc)
                    if "timed out" in em.lower():
                        err_msg = "timeout 25s"
                    elif "refused" in em.lower():
                        err_msg = "connection refused"
                    else:
                        err_msg = f"{type(exc).__name__}: {em[:200]}"
                elapsed_ms = max(0, int((time.monotonic() - t0) * 1000))
                if ok_flag and tps_val is None and comp_tok and elapsed_ms > 0:
                    tps_val = round((comp_tok * 1000.0) / elapsed_ms, 2)
                self._send_json(HTTPStatus.OK, {
                    "ok": ok_flag,
                    "url": target_url,
                    "http_status": http_status,
                    "elapsed_ms": elapsed_ms,
                    "response_text": resp_text,
                    "prompt_tokens": prompt_tok,
                    "completion_tokens": comp_tok,
                    "tps": tps_val,
                    "error": err_msg,
                })
                return

            if path == "/api/v1/ai/recommend-mobile":
                res = ai_provider.recommend_mobile_model(body if isinstance(body, dict) else {})
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/ai/auto-configure":
                res = ai_provider.auto_configure_ai(state.config_path, mc.DATA_DIR)
                state.reload_cfg()
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/ai/models/download":
                try:
                    mid = str((body if isinstance(body, dict) else {}).get("model_id") or "").strip()
                    entry = next((m for m in _CURATED_GGUF_MODELS if m["id"] == mid), None)
                    if not entry:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"Modello non valido: {mid}"})
                        return
                    res = _start_gguf_download(entry)
                    self._send_json(HTTPStatus.ACCEPTED if res.get("ok") else HTTPStatus.CONFLICT, res)
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                return

            if path == "/api/v1/ai/models/download/cancel":
                _model_dl_cancel.set()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/v1/ai/models/delete":
                fname = str((body if isinstance(body, dict) else {}).get("filename") or "").strip()
                safe = Path(fname).name
                if not safe or not safe.lower().endswith(".gguf"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Nome file .gguf non valido."})
                    return
                target = _local_models_dir() / safe
                if not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "File modello non trovato."})
                    return
                target.unlink()
                self._send_json(HTTPStatus.OK, {"ok": True, "deleted": safe})
                return

            if path == "/api/v1/decision/test":
                self._send_json(HTTPStatus.OK, decision_engine.test_engine(cfg))
                return

            if path == "/api/v1/decision/route-intent":
                b = body if isinstance(body, dict) else {}
                res = intent_router.route_intent(cfg, state.plugins, str(b.get("text") or ""), current_date=b.get("current_date"))
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/decision/execute-intent":
                b = body if isinstance(body, dict) else {}
                st_code, res = intent_router.execute_intent(cfg, state.plugins, b)
                self._send_json(st_code, res)
                return

            if path == "/api/v1/decision/eval":
                b = body if isinstance(body, dict) else {}
                mode_d = str(b.get("mode") or "choice").strip().lower()
                q = str(b.get("question") or "").strip()
                ctx_txt = str(b.get("context") or "").strip() or None
                task_name = str(b.get("task") or "api_decision_eval").strip()
                if not q:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "question_required"})
                    return
                if mode_d == "choice":
                    res = decision_engine.decide_choice(cfg, q, list(b.get("candidates") or []), context=ctx_txt, task=task_name)
                elif mode_d == "score":
                    sc_raw = b.get("scale") or [1, 5]
                    scale = (int(sc_raw[0]), int(sc_raw[1])) if isinstance(sc_raw, list) and len(sc_raw) == 2 else (1, 5)
                    res = decision_engine.decide_score(cfg, q, dict(b.get("candidate") or {}), scale=scale, context=ctx_txt, task=task_name)
                elif mode_d == "noul":
                    res = decision_engine.decide_noul(cfg, q, dict(b.get("candidate") or {}), context=ctx_txt, task=task_name)
                elif mode_d == "rank":
                    ranked, meta = decision_engine.rank_candidates(
                        cfg, q, list(b.get("candidates") or []), context=ctx_txt,
                        top_k=int(b.get("top_k") or 5), task=task_name,
                    )
                    res = {"ok": True, "ranked": ranked, "decision_meta": meta}
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_mode"})
                    return
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/vision/match-known":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    matches = vision_learning.find_known_matches(
                        conn,
                        str(b.get("domain") or ""),
                        str(b.get("dhash_hex") or ""),
                        list(b.get("palette") or []),
                        max_results=int(b.get("max_results") or 3),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "matches": matches})
                finally:
                    conn.close()
                return

            if path == "/api/v1/vision/draft":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    item, created = vision_learning.enqueue_draft(
                        conn,
                        client_event_id=str(b.get("client_event_id") or ""),
                        domain=str(b.get("domain") or "cucina_pantry"),
                        store_name=str(b.get("store_name") or ""),
                        keep_image=bool(b.get("keep_image")),
                        image_b64=str(b.get("image_b64") or ""),
                        phone_draft=b.get("phone_draft") or {},
                        dhash_hex=str(b.get("dhash_hex") or ""),
                        palette=list(b.get("palette") or []),
                        model_mobile=str(b.get("model_mobile") or ""),
                    )
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "created": created, "item": item})
                return

            if path == "/api/v1/vision/queue/process":
                conn = mc.connect_db(cfg)
                results = []
                try:
                    vision_learning.ensure_tables(conn)
                    pending = conn.execute("SELECT id FROM vision_queue WHERE status='queued_pc' ORDER BY id ASC LIMIT 10").fetchall()
                    for r in pending:
                        results.append(vision_learning.process_queue_item(cfg, conn, int(r["id"])))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "processed": len(results), "results": results})
                return

            m_vq_conf = re.match(r"^/api/v1/vision/queue/(\d+)/confirm$", path)
            if m_vq_conf:
                item_id = int(m_vq_conf.group(1))
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = vision_learning.confirm_queue_item(
                        conn,
                        item_id,
                        dict(b.get("user_final") or b),
                        entity_id=str(b.get("entity_id") or ""),
                        label=str(b.get("label") or ""),
                    )
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            if path == "/api/v1/vision/fingerprints/reset":
                conn = mc.connect_db(cfg)
                try:
                    vision_learning.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM visual_fingerprints")
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            if path == "/api/v1/onboarding/apply-interview":
                b = body if isinstance(body, dict) else {}
                res = onboarding_recommender.apply_interview(mc.DATA_DIR, state.config_path, b, mc.BASE_DIR / "catalog_packs")
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/inbox/classify":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = onboarding_recommender.classify_inbox(conn, str(b.get("text") or ""), str(b.get("url") or ""))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/inbox/correct":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = onboarding_recommender.learn_inbox_correction(conn, str(b.get("text") or ""), str(b.get("label") or "secchio"))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/onboarding/complete":
                pf = mc.DATA_DIR / "profile.json"
                pf.parent.mkdir(parents=True, exist_ok=True)
                prof = {
                    "onboarding_completed": True,
                    "app_name": str(body.get("app_name") or "Personal Hub").strip(),
                    "display_name": str(body.get("display_name") or "").strip(),
                    "locale": "en" if body.get("locale") == "en" else "it",
                    "currency": body.get("currency") if body.get("currency") in ("EUR", "USD", "GBP", "CHF") else "EUR",
                    "timezone": str(body.get("timezone") or "auto"),
                    "location_name": str(body.get("location_name") or "").strip(),
                    "lat": body.get("lat"),
                    "lon": body.get("lon"),
                    "climate_zone": str(body.get("climate_zone") or "").strip(),
                    "pricing_area": str(body.get("pricing_area") or "").strip(),
                    "pricing_cap": str(body.get("pricing_cap") or "").strip(),
                    "rss_preset": str(body.get("rss_preset") or "neutral_tech"),
                    "active_preset": str(body.get("active_preset") or "essential"),
                    "demo_loaded": False,
                }
                # Applica preset moduli (solo plugin esistenti)
                presets_p = mc.BASE_DIR / "presets.json"
                if presets_p.is_file():
                    try:
                        presets = json.loads(presets_p.read_text(encoding="utf-8"))
                        chosen = presets.get(prof["active_preset"])
                        if chosen:
                            allowed = chosen.get("plugins")
                            for p in state.plugins.discover():
                                pid = p["id"]
                                active = True if allowed == "*" else (pid in allowed)
                                state.plugins.set_plugin_state(pid, season_status="active" if active else "dormant")
                    except Exception:
                        pass
                # Applica modalità AI se inviata
                if body.get("ai_mode") in ai_provider.VALID_MODES:
                    cfg_cur = state.reload_cfg()
                    ai_b = dict(cfg_cur.get("ai") or {})
                    ai_b["mode"] = body["ai_mode"]
                    cfg_cur["ai"] = ai_b
                    tmp_c = state.config_path.with_suffix(".json.tmp")
                    tmp_c.write_text(json.dumps(cfg_cur, indent=2, ensure_ascii=False), encoding="utf-8")
                    tmp_c.replace(state.config_path)
                # Carica dati demo opzionali
                demo_res = None
                if body.get("load_demo"):
                    demo_res = demo_loader.load_demo_data(mc.DATA_DIR, state.reload_cfg())
                    prof["demo_loaded"] = True
                tmp_p = pf.with_suffix(".json.tmp")
                tmp_p.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp_p.replace(pf)
                self._send_json(HTTPStatus.OK, {"ok": True, "profile": prof, "demo": demo_res})
                return

            if path == "/api/v1/demo/load":
                res = demo_loader.load_demo_data(mc.DATA_DIR, cfg)
                pf = mc.DATA_DIR / "profile.json"
                if pf.is_file():
                    try:
                        prof = json.loads(pf.read_text(encoding="utf-8"))
                        prof["demo_loaded"] = True
                        pf.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
                    except Exception:
                        pass
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/demo/clear":
                res = demo_loader.clear_demo_data(mc.DATA_DIR, cfg)
                pf = mc.DATA_DIR / "profile.json"
                if pf.is_file():
                    try:
                        prof = json.loads(pf.read_text(encoding="utf-8"))
                        prof["demo_loaded"] = False
                        pf.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
                    except Exception:
                        pass
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/system/factory-reset":
                if str(body.get("confirm_text") or "").strip() != "RESET TOTALE":
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "confirm_text_mismatch", "expected": "RESET TOTALE"})
                    return
                preserve_connections = bool(body.get("preserve_connections", True))
                saved_repo_slug = ""
                saved_gh_token: bytes | None = None
                saved_pc_sync: Any = None
                saved_ai: Any = None
                if preserve_connections:
                    _pf_pre = mc.DATA_DIR / "preferences.json"
                    if _pf_pre.is_file():
                        try:
                            saved_repo_slug = str(json.loads(_pf_pre.read_text(encoding="utf-8")).get("update_repo_slug") or "")
                        except Exception:
                            saved_repo_slug = ""
                    _tp = mc.DATA_DIR / "plugins" / "github_update_token.txt"
                    if _tp.is_file():
                        try:
                            saved_gh_token = _tp.read_bytes()
                        except Exception:
                            saved_gh_token = None
                    if isinstance(cfg.get("pc_sync"), dict):
                        saved_pc_sync = json.loads(json.dumps(cfg["pc_sync"]))
                    if isinstance(cfg.get("ai"), dict):
                        saved_ai = json.loads(json.dumps(cfg["ai"]))
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                bk_dir = mc.DATA_DIR / "backups" / f"pre_factory_{ts}"
                bk_dir.mkdir(parents=True, exist_ok=True)
                # Backup WAL-safe di state.db e plugins/*.db
                for db_file in [mc.DATA_DIR / "state.db"] + list((mc.DATA_DIR / "plugins").glob("*.db") if (mc.DATA_DIR / "plugins").is_dir() else []):
                    if db_file.is_file():
                        dst = bk_dir / db_file.name
                        src_c = sqlite3.connect(str(db_file))
                        dst_c = sqlite3.connect(str(dst))
                        try:
                            src_c.backup(dst_c)
                        finally:
                            dst_c.close()
                            src_c.close()
                # Reset demo & profile onboarding_completed=false
                demo_loader.clear_demo_data(mc.DATA_DIR, cfg)
                pf = mc.DATA_DIR / "profile.json"
                prof = {"onboarding_completed": False, "app_name": "Personal Hub", "display_name": "", "locale": "it", "currency": "EUR", "timezone": "auto", "demo_loaded": False}
                pf.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
                if preserve_connections:
                    if saved_repo_slug:
                        _pref_p = mc.DATA_DIR / "preferences.json"
                        try:
                            _cur_pref = json.loads(_pref_p.read_text(encoding="utf-8")) if _pref_p.is_file() else {}
                        except Exception:
                            _cur_pref = {}
                        if not isinstance(_cur_pref, dict):
                            _cur_pref = {}
                        _cur_pref["update_repo_slug"] = saved_repo_slug
                        _pref_p.write_text(json.dumps(_cur_pref, indent=2, ensure_ascii=False), encoding="utf-8")
                    if saved_gh_token is not None:
                        _tp = mc.DATA_DIR / "plugins" / "github_update_token.txt"
                        _tp.parent.mkdir(parents=True, exist_ok=True)
                        _tp.write_bytes(saved_gh_token)
                    if saved_pc_sync is not None or saved_ai is not None:
                        _cur_cfg = state.reload_cfg()
                        if saved_pc_sync is not None:
                            _cur_cfg["pc_sync"] = saved_pc_sync
                        if saved_ai is not None:
                            _cur_cfg["ai"] = saved_ai
                        _tmp_c = state.config_path.with_suffix(".json.tmp")
                        _tmp_c.write_text(json.dumps(_cur_cfg, indent=2, ensure_ascii=False), encoding="utf-8")
                        _tmp_c.replace(state.config_path)
                        state.reload_cfg()
                self._send_json(HTTPStatus.OK, {"ok": True, "backup_dir": str(bk_dir), "onboarding_completed": False, "preserve_connections": preserve_connections})
                return

            if path == "/api/v1/feasibility/analyze":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = feasibility.analyze_idea(
                        cfg, conn,
                        target_type=str(b.get("target_type") or "manual"),
                        target_id=str(b.get("target_id") or ""),
                        title=str(b.get("title") or ""),
                        text=str(b.get("text") or ""),
                        use_llm=bool(b.get("use_llm", False)),
                    )
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            m_fp = re.match(r"^/api/v1/feasibility/(\d+)/promote-step$", path)
            if m_fp:
                conn = mc.connect_db(cfg)
                try:
                    res = feasibility.promote_step(conn, int(m_fp.group(1)))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            if path == "/api/v1/social/import-opml" or path == "/api/v1/social/follows":
                b = body if isinstance(body, dict) else {}
                src_url = str(b.get("source_url") or "").strip()
                raw_txt = str(b.get("content") or b.get("opml") or "").strip()
                try:
                    if src_url:
                        raw_txt, _ct = social_shares.fetch_remote_source(src_url)
                    if not raw_txt:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "empty_source"})
                        return
                    kind, norm = social_shares.normalize_feeds(raw_txt, cfg)
                except ValueError as ve:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(ve)})
                    return
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return
                dname = str(b.get("display_name") or norm.get("display_name") or "Curatore").strip()
                conn = mc.connect_db(cfg)
                try:
                    social_shares.ensure_tables(conn)
                    now = mc.utc_now_iso()
                    cur = conn.execute(
                        "INSERT INTO social_follows(display_name, source_url, kind, cached_payload_json, last_fetched_at, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (dname, src_url, kind, json.dumps(norm, ensure_ascii=False), now, str(b.get("notes") or ""), now),
                    )
                    conn.commit()
                    self._send_json(HTTPStatus.CREATED, {"ok": True, "id": cur.lastrowid, "display_name": dname, "kind": kind, "payload": norm})
                finally:
                    conn.close()
                return

            if path == "/api/v1/social/follow-feed":
                b = body if isinstance(body, dict) else {}
                res = social_shares.follow_feed(state.config_path, str(b.get("url") or ""), str(b.get("name") or ""), str(b.get("group") or "dev_build"))
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/social/follow-all":
                b = body if isinstance(body, dict) else {}
                added = 0
                for f in (b.get("feeds") or []):
                    if isinstance(f, dict) and f.get("url"):
                        r = social_shares.follow_feed(state.config_path, str(f["url"]), str(f.get("name") or ""), str(f.get("group") or "dev_build"))
                        if r.get("ok") and not r.get("already_followed"):
                            added += 1
                self._send_json(HTTPStatus.OK, {"ok": True, "added": added})
                return

            if path == "/api/v1/blueprints/import":
                b = body if isinstance(body, dict) else {}
                bp_obj = b.get("blueprint") if isinstance(b.get("blueprint"), dict) else b
                res = blueprint_manager.import_blueprint(state.config_path, mc.DATA_DIR, bp_obj)
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/packs/catalog/install":
                b = body if isinstance(body, dict) else {}
                pid = str(b.get("pack_id") or "").strip()
                cp_file = mc.BASE_DIR / "catalog_packs" / "pack_catalog.json"
                if not pid or not cp_file.is_file():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "pack_not_found"})
                    return
                cat_data = json.loads(cp_file.read_text(encoding="utf-8"))
                entry = next((p for p in (cat_data.get("packs") or []) if p.get("pack_id") == pid), None)
                if not entry:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "pack_not_in_catalog"})
                    return
                pf = mc.BASE_DIR / "catalog_packs" / str(entry["file"])
                pack_obj = json.loads(pf.read_text(encoding="utf-8"))
                conn = mc.connect_db(cfg)
                try:
                    res = pack_engine.install_pack(
                        conn, pack_obj,
                        status="trial" if b.get("trial") else "active",
                        source="builtin",
                        polling_tier=str(b.get("polling_tier") or entry.get("polling_tier") or "manual"),
                    )
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/packs/create" or path == "/api/v1/packs/install-v2":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = pack_engine.install_pack(
                        conn, b,
                        status=str(b.get("status") or ("trial" if b.get("trial") else "active")),
                        source=str(b.get("source") or "custom_local"),
                        polling_tier=str(b.get("polling_tier") or "daily"),
                    )
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            m_pk_td = re.match(r"^/api/v1/packs/([^/]+)/trial-decision$", path)
            if m_pk_td:
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = pack_engine.trial_decision(conn, m_pk_td.group(1), str(b.get("decision") or ""), str(b.get("reason_tag") or "altro"))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            m_pk_sg = re.match(r"^/api/v1/packs/([^/]+)/suggest-items$", path)
            if m_pk_sg:
                conn = mc.connect_db(cfg)
                try:
                    res = pack_engine.suggest_items(conn, m_pk_sg.group(1))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            if path == "/api/v1/quick-checkin/answer":
                b = body if isinstance(body, dict) else {}
                today = mc.local_today_str()
                conn = mc.connect_db(cfg)
                try:
                    mc.kv_set(conn, f"quick_checkin_done_{today}", "1")
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "recorded": len(b.get("answers") or [])})
                return

            if path == "/api/v1/pause-mode":
                b = body if isinstance(body, dict) else {}
                days = int(b.get("days") or 0)
                conn = mc.connect_db(cfg)
                try:
                    if days <= 0 or b.get("active") is False:
                        mc.kv_set(conn, "pause_mode_until", "")
                        until = ""
                    else:
                        from datetime import date, timedelta
                        until = (date.today() + timedelta(days=min(30, days))).isoformat()
                        mc.kv_set(conn, "pause_mode_until", until)
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "active": bool(until), "until": until})
                return

            if path == "/api/v1/rules/eval":
                b = body if isinstance(body, dict) else {}
                res = rules_engine.evaluate_event(str(b.get("event_type") or ""), b.get("payload") if isinstance(b.get("payload"), dict) else {})
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/v1/discard-memory":
                b = body if isinstance(body, dict) else {}
                conn = mc.connect_db(cfg)
                try:
                    res = pack_engine.add_discard_memory(conn, str(b.get("domain") or "news_feeds"), str(b.get("item_key") or ""), str(b.get("display_title") or ""), str(b.get("reason_tag") or "altro"))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/packs/export":
                res = pack_manager.export_pack(cfg, str(body.get("kind") or ""), str(body.get("domain") or ""), body.get("ids"))
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/v1/packs/import":
                try:
                    if body.get("url"):
                        pack = pack_manager.fetch_pack_from_url(str(body["url"]))
                    else:
                        pack = body.get("pack") if isinstance(body.get("pack"), dict) else body
                    res = pack_manager.import_pack(cfg, pack)
                    self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "imported": 0, "skipped": 0, "errors": [str(exc)]})
                return

            if path == "/api/v1/plugins/install":
                consent = body.get("consent_code_execution") is True
                exp_sha = str(body.get("expected_sha256") or "")
                try:
                    if body.get("zip_base64"):
                        b64 = str(body["zip_base64"])
                        if "," in b64:
                            b64 = b64.split(",", 1)[1]
                        zbytes = base64.b64decode(b64)
                        origin = "upload"
                    elif body.get("download_url"):
                        u = str(body["download_url"]).strip()
                        if not u.startswith("https://"):
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "https_required"})
                            return
                        import urllib.request as _ur
                        req = _ur.Request(u, headers={"User-Agent": "MorningAI-PluginInstaller/1.0"})
                        with _ur.urlopen(req, timeout=15.0) as resp:
                            zbytes = resp.read(plugin_installer.MAX_ZIP_BYTES + 1)
                        origin = u
                    else:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "zip_or_url_required"})
                        return
                    st, res = plugin_installer.install_zip_bytes(zbytes, expected_sha256=exp_sha, consent_code_execution=consent, origin=origin)
                    self._send_json(st, res)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/v1/data-room/export":
                import io as _io, zipfile as _zf
                buf = _io.BytesIO()
                manifest: dict[str, str] = {}
                include_media = bool(body.get("include_armadio_media", False))
                with _zf.ZipFile(buf, "w", compression=_zf.ZIP_DEFLATED) as zout:
                    # DB WAL-safe backup
                    db_candidates = [mc.DATA_DIR / "state.db"]
                    if (mc.DATA_DIR / "plugins").is_dir():
                        db_candidates.extend(sorted((mc.DATA_DIR / "plugins").glob("*.db")))
                    for dbf in db_candidates:
                        if not dbf.is_file():
                            continue
                        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
                            tmp_db = Path(tf.name)
                        try:
                            sc = sqlite3.connect(str(dbf))
                            dc = sqlite3.connect(str(tmp_db))
                            try:
                                sc.backup(dc)
                            finally:
                                dc.close()
                                sc.close()
                            raw = tmp_db.read_bytes()
                            arc = f"plugins/{dbf.name}" if dbf.parent.name == "plugins" else dbf.name
                            zout.writestr(arc, raw)
                            manifest[arc] = hashlib.sha256(raw).hexdigest()
                        finally:
                            tmp_db.unlink(missing_ok=True)
                    # JSON sicuri (esclude categoricamente *token*, *api_key*, app_token.txt)
                    for jf in ("appearance.json", "profile.json", "plugins_state.json"):
                        jp = mc.DATA_DIR / jf
                        if jp.is_file():
                            raw = jp.read_bytes()
                            zout.writestr(jf, raw)
                            manifest[jf] = hashlib.sha256(raw).hexdigest()
                    if include_media and (mc.DATA_DIR / "plugins" / "armadio_media").is_dir():
                        for mf in (mc.DATA_DIR / "plugins" / "armadio_media").glob("*"):
                            if mf.is_file() and mf.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                                raw = mf.read_bytes()
                                arc = f"plugins/armadio_media/{mf.name}"
                                zout.writestr(arc, raw)
                                manifest[arc] = hashlib.sha256(raw).hexdigest()
                    zout.writestr("manifest_sha256.json", json.dumps(manifest, indent=2, ensure_ascii=False))
                zraw = buf.getvalue()
                fname = f"stanza_dati_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(zraw)))
                self.end_headers()
                self.wfile.write(zraw)
                return

            if path == "/api/v1/data-room/import":
                import io as _io, zipfile as _zf
                b64 = str(body.get("zip_base64") or "").strip()
                if not b64:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "zip_base64_required"})
                    return
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                zbytes = base64.b64decode(b64)
                tmp_d = Path(tempfile.mkdtemp(prefix="mai_dr_imp_"))
                try:
                    with _zf.ZipFile(_io.BytesIO(zbytes)) as zf:
                        root_r = tmp_d.resolve()
                        for info in zf.infolist():
                            nm = info.filename
                            if nm.startswith("/") or nm.startswith("\\") or ":" in nm or ".." in Path(nm).parts:
                                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "zip_slip_detected"})
                                return
                            if any(tok in nm.lower() for tok in ("token", "api_key")):
                                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "forbidden_file_in_archive"})
                                return
                            dest = (tmp_d / nm).resolve()
                            if not str(dest).startswith(str(root_r)):
                                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "zip_slip_detected"})
                                return
                        zf.extractall(tmp_d)
                    # Verifica integrity_check sui .db
                    for dbf in tmp_d.rglob("*.db"):
                        c = sqlite3.connect(str(dbf))
                        try:
                            chk = c.execute("PRAGMA integrity_check").fetchone()[0]
                            if chk != "ok":
                                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"db_integrity_failed:{dbf.name}"})
                                return
                        finally:
                            c.close()
                    # Backup automatico pre-import
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    bk = mc.DATA_DIR / "backups" / f"pre_import_{ts}"
                    bk.mkdir(parents=True, exist_ok=True)
                    restored = 0
                    for src_f in tmp_d.rglob("*"):
                        if not src_f.is_file() or src_f.name == "manifest_sha256.json":
                            continue
                        rel = src_f.relative_to(tmp_d)
                        dst_f = mc.DATA_DIR / rel
                        if dst_f.is_file():
                            (bk / rel).parent.mkdir(parents=True, exist_ok=True)
                            (bk / rel).write_bytes(dst_f.read_bytes())
                        dst_f.parent.mkdir(parents=True, exist_ok=True)
                        dst_f.write_bytes(src_f.read_bytes())
                        restored += 1
                    self._send_json(HTTPStatus.OK, {"ok": True, "restored_files": restored, "backup_dir": str(bk)})
                finally:
                    import shutil as _sh
                    _sh.rmtree(tmp_d, ignore_errors=True)
                return

            if path == "/api/v1/menu/reset":
                today = mc.local_today_str()
                regenerate = bool(body.get("regenerate_now"))
                conn = mc.connect_db(cfg)
                menu_bundle = None
                try:
                    conn.execute(
                        "UPDATE daily_menu SET reset_triggered=1, updated_at=? WHERE menu_date=?",
                        (mc.utc_now_iso(), today),
                    )
                    job_id = None
                    if regenerate:
                        # Rigenerazione deterministica immediata (funziona anche in zero_ai e su Android)
                        cur_seed = int(mc.kv_get(conn, "menu_regen_seed", "0") or "0")
                        mc.kv_set(conn, "menu_regen_seed", str(cur_seed + 1))
                        from morning_modules import menu_day as _md
                        class _MenuCtx:
                            def __init__(self, c, cf, td):
                                self.conn = c
                                self.cfg = cf
                                self.today = td
                                self.exports: dict[str, Any] = {}
                            def enabled(self, _k: str) -> bool:
                                return True
                        _ctx = _MenuCtx(conn, cfg, today)
                        _md.run(_ctx)
                        menu_bundle = _ctx.exports.get("menus")
                        if menu_bundle:
                            lp = mc.DATA_DIR / "latest_digest.json"
                            try:
                                dig = json.loads(lp.read_text(encoding="utf-8")) if lp.is_file() else {}
                                dig["menus"] = menu_bundle
                                lp.write_text(json.dumps(dig, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                            except Exception:
                                pass
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "reset_triggered": True,
                        "regenerated_sync": bool(menu_bundle),
                        "job_id": job_id,
                        "menus": menu_bundle,
                    },
                )
                return

            if path == "/api/v1/skills":
                name = str(body.get("name") or "").strip()
                if not name:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "name mancante"})
                    return
                category = str(body.get("category") or "altro").strip()
                status = str(body.get("status") or "da_imparare").strip()
                if status not in {"da_imparare", "da_approfondire", "assimilata"}:
                    status = "da_imparare"
                sid = mc.stable_item_id("sk", name)
                now = mc.utc_now_iso()
                conn = mc.connect_db(cfg)
                try:
                    conn.execute(
                        """
                        INSERT INTO skills(id, name, category, status, source_ref, notes, next_step, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(name) DO UPDATE SET
                            category=excluded.category, status=excluded.status,
                            notes=excluded.notes, next_step=excluded.next_step, updated_at=excluded.updated_at
                        """,
                        (sid, name, category, status, str(body.get("source_ref") or ""), str(body.get("notes") or ""), str(body.get("next_step") or ""), now),
                    )
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED, {"ok": True, "id": sid, "name": name, "status": status})
                return

            if path == "/api/v1/projects/active":
                title = str(body.get("title") or "").strip()
                if not title:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "title mancante"})
                    return
                pid = mc.stable_item_id("ap", f"{title}:{mc.utc_now_iso()}")
                now = mc.utc_now_iso()
                status = str(body.get("status") or "attivo").strip().lower()
                if status not in {"attivo", "in_pausa", "chiuso"}:
                    status = "attivo"
                conn = mc.connect_db(cfg)
                try:
                    conn.execute(
                        """
                        INSERT INTO active_projects(
                            id, title, status, original_idea, current_progress,
                            open_issues, whats_missing, stack, source_ref, due_date, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            pid,
                            title,
                            status,
                            str(body.get("original_idea") or ""),
                            str(body.get("current_progress") or ""),
                            str(body.get("open_issues") or ""),
                            str(body.get("whats_missing") or ""),
                            str(body.get("stack") or ""),
                            str(body.get("source_ref") or ""),
                            str(body.get("due_date") or ""),
                            now,
                        ),
                    )
                    if status == "attivo":
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO projects(id, title, status, miccia_5min, summary, last_touched_at, created_at, updated_at)
                            VALUES (?, ?, 'attivo', ?, ?, ?, ?, ?)
                            """,
                            (pid, title, str(body.get("whats_missing") or ""), str(body.get("original_idea") or ""), now, now, now),
                        )
                    conn.commit()
                    created = dict(conn.execute("SELECT * FROM active_projects WHERE id=?", (pid,)).fetchone())
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED, {"ok": True, "project": created})
                return

            if path.startswith("/api/v1/projects/active/") and path.endswith("/pin_today"):
                pid = path.split("/")[-2]
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT id, title FROM active_projects WHERE id=?", (pid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                        return
                    mc.kv_set(conn, "menu_pinned_project_id", pid)
                    jid = mc.enqueue_job(conn, job_type="rigenera_menu", lane="urgent", profile="fast", payload={"pinned_project_id": pid})
                    conn.commit()
                    _maybe_spawn_urgent_worker(cfg)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "pinned_id": pid, "job_id": jid})
                return

            if path == "/api/v1/projects/promote":
                title = str(body.get("title") or "").strip()
                if not title:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "title mancante"})
                    return
                pause_id = str(body.get("pause_project_id") or "").strip()
                conn = mc.connect_db(cfg)
                try:
                    if pause_id:
                        conn.execute(
                            "UPDATE projects SET status='cimitero', close_reason='pausa per tetto 2 attivi', updated_at=? WHERE id=?",
                            (mc.utc_now_iso(), pause_id),
                        )
                    active = mc.get_active_projects(conn)
                    max_act = int(cfg.get("runtime", {}).get("max_active_projects", 2))
                    if len(active) >= max_act:
                        self._send_json(HTTPStatus.CONFLICT, {"error": "active_cap_reached", "active_projects": [{"id": p["id"], "title": p["title"]} for p in active]})
                        return
                    pid = mc.stable_item_id("prj", title)
                    now = mc.utc_now_iso()
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO projects(id, title, status, miccia_5min, summary, last_touched_at, created_at, updated_at)
                        VALUES (?, ?, 'attivo', ?, ?, ?, ?, ?)
                        """,
                        (pid, title, str(body.get("first_step_15min") or ""), str(body.get("why_interesting") or ""), now, now, now),
                    )
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED, {"ok": True, "id": pid, "title": title})
                return

            if path == "/api/v1/menu/time":
                slot = str(body.get("slot") or "piatto").strip()
                energy = str(body.get("energy") or "normale").strip()
                mins = max(1, min(int(body.get("minutes") or 15), 240))
                conn = mc.connect_db(cfg)
                try:
                    conn.execute(
                        "INSERT INTO menu_time_logs(menu_date, slot, energy, actual_minutes, created_at) VALUES (?, ?, ?, ?, ?)",
                        (mc.local_today_str(), slot, energy, mins, mc.utc_now_iso()),
                    )
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.CREATED, {"ok": True, "slot": slot, "actual_minutes": mins})
                return

            if path == "/api/v1/card/example":
                title = str(body.get("title") or "").strip()
                hook = str(body.get("hook") or "").strip()
                conn = mc.connect_db(cfg)
                try:
                    llm = morning_llm.LLMRunner(cfg, conn, dry_run=False)
                    out = llm.chat(
                        profile="fast",
                        system="Rispondi in italiano in esattamente 3 righe pratiche su come applicare questa idea su Python, Godot 2D o PC locale.",
                        prompt=f"Titolo: {title}\nContesto: {hook}",
                        task="card_practical_example",
                        max_tokens=180,
                    )
                    llm.close()
                finally:
                    conn.close()
                if not out:
                    low = f"{title} {hook}".lower()
                    if "duckdb" in low:
                        out = (
                            "1) Query diretta su state.db: `ATTACH 'data/state.db' AS m (TYPE SQLITE, READ_ONLY); SELECT type, COUNT(*) FROM m.seen_items GROUP BY 1;`.\n"
                            "2) Audit feed: analizza `data/latest_digest.json` con `read_json_auto` per vedere quali fonti generano più scelte.\n"
                            "3) Trend prestazioni: confronta i tempi medi di `llama_runs` prima e dopo gli update driver Arc."
                        )
                    elif "sqlite" in low:
                        out = (
                            "1) Sperimenta `bm25(notes_fts)` direttamente sulla tabella `notes_fts` di `data/state.db`.\n"
                            "2) Controlla `PRAGMA integrity_check;` e `PRAGMA wal_checkpoint(TRUNCATE);` prima dei backup.\n"
                            "3) Esponi una vista SQL dedicata per trovare in un colpo solo i pezzi riusabili del Cimitero."
                        )
                    elif "vulkan" in low or "arc" in low or "llama" in low:
                        out = (
                            "1) Esegui un prompt fisso su `Qwen4-35B-A3B` e confronta `prefill_tps`/`decode_tps` salvati in `llama_runs`.\n"
                            "2) Controlla `logs/llama.log` per verificare quanta VRAM (~9,3 GiB) resta libera con Godot aperto.\n"
                            "3) Valuta se la novità riguarda davvero Battlemage/Xe2 prima di aggiornare i driver."
                        )
                    else:
                        out = (
                            f"1) Leggi l'idea centrale di '{title[:50]}' e verifica se risolve un attrito reale che hai già oggi.\n"
                            f"2) Confrontala con il tuo stack attuale (Python stdlib, SQLite, Godot 2D, llama.exe) per evitare doppioni.\n"
                            f"3) Se vale la pena, salvala in Library/DaProvare/ con un obiettivo verificabile in 30–60 min."
                        )
                self._send_json(HTTPStatus.OK, {"ok": True, "example": out})
                return

            if path == "/api/v1/sync/test":
                ps = cfg.get("pc_sync") if isinstance(cfg.get("pc_sync"), dict) else {}
                raw_url = str(body.get("base_url") if "base_url" in body else (ps.get("base_url") or "")).strip().rstrip("/")
                if not raw_url:
                    self._send_json(HTTPStatus.OK, {"ok": False, "error": "Inserisci prima un indirizzo PC."})
                    return
                if not raw_url.lower().startswith(("http://", "https://")):
                    raw_url = f"http://{raw_url}"
                # Rimuovi eventuale :8765 su URL Tailscale *.ts.net
                try:
                    _p = urllib.parse.urlsplit(raw_url)
                    if _p.hostname and _p.hostname.endswith(".ts.net") and _p.port == 8765:
                        raw_url = urllib.parse.urlunsplit((_p.scheme, _p.hostname, _p.path.rstrip("/"), "", ""))
                except Exception:
                    pass
                tok_in = str(body.get("token") or "").strip()
                tok = tok_in or str(ps.get("token") or (cfg.get("sync") or {}).get("token") or "").strip()
                hdrs = {"User-Agent": "AppHub/1.0"}
                if tok:
                    hdrs["Authorization"] = f"Bearer {tok}"
                test_url = f"{raw_url}/api/v1/health?_t={int(time.time() * 1000)}"
                t0 = time.monotonic()
                try:
                    req = urllib.request.Request(test_url, headers=hdrs, method="GET")
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        latency_ms = int((time.monotonic() - t0) * 1000)
                        data = json.loads(resp.read().decode("utf-8", errors="replace"))
                        rem_ver = str((data or {}).get("display_label") or (data or {}).get("version") or "online")
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "latency_ms": latency_ms,
                                "remote_version": str((data or {}).get("version") or ""),
                                "display_label": rem_ver,
                                "url": raw_url,
                                "error": "",
                            },
                        )
                except urllib.error.HTTPError as exc:
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    err_body = ""
                    try:
                        err_body = exc.read().decode("utf-8", errors="replace").strip()[:200]
                    except Exception:
                        pass
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": False,
                            "latency_ms": latency_ms,
                            "status_code": exc.code,
                            "url": raw_url,
                            "error": f"HTTP {exc.code}" + (f": {err_body}" if err_body else ""),
                        },
                    )
                except Exception as exc:
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": False,
                            "latency_ms": latency_ms,
                            "url": raw_url,
                            "error": f"{type(exc).__name__}: {exc}",
                        },
                    )
                return

            if path == "/api/v1/sync":
                events = body.get("events") or []
                if not isinstance(events, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "events deve essere una lista"})
                    return
                applied = 0
                skipped_dup = 0
                conn = mc.connect_db(cfg)
                try:
                    for ev in events:
                        eid = str(ev.get("client_event_id") or "").strip()
                        kind = str(ev.get("kind") or "").strip()
                        payload = ev.get("payload") or {}
                        if not eid or not kind:
                            continue
                        if not _record_sync_event(conn, eid, kind):
                            skipped_dup += 1
                            continue
                        if kind == "vote":
                            try:
                                _apply_vote_extended(cfg, conn, payload, source="sync")
                            except (KeyError, ValueError):
                                pass
                        elif kind == "capture":
                            mc.insert_raw_capture(
                                conn,
                                raw_text=str(payload.get("raw_text") or payload.get("content") or ""),
                                kind=str(payload.get("kind") or "text"),
                                lane="morning",
                                profile="fast",
                                url=str(payload.get("url") or ""),
                                is_breadcrumb=bool(payload.get("is_breadcrumb")),
                                phone_pre_processed=bool(payload.get("phone_pre_processed")),
                                draft_fragments=payload.get("draft_fragments"),
                                draft_tone=str(payload.get("draft_tone") or ""),
                                devil_advocate_qa=payload.get("devil_advocate_qa"),
                                quick_discard_reason=str(payload.get("quick_discard_reason") or ""),
                            )
                        elif kind == "chiacchiera_correct":
                            cid = str(payload.get("id") or "").strip()
                            if cid:
                                if payload.get("discard"):
                                    conn.execute(
                                        "UPDATE chiacchiere SET is_discarded=1, is_verified=1, updated_at=? WHERE id=?",
                                        (mc.utc_now_iso(), cid),
                                    )
                                else:
                                    b = str(payload.get("bucket") or "")
                                    conn.execute(
                                        "UPDATE chiacchiere SET corrected_bucket=?, bucket=?, is_verified=1, updated_at=? WHERE id=?",
                                        (b, b, mc.utc_now_iso(), cid),
                                    )
                        applied += 1
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "applied": applied, "skipped_duplicates": skipped_dup})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def do_PATCH(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path.startswith("/api/p/"):
                if not self._require_auth(mutating=True):
                    return
                rest = parsed.path[len("/api/p/"):]
                pid, _, sub = rest.partition("/")
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                status, payload = state.plugins.dispatch_api(pid, "PATCH", "/" + sub, qs, body, state.reload_cfg())
                self._send_json(status, payload)
                return

            if parsed.path == "/api/v1/profile":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                pf = mc.DATA_DIR / "profile.json"
                pf.parent.mkdir(parents=True, exist_ok=True)
                cur = {"onboarding_completed": False, "app_name": "Personal Hub", "display_name": "", "locale": "it", "currency": "EUR", "timezone": "auto", "demo_loaded": False}
                if pf.is_file():
                    try:
                        cur.update(json.loads(pf.read_text(encoding="utf-8")))
                    except Exception:
                        pass
                for k in ("onboarding_completed", "app_name", "display_name", "locale", "currency", "timezone", "location_name", "lat", "lon", "climate_zone", "pricing_area", "pricing_cap", "rss_preset", "active_preset", "demo_loaded"):
                    if k in body:
                        cur[k] = body[k]
                tmp = pf.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(pf)
                self._send_json(HTTPStatus.OK, {"ok": True, "profile": cur})
                return

            if parsed.path == "/api/v1/catalog/settings":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                cfg = state.reload_cfg()
                ccfg = catalog_lifecycle.get_catalog_config(cfg)
                if "enabled" in body:
                    ccfg["enabled"] = bool(body["enabled"])
                if body.get("frequency") in ("daily", "weekly"):
                    ccfg["frequency"] = body["frequency"]
                if "max_new_per_domain" in body:
                    try:
                        ccfg["max_new_per_domain"] = max(1, min(30, int(body["max_new_per_domain"])))
                    except Exception:
                        pass
                if "stale_auto_prune_days" in body:
                    try:
                        ccfg["stale_auto_prune_days"] = max(7, min(365, int(body["stale_auto_prune_days"])))
                    except Exception:
                        pass
                if "auto_translate_synopses" in body:
                    ccfg["auto_translate_synopses"] = bool(body["auto_translate_synopses"])
                if isinstance(body.get("domains"), dict):
                    for dom in catalog_lifecycle.CATALOG_DOMAINS:
                        if isinstance(body["domains"].get(dom), dict):
                            dd = body["domains"][dom]
                            if "enabled" in dd:
                                ccfg["domains"][dom]["enabled"] = bool(dd["enabled"])
                            if dd.get("frequency") in ("daily", "weekly"):
                                ccfg["domains"][dom]["frequency"] = dd["frequency"]
                cfg["catalog_refresh"] = ccfg
                cfg_path = state.config_path
                bak = cfg_path.with_suffix(".json.bak")
                if cfg_path.exists():
                    bak.write_bytes(cfg_path.read_bytes())
                tmp = cfg_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(cfg_path)
                self._send_json(HTTPStatus.OK, {"ok": True, "settings": ccfg})
                return

            if parsed.path == "/api/v1/news/settings":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                cfg = state.reload_cfg()
                nb = dict(cfg.get("news_budget") or {})
                if "full_per_source" in body:
                    nb["full_per_source"] = max(0, min(30, int(body["full_per_source"])))
                if "brief_per_source" in body:
                    nb["brief_per_source"] = max(0, min(50, int(body["brief_per_source"])))
                if "max_llm_summaries_per_day" in body:
                    nb["max_llm_summaries_per_day"] = max(0, min(200, int(body["max_llm_summaries_per_day"])))
                cfg["news_budget"] = nb
                mc.save_config_with_backup(cfg, state.config_path)
                state.cfg = mc.load_config(state.config_path)
                self._send_json(HTTPStatus.OK, {"ok": True, "full_per_source": nb.get("full_per_source", 10), "brief_per_source": nb.get("brief_per_source", 15)})
                return

            if parsed.path == "/api/v1/appearance":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                ap_file = mc.DATA_DIR / "appearance.json"
                ap_file.parent.mkdir(parents=True, exist_ok=True)
                cur: dict[str, Any] = {
                    "style": "modular",
                    "theme": "dark",
                    "accent": "swiss_red",
                    "custom_hex": "#D52B1E",
                    "font_family": "sans",
                    "density": "compact",
                    "ai_tone": "asciutto",
                    "compute_mode": "best",
                    "home_grid_plugins": [
                        "meteo_outfit",
                        "cucina_dispensa",
                        "palestra",
                        "armadio",
                        "calendario_agenda",
                        "spese_budget",
                        "film_serie",
                    ],
                    "home_blocks": [
                        {"id": "hero_focus", "visible": True, "size": "L"},
                        {"id": "meteo", "visible": True, "size": "S"},
                        {"id": "menu_next", "visible": True, "size": "M"},
                        {"id": "quick_bucket", "visible": True, "size": "S"},
                        {"id": "news_digest", "visible": True, "size": "M"},
                        {"id": "deadlines", "visible": True, "size": "S"},
                        {"id": "trial_packs", "visible": True, "size": "M"},
                    ],
                    "bottom_nav_order": ["oggi", "news", "menu", "hub"],
                }
                if ap_file.is_file():
                    try:
                        old = json.loads(ap_file.read_text(encoding="utf-8"))
                        if isinstance(old, dict):
                            cur.update({k: v for k, v in old.items() if k in cur})
                    except Exception:
                        pass
                if body.get("style") in ("modular", "swiss", "graphite", "paper", "bento"):
                    cur["style"] = body["style"]
                if body.get("theme") in ("dark", "light", "auto"):
                    cur["theme"] = body["theme"]
                if body.get("accent") in ("swiss_red", "signal_blue", "forest_green", "indigo", "terracotta", "mono", "custom"):
                    cur["accent"] = body["accent"]
                if body.get("font_family") in ("sans", "serif", "mono"):
                    cur["font_family"] = body["font_family"]
                if body.get("density") in ("compact", "balanced", "airy"):
                    cur["density"] = body["density"]
                if body.get("ai_tone") in ("asciutto", "calmo", "coaching", "ironico"):
                    cur["ai_tone"] = body["ai_tone"]
                if body.get("compute_mode") in ("algo_only", "llm_only", "best", "both"):
                    cur["compute_mode"] = body["compute_mode"]
                if isinstance(body.get("home_grid_plugins"), list):
                    cleaned = [str(x).strip() for x in body["home_grid_plugins"] if str(x).strip()]
                    if cleaned:
                        cur["home_grid_plugins"] = cleaned[:7]
                if isinstance(body.get("home_blocks"), list):
                    cur["home_blocks"] = body["home_blocks"]
                if isinstance(body.get("bottom_nav_order"), list):
                    cur["bottom_nav_order"] = [str(x) for x in body["bottom_nav_order"]]
                ch = str(body.get("custom_hex") or "").strip()
                if re.fullmatch(r"#[0-9a-fA-F]{6}", ch):
                    cur["custom_hex"] = ch.upper()
                if isinstance(body.get("global_theme_pack"), str) and body["global_theme_pack"].strip():
                    cur["global_theme_pack"] = body["global_theme_pack"].strip().lower()
                if isinstance(body.get("plugin_themes"), dict):
                    cur["plugin_themes"] = {
                        str(k).strip().lower(): str(v).strip().lower()
                        for k, v in body["plugin_themes"].items()
                        if str(k).strip() and str(v).strip()
                    }
                if isinstance(body.get("day_night_themes"), dict):
                    dn_in = body["day_night_themes"]
                    cur["day_night_themes"] = {
                        "enabled": bool(dn_in.get("enabled", False)),
                        "day_theme": str(dn_in.get("day_theme") or "carta_calda").strip().lower(),
                        "night_theme": str(dn_in.get("night_theme") or "m3_expressive").strip().lower(),
                        "day_start": str(dn_in.get("day_start") or "07:00").strip(),
                        "night_start": str(dn_in.get("night_start") or "19:00").strip(),
                    }
                tmp = ap_file.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(ap_file)
                self._send_json(HTTPStatus.OK, cur)
                return

            if parsed.path == "/api/v1/rules":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                res = rules_engine.toggle_rule(str(body.get("id") or ""), bool(body.get("enabled", True)))
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            if parsed.path == "/api/v1/compute-policy":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                import shutil as _sh
                if state.config_path.is_file():
                    _sh.copy2(state.config_path, state.config_path.with_suffix(".json.bak"))
                cur_cfg = state.reload_cfg()
                cp = dict(algo_engine.get_compute_policy(cur_cfg))
                if body.get("default_mode") in algo_engine.VALID_COMPUTE_MODES:
                    cp["default_mode"] = str(body["default_mode"])
                if isinstance(body.get("tasks"), dict):
                    for k, v in body["tasks"].items():
                        if k in cp["tasks"] and v in algo_engine.VALID_COMPUTE_MODES:
                            cp["tasks"][k] = str(v)
                cur_cfg["compute_policy"] = cp
                if isinstance(body.get("news_budget"), dict):
                    nb = dict(cur_cfg.get("news_budget") or {})
                    if "max_llm_summaries_per_day" in body["news_budget"]:
                        nb["max_llm_summaries_per_day"] = max(0, min(50, int(body["news_budget"]["max_llm_summaries_per_day"])))
                    if "enable_clustering" in body["news_budget"]:
                        nb["enable_clustering"] = bool(body["news_budget"]["enable_clustering"])
                    cur_cfg["news_budget"] = nb
                tmp = state.config_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cur_cfg, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(state.config_path)
                self._send_json(HTTPStatus.OK, {"ok": True, "compute_policy": cp, "news_budget": cur_cfg.get("news_budget") or {}})
                return

            m_pk_patch = re.match(r"^/api/v1/packs/([^/]+)$", parsed.path)
            if m_pk_patch:
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                conn = mc.connect_db(state.reload_cfg())
                try:
                    res = pack_engine.set_pack_status(conn, m_pk_patch.group(1), str(body.get("status") or ""), str(body.get("polling_tier") or ""))
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            if parsed.path == "/api/v1/gps/config":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                cfg = state.reload_cfg()
                prefs = mc.load_preferences(cfg)
                if "gps_goal" in body and str(body["gps_goal"]).strip().lower() in gps_router.VALID_GOALS:
                    prefs["gps_goal"] = str(body["gps_goal"]).strip().lower()
                if "gps_override" in body and str(body["gps_override"]).strip().lower() in gps_router.VALID_OVERRIDES:
                    prefs["gps_override"] = str(body["gps_override"]).strip().lower()
                mc.save_preferences(cfg, prefs)
                plan = gps_router.resolve_gps_plan(goal=prefs.get("gps_goal"), override=prefs.get("gps_override"), cfg=cfg, probe=False)
                gps_router.record_gps_event(plan["goal"], plan["primary_engine"], outcome="config", note=plan["pill_label"])
                self._send_json(HTTPStatus.OK, {"ok": True, **plan})
                return

            if parsed.path == "/api/v1/sync/config":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                cfg = state.reload_cfg()
                ps = dict(cfg.get("pc_sync") or {}) if isinstance(cfg.get("pc_sync"), dict) else {}
                if "base_url" in body:
                    u = str(body.get("base_url") or "").strip().rstrip("/")
                    if u and not u.lower().startswith(("http://", "https://")):
                        u = f"http://{u}"
                    ps["base_url"] = u
                if "enabled" in body:
                    ps["enabled"] = bool(body["enabled"])
                else:
                    ps["enabled"] = bool(ps.get("base_url"))
                if body.get("clear_token"):
                    ps.pop("token", None)
                elif "token" in body and str(body.get("token") or "").strip():
                    ps["token"] = str(body["token"]).strip()
                cfg["pc_sync"] = ps
                cfg_path = state.config_path
                if cfg_path.exists():
                    import shutil as _sh
                    _sh.copyfile(cfg_path, cfg_path.with_suffix(".json.bak"))
                tmp = cfg_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(cfg_path)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "base_url": str(ps.get("base_url") or ""),
                        "has_token": bool(str(ps.get("token") or "").strip()),
                        "enabled": bool(ps.get("enabled", False)),
                    },
                )
                return

            if parsed.path.startswith("/api/v1/themes/"):
                if not self._require_auth(mutating=True):
                    return
                tid = parsed.path.split("/")[-1].strip().lower()
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                try:
                    updated = theme_manager.update_theme(mc.DATA_DIR, tid, body if isinstance(body, dict) else {})
                    self._send_json(HTTPStatus.OK, {"ok": True, "theme": updated})
                except ValueError as ve:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(ve)})
                return

            if parsed.path == "/api/v1/updates/config":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                try:
                    res = version_manager.patch_updates_config(
                        mc.BASE_DIR,
                        mc.DATA_DIR,
                        repo_slug=body.get("repo_slug") if "repo_slug" in body else None,
                        token=body.get("token") if "token" in body else None,
                        clear_token=bool(body.get("clear_token", False)),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if parsed.path == "/api/v1/updates/channel":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                try:
                    ch = version_manager.set_channel_preference(mc.DATA_DIR, str(body.get("channel") or "stable"))
                    self._send_json(HTTPStatus.OK, {"ok": True, "update_channel_preference": ch})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if parsed.path == "/api/v1/news/upgrade-schedule":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                cfg = state.reload_cfg()
                cur = dict(cfg.get("news_upgrade_schedule") or {})
                if "enabled" in body:
                    cur["enabled"] = bool(body["enabled"])
                if "time" in body:
                    t_val = str(body["time"] or "08:30").strip()
                    if re.match(r"^\d{2}:\d{2}$", t_val):
                        cur["time"] = t_val
                if "limit" in body:
                    lv = body["limit"]
                    if str(lv).strip().lower() in ("all", "0", ""):
                        cur["limit"] = "all"
                    else:
                        try:
                            n = int(lv)
                            cur["limit"] = n if n > 0 else "all"
                        except (TypeError, ValueError):
                            cur["limit"] = "all"
                if "target_engine" in body and str(body["target_engine"]) in ai_provider.VALID_LLM_TARGETS:
                    cur["target_engine"] = str(body["target_engine"])
                if "skip_next_date" in body:
                    sv = body["skip_next_date"]
                    if sv is None or str(sv).strip() == "":
                        cur["skip_next_date"] = None
                    elif re.match(r"^\d{4}-\d{2}-\d{2}$", str(sv).strip()):
                        cur["skip_next_date"] = str(sv).strip()
                cfg["news_upgrade_schedule"] = cur
                cfg_path = state.config_path
                if cfg_path.exists():
                    import shutil as _sh
                    _sh.copyfile(cfg_path, cfg_path.with_suffix(".json.bak"))
                tmp = cfg_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(cfg_path)
                self._send_json(HTTPStatus.OK, {"ok": True, **cur})
                return

            if parsed.path == "/api/v1/ai/profiles":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                updated = ai_provider.patch_ai_profiles(state.config_path, body if isinstance(body, dict) else {})
                self._send_json(HTTPStatus.OK, ai_provider.resolve_ai_profiles(updated, mc.DATA_DIR))
                return

            if parsed.path == "/api/v1/ai/config":
                if not self._require_auth(mutating=True):
                    return
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                cfg = state.reload_cfg()
                ai_block = dict(cfg.get("ai") or {})
                if "mode" in body and body["mode"] in ai_provider.VALID_MODES:
                    ai_block["mode"] = str(body["mode"])
                if "provider" in body and body["provider"] in ai_provider.VALID_PROVIDERS:
                    ai_block["provider"] = str(body["provider"])
                if "base_url" in body:
                    ai_block["base_url"] = str(body["base_url"] or "").strip().rstrip("/")
                if "port" in body:
                    ai_block["port"] = str(body["port"] or "").strip()
                if "model" in body:
                    ai_block["model"] = str(body["model"] or "").strip()
                if "executable" in body:
                    ai_block["executable"] = str(body["executable"] or "").strip()
                if isinstance(body.get("pc_local"), dict):
                    pc_in = body["pc_local"]
                    pc_cur = dict(ai_block.get("pc_local") or {})
                    if "enabled" in pc_in:
                        pc_cur["enabled"] = bool(pc_in["enabled"])
                    if "provider" in pc_in and pc_in["provider"] in ai_provider.VALID_PROVIDERS:
                        pc_cur["provider"] = str(pc_in["provider"])
                    if "base_url" in pc_in:
                        pc_cur["base_url"] = str(pc_in["base_url"] or "").strip().rstrip("/")
                    if "port" in pc_in:
                        pc_cur["port"] = str(pc_in["port"] or "").strip()
                    if "model" in pc_in:
                        pc_cur["model"] = str(pc_in["model"] or "").strip()
                    ai_block["pc_local"] = pc_cur
                if isinstance(body.get("android_phone"), dict):
                    ap_in = body["android_phone"]
                    ap_cur = dict(ai_block.get("android_phone") or {})
                    if "enabled" in ap_in:
                        ap_cur["enabled"] = bool(ap_in["enabled"])
                    if "provider" in ap_in and ap_in["provider"] in ai_provider.VALID_PROVIDERS:
                        ap_cur["provider"] = str(ap_in["provider"])
                    if "base_url" in ap_in:
                        ap_cur["base_url"] = str(ap_in["base_url"] or "").strip().rstrip("/")
                    if "port" in ap_in:
                        ap_cur["port"] = str(ap_in["port"] or "").strip()
                    if "model" in ap_in:
                        ap_cur["model"] = str(ap_in["model"] or "").strip()
                    ai_block["android_phone"] = ap_cur
                if "whisper_enabled" in body:
                    we = body["whisper_enabled"]
                    ai_block["whisper_enabled"] = we if we in ("auto", True, False) else "auto"
                if "preferred_llm_target" in body:
                    pt = str(body["preferred_llm_target"] or "auto").strip().lower()
                    if pt in ai_provider.VALID_LLM_TARGETS:
                        ai_block["preferred_llm_target"] = pt
                if "auto_upgrade_algo" in body:
                    ai_block["auto_upgrade_algo"] = bool(body["auto_upgrade_algo"])
                if "api_key" in body and body["api_key"] is not None:
                    ai_provider.set_api_key(mc.DATA_DIR, str(body["api_key"]))
                cfg["ai"] = ai_block
                cfg_path = state.config_path
                bak = cfg_path.with_suffix(".json.bak")
                if cfg_path.exists():
                    bak.write_bytes(cfg_path.read_bytes())
                tmp = cfg_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp.replace(cfg_path)
                self._send_json(HTTPStatus.OK, {"ok": True, "ai": ai_provider.resolve_ai_config(cfg, mc.DATA_DIR)})
                return

            if parsed.path.startswith("/api/v1/plugins/"):
                if not self._require_auth(mutating=True):
                    return
                pid = parsed.path.split("/")[-1]
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                updated = state.plugins.set_plugin_state(
                    pid,
                    season_status=body.get("season_status"),
                    enabled=body.get("enabled"),
                )
                if not updated:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "plugin_not_found"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "plugin": updated})
                return

            if parsed.path == "/api/v1/menu/progress":
                if not self._require_auth(mutating=True):
                    return
                cfg = state.reload_cfg()
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                mdate = str(body.get("date") or mc.local_today_str())
                checks = body.get("checks")
                if not isinstance(checks, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "checks deve essere un oggetto"})
                    return
                conn = mc.connect_db(cfg)
                try:
                    existing = conn.execute("SELECT checks_json FROM menu_progress WHERE menu_date=?", (mdate,)).fetchone()
                    merged = json.loads(existing["checks_json"]) if existing else {}
                    merged.update(checks)
                    conn.execute(
                        """
                        INSERT INTO menu_progress(menu_date, checks_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(menu_date) DO UPDATE SET checks_json=excluded.checks_json, updated_at=excluded.updated_at
                        """,
                        (mdate, json.dumps(merged, ensure_ascii=False), mc.utc_now_iso()),
                    )
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "date": mdate, "checks": merged})
                return

            m_del_vq = re.match(r"^/api/v1/vision/queue/(\d+)$", parsed.path)
            if m_del_vq:
                if not self._require_auth(mutating=True):
                    return
                item_id = int(m_del_vq.group(1))
                conn = mc.connect_db(state.reload_cfg())
                try:
                    vision_learning.ensure_tables(conn)
                    row = conn.execute("SELECT temp_image_path FROM vision_queue WHERE id=?", (item_id,)).fetchone()
                    if row:
                        vision_learning._unlink_safe(row["temp_image_path"])
                    cur = conn.execute("DELETE FROM vision_queue WHERE id=?", (item_id,))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            m_del_vc = re.match(r"^/api/v1/vision/corrections/(\d+)$", parsed.path)
            if m_del_vc:
                if not self._require_auth(mutating=True):
                    return
                cid = int(m_del_vc.group(1))
                conn = mc.connect_db(state.reload_cfg())
                try:
                    vision_learning.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM vision_corrections WHERE id=?", (cid,))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            m_del_pk = re.match(r"^/api/v1/packs/([^/]+)$", parsed.path)
            if m_del_pk:
                if not self._require_auth(mutating=True):
                    return
                rt = (qs.get("reason_tag") or [""])[0].strip()
                conn = mc.connect_db(state.reload_cfg())
                try:
                    res = pack_engine.uninstall_pack(conn, m_del_pk.group(1), reason_tag=rt)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            m_del_dm = re.match(r"^/api/v1/discard-memory/(\d+)$", parsed.path)
            if m_del_dm:
                if not self._require_auth(mutating=True):
                    return
                conn = mc.connect_db(state.reload_cfg())
                try:
                    pack_engine.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM discard_memory WHERE id=?", (int(m_del_dm.group(1)),))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            m_del_sf = re.match(r"^/api/v1/social/follows/(\d+)$", parsed.path)
            if m_del_sf:
                if not self._require_auth(mutating=True):
                    return
                conn = mc.connect_db(state.reload_cfg())
                try:
                    social_shares.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM social_follows WHERE id=?", (int(m_del_sf.group(1)),))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            if parsed.path.startswith("/api/v1/projects/active/"):
                if not self._require_auth(mutating=True):
                    return
                pid = parsed.path.split("/")[-1]
                cfg = state.reload_cfg()
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM active_projects WHERE id=?", (pid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                        return
                    now = mc.utc_now_iso()
                    fields = {}
                    for col in ("title", "status", "original_idea", "current_progress", "open_issues", "whats_missing", "stack", "source_ref", "due_date"):
                        fields[col] = str(body[col]) if col in body else row[col]
                    conn.execute(
                        """
                        UPDATE active_projects
                        SET title=?, status=?, original_idea=?, current_progress=?,
                            open_issues=?, whats_missing=?, stack=?, source_ref=?, due_date=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            fields["title"], fields["status"], fields["original_idea"],
                            fields["current_progress"], fields["open_issues"],
                            fields["whats_missing"], fields["stack"], fields["source_ref"], fields["due_date"], now, pid,
                        ),
                    )
                    conn.commit()
                    updated = dict(conn.execute("SELECT * FROM active_projects WHERE id=?", (pid,)).fetchone())
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "project": updated})
                return

            if parsed.path.startswith("/api/v1/skills/"):
                if not self._require_auth(mutating=True):
                    return
                sid = parsed.path.split("/")[-1]
                cfg = state.reload_cfg()
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM skills WHERE id=?", (sid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "skill_not_found"})
                        return
                    new_status = str(body.get("status") or row["status"])
                    new_next = str(body.get("next_step") if "next_step" in body else row["next_step"])
                    new_notes = str(body.get("notes") if "notes" in body else row["notes"])
                    conn.execute(
                        "UPDATE skills SET status=?, next_step=?, notes=?, updated_at=? WHERE id=?",
                        (new_status, new_next, new_notes, mc.utc_now_iso(), sid),
                    )
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "id": sid, "status": new_status})
                return

            if parsed.path.startswith("/api/v1/plugins/custom/"):
                if not self._require_auth(mutating=True):
                    return
                pid = parsed.path.split("/")[-1]
                del_db = (qs.get("delete_db") or ["false"])[0].lower() == "true"
                st, payload = plugin_installer.remove_custom_plugin(pid, delete_db=del_db)
                self._send_json(st, payload)
                return

            if parsed.path.startswith("/api/v1/memory/"):
                if not self._require_auth(mutating=True):
                    return
                mid = parsed.path.split("/")[-1]
                cfg = state.reload_cfg()
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    row = conn.execute("SELECT * FROM user_memory_insights WHERE id=?", (mid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "insight_not_found"})
                        return
                    new_txt = str(body["insight_text"]).strip() if "insight_text" in body else row["insight_text"]
                    new_act = int(bool(body["active"])) if "active" in body else int(row["active"])
                    new_cat = str(body["category"]).strip() if "category" in body else row["category"]
                    conn.execute(
                        "UPDATE user_memory_insights SET insight_text=?, active=?, category=?, updated_at=? WHERE id=?",
                        (new_txt, new_act, new_cat, mc.utc_now_iso(), mid),
                    )
                    conn.commit()
                    updated = conn.execute("SELECT * FROM user_memory_insights WHERE id=?", (mid,)).fetchone()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "insight": dict(updated)})
                return

            if parsed.path != "/api/v1/preferences":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            if not self._require_auth(mutating=True):
                return
            cfg = state.reload_cfg()
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            prefs = mc.load_preferences(cfg)
            for k in ("min_score", "boost_topics", "mute_topics", "disabled_feeds", "force_audit", "module_overrides", "ui_mode", "debug_mode", "haptics_enabled"):
                if k in body:
                    if k == "ui_mode":
                        prefs[k] = "expert" if str(body[k]).lower() == "expert" else "basic"
                    elif k in ("debug_mode", "haptics_enabled"):
                        prefs[k] = bool(body[k])
                    else:
                        prefs[k] = body[k]
            mc.save_preferences(cfg, prefs)
            self._send_json(HTTPStatus.OK, prefs)

        def do_PUT(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path.startswith("/api/p/"):
                if not self._require_auth(mutating=True):
                    return
                rest = parsed.path[len("/api/p/"):]
                pid, _, sub = rest.partition("/")
                try:
                    body = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                status, payload = state.plugins.dispatch_api(pid, "PUT", "/" + sub, qs, body, state.reload_cfg())
                self._send_json(status, payload)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path.startswith("/api/v1/themes/"):
                if not self._require_auth(mutating=True):
                    return
                tid = parsed.path.split("/")[-1].strip().lower()
                try:
                    removed = theme_manager.delete_theme(mc.DATA_DIR, tid)
                    if not removed:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Tema non trovato."})
                        return
                    ap_file = mc.DATA_DIR / "appearance.json"
                    if ap_file.is_file():
                        ap_obj = json.loads(ap_file.read_text(encoding="utf-8"))
                        changed = False
                        if ap_obj.get("global_theme_pack") == tid:
                            ap_obj["global_theme_pack"] = "originale"
                            changed = True
                        pt = ap_obj.get("plugin_themes")
                        if isinstance(pt, dict):
                            for k in [k for k, v in pt.items() if v == tid]:
                                del pt[k]
                                changed = True
                        if changed:
                            tmp = ap_file.with_suffix(".json.tmp")
                            tmp.write_text(json.dumps(ap_obj, indent=2, ensure_ascii=False), encoding="utf-8")
                            tmp.replace(ap_file)
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": tid})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            if parsed.path.startswith("/api/p/"):
                if not self._require_auth(mutating=True):
                    return
                rest = parsed.path[len("/api/p/"):]
                pid, _, sub = rest.partition("/")
                status, payload = state.plugins.dispatch_api(pid, "DELETE", "/" + sub, qs, {}, state.reload_cfg())
                self._send_json(status, payload)
                return
            m_del_vq = re.match(r"^/api/v1/vision/queue/(\d+)$", parsed.path)
            if m_del_vq:
                if not self._require_auth(mutating=True):
                    return
                item_id = int(m_del_vq.group(1))
                conn = mc.connect_db(state.reload_cfg())
                try:
                    vision_learning.ensure_tables(conn)
                    row = conn.execute("SELECT temp_image_path FROM vision_queue WHERE id=?", (item_id,)).fetchone()
                    if row:
                        vision_learning._unlink_safe(row["temp_image_path"])
                    cur = conn.execute("DELETE FROM vision_queue WHERE id=?", (item_id,))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            m_del_vc = re.match(r"^/api/v1/vision/corrections/(\d+)$", parsed.path)
            if m_del_vc:
                if not self._require_auth(mutating=True):
                    return
                cid = int(m_del_vc.group(1))
                conn = mc.connect_db(state.reload_cfg())
                try:
                    vision_learning.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM vision_corrections WHERE id=?", (cid,))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            m_del_pk = re.match(r"^/api/v1/packs/([^/]+)$", parsed.path)
            if m_del_pk:
                if not self._require_auth(mutating=True):
                    return
                rt = (qs.get("reason_tag") or [""])[0].strip()
                conn = mc.connect_db(state.reload_cfg())
                try:
                    res = pack_engine.uninstall_pack(conn, m_del_pk.group(1), reason_tag=rt)
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                return

            m_del_dm = re.match(r"^/api/v1/discard-memory/(\d+)$", parsed.path)
            if m_del_dm:
                if not self._require_auth(mutating=True):
                    return
                conn = mc.connect_db(state.reload_cfg())
                try:
                    pack_engine.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM discard_memory WHERE id=?", (int(m_del_dm.group(1)),))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            m_del_sf = re.match(r"^/api/v1/social/follows/(\d+)$", parsed.path)
            if m_del_sf:
                if not self._require_auth(mutating=True):
                    return
                conn = mc.connect_db(state.reload_cfg())
                try:
                    social_shares.ensure_tables(conn)
                    cur = conn.execute("DELETE FROM social_follows WHERE id=?", (int(m_del_sf.group(1)),))
                    conn.commit()
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": cur.rowcount})
                finally:
                    conn.close()
                return

            if parsed.path.startswith("/api/v1/projects/active/"):
                if not self._require_auth(mutating=True):
                    return
                pid = parsed.path.split("/")[-1]
                archive_to = (qs.get("archive_to") or [""])[0].strip().lower()
                cfg = state.reload_cfg()
                conn = mc.connect_db(cfg)
                try:
                    row = conn.execute("SELECT * FROM active_projects WHERE id=?", (pid,)).fetchone()
                    if not row:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                        return
                    now = mc.utc_now_iso()
                    if archive_to in {"trofeo", "cimitero"}:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO projects(id, title, status, summary, close_reason, reusable_parts, last_touched_at, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (pid, row["title"], archive_to, row["original_idea"], f"archiviato in {archive_to}", row["current_progress"], now, now, now),
                        )
                        conn.execute("UPDATE active_projects SET status='chiuso', updated_at=? WHERE id=?", (now, pid))
                    else:
                        conn.execute("DELETE FROM active_projects WHERE id=?", (pid,))
                    if mc.kv_get(conn, "menu_pinned_project_id", "") == pid:
                        mc.kv_set(conn, "menu_pinned_project_id", "")
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": True, "id": pid, "archived_to": archive_to or "deleted"})
                return

            if parsed.path.startswith("/api/v1/plugins/custom/"):
                if not self._require_auth(mutating=True):
                    return
                pid = parsed.path.split("/")[-1]
                del_db = (qs.get("delete_db") or ["false"])[0].lower() == "true"
                st, payload = plugin_installer.remove_custom_plugin(pid, delete_db=del_db)
                self._send_json(st, payload)
                return

            if parsed.path.startswith("/api/v1/memory/"):
                if not self._require_auth(mutating=True):
                    return
                mid = parsed.path.split("/")[-1]
                cfg = state.reload_cfg()
                conn = mc.connect_db(cfg)
                try:
                    mc.migrate_db(conn)
                    cur = conn.execute("DELETE FROM user_memory_insights WHERE id=?", (mid,))
                    conn.commit()
                finally:
                    conn.close()
                self._send_json(HTTPStatus.OK, {"ok": cur.rowcount > 0, "deleted": mid})
                return

            if not parsed.path.startswith("/api/v1/skills/"):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            if not self._require_auth(mutating=True):
                return
            sid = parsed.path.split("/")[-1]
            cfg = state.reload_cfg()
            conn = mc.connect_db(cfg)
            try:
                conn.execute("DELETE FROM skills WHERE id=?", (sid,))
                conn.commit()
            finally:
                conn.close()
            self._send_json(HTTPStatus.OK, {"ok": True, "deleted": sid})

    return MorningHandler


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="MorningAI v2 — Server API-first + PWA")
    p.add_argument("--data-dir", default=os.environ.get("HUB_DATA_DIR") or None, help="Directory isolata per DB, Library, log e backup")
    p.add_argument("--config", default=None, help="Percorso config.json")
    p.add_argument("--host", default=None, help="Override bind_host")
    p.add_argument("--port", type=int, default=None, help="Override app_port")
    return p.parse_args()


def _setup_headless_stdio(cfg: dict[str, Any]) -> None:
    """Quando avviato con pythonw.exe (senza console), redirige stdout/stderr su logs/app.log."""
    log_dir = mc.resolve_path(cfg["paths"]["logs_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "app.log"
    if sys.stdout is None:
        sys.stdout = log_path.open("a", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = log_path.open("a", encoding="utf-8", buffering=1)


def _start_udp_discovery_responder(state: AppState, http_port: int, udp_port: int = 8766) -> None:
    """Responder UDP LAN solo su PC Windows (0.0.0.0:8766). Mai avviato su Android/Termux."""
    if ai_provider.get_runtime_role() != "pc_host":
        return

    def _loop() -> None:
        import socket

        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", int(udp_port)))
        except OSError:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
            return

        while True:
            try:
                raw, addr = sock.recvfrom(1024)
                if raw.strip() != b"APPHUB_DISCOVER":
                    continue
                cur_v = version_manager.read_current_version(mc.BASE_DIR, mc.DATA_DIR)
                aic = ai_provider.resolve_ai_config(state.cfg, mc.DATA_DIR)
                ai_ready = bool((aic.get("pc_local") or {}).get("enabled") or aic.get("mode") in ("local_pc", "openai_compat"))
                reply = json.dumps(
                    {
                        "apphub": True,
                        "role": "pc_host",
                        "port": int(http_port),
                        "version": str(cur_v.get("version") or ""),
                        "ai_ready": ai_ready,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                sock.sendto(reply, addr)
            except OSError:
                break
            except Exception:
                continue

    t = threading.Thread(target=_loop, name="apphub-udp-discover", daemon=True)
    t.start()


def main() -> None:
    args = parse_args()
    data_dir = Path(args.data_dir).resolve() if args.data_dir else None
    cfg_path = Path(args.config).resolve() if args.config else None
    mc.set_runtime_paths(config_path=cfg_path, data_dir=data_dir)
    if data_dir is not None and cfg_path is None:
        cand = data_dir / "config.json"
        if cand.is_file():
            mc.set_runtime_paths(config_path=cand, data_dir=data_dir)
    state = AppState(mc.CONFIG_PATH)
    mc.init_db(state.cfg)
    _setup_headless_stdio(state.cfg)
    host = args.host or state.cfg.get("server_host") or state.cfg.get("app", {}).get("bind_host", "0.0.0.0")
    port = int(args.port or state.cfg.get("app", {}).get("port", 8765))

    _start_udp_discovery_responder(state, http_port=port, udp_port=8766)
    server = ThreadingHTTPServer((host, port), make_handler(state))
    print(f"[MorningAI App v2] http://{host}:{port}  (API: /api/v1/docs)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[MorningAI App v2] Arresto pulito.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
