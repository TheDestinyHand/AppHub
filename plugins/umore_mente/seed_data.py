"""Seed verificato `advice_library` (26 voci: micro-pratiche, pause/stacchi e 12 libri reali verificati)."""

EMOTIONS = [
    "rabbia",
    "frustrazione",
    "ansia",
    "stanchezza",
    "noia",
    "calma",
    "entusiasmo",
    "soddisfazione",
]

TRIGGERS = [
    "progetti",
    "studio_lavoro",
    "persone",
    "soldi",
    "sonno",
    "allenamento",
    "imprevisto",
    "altro",
]

# Tuple: (id, category, target_states, title, author_or_source, duration_label, body_it)
# category: "pratico" | "pausa" | "libro" | "azione_sistema"
ADVICE_SEED = [
    # --- MICRO-PRATICHE IMMEDIATE (8) ---
    (
        "pr_regola_20min", "pratico", ["rabbia", "frustrazione", "stress"],
        "Regola dei 20 minuti prima di rispondere", "Pratica cognitiva", "20 min",
        "Quando sei a caldo, scrivi la risposta in bozza ma non inviarla per 20 minuti. L'adrenalina scende e quasi sempre tagli il 70% delle parole inutili."
    ),
    (
        "pr_box_breathing", "pratico", ["ansia", "stress", "rabbia", "sovraccarico"],
        "Respirazione quadrata 4-4-4-4", "Regolazione fisiologica", "3 min",
        "Inspira 4 secondi, trattieni 4, espira 4, pausa 4. Ripeti per 6 cicli lenti: abbassa la frequenza cardiaca e interrompe il loop di allarme."
    ),
    (
        "pr_passo_5min", "pratico", ["demotivazione", "noia", "stanchezza", "sovraccarico"],
        "Un solo passo da 5 minuti", "Anti-attrito", "5 min",
        "Non pensare all'intero progetto. Apri un solo file o scrivi 3 righe per 5 minuti contati: se dopo 5 minuti vuoi smettere, sei autorizzato a chiudere senza sensi di colpa."
    ),
    (
        "pr_fatto_vs_interp", "pratico", ["rabbia", "ansia", "frustrazione"],
        "Fatto oggettivo vs Interpretazione", "Approccio stoico / CBT", "5 min",
        "Dividi un foglio in due: a sinistra scrivi solo ciò che una telecamera avrebbe ripreso; a destra la storia che ci stai costruendo sopra. Agisci solo sulla colonna di sinistra."
    ),
    (
        "pr_brain_dump", "pratico", ["sovraccarico", "ansia", "stress"],
        "Scarico mentale su carta (Brain Dump)", "Chiarezza operativa", "5 min",
        "Butta fuori tutto ciò che ti gira in testa in un elenco grezzo senza ordine. Poi cerchia UNA sola cosa da fare oggi e parcheggia il resto."
    ),
    (
        "pr_controllo_binario", "pratico", ["ansia", "frustrazione", "rabbia"],
        "Filtro binario: dipende da me?", "Stoicismo pratico", "3 min",
        "Chiediti: questa cosa è sotto il mio controllo diretto oggi? Se sì, fai la prima azione concreta; se no, decidere di lasciarla andare è già una scelta attiva."
    ),
    (
        "pr_timer_15", "pratico", ["demotivazione", "noia"],
        "Sprint chiuso da 15 minuti", "Tecnica a blocchi", "15 min",
        "Imposta un timer a 15 minuti con telefono lontano. Un solo obiettivo minuscolo e verificabile. Fine timer = stop o altro blocco."
    ),
    (
        "pr_check_bisogni", "pratico", ["stanchezza", "rabbia", "frustrazione", "stress"],
        "Check HALT (Fame, Rabbia, Solitudine, Stanchezza)", "Auto-osservazione", "2 min",
        "Prima di prendere decisioni o giudicarti: hai bevuto acqua, mangiato decentemente o dormito abbastanza? Spesso il malumore è benzina finita, non un fallimento."
    ),

    # --- PAUSE / STACCHI & AZIONI SISTEMA (6) ---
    (
        "pa_camminata_no_phone", "pausa", ["stress", "rabbia", "ansia", "sovraccarico", "stanchezza"],
        "Passeggiata di 15 minuti senza telefono", "Stacco analogico", "15 min",
        "Esci a passo sostenuto lasciando il telefono a casa o in modalità aereo. Il movimento laterale degli occhi e il cambio d'aria sciolgono la ruminazione."
    ),
    (
        "pa_cucina_manuale", "pausa", ["stress", "noia", "demotivazione"],
        "Cucina qualcosa di manuale e semplice", "Stacco pratico", "20 min",
        "Tagliare verdure, cuocere un piatto caldo o preparare un caffè lento ti riporta dal mentale al concreto e dà un risultato tangibile immediato."
    ),
    (
        "pa_scrivania_10min", "pausa", ["sovraccarico", "noia", "demotivazione"],
        "Musica e riordino scrivania 10 minuti", "Reset ambientale", "10 min",
        "Metti una playlist che ti piace e libera fisicamente il piano di lavoro. Ordine visivo fuori riduce il rumore mentale dentro."
    ),
    (
        "pa_doccia_aria", "pausa", ["stanchezza", "stress", "rabbia"],
        "Doccia fresca o 5 minuti di aria aperta", "Reset sensoriale", "5-10 min",
        "Cambia temperatura e luce: acqua fredda su viso/polsi o finestra aperta per 5 minuti interrompono la spirale di tensione."
    ),
    (
        "pa_offscreen_30", "pausa", ["sovraccarico", "stanchezza", "ansia"],
        "Spegni tutti gli schermi per 30 minuti", "Igiene digitale", "30 min",
        "Chiudi monitor e telefono per mezz'ora: leggi su carta, fai stretching o guarda fuori. Il cervello recupera attenzione solo nel vuoto di stimoli."
    ),
    (
        "az_menu_scarico", "azione_sistema", ["stanchezza", "stress", "sovraccarico", "demotivazione"],
        "Passa il Menu di MorningAI in modalità Scarico", "MorningAI", "1 tap",
        "Quando energia o umore sono bassi, riduci il carico della giornata invece di forzarti: una sola micro-vittoria pulita vale più di una giornata in colpa."
    ),

    # --- LIBRI REALI E VERIFICATI (12) ---
    (
        "bk_manuale_epitteto", "libro", ["rabbia", "frustrazione", "ansia", "stress"],
        "Manuale", "Epitteto", "Lettura breve (5 min)",
        "Distinzione radicale tra ciò che dipende da noi (giudizi, scelte, azioni) e ciò che non dipende da noi (esiti, opinioni altrui, imprevisti)."
    ),
    (
        "bk_colloqui_marco_aurelio", "libro", ["stress", "rabbia", "sovraccarico", "ansia"],
        "Colloqui con sé stesso", "Marco Aurelio", "Lettura breve (5 min)",
        "Appunti privati scritti per restare lucidi sotto pressione: tornare al presente, ridimensionare le preoccupazioni e fare bene il prossimo passo."
    ),
    (
        "bk_atomic_habits", "libro", ["demotivazione", "noia", "frustrazione"],
        "Atomic Habits", "James Clear", "Capitolo (15 min)",
        "Non affidarti alla motivazione: rendi il primo passo minuscolo, ovvio e con zero attrito. I sistemi battono gli obiettivi."
    ),
    (
        "bk_deep_work", "libro", ["sovraccarico", "stress", "noia"],
        "Deep Work", "Cal Newport", "Capitolo (15 min)",
        "Proteggere blocchi brevi e netti senza distrazioni aumenta la soddisfazione e riduce la fatica da cambio continuo di contesto."
    ),
    (
        "bk_quattromila_settimane", "libro", ["ansia", "sovraccarico", "frustrazione", "stress"],
        "Quattromila settimane", "Oliver Burkeman", "Capitolo (15 min)",
        "Accettare che non si può fare tutto libera dalla paralisi: scegli poche cose che contano davvero e lascia consapevolmente indietro il resto."
    ),
    (
        "bk_drive_pink", "libro", ["demotivazione", "noia"],
        "Drive", "Daniel Pink", "Capitolo (15 min)",
        "La motivazione duratura nasce da tre leve: autonomia, padronanza (vedere progressi reali) e scopo. Se sei scarico, controlla quale manca."
    ),
    (
        "bk_mindset_dweck", "libro", ["frustrazione", "demotivazione", "ansia"],
        "Mindset", "Carol Dweck", "Capitolo (15 min)",
        "Spostare l'errore da 'non sono capace' a 'non lo so fare ancora': trasforma un blocco tecnico in un dato utile per migliorare."
    ),
    (
        "bk_pensieri_lenti_veloci", "libro", ["rabbia", "ansia", "frustrazione"],
        "Pensieri lenti e veloci", "Daniel Kahneman", "Capitolo (15 min)",
        "Il Sistema 1 reagisce in automatico e di pancia; rallentare attiva il Sistema 2 e smonta bias cognitivi e catastrofismi."
    ),
    (
        "bk_show_your_work", "libro", ["demotivazione", "noia", "frustrazione"],
        "Show Your Work!", "Austin Kleon", "Lettura breve (10 min)",
        "Condividi piccoli pezzi del processo invece di aspettare il capolavoro perfetto: riduce il perfezionismo e crea slancio sui progetti."
    ),
    (
        "bk_war_of_art", "libro", ["demotivazione", "noia", "frustrazione"],
        "The War of Art", "Steven Pressfield", "Lettura breve (10 min)",
        "Riconoscere la 'Resistenza' (procrastinazione, dubbi, cambio continuo di progetto) come segnale normale del lavoro creativo e presentarsi comunque."
    ),
    (
        "bk_ostacolo_via", "libro", ["frustrazione", "rabbia", "stress"],
        "L'ostacolo è la via", "Ryan Holiday", "Lettura breve (10 min)",
        "Usare l'imprevisto come palestra di calma, azione mirata e adattamento: percezione lucida prima, azione disciplinata dopo."
    ),
    (
        "bk_perche_dormiamo", "libro", ["stanchezza", "stress", "ansia"],
        "Perché dormiamo", "Matthew Walker", "Capitolo (15 min)",
        "Il sonno regola direttamente reattività emotiva, memoria e motivazione: recuperare una notte di sonno spesso vale più di qualsiasi tecnica produttiva."
    ),
]
