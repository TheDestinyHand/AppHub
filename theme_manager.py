"""
Store dei Temi dichiarativi (apphub_theme_v1) — 100% Python stdlib, zero codice eseguibile.
Valida rigorosamente allowlist token CSS, vieta @import/url(/expression(/javascript:/<>,
gestisce temi built-in e custom in <DATA_DIR>/themes/<id>.json.
"""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any

THEME_FORMAT = "apphub_theme_v1"
MAX_THEME_BYTES = 64 * 1024
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")

ALLOWED_TOKENS = {
    "--bg",
    "--surface-lowest",
    "--surface-low",
    "--surface",
    "--surface-high",
    "--surface-highest",
    "--text",
    "--muted",
    "--text-muted",
    "--line",
    "--accent",
    "--accent-hover",
    "--accent-soft",
    "--accent-text",
    "--on-accent",
    "--radius",
    "--radius-sm",
    "--radius-md",
    "--radius-lg",
    "--radius-xl",
    "--border-width",
    "--border-style",
    "--font-sans",
    "--mascot-body",
    "--mascot-rim",
    "--mascot-accent",
    "--mascot-eye",
}

_FORBIDDEN_SUBSTRINGS = ("@import", "url(", "expression(", "javascript:", "<", ">", ";", "}")
VALID_MASCOT_SKINS = ("default", "minimal", "blueprint", "ink")

