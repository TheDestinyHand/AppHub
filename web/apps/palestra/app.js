// Palestra Pro — PWA standalone sopra lo stesso DB `data/plugins/palestra.db`
import { renderExerciseDiagram, bindDiagramControls } from "/plugins/palestra/diagrams.js";

const OFFLINE_SETS_KEY = "mai_palestra_offline_sets";
const ACTIVE_PLAN_KEY = "mai_palestra_active_plan_id";

const st = {
  tab: "live",
  env: "palestra",
  plans: [],
  activePlanId: localStorage.getItem(ACTIVE_PLAN_KEY) || "",
  liveIdx: 0,
  sessionSets: [],
  catalog: null,
  catMuscle: "",
  catSearch: "",
  catDiff: "",
  selectedExId: "",
  dietDate: new Date().toISOString().slice(0, 10),
  dietDayType: "on",
  dietData: null,
  cucinaRecipes: [],
  analytics: null,
  analyticsExId: "",
  coachResult: null,
  builderItems: [],
  showBuilder: false,
  timerSec: 0,
  timerRunning: false,
  timerInterval: null,
  wakeLock: null,
};

function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function toast(msg) {
  const t = $("toast");
  if (!t) return;
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._tid);
  t._tid = setTimeout(() => t.classList.remove("show"), 2600);
}

async function api(url, opts = {}) {
  const headers = Object.assign({ "Content-Type": "application/json", "X-Requested-With": "MorningAI" }, opts.headers || {});
  const res = await fetch(url, Object.assign({}, opts, { headers }));
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || data.message || `HTTP ${res.status}`);
  return data;
}

// Tema Chiaro / Scuro condiviso
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("mai_theme", t);
  const b = $("studioThemeBtn");
  if (b) b.textContent = t === "light" ? "SCURO" : "CHIARO";
}
applyTheme(localStorage.getItem("mai_theme") || "dark");
if ($("studioThemeBtn")) {
  $("studioThemeBtn").addEventListener("click", () => {
    applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
  });
}

// Coda offline serie condivisa con Hub
function getOfflineQueue() {
  try { return JSON.parse(localStorage.getItem(OFFLINE_SETS_KEY) || "[]"); } catch { return []; }
}
function setOfflineQueue(arr) {
  localStorage.setItem(OFFLINE_SETS_KEY, JSON.stringify(arr));
  refreshOfflineBadge();
}
function refreshOfflineBadge() {
  const q = getOfflineQueue();
  const btn = $("hdrOfflineBtn");
  if (!btn) return;
  if (q.length > 0) {
    btn.classList.remove("hidden");
    btn.textContent = `↻ Coda (${q.length})`;
  } else {
    btn.classList.add("hidden");
  }
}
async function flushOfflineQueue() {
  const q = getOfflineQueue();
  if (!q.length) return;
  const rem = [];
  let sent = 0;
  for (const item of q) {
    try {
      await api("/api/p/palestra/sets", { method: "POST", body: JSON.stringify(item) });
      sent++;
    } catch {
      rem.push(item);
    }
  }
  setOfflineQueue(rem);
  if (sent) toast(`Sincronizzate ${sent} serie offline`);
}
if ($("hdrOfflineBtn")) $("hdrOfflineBtn").addEventListener("click", flushOfflineQueue);

// Timer di recupero + beep + vibrazione
function playBeep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = 880;
    gain.gain.value = 0.18;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.25);
  } catch {}
  try { if (navigator.vibrate) navigator.vibrate([180, 80, 180]); } catch {}
}

function startTimer(sec) {
  stopTimer();
  st.timerSec = Math.max(1, Number(sec) || 90);
  st.timerRunning = true;
  updateTimerEl();
  st.timerInterval = setInterval(() => {
    st.timerSec -= 1;
    if (st.timerSec <= 0) {
      st.timerSec = 0;
      stopTimer();
      playBeep();
      toast("Recupero terminato!");
    }
    updateTimerEl();
  }, 1000);
}
function stopTimer() {
  if (st.timerInterval) clearInterval(st.timerInterval);
  st.timerInterval = null;
  st.timerRunning = false;
  updateTimerEl();
}
function updateTimerEl() {
  const el = $("liveTimerVal");
  if (!el) return;
  const mm = String(Math.floor(st.timerSec / 60)).padStart(2, "0");
  const ss = String(st.timerSec % 60).padStart(2, "0");
  el.textContent = `${mm}:${ss}`;
}

async function toggleWakeLock() {
  if (st.wakeLock) {
    try { await st.wakeLock.release(); } catch {}
    st.wakeLock = null;
    toast("Wake Lock disattivato");
  } else if ("wakeLock" in navigator) {
    try {
      st.wakeLock = await navigator.wakeLock.request("screen");
      toast("Schermo sempre acceso attivo");
    } catch {
      toast("Wake Lock non disponibile");
    }
  } else {
    toast("Wake Lock non supportato dal browser");
  }
  if (st.tab === "live") render();
}

