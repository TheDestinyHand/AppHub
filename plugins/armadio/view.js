// Sub-app a schermo intero: Armadio (Guardaroba · + Aggiungi · Outfit · Statistiche)
export function mount(container, host) {
  const TABS = [
    { id: "guardaroba", label: "Guardaroba" },
    { id: "aggiungi", label: "+ Aggiungi" },
    { id: "outfit", label: "Outfit" },
    { id: "stats", label: "Statistiche" },
  ];
  const CAT_LABELS = { base: "Base", mid: "Mid", outer: "Outer", bottom: "Bottom", shoes: "Scarpe", accessory: "Accessorio" };
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  const st = {
    tab: TABS.some((t) => t.id === host.initialTab) ? host.initialTab : "guardaroba",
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
    outfitCleanOnly: true,
    excludeKeys: [],
    analytics: null,
  };

  function setTab(tabId, fromRouter = false) {
    st.tab = TABS.some((t) => t.id === tabId) ? tabId : "guardaroba";
    if (!fromRouter && host.syncTabUrl) host.syncTabUrl(st.tab, false);
    if (host.setNav) host.setNav(TABS, st.tab, (id) => setTab(id, false));
    render();
  }
  if (host.setHeaderAction) {
    host.setHeaderAction(`<button type="button" class="btn sm primary" id="arHdrAdd">+ Aggiungi capo</button>`);
    const ha = document.getElementById("arHdrAdd");
    if (ha) ha.onclick = () => setTab("aggiungi", false);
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
          </div>`).join("") : `<div class="panel muted">Nessun capo ancora — <button type="button" class="btn sm primary" id="arEmptyAdd">+ Aggiungi capo</button></div>`}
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
          <button id="arAnalyzeBtn" type="button" class="btn sm" ${st.analyzing ? "disabled" : ""}>${st.analyzing ? "Analizzo…" : "Analizza con Vision"}</button>
          ${st.draftPhotoB64 ? `<button id="arClearPhotoBtn" type="button" class="btn sm ghost" ${st.analyzing ? "disabled" : ""}>Rimuovi foto</button>` : ""}
        </div>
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
        <h3>Suggerisci Outfit</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <select id="arOcc" style="width:auto;">
            ${["quotidiano", "lavoro", "uscita", "elegante", "sport", "casa"].map((o) => `<option value="${o}" ${st.outfitOcc === o ? "selected" : ""}>${o}</option>`).join("")}
          </select>
          <input id="arTemp" type="number" value="${st.outfitTemp}" style="width:76px;" title="Temperatura °C" />
          <label style="font-size:12px;"><input id="arORain" type="checkbox" ${st.outfitRain ? "checked" : ""}/> Pioggia</label>
          <label style="font-size:12px;"><input id="arOClean" type="checkbox" ${st.outfitCleanOnly ? "checked" : ""}/> Solo puliti</label>
          <button id="arGenOutfit" class="btn sm primary">Suggerisci outfit</button>
          ${res ? `<button id="arRegenOutfit" class="btn sm">Rigenera</button>` : ""}
        </div>
      </div>
      ${res ? `
        <div class="panel">
          <div class="muted" style="font-size:12.5px;margin-bottom:8px;">${esc(res.rationale_it)}</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px;">
            ${(res.items || []).map((g) => `<div style="border:var(--border);padding:8px;background:var(--bg-elevated);">
              <strong>${esc(g.name)}</strong><div class="muted" style="font-size:11px;">${esc(CAT_LABELS[g.category] || g.category)} · ${esc(g.primary_color || "—")}</div>
            </div>`).join("")}
          </div>
          ${(res.missing_suggestions || []).length ? `<div class="muted" style="margin-top:8px;color:var(--warn);font-size:12px;">${res.missing_suggestions.map(esc).join("<br>")}</div>` : ""}
          ${(res.items || []).length ? `<div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
            <button id="arWearToday" class="btn sm ok">Indossato oggi</button>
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

  function render() {
    if (st.tab === "guardaroba") container.innerHTML = renderGuardaroba();
    else if (st.tab === "aggiungi") container.innerHTML = renderAggiungi();
    else if (st.tab === "outfit") container.innerHTML = renderOutfit();
    else container.innerHTML = renderStats();
    bind();
  }

  function bind() {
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
      if (camInp) camInp.onchange = () => onPickPhoto(camInp);
      if (galInp) galInp.onchange = () => onPickPhoto(galInp);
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
        st.outfitOcc = container.querySelector("#arOcc").value;
        st.outfitTemp = Number(container.querySelector("#arTemp").value || 18);
        st.outfitRain = container.querySelector("#arORain").checked;
        st.outfitCleanOnly = container.querySelector("#arOClean").checked;
        if (!regen) st.excludeKeys = [];
        else if (st.outfitRes && st.outfitRes.outfit_key) st.excludeKeys.push(st.outfitRes.outfit_key);
        st.outfitRes = await host.api("/api/p/armadio/suggest-outfit", {
          method: "POST",
          body: JSON.stringify({ occasion: st.outfitOcc, target_temp_c: st.outfitTemp, rain_expected: st.outfitRain, only_clean: st.outfitCleanOnly, exclude_outfit_keys: st.excludeKeys }),
        });
        render();
      };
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
