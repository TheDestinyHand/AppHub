"""
MorningAI v2 — Runner LLM & Whisper isolato.

Principi di sicurezza e modularità:
- Usa ESATTAMENTE `executable`, `base_url`, `alias` e `flags` da config.json.
- Sicurezza processi: termina SOLO il PID avviato da questa istanza
  (`taskkill /PID <pid> /T /F`). Non usa mai `taskkill /IM llama.exe`.
- Se trova un server già attivo su `base_url`, lo riusa senza ucciderlo a fine corsa.
- Controllo preventivo RAM libera + semaforo cross-processo.
- In `dry_run=True` non avvia nessun processo né chiama Ollama/llama.
"""

from __future__ import annotations

import gc
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import morning_core as mc
import os_compat

WIN_NO_WINDOW = os_compat.subprocess_no_window_flag()


def _http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def _is_url_alive(url: str, timeout: float = 2.5) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except Exception:
        return False


def extract_json_object(text: str) -> dict[str, Any] | list[Any] | None:
    """Estrae il primo blocco JSON valido da una risposta LLM."""
    if not text:
        return None
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for start_char, end_char in (("{", "}"), ("[", "]")):
        s = cleaned.find(start_char)
        e = cleaned.rfind(end_char)
        if s != -1 and e > s:
            try:
                return json.loads(cleaned[s : e + 1])
            except json.JSONDecodeError:
                continue
    return None


def _kill_own_pid(proc: subprocess.Popen | int | None) -> None:
    """Termina esclusivamente il PID avviato dal processo corrente (accetta Popen o int)."""
    if proc is None:
        return
    if isinstance(proc, int):
        os_compat.kill_pid_tree(proc)
        return
    if hasattr(proc, "poll") and proc.poll() is not None:
        return
    os_compat.kill_pid_tree(proc)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def check_whisper_availability(cfg: dict[str, Any]) -> dict[str, Any]:
    """Verifica senza errori se Whisper locale (exe o faster-whisper) è pronto."""
    wcfg = cfg.get("models", {}).get("whisper", {})
    if not wcfg.get("enabled", False):
        return {"ready": False, "reason": "disabilitato in config.json", "mode": "off"}

    exe = (wcfg.get("executable") or "").strip()
    model_path = (wcfg.get("model_path") or "").strip()
    if exe and model_path:
        if Path(exe).exists() and Path(model_path).exists():
            return {"ready": True, "mode": "whisper_cpp", "executable": exe, "model_path": model_path}
        return {
            "ready": False,
            "mode": "whisper_cpp",
            "reason": f"file mancanti (exe={Path(exe).exists()}, model={Path(model_path).exists()})",
        }

    try:
        import faster_whisper  # type: ignore  # noqa: F401
        return {"ready": True, "mode": "faster_whisper"}
    except ImportError:
        return {
            "ready": False,
            "mode": "missing",
            "reason": "imposta models.whisper.executable/model_path (whisper.cpp) oppure installa faster-whisper",
        }


def _decode_audio_16k_mono(audio_path: Path):
    """
    Decodifica qualsiasi formato (.webm/.m4a/.ogg/.wav/.mp3) in array float32 mono 16kHz
    tramite PyAV senza passare `metadata_errors` (incompatibile con PyAV recente su Python 3.14).
    """
    import av  # type: ignore
    import numpy as np  # type: ignore

    resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
    chunks = []
    with av.open(str(audio_path), mode="r") as container:
        audio_stream = next((s for s in container.streams if s.type == "audio"), None)
        if audio_stream is None:
            return np.zeros(0, dtype=np.float32)
        for frame in container.decode(audio_stream):
            for rframe in resampler.resample(frame):
                arr = rframe.to_ndarray()
                if arr.ndim > 1:
                    arr = arr[0]
                chunks.append(arr.astype(np.float32, copy=False))
        for rframe in resampler.resample(None):
            arr = rframe.to_ndarray()
            if arr.ndim > 1:
                arr = arr[0]
            chunks.append(arr.astype(np.float32, copy=False))
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


_WHISPER_LOCK = threading.Lock()
_WHISPER_WARM_CACHE: dict[str, Any] = {"model": None, "key": None, "expires_at": 0.0}


