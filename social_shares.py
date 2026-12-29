"""
MorningAI — Social leggero privacy-first (`social_shares.py`).
Condivisione statica di feed RSS e liste tramite OPML / JSON o URL HTTPS pubblici.
Zero server centrale, protezione SSRF e rimozione automatica di query token segrete.
"""

from __future__ import annotations

import ipaddress
import json
import re
import shutil
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import morning_core as mc

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS social_follows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    source_url TEXT DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'opml',
    cached_payload_json TEXT DEFAULT '{}',
    last_fetched_at TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""

_SENSITIVE_PARAMS = {"token", "key", "apikey", "api_key", "auth", "secret", "sig", "signature", "password", "pass", "access_token"}
MAX_REMOTE_BYTES = 1024 * 1024  # 1 MB


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def is_safe_public_https_url(url: str, require_https: bool = True) -> bool:
    """Blocco SSRF: rifiuta localhost, IP privati/loopback, .ts.net, .local."""
    try:
        p = urllib.parse.urlsplit(str(url or "").strip())
    except Exception:
        return False
    if require_https and p.scheme.lower() != "https":
        return False
    if p.scheme.lower() not in ("http", "https"):
        return False
    host = (p.hostname or "").strip().lower()
    if not host or host in ("localhost", "ip6-localhost"):
        return False
    if host.endswith(".local") or host.endswith(".ts.net") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        pass
    return True


def sanitize_feed_url(url: str) -> str:
    """Rimuove parametri query sensibili e rifiuta host locali/privati."""
    raw = str(url or "").strip()
    if not is_safe_public_https_url(raw, require_https=False):
        return ""
    p = urllib.parse.urlsplit(raw)
    qs = urllib.parse.parse_qsl(p.query, keep_blank_values=False)
    clean_qs = [(k, v) for k, v in qs if k.lower() not in _SENSITIVE_PARAMS]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(clean_qs), ""))


def _current_feed_urls(cfg: dict[str, Any]) -> set[str]:
    urls: set[str] = set()
    for grp in ((cfg or {}).get("feeds") or {}).values():
        if not isinstance(grp, dict):
            continue
        for f in grp.get("rss") or []:
            if isinstance(f, dict) and f.get("url"):
                urls.add(str(f["url"]).strip().lower().rstrip("/"))
    return urls


def export_profile(cfg: dict[str, Any], *, include_feeds: bool = True, handle: str = "", bio: str = "", fmt: str = "json") -> tuple[str, str]:
    feeds_out: list[dict[str, str]] = []
    if include_feeds:
        for grp_key, grp in ((cfg or {}).get("feeds") or {}).items():
            if not isinstance(grp, dict):
                continue
            for f in grp.get("rss") or []:
                if not isinstance(f, dict) or not f.get("enabled", True):
                    continue
                cu = sanitize_feed_url(str(f.get("url") or ""))
                if not cu:
                    continue
                feeds_out.append({
                    "name": str(f.get("name") or cu),
                    "url": cu,
                    "group": str(grp_key),
                })

    if fmt.lower() == "opml":
        opml = ET.Element("opml", {"version": "2.0"})
        head = ET.SubElement(opml, "head")
        title = ET.SubElement(head, "title")
        title.text = handle or "AppHub Public Feeds"
        body = ET.SubElement(opml, "body")
        for f in feeds_out:
            ET.SubElement(body, "outline", {"type": "rss", "text": f["name"], "title": f["name"], "xmlUrl": f["url"], "category": f["group"]})
        return "application/xml; charset=utf-8", '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(opml, encoding="unicode")

    payload = {
        "format": "apphub_social_v1",
        "display_name": str(handle or "AppHub User").strip()[:60],
        "bio": str(bio or "").strip()[:240],
        "feeds": feeds_out,
    }
    return "application/json; charset=utf-8", json.dumps(payload, indent=2, ensure_ascii=False)


def parse_opml(xml_text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    root = ET.fromstring(xml_text.strip())
    for el in root.iter("outline"):
        xurl = el.attrib.get("xmlUrl") or el.attrib.get("xmlurl") or ""
        if not xurl:
            continue
        clean = sanitize_feed_url(xurl)
        if not clean:
            continue
        out.append({
            "name": str(el.attrib.get("text") or el.attrib.get("title") or clean).strip(),
            "url": clean,
            "group": str(el.attrib.get("category") or "ai_hw").strip(),
        })
    return out


def fetch_remote_source(url: str) -> tuple[str, str]:
    clean_url = str(url or "").strip()
    if not is_safe_public_https_url(clean_url, require_https=True):
        raise ValueError("URL non consentita: serve HTTPS pubblico (niente localhost/IP privati/Tailscale).")
    req = urllib.request.Request(clean_url, headers={"User-Agent": "AppHub-Social/1.0"})
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        raw = resp.read(MAX_REMOTE_BYTES)
        ctype = str(resp.headers.get("Content-Type") or "").lower()
    return raw.decode("utf-8", errors="replace"), ctype


def normalize_feeds(raw_text: str, cfg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    txt = str(raw_text or "").strip()
    cur_urls = _current_feed_urls(cfg)
    if txt.startswith("<"):
        feeds = parse_opml(txt)
        kind = "opml"
        display_name = "Lista OPML"
        bio = ""
    else:
        obj = json.loads(txt)
        kind = "profile_feeds"
        display_name = str(obj.get("display_name") or "Curatore").strip()
        bio = str(obj.get("bio") or "").strip()
        feeds = []
        for f in obj.get("feeds") or []:
            if not isinstance(f, dict) or not f.get("url"):
                continue
            cu = sanitize_feed_url(str(f["url"]))
            if not cu:
                continue
            feeds.append({"name": str(f.get("name") or cu), "url": cu, "group": str(f.get("group") or "ai_hw")})

    for f in feeds:
        f["already_followed"] = f["url"].lower().rstrip("/") in cur_urls
    return kind, {"display_name": display_name, "bio": bio, "feeds": feeds}


def follow_feed(cfg_path: Path, url: str, name: str = "", group: str = "dev_build") -> dict[str, Any]:
    cu = sanitize_feed_url(url)
    if not cu:
        return {"ok": False, "error": "invalid_or_private_url"}
    if cfg_path.is_file():
        shutil.copy2(cfg_path, cfg_path.with_suffix(".json.bak"))
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    else:
        return {"ok": False, "error": "config_missing"}
    feeds_root = cfg.setdefault("feeds", {})
    grp = str(group if group in feeds_root else ("dev_build" if "dev_build" in feeds_root else next(iter(feeds_root.keys()), "dev_build")))
    bucket = feeds_root.setdefault(grp, {"label": grp, "rss": []})
    rss_list = bucket.setdefault("rss", [])
    if any(str(x.get("url") or "").strip().lower().rstrip("/") == cu.lower().rstrip("/") for x in rss_list if isinstance(x, dict)):
        return {"ok": True, "already_followed": True, "url": cu}
    rss_list.append({"name": str(name or cu).strip(), "url": cu, "enabled": True})
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cfg_path)
    return {"ok": True, "already_followed": False, "url": cu, "group": grp}
