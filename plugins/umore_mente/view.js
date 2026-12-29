// Sub-app a schermo intero: Umore & Mente (Check-in · Consigli · Andamento · Diario)
export async function mount(container, host) {
  const TABS = [
    { id: "checkin", label: "Check-in" },
    { id: "consigli", label: "Consigli" },
    { id: "andamento", label: "Andamento" },
    { id: "diario", label: "Diario" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "checkin",
    mood: 3,
    energy: 3,
    stress: 2,
    motivation: 3,
    emotions: new Set(),
    triggers: new Set(),
    showEpisode: false,
    inputMode: "text",
    days: 30,
    filterEmotion: "",
    filterTrigger: "",
    entries: [],
    emotionsCat: [],
    triggersCat: [],
    advice: [],
    adviceState: "",
    capsule: null,
    analytics: null,
    mediaRecorder: null,
    audioChunks: [],
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function fetchAll() {
    const qsE = new URLSearchParams();
    if (st.filterEmotion) qsE.set("emotion", st.filterEmotion);
    if (st.filterTrigger) qsE.set("trigger", st.filterTrigger);
    const [eRes, aRes, anRes] = await Promise.all([
      host.api(`/api/p/umore_mente/entries?${qsE.toString()}`),
      host.api(`/api/p/umore_mente/advice${st.adviceState ? `?state=${encodeURIComponent(st.adviceState)}` : ""}`),
      host.api(`/api/p/umore_mente/analytics?days=${st.days}`),
    ]);
    st.entries = eRes.entries || [];
    st.emotionsCat = eRes.emotions_catalog || [];
    st.triggersCat = eRes.triggers_catalog || [];
    st.advice = aRes.advice || [];
    st.adviceState = aRes.state || "";
    st.analytics = anRes;

    // Se l'ultimo check-in ha mood <= 2, pesca una capsula dei giorni buoni
    if (st.entries.length && Number(st.entries[0].mood) <= 2 && !st.capsule) {
      try {
        const cap = await host.api("/api/p/umore_mente/capsules/random");
        st.capsule = cap.capsule || null;
      } catch (_) {}
    }
  }

  function renderMultiLineSvg(series) {
    if (!series || !series.length) return `<div class="muted">Registra qualche check-in per vedere il grafico.</div>`;
    const step = series.length > 1 ? 230 / (series.length - 1) : 0;
    const mkLine = (key, color, dash = "") => {
      const pts = series.map((s, i) => {
        const x = 18 + i * step;
        const y = 84 - Math.round(((Number(s[key] || 1) - 1) / 4) * 68);
        return `${x},${y}`;
      }).join(" ");
      return `<polyline fill="none" stroke="${color}" stroke-width="2.2" ${dash ? `stroke-dasharray="${dash}"` : ""} points="${pts}"/>`;
    };
    return `
      <svg class="svg-chart" viewBox="0 0 266 98">
        <line x1="16" y1="84" x2="252" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
        <line x1="16" y1="50" x2="252" y2="50" stroke="var(--line)" stroke-width="0.7" stroke-dasharray="3 3"/>
        <line x1="16" y1="16" x2="252" y2="16" stroke="var(--line)" stroke-width="0.7" stroke-dasharray="3 3"/>
        ${mkLine("mood", "var(--ok)")}
        ${mkLine("energy", "var(--text)")}
        ${mkLine("stress", "var(--accent)")}
        ${mkLine("motivation", "var(--warn)", "4 2")}
      </svg>
      <div class="card-badges" style="margin-top:4px;">
        <span class="badge ok">Umore</span>
        <span class="badge">Energia</span>
        <span class="badge utile">Stress</span>
        <span class="badge warn">Motivazione</span>
      </div>`;
  }

  function renderFreqBarsSvg(list) {
    if (!list || !list.length) return `<div class="muted">Nessun dato nel periodo.</div>`;
    const maxV = Math.max(1, ...list.map((x) => x.count));
    const rows = list.map((it, i) => {
      const y = i * 22 + 4;
      const w = Math.max(4, Math.round((it.count / maxV) * 130));
      return `
        <text x="0" y="${y + 11}" fill="var(--text-muted)" font-size="10">${esc(it.name)}</text>
        <rect x="96" y="${y}" width="${w}" height="11" rx="1" fill="var(--accent)"/>
        <text x="${102 + w}" y="${y + 11}" fill="var(--text)" font-size="10" style="font-variant-numeric:tabular-nums;">${it.count}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 260 ${list.length * 22 + 6}">${rows}</svg>`;
  }

  function ratingRow(label, key, val) {
    return `
      <div style="margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;">
          <span style="font-family:var(--font-mono);text-transform:uppercase;">${label}</span>
          <strong style="font-variant-numeric:tabular-nums;">${val}/5</strong>
        </div>
        <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:5px;">
          ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="energy-btn ${val === n ? "active" : ""}" data-scale="${key}" data-val="${n}" style="padding:7px 2px;">${n}</button>`).join("")}
        </div>
      </div>`;
  }

  function renderView() {
    if (st.tab === "checkin") {
      container.innerHTML = `
        ${st.capsule ? `
          <div class="panel" style="border-left:3px solid var(--ok);">
            <h3>Messaggio da un tuo giorno buono</h3>
            <div style="font-size:14px;color:var(--text);">"${esc(st.capsule.message)}"</div>
          </div>` : ""}

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Check-in rapido</h3>
            ${ratingRow("Umore", "mood", st.mood)}
            ${ratingRow("Energia", "energy", st.energy)}
            ${ratingRow("Stress", "stress", st.stress)}
            ${ratingRow("Motivazione", "motivation", st.motivation)}
          </div>

          <div class="panel">
            <h3>Emozioni &amp; Trigger</h3>
            <div class="muted" style="margin-bottom:4px;">Emozioni prevalenti:</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;">
              ${st.emotionsCat.map((e) => `<button type="button" class="mini-chip ${st.emotions.has(e) ? "active" : ""}" data-em="${esc(e)}">${esc(e)}</button>`).join("")}
            </div>
            <div class="muted" style="margin-bottom:4px;">Contesto / Trigger:</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;">
              ${st.triggersCat.map((t) => `<button type="button" class="mini-chip ${st.triggers.has(t) ? "active" : ""}" data-tr="${esc(t)}">${esc(t)}</button>`).join("")}
            </div>
            <textarea id="umNote" data-no-voice="true" style="min-height:80px;" placeholder="Nota libera o sfogo rapido…"></textarea>
            <div class="row">
              <button id="umMicBtn" class="btn sm">🎤 Registra vocale</button>
              <button id="umEpToggle" class="btn sm">${st.showEpisode ? "Nascondi episodio" : "Analizza episodio"}</button>
            </div>
            <div id="umMicStatus" class="muted" style="margin-top:4px;"></div>
          </div>
        </div>

        ${st.showEpisode ? `
          <div class="panel">
            <h3>Analisi episodio (Fatto vs Pensiero)</h3>
            <div class="subapp-grid-2">
              <input id="umFact" type="text" placeholder="1. Cosa è successo oggettivamente?">
              <input id="umHot" type="text" placeholder="2. Pensiero a caldo">
              <input id="umCtrl" type="text" placeholder="3. Cosa controllo subito?">
              <input id="umLetGo" type="text" placeholder="4. Cosa posso lasciare andare?">
            </div>
          </div>` : ""}

        <div class="panel">
          <h3>Ora &amp; Evento calendario (opzionale)</h3>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px;">
            <label style="font-size:12px;display:inline-flex;align-items:center;gap:6px;">
              <span class="muted">Ora</span>
              <input id="umTimeInp" type="time" value="${new Date().toTimeString().slice(0, 5)}" style="width:auto;min-width:100px;" />
            </label>
            <label style="font-size:12px;display:inline-flex;align-items:center;gap:6px;flex:1;min-width:180px;">
              <span class="muted">Evento:</span>
              <select id="umCalEventSel" style="flex:1;">
                <option value="">Nessun evento collegato</option>
              </select>
            </label>
          </div>
          <div class="subapp-grid-2">
            <div>
              <h3>1 piccola vittoria di oggi</h3>
              <input id="umWin" type="text" placeholder="Anche minuscola (es. ho chiuso 1 task, sono uscito 15 min)…">
            </div>
            <div>
              <h3>Capsula per un giorno difficile (opzionale)</h3>
              <div class="row" style="margin-top:0;">
                <input id="umCapsuleInp" type="text" placeholder="Scrivi un promemoria per quando sarai giù…">
                <button id="umCapsuleBtn" class="btn sm" style="flex:0 0 92px;">Salva capsula</button>
              </div>
            </div>
          </div>
          <button id="umSaveBtn" class="btn primary block" style="margin-top:12px;">Salva Check-in</button>
        </div>
      `;

      host.api("/api/p/umore_mente/calendar-options").then((co) => {
        const sel = container.querySelector("#umCalEventSel");
        if (!sel || !co || !co.available) return;
        const evs = co.events || [];
        evs.forEach((ev) => {
          const opt = document.createElement("option");
          opt.value = String(ev.id);
          opt.dataset.title = ev.title || "";
          opt.dataset.cat = ev.category || "";
          opt.dataset.time = ev.start_time || "";
          opt.textContent = `${ev.start_time ? ev.start_time + " · " : ""}${ev.title} (${ev.category || "evento"})`;
          sel.appendChild(opt);
        });
      }).catch(() => {});

      container.querySelectorAll("[data-scale]").forEach((b) => {
        b.addEventListener("click", () => { st[b.dataset.scale] = Number(b.dataset.val); renderView(); });
      });
      container.querySelectorAll("[data-em]").forEach((b) => {
        b.addEventListener("click", () => {
          const v = b.dataset.em;
          if (st.emotions.has(v)) st.emotions.delete(v); else st.emotions.add(v);
          renderView();
        });
      });
      container.querySelectorAll("[data-tr]").forEach((b) => {
        b.addEventListener("click", () => {
          const v = b.dataset.tr;
          if (st.triggers.has(v)) st.triggers.delete(v); else st.triggers.add(v);
          renderView();
        });
      });
      container.querySelector("#umEpToggle").addEventListener("click", () => { st.showEpisode = !st.showEpisode; renderView(); });

      container.querySelector("#umCapsuleBtn").addEventListener("click", async () => {
        const msg = container.querySelector("#umCapsuleInp").value.trim();
        if (!msg) return;
        await host.api("/api/p/umore_mente/capsules", { method: "POST", body: JSON.stringify({ message: msg }) });
        container.querySelector("#umCapsuleInp").value = "";
        host.toast("Capsula salvata per i giorni difficili");
      });

      container.querySelector("#umMicBtn").addEventListener("click", async () => {
        const btn = container.querySelector("#umMicBtn");
        const statusEl = container.querySelector("#umMicStatus");
        if (st.mediaRecorder && st.mediaRecorder.state === "recording") {
          try { st.mediaRecorder.requestData(); } catch (_) {}
          st.mediaRecorder.stop();
          return;
        }
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          statusEl.textContent = "Microfono bloccato: usa HTTPS (Tailscale) o localhost.";
          return;
        }
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          st.audioChunks = [];
          const mr = new MediaRecorder(stream);
          st.mediaRecorder = mr;
          mr.ondataavailable = (e) => { if (e.data && e.data.size > 0) st.audioChunks.push(e.data); };
          mr.onstop = async () => {
            stream.getTracks().forEach((t) => t.stop());
            btn.classList.remove("recording");
            btn.textContent = "⏳ Trascrizione…";
            try {
              const blob = new Blob(st.audioChunks, { type: mr.mimeType || "audio/webm" });
              const reader = new FileReader();
              reader.onloadend = async () => {
                const res = await host.api("/api/p/umore_mente/transcribe", {
                  method: "POST",
                  body: JSON.stringify({ audio_base64: reader.result, mime_type: blob.type }),
                });
                if (res.ok && res.text) {
                  const ta = container.querySelector("#umNote");
                  ta.value = (ta.value ? ta.value + "\n" : "") + res.text;
                  st.inputMode = "voice";
                  statusEl.textContent = "Trascritto — controlla e salva il check-in.";
                } else {
                  statusEl.textContent = res.error || "Nessuna parola rilevata.";
                }
                btn.textContent = "🎤 Registra vocale";
              };
              reader.readAsDataURL(blob);
            } catch (err) {
              statusEl.textContent = err.message;
              btn.textContent = "🎤 Registra vocale";
            }
          };
          mr.start(250);
          btn.classList.add("recording");
          btn.textContent = "⏹ Ferma";
          statusEl.textContent = "Registrazione in corso…";
        } catch (err) {
          statusEl.textContent = err.message;
        }
      });

      container.querySelector("#umSaveBtn").addEventListener("click", async () => {
        const timeEl = container.querySelector("#umTimeInp");
        const calSel = container.querySelector("#umCalEventSel");
        const opt = calSel && calSel.selectedOptions ? calSel.selectedOptions[0] : null;
        const payload = {
          entry_time: timeEl ? timeEl.value : "",
          linked_event_id: (calSel && calSel.value) || null,
          linked_event_title: (opt && opt.dataset && opt.dataset.title) || "",
          linked_event_category: (opt && opt.dataset && opt.dataset.cat) || "",
          linked_event_time: (opt && opt.dataset && opt.dataset.time) || "",
          mood: st.mood,
          energy: st.energy,
          stress: st.stress,
          motivation: st.motivation,
          emotions: [...st.emotions],
          triggers: [...st.triggers],
          note_raw: container.querySelector("#umNote").value.trim(),
          input_mode: st.inputMode,
          fact_text: (container.querySelector("#umFact") && container.querySelector("#umFact").value.trim()) || "",
          hot_thought: (container.querySelector("#umHot") && container.querySelector("#umHot").value.trim()) || "",
          controllable_action: (container.querySelector("#umCtrl") && container.querySelector("#umCtrl").value.trim()) || "",
          let_go_text: (container.querySelector("#umLetGo") && container.querySelector("#umLetGo").value.trim()) || "",
          win_text: container.querySelector("#umWin").value.trim(),
        };
        const res = await host.api("/api/p/umore_mente/entries", { method: "POST", body: JSON.stringify(payload) });
        st.emotions.clear();
        st.triggers.clear();
        st.inputMode = "text";
        host.toast(`Check-in salvato · Energia suggerita: ${res.suggested_energy}`);
        await fetchAll();
        renderView();
      });
      return;
    }

    if (st.tab === "consigli") {
      const states = ["rabbia", "stress", "demotivazione", "noia", "sovraccarico", "stanchezza", "ansia"];
      container.innerHTML = `
        <div class="panel">
          <h3>Consigli mirati (${esc(st.adviceState || "generale")})</h3>
          <div class="chip-tabs" style="margin-top:6px;">
            ${states.map((s) => `<button class="chip-tab ${st.adviceState === s ? "active" : ""}" data-adv-st="${s}">${s}</button>`).join("")}
          </div>
          ${st.advice.map((a) => `
            <div class="list-item">
              <div class="card-badges" style="margin-bottom:4px;">
                <span class="badge utile">${esc(a.category)}</span>
                ${a.duration_label ? `<span class="badge">${esc(a.duration_label)}</span>` : ""}
                <span class="badge">${esc(a.author_or_source)}</span>
              </div>
              <strong>${esc(a.title)}</strong>
              <div style="font-size:13px;color:var(--text);margin:4px 0 8px 0;">${esc(a.body_it)}</div>
              <div style="display:flex;gap:6px;align-items:center;">
                <button class="btn sm ok" data-adv-fb="${esc(a.id)}" data-val="1">👍 Utile</button>
                <button class="btn sm danger" data-adv-fb="${esc(a.id)}" data-val="-1">👎 Non fa per me</button>
                <span class="muted" style="margin-left:auto;">Score: ${a.feedback_score}</span>
              </div>
            </div>`).join("")}
        </div>

        <div class="panel">
          <h3>Consiglio su misura (LLM locale)</h3>
          <div class="row">
            <input id="advCustomNote" type="text" placeholder="Descrivi in 1 riga cosa ti blocca adesso…">
            <button id="advCustomBtn" class="btn sm primary" style="flex:0 0 110px;">Chiedi consiglio</button>
          </div>
          <div id="advCustomOut" style="margin-top:8px;"></div>
          <p class="muted" style="margin-top:10px;">Strumento personale di auto-riflessione: non ha scopo clinico né medico.</p>
        </div>`;

      container.querySelectorAll("[data-adv-st]").forEach((b) => {
        b.addEventListener("click", async () => { st.adviceState = b.dataset.advSt; await fetchAll(); renderView(); });
      });
      container.querySelectorAll("[data-adv-fb]").forEach((b) => {
        b.addEventListener("click", async () => {
          await host.api(`/api/p/umore_mente/advice/${encodeURIComponent(b.dataset.advFb)}/feedback`, {
            method: "POST",
            body: JSON.stringify({ feedback: Number(b.dataset.val) }),
          });
          host.toast("Feedback registrato");
          await fetchAll();
          renderView();
        });
      });
      container.querySelector("#advCustomBtn").addEventListener("click", async () => {
        const out = container.querySelector("#advCustomOut");
        out.innerHTML = `<div class="muted">⏳ Elaborazione consiglio locale…</div>`;
        const res = await host.api("/api/p/umore_mente/advice/custom", {
          method: "POST",
          body: JSON.stringify({ note: container.querySelector("#advCustomNote").value.trim(), state: st.adviceState }),
        });
        out.innerHTML = `<div class="example-box">${esc(res.suggestion)}</div>`;
      });
      return;
    }

    if (st.tab === "andamento") {
      const an = st.analytics || {};
      const corr = an.correlations || {};
      container.innerHTML = `
        <div class="panel">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <h3 style="margin:0;">Andamento (${an.entries_count || 0} check-in)</h3>
            <div style="display:flex;gap:6px;">
              ${[7, 30, 90].map((d) => `<button class="mini-chip ${st.days === d ? "active" : ""}" data-days="${d}">${d} gg</button>`).join("")}
            </div>
          </div>
          <div style="margin-top:10px;">${renderMultiLineSvg(an.series)}</div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Emozioni frequenti</h3>
            ${renderFreqBarsSvg(an.top_emotions)}
          </div>
          <div class="panel">
            <h3>Trigger frequenti</h3>
            ${renderFreqBarsSvg(an.top_triggers)}
          </div>
        </div>

        <div class="panel">
          <h3>Pattern osservati sui tuoi dati</h3>
          <p class="muted" style="margin:0 0 8px 0;">${esc(corr.disclaimer || "")}</p>
          ${corr.palestra ? `
            <div class="list-item">
              <strong>Palestra (giorni allenati: ${corr.palestra.workout_days_count} vs riposo: ${corr.palestra.rest_days_count})</strong>
              <span class="muted">Umore medio: ${corr.palestra.mood_with_workout ?? "—"} con allenamento vs ${corr.palestra.mood_without_workout ?? "—"} senza · Stress: ${corr.palestra.stress_with_workout ?? "—"} vs ${corr.palestra.stress_without_workout ?? "—"}</span>
            </div>` : ""}
          ${corr.morning_ai ? `
            <div class="list-item">
              <strong>MorningAI Menu (giorni con task completati: ${corr.morning_ai.menu_done_days})</strong>
              <span class="muted">Motivazione media: ${corr.morning_ai.motivation_with_menu_done ?? "—"} vs ${corr.morning_ai.motivation_without_menu_done ?? "—"}</span>
            </div>` : ""}
        </div>`;

      container.querySelectorAll("[data-days]").forEach((b) => {
        b.addEventListener("click", async () => { st.days = Number(b.dataset.days); await fetchAll(); renderView(); });
      });
      return;
    }

    // Tab "diario"
    container.innerHTML = `
      <div class="panel">
        <h3>Diario (${st.entries.length})</h3>
        <div class="row" style="margin-bottom:10px;">
          <select id="dFiltEm">
            <option value="">Emozione: tutte</option>
            ${st.emotionsCat.map((e) => `<option value="${esc(e)}" ${st.filterEmotion === e ? "selected" : ""}>${esc(e)}</option>`).join("")}
          </select>
          <select id="dFiltTr">
            <option value="">Trigger: tutti</option>
            ${st.triggersCat.map((t) => `<option value="${esc(t)}" ${st.filterTrigger === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
          </select>
        </div>
        ${st.entries.length ? st.entries.map((e) => `
          <div class="list-item">
            <div class="card-badges" style="margin-bottom:4px;">
              <span class="badge">${esc(e.entry_date)}${e.entry_time ? ` · ${esc(e.entry_time)}` : ""}</span>
              ${e.linked_event_title ? `<span class="badge" style="border-color:var(--accent);color:var(--accent-text);">${esc(e.linked_event_title)}</span>` : ""}
              <span class="badge ok">U ${e.mood}/5</span>
              <span class="badge">E ${e.energy}/5</span>
              <span class="badge utile">S ${e.stress}/5</span>
              <span class="badge warn">M ${e.motivation}/5</span>
              ${(e.emotions || []).map((em) => `<span class="badge">${esc(em)}</span>`).join("")}
            </div>
            ${e.note_raw ? `<div style="font-size:13px;color:var(--text);margin:4px 0;">${esc(e.note_raw)}</div>` : ""}
            ${e.win_text ? `<div class="muted" style="color:var(--ok);">Vittoria: ${esc(e.win_text)}</div>` : ""}
            ${e.followup_note ? `<div class="muted" style="margin-top:4px;"><b>Follow-up:</b> ${esc(e.followup_note)}</div>` : ""}
            <div class="row" style="margin-top:6px;">
              <button class="btn sm" data-fu-id="${e.id}" data-fu-cur="${esc(e.followup_note || "")}">+ Follow-up</button>
              <button class="btn sm danger" data-del-id="${e.id}">Elimina</button>
            </div>
          </div>`).join("") : `<div class="muted">Nessuna voce nel diario.</div>`}
      </div>`;

    container.querySelector("#dFiltEm").addEventListener("change", async (e) => { st.filterEmotion = e.target.value; await fetchAll(); renderView(); });
    container.querySelector("#dFiltTr").addEventListener("change", async (e) => { st.filterTrigger = e.target.value; await fetchAll(); renderView(); });
    container.querySelectorAll("[data-fu-id]").forEach((b) => {
      b.addEventListener("click", async () => {
        const txt = prompt("Aggiungi follow-up a mente fredda:", b.dataset.fuCur || "");
        if (txt === null) return;
        await host.api(`/api/p/umore_mente/entries/${b.dataset.fuId}`, { method: "PATCH", body: JSON.stringify({ followup_note: txt }) });
        host.toast("Follow-up salvato");
        await fetchAll();
        renderView();
      });
    });
    container.querySelectorAll("[data-del-id]").forEach((b) => {
      b.addEventListener("click", async () => {
        await host.api(`/api/p/umore_mente/entries/${b.dataset.delId}`, { method: "DELETE" });
        host.toast("Voce eliminata");
        await fetchAll();
        renderView();
      });
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "checkin";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    renderView();
    window.scrollTo(0, 0);
  }

  host.setHeaderAction(
    `<div style="display:flex;gap:6px;align-items:center;"><a class="btn sm ghost" style="text-decoration:none;" href="/apps/umore/">Studio ↗</a><a class="btn sm ghost" style="text-decoration:none;" href="/api/p/umore_mente/export.csv" target="_blank">⬇ CSV</a></div>`
  );
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchAll();
  renderView();
}
