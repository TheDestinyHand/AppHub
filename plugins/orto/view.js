// Sub-app a schermo intero: Orto & Vasi (Mappa · Oggi & Diario · Catalogo · Dati & Stagioni)
export async function mount(container, host) {
  const TABS = [
    { id: "mappa", label: "Mappa" },
    { id: "oggi", label: "Oggi & Diario" },
    { id: "catalogo", label: "Catalogo" },
    { id: "dati", label: "Dati & Stagioni" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const curYear = new Date().getFullYear();

  const STAGE_COLORS = {
    semina: "var(--surface-hover)",
    trapianto: "var(--bg-elevated)",
    crescita: "rgba(46,158,91,0.22)",
    fioritura: "rgba(194,152,43,0.24)",
    pronto: "var(--accent)",
    fine_ciclo: "var(--line)",
  };
  const TYPE_BADGE = { vaso: "V", cassone: "C", aiuola_terra: "T" };
  const MONTH_SHORT = ["", "Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"];

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "mappa",
    year: curYear,
    spaceFilter: "all", // all | pots | ground
    spaces: [],
    crops: [],
    plantings: [],
    logs: [],
    todayData: null,
    analytics: null,
    showNewSpace: false,
    selCell: null, // { space, row, col, planting }
    checkRes: null,
    catFilter: "all", // all | pot | ground | sun
    catSearch: "",
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function loadCore() {
    const [sp, cr, pl] = await Promise.all([
      host.api("/api/p/orto/spaces"),
      host.api("/api/p/orto/crops"),
      host.api(`/api/p/orto/plantings?year=${st.year}&status=active`),
    ]);
    st.spaces = sp.spaces || [];
    st.crops = cr.crops || [];
    st.plantings = pl.plantings || [];
  }

  async function loadTodayAndLogs() {
    const [td, lg] = await Promise.all([
      host.api("/api/p/orto/today"),
      host.api("/api/p/orto/logs?limit=40"),
    ]);
    st.todayData = td;
    st.logs = lg.logs || [];
  }

  async function loadAnalytics() {
    st.analytics = await host.api(`/api/p/orto/analytics?year=${st.year}`);
  }

  function renderSpaceGridSvg(sp) {
    const cols = Math.max(1, Number(sp.grid_cols || 1));
    const rows = Math.max(1, Number(sp.grid_rows || 1));
    const cellW = Math.max(54, Math.min(100, Math.floor(280 / cols)));
    const cellH = 44;
    const svgW = cols * cellW + 8;
    const svgH = rows * cellH + 8;

    const pMap = {};
    for (const p of st.plantings) {
      if (p.space_id === sp.id) pMap[`${p.cell_row}:${p.cell_col}`] = p;
    }

    const cells = [];
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const x = 4 + c * cellW;
        const y = 4 + r * cellH;
        const p = pMap[`${r}:${c}`];
        const fill = p ? (STAGE_COLORS[p.stage] || "var(--surface-hover)") : "var(--bg)";
        const txtColor = p && p.stage === "pronto" ? "#FFFFFF" : "var(--text)";
        const lbl = p ? p.crop_name.slice(0, 11) : "+";
        const sub = p ? p.stage : "";
        cells.push(`
          <g data-cell-sp="${sp.id}" data-cell-r="${r}" data-cell-c="${c}" style="cursor:pointer;">
            <rect x="${x + 2}" y="${y + 2}" width="${cellW - 4}" height="${cellH - 4}" fill="${fill}" stroke="var(--line-strong)" stroke-width="1"/>
            <text x="${x + cellW / 2}" y="${y + 20}" text-anchor="middle" fill="${txtColor}" font-size="9.5" font-weight="600">${esc(lbl)}</text>
            ${sub ? `<text x="${x + cellW / 2}" y="${y + 34}" text-anchor="middle" fill="${txtColor}" opacity="0.8" font-size="8">${esc(sub)}</text>` : ""}
          </g>`);
      }
    }
    return `<svg viewBox="0 0 ${svgW} ${svgH}" style="width:100%;max-width:${svgW}px;height:auto;display:block;">${cells.join("")}</svg>`;
  }

  function renderMappa() {
    let spList = st.spaces;
    if (st.spaceFilter === "pots") spList = spList.filter((s) => s.space_type === "vaso" || s.space_type === "cassone");
    else if (st.spaceFilter === "ground") spList = spList.filter((s) => s.space_type === "aiuola_terra");

    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${[["all", "Tutti"], ["pots", "Vasi / Cassoni"], ["ground", "Terra"]].map(([v, l]) =>
              `<button class="btn sm ${st.spaceFilter === v ? "primary" : ""}" data-sp-filt="${v}">${l}</button>`
            ).join("")}
          </div>
          <div style="display:flex;gap:6px;align-items:center;">
            <span class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;">Stagione ${st.year}</span>
            <button class="btn sm primary" id="orNewSpaceBtn">${st.showNewSpace ? "Chiudi" : "+ Spazio"}</button>
          </div>
        </div>

        ${st.showNewSpace ? `
          <div style="padding:10px;border:1px solid var(--accent);margin-top:10px;">
            <span class="label">Nuovo vaso, cassone o aiuola a terra</span>
            <div class="grid-2" style="gap:6px;margin-top:6px;">
              <input id="orSpName" type="text" class="input" placeholder="Nome (es. Vaso balcone 1, Aiuola Sud)" />
              <select id="orSpType" class="input">
                <option value="vaso">Vaso (V)</option>
                <option value="cassone">Cassone (C)</option>
                <option value="aiuola_terra">Aiuola a terra (T)</option>
              </select>
              <label style="display:flex;flex-direction:column;gap:3px;font-size:11.5px;">
                <span class="muted">Volume vaso (Litri)</span>
                <input id="orSpVol" type="number" min="1" class="input" placeholder="es. 25" />
              </label>
              <label style="display:flex;flex-direction:column;gap:3px;font-size:11.5px;">
                <span class="muted">Esposizione sole</span>
                <select id="orSpSun" class="input">
                  <option value="pieno_sole">Pieno sole</option>
                  <option value="mezz_ombra">Mezz'ombra</option>
                  <option value="ombra">Ombra</option>
                </select>
              </label>
              <label style="display:flex;flex-direction:column;gap:3px;font-size:11.5px;">
                <span class="muted">Colonne griglia</span>
                <input id="orSpCols" type="number" min="1" max="8" class="input" value="2" />
              </label>
              <label style="display:flex;flex-direction:column;gap:3px;font-size:11.5px;">
                <span class="muted">Righe griglia</span>
                <input id="orSpRows" type="number" min="1" max="8" class="input" value="2" />
              </label>
            </div>
            <button class="btn sm primary" id="orSaveSpaceBtn" style="margin-top:8px;">Salva spazio</button>
          </div>` : ""}
      </div>

      ${st.selCell ? renderCellInspector() : ""}

      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:10px;">
        ${spList.map((sp) => `
          <div class="card" style="margin:0;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <div>
                <span class="badge" style="border-color:var(--accent);color:var(--accent-text);font-family:var(--font-mono);">${TYPE_BADGE[sp.space_type] || "V"}</span>
                <strong style="margin-left:4px;">${esc(sp.name)}</strong>
              </div>
              <button class="btn sm ghost" data-del-sp="${sp.id}" title="Elimina spazio">×</button>
            </div>
            <div class="muted" style="font-size:11px;margin-bottom:8px;font-variant-numeric:tabular-nums;">
              ${sp.volume_liters ? `${sp.volume_liters} L · ` : ""}${sp.area_sqm ? `${sp.area_sqm} m² · ` : ""}${esc(sp.sun_exposure.replace("_", " "))}
            </div>
            ${renderSpaceGridSvg(sp)}
          </div>`).join("") || `<div class="card muted">Nessuno spazio configurato. Crea il tuo primo vaso, cassone o aiuola con <strong>+ Spazio</strong>.</div>`}
      </div>`;
  }

  function renderCellInspector() {
    const { space, row, col, planting } = st.selCell;
    if (planting) {
      return `
        <div class="card" style="border-color:var(--accent);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <div>
              <strong>${esc(planting.crop_name)}</strong>
              <span class="muted" style="font-size:12px;"> · ${esc(space.name)} [${row + 1},${col + 1}]</span>
            </div>
            <button class="btn sm ghost" id="orCloseCell">Chiudi</button>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
            <select id="orEditStage" class="input" style="max-width:150px;">
              ${["semina", "trapianto", "crescita", "fioritura", "pronto", "fine_ciclo"].map((sg) =>
                `<option value="${sg}" ${planting.stage === sg ? "selected" : ""}>${sg}</option>`
              ).join("")}
            </select>
            <button class="btn sm primary" id="orSaveStageBtn">Aggiorna fase</button>
            <button class="btn sm" id="orQuickWaterBtn">Innaffiato oggi</button>
            <button class="btn sm ghost" id="orDelPlantBtn">Rimuovi coltura</button>
          </div>
          <div class="muted" style="font-size:12px;">Piantata: ${esc(planting.planted_at)} · Raccolta stimata: ${esc(planting.expected_harvest_date || "—")}</div>
        </div>`;
    }
    return `
      <div class="card" style="border-color:var(--accent);">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <span class="label" style="margin:0;">Pianta in ${esc(space.name)} (cella ${row + 1},${col + 1})</span>
          <button class="btn sm ghost" id="orCloseCell">Chiudi</button>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <select id="orPickCrop" class="input" style="flex:1;min-width:180px;">
            ${st.crops.map((c) => `<option value="${esc(c.id)}">${esc(c.name)} (min ${c.min_pot_liters}L · ${esc(c.family)})</option>`).join("")}
          </select>
          <input id="orPickCnt" type="number" min="1" class="input" value="1" style="width:66px;" title="N° piante" />
          <button class="btn sm" id="orCheckCropBtn">Verifica</button>
          <button class="btn sm primary" id="orPlantBtn">Pianta qui</button>
        </div>
        ${st.checkRes ? `
          <div style="margin-top:8px;font-size:12px;">
            ${(st.checkRes.positives || []).map((m) => `<div style="color:var(--ok);">✓ ${esc(m)}</div>`).join("")}
            ${(st.checkRes.warnings || []).map((m) => `<div style="color:var(--accent-text);">⚠ ${esc(m)}</div>`).join("")}
          </div>` : ""}
      </div>`;
  }

  function renderOggi() {
    const td = st.todayData || { water_tasks: [], harvest_tasks: [], open_problems: [] };
    return `
      <div class="card">
        <span class="label">Da fare oggi</span>
        <div class="grid-3" style="gap:8px;margin-top:8px;font-size:12.5px;">
          <div style="padding:8px;border:var(--border);background:var(--bg-elevated);">
            <div style="font-weight:700;margin-bottom:4px;">Da innaffiare (${td.water_tasks.length})</div>
            ${td.water_tasks.map((w) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:3px 0;">
                <span>${esc(w.space_name)}</span>
                <button class="btn sm ghost" data-water-sp="${w.space_id}">✓ Fatto</button>
              </div>`).join("") || `<div class="muted">Tutto irrigato.</div>`}
          </div>
          <div style="padding:8px;border:var(--border);background:var(--bg-elevated);">
            <div style="font-weight:700;margin-bottom:4px;color:var(--accent-text);">Vicini a raccolta (${td.harvest_tasks.length})</div>
            ${td.harvest_tasks.map((h) => `<div style="padding:3px 0;">${esc(h.crop_name)} (${esc(h.space_name)})</div>`).join("") || `<div class="muted">Nessuna raccolta imminente.</div>`}
          </div>
          <div style="padding:8px;border:var(--border);background:var(--bg-elevated);">
            <div style="font-weight:700;margin-bottom:4px;">Problemi aperti (${td.open_problems.length})</div>
            ${td.open_problems.map((p) => `<div style="padding:3px 0;">${esc(p.space_name || "")}: ${esc(p.notes)}</div>`).join("") || `<div class="muted">Nessun problema segnalato.</div>`}
          </div>
        </div>
      </div>

      <div class="card">
        <span class="label">Nuova registrazione diario</span>
        <div class="grid-2" style="gap:8px;margin-top:8px;">
          <select id="orLogAct" class="input">
            ${["innaffiato", "raccolto", "concimato", "cimato", "trattamento", "problema", "spesa", "nota"].map((a) => `<option value="${a}">${a}</option>`).join("")}
          </select>
          <select id="orLogPlant" class="input">
            <option value="">-- Coltura / Spazio (opzionale) --</option>
            ${st.plantings.map((p) => `<option value="${p.id}">${esc(p.crop_name)} — ${esc(p.space_name)}</option>`).join("")}
          </select>
          <div style="display:flex;gap:6px;">
            <input id="orLogQty" type="number" step="0.1" class="input" placeholder="Q.tà raccolto" />
            <select id="orLogUnit" class="input" style="max-width:74px;"><option value="g">g</option><option value="kg">kg</option><option value="pz">pz</option></select>
          </div>
          <input id="orLogCost" type="number" step="0.5" class="input" placeholder="Costo € (se spesa)" />
        </div>
        <div style="margin-top:8px;">
          <input id="orLogNotes" type="text" class="input" placeholder="Note o osservazioni (supporta dettatura vocale)…" />
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px;">
          <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:12px;">
            <label style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="orSendKitchen" checked /> Invia raccolto a Cucina (€0)</label>
            <label style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="orSendBudget" /> Registra spesa in Budget</label>
          </div>
          <button class="btn sm primary" id="orSaveLogBtn">Salva log</button>
        </div>
      </div>

      <div class="card">
        <span class="label">Ultime attività (${st.logs.length})</span>
        ${st.logs.map((l) => `
          <div style="display:flex;justify-content:space-between;align-items:center;padding:7px 0;border-bottom:1px solid var(--line);font-size:12.5px;font-variant-numeric:tabular-nums;">
            <div>
              <span class="badge" style="font-size:10px;${l.action_type === "raccolto" ? "border-color:var(--accent);color:var(--accent-text);" : ""}">${esc(l.action_type)}</span>
              <strong> ${esc(l.crop_name || l.space_name || "")}</strong>
              ${l.harvest_qty > 0 ? ` · ${l.harvest_qty} ${esc(l.harvest_unit)}` : ""}
              ${l.cost_eur > 0 ? ` · €${Number(l.cost_eur).toFixed(2)}` : ""}
              ${l.notes ? `<span class="muted"> — ${esc(l.notes)}</span>` : ""}
            </div>
            <div style="display:flex;gap:6px;align-items:center;">
              <span class="muted" style="font-size:11px;">${esc(l.log_date)}</span>
              <button class="btn sm ghost" data-del-log="${l.id}">×</button>
            </div>
          </div>`).join("") || `<div class="muted">Nessun log registrato.</div>`}
      </div>`;
  }

  function renderCatalogo() {
    let list = st.crops;
    if (st.catFilter === "pot") list = list.filter((c) => Number(c.min_pot_liters) <= 20);
    else if (st.catFilter === "ground") list = list.filter((c) => Number(c.min_pot_liters) > 20);
    else if (st.catFilter === "sun") list = list.filter((c) => c.sun_needs === "pieno_sole");
    if (st.catSearch) {
      const q = st.catSearch.toLowerCase();
      list = list.filter((c) => c.name.toLowerCase().includes(q) || c.family.toLowerCase().includes(q));
    }
    return `
      <div class="card">
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          ${[["all", "Tutte"], ["pot", "Adatte a vaso (≤20L)"], ["ground", "Terra / Vaso grande"], ["sun", "Pieno sole"]].map(([v, l]) =>
            `<button class="btn sm ${st.catFilter === v ? "primary" : ""}" data-cat-f="${v}">${l}</button>`
          ).join("")}
          <input id="orCatSearch" type="search" class="input" style="flex:1;min-width:150px;" placeholder="Cerca ortaggio o famiglia…" value="${esc(st.catSearch)}" />
        </div>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px;">
        ${list.map((c) => `
          <div class="card" style="margin:0;font-size:12px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:14px;">${esc(c.name)}</strong>
              <span class="badge" style="font-size:10px;">${esc(c.family)}</span>
            </div>
            <div class="muted" style="margin:4px 0;font-variant-numeric:tabular-nums;">
              Vaso min: <strong>${c.min_pot_liters} L</strong> · Sole: ${esc(c.sun_needs.replace("_", " "))} · Raccolta: ~${c.harvest_days_est}g
            </div>
            <div class="muted" style="margin-bottom:4px;">Semina/trapianto: ${(c.sow_months || []).map((m) => MONTH_SHORT[m] || m).join(", ")}</div>
            <div style="color:var(--ok);">+ Vicini: ${(c.good_companions || []).slice(0, 4).join(", ") || "—"}</div>
            ${(c.bad_companions || []).length ? `<div style="color:var(--accent-text);">− Evita: ${(c.bad_companions || []).join(", ")}</div>` : ""}
            <p class="muted" style="margin:6px 0 0;">${esc(c.notes_it)}</p>
          </div>`).join("")}
      </div>`;
  }

  function renderBars(rows, lk, vk, suffix = "") {
    if (!rows || !rows.length) return `<div class="muted" style="font-size:12px;">Nessun dato per questa stagione.</div>`;
    const maxV = Math.max(0.1, ...rows.map((r) => Number(r[vk] || 0)));
    return rows.map((r) => `
      <div style="margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
        <div style="display:flex;justify-content:space-between;"><span>${esc(r[lk])}</span><strong>${r[vk]}${suffix}</strong></div>
        <div style="height:6px;background:var(--bg-elevated);margin-top:2px;">
          <div style="height:100%;width:${Math.round((Number(r[vk] || 0) / maxV) * 100)}%;background:var(--accent);"></div>
        </div>
      </div>`).join("");
  }

  function renderDati() {
    const a = st.analytics;
    if (!a) return `<div class="card muted">Caricamento dati…</div>`;
    return `
      <div class="grid-3" style="gap:8px;margin-bottom:10px;font-variant-numeric:tabular-nums;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">RACCOLTO ${a.year}</div>
          <div style="font-size:22px;font-weight:800;color:var(--accent-text);">${a.total_kg} kg</div>
          <div class="muted" style="font-size:11px;">${a.kg_per_plant} kg/pianta · ${a.kg_per_sqm} kg/m²</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">VALORE vs SPESE</div>
          <div style="font-size:18px;font-weight:700;">€${a.est_value_eur.toFixed(2)} / €${a.total_cost_eur.toFixed(2)}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">SALDO STIMATO</div>
          <div style="font-size:22px;font-weight:800;color:${a.net_balance_eur >= 0 ? "var(--ok)" : "var(--accent-text)"};">${a.net_balance_eur >= 0 ? "+" : ""}€${a.net_balance_eur.toFixed(2)}</div>
        </div>
      </div>

      <div class="grid-2" style="gap:10px;margin-bottom:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Raccolto per coltura (kg)</span>
          ${renderBars(a.by_crop, "crop", "kg", " kg")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Confronto Vasi vs Cassoni vs Terra (kg)</span>
          ${renderBars(a.by_space_type, "space_type", "kg", " kg")}
        </div>
      </div>

      <div class="grid-2" style="gap:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Timeline mensile raccolti (kg)</span>
          ${renderBars(a.monthly_harvest, "month", "kg", " kg")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Storico stagioni</span>
          ${renderBars(a.season_compare, "year", "kg", " kg")}
        </div>
      </div>`;
  }

  function render() {
    if (st.tab === "mappa") container.innerHTML = renderMappa();
    else if (st.tab === "oggi") container.innerHTML = renderOggi();
    else if (st.tab === "catalogo") container.innerHTML = renderCatalogo();
    else container.innerHTML = renderDati();
    bind();
  }

  function bind() {
    // Mappa
    container.querySelectorAll("[data-sp-filt]").forEach((b) => b.addEventListener("click", () => { st.spaceFilter = b.dataset.spFilt; render(); }));
    const nsB = container.querySelector("#orNewSpaceBtn");
    if (nsB) nsB.addEventListener("click", () => { st.showNewSpace = !st.showNewSpace; render(); });
    const svSp = container.querySelector("#orSaveSpaceBtn");
    if (svSp) svSp.addEventListener("click", async () => {
      const name = (container.querySelector("#orSpName").value || "").trim();
      if (!name) { host.toast("Inserisci un nome spazio"); return; }
      await host.api("/api/p/orto/spaces", {
        method: "POST",
        body: JSON.stringify({
          name,
          space_type: container.querySelector("#orSpType").value,
          volume_liters: Number(container.querySelector("#orSpVol").value || 0),
          sun_exposure: container.querySelector("#orSpSun").value,
          grid_cols: Number(container.querySelector("#orSpCols").value || 1),
          grid_rows: Number(container.querySelector("#orSpRows").value || 1),
        }),
      });
      st.showNewSpace = false;
      host.toast("Spazio creato");
      await loadCore();
      render();
    });
    container.querySelectorAll("[data-del-sp]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Eliminare questo spazio?")) return;
      await host.api(`/api/p/orto/spaces/${Number(b.dataset.delSp)}`, { method: "DELETE" });
      st.selCell = null;
      host.toast("Spazio rimosso");
      await loadCore();
      render();
    }));

    container.querySelectorAll("[data-cell-sp]").forEach((g) => g.addEventListener("click", () => {
      const sid = Number(g.dataset.cellSp);
      const row = Number(g.dataset.cellR);
      const col = Number(g.dataset.cellC);
      const space = st.spaces.find((s) => s.id === sid);
      const planting = st.plantings.find((p) => p.space_id === sid && p.cell_row === row && p.cell_col === col) || null;
      st.selCell = { space, row, col, planting };
      st.checkRes = null;
      render();
    }));
    const clC = container.querySelector("#orCloseCell");
    if (clC) clC.addEventListener("click", () => { st.selCell = null; st.checkRes = null; render(); });

    const chkB = container.querySelector("#orCheckCropBtn");
    if (chkB) chkB.addEventListener("click", async () => {
      const cid = container.querySelector("#orPickCrop").value;
      st.checkRes = await host.api("/api/p/orto/plantings/check", {
        method: "POST",
        body: JSON.stringify({ space_id: st.selCell.space.id, cell_row: st.selCell.row, cell_col: st.selCell.col, crop_id: cid, season_year: st.year }),
      });
      render();
    });
    const plB = container.querySelector("#orPlantBtn");
    if (plB) plB.addEventListener("click", async () => {
      const cid = container.querySelector("#orPickCrop").value;
      const cnt = Number(container.querySelector("#orPickCnt").value || 1);
      const res = await host.api("/api/p/orto/plantings", {
        method: "POST",
        body: JSON.stringify({ space_id: st.selCell.space.id, cell_row: st.selCell.row, cell_col: st.selCell.col, crop_id: cid, season_year: st.year, plants_count: cnt }),
      });
      host.toast(res.check && res.check.warnings && res.check.warnings.length ? "Piantata (con avvisi)" : "Coltura piantata!");
      st.selCell = null;
      st.checkRes = null;
      await loadCore();
      render();
    });

    const svSt = container.querySelector("#orSaveStageBtn");
    if (svSt) svSt.addEventListener("click", async () => {
      const sg = container.querySelector("#orEditStage").value;
      await host.api(`/api/p/orto/plantings/${st.selCell.planting.id}`, { method: "PATCH", body: JSON.stringify({ stage: sg }) });
      host.toast("Fase aggiornata");
      st.selCell = null;
      await loadCore();
      render();
    });
    const qwB = container.querySelector("#orQuickWaterBtn");
    if (qwB) qwB.addEventListener("click", async () => {
      await host.api("/api/p/orto/logs", { method: "POST", body: JSON.stringify({ planting_id: st.selCell.planting.id, space_id: st.selCell.space.id, action_type: "innaffiato" }) });
      host.toast("Irrigazione registrata");
    });
    const dlPl = container.querySelector("#orDelPlantBtn");
    if (dlPl) dlPl.addEventListener("click", async () => {
      await host.api(`/api/p/orto/plantings/${st.selCell.planting.id}`, { method: "DELETE" });
      st.selCell = null;
      host.toast("Coltura rimossa");
      await loadCore();
      render();
    });

    // Oggi & Diario
    container.querySelectorAll("[data-water-sp]").forEach((b) => b.addEventListener("click", async () => {
      await host.api("/api/p/orto/logs", { method: "POST", body: JSON.stringify({ space_id: Number(b.dataset.waterSp), action_type: "innaffiato" }) });
      host.toast("Spazio innaffiato");
      await loadTodayAndLogs();
      render();
    }));
    const svLg = container.querySelector("#orSaveLogBtn");
    if (svLg) svLg.addEventListener("click", async () => {
      const act = container.querySelector("#orLogAct").value;
      const plId = container.querySelector("#orLogPlant").value || null;
      const res = await host.api("/api/p/orto/logs", {
        method: "POST",
        body: JSON.stringify({
          action_type: act,
          planting_id: plId ? Number(plId) : null,
          harvest_qty: Number(container.querySelector("#orLogQty").value || 0),
          harvest_unit: container.querySelector("#orLogUnit").value,
          cost_eur: Number(container.querySelector("#orLogCost").value || 0),
          notes: container.querySelector("#orLogNotes").value,
          send_to_kitchen: container.querySelector("#orSendKitchen").checked,
          send_to_budget: container.querySelector("#orSendBudget").checked,
        }),
      });
      host.toast(res.bridges && res.bridges.kitchen && res.bridges.kitchen.sent ? "Raccolto salvato e inviato a Cucina!" : "Log salvato");
      await loadTodayAndLogs();
      render();
    });
    container.querySelectorAll("[data-del-log]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/orto/logs/${Number(b.dataset.delLog)}`, { method: "DELETE" });
      await loadTodayAndLogs();
      render();
    }));

    // Catalogo
    container.querySelectorAll("[data-cat-f]").forEach((b) => b.addEventListener("click", () => { st.catFilter = b.dataset.catF; render(); }));
    const cSr = container.querySelector("#orCatSearch");
    if (cSr) cSr.addEventListener("input", (e) => { st.catSearch = e.target.value; render(); });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "mappa";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    (async () => {
      if (st.tab === "oggi") await loadTodayAndLogs();
      if (st.tab === "dati") await loadAnalytics();
      render();
      window.scrollTo(0, 0);
    })();
  }

  host.setHeaderAction(`<a class="btn sm ghost" style="text-decoration:none;" href="/api/p/orto/export.csv" target="_blank">⬇ CSV</a>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await loadCore();
  if (st.tab === "oggi") await loadTodayAndLogs();
  if (st.tab === "dati") await loadAnalytics();
  render();
}
