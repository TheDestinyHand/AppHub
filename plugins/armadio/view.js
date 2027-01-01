// Personal Wardrobe Intelligence — Armadio 2.1.0-beta.1 (M3 Expressive, Algorithm-First / LLM-Optional)
export function mount(container, host) {
  const TABS = [
    { id: "oggi", label: "Oggi" },
    { id: "guardaroba", label: "Guardaroba" },
    { id: "outfit", label: "Outfit" },
    { id: "avatar", label: "Avatar" },
  ];
  const CAT_LABELS = {
    base: "Top",
    bottom: "Bottom",
    mid: "Abiti / Mid",
    outer: "Esterni",
    shoes: "Scarpe",
    accessory: "Accessori",
    other: "Altro",
  };
  const CAT_PILLS = [
    { id: "", label: "Tutti" },
    { id: "base", label: "Top" },
    { id: "bottom", label: "Bottom" },
    { id: "mid", label: "Abiti" },
    { id: "outer", label: "Esterni" },
    { id: "shoes", label: "Scarpe" },
    { id: "accessory", label: "Accessori" },
    { id: "other", label: "Altro" },
  ];
  const OCC_LIST = ["quotidiano", "lavoro", "uscita", "elegante", "sport", "casa"];
  const SEA_LIST = ["auto", "primavera", "estate", "autunno", "inverno"];
  const STYLE_LIST = ["casual", "smart_casual", "elegante", "sportivo", "minimal"];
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
  const toast = (m) => { if (host && host.toast) host.toast(m); };
  const api = async (path, opts = {}) => host.api(`/api/p/armadio${path}`, opts);
  const mediaUrl = (fn) => fn ? `/api/p/armadio/media/${encodeURIComponent(fn)}` : "";

  const validTabs = ["oggi", "guardaroba", "outfit", "avatar", "studio"];
  const st = {
    tab: validTabs.includes(host.initialTab) ? host.initialTab : "oggi",
    outfitSub: "genera",
    lookDay: "today",
    lookOcc: "quotidiano",
    lookNote: "",
    lookHeroIdx: 0,
    lookBreakdownOpen: false,
    lookData: null,
    items: [],
    viewMode: "grid", // grid | list
    filtCat: "",
    filtClean: "",
    filtSeason: "",
    filtQ: "",
    savedOutfits: [],
    savedFilter: "all",
    compareIds: [],
    compareOnAvatar: false,
    outfitPrompt: "",
    outfitOcc: "quotidiano",
    outfitSeason: "auto",
    outfitStyle: "casual",
    outfitFiltOpen: false,
    outfitProposals: [],
    outfitPropIdx: 0,
    showBreakdown: false,
    editorSlots: { outer: null, base: null, mid: null, bottom: null, shoes: null, accessory: null },
    editorScore: null,
    inspPhotoB64: "",
    inspElements: [],
    inspRes: null,
    inspBusy: false,
    avatarProfiles: [],
    avatarWorn: { outer: null, mid: null, base: null, bottom: null, shoes: null, accessory: null },
    avatarLayer: "base",
    avatarDraft: { skin: "#F1C27D", hairColor: "#2C222B" },
    aiTier: "algo",
    gapData: null,
    analytics: null,
    weights: { color: 0.25, style: 0.25, occasion: 0.20, season: 0.15, preference: 0.15 },
    trips: [],
    events: [],
    styleProfile: { palette: ["nero", "bianco", "blu", "grigio", "beige"], styles: ["casual", "smart_casual"], capsule_name: "", notes: "" },
    studioSection: "overview", // overview | wardrobe | calendar | trips | style | gap | stats | system
  };

  function injectStyles() {
    if (document.getElementById("armadioV21Styles")) return;
    const css = document.createElement("style");
    css.id = "armadioV21Styles";
    css.textContent = `
      .ar-wrap { display:grid; gap:12px; padding-bottom: calc(96px + env(safe-area-inset-bottom, 0px)); }
      .ar-card { background: var(--surface, #171921); border: 1px solid rgba(255,255,255,0.06); border-radius: 20px; padding: 14px 16px; }
      .ar-subcard { background: var(--surface-high, #212430); border-radius: 14px; padding: 10px 12px; }
      .ar-hairline { border-top: 1px solid rgba(255,255,255,0.06); margin-top:10px; padding-top:10px; }
      .ar-pills { display:flex; gap:6px; overflow-x:auto; flex-wrap:nowrap; padding-bottom:2px; scrollbar-width:none; }
      .ar-pills::-webkit-scrollbar { display:none; }
      .ar-pill { border:none; border-radius:999px; padding:7px 13px; font-size:12px; font-weight:600; white-space:nowrap; flex-shrink:0; background: var(--surface-high, #212430); color: var(--text-muted); cursor:pointer; }
      .ar-pill.active { background: var(--accent); color: var(--on-accent, #fff); }
      .ar-btn { border:none; border-radius:999px; padding:9px 14px; font-size:12.5px; font-weight:600; background: var(--surface-high, #212430); color: var(--text); cursor:pointer; white-space:nowrap; }
      .ar-btn.primary { background: var(--accent); color: var(--on-accent, #fff); }
      .ar-btn.ghost { background: rgba(255,255,255,0.06); color: var(--text-muted); }
      .ar-btn.danger { background: rgba(239,68,68,0.14); color: #FCA5A5; }
      .ar-inp { width:100%; min-height:42px; border-radius:14px; border:1px solid rgba(255,255,255,0.08); background: var(--surface-high, #212430); color: var(--text); padding:8px 12px; font-size:13px; box-sizing:border-box; }
      .ar-num { font-variant-numeric: tabular-nums; }
      .ar-grid { display:grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap:10px; }
      @media (min-width: 720px) { .ar-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
      @media (min-width: 1024px) { .ar-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
      .ar-list { display:grid; gap:8px; }
      .ar-list-row { display:flex; align-items:center; gap:10px; background: var(--surface, #171921); border:1px solid rgba(255,255,255,0.06); border-radius:16px; padding:8px 10px; cursor:pointer; }
      .ar-list-thumb { width:48px; height:64px; border-radius:10px; overflow:hidden; background: var(--surface-high, #212430); flex-shrink:0; display:flex; align-items:center; justify-content:center; }
      .ar-list-thumb img { width:100%; height:100%; object-fit:cover; }
      .ar-garment { position:relative; border-radius:18px; overflow:hidden; background: var(--surface, #171921); border:1px solid rgba(255,255,255,0.06); cursor:pointer; display:flex; flex-direction:column; }
      .ar-g-media { position:relative; aspect-ratio: 3 / 4; background: var(--surface-high, #212430); display:flex; align-items:center; justify-content:center; overflow:hidden; }
      .ar-g-media img { width:100%; height:100%; object-fit:cover; }
      .ar-g-badge { position:absolute; top:8px; left:8px; font-size:10px; font-weight:600; padding:2px 8px; border-radius:999px; background:rgba(13,14,18,0.74); color:#F4F4F6; }
      .ar-g-fav { position:absolute; top:6px; right:6px; width:28px; height:28px; border-radius:999px; border:none; background:rgba(13,14,18,0.62); color:#FBBF24; font-size:13px; cursor:pointer; display:flex; align-items:center; justify-content:center; }
      .ar-g-meta { padding:8px 10px 9px; display:flex; align-items:center; justify-content:space-between; gap:6px; }
      .ar-g-name { font-size:12.5px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      .ar-g-dot { width:10px; height:10px; border-radius:999px; border:1px solid rgba(255,255,255,0.28); flex-shrink:0; }
      .ar-carousel { display:flex; gap:10px; overflow-x:auto; padding-bottom:4px; scrollbar-width:none; }
      .ar-carousel::-webkit-scrollbar { display:none; }
      .ar-carousel .ar-garment { width:124px; flex-shrink:0; }
      .ar-hero-grid { display:grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap:10px; width:100%; }
      .ar-hero-item { background: var(--surface-high, #212430); border-radius:14px; overflow:hidden; display:flex; flex-direction:column; border:1px solid rgba(255,255,255,0.05); }
      .ar-hero-photo { width:100%; aspect-ratio: 3 / 4; object-fit:cover; display:block; }
      .ar-hero-ph { width:100%; aspect-ratio: 4 / 3; display:flex; align-items:center; justify-content:center; position:relative; }
      .ar-hero-ph-swatch { position:absolute; top:8px; right:8px; width:12px; height:12px; border-radius:999px; border:1.5px solid rgba(255,255,255,0.35); box-shadow:0 1px 4px rgba(0,0,0,0.35); }
      .ar-hero-meta { padding:7px 9px 8px; display:flex; align-items:center; gap:6px; min-width:0; }
      .ar-hero-meta-txt { min-width:0; flex:1; }
      .ar-hero-meta-name { font-size:12px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      .ar-hero-meta-cat { font-size:10.5px; color: var(--text-muted); }
      .ar-layer-pills { display:flex; gap:5px; overflow-x:auto; flex-wrap:nowrap; padding-bottom:2px; scrollbar-width:none; }
      .ar-layer-pills::-webkit-scrollbar { display:none; }
      .ar-layer-pills .ar-pill { padding:6px 10px; font-size:11.5px; }
      .ar-alt-row { display:flex; gap:10px; overflow-x:auto; padding-bottom:4px; scrollbar-width:none; }
      .ar-alt-row::-webkit-scrollbar { display:none; }
      .ar-alt-card { min-width:190px; flex:1; border-radius:16px; background: var(--surface, #171921); border:1px solid rgba(255,255,255,0.06); padding:10px 12px; cursor:pointer; }
      .ar-fab { position:fixed; right:16px; bottom: calc(76px + env(safe-area-inset-bottom, 0px)); z-index:45; border:none; border-radius:999px; padding:12px 18px; font-weight:700; font-size:13px; background: var(--accent); color: var(--on-accent, #fff); box-shadow: 0 8px 24px rgba(0,0,0,0.42); cursor:pointer; transition: transform 200ms ease, opacity 180ms ease; }
      .ar-fab.nav-hidden, .ar-fab.is-hidden { transform: translateY(140%); opacity:0; pointer-events:none; }
      .ar-bd-bar { height:6px; border-radius:999px; background: rgba(255,255,255,0.08); overflow:hidden; margin-top:2px; }
      .ar-bd-bar > span { display:block; height:100%; border-radius:999px; background: var(--accent); }
      .ar-avatar-stage { min-height: 54vh; max-height: 64vh; display:flex; flex-direction:column; align-items:center; justify-content:center; position:relative; border-radius:20px; background: var(--surface-high, #212430); overflow:hidden; padding:16px; }
      .ar-avatar-stage img.ar-av-photo { max-height:48vh; width:auto; max-width:100%; border-radius:14px; object-fit:cover; }
      .ar-status-pill { font-size:10.5px; font-weight:700; padding:3px 9px; border-radius:999px; }
      .ar-status-ok { background:rgba(34,197,94,0.18); color:#86EFAC; }
      .ar-status-sim { background:rgba(59,130,246,0.18); color:#93C5FD; }
      .ar-status-alt { background:rgba(245,158,11,0.18); color:#FCD34D; }
      .ar-status-no { background:rgba(239,68,68,0.18); color:#FCA5A5; }
      .ar-studio-row { display:flex; justify-content:space-between; align-items:center; gap:10px; padding:11px 0; border-bottom:1px solid rgba(255,255,255,0.06); cursor:pointer; }
      .ar-studio-row:last-child { border-bottom:none; }
      .ar-details summary { cursor:pointer; font-size:12.5px; font-weight:600; color:var(--text-muted); padding:6px 0; }
      .ar-gallery { display:flex; gap:8px; overflow-x:auto; scroll-snap-type:x mandatory; scrollbar-width:none; }
      .ar-gallery::-webkit-scrollbar { display:none; }
      .ar-gallery-slide { min-width:86%; aspect-ratio:3/4; border-radius:14px; overflow:hidden; background:var(--surface-high,#212430); scroll-snap-align:center; position:relative; display:flex; align-items:center; justify-content:center; }
      .ar-gallery-slide img { width:100%; height:100%; object-fit:cover; }
    `;
    document.head.appendChild(css);
  }
  injectStyles();

  // Auto-hide FAB allo swipe/scroll
  let _lastTouchY = 0;
  function setFabHidden(hidden) {
    const fab = container.querySelector("#arFabAdd");
    if (fab) fab.classList.toggle("is-hidden", !!hidden);
  }
  if (!container._arFabBound) {
    container._arFabBound = true;
    container.addEventListener("touchstart", (e) => {
      if (e.touches && e.touches[0]) _lastTouchY = e.touches[0].clientY;
    }, { passive: true });
    container.addEventListener("touchmove", (e) => {
      if (!e.touches || !e.touches[0]) return;
      const dy = e.touches[0].clientY - _lastTouchY;
      if (dy < -12) setFabHidden(true);
      else if (dy > 12) setFabHidden(false);
    }, { passive: true });
  }

  function updateHeaderAction() {
    if (!host.setHeaderAction) return;
    if (st.tab === "studio") {
      host.setHeaderAction("");
      return;
    }
    host.setHeaderAction(`<button type="button" class="ar-btn ghost" id="arHdrStudio" style="padding:6px 12px;font-size:12px;">Studio ↗</button>`);
    const hs = document.getElementById("arHdrStudio");
    if (hs) hs.onclick = () => { st.studioSection = "overview"; setTab("studio", false); };
  }

  function catSvgIcon(cat, colorHex) {
    const stroke = "rgba(255,255,255,0.78)";
    const fill = colorHex || "rgba(255,255,255,0.16)";
    if (cat === "bottom") {
      return `<svg viewBox="0 0 64 64" width="46" height="46" aria-hidden="true"><path d="M18 10h28l4 44h-12l-6-26-6 26H14z" fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/></svg>`;
    }
    if (cat === "outer") {
      return `<svg viewBox="0 0 64 64" width="46" height="46" aria-hidden="true"><path d="M22 10l10 8 10-8 10 8 6 14-8 4-3-9v27H17V27l-3 9-8-4 6-14z" fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/><line x1="32" y1="18" x2="32" y2="54" stroke="${stroke}" stroke-width="1.8"/></svg>`;
    }
    if (cat === "mid") {
      return `<svg viewBox="0 0 64 64" width="46" height="46" aria-hidden="true"><path d="M23 10h18l5 12 8 30H10l8-30z" fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/></svg>`;
    }
    if (cat === "shoes") {
      return `<svg viewBox="0 0 64 64" width="46" height="46" aria-hidden="true"><path d="M10 38l10-14 8 8 16 4c6 2 10 6 10 10H10z" fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/></svg>`;
    }
    if (cat === "accessory") {
      return `<svg viewBox="0 0 64 64" width="46" height="46" aria-hidden="true"><rect x="14" y="24" width="36" height="26" rx="6" fill="${fill}" stroke="${stroke}" stroke-width="2"/><path d="M24 24v-6a8 8 0 0 1 16 0v6" fill="none" stroke="${stroke}" stroke-width="2"/></svg>`;
    }
    return `<svg viewBox="0 0 64 64" width="46" height="46" aria-hidden="true"><path d="M22 12c2 5 18 5 20 0l10 6 6 12-10 5-3-8v27H19V27l-3 8-10-5 6-12z" fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linejoin="round"/></svg>`;
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validTabs.includes(tabId) ? tabId : "oggi";
    if (!fromRouter && host.syncTabUrl) host.syncTabUrl(st.tab, false);
    if (host.setNav) host.setNav(TABS, st.tab === "studio" ? "" : st.tab, (id) => setTab(id, false));
    updateHeaderAction();
    render();
    if (st.tab === "oggi" && !st.lookData) loadLookToday();
    if (st.tab === "studio" && !st.gapData) loadStudioData();
    if (st.tab === "avatar" && !st.avatarProfiles.length) loadAvatars();
    if (st.tab === "outfit" && !st.savedOutfits.length) loadOutfits();
  }

  updateHeaderAction();
  if (host.registerTabHandler) host.registerTabHandler(async (tabId) => setTab(tabId, true));
  if (host.syncTabUrl) host.syncTabUrl(st.tab, true);
  if (host.setNav) host.setNav(TABS, st.tab === "studio" ? "" : st.tab, (id) => setTab(id, false));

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
    if (st.filtSeason) p.set("season", st.filtSeason);
    if (st.filtQ) p.set("q", st.filtQ);
    const res = await api(`/items?${p.toString()}`).catch(() => ({ items: [] }));
    st.items = res.items || [];
    render();
  }

  async function loadOutfits() {
    const res = await api("/outfits").catch(() => ({ outfits: [] }));
    st.savedOutfits = res.outfits || [];
    render();
  }

  async function loadLookToday() {
    const res = await api(`/look-today?day=${st.lookDay}&occasion=${encodeURIComponent(st.lookOcc)}`).catch(() => null);
    st.lookData = res;
    st.lookHeroIdx = 0;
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

  function renderScoreBreakdown(sc) {
    if (!sc || !sc.breakdown) return "";
    const labels = { color: "Colore", style: "Stile", occasion: "Occasione", season: "Stagione", preference: "Preferenza" };
    return `
      <div class="ar-subcard" style="display:grid;gap:7px;margin-top:8px;">
        ${Object.entries(labels).map(([k, lbl]) => {
          const val = sc.breakdown[k] || 0;
          const pct = Math.round(((sc.weights && sc.weights[k]) || 0) * 100);
          return `<div style="font-size:11.5px;">
            <div style="display:flex;justify-content:space-between;" class="ar-num"><span>${lbl} (${pct}%)</span><strong>${val}</strong></div>
            <div class="ar-bd-bar"><span style="width:${val}%;"></span></div>
          </div>`;
        }).join("")}
        ${(sc.notes || []).length ? `<div class="muted" style="font-size:11px;">${esc(sc.notes.join(" · "))}</div>` : ""}
      </div>`;
  }

  function renderGarmentCard(g) {
    const dot = resolveColor(g.primary_color);
    const imgUrl = mediaUrl(g.image_filename);
    const showWash = g.clean_status === "lavatrice";
    return `
      <div class="ar-garment" data-gid="${g.id}">
        <div class="ar-g-media">
          ${imgUrl ? `<img src="${imgUrl}" alt="${esc(g.name)}" loading="lazy" />` : `<span style="font-size:30px;opacity:0.35;">👕</span>`}
          ${showWash ? `<span class="ar-g-badge">in lavatrice</span>` : ""}
          ${g.favorite ? `<button type="button" class="ar-g-fav" data-fav="${g.id}" aria-label="Preferito">★</button>` : `<button type="button" class="ar-g-fav" data-fav="${g.id}" aria-label="Preferito" style="opacity:0.55;color:#fff;">☆</button>`}
        </div>
        <div class="ar-g-meta">
          <span class="ar-g-name">${esc(g.name)}</span>
          ${dot ? `<span class="ar-g-dot" style="background:${dot};"></span>` : ""}
        </div>
      </div>`;
  }

  function renderGarmentRow(g) {
    const dot = resolveColor(g.primary_color);
    const imgUrl = mediaUrl(g.image_filename);
    return `
      <div class="ar-list-row" data-gid="${g.id}">
        <div class="ar-list-thumb">
          ${imgUrl ? `<img src="${imgUrl}" alt="${esc(g.name)}" />` : `<span style="opacity:0.4;">👕</span>`}
        </div>
        <div style="flex:1;min-width:0;">
          <div style="font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(g.name)}</div>
          <div class="muted" style="font-size:11.5px;">${esc(CAT_LABELS[g.category] || g.category)} · ${esc(g.clean_status || "pulito")}</div>
        </div>
        ${dot ? `<span class="ar-g-dot" style="background:${dot};"></span>` : ""}
        ${g.favorite ? `<span style="color:#FBBF24;font-size:13px;">★</span>` : ""}
      </div>`;
  }

  function openLookContextSheet() {
    if (!window.AppHubSheet) return;
    window.AppHubSheet.open({
      title: "Contesto del look",
      subtitle: st.lookDay === "tomorrow" ? "Preparati per domani" : "Oggi",
      contentHtml: `
        <div style="display:grid;gap:10px;">
          <label style="font-size:12px;">Occasione
            <select id="arCtxOcc" class="ar-inp" style="margin-top:4px;">
              ${OCC_LIST.map((o) => `<option value="${o}" ${st.lookOcc === o ? "selected" : ""}>${o}</option>`).join("")}
            </select>
          </label>
          <label style="font-size:12px;">Nota / impegno (opzionale)
            <input id="arCtxNote" class="ar-inp" style="margin-top:4px;" value="${esc(st.lookNote)}" placeholder="Es. Riunione in ufficio, cena…" />
          </label>
          <button type="button" class="ar-btn primary" id="arCtxApply">Aggiorna proposta</button>
        </div>`,
      onMount: (el) => {
        el.querySelector("#arCtxApply").onclick = () => {
          st.lookOcc = el.querySelector("#arCtxOcc").value;
          st.lookNote = el.querySelector("#arCtxNote").value.trim();
          window.AppHubSheet.close();
          loadLookToday();
        };
      },
    });
  }

  function openFiltersSheet() {
    if (!window.AppHubSheet) return;
    window.AppHubSheet.open({
      title: "Filtri guardaroba",
      contentHtml: `
        <div style="display:grid;gap:10px;">
          <label style="font-size:12px;">Stato pulizia
            <select id="arFClean" class="ar-inp" style="margin-top:4px;">
              <option value="">Tutti</option>
              <option value="pulito" ${st.filtClean === "pulito" ? "selected" : ""}>Pulito</option>
              <option value="indossato" ${st.filtClean === "indossato" ? "selected" : ""}>Indossato</option>
              <option value="lavatrice" ${st.filtClean === "lavatrice" ? "selected" : ""}>In lavatrice</option>
            </select>
          </label>
          <label style="font-size:12px;">Stagione
            <select id="arFSea" class="ar-inp" style="margin-top:4px;">
              <option value="">Tutte</option>
              ${["primavera", "estate", "autunno", "inverno"].map((s) => `<option value="${s}" ${st.filtSeason === s ? "selected" : ""}>${s}</option>`).join("")}
            </select>
          </label>
          <div style="display:flex;gap:8px;">
            <button type="button" class="ar-btn ghost" id="arFReset" style="flex:1;">Azzera</button>
            <button type="button" class="ar-btn primary" id="arFApply" style="flex:1;">Applica</button>
          </div>
        </div>`,
      onMount: (el) => {
        el.querySelector("#arFReset").onclick = () => {
          st.filtClean = ""; st.filtSeason = ""; st.filtCat = "";
          window.AppHubSheet.close();
          loadItems();
        };
        el.querySelector("#arFApply").onclick = () => {
          st.filtClean = el.querySelector("#arFClean").value;
          st.filtSeason = el.querySelector("#arFSea").value;
          window.AppHubSheet.close();
          loadItems();
        };
      },
    });
  }

  function openAddSheet() {
    if (!window.AppHubSheet) return;
    window.AppHubSheet.open({
      title: "Aggiungi capo",
      subtitle: "Scegli la modalità di inserimento",
      contentHtml: `
        <div style="display:grid;gap:8px;">
          <button type="button" class="ar-btn primary" data-add-mode="photo">Scatta / Carica foto (Vision)</button>
          <button type="button" class="ar-btn" data-add-mode="video">Scansiona con video</button>
          <button type="button" class="ar-btn" data-add-mode="manual">Inserimento manuale</button>
        </div>`,
      onMount: (el) => {
        el.querySelectorAll("[data-add-mode]").forEach((b) => {
          b.onclick = () => {
            const mode = b.dataset.addMode;
            window.AppHubSheet.close();
            openAddFormSheet(mode);
          };
        });
      },
    });
  }

  function openAddFormSheet(mode) {
    if (!window.AppHubSheet) return;
    let photoB64 = "";
    const isPhoto = mode === "photo";
    const isVideo = mode === "video";
    window.AppHubSheet.open({
      title: isPhoto ? "Foto (Vision locale)" : (isVideo ? "Scansione video" : "Inserimento manuale"),
      contentHtml: `
        <div style="display:grid;gap:9px;">
          <input type="file" id="arAddFile" accept="${isVideo ? "video/*" : "image/*"}" class="ar-inp" />
          ${isPhoto ? `<button type="button" class="ar-btn" id="arAnalyzeBtn">Analizza con Vision locale</button>` : ""}
          <input id="arName" class="ar-inp" placeholder="Nome capo (es. Camicia blu)" />
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <select id="arCatSel" class="ar-inp">
              ${Object.entries(CAT_LABELS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}
            </select>
            <input id="arColInp" class="ar-inp" placeholder="Colore (es. blu)" />
          </div>
          <details class="ar-details">
            <summary>Dettagli opzionali</summary>
            <div style="display:grid;gap:8px;padding-top:6px;">
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                <input id="arPriceInp" type="number" class="ar-inp" placeholder="Prezzo €" />
                <select id="arFormSel" class="ar-inp">
                  <option value="1">Informale</option><option value="2" selected>Quotidiano</option>
                  <option value="3">Smart</option><option value="4">Formale</option>
                </select>
              </div>
              <input id="arSubInp" class="ar-inp" placeholder="Sottocategoria (es. oxford, trench)" />
              <div style="display:flex;gap:12px;font-size:12px;">
                <label style="display:flex;gap:6px;align-items:center;"><input type="checkbox" id="arRainChk"> Antipioggia</label>
                <label style="display:flex;gap:6px;align-items:center;"><input type="checkbox" id="arWindChk"> Antivento</label>
              </div>
              <textarea id="arNotesInp" class="ar-inp" placeholder="Note cura / tessuto…"></textarea>
            </div>
          </details>
          <div id="arAddMsg" class="muted" style="font-size:11.5px;"></div>
          <button type="button" class="ar-btn primary" id="arSaveItemBtn">Salva capo</button>
        </div>`,
      onMount: (el) => {
        const msg = el.querySelector("#arAddMsg");
        const fi = el.querySelector("#arAddFile");
        if (fi && !isVideo) {
          fi.onchange = async () => {
            if (fi.files && fi.files[0]) {
              photoB64 = await resizeImageToJpeg(fi.files[0]);
              if (msg) msg.textContent = "Foto caricata.";
            }
          };
        }
        const ab = el.querySelector("#arAnalyzeBtn");
        if (ab) ab.onclick = async () => {
          if (!photoB64) { if (msg) msg.textContent = "Seleziona prima una foto."; return; }
          if (msg) msg.textContent = "Analisi Vision in corso…";
          const res = await api("/items/analyze-photo", { method: "POST", body: JSON.stringify({ image_base64: photoB64 }) }).catch(() => ({ ok: false }));
          if (res.ok && res.tags) {
            const t = res.tags;
            if (t.name_suggested) el.querySelector("#arName").value = t.name_suggested;
            if (t.category && CAT_LABELS[t.category]) el.querySelector("#arCatSel").value = t.category;
            if (t.primary_color) el.querySelector("#arColInp").value = t.primary_color;
            if (msg) msg.textContent = "Tag estratti da Vision locale!";
          } else {
            if (msg) msg.textContent = "Vision offline: compila nome, categoria e colore manualmente.";
          }
        };
        el.querySelector("#arSaveItemBtn").onclick = async () => {
          const nm = el.querySelector("#arName").value.trim();
          if (!nm) { if (msg) msg.textContent = "Inserisci il nome del capo."; return; }
          const catRaw = el.querySelector("#arCatSel").value;
          await api("/items", {
            method: "POST",
            body: JSON.stringify({
              name: nm,
              category: catRaw === "other" ? "accessory" : catRaw,
              primary_color: el.querySelector("#arColInp").value.trim(),
              subtype: el.querySelector("#arSubInp") ? el.querySelector("#arSubInp").value.trim() : "",
              price_eur: el.querySelector("#arPriceInp") && el.querySelector("#arPriceInp").value ? Number(el.querySelector("#arPriceInp").value) : null,
              formality: el.querySelector("#arFormSel") ? Number(el.querySelector("#arFormSel").value || 2) : 2,
              rainproof: !!(el.querySelector("#arRainChk") && el.querySelector("#arRainChk").checked),
              windproof: !!(el.querySelector("#arWindChk") && el.querySelector("#arWindChk").checked),
              notes: el.querySelector("#arNotesInp") ? el.querySelector("#arNotesInp").value.trim() : "",
              image_base64: photoB64,
              tags_source: isPhoto && photoB64 ? "vision" : "manual",
            }),
          });
          window.AppHubSheet.close();
          toast("Capo aggiunto");
          await loadItems();
        };
      },
    });
  }

  async function openGarmentSheet(g) {
    if (!window.AppHubSheet) return;
    const extraRes = await api(`/items/${g.id}/images`).catch(() => ({ images: [] }));
    const gallery = [];
    if (g.image_filename) gallery.push({ kind: "Originale", filename: g.image_filename });
    (extraRes.images || []).forEach((im) => {
      const kmap = { original: "Originale", cutout: "Isolata", mask: "Dettagli", thumb: "Fronte", avatar_asset: "Retro" };
      gallery.push({ kind: kmap[im.kind] || im.kind, filename: im.filename });
    });
    const cpw = g.cost_per_wear != null ? `€${g.cost_per_wear}` : "—";
    const assoc = st.savedOutfits.filter((o) => (o.garment_ids || []).includes(g.id));
    window.AppHubSheet.open({
      title: g.name,
      subtitle: `${CAT_LABELS[g.category] || g.category} · ${g.primary_color || "Colore N/D"}`,
      contentHtml: `
        <div style="display:grid;gap:10px;">
          <div class="ar-gallery">
            ${gallery.length ? gallery.map((im) => `
              <div class="ar-gallery-slide">
                <img src="${mediaUrl(im.filename)}" alt="${esc(im.kind)}" />
                <span class="ar-g-badge">${esc(im.kind)}</span>
              </div>`).join("") : `<div class="ar-gallery-slide" style="min-width:100%;"><span style="font-size:40px;opacity:0.35;">👕</span></div>`}
            <label class="ar-gallery-slide" style="min-width:110px;cursor:pointer;flex-direction:column;gap:4px;font-size:12px;">
              <strong style="font-size:20px;">+</strong><span>Foto</span>
              <input type="file" id="arAddExtraImg" accept="image/*" style="display:none;" />
            </label>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="ar-btn primary" id="arDetAvatar" style="flex:1;">Prova su Avatar</button>
            <button type="button" class="ar-btn" id="arDetOutfit" style="flex:1;">Crea outfit</button>
            <button type="button" class="ar-btn" id="arDetWear">Segna indossato</button>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <select id="arDetClean" class="ar-inp">
              ${["pulito", "indossato", "lavatrice"].map((cs) => `<option value="${cs}" ${g.clean_status === cs ? "selected" : ""}>${cs}</option>`).join("")}
            </select>
            <input id="arDetCol" class="ar-inp" value="${esc(g.primary_color || "")}" placeholder="Colore" />
          </div>
          <details class="ar-details">
            <summary>Dettagli &amp; acquisto (CPW: ${cpw})</summary>
            <div class="ar-subcard ar-num" style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;text-align:center;font-size:12px;margin-top:6px;">
              <div><div class="muted">Prezzo</div><strong>${g.price_eur ? `€${g.price_eur}` : "—"}</strong></div>
              <div><div class="muted">Indossato</div><strong>${g.times_worn || 0}×</strong></div>
              <div><div class="muted">CPW</div><strong>${cpw}</strong></div>
            </div>
          </details>
          <details class="ar-details">
            <summary>Utilizzo &amp; Outfit associati (${assoc.length})</summary>
            <div style="display:grid;gap:6px;padding-top:6px;font-size:12px;">
              ${assoc.map((o) => `<div class="ar-subcard">${esc(o.name)} · ${esc(o.occasion)}</div>`).join("") || `<div class="muted">Nessun outfit collegato ancora.</div>`}
            </div>
          </details>
          <div style="display:flex;gap:8px;">
            <button type="button" class="ar-btn" id="arShSave" style="flex:1;">Salva modifiche</button>
            <button type="button" class="ar-btn ghost" id="arShFav">${g.favorite ? "★" : "☆"}</button>
            <button type="button" class="ar-btn danger" id="arShDel">Elimina</button>
          </div>
        </div>`,
      onMount: (el) => {
        const ex = el.querySelector("#arAddExtraImg");
        if (ex) ex.onchange = async () => {
          if (!ex.files || !ex.files[0]) return;
          const b64 = await resizeImageToJpeg(ex.files[0]);
          await api(`/items/${g.id}/images`, { method: "POST", body: JSON.stringify({ image_base64: b64, kind: "original" }) });
          toast("Foto aggiunta");
          window.AppHubSheet.close();
          openGarmentSheet(g);
        };
        el.querySelector("#arDetAvatar").onclick = () => {
          st.avatarWorn[g.category] = g;
          window.AppHubSheet.close();
          setTab("avatar", false);
        };
        el.querySelector("#arDetOutfit").onclick = () => {
          st.editorSlots[g.category] = g.id;
          st.outfitSub = "editor";
          window.AppHubSheet.close();
          setTab("outfit", false);
        };
        el.querySelector("#arDetWear").onclick = async () => {
          await api("/outfit/mark-worn", { method: "POST", body: JSON.stringify({ garment_ids: [g.id], occasion: "quotidiano" }) });
          toast("Segnato indossato");
          window.AppHubSheet.close();
          await loadItems();
        };
        el.querySelector("#arShSave").onclick = async () => {
          await api(`/items/${g.id}`, { method: "PATCH", body: JSON.stringify({ clean_status: el.querySelector("#arDetClean").value, primary_color: el.querySelector("#arDetCol").value.trim() }) });
          toast("Capo aggiornato");
          window.AppHubSheet.close();
          await loadItems();
        };
        el.querySelector("#arShFav").onclick = async () => {
          await api(`/items/${g.id}`, { method: "PATCH", body: JSON.stringify({ favorite: !g.favorite }) });
          window.AppHubSheet.close();
          await loadItems();
        };
        el.querySelector("#arShDel").onclick = async () => {
          await api(`/items/${g.id}`, { method: "DELETE" });
          toast("Capo eliminato");
          window.AppHubSheet.close();
          await loadItems();
        };
      },
    });
  }

  function renderOggi() {
    if (st.items.length < 2 && (!st.lookData || !(st.lookData.recommended && (st.lookData.recommended.items || []).length))) {
      return `
        <div class="ar-card" style="text-align:center;padding:28px 18px;display:grid;gap:10px;">
          <div style="font-size:28px;">✨</div>
          <strong style="font-size:15px;">Inizia a costruire il tuo look di oggi</strong>
          <div class="muted" style="font-size:12.5px;">Aggiungi almeno 2–3 capi al guardaroba per ricevere proposte giornaliere basate su meteo e occasione.</div>
          <div><button type="button" class="ar-btn primary" id="arOggiAddFirst">+ Aggiungi capo</button></div>
        </div>`;
    }
    const d = st.lookData;
    const w = (d && d.weather) || { temp_c: 18, condition: "Stabile", city: "" };
    const all = d ? [d.recommended, ...(d.alternatives || [])].filter(Boolean) : [];
    const hero = all[st.lookHeroIdx] || all[0] || null;
    const alts = all.map((p, idx) => ({ p, idx })).filter((x) => x.idx !== st.lookHeroIdx);
    return `
      <div class="ar-pills">
        <button type="button" class="ar-pill ${st.lookDay === "today" ? "active" : ""}" data-lday="today">Oggi</button>
        <button type="button" class="ar-pill ${st.lookDay === "tomorrow" ? "active" : ""}" data-lday="tomorrow">Domani</button>
      </div>
      <div class="ar-card ar-num" id="arLookCtxStrip" style="display:flex;justify-content:space-between;align-items:center;gap:8px;cursor:pointer;">
        <div style="min-width:0;">
          <strong>${Math.round(w.temp_c || 18)}°C · ${esc(w.condition)}</strong>
          <div class="muted" style="font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(st.lookOcc)}${st.lookNote ? ` · ${esc(st.lookNote)}` : ""}</div>
        </div>
        <span class="ar-pill">Modifica</span>
      </div>
      ${hero ? `
        <div class="ar-card" style="display:grid;gap:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="font-size:14.5px;">${st.lookDay === "tomorrow" ? "Proposta per domani" : "Look consigliato"}</strong>
            <button type="button" class="ar-pill active ar-num" id="arLookScoreBtn">${hero.score ? hero.score.total_score : "—"}/100</button>
          </div>
          <div class="ar-hero-grid">
            ${(hero.items || []).slice(0, 4).map((g) => {
              const dot = resolveColor(g.primary_color);
              return `
              <div class="ar-hero-item">
                ${g.image_filename
                  ? `<img class="ar-hero-photo" src="${mediaUrl(g.image_filename)}" alt="${esc(g.name)}" />`
                  : `<div class="ar-hero-ph" style="background:linear-gradient(155deg, ${dot || "#334155"}33, rgba(33,36,48,0.92));">
                      ${catSvgIcon(g.category, dot)}
                      ${dot ? `<span class="ar-hero-ph-swatch" style="background:${dot};"></span>` : ""}
                    </div>`}
                <div class="ar-hero-meta">
                  ${dot && g.image_filename ? `<span class="ar-g-dot" style="background:${dot};"></span>` : ""}
                  <div class="ar-hero-meta-txt">
                    <div class="ar-hero-meta-name">${esc(g.name)}</div>
                    <div class="ar-hero-meta-cat">${esc(CAT_LABELS[g.category] || g.category)}</div>
                  </div>
                </div>
              </div>`;
            }).join("")}
          </div>
          ${st.lookBreakdownOpen ? renderScoreBreakdown(hero.score) : ""}
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="ar-btn primary" id="arLookWear" style="flex:1;">Indossa</button>
            <button type="button" class="ar-btn" id="arLookAvatar" style="flex:1;">Prova su Avatar</button>
            <button type="button" class="ar-btn ghost" id="arLookSwap">Cambia un capo</button>
          </div>
        </div>
        ${alts.length ? `
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;padding:0 2px;">
              <span class="muted" style="font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;">Alternative</span>
              <button type="button" class="ar-btn ghost" id="arLookRegen" style="padding:5px 10px;font-size:11.5px;">↻ Rigenera proposte</button>
            </div>
            <div class="ar-alt-row">
              ${alts.map(({ p, idx }) => `
                <div class="ar-alt-card" data-alt-idx="${idx}">
                  <div style="display:flex;justify-content:space-between;align-items:center;font-size:12.5px;">
                    <strong>Alternativa ${idx === 0 ? "1" : idx}</strong>
                    <span class="ar-num muted">${p.score ? p.score.total_score : "—"}</span>
                  </div>
                  <div class="muted" style="font-size:11.5px;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${(p.items || []).map((x) => x.name).join(" · ")}</div>
                </div>`).join("")}
            </div>
          </div>` : ""}` : `<div class="ar-card muted" style="text-align:center;">Calcolo look di oggi…</div>`}
    `;
  }

  function renderGuardaroba() {
    const showRecent = st.items.length > 0 && !st.filtCat && !st.filtQ && !st.filtClean && !st.filtSeason;
    const recent = showRecent ? st.items.slice(0, 6) : [];
    return `
      <div class="ar-card" style="display:grid;gap:9px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <strong class="ar-num" style="font-size:13.5px;">${st.items.length} capi</strong>
          <div style="display:flex;gap:6px;">
            <button type="button" class="ar-btn ghost" id="arToggleView" style="padding:6px 10px;font-size:11.5px;">${st.viewMode === "grid" ? "Lista" : "Griglia"}</button>
            <button type="button" class="ar-btn ghost" id="arOpenFilters" style="padding:6px 10px;font-size:11.5px;">Filtri</button>
          </div>
        </div>
        <input id="arSearch" class="ar-inp" type="text" placeholder="Cerca capo, colore…" value="${esc(st.filtQ)}" />
        <div class="ar-pills">
          ${CAT_PILLS.map((c) => `<button type="button" class="ar-pill ${st.filtCat === c.id ? "active" : ""}" data-cat="${c.id}">${c.label}</button>`).join("")}
        </div>
      </div>
      ${showRecent ? `
        <div class="ar-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--text-muted);">Recenti</span>
            <button type="button" class="ar-btn ghost" id="arOpenColl" style="padding:4px 10px;font-size:11px;">Collezioni ›</button>
          </div>
          <div class="ar-carousel">${recent.map(renderGarmentCard).join("")}</div>
        </div>` : ""}
      ${st.viewMode === "grid"
        ? `<div class="ar-grid">${st.items.map(renderGarmentCard).join("") || `<div class="ar-card muted" style="grid-column:1/-1;text-align:center;">Nessun capo trovato. Usa <strong>+ Aggiungi</strong>.</div>`}</div>`
        : `<div class="ar-list">${st.items.map(renderGarmentRow).join("") || `<div class="ar-card muted" style="text-align:center;">Nessun capo trovato.</div>`}</div>`}
      <button type="button" id="arFabAdd" class="ar-fab">+ Aggiungi</button>
    `;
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
          <div style="display:flex;gap:6px;align-items:center;">
            <button type="button" class="ar-btn ghost" id="arGenFiltToggle" style="font-size:11.5px;">Filtri ▾</button>
            <button type="button" class="ar-btn primary" id="arGenBtn" style="flex:1;">Genera 3 proposte</button>
          </div>
          ${st.outfitFiltOpen ? `
            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;">
              <select id="arOutOcc" class="ar-inp" style="min-height:36px;font-size:12px;">${OCC_LIST.map((o) => `<option value="${o}" ${st.outfitOcc === o ? "selected" : ""}>${o}</option>`).join("")}</select>
              <select id="arOutSea" class="ar-inp" style="min-height:36px;font-size:12px;">${SEA_LIST.map((s) => `<option value="${s}" ${st.outfitSeason === s ? "selected" : ""}>${s}</option>`).join("")}</select>
              <select id="arOutSty" class="ar-inp" style="min-height:36px;font-size:12px;">${STYLE_LIST.map((s) => `<option value="${s}" ${st.outfitStyle === s ? "selected" : ""}>${s}</option>`).join("")}</select>
            </div>` : ""}
        </div>
        ${cur ? `
          <div class="ar-card" style="display:grid;gap:9px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong>Proposta ${st.outfitPropIdx + 1}/${st.outfitProposals.length}</strong>
              <button type="button" class="ar-pill active ar-num" id="arToggleBd">${cur.score ? cur.score.total_score : "—"}/100</button>
            </div>
            <div class="ar-grid">${(cur.items || []).map(renderGarmentCard).join("")}</div>
            ${st.showBreakdown ? renderScoreBreakdown(cur.score) : ""}
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="ar-btn" id="arNextProp">Cambia 1 capo</button>
              <button type="button" class="ar-btn primary" id="arSaveProp">Salva</button>
              <button type="button" class="ar-btn" id="arPropAvatar">Prova su Avatar</button>
              <button type="button" class="ar-btn ghost" id="arPropToEd">Modifica nell'Editor</button>
            </div>
          </div>` : `<div class="ar-card muted" style="text-align:center;">Premi <strong>Genera 3 proposte</strong> per creare combinazioni.</div>`}
      `;
    } else if (st.outfitSub === "editor") {
      const slotNames = [["outer", "Esterno"], ["base", "Top"], ["mid", "Abito"], ["bottom", "Bottom"], ["shoes", "Scarpe"], ["accessory", "Accessori"]];
      body = `
        <div class="ar-card" style="display:grid;gap:10px;">
          <div class="ar-grid">
            ${slotNames.map(([k, lbl]) => `
              <div class="ar-subcard">
                <div class="muted" style="font-size:11px;margin-bottom:4px;">${lbl}</div>
                <select class="ar-inp" data-ed-slot="${k}" style="min-height:36px;padding:4px 8px;font-size:12px;">
                  <option value="">— Vuoto —</option>
                  ${st.items.filter((i) => i.category === k).map((i) => `<option value="${i.id}" ${Number(st.editorSlots[k]) === Number(i.id) ? "selected" : ""}>${esc(i.name)}</option>`).join("")}
                </select>
              </div>`).join("")}
          </div>
          <div class="ar-hairline" style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong class="ar-num">Score live: ${st.editorScore ? st.editorScore.total_score : "—"}/100</strong>
            <div style="display:flex;gap:6px;">
              <button type="button" class="ar-btn primary" id="arSaveEdBtn">Salva outfit</button>
              <button type="button" class="ar-btn" id="arDupEdBtn">Duplica</button>
              <button type="button" class="ar-btn ghost" id="arEdAvatarBtn">Avatar</button>
            </div>
          </div>
          ${st.editorScore ? renderScoreBreakdown(st.editorScore) : ""}
        </div>`;
    } else if (st.outfitSub === "ispirazioni") {
      const badgeCls = (s) => s === "corrispondente" ? "ar-status-ok" : (s === "simile" ? "ar-status-sim" : (s === "alternativa" ? "ar-status-alt" : "ar-status-no"));
      body = `
        <div class="ar-card" style="display:grid;gap:9px;">
          <strong style="font-size:13.5px;">Da foto ispirazione</strong>
          <input type="file" id="arInspFile" accept="image/*" class="ar-inp" />
          <button type="button" class="ar-btn primary" id="arInspMatchBtn">${st.inspBusy ? "Analisi…" : "Analizza & Abbina"}</button>
          ${st.inspRes ? `
            <div class="ar-grid" style="margin-top:4px;">
              <div class="ar-subcard" style="aspect-ratio:3/4;display:flex;align-items:center;justify-content:center;overflow:hidden;padding:0;">
                ${st.inspPhotoB64 ? `<img src="${st.inspPhotoB64}" style="width:100%;height:100%;object-fit:cover;" />` : `<span class="muted" style="font-size:12px;">Foto originale</span>`}
              </div>
              <div class="ar-subcard ar-num" style="display:grid;align-content:center;gap:6px;text-align:center;">
                <span class="muted" style="font-size:11px;">Match medio</span>
                <strong style="font-size:26px;">${st.inspRes.overall_match_pct}%</strong>
                <button type="button" class="ar-btn primary" id="arSaveInspBtn" style="font-size:11.5px;">Salva outfit</button>
              </div>
            </div>
            <div style="display:grid;gap:6px;">
              ${(st.inspRes.matches || []).map((m) => `
                <div class="ar-subcard" style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;">
                  <div><strong>${esc(m.element.subtype || m.element.category)}</strong> <span class="muted">${esc(m.element.color || "")}</span></div>
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span class="ar-status-pill ${badgeCls(m.status)}">${esc(m.status || "—")}</span>
                    ${m.matched_garment ? `<span class="ar-num">${m.match_pct}%</span>` : `<button type="button" class="ar-btn ghost" data-go-gap="1" style="padding:2px 8px;font-size:10.5px;">Gap →</button>`}
                  </div>
                </div>`).join("")}
            </div>` : ""}
        </div>`;
    } else {
      const filt = st.savedOutfits.filter((o) => {
        if (st.savedFilter === "fav") return !!o.favorite;
        if (st.savedFilter === "manual") return o.source === "manual";
        if (st.savedFilter === "auto") return o.source === "auto";
        if (st.savedFilter === "inspiration") return o.source === "inspiration";
        if (st.savedFilter === "worn") return (o.times_worn || 0) > 0;
        return true;
      });
      body = `
        <div class="ar-pills">
          ${[["all", "Tutti"], ["fav", "★ Preferiti"], ["manual", "Manuali"], ["auto", "Generati"], ["inspiration", "Da ispirazioni"], ["worn", "Già indossati"]].map(([k, l]) => `<button type="button" class="ar-pill ${st.savedFilter === k ? "active" : ""}" data-sf="${k}">${l}</button>`).join("")}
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
        ${st.compareIds.length === 2 ? `
          <div class="ar-card" style="display:grid;gap:8px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13px;">Confronto affiancato</strong>
              <button type="button" class="ar-pill ${st.compareOnAvatar ? "active" : ""}" id="arCmpAvToggle">Mostra su Avatar</button>
            </div>
            <div class="ar-grid">
              ${st.compareIds.map((cid) => {
                const o = st.savedOutfits.find((x) => x.id === cid);
                return `<div class="ar-subcard"><strong>${esc(o ? o.name : "")}</strong><div class="muted ar-num" style="font-size:11.5px;margin-top:4px;">${o ? `${(o.garment_ids || []).length} capi · ${esc(o.occasion)}` : ""}</div></div>`;
              }).join("")}
            </div>
          </div>` : ""}
      `;
    }
    return `<div class="ar-pills">${subs.map((s) => `<button type="button" class="ar-pill ${st.outfitSub === s.id ? "active" : ""}" data-osub="${s.id}">${s.label}</button>`).join("")}</div>${body}`;
  }

  function renderAvatar() {
    const active = st.avatarProfiles[0] || null;
    const isPhoto = active && active.mode === "photo" && active.photo_path;
    const topCol = st.avatarWorn.base ? resolveColor(st.avatarWorn.base.primary_color) : "#475569";
    const botCol = st.avatarWorn.bottom ? resolveColor(st.avatarWorn.bottom.primary_color) : "#1E293B";
    const outCol = st.avatarWorn.outer ? resolveColor(st.avatarWorn.outer.primary_color) : "";
    const shoeCol = st.avatarWorn.shoes ? resolveColor(st.avatarWorn.shoes.primary_color) : "#0F172A";
    const accCol = st.avatarWorn.accessory ? resolveColor(st.avatarWorn.accessory.primary_color) : "";
    const skin = st.avatarDraft.skin;
    const hair = st.avatarDraft.hairColor;
    const layers = [["outer", "Esterno"], ["base", "Top"], ["bottom", "Bottom"], ["shoes", "Scarpe"], ["accessory", "Accessori"], ["all", "Outfit"]];
    return `
      <div class="ar-avatar-stage">
        <span class="ar-g-badge" style="top:12px;left:12px;">${isPhoto ? "Try-On AI (opzionale)" : "Anteprima outfit"}</span>
        ${isPhoto
          ? `<img src="${mediaUrl(active.photo_path)}" class="ar-av-photo" alt="Avatar" />`
          : `<svg viewBox="0 0 180 320" width="168" height="296" aria-label="Avatar stilizzato">
              <ellipse cx="90" cy="304" rx="42" ry="7" fill="rgba(0,0,0,0.28)"/>
              <!-- Testa & Collo -->
              <rect x="81" y="54" width="18" height="18" rx="6" fill="${skin}"/>
              <ellipse cx="90" cy="36" rx="20" ry="23" fill="${skin}"/>
              <path d="M70 34 C70 12, 110 12, 110 34 C106 23, 98 20, 90 20 C82 20, 74 23, 70 34 Z" fill="${hair}"/>
              <!-- Braccia -->
              <path d="M56 76 C44 82, 38 112, 36 154 C35 162, 46 164, 48 155 L56 106 Z" fill="${outCol || topCol}"/>
              <path d="M124 76 C136 82, 142 112, 144 154 C145 162, 134 164, 132 155 L124 106 Z" fill="${outCol || topCol}"/>
              <ellipse cx="41" cy="160" rx="6" ry="9" fill="${skin}"/>
              <ellipse cx="139" cy="160" rx="6" ry="9" fill="${skin}"/>
              <!-- Busto / Top -->
              <path d="M56 72 C66 64, 114 64, 124 72 L119 156 C108 162, 72 162, 61 156 Z" fill="${topCol}" stroke="rgba(255,255,255,0.12)" stroke-width="1"/>
              ${outCol ? `<path d="M54 70 L78 70 L76 160 L54 156 Z M126 70 L102 70 L104 160 L126 156 Z" fill="${outCol}" stroke="rgba(255,255,255,0.18)" stroke-width="1"/>` : ""}
              ${accCol ? `<rect x="61" y="150" width="58" height="7" rx="3" fill="${accCol}" stroke="rgba(255,255,255,0.25)" stroke-width="1"/>` : ""}
              <!-- Pantaloni / Bottom -->
              <path d="M62 156 L118 156 L114 278 C113 283, 98 283, 96 278 L90 198 L84 278 C82 283, 67 283, 66 278 Z" fill="${botCol}" stroke="rgba(255,255,255,0.1)" stroke-width="1"/>
              <!-- Scarpe -->
              <path d="M64 278 L86 278 L86 293 C86 298, 56 299, 54 292 C53 286, 60 282, 64 278 Z" fill="${shoeCol}" stroke="rgba(255,255,255,0.18)" stroke-width="1"/>
              <path d="M94 278 L116 278 C120 282, 127 286, 126 292 C124 299, 94 298, 94 293 Z" fill="${shoeCol}" stroke="rgba(255,255,255,0.18)" stroke-width="1"/>
            </svg>`}
        <div class="muted ar-num" style="font-size:11.5px;margin-top:4px;">${esc((active && active.name) || "Profilo SVG")} · ${(active && active.height_cm) || 175} cm</div>
      </div>
      <div class="ar-layer-pills">
        ${layers.map(([k, l]) => `<button type="button" class="ar-pill ${st.avatarLayer === k ? "active" : ""}" data-alayer="${k}">${l}</button>`).join("")}
      </div>
      <div style="display:flex;gap:8px;">
        <button type="button" class="ar-btn primary" id="arAvSaveLook" style="flex:1;">Salva look</button>
        <button type="button" class="ar-btn" id="arAvCompare">Confronta</button>
      </div>
      <div class="ar-card" style="display:grid;gap:8px;">
        <strong style="font-size:13px;">Profilo &amp; privacy locale</strong>
        <div class="muted" style="font-size:11.5px;">La foto resta salvata solo sul dispositivo/PC locale. Puoi eliminarla insieme ai derivati in qualsiasi momento.</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="arAvName" class="ar-inp" value="${esc((active && active.name) || "Principale")}" placeholder="Nome" />
          <input id="arAvH" type="number" class="ar-inp" value="${(active && active.height_cm) || 175}" placeholder="Altezza cm" />
        </div>
        <input type="file" id="arAvPhotoInp" accept="image/*" class="ar-inp" />
        <div style="display:flex;gap:8px;">
          <button type="button" class="ar-btn primary" id="arAvSave" style="flex:1;">Salva profilo</button>
          ${active ? `<button type="button" class="ar-btn danger" id="arAvDelPhoto">Elimina foto</button>` : ""}
        </div>
      </div>
    `;
  }

  function renderStudio() {
    if (st.studioSection === "overview") {
      return `
        <div class="ar-card" style="display:flex;justify-content:space-between;align-items:center;">
          <strong>Studio Armadio</strong>
          <button type="button" class="ar-btn ghost" id="arBackOggi">← Oggi</button>
        </div>
        <div class="ar-card">
          <div class="muted" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin-bottom:4px;">1 · Organizza</div>
          <div class="ar-studio-row" data-ssec="wardrobe"><span>Gestione guardaroba</span><span class="muted">›</span></div>
        </div>
        <div class="ar-card">
          <div class="muted" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin-bottom:4px;">2 · Pianifica</div>
          <div class="ar-studio-row" data-ssec="calendar"><span>Calendario &amp; Eventi</span><span class="muted">›</span></div>
          <div class="ar-studio-row" data-ssec="trips"><span>Viaggi &amp; Valigia</span><span class="muted">›</span></div>
        </div>
        <div class="ar-card">
          <div class="muted" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin-bottom:4px;">3 · Stile &amp; Acquisti</div>
          <div class="ar-studio-row" data-ssec="style"><span>Stile personale</span><span class="muted">›</span></div>
          <div class="ar-studio-row" data-ssec="gap"><span>Acquisti &amp; Gap Analysis</span><span class="muted">›</span></div>
          <div class="ar-studio-row" data-ssec="stats"><span>Statistiche (CPW)</span><span class="muted">›</span></div>
        </div>
        <div class="ar-card">
          <div class="muted" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin-bottom:4px;">4 · Sistema</div>
          <div class="ar-studio-row" data-ssec="system"><span>Intelligenza &amp; Privacy</span><span class="muted">›</span></div>
        </div>`;
    }
    let body = "";
    if (st.studioSection === "wardrobe") {
      const an = st.analytics || {};
      body = `<div class="ar-card ar-num" style="display:grid;gap:6px;">
        <strong>Gestione guardaroba</strong>
        <div class="muted" style="font-size:12px;">${an.total_garments || st.items.length} capi attivi · ${an.clean_count || 0} puliti · ${an.laundry_count || 0} in lavatrice</div>
        <button type="button" class="ar-btn primary" id="arGoWardrobe">Apri Guardaroba</button>
      </div>`;
    } else if (st.studioSection === "calendar") {
      body = `<div class="ar-card" style="display:grid;gap:8px;">
        <strong>Calendario &amp; Eventi</strong>
        <div style="display:flex;gap:8px;"><input id="arEvTitle" class="ar-inp" placeholder="Es. Cena venerdì" /><button type="button" class="ar-btn primary" id="arEvAdd">Aggiungi</button></div>
        ${st.events.map((e) => `<div class="ar-subcard ar-num" style="font-size:12px;"><strong>${esc(e.event_date)}</strong> · ${esc(e.title)}</div>`).join("") || `<div class="muted">Nessun evento pianificato.</div>`}
      </div>`;
    } else if (st.studioSection === "trips") {
      body = `<div class="ar-card" style="display:grid;gap:8px;">
        <strong>Viaggi &amp; Valigia</strong>
        <div style="display:flex;gap:8px;"><input id="arTrName" class="ar-inp" placeholder="Es. Weekend Milano" /><button type="button" class="ar-btn primary" id="arTrAdd">Crea</button></div>
        ${st.trips.map((t) => `<div class="ar-subcard" style="font-size:12px;"><strong>${esc(t.name)}</strong> · ${esc(t.destination || "")}</div>`).join("") || `<div class="muted">Nessun viaggio pianificato.</div>`}
      </div>`;
    } else if (st.studioSection === "style") {
      body = `<div class="ar-card" style="display:grid;gap:8px;">
        <strong>Stile personale</strong>
        <input id="arSpCap" class="ar-inp" placeholder="Nome capsule wardrobe" value="${esc(st.styleProfile.capsule_name || "")}" />
        <textarea id="arSpNotes" class="ar-inp" placeholder="Palette e stili preferiti…">${esc(st.styleProfile.notes || "")}</textarea>
        <button type="button" class="ar-btn primary" id="arSaveSp">Salva stile</button>
      </div>`;
    } else if (st.studioSection === "gap") {
      const gaps = (st.gapData && st.gapData.gaps) || [];
      body = `<div class="ar-card" style="display:grid;gap:6px;">
        <strong>Acquisti &amp; Gap Analysis</strong>
        ${gaps.map((g) => `<div class="ar-subcard ar-num" style="display:flex;justify-content:space-between;font-size:12px;"><span>${esc(CAT_LABELS[g.category] || g.category)}${g.note ? ` · ${esc(g.note)}` : ""}</span><strong>${g.have}/${g.target}</strong></div>`).join("") || `<div class="muted">Guardaroba bilanciato!</div>`}
      </div>`;
    } else if (st.studioSection === "stats") {
      const cpw = (st.gapData && st.gapData.cpw_best) || [];
      body = `<div class="ar-card" style="display:grid;gap:6px;">
        <strong>Statistiche (CPW)</strong>
        ${cpw.map((x) => `<div class="ar-subcard ar-num" style="display:flex;justify-content:space-between;font-size:12px;"><span>${esc(x.name)} (${x.times_worn}×)</span><strong>€${x.cost_per_wear}</strong></div>`).join("") || `<div class="muted">Aggiungi prezzi ai capi per calcolare il CPW.</div>`}
      </div>`;
    } else {
      const w = st.weights || {};
      body = `<div class="ar-card" style="display:grid;gap:9px;">
        <strong>Intelligenza &amp; Privacy</strong>
        <div class="ar-pills">
          ${[["algo", "Algo locale"], ["phone_llm", "LLM smartphone"], ["pc_llm", "LLM PC"]].map(([k, l]) => `<button type="button" class="ar-pill ${st.aiTier === k ? "active" : ""}" data-aitier="${k}">${l}</button>`).join("")}
        </div>
        <div class="muted" style="font-size:11.5px;">Tutte le foto e le analisi restano elaborate in locale.</div>
        <div class="ar-hairline" style="display:grid;gap:6px;">
          <strong style="font-size:12.5px;">Pesi scoring (25/25/20/15/15)</strong>
          ${Object.entries({ color: "Colore", style: "Stile", occasion: "Occasione", season: "Stagione", preference: "Preferenza" }).map(([k, lbl]) => `
            <label style="display:flex;justify-content:space-between;align-items:center;font-size:12.5px;" class="ar-num">
              <span>${lbl}</span>
              <input type="number" step="5" min="0" max="100" data-wt="${k}" value="${Math.round((w[k] || 0) * 100)}" class="ar-inp" style="width:82px;min-height:36px;" />
            </label>`).join("")}
          <button type="button" class="ar-btn primary" id="arSaveWeights">Salva pesi</button>
        </div>
      </div>`;
    }
    return `
      <div class="ar-card" style="display:flex;justify-content:space-between;align-items:center;">
        <button type="button" class="ar-btn ghost" id="arStudioBack">← Studio</button>
        <button type="button" class="ar-btn ghost" id="arBackOggi">Oggi</button>
      </div>
      ${body}`;
  }

  function render() {
    let html = "";
    if (st.tab === "oggi") html = renderOggi();
    else if (st.tab === "guardaroba") html = renderGuardaroba();
    else if (st.tab === "outfit") html = renderOutfit();
    else if (st.tab === "avatar") html = renderAvatar();
    else html = renderStudio();
    container.innerHTML = `<div class="ar-wrap">${html}</div>`;
    bindEvents();
  }

  function bindEvents() {
    // Oggi
    const af = container.querySelector("#arOggiAddFirst");
    if (af) af.onclick = openAddSheet;
    container.querySelectorAll("[data-lday]").forEach((b) => { b.onclick = () => { st.lookDay = b.dataset.lday; loadLookToday(); }; });
    const ctxStrip = container.querySelector("#arLookCtxStrip");
    if (ctxStrip) ctxStrip.onclick = openLookContextSheet;
    const lsb = container.querySelector("#arLookScoreBtn");
    if (lsb) lsb.onclick = () => { st.lookBreakdownOpen = !st.lookBreakdownOpen; render(); };
    const lw = container.querySelector("#arLookWear");
    if (lw) lw.onclick = async () => {
      const all = st.lookData ? [st.lookData.recommended, ...(st.lookData.alternatives || [])].filter(Boolean) : [];
      const rec = all[st.lookHeroIdx];
      if (!rec) return;
      await api("/outfit/mark-worn", { method: "POST", body: JSON.stringify({ garment_ids: (rec.items || []).map((x) => x.id), occasion: st.lookOcc, weather: st.lookData.weather }) });
      toast("Look segnato indossato!");
      await loadItems();
    };
    const la = container.querySelector("#arLookAvatar");
    if (la) la.onclick = () => {
      const all = st.lookData ? [st.lookData.recommended, ...(st.lookData.alternatives || [])].filter(Boolean) : [];
      const rec = all[st.lookHeroIdx];
      if (rec && rec.items) rec.items.forEach((g) => { st.avatarWorn[g.category] = g; });
      setTab("avatar", false);
    };
    const lsw = container.querySelector("#arLookSwap");
    if (lsw) lsw.onclick = () => {
      const all = st.lookData ? [st.lookData.recommended, ...(st.lookData.alternatives || [])].filter(Boolean) : [];
      if (all.length > 1) { st.lookHeroIdx = (st.lookHeroIdx + 1) % all.length; render(); }
      else loadLookToday();
    };
    const lr = container.querySelector("#arLookRegen");
    if (lr) lr.onclick = () => loadLookToday();
    container.querySelectorAll("[data-alt-idx]").forEach((el) => {
      el.onclick = () => { st.lookHeroIdx = Number(el.dataset.altIdx); render(); };
    });

    // Guardaroba
    const fab = container.querySelector("#arFabAdd");
    if (fab) fab.onclick = openAddSheet;
    const tv = container.querySelector("#arToggleView");
    if (tv) tv.onclick = () => { st.viewMode = st.viewMode === "grid" ? "list" : "grid"; render(); };
    const of = container.querySelector("#arOpenFilters");
    if (of) of.onclick = openFiltersSheet;
    const oc = container.querySelector("#arOpenColl");
    if (oc) oc.onclick = () => { st.studioSection = "wardrobe"; setTab("studio", false); };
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
    const gft = container.querySelector("#arGenFiltToggle");
    if (gft) gft.onclick = () => { st.outfitFiltOpen = !st.outfitFiltOpen; render(); };
    const gb = container.querySelector("#arGenBtn");
    if (gb) gb.onclick = async () => {
      const pi = container.querySelector("#arOutPrompt");
      if (pi) st.outfitPrompt = pi.value.trim();
      const ocS = container.querySelector("#arOutOcc");
      if (ocS) st.outfitOcc = ocS.value;
      const seS = container.querySelector("#arOutSea");
      if (seS) st.outfitSeason = seS.value;
      const stS = container.querySelector("#arOutSty");
      if (stS) st.outfitStyle = stS.value;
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
      toast("Outfit salvato");
      await loadOutfits();
    };
    const pa = container.querySelector("#arPropAvatar");
    if (pa) pa.onclick = () => {
      const cur = st.outfitProposals[st.outfitPropIdx];
      if (cur && cur.items) cur.items.forEach((g) => { st.avatarWorn[g.category] = g; });
      setTab("avatar", false);
    };
    const pe = container.querySelector("#arPropToEd");
    if (pe) pe.onclick = () => {
      const cur = st.outfitProposals[st.outfitPropIdx];
      if (cur && cur.items) cur.items.forEach((g) => { st.editorSlots[g.category] = g.id; });
      st.outfitSub = "editor";
      render();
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
      toast("Outfit salvato");
      await loadOutfits();
    };
    const de = container.querySelector("#arDupEdBtn");
    if (de) de.onclick = async () => {
      const gids = Object.values(st.editorSlots).filter(Boolean);
      if (!gids.length) return;
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: "Copia outfit", occasion: st.outfitOcc, garment_ids: gids, source: "manual" }) });
      toast("Outfit duplicato");
      await loadOutfits();
    };
    const eav = container.querySelector("#arEdAvatarBtn");
    if (eav) eav.onclick = () => {
      Object.entries(st.editorSlots).forEach(([k, id]) => {
        const g = st.items.find((x) => Number(x.id) === Number(id));
        if (g) st.avatarWorn[k] = g;
      });
      setTab("avatar", false);
    };
    const ib = container.querySelector("#arInspMatchBtn");
    if (ib) ib.onclick = async () => {
      st.inspBusy = true; render();
      const fi = container.querySelector("#arInspFile");
      if (fi && fi.files && fi.files[0]) st.inspPhotoB64 = await resizeImageToJpeg(fi.files[0]);
      st.inspRes = await api("/inspirations/match", { method: "POST", body: JSON.stringify({ image_base64: st.inspPhotoB64 }) }).catch(() => null);
      st.inspBusy = false; render();
    };
    const si = container.querySelector("#arSaveInspBtn");
    if (si) si.onclick = async () => {
      const gids = ((st.inspRes && st.inspRes.matches) || []).map((m) => m.matched_garment && m.matched_garment.id).filter(Boolean);
      if (!gids.length) return;
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: "Da ispirazione", occasion: "quotidiano", garment_ids: gids, source: "inspiration" }) });
      toast("Outfit salvato da ispirazione");
      await loadOutfits();
    };
    container.querySelectorAll("[data-go-gap]").forEach((b) => { b.onclick = () => { st.studioSection = "gap"; setTab("studio", false); }; });
    container.querySelectorAll("[data-sf]").forEach((b) => { b.onclick = () => { st.savedFilter = b.dataset.sf; render(); }; });
    container.querySelectorAll("[data-cmp]").forEach((b) => {
      b.onclick = () => {
        const id = Number(b.dataset.cmp);
        if (st.compareIds.includes(id)) st.compareIds = st.compareIds.filter((x) => x !== id);
        else st.compareIds = [...st.compareIds.slice(-1), id];
        render();
      };
    });
    const catgl = container.querySelector("#arCmpAvToggle");
    if (catgl) catgl.onclick = () => { st.compareOnAvatar = !st.compareOnAvatar; render(); };

    // Avatar
    container.querySelectorAll("[data-alayer]").forEach((b) => { b.onclick = () => { st.avatarLayer = b.dataset.alayer; render(); }; });
    const asl = container.querySelector("#arAvSaveLook");
    if (asl) asl.onclick = async () => {
      const gids = Object.values(st.avatarWorn).filter(Boolean).map((g) => g.id);
      if (!gids.length) { toast("Indossa almeno un capo sull'Avatar."); return; }
      await api("/outfits", { method: "POST", body: JSON.stringify({ name: "Look Avatar", occasion: "quotidiano", garment_ids: gids, source: "manual" }) });
      toast("Look salvato!");
      await loadOutfits();
    };
    const acmp = container.querySelector("#arAvCompare");
    if (acmp) acmp.onclick = () => { st.outfitSub = "salvati"; setTab("outfit", false); };
    const asv = container.querySelector("#arAvSave");
    if (asv) asv.onclick = async () => {
      const fi = container.querySelector("#arAvPhotoInp");
      let b64 = "";
      if (fi && fi.files && fi.files[0]) b64 = await resizeImageToJpeg(fi.files[0]);
      await api("/avatar/profiles", {
        method: "POST",
        body: JSON.stringify({
          name: container.querySelector("#arAvName").value || "Principale",
          height_cm: Number(container.querySelector("#arAvH").value || 175),
          mode: b64 ? "photo" : "svg",
          photo_base64: b64,
        }),
      });
      toast("Profilo avatar salvato");
      await loadAvatars();
    };
    const adp = container.querySelector("#arAvDelPhoto");
    if (adp) adp.onclick = async () => {
      const active = st.avatarProfiles[0];
      if (!active) return;
      await api(`/avatar/profiles/${active.id}`, { method: "PATCH", body: JSON.stringify({ delete_photo: true, mode: "svg" }) });
      toast("Foto avatar eliminata");
      await loadAvatars();
    };

    // Studio
    const bo = container.querySelector("#arBackOggi");
    if (bo) bo.onclick = () => setTab("oggi", false);
    const sb = container.querySelector("#arStudioBack");
    if (sb) sb.onclick = () => { st.studioSection = "overview"; render(); };
    const gw = container.querySelector("#arGoWardrobe");
    if (gw) gw.onclick = () => setTab("guardaroba", false);
    container.querySelectorAll("[data-ssec]").forEach((el) => { el.onclick = () => { st.studioSection = el.dataset.ssec; render(); }; });
    container.querySelectorAll("[data-aitier]").forEach((b) => { b.onclick = () => { st.aiTier = b.dataset.aitier; render(); }; });
    const sw = container.querySelector("#arSaveWeights");
    if (sw) sw.onclick = async () => {
      const raw = {};
      container.querySelectorAll("[data-wt]").forEach((inp) => { raw[inp.dataset.wt] = Number(inp.value || 0); });
      const res = await api("/scoring-weights", { method: "PATCH", body: JSON.stringify({ weights: raw }) }).catch(() => null);
      if (res && res.weights) st.weights = res.weights;
      toast("Pesi salvati");
      render();
    };
    const ssp = container.querySelector("#arSaveSp");
    if (ssp) ssp.onclick = async () => {
      await api("/style-profile", { method: "PATCH", body: JSON.stringify({ capsule_name: container.querySelector("#arSpCap").value, notes: container.querySelector("#arSpNotes").value }) });
      toast("Stile aggiornato");
      await loadStudioData();
    };
    const tra = container.querySelector("#arTrAdd");
    if (tra) tra.onclick = async () => {
      const v = container.querySelector("#arTrName").value.trim();
      if (!v) return;
      await api("/trips", { method: "POST", body: JSON.stringify({ name: v }) });
      toast("Viaggio creato");
      await loadStudioData();
    };
    const eva = container.querySelector("#arEvAdd");
    if (eva) eva.onclick = async () => {
      const v = container.querySelector("#arEvTitle").value.trim();
      if (!v) return;
      await api("/events", { method: "POST", body: JSON.stringify({ title: v }) });
      toast("Evento aggiunto");
      await loadStudioData();
    };
  }

  render();
  loadItems();
  if (st.tab === "oggi") loadLookToday();
  else if (st.tab === "studio") loadStudioData();
  else if (st.tab === "avatar") loadAvatars();
  else if (st.tab === "outfit") loadOutfits();
}
