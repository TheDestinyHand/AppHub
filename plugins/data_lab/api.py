"""
Plugin autonomo `data_lab` — Micro-esploratore dataset locali (stdlib pura).
DB dedicato: `data/plugins/data_lab.db`.
CSV salvati in: `data/plugins/data_lab_files/`.
Supporta upload CSV locale, import 1-tap dagli export CSV di benchmark_ai/palestra/umore_mente/spese_budget,
profilazione colonne, correlazione Pearson, istogrammi/scatter dati e export report `.md` per portfolio GitHub.
"""

from __future__ import annotations

import csv
import io
import math
import re
import sqlite3
import statistics
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import morning_core as mc
import morning_plugins

DATA_FILES_DIR = morning_plugins.PLUGIN_DATA_DIR / "data_lab_files"

IMPORTABLE_PLUGINS = {
    "benchmark_ai": ("Benchmark AI (llama_runs)", "/export.csv"),
    "palestra": ("Palestra (allenamenti)", "/export.csv"),
    "umore_mente": ("Umore & Mente (diario)", "/export.csv"),
    "spese_budget": ("Spese & Budget (movimenti)", "/export.csv"),
    "film_serie": ("Film & Serie TV (videoteca)", "/export.csv"),
    "libri": ("Libri & Lettura (libreria)", "/export.csv"),
    "orto": ("Orto & Vasi (raccolti e diario)", "/export.csv"),
    "backlog_giochi": ("Backlog Giochi (€/ora)", "/export.csv"),
    "manutenzione_casa_auto": ("Manutenzione Casa & Auto (storico)", "/export.csv"),
}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'csv_upload',
    file_path TEXT NOT NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    col_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS saved_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    markdown_report TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    DATA_FILES_DIR.mkdir(parents=True, exist_ok=True)


def _slug(s: str) -> str:
    out = re.sub(r"[^a-zA-Z0-9_-]+", "_", (s or "dataset").strip()).strip("_").lower()
    return out[:48] or "dataset"


def _parse_csv_text(text: str) -> tuple[list[str], list[dict[str, str]]]:
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return [], []
    sample = cleaned[:4096]
    delim = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delim = dialect.delimiter
    except Exception:
        if sample.count(";") > sample.count(","):
            delim = ";"
    reader = csv.DictReader(io.StringIO(cleaned), delimiter=delim)
    headers = [str(h or "").strip() for h in (reader.fieldnames or []) if h is not None]
    rows: list[dict[str, str]] = []
    for row in reader:
        if row is None:
            continue
        clean_row = {str(k or "").strip(): ("" if v is None else str(v).strip()) for k, v in row.items() if k is not None}
        if any(clean_row.values()):
            rows.append(clean_row)
    return headers, rows


def _to_float(val: str) -> float | None:
    s = (val or "").strip()
    if not s or s.lower() in {"nan", "null", "none", "na", "n/a", "-"}:
        return None
    # Gestione virgola decimale solo se non c'è già il punto
    if "," in s and "." not in s and s.count(",") == 1:
        s = s.replace(",", ".")
    try:
        f = float(s)
        if math.isfinite(f):
            return f
    except Exception:
        return None
    return None


def _histogram(nums: list[float], buckets: int = 8) -> list[dict[str, Any]]:
    if not nums:
        return []
    mn = min(nums)
    mx = max(nums)
    if mx == mn:
        return [{"label": f"{mn:.2f}", "min": mn, "max": mx, "count": len(nums)}]
    step = (mx - mn) / buckets
    counts = [0] * buckets
    for v in nums:
        idx = int((v - mn) / step)
        if idx >= buckets:
            idx = buckets - 1
        counts[idx] += 1
    out = []
    for i in range(buckets):
        lo = mn + i * step
        hi = lo + step
        out.append({
            "label": f"{lo:.1f}–{hi:.1f}",
            "min": round(lo, 3),
            "max": round(hi, 3),
            "count": counts[i],
        })
    return out


