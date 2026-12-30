#!/usr/bin/env python3
"""
MorningAI — Proxy lazy PID-only per llama-server (Termux Android / Linux / macOS / Windows).
- Zero dipendenze esterne (solo Python 3 stdlib).
- Supporta testo, Vision (image_url data URL) e logprobs / top_logprobs / n_probs.
- NON usa MAI `--sleep-idle-seconds` (CVE-2026-43631): gestisce l'idle unload
  chiudendo esclusivamente il proprio PID figlio con lock + contatore `in_flight`.
- Non uccide mai un processo esterno già in ascolto su `--upstream-port`.
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def _log(tag: str, msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] [{tag}] {msg}", flush=True)


def _is_loopback(host: str) -> bool:
    h = (host or "").strip().lower()
    return h in ("127.0.0.1", "localhost", "::1")


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _kill_pid_tree(pid: int, proc: subprocess.Popen[Any] | None = None) -> None:
    """Termina solo il PID gestito da questo processo (mai kill generici per nome)."""
    if pid <= 0:
        return
    if os.name == "nt":
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
                return
            except subprocess.TimeoutExpired:
                pass
            except Exception:
                pass
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=False,
            )
        except Exception:
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
    else:
        try:
            if hasattr(os, "killpg"):
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            else:
                os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        except Exception:
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        if proc is not None:
            try:
                proc.wait(timeout=5)
                return
            except subprocess.TimeoutExpired:
                pass
        try:
            if hasattr(os, "killpg"):
                os.killpg(os.getpgid(pid), signal.SIGKILL)
            else:
                os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
        if proc is not None:
            try:
                proc.wait(timeout=2)
            except Exception:
                pass


# Subprocess mock inline per `--mock-echo` (zero file extra richiesti).
_MOCK_SERVER_CODE = r"""
import json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = int(sys.argv[1])
model_name = sys.argv[2]
supports_vision = sys.argv[3] == "1"

class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return
    def _send_json(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path.startswith("/health"):
            return self._send_json(200, {"status": "ok", "model": model_name})
        if self.path.startswith("/v1/models"):
            return self._send_json(200, {"object": "list", "data": [{"id": model_name, "object": "model"}]})
        return self._send_json(404, {"error": "not_found"})
    def do_POST(self):
        if self.path.startswith("/v1/chat/completions"):
            ln = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(ln) if ln > 0 else b"{}"
            req = json.loads(raw.decode("utf-8", errors="replace"))
            msgs = req.get("messages") or []
            has_img = False
            last_text = ""
            for m in msgs:
                c = m.get("content")
                if isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict):
                            if part.get("type") == "image_url":
                                has_img = True
                            elif part.get("type") == "text":
                                last_text = str(part.get("text") or "")
                elif isinstance(c, str):
                    last_text = c
            if has_img:
                reply = json.dumps({
                    "mock": True,
                    "vision": supports_vision,
                    "items": ["oggetto_mock"],
                    "note": last_text[:80]
                }, ensure_ascii=False)
            else:
                reply = f"[mock-echo] {last_text[:180]}"
            choice = {
                "index": 0,
                "message": {"role": "assistant", "content": reply},
                "finish_reason": "stop",
            }
            if req.get("logprobs"):
                choice["logprobs"] = {
                    "content": [{
                        "token": "mock",
                        "logprob": -0.05,
                        "top_logprobs": [{"token": "mock", "logprob": -0.05}],
                    }]
                }
            return self._send_json(200, {
                "id": "chatcmpl-mock",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": req.get("model") or model_name,
                "choices": [choice],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            })
        return self._send_json(404, {"error": "not_found"})

