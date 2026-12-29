(() => {
  const $ = (id) => document.getElementById(id);
  const st = {
    tab: "cook",
    recipes: [],
    selectedRecId: "",
    servings: 2,
    checkedIngs: new Set(),
    doneSteps: new Set(),
    activeStepIdx: 0,
    timers: [], // { id, label, totalSec, leftSec, running }
    events: [],
    selectedEventId: "",
    serviceTime: "20:30",
    receipts: [],
    prices: [],
    wakeLock: null,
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
      headers: {
        "Content-Type": "application/json",
        "X-MorningAI-CSRF": "1",
        ...(options.headers || {}),
      },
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

  // Wake Lock opzionale
  $("wakeLockBtn").addEventListener("click", async () => {
    if (st.wakeLock) {
      try { await st.wakeLock.release(); } catch (_) {}
      st.wakeLock = null;
      $("wakeLockBtn").textContent = "Schermo: auto";
      return;
    }
    if (!("wakeLock" in navigator)) {
      toast("Wake Lock non supportato su questo browser");
      return;
    }
    try {
      st.wakeLock = await navigator.wakeLock.request("screen");
      $("wakeLockBtn").textContent = "Schermo: acceso";
      st.wakeLock.addEventListener("release", () => {
        st.wakeLock = null;
        $("wakeLockBtn").textContent = "Schermo: auto";
      });
    } catch (e) {
      toast("Impossibile attivare Wake Lock");
    }
  });

  function beepDone() {
    try { if (navigator.vibrate) navigator.vibrate([200, 100, 200]); } catch (_) {}
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.value = 880;
      osc.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.35);
    } catch (_) {}
  }

  setInterval(() => {
    let changed = false;
    for (const t of st.timers) {
      if (t.running && t.leftSec > 0) {
        t.leftSec -= 1;
        changed = true;
        if (t.leftSec === 0) {
          t.running = false;
          beepDone();
          toast(`Timer terminato: ${t.label}`, 4500);
        }
      }
    }
    if (changed && st.tab === "cook") renderTimersBar();
  }, 1000);

  function fmtTime(sec) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function fmtQty(qty, baseServ, targetServ, unit) {
    if (unit === "qb") return "q.b.";
    const v = (Number(qty || 0) * targetServ) / Math.max(1, Number(baseServ || 1));
    return `${v >= 10 ? Math.round(v) : Math.round(v * 10) / 10} ${unit}`;
  }

  function subtractMinutes(hhmm, mins) {
    const [h, m] = (hhmm || "20:30").split(":").map((x) => Number(x) || 0);
    let total = h * 60 + m - Number(mins || 0);
    while (total < 0) total += 1440;
    const nh = Math.floor(total / 60) % 24;
    const nm = total % 60;
    return `${String(nh).padStart(2, "0")}:${String(nm).padStart(2, "0")}`;
  }

  function startOrAddTimerSec(totalSec, label) {
    const sec = Math.max(5, Math.round(Number(totalSec) || 60));
    const id = `tm_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    st.timers.push({ id, label, totalSec: sec, leftSec: sec, running: true });
    toast(`Timer avviato: ${label}`);
    renderTimersBar();
  }

  function renderTimersBar() {
    const box = $("studioTimersBox");
    if (!box) return;
    if (!st.timers.length) {
      box.innerHTML = `<span class="muted">Tocca un tempo evidenziato negli step (es. "12 min") per avviare un timer.</span>`;
      return;
    }
    box.innerHTML = st.timers.map((t) => `
      <span class="timer-pill">
        <span>${esc(t.label)}: <b>${fmtTime(t.leftSec)}</b></span>
        <button class="mini-chip" data-tm-toggle="${t.id}">${t.running ? "Pausa" : "Avvia"}</button>
        <button class="mini-chip" data-tm-reset="${t.id}">Reset</button>
        <button class="mini-chip" data-tm-del="${t.id}">×</button>
      </span>`).join("");
    box.querySelectorAll("[data-tm-toggle]").forEach((b) => {
      b.addEventListener("click", () => {
        const tm = st.timers.find((x) => x.id === b.dataset.tmToggle);
        if (tm) { tm.running = !tm.running; renderTimersBar(); }
      });
    });
    box.querySelectorAll("[data-tm-reset]").forEach((b) => {
      b.addEventListener("click", () => {
        const tm = st.timers.find((x) => x.id === b.dataset.tmReset);
        if (tm) { tm.leftSec = tm.totalSec; tm.running = false; renderTimersBar(); }
      });
    });
    box.querySelectorAll("[data-tm-del]").forEach((b) => {
      b.addEventListener("click", () => {
        st.timers = st.timers.filter((x) => x.id !== b.dataset.tmDel);
        renderTimersBar();
      });
    });
  }

  function highlightMinutesInStep(stepText, idx) {
    const escaped = esc(stepText);
    const rx = /(\d+)(?:\s*[-–]\s*(\d+))?\s*(ore|ora|minuti|minuto|min\b|secondi|secondo|sec\b)/gi;
    return escaped.replace(rx, (full, n1, n2, unit) => {
      const a = Number(n1);
      const b = n2 ? Number(n2) : a;
      const val = Math.round((a + b) / 2);
      const u = unit.toLowerCase();
      const secs = u.startsWith("or") ? val * 3600 : (u.startsWith("sec") ? val : val * 60);
      return `<button type="button" class="mini-chip active" style="margin:0 2px;font-size:13px;" data-start-sec="${secs}" data-step-lbl="Step ${idx + 1} (${full})">⏱ ${full}</button>`;
    });
  }

  async function loadAll() {
    const [mRes, eRes, rRes, pRes] = await Promise.all([
      api("/api/p/cucina_dispensa/match"),
      api("/api/p/cucina_dispensa/events"),
      api("/api/p/cucina_dispensa/receipts"),
      api("/api/p/cucina_dispensa/prices"),
    ]);
    st.recipes = mRes.all || [];
    if (!st.selectedRecId && st.recipes.length) {
      st.selectedRecId = st.recipes[0].id;
      st.servings = Number(st.recipes[0].servings || 2);
    }
    st.events = eRes.events || [];
    if (!st.selectedEventId && st.events.length) st.selectedEventId = st.events[0].id;
    st.receipts = rRes.receipts || [];
    st.prices = pRes.prices || [];
  }

  function render() {
    const main = $("studioMain");
    document.querySelectorAll("[data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === st.tab));

    if (st.tab === "cook") {
      const rec = st.recipes.find((r) => r.id === st.selectedRecId) || st.recipes[0];
      if (!rec) { main.innerHTML = `<div class="panel">Nessuna ricetta disponibile.</div>`; return; }
      const steps = String(rec.steps_it || "").split(/\n+/).map((s) => s.trim()).filter(Boolean);
      const rVal = Number(rec.rating || 0);

      main.innerHTML = `
        <div class="panel">
          <div class="row" style="margin-top:0;">
            <select id="stRecSel">
              ${st.recipes.map((r) => `<option value="${esc(r.id)}" ${r.id === rec.id ? "selected" : ""}>${esc(r.title)} (${r.prep_min}m · ${r.cuisine})</option>`).join("")}
            </select>
            <div style="display:flex;gap:8px;align-items:center;flex:0 0 auto;">
              <button id="stServM" class="btn sm">−</button>
              <strong style="min-width:64px;text-align:center;">${st.servings} porz.</strong>
              <button id="stServP" class="btn sm">+</button>
            </div>
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-top:10px;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-st-rate="${n}" data-cur-rate="${rVal}" style="background:none;border:none;font-size:20px;cursor:pointer;color:${n <= rVal ? "var(--warn)" : "var(--line-strong)"};">★</button>`).join("")}
              ${rVal > 0 ? `<button type="button" id="stUnrateBtn" class="mai-rating-clear">× Azzera voto</button>` : ""}
              <span class="badge">${Math.round(rec.kcal_per_serving || 0)} kcal/p</span>
              <span class="badge">€${Number(rec.cost_per_serving || 0).toFixed(2)}/p (${esc(rec.price_source || "stimato")})</span>
            </div>
            <button id="stCookedBtn" class="btn sm ok">✓ Ho cucinato questa</button>
          </div>
          <div id="studioTimersBox" style="margin-top:10px;padding-top:8px;border-top:var(--border);"></div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Ingredienti (${(rec.ingredients || []).length})</h3>
            ${(rec.ingredients || []).map((i) => {
              const chk = st.checkedIngs.has(i.id);
              return `
                <label class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:10px;cursor:pointer;font-size:16px;${chk ? "opacity:0.45;text-decoration:line-through;" : ""}">
                  <span><input type="checkbox" data-ing-chk="${esc(i.id)}" ${chk ? "checked" : ""}> ${esc(i.name)}</span>
                  <strong style="font-variant-numeric:tabular-nums;">${esc(fmtQty(i.qty, rec.servings, st.servings, i.unit))}</strong>
                </label>`;
            }).join("")}
          </div>

          <div class="panel">
            <h3>Cook Mode passo-passo</h3>
            ${steps.map((s, idx) => `
              <div class="cook-step ${st.doneSteps.has(idx) ? "done-step" : (st.activeStepIdx === idx ? "active-step" : "")}" data-step-idx="${idx}">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                  <span class="badge">Step ${idx + 1}/${steps.length}</span>
                  <button type="button" class="mini-chip" data-step-done="${idx}">${st.doneSteps.has(idx) ? "Riapri" : "✓ Fatto"}</button>
                </div>
                <div style="display:flex;gap:12px;align-items:flex-start;">
                  ${window.CucinaStepDiagrams ? window.CucinaStepDiagrams.renderStepDiagram(s, { size: 58 }) : ""}
                  <div style="flex:1;">${highlightMinutesInStep(s, idx)}</div>
                </div>
              </div>`).join("")}
            <div style="margin-top:12px;padding-top:10px;border-top:var(--border);">
              <div class="muted" style="margin-bottom:6px;font-weight:700;">+ TIMER LIBERO</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                ${[1, 5, 10, 15].map((m) => `<button type="button" class="mini-chip" data-free-min="${m}">+${m}m</button>`).join("")}
                <input id="freeTimerInp" type="text" placeholder="Minuti" style="width:76px;padding:4px 8px;font-size:12px;">
                <button type="button" id="freeTimerBtn" class="btn sm primary">Avvia</button>
              </div>
            </div>
          </div>
        </div>`;

      renderTimersBar();
      $("stRecSel").addEventListener("change", (e) => {
        st.selectedRecId = e.target.value;
        const r2 = st.recipes.find((x) => x.id === st.selectedRecId);
        st.servings = Number((r2 && r2.servings) || 2);
        st.checkedIngs.clear();
        st.doneSteps.clear();
        st.activeStepIdx = 0;
        render();
      });
      $("stServM").addEventListener("click", () => { st.servings = Math.max(1, st.servings - 1); render(); });
      $("stServP").addEventListener("click", () => { st.servings = Math.min(24, st.servings + 1); render(); });
      main.querySelectorAll("[data-st-rate]").forEach((b) => {
        b.addEventListener("click", async () => {
          const val = Number(b.dataset.stRate);
          const cur = Number(b.dataset.curRate || 0);
          const next = val === cur ? null : val;
          await api(`/api/p/cucina_dispensa/recipes/${encodeURIComponent(rec.id)}/rate`, {
            method: "POST",
            body: JSON.stringify({ rating: next }),
          });
          toast(next ? `Valutazione ${next}★ salvata` : "Valutazione rimossa");
          await loadAll();
          render();
        });
      });
      if ($("stUnrateBtn")) {
        $("stUnrateBtn").addEventListener("click", async () => {
          await api(`/api/p/cucina_dispensa/recipes/${encodeURIComponent(rec.id)}/rate`, {
            method: "POST",
            body: JSON.stringify({ rating: null }),
          });
          toast("Valutazione rimossa");
          await loadAll();
          render();
        });
      }
      $("stCookedBtn").addEventListener("click", async () => {
        await api("/api/p/cucina_dispensa/cook", { method: "POST", body: JSON.stringify({ recipe_id: rec.id, servings: st.servings }) });
        toast("Piatto registrato (scorte aggiornate)");
        await loadAll();
        render();
      });
      main.querySelectorAll("[data-ing-chk]").forEach((cb) => {
        cb.addEventListener("change", () => {
          const id = cb.dataset.ingChk;
          if (cb.checked) st.checkedIngs.add(id); else st.checkedIngs.delete(id);
          render();
        });
      });
      main.querySelectorAll("[data-step-done]").forEach((b) => {
        b.addEventListener("click", (e) => {
          e.stopPropagation();
          const idx = Number(b.dataset.stepDone);
          if (st.doneSteps.has(idx)) st.doneSteps.delete(idx); else { st.doneSteps.add(idx); st.activeStepIdx = idx + 1; }
          render();
        });
      });
      main.querySelectorAll("[data-start-sec]").forEach((b) => {
        b.addEventListener("click", (e) => {
          e.stopPropagation();
          startOrAddTimerSec(Number(b.dataset.startSec), b.dataset.stepLbl);
        });
      });
      main.querySelectorAll("[data-free-min]").forEach((b) => {
        b.addEventListener("click", () => {
          const m = Number(b.dataset.freeMin);
          startOrAddTimerSec(m * 60, `Timer ${m}m`);
        });
      });
      if ($("freeTimerBtn")) {
        $("freeTimerBtn").addEventListener("click", () => {
          const m = Number($("freeTimerInp").value.replace(",", "."));
          if (!m || m <= 0) return;
          startOrAddTimerSec(m * 60, `Timer ${m}m`);
          $("freeTimerInp").value = "";
        });
      }
      return;
    }

    if (st.tab === "eventi") {
      const ev = st.events.find((x) => x.id === st.selectedEventId) || st.events[0] || null;
      main.innerHTML = `
        <div class="panel">
          <h3>Organizzatore Eventi &amp; Timeline a ritroso</h3>
          <div class="row">
            <input id="evStTheme" type="text" placeholder="Nuovo evento (es. Cena giapponese, Cenone Natale…)">
            <input id="evStGuests" type="text" value="6" placeholder="Ospiti" style="max-width:85px;">
            <input id="evStBudget" type="text" value="18" placeholder="€/ospite" style="max-width:95px;">
            <button id="evStGen" class="btn sm primary" style="flex:0 0 130px;">✨ Genera Evento</button>
          </div>
          ${st.events.length ? `
            <div class="chip-tabs" style="margin-top:10px;">
              ${st.events.map((x) => `<button class="chip-tab ${ev && ev.id === x.id ? "active" : ""}" data-ev-sel="${esc(x.id)}">${esc(x.title)} (${x.guests}p)</button>`).join("")}
            </div>` : ""}
        </div>

        ${ev ? `
          <div class="subapp-grid-2">
            <div class="panel">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
                <h3 style="margin:0;">Timeline (servizio ore ${esc(st.serviceTime)})</h3>
                <div style="display:flex;gap:6px;align-items:center;">
                  <button id="evStRegenBtn" class="btn sm">↻ Rigenera menu</button>
                  <input id="evServiceTime" type="text" value="${esc(st.serviceTime)}" style="max-width:78px;padding:5px 8px;">
                </div>
              </div>
              ${(ev.courses || []).map((c) => `
                <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                  <div>
                    <span class="badge utile">${subtractMinutes(st.serviceTime, c.prep_offset_min)}</span>
                    <span class="badge">${esc(c.course_type)}</span>
                    <strong style="display:inline;margin-left:4px;">${esc(c.title)}</strong>
                  </div>
                  <button class="mini-chip" data-ev-swap="${c.id}">↻ Cambia</button>
                </div>`).join("")}
              <div class="card-badges" style="margin-top:12px;">
                <span class="badge ok">Totale: €${Number(ev.total_cost_eur || 0).toFixed(2)}</span>
                <span class="badge">€${Number(ev.cost_per_guest_eur || 0).toFixed(2)}/ospite (budget €${ev.budget_per_guest_eur})</span>
                <span class="badge">~${Math.round(ev.kcal_per_guest || 0)} kcal/ospite</span>
              </div>
            </div>

            <div class="panel">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <h3 style="margin:0;">Spesa aggregata mancante (${(ev.shopping_needed || []).length})</h3>
                ${(ev.shopping_needed || []).length ? `<button id="evStShopAll" class="btn sm primary">+ Tutto alla spesa</button>` : ""}
              </div>
              <div style="margin-top:8px;">
                ${(ev.shopping_needed || []).map((s) => `<div class="list-item" style="padding:6px 0;">${esc(s.name)} — <b>${s.qty} ${esc(s.unit)}</b></div>`).join("") || `<div class="muted">Hai già tutto in dispensa.</div>`}
              </div>
            </div>
          </div>` : `<div class="panel"><div class="muted">Genera il tuo primo evento qui sopra.</div></div>`}
      `;

      $("evStGen").addEventListener("click", async () => {
        const theme = $("evStTheme").value.trim() || "Cena speciale";
        const res = await api("/api/p/cucina_dispensa/events/generate", {
          method: "POST",
          body: JSON.stringify({ title: theme, theme, guests: Number($("evStGuests").value) || 6, budget_per_guest_eur: Number($("evStBudget").value) || 18 }),
        });
        st.selectedEventId = res.event.id;
        toast("Evento generato e sincronizzato");
        await loadAll();
        render();
      });
      main.querySelectorAll("[data-ev-sel]").forEach((b) => {
        b.addEventListener("click", () => { st.selectedEventId = b.dataset.evSel; render(); });
      });
      const stTime = $("evServiceTime");
      if (stTime) stTime.addEventListener("change", (e) => { st.serviceTime = e.target.value.trim() || "20:30"; render(); });
      if ($("evStRegenBtn") && ev) {
        $("evStRegenBtn").addEventListener("click", async () => {
          const excl = (ev.courses || []).map((c) => c.recipe_id).filter(Boolean);
          await api("/api/p/cucina_dispensa/events/generate", {
            method: "POST",
            body: JSON.stringify({
              replace_event_id: ev.id,
              title: ev.title,
              theme: ev.theme || ev.title,
              guests: ev.guests,
              budget_per_guest_eur: ev.budget_per_guest_eur,
              exclude_recipe_ids: excl,
            }),
          });
          toast("Menu rigenerato con nuove portate");
          await loadAll();
          render();
        });
      }
      main.querySelectorAll("[data-ev-swap]").forEach((b) => {
        b.addEventListener("click", async () => {
          if (!ev) return;
          await api(`/api/p/cucina_dispensa/events/${encodeURIComponent(ev.id)}/swap-course`, {
            method: "POST",
            body: JSON.stringify({ course_id: Number(b.dataset.evSwap) }),
          });
          toast("Portata sostituita");
          await loadAll();
          render();
        });
      });
      const shopAll = $("evStShopAll");
      if (shopAll && ev) {
        shopAll.addEventListener("click", async () => {
          await api("/api/p/cucina_dispensa/shopping/bulk", {
            method: "POST",
            body: JSON.stringify({ items: (ev.shopping_needed || []).map((x) => x.name) }),
          });
          toast("Ingredienti inviati alla lista spesa");
        });
      }
      return;
    }

    // Tab "prezzi"
    main.innerHTML = `
      <div class="panel" id="cucExtraChartsBox">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:6px;">
          <h3 style="margin:0;">Mappa Ricette &amp; Andamento Prezzi</h3>
          <div style="display:flex;gap:4px;">
            <button class="btn sm primary" id="cucScModeCost">€/porz vs kcal</button>
            <button class="btn sm ghost" id="cucScModeTime">min vs ★</button>
          </div>
        </div>
        <div id="cucScatterBox" class="muted">Caricamento grafici…</div>
        <div id="cucPriceTrendBox" style="margin-top:10px;" class="muted"></div>
      </div>

      <div class="panel">
        <h3>Archivio Scontrini (${st.receipts.length})</h3>
        ${st.receipts.length ? `
          <table class="studio-table">
            <thead><tr><th>Data</th><th>Negozio</th><th>Totale</th><th>Alert Sovrapprezzo</th></tr></thead>
            <tbody>
              ${st.receipts.map((r) => `
                <tr>
                  <td>${esc(r.purchased_at)}</td>
                  <td><b>${esc(r.store_name)}</b></td>
                  <td>€${Number(r.total_eur || 0).toFixed(2)}</td>
                  <td>${(r.overpay_alerts || []).length
                    ? r.overpay_alerts.map((a) => `<span class="badge danger">${esc(a.name)} +${a.overpay_pct}%</span>`).join(" ")
                    : `<span class="badge ok">OK</span>`}</td>
                </tr>`).join("")}
            </tbody>
          </table>` : `<div class="muted">Nessuno scontrino scansionato finora.</div>`}
      </div>

      <div class="panel">
        <h3>Listino Prezzi Ingredienti (${st.prices.length})</h3>
        <table class="studio-table">
          <thead><tr><th>Ingrediente</th><th>Prezzo base</th><th>Fonte</th><th>Negozio</th></tr></thead>
          <tbody>
            ${st.prices.slice(0, 60).map((p) => `
              <tr>
                <td>${esc(p.name)}</td>
                <td><b>€${Number(p.price_per_base_unit || 0).toFixed(2)} / ${esc(p.unit)}</b></td>
                <td><span class="badge ${p.source === "scontrino" ? "ok" : ""}">${esc(p.source)}</span></td>
                <td class="muted">${esc(p.store_name || "-")}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>`;

    // Carica e renderizza grafici extra (scatter ricette + trend prezzi)
    (async () => {
      try {
        const ex = await api("/api/p/cucina_dispensa/analytics/extra");
        const scBox = $("cucScatterBox");
        const ptBox = $("cucPriceTrendBox");
        let scMode = "cost";
        const drawScatter = () => {
          if (!scBox) return;
          const pts = ex.scatter_recipes || [];
          if (!pts.length) { scBox.innerHTML = `<div class="muted">Nessuna ricetta disponibile.</div>`; return; }
          if (scMode === "cost") {
            const maxX = Math.max(2, ...pts.map((p) => p.cost_eur || 0));
            const maxY = Math.max(200, ...pts.map((p) => p.kcal || 0));
            const dots = pts.map((p) => {
              const cx = 24 + Math.round(((p.cost_eur || 0) / maxX) * 260);
              const cy = 84 - Math.round(((p.kcal || 0) / maxY) * 66);
              return `<circle cx="${cx}" cy="${cy}" r="4" fill="var(--accent)" opacity="0.78" data-open-sc-rec="${esc(p.id)}" style="cursor:pointer;"><title>${esc(p.title)}: €${p.cost_eur} · ${p.kcal} kcal</title></circle>`;
            }).join("");
            scBox.innerHTML = `<svg viewBox="0 0 304 98" style="width:100%;max-width:520px;height:auto;display:block;">
              <rect x="24" y="51" width="104" height="33" fill="var(--accent-soft)" stroke="var(--accent)" stroke-dasharray="3 2" opacity="0.6"/>
              <line x1="24" y1="84" x2="290" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
              <line x1="24" y1="14" x2="24" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
              ${dots}
              <text x="24" y="95" fill="var(--text-muted)" font-size="8">€0</text>
              <text x="288" y="95" text-anchor="end" fill="var(--text-muted)" font-size="8">€${maxX.toFixed(1)}/porz</text>
              <text x="28" y="15" fill="var(--text-muted)" font-size="8">${maxY.toFixed(0)} kcal</text>
            </svg>`;
          } else {
            const maxX = Math.max(20, ...pts.map((p) => p.prep_min || 0));
            const dots = pts.map((p) => {
              const cx = 24 + Math.round(((p.prep_min || 0) / maxX) * 260);
              const cy = 84 - Math.round(((Number(p.rating || 3)) / 5) * 66);
              return `<circle cx="${cx}" cy="${cy}" r="4" fill="${p.rating ? "var(--accent)" : "var(--text-muted)"}" opacity="0.8" data-open-sc-rec="${esc(p.id)}" style="cursor:pointer;"><title>${esc(p.title)}: ${p.prep_min} min · ${p.rating || "n.v."}★</title></circle>`;
            }).join("");
            scBox.innerHTML = `<svg viewBox="0 0 304 98" style="width:100%;max-width:520px;height:auto;display:block;">
              <rect x="24" y="14" width="104" height="32" fill="var(--accent-soft)" stroke="var(--accent)" stroke-dasharray="3 2" opacity="0.6"/>
              <line x1="24" y1="84" x2="290" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
              <line x1="24" y1="14" x2="24" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
              ${dots}
              <text x="24" y="95" fill="var(--text-muted)" font-size="8">0 min</text>
              <text x="288" y="95" text-anchor="end" fill="var(--text-muted)" font-size="8">${maxX} min</text>
              <text x="28" y="15" fill="var(--text-muted)" font-size="8">5★</text>
            </svg>`;
          }
          scBox.querySelectorAll("[data-open-sc-rec]").forEach((el) => {
            el.addEventListener("click", () => {
              st.activeRecipeId = el.dataset.openScRec;
              st.tab = "cook";
              render();
            });
          });
        };
        drawScatter();
        const bC = $("cucScModeCost"), bT = $("cucScModeTime");
        if (bC && bT) {
          bC.onclick = () => { scMode = "cost"; bC.className = "btn sm primary"; bT.className = "btn sm ghost"; drawScatter(); };
          bT.onclick = () => { scMode = "time"; bT.className = "btn sm primary"; bC.className = "btn sm ghost"; drawScatter(); };
        }
        if (ptBox) {
          const trends = ex.price_trends || [];
          if (!trends.length) {
            ptBox.innerHTML = `<div class="muted" style="font-size:12px;">Andamento prezzi: servono almeno 2 rilevazioni storiche per lo stesso ingrediente (es. da scontrini/import).</div>`;
          } else {
            const drawTrend = (idx) => {
              const t = trends[idx];
              const pVals = t.points.map((x) => x.price);
              const mn = Math.min(...pVals), mx = Math.max(...pVals);
              const sp = mx - mn || 1;
              const step = t.points.length > 1 ? 240 / (t.points.length - 1) : 0;
              const line = t.points.map((x, i) => `${16 + i * step},${58 - Math.round(((x.price - mn) / sp) * 40)}`).join(" ");
              const col = t.delta_pct > 0 ? "var(--accent-text)" : "var(--ok)";
              ptBox.querySelector("#cucPtSvg").innerHTML = `<div style="font-size:12px;margin:4px 0;font-variant-numeric:tabular-nums;">Delta: <strong style="color:${col};">${t.delta_pct > 0 ? "+" : ""}${t.delta_pct}%</strong></div>
                <svg viewBox="0 0 280 68" style="width:100%;max-width:420px;height:68px;display:block;"><polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${line}"/></svg>`;
            };
            ptBox.innerHTML = `<div style="display:flex;gap:8px;align-items:center;"><span class="muted" style="font-size:12px;">Storico prezzo:</span><select id="cucPtSel" class="input" style="max-width:220px;">${trends.map((t, i) => `<option value="${i}">${esc(t.name)} (${t.delta_pct > 0 ? "+" : ""}${t.delta_pct}%)</option>`).join("")}</select></div><div id="cucPtSvg"></div>`;
            drawTrend(0);
            ptBox.querySelector("#cucPtSel").onchange = (e) => drawTrend(Number(e.target.value));
          }
        }
      } catch (_) {}
    })();
  }

  document.querySelectorAll("[data-stab]").forEach((b) => {
    b.addEventListener("click", () => { st.tab = b.dataset.stab; render(); window.scrollTo(0, 0); });
  });

  loadAll().then(render).catch((err) => {
    $("studioMain").innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">${esc(err.message)}</div></div>`;
  });
})();
