// Modulo SVG stilizzato stile manuale tecnico Svizzero per passaggi di cucina (14 azioni, zero emoji).
// Compatibile sia come script globale (window.CucinaStepDiagrams) sia via helper.
(function (root) {
  const ACTIONS = {
    tagliare: {
      label: "Taglia / Affetta",
      svg: `<line x1="10" y1="48" x2="54" y2="48" stroke="var(--line-strong)" stroke-width="3"/>
            <path d="M18 44 L44 18 L48 22 L28 44 Z" fill="none" stroke="var(--text)" stroke-width="2.5"/>
            <line x1="44" y1="18" x2="52" y2="10" stroke="var(--accent)" stroke-width="3.2" stroke-linecap="round"/>
            <circle cx="20" cy="36" r="3" fill="var(--accent)"/>`,
    },
    soffriggere: {
      label: "Soffriggi / Rosola",
      svg: `<path d="M12 36 H44 L40 46 H16 Z" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="44" y1="36" x2="56" y2="30" stroke="var(--text)" stroke-width="3" stroke-linecap="round"/>
            <path d="M20 28 Q22 22 20 16 M28 28 Q30 22 28 16 M36 28 Q38 22 36 16" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linecap="round"/>`,
    },
    bollire: {
      label: "Bolli / Lessa",
      svg: `<rect x="14" y="24" width="36" height="24" rx="2" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="10" y1="28" x2="14" y2="28" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="50" y1="28" x2="54" y2="28" stroke="var(--text)" stroke-width="2.6"/>
            <circle cx="24" cy="18" r="2.2" fill="var(--accent)"/><circle cx="32" cy="14" r="2.8" fill="var(--accent)"/><circle cx="40" cy="18" r="2" fill="var(--accent)"/>`,
    },
    forno: {
      label: "Forno / Cuoci",
      svg: `<rect x="12" y="14" width="40" height="36" rx="2" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="12" y1="22" x2="52" y2="22" stroke="var(--line-strong)" stroke-width="2"/>
            <rect x="18" y="28" width="28" height="16" fill="none" stroke="var(--accent)" stroke-width="2"/>
            <circle cx="20" cy="18" r="1.6" fill="var(--text)"/><circle cx="27" cy="18" r="1.6" fill="var(--text)"/>`,
    },
    mescolare: {
      label: "Mescola / Manteca",
      svg: `<path d="M14 32 H50 A18 16 0 0 1 14 32 Z" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="36" y1="34" x2="48" y2="12" stroke="var(--text)" stroke-width="2.8" stroke-linecap="round"/>
            <path d="M22 22 A10 6 0 0 1 40 22" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linecap="round"/>`,
    },
    frullare: {
      label: "Frulla / Emulsiona",
      svg: `<path d="M20 16 H44 L40 42 H24 Z" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <rect x="22" y="42" width="20" height="8" fill="none" stroke="var(--line-strong)" stroke-width="2.4"/>
            <path d="M26 30 L38 30 M32 24 L32 36" stroke="var(--accent)" stroke-width="2.4" stroke-linecap="round"/>`,
    },
    marinare: {
      label: "Marina / Riposa",
      svg: `<path d="M14 34 H50 V42 A6 6 0 0 1 44 48 H20 A6 6 0 0 1 14 42 Z" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <circle cx="32" cy="20" r="8" fill="none" stroke="var(--accent)" stroke-width="2"/>
            <path d="M32 16 V20 L35 22" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linecap="round"/>`,
    },
    grigliare: {
      label: "Griglia / Piastra",
      svg: `<rect x="12" y="20" width="40" height="24" rx="2" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="20" y1="20" x2="20" y2="44" stroke="var(--line-strong)" stroke-width="2"/>
            <line x1="28" y1="20" x2="28" y2="44" stroke="var(--line-strong)" stroke-width="2"/>
            <line x1="36" y1="20" x2="36" y2="44" stroke="var(--line-strong)" stroke-width="2"/>
            <line x1="44" y1="20" x2="44" y2="44" stroke="var(--line-strong)" stroke-width="2"/>
            <line x1="16" y1="50" x2="48" y2="50" stroke="var(--accent)" stroke-width="2.8" stroke-linecap="round"/>`,
    },
    saltare_wok: {
      label: "Salta in padella / Wok",
      svg: `<path d="M10 34 Q28 52 46 34" fill="none" stroke="var(--text)" stroke-width="2.8"/>
            <line x1="46" y1="34" x2="56" y2="26" stroke="var(--text)" stroke-width="3" stroke-linecap="round"/>
            <path d="M18 26 Q28 12 38 22" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linecap="round"/>
            <circle cx="38" cy="22" r="2.2" fill="var(--accent)"/>`,
    },
    scolare: {
      label: "Scola / Filtra",
      svg: `<path d="M14 24 H50 A18 14 0 0 1 14 24 Z" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="24" y1="42" x2="24" y2="50" stroke="var(--accent)" stroke-width="2" stroke-linecap="round"/>
            <line x1="32" y1="44" x2="32" y2="52" stroke="var(--accent)" stroke-width="2" stroke-linecap="round"/>
            <line x1="40" y1="42" x2="40" y2="50" stroke="var(--accent)" stroke-width="2" stroke-linecap="round"/>`,
    },
    impiattare: {
      label: "Impiatta / Servi",
      svg: `<ellipse cx="32" cy="40" rx="22" ry="8" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <ellipse cx="32" cy="40" rx="12" ry="4" fill="none" stroke="var(--line-strong)" stroke-width="1.6"/>
            <circle cx="32" cy="36" r="4" fill="var(--accent)"/>`,
    },
    impastare: {
      label: "Impasta / Stendi",
      svg: `<rect x="18" y="26" width="28" height="12" rx="4" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="10" y1="32" x2="18" y2="32" stroke="var(--accent)" stroke-width="3" stroke-linecap="round"/>
            <line x1="46" y1="32" x2="54" y2="32" stroke="var(--accent)" stroke-width="3" stroke-linecap="round"/>`,
    },
    preparare: {
      label: "Prepara / Condisci",
      svg: `<rect x="16" y="24" width="32" height="22" rx="2" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="22" y1="16" x2="42" y2="16" stroke="var(--accent)" stroke-width="2.6" stroke-linecap="round"/>
            <line x1="32" y1="16" x2="32" y2="24" stroke="var(--accent)" stroke-width="2.2"/>`,
    },
    timer_generico: {
      label: "Cuoci / Tempo",
      svg: `<circle cx="32" cy="34" r="16" fill="none" stroke="var(--text)" stroke-width="2.6"/>
            <line x1="26" y1="12" x2="38" y2="12" stroke="var(--text)" stroke-width="2.6" stroke-linecap="round"/>
            <path d="M32 34 V24 M32 34 L40 38" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linecap="round"/>`,
    },
  };

  function detectStepAction(text) {
    const t = String(text || "").toLowerCase();
    if (/(forno|inforn|180°|200°|teglia)/.test(t)) return "forno";
    if (/(frull|emulsion|schiacc)/.test(t)) return "frullare";
    if (/(scol|filtr|sciacqu|strizz)/.test(t)) return "scolare";
    if (/(marin|ripos|ammoll|raffredd|frigo)/.test(t)) return "marinare";
    if (/(grigli|piastr|tosta)/.test(t)) return "grigliare";
    if (/(impast|stend|arrotol|farcisc|forma|rotolo)/.test(t)) return "impastare";
    if (/(wok|salta|fuoco vivo|fuoco alto)/.test(t)) return "saltare_wok";
    if (/(soffrigg|rosol|dorat|appass|padella)/.test(t)) return "soffriggere";
    if (/(boll|less|sobboll|cuoci la pasta|cuoci il riso|cuoci i noodles|sbollent|vapore)/.test(t)) return "bollire";
    if (/(tagli|affett|trit|sbucc|dadini|julienne|rondelle|spicchi)/.test(t)) return "tagliare";
    if (/(mescol|mantec|sbatt|stempera|monta|incorpor|unisci)/.test(t)) return "mescolare";
    if (/(servi|impiatt|guarnisc|completa|spolvera|disponi)/.test(t)) return "impiattare";
    if (/(condisc|sala|pepe|infarina|prepara|versa)/.test(t)) return "preparare";
    return "timer_generico";
  }

  function renderStepDiagram(text, opts) {
    const size = (opts && opts.size) || 52;
    const key = (opts && opts.actionKey) || detectStepAction(text);
    const info = ACTIONS[key] || ACTIONS.timer_generico;
    return `
      <div style="width:${size}px;height:${size}px;flex-shrink:0;border:var(--border);background:var(--surface);display:flex;align-items:center;justify-content:center;" title="${info.label}">
        <svg viewBox="0 0 64 64" width="${size - 6}" height="${size - 6}" aria-label="${info.label}">${info.svg}</svg>
      </div>`;
  }

  root.CucinaStepDiagrams = { ACTIONS, detectStepAction, renderStepDiagram };
})(typeof window !== "undefined" ? window : globalThis);
