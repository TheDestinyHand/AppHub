"""
MorningAI — Vision 2-passaggi, impronte visive (dHash + palette RGB) e dizionario correzioni.
Solo Python 3 stdlib (zero PyTorch / OpenCV).

Tabelle idempotenti in `data/state.db`:
- `vision_queue`: coda 2-passaggi `phone_draft` -> `pc_refined` -> `user_final`
- `vision_corrections`: memoria errori OCR / tag / negozi
- `visual_fingerprints`: impronte leggere (64-bit dHash + palette 3 RGB) per capi/prodotti confermati
"""

from __future__ import annotations

import base64
import json
import math
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Callable

import morning_core as mc

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS vision_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_event_id TEXT UNIQUE NOT NULL,
    domain TEXT NOT NULL,
    store_name TEXT DEFAULT '',
    keep_image INTEGER NOT NULL DEFAULT 0,
    temp_image_path TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued_pc',
    phone_draft_json TEXT DEFAULT '{}',
    pc_refined_json TEXT DEFAULT '{}',
    user_final_json TEXT DEFAULT '{}',
    diff_summary_json TEXT DEFAULT '[]',
    dhash_hex TEXT DEFAULT '',
    palette_json TEXT DEFAULT '[]',
    model_mobile TEXT DEFAULT '',
    model_pc TEXT DEFAULT '',
    error_msg TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vision_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    store_name TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL,
    corrected_text TEXT NOT NULL,
    field_name TEXT NOT NULL DEFAULT 'item_name',
    hits_count INTEGER NOT NULL DEFAULT 1,
    last_seen_at TEXT NOT NULL,
    UNIQUE(domain, store_name, raw_text, field_name)
);

