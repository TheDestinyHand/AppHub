// Modulo SVG stilizzato 100% offline stile manuale tecnico per gli esercizi di Palestra.
// Supporta 18 movement_pattern, stato iniziale tratteggiato, stato finale solido,
// freccia traiettoria in var(--accent), punto muscolo primario evidenziato e toggle Inizio / Fine / Loop.

let _styleInjected = false;
function ensureDiagramStyles() {
  if (_styleInjected || typeof document === "undefined") return;
  _styleInjected = true;
  const st = document.createElement("style");
  st.textContent = `
    .pal-diag-wrap {
      background: var(--bg-elevated, #111111);
      border: 1px solid var(--line, #262626);
      border-radius: var(--radius, 2px);
      padding: 8px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 6px;
    }
    .pal-diag-wrap.compact {
      padding: 4px;
      width: 96px;
      flex-shrink: 0;
    }
    .pal-diag-svg { width: 100%; max-width: 300px; height: auto; display: block; }
    .pal-diag-wrap.compact .pal-diag-svg { max-width: 88px; }
    .pal-diag-svg .pose-start { stroke: var(--text-subtle, #71717A); fill: none; stroke-width: 2.5; stroke-linecap: round; stroke-linejoin: round; stroke-dasharray: 4 3; opacity: 0.65; transition: opacity 0.35s ease; }
    .pal-diag-svg .pose-end { stroke: var(--text, #F4F4F0); fill: none; stroke-width: 3.2; stroke-linecap: round; stroke-linejoin: round; opacity: 1; transition: opacity 0.35s ease; }
    .pal-diag-svg .eq-line { stroke: var(--line-strong, #3F3F46); stroke-width: 2.8; stroke-linecap: round; fill: none; }
    .pal-diag-svg .eq-fill { fill: var(--text-subtle, #71717A); stroke: var(--text-muted, #A1A1AA); stroke-width: 1.2; }
    .pal-diag-svg .traj-arrow { stroke: var(--accent, #A6332D); fill: none; stroke-width: 2.4; stroke-linecap: round; }
    .pal-diag-svg .muscle-dot { fill: var(--accent, #A6332D); stroke: var(--on-accent, #F4F4F0); stroke-width: 1.4; }
    .pal-diag-svg .muscle-ring { fill: var(--accent-soft, rgba(166,51,45,0.14)); stroke: var(--accent, #A6332D); stroke-width: 1.1; }
    .pal-diag-wrap[data-mode="start"] .pose-start { opacity: 1; stroke: var(--text, #F4F4F0); stroke-dasharray: none; stroke-width: 3.2; }
    .pal-diag-wrap[data-mode="start"] .pose-end { opacity: 0.2; stroke-dasharray: 4 3; }
    .pal-diag-wrap[data-mode="end"] .pose-start { opacity: 0.45; }
    .pal-diag-wrap[data-mode="end"] .pose-end { opacity: 1; }
    @keyframes palPulseStart { 0%, 40% { opacity: 0.95; } 55%, 95% { opacity: 0.28; } 100% { opacity: 0.95; } }
    @keyframes palPulseEnd { 0%, 40% { opacity: 0.22; } 55%, 95% { opacity: 1; } 100% { opacity: 0.22; } }
    .pal-diag-wrap[data-mode="loop"] .pose-start { animation: palPulseStart 2.6s ease-in-out infinite; }
    .pal-diag-wrap[data-mode="loop"] .pose-end { animation: palPulseEnd 2.6s ease-in-out infinite; }
    .pal-diag-controls { display: flex; gap: 6px; justify-content: center; flex-wrap: wrap; }
  `;
  document.head.appendChild(st);
}

