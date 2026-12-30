// Sub-app a schermo intero: Meteo & Outfit (Oggi & Fasce · 7 Giorni · Specchio IA · Grafici · Guardaroba & Località)
export async function mount(container, host) {
  const BASE_TABS = [
    { id: "oggi", label: "Oggi" },
    { id: "7giorni", label: "7 gg" },
    { id: "luoghi", label: "Luoghi" },
  ];
  const STUDIO_TABS = [
    { id: "specchio", label: "Specchio" },
    { id: "grafici", label: "Grafici" },
    { id: "guardaroba", label: "Profilo" },
  ];
  const ALL_TABS = [...BASE_TABS, ...STUDIO_TABS];
  const validIds = new Set(ALL_TABS.map((t) => t.id));
  const isStudioTab = (id) => STUDIO_TABS.some((t) => t.id === id);
  const _initTab = host.initialTab === "studio" ? "specchio" : (validIds.has(host.initialTab) ? host.initialTab : "oggi");
  const st = {
    tab: _initTab,
    forecast: null,
    analytics: null,
    wardrobe: [],
    armadioItems: [],
    geoResults: [],
    geoBusy: false,
    geoErr: "",
    savedLocations: [],
    selectedSavedId: Number(localStorage.getItem("mai_meteo_selected_saved_id") || 0) || null,
    savedForecast: null,
    savedFcLoading: false,
    savedFcStale: false,
    showSaved7d: false,
    showAddLocPanel: false,
    lastSavedBanner: null,
    travelLoc: null,
    mirrorPhoto: null,
    mirrorRes: null,
    mirrorBusy: false,
    mirrorErr: "",
    visionStatus: null,
    loadError: "",
  };

  function shortLoc(s) {
    return String(s || "").split(",")[0].trim() || String(s || "");
  }

  function todayItalianLabel() {
    try {
      const s = new Date().toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long" });
      return s.charAt(0).toUpperCase() + s.slice(1);
    } catch (_) {
      return new Date().toISOString().slice(0, 10);
    }
  }

  function formatDayLabel(isoDate) {
    try {
      const d = new Date(`${isoDate}T12:00:00`);
      const s = d.toLocaleDateString("it-IT", { weekday: "short", day: "numeric", month: "short" });
      return s.charAt(0).toUpperCase() + s.slice(1);
    } catch (_) {
      return isoDate;
    }
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function iconSvg(key) {
    const m = {
      sun: `<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2"/>`,
      partly: `<circle cx="9" cy="9" r="3"/><path d="M13 18h5a3 3 0 0 0 0-6 4 4 0 0 0-7.5-1.5"/>`,
      cloud: `<path d="M17.5 19H9a5 5 0 0 1 0-10 4 4 0 0 1 7.7-1A3.5 3.5 0 0 1 17.5 19z"/>`,
      rain: `<path d="M17.5 15H9a5 5 0 0 1 0-10 4 4 0 0 1 7.7-1A3.5 3.5 0 0 1 17.5 15z"/><path d="M9 18l-1 3M13 18l-1 3M17 18l-1 3"/>`,
      snow: `<path d="M17.5 15H9a5 5 0 0 1 0-10 4 4 0 0 1 7.7-1A3.5 3.5 0 0 1 17.5 15z"/><circle cx="9" cy="19" r="1"/><circle cx="14" cy="20" r="1"/>`,
      storm: `<path d="M17.5 15H9a5 5 0 0 1 0-10 4 4 0 0 1 7.7-1A3.5 3.5 0 0 1 17.5 15z"/><path d="M13 15l-2 4h3l-2 4"/>`,
    };
    return `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${m[key] || m.partly}</svg>`;
  }

  async function loadForecast(refresh = false) {
    st.loadError = "";
    try {
      const p = new URLSearchParams();
      if (refresh) p.set("refresh", "1");
      if (st.travelLoc) {
        p.set("lat", String(st.travelLoc.lat));
        p.set("lon", String(st.travelLoc.lon));
        p.set("name", String(st.travelLoc.name));
      }
      const qs = p.toString();
      st.forecast = await host.api(`/api/p/meteo_outfit/forecast${qs ? `?${qs}` : ""}`);
    } catch (err) {
      st.loadError = String((err && err.message) || err);
      st.forecast = { configured: false, days: [], error: st.loadError };
    }
  }
  async function loadSavedLocations() {
    try {
      const res = await host.api("/api/p/meteo_outfit/locations/saved");
      st.savedLocations = res.locations || [];
      try { localStorage.setItem("mai_meteo_saved_locations", JSON.stringify(st.savedLocations)); } catch (_) {}
    } catch (_) {
      try {
        st.savedLocations = JSON.parse(localStorage.getItem("mai_meteo_saved_locations") || "[]");
      } catch (__) {
        st.savedLocations = [];
      }
    }
    if (st.savedLocations.length) {
      if (!st.savedLocations.some((l) => Number(l.id) === Number(st.selectedSavedId))) {
        st.selectedSavedId = Number(st.savedLocations[0].id);
        try { localStorage.setItem("mai_meteo_selected_saved_id", String(st.selectedSavedId)); } catch (_) {}
      }
    } else {
      st.selectedSavedId = null;
      st.savedForecast = null;
    }
  }

  async function loadSavedForecast(loc, refresh = false) {
    if (!loc) { st.savedForecast = null; return; }
    const cacheKey = `mai_meteo_saved_fc_${loc.id}`;
    st.savedFcLoading = true;
    st.savedFcStale = false;
    try {
      const cached = JSON.parse(localStorage.getItem(cacheKey) || "null");
      if (cached) { st.savedForecast = cached; st.savedFcStale = true; }
    } catch (_) {}
    if (st.tab === "luoghi") render();
    try {
      const p = new URLSearchParams({ lat: String(loc.lat), lon: String(loc.lon), name: String(loc.name) });
      if (refresh) p.set("refresh", "1");
      const data = await host.api(`/api/p/meteo_outfit/forecast?${p.toString()}`, { timeoutMs: 9000 });
      st.savedForecast = data;
      st.savedFcStale = Boolean(data && data.stale);
      try { localStorage.setItem(cacheKey, JSON.stringify(data)); } catch (_) {}
    } catch (_) {
      st.savedFcStale = true;
    } finally {
      st.savedFcLoading = false;
      if (st.tab === "luoghi") render();
    }
  }
  async function loadAnalytics() {
    try { st.analytics = await host.api("/api/p/meteo_outfit/analytics"); } catch (_) { st.analytics = null; }
  }
  async function loadWardrobe() {
    try {
      const res = await host.api("/api/p/meteo_outfit/wardrobe");
      st.wardrobe = res.items || [];
      st.armadioItems = res.armadio_items || [];
    } catch (_) { st.wardrobe = []; st.armadioItems = []; }
    await loadSavedLocations();
  }

  function renderLocationBar() {
    const fc = st.forecast || {};
    return `
      <div class="card" style="padding:10px 12px;">
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <input id="moTopGeoInp" type="text" class="input" placeholder="Scegli / Cerca località…" style="flex:1;min-width:150px;" />
          <button type="button" class="btn sm primary" id="moTopGeoBtn">Cerca</button>
          ${st.travelLoc ? `<button type="button" class="btn sm ghost" id="moBackHomeBtn">← Torna a casa (${esc(fc.home_location_name || "Base")})</button>` : ""}
        </div>
        ${st.travelLoc ? `<div class="muted" style="font-size:11.5px;margin-top:6px;">Stai guardando: <strong>${esc(st.travelLoc.name)}</strong> (senza modificare la località base).</div>` : ""}
        ${st.lastSavedBanner ? `
          <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 8px;border:1px solid var(--ok,#22C55E);font-size:12px;">
            <span>${st.lastSavedBanner.already ? "Già salvato" : "Salvato"}: <strong>${esc(st.lastSavedBanner.name)}</strong></span>
            <button type="button" class="btn sm ghost" id="moOpenSavedBannerBtn">Apri Luoghi →</button>
          </div>` : ""}
        ${st.geoErr ? `<div class="muted" style="font-size:12px;margin-top:6px;color:var(--danger);">${esc(st.geoErr)}</div>` : ""}
        ${st.geoResults.length ? `
          <div style="margin-top:8px;border-top:var(--border);padding-top:6px;display:grid;gap:6px;">
            ${st.geoResults.map((g, i) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px;">
                <span><strong>${esc(g.name)}</strong> <span class="muted">${esc(g.country || "")}</span></span>
                <span style="display:flex;gap:4px;flex-wrap:wrap;">
                  <button type="button" class="btn sm ghost" data-mo-view="${i}">Vedi qui</button>
                  <button type="button" class="btn sm ghost" data-mo-save="${i}">★ Salva luogo</button>
                  <button type="button" class="btn sm primary" data-pick-geo="${i}">Imposta come predefinita</button>
                </span>
              </div>`).join("")}
          </div>` : ""}
      </div>`;
  }

  function renderWeightBar(level) {
    return `<span style="display:inline-flex;gap:3px;vertical-align:middle;">${
      [1, 2, 3, 4, 5].map((i) => `<span style="display:inline-block;width:10px;height:6px;background:${i <= level ? "var(--accent)" : "var(--line)"};"></span>`).join("")
    }</span>`;
  }

  function renderComp(comp) {
    if (!comp) return "";
    const rows = [["Base", comp.base], ["Medio", comp.mid], ["Esterno", comp.outer], ["Pantaloni", comp.bottom], ["Scarpe", comp.shoes], ["Extra", comp.accessories]].filter(([, v]) => v && v !== "Nessuno");
    return rows.map(([k, v]) => `<div style="font-size:12px;padding:2px 0;"><span class="muted">${k}:</span> ${esc(v)}</div>`).join("");
  }

  function renderOggi() {
    const fc = st.forecast;
    if (!fc || !fc.configured) {
      return `
        <div class="card">
          <h3>Località non ancora impostata</h3>
          <p class="muted">Vai su <strong>Località &amp; Capi</strong> per cercare la tua città (Open-Meteo, senza API key).</p>
          <button class="btn primary sm" id="moGoLoc">Imposta località →</button>
        </div>`;
    }
    const today = (fc.days || [])[0];
    if (!today) return `${renderLocationBar()}<div class="card muted">Previsioni non disponibili offline (${esc(fc.error || st.loadError || "")}).</div>`;
    const cur = fc.current || {};
    const periods = ["mattina", "pomeriggio", "sera"].map((k) => today.periods && today.periods[k]).filter(Boolean);
    const matched = (today.day_outfit && Array.isArray(today.day_outfit.matched_garments)) ? today.day_outfit.matched_garments : [];

    return `
      ${renderLocationBar()}
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="color:var(--accent-text);">${iconSvg(today.icon)}</span>
            <div>
              <div class="muted" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;">${esc(todayItalianLabel())}</div>
              <div style="font-weight:700;">${esc(shortLoc(fc.location_name))} ${fc.stale ? '<span class="badge warn">CACHE</span>' : ""}</div>
              <div class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;">
                Adesso ${cur.temp_c ?? cur.temperature_2m ?? today.temp_max}°C · percep. ${cur.apparent_temp_c ?? cur.apparent_temperature ?? cur.temp_c ?? today.temp_max}° · min ${today.temp_min}° / max ${today.temp_max}° · pioggia ${today.rain_prob_pct}% · vento ${today.wind_kmh} km/h
                ${fc.reliability_pct ? ` · <span style="color:var(--text);">Affidabilità ${fc.reliability_pct}%</span>${fc.stale ? " (stima)" : ""}` : ""}
              </div>
            </div>
          </div>
          <div style="font-size:12px;font-variant-numeric:tabular-nums;margin-top:10px;padding:12px 14px;border-radius:16px;background:var(--surface-high,var(--bg-elevated));">
            Offset termico: <strong>${(fc.profile && fc.profile.personal_temp_offset_c > 0 ? "+" : "") + ((fc.profile && fc.profile.personal_temp_offset_c) || 0)}°C</strong>
          </div>
        </div>
        ${today.day_outfit && today.day_outfit.onion_alert ? `<div style="margin-top:10px;padding:10px 14px;border-radius:14px;background:var(--accent-soft);font-size:12px;">${esc(today.day_outfit.notes_it)}</div>` : ""}
      </div>

      <div class="grid-3" style="gap:14px;margin-top:14px;">
        ${periods.map((p) => `
          <div class="card" style="margin:0 0 14px 0;padding:16px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="text-transform:uppercase;font-size:12px;letter-spacing:0.04em;">${esc(p.period)}</strong>
              <span style="font-variant-numeric:tabular-nums;font-weight:700;">${p.temp_c}°C</span>
            </div>
            <div class="muted" style="font-size:11.5px;margin:2px 0 8px;font-variant-numeric:tabular-nums;">
              percep. ${p.apparent_temp_c}° · pioggia ${p.rain_prob_pct}% · ${esc(p.condition)}${p.reliability_pct ? ` · aff. ${p.reliability_pct}%` : ""}
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <span style="font-size:12px;font-weight:600;color:var(--accent-text);">${esc(p.outfit.weight_label)}</span>
              ${renderWeightBar(p.outfit.weight_level)}
            </div>
            ${renderComp(p.outfit.composition)}
            <div class="mai-rating-bar" style="gap:6px;margin-top:8px;">
              <button class="btn sm ghost" data-fb-p="${esc(p.period)}" data-fb-f="freddo" data-fb-t="${p.apparent_temp_c}" data-fb-w="${p.outfit.weight_level}">Ho freddo</button>
              <button class="btn sm primary" data-fb-p="${esc(p.period)}" data-fb-f="perfetto" data-fb-t="${p.apparent_temp_c}" data-fb-w="${p.outfit.weight_level}">Perfetto</button>
              <button class="btn sm ghost" data-fb-p="${esc(p.period)}" data-fb-f="caldo" data-fb-t="${p.apparent_temp_c}" data-fb-w="${p.outfit.weight_level}">Ho caldo</button>
            </div>
          </div>`).join("")}
      </div>
      ${matched.length ? `
        <div class="card" style="margin-top:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span class="label">Dal tuo Armadio (${matched.length})</span>
            <a href="#/app/armadio" class="btn sm ghost" style="text-decoration:none;">Apri in Armadio →</a>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px;">
            ${matched.map((mg) => `
              <div style="border:var(--border);padding:6px;background:var(--bg-elevated);">
                ${mg.image_filename ? `<img src="/api/p/armadio/media/${esc(mg.image_filename)}" style="width:100%;height:70px;object-fit:cover;margin-bottom:4px;" />` : ""}
                <div style="font-size:12px;font-weight:600;">${esc(mg.name)}</div>
                <div class="muted" style="font-size:10.5px;">${esc(mg.primary_color || "—")} · P${mg.warmth_level}/5</div>
              </div>`).join("")}
          </div>
        </div>` : ""}`;
  }

  function render7Giorni() {
    const days = (st.forecast && st.forecast.days) || [];
    if (!days.length) return `<div class="card muted">Imposta una località per vedere i prossimi 7 giorni.</div>`;
    return days.map((d) => {
      const pList = ["mattina", "pomeriggio", "sera"].map((k) => d.periods && d.periods[k]).filter(Boolean);
      return `
      <details class="card" style="padding:10px 12px;">
        <summary style="cursor:pointer;display:flex;justify-content:space-between;align-items:center;gap:8px;list-style:none;flex-wrap:wrap;">
          <span style="display:flex;align-items:center;gap:8px;">
            ${iconSvg(d.icon)}
            <strong style="font-variant-numeric:tabular-nums;">${esc(formatDayLabel(d.date))}</strong>
            <span class="muted" style="font-size:12px;">${esc(d.condition)}</span>
          </span>
          <span style="font-variant-numeric:tabular-nums;font-size:12.5px;">
            ${d.temp_min}° / <strong>${d.temp_max}°C</strong> · Δ${d.thermal_swing_c}° · pioggia ${d.rain_prob_pct}%${d.reliability_pct ? ` · aff. ${d.reliability_pct}%` : ""} · <span style="color:var(--accent-text);">${esc(d.day_outfit.weight_label)}</span>
          </span>
        </summary>
        <div style="margin-top:10px;border-top:1px solid var(--line);padding-top:8px;display:grid;gap:8px;">
          ${pList.length ? pList.map((p) => `
            <div style="padding:6px 8px;border:1px solid var(--line);background:var(--bg-elevated);font-size:12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong style="text-transform:uppercase;font-size:11px;letter-spacing:.04em;">${esc(p.period)}</strong>
                <span style="font-variant-numeric:tabular-nums;"><strong>${p.temp_c}°C</strong> · percep. ${p.apparent_temp_c}° · pioggia ${p.rain_prob_pct}%</span>
              </div>
              <div class="muted" style="font-size:11.5px;margin-top:2px;">${esc(p.condition)} · <span style="color:var(--accent-text);">${esc(p.outfit ? p.outfit.weight_label : "")}</span></div>
            </div>`).join("") : renderComp(d.day_outfit.composition)}
          <div class="muted" style="font-size:11.5px;">${esc(d.day_outfit.notes_it)}</div>
        </div>
      </details>`;
    }).join("");
  }

  function renderSpecchio() {
    const r = st.mirrorRes;
    const vs = st.visionStatus;
    const vsLine = vs
      ? `<div class="muted" style="font-size:11.5px;margin-bottom:8px;font-variant-numeric:tabular-nums;">Vision: <strong style="color:${vs.files_found ? "var(--ok)" : "var(--accent-text)"};">${vs.files_found ? "pronto offline" : "non configurato"}</strong> · ${esc(vs.model_label || "—")}${vs.last_run_sec ? ` · ultimo: ${vs.last_run_sec}s` : ""}${vs.last_error ? ` · err: ${esc(vs.last_error)}` : ""}</div>`
      : "";
    return `
      <div class="card">
        <span class="label">Check foto allo specchio (Vision locale — privacy totale)</span>
        ${vsLine}
        <p class="muted" style="font-size:12px;margin:4px 0 8px;">La foto viene compressa sul telefono (max 1280px JPEG) ed eliminata dal PC subito dopo l'analisi.</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <select id="moMirrorPeriod" class="input" style="max-width:160px;">
            <option value="adesso">Adesso</option>
            <option value="mattina">Mattina</option>
            <option value="pomeriggio">Pomeriggio</option>
            <option value="sera">Sera</option>
            <option value="giornata">Tutta la giornata</option>
          </select>
          <label class="btn sm" style="cursor:pointer;">Scatta foto<input id="moMirrorFile" type="file" accept="image/*" capture="environment" style="display:none;" /></label>
          <label class="btn sm" style="cursor:pointer;">Galleria<input id="moMirrorGalFile" type="file" accept="image/*" style="display:none;" /></label>
          <button class="btn sm primary" id="moMirrorGo" ${st.mirrorBusy ? "disabled" : ""}>${st.mirrorBusy ? "Analizzo…" : "Analizza outfit"}</button>
          ${st.mirrorPhoto ? `<button class="btn sm ghost" id="moMirrorClear" type="button" ${st.mirrorBusy ? "disabled" : ""}>Rimuovi foto</button>` : ""}
        </div>
        ${st.mirrorPhoto ? `
          <div style="margin-top:8px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:6px 8px;border:var(--border);background:var(--bg-elevated);">
            <img src="${st.mirrorPhoto.dataUrl}" alt="Anteprima outfit" style="max-height:76px;border:var(--border);" />
            <div style="font-size:12px;">
              <strong>${esc(st.mirrorPhoto.name)}</strong>
              <div class="muted">${st.mirrorPhoto.sizeKB} KB · pronta per Vision PC</div>
            </div>
          </div>` : ""}
        ${st.mirrorBusy ? `<div style="margin-top:8px;padding:8px;border:1px solid var(--line-strong);font-size:12px;" class="muted">Caricamento e analisi locale in corso (a freddo può richiedere 15–45s)…</div>` : ""}
        ${st.mirrorErr ? `<div style="margin-top:8px;padding:8px;border:1px solid var(--danger);font-size:12px;color:var(--danger);">${esc(st.mirrorErr)}</div>` : ""}
        ${r ? (r.ok ? `
          <div style="margin-top:12px;padding:10px;border:1px solid var(--accent);background:var(--bg-elevated);">
            <div style="font-weight:800;font-size:16px;text-transform:uppercase;color:var(--accent-text);margin-bottom:6px;">Verdetto: ${esc(r.analysis.verdict)}</div>
            <div style="font-size:12.5px;"><strong>Match termico:</strong> ${esc(r.analysis.weight_match || "—")}</div>
            <div style="font-size:12.5px;"><strong>Capi rilevati:</strong> ${(r.analysis.detected_items || []).join(", ") || "—"}</div>
            ${(r.analysis.detected_items || []).length ? `<button type="button" class="btn sm ghost" id="moSaveMirrorToArmadio" style="margin-top:6px;">+ Salva i capi mancanti nell'Armadio</button>` : ""}
            ${(r.analysis.missing_items || []).length ? `<div style="font-size:12.5px;color:var(--accent-text);"><strong>Manca:</strong> ${r.analysis.missing_items.join(", ")}</div>` : ""}
            ${(r.analysis.excess_items || []).length ? `<div style="font-size:12.5px;"><strong>C'è troppo:</strong> ${r.analysis.excess_items.join(", ")}</div>` : ""}
            <div style="font-size:12.5px;margin-top:4px;">${esc(r.analysis.style_notes || "")}</div>
            ${r.analysis.quick_fix ? `<div style="font-size:12.5px;margin-top:4px;font-weight:600;">Ritocco rapido: ${esc(r.analysis.quick_fix)}</div>` : ""}
          </div>` : `
          <div style="margin-top:10px;padding:8px;border:var(--border);font-size:12.5px;" class="muted">
            <strong>Vision non pronta (${esc(r.reason)}):</strong> ${esc(r.hint || "")}
          </div>`) : ""}
      </div>`;
  }

  function renderHourlySvg(pts) {
    if (!pts || !pts.length) return `<div class="muted" style="font-size:12px;">Imposta località per la curva 24h.</div>`;
    const allT = pts.flatMap((p) => [p.temp_c, p.apparent_c]);
    const minT = Math.min(...allT) - 2, maxT = Math.max(...allT) + 2;
    const span = maxT - minT || 1;
    const step = pts.length > 1 ? 260 / (pts.length - 1) : 0;
    const lineT = pts.map((p, i) => `${16 + i * step},${74 - Math.round(((p.temp_c - minT) / span) * 58)}`).join(" ");
    const lineA = pts.map((p, i) => `${16 + i * step},${74 - Math.round(((p.apparent_c - minT) / span) * 58)}`).join(" ");
    return `
      <svg class="svg-chart" viewBox="0 0 292 88">
        <line x1="16" y1="74" x2="278" y2="74" stroke="var(--line-strong)" stroke-width="1"/>
        <polyline fill="none" stroke="var(--text)" stroke-width="2" points="${lineT}"/>
        <polyline fill="none" stroke="var(--accent)" stroke-width="1.8" stroke-dasharray="4 2" points="${lineA}"/>
        <text x="16" y="13" fill="var(--text-muted)" font-size="8.5">${maxT.toFixed(0)}°C (solido: reale · tratteggiato: percep.)</text>
        <text x="16" y="85" fill="var(--text-muted)" font-size="8.5">${esc(pts[0].hour)}</text>
        <text x="278" y="85" text-anchor="end" fill="var(--text-muted)" font-size="8.5">${esc(pts[pts.length - 1].hour)}</text>
      </svg>`;
  }

  function renderComfortSvg(scatter) {
    if (!scatter || !scatter.length) return `<div class="muted" style="font-size:12px;">Dai qualche feedback (Freddo/Perfetto/Caldo) per costruire il grafico comfort.</div>`;
    const colorMap = { molto_freddo: "#3B82F6", freddo: "#60A5FA", perfetto: "var(--ok)", caldo: "var(--warn)", molto_caldo: "var(--accent)" };
    const dots = scatter.map((p) => {
      const cx = 24 + Math.round(((Math.max(-5, Math.min(35, p.temp_c)) + 5) / 40) * 240);
      const cy = 78 - Math.round(((p.weight_level - 1) / 4) * 56);
      return `<circle cx="${cx}" cy="${cy}" r="4.5" fill="${colorMap[p.feeling] || "var(--accent)"}"><title>${p.temp_c}°C · Liv ${p.weight_level} (${p.feeling})</title></circle>`;
    }).join("");
    return `
      <svg class="svg-chart" viewBox="0 0 286 92">
        <line x1="22" y1="78" x2="270" y2="78" stroke="var(--line-strong)" stroke-width="1"/>
        <line x1="22" y1="14" x2="22" y2="78" stroke="var(--line-strong)" stroke-width="1"/>
        ${dots}
        <text x="22" y="89" fill="var(--text-muted)" font-size="8">-5°C</text>
        <text x="270" y="89" text-anchor="end" fill="var(--text-muted)" font-size="8">35°C</text>
      </svg>`;
  }

  function renderGrafici() {
    const a = st.analytics;
    if (!a) return `<div class="card muted">Caricamento grafici…</div>`;
    return `
      <div class="grid-3" style="gap:8px;margin-bottom:10px;font-variant-numeric:tabular-nums;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">OFFSET PERSONALE</div>
          <div style="font-size:22px;font-weight:800;color:var(--accent-text);">${a.profile.personal_temp_offset_c > 0 ? "+" : ""}${a.profile.personal_temp_offset_c}°C</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">FEEDBACK PERFETTO</div>
          <div style="font-size:22px;font-weight:700;">${a.feedback_pct.perfetto}%</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">FREDDO / CALDO</div>
          <div style="font-size:18px;font-weight:700;">${a.feedback_pct.freddo}% / ${a.feedback_pct.caldo}%</div>
        </div>
      </div>
      <div class="grid-2" style="gap:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Curva 24h temperatura &amp; percepita</span>
          ${renderHourlySvg(a.hourly_24)}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Comfort termico personale</span>
          ${renderComfortSvg(a.thermal_scatter)}
        </div>
      </div>`;
  }

  function renderGuardaroba() {
    const prof = (st.forecast && st.forecast.profile) || { personal_temp_offset_c: 0 };
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="label" style="margin:0;">Località Meteo (Base)</span>
          <button type="button" class="btn sm ghost" id="moGotoLuoghiBtn">Gestisci i tuoi Luoghi salvati (${st.savedLocations.length}) →</button>
        </div>
        <div style="display:flex;gap:8px;margin-top:6px;flex-wrap:wrap;">
          <input id="moGeoInp" type="search" class="input" style="flex:1;min-width:180px;" placeholder="Cerca città (es. Milano, Roma, Torino…)" />
          <button class="btn sm primary" id="moGeoBtn">Cerca</button>
        </div>
        ${st.lastSavedBanner ? `
          <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 8px;border:1px solid var(--ok,#22C55E);font-size:12px;">
            <span>${st.lastSavedBanner.already ? "Già salvato" : "Salvato"}: <strong>${esc(st.lastSavedBanner.name)}</strong></span>
            <button type="button" class="btn sm ghost" id="moOpenSavedBannerBtn">Apri Luoghi →</button>
          </div>` : ""}
        ${st.geoErr ? `<div class="muted" style="font-size:12px;margin-top:6px;color:var(--danger);">${esc(st.geoErr)}</div>` : ""}
        ${st.geoResults.length ? `
          <div style="margin-top:8px;border:var(--border);padding:6px;">
            ${st.geoResults.map((g, i) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px solid var(--line);font-size:12.5px;">
                <span>${esc(g.name)} (${Number(g.lat).toFixed(2)}, ${Number(g.lon).toFixed(2)})</span>
                <button class="btn sm primary" data-pick-geo="${i}">Usa questa</button>
              </div>`).join("")}
          </div>` : ""}
        <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;font-size:12px;">
          <span class="muted">Offset termico appreso: <strong>${prof.personal_temp_offset_c}°C</strong></span>
          <button class="btn sm ghost" id="moResetOff">Reset offset (0°C)</button>
        </div>
      </div>

      <div class="card">
        <span class="label">Guardaroba personale (opzionale)</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:8px 0;">
          <input id="moWdName" type="text" class="input" style="flex:1;min-width:140px;" placeholder="Es. Giacca Gore-Tex" />
          <select id="moWdLayer" class="input" style="max-width:120px;">
            ${["base", "mid", "outer", "bottom", "shoes", "accessory"].map((l) => `<option value="${l}">${l}</option>`).join("")}
          </select>
          <input id="moWdWarm" type="number" min="1" max="5" value="3" class="input" style="width:58px;" title="Calore 1-5" />
          <label style="font-size:12px;display:flex;align-items:center;gap:4px;"><input type="checkbox" id="moWdRain" /> Pioggia</label>
          <button class="btn sm primary" id="moWdAdd">+ Aggiungi</button>
        </div>
        ${st.wardrobe.map((w) => `
          <div style="display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line);font-size:12.5px;">
            <span><strong>${esc(w.name)}</strong> <span class="badge" style="font-size:10px;">${esc(w.layer)}</span> · calore ${w.warmth_level}/5 ${w.rainproof ? "· rainproof" : ""}</span>
            <button class="btn sm ghost" data-del-wd="${w.id}">×</button>
          </div>`).join("") || `<div class="muted" style="font-size:12px;">Se vuoto, il motore suggerisce capi standard generici.</div>`}
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <span class="label" style="margin:0;">Ponte Armadio reale (${st.armadioItems.length})</span>
          <a href="#/app/armadio" class="btn sm ghost" style="text-decoration:none;">Apri Armadio →</a>
        </div>
        ${st.armadioItems.length ? `
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:6px;">
            ${st.armadioItems.slice(0, 12).map((ai) => `
              <div style="border:1px solid var(--line);padding:6px;font-size:11.5px;background:var(--bg-elevated);">
                <strong>${esc(ai.name)}</strong>
                <div class="muted" style="font-size:10.5px;">${esc(ai.category)} · ${esc(ai.primary_color || "—")} · ${esc(ai.clean_status || "")}</div>
              </div>`).join("")}
          </div>` : `<div class="muted" style="font-size:12px;">Nessun capo attivo rilevato in Armadio (o plugin dormiente).</div>`}
      </div>`;
  }

  function renderLuoghi() {
    const locs = st.savedLocations || [];
    const curLoc = locs.find((l) => Number(l.id) === Number(st.selectedSavedId)) || locs[0] || null;
    const fc = st.savedForecast;
    const showAdd = st.showAddLocPanel || !locs.length;

    const addBox = showAdd ? `
      <div class="card" style="padding:10px 12px;">
        <span class="label">Cerca e salva un nuovo luogo</span>
        <div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap;">
          <input id="moLuoghiGeoInp" type="search" class="input" style="flex:1;min-width:160px;" placeholder="Es. Milano, Roma, Tokyo…" />
          <button type="button" class="btn sm primary" id="moLuoghiGeoBtn">Cerca</button>
        </div>
        ${st.geoErr ? `<div class="muted" style="font-size:12px;margin-top:6px;color:var(--danger);">${esc(st.geoErr)}</div>` : ""}
        ${st.geoResults.length ? `
          <div style="margin-top:8px;border-top:var(--border);padding-top:6px;display:grid;gap:6px;">
            ${st.geoResults.map((g, i) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px;">
                <span><strong>${esc(g.name)}</strong> <span class="muted">${esc(g.country || "")}</span></span>
                <button type="button" class="btn sm primary" data-mo-save-open="${i}">★ Salva</button>
              </div>`).join("")}
          </div>` : ""}
      </div>` : "";

    if (!locs.length) {
      return `
        <div class="card">
          <div style="font-weight:700;margin-bottom:4px;">Nessun luogo salvato ancora</div>
          <div class="muted" style="font-size:12px;">Cerca una città qui sotto per salvarla e controllarla con un tocco.</div>
        </div>
        ${addBox}`;
    }

    const cur = (fc && fc.current) || {};
    const d0 = (fc && fc.days && fc.days[0]) || null;
    const curTemp = cur.temp_c ?? cur.temperature_2m ?? (d0 ? d0.temp_max : "—");
    const curAppTemp = cur.apparent_temp_c ?? cur.apparent_temperature ?? curTemp;
    const curWind = cur.wind_kmh ?? cur.wind_speed_10m ?? 0;
    const pObj = (d0 && d0.periods && !Array.isArray(d0.periods)) ? d0.periods : null;
    const fasceArr = pObj ? ["mattina", "pomeriggio", "sera"].map((k) => pObj[k]).filter(Boolean) : [];
    const fasceHtml = fasceArr.map((p) => {
      const o = p.outfit || {};
      return `
        <div style="padding:8px 0;border-bottom:1px solid var(--line);font-size:12.5px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <strong style="text-transform:capitalize;">${esc(p.period || p.label)}</strong>
            <span style="font-variant-numeric:tabular-nums;">${esc(p.temp_c)}°C · percep. ${esc(p.apparent_temp_c)}° · peso ${esc(o.weight_level || "—")}/5</span>
          </div>
          <div class="muted" style="font-size:12px;margin-top:2px;">${esc(p.condition || "")}${o.weight_label ? ` · ${esc(o.weight_label)}` : ""}</div>
        </div>`;
    }).join("");

    const daysHtml = st.showSaved7d && fc && Array.isArray(fc.days) ? `
      <div style="margin-top:10px;border-top:var(--border);padding-top:8px;display:grid;gap:6px;">
        ${fc.days.map((d) => {
          const dp = (d.periods && !Array.isArray(d.periods)) ? ["mattina", "pomeriggio", "sera"].map((k) => d.periods[k]).filter(Boolean) : [];
          return `
          <div style="border-bottom:1px solid var(--line);padding-bottom:6px;font-size:12px;">
            <div style="display:flex;justify-content:space-between;font-variant-numeric:tabular-nums;">
              <strong>${esc(formatDayLabel(d.date))}</strong>
              <span>${esc(d.condition || "")}</span>
              <span><strong>${esc(d.temp_min)}° / ${esc(d.temp_max)}°</strong> · ${esc(d.rain_prob_pct || 0)}%</span>
            </div>
            ${dp.length ? `<div class="muted" style="font-size:11px;margin-top:3px;font-variant-numeric:tabular-nums;">${dp.map((x) => `${esc(x.period.slice(0,3))}: ${esc(x.temp_c)}°`).join(" · ")}</div>` : ""}
          </div>`;
        }).join("")}
      </div>` : "";

    return `
      <div class="card" style="padding:10px 12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap;">
          <label for="moSavedSelect" class="label" style="margin:0;">Luoghi salvati (${locs.length})</label>
          <button type="button" class="btn sm ghost" id="moToggleAddLocBtn">${showAdd ? "Chiudi" : "+ Aggiungi luogo"}</button>
        </div>
        <select id="moSavedSelect" class="input" style="width:100%;">
          ${locs.map((l) => `<option value="${l.id}" ${Number(l.id) === Number(curLoc.id) ? "selected" : ""}>${esc(shortLoc(l.name))}</option>`).join("")}
        </select>
      </div>
      ${addBox}
      ${curLoc ? `
        <div class="card" id="moSavedDetailCard">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
            <div>
              <div class="muted" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;">${esc(todayItalianLabel())}</div>
              <div style="font-size:16px;font-weight:800;">${esc(shortLoc(curLoc.name))}</div>
              <div class="muted" style="font-size:12px;">${st.savedFcLoading ? `Caricamento meteo di ${esc(shortLoc(curLoc.name))}…` : (st.savedFcStale ? "Dati in cache" : (cur.condition || "—"))}</div>
            </div>
            ${fc ? `<div style="font-size:24px;font-weight:800;font-variant-numeric:tabular-nums;">${esc(curTemp)}°C</div>` : ""}
          </div>
          ${fc ? `
            <div class="muted" style="font-size:12px;margin-top:6px;font-variant-numeric:tabular-nums;">
              Percepita ${esc(curAppTemp)}° · Min/Max ${d0 ? `${esc(d0.temp_min)}°/${esc(d0.temp_max)}°` : "—"} · Pioggia ${d0 ? esc(d0.rain_prob_pct || 0) : 0}% · Vento ${esc(curWind)} km/h${fc.reliability_pct ? ` · Affidabilità ${fc.reliability_pct}%` : ""}
            </div>
            <div style="margin-top:8px;">${fasceHtml}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
              <button type="button" class="btn sm ghost" id="moSavedToggle7dBtn">${st.showSaved7d ? "Nascondi 7 giorni" : "Mostra 7 giorni"}</button>
              <button type="button" class="btn sm" id="moSavedRefreshBtn">↻ Aggiorna</button>
              <button type="button" class="btn sm primary" id="moSavedSetDefaultBtn">★ Imposta predefinita</button>
              <button type="button" class="btn sm ghost mai-card-danger-action" id="moSavedDeleteBtn" style="margin-left:auto;color:var(--danger);">✕ Rimuovi</button>
            </div>
            ${daysHtml}
          ` : `<div class="muted" style="margin-top:8px;font-size:12px;">${st.savedFcLoading ? "Recupero previsioni…" : "Meteo non disponibile offline."}</div>`}
        </div>` : ""}`;
  }

  function render() {
    if (st.tab === "oggi") container.innerHTML = renderOggi();
    else if (st.tab === "7giorni") container.innerHTML = render7Giorni();
    else if (st.tab === "luoghi") container.innerHTML = renderLuoghi();
    else if (st.tab === "specchio") container.innerHTML = renderSpecchio();
    else if (st.tab === "grafici") container.innerHTML = renderGrafici();
    else container.innerHTML = renderGuardaroba();
    bind();
  }

  async function compressImageToB64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => {
          const max = 1280;
          let w = img.width, h = img.height;
          if (w > max || h > max) {
            if (w >= h) { h = Math.round((h * max) / w); w = max; }
            else { w = Math.round((w * max) / h); h = max; }
          }
          const cv = document.createElement("canvas");
          cv.width = w; cv.height = h;
          cv.getContext("2d").drawImage(img, 0, 0, w, h);
          resolve(cv.toDataURL("image/jpeg", 0.82));
        };
        img.onerror = reject;
        img.src = reader.result;
      };
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
  }

  function bind() {
    const goL = container.querySelector("#moGoLoc");
    if (goL) goL.addEventListener("click", () => setTab("guardaroba", false));

    container.querySelectorAll("[data-fb-f]").forEach((b) => b.addEventListener("click", async () => {
      const res = await host.api("/api/p/meteo_outfit/feedback", {
        method: "POST",
        body: JSON.stringify({
          period: b.dataset.fbP,
          thermal_feeling: b.dataset.fbF,
          perceived_temp_c: Number(b.dataset.fbT),
          weight_level_suggested: Number(b.dataset.fbW),
        }),
      });
      host.toast(`Feedback salvato · Offset: ${res.personal_temp_offset_c}°C`);
      await loadForecast(false);
      render();
    }));

    const onPickMirror = async (inp) => {
      if (!inp || !inp.files || !inp.files[0]) return;
      const f = inp.files[0];
      try {
        const b64 = await compressImageToB64(f);
        st.mirrorPhoto = {
          name: f.name || "outfit.jpg",
          sizeKB: Math.max(1, Math.round((b64.length * 0.75) / 1024)),
          dataUrl: b64,
        };
        st.mirrorErr = "";
      } catch (err) {
        st.mirrorErr = `Impossibile leggere la foto: ${err.message}`;
      }
      render();
    };
    const mFile = container.querySelector("#moMirrorFile");
    const mGal = container.querySelector("#moMirrorGalFile");
    if (mFile) mFile.onchange = () => onPickMirror(mFile);
    if (mGal) mGal.onchange = () => onPickMirror(mGal);
    const mClr = container.querySelector("#moMirrorClear");
    if (mClr) mClr.addEventListener("click", () => {
      st.mirrorPhoto = null;
      st.mirrorRes = null;
      st.mirrorErr = "";
      render();
    });
    const mSaveArm = container.querySelector("#moSaveMirrorToArmadio");
    if (mSaveArm) mSaveArm.addEventListener("click", async () => {
      const det = (st.mirrorRes && st.mirrorRes.ok && st.mirrorRes.analysis && st.mirrorRes.analysis.detected_items) || [];
      if (!det.length) return;
      const items = det.map((nm) => ({ name: String(nm), category: "base", tags_source: "mirror_scan" }));
      const r = await host.api("/api/p/armadio/items/bulk", { method: "POST", body: JSON.stringify({ items }) });
      host.toast(`Armadio: aggiunti ${r.saved || 0} capi (già presenti ${r.skipped || 0})`);
    });

    const mGo = container.querySelector("#moMirrorGo");
    if (mGo) mGo.addEventListener("click", async () => {
      if (!st.mirrorPhoto || !st.mirrorPhoto.dataUrl) {
        st.mirrorErr = "Seleziona o scatta prima una foto con 'Scatta foto' o 'Galleria'.";
        render();
        return;
      }
      const periodVal = (container.querySelector("#moMirrorPeriod") || {}).value || "adesso";
      st.mirrorBusy = true;
      st.mirrorErr = "";
      render();
      const tid = window.MaiTasks ? window.MaiTasks.start({ id: "meteo_outfit_check", label: "Analisi foto outfit (Vision PC)…", pluginId: "meteo_outfit", route: "#/app/meteo_outfit/specchio" }) : null;
      try {
        const res = await host.api("/api/p/meteo_outfit/outfit-check", {
          method: "POST",
          timeoutMs: 160000,
          body: JSON.stringify({ image_base64: st.mirrorPhoto.dataUrl, period: periodVal }),
        });
        st.mirrorRes = res;
        if (tid) {
          if (res && res.ok) window.MaiTasks.finish(tid, { ok: true, message: "Analisi outfit completata" });
          else window.MaiTasks.fail(tid, (res && (res.hint || res.reason)) || "Vision non pronta");
        }
      } catch (err) {
        st.mirrorErr = `Errore analisi: ${err.name === "AbortError" ? "timeout locale (160s)" : (err.message || err)}`;
        if (tid) window.MaiTasks.fail(tid, st.mirrorErr);
      } finally {
        st.mirrorBusy = false;
        render();
      }
    });

    async function runGeocodeSearch(q, btnEl) {
      const clean = String(q || "").trim();
      if (clean.length < 2) {
        host.toast("Inserisci almeno 2 caratteri");
        return;
      }
      if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Cerco…"; }
      st.geoBusy = true;
      st.geoErr = "";
      st.geoQuery = clean;
      try {
        const res = await host.api(`/api/p/meteo_outfit/geocode?q=${encodeURIComponent(clean)}`, { timeoutMs: 9000 });
        st.geoResults = res.results || [];
        if (res.ok === false || res.error) st.geoErr = res.error || "Errore ricerca località";
        else if (!st.geoResults.length) st.geoErr = `Nessun risultato per "${clean}".`;
      } catch (err) {
        st.geoResults = [];
        st.geoErr = `Errore ricerca: ${err.name === "AbortError" ? "timeout (9s)" : (err.message || err)}`;
        host.toast(st.geoErr);
      } finally {
        st.geoBusy = false;
        render();
      }
    }

    const topGeoBtn = container.querySelector("#moTopGeoBtn");
    const topGeoInp = container.querySelector("#moTopGeoInp");
    if (topGeoBtn) topGeoBtn.addEventListener("click", () => runGeocodeSearch((topGeoInp || {}).value, topGeoBtn));
    if (topGeoInp) topGeoInp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runGeocodeSearch(topGeoInp.value, topGeoBtn); } });

    const backHome = container.querySelector("#moBackHomeBtn");
    if (backHome) backHome.addEventListener("click", async () => {
      st.travelLoc = null;
      await loadForecast(false);
      render();
    });
    container.querySelectorAll("[data-mo-view]").forEach((b) => b.addEventListener("click", async () => {
      const g = st.geoResults[Number(b.dataset.moView)];
      if (!g) return;
      st.travelLoc = { name: g.name, lat: g.lat, lon: g.lon };
      st.geoResults = [];
      st.geoErr = "";
      await loadForecast(false);
      render();
    }));
    container.querySelectorAll("[data-mo-save]").forEach((b) => b.addEventListener("click", async () => {
      const g = st.geoResults[Number(b.dataset.moSave)];
      if (!g) return;
      const res = await host.api("/api/p/meteo_outfit/locations/saved", {
        method: "POST",
        body: JSON.stringify({ name: g.name, lat: g.lat, lon: g.lon, country: g.country || "" }),
      });
      await loadSavedLocations();
      st.selectedSavedId = Number(res.id || st.selectedSavedId);
      try { localStorage.setItem("mai_meteo_selected_saved_id", String(st.selectedSavedId)); } catch (_) {}
      st.lastSavedBanner = { id: st.selectedSavedId, name: g.name, already: Boolean(res.already_existed) };
      host.toast(res.already_existed ? `Già salvato: ${g.name}` : `Salvato: ${g.name}`);
      render();
    }));
    const openSavedBanner = container.querySelector("#moOpenSavedBannerBtn");
    if (openSavedBanner) openSavedBanner.addEventListener("click", () => {
      st.lastSavedBanner = null;
      setTab("luoghi", false);
    });
    const gotoLuoghi = container.querySelector("#moGotoLuoghiBtn");
    if (gotoLuoghi) gotoLuoghi.addEventListener("click", () => setTab("luoghi", false));

    // Controlli tab Luoghi
    const savedSel = container.querySelector("#moSavedSelect");
    if (savedSel) savedSel.addEventListener("change", async () => {
      st.selectedSavedId = Number(savedSel.value);
      try { localStorage.setItem("mai_meteo_selected_saved_id", String(st.selectedSavedId)); } catch (_) {}
      const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId));
      await loadSavedForecast(loc, false);
    });
    const tAdd = container.querySelector("#moToggleAddLocBtn");
    if (tAdd) tAdd.addEventListener("click", () => { st.showAddLocPanel = !st.showAddLocPanel; render(); });
    const lGeoBtn = container.querySelector("#moLuoghiGeoBtn");
    const lGeoInp = container.querySelector("#moLuoghiGeoInp");
    if (lGeoBtn) lGeoBtn.addEventListener("click", () => runGeocodeSearch((lGeoInp || {}).value, lGeoBtn));
    if (lGeoInp) lGeoInp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runGeocodeSearch(lGeoInp.value, lGeoBtn); } });
    container.querySelectorAll("[data-mo-save-open]").forEach((b) => b.addEventListener("click", async () => {
      const g = st.geoResults[Number(b.dataset.moSaveOpen)];
      if (!g) return;
      const res = await host.api("/api/p/meteo_outfit/locations/saved", {
        method: "POST",
        body: JSON.stringify({ name: g.name, lat: g.lat, lon: g.lon, country: g.country || "" }),
      });
      await loadSavedLocations();
      st.selectedSavedId = Number(res.id);
      try { localStorage.setItem("mai_meteo_selected_saved_id", String(st.selectedSavedId)); } catch (_) {}
      st.geoResults = [];
      st.showAddLocPanel = false;
      const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId));
      host.toast(res.already_existed ? `Già salvato: ${g.name}` : `Salvato: ${g.name}`);
      await loadSavedForecast(loc, false);
    }));
    const s7Btn = container.querySelector("#moSavedToggle7dBtn");
    if (s7Btn) s7Btn.addEventListener("click", () => { st.showSaved7d = !st.showSaved7d; render(); });
    const sRefBtn = container.querySelector("#moSavedRefreshBtn");
    if (sRefBtn) sRefBtn.addEventListener("click", async () => {
      const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId));
      await loadSavedForecast(loc, true);
      host.toast("Meteo luogo aggiornato");
    });
    const sDefBtn = container.querySelector("#moSavedSetDefaultBtn");
    if (sDefBtn) sDefBtn.addEventListener("click", async () => {
      const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId));
      if (!loc) return;
      await host.api("/api/p/meteo_outfit/location", {
        method: "POST",
        body: JSON.stringify({ location_name: loc.name, lat: loc.lat, lon: loc.lon, timezone: "auto" }),
      });
      host.toast(`Predefinita impostata: ${loc.name}`);
      await loadForecast(true);
    });
    const sDelBtn = container.querySelector("#moSavedDeleteBtn");
    if (sDelBtn) sDelBtn.addEventListener("click", async () => {
      const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId));
      if (!loc) return;
      if (typeof confirm === "function" && !confirm(`Rimuovere "${loc.name}" dai luoghi salvati?`)) return;
      await host.api(`/api/p/meteo_outfit/locations/saved/${loc.id}`, { method: "DELETE" });
      try { localStorage.removeItem(`mai_meteo_saved_fc_${loc.id}`); } catch (_) {}
      await loadSavedLocations();
      const nxt = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId)) || st.savedLocations[0] || null;
      await loadSavedForecast(nxt, false);
      render();
    });
    const gBtn = container.querySelector("#moGeoBtn");
    const gInp = container.querySelector("#moGeoInp");
    if (gBtn) gBtn.addEventListener("click", () => runGeocodeSearch((gInp || {}).value, gBtn));
    if (gInp) gInp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runGeocodeSearch(gInp.value, gBtn); } });
    container.querySelectorAll("[data-pick-geo]").forEach((b) => b.addEventListener("click", async () => {
      const g = st.geoResults[Number(b.dataset.pickGeo)];
      await host.api("/api/p/meteo_outfit/location", {
        method: "POST",
        body: JSON.stringify({ location_name: g.name, lat: g.lat, lon: g.lon, timezone: g.timezone }),
      });
      st.geoResults = [];
      host.toast(`Località impostata: ${g.name}`);
      await loadForecast(true);
      setTab("oggi", false);
    }));
    const rsO = container.querySelector("#moResetOff");
    if (rsO) rsO.addEventListener("click", async () => {
      await host.api("/api/p/meteo_outfit/profile/reset", { method: "POST", body: "{}" });
      host.toast("Offset termico azzerato");
      await loadForecast(false);
      render();
    });
    const wAdd = container.querySelector("#moWdAdd");
    if (wAdd) wAdd.addEventListener("click", async () => {
      const name = (container.querySelector("#moWdName").value || "").trim();
      if (!name) return;
      await host.api("/api/p/meteo_outfit/wardrobe", {
        method: "POST",
        body: JSON.stringify({
          name,
          layer: container.querySelector("#moWdLayer").value,
          warmth_level: Number(container.querySelector("#moWdWarm").value || 3),
          rainproof: container.querySelector("#moWdRain").checked,
        }),
      });
      await loadWardrobe();
      render();
    });
    container.querySelectorAll("[data-del-wd]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/meteo_outfit/wardrobe/${Number(b.dataset.delWd)}`, { method: "DELETE" });
      await loadWardrobe();
      render();
    }));
  }

  function updateHeaderAndNav() {
    const inStudio = isStudioTab(st.tab);
    host.setNav(inStudio ? STUDIO_TABS : BASE_TABS, st.tab, (next) => setTab(next, false));
    host.setHeaderAction(
      inStudio
        ? `<div style="display:flex;gap:6px;"><button class="btn sm ghost" id="moHdrBase">← Base</button><button class="btn sm ghost" id="moHdrRefresh">↻</button></div>`
        : `<div style="display:flex;gap:6px;"><button class="btn sm ghost" id="moHdrStudio">Studio ↗</button><button class="btn sm ghost" id="moHdrRefresh">↻</button></div>`
    );
    const hr = document.getElementById("moHdrRefresh");
    if (hr) hr.addEventListener("click", async () => { await loadForecast(true); render(); host.toast("Meteo aggiornato"); });
    const hs = document.getElementById("moHdrStudio");
    if (hs) hs.addEventListener("click", () => setTab("specchio", false));
    const hb = document.getElementById("moHdrBase");
    if (hb) hb.addEventListener("click", () => setTab("oggi", false));
  }

  function setTab(tabId, fromRouter = false) {
    const resolved = tabId === "studio" ? "specchio" : tabId;
    st.tab = validIds.has(resolved) ? resolved : "oggi";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    updateHeaderAndNav();
    (async () => {
      if (st.tab === "specchio") { try { st.visionStatus = await host.api("/api/v1/vision/status"); } catch (_) {} }
      if (st.tab === "luoghi") {
        await loadSavedLocations();
        const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId)) || st.savedLocations[0] || null;
        if (loc) await loadSavedForecast(loc, false);
      }
      if (st.tab === "grafici") await loadAnalytics();
      if (st.tab === "guardaroba") await loadWardrobe();
      render();
      window.scrollTo(0, 0);
    })();
  }

  updateHeaderAndNav();
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  await loadForecast(false);
  if (st.tab === "luoghi") {
    await loadSavedLocations();
    const loc = st.savedLocations.find((l) => Number(l.id) === Number(st.selectedSavedId)) || st.savedLocations[0] || null;
    if (loc) await loadSavedForecast(loc, false);
  }
  if (st.tab === "grafici") await loadAnalytics();
  if (st.tab === "guardaroba") await loadWardrobe();
  render();
}
