# MorningAI su Android con Termux (AI/Vision locale & Standalone)

Questa guida descrive le due modalità realistiche per usare **MorningAI** con `llama.cpp` su smartphone Android tramite **Termux**.

## Opzione A — Sidecar AI/Vision su telefono (PC = fonte di verità)
Mantieni il PC come server principale di dati e `state.db`, e usa Termux solo per offrire un endpoint AI/Vision lazy in loopback (`http://127.0.0.1:8082`) quando sei fuori rete o senza PC acceso.

```sh
pkg update && pkg upgrade -y
pkg install -y python git
# Compila o installa llama-server (ARM64) e posiziona i file .gguf
python3 scripts/termux_llama_ondemand.py \
  --host 127.0.0.1 \
  --port 8082 \
  --model ~/models/qwen2.5-3b-instruct-q4_k_m.gguf \
  --idle-timeout 90 \
  --ctx-size 4096
```
Per abilitare anche **bozze Vision** locali (es. dispensa/armadio quando il PC è spento), aggiungi `--mmproj ~/models/mmproj.gguf`.

Nella PWA vai in **Impostazioni → AI su telefono** e scegli uno dei preset:
- `Termux on-demand (testo — 127.0.0.1:8082)`
- `Termux on-demand (testo + Vision — 127.0.0.1:8082)`
- `PocketPal AI (Local Server)`

> **CORS e Mixed Content:** se apri la PWA via `https://` (es. Tailscale Serve), il browser blocca le chiamate `fetch` verso `http://127.0.0.1:8082` (Mixed Content). Per chiamare il sidecar Termux dal browser usa la PWA in HTTP loopback (`http://127.0.0.1:8765`) oppure passa `--cors-origin` esplicito al proxy.  
> **Nota app di terze parti:** *AnythingLLM Mobile* **non** espone un server OpenAI locale interrogabile da PWA; usa `termux_llama_ondemand.py` o *PocketPal AI*.

---

## Opzione B — Hub standalone completo in Termux (zero PC)
Scompatta `PersonalHub-clean.zip` dentro Termux e usa il launcher dedicato `scripts/termux_start_hub.sh`, che gestisce `termux-wake-lock`, il proxy AI on-demand e l'Hub con chiusura pulita di entrambi i PID figli:

```sh
cd MorningAI
chmod +x start.sh scripts/termux_start_hub.sh
MODEL_PATH=~/models/qwen2.5-3b-instruct-q4_k_m.gguf \
HUB_DATA_DIR=./data_mobile \
HUB_PORT=8765 \
AI_PORT=8082 \
IDLE_TIMEOUT=90 \
./scripts/termux_start_hub.sh
```
Per includere anche Vision, aggiungi `MMPROJ_PATH=~/models/mmproj.gguf`.  
Poi apri sul browser del telefono `http://127.0.0.1:8765/`, vai in **Impostazioni → Motore AI & Dispositivo Android**, seleziona **`android_phone`** e imposta `http://127.0.0.1:8082`.

---

## Tabella realistica RAM / Modelli su Android
Android riserva tipicamente **~3–4 GB di RAM** per sistema operativo, interfaccia e app in background:

| RAM fisica telefono | RAM utile stimata | Assetto consigliato |
| --- | --- | --- |
| **6 GB** | ~2–2.5 GB | `zero_ai` (tutti i plugin offline senza LLM) |
| **8 GB** | ~4–4.5 GB | `1.5B–3B Q4` solo testo, `-c 2048` |
| **12 GB** | ~7–8 GB | `3B–4B Q4` testo o VLM leggero per bozze rapide |
| **16+ GB** | ~10–12 GB | fino a `7B–8B Q4` testo (sessioni brevi, attenzione calore/batteria) |

---

## Avvertenze critiche
- **Syncthing e SQLite:** **non** sincronizzare mai file `.db`, `-wal` o `-shm` aperti in tempo reale con Syncthing (rischio corruzione). Per spostare dati tra PC e telefono usa **Export/Import Stanza Dati (`.zip`)** o una cartella `sync/` dedicata.
- **Doze Mode:** imposta Termux su *Batteria → Nessuna restrizione* e installa sempre Termux da F-Droid.
- **Sicurezza idle unload (`CVE-2026-43631`):** `scripts/termux_llama_ondemand.py` **non** utilizza il flag `--sleep-idle-seconds` di `llama-server`, ma gestisce lo scaricamento dalla RAM terminando esclusivamente il proprio PID figlio dopo `--idle-timeout` secondi senza richieste in corso (`in_flight == 0`).
- **Audio su ARM64:** `faster-whisper`/PyAV può essere lento da compilare su Termux; usa la dettatura nativa della tastiera Android o `whisper.cpp`.
