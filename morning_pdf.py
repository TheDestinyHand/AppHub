"""
MorningAI v2 — Generazione PDF (Edge headless) e notifiche push ntfy.

Nota sicurezza:
- Non include MAI `app_token` nell'URL o nel body inviato a server ntfy pubblici.
"""

from __future__ import annotations

import html
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import morning_core as mc


def _render_html(digest: dict[str, Any]) -> str:
    date_str = html.escape(str(digest.get("date", mc.local_today_str())))
    cards = digest.get("cards", [])
    no_news = digest.get("no_news_day", False)
    menus = digest.get("menus", {})

    rows_html = []
    for c in cards:
        title = html.escape(str(c.get("title", "")))
        hook = html.escape(str(c.get("hook", "")))
        ctype = html.escape(str(c.get("type", "")))
        intent = html.escape(str(c.get("intent_bucket", "utile")))
        src = html.escape(str(c.get("source", "")))
        url = str(c.get("url", ""))
        link_html = f'<a href="{html.escape(url)}">{src or url}</a>' if url else src
        rows_html.append(
            f"""
            <article class="card">
              <div class="meta"><span class="badge">{ctype}</span> <span class="badge intent">{intent}</span> {link_html}</div>
              <h3>{title}</h3>
              <p>{hook}</p>
            </article>
            """
        )

    menu_html = ""
    if menus:
        sugg = html.escape(str(menus.get("suggested_energy", "normale")))
        variants = menus.get("variants", {})
        menu_items = []
        for level in ("scarico", "normale", "carico"):
            v = variants.get(level, {})
            menu_items.append(
                f"<li><strong>{level.upper()}</strong> — Piatto: {html.escape(str(v.get('piatto', '-')))} | "
                f"Contorno: {html.escape(str(v.get('contorno', '-')))} | "
                f"Dessert: {html.escape(str(v.get('dessert', '-')))}</li>"
            )
        menu_html = f"""
        <section class="menu-box">
          <h2>Menu del giorno (suggerito: {sugg})</h2>
          <ul>{"".join(menu_items)}</ul>
        </section>
        """

    mode_tag = "Giornata senza novità (Focus & Pulizia)" if no_news else "Briefing Mattutino"
    return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<title>MorningAI {date_str}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; color: #18181b; margin: 28px; line-height: 1.45; }}
  h1 {{ margin: 0 0 4px 0; font-size: 22px; }}
  .sub {{ color: #52525b; font-size: 13px; margin-bottom: 18px; }}
  .menu-box {{ background: #f4f4f5; border-left: 4px solid #2563eb; padding: 12px 16px; margin-bottom: 20px; border-radius: 6px; }}
  .menu-box h2 {{ margin: 0 0 8px 0; font-size: 15px; }}
  .menu-box ul {{ margin: 0; padding-left: 18px; font-size: 13px; }}
  .card {{ border: 1px solid #e4e4e7; border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; page-break-inside: avoid; }}
  .card h3 {{ margin: 4px 0; font-size: 15px; }}
  .card p {{ margin: 0; font-size: 13px; color: #3f3f46; }}
  .meta {{ font-size: 11px; color: #71717a; }}
  .badge {{ background: #e4e4e7; color: #18181b; padding: 1px 6px; border-radius: 4px; font-weight: 600; }}
  .badge.intent {{ background: #dbeafe; color: #1e40af; }}
</style>
</head>
<body>
  <h1>MorningAI — {date_str}</h1>
  <div class="sub">{mode_tag} · Schede: {len(cards)}</div>
  {menu_html}
  {"".join(rows_html)}
</body>
</html>
"""


def generate_pdf_briefing(cfg: dict[str, Any], digest: dict[str, Any], skip: bool = False) -> Path | None:
    if skip or not cfg.get("modules", {}).get("pdf_briefing", True):
        return None
    briefings_dir = mc.resolve_path(cfg["paths"]["briefings"])
    briefings_dir.mkdir(parents=True, exist_ok=True)
    date_str = digest.get("date", mc.local_today_str())
    html_path = briefings_dir / f"morning-{date_str}.html"
    pdf_path = briefings_dir / f"morning-{date_str}.pdf"
    html_path.write_text(_render_html(digest), encoding="utf-8")

    edge = Path(cfg.get("runtime", {}).get("edge_path", ""))
    if not edge.exists():
        return None

    cmd = [
        str(edge),
        "--headless",
        "--disable-gpu",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, creationflags=creationflags, check=False)
    return pdf_path if pdf_path.exists() else None


def send_ntfy(
    cfg: dict[str, Any],
    *,
    title: str,
    message: str,
    priority: str = "default",
    dry_run: bool = False,
) -> dict[str, Any]:
    ncfg = cfg.get("integrations", {}).get("ntfy", {})
    if not ncfg.get("enabled", False):
        return {"sent": False, "reason": "disabled"}
    topic = (ncfg.get("topic") or "").strip()
    if not topic or topic == "morningai-cambia-questo-topic":
        return {"sent": False, "reason": "placeholder_topic"}
    if dry_run:
        return {"sent": False, "reason": "dry_run"}

    url = f"{ncfg.get('server_url', 'https://ntfy.sh').rstrip('/')}/{topic}"
    # Sicurezza: nessun app_token viene mai trasmesso su ntfy
    req = urllib.request.Request(
        url,
        data=message.encode("utf-8"),
        headers={
            "Title": title[:120],
            "Priority": priority,
            "Tags": "robot,sparkles",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return {"sent": 200 <= resp.status < 300, "status": resp.status}
    except urllib.error.URLError as exc:
        return {"sent": False, "reason": str(exc)}
