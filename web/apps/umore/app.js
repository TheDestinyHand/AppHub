(() => {
  const $ = (id) => document.getElementById(id);
  const st = {
    tab: "checkin",
    mood: 3, energy: 3, stress: 2, motivation: 3,
    emotions: new Set(), triggers: new Set(),
    inputMode: "text",
    days: 30,
    libCat: "tutte", libSearch: "",
    diarySearch: "",
    entries: [], emotionsCat: [], triggersCat: [],
    capsules: [], randomCapsule: null,
    analytics: null, heatmap: null, corr: null,
    adviceLib: [], sessions: [], reviewsData: null,
    // Routine guidate
    activeRoutine: "breathing_4444",
    breathRunning: false, breathPhaseIdx: 0, breathSec: 4, breathCycles: 0,
    coolRunning: false, coolLeftSec: 1200,
    mediaRecorder: null, audioChunks: [],
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, ms = 2500) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove("show"), ms);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      ...options,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1", ...(options.headers || {}) },
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
      throw new Error(err.error || err.message || `HTTP ${res.status}`);
    }
    return res.json();
  }

  function applyTheme(mode) {
    const isLight = mode === "light";
    if (isLight) document.documentElement.setAttribute("data-theme", "light");
    else document.documentElement.removeAttribute("data-theme");
    localStorage.setItem("mai_theme", isLight ? "light" : "dark");
    $("studioThemeBtn").textContent = isLight ? "SCURO" : "CHIARO";
  }
  applyTheme(localStorage.getItem("mai_theme") || "dark");
  $("studioThemeBtn").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
    applyTheme(cur === "light" ? "dark" : "light");
  });

  // Ticker 1s per Respirazione 4-4-4-4 e Regola 20 min
  const BREATH_PHASES = ["INSPIRA", "TRATTIENI", "ESPIRA", "PAUSA"];
  setInterval(() => {
    let rerender = false;
    if (st.breathRunning) {
      st.breathSec -= 1;
      if (st.breathSec <= 0) {
        st.breathPhaseIdx = (st.breathPhaseIdx + 1) % 4;
        if (st.breathPhaseIdx === 0) st.breathCycles += 1;
        st.breathSec = 4;
      }
      rerender = true;
    }
    if (st.coolRunning && st.coolLeftSec > 0) {
      st.coolLeftSec -= 1;
      if (st.coolLeftSec === 0) {
        st.coolRunning = false;
        toast("20 minuti completati: rileggi ora a mente fredda!", 4500);
      }
      rerender = true;
    }
    if (rerender && st.tab === "routine") renderRoutineLiveBox();
  }, 1000);

  function renderRoutineLiveBox() {
    const bEl = $("breathStatusBox");
    if (bEl) {
      const phase = BREATH_PHASES[st.breathPhaseIdx];
      const pct = ((4 - st.breathSec) / 4) * 226;
      bEl.innerHTML = `
        <svg viewBox="0 0 100 100" width="120" height="120" style="display:block;margin:0 auto;">
          <circle cx="50" cy="50" r="36" fill="none" stroke="var(--line)" stroke-width="6"/>
          <circle cx="50" cy="50" r="36" fill="none" stroke="var(--accent)" stroke-width="6"
            stroke-dasharray="226" stroke-dashoffset="${Math.max(0, 226 - pct)}" transform="rotate(-90 50 50)"/>
          <text x="50" y="48" text-anchor="middle" fill="var(--text)" font-size="11" font-weight="700">${phase}</text>
          <text x="50" y="64" text-anchor="middle" fill="var(--accent-text)" font-size="16" font-weight="700">${st.breathSec}s</text>
        </svg>
        <div class="muted" style="text-align:center;margin-top:4px;">Cicli completati: <b>${st.breathCycles}</b></div>`;
    }
    const cEl = $("coolTimerVal");
    if (cEl) {
      const m = Math.floor(st.coolLeftSec / 60);
      const s = st.coolLeftSec % 60;
      cEl.textContent = `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    }
  }

  async function loadAll() {
    const [eRes, anRes, hmRes, crRes, libRes, capRes, sesRes, revRes] = await Promise.all([
      api("/api/p/umore_mente/entries?limit=120"),
      api(`/api/p/umore_mente/analytics?days=${st.days}`),
      api("/api/p/umore_mente/heatmap?days=365"),
      api("/api/p/umore_mente/correlations?days=90"),
      api(`/api/p/umore_mente/advice/library?category=${encodeURIComponent(st.libCat)}&q=${encodeURIComponent(st.libSearch)}`),
      api("/api/p/umore_mente/capsules"),
      api("/api/p/umore_mente/guided-sessions"),
      api("/api/p/umore_mente/weekly-reviews"),
    ]);
    st.entries = eRes.entries || [];
    st.emotionsCat = eRes.emotions_catalog || [];
    st.triggersCat = eRes.triggers_catalog || [];
    st.analytics = anRes;
    st.heatmap = hmRes;
    st.corr = crRes;
    st.adviceLib = libRes.items || [];
    st.capsules = capRes.capsules || [];
    st.sessions = sesRes.sessions || [];
    st.reviewsData = revRes;
    if (st.entries.length && Number(st.entries[0].mood) <= 2 && st.capsules.length && !st.randomCapsule) {
      st.randomCapsule = st.capsules[0];
    }
  }

  function renderHeatmap365(grid) {
    if (!grid || !grid.length) return `<div class="muted">Nessun dato per heatmap.</div>`;
    const cells = grid.map((d, i) => {
      const col = Math.floor(i / 7);
      const row = i % 7;
      const x = col * 11 + 2;
      const y = row * 11 + 2;
      let fill = "var(--bg-elevated)";
      if (d.mood_avg != null) {
        if (d.mood_avg >= 4) fill = "var(--ok)";
        else if (d.mood_avg >= 3) fill = "var(--warn)";
        else fill = "var(--accent)";
      }
      return `<rect x="${x}" y="${y}" width="9" height="9" rx="1" fill="${fill}" stroke="var(--line)" stroke-width="0.4"><title>${d.date}: ${d.mood_avg != null ? `umore ${d.mood_avg}/5` : "nessun check-in"}</title></rect>`;
    }).join("");
    const cols = Math.ceil(grid.length / 7);
    return `<div style="overflow-x:auto;"><svg style="min-width:560px;width:100%;height:auto;display:block;" viewBox="0 0 ${cols * 11 + 4} 82">${cells}</svg></div>`;
  }

  function renderMultiLine(series) {
    if (!series || !series.length) return `<div class="muted">Nessun check-in nel periodo.</div>`;
    const step = series.length > 1 ? 230 / (series.length - 1) : 0;
    const mk = (k, c, d = "") => `<polyline fill="none" stroke="${c}" stroke-width="2.2" ${d ? `stroke-dasharray="${d}"` : ""} points="${series.map((s, i) => `${18 + i * step},${84 - Math.round(((Number(s[k] || 1) - 1) / 4) * 68)}`).join(" ")}"/>`;
    return `
      <svg class="svg-chart" viewBox="0 0 266 96">
        <line x1="16" y1="84" x2="252" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
        ${mk("mood", "var(--ok)")}${mk("energy", "var(--text)")}${mk("stress", "var(--accent)")}${mk("motivation", "var(--warn)", "4 2")}
      </svg>`;
  }

  function scaleRow(lbl, key, val) {
    return `
      <div style="margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;">
          <span style="font-family:var(--font-mono);text-transform:uppercase;">${lbl}</span><b>${val}/5</b>
        </div>
        <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:5px;">
          ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="energy-btn ${val === n ? "active" : ""}" data-sc="${key}" data-v="${n}" style="padding:7px 2px;">${n}</button>`).join("")}
        </div>
      </div>`;
  }

  function render() {
    const main = $("studioMain");
    document.querySelectorAll("[data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === st.tab));

    if (st.tab === "checkin") {
      main.innerHTML = `
        ${st.randomCapsule ? `<div class="panel" style="border-left:3px solid var(--ok);"><h3>Capsula da un giorno buono</h3><div>"${esc(st.randomCapsule.message)}"</div></div>` : ""}
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Check-in completo</h3>
            ${scaleRow("Umore", "mood", st.mood)}
            ${scaleRow("Energia", "energy", st.energy)}
            ${scaleRow("Stress", "stress", st.stress)}
            ${scaleRow("Motivazione", "motivation", st.motivation)}
          </div>
          <div class="panel">
            <h3>Emozioni, Trigger &amp; Sfogo</h3>
            <div style="display:flex;flex-wrap:wrap;gap:5px;margin-bottom:8px;">
              ${st.emotionsCat.map((e) => `<button type="button" class="mini-chip ${st.emotions.has(e) ? "active" : ""}" data-em="${esc(e)}">${esc(e)}</button>`).join("")}
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:5px;margin-bottom:8px;">
              ${st.triggersCat.map((t) => `<button type="button" class="mini-chip ${st.triggers.has(t) ? "active" : ""}" data-tr="${esc(t)}">${esc(t)}</button>`).join("")}
            </div>
            <div class="row" style="margin-bottom:8px;">
              <input id="newTagInp" type="text" placeholder="Nuovo tag personalizzato…">
              <select id="newTagKind" style="max-width:110px;"><option value="emotion">Emozione</option><option value="trigger">Trigger</option></select>
              <button id="newTagBtn" class="btn sm" style="flex:0 0 76px;">+ Tag</button>
            </div>
            <textarea id="stNote" data-no-voice="true" style="min-height:80px;" placeholder="Nota libera o trascrizione vocale…"></textarea>
            <div class="row">
              <button id="stMicBtn" class="btn sm">🎤 Vocale (Whisper)</button>
              <span id="stMicOut" class="muted"></span>
            </div>
          </div>
        </div>
        <div class="panel">
          <h3>Scomposizione episodio &amp; Vittoria</h3>
          <div class="subapp-grid-2">
            <input id="stFact" type="text" placeholder="Fatto oggettivo">
            <input id="stHot" type="text" placeholder="Pensiero a caldo">
            <input id="stCtrl" type="text" placeholder="Cosa controllo subito">
            <input id="stLetGo" type="text" placeholder="Cosa lascio andare">
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0;">
            <label style="font-size:12px;display:inline-flex;align-items:center;gap:6px;">
              <span class="muted">Ora</span>
              <input id="stTimeInp" type="time" value="${new Date().toTimeString().slice(0, 5)}" style="width:auto;min-width:100px;" />
            </label>
            <label style="font-size:12px;display:inline-flex;align-items:center;gap:6px;flex:1;min-width:180px;">
              <span class="muted">Evento:</span>
              <select id="stCalEventSel" style="flex:1;"><option value="">Nessun evento collegato</option></select>
            </label>
          </div>
          <input id="stWin" type="text" placeholder="1 piccola vittoria di oggi" style="margin-top:8px;">
          <button id="stSaveCheckBtn" class="btn primary block" style="margin-top:10px;">Salva Check-in (sincronizzato con Hub)</button>
        </div>
        <div class="panel">
          <h3>Check-in di oggi (${(st.entries || []).filter((e) => e.entry_date === new Date().toISOString().slice(0, 10)).length})</h3>
          ${(() => {
            const todayIso = new Date().toISOString().slice(0, 10);
            const tList = (st.entries || []).filter((e) => e.entry_date === todayIso).sort((a, b) => String(a.entry_time || "").localeCompare(String(b.entry_time || "")));
            if (!tList.length) return `<div class="muted" style="font-size:12px;">Ancora nessun check-in oggi.</div>`;
            return tList.map((e) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 0;border-top:var(--border);font-size:12px;font-variant-numeric:tabular-nums;">
              <span><strong>${esc(e.entry_time || "--:--")}</strong> · U ${e.mood}/5 · E ${e.energy}/5 · S ${e.stress}/5</span>
              ${e.linked_event_title ? `<span class="badge" style="border-color:var(--accent);color:var(--accent-text);">${esc(e.linked_event_title)}</span>` : ""}
            </div>`).join("");
          })()}
        </div>`;

      api("/api/p/umore_mente/calendar-options").then((co) => {
        const sel = $("stCalEventSel");
        if (!sel || !co || !co.available) return;
        (co.events || []).forEach((ev) => {
          const opt = document.createElement("option");
          opt.value = String(ev.id);
          opt.dataset.title = ev.title || "";
          opt.dataset.cat = ev.category || "";
          opt.dataset.time = ev.start_time || "";
          opt.textContent = `${ev.start_time ? ev.start_time + " · " : ""}${ev.title} (${ev.category || "evento"})`;
          sel.appendChild(opt);
        });
      }).catch(() => {});

      main.querySelectorAll("[data-sc]").forEach((b) => b.addEventListener("click", () => { st[b.dataset.sc] = Number(b.dataset.v); render(); }));
      main.querySelectorAll("[data-em]").forEach((b) => b.addEventListener("click", () => { const v = b.dataset.em; if (st.emotions.has(v)) st.emotions.delete(v); else st.emotions.add(v); render(); }));
      main.querySelectorAll("[data-tr]").forEach((b) => b.addEventListener("click", () => { const v = b.dataset.tr; if (st.triggers.has(v)) st.triggers.delete(v); else st.triggers.add(v); render(); }));
      $("newTagBtn").addEventListener("click", async () => {
        const lbl = $("newTagInp").value.trim();
        if (!lbl) return;
        await api("/api/p/umore_mente/tags", { method: "POST", body: JSON.stringify({ kind: $("newTagKind").value, label: lbl }) });
        toast("Tag aggiunto");
        await loadAll();
        render();
      });
      $("stMicBtn").addEventListener("click", async () => {
        const btn = $("stMicBtn");
        const out = $("stMicOut");
        if (st.mediaRecorder && st.mediaRecorder.state === "recording") { st.mediaRecorder.stop(); return; }
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { out.textContent = "Serve HTTPS o localhost"; return; }
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        st.audioChunks = [];
        const mr = new MediaRecorder(stream);
        st.mediaRecorder = mr;
        mr.ondataavailable = (e) => { if (e.data && e.data.size > 0) st.audioChunks.push(e.data); };
        mr.onstop = () => {
          stream.getTracks().forEach((t) => t.stop());
          btn.textContent = "⏳ Trascrivo…";
          const blob = new Blob(st.audioChunks, { type: mr.mimeType || "audio/webm" });
          const fr = new FileReader();
          fr.onloadend = async () => {
            const res = await api("/api/p/umore_mente/transcribe", { method: "POST", body: JSON.stringify({ audio_base64: fr.result, mime_type: blob.type }) });
            if (res.ok && res.text) { $("stNote").value = ($("stNote").value ? $("stNote").value + "\n" : "") + res.text; st.inputMode = "voice"; out.textContent = "Trascritto"; }
            else out.textContent = res.error || "Vuoto";
            btn.textContent = "🎤 Vocale (Whisper)";
          };
          fr.readAsDataURL(blob);
        };
        mr.start(250);
        btn.textContent = "⏹ Ferma";
      });
      $("stSaveCheckBtn").addEventListener("click", async () => {
        const tEl = $("stTimeInp");
        const cSel = $("stCalEventSel");
        const opt = cSel && cSel.selectedOptions ? cSel.selectedOptions[0] : null;
        await api("/api/p/umore_mente/entries", {
          method: "POST",
          body: JSON.stringify({
            entry_time: tEl ? tEl.value : "",
            linked_event_id: (cSel && cSel.value) || null,
            linked_event_title: (opt && opt.dataset && opt.dataset.title) || "",
            linked_event_category: (opt && opt.dataset && opt.dataset.cat) || "",
            linked_event_time: (opt && opt.dataset && opt.dataset.time) || "",
            mood: st.mood, energy: st.energy, stress: st.stress, motivation: st.motivation,
            emotions: [...st.emotions], triggers: [...st.triggers],
            note_raw: $("stNote").value.trim(), input_mode: st.inputMode,
            fact_text: $("stFact").value.trim(), hot_thought: $("stHot").value.trim(),
            controllable_action: $("stCtrl").value.trim(), let_go_text: $("stLetGo").value.trim(),
            win_text: $("stWin").value.trim(),
          }),
        });
        st.emotions.clear(); st.triggers.clear(); st.inputMode = "text";
        toast("Check-in salvato");
        await loadAll();
        render();
      });
      return;
    }

    if (st.tab === "routine") {
      main.innerHTML = `
        <div class="panel">
          <div class="chip-tabs" style="margin:0;">
            ${[["breathing_4444", "Respirazione 4-4-4-4"], ["grounding_54321", "Grounding 5-4-3-2-1"], ["reset_20min", "Regola 20 min"], ["cognitive_reframe", "Riformulazione"]].map(([k, l]) =>
              `<button class="chip-tab ${st.activeRoutine === k ? "active" : ""}" data-rk="${k}">${l}</button>`
            ).join("")}
          </div>
        </div>
        <div class="subapp-grid-2">
          <div class="panel">
            ${st.activeRoutine === "breathing_4444" ? `
              <h3>Respirazione Quadrata 4-4-4-4</h3>
              <div id="breathStatusBox" style="margin:12px 0;"></div>
              <div class="row">
                <button id="breathToggleBtn" class="btn sm primary">${st.breathRunning ? "Pausa" : "Avvia cicli"}</button>
                <button id="breathResetBtn" class="btn sm">Reset</button>
              </div>` : ""}
            ${st.activeRoutine === "grounding_54321" ? `
              <h3>Grounding Sensoriale 5-4-3-2-1</h3>
              <label class="list-item"><input type="checkbox"> <b>5</b> cose che vedi intorno a te</label>
              <label class="list-item"><input type="checkbox"> <b>4</b> cose che puoi toccare ora</label>
              <label class="list-item"><input type="checkbox"> <b>3</b> suoni che senti in questo momento</label>
              <label class="list-item"><input type="checkbox"> <b>2</b> odori presenti nell'aria</label>
              <label class="list-item"><input type="checkbox"> <b>1</b> respiro lento e profondo</label>` : ""}
            ${st.activeRoutine === "reset_20min" ? `
              <h3>Regola dei 20 minuti (anti-risposta a caldo)</h3>
              <div id="coolTimerVal" style="font-family:var(--font-mono);font-size:34px;font-weight:700;text-align:center;margin:10px 0;">20:00</div>
              <div class="row">
                <button id="coolToggleBtn" class="btn sm primary">${st.coolRunning ? "Pausa" : "Avvia 20 min"}</button>
                <button id="coolResetBtn" class="btn sm">Reset</button>
              </div>
              <textarea id="coolReread" style="margin-top:10px;min-height:66px;" placeholder="Come lo rileggo ora dopo il raffreddamento?"></textarea>` : ""}
            ${st.activeRoutine === "cognitive_reframe" ? `
              <h3>Riformulazione rapida</h3>
              <input id="rfPro" type="text" placeholder="Evidenza a favore del pensiero" style="margin-bottom:8px;">
              <input id="rfCon" type="text" placeholder="Evidenza contro" style="margin-bottom:8px;">
              <input id="rfFriend" type="text" placeholder="Che consiglio darei a un amico nella stessa situazione?">` : ""}
          </div>

          <div class="panel">
            <h3>Salva sessione guidata</h3>
            <div class="row">
              <input id="gsBefore" type="text" placeholder="Umore prima (1-5)" value="${st.mood}">
              <input id="gsAfter" type="text" placeholder="Umore dopo (1-5)" value="${Math.min(5, st.mood + 1)}">
            </div>
            <textarea id="gsNotes" style="margin-top:8px;min-height:66px;" placeholder="Nota breve post-routine…"></textarea>
            <button id="gsSaveBtn" class="btn ok block" style="margin-top:8px;">Salva sessione (${st.sessions.length} registrate)</button>
          </div>
        </div>`;

      renderRoutineLiveBox();
      main.querySelectorAll("[data-rk]").forEach((b) => b.addEventListener("click", () => { st.activeRoutine = b.dataset.rk; render(); }));
      if ($("breathToggleBtn")) $("breathToggleBtn").addEventListener("click", () => { st.breathRunning = !st.breathRunning; render(); });
      if ($("breathResetBtn")) $("breathResetBtn").addEventListener("click", () => { st.breathRunning = false; st.breathPhaseIdx = 0; st.breathSec = 4; st.breathCycles = 0; render(); });
      if ($("coolToggleBtn")) $("coolToggleBtn").addEventListener("click", () => { st.coolRunning = !st.coolRunning; render(); });
      if ($("coolResetBtn")) $("coolResetBtn").addEventListener("click", () => { st.coolRunning = false; st.coolLeftSec = 1200; render(); });
      $("gsSaveBtn").addEventListener("click", async () => {
        let extra = $("gsNotes").value.trim();
        if ($("coolReread") && $("coolReread").value.trim()) extra = `${extra} | Rilettura: ${$("coolReread").value.trim()}`;
        if ($("rfFriend") && $("rfFriend").value.trim()) extra = `${extra} | Amico: ${$("rfFriend").value.trim()}`;
        await api("/api/p/umore_mente/guided-sessions", {
          method: "POST",
          body: JSON.stringify({
            kind: st.activeRoutine,
            duration_sec: st.activeRoutine === "breathing_4444" ? st.breathCycles * 16 : (st.activeRoutine === "reset_20min" ? 1200 - st.coolLeftSec : 180),
            mood_before: Number($("gsBefore").value) || null,
            mood_after: Number($("gsAfter").value) || null,
            notes: extra,
          }),
        });
        toast("Sessione guidata salvata");
        await loadAll();
        render();
      });
      return;
    }

    if (st.tab === "andamento") {
      const an = st.analytics || {};
      const cr = st.corr || {};
      main.innerHTML = `
        <div class="panel">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <h3 style="margin:0;">Heatmap Annuale Umore (365 giorni)</h3>
            <a class="btn sm ghost" style="text-decoration:none;" href="/api/p/umore_mente/export.csv" target="_blank">⬇ Esporta CSV</a>
          </div>
          <div style="margin-top:8px;">${renderHeatmap365(st.heatmap && st.heatmap.grid)}</div>
        </div>
        <div class="subapp-grid-2">
          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <h3 style="margin:0;">Trend (${st.days} gg)</h3>
              <div style="display:flex;gap:4px;">${[7, 30, 90, 180].map((d) => `<button class="mini-chip ${st.days === d ? "active" : ""}" data-mdays="${d}">${d}g</button>`).join("")}</div>
            </div>
            ${renderMultiLine(an.series)}
          </div>
          <div class="panel">
            <h3>Pattern osservati sui tuoi dati</h3>
            <p class="muted" style="margin:0 0 8px 0;">${esc(cr.disclaimer || "")}</p>
            ${cr.palestra ? `<div class="list-item"><strong>Palestra:</strong> umore ${cr.palestra.mood_with_workout ?? "—"} (allenati: ${cr.palestra.workout_days_count}) vs ${cr.palestra.mood_without_workout ?? "—"}</div>` : ""}
            ${cr.morning_ai ? `<div class="list-item"><strong>MorningAI Menu:</strong> motivazione ${cr.morning_ai.motivation_with_menu_done ?? "—"} con task completati vs ${cr.morning_ai.motivation_without_menu_done ?? "—"}</div>` : ""}
            ${cr.spese_budget ? `<div class="list-item"><strong>Spese alte (≥€30/gg):</strong> stress ${cr.spese_budget.stress_high_spend ?? "—"} vs ${cr.spese_budget.stress_other ?? "—"}</div>` : ""}
            <div class="card-badges" style="margin-top:8px;">
              ${(cr.by_weekday || []).map((w) => `<span class="badge">${w.day}: ${w.mood_avg ?? "—"}</span>`).join("")}
            </div>
          </div>
        </div>
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Per fascia oraria (by_hour)</h3>
            ${["mattina", "pomeriggio", "sera", "notte"].map((slot) => {
              const bh = (an.by_hour && an.by_hour[slot]) || { count: 0, avg_mood: null, avg_stress: null };
              const pct = bh.avg_mood ? Math.round((bh.avg_mood / 5) * 100) : 0;
              return `<div style="display:flex;align-items:center;gap:8px;margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
                <span style="width:82px;text-transform:capitalize;">${slot}</span>
                <div style="flex:1;height:10px;background:var(--bg-elevated);"><div style="height:100%;width:${pct}%;background:var(--accent);"></div></div>
                <span>U ${bh.avg_mood ?? "—"} · S ${bh.avg_stress ?? "—"} (${bh.count || 0})</span>
              </div>`;
            }).join("")}
          </div>
          <div class="panel">
            <h3>Per categoria evento calendario (by_calendar_category)</h3>
            <p class="muted" style="font-size:11px;margin:0 0 6px;">Pattern osservati sui tuoi dati, non rapporti causali.</p>
            ${(an.by_calendar_category || []).length
              ? (an.by_calendar_category || []).map((c) => `<div style="display:flex;justify-content:space-between;padding:4px 0;border-top:var(--border);font-size:12px;font-variant-numeric:tabular-nums;">
                <strong>${esc(c.category)}</strong>
                <span>U ${c.avg_mood ?? "—"} · S ${c.avg_stress ?? "—"} (${c.count})</span>
              </div>`).join("")
              : `<div class="muted" style="font-size:12px;">Collega un evento calendario ai check-in per vedere i pattern.</div>`}
          </div>
        </div>`;
      main.querySelectorAll("[data-mdays]").forEach((b) => b.addEventListener("click", async () => { st.days = Number(b.dataset.mdays); await loadAll(); render(); }));
      return;
    }

    if (st.tab === "libreria") {
      main.innerHTML = `
        <div class="panel">
          <h3>Libreria Consigli &amp; Libri (${st.adviceLib.length})</h3>
          <div class="chip-tabs" style="margin-top:6px;">
            ${[["tutte", "Tutti"], ["pratico", "Pratici"], ["pausa", "Pause"], ["libro", "Libri"], ["azione_sistema", "Sistema"]].map(([k, l]) =>
              `<button class="chip-tab ${st.libCat === k ? "active" : ""}" data-lcat="${k}">${l}</button>`
            ).join("")}
          </div>
          <input id="libSearchInp" type="text" placeholder="Cerca titolo, autore o tema…" value="${esc(st.libSearch)}" style="margin-bottom:10px;">
          ${st.adviceLib.map((a) => `
            <div class="list-item">
              <div class="card-badges" style="margin-bottom:3px;"><span class="badge utile">${esc(a.category)}</span><span class="badge">${esc(a.author_or_source)}</span><span class="badge">Score ${a.feedback_score}</span></div>
              <strong>${esc(a.title)}</strong>
              <div class="muted" style="margin:3px 0;">${esc(a.body_it)}</div>
              <div style="display:flex;gap:6px;margin-top:4px;">
                <button class="btn sm ok" data-lfb="${esc(a.id)}" data-v="1">👍</button>
                <button class="btn sm danger" data-lfb="${esc(a.id)}" data-v="-1">👎</button>
              </div>
            </div>`).join("")}
        </div>
        <div class="panel">
          <h3>Aggiungi libro o consiglio personale</h3>
          <div class="row">
            <input id="addAdvTitle" type="text" placeholder="Titolo">
            <input id="addAdvAuthor" type="text" placeholder="Autore / Fonte">
            <select id="addAdvCat" style="max-width:130px;"><option value="libro">Libro</option><option value="pratico">Pratico</option><option value="pausa">Pausa</option></select>
          </div>
          <textarea id="addAdvBody" style="margin-top:8px;min-height:66px;" placeholder="Sintesi o azione pratica…"></textarea>
          <button id="addAdvBtn" class="btn sm primary block" style="margin-top:8px;">+ Salva in Libreria</button>
        </div>`;

      main.querySelectorAll("[data-lcat]").forEach((b) => b.addEventListener("click", async () => { st.libCat = b.dataset.lcat; await loadAll(); render(); }));
      $("libSearchInp").addEventListener("input", (e) => { st.libSearch = e.target.value; clearTimeout(st._lt); st._lt = setTimeout(async () => { await loadAll(); render(); }, 250); });
      main.querySelectorAll("[data-lfb]").forEach((b) => b.addEventListener("click", async () => {
        await api(`/api/p/umore_mente/advice/${encodeURIComponent(b.dataset.lfb)}/feedback`, { method: "POST", body: JSON.stringify({ feedback: Number(b.dataset.v) }) });
        await loadAll(); render();
      }));
      $("addAdvBtn").addEventListener("click", async () => {
        const title = $("addAdvTitle").value.trim(), body_it = $("addAdvBody").value.trim();
        if (!title || !body_it) return;
        await api("/api/p/umore_mente/advice/library", { method: "POST", body: JSON.stringify({ title, body_it, author_or_source: $("addAdvAuthor").value.trim(), category: $("addAdvCat").value }) });
        toast("Aggiunto alla libreria");
        await loadAll(); render();
      });
      return;
    }

    if (st.tab === "diario") {
      const q = st.diarySearch.trim().toLowerCase();
      const filtered = q ? st.entries.filter((e) => `${e.note_raw} ${e.win_text} ${e.followup_note} ${(e.emotions || []).join(" ")}`.toLowerCase().includes(q)) : st.entries;
      main.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Diario &amp; Follow-up (${filtered.length})</h3>
            <input id="dSearch" type="text" placeholder="Cerca nel diario…" value="${esc(st.diarySearch)}" style="margin-bottom:10px;">
            ${filtered.map((e) => `
              <div class="list-item">
                <div class="card-badges" style="margin-bottom:4px;"><span class="badge">${esc(e.entry_date)}${e.entry_time ? ` · ${esc(e.entry_time)}` : ""}</span>${e.linked_event_title ? `<span class="badge" style="border-color:var(--accent);color:var(--accent-text);">${esc(e.linked_event_title)}</span>` : ""}<span class="badge ok">U ${e.mood}/5</span><span class="badge utile">S ${e.stress}/5</span></div>
                ${e.note_raw ? `<div style="font-size:13px;">${esc(e.note_raw)}</div>` : ""}
                ${e.followup_note ? `<div class="muted" style="margin-top:3px;"><b>Col senno di poi:</b> ${esc(e.followup_note)}</div>` : ""}
                <button class="btn sm" style="margin-top:6px;" data-dfu="${e.id}" data-cur="${esc(e.followup_note || "")}">+ Follow-up</button>
              </div>`).join("") || `<div class="muted">Nessuna voce.</div>`}
          </div>
          <div class="panel">
            <h3>Bacheca Capsule Giorni Buoni (${st.capsules.length})</h3>
            <div class="row" style="margin-bottom:10px;">
              <input id="newCapMsg" type="text" placeholder="Scrivi una capsula per i giorni difficili…">
              <button id="newCapBtn" class="btn sm primary" style="flex:0 0 88px;">Salva</button>
            </div>
            ${st.capsules.map((c) => `<div class="list-item">"${esc(c.message)}" <span class="muted">(${esc(c.created_at.slice(0, 10))})</span></div>`).join("") || `<div class="muted">Nessuna capsula salvata.</div>`}
          </div>
        </div>`;

      $("dSearch").addEventListener("input", (e) => { st.diarySearch = e.target.value; render(); });
      main.querySelectorAll("[data-dfu]").forEach((b) => b.addEventListener("click", async () => {
        const txt = prompt("Follow-up col senno di poi:", b.dataset.cur || "");
        if (txt === null) return;
        await api(`/api/p/umore_mente/entries/${b.dataset.dfu}`, { method: "PATCH", body: JSON.stringify({ followup_note: txt }) });
        await loadAll(); render();
      }));
      $("newCapBtn").addEventListener("click", async () => {
        const msg = $("newCapMsg").value.trim();
        if (!msg) return;
        await api("/api/p/umore_mente/capsules", { method: "POST", body: JSON.stringify({ message: msg }) });
        toast("Capsula salvata");
        await loadAll(); render();
      });
      return;
    }

    // Tab "revisione"
    const rv = st.reviewsData || { current_week_id: "", prefill: {}, reviews: [] };
    main.innerHTML = `
      <div class="subapp-grid-2">
        <div class="panel">
          <h3>Revisione Settimanale (${esc(rv.current_week_id)})</h3>
          <div class="proj-block"><label>Cosa mi ha dato carica</label><textarea id="rvHi">${esc((rv.prefill && rv.prefill.highlights) || "")}</textarea></div>
          <div class="proj-block"><label>Cosa mi ha drenato</label><textarea id="rvDr">${esc((rv.prefill && rv.prefill.drains) || "")}</textarea></div>
          <div class="proj-block"><label>Lezioni della settimana</label><textarea id="rvLe"></textarea></div>
          <div class="proj-block"><label>Focus prossima settimana</label><textarea id="rvFo"></textarea></div>
          <button id="rvSaveBtn" class="btn primary block" style="margin-top:10px;">Salva Revisione</button>
        </div>
        <div class="panel">
          <h3>Archivio Revisioni (${(rv.reviews || []).length})</h3>
          ${(rv.reviews || []).map((r) => `
            <div class="list-item">
              <span class="badge utile">${esc(r.week_id)}</span>
              <div style="margin-top:4px;font-size:13px;"><b>Carica:</b> ${esc(r.highlights)}</div>
              <div class="muted"><b>Focus:</b> ${esc(r.next_week_focus)}</div>
            </div>`).join("") || `<div class="muted">Nessuna revisione salvata.</div>`}
        </div>
      </div>`;

    $("rvSaveBtn").addEventListener("click", async () => {
      await api("/api/p/umore_mente/weekly-reviews", {
        method: "POST",
        body: JSON.stringify({
          week_id: rv.current_week_id,
          highlights: $("rvHi").value.trim(),
          drains: $("rvDr").value.trim(),
          lessons: $("rvLe").value.trim(),
          next_week_focus: $("rvFo").value.trim(),
        }),
      });
      toast("Revisione settimanale salvata");
      await loadAll(); render();
    });
  }

  $("hdrQuickCheckBtn").addEventListener("click", () => { st.tab = "checkin"; render(); window.scrollTo(0, 0); });
  document.querySelectorAll("[data-stab]").forEach((b) => b.addEventListener("click", () => { st.tab = b.dataset.stab; render(); window.scrollTo(0, 0); }));
  loadAll().then(render).catch((e) => { $("studioMain").innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">${esc(e.message)}</div></div>`; });
})();