// Mappa muscoli SVG Fronte + Retro affiancata per le schede
function renderPlanMuscleMapSvg(muscleMap) {
  const pSets = (muscleMap && muscleMap.primary_sets) || {};
  const sSets = (muscleMap && muscleMap.secondary_sets) || {};
  const prim = new Set(Object.keys(pSets));
  const sec = new Set(Object.keys(sSets));
  const counts = {};
  for (const [m, c] of Object.entries(pSets)) counts[m] = (counts[m] || 0) + c;
  for (const [m, c] of Object.entries(sSets)) counts[m] = (counts[m] || 0) + c;
  const cls = (m) => (prim.has(m) ? "m-shape primary" : sec.has(m) ? "m-shape secondary" : "m-shape");

  const front = `
    <svg viewBox="0 0 120 210">
      <text x="60" y="13" text-anchor="middle" fill="var(--text-muted)" font-size="9">FRONTE</text>
      <circle cx="60" cy="30" r="10" fill="none" stroke="var(--line-strong)" stroke-width="1.4"/>
      <rect x="40" y="45" width="40" height="20" rx="3" class="${cls("petto")}"><title>Petto</title></rect>
      <rect x="24" y="44" width="14" height="16" rx="4" class="${cls("spalle")}"><title>Spalle</title></rect>
      <rect x="82" y="44" width="14" height="16" rx="4" class="${cls("spalle")}"><title>Spalle</title></rect>
      <rect x="22" y="62" width="12" height="24" rx="3" class="${cls("bicipiti")}"><title>Bicipiti</title></rect>
      <rect x="86" y="62" width="12" height="24" rx="3" class="${cls("bicipiti")}"><title>Bicipiti</title></rect>
      <rect x="20" y="88" width="10" height="22" rx="3" class="${cls("avambracci")}"><title>Avambracci</title></rect>
      <rect x="90" y="88" width="10" height="22" rx="3" class="${cls("avambracci")}"><title>Avambracci</title></rect>
      <rect x="44" y="68" width="32" height="36" rx="3" class="${cls("addome")}"><title>Addome</title></rect>
      <rect x="41" y="108" width="17" height="44" rx="4" class="${cls("quadricipiti")}"><title>Quadricipiti</title></rect>
      <rect x="62" y="108" width="17" height="44" rx="4" class="${cls("quadricipiti")}"><title>Quadricipiti</title></rect>
      <rect x="43" y="156" width="13" height="36" rx="3" class="${cls("polpacci")}"><title>Polpacci</title></rect>
      <rect x="64" y="156" width="13" height="36" rx="3" class="${cls("polpacci")}"><title>Polpacci</title></rect>
    </svg>`;

  const back = `
    <svg viewBox="0 0 120 210">
      <text x="60" y="13" text-anchor="middle" fill="var(--text-muted)" font-size="9">RETRO</text>
      <circle cx="60" cy="30" r="10" fill="none" stroke="var(--line-strong)" stroke-width="1.4"/>
      <rect x="38" y="44" width="44" height="30" rx="4" class="${cls("dorsali")}"><title>Dorsali</title></rect>
      <rect x="24" y="44" width="12" height="16" rx="4" class="${cls("spalle")}"><title>Spalle</title></rect>
      <rect x="84" y="44" width="12" height="16" rx="4" class="${cls("spalle")}"><title>Spalle</title></rect>
      <rect x="22" y="62" width="12" height="24" rx="3" class="${cls("tricipiti")}"><title>Tricipiti</title></rect>
      <rect x="86" y="62" width="12" height="24" rx="3" class="${cls("tricipiti")}"><title>Tricipiti</title></rect>
      <rect x="45" y="76" width="30" height="20" rx="3" class="${cls("lombari")}"><title>Lombari</title></rect>
      <rect x="40" y="98" width="40" height="20" rx="5" class="${cls("glutei")}"><title>Glutei</title></rect>
      <rect x="41" y="121" width="17" height="33" rx="4" class="${cls("femorali")}"><title>Femorali</title></rect>
      <rect x="62" y="121" width="17" height="33" rx="4" class="${cls("femorali")}"><title>Femorali</title></rect>
      <rect x="43" y="157" width="13" height="35" rx="3" class="${cls("polpacci")}"><title>Polpacci</title></rect>
      <rect x="64" y="157" width="13" height="35" rx="3" class="${cls("polpacci")}"><title>Polpacci</title></rect>
    </svg>`;

  const chips = Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .map(([m, c]) => `<span class="badge" style="font-size:10px;${prim.has(m) ? "border-color:var(--accent);color:var(--accent-text);" : ""}">${esc(m)}: ${c} serie</span>`)
    .join(" ");

  return `
    <div class="muscle-svg-pair">${front}${back}</div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;justify-content:center;margin-top:8px;">${chips || '<span class="muted" style="font-size:12px;">Nessun muscolo mappato</span>'}</div>`;
}

// Fetch helpers
async function loadCore() {
  const [pl, cat] = await Promise.all([
    api("/api/p/palestra/plans"),
    api(`/api/p/palestra/catalog?env=${encodeURIComponent(st.env)}`),
  ]);
  st.plans = pl.plans || [];
  st.catalog = cat;
  if (!st.activePlanId || !st.plans.some((p) => p.id === st.activePlanId)) {
    st.activePlanId = st.plans.length ? st.plans[0].id : "";
    if (st.activePlanId) localStorage.setItem(ACTIVE_PLAN_KEY, st.activePlanId);
  }
  syncHeaderPlanSelect();
}

function syncHeaderPlanSelect() {
  const sel = $("hdrPlanSelect");
  if (!sel) return;
  if (!st.plans.length) {
    sel.innerHTML = `<option value="">Nessuna scheda</option>`;
    return;
  }
  sel.innerHTML = st.plans.map((p) => `<option value="${esc(p.id)}" ${p.id === st.activePlanId ? "selected" : ""}>${esc(p.title)}</option>`).join("");
}
if ($("hdrPlanSelect")) {
  $("hdrPlanSelect").addEventListener("change", (e) => {
    st.activePlanId = e.target.value;
    st.liveIdx = 0;
    localStorage.setItem(ACTIVE_PLAN_KEY, st.activePlanId);
    render();
  });
}

function getActivePlan() {
  return st.plans.find((p) => p.id === st.activePlanId) || null;
}

function findExerciseById(eid) {
  const list = (st.catalog && st.catalog.exercises) || [];
  return list.find((e) => e.id === eid) || null;
}

