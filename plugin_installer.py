"""
MorningAI — Livello 2: Installer sicuro per Plugin Custom (`.zip` / `registry.json`).
Protezioni:
- Consenso esplicito obbligatorio (`consent_code_execution: true`)
- Verifica SHA-256 opzionale ma stretta se fornita
- Protezione Zip-Slip / path traversal
- Limite dimensione 10 MB
- `py_compile` statico su `api.py`
- Nessuna sovrascrittura di plugin core non marcati `is_custom: true`
- Stato iniziale forzato a `dormant`
"""

from __future__ import annotations

import hashlib
import io
import json
import py_compile
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_plugins

MAX_ZIP_BYTES = 10 * 1024 * 1024  # 10 MB
REQUIRED_MANIFEST = ("id", "name", "version", "home_summary_endpoint", "db_name")


def _custom_meta_file() -> Path:
    return mc.DATA_DIR / "installed_custom_plugins.json"


def load_custom_meta() -> dict[str, Any]:
    p = _custom_meta_file()
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def save_custom_meta(meta: dict[str, Any]) -> None:
    p = _custom_meta_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def read_registry(source: str) -> dict[str, Any]:
    src = str(source or "").strip()
    if not src:
        return {"ok": True, "source": "", "plugins": []}
    if src.startswith("https://"):
        req = urllib.request.Request(src, headers={"User-Agent": "MorningAI-Registry/1.0"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = resp.read(2 * 1024 * 1024)
        data = json.loads(raw.decode("utf-8"))
    else:
        p = (mc.BASE_DIR / src).resolve() if not Path(src).is_absolute() else Path(src).resolve()
        if not p.is_file():
            return {"ok": False, "error": "registry_not_found", "plugins": []}
        data = json.loads(p.read_text(encoding="utf-8"))

    custom = load_custom_meta()
    host = morning_plugins.PluginHost()
    installed_ids = {pl["id"] for pl in host.discover()}
    out = []
    for entry in (data.get("plugins") or []):
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        pid = str(entry["id"])
        out.append({
            "id": pid,
            "name": str(entry.get("name") or pid),
            "version": str(entry.get("version") or "0.1.0"),
            "description": str(entry.get("description") or ""),
            "author": str(entry.get("author") or ""),
            "repo_url": str(entry.get("repo_url") or ""),
            "download_url": str(entry.get("download_url") or ""),
            "sha256": str(entry.get("sha256") or ""),
            "permissions_note": str(entry.get("permissions_note") or "Esegue codice Python locale."),
            "installed": pid in installed_ids,
            "is_custom": pid in custom,
        })
    return {"ok": True, "source": src, "plugins": out}


def install_zip_bytes(
    zip_bytes: bytes,
    expected_sha256: str = "",
    consent_code_execution: bool = False,
    origin: str = "upload",
) -> tuple[int, dict[str, Any]]:
    if consent_code_execution is not True:
        return 400, {"ok": False, "error": "consent_required", "message": "Devi confermare esplicitamente il consenso all'esecuzione di codice Python locale."}
    if len(zip_bytes) > MAX_ZIP_BYTES:
        return 400, {"ok": False, "error": "zip_too_large", "message": "Archivio oltre il limite di 10 MB."}

    actual_sha = hashlib.sha256(zip_bytes).hexdigest().lower()
    exp = str(expected_sha256 or "").strip().lower()
    if exp and actual_sha != exp:
        return 400, {"ok": False, "error": "sha256_mismatch", "expected": exp, "actual": actual_sha}

    tmp_dir = Path(tempfile.mkdtemp(prefix="mai_plug_inst_"))
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile:
            return 400, {"ok": False, "error": "invalid_zip"}

        with zf:
            # Anti Zip-Slip / path traversal
            root_resolved = tmp_dir.resolve()
            for info in zf.infolist():
                nm = info.filename
                if nm.startswith("/") or nm.startswith("\\") or ":" in nm or ".." in Path(nm).parts:
                    return 400, {"ok": False, "error": "zip_slip_detected", "entry": nm}
                dest = (tmp_dir / nm).resolve()
                if not str(dest).startswith(str(root_resolved)):
                    return 400, {"ok": False, "error": "zip_slip_detected", "entry": nm}
            zf.extractall(tmp_dir)

        # Trova manifest.json (alla root dello zip o dentro una singola cartella wrapper)
        manifest_path = tmp_dir / "manifest.json"
        src_root = tmp_dir
        if not manifest_path.is_file():
            subs = [p for p in tmp_dir.iterdir() if p.is_dir() and (p / "manifest.json").is_file()]
            if len(subs) == 1:
                src_root = subs[0]
                manifest_path = src_root / "manifest.json"
            else:
                return 400, {"ok": False, "error": "manifest_missing"}

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return 400, {"ok": False, "error": "manifest_invalid_json"}

        for k in REQUIRED_MANIFEST:
            if not str(manifest.get(k) or "").strip():
                return 400, {"ok": False, "error": f"manifest_missing_field:{k}"}

        pid = str(manifest["id"]).strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", pid):
            return 400, {"ok": False, "error": "invalid_plugin_id"}

        # Check py_compile statico su api.py
        api_py = src_root / "api.py"
        if api_py.is_file():
            try:
                py_compile.compile(str(api_py), doraise=True)
            except py_compile.PyCompileError as exc:
                return 400, {"ok": False, "error": "api_syntax_error", "detail": str(exc)}

        custom = load_custom_meta()
        target_dir = mc.BASE_DIR / "plugins" / pid
        if target_dir.exists() and pid not in custom:
            return 400, {"ok": False, "error": "cannot_overwrite_core_plugin"}

        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(src_root, target_dir)

        # Registra come custom e forza stato iniziale DORMANT
        custom[pid] = {
            "id": pid,
            "name": manifest["name"],
            "version": manifest["version"],
            "sha256": actual_sha,
            "origin": origin,
            "installed_at": mc.utc_now_iso(),
            "is_custom": True,
        }
        save_custom_meta(custom)

        host = morning_plugins.PluginHost()
        host.set_plugin_state(pid, season_status="dormant")
        return 201, {"ok": True, "id": pid, "sha256": actual_sha, "season_status": "dormant", "is_custom": True}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def remove_custom_plugin(pid: str, delete_db: bool = False) -> tuple[int, dict[str, Any]]:
    custom = load_custom_meta()
    if pid not in custom:
        return 400, {"ok": False, "error": "not_a_custom_plugin"}
    target_dir = mc.BASE_DIR / "plugins" / pid
    if target_dir.exists():
        shutil.rmtree(target_dir)
    if delete_db:
        db_p = mc.DATA_DIR / "plugins" / f"{pid}.db"
        db_p.unlink(missing_ok=True)
    custom.pop(pid, None)
    save_custom_meta(custom)
    return 200, {"ok": True, "removed": pid, "db_deleted": bool(delete_db)}