def _profile_dataset(csv_path: Path) -> dict[str, Any]:
    text = csv_path.read_text(encoding="utf-8", errors="replace")
    headers, rows = _parse_csv_text(text)
    n_rows = len(rows)
    columns_profile: list[dict[str, Any]] = []
    numeric_cols: list[str] = []
    null_pcts: list[float] = []

    for col in headers:
        raw_vals = [r.get(col, "") for r in rows]
        non_null = [v for v in raw_vals if v != "" and v.lower() not in {"null", "none", "nan"}]
        null_cnt = n_rows - len(non_null)
        null_pct = round((null_cnt / n_rows) * 100.0, 1) if n_rows else 0.0
        null_pcts.append(null_pct)
        card = len(set(non_null))

        nums = [f for v in non_null if (f := _to_float(v)) is not None]
        dates = [v for v in non_null if DATE_RE.match(v)]

        if non_null and len(nums) / len(non_null) >= 0.85:
            col_type = "numerica"
            numeric_cols.append(col)
            entry: dict[str, Any] = {
                "name": col,
                "inferred_type": col_type,
                "null_count": null_cnt,
                "null_pct": null_pct,
                "non_null_count": len(non_null),
                "cardinality": card,
                "min": round(min(nums), 4),
                "max": round(max(nums), 4),
                "mean": round(statistics.mean(nums), 4),
                "median": round(statistics.median(nums), 4),
                "std": round(statistics.stdev(nums), 4) if len(nums) >= 2 else 0.0,
                "histogram": _histogram(nums, buckets=8),
                "top_values": [],
            }
        elif non_null and len(dates) / len(non_null) >= 0.8:
            col_type = "data"
            top = Counter(non_null).most_common(5)
            entry = {
                "name": col,
                "inferred_type": col_type,
                "null_count": null_cnt,
                "null_pct": null_pct,
                "non_null_count": len(non_null),
                "cardinality": card,
                "min": min(dates),
                "max": max(dates),
                "top_values": [{"value": k, "count": c, "pct": round(c / len(non_null) * 100, 1)} for k, c in top],
            }
        else:
            avg_len = (sum(len(v) for v in non_null) / len(non_null)) if non_null else 0.0
            col_type = "categorica" if (card <= 30 or (n_rows > 0 and card / max(1, len(non_null)) <= 0.45 and avg_len <= 40)) else "testo"
            top = Counter(non_null).most_common(5)
            entry = {
                "name": col,
                "inferred_type": col_type,
                "null_count": null_cnt,
                "null_pct": null_pct,
                "non_null_count": len(non_null),
                "cardinality": card,
                "top_values": [{"value": k[:60], "count": c, "pct": round(c / len(non_null) * 100, 1)} for k, c in top],
            }
        columns_profile.append(entry)

    return {
        "row_count": n_rows,
        "col_count": len(headers),
        "avg_null_pct": round(statistics.mean(null_pcts), 1) if null_pcts else 0.0,
        "numeric_columns": numeric_cols,
        "columns": columns_profile,
        "sample_rows": rows[:8],
        "headers": headers,
    }