// Ogni pattern definisce:
// - floor: elementi di sfondo (pavimento, panca, sbarra, cavo)
// - start: path/cerchi della posa iniziale
// - end: path/cerchi della posa finale
// - equip: elementi stilizzati attrezzo
// - arrow: path freccia traiettoria
// - muscle: [cx, cy] punto del muscolo primario
const PATTERNS = {
  push_horizontal: {
    floor: `<line x1="25" y1="126" x2="195" y2="126" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="152" cy="96" r="9"/><path d="M144 102 L86 112 L42 122 M136 105 L142 122 L154 124"/>`,
    end: `<circle cx="154" cy="70" r="9"/><path d="M146 78 L88 102 L42 122 M136 82 L144 104 L152 124"/>`,
    arrow: `<path d="M168 104 L168 68" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [134, 86],
  },
  push_incline: {
    floor: `<line x1="58" y1="126" x2="145" y2="86" class="eq-line"/><line x1="78" y1="117" x2="78" y2="132" class="eq-line"/><line x1="128" y1="94" x2="128" y2="132" class="eq-line"/>`,
    start: `<circle cx="136" cy="72" r="9"/><path d="M128 80 L88 102 L58 124 M118 86 L124 102 L138 96"/>`,
    end: `<circle cx="136" cy="72" r="9"/><path d="M128 80 L88 102 L58 124 M118 86 L138 64 L150 48"/>`,
    arrow: `<path d="M144 92 L158 54" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [122, 84],
  },
  push_vertical: {
    floor: `<line x1="40" y1="132" x2="180" y2="132" class="eq-line" opacity="0.4"/>`,
    start: `<circle cx="110" cy="48" r="9"/><path d="M110 58 L110 96 L96 130 M110 96 L124 130 M110 66 L86 70 L82 54 M110 66 L134 70 L138 54"/>`,
    end: `<circle cx="110" cy="48" r="9"/><path d="M110 58 L110 96 L96 130 M110 96 L124 130 M110 66 L94 42 L92 22 M110 66 L126 42 L128 22"/>`,
    arrow: `<path d="M72 58 L72 24 M148 58 L148 24" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [98, 66],
  },
  pull_vertical: {
    floor: `<line x1="55" y1="18" x2="165" y2="18" class="eq-line"/>`,
    start: `<circle cx="110" cy="68" r="9"/><path d="M110 78 L110 112 L100 138 M110 112 L120 138 M110 82 L84 48 L78 20 M110 82 L136 48 L142 20"/>`,
    end: `<circle cx="110" cy="34" r="9"/><path d="M110 44 L110 80 L100 108 M110 80 L120 108 M110 50 L82 44 L78 20 M110 50 L138 44 L142 20"/>`,
    arrow: `<path d="M160 80 L160 36" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [110, 58],
  },
  pull_horizontal: {
    floor: `<line x1="30" y1="132" x2="190" y2="132" class="eq-line" opacity="0.4"/>`,
    start: `<circle cx="144" cy="64" r="9"/><path d="M136 70 L94 86 L82 130 M94 86 L108 130 M126 74 L138 108"/>`,
    end: `<circle cx="144" cy="64" r="9"/><path d="M136 70 L94 86 L82 130 M94 86 L108 130 M126 74 L106 72 L116 94"/>`,
    arrow: `<path d="M142 106 Q124 102 114 82" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [116, 78],
  },
  squat: {
    floor: `<line x1="35" y1="132" x2="185" y2="132" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="110" cy="34" r="9"/><path d="M110 44 L110 84 L96 130 M110 84 L124 130 M110 54 L90 66 M110 54 L130 66"/>`,
    end: `<circle cx="116" cy="62" r="9"/><path d="M112 72 L96 102 L124 106 L114 130 M96 102 L84 114 L92 130 M110 78 L138 78"/>`,
    arrow: `<path d="M68 54 L68 104" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [110, 106],
  },
  lunge: {
    floor: `<line x1="25" y1="132" x2="195" y2="132" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="110" cy="36" r="9"/><path d="M110 46 L110 86 L126 130 M110 86 L82 130 M110 56 L108 82"/>`,
    end: `<circle cx="112" cy="58" r="9"/><path d="M112 68 L112 100 L144 104 L144 130 M112 100 L84 126 L68 124 M112 76 L112 104"/>`,
    arrow: `<path d="M164 60 L164 102" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [128, 102],
  },
  hinge: {
    floor: `<line x1="30" y1="132" x2="190" y2="132" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="106" cy="34" r="9"/><path d="M106 44 L106 86 L102 130 M106 86 L114 130 M106 54 L112 88"/>`,
    end: `<circle cx="148" cy="66" r="9"/><path d="M140 72 L92 84 L102 130 M92 84 L112 130 M132 76 L132 114"/>`,
    arrow: `<path d="M122 44 Q146 48 152 60 M96 84 L72 84" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [98, 102],
  },
  curl: {
    floor: `<line x1="40" y1="132" x2="180" y2="132" class="eq-line" opacity="0.4"/>`,
    start: `<circle cx="106" cy="36" r="9"/><path d="M106 46 L106 90 L98 130 M106 90 L114 130 M106 56 L110 84 L114 106"/>`,
    end: `<circle cx="106" cy="36" r="9"/><path d="M106 46 L106 90 L98 130 M106 90 L114 130 M106 56 L110 82 L134 62"/>`,
    arrow: `<path d="M124 104 Q146 90 142 66" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [118, 72],
  },
  tricep_extension: {
    floor: `<line x1="40" y1="132" x2="180" y2="132" class="eq-line" opacity="0.4"/>`,
    start: `<circle cx="106" cy="44" r="9"/><path d="M106 54 L106 94 L98 130 M106 94 L114 130 M106 62 L116 38 L94 46"/>`,
    end: `<circle cx="106" cy="44" r="9"/><path d="M106 54 L106 94 L98 130 M106 94 L114 130 M106 62 L116 38 L122 18"/>`,
    arrow: `<path d="M132 48 Q140 32 130 18" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [114, 48],
  },
  lateral_raise: {
    floor: `<line x1="40" y1="132" x2="180" y2="132" class="eq-line" opacity="0.4"/>`,
    start: `<circle cx="110" cy="38" r="9"/><path d="M110 48 L110 92 L100 130 M110 92 L120 130 M110 56 L96 90 M110 56 L124 90"/>`,
    end: `<circle cx="110" cy="38" r="9"/><path d="M110 48 L110 92 L100 130 M110 92 L120 130 M110 56 L66 56 M110 56 L154 56"/>`,
    arrow: `<path d="M84 90 Q66 78 64 62 M136 90 Q154 78 156 62" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [96, 56],
  },
  fly: {
    floor: `<line x1="56" y1="112" x2="164" y2="112" class="eq-line"/>`,
    start: `<circle cx="110" cy="54" r="9"/><path d="M110 64 L110 104 L98 130 M110 104 L122 130 M110 72 L64 78 M110 72 L156 78"/>`,
    end: `<circle cx="110" cy="54" r="9"/><path d="M110 64 L110 104 L98 130 M110 104 L122 130 M110 72 L96 64 L110 60 M110 72 L124 64 L110 60"/>`,
    arrow: `<path d="M70 72 Q86 58 102 58 M150 72 Q134 58 118 58" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [110, 72],
  },
  core_flexion: {
    floor: `<line x1="25" y1="126" x2="195" y2="126" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="54" cy="114" r="9"/><path d="M64 118 L114 120 L142 96 L162 122 M72 118 L56 106"/>`,
    end: `<circle cx="76" cy="88" r="9"/><path d="M82 96 L114 118 L142 96 L162 122 M88 102 L120 96"/>`,
    arrow: `<path d="M58 98 Q66 78 86 78" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [102, 112],
  },
  core_plank: {
    floor: `<line x1="25" y1="124" x2="195" y2="124" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="158" cy="88" r="9"/><path d="M148 92 L96 98 L44 120 M142 96 L142 120 L160 120"/>`,
    end: `<circle cx="158" cy="84" r="9"/><path d="M148 88 L96 94 L44 118 M142 92 L142 120 L160 120"/>`,
    arrow: `<path d="M96 112 L96 86" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [108, 96],
  },
  calf_raise: {
    floor: `<rect x="84" y="122" width="52" height="10" rx="2" class="eq-fill"/>`,
    start: `<circle cx="110" cy="36" r="9"/><path d="M110 46 L110 88 L104 124 L116 126 M110 58 L96 84 M110 58 L124 84"/>`,
    end: `<circle cx="110" cy="24" r="9"/><path d="M110 34 L110 76 L104 114 L114 122 M110 46 L96 72 M110 46 L124 72"/>`,
    arrow: `<path d="M146 118 L146 78" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [104, 108],
  },
  carry: {
    floor: `<line x1="30" y1="132" x2="190" y2="132" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="96" cy="36" r="9"/><path d="M96 46 L96 88 L84 130 M96 88 L108 130 M96 56 L92 94"/>`,
    end: `<circle cx="128" cy="36" r="9"/><path d="M128 46 L128 88 L116 130 M128 88 L140 130 M128 56 L124 94"/>`,
    arrow: `<path d="M78 24 L144 24" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [124, 92],
  },
  shrug: {
    floor: `<line x1="40" y1="132" x2="180" y2="132" class="eq-line" opacity="0.4"/>`,
    start: `<circle cx="110" cy="38" r="9"/><path d="M110 48 L110 92 L100 130 M110 92 L120 130 M110 58 L90 62 L90 96 M110 58 L130 62 L130 96"/>`,
    end: `<circle cx="110" cy="38" r="9"/><path d="M110 48 L110 92 L100 130 M110 92 L120 130 M110 50 L90 46 L90 82 M110 50 L130 46 L130 82"/>`,
    arrow: `<path d="M76 66 L76 42 M144 66 L144 42" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [110, 50],
  },
  glute_bridge: {
    floor: `<line x1="25" y1="126" x2="195" y2="126" class="eq-line" opacity="0.45"/>`,
    start: `<circle cx="48" cy="116" r="9"/><path d="M58 120 L108 120 L138 98 L156 124"/>`,
    end: `<circle cx="48" cy="116" r="9"/><path d="M58 118 L108 86 L142 86 L156 124"/>`,
    arrow: `<path d="M108 114 L108 74" class="traj-arrow" marker-end="url(#palArr)"/>`,
    muscle: [108, 92],
  },
};

function equipBadgeSvg(equipReq) {
  const eq = Array.isArray(equipReq) ? equipReq : [];
  if (eq.includes("bilanciere")) {
    return `<g opacity="0.85"><line x1="12" y1="20" x2="48" y2="20" class="eq-line"/><rect x="14" y="13" width="5" height="14" rx="1.5" class="eq-fill"/><rect x="41" y="13" width="5" height="14" rx="1.5" class="eq-fill"/></g>`;
  }
  if (eq.includes("manubri")) {
    return `<g opacity="0.85"><line x1="16" y1="20" x2="36" y2="20" class="eq-line"/><rect x="14" y="15" width="4" height="10" rx="1" class="eq-fill"/><rect x="34" y="15" width="4" height="10" rx="1" class="eq-fill"/></g>`;
  }
  if (eq.includes("kettlebell")) {
    return `<g opacity="0.85"><path d="M20 15 A5 5 0 0 1 30 15" class="eq-line"/><circle cx="25" cy="23" r="7" class="eq-fill"/></g>`;
  }
  if (eq.includes("cavi") || eq.includes("macchine")) {
    return `<g opacity="0.85"><rect x="14" y="12" width="16" height="16" rx="2" class="eq-fill"/><circle cx="22" cy="20" r="3" fill="var(--bg)"/></g>`;
  }
  if (eq.includes("sbarra")) {
    return `<g opacity="0.85"><line x1="12" y1="16" x2="42" y2="16" class="eq-line"/><line x1="16" y1="16" x2="16" y2="26" class="eq-line"/><line x1="38" y1="16" x2="38" y2="26" class="eq-line"/></g>`;
  }
  return "";
}

export function renderExerciseDiagram(exercise, opts = {}) {
  ensureDiagramStyles();
  const mode = opts.mode || (opts.compact ? "end" : "loop");
  const compact = Boolean(opts.compact);
  const patKey = (exercise && exercise.movement_pattern) || "push_horizontal";
  const pat = PATTERNS[patKey] || PATTERNS.push_horizontal;
  const [mx, my] = pat.muscle || [110, 80];
  const eqSvg = compact ? "" : equipBadgeSvg(exercise && exercise.equipment_required);

  const svg = `
    <svg class="pal-diag-svg" viewBox="0 0 220 144" aria-label="Schema movimento">
      <defs>
        <marker id="palArr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent, #A6332D)"/>
        </marker>
      </defs>
      ${eqSvg}
      ${pat.floor || ""}
      <g class="pose-start">${pat.start || ""}</g>
      <g class="pose-end">${pat.end || ""}</g>
      ${pat.arrow || ""}
      <circle cx="${mx}" cy="${my}" r="9" class="muscle-ring"/>
      <circle cx="${mx}" cy="${my}" r="3.6" class="muscle-dot"/>
    </svg>
  `;

  if (compact) {
    return `<div class="pal-diag-wrap compact" data-mode="end">${svg}</div>`;
  }

  return `
    <div class="pal-diag-wrap" data-mode="${mode}" data-diag-root="1">
      ${svg}
      <div class="pal-diag-controls">
        <button type="button" class="mini-chip ${mode === "start" ? "active" : ""}" data-diag-mode="start">Inizio</button>
        <button type="button" class="mini-chip ${mode === "end" ? "active" : ""}" data-diag-mode="end">Fine</button>
        <button type="button" class="mini-chip ${mode === "loop" ? "active" : ""}" data-diag-mode="loop">Movimento (loop)</button>
      </div>
    </div>
  `;
}

export function bindDiagramControls(container) {
  const root = container.querySelector("[data-diag-root]");
  if (!root) return;
  root.querySelectorAll("[data-diag-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const m = btn.dataset.diagMode;
      root.setAttribute("data-mode", m);
      root.querySelectorAll("[data-diag-mode]").forEach((b) => b.classList.toggle("active", b.dataset.diagMode === m));
    });
  });
}