BUILTIN_THEMES: dict[str, dict[str, Any]] = {
    "originale": {
        "format": THEME_FORMAT,
        "id": "originale",
        "name": "Originale (AppHub)",
        "description": "Tema base AppHub Material 3 Expressive con accento indaco morbido.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "dark",
        "preview_colors": ["#0D0E12", "#171921", "#7B8CDE"],
        "mascot_skin": "default",
        "builtin": True,
        "tokens": {
            "--bg": "#0D0E12",
            "--surface-lowest": "#090A0D",
            "--surface-low": "#12141A",
            "--surface": "#171921",
            "--surface-high": "#212430",
            "--surface-highest": "#282C3A",
            "--text": "#F4F4F6",
            "--muted": "#9FA5B5",
            "--text-muted": "#9FA5B5",
            "--line": "rgba(255, 255, 255, 0.08)",
            "--accent": "#7B8CDE",
            "--accent-hover": "#6A7BD1",
            "--accent-soft": "rgba(123, 140, 222, 0.18)",
            "--accent-text": "#C5CEFA",
            "--on-accent": "#0F1222",
            "--radius": "20px",
            "--radius-sm": "14px",
            "--radius-md": "20px",
            "--radius-lg": "24px",
            "--radius-xl": "28px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#1C1C20",
            "--mascot-rim": "rgba(244, 244, 246, 0.24)",
            "--mascot-accent": "#7B8CDE",
            "--mascot-eye": "#C5CEFA",
        },
        "light_tokens": {
            "--bg": "#F4F5F8",
            "--surface-lowest": "#ECEEF3",
            "--surface-low": "#F8F9FC",
            "--surface": "#FFFFFF",
            "--surface-high": "#E9ECF2",
            "--surface-highest": "#DFE3EC",
            "--text": "#12141C",
            "--muted": "#555B6E",
            "--text-muted": "#555B6E",
            "--line": "rgba(18, 20, 28, 0.10)",
            "--accent": "#4F5BD5",
            "--accent-hover": "#404CB8",
            "--accent-soft": "rgba(79, 91, 213, 0.12)",
            "--accent-text": "#3944A8",
            "--on-accent": "#FFFFFF",
            "--mascot-body": "#1C1C20",
            "--mascot-rim": "rgba(20, 20, 26, 0.26)",
            "--mascot-accent": "#4F5BD5",
            "--mascot-eye": "#7B8CDE",
        },
    },
    "m3_expressive": {
        "format": THEME_FORMAT,
        "id": "m3_expressive",
        "name": "M3 Expressive",
        "description": "Notte profonda calda, card tonali 24px e accento indaco-viola vivido.",
        "author": "AppHub",
        "version": "1.2.0",
        "mode": "dark",
        "preview_colors": ["#0F1014", "#1F222C", "#8B7CF6"],
        "mascot_skin": "default",
        "builtin": True,
        "tokens": {
            "--bg": "#0F1014",
            "--surface-lowest": "#0B0C10",
            "--surface-low": "#171920",
            "--surface": "#1F222C",
            "--surface-high": "#2A2E3B",
            "--surface-highest": "#353A4A",
            "--text": "#F1F3F8",
            "--muted": "#A3AABB",
            "--text-muted": "#A3AABB",
            "--line": "rgba(255, 255, 255, 0.08)",
            "--accent": "#8B7CF6",
            "--accent-soft": "rgba(139, 124, 246, 0.18)",
            "--accent-text": "#D1C9FF",
            "--radius": "22px",
            "--radius-sm": "14px",
            "--radius-md": "22px",
            "--radius-lg": "26px",
            "--radius-xl": "28px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#242836",
            "--mascot-rim": "rgba(209, 201, 255, 0.28)",
            "--mascot-accent": "#8B7CF6",
            "--mascot-eye": "#D1C9FF",
        },
        "light_tokens": {
            "--bg": "#F5F3FF",
            "--surface-lowest": "#ECE8FF",
            "--surface-low": "#FAF9FF",
            "--surface": "#FFFFFF",
            "--surface-high": "#EAE6FB",
            "--surface-highest": "#DDD7F6",
            "--text": "#1D1B2A",
            "--muted": "#5C5873",
            "--text-muted": "#5C5873",
            "--line": "rgba(29, 27, 42, 0.10)",
            "--accent": "#6D5CE7",
            "--accent-soft": "rgba(109, 92, 231, 0.12)",
            "--accent-text": "#4E3FC4",
            "--mascot-body": "#1C1C20",
            "--mascot-rim": "rgba(29, 27, 42, 0.26)",
            "--mascot-accent": "#6D5CE7",
            "--mascot-eye": "#8B7CF6",
        },
    },
    "swiss": {
        "format": THEME_FORMAT,
        "id": "swiss",
        "name": "Stile Svizzero",
        "description": "Alto contrasto tecnico, bordi netti 1px, angoli 2px e rosso segnale #D52B1E.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "dark",
        "preview_colors": ["#0A0A0A", "#141414", "#D52B1E"],
        "mascot_skin": "minimal",
        "builtin": True,
        "tokens": {
            "--bg": "#0A0A0A",
            "--surface-lowest": "#050505",
            "--surface-low": "#101010",
            "--surface": "#141414",
            "--surface-high": "#1C1C1C",
            "--surface-highest": "#242424",
            "--text": "#F4F4F0",
            "--muted": "#A1A19A",
            "--text-muted": "#A1A19A",
            "--line": "#32322F",
            "--accent": "#D52B1E",
            "--accent-hover": "#B52419",
            "--accent-soft": "rgba(213, 43, 30, 0.18)",
            "--accent-text": "#FF5A4E",
            "--on-accent": "#FFFFFF",
            "--radius": "2px",
            "--radius-sm": "2px",
            "--radius-md": "2px",
            "--radius-lg": "4px",
            "--radius-xl": "4px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#141414",
            "--mascot-rim": "rgba(244, 244, 240, 0.30)",
            "--mascot-accent": "#D52B1E",
            "--mascot-eye": "#FF5A4E",
        },
        "light_tokens": {
            "--bg": "#F4F4F0",
            "--surface-lowest": "#ECECE6",
            "--surface-low": "#F9F9F6",
            "--surface": "#FFFFFF",
            "--surface-high": "#E8E8E2",
            "--surface-highest": "#DCDCD4",
            "--text": "#0A0A0A",
            "--muted": "#52524E",
            "--text-muted": "#52524E",
            "--line": "#C8C8C0",
            "--accent": "#D52B1E",
            "--accent-hover": "#B52419",
            "--accent-soft": "rgba(213, 43, 30, 0.11)",
            "--accent-text": "#A61F15",
            "--on-accent": "#FFFFFF",
            "--mascot-body": "#141414",
            "--mascot-rim": "rgba(10, 10, 10, 0.28)",
            "--mascot-accent": "#D52B1E",
            "--mascot-eye": "#D52B1E",
        },
    },
    "graphite": {
        "format": THEME_FORMAT,
        "id": "graphite",
        "name": "Grafite Neutro",
        "description": "Minimalismo tecnico silenzioso e contrasto bilanciato.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "dark",
        "preview_colors": ["#0D0D0F", "#1A1A1F", "#7C8AA5"],
        "mascot_skin": "minimal",
        "builtin": True,
        "tokens": {
            "--bg": "#0D0D0F",
            "--surface-lowest": "#09090B",
            "--surface-low": "#121216",
            "--surface": "#16161A",
            "--surface-high": "#1E1E24",
            "--surface-highest": "#27272F",
            "--text": "#E6E8EC",
            "--muted": "#9095A0",
            "--text-muted": "#9095A0",
            "--line": "#2C2C36",
            "--accent": "#7C8AA5",
            "--accent-soft": "rgba(124, 138, 165, 0.16)",
            "--accent-text": "#B0BDD4",
            "--radius": "10px",
            "--radius-sm": "8px",
            "--radius-md": "10px",
            "--radius-lg": "14px",
            "--radius-xl": "18px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#18181D",
            "--mascot-rim": "rgba(230, 232, 236, 0.24)",
            "--mascot-accent": "#7C8AA5",
            "--mascot-eye": "#B0BDD4",
        },
        "light_tokens": {
            "--bg": "#F3F4F6",
            "--surface-lowest": "#E9ECEF",
            "--surface-low": "#F9FAFB",
            "--surface": "#FFFFFF",
            "--surface-high": "#EAECEF",
            "--surface-highest": "#DFE2E7",
            "--text": "#111318",
            "--muted": "#565B66",
            "--text-muted": "#565B66",
            "--line": "rgba(17, 24, 39, 0.12)",
            "--accent": "#4F5D78",
            "--accent-soft": "rgba(79, 93, 120, 0.12)",
            "--accent-text": "#3A465C",
            "--mascot-body": "#18181D",
            "--mascot-rim": "rgba(17, 19, 24, 0.25)",
            "--mascot-accent": "#4F5D78",
            "--mascot-eye": "#7C8AA5",
        },
    },
    "carta_calda": {
        "format": THEME_FORMAT,
        "id": "carta_calda",
        "name": "Carta Calda",
        "description": "Editoriale morbido e riposante, ideale per Libri e Mente Studio.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "light",
        "preview_colors": ["#FAF6EE", "#EFE8DA", "#B54A2A"],
        "mascot_skin": "ink",
        "builtin": True,
        "tokens": {
            "--bg": "#FAF6EE",
            "--surface-lowest": "#FFFDF8",
            "--surface-low": "#F4EFE4",
            "--surface": "#EFE8DA",
            "--surface-high": "#E6DEC9",
            "--surface-highest": "#DDD3BA",
            "--text": "#231F1B",
            "--muted": "#6B6155",
            "--text-muted": "#6B6155",
            "--line": "#D6CCB7",
            "--accent": "#B54A2A",
            "--accent-soft": "rgba(181, 74, 42, 0.14)",
            "--accent-text": "#8F361B",
            "--radius": "14px",
            "--radius-sm": "10px",
            "--radius-md": "14px",
            "--radius-lg": "20px",
            "--radius-xl": "24px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#231F1B",
            "--mascot-rim": "rgba(35, 31, 27, 0.28)",
            "--mascot-accent": "#B54A2A",
            "--mascot-eye": "#F4EFE4",
        },
        "dark_tokens": {
            "--bg": "#151311",
            "--surface-lowest": "#100E0C",
            "--surface-low": "#1A1714",
            "--surface": "#201D19",
            "--surface-high": "#2A2520",
            "--surface-highest": "#352F29",
            "--text": "#F5EFE6",
            "--muted": "#B8AD9E",
            "--text-muted": "#B8AD9E",
            "--line": "#3A332B",
            "--accent": "#D4704E",
            "--accent-soft": "rgba(212, 112, 78, 0.18)",
            "--accent-text": "#F2A58A",
            "--mascot-body": "#231F1B",
            "--mascot-rim": "rgba(245, 239, 230, 0.24)",
            "--mascot-accent": "#D4704E",
            "--mascot-eye": "#F2A58A",
        },
        "light_tokens": {
            "--bg": "#FAF6EE",
            "--surface-lowest": "#FFFDF8",
            "--surface-low": "#F4EFE4",
            "--surface": "#EFE8DA",
            "--surface-high": "#E6DEC9",
            "--surface-highest": "#DDD3BA",
            "--text": "#231F1B",
            "--muted": "#6B6155",
            "--text-muted": "#6B6155",
            "--line": "#D6CCB7",
            "--accent": "#B54A2A",
            "--accent-soft": "rgba(181, 74, 42, 0.14)",
            "--accent-text": "#8F361B",
            "--mascot-body": "#231F1B",
            "--mascot-rim": "rgba(35, 31, 27, 0.28)",
            "--mascot-accent": "#B54A2A",
            "--mascot-eye": "#F4EFE4",
        },
    },
    "bento": {
        "format": THEME_FORMAT,
        "id": "bento",
        "name": "Bento Morbido",
        "description": "Superfici arrotondate e tono blu-ardesia pulito.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "dark",
        "preview_colors": ["#10141A", "#1A2029", "#4C8BF5"],
        "mascot_skin": "default",
        "builtin": True,
        "tokens": {
            "--bg": "#10141A",
            "--surface-lowest": "#0B0E13",
            "--surface-low": "#151A22",
            "--surface": "#1A2029",
            "--surface-high": "#232B37",
            "--surface-highest": "#2C3645",
            "--text": "#ECF1F8",
            "--muted": "#9AA5B4",
            "--text-muted": "#9AA5B4",
            "--line": "#2E3848",
            "--accent": "#4C8BF5",
            "--accent-soft": "rgba(76, 139, 245, 0.18)",
            "--accent-text": "#89B4FA",
            "--radius": "18px",
            "--radius-sm": "12px",
            "--radius-md": "18px",
            "--radius-lg": "24px",
            "--radius-xl": "28px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#1C232D",
            "--mascot-rim": "rgba(236, 241, 248, 0.24)",
            "--mascot-accent": "#4C8BF5",
            "--mascot-eye": "#89B4FA",
        },
        "light_tokens": {
            "--bg": "#EEF2F7",
            "--surface-lowest": "#E3E8F0",
            "--surface-low": "#F6F8FB",
            "--surface": "#FFFFFF",
            "--surface-high": "#E5EAF2",
            "--surface-highest": "#D9E0EB",
            "--text": "#111827",
            "--muted": "#525B6B",
            "--text-muted": "#525B6B",
            "--line": "rgba(15, 23, 42, 0.10)",
            "--accent": "#2563EB",
            "--accent-soft": "rgba(37, 99, 235, 0.11)",
            "--accent-text": "#1D4ED8",
            "--mascot-body": "#1C232D",
            "--mascot-rim": "rgba(17, 24, 39, 0.26)",
            "--mascot-accent": "#2563EB",
            "--mascot-eye": "#4C8BF5",
        },
    },
    "botanico": {
        "format": THEME_FORMAT,
        "id": "botanico",
        "name": "Botanico",
        "description": "Toni naturali e verdi calmi, perfetto per Orto.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "dark",
        "preview_colors": ["#0F1511", "#18221B", "#4F9A65"],
        "mascot_skin": "default",
        "builtin": True,
        "tokens": {
            "--bg": "#0F1511",
            "--surface-lowest": "#0A0F0C",
            "--surface-low": "#141C16",
            "--surface": "#18221B",
            "--surface-high": "#212E25",
            "--surface-highest": "#2A3B2F",
            "--text": "#EAF2EC",
            "--muted": "#95A89B",
            "--text-muted": "#95A89B",
            "--line": "#2F4235",
            "--accent": "#4F9A65",
            "--accent-soft": "rgba(79, 154, 101, 0.18)",
            "--accent-text": "#86CFA0",
            "--radius": "18px",
            "--radius-sm": "12px",
            "--radius-md": "18px",
            "--radius-lg": "24px",
            "--radius-xl": "28px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#1B241E",
            "--mascot-rim": "rgba(234, 242, 236, 0.24)",
            "--mascot-accent": "#4F9A65",
            "--mascot-eye": "#86CFA0",
        },
        "light_tokens": {
            "--bg": "#F1F6F2",
            "--surface-lowest": "#E5EFE7",
            "--surface-low": "#F7FBF8",
            "--surface": "#FFFFFF",
            "--surface-high": "#E5EFE7",
            "--surface-highest": "#D7E5DA",
            "--text": "#17241B",
            "--muted": "#4F6455",
            "--text-muted": "#4F6455",
            "--line": "rgba(23, 36, 27, 0.12)",
            "--accent": "#2E7D47",
            "--accent-soft": "rgba(46, 125, 71, 0.12)",
            "--accent-text": "#1F5D33",
            "--mascot-body": "#1B241E",
            "--mascot-rim": "rgba(23, 36, 27, 0.26)",
            "--mascot-accent": "#2E7D47",
            "--mascot-eye": "#4F9A65",
        },
    },
    "officina": {
        "format": THEME_FORMAT,
        "id": "officina",
        "name": "Officina",
        "description": "Alto contrasto ambra/antracite, bordi marcati per Palestra Pro.",
        "author": "AppHub",
        "version": "1.1.0",
        "mode": "dark",
        "preview_colors": ["#101012", "#1B1B1E", "#E68A1E"],
        "mascot_skin": "blueprint",
        "builtin": True,
        "tokens": {
            "--bg": "#101012",
            "--surface-lowest": "#0A0A0B",
            "--surface-low": "#151518",
            "--surface": "#1B1B1E",
            "--surface-high": "#25252A",
            "--surface-highest": "#303037",
            "--text": "#F5F3EF",
            "--muted": "#A39E96",
            "--text-muted": "#A39E96",
            "--line": "#383530",
            "--accent": "#E68A1E",
            "--accent-hover": "#C97515",
            "--accent-soft": "rgba(230, 138, 30, 0.18)",
            "--accent-text": "#FFB454",
            "--on-accent": "#120D05",
            "--radius": "10px",
            "--radius-sm": "6px",
            "--radius-md": "10px",
            "--radius-lg": "14px",
            "--radius-xl": "18px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#1D1C1A",
            "--mascot-rim": "rgba(245, 243, 239, 0.26)",
            "--mascot-accent": "#E68A1E",
            "--mascot-eye": "#FFB454",
        },
        "light_tokens": {
            "--bg": "#F7F3EC",
            "--surface-lowest": "#EDE7DC",
            "--surface-low": "#FCF9F4",
            "--surface": "#FFFFFF",
            "--surface-high": "#ECE5DA",
            "--surface-highest": "#E0D7C9",
            "--text": "#1D1A16",
            "--muted": "#615A50",
            "--text-muted": "#615A50",
            "--line": "#CFC6B8",
            "--accent": "#C26B0E",
            "--accent-hover": "#A25709",
            "--accent-soft": "rgba(194, 107, 14, 0.12)",
            "--accent-text": "#934D05",
            "--on-accent": "#FFFFFF",
            "--mascot-body": "#1D1C1A",
            "--mascot-rim": "rgba(29, 26, 22, 0.28)",
            "--mascot-accent": "#C26B0E",
            "--mascot-eye": "#E68A1E",
        },
    },
    "piovoso": {
        "format": THEME_FORMAT,
        "id": "piovoso",
        "name": "Piovoso",
        "description": "Ardesia azzurra calma in doppia variante scura e chiara.",
        "author": "AppHub",
        "version": "1.0.0",
        "mode": "dark",
        "preview_colors": ["#0E141B", "#16202B", "#5B9BD5"],
        "mascot_skin": "minimal",
        "builtin": True,
        "tokens": {
            "--bg": "#0E141B",
            "--surface-lowest": "#090E13",
            "--surface-low": "#121A23",
            "--surface": "#16202B",
            "--surface-high": "#1F2D3C",
            "--surface-highest": "#293A4D",
            "--text": "#EBF2F8",
            "--muted": "#94A8BC",
            "--text-muted": "#94A8BC",
            "--line": "#2B3D50",
            "--accent": "#5B9BD5",
            "--accent-hover": "#4686BF",
            "--accent-soft": "rgba(91, 155, 213, 0.18)",
            "--accent-text": "#9BC8F0",
            "--on-accent": "#0B1520",
            "--radius": "16px",
            "--radius-sm": "10px",
            "--radius-md": "16px",
            "--radius-lg": "22px",
            "--radius-xl": "26px",
            "--border-width": "1px",
            "--border-style": "solid",
            "--mascot-body": "#16202B",
            "--mascot-rim": "rgba(235, 242, 248, 0.24)",
            "--mascot-accent": "#5B9BD5",
            "--mascot-eye": "#9BC8F0",
        },
        "dark_tokens": {
            "--bg": "#0E141B",
            "--surface-lowest": "#090E13",
            "--surface-low": "#121A23",
            "--surface": "#16202B",
            "--surface-high": "#1F2D3C",
            "--surface-highest": "#293A4D",
            "--text": "#EBF2F8",
            "--muted": "#94A8BC",
            "--text-muted": "#94A8BC",
            "--line": "#2B3D50",
            "--accent": "#5B9BD5",
            "--accent-hover": "#4686BF",
            "--accent-soft": "rgba(91, 155, 213, 0.18)",
            "--accent-text": "#9BC8F0",
            "--on-accent": "#0B1520",
            "--mascot-body": "#16202B",
            "--mascot-rim": "rgba(235, 242, 248, 0.24)",
            "--mascot-accent": "#5B9BD5",
            "--mascot-eye": "#9BC8F0",
        },
        "light_tokens": {
            "--bg": "#EDF2F7",
            "--surface-lowest": "#E2E8F0",
            "--surface-low": "#F7FAFC",
            "--surface": "#FFFFFF",
            "--surface-high": "#E3EAF2",
            "--surface-highest": "#D4DEE9",
            "--text": "#13202E",
            "--muted": "#4F6478",
            "--text-muted": "#4F6478",
            "--line": "rgba(19, 32, 46, 0.12)",
            "--accent": "#2B6CB0",
            "--accent-hover": "#21558E",
            "--accent-soft": "rgba(43, 108, 176, 0.12)",
            "--accent-text": "#1E4E82",
            "--on-accent": "#FFFFFF",
            "--mascot-body": "#16202B",
            "--mascot-rim": "rgba(19, 32, 46, 0.28)",
            "--mascot-accent": "#2B6CB0",
            "--mascot-eye": "#5B9BD5",
        },
    },
}


