# Template Plugin — Personal Hub

Copia questa cartella in `plugins/<tuo_id>/`, aggiorna `manifest.json` (`id`, `name`, `home_summary_endpoint`, `db_name`) e riavvia il server.

## Contratto minimo
- `manifest.json`: metadati e endpoint summary.
- `api.py`: espone `handle(method, subpath, query, body, ctx)` su `/api/p/<id>/...` usando **solo** il proprio SQLite via `ctx["connect_db"]()`.
- `view.js`: modulo ES che esporta `mount(container, host)` usando i token CSS di `web/theme.css`.

## Verifiche rapide
```powershell
python -m py_compile api.py
node --check view.js
```
