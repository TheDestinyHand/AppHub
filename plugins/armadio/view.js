// Sub-app a schermo intero: Armadio (Guardaroba · + Aggiungi · Outfit · Statistiche)
export function mount(container, host) {
  const TABS = [
    { id: "guardaroba", label: "Guardaroba" },
    { id: "outfit", label: "Outfit" },
    { id: "studio", label: "Studio" },
    { id: "stats", label: "Statistiche" },
  ];
  const CAT_LABELS = { base: "Base", mid: "Mid", outer: "Outer", bottom: "Bottom", shoes: "Scarpe", accessory: "Accessorio" };
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const AVATAR_KEY = "apphub_armadio_avatar_v1";
  const DEFAULT_AVATAR = { body: "standard", skin: "#F1C27D", hairStyle: "corto", hairColor: "#2C222B" };
  const loadAvatarCfg = () => {
    try { return { ...DEFAULT_AVATAR, ...JSON.parse(localStorage.getItem(AVATAR_KEY) || "{}") }; }
    catch (_) { return { ...DEFAULT_AVATAR }; }
  };
  const COLOR_MAP_IT = {
    nero: "#1E1E22", bianco: "#F4F4F0", grigio: "#808088", blu: "#2563EB",
    navy: "#1E3A8A", azzurro: "#38BDF8", rosso: "#D52B1E", verde: "#15803D",
    oliva: "#556B2F", giallo: "#EAB308", arancione: "#EA580C", viola: "#7C3AED",
    rosa: "#EC4899", marrone: "#78350F", beige: "#D6C5A3", khaki: "#C3B091",
    bordeaux: "#7F1D1D", panna: "#FEF3C7", denim: "#3B5998",
  };
  const resolveColor = (c) => {
    const s = String(c || "").trim().toLowerCase();
    if (!s) return "";
    if (/^#[0-9a-f]{3,6}$/i.test(s)) return s;
    for (const [k, v] of Object.entries(COLOR_MAP_IT)) {
      if (s.includes(k)) return v;
    }
    return "#52525B";
  };

  const st = {
    tab: (host.initialTab === "aggiungi" || TABS.some((t) => t.id === host.initialTab)) ? host.initialTab : "guardaroba",
    items: [],
    filtCat: "",
    filtClean: "",
    filtQ: "",
    draftPhotoB64: "",
    draft: { name: "", category: "base", subtype: "", primary_color: "", color_family: "neutro", warmth_level: 2, rainproof: false, windproof: false, formality: 2, price_eur: "", notes: "", tags_source: "manual" },
    outfitRes: null,
    outfitOcc: "quotidiano",
    outfitTemp: 18,
    outfitRain: false,
    outfitCleanOnly: false,
    outfitPrompt: "",
    outfitMode: "standard",
    excludeKeys: [],
    videoItems: [],
    videoBusy: false,
    videoMsg: "",
    analytics: null,
    avatarCfg: loadAvatarCfg(),
    avatarWorn: { base: null, mid: null, outer: null, bottom: null, shoes: null, accessory: null },
  };

  function setTab(tabId, fromRouter = false) {
    st.tab = (tabId === "aggiungi" || TABS.some((t) => t.id === tabId)) ? tabId : "guardaroba";
    if (!fromRouter && host.syncTabUrl) host.syncTabUrl(st.tab, false);
    if (host.setNav) host.setNav(TABS, st.tab === "aggiungi" ? "guardaroba" : st.tab, (id) => setTab(id, false));
    render();
  }
  if (host.setHeaderAction) {
    host.setHeaderAction(`<button type="button" class="btn sm ghost" id="arHdrStudio">Studio ↗</button>`);
    const hs = document.getElementById("arHdrStudio");
    if (hs) hs.onclick = () => setTab("studio", false);
  }
  if (host.registerTabHandler) host.registerTabHandler(async (tabId) => setTab(tabId, true));
  if (host.syncTabUrl) host.syncTabUrl(st.tab, true);
  if (host.setNav) host.setNav(TABS, st.tab, (id) => setTab(id, false));

  async function loadItems() {
    const p = new URLSearchParams();
    if (st.filtCat) p.set("category", st.filtCat);
    if (st.filtClean) p.set("clean_status", st.filtClean);
    if (st.filtQ) p.set("q", st.filtQ);
    const res = await host.api(`/api/p/armadio/items?${p.toString()}`);
    st.items = res.items || [];
    render();
  }

  function resizeImageToJpeg(file, maxSide = 900) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => {
          const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
          const c = document.createElement("canvas");
          c.width = Math.max(1, Math.round(img.width * scale));
          c.height = Math.max(1, Math.round(img.height * scale));
          c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
          resolve(c.toDataURL("image/jpeg", 0.82));
        };
        img.onerror = reject;
        img.src = reader.result;
      };
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
  }

  function renderGuardaroba() {
    return `
      <div class="panel">
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <input id="arSearch" type="text" placeholder="Cerca capo, colore…" value="${esc(st.filtQ)}" style="flex:1;min-width:140px;" />
          <select id="arCat" style="width:auto;">
            <option value="">Tutte le categorie</option>
            ${Object.entries(CAT_LABELS).map(([k, v]) => `<option value="${k}" ${st.filtCat === k ? "selected" : ""}>${v}</option>`).join("")}
          </select>
          <select id="arClean" style="width:auto;">
            <option value="">Tutti gli stati</option>
            <option value="pulito" ${st.filtClean === "pulito" ? "selected" : ""}>Puliti</option>
            <option value="indossato" ${st.filtClean === "indossato" ? "selected" : ""}>Indossati</option>
            <option value="lavatrice" ${st.filtClean === "lavatrice" ? "selected" : ""}>In lavatrice</option>
          </select>
        </div>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;">
        ${st.items.length ? st.items.map((g) => `
          <div class="panel" style="padding:10px;">
            ${g.image_filename
              ? `<img src="/api/p/armadio/media/${esc(g.image_filename)}" alt="${esc(g.name)}" style="width:100%;height:120px;object-fit:cover;border:var(--border);border-radius:var(--radius-sm);margin-bottom:6px;" />`
              : `<div style="height:64px;display:flex;align-items:center;justify-content:center;background:var(--bg-elevated);border:var(--border);margin-bottom:6px;color:var(--text-subtle);font-family:var(--font-mono);font-size:11px;">${esc(CAT_LABELS[g.category] || g.category)}</div>`}
            <div style="font-weight:700;font-size:13px;">${esc(g.name)}</div>
            <div class="muted" style="font-size:11px;margin:3px 0;font-variant-numeric:tabular-nums;">
              ${esc(g.primary_color || "—")} · P${g.warmth_level}/5 ${g.rainproof ? "· ☂" : ""}
            </div>
            <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:6px;">
              <button class="btn sm ${g.clean_status === "pulito" ? "ok" : "ghost"}" data-ar-clean="${g.id}" data-cur="${g.clean_status}">${esc(g.clean_status)}</button>
            </div>
            <div class="mai-rating-bar" style="padding:4px 0 0;">
              <div class="mai-stars">
                ${[1, 2, 3, 4, 5].map((n) => `<button class="mai-star-btn ${(g.rating || 0) >= n ? "is-on" : ""}" style="min-width:24px;min-height:26px;font-size:14px;" data-ar-rate="${g.id}" data-val="${g.rating === n ? 0 : n}">★</button>`).join("")}
              </div>
            </div>
            <div class="mai-card-danger-action">
              <button class="btn sm ghost" style="color:var(--danger);" data-ar-del="${g.id}">✕ Elimina</button>
            </div>
          </div>`).join("") : `
          <div class="panel">
            <div style="font-weight:700;margin-bottom:4px;">Nessun capo ancora nel guardaroba</div>
            <div class="muted" style="font-size:12px;margin-bottom:8px;">Inizia subito in 1 tap con un Kit Capsula o aggiungi un capo/video:</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn sm primary" id="arEmptyAdd">+ Aggiungi capo</button>
              <button type="button" class="btn sm" data-ar-capsule="casual_neutro">Kit Casual Neutro</button>
              <button type="button" class="btn sm" data-ar-capsule="ufficio_smart">Kit Ufficio Smart</button>
              <button type="button" class="btn sm" data-ar-capsule="sport_essenziale">Kit Sport</button>
            </div>
          </div>`}
      </div>`;
  }

  function renderAggiungi() {
    const d = st.draft;
    return `
      <div class="panel">
        <h3>Foto capo (Vision locale opzionale)</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <label class="btn sm primary" style="cursor:pointer;">
            Scatta foto
            <input id="arCamInp" type="file" accept="image/*" capture="environment" style="display:none;" />
          </label>
          <label class="btn sm" style="cursor:pointer;">
            Scegli da galleria
            <input id="arGalInp" type="file" accept="image/*" style="display:none;" />
          </label>
          <label class="btn sm" style="cursor:pointer;">
            Scansiona con video
            <input id="arVidInp" type="file" accept="video/*" style="display:none;" />
          </label>
          <button id="arAnalyzeBtn" type="button" class="btn sm" ${st.analyzing ? "disabled" : ""}>${st.analyzing ? "Analizzo…" : "Analizza con Vision"}</button>
          ${st.draftPhotoB64 ? `<button id="arClearPhotoBtn" type="button" class="btn sm ghost" ${st.analyzing ? "disabled" : ""}>Rimuovi foto</button>` : ""}
        </div>
        <div class="muted" style="font-size:11px;margin-top:4px;">Video consigliato: breve clip 10–25s lenta sulla gruccia o sul letto (frame estratti sul telefono).</div>
        ${st.videoMsg ? `<div class="muted" style="font-size:12px;margin-top:6px;">${esc(st.videoMsg)}</div>` : ""}
        ${(st.videoItems || []).length ? `
          <div style="margin-top:10px;border-top:var(--border);padding-top:8px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <strong style="font-size:12.5px;">Capi estratti dal video (${st.videoItems.filter((x) => x.checked).length}/${st.videoItems.length})</strong>
              <button id="arVidSaveBulkBtn" type="button" class="btn sm primary">Salva ${st.videoItems.filter((x) => x.checked).length} capi nel guardaroba</button>
            </div>
            <div style="display:grid;gap:6px;">
              ${st.videoItems.map((it, idx) => `
                <div style="display:flex;gap:8px;align-items:center;border:var(--border);padding:6px;background:var(--bg-elevated);">
                  <input type="checkbox" data-vid-chk="${idx}" ${it.checked ? "checked" : ""} />
                  ${it.image_base64 ? `<img src="${it.image_base64}" style="width:44px;height:44px;object-fit:cover;border:var(--border);" />` : ""}
                  <input type="text" data-vid-name="${idx}" value="${esc(it.name_suggested)}" style="flex:1;min-width:110px;font-size:12px;" />
                  <select data-vid-cat="${idx}" style="width:auto;font-size:11.5px;">
                    ${Object.entries(CAT_LABELS).map(([k, v]) => `<option value="${k}" ${it.category === k ? "selected" : ""}>${v}</option>`).join("")}
                  </select>
                </div>`).join("")}
            </div>
          </div>` : ""}
        <div id="arVisMsg" class="muted" style="font-size:12px;margin-top:6px;">${st.analyzing ? "Caricamento e analisi locale in corso (a freddo può richiedere 15–45s)…" : esc(st.visMsg || "")}</div>
        ${st.draftPhotoB64 ? `
          <div style="margin-top:8px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:6px 8px;border:var(--border);background:var(--bg-elevated);">
            <img src="${st.draftPhotoB64}" alt="Anteprima capo" style="max-height:110px;border:var(--border);display:block;" />
            <div style="font-size:12px;">
              <strong>${esc(st.draftPhotoName || "capo.jpg")}</strong>
              <div class="muted">${st.draftPhotoSizeKB || 0} KB</div>
            </div>
          </div>` : ""}
      </div>
      <div class="panel">
        <h3>Dettagli capo</h3>
        <div style="display:grid;gap:8px;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));">
          <input id="arName" type="text" placeholder="Nome capo (es. Felpa grigia)" value="${esc(d.name)}" />
          <select id="arNewCat">${Object.entries(CAT_LABELS).map(([k, v]) => `<option value="${k}" ${d.category === k ? "selected" : ""}>${v}</option>`).join("")}</select>
          <input id="arColor" type="text" placeholder="Colore principale" value="${esc(d.primary_color)}" />
          <select id="arFam">${["neutro", "scuro", "chiaro", "caldo", "freddo"].map((f) => `<option value="${f}" ${d.color_family === f ? "selected" : ""}>${f}</option>`).join("")}</select>
          <input id="arWarmth" type="number" min="1" max="5" value="${esc(d.warmth_level)}" placeholder="Pesantezza 1-5" />
          <input id="arPrice" type="number" step="0.01" value="${esc(d.price_eur)}" placeholder="Prezzo € (opz.)" />
        </div>
        <div style="display:flex;gap:12px;margin-top:8px;font-size:12px;flex-wrap:wrap;">
          <label><input id="arRain" type="checkbox" ${d.rainproof ? "checked" : ""}/> Impermeabile</label>
          <label><input id="arWind" type="checkbox" ${d.windproof ? "checked" : ""}/> Antivento</label>
        </div>
        <button id="arSaveItem" class="btn primary block" style="margin-top:10px;">Salva nel guardaroba</button>
      </div>`;
  }

  function renderOutfit() {
    const res = st.outfitRes;
    return `
      <div class="panel">
        <h3>Voglio provare qualcosa</h3>
        <input id="arPromptInp" type="text" placeholder="Es. cena informale, niente nero, capo nuovo…" value="${esc(st.outfitPrompt || "")}" style="width:100%;margin-bottom:6px;" />
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
          <button type="button" class="btn sm ghost" data-ar-chip="diverso dal solito">Diverso dal solito</button>
          <button type="button" class="btn sm ghost" data-ar-chip="voglio provare un capo che non metto mai">Usa un capo dimenticato</button>
          <button type="button" class="btn sm ghost" data-ar-chip="comodo ma curato per uscita">Comodo ma curato</button>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <select id="arOcc" style="width:auto;">
            ${["quotidiano", "lavoro", "uscita", "elegante", "sport", "casa"].map((o) => `<option value="${o}" ${st.outfitOcc === o ? "selected" : ""}>${o}</option>`).join("")}
          </select>
          <input id="arTemp" type="number" value="${st.outfitTemp}" style="width:76px;" title="Temperatura °C" />
          <label style="font-size:12px;"><input id="arORain" type="checkbox" ${st.outfitRain ? "checked" : ""}/> Pioggia</label>
          <label style="font-size:12px;"><input id="arOClean" type="checkbox" ${st.outfitCleanOnly ? "checked" : ""}/> Solo puliti</label>
          <button id="arGenOutfit" class="btn sm primary">Genera outfit</button>
          ${res ? `<button id="arRegenOutfit" class="btn sm">Rigenera</button>` : ""}
        </div>
      </div>
      ${res ? `
        <div class="panel">
          ${(res.interpretation_tags || []).length ? `<div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:6px;">${res.interpretation_tags.map((t) => `<span class="badge" style="font-size:10.5px;">${esc(t)}</span>`).join("")}</div>` : ""}
          <div class="muted" style="font-size:12.5px;margin-bottom:8px;">${esc(res.rationale_it)}</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(145px,1fr));gap:8px;">
            ${(res.items || []).map((g) => `<div style="border:var(--border);padding:8px;background:var(--bg-elevated);display:flex;flex-direction:column;gap:4px;">
              <strong>${esc(g.name)}</strong>
              <div class="muted" style="font-size:11px;">${esc(CAT_LABELS[g.category] || g.category)} · ${esc(g.primary_color || "—")}</div>
              <button type="button" class="btn sm ghost" data-ar-swap="${g.id}" style="margin-top:auto;font-size:10.5px;padding:3px 6px;">⇄ Cambia solo questo</button>
            </div>`).join("")}
          </div>
          ${(res.missing_suggestions || []).length ? `<div class="muted" style="margin-top:8px;color:var(--warn);font-size:12px;">${res.missing_suggestions.map(esc).join("<br>")}</div>` : ""}
          ${(res.items || []).length ? `<div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
            <button id="arWearToday" class="btn sm ok">✓ Indossato oggi</button>
          </div>` : ""}
        </div>` : ""}`;
  }

  function renderStats() {
    const a = st.analytics;
    if (!a) return `<div class="panel muted">Caricamento statistiche…</div>`;
    const maxC = Math.max(1, ...Object.values(a.by_category || {}));
    return `
      <div class="panel" style="display:flex;gap:18px;flex-wrap:wrap;font-variant-numeric:tabular-nums;">
        <div><div class="muted" style="font-size:11px;">CAPI TOTALI</div><div style="font-size:22px;font-weight:700;">${a.total_garments}</div></div>
        <div><div class="muted" style="font-size:11px;">PULITI</div><div style="font-size:22px;font-weight:700;color:var(--ok);">${a.clean_count}</div></div>
        <div><div class="muted" style="font-size:11px;">IN LAVATRICE</div><div style="font-size:22px;font-weight:700;">${a.laundry_count}</div></div>
      </div>
      <div class="panel">
        <h3>Per categoria</h3>
        ${Object.entries(a.by_category || {}).map(([k, v]) => `
          <div style="display:flex;align-items:center;gap:8px;margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
            <span style="width:90px;">${esc(CAT_LABELS[k] || k)}</span>
            <div style="flex:1;height:10px;background:var(--bg-elevated);"><div style="height:100%;width:${Math.round((v / maxC) * 100)}%;background:var(--accent);"></div></div>
            <span>${v}</span>
          </div>`).join("") || `<div class="muted">Nessun dato.</div>`}
      </div>`;
  }

  function renderAvatarSvg() {
    const av = st.avatarCfg;
    const w = st.avatarWorn;
    const torsoW = av.body === "ampio" ? 56 : (av.body === "snello" ? 40 : 48);
    const torsoX = 80 - torsoW / 2;
    const byId = (id) => st.items.find((x) => Number(x.id) === Number(id));
    const baseItem = w.base ? byId(w.base) : null;
    const midItem = w.mid ? byId(w.mid) : null;
    const outerItem = w.outer ? byId(w.outer) : null;
    const botItem = w.bottom ? byId(w.bottom) : null;
    const shoeItem = w.shoes ? byId(w.shoes) : null;
    const accItem = w.accessory ? byId(w.accessory) : null;

    const topItem = midItem || baseItem;
    const topFill = topItem ? resolveColor(topItem.primary_color) : "#3F3F46";
    const outFill = outerItem ? resolveColor(outerItem.primary_color) : "";
    const botFill = botItem ? resolveColor(botItem.primary_color) : "#27272A";
    const shoeFill = shoeItem ? resolveColor(shoeItem.primary_color) : "#18181B";
    const accFill = accItem ? resolveColor(accItem.primary_color) : "#D52B1E";
    const isShorts = botItem && /short|pantalonc/i.test(`${botItem.subtype || ""} ${botItem.name || ""}`);

    const patDef = (id, col, pat) => {
      if (pat === "righe") return `<pattern id="${id}" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill="${col}"/><line x1="0" y1="0" x2="0" y2="8" stroke="rgba(255,255,255,0.28)" stroke-width="2"/></pattern>`;
      if (pat === "quadri") return `<pattern id="${id}" width="10" height="10" patternUnits="userSpaceOnUse"><rect width="10" height="10" fill="${col}"/><path d="M0 0h10M0 0v10" stroke="rgba(255,255,255,0.28)" stroke-width="1.5"/></pattern>`;
      return "";
    };
    const topPaint = (topItem && (topItem.pattern === "righe" || topItem.pattern === "quadri")) ? "url(#arPatTop)" : topFill;
    const outPaint = (outerItem && (outerItem.pattern === "righe" || outerItem.pattern === "quadri")) ? "url(#arPatOut)" : outFill;

    const hairSvg = av.hairStyle === "rasato"
      ? ""
      : av.hairStyle === "lungo"
        ? `<path d="M56 44c0-18 48-18 48 0v26c0 6-6 8-10 4V48H66v26c-4 4-10 2-10-4V44z" fill="${esc(av.hairColor)}"/>`
        : `<path d="M56 44c0-16 48-16 48 0-8-8-40-8-48 0z" fill="${esc(av.hairColor)}"/>`;

    return `
      <svg viewBox="0 0 160 220" width="160" height="220" style="display:block;margin:0 auto;">
        <defs>
          ${topItem ? patDef("arPatTop", topFill, topItem.pattern) : ""}
          ${outerItem ? patDef("arPatOut", outFill, outerItem.pattern) : ""}
        </defs>
        <ellipse cx="80" cy="206" rx="34" ry="7" fill="rgba(0,0,0,0.35)"/>
        <!-- Gambe / Bottom -->
        <rect x="61" y="132" width="16" height="${isShorts ? 26 : 56}" rx="6" fill="${botFill}" stroke="#0A0A0A" stroke-width="1.5"/>
        <rect x="83" y="132" width="16" height="${isShorts ? 26 : 56}" rx="6" fill="${botFill}" stroke="#0A0A0A" stroke-width="1.5"/>
        ${isShorts ? `<rect x="63" y="156" width="12" height="32" rx="5" fill="${esc(av.skin)}"/><rect x="85" y="156" width="12" height="32" rx="5" fill="${esc(av.skin)}"/>` : ""}
        <!-- Scarpe -->
        <rect x="56" y="186" width="23" height="14" rx="7" fill="${shoeFill}" stroke="#0A0A0A" stroke-width="1.5"/>
        <rect x="81" y="186" width="23" height="14" rx="7" fill="${shoeFill}" stroke="#0A0A0A" stroke-width="1.5"/>
        <!-- Braccia -->
        <rect x="${torsoX - 13}" y="80" width="13" height="46" rx="6" fill="${outerItem ? outPaint : topPaint}" stroke="#0A0A0A" stroke-width="1.5"/>
        <rect x="${torsoX + torsoW}" y="80" width="13" height="46" rx="6" fill="${outerItem ? outPaint : topPaint}" stroke="#0A0A0A" stroke-width="1.5"/>
        <circle cx="${torsoX - 6.5}" cy="129" r="6" fill="${esc(av.skin)}" stroke="#0A0A0A" stroke-width="1.2"/>
        <circle cx="${torsoX + torsoW + 6.5}" cy="129" r="6" fill="${esc(av.skin)}" stroke="#0A0A0A" stroke-width="1.2"/>
        <!-- Busto (base/mid) -->
        <rect x="${torsoX}" y="76" width="${torsoW}" height="60" rx="12" fill="${topPaint}" stroke="#0A0A0A" stroke-width="1.5"/>
        <!-- Outer (giacca/cappotto aperto) -->
        ${outerItem ? `<path d="M${torsoX} 76 h14 v${/cappott/i.test(outerItem.subtype || outerItem.name) ? 78 : 60} h-14 z" fill="${outPaint}" stroke="#0A0A0A" stroke-width="1.5"/><path d="M${torsoX + torsoW - 14} 76 h14 v${/cappott/i.test(outerItem.subtype || outerItem.name) ? 78 : 60} h-14 z" fill="${outPaint}" stroke="#0A0A0A" stroke-width="1.5"/>` : ""}
        <!-- Sciarpa accessorio -->
        ${accItem && /sciarp/i.test(`${accItem.subtype || ""} ${accItem.name || ""}`) ? `<rect x="64" y="70" width="32" height="12" rx="5" fill="${accFill}" stroke="#0A0A0A" stroke-width="1.2"/><rect x="82" y="80" width="9" height="22" rx="3" fill="${accFill}" stroke="#0A0A0A" stroke-width="1.2"/>` : ""}
        <!-- Collo + Testa stile Mii/Wii -->
        <rect x="74" y="62" width="12" height="16" rx="4" fill="${esc(av.skin)}"/>
        <circle cx="80" cy="46" r="22" fill="${esc(av.skin)}" stroke="#0A0A0A" stroke-width="1.5"/>
        ${hairSvg}
        <!-- Cappello accessorio -->
        ${accItem && /cappell|berrett/i.test(`${accItem.subtype || ""} ${accItem.name || ""}`) ? `<path d="M56 36c0-16 48-16 48 0z" fill="${accFill}" stroke="#0A0A0A" stroke-width="1.4"/><rect x="52" y="34" width="56" height="6" rx="3" fill="${accFill}" stroke="#0A0A0A" stroke-width="1.2"/>` : ""}
        <circle cx="72" cy="47" r="2.6" fill="#18181B"/>
        <circle cx="88" cy="47" r="2.6" fill="#18181B"/>
        <path d="M73 55c4 4 10 4 14 0" fill="none" stroke="#18181B" stroke-width="2" stroke-linecap="round"/>
      </svg>`;
  }

  function renderStudio() {
    const av = st.avatarCfg;
    const byCat = (cat) => st.items.filter((i) => i.category === cat);
    return `
      <div class="panel" style="text-align:center;">
        <h3 style="margin:0 0 8px 0;">Armadio Studio — Avatar</h3>
        <div id="arAvatarCanvas">${renderAvatarSvg()}</div>
        <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap;margin-top:10px;font-size:12px;">
          <select id="arAvBody" aria-label="Corporatura">
            <option value="snello" ${av.body === "snello" ? "selected" : ""}>Snello</option>
            <option value="standard" ${av.body === "standard" ? "selected" : ""}>Standard</option>
            <option value="ampio" ${av.body === "ampio" ? "selected" : ""}>Ampio</option>
          </select>
          <select id="arAvHair" aria-label="Capelli">
            <option value="corto" ${av.hairStyle === "corto" ? "selected" : ""}>Corti</option>
            <option value="lungo" ${av.hairStyle === "lungo" ? "selected" : ""}>Lunghi</option>
            <option value="rasato" ${av.hairStyle === "rasato" ? "selected" : ""}>Rasato</option>
          </select>
          <label style="display:inline-flex;align-items:center;gap:4px;">Pelle <input id="arAvSkin" type="color" value="${esc(av.skin)}" style="width:28px;height:26px;padding:0;border:1px solid var(--line-strong);"></label>
          <label style="display:inline-flex;align-items:center;gap:4px;">Capelli <input id="arAvHairCol" type="color" value="${esc(av.hairColor)}" style="width:28px;height:26px;padding:0;border:1px solid var(--line-strong);"></label>
        </div>
      </div>
      <div class="panel">
        <h3 style="margin:0 0 8px 0;">Vesti l'avatar con i tuoi capi</h3>
        <div style="display:grid;gap:8px;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));">
          ${Object.entries(CAT_LABELS).map(([cat, lbl]) => {
            const list = byCat(cat);
            return `<label style="font-size:12px;">
              <span class="muted">${lbl} (${list.length})</span>
              <select data-ar-wear="${cat}" style="width:100%;margin-top:3px;">
                <option value="">— Nessuno —</option>
                ${list.map((it) => `<option value="${it.id}" ${String(st.avatarWorn[cat]) === String(it.id) ? "selected" : ""}>${esc(it.name)}${it.primary_color ? ` (${esc(it.primary_color)})` : ""}</option>`).join("")}
              </select>
            </label>`;
          }).join("")}
        </div>
      </div>`;
  }

  function render() {
    let html = "";
    if (st.tab === "guardaroba") html = renderGuardaroba();
    else if (st.tab === "aggiungi") html = renderAggiungi();
    else if (st.tab === "outfit") html = renderOutfit();
    else if (st.tab === "studio") html = renderStudio();
    else html = renderStats();
    const showFab = st.tab !== "aggiungi";
    container.innerHTML = html + (showFab ? `<button type="button" id="arFabAdd" class="home-fab-bucket" title="Aggiungi capo">+ Aggiungi capo</button>` : "");
    bind();
  }

  function bind() {
    const fab = container.querySelector("#arFabAdd");
    if (fab) {
      fab.onclick = () => setTab("aggiungi", false);
      const scrollHost = container.closest(".subapp-main") || window;
      scrollHost.onscroll = () => {
        const y = scrollHost === window ? window.scrollY : scrollHost.scrollTop;
        fab.classList.toggle("is-hidden", y > 8);
      };
    }
    if (st.tab === "studio") {
      const saveAv = () => {
        try { localStorage.setItem(AVATAR_KEY, JSON.stringify(st.avatarCfg)); } catch (_) {}
        const cv = container.querySelector("#arAvatarCanvas");
        if (cv) cv.innerHTML = renderAvatarSvg();
      };
      const bEl = container.querySelector("#arAvBody");
      const hEl = container.querySelector("#arAvHair");
      const sEl = container.querySelector("#arAvSkin");
      const hcEl = container.querySelector("#arAvHairCol");
      if (bEl) bEl.onchange = () => { st.avatarCfg.body = bEl.value; saveAv(); };
      if (hEl) hEl.onchange = () => { st.avatarCfg.hairStyle = hEl.value; saveAv(); };
      if (sEl) sEl.oninput = () => { st.avatarCfg.skin = sEl.value; saveAv(); };
      if (hcEl) hcEl.oninput = () => { st.avatarCfg.hairColor = hcEl.value; saveAv(); };
      container.querySelectorAll("[data-ar-wear]").forEach((sel) => sel.onchange = () => {
        st.avatarWorn[sel.dataset.arWear] = sel.value || null;
        saveAv();
      });
    }
    if (st.tab === "guardaroba") {
      const sEl = container.querySelector("#arSearch");
      if (sEl) sEl.oninput = () => { st.filtQ = sEl.value; };
      if (sEl) sEl.onchange = loadItems;
      const cEl = container.querySelector("#arCat");
      if (cEl) cEl.onchange = () => { st.filtCat = cEl.value; loadItems(); };
      const clEl = container.querySelector("#arClean");
      if (clEl) clEl.onchange = () => { st.filtClean = clEl.value; loadItems(); };
      const emptyAdd = container.querySelector("#arEmptyAdd");
      if (emptyAdd) emptyAdd.onclick = () => setTab("aggiungi", false);
      container.querySelectorAll("[data-ar-capsule]").forEach((cb) => cb.onclick = async () => {
        const res = await host.api("/api/p/armadio/seed-capsule", { method: "POST", body: JSON.stringify({ template: cb.dataset.arCapsule }) });
        host.toast(`Kit aggiunto (${res.added || 0} capi)`);
        await loadItems();
      });
      container.querySelectorAll("[data-ar-clean]").forEach((b) => b.onclick = async () => {
        const next = b.dataset.cur === "pulito" ? "indossato" : (b.dataset.cur === "indossato" ? "lavatrice" : "pulito");
        await host.api(`/api/p/armadio/items/${b.dataset.arClean}`, { method: "PATCH", body: JSON.stringify({ clean_status: next }) });
        loadItems();
      });
      container.querySelectorAll("[data-ar-rate]").forEach((b) => b.onclick = async () => {
        await host.api(`/api/p/armadio/items/${b.dataset.arRate}`, { method: "PATCH", body: JSON.stringify({ rating: Number(b.dataset.val) || null }) });
        loadItems();
      });
      container.querySelectorAll("[data-ar-del]").forEach((b) => b.onclick = async () => {
        await host.api(`/api/p/armadio/items/${b.dataset.arDel}`, { method: "DELETE" });
        host.toast("Capo eliminato");
        loadItems();
      });
    } else if (st.tab === "aggiungi") {
      const onPickPhoto = async (inp) => {
        if (!inp || !inp.files || !inp.files[0]) return;
        const f = inp.files[0];
        st.draftPhotoB64 = await resizeImageToJpeg(f, 900);
        st.draftPhotoName = f.name || "capo.jpg";
        st.draftPhotoSizeKB = Math.max(1, Math.round((st.draftPhotoB64.length * 0.75) / 1024));
        st.visMsg = "";
        render();
      };
      const camInp = container.querySelector("#arCamInp");
      const galInp = container.querySelector("#arGalInp");
      const vidInp = container.querySelector("#arVidInp");
      if (camInp) camInp.onchange = () => onPickPhoto(camInp);
      if (galInp) galInp.onchange = () => onPickPhoto(galInp);
      if (vidInp) vidInp.onchange = async () => {
        if (!vidInp.files || !vidInp.files[0]) return;
        const vf = vidInp.files[0];
        if (!window.MorningVisionClient || typeof window.MorningVisionClient.extractVideoKeyframes !== "function") {
          st.videoMsg = "Modulo video non disponibile."; render(); return;
        }
        st.videoBusy = true;
        st.videoMsg = "Estrazione frame dal video…";
        render();
        const tid = window.MaiTasks ? window.MaiTasks.start({ id: "armadio_video_scan", label: "Estrazione frame video armadio…", pluginId: "armadio", route: "#/app/armadio/aggiungi" }) : null;
        try {
          const frames = await window.MorningVisionClient.extractVideoKeyframes(vf, {
            onProgress: (pct, n) => { if (tid) window.MaiTasks.update(tid, `Video scan ${pct}% (${n} frame)…`); },
          });
          if (tid) window.MaiTasks.update(tid, `Analisi ${frames.length} frame…`);
          const res = await host.api("/api/p/armadio/items/analyze-batch", { method: "POST", timeoutMs: 180000, body: JSON.stringify({ frames }) });
          st.videoItems = (res.items || []).map((it) => ({ ...it, checked: !it.duplicate }));
          st.videoMsg = res.vision_used ? `Trovati ${st.videoItems.length} capi dal video.` : `Vision offline: ${st.videoItems.length} frame pronti da nominare.`;
          if (tid) window.MaiTasks.finish(tid, { ok: true, message: st.videoMsg });
        } catch (err) {
          st.videoMsg = `Errore video: ${err.message || err}`;
          if (tid) window.MaiTasks.fail(tid, st.videoMsg);
        } finally {
          st.videoBusy = false;
          render();
        }
      };
      container.querySelectorAll("[data-vid-chk]").forEach((el) => el.onchange = () => {
        const it = st.videoItems[Number(el.dataset.vidChk)];
        if (it) { it.checked = el.checked; render(); }
      });
      container.querySelectorAll("[data-vid-name]").forEach((el) => el.oninput = () => {
        const it = st.videoItems[Number(el.dataset.vidName)];
        if (it) it.name_suggested = el.value;
      });
      container.querySelectorAll("[data-vid-cat]").forEach((el) => el.onchange = () => {
        const it = st.videoItems[Number(el.dataset.vidCat)];
        if (it) it.category = el.value;
      });
      const bulkBtn = container.querySelector("#arVidSaveBulkBtn");
      if (bulkBtn) bulkBtn.onclick = async () => {
        const chosen = st.videoItems.filter((x) => x.checked);
        if (!chosen.length) return;
        const r = await host.api("/api/p/armadio/items/bulk", { method: "POST", body: JSON.stringify({ items: chosen }) });
        host.toast(`Salvate ${r.saved || 0} voci (saltati ${r.skipped || 0} doppioni)`);
        st.videoItems = [];
        st.videoMsg = "";
        st.tab = "guardaroba";
        await loadItems();
      };
      const clrBtn = container.querySelector("#arClearPhotoBtn");
      if (clrBtn) clrBtn.onclick = () => {
        st.draftPhotoB64 = "";
        st.draftPhotoName = "";
        st.draftPhotoSizeKB = 0;
        st.visMsg = "";
        render();
      };
      const anBtn = container.querySelector("#arAnalyzeBtn");
      if (anBtn) anBtn.onclick = async () => {
        if (!st.draftPhotoB64) {
          st.visMsg = "Prima carica o scatta una foto usando 'Scatta foto' o 'Scegli da galleria'.";
          render();
          return;
        }
        st.analyzing = true;
        st.visMsg = "";
        render();
        const tid = window.MaiTasks ? window.MaiTasks.start({ id: "armadio_analyze", label: "Analisi capo (Vision PC)…", pluginId: "armadio", route: "#/app/armadio/aggiungi" }) : null;
        try {
          const res = await host.api("/api/p/armadio/items/analyze-photo", {
            method: "POST",
            timeoutMs: 160000,
            body: JSON.stringify({ image_base64: st.draftPhotoB64 }),
          });
          if (res.ok && res.tags) {
            const t = res.tags;
            st.draft.name = t.name_suggested || st.draft.name;
            st.draft.category = t.category || st.draft.category;
            st.draft.primary_color = t.primary_color || "";
            st.draft.color_family = t.color_family || "neutro";
            st.draft.warmth_level = t.warmth_level || 2;
            st.draft.rainproof = !!t.rainproof;
            st.draft.windproof = !!t.windproof;
            st.draft.tags_source = "vision";
            st.visMsg = "Tag compilati da Vision!";
            host.toast("Tag compilati da Vision!");
            if (tid) window.MaiTasks.finish(tid, { ok: true, message: "Tag capo compilati" });
          } else {
            st.visMsg = res.message || res.hint || res.reason || "Vision non disponibile.";
            if (tid) window.MaiTasks.fail(tid, st.visMsg);
          }
        } catch (err) {
          st.visMsg = `Errore Vision: ${err.name === "AbortError" ? "timeout locale (160s)" : (err.message || err)}`;
          if (tid) window.MaiTasks.fail(tid, st.visMsg);
        } finally {
          st.analyzing = false;
          render();
        }
      };
      const saveBtn = container.querySelector("#arSaveItem");
      if (saveBtn) saveBtn.onclick = async () => {
        const payload = {
          name: container.querySelector("#arName").value.trim(),
          category: container.querySelector("#arNewCat").value,
          primary_color: container.querySelector("#arColor").value.trim(),
          color_family: container.querySelector("#arFam").value,
          warmth_level: Number(container.querySelector("#arWarmth").value || 2),
          price_eur: container.querySelector("#arPrice").value || null,
          rainproof: container.querySelector("#arRain").checked,
          windproof: container.querySelector("#arWind").checked,
          image_base64: st.draftPhotoB64 || "",
          tags_source: st.draft.tags_source,
        };
        await host.api("/api/p/armadio/items", { method: "POST", body: JSON.stringify(payload) });
        st.draftPhotoB64 = "";
        st.draft = { name: "", category: "base", subtype: "", primary_color: "", color_family: "neutro", warmth_level: 2, rainproof: false, windproof: false, formality: 2, price_eur: "", notes: "", tags_source: "manual" };
        host.toast("Capo salvato!");
        st.tab = "guardaroba";
        await loadItems();
      };
    } else if (st.tab === "outfit") {
      const gen = async (regen) => {
        const pInp = container.querySelector("#arPromptInp");
        st.outfitPrompt = pInp ? pInp.value.trim() : st.outfitPrompt;
        st.outfitOcc = container.querySelector("#arOcc").value;
        st.outfitTemp = Number(container.querySelector("#arTemp").value || 18);
        st.outfitRain = container.querySelector("#arORain").checked;
        st.outfitCleanOnly = container.querySelector("#arOClean").checked;
        if (!regen) st.excludeKeys = [];
        else if (st.outfitRes && st.outfitRes.outfit_key) st.excludeKeys.push(st.outfitRes.outfit_key);
        st.outfitRes = await host.api("/api/p/armadio/suggest-outfit", {
          method: "POST",
          body: JSON.stringify({
            prompt_text: st.outfitPrompt,
            mode: st.outfitMode,
            occasion: st.outfitOcc,
            target_temp_c: st.outfitTemp,
            rain_expected: st.outfitRain,
            only_clean: st.outfitCleanOnly,
            exclude_outfit_keys: st.excludeKeys,
          }),
        });
        render();
      };
      container.querySelectorAll("[data-ar-chip]").forEach((ch) => ch.onclick = () => {
        st.outfitPrompt = ch.dataset.arChip;
        gen(false);
      });
      container.querySelectorAll("[data-ar-swap]").forEach((sb) => sb.onclick = async () => {
        if (!st.outfitRes || !Array.isArray(st.outfitRes.items)) return;
        const repId = Number(sb.dataset.arSwap);
        const curIds = st.outfitRes.items.map((x) => Number(x.id));
        const sw = await host.api("/api/p/armadio/outfits/swap-piece", {
          method: "POST",
          body: JSON.stringify({ replace_id: repId, current_ids: curIds }),
        });
        if (sw.ok && sw.new_item) {
          st.outfitRes.items = st.outfitRes.items.map((x) => Number(x.id) === repId ? sw.new_item : x);
          render();
        } else {
          host.toast(sw.message || "Nessuna alternativa disponibile.");
        }
      });
      const gb = container.querySelector("#arGenOutfit");
      if (gb) gb.onclick = () => gen(false);
      const rb = container.querySelector("#arRegenOutfit");
      if (rb) rb.onclick = () => gen(true);
      const wb = container.querySelector("#arWearToday");
      if (wb) wb.onclick = async () => {
        await host.api("/api/p/armadio/outfits/wear", {
          method: "POST",
          body: JSON.stringify({ garment_ids: (st.outfitRes.items || []).map((x) => x.id), occasion: st.outfitOcc, temp_c: st.outfitTemp, mark_status: "indossato" }),
        });
        host.toast("Registrato come indossato oggi!");
      };
    } else if (st.tab === "stats" && !st.analytics) {
      host.api("/api/p/armadio/analytics").then((a) => { st.analytics = a; render(); });
    }
  }

  loadItems();
  return () => {};
}