def transcribe_audio_file(cfg: dict[str, Any], audio_path: Path, dry_run: bool = False) -> str | None:
    """
    Trascrizione vocale offline su CPU. Serializzata con `_WHISPER_LOCK` per evitare
    due istanze Whisper contemporanee in RAM. Con `models.whisper.keep_warm_sec` = 0 (default)
    rilascia immediatamente il modello (`del model; gc.collect()`).
    """
    if dry_run:
        return None
    status = check_whisper_availability(cfg)
    if not status.get("ready"):
        return None

    wcfg = cfg.get("models", {}).get("whisper", {})
    lang = wcfg.get("language", "it")
    threads = int(wcfg.get("threads", 6))
    keep_warm_sec = max(0.0, float(wcfg.get("keep_warm_sec", 0) or 0))

    with _WHISPER_LOCK:
        if status["mode"] == "whisper_cpp":
            cmd = [
                status["executable"],
                "-m", status["model_path"],
                "-f", str(audio_path),
                "-l", lang,
                "-t", str(threads),
                "-nt",
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=WIN_NO_WINDOW,
            )
            try:
                out, _ = proc.communicate(timeout=180)
                return out.strip() or None
            except subprocess.TimeoutExpired:
                _kill_own_pid(proc)
                return None

        if status["mode"] == "faster_whisper":
            from faster_whisper import WhisperModel  # type: ignore
            audio_np = _decode_audio_16k_mono(audio_path)
            if len(audio_np) == 0:
                return ""
            compute_type = wcfg.get("compute_type", "int8")
            model_size = str(wcfg.get("model_size", "small") or "small")
            cache_key = (model_size, compute_type, threads)
            now_mono = time.monotonic()

            model = None
            if keep_warm_sec > 0 and _WHISPER_WARM_CACHE["model"] is not None:
                if _WHISPER_WARM_CACHE["key"] == cache_key and now_mono < _WHISPER_WARM_CACHE["expires_at"]:
                    model = _WHISPER_WARM_CACHE["model"]
                else:
                    _WHISPER_WARM_CACHE["model"] = None
                    _WHISPER_WARM_CACHE["key"] = None
                    _WHISPER_WARM_CACHE["expires_at"] = 0.0
                    gc.collect()

            if model is None:
                model = WhisperModel(
                    model_size,
                    device="cpu",
                    compute_type=compute_type,
                    cpu_threads=threads,
                )

            try:
                segments, _ = model.transcribe(
                    audio_np,
                    language=lang,
                    vad_filter=False,
                    beam_size=1,
                )
                return " ".join(s.text.strip() for s in segments if s.text).strip() or ""
            finally:
                if keep_warm_sec > 0:
                    _WHISPER_WARM_CACHE["model"] = model
                    _WHISPER_WARM_CACHE["key"] = cache_key
                    _WHISPER_WARM_CACHE["expires_at"] = time.monotonic() + keep_warm_sec
                else:
                    _WHISPER_WARM_CACHE["model"] = None
                    _WHISPER_WARM_CACHE["key"] = None
                    _WHISPER_WARM_CACHE["expires_at"] = 0.0
                    del model
                    gc.collect()
    return None


