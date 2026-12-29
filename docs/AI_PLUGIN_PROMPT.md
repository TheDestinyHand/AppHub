# Pre-prompt universale per creare Plugin AppHub / PersonalHub con qualsiasi AI

Copia e incolla questo blocco in qualsiasi AI per generare un plugin `.zip` autonomo compatibile con **AppHub / PersonalHub** **senza toccare il core**.

---

```text
Agisci come ingegnere Python/Web pragmatico. Crea un plugin autonomo per AppHub / PersonalHub
compatibile con `plugin_installer.py` (stato iniziale forzato a `dormant`, nessuna modifica al core).

## 1. Struttura obbligatoria dello `.zip`
Alla radice dell'archivio (o dentro una sola cartella wrapper `<plugin_id>/`):
- `manifest.json` (UTF-8 senza BOM)
- `api.py` (Python 3 stdlib puro, zero dipendenze esterne pesanti)
- `view.js` (ES module vanilla, zero framework/CDN esterni)

## 2. Schema reale `manifest.json`
Campi obbligatori verificati dall'installer (`id` solo minuscole/numeri/underscore, regex `^[a-z][a-z0-9_]{1,40}$`):
{
  "id": "mio_plugin",
  "name": "Nome Plugin",
  "description": "Descrizione breve in una riga.",
  "icon": "grid",
  "version": "1.0.0",
  "enabled": true,
  "season_status": "dormant",
  "home_summary_endpoint": "/api/p/mio_plugin/summary",
  "db_name": "mio_plugin.db"
}

## 3. Contratto backend `api.py`
Esponi esattamente la funzione:
  def handle(method: str, subpath: str, query: dict, body: dict, ctx: dict) -> tuple[int, dict]:

Regole obbligatorie:
- Apri SOLO il tuo database SQLite dedicato tramite `conn = ctx["connect_db"]()` e chiudilo sempre in `finally: conn.close()`.
- Crea le tabelle in modo idempotente (`CREATE TABLE IF NOT EXISTS ...`).
- Implementa sempre `GET` su `("", "/", "/summary")` restituendo:
  `{"plugin": "<id>", "headline": "<dato sintetico>", "subline": "<dettaglio breve>"}`
- Usa solo Python 3 stdlib (zero PyTorch, OpenCV, requests, pandas obbligatori).
- Funziona al 100% anche in modalità `zero_ai` (fallback deterministico se nessun LLM è attivo).
- Niente path assoluti, niente token, niente segreti cablati nel codice, niente accessi ad altri plugin.
- Deve passare `python -m py_compile api.py`.

## 4. Contratto frontend `view.js`
Esponi la funzione ES module:
  export async function mount(container, host) { ... return () => {}; }

Helper disponibili su `host`:
- `host.api(path, options)` (chiamate relative `/api/p/<id>/...`, gestisce CSRF e timeout)
- `host.toast(msg)`
- `host.esc(str)` (usa SEMPRE escape HTML su testi utente/server)
- `host.setNav(tabs, activeId, onSelect)` (array `[{ id, label }]`)
- `host.setHeaderAction(html, onClick)`
- `host.syncTabUrl(tabId, replace)`
- `host.registerTabHandler(fn)`
- `host.startTask({ id, label, pluginId, route })` / `host.tasks` (barra operazioni lunghe)
- `host.exitToHub()`

Stile UI:
- Riusa SOLO i token CSS centralizzati in `web/theme.css`:
  `--bg`, `--bg-elevated`, `--surface`, `--line`, `--line-strong`, `--text`, `--text-muted`,
  `--accent`, `--accent-text`, `--ok`, `--warn`, `--danger`, `--font-sans`, `--font-mono`.
- Zero librerie/CDN esterni, SVG inline monocromatici, `font-variant-numeric: tabular-nums`.
- Responsive a partire da `390px` (mobile-first).

## 5. Voce `registry.json` (per distribuzione opzionale)
{
  "id": "mio_plugin",
  "name": "Nome Plugin",
  "version": "1.0.0",
  "description": "Descrizione breve.",
  "author": "Autore",
  "category": "produttivita",
  "ai_tier": "zero_ai",
  "tags": ["offline", "locale"],
  "zip_url": "https://.../zips/mio_plugin-1.0.0.zip",
  "sha256": "<sha256_esadecimale_minuscolo>",
  "size_kb": 4.2,
  "requires_python": true,
  "updated_at": "2026-12-29T00:00:00+00:00",
  "permissions_note": "Legge e scrive solo il proprio DB SQLite dedicato."
}
```
