"""
Adapter IA unificato per MorningAI (multi-utente & cross-platform).
Supporta 4 modalità tramite `config.json -> ai`:
- `zero_ai`: nessun LLM richiesto, tutti i flussi lavorano in modalità deterministica pulita
- `local_pc`: `llama_cpp` / `ollama` / `lm_studio`
- `openai_compat`: endpoint compatibile OpenAI (API key salvata solo in `<data_dir>/ai_api_key.txt`)
- `android_phone`: server LLM locale sul telefono (`127.0.0.1:<porta>` via Termux o companion app)

Retrocompatibilità automatica: se `config.json` non contiene la chiave `ai`, deduce i valori
dal blocco `models` esistente senza alterarlo.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import os_compat

VALID_MODES = ("zero_ai", "local_pc", "openai_compat", "android_phone")
VALID_PROVIDERS = ("none", "llama_cpp", "ollama", "lm_studio", "openai_compat")
VALID_LLM_TARGETS = ("auto", "pc_local", "android_phone")


def api_key_path(data_dir: Path) -> Path:
    return data_dir / "ai_api_key.txt"


def has_api_key(data_dir: Path) -> bool:
    p = api_key_path(data_dir)
    try:
        return p.is_file() and bool(p.read_text(encoding="utf-8").strip())
    except Exception:
        return False


def get_api_key(data_dir: Path) -> str:
    p = api_key_path(data_dir)
    try:
        return p.read_text(encoding="utf-8").strip() if p.is_file() else ""
    except Exception:
        return ""


def set_api_key(data_dir: Path, key: str) -> bool:
    p = api_key_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = (key or "").strip()
    if clean:
        p.write_text(clean, encoding="utf-8")
        return True
    if p.is_file():
        p.unlink(missing_ok=True)
    return False


def resolve_ai_config(cfg: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    """Restituisce la configurazione IA normalizzata (mai con API key in chiaro)."""
    ai = cfg.get("ai")
    if isinstance(ai, dict) and ai.get("mode") in VALID_MODES:
        mode = str(ai.get("mode"))
        provider = str(ai.get("provider") or ("none" if mode == "zero_ai" else "ollama"))
        base_url = str(ai.get("base_url") or "").rstrip("/")
        model = str(ai.get("model") or "").strip()
        executable = str(ai.get("executable") or "").strip()
        whisper_enabled = ai.get("whisper_enabled", "auto")
    else:
        # Retrocompatibilità automatica con `config.json -> models`
        models = cfg.get("models") or {}
        fast = models.get("fast") or {}
        deep = models.get("deep") or {}
        if fast.get("base_url"):
            mode = "local_pc"
            provider = str(fast.get("provider") or "llama_cpp")
            base_url = str(fast.get("base_url") or "http://127.0.0.1:8082").rstrip("/")
            model = str(fast.get("name") or deep.get("model") or "")
            executable = str(deep.get("executable") or "")
        else:
            mode = "zero_ai"
            provider = "none"
            base_url = ""
            model = ""
            executable = ""
        whisper_enabled = "auto"

    raw_pc = ai.get("pc_local") if isinstance(ai, dict) and isinstance(ai.get("pc_local"), dict) else {}
    pc_local = {
        "enabled": bool(raw_pc.get("enabled", mode in ("local_pc", "openai_compat"))),
        "provider": str(raw_pc.get("provider") or provider or "llama_cpp"),
        "base_url": str(raw_pc.get("base_url") or (base_url if mode in ("local_pc", "openai_compat") else "")).strip().rstrip("/"),
        "port": str(raw_pc.get("port") if raw_pc.get("port") is not None else (ai.get("port") if isinstance(ai, dict) and ai.get("port") is not None else "")).strip(),
        "model": str(raw_pc.get("model") or (model if mode in ("local_pc", "openai_compat") else "")).strip(),
    }

    raw_ap = ai.get("android_phone") if isinstance(ai, dict) and isinstance(ai.get("android_phone"), dict) else {}
    android_phone = {
        "enabled": bool(raw_ap.get("enabled", mode == "android_phone")),
        "provider": str(raw_ap.get("provider") or "llama_cpp"),
        "base_url": str(raw_ap.get("base_url") or "").strip().rstrip("/"),
        "port": str(raw_ap.get("port") or "").strip(),
        "model": str(raw_ap.get("model") or "").strip(),
    }

    raw_target = str((ai.get("preferred_llm_target") if isinstance(ai, dict) else "") or "auto").strip().lower()
    preferred_llm_target = raw_target if raw_target in VALID_LLM_TARGETS else "auto"
    auto_upgrade_algo = bool(ai.get("auto_upgrade_algo", False)) if isinstance(ai, dict) else False

    label = "Zero AI (deterministico)" if mode == "zero_ai" else (model or provider)
    return {
        "mode": mode,
        "provider": provider,
        "base_url": base_url,
        "port": str(ai.get("port") or "") if isinstance(ai, dict) else "",
        "model": model,
        "model_label": label,
        "executable": executable,
        "whisper_enabled": whisper_enabled,
        "has_api_key": has_api_key(data_dir),
        "env": os_compat.detect_env(),
        "preferred_llm_target": preferred_llm_target,
        "auto_upgrade_algo": auto_upgrade_algo,
        "pc_local": pc_local,
        "android_phone": android_phone,
    }


def get_runtime_role() -> str:
    """Determina automaticamente il ruolo runtime corrente: 'android_termux' | 'pc_host'."""
    import os as _os
    env = os_compat.detect_env()
    if env == "termux":
        return "android_termux"
    if _os.environ.get("ANDROID_ROOT") or "com.apphub.wrapper" in _os.environ.get("HOME", ""):
        return "android_termux"
    return "pc_host"


def _get_pc_sync_url(cfg: dict[str, Any]) -> str:
    """Legge l'URL del PC remoto per delega Sync (mai 127.0.0.1 / localhost)."""
    candidates = [
        ((cfg.get("pc_sync") or {}).get("base_url")),
        ((cfg.get("sync") or {}).get("pc_base_url")),
        ((cfg.get("sync") or {}).get("base_url")),
        (((cfg.get("ai") or {}).get("pc_local") or {}).get("base_url")),
    ]
    for raw in candidates:
        u = str(raw or "").strip().rstrip("/")
        if not u:
            continue
        if not u.lower().startswith(("http://", "https://")):
            u = f"http://{u}"
        if u.lower().endswith("/v1"):
            u = u[:-3].rstrip("/")
        low = u.lower()
        if "127.0.0.1" in low or "localhost" in low:
            continue
        return u
    return ""