// 1. TAB ALLENATI LIVE
function renderLive() {
  const plan = getActivePlan();
  if (!plan || !(plan.items || []).length) {
    return `
      <div class="card">
        <h3>Nessuna scheda attiva</h3>
        <p class="muted">Crea o seleziona una scheda nella tab <strong>Schede</strong> per avviare la sessione live.</p>
        <button class="btn primary" id="liveGoPlans">Vai a Schede →</button>
      </div>`;
  }
  const items = plan.items;
  if (st.liveIdx >= items.length) st.liveIdx = 0;
  const cur = items[st.liveIdx];
  const ex = findExerciseById(cur.exercise_id) || {
    id: cur.exercise_id,
    name_it: cur.name_it || cur.exercise_name || cur.exercise_id,
    primary_muscle_id: cur.primary_muscle_id || "petto",
    movement_pattern: "push_horizontal",
    requires_weight: 1,
    last_weight_kg: cur.target_weight_kg || 0,
    cues_it: "",
  };
  const defWeight = ex.last_weight_kg || cur.target_weight_kg || 0;
  const loggedHere = st.sessionSets.filter((s) => s.exercise_id === ex.id);

  return `
    <div class="card" style="padding:12px;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <div>
          <span class="badge" style="border-color:var(--accent);color:var(--accent-text);">ESERCIZIO ${st.liveIdx + 1} / ${items.length}</span>
          <span class="muted" style="font-size:12px;margin-left:6px;">${esc(plan.title)} · target ${cur.sets}×${esc(cur.reps)}</span>
        </div>
        <div style="display:flex;gap:6px;">
          <button class="btn sm ghost" id="liveWakeBtn">${st.wakeLock ? "● Schermo ON" : "○ Wake Lock"}</button>
          <button class="btn sm" id="livePrevEx" ${st.liveIdx === 0 ? "disabled" : ""}>← Prec</button>
          <button class="btn sm" id="liveNextEx" ${st.liveIdx >= items.length - 1 ? "disabled" : ""}>Succ →</button>
        </div>
      </div>

      <h2 style="margin:10px 0 6px;font-size:22px;">${esc(ex.name_it)}</h2>
      ${ex.cues_it ? `<div class="muted" style="font-size:12.5px;margin-bottom:10px;">${esc(ex.cues_it)}</div>` : ""}

      <div class="grid-2" style="gap:12px;align-items:start;">
        <div>${renderExerciseDiagram(ex, { mode: "end" })}</div>
        <div>
          <div class="grid-3" style="gap:8px;margin-bottom:10px;">
            <div>
              <label class="muted" style="font-size:11px;display:block;text-align:center;">${ex.requires_weight ? "PESO (kg)" : "ZAVORRA (kg)"}</label>
              <input id="liveKg" type="number" step="0.5" min="0" class="input live-num-input" value="${defWeight}" />
            </div>
            <div>
              <label class="muted" style="font-size:11px;display:block;text-align:center;">REPS</label>
              <input id="liveReps" type="number" min="1" class="input live-num-input" value="${parseInt(String(cur.reps || "10"), 10) || 10}" />
            </div>
            <div>
              <label class="muted" style="font-size:11px;display:block;text-align:center;">RIR</label>
              <input id="liveRir" type="number" min="0" max="5" class="input live-num-input" value="2" />
            </div>
          </div>
          <button class="btn primary" id="liveLogSetBtn" style="width:100%;padding:14px;font-size:15px;">+ Registra serie (${loggedHere.length}/${cur.sets})</button>

          <div style="margin-top:12px;padding:10px;border:var(--border);background:var(--bg-elevated);">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <span class="label" style="margin:0;">Timer recupero</span>
              <span id="liveTimerVal" class="timer-display">00:00</span>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              ${[60, 90, 120, 180].map((s) => `<button class="btn sm" data-rest-sec="${s}">${s}s</button>`).join("")}
              <input id="liveCustomSec" type="number" min="5" max="600" class="input" style="width:68px;padding:4px 6px;font-size:12px;" placeholder="sec" />
              <button class="btn sm ghost" id="liveCustomGo">Avvia</button>
              <button class="btn sm ghost" id="liveStopTimer">Stop</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      <span class="label">Serie registrate in questa sessione (${st.sessionSets.length})</span>
      ${st.sessionSets.length ? st.sessionSets.slice().reverse().map((s) => `
        <div style="display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line);font-size:13px;font-variant-numeric:tabular-nums;">
          <span><strong>${esc(s.name)}</strong> ${s.offline ? '<span class="badge warn">OFFLINE</span>' : ""}</span>
          <span>${s.weight_kg} kg × ${s.reps} (RIR ${s.rir})</span>
        </div>`).join("") : `<div class="muted" style="font-size:12.5px;">Ancora nessuna serie registrata in questa sessione.</div>`}
    </div>`;
}