ThreadingHTTPServer(("127.0.0.1", port), MockHandler).serve_forever()
"""


class OnDemandManager:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self.proc: subprocess.Popen[Any] | None = None
        self.managed_pid: int = 0
        self.status: str = "idle"  # idle | starting | running
        self.in_flight: int = 0
        self.last_activity: float = time.monotonic()
        self.supports_vision: bool = bool(args.mmproj) or (args.mock_echo and bool(args.mmproj))
        if args.mock_echo:
            self.supports_vision = True if not args.no_mock_vision else False
        self.active_model_path: str = str(Path(args.model).resolve()) if args.model else ""
        self.models_dir: Path | None = Path(args.models_dir).expanduser().resolve() if args.models_dir else None
        initial_models = self.list_models()
        if args.model:
            self.model_label = Path(args.model).name
        elif initial_models:
            self.model_label = initial_models[0]["id"]
            self.active_model_path = initial_models[0]["path"]
        else:
            self.model_label = "mock-echo-model" if args.mock_echo else "unknown"
        self._stop_event = threading.Event()
        self._reaper = threading.Thread(target=self._reaper_loop, daemon=True)
        self._reaper.start()

    def list_models(self) -> list[dict[str, str]]:
        """Scansiona *.gguf in --models-dir (escludendo *mmproj*) senza avviare nessun processo."""
        if self.models_dir and self.models_dir.is_dir():
            found: list[dict[str, str]] = []
            for p in sorted(self.models_dir.glob("*.gguf")):
                if not p.is_file():
                    continue
                if "mmproj" in p.name.lower():
                    continue
                found.append({"id": p.name, "path": str(p.resolve())})
            if found:
                return found
        if self.args.model:
            mp = Path(self.args.model)
            return [{"id": mp.name, "path": str(mp.resolve())}]
        if self.args.mock_echo:
            return [{"id": "mock-echo-model", "path": ""}]
        return []

    def resolve_model(self, requested_id: str) -> tuple[str, str]:
        req = (requested_id or "").strip()
        models = self.list_models()
        if not models:
            return self.model_label, self.active_model_path
        if req:
            for m in models:
                if m["id"] == req or m["id"].lower() == req.lower() or Path(m["id"]).stem.lower() == req.lower():
                    return m["id"], m["path"]
        # Se già caricato e ancora valido, tienilo
        for m in models:
            if m["id"] == self.model_label:
                return m["id"], m["path"]
        return models[0]["id"], models[0]["path"]

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            self._sync_proc_locked()
            idle_sec = round(max(0.0, time.monotonic() - self.last_activity), 1)
            return {
                "ok": True,
                "status": self.status,
                "in_flight": self.in_flight,
                "idle_sec": idle_sec,
                "idle_timeout_sec": self.args.idle_timeout,
                "model": self.model_label,
                "supports_vision": self.supports_vision,
                "managed_pid": self.managed_pid or None,
            }

    def _sync_proc_locked(self) -> None:
        if self.proc is not None and self.proc.poll() is not None:
            self.proc = None
            self.managed_pid = 0
            if self.status != "idle":
                self.status = "idle"

    def _build_cmd(self) -> list[str]:
        a = self.args
        if a.mock_echo:
            return [
                sys.executable,
                "-c",
                _MOCK_SERVER_CODE,
                str(a.upstream_port),
                self.model_label,
                "1" if self.supports_vision else "0",
            ]
        cmd = [
            a.llama_bin,
            "-m",
            self.active_model_path or a.model,
            "--host",
            "127.0.0.1",
            "--port",
            str(a.upstream_port),
            "-c",
            str(a.ctx_size),
        ]
        if a.mmproj:
            cmd += ["--mmproj", a.mmproj]
        if a.threads and a.threads > 0:
            cmd += ["-t", str(a.threads)]
        if a.extra_args:
            cmd += shlex.split(a.extra_args, posix=(os.name != "nt"))
        return cmd

    def _wait_upstream_ready(self, timeout_sec: float) -> bool:
        deadline = time.monotonic() + timeout_sec
        url = f"http://127.0.0.1:{self.args.upstream_port}/health"
        while time.monotonic() < deadline:
            with self.lock:
                if self.proc is not None and self.proc.poll() is not None:
                    return False
            try:
                with urllib.request.urlopen(url, timeout=1.5) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def ensure_running(self, requested_model: str = "") -> tuple[bool, str]:
        with self._lifecycle_lock:
            target_label, target_path = self.resolve_model(requested_model)
            with self.lock:
                self._sync_proc_locked()
                need_switch = (
                    self.status == "running"
                    and self.proc is not None
                    and target_label != self.model_label
                )
            if need_switch:
                _log("SWITCH", f"Cambio modello: {self.model_label} -> {target_label}")
                self._stop_managed_unlocked("MODEL_SWITCH")

            with self.lock:
                self._sync_proc_locked()
                if self.status == "running" and self.proc is not None:
                    return True, ""
                if _port_open("127.0.0.1", self.args.upstream_port) and self.proc is None:
                    return (
                        False,
                        f"Porta upstream 127.0.0.1:{self.args.upstream_port} già occupata da un processo esterno (non gestito).",
                    )
                self.model_label = target_label
                self.active_model_path = target_path
                cmd = self._build_cmd()
                self.status = "starting"
                t0 = time.monotonic()
                popen_kwargs: dict[str, Any] = {
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                }
                if os.name == "nt":
                    popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                else:
                    popen_kwargs["start_new_session"] = True
                try:
                    self.proc = subprocess.Popen(cmd, **popen_kwargs)
                    self.managed_pid = int(self.proc.pid)
                except Exception as exc:
                    self.proc = None
                    self.managed_pid = 0
                    self.status = "idle"
                    return False, f"Impossibile avviare upstream: {exc}"
                pid_started = self.managed_pid

            _log("BOOT", f"Avvio PID {pid_started} ({self.model_label}) su 127.0.0.1:{self.args.upstream_port}")
            ready = self._wait_upstream_ready(float(self.args.startup_timeout))
            elapsed = time.monotonic() - t0
            if not ready:
                self._stop_managed_unlocked("BOOT_FAILED")
                return False, f"Timeout avvio upstream dopo {elapsed:.1f}s"

            with self.lock:
                self.status = "running"
                self.last_activity = time.monotonic()
            _log("BOOT", f"Pronto PID {pid_started} in {elapsed:.2f}s (vision={self.supports_vision})")
            return True, ""

    def _stop_managed_unlocked(self, reason: str = "MANUAL_UNLOAD") -> dict[str, Any]:
        with self.lock:
            self._sync_proc_locked()
            proc = self.proc
            pid = self.managed_pid
            if proc is None or pid <= 0:
                self.status = "idle"
                return {"ok": True, "unloaded": False, "status": "idle", "reason": "already_idle"}
            if self.in_flight > 0 and reason in ("MANUAL_UNLOAD", "IDLE_UNLOAD"):
                return {
                    "ok": False,
                    "unloaded": False,
                    "status": self.status,
                    "reason": "busy",
                    "in_flight": self.in_flight,
                }
            self.status = "stopping"

        t0 = time.monotonic()
        _kill_pid_tree(pid, proc)
        # Attendi brevemente il rilascio della porta loopback
        wait_end = time.monotonic() + 2.0
        while time.monotonic() < wait_end and _port_open("127.0.0.1", self.args.upstream_port, timeout=0.1):
            time.sleep(0.05)
        elapsed = time.monotonic() - t0

        with self.lock:
            self.proc = None
            self.managed_pid = 0
            self.status = "idle"
            self.last_activity = time.monotonic()
        _log(reason, f"Scaricato PID {pid} dalla RAM in {elapsed:.2f}s")
        return {"ok": True, "unloaded": True, "pid": pid, "status": "idle", "elapsed_s": round(elapsed, 2)}

    def stop_managed(self, reason: str = "MANUAL_UNLOAD") -> dict[str, Any]:
        with self._lifecycle_lock:
            return self._stop_managed_unlocked(reason)

    def _reaper_loop(self) -> None:
        while not self._stop_event.wait(0.5):
            should_unload = False
            with self.lock:
                self._sync_proc_locked()
                if self.status == "running" and self.proc is not None and self.in_flight == 0:
                    if (time.monotonic() - self.last_activity) >= float(self.args.idle_timeout):
                        should_unload = True
            if should_unload:
                self.stop_managed("IDLE_UNLOAD")

    def begin_request(self) -> None:
        with self.lock:
            self.in_flight += 1
            self.last_activity = time.monotonic()

    def end_request(self) -> None:
        with self.lock:
            self.in_flight = max(0, self.in_flight - 1)
            self.last_activity = time.monotonic()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.stop_managed("SHUTDOWN")


def _has_image_url(payload: dict[str, Any]) -> bool:
    for m in payload.get("messages") or []:
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


def make_handler(manager: OnDemandManager, args: argparse.Namespace) -> type[BaseHTTPRequestHandler]:
    cors_origins = list(args.cors_origin or [])
    allow_all_cors = "*" in cors_origins
    api_key = (args.api_key or "").strip()
    max_body_bytes = int(args.max_body_mb * 1024 * 1024)

    class ProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *msg_args: Any) -> None:
            return

        def _apply_cors(self) -> None:
            if not cors_origins:
                return
            origin = self.headers.get("Origin") or ""
            if allow_all_cors:
                self.send_header("Access-Control-Allow-Origin", "*")
            elif origin in cors_origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

        def _send_json(self, code: int, obj: Any) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._apply_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _check_auth(self) -> bool:
            if not api_key:
                return True
            auth = self.headers.get("Authorization") or ""
            if auth == f"Bearer {api_key}":
                return True
            self._send_json(401, {"error": {"message": "Unauthorized: valid Bearer token required", "type": "auth_error"}})
            return False

        def do_OPTIONS(self) -> None:
            if not cors_origins:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(204)
            self._apply_cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/health":
                return self._send_json(200, manager.snapshot())
            if path == "/v1/models":
                if not self._check_auth():
                    return
                models = manager.list_models()
                return self._send_json(
                    200,
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": m["id"],
                                "object": "model",
                                "owned_by": "termux-ondemand",
                                "supports_vision": manager.supports_vision,
                            }
                            for m in models
                        ],
                    },
                )
            return self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/unload":
                if not self._check_auth():
                    return
                res = manager.stop_managed("MANUAL_UNLOAD")
                code = 200 if res.get("ok") else 409
                return self._send_json(code, res)

            if path != "/v1/chat/completions":
                return self._send_json(404, {"error": "not_found"})

            if not self._check_auth():
                return

            try:
                content_len = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return self._send_json(400, {"error": "invalid_content_length"})
            if content_len > max_body_bytes:
                return self._send_json(
                    413,
                    {"error": f"Payload troppo grande ({content_len} byte > max {max_body_bytes} byte)."},
                )

            raw = self.rfile.read(content_len) if content_len > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                return self._send_json(400, {"error": "invalid_json"})
            if not isinstance(payload, dict):
                return self._send_json(400, {"error": "json_object_required"})

            is_vision = _has_image_url(payload)
            if is_vision and not manager.supports_vision:
                return self._send_json(
                    400,
                    {"error": "vision_not_enabled", "message": "Avvia il proxy con --mmproj per abilitare Vision."},
                )

            # Forza stream: false per proxy deterministico e gestione in_flight sicura
            payload["stream"] = False
            out_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            manager.begin_request()
            requested_model = str(payload.get("model") or "").strip()
            t0 = time.monotonic()
            try:
                ok, err = manager.ensure_running(requested_model)
                if not ok:
                    return self._send_json(503, {"error": "upstream_unavailable", "message": err})

                upstream_url = f"http://127.0.0.1:{args.upstream_port}/v1/chat/completions"
                req = urllib.request.Request(
                    upstream_url,
                    data=out_bytes,
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=180) as resp:
                    resp_body = resp.read()
                    status = resp.status
                elapsed = time.monotonic() - t0
                _log("VISION_INFER" if is_vision else "INFER", f"HTTP {status} in {elapsed:.2f}s ({len(out_bytes)}B -> {len(resp_body)}B)")
                self.send_response(status)
                self._apply_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                self.wfile.write(resp_body)
            except urllib.error.HTTPError as he:
                body = he.read() or b"{}"
                elapsed = time.monotonic() - t0
                _log("VISION_INFER" if is_vision else "INFER", f"Upstream HTTP {he.code} in {elapsed:.2f}s")
                self.send_response(he.code)
                self._apply_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:
                elapsed = time.monotonic() - t0
                _log("INFER_ERR", f"Errore dopo {elapsed:.2f}s: {exc}")
                self._send_json(502, {"error": "upstream_error", "message": str(exc)})
            finally:
                manager.end_request()

    return ProxyHandler


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Proxy lazy PID-only per llama-server (testo + vision + logprobs)")
    ap.add_argument("--host", default="127.0.0.1", help="Host di ascolto (default sicuro: 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8082, help="Porta esposta dal proxy (default: 8082)")
    ap.add_argument("--upstream-port", type=int, default=18082, help="Porta interna llama-server (default: 18082)")
    ap.add_argument("--llama-bin", default="llama-server", help="Binario llama-server (default: llama-server)")
    ap.add_argument("--model", default="", help="Percorso file modello .gguf (richiesto senza --models-dir o --mock-echo)")
    ap.add_argument("--models-dir", default="", help="Directory contenente file *.gguf selezionabili dinamicamente da AppHub")
    ap.add_argument("--mmproj", default="", help="Percorso opzionale projector Vision (.gguf)")
    ap.add_argument("--ctx-size", type=int, default=4096, help="Context size -c (default: 4096)")
    ap.add_argument("--threads", type=int, default=0, help="Thread CPU -t (0 = auto)")
    ap.add_argument("--extra-args", default="", help="Argomenti aggiuntivi per llama-server")
    ap.add_argument("--max-body-mb", type=float, default=6.0, help="Limite massimo payload POST in MB (default: 6)")
    ap.add_argument("--idle-timeout", type=int, default=90, help="Secondi di inattività prima di scaricare il PID (default: 90)")
    ap.add_argument("--startup-timeout", type=int, default=90, help="Timeout avvio upstream in secondi (default: 90)")
    ap.add_argument("--api-key", default="", help="Bearer token opzionale richiesto su /v1/* e /unload")
    ap.add_argument("--cors-origin", action="append", default=[], help="Origine CORS consentita (ripetibile, o * con warning)")
    ap.add_argument("--mock-echo", action="store_true", help="Avvia un subprocess mock al posto di llama-server")
    ap.add_argument("--no-mock-vision", action="store_true", help="Disabilita supports_vision in modalità --mock-echo")
    args = ap.parse_args(argv)
    if not args.mock_echo and not args.model and not args.models_dir:
        ap.error("--model o --models-dir è obbligatorio quando non si usa --mock-echo")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not _is_loopback(args.host):
        _log("WARN", f"Bind su host non-loopback ({args.host}). Proteggi la porta con --api-key e rete fidata!")
    if "*" in (args.cors_origin or []):
        _log("WARN", "CORS wildcard '*' abilitato: usalo solo in locale/test.")
    if args.mmproj and not args.mock_echo and not Path(args.mmproj).is_file():
        _log("WARN", f"File --mmproj non trovato: {args.mmproj}")

    manager = OnDemandManager(args)
    atexit.register(manager.shutdown)

    def _handle_sig(signum: int, _frame: Any) -> None:
        _log("SIGNAL", f"Ricevuto segnale {signum}, chiusura pulita...")
        manager.shutdown()
        raise SystemExit(0)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_sig)
        except Exception:
            pass

    server = ThreadingHTTPServer((args.host, args.port), make_handler(manager, args))
    _log(
        "START",
        f"Proxy attivo su http://{args.host}:{args.port} -> upstream 127.0.0.1:{args.upstream_port} "
        f"(model={manager.model_label}, vision={manager.supports_vision}, idle={args.idle_timeout}s, mock={args.mock_echo})",
    )
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.server_close()
        manager.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
