// Sub-app a schermo intero: Calendario & Agenda (Settimana · Mese · Scadenze)
export async function mount(container, host) {
  const TABS = [
    { id: "settimana", label: "Settimana" },
    { id: "mese", label: "Mese" },
    { id: "scadenze", label: "Scadenze" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const now = new Date();
  const todayIso = toIso(now);

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "settimana",
    weekStart: mondayOf(now),
    monthYear: now.getFullYear(),
    monthIdx: now.getMonth(), // 0..11
    selectedDay: todayIso,
    showForm: false,
    editId: null,
    events: [],
    deadlines: [],
    freeHours: 8,
    suggestedEnergy: "carico",
    includeExternal: true,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toIso(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function mondayOf(d) {
    const c = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const wd = (c.getDay() + 6) % 7; // 0=Mon..6=Sun
    c.setDate(c.getDate() - wd);
    return c;
  }

  function addDays(d, n) {
    const c = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    c.setDate(c.getDate() + n);
    return c;
  }

  function daysDiff(isoDate) {
    const a = new Date(todayIso + "T00:00:00");
    const b = new Date(isoDate + "T00:00:00");
    return Math.round((b - a) / 86400000);
  }

  const DAY_NAMES = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"];
  const MONTH_NAMES = ["Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"];

  async function fetchData() {
    if (st.tab === "scadenze") {
      const [dl, ev] = await Promise.all([
        host.api("/api/p/calendario_agenda/deadlines"),
        host.api(`/api/p/calendario_agenda/events?from=${todayIso}&to=${todayIso}&include_external=${st.includeExternal ? 1 : 0}`),
      ]);
      st.deadlines = dl.deadlines || [];
      st.freeHours = ev.free_hours_today ?? st.freeHours;
      st.suggestedEnergy = ev.suggested_energy || st.suggestedEnergy;
      return;
    }
    let dFrom = "";
    let dTo = "";
    if (st.tab === "settimana") {
      dFrom = toIso(st.weekStart);
      dTo = toIso(addDays(st.weekStart, 6));
    } else {
      dFrom = toIso(new Date(st.monthYear, st.monthIdx, 1));
      dTo = toIso(new Date(st.monthYear, st.monthIdx + 1, 0));
    }
    const res = await host.api(`/api/p/calendario_agenda/events?from=${dFrom}&to=${dTo}&include_external=${st.includeExternal ? 1 : 0}`);
    st.events = res.events || [];
    st.freeHours = res.free_hours_today ?? 8;
    st.suggestedEnergy = res.suggested_energy || "carico";
  }

  function renderCreateForm(defaultCat = "personale", defaultDate = st.selectedDay || todayIso) {
    if (!st.showForm) return "";
    const editing = st.editId ? (st.events.find((x) => x.id === st.editId) || st.deadlines.find((x) => x.id === st.editId) || null) : null;
    const fTitle = editing ? editing.title : "";
    const fDate = editing ? editing.event_date : defaultDate;
    const fCat = editing ? editing.category : defaultCat;
    const fStart = editing ? (editing.start_time || "") : "10:00";
    const fEnd = editing ? (editing.end_time || "") : "11:00";
    const fAllDay = editing ? !!editing.all_day : (defaultCat === "scadenza");
    const fNotes = editing ? (editing.notes || "") : "";
    return `
      <div class="card" style="border-color:var(--accent);">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <span class="label" style="color:var(--accent-text);">${editing ? "Modifica evento" : "Nuovo evento / scadenza"}</span>
          <button class="btn sm ghost" id="calCloseFormBtn">Chiudi</button>
        </div>
        <div class="grid-2" style="gap:8px;">
          <div>
            <label class="muted" style="font-size:11px;">Titolo *</label>
            <input id="calTitle" class="input" placeholder="Es. Consegna progetto, Visita, Palestra..." value="${esc(fTitle)}" />
          </div>
          <div>
            <label class="muted" style="font-size:11px;">Data</label>
            <input id="calDate" type="date" class="input" value="${esc(fDate)}" />
          </div>
          <div>
            <label class="muted" style="font-size:11px;">Categoria</label>
            <select id="calCat" class="input">
              ${["progetto", "palestra", "cucina", "scadenza", "personale", "altro"]
                .map((c) => `<option value="${c}" ${c === fCat ? "selected" : ""}>${c}</option>`)
                .join("")}
            </select>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            <div>
              <label class="muted" style="font-size:11px;">Inizio</label>
              <input id="calStart" type="time" class="input" value="${esc(fStart)}" />
            </div>
            <div>
              <label class="muted" style="font-size:11px;">Fine</label>
              <input id="calEnd" type="time" class="input" value="${esc(fEnd)}" />
            </div>
          </div>
        </div>
        <div style="display:flex;gap:10px;align-items:center;margin-top:8px;flex-wrap:wrap;">
          <label style="font-size:12px;display:flex;align-items:center;gap:6px;cursor:pointer;">
            <input type="checkbox" id="calAllDay" ${fAllDay ? "checked" : ""} /> Tutto il giorno / Scadenza
          </label>
          <input id="calNotes" class="input" style="flex:1;min-width:180px;" placeholder="Note opzionali..." value="${esc(fNotes)}" />
          <button class="btn primary sm" id="calSaveBtn">${editing ? "Salva modifiche" : "Salva evento"}</button>
        </div>
      </div>`;
  }

  function renderEventRow(ev) {
    const done = ev.status === "done";
    const isExt = !!ev.readonly;
    const timeTxt = ev.all_day ? "Tutto il giorno" : (ev.start_time ? `${ev.start_time}${ev.end_time ? "–" + ev.end_time : ""} (${ev.duration_min}m)` : `${ev.duration_min}m`);
    const catAccent = ev.category === "scadenza" ? "border-color:var(--accent);color:var(--accent-text);" : "";
    return `
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;padding:10px 0;border-bottom:1px solid var(--line);opacity:${done ? "0.55" : "1"};">
        <div style="display:flex;gap:10px;align-items:flex-start;flex:1;">
          ${isExt
            ? `<span class="badge" style="margin-top:2px;">${esc(ev.source_plugin === "cucina_dispensa" ? "CUCINA" : "SPESE")}</span>`
            : `<input type="checkbox" data-toggle-done="${ev.id}" ${done ? "checked" : ""} style="margin-top:4px;accent-color:var(--accent);width:16px;height:16px;cursor:pointer;" />`
          }
          <div style="flex:1;">
            <div style="font-weight:600;${done ? "text-decoration:line-through;" : ""}">${esc(ev.title)}</div>
            <div class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;margin-top:2px;">
              ${esc(timeTxt)} · <span class="badge" style="font-size:10px;${catAccent}">${esc(ev.category)}</span>
              ${ev.notes ? ` · ${esc(ev.notes)}` : ""}
            </div>
          </div>
        </div>
        ${isExt
          ? (ev.source_plugin === "cucina_dispensa"
              ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">
                   <button class="btn sm ghost" data-hide-ext="${esc(ev.external_ref)}" data-hide-src="cucina_dispensa" title="Nascondi solo dal calendario">Nascondi</button>
                   <button class="btn sm ghost" style="color:var(--danger);" data-del-cuc="${esc(ev.cucina_event_id || String(ev.id).replace(/^cucina_/, ''))}" title="Elimina da Cucina e Calendario">Elimina</button>
                   <a class="btn sm ghost" style="text-decoration:none;" href="#/app/cucina_dispensa">Apri in Cucina →</a>
                 </div>`
              : `<button class="btn sm ghost" data-hide-ext="${esc(ev.external_ref)}" data-hide-src="${esc(ev.source_plugin || '')}" title="Nascondi dal calendario">Nascondi</button>`)
          : `<div style="display:flex;gap:4px;"><button class="btn sm ghost" data-edit-ev="${ev.id}" title="Modifica">✎</button><button class="btn sm ghost" data-del-ev="${ev.id}" title="Elimina">×</button></div>`}
      </div>`;
  }

  function renderKpiBar() {
    return `
      <div class="grid-3" style="gap:8px;margin-bottom:12px;">
        <div class="card" style="padding:10px 12px;margin:0;">
          <div class="muted" style="font-size:11px;">ORE LIBERE OGGI</div>
          <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;">${st.freeHours} h</div>
        </div>
        <div class="card" style="padding:10px 12px;margin:0;">
          <div class="muted" style="font-size:11px;">ENERGIA MENU</div>
          <div style="font-size:20px;font-weight:700;text-transform:uppercase;color:var(--accent-text);">${esc(st.suggestedEnergy)}</div>
        </div>
        <div class="card" style="padding:10px 12px;margin:0;display:flex;flex-direction:column;justify-content:center;">
          <label style="font-size:12px;display:flex;align-items:center;gap:6px;cursor:pointer;">
            <input type="checkbox" id="calIncExt" ${st.includeExternal ? "checked" : ""} style="accent-color:var(--accent);" />
            Includi Cucina & Spese
          </label>
        </div>
      </div>`;
  }

  function renderWeek() {
    const days = Array.from({ length: 7 }, (_, i) => addDays(st.weekStart, i));
    const rangeLabel = `${toIso(days[0])} → ${toIso(days[6])}`;
    const byDate = {};
    for (const e of st.events) {
      (byDate[e.event_date] = byDate[e.event_date] || []).push(e);
    }
    return `
      ${renderKpiBar()}
      ${renderCreateForm("personale", st.selectedDay)}
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;">
          <button class="btn sm" id="calPrevWeek">←</button>
          <div style="text-align:center;">
            <div style="font-weight:700;font-variant-numeric:tabular-nums;">${esc(rangeLabel)}</div>
          </div>
          <div style="display:flex;gap:6px;">
            <button class="btn sm ghost" id="calTodayWeek">Oggi</button>
            <button class="btn sm" id="calNextWeek">→</button>
          </div>
        </div>
        ${days.map((d, idx) => {
          const iso = toIso(d);
          const list = byDate[iso] || [];
          const isToday = iso === todayIso;
          return `
            <div style="margin-bottom:12px;border-left:2px solid ${isToday ? "var(--accent)" : "var(--line)"};padding-left:10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                <span style="font-weight:700;font-size:13px;font-variant-numeric:tabular-nums;${isToday ? "color:var(--accent-text);" : ""}">
                  ${DAY_NAMES[idx]} ${iso.slice(8, 10)}/${iso.slice(5, 7)} ${isToday ? "· OGGI" : ""}
                </span>
                <button class="btn sm ghost" data-quick-add="${iso}">+ Aggiungi</button>
              </div>
              ${list.length ? list.map(renderEventRow).join("") : `<div class="muted" style="font-size:12px;padding:4px 0;">Libero</div>`}
            </div>`;
        }).join("")}
      </div>`;
  }

  function renderMonth() {
    const first = new Date(st.monthYear, st.monthIdx, 1);
    const startPad = (first.getDay() + 6) % 7;
    const daysInMonth = new Date(st.monthYear, st.monthIdx + 1, 0).getDate();
    const byDate = {};
    for (const e of st.events) {
      (byDate[e.event_date] = byDate[e.event_date] || []).push(e);
    }
    const cells = [];
    for (let i = 0; i < startPad; i++) cells.push(`<div style="border:1px solid var(--line);min-height:54px;background:var(--bg-elevated);opacity:0.35;"></div>`);
    for (let d = 1; d <= daysInMonth; d++) {
      const iso = `${st.monthYear}-${String(st.monthIdx + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      const list = byDate[iso] || [];
      const isSel = iso === st.selectedDay;
      const isToday = iso === todayIso;
      const dots = list.slice(0, 4).map((e) =>
        `<span style="display:inline-block;width:6px;height:6px;background:${e.category === "scadenza" ? "var(--accent)" : "var(--text-muted)"};margin-right:2px;"></span>`
      ).join("");
      cells.push(`
        <button data-sel-day="${iso}" style="text-align:left;padding:6px;min-height:54px;border:1px solid ${isSel ? "var(--accent)" : "var(--line)"};background:${isSel ? "var(--accent-soft)" : "var(--surface)"};color:var(--text);cursor:pointer;display:flex;flex-direction:column;justify-content:space-between;">
          <span style="font-size:12px;font-weight:${isToday ? "800" : "500"};font-variant-numeric:tabular-nums;${isToday ? "color:var(--accent-text);" : ""}">${d}</span>
          <div>${dots}</div>
        </button>`);
    }
    const selList = byDate[st.selectedDay] || [];
    return `
      ${renderCreateForm("personale", st.selectedDay)}
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <button class="btn sm" id="calPrevMonth">←</button>
          <strong style="font-size:15px;letter-spacing:0.04em;text-transform:uppercase;">${MONTH_NAMES[st.monthIdx]} ${st.monthYear}</strong>
          <button class="btn sm" id="calNextMonth">→</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(7,1fr);gap:2px;margin-bottom:4px;">
          ${DAY_NAMES.map((dn) => `<div class="muted" style="text-align:center;font-size:11px;padding:4px 0;">${dn}</div>`).join("")}
        </div>
        <div style="display:grid;grid-template-columns:repeat(7,1fr);gap:2px;">
          ${cells.join("")}
        </div>
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <span class="label" style="font-variant-numeric:tabular-nums;">Giorno selezionato: ${esc(st.selectedDay)}</span>
          <button class="btn sm" data-quick-add="${esc(st.selectedDay)}">+ Nuovo</button>
        </div>
        ${selList.length ? selList.map(renderEventRow).join("") : `<div class="muted">Nessun evento in questa data.</div>`}
      </div>`;
  }

  function renderDeadlines() {
    return `
      ${renderCreateForm("scadenza", todayIso)}
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <span class="label">Prossime scadenze (sincronizzate con Widget & Oggi)</span>
          <button class="btn sm primary" id="calNewDlBtn">+ Scadenza</button>
        </div>
        ${st.deadlines.length ? st.deadlines.map((d) => {
          const diff = daysDiff(d.event_date);
          const lbl = diff === 0 ? "OGGI" : diff === 1 ? "DOMANI" : `tra ${diff} gg`;
          return `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid var(--line);">
              <div>
                <div style="font-weight:600;">${esc(d.title)}</div>
                <div class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;">
                  ${esc(d.event_date)} · ${esc(d.category)} ${d.readonly ? `· [${esc(d.source_plugin)}]` : ""}
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:6px;">
                <span class="badge" style="border-color:var(--accent);color:var(--accent-text);font-variant-numeric:tabular-nums;">${lbl}</span>
                ${d.readonly ? "" : `<button class="btn sm ghost" data-edit-ev="${d.id}" title="Modifica">✎</button>`}
                ${d.readonly ? "" : `<button class="btn sm ghost" data-toggle-done="${d.id}" title="Segna fatta">✓</button>`}
                ${d.readonly ? "" : `<button class="btn sm ghost" data-del-ev="${d.id}" title="Elimina">×</button>`}
              </div>
            </div>`;
        }).join("") : `<div class="muted">Nessuna scadenza attiva.</div>`}
      </div>`;
  }

  function renderView() {
    if (st.tab === "settimana") container.innerHTML = renderWeek();
    else if (st.tab === "mese") container.innerHTML = renderMonth();
    else container.innerHTML = renderDeadlines();

    const incExt = container.querySelector("#calIncExt");
    if (incExt) incExt.addEventListener("change", async (e) => { st.includeExternal = e.target.checked; await fetchData(); renderView(); });

    const prevW = container.querySelector("#calPrevWeek");
    if (prevW) prevW.addEventListener("click", async () => { st.weekStart = addDays(st.weekStart, -7); await fetchData(); renderView(); });
    const nextW = container.querySelector("#calNextWeek");
    if (nextW) nextW.addEventListener("click", async () => { st.weekStart = addDays(st.weekStart, 7); await fetchData(); renderView(); });
    const todayW = container.querySelector("#calTodayWeek");
    if (todayW) todayW.addEventListener("click", async () => { st.weekStart = mondayOf(new Date()); await fetchData(); renderView(); });

    const prevM = container.querySelector("#calPrevMonth");
    if (prevM) prevM.addEventListener("click", async () => {
      st.monthIdx -= 1;
      if (st.monthIdx < 0) { st.monthIdx = 11; st.monthYear -= 1; }
      await fetchData(); renderView();
    });
    const nextM = container.querySelector("#calNextMonth");
    if (nextM) nextM.addEventListener("click", async () => {
      st.monthIdx += 1;
      if (st.monthIdx > 11) { st.monthIdx = 0; st.monthYear += 1; }
      await fetchData(); renderView();
    });

    container.querySelectorAll("[data-sel-day]").forEach((b) => {
      b.addEventListener("click", () => { st.selectedDay = b.dataset.selDay; renderView(); });
    });
    container.querySelectorAll("[data-quick-add]").forEach((b) => {
      b.addEventListener("click", () => { st.selectedDay = b.dataset.quickAdd; st.showForm = true; renderView(); });
    });
    const newDl = container.querySelector("#calNewDlBtn");
    if (newDl) newDl.addEventListener("click", () => { st.showForm = true; renderView(); });
    const closeF = container.querySelector("#calCloseFormBtn");
    if (closeF) closeF.addEventListener("click", () => { st.showForm = false; st.editId = null; renderView(); });

    container.querySelectorAll("[data-edit-ev]").forEach((b) => {
      b.addEventListener("click", () => {
        st.editId = Number(b.dataset.editEv);
        st.showForm = true;
        renderView();
        window.scrollTo(0, 0);
      });
    });

    const saveBtn = container.querySelector("#calSaveBtn");
    if (saveBtn) {
      saveBtn.addEventListener("click", async () => {
        const title = (container.querySelector("#calTitle").value || "").trim();
        if (!title) { host.toast("Inserisci un titolo"); return; }
        const payload = {
          title,
          event_date: container.querySelector("#calDate").value || todayIso,
          category: container.querySelector("#calCat").value,
          start_time: container.querySelector("#calStart").value,
          end_time: container.querySelector("#calEnd").value,
          all_day: container.querySelector("#calAllDay").checked,
          notes: container.querySelector("#calNotes").value,
        };
        if (st.editId) {
          await host.api(`/api/p/calendario_agenda/events/${st.editId}`, { method: "PATCH", body: JSON.stringify(payload) });
          host.toast("Evento aggiornato");
        } else {
          await host.api("/api/p/calendario_agenda/events", { method: "POST", body: JSON.stringify(payload) });
          host.toast("Evento salvato");
        }
        st.showForm = false;
        st.editId = null;
        await fetchData();
        renderView();
      });
    }

    container.querySelectorAll("[data-toggle-done]").forEach((el) => {
      el.addEventListener("click", async () => {
        const id = Number(el.dataset.toggleDone);
        const isCheckbox = el.tagName === "INPUT";
        const nextStatus = isCheckbox ? (el.checked ? "done" : "planned") : "done";
        await host.api(`/api/p/calendario_agenda/events/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: nextStatus }),
        });
        host.toast(nextStatus === "done" ? "Segnato come fatto" : "Riaperto");
        await fetchData();
        renderView();
      });
    });

    container.querySelectorAll("[data-del-ev]").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = Number(b.dataset.delEv);
        await host.api(`/api/p/calendario_agenda/events/${id}`, { method: "DELETE" });
        host.toast("Evento eliminato");
        await fetchData();
        renderView();
      });
    });
    container.querySelectorAll("[data-hide-ext]").forEach((b) => {
      b.addEventListener("click", async () => {
        await host.api("/api/p/calendario_agenda/events/external/hide", {
          method: "POST",
          body: JSON.stringify({ external_ref: b.dataset.hideExt, source: b.dataset.hideSrc || "" }),
        });
        host.toast("Evento nascosto dal calendario");
        await fetchData();
        renderView();
      });
    });
    container.querySelectorAll("[data-del-cuc]").forEach((b) => {
      b.addEventListener("click", async () => {
        if (!confirm("Eliminare definitivamente questo evento da Cucina e Calendario?")) return;
        await host.api(`/api/p/calendario_agenda/events/external/cucina/${encodeURIComponent(b.dataset.delCuc)}`, { method: "DELETE" });
        host.toast("Evento eliminato da Cucina e Calendario");
        await fetchData();
        renderView();
      });
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "settimana";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    fetchData().then(renderView);
    window.scrollTo(0, 0);
  }

  host.setHeaderAction(`<button class="btn sm primary" id="calHdrAddBtn">+ Evento</button>`);
  const hdrBtn = document.getElementById("calHdrAddBtn");
  if (hdrBtn) hdrBtn.addEventListener("click", () => { st.showForm = !st.showForm; renderView(); });

  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchData();
  renderView();
}
