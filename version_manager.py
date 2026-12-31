"""
Gestione versioning semantico (SemVer), lista release/tag GitHub,
cache locale 6h, aggiornamento controllato e rollback di sicurezza.
100% Python stdlib (zero dipendenze esterne).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CACHE_TTL_SEC = 6 * 3600
VALID_CHANNELS = ("stable", "beta")
_PRESERVE_NAMES = {"data", "config.json", "config.json.bak", "Library", "models_gguf", "armadio_media", "media_cache", "logs"}
_SKIP_COPY_NAMES = {".gitignore", ".gitattributes", ".gitmodules", ".github", ".git"}
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _write_json_utf8(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def parse_semver(raw: str) -> tuple[int, int, int, int, tuple[Any, ...]] | None:
    """
    Ritorna tupla ordinabile: (major, minor, patch, is_stable_flag, pre_parts).
    In SemVer: 1.14.0 (is_stable_flag=1) > 1.14.0-beta.1 (is_stable_flag=0).
    """
    s = str(raw or "").strip()
    m = _SEMVER_RE.match(s)
    if not m:
        return None
    maj, min_, pat = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = m.group(4) or ""
    if not pre:
        return (maj, min_, pat, 1, ())
    parts: list[Any] = []
    for p in pre.split("."):
        if p.isdigit():
            parts.append((0, int(p)))
        else:
            parts.append((1, p.lower()))
    return (maj, min_, pat, 0, tuple(parts))


def compare_semver(a: str, b: str) -> int:
    pa = parse_semver(a)
    pb = parse_semver(b)
    if pa is None and pb is None:
        return 0
    if pa is None:
        return -1
    if pb is None:
        return 1
    if pa > pb:
        return 1
    if pa < pb:
        return -1
    return 0


def detect_channel(version_str: str) -> str:
    low = str(version_str or "").lower()
    if any(k in low for k in ("-beta", "-alpha", "-rc", "-dev", "pre")):
        return "beta"
    return "stable"


def format_display_label(version_str: str, channel: str) -> str:
    ch_label = "Beta" if channel == "beta" else "Stabile"
    return f"{version_str} · {ch_label}"


def get_channel_preference(data_dir: Path) -> str:
    prefs = _read_json(data_dir / "preferences.json", {}) or {}
    ch = str(prefs.get("update_channel") or "").strip().lower()
    return ch if ch in VALID_CHANNELS else "stable"


def set_channel_preference(data_dir: Path, channel: str) -> str:
    ch = str(channel or "stable").strip().lower()
    if ch not in VALID_CHANNELS:
        raise ValueError("Canale non valido (usa 'stable' o 'beta').")
    p = data_dir / "preferences.json"
    prefs = _read_json(p, {}) or {}
    if not isinstance(prefs, dict):
        prefs = {}
    prefs["update_channel"] = ch
    _write_json_utf8(p, prefs)
    return ch


def get_previous_version(data_dir: Path) -> dict[str, Any] | None:
    prev = _read_json(data_dir / "previous_version.json", None)
    return prev if isinstance(prev, dict) and prev.get("version") else None


def read_current_version(base_dir: Path, data_dir: Path) -> dict[str, Any]:
    raw = _read_json(base_dir / "version.json", {}) or {}
    ver = str(raw.get("version") or (raw.get("stable") or {}).get("version") or "1.0.0").strip()
    ch = str(raw.get("channel") or detect_channel(ver)).strip().lower()
    if ch not in VALID_CHANNELS:
        ch = detect_channel(ver)
    schema_v = raw.get("schema_version", 2.8)
    commit = str(raw.get("commit") or "").strip()
    if not commit and (base_dir / ".git").exists():
        try:
            r = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(base_dir),
                capture_output=True,
                text=True,
                timeout=3,
            )
            if r.returncode == 0:
                commit = r.stdout.strip()
        except Exception:
            pass
    prev = get_previous_version(data_dir)
    pref = get_channel_preference(data_dir)
    return {
        "version": ver,
        "channel": ch,
        "display_label": format_display_label(ver, ch),
        "schema_version": schema_v,
        "build_date": str(raw.get("build_date") or ""),
        "commit": commit,
        "repo_slug": str(raw.get("repo_slug") or "TheDestinyHand/AppHub"),
        "notes_summary": str(raw.get("notes_summary") or ""),
        "previous_version": prev,
        "update_channel_preference": pref,
    }


def _extract_highlights(body_md: str, limit: int = 4) -> list[str]:
    out: list[str] = []
    for ln in str(body_md or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith(("- ", "* ", "• ")):
            item = s[2:].strip()
            if item:
                out.append(item[:160])
        elif s.startswith("#"):
            continue
        elif len(out) == 0 and len(s) >= 8:
            out.append(s[:160])
        if len(out) >= limit:
            break
    return out


def _extract_schema_version(body_md: str) -> float | None:
    m = re.search(r"schema[_\s-]*version[:\s=]+(\d+(?:\.\d+)?)", str(body_md or ""), re.IGNORECASE)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def build_releases_list(
    raw_items: list[dict[str, Any]],
    current_version: str,
    current_schema: float | int = 2.8,
    channel: str = "stable",
) -> list[dict[str, Any]]:
    """Normalizza, ordina per SemVer decrescente e arricchisce con compatibilità DB."""
    ch_pref = channel if channel in VALID_CHANNELS else "stable"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in raw_items:
        tag = str(it.get("tag_name") or it.get("name") or "").strip()
        if not tag or tag in seen:
            continue
        ver = tag.lstrip("vV")
        if parse_semver(ver) is None:
            continue
        seen.add(tag)
        item_ch = detect_channel(ver)
        body = str(it.get("body") or "")
        notes_short = (body.strip().splitlines()[0][:180] if body.strip() else "").strip()
        highlights = _extract_highlights(body, limit=4)
        rel_schema = _extract_schema_version(body)
        if rel_schema is None:
            schema_compat: bool | str = "unknown"
        else:
            try:
                schema_compat = float(rel_schema) <= float(current_schema)
            except Exception:
                schema_compat = "unknown"
        cmp = compare_semver(ver, current_version)
        out.append({
            "tag": tag,
            "version": ver,
            "channel": item_ch,
            "channel_label": "Beta" if item_ch == "beta" else "Stabile",
            "published_at": str(it.get("published_at") or "")[:10],
            "notes_short": notes_short,
            "highlights": highlights,
            "schema_version": rel_schema,
            "schema_compatible": schema_compat,
            "is_current": cmp == 0,
            "is_older": cmp < 0,
            "zipball_url": str(it.get("zipball_url") or ""),
            "html_url": str(it.get("html_url") or ""),
        })

    out.sort(key=lambda r: parse_semver(r["version"]) or (0, 0, 0, 0, ()), reverse=True)
    if ch_pref == "stable":
        out = [r for r in out if r["channel"] == "stable"]
    return out


def normalize_repo_slug(raw: str) -> str:
    """Accetta sia 'owner/repo' sia 'https://github.com/owner/repo(.git)'."""
    s = str(raw or "").strip().rstrip("/")
    if not s:
        return ""
    s = re.sub(r"^https?://(?:www\.)?github\.com/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\.git$", "", s, flags=re.IGNORECASE).strip("/")
    parts = [p for p in s.split("/") if p]
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return ""


def github_token_path(data_dir: Path) -> Path:
    return data_dir / "plugins" / "github_update_token.txt"


def get_github_token(data_dir: Path) -> str:
    for p in (github_token_path(data_dir), data_dir / "plugins" / "github_token.txt"):
        if p.is_file():
            try:
                tok = p.read_text(encoding="utf-8-sig").strip()
                if tok:
                    return tok
            except Exception:
                pass
    return ""


def get_updates_config(base_dir: Path, data_dir: Path) -> dict[str, Any]:
    prefs = _read_json(data_dir / "preferences.json", {}) or {}
    raw_v = _read_json(base_dir / "version.json", {}) or {}
    slug = normalize_repo_slug(str(prefs.get("update_repo_slug") or raw_v.get("repo_slug") or "TheDestinyHand/AppHub")) or "TheDestinyHand/AppHub"
    return {
        "ok": True,
        "repo_slug": slug,
        "has_token": bool(get_github_token(data_dir)),
    }


def patch_updates_config(
    base_dir: Path,
    data_dir: Path,
    repo_slug: str | None = None,
    token: str | None = None,
    clear_token: bool = False,
) -> dict[str, Any]:
    if repo_slug is not None:
        norm = normalize_repo_slug(repo_slug)
        if not norm:
            raise ValueError("Repository GitHub non valido (usa owner/repo o URL https://github.com/owner/repo).")
        p = data_dir / "preferences.json"
        prefs = _read_json(p, {}) or {}
        if not isinstance(prefs, dict):
            prefs = {}
        prefs["update_repo_slug"] = norm
        _write_json_utf8(p, prefs)
    tp = github_token_path(data_dir)
    if clear_token:
        if tp.is_file():
            tp.unlink(missing_ok=True)
    elif token is not None and str(token).strip():
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(str(token).strip(), encoding="utf-8")
    return get_updates_config(base_dir, data_dir)


def _fetch_github_json(url: str, timeout: float = 8.0, token: str = "") -> Any:
    hdrs = {
        "User-Agent": "AppHub-Updater/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def check_updates(
    base_dir: Path,
    data_dir: Path,
    channel: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    current = read_current_version(base_dir, data_dir)
    ch = str(channel or current["update_channel_preference"] or "stable").strip().lower()
    if ch not in VALID_CHANNELS:
        ch = "stable"
    cache_path = data_dir / "updates_cache.json"
    now = time.time()
    cached_obj = _read_json(cache_path, None)
    raw_items: list[dict[str, Any]] = []
    from_cache = False
    offline_error = ""
    info_message = ""
    checked_at = _utc_now_iso()

    if (
        not force
        and isinstance(cached_obj, dict)
        and isinstance(cached_obj.get("raw_items"), list)
        and (now - float(cached_obj.get("ts") or 0)) < CACHE_TTL_SEC
    ):
        raw_items = cached_obj["raw_items"]
        checked_at = str(cached_obj.get("checked_at") or checked_at)
        from_cache = True
    else:
        u_cfg = get_updates_config(base_dir, data_dir)
        slug = u_cfg["repo_slug"] or "TheDestinyHand/AppHub"
        gh_token = get_github_token(data_dir)
        gh_404 = False
        # 1) Prova GitHub Releases
        try:
            rel_data = _fetch_github_json(f"https://api.github.com/repos/{slug}/releases?per_page=30", timeout=8.0, token=gh_token)
            if isinstance(rel_data, list):
                raw_items = [x for x in rel_data if isinstance(x, dict) and not x.get("draft")]
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                gh_404 = True
            else:
                offline_error = f"HTTP {exc.code}"
        except Exception as exc:
            offline_error = f"{type(exc).__name__}: {exc}"

        # 2) Fallback automatico su GitHub Tags se releases vuoto o 404
        if not raw_items:
            try:
                tag_data = _fetch_github_json(f"https://api.github.com/repos/{slug}/tags?per_page=30", timeout=8.0, token=gh_token)
                if isinstance(tag_data, list):
                    raw_items = [
                        {
                            "tag_name": str(t.get("name") or ""),
                            "body": "",
                            "zipball_url": str(t.get("zipball_url") or ""),
                        }
                        for t in tag_data
                        if isinstance(t, dict) and t.get("name")
                    ]
                    if raw_items:
                        offline_error = ""
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    gh_404 = True
                elif not offline_error:
                    offline_error = f"HTTP {exc.code}"
            except Exception as exc:
                if not offline_error:
                    offline_error = f"{type(exc).__name__}: {exc}"

        # 3) Fallback locale: git tag se presente .git
        if not raw_items and (base_dir / ".git").exists():
            try:
                r = subprocess.run(["git", "tag", "--list"], cwd=str(base_dir), capture_output=True, text=True, timeout=4)
                if r.returncode == 0:
                    local_tags = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
                    if local_tags:
                        raw_items = [{"tag_name": t, "body": ""} for t in local_tags]
                        offline_error = ""
            except Exception:
                pass

        if raw_items:
            _write_json_utf8(cache_path, {"ts": now, "checked_at": checked_at, "raw_items": raw_items})
        elif gh_404:
            # Repo privato o nessuna release pubblicata: non trattare come offline/errore
            offline_error = ""
            info_message = (
                f"Nessuna release pubblicata sul canale {ch} su GitHub."
                if gh_token
                else f"Token mancante per repository privato oppure nessuna release sul canale {ch}."
            )
        elif isinstance(cached_obj, dict) and isinstance(cached_obj.get("raw_items"), list):
            raw_items = cached_obj["raw_items"]
            checked_at = str(cached_obj.get("checked_at") or checked_at)
            from_cache = True

    releases = build_releases_list(raw_items, current["version"], current["schema_version"], channel=ch)
    latest = releases[0] if releases else None
    update_available = bool(latest and compare_semver(latest["version"], current["version"]) > 0)
    if not releases and not info_message and not offline_error:
        info_message = f"Nessuna release pubblicata sul canale {ch} su GitHub."

    return {
        "ok": True,
        "current": current,
        "channel": ch,
        "latest_for_channel": latest,
        "update_available": update_available,
        "releases": releases,
        "cached": from_cache,
        "checked_at": checked_at,
        "offline_error": offline_error,
        "message": info_message,
    }


def _wait_health(health_url: str, timeout_sec: float = 9.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def _build_previous_snapshot(base_dir: Path, data_dir: Path) -> dict[str, Any]:
    cur = read_current_version(base_dir, data_dir)
    return {
        "version": cur["version"],
        "tag": f"v{cur['version'].lstrip('vV')}",
        "channel": cur["channel"],
        "schema_version": cur["schema_version"],
        "commit": cur["commit"],
        "saved_at": _utc_now_iso(),
    }


def _save_previous_snapshot(base_dir: Path, data_dir: Path, snap: dict[str, Any] | None = None) -> dict[str, Any]:
    obj = snap or _build_previous_snapshot(base_dir, data_dir)
    _write_json_utf8(data_dir / "previous_version.json", obj)
    return obj


def _copy_file_robust(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        try:
            os.chmod(dst, 0o644)
        except OSError:
            pass
    try:
        shutil.copy2(src, dst)
    except PermissionError:
        if dst.exists() or dst.is_symlink():
            try:
                os.chmod(dst, 0o644)
            except OSError:
                pass
            os.unlink(dst)
        shutil.copyfile(src, dst)


def _copy_tree_robust(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for child in src.iterdir():
        if child.name in _SKIP_COPY_NAMES:
            continue
        target = dst / child.name
        if child.is_dir():
            _copy_tree_robust(child, target)
        else:
            _copy_file_robust(child, target)


def apply_update(
    base_dir: Path,
    data_dir: Path,
    tag: str,
    confirmed: bool = True,
    health_url: str = "http://127.0.0.1:8765/api/v1/health",
) -> dict[str, Any]:
    if not confirmed:
        return {"ok": False, "error": "Conferma utente richiesta (confirmed: true)."}
    t = str(tag or "").strip()
    if not t or parse_semver(t) is None:
        return {"ok": False, "error": f"Tag non valido: {t!r}"}

    prev_snap = _build_previous_snapshot(base_dir, data_dir)
    u_cfg = get_updates_config(base_dir, data_dir)
    slug = u_cfg["repo_slug"] or "TheDestinyHand/AppHub"
    gh_token = get_github_token(data_dir)

    if (base_dir / ".git").exists():
        try:
            subprocess.run(["git", "fetch", "--tags"], cwd=str(base_dir), check=True, capture_output=True, text=True, timeout=30)
            subprocess.run(["git", "checkout", t], cwd=str(base_dir), check=True, capture_output=True, text=True, timeout=20)
        except Exception as exc:
            return {"ok": False, "error": f"Aggiornamento Git fallito su {t}: {exc}"}
        if not _wait_health(health_url, timeout_sec=8.0):
            try:
                ref_back = prev_snap.get("commit") or prev_snap.get("tag")
                if ref_back:
                    subprocess.run(["git", "checkout", str(ref_back)], cwd=str(base_dir), capture_output=True, text=True, timeout=20)
            except Exception:
                pass
            return {"ok": False, "rolled_back": True, "error": f"Health check fallito dopo checkout {t}; ripristinato {prev_snap['version']}."}
        prev = _save_previous_snapshot(base_dir, data_dir, prev_snap)
        return {"ok": True, "method": "git", "tag": t, "previous_version": prev}

    # Modalità non-Git: scarica lo zipball del tag preservando data/, config.json, Library/, models_gguf/
    zip_url = f"https://api.github.com/repos/{slug}/zipball/{t}"
    hdrs = {
        "User-Agent": "AppHub-Updater/1.0",
        "Accept": "application/vnd.github+json",
    }
    if gh_token:
        hdrs["Authorization"] = f"Bearer {gh_token}"
    tmp_dir = Path(tempfile.mkdtemp(prefix="apphub_upd_"))
    try:
        z_path = tmp_dir / "rel.zip"
        req = urllib.request.Request(zip_url, headers=hdrs, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:
            z_path.write_bytes(resp.read())
        with zipfile.ZipFile(z_path, "r") as zf:
            zf.extractall(tmp_dir / "ext")
        roots = [p for p in (tmp_dir / "ext").iterdir() if p.is_dir()]
        src_root = roots[0] if roots else (tmp_dir / "ext")
        updated_files = 0
        for item in src_root.iterdir():
            if item.name in _PRESERVE_NAMES or item.name in _SKIP_COPY_NAMES:
                continue
            dst = base_dir / item.name
            if item.is_dir():
                _copy_tree_robust(item, dst)
            else:
                _copy_file_robust(item, dst)
            updated_files += 1
        # Salva previous_version.json SOLO dopo estrazione e copia riuscite
        prev = _save_previous_snapshot(base_dir, data_dir, prev_snap)
        return {"ok": True, "method": "zipball", "tag": t, "updated_entries": updated_files, "previous_version": prev}
    except Exception as exc:
        return {"ok": False, "error": f"Download/installazione release {t} falliti: {type(exc).__name__}: {exc}"}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def rollback_update(base_dir: Path, data_dir: Path) -> dict[str, Any]:
    prev = get_previous_version(data_dir)
    if not prev:
        return {"ok": False, "error": "Nessuna versione precedente salvata."}
    cur = read_current_version(base_dir, data_dir)
    schema_warning = ""
    try:
        if float(prev.get("schema_version") or 0) != float(cur.get("schema_version") or 0):
            schema_warning = f"Attenzione: schema_version diversa ({prev.get('schema_version')} vs attuale {cur.get('schema_version')})."
    except Exception:
        pass
    target_tag = str(prev.get("tag") or f"v{prev['version'].lstrip('vV')}")
    res = apply_update(base_dir, data_dir, target_tag, confirmed=True)
    if schema_warning:
        res["schema_warning"] = schema_warning
    return res