// 2. TAB SCHEDE
function renderSchede() {
  const active = getActivePlan();
  const allEx = (st.catalog && st.catalog.exercises) || [];
  return `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <span class="label" style="margin:0;">Le tue schede (${st.plans.length})</span>
        <button class="btn sm primary" id="scToggleBuilder">${st.showBuilder ? "Chiudi editor" : "+ Nuova scheda"}</button>
      </div>

      ${st.showBuilder ? `
        <div style="padding:12px;border:1px solid var(--accent);margin-bottom:12px;">
          <div class="grid-2" style="gap:8px;margin-bottom:8px;">
            <input id="scNewTitle" class="input" placeholder="Titolo scheda (es. Upper A Forza)" />
            <select id="scNewEnv" class="input">
              <option value="palestra">Palestra</option>
              <option value="corpo_libero">Corpo libero</option>
              <option value="casa">Casa</option>
            </select>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
            <select id="scAddExSel" class="input" style="flex:1;min-width:200px;">
              ${allEx.map((e) => `<option value="${esc(e.id)}">${esc(e.name_it)} (${esc(e.primary_muscle_id)})</option>`).join("")}
            </select>
            <input id="scAddSets" type="number" class="input" value="3" style="width:60px;" title="Serie" />
            <input id="scAddReps" class="input" value="8-12" style="width:76px;" title="Reps" />
            <button class="btn sm" id="scAddItemBtn">+ Aggiungi esercizio</button>
          </div>
          <div id="scBuilderList" style="margin-bottom:8px;">
            ${st.builderItems.map((it, idx) => `
              <div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--line);font-size:12px;">
                <span>${idx + 1}. <strong>${esc(it.name)}</strong> — ${it.sets}×${esc(it.reps)}</span>
                <button class="btn sm ghost" data-rm-bitem="${idx}">×</button>
              </div>`).join("") || `<div class="muted" style="font-size:12px;">Aggiungi gli esercizi della scheda.</div>`}
          </div>
          <button class="btn sm primary" id="scSavePlanBtn">Salva scheda</button>
        </div>` : ""}

      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;">
        ${st.plans.map((p) => {
          const isAct = p.id === st.activePlanId;
          return `
            <div style="border:1px solid ${isAct ? "var(--accent)" : "var(--line)"};padding:10px;background:${isAct ? "var(--accent-soft)" : "var(--bg-elevated)"};">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong>${esc(p.title)}</strong>
                ${isAct ? `<span class="badge" style="border-color:var(--accent);color:var(--accent-text);">ATTIVA</span>` : ""}
              </div>
              <div class="muted" style="font-size:12px;margin:4px 0 8px;">${(p.items || []).length} esercizi · ${esc(p.env)}</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button class="btn sm primary" data-start-plan="${esc(p.id)}">Avvia Live</button>
                <button class="btn sm" data-dup-plan="${esc(p.id)}">Duplica</button>
                <button class="btn sm ghost" data-ren-plan="${esc(p.id)}" data-cur-title="${esc(p.title)}">Rinomina</button>
                <button class="btn sm ghost" data-del-plan="${esc(p.id)}">Elimina</button>
              </div>
            </div>`;
        }).join("") || `<div class="muted">Nessuna scheda salvata.</div>`}
      </div>
    </div>

    ${active ? `
      <div class="card">
        <span class="label">Mappa muscoli della scheda attiva: ${esc(active.title)}</span>
        ${renderPlanMuscleMapSvg(active.muscle_map)}
        <div style="margin-top:12px;">
          ${(active.items || []).map((it, idx) => `
            <div style="display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line);font-size:13px;font-variant-numeric:tabular-nums;">
              <span>${idx + 1}. <strong>${esc(it.name_it || it.exercise_name || it.exercise_id)}</strong> <span class="muted">(${esc(it.primary_muscle_id || "")})</span></span>
              <span>${it.sets}×${esc(it.reps)} ${it.target_weight_kg ? `· ${it.target_weight_kg} kg` : ""}</span>
            </div>`).join("")}
        </div>
      </div>` : ""}`;
}

// 3. TAB CATALOGO (122 esercizi + diagrammi)
function renderCatalogo() {
  const muscles = (st.catalog && st.catalog.muscles) || [];
  let exs = (st.catalog && st.catalog.exercises) || [];
  if (st.catMuscle) exs = exs.filter((e) => e.primary_muscle_id === st.catMuscle || (e.secondary_muscles || []).includes(st.catMuscle));
  if (st.catDiff) exs = exs.filter((e) => e.difficulty === st.catDiff);
  if (st.catSearch) {
    const q = st.catSearch.toLowerCase();
    exs = exs.filter((e) => (e.name_it || "").toLowerCase().includes(q) || (e.primary_muscle_id || "").toLowerCase().includes(q));
  }
  const selEx = st.selectedExId ? findExerciseById(st.selectedExId) : null;

  return `
    <div class="card">
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        ${["palestra", "corpo_libero", "casa"].map((env) => `<button class="btn sm ${st.env === env ? "primary" : ""}" data-cat-env="${env}">${env.replace("_", " ")}</button>`).join("")}
        <select id="catMuscleSel" class="input" style="max-width:160px;">
          <option value="">Tutti i muscoli</option>
          ${muscles.map((m) => `<option value="${esc(m.id)}" ${st.catMuscle === m.id ? "selected" : ""}>${esc(m.name_it)}</option>`).join("")}
        </select>
        <select id="catDiffSel" class="input" style="max-width:130px;">
          <option value="">Difficoltà</option>
          ${["base", "intermedio", "avanzato"].map((d) => `<option value="${d}" ${st.catDiff === d ? "selected" : ""}>${d}</option>`).join("")}
        </select>
        <input id="catSearchInp" class="input" style="flex:1;min-width:140px;" placeholder="Cerca esercizio..." value="${esc(st.catSearch)}" />
      </div>
    </div>

    ${selEx ? `
      <div class="card" style="border-color:var(--accent);">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <h3 style="margin:0;">${esc(selEx.name_it)}</h3>
          <button class="btn sm ghost" id="catCloseDetail">Chiudi</button>
        </div>
        <div class="grid-2" style="gap:12px;">
          <div>${renderExerciseDiagram(selEx, { mode: "end" })}</div>
          <div style="font-size:13px;">
            <p><strong>Muscolo primario:</strong> ${esc(selEx.primary_muscle_id)} · <strong>Difficoltà:</strong> ${esc(selEx.difficulty)}</p>
            <p><strong>Esecuzione:</strong> ${esc(selEx.instructions_it || "")}</p>
            <p><strong>Cues:</strong> ${esc(selEx.cues_it || "")}</p>
            <p class="muted"><strong>Errori comuni:</strong> ${esc(selEx.common_mistakes_it || "")}</p>
          </div>
        </div>
      </div>` : ""}

    <div class="card">
      <span class="label">Esercizi trovati (${exs.length})</span>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px;margin-top:8px;">
        ${exs.slice(0, 60).map((e) => `
          <div style="display:flex;gap:10px;padding:8px;border:var(--border);background:var(--bg-elevated);cursor:pointer;" data-open-ex="${esc(e.id)}">
            ${renderExerciseDiagram(e, { compact: true, mode: "end" })}
            <div style="flex:1;min-width:0;">
              <div style="font-weight:700;font-size:13px;">${esc(e.name_it)}</div>
              <div class="muted" style="font-size:11px;margin-top:2px;">${esc(e.primary_muscle_id)} · ${esc(e.difficulty)}</div>
              ${e.last_weight_kg ? `<div style="font-size:11px;color:var(--accent-text);margin-top:4px;font-variant-numeric:tabular-nums;">Ultimo: ${e.last_weight_kg} kg</div>` : ""}
            </div>
          </div>`).join("")}
      </div>
    </div>`;
}

