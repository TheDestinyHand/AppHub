"""
MorningAI — Core Plugin Host & Event Bus (fault-isolated).

Ogni plugin vive in `plugins/<id>/`:
- `manifest.json` (obbligatorio): id, name, description, icon, version, enabled,
  season_status ("active"|"dormant"), home_summary_endpoint, db_name
- `api.py` (opzionale): espone `handle(method, subpath, query, body, ctx) -> (status, data)`
- `view.js` (opzionale): modulo ES lazy-loaded dal browser quando aperto
- DB SQLite dedicato: `data/plugins/<id>.db` (mai accoppiato con altri plugin)
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import traceback
from pathlib import Path
from typing import Any

import morning_core as mc

def _plugin_data_dir() -> Path:
    return mc.DATA_DIR / "plugins"


def _plugins_state_file() -> Path:
    return mc.DATA_DIR / "plugins_state.json"


PLUGINS_DIR = mc.BASE_DIR / "plugins"
PLUGIN_DATA_DIR = _plugin_data_dir()
PLUGINS_STATE_FILE = _plugins_state_file()


def _load_state_overrides() -> dict[str, dict[str, Any]]:
    psf = _plugins_state_file()
    if not psf.exists():
        return {}
    try:
        return json.loads(psf.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state_overrides(state: dict[str, dict[str, Any]]) -> None:
    psf = _plugins_state_file()
    psf.parent.mkdir(parents=True, exist_ok=True)
    tmp = psf.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(psf)


def get_plugin_db_path(plugin_id: str, db_name: str | None = None) -> Path:
    pdir = _plugin_data_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    fname = db_name or f"{plugin_id}.db"
    return (pdir / Path(fname).name).resolve()


def connect_plugin_db(plugin_id: str, db_name: str | None = None) -> sqlite3.Connection:
    p = get_plugin_db_path(plugin_id, db_name)
    conn = sqlite3.connect(str(p), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def publish_event(cfg: dict[str, Any], event_type: str, payload: dict[str, Any], source_plugin: str = "core") -> int:
    conn = mc.connect_db(cfg)
    try:
        cur = conn.execute(
            "INSERT INTO core_events(event_type, source_plugin, payload_json, created_at) VALUES (?, ?, ?, ?)",
            (event_type, source_plugin, json.dumps(payload, ensure_ascii=False), mc.utc_now_iso()),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def recent_events(cfg: dict[str, Any], event_type: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    conn = mc.connect_db(cfg)
    try:
        if event_type:
            rows = conn.execute(
                "SELECT * FROM core_events WHERE event_type=? ORDER BY id DESC LIMIT ?",
                (event_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM core_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        out.append(d)
    return out


class PluginHost:
    def __init__(self, plugins_dir: Path = PLUGINS_DIR):
        self.plugins_dir = plugins_dir
        self._api_modules: dict[str, Any] = {}
        self.load_errors: dict[str, str] = {}

    def discover(self) -> list[dict[str, Any]]:
        """Scopre tutti i plugin validi in `plugins/<id>/manifest.json` senza mai crashare la shell."""
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        overrides = _load_state_overrides()
        found: list[dict[str, Any]] = []

        for pdir in sorted(self.plugins_dir.iterdir()):
            if not pdir.is_dir():
                continue
            mpath = pdir / "manifest.json"
            if not mpath.is_file():
                continue
            try:
                manifest = json.loads(mpath.read_text(encoding="utf-8"))
                pid = str(manifest.get("id") or pdir.name).strip()
                if not pid:
                    continue
                ov = overrides.get(pid) or {}
                season_status = str(ov.get("season_status") or manifest.get("season_status") or "active").lower()
                if season_status not in {"active", "dormant"}:
                    season_status = "active"
                enabled = bool(ov["enabled"]) if "enabled" in ov else (season_status == "active" and bool(manifest.get("enabled", True)))
                item = {
                    "id": pid,
                    "name": str(manifest.get("name") or pid),
                    "description": str(manifest.get("description") or ""),
                    "icon": str(manifest.get("icon") or "🧩"),
                    "version": str(manifest.get("version") or "1.0"),
                    "enabled": enabled,
                    "season_status": season_status,
                    "home_summary_endpoint": str(manifest.get("home_summary_endpoint") or f"/api/p/{pid}/summary"),
                    "db_name": str(manifest.get("db_name") or f"{pid}.db"),
                    "has_api": (pdir / "api.py").is_file(),
                    "has_view": (pdir / "view.js").is_file(),
                    "view_url": f"/plugins/{pid}/view.js" if (pdir / "view.js").is_file() else "",
                    "load_error": self.load_errors.get(pid, ""),
                }
                found.append(item)
            except Exception as exc:
                self.load_errors[pdir.name] = str(exc)
        return found

    def set_plugin_state(self, plugin_id: str, *, season_status: str | None = None, enabled: bool | None = None) -> dict[str, Any] | None:
        plugins = {p["id"]: p for p in self.discover()}
        if plugin_id not in plugins:
            return None
        overrides = _load_state_overrides()
        cur = dict(overrides.get(plugin_id) or {})
        if season_status in {"active", "dormant"}:
            cur["season_status"] = season_status
            cur["enabled"] = (season_status == "active")
        if enabled is not None:
            cur["enabled"] = bool(enabled)
            if "season_status" not in cur:
                cur["season_status"] = "active" if enabled else "dormant"
        overrides[plugin_id] = cur
        _save_state_overrides(overrides)
        return next((p for p in self.discover() if p["id"] == plugin_id), None)

    def _load_api_module(self, plugin_id: str):
        if plugin_id in self._api_modules:
            return self._api_modules[plugin_id]
        api_path = (self.plugins_dir / plugin_id / "api.py").resolve()
        if not api_path.is_file():
            return None
        spec = importlib.util.spec_from_file_location(f"morning_plugin_{plugin_id}_api", str(api_path))
        if not spec or not spec.loader:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self._api_modules[plugin_id] = mod
        return mod

    def dispatch_api(
        self,
        plugin_id: str,
        method: str,
        subpath: str,
        query: dict[str, list[str]],
        body: dict[str, Any],
        cfg: dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        plugins = {p["id"]: p for p in self.discover()}
        meta = plugins.get(plugin_id)
        if not meta:
            return 404, {"error": "plugin_not_found"}
        if meta["season_status"] != "active" or not meta["enabled"]:
            return 403, {"error": "plugin_dormant", "message": f"Plugin '{plugin_id}' è in stato dormant."}
        try:
            mod = self._load_api_module(plugin_id)
            if mod is None or not hasattr(mod, "handle"):
                return 404, {"error": "plugin_api_missing"}
            ctx = {
                "plugin_id": plugin_id,
                "cfg": cfg,
                "connect_db": lambda: connect_plugin_db(plugin_id, meta["db_name"]),
                "connect_core_db": lambda: mc.connect_db(cfg),
                "publish_event": lambda et, pl: publish_event(cfg, et, pl, source_plugin=plugin_id),
                "recent_events": lambda et=None, limit=20: recent_events(cfg, et, limit),
            }
            return mod.handle(method, subpath, query, body, ctx)
        except Exception as exc:
            self.load_errors[plugin_id] = f"{exc}"
            return 500, {"error": "plugin_runtime_error", "message": str(exc), "trace": traceback.format_exc(limit=3)}