class LLMRunner:
    """
    Gestore unico per chiamate deterministiche verso:
    - `fast`: Ollama (`mimo-v2.6:9b`)
    - `deep`: `llama.exe` (`Qwen4-35B-A3B` via config.json invariato)
    """

    def __init__(self, cfg: dict[str, Any], conn, dry_run: bool = False):
        self.cfg = cfg
        self.conn = conn
        self.dry_run = dry_run
        self._llama_proc: subprocess.Popen | None = None
        self._owns_llama_proc = False
        self._fast_proc: subprocess.Popen | None = None
        self._owns_fast_proc = False
        self.last_error: str = ""
        self._log_file = mc.resolve_path(cfg["models"]["deep"].get("log_file", "logs/llama.log"))
        self._log_file.parent.mkdir(parents=True, exist_ok=True)
        self._log_fh = None
        self._fast_log_fh = None

    def _log_run(
        self,
        *,
        model_name: str,
        profile: str,
        task: str,
        duration_sec: float,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        prefill_tps: float | None = None,
        decode_tps: float | None = None,
    ) -> None:
        mem = mc.get_memory_status()
        self.conn.execute(
            """
            INSERT INTO llama_runs(
                model_name, profile, task, prefill_tps, decode_tps,
                prompt_tokens, output_tokens, duration_sec, free_ram_gb, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                model_name,
                profile,
                task,
                prefill_tps,
                decode_tps,
                prompt_tokens,
                output_tokens,
                round(duration_sec, 3),
                mem.get("free_gb"),
                mc.utc_now_iso(),
            ),
        )
        self.conn.commit()

    def ensure_deep_server(self) -> tuple[bool, str]:
        if self.dry_run:
            return False, "dry_run"

        dcfg = self.cfg["models"]["deep"]
        base_url = dcfg["base_url"].rstrip("/")

        # Se è già attivo (es. avviato manualmente dall'utente), NON lo toccheremo in chiusura
        if _is_url_alive(f"{base_url}/health") or _is_url_alive(f"{base_url}/v1/models"):
            self._owns_llama_proc = False
            return True, "reused_existing"

        ok_ram, mem, req_gb = mc.can_run_model(self.cfg, "deep")
        if not ok_ram:
            return False, f"RAM libera insufficiente: {mem['free_gb']} GB < {req_gb} GB"

        exe = dcfg["executable"]
        if not Path(exe).exists():
            return False, f"eseguibile non trovato: {exe}"

        cwd = dcfg.get("cwd") or str(Path(exe).parent)
        flags = list(dcfg.get("flags", []))
        # Usa la forma serve-child con i flag esatti di config.json (senza alterare --hf-repo)
        cmd = [exe, "serve-child", *flags]
        hf_repo = dcfg.get("hf_repo")
        if hf_repo and "--hf-repo" not in flags:
            cmd.extend(["--hf-repo", hf_repo])

        self._log_fh = self._log_file.open("a", encoding="utf-8")
        self._llama_proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=self._log_fh,
            stderr=subprocess.STDOUT,
            creationflags=WIN_NO_WINDOW,
        )
        self._owns_llama_proc = True

        timeout = float(dcfg.get("startup_timeout_sec", 120))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._llama_proc.poll() is not None:
                return False, f"llama.exe terminato prematuramente (exit={self._llama_proc.returncode})"
            if _is_url_alive(f"{base_url}/health") or _is_url_alive(f"{base_url}/v1/models"):
                return True, f"started_pid_{self._llama_proc.pid}"
            time.sleep(1.5)

        self.shutdown_deep_server()
        return False, "timeout avvio llama.exe"

    def ensure_fast_llama_server(self) -> tuple[bool, str]:
        if self.dry_run:
            return False, "dry_run"
        fcfg = self.cfg["models"]["fast"]
        base_url = str(fcfg.get("base_url") or "http://127.0.0.1:8082").rstrip("/")
        if _is_url_alive(f"{base_url}/health") or _is_url_alive(f"{base_url}/v1/models"):
            self._owns_fast_proc = False
            return True, "reused_existing"

        ok_ram, mem, req_gb = mc.can_run_model(self.cfg, "fast")
        free_gb = float(mem.get("free_gb") or 0.0)
        exe = str(fcfg.get("executable") or self.cfg.get("models", {}).get("deep", {}).get("executable") or "").strip()
        model_path = str(fcfg.get("model_path") or "").strip()
        self.selected_model_name = str(fcfg.get("name") or (Path(model_path).name if model_path else ""))
        self.used_ram_fallback = False

        if not ok_ram:
            fallbacks = self.cfg.get("models", {}).get("fast_fallbacks") or []
            chosen_fb = None
            for fb in fallbacks:
                if not isinstance(fb, dict):
                    continue
                fb_path = str(fb.get("model_path") or "").strip()
                fb_min = float(fb.get("min_free_ram_gb") or 0.0)
                if fb_path and Path(fb_path).exists() and free_gb >= fb_min:
                    chosen_fb = fb
                    break
            if chosen_fb is not None:
                model_path = str(chosen_fb["model_path"]).strip()
                self.selected_model_name = str(chosen_fb.get("name") or Path(model_path).name)
                self.used_ram_fallback = True
                self.last_ram_note = f"[RAM_FALLBACK] Scelto {self.selected_model_name} ({free_gb} GB liberi)"
            else:
                if fallbacks:
                    return False, f"RAM insufficiente per tutti i modelli configurati ({free_gb} GB liberi, richiesti {req_gb} GB per {self.selected_model_name})"
                return False, f"RAM libera insufficiente: {free_gb} GB < {req_gb} GB"
        if not exe or not Path(exe).exists():
            return False, f"eseguibile llama.exe non trovato: {exe}"
        if not model_path or not Path(model_path).exists():
            return False, f"modello fast GGUF non trovato: {model_path}"

        # Assicura che l'eventuale processo deep avviato da noi sia spento prima di avviare fast
        if self._owns_llama_proc:
            self.shutdown_deep_server()

        cwd = fcfg.get("cwd") or str(Path(exe).parent)
        flags = list(fcfg.get("flags") or [
            "--host", "127.0.0.1",
            "--port", str(base_url.split(":")[-1].split("/")[0] or "8082"),
            "--log-colors", "off",
            "--no-mmproj-auto",
            "--ctx-size", str(int(fcfg.get("num_ctx", 8192))),
            "--threads", str(int(fcfg.get("threads", 6))),
            "--parallel", "1",
            "--flash-attn", "on",
        ])
        cmd = [exe, "serve-child", *flags, "-m", model_path]
        fast_log = mc.resolve_path(fcfg.get("log_file", "logs/llama_fast.log"))
        fast_log.parent.mkdir(parents=True, exist_ok=True)
        self._fast_log_fh = fast_log.open("a", encoding="utf-8")
        self._fast_proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=self._fast_log_fh,
            stderr=subprocess.STDOUT,
            creationflags=WIN_NO_WINDOW,
        )
        self._owns_fast_proc = True
        timeout = float(fcfg.get("startup_timeout_sec", 90))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._fast_proc.poll() is not None:
                return False, f"llama.exe fast terminato prematuramente (exit={self._fast_proc.returncode})"
            if _is_url_alive(f"{base_url}/health") or _is_url_alive(f"{base_url}/v1/models"):
                return True, f"started_pid_{self._fast_proc.pid}"
            time.sleep(1.0)
        self.shutdown_fast_server()
        return False, "timeout avvio llama.exe fast"

    def shutdown_fast_server(self, proc_or_pid: subprocess.Popen | int | None = None) -> None:
        if proc_or_pid is not None:
            _kill_own_pid(proc_or_pid)
            return
        if self._owns_fast_proc and self._fast_proc is not None:
            _kill_own_pid(self._fast_proc)
            self._fast_proc = None
            self._owns_fast_proc = False
        if self._fast_log_fh is not None:
            try:
                self._fast_log_fh.close()
            except Exception:
                pass
            self._fast_log_fh = None

    def shutdown_deep_server(self) -> None:
        if self._owns_llama_proc and self._llama_proc is not None:
            _kill_own_pid(self._llama_proc)
            self._llama_proc = None
            self._owns_llama_proc = False
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None

    def chat(
        self,
        *,
        profile: str,
        system: str,
        prompt: str,
        task: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> str | None:
        """Esegue una singola chiamata batch deterministica; ritorna None in dry_run o errore."""
        if self.dry_run:
            self.last_error = "dry_run"
            return None
        self.last_error = ""

        if profile == "fast":
            fcfg = self.cfg["models"]["fast"]
            f_provider = str(fcfg.get("provider") or "ollama").strip().lower()
            if f_provider in ("llama_cpp", "llama_service"):
                ok, reason = self.ensure_fast_llama_server()
                if not ok:
                    self.last_error = f"llama.exe fast non avviato: {reason}"
                    return None
                url = f"{fcfg['base_url'].rstrip('/')}/v1/chat/completions"
                t0 = time.monotonic()
                payload = {
                    "model": fcfg.get("name") or "fast-local",
                    "temperature": temperature,
                    "max_tokens": max(int(max_tokens), 512),
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                }
                try:
                    resp = _http_json(url, payload, timeout=float(fcfg.get("timeout_sec", 120)))
                except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                    self.last_error = f"llama.exe fast errore su {url}: {exc}"
                    return None
                dur = time.monotonic() - t0
                usage = resp.get("usage") or {}
                timings = resp.get("timings") or {}
                self._log_run(
                    model_name=str(fcfg.get("name") or "mimo-v2.6-9b.gguf"),
                    profile="fast",
                    task=task,
                    duration_sec=dur,
                    prompt_tokens=usage.get("prompt_tokens"),
                    output_tokens=usage.get("completion_tokens"),
                    prefill_tps=timings.get("prompt_per_second"),
                    decode_tps=timings.get("predicted_per_second"),
                )
                choices = resp.get("choices") or []
                if not choices:
                    self.last_error = "llama.exe fast risposta senza choices"
                    return None
                msg = choices[0].get("message") or {}
                content = (msg.get("content") or msg.get("reasoning_content") or "").strip()
                if not content:
                    self.last_error = "llama.exe fast content vuoto"
                    return None
                return content

            ok_ram, mem, req_gb = mc.can_run_model(self.cfg, "fast")
            if not ok_ram:
                self.last_error = f"RAM libera insufficiente per fast ({mem['free_gb']}GB < {req_gb}GB)"
                return None
            t0 = time.monotonic()
            url = f"{fcfg['base_url'].rstrip('/')}/api/chat"
            payload = {
                "model": fcfg["name"],
                "stream": False,
                "options": {
                    "num_ctx": int(fcfg.get("num_ctx", 65536)),
                    "temperature": temperature,
                    "num_predict": max_tokens,
                },
                "keep_alive": fcfg.get("keep_alive", "5m"),
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            }
            try:
                resp = _http_json(
                    url,
                    payload,
                    timeout=float(fcfg.get("timeout_sec", 120)),
                )
            except urllib.error.HTTPError as exc:
                self.last_error = f"Ollama HTTP {exc.code} su {url}"
                return None
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                self.last_error = f"Ollama non raggiungibile su {url}: {exc}"
                return None
            dur = time.monotonic() - t0
            p_tok = resp.get("prompt_eval_count")
            o_tok = resp.get("eval_count")
            p_dur = resp.get("prompt_eval_duration") or 0
            o_dur = resp.get("eval_duration") or 0
            p_tps = round(p_tok / (p_dur / 1e9), 2) if p_tok and p_dur > 0 else None
            o_tps = round(o_tok / (o_dur / 1e9), 2) if o_tok and o_dur > 0 else None
            self._log_run(
                model_name=fcfg["name"],
                profile="fast",
                task=task,
                duration_sec=dur,
                prompt_tokens=p_tok,
                output_tokens=o_tok,
                prefill_tps=p_tps,
                decode_tps=o_tps,
            )
            content = ((resp.get("message") or {}).get("content") or "").strip()
            if not content:
                self.last_error = f"Ollama ha risposto con content vuoto (model={fcfg['name']})"
                return None
            return content

        if profile == "deep":
            ok, reason = self.ensure_deep_server()
            if not ok:
                self.last_error = f"llama.exe non avviato: {reason}"
                return None
            dcfg = self.cfg["models"]["deep"]
            url = f"{dcfg['base_url'].rstrip('/')}/v1/chat/completions"
            t0 = time.monotonic()
            # Budget generoso per modelli con reasoning (--reasoning-effort low) per evitare risposte troncate
            eff_max_tokens = max(int(max_tokens), 1800)
            payload = {
                "model": dcfg.get("alias", "unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL"),
                "temperature": temperature,
                "max_tokens": eff_max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            }
            try:
                resp = _http_json(
                    url,
                    payload,
                    timeout=float(dcfg.get("request_timeout_sec", 300)),
                )
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:200]
                except Exception:
                    pass
                self.last_error = f"llama.exe HTTP {exc.code} su {url}: {err_body}"
                return None
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                self.last_error = f"llama.exe errore connessione su {url}: {exc}"
                return None
            dur = time.monotonic() - t0
            usage = resp.get("usage") or {}
            timings = resp.get("timings") or {}
            self._log_run(
                model_name=dcfg.get("alias", "Qwen4-35B-A3B"),
                profile="deep",
                task=task,
                duration_sec=dur,
                prompt_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                prefill_tps=timings.get("prompt_per_second"),
                decode_tps=timings.get("predicted_per_second"),
            )
            choices = resp.get("choices") or []
            if not choices:
                self.last_error = f"llama.exe risposta senza choices su {url}"
                return None
            msg = choices[0].get("message") or {}
            content = (msg.get("content") or "").strip()
            if not content:
                # Fallback pulito se il modello ha messo il testo in reasoning_content
                content = (msg.get("reasoning_content") or "").strip()
            if not content:
                self.last_error = f"llama.exe content vuoto (finish_reason={choices[0].get('finish_reason')})"
                return None
            # Rete di sicurezza: se finish_reason=='length', chiudi pulito all'ultima frase completa
            if choices[0].get("finish_reason") == "length" and content[-1] not in ".!?":
                last_end = max(content.rfind("."), content.rfind("!"), content.rfind("?"))
                if last_end > len(content) // 2:
                    content = content[: last_end + 1].strip()
            return content

        self.last_error = f"Profilo LLM non valido: {profile}"
        return None

    def close(self) -> None:
        self.shutdown_fast_server()
        self.shutdown_deep_server()
