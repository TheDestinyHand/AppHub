// Sub-app a schermo intero: Spese & Budget (Panoramica SVG · Movimenti · Budget)
export async function mount(container, host) {
  const TABS = [
    { id: "panoramica", label: "Panoramica" },
    { id: "movimenti", label: "Movimenti" },
    { id: "budget", label: "Budget" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "panoramica",
    month: new Date().toISOString().slice(0, 7),
    catFilter: "tutte",
    analytics: null,
    expData: null,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtEur(v) { return `€${Number(v || 0).toFixed(2)}`; }

  async function fetchAll() {
    const [an, ex] = await Promise.all([
      host.api(`/api/p/spese_budget/analytics?month=${encodeURIComponent(st.month)}`),
      host.api(`/api/p/spese_budget/expenses?month=${encodeURIComponent(st.month)}&category=${encodeURIComponent(st.catFilter)}`),
    ]);
    st.analytics = an;
    st.expData = ex;
  }

  async function syncReceipts() {
    const res = await host.api("/api/p/spese_budget/sync-receipts", { method: "POST", body: "{}" });
    host.toast(res.cucina_active ? `Sync scontrini: ${res.imported} nuovi, ${res.skipped} già presenti` : res.note, 3200);
    await fetchAll();
    renderView();
  }

  function renderCatBudgetSvg(list) {
    if (!list || !list.length) return `<div class="muted">Nessun dato.</div>`;
    const maxV = Math.max(10, ...list.map((x) => Math.max(Number(x.spent || 0), Number(x.budget || 0))));
    const rows = list.map((x, i) => {
      const y = i * 26 + 4;
      const wSp = Math.round((Number(x.spent || 0) / maxV) * 120);
      const wBd = Math.round((Number(x.budget || 0) / maxV) * 120);
      const over = x.budget > 0 && x.spent > x.budget;
      return `
        <text x="0" y="${y + 11}" fill="var(--text-muted)" font-size="10">${esc(x.category)}</text>
        ${wBd > 0 ? `<rect x="92" y="${y}" width="${wBd}" height="12" rx="1" fill="var(--bg-elevated)" stroke="var(--line-strong)" stroke-width="1"/>` : ""}
        <rect x="92" y="${y + 2}" width="${Math.max(2, wSp)}" height="8" rx="1" fill="${over ? "var(--accent)" : "var(--ok)"}"/>
        <text x="218" y="${y + 11}" fill="var(--text)" font-size="10" style="font-variant-numeric:tabular-nums;">€${x.spent.toFixed(0)}${x.budget > 0 ? `/€${x.budget.toFixed(0)}` : ""}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 284 ${list.length * 26 + 6}">${rows}</svg>`;
  }

  function renderMonthlyTrendSvg(months) {
    if (!months || !months.length) return `<div class="muted">Nessun dato.</div>`;
    const maxV = Math.max(10, ...months.map((m) => Number(m.spent || 0)));
    const bars = months.map((m, i) => {
      const x = i * 42 + 12;
      const h = Math.max(3, Math.round((Number(m.spent || 0) / maxV) * 48));
      const y = 60 - h;
      return `
        <rect x="${x}" y="${y}" width="24" height="${h}" rx="1" fill="var(--accent)"/>
        <text x="${x + 12}" y="${y - 4}" text-anchor="middle" fill="var(--text)" font-size="9" style="font-variant-numeric:tabular-nums;">€${Math.round(m.spent)}</text>
        <text x="${x + 12}" y="74" text-anchor="middle" fill="var(--text-muted)" font-size="9">${esc(m.month.slice(5))}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 264 82">${bars}</svg>`;
  }

  function renderView() {
    const an = st.analytics || { total_spent_month: 0, total_budget_month: 0, cat_comparison: [], monthly_trend_6m: [], stores: [] };
    const ex = st.expData || { categories: [], expenses: [] };

    if (st.tab === "panoramica") {
      container.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Totale ${esc(st.month)}</h3>
            <div style="font-size:24px;font-weight:700;font-variant-numeric:tabular-nums;">
              ${fmtEur(an.total_spent_month)}
              ${an.total_budget_month > 0 ? `<span style="font-size:13px;color:var(--text-muted);"> / ${fmtEur(an.total_budget_month)}</span>` : ""}
            </div>
            <div class="row" style="margin-top:10px;">
              <button id="sbSyncRcBtn" class="btn sm primary">↻ Sync scontrini Cucina</button>
              <a class="btn sm ghost" style="text-align:center;text-decoration:none;" href="/api/p/spese_budget/export.csv" target="_blank">⬇ CSV</a>
            </div>
          </div>

          <div class="panel">
            <h3>Trend ultimi 6 mesi</h3>
            ${renderMonthlyTrendSvg(an.monthly_trend_6m)}
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Speso vs Budget per categoria</h3>
            ${renderCatBudgetSvg(an.cat_comparison)}
          </div>

          <div class="panel">
            <h3>Classifica negozi</h3>
            ${an.stores.length ? an.stores.map((s) => `
              <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <div>
                  <strong>${esc(s.store_name)}</strong>
                  <span class="muted">${s.visits} visite ${s.avg_overpay_pct != null ? `· overpay medio +${s.avg_overpay_pct}%` : ""}</span>
                </div>
                <strong style="font-variant-numeric:tabular-nums;">${fmtEur(s.total_eur)}</strong>
              </div>`).join("") : `<div class="muted">Nessun negozio registrato.</div>`}
          </div>
        </div>`;

      container.querySelector("#sbSyncRcBtn").addEventListener("click", syncReceipts);
      return;
    }

    if (st.tab === "movimenti") {
      container.innerHTML = `
        <div class="panel">
          <h3>Nuova spesa manuale</h3>
          <div class="row">
            <select id="exCat" style="max-width:140px;">
              ${ex.categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}
            </select>
            <input id="exStore" type="text" placeholder="Negozio / Descrizione">
            <input id="exAmount" type="text" placeholder="€ (es. 14.50)" style="max-width:110px;">
          </div>
          <div class="row">
            <input id="exDate" type="text" value="${new Date().toISOString().slice(0, 10)}" style="max-width:130px;">
            <input id="exNotes" type="text" placeholder="Note (opzionale)">
            <button id="exAddBtn" class="btn sm primary" style="flex:0 0 96px;">+ Salva</button>
          </div>
        </div>

        <div class="panel">
          <h3>Movimenti ${esc(st.month)} (${ex.expenses.length})</h3>
          <div class="chip-tabs" style="margin-top:6px;">
            <button class="chip-tab ${st.catFilter === "tutte" ? "active" : ""}" data-excat="tutte">Tutte</button>
            ${ex.categories.map((c) => `<button class="chip-tab ${st.catFilter === c ? "active" : ""}" data-excat="${esc(c)}">${esc(c)}</button>`).join("")}
          </div>
          ${ex.expenses.length ? ex.expenses.map((e) => `
            <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <div>
                <div class="card-badges" style="margin-bottom:3px;">
                  <span class="badge">${esc(e.expense_date)}</span>
                  <span class="badge utile">${esc(e.category)}</span>
                  <span class="badge">${esc(e.source)}</span>
                </div>
                <strong>${esc(e.store_name || e.category)} — ${fmtEur(e.amount_eur)}</strong>
                ${e.notes ? `<span class="muted">${esc(e.notes)}</span>` : ""}
              </div>
              <button class="btn sm danger" data-del-ex="${e.id}">×</button>
            </div>`).join("") : `<div class="muted">Nessun movimento in questo mese.</div>`}
        </div>`;

      container.querySelector("#exAddBtn").addEventListener("click", async () => {
        const amount = Number(container.querySelector("#exAmount").value.replace(",", "."));
        if (!amount || amount <= 0) return;
        await host.api("/api/p/spese_budget/expenses", {
          method: "POST",
          body: JSON.stringify({
            category: container.querySelector("#exCat").value,
            store_name: container.querySelector("#exStore").value.trim(),
            amount_eur: amount,
            expense_date: container.querySelector("#exDate").value.trim(),
            notes: container.querySelector("#exNotes").value.trim(),
          }),
        });
        host.toast("Spesa registrata");
        await fetchAll();
        renderView();
      });
      container.querySelectorAll("[data-excat]").forEach((b) => {
        b.addEventListener("click", async () => { st.catFilter = b.dataset.excat; await fetchAll(); renderView(); });
      });
      container.querySelectorAll("[data-del-ex]").forEach((b) => {
        b.addEventListener("click", async () => {
          await host.api(`/api/p/spese_budget/expenses/${b.dataset.delEx}`, { method: "DELETE" });
          await fetchAll();
          renderView();
        });
      });
      return;
    }

    // Tab "budget"
    container.innerHTML = `
      <div class="panel">
        <h3>Budget mensile (${esc(st.month)})</h3>
        ${an.cat_comparison.map((c) => `
          <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <div>
              <strong>${esc(c.category)}</strong>
              <span class="muted">Speso: ${fmtEur(c.spent)}</span>
            </div>
            <div style="display:flex;gap:6px;align-items:center;">
              <input type="text" data-bud-inp="${esc(c.category)}" value="${c.budget || ""}" placeholder="€ limite" style="width:92px;padding:6px 8px;">
              <button class="btn sm primary" data-bud-save="${esc(c.category)}">Salva</button>
            </div>
          </div>`).join("")}
      </div>`;

    container.querySelectorAll("[data-bud-save]").forEach((b) => {
      b.addEventListener("click", async () => {
        const cat = b.dataset.budSave;
        const inp = container.querySelector(`[data-bud-inp="${cat}"]`);
        const val = Number((inp.value || "0").replace(",", ".")) || 0;
        await host.api("/api/p/spese_budget/budgets", {
          method: "POST",
          body: JSON.stringify({ month_id: st.month, category: cat, limit_eur: val }),
        });
        host.toast(`Budget ${cat}: €${val}`);
        await fetchAll();
        renderView();
      });
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "panoramica";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    renderView();
    window.scrollTo(0, 0);
  }

  host.setHeaderAction(
    `<div style="display:flex;gap:6px;align-items:center;"><a class="btn sm ghost" style="text-decoration:none;" href="/apps/spese/">Studio ↗</a><button id="sbHdrSync" class="btn sm primary">↻ Sync</button></div>`
  );
  const sbSync = document.getElementById("sbHdrSync");
  if (sbSync) sbSync.addEventListener("click", syncReceipts);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchAll();
  renderView();
}