// 4. TAB DIETA & PESO
function renderWeightSvg(metrics) {
  if (!metrics || metrics.length < 2) return `<div class="muted" style="font-size:12px;">Registra almeno 2 pesate per vedere il grafico.</div>`;
  const pts = metrics.slice().reverse();
  const ws = pts.map((m) => Number(m.weight_kg || 0));
  const minW = Math.min(...ws) - 0.5;
  const maxW = Math.max(...ws) + 0.5;
  const span = maxW - minW || 1;
  const step = 250 / (pts.length - 1);
  const poly = pts.map((m, i) => `${18 + i * step},${74 - Math.round(((m.weight_kg - minW) / span) * 58)}`).join(" ");
  return `
    <svg class="svg-chart" viewBox="0 0 286 88">
      <line x1="16" y1="74" x2="270" y2="74" stroke="var(--line-strong)" stroke-width="1"/>
      <polyline fill="none" stroke="var(--accent)" stroke-width="2.2" points="${poly}"/>
      <text x="16" y="84" fill="var(--text-muted)" font-size="8.5">${esc(pts[0].measured_at.slice(5, 10))}</text>
      <text x="270" y="84" text-anchor="end" fill="var(--text-muted)" font-size="8.5">${esc(pts[pts.length - 1].measured_at.slice(5, 10))} (${ws[ws.length - 1]} kg)</text>
    </svg>`;
}

function renderDieta() {
  const d = st.dietData || { entries: [], totals: { kcal: 0, protein_g: 0, carbs_g: 0, fat_g: 0, cost_eur: 0 }, target: { kcal_target: 2400, protein_target: 150, carbs_target: 260, fat_target: 70 }, body_metrics: [] };
  const t = d.totals || {};
  const tg = d.target || { kcal_target: 2400, protein_target: 150, carbs_target: 260, fat_target: 70 };
  const pct = (v, max) => Math.min(100, Math.round(((v || 0) / Math.max(1, max || 1)) * 100));

  return `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <div style="display:flex;gap:6px;align-items:center;">
          <input id="dtDateInp" type="date" class="input" value="${esc(st.dietDate)}" />
          <button class="btn sm ${st.dietDayType === "on" ? "primary" : ""}" data-dt-type="on">Giorno ON</button>
          <button class="btn sm ${st.dietDayType === "off" ? "primary" : ""}" data-dt-type="off">Giorno OFF</button>
        </div>
        <div style="font-variant-numeric:tabular-nums;font-weight:700;">Costo oggi: €${Number(t.cost_eur || 0).toFixed(2)}</div>
      </div>

      <div class="grid-2" style="gap:10px;margin-top:12px;font-variant-numeric:tabular-nums;">
        ${[
          ["Kcal", Math.round(t.kcal || 0), tg.kcal_target, "kcal"],
          ["Proteine", Math.round(t.protein_g || 0), tg.protein_target, "g"],
          ["Carboidrati", Math.round(t.carbs_g || 0), tg.carbs_target, "g"],
          ["Grassi", Math.round(t.fat_g || 0), tg.fat_target, "g"],
        ].map(([lbl, cur, max, u]) => `
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;">
              <span>${lbl}</span><strong>${cur} / ${max} ${u}</strong>
            </div>
            <div style="height:6px;background:var(--bg-elevated);border:1px solid var(--line);">
              <div style="height:100%;width:${pct(cur, max)}%;background:var(--accent);"></div>
            </div>
          </div>`).join("")}
      </div>
    </div>

    <div class="card">
      <span class="label">Aggiungi pasto (da Cucina o manuale)</span>
      <div class="grid-2" style="gap:8px;margin-top:8px;">
        <select id="dtMealType" class="input">
          ${["colazione", "pranzo", "cena", "snack"].map((m) => `<option value="${m}">${m}</option>`).join("")}
        </select>
        <select id="dtRecipeSel" class="input">
          <option value="">-- Inserimento manuale --</option>
          ${st.cucinaRecipes.map((r) => `<option value="${esc(r.id)}">${esc(r.title)} (${Math.round(r.kcal_per_serving || 0)} kcal · €${Number(r.cost_per_serving || 0).toFixed(2)})</option>`).join("")}
        </select>
        <input id="dtManualTitle" class="input" placeholder="Titolo manuale (se non scegli ricetta)" />
        <div style="display:flex;gap:6px;">
          <input id="dtServings" type="number" step="0.5" min="0.5" class="input" value="1" style="width:76px;" title="Porzioni" />
          <input id="dtManualKcal" type="number" class="input" placeholder="kcal" style="width:84px;" />
          <input id="dtManualProt" type="number" class="input" placeholder="P (g)" style="width:76px;" />
        </div>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;flex-wrap:wrap;gap:8px;">
        <label style="font-size:12px;display:flex;align-items:center;gap:6px;">
          <input type="checkbox" id="dtDeductPantry" /> Scala dispensa in Cucina
        </label>
        <button class="btn sm primary" id="dtAddMealBtn">+ Aggiungi pasto</button>
      </div>

      <div style="margin-top:12px;">
        ${(d.entries || []).map((e) => `
          <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);font-size:13px;font-variant-numeric:tabular-nums;">
            <div>
              <strong>${esc(e.title)}</strong> <span class="badge" style="font-size:10px;">${esc(e.meal_type)}</span>
              <div class="muted" style="font-size:11.5px;">${Math.round(e.kcal)} kcal · P ${Math.round(e.protein_g)}g · C ${Math.round(e.carbs_g)}g · G ${Math.round(e.fat_g)}g · €${Number(e.cost_eur || 0).toFixed(2)}</div>
            </div>
            <button class="btn sm ghost" data-del-diet="${e.id}">×</button>
          </div>`).join("") || `<div class="muted" style="font-size:12px;">Nessun pasto registrato per questa data.</div>`}
      </div>
    </div>

    <div class="card">
      <span class="label">Peso corporeo &amp; Girovita</span>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0;">
        <input id="bmWeight" type="number" step="0.1" class="input" style="width:110px;" placeholder="Peso kg" />
        <input id="bmWaist" type="number" step="0.5" class="input" style="width:110px;" placeholder="Vita cm" />
        <button class="btn sm primary" id="bmSaveBtn">Salva misura</button>
      </div>
      ${renderWeightSvg(d.body_metrics)}
    </div>`;
}

