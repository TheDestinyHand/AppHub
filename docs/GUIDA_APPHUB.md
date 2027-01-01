# Guida rapida ad AppHub

AppHub è il tuo hub personale **local-first**: funziona sul tuo PC e sul telefono Android anche offline o senza un modello AI attivo.

## 1. Filosofia: Algorithm-First / LLM-Optional
- **Algoritmi deterministici prima di tutto:** raccolta feed, filtraggio, punteggi, menu giornaliero e riepiloghi base funzionano istantaneamente senza consumare RAM né chiamare il cloud.
- **LLM opzionale:** quando vuoi sintesi più ricche o analisi contestuali, puoi attivare il tuo server locale (`llama.cpp` sul PC tramite Tailscale/LAN oppure modello `.gguf` sul telefono).

## 2. Le 5 schede principali
- **Focus:** la vista del momento (`Mattina`, `Pomeriggio`, `Sera`) con *Prossimo passo attivo*, *Meteo & Outfit*, *Alert e scadenze* e selezione rapida delle ultime 3 notizie. In basso a destra trovi il pulsante **`+ Secchio`** per catturare un'idea al volo.
- **Notizie:** filtri **`Non lette`**, **`Tutte`** e **`★ Per oggi`**. Premi **`↓ Scarica`** per aggiornare i feed via algoritmo e **`Sintetizza`** per convertire le bozze con l'LLM. Il menu **`⋮`** raccoglie fonti, cerchia, pulizia e automazione oraria.
- **Menu:** piano giornaliero adattato alla tua energia (**`Scarico 1–2h`**, **`Normale 2–3h`**, **`Carico 3–4h+`**) con sotto-azioni multi-checkbox, barra di completamento e pillole durata per ogni piatto.
- **Hub:** griglia compatta a **3 colonne** con tutti i tuoi moduli divisi per categoria (*Quotidianità*, *Mente & Studio*, *Svago & Progetti*). I moduli con badge **`Studio`** aprono un'app dedicata a schermo intero.
- **Impostazioni:** fisarmoniche ordinate (chiuse di default al rientro) per **Aspetto & Temi**, **Motore AI & Modalità**, **Esperienza & Diagnostica**, **Sincronizzazione col PC**, **Versioni & Aggiornamenti**, **Home & Griglia** e **Cataloghi, Dati & Backup** (organizzato in 4 sub-schede con `← Indietro`).

## 3. Mascotte Focus & Stanza Silenziosa
- **Tap singolo:** rimbalzo elastico leggero (risveglia Focus se si era addormentato per inattività).
- **Pressione prolungata (`~0.5s`) — menu contestuale per scheda:**
  - **Focus:** azioni rapide, stato GPS e Stanza Silenziosa.
  - **Menu:** cambio energia al volo (senza chiudere il pannello), **`La Miccia`** (evidenzia la prima sotto-azione aperta), Stanza Silenziosa `15m`, reset e rigenerazione.
  - **Notizie:** scarica feed, sintetizza 5 bozze, archivia settimana, gestisci fonti.
  - **Hub:** `Esplora funzioni`, `Panoramica 90 giorni`, `Gestisci moduli`.
- **Stanza Silenziosa:** mette Focus in posa `sleep` per 15 minuti e mostra una pillola con **countdown live (`MM:SS`)** sotto l'header. Puoi interromperla in qualsiasi momento con **`Interrompi`** o **`Disattiva`**.

## 4. Modalità Basica, Esperto, Debug e Motore GPS
- **Basica / Esperto:** in *Impostazioni → Esperienza & Diagnostica* scegli se mantenere l'interfaccia essenziale o sbloccare controlli avanzati.
- **Debug (`🔧`):** disponibile solo in modalità *Esperto*; mostra l'icona diagnostica in header senza mai sovrapporsi ai controlli.
- **Motore GPS (`Auto → PC` / `Termux` / `Solo Algoritmo`):** tocca la pillola in alto a destra per scegliere la strategia di calcolo. AppHub sceglie automaticamente il percorso migliore in base a raggiungibilità del PC, RAM disponibile e stato offline.
