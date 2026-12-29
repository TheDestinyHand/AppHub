#!/usr/bin/env python3
"""
Generatore gratuito di `registry.json` + archivi `.zip` + SHA-256 per AppHub / PersonalHub.
Solo Python 3 stdlib.

Uso:
  python scripts/build_plugin_registry.py --plugins-dir ./my_plugins --out-dir ./store_out --base-url https://example.github.io/AppHub-Plugins
"""

from __future__ import annotations

import argparse
import hashlib
import json
import py_compile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _zip_plugin_dir(pdir: Path, out_zip: Path) -> tuple[bytes, str]:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(pdir.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(pdir)
            if any(part in ("__pycache__", ".git") for part in rel.parts) or f.suffix in (".pyc", ".db"):
                continue
            zf.write(f, arcname=str(rel).replace("\\", "/"))
    raw = out_zip.read_bytes()
    return raw, _sha256_bytes(raw)


def _validate_plugin_dir(pdir: Path) -> dict[str, Any]:
    mf = pdir / "manifest.json"
    ap = pdir / "api.py"
    vw = pdir / "view.js"
    for req in (mf, ap, vw):
        if not req.is_file():
            raise ValueError(f"File obbligatorio mancante in {pdir.name}: {req.name}")
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    for k in ("id", "name", "version", "home_summary_endpoint", "db_name"):
        if not str(manifest.get(k) or "").strip():
            raise ValueError(f"Campo manifest mancante '{k}' in {pdir.name}")
    py_compile.compile(str(ap), doraise=True)
    return manifest


def build_registry(plugins_dir: Path, out_dir: Path, base_url: str = "", store_web_url: str = "") -> dict[str, Any]:
    zips_dir = out_dir / "zips"
    zips_dir.mkdir(parents=True, exist_ok=True)
    base = base_url.rstrip("/")
    now_iso = datetime.now(timezone.utc).isoformat()
    entries: list[dict[str, Any]] = []

    dirs = [plugins_dir] if (plugins_dir / "manifest.json").is_file() else [
        p for p in sorted(plugins_dir.iterdir()) if p.is_dir() and (p / "manifest.json").is_file()
    ]
    for pdir in dirs:
        manifest = _validate_plugin_dir(pdir)
        pid = str(manifest["id"]).strip()
        ver = str(manifest["version"]).strip()
        zname = f"{pid}-{ver}.zip"
        zpath = zips_dir / zname
        raw, sha = _zip_plugin_dir(pdir, zpath)
        zip_url = f"{base}/zips/{zname}" if base else f"./zips/{zname}"
        ai_tier = str(manifest.get("ai_tier") or "zero_ai")
        if ai_tier not in ("zero_ai", "phone_ok", "pc_recommended"):
            ai_tier = "zero_ai"
        entries.append({
            "id": pid,
            "name": str(manifest["name"]),
            "version": ver,
            "description": str(manifest.get("description") or ""),
            "author": str(manifest.get("author") or "Community"),
            "category": str(manifest.get("category") or "utility"),
            "ai_tier": ai_tier,
            "tags": list(manifest.get("tags") or []),
            "zip_url": zip_url,
            "download_url": zip_url,
            "sha256": sha,
            "size_kb": round(len(raw) / 1024.0, 1),
            "requires_python": True,
            "screenshot_url": str(manifest.get("screenshot_url") or ""),
            "updated_at": now_iso,
            "permissions_note": str(manifest.get("permissions_note") or "Esegue codice Python locale nel proprio DB SQLite dedicato."),
        })

    reg = {
        "registry_version": "1.1",
        "generated_at": now_iso,
        "store_web_url": store_web_url,
        "plugins": entries,
    }
    out_file = out_dir / "registry.json"
    out_file.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")
    return reg


def main() -> int:
    ap = argparse.ArgumentParser(description="Genera zips/ e registry.json con SHA-256 per AppHub")
    ap.add_argument("--plugins-dir", required=True, help="Cartella sorgente plugin (o singolo plugin)")
    ap.add_argument("--out-dir", required=True, help="Cartella output (contiene zips/ e registry.json)")
    ap.add_argument("--base-url", default="", help="Base URL pubblico HTTPS dove verranno hostati gli zip")
    ap.add_argument("--store-web-url", default="", help="URL pagina store statica (opzionale)")
    args = ap.parse_args()

    reg = build_registry(Path(args.plugins_dir).resolve(), Path(args.out_dir).resolve(), args.base_url, args.store_web_url)
    print(f"[OK] Generati {len(reg['plugins'])} plugin in {Path(args.out_dir).resolve() / 'registry.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
