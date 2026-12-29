// Sub-app a schermo intero: Manutenzione Casa & Auto (Scadenze · Asset · Storico & Grafici · Template)
export async function mount(container, host) {
  const TABS = [
    { id: "scadenze", label: "Scadenze" },
    { id: "asset", label: "Asset" },
    { id: "storico", label: "Storico & Grafici" },
    { id: "template", label: "Template" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "scadenze",
    assets: [],
    tasks: [],
    templates: [],
    logs: [],
    analytics: null,
    showNewAsset: false,
    showNewTask: false,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function loadCore() {
    const [as, tk, tp] = await Promise.all([
      host.api("/api/p/manutenzione_casa_auto/assets"),
      host.api("/api/p/manutenzione_casa_auto/tasks"),
      host.api("/api/p/manutenzione_casa_auto/templates"),
    ]);
    st.assets = as.assets || [];
    st.tasks = tk.tasks || [];
    st.templates = tp.templates || [];
  }

  async function loadAnalytics() {
    const [lg, an] = await Promise.all([
      host.api("/api/p/manutenzione_casa_auto/logs"),
      host.api("/api/p/manutenzione_casa_auto/analytics"),
    ]);
    st.logs = lg.logs || [];
    st.analytics = an;
  }

  function renderTaskRow(t) {
    const badgeColor = t.urgency === "overdue" ? "border-color:var(--accent);color:var(--accent-text);" : (t.urgency === "soon" ? "border-color:var(--warn);color:var(--warn);" : "");
    const dueTxt = t.days_left !== null ? (t.days_left < 0 ? `scaduta ${Math.abs(t.days_left)}g fa` : `tra ${t.days_left} gg`) : "senza data";
    const kmTxt = t.km_left !== null ? ` · ${t.km_left < 0 ? `${Math.abs(t.km_left)} km oltre` : `${t.km_left} km`}` : "";
    return `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 0;border-bottom:1px solid var(--line);flex-wrap:wrap;">
        <div style="flex:1;min-width:200px;">
          <div style="font-weight:700;">${esc(t.title)} <span class="muted" style="font-weight:400;">— ${esc(t.asset_name)}</span></div>
          <div class="muted" style="font-size:11.5px;margin-top:2px;font-variant-numeric:tabular-nums;">
            <span class="badge" style="font-size:10px;${badgeColor}">${esc(dueTxt)}${esc(kmTxt)}</span>
            ${t.estimated_cost_eur ? ` · stima €${Number(t.estimated_cost_eur).toFixed(0)}` : ""}
            · ${esc(t.category)}
          </div>
        </div>
        <div style="display:flex;gap:6px;">
          <button class="btn sm primary" data-comp-task="${t.id}" data-comp-cost="${t.estimated_cost_eur || 0}" data-comp-km="${t.asset_odometer_km ?? ""}">✓ Fatto</button>
          <button class="btn sm ghost" data-del-task="${t.id}" title="Elimina">×</button>
        </div>
      </div>`;
  }

  function renderScadenze() {
    const overdue = st.tasks.filter((t) => t.urgency === "overdue");
    const soon = st.tasks.filter((t) => t.urgency === "soon");
    const upcoming = st.tasks.filter((t) => t.urgency === "upcoming");
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="label" style="margin:0;">Scadenze attive (${st.tasks.length})</span>
          <button class="btn sm primary" id="mcToggleTask">${st.showNewTask ? "Chiudi" : "+ Scadenza"}</button>
        </div>
        ${st.showNewTask ? `
          <div style="padding:10px;border:1px solid var(--accent);margin-top:10px;">
            <div class="grid-2" style="gap:6px;">
              <select id="mcTkAsset" class="input">${st.assets.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("") || `<option value="">Crea prima un asset!</option>`}</select>
              <input id="mcTkTitle" type="text" class="input" placeholder="Titolo (es. Bollo, Tagliando…)" />
              <input id="mcTkDue" type="date" class="input" />
              <input id="mcTkDays" type="number" class="input" placeholder="Intervallo giorni (es. 365)" />
              <input id="mcTkKm" type="number" class="input" placeholder="Intervallo km (opzionale)" />
              <input id="mcTkCost" type="number" step="1" class="input" placeholder="Costo stimato €" />
            </div>
            <button class="btn sm primary" id="mcSaveTaskBtn" style="margin-top:8px;">Salva scadenza</button>
          </div>` : ""}
      </div>

      ${overdue.length ? `<div class="card" style="border-color:var(--accent);"><span class="label" style="color:var(--accent-text);">Scadute (${overdue.length})</span>${overdue.map(renderTaskRow).join("")}</div>` : ""}
      ${soon.length ? `<div class="card"><span class="label">Entro 30 gg / 1000 km (${soon.length})</span>${soon.map(renderTaskRow).join("")}</div>` : ""}
      <div class="card"><span class="label">Prossime (${upcoming.length})</span>${upcoming.length ? upcoming.map(renderTaskRow).join("") : `<div class="muted" style="margin-top:6px;">Nessuna scadenza attiva. Crea un asset e attiva i template rapidi nella tab <strong>Template</strong>.</div>`}</div>`;
  }

  function renderAsset() {
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="label" style="margin:0;">I tuoi Asset (${st.assets.length})</span>
          <button class="btn sm primary" id="mcToggleAsset">${st.showNewAsset ? "Chiudi" : "+ Nuovo Asset"}</button>
        </div>
        ${st.showNewAsset ? `
          <div style="padding:10px;border:1px solid var(--accent);margin-top:10px;">
            <div class="grid-2" style="gap:6px;">
              <input id="mcAsName" type="text" class="input" placeholder="Nome (es. Auto principale, PC fisso…)" />
              <select id="mcAsType" class="input">
                ${["auto", "moto", "casa", "pc", "elettrodomestico", "altro"].map((t) => `<option value="${t}">${t}</option>`).join("")}
              </select>
              <input id="mcAsKm" type="number" class="input" placeholder="Km attuali (se veicolo)" />
              <input id="mcAsWar" type="date" class="input" title="Garanzia fino al" />
            </div>
            <button class="btn sm primary" id="mcSaveAssetBtn" style="margin-top:8px;">Salva asset</button>
          </div>` : ""}
      </div>

      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px;">
        ${st.assets.map((a) => `
          <div class="card" style="margin:0;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong>${esc(a.name)}</strong>
              <div style="display:flex;gap:4px;align-items:center;">
                <span class="badge" style="font-size:10px;">${esc(a.asset_type)}</span>
                <button class="btn sm ghost" data-del-asset="${a.id}">×</button>
              </div>
            </div>
            ${a.warranty_until ? `<div class="muted" style="font-size:12px;margin-top:4px;font-variant-numeric:tabular-nums;">Garanzia fino al: <strong>${esc(a.warranty_until)}</strong></div>` : ""}
            ${["auto", "moto"].includes(a.asset_type) ? `
              <div style="display:flex;gap:6px;margin-top:8px;align-items:center;">
                <input type="number" class="input" data-odo-inp="${a.id}" value="${a.odometer_km ?? ""}" placeholder="Km" style="width:110px;" />
                <button class="btn sm" data-odo-save="${a.id}">Aggiorna km</button>
              </div>` : ""}
          </div>`).join("") || `<div class="card muted">Nessun asset creato. Aggiungi Auto, Casa o PC per iniziare.</div>`}
      </div>`;
  }

  function renderBars(rows, lk, vk, pre = "€") {
    if (!rows || !rows.length) return `<div class="muted" style="font-size:12px;">Nessun dato ancora.</div>`;
    const maxV = Math.max(1, ...rows.map((r) => Number(r[vk] || 0)));
    return rows.map((r) => `
      <div style="margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
        <div style="display:flex;justify-content:space-between;"><span>${esc(r[lk])}</span><strong>${pre}${Number(r[vk] || 0).toFixed(0)}</strong></div>
        <div style="height:6px;background:var(--bg-elevated);margin-top:2px;">
          <div style="height:100%;width:${Math.round((Number(r[vk] || 0) / maxV) * 100)}%;background:var(--accent);"></div>
        </div>
      </div>`).join("");
  }

  function renderStorico() {
    const a = st.analytics;
    if (!a) return `<div class="card muted">Caricamento dati…</div>`;
    return `
      <div class="grid-3" style="gap:8px;margin-bottom:10px;font-variant-numeric:tabular-nums;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">SPESO QUEST'ANNO</div>
          <div style="font-size:22px;font-weight:800;color:var(--accent-text);">€${a.spent_year_eur.toFixed(2)}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">PROIEZIONE 90 GG</div>
          <div style="font-size:22px;font-weight:700;">€${a.projected_90d_eur.toFixed(2)}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">COMPLETATI / SCADUTI</div>
          <div style="font-size:20px;font-weight:700;">${a.completed_count} / ${a.overdue_count}</div>
        </div>
      </div>

      <div class="grid-2" style="gap:10px;margin-bottom:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Costi per Asset</span>
          ${renderBars(a.by_asset, "asset", "cost_eur")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Stimato vs Effettivo</span>
          <div style="font-size:13px;font-variant-numeric:tabular-nums;margin-top:8px;">
            <div>Stimato: <strong>€${a.estimated_vs_actual.estimated_eur.toFixed(2)}</strong></div>
            <div>Effettivo: <strong style="color:var(--accent-text);">€${a.estimated_vs_actual.actual_eur.toFixed(2)}</strong></div>
          </div>
        </div>
      </div>

      <div class="card">
        <span class="label">Ultimi interventi (${st.logs.length})</span>
        ${st.logs.map((l) => `
          <div style="display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid var(--line);font-size:12.5px;font-variant-numeric:tabular-nums;">
            <span><strong>${esc(l.task_title || "Intervento")}</strong> — ${esc(l.asset_name || "")} ${l.vendor_name ? `(${esc(l.vendor_name)})` : ""}</span>
            <span>€${Number(l.actual_cost_eur || 0).toFixed(2)} · <span class="muted">${esc(l.done_date)}</span></span>
          </div>`).join("") || `<div class="muted">Nessun intervento registrato.</div>`}
      </div>`;
  }

  function renderTemplate() {
    return `
      <div class="card">
        <span class="label">Attiva scadenze standard con 1 tap</span>
        <p class="muted" style="font-size:12px;margin:4px 0 8px;">Nessuna scadenza viene pre-attivata da sola. Scegli un asset qui sotto e clicca <strong>+ Attiva</strong>.</p>
        <select id="mcTplAsset" class="input" style="max-width:300px;margin-bottom:10px;">
          ${st.assets.map((a) => `<option value="${a.id}">${esc(a.name)} (${esc(a.asset_type)})</option>`).join("") || `<option value="">Crea prima un asset nella tab Asset!</option>`}
        </select>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px;">
          ${st.templates.map((t) => `
            <div style="padding:10px;border:var(--border);background:var(--bg-elevated);display:flex;flex-direction:column;justify-content:space-between;gap:6px;">
              <div>
                <strong>${esc(t.title)}</strong>
                <div class="muted" style="font-size:11.5px;font-variant-numeric:tabular-nums;">
                  ${esc(t.asset_type)} · ogni ${t.interval_days} gg ${t.interval_km ? `/ ${t.interval_km} km` : ""} · stima €${t.estimated_cost_eur}
                </div>
                <div class="muted" style="font-size:11px;margin-top:2px;">${esc(t.notes)}</div>
              </div>
              <button class="btn sm primary" data-act-tpl="${esc(t.id)}">+ Attiva</button>
            </div>`).join("")}
        </div>
      </div>`;
  }

  function render() {
    if (st.tab === "scadenze") container.innerHTML = renderScadenze();
    else if (st.tab === "asset") container.innerHTML = renderAsset();
    else if (st.tab === "storico") container.innerHTML = renderStorico();
    else container.innerHTML = renderTemplate();
    bind();
  }

  function bind() {
    const tTk = container.querySelector("#mcToggleTask");
    if (tTk) tTk.addEventListener("click", () => { st.showNewTask = !st.showNewTask; render(); });
    const svTk = container.querySelector("#mcSaveTaskBtn");
    if (svTk) svTk.addEventListener("click", async () => {
      const aid = Number(container.querySelector("#mcTkAsset").value || 0);
      const title = (container.querySelector("#mcTkTitle").value || "").trim();
      if (!aid || !title) { host.toast("Asset e titolo obbligatori"); return; }
      await host.api("/api/p/manutenzione_casa_auto/tasks", {
        method: "POST",
        body: JSON.stringify({
          asset_id: aid,
          title,
          next_due_date: container.querySelector("#mcTkDue").value || null,
          interval_days: container.querySelector("#mcTkDays").value || null,
          interval_km: container.querySelector("#mcTkKm").value || null,
          estimated_cost_eur: container.querySelector("#mcTkCost").value || null,
        }),
      });
      st.showNewTask = false;
      host.toast("Scadenza creata");
      await loadCore();
      render();
    });

    container.querySelectorAll("[data-comp-task]").forEach((b) => b.addEventListener("click", async () => {
      const tid = Number(b.dataset.compTask);
      const costStr = prompt("Costo effettivo (€):", b.dataset.compCost || "0");
      if (costStr === null) return;
      const kmStr = b.dataset.compKm ? prompt("Chilometri attuali (opzionale):", b.dataset.compKm) : "";
      const res = await host.api(`/api/p/manutenzione_casa_auto/tasks/${tid}/complete`, {
        method: "POST",
        body: JSON.stringify({ actual_cost_eur: Number(costStr || 0), odometer_km: kmStr ? Number(kmStr) : null, send_to_budget: Number(costStr || 0) > 0 }),
      });
      host.toast(`Completata! Prossima: ${res.task.next_due_date || "—"}`);
      await loadCore();
      render();
    }));

    container.querySelectorAll("[data-del-task]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/manutenzione_casa_auto/tasks/${Number(b.dataset.delTask)}`, { method: "DELETE" });
      await loadCore();
      render();
    }));

    const tAs = container.querySelector("#mcToggleAsset");
    if (tAs) tAs.addEventListener("click", () => { st.showNewAsset = !st.showNewAsset; render(); });
    const svAs = container.querySelector("#mcSaveAssetBtn");
    if (svAs) svAs.addEventListener("click", async () => {
      const name = (container.querySelector("#mcAsName").value || "").trim();
      if (!name) { host.toast("Nome asset obbligatorio"); return; }
      await host.api("/api/p/manutenzione_casa_auto/assets", {
        method: "POST",
        body: JSON.stringify({
          name,
          asset_type: container.querySelector("#mcAsType").value,
          odometer_km: container.querySelector("#mcAsKm").value || null,
          warranty_until: container.querySelector("#mcAsWar").value || null,
        }),
      });
      st.showNewAsset = false;
      host.toast("Asset aggiunto");
      await loadCore();
      render();
    });
    container.querySelectorAll("[data-odo-save]").forEach((b) => b.addEventListener("click", async () => {
      const aid = Number(b.dataset.odoSave);
      const km = Number(container.querySelector(`[data-odo-inp="${aid}"]`).value || 0);
      await host.api(`/api/p/manutenzione_casa_auto/assets/${aid}/odometer`, { method: "POST", body: JSON.stringify({ odometer_km: km }) });
      host.toast("Km aggiornati");
      await loadCore();
      render();
    }));
    container.querySelectorAll("[data-del-asset]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Eliminare questo asset e le sue scadenze?")) return;
      await host.api(`/api/p/manutenzione_casa_auto/assets/${Number(b.dataset.delAsset)}`, { method: "DELETE" });
      await loadCore();
      render();
    }));

    container.querySelectorAll("[data-act-tpl]").forEach((b) => b.addEventListener("click", async () => {
      const aid = Number((container.querySelector("#mcTplAsset") || {}).value || 0);
      if (!aid) { host.toast("Crea prima un asset nella tab Asset"); return; }
      const tpl = st.templates.find((x) => x.id === b.dataset.actTpl);
      if (!tpl) return;
      await host.api("/api/p/manutenzione_casa_auto/tasks", {
        method: "POST",
        body: JSON.stringify({
          asset_id: aid,
          title: tpl.title,
          category: tpl.category,
          interval_days: tpl.interval_days,
          interval_km: tpl.interval_km,
          estimated_cost_eur: tpl.estimated_cost_eur,
          reminder_days_before: tpl.reminder_days_before,
          priority: tpl.priority,
          notes: tpl.notes,
        }),
      });
      host.toast(`Attivata: ${tpl.title}`);
      await loadCore();
      setTab("scadenze", false);
    }));
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "scadenze";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    (async () => {
      if (st.tab === "storico") await loadAnalytics();
      render();
      window.scrollTo(0, 0);
    })();
  }

  host.setHeaderAction(`<a class="btn sm ghost" style="text-decoration:none;" href="/api/p/manutenzione_casa_auto/export.csv" target="_blank">⬇ CSV</a>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await loadCore();
  if (st.tab === "storico") await loadAnalytics();
  render();
}
