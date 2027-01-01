// Personal Wardrobe Intelligence — Armadio v2.1.0 (Algorithm-First / LLM-Optional, M3 Expressive)
export function mount(container, host) {
  const TABS = [
    { id: "guardaroba", label: "Guardaroba" },
    { id: "outfit", label: "Outfit" },
    { id: "look", label: "Look di oggi" },
    { id: "avatar", label: "Avatar" },
  ];
  const CAT_LABELS = {
    base: "Parte superiore",
    mid: "Maglieria / Mid",
    outer: "Strati esterni",
    bottom: "Parte inferiore",
    shoes: "Scarpe",
    accessory: "Accessori",
  };
  const CAT_PILLS = [
    { id: "", label: "Tutti" },
    { id: "base", label: "Parte superiore" },
    { id: "bottom", label: "Parte inferiore" },
    { id: "mid", label: "Maglieria" },
    { id: "outer", label: "Strati esterni" },
    { id: "shoes", label: "Scarpe" },
    { id: "accessory", label: "Accessori" },
  ];
  const COLOR_MAP_IT = {
    nero: "#1E1E22", bianco: "#F4F4F0", grigio: "#808088", blu: "#2563EB",
    navy: "#1E3A8A", azzurro: "#38BDF8", rosso: "#D52B1E", verde: "#15803D",
    oliva: "#556B2F", giallo: "#EAB308", arancione: "#EA580C", viola: "#7C3AED",
    rosa: "#EC4899", marrone: "#78350F", beige: "#D6C5A3", khaki: "#C3B091",
    bordeaux: "#7F1D1D", panna: "#FEF3C7", denim: "#3B5998",
  };
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const resolveColor = (c) => {
    const s = String(c || "").trim().toLowerCase();
    if (!s) return "";
    if (/^#[0-9a-f]{3,6}$/i.test(s)) return s;
    for (const [k, v] of Object.entries(COLOR_MAP_IT)) if (s.includes(k)) return v;
    return "#64748B";
  };
  const api = async (path, opts = {}) => host.api(`/api/p/armadio${path}`, opts);

  const st = {
    tab: (["guardaroba", "outfit", "look", "avatar", "studio"].includes(host.initialTab)) ? host.initialTab : "guardaroba",
    outfitSub: "genera",
    lookDay: "today",
    items: [],
    savedOutfits: [],
    savedFilter: "all",
    compareIds: [],
    filtCat: "",
    filtClean: "",
    filtQ: "",
    addMode: null, // null | 'photo' | 'video' | 'manual'
    draftPhotoB64: "",
    draft: { name: "", category: "base", subtype: "", primary_color: "", color_family: "neutro", warmth_level: 2, rainproof: false, windproof: false, formality: 2, price_eur: "", notes: "", tags_source: "manual" },
    outfitPrompt: "",
    outfitOcc: "quotidiano",
    outfitSeason: "auto",
    outfitProposals: [],
    outfitPropIdx: 0,
    showBreakdown: false,
    editorSlots: { outer: null, base: null, mid: null, bottom: null, shoes: null, accessory: null },
    editorScore: null,
    inspRes: null,
    inspBusy: false,
    lookData: null,
    avatarProfiles: [],
    avatarWorn: { outer: null, mid: null, base: null, bottom: null, shoes: null, accessory: null },
    avatarDraft: { name: "Principale", mode: "svg", height_cm: 175, skin: "#F1C27D", hairColor: "#2C222B" },
    gapData: null,
    analytics: null,
    weights: { color: 0.25, style: 0.25, occasion: 0.20, season: 0.15, preference: 0.15 },
    trips: [],
    events: [],
    styleProfile: { palette: ["nero", "bianco", "blu", "grigio", "beige"], styles: ["casual", "smart_casual"], capsule_name: "", notes: "" },
    studioSection: "gap",
  };

  function injectStyles() {
    if (document.getElementById("armadioV2Styles")) return;
    const css = document.createElement("style");
    css.id = "armadioV2Styles";
    css.textContent = `
      .ar-wrap { display:grid; gap:12px; padding-bottom: calc(96px + env(safe-area-inset-bottom, 0px)); }
      .ar-card { background: var(--surface, #171921); border: 1px solid rgba(255,255,255,0.06); border-radius: 20px; padding: 14px 16px; }
      .ar-subcard { background: var(--surface-high, #212430); border-radius: 14px; padding: 10px 12px; }
      .ar-pills { display:flex; gap:6px; overflow-x:auto; flex-wrap:nowrap; padding-bottom:4px; scrollbar-width:none; }
      .ar-pills::-webkit-scrollbar { display:none; }
      .ar-pill { border:none; border-radius:999px; padding:7px 14px; font-size:12px; font-weight:600; white-space:nowrap; flex-shrink:0; background: var(--surface-high, #212430); color: var(--text-muted); cursor:pointer; }
      .ar-pill.active { background: var(--accent); color: var(--on-accent, #fff); }
      .ar-grid { display:grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap:10px; }
      @media (min-width: 720px) { .ar-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
      @media (min-width: 1024px) { .ar-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
      .ar-garment { position:relative; border-radius:18px; overflow:hidden; background: var(--surface, #171921); border:1px solid rgba(255,255,255,0.06); cursor:pointer; display:flex; flex-direction:column; }
      .ar-g-media { position:relative; aspect-ratio: 3 / 4; background: var(--surface-high, #212430); display:flex; align-items:center; justify-content:center; overflow:hidden; }
      .ar-g-media img { width:100%; height:100%; object-fit:cover; }
      .ar-g-badge { position:absolute; top:8px; left:8px; font-size:10px; font-weight:600; padding:2px 8px; border-radius:999px; background:rgba(13,14,18,0.72); color:#F4F4F6; backdrop-filter:blur(4px); }
      .ar-g-fav { position:absolute; top:6px; right:6px; width:28px; height:28px; border-radius:999px; border:none; background:rgba(13,14,18,0.64); color:#FBBF24; font-size:14px; cursor:pointer; display:flex; align-items:center; justify-content:center; }
      .ar-g-dot { width:10px; height:10px; border-radius:999px; border:1px solid rgba(255,255,255,0.28); flex-shrink:0; }
      .ar-g-meta { padding:8px 10px 10px; display:flex; align-items:center; justify-content:space-between; gap:6px; }
      .ar-g-name { font-size:12.5px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      .ar-carousel { display:flex; gap:10px; overflow-x:auto; padding-bottom:4px; scrollbar-width:none; }
      .ar-carousel::-webkit-scrollbar { display:none; }
      .ar-carousel .ar-garment { width:128px; flex-shrink:0; }
      .ar-fab { position:fixed; right:16px; bottom: calc(76px + env(safe-area-inset-bottom, 0px)); z-index:45; border:none; border-radius:999px; padding:12px 18px; font-weight:700; font-size:13px; background: var(--accent); color: var(--on-accent, #fff); box-shadow: 0 8px 24px rgba(0,0,0,0.42); cursor:pointer; transition: transform 200ms ease, opacity 180ms ease; }
      .ar-fab.is-hidden { transform: translateY(130%); opacity:0; pointer-events:none; }
      .ar-num { font-variant-numeric: tabular-nums; }
      .ar-bd-bar { height:6px; border-radius:999px; background: var(--surface-high, #212430); overflow:hidden; }
      .ar-bd-bar > span { display:block; height:100%; border-radius:999px; background: var(--accent); }
      .ar-btn { border:none; border-radius:999px; padding:9px 15px; font-size:12.5px; font-weight:600; background: var(--surface-high, #212430); color: var(--text); cursor:pointer; }
      .ar-btn.primary { background: var(--accent); color: var(--on-accent, #fff); }
      .ar-btn.ghost { background: rgba(255,255,255,0.06); color: var(--text-muted); }
      .ar-btn.danger { background: rgba(239,68,68,0.14); color:#FCA5A5; }
      .ar-inp { width:100%; min-height:42px; border-radius:14px; border:1px solid rgba(255,255,255,0.08); background: var(--surface-high, #212430); color: var(--text); padding:8px 12px; font-size:13px; }
      .ar-slot-grid { display:grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap:8px; }
    `;
    document.head.appendChild(css);
  }
  injectStyles();

  function setTab(tabId, fromRouter = false) {
    st.tab = ["guardaroba", "outfit", "look", "avatar", "studio"].includes(tabId) ? tabId : "guardaroba";
    if (!fromRouter && host.syncTabUrl) host.syncTabUrl(st.tab, false);
    if (host.setNav) host.setNav(TABS, st.tab === "studio" ? "guardaroba" : st.tab, (id) => setTab(id, false));
    render();
    if (st.tab === "look" && !st.lookData) loadLookToday();
    if (st.tab === "studio" && !st.gapData) loadStudioData();
    if (st.tab === "avatar" && !st.avatarProfiles.length) loadAvatars();
    if (st.tab === "outfit" && !st.savedOutfits.length) loadOutfits();
  }

  if (host.setHeaderAction) {
    host.setHeaderAction(`<button type="button" class="ar-btn ghost" id="arHdrStudio" style="padding:6px 12px;font-size:12px;">Studio ↗</button>`);
    const hs = document.getElementById("arHdrStudio");
    if (hs) hs.onclick = () => setTab("studio", false);
  }
  if (host.registerTabHandler) host.registerTabHandler(async (tabId) => setTab(tabId, true));
  if (host.syncTabUrl) host.syncTabUrl(st.tab, true);
  if (host.setNav) host.setNav(TABS, st.tab === "studio" ? "guardaroba" : st.tab, (id) => setTab(id, false));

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

  async function loadItems() {
    const p = new URLSearchParams();
    if (st.filtCat) p.set("category", st.filtCat);
    if (st.filtClean) p.set("clean_status", st.filtClean);
    if (st.filtQ) p.set("q", st.filtQ);
    const res = await api(`/items?${p.toString()}`);
    st.items = res.items || [];
    render();
  }

  async function loadOutfits() {
    const res = await api("/outfits").catch(() => ({ outfits: [] }));
    st.savedOutfits = res.outfits || [];
    render();
  }

  async function loadLookToday() {
    const res = await api(`/look-today?day=${st.lookDay}`).catch(() => null);
    st.lookData = res;
    render();
  }

  async function loadAvatars() {
    const res = await api("/avatar/profiles").catch(() => ({ profiles: [] }));
    st.avatarProfiles = res.profiles || [];
    render();
  }

  async function loadStudioData() {
    const [gap, an, wt, tr, ev, sp] = await Promise.all([
      api("/gap-analysis").catch(() => null),
      api("/analytics").catch(() => null),
      api("/scoring-weights").catch(() => null),
      api("/trips").catch(() => ({ trips: [] })),
      api("/events").catch(() => ({ events: [] })),
      api("/style-profile").catch(() => null),
    ]);
    st.gapData = gap;
    st.analytics = an;
    if (wt && wt.weights) st.weights = wt.weights;
    st.trips = (tr && tr.trips) || [];
    st.events = (ev && ev.events) || [];
    if (sp && sp.profile) st.styleProfile = sp.profile;
    render();
  }

  function renderGarmentCard(g) {
    const dot = resolveColor(g.primary_color);
    const imgUrl = g.image_filename ? `/api/p/armadio/media/${encodeURIComponent(g.image_filename)}` : "";
    return `
      <div class="ar-garment" data-gid="${g.id}">
        <div class="ar-g-media">
          ${imgUrl ? `<img src="${imgUrl}" alt="${esc(g.name)}" loading="lazy" />` : `<span style="font-size:28px;opacity:0.4;">👕</span>`}
          <span class="ar-g-badge">${esc(g.clean_status || "pulito")}</span>
          <button type="button" class="ar-g-fav" data-fav="${g.id}" aria-label="Preferito">${g.favorite ? "★" : "☆"}</button>
        </div>
        <div class="ar-g-meta">
          <span class="ar-g-name">${esc(g.name)}</span>
          ${dot ? `<span class="ar-g-dot" style="background:${dot};"></span>` : ""}
        </div>
      </div>`;
  }

  function openGarmentSheet(g) {
    if (!window.AppHubSheet) return;
    const imgUrl = g.image_filename ? `/api/p/armadio/media/${encodeURIComponent(g.image_filename)}` : "";
    const cpw = g.cost_per_wear != null ? `€${g.cost_per_wear}` : "—";
    window.AppHubSheet.open({
      title: g.name,
      subtitle: `${CAT_LABELS[g.category] || g.category} · ${g.primary_color || "Colore N/D"}`,
      contentHtml: `
        <div style="display:grid;gap:10px;">
          ${imgUrl ? `<img src="${imgUrl}" style="width:100%;max-height:240px;object-fit:cover;border-radius:14px;" />` : ""}
          <div class="ar-subcard ar-num" style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;text-align:center;font-size:12px;">
            <div><div class="muted">Indossato</div><strong>${g.times_worn || 0}×</strong></div>
            <div><div class="muted">Prezzo</div><strong>${g.price_eur ? `€${g.price_eur}` : "—"}</strong></div>
            <div><div class="muted">CPW</div><strong>${cpw}</strong></div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${["pulito", "indossato", "lavatrice"].map((cs) => `<button type="button" class="ar-btn ${g.clean_status === cs ? "primary" : ""}" data-gs-cs="${cs}">${cs}</button>`).join("")}
          </div>
          <div style="display:flex;gap:8px;">
            <button type="button" class="ar-btn" id="arShFav" style="flex:1;">${g.favorite ? "★ Rimuovi preferito" : "☆ Preferito"}</button>
            <button type="button" class="ar-btn danger" id="arShDel">Elimina</button>
          </div>
        </div>`,
      onMount: (sheetEl) => {
        sheetEl.querySelectorAll("[data-gs-cs]").forEach((b) => {
          b.onclick = async () => {
            await api(`/items/${g.id}`, { method: "PATCH", body: JSON.stringify({ clean_status: b.dataset.gsCs }) });
            window.AppHubSheet.close();
            await loadItems();
          };
        });
        const fb = sheetEl.querySelector("#arShFav");
        if (fb) fb.onclick = async () => {
          await api(`/items/${g.id}`, { method: "PATCH", body: JSON.stringify({ favorite: !g.favorite }) });
          window.AppHubSheet.close();
          await loadItems();
        };
        const db = sheetEl.querySelector("#arShDel");
        if (db) db.onclick = async () => {
          await api(`/items/${g.id}`, { method: "DELETE" });
          window.AppHubSheet.close();
          await loadItems();
        };
      },
    });
  }

  function openAddSheet() {
    if (!window.AppHubSheet) return;
    window.AppHubSheet.open({
      title: "Aggiungi al guardaroba",
      subtitle: "Scegli come inserire un nuovo capo",
      contentHtml: `
        <div style="display:grid;gap:8px;">
          <button type="button" class="ar-btn primary" data-add-mode="photo">Scatta / Carica foto (Vision)</button>
          <button type="button" class="ar-btn" data-add-mode="video">Scansiona con video</button>
          <button type="button" class="ar-btn" data-add-mode="manual">Inserimento manuale</button>
        </div>`,
      onMount: (sheetEl) => {
        sheetEl.querySelectorAll("[data-add-mode]").forEach((b) => {
          b.onclick = () => {
            st.addMode = b.dataset.addMode;
            st.draftPhotoB64 = "";
            window.AppHubSheet.close();
            openAddFormSheet();
          };
        });
      },
    });
  }

  function openAddFormSheet() {
    if (!window.AppHubSheet) return;
    const isPhoto = st.addMode === "photo";
    const isVideo = st.addMode === "video";
    window.AppHubSheet.open({
      title: isPhoto ? "Foto (Vision)" : (isVideo ? "Scansione video" : "Nuovo capo"),
      contentHtml: `
        <div style="display:grid;gap:8px;">
          ${(isPhoto || isVideo) ? `<input type="file" id="arAddFile" accept="${isVideo ? "video/*" : "image/*"}" class="ar-inp" />` : ""}
          ${isPhoto ? `<button type="button" class="ar-btn" id="arAnalyzeBtn">Analizza con Vision locale</button>` : ""}
          <input id="arName" class="ar-inp" placeholder="Nome capo (es. Giaccone blu)" value="${esc(st.draft.name)}" />
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <select id="arCatSel" class="ar-inp">
              ${Object.entries(CAT_LABELS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}
            </select>
            <input id="arColInp" class="ar-inp" placeholder="Colore (es. blu)" value="${esc(st.draft.primary_color)}" />
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <input id="arPriceInp" type="number" class="ar-inp" placeholder="Prezzo € (opz.)" />
            <select id="arFormSel" class="ar-inp">
              <option value="1">Informale</option><option value="2" selected>Quotidiano</option>
              <option value="3">Smart</option><option value="4">Formale</option>
            </select>
          </div>
          <div id="arAddMsg" class="muted" style="font-size:11.5px;"></div>
          <button type="button" class="ar-btn primary" id="arSaveItemBtn">Salva capo</button>
        </div>`,
      onMount: (sheetEl) => {
        const msg = sheetEl.querySelector("#arAddMsg");
        const fi = sheetEl.querySelector("#arAddFile");
        if (fi && isPhoto) {
          fi.onchange = async () => {
            if (fi.files && fi.files[0]) {
              st.draftPhotoB64 = await resizeImageToJpeg(fi.files[0]);
              if (msg) msg.textContent = "Foto pronta.";
            }
          };
        }
        const ab = sheetEl.querySelector("#arAnalyzeBtn");
        if (ab) ab.onclick = async () => {
          if (!st.draftPhotoB64) { if (msg) msg.textContent = "Carica prima una foto."; return; }
          if (msg) msg.textContent = "Analisi Vision in corso…";
          const res = await api("/items/analyze-photo", { method: "POST", body: JSON.stringify({ image_base64: st.draftPhotoB64 }) });
          if (res.ok && res.tags) {
            const t = res.tags;
            if (t.name_suggested) sheetEl.querySelector("#arName").value = t.name_suggested;
            if (t.category && CAT_LABELS[t.category]) sheetEl.querySelector("#arCatSel").value = t.category;
            if (t.primary_color) sheetEl.querySelector("#arColInp").value = t.primary_color;
            if (msg) msg.textContent = "Tag estratti da Vision locale!";
          } else {
            if (msg) msg.textContent = res.message || "Vision non disponibile: compila manualmente.";
          }
        };
        sheetEl.querySelector("#arSaveItemBtn").onclick = async () => {
          const nm = sheetEl.querySelector("#arName").value.trim();
          if (!nm) { if (msg) msg.textContent = "Inserisci un nome."; return; }
          await api("/items", {
            method: "POST",
            body: JSON.stringify({
              name: nm,
              category: sheetEl.querySelector("#arCatSel").value,
              primary_color: sheetEl.querySelector("#arColInp").value.trim(),
              price_eur: sheetEl.querySelector("#arPriceInp").value || null,
              formality: Number(sheetEl.querySelector("#arFormSel").value || 2),
              image_base64: st.draftPhotoB64 || "",
              tags_source: isPhoto && st.draftPhotoB64 ? "vision" : "manual",
            }),
          });
          window.AppHubSheet.close();
          await loadItems();
        };
      },
    });
  }

  function renderGuardaroba() {
    const cleanCnt = st.items.filter((x) => x.clean_status === "pulito").length;
    const washCnt = st.items.filter((x) => x.clean_status === "lavatrice").length;
    const showCarousel = st.items.length > 6 && !st.filtCat && !st.filtQ && !st.filtClean;
    const latest = showCarousel ? st.items.slice(0, 6) : [];
    return `
      <div class="ar-card" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div class="ar-num" style="font-size:12.5px;font-weight:600;">${st.items.length} capi · ${cleanCnt} puliti · ${washCnt} in lavatrice</div>
        <button type="button" class="ar-btn ghost" id="arOpenStudioLink" style="padding:5px 10px;font-size:11.5px;">Collezioni ›</button>
      </div>
      <div class="ar-card" style="display:grid;gap:8px;">
        <input id="arSearch" class="ar-inp" type="text" placeholder="Cerca capo, colore…" value="${esc(st.filtQ)}" />
        <div class="ar-pills">
          ${CAT_PILLS.map((c) => `<button type="button" class="ar-pill ${st.filtCat === c.id ? "active" : ""}" data-cat="${c.id}">${c.label}</button>`).join("")}
        </div>
      </div>
      ${showCarousel ? `
        <div class="ar-card">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--text-muted);margin-bottom:8px;">Ultimi inseriti</div>
          <div class="ar-carousel">${latest.map(renderGarmentCard).join("")}</div>
        </div>` : ""}
      <div class="ar-grid">${st.items.map(renderGarmentCard).join("") || `<div class="ar-card muted" style="grid-column:1/-1;text-align:center;">Nessun capo trovato. Usa <strong>+ Aggiungi</strong>.</div>`}</div>
      <button type="button" id="arFabAdd" class="ar-fab">+ Aggiungi</button>
    `;
  }

  function renderScoreBreakdown(sc) {
    if (!sc || !sc.breakdown) return "";
    const labels = { color: "Colore", style: "Stile", occasion: "Occasione", season: "Stagione", preference: "Preferenza" };
    return `
      <div class="ar-subcard" style="display:grid;gap:6px;margin-top:8px;">
        ${Object.entries(labels).map(([k, lbl]) => {
          const val = sc.breakdown[k] || 0;
          const pct = Math.round(((sc.weights && sc.weights[k]) || 0) * 100);
          return `<div style="font-size:11.5px;">
            <div style="display:flex;justify-content:space-between;" class="ar-num"><span>${lbl} (${pct}%)</span><strong>${val}</strong></div>
            <div class="ar-bd-bar"><span style="width:${val}%;"></span></div>
          </div>`;
        }).join("")}
      </div>`;
  }

  function renderOutfit() {
    const subs = [
      { id: "genera", label: "Genera" },
      { id: "editor", label: "Editor" },
      { id: "ispirazioni", label: "Ispirazioni" },
      { id: "salvati", label: "Salvati" },
    ];
    let body = "";
    if (st.outfitSub === "genera") {
      const cur = st.outfitProposals[st.outfitPropIdx] || null;
      body = `
        <div class="ar-card" style="display:grid;gap:8px;">
          <input id="arOutPrompt" class="ar-inp" placeholder="Prompt libero (es. cena informale senza nero)…" value="${esc(st.outfitPrompt)}" />
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <select id="arOutOcc" class="ar-inp">
              ${["quotidiano", "lavoro", "uscita", "elegante", "sport", "casa"].map((o) => `<option value="${o}" ${st.outfitOcc === o ? "selected" : ""}>${o}</option>`).join("")}
            </select>
            <select id="arOutSea" class="ar-inp">
              ${["auto", "primavera", "estate", "autunno", "inverno"].map((s) => `<option value="${s}" ${st.outfitSeason === s ? "selected" : ""}>${s}</option>`).join("")}
            </select>
          </div>
          <button type="button" class="ar-btn primary" id="arGenBtn">Genera 3 proposte</button>
        </div>
        ${cur ? `
          <div class="ar-card">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:14px;">Proposta ${st.outfitPropIdx + 1}/${st.outfitProposals.length}</strong>
              <button type="button" class="ar-pill active ar-num" id="arToggleBd">Score ${cur.score ? cur.score.total_score : "—"}</button>
            </div>
            <div class="muted" style="font-size:12px;margin:4px 0 8px;">${esc(cur.rationale_it || "")}</div>
            <div class="ar-grid">${(cur.items || []).map(renderGarmentCard).join("")}</div>
            ${st.showBreakdown ? renderScoreBreakdown(cur.score) : ""}
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
              <button type="button" class="ar-btn" id="arNextProp">Altra proposta ›</button>
              <button type="button" class="ar-btn primary" id="arSaveProp">Salva outfit</button>
            </div>
          </div>` : `<div class="ar-card muted" style="text-align:center;">Premi <strong>Genera 3 proposte</strong> per combinare il tuo guardaroba.</div>`}
      `;
    } else if (st.outfitSub === "editor") {
      const slotNames = [["outer", "Esterno"], ["base", "Top"], ["mid", "Maglia / Abito"], ["bottom", "Bottom"], ["shoes", "Scarpe"], ["accessory", "Accessori"]];
      body = `
        <div class="ar-card">
          <div class="ar-slot-grid">
            ${slotNames.map(([k, lbl]) => `
              <div class="ar-subcard">
                <div class="muted" style="font-size:11px;margin-bottom:4px;">${lbl}</div>
                <select class="ar-inp" data-ed-slot="${k}" style="min-height:36px;padding:4px 8px;font-size:12px;">
                  <option value="">— Vuoto —</option>
                  ${st.items.filter((i) => i.category === k).map((i) => `<option value="${i.id}" ${Number(st.editorSlots[k]) === Number(i.id) ? "selected" : ""}>${esc(i.name)}</option>`).join("")}
                </select>
              </div>`).join("")}
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:12px;">
            <strong class="ar-num">Score live: ${st.editorScore ? st.editorScore.total_score : "—"}/100</strong>
            <button type="button" class="ar-btn primary" id="arSaveEdBtn">Salva outfit</button>
          </div>
          ${st.editorScore ? renderScoreBreakdown(st.editorScore) : ""}
        </div>`;
    } else if (st.outfitSub === "ispirazioni") {
      body = `
        <div class="ar-card" style="display:grid;gap:8px;">
          <div style="font-size:13px;font-weight:600;">Da foto ispirazione</div>
          <div class="muted" style="font-size:12px;">Carica un look esterno: AppHub cerca i capi più simili nel tuo guardaroba.</div>
          <input type="file" id="arInspFile" accept="image/*" class="ar-inp" />
          <button type="button" class="ar-btn primary" id="arInspMatchBtn">${st.inspBusy ? "Analisi…" : "Abbina al guardaroba"}</button>
          ${st.inspRes ? `
            <div class="ar-subcard">
              <strong class="ar-num">Compatibilità media: ${st.inspRes.overall_match_pct}%</strong>
              <div style="display:grid;gap:6px;margin-top:8px;">
                ${(st.inspRes.matches || []).map((m) => `
                  <div style="display:flex;justify-content:space-between;font-size:12px;">
                    <span>${esc(m.element.subtype || m.element.category)} (${esc(m.element.color || "")})</span>
                    <strong class="ar-num">${m.matched_garment ? `${esc(m.matched_garment.name)} · ${m.match_pct}%` : "Manca"}</strong>
                  </div>`).join("")}
              </div>
              <button type="button" class="ar-btn primary" id="arSaveInspBtn" style="margin-top:8px;width:100%;">Salva come outfit</button>
            </div>` : ""}
        </div>`;
    } else {
      const filt = st.savedOutfits.filter((o) => {
        if (st.savedFilter === "manual") return o.source === "manual";
        if (st.savedFilter === "auto") return o.source === "auto";
        if (st.savedFilter === "worn") return (o.times_worn || 0) > 0;
        return true;
      });
      body = `
        <div class="ar-pills">
          ${[["all", "Tutti"], ["manual", "Manuali"], ["auto", "Generati"], ["worn", "Già indossati"]].map(([k, l]) => `<button type="button" class="ar-pill ${st.savedFilter === k ? "active" : ""}" data-sf="${k}">${l}</button>`).join("")}
        </div>
        <div style="display:grid;gap:8px;">
          ${filt.map((o) => `
            <div class="ar-card" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <div>
                <strong>${esc(o.name)}</strong>
                <div class="muted ar-num" style="font-size:11.5px;">${esc(o.occasion)} · ${(o.garment_ids || []).length} capi · ${o.times_worn || 0}×</div>
              </div>
              <button type="button" class="ar-btn ghost" data-cmp="${o.id}">${st.compareIds.includes(o.id) ? "✓" : "Confronta"}</button>
            </div>`).join("") || `<div class="ar-card muted" style="text-align:center;">Nessun outfit salvato in questo filtro.</div>`}
        </div>
        ${st.compareIds.length === 2 ? `<div class="ar-card"><strong style="font-size:13px;">Confronto affiancato</strong><div class="ar-slot-grid" style="margin-top:8px;">${st.compareIds.map((cid) => { const o = st.savedOutfits.find((x) => x.id === cid); return `<div class="ar-subcard"><strong>${esc(o ? o.name : "")}</strong><div class="muted" style="font-size:11.5px;">${o ? `${(o.garment_ids || []).length} capi · ${esc(o.occasion)}` : ""}</div></div>`; }).join("")}</div></div>` : ""}
      `;
    }
    return `<div class="ar-pills">${subs.map((s) => `<button type="button" class="ar-pill ${st.outfitSub === s.id ? "active" : ""}" data-osub="${s.id}">${s.label}</button>`).join("")}</div>${body}`;
  }

  function renderLookToday() {
    const d = st.lookData;
    const w = (d && d.weather) || { temp_c: 18, condition: "Stabile", city: "" };
    const rec = d && d.recommended;
    return `
      <div class="ar-pills">
        <button type="button" class="ar-pill ${st.lookDay === "today" ? "active" : ""}" data-lday="today">Oggi</button>
        <button type="button" class="ar-pill ${st.lookDay === "tomorrow" ? "active" : ""}" data-lday="tomorrow">Preparati per domani</button>
      </div>
      <div class="ar-card ar-num" style="display:flex;justify-content:space-between;align-items:center;">
        <div><strong>${Math.round(w.temp_c || 18)}°C · ${esc(w.condition)}</strong><div class="muted" style="font-size:11.5px;">${esc(w.city || "Meteo locale")}</div></div>
        <button type="button" class="ar-btn ghost" id="arLookRegen">Rigenera</button>
      </div>
      ${rec ? `
        <div class="ar-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <strong>Consigliato</strong>
            <span class="ar-pill active ar-num">Score ${rec.score ? rec.score.total_score : "—"}</span>
          </div>
          <div class="ar-grid">${(rec.items || []).map(renderGarmentCard).join("")}</div>
          ${renderScoreBreakdown(rec.score)}
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
            <button type="button" class="ar-btn primary" id="arLookWear">Segna indossato</button>
            <button type="button" class="ar-btn" id="arLookAvatar">Prova su Avatar</button>
            <button type="button" class="ar-btn ghost" id="arLookSave">Salva</button>
          </div>
        </div>` : `<div class="ar-card muted">Caricamento suggerimento…</div>`}
    `;
  }

  function renderAvatar() {
    const active = st.avatarProfiles[0] || { name: "Principale", mode: "svg", height_cm: 175 };
    const topCol = st.avatarWorn.base ? resolveColor(st.avatarWorn.base.primary_color) : "#334155";
    const botCol = st.avatarWorn.bottom ? resolveColor(st.avatarWorn.bottom.primary_color) : "#1E293B";
    return `
      <div class="ar-card" style="display:grid;gap:10px;text-align:center;">
        <div style="font-size:14px;font-weight:700;">${esc(active.name)} · <span class="ar-num">${active.height_cm || 175} cm</span></div>
        <div style="display:flex;justify-content:center;padding:8px 0;">
          <svg viewBox="0 0 120 210" width="120" height="210" aria-label="Avatar SVG">
            <circle cx="60" cy="30" r="18" fill="${st.avatarDraft.skin}"/>
            <path d="M42 26 Q60 6 78 26" fill="${st.avatarDraft.hairColor}"/>
            <rect x="34" y="54" width="52" height="64" rx="14" fill="${topCol}"/>
            <rect x="38" y="120" width="20" height="66" rx="8" fill="${botCol}"/>
            <rect x="62" y="120" width="20" height="66" rx="8" fill="${botCol}"/>
          </svg>
        </div>
        <div class="muted" style="font-size:11.5px;">Virtual Try-On fotografico disponibile come modulo opzionale separato dall'LLM.</div>
      </div>
      <div class="ar-card" style="display:grid;gap:8px;">
        <strong style="font-size:13px;">Profilo Avatar</strong>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="arAvName" class="ar-inp" value="${esc(active.name)}" placeholder="Nome" />
          <input id="arAvH" type="number" class="ar-inp" value="${active.height_cm || 175}" placeholder="Altezza cm" />
        </div>
        <button type="button" class="ar-btn primary" id="arAvSave">Salva profilo</button>
      </div>
    `;
  }

  function renderStudio() {
    const secs = [
      ["gap", "Gap & CPW"],
      ["weights", "Pesi Score"],
      ["style", "Stile"],
      ["trips", "Viaggi"],
      ["events", "Calendario"],
    ];
    let body = "";
    if (st.studioSection === "gap") {
      const gaps = (st.gapData && st.gapData.gaps) || [];
      const cpw = (st.gapData && st.gapData.cpw_best) || [];
      body = `
        <div class="ar-card">
          <strong>Acquisti &amp; Gap Analysis</strong>
          <div style="display:grid;gap:6px;margin-top:8px;">
            ${gaps.map((g) => `<div class="ar-subcard ar-num" style="display:flex;justify-content:space-between;font-size:12px;"><span>${esc(CAT_LABELS[g.category] || g.category)} ${g.note ? `· ${esc(g.note)}` : ""}</span><strong>${g.have}/${g.target}</strong></div>`).join("") || `<div class="muted">Guardaroba bilanciato!</div>`}
          </div>
        </div>
        <div class="ar-card">
          <strong>Miglior Costo per Utilizzo (CPW)</strong>
          <div style="display:grid;gap:6px;margin-top:8px;">
            ${cpw.map((x) => `<div class="ar-subcard ar-num" style="display:flex;justify-content:space-between;font-size:12px;"><span>${esc(x.name)} (${x.times_worn}×)</span><strong>€${x.cost_per_wear}</strong></div>`).join("") || `<div class="muted">Aggiungi prezzi ai capi per vedere il CPW.</div>`}
          </div>
        </div>`;
    } else if (st.studioSection === "weights") {
      const w = st.weights || {};
      body = `
        <div class="ar-card" style="display:grid;gap:8px;">
          <strong>Intelligenza &amp; Pesi Scoring (25/25/20/15/15)</strong>
          ${Object.entries({ color: "Colore", style: "Stile", occasion: "Occasione", season: "Stagione", preference: "Preferenza" }).map(([k, lbl]) => `
            <label style="display:flex;justify-content:space-between;align-items:center;font-size:12.5px;" class="ar-num">
              <span>${lbl}</span>
              <input type="number" step="5" min="0" max="100" data-wt="${k}" value="${Math.round((w[k] || 0) * 100)}" class="ar-inp" style="width:82px;min-height:36px;" />
            </label>`).join("")}
          <button type="button" class="ar-btn primary" id="arSaveWeights">Salva pesi</button>
        </div>`;
    } else if (st.studioSection === "style") {
      body = `
        <div class="ar-card" style="display:grid;gap:8px;">
          <strong>Stile personale</strong>
          <input id="arSpCap" class="ar-inp" placeholder="Nome capsule wardrobe" value="${esc(st.styleProfile.capsule_name || "")}" />
          <textarea id="arSpNotes" class="ar-inp" placeholder="Note su palette, stili preferiti…">${esc(st.styleProfile.notes || "")}</textarea>
          <button type="button" class="ar-btn primary" id="arSaveSp">Salva stile</button>
        </div>`;
    } else if (st.studioSection === "trips") {
      body = `
        <div class="ar-card" style="display:grid;gap:8px;">
          <strong>Viaggi e valigia</strong>
          <div style="display:flex;gap:8px;"><input id="arTrName" class="ar-inp" placeholder="Es. Weekend Milano" /><button type="button" class="ar-btn primary" id="arTrAdd">Crea</button></div>
          ${st.trips.map((t) => `<div class="ar-subcard" style="font-size:12px;"><strong>${esc(t.name)}</strong> · ${esc(t.destination || "")}</div>`).join("") || `<div class="muted">Nessun viaggio pianificato.</div>`}
        </div>`;
    } else {
      body = `
        <div class="ar-card" style="display:grid;gap:8px;">
          <strong>Pianificazione / Calendario</strong>
          <div style="display:flex;gap:8px;"><input id="arEvTitle" class="ar-inp" placeholder="Es. Cena venerdì" /><button type="button" class="ar-btn primary" id="arEvAdd">Aggiungi</button></div>
          ${st.events.map((e) => `<div class="ar-subcard ar-num" style="font-size:12px;"><strong>${esc(e.event_date)}</strong> · ${esc(e.title)}</div>`).join("") || `<div class="muted">Nessun evento pianificato.</div>`}
        </div>`;
    }
    return `
      <div class="ar-card" style="display:flex;justify-content:space-between;align-items:center;">
        <strong>Studio Armadio</strong>
        <button type="button" class="ar-btn ghost" id="arBackWardrobe">← Guardaroba</button>
      </div>
      <div class="ar-pills">${secs.map(([k, l]) => `<button type="button" class="ar-pill ${st.studioSection === k ? "active" : ""}" data-ssec="${k}">${l}</button>`).join("")}</div>
      ${body}`;
  }

  function render() {
    let html = "";
    if (st.tab === "guardaroba") html = renderGuardaroba();
    else if (st.tab === "outfit") html = renderOutfit();
    else if (st.tab === "look") html = renderLookToday();
    else if (st.tab === "avatar") html = renderAvatar();
    else html = renderStudio();
    container.innerHTML = `<div class="ar-wrap">${html}</div>`;
    bindEvents();
  }

  function bindEvents() {
    // Guardaroba
    const fab = container.querySelector("#arFabAdd");
    if (fab) fab.onclick = openAddSheet;
    const os = container.querySelector("#arOpenStudioLink");
    if (os) os.onclick = () => setTab("studio", false);
    const sr = container.querySelector("#arSearch");
    if (sr) sr.onchange = () => { st.filtQ = sr.value.trim(); loadItems(); };
    container.querySelectorAll("[data-cat]").forEach((b) => { b.onclick = () => { st.filtCat = b.dataset.cat; loadItems(); }; });
    container.querySelectorAll("[data-fav]").forEach((b) => {
      b.onclick = async (e) => {
        e.stopPropagation();
        const g = st.items.find((x) => String(x.id) === String(b.dataset.fav));
        if (!g) return;
        await api(`/items/${g.id}`, { method: "PATCH", body: JSON.stringify({ favorite: !g.favorite }) });
        await loadItems();
      };
    });
    container.querySelectorAll("[data-gid]").forEach((card) => {
      card.onclick = () => {
        const g = st.items.find((x) => String(x.id) === String(card.dataset.gid));
        if (g) openGarmentSheet(g);
      };
    });

    // Outfit
    container.querySelectorAll("[data-osub]").forEach((b) => { b.onclick = () => { st.outfitSub = b.dataset.osub; render(); }; });
    const gb = container.querySelector("#arGenBtn");
    if (gb) gb.onclick = async () => {
      st.outfitPrompt = container.querySelector("#arOutPrompt").value.trim();
      st.outfitOcc = container.querySelector("#arOutOcc").value;
      st.outfitSeason = container.querySelector("#arOutSea").value;
      const res = await api(`/look-today?day=today&occasion=${encodeURIComponent(st.outfitOcc)}`).catch(() => null);
      if (res && res.recommended) {
        st.outfitProposals = [res.recommended, ...(res.alternatives || [])];
        st.outfitPropIdx = 0;
        render();
      }
    };
    const tb = container.querySelector("#arToggleBd");
    if (tb) tb.onclick = () => { st.showBreakdown = !st.showBreakdown; render(); };
    const np = container.querySelector("#arNextProp");
    if (np) np.onclick = () => { st.outfitPropIdx = (st.outfitPropIdx + 1) % Math.max(1, st.outfitProposals.length); render(); };
    const sp = container.querySelector("#arSaveProp");
    if (sp) sp.onclick = async () => {
      const cur = st.outfitProposals[st.outfitPropIdx];
      if (!cur) return;
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: `Outfit ${st.outfitOcc}`, occasion: st.outfitOcc, garment_ids: (cur.items || []).map((x) => x.id), source: "auto" }) });
      await loadOutfits();
    };
    container.querySelectorAll("[data-ed-slot]").forEach((sel) => {
      sel.onchange = async () => {
        st.editorSlots[sel.dataset.edSlot] = sel.value ? Number(sel.value) : null;
        const gids = Object.values(st.editorSlots).filter(Boolean);
        st.editorScore = await api("/outfit/score", { method: "POST", body: JSON.stringify({ garment_ids: gids, occasion: st.outfitOcc }) }).catch(() => null);
        render();
      };
    });
    const se = container.querySelector("#arSaveEdBtn");
    if (se) se.onclick = async () => {
      const gids = Object.values(st.editorSlots).filter(Boolean);
      if (!gids.length) return;
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: "Outfit manuale", occasion: st.outfitOcc, garment_ids: gids, source: "manual" }) });
      await loadOutfits();
    };
    const ib = container.querySelector("#arInspMatchBtn");
    if (ib) ib.onclick = async () => {
      st.inspBusy = true; render();
      const fi = container.querySelector("#arInspFile");
      let b64 = "";
      if (fi && fi.files && fi.files[0]) b64 = await resizeImageToJpeg(fi.files[0]);
      st.inspRes = await api("/inspirations/match", { method: "POST", body: JSON.stringify({ image_base64: b64 }) }).catch(() => null);
      st.inspBusy = false; render();
    };
    const si = container.querySelector("#arSaveInspBtn");
    if (si) si.onclick = async () => {
      const gids = ((st.inspRes && st.inspRes.matches) || []).map((m) => m.matched_garment && m.matched_garment.id).filter(Boolean);
      if (!gids.length) return;
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: "Da ispirazione", occasion: "quotidiano", garment_ids: gids, source: "inspiration" }) });
      await loadOutfits();
    };
    container.querySelectorAll("[data-sf]").forEach((b) => { b.onclick = () => { st.savedFilter = b.dataset.sf; render(); }; });
    container.querySelectorAll("[data-cmp]").forEach((b) => {
      b.onclick = () => {
        const id = Number(b.dataset.cmp);
        if (st.compareIds.includes(id)) st.compareIds = st.compareIds.filter((x) => x !== id);
        else st.compareIds = [...st.compareIds.slice(-1), id];
        render();
      };
    });

    // Look di oggi
    container.querySelectorAll("[data-lday]").forEach((b) => { b.onclick = () => { st.lookDay = b.dataset.lday; loadLookToday(); }; });
    const lr = container.querySelector("#arLookRegen");
    if (lr) lr.onclick = () => loadLookToday();
    const lw = container.querySelector("#arLookWear");
    if (lw) lw.onclick = async () => {
      const rec = st.lookData && st.lookData.recommended;
      if (!rec) return;
      await api("/outfit/mark-worn", { method: "POST", body: JSON.stringify({ garment_ids: (rec.items || []).map((x) => x.id), occasion: rec.occasion, weather: st.lookData.weather }) });
      await loadItems();
    };
    const la = container.querySelector("#arLookAvatar");
    if (la) la.onclick = () => {
      const rec = st.lookData && st.lookData.recommended;
      if (rec && rec.items) {
        rec.items.forEach((g) => { st.avatarWorn[g.category] = g; });
      }
      setTab("avatar", false);
    };
    const ls = container.querySelector("#arLookSave");
    if (ls) ls.onclick = async () => {
      const rec = st.lookData && st.lookData.recommended;
      if (!rec) return;
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: `Look ${st.lookDay}`, occasion: rec.occasion, garment_ids: (rec.items || []).map((x) => x.id), source: "auto" }) });
      await loadOutfits();
    };

    // Avatar
    const asv = container.querySelector("#arAvSave");
    if (asv) asv.onclick = async () => {
      await api("/avatar/profiles", { method: "POST", body: JSON.stringify({ name: container.querySelector("#arAvName").value || "Principale", height_cm: Number(container.querySelector("#arAvH").value || 175), mode: "svg" }) });
      await loadAvatars();
    };

    // Studio
    const bw = container.querySelector("#arBackWardrobe");
    if (bw) bw.onclick = () => setTab("guardaroba", false);
    container.querySelectorAll("[data-ssec]").forEach((b) => { b.onclick = () => { st.studioSection = b.dataset.ssec; render(); }; });
    const sw = container.querySelector("#arSaveWeights");
    if (sw) sw.onclick = async () => {
      const raw = {};
      container.querySelectorAll("[data-wt]").forEach((inp) => { raw[inp.dataset.wt] = Number(inp.value || 0); });
      const res = await api("/scoring-weights", { method: "PATCH", body: JSON.stringify({ weights: raw }) });
      if (res && res.weights) st.weights = res.weights;
      render();
    };
    const ssp = container.querySelector("#arSaveSp");
    if (ssp) ssp.onclick = async () => {
      await api("/style-profile", { method: "PATCH", body: JSON.stringify({ capsule_name: container.querySelector("#arSpCap").value, notes: container.querySelector("#arSpNotes").value }) });
      await loadStudioData();
    };
    const tra = container.querySelector("#arTrAdd");
    if (tra) tra.onclick = async () => {
      const nm = container.querySelector("#arTrName").value.trim();
      if (!nm) return;
      await api("/trips", { method: "POST", body: JSON.stringify({ name: nm }) });
      await loadStudioData();
    };
    const eva = container.querySelector("#arEvAdd");
    if (eva) eva.onclick = async () => {
      const ti = container.querySelector("#arEvTitle").value.trim();
      if (!ti) return;
      await api("/events", { method: "POST", body: JSON.stringify({ title: ti }) });
      await loadStudioData();
    };
  }

  // Initial load
  loadItems();
}