// 5. TAB ANALYTICS & COACH
function renderE1rmSvg(series) {
  if (!series || !series.length) return `<div class="muted" style="font-size:12px;">Nessuna serie con peso per questo esercizio.</div>`;
  const vals = series.map((s) => Number(s.e1rm || 0));
  const maxV = Math.max(10, ...vals);
  const step = series.length > 1 ? 248 / (series.length - 1) : 0;
  const pts = series.map((s, i) => `${18 + i * step},${74 - Math.round((Number(s.e1rm || 0) / maxV) * 58)}`).join(" ");
  return `
    <svg class="svg-chart" viewBox="0 0 286 88">
      <line x1="16" y1="74" x2="270" y2="74" stroke="var(--line-strong)" stroke-width="1"/>
      <polyline fill="none" stroke="var(--accent)" stroke-width="2.2" points="${pts}"/>
      <text x="16" y="14" fill="var(--text-muted)" font-size="8.5">max ${maxV} kg</text>
      <text x="270" y="84" text-anchor="end" fill="var(--text-muted)" font-size="8.5">ultimo ${vals[vals.length - 1]} kg</text>
    </svg>`;
}

function renderAnalytics() {
  const an = st.analytics || { logged_exercises: [], e1rm_series: [], stalled: false, weekly_volume: [], prs: [] };
  const maxVol = Math.max(1, ...(an.weekly_volume || []).map((v) => Number(v.volume || 0)));

  return `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
        <span class="label" style="margin:0;">Progressione e1RM (Epley) ${an.stalled ? '<span class="badge warn">STALLO</span>' : ""}</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <a class="btn sm ghost" style="text-decoration:none;" href="/api/p/palestra/export.csv" target="_blank">⬇ Export CSV</a>
          <a class="btn sm ghost" style="text-decoration:none;" href="/api/p/palestra/coach-logs/export.jsonl" target="_blank">⬇ Export Coach JSONL</a>
        </div>
      </div>
      <select id="anExSel" class="input" style="max-width:320px;margin-bottom:8px;">
        ${(an.logged_exercises || []).map((e) => `<option value="${esc(e.id)}" ${e.id === st.analyticsExId ? "selected" : ""}>${esc(e.name_it)}</option>`).join("") || `<option value="">Nessun esercizio loggato</option>`}
      </select>
      ${renderE1rmSvg(an.e1rm_series)}
    </div>

    <div class="grid-2" style="gap:10px;">
      <div class="card" style="margin:0;">
        <span class="label">Volume 7 giorni per muscolo (kg)</span>
        ${(an.weekly_volume || []).map((v) => `
          <div style="margin:6px 0;font-size:12px;font-variant-numeric:tabular-nums;">
            <div style="display:flex;justify-content:space-between;"><span>${esc(v.muscle)}</span><strong>${Math.round(v.volume)} kg (${v.sets} serie)</strong></div>
            <div style="height:6px;background:var(--bg-elevated);margin-top:2px;"><div style="height:100%;width:${Math.round((v.volume / maxVol) * 100)}%;background:var(--accent);"></div></div>
          </div>`).join("") || `<div class="muted" style="font-size:12px;">Nessun volume registrato negli ultimi 7 giorni.</div>`}
      </div>
      <div class="card" style="margin:0;">
        <span class="label">Record Personali (PR)</span>
        ${(an.prs || []).slice(0, 10).map((p) => `
          <div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid var(--line);font-size:12px;font-variant-numeric:tabular-nums;">
            <span>${esc(p.name_it)}</span>
            <strong>${p.max_weight_kg} kg (e1RM ${p.max_e1rm})</strong>
          </div>`).join("") || `<div class="muted" style="font-size:12px;">Nessun PR registrato.</div>`}
      </div>
    </div>

    <div class="card" style="margin-top:10px;">
      <span class="label">Coach RAG locale (dataset Gym-SLM)</span>
      <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;">
        <input id="coachPromptInp" class="input" style="flex:1;min-width:200px;" placeholder="Es. Scheda upper 45 min petto e dorso con manubri..." />
        <button class="btn sm primary" id="coachAskBtn">Chiedi al Coach</button>
      </div>
      ${st.coachResult ? `
        <div style="margin-top:10px;padding:10px;border:var(--border);background:var(--bg-elevated);">
          <div style="font-weight:700;margin-bottom:6px;">${esc(st.coachResult.title || "Proposta Coach")}</div>
          <div class="muted" style="font-size:12px;margin-bottom:8px;">${esc(st.coachResult.summary || st.coachResult.notes || "")}</div>
          ${(st.coachResult.exercises || []).map((ex) => `<div style="font-size:12.5px;padding:3px 0;">• ${esc(ex.name_it || ex.exercise_id)} — ${ex.sets || 3}×${esc(ex.reps || "8-12")}</div>`).join("")}
          ${(st.coachResult.exercises || []).length ? `<button class="btn sm primary" id="coachSavePlanBtn" style="margin-top:8px;">+ Salva come Scheda</button>` : ""}
        </div>` : ""}
    </div>`;
}

