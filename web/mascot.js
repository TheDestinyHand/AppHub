/* Mascotte "Focus" — Motore 2.5D a 5 livelli (PNG trasparenti + fallback SVG zero-dipendenze) + FocusProgress. */
(function () {
  "use strict";

  const MASCOTS = new Map();
  const SILENT_KEY = "apphub_silent_room";
  const SILENT_UNTIL_KEY = "quiet_until_ts";
  const LEGACY_SILENT_UNTIL_KEY = "apphub_silent_until";
  let _silentTickTimer = null;

  MASCOTS.set("focus_cat", {
    id: "focus_cat",
    name: "Focus (Gatto Nero)",
    author: "AppHub",
    version: "2.0.0",
    builtin: true,
    useRaster: true,
    sprites: {
      main: "/assets/mascots/focus_cat/main.png?v=1.14.0-beta.51",
      sleep: "/assets/mascots/focus_cat/sleep.png?v=1.14.0-beta.51",
      tail: "/assets/mascots/focus_cat/tail.png?v=1.14.0-beta.51",
    },
  });

  function _getActiveId() {
    try {
      const fromAp = window.MorningAppearance && window.MorningAppearance.get && window.MorningAppearance.get().mascot_id;
      if (fromAp && MASCOTS.has(fromAp)) return fromAp;
    } catch (_) {}
    return "focus_cat";
  }

  function _getSilentUntil() {
    try {
      return Number(localStorage.getItem(SILENT_UNTIL_KEY) || localStorage.getItem(LEGACY_SILENT_UNTIL_KEY) || 0);
    } catch (_) {
      return 0;
    }
  }

  function _getSilentRemainingSec() {
    const until = _getSilentUntil();
    if (until <= 0) return 0;
    const diff = Math.ceil((until - Date.now()) / 1000);
    return diff > 0 ? diff : 0;
  }

  function _updateSilentBanner() {
    const banner = document.getElementById("quietTimerBanner");
    const txt = document.getElementById("quietTimerText");
    const rem = _getSilentRemainingSec();
    const sheetTimer = document.getElementById("fmSilentTimerVal");
    if (rem > 0) {
      const mmss = _fmtMMSS(rem);
      if (banner && txt) {
        txt.textContent = `Stanza Silenziosa · ${mmss}`;
        banner.classList.remove("hidden");
      }
      if (sheetTimer) sheetTimer.textContent = mmss;
      document.body.classList.add("silent-room");
    } else {
      if (banner) banner.classList.add("hidden");
      if (_getSilentUntil() > 0 || localStorage.getItem(SILENT_KEY) === "1") {
        _stopSilentRoom(true);
      }
    }
  }

  function _ensureSilentTicker() {
    if (_silentTickTimer) return;
    _silentTickTimer = setInterval(() => {
      if (_getSilentRemainingSec() > 0) {
        _updateSilentBanner();
      } else {
        clearInterval(_silentTickTimer);
        _silentTickTimer = null;
        if (_getSilentUntil() > 0 || localStorage.getItem(SILENT_KEY) === "1") {
          _stopSilentRoom(true);
        }
      }
    }, 1000);
  }

  function _startSilentRoom(minutes = 15) {
    const until = Date.now() + Math.max(1, Number(minutes) || 15) * 60 * 1000;
    try {
      localStorage.setItem(SILENT_KEY, "1");
      localStorage.setItem(SILENT_UNTIL_KEY, String(until));
      localStorage.removeItem(LEGACY_SILENT_UNTIL_KEY);
    } catch (_) {}
    document.body.classList.add("silent-room");
    if (window.FocusMascot) window.FocusMascot.setGlobalPose("sleep");
    _updateSilentBanner();
    _ensureSilentTicker();
  }

  function _stopSilentRoom(showToast = true) {
    if (_silentTickTimer) {
      clearInterval(_silentTickTimer);
      _silentTickTimer = null;
    }
    try {
      localStorage.removeItem(SILENT_KEY);
      localStorage.removeItem(SILENT_UNTIL_KEY);
      localStorage.removeItem(LEGACY_SILENT_UNTIL_KEY);
    } catch (_) {}
    document.body.classList.remove("silent-room");
    const banner = document.getElementById("quietTimerBanner");
    if (banner) banner.classList.add("hidden");
    if (window.FocusMascot) window.FocusMascot.setGlobalPose("idle");
    if (showToast && typeof window.toast === "function") window.toast("Stanza Silenziosa terminata");
  }

  function _isSilentRoom() {
    try {
      const until = _getSilentUntil();
      if (until > 0) {
        if (Date.now() < until) return true;
        localStorage.removeItem(SILENT_KEY);
        localStorage.removeItem(SILENT_UNTIL_KEY);
        localStorage.removeItem(LEGACY_SILENT_UNTIL_KEY);
        return false;
      }
      if (localStorage.getItem(SILENT_KEY) === "1") {
        localStorage.removeItem(SILENT_KEY);
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  function _accessoryForState(state, explicit) {
    if (explicit) return String(explicit).toLowerCase();
    const st = String(state || "").toLowerCase();
    if (st === "ai" || st === "working" || st === "pc" || st === "termux" || st === "palestra") return "headphones";
    if (st === "cucina" || st === "chef") return "chef";
    if (st === "rain" || st === "meteo") return "umbrella";
    if (st === "orto" || st === "leaf") return "leaf";
    if (st === "debug" || st === "diagnostica") return "wrench";
    return "";
  }

  function _accessorySvg(acc) {
    if (!acc) return "";
    if (acc === "headphones") {
      return `<svg viewBox="0 0 64 64" class="fm-acc fm-acc-headphones" aria-hidden="true"><path d="M16 30 C16 14 48 14 48 30" fill="none" stroke="var(--mascot-accent, #D52B1E)" stroke-width="3.2" stroke-linecap="round"/><rect x="12" y="26" width="7" height="12" rx="3.5" fill="var(--mascot-accent, #D52B1E)"/><rect x="45" y="26" width="7" height="12" rx="3.5" fill="var(--mascot-accent, #D52B1E)"/></svg>`;
    }
    if (acc === "chef") {
      return `<svg viewBox="0 0 64 64" class="fm-acc fm-acc-chef" aria-hidden="true"><path d="M22 18 C16 18 16 10 23 10 C25 5 39 5 41 10 C48 10 48 18 42 18 Z" fill="#F8F8F8" stroke="rgba(0,0,0,0.22)" stroke-width="1.4"/><rect x="22" y="16" width="20" height="5" rx="1.5" fill="#F1F1F1" stroke="rgba(0,0,0,0.2)" stroke-width="1.2"/></svg>`;
    }
    if (acc === "umbrella") {
      return `<svg viewBox="0 0 64 64" class="fm-acc fm-acc-umbrella" aria-hidden="true"><path d="M36 16 Q50 8 60 22 Z" fill="var(--mascot-accent, #4C8BF5)"/><path d="M48 18 L44 34" stroke="#E5E7EB" stroke-width="1.8" stroke-linecap="round"/></svg>`;
    }
    if (acc === "leaf") {
      return `<svg viewBox="0 0 64 64" class="fm-acc fm-acc-leaf" aria-hidden="true"><path d="M32 14 C38 6 48 8 46 16 C40 20 34 18 32 14 Z" fill="#4F9A65"/><path d="M32 16 L32 21" stroke="#366E46" stroke-width="1.8" stroke-linecap="round"/></svg>`;
    }
    if (acc === "wrench") {
      return `<svg viewBox="0 0 64 64" class="fm-acc fm-acc-wrench" aria-hidden="true"><path d="M44 40 L55 51 M46 37 a5 5 0 0 0 -6 6" fill="none" stroke="var(--mascot-accent, #E68A1E)" stroke-width="3" stroke-linecap="round"/></svg>`;
    }
    return "";
  }

  function _catSvgFallback(state, size, cls) {
    const st = String(state || "idle").toLowerCase();
    const ears = "M16 26 L12 9 L28 19 Q32 17 36 19 L52 9 L48 26";
    const eyes = st === "sleep"
      ? `<path d="M19 35 Q24 38 29 35" fill="none" stroke="var(--mascot-eye)" stroke-width="2.4" stroke-linecap="round"/><path d="M35 35 Q40 38 45 35" fill="none" stroke="var(--mascot-eye)" stroke-width="2.4" stroke-linecap="round"/>`
      : `<g class="mascot-eyes"><ellipse cx="24" cy="34" rx="3.2" ry="3.4" fill="var(--mascot-eye)"/><ellipse cx="40" cy="34" rx="3.2" ry="3.4" fill="var(--mascot-eye)"/></g>`;
    return `<svg viewBox="0 0 64 64" width="${size}" height="${size}" class="focus-mascot focus-mascot-${st} ${cls || ""}" aria-hidden="true"><g class="mascot-body-grp"><path d="${ears} C56 32 54 48 44 53 Q32 58 20 53 C10 48 8 32 16 26 Z" fill="var(--mascot-body)" stroke="var(--mascot-rim)" stroke-width="2" stroke-linejoin="round"/>${eyes}<path d="M29 41 L32 44 L35 41" fill="none" stroke="var(--mascot-accent)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></g></svg>`;
  }

  function _renderMascotMarkup(state = "idle", opts = {}) {
    const pack = MASCOTS.get(opts.mascotId || _getActiveId()) || MASCOTS.get("focus_cat");
    const size = Math.max(20, Math.min(160, Number(opts.size) || 48));
    const cls = opts.className || "";
    const effState = _isSilentRoom() ? "sleep" : String(state || "idle").toLowerCase();
    const acc = _accessoryForState(effState, opts.accessory);

    if (!pack.useRaster || !pack.sprites || !pack.sprites.main) {
      return _catSvgFallback(effState, size, cls);
    }

    const bodySrc = effState === "sleep" && pack.sprites.sleep ? pack.sprites.sleep : pack.sprites.main;
    const tailSrc = pack.sprites.tail || "";
    const fxHtml = effState === "sleep"
      ? `<span class="fm-fx-z fm-fx-z1">z</span><span class="fm-fx-z fm-fx-z2">z</span>`
      : "";
    const errFallback = `this.parentNode && this.parentNode.classList.add('fm-use-fallback');`;
    const isOffline = effState === "offline" || effState === "error";

    const showTail = tailSrc && effState !== "sleep";
    return (
      `<span class="fm-stage focus-mascot focus-mascot-${effState} ${isOffline ? "is-tilted" : ""} ${cls}" style="width:${size}px;aspect-ratio:16/9;" data-fm-state="${effState}">` +
        (showTail ? `<img src="${tailSrc}" class="fm-layer fm-layer-tail" alt="" aria-hidden="true" draggable="false" onerror="this.style.display='none'" />` : "") +
        `<img src="${bodySrc}" class="fm-layer fm-layer-body" alt="" aria-hidden="true" draggable="false" onerror="${errFallback}" />` +
        (effState !== "sleep" ? `<span class="fm-layer fm-layer-eyes" aria-hidden="true"><span class="fm-eyelid fm-eyelid-l"></span><span class="fm-eyelid fm-eyelid-r"></span></span>` : "") +
        (acc ? `<span class="fm-layer fm-layer-acc" aria-hidden="true">${_accessorySvg(acc)}</span>` : "") +
        `<span class="fm-layer fm-layer-fx" aria-hidden="true">${fxHtml}</span>` +
        `<span class="fm-fallback-svg" aria-hidden="true">${_catSvgFallback(effState, size, "")}</span>` +
      `</span>`
    );
  }

  function _sparkleBurst(el) {
    if (!el || !el.getBoundingClientRect) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const rect = el.getBoundingClientRect();
    for (let i = 0; i < 5; i++) {
      const sp = document.createElement("span");
      sp.className = "mascot-sparkle";
      const ang = (Math.PI * 2 * i) / 5 + Math.random() * 0.4;
      const dist = 16 + Math.random() * 14;
      sp.style.left = `${rect.left + rect.width / 2}px`;
      sp.style.top = `${rect.top + rect.height / 2}px`;
      sp.style.setProperty("--dx", `${Math.cos(ang) * dist}px`);
      sp.style.setProperty("--dy", `${Math.sin(ang) * dist}px`);
      document.body.appendChild(sp);
      setTimeout(() => sp.remove(), 460);
    }
  }

  function _startLaserGame(anchorEl) {
    const old = document.getElementById("focusLaserDot");
    if (old) old.remove();
    const dot = document.createElement("div");
    dot.id = "focusLaserDot";
    dot.className = "focus-laser-dot";
    dot.style.left = `${Math.round(window.innerWidth * 0.5)}px`;
    dot.style.top = `${Math.round(window.innerHeight * 0.45)}px`;
    document.body.appendChild(dot);

    const target = (anchorEl && anchorEl.querySelector(".fm-stage")) || anchorEl || document.querySelector(".fm-stage");
    if (target) target.classList.add("is-chasing");

    const onMove = (ev) => {
      const pt = ev.touches ? ev.touches[0] : ev;
      if (!pt) return;
      dot.style.left = `${pt.clientX}px`;
      dot.style.top = `${pt.clientY}px`;
      const curTarget = target || document.querySelector(".fm-stage");
      if (curTarget && curTarget.getBoundingClientRect) {
        const r = curTarget.getBoundingClientRect();
        const dx = pt.clientX - (r.left + r.width / 2);
        const tilt = Math.max(-14, Math.min(14, dx / 20));
        curTarget.style.setProperty("--fm-tilt", `${tilt.toFixed(1)}deg`);
      }
    };
    const cleanup = () => {
      dot.remove();
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("touchmove", onMove);
      const curTarget = target || document.querySelector(".fm-stage");
      if (curTarget) {
        curTarget.classList.remove("is-chasing");
        curTarget.style.removeProperty("--fm-tilt");
      }
    };
    document.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("touchmove", onMove, { passive: true });
    dot.addEventListener("click", cleanup, { once: true });
    setTimeout(cleanup, 12000);
  }

  function _openQuickSheet(anchorEl) {
    const uiMode = localStorage.getItem("apphub_ui_mode") || "basic";
    const silent = _isSilentRoom();
    const gpsPill = (document.getElementById("gpsPillBtn") && document.getElementById("gpsPillBtn").textContent) || "Auto";
    const verEl = document.getElementById("gsVerLabel");
    const verTxt = (verEl && verEl.textContent) || "—";
    const html = `
      <div style="display:grid;gap:10px;padding:4px 0;">
        <div style="display:flex;align-items:center;gap:10px;">
          ${_renderMascotMarkup(silent ? "sleep" : "curious", { size: 46 })}
          <div>
            <div style="font-weight:700;font-size:14px;">Focus</div>
            <div class="muted" style="font-size:11.5px;">${uiMode === "expert" ? "Esperto" : "Basica"} · GPS: ${gpsPill} · ${verTxt}</div>
          </div>
        </div>
        <button type="button" id="fmSilentBtn" class="btn sm ${silent ? "danger" : "primary"}" style="width:100%;">
          ${silent ? `Disattiva (<span id="fmSilentTimerVal" style="font-variant-numeric:tabular-nums;">${_fmtMMSS(_getSilentRemainingSec())}</span>)` : "Stanza Silenziosa (15m)"}
        </button>
        <button type="button" id="fmLaserBtn" class="btn sm" style="width:100%;">Gioca col puntino</button>
      </div>`;

    const bind = (closeFn) => {
      const sb = document.getElementById("fmSilentBtn");
      if (sb) {
        sb.onclick = () => {
          if (_isSilentRoom()) {
            _stopSilentRoom(true);
          } else {
            _startSilentRoom(15);
            if (typeof window.toast === "function") window.toast("Stanza Silenziosa attiva (15m)");
          }
          if (closeFn) closeFn();
        };
      }
      const lb = document.getElementById("fmLaserBtn");
      if (lb) {
        lb.onclick = () => {
          if (closeFn) closeFn();
          _startLaserGame(anchorEl);
        };
      }
    };

    if (window.AppHubSheet && typeof window.AppHubSheet.open === "function") {
      window.AppHubSheet.open({ title: "Focus", html, onMount: () => bind(() => window.AppHubSheet.close()) });
    } else if (typeof window.openModal === "function") {
      window.openModal(html);
      bind(() => window.closeModal && window.closeModal());
    }
  }

  function _fmtMMSS(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  window.FocusMascot = {
    register(pack) {
      if (!pack || !pack.id) return false;
      MASCOTS.set(String(pack.id), { ...pack });
      return true;
    },
    list() {
      return Array.from(MASCOTS.values()).map((m) => ({
        id: m.id,
        name: m.name,
        author: m.author || "custom",
        version: m.version || "1.0.0",
        builtin: Boolean(m.builtin),
        useRaster: Boolean(m.useRaster),
      }));
    },
    getActiveId: _getActiveId,
    isSilentRoom: _isSilentRoom,
    startSilentRoom: _startSilentRoom,
    stopSilentRoom: _stopSilentRoom,
    getSilentRemainingSec: _getSilentRemainingSec,
    updateSilentBanner: _updateSilentBanner,
    render(state = "idle", opts = {}) {
      return _renderMascotMarkup(state, opts);
    },
    react(el) {
      if (!el) return;
      const node = el.matches && el.matches(".focus-mascot") ? el : el.querySelector(".focus-mascot");
      if (!node) return;
      node.classList.remove("is-poked", "mascot-tap-react");
      void node.offsetWidth;
      node.classList.add("is-poked", "mascot-tap-react");
      try { if (navigator.vibrate) navigator.vibrate(8); } catch (_) {}
      setTimeout(() => node.classList.remove("is-poked", "mascot-tap-react"), 420);
    },
    setGlobalPose(state = "idle", accessory = "") {
      document.querySelectorAll("[data-mascot-size]").forEach((slot) => {
        const size = Number(slot.dataset.mascotSize || 44);
        slot.innerHTML = _renderMascotMarkup(state, { size, accessory });
      });
    },
    bounce() {
      document.querySelectorAll(".focus-mascot").forEach((n) => this.react(n));
    },
    bindInteractive(el, opts = {}) {
      if (!el || el.dataset.fmBound === "1") return;
      el.dataset.fmBound = "1";
      const size = Number(opts.size || el.dataset.mascotSize || 48);
      el.dataset.mascotSize = String(size);
      let pressTimer = null;
      let longPressed = false;
      let idleT1 = null;
      let idleT2 = null;

      const resetIdle = () => {
        if (idleT1) clearTimeout(idleT1);
        if (idleT2) clearTimeout(idleT2);
        if (_isSilentRoom()) return;
        idleT1 = setTimeout(() => {
          if (el.isConnected && !_isSilentRoom()) el.innerHTML = _renderMascotMarkup("curious", { size });
        }, 15000);
        idleT2 = setTimeout(() => {
          if (el.isConnected) el.innerHTML = _renderMascotMarkup("sleep", { size });
        }, 45000);
      };

      const startPress = () => {
        longPressed = false;
        pressTimer = setTimeout(() => {
          longPressed = true;
          if (typeof opts.onLongPress === "function") opts.onLongPress(el);
          else _openQuickSheet(el);
        }, 520);
      };
      const cancelPress = () => {
        if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; }
      };

      el.addEventListener("pointerdown", startPress);
      el.addEventListener("pointerup", () => {
        cancelPress();
        if (!longPressed) {
          const curStage = el.querySelector(".fm-stage");
          if (curStage && curStage.dataset.fmState === "sleep" && !_isSilentRoom()) {
            el.innerHTML = _renderMascotMarkup("idle", { size });
          }
          this.react(el);
          resetIdle();
        }
      });
      el.addEventListener("pointerleave", cancelPress);
      el.addEventListener("pointercancel", cancelPress);
      resetIdle();
    },
    renderEmpty(title = "Ancora nessun dato", hint = "Questa sezione è pronta: crea il primo elemento per iniziare.", ctaLabel = "", ctaId = "") {
      const cat = _renderMascotMarkup("idle", { size: 64, className: "mascot-empty" });
      const btn = ctaLabel ? `<button type="button" class="btn sm primary" id="${ctaId}" style="margin-top:10px;border-radius:999px;padding:7px 16px;">${ctaLabel}</button>` : "";
      return `<div class="focus-empty-state" style="text-align:center;padding:24px 16px;border-radius:var(--radius-lg,24px);background:var(--surface-low,var(--surface));">${cat}<div style="font-size:14px;font-weight:700;margin-top:8px;">${title}</div><div class="muted" style="font-size:12.5px;margin-top:4px;max-width:300px;margin-inline:auto;">${hint}</div>${btn}</div>`;
    },
  };

  function _runnerCatSvg() {
    return `<svg viewBox="0 0 24 20" width="22" height="18" class="fm-runner-cat" aria-hidden="true"><path d="M5 12c0-3 2.5-5 6-5h3l1.5-3.5 2 1.8 1.5-1.2L20 8c0 2.5-1 4-2.5 4.8L18 17h-2l-.8-3h-4.4L10 17H8l.5-3.2C6.5 13.5 5 13 5 12Z" fill="var(--accent-text, #F4F4F6)"/><circle cx="17.2" cy="8.2" r="0.8" fill="var(--bg, #0D0E12)"/></svg>`;
  }

  window.FocusProgress = {
    render({ current = 0, total = 0, elapsedSec = 0, label = "", engineState = "working", indeterminate = false } = {}) {
      const isInd = Boolean(indeterminate || total <= 0);
      const rawPct = isInd ? 0 : Math.round((current / Math.max(1, total)) * 100);
      const pct = isInd ? 0 : Math.max(rawPct >= 1 ? 6 : 2, Math.min(100, rawPct));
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
            <div class="focus-prog-cat" style="${isInd ? "" : `left:calc(${pct}% - 12px);`}">${_runnerCatSvg()}</div>
          </div>
        </div>`;
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    const stopBtn = document.getElementById("quietTimerStopBtn");
    if (stopBtn) stopBtn.addEventListener("click", () => _stopSilentRoom(true));
    if (_isSilentRoom()) {
      document.body.classList.add("silent-room");
      _updateSilentBanner();
      _ensureSilentTicker();
    }
  }, { once: true });
})();
