// Sub-app a schermo intero: Backlog Giochi (Scopri · Libreria · Dati & Grafici · Aggiungi)
export async function mount(container, host) {
  const TABS = [
    { id: "scopri", label: "Scopri" },
    { id: "libreria", label: "Libreria" },
    { id: "dati", label: "Dati & Grafici" },
    { id: "aggiungi", label: "Aggiungi" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const PLATFORMS = ["PC", "Switch", "PS5", "Xbox", "Steam Deck", "Mobile", "Retro", "Altro"];
  const MOOD_CHIPS = ["Partita da 30 min", "Indie rilassante", "Co-op", "Sfida", "Narrativo", "Puzzle"];
  const STATUS_LABELS = { backlog: "Backlog", playing: "In corso", paused: "In pausa", finished: "Finito", dropped: "Abbandonato" };

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "scopri",
    recPlatform: "",
    recMood: "",
    recMaxH: "",
    recIncludeNew: true,
    recExcluded: [],
    recData: null,
    recLoading: false,
    games: [],
    filtStatus: "",
    filtPlat: "",
    filtSearch: "",
    openSessionId: null,
    editGameId: null,
    analytics: null,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function loadGames() {
    const qs = new URLSearchParams();
    if (st.filtStatus) qs.set("status", st.filtStatus);
    if (st.filtPlat) qs.set("platform", st.filtPlat);
    if (st.filtSearch) qs.set("q", st.filtSearch);
    const res = await host.api(`/api/p/backlog_giochi/games?${qs.toString()}`);
    st.games = res.games || [];
  }

  async function loadAnalytics() {
    st.analytics = await host.api("/api/p/backlog_giochi/analytics");
  }

  async function runRecommend(appendExclude = false) {
    if (!appendExclude) st.recExcluded = [];
    else if (st.recData) {
      const prev = [...(st.recData.backlog_picks || []), ...(st.recData.discoveries || [])].map((x) => x.title);
      st.recExcluded = Array.from(new Set([...st.recExcluded, ...prev]));
    }
    st.recLoading = true;
    render();
    try {
      const startRes = await host.api("/api/p/backlog_giochi/recommend/start", {
        method: "POST",
        body: JSON.stringify({
          platform: st.recPlatform,
          mood_override: st.recMood,
          max_hours: st.recMaxH ? Number(st.recMaxH) : null,
          include_new: st.recIncludeNew,
          exclude_titles: st.recExcluded,
        }),
      });
      const jid = startRes && startRes.job_id;
      if (jid) {
        try { localStorage.setItem("bg_rec_job_id", jid); } catch (_) {}
        for (let i = 0; i < 40; i++) {
          await new Promise((r) => setTimeout(r, 350));
          const sr = await host.api(`/api/p/backlog_giochi/recommend/status?job_id=${encodeURIComponent(jid)}`);
          const job = sr && sr.job;
          if (!job) break;
          if (job.status === "done" && job.result) {
            st.recData = job.result;
            try { localStorage.removeItem("bg_rec_job_id"); } catch (_) {}
            break;
          }
          if (job.status === "failed") {
            host.toast(`Errore suggerimenti: ${job.error || "failed"}`);
            try { localStorage.removeItem("bg_rec_job_id"); } catch (_) {}
            break;
          }
        }
      }
    } catch (err) {
      host.toast(`Errore suggerimenti: ${err.message || err}`);
    } finally {
      st.recLoading = false;
      if (st.tab === "scopri") render();
    }
  }

  function renderStars(gid, rating) {
    const r = Number(rating || 0);
    const stars = [1, 2, 3, 4, 5].map((n) => `
      <button type="button" class="mai-star-btn ${n <= r ? "is-on" : ""}" data-rate-id="${gid}" data-rate-val="${n === r ? 0 : n}"
        title="${n === r ? "Clicca per azzerare" : `${n}/5 stelle`}">★</button>`).join("");
    const clearBtn = r > 0 ? `<button type="button" class="mai-rating-clear" data-rate-id="${gid}" data-rate-val="0">× Azzera voto</button>` : "";
    return `<div class="mai-rating-bar"><span class="mai-stars">${stars}</span>${clearBtn}</div>`;
  }

  function renderScopri() {
    const picks = (st.recData && st.recData.backlog_picks) || [];
    const discs = (st.recData && st.recData.discoveries) || [];

    const card = (p, isNew) => `
      <div style="padding:10px;border:var(--border);background:var(--bg-elevated);margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div>
            <strong>${esc(p.title)}</strong>
            <span class="badge" style="font-size:10px;margin-left:4px;">${esc(p.platform)}</span>
            ${p.is_auto_fresh ? `<span class="badge" style="font-size:9px;margin-left:4px;border-color:var(--accent);color:var(--accent-text);">NUOVO</span>` : ""}
            ${p.is_coop ? `<span class="badge" style="font-size:10px;">CO-OP</span>` : ""}
            <div class="muted" style="font-size:11.5px;margin-top:2px;font-variant-numeric:tabular-nums;">
              ${(p.genres || []).join(" · ")} ${p.hltb_main_hours ? `· ~${p.hltb_main_hours}h` : ""}
            </div>
          </div>
          <div style="display:flex;gap:4px;">
            <button class="btn sm ghost" data-fb-log="${p.log_id}" data-fb-val="1">👍</button>
            <button class="btn sm ghost" data-fb-log="${p.log_id}" data-fb-val="-1">👎</button>
          </div>
        </div>
        ${p.synopsis_it ? (window.MorningCatalogUI ? window.MorningCatalogUI.renderSynopsisBlock(p.synopsis_it, p.synopsis_lang) : `<div style="font-size:12.5px;margin:6px 0;color:var(--text-muted);">${esc(p.synopsis_it)}</div>`) : ""}
        ${p.reason_it ? `<div class="muted" style="font-size:11.5px;margin:6px 0;"><em>${esc(p.reason_it)}</em></div>` : ""}
        ${p.notes_mechanics ? `<div class="muted" style="font-size:11.5px;margin-bottom:6px;">Game design: ${esc(p.notes_mechanics)}</div>` : ""}
        <div style="display:flex;gap:6px;margin-top:6px;">
          ${isNew
            ? `<button class="btn sm primary" data-add-disc='${esc(JSON.stringify(p))}'>+ Backlog</button>`
            : `<button class="btn sm primary" data-start-game="${p.game_id}">Inizia ora</button>`
          }
        </div>
        <div class="mai-card-danger-action">
          <button type="button" class="btn sm ghost" style="color:var(--danger);" data-bg-dismiss='${esc(JSON.stringify(isNew ? { title: p.title, genres: p.genres || [] } : { id: p.game_id }))}'>✕ Elimina</button>
        </div>
      </div>`;

    return `
      <div id="bgCatalogToolbar"></div>
      <div class="card">
        <span class="label">Voglia del momento (priorità assoluta)</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 8px;">
          ${MOOD_CHIPS.map((c) => `
            <button class="btn sm ${st.recMood.toLowerCase() === c.toLowerCase() ? "primary" : "ghost"}" data-mood-chip="${esc(c)}">${esc(c)}</button>
          `).join("")}
          ${st.recMood ? `<button class="btn sm ghost" id="bgClearMood">× Reset</button>` : ""}
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <input id="bgMoodInp" type="text" class="input" style="flex:1;min-width:180px;" placeholder="Es. indie rilassante, partita da 30 min…" value="${esc(st.recMood)}" />
          <select id="bgRecPlat" class="input" style="max-width:120px;">
            <option value="">Tutte</option>
            ${PLATFORMS.map((p) => `<option value="${p}" ${st.recPlatform === p ? "selected" : ""}>${p}</option>`).join("")}
          </select>
          <input id="bgRecMaxH" type="number" class="input" style="width:90px;" placeholder="Max ore" value="${esc(st.recMaxH)}" />
          <label style="font-size:12px;display:flex;align-items:center;gap:4px;"><input type="checkbox" id="bgIncNew" ${st.recIncludeNew ? "checked" : ""} /> Nuovi IA</label>
          <button class="btn sm primary" id="bgRecGo" ${st.recLoading ? "disabled" : ""}>${st.recLoading ? "Cerco…" : "Consigliami"}</button>
          ${st.recData ? `<button class="btn sm" id="bgRecMore" ${st.recLoading ? "disabled" : ""}>Rigenera</button>` : ""}
        </div>
      </div>

      ${st.recData ? `
        <div class="card">
          <span class="label">Dal tuo Backlog (${picks.length})</span>
          <div style="margin-top:8px;">
            ${picks.length ? picks.map((p) => card(p, false)).join("") : `<div class="muted">Nessun gioco compatibile nel backlog.</div>`}
          </div>
        </div>
        ${discs.length ? `<div class="card"><span class="label">Nuove idee IA (${discs.length})</span><div style="margin-top:8px;">${discs.map((p) => card(p, true)).join("")}</div></div>` : ""}
      ` : `<div class="card muted">Scegli piattaforma o voglia del momento e premi <strong>Consigliami</strong>.</div>`}`;
  }

  function renderLibreria() {
    return `
      <div class="card">
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <select id="bgFiltSt" class="input" style="max-width:130px;">
            <option value="">Tutti gli stati</option>
            ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${st.filtStatus === k ? "selected" : ""}>${l}</option>`).join("")}
          </select>
          <select id="bgFiltPlat" class="input" style="max-width:120px;">
            <option value="">Piattaforme</option>
            ${PLATFORMS.map((p) => `<option value="${p}" ${st.filtPlat === p ? "selected" : ""}>${p}</option>`).join("")}
          </select>
          <input id="bgSearchInp" type="search" class="input" style="flex:1;min-width:160px;" placeholder="Cerca titolo, meccaniche…" value="${esc(st.filtSearch)}" />
        </div>
      </div>

      <div class="card">
        <span class="label">Libreria (${st.games.length} giochi)</span>
        ${st.games.map((g) => `
          <div style="padding:10px 0;border-bottom:1px solid var(--line);">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
              <div style="flex:1;min-width:200px;">
                <div style="font-weight:700;">
                  ${esc(g.title)}
                  <span class="badge" style="font-size:10px;margin-left:4px;">${esc(g.platform)}</span>
                  ${g.is_coop ? `<span class="badge" style="font-size:10px;">CO-OP</span>` : ""}
                </div>
                <div class="muted" style="font-size:11.5px;margin-top:2px;font-variant-numeric:tabular-nums;">
                  ${(g.genres || []).join(" · ")} · HLTB ~${g.hltb_main_hours}h · Giocate: <strong>${g.hours_played}h</strong>
                  · €${Number(g.price_paid_eur || 0).toFixed(2)}
                  ${g.eur_per_hour !== null && g.price_paid_eur > 0 ? ` (<strong style="color:var(--accent-text);">€${g.eur_per_hour}/h</strong>)` : ""}
                </div>
                ${g.notes_mechanics ? `<div class="muted" style="font-size:11.5px;margin-top:3px;">${esc(g.notes_mechanics)}</div>` : ""}
              </div>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <button class="btn sm primary" data-open-sess="${g.id}">+ Sessione</button>
                <button class="btn sm ghost" data-edit-game="${g.id}">Modifica</button>
                <select class="input" data-ch-st="${g.id}" style="width:auto;padding:3px 6px;font-size:11.5px;">
                  ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${g.status === k ? "selected" : ""}>${l}</option>`).join("")}
                </select>
              </div>
            </div>
            ${renderStars(g.id, g.rating)}
            ${st.editGameId === g.id ? `
              <div style="margin-top:8px;padding:10px;border:1px solid var(--accent);background:var(--bg-elevated);">
                <div class="grid-2" style="gap:6px;">
                  <input id="egTitle" type="text" class="input" value="${esc(g.title)}" placeholder="Titolo" />
                  <select id="egPlat" class="input">${PLATFORMS.map((p) => `<option value="${p}" ${g.platform === p ? "selected" : ""}>${p}</option>`).join("")}</select>
                  <input id="egStore" type="text" class="input" value="${esc(g.store)}" placeholder="Store" />
                  <input id="egGenres" type="text" class="input" value="${esc((g.genres || []).join(", "))}" placeholder="Generi" />
                  <input id="egHltb" type="number" step="0.5" class="input" value="${g.hltb_main_hours || 0}" placeholder="HLTB ore" />
                  <input id="egPrice" type="number" step="0.5" class="input" value="${g.price_paid_eur || 0}" placeholder="Prezzo €" />
                  <input id="egHours" type="number" step="0.5" class="input" value="${g.hours_played || 0}" placeholder="Ore giocate" />
                  <input id="egYear" type="number" class="input" value="${g.release_year || ""}" placeholder="Anno" />
                </div>
                <textarea id="egMech" class="input" style="margin-top:6px;min-height:54px;" placeholder="Note meccaniche">${esc(g.notes_mechanics || "")}</textarea>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;flex-wrap:wrap;gap:6px;">
                  <label style="font-size:12px;"><input type="checkbox" id="egCoop" ${g.is_coop ? "checked" : ""} /> Co-op</label>
                  <div style="display:flex;gap:6px;">
                    <button class="btn sm ghost" id="egCancel">Annulla</button>
                    <button class="btn sm primary" data-save-edit-game="${g.id}">Salva</button>
                  </div>
                </div>
              </div>` : ""}
            <div class="mai-card-danger-action">
              <button class="btn sm ghost" data-del-game="${g.id}">Elimina</button>
            </div>
            ${st.openSessionId === g.id ? `
              <div style="margin-top:8px;padding:8px;border:var(--border);background:var(--bg-elevated);display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                <input id="bgSessMin" type="number" min="5" class="input" value="60" style="width:74px;" placeholder="min" />
                <input id="bgSessNotes" type="text" class="input" style="flex:1;min-width:160px;" placeholder="Note sessione (opzionale)…" />
                <button class="btn sm primary" data-save-sess="${g.id}">Registra</button>
              </div>` : ""}
          </div>`).join("") || `<div class="muted">Nessun gioco trovato.</div>`}
      </div>`;
  }

  function renderBars(rows, lk, vk, suf = "") {
    if (!rows || !rows.length) return `<div class="muted" style="font-size:12px;">Nessun dato.</div>`;
    const maxV = Math.max(1, ...rows.map((r) => Number(r[vk] || 0)));
    return rows.map((r) => `
      <div style="margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
        <div style="display:flex;justify-content:space-between;"><span>${esc(r[lk])}</span><strong>${r[vk]}${suf}</strong></div>
        <div style="height:6px;background:var(--bg-elevated);margin-top:2px;">
          <div style="height:100%;width:${Math.round((Number(r[vk] || 0) / maxV) * 100)}%;background:var(--accent);"></div>
        </div>
      </div>`).join("");
  }

  function renderScatterSvg(pts) {
    if (!pts || !pts.length) return `<div class="muted" style="font-size:12px;">Registra ore o prezzi per visualizzare lo scatter €/ora.</div>`;
    const maxP = Math.max(10, ...pts.map((p) => p.price_eur));
    const maxH = Math.max(5, ...pts.map((p) => p.hours));
    const dots = pts.map((p) => {
      const cx = 26 + Math.round((p.price_eur / maxP) * 260);
      const cy = 84 - Math.round((p.hours / maxH) * 66);
      return `<circle cx="${cx}" cy="${cy}" r="4" fill="var(--accent)" opacity="0.82"><title>${esc(p.title)}: €${p.price_eur} · ${p.hours}h (${p.eur_per_hour !== null ? "€" + p.eur_per_hour + "/h" : "—"})</title></circle>`;
    }).join("");
    return `
      <svg class="svg-chart" viewBox="0 0 304 100">
        <line x1="24" y1="84" x2="292" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
        <line x1="24" y1="14" x2="24" y2="84" stroke="var(--line-strong)" stroke-width="1"/>
        ${dots}
        <text x="24" y="96" fill="var(--text-muted)" font-size="8.5">€0</text>
        <text x="292" y="96" text-anchor="end" fill="var(--text-muted)" font-size="8.5">€${maxP.toFixed(0)}</text>
        <text x="28" y="16" fill="var(--text-muted)" font-size="8.5">${maxH.toFixed(0)}h</text>
      </svg>`;
  }

  function renderTrendSvg(months) {
    if (!months || !months.length) return "";
    const maxH = Math.max(1, ...months.map((m) => m.hours));
    const bars = months.map((m, i) => {
      const x = 10 + i * 24;
      const h = Math.max(2, Math.round((m.hours / maxH) * 52));
      const y = 66 - h;
      return `
        <rect x="${x}" y="${y}" width="16" height="${h}" fill="${m.hours ? "var(--accent)" : "var(--line)"}"><title>${m.month}: ${m.hours}h · ${m.finished} finiti</title></rect>
        <text x="${x + 8}" y="79" text-anchor="middle" fill="var(--text-muted)" font-size="7.5">${m.month.slice(5)}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 304 86"><line x1="8" y1="66" x2="298" y2="66" stroke="var(--line-strong)" stroke-width="1"/>${bars}</svg>`;
  }

  function renderDati() {
    const a = st.analytics;
    if (!a) return `<div class="card muted">Caricamento statistiche…</div>`;
    return `
      <div class="grid-3" style="gap:8px;margin-bottom:10px;font-variant-numeric:tabular-nums;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">ORE GIOCATE</div>
          <div style="font-size:22px;font-weight:800;color:var(--accent-text);">${a.total_hours} h</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">COSTO / ORA · SPESO</div>
          <div style="font-size:18px;font-weight:700;">€${a.avg_eur_per_hour}/h · €${a.total_spent_eur.toFixed(2)}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">COMPLETAMENTO · VOTI</div>
          <div style="font-size:18px;font-weight:700;">${a.completion_rate_pct}% · ${a.avg_rating || "—"}★</div>
        </div>
      </div>

      <div class="grid-2" style="gap:10px;margin-bottom:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Prezzo (€) vs Ore giocate</span>
          ${renderScatterSvg(a.scatter_price_hours)}
          ${(a.best_value || []).length ? `<div class="muted" style="font-size:11px;margin-top:4px;">Migliori affari: ${a.best_value.slice(0, 3).map((b) => `${esc(b.title)} (€${b.eur_per_hour}/h)`).join(" · ")}</div>` : ""}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Ore giocate per mese (12 mesi)</span>
          ${renderTrendSvg(a.monthly_trend)}
        </div>
      </div>

      <div class="grid-2" style="gap:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Generi</span>
          ${renderBars(a.by_genre, "genre", "count")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Piattaforme &amp; Voti 1–5★</span>
          ${renderBars(a.by_platform, "platform", "count")}
          <div style="margin-top:8px;">${renderBars((a.rating_distribution || []).map((x) => ({ lbl: `${x.stars}★`, count: x.count })), "lbl", "count")}</div>
        </div>
      </div>`;
  }

  function renderAggiungi() {
    return `
      <div class="card">
        <span class="label">Aggiungi gioco manualmente</span>
        <div class="grid-2" style="gap:8px;margin-top:8px;">
          <input id="bgAddTitle" type="text" class="input" placeholder="Titolo *" />
          <select id="bgAddPlat" class="input">${PLATFORMS.map((p) => `<option value="${p}">${p}</option>`).join("")}</select>
          <input id="bgAddStore" type="text" class="input" placeholder="Store (Steam, GOG, Epic, Fisico…)" value="Steam" />
          <input id="bgAddGenres" type="text" class="input" placeholder="Generi (es. indie, roguelike)" />
          <input id="bgAddYear" type="number" class="input" placeholder="Anno uscita" />
          <input id="bgAddHltb" type="number" step="0.5" class="input" placeholder="Durata stimata HLTB (ore)" />
          <input id="bgAddPrice" type="number" step="0.5" class="input" placeholder="Prezzo pagato (€)" value="0" />
          <select id="bgAddStatus" class="input">
            ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}
          </select>
        </div>
        <textarea id="bgAddMech" class="input" style="margin-top:8px;min-height:66px;" placeholder="Note meccaniche / spunti game design (Godot)…"></textarea>
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-top:8px;">
          <div style="display:flex;gap:12px;font-size:12px;">
            <label style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="bgAddCoop" /> Co-op</label>
            <label style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="bgSendBudget" /> Registra acquisto in Spese &amp; Budget</label>
          </div>
          <button class="btn primary sm" id="bgSaveGameBtn">Salva gioco</button>
        </div>
      </div>`;
  }

  function render() {
    if (st.tab === "scopri") container.innerHTML = renderScopri();
    else if (st.tab === "libreria") container.innerHTML = renderLibreria();
    else if (st.tab === "dati") container.innerHTML = renderDati();
    else container.innerHTML = renderAggiungi();
    bind();
  }

  function bind() {
    // Scopri
    const catTb = container.querySelector("#bgCatalogToolbar");
    if (catTb && window.MorningCatalogUI) {
      window.MorningCatalogUI.mountToolbar(catTb, host, "backlog_giochi", () => loadGames());
    }
    container.querySelectorAll("[data-bg-dismiss]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await window.MorningCatalogUI.dismissItem(host, "backlog_giochi", JSON.parse(b.dataset.bgDismiss));
        host.toast("Eliminato e bloccato dai futuri consigli.");
        await loadGames();
        if (st.recData) { await runRecommend(false); }
      } catch (err) {
        host.toast(err.message || "Impossibile eliminare");
      }
    }));
    container.querySelectorAll("[data-mood-chip]").forEach((b) => b.addEventListener("click", () => {
      st.recMood = st.recMood.toLowerCase() === b.dataset.moodChip.toLowerCase() ? "" : b.dataset.moodChip;
      render();
    }));
    const clM = container.querySelector("#bgClearMood");
    if (clM) clM.addEventListener("click", () => { st.recMood = ""; render(); });
    const mInp = container.querySelector("#bgMoodInp");
    if (mInp) mInp.addEventListener("input", (e) => { st.recMood = e.target.value; });
    const rPlat = container.querySelector("#bgRecPlat");
    if (rPlat) rPlat.addEventListener("change", (e) => { st.recPlatform = e.target.value; });
    const rMax = container.querySelector("#bgRecMaxH");
    if (rMax) rMax.addEventListener("input", (e) => { st.recMaxH = e.target.value; });
    const incN = container.querySelector("#bgIncNew");
    if (incN) incN.addEventListener("change", (e) => { st.recIncludeNew = e.target.checked; });
    const rGo = container.querySelector("#bgRecGo");
    if (rGo) rGo.addEventListener("click", () => runRecommend(false));
    const rMore = container.querySelector("#bgRecMore");
    if (rMore) rMore.addEventListener("click", () => runRecommend(true));

    container.querySelectorAll("[data-fb-log]").forEach((b) => b.addEventListener("click", async () => {
      await host.api("/api/p/backlog_giochi/recommend/feedback", { method: "POST", body: JSON.stringify({ log_id: Number(b.dataset.fbLog), feedback: Number(b.dataset.fbVal) }) });
      host.toast(Number(b.dataset.fbVal) > 0 ? "Preferenza salvata 👍" : "Escluso dai futuri consigli 👎");
    }));
    container.querySelectorAll("[data-start-game]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/backlog_giochi/games/${Number(b.dataset.startGame)}`, { method: "PATCH", body: JSON.stringify({ status: "playing" }) });
      host.toast("Spostato in 'In corso'");
      await loadGames();
    }));
    container.querySelectorAll("[data-add-disc]").forEach((b) => b.addEventListener("click", async () => {
      const obj = JSON.parse(b.dataset.addDisc);
      obj.source = "llm";
      await host.api("/api/p/backlog_giochi/games", { method: "POST", body: JSON.stringify(obj) });
      host.toast("Aggiunto al Backlog");
      await loadGames();
    }));

    // Libreria
    const fSt = container.querySelector("#bgFiltSt");
    if (fSt) fSt.addEventListener("change", async (e) => { st.filtStatus = e.target.value; await loadGames(); render(); });
    const fPl = container.querySelector("#bgFiltPlat");
    if (fPl) fPl.addEventListener("change", async (e) => { st.filtPlat = e.target.value; await loadGames(); render(); });
    const fSr = container.querySelector("#bgSearchInp");
    if (fSr) fSr.addEventListener("input", async (e) => { st.filtSearch = e.target.value; await loadGames(); render(); });

    container.querySelectorAll("[data-open-sess]").forEach((b) => b.addEventListener("click", () => {
      const gid = Number(b.dataset.openSess);
      st.openSessionId = st.openSessionId === gid ? null : gid;
      render();
    }));
    container.querySelectorAll("[data-save-sess]").forEach((b) => b.addEventListener("click", async () => {
      const gid = Number(b.dataset.saveSess);
      const mins = Number(container.querySelector("#bgSessMin").value || 60);
      const notes = container.querySelector("#bgSessNotes").value || "";
      await host.api(`/api/p/backlog_giochi/games/${gid}/session`, { method: "POST", body: JSON.stringify({ duration_min: mins, notes }) });
      st.openSessionId = null;
      host.toast(`Registrati ${mins} min`);
      await loadGames();
      render();
    }));
    container.querySelectorAll("[data-ch-st]").forEach((sel) => sel.addEventListener("change", async () => {
      await host.api(`/api/p/backlog_giochi/games/${Number(sel.dataset.chSt)}`, { method: "PATCH", body: JSON.stringify({ status: sel.value }) });
      host.toast("Stato aggiornato");
      await loadGames();
      render();
    }));
    container.querySelectorAll("[data-rate-id]").forEach((b) => b.addEventListener("click", async () => {
      const v = Number(b.dataset.rateVal);
      await host.api(`/api/p/backlog_giochi/games/${Number(b.dataset.rateId)}/rate`, { method: "POST", body: JSON.stringify({ rating: v === 0 ? null : v }) });
      host.toast(v === 0 ? "Voto rimosso" : `Voto: ${v}★`);
      await loadGames();
      render();
    }));
    container.querySelectorAll("[data-edit-game]").forEach((b) => b.addEventListener("click", () => {
      const gid = Number(b.dataset.editGame);
      st.editGameId = st.editGameId === gid ? null : gid;
      render();
    }));
    const egC = container.querySelector("#egCancel");
    if (egC) egC.addEventListener("click", () => { st.editGameId = null; render(); });
    container.querySelectorAll("[data-save-edit-game]").forEach((b) => b.addEventListener("click", async () => {
      const gid = Number(b.dataset.saveEditGame);
      await host.api(`/api/p/backlog_giochi/games/${gid}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: container.querySelector("#egTitle").value,
          platform: container.querySelector("#egPlat").value,
          store: container.querySelector("#egStore").value,
          genres: container.querySelector("#egGenres").value,
          hltb_main_hours: Number(container.querySelector("#egHltb").value || 0),
          price_paid_eur: Number(container.querySelector("#egPrice").value || 0),
          hours_played: Number(container.querySelector("#egHours").value || 0),
          release_year: Number(container.querySelector("#egYear").value || 0),
          notes_mechanics: container.querySelector("#egMech").value,
          is_coop: container.querySelector("#egCoop").checked,
        }),
      });
      st.editGameId = null;
      host.toast("Gioco aggiornato");
      await loadGames();
      render();
    }));
    container.querySelectorAll("[data-del-game]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Eliminare definitivamente questo gioco?")) return;
      await host.api(`/api/p/backlog_giochi/games/${Number(b.dataset.delGame)}`, { method: "DELETE" });
      host.toast("Gioco eliminato");
      await loadGames();
      render();
    }));

    // Aggiungi
    const svG = container.querySelector("#bgSaveGameBtn");
    if (svG) svG.addEventListener("click", async () => {
      const title = (container.querySelector("#bgAddTitle").value || "").trim();
      if (!title) { host.toast("Titolo obbligatorio"); return; }
      const res = await host.api("/api/p/backlog_giochi/games", {
        method: "POST",
        body: JSON.stringify({
          title,
          platform: container.querySelector("#bgAddPlat").value,
          store: container.querySelector("#bgAddStore").value,
          genres: container.querySelector("#bgAddGenres").value,
          release_year: Number(container.querySelector("#bgAddYear").value || 0),
          hltb_main_hours: Number(container.querySelector("#bgAddHltb").value || 0),
          price_paid_eur: Number(container.querySelector("#bgAddPrice").value || 0),
          status: container.querySelector("#bgAddStatus").value,
          notes_mechanics: container.querySelector("#bgAddMech").value,
          is_coop: container.querySelector("#bgAddCoop").checked,
          send_to_budget: container.querySelector("#bgSendBudget").checked,
        }),
      });
      host.toast(res.budget_bridge && res.budget_bridge.sent ? "Gioco salvato e spesa registrata!" : "Gioco aggiunto");
      await loadGames();
      setTab("libreria", false);
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "scopri";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    (async () => {
      if (st.tab === "libreria") await loadGames();
      if (st.tab === "dati") await loadAnalytics();
      render();
      window.scrollTo(0, 0);
    })();
  }

  host.setHeaderAction(`<a class="btn sm ghost" style="text-decoration:none;" href="/api/p/backlog_giochi/export.csv" target="_blank">⬇ CSV</a>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await loadGames();
  if (st.tab === "dati") await loadAnalytics();
  render();
}
