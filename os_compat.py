"""
Layer di compatibilità OS cross-platform per MorningAI (Windows, Linux, macOS, Termux Android).
Isola chiamate Win32, flag console, terminazione PID-only e rilevamento ambiente.
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def detect_env() -> str:
    """Rileva l'ambiente di esecuzione: 'windows' | 'termux' | 'macos' | 'linux'."""
    if os.name == "nt" or sys.platform.startswith("win"):
        return "windows"
    prefix = os.environ.get("PREFIX") or ""
    if os.environ.get("TERMUX_VERSION") or "com.termux" in prefix:
        return "termux"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def subprocess_no_window_flag() -> int:
    """Restituisce CREATE_NO_WINDOW solo su Windows, 0 altrove."""
    if os.name == "nt":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    return 0


def get_memory_status() -> dict[str, float]:
    """
    Restituisce {'total_gb', 'free_gb', 'used_pct'} in modo cross-platform senza dipendenze esterne.
    """
    env = detect_env()
    if env == "windows":
        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_gb = stat.ullTotalPhys / (1024 ** 3)
                free_gb = stat.ullAvailPhys / (1024 ** 3)
                return {
                    "total_gb": round(total_gb, 2),
                    "free_gb": round(free_gb, 2),
                    "used_pct": float(stat.dwMemoryLoad),
                }
        except Exception:
            pass

    if env in ("linux", "termux"):
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            try:
                vals: dict[str, int] = {}
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = line.split(":")
                    if len(parts) == 2:
                        tok = parts[1].strip().split()[0]
                        if tok.isdigit():
                            vals[parts[0].strip()] = int(tok)  # kB
                total_kb = vals.get("MemTotal", 0)
                avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
                if total_kb > 0:
                    total_gb = total_kb / (1024 ** 2)
                    free_gb = avail_kb / (1024 ** 2)
                    used_pct = round(((total_kb - avail_kb) / total_kb) * 100.0, 1)
                    return {
                        "total_gb": round(total_gb, 2),
                        "free_gb": round(free_gb, 2),
                        "used_pct": used_pct,
                    }
            except Exception:
                pass

    if env == "macos":
        try:
            out_t = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=3).strip()
            total_b = int(out_t)
            total_gb = total_b / (1024 ** 3)
            out_vm = subprocess.check_output(["vm_stat"], text=True, timeout=3)
            page_size = 4096
            free_pages = 0
            for ln in out_vm.splitlines():
                if "page size of" in ln:
                    for tok in ln.split():
                        if tok.isdigit():
                            page_size = int(tok)
                            break
                elif ln.startswith(("Pages free:", "Pages inactive:", "Pages speculative:")):
                    num = ln.split(":")[1].strip().rstrip(".")
                    if num.isdigit():
                        free_pages += int(num)
            free_gb = (free_pages * page_size) / (1024 ** 3)
            used_pct = round(max(0.0, min(100.0, (1.0 - free_gb / max(0.1, total_gb)) * 100.0)), 1)
            return {"total_gb": round(total_gb, 2), "free_gb": round(free_gb, 2), "used_pct": used_pct}
        except Exception:
            pass

    return {"total_gb": 0.0, "free_gb": 0.0, "used_pct": 0.0}


def kill_pid_tree(proc: subprocess.Popen[Any] | int | None, timeout_sec: float = 5.0) -> str:
    """
    Termina ESCLUSIVAMENTE il PID avviato dal processo corrente (mai kill generico per nome).
    Accetta sia `subprocess.Popen` sia un `int` (PID).
    Windows: `taskkill /PID <pid> /T /F`.
    POSIX/Termux: `SIGTERM`, attesa breve, poi `SIGKILL`.
    """
    if proc is None:
        return "none"
    is_int = isinstance(proc, int)
    pid = proc if is_int else getattr(proc, "pid", None)
    if not pid:
        return "none"
    try:
        if not is_int and hasattr(proc, "poll") and proc.poll() is not None:
            return f"already_exited(pid={pid},rc={proc.returncode})"
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess_no_window_flag(),
                timeout=10,
            )
            return f"killed(pid={pid})"
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return f"terminated(pid={pid})"
            time.sleep(0.15)
        os.kill(pid, signal.SIGKILL)
        return f"sigkilled(pid={pid})"
    except Exception as exc:
        return f"kill_error(pid={pid}:{exc})"
