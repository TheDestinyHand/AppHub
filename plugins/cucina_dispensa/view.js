// Sub-app a schermo intero: Cucina & Dispensa
// Stelline 1-5, "Di cosa ho voglia?", Porzioni, Kcal/Macro, Prezzi + Scontrini Vision + Overpay, Eventi
export async function mount(container, host) {
  const TABS = [
    { id: "cucino", label: "Cucino" },
    { id: "dispensa", label: "Dispensa" },
    { id: "ricettario", label: "Ricette" },
    { id: "spesa", label: "Spesa" },
    { id: "eventi", label: "Eventi" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const CUISINE_LABELS = {
    italiana: "Italiana",
    giapponese: "Giapponese",
    cinese: "Cinese",
    coreana: "Coreana",
    thai_viet: "Thai / Viet",
    altro: "Altro",
  };

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "cucino",
    cuisine: "tutte",
    subCuisine: "",
    meal: "tutti",
    maxMin: "",
    minRating: "",
    search: "",
    showAddForm: false,
    editRecipeId: null,
    openRecipeId: null,
    openServings: 2,
    cravingQuery: "",
    cravingResult: null,
    cravingLoading: false,
    matchData: null,
    pantryData: null,
    receiptsData: [],
    eventsData: [],
    openEventId: null,
    showImportPrices: false,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function effectiveCuisine() {
    if (st.cuisine === "orientale" && st.subCuisine) return st.subCuisine;
    return st.cuisine;
  }

  function fmtQty(qty, baseServings, targetServings, unit) {
    if (unit === "qb") return "q.b.";
    const scaled = (Number(qty || 0) * targetServings) / Math.max(1, Number(baseServings || 1));
    const rounded = scaled >= 10 ? Math.round(scaled) : Math.round(scaled * 10) / 10;
    return `${rounded} ${unit}`;
  }

  function fmtEur(v) {
    return `€${Number(v || 0).toFixed(2)}`;
  }

  function ensureStepDiagramsLoaded() {
    if (window.CucinaStepDiagrams) return Promise.resolve();
    return new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = "/apps/cucina/step_diagrams.js";
      s.onload = resolve;
      s.onerror = resolve;
      document.head.appendChild(s);
    });
  }

  function renderStars(recipeId, rating, compact = true) {
    const r = Number(rating || 0);
    if (compact) {
      return `<span class="mai-stars" data-stars-for="${esc(recipeId)}">
        ${[1, 2, 3, 4, 5].map((n) => `
          <button type="button" class="mai-star-btn ${n <= r ? "is-on" : ""}" style="min-width:26px;min-height:28px;font-size:14px;" data-rate-rec="${esc(recipeId)}" data-rate-val="${n}" data-cur-val="${r}"
            title="${n === r ? "Clicca di nuovo per azzerare" : `Valuta ${n}/5`}">★</button>`).join("")}
      </span>`;
    }
    return `<div class="mai-rating-bar" data-stars-for="${esc(recipeId)}">
      <span class="mai-stars">
        ${[1, 2, 3, 4, 5].map((n) => `
          <button type="button" class="mai-star-btn ${n <= r ? "is-on" : ""}" data-rate-rec="${esc(recipeId)}" data-rate-val="${n}" data-cur-val="${r}"
            title="${n === r ? "Clicca di nuovo per azzerare" : `Valuta ${n}/5`}">★</button>`).join("")}
      </span>
      ${r > 0 ? `<button type="button" class="mai-rating-clear" data-rate-rec="${esc(recipeId)}" data-rate-val="0" data-cur-val="${r}">× Azzera voto</button>` : ""}
    </div>`;
  }

  function resizeImageToJpegBase64(file, maxDim = 1280) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      const url = URL.createObjectURL(file);
      img.onload = () => {
        URL.revokeObjectURL(url);
        let w = img.width, h = img.height;
        if (w > maxDim || h > maxDim) {
          const ratio = Math.min(maxDim / w, maxDim / h);
          w = Math.round(w * ratio);
          h = Math.round(h * ratio);
        }
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        canvas.getContext("2d").drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL("image/jpeg", 0.82));
      };
      img.onerror = reject;
      img.src = url;
    });
  }

  async function fetchData() {
    const qs = new URLSearchParams();
    if (st.meal && st.meal !== "tutti") qs.set("meal_type", st.meal);
    if (st.maxMin) qs.set("max_min", st.maxMin);
    if (st.minRating) qs.set("min_rating", st.minRating);
    const c = effectiveCuisine();
    if (c && c !== "tutte") qs.set("cuisine", c);
    if (st.search.trim()) qs.set("q", st.search.trim());
    const [matchData, pantryData, recData, evData] = await Promise.all([
      host.api(`/api/p/cucina_dispensa/match?${qs.toString()}`),
      host.api("/api/p/cucina_dispensa/pantry"),
      host.api("/api/p/cucina_dispensa/receipts").catch(() => ({ receipts: [] })),
      host.api("/api/p/cucina_dispensa/events").catch(() => ({ events: [] })),
    ]);
    st.matchData = matchData;
    st.pantryData = pantryData;
    st.receiptsData = recData.receipts || [];
    st.eventsData = evData.events || [];
  }

  function filterBarHtml() {
    return `
      <div class="panel">
        <div class="chip-tabs" style="margin-bottom:6px;">
          ${[["tutte", "Tutte"], ["italiana", "Italiana"], ["orientale", "Orientale"]].map(([k, lbl]) =>
            `<button class="chip-tab ${st.cuisine === k ? "active" : ""}" data-fcuisine="${k}">${lbl}</button>`
          ).join("")}
          <button class="chip-tab ${st.minRating === "4" ? "active" : ""}" data-frating="4">★ 4+</button>
        </div>
        ${st.cuisine === "orientale" ? `
          <div class="chip-tabs" style="margin-bottom:6px;">
            ${[["", "Tutte orientali"], ["giapponese", "Giapponese"], ["cinese", "Cinese"], ["coreana", "Coreana"], ["thai_viet", "Thai / Viet"]].map(([k, lbl]) =>
              `<button class="chip-tab ${st.subCuisine === k ? "active" : ""}" data-fsub="${k}">${lbl}</button>`
            ).join("")}
          </div>` : ""}
        <div class="row" style="margin-top:4px;">
          <input id="cucSearch" type="text" placeholder="Cerca ricetta o ingrediente…" value="${esc(st.search)}">
          <select id="cucMeal" style="max-width:130px;">
            ${[["tutti", "Tutti i pasti"], ["colazione", "Colazione"], ["pranzo", "Pranzo"], ["cena", "Cena"], ["snack", "Snack"]].map(([m, l]) =>
              `<option value="${m}" ${st.meal === m ? "selected" : ""}>${l}</option>`
            ).join("")}
          </select>
          <select id="cucMax" style="max-width:118px;">
            <option value="" ${st.maxMin === "" ? "selected" : ""}>Tempo: tutti</option>
            <option value="20" ${st.maxMin === "20" ? "selected" : ""}>≤ 20 min</option>
            <option value="40" ${st.maxMin === "40" ? "selected" : ""}>≤ 40 min</option>
          </select>
        </div>
      </div>`;
  }

  function bindFilterBar() {
    container.querySelectorAll("[data-fcuisine]").forEach((b) => {
      b.addEventListener("click", async () => {
        st.cuisine = b.dataset.fcuisine;
        if (st.cuisine !== "orientale") st.subCuisine = "";
        await fetchData();
        renderView();
      });
    });
    container.querySelectorAll("[data-fsub]").forEach((b) => {
      b.addEventListener("click", async () => {
        st.subCuisine = b.dataset.fsub;
        await fetchData();
        renderView();
      });
    });
    container.querySelectorAll("[data-frating]").forEach((b) => {
      b.addEventListener("click", async () => {
        st.minRating = st.minRating === b.dataset.frating ? "" : b.dataset.frating;
        await fetchData();
        renderView();
      });
    });
    const mSel = container.querySelector("#cucMeal");
    if (mSel) mSel.addEventListener("change", async (e) => { st.meal = e.target.value; await fetchData(); renderView(); });
    const tSel = container.querySelector("#cucMax");
    if (tSel) tSel.addEventListener("change", async (e) => { st.maxMin = e.target.value; await fetchData(); renderView(); });
    const sInp = container.querySelector("#cucSearch");
    if (sInp) {
      let timer = null;
      sInp.addEventListener("input", (e) => {
        st.search = e.target.value;
        clearTimeout(timer);
        timer = setTimeout(async () => { await fetchData(); renderView(); }, 220);
      });
    }
  }

  function bindStarClicks() {
    container.querySelectorAll("[data-rate-rec]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const rid = btn.dataset.rateRec;
        const val = Number(btn.dataset.rateVal);
        const cur = Number(btn.dataset.curVal || 0);
        const next = (val === 0 || val === cur) ? null : val;
        await host.api(`/api/p/cucina_dispensa/recipes/${encodeURIComponent(rid)}/rate`, {
          method: "POST",
          body: JSON.stringify({ rating: next }),
        });
        host.toast(next ? `Valutazione salvata: ${next}★` : "Valutazione rimossa");
        await fetchData();
        renderView();
      });
    });
  }

  function renderRecipeSummaryCard(r, showMissing) {
    const cLbl = CUISINE_LABELS[r.cuisine] || r.cuisine || "Italiana";
    return `
      <div class="list-item" style="cursor:pointer;" data-open-rec="${esc(r.id)}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:4px;">
          <div class="card-badges">
            <span class="badge utile">${esc(cLbl)}</span>
            ${r.is_auto_fresh ? `<span class="badge" style="font-size:9px;border-color:var(--accent);color:var(--accent-text);">NUOVO</span>` : ""}
            <span class="badge">${r.prep_min} min</span>
            ${r.kcal_per_serving ? `<span class="badge">${Math.round(r.kcal_per_serving)} kcal</span>` : ""}
            ${r.cost_per_serving != null ? `<span class="badge">${fmtEur(r.cost_per_serving)}/p · ${esc(r.price_source || "stimato")}</span>` : ""}
            ${r.missing_count === 0 ? `<span class="badge ok">Pronta</span>` : `<span class="badge warn">-${r.missing_count}</span>`}
          </div>
          ${renderStars(r.id, r.rating, true)}
        </div>
        <strong>${esc(r.title)}</strong>
        ${r.description_it ? `<div class="muted" style="font-size:12px;margin-top:3px;line-height:1.45;">${esc(r.description_it)}</div>` : ""}
        ${showMissing && (r.missing_required || []).length ? `
          <div class="muted" style="margin-top:3px;color:var(--warn);">
            Mancano: ${r.missing_required.slice(0, 4).map((m) => esc(m.name)).join(", ")}${r.missing_required.length > 4 ? "…" : ""}
          </div>` : `<div class="muted" style="margin-top:2px;">${(r.ingredients || []).slice(0, 5).map((i) => esc(i.name)).join(" · ")}</div>`}
        <div class="mai-card-danger-action">
          <button type="button" class="btn sm ghost" style="color:var(--danger);" data-cuc-dismiss="${esc(r.id)}">✕ Elimina</button>
        </div>
      </div>`;
  }

  function renderRecipeDetail(rec) {
    const cLbl = CUISINE_LABELS[rec.cuisine] || rec.cuisine || "Italiana";
    const missing = (rec.ingredients || []).filter((i) => !i.optional && !i.have);
    const stepsLines = String(rec.steps_it || "").split(/\n+/).map((s) => s.trim()).filter(Boolean);
    const costPerSrv = Number(rec.cost_per_serving || 0);
    const totalCost = costPerSrv * st.openServings;

    container.innerHTML = `
      <div class="panel">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
          <button id="closeRecDetail" class="btn sm ghost">← Torna alla lista</button>
          <button id="editRecBtn" class="btn sm">Modifica</button>
        </div>
        <div class="card-badges" style="margin-bottom:6px;">
          <span class="badge utile">${esc(cLbl)}</span>
          <span class="badge">${esc(rec.meal_type)}</span>
          <span class="badge">${rec.prep_min} min</span>
          ${rec.times_cooked ? `<span class="badge ok">Cucinata ${rec.times_cooked}×</span>` : ""}
        </div>
        <h2 class="card-title" style="margin-bottom:6px;">${esc(rec.title)}</h2>
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px;">
          ${renderStars(rec.id, rec.rating, false)}
          <span class="muted">
            ${rec.kcal_per_serving ? `<b>${Math.round(rec.kcal_per_serving)} kcal</b>/porz` : ""}
            ${rec.protein_g != null ? ` · P ${rec.protein_g}g · C ${rec.carbs_g}g · G ${rec.fat_g}g` : ""}
          </span>
          <span class="badge">${fmtEur(costPerSrv)}/porz (${fmtEur(totalCost)} tot) · ${esc(rec.price_source || "stimato")}</span>
        </div>

        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;border-radius:var(--radius);background:var(--bg-elevated);border:var(--border);margin-bottom:12px;">
          <span style="font-size:13px;font-weight:600;">Porzioni (base: ${rec.servings})</span>
          <div style="display:flex;align-items:center;gap:10px;">
            <button id="servMinus" class="btn sm">−</button>
            <strong style="min-width:24px;text-align:center;">${st.openServings}</strong>
            <button id="servPlus" class="btn sm">+</button>
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel" style="margin-bottom:0;background:var(--bg-elevated);">
            <h3>Ingredienti (${(rec.ingredients || []).length})</h3>
            ${(rec.ingredients || []).map((i) => `
              <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:7px 0;">
                <span>
                  <span style="color:${i.have ? "var(--ok)" : (i.optional ? "var(--text-muted)" : "var(--warn)")};font-weight:700;margin-right:5px;">
                    ${i.have ? "✓" : (i.optional ? "○" : "•")}
                  </span>
                  <span style="color:${i.have ? "var(--text)" : (i.optional ? "var(--text-muted)" : "var(--warn)")};">${esc(i.name)}</span>
                  ${i.optional ? `<span class="muted"> (opz.)</span>` : ""}
                </span>
                <span class="muted" style="white-space:nowrap;">${esc(fmtQty(i.qty, rec.servings, st.openServings, i.unit))}</span>
              </div>`).join("")}
            ${missing.length ? `
              <button id="addAllMissingBtn" class="btn sm warn block" style="margin-top:10px;">+ Aggiungi ${missing.length} mancanti alla spesa</button>` : `
              <div style="margin-top:8px;font-size:12px;color:var(--ok);">Hai tutti gli ingredienti obbligatori in dispensa!</div>`}
          </div>

          <div class="panel" style="margin-bottom:0;background:var(--bg-elevated);">
            <h3>Preparazione</h3>
            <div style="display:grid;gap:10px;font-size:14px;line-height:1.5;color:var(--text);">
              ${stepsLines.map((line) => `
                <div style="display:flex;gap:10px;align-items:flex-start;">
                  ${window.CucinaStepDiagrams ? window.CucinaStepDiagrams.renderStepDiagram(line, { size: 44 }) : ""}
                  <div style="flex:1;">${esc(line)}</div>
                </div>`).join("")}
            </div>
            <button id="detailCookBtn" class="btn ok block" style="margin-top:14px;">✓ Ho cucinato questa (${st.openServings} porz.)</button>
          </div>
        </div>
      </div>
    `;

    bindStarClicks();
    container.querySelector("#closeRecDetail").addEventListener("click", () => {
      st.openRecipeId = null;
      renderView();
    });
    container.querySelector("#editRecBtn").addEventListener("click", () => {
      st.editRecipeId = rec.id;
      st.showAddForm = true;
      st.openRecipeId = null;
      setTab("ricettario", false);
    });
    container.querySelector("#servMinus").addEventListener("click", () => {
      st.openServings = Math.max(1, st.openServings - 1);
      renderRecipeDetail(rec);
    });
    container.querySelector("#servPlus").addEventListener("click", () => {
      st.openServings = Math.min(24, st.openServings + 1);
      renderRecipeDetail(rec);
    });
    const addMiss = container.querySelector("#addAllMissingBtn");
    if (addMiss) {
      addMiss.addEventListener("click", async () => {
        await host.api("/api/p/cucina_dispensa/shopping/bulk", {
          method: "POST",
          body: JSON.stringify({ items: missing.map((m) => m.name) }),
        });
        host.toast(`Aggiunti ${missing.length} ingredienti alla lista spesa`);
        await fetchData();
      });
    }
    container.querySelector("#detailCookBtn").addEventListener("click", async () => {
      await host.api("/api/p/cucina_dispensa/cook", {
        method: "POST",
        body: JSON.stringify({ recipe_id: rec.id, servings: st.openServings }),
      });
      host.toast("Registrata nel diario cucina (scorte aggiornate)");
      await fetchData();
      const updated = (st.matchData.all || []).find((x) => x.id === rec.id) || rec;
      renderRecipeDetail(updated);
    });
  }

  function bindOpenRecipeCards() {
    bindStarClicks();
    container.querySelectorAll("[data-open-rec]").forEach((el) => {
      el.addEventListener("click", () => {
        const rid = el.dataset.openRec;
        const rec = ((st.matchData && st.matchData.all) || []).find((x) => x.id === rid);
        if (!rec) return;
        st.openRecipeId = rid;
        st.openServings = Number(rec.servings || 2);
        renderRecipeDetail(rec);
        window.scrollTo(0, 0);
      });
    });
  }

  function renderEventDetail(ev) {
    const overBudget = ev.cost_per_guest_eur > ev.budget_per_guest_eur;
    const allRecs = (st.matchData && st.matchData.all) || [];
    container.innerHTML = `
      <div class="panel">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
          <button id="backEventsBtn" class="btn sm ghost">← Tutti gli eventi</button>
          <div style="display:flex;gap:6px;">
            <button id="regenEventBtn" class="btn sm">↻ Rigenera menu</button>
            <button id="delEventBtn" class="btn sm danger">Elimina</button>
          </div>
        </div>
        <div class="card-badges" style="margin-bottom:6px;">
          <span class="badge utile">${esc(ev.event_date)}</span>
          <span class="badge">${ev.guests} ospiti</span>
          <span class="badge ${overBudget ? "danger" : "ok"}">${fmtEur(ev.cost_per_guest_eur)}/ospite (budget ${fmtEur(ev.budget_per_guest_eur)})</span>
          <span class="badge">Tot ${fmtEur(ev.total_cost_eur)} · ~${Math.round(ev.kcal_per_guest || 0)} kcal/ospite</span>
        </div>
        <h2 class="card-title" style="margin-bottom:10px;">${esc(ev.title)}</h2>

        <div class="subapp-grid-2">
          <div class="panel" style="background:var(--bg-elevated);margin-bottom:0;">
            <h3>Portate (${(ev.courses || []).length})</h3>
            ${(ev.courses || []).map((c, idx) => `
              <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <div>
                  <span class="badge">${esc(c.course_type)}</span>
                  <strong>${esc(c.title)}</strong>
                  <span class="muted">${c.servings} porz. · ${fmtEur(c.cost_total_eur)} · -${c.prep_offset_min} min</span>
                </div>
                <div style="display:flex;gap:4px;">
                  <button class="btn sm" data-swap-course="${c.id}" title="Cambia questa portata">↻</button>
                  <button class="btn sm danger" data-rem-course="${idx}">×</button>
                </div>
              </div>`).join("") || `<div class="muted">Nessuna portata aggiunta.</div>`}
            <div style="margin-top:10px;border-top:var(--border);padding-top:10px;">
              <div class="muted" style="margin-bottom:4px;">Aggiungi portata dal ricettario o libera:</div>
              <div class="row">
                <select id="evCourseType" style="max-width:120px;">
                  ${["antipasto", "primo", "secondo", "contorno", "dolce", "bevanda"].map((t) => `<option value="${t}">${t}</option>`).join("")}
                </select>
                <select id="evCourseRec">
                  <option value="">— Libera (scrivi sotto) —</option>
                  ${allRecs.map((r) => `<option value="${esc(r.id)}">${esc(r.title)}</option>`).join("")}
                </select>
              </div>
              <div class="row">
                <input id="evCourseCustom" type="text" placeholder="Titolo personalizzato (opzionale)">
                <button id="evAddCourseBtn" class="btn sm primary" style="flex:0 0 92px;">+ Portata</button>
              </div>
            </div>
          </div>

          <div style="display:grid;gap:12px;">
            <div class="panel" style="background:var(--bg-elevated);margin-bottom:0;">
              <h3>Timeline preparazione</h3>
              ${(ev.timeline || []).map((t) => `
                <div class="list-item" style="padding:6px 0;">
                  <span class="badge">T-${t.offset_min} min</span> <b>${esc(t.title)}</b> <span class="muted">(${esc(t.course_type)}, ${t.prep_min}m)</span>
                </div>`).join("") || `<div class="muted">Aggiungi portate per vedere la timeline.</div>`}
            </div>
            <div class="panel" style="background:var(--bg-elevated);margin-bottom:0;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <h3 style="margin:0;">Spesa mancante (${(ev.shopping_needed || []).length})</h3>
                ${(ev.shopping_needed || []).length ? `<button id="evPushShopBtn" class="btn sm primary">+ Tutto alla spesa</button>` : ""}
              </div>
              <div style="margin-top:8px;">
                ${(ev.shopping_needed || []).map((s) => `<div class="muted">• ${esc(s.name)} (${s.qty} ${esc(s.unit)})</div>`).join("") || `<div class="muted">Hai già tutto in dispensa.</div>`}
              </div>
            </div>
          </div>
        </div>
      </div>
    `;

    container.querySelector("#backEventsBtn").addEventListener("click", () => { st.openEventId = null; renderView(); });
    container.querySelector("#regenEventBtn").addEventListener("click", async () => {
      const excl = (ev.courses || []).map((c) => c.recipe_id).filter(Boolean);
      await host.api("/api/p/cucina_dispensa/events/generate", {
        method: "POST",
        body: JSON.stringify({
          replace_event_id: ev.id,
          title: ev.title,
          theme: ev.theme || ev.title,
          guests: ev.guests,
          budget_per_guest_eur: ev.budget_per_guest_eur,
          exclude_recipe_ids: excl,
        }),
      });
      host.toast("Intero menu rigenerato");
      await fetchData();
      renderView();
    });
    container.querySelectorAll("[data-swap-course]").forEach((b) => {
      b.addEventListener("click", async () => {
        await host.api(`/api/p/cucina_dispensa/events/${encodeURIComponent(ev.id)}/swap-course`, {
          method: "POST",
          body: JSON.stringify({ course_id: Number(b.dataset.swapCourse) }),
        });
        host.toast("Portata sostituita");
        await fetchData();
        renderView();
      });
    });
    container.querySelector("#delEventBtn").addEventListener("click", async () => {
      await host.api(`/api/p/cucina_dispensa/events/${encodeURIComponent(ev.id)}`, { method: "DELETE" });
      st.openEventId = null;
      host.toast("Evento eliminato");
      await fetchData();
      renderView();
    });
    const pushBtn = container.querySelector("#evPushShopBtn");
    if (pushBtn) {
      pushBtn.addEventListener("click", async () => {
        await host.api("/api/p/cucina_dispensa/shopping/bulk", {
          method: "POST",
          body: JSON.stringify({ items: (ev.shopping_needed || []).map((s) => s.name) }),
        });
        host.toast("Ingredienti dell'evento aggiunti alla lista spesa");
        await fetchData();
      });
    }
    container.querySelectorAll("[data-rem-course]").forEach((b) => {
      b.addEventListener("click", async () => {
        const idx = Number(b.dataset.remCourse);
        const nextCourses = (ev.courses || []).filter((_, i) => i !== idx).map((c, i) => ({
          course_order: i + 1,
          course_type: c.course_type,
          recipe_id: c.recipe_id,
          custom_title: c.custom_title || c.title,
          servings: c.servings,
          prep_offset_min: c.prep_offset_min,
        }));
        await host.api(`/api/p/cucina_dispensa/events/${encodeURIComponent(ev.id)}`, {
          method: "PUT",
          body: JSON.stringify({ courses: nextCourses }),
        });
        await fetchData();
        renderView();
      });
    });
    container.querySelector("#evAddCourseBtn").addEventListener("click", async () => {
      const ctype = container.querySelector("#evCourseType").value;
      const rid = container.querySelector("#evCourseRec").value || null;
      const custom = container.querySelector("#evCourseCustom").value.trim();
      if (!rid && !custom) return;
      const nextCourses = [
        ...(ev.courses || []).map((c, i) => ({
          course_order: i + 1,
          course_type: c.course_type,
          recipe_id: c.recipe_id,
          custom_title: c.custom_title || c.title,
          servings: c.servings,
          prep_offset_min: c.prep_offset_min,
        })),
        {
          course_order: (ev.courses || []).length + 1,
          course_type: ctype,
          recipe_id: rid,
          custom_title: custom,
          servings: ev.guests,
          prep_offset_min: 30,
        },
      ];
      await host.api(`/api/p/cucina_dispensa/events/${encodeURIComponent(ev.id)}`, {
        method: "PUT",
        body: JSON.stringify({ courses: nextCourses }),
      });
      await fetchData();
      renderView();
    });
  }

  function renderView() {
    const matchData = st.matchData;
    const pantryData = st.pantryData;
    if (!matchData || !pantryData) {
      container.innerHTML = `<div class="panel"><div class="muted">Caricamento Cucina &amp; Dispensa…</div></div>`;
      return;
    }

    if (st.openRecipeId) {
      const rec = (matchData.all || []).find((x) => x.id === st.openRecipeId);
      if (rec) { renderRecipeDetail(rec); return; }
      st.openRecipeId = null;
    }

    if (st.tab === "cucino") {
      const emptyPantry = (matchData.pantry_count || 0) === 0;
      const cr = st.cravingResult;
      container.innerHTML = `
        <div id="cucinaCatalogToolbar"></div>
        <div class="panel" style="border-top:2px solid var(--accent);">
          <h3>Di cosa ho voglia?</h3>
          <div class="row" style="margin-top:4px;">
            <input id="cravingInput" type="text" placeholder="Es. qualcosa di caldo, cremoso e veloce · orientale piccante…" value="${esc(st.cravingQuery)}">
            <button id="cravingBtn" class="btn sm primary" style="flex:0 0 96px;" ${st.cravingLoading ? "disabled" : ""}>${st.cravingLoading ? "…" : "Trova"}</button>
          </div>
          ${cr ? `
            <div style="margin-top:10px;border-top:var(--border);padding-top:10px;">
              <div class="muted" style="font-weight:700;margin-bottom:4px;">GIÀ NEL TUO RICETTARIO (${(cr.from_book || []).length})</div>
              ${(cr.from_book || []).length ? cr.from_book.map((r) => renderRecipeSummaryCard(r, true)).join("") : `<div class="muted">Nessun match diretto nel ricettario.</div>`}
              ${(cr.new_proposals || []).length ? `
                <div class="muted" style="font-weight:700;margin:10px 0 4px 0;">PROPOSTE NUOVE (${cr.new_proposals.length})</div>
                ${cr.new_proposals.map((p, i) => `
                  <div class="example-box">
                    <strong>${esc(p.title)} (${p.prep_min || 20} min · ${p.servings || 2} porz.)</strong>\n${esc(p.steps_it || "")}
                    <div style="margin-top:6px;"><button class="btn sm ok" data-save-crav="${i}">+ Salva nel ricettario</button></div>
                  </div>`).join("")}` : ""}
            </div>` : ""}
        </div>

        ${emptyPantry ? `
          <div class="panel" style="border-color:var(--warn);">
            <h3 style="margin-bottom:4px;">La dispensa è ancora vuota</h3>
            <p class="muted" style="margin:0 0 10px 0;">Carica in 1 tap gli ingredienti base di casa per sbloccare subito le ricette pronte.</p>
            <div class="row">
              <button id="loadBasicPantryBtn" class="btn sm primary">⚡ Carica dispensa base</button>
              <button id="goPantryBtn" class="btn sm">Apri Dispensa</button>
            </div>
          </div>` : ""}
        ${filterBarHtml()}
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Pronte subito (${(matchData.ready || []).length})</h3>
            ${(matchData.ready || []).length
              ? matchData.ready.map((r) => renderRecipeSummaryCard(r, false)).join("")
              : `<div class="muted">${emptyPantry ? "Premi 'Carica dispensa base' qui sopra." : "Nessuna ricetta con il 100% degli ingredienti in questo filtro."}</div>`}
          </div>
          <div class="panel">
            <h3>Quasi pronte — mancano 1–2 (${(matchData.almost || []).length})</h3>
            ${(matchData.almost || []).length
              ? matchData.almost.map((r) => renderRecipeSummaryCard(r, true)).join("")
              : `<div class="muted">Nessuna ricetta quasi pronta in questo filtro.</div>`}
          </div>
        </div>
        ${emptyPantry ? `
          <div class="panel">
            <h3>Anteprima ricette più veloci (${(matchData.fastest || []).length})</h3>
            ${(matchData.fastest || []).map((r) => renderRecipeSummaryCard(r, true)).join("")}
          </div>` : ""}`;

      bindFilterBar();
      bindOpenRecipeCards();
      const cucTb = container.querySelector("#cucinaCatalogToolbar");
      if (cucTb && window.MorningCatalogUI) {
        window.MorningCatalogUI.mountToolbar(cucTb, host, "cucina_dispensa", () => fetchData());
      }
      container.querySelectorAll("[data-cuc-dismiss]").forEach((btn) => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          try {
            await window.MorningCatalogUI.dismissItem(host, "cucina_dispensa", { id: btn.dataset.cucDismiss });
            host.toast("Ricetta eliminata e bloccata.");
            await fetchData();
          } catch (err) {
            host.toast(err.message || "Impossibile eliminare");
          }
        };
      });

      const runCraving = async () => {
        const txt = container.querySelector("#cravingInput").value.trim();
        if (!txt) return;
        st.cravingQuery = txt;
        st.cravingLoading = true;
        renderView();
        try {
          st.cravingResult = await host.api("/api/p/cucina_dispensa/craving", {
            method: "POST",
            body: JSON.stringify({ text: txt }),
          });
        } catch (e) {
          host.toast(e.message, 3500);
        } finally {
          st.cravingLoading = false;
          renderView();
        }
      };
      container.querySelector("#cravingBtn").addEventListener("click", runCraving);
      container.querySelector("#cravingInput").addEventListener("keydown", (e) => { if (e.key === "Enter") runCraving(); });
      container.querySelectorAll("[data-save-crav]").forEach((b) => {
        b.addEventListener("click", async () => {
          const prop = (st.cravingResult.new_proposals || [])[Number(b.dataset.saveCrav)];
          if (!prop) return;
          await host.api("/api/p/cucina_dispensa/recipes", { method: "POST", body: JSON.stringify({ ...prop, source: "llm" }) });
          host.toast("Proposta salvata nel ricettario");
          await fetchData();
          renderView();
        });
      });

      const lbp = container.querySelector("#loadBasicPantryBtn");
      if (lbp) lbp.addEventListener("click", async () => {
        const res = await host.api("/api/p/cucina_dispensa/pantry/load-basic", { method: "POST", body: "{}" });
        host.toast(`Caricati ${res.added} ingredienti base`);
        await fetchData();
        renderView();
      });
      const gpb = container.querySelector("#goPantryBtn");
      if (gpb) gpb.addEventListener("click", () => setTab("dispensa", false));
      return;
    }

    if (st.tab === "dispensa") {
      const pantry = pantryData.pantry || [];
      const catalog = pantryData.ingredients_catalog || [];
      const haveSet = new Set(pantry.map((p) => p.ingredient_id));

      container.innerHTML = `
        <div class="subapp-grid-2">
          <div>
            <div class="panel">
              <h3>Scansione foto &amp; Scontrini</h3>
              <div id="cucVisionStatusLine" class="muted" style="font-size:11.5px;margin-bottom:6px;font-variant-numeric:tabular-nums;"></div>
              <input id="scanFile" type="file" accept="image/*" capture="environment" style="display:none;">
              <input id="receiptFile" type="file" accept="image/*" capture="environment" style="display:none;">
              <div class="row" style="margin-top:0;">
                <button id="scanBtn" class="btn sm primary">📷 Foto dispensa</button>
                <button id="receiptBtn" class="btn sm">🧾 Scansiona scontrino</button>
                <button id="loadBasicBtn2" class="btn sm">⚡ Base</button>
              </div>
              <div id="scanOut" style="margin-top:8px;"></div>
            </div>

            <div class="panel">
              <h3>Prezzi &amp; Confronto</h3>
              <div class="row" style="margin-top:0;">
                <button id="refreshPricesBtn" class="btn sm">↻ Aggiorna prezzi online</button>
                <button id="toggleImportBtn" class="btn sm">⬆ Importa CSV/JSON</button>
              </div>
              ${st.showImportPrices ? `
                <div style="margin-top:8px;">
                  <textarea id="importPricesTxt" style="min-height:70px;" placeholder='CSV: name,price_per_base_unit,unit\nPasta,2.10,kg'></textarea>
                  <button id="doImportBtn" class="btn sm primary block" style="margin-top:6px;">Importa listino</button>
                </div>` : ""}
              ${st.receiptsData.length ? `
                <div style="margin-top:10px;border-top:var(--border);padding-top:8px;">
                  <div class="muted" style="font-weight:700;margin-bottom:4px;">ULTIMI SCONTRINI</div>
                  ${st.receiptsData.slice(0, 4).map((rc) => `
                    <div class="list-item" style="padding:6px 0;">
                      <strong>${esc(rc.store_name)} · ${fmtEur(rc.total_eur)} <span class="muted">(${esc(rc.purchased_at)})</span></strong>
                      ${(rc.overpay_alerts || []).map((a) => `
                        <div style="font-size:12px;color:var(--accent-text);font-weight:600;">
                          ▲ ${esc(a.name)}: +${a.overpay_pct}% (${fmtEur(a.paid_per_base)}/${esc(a.base_unit)} vs ${fmtEur(a.ref_per_base)} ${esc(a.ref_source)})
                        </div>`).join("")}
                    </div>`).join("")}
                </div>` : ""}
            </div>

            <div class="panel">
              <h3>Aggiungi ingrediente</h3>
              <div class="row">
                <input id="pAddName" type="text" placeholder="Es. pomodori, salsa di soia, tofu…">
                <button id="pAddBtn" class="btn sm ok" style="flex:0 0 88px;">Aggiungi</button>
              </div>
              <div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:6px;max-height:200px;overflow-y:auto;">
                ${catalog.map((i) => `<button class="mini-chip ${haveSet.has(i.id) ? "active" : ""}" data-quick-ing="${esc(i.name_it)}" data-have="${haveSet.has(i.id) ? "1" : "0"}">${haveSet.has(i.id) ? "✓ " : "+ "}${esc(i.name_it)}</button>`).join("")}
              </div>
            </div>
          </div>

          <div class="panel">
            <h3>In dispensa (${pantry.length})</h3>
            ${pantry.length ? pantry.map((p) => `
              <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <div>
                  <strong>${esc(p.name_it)} <span class="badge ${p.status === "in_esaurimento" ? "warn" : "ok"}">${esc(p.status)}</span></strong>
                  <span class="muted">${esc(p.category)} · ${esc(p.source)}</span>
                </div>
                <button class="btn sm danger" data-rem-ing="${esc(p.ingredient_id)}">Rimuovi</button>
              </div>`).join("") : `<div class="muted">Dispensa vuota.</div>`}
          </div>
        </div>`;

      container.querySelector("#loadBasicBtn2").addEventListener("click", async () => {
        const res = await host.api("/api/p/cucina_dispensa/pantry/load-basic", { method: "POST", body: "{}" });
        host.toast(`Caricati ${res.added} ingredienti base`);
        await fetchData();
        renderView();
      });
      container.querySelector("#refreshPricesBtn").addEventListener("click", async () => {
        const res = await host.api("/api/p/cucina_dispensa/prices/refresh", { method: "POST", body: "{}" });
        host.toast(res.note || `Aggiornati ${res.updated_count} prezzi`, 3500);
      });
      container.querySelector("#toggleImportBtn").addEventListener("click", () => {
        st.showImportPrices = !st.showImportPrices;
        renderView();
      });
      const doImp = container.querySelector("#doImportBtn");
      if (doImp) {
        doImp.addEventListener("click", async () => {
          const raw = container.querySelector("#importPricesTxt").value.trim();
          if (!raw) return;
          const isJson = raw.startsWith("[");
          const payload = isJson ? { format: "json", items: JSON.parse(raw) } : { format: "csv", csv_text: raw };
          const res = await host.api("/api/p/cucina_dispensa/prices/import", { method: "POST", body: JSON.stringify(payload) });
          host.toast(`Importati ${res.imported} prezzi`);
          st.showImportPrices = false;
          await fetchData();
          renderView();
        });
      }

      container.querySelector("#pAddBtn").addEventListener("click", async () => {
        const nm = container.querySelector("#pAddName").value.trim();
        if (!nm) return;
        await host.api("/api/p/cucina_dispensa/pantry", { method: "POST", body: JSON.stringify({ name: nm }) });
        await fetchData();
        renderView();
      });
      container.querySelectorAll("[data-quick-ing]").forEach((b) => {
        b.addEventListener("click", async () => {
          const action = b.dataset.have === "1" ? "remove" : "upsert";
          await host.api("/api/p/cucina_dispensa/pantry", { method: "POST", body: JSON.stringify({ name: b.dataset.quickIng, action }) });
          await fetchData();
          renderView();
        });
      });
      container.querySelectorAll("[data-rem-ing]").forEach((b) => {
        b.addEventListener("click", async () => {
          await host.api("/api/p/cucina_dispensa/pantry", { method: "POST", body: JSON.stringify({ ingredient_id: b.dataset.remIng, action: "remove" }) });
          await fetchData();
          renderView();
        });
      });

      const fileInput = container.querySelector("#scanFile");
      const vsEl = container.querySelector("#cucVisionStatusLine");
      if (vsEl) {
        host.api("/api/v1/vision/status").then((vs) => {
          vsEl.innerHTML = `Vision: <strong style="color:${vs.files_found ? "var(--ok)" : "var(--accent-text)"};">${vs.files_found ? "pronto offline" : "non configurato"}</strong> · ${esc(vs.model_label || "—")}${vs.last_run_sec ? ` · ultimo: ${vs.last_run_sec}s` : ""}`;
        }).catch(() => {});
      }
      container.querySelector("#scanBtn").addEventListener("click", () => fileInput.click());
      fileInput.addEventListener("change", async () => {
        const f = fileInput.files && fileInput.files[0];
        if (!f) return;
        const out = container.querySelector("#scanOut");
        out.innerHTML = `<div class="muted">⏳ Analisi immagine dispensa…</div>`;
        try {
          const b64 = await resizeImageToJpegBase64(f, 1280);
          const res = await host.api("/api/p/cucina_dispensa/scan", { method: "POST", body: JSON.stringify({ image_base64: b64 }) });
          if (!res.ok) { out.innerHTML = `<div class="muted" style="color:var(--warn);">${esc(res.hint || res.reason)}</div>`; return; }
          const det = res.detected || [];
          out.innerHTML = `
            <div class="nudge-box">
              <strong>Conferma ingredienti rilevati (${det.length})</strong>
              ${det.map((d, i) => `<label style="display:flex;gap:6px;margin-top:4px;"><input type="checkbox" data-scan-i="${i}" checked><span>${esc(d.nome)} (${esc(d.confidenza || "")})</span></label>`).join("")}
              <button id="confirmScanBtn" class="btn sm ok block" style="margin-top:8px;">Conferma e salva in Dispensa</button>
            </div>`;
          out.querySelector("#confirmScanBtn").addEventListener("click", async () => {
            const chosen = [...out.querySelectorAll("[data-scan-i]:checked")].map((cb) => det[Number(cb.dataset.scanI)]);
            await host.api("/api/p/cucina_dispensa/scan/confirm", { method: "POST", body: JSON.stringify({ scan_id: res.scan_id, items: chosen }) });
            host.toast(`Salvati ${chosen.length} ingredienti`);
            await fetchData();
            renderView();
          });
        } catch (err) { out.innerHTML = `<div class="muted" style="color:var(--danger);">${esc(err.message)}</div>`; }
      });

      const recInput = container.querySelector("#receiptFile");
      container.querySelector("#receiptBtn").addEventListener("click", () => recInput.click());
      recInput.addEventListener("change", async () => {
        const f = recInput.files && recInput.files[0];
        if (!f) return;
        const out = container.querySelector("#scanOut");
        out.innerHTML = `<div class="muted">⏳ Lettura scontrino Vision…</div>`;
        try {
          const b64 = await resizeImageToJpegBase64(f, 1280);
          const res = await host.api("/api/p/cucina_dispensa/receipt/scan", { method: "POST", body: JSON.stringify({ image_base64: b64 }) });
          if (!res.ok) { out.innerHTML = `<div class="muted" style="color:var(--warn);">${esc(res.hint || res.reason)}</div>`; return; }
          const rc = res.receipt || {};
          const items = rc.items || [];
          out.innerHTML = `
            <div class="nudge-box">
              <strong>Conferma scontrino: ${esc(rc.store_name || "Negozio")} (${fmtEur(rc.total_eur)})</strong>
              ${items.map((it, i) => `
                <label style="display:flex;gap:6px;margin-top:4px;">
                  <input type="checkbox" data-rc-i="${i}" checked>
                  <span>${esc(it.matched_ingredient_guess || it.raw_name)} · ${it.qty || 1} ${esc(it.unit || "pz")} · ${fmtEur(it.price_paid_eur)}</span>
                </label>`).join("")}
              <button id="confirmRcBtn" class="btn sm ok block" style="margin-top:8px;">Conferma scontrino &amp; controlla prezzi</button>
            </div>`;
          out.querySelector("#confirmRcBtn").addEventListener("click", async () => {
            const chosen = [...out.querySelectorAll("[data-rc-i]:checked")].map((cb) => items[Number(cb.dataset.rcI)]);
            const conf = await host.api("/api/p/cucina_dispensa/receipt/confirm", {
              method: "POST",
              body: JSON.stringify({
                scan_id: res.scan_id,
                store_name: rc.store_name || "Supermercato",
                purchased_at: rc.purchased_at,
                total_eur: rc.total_eur,
                items: chosen,
              }),
            });
            const al = (conf.overpay_alerts || []).length;
            host.toast(al ? `Scontrino salvato · ${al} alert sovrapprezzo!` : "Scontrino salvato in dispensa", 3500);
            await fetchData();
            renderView();
          });
        } catch (err) { out.innerHTML = `<div class="muted" style="color:var(--danger);">${esc(err.message)}</div>`; }
      });
      return;
    }

    if (st.tab === "ricettario") {
      const allRecipes = matchData.all || [];
      const editing = st.editRecipeId ? allRecipes.find((x) => x.id === st.editRecipeId) : null;
      container.innerHTML = `
        ${st.showAddForm ? `
          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <h3 style="margin:0;">${editing ? "Modifica ricetta" : "Nuova ricetta"}</h3>
              <button id="closeAddRecBtn" class="btn sm ghost">Chiudi</button>
            </div>
            <input id="recTitle" type="text" placeholder="Titolo ricetta" value="${esc(editing ? editing.title : "")}" style="margin-top:8px;">
            <div class="row">
              <select id="recCuisine">
                ${["italiana", "giapponese", "cinese", "coreana", "thai_viet", "altro"].map((c) =>
                  `<option value="${c}" ${editing && editing.cuisine === c ? "selected" : ""}>${CUISINE_LABELS[c]}</option>`
                ).join("")}
              </select>
              <input id="recServings" type="text" placeholder="Porzioni (es. 2)" value="${editing ? editing.servings : 2}" style="max-width:110px;" required>
              <input id="recMin" type="text" placeholder="Minuti" value="${editing ? editing.prep_min : 20}" style="max-width:95px;">
            </div>
            <input id="recIngs" type="text" placeholder="Ingredienti separati da virgola" value="${esc(editing ? (editing.ingredients || []).map((i) => i.name).join(", ") : "")}" style="margin-top:8px;">
            <textarea id="recSteps" style="margin-top:8px;min-height:74px;" placeholder="Passaggi numerati…">${esc(editing ? editing.steps_it : "")}</textarea>
            <button id="recSaveBtn" class="btn sm primary block" style="margin-top:8px;">${editing ? "Salva modifiche" : "Salva nel Ricettario"}</button>
          </div>` : ""}
        ${filterBarHtml()}
        <div class="panel">
          <h3>Ricettario completo (${allRecipes.length})</h3>
          ${allRecipes.length ? allRecipes.map((r) => renderRecipeSummaryCard(r, true)).join("") : `<div class="muted">Nessuna ricetta corrisponde ai filtri.</div>`}
        </div>`;

      bindFilterBar();
      bindOpenRecipeCards();
      const cucTb = container.querySelector("#cucinaCatalogToolbar");
      if (cucTb && window.MorningCatalogUI) {
        window.MorningCatalogUI.mountToolbar(cucTb, host, "cucina_dispensa", () => fetchData());
      }
      container.querySelectorAll("[data-cuc-dismiss]").forEach((btn) => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          try {
            await window.MorningCatalogUI.dismissItem(host, "cucina_dispensa", { id: btn.dataset.cucDismiss });
            host.toast("Ricetta eliminata e bloccata.");
            await fetchData();
          } catch (err) {
            host.toast(err.message || "Impossibile eliminare");
          }
        };
      });
      const closeAdd = container.querySelector("#closeAddRecBtn");
      if (closeAdd) closeAdd.addEventListener("click", () => { st.showAddForm = false; st.editRecipeId = null; renderView(); });
      const saveBtn = container.querySelector("#recSaveBtn");
      if (saveBtn) {
        saveBtn.addEventListener("click", async () => {
          const title = container.querySelector("#recTitle").value.trim();
          if (!title) return;
          const servings = Math.max(1, Number(container.querySelector("#recServings").value) || 2);
          const ings = container.querySelector("#recIngs").value.split(",").map((x) => x.trim()).filter(Boolean);
          const payload = {
            title,
            cuisine: container.querySelector("#recCuisine").value,
            servings,
            prep_min: Number(container.querySelector("#recMin").value) || 20,
            steps_it: container.querySelector("#recSteps").value.trim(),
            ingredients: ings,
          };
          if (editing) {
            await host.api(`/api/p/cucina_dispensa/recipes/${encodeURIComponent(editing.id)}`, { method: "PUT", body: JSON.stringify(payload) });
            host.toast("Ricetta aggiornata");
          } else {
            await host.api("/api/p/cucina_dispensa/recipes", { method: "POST", body: JSON.stringify(payload) });
            host.toast("Ricetta aggiunta");
          }
          st.showAddForm = false;
          st.editRecipeId = null;
          await fetchData();
          renderView();
        });
      }
      return;
    }

    if (st.tab === "eventi") {
      if (st.openEventId) {
        const ev = st.eventsData.find((x) => x.id === st.openEventId);
        if (ev) { renderEventDetail(ev); return; }
        st.openEventId = null;
      }
      container.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Genera Menu Evento</h3>
            <input id="evTheme" type="text" placeholder="Tema (es. Cena giapponese, Cenone di Natale…)">
            <div class="row">
              <input id="evGuests" type="text" placeholder="Ospiti" value="4">
              <input id="evBudget" type="text" placeholder="Budget €/ospite" value="15">
              <input id="evDate" type="text" placeholder="YYYY-MM-DD" value="${new Date().toISOString().slice(0, 10)}">
            </div>
            <div class="row">
              <button id="evGenBtn" class="btn sm primary">✨ Genera automatico</button>
              <button id="evManualBtn" class="btn sm">+ Crea vuoto manuale</button>
            </div>
          </div>

          <div class="panel">
            <h3>I tuoi Eventi (${st.eventsData.length})</h3>
            ${st.eventsData.length ? st.eventsData.map((ev) => `
              <div class="list-item" style="cursor:pointer;" data-open-ev="${esc(ev.id)}">
                <div class="card-badges" style="margin-bottom:4px;">
                  <span class="badge utile">${esc(ev.event_date)}</span>
                  <span class="badge">${ev.guests} ospiti</span>
                  <span class="badge">${fmtEur(ev.cost_per_guest_eur)}/ospite</span>
                </div>
                <strong>${esc(ev.title)}</strong>
                <div class="muted">${(ev.courses || []).length} portate · Tot ${fmtEur(ev.total_cost_eur)}</div>
              </div>`).join("") : `<div class="muted">Nessun evento pianificato. Generane uno a sinistra.</div>`}
          </div>
        </div>
      `;
      container.querySelector("#evGenBtn").addEventListener("click", async () => {
        const theme = container.querySelector("#evTheme").value.trim() || "Cena speciale";
        const res = await host.api("/api/p/cucina_dispensa/events/generate", {
          method: "POST",
          body: JSON.stringify({
            title: theme,
            theme,
            guests: Number(container.querySelector("#evGuests").value) || 4,
            budget_per_guest_eur: Number(container.querySelector("#evBudget").value) || 15,
            event_date: container.querySelector("#evDate").value.trim(),
          }),
        });
        host.toast("Menu evento generato");
        await fetchData();
        st.openEventId = res.event.id;
        renderView();
      });
      container.querySelector("#evManualBtn").addEventListener("click", async () => {
        const theme = container.querySelector("#evTheme").value.trim() || "Nuovo evento";
        const res = await host.api("/api/p/cucina_dispensa/events", {
          method: "POST",
          body: JSON.stringify({
            title: theme,
            theme,
            guests: Number(container.querySelector("#evGuests").value) || 4,
            budget_per_guest_eur: Number(container.querySelector("#evBudget").value) || 15,
            event_date: container.querySelector("#evDate").value.trim(),
          }),
        });
        await fetchData();
        st.openEventId = res.event.id;
        renderView();
      });
      container.querySelectorAll("[data-open-ev]").forEach((el) => {
        el.addEventListener("click", () => { st.openEventId = el.dataset.openEv; renderView(); });
      });
      return;
    }

    // Tab "spesa"
    const shop = pantryData.shopping_list || [];
    container.innerHTML = `
      <div class="panel">
        <h3>Lista spesa (${shop.length})</h3>
        <div class="row" style="margin-bottom:10px;">
          <input id="shopAddName" type="text" placeholder="Aggiungi alla lista spesa…">
          <button id="shopAddBtn" class="btn sm primary" style="flex:0 0 92px;">+ Aggiungi</button>
        </div>
        ${shop.length ? shop.map((s) => `
          <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;">
            <strong>${esc(s.name_it)}</strong>
            <button class="btn sm ok" data-bought="${esc(s.name_it)}">✓ Comprato</button>
          </div>`).join("") : `<div class="muted">Lista spesa vuota.</div>`}
      </div>`;

    container.querySelector("#shopAddBtn").addEventListener("click", async () => {
      const nm = container.querySelector("#shopAddName").value.trim();
      if (!nm) return;
      await host.api("/api/p/cucina_dispensa/shopping", { method: "POST", body: JSON.stringify({ name: nm }) });
      host.toast(`Aggiunto: ${nm}`);
      await fetchData();
      renderView();
    });
    container.querySelectorAll("[data-bought]").forEach((b) => {
      b.addEventListener("click", async () => {
        await host.api("/api/p/cucina_dispensa/pantry", { method: "POST", body: JSON.stringify({ name: b.dataset.bought }) });
        host.toast(`${b.dataset.bought} spostato in Dispensa`);
        await fetchData();
        renderView();
      });
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "cucino";
    st.openRecipeId = null;
    if (st.tab !== "eventi") st.openEventId = null;
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    renderView();
    window.scrollTo(0, 0);
  }

  host.setHeaderAction(
    `<div style="display:flex;gap:6px;align-items:center;"><a class="btn sm ghost" style="text-decoration:none;" href="/apps/cucina/">Studio ↗</a><button id="cucHdrAddRec" class="btn sm primary">+ Ricetta</button></div>`
  );
  const hdrAdd = document.getElementById("cucHdrAddRec");
  if (hdrAdd) {
    hdrAdd.addEventListener("click", () => {
      st.editRecipeId = null;
      st.showAddForm = true;
      setTab("ricettario", false);
      setTimeout(() => {
        const inp = container.querySelector("#recTitle");
        if (inp) inp.focus();
      }, 40);
    });
  }

  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await ensureStepDiagramsLoaded();
  await fetchData();
  renderView();
}
