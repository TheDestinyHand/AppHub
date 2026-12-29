// Sub-app a schermo intero: Palestra (Mappa · Esercizi · Schede & Log · Dieta · Coach)
import { renderExerciseDiagram, bindDiagramControls } from "./diagrams.js";

export async function mount(container, host) {
  const CACHE_KEY = "mai_palestra_catalog_v3";
  const OFFLINE_SETS_KEY = "mai_palestra_offline_sets";
  const TABS = [
    { id: "mappa", label: "Mappa" },
    { id: "esercizi", label: "Esercizi" },
    { id: "log", label: "Schede & Log" },
    { id: "dieta", label: "Dieta" },
    { id: "coach", label: "Coach" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "mappa",
    env: localStorage.getItem("mai_pal_env") || "palestra",
    side: "front",
    selectedMuscle: "petto",
    exMuscleFilter: "tutti",
    exEquipFilter: "tutte",
    exDiffFilter: "tutte",
    search: "",
    openExerciseId: null,
    catalog: null,
    allEnvExercises: [],
    plans: [],
    selectedPlanId: localStorage.getItem("mai_pal_active_plan_id") || null,
    planSearch: "",
    analytics: null,
    selectedAnalyticsExId: "",
    diet: null,
    dietDayType: "on",
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function getOfflineQueue() {
    try { return JSON.parse(localStorage.getItem(OFFLINE_SETS_KEY) || "[]"); } catch (_) { return []; }
  }

  async function flushOfflineSets() {
    const q = getOfflineQueue();
    if (!q.length) return;
    const rem = [];
    let synced = 0;
    for (const item of q) {
      try {
        await host.api("/api/p/palestra/sets", { method: "POST", body: JSON.stringify(item) });
        synced++;
      } catch (_) {
        rem.push(item);
      }
    }
    localStorage.setItem(OFFLINE_SETS_KEY, JSON.stringify(rem));
    if (synced > 0) host.toast(`Sincronizzate ${synced} serie palestra offline`);
  }

  function muscleStyleForMap(mId, planMap = null) {
    if (planMap) {
      const pSets = (planMap.primary_sets && planMap.primary_sets[mId]) || 0;
      const sSets = (planMap.secondary_sets && planMap.secondary_sets[mId]) || 0;
      if (pSets > 0) return { fill: "var(--accent)", stroke: "var(--accent)", dash: "" };
      if (sSets > 0) return { fill: "var(--accent-soft)", stroke: "var(--accent)", dash: "4 2" };
      return { fill: "var(--bg-elevated)", stroke: "var(--line-strong)", dash: "" };
    }
    const rec = (st.catalog && st.catalog.stats && st.catalog.stats.recovery && st.catalog.stats.recovery[mId]) || "riposato";
    if (st.selectedMuscle === mId) return { fill: "var(--accent)", stroke: "var(--accent)", dash: "" };
    if (rec === "affaticato") return { fill: "rgba(166,51,45,0.45)", stroke: "var(--line-strong)", dash: "" };
    if (rec === "recupero") return { fill: "rgba(194,152,43,0.45)", stroke: "var(--line-strong)", dash: "" };
    return { fill: "var(--bg-elevated)", stroke: "var(--line-strong)", dash: "" };
  }

  function bodySvg(side, planMap = null, maxWidth = 230) {
    const mRect = (m, x, y, w, h) => {
      const sty = muscleStyleForMap(m, planMap);
      return `<rect data-muscle="${m}" x="${x}" y="${y}" width="${w}" height="${h}" rx="3" fill="${sty.fill}" stroke="${sty.stroke}" ${sty.dash ? `stroke-dasharray="${sty.dash}"` : ""}/>`;
    };
    if (side === "front") {
      return `
        <svg viewBox="0 0 220 340" style="width:100%;max-width:${maxWidth}px;margin:0 auto;display:block;">
          <circle cx="110" cy="28" r="18" fill="var(--bg-elevated)" stroke="var(--line-strong)" stroke-width="2"/>
          ${mRect("spalle", 48, 54, 32, 26)}${mRect("spalle", 140, 54, 32, 26)}
          ${mRect("petto", 80, 56, 60, 38)}
          ${mRect("bicipiti", 44, 84, 24, 44)}${mRect("bicipiti", 152, 84, 24, 44)}
          ${mRect("avambracci", 38, 132, 22, 46)}${mRect("avambracci", 160, 132, 22, 46)}
          ${mRect("addome", 84, 98, 52, 68)}
          ${mRect("quadricipiti", 74, 174, 32, 84)}${mRect("quadricipiti", 114, 174, 32, 84)}
          ${mRect("polpacci", 78, 264, 24, 60)}${mRect("polpacci", 118, 264, 24, 60)}
        </svg>`;
    }
    return `
      <svg viewBox="0 0 220 340" style="width:100%;max-width:${maxWidth}px;margin:0 auto;display:block;">
        <circle cx="110" cy="28" r="18" fill="var(--bg-elevated)" stroke="var(--line-strong)" stroke-width="2"/>
        ${mRect("spalle", 48, 54, 32, 26)}${mRect("spalle", 140, 54, 32, 26)}
        ${mRect("dorsali", 76, 56, 68, 58)}
        ${mRect("tricipiti", 44, 84, 24, 46)}${mRect("tricipiti", 152, 84, 24, 46)}
        ${mRect("lombari", 84, 118, 52, 36)}
        ${mRect("glutei", 74, 158, 72, 40)}
        ${mRect("femorali", 74, 202, 32, 58)}${mRect("femorali", 114, 202, 32, 58)}
        ${mRect("polpacci", 78, 264, 24, 60)}${mRect("polpacci", 118, 264, 24, 60)}
      </svg>`;
  }

  function renderPlanMuscleMap(planMap) {
    const prim = Object.entries((planMap && planMap.primary_sets) || {});
    const sec = Object.entries((planMap && planMap.secondary_sets) || {});
    return `
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;align-items:center;">
        <div><div class="muted" style="text-align:center;font-size:10px;text-transform:uppercase;">Fronte</div>${bodySvg("front", planMap, 150)}</div>
        <div><div class="muted" style="text-align:center;font-size:10px;text-transform:uppercase;">Retro</div>${bodySvg("back", planMap, 150)}</div>
      </div>
      <div class="card-badges" style="margin-top:8px;justify-content:center;">
        ${prim.map(([m, s]) => `<span class="badge utile">${esc(m)}: ${s} serie</span>`).join("")}
        ${sec.filter(([m]) => !(planMap.primary_sets && planMap.primary_sets[m])).map(([m, s]) => `<span class="badge">${esc(m)} (sec): ${s}</span>`).join("")}
      </div>
      <div class="muted" style="text-align:center;margin-top:4px;font-size:11px;">Rosso pieno: primario · Tratteggiato: secondario</div>
    `;
  }

  function renderProgressionSvg(prog) {
    if (!prog || !prog.length) return `<div class="muted">Registra almeno 1 serie per vedere la progressione e1RM.</div>`;
    const vals = prog.map((p) => Number(p.best_e1rm || 0));
    const minV = Math.min(...vals);
    const maxV = Math.max(minV + 1, ...vals);
    const step = prog.length > 1 ? 230 / (prog.length - 1) : 0;
    const pts = prog.map((p, i) => {
      const x = 18 + i * step;
      const y = 76 - Math.round(((Number(p.best_e1rm) - minV) / (maxV - minV)) * 56);
      return { x, y, p };
    });
    const poly = pts.map((pt) => `${pt.x},${pt.y}`).join(" ");
    return `
      <svg class="svg-chart" viewBox="0 0 266 96">
        <line x1="16" y1="80" x2="254" y2="80" stroke="var(--line-strong)" stroke-width="1"/>
        <polyline fill="none" stroke="var(--accent)" stroke-width="2.4" points="${poly}"/>
        ${pts.map((pt) => `<circle cx="${pt.x}" cy="${pt.y}" r="3.5" fill="var(--accent)"/><text x="${pt.x}" y="${pt.y - 7}" text-anchor="middle" fill="var(--text)" font-size="9" style="font-variant-numeric:tabular-nums;">${pt.p.best_e1rm}</text>`).join("")}
      </svg>`;
  }

  function renderVolumeBarsSvg(volMap) {
    const entries = Object.entries(volMap || {});
    if (!entries.length) return `<div class="muted">Nessun volume registrato negli ultimi 7 giorni.</div>`;
    const maxV = Math.max(1, ...entries.map(([, v]) => Number(v.volume_kg || v.sets || 1)));
    const rows = entries.map(([m, v], i) => {
      const y = i * 24 + 4;
      const metric = Number(v.volume_kg || 0);
      const val = metric > 0 ? metric : Number(v.sets || 0);
      const w = Math.max(4, Math.round((val / maxV) * 125));
      const lbl = metric > 0 ? `${Math.round(metric)} kg (${v.sets}s)` : `${v.sets} serie`;
      return `
        <text x="0" y="${y + 11}" fill="var(--text-muted)" font-size="11">${esc(m)}</text>
        <rect x="86" y="${y}" width="${w}" height="12" rx="1" fill="var(--accent)"/>
        <text x="${92 + w}" y="${y + 11}" fill="var(--text)" font-size="10" style="font-variant-numeric:tabular-nums;">${lbl}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 280 ${entries.length * 24 + 6}">${rows}</svg>`;
  }

  function renderBodyWeightSvg(metrics) {
    if (!metrics || !metrics.length) return `<div class="muted">Nessun peso corporeo registrato.</div>`;
    const vals = metrics.map((m) => Number(m.weight_kg));
    const minV = Math.min(...vals) - 0.5;
    const maxV = Math.max(...vals) + 0.5;
    const step = metrics.length > 1 ? 225 / (metrics.length - 1) : 0;
    const pts = metrics.map((m, i) => ({
      x: 18 + i * step,
      y: 66 - Math.round(((Number(m.weight_kg) - minV) / Math.max(0.5, maxV - minV)) * 46),
      w: m.weight_kg,
    }));
    return `
      <svg class="svg-chart" viewBox="0 0 264 82">
        <line x1="16" y1="70" x2="250" y2="70" stroke="var(--line-strong)" stroke-width="1"/>
        <polyline fill="none" stroke="var(--accent)" stroke-width="2.2" points="${pts.map((p) => `${p.x},${p.y}`).join(" ")}"/>
        ${pts.map((p) => `<circle cx="${p.x}" cy="${p.y}" r="3" fill="var(--accent)"/><text x="${p.x}" y="${p.y - 6}" text-anchor="middle" fill="var(--text)" font-size="9">${p.w}</text>`).join("")}
      </svg>`;
  }

  async function fetchCatalog() {
    await flushOfflineSets();
    try {
      const [data, plansRes, anRes, dietRes] = await Promise.all([
        host.api(`/api/p/palestra/catalog?env=${encodeURIComponent(st.env)}`),
        host.api("/api/p/palestra/plans").catch(() => ({ plans: [] })),
        host.api(`/api/p/palestra/analytics${st.selectedAnalyticsExId ? `?exercise_id=${encodeURIComponent(st.selectedAnalyticsExId)}` : ""}`).catch(() => null),
        host.api(`/api/p/palestra/diet?day_type=${encodeURIComponent(st.dietDayType)}`).catch(() => null),
      ]);
      st.catalog = data;
      st.allEnvExercises = data.exercises || [];
      st.plans = plansRes.plans || [];
      if (st.selectedPlanId && !st.plans.some((p) => p.id === st.selectedPlanId)) {
        st.selectedPlanId = null;
      }
      if (!st.selectedPlanId && st.plans.length) {
        st.selectedPlanId = st.plans[0].id;
        localStorage.setItem("mai_pal_active_plan_id", st.selectedPlanId);
      }
      st.analytics = anRes;
      if (anRes && anRes.selected_exercise_id) st.selectedAnalyticsExId = anRes.selected_exercise_id;
      st.diet = dietRes;
      if (dietRes && dietRes.day_type) st.dietDayType = dietRes.day_type;
      localStorage.setItem(`${CACHE_KEY}_${st.env}`, JSON.stringify(data));
    } catch (_) {
      const cached = localStorage.getItem(`${CACHE_KEY}_${st.env}`);
      if (cached) {
        st.catalog = JSON.parse(cached);
        st.allEnvExercises = st.catalog.exercises || [];
        host.toast("Modalità offline: catalogo palestra in cache");
      }
    }
  }

  function exercisesForMuscle(muscleId) {
    const out = [];
    for (const ex of st.allEnvExercises) {
      if (ex.primary_muscle_id === muscleId) out.push({ ...ex, match_role: "primario" });
      else if ((ex.secondary_muscles || []).includes(muscleId)) out.push({ ...ex, match_role: "secondario" });
    }
    out.sort((a, b) => (a.match_role === "primario" ? 0 : 1) - (b.match_role === "primario" ? 0 : 1) || a.name_it.localeCompare(b.name_it));
    return out;
  }

  async function logSet(exerciseId, exerciseName, repsVal = null, weightVal = null) {
    const exObj = st.allEnvExercises.find((x) => x.id === exerciseId);
    const defW = exObj && exObj.last_weight_kg ? String(exObj.last_weight_kg) : "0";
    const reps = repsVal != null ? repsVal : prompt(`Ripetizioni per ${exerciseName}:`, "10");
    if (!reps) return;
    const wLabel = exObj && exObj.requires_weight ? "Peso (kg):" : "Zavorra (kg, 0 se corpo libero):";
    const weight = weightVal != null ? weightVal : (prompt(wLabel, defW) || "0");
    const payload = { exercise_id: exerciseId, reps: Number(reps), weight_kg: Number(weight), env: st.env };
    try {
      await host.api("/api/p/palestra/sets", { method: "POST", body: JSON.stringify(payload) });
      host.toast(`Serie salvata (${reps} × ${weight} kg)`);
      await fetchCatalog();
      renderView();
    } catch (_) {
      const q = getOfflineQueue();
      q.push(payload);
      localStorage.setItem(OFFLINE_SETS_KEY, JSON.stringify(q));
      host.toast("Serie salvata offline — partirà al ritorno del PC");
      renderView();
    }
  }

  function envSelectorHtml(cat) {
    const ownedSet = new Set(cat.user_equipment || []);
    const homeEq = (cat.equipment || []).filter((e) => e.context === "casa");
    return `
      <div class="panel">
        <div class="energy-switch" style="margin-top:0;">
          ${[["palestra", "Palestra"], ["corpo_libero", "Corpo libero"], ["casa", "Casa"]].map(([k, lbl]) =>
            `<button class="energy-btn ${st.env === k ? "active" : ""}" data-pal-env="${k}">${lbl}</button>`
          ).join("")}
        </div>
        ${st.env === "casa" ? `
          <div style="margin-top:10px;padding:8px 10px;border-radius:var(--radius);background:var(--bg-elevated);">
            <div class="muted" style="margin-bottom:6px;">Attrezzatura posseduta a casa:</div>
            <div style="display:flex;flex-wrap:wrap;gap:8px;">
              ${homeEq.map((e) => `<label style="font-size:12px;display:flex;gap:4px;align-items:center;"><input type="checkbox" data-eq-id="${esc(e.id)}" ${ownedSet.has(e.id) ? "checked" : ""}> ${esc(e.name_it)}</label>`).join("")}
            </div>
          </div>` : ""}
      </div>`;
  }

  function bindEnvEvents() {
    container.querySelectorAll("[data-pal-env]").forEach((b) => {
      b.addEventListener("click", async () => {
        st.env = b.dataset.palEnv;
        localStorage.setItem("mai_pal_env", st.env);
        await fetchCatalog();
        renderView();
      });
    });
    container.querySelectorAll("[data-eq-id]").forEach((cb) => {
      cb.addEventListener("change", async () => {
        const owned = [...container.querySelectorAll("[data-eq-id]:checked")].map((x) => x.dataset.eqId);
        await host.api("/api/p/palestra/equipment", { method: "POST", body: JSON.stringify({ owned }) });
        await fetchCatalog();
        renderView();
      });
    });
  }

  function renderExerciseItem(ex) {
    return `
      <div class="list-item" style="display:flex;gap:12px;align-items:flex-start;">
        <div style="cursor:pointer;" data-open-ex="${esc(ex.id)}">
          ${renderExerciseDiagram(ex, { compact: true })}
        </div>
        <div style="flex:1;min-width:0;">
          <div class="card-badges" style="margin-bottom:3px;">
            ${ex.match_role ? `<span class="badge ${ex.match_role === "primario" ? "ok" : "utile"}">${esc(ex.match_role)}</span>` : `<span class="badge utile">${esc(ex.primary_muscle_id)}</span>`}
            <span class="badge">${esc(ex.difficulty)}</span>
            ${ex.requires_weight ? `<span class="badge">${ex.last_weight_kg ? `${ex.last_weight_kg} kg` : "Con peso"}</span>` : ""}
          </div>
          <strong style="cursor:pointer;" data-open-ex="${esc(ex.id)}">${esc(ex.name_it)}</strong>
          <div class="muted" style="margin:3px 0;">${esc(ex.instructions_it)}</div>
          <div class="row" style="margin-top:6px;">
            <button class="btn sm" data-open-ex="${esc(ex.id)}">Scheda &amp; Movimento</button>
            <button class="btn sm ok" data-log-ex="${esc(ex.id)}" data-log-name="${esc(ex.name_it)}">+ Serie</button>
          </div>
        </div>
      </div>`;
  }

  function renderExerciseDetail(ex) {
    container.innerHTML = `
      <div class="panel">
        <button id="closeExDetail" class="btn sm ghost" style="margin-bottom:10px;">← Torna alla lista</button>
        <div class="card-badges" style="margin-bottom:6px;">
          <span class="badge ok">${esc(ex.primary_muscle_id)}</span>
          ${(ex.secondary_muscles || []).map((m) => `<span class="badge utile">${esc(m)}</span>`).join("")}
          <span class="badge">${esc(ex.difficulty)}</span>
        </div>
        <h2 class="card-title" style="margin-bottom:10px;">${esc(ex.name_it)}</h2>

        <div class="subapp-grid-2">
          <div>
            ${renderExerciseDiagram(ex, { mode: "loop", compact: false })}
            <div class="muted" style="margin-top:6px;text-align:center;">
              Pattern: <code>${esc(ex.movement_pattern || "-")}</code> · Attrezzatura: ${(ex.equipment_required || []).map(esc).join(", ")}
            </div>
          </div>
          <div style="display:grid;gap:10px;">
            <div class="panel" style="margin:0;background:var(--bg-elevated);">
              <h3>Esecuzione</h3>
              <div style="font-size:14px;line-height:1.5;color:var(--text);">${esc(ex.instructions_it)}</div>
            </div>
            <div class="panel" style="margin:0;background:var(--bg-elevated);">
              <h3>Cue tecnici</h3>
              <div style="font-size:13px;color:var(--ok);">${esc(ex.cues_it)}</div>
            </div>
            <div class="panel" style="margin:0;background:var(--bg-elevated);">
              <h3>Errori comuni</h3>
              <div style="font-size:13px;color:var(--warn);">${esc(ex.common_mistakes_it)}</div>
            </div>
            <div class="row" style="margin:0;">
              <input id="detReps" type="text" value="10" placeholder="Reps" style="max-width:90px;">
              <input id="detWeight" type="text" value="${ex.last_weight_kg || 0}" placeholder="${ex.requires_weight ? "Peso (kg)" : "Zavorra (kg)"}">
              <button id="detailLogSetBtn" class="btn sm ok" style="flex:0 0 110px;">+ Salva serie</button>
            </div>
          </div>
        </div>
      </div>`;
    bindDiagramControls(container);
    container.querySelector("#closeExDetail").addEventListener("click", () => { st.openExerciseId = null; renderView(); });
    container.querySelector("#detailLogSetBtn").addEventListener("click", () => {
      logSet(ex.id, ex.name_it, container.querySelector("#detReps").value, container.querySelector("#detWeight").value);
    });
  }

  function bindExerciseActions() {
    container.querySelectorAll("[data-open-ex]").forEach((el) => {
      el.addEventListener("click", () => { st.openExerciseId = el.dataset.openEx; renderView(); window.scrollTo(0, 0); });
    });
    container.querySelectorAll("[data-log-ex]").forEach((b) => {
      b.addEventListener("click", () => logSet(b.dataset.logEx, b.dataset.logName));
    });
  }

  function renderView() {
    const cat = st.catalog;
    if (!cat) {
      container.innerHTML = `<div class="panel"><div class="muted">Caricamento catalogo palestra…</div></div>`;
      return;
    }
    if (st.openExerciseId) {
      const ex = st.allEnvExercises.find((x) => x.id === st.openExerciseId);
      if (ex) { renderExerciseDetail(ex); return; }
      st.openExerciseId = null;
    }

    const muscles = cat.muscles || [];
    const equipment = cat.equipment || [];
    const muscleExercises = exercisesForMuscle(st.selectedMuscle);

    if (st.tab === "mappa") {
      container.innerHTML = `
        ${envSelectorHtml(cat)}
        <div class="subapp-grid-2">
          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <strong style="font-size:14px;">Mappa muscoli (${esc(st.selectedMuscle)})</strong>
              <div style="display:flex;gap:6px;">
                <button class="mini-chip ${st.side === "front" ? "active" : ""}" data-side="front">Fronte</button>
                <button class="mini-chip ${st.side === "back" ? "active" : ""}" data-side="back">Retro</button>
              </div>
            </div>
            ${bodySvg(st.side)}
            <div class="muted" style="text-align:center;margin-top:6px;">Rosso: selezionato · Ambra: lavorato ultime 48h</div>
          </div>
          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <h3 style="margin:0;">${esc(st.selectedMuscle)} (${muscleExercises.length})</h3>
              <button class="btn sm primary" id="goExBtn">Catalogo →</button>
            </div>
            <div style="margin-top:8px;">
              ${muscleExercises.length ? muscleExercises.slice(0, 6).map(renderExerciseItem).join("") : `<div class="muted">Nessun esercizio compatibile.</div>`}
            </div>
          </div>
        </div>`;
      bindEnvEvents();
      container.querySelectorAll("[data-side]").forEach((b) => b.addEventListener("click", () => { st.side = b.dataset.side; renderView(); }));
      container.querySelectorAll("[data-muscle]").forEach((el) => {
        el.style.cursor = "pointer";
        el.addEventListener("click", () => { st.selectedMuscle = el.getAttribute("data-muscle"); renderView(); });
      });
      container.querySelector("#goExBtn").addEventListener("click", () => { st.exMuscleFilter = st.selectedMuscle; setTab("esercizi", false); });
      bindExerciseActions();
      return;
    }

    if (st.tab === "esercizi") {
      const q = st.search.trim().toLowerCase();
      let list = st.exMuscleFilter === "tutti" ? st.allEnvExercises : exercisesForMuscle(st.exMuscleFilter);
      if (st.exEquipFilter !== "tutte") list = list.filter((x) => (x.equipment_required || []).includes(st.exEquipFilter));
      if (st.exDiffFilter !== "tutte") list = list.filter((x) => x.difficulty === st.exDiffFilter);
      if (q) list = list.filter((x) => `${x.name_it} ${x.instructions_it} ${x.cues_it} ${x.primary_muscle_id}`.toLowerCase().includes(q));

      container.innerHTML = `
        ${envSelectorHtml(cat)}
        <div class="panel">
          <h3>Catalogo esercizi (${list.length} / ${st.allEnvExercises.length})</h3>
          <div class="chip-tabs" style="margin-top:6px;">
            <button class="chip-tab ${st.exMuscleFilter === "tutti" ? "active" : ""}" data-mchip="tutti">Tutti</button>
            ${muscles.map((m) => `<button class="chip-tab ${st.exMuscleFilter === m.id ? "active" : ""}" data-mchip="${esc(m.id)}">${esc(m.name_it)}</button>`).join("")}
          </div>
          <div class="row" style="margin-bottom:10px;">
            <input id="palSearch" type="text" placeholder="Cerca esercizio…" value="${esc(st.search)}">
            <select id="palEqFilter" style="max-width:155px;">
              <option value="tutte">Attrezzo: tutti</option>
              ${equipment.map((e) => `<option value="${esc(e.id)}" ${st.exEquipFilter === e.id ? "selected" : ""}>${esc(e.name_it)}</option>`).join("")}
            </select>
            <select id="palDiffFilter" style="max-width:130px;">
              <option value="tutte">Difficoltà: tutte</option>
              <option value="base" ${st.exDiffFilter === "base" ? "selected" : ""}>Base</option>
              <option value="intermedio" ${st.exDiffFilter === "intermedio" ? "selected" : ""}>Intermedio</option>
              <option value="avanzato" ${st.exDiffFilter === "avanzato" ? "selected" : ""}>Avanzato</option>
            </select>
          </div>
          ${list.length ? list.map(renderExerciseItem).join("") : `<div class="muted">Nessun esercizio trovato.</div>`}
        </div>`;
      bindEnvEvents();
      container.querySelectorAll("[data-mchip]").forEach((b) => b.addEventListener("click", () => { st.exMuscleFilter = b.dataset.mchip; renderView(); }));
      container.querySelector("#palSearch").addEventListener("input", (e) => { st.search = e.target.value; renderView(); });
      container.querySelector("#palEqFilter").addEventListener("change", (e) => { st.exEquipFilter = e.target.value; renderView(); });
      container.querySelector("#palDiffFilter").addEventListener("change", (e) => { st.exDiffFilter = e.target.value; renderView(); });
      bindExerciseActions();
      return;
    }

    if (st.tab === "log") {
      const offlinePending = getOfflineQueue().length;
      const logPool = st.allEnvExercises;
      const pq = st.planSearch.trim().toLowerCase();
      const filteredPlans = pq
        ? st.plans.filter((p) => {
            const mus = Object.keys((p.muscle_map && p.muscle_map.primary_sets) || {}).join(" ");
            return `${p.title} ${mus}`.toLowerCase().includes(pq);
          })
        : st.plans;
      const curPlan = st.plans.find((p) => p.id === st.selectedPlanId) || filteredPlans[0] || null;
      const an = st.analytics || {};

      const renderPlanCard = (p) => {
        const isAct = curPlan && curPlan.id === p.id;
        const totSets = (p.items || []).reduce((acc, x) => acc + Number(x.sets || 3), 0);
        const estMin = Math.max(15, totSets * 3);
        const topMus = Object.entries((p.muscle_map && p.muscle_map.primary_sets) || {})
          .sort((a, b) => b[1] - a[1])
          .slice(0, 3)
          .map(([m]) => m.toUpperCase());
        return `
          <div class="plugin-card" data-sel-plan="${esc(p.id)}" style="padding:12px;${isAct ? "border-color:var(--accent);background:var(--accent-soft);" : ""}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong>${esc(p.title)}</strong>
              ${isAct ? `<span class="badge danger">ATTIVA</span>` : ""}
            </div>
            <div class="muted" style="font-variant-numeric:tabular-nums;">${(p.items || []).length} esercizi · ${totSets} serie · ~${estMin} min</div>
            <div class="muted" style="font-family:var(--font-mono);font-size:10px;color:var(--accent-text);">${topMus.length ? topMus.join(" · ") : "VUOTA"}</div>
            <div class="muted" style="font-size:10px;">Agg. ${esc(String(p.updated_at || "").slice(0, 10))}</div>
          </div>`;
      };

      container.innerHTML = `
        <div class="panel">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <h3 style="margin:0;">Le tue Schede (${st.plans.length})</h3>
            <button id="newPlanBtn" class="btn sm primary">+ Nuova scheda</button>
          </div>
          ${st.plans.length > 2 ? `<input id="planSearchInp" type="text" placeholder="Filtra schede per nome o muscolo…" value="${esc(st.planSearch)}" style="margin-top:8px;">` : ""}
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:10px;margin-top:10px;">
            ${filteredPlans.length ? filteredPlans.map(renderPlanCard).join("") : `<div class="muted">Crea una scheda o salvane una dal Coach IA.</div>`}
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            ${curPlan ? `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
                <h3 style="margin:0;">${esc(curPlan.title)}</h3>
                <div style="display:flex;gap:5px;flex-wrap:wrap;">
                  <button id="planStartBtn" class="btn sm primary">▶ Avvia</button>
                  <button id="planDupBtn" class="btn sm">Duplica</button>
                  <button id="planRenBtn" class="btn sm">Rinomina</button>
                  <button id="planDelBtn" class="btn sm danger">Elimina</button>
                </div>
              </div>
              ${renderPlanMuscleMap(curPlan.muscle_map)}
              <div style="margin-top:10px;border-top:var(--border);padding-top:8px;">
                ${(curPlan.items || []).map((it, idx) => `
                  <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 0;">
                    <div>
                      <strong>${esc(it.name_it)}</strong>
                      <span class="muted">${it.sets}×${esc(it.reps)} ${it.requires_weight ? `· ${it.target_weight_kg || 0} kg` : "(corpo libero)"}</span>
                    </div>
                    <div style="display:flex;gap:4px;">
                      <button class="btn sm ok" data-plan-log="${esc(it.exercise_id)}" data-plan-name="${esc(it.name_it)}" data-plan-w="${it.target_weight_kg || 0}">+ Serie</button>
                      <button class="btn sm danger" data-plan-rem="${idx}">×</button>
                    </div>
                  </div>`).join("") || `<div class="muted">Nessun esercizio in questa scheda. Aggiungilo qui sotto.</div>`}
              </div>
              <div class="row" style="margin-top:8px;">
                <select id="planAddExSel">
                  ${logPool.map((e) => `<option value="${esc(e.id)}">${esc(e.name_it)} (${esc(e.primary_muscle_id)})</option>`).join("")}
                </select>
                <button id="planAddExBtn" class="btn sm" style="flex:0 0 96px;">+ Esercizio</button>
              </div>` : `<div class="muted">Seleziona o crea una scheda sopra per vedere la mappa muscoli e gli esercizi.</div>`}
          </div>

          <div class="panel" id="quickLogBox">
            <h3>Registra serie rapida</h3>
            <select id="logExSel">
              ${logPool.map((ex) => `<option value="${esc(ex.id)}" data-reqw="${ex.requires_weight ? "1" : "0"}" data-lastw="${ex.last_weight_kg || 0}">${esc(ex.name_it)} (${esc(ex.primary_muscle_id)})</option>`).join("")}
            </select>
            <div class="row">
              <input id="logReps" type="text" placeholder="Ripetizioni" value="10">
              <input id="logWeight" type="text" placeholder="Peso (kg)" value="${(logPool[0] && logPool[0].last_weight_kg) || 0}">
            </div>
            <div id="logWeightHint" class="muted" style="margin-top:4px;">${logPool[0] && logPool[0].requires_weight ? "Peso (kg) precompilato dall'ultima sessione." : "Zavorra (kg) opzionale (0 = corpo libero)."}</div>
            <button id="logSubmitBtn" class="btn sm ok block" style="margin-top:8px;">+ Salva serie</button>
            ${offlinePending ? `<div class="muted" style="color:var(--warn);margin-top:8px;">${offlinePending} serie in coda offline.</div>` : ""}
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <h3 style="margin:0;">Progressione e1RM</h3>
              ${an.selected_stall ? `<span class="badge danger">STALLO (3 sessioni)</span>` : ""}
            </div>
            ${(an.logged_exercises || []).length ? `
              <select id="anExSel" style="margin:8px 0;">
                ${an.logged_exercises.map((e) => `<option value="${esc(e.id)}" ${e.id === an.selected_exercise_id ? "selected" : ""}>${esc(e.name)}</option>`).join("")}
              </select>` : ""}
            ${renderProgressionSvg(an.progression)}
          </div>

          <div class="panel">
            <h3>Volume 7 giorni (kg) &amp; PR</h3>
            ${renderVolumeBarsSvg(an.weekly_volume_by_muscle)}
            ${(an.prs || []).length ? `
              <div style="margin-top:10px;border-top:var(--border);padding-top:8px;">
                <div class="muted" style="font-weight:700;margin-bottom:4px;">RECORD PERSONALI (PR)</div>
                ${an.prs.slice(0, 6).map((p) => `
                  <div style="display:flex;justify-content:space-between;font-size:12px;padding:3px 0;font-variant-numeric:tabular-nums;">
                    <span>${esc(p.name)} ${p.stall ? `<span class="badge danger">Stallo</span>` : ""}</span>
                    <span><b>${p.max_weight_kg} kg</b> · e1RM ${p.best_e1rm}</span>
                  </div>`).join("")}
              </div>` : ""}
          </div>

          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <h3 style="margin:0;">Bilanciamento Spinta/Tirata &amp; Upper/Lower</h3>
              <div style="display:flex;gap:4px;">
                <button class="btn sm ${st.balDays !== 30 ? "primary" : "ghost"}" id="palBal7Btn">7gg</button>
                <button class="btn sm ${st.balDays === 30 ? "primary" : "ghost"}" id="palBal30Btn">30gg</button>
              </div>
            </div>
            ${(() => {
              const b = (st.balDays === 30 ? an.balance_30d : an.balance_7d) || {};
              const ppMax = Math.max(1, b.push_vol || 0, b.pull_vol || 0);
              const ulMax = Math.max(1, b.upper_vol || 0, b.lower_vol || 0);
              return `
                <div style="font-size:12px;font-variant-numeric:tabular-nums;margin-bottom:8px;">
                  <div style="display:flex;justify-content:space-between;margin-bottom:2px;">
                    <span>Spinta (${b.push_vol || 0} kg) vs Tirata (${b.pull_vol || 0} kg)</span>
                    ${b.push_pull_alert ? `<span style="color:var(--accent-text);font-weight:700;">Δ ${b.push_pull_imbalance_pct}%</span>` : `<span class="muted">Δ ${b.push_pull_imbalance_pct || 0}%</span>`}
                  </div>
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
                    <div style="height:8px;background:var(--bg-elevated);display:flex;justify-content:flex-end;"><div style="height:100%;width:${Math.round(((b.push_vol || 0)/ppMax)*100)}%;background:${b.push_pull_alert ? "var(--accent)" : "var(--text-muted)"};"></div></div>
                    <div style="height:8px;background:var(--bg-elevated);"><div style="height:100%;width:${Math.round(((b.pull_vol || 0)/ppMax)*100)}%;background:${b.push_pull_alert ? "var(--accent)" : "var(--accent)"};"></div></div>
                  </div>
                </div>
                <div style="font-size:12px;font-variant-numeric:tabular-nums;">
                  <div style="display:flex;justify-content:space-between;margin-bottom:2px;">
                    <span>Upper (${b.upper_vol || 0} kg) vs Lower (${b.lower_vol || 0} kg)</span>
                    ${b.upper_lower_alert ? `<span style="color:var(--accent-text);font-weight:700;">Δ ${b.upper_lower_imbalance_pct}%</span>` : `<span class="muted">Δ ${b.upper_lower_imbalance_pct || 0}%</span>`}
                  </div>
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
                    <div style="height:8px;background:var(--bg-elevated);display:flex;justify-content:flex-end;"><div style="height:100%;width:${Math.round(((b.upper_vol || 0)/ulMax)*100)}%;background:${b.upper_lower_alert ? "var(--accent)" : "var(--text-muted)"};"></div></div>
                    <div style="height:8px;background:var(--bg-elevated);"><div style="height:100%;width:${Math.round(((b.lower_vol || 0)/ulMax)*100)}%;background:${b.upper_lower_alert ? "var(--accent)" : "var(--accent)"};"></div></div>
                  </div>
                </div>`;
            })()}
          </div>

          <div class="panel">
            <h3>Peso corporeo vs Kcal/giorno (MA 7gg)</h3>
            ${(() => {
              const wk = (an.weight_vs_kcal || []).filter((x) => x.weight_ma7 !== null || x.kcal_ma7 !== null);
              if (!wk.length) return `<div class="muted" style="font-size:12px;">Registra pesate e pasti in Dieta per vedere la correlazione.</div>`;
              const ws = wk.map((x) => x.weight_ma7).filter((v) => v !== null);
              const ks = wk.map((x) => x.kcal_ma7).filter((v) => v !== null);
              const wMin = ws.length ? Math.min(...ws) - 0.5 : 0, wMax = ws.length ? Math.max(...ws) + 0.5 : 1;
              const kMin = ks.length ? Math.min(...ks) - 100 : 0, kMax = ks.length ? Math.max(...ks) + 100 : 1;
              const step = wk.length > 1 ? 248 / (wk.length - 1) : 0;
              const wPts = wk.map((x, i) => x.weight_ma7 !== null ? `${16 + i * step},${66 - Math.round(((x.weight_ma7 - wMin) / (wMax - wMin || 1)) * 50)}` : "").filter(Boolean).join(" ");
              const kPts = wk.map((x, i) => x.kcal_ma7 !== null ? `${16 + i * step},${66 - Math.round(((x.kcal_ma7 - kMin) / (kMax - kMin || 1)) * 50)}` : "").filter(Boolean).join(" ");
              return `<svg viewBox="0 0 280 80" style="width:100%;height:80px;display:block;">
                <line x1="14" y1="66" x2="266" y2="66" stroke="var(--line-strong)" stroke-width="1"/>
                ${wPts ? `<polyline fill="none" stroke="var(--accent)" stroke-width="2.2" points="${wPts}"/>` : ""}
                ${kPts ? `<polyline fill="none" stroke="var(--text-muted)" stroke-width="1.8" stroke-dasharray="4 2" points="${kPts}"/>` : ""}
                <text x="16" y="12" fill="var(--text-muted)" font-size="8">rosso: peso MA7 · tratteggiato: kcal MA7</text>
              </svg>`;
            })()}
          </div>
        </div>`;

      const b7 = container.querySelector("#palBal7Btn");
      const b30 = container.querySelector("#palBal30Btn");
      if (b7) b7.addEventListener("click", () => { st.balDays = 7; renderView(); });
      if (b30) b30.addEventListener("click", () => { st.balDays = 30; renderView(); });

      const selEl = container.querySelector("#logExSel");
      selEl.addEventListener("change", () => {
        const opt = selEl.options[selEl.selectedIndex];
        const reqW = opt.dataset.reqw === "1";
        container.querySelector("#logWeight").value = opt.dataset.lastw || "0";
        container.querySelector("#logWeight").placeholder = reqW ? "Peso (kg)" : "Zavorra (kg, opz.)";
        container.querySelector("#logWeightHint").textContent = reqW ? "Peso (kg) precompilato dall'ultima sessione." : "Zavorra (kg) opzionale (0 = corpo libero).";
      });
      container.querySelector("#logSubmitBtn").addEventListener("click", () => {
        const opt = selEl.options[selEl.selectedIndex];
        logSet(selEl.value, opt.textContent, container.querySelector("#logReps").value, container.querySelector("#logWeight").value);
      });

      const anSel = container.querySelector("#anExSel");
      if (anSel) {
        anSel.addEventListener("change", async (e) => {
          st.selectedAnalyticsExId = e.target.value;
          await fetchCatalog();
          renderView();
        });
      }

      const pSearch = container.querySelector("#planSearchInp");
      if (pSearch) pSearch.addEventListener("input", (e) => { st.planSearch = e.target.value; renderView(); });

      container.querySelector("#newPlanBtn").addEventListener("click", async () => {
        const title = prompt("Nome della nuova scheda (es. Upper Push / Full Body):", "Scheda A");
        if (!title) return;
        const res = await host.api("/api/p/palestra/plans", {
          method: "POST",
          body: JSON.stringify({ title, env: st.env, items: [] }),
        });
        st.selectedPlanId = res.plan.id;
        localStorage.setItem("mai_pal_active_plan_id", st.selectedPlanId);
        host.toast("Scheda creata");
        await fetchCatalog();
        renderView();
      });
      container.querySelectorAll("[data-sel-plan]").forEach((b) => {
        b.addEventListener("click", () => {
          st.selectedPlanId = b.dataset.selPlan;
          localStorage.setItem("mai_pal_active_plan_id", st.selectedPlanId);
          renderView();
        });
      });
      if (curPlan) {
        container.querySelector("#planStartBtn").addEventListener("click", () => {
          if (curPlan.items && curPlan.items.length) {
            selEl.value = curPlan.items[0].exercise_id;
            selEl.dispatchEvent(new Event("change"));
          }
          const qb = container.querySelector("#quickLogBox");
          if (qb) qb.scrollIntoView({ behavior: "smooth", block: "start" });
          host.toast(`Sessione avviata: ${curPlan.title}`);
        });
        container.querySelector("#planDupBtn").addEventListener("click", async () => {
          const res = await host.api("/api/p/palestra/plans", {
            method: "POST",
            body: JSON.stringify({
              title: `${curPlan.title} (copia)`,
              env: curPlan.env || st.env,
              items: (curPlan.items || []).map((x, i) => ({ item_order: i + 1, exercise_id: x.exercise_id, sets: x.sets, reps: x.reps, target_weight_kg: x.target_weight_kg })),
            }),
          });
          st.selectedPlanId = res.plan.id;
          localStorage.setItem("mai_pal_active_plan_id", st.selectedPlanId);
          host.toast("Scheda duplicata");
          await fetchCatalog();
          renderView();
        });
        container.querySelector("#planRenBtn").addEventListener("click", async () => {
          const nt = prompt("Nuovo nome scheda:", curPlan.title);
          if (!nt || !nt.trim()) return;
          await host.api(`/api/p/palestra/plans/${encodeURIComponent(curPlan.id)}`, { method: "PUT", body: JSON.stringify({ title: nt.trim() }) });
          host.toast("Scheda rinominata");
          await fetchCatalog();
          renderView();
        });
        container.querySelector("#planDelBtn").addEventListener("click", async () => {
          if (!confirm(`Eliminare la scheda "${curPlan.title}"?`)) return;
          await host.api(`/api/p/palestra/plans/${encodeURIComponent(curPlan.id)}`, { method: "DELETE" });
          st.selectedPlanId = null;
          localStorage.removeItem("mai_pal_active_plan_id");
          host.toast("Scheda eliminata");
          await fetchCatalog();
          renderView();
        });
        container.querySelector("#planAddExBtn").addEventListener("click", async () => {
          const eid = container.querySelector("#planAddExSel").value;
          const nextItems = [
            ...(curPlan.items || []).map((x, i) => ({ item_order: i + 1, exercise_id: x.exercise_id, sets: x.sets, reps: x.reps, target_weight_kg: x.target_weight_kg })),
            { item_order: (curPlan.items || []).length + 1, exercise_id: eid, sets: 3, reps: "8-12", target_weight_kg: 0 },
          ];
          await host.api(`/api/p/palestra/plans/${encodeURIComponent(curPlan.id)}`, { method: "PUT", body: JSON.stringify({ items: nextItems }) });
          await fetchCatalog();
          renderView();
        });
        container.querySelectorAll("[data-plan-rem]").forEach((b) => {
          b.addEventListener("click", async () => {
            const idx = Number(b.dataset.planRem);
            const nextItems = (curPlan.items || []).filter((_, i) => i !== idx).map((x, i) => ({ item_order: i + 1, exercise_id: x.exercise_id, sets: x.sets, reps: x.reps, target_weight_kg: x.target_weight_kg }));
            await host.api(`/api/p/palestra/plans/${encodeURIComponent(curPlan.id)}`, { method: "PUT", body: JSON.stringify({ items: nextItems }) });
            await fetchCatalog();
            renderView();
          });
        });
        container.querySelectorAll("[data-plan-log]").forEach((b) => {
          b.addEventListener("click", () => logSet(b.dataset.planLog, b.dataset.planName, null, null));
        });
      }
      return;
    }

    if (st.tab === "dieta") {
      const d = st.diet || { totals: {}, targets: {}, entries: [], body_metrics: [], cucina_available: false, cucina_recipes: [] };
      const tgt = (d.targets && d.targets[st.dietDayType]) || { kcal_target: 2200, protein_target: 150, carbs_target: 240, fat_target: 65 };
      const tot = d.totals || {};
      const bar = (lbl, val, max, unit) => {
        const pct = Math.min(100, Math.round((Number(val || 0) / Math.max(1, Number(max || 1))) * 100));
        return `
          <div style="margin-bottom:8px;">
            <div style="display:flex;justify-content:space-between;font-size:12px;font-variant-numeric:tabular-nums;">
              <span>${lbl}</span><span><b>${val || 0}</b> / ${max} ${unit} (${pct}%)</span>
            </div>
            <div style="height:6px;background:var(--bg-elevated);border:var(--border);margin-top:3px;">
              <div style="height:100%;width:${pct}%;background:var(--accent);"></div>
            </div>
          </div>`;
      };

      container.innerHTML = `
        <div class="subapp-grid-2">
          <div class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
              <h3 style="margin:0;">Dieta · ${esc(d.date || "")}</h3>
              <div style="display:flex;gap:4px;">
                <button class="mini-chip ${st.dietDayType === "on" ? "active" : ""}" data-dtype="on">Giorno ON</button>
                <button class="mini-chip ${st.dietDayType === "off" ? "active" : ""}" data-dtype="off">Giorno OFF</button>
              </div>
            </div>
            ${bar("Calorie", Math.round(tot.kcal || 0), tgt.kcal_target, "kcal")}
            ${bar("Proteine", tot.protein_g || 0, tgt.protein_target, "g")}
            ${bar("Carboidrati", tot.carbs_g || 0, tgt.carbs_target, "g")}
            ${bar("Grassi", tot.fat_g || 0, tgt.fat_target, "g")}
            <div class="badge utile" style="margin-top:4px;">Costo giornata: €${Number(tot.cost_eur || 0).toFixed(2)}</div>
          </div>

          <div class="panel">
            <h3>Aggiungi pasto</h3>
            ${d.cucina_available ? `
              <div class="muted" style="margin-bottom:4px;">Scegli dal ricettario Cucina (${(d.cucina_recipes || []).length} piatti):</div>
              <select id="dietCucSel">
                ${(d.cucina_recipes || []).map((r) => `<option value="${esc(r.id)}">${esc(r.title)} (${Math.round(r.kcal_per_serving || 0)} kcal · €${Number(r.cost_per_serving || 0).toFixed(2)})</option>`).join("")}
              </select>
              <div class="row">
                <select id="dietMealType" style="max-width:120px;">
                  ${["colazione", "pranzo", "cena", "snack"].map((m) => `<option value="${m}">${m}</option>`).join("")}
                </select>
                <input id="dietServ" type="text" value="1" placeholder="Porz." style="max-width:70px;">
                <label style="font-size:12px;display:flex;gap:4px;align-items:center;"><input id="dietScalePantry" type="checkbox"> Scala dispensa</label>
              </div>
              <button id="dietAddCucBtn" class="btn sm primary block" style="margin-top:8px;">✓ Segna come consumato</button>
              <div style="margin:10px 0;border-top:var(--border);"></div>` : `<div class="muted" style="margin-bottom:8px;">Plugin Cucina non attivo: inserimento manuale abilitato.</div>`}
            <div class="muted" style="margin-bottom:4px;">Oppure aggiungi manuale:</div>
            <input id="dietManTitle" type="text" placeholder="Nome pasto (es. Shaker whey + banana)">
            <div class="row">
              <input id="dietManKcal" type="text" placeholder="kcal">
              <input id="dietManP" type="text" placeholder="Prot g">
              <input id="dietManCost" type="text" placeholder="€">
              <button id="dietAddManBtn" class="btn sm ok" style="flex:0 0 88px;">+ Aggiungi</button>
            </div>
          </div>
        </div>

        <div class="subapp-grid-2">
          <div class="panel">
            <h3>Pasti di oggi (${(d.entries || []).length})</h3>
            ${(d.entries || []).map((e) => `
              <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <div>
                  <span class="badge">${esc(e.meal_type)}</span> <span class="badge">${esc(e.source)}</span>
                  <strong>${esc(e.title)} (${e.servings}p)</strong>
                  <span class="muted">${Math.round(e.kcal)} kcal · P ${e.protein_g}g · C ${e.carbs_g}g · G ${e.fat_g}g · €${Number(e.cost_eur || 0).toFixed(2)}</span>
                </div>
                <button class="btn sm danger" data-del-diet="${e.id}">×</button>
              </div>`).join("") || `<div class="muted">Nessun pasto registrato oggi.</div>`}
          </div>

          <div class="panel">
            <h3>Tracker Peso Corporeo (kg)</h3>
            ${renderBodyWeightSvg(d.body_metrics)}
            <div class="row" style="margin-top:8px;">
              <input id="bmWeight" type="text" placeholder="Peso kg (es. 74.5)">
              <input id="bmWaist" type="text" placeholder="Vita cm (opz.)">
              <button id="bmAddBtn" class="btn sm primary" style="flex:0 0 86px;">Salva</button>
            </div>
          </div>
        </div>`;

      container.querySelectorAll("[data-dtype]").forEach((b) => {
        b.addEventListener("click", async () => { st.dietDayType = b.dataset.dtype; await fetchCatalog(); renderView(); });
      });
      const addCuc = container.querySelector("#dietAddCucBtn");
      if (addCuc) {
        addCuc.addEventListener("click", async () => {
          const rid = container.querySelector("#dietCucSel").value;
          const res = await host.api("/api/p/palestra/diet/entries", {
            method: "POST",
            body: JSON.stringify({
              day_type: st.dietDayType,
              meal_type: container.querySelector("#dietMealType").value,
              recipe_id: rid,
              servings: Number(container.querySelector("#dietServ").value) || 1,
              scale_pantry: container.querySelector("#dietScalePantry").checked,
            }),
          });
          host.toast(res.pantry_scaled ? "Pasto salvato e dispensa scalata" : "Pasto registrato");
          await fetchCatalog();
          renderView();
        });
      }
      container.querySelector("#dietAddManBtn").addEventListener("click", async () => {
        const title = container.querySelector("#dietManTitle").value.trim();
        if (!title) return;
        await host.api("/api/p/palestra/diet/entries", {
          method: "POST",
          body: JSON.stringify({
            day_type: st.dietDayType,
            title,
            kcal: Number(container.querySelector("#dietManKcal").value) || 0,
            protein_g: Number(container.querySelector("#dietManP").value) || 0,
            cost_eur: Number(container.querySelector("#dietManCost").value) || 0,
          }),
        });
        host.toast("Pasto manuale salvato");
        await fetchCatalog();
        renderView();
      });
      container.querySelectorAll("[data-del-diet]").forEach((b) => {
        b.addEventListener("click", async () => {
          await host.api(`/api/p/palestra/diet/entries/${b.dataset.delDiet}`, { method: "DELETE" });
          await fetchCatalog();
          renderView();
        });
      });
      container.querySelector("#bmAddBtn").addEventListener("click", async () => {
        const w = Number(container.querySelector("#bmWeight").value);
        if (!w) return;
        await host.api("/api/p/palestra/diet/metrics", {
          method: "POST",
          body: JSON.stringify({ weight_kg: w, waist_cm: container.querySelector("#bmWaist").value || null }),
        });
        host.toast("Peso registrato");
        await fetchCatalog();
        renderView();
      });
      return;
    }

    // Tab "coach"
    container.innerHTML = `
      <div class="panel">
        <h3>Coach IA locale (RAG)</h3>
        <p class="muted" style="margin:0 0 10px 0;">Sceglie solo tra i ${st.allEnvExercises.length} esercizi reali del database compatibili con <b>${esc(st.env)}</b>.</p>
        <div class="row">
          <input id="coachPrompt" type="text" placeholder="Es. scheda 45 min petto/schiena, o alternativa spalla…">
          <button id="coachAskBtn" class="btn sm primary" style="flex:0 0 90px;">Chiedi</button>
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">
          <button class="mini-chip" data-cprompt="Crea una scheda da 45 minuti per ${esc(st.selectedMuscle)}">Scheda 45 min</button>
          <button class="mini-chip" data-cprompt="Sostituisci gli esercizi più pesanti per fastidio alla spalla">Varianti spalla</button>
          <button class="mini-chip" data-cprompt="Come progredire questa settimana se sono in stallo?">Sblocca stallo</button>
        </div>
        <div id="coachOut" style="margin-top:10px;"></div>
      </div>`;
    container.querySelectorAll("[data-cprompt]").forEach((b) => {
      b.addEventListener("click", () => { container.querySelector("#coachPrompt").value = b.dataset.cprompt; });
    });
    container.querySelector("#coachAskBtn").addEventListener("click", async () => {
      const p = container.querySelector("#coachPrompt").value.trim();
      if (!p) return;
      const out = container.querySelector("#coachOut");
      out.innerHTML = `<div class="muted">⏳ Elaborazione Coach RAG…</div>`;
      try {
        const res = await host.api("/api/p/palestra/coach", {
          method: "POST",
          body: JSON.stringify({ prompt: p, env: st.env, target_muscles: [st.selectedMuscle] }),
        });
        out.innerHTML = `
          <div class="example-box">
            <strong>${esc(res.note || "Proposta Coach")}</strong>
            ${(res.plan || []).map((x) => `\n• ${esc(x.name)} — ${x.sets}×${esc(x.reps)} (${esc(x.why)})`).join("")}
            ${(res.plan || []).length ? `<div style="margin-top:8px;"><button id="saveCoachPlanBtn" class="btn sm primary">+ Salva come Scheda</button></div>` : ""}
          </div>`;
        const saveBtn = out.querySelector("#saveCoachPlanBtn");
        if (saveBtn) {
          saveBtn.addEventListener("click", async () => {
            const created = await host.api("/api/p/palestra/plans", {
              method: "POST",
              body: JSON.stringify({
                title: `Coach: ${p.slice(0, 28)}`,
                env: st.env,
                source: "coach",
                items: (res.plan || []).map((x, i) => ({ item_order: i + 1, exercise_id: x.exercise_id, sets: x.sets, reps: x.reps })),
              }),
            });
            st.selectedPlanId = created.plan.id;
            host.toast("Scheda salvata! Aprila in Schede & Log");
            await fetchCatalog();
          });
        }
      } catch (e) {
        out.innerHTML = `<div class="muted" style="color:var(--danger);">${esc(e.message)}</div>`;
      }
    });
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "mappa";
    st.openExerciseId = null;
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    renderView();
    window.scrollTo(0, 0);
  }

  host.setHeaderAction(`<div style="display:flex;gap:6px;"><a class="btn sm primary" style="text-decoration:none;" href="/apps/palestra/">Studio ↗</a><a class="btn sm ghost" style="text-decoration:none;" href="/api/p/palestra/export.csv" target="_blank">⬇ CSV</a></div>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await fetchCatalog();
  renderView();
}
