// Sub-app a schermo intero: Benchmark AI (KPI P50/P90/P95 · Scatter · Istogramma · Confronto Delta · Run & Tag)
export async function mount(container, host) {
  const TABS = [
    { id: "panoramica", label: "Panoramica" },
    { id: "runs", label: "Run & Tag" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "panoramica",
    modelFilter: "",
    tagFilter: "",
    cmpA: "",
    cmpB: "",
    analytics: null,
    runsData: null,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function fetchAll() {
    const qs = new URLSearchParams();
    if (st.modelFilter) qs.set("model", st.modelFilter);
    if (st.tagFilter) qs.set("tag", st.tagFilter);
    const [an, rd] = await Promise.all([
      host.api("/api/p/benchmark_ai/analytics"),
      host.api(`/api/p/benchmark_ai/runs?${qs.toString()}`),
    ]);
    st.analytics = an;
    st.runsData = rd;
    const grp = [...(an.by_model || []).map((x) => `M:${x.model}`), ...(an.by_tag || []).map((x) => `T:${x.tag}`)];
    if (!st.cmpA && grp.length >= 1) st.cmpA = grp[0];
    if (!st.cmpB && grp.length >= 2) st.cmpB = grp[1];
  }

  function renderTrendSvg(trend, key, label, color) {
    if (!trend || !trend.length) return `<div class="muted">Nessun dato per ${label}.</div>`;
    const vals = trend.map((t) => Number(t[key] || 0));
    const maxV = Math.max(1, ...vals);
    const step = trend.length > 1 ? 232 / (trend.length - 1) : 0;
    const pts = trend.map((t, i) => `${16 + i * step},${74 - Math.round((Number(t[key] || 0) / maxV) * 58)}`).join(" ");
    const latest = vals[vals.length - 1];
    return `
      <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;font-variant-numeric:tabular-nums;">
        <span class="muted">${label}</span><b>ultimo: ${latest} t/s (max ${maxV})</b>
      </div>
      <svg class="svg-chart" viewBox="0 0 264 84">
        <line x1="14" y1="74" x2="252" y2="74" stroke="var(--line-strong)" stroke-width="1"/>
        <polyline fill="none" stroke="${color}" stroke-width="2.2" points="${pts}"/>
      </svg>`;
  }

  function renderScatterSvg(points) {
    if (!points || !points.length) return `<div class="muted">Nessun dato per scatter prompt vs prefill.</div>`;
    const maxX = Math.max(100, ...points.map((p) => p.prompt_tokens));
    const maxY = Math.max(10, ...points.map((p) => p.prefill_tps));
    const dots = points.map((p) => {
      const x = 22 + Math.round((p.prompt_tokens / maxX) * 224);
      const y = 78 - Math.round((p.prefill_tps / maxY) * 62);
      return `<circle cx="${x}" cy="${y}" r="3" fill="var(--accent)" opacity="0.78"><title>${p.prompt_tokens} tok → ${p.prefill_tps} t/s</title></circle>`;
    }).join("");
    return `
      <svg class="svg-chart" viewBox="0 0 264 94">
        <line x1="20" y1="78" x2="250" y2="78" stroke="var(--line-strong)" stroke-width="1"/>
        <line x1="20" y1="14" x2="20" y2="78" stroke="var(--line-strong)" stroke-width="1"/>
        ${dots}
        <text x="20" y="90" fill="var(--text-muted)" font-size="9">0 tok</text>
        <text x="248" y="90" text-anchor="end" fill="var(--text-muted)" font-size="9">${maxX} tok</text>
        <text x="24" y="14" fill="var(--text-muted)" font-size="9">${maxY} t/s</text>
      </svg>`;
  }

  function renderHistSvg(buckets) {
    if (!buckets || !buckets.length) return `<div class="muted">Nessun dato distribuzione.</div>`;
    const maxC = Math.max(1, ...buckets.map((b) => b.count));
    const bars = buckets.map((b, i) => {
      const x = i * 42 + 12;
      const h = Math.max(3, Math.round((b.count / maxC) * 50));
      const y = 64 - h;
      return `
        <rect x="${x}" y="${y}" width="26" height="${h}" rx="1" fill="var(--accent)"/>
        <text x="${x + 13}" y="${y - 4}" text-anchor="middle" fill="var(--text)" font-size="9" style="font-variant-numeric:tabular-nums;">${b.count}</text>
        <text x="${x + 13}" y="78" text-anchor="middle" fill="var(--text-muted)" font-size="8">${esc(b.label)}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 266 86">${bars}</svg>`;
  }

  function lookupGroup(an, key) {
    if (!key) return null;
    if (key.startsWith("M:")) return (an.by_model || []).find((x) => x.model === key.slice(2));
    if (key.startsWith("T:")) return (an.by_tag || []).find((x) => x.tag === key.slice(2));
    return null;
  }

  function renderView() {
    const an = st.analytics || { total_runs: 0, decode: {}, prefill: {}, duration: {}, trend: [], by_model: [], by_tag: [], dataset_quality: {} };
    const rd = st.runsData || { runs: [], models: [], tags: [] };

    if (st.tab === "panoramica") {
      const grpOpts = [
        ...(an.by_model || []).map((x) => ({ k: `M:${x.model}`, lbl: `Modello: ${x.model}` })),
        ...(an.by_tag || []).map((x) => ({ k: `T:${x.tag}`, lbl: `Tag: ${x.tag}` })),
      ];
      const gA = lookupGroup(an, st.cmpA);
      const gB = lookupGroup(an, st.cmpB);
      const deltaDec = gA && gB && gA.decode_mean > 0 ? Math.round(((gB.decode_mean - gA.decode_mean) / gA.decode_mean) * 1000) / 10 : null;
      const dq = an.dataset_quality || {};

      container.innerHTML = `
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:12px;">
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">DECODE P50 / P90 / P95</div>
            <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;color:var(--accent-text);">${an.decode.p50 || 0} <span style="font-size:12px;color:var(--text-muted);">t/s</span></div>
            <div class="muted">P90: ${an.decode.p90 || 0} · P95: ${an.decode.p95 || 0}</div>
          </div>
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">PREFILL P50 / P90</div>
            <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;">${an.prefill.p50 || 0} <span style="font-size:12px;color:var(--text-muted);">t/s</span></div>
            <div class="muted">P90: ${an.prefill.p90 || 0} · Ratio P/D: ${an.prefill_decode_ratio || 0}×</div>
          </div>
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">STIMA 1.000 TOKEN</div>
            <div style="font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;">${an.est_sec_per_1k_tokens || 0}s</div>
            <div class="muted">Tot token: ${((an.total_prompt_tokens || 0) + (an.total_output_tokens || 0)).toLocaleString("it-IT")}</div>
          </div>
          <div class="panel" style="margin:0;">
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;">RUN VELOCE / LENTO</div>
            <div style="font-size:14px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:4px;">
              ▲ ${an.fastest_run ? an.fastest_run.decode_tps : 0} · ▼ ${an.slowest_run ? an.slowest_run.decode_tps : 0} t/s
            </div>
            <div class="muted">${an.total_runs} run · med. ${an.duration.median || 0}s</div>
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Scatter: prompt_tokens vs prefill_tps</h3>
            ${renderScatterSvg(an.scatter_prefill)}
          </div>
          <div class="panel">
            <h3>Distribuzione decode_tps (t/s)</h3>
            ${renderHistSvg(an.decode_histogram)}
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Trend Decode (t/s)</h3>
            ${renderTrendSvg(an.trend, "decode_tps", "Decode ultimi 40 run", "var(--accent)")}
          </div>
          <div class="panel">
            <h3>Trend Prefill (t/s)</h3>
            ${renderTrendSvg(an.trend, "prefill_tps", "Prefill ultimi 40 run", "var(--ok)")}
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Confronto diretto A vs B</h3>
            ${grpOpts.length >= 2 ? `
              <div class="row">
                <select id="cmpASel">${grpOpts.map((o) => `<option value="${esc(o.k)}" ${st.cmpA === o.k ? "selected" : ""}>${esc(o.lbl)}</option>`).join("")}</select>
                <select id="cmpBSel">${grpOpts.map((o) => `<option value="${esc(o.k)}" ${st.cmpB === o.k ? "selected" : ""}>${esc(o.lbl)}</option>`).join("")}</select>
              </div>
              ${gA && gB ? `
                <div style="margin-top:10px;font-size:13px;font-variant-numeric:tabular-nums;">
                  <div>A: <b>${gA.decode_mean} t/s</b> dec · ${gA.prefill_mean} t/s pre (${gA.runs} run)</div>
                  <div>B: <b>${gB.decode_mean} t/s</b> dec · ${gB.prefill_mean} t/s pre (${gB.runs} run)</div>
                  ${deltaDec != null ? `<div class="badge ${deltaDec >= 0 ? "ok" : "danger"}" style="margin-top:6px;">Delta B vs A: ${deltaDec >= 0 ? "+" : ""}${deltaDec}%</div>` : ""}
                </div>` : ""}` : `<div class="muted">Servono almeno 2 modelli o tag per il confronto side-by-side.</div>`}
          </div>

          <div class="panel">
            <h3>Qualità Dataset &amp; Snippet DuckDB</h3>
            <div class="muted">
              Record completi: <b>${dq.complete_rows || 0}/${dq.total_rows || 0}</b> · Incompleti: ${dq.incomplete_rows || 0}<br>
              Intervallo: ${esc(dq.date_min || "-")} → ${esc(dq.date_max || "-")}
            </div>
            <button id="copyDuckSnippetBtn" class="btn sm primary" style="margin-top:10px;">Copia snippet DuckDB / Python</button>
          </div>
        </div>`;

      const selA = container.querySelector("#cmpASel");
      const selB = container.querySelector("#cmpBSel");
      if (selA) selA.addEventListener("change", (e) => { st.cmpA = e.target.value; renderView(); });
      if (selB) selB.addEventListener("change", (e) => { st.cmpB = e.target.value; renderView(); });
      container.querySelector("#copyDuckSnippetBtn").addEventListener("click", async () => {
        const snippet = `import duckdb\ncon = duckdb.connect()\nprint(con.sql("SELECT model_name, COUNT(*) n, MEDIAN(decode_tps) p50_dec, QUANTILE_CONT(decode_tps, 0.9) p90_dec, MEDIAN(prefill_tps) p50_pre FROM read_csv_auto('benchmark_ai_dataset.csv') GROUP BY 1").df())`;
        try {
          await navigator.clipboard.writeText(snippet);
          host.toast("Snippet DuckDB/Python copiato");
        } catch (_) {
          prompt("Copia snippet:", snippet);
        }
      });
      return;
    }

    container.innerHTML = `
      <div class="panel">
        <h3>Filtri Run (${rd.total || 0})</h3>
        <div class="row">
          <select id="bmModFilt">
            <option value="">Tutti i modelli</option>
            ${(rd.models || []).map((m) => `<option value="${esc(m)}" ${st.modelFilter === m ? "selected" : ""}>${esc(m)}</option>`).join("")}
          </select>
          <select id="bmTagFilt" style="max-width:180px;">
            <option value="">Tutti i tag</option>
            ${(rd.tags || []).map((t) => `<option value="${esc(t)}" ${st.tagFilter === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
          </select>
        </div>
      </div>

      <div class="panel">
        <h3>Ultimi Run</h3>
        ${(rd.runs || []).slice(0, 40).map((r) => `
          <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div>
              <div class="card-badges" style="margin-bottom:3px;">
                <span class="badge utile">${r.decode_tps} t/s dec</span>
                <span class="badge">${r.prefill_tps} t/s pre</span>
                <span class="badge">${r.duration_sec}s</span>
                ${r.tag ? `<span class="badge ok">${esc(r.tag)}</span>` : ""}
              </div>
              <strong>${esc(r.model_name)} <span class="muted">(${esc(r.task)})</span></strong>
              <span class="muted">${esc(String(r.created_at || "").slice(0, 16).replace("T", " "))} · RAM libera: ${r.free_ram_gb} GB ${r.notes ? `· ${esc(r.notes)}` : ""}</span>
            </div>
            ${r.id > 0 ? `<button class="btn sm" data-tag-run="${r.id}" data-cur-tag="${esc(r.tag || "")}" data-cur-note="${esc(r.notes || "")}">Tag / Nota</button>` : ""}
          </div>`).join("") || `<div class="muted">Nessun run trovato.</div>`}
      </div>`;

    container.querySelector("#bmModFilt").addEventListener("change", async (e) => { st.modelFilter = e.target.value; await fetchAll(); renderView(); });
    container.querySelector("#bmTagFilt").addEventListener("change", async (e) => { st.tagFilter = e.target.value; await fetchAll(); renderView(); });
    container.querySelectorAll("[data-tag-run]").forEach((b) => {
      b.addEventListener("click", async () => {
        const tag = prompt("Tag driver/versione (es. driver_arc_6325):", b.dataset.curTag || "");
        if (tag === null) return;
        const notes = prompt("Nota flag/quantizzazione (opzionale):", b.dataset.curNote || "") || "";
        await host.api("/api/p/benchmark_ai/runs/note", {
          method: "POST",
          body: JSON.stringify({ run_id: Number(b.dataset.tagRun), tag, notes }),
        });
        host.toast("Annotazione salvata");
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

  host.setHeaderAction(`<a class="btn sm ghost" style="text-decoration:none;" href="/api/p/benchmark_ai/export.csv" target="_blank">⬇ Dataset CSV</a>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchAll();
  renderView();
}