def resolve_llm_route(
    target_engine: str,
    cfg: dict[str, Any],
    runtime_role: str | None = None,
) -> dict[str, Any]:
    """
    Resolver unico device-aware:
    - pc_host + pc_local -> loopback http://127.0.0.1:8082/v1/chat/completions (o porta configurata, mai 11434 né *.ts.net)
    - pc_host + android_phone -> non raggiungibile direttamente dal PC
    - android_termux + android_phone -> loopback http://127.0.0.1:8082/v1/chat/completions
    - android_termux + pc_local -> delega HTTP a pc_sync.base_url (mai 127.0.0.1)
    """
    role = runtime_role or get_runtime_role()
    eng = str(target_engine or "pc_local").strip().lower()
    models_cfg = cfg.get("models") or {}
    fast_u = str((models_cfg.get("fast") or {}).get("base_url") or "http://127.0.0.1:8082").strip().rstrip("/")
    if ".ts.net" in fast_u.lower() or ":11434" in fast_u:
        fast_u = "http://127.0.0.1:8082"

    if role == "pc_host":
        if eng == "android_phone":
            ap_cfg = ((cfg.get("ai") or {}).get("android_phone") or {})
            ap_u = _engine_url(ap_cfg)
            if ap_u:
                return {
                    "runtime_role": role,
                    "target_engine": "android_phone",
                    "delegate": False,
                    "reachable": True,
                    "base_url": ap_u,
                    "url": f"{ap_u}/v1/chat/completions",
                    "route_label": f"Telefono ({ap_u.replace('http://', '')})",
                    "reason": "",
                }
            return {
                "runtime_role": role,
                "target_engine": eng,
                "delegate": False,
                "reachable": False,
                "base_url": "",
                "url": "",
                "route_label": "Telefono (URL non configurato)",
                "reason": "Configura l'URL del motore LLM del telefono in Impostazioni → Motore AI (es. http://127.0.0.1:8082 su Termux).",
            }
        # pc_local su PC: loopback diretto a llama.exe
        pc_cfg = ((cfg.get("ai") or {}).get("pc_local") or {})
        pc_u = _engine_url(pc_cfg)
        if not pc_u or ".ts.net" in pc_u.lower() or ":11434" in pc_u:
            pc_u = fast_u
        return {
            "runtime_role": role,
            "target_engine": "pc_local",
            "delegate": False,
            "reachable": True,
            "base_url": pc_u,
            "url": f"{pc_u}/v1/chat/completions",
            "route_label": f"PC Locale ({pc_u.replace('http://', '')})",
            "reason": "",
        }

    # runtime_role == "android_termux"
    if eng == "android_phone":
        ap_cfg = ((cfg.get("ai") or {}).get("android_phone") or {})
        ap_u = _engine_url(ap_cfg) or "http://127.0.0.1:8082"
        if ":11434" in ap_u:
            ap_u = "http://127.0.0.1:8082"
        return {
            "runtime_role": role,
            "target_engine": "android_phone",
            "delegate": False,
            "reachable": True,
            "base_url": ap_u,
            "url": f"{ap_u}/v1/chat/completions",
            "route_label": f"Telefono ({ap_u.replace('http://', '')})",
            "reason": "",
        }

    # pc_local da Android/Termux: DELEGA al server del PC (mai 127.0.0.1!)
    sync_u = _get_pc_sync_url(cfg)
    if not sync_u:
        return {
            "runtime_role": role,
            "target_engine": "pc_local",
            "delegate": True,
            "reachable": False,
            "delegate_base_url": "",
            "base_url": "",
            "url": "",
            "route_label": "PC Locale (Sync non configurato)",
            "reason": "URL di Sincronizzazione PC (pc_sync.base_url) non configurato: impostalo nelle Impostazioni per delegare la sintesi al PC.",
        }
    return {
        "runtime_role": role,
        "target_engine": "pc_local",
        "delegate": True,
        "reachable": True,
        "delegate_base_url": sync_u,
        "base_url": sync_u,
        "url": f"{sync_u}/api/v1/news/upgrade-algo-to-llm",
        "route_label": "PC Locale (via Sync)",
        "reason": "",
    }


def _engine_url(eng: dict[str, Any]) -> str:
    """Costruisce l'URL base pulito: fonde `port` se mancante su http non-*.ts.net e rimuove `/v1` finale."""
    import urllib.parse as _up
    url = str(eng.get("base_url") or "").strip().rstrip("/")
    port = str(eng.get("port") or "").strip()
    if not url:
        return ""
    if not (url.startswith("http://") or url.startswith("https://")):
        url = f"http://{url}"
    # Evita doppi /v1/v1/...
    if url.lower().endswith("/v1"):
        url = url[:-3].rstrip("/")
    p = _up.urlparse(url)
    host_l = (p.hostname or "").lower()
    if port.isdigit() and not p.port and p.scheme != "https" and not host_l.endswith(".ts.net"):
        url = f"{p.scheme}://{p.hostname}:{port}{p.path}".rstrip("/")
    return url