def validate_theme_pack(obj: Any) -> dict[str, Any]:
    """Valida rigorosamente un pacchetto `apphub_theme_v1`. Solleva ValueError se non valido."""
    if not isinstance(obj, dict):
        raise ValueError("Il tema deve essere un oggetto JSON.")
    raw_bytes = len(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
    if raw_bytes > MAX_THEME_BYTES:
        raise ValueError(f"Tema troppo grande ({raw_bytes} byte > {MAX_THEME_BYTES}).")
    if obj.get("format") != THEME_FORMAT:
        raise ValueError(f"Formato tema non valido: atteso '{THEME_FORMAT}'.")
    tid = str(obj.get("id") or "").strip().lower()
    if not _ID_RE.match(tid):
        raise ValueError("ID tema non valido (usa lettere minuscole, numeri, '-' o '_').")
    name = str(obj.get("name") or tid).strip()[:60]
    desc = str(obj.get("description") or "").strip()[:180]
    author = str(obj.get("author") or "custom").strip()[:60]
    ver = str(obj.get("version") or "1.0.0").strip()[:24]
    mode = str(obj.get("mode") or "dark").strip().lower()
    if mode not in ("dark", "light"):
        raise ValueError("mode deve essere 'dark' o 'light'.")

    raw_tokens = obj.get("tokens")
    if not isinstance(raw_tokens, dict) or not raw_tokens:
        raise ValueError("tokens deve essere un dizionario non vuoto di variabili CSS.")
    clean_tokens: dict[str, str] = {}
    for k, v in raw_tokens.items():
        ks = str(k).strip()
        if ks not in ALLOWED_TOKENS:
            raise ValueError(f"Token CSS non consentito: {ks}")
        vs = str(v).strip()
        low = vs.lower()
        if any(bad in low for bad in _FORBIDDEN_SUBSTRINGS):
            raise ValueError(f"Valore non sicuro nel token {ks}.")
        if len(vs) > 120:
            raise ValueError(f"Valore troppo lungo nel token {ks}.")
        clean_tokens[ks] = vs

    preview = obj.get("preview_colors")
    if isinstance(preview, list) and len(preview) >= 3:
        clean_prev = [str(c).strip() for c in preview[:3] if _HEX_RE.match(str(c).strip())]
    else:
        clean_prev = []
    if len(clean_prev) < 3:
        clean_prev = [
            clean_tokens.get("--bg", "#101014"),
            clean_tokens.get("--surface", "#1C1C22"),
            clean_tokens.get("--accent", "#D52B1E"),
        ]

    skin = str(obj.get("mascot_skin") or "default").strip().lower()
    if skin not in VALID_MASCOT_SKINS:
        skin = "default"

    return {
        "format": THEME_FORMAT,
        "id": tid,
        "name": name,
        "description": desc,
        "author": author,
        "version": ver,
        "mode": mode,
        "preview_colors": clean_prev,
        "mascot_skin": skin,
        "builtin": False,
        "tokens": clean_tokens,
    }


def _themes_dir(data_dir: Path) -> Path:
    d = data_dir / "themes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_themes(data_dir: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [dict(t) for t in BUILTIN_THEMES.values()]
    tdir = data_dir / "themes"
    if tdir.is_dir():
        for fp in sorted(tdir.glob("*.json")):
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                clean = validate_theme_pack(raw)
                clean["builtin"] = False
                if clean["id"] not in BUILTIN_THEMES:
                    out.append(clean)
            except Exception:
                continue
    return out


def install_theme(data_dir: Path, payload: dict[str, Any] | None = None, url: str = "") -> dict[str, Any]:
    obj = payload
    if url:
        u = str(url).strip()
        if not u.lower().startswith("https://"):
            raise ValueError("Solo URL https:// consentiti per l'importazione di temi.")
        req = urllib.request.Request(u, headers={"User-Agent": "AppHub-ThemeStore/1.0"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw_bytes = resp.read(MAX_THEME_BYTES + 1)
            if len(raw_bytes) > MAX_THEME_BYTES:
                raise ValueError(f"Tema remoto troppo grande (max {MAX_THEME_BYTES} byte).")
            obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    clean = validate_theme_pack(obj)
    if clean["id"] in BUILTIN_THEMES:
        raise ValueError(f"Non puoi sovrascrivere il tema integrato '{clean['id']}'.")
    dst = _themes_dir(data_dir) / f"{clean['id']}.json"
    tmp = dst.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(dst)
    return clean


def _compute_accent_derivatives(accent_hex: str, mode: str = "dark") -> dict[str, str]:
    s = str(accent_hex or "").strip()
    if not re.match(r"^#[0-9a-fA-F]{6}$", s):
        return {}
    r = int(s[1:3], 16)
    g = int(s[3:5], 16)
    b = int(s[5:7], 16)

    def _lin(c: int) -> float:
        v = c / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    on_accent = "#111111" if lum > 0.45 else "#FFFFFF"
    hr, hg, hb = max(0, int(r * 0.84)), max(0, int(g * 0.84)), max(0, int(b * 0.84))
    hover = f"#{hr:02X}{hg:02X}{hb:02X}"
    alpha = 0.12 if mode == "light" else 0.18
    soft = f"rgba({r}, {g}, {b}, {alpha})"
    if mode == "light":
        tr, tg, tb = (int(r * 0.65), int(g * 0.65), int(b * 0.65)) if lum > 0.35 else (r, g, b)
    else:
        if lum < 0.32:
            tr = int(r + (255 - r) * 0.38)
            tg = int(g + (255 - g) * 0.38)
            tb = int(b + (255 - b) * 0.38)
        else:
            tr, tg, tb = r, g, b
    return {
        "--accent": s.upper(),
        "--accent-hover": hover,
        "--accent-text": f"#{tr:02X}{tg:02X}{tb:02X}",
        "--accent-soft": soft,
        "--on-accent": on_accent,
    }


def _save_theme_file(data_dir: Path, theme_obj: dict[str, Any]) -> dict[str, Any]:
    clean = validate_theme_pack(theme_obj)
    if theme_obj.get("parent_id"):
        clean["parent_id"] = str(theme_obj["parent_id"])
    if theme_obj.get("source"):
        clean["source"] = str(theme_obj["source"])
    dst = _themes_dir(data_dir) / f"{clean['id']}.json"
    tmp = dst.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(dst)
    return clean


def _get_repo_and_branches(base_dir: Path, data_dir: Path, channel: str = "") -> tuple[str, list[str]]:
    slug = "TheDestinyHand/AppHub"
    ch = str(channel or "").strip().lower()
    prefs_p = data_dir / "preferences.json"
    if prefs_p.is_file():
        try:
            prefs = json.loads(prefs_p.read_text(encoding="utf-8"))
            if isinstance(prefs, dict):
                if prefs.get("update_repo_slug"):
                    slug = str(prefs["update_repo_slug"]).strip()
                if not ch:
                    ch = str(prefs.get("update_channel") or "").strip().lower()
        except Exception:
            pass
    v_p = base_dir / "version.json"
    if v_p.is_file() and not ch:
        try:
            vo = json.loads(v_p.read_text(encoding="utf-8"))
            ch = str(vo.get("channel") or "beta").strip().lower()
        except Exception:
            ch = "beta"
    branches = ["beta", "main"] if ch == "beta" else ["main", "beta"]
    return slug, branches


def _fetch_remote_registry(slug: str, branches: list[str], timeout: float = 8.0) -> tuple[dict[str, Any], str]:
    last_err = "Impossibile raggiungere il catalogo temi."
    for br in branches:
        url = f"https://raw.githubusercontent.com/{slug}/{br}/themes/registry.json"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AppHub-ThemeStore/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(MAX_THEME_BYTES + 1)
                if len(raw) > MAX_THEME_BYTES:
                    raise ValueError("Catalogo temi troppo grande.")
                data = json.loads(raw.decode("utf-8", errors="replace"))
                if isinstance(data, dict) and isinstance(data.get("themes"), list):
                    return data, br
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
    raise RuntimeError(last_err)


def fetch_remote_themes(
    base_dir: Path,
    data_dir: Path,
    channel: str = "",
    force: bool = False,
) -> dict[str, Any]:
    _ = force
    slug, branches = _get_repo_and_branches(base_dir, data_dir, channel=channel)
    try:
        reg, used_branch = _fetch_remote_registry(slug, branches, timeout=8.0)
    except Exception as exc:
        return {"ok": False, "error": f"Catalogo GitHub non raggiungibile: {exc}", "themes": []}

    local_map = {t["id"]: t for t in list_themes(data_dir)}
    out: list[dict[str, Any]] = []
    for item in reg.get("themes") or []:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id") or "").strip().lower()
        rel_file = str(item.get("file") or f"{tid}.json").strip().lstrip("/")
        if not _ID_RE.match(tid) or ".." in rel_file:
            continue
        dl_url = f"https://raw.githubusercontent.com/{slug}/{used_branch}/themes/{rel_file}"
        loc = local_map.get(tid)
        installed = loc is not None
        rem_ver = str(item.get("version") or "1.0.0")
        upd_avail = bool(installed and str(loc.get("version") or "") != rem_ver and not loc.get("builtin"))
        out.append({
            "id": tid,
            "name": str(item.get("name") or tid),
            "description": str(item.get("description") or ""),
            "author": str(item.get("author") or "AppHub"),
            "version": rem_ver,
            "mode": str(item.get("mode") or "dark"),
            "preview_colors": list(item.get("preview_colors") or ["#0A0A0A", "#141414", "#D52B1E"])[:3],
            "file": rel_file,
            "download_url": dl_url,
            "installed": installed,
            "update_available": upd_avail,
        })
    return {
        "ok": True,
        "repo_slug": slug,
        "branch": used_branch,
        "updated_at": str(reg.get("updated_at") or ""),
        "themes": out,
    }


def install_remote_theme(base_dir: Path, data_dir: Path, theme_id: str, channel: str = "") -> dict[str, Any]:
    tid = str(theme_id or "").strip().lower()
    if not _ID_RE.match(tid):
        raise ValueError("ID tema non valido.")
    if tid in BUILTIN_THEMES:
        raise ValueError(f"Il tema '{tid}' è già integrato.")
    slug, branches = _get_repo_and_branches(base_dir, data_dir, channel=channel)
    reg, used_branch = _fetch_remote_registry(slug, branches, timeout=8.0)
    entry = next((x for x in (reg.get("themes") or []) if isinstance(x, dict) and str(x.get("id") or "").strip().lower() == tid), None)
    if not entry:
        raise ValueError(f"Tema '{tid}' non trovato nel catalogo GitHub.")
    rel_file = str(entry.get("file") or f"{tid}.json").strip().lstrip("/")
    if ".." in rel_file:
        raise ValueError("Percorso tema remoto non valido.")
    url = f"https://raw.githubusercontent.com/{slug}/{used_branch}/themes/{rel_file}"
    req = urllib.request.Request(url, headers={"User-Agent": "AppHub-ThemeStore/1.0"})
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        raw_bytes = resp.read(MAX_THEME_BYTES + 1)
        if len(raw_bytes) > MAX_THEME_BYTES:
            raise ValueError(f"Tema remoto troppo grande (max {MAX_THEME_BYTES} byte).")
        obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    clean = validate_theme_pack(obj)
    clean["source"] = "github"
    return _save_theme_file(data_dir, clean)


def get_theme(data_dir: Path, theme_id: str) -> dict[str, Any] | None:
    tid = str(theme_id or "").strip().lower()
    if tid in BUILTIN_THEMES:
        return json.loads(json.dumps(BUILTIN_THEMES[tid]))
    if not _ID_RE.match(tid):
        return None
    fp = data_dir / "themes" / f"{tid}.json"
    if fp.is_file():
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            clean = validate_theme_pack(raw)
            clean["builtin"] = False
            if raw.get("parent_id"):
                clean["parent_id"] = str(raw["parent_id"])
            return clean
        except Exception:
            return None
    return None


def duplicate_theme(data_dir: Path, theme_id: str, new_name: str = "") -> dict[str, Any]:
    src = get_theme(data_dir, theme_id)
    if not src:
        raise ValueError(f"Tema '{theme_id}' non trovato.")
    base_slug = re.sub(r"[^a-z0-9_-]", "_", f"{src['id']}_copy".lower())[:30].strip("_-") or "custom"
    tdir = _themes_dir(data_dir)
    cand = base_slug
    idx = 2
    while cand in BUILTIN_THEMES or (tdir / f"{cand}.json").exists():
        cand = f"{base_slug}_{idx}"
        idx += 1
    copy_name = (new_name or f"{src['name']} (Copia)").strip()[:60]
    copy_obj = {
        "format": THEME_FORMAT,
        "id": cand,
        "name": copy_name,
        "description": str(src.get("description") or "")[:180],
        "author": "custom",
        "version": "1.0.0",
        "mode": src.get("mode", "dark"),
        "preview_colors": list(src.get("preview_colors") or []),
        "mascot_skin": src.get("mascot_skin", "default"),
        "parent_id": src["id"],
        "builtin": False,
        "tokens": dict(src.get("tokens") or {}),
    }
    return _save_theme_file(data_dir, copy_obj)


def update_theme(data_dir: Path, theme_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    tid = str(theme_id or "").strip().lower()
    if tid in BUILTIN_THEMES:
        raise ValueError("Non puoi modificare direttamente un tema integrato. Crea prima una copia.")
    cur = get_theme(data_dir, tid)
    if not cur:
        raise ValueError(f"Tema '{tid}' non trovato.")
    if isinstance(patch.get("name"), str) and patch["name"].strip():
        cur["name"] = patch["name"].strip()[:60]
    if patch.get("mode") in ("dark", "light"):
        cur["mode"] = str(patch["mode"])
    tokens = dict(cur.get("tokens") or {})
    raw_t = patch.get("tokens")
    if isinstance(raw_t, dict):
        if "--accent" in raw_t:
            deriv = _compute_accent_derivatives(str(raw_t["--accent"]), cur["mode"])
            tokens.update(deriv)
        for k, v in raw_t.items():
            ks = str(k).strip()
            if ks not in ALLOWED_TOKENS:
                continue
            vs = str(v).strip()
            if vs:
                tokens[ks] = vs
        if "--muted" in tokens:
            tokens["--text-muted"] = tokens["--muted"]
        if "--radius" in tokens:
            tokens.setdefault("--radius-md", tokens["--radius"])
            tokens["--radius-md"] = tokens["--radius"]
    cur["tokens"] = tokens
    cur["preview_colors"] = [
        tokens.get("--bg", "#0A0A0A"),
        tokens.get("--surface", "#141414"),
        tokens.get("--accent", "#D52B1E"),
    ]
    return _save_theme_file(data_dir, cur)


def delete_theme(data_dir: Path, theme_id: str) -> bool:
    tid = str(theme_id or "").strip().lower()
    if tid in BUILTIN_THEMES:
        raise ValueError("I temi integrati non possono essere eliminati.")
    if not _ID_RE.match(tid):
        raise ValueError("ID tema non valido.")
    fp = data_dir / "themes" / f"{tid}.json"
    if not fp.is_file():
        return False
    fp.unlink()
    return True
