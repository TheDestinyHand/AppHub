// Sub-app a schermo intero: Portfolio GitHub (Panoramica + 4 Grafici SVG · Repo · Da rifinire)
export async function mount(container, host) {
  const TABS = [
    { id: "panoramica", label: "Panoramica" },
    { id: "repo", label: "Repo" },
    { id: "da_rifinire", label: "Da rifinire" },
    { id: "seguiti", label: "Seguiti" },
    { id: "scopri", label: "Scopri" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "panoramica",
    catFilter: "tutte",
    folFilter: "tutti",
    data: null,
    analytics: null,
    followed: [],
    suggested: [],
    prefs: [],
    syncing: false,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function doSync() {
    if (st.syncing) return;
    st.syncing = true;
    updateHeader();
    try {
      const userInput = container.querySelector("#ghUser");
      const username = (userInput ? userInput.value.trim() : "") || (st.data && st.data.username) || "";
      const res = await host.api("/api/p/github_portfolio/sync", {
        method: "POST",
        body: JSON.stringify({ username }),
      });
      host.toast(`Sincronizzati ${res.synced} repo`);
      await fetchAndRender();
    } catch (e) {
      host.toast(e.message, 3500);
    } finally {
      st.syncing = false;
      updateHeader();
    }
  }

  function updateHeader() {
    host.setHeaderAction(
      `<button class="btn sm primary" ${st.syncing ? "disabled" : ""}>${st.syncing ? "⏳ Sync…" : "↻ Sync"}</button>`,
      doSync
    );
  }

  function renderHeatmapSvg(days) {
    if (!days || !days.length) return `<div class="muted">Nessun dato attività.</div>`;
    const cells = days.map((d, i) => {
      const col = Math.floor(i / 7);
      const row = i % 7;
      const x = col * 14 + 2;
      const y = row * 14 + 2;
      const c = Number(d.count || 0);
      const fill = c === 0 ? "var(--bg-elevated)" : (c === 1 ? "var(--accent-soft)" : "var(--accent)");
      return `<rect x="${x}" y="${y}" width="11" height="11" rx="1" fill="${fill}" stroke="var(--line)" stroke-width="0.6"><title>${esc(d.date)}: ${c}</title></rect>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 228 102">${cells}</svg>`;
  }

  function renderScoreBarsSvg(bars) {
    if (!bars || !bars.length) return `<div class="muted">Sincronizza i repo per vedere gli score.</div>`;
    const list = bars.slice(0, 12);
    const rows = list.map((b, i) => {
      const y = i * 22 + 4;
      const w = Math.max(3, Math.round((b.score / 100) * 130));
      const fill = b.score >= 80 ? "var(--ok)" : (b.score >= 50 ? "var(--warn)" : "var(--accent)");
      return `
        <a href="${esc(b.html_url)}" target="_blank" rel="noopener">
          <text x="0" y="${y + 11}" fill="var(--text-muted)" font-size="10">${esc(b.name.slice(0, 16))}</text>
          <rect x="102" y="${y}" width="${w}" height="11" rx="1" fill="${fill}"/>
          <text x="${108 + w}" y="${y + 11}" fill="var(--text)" font-size="10" style="font-variant-numeric:tabular-nums;">${b.score}</text>
        </a>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 270 ${list.length * 22 + 6}">${rows}</svg>`;
  }

  function renderDistBarsSvg(mapObj) {
    const entries = Object.entries(mapObj || {});
    if (!entries.length) return `<div class="muted">Nessun dato.</div>`;
    const maxV = Math.max(1, ...entries.map(([, v]) => Number(v)));
    const rows = entries.map(([k, v], i) => {
      const y = i * 22 + 4;
      const w = v > 0 ? Math.max(4, Math.round((v / maxV) * 125)) : 2;
      const fill = v === 0 && k !== "Altro" ? "var(--warn)" : "var(--accent)";
      return `
        <text x="0" y="${y + 11}" fill="var(--text-muted)" font-size="10">${esc(k.slice(0, 17))}</text>
        <rect x="110" y="${y}" width="${w}" height="11" rx="1" fill="${fill}" opacity="${v === 0 ? "0.35" : "0.95"}"/>
        <text x="${116 + w}" y="${y + 11}" fill="var(--text)" font-size="10" style="font-variant-numeric:tabular-nums;">${v}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 270 ${entries.length * 22 + 6}">${rows}</svg>`;
  }

  function renderMonthlyTrendSvg(months) {
    if (!months || !months.length) return `<div class="muted">Nessun dato mensile.</div>`;
    const maxV = Math.max(1, ...months.map((m) => Number(m.count || 0)));
    const bars = months.map((m, i) => {
      const x = i * 42 + 12;
      const h = Math.max(3, Math.round((Number(m.count || 0) / maxV) * 48));
      const y = 60 - h;
      return `
        <rect x="${x}" y="${y}" width="24" height="${h}" rx="1" fill="var(--accent)"/>
        <text x="${x + 12}" y="${y - 4}" text-anchor="middle" fill="var(--text)" font-size="9" style="font-variant-numeric:tabular-nums;">${m.count}</text>
        <text x="${x + 12}" y="74" text-anchor="middle" fill="var(--text-muted)" font-size="9">${esc(m.month.slice(5))}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 264 82">${bars}</svg>`;
  }

  function renderRepoCard(r) {
    return `
      <div class="list-item">
        <div class="card-badges" style="margin-bottom:4px;">
          <span class="badge ${r.readiness_score >= 80 ? "ok" : (r.readiness_score >= 50 ? "warn" : "danger")}">${r.readiness_score}/100</span>
          <span class="badge utile">${esc(r.category)}</span>
          ${r.language ? `<span class="badge">${esc(r.language)}</span>` : ""}
        </div>
        <strong><a class="card-link" href="${esc(r.html_url)}" target="_blank" rel="noopener">${esc(r.name)}</a></strong>
        ${r.description ? `<div class="muted" style="margin:3px 0;">${esc(r.description)}</div>` : ""}
        ${(r.missing_actions || []).length
          ? `<div style="margin:5px 0;font-size:12px;color:var(--warn);">${r.missing_actions.map((m) => `<div>• ${esc(m)}</div>`).join("")}</div>`
          : `<div style="font-size:12px;color:var(--ok);margin:4px 0;">Pronto per il portfolio.</div>`}
        <div class="row" style="margin-top:6px;">
          <button class="btn sm" data-gh-imp="${esc(r.full_name)}" data-pin="0">Collega a Progetti</button>
          <button class="btn sm ok" data-gh-imp="${esc(r.full_name)}" data-pin="1">Piatto di oggi</button>
        </div>
      </div>`;
  }

  function bindRepoActions() {
    container.querySelectorAll("[data-gh-imp]").forEach((b) => {
      b.addEventListener("click", async () => {
        const full_name = b.dataset.ghImp;
        const pin_today = b.dataset.pin === "1";
        await host.api("/api/p/github_portfolio/import-active", {
          method: "POST",
          body: JSON.stringify({ full_name, pin_today }),
        });
        host.toast(pin_today ? "Impostato come Piatto principale di oggi" : "Collegato a Progetti Attivi");
      });
    });
  }

  function renderView() {
    const data = st.data;
    const an = st.analytics || {};
    if (!data) {
      container.innerHTML = `<div class="panel"><div class="muted">Caricamento Portfolio GitHub…</div></div>`;
      return;
    }
    const cats = Object.entries(data.categories || {});
    const repos = data.repos || [];
    const needsPolish = repos.filter((r) => (r.missing_actions || []).length > 0 || (r.readiness_score || 0) < 80);

    if (st.tab === "panoramica") {
      container.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Stato Portfolio</h3>
            <div style="font-size:22px;font-weight:700;margin:4px 0;font-variant-numeric:tabular-nums;">${data.total_repos} repository</div>
            <div class="muted">
              ${data.needs_polish} da rifinire${data.last_sync_at ? ` · ultimo sync ${esc(data.last_sync_at.slice(0, 16).replace("T", " "))}` : ""}
            </div>
            <div style="margin-top:12px;">
              <div class="muted" style="margin-bottom:6px;font-weight:700;">HEATMAP ATTIVITÀ (16 SETTIMANE)</div>
              ${renderHeatmapSvg(an.heatmap_16w)}
            </div>
          </div>

          <div class="panel">
            <h3>Configurazione GitHub</h3>
            <div class="row">
              <input id="ghUser" type="text" data-no-voice="true" placeholder="Username GitHub" value="${esc(data.username || "")}">
            </div>
            <div class="row">
              <input id="ghTok" type="password" data-no-voice="true" placeholder="${data.has_token ? "Token salvato (lascia vuoto per mantenerlo)" : "Token read-only opzionale"}">
              <button id="ghSaveCfg" class="btn sm primary" style="flex:0 0 90px;">Salva</button>
            </div>
            <div style="margin-top:12px;">
              <div class="muted" style="margin-bottom:6px;font-weight:700;">TREND ULTIMI 6 MESI</div>
              ${renderMonthlyTrendSvg(an.monthly_trend_6m)}
            </div>
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Score Prontezza (dal più basso)</h3>
            ${renderScoreBarsSvg(an.readiness_bars)}
          </div>
          <div class="panel">
            <h3>Categorie &amp; Linguaggi</h3>
            ${renderDistBarsSvg(an.categories)}
            <div style="margin-top:10px;border-top:var(--border);padding-top:8px;">
              ${renderDistBarsSvg(an.languages)}
            </div>
          </div>
        </div>
      `;
      container.querySelector("#ghSaveCfg").addEventListener("click", async () => {
        const username = container.querySelector("#ghUser").value.trim();
        const token = container.querySelector("#ghTok").value.trim();
        const payload = { username };
        if (token) payload.token = token;
        await host.api("/api/p/github_portfolio/config", { method: "POST", body: JSON.stringify(payload) });
        host.toast("Configurazione GitHub salvata");
        await fetchAndRender();
      });
      return;
    }

    if (st.tab === "repo") {
      const catNames = ["tutte", ...cats.map(([k]) => k)];
      const filtered = st.catFilter === "tutte" ? repos : repos.filter((r) => r.category === st.catFilter);
      container.innerHTML = `
        <div class="panel">
          <h3>Tutti i repository (${filtered.length})</h3>
          <div class="chip-tabs" style="margin-top:6px;">
            ${catNames.map((c) => `<button class="chip-tab ${st.catFilter === c ? "active" : ""}" data-cat="${esc(c)}">${esc(c)}</button>`).join("")}
          </div>
          ${filtered.length ? filtered.map(renderRepoCard).join("") : `<div class="muted">Nessun repository in questa categoria.</div>`}
        </div>`;
      container.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", () => { st.catFilter = b.dataset.cat; renderView(); }));
      bindRepoActions();
      return;
    }

    if (st.tab === "da_rifinire") {
      container.innerHTML = `
        <div class="panel">
          <h3>Da rifinire (${needsPolish.length})</h3>
          ${needsPolish.length ? needsPolish.map(renderRepoCard).join("") : `<div class="muted">Nessun repository incompleto trovato.</div>`}
        </div>`;
      bindRepoActions();
      return;
    }

    if (st.tab === "seguiti") {
      const flist = st.folFilter === "tutti" ? st.followed : st.followed.filter((x) => x.source === st.folFilter);
      container.innerHTML = `
        <div class="panel">
          <h3>Seguiti &amp; Starred (${flist.length})</h3>
          <div class="chip-tabs" style="margin-top:6px;">
            ${[["tutti", "Tutti"], ["starred", "Starred"], ["following", "Following"]].map(([k, l]) =>
              `<button class="chip-tab ${st.folFilter === k ? "active" : ""}" data-folf="${k}">${l}</button>`
            ).join("")}
          </div>
          ${flist.length ? flist.map((r) => `
            <div class="list-item">
              <div class="card-badges" style="margin-bottom:3px;">
                <span class="badge utile">${esc(r.source)}</span>
                ${r.language ? `<span class="badge">${esc(r.language)}</span>` : ""}
                <span class="badge">★ ${r.stars}</span>
              </div>
              <strong><a class="card-link" href="${esc(r.html_url)}" target="_blank" rel="noopener">${esc(r.full_name)}</a></strong>
              ${r.description ? `<div class="muted" style="margin-top:2px;">${esc(r.description)}</div>` : ""}
            </div>`).join("") : `<div class="muted">Premi "↻ Sync" in alto per scaricare i tuoi repo starred e following.</div>`}
        </div>`;
      container.querySelectorAll("[data-folf]").forEach((b) => b.addEventListener("click", () => { st.folFilter = b.dataset.folf; renderView(); }));
      return;
    }

    // Tab "scopri"
    container.innerHTML = `
      <div class="panel">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <h3 style="margin:0;">Discovery Giornaliera (${st.suggested.length})</h3>
          <button id="ghDiscoverBtn" class="btn sm primary">↻ Cerca nuovi ora</button>
        </div>
        <div style="margin-top:10px;">
          <div class="muted" style="font-size:11px;margin-bottom:4px;">COSA INFLUENZA I TUOI CONSIGLI (pesi appresi):</div>
          <div class="card-badges">
            ${st.prefs.slice(0, 10).map((p) => `<span class="badge ${p.weight >= 2 ? "utile" : ""}">${esc(p.term)}: ${p.weight}</span>`).join("")}
          </div>
        </div>
      </div>

      <div class="panel">
        <h3>Repository consigliati</h3>
        ${st.suggested.length ? st.suggested.map((s) => `
          <div class="list-item">
            <div class="card-badges" style="margin-bottom:4px;">
              ${s.language ? `<span class="badge utile">${esc(s.language)}</span>` : ""}
              <span class="badge">★ ${s.stars}</span>
              ${s.status === "saved" ? `<span class="badge ok">Salvato</span>` : ""}
              ${s.rating === 1 ? `<span class="badge ok">👍 Piaciuto</span>` : ""}
            </div>
            <strong><a class="card-link" href="${esc(s.html_url)}" target="_blank" rel="noopener">${esc(s.full_name)}</a></strong>
            ${s.description ? `<div class="muted" style="margin:2px 0;">${esc(s.description)}</div>` : ""}
            <div style="font-size:12px;color:var(--text-muted);margin:4px 0;">${esc(s.reason_it)}</div>
            <div class="row" style="margin-top:6px;">
              <button class="btn sm ok" data-srate="${esc(s.id)}" data-val="1">👍 Mi piace</button>
              <button class="btn sm danger" data-srate="${esc(s.id)}" data-val="-1">👎 Non fa per me</button>
              ${s.rating ? `<button class="btn sm ghost" data-srate="${esc(s.id)}" data-val="0">× Togli voto</button>` : ""}
              <button class="btn sm" data-ssave="${esc(s.id)}">★ Salva</button>
            </div>
          </div>`).join("") : `<div class="muted">Premi "↻ Cerca nuovi ora" per scoprire repo in linea col tuo stack.</div>`}
      </div>`;

    container.querySelector("#ghDiscoverBtn").addEventListener("click", async () => {
      const res = await host.api("/api/p/github_portfolio/discover", { method: "POST", body: "{}" });
      host.toast(`Trovati ${res.added || 0} nuovi repository`);
      await fetchAndRender();
    });
    container.querySelectorAll("[data-srate]").forEach((b) => {
      b.addEventListener("click", async () => {
        const val = Number(b.dataset.val);
        await host.api(`/api/p/github_portfolio/suggested/${encodeURIComponent(b.dataset.srate)}/rate`, {
          method: "POST",
          body: JSON.stringify({ rating: val === 0 ? null : val }),
        });
        host.toast(val === 1 ? "Feedback positivo registrato (pesi aggiornati)" : (val === -1 ? "Nascosto (pesi aggiornati)" : "Voto rimosso"));
        await fetchAndRender();
      });
    });
    container.querySelectorAll("[data-ssave]").forEach((b) => {
      b.addEventListener("click", async () => {
        await host.api(`/api/p/github_portfolio/suggested/${encodeURIComponent(b.dataset.ssave)}/rate`, {
          method: "POST",
          body: JSON.stringify({ rating: 1, save: true }),
        });
        host.toast("Salvato nei preferiti Discovery");
        await fetchAndRender();
      });
    });
  }

  async function fetchAndRender() {
    container.innerHTML = `<div class="panel"><div class="muted">Caricamento Portfolio GitHub…</div></div>`;
    try {
      const [s, a, f, sg] = await Promise.all([
        host.api("/api/p/github_portfolio/state"),
        host.api("/api/p/github_portfolio/analytics").catch(() => null),
        host.api("/api/p/github_portfolio/followed").catch(() => ({ followed: [] })),
        host.api("/api/p/github_portfolio/suggested").catch(() => ({ suggested: [], preferences: [] })),
      ]);
      st.data = s;
      st.analytics = a;
      st.followed = f.followed || [];
      st.suggested = sg.suggested || [];
      st.prefs = sg.preferences || [];
      renderView();
    } catch (e) {
      container.innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">${esc(e.message)}</div></div>`;
    }
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "panoramica";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    renderView();
    window.scrollTo(0, 0);
  }

  updateHeader();
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchAndRender();
}