def _is_engine_alive(eng: dict[str, Any], timeout: float = 5.0) -> tuple[bool, str, str]:
    """Verifica raggiungibilità reale con timeout adeguato (5s) e ritorna (ok, url_testato, dettaglio_errore)."""
    url = _engine_url(eng)
    if not url:
        return False, "", "URL vuoto"
    prov = str(eng.get("provider") or "llama_cpp")
    endpoints = [f"{url}/api/tags"] if prov == "ollama" else [f"{url}/v1/models"]
    last_err = ""
    last_ep = endpoints[0]
    for ep in endpoints:
        last_ep = ep
        try:
            req = urllib.request.Request(ep, method="GET", headers={"User-Agent": "AppHub/2.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= getattr(resp, "status", 200) < 400:
                    return True, ep, ""
                last_err = f"HTTP {getattr(resp, 'status', 0)}"
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
    return False, last_ep, last_err


def _loopback_phone_hint(base_url: str, engine_name: str) -> str:
    if engine_name != "android_phone":
        return ""
    env = os_compat.detect_env()
    low = str(base_url or "").lower()
    if env in ("windows", "linux", "macos") and ("127.0.0.1" in low or "localhost" in low):
        return " (Nota: 127.0.0.1 sul telefono è raggiungibile solo dal server Python locale di Android/Termux, non dal PC.)"
    return ""


def resolve_llm_target(
    cfg: dict[str, Any],
    data_dir: Path,
    target_engine: str | None = None,
    probe_live: bool = True,
) -> dict[str, Any]:
    """
    Risolve il motore LLM attivo secondo:
    - solo pc_local.enabled -> sempre pc_local
    - solo android_phone.enabled -> sempre android_phone
    - entrambi (ibrido) -> rispetta preferred_llm_target / target_engine ('auto' | 'pc_local' | 'android_phone')
    """
    ai_cfg = resolve_ai_config(cfg, data_dir)
    pc = dict(ai_cfg["pc_local"])
    ap = dict(ai_cfg["android_phone"])

    # Su PC, non instradare MAI pc_local attraverso il proxy Tailscale Serve della PWA (*.ts.net -> :8765):
    # punta direttamente a llama.exe locale (models.fast :8082 oppure models.deep :8080).
    def _prefer_local_llama(eng: dict[str, Any]) -> dict[str, Any]:
        u = _engine_url(eng)
        models_cfg = cfg.get("models") or {}
        fast_u = str((models_cfg.get("fast") or {}).get("base_url") or "http://127.0.0.1:8082").strip().rstrip("/")
        deep_u = str((models_cfg.get("deep") or {}).get("base_url") or "http://127.0.0.1:8080").strip().rstrip("/")
        is_ts_proxy = ".ts.net" in u.lower()
        if is_ts_proxy or not u:
            candidates = [c for c in (fast_u, deep_u) if c and ".ts.net" not in c.lower()]
            if probe_live:
                for cand in candidates:
                    test_e = {**eng, "base_url": cand, "port": ""}
                    ok_c, _, _ = _is_engine_alive(test_e, timeout=1.5)
                    if ok_c:
                        return test_e
            chosen = candidates[0] if candidates else "http://127.0.0.1:8082"
            return {**eng, "base_url": chosen, "port": ""}
        return eng

    if os_compat.detect_env() in ("windows", "linux", "macos"):
        pc = _prefer_local_llama(pc)
    elif ".ts.net" in _engine_url(pc).lower():
        # Anche se gira altrove, non inviare mai /v1/chat/completions al proxy PWA *.ts.net di morning_app (:8765)
        pc = _prefer_local_llama(pc)

    pc_on = bool(pc.get("enabled"))
    ap_on = bool(ap.get("enabled"))
    req_t = str(target_engine or ai_cfg.get("preferred_llm_target") or "auto").strip().lower()
    if req_t not in VALID_LLM_TARGETS:
        req_t = "auto"

    def _ok(name: str, eng: dict[str, Any], fallback_used: bool = False) -> dict[str, Any]:
        return {
            "ok": True,
            "engine": name,
            "engine_label": "PC Locale" if name == "pc_local" else "Telefono (Termux)",
            "provider": str(eng.get("provider") or "llama_cpp"),
            "base_url": _engine_url(eng),
            "model": str(eng.get("model") or ""),
            "requested": req_t,
            "hybrid": pc_on and ap_on,
            "fallback_used": fallback_used,
            "tested_url": "",
            "error": "",
        }

    def _err(msg: str, name: str = "", tested_url: str = "") -> dict[str, Any]:
        return {
            "ok": False,
            "engine": name,
            "engine_label": "PC Locale" if name == "pc_local" else ("Telefono (Termux)" if name == "android_phone" else ""),
            "provider": "",
            "base_url": "",
            "model": "",
            "requested": req_t,
            "hybrid": pc_on and ap_on,
            "fallback_used": False,
            "tested_url": tested_url,
            "error": msg,
        }

    def _check_one(name: str, eng: dict[str, Any], prefix: str) -> dict[str, Any]:
        u = _engine_url(eng)
        if not u:
            return _err(f"{prefix} ma URL non configurato.", name)
        if probe_live:
            alive, tested_u, detail = _is_engine_alive(eng, timeout=5.0)
            if not alive:
                hint = _loopback_phone_hint(u, name)
                return _err(f"{prefix} non raggiungibile su {tested_u} ({detail}).{hint}", name, tested_u)
        return _ok(name, eng)

    if not pc_on and not ap_on:
        return _err("Nessun motore LLM attivo (abilita PC Locale o Telefono in Impostazioni).")

    if pc_on and not ap_on:
        return _check_one("pc_local", pc, "PC Locale")

    if ap_on and not pc_on:
        return _check_one("android_phone", ap, "Telefono (Termux)")

    # Modalità Ibrida (entrambi attivi)
    if req_t == "pc_local":
        return _check_one("pc_local", pc, "PC Locale selezionato")

    if req_t == "android_phone":
        return _check_one("android_phone", ap, "Telefono (Termux) selezionato")

    # auto: preferisci PC Locale se raggiungibile, altrimenti fallback su Telefono
    pc_url = _engine_url(pc)
    ap_url = _engine_url(ap)
    pc_err = ""
    ap_err = ""
    if pc_url:
        if not probe_live:
            return _ok("pc_local", pc, fallback_used=False)
        alive, tu, detail = _is_engine_alive(pc, timeout=5.0)
        if alive:
            return _ok("pc_local", pc, fallback_used=False)
        pc_err = f"{tu}: {detail}"
    if ap_url:
        if not probe_live:
            return _ok("android_phone", ap, fallback_used=True)
        alive, tu, detail = _is_engine_alive(ap, timeout=5.0)
        if alive:
            return _ok("android_phone", ap, fallback_used=True)
        ap_err = f"{tu}: {detail}{_loopback_phone_hint(ap_url, 'android_phone')}"
    return _err(f"Nessun motore LLM raggiungibile. PC: [{pc_err or 'n/d'}] · Telefono: [{ap_err or 'n/d'}]")


def call_llm_json(
    target: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    api_key: str = "",
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Chiama l'LLM risolto (Ollama /api/chat o OpenAI-compat /v1/chat/completions) e restituisce un dict JSON."""
    base_url = str(target.get("base_url") or "").rstrip("/")
    if base_url.lower().endswith("/v1"):
        base_url = base_url[:-3].rstrip("/")
    prov = str(target.get("provider") or "llama_cpp")
    model = str(target.get("model") or "").strip()
    if not base_url:
        raise ValueError("URL motore LLM vuoto")

    headers = {"Content-Type": "application/json", "User-Agent": "AppHub/2.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    if prov == "ollama":
        endpoint = f"{base_url}/api/chat"
        payload: dict[str, Any] = {
            "model": model or "llama3.2",
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    else:
        endpoint = f"{base_url}/v1/chat/completions"
        payload = {
            "stream": False,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if model:
            payload["model"] = model

    payload_bytes = json.dumps({**payload, "stream": False} if isinstance(payload, dict) else payload, ensure_ascii=False).encode("utf-8")
    req_headers = {
        **(headers or {}),
        "Content-Length": str(len(payload_bytes)),
        "Connection": "close",
    }
    req = urllib.request.Request(
        endpoint,
        data=payload_bytes,
        headers=req_headers,
        method="POST",
    )
    http_status = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            http_status = int(getattr(resp, "status", 200) or 200)
            raw_text = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:260]
        except Exception:
            err_body = ""
        raise RuntimeError(f"HTTP {exc.code} su {endpoint}: {err_body or exc.reason}") from exc
    except Exception as exc:
        raise RuntimeError(f"{type(exc).__name__} su {endpoint}: {exc}") from exc

    if not raw_text.strip():
        raise RuntimeError(f"Risposta vuota da {endpoint} (HTTP {http_status}, len=0)")

    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Risposta non JSON da {endpoint} (HTTP {http_status}, len={len(raw_text)}): {raw_text[:200]}") from exc

    if prov == "ollama":
        content = str(((raw.get("message") or {}).get("content")) or "")
    else:
        choices = raw.get("choices") or []
        content = str((((choices[0] if choices else {}).get("message") or {}).get("content")) or "")

    content = content.strip()
    if not content:
        raise RuntimeError(f"Risposta LLM vuota da {endpoint} (HTTP {http_status}, len={len(raw_text)}) | raw: {raw_text[:180]}")
    if content.startswith("```"):
        lines_c = content.splitlines()
        if lines_c and lines_c[0].strip().startswith("```"):
            lines_c = lines_c[1:]
        if lines_c and lines_c[-1].strip().startswith("```"):
            lines_c = lines_c[:-1]
        content = "\n".join(lines_c).strip()
    s = content.find("{")
    e = content.rfind("}")
    if s >= 0 and e > s:
        chunk = content[s : e + 1]
        try:
            return json.loads(chunk)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"JSON LLM invalido da {endpoint} (HTTP {http_status}, len={len(raw_text)}): {exc.msg} | snippet: {chunk[:180]}") from exc
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Nessun JSON valido da {endpoint} (HTTP {http_status}, len={len(raw_text)}) | snippet: {content[:180]}") from exc


def _is_remote_base_url(url: str) -> bool:
    s = (url or "").strip().lower()
    if not s:
        return False
    if s.startswith("https://"):
        return True
    try:
        import urllib.parse as _up
        host = (_up.urlparse(s).hostname or "").lower()
        return host not in ("", "127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def test_ai_connection(cfg: dict[str, Any], data_dir: Path, override_url: str = "") -> dict[str, Any]:
    """Test rapido di connessione con latenza `ms` e diagnostica chiara (locale o remoto AppHub/LLM)."""
    acfg = resolve_ai_config(cfg, data_dir)
    mode = acfg["mode"]
    if mode == "zero_ai" and not override_url:
        return {
            "ok": True,
            "mode": "zero_ai",
            "latency_ms": 0,
            "model_detected": "Modalità deterministica (nessun LLM richiesto)",
            "message": "Modalità Zero AI attiva: tutti i plugin funzionano offline senza modelli.",
        }

    base_url = (override_url or acfg["base_url"] or "").strip().rstrip("/")
    if not base_url:
        return {
            "ok": False,
            "mode": mode,
            "latency_ms": 0,
            "error": "missing_url",
            "message": "URL server IA non configurato.",
        }

    # Rimuove :8082 residuo su host *.ts.net (Tailscale Serve usa HTTPS 443)
    import re as _re
    base_url = _re.sub(r"^(https?://[^/]+\.ts\.net):8082(/.*)?$", r"\1\2", base_url, flags=_re.IGNORECASE).rstrip("/")

    provider = acfg["provider"]
    is_remote = _is_remote_base_url(base_url)

    # Check remoto (es. AppHub PC via Tailscale/LAN) oppure su Android/Termux:
    # non cercare mai llama.exe / .gguf sul filesystem locale!
    if is_remote:
        headers = {"Accept": "application/json", "User-Agent": "MorningAI/1.0"}
        api_key = get_api_key(data_dir)
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        t0 = time.monotonic()
        last_err = ""
        h_url = f"{base_url}/api/v1/health"
        try:
            req = urllib.request.Request(h_url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                lat_ms = int((time.monotonic() - t0) * 1000)
                data = json.loads(raw)
                if isinstance(data, dict) and data.get("status") == "ok" and "pc_ram_free_gb" in data:
                    ram_free = data.get("pc_ram_free_gb")
                    model_lbl = str(data.get("ai_model_label") or data.get("ai_mode") or "AppHub PC")
                    vis_state = (data.get("vision") or {}).get("state", "—") if isinstance(data.get("vision"), dict) else "—"
                    parts = [
                        "AppHub PC remoto: OK",
                        f"RAM PC libera: {ram_free} GB",
                        f"deep_ok: {'OK' if data.get('deep_ok') else 'no'}",
                        f"vision: {vis_state}",
                    ]
                    return {
                        "ok": True,
                        "remote_apphub": True,
                        "tested_url": h_url,
                        "mode": mode,
                        "provider": provider,
                        "base_url": base_url,
                        "latency_ms": lat_ms,
                        "pc_ram_free_gb": ram_free,
                        "model_detected": model_lbl,
                        "message": " · ".join(parts),
                    }
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        # Fallback remoto: probe OpenAI / Ollama / llama.cpp puro
        for ep, kind in (("/v1/models", "openai_compat"), ("/api/tags", "ollama")):
            probe_u = f"{base_url}{ep}"
            try:
                t1 = time.monotonic()
                req = urllib.request.Request(probe_u, headers=headers, method="GET")
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    lat_ms = int((time.monotonic() - t1) * 1000)
                    data = json.loads(raw)
                    models_list = [str(m.get("id") or "") for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")] if kind == "openai_compat" else [str(m.get("name") or "") for m in (data.get("models") or []) if isinstance(m, dict) and m.get("name")]
                    return {
                        "ok": True,
                        "remote_apphub": False,
                        "tested_url": probe_u,
                        "mode": mode,
                        "provider": "ollama" if kind == "ollama" else provider,
                        "base_url": base_url,
                        "latency_ms": lat_ms,
                        "models": models_list,
                        "model_detected": models_list[0] if models_list else "server remoto",
                        "message": f"Server remoto OK ({base_url}) · {len(models_list)} modelli",
                    }
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                continue
        return {
            "ok": False,
            "tested_url": h_url,
            "error": last_err,
            "mode": mode,
            "provider": provider,
            "base_url": base_url,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "message": f"Server remoto non raggiungibile su {h_url} ({last_err})",
        }

    # Controllo on-demand locale per llama.cpp (non fallisce se la porta è chiusa a riposo)
    if provider == "llama_cpp":
        models = cfg.get("models") or {}
        fast = models.get("fast") or {}
        deep = models.get("deep") or {}
        vis = models.get("vision") or {}
        exe = str(acfg.get("executable") or fast.get("executable") or deep.get("executable") or "").strip()
        exe_ok = bool(exe) and Path(exe).is_file()
        fast_m = str(fast.get("model_path") or "").strip()
        fast_ok = bool(fast_m) and Path(fast_m).is_file()
        deep_s1 = str(deep.get("gguf_shard_1") or "").strip()
        deep_ok = bool(deep_s1) and Path(deep_s1).is_file()
        vis_m = str(vis.get("model_path") or "").strip()
        vis_ok = bool(vis_m) and Path(vis_m).is_file()
        mem = os_compat.get_memory_status()
        live_up = False
        probe_url = f"{base_url}/health" if base_url else ""
        lat_ms = 0
        if probe_url:
            t0 = time.monotonic()
            try:
                with urllib.request.urlopen(urllib.request.Request(probe_url, method="GET"), timeout=1.5) as resp:
                    if 200 <= resp.status < 500:
                        live_up = True
                        lat_ms = int((time.monotonic() - t0) * 1000)
            except Exception:
                pass
        ok_status = exe_ok and (fast_ok or deep_ok or live_up)
        parts = [
            f"llama.exe: {'OK' if exe_ok else 'MANCANTE'}",
            f"fast: {'OK' if fast_ok else 'assente'}",
            f"deep: {'OK' if deep_ok else 'assente'}",
            f"vision: {'OK' if vis_ok else 'assente'}",
            f"RAM libera: {mem.get('free_gb')} GB",
            f"stato: {'attivo ora' if live_up else 'pronto su domanda'}",
        ]
        return {
            "ok": ok_status,
            "mode": mode,
            "provider": "llama_cpp",
            "latency_ms": lat_ms,
            "on_demand": True,
            "server_live": live_up,
            "exe_ok": exe_ok,
            "fast_model_ok": fast_ok,
            "deep_model_ok": deep_ok,
            "vision_model_ok": vis_ok,
            "free_ram_gb": mem.get("free_gb"),
            "model_detected": acfg["model"] or "llama.cpp",
            "message": " · ".join(parts),
        }

    # Determina endpoint di probe leggero
    if provider == "ollama":
        probe_url = f"{base_url}/api/tags"
    else:
        probe_url = f"{base_url}/v1/models" if not base_url.endswith("/v1") else f"{base_url}/models"

    headers = {"Accept": "application/json", "User-Agent": "MorningAI/1.0"}
    api_key = get_api_key(data_dir)
    if api_key and mode in ("openai_compat", "local_pc"):
        headers["Authorization"] = f"Bearer {api_key}"

    t0 = time.monotonic()
    try:
        req = urllib.request.Request(probe_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            lat_ms = int((time.monotonic() - t0) * 1000)
            detected = acfg["model"] or provider
            try:
                j = json.loads(raw)
                if provider == "ollama" and isinstance(j.get("models"), list) and j["models"]:
                    detected = j["models"][0].get("name") or detected
                elif isinstance(j.get("data"), list) and j["data"]:
                    detected = j["data"][0].get("id") or detected
            except Exception:
                pass
            return {
                "ok": True,
                "mode": mode,
                "latency_ms": lat_ms,
                "model_detected": detected,
                "message": f"Connessione riuscita ({lat_ms} ms) — {detected}.",
            }
    except urllib.error.HTTPError as exc:
        lat_ms = int((time.monotonic() - t0) * 1000)
        if exc.code in (401, 403):
            msg = "Chiave API non valida o mancante (HTTP 401/403)."
        else:
            msg = f"Risposta server HTTP {exc.code} su {probe_url}."
        return {"ok": False, "mode": mode, "latency_ms": lat_ms, "error": f"http_{exc.code}", "message": msg}
    except Exception as exc:
        lat_ms = int((time.monotonic() - t0) * 1000)
        msg = (
            f"Server non raggiungibile su {probe_url}. "
            "Verifica che il server locale sia avviato, la porta aperta e (su browser HTTPS) eventuali blocchi CORS/Mixed Content."
        )
        return {"ok": False, "mode": mode, "latency_ms": lat_ms, "error": "unreachable", "message": msg, "detail": str(exc)}


def recommend_mobile_model(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Suggerimento realistico per smartphone Android considerando ~3–4 GB occupati dal sistema operativo.
    """
    ram_gb = float(payload.get("ram_gb") or 6)
    cpu_cores = int(payload.get("cpu_cores") or 8)
    brand_model = str(payload.get("brand_model") or "Android").strip()
    usable_ram = max(1.0, round(ram_gb - 3.5, 1))

    if ram_gb <= 6:
        rec_mode = "zero_ai"
        tier = "4–6 GB"
        model_class = "Zero AI consigliato (o sperimentale 0.5B–1B Q4 solo testo)"
        families = ["Qwen small (0.5B)", "Llama 1B"]
        notes = (
            f"Con {ram_gb:.0f} GB totali (~{usable_ram} GB realmente liberi dopo il sistema operativo), "
            "è più fluido usare modalità Zero AI. Modelli 0.5B–1B restano solo sperimentali."
        )
        companion = "App opzionali: PocketPal AI, Maid."
        termux_cmd = "# Consigliato: modalità Zero AI\npython start.py --data-dir ./data"
    elif ram_gb <= 8:
        rec_mode = "android_phone"
        tier = "8 GB"
        model_class = "1.5B–3B Q4 (~1–2 GB occupati)"
        families = ["Qwen small (1.5B/3B)", "Llama 3B", "Gemma small (2B)"]
        notes = (
            f"Con {ram_gb:.0f} GB (~{usable_ram} GB utili), adatti a tag rapidi e riassunti brevi. "
            "Tieni il contesto corto (2048 token) e disattiva il risparmio batteria per Termux."
        )
        companion = "Alternative facili senza terminale: PocketPal AI, Maid."
        termux_cmd = "llama-server -m ./model-q4.gguf --host 127.0.0.1 --port 8080 -c 2048 -t 4"
    elif ram_gb <= 12:
        rec_mode = "android_phone"
        tier = "12 GB"
        model_class = "3B–4B Q4 (brevi output strutturati)"
        families = ["Qwen small (3B/4B)", "Llama 3B", "Phi mini", "Gemma small"]
        notes = (
            f"Con {ram_gb:.0f} GB (~{usable_ram} GB utili), buoni risultati su brevi JSON e sintesi. "
            "Attenzione al consumo batteria e calore in sessioni lunghe."
        )
        companion = "Alternative companion: PocketPal AI, Maid."
        termux_cmd = "llama-server -m ./model-3b-4b-q4.gguf --host 127.0.0.1 --port 8080 -c 4096 -t 6"
    else:
        rec_mode = "android_phone"
        tier = "16+ GB"
        model_class = "7B–8B Q4 (sessioni brevi; Vision pesante resta consigliato su PC)"
        families = ["Qwen 7B", "Llama 8B", "Gemma small/medium", "Phi mini"]
        notes = (
            f"Con {ram_gb:.0f} GB (~{usable_ram} GB utili), regge 7B–8B Q4 solo testo per sessioni brevi. "
            "Per Vision 7B (mmproj) è comunque consigliato il PC."
        )
        companion = "Alternative companion: PocketPal AI, Maid."
        termux_cmd = "llama-server -m ./model-7b-q4.gguf --host 127.0.0.1 --port 8080 -c 4096 -t 6"

    return {
        "brand_model": brand_model,
        "ram_gb": ram_gb,
        "usable_ram_est_gb": usable_ram,
        "cpu_cores": cpu_cores,
        "tier": tier,
        "recommended_mode": rec_mode,
        "model_class": model_class,
        "families": families,
        "notes": notes,
        "companion_apps": companion,
        "termux_command": termux_cmd,
        "loopback_url": "http://127.0.0.1:8080",
    }


VALID_PROFILES = ("zero_ai", "phone_standalone", "pc_local", "hybrid_auto")
AI_SLOTS = ("fast", "deep", "vision", "decision", "function_caller", "stt")


def _quick_probe(base_url: str, timeout: float = 1.2) -> bool:
    url = str(base_url or "").strip().rstrip("/")
    if not url:
        return False
    for path in ("/health", "/v1/models", "/api/tags"):
        try:
            req = urllib.request.Request(f"{url}{path}", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= resp.status < 500:
                    return True
        except Exception:
            pass
    return False


def resolve_ai_profiles(cfg: dict[str, Any], data_dir: Path, probe_live: bool = False) -> dict[str, Any]:
    """
    Risolve tutti i 6 slot modello (`fast`, `deep`, `vision`, `decision`, `function_caller`, `stt`)
    per il profilo attivo (`zero_ai`, `phone_standalone`, `pc_local`, `hybrid_auto`).
    Retrocompatibile con `config.json` esistente (non modifica mai il file).
    """
    acfg = resolve_ai_config(cfg, data_dir)
    ap_raw = cfg.get("ai_profiles") if isinstance(cfg.get("ai_profiles"), dict) else {}
    active = str(ap_raw.get("active") or "").strip()
    if active not in VALID_PROFILES:
        m = acfg["mode"]
        active = "pc_local" if m == "local_pc" else ("phone_standalone" if m == "android_phone" else "zero_ai")

    models = cfg.get("models") or {}
    fast = models.get("fast") or {}
    deep = models.get("deep") or {}
    vis = models.get("vision") or {}
    dec = cfg.get("decision_engine") or {}
    fc_cfg = models.get("function_caller") or {}
    phone_cfg = ap_raw.get("phone_standalone") if isinstance(ap_raw.get("phone_standalone"), dict) else {}
    phone_url = str(phone_cfg.get("base_url") or "http://127.0.0.1:8082").rstrip("/")
    phone_model = str(phone_cfg.get("model") or "1.5B-3B-Q4").strip()
    phone_vis = bool(phone_cfg.get("vision_enabled", False))

    pc_fast_url = str(fast.get("base_url") or "http://127.0.0.1:8082").rstrip("/")
    pc_deep_url = str(deep.get("base_url") or "http://127.0.0.1:8080").rstrip("/")
    pc_vis_url = str(vis.get("base_url") or "http://127.0.0.1:8081").rstrip("/")

    pc_fast_live = _quick_probe(pc_fast_url) if (probe_live and active == "hybrid_auto") else False
    phone_live = _quick_probe(phone_url) if (probe_live and active == "hybrid_auto" and not pc_fast_live) else False

    def _slot(backend: str, endpoint: str, model: str, status: str, fallback: str) -> dict[str, Any]:
        return {
            "active_backend": backend,
            "endpoint": endpoint,
            "model": model,
            "status": status,
            "fallback": fallback,
        }

    if active == "zero_ai":
        slots = {
            "fast": _slot("rules_only", "", "Deterministico", "rules_only", "none"),
            "deep": _slot("rules_only", "", "Deterministico", "rules_only", "none"),
            "vision": _slot("disabled", "", "Manuale / dHash", "disabled", "manual"),
            "decision": _slot("rules_only", "", "Regole SQL", "rules_only", "none"),
            "function_caller": _slot("regex_it", "", "Parser IT", "rules_only", "none"),
            "stt": _slot("keyboard", "", "Dettatura tastiera", "rules_only", "none"),
        }
    elif active == "phone_standalone":
        slots = {
            "fast": _slot("termux_ondemand", phone_url, phone_model, "idle", "rules_only"),
            "deep": _slot("termux_ondemand", phone_url, f"{phone_model} (ctx prudente)", "idle", "fast"),
            "vision": _slot("termux_mmproj" if phone_vis else "disabled", phone_url if phone_vis else "", "VLM compatto" if phone_vis else "Manuale / dHash", "idle" if phone_vis else "disabled", "manual"),
            "decision": _slot("logits", phone_url, phone_model, "idle", "rules_only"),
            "function_caller": _slot("regex_it", "", "Regex IT (+ FunctionGemma opz.)", "rules_only", "none"),
            "stt": _slot("keyboard", "", "Tastiera Android / whisper.cpp opz.", "rules_only", "none"),
        }
    elif active == "hybrid_auto":
        if pc_fast_live:
            use_b, use_u, use_m, use_st, fb = "pc_local", pc_fast_url, str(fast.get("name") or "fast"), "online", "phone_standalone"
        elif phone_live:
            use_b, use_u, use_m, use_st, fb = "phone_standalone", phone_url, phone_model, "online", "rules_only"
        else:
            use_b, use_u, use_m, use_st, fb = "zero_ai", "", "Solo regole (PC/Tel offline)", "rules_only", "none"
        slots = {
            "fast": _slot(use_b, use_u, use_m, use_st, fb),
            "deep": _slot("pc_local" if pc_fast_live else use_b, pc_deep_url if pc_fast_live else use_u, str(deep.get("alias") or "deep") if pc_fast_live else use_m, "online" if pc_fast_live else use_st, "phone_standalone"),
            "vision": _slot("pc_local" if pc_fast_live else ("phone_standalone" if (phone_live and phone_vis) else "disabled"), pc_vis_url if pc_fast_live else (phone_url if (phone_live and phone_vis) else ""), "Qwen2.5-VL-7B" if pc_fast_live else "Bozza telefono / dHash", "idle" if pc_fast_live else "disabled", "queue_pc"),
            "decision": _slot("logits" if (pc_fast_live or phone_live) else "rules_only", use_u, use_m, use_st, "rules_only"),
            "function_caller": _slot("regex_it", "", "Regex IT + Decision Engine", "rules_only", "none"),
            "stt": _slot("faster_whisper" if pc_fast_live else "keyboard", "", "Whisper CPU / Tastiera", "idle" if pc_fast_live else "rules_only", "keyboard"),
        }
    else:  # pc_local
        slots = {
            "fast": _slot("llama_cpp", pc_fast_url, str(fast.get("name") or "fast"), "idle", "rules_only"),
            "deep": _slot("llama_cpp", pc_deep_url, str(deep.get("alias") or "deep"), "idle", "fast"),
            "vision": _slot("llama_cpp", pc_vis_url, Path(str(vis.get("model_path") or "")).name or "Qwen2.5-VL-7B", "idle" if vis.get("model_path") else "disabled", "manual"),
            "decision": _slot(str(dec.get("backend") or "logits"), pc_fast_url, str(fast.get("name") or "logits"), "idle", "rules_only"),
            "function_caller": _slot("regex_it" if not fc_cfg.get("model_path") else "function_gemma", "", "Regex IT" if not fc_cfg.get("model_path") else Path(str(fc_cfg["model_path"])).name, "rules_only", "none"),
            "stt": _slot("faster_whisper", "", "faster-whisper CPU (int8)", "idle", "keyboard"),
        }

    return {
        "ok": True,
        "active_profile": active,
        "profiles": [
            {"id": "zero_ai", "label": "Zero-IA", "description": "Solo regole, SQL e dettatura tastiera (zero LLM)."},
            {"id": "phone_standalone", "label": "Solo Telefono (Termux)", "description": "1 modello compatto on-demand su 127.0.0.1:8082."},
            {"id": "pc_local", "label": "PC Locale", "description": "Modelli completi su PC (9B / 35B / Vision 7B / Whisper)."},
            {"id": "hybrid_auto", "label": "Ibrido Auto", "description": "PC se online -> Telefono -> Zero-IA (circuit breaker 1.2s)."},
        ],
        "slots": slots,
        "phone_standalone": {
            "base_url": phone_url,
            "model": phone_model,
            "vision_enabled": phone_vis,
        },
    }


def patch_ai_profiles(cfg_path: Path, patch: dict[str, Any]) -> dict[str, Any]:
    """Aggiorna atomicamente `ai_profiles` in `config.json` con backup `.bak` senza perdere campi esistenti."""
    import shutil
    if cfg_path.is_file():
        shutil.copy2(cfg_path, cfg_path.with_suffix(".json.bak"))
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    else:
        cfg = {}
    ap = cfg.get("ai_profiles") if isinstance(cfg.get("ai_profiles"), dict) else {}
    act = str(patch.get("active_profile") or patch.get("active") or ap.get("active") or "").strip()
    if act in VALID_PROFILES:
        ap["active"] = act
        cfg.setdefault("ai", {})
        if act == "zero_ai":
            cfg["ai"]["mode"] = "zero_ai"
        elif act == "phone_standalone":
            cfg["ai"]["mode"] = "android_phone"
        elif act == "pc_local":
            cfg["ai"]["mode"] = "local_pc"
    if isinstance(patch.get("phone_standalone"), dict):
        ps = ap.get("phone_standalone") if isinstance(ap.get("phone_standalone"), dict) else {}
        for k in ("base_url", "model", "vision_enabled"):
            if k in patch["phone_standalone"]:
                ps[k] = patch["phone_standalone"][k]
        ap["phone_standalone"] = ps
    cfg["ai_profiles"] = ap
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cfg_path)
    return cfg


def discover_pc_on_lan(timeout_sec: float = 1.2, udp_port: int = 8766) -> dict[str, Any] | None:
    """Invia broadcast UDP APPHUB_DISCOVER e restituisce il primo PC AppHub che risponde."""
    import socket

    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(max(0.2, float(timeout_sec)))
        sock.sendto(b"APPHUB_DISCOVER", ("255.255.255.255", int(udp_port)))
        deadline = time.monotonic() + max(0.2, float(timeout_sec))
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            sock.settimeout(remaining)
            raw, addr = sock.recvfrom(2048)
            try:
                data = json.loads(raw.decode("utf-8", errors="replace"))
            except Exception:
                continue
            if isinstance(data, dict) and data.get("apphub") is True:
                p = int(data.get("port") or 8765)
                ip = str(addr[0])
                return {
                    "url": f"http://{ip}:{p}",
                    "ip": ip,
                    "port": p,
                    "role": str(data.get("role") or "pc_host"),
                    "version": str(data.get("version") or ""),
                    "ai_ready": bool(data.get("ai_ready", False)),
                }
    except Exception:
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
    return None


def _verify_pc_health_url(base_url: str, timeout: float = 1.0) -> dict[str, Any] | None:
    """Verifica GET <base_url>/api/v1/health accettando solo status=='ok' e runtime_role=='pc_host'."""
    u = str(base_url or "").strip().rstrip("/")
    if not u:
        return None
    if not u.lower().startswith(("http://", "https://")):
        u = f"http://{u}"
    try:
        req = urllib.request.Request(
            f"{u}/api/v1/health?_t={int(time.time() * 1000)}",
            headers={"User-Agent": "AppHub/1.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if (
                isinstance(data, dict)
                and data.get("status") == "ok"
                and data.get("runtime_role") == "pc_host"
            ):
                return {
                    "url": u,
                    "version": str(data.get("version") or ""),
                    "display_label": str(data.get("display_label") or data.get("version") or ""),
                    "ai_ready": bool(data.get("pc_local_enabled") or data.get("ai_mode") in ("local_pc", "openai_compat")),
                }
    except Exception:
        return None
    return None


def _get_local_ipv4() -> str:
    """Rileva l'IP locale della scheda di rete attiva via socket UDP dummy."""
    import socket

    for target in (("8.8.8.8", 80), (".".join(("192", "168", "1", "1")), 80)):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(target)
            ip = str(sock.getsockname()[0])
            if ip and not ip.startswith("127."):
                return ip
        except Exception:
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    return ""


def scan_lan_for_pc(
    port: int = 8765,
    timeout: float = 0.3,
    max_workers: int = 48,
    hosts: list[str] | None = None,
) -> dict[str, Any] | None:
    """
    Scansione TCP parallela della sottorete /24 sulla porta indicata (default 8765).
    Per ogni host con porta aperta, verifica GET /api/v1/health e accetta solo
    status == 'ok' e runtime_role == 'pc_host'.
    """
    import concurrent.futures
    import ipaddress
    import socket

    if hosts is not None:
        candidates = [str(h).strip() for h in hosts if str(h).strip()]
    else:
        local_ip = _get_local_ipv4()
        candidates = []
        if local_ip:
            try:
                net = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
                candidates = [str(h) for h in net.hosts() if str(h) != local_ip]
            except Exception:
                candidates = []
        if not candidates:
            for base_net in (".".join(("192", "168", "1", "0")) + "/24", ".".join(("192", "168", "0", "0")) + "/24"):
                try:
                    net = ipaddress.IPv4Network(base_net, strict=False)
                    candidates.extend(str(h) for h in net.hosts())
                except Exception:
                    pass

    if not candidates:
        return None

    def _probe_tcp(ip: str) -> str | None:
        try:
            with socket.create_connection((ip, int(port)), timeout=float(timeout)):
                return ip
        except Exception:
            return None

    open_ips: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), len(candidates)))) as pool:
        for res in pool.map(_probe_tcp, candidates):
            if res:
                open_ips.append(res)

    for ip in open_ips:
        health = _verify_pc_health_url(f"http://{ip}:{int(port)}", timeout=1.0)
        if health:
            return {
                "url": health["url"],
                "ip": ip,
                "port": int(port),
                "role": "pc_host",
                "version": health["version"],
                "ai_ready": health["ai_ready"],
                "source": "lan_tcp_scan",
            }
    return None


def _probe_openai_or_ollama(base_url: str, timeout: float = 1.0) -> tuple[bool, str, str]:
    """Rileva endpoint locale OpenAI-compat (/v1/models) o Ollama (/api/tags)."""
    u = base_url.rstrip("/")
    for suffix, prov, key_list in (
        ("/v1/models", "llama_cpp", "data"),
        ("/api/tags", "ollama", "models"),
    ):
        try:
            req = urllib.request.Request(f"{u}{suffix}", headers={"User-Agent": "AppHub/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    items = data.get(key_list) if isinstance(data, dict) else []
                    model_name = ""
                    if isinstance(items, list) and items:
                        first = items[0]
                        if isinstance(first, dict):
                            model_name = str(first.get("id") or first.get("name") or "").strip()
                    return True, prov, model_name
        except Exception:
            continue
    return False, "", ""


def _write_cfg_atomic(cfg_path: Path, cfg: dict[str, Any]) -> None:
    import shutil

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    if cfg_path.is_file():
        try:
            shutil.copy2(cfg_path, cfg_path.with_suffix(".json.bak"))
        except Exception:
            pass
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cfg_path)


def auto_configure_ai(cfg_path: Path, data_dir: Path, save: bool = True) -> dict[str, Any]:
    """
    Auto-configurazione AI differenziata per ruolo:
    - pc_host (Windows): non tocca mai android_phone (Termux). Verifica solo endpoint/eseguibili locali.
    - android_termux: prova pc_sync salvato -> discovery UDP LAN -> probe Termux locale -> fallback zero_ai.
    """
    import concurrent.futures

    role = get_runtime_role()
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except Exception:
            cfg = {}
    else:
        cfg = {}

    if not isinstance(cfg, dict):
        cfg = {}
    ai = dict(cfg.get("ai") or {}) if isinstance(cfg.get("ai"), dict) else {}

    if role == "pc_host":
        # Non controllare né toccare MAI android_phone su PC
        found: dict[str, Any] | None = None
        for port, prov_hint in ((8082, "llama_cpp"), (8080, "llama_cpp"), (11434, "ollama")):
            ok, det_prov, model = _probe_openai_or_ollama(f"http://127.0.0.1:{port}", timeout=0.9)
            if ok:
                found = {
                    "base_url": f"http://127.0.0.1:{port}",
                    "port": str(port),
                    "provider": det_prov or prov_hint,
                    "model": model,
                    "source": "live_endpoint",
                }
                break

        gguf_files: list[str] = []
        base_dir = cfg_path.parent
        models_dir = base_dir / "models_gguf"
        if models_dir.is_dir():
            try:
                gguf_files = sorted(
                    p.name for p in models_dir.glob("*.gguf")
                    if "mmproj" not in p.name.lower()
                )
            except Exception:
                pass

        exe_found = False
        models_cfg = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
        for slot_name in ("fast", "deep"):
            slot = models_cfg.get(slot_name) if isinstance(models_cfg.get(slot_name), dict) else {}
            exe_p = str(slot.get("executable") or "").strip()
            if exe_p and Path(exe_p).is_file():
                exe_found = True
                if not found:
                    raw_u = str(slot.get("base_url") or "").strip().rstrip("/")
                    port_s = ""
                    if ":" in raw_u.rsplit("/", 1)[-1]:
                        port_s = raw_u.rsplit(":", 1)[-1].split("/", 1)[0]
                    found = {
                        "base_url": raw_u or f"http://127.0.0.1:{port_s or '8082'}",
                        "port": port_s or "8082",
                        "provider": str(slot.get("provider") or "llama_cpp"),
                        "model": str(slot.get("name") or (gguf_files[0] if gguf_files else "")),
                        "source": "configured_binary",
                    }
                break

        if found:
            pc_local = dict(ai.get("pc_local") or {}) if isinstance(ai.get("pc_local"), dict) else {}
            pc_local["enabled"] = True
            pc_local["provider"] = found["provider"]
            pc_local["base_url"] = found["base_url"]
            pc_local["port"] = found["port"]
            if found["model"]:
                pc_local["model"] = found["model"]
            ai["pc_local"] = pc_local
            ai["mode"] = "local_pc"
            ai["provider"] = found["provider"]
            ai["base_url"] = found["base_url"]
            ai["port"] = found["port"]
            if found["model"]:
                ai["model"] = found["model"]
            cfg["ai"] = ai
            if save:
                _write_cfg_atomic(cfg_path, cfg)
            model_lbl = found["model"] or (gguf_files[0] if gguf_files else found["provider"])
            return {
                "ok": True,
                "role": role,
                "mode": "local_pc",
                "pc_local": found,
                "android_phone_touched": False,
                "gguf_count": len(gguf_files),
                "executable_found": exe_found,
                "config": resolve_ai_config(cfg, data_dir),
                "summary": f"PC Locale agganciato ({found['provider']} su {found['base_url']} · {model_lbl})",
            }

        if gguf_files:
            return {
                "ok": True,
                "role": role,
                "mode": ai.get("mode") or "zero_ai",
                "pc_local": None,
                "android_phone_touched": False,
                "gguf_count": len(gguf_files),
                "executable_found": exe_found,
                "config": resolve_ai_config(cfg, data_dir),
                "summary": f"Trovati {len(gguf_files)} modelli .gguf in models_gguf/ (nessun server attivo ora).",
            }

        return {
            "ok": True,
            "role": role,
            "mode": ai.get("mode") or "zero_ai",
            "pc_local": None,
            "android_phone_touched": False,
            "gguf_count": 0,
            "executable_found": exe_found,
            "config": resolve_ai_config(cfg, data_dir),
            "summary": "Nessun server AI locale trovato sul PC (Solo algoritmo disponibile).",
        }

    # --- Ruolo android_termux ---
    pc_sync_found: dict[str, Any] | None = None
    termux_found: dict[str, Any] | None = None

    def _check_termux() -> dict[str, Any] | None:
        for port, prov_hint in ((8082, "llama_cpp"), (11434, "ollama")):
            ok, det_prov, model = _probe_openai_or_ollama(f"http://127.0.0.1:{port}", timeout=0.9)
            if ok:
                return {
                    "base_url": f"http://127.0.0.1:{port}",
                    "port": str(port),
                    "provider": det_prov or prov_hint,
                    "model": model,
                }
        return None

    def _check_pc() -> dict[str, Any] | None:
        # 1) Tailscale / URL remoto salvato per primo (zero scansioni se risponde pc_host)
        saved_pc = _get_pc_sync_url(cfg)
        if saved_pc:
            h = _verify_pc_health_url(saved_pc, timeout=1.5)
            if h:
                return {"url": h["url"], "source": "saved_pc_sync", "version": h["version"], "ai_ready": h["ai_ready"]}
        # 2) Scan TCP parallelo /24 su porta 8765
        scanned = scan_lan_for_pc(port=8765, timeout=0.3, max_workers=48)
        if scanned:
            return scanned
        # 3) Fallback UDP 8766 opzionale
        disc = discover_pc_on_lan(timeout_sec=1.0)
        if disc:
            return {"url": disc["url"], "source": "udp_lan", "version": disc.get("version", ""), "ai_ready": disc.get("ai_ready", False)}
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_pc = pool.submit(_check_pc)
        f_tm = pool.submit(_check_termux)
        pc_sync_found = f_pc.result()
        termux_found = f_tm.result()

    parts: list[str] = []
    if pc_sync_found:
        import urllib.parse as _up

        pc_url = str(pc_sync_found["url"] or "").strip().rstrip("/")
        if pc_url.lower().startswith("https://"):
            pc_port = ""
        else:
            parsed_u = _up.urlsplit(pc_url)
            pc_port = str(parsed_u.port) if parsed_u.port else str(pc_sync_found.get("port") or "")
        ps_cfg = dict(cfg.get("pc_sync") or {}) if isinstance(cfg.get("pc_sync"), dict) else {}
        ps_cfg["base_url"] = pc_url
        ps_cfg["enabled"] = True
        cfg["pc_sync"] = ps_cfg
        pc_local = dict(ai.get("pc_local") or {}) if isinstance(ai.get("pc_local"), dict) else {}
        pc_local["enabled"] = True
        pc_local["provider"] = str(pc_local.get("provider") or "llama_cpp")
        pc_local["base_url"] = pc_url
        pc_local["port"] = pc_port
        ai["pc_local"] = pc_local
        ai["base_url"] = pc_url
        ai["port"] = pc_port
        ai["provider"] = pc_local["provider"]
        parts.append(f"PC {'LAN' if pc_sync_found['source'] in ('udp_lan', 'lan_tcp_scan') else 'Sync'}: {pc_url}")

    if termux_found:
        ap = dict(ai.get("android_phone") or {}) if isinstance(ai.get("android_phone"), dict) else {}
        ap["enabled"] = True
        ap["provider"] = termux_found["provider"]
        ap["base_url"] = termux_found["base_url"]
        ap["port"] = termux_found["port"]
        if termux_found["model"]:
            ap["model"] = termux_found["model"]
        ai["android_phone"] = ap
        parts.append(f"Termux: {termux_found['provider']} ({termux_found['port']})")

    if pc_sync_found:
        ai["mode"] = "local_pc"
    elif termux_found:
        ai["mode"] = "android_phone"
    else:
        ai["mode"] = "zero_ai"
        parts.append("Nessun PC o Termux rilevato — modalità Solo algoritmo (Zero-IA) attiva")

    cfg["ai"] = ai
    if save:
        _write_cfg_atomic(cfg_path, cfg)

    return {
        "ok": True,
        "role": role,
        "mode": ai["mode"],
        "pc_sync": pc_sync_found,
        "android_phone": termux_found,
        "config": resolve_ai_config(cfg, data_dir),
        "summary": " · ".join(parts),
    }


auto_detect_and_configure_ai = auto_configure_ai