// Render & event bindings
function render() {
  const main = $("studioMain");
  if (!main) return;
  if (st.tab === "live") main.innerHTML = renderLive();
  else if (st.tab === "schede") main.innerHTML = renderSchede();
  else if (st.tab === "catalogo") main.innerHTML = renderCatalogo();
  else if (st.tab === "dieta") main.innerHTML = renderDieta();
  else main.innerHTML = renderAnalytics();

  bindDiagramControls(main);
  updateTimerEl();
  bindEvents(main);
}

function bindEvents(main) {
  // Live
  const goP = main.querySelector("#liveGoPlans");
  if (goP) goP.addEventListener("click", () => switchTab("schede"));
  const wakeB = main.querySelector("#liveWakeBtn");
  if (wakeB) wakeB.addEventListener("click", toggleWakeLock);
  const prevE = main.querySelector("#livePrevEx");
  if (prevE) prevE.addEventListener("click", () => { st.liveIdx = Math.max(0, st.liveIdx - 1); render(); });
  const nextE = main.querySelector("#liveNextEx");
  if (nextE) nextE.addEventListener("click", () => { st.liveIdx += 1; render(); });

  main.querySelectorAll("[data-rest-sec]").forEach((b) => b.addEventListener("click", () => startTimer(Number(b.dataset.restSec))));
  const cGo = main.querySelector("#liveCustomGo");
  if (cGo) cGo.addEventListener("click", () => startTimer(Number(main.querySelector("#liveCustomSec").value || 90)));
  const cStop = main.querySelector("#liveStopTimer");
  if (cStop) cStop.addEventListener("click", stopTimer);

  const logBtn = main.querySelector("#liveLogSetBtn");
  if (logBtn) {
    logBtn.addEventListener("click", async () => {
      const plan = getActivePlan();
      const cur = plan && plan.items && plan.items[st.liveIdx];
      if (!cur) return;
      const weight_kg = Number(main.querySelector("#liveKg").value || 0);
      const reps = Number(main.querySelector("#liveReps").value || 1);
      const rir_rpe = Number(main.querySelector("#liveRir").value || 2);
      const payload = { exercise_id: cur.exercise_id, reps, weight_kg, rir_rpe, env: plan.env || st.env };
      try {
        await api("/api/p/palestra/sets", { method: "POST", body: JSON.stringify(payload) });
        st.sessionSets.push({ exercise_id: cur.exercise_id, name: cur.exercise_name || cur.exercise_id, weight_kg, reps, rir: rir_rpe, offline: false });
        toast("Serie salvata!");
      } catch {
        const q = getOfflineQueue();
        q.push(payload);
        setOfflineQueue(q);
        st.sessionSets.push({ exercise_id: cur.exercise_id, name: cur.exercise_name || cur.exercise_id, weight_kg, reps, rir: rir_rpe, offline: true });
        toast("Offline: serie salvata in coda locale");
      }
      startTimer(90);
      render();
    });
  }

  // Schede
  const togB = main.querySelector("#scToggleBuilder");
  if (togB) togB.addEventListener("click", () => { st.showBuilder = !st.showBuilder; render(); });
  const addIt = main.querySelector("#scAddItemBtn");
  if (addIt) {
    addIt.addEventListener("click", () => {
      const sel = main.querySelector("#scAddExSel");
      const eid = sel.value;
      const name = sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].text : eid;
      st.builderItems.push({ exercise_id: eid, name, sets: Number(main.querySelector("#scAddSets").value || 3), reps: main.querySelector("#scAddReps").value || "8-12" });
      render();
    });
  }
  main.querySelectorAll("[data-rm-bitem]").forEach((b) => b.addEventListener("click", () => { st.builderItems.splice(Number(b.dataset.rmBitem), 1); render(); }));
  const saveP = main.querySelector("#scSavePlanBtn");
  if (saveP) {
    saveP.addEventListener("click", async () => {
      const title = (main.querySelector("#scNewTitle").value || "").trim();
      if (!title || !st.builderItems.length) { toast("Inserisci titolo e almeno 1 esercizio"); return; }
      const res = await api("/api/p/palestra/plans", {
        method: "POST",
        body: JSON.stringify({ title, env: main.querySelector("#scNewEnv").value, items: st.builderItems }),
      });
      st.builderItems = [];
      st.showBuilder = false;
      st.activePlanId = res.plan.id;
      localStorage.setItem(ACTIVE_PLAN_KEY, st.activePlanId);
      toast("Scheda creata");
      await loadCore();
      render();
    });
  }
  main.querySelectorAll("[data-start-plan]").forEach((b) => b.addEventListener("click", () => {
    st.activePlanId = b.dataset.startPlan;
    st.liveIdx = 0;
    localStorage.setItem(ACTIVE_PLAN_KEY, st.activePlanId);
    syncHeaderPlanSelect();
    switchTab("live");
  }));
  main.querySelectorAll("[data-dup-plan]").forEach((b) => b.addEventListener("click", async () => {
    const res = await api(`/api/p/palestra/plans/${encodeURIComponent(b.dataset.dupPlan)}/duplicate`, { method: "POST", body: "{}" });
    st.activePlanId = res.plan.id;
    localStorage.setItem(ACTIVE_PLAN_KEY, st.activePlanId);
    toast("Scheda duplicata");
    await loadCore();
    render();
  }));
  main.querySelectorAll("[data-ren-plan]").forEach((b) => b.addEventListener("click", async () => {
    const nt = prompt("Nuovo nome scheda:", b.dataset.curTitle || "");
    if (!nt) return;
    await api(`/api/p/palestra/plans/${encodeURIComponent(b.dataset.renPlan)}`, { method: "PUT", body: JSON.stringify({ title: nt }) });
    toast("Scheda rinominata");
    await loadCore();
    render();
  }));
  main.querySelectorAll("[data-del-plan]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Eliminare questa scheda?")) return;
    await api(`/api/p/palestra/plans/${encodeURIComponent(b.dataset.delPlan)}`, { method: "DELETE" });
    toast("Scheda eliminata");
    await loadCore();
    render();
  }));

  // Catalogo
  main.querySelectorAll("[data-cat-env]").forEach((b) => b.addEventListener("click", async () => { st.env = b.dataset.catEnv; await loadCore(); render(); }));
  const cm = main.querySelector("#catMuscleSel");
  if (cm) cm.addEventListener("change", (e) => { st.catMuscle = e.target.value; render(); });
  const cd = main.querySelector("#catDiffSel");
  if (cd) cd.addEventListener("change", (e) => { st.catDiff = e.target.value; render(); });
  const cs = main.querySelector("#catSearchInp");
  if (cs) cs.addEventListener("input", (e) => { st.catSearch = e.target.value; render(); });
  main.querySelectorAll("[data-open-ex]").forEach((el) => el.addEventListener("click", () => { st.selectedExId = el.dataset.openEx; render(); window.scrollTo(0, 0); }));
  const closeEx = main.querySelector("#catCloseDetail");
  if (closeEx) closeEx.addEventListener("click", () => { st.selectedExId = ""; render(); });

  // Dieta
  const dtDate = main.querySelector("#dtDateInp");
  if (dtDate) dtDate.addEventListener("change", async (e) => { st.dietDate = e.target.value; await loadDiet(); render(); });
  main.querySelectorAll("[data-dt-type]").forEach((b) => b.addEventListener("click", async () => { st.dietDayType = b.dataset.dtType; await loadDiet(); render(); }));
  const addM = main.querySelector("#dtAddMealBtn");
  if (addM) {
    addM.addEventListener("click", async () => {
      const rid = main.querySelector("#dtRecipeSel").value;
      const payload = {
        entry_date: st.dietDate,
        day_type: st.dietDayType,
        meal_type: main.querySelector("#dtMealType").value,
        servings: Number(main.querySelector("#dtServings").value || 1),
        deduct_pantry: main.querySelector("#dtDeductPantry").checked,
      };
      if (rid) {
        payload.recipe_id = rid;
      } else {
        payload.title = (main.querySelector("#dtManualTitle").value || "").trim() || "Pasto rapido";
        payload.kcal = Number(main.querySelector("#dtManualKcal").value || 0);
        payload.protein_g = Number(main.querySelector("#dtManualProt").value || 0);
      }
      await api("/api/p/palestra/diet/entries", { method: "POST", body: JSON.stringify(payload) });
      toast("Pasto aggiunto");
      await loadDiet();
      render();
    });
  }
  main.querySelectorAll("[data-del-diet]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/p/palestra/diet/entries/${Number(b.dataset.delDiet)}`, { method: "DELETE" });
    toast("Pasto rimosso");
    await loadDiet();
    render();
  }));
  const bmSave = main.querySelector("#bmSaveBtn");
  if (bmSave) {
    bmSave.addEventListener("click", async () => {
      const weight_kg = Number(main.querySelector("#bmWeight").value || 0);
      if (weight_kg <= 0) { toast("Inserisci peso in kg"); return; }
      const waist_cm = main.querySelector("#bmWaist").value || null;
      await api("/api/p/palestra/diet/metrics", { method: "POST", body: JSON.stringify({ measured_at: st.dietDate, weight_kg, waist_cm }) });
      toast("Misura salvata");
      await loadDiet();
      render();
    });
  }

  // Analytics & Coach
  const anSel = main.querySelector("#anExSel");
  if (anSel) anSel.addEventListener("change", async (e) => { st.analyticsExId = e.target.value; await loadAnalytics(); render(); });
  const cAsk = main.querySelector("#coachAskBtn");
  if (cAsk) {
    cAsk.addEventListener("click", async () => {
      const prompt = (main.querySelector("#coachPromptInp").value || "").trim();
      if (!prompt) return;
      cAsk.disabled = true;
      try {
        st.coachResult = await api("/api/p/palestra/coach", { method: "POST", body: JSON.stringify({ prompt, env: st.env }) });
        render();
      } catch (err) {
        toast(`Coach: ${err.message}`);
        cAsk.disabled = false;
      }
    });
  }
  const cSave = main.querySelector("#coachSavePlanBtn");
  if (cSave) {
    cSave.addEventListener("click", async () => {
      const items = (st.coachResult && st.coachResult.exercises || []).map((e) => ({
        exercise_id: e.exercise_id || e.id,
        sets: e.sets || 3,
        reps: e.reps || "8-12",
      }));
      const res = await api("/api/p/palestra/plans", {
        method: "POST",
        body: JSON.stringify({ title: st.coachResult.title || "Scheda Coach", env: st.env, source: "coach", items }),
      });
      st.activePlanId = res.plan.id;
      localStorage.setItem(ACTIVE_PLAN_KEY, st.activePlanId);
      toast("Scheda Coach salvata");
      await loadCore();
      switchTab("schede");
    });
  }
}

async function loadDiet() {
  st.dietData = await api(`/api/p/palestra/diet?date=${encodeURIComponent(st.dietDate)}&day_type=${encodeURIComponent(st.dietDayType)}`);
  if (!st.cucinaRecipes.length) {
    try {
      const cm = await api("/api/p/cucina_dispensa/match");
      st.cucinaRecipes = cm.all || [];
    } catch {}
  }
}

async function loadAnalytics() {
  const qs = st.analyticsExId ? `?exercise_id=${encodeURIComponent(st.analyticsExId)}` : "";
  st.analytics = await api(`/api/p/palestra/analytics${qs}`);
  if (!st.analyticsExId && st.analytics.logged_exercises && st.analytics.logged_exercises.length) {
    st.analyticsExId = st.analytics.logged_exercises[0].id;
  }
}

async function switchTab(tab) {
  st.tab = tab;
  document.querySelectorAll("[data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === tab));
  if (tab === "dieta") await loadDiet();
  if (tab === "analytics") await loadAnalytics();
  render();
  window.scrollTo(0, 0);
}

document.querySelectorAll("[data-stab]").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.stab)));

// Bootstrap
refreshOfflineBadge();
await loadCore();
render();
