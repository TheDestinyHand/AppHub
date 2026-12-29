# Personal Hub (MorningAI)

Hub personale **100% locale e modulare** in Python stdlib + PWA vanilla (zero dipendenze frontend pesanti, zero cloud obbligatorio).

## Architettura
- **Core Shell** (`morning_app.py`, `morning_core.py`, `web/`): server HTTP REST `/api/v1/...`, onboarding guidato, ricerca globale `scopritutto`, backup/export **Stanza Dati (.zip)**.
- **Plugin isolati** (`plugins/<id>/`): ciascuno ha un proprio DB SQLite (`data/plugins/<id>.db`), `manifest.json`, `api.py` e `view.js`.
- **App Studio standalone** (`web/apps/*/`): PWA dedicate installabili sopra gli stessi DB dei plugin (`cucina`, `spese`, `umore`, `palestra`).
- **4 stili × 2 modalità × 6 colori segnale** (+ colore personalizzato) in `web/theme.css`.
- **Cataloghi aggiornabili** con eliminazione reale e tombstone (`dismissed_catalog`) per `film_serie`, `libri`, `backlog_giochi` e `cucina_dispensa`.

## Avvio in 3 comandi
1. Copia la configurazione di esempio:
   - Windows PowerShell: `Copy-Item config.example.json config.json`
   - Linux/macOS: `cp config.example.json config.json`
2. Avvia il server:
   - Cross-platform: `python start.py`
   - Linux/macOS/Termux: `./start.sh`
3. Apri `http://127.0.0.1:8765` nel browser (al primo avvio parte il wizard guidato).

Per l'uso direttamente **sul telefono Android senza PC**, vedi [docs/TERMUX_ANDROID.md](docs/TERMUX_ANDROID.md).

## Profili separati (`--data-dir`)
```powershell
python start.py --data-dir .\profilo_test --port 8799
```
Ogni profilo isola DB, `profile.json`, `appearance.json`, `Library/`, `logs/` e `backups/`.

## Modalità IA supportate
- `zero_ai`: nessuna AI richiesta, tutti i moduli funzionano offline in modo deterministico.
- `local_pc`: Ollama / `llama.cpp` / LM Studio su localhost.
- `openai_compat`: endpoint compatibile OpenAI (API key salvata solo in `<data_dir>/ai_api_key.txt`).
- `android_phone`: server locale su telefono via Termux / companion app.

## Accesso da telefono (opzionale)
Per aprire la PWA dal telefono fuori casa in HTTPS puoi usare **Tailscale Serve**. Se abiliti le notifiche `ntfy`, scegli sempre un topic casuale lungo e non includere mai token nei payload (i domini HTTPS pubblici compaiono nei log di Certificate Transparency).

## Estensioni & Pacchetti
- **Livello 1 (Pacchetti dati JSON):** esporta/importa ricette, liste media e consigli senza alcun codice Python.
- **Livello 2 (Plugin custom):** usa `PLUGIN_TEMPLATE/` e `registry.example.json`. I plugin con codice Python richiedono consenso esplicito, supportano verifica SHA-256, protezione Zip-Slip e partono sempre in stato `dormant`.

## Privacy e condivisione GitHub
- Tutti i dati restano sul dispositivo.
- Su GitHub non esistono repository "non in elenco": per condividere in modo ristretto usa un repository **privato** con inviti espliciti per username, oppure distribuisci lo `.zip` pulito generato da `scripts/export_clean_repo.ps1 -MakeZip`.


## Repository AppHub & Store Plugin
- Repository privato: `https://github.com/TheDestinyHand/AppHub` (accesso su invito collaboratori).
- Pre-prompt universale per creare plugin con qualsiasi AI: `docs/AI_PLUGIN_PROMPT.md`.
- Generatore statico di `registry.json` + `.zip` + SHA-256: `scripts/build_plugin_registry.py`.
- Pagina store statica (da hostare su un secondo repo pubblico GitHub Pages o Cloudflare Pages per funzionare senza token): `store/index.html`.