CREATE TABLE IF NOT EXISTS visual_fingerprints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    label TEXT NOT NULL,
    dhash_hex TEXT NOT NULL,
    palette_json TEXT NOT NULL DEFAULT '[]',
    meta_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    UNIQUE(domain, entity_id)
);
"""


def vision_queue_tmp_dir() -> Path:
    d = mc.DATA_DIR / "vision_queue_tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def _safe_json(val: Any, default: Any) -> Any:
    if isinstance(val, (dict, list)):
        return val
    if not val:
        return default
    try:
        return json.loads(str(val))
    except Exception:
        return default


def _norm_store(store_name: str | None) -> str:
    return str(store_name or "").strip().lower()


def _unlink_safe(path_str: str | None) -> bool:
    if not path_str:
        return False
    try:
        p = Path(str(path_str))
        if p.is_file():
            p.unlink(missing_ok=True)
            return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Impronte visive leggere (dHash 64-bit + palette RGB)
# ---------------------------------------------------------------------------

def hamming_distance_hex(h1: str, h2: str) -> int:
    """Distanza di Hamming (0..64) tra due stringhe esadecimali da 16 caratteri."""
    s1 = str(h1 or "").strip().lower()
    s2 = str(h2 or "").strip().lower()
    if not s1 or not s2:
        return 64
    try:
        v1 = int(s1, 16)
        v2 = int(s2, 16)
    except ValueError:
        return 64
    return (v1 ^ v2).bit_count()


def palette_similarity(p1: list[list[float]] | list[Any], p2: list[list[float]] | list[Any]) -> float:
    """Similarità 0..1 tra due palette RGB (liste di triple [r, g, b] 0..255)."""
    if not p1 or not p2:
        return 0.0
    max_dist = math.sqrt(255.0 ** 2 * 3.0)
    sims: list[float] = []
    for c1 in p1[:3]:
        if not (isinstance(c1, (list, tuple)) and len(c1) >= 3):
            continue
        best = 0.0
        for c2 in p2[:3]:
            if not (isinstance(c2, (list, tuple)) and len(c2) >= 3):
                continue
            d = math.sqrt(
                (float(c1[0]) - float(c2[0])) ** 2
                + (float(c1[1]) - float(c2[1])) ** 2
                + (float(c1[2]) - float(c2[2])) ** 2
            )
            best = max(best, max(0.0, 1.0 - d / max_dist))
        sims.append(best)
    return round(sum(sims) / len(sims), 4) if sims else 0.0


def find_known_matches(
    conn: sqlite3.Connection,
    domain: str,
    dhash_hex: str,
    palette: list[Any] | None = None,
    max_results: int = 3,
    threshold: float = 0.72,
) -> list[dict[str, Any]]:
    """Trova capi/prodotti già noti combinando distanza di Hamming dHash + palette RGB."""
    ensure_tables(conn)
    dom = str(domain or "").strip().lower()
    if dom.startswith("armadio"):
        dom = "armadio"
    elif dom.startswith("cucina") or dom == "dispensa":
        dom = "dispensa"
    rows = conn.execute("SELECT * FROM visual_fingerprints WHERE domain = ?", (dom,)).fetchall()
    matches: list[dict[str, Any]] = []
    pal = palette or []
    for r in rows:
        dist = hamming_distance_hex(dhash_hex, r["dhash_hex"])
        dh_sim = max(0.0, 1.0 - (dist / 64.0))
        r_pal = _safe_json(r["palette_json"], [])
        p_sim = palette_similarity(pal, r_pal) if (pal and r_pal) else dh_sim
        score = round(0.65 * dh_sim + 0.35 * p_sim, 4)
        if score >= threshold or dist <= 10:
            matches.append({
                "id": r["id"],
                "domain": r["domain"],
                "entity_id": r["entity_id"],
                "label": r["label"],
                "hamming_distance": dist,
                "palette_similarity": p_sim,
                "similarity_score": score,
                "possible_known": True,
                "meta": _safe_json(r["meta_json"], {}),
            })
    matches.sort(key=lambda x: (-x["similarity_score"], x["hamming_distance"]))
    return matches[: max(1, int(max_results))]


def upsert_fingerprint(
    conn: sqlite3.Connection,
    domain: str,
    entity_id: str,
    label: str,
    dhash_hex: str,
    palette: list[Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    ensure_tables(conn)
    if not dhash_hex or not entity_id or not label:
        return
    dom = "armadio" if str(domain).startswith("armadio") else "dispensa"
    now = mc.utc_now_iso()
    conn.execute(
        """
        INSERT INTO visual_fingerprints(domain, entity_id, label, dhash_hex, palette_json, meta_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(domain, entity_id) DO UPDATE SET
            label=excluded.label,
            dhash_hex=excluded.dhash_hex,
            palette_json=excluded.palette_json,
            meta_json=excluded.meta_json,
            updated_at=excluded.updated_at
        """,
        (
            dom,
            str(entity_id),
            str(label).strip(),
            str(dhash_hex).strip().lower(),
            json.dumps(palette or [], ensure_ascii=False),
            json.dumps(meta or {}, ensure_ascii=False),
            now,
        ),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Dizionario correzioni che "impara"
# ---------------------------------------------------------------------------

def _upsert_correction(
    conn: sqlite3.Connection,
    domain: str,
    store_name: str,
    raw_text: str,
    corrected_text: str,
    field_name: str,
) -> None:
    raw_c = str(raw_text or "").strip()
    cor_c = str(corrected_text or "").strip()
    if not raw_c or not cor_c or raw_c.lower() == cor_c.lower():
        return
    now = mc.utc_now_iso()
    conn.execute(
        """
        INSERT INTO vision_corrections(domain, store_name, raw_text, corrected_text, field_name, hits_count, last_seen_at)
        VALUES (?, ?, ?, ?, ?, 1, ?)
        ON CONFLICT(domain, store_name, raw_text, field_name) DO UPDATE SET
            corrected_text=excluded.corrected_text,
            hits_count=hits_count + 1,
            last_seen_at=excluded.last_seen_at
        """,
        (str(domain), _norm_store(store_name), raw_c, cor_c, str(field_name), now),
    )


def record_corrections_from_diff(
    conn: sqlite3.Connection,
    domain: str,
    store_name: str | None,
    before_obj: Any,
    after_obj: Any,
) -> list[dict[str, str]]:
    """Confronta due oggetti strutturati (draft vs refined o refined vs user_final) e salva le correzioni."""
    ensure_tables(conn)
    before = _safe_json(before_obj, {})
    after = _safe_json(after_obj, {})
    diffs: list[dict[str, str]] = []
    sn = _norm_store(store_name)

    if isinstance(before, dict) and isinstance(after, dict):
        # 1. Campi scalari tipici (armadio / meteo / singolo oggetto)
        for field in ("name", "label", "category", "primary_color", "subtype", "item_name"):
            bv = str(before.get(field) or "").strip()
            av = str(after.get(field) or "").strip()
            if bv and av and bv.lower() != av.lower():
                _upsert_correction(conn, domain, sn, bv, av, field)
                diffs.append({"field": field, "before": bv, "after": av})

        # 2. Liste di voci (`items`) per scontrini/dispensa
        b_items = before.get("items") if isinstance(before.get("items"), list) else []
        a_items = after.get("items") if isinstance(after.get("items"), list) else []
        for bi, ai in zip(b_items, a_items):
            if isinstance(bi, dict) and isinstance(ai, dict):
                b_name = str(bi.get("name") or bi.get("item_name") or "").strip()
                a_name = str(ai.get("name") or ai.get("item_name") or "").strip()
                if b_name and a_name and b_name.lower() != a_name.lower():
                    _upsert_correction(conn, domain, sn, b_name, a_name, "item_name")
                    diffs.append({"field": "item_name", "before": b_name, "after": a_name})
                for fld in ("category", "primary_color", "subtype"):
                    bv = str(bi.get(fld) or "").strip()
                    av = str(ai.get(fld) or "").strip()
                    if bv and av and bv.lower() != av.lower():
                        _upsert_correction(conn, domain, sn, bv, av, fld)
                        diffs.append({"field": fld, "before": bv, "after": av})
            elif isinstance(bi, str) and isinstance(ai, str) and bi.strip().lower() != ai.strip().lower():
                _upsert_correction(conn, domain, sn, bi, ai, "item_name")
                diffs.append({"field": "item_name", "before": bi.strip(), "after": ai.strip()})
        conn.commit()
    return diffs


def apply_known_ocr_corrections(
    conn: sqlite3.Connection,
    domain: str,
    store_name: str | None,
    parsed_obj: Any,
) -> Any:
    """Applica deterministicamente le correzioni note (`hits_count >= 1`)."""
    ensure_tables(conn)
    obj = _safe_json(parsed_obj, parsed_obj)
    if not isinstance(obj, dict):
        return obj
    sn = _norm_store(store_name)
    rows = conn.execute(
        """
        SELECT raw_text, corrected_text, field_name, store_name
        FROM vision_corrections
        WHERE domain = ? AND hits_count >= 1 AND (store_name = '' OR store_name = ?)
        ORDER BY CASE WHEN store_name = ? THEN 0 ELSE 1 END, hits_count DESC
        """,
        (str(domain), sn, sn),
    ).fetchall()
    if not rows:
        return obj
    lut: dict[tuple[str, str], str] = {}
    for r in rows:
        key = (str(r["field_name"]), str(r["raw_text"]).strip().lower())
        lut.setdefault(key, str(r["corrected_text"]))

    out = json.loads(json.dumps(obj, ensure_ascii=False))
    for field in ("name", "label", "category", "primary_color", "subtype", "item_name"):
        if field in out and isinstance(out[field], str):
            rep = lut.get((field, out[field].strip().lower()))
            if rep:
                out[field] = rep
    if isinstance(out.get("items"), list):
        new_items = []
        for it in out["items"]:
            if isinstance(it, dict):
                it2 = dict(it)
                for key_f, map_f in (("name", "item_name"), ("item_name", "item_name"), ("category", "category"), ("primary_color", "primary_color"), ("subtype", "subtype")):
                    if key_f in it2 and isinstance(it2[key_f], str):
                        rep = lut.get((map_f, it2[key_f].strip().lower()))
                        if rep:
                            it2[key_f] = rep
                new_items.append(it2)
            elif isinstance(it, str):
                rep = lut.get(("item_name", it.strip().lower()))
                new_items.append(rep or it)
            else:
                new_items.append(it)
        out["items"] = new_items
    return out


def get_few_shot_corrections_block(
    conn: sqlite3.Connection | None,
    domain: str,
    store_name: str = "",
    limit: int = 8,
) -> str:
    """Restituisce un blocco breve di esempi reali di correzione da iniettare nei prompt Vision PC."""
    if conn is None:
        return ""
    try:
        ensure_tables(conn)
        sn = _norm_store(store_name)
        rows = conn.execute(
            """
            SELECT raw_text, corrected_text, field_name
            FROM vision_corrections
            WHERE domain = ? AND (store_name = '' OR store_name = ?)
            ORDER BY CASE WHEN store_name = ? THEN 0 ELSE 1 END, hits_count DESC, last_seen_at DESC
            LIMIT ?
            """,
            (str(domain), sn, sn, int(limit)),
        ).fetchall()
        if not rows:
            return ""
        lines = [f'- "{r["raw_text"]}" -> "{r["corrected_text"]}" ({r["field_name"]})' for r in rows]
        return "Correzioni apprese dai tuoi feedback precedenti (rispettale quando riconosci le sigle):\n" + "\n".join(lines)
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Gestione coda 2-passaggi
# ---------------------------------------------------------------------------

def enqueue_draft(
    conn: sqlite3.Connection,
    *,
    client_event_id: str,
    domain: str,
    store_name: str = "",
    keep_image: bool = False,
    image_b64: str = "",
    phone_draft: Any = None,
    dhash_hex: str = "",
    palette: list[Any] | None = None,
    model_mobile: str = "",
) -> tuple[dict[str, Any], bool]:
    """Inserisce idempotentemente in `vision_queue` restituendo `(row_dict, created_new)`."""
    ensure_tables(conn)
    cid = str(client_event_id or f"vq_{uuid.uuid4().hex}").strip()
    existing = conn.execute("SELECT * FROM vision_queue WHERE client_event_id = ?", (cid,)).fetchone()
    if existing:
        return dict(existing), False

    tmp_path_str = ""
    if image_b64:
        b64_clean = str(image_b64).strip()
        if "," in b64_clean:
            b64_clean = b64_clean.split(",", 1)[1]
        raw_bytes = base64.b64decode(b64_clean)
        tdir = vision_queue_tmp_dir()
        tpath = tdir / f"{uuid.uuid4().hex}.jpg"
        tpath.write_bytes(raw_bytes)
        tmp_path_str = str(tpath)

    now = mc.utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO vision_queue(
            client_event_id, domain, store_name, keep_image, temp_image_path,
            status, phone_draft_json, dhash_hex, palette_json, model_mobile,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 'queued_pc', ?, ?, ?, ?, ?, ?)
        """,
        (
            cid,
            str(domain or "cucina_pantry").strip(),
            _norm_store(store_name),
            1 if keep_image else 0,
            tmp_path_str,
            json.dumps(phone_draft or {}, ensure_ascii=False),
            str(dhash_hex or "").strip().lower(),
            json.dumps(palette or [], ensure_ascii=False),
            str(model_mobile or ""),
            now,
            now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM vision_queue WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row), True


def process_queue_item(
    cfg: dict[str, Any],
    conn: sqlite3.Connection,
    item_id: int,
    refine_fn: Callable[[dict[str, Any], str, str], tuple[bool, dict[str, Any], str]] | None = None,
) -> dict[str, Any]:
    """
    Elabora una voce `queued_pc`.
    Se `keep_image == 0`, elimina subito il file temporaneo dopo la rifinitura.
    `refine_fn(row_dict, image_b64, few_shot_block) -> (ok, parsed_dict, model_name)` è usabile nei test.
    """
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM vision_queue WHERE id = ?", (int(item_id),)).fetchone()
    if not row:
        return {"ok": False, "error": "not_found"}
    rd = dict(row)
    now = mc.utc_now_iso()
    conn.execute("UPDATE vision_queue SET status='refining', updated_at=? WHERE id=?", (now, item_id))
    conn.commit()

    tmp_path = str(rd.get("temp_image_path") or "")
    img_b64 = ""
    if tmp_path and Path(tmp_path).is_file():
        img_b64 = base64.b64encode(Path(tmp_path).read_bytes()).decode("ascii")

    few_shot = get_few_shot_corrections_block(conn, rd["domain"], rd.get("store_name") or "")
    ok = False
    parsed: dict[str, Any] = {}
    model_used = ""
    err_msg = ""

    try:
        if refine_fn is not None:
            ok, parsed, model_used = refine_fn(rd, img_b64, few_shot)
        elif img_b64:
            import morning_vision
            prompt = (
                f"Analizza questa immagine per il dominio '{rd['domain']}' e restituisci SOLO JSON strutturato in italiano.\n"
                + (few_shot + "\n" if few_shot else "")
            )
            _code, res = morning_vision.run_vision_prompt(cfg, img_b64, prompt, owner=rd["domain"])
            ok = bool(res.get("ok"))
            parsed = res.get("parsed") if isinstance(res.get("parsed"), dict) else {}
            model_used = str(res.get("model_used") or "")
            if not ok:
                err_msg = str(res.get("reason") or res.get("hint") or "vision_failed")
        else:
            err_msg = "temp_image_missing"
    except Exception as exc:
        ok = False
        err_msg = str(exc)

    now2 = mc.utc_now_iso()
    if ok:
        parsed = apply_known_ocr_corrections(conn, rd["domain"], rd.get("store_name") or "", parsed)
        diffs = record_corrections_from_diff(conn, rd["domain"], rd.get("store_name") or "", rd.get("phone_draft_json"), parsed)
        new_tmp = tmp_path
        if int(rd.get("keep_image") or 0) == 0:
            _unlink_safe(tmp_path)
            new_tmp = ""
        conn.execute(
            """
            UPDATE vision_queue SET
                status='refined', pc_refined_json=?, diff_summary_json=?,
                model_pc=?, temp_image_path=?, error_msg='', updated_at=?
            WHERE id=?
            """,
            (json.dumps(parsed, ensure_ascii=False), json.dumps(diffs, ensure_ascii=False), model_used, new_tmp, now2, item_id),
        )
        conn.commit()
        return {"ok": True, "id": item_id, "status": "refined", "pc_refined": parsed, "diff_summary": diffs}

    conn.execute(
        "UPDATE vision_queue SET status='failed', error_msg=?, updated_at=? WHERE id=?",
        (err_msg[:300], now2, item_id),
    )
    conn.commit()
    return {"ok": False, "id": item_id, "status": "failed", "error": err_msg}


def confirm_queue_item(
    conn: sqlite3.Connection,
    item_id: int,
    user_final: dict[str, Any],
    *,
    entity_id: str = "",
    label: str = "",
) -> dict[str, Any]:
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM vision_queue WHERE id = ?", (int(item_id),)).fetchone()
    if not row:
        return {"ok": False, "error": "not_found"}
    rd = dict(row)
    base_before = _safe_json(rd.get("pc_refined_json"), {}) or _safe_json(rd.get("phone_draft_json"), {})
    diffs = record_corrections_from_diff(conn, rd["domain"], rd.get("store_name") or "", base_before, user_final)

    dom = str(rd["domain"] or "")
    if (dom.startswith("armadio") or dom.startswith("cucina_pantry")) and rd.get("dhash_hex"):
        eid = entity_id or str(user_final.get("entity_id") or f"vq_{item_id}")
        lbl = label or str(user_final.get("name") or user_final.get("label") or "").strip()
        if lbl:
            upsert_fingerprint(conn, dom, eid, lbl, rd["dhash_hex"], _safe_json(rd.get("palette_json"), []), user_final)

    _unlink_safe(rd.get("temp_image_path"))
    now = mc.utc_now_iso()
    conn.execute(
        """
        UPDATE vision_queue SET
            status='confirmed', user_final_json=?, diff_summary_json=?,
            temp_image_path='', updated_at=?
        WHERE id=?
        """,
        (json.dumps(user_final, ensure_ascii=False), json.dumps(diffs, ensure_ascii=False), now, item_id),
    )
    conn.commit()
    return {"ok": True, "id": item_id, "status": "confirmed", "diffs_saved": len(diffs)}


def get_client_cache(conn: sqlite3.Connection, max_corrections: int = 150, max_fingerprints: int = 300) -> dict[str, Any]:
    ensure_tables(conn)
    corrs = [
        dict(r)
        for r in conn.execute(
            "SELECT id, domain, store_name, raw_text, corrected_text, field_name, hits_count FROM vision_corrections ORDER BY hits_count DESC, last_seen_at DESC LIMIT ?",
            (int(max_corrections),),
        ).fetchall()
    ]
    fps = [
        {
            "id": r["id"],
            "domain": r["domain"],
            "entity_id": r["entity_id"],
            "label": r["label"],
            "dhash_hex": r["dhash_hex"],
            "palette": _safe_json(r["palette_json"], []),
            "meta": _safe_json(r["meta_json"], {}),
        }
        for r in conn.execute(
            "SELECT * FROM visual_fingerprints ORDER BY updated_at DESC LIMIT ?",
            (int(max_fingerprints),),
        ).fetchall()
    ]
    return {"ok": True, "corrections": corrs, "fingerprints": fps}


def export_dataset_jsonl(conn: sqlite3.Connection) -> str:
    """Esporta JSONL anonimo (zero immagini!) per regression test prompt o futuro fine-tuning."""
    ensure_tables(conn)
    rows = conn.execute(
        "SELECT domain, store_name, phone_draft_json, pc_refined_json, user_final_json, diff_summary_json, model_mobile, model_pc, created_at FROM vision_queue ORDER BY id ASC"
    ).fetchall()
    lines = []
    for r in rows:
        rec = {
            "domain": r["domain"],
            "store_name": r["store_name"],
            "phone_draft": _safe_json(r["phone_draft_json"], {}),
            "pc_refined": _safe_json(r["pc_refined_json"], {}),
            "user_final": _safe_json(r["user_final_json"], {}),
            "diff": _safe_json(r["diff_summary_json"], []),
            "model_mobile": r["model_mobile"],
            "model_pc": r["model_pc"],
            "created_at": r["created_at"],
        }
        lines.append(json.dumps(rec, ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")
