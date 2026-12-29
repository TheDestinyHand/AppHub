# Contribuire a Personal Hub

## Aggiungere un nuovo plugin
1. Copia `PLUGIN_TEMPLATE/` in `plugins/<tuo_id>/`.
2. Aggiorna `manifest.json` (`id`, `name`, `description`, `home_summary_endpoint`, `db_name`).
3. Implementa `handle(method, subpath, query, body, ctx)` in `api.py` usando **solo** `ctx["connect_db"]()` (nessuna query diretta su DB di altri plugin).
4. Costruisci la UI in `view.js` (modulo ES vanilla) usando i token CSS di `web/theme.css` (`--bg`, `--surface`, `--line`, `--text`, `--accent`, `--radius`).
5. Rispetta le utility condivise: `.mai-rating-bar` per le stelline e `.mai-card-danger-action` per le azioni di eliminazione.

## Verifiche obbligatorie prima di una PR
```powershell
python -m py_compile plugins\<tuo_id>\api.py
node --check plugins\<tuo_id>\view.js
```
Non committare mai `config.json`, file `.db`, token, foto o cartelle `data/`.

## Aggiornare "Novità" (`web/changelog.json`)
Ogni volta che si incrementa `CACHE_NAME` in `web/sw.js` dopo modifiche visibili, aggiornare `version` e `highlights` in `web/changelog.json` (UTF-8 senza BOM).
