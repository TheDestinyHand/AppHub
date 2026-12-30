/* Mascotte "Focus" (gatto nero SVG semantico animato) + Barra FocusProgress. Zero dipendenze. */
(function () {
  "use strict";

  function _svgHead(size, state, cls) {
    const px = Math.max(18, Math.min(160, Number(size) || 44));
    return `<svg viewBox="0 0 64 64" width="${px}" height="${px}" class="focus-mascot focus-mascot-${state} ${cls || ""}" aria-hidden="true" role="img">`;
  }

  function _catSvg(state, size, cls) {
    const st = String(state || "idle").toLowerCase();
    let eyes = "";
    let extra = "";
    let ears = "M16 26 L12 9 L28 19 Q32 17 36 19 L52 9 L48 26";
    if (st === "working") {
      eyes = `<g class="mascot-eyes"><circle cx="24" cy="34" r="3.4" fill="var(--mascot-eye)"/><circle cx="40" cy="34" r="3.4" fill="var(--mascot-eye)"/></g>`;
    } else if (st === "algo") {
      eyes = `<path d="M19 34 Q24 37 29 34" fill="none" stroke="var(--mascot-eye)" stroke-width="2.6" stroke-linecap="round"/><path d="M35 34 Q40 37 45 34" fill="none" stroke="var(--mascot-eye)" stroke-width="2.6" stroke-linecap="round"/>`;
    } else if (st === "pc") {
      ears = "M16 26 L10 6 L28 19 Q32 17 36 19 L54 6 L48 26";
      eyes = `<g class="mascot-eyes"><ellipse cx="24" cy="34" rx="3.4" ry="3.8" fill="var(--mascot-eye)"/><ellipse cx="40" cy="34" rx="3.4" ry="3.8" fill="var(--mascot-eye)"/></g>`;
      extra = `<circle cx="52" cy="14" r="4" fill="var(--mascot-accent)" opacity="0.9"/>`;
    } else if (st === "termux") {
      eyes = `<g class="mascot-eyes"><rect x="20" y="32" width="8" height="4" rx="2" fill="var(--mascot-eye)"/><rect x="36" y="32" width="8" height="4" rx="2" fill="var(--mascot-eye)"/></g>`;
      extra = `<circle cx="32" cy="48" r="2.2" fill="var(--mascot-accent)"/>`;
    } else if (st === "debug") {
      eyes = `<g class="mascot-eyes"><circle cx="24" cy="34" r="3" fill="var(--mascot-eye)"/><circle cx="40" cy="34" r="3" fill="var(--mascot-eye)"/></g>`;
      extra = `<path d="M47 45 L55 53 M53 43 a4 4 0 0 1 -5 5" fill="none" stroke="var(--mascot-accent)" stroke-width="2.8" stroke-linecap="round"/>`;
    } else if (st === "offline" || st === "error") {
      eyes = `<g class="mascot-eyes"><circle cx="22" cy="34" r="2.9" fill="var(--mascot-eye)"/><circle cx="38" cy="34" r="2.9" fill="var(--mascot-eye)"/></g>`;
      extra = `<text x="51" y="20" font-size="16" font-weight="800" fill="var(--mascot-accent)" text-anchor="middle">?</text>`;
    } else {
      eyes = `<g class="mascot-eyes"><ellipse cx="24" cy="34" rx="3.2" ry="3.4" fill="var(--mascot-eye)"/><ellipse cx="40" cy="34" rx="3.2" ry="3.4" fill="var(--mascot-eye)"/></g>`;
    }

    return (
      _svgHead(size, st, cls) +
      `<g class="mascot-body-grp">` +
      `<path d="${ears} C56 32 54 48 44 53 Q32 58 20 53 C10 48 8 32 16 26 Z" fill="var(--mascot-body)" stroke="var(--mascot-rim)" stroke-width="2" stroke-linejoin="round"/>` +
      eyes +
      `<path d="M29 41 L32 44 L35 41" fill="none" stroke="var(--mascot-accent)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>` +
      extra +
      `</g></svg>`
    );
  }

  function _fmtMMSS(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  window.FocusMascot = {
    render(state = "idle", opts = {}) {
      const size = opts.size || 44;
      const cls = opts.className || "";
      return _catSvg(state, size, cls);
    },
    react(el) {
      if (!el) return;
      const svg = el.matches && el.matches("svg.focus-mascot") ? el : el.querySelector("svg.focus-mascot");
      if (!svg) return;
      svg.classList.remove("is-poked", "mascot-tap-react");
      void svg.offsetWidth;
      svg.classList.add("is-poked", "mascot-tap-react");
      setTimeout(() => svg.classList.remove("is-poked", "mascot-tap-react"), 450);
    },
    renderEmpty(title = "Ancora nessun dato", hint = "Questa sezione è pronta: crea il primo elemento per iniziare.", ctaLabel = "", ctaId = "") {
      const cat = _catSvg("idle", 56, "mascot-empty");
      const btn = ctaLabel ? `<button type="button" class="btn sm primary" id="${ctaId}" style="margin-top:10px;border-radius:999px;padding:7px 16px;">${ctaLabel}</button>` : "";
      return `<div class="focus-empty-state" style="text-align:center;padding:24px 16px;border-radius:var(--radius-lg,24px);background:var(--surface-low,var(--surface));">${cat}<div style="font-size:14px;font-weight:700;margin-top:8px;">${title}</div><div class="muted" style="font-size:12.5px;margin-top:4px;max-width:300px;margin-inline:auto;">${hint}</div>${btn}</div>`;
    },
  };

  window.FocusProgress = {
    render({ current = 0, total = 0, elapsedSec = 0, label = "", engineState = "working", indeterminate = false } = {}) {
      const isInd = Boolean(indeterminate || total <= 0);
      const pct = isInd ? 0 : Math.max(2, Math.min(100, Math.round((current / Math.max(1, total)) * 100)));
      const countTxt = total > 0 ? `${current}/${total}` : "";
      const safeLabel = String(label || "Elaborazione…").replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", "\"": "&quot;" }[c]));
      return `
        <div class="focus-prog ${isInd ? "is-indeterminate" : ""}">
          <div class="focus-prog-head">
            <span class="focus-prog-label">${safeLabel}</span>
            <span class="focus-prog-meta">${countTxt ? `${countTxt} · ` : ""}${_fmtMMSS(elapsedSec)}</span>
          </div>
          <div class="focus-prog-track">
            <div class="focus-prog-fill" style="${isInd ? "" : `width:${pct}%;`}"></div>
            <div class="focus-prog-cat" style="${isInd ? "" : `left:calc(${pct}% - 12px);`}">${_catSvg(engineState, 22, "focus-prog-cat-svg")}</div>
          </div>
        </div>`;
    },
  };
})();
