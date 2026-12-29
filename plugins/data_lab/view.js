// Sub-app a schermo intero: Data Lab (Dataset · Profilo & Grafici · Report MD)
export async function mount(container, host) {
  const TABS = [
    { id: "dataset", label: "Dataset" },
    { id: "profilo", label: "Profilo & Grafici" },
    { id: "report", label: "Report MD" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "dataset",
    datasets: [],
    importable: [],
    selectedId: null,
    profileData: null,
    histCol: "",
    corrX: "",
    corrY: "",
    corrRes: null,
    corrMatrix: null,
    reports: [],
    activeMd: "",
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function fetchDatasets() {
    const res = await host.api("/api/p/data_lab/datasets");
    st.datasets = res.datasets || [];
    st.importable = res.importable_plugins || [];
    if (!st.selectedId && st.datasets.length) {
      st.selectedId = st.datasets[0].id;
    } else if (st.selectedId && !st.datasets.some((d) => d.id === st.selectedId)) {
      st.selectedId = st.datasets.length ? st.datasets[0].id : null;
    }
  }

  async function loadProfile(dsId) {
    if (!dsId) { st.profileData = null; return; }
    st.selectedId = dsId;
    st.profileData = await host.api(`/api/p/data_lab/datasets/${dsId}/profile`);
    const nums = (st.profileData.profile && st.profileData.profile.numeric_columns) || [];
    if (!nums.includes(st.histCol)) st.histCol = nums[0] || "";
    if (!nums.includes(st.corrX)) st.corrX = nums[0] || "";
    if (!nums.includes(st.corrY)) st.corrY = nums[1] || nums[0] || "";
    if (st.corrX && st.corrY && st.corrX !== st.corrY) {
      st.corrRes = await host.api(`/api/p/data_lab/datasets/${dsId}/correlate?x=${encodeURIComponent(st.corrX)}&y=${encodeURIComponent(st.corrY)}`);
    } else {
      st.corrRes = null;
    }
    try {
      st.corrMatrix = await host.api(`/api/p/data_lab/datasets/${dsId}/corr-matrix`);
    } catch (_) {
      st.corrMatrix = null;
    }
  }

  function renderCorrMatrixSvg(cm) {
    if (!cm || !cm.columns || cm.columns.length < 2) return `<div class="muted" style="font-size:12px;">Servono almeno 2 colonne numeriche per la matrice.</div>`;
    const cols = cm.columns;
    const n = cols.length;
    const cell = 38;
    const pad = 74;
    const w = pad + n * cell + 8;
    const h = pad + n * cell + 8;
    const cells = [];
    for (let r = 0; r < n; r++) {
      cells.push(`<text x="${pad - 6}" y="${pad + r * cell + 23}" text-anchor="end" fill="var(--text-muted)" font-size="8.5">${esc(cols[r].slice(0, 12))}</text>`);
      cells.push(`<text x="${pad + r * cell + 19}" y="${pad - 8}" text-anchor="end" transform="rotate(-35 ${pad + r * cell + 19} ${pad - 8})" fill="var(--text-muted)" font-size="8.5">${esc(cols[r].slice(0, 12))}</text>`);
      for (let c = 0; c < n; c++) {
        const val = (cm.matrix[r] || [])[c];
        let bg = "var(--bg-elevated)";
        let fg = "var(--text-muted)";
        if (val !== null && val !== undefined) {
          const av = Math.abs(val);
          if (val > 0) {
            bg = `rgba(213, 43, 30, ${Math.min(0.88, 0.1 + av * 0.78).toFixed(2)})`;
          } else {
            bg = `rgba(71, 85, 105, ${Math.min(0.88, 0.1 + av * 0.78).toFixed(2)})`;
          }
          fg = av > 0.45 ? "#FFFFFF" : "var(--text)";
        }
        cells.push(`
          <rect x="${pad + c * cell}" y="${pad + r * cell}" width="${cell - 2}" height="${cell - 2}" fill="${bg}" stroke="var(--line)" stroke-width="0.6"><title>${esc(cols[r])} × ${esc(cols[c])}: ${val === null ? "n/d" : val}</title></rect>
          <text x="${pad + c * cell + (cell - 2) / 2}" y="${pad + r * cell + 22}" text-anchor="middle" fill="${fg}" font-size="8.5" style="font-variant-numeric:tabular-nums;">${val === null ? "—" : val.toFixed(2)}</text>`);
      }
    }
    return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${Math.max(360, w)}px;height:auto;display:block;">${cells.join("")}</svg>`;
  }

  async function loadReports() {
    const qs = st.selectedId ? `?dataset_id=${st.selectedId}` : "";
    const res = await host.api(`/api/p/data_lab/reports${qs}`);
    st.reports = res.reports || [];
    if (st.reports.length && !st.activeMd) {
      st.activeMd = st.reports[0].markdown_report;
    }
  }

  function renderHistSvg(buckets) {
    if (!buckets || !buckets.length) return `<div class="muted">Nessun bucket disponibile.</div>`;
    const maxC = Math.max(1, ...buckets.map((b) => b.count));
    const w = 320;
    const bw = Math.floor((w - 24) / buckets.length) - 4;
    const bars = buckets.map((b, i) => {
      const x = 14 + i * (bw + 4);
      const h = Math.max(3, Math.round((b.count / maxC) * 64));
      const y = 78 - h;
      return `
        <rect x="${x}" y="${y}" width="${bw}" height="${h}" fill="var(--accent)"><title>${esc(b.label)}: ${b.count}</title></rect>
        <text x="${x + bw / 2}" y="${y - 4}" text-anchor="middle" fill="var(--text)" font-size="9" style="font-variant-numeric:tabular-nums;">${b.count}</text>
        <text x="${x + bw / 2}" y="92" text-anchor="middle" fill="var(--text-muted)" font-size="7.5">${esc(b.label.split("–")[0])}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 ${w} 98"><line x1="12" y1="78" x2="${w - 10}" y2="78" stroke="var(--line-strong)" stroke-width="1"/>${bars}</svg>`;
  }

  function renderScatterSvg(corr) {
    if (!corr || !corr.points || !corr.points.length) return `<div class="muted">Seleziona due colonne numeriche diverse.</div>`;
    const xs = corr.points.map((p) => p.x);
    const ys = corr.points.map((p) => p.y);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    const dx = maxX - minX || 1;
    const dy = maxY - minY || 1;
    const dots = corr.points.map((p) => {
      const cx = 26 + Math.round(((p.x - minX) / dx) * 268);
      const cy = 84 - Math.round(((p.y - minY) / dy) * 68);
      return `<circle cx="${cx}" cy="${cy}" r="3" fill="var(--accent)" opacity="0.78"><title>x=${p.x}, y=${p.y}</title></circle>`;
    }).join("");
    return `
      <svg class="svg-chart" viewBox="0 0 310 100">
        <line x1="24" y1="84" x2="298" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
        <line x1="24" y1="14" x2="24" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
        ${dots}
        <text x="24" y="96" fill="var(--text-muted)" font-size="8.5">${minX.toFixed(1)}</text>
        <text x="296" y="96" text-anchor="end" fill="var(--text-muted)" font-size="8.5">${maxX.toFixed(1)}</text>
        <text x="28" y="14" fill="var(--text-muted)" font-size="8.5">${maxY.toFixed(1)}</text>
      </svg>`;
  }

  function renderDatasetTab() {
    return `
      <div class="card">
        <span class="label">Import 1-tap dagli altri plugin</span>
        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:8px;">
          ${st.importable.map((p) => `<button class="btn sm" data-import-pid="${esc(p.id)}">+ ${esc(p.label)}</button>`).join("")}
        </div>
      </div>

      <div class="card">
        <span class="label">Carica CSV locale</span>
        <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap;">
          <input id="dlUploadName" class="input" style="flex:1;min-width:160px;" placeholder="Nome dataset (opzionale)" />
          <input id="dlFileInput" type="file" accept=".csv,.txt,text/csv" style="font-size:12px;" />
          <button class="btn sm primary" id="dlUploadBtn">Carica CSV</button>
        </div>
      </div>

      <div class="card">
        <span class="label">Dataset salvati (${st.datasets.length})</span>
        ${st.datasets.length ? st.datasets.map((d) => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid var(--line);">
            <div>
              <div style="font-weight:700;">${esc(d.name)}</div>
              <div class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;">
                ${d.row_count} righe × ${d.col_count} colonne · <span class="badge" style="font-size:10px;">${esc(d.source_type)}</span> · ${esc(String(d.created_at || "").slice(0, 10))}
              </div>
            </div>
            <div style="display:flex;gap:6px;">
              <button class="btn sm primary" data-open-ds="${d.id}">Profilo</button>
              <button class="btn sm ghost" data-del-ds="${d.id}" title="Elimina">×</button>
            </div>
          </div>`).join("") : `<div class="muted" style="margin-top:8px;">Nessun dataset caricato. Importa subito Benchmark AI o carica un CSV.</div>`}
      </div>`;
  }

  function renderProfileTab() {
    if (!st.datasets.length) {
      return `<div class="card"><div class="muted">Nessun dataset disponibile. Importane uno dalla tab Dataset.</div></div>`;
    }
    const dsSel = `
      <div class="card" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <span class="label" style="margin:0;">Dataset attivo</span>
        <select id="dlSelectDs" class="input" style="max-width:360px;">
          ${st.datasets.map((d) => `<option value="${d.id}" ${d.id === st.selectedId ? "selected" : ""}>${esc(d.name)} (${d.row_count}×${d.col_count})</option>`).join("")}
        </select>
      </div>`;
    if (!st.profileData || !st.profileData.profile) return dsSel + `<div class="card muted">Caricamento profilo...</div>`;
    const p = st.profileData.profile;
    const nums = p.numeric_columns || [];
    const histObj = (p.columns || []).find((c) => c.name === st.histCol);

    return `
      ${dsSel}
      <div class="grid-3" style="gap:8px;margin-bottom:12px;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">RIGHE × COLONNE</div>
          <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;">${p.row_count} × ${p.col_count}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">NUMERICHE</div>
          <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;color:var(--accent-text);">${nums.length}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">NULLI MEDI</div>
          <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;">${p.avg_null_pct}%</div>
        </div>
      </div>

      <div class="card" style="overflow-x:auto;">
        <span class="label">Profilazione Colonne</span>
        <table style="width:100%;border-collapse:collapse;font-size:12px;margin-top:8px;font-variant-numeric:tabular-nums;">
          <thead>
            <tr style="border-bottom:1px solid var(--line-strong);text-align:left;">
              <th style="padding:6px;">Colonna</th>
              <th style="padding:6px;">Tipo</th>
              <th style="padding:6px;">Nulli</th>
              <th style="padding:6px;">Card.</th>
              <th style="padding:6px;">Statistiche / Top valori</th>
            </tr>
          </thead>
          <tbody>
            ${(p.columns || []).map((c) => {
              let detail = "";
              if (c.inferred_type === "numerica") {
                detail = `min ${c.min} · med ${c.median} · media ${c.mean} · max ${c.max} · std ${c.std}`;
              } else if (c.inferred_type === "data") {
                detail = `${c.min || ""} → ${c.max || ""}`;
              } else {
                detail = (c.top_values || []).slice(0, 3).map((t) => `${t.value} (${t.count})`).join(", ") || "—";
              }
              return `
                <tr style="border-bottom:1px solid var(--line);">
                  <td style="padding:6px;font-family:var(--font-mono);font-weight:600;">${esc(c.name)}</td>
                  <td style="padding:6px;"><span class="badge" style="font-size:10px;">${esc(c.inferred_type)}</span></td>
                  <td style="padding:6px;">${c.null_pct}%</td>
                  <td style="padding:6px;">${c.cardinality}</td>
                  <td style="padding:6px;" class="muted">${esc(detail)}</td>
                </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>

      ${nums.length ? `
        <div class="grid-2" style="gap:10px;">
          <div class="card" style="margin:0;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <span class="label" style="margin:0;">Istogramma</span>
              <select id="dlHistCol" class="input" style="max-width:180px;">
                ${nums.map((c) => `<option value="${esc(c)}" ${c === st.histCol ? "selected" : ""}>${esc(c)}</option>`).join("")}
              </select>
            </div>
            ${renderHistSvg(histObj && histObj.histogram)}
          </div>
          <div class="card" style="margin:0;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:8px;flex-wrap:wrap;">
              <span class="label" style="margin:0;">Pearson & Scatter</span>
              <div style="display:flex;gap:4px;">
                <select id="dlCorrX" class="input" style="max-width:120px;">
                  ${nums.map((c) => `<option value="${esc(c)}" ${c === st.corrX ? "selected" : ""}>${esc(c)}</option>`).join("")}
                </select>
                <select id="dlCorrY" class="input" style="max-width:120px;">
                  ${nums.map((c) => `<option value="${esc(c)}" ${c === st.corrY ? "selected" : ""}>${esc(c)}</option>`).join("")}
                </select>
              </div>
            </div>
            ${st.corrRes && st.corrRes.r !== null ? `
              <div style="font-size:12px;margin-bottom:6px;font-variant-numeric:tabular-nums;">
                r = <strong style="color:var(--accent-text);">${st.corrRes.r >= 0 ? "+" : ""}${st.corrRes.r}</strong> (${esc(st.corrRes.strength)} · n=${st.corrRes.n})
              </div>` : ""}
            ${renderScatterSvg(st.corrRes)}
          </div>
        </div>
        ${st.corrMatrix && st.corrMatrix.columns && st.corrMatrix.columns.length >= 2 ? `
          <div class="card" style="margin-top:10px;overflow-x:auto;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <span class="label" style="margin:0;">Matrice di correlazione (Pearson r)</span>
              <button class="btn sm ghost" id="dlCopyMatrixMd">Inserisci matrice nel report .md</button>
            </div>
            ${renderCorrMatrixSvg(st.corrMatrix)}
          </div>` : ""}` : ""}`;
  }

  function renderReportTab() {
    if (!st.selectedId) return `<div class="card muted">Seleziona o importa un dataset prima di generare il report Markdown.</div>`;
    const curDs = st.datasets.find((d) => d.id === st.selectedId);
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <div>
            <span class="label">Report Markdown per GitHub README</span>
            <div class="muted" style="font-size:12px;">Dataset: <strong>${esc(curDs ? curDs.name : "")}</strong></div>
          </div>
          <div style="display:flex;gap:6px;">
            <button class="btn sm primary" id="dlGenRepBtn">Genera & Salva Report</button>
            <button class="btn sm" id="dlCopyMdBtn">Copia MD</button>
            <a class="btn sm ghost" style="text-decoration:none;" href="/api/p/data_lab/datasets/${st.selectedId}/report.md" target="_blank">⬇ Scarica .md</a>
          </div>
        </div>
        ${st.activeMd
          ? `<pre style="margin-top:12px;padding:12px;background:var(--bg-elevated);border:1px solid var(--line);font-family:var(--font-mono);font-size:11.5px;overflow-x:auto;white-space:pre-wrap;">${esc(st.activeMd)}</pre>`
          : `<div class="muted" style="margin-top:10px;">Clicca "Genera & Salva Report" per creare il profilo Markdown pronto per il tuo README.</div>`}
      </div>
      ${st.reports.length ? `
        <div class="card">
          <span class="label">Report salvati (${st.reports.length})</span>
          ${st.reports.map((r) => `
            <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);">
              <div>
                <strong>${esc(r.title)}</strong>
                <div class="muted" style="font-size:11px;">${esc(String(r.created_at || "").slice(0, 16).replace("T", " "))}</div>
              </div>
              <button class="btn sm ghost" data-view-rep="${r.id}">Apri</button>
            </div>`).join("")}
        </div>` : ""}`;
  }

  function renderView() {
    if (st.tab === "dataset") container.innerHTML = renderDatasetTab();
    else if (st.tab === "profilo") container.innerHTML = renderProfileTab();
    else container.innerHTML = renderReportTab();

    container.querySelectorAll("[data-import-pid]").forEach((b) => {
      b.addEventListener("click", async () => {
        const pid = b.dataset.importPid;
        b.disabled = true;
        try {
          const res = await host.api("/api/p/data_lab/datasets/import-plugin", {
            method: "POST",
            body: JSON.stringify({ plugin_id: pid }),
          });
          host.toast(`Importato: ${res.dataset.name}`);
          await fetchDatasets();
          await loadProfile(res.dataset.id);
          setTab("profilo", false);
        } catch (err) {
          host.toast(`Errore import: ${err.message || err}`);
          b.disabled = false;
        }
      });
    });

    const upBtn = container.querySelector("#dlUploadBtn");
    if (upBtn) {
      upBtn.addEventListener("click", async () => {
        const inp = container.querySelector("#dlFileInput");
        const file = inp && inp.files && inp.files[0];
        if (!file) { host.toast("Seleziona un file CSV"); return; }
        const txt = await file.text();
        const customName = (container.querySelector("#dlUploadName").value || "").trim() || file.name.replace(/\.csv$/i, "");
        const res = await host.api("/api/p/data_lab/datasets/upload", {
          method: "POST",
          body: JSON.stringify({ name: customName, csv_text: txt }),
        });
        host.toast(`Caricato: ${res.dataset.name}`);
        await fetchDatasets();
        await loadProfile(res.dataset.id);
        setTab("profilo", false);
      });
    }

    container.querySelectorAll("[data-open-ds]").forEach((b) => {
      b.addEventListener("click", async () => {
        await loadProfile(Number(b.dataset.openDs));
        setTab("profilo", false);
      });
    });

    container.querySelectorAll("[data-del-ds]").forEach((b) => {
      b.addEventListener("click", async () => {
        await host.api(`/api/p/data_lab/datasets/${Number(b.dataset.delDs)}`, { method: "DELETE" });
        host.toast("Dataset eliminato");
        await fetchDatasets();
        if (st.selectedId) await loadProfile(st.selectedId);
        renderView();
      });
    });

    const selDs = container.querySelector("#dlSelectDs");
    if (selDs) selDs.addEventListener("change", async (e) => { await loadProfile(Number(e.target.value)); renderView(); });

    const histSel = container.querySelector("#dlHistCol");
    if (histSel) histSel.addEventListener("change", (e) => { st.histCol = e.target.value; renderView(); });

    const corrX = container.querySelector("#dlCorrX");
    const corrY = container.querySelector("#dlCorrY");
    async function refreshCorr() {
      st.corrX = corrX.value;
      st.corrY = corrY.value;
      if (st.corrX && st.corrY && st.corrX !== st.corrY) {
        st.corrRes = await host.api(`/api/p/data_lab/datasets/${st.selectedId}/correlate?x=${encodeURIComponent(st.corrX)}&y=${encodeURIComponent(st.corrY)}`);
      } else {
        st.corrRes = null;
      }
      renderView();
    }
    if (corrX) corrX.addEventListener("change", refreshCorr);
    if (corrY) corrY.addEventListener("change", refreshCorr);

    const cpMx = container.querySelector("#dlCopyMatrixMd");
    if (cpMx) {
      cpMx.addEventListener("click", async () => {
        if (!st.corrMatrix || !st.corrMatrix.markdown_table) return;
        st.activeMd = (st.activeMd ? st.activeMd + "\n\n" : "") + st.corrMatrix.markdown_table;
        try { await navigator.clipboard.writeText(st.corrMatrix.markdown_table); } catch (_) {}
        host.toast("Matrice aggiunta al report .md (e copiata)");
      });
    }

    const genBtn = container.querySelector("#dlGenRepBtn");
    if (genBtn) {
      genBtn.addEventListener("click", async () => {
        const res = await host.api(`/api/p/data_lab/datasets/${st.selectedId}/report`, { method: "POST", body: "{}" });
        st.activeMd = res.report.markdown_report;
        host.toast("Report MD generato e salvato");
        await loadReports();
        renderView();
      });
    }

    const copyBtn = container.querySelector("#dlCopyMdBtn");
    if (copyBtn) {
      copyBtn.addEventListener("click", async () => {
        if (!st.activeMd) { host.toast("Genera prima un report"); return; }
        await navigator.clipboard.writeText(st.activeMd);
        host.toast("Markdown copiato negli appunti");
      });
    }

    container.querySelectorAll("[data-view-rep]").forEach((b) => {
      b.addEventListener("click", () => {
        const rep = st.reports.find((r) => r.id === Number(b.dataset.viewRep));
        if (rep) { st.activeMd = rep.markdown_report; renderView(); }
      });
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "dataset";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    (async () => {
      if (st.tab === "profilo" && st.selectedId && (!st.profileData || st.profileData.dataset.id !== st.selectedId)) {
        await loadProfile(st.selectedId);
      }
      if (st.tab === "report") {
        await loadReports();
      }
      renderView();
      window.scrollTo(0, 0);
    })();
  }

  host.setHeaderAction(``);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchDatasets();
  if (st.tab === "profilo" && st.selectedId) await loadProfile(st.selectedId);
  if (st.tab === "report") await loadReports();
  renderView();
}