def _pearson(csv_path: Path, col_x: str, col_y: str) -> dict[str, Any]:
    text = csv_path.read_text(encoding="utf-8", errors="replace")
    _, rows = _parse_csv_text(text)
    pairs: list[tuple[float, float]] = []
    for r in rows:
        fx = _to_float(r.get(col_x, ""))
        fy = _to_float(r.get(col_y, ""))
        if fx is not None and fy is not None:
            pairs.append((fx, fy))
    n = len(pairs)
    if n < 2:
        return {"x": col_x, "y": col_y, "n": n, "r": None, "strength": "dati insufficienti", "points": []}
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx = statistics.mean(xs)
    my = statistics.mean(ys)
    num = sum((a - mx) * (b - my) for a, b in pairs)
    den_x = math.sqrt(sum((a - mx) ** 2 for a in xs))
    den_y = math.sqrt(sum((b - my) ** 2 for b in ys))
    if den_x == 0 or den_y == 0:
        r_val = 0.0
    else:
        r_val = round(num / (den_x * den_y), 4)
    ar = abs(r_val)
    sign = "positiva" if r_val >= 0 else "negativa"
    if ar >= 0.7:
        strength = f"forte {sign}"
    elif ar >= 0.4:
        strength = f"moderata {sign}"
    elif ar >= 0.2:
        strength = f"debole {sign}"
    else:
        strength = "trascurabile"
    # Downsample a max 200 punti per SVG fluido
    step = max(1, n // 200)
    pts = [{"x": round(pairs[i][0], 4), "y": round(pairs[i][1], 4)} for i in range(0, n, step)][:200]
    return {"x": col_x, "y": col_y, "n": n, "r": r_val, "strength": strength, "points": pts}


def _build_markdown_report(ds: dict[str, Any], prof: dict[str, Any], csv_path: Path) -> str:
    lines = [
        f"# Data Profile Report — {ds['name']}",
        "",
        f"- **Fonte:** `{ds['source_type']}`",
        f"- **Dimensioni:** **{prof['row_count']} righe** × **{prof['col_count']} colonne**",
        f"- **Valori nulli medi:** `{prof['avg_null_pct']}%`",
        f"- **Generato il:** `{datetime.now().strftime('%Y-%m-%d %H:%M')}` (via MorningAI Data Lab)",
        "",
        "## Panoramica Colonne",
        "",
        "| Colonna | Tipo | Nulli (%) | Cardinalità | Riepilogo |",
        "|---|---|---:|---:|---|",
    ]
    for c in prof["columns"]:
        if c["inferred_type"] == "numerica":
            summ = f"min `{c['min']}` · med `{c['median']}` · media `{c['mean']}` · max `{c['max']}` · std `{c['std']}`"
        elif c["inferred_type"] == "data":
            summ = f"`{c.get('min', '')}` → `{c.get('max', '')}`"
        else:
            top3 = ", ".join(f"`{t['value']}` ({t['count']})" for t in (c.get("top_values") or [])[:3])
            summ = top3 or "—"
        lines.append(f"| `{c['name']}` | {c['inferred_type']} | {c['null_pct']}% | {c['cardinality']} | {summ} |")

    num_cols = prof.get("numeric_columns") or []
    if len(num_cols) >= 2:
        corrs: list[tuple[float, str, str, float, str]] = []
        # Max prime 8 colonne numeriche per restare istantanei
        sub_cols = num_cols[:8]
        for i in range(len(sub_cols)):
            for j in range(i + 1, len(sub_cols)):
                res = _pearson(csv_path, sub_cols[i], sub_cols[j])
                if res["r"] is not None:
                    corrs.append((abs(res["r"]), sub_cols[i], sub_cols[j], res["r"], res["strength"]))
        corrs.sort(key=lambda x: x[0], reverse=True)
        if corrs:
            lines.extend([
                "",
                "## Correlazioni principali (Pearson)",
                "",
                "| Variabile X | Variabile Y | Pearson r | Forza |",
                "|---|---|---:|---|",
            ])
            for _, x, y, r_val, strength in corrs[:6]:
                lines.append(f"| `{x}` | `{y}` | `{r_val:+.4f}` | {strength} |")

    lines.extend([
        "",
        "---",
        "*Report generato localmente in Python stdlib (nessuna dipendenza esterna).*",
        "",
    ])
    return "\n".join(lines)


def _save_csv_dataset(conn: sqlite3.Connection, name: str, source_type: str, csv_text: str) -> dict[str, Any]:
    headers, rows = _parse_csv_text(csv_text)
    if not headers:
        raise ValueError("CSV vuoto o privo di intestazioni.")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"{_slug(name)}_{ts}.csv"
    fpath = (DATA_FILES_DIR / fname).resolve()
    fpath.write_text(csv_text.lstrip("\ufeff"), encoding="utf-8")
    now = mc.utc_now_iso()
    cur = conn.execute(
        "INSERT INTO datasets(name, source_type, file_path, row_count, col_count, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (name, source_type, str(fpath), len(rows), len(headers), now),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM datasets WHERE id=?", (cur.lastrowid,)).fetchone())


