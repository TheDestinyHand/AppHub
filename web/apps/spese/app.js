(() => {
  const $ = (id) => document.getElementById(id);
  const st = {
    tab: "dashboard",
    month: new Date().toISOString().slice(0, 7),
    cmpMonth: "",
    catFilter: "tutte",
    srcFilter: "tutte",
    search: "",
    analytics: null,
    forecast: null,
    expData: null,
    recurring: null,
    compare: null,
    priceCmp: null,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtEur(v) { return `€${Number(v || 0).toFixed(2)}`; }

  function shiftMonth(ym, delta) {
    let [y, m] = ym.split("-").map(Number);
    m += delta;
    while (m <= 0) { m += 12; y -= 1; }
    while (m > 12) { m -= 12; y += 1; }
    return `${y}-${String(m).padStart(2, "0")}`;
  }
  st.cmpMonth = shiftMonth(st.month, -1);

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

  async function loadAll() {
    $("curMonthLbl").textContent = st.month;
    const [an, fc, ex, rc, cmp, pc, extra] = await Promise.all([
      api(`/api/p/spese_budget/analytics?month=${encodeURIComponent(st.month)}`),
      api(`/api/p/spese_budget/forecast?month=${encodeURIComponent(st.month)}`),
      api(`/api/p/spese_budget/expenses?month=${encodeURIComponent(st.month)}`),
      api("/api/p/spese_budget/recurring"),
      api(`/api/p/spese_budget/monthly-compare?m1=${encodeURIComponent(st.month)}&m2=${encodeURIComponent(st.cmpMonth)}`),
      api("/api/p/spese_budget/price-comparison"),
      api(`/api/p/spese_budget/analytics/extra?month=${encodeURIComponent(st.month)}`).catch(() => null),
    ]);
    st.analytics = an;
    st.forecast = fc;
    st.expData = ex;
    st.recurring = rc;
    st.compare = cmp;
    st.priceCmp = pc;
    st.extra = extra;
  }

  function renderWaterfallSvg(wf) {
    if (!wf) return `<div class="muted">Dati waterfall non disponibili.</div>`;
    const steps = [
      { lbl: "Budget", val: wf.budget_initial, color: "var(--text-muted)" },
      { lbl: "Fisse", val: -wf.fixed, color: "var(--warn)" },
      { lbl: "Casa", val: -wf.home_food, color: "var(--warn)" },
      { lbl: "Extra", val: -wf.variable, color: "var(--warn)" },
      { lbl: "Residuo", val: wf.residual, color: wf.over_budget ? "#D52B1E" : "var(--ok)" },
    ];
    const maxV = Math.max(10, wf.budget_initial || 0, Math.abs(wf.residual || 0), wf.fixed + wf.home_food + wf.variable);
    const bars = steps.map((s, i) => {
      const x = 10 + i * 54;
      const h = Math.max(3, Math.round((Math.abs(s.val) / maxV) * 52));
      const y = 66 - h;
      return `
        <rect x="${x}" y="${y}" width="38" height="${h}" fill="${s.color}"><title>${s.lbl}: €${Number(s.val).toFixed(2)}</title></rect>
        <text x="${x + 19}" y="${y - 3}" text-anchor="middle" fill="var(--text)" font-size="7.5" style="font-variant-numeric:tabular-nums;">${s.val < 0 ? "-" : ""}€${Math.abs(s.val).toFixed(0)}</text>
        <text x="${x + 19}" y="79" text-anchor="middle" fill="var(--text-muted)" font-size="8">${s.lbl}</text>`;
    }).join("");
    return `<svg viewBox="0 0 286 88" style="width:100%;height:auto;display:block;"><line x1="8" y1="66" x2="278" y2="66" stroke="var(--line-strong)" stroke-width="1"/>${bars}</svg>`;
  }

  function renderFixedVarHtml(fv) {
    if (!fv) return `<div class="muted">Dati fissi vs variabili non disponibili.</div>`;
    const dF = fv.delta_fixed_eur >= 0 ? `+€${fv.delta_fixed_eur.toFixed(0)}` : `-€${Math.abs(fv.delta_fixed_eur).toFixed(0)}`;
    const dV = fv.delta_variable_eur >= 0 ? `+€${fv.delta_variable_eur.toFixed(0)}` : `-€${Math.abs(fv.delta_variable_eur).toFixed(0)}`;
    return `
      <div style="font-size:12px;font-variant-numeric:tabular-nums;margin-top:6px;">
        <div style="display:flex;justify-content:space-between;margin-bottom:3px;">
          <span>Fissi / Ricorrenti (${fv.fixed_pct}%)</span>
          <strong>€${fv.fixed_eur.toFixed(2)} <span class="muted">(${dF})</span></strong>
        </div>
        <div style="height:8px;background:var(--bg-elevated);margin-bottom:10px;"><div style="height:100%;width:${fv.fixed_pct}%;background:var(--text-muted);"></div></div>
        <div style="display:flex;justify-content:space-between;margin-bottom:3px;">
          <span>Variabili (${fv.variable_pct}%)</span>
          <strong>€${fv.variable_eur.toFixed(2)} <span class="muted">(${dV})</span></strong>
        </div>
        <div style="height:8px;background:var(--bg-elevated);"><div style="height:100%;width:${fv.variable_pct}%;background:var(--accent);"></div></div>
      </div>`;
  }

  function renderCumAreaSvg(fc) {
    const pts = (fc && fc.daily_cumulative) || [];
    if (!pts.length) return `<div class="muted">Nessun movimento in questo mese.</div>`;
    const maxY = Math.max(10, Number(fc.budget_eur || 0), Number(fc.spent_eur || 0));
    const maxD = Math.max(1, Number(fc.days_in_month || 30));
    const toX = (d) => 18 + Math.round(((d - 1) / Math.max(1, maxD - 1)) * 234);
    const toY = (v) => 80 - Math.round((v / maxY) * 64);
    const linePts = pts.map((p) => `${toX(p.day)},${toY(p.cum_eur)}`).join(" ");
    const budLine = fc.budget_eur > 0
      ? `<line x1="${toX(1)}" y1="${toY(0)}" x2="${toX(maxD)}" y2="${toY(fc.budget_eur)}" stroke="var(--text-muted)" stroke-dasharray="4 3" stroke-width="1.4"/>`
      : "";
    return `
      <svg class="svg-chart" viewBox="0 0 266 92">
        <line x1="16" y1="80" x2="254" y2="80" stroke="var(--line-strong)" stroke-width="1"/>
        ${budLine}
        <polyline fill="none" stroke="var(--accent)" stroke-width="2.4" points="${linePts}"/>
        <text x="18" y="90" fill="var(--text-muted)" font-size="9">Giorno 1</text>
        <text x="252" y="90" text-anchor="end" fill="var(--text-muted)" font-size="9">Giorno ${maxD}</text>
        <text x="20" y="14" fill="var(--text-muted)" font-size="9">€${Math.round(maxY)}</text>
      </svg>`;
  }

  function renderCatBudgetSvg(list) {
    if (!list || !list.length) return `<div class="muted">Nessun dato.</div>`;
    const maxV = Math.max(10, ...list.map((x) => Math.max(Number(x.spent || 0), Number(x.budget || 0))));
    const rows = list.map((x, i) => {
      const y = i * 24 + 4;
      const wSp = Math.round((Number(x.spent || 0) / maxV) * 120);
      const wBd = Math.round((Number(x.budget || 0) / maxV) * 120);
      const over = x.budget > 0 && x.spent > x.budget;
      return `
        <text x="0" y="${y + 11}" fill="var(--text-muted)" font-size="10">${esc(x.category)}</text>
        ${wBd > 0 ? `<rect x="92" y="${y}" width="${wBd}" height="12" rx="1" fill="var(--bg-elevated)" stroke="var(--line-strong)" stroke-width="1"/>` : ""}
        <rect x="92" y="${y + 2}" width="${Math.max(2, wSp)}" height="8" rx="1" fill="${over ? "var(--accent)" : "var(--ok)"}"/>
        <text x="218" y="${y + 11}" fill="var(--text)" font-size="10" style="font-variant-numeric:tabular-nums;">€${x.spent.toFixed(0)}${x.budget > 0 ? `/€${x.budget.toFixed(0)}` : ""}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 284 ${list.length * 24 + 6}">${rows}</svg>`;
  }

  function render() {
    const main = $("studioMain");
    document.querySelectorAll("[data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === st.tab));
    const an = st.analytics || { cat_comparison: [], stores: [], monthly_trend_6m: [] };
    const fc = st.forecast || {};
    const ex = st.expData || { categories: [], expenses: [] };
    const rc = st.recurring || { recurring: [], monthly_equivalent_eur: 0 };
    const cmp = st.compare || { categories: [] };
    const pc = st.priceCmp || { available: false, items: [] };

    if (st.tab === "dashboard") {
      const deltaSign = (fc.delta_vs_prev_eur || 0) >= 0 ? "+" : "";
      main.innerHTML = `
        <div class="kpi-grid">
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">SPESO ${esc(st.month)}</div>
            <div class="kpi-val">${fmtEur(fc.spent_eur)}</div>
            <div class="muted">vs ${esc(fc.prev_month_id || "-")}: ${deltaSign}${fmtEur(fc.delta_vs_prev_eur)}</div>
          </div>
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">BUDGET RESIDUO</div>
            <div class="kpi-val" style="color:${(fc.budget_remaining_eur || 0) < 0 ? "var(--accent-text)" : "var(--ok)"};">
              ${fc.budget_eur > 0 ? fmtEur(fc.budget_remaining_eur) : "Non impostato"}
            </div>
            <div class="muted">Budget tot: ${fmtEur(fc.budget_eur)}</div>
          </div>
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">PREVISIONE FINE MESE</div>
            <div class="kpi-val" style="color:${fc.budget_eur > 0 && fc.projected_end_eur > fc.budget_eur ? "var(--accent-text)" : "var(--text)"};">${fmtEur(fc.projected_end_eur)}</div>
            <div class="muted">Ricorrenti in scadenza: ${fmtEur(fc.upcoming_recurring_eur)}</div>
          </div>
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">MEDIA GIORNALIERA</div>
            <div class="kpi-val">${fmtEur(fc.daily_avg_eur)}/gg</div>
            <div class="muted">Giorno ${fc.days_elapsed || 1} / ${fc.days_in_month || 30}</div>
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Spesa cumulata vs Retta Budget</h3>
            ${renderCumAreaSvg(fc)}
          </div>
          <div class="panel">
            <h3>Speso vs Budget per Categoria</h3>
            ${renderCatBudgetSvg(an.cat_comparison)}
          </div>
        </div>
        ${st.extra ? `
          <div class="subapp-grid-2" style="margin-top:10px;">
            <div class="panel">
              <h3>Waterfall del mese</h3>
              ${renderWaterfallSvg(st.extra.waterfall)}
            </div>
            <div class="panel">
              <h3>Fissi vs Variabili (vs ${esc(st.extra.prev_month)})</h3>
              ${renderFixedVarHtml(st.extra.fixed_vs_variable)}
            </div>
          </div>` : ""}`;
      return;
    }

    if (st.tab === "movimenti") {
      const q = st.search.trim().toLowerCase();
      let list = ex.expenses || [];
      if (st.catFilter !== "tutte") list = list.filter((x) => x.category === st.catFilter);
      if (st.srcFilter !== "tutte") list = list.filter((x) => x.source === st.srcFilter);
      if (q) list = list.filter((x) => `${x.store_name} ${x.notes} ${x.category}`.toLowerCase().includes(q));

      main.innerHTML = `
        <div class="panel">
          <h3>Nuova spesa rapida</h3>
          <div class="row">
            <select id="stExCat" style="max-width:150px;">${ex.categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}</select>
            <input id="stExStore" type="text" placeholder="Negozio / Descrizione">
            <input id="stExAmt" type="text" placeholder="€" style="max-width:100px;">
            <input id="stExDate" type="text" value="${new Date().toISOString().slice(0, 10)}" style="max-width:120px;">
            <button id="stExSaveBtn" class="btn sm primary" style="flex:0 0 92px;">+ Salva</button>
          </div>
        </div>

        <div class="panel">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <h3 style="margin:0;">Movimenti (${list.length})</h3>
            <a class="btn sm ghost" style="text-decoration:none;" href="/api/p/spese_budget/export.csv" target="_blank">⬇ Esporta CSV</a>
          </div>
          <div class="row" style="margin:8px 0;">
            <input id="mvSearch" type="text" placeholder="Cerca negozio o nota…" value="${esc(st.search)}">
            <select id="mvCat" style="max-width:140px;">
              <option value="tutte">Cat: tutte</option>
              ${ex.categories.map((c) => `<option value="${esc(c)}" ${st.catFilter === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
            </select>
            <select id="mvSrc" style="max-width:150px;">
              ${[["tutte", "Fonte: tutte"], ["manuale", "Manuale"], ["scontrino_cucina", "Scontrino Cucina"], ["ricorrente", "Ricorrente"]].map(([k, l]) =>
                `<option value="${k}" ${st.srcFilter === k ? "selected" : ""}>${l}</option>`
              ).join("")}
            </select>
          </div>
          <table class="studio-table">
            <thead><tr><th>Data</th><th>Negozio</th><th>Categoria</th><th>Fonte</th><th>Importo</th><th></th></tr></thead>
            <tbody>
              ${list.map((e) => `
                <tr>
                  <td>${esc(e.expense_date)}</td>
                  <td><b>${esc(e.store_name || "-")}</b><div class="muted">${esc(e.notes || "")}</div></td>
                  <td><span class="badge utile">${esc(e.category)}</span></td>
                  <td><span class="badge">${esc(e.source)}</span></td>
                  <td><b>${fmtEur(e.amount_eur)}</b></td>
                  <td><button class="btn sm danger" data-del-mv="${e.id}">×</button></td>
                </tr>`).join("") || `<tr><td colspan="6" class="muted">Nessun movimento.</td></tr>`}
            </tbody>
          </table>
        </div>`;

      $("stExSaveBtn").addEventListener("click", async () => {
        const amt = Number($("stExAmt").value.replace(",", "."));
        if (!amt || amt <= 0) return;
        await api("/api/p/spese_budget/expenses", {
          method: "POST",
          body: JSON.stringify({
            category: $("stExCat").value,
            store_name: $("stExStore").value.trim(),
            amount_eur: amt,
            expense_date: $("stExDate").value.trim(),
          }),
        });
        toast("Spesa salvata (sincronizzata con Hub)");
        await loadAll();
        render();
      });
      $("mvSearch").addEventListener("input", (e) => { st.search = e.target.value; render(); });
      $("mvCat").addEventListener("change", (e) => { st.catFilter = e.target.value; render(); });
      $("mvSrc").addEventListener("change", (e) => { st.srcFilter = e.target.value; render(); });
      main.querySelectorAll("[data-del-mv]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/p/spese_budget/expenses/${b.dataset.delMv}`, { method: "DELETE" });
          await loadAll();
          render();
        });
      });
      return;
    }

    if (st.tab === "budget") {
      main.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Budget ${esc(st.month)}</h3>
            ${an.cat_comparison.map((c) => `
              <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <div><strong>${esc(c.category)}</strong><span class="muted">Speso ${fmtEur(c.spent)}</span></div>
                <div style="display:flex;gap:6px;">
                  <input type="text" data-bud-v="${esc(c.category)}" value="${c.budget || ""}" placeholder="€" style="width:86px;padding:5px 8px;">
                  <button class="btn sm primary" data-bud-s="${esc(c.category)}">Salva</button>
                </div>
              </div>`).join("")}
            <div style="margin-top:12px;border-top:var(--border);padding-top:10px;">
              <div class="muted" style="margin-bottom:4px;">Nuova categoria personalizzata:</div>
              <div class="row" style="margin-top:0;">
                <input id="newCatInp" type="text" placeholder="Es. Viaggi, Libri, Salute…">
                <button id="newCatBtn" class="btn sm" style="flex:0 0 96px;">+ Categoria</button>
              </div>
            </div>
          </div>

          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
              <h3 style="margin:0;">Confronto ${esc(cmp.m1)} vs ${esc(cmp.m2)}</h3>
              <input id="cmpMonthInp" type="text" value="${esc(st.cmpMonth)}" style="max-width:96px;padding:4px 8px;font-size:12px;">
            </div>
            <div class="muted" style="margin-bottom:8px;">Totale ${esc(cmp.m1)}: <b>${fmtEur(cmp.m1_total)}</b> · ${esc(cmp.m2)}: <b>${fmtEur(cmp.m2_total)}</b></div>
            <table class="studio-table">
              <thead><tr><th>Categoria</th><th>${esc(cmp.m1)}</th><th>${esc(cmp.m2)}</th><th>Delta</th></tr></thead>
              <tbody>
                ${(cmp.categories || []).map((c) => `
                  <tr>
                    <td>${esc(c.category)}</td>
                    <td>${fmtEur(c.m1_spent)}</td>
                    <td>${fmtEur(c.m2_spent)}</td>
                    <td style="color:${c.delta > 0 ? "var(--accent-text)" : (c.delta < 0 ? "var(--ok)" : "var(--text-muted)")};">${c.delta >= 0 ? "+" : ""}${fmtEur(c.delta)}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
        </div>`;

      main.querySelectorAll("[data-bud-s]").forEach((b) => {
        b.addEventListener("click", async () => {
          const cat = b.dataset.budS;
          const val = Number((main.querySelector(`[data-bud-v="${cat}"]`).value || "0").replace(",", ".")) || 0;
          await api("/api/p/spese_budget/budgets", { method: "POST", body: JSON.stringify({ month_id: st.month, category: cat, limit_eur: val }) });
          toast(`Budget ${cat} salvato`);
          await loadAll();
          render();
        });
      });
      $("newCatBtn").addEventListener("click", async () => {
        const nm = $("newCatInp").value.trim();
        if (!nm) return;
        await api("/api/p/spese_budget/categories", { method: "POST", body: JSON.stringify({ name: nm }) });
        toast(`Categoria '${nm}' aggiunta`);
        await loadAll();
        render();
      });
      $("cmpMonthInp").addEventListener("change", async (e) => { st.cmpMonth = e.target.value.trim(); await loadAll(); render(); });
      return;
    }

    if (st.tab === "ricorrenti") {
      main.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Nuova spesa ricorrente / abbonamento</h3>
            <input id="recTitle" type="text" placeholder="Es. Palestra, Internet fibra, Spotify…">
            <div class="row">
              <input id="recAmt" type="text" placeholder="€ (es. 29.90)">
              <select id="recCycle">
                <option value="mensile">Mensile</option>
                <option value="annuale">Annuale</option>
                <option value="settimanale">Settimanale</option>
              </select>
              <input id="recDue" type="text" value="${new Date().toISOString().slice(0, 10)}">
            </div>
            <div class="row">
              <select id="recCat">${ex.categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}</select>
              <button id="recAddBtn" class="btn sm primary" style="flex:0 0 110px;">+ Aggiungi</button>
            </div>
          </div>

          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <h3 style="margin:0;">Ricorrenti (${fmtEur(rc.monthly_equivalent_eur)}/mese)</h3>
              <button id="applyDueBtn" class="btn sm primary">Registra scadute</button>
            </div>
            <div style="margin-top:8px;">
              ${(rc.recurring || []).map((r) => `
                <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                  <div>
                    <span class="badge utile">${esc(r.billing_cycle)}</span> <span class="badge">${esc(r.next_due_date)}</span>
                    <strong>${esc(r.title)} — ${fmtEur(r.amount_eur)}</strong>
                  </div>
                  <button class="btn sm danger" data-del-rec="${r.id}">×</button>
                </div>`).join("") || `<div class="muted">Nessuna spesa ricorrente configurata.</div>`}
            </div>
          </div>
        </div>`;

      $("recAddBtn").addEventListener("click", async () => {
        const title = $("recTitle").value.trim();
        const amt = Number($("recAmt").value.replace(",", "."));
        if (!title || !amt) return;
        await api("/api/p/spese_budget/recurring", {
          method: "POST",
          body: JSON.stringify({ title, amount_eur: amt, billing_cycle: $("recCycle").value, next_due_date: $("recDue").value.trim(), category: $("recCat").value }),
        });
        toast("Ricorrente aggiunta (scadenza inviata al widget)");
        await loadAll();
        render();
      });
      $("applyDueBtn").addEventListener("click", async () => {
        const res = await api("/api/p/spese_budget/recurring/apply-due", { method: "POST", body: "{}" });
        toast(`Registrate ${res.applied} spese scadute`);
        await loadAll();
        render();
      });
      main.querySelectorAll("[data-del-rec]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/p/spese_budget/recurring/${b.dataset.delRec}`, { method: "DELETE" });
          await loadAll();
          render();
        });
      });
      return;
    }

    // Tab "prezzi"
    main.innerHTML = `
      <div class="subapp-grid-2">
        <div class="panel">
          <h3>Classifica Negozi</h3>
          ${an.stores.length ? `
            <table class="studio-table">
              <thead><tr><th>Negozio</th><th>Visite</th><th>Totale</th><th>Overpay medio</th></tr></thead>
              <tbody>
                ${an.stores.map((s) => `
                  <tr>
                    <td><b>${esc(s.store_name)}</b></td>
                    <td>${s.visits}</td>
                    <td><b>${fmtEur(s.total_eur)}</b></td>
                    <td>${s.avg_overpay_pct != null ? `<span class="badge danger">+${s.avg_overpay_pct}%</span>` : `<span class="badge ok">—</span>`}</td>
                  </tr>`).join("")}
              </tbody>
            </table>` : `<div class="muted">Nessun negozio registrato.</div>`}
        </div>

        <div class="panel">
          <h3>Confronto Prezzi da Cucina (${(pc.items || []).length})</h3>
          ${pc.available ? `
            <table class="studio-table">
              <thead><tr><th>Prodotto</th><th>Min</th><th>Max</th><th>Spread</th></tr></thead>
              <tbody>
                ${(pc.items || []).slice(0, 40).map((it) => `
                  <tr>
                    <td><b>${esc(it.name)}</b> <span class="muted">(/${esc(it.unit)})</span></td>
                    <td>${fmtEur(it.min_price)} <span class="muted">${esc(it.min_store)}</span></td>
                    <td style="${it.spread_pct >= 15 ? "color:var(--accent-text);font-weight:700;" : ""}">${fmtEur(it.max_price)} <span class="muted">${esc(it.max_store)}</span></td>
                    <td>${it.spread_pct > 0 ? `<span class="badge ${it.spread_pct >= 15 ? "danger" : "warn"}">+${it.spread_pct}%</span>` : "—"}</td>
                  </tr>`).join("")}
              </tbody>
            </table>` : `<div class="muted">${esc(pc.note || "Cucina non disponibile")}</div>`}
        </div>
      </div>`;
  }

  $("prevMonthBtn").addEventListener("click", async () => { st.month = shiftMonth(st.month, -1); st.cmpMonth = shiftMonth(st.month, -1); await loadAll(); render(); });
  $("nextMonthBtn").addEventListener("click", async () => { st.month = shiftMonth(st.month, 1); st.cmpMonth = shiftMonth(st.month, -1); await loadAll(); render(); });
  $("hdrSyncBtn").addEventListener("click", async () => {
    const r = await api("/api/p/spese_budget/sync-receipts", { method: "POST", body: "{}" });
    toast(r.cucina_active ? `Sync scontrini: ${r.imported} nuovi` : r.note);
    await loadAll();
    render();
  });
  $("hdrNewExpBtn").addEventListener("click", () => { st.tab = "movimenti"; render(); setTimeout(() => { if ($("stExStore")) $("stExStore").focus(); }, 40); });
  document.querySelectorAll("[data-stab]").forEach((b) => {
    b.addEventListener("click", () => { st.tab = b.dataset.stab; render(); window.scrollTo(0, 0); });
  });

  loadAll().then(render).catch((e) => { $("studioMain").innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">${esc(e.message)}</div></div>`; });
})();
