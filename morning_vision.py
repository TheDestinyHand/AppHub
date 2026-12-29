"""
Helper condiviso Vision locale (`llama.exe` porta 8081) per MorningAI.
Usato da `plugins/cucina_dispensa/api.py` (dispensa & scontrini) e `plugins/meteo_outfit/api.py` (Specchio IA).

Garanzie:
- Semaforo `mc.ModelSemaphore` (mai contemporaneo a Qwen4 / Ollama / Whisper)
- Preferisce `-m <model_path> --mmproj <mmproj_path>` se i file locali esistono (zero download HTTP)
- `-c 4096`, `CREATE_NO_WINDOW`, `temperature` bassa (0.15) per JSON affidabile
- Chiusura PID-only (`taskkill /PID <pid> /T /F`) in blocco `finally:`
- Eliminazione garantita del file immagine temporaneo in blocco `finally:`
- Log completo in `logs/vision_llama.log`
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_llm
import os_compat

WIN_NO_WINDOW = os_compat.subprocess_no_window_flag()
VISION_LOG_PATH = mc.resolve_path("logs/vision_llama.log")

_STATUS_LOCK = threading.Lock()
_LAST_STATS: dict[str, Any] = {
    "last_run_sec": None,
    "last_error": "",
    "last_owner": "",
    "last_run_at": "",
}


def _vlog(msg: str) -> None:
    try:
        VISION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with VISION_LOG_PATH.open("a", encoding="utf-8") as lf:
            lf.write(f"[{mc.utc_now_iso()}] {msg}\n")
    except Exception:
        pass


def _record_stats(*, run_sec: float | None = None, error: str = "", owner: str = "") -> None:
    with _STATUS_LOCK:
        if run_sec is not None:
            _LAST_STATS["last_run_sec"] = round(run_sec, 2)
        _LAST_STATS["last_error"] = error
        if owner:
            _LAST_STATS["last_owner"] = owner
        _LAST_STATS["last_run_at"] = mc.utc_now_iso()


def _free_ram_gb() -> float:
    try:
        mem = mc.get_memory_status()
        return round(float(mem.get("free_gb") or 0.0), 2)
    except Exception:
        return -1.0


def _kill_pid_tree(proc: subprocess.Popen | None) -> str:
    return os_compat.kill_pid_tree(proc)


def parse_tolerant_json(raw_text: str) -> Any:
    """
    Parser JSON tollerante:
    - rimuove blocchi `<think>...</think>`
    - rimuove eventuali code fence ```json ... ```
    - estrae il primo oggetto `{...}` o array `[...]` valido
    Solleva `ValueError` se non trova JSON valido.
    """
    txt = str(raw_text or "").strip()
    if not txt:
        raise ValueError("Risposta Vision vuota.")
    # Rimuovi eventuale reasoning <think>...</think>
    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL | re.IGNORECASE).strip()
    # Rimuovi code fences ```json ... ```
    fence = re.search(r"```(?:json)?\s*(.*?)```", txt, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        txt = fence.group(1).strip()

    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        pass

    # Fallback: estrai dall'inizio del primo { o [ fino all'ultimo } o ]
    m_obj = re.search(r"(\{.*\}|\[.*\])", txt, flags=re.DOTALL)
    if m_obj:
        return json.loads(m_obj.group(1))
    raise ValueError(f"Risposta Vision non è JSON valido: {txt[:180]!r}")


def get_vision_status(cfg: dict[str, Any]) -> dict[str, Any]:
    vcfg = (cfg.get("models") or {}).get("vision") or {}
    provider = str(vcfg.get("provider") or "llama_cpp").lower().strip()
    exe = str(vcfg.get("executable") or "").strip()
    model_path = str(vcfg.get("model_path") or "").strip()
    mmproj_path = str(vcfg.get("mmproj_path") or "").strip()
    hf_repo = str(vcfg.get("hf_repo") or "").strip()

    local_model_ok = bool(model_path and Path(model_path).is_file())
    local_mmproj_ok = bool(mmproj_path and Path(mmproj_path).is_file())
    exe_ok = bool(exe and Path(exe).is_file())

    if provider == "llama_cpp":
        if local_model_ok and local_mmproj_ok:
            mode = "local_gguf"
            model_label = Path(model_path).name
            files_found = exe_ok
        elif local_model_ok:
            mode = "local_gguf_no_mmproj"
            model_label = Path(model_path).name
            files_found = False
        elif hf_repo:
            mode = "hf_repo"
            model_label = hf_repo
            files_found = False  # Preferiamo verificare file locali espliciti
        else:
            mode = "unconfigured"
            model_label = ""
            files_found = False
        configured = bool(exe_ok and (local_model_ok or hf_repo))
    else:
        mode = "ollama"
        model_label = str(vcfg.get("model") or "").strip()
        configured = bool(model_label)
        files_found = configured

    with _STATUS_LOCK:
        last_sec = _LAST_STATS["last_run_sec"]
        last_err = _LAST_STATS["last_error"]
        last_at = _LAST_STATS["last_run_at"]

    return {
        "provider": provider,
        "mode": mode,
        "configured": configured,
        "exe_found": exe_ok,
        "model_label": model_label,
        "files_found": files_found,
        "local_model_ok": local_model_ok,
        "local_mmproj_ok": local_mmproj_ok,
        "base_url": str(vcfg.get("base_url") or "http://127.0.0.1:8081"),
        "ctx_size": int(vcfg.get("ctx_size") or 4096),
        "last_run_sec": last_sec,
        "last_error": last_err,
        "last_run_at": last_at,
    }


def run_vision_prompt(
    cfg: dict[str, Any],
    image_b64: str,
    prompt_text: str,
    *,
    owner: str = "vision",
    max_tokens: int = 700,
    temperature: float = 0.15,
) -> tuple[int, dict[str, Any]]:
    """
    Esegue una singola inferenza Vision locale sotto `ModelSemaphore`.
    Restituisce `(http_status, {"ok": bool, "parsed": ..., "model_used": ..., "duration_sec": ..., ...})`.
    """
    status = get_vision_status(cfg)
    vcfg = (cfg.get("models") or {}).get("vision") or {}

    if not status["configured"]:
        hint = "Configura models.vision.model_path + mmproj_path in config.json (usa scripts/download_vision_model.ps1)."
        _record_stats(error="no_vision_model", owner=owner)
        return 200, {"ok": False, "reason": "no_vision_model", "hint": hint}

    if status["provider"] == "llama_cpp" and status["mode"] == "hf_repo" and not status["local_model_ok"]:
        # Non avviare download da GB dentro la chiamata HTTP
        hint = "File GGUF locali non trovati: imposta model_path + mmproj_path in config.json dopo scripts/download_vision_model.ps1."
        _record_stats(error="no_vision_model", owner=owner)
        return 200, {"ok": False, "reason": "no_vision_model", "hint": hint}

    b64_clean = str(image_b64 or "").strip()
    if "," in b64_clean:
        b64_clean = b64_clean.split(",", 1)[1]
    try:
        raw_bytes = base64.b64decode(b64_clean)
    except Exception as exc:
        return 400, {"ok": False, "reason": "invalid_image_base64", "hint": str(exc)}
    if not raw_bytes:
        return 400, {"ok": False, "reason": "empty_image", "hint": "Immagine vuota (0 byte)."}

    fd, tmp_name = tempfile.mkstemp(prefix=f"mai_{owner}_", suffix=".jpg")
    os.close(fd)
    tmp_path = Path(tmp_name)
    proc: subprocess.Popen | None = None
    ram_before = _free_ram_gb()
    ram_during = -1.0
    t_total_0 = time.monotonic()

    try:
        # Iniezione opzionale correzioni apprese da vision_learning (no-op se tabella vuota)
        try:
            import vision_learning as _vl
            _ow = str(owner or "").lower()
            _dom = ""
            if "receipt" in _ow or "scontrino" in _ow:
                _dom = "cucina_receipt"
            elif "armadio" in _ow:
                _dom = "armadio_tag"
            elif "pantry" in _ow or "cucina" in _ow or "dispensa" in _ow:
                _dom = "cucina_pantry"
            if _dom:
                _scon = mc.connect_db(cfg)
                try:
                    _fs = _vl.get_few_shot_corrections_block(_scon, _dom)
                finally:
                    _scon.close()
                if _fs:
                    prompt_text = f"{prompt_text}\n\n{_fs}"
        except Exception:
            pass
        tmp_path.write_bytes(raw_bytes)
        _vlog(f"START owner={owner} model={status['model_label']} mode={status['mode']} img_bytes={len(raw_bytes)} ram_before={ram_before}GB")

        with mc.ModelSemaphore(cfg, owner=owner, profile="fast", timeout_sec=15.0):
            if status["provider"] == "llama_cpp":
                exe = str(vcfg["executable"])
                base_url = str(vcfg.get("base_url") or "http://127.0.0.1:8081").rstrip("/")
                port = base_url.rsplit(":", 1)[-1]
                ctx_size = int(vcfg.get("ctx_size") or 4096)
                threads = int(vcfg.get("threads") or 6)
                startup_to = float(vcfg.get("startup_timeout_sec") or 150)
                infer_to = float(vcfg.get("timeout_sec") or 150)

                cmd = [
                    exe, "serve-child",
                    "--host", "127.0.0.1",
                    "--port", str(port),
                    "-c", str(ctx_size),
                    "--threads", str(threads),
                    "--parallel", "1",
                    "--log-colors", "off",
                ]
                if status["local_model_ok"] and status["local_mmproj_ok"]:
                    cmd += ["-m", str(vcfg["model_path"]), "--mmproj", str(vcfg["mmproj_path"])]
                else:
                    cmd += ["--hf-repo", str(vcfg["hf_repo"]), "--mmproj-auto", "--mmproj-offload"]

                t_boot_0 = time.monotonic()
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    cwd=str(vcfg.get("cwd") or Path(exe).parent),
                    creationflags=WIN_NO_WINDOW,
                )

                ready = False
                deadline = t_boot_0 + startup_to
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError(f"llama.exe serve-child terminato prematuramente (rc={proc.returncode})")
                    if morning_llm._is_url_alive(f"{base_url}/health", timeout=1.0):
                        ready = True
                        break
                    time.sleep(1.0)
                if not ready:
                    raise TimeoutError(f"Cold start Vision superato ({startup_to}s) su {base_url}")

                boot_sec = round(time.monotonic() - t_boot_0, 2)
                ram_during = _free_ram_gb()
                t_inf_0 = time.monotonic()

                payload = {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt_text},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_clean}"}},
                            ],
                        }
                    ],
                    "max_tokens": int(max_tokens),
                    "temperature": float(temperature),
                }
                req = urllib.request.Request(
                    f"{base_url}/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=infer_to) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                raw_content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
                inf_sec = round(time.monotonic() - t_inf_0, 2)
                parsed = parse_tolerant_json(raw_content)
                total_sec = round(time.monotonic() - t_total_0, 2)
                kill_info = _kill_pid_tree(proc)
                proc = None
                time.sleep(0.5)
                ram_after = _free_ram_gb()
                _vlog(
                    f"OK owner={owner} boot={boot_sec}s infer={inf_sec}s total={total_sec}s "
                    f"ram={ram_before}->{ram_during}->{ram_after}GB close={kill_info}"
                )
                _record_stats(run_sec=total_sec, error="", owner=owner)
                return 200, {
                    "ok": True,
                    "model_used": status["model_label"],
                    "parsed": parsed,
                    "boot_sec": boot_sec,
                    "infer_sec": inf_sec,
                    "duration_sec": total_sec,
                    "ram_gb": {"before": ram_before, "during": ram_during, "after": ram_after},
                }

            # Fallback Ollama
            v_url = str(vcfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
            payload_o = {
                "model": status["model_label"],
                "stream": False,
                "keep_alive": "0",
                "messages": [{"role": "user", "content": prompt_text, "images": [b64_clean]}],
            }
            req_o = urllib.request.Request(
                f"{v_url}/api/chat",
                data=json.dumps(payload_o).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_o, timeout=float(vcfg.get("timeout_sec", 90))) as resp:
                data_o = json.loads(resp.read().decode("utf-8", errors="replace"))
            raw_o = ((data_o.get("message") or {}).get("content") or "").strip()
            parsed_o = parse_tolerant_json(raw_o)
            total_sec = round(time.monotonic() - t_total_0, 2)
            _record_stats(run_sec=total_sec, error="", owner=owner)
            return 200, {"ok": True, "model_used": status["model_label"], "parsed": parsed_o, "duration_sec": total_sec}

    except mc.ModelSemaphoreError:
        _record_stats(error="model_busy", owner=owner)
        _vlog(f"BUSY owner={owner}")
        return 429, {"ok": False, "reason": "model_busy", "hint": "Un altro modello locale è attualmente in uso."}
    except Exception as exc:
        total_sec = round(time.monotonic() - t_total_0, 2)
        err_msg = str(exc)
        _record_stats(run_sec=total_sec, error=err_msg, owner=owner)
        _vlog(f"ERR owner={owner} dur={total_sec}s err={err_msg}")
        return 200, {"ok": False, "reason": "vision_error", "hint": err_msg}
    finally:
        if proc is not None:
            k_info = _kill_pid_tree(proc)
            ram_after = _free_ram_gb()
            _vlog(f"CLEANUP owner={owner} close={k_info} ram_after={ram_after}GB")
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