def handle(
    method: str,
    subpath: str,
    query: dict[str, list[str]],
    body: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    conn = ctx["connect_db"]()
    try:
        _init_db(conn)
        sub = subpath.rstrip("/") or "/"

        # GET /summary
        if method == "GET" and sub == "/summary":
            cnt = conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"]
            rep_cnt = conn.execute("SELECT COUNT(*) AS c FROM saved_reports").fetchone()["c"]
            last = conn.execute("SELECT name, row_count FROM datasets ORDER BY id DESC LIMIT 1").fetchone()
            summary = f"{cnt} dataset · {rep_cnt} report MD" + (f" · ultimo: {last['name']} ({last['row_count']} righe)" if last else "")
            return 200, {"summary": summary, "dataset_count": cnt, "report_count": rep_cnt}

        # GET /datasets
        if method == "GET" and sub == "/datasets":
            rows = [dict(r) for r in conn.execute("SELECT * FROM datasets ORDER BY id DESC").fetchall()]
            return 200, {
                "datasets": rows,
                "importable_plugins": [
                    {"id": k, "label": v[0]} for k, v in IMPORTABLE_PLUGINS.items()
                ],
            }

        # POST /datasets/upload
        if method == "POST" and sub == "/datasets/upload":
            name = str(body.get("name") or "Dataset CSV").strip()
            csv_text = str(body.get("csv_text") or "")
            if not csv_text.strip():
                return 400, {"error": "empty_csv", "message": "Contenuto CSV vuoto."}
            try:
                ds = _save_csv_dataset(conn, name, "csv_upload", csv_text)
            except ValueError as exc:
                return 400, {"error": "invalid_csv", "message": str(exc)}
            return 201, {"ok": True, "dataset": ds}

        # POST /datasets/import-plugin
        if method == "POST" and sub == "/datasets/import-plugin":
            pid = str(body.get("plugin_id") or "").strip()
            if pid not in IMPORTABLE_PLUGINS:
                return 400, {"error": "unsupported_plugin", "message": f"Plugin non supportato: {pid}"}
            label, export_sub = IMPORTABLE_PLUGINS[pid]
            host = morning_plugins.PluginHost()
            st_code, payload = host.dispatch_api(pid, "GET", export_sub, {}, {}, ctx["cfg"])
            if st_code != 200 or not isinstance(payload, dict) or "_raw_bytes" not in payload:
                return 400, {
                    "error": "plugin_export_failed",
                    "message": f"Impossibile esportare da '{pid}' (status {st_code}). Assicurati che il plugin sia attivo.",
                }
            csv_text = payload["_raw_bytes"].decode("utf-8", errors="replace")
            custom_name = str(body.get("name") or f"{label} ({datetime.now().strftime('%Y-%m-%d')})").strip()
            try:
                ds = _save_csv_dataset(conn, custom_name, "export_plugin", csv_text)
            except ValueError as exc:
                return 400, {"error": "invalid_csv", "message": str(exc)}
            return 201, {"ok": True, "dataset": ds, "source_plugin": pid}

        # GET /datasets/{id}/profile
        m_prof = re.match(r"^/datasets/(\d+)/profile$", sub)
        if method == "GET" and m_prof:
            ds_id = int(m_prof.group(1))
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            ds = dict(row)
            fpath = Path(ds["file_path"])
            if not fpath.is_file():
                return 404, {"error": "file_missing", "message": "File CSV non trovato su disco."}
            prof = _profile_dataset(fpath)
            return 200, {"dataset": ds, "profile": prof}

        # GET /datasets/{id}/corr-matrix
        m_cm = re.match(r"^/datasets/(\d+)/corr-matrix$", sub)
        if method == "GET" and m_cm:
            ds_id = int(m_cm.group(1))
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            fpath = Path(row["file_path"])
            if not fpath.is_file():
                return 404, {"error": "file_missing"}
            prof = _profile_dataset(fpath)
            cols = (prof.get("numeric_columns") or [])[:12]
            matrix: list[list[float | None]] = []
            for cx in cols:
                line: list[float | None] = []
                for cy in cols:
                    if cx == cy:
                        line.append(1.0)
                    else:
                        res = _pearson(fpath, cx, cy)
                        line.append(res["r"] if (res["n"] >= 3 and res["r"] is not None) else None)
                matrix.append(line)
            # Costruisci anche la tabella Markdown pronta per README
            md_lines = []
            if cols:
                md_lines.append("## Matrice di correlazione (Pearson r)")
                md_lines.append("")
                md_lines.append("| | " + " | ".join(f"`{c}`" for c in cols) + " |")
                md_lines.append("|---|" + "---|" * len(cols))
                for i, cx in enumerate(cols):
                    vals = " | ".join(f"`{v:+.2f}`" if v is not None else "—" for v in matrix[i])
                    md_lines.append(f"| `{cx}` | {vals} |")
            return 200, {
                "dataset_id": ds_id,
                "columns": cols,
                "matrix": matrix,
                "markdown_table": "\n".join(md_lines),
            }

        # GET /datasets/{id}/correlate?x=...&y=...
        m_corr = re.match(r"^/datasets/(\d+)/correlate$", sub)
        if method == "GET" and m_corr:
            ds_id = int(m_corr.group(1))
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            col_x = (query.get("x") or [""])[0].strip()
            col_y = (query.get("y") or [""])[0].strip()
            if not col_x or not col_y:
                return 400, {"error": "missing_columns", "message": "Specifica x e y."}
            fpath = Path(row["file_path"])
            if not fpath.is_file():
                return 404, {"error": "file_missing"}
            return 200, _pearson(fpath, col_x, col_y)

        # GET /datasets/{id}/report.md
        m_rmd = re.match(r"^/datasets/(\d+)/report\.md$", sub)
        if method == "GET" and m_rmd:
            ds_id = int(m_rmd.group(1))
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            ds = dict(row)
            fpath = Path(ds["file_path"])
            if not fpath.is_file():
                return 404, {"error": "file_missing"}
            prof = _profile_dataset(fpath)
            md = _build_markdown_report(ds, prof, fpath)
            return 200, {
                "_raw_bytes": md.encode("utf-8"),
                "_content_type": "text/markdown; charset=utf-8",
                "_filename": f"{_slug(ds['name'])}_report.md",
            }

        # POST /datasets/{id}/report (genera e salva in saved_reports)
        m_rep = re.match(r"^/datasets/(\d+)/report$", sub)
        if method == "POST" and m_rep:
            ds_id = int(m_rep.group(1))
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            ds = dict(row)
            fpath = Path(ds["file_path"])
            if not fpath.is_file():
                return 404, {"error": "file_missing"}
            prof = _profile_dataset(fpath)
            md = _build_markdown_report(ds, prof, fpath)
            title = str(body.get("title") or f"Report — {ds['name']}").strip()
            now = mc.utc_now_iso()
            cur = conn.execute(
                "INSERT INTO saved_reports(dataset_id, title, markdown_report, created_at) VALUES (?, ?, ?, ?)",
                (ds_id, title, md, now),
            )
            conn.commit()
            rep = dict(conn.execute("SELECT * FROM saved_reports WHERE id=?", (cur.lastrowid,)).fetchone())
            return 201, {"ok": True, "report": rep}

        # GET /reports
        if method == "GET" and sub == "/reports":
            ds_filter = (query.get("dataset_id") or [""])[0].strip()
            if ds_filter.isdigit():
                rows = [dict(r) for r in conn.execute("SELECT * FROM saved_reports WHERE dataset_id=? ORDER BY id DESC LIMIT 30", (int(ds_filter),)).fetchall()]
            else:
                rows = [dict(r) for r in conn.execute("SELECT * FROM saved_reports ORDER BY id DESC LIMIT 30").fetchall()]
            return 200, {"reports": rows}

        # DELETE /datasets/{id}
        m_del = re.match(r"^/datasets/(\d+)$", sub)
        if method == "DELETE" and m_del:
            ds_id = int(m_del.group(1))
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
            if not row:
                return 404, {"error": "not_found"}
            fpath = Path(row["file_path"])
            try:
                if fpath.is_file() and fpath.parent == DATA_FILES_DIR.resolve():
                    fpath.unlink()
            except Exception:
                pass
            conn.execute("DELETE FROM saved_reports WHERE dataset_id=?", (ds_id,))
            conn.execute("DELETE FROM datasets WHERE id=?", (ds_id,))
            conn.commit()
            return 200, {"ok": True, "deleted_id": ds_id}

        return 404, {"error": "not_found", "subpath": sub}
    finally:
        conn.close()
