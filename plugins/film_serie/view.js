// Sub-app a schermo intero: Film & Serie TV (Scopri · Videoteca · Dati & Grafici · Impostazioni)
export async function mount(container, host) {
  const TABS = [
    { id: "scopri", label: "Scopri" },
    { id: "videoteca", label: "Videoteca" },
    { id: "dati", label: "Dati & Grafici" },
    { id: "impostazioni", label: "Impostazioni" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const MOOD_CHIPS = ["Comico", "Thriller", "Sci-Fi", "Leggero", "Corto ≤100m", "Mind-bending"];
  const STATUS_LABELS = { watchlist: "Da vedere", watching: "In corso", watched: "Visto", dropped: "Abbandonato" };

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "scopri",
    recMode: "entrambi",
    recMood: "",
    recUseLlm: true,
    recExcluded: [],
    recData: null,
    recLoading: false,
    items: [],
    filtType: "all",
    filtStatus: "",
    filtSearch: "",
    showAdd: false,
    extResults: [],
    extNote: "",
    analytics: null,
    settings: null,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function loadItems() {
    const qs = new URLSearchParams();
    if (st.filtType !== "all") qs.set("media_type", st.filtType);
    if (st.filtStatus) qs.set("status", st.filtStatus);
    if (st.filtSearch) qs.set("q", st.filtSearch);
    const res = await host.api(`/api/p/film_serie/items?${qs.toString()}`);
    st.items = res.items || [];
  }

  async function loadAnalytics() {
    st.analytics = await host.api("/api/p/film_serie/analytics");
  }

  async function loadSettings() {
    st.settings = await host.api("/api/p/film_serie/settings");
  }

  async function runRecommend(appendExclude = false) {
    if (!appendExclude) st.recExcluded = [];
    else if (st.recData) {
      const prev = [...(st.recData.watchlist_picks || []), ...(st.recData.discoveries || [])].map((x) => x.title);
      st.recExcluded = Array.from(new Set([...st.recExcluded, ...prev]));
    }
    st.recLoading = true;
    render();
    try {
      st.recData = await host.api("/api/p/film_serie/recommend", {
        method: "POST",
        body: JSON.stringify({
          media_type: st.recMode,
          mood_override: st.recMood,
          use_llm: st.recUseLlm,
          exclude_titles: st.recExcluded,
        }),
      });
    } catch (err) {
      host.toast(`Errore suggerimenti: ${err.message || err}`);
    } finally {
      st.recLoading = false;
      render();
    }
  }

  function renderStars(itemId, rating) {
    const r = Number(rating || 0);
    const stars = [1, 2, 3, 4, 5].map((n) => `
      <button type="button" class="mai-star-btn ${n <= r ? "is-on" : ""}" data-rate-id="${itemId}" data-rate-val="${n === r ? 0 : n}"
        title="${n === r ? "Clicca per azzerare" : `${n}/5 stelle`}">★</button>`).join("");
    const clearBtn = r > 0 ? `<button type="button" class="mai-rating-clear" data-rate-id="${itemId}" data-rate-val="0">× Azzera voto</button>` : "";
    return `<div class="mai-rating-bar"><span class="mai-stars">${stars}</span>${clearBtn}</div>`;
  }

  function renderScopri() {
    const picks = (st.recData && st.recData.watchlist_picks) || [];
    const discs = (st.recData && st.recData.discoveries) || [];

    const renderPickCard = (p, isDiscovery) => `
      <div style="padding:10px;border:var(--border);background:var(--bg-elevated);margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div>
            <strong>${esc(p.title)}</strong>
            <span class="badge" style="font-size:10px;margin-left:4px;">${esc(p.media_type)}</span>
            ${p.is_auto_fresh ? `<span class="badge" style="font-size:9px;margin-left:4px;border-color:var(--accent);color:var(--accent-text);">NUOVO</span>` : ""}
            ${p.year ? `<span class="muted" style="font-size:12px;margin-left:4px;font-variant-numeric:tabular-nums;">(${p.year})</span>` : ""}
            <div class="muted" style="font-size:11.5px;margin-top:2px;">
              ${(p.genres || []).join(" · ")} ${p.runtime_min ? `· ${p.runtime_min} min` : ""}
              ${p.director_or_creator ? `· ${esc(p.director_or_creator)}` : ""}
            </div>
          </div>
          <div style="display:flex;gap:4px;">
            <button class="btn sm ghost" data-fb-log="${p.log_id}" data-fb-val="1" title="Mi piace">👍</button>
            <button class="btn sm ghost" data-fb-log="${p.log_id}" data-fb-val="-1" title="Non fa per me">👎</button>
          </div>
        </div>
        ${p.synopsis_it ? (window.MorningCatalogUI ? window.MorningCatalogUI.renderSynopsisBlock(p.synopsis_it, p.synopsis_lang) : `<div style="font-size:12.5px;margin:6px 0;color:var(--text-muted);">${esc(p.synopsis_it)}</div>`) : ""}
        ${p.reason_it ? `<div class="muted" style="font-size:11.5px;margin:6px 0;"><em>${esc(p.reason_it)}</em></div>` : ""}
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
          ${isDiscovery
            ? `<button class="btn sm primary" data-add-disc='${esc(JSON.stringify(p))}' data-add-status="watchlist">+ Watchlist</button>
               <button class="btn sm" data-add-disc='${esc(JSON.stringify(p))}' data-add-status="watched">Già visto</button>`
            : `<button class="btn sm primary" data-quick-status="${p.media_id}" data-new-status="watching">Inizia ora</button>
               <button class="btn sm" data-quick-status="${p.media_id}" data-new-status="watched">Già visto</button>`
          }
        </div>
        <div class="mai-card-danger-action">
          <button type="button" class="btn sm ghost" style="color:var(--danger);" data-fs-dismiss='${esc(JSON.stringify(isDiscovery ? { title: p.title, media_type: p.media_type, genres: p.genres || [] } : { id: p.media_id }))}'>✕ Elimina</button>
        </div>
      </div>`;

    return `
      <div id="fsCatalogToolbar"></div>
      <div class="card">
        <span class="label">Cosa vuoi vedere?</span>
        <div style="display:flex;gap:6px;margin:8px 0 10px;flex-wrap:wrap;">
          ${[["film", "Film"], ["serie", "Serie TV"], ["entrambi", "Entrambi"]].map(([val, lbl]) =>
            `<button class="btn sm ${st.recMode === val ? "primary" : ""}" data-rec-mode="${val}">${lbl}</button>`
          ).join("")}
        </div>

        <span class="label">Voglia del momento (priorità assoluta sui gusti)</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 8px;">
          ${MOOD_CHIPS.map((c) => `
            <button class="btn sm ${st.recMood.toLowerCase() === c.toLowerCase() ? "primary" : "ghost"}" data-mood-chip="${esc(c)}">${esc(c)}</button>
          `).join("")}
          ${st.recMood ? `<button class="btn sm ghost" id="fsClearMood">× Reset voglia</button>` : ""}
        </div>

        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <input id="fsMoodInput" type="text" class="input" style="flex:1;min-width:200px;"
            placeholder="Es. comico leggero, thriller teso, corto senza impegno…" value="${esc(st.recMood)}" />
          <label style="font-size:12px;display:flex;align-items:center;gap:4px;">
            <input type="checkbox" id="fsUseLlm" ${st.recUseLlm ? "checked" : ""} /> Scoperte IA
          </label>
          <button class="btn sm primary" id="fsRecGo" ${st.recLoading ? "disabled" : ""}>${st.recLoading ? "Cerco…" : "Consigliami"}</button>
          ${st.recData ? `<button class="btn sm" id="fsRecMore" ${st.recLoading ? "disabled" : ""}>Rigenera</button>` : ""}
        </div>
      </div>

      ${st.recData ? `
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="label">Consigliati (${picks.length})</span>
            <span class="muted" style="font-size:11px;font-variant-numeric:tabular-nums;">Trovati ${st.recData.pool_matched_count ?? picks.length} candidati · ${esc(st.recData.source_mode || "catalogo_locale")}</span>
          </div>
          <div style="margin-top:8px;">
            ${picks.length ? picks.map((p) => renderPickCard(p, false)).join("") : `<div class="muted" style="font-size:12.5px;">Nessun titolo compatibile per questi filtri.</div>`}
          </div>
        </div>
        ${discs.length ? `
          <div class="card">
            <span class="label">Nuove scoperte IA (${discs.length})</span>
            <div style="margin-top:8px;">${discs.map((p) => renderPickCard(p, true)).join("")}</div>
          </div>` : ""}
      ` : `<div class="card muted">Scegli una modalità o una voglia del momento e clicca <strong>Consigliami</strong>.</div>`}`;
  }

  function renderVideoteca() {
    return `
      <div class="card">
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
          ${[["all", "Tutti"], ["film", "Film"], ["serie", "Serie"]].map(([v, l]) =>
            `<button class="btn sm ${st.filtType === v ? "primary" : ""}" data-f-type="${v}">${l}</button>`
          ).join("")}
          <select id="fsFiltStatus" class="input" style="max-width:140px;">
            <option value="">Tutti gli stati</option>
            ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${st.filtStatus === k ? "selected" : ""}>${l}</option>`).join("")}
          </select>
          <input id="fsSearchInp" type="search" class="input" style="flex:1;min-width:150px;" placeholder="Cerca titolo, regista…" value="${esc(st.filtSearch)}" />
          <button class="btn sm primary" id="fsToggleAdd">${st.showAdd ? "Chiudi" : "+ Aggiungi"}</button>
        </div>

        ${st.showAdd ? `
          <div style="padding:10px;border:1px solid var(--accent);margin-top:8px;">
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
              <input id="fsExtQ" type="search" class="input" style="flex:1;min-width:180px;" placeholder="Cerca online (TVMaze serie / TMDB film)…" />
              <select id="fsExtType" class="input" style="max-width:100px;">
                <option value="serie">Serie</option>
                <option value="film">Film</option>
              </select>
              <button class="btn sm" id="fsExtGo">Cerca metadati</button>
            </div>
            ${st.extNote ? `<div class="muted" style="font-size:11.5px;margin-bottom:6px;">${esc(st.extNote)}</div>` : ""}
            ${st.extResults.length ? `
              <div style="margin-bottom:10px;max-height:180px;overflow-y:auto;border:var(--border);padding:6px;">
                ${st.extResults.map((r, i) => `
                  <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px solid var(--line);font-size:12px;">
                    <span><strong>${esc(r.title)}</strong> (${r.year || "?"}) · ${esc(r.external_source)}</span>
                    <button class="btn sm primary" data-import-ext="${i}">+ Importa</button>
                  </div>`).join("")}
              </div>` : ""}
            <span class="label">Oppure inserimento manuale</span>
            <div class="grid-2" style="gap:6px;margin-top:6px;">
              <input id="fsAddTitle" type="text" class="input" placeholder="Titolo *" />
              <select id="fsAddType" class="input"><option value="film">Film</option><option value="serie">Serie TV</option></select>
              <input id="fsAddYear" type="number" class="input" placeholder="Anno (es. 2023)" />
              <input id="fsAddGenres" type="text" class="input" placeholder="Generi (es. comico, thriller)" />
              <input id="fsAddRuntime" type="number" class="input" placeholder="Durata min (film o ep)" />
              <input id="fsAddEps" type="number" class="input" placeholder="Episodi totali (se serie)" />
              <input id="fsAddDir" type="text" class="input" placeholder="Regista / Creatore" />
              <select id="fsAddStatus" class="input">
                ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}
              </select>
            </div>
            <button class="btn sm primary" id="fsSaveManual" style="margin-top:8px;">Salva in videoteca</button>
          </div>` : ""}
      </div>

      <div class="card">
        <span class="label">Catalogo (${st.items.length} titoli)</span>
        ${st.items.map((it) => `
          <div style="padding:10px 0;border-bottom:1px solid var(--line);">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
              <div style="flex:1;min-width:200px;">
                <div style="font-weight:700;">
                  ${esc(it.title)}
                  <span class="badge" style="font-size:10px;margin-left:4px;">${esc(it.media_type)}</span>
                  ${it.year ? `<span class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;">(${it.year})</span>` : ""}
                </div>
                <div class="muted" style="font-size:11.5px;margin-top:2px;">
                  ${(it.genres || []).join(" · ")} · ${it.runtime_min}m
                  ${it.media_type === "serie" ? `· S${it.current_season} Ep ${it.current_episode}/${it.episodes_total || "?"}` : ""}
                  ${it.director_or_creator ? `· ${esc(it.director_or_creator)}` : ""}
                </div>
              </div>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                ${it.media_type === "serie" ? `<button class="btn sm primary" data-ep-plus="${it.id}">+1 ep</button>` : ""}
                <select class="input" data-ch-status="${it.id}" style="width:auto;padding:3px 6px;font-size:11.5px;">
                  ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${it.status === k ? "selected" : ""}>${l}</option>`).join("")}
                </select>
              </div>
            </div>
            ${renderStars(it.id, it.rating)}
            <div class="mai-card-danger-action">
              <button class="btn sm ghost" data-del-item="${it.id}">Elimina</button>
            </div>
          </div>`).join("") || `<div class="muted">Nessun titolo trovato con questi filtri.</div>`}
      </div>`;
  }

  function renderBarsSvg(rows, labelKey, valKey) {
    if (!rows || !rows.length) return `<div class="muted" style="font-size:12px;">Nessun dato ancora.</div>`;
    const maxV = Math.max(1, ...rows.map((r) => Number(r[valKey] || 0)));
    return rows.map((r) => `
      <div style="margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
        <div style="display:flex;justify-content:space-between;"><span>${esc(r[labelKey])}</span><strong>${r[valKey]}</strong></div>
        <div style="height:6px;background:var(--bg-elevated);margin-top:2px;">
          <div style="height:100%;width:${Math.round((Number(r[valKey] || 0) / maxV) * 100)}%;background:var(--accent);"></div>
        </div>
      </div>`).join("");
  }

  function renderTrendSvg(months) {
    if (!months || !months.length) return `<div class="muted" style="font-size:12px;">Nessun dato.</div>`;
    const maxC = Math.max(1, ...months.map((m) => m.count));
    const bars = months.map((m, i) => {
      const x = 10 + i * 24;
      const h = Math.max(2, Math.round((m.count / maxC) * 52));
      const y = 66 - h;
      return `
        <rect x="${x}" y="${y}" width="16" height="${h}" fill="${m.count ? "var(--accent)" : "var(--line)"}"><title>${m.month}: ${m.count}</title></rect>
        <text x="${x + 8}" y="79" text-anchor="middle" fill="var(--text-muted)" font-size="7.5">${m.month.slice(5)}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 304 86"><line x1="8" y1="66" x2="298" y2="66" stroke="var(--line-strong)" stroke-width="1"/>${bars}</svg>`;
  }

  function renderHeatmapSvg(days) {
    if (!days || !days.length) return "";
    const cells = days.map((d, idx) => {
      const col = Math.floor(idx / 7);
      const row = idx % 7;
      const fill = d.count >= 2 ? "var(--accent)" : d.count === 1 ? "var(--accent-text)" : "var(--bg-elevated)";
      return `<rect x="${4 + col * 14}" y="${4 + row * 12}" width="10" height="9" fill="${fill}" stroke="var(--line)" stroke-width="0.6"><title>${d.date}: ${d.count}</title></rect>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 190 92">${cells}</svg>`;
  }

  function renderDati() {
    const a = st.analytics;
    if (!a) return `<div class="card muted">Caricamento statistiche…</div>`;
    return `
      <div class="grid-3" style="gap:8px;margin-bottom:10px;font-variant-numeric:tabular-nums;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">ORE STIMATE</div>
          <div style="font-size:22px;font-weight:800;color:var(--accent-text);">${a.total_hours} h</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">VISTI / EPISODI</div>
          <div style="font-size:18px;font-weight:700;">${a.films_watched}F · ${a.series_completed}S · ${a.episodes_watched}ep</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">MEDIA VOTI · COMPLET.</div>
          <div style="font-size:18px;font-weight:700;">${a.avg_rating || "—"}★ · ${a.completion_rate_pct}%</div>
        </div>
      </div>

      <div class="grid-2" style="gap:10px;margin-bottom:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Generi più visti</span>
          ${renderBarsSvg(a.by_genre, "genre", "count")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Distribuzione voti (1–5★)</span>
          ${renderBarsSvg((a.rating_distribution || []).map((x) => ({ lbl: `${x.stars}★`, count: x.count })), "lbl", "count")}
        </div>
      </div>

      <div class="grid-2" style="gap:10px;margin-bottom:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Trend mensile (ultimi 12 mesi)</span>
          ${renderTrendSvg(a.monthly_trend)}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Heatmap attività (90 giorni)</span>
          ${renderHeatmapSvg(a.heatmap)}
        </div>
      </div>

      <div class="grid-2" style="gap:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Decenni preferiti</span>
          ${renderBarsSvg(a.by_decade, "decade", "count")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Top Registi / Creatori</span>
          ${renderBarsSvg(a.top_directors, "name", "count")}
        </div>
      </div>`;
  }

  function renderImpostazioni() {
    const s = st.settings || { has_tmdb_token: false, genre_preferences: [] };
    return `
      <div class="card">
        <span class="label">Chiave TMDB opzionale (locale, mai esposta)</span>
        <p class="muted" style="font-size:12px;margin:6px 0;">Le serie TV funzionano già gratis via TVMaze. Per cercare anche i film via TMDB incolla qui il Read Access Token (salvato solo in <code>data/plugins/tmdb_token.txt</code>).</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <input id="fsTmdbTok" type="password" data-no-voice="true" class="input" style="flex:1;min-width:200px;"
            placeholder="${s.has_tmdb_token ? "Token TMDB salvato (lascia vuoto per rimuovere)" : "Incolla TMDB Read Access Token…"}" />
          <button class="btn sm primary" id="fsSaveTmdb">Salva token</button>
        </div>
      </div>

      <div class="card">
        <span class="label">Pesi preferenze appresi dai tuoi voti</span>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:8px;margin-top:8px;font-variant-numeric:tabular-nums;">
          ${(s.genre_preferences || []).map((g) => `
            <div style="padding:8px;border:var(--border);background:var(--bg-elevated);display:flex;justify-content:space-between;">
              <span>${esc(g.genre)}</span>
              <strong style="color:${g.weight > 1.05 ? "var(--accent-text)" : "var(--text-muted)"};">${Number(g.weight).toFixed(2)}</strong>
            </div>`).join("")}
        </div>
      </div>`;
  }

  function render() {
    if (st.tab === "scopri") container.innerHTML = renderScopri();
    else if (st.tab === "videoteca") container.innerHTML = renderVideoteca();
    else if (st.tab === "dati") container.innerHTML = renderDati();
    else container.innerHTML = renderImpostazioni();
    bind();
  }

  function bind() {
    // Scopri
    const catTb = container.querySelector("#fsCatalogToolbar");
    if (catTb && window.MorningCatalogUI) {
      window.MorningCatalogUI.mountToolbar(catTb, host, "film_serie", () => loadItems());
    }
    container.querySelectorAll("[data-fs-dismiss]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await window.MorningCatalogUI.dismissItem(host, "film_serie", JSON.parse(b.dataset.fsDismiss));
        host.toast("Eliminato e bloccato dai futuri consigli.");
        await loadItems();
        if (st.recData) { await runRecommend(false); }
      } catch (err) {
        host.toast(err.message || "Impossibile eliminare");
      }
    }));
    container.querySelectorAll("[data-rec-mode]").forEach((b) => b.addEventListener("click", () => { st.recMode = b.dataset.recMode; render(); }));
    container.querySelectorAll("[data-mood-chip]").forEach((b) => b.addEventListener("click", () => {
      st.recMood = st.recMood.toLowerCase() === b.dataset.moodChip.toLowerCase() ? "" : b.dataset.moodChip;
      render();
    }));
    const clM = container.querySelector("#fsClearMood");
    if (clM) clM.addEventListener("click", () => { st.recMood = ""; render(); });
    const mInp = container.querySelector("#fsMoodInput");
    if (mInp) mInp.addEventListener("input", (e) => { st.recMood = e.target.value; });
    const uLlm = container.querySelector("#fsUseLlm");
    if (uLlm) uLlm.addEventListener("change", (e) => { st.recUseLlm = e.target.checked; });
    const rGo = container.querySelector("#fsRecGo");
    if (rGo) rGo.addEventListener("click", () => runRecommend(false));
    const rMore = container.querySelector("#fsRecMore");
    if (rMore) rMore.addEventListener("click", () => runRecommend(true));

    container.querySelectorAll("[data-fb-log]").forEach((b) => b.addEventListener("click", async () => {
      await host.api("/api/p/film_serie/recommend/feedback", {
        method: "POST",
        body: JSON.stringify({ log_id: Number(b.dataset.fbLog), feedback: Number(b.dataset.fbVal) }),
      });
      host.toast(Number(b.dataset.fbVal) > 0 ? "Preferenza registrata 👍" : "Escluso dai futuri consigli 👎");
    }));

    container.querySelectorAll("[data-quick-status]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/film_serie/items/${Number(b.dataset.quickStatus)}`, {
        method: "PATCH",
        body: JSON.stringify({ status: b.dataset.newStatus }),
      });
      host.toast("Stato aggiornato");
      await loadItems();
    }));

    container.querySelectorAll("[data-add-disc]").forEach((b) => b.addEventListener("click", async () => {
      const obj = JSON.parse(b.dataset.addDisc);
      obj.status = b.dataset.addStatus;
      obj.external_source = "llm";
      await host.api("/api/p/film_serie/items", { method: "POST", body: JSON.stringify(obj) });
      host.toast(`Salvato in videoteca (${obj.status})`);
      await loadItems();
    }));

    // Videoteca
    container.querySelectorAll("[data-f-type]").forEach((b) => b.addEventListener("click", async () => { st.filtType = b.dataset.fType; await loadItems(); render(); }));
    const fSt = container.querySelector("#fsFiltStatus");
    if (fSt) fSt.addEventListener("change", async (e) => { st.filtStatus = e.target.value; await loadItems(); render(); });
    const fSr = container.querySelector("#fsSearchInp");
    if (fSr) fSr.addEventListener("input", async (e) => { st.filtSearch = e.target.value; await loadItems(); render(); });
    const tAdd = container.querySelector("#fsToggleAdd");
    if (tAdd) tAdd.addEventListener("click", () => { st.showAdd = !st.showAdd; render(); });

    const extGo = container.querySelector("#fsExtGo");
    if (extGo) extGo.addEventListener("click", async () => {
      const q = (container.querySelector("#fsExtQ").value || "").trim();
      const tp = container.querySelector("#fsExtType").value;
      if (!q) return;
      const res = await host.api(`/api/p/film_serie/search-external?q=${encodeURIComponent(q)}&type=${encodeURIComponent(tp)}`);
      st.extResults = res.results || [];
      st.extNote = res.note || "";
      render();
    });
    container.querySelectorAll("[data-import-ext]").forEach((b) => b.addEventListener("click", async () => {
      const r = st.extResults[Number(b.dataset.importExt)];
      if (!r) return;
      await host.api("/api/p/film_serie/items", { method: "POST", body: JSON.stringify(r) });
      host.toast(`Importato: ${r.title}`);
      st.extResults = [];
      st.showAdd = false;
      await loadItems();
      render();
    }));

    const saveM = container.querySelector("#fsSaveManual");
    if (saveM) saveM.addEventListener("click", async () => {
      const title = (container.querySelector("#fsAddTitle").value || "").trim();
      if (!title) { host.toast("Titolo obbligatorio"); return; }
      await host.api("/api/p/film_serie/items", {
        method: "POST",
        body: JSON.stringify({
          title,
          media_type: container.querySelector("#fsAddType").value,
          year: Number(container.querySelector("#fsAddYear").value || 0),
          genres: container.querySelector("#fsAddGenres").value,
          runtime_min: Number(container.querySelector("#fsAddRuntime").value || 0),
          episodes_total: Number(container.querySelector("#fsAddEps").value || 0),
          director_or_creator: container.querySelector("#fsAddDir").value,
          status: container.querySelector("#fsAddStatus").value,
        }),
      });
      st.showAdd = false;
      host.toast("Titolo aggiunto");
      await loadItems();
      render();
    });

    container.querySelectorAll("[data-ep-plus]").forEach((b) => b.addEventListener("click", async () => {
      const res = await host.api(`/api/p/film_serie/items/${Number(b.dataset.epPlus)}/progress`, { method: "POST", body: JSON.stringify({ delta: 1 }) });
      host.toast(res.completed ? "Serie completata!" : `Episodio ${res.item.current_episode}/${res.item.episodes_total || "?"}`);
      await loadItems();
      render();
    }));

    container.querySelectorAll("[data-ch-status]").forEach((sel) => sel.addEventListener("change", async () => {
      await host.api(`/api/p/film_serie/items/${Number(sel.dataset.chStatus)}`, { method: "PATCH", body: JSON.stringify({ status: sel.value }) });
      host.toast("Stato salvato");
      await loadItems();
      render();
    }));

    container.querySelectorAll("[data-rate-id]").forEach((b) => b.addEventListener("click", async () => {
      const v = Number(b.dataset.rateVal);
      await host.api(`/api/p/film_serie/items/${Number(b.dataset.rateId)}/rate`, { method: "POST", body: JSON.stringify({ rating: v === 0 ? null : v }) });
      host.toast(v === 0 ? "Voto rimosso" : `Voto: ${v}★`);
      await loadItems();
      render();
    }));

    container.querySelectorAll("[data-del-item]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Eliminare definitivamente questo titolo?")) return;
      await host.api(`/api/p/film_serie/items/${Number(b.dataset.delItem)}`, { method: "DELETE" });
      host.toast("Titolo rimosso");
      await loadItems();
      render();
    }));

    // Impostazioni
    const saveTok = container.querySelector("#fsSaveTmdb");
    if (saveTok) saveTok.addEventListener("click", async () => {
      const tok = (container.querySelector("#fsTmdbTok").value || "").trim();
      await host.api("/api/p/film_serie/tmdb-token", { method: "POST", body: JSON.stringify({ token: tok }) });
      host.toast(tok ? "Token TMDB salvato in locale" : "Token TMDB rimosso");
      await loadSettings();
      render();
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "scopri";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    (async () => {
      if (st.tab === "videoteca") await loadItems();
      if (st.tab === "dati") await loadAnalytics();
      if (st.tab === "impostazioni") await loadSettings();
      render();
      window.scrollTo(0, 0);
    })();
  }

  host.setHeaderAction(`<a class="btn sm ghost" style="text-decoration:none;" href="/api/p/film_serie/export.csv" target="_blank">⬇ CSV</a>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await loadItems();
  if (st.tab === "dati") await loadAnalytics();
  if (st.tab === "impostazioni") await loadSettings();
  render();
}
