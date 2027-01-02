(() => {
  const state = {
    online: false,
    health: null,
    cards: [],
    cardHistory: [],
    digest: null,
    activeStatus: null,
    fallbackMenu: null,
    selectedEnergy: "normale",
    resetMenuActive: false,
    slotShuffleIdx: { piatto: -1, contorno: -1, dessert: -1 },
    menuProgress: {},
    menuDate: "",
    keptToday: [],
    draftMeta: {},
    libSection: "archivio",
    skillFilter: "da_imparare",
    newsFilter: localStorage.getItem("mai_news_filter") || "unread",
    activeTab: localStorage.getItem("mai_active_tab") || "oggi",
    skillsCache: [],
    mediaRecorder: null,
    audioChunks: [],
    pluginsCache: [],
    activeSubApp: null,
  };

  const $ = (id) => document.getElementById(id);

  function _syncThemeBtn(theme) {
    const btn = $("themeToggleBtn");
    if (btn) btn.textContent = theme === "light" ? "SCURO" : "CHIARO";
  }

  function applyTheme(mode, sync = true) {
    const next = mode === "light" ? "light" : "dark";
    if (window.MorningAppearance) {
      window.MorningAppearance.set({ theme: next }, { sync });
    } else {
      document.documentElement.dataset.theme = next;
    }
    _syncThemeBtn(next);
  }

  _syncThemeBtn((window.MorningAppearance && window.MorningAppearance.get().theme) || "dark");
  window.addEventListener("morningai:appearance", (ev) => {
    _syncThemeBtn((ev.detail && ev.detail.theme) || "dark");
  });
  if ($("themeToggleBtn")) {
    $("themeToggleBtn").addEventListener("click", () => {
      const cur = (window.MorningAppearance && window.MorningAppearance.get().theme) || "dark";
      applyTheme(cur === "light" ? "dark" : "light");
    });
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function stripHtml(s) {
    return String(s == null ? "" : s)
      .replace(/<script[\s\S]*?<\/script>/gi, " ")
      .replace(/<style[\s\S]*?<\/style>/gi, " ")
      .replace(/<[^>]+>/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function renderSafeMd(s) {
    const clean = esc(stripHtml(s));
    return clean
      .replace(/^#{1,6}\s+(.+)$/gm, "<strong>$1</strong>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function uniqueBadges(card) {
    if (card.type === "menu") {
      return [{ label: "MENU", cls: "" }];
    }
    const out = [];
    const seen = new Set();
    const push = (label, cls = "") => {
      const k = String(label || "").trim().toLowerCase();
      if (!k || seen.has(k)) return;
      seen.add(k);
      out.push({ label: String(label).trim(), cls });
    };
    push(card.type);
    push(card.intent_bucket || "utile", card.intent_bucket || "utile");
    if (card.source && card.source.toLowerCase() !== String(card.type || "").toLowerCase()) {
      push(card.source);
    }
    return out;
  }

  function toast(msg, ms = 2400) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove("show"), ms);
  }

  // Circuit breaker offline & cache moduli ES + barra task globali
  let _serverDownUntil = 0;
  const _pluginModules = new Map();
  let _hubCache = { ts: 0, plugins: null, summaries: null };
  const HUB_TTL_MS = 40000;

  window.addEventListener("online", () => {
    _serverDownUntil = 0;
  });

  const MaiTasks = (() => {
    const active = new Map();
    let _timer = null;

    function _ensureBar() {
      let bar = document.getElementById("maiTasksBar");
      if (!bar) {
        bar = document.createElement("div");
        bar.id = "maiTasksBar";
        bar.style.cssText = "position:fixed;left:10px;right:10px;bottom:66px;z-index:920;display:flex;flex-direction:column;gap:6px;pointer-events:none;";
        if (document.body) document.body.appendChild(bar);
      }
      return bar;
    }

    function _render() {
      const bar = _ensureBar();
      if (!bar) return;
      if (!active.size) {
        bar.innerHTML = "";
        if (_timer) { clearInterval(_timer); _timer = null; }
        return;
      }
      const now = Date.now();
      bar.innerHTML = Array.from(active.values()).map((t) => {
        const secs = Math.max(0, Math.round((now - t.startedAt) / 1000));
        const borderCol = t.state === "error" ? "var(--danger,#D52B1E)" : (t.state === "done" ? "var(--ok,#22C55E)" : "var(--line-strong,#3F3F46)");
        const dot = t.state === "running"
          ? `<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--accent,#D52B1E);flex-shrink:0;"></span>`
          : (t.state === "done" ? `<span style="color:var(--ok,#22C55E);">✓</span>` : `<span style="color:var(--danger,#D52B1E);">!</span>`);
        const openBtn = t.route ? `<button type="button" data-mt-open="${esc(t.id)}" class="btn sm ghost" style="padding:2px 6px;font-size:11px;">Apri</button>` : "";
        return `
          <div style="pointer-events:auto;display:flex;align-items:center;gap:8px;background:var(--surface,#141414);border:1px solid ${borderCol};padding:7px 10px;font-size:12px;color:var(--text,#F4F4F0);">
            ${dot}
            <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(t.label)}</span>
            <span style="font-variant-numeric:tabular-nums;color:var(--text-muted,#A1A1AA);font-size:11px;">${secs}s</span>
            ${openBtn}
            <button type="button" data-mt-close="${esc(t.id)}" class="btn sm ghost" style="padding:2px 6px;font-size:11px;">×</button>
          </div>`;
      }).join("");
      bar.querySelectorAll("[data-mt-close]").forEach((b) => {
        b.addEventListener("click", () => {
          active.delete(b.dataset.mtClose);
          _render();
        });
      });
      bar.querySelectorAll("[data-mt-open]").forEach((b) => {
        b.addEventListener("click", () => {
          const item = active.get(b.dataset.mtOpen);
          if (item && item.route) location.hash = item.route;
          active.delete(b.dataset.mtOpen);
          _render();
        });
      });
      if (!_timer && Array.from(active.values()).some((t) => t.state === "running")) {
        _timer = setInterval(_render, 1000);
      }
    }

    return {
      start({ id, label, pluginId = "", route = "" }) {
        const key = id || `task_${Date.now()}`;
        active.set(key, { id: key, label: label || "Operazione in corso…", pluginId, route, state: "running", startedAt: Date.now() });
        _render();
        return key;
      },
      update(id, label) {
        const t = active.get(id);
        if (!t) return;
        t.label = label;
        _render();
      },
      finish(id, { ok = true, message = "", route = "" } = {}) {
        const t = active.get(id);
        if (!t) return;
        t.state = ok ? "done" : "error";
        if (message) t.label = message;
        if (route) t.route = route;
        _render();
        if (ok) {
          setTimeout(() => {
            if (active.get(id) && active.get(id).state === "done") {
              active.delete(id);
              _render();
            }
          }, 5000);
        }
      },
      fail(id, errorMessage) {
        const t = active.get(id);
        if (!t) {
          active.set(id || `err_${Date.now()}`, { id: id || "err", label: errorMessage || "Operazione fallita", state: "error", startedAt: Date.now() });
        } else {
          t.state = "error";
          t.label = errorMessage || "Operazione fallita";
        }
        _render();
      },
      list() { return Array.from(active.values()); },
    };
  })();
  window.MaiTasks = MaiTasks;

  async function api(path, options = {}) {
    const isMut = options.method && options.method.toUpperCase() !== "GET";
    if (!isMut && !options.noCircuitBreak && (navigator.onLine === false || Date.now() < _serverDownUntil)) {
      throw new Error("offline_circuit_open");
    }
    const headers = {
      ...(options.body instanceof Blob || options.body instanceof ArrayBuffer ? {} : { "Content-Type": "application/json" }),
      "X-MorningAI-CSRF": "1",
      ...(options.headers || {}),
    };
    const timeoutMs = typeof options.timeoutMs === "number" ? options.timeoutMs : (isMut ? 12000 : 10000);
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort("timeout"), timeoutMs);
    let res;
    try {
      res = await fetch(path, { ...options, headers, credentials: "same-origin", signal: options.signal || ctrl.signal });
      _serverDownUntil = 0;
    } catch (err) {
      if (!isMut && !options.noCircuitBreak) _serverDownUntil = Date.now() + 15000;
      if (err && (err.name === "AbortError" || String(err).includes("aborted"))) {
        throw new Error(`timeout (${Math.round(timeoutMs / 1000)}s) su ${path.split("?")[0]}`);
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
    if (res.status === 401) {
      showLogin();
      throw new Error("unauthorized");
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
      throw new Error(err.message || err.error || `HTTP ${res.status}`);
    }
    return res.json();
  }

  function showLogin() {
    $("loginScreen").classList.remove("hidden");
    $("appShell").classList.add("hidden");
    if ($("subAppShell")) $("subAppShell").classList.add("hidden");
  }

  function showApp() {
    $("loginScreen").classList.add("hidden");
    if (!state.activeSubApp) {
      $("appShell").classList.remove("hidden");
    }
  }

  function openModal(htmlContent) {
    $("modalSheet").innerHTML = htmlContent;
    $("modalBackdrop").classList.add("open");
  }

  function closeModal() {
    $("modalBackdrop").classList.remove("open");
    const h = location.hash || "";
    if (h === "#/notizie/fonti" || h === "#/notizie/cerchia") {
      history.replaceState({}, "", "#/notizie");
    } else if (h === "#/funzioni") {
      history.replaceState({}, "", "#/hub");
    } else if (h === "#/impostazioni/blueprint") {
      history.replaceState({}, "", "#/impostazioni");
    }
  }

  $("modalBackdrop").addEventListener("click", (e) => {
    if (e.target === $("modalBackdrop")) closeModal();
  });

  // ------------------------------------------------------------------
  // Navigazione 4 tab fisse (Oggi / Notizie / Menu / Hub) + router sub-app
  // ------------------------------------------------------------------
  const MAIN_TABS = new Set(["oggi", "news", "menu", "hub"]);

  // Rete di sicurezza visibile per evitare schermate vuote silenziose
  function _showFatalBanner(label, err) {
    try {
      const msg = err && err.message ? err.message : String(err || "Errore sconosciuto");
      let box = $("maiFatalBanner");
      if (!box) {
        box = document.createElement("div");
        box.id = "maiFatalBanner";
        box.style.cssText = "position:fixed;bottom:64px;left:12px;right:12px;z-index:9999;background:var(--surface,#141414);border:1px solid var(--danger,#D52B1E);padding:10px 12px;font-size:12px;color:var(--text,#F4F4F0);";
        if (document.body && document.body.appendChild) document.body.appendChild(box);
      }
      box.innerHTML = `<strong style="color:var(--danger,#D52B1E);">${esc(label)}:</strong> ${esc(msg)} <button type="button" id="maiFatalCloseBtn" class="btn sm ghost" style="margin-left:8px;">×</button>`;
      const cb = $("maiFatalCloseBtn");
      if (cb) cb.addEventListener("click", () => { try { box.remove(); } catch (_) { box.style.display = "none"; } });
    } catch (_) {}
  }
  window.addEventListener("error", (ev) => {
    if (ev && (ev.error || ev.message)) _showFatalBanner("Errore UI", ev.error || ev.message);
  });
  window.addEventListener("unhandledrejection", (ev) => {
    if (!ev || !ev.reason) return;
    const msg = ev.reason && ev.reason.message ? ev.reason.message : String(ev.reason);
    if (/abort|failed to fetch|networkerror|load failed|offline/i.test(msg)) return;
    _showFatalBanner("Errore async", ev.reason);
  });

  function pluginSvgIcon(id) {
    const icons = {
      morning_ai: `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>`,
      github_portfolio: `<svg viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M6 8.5v7M18 8.5c0 4-3 5.5-12 5.5"/></svg>`,
      palestra: `<svg viewBox="0 0 24 24"><path d="M6.5 6.5v11M17.5 6.5v11M3 9.5v5M21 9.5v5M6.5 12h11"/></svg>`,
      cucina_dispensa: `<svg viewBox="0 0 24 24"><path d="M4 11h16v2a6 6 0 0 1-6 6h-4a6 6 0 0 1-6-6v-2z"/><path d="M2 11h20M9 5c0 1.5 1 2 1 3M14 4c0 1.5 1 2 1 3.5"/></svg>`,
      umore_mente: `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8 14s1.5 2 4 2 4-2 4-2M9 9h.01M15 9h.01"/></svg>`,
      benchmark_ai: `<svg viewBox="0 0 24 24"><path d="M3 17l6-6 4 4 8-8"/><path d="M17 7h4v4"/></svg>`,
      spese_budget: `<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18M7 15h4"/></svg>`,
      calendario_agenda: `<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="17" rx="1"/><path d="M3 9h18M8 2v4M16 2v4M8 14h3v3H8z"/></svg>`,
      data_lab: `<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="1"/><path d="M3 9h18M9 9v12M15 9v12"/></svg>`,
      film_serie: `<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="1"/><path d="M7 4v16M17 4v16M2 9h5M17 9h5M2 15h5M17 15h5M10 9.5l5 2.5-5 2.5z"/></svg>`,
      libri: `<svg viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/><path d="M8 7h8M8 11h6"/></svg>`,
      orto: `<svg viewBox="0 0 24 24"><path d="M12 22V10"/><path d="M12 10C12 5 16 3 20 3c0 5-2 8-8 7z"/><path d="M12 13C12 8 8 6 4 6c0 5 2 8 8 7z"/><path d="M7 22h10"/></svg>`,
      backlog_giochi: `<svg viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="4"/><path d="M6 12h4M8 10v4M15.5 11h.01M18 13h.01"/></svg>`,
      manutenzione_casa_auto: `<svg viewBox="0 0 24 24"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>`,
      meteo_outfit: `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2"/></svg>`,
      armadio: `<svg viewBox="0 0 24 24"><path d="M20.38 3.46L16 2a4 4 0 0 1-8 0L3.62 3.46a2 2 0 0 0-1.34 2.23l.58 3.47a1 1 0 0 0 .99.84H6v10c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V10h2.15a1 1 0 0 0 .99-.84l.58-3.47a2 2 0 0 0-1.34-2.23z"/></svg>`,
    };
    const raw = icons[id] || `<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>`;
    return raw.replace('<svg ', '<svg width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" ');
  }

  function restoreHostedLegacyViews() {
    const main = $("shellMain");
    if (!main || !state.activeSubApp || !state.activeSubApp.hostedNodes) return;
    for (const node of state.activeSubApp.hostedNodes) {
      if (node.id === "view-more") {
        node.querySelectorAll("[data-more-group]").forEach((el) => el.classList.remove("hidden"));
      }
      node.classList.remove("active");
      main.appendChild(node);
    }
    state.activeSubApp.hostedNodes = [];
  }

  function closeSubApp() {
    if (!state.activeSubApp) return;
    try {
      if (typeof state.activeSubApp.cleanup === "function") {
        state.activeSubApp.cleanup();
      }
    } catch (_) {}
    restoreHostedLegacyViews();
    state.activeSubApp = null;
    $("subAppContent").innerHTML = "";
    $("subAppHeaderAction").innerHTML = "";
    $("subAppNav").innerHTML = "";
    $("subAppNav").classList.add("hidden");
    $("subAppShell").classList.add("hidden");
    if (window.MorningAppearance && window.MorningAppearance.applyPluginTheme) {
      window.MorningAppearance.applyPluginTheme($("subAppShell"), "");
    }
    $("appShell").classList.remove("hidden");
  }

  function switchTab(v, skipHashReset = false) {
    if (v === "impostazioni") {
      if (location.hash !== "#/impostazioni") location.hash = "#/impostazioni";
      else openGlobalSettings();
      return;
    }
    if (window._apphubOpenSettingsAcc) window._apphubOpenSettingsAcc.clear();
    if (state.activeTab) {
      const sc = document.querySelector("#shellMain") || document.scrollingElement;
      _viewScroll[state.activeTab] = sc ? sc.scrollTop : (window.scrollY || 0);
    }
    if (state.activeSubApp) closeSubApp();
    state.activeTab = v;
    if (MAIN_TABS.has(v)) {
      localStorage.setItem("mai_active_tab", v);
      if (!skipHashReset && (location.hash.startsWith("#/notizia/") || location.hash.startsWith("#/app/") || location.hash.startsWith("#/"))) {
        history.pushState({}, "", `#/${v}`);
      }
    }
    document.querySelectorAll("#appShell .nav-btn").forEach((b) => {
      const activeKey = MAIN_TABS.has(v) ? v : (v === "news-detail" ? "news" : "hub");
      b.classList.toggle("active", b.dataset.view === activeKey);
    });
    document.querySelectorAll("#shellMain > .view").forEach((sec) => sec.classList.toggle("active", sec.id === `view-${v}`));
    if (v === "oggi") renderOggiView();
    if (v === "news") _setNewsBottomTab(_newsBottomTab || "oggi");
    if (v === "menu") loadStandaloneMenu();
    if (v === "hub") loadHub();
    if (v === "projects") loadActiveProjects();
    if (v === "bucket") loadLatestBreadcrumb();
    if (v === "more") refreshMoreTab();
  }

  document.querySelectorAll("#appShell .nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.view));
  });
  const openBucketBtn = $("openBucketTopBtn");
  if (openBucketBtn) openBucketBtn.addEventListener("click", () => switchTab("bucket"));
  let routeHistory = [];
  let lastNonSettingsRoute = "#/oggi";
  window.addEventListener("hashchange", () => {
    const h = location.hash || "#/focus";
    if (h === "#/oggi" || h === "#/") {
      history.replaceState(null, "", "#/focus");
      return;
    }
    if (!h.startsWith("#/impostazioni") && routeHistory[routeHistory.length - 1] !== h) {
      routeHistory.push(h);
      if (routeHistory.length > 20) routeHistory.shift();
    }
  });
  if ("scrollRestoration" in history) {
    try { history.scrollRestoration = "manual"; } catch (_) {}
  }
  const _viewScroll = {};
  if ($("subAppBackBtn")) {
    $("subAppBackBtn").addEventListener("click", () => {
      if (state.activeSubApp && state.activeSubApp.id === "_impostazioni") {
        const target = lastNonSettingsRoute && !lastNonSettingsRoute.startsWith("#/impostazioni") ? lastNonSettingsRoute : "#/focus";
        closeSubApp();
        if (target === "#/focus" || target === "#/oggi" || target === "#/" || target === "") {
          history.replaceState({}, "", "#/focus");
          switchTab("oggi", true);
        } else {
          location.hash = target;
        }
        return;
      }
      // Regola gerarchica: da qualsiasi sotto-tab di un plugin si torna sempre a #/hub
      closeSubApp();
      history.replaceState({}, "", "#/hub");
      switchTab("hub", true);
      const savedY = _viewScroll.hub || 0;
      const scroller = document.querySelector("#shellMain") || document.scrollingElement;
      if (scroller && savedY > 0) setTimeout(() => { scroller.scrollTop = savedY; }, 20);
      else if (savedY > 0) setTimeout(() => window.scrollTo(0, savedY), 20);
    });
  }

  // Bottoni rapidi vista Oggi
  document.querySelectorAll("[data-oggi-energy]").forEach((b) => {
    b.addEventListener("click", async () => {
      state.selectedEnergy = b.dataset.oggiEnergy;
      localStorage.setItem("mai_energy", state.selectedEnergy);
      renderOggiView();
      try {
        await api("/api/v1/events", {
          method: "POST",
          body: JSON.stringify({ event_type: "energy_changed", payload: { energy: state.selectedEnergy }, source: "shell" }),
        });
      } catch (_) {}
    });
  });
  if ($("oggiOpenMenuBtn")) $("oggiOpenMenuBtn").addEventListener("click", () => switchTab("menu"));
  if ($("oggiOpenNewsBtn")) $("oggiOpenNewsBtn").addEventListener("click", () => switchTab("news"));
  if ($("oggiBucketBtn")) $("oggiBucketBtn").addEventListener("click", () => switchTab("bucket"));
  if ($("floatingBucketBtn")) $("floatingBucketBtn").addEventListener("click", () => switchTab("bucket"));
  if ($("oggiDeckBtn")) $("oggiDeckBtn").addEventListener("click", () => switchTab("deck"));
  if ($("oggiMeteoCard")) $("oggiMeteoCard").addEventListener("click", () => { location.hash = "#/app/meteo_outfit"; });
  if ($("homeNewsScroll") && $("floatingBucketBtn")) {
    $("homeNewsScroll").addEventListener("scroll", () => {
      const fab = $("floatingBucketBtn");
      if (!fab) return;
      fab.classList.toggle("is-hidden", $("homeNewsScroll").scrollTop > 8);
    }, { passive: true });
  }
  // Auto-hide immediato fin da inizio pagina (scrollTop === 0) per bottom-nav + FAB +Secchio
  (function _initNavAutoHide() {
    let lastSt = 0;
    let touchStartY = null;
    const setHidden = (hide) => {
      document.querySelectorAll(".bottom-nav.bottom-nav-5, .bottom-nav, #floatingBucketBtn, .home-fab-bucket, .fab-bucket, #focusBucketFab").forEach((el) => {
        el.classList.toggle("nav-hidden", hide);
      });
    };
    document.addEventListener("scroll", (e) => {
      const tgt = e.target;
      const st = ((tgt === document || tgt === document.documentElement || tgt === document.body)
        ? (window.scrollY || document.documentElement.scrollTop || 0)
        : (tgt && typeof tgt.scrollTop === "number" ? tgt.scrollTop : 0)) || 0;
      const dy = st - lastSt;
      if (dy > 4) {
        setHidden(true);
      } else if (dy < -4 || (st <= 0 && dy < 0)) {
        setHidden(false);
      }
      lastSt = st;
    }, { capture: true, passive: true });
    document.addEventListener("touchstart", (e) => {
      if (e.touches && e.touches.length === 1) touchStartY = e.touches[0].clientY;
    }, { passive: true });
    document.addEventListener("touchmove", (e) => {
      if (touchStartY === null || !e.touches || !e.touches.length) return;
      const curY = e.touches[0].clientY;
      const deltaFingerY = curY - touchStartY;
      if (deltaFingerY < -10) {
        setHidden(true);
        touchStartY = curY;
      } else if (deltaFingerY > 10) {
        setHidden(false);
        touchStartY = curY;
      }
    }, { passive: true });
    document.addEventListener("touchend", () => { touchStartY = null; }, { passive: true });
    // Tutorial interattivo leggero al primo avvio (5 step via AppHubSheet)
  (function _initTutorial() {
    const TUT_KEY = "apphub_tutorial_seen_v1";
    const steps = [
      { title: "Benvenuto in AppHub", body: "Il tuo hub personale local-first: funziona subito anche offline e senza modelli AI attivi (Algorithm-First / LLM-Optional)." },
      { title: "Focus & Mascotte", body: "Tocca il gatto Focus per un feedback leggero. Tieni premuto (~0.5s) su Focus per aprire le azioni rapide dedicate a ogni tab e la Stanza Silenziosa con timer." },
      { title: "Notizie", body: "Usa i filtri Non lette / Tutte / ★ Per oggi. Premi ↓ Scarica per aggiornare via algoritmo e Sintetizza per passare alle sintesi LLM con la barra animata." },
      { title: "Menu & Hub", body: "Scegli la tua energia (Scarico / Normale / Carico) con sotto-azioni multi-checkbox in Menu. Nell'Hub trovi tutti i moduli a 3 colonne e le app Studio." },
      { title: "Motore GPS & Impostazioni", body: "Dalla pillola in alto scegli Auto → PC, Termux o Solo Algoritmo. In Impostazioni trovi temi, backup, cataloghi e la modalità Esperto/Debug." },
    ];
    window.openAppHubTutorial = function (force = false) {
      if (!force) {
        try { if (localStorage.getItem(TUT_KEY) === "1") return; } catch (_) {}
      }
      if (!window.AppHubSheet) return;
      let idx = 0;
      const markDone = () => { try { localStorage.setItem(TUT_KEY, "1"); } catch (_) {} };
      const buildStepHtml = () => {
        const s = steps[idx];
        const dots = steps.map((_, i) => `<span class="tut-dot ${i === idx ? "active" : ""}"></span>`).join("");
        const isLast = idx === steps.length - 1;
        return `
          <div style="font-size:15px;font-weight:700;margin-bottom:8px;">${idx + 1}/${steps.length} · ${esc(s.title)}</div>
          <div style="font-size:13.5px;line-height:1.5;color:var(--text);">${esc(s.body)}</div>
          <div class="tut-dots">${dots}</div>
          <div class="tut-btn-row">
            <button type="button" class="btn sm ghost" data-tut-action="skip">Salta</button>
            <div style="display:flex;gap:6px;">
              ${idx > 0 ? `<button type="button" class="btn sm" data-tut-action="prev">Indietro</button>` : ""}
              <button type="button" class="btn sm primary" data-tut-action="${isLast ? "done" : "next"}">${isLast ? "Inizia" : "Avanti"}</button>
            </div>
          </div>`;
      };
      window.AppHubSheet.open({
        title: "",
        contentHtml: `<div id="tutRoot">${buildStepHtml()}</div>`,
        onMount: (sheetEl) => {
          const root = sheetEl ? sheetEl.querySelector("#tutRoot") : $("tutRoot");
          if (!root) return;
          const renderStep = () => { root.innerHTML = buildStepHtml(); };
          root.addEventListener("click", (e) => {
            const btn = e.target.closest("[data-tut-action]");
            if (!btn) return;
            const act = btn.dataset.tutAction;
            if (act === "next") {
              idx = Math.min(steps.length - 1, idx + 1);
              renderStep();
            } else if (act === "prev") {
              idx = Math.max(0, idx - 1);
              renderStep();
            } else if (act === "skip" || act === "done") {
              markDone();
              window.AppHubSheet.close();
            }
          });
        },
      });
    };
    setTimeout(() => {
      try {
        if (!localStorage.getItem(TUT_KEY)) window.openAppHubTutorial(false);
      } catch (_) {}
    }, 900);
  })();

  window.addEventListener("hashchange", () => { lastSt = 0; setHidden(false); });
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => { lastSt = 0; setHidden(false); });
    });
  })();

  // ------------------------------------------------------------------
  // Ricerca globale cross-app (`scopritutto` / Ctrl+K)
  // ------------------------------------------------------------------
  const GS_RECENT_KEY = "mai_global_search_recent";
  let gsScope = "all";
  let gsLastData = null;
  let gsDebounce = null;

  function getGsRecent() {
    try { return JSON.parse(localStorage.getItem(GS_RECENT_KEY) || "[]"); } catch (_) { return []; }
  }
  function pushGsRecent(q) {
    const clean = (q || "").trim();
    if (clean.length < 2) return;
    const next = [clean, ...getGsRecent().filter((x) => x.toLowerCase() !== clean.toLowerCase())].slice(0, 5);
    localStorage.setItem(GS_RECENT_KEY, JSON.stringify(next));
  }
  function renderGsRecent() {
    const box = $("globalSearchRecent");
    if (!box) return;
    const rec = getGsRecent();
    box.innerHTML = rec.length
      ? `<span class="muted">Recenti:</span> ` + rec.map((r) => `<button type="button" class="btn sm ghost" data-gs-recent="${esc(r)}" style="padding:1px 6px;font-size:11px;">${esc(r)}</button>`).join("")
      : "";
    box.querySelectorAll("[data-gs-recent]").forEach((b) => {
      b.addEventListener("click", () => {
        $("globalSearchInput").value = b.dataset.gsRecent;
        runGlobalSearch(b.dataset.gsRecent);
      });
    });
  }
  function renderGsResults() {
    const pillsBox = $("globalSearchPills");
    const resBox = $("globalSearchResults");
    if (!pillsBox || !resBox) return;
    if (!gsLastData || !gsLastData.query) {
      pillsBox.innerHTML = "";
      resBox.innerHTML = `<div class="muted">Digita almeno 2 caratteri per cercare in tutte le app attive.</div>`;
      return;
    }
    const counts = gsLastData.counts_by_app || {};
    const appEntries = Object.entries(counts);
    const allBtn = `<button type="button" class="btn sm ${gsScope === "all" ? "primary" : "ghost"}" data-gs-scope="all">Tutti (${gsLastData.total || 0})</button>`;
    const appBtns = appEntries.map(([aid, cnt]) => {
      const lbl = ((gsLastData.results || []).find((r) => r.app_id === aid) || {}).app_label || aid;
      return `<button type="button" class="btn sm ${gsScope === aid ? "primary" : "ghost"}" data-gs-scope="${esc(aid)}">${esc(lbl)} (${cnt})</button>`;
    }).join("");
    pillsBox.innerHTML = appBtns ? allBtn + appBtns : "";
    pillsBox.querySelectorAll("[data-gs-scope]").forEach((b) => {
      b.addEventListener("click", () => { gsScope = b.dataset.gsScope; renderGsResults(); });
    });

    const filtered = (gsLastData.results || []).filter((r) => gsScope === "all" || r.app_id === gsScope);
    if (!filtered.length) {
      resBox.innerHTML = `<div class="muted">Nessun risultato per “${esc(gsLastData.query)}”.</div>`;
      return;
    }
    const groups = {};
    for (const r of filtered) {
      (groups[r.app_label] = groups[r.app_label] || []).push(r);
    }
    resBox.innerHTML = Object.entries(groups).map(([lbl, items]) => `
      <div class="gs-group-title">${esc(lbl)}</div>
      ${items.map((it) => `
        <button type="button" class="gs-item" data-gs-route="${esc(it.route)}">
          <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">
            <strong>${esc(it.title)}</strong>
            <span class="badge" style="font-size:10px;">${esc(it.kind)}</span>
          </div>
          ${it.snippet ? `<div class="muted" style="font-size:12px;margin-top:2px;">${esc(it.snippet)}</div>` : ""}
          ${it.meta ? `<div class="muted" style="font-size:11px;margin-top:2px;">${esc(it.meta)}</div>` : ""}
        </button>`).join("")}
    `).join("");

    resBox.querySelectorAll("[data-gs-route]").forEach((b) => {
      b.addEventListener("click", () => {
        const route = b.dataset.gsRoute || "#/hub";
        closeGlobalSearch();
        location.hash = route;
      });
    });
  }
  async function runIntentRoute(q) {
    const clean = (q || "").trim();
    const resBox = $("globalSearchResults");
    if (!resBox || clean.length < 2) return;
    resBox.innerHTML = `<div class="muted">Interpretazione azione in corso…</div>`;
    try {
      const r = await api("/api/v1/decision/route-intent", {
        method: "POST",
        body: JSON.stringify({ text: clean }),
      });
      if (!r || !r.ok) {
        resBox.innerHTML = `<div class="muted">Impossibile interpretare l'azione.</div>`;
        return;
      }
      const p = r.params_draft || {};
      const fieldsHtml = Object.keys(p)
        .filter((k) => p[k] !== null && typeof p[k] !== "object")
        .map((k) => `
          <label style="display:flex;flex-direction:column;gap:2px;font-size:11.5px;color:var(--text-muted);">
            <span>${esc(k)}</span>
            <input type="text" data-intent-field="${esc(k)}" value="${esc(String(p[k]))}" style="font-size:12.5px;padding:5px 7px;">
          </label>
        `).join("");
      resBox.innerHTML = `
        <div class="panel" style="margin:6px 0 0;padding:10px;border:1px solid var(--accent);">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong style="font-size:13px;">${esc(r.label_it)}</strong>
            <span class="badge">${esc(r.source_mode)} · ${Math.round((r.confidence || 0) * 100)}%</span>
          </div>
          <div class="muted" style="font-size:11.5px;margin:4px 0 8px;">Conferma prima di eseguire (${esc(r.execute_method)} ${esc(r.execute_endpoint)}).</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:6px;">${fieldsHtml}</div>
          <div class="row" style="margin-top:10px;gap:6px;">
            <button id="intentConfirmBtn" class="btn sm primary">Conferma ed esegui</button>
            <button id="intentCancelBtn" class="btn sm ghost">Annulla</button>
          </div>
        </div>
      `;
      const cancelBtn = $("intentCancelBtn");
      if (cancelBtn) cancelBtn.onclick = () => runGlobalSearch(clean);
      const confirmBtn = $("intentConfirmBtn");
      if (confirmBtn) confirmBtn.onclick = async () => {
        const edited = { ...p };
        let corrected = false;
        resBox.querySelectorAll("[data-intent-field]").forEach((inp) => {
          const k = inp.dataset.intentField;
          const v = inp.value;
          if (String(p[k]) !== v) corrected = true;
          if (typeof p[k] === "number" && v !== "" && !Number.isNaN(Number(v))) edited[k] = Number(v);
          else edited[k] = v;
        });
        if (r.execute_method === "NAVIGATE") {
          closeGlobalSearch();
          location.hash = r.route || "#/hub";
          return;
        }
        confirmBtn.disabled = true;
        try {
          const ex = await api("/api/v1/decision/execute-intent", {
            method: "POST",
            body: JSON.stringify({
              confirmed: true,
              intent_id: r.intent_id,
              params: edited,
              decision_log_id: r.decision_log_id,
              was_corrected: corrected,
            }),
          });
          if (ex && ex.ok) {
            toast(`Eseguito: ${r.label_it}`);
            closeGlobalSearch();
            if (ex.route) location.hash = ex.route;
          } else {
            toast(`Errore: ${(ex && ex.error) || "non eseguito"}`);
          }
        } finally {
          confirmBtn.disabled = false;
        }
      };
    } catch (err) {
      resBox.innerHTML = `<div class="muted">Errore azione: ${esc(err.message || err)}</div>`;
    }
  }
  async function runGlobalSearch(q) {
    const clean = (q || "").trim();
    if (clean.length < 2) {
      gsLastData = null;
      renderGsResults();
      return;
    }
    const resBox = $("globalSearchResults");
    if (resBox) resBox.innerHTML = `<div class="muted">Ricerca in corso…</div>`;
    try {
      gsLastData = await api(`/api/v1/search/global?q=${encodeURIComponent(clean)}&limit=40`);
      gsScope = "all";
      pushGsRecent(clean);
      renderGsRecent();
      renderGsResults();
      if (resBox) {
        const isActionHint = /^(segna|speso|pagato|comprato|ho fatto|finito ep|sono a pag|aggiungi|riunione|cosa cucin|cosa mangi|cosa mi metto|cosa metto|mi sento)/i.test(clean);
        const btnWrap = document.createElement("div");
        btnWrap.style.cssText = "margin-bottom:8px;display:flex;justify-content:flex-end;";
        btnWrap.innerHTML = `<button type="button" class="btn sm ${isActionHint ? "primary" : "ghost"}" id="gsInterpretActionBtn">Interpreta come azione →</button>`;
        resBox.prepend(btnWrap);
        const ab = $("gsInterpretActionBtn");
        if (ab) ab.onclick = () => runIntentRoute(clean);
      }
    } catch (err) {
      if (resBox) resBox.innerHTML = `<div class="muted">Errore ricerca: ${esc(err.message || err)}</div>`;
    }
  }
  function openGlobalSearch() {
    const bd = $("globalSearchBackdrop");
    if (!bd) return;
    bd.classList.remove("hidden");
    bd.setAttribute("aria-hidden", "false");
    renderGsRecent();
    renderGsResults();
    setTimeout(() => { try { $("globalSearchInput").focus(); } catch (_) {} }, 30);
  }
  function closeGlobalSearch() {
    const bd = $("globalSearchBackdrop");
    if (!bd) return;
    bd.classList.add("hidden");
    bd.setAttribute("aria-hidden", "true");
  }
  if ($("openGlobalSearchBtn")) $("openGlobalSearchBtn").addEventListener("click", openGlobalSearch);
  if ($("globalSearchClose")) $("globalSearchClose").addEventListener("click", closeGlobalSearch);
  if ($("globalSearchBackdrop")) {
    $("globalSearchBackdrop").addEventListener("click", (e) => {
      if (e.target.id === "globalSearchBackdrop") closeGlobalSearch();
    });
  }
  if ($("globalSearchInput")) {
    $("globalSearchInput").addEventListener("input", (e) => {
      clearTimeout(gsDebounce);
      const val = e.target.value;
      gsDebounce = setTimeout(() => runGlobalSearch(val), 180);
    });
  }
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openGlobalSearch();
    } else if (e.key === "Escape") {
      const bd = $("globalSearchBackdrop");
      if (bd && !bd.classList.contains("hidden")) closeGlobalSearch();
    }
  });
  if ($("backToNewsBtn")) $("backToNewsBtn").addEventListener("click", () => {
    history.replaceState({}, "", "/");
    switchTab("news");
  });

  function _todayItalianLabel() {
    try {
      const s = new Date().toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long" });
      return s.charAt(0).toUpperCase() + s.slice(1);
    } catch (_) {
      return new Date().toISOString().slice(0, 10);
    }
  }

  function _shortLocName(name) {
    return String(name || "").split(",")[0].trim() || String(name || "");
  }

  const DEFAULT_HOME_GRID_PLUGINS = [
    "meteo_outfit",
    "cucina_dispensa",
    "palestra",
    "armadio",
    "calendario_agenda",
    "spese_budget",
    "film_serie",
  ];
  const SHORT_PLUGIN_LABELS = {
    meteo_outfit: "Meteo",
    cucina_dispensa: "Cucina",
    palestra: "Palestra",
    armadio: "Armadio",
    calendario_agenda: "Agenda",
    spese_budget: "Spese",
    film_serie: "Film & Serie",
    backlog_giochi: "Giochi",
    umore_mente: "Mente",
    manutenzione_casa_auto: "Manut.",
    libri: "Libri",
    orto: "Orto",
    github_portfolio: "GitHub",
    benchmark_ai: "Bench AI",
    data_lab: "Data Lab",
    morning_ai: "MorningAI",
  };

  function _updateInstanceBadge() {
    const dot = $("instanceStatusDot");
    const el = $("instanceStatusBadge");
    const online = Boolean(navigator.onLine !== false && state.online !== false);
    const pcOn = Boolean(state.health && state.health.pc_local_enabled);
    const tmOn = Boolean(state.health && state.health.android_phone_enabled);
    if (dot) {
      if (!online) {
        dot.style.background = "var(--text-muted)";
        dot.title = "Offline";
      } else if (pcOn || tmOn) {
        dot.style.background = "var(--ok, #3FB950)";
        dot.title = pcOn && tmOn ? "Online · Ibrido (PC → Android)" : (pcOn ? "Online · PC Locale" : "Online · Termux");
      } else {
        dot.style.background = "var(--warn, #D29922)";
        dot.title = "Solo Algoritmo";
      }
    }
    if (el) el.textContent = "";
  }

  async function openTuttiPluginsView() {
    if (state.activeSubApp) closeSubApp();
    $("appShell").classList.add("hidden");
    $("subAppShell").classList.remove("hidden");
    $("subAppTitle").textContent = "Tutte le app";
    $("subAppIcon").innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/></svg>`;
    $("subAppHeaderAction").innerHTML = "";
    $("subAppNav").classList.add("hidden");
    state.activeSubApp = { id: "_tutti", cleanup: null, hostedNodes: [] };
    const box = $("subAppContent");
    let list = state.plugins || [];
    if (!list.length) {
      try {
        const res = await api("/api/v1/plugins");
        list = res.plugins || [];
        state.plugins = list;
      } catch (_) {}
    }
    const active = list.filter((p) => p.enabled !== false && p.season_status !== "dormant");
    box.innerHTML = `
      <div class="tutti-grid">
        ${active.map((p) => `
          <button type="button" class="home-tile" data-tutti-open="${esc(p.id)}">
            <span style="color:var(--accent-text);display:flex;">${pluginSvgIcon(p.id)}</span>
            <span>${esc(SHORT_PLUGIN_LABELS[p.id] || p.name || p.id)}</span>
          </button>`).join("") || `<div class="muted">Nessun plugin attivo.</div>`}
      </div>`;
    box.querySelectorAll("[data-tutti-open]").forEach((b) => {
      b.onclick = () => { location.hash = `#/app/${encodeURIComponent(b.dataset.tuttiOpen)}`; };
    });
  }

  function updateMountainBackground() {
    const bgEl = $("focusMountainBg");
    if (!bgEl) return;
    const h = new Date().getHours();
    let img = "/assets/bg_day.jpg";
    if (h >= 5 && h < 12) img = "/assets/bg_dawn.jpg";
    else if (h >= 12 && h < 17) img = "/assets/bg_day.jpg";
    else if (h >= 17 && h < 21) img = "/assets/bg_sunset.jpg";
    else img = "/assets/bg_night.jpg";
    bgEl.style.backgroundImage = `url("${img}?v=2.2.0-beta.11")`;
  }

  function _openHomeCatQuickSheet() {
    if (!window.AppHubSheet) return;
    if (window.AppHubPlatform) window.AppHubPlatform.triggerHaptic(18);
    const isExp = document.body.classList.contains("ui-expert");
    window.AppHubSheet.open({
      title: "Focus",
      subtitle: "Scorciatoie rapide",
      contentHtml: `
        <div style="display:grid;gap:8px;">
          <button type="button" class="btn sm" id="fqcSilent" style="text-align:left;padding:10px 12px;">
            <strong>Stanza Silenziosa</strong>
            <div class="muted" style="font-size:11px;">Pausa notifiche &amp; timer 15 min</div>
          </button>
          <button type="button" class="btn sm" id="fqcLaser" style="text-align:left;padding:10px 12px;">
            <strong>Puntino Laser</strong>
            <div class="muted" style="font-size:11px;">Avvia gioco con Focus</div>
          </button>
          <button type="button" class="btn sm" id="fqcMode" style="text-align:left;padding:10px 12px;">
            <strong>Modalità ${isExp ? "Basica" : "Esperto"}</strong>
            <div class="muted" style="font-size:11px;">Ora: ${isExp ? "Esperto" : "Basica"}</div>
          </button>
          <button type="button" class="btn sm primary" id="fqcBucket" style="text-align:left;padding:10px 12px;">
            <strong>Secchio rapido</strong>
            <div style="font-size:11px;opacity:.85;">Nota o vocale istantanea</div>
          </button>
        </div>`,
      actions: [{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }],
      onMount: (el) => {
        const s = el.querySelector("#fqcSilent");
        if (s) s.onclick = () => {
          window.AppHubSheet.close();
          if (window.FocusMascot && window.FocusMascot.startSilentRoom) window.FocusMascot.startSilentRoom(15);
          toast("Stanza Silenziosa attiva (15 min)");
        };
        const l = el.querySelector("#fqcLaser");
        if (l) l.onclick = () => {
          window.AppHubSheet.close();
          if (window.FocusMascot && window.FocusMascot.startLaser) window.FocusMascot.startLaser();
          else toast("Focus insegue il puntino!");
        };
        const m = el.querySelector("#fqcMode");
        if (m) m.onclick = () => {
          window.AppHubSheet.close();
          const nextExp = !document.body.classList.contains("ui-expert");
          document.body.classList.toggle("ui-expert", nextExp);
          document.body.classList.toggle("ui-basic", !nextExp);
          try { localStorage.setItem("apphub_ui_mode", nextExp ? "expert" : "basic"); } catch (_) {}
          toast(`Modalità ${nextExp ? "Esperto" : "Basica"} attivata`);
        };
        const b = el.querySelector("#fqcBucket");
        if (b) b.onclick = () => {
          window.AppHubSheet.close();
          switchTab("bucket", true);
        };
      },
    });
  }

  function _mountHomeHeroCat() {
    const slot = $("focusHeroCatSlot");
    if (!slot || !window.FocusMascot) return;
    if (!slot.dataset.bound) {
      slot.dataset.bound = "1";
      let lpTimer = null;
      let firedLp = false;
      slot.addEventListener("pointerdown", () => {
        firedLp = false;
        lpTimer = setTimeout(() => {
          firedLp = true;
          _openHomeCatQuickSheet();
        }, 480);
      });
      const cancelLp = () => { if (lpTimer) { clearTimeout(lpTimer); lpTimer = null; } };
      slot.addEventListener("pointerup", cancelLp);
      slot.addEventListener("pointerleave", cancelLp);
      slot.addEventListener("pointercancel", cancelLp);
      slot.addEventListener("click", () => {
        if (firedLp) return;
        if (window.FocusMascot.react) window.FocusMascot.react(slot);
        toast("Prrr… Focus gradisce la carezza");
      });
    }
    slot.innerHTML = window.FocusMascot.render(navigator.onLine === false ? "offline" : "idle", { size: 102 });
  }

  async function renderOggiView() {
    _updateInstanceBadge();
    updateMountainBackground();
    _mountHomeHeroCat();

    const sBtn = $("focusSearchBtn");
    if (sBtn && !sBtn.dataset.bound) {
      sBtn.dataset.bound = "1";
      sBtn.onclick = () => {
        const gs = $("openGlobalSearchBtn");
        if (gs) gs.click();
      };
    }
    document.querySelectorAll("[data-dock-nav]").forEach((btn) => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = "1";
      btn.onclick = () => {
        const target = btn.dataset.dockNav;
        if (target === "impostazioni") location.hash = "#/impostazioni";
        else if (target === "hub") location.hash = "#/hub";
        else location.hash = "#/focus";
      };
    });

    const dtEl = $("oggiDateBanner");
    if (dtEl) {
      try {
        const d = new Date();
        const raw = d.toLocaleDateString("it-IT", { weekday: "short", day: "numeric", month: "short" }).replace(/\./g, "");
        dtEl.textContent = raw.charAt(0).toUpperCase() + raw.slice(1);
      } catch (_) {
        dtEl.textContent = _todayItalianLabel();
      }
    }

    // 1. Meteo + outfit su una riga compatta nell'header
    const mBig = $("oggiMeteoTempBig");
    const mLine2 = $("oggiMeteoLine2");
    const mOut = $("oggiMeteoOutfitLine");
    if (mLine2) {
      try {
        const ms = await api("/api/p/meteo_outfit/summary");
        if (ms && ms.configured && ms.temp_c !== undefined) {
          if (mBig) mBig.textContent = `${Math.round(Number(ms.temp_c))}°C`;
          mLine2.textContent = ms.condition || "";
          const outfit = ms.outfit_summary || ms.weight_label || "";
          if (mOut) mOut.textContent = outfit ? `· ${outfit}` : "";
        } else {
          if (mBig) mBig.textContent = "—°";
          mLine2.textContent = "Meteo";
          if (mOut) mOut.textContent = "";
        }
      } catch (_) {
        if (mBig) mBig.textContent = "—°";
        mLine2.textContent = "Offline";
        if (mOut) mOut.textContent = "";
      }
    }

    await _renderRifugioSheet();
  }

  function _openMicciaEditSheet(onSaved) {
    if (!window.AppHubSheet) return;
    const curTitle = localStorage.getItem("rf_miccia_title") || "Sistemare l'angolo lettura";
    const curMin = Number(localStorage.getItem("rf_miccia_min") || "5");
    window.AppHubSheet.open({
      title: "Modifica La Miccia",
      subtitle: "Una piccola azione concreta per oggi",
      contentHtml: `
        <div style="display:grid;gap:10px;">
          <input id="rfMicTitleInp" type="text" class="input" value="${esc(curTitle)}" placeholder="Es. Riordinare la scrivania" style="width:100%;" />
          <div style="display:flex;gap:8px;">
            ${[5, 10, 15].map((m) => `<button type="button" class="btn sm ${curMin === m ? "primary" : ""}" data-mic-min="${m}" style="flex:1;">${m} min</button>`).join("")}
          </div>
          <button type="button" class="btn primary block" id="rfMicSaveBtn">Salva</button>
        </div>`,
      onMount: (el) => {
        let selMin = curMin;
        el.querySelectorAll("[data-mic-min]").forEach((b) => {
          b.onclick = () => {
            selMin = Number(b.dataset.micMin);
            el.querySelectorAll("[data-mic-min]").forEach((x) => x.classList.toggle("primary", Number(x.dataset.micMin) === selMin));
          };
        });
        const sb = el.querySelector("#rfMicSaveBtn");
        if (sb) sb.onclick = () => {
          const val = (el.querySelector("#rfMicTitleInp").value || "").trim() || "Sistemare l'angolo lettura";
          localStorage.setItem("rf_miccia_title", val);
          localStorage.setItem("rf_miccia_min", String(selMin));
          window.AppHubSheet.close();
          if (onSaved) onSaved();
        };
      },
    });
  }

  function _calcTodayMenuProgress(menuRes) {
    const mDate = (menuRes && menuRes.date) || state.menuDate || new Date().toISOString().slice(0, 10);
    let localProg = {};
    try { localProg = JSON.parse(localStorage.getItem(`mai_menu_prog_${mDate}`) || "{}"); } catch (_) {}
    const serverProg = (menuRes && menuRes.progress && typeof menuRes.progress === "object")
      ? menuRes.progress
      : ((menuRes && menuRes.checks && typeof menuRes.checks === "object") ? menuRes.checks : {});
    const progress = { ...localProg, ...serverProg, ...(state.menuProgress || {}) };
    const menusObj = (menuRes && menuRes.menus) || (state.digest && state.digest.menus) || {};
    const variants = (menusObj && menusObj.variants && typeof menusObj.variants === "object")
      ? menusObj.variants
      : menusObj;
    const energyKey = state.selectedEnergy || localStorage.getItem("mai_energy") || menusObj.suggested_energy || "normale";
    const curMenu = variants[energyKey] || variants.normale || variants.scarico || variants.carico || null;
    const checkKeys = [];
    if (curMenu && typeof curMenu === "object") {
      ["piatto", "contorno", "dessert", "bonus"].forEach((slot) => {
        const obj = curMenu[slot];
        if (!obj || typeof obj !== "object") return;
        checkKeys.push(`slot_${energyKey}_${slot}`);
        const ms = Array.isArray(obj.milestones) ? obj.milestones : [];
        ms.forEach((m, idx) => {
          const mId = (m && typeof m === "object") ? String(m.id || `m${idx + 1}`).trim() : String(m || "").trim();
          if (mId) checkKeys.push(`ms_${energyKey}_${mId}`);
        });
      });
    }
    const done = checkKeys.filter((k) => Boolean(progress[k])).length;
    if (checkKeys.length > 0) {
      return { done, total: checkKeys.length };
    }
    const allProgKeys = Object.keys(progress || {});
    return {
      done: allProgKeys.filter((k) => Boolean(progress[k])).length,
      total: allProgKeys.length,
    };
  }

  function _updateFocusMenuRingUI(menuRes) {
    const btn = $("rfMenuRingBtn");
    if (!btn) return;
    const prog = _calcTodayMenuProgress(menuRes);
    const pct = prog.total > 0 ? Math.round((prog.done / prog.total) * 100) : 0;
    const r = 29;
    const circ = 2 * Math.PI * r;
    const off = prog.total > 0 ? circ * (1 - (prog.done / prog.total)) : circ;
    const arc = btn.querySelectorAll("circle")[1];
    if (arc) arc.setAttribute("stroke-dashoffset", off.toFixed(1));
    const pctEl = btn.querySelector(".rf2-ring-pct");
    if (pctEl) pctEl.textContent = `${pct}%`;
    const subEl = btn.querySelector(".rf2-ring-sub");
    if (subEl) subEl.textContent = `Menu · ${prog.done}/${prog.total} ›`;
  }

  async function _renderRifugioSheet() {
    const rfMount = $("rifugioHomeMount");
    if (!rfMount) return;
    const todayIso = new Date().toISOString().slice(0, 10);
    const [newsRes, menuRes, calRes, projRes] = await Promise.all([
      api("/api/v1/news?filter=unread&limit=40").catch(() => ({ items: [] })),
      api("/api/v1/menu").catch(() => null),
      api(`/api/p/calendario_agenda/events?from=${todayIso}&to=${todayIso}`).catch(() => ({ events: [] })),
      api("/api/v1/projects/active").catch(() => ({ projects: [] })),
    ]);
    const unreadCount = (newsRes && Array.isArray(newsRes.items)) ? newsRes.items.length : 0;
    if (menuRes && menuRes.menus) {
      state.digest = state.digest || {};
      state.digest.menus = menuRes.menus;
    }
    if (menuRes && menuRes.date) state.menuDate = menuRes.date;
    let localProg = {};
    try { localProg = JSON.parse(localStorage.getItem(`mai_menu_prog_${state.menuDate || todayIso}`) || "{}"); } catch (_) {}
    if (menuRes && menuRes.progress && typeof menuRes.progress === "object") {
      state.menuProgress = { ...localProg, ...menuRes.progress };
      try { localStorage.setItem(`mai_menu_prog_${state.menuDate || todayIso}`, JSON.stringify(state.menuProgress)); } catch (_) {}
    } else if (menuRes && menuRes.checks && typeof menuRes.checks === "object") {
      state.menuProgress = { ...localProg, ...menuRes.checks };
    }
    const prog = _calcTodayMenuProgress(menuRes);
    const menuDone = prog.done;
    const menuTot = prog.total;
    const menuPct = menuTot > 0 ? Math.round((menuDone / menuTot) * 100) : 0;
    const r = 29;
    const circ = 2 * Math.PI * r;
    const off = menuTot > 0 ? circ * (1 - (menuDone / menuTot)) : circ;

    const micTitle = localStorage.getItem("rf_miccia_title") || "Sistemare l'angolo lettura";
    const micMin = Number(localStorage.getItem("rf_miccia_min") || "5");
    const pillDone = localStorage.getItem("rf_pillola_done") === "1";

    const rawEvents = (calRes && Array.isArray(calRes.events)) ? calRes.events : [];
    const todayEvents = rawEvents.filter((ev) => String(ev.event_date || ev.date || "").slice(0, 10) === todayIso);
    const activeProjs = (projRes && Array.isArray(projRes.projects)) ? projRes.projects : [];
    const nudgeProj = (menuRes && menuRes.menus && menuRes.menus.random_project_nudge) || null;
    const ideaProj = activeProjs[0] || nudgeProj || null;
    const agendaHeading = todayEvents.length ? "Impegni di oggi" : (ideaProj ? "Idea di progetto" : "Impegni di oggi");
    const agendaHtml = todayEvents.length
      ? todayEvents.slice(0, 5).map((ev) => {
          const tm = String(ev.start_time || ev.time || "").slice(0, 5) || "—:—";
          return `<div class="rf2-agenda-row"><span class="rf2-agenda-time">${esc(tm)}</span><span>${esc(ev.title || "Impegno")}</span></div>`;
        }).join("")
      : ideaProj
        ? `<div class="rf2-agenda-row" style="flex-wrap:wrap;justify-content:space-between;align-items:flex-start;gap:10px;">
            <div style="min-width:0;flex:1 1 180px;max-width:100%;overflow-wrap:break-word;word-break:break-word;">
              <div style="font-size:14.5px;font-weight:600;color:var(--rf2-ink);line-height:1.3;">${esc(ideaProj.title || "Progetto")}</div>
              <div style="font-size:12.5px;color:var(--rf2-muted);line-height:1.35;margin-top:3px;">${esc(ideaProj.whats_missing || ideaProj.original_idea || ideaProj.prompt || "Riprendi da un piccolo blocco oggi")}</div>
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;margin-left:auto;">
              <button type="button" id="rfIdeaOpenBtn" class="rf2-pill-unread" style="margin:0;border:0;cursor:pointer;">Apri ›</button>
              <button type="button" id="rfAgendaAddBtn" class="rf2-pill-unread" style="margin:0;border:0;cursor:pointer;background:transparent;">+ Impegno</button>
            </div>
          </div>`
        : `<div class="rf2-agenda-row" style="justify-content:space-between;align-items:center;gap:10px;">
            <div style="min-width:0;">
              <div style="font-size:14px;font-weight:600;color:var(--rf2-ink);">Giornata libera</div>
              <div style="font-size:12px;color:var(--rf2-muted);">Nessun impegno in calendario oggi</div>
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
              <button type="button" id="rfAgendaAddBtn" class="rf2-pill-unread" style="margin:0;border:0;cursor:pointer;">+ Impegno</button>
            </div>
          </div>`;

    rfMount.innerHTML = `
      <div class="rf2-row1">
        <button type="button" class="rf2-ring-card" id="rfMenuRingBtn" aria-label="Apri Menu">
          <div class="rf2-ring-box">
            <svg viewBox="0 0 72 72" width="72" height="72" aria-hidden="true">
              <circle cx="36" cy="36" r="${r}" fill="none" stroke="var(--rf2-ring-track)" stroke-width="6"/>
              <circle cx="36" cy="36" r="${r}" fill="none" stroke="var(--rf2-ring-arc)" stroke-width="6" stroke-linecap="round" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 36 36)"/>
            </svg>
            <span class="rf2-ring-pct">${menuPct}%</span>
          </div>
          <span class="rf2-ring-sub">Menu · ${menuDone}/${menuTot} ›</span>
        </button>

        <div class="rf2-miccia-card ${pillDone ? "is-done" : ""}" id="rfPillolaCard">
          <div class="rf2-miccia-body" id="rfMicciaEditTrigger" style="cursor:pointer;">
            <div class="rf2-miccia-label">La Miccia <span style="opacity:.6;font-weight:400;">✎</span></div>
            <div class="rf2-miccia-title">${esc(micTitle)}</div>
            <span class="rf2-chip-min">${micMin} min</span>
          </div>
          <button type="button" class="rf2-miccia-chk" id="rfMicciaChkBtn" aria-label="Segna completata">${pillDone ? "✓" : ""}</button>
        </div>
      </div>

      <div class="rf2-row2">
        <button type="button" class="rf2-door" id="rfNewsDoor">
          <span class="rf2-door-ico">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9h8M8 13h8M8 17h5"/></svg>
          </span>
          <div>
            <div class="rf2-door-title">Notizie</div>
            <span class="rf2-pill-unread">${unreadCount} non lette</span>
          </div>
        </button>

        <button type="button" class="rf2-door" id="rfBucketDoor">
          <span class="rf2-door-ico">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/></svg>
          </span>
          <div>
            <div class="rf2-door-title">Secchio</div>
            <div class="rf2-door-sub">Nota rapida / Voce</div>
          </div>
        </button>
      </div>

      <div class="rf2-agenda">
        <div class="rf2-agenda-hd">${agendaHeading}</div>
        ${agendaHtml}
      </div>
    `;

    const mb = $("rfMenuRingBtn"); if (mb) mb.onclick = () => { switchTab("menu"); };
    const nd = $("rfNewsDoor"); if (nd) nd.onclick = () => { switchTab("news"); };
    const bd = $("rfBucketDoor"); if (bd) bd.onclick = () => { switchTab("bucket", true); };
    const ib = $("rfIdeaOpenBtn"); if (ib) ib.onclick = () => { switchTab("projects"); };
    const ab = $("rfAgendaAddBtn"); if (ab) ab.onclick = () => { location.hash = "#/app/calendario_agenda"; };
    const me = $("rfMicciaEditTrigger"); if (me) me.onclick = () => _openMicciaEditSheet(() => _renderRifugioSheet());
    const mc = $("rfMicciaChkBtn");
    if (mc) mc.onclick = (e) => {
      e.stopPropagation();
      const next = localStorage.getItem("rf_pillola_done") === "1" ? "0" : "1";
      localStorage.setItem("rf_pillola_done", next);
      const card = $("rfPillolaCard");
      if (card) card.classList.toggle("is-done", next === "1");
      mc.textContent = next === "1" ? "✓" : "";
    };
  }

  // Dock auto-hide su swipe verso l'alto (touchmove + scroll)
  if (!window._rfDockHideBound) {
    window._rfDockHideBound = true;
    let _dockTouchY = 0;
    const _setDockHidden = (hide) => {
      const dock = document.querySelector(".rf2-dock");
      if (dock) dock.classList.toggle("nav-hidden", !!hide);
    };
    document.addEventListener("touchstart", (e) => {
      if (e.touches && e.touches[0]) _dockTouchY = e.touches[0].clientY;
    }, { passive: true });
    document.addEventListener("touchmove", (e) => {
      if (!e.touches || !e.touches[0]) return;
      const dy = e.touches[0].clientY - _dockTouchY;
      if (dy < -12) _setDockHidden(true);
      else if (dy > 12) _setDockHidden(false);
    }, { passive: true });
    window.addEventListener("hashchange", () => _setDockHidden(false));
  }

  async function _legacyUnusedRifugioPlaceholder() {
    // 2. Foglio Crema esatto: Riga 1 (Menu ring + La Miccia), Riga 2 (Notizie | Secchio), Riga 3 (Impegni)
    const rfMount = $("rifugioHomeMount");
    if (rfMount) {
      let unreadCount = 0;
      try {
        const nr = await api("/api/v1/news?filter=unread&limit=40");
        unreadCount = (nr.items || []).length;
      } catch (_) {}
      const menuDone = 2;
      const menuTot = 3;
      const menuPct = Math.round((menuDone / menuTot) * 100);
      const r = 29;
      const circ = 2 * Math.PI * r;
      const off = circ * (1 - (menuDone / menuTot));
      const pillDone = localStorage.getItem("rf_pillola_done") === "1";

      rfMount.innerHTML = `
        <div class="rf2-row1">
          <button type="button" class="rf2-ring-card" id="rfMenuRingBtn" aria-label="Apri Menu">
            <div class="rf2-ring-box">
              <svg viewBox="0 0 72 72" width="72" height="72" aria-hidden="true">
                <circle cx="36" cy="36" r="${r}" fill="none" stroke="var(--rf2-ring-track)" stroke-width="6"/>
                <circle cx="36" cy="36" r="${r}" fill="none" stroke="var(--rf2-ring-arc)" stroke-width="6" stroke-linecap="round" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 36 36)"/>
              </svg>
              <span class="rf2-ring-pct">${menuPct}%</span>
            </div>
            <span class="rf2-ring-sub">Menu · ${menuDone}/${menuTot} ›</span>
          </button>

          <div class="rf2-miccia-card ${pillDone ? "is-done" : ""}" id="rfPillolaCard" role="checkbox" aria-checked="${pillDone ? "true" : "false"}">
            <div class="rf2-miccia-body">
              <div class="rf2-miccia-label">La Miccia</div>
              <div class="rf2-miccia-title">Sistemare l'angolo lettura</div>
              <span class="rf2-chip-min">5 min</span>
            </div>
            <span class="rf2-miccia-chk">${pillDone ? "✓" : ""}</span>
          </div>
        </div>

        <div class="rf2-row2">
          <button type="button" class="rf2-door" id="rfNewsDoor">
            <span class="rf2-door-ico">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9h8M8 13h8M8 17h5"/></svg>
            </span>
            <div>
              <div class="rf2-door-title">Notizie</div>
              <span class="rf2-pill-unread">${unreadCount} non lette</span>
            </div>
          </button>

          <button type="button" class="rf2-door" id="rfBucketDoor">
            <span class="rf2-door-ico">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/></svg>
            </span>
            <div>
              <div class="rf2-door-title">Secchio</div>
              <div class="rf2-door-sub">Nota rapida / Voce</div>
            </div>
          </button>
        </div>

        <div class="rf2-agenda">
          <div class="rf2-agenda-hd">Impegni di oggi</div>
          <div class="rf2-agenda-row"><span class="rf2-agenda-time">09:30</span><span>Momento quiete</span></div>
          <div class="rf2-agenda-row"><span class="rf2-agenda-time">14:00</span><span>Camminata nel bosco</span></div>
          <div class="rf2-agenda-row"><span class="rf2-agenda-time">18:00</span><span>Tè caldo &amp; Lettura</span></div>
        </div>
      `;

      const mb = $("rfMenuRingBtn"); if (mb) mb.onclick = () => { location.hash = "#/menu"; };
      const nd = $("rfNewsDoor"); if (nd) nd.onclick = () => { location.hash = "#/notizie"; };
      const bd = $("rfBucketDoor"); if (bd) bd.onclick = () => { switchTab("bucket", true); };
      const pc = $("rfPillolaCard");
      if (pc) pc.onclick = () => {
        const next = localStorage.getItem("rf_pillola_done") === "1" ? "0" : "1";
        localStorage.setItem("rf_pillola_done", next);
        pc.classList.toggle("is-done", next === "1");
        pc.setAttribute("aria-checked", next === "1" ? "true" : "false");
        const ck = pc.querySelector(".rf2-miccia-chk");
        if (ck) ck.textContent = next === "1" ? "✓" : "";
      };
    }
  }

  function _paintHomeNews(el, items) {
    if (!items || !items.length) {
      el.innerHTML = `<div class="muted" style="padding:10px 0;font-size:12.5px;">Nessuna notizia al momento.</div>`;
      return;
    }
    el.innerHTML = items.slice(0, 3).map((n) => `
      <div class="home-news-row" data-home-nid="${esc(n.id)}">
        <div class="home-news-row-title">${esc(n.title || "")}</div>
        <div class="home-news-row-meta">${esc(n.source || n.group_tag || "")}${n.created_at ? ` · ${esc(String(n.created_at).slice(5, 16).replace("T", " "))}` : ""}</div>
      </div>`).join("");
    el.querySelectorAll("[data-home-nid]").forEach((row) => {
      row.onclick = () => openNewsDetail(row.dataset.homeNid);
    });
  }

  function _paintWidgetSummary(ws, dlBox, cntEl, nudgeEl) {
    const c = ws.counts || {};
    if (cntEl) cntEl.textContent = `${c.active_projects || 0} attivi · ${c.pending_jobs || 0} job`;
    if (nudgeEl) nudgeEl.textContent = `${c.news_unread || 0} notizie non lette pronte in italiano.`;
    if (dlBox) {
      const dls = ws.deadlines || [];
      dlBox.innerHTML = dls.length
        ? dls.map((d) => `<div class="list-item" style="display:flex;justify-content:space-between;gap:8px;"><span><strong>${esc(d.title)}</strong><span class="muted">${esc(d.source)}</span></span><span class="badge warn" style="align-self:flex-start;">${esc(d.due_label)}</span></div>`).join("")
        : "Nessuna scadenza imminente.";
    }
  }

  // ------------------------------------------------------------------
  // Vista interna notizia (#/notizia/<id>) + traduzione/spiegazione cached
  // ------------------------------------------------------------------
  async function openNewsDetail(nid) {
    if (!nid) return;
    location.hash = `#/notizia/${encodeURIComponent(nid)}`;
    switchTab("news-detail", true);
    const box = $("newsDetailBody");
    box.innerHTML = `<div class="muted">Caricamento notizia…</div>`;
    try {
      const res = await api(`/api/v1/news/${encodeURIComponent(nid)}`);
      const n = res.item;
      const isDone = Boolean(n.full_translation_it || n.deepen_status === "done");
      const isRunning = n.deepen_status === "running" || n.deepen_status === "queued";
      const isFailed = n.deepen_status === "failed";
      const statusBadge = isDone
        ? `<span class="badge ok">Tradotto / Approfondito ✓</span>`
        : isRunning
          ? `<span class="badge warn">In corso…</span>`
          : isFailed
            ? `<span class="badge danger">Errore — Riprova</span>`
            : "";
      const btnLabel = isDone ? "Rigenera traduzione / approfondimento" : (isRunning ? "⏳ In corso…" : (isFailed ? "Riprova traduzione / approfondimento" : "Traduci / approfondisci articolo completo"));
      box.innerHTML = `
        <div class="card-badges" style="margin-bottom:6px;display:flex;gap:6px;flex-wrap:wrap;">
          <span class="badge">${esc(n.source)}</span>
          <span class="badge utile">${esc(n.group_tag)}</span>
          ${statusBadge}
        </div>
        <h2 class="card-title">${esc(stripHtml(n.title))}</h2>
        <div style="margin:8px 0;font-size:14px;line-height:1.5;color:var(--text);">${renderSafeMd(n.summary_it || "")}</div>
        ${renderProConFeas(n.summary_pro, n.summary_con, n.feasibility_label, n.feasibility_note)}
        <div class="row" style="margin-top:10px;">
          <button id="translateFullBtn" class="btn sm primary" ${isRunning ? "disabled" : ""}>${btnLabel}</button>
          <a class="btn sm ghost" style="text-align:center;text-decoration:none;" href="${esc(n.url)}" target="_blank" rel="noopener">Apri articolo originale ↗</a>
        </div>
        <div id="fullTransBox" style="margin-top:12px;">
          ${(n.full_translation_it || n.deepen_result_md) ? `<div class="example-box"><strong>Articolo tradotto e spiegato</strong>\n${renderSafeMd(n.full_translation_it || n.deepen_result_md)}</div>` : ""}
        </div>
        <div id="detailFbWrap" style="margin-top:12px;display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:11.5px;border-top:1px solid var(--line);padding-top:8px;">
          <button type="button" class="btn sm ghost" id="detailFbUp">👍 Utile</button>
          <button type="button" class="btn sm ghost" id="detailFbDown">👎 Migliorabile</button>
        </div>
      `;
      const _detEng = (n.summary_mode === "algo" || n.summary_mode === "extractive") ? "algo" : ((state.health && state.health.preferred_llm_target === "android_phone") ? "android_phone" : "pc_local");
      const _dfu = $("detailFbUp");
      const _dfd = $("detailFbDown");
      const _dfw = $("detailFbWrap");
      if (_dfu && _dfw) {
        _dfu.addEventListener("click", async () => {
          try {
            await api(`/api/v1/news/${encodeURIComponent(nid)}/feedback`, { method: "POST", body: JSON.stringify({ engine_used: _detEng, rating: 1, reason_tag: "ottima_sintesi" }) });
            _dfw.innerHTML = `<span class="muted">Feedback salvato — useremo questo per i prossimi</span>`;
          } catch (err) { toast(`Errore feedback: ${err.message || err}`); }
        });
      }
      if (_dfd && _dfw) {
        _dfd.addEventListener("click", () => {
          const pills = [
            ["pro_contro_finti", "Pro/Contro finti"],
            ["posso_farlo_inutile", "Posso farlo inutile"],
            ["troppo_generico", "Troppo generico"],
            ["troppo_tecnico", "Troppo tecnico"],
          ];
          _dfw.innerHTML = pills.map(([t, l]) => `<button type="button" class="btn sm" data-dfb-tag="${t}">${l}</button>`).join("");
          _dfw.querySelectorAll("[data-dfb-tag]").forEach((pb) => {
            pb.addEventListener("click", async () => {
              try {
                await api(`/api/v1/news/${encodeURIComponent(nid)}/feedback`, { method: "POST", body: JSON.stringify({ engine_used: _detEng, rating: -1, reason_tag: pb.dataset.dfbTag }) });
                _dfw.innerHTML = `<span class="muted">Feedback salvato — useremo questo per i prossimi</span>`;
              } catch (err) { toast(`Errore feedback: ${err.message || err}`); }
            });
          });
        });
      }
      $("translateFullBtn").addEventListener("click", async () => {
        const b = $("translateFullBtn");
        b.disabled = true;
        b.textContent = "⏳ Traduzione in corso…";
        $("fullTransBox").innerHTML = `<div class="muted">Scarico l'articolo e preparo la traduzione completa in italiano…</div>`;
        try {
          const tr = await api(`/api/v1/news/${encodeURIComponent(nid)}/translate`, { method: "POST", body: JSON.stringify({ force: isDone }) });
          if (tr && tr.fallback_algo) {
            $("fullTransBox").innerHTML = `<div class="example-box"><strong>Testo originale / estratto (algoritmo)</strong>\n${renderSafeMd(tr.full_translation_it || "")}</div>`;
            b.textContent = "Riprova traduzione / approfondimento";
            toast(tr.message || "Modalità algoritmo: mostrato testo estratto");
          } else {
            $("fullTransBox").innerHTML = `<div class="example-box"><strong>Articolo tradotto e spiegato</strong>\n${renderSafeMd((tr && tr.full_translation_it) || "")}</div>`;
            b.textContent = "Rigenera traduzione / approfondimento";
            toast(tr && tr.cached ? "Caricato dal DB" : "Traduzione completata e salvata");
          }
        } catch (err) {
          const msg = String((err && err.message) || err || "");
          const friendly = /failed to fetch|networkerror/i.test(msg)
            ? "Connessione interrotta durante la traduzione. Riprova tra qualche secondo o verifica il motore AI in Impostazioni."
            : msg;
          $("fullTransBox").innerHTML = `<div class="muted" style="color:var(--danger);">${esc(friendly)}</div>`;
          b.textContent = "Riprova traduzione / approfondimento";
        } finally {
          b.disabled = false;
        }
      });
    } catch (err) {
      box.innerHTML = `<div class="muted" style="color:var(--danger);">${esc(err.message)}</div>`;
    }
  }

  async function openGlobalSettings() {
    if (location.hash && !location.hash.startsWith("#/impostazioni")) {
      lastNonSettingsRoute = location.hash;
    } else if (!lastNonSettingsRoute || lastNonSettingsRoute.startsWith("#/impostazioni")) {
      lastNonSettingsRoute = `#/${state.currentView || "oggi"}`;
    }
    if (state.activeSubApp) closeSubApp();
    $("subAppShell").classList.add("hidden");
    $("appShell").classList.remove("hidden");
    document.querySelectorAll(".view").forEach((el) => el.classList.remove("active"));
    const impView = $("view-impostazioni");
    if (impView) impView.classList.add("active");
    document.querySelectorAll(".bottom-nav.bottom-nav-5").forEach((n) => n.classList.remove("nav-hidden"));
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === "impostazioni");
    });
    state.currentView = "impostazioni";
    const box = $("gsMainMount") || $("subAppContent");
    const ap = window.MorningAppearance ? window.MorningAppearance.get() : { style: "swiss", theme: "dark", accent: "swiss_red", custom_hex: "#D52B1E" };
    const apStyles = window.MorningAppearance ? window.MorningAppearance.STYLES : [];
    const apAccents = window.MorningAppearance ? window.MorningAppearance.ACCENTS : [];
    const previewMeta = {
      swiss: { r: "2px", bgD: "#0A0A0A", bgL: "#F4F4F0", ln: "1px solid var(--line-strong)" },
      graphite: { r: "8px", bgD: "#16161A", bgL: "#FFFFFF", ln: "1px solid rgba(140,140,160,0.28)" },
      paper: { r: "6px", bgD: "#1E1B18", bgL: "#FFFDF8", ln: "1px solid #9E9281" },
      bento: { r: "14px", bgD: "#181B20", bgL: "#FFFFFF", ln: "1px solid rgba(140,150,170,0.25)" },
    };
    if (!window._apphubAccAutoCloseBound) {
      window._apphubAccAutoCloseBound = true;
      window.addEventListener("hashchange", () => {
        if (!String(location.hash || "").startsWith("#/impostazioni")) {
          if (window._apphubOpenSettingsAcc) window._apphubOpenSettingsAcc.clear();
        }
      });
    }
    const openAccSet = window._apphubOpenSettingsAcc || (window._apphubOpenSettingsAcc = new Set());
    const _accOpen = (k) => (openAccSet.has(k) ? "open" : "");
    const curPackId = (window.MorningAppearance && window.MorningAppearance._globalPack) || "originale";
    const curPackObj = (window.MorningAppearance && (window.MorningAppearance._themePacks || []).find((t) => t.id === curPackId)) || { name: "Originale" };
    const curCmode = localStorage.getItem("apphub_compute_mode") || (window.MorningAppearance && window.MorningAppearance.get().compute_mode) || "best";
    const curModeLbl = { algo_only: "Solo algo", llm_only: "Solo LLM", best: "Auto", both: "Entrambi" }[curCmode] || "Auto";
    const isExpert = (document.body.dataset.uiMode || localStorage.getItem("apphub_ui_mode") || "basic") === "expert";
    const _mascotPoseForAcc = (key) => ({ aspetto: "curious", ai: "working", sync: "pc", diagnostica: "debug", debug: "debug" }[key] || "idle");
    const initMascotPose = _mascotPoseForAcc([...openAccSet][openAccSet.size - 1] || "");
    const lunaSvg = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`;
    const sunSvg = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41"/></svg>`;
    state.activeSubApp = { id: "_impostazioni", cleanup: null, hostedNodes: [] };
    box.innerHTML = `
      <div class="mascot-perched-banner">
        <div>
          <div style="font-size:13px;font-weight:700;">Impostazioni</div>
          <div class="muted" style="font-size:11.5px;">Apri una sezione · tieni premuto Focus per scorciatoie</div>
        </div>
        <div id="gsMascotSlot" class="mascot-perched" data-mascot-size="78">${window.FocusMascot ? window.FocusMascot.render(initMascotPose, { size: 78 }) : ""}</div>
      </div>
      <details class="settings-acc" data-acc="aspetto" ${_accOpen("aspetto")}>
        <summary class="settings-acc-sum"><span>Aspetto &amp; Temi</span><span class="settings-acc-meta" id="gsAccMetaAspetto">${esc(curPackObj.name || curPackId)} · ${ap.theme === "light" ? "Chiaro" : "Scuro"}</span></summary>
        <div class="settings-acc-body">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
            <div class="seg-toggle" role="group" aria-label="Modalità colore">
              <button type="button" id="gsThemeDark" class="${ap.theme === "dark" ? "active" : ""}" title="Scura">${lunaSvg}<span>Scura</span></button>
              <button type="button" id="gsThemeLight" class="${ap.theme === "light" ? "active" : ""}" title="Chiara">${sunSvg}<span>Chiara</span></button>
            </div>
            <button type="button" id="gsAppearanceReset" class="btn sm ghost" title="Ripristina Originale" aria-label="Ripristina Originale">↺</button>
          </div>
          <div class="tab-underline-bar">
            <button type="button" id="gsThemeTabLocal" class="tab-underline-btn active">Installati</button>
            <button type="button" id="gsThemeTabRemote" class="tab-underline-btn">Disponibili</button>
            <button type="button" id="gsThemeImportJsonBtn" class="btn sm ghost" style="margin-left:auto;font-size:11px;padding:3px 8px;">Importa</button>
            <button type="button" id="gsThemeRemoteRefreshBtn" class="btn sm ghost hidden" title="Aggiorna da GitHub" aria-label="Aggiorna da GitHub" style="padding:3px 7px;">↻</button>
          </div>
          <div id="gsThemeStoreGrid" class="theme-store-grid"><div class="muted" style="font-size:12px;">Caricamento temi…</div></div>
          <div id="gsThemeRemoteWrap" class="hidden">
            <div id="gsThemeRemoteMsg" class="muted" style="font-size:11.5px;margin-bottom:6px;">Caricamento catalogo GitHub…</div>
            <div id="gsThemeRemoteGrid" class="theme-store-grid"></div>
          </div>
        </div>
      </details>
      <details class="settings-acc" data-acc="ai" ${_accOpen("ai")}>
        <summary class="settings-acc-sum"><span>Motore AI &amp; Modalità</span><span class="settings-acc-meta">${esc(curModeLbl)}</span></summary>
        <div class="settings-acc-body">
        <div class="muted" style="font-size:12px;margin-bottom:8px;">Scegli se mostrare solo algoritmo, solo LLM, il meglio per ogni azione, oppure entrambi affiancati.</div>
        <div id="gsComputeModeRow">
          ${[["algo_only", "Solo algoritmo"], ["llm_only", "Solo LLM"], ["best", "Il meglio per ogni azione"], ["both", "Entrambi"]].map(([val, lbl]) => {
            return `<button type="button" class="btn sm ${curCmode === val ? "primary" : ""}" data-gs-cmode="${val}">${lbl}</button>`;
          }).join("")}
        </div>
      <div id="gsMotoreAiPanel">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
          <h3 style="margin:0;">Motore AI</h3>
          <span id="aiDerivedBadge" class="badge" style="font-size:10.5px;">PC Locale</span>
        </div>
        <div id="gsAiEnv" class="muted" style="font-size:12px;margin-bottom:8px;font-variant-numeric:tabular-nums;">Caricamento configurazione…</div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;">
          <button type="button" id="aiAutoCfgBtn" class="btn sm primary">Configura AI in automatico</button>
          <span id="aiAutoCfgMsg" class="muted" style="font-size:11.5px;"></span>
        </div>
        <div id="aiSubNavList" style="border-radius:12px;background:var(--surface-low,var(--bg-elevated));margin:8px 0;">
          <button type="button" class="ai-subrow-btn" data-ai-open="pc">
            <span><strong>PC Locale / Server Esterno</strong></span>
            <span class="ai-subrow-meta"><span id="aiSubMetaPc">—</span><span>›</span></span>
          </button>
          <button type="button" class="ai-subrow-btn" data-ai-open="phone">
            <span><strong>AI del Telefono</strong></span>
            <span class="ai-subrow-meta"><span id="aiSubMetaPhone">—</span><span>›</span></span>
          </button>
          <button type="button" class="ai-subrow-btn" data-ai-open="voice">
            <span><strong>Voce / Whisper</strong></span>
            <span class="ai-subrow-meta"><span id="aiSubMetaVoice">Auto</span><span>›</span></span>
          </button>
        </div>
        <div id="aiSubPanelHeader" class="hidden">
          <button type="button" id="aiSubBackBtn" class="btn sm ghost ai-subpanel-back">← Indietro</button>
        </div>
        <div id="aiCardsGrid" class="hidden" style="display:grid;gap:10px;margin-bottom:10px;">
          <div style="border-radius:10px;padding:10px;background:var(--surface-low,var(--bg-elevated));" id="aiCardPc">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <strong>PC Locale / Server Esterno</strong>
              <label style="font-size:11.5px;display:inline-flex;align-items:center;gap:4px;"><input type="checkbox" id="aiPcEnabled" checked /> Attivo</label>
            </div>
            <select id="aiPcProvider" style="width:100%;margin-bottom:6px;">
              <option value="llama_cpp">llama.cpp</option>
              <option value="ollama">Ollama</option>
              <option value="lm_studio">LM Studio</option>
              <option value="openai_compat">OpenAI-compatibile</option>
            </select>
            <div style="display:flex;gap:6px;margin-bottom:6px;">
              <input id="aiPcHost" type="text" placeholder="127.0.0.1 o https://..." style="flex:1;min-width:120px;" data-no-voice="true" />
              <input id="aiPcPort" type="number" min="1" max="65535" value="" placeholder="Porta" style="width:82px;font-variant-numeric:tabular-nums;" data-no-voice="true" />
            </div>
            <input id="aiPcApiKey" type="password" placeholder="API Key (opzionale, solo OpenAI-compat)" autocomplete="off" style="width:100%;margin-bottom:6px;display:none;" data-no-voice="true" />
            <div id="aiPcModelWrap" style="margin-bottom:6px;"><input id="aiPcModel" type="text" placeholder="Modello (auto-rilevato)" style="width:100%;" data-no-voice="true" /></div>
            <button type="button" id="aiPcDetectBtn" class="btn sm primary" style="width:100%;">Rileva automaticamente</button>
            <div id="aiPcDetectMsg" class="muted" style="font-size:11px;margin-top:4px;"></div>
          </div>
          <details id="aiCardTermuxWrap" open style="border:1px solid var(--line);border-radius:8px;padding:10px;background:var(--bg-elevated);">
            <summary id="aiCardTermuxSummary" style="cursor:pointer;font-weight:700;font-size:13px;list-style:none;">AI del Telefono</summary>
            <div id="aiCardTermux" style="margin-top:8px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <strong id="aiTmCardTitle">AI del Telefono</strong>
              <label style="font-size:11.5px;display:inline-flex;align-items:center;gap:4px;"><input type="checkbox" id="aiTmEnabled" /> Attivo</label>
            </div>
            <div id="aiNativeGgufWrap" style="display:none;margin-bottom:8px;">
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px;">
                <button type="button" id="aiImportGgufBtn" class="btn sm" style="flex:1;">Importa file .gguf</button>
                <button type="button" id="aiChooseModelsDirBtn" class="btn sm ghost" style="flex:1;">Collega cartella</button>
              </div>
              <div id="aiNativeGgufList" class="muted" style="font-size:11px;margin-top:4px;"></div>
            </div>
            <div id="aiModelDlWrap" style="border-top:1px solid var(--line);margin:8px 0;padding-top:8px;">
              <div style="font-size:10.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Traduttore offline EN→IT (OPUS-MT · ~300 MB)</div>
              <div id="aiOpusRow" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--line);border-radius:12px;margin-bottom:8px;">
                <div style="min-width:0;">
                  <div style="font-size:12px;font-weight:600;">OPUS-MT EN→IT (ONNX)</div>
                  <div id="aiOpusStatus" class="muted" style="font-size:11px;">Solo traduzione fedele · ~300 MB</div>
                </div>
                <button type="button" id="aiOpusDlBtn" class="btn sm primary">Scarica</button>
              </div>
              <div style="font-size:10.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Modelli generalisti (.gguf)</div>
              <div id="aiModelCatalogList" style="display:grid;gap:6px;"></div>
              <div id="aiModelDlProgress" class="hidden" style="margin-top:6px;">
                <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:3px;">
                  <span id="aiModelDlLabel">Download…</span>
                  <span id="aiModelDlPct" style="font-variant-numeric:tabular-nums;">0%</span>
                </div>
                <div style="height:6px;border-radius:999px;background:var(--line);overflow:hidden;">
                  <div id="aiModelDlBar" style="height:100%;width:0%;background:var(--accent);"></div>
                </div>
                <button type="button" id="aiModelDlCancelBtn" class="btn sm ghost" style="margin-top:4px;">Annulla</button>
              </div>
            </div>
            <!-- Valori interni fissi per retrocompatibilità salvataggio backend (127.0.0.1:8082) -->
            <select id="aiTmProvider" class="hidden" aria-hidden="true"><option value="llama_cpp" selected>llama.cpp</option></select>
            <input id="aiTmHost" type="hidden" value="127.0.0.1" />
            <input id="aiTmPort" type="hidden" value="8082" />
            <div id="aiTmModelWrap" class="hidden"><input id="aiTmModel" type="text" value="" data-no-voice="true" /></div>
            <div id="aiTmDetectMsg" class="muted" style="font-size:11px;margin-top:4px;"></div>
            <button type="button" id="aiTmSelftestBtn" class="btn sm" style="width:100%;margin-top:6px;">Test generazione (1 token)</button>
            <div id="aiTmSelftestOut" class="muted" style="font-size:11px;margin-top:4px;font-variant-numeric:tabular-nums;word-break:break-word;"></div>
            </div>
          </details>
        </div>
        <details class="ai-adv-details">
          <summary>Avanzate &amp; salvataggio manuale ▾</summary>
          <div class="ai-adv-body">
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <button id="gsAiSaveBtn" type="button" class="btn sm primary">Salva motore AI</button>
              <button id="gsAiTestBtn" type="button" class="btn sm">Test connessione</button>
              <button type="button" class="btn sm ghost" data-ai-wizard="external_pc">Wizard PC</button>
              <button type="button" class="btn sm ghost" data-ai-wizard="android_phone">Wizard Termux</button>
              <span id="gsAiTestOut" class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;"></span>
            </div>
            <div style="border-top:1px solid var(--line);padding-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;">
              <span class="muted"><strong>Motore LLM preferito (Ibrido)</strong></span>
              <select id="gsAiTarget" style="width:auto;min-width:165px;">
                <option value="auto">Auto (PC → Telefono)</option>
                <option value="pc_local">PC Locale</option>
                <option value="android_phone">Telefono (Termux)</option>
              </select>
            </div>
            <label style="display:flex;align-items:center;gap:8px;font-size:12px;color:var(--text-muted);">
              <input type="checkbox" id="gsAiAutoUpgrade" />
              Auto-sintetizza bozze algoritmo con LLM quando attivo
            </label>
          </div>
        </details>
        <div id="aiVoiceSubWrap" class="hidden" style="padding:10px;border-radius:10px;background:var(--surface-low,var(--bg-elevated));margin-top:8px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;">
            <span class="muted"><strong>Voce / Whisper locale</strong></span>
            <select id="gsAiWhisper" style="width:auto;min-width:150px;">
              <option value="auto">Auto</option>
              <option value="true">Attivo</option>
              <option value="false">Disattivo</option>
            </select>
          </div>
          <div class="muted" style="font-size:11px;margin-top:6px;">Se disattivo su Android, resta disponibile la dettatura da tastiera.</div>
        </div>
        <div id="gsVisionBox" class="muted" style="border-top:1px solid var(--line);margin-top:8px;padding-top:8px;font-size:12px;font-variant-numeric:tabular-nums;">Verifica Vision…</div>
        <div id="gsNewsFbStatsBox" class="muted" style="border-top:1px solid var(--line);margin-top:8px;padding-top:8px;font-size:12px;font-variant-numeric:tabular-nums;">Qualità sintesi: caricamento…</div>
      </div>
        </div>
      </details>
      <details class="settings-acc" data-acc="diagnostica" ${_accOpen("diagnostica")}>
        <summary class="settings-acc-sum"><span>Esperienza &amp; Diagnostica</span><span class="settings-acc-meta">Basica / Esperto</span></summary>
        <div class="settings-acc-body">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:2px;font-size:12px;">
            <span><strong>Modalità interfaccia</strong></span>
            <select id="gsUiMode" style="width:auto;min-width:130px;">
              <option value="basic">Basica</option>
              <option value="expert">Esperto</option>
            </select>
          </div>
          <div class="muted" style="font-size:10.5px;margin-bottom:8px;">Sblocca controlli AI manuali, scheduler, statistiche e modalità Debug.</div>
          <label style="display:flex;align-items:center;gap:8px;font-size:12px;margin-bottom:2px;">
            <input type="checkbox" id="gsDebugMode" />
            Modalità Debug (icona 🔧 in header)
          </label>
          <div id="gsDebugHint" class="muted" style="font-size:10.5px;margin:0 0 6px 22px;">Attiva modalità Esperto per usare Debug.</div>
          <label style="display:flex;align-items:center;gap:8px;font-size:12px;">
            <input type="checkbox" id="gsHaptics" />
            Feedback tattile (mobile)
          </label>
          <div style="border-top:1px solid rgba(255,255,255,0.06);margin-top:10px;padding-top:10px;">
            <button type="button" id="gsOpenTutorialBtn" class="btn sm ghost" style="width:100%;">Rivedi tutorial &amp; Guida</button>
          </div>
        </div>
      </details>
      <details class="settings-acc" data-acc="sync" ${_accOpen("sync")}>
        <summary class="settings-acc-sum"><span>Sincronizzazione col PC</span><span class="settings-acc-meta">LAN / Tailscale</span></summary>
        <div class="settings-acc-body">
        <div class="muted" style="font-size:11.5px;margin-bottom:6px;">Indirizzo del PC (Tailscale HTTPS o IP LAN) per sincronizzare notizie e delegare la sintesi LLM dal telefono.</div>
        <div style="display:grid;gap:6px;">
          <input id="gsSyncUrl" type="text" placeholder="https://<URL-TAILSCALE> o http://<IP-LAN>:8765" data-no-voice="true" />
          <div style="display:flex;gap:6px;align-items:center;">
            <input id="gsSyncToken" type="password" placeholder="Token PC (opzionale)" autocomplete="off" style="flex:1;" data-no-voice="true" />
            <span id="gsSyncTokBadge" class="badge">Assente</span>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <button type="button" id="gsSyncSaveBtn" class="btn sm primary">Salva</button>
            <button type="button" id="gsSyncTestBtn" class="btn sm">Test connessione</button>
            <span id="gsSyncMsg" class="muted" style="font-size:11.5px;"></span>
          </div>
        </div>
        </div>
      </details>
      <details class="settings-acc" data-acc="versioni" ${_accOpen("versioni")}>
        <summary class="settings-acc-sum"><span>Versioni &amp; Aggiornamenti</span><span class="settings-acc-meta">2.1.0-beta.1</span></summary>
        <div class="settings-acc-body">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
          <div>
            <div style="font-size:14px;font-weight:700;" id="gsVerLabel">2.1.0-beta.1 · Beta</div>
            <div class="muted" style="font-size:11.5px;" id="gsVerMeta">Codice AppHub · Schema DB —</div>
          </div>
          <div style="display:flex;gap:6px;align-items:center;">
            <select id="gsVerChannel" style="width:auto;min-width:105px;">
              <option value="stable">Stabile</option>
              <option value="beta">Beta</option>
            </select>
            <button type="button" class="btn sm primary" id="gsVerCheckBtn">Controlla ora</button>
          </div>
        </div>
        <div id="gsVerRollbackWrap" class="hidden" style="margin-bottom:8px;">
          <button type="button" class="btn sm danger" id="gsVerRollbackBtn">Torna alla versione precedente</button>
        </div>
        <div id="gsVerStatus" class="muted" style="font-size:12px;margin-bottom:6px;"></div>
        <div id="gsVerList" class="muted" style="font-size:12px;">Premi “Controlla ora” per caricare la lista release Git.</div>
        <div style="border-top:1px solid var(--line);margin-top:10px;padding-top:10px;">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Sorgente aggiornamenti (GitHub)</div>
          <div style="display:grid;gap:6px;">
            <input id="gsGhRepo" type="text" placeholder="owner/repo o https://github.com/owner/repo" data-no-voice="true" />
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <button type="button" id="gsGhSaveBtn" class="btn sm primary">Salva</button>
              <button type="button" id="gsOpenNativeAndroidBtn" class="btn sm ghost hidden">Connessione server (Android)</button>
              <span id="gsGhMsg" class="muted" style="font-size:11.5px;"></span>
            </div>
            <details style="margin-top:4px;">
              <summary class="muted" style="cursor:pointer;font-size:11px;">Opzioni avanzate (rate-limit GitHub)</summary>
              <div style="display:flex;gap:6px;align-items:center;margin-top:6px;">
                <input id="gsGhToken" type="password" placeholder="Token opzionale (solo per rate limit API)" autocomplete="off" style="flex:1;" data-no-voice="true" />
                <button type="button" id="gsGhClearTokBtn" class="btn sm ghost">Rimuovi</button>
              </div>
            </details>
          </div>
        </div>
        <div style="border-top:1px solid var(--line);margin-top:10px;padding-top:10px;">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Guscio APK Android</div>
          <div id="gsApkInstalledInfo" class="muted" style="font-size:12px;margin-bottom:6px;">APK installato: —</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <button type="button" id="gsCheckApkBtn" class="btn sm primary">Controlla aggiornamento APK</button>
            <span id="gsApkOut" class="muted" style="font-size:12px;"></span>
          </div>
          <div id="gsApkLinkWrap" style="margin-top:6px;"></div>
        </div>
        </div>
      </details>
      <details class="settings-acc" data-acc="dati" ${_accOpen("dati")}>
        <summary class="settings-acc-sum"><span>Cataloghi, Dati &amp; Backup</span><span class="settings-acc-meta">4 sezioni</span></summary>
        <div class="settings-acc-body">
          <div id="dataSubNavList">
            <button type="button" class="ai-subrow-btn" data-data-open="cataloghi">
              <span><strong>Cataloghi automatici</strong></span>
              <span class="ai-subrow-meta"><span id="dataSubMetaCat">4 attivi</span><span>›</span></span>
            </button>
            <button type="button" class="ai-subrow-btn" data-data-open="news">
              <span><strong>Manutenzione Notizie</strong></span>
              <span class="ai-subrow-meta"><span>Pulizia</span><span>›</span></span>
            </button>
            <button type="button" class="ai-subrow-btn" data-data-open="backup">
              <span><strong>Backup &amp; Stanza Dati (.zip)</strong></span>
              <span class="ai-subrow-meta"><span>Export / Import</span><span>›</span></span>
            </button>
            <button type="button" class="ai-subrow-btn" data-data-open="reset">
              <span><strong>Meteo, Onboarding &amp; Reset</strong></span>
              <span class="ai-subrow-meta"><span>Sistema</span><span>›</span></span>
            </button>
          </div>
          <div id="dataSubPanelHeader" class="hidden">
            <button type="button" id="dataSubBackBtn" class="btn sm ghost ai-subpanel-back">← Indietro</button>
          </div>
          <div id="dataSubPanelsWrap" class="hidden">
            <div id="dataSubCataloghi" class="hidden">
              <div id="gsCatalogBox" class="muted" style="font-size:12.5px;font-variant-numeric:tabular-nums;">Caricamento stato cataloghi…</div>
            </div>
            <div id="dataSubNews" class="hidden">
              <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
                <button id="gsNewsClearAlgoBtn" type="button" class="btn sm">Elimina solo notizie algoritmo</button>
                <button id="gsNewsClearAllBtn" type="button" class="btn sm danger">Elimina tutte le notizie (test)</button>
              </div>
              <div id="gsNewsClearOut" class="muted" style="font-size:12px;"></div>
            </div>
            <div id="dataSubBackup" class="hidden">
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                <button id="gsExportDataRoomBtn" class="btn sm primary">Esporta Stanza Dati (.zip)</button>
                <label class="btn sm" style="cursor:pointer;">
                  Importa Stanza Dati (.zip)
                  <input id="gsImportDataRoomInp" type="file" accept=".zip" class="hidden" />
                </label>
              </div>
              <div id="gsDataRoomMsg" class="muted" style="font-size:12px;margin-top:8px;"></div>
            </div>
            <div id="dataSubReset" class="hidden">
              <div style="display:grid;gap:8px;">
                <a class="btn sm ghost" style="text-decoration:none;text-align:center;" href="#/app/meteo_outfit/guardaroba">Imposta località meteo →</a>
                <button id="gsLaunchOnboardBtn" class="btn sm">Rilancia onboarding</button>
                <button id="gsClearDemoBtn" class="btn sm hidden">Rimuovi dati demo</button>
                <button id="gsOpenSystemReset" class="btn sm">Apri Reset selettivo / Sistema →</button>
                <button id="gsFactoryResetBtn" class="btn sm danger">Reset Totale</button>
              </div>
            </div>
          </div>
        </div>
      </details>
      <details class="settings-acc" data-acc="debug" ${_accOpen("debug")} style="${isExpert ? "" : "display:none;"}">
        <summary class="settings-acc-sum"><span>Diagnostica &amp; Debug</span><span class="settings-acc-meta">Esperto</span></summary>
        <div class="settings-acc-body">
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button id="gsLogoutBtn" class="btn sm ghost">Esci / Logout</button>
            <a class="btn sm ghost" style="text-decoration:none;" href="#/hub">← Torna all'Hub</a>
          </div>
        </div>
      </details>`;
    if ($("gsMascotSlot") && window.FocusMascot) {
      window.FocusMascot.bindInteractive($("gsMascotSlot"), { size: 78 });
    }
    const _setAiSubView = (sub) => {
      const listEl = $("aiSubNavList");
      const hdrEl = $("aiSubPanelHeader");
      const gridEl = $("aiCardsGrid");
      const pcEl = $("aiCardPc");
      const tmEl = $("aiCardTermuxWrap");
      const vcEl = $("aiVoiceSubWrap");
      if (!listEl || !hdrEl) return;
      if (!sub) {
        listEl.classList.remove("hidden");
        hdrEl.classList.add("hidden");
        if (gridEl) gridEl.classList.add("hidden");
        if (pcEl) pcEl.style.display = "none";
        if (tmEl) tmEl.style.display = "none";
        if (vcEl) vcEl.classList.add("hidden");
        return;
      }
      listEl.classList.add("hidden");
      hdrEl.classList.remove("hidden");
      if (gridEl) gridEl.classList.remove("hidden");
      if (pcEl) pcEl.style.display = sub === "pc" ? "" : "none";
      if (tmEl) { tmEl.style.display = sub === "phone" ? "" : "none"; tmEl.open = true; }
      if (vcEl) vcEl.classList.toggle("hidden", sub !== "voice");
    };
    _setAiSubView(null);
    box.querySelectorAll("[data-ai-open]").forEach((btn) => {
      btn.onclick = () => _setAiSubView(btn.dataset.aiOpen);
    });
    if ($("aiSubBackBtn")) $("aiSubBackBtn").onclick = () => _setAiSubView(null);
    const _setDataSubView = (sub) => {
      const listEl = $("dataSubNavList");
      const hdrEl = $("dataSubPanelHeader");
      const wrapEl = $("dataSubPanelsWrap");
      const map = { cataloghi: $("dataSubCataloghi"), news: $("dataSubNews"), backup: $("dataSubBackup"), reset: $("dataSubReset") };
      if (!listEl || !hdrEl || !wrapEl) return;
      if (!sub) {
        listEl.classList.remove("hidden");
        hdrEl.classList.add("hidden");
        wrapEl.classList.add("hidden");
        Object.values(map).forEach((el) => { if (el) el.classList.add("hidden"); });
        return;
      }
      listEl.classList.add("hidden");
      hdrEl.classList.remove("hidden");
      wrapEl.classList.remove("hidden");
      Object.entries(map).forEach(([k, el]) => { if (el) el.classList.toggle("hidden", k !== sub); });
    };
    _setDataSubView(null);
    box.querySelectorAll("[data-data-open]").forEach((btn) => {
      btn.onclick = () => _setDataSubView(btn.dataset.dataOpen);
    });
    if ($("dataSubBackBtn")) $("dataSubBackBtn").onclick = () => _setDataSubView(null);
    box.querySelectorAll("details.settings-acc").forEach((det) => {
      det.addEventListener("toggle", () => {
        const key = det.dataset.acc;
        if (!key) return;
        if (det.open) openAccSet.add(key);
        else openAccSet.delete(key);
        if ($("gsMascotSlot") && window.FocusMascot) {
          const latestKey = [...openAccSet][openAccSet.size - 1] || "";
          $("gsMascotSlot").innerHTML = window.FocusMascot.render(_mascotPoseForAcc(latestKey), { size: 78 });
        }
      });
    });
    if ($("gsOpenTutorialBtn")) $("gsOpenTutorialBtn").onclick = () => { if (window.openAppHubTutorial) window.openAppHubTutorial(true); };
    $("gsThemeDark").onclick = () => { applyTheme("dark"); openGlobalSettings(); };
    $("gsThemeLight").onclick = () => { applyTheme("light"); openGlobalSettings(); };
    $("gsAppearanceReset").onclick = async () => {
      if (window.MorningAppearance && window.MorningAppearance.activateThemePack) {
        await window.MorningAppearance.activateThemePack("originale", "dark");
      } else if (window.MorningAppearance) {
        window.MorningAppearance.reset();
      }
      openGlobalSettings();
    };
    const _openThemeEditorModal = (themeObj, origTokens) => {
      const t = JSON.parse(JSON.stringify(themeObj));
      const tk = t.tokens || {};
      const orig = origTokens || JSON.parse(JSON.stringify(tk));
      openModal(`
        <h3 style="margin:0 0 10px;">Editor Tema: ${esc(t.name)}</h3>
        <div style="display:grid;gap:8px;font-size:12px;">
          <label>Nome copia<input id="teName" type="text" value="${esc(t.name)}" style="width:100%;" /></label>
          <div style="display:flex;gap:6px;">
            <button type="button" id="teModeDark" class="btn sm ${t.mode === "dark" ? "primary" : ""}">Scura</button>
            <button type="button" id="teModeLight" class="btn sm ${t.mode === "light" ? "primary" : ""}">Chiara</button>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            ${[
              ["--bg", "Sfondo (--bg)"],
              ["--surface", "Card (--surface)"],
              ["--surface-high", "Card alta"],
              ["--text", "Testo"],
              ["--muted", "Testo secondario"],
              ["--accent", "Accento"],
              ["--line", "Colore bordo"],
            ].map(([k, lbl]) => {
              const val = /^#[0-9a-fA-F]{6}$/.test(tk[k] || "") ? tk[k] : "#2A2A2A";
              return `<label style="display:grid;gap:2px;">${lbl}<div style="display:flex;gap:4px;"><input type="color" data-te-pick="${k}" value="${esc(val)}" style="width:32px;height:28px;padding:0;" /><input type="text" data-te-hex="${k}" value="${esc(tk[k] || val)}" style="flex:1;" /></div></label>`;
            }).join("")}
          </div>
          <label>Raggio angoli: <span id="teRadiusLbl">${esc(tk["--radius"] || "10px")}</span>
            <input id="teRadius" type="range" min="0" max="28" value="${parseInt(tk["--radius"] || "10", 10)}" style="width:100%;" />
          </label>
          <div style="display:flex;gap:8px;">
            <label style="flex:1;">Spessore bordo
              <select id="teBorderW" style="width:100%;">
                ${["0px", "1px", "2px"].map((v) => `<option value="${v}" ${(tk["--border-width"] || "1px") === v ? "selected" : ""}>${v}</option>`).join("")}
              </select>
            </label>
            <label style="flex:1;">Stile bordo
              <select id="teBorderS" style="width:100%;">
                ${["none", "solid", "dashed"].map((v) => `<option value="${v}" ${(tk["--border-style"] || "solid") === v ? "selected" : ""}>${v}</option>`).join("")}
              </select>
            </label>
          </div>
          <div id="tePreview" style="padding:12px;margin-top:4px;">
            <div style="font-weight:700;font-size:13px;">Anteprima Mini-Card</div>
            <div id="tePreviewMuted" style="font-size:11px;margin:2px 0 8px;">Testo secondario di esempio</div>
            <span id="tePreviewBtn" style="display:inline-block;padding:4px 10px;border-radius:6px;font-size:11.5px;font-weight:600;">Pulsante accento</span>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;margin-top:6px;">
            <button type="button" id="teRestoreBtn" class="btn sm ghost">Ripristina valori originali</button>
            <button type="button" id="teCancelBtn" class="btn sm">Annulla</button>
            <button type="button" id="teSaveBtn" class="btn sm primary">Salva e applica</button>
          </div>
        </div>
      `);
      const _syncPrev = () => {
        const pv = $("tePreview");
        if (!pv) return;
        const g = (k) => (document.querySelector(`[data-te-hex="${k}"]`) || {}).value || tk[k] || "";
        pv.style.background = g("--surface") || "#141414";
        pv.style.color = g("--text") || "#F2F2F2";
        pv.style.border = `${$("teBorderW").value} ${$("teBorderS").value} ${g("--line") || "#2A2A2A"}`;
        pv.style.borderRadius = `${$("teRadius").value}px`;
        if ($("teRadiusLbl")) $("teRadiusLbl").textContent = `${$("teRadius").value}px`;
        if ($("tePreviewMuted")) $("tePreviewMuted").style.color = g("--muted") || "#9A9A9A";
        if ($("tePreviewBtn")) {
          const ac = g("--accent") || "#D52B1E";
          $("tePreviewBtn").style.background = ac;
          $("tePreviewBtn").style.color = (window.MorningAppearance && window.MorningAppearance.computeCustomVars(ac, t.mode)["--on-accent"]) || "#FFFFFF";
        }
      };
      document.querySelectorAll("[data-te-pick]").forEach((p) => {
        p.oninput = () => {
          const h = document.querySelector(`[data-te-hex="${p.dataset.tePick}"]`);
          if (h) h.value = p.value.toUpperCase();
          _syncPrev();
        };
      });
      document.querySelectorAll("[data-te-hex]").forEach((h) => {
        h.oninput = () => {
          if (/^#[0-9a-fA-F]{6}$/.test(h.value)) {
            const p = document.querySelector(`[data-te-pick="${h.dataset.teHex}"]`);
            if (p) p.value = h.value;
          }
          _syncPrev();
        };
      });
      if ($("teRadius")) $("teRadius").oninput = _syncPrev;
      if ($("teBorderW")) $("teBorderW").onchange = _syncPrev;
      if ($("teBorderS")) $("teBorderS").onchange = _syncPrev;
      if ($("teModeDark")) $("teModeDark").onclick = () => { t.mode = "dark"; $("teModeDark").classList.add("primary"); $("teModeLight").classList.remove("primary"); _syncPrev(); };
      if ($("teModeLight")) $("teModeLight").onclick = () => { t.mode = "light"; $("teModeLight").classList.add("primary"); $("teModeDark").classList.remove("primary"); _syncPrev(); };
      if ($("teCancelBtn")) $("teCancelBtn").onclick = () => closeModal();
      if ($("teRestoreBtn")) $("teRestoreBtn").onclick = () => _openThemeEditorModal({ ...t, tokens: { ...orig } }, orig);
      if ($("teSaveBtn")) $("teSaveBtn").onclick = async () => {
        const nextTokens = {
          "--radius": `${$("teRadius").value}px`,
          "--border-width": $("teBorderW").value,
          "--border-style": $("teBorderS").value,
        };
        document.querySelectorAll("[data-te-hex]").forEach((h) => { nextTokens[h.dataset.teHex] = h.value.trim(); });
        try {
          const res = await api(`/api/v1/themes/${encodeURIComponent(t.id)}`, {
            method: "PATCH",
            body: JSON.stringify({ name: ($("teName").value || t.name).trim(), mode: t.mode, tokens: nextTokens }),
          });
          if (res.ok && window.MorningAppearance) {
            await window.MorningAppearance.activateThemePack(t.id, t.mode);
            toast("Tema personalizzato salvato e applicato.");
          }
          closeModal();
          openGlobalSettings();
        } catch (err) {
          toast(`Errore salvataggio tema: ${err.message || err}`);
        }
      };
      _syncPrev();
    };
    const _openThemeActionsModal = (t) => {
      const scopes = [
        ["focus", "Focus"], ["notizie", "Notizie"], ["menu", "Menu"], ["hub", "Hub"],
        ["cucina_dispensa", "Cucina"], ["palestra", "Palestra"], ["spese_budget", "Spese"],
        ["umore_mente", "Umore"], ["armadio", "Armadio"],
      ];
      openModal(`
        <h3 style="margin:0 0 6px;">${esc(t.name)}</h3>
        <div class="muted" style="font-size:12px;margin-bottom:10px;">${esc(t.description || (t.builtin ? "Tema base" : "Tema personalizzato"))}</div>
        <div style="display:grid;gap:6px;">
          <button type="button" id="thActApply" class="btn sm primary">Applica e attiva</button>
          <button type="button" id="thActScope" class="btn sm">Applica solo a schede/plugin</button>
          <button type="button" id="thActDup" class="btn sm">Modifica (crea copia)</button>
          ${t.id !== "originale" && !t.builtin ? `<button type="button" id="thActDel" class="btn sm danger">Elimina</button>` : ""}
        </div>
        <div id="thScopeWrap" class="hidden" style="margin-top:10px;border-top:1px solid var(--line);padding-top:8px;">
          <div class="muted" style="font-size:11px;margin-bottom:6px;">Scegli le schede/plugin a cui assegnare questo tema:</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;font-size:12px;">
            ${scopes.map(([id, lbl]) => {
              const curMap = (window.MorningAppearance && window.MorningAppearance._pluginThemes) || {};
              return `<label style="display:flex;align-items:center;gap:6px;"><input type="checkbox" data-th-scope="${id}" ${curMap[id] === t.id ? "checked" : ""} /> ${lbl}</label>`;
            }).join("")}
          </div>
          <button type="button" id="thScopeSaveBtn" class="btn sm primary" style="margin-top:8px;width:100%;">Salva assegnazioni</button>
        </div>
      `);
      if ($("thActApply")) $("thActApply").onclick = async () => {
        if (window.MorningAppearance) await window.MorningAppearance.activateThemePack(t.id);
        toast(`Tema attivo: ${t.name}`);
        closeModal();
        openGlobalSettings();
      };
      if ($("thActScope")) $("thActScope").onclick = () => $("thScopeWrap").classList.toggle("hidden");
      if ($("thScopeSaveBtn")) $("thScopeSaveBtn").onclick = async () => {
        const nextMap = { ...((window.MorningAppearance && window.MorningAppearance._pluginThemes) || {}) };
        document.querySelectorAll("[data-th-scope]").forEach((cb) => {
          if (cb.checked) nextMap[cb.dataset.thScope] = t.id;
          else if (nextMap[cb.dataset.thScope] === t.id) delete nextMap[cb.dataset.thScope];
        });
        await api("/api/v1/appearance", { method: "PATCH", body: JSON.stringify({ plugin_themes: nextMap, scope_themes: nextMap }) });
        if (window.MorningAppearance) window.MorningAppearance._pluginThemes = nextMap;
        toast("Assegnazioni salvate.");
        closeModal();
      };
      if ($("thActDup")) $("thActDup").onclick = async () => {
        try {
          const r = await api(`/api/v1/themes/${encodeURIComponent(t.id)}/duplicate`, { method: "POST", body: "{}" });
          if (r.ok && r.theme) {
            _openThemeEditorModal(r.theme, t.tokens);
          } else {
            toast(r.error || "Errore creazione copia.");
          }
        } catch (err) { toast(`Errore: ${err.message || err}`); }
      };
      if ($("thActDel")) $("thActDel").onclick = async () => {
        if (!confirm(`Eliminare il tema "${t.name}"?`)) return;
        try {
          await api(`/api/v1/themes/${encodeURIComponent(t.id)}`, { method: "DELETE" });
          if (window.MorningAppearance) await window.MorningAppearance.loadThemePacks();
          toast("Tema eliminato.");
          closeModal();
          openGlobalSettings();
        } catch (err) { toast(`Errore: ${err.message || err}`); }
      };
    };
    const _renderThemeStore = async () => {
      const grid = $("gsThemeStoreGrid");
      if (!grid) return;
      try {
        const data = window.MorningAppearance ? await window.MorningAppearance.loadThemePacks() : await api("/api/v1/themes");
        const list = (data && data.themes) || [];
        const activeId = (data && data.global_theme_pack) || "originale";
        grid.innerHTML = list.map((t) => {
          const dots = (t.preview_colors || ["#0A0A0A", "#141414", "#D52B1E"]).slice(0, 3)
            .map((c) => `<span class="theme-swatch-dot" style="background:${esc(c)};"></span>`).join("");
          return `<button type="button" class="theme-store-card ${t.id === activeId ? "active" : ""}" data-open-theme="${esc(t.id)}">
            <div class="theme-swatch-dots">${dots}</div>
            <div style="font-size:12.5px;font-weight:700;">${esc(t.name)}</div>
            <div class="muted" style="font-size:10.5px;">${t.builtin ? "Base" : "Copia"} · ${t.mode === "light" ? "Chiaro" : "Scuro"}${t.id === activeId ? " · Attivo" : ""}</div>
          </button>`;
        }).join("");
        grid.querySelectorAll("[data-open-theme]").forEach((btn) => {
          btn.onclick = () => {
            const picked = list.find((x) => x.id === btn.dataset.openTheme);
            if (picked) _openThemeActionsModal(picked);
          };
        });
      } catch (err) {
        grid.innerHTML = `<div class="muted" style="font-size:12px;">Errore caricamento temi.</div>`;
      }
    };
    _renderThemeStore();
    const _switchThemeTab = (mode) => {
      const localGrid = $("gsThemeStoreGrid");
      const remoteWrap = $("gsThemeRemoteWrap");
      const tabL = $("gsThemeTabLocal");
      const tabR = $("gsThemeTabRemote");
      const refBtn = $("gsThemeRemoteRefreshBtn");
      if (mode === "remote") {
        if (localGrid) localGrid.classList.add("hidden");
        if (remoteWrap) remoteWrap.classList.remove("hidden");
        if (tabL) tabL.classList.remove("active");
        if (tabR) tabR.classList.add("active");
        if (refBtn) refBtn.classList.remove("hidden");
      } else {
        if (localGrid) localGrid.classList.remove("hidden");
        if (remoteWrap) remoteWrap.classList.add("hidden");
        if (tabL) tabL.classList.add("active");
        if (tabR) tabR.classList.remove("active");
        if (refBtn) refBtn.classList.add("hidden");
      }
    };
    if ($("gsThemeTabLocal")) $("gsThemeTabLocal").onclick = () => _switchThemeTab("local");
    if ($("gsThemeTabRemote")) $("gsThemeTabRemote").onclick = () => _loadRemoteThemes();
    if ($("gsThemeRemoteRefreshBtn")) $("gsThemeRemoteRefreshBtn").onclick = () => _loadRemoteThemes();
    const _loadRemoteThemes = async () => {
      _switchThemeTab("remote");
      const msg = $("gsThemeRemoteMsg");
      const grid = $("gsThemeRemoteGrid");
      if (msg) msg.textContent = "Controllo catalogo temi su GitHub…";
      if (grid) grid.innerHTML = "";
      try {
        const res = await api(`/api/v1/themes/remote?force=1&_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true });
        if (!res || !res.ok) {
          if (msg) msg.textContent = (res && res.error) || "Catalogo GitHub non disponibile.";
          return;
        }
        const list = res.themes || [];
        if (msg) msg.textContent = `${list.length} temi trovati su ${res.repo_slug || "GitHub"} (${res.branch || "beta"}).`;
        if (grid) {
          grid.innerHTML = list.map((t) => {
            const dots = (t.preview_colors || ["#0A0A0A", "#141414", "#D52B1E"]).slice(0, 3)
              .map((c) => `<span class="theme-swatch-dot" style="background:${esc(c)};"></span>`).join("");
            return `<div class="theme-store-card">
              <div class="theme-swatch-dots">${dots}</div>
              <div style="font-size:12.5px;font-weight:700;">${esc(t.name)}</div>
              <div class="muted" style="font-size:10.5px;">${esc(t.author || "AppHub")} · ${t.mode === "light" ? "Chiaro" : "Scuro"} · ${t.installed ? "Installato" : "Disponibile"}</div>
              <div style="display:flex;gap:4px;margin-top:4px;flex-wrap:wrap;">
                ${t.installed
                  ? `<button type="button" class="btn sm primary" data-rem-apply="${esc(t.id)}" data-rem-mode="${esc(t.mode)}">Applica</button><button type="button" class="btn sm danger" data-rem-del="${esc(t.id)}">Disinstalla</button>`
                  : `<button type="button" class="btn sm primary" data-rem-inst="${esc(t.id)}">Installa</button>`}
              </div>
            </div>`;
          }).join("");
          grid.querySelectorAll("[data-rem-inst]").forEach((b) => {
            b.onclick = async () => {
              b.disabled = true;
              b.textContent = "Installazione…";
              try {
                const ir = await api("/api/v1/themes/remote/install", { method: "POST", body: JSON.stringify({ id: b.dataset.remInst }) });
                if (ir.ok) {
                  toast(`Tema "${ir.theme.name}" installato.`);
                  if (window.MorningAppearance) await window.MorningAppearance.loadThemePacks();
                  _renderThemeStore();
                  _loadRemoteThemes();
                } else {
                  toast(ir.error || "Errore installazione tema.");
                  b.disabled = false;
                  b.textContent = "Installa";
                }
              } catch (err) {
                toast(`Errore: ${err.message || err}`);
                b.disabled = false;
                b.textContent = "Installa";
              }
            };
          });
          grid.querySelectorAll("[data-rem-apply]").forEach((b) => {
            b.onclick = async () => {
              if (window.MorningAppearance) await window.MorningAppearance.activateThemePack(b.dataset.remApply, b.dataset.remMode);
              toast("Tema applicato.");
              _renderThemeStore();
            };
          });
          grid.querySelectorAll("[data-rem-del]").forEach((b) => {
            b.onclick = async () => {
              if (!confirm(`Disinstallare il tema "${b.dataset.remDel}"?`)) return;
              try {
                await api(`/api/v1/themes/${encodeURIComponent(b.dataset.remDel)}`, { method: "DELETE" });
                if (window.MorningAppearance) await window.MorningAppearance.loadThemePacks();
                toast("Tema disinstallato.");
                _renderThemeStore();
                _loadRemoteThemes();
              } catch (err) { toast(`Errore: ${err.message || err}`); }
            };
          });
        }
      } catch (err) {
        if (msg) msg.textContent = `Errore: ${err.message || err}`;
      }
    };
    if ($("gsThemeRemoteCheckBtn")) $("gsThemeRemoteCheckBtn").onclick = _loadRemoteThemes;
    if ($("gsThemeImportJsonBtn")) {
      $("gsThemeImportJsonBtn").onclick = () => {
        openModal(`
          <h3 style="margin:0 0 8px;">Importa tema JSON locale</h3>
          <textarea id="thImpJsonTxt" rows="7" placeholder='{"format":"apphub_theme_v1","id":"...","name":"...","mode":"dark","tokens":{...}}' style="width:100%;font-family:var(--font-mono);font-size:11px;"></textarea>
          <div style="display:flex;gap:6px;justify-content:flex-end;margin-top:8px;">
            <button type="button" id="thImpCancel" class="btn sm">Annulla</button>
            <button type="button" id="thImpGo" class="btn sm primary">Importa</button>
          </div>
        `);
        if ($("thImpCancel")) $("thImpCancel").onclick = () => closeModal();
        if ($("thImpGo")) $("thImpGo").onclick = async () => {
          try {
            const obj = JSON.parse(($("thImpJsonTxt").value || "").trim());
            const r = await api("/api/v1/themes/install", { method: "POST", body: JSON.stringify({ theme: obj }) });
            if (r.ok) {
              toast(`Tema "${r.theme.name}" importato.`);
              closeModal();
              _renderThemeStore();
            } else toast(r.error || "Errore importazione");
          } catch (err) { toast(`JSON non valido: ${err.message || err}`); }
        };
      };
    }
    // Modalità motori (compute_mode) + Wizard AI "Ok, ho fatto"
    box.querySelectorAll("[data-gs-cmode]").forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.dataset.gsCmode || "best";
        try { localStorage.setItem("apphub_compute_mode", mode); } catch (_) {}
        if (window.MorningAppearance) window.MorningAppearance.set({ compute_mode: mode });
        box.querySelectorAll("[data-gs-cmode]").forEach((b) => {
          b.classList.toggle("primary", b.dataset.gsCmode === mode);
        });
        _updateInstanceBadge();
        toast(`Modalità motori: ${btn.textContent.trim()}`);
      };
    });

    box.querySelectorAll("[data-ai-wizard]").forEach((btn) => {
      btn.onclick = () => openAiWizardModal(btn.dataset.aiWizard);
    });

    const PROV_DEFAULT_PORT = { llama_cpp: 8082, ollama: 11434, lm_studio: 1234, openai_compat: 8080 };
    const buildHostPortUrl = (hostVal, portVal, prov) => {
      let raw = String(hostVal || "").trim().replace(/\/+$/, "");
      if (!raw) return "";
      const hadScheme = /^https?:\/\//i.test(raw);
      const isHttps = /^https:\/\//i.test(raw);
      const temp = hadScheme ? raw : `http://${raw}`;
      try {
        const u = new URL(temp);
        const p = String(portVal || "").trim();
        const isTs = (u.hostname || "").toLowerCase().endsWith(".ts.net");
        if (p) {
          u.port = p;
        } else if (isTs || isHttps || hadScheme) {
          // Rispetta esplicitamente porta vuota / https:// / *.ts.net
          u.port = "";
        }
        return u.toString().replace(/\/+$/, "");
      } catch (_) {
        return raw;
      }
    };
    const updateDerivedBadge = () => {
      const pcOn = !!($("aiPcEnabled") && $("aiPcEnabled").checked);
      const tmOn = !!($("aiTmEnabled") && $("aiTmEnabled").checked);
      const badge = $("aiDerivedBadge");
      if (!badge) return;
      if (!pcOn && !tmOn) badge.textContent = "Zero-IA (Solo regole)";
      else if (pcOn && tmOn) badge.textContent = "Ibrido (PC → Android)";
      else if (pcOn) badge.textContent = "PC Locale";
      else badge.textContent = "Android / Termux";
    };
    const syncProvPort = (provId, portId, keyId) => {
      const provEl = $(provId);
      const portEl = $(portId);
      if (!provEl || !portEl) return;
      provEl.onchange = () => {
        if (keyId && $(keyId)) $(keyId).style.display = provEl.value === "openai_compat" ? "block" : "none";
      };
    };
    syncProvPort("aiPcProvider", "aiPcPort", "aiPcApiKey");
    syncProvPort("aiTmProvider", "aiTmPort", null);
    if ($("aiPcEnabled")) $("aiPcEnabled").onchange = updateDerivedBadge;
    if ($("aiTmEnabled")) $("aiTmEnabled").onchange = updateDerivedBadge;

    const wireAutoDetect = (prefix) => {
      const btn = $(`${prefix}DetectBtn`);
      const provEl = $(`${prefix}Provider`);
      const hostEl = $(`${prefix}Host`);
      const portEl = $(`${prefix}Port`);
      const wrap = $(`${prefix}ModelWrap`);
      const msg = $(`${prefix}DetectMsg`);
      if (!btn || !provEl || !hostEl || !portEl || !wrap || !msg) return;
      btn.onclick = async () => {
        btn.disabled = true;
        const prov = provEl.value;
        const fullUrl = buildHostPortUrl(hostEl.value, portEl.value, prov);
        msg.textContent = `Scansione ${fullUrl}…`;
        try {
          const res = await api("/api/v1/ai/probe", { method: "POST", body: JSON.stringify({ url: fullUrl, provider: prov }) });
          if (res.found) {
            try {
              const fu = new URL(res.found.base_url);
              hostEl.value = fu.hostname;
              if (fu.port) portEl.value = fu.port;
            } catch (_) {}
            const models = Array.isArray(res.found.models) && res.found.models.length
              ? res.found.models
              : (res.found.model ? [res.found.model] : []);
            if (models.length > 1) {
              wrap.innerHTML = `<select id="${prefix}Model" style="width:100%;">${models.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join("")}</select>`;
              msg.textContent = `Trovati ${models.length} modelli su ${res.found.base_url}`;
            } else {
              wrap.innerHTML = `<input id="${prefix}Model" type="text" value="${esc(models[0] || "")}" style="width:100%;" data-no-voice="true" />`;
              msg.textContent = models[0] ? `Rilevato: ${models[0]}` : `Server attivo su ${res.found.base_url}`;
            }
            msg.style.color = "var(--ok, #22C55E)";
          } else {
            msg.style.color = "var(--accent-text)";
            msg.textContent = `Nessun server rilevato su ${fullUrl}`;
          }
        } catch (err) {
          msg.style.color = "var(--accent-text)";
          msg.textContent = `Errore: ${err.message}`;
        } finally {
          btn.disabled = false;
        }
      };
    };
    wireAutoDetect("aiPc");
    wireAutoDetect("aiTm");
    updateDerivedBadge();
    $("gsOpenSystemReset").onclick = () => { location.hash = "#/app/morning_ai/sistema"; };
    $("gsExportDataRoomBtn").onclick = async () => {
      try {
        const resp = await fetch("/api/v1/data-room/export", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
          body: JSON.stringify({ include_armadio_media: false }),
        });
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        const blob = await resp.blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "stanza_dati.zip";
        a.click();
        toast("Stanza Dati esportata (.zip).");
      } catch (err) {
        toast("Errore export: " + (err.message || err));
      }
    };
    const drInp = $("gsImportDataRoomInp");
    if (drInp) drInp.onchange = async () => {
      if (!drInp.files || !drInp.files[0]) return;
      const conf = prompt('Scrivi "IMPORTA" per confermare il ripristino della Stanza Dati (verrà creato un backup automatico):');
      if (conf !== "IMPORTA") { drInp.value = ""; return; }
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const res = await api("/api/v1/data-room/import", {
            method: "POST",
            body: JSON.stringify({ zip_base64: String(reader.result || "") }),
          });
          $("gsDataRoomMsg").textContent = `Ripristinati ${res.restored_files || 0} file. Backup: ${res.backup_dir || ""}`;
          toast("Stanza Dati importata!");
        } catch (err) {
          $("gsDataRoomMsg").textContent = "Errore import: " + (err.message || err);
        } finally {
          drInp.value = "";
        }
      };
      reader.readAsDataURL(drInp.files[0]);
    };
    $("gsLaunchOnboardBtn").onclick = () => {
      if (window.MorningOnboarding) window.MorningOnboarding.openWizard({}, () => openGlobalSettings());
    };
    $("gsFactoryResetBtn").onclick = async () => {
      const conf = prompt('Scrivi "RESET TOTALE" per confermare (verrà creato un backup automatico):');
      if (conf !== "RESET TOTALE") return;
      try {
        await api("/api/v1/system/factory-reset", { method: "POST", body: JSON.stringify({ confirm_text: "RESET TOTALE" }) });
        toast("Reset totale eseguito con backup.");
        if (window.MorningOnboarding) window.MorningOnboarding.openWizard({}, () => location.reload());
      } catch (err) {
        toast("Errore reset: " + (err.message || err));
      }
    };
    api("/api/v1/profile").then((pf) => {
      const cd = $("gsClearDemoBtn");
      if (cd && pf && pf.demo_loaded) {
        cd.classList.remove("hidden");
        cd.onclick = async () => {
          await api("/api/v1/demo/clear", { method: "POST", body: "{}" });
          toast("Dati demo rimossi.");
          cd.classList.add("hidden");
        };
      }
    }).catch(() => {});
    $("gsLogoutBtn").onclick = async () => {
      try { await api("/api/v1/auth/logout", { method: "POST", body: "{}" }); } catch (_) {}
      location.reload();
    };
    if ($("gsApkInstalledInfo")) {
      const hasNativeVer = window.AppHubHost && typeof window.AppHubHost.getAppVersion === "function";
      const apkVn = hasNativeVer ? String(window.AppHubHost.getAppVersion() || "").trim() : "";
      $("gsApkInstalledInfo").textContent = apkVn
        ? `APK installato: v${apkVn}`
        : "APK installato: sconosciuta (browser)";
    }
    if ($("gsCheckApkBtn")) {
      $("gsCheckApkBtn").onclick = async () => {
        const btn = $("gsCheckApkBtn");
        const out = $("gsApkOut");
        const linkWrap = $("gsApkLinkWrap");
        btn.disabled = true;
        if (out) out.textContent = "Controllo ultima release APK…";
        if (linkWrap) linkWrap.innerHTML = "";
        try {
          const r = await api(`/api/v1/apk/latest?_t=${Date.now()}`, { cache: "no-store" });
          if (r.ok && r.download_url) {
            const safeDl = /^https:\/\/github\.com\/.*\/releases\/download\//i.test(String(r.download_url))
              ? `/api/v1/apk/download?source=github${r.asset_id ? `&asset_id=${encodeURIComponent(r.asset_id)}` : ""}`
              : String(r.download_url);
            let absDl = safeDl;
            try { absDl = new URL(safeDl, window.location.origin).href; } catch (_) {}
            if (out) out.textContent = `Disponibile: ${r.apk_version_name || r.tag || "nuova"}${r.notes ? ` · ${r.notes.slice(0, 80)}` : ""}`;
            if (linkWrap) {
              if (window.AppHubHost && typeof window.AppHubHost.downloadApk === "function") {
                linkWrap.innerHTML = `<button type="button" class="btn sm ok" id="gsApkDlNativeBtn">Scarica APK</button>`;
                const dlBtn = $("gsApkDlNativeBtn");
                if (dlBtn) {
                  dlBtn.onclick = () => {
                    toast("Avvio download APK…");
                    window.AppHubHost.downloadApk(absDl);
                  };
                }
              } else {
                linkWrap.innerHTML = `<a class="btn sm ok" href="${esc(absDl)}" target="_blank" rel="noopener" id="gsApkDlLink" style="text-decoration:none;">Scarica APK</a>`;
                const dlLnk = $("gsApkDlLink");
                if (dlLnk) dlLnk.addEventListener("click", () => toast("Bridge nativo assente: aggiorna l'APK o apri in Chrome"));
              }
            }
          } else {
            if (out) out.textContent = r.available === false
              ? (r.message || r.reason || "Nessuna nuova APK pubblicata per questa versione. Le modifiche web sono già aggiornate.")
              : (r.error ? `Nessuna nuova APK disponibile (${r.error}).` : "Nessun aggiornamento APK disponibile.");
          }
        } catch (err) {
          if (out) out.textContent = `Errore controllo APK: ${err.message}`;
        } finally {
          btn.disabled = false;
        }
      };
    }
    try {
      const aic = await api(`/api/v1/ai/config?_t=${Date.now()}`, { cache: "no-store" });
      const mode = aic.mode || "local_pc";
      const pc = aic.pc_local && typeof aic.pc_local === "object" ? aic.pc_local : {};
      const ap = aic.android_phone && typeof aic.android_phone === "object" ? aic.android_phone : {};
      if ($("aiPcEnabled")) $("aiPcEnabled").checked = pc.enabled !== undefined ? Boolean(pc.enabled) : (mode === "local_pc" || mode === "openai_compat");
      if ($("aiTmEnabled")) $("aiTmEnabled").checked = Boolean(ap.enabled) || mode === "android_phone";
      const pcProvLoaded = pc.provider || aic.provider;
      if ($("aiPcProvider") && pcProvLoaded && pcProvLoaded !== "none") $("aiPcProvider").value = pcProvLoaded;
      if ($("aiPcApiKey")) $("aiPcApiKey").style.display = $("aiPcProvider").value === "openai_compat" ? "block" : "none";
      const pcBaseLoaded = pc.base_url || aic.base_url || "";
      const pcPortLoaded = pc.port !== undefined && pc.port !== null ? String(pc.port) : (aic.port != null ? String(aic.port) : "");
      if (pcBaseLoaded) {
        try {
          const u = new URL(pcBaseLoaded);
          if ($("aiPcHost")) $("aiPcHost").value = pcBaseLoaded.replace(/:\d+$/, (m) => (u.port ? "" : m));
          if ($("aiPcPort")) $("aiPcPort").value = pcPortLoaded !== "" ? pcPortLoaded : (u.port || "");
        } catch (_) {
          if ($("aiPcHost")) $("aiPcHost").value = pcBaseLoaded;
          if ($("aiPcPort")) $("aiPcPort").value = pcPortLoaded;
        }
      } else {
        if ($("aiPcHost")) $("aiPcHost").value = "";
        if ($("aiPcPort")) $("aiPcPort").value = pcPortLoaded;
      }
      if ($("aiPcModel")) $("aiPcModel").value = pc.model || aic.model || "";
      // Ripopola card Telefono Android (Termux)
      if ($("aiTmProvider") && ap.provider && ap.provider !== "none") $("aiTmProvider").value = ap.provider;
      if (ap.base_url) {
        try {
          const tu = new URL(ap.base_url);
          if ($("aiTmHost")) $("aiTmHost").value = ap.base_url.replace(/:\d+$/, (m) => (tu.port ? "" : m));
          if ($("aiTmPort")) $("aiTmPort").value = ap.port != null && ap.port !== "" ? String(ap.port) : (tu.port || "");
        } catch (_) {
          if ($("aiTmHost")) $("aiTmHost").value = ap.base_url;
          if ($("aiTmPort")) $("aiTmPort").value = ap.port != null ? String(ap.port) : "";
        }
      } else {
        if ($("aiTmHost")) $("aiTmHost").value = "";
        if ($("aiTmPort")) $("aiTmPort").value = ap.port != null ? String(ap.port) : "";
      }
      if ($("aiTmModel") && ap.model) {
        const tmEl = $("aiTmModel");
        if (tmEl.tagName === "SELECT" && !Array.from(tmEl.options).some((o) => o.value === ap.model)) {
          const opt = document.createElement("option");
          opt.value = ap.model;
          opt.textContent = ap.model;
          tmEl.appendChild(opt);
        }
        tmEl.value = ap.model;
      }
      if ($("gsAiWhisper")) $("gsAiWhisper").value = aic.whisper_enabled === true ? "true" : (aic.whisper_enabled === false ? "false" : "auto");
      updateDerivedBadge();
      if ($("gsAiTarget")) $("gsAiTarget").value = aic.preferred_llm_target || "auto";
      const _renderThemeStore = async () => {
        const boxT = $("gsThemeStoreBox");
        const ovBox = $("gsThemeOverridesBox");
        if (!boxT) return;
        const data = window.MorningAppearance ? await window.MorningAppearance.loadThemePacks() : null;
        if (!data || !Array.isArray(data.themes)) { boxT.textContent = "Temi non disponibili."; return; }
        const gPack = data.global_theme_pack || "m3_expressive";
        const pMap = data.plugin_themes || {};
        if ($("gsDayNightEn")) $("gsDayNightEn").checked = Boolean(data.day_night_themes && data.day_night_themes.enabled);
        boxT.innerHTML = `<div style="display:grid;gap:8px;">` + data.themes.map((t) => {
          const dots = (t.preview_colors || []).map((c) => `<span style="width:12px;height:12px;border-radius:999px;background:${esc(c)};border:1px solid var(--line);display:inline-block;"></span>`).join("");
          const isG = t.id === gPack;
          return `<div style="border:1px solid ${isG ? "var(--accent)" : "var(--line)"};border-radius:10px;padding:8px 10px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div>
              <div style="display:flex;align-items:center;gap:6px;">${dots}<strong>${esc(t.name)}</strong><span class="badge">${t.builtin ? "Integrato" : "Installato"}</span><span class="badge">${t.mode === "light" ? "Chiaro" : "Scuro"}</span></div>
              <div class="muted" style="font-size:11px;margin-top:2px;">${esc(t.description || "")}</div>
            </div>
            <div style="display:flex;gap:5px;">
              <button type="button" class="btn sm ${isG ? "ok" : "primary"}" data-th-global="${esc(t.id)}">${isG ? "Attivo" : "Applica"}</button>
              <button type="button" class="btn sm" data-th-plugin="${esc(t.id)}">Applica a…</button>
              ${t.builtin ? "" : `<button type="button" class="btn sm danger" data-th-del="${esc(t.id)}">×</button>`}
            </div>
          </div>`;
        }).join("") + `</div>`;
        const ovEntries = Object.entries(pMap);
        if (ovBox) {
          ovBox.innerHTML = ovEntries.length
            ? `<strong>Override attivi:</strong> ` + ovEntries.map(([p, tid]) => `<span class="badge" style="margin-right:4px;">${esc(p)} → ${esc(tid)} <a href="#" data-th-rmov="${esc(p)}" style="color:inherit;margin-left:3px;text-decoration:none;">×</a></span>`).join("")
            : `Nessun override per singolo plugin.`;
          ovBox.querySelectorAll("[data-th-rmov]").forEach((a) => {
            a.addEventListener("click", async (e) => {
              e.preventDefault();
              const nextMap = { ...pMap };
              delete nextMap[a.dataset.thRmov];
              await api("/api/v1/appearance", { method: "PATCH", body: JSON.stringify({ plugin_themes: nextMap }) });
              _renderThemeStore();
            });
          });
        }
        boxT.querySelectorAll("[data-th-global]").forEach((b) => {
          b.addEventListener("click", async () => {
            await api("/api/v1/appearance", { method: "PATCH", body: JSON.stringify({ global_theme_pack: b.dataset.thGlobal }) });
            toast(`Tema globale: ${b.dataset.thGlobal}`);
            _renderThemeStore();
          });
        });
        boxT.querySelectorAll("[data-th-plugin]").forEach((b) => {
          b.addEventListener("click", () => {
            const tid = b.dataset.thPlugin;
            const targets = ["orto", "umore_mente", "palestra", "cucina_dispensa", "spese_budget", "libri", "film_serie", "armadio", "meteo_outfit", "calendario_agenda"];
            window.AppHubSheet.open({
              title: `Applica tema "${tid}" a…`,
              subtitle: "Scegli un singolo plugin o App Studio",
              actions: targets.map((pid) => ({
                label: pid + (pMap[pid] === tid ? " (attivo)" : ""),
                className: pMap[pid] === tid ? "btn sm ok block" : "btn sm block",
                onClick: async () => {
                  const nextMap = { ...pMap, [pid]: tid };
                  await api("/api/v1/appearance", { method: "PATCH", body: JSON.stringify({ plugin_themes: nextMap }) });
                  window.AppHubSheet.close();
                  toast(`Tema ${tid} applicato a ${pid}`);
                  _renderThemeStore();
                },
              })).concat([{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }]),
            });
          });
        });
        boxT.querySelectorAll("[data-th-del]").forEach((b) => {
          b.addEventListener("click", async () => {
            if (!confirm(`Eliminare il tema custom "${b.dataset.thDel}"?`)) return;
            await api(`/api/v1/themes/${encodeURIComponent(b.dataset.thDel)}`, { method: "DELETE" });
            _renderThemeStore();
          });
        });
      };
      _renderThemeStore();
      if ($("gsDayNightEn")) {
        $("gsDayNightEn").addEventListener("change", async () => {
          await api("/api/v1/appearance", { method: "PATCH", body: JSON.stringify({ day_night_themes: { enabled: Boolean($("gsDayNightEn").checked), day_theme: "carta_calda", night_theme: "m3_expressive", day_start: "07:00", night_start: "19:00" } }) });
          _renderThemeStore();
        });
      }
      if ($("gsThemeImportBtn")) {
        $("gsThemeImportBtn").addEventListener("click", () => {
          const url = prompt("Incolla URL https:// del file tema JSON (apphub_theme_v1):");
          if (!url) return;
          api("/api/v1/themes/install", { method: "POST", body: JSON.stringify({ url: url.trim() }) })
            .then((r) => { toast(`Tema installato: ${r.theme && r.theme.name}`); _renderThemeStore(); })
            .catch((err) => toast(`Errore tema: ${err.message || err}`));
        });
      }
      const _syncDebugToggleState = () => {
        const isExp = Boolean($("gsUiMode") && $("gsUiMode").value === "expert");
        const dbgCb = $("gsDebugMode");
        const hint = $("gsDebugHint");
        if (dbgCb) {
          dbgCb.disabled = !isExp;
          if (!isExp) dbgCb.checked = false;
        }
        if (hint) hint.style.display = isExp ? "none" : "block";
      };
      const _applyLocalUxToForm = (pr) => {
        if (!pr) return;
        if ($("gsUiMode")) $("gsUiMode").value = pr.ui_mode === "expert" ? "expert" : "basic";
        if ($("gsDebugMode")) $("gsDebugMode").checked = Boolean(pr.ui_mode === "expert" && pr.debug_mode);
        if ($("gsHaptics")) $("gsHaptics").checked = Boolean(pr.haptics_enabled);
        _syncDebugToggleState();
      };
      try {
        const cachedUx = JSON.parse(localStorage.getItem("apphub_ux_prefs") || "null");
        if (cachedUx) _applyLocalUxToForm(cachedUx);
      } catch (_) {}
      api(`/api/v1/preferences?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true }).then((pr) => {
        _applyLocalUxToForm(pr);
        _applyUxPrefs(pr);
      }).catch(() => _syncDebugToggleState());
      const _saveUxPref = async () => {
        const ui_mode = ($("gsUiMode") && $("gsUiMode").value) || "basic";
        const debug_mode = ui_mode === "expert" ? Boolean($("gsDebugMode") && $("gsDebugMode").checked) : false;
        const haptics_enabled = Boolean($("gsHaptics") && $("gsHaptics").checked);
        _syncDebugToggleState();
        const nextPr = { ui_mode, debug_mode, haptics_enabled };
        _applyUxPrefs(nextPr);
        try {
          await api("/api/v1/preferences", { method: "PATCH", body: JSON.stringify(nextPr) });
          toast("Preferenze salvate");
        } catch (err) {
          toast(`Errore salvataggio: ${err.message || err}`);
        }
      };
      if ($("gsUiMode")) $("gsUiMode").addEventListener("change", _saveUxPref);
      if ($("gsDebugMode")) $("gsDebugMode").addEventListener("change", _saveUxPref);
      if ($("gsHaptics")) $("gsHaptics").addEventListener("change", _saveUxPref);
      const _loadReleasesUI = async (force = false) => {
        const ch = ($("gsVerChannel") && $("gsVerChannel").value) || "stable";
        if ($("gsVerStatus")) $("gsVerStatus").textContent = force ? "Controllo su GitHub…" : "Caricamento cache…";
        try {
          const r = await api(`/api/v1/updates/check?channel=${encodeURIComponent(ch)}&force=${force ? 1 : 0}&_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true, timeoutMs: 12000 });
          if (r.current && $("gsVerLabel")) {
            $("gsVerLabel").textContent = r.current.display_label || r.current.version;
            $("gsVerMeta").textContent = `Schema DB ${r.current.schema_version ?? "—"}${r.current.commit ? ` · ${r.current.commit}` : ""}`;
            if ($("gsVerRollbackWrap")) $("gsVerRollbackWrap").classList.toggle("hidden", !r.current.previous_version);
          }
          if ($("gsVerStatus")) {
            $("gsVerStatus").textContent = r.offline_error
              ? `Offline / limite rete (${r.offline_error})`
              : (r.update_available && r.latest_for_channel
                ? `Disponibile: ${r.latest_for_channel.version}`
                : (r.message || (r.cached ? `Aggiornato (cache · ${r.checked_at || ""})` : "Sei sull'ultima versione.")));
          }
          const listEl = $("gsVerList");
          if (listEl) {
            const rels = Array.isArray(r.releases) ? r.releases : [];
            listEl.innerHTML = rels.length
              ? rels.map((rel) => `
                <div class="upd-rel-row">
                  <div>
                    <strong>${esc(rel.version)}</strong>
                    <span class="badge" style="margin-left:4px;">${esc(rel.channel_label || rel.channel)}</span>
                    ${rel.is_current ? `<span class="badge ok" style="margin-left:4px;">Attuale</span>` : ""}
                    <div class="muted" style="font-size:11px;">${esc(rel.published_at || "—")} · DB: ${rel.schema_compatible === true ? "compatibile" : (rel.schema_compatible === false ? "attento" : "n/d")}</div>
                  </div>
                  ${rel.is_current ? "" : `<button type="button" class="btn sm" data-upd-install="${esc(rel.tag)}">${rel.is_older ? "Torna a questa" : "Installa"}</button>`}
                </div>`).join("")
              : `<span class="muted">Nessuna release pubblicata per il canale ${esc(ch)}.</span>`;
            listEl.querySelectorAll("[data-upd-install]").forEach((btn) => {
              btn.addEventListener("click", async () => {
                const tag = btn.dataset.updInstall;
                if (!confirm(`Installare la versione ${tag}?`)) return;
                const origLabel = btn.textContent;
                btn.disabled = true;
                btn.textContent = "Installazione…";
                let failed = false;
                try {
                  const ar = await api("/api/v1/updates/apply", { method: "POST", body: JSON.stringify({ tag, confirmed: true }) });
                  if (ar && ar.ok) {
                    toast(`Versione ${tag} installata. Riavvia per applicare.`);
                  } else {
                    failed = true;
                    toast((ar && ar.error) || "Errore installazione");
                  }
                } catch (err) {
                  failed = true;
                  toast(`Errore: ${err.message || err}`);
                } finally {
                  btn.disabled = false;
                  if (failed) btn.textContent = origLabel;
                  else _loadReleasesUI(true);
                }
              });
            });
          }
        } catch (err) {
          if ($("gsVerStatus")) $("gsVerStatus").textContent = `Errore: ${err.message || err}`;
        }
      };
      api(`/api/v1/version?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true }).then((v) => {
        if ($("gsVerLabel")) $("gsVerLabel").textContent = v.display_label || v.version || "—";
        if ($("gsVerMeta")) $("gsVerMeta").textContent = `Schema DB ${v.schema_version ?? "—"}${v.commit ? ` · ${v.commit}` : ""}`;
        if ($("gsVerChannel")) $("gsVerChannel").value = v.update_channel_preference || "stable";
        if ($("gsVerRollbackWrap")) $("gsVerRollbackWrap").classList.toggle("hidden", !v.previous_version);
      }).catch(() => {});
      if ($("gsVerChannel")) {
        $("gsVerChannel").addEventListener("change", async () => {
          await api("/api/v1/updates/channel", { method: "PATCH", body: JSON.stringify({ channel: $("gsVerChannel").value }) }).catch(() => {});
          _loadReleasesUI(true);
        });
      }
      const _syncPcCfg = async () => {
        try {
          const sc = await api(`/api/v1/sync/config?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true });
          if ($("gsSyncUrl")) $("gsSyncUrl").value = sc.base_url || "";
          if ($("gsSyncTokBadge")) {
            $("gsSyncTokBadge").textContent = sc.has_token ? "Configurato" : "Assente";
            $("gsSyncTokBadge").classList.toggle("ok", Boolean(sc.has_token));
          }
        } catch (_) {}
      };
      _syncPcCfg();
      if ($("gsSyncSaveBtn")) {
        $("gsSyncSaveBtn").addEventListener("click", async () => {
          const base_url = ($("gsSyncUrl") && $("gsSyncUrl").value || "").trim();
          const token = ($("gsSyncToken") && $("gsSyncToken").value || "").trim();
          const body = { base_url, enabled: Boolean(base_url) };
          if (token) body.token = token;
          try {
            const res = await api("/api/v1/sync/config", { method: "PATCH", body: JSON.stringify(body) });
            if ($("gsSyncToken")) $("gsSyncToken").value = "";
            if ($("gsSyncTokBadge")) {
              $("gsSyncTokBadge").textContent = res.has_token ? "Configurato" : "Assente";
              $("gsSyncTokBadge").classList.toggle("ok", Boolean(res.has_token));
            }
            if ($("gsSyncMsg")) $("gsSyncMsg").textContent = "Salvato.";
            toast("Sincronizzazione PC salvata");
          } catch (err) {
            if ($("gsSyncMsg")) $("gsSyncMsg").textContent = `Errore: ${err.message || err}`;
          }
        });
      }
      if ($("gsSyncTestBtn")) {
        $("gsSyncTestBtn").addEventListener("click", async () => {
          const btn = $("gsSyncTestBtn");
          const origLabel = btn.textContent;
          const u = (($("gsSyncUrl") && $("gsSyncUrl").value) || "").trim().replace(/\/+$/, "");
          const token = (($("gsSyncToken") && $("gsSyncToken").value) || "").trim();
          if (!u) { if ($("gsSyncMsg")) $("gsSyncMsg").textContent = "Inserisci prima un indirizzo PC."; return; }
          btn.disabled = true;
          btn.textContent = "Test…";
          if ($("gsSyncMsg")) $("gsSyncMsg").textContent = "Test in corso…";
          try {
            const payload = { base_url: u };
            if (token) payload.token = token;
            const res = await api("/api/v1/sync/test", { method: "POST", body: JSON.stringify(payload), noCircuitBreak: true });
            if (res && res.ok) {
              const lat = typeof res.latency_ms === "number" ? ` · ${res.latency_ms}ms` : "";
              const lbl = res.display_label || res.remote_version || "online";
              if ($("gsSyncMsg")) $("gsSyncMsg").textContent = `OK (${lbl}${lat})`;
            } else {
              if ($("gsSyncMsg")) $("gsSyncMsg").textContent = `Non raggiungibile: ${(res && res.error) || "errore sconosciuto"}`;
            }
          } catch (err) {
            if ($("gsSyncMsg")) $("gsSyncMsg").textContent = `Non raggiungibile: ${err.message || err}`;
          } finally {
            btn.disabled = false;
            btn.textContent = origLabel;
          }
        });
      }
      if ($("gsVerCheckBtn")) $("gsVerCheckBtn").addEventListener("click", () => _loadReleasesUI(true));
      const _syncGhCfg = async () => {
        try {
          const gc = await api(`/api/v1/updates/config?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true });
          if ($("gsGhRepo")) $("gsGhRepo").value = gc.repo_slug || "";
          if ($("gsGhTokBadge")) {
            $("gsGhTokBadge").textContent = gc.has_token ? "Configurato" : "Assente";
            $("gsGhTokBadge").classList.toggle("ok", Boolean(gc.has_token));
          }
        } catch (_) {}
      };
      _syncGhCfg();
      if ($("gsGhSaveBtn")) {
        $("gsGhSaveBtn").addEventListener("click", async () => {
          const repo_slug = ($("gsGhRepo") && $("gsGhRepo").value || "").trim();
          const token = ($("gsGhToken") && $("gsGhToken").value || "").trim();
          const body = { repo_slug };
          if (token) body.token = token;
          try {
            const res = await api("/api/v1/updates/config", { method: "PATCH", body: JSON.stringify(body) });
            if ($("gsGhToken")) $("gsGhToken").value = "";
            if ($("gsGhTokBadge")) {
              $("gsGhTokBadge").textContent = res.has_token ? "Configurato" : "Assente";
              $("gsGhTokBadge").classList.toggle("ok", Boolean(res.has_token));
            }
            if ($("gsGhMsg")) $("gsGhMsg").textContent = "Salvato.";
            toast("Sorgente GitHub salvata");
          } catch (err) {
            if ($("gsGhMsg")) $("gsGhMsg").textContent = `Errore: ${err.message || err}`;
          }
        });
      }
      if ($("gsGhClearTokBtn")) {
        $("gsGhClearTokBtn").addEventListener("click", async () => {
          try {
            const res = await api("/api/v1/updates/config", { method: "PATCH", body: JSON.stringify({ clear_token: true }) });
            if ($("gsGhTokBadge")) {
              $("gsGhTokBadge").textContent = res.has_token ? "Configurato" : "Assente";
              $("gsGhTokBadge").classList.toggle("ok", Boolean(res.has_token));
            }
            if ($("gsGhMsg")) $("gsGhMsg").textContent = "Token rimosso.";
          } catch (err) {
            if ($("gsGhMsg")) $("gsGhMsg").textContent = `Errore: ${err.message || err}`;
          }
        });
      }
      if (window.AppHubHost && typeof window.AppHubHost.openNativeSettings === "function" && $("gsOpenNativeAndroidBtn")) {
        $("gsOpenNativeAndroidBtn").classList.remove("hidden");
        $("gsOpenNativeAndroidBtn").addEventListener("click", () => window.AppHubHost.openNativeSettings());
      }
      if ($("gsVerRollbackBtn")) {
        $("gsVerRollbackBtn").addEventListener("click", async () => {
          if (!confirm("Tornare alla versione precedente salvata?")) return;
          try {
            const rr = await api("/api/v1/updates/rollback", { method: "POST", body: "{}" });
            toast(rr.ok ? `Rollback eseguito${rr.schema_warning ? ` (${rr.schema_warning})` : ""}` : (rr.error || "Errore rollback"));
          } catch (err) {
            toast(`Errore rollback: ${err.message || err}`);
          }
        });
      }
      if ($("gsAiAutoUpgrade")) $("gsAiAutoUpgrade").checked = Boolean(aic.auto_upgrade_algo);
      const isAndroidTm = Boolean(state.health && state.health.runtime_role === "android_termux");
      const hasNativeApkHost = Boolean(window.AppHubHost && typeof window.AppHubHost.importGgufModel === "function");
      const hasNativeLlama = Boolean(window.AppHubHost && typeof window.AppHubHost.hasNativeLlama === "function" && window.AppHubHost.hasNativeLlama());
      const roleTxt = isAndroidTm ? (hasNativeLlama ? "Android (APK nativo)" : "Android (Mobile)") : "PC";
      $("gsAiEnv").textContent = `Ambiente: ${roleTxt} · Modalità: ${aic.mode} · API key: ${aic.has_api_key ? "presente" : "assente"}`;
      if ($("aiTmCardTitle")) {
        $("aiTmCardTitle").textContent = hasNativeLlama ? "AI del Telefono (APK nativo)" : "AI del Telefono";
      }
      if ($("aiTmSelftestBtn")) {
        const opusBtn = $("aiOpusDlBtn");
        const opusSt = $("aiOpusStatus");
        if (opusBtn && opusSt) {
          fetch("http://127.0.0.1:8082/v1/translate/status", { cache: "no-store" })
            .then((r) => r.json())
            .then((d) => {
              if (d && d.ready) {
                opusSt.textContent = "Pronto offline";
                opusBtn.textContent = "Elimina";
                opusBtn.classList.remove("primary");
                opusBtn.classList.add("ghost");
              }
            })
            .catch(() => {});
          opusBtn.onclick = async () => {
            try {
              opusBtn.disabled = true;
              const resp = await fetch("/api/v1/ai/models/download", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
                body: JSON.stringify({ model_id: "opus_mt_en_it" }),
                cache: "no-store",
              });
              const r = await resp.json().catch(() => ({}));
              if (resp.ok && r && r.ok) {
                opusSt.textContent = "Download avviato (~300 MB)…";
                toast("Download OPUS-MT avviato (~300 MB)");
              } else {
                const em = (r && r.error) || `HTTP ${resp.status}`;
                opusSt.textContent = `Errore: ${em}`;
                toast(`OPUS-MT (/api/v1/ai/models/download): ${em}`);
              }
            } catch (err) {
              const em = (err && err.message) || String(err);
              opusSt.textContent = `Errore rete: ${em}`;
              toast(`OPUS-MT (/api/v1/ai/models/download): ${em}`);
            } finally {
              opusBtn.disabled = false;
            }
          };
        }
        $("aiTmSelftestBtn").onclick = async () => {
          const btn = $("aiTmSelftestBtn");
          const out = $("aiTmSelftestOut");
          btn.disabled = true;
          btn.textContent = "Test in corso…";
          if (out) out.textContent = "Chiamata diretta a 127.0.0.1:8082…";
          try {
            const res = await api("/api/v1/ai/local-selftest", { method: "POST", body: JSON.stringify({}) });
            if (res && res.ok) {
              const tpsTxt = res.tps != null ? ` · ${res.tps} t/s` : "";
              if (out) out.innerHTML = `<span style="color:var(--ok);">OK · ${res.elapsed_ms} ms${tpsTxt} · "${esc(res.response_text || "")}"</span>`;
            } else {
              const errTxt = (res && res.error) || "errore sconosciuto";
              const stTxt = res && res.http_status ? `HTTP ${res.http_status} · ` : "";
              if (out) out.innerHTML = `<span style="color:var(--danger);">${esc(stTxt + errTxt)} (${res ? res.elapsed_ms : 0} ms)</span>`;
            }
          } catch (err) {
            if (out) out.innerHTML = `<span style="color:var(--danger);">${esc(err.message || err)}</span>`;
          } finally {
            btn.disabled = false;
            btn.textContent = "Test generazione (1 token)";
          }
        };
      }
      if ($("aiCardTermuxWrap") && $("aiCardTermuxSummary")) {
        if (isAndroidTm) {
          $("aiCardTermuxWrap").open = true;
          $("aiCardTermuxSummary").textContent = "AI del Telefono";
        } else {
          $("aiCardTermuxWrap").open = false;
          $("aiCardTermuxSummary").textContent = "AI del Telefono (solo Android / Termux)";
        }
      }
      const _refreshNativeGgufList = () => {
        try {
          if (window.AppHubHost && typeof window.AppHubHost.listLocalGgufModels === "function" && $("aiNativeGgufList")) {
            const arr = JSON.parse(window.AppHubHost.listLocalGgufModels() || "[]");
            $("aiNativeGgufList").textContent = arr.length ? `Rilevati (${arr.length}): ${arr.map((m) => m.name).join(", ")}` : "Nessun file .gguf rilevato.";
          }
        } catch (_) {}
      };
      window.onModelsFolderSelected = (uri) => {
        _refreshNativeGgufList();
        toast(uri ? "Cartella modelli collegata." : "Nessuna cartella selezionata.");
      };
      if (hasNativeApkHost && $("aiNativeGgufWrap")) {
        $("aiNativeGgufWrap").style.display = "";
        if ($("aiImportGgufBtn")) {
          $("aiImportGgufBtn").onclick = () => {
            if (window.AppHubHost && typeof window.AppHubHost.importGgufModel === "function") {
              window.AppHubHost.importGgufModel();
            } else {
              toast("Aggiorna l'APK per importare file .gguf dal telefono.");
            }
          };
        }
        if ($("aiChooseModelsDirBtn")) {
          $("aiChooseModelsDirBtn").onclick = () => {
            if (window.AppHubHost && typeof window.AppHubHost.chooseModelsFolder === "function") {
              window.AppHubHost.chooseModelsFolder();
            } else {
              toast("Aggiorna l'APK per collegare una cartella modelli (SAF).");
            }
          };
        }
        _refreshNativeGgufList();
      }
      if ($("aiModelCatalogList")) {
        const _clearDlTimer = () => {
          if (window._apphubModelDlTimer) {
            clearTimeout(window._apphubModelDlTimer);
            window._apphubModelDlTimer = null;
          }
        };
        const _renderDlBanner = (st) => {
          const wrap = $("aiModelDlProgress");
          const cancelBtn = $("aiModelDlCancelBtn");
          if (!wrap || !st) return;
          const s = String(st.status || "").toLowerCase();
          const pct = typeof st.percent === "number" ? st.percent : (st.progress_pct || 0);
          if (s === "downloading" || s === "running" || s === "queued") {
            wrap.classList.remove("hidden");
            if (cancelBtn) cancelBtn.style.display = "";
            const mbDone = (Number(st.downloaded_bytes || 0) / (1024 * 1024)).toFixed(1);
            const mbTot = Number(st.total_bytes || 0) > 0 ? (Number(st.total_bytes) / (1024 * 1024)).toFixed(0) : "?";
            if ($("aiModelDlLabel")) $("aiModelDlLabel").textContent = `${st.filename} · ${mbDone}/${mbTot} MB · ${st.speed_mb_s || 0} MB/s`;
            if ($("aiModelDlPct")) $("aiModelDlPct").textContent = `${pct}%`;
            if ($("aiModelDlBar")) $("aiModelDlBar").style.width = `${pct}%`;
            return "active";
          }
          if (s === "completed" || s === "done" || s === "ready" || Number(pct) >= 100) {
            wrap.classList.add("hidden");
            if (cancelBtn) cancelBtn.style.display = "none";
            return "completed";
          }
          if (s === "error" || s === "cancelled") {
            wrap.classList.remove("hidden");
            if (cancelBtn) cancelBtn.style.display = "none";
            if ($("aiModelDlLabel")) $("aiModelDlLabel").textContent = st.error || (s === "cancelled" ? "Download annullato." : "Errore download.");
            if ($("aiModelDlPct")) $("aiModelDlPct").textContent = "—";
            return "stopped";
          }
          wrap.classList.add("hidden");
          if (cancelBtn) cancelBtn.style.display = "none";
          return "idle";
        };
        const _pollModelDl = async () => {
          _clearDlTimer();
          if (!$("aiModelDlProgress")) return;
          try {
            const st = await api(`/api/v1/ai/models/download/status?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true });
            const phase = _renderDlBanner(st);
            if (phase === "active") {
              window._apphubModelDlTimer = setTimeout(_pollModelDl, 1000);
            } else if (phase === "completed") {
              if ($("aiTmModel") && st.filename) $("aiTmModel").value = st.filename;
              if ($("aiTmEnabled") && st.filename) $("aiTmEnabled").checked = true;
              if (st.filename) toast(`Modello ${st.filename} pronto e selezionato.`);
              _loadModelCatalog();
              _refreshNativeGgufList();
            } else if (phase === "stopped") {
              _loadModelCatalog();
            }
          } catch (_) {}
        };
        const _loadModelCatalog = async () => {
          try {
            const cat = await api(`/api/v1/ai/models/catalog?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true });
            const dl = cat.download || {};
            const dlActive = ["downloading", "running", "queued"].includes(String(dl.status || "").toLowerCase());
            const dlPct = typeof dl.percent === "number" ? dl.percent : (dl.progress_pct || 0);
            const instSet = new Set((cat.installed || []).map((x) => x.name.toLowerCase()));
            const dirNote = cat.models_dir
              ? `<div class="muted" style="font-size:10px;margin-bottom:4px;word-break:break-all;">Cartella: ${esc(cat.models_dir)} · Si preserva aggiornando sopra l'APK (per sopravvivere alla disinstallazione usa una cartella SAF esterna).</div>`
              : "";
            const opusEntry = (cat.catalog || []).find((m) => m.id === "opus_mt_en_it" || m.type === "translator");
            const opusBtn = $("aiOpusDlBtn");
            const opusSt = $("aiOpusStatus");
            if (opusEntry && opusBtn && opusSt) {
              if (opusEntry.installed) {
                opusSt.innerHTML = `<span style="color:var(--ok);font-weight:600;">Pronto offline</span> · ~300 MB`;
                opusBtn.textContent = "Elimina";
                opusBtn.classList.remove("primary");
                opusBtn.classList.add("ghost");
                opusBtn.onclick = async () => {
                  if (!confirm("Eliminare il traduttore offline OPUS-MT EN→IT?")) return;
                  try {
                    await api("/api/v1/ai/models/delete", { method: "POST", body: JSON.stringify({ model_id: "opus_mt_en_it" }) });
                    toast("OPUS-MT eliminato");
                    _loadCatalog();
                  } catch (err) { toast(`Errore: ${err.message || err}`); }
                };
              } else {
                opusSt.textContent = "Solo traduzione fedele · ~300 MB";
                opusBtn.textContent = "Scarica";
                opusBtn.classList.add("primary");
                opusBtn.classList.remove("ghost");
              }
            }
            const ggufList = (cat.catalog || []).filter((m) => m.type !== "translator" && m.id !== "opus_mt_en_it");
            $("aiModelCatalogList").innerHTML = dirNote + ggufList.map((m) => {
              const installed = instSet.has(String(m.filename || "").toLowerCase());
              const isThisDl = dlActive && dl.model_id === m.id;
              let actionHtml = "";
              if (installed) {
                actionHtml = `<div style="display:flex;gap:4px;"><button type="button" class="btn sm ghost" data-use-gguf="${esc(m.filename)}">Usa</button><button type="button" class="btn sm danger" data-del-gguf="${esc(m.filename)}">Elimina</button></div>`;
              } else if (isThisDl) {
                actionHtml = `<button type="button" class="btn sm" disabled>In download… ${dlPct}%</button>`;
              } else {
                actionHtml = `<button type="button" class="btn sm primary" data-dl-gguf="${esc(m.id)}" ${dlActive ? "disabled" : ""}>Scarica</button>`;
              }
              return `<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;padding:6px 8px;border:1px solid var(--line);border-radius:8px;font-size:11.5px;">
                <div><strong>${esc(m.name)}</strong><div class="muted" style="font-size:10.5px;">~${m.size_gb} GB · ${esc(m.ram_hint)}</div></div>
                ${actionHtml}
              </div>`;
            }).join("");
            $("aiModelCatalogList").querySelectorAll("[data-dl-gguf]").forEach((b) => {
              b.onclick = async () => {
                b.disabled = true;
                try {
                  const r = await api("/api/v1/ai/models/download", { method: "POST", body: JSON.stringify({ model_id: b.dataset.dlGguf }), noCircuitBreak: true });
                  if (!r.ok) { toast(r.error || "Errore avvio download"); b.disabled = false; return; }
                  _renderDlBanner(r.state || { status: "downloading", filename: b.dataset.dlGguf, progress_pct: 0 });
                  _pollModelDl();
                  _loadModelCatalog();
                } catch (err) { toast(`Errore: ${err.message || err}`); b.disabled = false; }
              };
            });
            $("aiModelCatalogList").querySelectorAll("[data-use-gguf]").forEach((b) => {
              b.onclick = () => {
                if ($("aiTmModel")) $("aiTmModel").value = b.dataset.useGguf;
                if ($("aiTmEnabled")) $("aiTmEnabled").checked = true;
                toast(`Selezionato ${b.dataset.useGguf}`);
              };
            });
            $("aiModelCatalogList").querySelectorAll("[data-del-gguf]").forEach((b) => {
              b.onclick = async () => {
                if (!confirm(`Eliminare ${b.dataset.delGguf}?`)) return;
                try {
                  await api("/api/v1/ai/models/delete", { method: "POST", body: JSON.stringify({ filename: b.dataset.delGguf }), noCircuitBreak: true });
                  toast("Modello eliminato.");
                  _loadModelCatalog();
                } catch (err) { toast(`Errore: ${err.message || err}`); }
              };
            });
            const phase = _renderDlBanner(dl);
            if (phase === "active") {
              _clearDlTimer();
              window._apphubModelDlTimer = setTimeout(_pollModelDl, 1200);
            }
          } catch (_) {}
        };
        if ($("aiModelDlCancelBtn")) {
          $("aiModelDlCancelBtn").onclick = async () => {
            _clearDlTimer();
            await api("/api/v1/ai/models/download/cancel", { method: "POST", body: "{}", noCircuitBreak: true }).catch(() => {});
            _pollModelDl();
          };
        }
        _loadModelCatalog();
      }
      if ($("aiAutoCfgBtn")) {
        const _fillAiCardFromCfg = (cfgObj) => {
          if (!cfgObj || typeof cfgObj !== "object") return;
          const pc = cfgObj.pc_local || {};
          const tm = cfgObj.android_phone || {};
          const splitUrlPort = (rawUrl, rawPort) => {
            const s = String(rawUrl || "").trim().replace(/\/+$/, "");
            if (!s) return { host: "", port: String(rawPort || "").trim() };
            if (/^https:\/\//i.test(s)) return { host: s, port: "" };
            try {
              const u = new URL(/^https?:\/\//i.test(s) ? s : `http://${s}`);
              return { host: `${u.protocol}//${u.hostname}`, port: u.port || String(rawPort || "").trim() };
            } catch (_) {
              return { host: s, port: String(rawPort || "").trim() };
            }
          };
          if ($("aiPcEnabled")) $("aiPcEnabled").checked = Boolean(pc.enabled);
          if ($("aiPcProvider") && pc.provider) $("aiPcProvider").value = pc.provider;
          const pcSp = splitUrlPort(pc.base_url, pc.port);
          if ($("aiPcHost")) $("aiPcHost").value = pcSp.host;
          if ($("aiPcPort")) $("aiPcPort").value = pcSp.port;
          if ($("aiPcModel") && pc.model) $("aiPcModel").value = pc.model;
          if ($("aiTmEnabled")) $("aiTmEnabled").checked = Boolean(tm.enabled);
          if ($("aiTmProvider") && tm.provider) $("aiTmProvider").value = tm.provider;
          const tmSp = splitUrlPort(tm.base_url, tm.port);
          if ($("aiTmHost")) $("aiTmHost").value = tmSp.host;
          if ($("aiTmPort")) $("aiTmPort").value = tmSp.port;
          if ($("aiTmModel") && tm.model) $("aiTmModel").value = tm.model;
          if ($("gsAiEnv")) {
            $("gsAiEnv").textContent = `Ambiente: ${roleTxt} · Modalità: ${cfgObj.mode || aic.mode} · API key: ${cfgObj.has_api_key ? "presente" : "assente"}`;
          }
        };
        $("aiAutoCfgBtn").onclick = async () => {
          const btn = $("aiAutoCfgBtn");
          const msg = $("aiAutoCfgMsg");
          const orig = btn.textContent;
          btn.disabled = true;
          btn.textContent = "Rilevamento…";
          if (msg) msg.textContent = "Scansione in corso…";
          try {
            const res = await api("/api/v1/ai/auto-configure", { method: "POST", body: "{}", noCircuitBreak: true });
            const nextCfg = (res && res.config) || await api(`/api/v1/ai/config?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true }).catch(() => null);
            _fillAiCardFromCfg(nextCfg);
            if (msg) msg.textContent = (res && res.summary) || (res && res.ok ? "Configurato." : "Nessun motore trovato.");
            if (typeof _updateInstanceBadge === "function") _updateInstanceBadge();
          } catch (err) {
            if (msg) msg.textContent = `Errore: ${err.message || err}`;
          } finally {
            btn.disabled = false;
            btn.textContent = orig;
          }
        };
      }
      api(`/api/v1/news/feedback/stats?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true }).then((fb) => {
        const boxFb = $("gsNewsFbStatsBox");
        if (!boxFb || !fb || !fb.engines) return;
        const fmt = (k, lbl) => {
          const e = fb.engines[k] || { total: 0, positive_pct: null };
          return e.total > 0 ? `${lbl}: <strong>${e.positive_pct}%</strong> (${e.total})` : `${lbl}: —`;
        };
        boxFb.innerHTML = `<strong>Qualità sintesi (dai tuoi voti):</strong> ${fmt("algo", "Algoritmo")} · ${fmt("pc_local", "PC Locale")} · ${fmt("android_phone", "Telefono")}`;
      }).catch(() => {});
    } catch (_) {
      $("gsAiEnv").textContent = "Configurazione AI non raggiungibile.";
    }
    const _bindClearBtn = (btnId, scope, label) => {
      const btn = $(btnId);
      if (!btn) return;
      btn.onclick = async () => {
        if (!confirm(`Confermi: ${label}?`)) return;
        const out = $("gsNewsClearOut");
        if (out) out.textContent = "Eliminazione in corso…";
        try {
          const r = await api("/api/v1/news/clear", {
            method: "POST",
            body: JSON.stringify({ scope, preserve_saved: scope === "all" ? false : true }),
          });
          const msg = `Eliminati ${r.deleted || 0} articoli (rimanenti: ${r.remaining || 0}).`;
          if (out) out.textContent = msg;
          toast(msg);
          if (typeof loadNews === "function") loadNews(state.newsFilter, false, false);
        } catch (err) {
          if (out) out.textContent = `Errore: ${err.message || err}`;
          toast(`Errore eliminazione: ${err.message || err}`);
        }
      };
    };
    _bindClearBtn("gsNewsClearAlgoBtn", "algo_only", "Eliminare solo le notizie create via algoritmo");
    _bindClearBtn("gsNewsClearAllBtn", "all", "Eliminare TUTTE le notizie (test)");
    $("gsAiSaveBtn").onclick = async () => {
      const pcOn = !!($("aiPcEnabled") && $("aiPcEnabled").checked);
      const tmOn = !!($("aiTmEnabled") && $("aiTmEnabled").checked);
      const pcProv = $("aiPcProvider").value;
      const tmProv = $("aiTmProvider").value;
      const prov = pcOn ? pcProv : (tmOn ? tmProv : "none");
      const derivedMode = (!pcOn && !tmOn) ? "zero_ai" : (pcOn ? (pcProv === "openai_compat" ? "openai_compat" : "local_pc") : "android_phone");
      const pcFullUrl = buildHostPortUrl($("aiPcHost").value, $("aiPcPort").value, pcProv);
      const pcPortVal = ($("aiPcPort").value || "").trim();
      const pcModelVal = ($("aiPcModel").value || "").trim();
      const tmFullUrl = buildHostPortUrl($("aiTmHost").value, $("aiTmPort").value, tmProv);
      const tmPortVal = ($("aiTmPort").value || "").trim();
      const tmModelVal = ($("aiTmModel").value || "").trim();
      const wVal = $("gsAiWhisper").value;
      const prefTarget = ($("gsAiTarget") && $("gsAiTarget").value) || "auto";
      const autoUpg = Boolean($("gsAiAutoUpgrade") && $("gsAiAutoUpgrade").checked);
      const body = {
        mode: derivedMode,
        provider: prov,
        whisper_enabled: wVal === "true" ? true : (wVal === "false" ? false : "auto"),
        preferred_llm_target: prefTarget,
        auto_upgrade_algo: autoUpg,
        pc_local: {
          enabled: pcOn,
          provider: pcProv,
          base_url: pcFullUrl,
          port: pcPortVal,
          model: pcModelVal,
        },
        android_phone: {
          enabled: tmOn,
          provider: tmProv,
          base_url: tmFullUrl,
          port: tmPortVal,
          model: tmModelVal,
        },
      };
      if (pcOn || pcFullUrl) {
        body.base_url = pcFullUrl;
        body.port = pcPortVal;
        body.model = pcModelVal;
      } else if (tmOn) {
        body.base_url = tmFullUrl;
        body.port = tmPortVal;
        body.model = tmModelVal;
      }
      const k = ($("aiPcApiKey") && $("aiPcApiKey").value || "").trim();
      if (k) body.api_key = k;
      $("gsAiTestOut").textContent = "Salvataggio…";
      try {
        const res = await api("/api/v1/ai/config", { method: "PATCH", body: JSON.stringify(body) });
        const aic = res.ai || {};
        if ($("aiPcApiKey")) $("aiPcApiKey").value = "";
        updateDerivedBadge();
        localStorage.setItem("apphub_ai_macro", (pcOn && tmOn) ? "hybrid" : (derivedMode === "android_phone" ? "android_phone" : (derivedMode === "zero_ai" ? "zero_ai" : "external_pc")));
        if (state.health) {
          state.health.pc_local_enabled = pcOn;
          state.health.android_phone_enabled = tmOn;
          state.health.ai_mode = derivedMode;
          state.health.preferred_llm_target = prefTarget;
          state.health.auto_upgrade_algo = autoUpg;
        }
        _updateInstanceBadge();
        if (typeof _syncNewsLlmTargetUI === "function") _syncNewsLlmTargetUI();
        const roleTxt = (state.health && state.health.runtime_role === "android_termux") ? "Telefono (Termux)" : "PC";
      $("gsAiEnv").textContent = `Ambiente: ${roleTxt} · Modalità: ${aic.mode} · API key: ${aic.has_api_key ? "presente" : "assente"}`;
        $("gsAiTestOut").style.color = "var(--ok)";
        $("gsAiTestOut").textContent = "Salvato.";
      } catch (err) {
        $("gsAiTestOut").style.color = "var(--accent-text)";
        $("gsAiTestOut").textContent = "Errore salvataggio: " + (err.message || err);
      }
    };
    $("gsAiTestBtn").onclick = async () => {
      $("gsAiTestOut").style.color = "var(--text-muted)";
      $("gsAiTestOut").textContent = "Test in corso…";
      const pcOn = !!($("aiPcEnabled") && $("aiPcEnabled").checked);
      const tmOn = !!($("aiTmEnabled") && $("aiTmEnabled").checked);
      const testUrl = pcOn
        ? buildHostPortUrl($("aiPcHost").value, $("aiPcPort").value, $("aiPcProvider").value)
        : (tmOn ? buildHostPortUrl($("aiTmHost").value, $("aiTmPort").value, $("aiTmProvider").value) : "");
      try {
        const res = await api("/api/v1/ai/test", { method: "POST", body: JSON.stringify({ base_url: testUrl }) });
        $("gsAiTestOut").style.color = res.ok ? "var(--ok)" : "var(--accent-text)";
        const testedLine = res.tested_url ? ` · URL: ${res.tested_url}` : "";
        $("gsAiTestOut").textContent = `${res.ok ? "OK" : "Errore"} (${res.latency_ms ?? 0} ms) · ${res.message || res.model_detected || ""}${testedLine}`;
      } catch (err) {
        $("gsAiTestOut").style.color = "var(--accent-text)";
        $("gsAiTestOut").textContent = "Errore test: " + (err.message || err);
      }
    };
    if ($("gsMobAdvBtn")) $("gsMobAdvBtn").onclick = () => {};
    try {
      const vs = await api("/api/v1/vision/status");
      $("gsVisionBox").innerHTML = `Vision: <strong style="color:${vs.files_found ? "var(--ok)" : "var(--accent-text)"};">${vs.files_found ? "pronto offline" : "non configurato"}</strong> · ${esc(vs.model_label || "—")} · ctx ${vs.ctx_size || 4096}${vs.last_run_sec ? ` · ultimo ${vs.last_run_sec}s` : ""}`;
    } catch (_) {
      $("gsVisionBox").textContent = "Stato Vision non raggiungibile.";
    }
    try {
      const cs = await api("/api/v1/catalog/status");
      const st = cs.settings || {};
      const doms = cs.domains || {};
      const labels = { cucina_dispensa: "Cucina", film_serie: "Film & Serie", libri: "Libri", backlog_giochi: "Giochi" };
      $("gsCatalogBox").innerHTML = `
        <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
          <label style="display:inline-flex;gap:5px;align-items:center;font-size:12px;">
            <input id="gsCatEnabled" type="checkbox" ${st.enabled !== false ? "checked" : ""}/> Aggiornamento automatico
          </label>
          <label style="display:inline-flex;gap:5px;align-items:center;font-size:12px;">
            <input id="gsCatTrans" type="checkbox" ${st.auto_translate_synopses !== false ? "checked" : ""}/> Traduci trame EN→IT
          </label>
          <label style="display:inline-flex;gap:5px;align-items:center;font-size:12px;">Max nuovi:
            <input id="gsCatMax" type="number" min="1" max="30" value="${esc(st.max_new_per_domain ?? 8)}" style="width:56px;padding:3px 6px;"/>
          </label>
          <label style="display:inline-flex;gap:5px;align-items:center;font-size:12px;">Potatura (gg):
            <input id="gsCatPrune" type="number" min="7" max="365" value="${esc(st.stale_auto_prune_days ?? 30)}" style="width:62px;padding:3px 6px;"/>
          </label>
        </div>
        <div style="display:grid;gap:6px;margin-bottom:8px;">
          ${Object.keys(labels).map((d) => {
            const info = doms[d] || {};
            const lr = info.last_refresh ? `${info.last_refresh.ran_at.slice(0, 10)} (+${info.last_refresh.added_count || 0} / -${info.last_refresh.pruned_count || 0})` : "mai";
            return `<div class="cat-row">
              <div style="min-width:0;"><strong>${labels[d]}</strong><div class="muted" style="font-size:11px;">bloccati ${info.dismissed_count || 0} · ultimo: ${esc(lr)}</div></div>
              <span class="cat-row-ctrl">
                <select data-cat-freq="${d}">
                  <option value="daily" ${info.frequency === "daily" ? "selected" : ""}>Giornaliero</option>
                  <option value="weekly" ${info.frequency !== "daily" ? "selected" : ""}>Settimanale</option>
                </select>
                <button class="btn sm ghost icon-round-btn" data-cat-run="${d}" title="Aggiorna ${labels[d]}" aria-label="Aggiorna ${labels[d]}">↻</button>
              </span>
            </div>`;
          }).join("")}
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <button id="gsCatSaveBtn" class="btn sm primary">Salva cataloghi</button>
          <span id="gsCatMsg" class="muted" style="font-size:11.5px;"></span>
        </div>`;
      $("gsCatSaveBtn").onclick = async () => {
        const domains = {};
        $("gsCatalogBox").querySelectorAll("[data-cat-freq]").forEach((sel) => {
          domains[sel.dataset.catFreq] = { frequency: sel.value };
        });
        try {
          await api("/api/v1/catalog/settings", {
            method: "PATCH",
            body: JSON.stringify({
              enabled: $("gsCatEnabled").checked,
              auto_translate_synopses: $("gsCatTrans").checked,
              max_new_per_domain: Number($("gsCatMax").value || 8),
              stale_auto_prune_days: Number($("gsCatPrune").value || 30),
              domains,
            }),
          });
          $("gsCatMsg").style.color = "var(--ok)";
          $("gsCatMsg").textContent = "Salvato.";
        } catch (err) {
          $("gsCatMsg").style.color = "var(--accent-text)";
          $("gsCatMsg").textContent = "Errore: " + (err.message || err);
        }
      };
      $("gsCatalogBox").querySelectorAll("[data-cat-run]").forEach((btn) => {
        btn.onclick = async () => {
          const dom = btn.dataset.catRun;
          $("gsCatMsg").style.color = "var(--text-muted)";
          $("gsCatMsg").textContent = `Aggiorno ${labels[dom]}…`;
          try {
            const res = await api(`/api/p/${dom}/catalog/refresh`, { method: "POST", body: "{}" });
            $("gsCatMsg").style.color = "var(--ok)";
            $("gsCatMsg").textContent = `${labels[dom]}: +${res.added || 0} nuovi · -${res.pruned || 0} puliti`;
          } catch (err) {
            $("gsCatMsg").style.color = "var(--accent-text)";
            $("gsCatMsg").textContent = `${labels[dom]}: errore (${err.message || err})`;
          }
        };
      });
    } catch (_) {
      $("gsCatalogBox").textContent = "Stato cataloghi non raggiungibile.";
    }
  }

  if ($("openGlobalSettingsBtn")) {
    $("openGlobalSettingsBtn").addEventListener("click", () => { location.hash = "#/impostazioni"; });
  }

  // Direct shortcut modals: What's New, Esplora Funzioni, Fonti, Cerchia, Blueprint
  async function maybeShowChangelog(force = false) {
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 2000);
      let data;
      try {
        const res = await fetch("/changelog.json", { signal: ctrl.signal });
        if (!res.ok) return;
        data = await res.json();
      } finally { clearTimeout(t); }
      const ver = String((data && data.version) || "");
      const rel = data && data.releases && data.releases[0];
      if (!ver || !rel) return;
      if (!force && localStorage.getItem("mai_last_seen_changelog") === ver) return;
      const itemsHtml = (rel.highlights || []).map((h, i) => `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;padding:8px 0;border-bottom:1px solid var(--line);">
          <div style="font-size:12.5px;">
            <strong>${esc(h.label)}</strong>
            <div class="muted" style="font-size:11.5px;">${esc(h.detail)}</div>
          </div>
          ${h.route ? `<button type="button" class="btn sm ghost" data-wn-go="${esc(h.route)}">Apri →</button>` : ""}
        </div>`).join("");
      openModal(`
        <h3 style="margin:0 0 4px 0;">${esc(rel.title || "Novità")}</h3>
        <div class="muted" style="font-size:11.5px;margin-bottom:8px;">Versione ${esc(ver)} · ${esc(data.updated_at || "")}</div>
        <p style="font-size:12.5px;margin:0 0 8px 0;">${esc(rel.summary || "")}</p>
        <div>${itemsHtml}</div>
        <button type="button" id="wnGotItBtn" class="btn primary block" style="margin-top:12px;">Capito</button>
      `);
      const markSeen = () => { try { localStorage.setItem("mai_last_seen_changelog", ver); } catch (_) {} };
      if ($("wnGotItBtn")) $("wnGotItBtn").onclick = () => { markSeen(); closeModal(); };
      $("modalSheet").querySelectorAll("[data-wn-go]").forEach((b) => {
        b.onclick = () => { markSeen(); closeModal(); location.hash = b.dataset.wnGo; };
      });
    } catch (_) {}
  }

  async function openFeaturesExplorer() {
    openModal(`<div class="muted">Caricamento funzioni…</div>`);
    try {
      const r = await api("/api/v1/system/features");
      const list = r.features || [];
      openModal(`
        <h3 style="margin:0 0 6px 0;">Esplora tutte le funzioni</h3>
        <div style="max-height:60vh;overflow:auto;">
          ${list.map((f) => `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 0;border-bottom:1px solid var(--line);">
              <div style="min-width:0;">
                <div style="font-size:13px;font-weight:700;">${esc(f.label)}</div>
                <div class="muted" style="font-size:11px;">${esc(f.status)} · ${esc(f.where)} · ${esc(f.detail || "")}</div>
              </div>
              <button type="button" class="btn sm ghost" data-fx-go="${esc(f.route)}" style="flex-shrink:0;">Apri e testa →</button>
            </div>`).join("")}
        </div>
        <div class="row" style="margin-top:10px;gap:6px;">
          <button type="button" id="fxReviewNewBtn" class="btn sm">Rivedi novità</button>
          <button type="button" id="mCancel" class="btn sm ghost">Chiudi</button>
        </div>
      `);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
      if ($("fxReviewNewBtn")) $("fxReviewNewBtn").onclick = () => maybeShowChangelog(true);
      $("modalSheet").querySelectorAll("[data-fx-go]").forEach((b) => {
        b.onclick = () => { closeModal(); location.hash = b.dataset.fxGo; };
      });
    } catch (err) {
      openModal(`<h3>Esplora funzioni</h3><div class="muted">${esc(err.message)}</div><button id="mCancel" class="btn ghost block" style="margin-top:8px;">Chiudi</button>`);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
    }
  }

  async function openNewsSourcesModal() {
    openModal(`<div class="muted">Caricamento catalogo fonti…</div>`);
    try {
      const [cp, nsCfg, catRes] = await Promise.all([
        api("/api/v1/compute-policy").catch(() => ({})),
        api(`/api/v1/news/settings?_t=${Date.now()}`, { cache: "no-store" }).catch(() => ({ full_per_source: 10, brief_per_source: 15 })),
        api(`/api/v1/news/sources-catalog?_t=${Date.now()}`, { cache: "no-store" }).catch(() => ({ categories: [] })),
      ]);
      const budget = (cp.news_budget || {}).max_llm_summaries_per_day ?? 8;
      const fullPer = nsCfg.full_per_source ?? 10;
      const briefPer = nsCfg.brief_per_source ?? 15;
      const cats = catRes.categories || [];
      const catsHtml = cats.map((c) => {
        const inst = c.items.filter((x) => x.installed).length;
        return `
        <details data-ns-cat="${esc(c.pack_id)}" style="border-top:1px solid var(--line);padding:6px 0;" ${c.pack_id === "custom" ? "open" : ""}>
          <summary style="cursor:pointer;font-weight:700;font-size:13px;display:flex;justify-content:space-between;align-items:center;">
            <span>${esc(c.name)}</span>
            <span class="muted" data-ns-cat-count style="font-size:11px;font-variant-numeric:tabular-nums;">${inst}/${c.items.length}</span>
          </summary>
          <div style="display:grid;gap:6px;margin-top:6px;">
            ${c.items.map((it) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;">
                <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;"><strong>${esc(it.name)}</strong><br><span class="muted" style="font-size:10.5px;">${esc(it.url)}</span></span>
                <button type="button" class="btn sm ${it.installed ? "ghost" : "primary"}" data-ns-toggle-url="${esc(it.url)}" data-ns-toggle-name="${esc(it.name)}" data-ns-installed="${it.installed ? "1" : "0"}">${it.installed ? "− Rimuovi" : "+ Aggiungi"}</button>
              </div>`).join("")}
          </div>
        </details>`;
      }).join("");
      openModal(`
        <h3 style="margin:0 0 6px 0;">Fonti Notizie per Categoria</h3>
        <div class="muted" style="font-size:12px;margin-bottom:8px;">Budget sintesi LLM/giorno: <strong>${esc(budget)}</strong> (0 = solo estrattivo)</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg-elevated);font-size:11.5px;">
          <label style="display:flex;gap:4px;align-items:center;">Complete/fonte <input id="nsFullPer" type="number" min="0" max="30" value="${esc(fullPer)}" style="width:52px;" /></label>
          <label style="display:flex;gap:4px;align-items:center;">Solo sintesi/fonte <input id="nsBriefPer" type="number" min="0" max="50" value="${esc(briefPer)}" style="width:52px;" /></label>
          <button type="button" id="nsSaveLimitsBtn" class="btn sm">Salva limiti</button>
        </div>
        <div style="display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap;">
          <input id="nsFeedUrl" type="url" placeholder="URL RSS/Atom manuale (https://...)" style="flex:1;min-width:160px;" data-no-voice="true" />
          <button type="button" id="nsAddFeedBtn" class="btn sm primary">Aggiungi</button>
        </div>
        <div id="nsMsg" class="muted" style="font-size:12px;margin-bottom:6px;"></div>
        <div style="max-height:52vh;overflow-y:auto;padding-right:2px;">${catsHtml || `<div class="muted">Nessun pacchetto trovato.</div>`}</div>
        <button type="button" id="mCancel" class="btn ghost block" style="margin-top:10px;">Chiudi</button>
      `);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
      if ($("nsAddFeedBtn")) $("nsAddFeedBtn").onclick = async () => {
        const u = ($("nsFeedUrl").value || "").trim();
        if (!u) return;
        try {
          const r = await api("/api/v1/news/sources-toggle", { method: "POST", body: JSON.stringify({ url: u, name: u, action: "add" }) });
          $("nsMsg").textContent = r.ok ? "Feed aggiunto!" : `Errore: ${r.error}`;
          if (r.ok) setTimeout(() => openNewsSourcesModal(), 250);
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
      document.querySelectorAll("[data-ns-toggle-url]").forEach((btn) => {
        btn.onclick = async () => {
          btn.disabled = true;
          try {
            const r = await api("/api/v1/news/sources-toggle", {
              method: "POST",
              body: JSON.stringify({ url: btn.dataset.nsToggleUrl, name: btn.dataset.nsToggleName, action: "toggle" }),
            });
            if (r.ok) {
              btn.dataset.nsInstalled = r.installed ? "1" : "0";
              btn.textContent = r.installed ? "− Rimuovi" : "+ Aggiungi";
              btn.classList.toggle("primary", !r.installed);
              btn.classList.toggle("ghost", !!r.installed);
              // Aggiorna subito il contatore X/Y della categoria nel DOM
              const det = btn.closest("details[data-ns-cat]");
              if (det) {
                const btns = det.querySelectorAll("[data-ns-toggle-url]");
                const activeCnt = Array.from(btns).filter((b) => b.dataset.nsInstalled === "1").length;
                const cntEl = det.querySelector("[data-ns-cat-count]");
                if (cntEl) cntEl.textContent = `${activeCnt}/${btns.length}`;
              }
              $("nsMsg").textContent = r.installed ? `Aggiunto: ${btn.dataset.nsToggleName}` : `Rimosso: ${btn.dataset.nsToggleName}`;
            } else {
              $("nsMsg").textContent = `Errore: ${r.error}`;
            }
          } catch (err) {
            $("nsMsg").textContent = `Errore: ${err.message}`;
          } finally {
            btn.disabled = false;
          }
        };
      });
    } catch (err) {
      openModal(`<h3>Fonti</h3><div class="muted">${esc(err.message)}</div><button id="mCancel" class="btn ghost block">Chiudi</button>`);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
    }
  }

  async function openSocialCircleModal() {
    openModal(`<div class="muted">Caricamento cerchia…</div>`);
    try {
      const r = await api("/api/v1/social/follows");
      const list = r.follows || [];
      openModal(`
        <h3 style="margin:0 0 6px 0;">Cerchia &amp; Condividi</h3>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
          <a class="btn sm" href="/api/v1/social/export-profile?format=opml" download="apphub_feeds.opml" style="text-decoration:none;">Scarica .opml</a>
          <a class="btn sm" href="/api/v1/social/export-profile?format=json" download="apphub_profile.json" style="text-decoration:none;">Scarica JSON</a>
        </div>
        <div class="muted" style="font-size:12px;margin-bottom:6px;">Curatori seguiti: <strong>${list.length}</strong></div>
        <div style="display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap;">
          <input id="scUrlInp" type="url" placeholder="URL HTTPS OPML/JSON pubblico" style="flex:1;min-width:160px;" data-no-voice="true" />
          <button type="button" id="scFollowBtn" class="btn sm primary">Segui</button>
        </div>
        <div id="scMsg" class="muted" style="font-size:12px;margin-bottom:8px;"></div>
        <button type="button" id="mCancel" class="btn ghost block">Chiudi</button>
      `);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
      if ($("scFollowBtn")) $("scFollowBtn").onclick = async () => {
        const u = ($("scUrlInp").value || "").trim();
        if (!u) return;
        try {
          const res = await api("/api/v1/social/follows", { method: "POST", body: JSON.stringify({ source_url: u }) });
          $("scMsg").textContent = res.ok ? `Seguito: ${res.display_name}` : `Errore: ${res.error}`;
        } catch (err) { $("scMsg").textContent = `Errore: ${err.message}`; }
      };
    } catch (err) {
      openModal(`<h3>Cerchia</h3><div class="muted">${esc(err.message)}</div><button id="mCancel" class="btn ghost block">Chiudi</button>`);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
    }
  }

  async function openBlueprintModal() {
    openModal(`<div class="muted">Generazione anteprima Blueprint…</div>`);
    try {
      const r = await api("/api/v1/blueprints/export");
      const jsonStr = JSON.stringify(r.blueprint || {}, null, 2);
      openModal(`
        <h3 style="margin:0 0 6px 0;">Esporta setup (Blueprint anonimizzato)</h3>
        <div class="muted" style="font-size:11.5px;margin-bottom:6px;">Solo aspetto, stati plugin, ID pacchetti, regole e feed HTTPS pubblici.</div>
        <textarea readonly style="width:100%;height:200px;font-family:var(--font-mono);font-size:11px;">${esc(jsonStr)}</textarea>
        <div class="row" style="margin-top:8px;gap:6px;">
          <button type="button" id="bpCopyBtn" class="btn sm primary">Copia JSON</button>
          <button type="button" id="mCancel" class="btn sm ghost">Chiudi</button>
        </div>
      `);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
      if ($("bpCopyBtn")) $("bpCopyBtn").onclick = () => {
        navigator.clipboard && navigator.clipboard.writeText(jsonStr).then(() => toast("Blueprint copiato"));
      };
    } catch (err) {
      openModal(`<h3>Blueprint</h3><div class="muted">${esc(err.message)}</div><button id="mCancel" class="btn ghost block">Chiudi</button>`);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
    }
  }

  if ($("openFeaturesBtn")) $("openFeaturesBtn").addEventListener("click", () => { openFeaturesExplorer(); });
  if ($("newsSourcesBtn")) $("newsSourcesBtn").addEventListener("click", () => { openNewsSourcesModal(); });
  if ($("newsCircleBtn")) $("newsCircleBtn").addEventListener("click", () => { openSocialCircleModal(); });

  function _normalizeUserServerUrl(raw, provider) {
    let s = String(raw || "").trim().replace(/\/+$/, "");
    if (!s) return "";
    if (!/^https?:\/\//i.test(s)) s = "http://" + s;
    try {
      const u = new URL(s);
      if (!u.port && u.hostname) {
        u.port = provider === "ollama" ? "11434" : "8082";
      }
      return u.toString().replace(/\/+$/, "");
    } catch (_) {
      return s;
    }
  }

  function openAiWizardModal(kind) {
    if (kind === "zero_ai") {
      try {
        localStorage.setItem("apphub_ai_macro", "zero_ai");
        localStorage.setItem("apphub_compute_mode", "algo_only");
      } catch (_) {}
      if (window.MorningAppearance) window.MorningAppearance.set({ compute_mode: "algo_only" });
      _updateInstanceBadge();
      toast("Modalità Deterministica (Zero-IA) attivata.");
      return;
    }
    const isTermux = kind === "android_phone";
    let selProv = "llama_cpp";
    const renderWiz = () => {
      const title = isTermux ? "Wizard: Telefono Android (Termux)" : "Wizard: Server Esterno / PC locale";
      const cmds = isTermux
        ? `# 1. Installa Termux da F-Droid o GitHub (NO Play Store)\npkg update && pkg upgrade -y\npkg install -y python git\n\n# 2. Scarica un modello compatto Q4 (~2-3 GB) in ~/models/\n# 3. Avvia il proxy on-demand e AppHub\npython scripts/termux_llama_ondemand.py\nsh scripts/termux_start_hub.sh`
        : selProv === "ollama"
          ? `# 1. Installa Ollama da https://ollama.com\n# 2. Scarica un modello leggero\nollama pull qwen2.5:7b\n\n# 3. Consenti accesso da LAN/telefono (PowerShell)\n$env:OLLAMA_HOST="0.0.0.0:11434"\n$env:OLLAMA_ORIGINS="*"\nollama serve`
          : `# 1. Scarica llama.cpp release da GitHub (Windows/Vulkan o CPU)\n# 2. Avvia il server con il tuo modello .gguf\nllama-server.exe -m C:\\percorso\\modello.gguf --host 0.0.0.0 --port 8082 -c 4096`;
      const hint = isTermux
        ? "Inserisci solo l'IP (es. 127.0.0.1 o 127.0.0.1:8082). Ricorda di disattivare l'ottimizzazione batteria (Doze Mode) per Termux."
        : "Puoi scrivere anche solo 127.0.0.1 o <IP-LAN> (aggiungiamo http:// e la porta di default in automatico).";
      openModal(`
        <h3 style="margin:0 0 6px 0;">${esc(title)}</h3>
        ${!isTermux ? `
          <div style="display:flex;gap:6px;margin-bottom:8px;">
            <button type="button" class="btn sm ${selProv === "llama_cpp" ? "primary" : ""}" id="wizProvLlama">llama.cpp (:8082)</button>
            <button type="button" class="btn sm ${selProv === "ollama" ? "primary" : ""}" id="wizProvOllama">Ollama (:11434)</button>
          </div>` : ""}
        <div class="muted" style="font-size:12px;margin-bottom:6px;">${esc(hint)}</div>
        <pre style="background:var(--bg-elevated);border:1px solid var(--line);padding:8px;font-size:11px;overflow-x:auto;white-space:pre-wrap;margin:0;">${esc(cmds)}</pre>
        <input id="aiWizUrl" type="text" placeholder="${isTermux ? "127.0.0.1:8082" : (selProv === "ollama" ? "127.0.0.1:11434" : "127.0.0.1:8082")}" style="width:100%;margin-top:8px;" data-no-voice="true" />
        <div id="aiWizMsg" class="muted" style="font-size:12px;margin:8px 0;"></div>
        <div class="row" style="gap:8px;">
          <button type="button" id="aiWizDoneBtn" class="btn sm primary">Ok, ho fatto</button>
          <button type="button" id="mCancel" class="btn sm ghost">Annulla</button>
        </div>
      `);
      if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
      if ($("wizProvLlama")) $("wizProvLlama").onclick = () => { selProv = "llama_cpp"; renderWiz(); };
      if ($("wizProvOllama")) $("wizProvOllama").onclick = () => { selProv = "ollama"; renderWiz(); };
      if ($("aiWizDoneBtn")) $("aiWizDoneBtn").onclick = async () => {
        const btn = $("aiWizDoneBtn");
        btn.disabled = true;
        const normUrl = _normalizeUserServerUrl(($("aiWizUrl").value || "").trim(), selProv);
        $("aiWizMsg").textContent = `Scansione ${normUrl || "porte locali 8080/8082/11434/1234"}…`;
        try {
          const res = await api("/api/v1/ai/probe", {
            method: "POST",
            body: JSON.stringify({ url: normUrl, provider: selProv }),
          });
          if (res.found) {
            localStorage.setItem("apphub_ai_macro", isTermux ? "android_phone" : "external_pc");
            localStorage.setItem("apphub_ai_url", res.found.base_url || normUrl);
            localStorage.setItem("apphub_ai_model", res.found.model || "");
            _updateInstanceBadge();
            $("aiWizMsg").style.color = "var(--ok, #22C55E)";
            $("aiWizMsg").textContent = `Trovato: ${res.found.provider} su ${res.found.base_url}${res.found.model ? ` · modello: ${res.found.model}` : ""}`;
          } else {
            $("aiWizMsg").style.color = "var(--accent-text)";
            $("aiWizMsg").textContent = "Nessun server rilevato. Verifica che il servizio sia avviato e riprova.";
          }
        } catch (err) {
          $("aiWizMsg").style.color = "var(--accent-text)";
          $("aiWizMsg").textContent = `Errore probe: ${err.message}`;
        } finally {
          btn.disabled = false;
        }
      };
    };
    renderWiz();
  }

  async function handleRouteFromHash() {
    const h = location.hash || "";
    if (h === "#/tutti") {
      await openTuttiPluginsView();
      return true;
    }
    if (h === "#/funzioni") {
      await openFeaturesExplorer();
      return true;
    }
    if (h === "#/notizie/fonti") {
      switchTab("news", true);
      await openNewsSourcesModal();
      return true;
    }
    if (h === "#/notizie/cerchia") {
      switchTab("news", true);
      await openSocialCircleModal();
      return true;
    }
    if (h === "#/impostazioni/blueprint") {
      await openBlueprintModal();
      return true;
    }
    if (h === "#/impostazioni") {
      await openGlobalSettings();
      return true;
    }
    const appMatch = h.match(/^#\/app\/([^/]+)(?:\/([^/?]+))?/);
    if (appMatch) {
      const pid = decodeURIComponent(appMatch[1]);
      const tab = appMatch[2] ? decodeURIComponent(appMatch[2]) : "";
      await openSubApp(pid, tab, true);
      return true;
    }
    const newsMatch = h.match(/^#\/notizia\/(.+)$/);
    if (newsMatch) {
      if (state.activeSubApp) closeSubApp();
      await openNewsDetail(decodeURIComponent(newsMatch[1]));
      return true;
    }
    const tabMatch = h.match(/^#\/(oggi|news|menu|hub)$/);
    if (tabMatch) {
      switchTab(tabMatch[1], true);
      return true;
    }
    if (state.activeSubApp) {
      switchTab(localStorage.getItem("mai_active_tab") || "hub", true);
      return true;
    }
    return false;
  }

  window.addEventListener("hashchange", () => {
    handleRouteFromHash();
  });

  // ------------------------------------------------------------------
  // Sub-App fullscreen loader & HUB Moduli
  // ------------------------------------------------------------------
  async function ensurePluginsLoaded(force = false) {
    if (!force && state.pluginsCache.length) return state.pluginsCache;
    const res = await api("/api/v1/plugins");
    state.pluginsCache = res.plugins || [];
    return state.pluginsCache;
  }

  async function openSubApp(pluginId, tab = "", fromHash = false) {
    const targetHash = tab ? `#/app/${encodeURIComponent(pluginId)}/${encodeURIComponent(tab)}` : `#/app/${encodeURIComponent(pluginId)}`;
    if (!fromHash && location.hash !== targetHash) {
      const activeTile = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".home-grid-tile, .hub-card, .focus-card") : null;
      if (activeTile) {
        activeTile.classList.add("is-launching");
        await new Promise((r) => setTimeout(r, 130));
        activeTile.classList.remove("is-launching");
      }
      location.hash = targetHash;
      return;
    }

    if (window.MorningAppearance && window.MorningAppearance.applyPluginTheme) {
      window.MorningAppearance.applyPluginTheme($("subAppShell"), pluginId);
    }
    // Se la stessa sub-app è già aperta e gestisce il cambio tab inline, evita il remount completo
    if (state.activeSubApp && state.activeSubApp.id === pluginId) {
      state.activeSubApp.tab = tab;
      if (typeof state.activeSubApp.onTabChange === "function" && tab) {
        await state.activeSubApp.onTabChange(tab);
        return;
      }
    }

    let plugins = [];
    try {
      plugins = await ensurePluginsLoaded(false);
      if (!plugins.find((x) => x.id === pluginId)) {
        plugins = await ensurePluginsLoaded(true);
      }
    } catch (_) {}

    const p = plugins.find((x) => x.id === pluginId);
    if (!p || !p.view_url) {
      toast(`Modulo '${pluginId}' non trovato o non attivo`);
      location.hash = "#/hub";
      return;
    }

    closeSubApp();
    $("appShell").classList.add("hidden");
    $("subAppShell").classList.remove("hidden");
    $("subAppIcon").innerHTML = pluginSvgIcon(p.id);
    $("subAppTitle").textContent = p.name;
    $("subAppHeaderAction").innerHTML = "";
    const content = $("subAppContent");
    content.innerHTML = `<div class="panel"><div class="muted">Apertura ${esc(p.name)}…</div></div>`;
    window.scrollTo(0, 0);

    const subCtx = {
      id: p.id,
      tab,
      cleanup: null,
      onTabChange: null,
      hostedNodes: [],
    };
    state.activeSubApp = subCtx;

    const host = {
      api,
      toast,
      esc,
      renderSafeMd,
      tasks: MaiTasks,
      startTask: (opts) => MaiTasks.start(opts),
      initialTab: tab,
      setNav(tabs, activeId, onSelect) {
        const nav = $("subAppNav");
        if (!tabs || !tabs.length) {
          nav.classList.add("hidden");
          nav.innerHTML = "";
          return;
        }
        nav.classList.remove("hidden");
        nav.innerHTML = tabs.map((t) =>
          `<button class="nav-btn ${t.id === activeId ? "active" : ""}" data-subtab="${esc(t.id)}">${esc(t.label)}</button>`
        ).join("");
        nav.querySelectorAll("[data-subtab]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const nextId = btn.dataset.subtab;
            nav.querySelectorAll("[data-subtab]").forEach((b) => b.classList.toggle("active", b.dataset.subtab === nextId));
            onSelect(nextId);
          });
        });
      },
      setHeaderAction(html, onClick) {
        const slot = $("subAppHeaderAction");
        slot.innerHTML = html || "";
        if (onClick && slot.firstElementChild) {
          slot.firstElementChild.addEventListener("click", onClick);
        }
      },
      syncTabUrl(tabId) {
        subCtx.tab = tabId;
        const nextHash = `#/app/${encodeURIComponent(p.id)}/${encodeURIComponent(tabId)}`;
        if (location.hash === nextHash) return;
        // Mai impilare sotto-tab nella cronologia: il tasto <- esce sempre al livello superiore (#/hub)
        history.replaceState({}, "", nextHash);
      },
      registerTabHandler(fn) {
        subCtx.onTabChange = fn;
      },
      exitToHub() {
        location.hash = "#/hub";
      },
      openSubView(v) {
        closeSubApp();
        history.replaceState({}, "", "/");
        switchTab(v, true);
      },
      mountLegacyView(viewId, filterGroup = null) {
        try {
          restoreHostedLegacyViews();
          content.innerHTML = "";
          const node = $(`view-${viewId}`);
          if (!node) {
            content.innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">Vista 'view-${esc(viewId)}' non trovata nel DOM.</div></div>`;
            return;
          }
          content.appendChild(node);
          node.classList.add("active");
          subCtx.hostedNodes.push(node);
          if (viewId === "more" && filterGroup) {
            node.querySelectorAll("[data-more-group]").forEach((el) => {
              el.classList.toggle("hidden", el.dataset.moreGroup !== filterGroup);
            });
            refreshMoreTab();
          } else if (viewId === "projects") {
            loadActiveProjects();
          } else if (viewId === "deck") {
            renderCurrentCard();
          }
          window.scrollTo(0, 0);
        } catch (err) {
          content.innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">Errore montaggio vista '${esc(viewId)}': ${esc(err && err.message ? err.message : err)}</div></div>`;
        }
      },
    };

    try {
      let mod = _pluginModules.get(p.view_url);
      if (!mod) {
        mod = await import(p.view_url);
        if (mod) _pluginModules.set(p.view_url, mod);
      }
      if (mod && typeof mod.mount === "function") {
        const cleanup = await mod.mount(content, host);
        if (typeof cleanup === "function") subCtx.cleanup = cleanup;
      }
    } catch (err) {
      content.innerHTML = `<div class="panel"><div class="muted" style="color:var(--danger);">Errore caricamento modulo '${esc(p.id)}': ${esc(err.message)}</div></div>`;
    }
  }

  const _HUB_STUDIO_IDS = new Set(["cucina_dispensa", "palestra", "spese_budget", "umore_mente", "calendario_agenda", "orto", "film_serie", "libri", "backlog_giochi", "armadio", "meteo_outfit"]);
  const _HUB_CAT_MAP = {
    cucina_dispensa: "Quotidianità",
    meteo_outfit: "Quotidianità",
    armadio: "Quotidianità",
    spese_budget: "Quotidianità",
    manutenzione_casa_auto: "Quotidianità",
    orto: "Quotidianità",
    palestra: "Mente & Studio",
    umore_mente: "Mente & Studio",
    calendario_agenda: "Mente & Studio",
    benchmark_ai: "Mente & Studio",
    data_lab: "Mente & Studio",
    film_serie: "Svago & Progetti",
    libri: "Svago & Progetti",
    backlog_giochi: "Svago & Progetti",
    github_portfolio: "Svago & Progetti",
  };
  function _mountHubMascot() {
    const hubCat = $("hubMascotSlot");
    if (!hubCat || !window.FocusMascot) return;
    if (!hubCat.querySelector(".fm-stage")) {
      hubCat.innerHTML = window.FocusMascot.render("idle", { size: 112 });
    }
    window.FocusMascot.bindInteractive(hubCat, {
      size: 112,
      onLongPress: () => {
        if (!window.AppHubSheet) return;
        window.AppHubSheet.open({
          title: "Hub · Azioni rapide",
          subtitle: "Strumenti e gestione moduli",
          contentHtml: `
            <div style="display:grid;gap:8px;">
              <button type="button" class="btn sm primary" id="hqFeaturesBtn">Esplora funzioni</button>
              <button type="button" class="btn sm" id="hqPanoramicaBtn">◫ Panoramica 90 giorni</button>
              <button type="button" class="btn sm" id="hqManageBtn">⚙ Gestisci moduli</button>
            </div>`,
          onMount: () => {
            const f = $("hqFeaturesBtn"); if (f) f.onclick = () => { window.AppHubSheet.close(); const b = $("openFeaturesBtn"); if (b) b.click(); };
            const p = $("hqPanoramicaBtn"); if (p) p.onclick = () => { window.AppHubSheet.close(); const b = $("openPanoramicaBtn"); if (b) b.click(); };
            const m = $("hqManageBtn"); if (m) m.onclick = () => { window.AppHubSheet.close(); const b = $("managePluginsBtn"); if (b) b.click(); };
          },
        });
      },
    });
  }

  function _renderHubCards(grid, activePlugins, summaries) {
    if (!activePlugins || !activePlugins.length) {
      grid.innerHTML = `<div class="muted">Nessun modulo attivo. Usa "Gestisci moduli" per attivarne uno.</div>`;
      return;
    }
    const heroPref = ["cucina_dispensa", "palestra"];
    const heroList = [];
    heroPref.forEach((id) => {
      const f = activePlugins.find((p) => p.id === id);
      if (f) heroList.push(f);
    });
    activePlugins.forEach((p) => {
      if (heroList.length < 2 && !heroList.some((h) => h.id === p.id)) heroList.push(p);
    });
    const heroIds = new Set(heroList.map((h) => h.id));
    const rest = activePlugins.filter((p) => !heroIds.has(p.id));
    const renderStudioPill = (id) => (_HUB_STUDIO_IDS.has(id) ? `<span class="hub-studio-pill">Studio</span>` : "");

    const heroHtml = "";
    const catOrder = ["Quotidianità", "Mente & Studio", "Svago & Progetti"];
    const groups = { "Quotidianità": [], "Mente & Studio": [], "Svago & Progetti": [] };
    activePlugins.forEach((p) => {
      const cat = _HUB_CAT_MAP[p.id] || "Svago & Progetti";
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(p);
    });
    const restHtml = catOrder.filter((c) => groups[c] && groups[c].length).map((cat) => `
      <div class="hub-cat-label">${cat}</div>
      <div class="hub-bento-3">${groups[cat].map((p) => `
        <div class="hub-bento-card" data-open-plugin="${esc(p.id)}">
          ${renderStudioPill(p.id)}
          <span class="plugin-icon-svg">${pluginSvgIcon(p.id)}</span>
          <strong style="font-size:11.5px;line-height:1.2;display:block;">${esc(p.name)}</strong>
        </div>`).join("")}</div>`).join("");

    grid.innerHTML = heroHtml + restHtml;
    _mountHubMascot();
    grid.querySelectorAll("[data-open-plugin]").forEach((cardEl) => {
      cardEl.addEventListener("click", () => {
        const pid = cardEl.dataset.openPlugin;
        localStorage.setItem("mai_active_tab", "hub");
        openSubApp(pid, "", false);
      });
    });
  }

  async function loadHub() {
    // Hub · I tuoi spazi: ambiente di gestione pulito senza gatto Focus
    const hubSlot = $("hubMascotSlot");
    if (hubSlot) hubSlot.innerHTML = "";
    const grid = $("hubGrid");
    if (!grid) return;

    // 1. Render immediato da cache in memoria o localStorage (latenza ~0ms)
    if (!_hubCache.plugins) {
      try {
        const saved = JSON.parse(localStorage.getItem("mai_cached_hub_summaries") || "null");
        if (saved && Array.isArray(saved.plugins)) {
          _hubCache = { ts: 0, plugins: saved.plugins, summaries: saved.summaries || {} };
        }
      } catch (_) {}
    }
    if (_hubCache.plugins) {
      const cachedActive = _hubCache.plugins.filter((p) => p.season_status === "active" && p.enabled);
      _renderHubCards(grid, cachedActive, _hubCache.summaries || {});
      state.pluginsCache = _hubCache.plugins;
      if (Date.now() - _hubCache.ts < HUB_TTL_MS || Date.now() < _serverDownUntil || navigator.onLine === false) {
        return;
      }
    }

    try {
      const res = await api("/api/v1/hub/summaries");
      const allPlugins = res.plugins || [];
      const summaries = res.summaries || {};
      _hubCache = { ts: Date.now(), plugins: allPlugins, summaries };
      state.pluginsCache = allPlugins;
      try { localStorage.setItem("mai_cached_hub_summaries", JSON.stringify({ plugins: allPlugins, summaries })); } catch (_) {}
      const activePlugins = allPlugins.filter((p) => p.season_status === "active" && p.enabled);
      _renderHubCards(grid, activePlugins, summaries);

      const pBtn = $("openPanoramicaBtn");
      if (pBtn) {
        pBtn.onclick = async () => {
          if (state.activeSubApp) closeSubApp();
          $("appShell").classList.add("hidden");
          $("subAppShell").classList.remove("hidden");
          $("subAppTitle").textContent = "Panoramica 90 giorni";
          $("subAppIcon").innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 17l5-5 4 4 8-8"/></svg>`;
          $("subAppHeaderAction").innerHTML = "";
          $("subAppNav").classList.add("hidden");
          const box = $("subAppContent");
          box.innerHTML = `<div class="panel muted">Caricamento panoramica 90 giorni…</div>`;
          state.activeSubApp = { id: "_panoramica", cleanup: null, hostedNodes: [] };
          try {
            const data = await api("/api/v1/life-overview?days=90");
            const weeks = data.weeks || [];
            const renderSmall = (m) => {
              const vals = m.values || [];
              const maxV = Math.max(1, ...vals);
              const step = vals.length > 1 ? 260 / (vals.length - 1) : 0;
              const pts = vals.map((v, i) => `${10 + i * step},${40 - Math.round((v / maxV) * 32)}`).join(" ");
              const deltaStr = m.delta === 0 ? "0" : `${m.delta > 0 ? "+" : ""}${m.delta}`;
              return `
                <div class="panel" style="margin:0;padding:10px 12px;">
                  <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:12px;margin-bottom:4px;font-variant-numeric:tabular-nums;">
                    <strong>${esc(m.label)}</strong>
                    <span><strong>${m.latest}${esc(m.unit)}</strong> <span class="muted">(${deltaStr})</span></span>
                  </div>
                  <svg viewBox="0 0 280 48" style="width:100%;height:48px;display:block;">
                    <line x1="10" y1="40" x2="270" y2="40" stroke="var(--line)" stroke-width="1"/>
                    <polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${pts}"/>
                  </svg>
                </div>`;
            };
            box.innerHTML = `
              <div class="panel" style="margin-bottom:10px;">
                <div class="muted" style="font-size:12px;font-variant-numeric:tabular-nums;">
                  Finestra: <strong>${esc(weeks[0] || "")} → ${esc(weeks[weeks.length - 1] || "")}</strong> ·
                  App incluse: <strong>${(data.available_apps || []).length}</strong>
                  ${(data.skipped_apps || []).length ? ` · Saltate: ${esc(data.skipped_apps.join(", "))}` : ""}
                </div>
              </div>
              <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px;">
                ${(data.metrics || []).map(renderSmall).join("")}
              </div>`;
          } catch (err) {
            box.innerHTML = `<div class="panel muted">Errore panoramica: ${esc(err.message || err)}</div>`;
          }
        };
      }

      const mBtn = $("managePluginsBtn");
      if (mBtn) {
        mBtn.onclick = () => {
          openModal(`
            <h3 style="margin:0 0 8px 0;">Gestisci moduli</h3>
            <p class="muted" style="margin:0 0 10px 0;">Mettere in pausa un modulo mantiene intatto il suo database.</p>
            ${allPlugins.map((p) => {
              const isAct = p.season_status === "active" && p.enabled;
              return `
                <div class="list-item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                  <div>
                    <strong>${esc(p.name)}</strong>
                    <div class="muted">${esc(p.description)}</div>
                  </div>
                  <button class="btn sm ${isAct ? "warn" : "ok"}" data-toggle-pl="${esc(p.id)}" data-next-st="${isAct ? "dormant" : "active"}">${isAct ? "Metti dormiente" : "Attiva"}</button>
                </div>`;
            }).join("")}
            <div style="border-top:1px solid var(--line);margin-top:12px;padding-top:10px;">
              <h4 style="margin:0 0 6px 0;font-size:13px;">Estensioni &amp; Pacchetti</h4>
              <div class="muted" style="font-size:11.5px;margin-bottom:6px;"><strong>Pacchetti Dati JSON</strong> (sicuri, zero codice)</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
                <select id="extPackKind" style="width:auto;">
                  <option value="recipes">Ricette</option>
                  <option value="media_list">Film/Serie/Libri</option>
                  <option value="advice_library">Consigli</option>
                  <option value="rss_feeds">Feed RSS</option>
                </select>
                <button class="btn sm" id="extPackExpBtn">Esporta JSON</button>
                <label class="btn sm" style="cursor:pointer;">Importa JSON<input id="extPackImpInp" type="file" accept=".json" class="hidden"/></label>
              </div>
              <div class="muted" style="font-size:11.5px;margin-bottom:6px;"><strong>Plugin Custom</strong> (avanzato — esegue codice Python locale)</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
                <input id="extRegUrl" type="text" placeholder="URL registry.json (opz.)" style="flex:1;min-width:160px;" data-no-voice="true"/>
                <button class="btn sm primary" id="extRegVisualBtn">Apri visuale</button>
                <button class="btn sm" id="extRegLoadBtn">Carica</button>
                <label class="btn sm" style="cursor:pointer;">Carica .zip<input id="extZipInp" type="file" accept=".zip" class="hidden"/></label>
              </div>
              <div style="margin-bottom:6px;">
                <button class="btn sm ghost" id="extAiPromptBtn" type="button">Crea il tuo plugin con AI</button>
              </div>
              <label style="display:flex;gap:6px;align-items:flex-start;font-size:11.5px;margin-bottom:6px;">
                <input id="extConsentChk" type="checkbox"/>
                <span>Comprendo che un plugin con codice esegue Python locale sul mio dispositivo.</span>
              </label>
              <div id="extMsg" class="muted" style="font-size:11.5px;"></div>
            </div>
            <button class="btn ghost block" id="mCancel" style="margin-top:10px;">Chiudi</button>
          `);
          const extMsg = $("extMsg");
          const expBtn = $("extPackExpBtn");
          if (expBtn) expBtn.onclick = async () => {
            try {
              const r = await api("/api/v1/packs/export", { method: "POST", body: JSON.stringify({ kind: $("extPackKind").value }) });
              const blob = new Blob([JSON.stringify(r.pack, null, 2)], { type: "application/json" });
              const a = document.createElement("a");
              a.href = URL.createObjectURL(blob);
              a.download = `pack_${$("extPackKind").value}.json`;
              a.click();
              extMsg.textContent = "Pacchetto esportato.";
            } catch (err) { extMsg.textContent = "Errore export: " + err.message; }
          };
          const impInp = $("extPackImpInp");
          if (impInp) impInp.onchange = async () => {
            if (!impInp.files || !impInp.files[0]) return;
            try {
              const txt = await impInp.files[0].text();
              const r = await api("/api/v1/packs/import", { method: "POST", body: JSON.stringify({ pack: JSON.parse(txt) }) });
              extMsg.textContent = `Importati: ${r.imported || 0} · Saltati: ${r.skipped || 0}`;
            } catch (err) { extMsg.textContent = "Errore import: " + err.message; }
          };
          const regBtn = $("extRegLoadBtn");
          if (regBtn) regBtn.onclick = async () => {
            try {
              const r = await api(`/api/v1/plugins/registry?url=${encodeURIComponent($("extRegUrl").value.trim())}`);
              extMsg.textContent = `Trovati ${(r.plugins || []).length} plugin nel registry${r.fallback ? " (esempio locale)" : ""}.`;
            } catch (err) { extMsg.textContent = "Errore registry: " + err.message; }
          };
          const regVisBtn = $("extRegVisualBtn");
          if (regVisBtn) regVisBtn.onclick = async () => {
            const urlVal = ($("extRegUrl") ? $("extRegUrl").value.trim() : "");
            try {
              const r = await api(`/api/v1/plugins/registry?url=${encodeURIComponent(urlVal)}`);
              const list = r.plugins || [];
              const cards = list.map((pl, idx) => `
                <div class="panel" style="margin:6px 0;padding:10px;border:var(--border);">
                  <div style="display:flex;justify-content:space-between;align-items:baseline;gap:6px;">
                    <strong>${esc(pl.name)}</strong>
                    <span class="badge">${esc(pl.version || "1.0.0")}</span>
                  </div>
                  <div class="muted" style="font-size:11.5px;margin:2px 0;">${esc(pl.author || "Community")} · ${pl.installed ? "Installato" : "Disponibile"} · Esegue Python locale</div>
                  <div style="font-size:12.5px;margin:4px 0;">${esc(pl.description || "")}</div>
                  ${pl.download_url ? `<button type="button" class="btn sm primary" data-store-inst="${idx}">Scarica e installa</button>` : `<span class="muted" style="font-size:11px;">Solo scheda dimostrativa (nessun .zip pubblico).</span>`}
                </div>`).join("") || `<div class="muted">Nessun plugin disponibile.</div>`;
              openModal(`
                <h3 style="margin:0 0 6px 0;">Store Plugin Visuale</h3>
                ${r.note ? `<div class="muted" style="font-size:11.5px;margin-bottom:8px;">${esc(r.note)}</div>` : ""}
                <label style="display:flex;gap:6px;align-items:flex-start;font-size:11.5px;margin-bottom:8px;">
                  <input id="storeConsentChk" type="checkbox"/>
                  <span>Comprendo che questo plugin esegue Python locale sul mio dispositivo.</span>
                </label>
                <div style="max-height:55vh;overflow:auto;">${cards}</div>
                <div id="storeInstMsg" class="muted" style="font-size:12px;margin-top:6px;"></div>
                <button class="btn ghost block" id="mCancel" style="margin-top:10px;">Chiudi</button>
              `);
              if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
              $("modalSheet").querySelectorAll("[data-store-inst]").forEach((ib) => {
                ib.onclick = async () => {
                  const msgEl = $("storeInstMsg");
                  if (!$("storeConsentChk") || !$("storeConsentChk").checked) {
                    if (msgEl) msgEl.textContent = "Spunta prima il consenso esplicito.";
                    return;
                  }
                  const pl = list[Number(ib.dataset.storeInst)];
                  if (!pl || !pl.download_url) return;
                  ib.disabled = true;
                  try {
                    const ir = await api("/api/v1/plugins/install", {
                      method: "POST",
                      body: JSON.stringify({ url: pl.download_url, sha256: pl.sha256 || "", consent_code_execution: true }),
                    });
                    if (msgEl) msgEl.textContent = `Installato '${ir.id}' (in pausa) — Attivalo quando vuoi da Gestisci moduli.`;
                  } catch (err) {
                    if (msgEl) msgEl.textContent = `Errore installazione: ${err.message}`;
                  } finally {
                    ib.disabled = false;
                  }
                };
              });
            } catch (err) { extMsg.textContent = "Errore store: " + err.message; }
          };
          const aiPBtn = $("extAiPromptBtn");
          if (aiPBtn) aiPBtn.onclick = async () => {
            try {
              const r = await api("/api/v1/plugins/ai-prompt");
              openModal(`
                <h3 style="margin:0 0 6px 0;">Crea il tuo plugin con AI</h3>
                <p class="muted" style="font-size:12px;margin:0 0 8px;">Copia questo pre-prompt in qualsiasi AI per generare un plugin <code>.zip</code> autonomo.</p>
                <textarea id="aiPromptTa" readonly style="width:100%;height:240px;font-family:var(--font-mono);font-size:11.5px;">${esc(r.markdown || "")}</textarea>
                <div class="row" style="margin-top:8px;gap:6px;">
                  <button class="btn sm primary" id="aiPromptCopyBtn">Copia pre-prompt</button>
                  <button class="btn sm ghost" id="mCancel">Chiudi</button>
                </div>
              `);
              if ($("mCancel")) $("mCancel").onclick = closeModal;
      if ($("nsSaveLimitsBtn")) $("nsSaveLimitsBtn").onclick = async () => {
        try {
          const r = await api("/api/v1/news/settings", {
            method: "PATCH",
            body: JSON.stringify({
              full_per_source: Number($("nsFullPer").value || 0),
              brief_per_source: Number($("nsBriefPer").value || 0),
            }),
          });
          $("nsMsg").textContent = r.ok ? `Limiti salvati: ${r.full_per_source} complete + ${r.brief_per_source} solo sintesi per fonte.` : `Errore: ${r.error}`;
        } catch (err) { $("nsMsg").textContent = `Errore: ${err.message}`; }
      };
              if ($("aiPromptCopyBtn")) $("aiPromptCopyBtn").onclick = () => {
                navigator.clipboard && navigator.clipboard.writeText(r.markdown || "").then(() => toast("Pre-prompt copiato"));
              };
            } catch (err) { extMsg.textContent = "Errore pre-prompt: " + err.message; }
          };
          const zInp = $("extZipInp");
          if (zInp) zInp.onchange = async () => {
            if (!zInp.files || !zInp.files[0]) return;
            if (!$("extConsentChk").checked) { extMsg.textContent = "Spunta prima il consenso esplicito."; zInp.value = ""; return; }
            const reader = new FileReader();
            reader.onload = async () => {
              try {
                const r = await api("/api/v1/plugins/install", {
                  method: "POST",
                  body: JSON.stringify({ zip_base64: String(reader.result || ""), consent_code_execution: true }),
                });
                extMsg.textContent = `Installato '${r.id}' in stato dormant.`;
              } catch (err) { extMsg.textContent = "Errore install: " + err.message; }
            };
            reader.readAsDataURL(zInp.files[0]);
          };
          $("modalSheet").querySelectorAll("[data-toggle-pl]").forEach((tb) => {
            tb.addEventListener("click", async () => {
              const pid = tb.dataset.togglePl;
              const nextSt = tb.dataset.nextSt;
              tb.disabled = true;
              try {
                await api(`/api/v1/plugins/${encodeURIComponent(pid)}`, {
                  method: "PATCH",
                  body: JSON.stringify({ season_status: nextSt }),
                });
                const nowAct = nextSt === "active";
                tb.dataset.nextSt = nowAct ? "dormant" : "active";
                tb.classList.toggle("warn", nowAct);
                tb.classList.toggle("ok", !nowAct);
                tb.textContent = nowAct ? "Metti dormiente" : "Attiva";
                if (Array.isArray(_hubCache.plugins)) {
                  const hit = _hubCache.plugins.find((x) => x.id === pid);
                  if (hit) {
                    hit.season_status = nextSt;
                    hit.enabled = nowAct;
                  }
                }
                // Ricarica lista reale senza cache e aggiorna subito la griglia Hub in background
                _hubCache.ts = 0;
                const fresh = await api(`/api/v1/plugins?_t=${Date.now()}`, { cache: "no-store" }).catch(() => null);
                const freshList = (fresh && Array.isArray(fresh.plugins)) ? fresh.plugins : (_hubCache.plugins || []);
                _hubCache = { ts: 0, plugins: freshList, summaries: _hubCache.summaries || {} };
                state.pluginsCache = freshList;
                try { localStorage.setItem("mai_cached_hub_summaries", JSON.stringify({ plugins: freshList, summaries: _hubCache.summaries || {} })); } catch (_) {}
                const activeNow = freshList.filter((p) => p.season_status === "active" && p.enabled);
                _renderHubCards(grid, activeNow, _hubCache.summaries || {});
                toast(`Modulo ${nowAct ? "attivato" : "messo dormiente"}`);
              } catch (err) {
                toast(`Errore aggiornamento modulo: ${err.message || err}`);
              } finally {
                tb.disabled = false;
              }
            });
          });
          $("mCancel").addEventListener("click", closeModal);
        };
      }
    } catch (e) {
      grid.innerHTML = `<div class="muted">${esc(e.message)}</div>`;
    }
  }

  const SCROLL_STATE_KEY = "mai_ui_scroll_state";
  function _readScrollState() {
    try {
      return JSON.parse(sessionStorage.getItem(SCROLL_STATE_KEY) || localStorage.getItem(SCROLL_STATE_KEY) || "{}");
    } catch (_) { return {}; }
  }
  function _saveScrollState(key, val) {
    try {
      const cur = _readScrollState();
      cur[key] = val;
      const raw = JSON.stringify(cur);
      sessionStorage.setItem(SCROLL_STATE_KEY, raw);
      localStorage.setItem(SCROLL_STATE_KEY, raw);
    } catch (_) {}
  }
  let _scrollSaveTimer = null;
  let _restoreCancel = false;
  window.addEventListener("scroll", () => {
    _restoreCancel = true;
    if (state.activeTab === "news") {
      localStorage.setItem("mai_news_scroll", String(window.scrollY || 0));
    }
    const key = location.hash || "hub";
    clearTimeout(_scrollSaveTimer);
    _scrollSaveTimer = setTimeout(() => _saveScrollState(key, window.scrollY || 0), 120);
    const upBtn = document.getElementById("maiScrollTopBtn");
    if (upBtn) upBtn.classList.toggle("hidden", (window.scrollY || 0) < 500);
  }, { passive: true });
  window.addEventListener("hashchange", () => {
    const prevKey = state._lastScrollKey;
    if (prevKey) _saveScrollState(prevKey, window.scrollY || 0);
    state._lastScrollKey = location.hash || "hub";
    _restoreCancel = false;
    const savedY = _readScrollState()[state._lastScrollKey];
    if (savedY && savedY > 60) {
      let tries = 0;
      const step = () => {
        if (_restoreCancel || tries++ > 25) return;
        window.scrollTo(0, Number(savedY));
        if (Math.abs((window.scrollY || 0) - Number(savedY)) > 40) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    }
  });
  (() => {
    const btn = document.createElement("button");
    btn.id = "maiScrollTopBtn";
    btn.type = "button";
    btn.className = "btn sm hidden";
    btn.textContent = "↑ Su";
    btn.style.cssText = "position:fixed;right:14px;bottom:76px;z-index:900;opacity:0.9;";
    btn.onclick = () => window.scrollTo({ top: 0, behavior: "smooth" });
    document.body.appendChild(btn);
  })();

  // ------------------------------------------------------------------
  // Auth
  // ------------------------------------------------------------------
  $("loginBtn").addEventListener("click", async () => {
    const token = $("loginToken").value.trim();
    $("loginErr").textContent = "";
    try {
      const r = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
        credentials: "same-origin",
        body: JSON.stringify({ token }),
      });
      if (!r.ok) throw new Error("Token non valido");
      $("loginToken").value = "";
      showApp();
      await bootData();
    } catch (err) {
      $("loginErr").textContent = err.message;
    }
  });

  $("logoutBtn").addEventListener("click", async () => {
    try { await api("/api/v1/auth/logout", { method: "POST", body: "{}" }); } catch (_) {}
    if (state.health && state.health.auth_mode === "none_on_private") {
      toast("Modalità none_on_private attiva: accesso diretto su LAN.");
    } else {
      showLogin();
    }
  });

  // ------------------------------------------------------------------
  // Health & Sync
  // ------------------------------------------------------------------
  async function checkHealth() {
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 2500);
      let res;
      try {
        res = await fetch("/api/v1/health", { signal: ctrl.signal });
      } finally {
        clearTimeout(timer);
      }
      if (!res.ok) throw new Error("offline");
      state.health = await res.json();
      state.online = true;
      const ram = state.health.pc_ram_free_gb != null ? ` · ${state.health.pc_ram_free_gb}GB` : "";
      $("connStatus").textContent = `online${ram}`;
      $("connStatus").className = "status-pill online";
      _updateInstanceBadge();
      $("whisperNote").textContent = state.health.whisper_ready
        ? "Vocale locale pronto (faster-whisper CPU)."
        : "Audio locale (Whisper) in standby: usa testo o link.";
      const synced = await MorningOffline.flushQueue(api).catch(() => ({ flushed: 0 }));
      if (synced.flushed > 0) toast(`Sincronizzati ${synced.flushed} eventi offline`);
      return true;
    } catch (_) {
      state.online = false;
      $("connStatus").textContent = "Offline · dati in cache";
      $("connStatus").className = "status-pill offline";
      _updateInstanceBadge();
      return false;
    }
  }

  // ------------------------------------------------------------------
  // Digest & Mazzo Swipe
  // ------------------------------------------------------------------
  async function loadDigest() {
    try {
      const data = await api("/api/v1/digest");
      state.digest = data.digest;
      // Esclude la card 'menu' dal mazzo swipe così non sparisce mai (ha la sua tab dedicata 'Menu')
      let incoming = (data.cards || []).filter((c) => c.type !== "menu");
      // Ripristina la scheda esatta su cui eri prima del refresh (F5)
      const savedCardId = localStorage.getItem("mai_current_card_id") || "";
      if (savedCardId) {
        const idx = incoming.findIndex((c) => c.id === savedCardId);
        if (idx > 0) incoming = incoming.slice(idx);
      }
      // Ripristina eventuali approfondimenti già completati o in corso inline
      incoming.forEach((c) => {
        const ld = c.meta && c.meta.latest_deepen;
        if (ld) {
          if (ld.status === "done" && ld.text) {
            c._deepenHtml = `<div class="example-box" style="margin-top:8px;"><strong>Approfondimento</strong>\n${renderSafeMd(ld.text)}</div>`;
          } else if (ld.status === "pending" || ld.status === "running") {
            c._deepenHtml = `<div class="muted" style="margin-top:6px;">⏳ Approfondimento #${ld.job_id} in corso…</div>`;
            c._pendingJobId = ld.job_id;
          }
        }
      });
      state.cards = incoming;
      state.activeStatus = data.active_projects_status;
      state.fallbackMenu = data.night_fallback_menu;
      if (data.live_energy && data.live_energy.suggested_energy) {
        state.selectedEnergy = data.live_energy.suggested_energy;
        state.liveEnergyReason = data.live_energy.reason || "";
      } else if (data.digest && data.digest.menus && data.digest.menus.suggested_energy) {
        state.selectedEnergy = data.digest.menus.suggested_energy;
        state.liveEnergyReason = data.digest.menus.suggested_energy_reason || "";
      }
      await MorningOffline.saveCache("digest_bundle", data);
      showApp();
    } catch (err) {
      if (err.message === "unauthorized") return;
      const cached = await MorningOffline.loadCache("digest_bundle");
      if (cached) {
        state.digest = cached.digest;
        state.cards = (cached.cards || []).filter((c) => c.type !== "menu");
        state.activeStatus = cached.active_projects_status;
        state.fallbackMenu = cached.night_fallback_menu;
        showApp();
        toast("Modalità offline: cache locale caricata");
      }
    }
    renderCurrentCard();
    const cur = currentCard();
    if (cur && cur._pendingJobId) pollDeepenJob(cur, cur._pendingJobId);
  }

  function currentCard() {
    return state.cards[0] || null;
  }

  function normSlot(v) {
    if (!v) return { title: "-", azione_specifica: "", tempo_stimato: "" };
    if (typeof v === "string") return { title: v, azione_specifica: "", tempo_stimato: "" };
    return v;
  }

  function getSlotData(menus, key) {
    const alts = (menus.alternatives && menus.alternatives[key]) || [];
    const idx = state.slotShuffleIdx[key];
    if (idx >= 0 && alts.length) return normSlot(alts[idx % alts.length]);
    const base = state.resetMenuActive && menus.reset_menu
      ? menus.reset_menu[key]
      : ((menus.variants && menus.variants[state.selectedEnergy] && menus.variants[state.selectedEnergy][key])
        || (state.fallbackMenu && state.fallbackMenu[key]));
    return normSlot(base);
  }

  async function loadMenuProgress(mdate) {
    state.menuDate = mdate || new Date().toISOString().slice(0, 10);
    try {
      const local = JSON.parse(localStorage.getItem(`mai_menu_prog_${state.menuDate}`) || "{}");
      state.menuProgress = { ...local, ...state.menuProgress };
    } catch (_) {}
    try {
      const res = await api("/api/v1/menu");
      if (res && res.menus) {
        state.digest = state.digest || {};
        state.digest.menus = res.menus;
        state.menuDate = res.date || state.menuDate;
        state.menuProgress = { ...state.menuProgress, ...(res.progress || {}) };
        localStorage.setItem(`mai_menu_prog_${state.menuDate}`, JSON.stringify(state.menuProgress));
      }
    } catch (_) {}
  }

  async function saveMenuCheck(key, val) {
    state.menuProgress[key] = !!val;
    localStorage.setItem(`mai_menu_prog_${state.menuDate}`, JSON.stringify(state.menuProgress));
    _updateFocusMenuRingUI(null);
    try {
      await api("/api/v1/menu/progress", {
        method: "PATCH",
        body: JSON.stringify({ date: state.menuDate, checks: { [key]: !!val } }),
      });
    } catch (_) {}
  }

  async function loadStandaloneMenu() {
    await loadMenuProgress(state.menuDate);
    renderStandaloneMenu();
  }

  function renderStandaloneMenu() {
    const container = $("menuStandaloneBody");
    if (!container) return;
    const menus = (state.digest && state.digest.menus) || { night_fallback_menu: state.fallbackMenu };
    container.innerHTML = renderMenuBody({ meta: menus });
    bindMenuEvents(container, menus);

    // Aggiorna contatore 0/4 completate
    const curVariant = (!state.resetMenuActive && menus.variants && menus.variants[state.selectedEnergy]) || {};
    const keys = ["piatto", "contorno", "dessert"];
    if (!state.resetMenuActive && curVariant.bonus) keys.push("bonus");
    const doneCnt = keys.filter((k) => !!state.menuProgress[`slot_${state.selectedEnergy}_${k}`]).length;
    const badge = $("menuProgressBadge");
    if (badge) badge.textContent = `${doneCnt}/${keys.length} completate`;

    const menuCat = container.querySelector(".mascot-perched-abs");
    if (menuCat && window.FocusMascot) {
      window.FocusMascot.bindInteractive(menuCat, {
        size: 112,
        onLongPress: () => {
          const openSheet = () => window.AppHubSheet && window.AppHubSheet.open({
            title: "Menu di oggi",
            subtitle: "Azioni rapide per la giornata",
            contentHtml: `
              <div style="display:grid;gap:10px;">
                <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;">
                  <button type="button" class="btn sm ${state.selectedEnergy === "scarico" ? "primary" : ""}" data-mq-en="scarico">Scarico<br><span style="font-size:10px;opacity:.8;">1–2h</span></button>
                  <button type="button" class="btn sm ${state.selectedEnergy === "normale" ? "primary" : ""}" data-mq-en="normale">Normale<br><span style="font-size:10px;opacity:.8;">2–3h</span></button>
                  <button type="button" class="btn sm ${state.selectedEnergy === "carico" ? "primary" : ""}" data-mq-en="carico">Carico<br><span style="font-size:10px;opacity:.8;">3–4h+</span></button>
                </div>
                <button type="button" class="btn sm primary" id="mqMenuSpark">Scegli per me ("La Miccia")</button>
                <button type="button" class="btn sm" id="mqMenuSilent">Pausa / Stanza Silenziosa (15m)</button>
                <div style="display:flex;gap:8px;">
                  <button type="button" class="btn sm ghost" id="mqMenuReset" style="flex:1;">Reset pomeriggio</button>
                  <button type="button" class="btn sm ghost" id="mqMenuRegen" style="flex:1;">Rigenera subito</button>
                </div>
              </div>`,
            onMount: () => {
              document.querySelectorAll("[data-mq-en]").forEach((b) => {
                b.onclick = () => {
                  state.resetMenuActive = false;
                  state.selectedEnergy = b.dataset.mqEn;
                  try { localStorage.setItem("mai_energy", state.selectedEnergy); } catch (_) {}
                  document.querySelectorAll("[data-mq-en]").forEach((other) => {
                    other.classList.toggle("primary", other.dataset.mqEn === state.selectedEnergy);
                  });
                  renderStandaloneMenu();
                  toast(`Energia impostata: ${b.dataset.mqEn}`);
                };
              });
              const sp = $("mqMenuSpark");
              if (sp) sp.onclick = () => {
                window.AppHubSheet.close();
                const target = container.querySelector(".menu-slot input[type='checkbox']:not(:checked)")?.closest("label, .menu-slot")
                  || container.querySelector(".menu-slot:not(.slot-done)");
                if (target) {
                  target.scrollIntoView({ behavior: "smooth", block: "center" });
                  target.classList.remove("miccia-highlight");
                  void target.offsetWidth;
                  target.classList.add("miccia-highlight");
                  setTimeout(() => target.classList.remove("miccia-highlight"), 2500);
                  toast("Ecco da dove partire!");
                } else {
                  toast("Tutto completato per oggi!");
                }
              };
              const sl = $("mqMenuSilent");
              if (sl) sl.onclick = () => {
                if (window.FocusMascot && window.FocusMascot.startSilentRoom) {
                  window.FocusMascot.startSilentRoom(15);
                }
                window.AppHubSheet.close();
                toast("Stanza Silenziosa attiva (15m)");
              };
              const rs = $("mqMenuReset");
              if (rs) rs.onclick = () => { window.AppHubSheet.close(); const b = $("menuResetBtn"); if (b) b.click(); };
              const rg = $("mqMenuRegen");
              if (rg) rg.onclick = () => { window.AppHubSheet.close(); const b = $("menuRegenBtn"); if (b) b.click(); };
            },
          });
          openSheet();
        },
      });
    }
  }

  function bindMenuEvents(rootEl, menus) {
    rootEl.querySelectorAll(".energy-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.resetMenuActive = false;
        state.slotShuffleIdx = { piatto: -1, contorno: -1, dessert: -1 };
        state.selectedEnergy = b.dataset.energy;
        try { localStorage.setItem("mai_energy", state.selectedEnergy); } catch (_) {}
        renderStandaloneMenu();
      });
    });
    rootEl.querySelectorAll("[data-shuffle]").forEach((b) => {
      b.addEventListener("click", () => {
        const k = b.dataset.shuffle;
        state.slotShuffleIdx[k] = (state.slotShuffleIdx[k] + 1);
        renderStandaloneMenu();
      });
    });
    rootEl.querySelectorAll("[data-slot-done]").forEach((cb) => {
      cb.addEventListener("change", async () => {
        await saveMenuCheck(`slot_${state.selectedEnergy}_${cb.dataset.slotDone}`, cb.checked);
        renderStandaloneMenu();
      });
    });
    rootEl.querySelectorAll("[data-ms-id]").forEach((cb) => {
      cb.addEventListener("change", async () => {
        const k = `ms_${state.selectedEnergy}_${cb.dataset.msId}`;
        await saveMenuCheck(k, cb.checked);
        // Auto-completa il Piatto se tutte le milestone sono spuntate
        const allCbs = [...rootEl.querySelectorAll("[data-ms-id]")];
        if (allCbs.length && allCbs.every((x) => x.checked)) {
          await saveMenuCheck(`slot_${state.selectedEnergy}_piatto`, true);
        }
        renderStandaloneMenu();
      });
    });
    rootEl.querySelectorAll("[data-time-slot]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await api("/api/v1/menu/time", {
            method: "POST",
            body: JSON.stringify({ slot: b.dataset.timeSlot, energy: state.selectedEnergy, minutes: Number(b.dataset.timeMin) }),
          });
          toast(`Registrati ${b.dataset.timeMin}m su ${b.dataset.timeSlot}`);
        } catch (e) { toast(e.message); }
      });
    });
    const mr = rootEl.querySelector("#menuResetBtn");
    if (mr) mr.addEventListener("click", async () => {
      state.resetMenuActive = !state.resetMenuActive;
      if (state.resetMenuActive && state.online) {
        try { await api("/api/v1/menu/reset", { method: "POST", body: JSON.stringify({}) }); } catch (_) {}
      }
      renderStandaloneMenu();
    });
    const mrg = rootEl.querySelector("#menuRegenBtn");
    if (mrg) mrg.addEventListener("click", async () => {
      mrg.disabled = true;
      mrg.textContent = "Rigenerazione in corso…";
      try {
        const res = await api("/api/v1/menu/reset", { method: "POST", body: JSON.stringify({ regenerate_now: true }) });
        if (res.menus) {
          if (!state.digest) state.digest = {};
          state.digest.menus = res.menus;
          state.resetMenuActive = false;
          state.slotShuffleIdx = { piatto: -1, contorno: -1, dessert: -1 };
          toast("Menu rigenerato");
          renderStandaloneMenu();
          return;
        }
        const jid = res.job_id;
        if (jid) {
          for (let i = 0; i < 15; i++) {
            await new Promise((r) => setTimeout(r, 600));
            const j = await api(`/api/v1/jobs/${jid}`);
            if (j.status === "done") {
              toast("Menu rigenerato");
              await loadStandaloneMenu();
              return;
            }
            if (j.status === "failed") {
              toast(j.error || "Errore rigenerazione Menu");
              break;
            }
          }
        }
        await loadStandaloneMenu();
      } catch (e) { toast(e.message); }
      finally { mrg.disabled = false; mrg.textContent = "Rigenera Subito"; }
    });
  }

  function renderMenuBody(card) {
    const menus = (card.meta && card.meta.variants) ? card.meta : (state.digest && state.digest.menus) || {};
    const curVariant = (!state.resetMenuActive && menus.variants && menus.variants[state.selectedEnergy]) || {};
    const slotDefs = [
      ["piatto", "Piatto principale"],
      ["contorno", "Contorno"],
      ["dessert", "Dessert"],
    ];
    if (!state.resetMenuActive && curVariant.bonus) {
      slotDefs.push(["bonus", "Bonus / Rimescolatura"]);
    }
    const nudge = menus.random_project_nudge;
    const isMsDone = (id) => !!state.menuProgress[`ms_${state.selectedEnergy}_${id}`];
    const isSlotDone = (k) => !!state.menuProgress[`slot_${state.selectedEnergy}_${k}`];

    const _energyMeta = {
      scarico: { lbl: "Scarico", dur: "1–2h", ico: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.24 12.24a6 6 0 0 0-8.49-8.49L5 10.5V19h8.5z"/><line x1="16" y1="8" x2="2" y2="22"/></svg>` },
      normale: { lbl: "Normale", dur: "2–3h", ico: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" opacity="0.3"/></svg>` },
      carico: { lbl: "Carico", dur: "3–4h+", ico: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>` },
    };
    const _allSlotsDone = slotDefs.length > 0 && slotDefs.every(([k]) => isSlotDone(k));
    const _doneCount = slotDefs.filter(([k]) => isSlotDone(k)).length;
    const _menuMascot = `
      <div class="focus-card mascot-card-wrap" style="margin-bottom:10px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <h3 style="margin:0;">Menu di oggi</h3>
          <span class="badge ok">${_doneCount}/${slotDefs.length} completate</span>
        </div>
        <div class="muted" style="font-size:12px;margin-top:4px;">${_allSlotsDone ? "Tutto completato — Focus si riposa" : "Spunta le sotto-azioni per avanzare"}</div>
        ${window.FocusMascot ? `<div class="mascot-perched-abs" data-mascot-size="112">${window.FocusMascot.render(_allSlotsDone ? "sleep" : "idle", { size: 112 })}</div>` : ""}
      </div>`;

    return `
      ${_menuMascot}
      <div class="energy-switch">
        ${["scarico", "normale", "carico"].map((lvl) => {
          const m = _energyMeta[lvl];
          return `<button class="energy-btn ${(!state.resetMenuActive && state.selectedEnergy === lvl) ? "active" : ""}" data-energy="${lvl}"><span class="energy-top">${m.ico}<span>${m.lbl}</span></span><span class="energy-dur">${m.dur}</span></button>`;
        }).join("")}
      </div>
      <div class="menu-slots">
        ${slotDefs.map(([key, label]) => {
          const s = getSlotData(menus, key);
          const msList = Array.isArray(s.milestones) ? s.milestones : [];
          const done = isSlotDone(key);
          const msDoneCnt = msList.filter((m) => isMsDone(m.id)).length;
          const pct = done ? 100 : (msList.length ? Math.round((msDoneCnt / msList.length) * 100) : 0);
          const timeTags = key === "piatto" ? [["30", "30m"], ["60", "1h"], ["120", "2h"], ["180", "3h+"]] : [["15", "15m"], ["30", "30m"], ["60", "1h"]];
          return `
            <div class="menu-slot ${done ? "slot-done" : ""}">
              <div class="menu-slot-head">
                <strong>${label}</strong>
                <div style="display:flex;gap:8px;align-items:center;">
                  ${s.tempo_stimato ? `<span class="badge">${esc(s.tempo_stimato)}</span>` : ""}
                  <label class="slot-check-label">
                    <input type="checkbox" data-slot-done="${key}" ${done ? "checked" : ""}> Fatto
                  </label>
                </div>
              </div>
              <div class="menu-slot-title">${esc(s.title)}</div>
              <div class="menu-slot-prog"><span style="width:${pct}%;"></span></div>
              ${s.azione_specifica ? `<div class="menu-slot-action">${esc(s.azione_specifica)}</div>` : ""}
              ${msList.length ? `
                <div style="margin-top:6px;display:grid;gap:5px;">
                  ${msList.map((m) => `
                    <label style="font-size:12px;display:flex;gap:8px;align-items:flex-start;color:${isMsDone(m.id) ? "var(--ok)" : "var(--text)"};">
                      <input type="checkbox" data-ms-id="${esc(m.id)}" ${isMsDone(m.id) ? "checked" : ""}>
                      <span>${esc(m.label)} <span class="muted">(${esc(m.time || "")})</span></span>
                    </label>`).join("")}
                </div>` : ""}
              ${s.checkpoint ? `<div class="muted" style="margin-top:5px;"><b>Checkpoint:</b> ${esc(s.checkpoint)}</div>` : ""}
              <div class="menu-slot-tools">
                ${key !== "bonus" ? `<button class="mini-chip" data-shuffle="${key}">↻ Cambia questo</button>` : ""}
                ${timeTags.map(([mins, lbl]) => `<button class="mini-chip" data-time-slot="${key}" data-time-min="${mins}">${lbl}</button>`).join("")}
              </div>
            </div>`;
        }).join("")}
      </div>
      ${nudge ? `
        <div class="nudge-box">
          <strong>Progetto casuale (${esc(nudge.status)})</strong>
          <div><b>${esc(nudge.title)}</b> — ${esc(nudge.prompt)}</div>
        </div>` : ""}
      <div class="menu-footer-actions">
        <button class="btn sm ghost" id="menuResetBtn">${state.resetMenuActive ? "Torna al Menu" : "Reset pomeriggio"}</button>
        ${state.online ? '<button class="btn sm" id="menuRegenBtn">Rigenera subito</button>' : ""}
      </div>
    `;
  }

  function bindSwipeGesture(el, card) {
    let startX = 0, startY = 0, dx = 0, dy = 0, dragging = false;
    el.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button,a,input,select,textarea")) return;
      dragging = true;
      startX = e.clientX;
      startY = e.clientY;
      el.setPointerCapture(e.pointerId);
      el.style.transition = "none";
    });
    el.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      dx = e.clientX - startX;
      dy = e.clientY - startY;
      el.style.transform = `translate(${dx}px, ${dy}px) rotate(${dx * 0.03}deg)`;
    });
    el.addEventListener("pointerup", () => {
      if (!dragging) return;
      dragging = false;
      el.style.transition = "transform 0.18s ease, opacity 0.18s ease";
      const finalOnly = !!(card.meta && card.meta.final_decision_only);
      if (Math.abs(dx) > 90 && Math.abs(dx) > Math.abs(dy)) {
        if (dx > 0) handleAction("right");
        else handleAction("left");
      } else if (!finalOnly && Math.abs(dy) > 90) {
        if (dy < 0) handleAction("up");
        else handleAction("down");
      } else {
        el.style.transform = "";
      }
      dx = 0; dy = 0;
    });
  }

  function _cleanNewsMeta(val) {
    const s = stripHtml(val || "").trim();
    const low = s.toLowerCase();
    if (!s || ["n/a", "na", "none", "null", "nil", "-", "—", "tbd"].includes(low)) return "";
    if (["punto di forza breve", "limite o rischio breve", "1 frase breve", "frase breve", "inserisci qui", "sì|forse|no", "si|forse|no", "sì|parziale|no", "si|parziale|no"].some((p) => low.includes(p))) return "";
    return s;
  }

  function renderProConFeas(pro, con, feasLabel, feasNote) {
    const pTxt = _cleanNewsMeta(pro);
    const cTxt = _cleanNewsMeta(con);
    const rawF = String(feasLabel || "").trim().toLowerCase();
    let fLbl = "";
    if (rawF === "sì" || rawF === "si") fLbl = "SÌ";
    else if (rawF === "forse" || rawF === "parziale") fLbl = "FORSE";
    else if (rawF === "no") fLbl = "NO";
    const fNote = fLbl ? _cleanNewsMeta(feasNote) : "";
    if (!pTxt && !cTxt && !fLbl) return "";
    const cls = fLbl === "SÌ" ? "feas-si" : (fLbl === "FORSE" ? "feas-parziale" : "feas-no");
    return `
      <div class="news-meta-grid">
        ${pTxt ? `<div class="news-meta-row"><strong>Pro:</strong> ${esc(pTxt)}</div>` : ""}
        ${cTxt ? `<div class="news-meta-row"><strong>Contro:</strong> ${esc(cTxt)}</div>` : ""}
        ${fLbl ? `<div class="news-meta-row"><strong>Posso farlo?</strong> <span class="feas-pill ${cls}">${esc(fLbl)}</span>${fNote ? ` ${esc(fNote)}` : ""}</div>` : ""}
      </div>`;
  }

  function renderCurrentCard() {
    const stage = $("cardStage");
    const bar = $("actionsBar");
    const card = currentCard();
    if (card && card.type !== "stop_card") {
      localStorage.setItem("mai_current_card_id", card.id);
    }
    const realRemaining = state.cards.filter((c) => c.type !== "stop_card").length;
    $("deckCounter").textContent = `${realRemaining} schede rimaste`;

    if (!card) {
      stage.innerHTML = `
        <div class="swipe-card type-stop_card">
          <div class="card-badges"><span class="badge ok">fatto</span></div>
          <h2 class="card-title">Hai finito le schede di oggi</h2>
          <p class="card-hook">Il Menu di oggi resta sempre disponibile nella sua tab dedicata.</p>
          <button class="btn primary block" id="openMenuFromEmptyBtn" style="margin-top:8px;">Apri Menu di oggi</button>
          <button class="btn ghost sm" id="moreCardsBtn" style="margin-top:auto;">Dammi altre 5 carte</button>
        </div>`;
      bar.innerHTML = "";
      const om = $("openMenuFromEmptyBtn");
      if (om) om.addEventListener("click", () => switchTab("menu"));
      const mb = $("moreCardsBtn");
      if (mb) mb.addEventListener("click", loadMoreCards);
      return;
    }

    const intent = card.intent_bucket || "utile";
    const meta = card.meta || {};
    const finalOnly = !!meta.final_decision_only;
    const isStop = card.type === "stop_card";
    const isMenu = card.type === "menu";
    const isTwin = card.type === "twin_project" || !!meta.twin_project_ref;
    const isIdeaMisura = card.type === "idea_su_misura";
    const isMetaAudit = card.type === "meta_audit";
    const isExampleEligible = ["radar_ai_hw", "radar_dev_build", "link_check", "tutor"].includes(card.type);
    const capBlocked = !!meta.active_cap_blocked;

    const deriveSiteUrl = (u) => {
      try { const p = new URL(u); return `${p.protocol}//${p.host}`; } catch (_) { return ""; }
    };
    const renderFeedLinksHtml = (feeds, prefix) => (feeds || []).map((f, i) => {
      const site = f.site_url || deriveSiteUrl(f.url || "");
      const added = !!f.already_added;
      return `
        <div class="list-item">
          <strong>${esc(f.name)} (${esc(f.group || "")})</strong>
          <div class="muted">${esc(f.why || "")}</div>
          <div style="margin-top:4px;font-size:12px;">
            ${site ? `<a class="card-link" href="${esc(site)}" target="_blank" rel="noopener">Apri sito</a> · ` : ""}
            ${f.url ? `<a class="card-link" href="${esc(f.url)}" target="_blank" rel="noopener">Feed RSS/XML</a>` : ""}
          </div>
          <button class="btn sm ${added ? "ghost" : "primary"}" style="margin-top:6px;" data-${prefix}-add="${i}">${added ? "− Rimuovi feed" : "+ Aggiungi feed"}</button>
        </div>`;
    }).join("");

    let extraHtml = "";
    if (isMenu) {
      extraHtml = renderMenuBody(card);
    } else if (isMetaAudit) {
      const feeds = meta.weekly_feed_suggestions || meta.feed_suggestions || [];
      extraHtml = `
        ${feeds.length ? `<div class="nudge-box"><strong>Feed suggeriti</strong>${renderFeedLinksHtml(feeds, "cardfeed")}</div>` : `<div class="muted">Nessun nuovo feed suggerito questa settimana.</div>`}
      `;
    } else if (isStop) {
      const keptList = state.keptToday.slice(-3);
      extraHtml = `
        <div class="nudge-box">
          <strong>Cosa hai tenuto oggi</strong>
          ${keptList.length
            ? keptList.map((k) => `<div>• ${esc(k)}</div>`).join("")
            : `<div class="muted">Nessuna nuova scheda promossa in questa sessione.</div>`}
        </div>
        <button class="btn ghost sm" id="moreCardsBtn" style="margin-top:auto;">Dammi altre 5 carte</button>`;
    } else if (isIdeaMisura) {
      const txt = meta._shuffled ? meta.shuffle_variant : meta.first_step_15min;
      extraHtml = `
        ${capBlocked ? '<div class="badge danger" style="align-self:flex-start;">Tetto 2 progetti attivi</div>' : ""}
        <div class="card-body"><b>Primo passo:</b> ${esc(txt || "")}</div>
        <div class="row" style="margin-top:6px;">
          <button class="btn sm" id="shuffleIdeaBtn">↻ Rimescola questa idea</button>
          <button class="btn sm primary" id="promoteIdeaBtn">Promuovi a Progetto</button>
        </div>
      `;
    } else {
      extraHtml = `
        ${capBlocked ? '<div class="badge danger" style="align-self:flex-start;">Tetto 2 progetti attivi</div>' : ""}
        ${finalOnly ? '<div class="badge danger" style="align-self:flex-start;">3° snooze — decisione finale</div>' : ""}
        ${renderProConFeas(meta.pro, meta.contro, meta.feasibility_label, meta.feasibility_note)}
        ${card.body_md && stripHtml(card.body_md) !== stripHtml(card.hook) ? `<div class="card-body">${renderSafeMd(card.body_md)}</div>` : ""}
        ${card.url ? `<a class="card-link" href="${esc(card.url)}" target="_blank" rel="noopener">${esc(card.url)}</a>` : ""}
        ${isExampleEligible ? `<button class="btn sm ghost" id="exampleBtn" style="align-self:flex-start;">💡 Fammi un esempio pratico</button><div id="exampleOut"></div>` : ""}
        <div id="deepenOut">${card._deepenHtml || ""}</div>
      `;
    }

    stage.innerHTML = `
      <article class="swipe-card type-${esc(card.type)}" id="activeCard">
        <div class="card-badges">
          ${uniqueBadges(card).map((b) => `<span class="badge ${esc(b.cls)}">${esc(b.label)}</span>`).join("")}
        </div>
        <h2 class="card-title">${esc(stripHtml(card.title))}</h2>
        ${card.hook && !isMetaAudit ? `<p class="card-hook">${renderSafeMd(card.hook)}</p>` : ""}
        ${extraHtml}
      </article>`;

    const cardEl = $("activeCard");
    if (!isStop && !isMenu) bindSwipeGesture(cardEl, card);

    if (isMenu) {
      stage.querySelectorAll(".energy-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.resetMenuActive = false;
          state.slotShuffleIdx = { piatto: -1, contorno: -1, dessert: -1 };
          state.selectedEnergy = b.dataset.energy;
          renderCurrentCard();
        });
      });
      stage.querySelectorAll("[data-shuffle]").forEach((b) => {
        b.addEventListener("click", () => {
          const k = b.dataset.shuffle;
          state.slotShuffleIdx[k] = (state.slotShuffleIdx[k] + 1);
          renderCurrentCard();
        });
      });
      stage.querySelectorAll("[data-ms-id]").forEach((cb) => {
        cb.addEventListener("change", () => {
          const menus = (card.meta && card.meta.variants) ? card.meta : (state.digest && state.digest.menus) || {};
          const k = `mai_ms_${menus.date || "today"}_${state.selectedEnergy}_${cb.dataset.msId}`;
          localStorage.setItem(k, cb.checked ? "1" : "0");
          renderCurrentCard();
        });
      });
      stage.querySelectorAll("[data-time-slot]").forEach((b) => {
        b.addEventListener("click", async () => {
          try {
            await api("/api/v1/menu/time", {
              method: "POST",
              body: JSON.stringify({ slot: b.dataset.timeSlot, energy: state.selectedEnergy, minutes: Number(b.dataset.timeMin) }),
            });
            toast(`Registrati ${b.dataset.timeMin}m su ${b.dataset.timeSlot}`);
          } catch (e) { toast(e.message); }
        });
      });
      const mr = $("menuResetBtn");
      if (mr) mr.addEventListener("click", async () => {
        state.resetMenuActive = !state.resetMenuActive;
        if (state.resetMenuActive && state.online) {
          try { await api("/api/v1/menu/reset", { method: "POST", body: JSON.stringify({}) }); } catch (_) {}
        }
        renderCurrentCard();
      });
      const mrg = $("menuRegenBtn");
      if (mrg) mrg.addEventListener("click", async () => {
        mrg.disabled = true;
        mrg.textContent = "Rigenerazione in corso…";
        try {
          const res = await api("/api/v1/menu/reset", { method: "POST", body: JSON.stringify({ regenerate_now: true }) });
          const jid = res.job_id;
          if (jid) {
            for (let i = 0; i < 15; i++) {
              await new Promise((r) => setTimeout(r, 600));
              const j = await api(`/api/v1/jobs/${jid}`);
              if (j.status === "done") {
                toast("Menu rigenerato");
                await loadDigest();
                return;
              }
              if (j.status === "failed") {
                toast(j.error || "Errore rigenerazione Menu");
                break;
              }
            }
          }
          await loadDigest();
        } catch (e) { toast(e.message); }
        finally { mrg.disabled = false; mrg.textContent = "Rigenera Subito"; }
      });
      bar.className = "actions-bar binary";
      bar.innerHTML = `<button class="btn ok" id="menuDoneBtn">Fatto, avanti →</button><button class="btn ghost" id="menuSkipBtn">Salta</button>`;
      $("menuDoneBtn").addEventListener("click", () => { state.cards.shift(); renderCurrentCard(); });
      $("menuSkipBtn").addEventListener("click", () => { state.cards.shift(); renderCurrentCard(); });
      return;
    }

    if (isMetaAudit) {
      const feeds = meta.weekly_feed_suggestions || meta.feed_suggestions || [];
      stage.querySelectorAll("[data-cardfeed-add]").forEach((b) => {
        b.addEventListener("click", async () => {
          const feed = feeds[Number(b.dataset.cardfeedAdd)];
          const removing = !!feed.already_added;
          try {
            if (removing) {
              await api("/api/v1/audit/feed/remove", { method: "POST", body: JSON.stringify({ url: feed.url }) });
              feed.already_added = false;
              toast(`Feed rimosso: ${feed.name}`);
            } else {
              await api("/api/v1/audit/apply", { method: "POST", body: JSON.stringify({ add_feed: feed }) });
              feed.already_added = true;
              toast(`Feed aggiunto: ${feed.name}`);
            }
            renderCurrentCard();
          } catch (e) { toast(e.message); }
        });
      });
    }

    if (isIdeaMisura) {
      $("shuffleIdeaBtn").addEventListener("click", () => {
        card.meta._shuffled = !card.meta._shuffled;
        renderCurrentCard();
      });
      $("promoteIdeaBtn").addEventListener("click", async () => {
        const cleanTitle = card.title.replace(/^Idea su misura:\s*/i, "");
        const doPromote = async (pauseId = "") => {
          try {
            await api("/api/v1/projects/promote", {
              method: "POST",
              body: JSON.stringify({
                title: cleanTitle,
                why_interesting: meta.why_interesting || card.hook,
                first_step_15min: meta._shuffled ? meta.shuffle_variant : meta.first_step_15min,
                pause_project_id: pauseId,
              }),
            });
            state.keptToday.push(`Progetto: ${cleanTitle}`);
            toast("Promossa a Progetto Attivo");
            state.cards.shift();
            renderCurrentCard();
          } catch (e) { toast(e.message); }
        };
        if (capBlocked) {
          const actives = (state.activeStatus && state.activeStatus.active_projects) || [];
          openModal(`
            <h3>Tetto 2 progetti attivi</h3>
            <p class="muted">Uno entra, uno esce: quale metti in Cimitero Utile?</p>
            ${actives.map((p) => `<button class="btn danger block" style="margin-top:8px;" data-pause="${esc(p.id)}">Chiudi: ${esc(p.title)}</button>`).join("")}
            <button class="btn ghost block" style="margin-top:8px;" id="mCancel">Annulla</button>
          `);
          $("modalSheet").querySelectorAll("[data-pause]").forEach((b) => {
            b.addEventListener("click", () => { closeModal(); doPromote(b.dataset.pause); });
          });
          $("mCancel").addEventListener("click", closeModal);
        } else {
          doPromote();
        }
      });
    }

    if (isExampleEligible) {
      const eb = $("exampleBtn");
      if (eb) eb.addEventListener("click", async () => {
        const outEl = $("exampleOut");
        outEl.innerHTML = `<div class="muted">Generazione esempio…</div>`;
        try {
          if (MorningPhone4B.getConfig().enabled) {
            const p4 = await MorningPhone4B.ask("Dai 3 righe pratiche su come applicare questo su Python, Godot 2D o PC locale.", `${card.title}: ${card.hook}`);
            if (p4) { outEl.innerHTML = `<div class="example-box">${esc(p4)}</div>`; return; }
          }
          const res = await api("/api/v1/card/example", { method: "POST", body: JSON.stringify({ title: card.title, hook: card.hook }) });
          outEl.innerHTML = `<div class="example-box">${esc(res.example)}</div>`;
        } catch (e) {
          outEl.innerHTML = `<div class="muted">${esc(e.message)}</div>`;
        }
      });
    }

    if (isStop) {
      bar.className = "actions-bar binary";
      bar.innerHTML = `<button class="btn primary" id="openMenuStopBtn">Apri Menu di oggi</button><button class="btn ghost" id="moreCardsBtn2">Altre 5</button>`;
      $("openMenuStopBtn").addEventListener("click", () => switchTab("menu"));
      $("moreCardsBtn2").addEventListener("click", loadMoreCards);
      const mb = $("moreCardsBtn");
      if (mb) mb.addEventListener("click", loadMoreCards);
      return;
    }

    if (finalOnly) {
      bar.className = "actions-bar binary";
      bar.innerHTML = `<button class="btn danger" id="btnBurn">Brucialo</button><button class="btn ok" id="btnDoToday">Fallo oggi</button>`;
      $("btnBurn").addEventListener("click", () => sendVote(card, "left", { mode: "trash" }));
      $("btnDoToday").addEventListener("click", () => sendVote(card, "right", { mode: "teoria" }));
      return;
    }

    if (isTwin) {
      bar.className = "actions-bar";
      bar.innerHTML = `
        <button class="btn danger" id="btnLeft">Cestina</button>
        <button class="btn warn" id="btnDown">Dopo</button>
        <button class="btn" id="btnUp">Fondi</button>
        <button class="btn ok" id="btnRight">Integra</button>`;
      $("btnLeft").addEventListener("click", () => sendVote(card, "left", { mode: "cestina" }));
      $("btnDown").addEventListener("click", () => sendVote(card, "down", { snooze_days: 7 }));
      $("btnUp").addEventListener("click", () => sendVote(card, "up", { mode: "fondi" }));
      $("btnRight").addEventListener("click", () => sendVote(card, "right", { mode: "integra" }));
      return;
    }

    bar.className = "actions-bar";
    bar.innerHTML = `
      <button class="btn danger" id="btnLeft">← Scarta</button>
      <button class="btn warn" id="btnDown">↓ Dopo</button>
      <button class="btn" id="btnUp">↑ Appr.</button>
      <button class="btn ok" id="btnRight">→ Tieni</button>`;
    $("btnLeft").addEventListener("click", () => handleAction("left"));
    $("btnDown").addEventListener("click", () => handleAction("down"));
    $("btnUp").addEventListener("click", () => handleAction("up"));
    $("btnRight").addEventListener("click", () => handleAction("right"));
  }

  function handleAction(dir) {
    const card = currentCard();
    if (!card) return;
    if (card.type === "surgical_cleanup") {
      if (dir === "left") sendVote(card, "left", { mode: "trash" });
      else { state.cards.shift(); renderCurrentCard(); }
      return;
    }
    if (dir === "left") {
      sendVote(card, "left", { mode: "trash" });
    } else if (dir === "right") {
      if (card.meta && card.meta.active_cap_blocked) {
        const actives = (state.activeStatus && state.activeStatus.active_projects) || [];
        openModal(`
          <h3>Tetto 2 progetti attivi</h3>
          <p class="muted">Uno entra, uno esce: quale metti in Cimitero Utile?</p>
          ${actives.map((p) => `<button class="btn danger block" style="margin-top:8px;" data-pause="${esc(p.id)}">Chiudi: ${esc(p.title)}</button>`).join("")}
          <button class="btn ghost block" style="margin-top:8px;" id="mCancel">Annulla</button>
        `);
        $("modalSheet").querySelectorAll("[data-pause]").forEach((b) => {
          b.addEventListener("click", () => {
            closeModal();
            sendVote(card, "right", { mode: "da_provare", pause_project_id: b.dataset.pause, pause_target: "cimitero" });
          });
        });
        $("mCancel").addEventListener("click", closeModal);
        return;
      }
      openModal(`
        <h3>Promuovi scheda</h3>
        <button class="btn ok block" id="mTutor" style="margin-top:8px;">Archivio (Teoria / Tutor)</button>
        <div class="promo-hint">Concetti e articoli da ricordare → alimentano le flashcard del Tutor.</div>
        <button class="btn primary block" id="mTry" style="margin-top:4px;">Esperimento (Da provare)</button>
        <div class="promo-hint">Tool, librerie o test pratici → finiscono nella coda DaProvare.</div>
        <button class="btn ghost block" style="margin-top:6px;" id="mCancel">Annulla</button>
      `);
      $("mTutor").addEventListener("click", () => { closeModal(); sendVote(card, "right", { mode: "tutor" }); });
      $("mTry").addEventListener("click", () => { closeModal(); sendVote(card, "right", { mode: "daprovare" }); });
      $("mCancel").addEventListener("click", closeModal);
    } else if (dir === "up") {
      openModal(`
        <h3>Approfondisci</h3>
        <button class="btn block" id="mMorn" style="margin-top:8px;">Domattina (batch)</button>
        <button class="btn primary block" id="mFast" style="margin-top:8px;">Subito — Rapido (locale)</button>
        <button class="btn warn block" id="mDeep" style="margin-top:8px;">Subito — Profondo (locale)</button>
        <button class="btn ghost block" style="margin-top:8px;" id="mCancel">Annulla</button>
      `);
      $("mMorn").addEventListener("click", () => { closeModal(); sendVote(card, "up", { mode: "morning" }); });
      $("mFast").addEventListener("click", () => { closeModal(); sendVote(card, "up", { mode: "urgent_fast" }); });
      $("mDeep").addEventListener("click", () => { closeModal(); sendVote(card, "up", { mode: "urgent_deep" }); });
      $("mCancel").addEventListener("click", closeModal);
    } else if (dir === "down") {
      openModal(`
        <h3>Rimanda / Snooze</h3>
        <button class="btn block" id="m7" style="margin-top:8px;">Tra 7 giorni</button>
        <button class="btn block" id="m30" style="margin-top:8px;">Tra 30 giorni</button>
        <button class="btn warn block" id="mTrib" style="margin-top:8px;">Manda al Tribunale</button>
        <button class="btn ghost block" style="margin-top:8px;" id="mCancel">Annulla</button>
      `);
      $("m7").addEventListener("click", () => { closeModal(); sendVote(card, "down", { snooze_days: 7 }); });
      $("m30").addEventListener("click", () => { closeModal(); sendVote(card, "down", { snooze_days: 30 }); });
      $("mTrib").addEventListener("click", () => { closeModal(); sendVote(card, "down", { snooze_days: 0 }); });
      $("mCancel").addEventListener("click", closeModal);
    }
  }

  async function pollDeepenJob(card, jid) {
    for (let i = 0; i < 90; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      try {
        const j = await api(`/api/v1/jobs/${jid}`);
        if (j.status === "done") {
          const txt = (j.result && j.result.text) ? j.result.text : "Approfondimento completato.";
          card._deepenHtml = `<div class="example-box" style="margin-top:8px;"><strong>Approfondimento</strong>\n${renderSafeMd(txt)}</div>`;
          delete card._pendingJobId;
          if (currentCard() && currentCard().id === card.id) renderCurrentCard();
          return;
        }
        if (j.status === "failed") {
          card._deepenHtml = `<div class="muted" style="color:var(--danger);margin-top:6px;">Errore: ${esc(j.error || "job fallito")}</div>`;
          delete card._pendingJobId;
          if (currentCard() && currentCard().id === card.id) renderCurrentCard();
          return;
        }
      } catch (pollErr) {
        console.warn("[MorningAI] poll deepen error:", pollErr);
      }
    }
    card._deepenHtml = `<div class="muted" style="margin-top:6px;">Job #${jid} ancora in corso — ricarica tra poco.</div>`;
    if (currentCard() && currentCard().id === card.id) renderCurrentCard();
  }

  async function sendVote(card, direction, extra = {}) {
    const payload = { item_id: card.id, direction, ...extra };
    const isUrgentDeepen = direction === "up" && (extra.mode === "urgent_fast" || extra.mode === "urgent_deep");

    // Per Approfondisci (Subito Rapido / Profondo) RESTA sulla stessa scheda e mostra il risultato inline
    if (isUrgentDeepen) {
      card._deepenHtml = `<div class="muted" style="margin-top:6px;">⏳ In coda / Sto approfondendo…</div>`;
      renderCurrentCard();
      try {
        const res = await api("/api/v1/vote", { method: "POST", body: JSON.stringify(payload) });
        const jid = res.job_id || res.enqueued_job_id;
        if (jid) {
          card._pendingJobId = jid;
          pollDeepenJob(card, jid);
        }
      } catch (err) {
        card._deepenHtml = `<div class="muted" style="color:var(--danger);margin-top:6px;">${esc(err.message)}</div>`;
        if (currentCard() && currentCard().id === card.id) renderCurrentCard();
      }
      return;
    }

    if (direction === "right") state.keptToday.push(card.title);
    state.cardHistory.push(card);
    state.cards.shift();
    renderCurrentCard();
    try {
      await api("/api/v1/vote", { method: "POST", body: JSON.stringify(payload) });
    } catch (_) {
      await MorningOffline.enqueue("vote", payload);
      toast("Salvato offline — partirà al sync");
    }
  }

  async function loadMoreCards() {
    try {
      const res = await api("/api/v1/deck/more", { method: "POST", body: JSON.stringify({ limit: 5 }) });
      const existing = new Set(state.cards.map((c) => c.id));
      const added = (res.cards || []).filter((c) => !existing.has(c.id));
      state.cards = [...added, ...state.cards.filter((c) => c.type !== "stop_card")];
      renderCurrentCard();
      toast(added.length ? `Caricate ${added.length} nuove carte` : "Nessun'altra carta disponibile");
    } catch (e) { toast(e.message); }
  }

  $("undoBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/v1/vote/undo", { method: "POST", body: "{}" });
      if (res.ok) {
        if (state.cardHistory.length > 0) {
          const prev = state.cardHistory.pop();
          state.cards.unshift(prev);
          renderCurrentCard();
        } else {
          await loadDigest();
        }
        toast("Tornato indietro di 1 scheda");
      } else {
        toast("Nulla da annullare");
      }
    } catch (e) { toast(e.message); }
  });

  // ------------------------------------------------------------------
  // Secchio Unico + Microfono (faster-whisper) + Ultima briciola
  // ------------------------------------------------------------------
  async function loadLatestBreadcrumb() {
    try {
      const res = await api("/api/v1/breadcrumb/latest");
      const box = $("lastBreadcrumbBox");
      if (res.breadcrumb && res.breadcrumb.content) {
        box.textContent = `Ultima briciola: "${res.breadcrumb.content}"`;
        box.classList.remove("hidden");
      } else {
        box.classList.add("hidden");
      }
    } catch (_) {}
  }

  $("micBtn").addEventListener("click", async () => {
    const btn = $("micBtn");
    const statusEl = $("whisperNote");
    if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
      try { state.mediaRecorder.requestData(); } catch (_) {}
      state.mediaRecorder.stop();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      const msg = "Microfono bloccato dal browser: serve HTTPS (Tailscale Serve) o localhost.";
      statusEl.textContent = msg;
      toast(msg, 3800);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.audioChunks = [];
      const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
      const chosenMime = (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported)
        ? (candidates.find((m) => MediaRecorder.isTypeSupported(m)) || "")
        : "";
      const mr = chosenMime ? new MediaRecorder(stream, { mimeType: chosenMime }) : new MediaRecorder(stream);
      state.mediaRecorder = mr;

      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) state.audioChunks.push(e.data);
      };

      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        btn.classList.remove("recording");
        btn.disabled = true;
        try {
          const finalMime = mr.mimeType || chosenMime || "audio/webm";
          const blob = new Blob(state.audioChunks, { type: finalMime });
          if (!blob || blob.size === 0) {
            statusEl.textContent = "Registrazione vuota (0 byte): prova a parlare per almeno 1 secondo.";
            toast("Audio vuoto (0 byte)");
            return;
          }
          const kb = Math.max(1, Math.round(blob.size / 1024));
          btn.textContent = `⏳ Invio (${kb} KB)…`;
          statusEl.textContent = `Invio (${kb} KB, ${finalMime})…`;

          const fetchPromise = fetch("/api/v1/capture/audio", {
            method: "POST",
            credentials: "same-origin",
            headers: {
              "Content-Type": finalMime,
              "X-Audio-Mime": finalMime,
              "X-MorningAI-CSRF": "1",
            },
            body: blob,
          });
          btn.textContent = "⏳ Trascrizione…";
          statusEl.textContent = `Trascrizione in corso (${kb} KB)…`;

          const resp = await fetchPromise;
          const data = await resp.json().catch(() => ({ ok: false, error: `Risposta non valida (HTTP ${resp.status})` }));
          if (!resp.ok || !data.ok) {
            const errMsg = `Errore HTTP ${resp.status}: ${data.error || data.message || "trascrizione fallita"}`;
            statusEl.textContent = errMsg;
            toast(errMsg, 4000);
            return;
          }
          const txt = (data.text || data.transcript || "").trim();
          if (txt) {
            $("capText").value = ($("capText").value ? $("capText").value + "\n" : "") + txt;
            statusEl.textContent = `Trascritto in ${data.duration_sec || "?"}s — controlla e scegli se salvare o smistare subito.`;
            toast("Audio trascritto");
          } else {
            statusEl.textContent = data.error || "Nessuna parola rilevata nell'audio.";
            toast("Nessuna parola rilevata");
          }
        } catch (err) {
          const msg = `Errore invio/trascrizione: ${err.message || err}`;
          statusEl.textContent = msg;
          toast(msg, 4000);
        } finally {
          btn.disabled = false;
          btn.textContent = "🎤 Registra vocale";
        }
      };

      mr.start(250);
      btn.classList.add("recording");
      btn.textContent = "⏹ Ferma registrazione";
      statusEl.textContent = "Registrazione in corso… premi di nuovo per fermare.";
    } catch (err) {
      const msg = `Permesso microfono negato o errore: ${err.message || err}`;
      statusEl.textContent = msg;
      toast(msg, 3500);
    }
  });

  function refreshPhone4BVisibility() {
    const pcfg = MorningPhone4B.getConfig();
    const enabled = !!pcfg.enabled && pcfg.mode === "phone_4b";
    $("phone4bBucketRow").classList.toggle("hidden", !enabled);
  }

  $("capSendBtn").addEventListener("click", async () => {
    const raw = $("capText").value.trim();
    if (!raw) return;
    const lane = $("capLane").value;
    const payload = { raw_text: raw, lane, ...state.draftMeta };
    try {
      const res = await api("/api/v1/capture", { method: "POST", body: JSON.stringify(payload) });
      toast(res.routed_pc_skip_4b ? "Salvato (link/testo lungo -> PC)" : "Salvato nel Secchio");
    } catch (_) {
      await MorningOffline.enqueue("capture", payload);
      toast("Salvato offline nel Secchio");
    }
    $("capText").value = "";
    $("p4bHint").textContent = "";
    state.draftMeta = {};
  });

  $("breadcrumbBtn").addEventListener("click", async () => {
    const text = $("capText").value.trim() || prompt("Dove eri rimasto? (1 riga)") || "";
    if (!text) return;
    const payload = { raw_text: text, is_breadcrumb: true, lane: "morning" };
    try {
      await api("/api/v1/capture", { method: "POST", body: JSON.stringify(payload) });
      toast("Briciola salvata");
      loadLatestBreadcrumb();
    } catch (_) {
      await MorningOffline.enqueue("capture", payload);
      toast("Briciola salvata offline");
    }
    $("capText").value = "";
  });

  $("p4bPreSortBtn").addEventListener("click", async () => {
    const txt = $("capText").value.trim();
    if (!txt) return;
    if (MorningPhone4B.shouldBypassPhone(txt)) {
      $("p4bHint").textContent = "Input con link o lungo: saltato 4B, andrà direttamente al PC.";
      return;
    }
    $("p4bHint").textContent = "Pre-smistamento 4B in corso…";
    const res = await MorningPhone4B.preSort(txt);
    if (!res) { $("p4bHint").textContent = "4B non raggiungibile — puoi salvare normalmente."; return; }
    state.draftMeta = {
      phone_pre_processed: true,
      draft_fragments: [{ bucket: res.bucket || "incerte_mistone", hook: res.hook || "" }],
      draft_tone: res.tone || "",
    };
    $("p4bHint").textContent = `Bozza 4B: ${res.bucket || "-"} (tono: ${res.tone || "-"})`;
  });

  $("p4bDevilBtn").addEventListener("click", async () => {
    const txt = $("capText").value.trim();
    if (!txt) return;
    $("p4bHint").textContent = "Generazione 2 domande-freno…";
    const out = await MorningPhone4B.devilAdvocate(txt);
    if (!out) { $("p4bHint").textContent = "4B non raggiungibile."; return; }
    state.draftMeta.devil_advocate_qa = { prompt: txt, questions: out };
    $("p4bHint").textContent = out;
  });

  // ------------------------------------------------------------------
  // Ricerca FTS5
  // ------------------------------------------------------------------
  async function runSearch() {
    const q = $("searchInput").value.trim();
    if (!q) return;
    try {
      const res = await api(`/api/v1/search?q=${encodeURIComponent(q)}`);
      const items = res.results || [];
      $("searchResults").innerHTML = items.length
        ? items.map((r) => `<div class="list-item"><strong>${esc(r.title)} <span class="badge">${esc(r.kind)}</span></strong><span class="muted">${esc(r.snippet || "")}</span></div>`).join("")
        : `<p class="muted">Nessun risultato per "${esc(q)}".</p>`;
    } catch (e) {
      $("searchResults").innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    }
  }
  $("searchBtn").addEventListener("click", runSearch);
  $("searchInput").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });

  // ------------------------------------------------------------------
  // Grafici SVG nativi leggeri (zero librerie)
  // ------------------------------------------------------------------
  function svgBarChart(title, entries, color) {
    const maxVal = Math.max(1, ...entries.map((e) => e[1]));
    const rows = entries.map(([label, val], idx) => {
      const y = idx * 24 + 4;
      const w = Math.max(2, Math.round((val / maxVal) * 140));
      return `
        <text x="0" y="${y + 12}" fill="#98a4b8" font-size="11">${esc(label)}</text>
        <rect x="112" y="${y}" width="${w}" height="14" rx="4" fill="${color}" opacity="0.88"/>
        <text x="${118 + w}" y="${y + 12}" fill="#f3f6fb" font-size="11">${val}</text>`;
    }).join("");
    const h = entries.length * 24 + 6;
    return `<div style="margin-bottom:10px;"><div class="muted" style="font-weight:600;margin-bottom:2px;">${esc(title)}</div><svg class="svg-chart" viewBox="0 0 280 ${h}">${rows}</svg></div>`;
  }

  function svgLlamaSpark(runs) {
    if (!runs || !runs.length) return `<div class="muted">Nessun run llama.cpp registrato.</div>`;
    const vals = runs.map((r) => Number(r.decode_tps || 0));
    const maxV = Math.max(1, ...vals);
    const step = vals.length > 1 ? 240 / (vals.length - 1) : 0;
    const pts = vals.map((v, i) => `${10 + i * step},${44 - Math.round((v / maxV) * 32)}`).join(" ");
    const latest = vals[vals.length - 1].toFixed(1);
    return `<div style="margin-top:6px;"><div class="muted" style="font-weight:600;">llama.cpp decode t/s (ultimo: ${latest})</div><svg class="svg-chart" viewBox="0 0 280 54"><polyline fill="none" stroke="#34d399" stroke-width="2.5" points="${pts}"/></svg></div>`;
  }

  // ------------------------------------------------------------------
  // Notizie (pool settimanale 30-40)
  // ------------------------------------------------------------------
  let _newsSyncRunning = false;
  async function _maybeAutoSyncNews(forceIfEmpty = false) {
    if (_newsSyncRunning) return;
    const statusEl = $("newsSyncStatus");
    const lastTs = Number(localStorage.getItem("mai_news_last_sync_ts") || "0");
    const stale = (Date.now() - lastTs) > 15 * 60 * 1000;
    if (!forceIfEmpty && !stale) {
      if (statusEl && lastTs > 0) {
        const d = new Date(lastTs);
        statusEl.textContent = `Sincronizzato alle ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      }
      return;
    }
    _newsSyncRunning = true;
    try {
      await api("/api/v1/sync", { method: "POST", timeoutMs: 2500, body: JSON.stringify({ events: [] }) });
      const now = Date.now();
      localStorage.setItem("mai_news_last_sync_ts", String(now));
      if (statusEl) {
        const d = new Date(now);
        statusEl.textContent = `Sincronizzato alle ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      }
    } catch (_) {
      if (statusEl) statusEl.textContent = "Modalità locale";
    } finally {
      _newsSyncRunning = false;
    }
  }

  let _newsViewMode = localStorage.getItem("mai_news_view_mode") || "llm";
  const _nvToggle = $("newsViewModeToggle");
  if (_nvToggle) {
    _nvToggle.textContent = _newsViewMode === "algo" ? "Algoritmo" : "LLM";
    _nvToggle.addEventListener("click", () => {
      _newsViewMode = _newsViewMode === "algo" ? "llm" : "algo";
      localStorage.setItem("mai_news_view_mode", _newsViewMode);
      _nvToggle.textContent = _newsViewMode === "algo" ? "Algoritmo" : "LLM";
      loadNews(state.newsFilter);
    });
  }

  const NEWS_PAGE_SIZE = 30;
  let _newsLoadedItems = [];
  let _newsOffset = 0;
  let _newsSubFilter = "";
  let _newsBottomTab = localStorage.getItem("mai_news_tab") || "oggi"; // "oggi" | "esplora" | "salvati"
  if (!["oggi", "esplora", "salvati"].includes(_newsBottomTab)) _newsBottomTab = "oggi";
  let _newsUndoTimer = null;

  function _newsToneIndex(str) {
    const s = String(str || "x");
    let h = 0;
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return h % 4;
  }

  function _fmtNewsRelTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    const diffMin = Math.max(0, Math.round((Date.now() - d.getTime()) / 60000));
    if (diffMin < 1) return "ora";
    if (diffMin < 60) return `${diffMin} min fa`;
    const diffH = Math.round(diffMin / 60);
    if (diffH < 24) return `${diffH} ${diffH === 1 ? "ora" : "ore"} fa`;
    const diffD = Math.round(diffH / 24);
    if (diffD < 7) return `${diffD} ${diffD === 1 ? "giorno" : "giorni"} fa`;
    return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
  }

  function _setNewsBottomTab(tab) {
    if (!["oggi", "esplora", "salvati"].includes(tab)) tab = "oggi";
    _newsBottomTab = tab;
    try { localStorage.setItem("mai_news_tab", tab); } catch (_) {}
    const titleEl = $("newsPageTitle");
    if (titleEl) {
      titleEl.textContent = tab === "esplora" ? "Esplora" : (tab === "salvati" ? "Salvati" : "Oggi");
    }
    document.querySelectorAll("[data-news-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.newsTab === tab);
    });
    const expPane = $("newsExplorePane");
    const listPane = $("newsListPane");
    if (expPane) expPane.classList.toggle("hidden", tab !== "esplora");
    if (listPane) listPane.classList.toggle("hidden", tab === "esplora");
    if (tab === "salvati") {
      loadNews("saved", false, false);
    } else if (tab === "oggi") {
      const f = (state.newsFilter === "saved") ? "unread" : (state.newsFilter || "unread");
      loadNews(f, false, false);
    }
  }

  function _plainNewsPreview(raw) {
    return String(raw || "")
      .replace(/<[^>]*>/g, " ")
      .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/[`*_>#~]+/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function _fmtNewsShortTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    const now = new Date();
    if (d.toDateString() === now.toDateString()) {
      return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    }
    return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
  }

  function _showNewsUndoToast(id, title) {
    const prev = document.getElementById("nfUndoToast");
    if (prev) prev.remove();
    if (_newsUndoTimer) { clearTimeout(_newsUndoTimer); _newsUndoTimer = null; }
    const el = document.createElement("div");
    el.id = "nfUndoToast";
    el.className = "nf-undo-toast";
    el.innerHTML = `<span>Scartata</span><button type="button" class="nf-undo-btn" id="nfUndoBtn">Annulla</button>`;
    document.body.appendChild(el);
    const btn = el.querySelector("#nfUndoBtn");
    if (btn) {
      btn.addEventListener("click", async () => {
        if (_newsUndoTimer) { clearTimeout(_newsUndoTimer); _newsUndoTimer = null; }
        el.remove();
        try {
          await api(`/api/v1/news/${encodeURIComponent(id)}/action`, {
            method: "POST",
            body: JSON.stringify({ status: "unread" }),
          });
          toast("Ripristinata");
          loadNews(state.newsFilter, false, false);
        } catch (err) {
          toast(`Errore ripristino: ${err.message || err}`);
        }
      });
    }
    _newsUndoTimer = setTimeout(() => {
      el.remove();
      _newsUndoTimer = null;
    }, 3200);
  }

  function _openNewsQuickSheet(n) {
    if (!n || !window.AppHubSheet) return;
    window.AppHubSheet.open({
      title: stripHtml(n.title || "Notizia"),
      subtitle: `${n.source || ""}${_fmtNewsShortTime(n.created_at) ? ` · ${_fmtNewsShortTime(n.created_at)}` : ""}`,
      contentHtml: `
        <div style="display:grid;gap:8px;">
          <button type="button" class="btn sm primary block" id="nqUsePiatto">★ Usa per oggi → Piatto</button>
          <button type="button" class="btn sm block" id="nqUseContorno">★ Usa per oggi → Contorno</button>
          <button type="button" class="btn sm block" id="nqAnalyzeLlm">Analizza con LLM</button>
          <button type="button" class="btn sm block" id="nqArchiveLib">Archivia in Libreria</button>
          <button type="button" class="btn sm ghost block" id="nqMarkRead">Segna come letta</button>
        </div>`,
      onMount: () => {
        const up = $("nqUsePiatto");
        if (up) up.onclick = async () => {
          window.AppHubSheet.close();
          await api(`/api/v1/news/${encodeURIComponent(n.id)}/action`, { method: "POST", body: JSON.stringify({ today_slot: "piatto" }) });
          toast("Impostata come Piatto principale");
          loadNews(state.newsFilter, false, false);
        };
        const uc = $("nqUseContorno");
        if (uc) uc.onclick = async () => {
          window.AppHubSheet.close();
          await api(`/api/v1/news/${encodeURIComponent(n.id)}/action`, { method: "POST", body: JSON.stringify({ today_slot: "contorno" }) });
          toast("Impostata come Contorno");
          loadNews(state.newsFilter, false, false);
        };
        const al = $("nqAnalyzeLlm");
        if (al) al.onclick = async () => {
          window.AppHubSheet.close();
          openNewsDetail(n.id);
        };
        const ar = $("nqArchiveLib");
        if (ar) ar.onclick = async () => {
          window.AppHubSheet.close();
          try {
            const res = await api(`/api/v1/news/${encodeURIComponent(n.id)}/action`, {
              method: "POST",
              body: JSON.stringify({ status: "saved" }),
            });
            if (res && res.ok) {
              toast("Salvata in MorningAI → Libreria");
              loadNews(state.newsFilter, false, false);
            } else {
              toast(`Errore salvataggio: ${(res && res.error) || "risposta non valida"}`);
            }
          } catch (err) {
            toast(`Errore archiviazione: ${err.message || err}`);
          }
        };
        const mr = $("nqMarkRead");
        if (mr) mr.onclick = async () => {
          window.AppHubSheet.close();
          try {
            await api(`/api/v1/news/${encodeURIComponent(n.id)}/action`, {
              method: "POST",
              body: JSON.stringify({ status: "read" }),
            });
            toast("Segnata come letta");
            loadNews(state.newsFilter, false, false);
          } catch (err) {
            toast(`Errore: ${err.message || err}`);
          }
        };
      },
    });
  }

  function _renderNewsCardHtml(n) {
    const tLabel = _fmtNewsRelTime(n.created_at) || _fmtNewsShortTime(n.created_at);
    const slotTxt = n.today_slot === "piatto" ? "★ Piatto" : (n.today_slot === "contorno" ? "★ Contorno" : "");
    const imgUrl = String(n.image_url || n.thumbnail || "").trim();
    const validThumb = imgUrl && (/^https?:\/\//i.test(imgUrl) || imgUrl.startsWith("/"));
    const toneIdx = _newsToneIndex(n.source || n.id);
    const metaParts = [esc(n.source || "Feed")];
    if (tLabel) metaParts.push(esc(tLabel));
    return `
      <div class="nf-item-wrap" data-nf-id="${esc(n.id)}">
        <div class="nf-curtain-bg is-archive">Archivia</div>
        <div class="nf-curtain-bg is-discard">Scarta</div>
        <div class="nf-row nf-row-v2" data-open-news="${esc(n.id)}" role="button" tabindex="0">
          <div class="nf-thumb-box nf-tone-${toneIdx}">
            ${validThumb ? `<img class="nf-thumb-img" src="${esc(imgUrl)}" alt="" loading="lazy" onerror="this.remove()">` : ""}
          </div>
          <div class="nf-row-body">
            <div class="nf-row-meta">
              <span class="nf-meta-accent">${metaParts.join(" · ")}</span>
              ${slotTxt ? `<span class="nf-row-badge is-today">${slotTxt}</span>` : ""}
            </div>
            <h3 class="nf-row-title-v2">${esc(stripHtml(n.title || ""))}</h3>
          </div>
        </div>
      </div>`;
  }

  function _bindNewsRowGestures(listEl, itemsById) {
    listEl.querySelectorAll(".nf-item-wrap").forEach((wrap) => {
      const id = wrap.dataset.nfId;
      const item = itemsById.get(id);
      const row = wrap.querySelector(".nf-row");
      const arcBg = wrap.querySelector(".nf-curtain-bg.is-archive");
      const disBg = wrap.querySelector(".nf-curtain-bg.is-discard");
      if (!row || !item) return;

      let startX = 0, startY = 0, dx = 0, dragging = false, decided = false, moved = false;
      let pressTimer = null, longPressed = false;
      const clearPress = () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } };

      const commitSwipe = async (dir) => {
        wrap.style.maxHeight = `${wrap.offsetHeight}px`;
        row.style.transform = `translateX(${dir === "right" ? "110%" : "-110%"})`;
        wrap.classList.add("is-removing");
        try {
          if (dir === "left") {
            const res = await api(`/api/v1/news/${encodeURIComponent(id)}/action`, {
              method: "POST",
              body: JSON.stringify({ status: "discarded" }),
            });
            if (!res || !res.ok) throw new Error((res && res.error) || "Errore scarto");
            _showNewsUndoToast(id, item.title);
          } else {
            const res = await api(`/api/v1/news/${encodeURIComponent(id)}/action`, {
              method: "POST",
              body: JSON.stringify({ status: "saved" }),
            });
            if (!res || !res.ok) throw new Error((res && res.error) || "Errore archiviazione");
            toast("Salvata in MorningAI → Libreria");
          }
          setTimeout(() => { wrap.remove(); }, 250);
        } catch (err) {
          wrap.classList.remove("is-removing");
          row.style.transform = "";
          if (arcBg) arcBg.style.opacity = "0";
          if (disBg) disBg.style.opacity = "0";
          toast(`Errore: ${err.message || err}`);
        }
      };

      row.addEventListener("touchstart", (e) => {
        if (e.target.closest("[data-nf-more]")) return;
        const t = e.touches && e.touches[0];
        if (!t) return;
        startX = t.clientX;
        startY = t.clientY;
        dx = 0;
        dragging = true;
        decided = false;
        moved = false;
        longPressed = false;
        row.classList.add("is-dragging");
        pressTimer = setTimeout(() => {
          if (!moved) {
            longPressed = true;
            dragging = false;
            row.classList.remove("is-dragging");
            _openNewsQuickSheet(item);
          }
        }, 500);
      }, { passive: true });

      row.addEventListener("touchmove", (e) => {
        if (!dragging) return;
        const t = e.touches && e.touches[0];
        if (!t) return;
        const cx = t.clientX - startX;
        const cy = t.clientY - startY;
        if (!decided) {
          if (Math.abs(cx) > 10 || Math.abs(cy) > 10) {
            moved = true;
            clearPress();
            if (Math.abs(cy) > Math.abs(cx)) {
              dragging = false;
              row.classList.remove("is-dragging");
              return;
            }
            decided = true;
          } else {
            return;
          }
        }
        dx = cx;
        row.style.transform = `translateX(${dx}px)`;
        const ratio = Math.min(1, Math.abs(dx) / 84);
        if (dx > 0) {
          if (arcBg) arcBg.style.opacity = String(ratio);
          if (disBg) disBg.style.opacity = "0";
        } else {
          if (disBg) disBg.style.opacity = String(ratio);
          if (arcBg) arcBg.style.opacity = "0";
        }
      }, { passive: true });

      const endTouch = () => {
        clearPress();
        if (!dragging) return;
        dragging = false;
        row.classList.remove("is-dragging");
        if (Math.abs(dx) > 84) {
          commitSwipe(dx > 0 ? "right" : "left");
        } else {
          row.style.transform = "";
          if (arcBg) arcBg.style.opacity = "0";
          if (disBg) disBg.style.opacity = "0";
        }
      };
      row.addEventListener("touchend", endTouch, { passive: true });
      row.addEventListener("touchcancel", endTouch, { passive: true });

      row.addEventListener("click", (e) => {
        if (e.target.closest("[data-nf-more]")) return;
        if (longPressed || Math.abs(dx) > 12) return;
        openNewsDetail(id);
      });

      const moreBtn = row.querySelector("[data-nf-more]");
      if (moreBtn) {
        moreBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          _openNewsQuickSheet(item);
        });
      }
    });
  }

  function _renderNewsListItems(res, remaining) {
    const listEl = $("newsList");
    if (!listEl) return;
    const dynWrap = $("newsDynChips");
    if (dynWrap) {
      const counts = new Map();
      _newsLoadedItems.forEach((n) => {
        const src = String(n.source || "").trim();
        if (src) {
          const cur = counts.get(`src:${src}`) || { key: `src:${src}`, label: src, count: 0 };
          cur.count += 1;
          counts.set(`src:${src}`, cur);
        }
        const tg = String(n.group_tag || "").trim();
        if (tg && tg.toLowerCase() === "paper") {
          const cur = counts.get("tag:paper") || { key: "tag:paper", label: "Paper", count: 0 };
          cur.count += 1;
          counts.set("tag:paper", cur);
        }
      });
      const rows = [...counts.values()].sort((a, b) => b.count - a.count);
      dynWrap.innerHTML = rows.length
        ? rows.map((c) =>
            `<button type="button" class="nf-explore-row ${_newsSubFilter === c.key ? "active" : ""}" data-nf-sub="${esc(c.key)}"><span>${esc(c.label)}</span><span style="color:var(--nf-muted);font-size:12.5px;font-variant-numeric:tabular-nums;">${c.count}</span></button>`
          ).join("")
        : `<div class="muted" style="padding:12px 0;font-size:13px;">Nessuna fonte nel filtro corrente.</div>`;
      dynWrap.querySelectorAll("[data-nf-sub]").forEach((b) => {
        b.addEventListener("click", () => {
          const k = b.dataset.nfSub;
          _newsSubFilter = (_newsSubFilter === k) ? "" : k;
          _renderNewsListItems(res, remaining);
          if (_newsBottomTab === "esplora") {
            _newsBottomTab = "oggi";
            const titleEl = $("newsPageTitle");
            if (titleEl) titleEl.textContent = _newsSubFilter ? _newsSubFilter.replace(/^(src|tag):/, "") : "Oggi";
            document.querySelectorAll("[data-news-tab]").forEach((tb) => tb.classList.toggle("active", tb.dataset.newsTab === "oggi"));
            const expPane = $("newsExplorePane");
            const listPane = $("newsListPane");
            if (expPane) expPane.classList.add("hidden");
            if (listPane) listPane.classList.remove("hidden");
          }
        });
      });
    }
    const visible = _newsSubFilter
      ? _newsLoadedItems.filter((n) => {
          if (_newsSubFilter.startsWith("src:")) return String(n.source || "").trim() === _newsSubFilter.slice(4);
          if (_newsSubFilter === "tag:paper") return String(n.group_tag || "").trim().toLowerCase() === "paper";
          return true;
        })
      : _newsLoadedItems;
    const moreBtnHtml = (res && res.has_more && remaining > 0 && !_newsSubFilter)
      ? `<div style="padding:14px 16px;"><button id="newsLoadMoreBtn" type="button" class="btn block">Carica altre (${remaining})</button></div>`
      : "";
    const emptyMsg = state.newsFilter === "saved"
      ? "Nessun articolo salvato in Archivio."
      : "Nessuna notizia in questo filtro.";
    listEl.innerHTML = visible.length
      ? visible.map(_renderNewsCardHtml).join("") + moreBtnHtml
      : `<div class="nf-empty">${emptyMsg}</div>`;

    const itemsById = new Map(visible.map((n) => [n.id, n]));
    _bindNewsRowGestures(listEl, itemsById);

    const loadMoreBtn = $("newsLoadMoreBtn");
    if (loadMoreBtn) {
      loadMoreBtn.addEventListener("click", () => {
        loadMoreBtn.disabled = true;
        loadMoreBtn.textContent = "Caricamento…";
        loadNews(state.newsFilter, false, true);
      });
    }
  }

  async function loadNews(filter = "unread", restoreScroll = false, append = false) {
    state.newsFilter = filter;
    localStorage.setItem("mai_news_filter", filter);
    if (!append) _newsSubFilter = "";
    document.querySelectorAll("#newsTabs [data-news-filter]").forEach((t) => t.classList.toggle("active", t.dataset.newsFilter === filter));
    if (!append) {
      _newsOffset = 0;
      _newsLoadedItems = [];
      _maybeAutoSyncNews(false);
      if (typeof _syncNewsLlmTargetUI === "function") _syncNewsLlmTargetUI();
    }
    try {
      const res = await api(
        `/api/v1/news?filter=${encodeURIComponent(filter)}&limit=${NEWS_PAGE_SIZE}&offset=${_newsOffset}&_t=${Date.now()}`,
        { cache: "no-store", timeoutMs: 12000, noCircuitBreak: true }
      );
      if (!append && filter === "unread" && (!res.items || !res.items.length) && Number(res.total_count || 0) > 0) {
        return loadNews("all", restoreScroll, false);
      }
      const unreadCnt = Math.max(0, Number(res.total_count || 0) - Number(res.seen_count || 0));
      const pendCnt = Number(res.pending_count || 0);
      $("newsCounter").textContent = `${unreadCnt} non lette`;
      const pBar = $("newsPendingBar");
      const pBtn = $("summarizePendingBtn");
      if (pBar && pBtn) {
        pBar.classList.toggle("hidden", pendCnt <= 0);
        pBtn.textContent = `Sintetizza in coda (${pendCnt})`;
      }
      const pageItems = res.items || [];
      _newsLoadedItems = append ? _newsLoadedItems.concat(pageItems) : pageItems;
      _newsOffset = _newsLoadedItems.length;
      const totalFiltered = Number(res.total != null ? res.total : _newsLoadedItems.length);
      const remaining = Math.max(0, totalFiltered - _newsLoadedItems.length);
      _renderNewsListItems(res, remaining);

      if (restoreScroll) {
        const y = Number(localStorage.getItem("mai_news_scroll") || "0");
        if (y > 0) setTimeout(() => window.scrollTo(0, y), 50);
      }
    } catch (e) {
      $("newsList").innerHTML = `<div class="nf-empty"><div style="margin-bottom:10px;">Errore caricamento notizie: ${esc(e.message || String(e))}</div><button id="newsRetryBtn" type="button" class="btn sm primary">Riprova</button></div>`;
      const rb = $("newsRetryBtn");
      if (rb) rb.addEventListener("click", () => loadNews(state.newsFilter, false, false));
    }
  }

  const _fmtMMSS = (sec) => {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  };
  let _activeJobList = [];
  let _activeJobSyncAt = 0;
  function _renderActiveJobBanner() {
    const el = $("activeJobBanner");
    const tx = $("activeJobText");
    if (!el || !tx) return;
    if (!_activeJobList.length) {
      el.classList.add("hidden");
      return;
    }
    const j = _activeJobList[0];
    const extra = Math.max(0, Math.floor((Date.now() - _activeJobSyncAt) / 1000));
    const totalSec = (Number(j.elapsed_sec) || 0) + extra;
    tx.textContent = `⚙ ${j.label || "Elaborazione LLM"} in corso · ${_fmtMMSS(totalSec)}${_activeJobList.length > 1 ? ` (+${_activeJobList.length - 1})` : ""}`;
    el.classList.remove("hidden");
  }
  async function _pollActiveJobs() {
    try {
      const r = await api(`/api/v1/jobs/active?_t=${Date.now()}`, { cache: "no-store", timeoutMs: 3000 });
      _activeJobList = Array.isArray(r.active_jobs) ? r.active_jobs : [];
      _activeJobSyncAt = Date.now();
    } catch (_) {
      _activeJobList = [];
    }
    _renderActiveJobBanner();
  }
  function _openUpdateBottomSheet(info) {
    if (!info || !info.latest_for_channel || document.getElementById("updateBottomSheetBackdrop")) return;
    const lat = info.latest_for_channel;
    const cur = info.current || {};
    const hl = Array.isArray(lat.highlights) && lat.highlights.length ? lat.highlights.slice(0, 4) : (lat.notes_short ? [lat.notes_short] : []);
    const bd = document.createElement("div");
    bd.id = "updateBottomSheetBackdrop";
    bd.className = "update-bs-backdrop";
    bd.innerHTML = `
      <div class="update-bs" role="dialog" aria-label="Aggiornamento disponibile">
        <div class="update-bs-handle"></div>
        <div style="font-size:15px;font-weight:700;">Nuova versione ${esc(lat.version)} · ${esc(lat.channel_label || lat.channel)}</div>
        <div class="muted" style="font-size:12px;margin-top:2px;">Attuale: ${esc(cur.version || "—")}</div>
        ${hl.length ? `<ul style="margin:10px 0;padding-left:18px;font-size:12.5px;line-height:1.45;">${hl.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>` : ""}
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;">
          <button type="button" class="btn sm primary" id="bsUpdNow" style="flex:1;">Aggiorna ora</button>
          <button type="button" class="btn sm" id="bsUpdAll">Vedi tutte le versioni</button>
          <button type="button" class="btn sm ghost" id="bsUpdLater">Più tardi</button>
        </div>
      </div>`;
    document.body.appendChild(bd);
    const closeBs = () => bd.remove();
    bd.addEventListener("click", (e) => { if (e.target === bd) closeBs(); });
    $("bsUpdLater").addEventListener("click", () => {
      sessionStorage.setItem("apphub_upd_dismissed", String(lat.version));
      closeBs();
    });
    $("bsUpdAll").addEventListener("click", () => {
      closeBs();
      openGlobalSettings();
    });
    $("bsUpdNow").addEventListener("click", async () => {
      const b = $("bsUpdNow");
      const origLabel = b.textContent;
      b.disabled = true;
      b.textContent = "Installazione…";
      let ok = false;
      try {
        const ar = await api("/api/v1/updates/apply", { method: "POST", body: JSON.stringify({ tag: lat.tag, confirmed: true }) });
        if (ar && ar.ok) {
          ok = true;
          toast(`Installata ${lat.version}. Riavvia per applicare.`);
        } else {
          toast((ar && ar.error) || "Errore aggiornamento");
        }
      } catch (err) {
        toast(`Errore: ${err.message || err}`);
      } finally {
        b.disabled = false;
        b.textContent = origLabel;
        if (ok) closeBs();
      }
    });
  }

  async function _checkUpdatesOnStartup() {
    if (navigator.onLine === false) return;
    try {
      const last = Number(localStorage.getItem("apphub_upd_check_ts") || "0");
      if (Date.now() - last < 6 * 3600 * 1000) return;
      localStorage.setItem("apphub_upd_check_ts", String(Date.now()));
      const r = await api(`/api/v1/updates/check?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true, timeoutMs: 10000 });
      if (r && r.update_available && r.latest_for_channel) {
        if (sessionStorage.getItem("apphub_upd_dismissed") !== String(r.latest_for_channel.version)) {
          _openUpdateBottomSheet(r);
        }
      }
    } catch (_) {}
  }
  // AppHubSheet riutilizzabile (Bottom Sheet mobile / Drawer desktop)
  let _activeSheetCleanup = null;
  function _closeAppHubSheet() {
    if (_activeSheetCleanup) {
      const fn = _activeSheetCleanup;
      _activeSheetCleanup = null;
      fn();
    }
  }
  window.AppHubSheet = {
    close: _closeAppHubSheet,
    open({ title = "", subtitle = "", contentHtml = "", html = "", actions = [], onClose = null, onMount = null, dismissible = true, sheetClass = "" } = {}) {
      _closeAppHubSheet();
      const bodyMarkup = contentHtml || html || "";
      const bd = document.createElement("div");
      bd.className = `ah-sheet-backdrop${sheetClass ? ` ${sheetClass}` : ""}`;
      const sheet = document.createElement("div");
      sheet.className = "ah-sheet";
      sheet.setAttribute("role", "dialog");
      sheet.innerHTML = `
        <div class="ah-sheet-handle"></div>
        ${title ? `<div style="font-size:15px;font-weight:700;">${esc(title)}</div>` : ""}
        ${subtitle ? `<div class="muted" style="font-size:12px;margin-top:2px;">${esc(subtitle)}</div>` : ""}
        <div class="ah-sheet-body" style="margin-top:10px;">${bodyMarkup}</div>
        <div class="ah-sheet-actions" style="display:grid;gap:6px;margin-top:12px;"></div>`;
      const actBox = sheet.querySelector(".ah-sheet-actions");
      actions.forEach((a) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = a.className || "btn sm";
        btn.textContent = a.label || "OK";
        btn.addEventListener("click", () => { if (a.onClick) a.onClick(); });
        actBox.appendChild(btn);
      });
      bd.appendChild(sheet);
      document.body.appendChild(bd);
      if (typeof onMount === "function") {
        try { onMount(sheet); } catch (e) { console.error("[AppHubSheet] onMount error:", e); }
      }
      requestAnimationFrame(() => bd.classList.add("open"));

      let unregEsc = () => {};
      const cleanup = () => {
        unregEsc();
        bd.classList.remove("open");
        setTimeout(() => bd.remove(), 180);
        if (typeof onClose === "function") onClose();
      };
      _activeSheetCleanup = cleanup;
      if (dismissible) {
        bd.addEventListener("click", (e) => { if (e.target === bd) _closeAppHubSheet(); });
        if (window.AppHubPlatform) unregEsc = window.AppHubPlatform.registerEscapeHandler(_closeAppHubSheet);
        let sy = 0;
        sheet.addEventListener("touchstart", (e) => { sy = e.touches[0].clientY; }, { passive: true });
        sheet.addEventListener("touchmove", (e) => {
          const dy = e.touches[0].clientY - sy;
          if (dy > 0 && sheet.scrollTop <= 0) sheet.style.transform = `translateY(${dy}px)`;
        }, { passive: true });
        sheet.addEventListener("touchend", (e) => {
          const dy = (e.changedTouches[0] ? e.changedTouches[0].clientY : sy) - sy;
          sheet.style.transform = "";
          if (dy > 90 && sheet.scrollTop <= 0) _closeAppHubSheet();
        }, { passive: true });
      }
    },
  };

  function _applyUxPrefs(pr) {
    const mode = pr && pr.ui_mode === "expert" ? "expert" : "basic";
    const dbgOn = Boolean(mode === "expert" && pr && pr.debug_mode);
    document.body.classList.toggle("ui-basic", mode === "basic");
    document.body.classList.toggle("ui-expert", mode === "expert");
    const wb = $("debugWrenchBtn");
    if (wb) {
      wb.classList.toggle("hidden", !dbgOn);
      wb.style.display = dbgOn ? "inline-flex" : "none";
    }
    try {
      localStorage.setItem("apphub_ux_prefs", JSON.stringify({ ui_mode: mode, debug_mode: dbgOn, haptics_enabled: Boolean(pr && pr.haptics_enabled) }));
      localStorage.setItem("apphub_haptics", (pr && pr.haptics_enabled) ? "1" : "0");
    } catch (_) {}
  }
  api(`/api/v1/preferences?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true }).then(_applyUxPrefs).catch(() => _applyUxPrefs({ ui_mode: "basic", debug_mode: false }));

  const _dbgBtn = $("debugWrenchBtn");
  if (_dbgBtn) {
    _dbgBtn.addEventListener("click", async () => {
      window.AppHubSheet.open({
        title: "Diagnostica Debug",
        subtitle: "Caricamento snapshot in corso…",
        contentHtml: `<div class="muted" style="font-size:12px;">Interrogo /api/v1/debug/snapshot…</div>`,
        actions: [{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }],
      });
      try {
        const snap = await api(`/api/v1/debug/snapshot?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true });
        const portsHtml = Object.entries(snap.ports || {}).map(([p, ok]) => `<span class="badge ${ok ? "ok" : ""}" style="margin-right:4px;">:${p} ${ok ? "ON" : "OFF"}</span>`).join("");
        const logsHtml = (snap.log_tail || []).length
          ? `<pre style="margin:6px 0 0;padding:8px;border:1px solid var(--line);border-radius:6px;font-size:10.5px;max-height:180px;overflow:auto;white-space:pre-wrap;">${esc((snap.log_tail || []).join("\n"))}</pre>`
          : `<div class="muted" style="font-size:11.5px;margin-top:6px;">Nessuna riga recente in urgent_worker.log.</div>`;
        const tt = window._focusTimeTravel || "real";
        const ttHtml = `
          <div style="margin-top:10px;border-top:1px solid var(--line);padding-top:8px;">
            <div class="muted" style="font-size:10.5px;font-weight:700;text-transform:uppercase;margin-bottom:5px;">Time-Travel Focus (solo anteprima UI)</div>
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              ${[["real", "Ora reale"], ["morning", "Mattina"], ["afternoon", "Pomeriggio"], ["evening", "Sera"]].map(([k, l]) => `<button type="button" class="btn sm ${tt === k ? "primary" : ""}" data-tt-band="${k}">${l}</button>`).join("")}
            </div>
          </div>`;
        window.AppHubSheet.open({
          title: "Diagnostica Debug",
          subtitle: `${snap.display_label || snap.version} · ${snap.runtime_role} · Schema ${snap.schema_version}`,
          contentHtml: `
            <div style="font-size:12px;margin-bottom:6px;"><strong>RAM:</strong> ${snap.ram && snap.ram.free_gb != null ? `${snap.ram.free_gb} / ${snap.ram.total_gb} GB` : "n/d"}</div>
            <div style="margin-bottom:6px;">${portsHtml}</div>
            <div style="font-size:11.5px;" class="muted">Fetch algo: ${esc(snap.algo_fetch && snap.algo_fetch.status || "idle")} · Upgrade LLM: ${esc(snap.algo_upgrade && snap.algo_upgrade.status || "idle")}</div>
            ${ttHtml}
            ${logsHtml}`,
          actions: [
            { label: "Copia snapshot", className: "btn sm primary block", onClick: () => { navigator.clipboard && navigator.clipboard.writeText(JSON.stringify(snap, null, 2)); toast("Snapshot copiato"); } },
            { label: "Ricarica app (no cache)", className: "btn sm block", onClick: () => { location.reload(); } },
            { label: "Apri Impostazioni → Versione", className: "btn sm ghost block", onClick: () => { window.AppHubSheet.close(); openGlobalSettings(); } },
          ],
        });
        document.querySelectorAll("[data-tt-band]").forEach((tb) => {
          tb.addEventListener("click", () => {
            window._focusTimeTravel = tb.dataset.ttBand;
            if (typeof window.renderFocusView === "function") window.renderFocusView(window._focusTimeTravel);
            window.AppHubSheet.close();
            toast(`Anteprima Focus: ${tb.textContent}`);
          });
        });
      } catch (err) {
        window.AppHubSheet.open({
          title: "Diagnostica Debug",
          subtitle: "Errore snapshot",
          contentHtml: `<div style="font-size:12px;">${esc(err.message || String(err))}</div>`,
          actions: [{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }],
        });
      }
    });
  }

  // Pillola GPS (Goal -> Plan -> System)
  let _gpsPlan = null;
  async function _refreshGpsPill(probe = false) {
    const pill = $("gpsPillBtn");
    if (!pill) return null;
    if (navigator.onLine === false) {
      pill.textContent = "⚡ Offline · Algo";
      return null;
    }
    try {
      const r = await api(`/api/v1/gps/status?probe=${probe ? 1 : 0}&_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true, timeoutMs: 5000 });
      _gpsPlan = r;
      pill.textContent = r.pill_label || "🎯 Auto";
      return r;
    } catch (_) {
      pill.textContent = "⚡ Offline · Algo";
      return null;
    }
  }
  async function _openGpsSheet(probeFirst = false) {
    const plan = (probeFirst ? await _refreshGpsPill(true) : (_gpsPlan || await _refreshGpsPill(false))) || {
      goal: "balanced",
      override: "none",
      runtime_role: "pc_host",
      explanation_it: "Offline o server non raggiungibile: fallback automatico su Algoritmo locale.",
      fallback_chain_label: "Algoritmo",
      pill_label: "⚡ Offline · Algo",
      pc_sync_configured: false,
      free_ram_gb: null,
    };
    const isExp = document.body.classList.contains("ui-expert");
    const goalBtn = (g, icon, lbl) => `<button type="button" class="gps-goal-card ${plan.goal === g ? "active" : ""}" data-gps-goal="${g}"><div style="font-size:16px;">${icon}</div><div>${lbl}</div></button>`;
    const html = `
      <div style="font-size:10.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Goal</div>
      <div class="gps-goal-grid">
        ${goalBtn("fast", "⚡", "Veloce")}
        ${goalBtn("balanced", "🎯", "Bilanciato")}
        ${goalBtn("quality", "✨", "Qualità")}
      </div>
      <div class="muted" style="font-size:11px;line-height:1.4;margin-top:8px;">
        <div><strong>Bilanciato:</strong> Veloce: usa il PC se acceso, altrimenti subito Algoritmo (zero attese sul telefono).</div>
        <div style="margin-top:2px;"><strong>Qualità:</strong> Massima resa: usa PC → altrimenti LLM del telefono → Algoritmo solo se entrambi falliscono.</div>
      </div>
      <div style="font-size:10.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin:12px 0 6px;">Plan</div>
      <div style="padding:9px 10px;border:1px solid var(--line);border-radius:10px;background:var(--surface,var(--bg-elevated));font-size:12px;line-height:1.45;">
        <div>${esc(plan.explanation_it || "")}</div>
        <div class="muted" style="font-size:11px;margin-top:4px;">Catena: <strong>${esc(plan.fallback_chain_label || "Algoritmo")}</strong> · Ambiente: ${plan.runtime_role === "android_termux" ? "Telefono" : "PC"}</div>
      </div>
      <div class="expert-only" style="margin-top:12px;border-top:1px solid var(--line);padding-top:10px;">
        <div style="font-size:10.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">System (Esperto)</div>
        <div style="display:flex;gap:6px;align-items:center;margin-bottom:6px;">
          <select id="gpsOverrideSel" style="flex:1;">
            <option value="none" ${plan.override === "none" ? "selected" : ""}>Automatico (dal Goal)</option>
            <option value="algo_only" ${plan.override === "algo_only" ? "selected" : ""}>Solo Algoritmo</option>
            <option value="pc_local" ${plan.override === "pc_local" ? "selected" : ""}>PC Locale</option>
            <option value="android_phone" ${plan.override === "android_phone" ? "selected" : ""}>Telefono (Termux)</option>
          </select>
          <button type="button" class="btn sm" id="gpsProbeBtn">↻ Verifica ora</button>
        </div>
        <div class="muted" style="font-size:11px;">RAM libera: ${plan.free_ram_gb != null ? `${plan.free_ram_gb} GB` : "n/d"} · PC Sync: ${plan.pc_sync_configured ? "configurato" : "no"}</div>
      </div>`;
    window.AppHubSheet.open({
      title: "Motore GPS",
      subtitle: plan.pill_label || "Goal → Plan → System",
      contentHtml: html,
      actions: [{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }],
    });
    document.querySelectorAll("[data-gps-goal]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          const nr = await api("/api/v1/gps/config", { method: "PATCH", body: JSON.stringify({ gps_goal: b.dataset.gpsGoal, gps_override: "none" }) });
          _gpsPlan = nr;
          if ($("gpsPillBtn")) $("gpsPillBtn").textContent = nr.pill_label || "🎯 Auto";
          if (window.AppHubPlatform) window.AppHubPlatform.triggerHaptic(12);
          _openGpsSheet(false);
        } catch (err) {
          toast(`Errore GPS: ${err.message || err}`);
        }
      });
    });
    if ($("gpsOverrideSel")) {
      $("gpsOverrideSel").addEventListener("change", async () => {
        try {
          const nr = await api("/api/v1/gps/config", { method: "PATCH", body: JSON.stringify({ gps_override: $("gpsOverrideSel").value }) });
          _gpsPlan = nr;
          if ($("gpsPillBtn")) $("gpsPillBtn").textContent = nr.pill_label || "🎯 Auto";
          _openGpsSheet(false);
        } catch (err) {
          toast(`Errore override: ${err.message || err}`);
        }
      });
    }
    if ($("gpsProbeBtn")) {
      $("gpsProbeBtn").addEventListener("click", () => _openGpsSheet(true));
    }
  }
  const _gpsPillEl = $("gpsPillBtn");
  if (_gpsPillEl) _gpsPillEl.addEventListener("click", () => _openGpsSheet(false));
  setTimeout(() => _refreshGpsPill(false), 600);

  // Stati UI standardizzati (collegati alla mascotte Focus)
  window.AppHubUIState = {
    loading(msg = "Caricamento…") {
      const cat = window.FocusMascot ? window.FocusMascot.render("working", { size: 32 }) : "";
      return `<div class="focus-card muted" style="text-align:center;font-size:12.5px;display:flex;flex-direction:column;align-items:center;gap:6px;" data-ui-state="loading">${cat}<span>${esc(msg)}</span></div>`;
    },
    empty(msg = "Niente qui per ora.") {
      const cat = window.FocusMascot ? window.FocusMascot.render("idle", { size: 34 }) : "";
      return `<div class="focus-card muted" style="text-align:center;font-size:12.5px;display:flex;flex-direction:column;align-items:center;gap:6px;" data-ui-state="empty">${cat}<span>${esc(msg)}</span></div>`;
    },
    error(msg = "Qualcosa è andato storto.", retryId = "") {
      const cat = window.FocusMascot ? window.FocusMascot.render("offline", { size: 34 }) : "";
      return `<div class="focus-card" style="font-size:12.5px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:8px;" data-ui-state="error">${cat}<div>${esc(msg)}</div>${retryId ? `<button type="button" class="btn sm primary" id="${esc(retryId)}">Riprova</button>` : ""}</div>`;
    },
  };

  // Contratto unico header per plugin (titolo + subtitle + max 1 azione primaria + menu ⋮ + Studio ↗)
  window.renderPluginHeader = function ({ title = "", subtitle = "", backToHub = true, primaryAction = null, menuActions = [], studioUrl = "" } = {}) {
    const id = "ph_" + Math.random().toString(36).slice(2, 8);
    const wrap = document.createElement("div");
    wrap.className = "plugin-std-header";
    wrap.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;min-width:0;">
        ${backToHub ? `<button type="button" class="btn sm ghost" data-ph-back style="padding:3px 7px;">← Hub</button>` : ""}
        <div class="plugin-std-header-titles">
          <h2>${esc(title)}</h2>
          ${subtitle ? `<div class="muted">${esc(subtitle)}</div>` : ""}
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:6px;">
        ${studioUrl ? `<a class="btn sm ghost" href="${esc(studioUrl)}" style="text-decoration:none;">Studio ↗</a>` : ""}
        ${primaryAction ? `<button type="button" class="btn sm primary" id="${id}_p">${esc(primaryAction.label || "Azione")}</button>` : ""}
        ${(menuActions && menuActions.length) ? `<button type="button" class="btn sm ghost" id="${id}_m" style="padding:3px 8px;font-weight:700;">⋮</button>` : ""}
      </div>`;
    const backBtn = wrap.querySelector("[data-ph-back]");
    if (backBtn) backBtn.addEventListener("click", () => { if (typeof closeSubApp === "function") closeSubApp(); switchTab("hub", true); });
    const pBtn = wrap.querySelector(`#${id}_p`);
    if (pBtn && primaryAction && primaryAction.onClick) pBtn.addEventListener("click", primaryAction.onClick);
    const mBtn = wrap.querySelector(`#${id}_m`);
    if (mBtn) {
      mBtn.addEventListener("click", () => {
        window.AppHubSheet.open({
          title,
          subtitle: "Azioni secondarie",
          actions: menuActions.map((a) => ({
            label: a.label,
            className: a.danger ? "btn sm danger block" : "btn sm block",
            onClick: () => { window.AppHubSheet.close(); if (a.onClick) a.onClick(); },
          })).concat([{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }]),
        });
      });
    }
    return wrap;
  };

  // Nuova schermata Focus (max 3 blocchi contestuali: Mattina / Pomeriggio / Sera)
  window._focusTimeTravel = "real";
  function _getTimeBand(override) {
    if (override === "morning" || override === "afternoon" || override === "evening") return override;
    const h = new Date().getHours();
    if (h >= 5 && h < 12) return "morning";
    if (h === 12 && new Date().getMinutes() < 30) return "morning";
    if (h < 19 && h >= 12) return "afternoon";
    return "evening";
  }

  window.renderFocusView = async function (timeOverride = window._focusTimeTravel) {
    const topSlot = $("focusTopSlot") || $("focusContainer");
    const primSlot = $("focusContainer");
    const secSlot = $("focusSecondarySlot");
    if (!primSlot) return;
    const band = _getTimeBand(timeOverride);
    const bandLabel = band === "morning" ? "Mattina" : (band === "afternoon" ? "Pomeriggio" : "Sera");
    const verLbl = (state.health && state.health.display_label) || "1.14.0-beta.7 · Beta";
    const jobLine = (Array.isArray(_activeJobList) && _activeJobList.length)
      ? `<div class="focus-card" style="margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;font-size:12px;"><span><strong>⚙ ${esc(_activeJobList[0].label || "Job attivo")}</strong></span><button type="button" class="btn sm ghost" data-focus-nav="news">Vedi Notizie</button></div>`
      : "";

    const catHtml = window.FocusMascot ? window.FocusMascot.render(navigator.onLine === false ? "offline" : "idle", { size: 112 }) : "";
    const shortVer = (state.health && state.health.version) || "2.1.0-beta.1";
    if (topSlot && topSlot !== primSlot) {
      topSlot.innerHTML = `
        <div class="focus-head" style="padding-bottom:0;">
          <div style="display:flex;align-items:baseline;gap:8px;min-width:0;">
            <h1 class="focus-title">Focus ${bandLabel}</h1>
            <button type="button" class="muted" id="focusVerBtn" style="border:none;background:none;padding:0;font-size:11px;font-variant-numeric:tabular-nums;cursor:pointer;">${esc(shortVer)}</button>
            ${timeOverride !== "real" ? `<span class="muted" style="font-size:11px;">· anteprima</span>` : ""}
          </div>
        </div>
        ${jobLine}`;
    }

    const _perchedCat = window.FocusMascot ? `<span id="focusMascotBtn" class="mascot-perched-abs" title="Tap per reazione · Doppio tap o pressione lunga per azioni rapide">${catHtml}</span>` : "";

    if (band === "morning") {
      primSlot.innerHTML = `
        <div class="focus-card mascot-card-wrap">
          ${_perchedCat}
          <div class="focus-card-kicker">Menu di oggi</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">
            <button type="button" class="btn sm ${state.selectedEnergy === "scarico" ? "primary" : ""}" data-focus-en="scarico">Scarico</button>
            <button type="button" class="btn sm ${state.selectedEnergy === "normale" ? "primary" : ""}" data-focus-en="normale">Normale</button>
            <button type="button" class="btn sm ${state.selectedEnergy === "carico" ? "primary" : ""}" data-focus-en="carico">Carico</button>
          </div>
          <button type="button" class="btn sm ghost" data-focus-nav="menu">Apri Menu →</button>
        </div>`;
      if (secSlot) {
        secSlot.innerHTML = `
          <div class="focus-card">
            <div class="focus-card-kicker">Azione rapida</div>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn sm primary" id="focusQuickBucket">+ Secchio</button>
              <button type="button" class="btn sm" data-focus-nav="hub">Hub →</button>
            </div>
          </div>`;
      }
    } else if (band === "afternoon") {
      primSlot.innerHTML = `
        <div class="focus-card mascot-card-wrap">
          ${_perchedCat}
          <div class="focus-card-kicker">Prossimo passo attivo</div>
          <div style="font-size:13.5px;margin-bottom:10px;">Riprendi il piatto principale o contorno dal tuo Menu di oggi.</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn sm primary" data-focus-nav="menu">Apri Menu</button>
            <button type="button" class="btn sm" id="focusResetPmBtn">Reset pomeriggio</button>
          </div>
        </div>`;
      if (secSlot) {
        secSlot.innerHTML = `
          <div class="focus-card focus-alert-compact">
            <div class="focus-card-kicker" style="margin-bottom:2px;">Alert e scadenze</div>
            <div class="muted" style="font-size:12px;">Nessun alert o scadenza urgente.</div>
          </div>`;
      }
    } else {
      primSlot.innerHTML = `
        <div class="focus-card mascot-card-wrap">
          ${_perchedCat}
          <div class="focus-card-kicker">Dove eri rimasto?</div>
          <div style="font-size:13.5px;margin-bottom:10px;">Lascia una nota di chiusura veloce così domani riparti senza attrito.</div>
          <button type="button" class="btn sm primary" id="focusEveningStopBtn">Sto staccando</button>
        </div>`;
      if (secSlot) {
        secSlot.innerHTML = `
          <div style="display:grid;gap:10px;">
            <div class="focus-card">
              <div class="focus-card-kicker">Riepilogo leggero</div>
              <div class="muted" style="font-size:12px;">Giornata registrata senza ansia da volume.</div>
            </div>
            <div class="focus-card">
              <div class="focus-card-kicker">Preparazione domani</div>
              <div class="muted" style="font-size:12px;margin-bottom:6px;">Scheduler sintesi gestito da Notizie → ⋮.</div>
              <button type="button" class="btn sm" data-focus-nav="menu">Prepara Menu</button>
            </div>
          </div>`;
      }
    }

    const _openMascotQuick = () => {
      if (window.AppHubPlatform) window.AppHubPlatform.triggerHaptic(18);
      const gpsLbl = _gpsPlan ? `${_gpsPlan.goal_label || _gpsPlan.goal} (${_gpsPlan.pill_label || "Auto"})` : "Bilanciato";
      const isExp = document.body.classList.contains("ui-expert");
      const dbgBtn = $("debugWrenchBtn");
      const dbgOn = Boolean(dbgBtn && dbgBtn.style.display !== "none");
      window.AppHubSheet.open({
        title: "Focus · Azioni rapide",
        subtitle: "Scorciatoie dal gatto nero",
        contentHtml: `
          <div style="display:grid;gap:8px;">
            <button type="button" class="btn sm primary" id="mqGps" style="text-align:left;padding:9px 12px;">
              <div><strong>Obiettivo GPS</strong></div>
              <div style="font-size:11px;opacity:.85;">Ora: ${esc(gpsLbl)}</div>
            </button>
            <button type="button" class="btn sm" id="mqMode" style="text-align:left;padding:9px 12px;">
              <div><strong>Modalità interfaccia</strong></div>
              <div class="muted" style="font-size:11px;">Ora: ${isExp ? "Esperto" : "Basica"}</div>
            </button>
            <button type="button" class="btn sm" id="mqDbg" style="text-align:left;padding:9px 12px;">
              <div><strong>Debug 🔧</strong></div>
              <div class="muted" style="font-size:11px;">Ora: ${dbgOn ? "Attivo" : "Spento"}</div>
            </button>
            <button type="button" class="btn sm ghost" id="mqVer" style="text-align:left;padding:9px 12px;">
              <div><strong>Versione &amp; Aggiornamenti</strong></div>
              <div class="muted" style="font-size:11px;">${esc(verLbl)}</div>
            </button>
          </div>`,
        actions: [{ label: "Chiudi", className: "btn sm ghost block", onClick: () => window.AppHubSheet.close() }],
      });
      $("mqGps").addEventListener("click", () => { window.AppHubSheet.close(); _openGpsSheet(false); });
      $("mqMode").addEventListener("click", () => { window.AppHubSheet.close(); openGlobalSettings(); });
      $("mqDbg").addEventListener("click", () => { window.AppHubSheet.close(); if ($("debugWrenchBtn") && $("debugWrenchBtn").style.display !== "none") $("debugWrenchBtn").click(); else openGlobalSettings(); });
      $("mqVer").addEventListener("click", () => { window.AppHubSheet.close(); openGlobalSettings(); });
    };
    const mBtn = $("focusMascotBtn");
    if (mBtn) {
      let _lpTimer = null;
      mBtn.addEventListener("click", () => { if (window.FocusMascot) window.FocusMascot.react(mBtn); });
      mBtn.addEventListener("dblclick", _openMascotQuick);
      mBtn.addEventListener("pointerdown", () => { _lpTimer = setTimeout(_openMascotQuick, 500); });
      const _cancelLp = () => { if (_lpTimer) { clearTimeout(_lpTimer); _lpTimer = null; } };
      mBtn.addEventListener("pointerup", _cancelLp);
      mBtn.addEventListener("pointerleave", _cancelLp);
      mBtn.addEventListener("pointercancel", _cancelLp);
    }

    const vb = $("focusVerBtn");
    if (vb) vb.addEventListener("click", () => openGlobalSettings());
    document.querySelectorAll("[data-focus-nav]").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.focusNav, true));
    });
    document.querySelectorAll("[data-focus-en]").forEach((b) => {
      b.addEventListener("click", () => {
        state.selectedEnergy = b.dataset.focusEn;
        localStorage.setItem("mai_energy", state.selectedEnergy);
        window.renderFocusView(timeOverride);
      });
    });
    if ($("focusQuickBucket")) $("focusQuickBucket").addEventListener("click", () => { const f = $("floatingBucketBtn"); if (f) f.click(); });
    if ($("focusResetPmBtn")) $("focusResetPmBtn").addEventListener("click", () => toast("Reset pomeriggio pronto su Menu"));
    if ($("focusEveningStopBtn")) $("focusEveningStopBtn").addEventListener("click", () => toast("Briciola serale salvata. Buona serata!"));
  };
  setTimeout(() => { if (typeof window.renderFocusView === "function") window.renderFocusView(); }, 500);

  setTimeout(_checkUpdatesOnStartup, 4000);

  setInterval(_renderActiveJobBanner, 1000);
  setInterval(_pollActiveJobs, 5000);
  _pollActiveJobs();

  function _syncNewsLlmTargetUI() {
    const wrap = $("newsLlmTargetWrap");
    const sel = $("newsLlmTarget");
    const badge = $("newsLlmStaticBadge");
    if (!wrap || !sel || !badge) return;
    const pcOn = Boolean(state.health && state.health.pc_local_enabled);
    const apOn = Boolean(state.health && state.health.android_phone_enabled);
    if (pcOn && apOn) {
      wrap.classList.remove("hidden");
      wrap.style.display = "inline-flex";
      badge.classList.add("hidden");
      sel.value = (state.health && state.health.preferred_llm_target) || "auto";
    } else {
      wrap.classList.add("hidden");
      wrap.style.display = "none";
      if (pcOn || apOn) {
        badge.textContent = pcOn ? "LLM: PC Locale" : "LLM: Telefono";
        badge.classList.remove("hidden");
      } else {
        badge.classList.add("hidden");
      }
    }
  }
  const _newsLlmTargetSel = $("newsLlmTarget");
  if (_newsLlmTargetSel) {
    _newsLlmTargetSel.addEventListener("change", async () => {
      const val = _newsLlmTargetSel.value;
      if (state.health) state.health.preferred_llm_target = val;
      try {
        await api("/api/v1/ai/config", { method: "PATCH", body: JSON.stringify({ preferred_llm_target: val }) });
        toast(`Motore LLM preferito: ${val === "pc_local" ? "PC Locale" : (val === "android_phone" ? "Telefono (Termux)" : "Auto")}`);
      } catch (err) {
        toast(`Errore salvataggio preferenza: ${err.message || err}`);
      }
    });
  }
  const _newsClearMenuBtn = $("newsClearMenuBtn");
  if (_newsClearMenuBtn) {
    _newsClearMenuBtn.addEventListener("click", () => {
      openModal(`
        <h3 style="margin-top:0;">Pulisci notizie</h3>
        <div class="muted" style="font-size:12px;margin-bottom:10px;">Utile sul telefono per ripulire gli articoli e fare prove pulite.</div>
        <button class="btn block" id="mClearAlgo" style="margin-top:6px;">Elimina solo notizie algoritmo</button>
        <button class="btn danger block" id="mClearAll" style="margin-top:8px;">Elimina tutte le notizie (test)</button>
        <button class="btn ghost block" id="mClearCancel" style="margin-top:8px;">Annulla</button>
      `);
      const _doClear = async (scope, label) => {
        if (!confirm(`Confermi: ${label}?`)) return;
        closeModal();
        try {
          const r = await api("/api/v1/news/clear", {
            method: "POST",
            body: JSON.stringify({ scope, preserve_saved: scope === "all" ? false : true }),
          });
          toast(`Eliminati ${r.deleted || 0} articoli`);
          await loadNews(state.newsFilter, false, false);
        } catch (err) {
          toast(`Errore eliminazione: ${err.message || err}`);
        }
      };
      $("mClearAlgo").addEventListener("click", () => _doClear("algo_only", "Eliminare solo le notizie create via algoritmo"));
      $("mClearAll").addEventListener("click", () => _doClear("all", "Eliminare TUTTE le notizie (test)"));
      $("mClearCancel").addEventListener("click", closeModal);
    });
  }
  const _newsUpgradeBtn = $("newsUpgradeAlgoBtn");
  if (_newsUpgradeBtn) {
    let _upgPoll = null;
    let _upgTick = null;
    let _upgStartMs = 0;
    let _upgSnap = null;
    const _stopUpg = () => {
      if (_upgPoll) { clearInterval(_upgPoll); _upgPoll = null; }
      if (_upgTick) { clearInterval(_upgTick); _upgTick = null; }
    };
    const _setUpgBanner = (html, isErr = false) => {
      const b = $("newsUpgradeBanner");
      if (!b) return;
      b.classList.remove("hidden");
      b.style.borderLeftColor = isErr ? "#D52B1E" : "var(--accent, #D52B1E)";
      b.innerHTML = html;
    };
    const _renderUpgRunning = (snap) => {
      const elapsed = snap && typeof snap.elapsed_sec === "number"
        ? Math.max(snap.elapsed_sec, _upgStartMs ? Math.floor((Date.now() - _upgStartMs) / 1000) : 0)
        : (_upgStartMs ? Math.floor((Date.now() - _upgStartMs) / 1000) : 0);
      const tot = (snap && snap.total) || 0;
      const done = (snap && snap.done) || 0;
      const eng = (snap && (snap.route_label || snap.engine_label)) || "LLM";
      const etaTxt = (snap && snap.eta_sec) ? ` · ETA ~${_fmtMMSS(snap.eta_sec)}` : "";
      const isColdBoot = String((snap && snap.current_title) || "").toLowerCase().includes("avvio modello");
      const liveMsg = (snap && snap.last_message) || "";
      const tokParts = [];
      if (snap && snap.last_prompt_tokens != null) tokParts.push(`in ${snap.last_prompt_tokens} tok`);
      if (snap && snap.last_gen_tokens != null) tokParts.push(`out ${snap.last_gen_tokens} tok`);
      if (snap && snap.last_tps != null) tokParts.push(`${snap.last_tps} t/s`);
      const lastErr = (snap && Array.isArray(snap.errors) && snap.errors.length) ? String(snap.errors[snap.errors.length - 1]) : "";
      const teleLine = `<div class="muted" style="font-size:11px;margin-top:5px;font-variant-numeric:tabular-nums;word-break:break-word;">${done}/${tot} · ${_fmtMMSS(elapsed)}${liveMsg ? ` · ${esc(liveMsg)}` : ""}${tokParts.length ? ` · ${esc(tokParts.join(" · "))}` : ""}${lastErr ? `<div style="color:var(--danger);margin-top:2px;">${esc(lastErr)}</div>` : ""}</div>`;
      if (window.FocusProgress) {
        _setUpgBanner(
          window.FocusProgress.render({
            current: done,
            total: tot,
            elapsedSec: elapsed,
            label: isColdBoot ? `Avvio modello (${eng})…` : `Sintesi LLM (${eng})${etaTxt}`,
            engineState: isColdBoot ? "working" : (String(eng).toLowerCase().includes("termux") ? "termux" : "pc"),
            indeterminate: isColdBoot || tot <= 0,
          }) + teleLine,
          false
        );
      } else {
        const pct = tot > 0 ? Math.min(99, Math.round((done / tot) * 100)) : 5;
        _setUpgBanner(
          `<div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">` +
          `<span><strong>✨ Sintesi LLM (${esc(eng)})</strong> · ${done}/${tot} convertite${etaTxt}</span>` +
          `<span class="muted">${_fmtMMSS(elapsed)}</span></div>` +
          `<div style="height:3px;background:var(--border,#2a2a2a);border-radius:2px;margin-top:6px;overflow:hidden;">` +
          `<div style="height:100%;width:${pct}%;background:var(--accent,#D52B1E);transition:width .25s ease;"></div></div>`,
          false
        );
      }
    };
    const _pollUpg = async () => {
      try {
        const st = await api(`/api/v1/news/upgrade-algo-to-llm/status?_t=${Date.now()}`, { cache: "no-store", timeoutMs: 8000, noCircuitBreak: true });
        _upgSnap = st;
        if (st.status === "running") { _renderUpgRunning(st); return; }
        _stopUpg();
        _newsUpgradeBtn.disabled = false;
        _newsUpgradeBtn.textContent = "✨ Sintetizza bozze algoritmo";
        if (st.status === "done") {
          const eng = st.engine_label || "LLM";
          _setUpgBanner(`✓ Convertite ${st.done || 0}/${st.total || 0} notizie con ${esc(eng)} in ${_fmtMMSS(st.elapsed_sec || 0)}`, false);
          toast(`Sintesi LLM completata: ${st.done || 0}/${st.total || 0}`);
          await loadNews(state.newsFilter, false, false);
        } else if (st.status === "error") {
          const msg = st.last_message || (Array.isArray(st.errors) && st.errors[0]) || "Errore LLM";
          _setUpgBanner(`✕ Errore: ${esc(msg)}`, true);
          toast(`Errore sintesi LLM: ${msg}`);
        }
      } catch (err) {
        _stopUpg();
        _newsUpgradeBtn.disabled = false;
        _newsUpgradeBtn.textContent = "✨ Sintetizza bozze algoritmo";
        _setUpgBanner(`✕ Errore stato: ${esc(err.message || err)}`, true);
      }
    };
    const _launchUpgrade = async (limitVal) => {
      _stopUpg();
      _upgStartMs = Date.now();
      _upgSnap = null;
      _newsUpgradeBtn.disabled = true;
      _newsUpgradeBtn.textContent = "⏳ Sintesi…";
      const selVal = (_newsLlmTargetSel && _newsLlmTargetSel.value) || "";
      const prefVal = (state.health && state.health.preferred_llm_target) || "";
      const tgt = (selVal && selVal !== "auto") ? selVal : (prefVal || "auto");
      _setUpgBanner(`<strong>✨ Avvio sintesi LLM (${limitVal === "all" ? "tutte" : limitVal})…</strong>`, false);
      try {
        const res = await fetch("/api/v1/news/upgrade-algo-to-llm", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
          body: JSON.stringify({ limit: limitVal, target_engine: tgt }),
          cache: "no-store",
        });
        const data = await res.json().catch(() => ({}));
        if (res.status === 202 || res.status === 409) {
          _upgSnap = data.progress || null;
          if (_upgSnap && _upgSnap.status === "done") {
            _newsUpgradeBtn.disabled = false;
            _newsUpgradeBtn.textContent = "✨ Sintetizza bozze";
            _setUpgBanner(_upgSnap.last_message || "Nessuna bozza algoritmo da sintetizzare.", false);
            return;
          }
          _renderUpgRunning(_upgSnap);
          _upgTick = setInterval(() => _renderUpgRunning(_upgSnap), 1000);
          _upgPoll = setInterval(_pollUpg, 1000);
          return;
        }
        _newsUpgradeBtn.disabled = false;
        _newsUpgradeBtn.textContent = "✨ Sintetizza bozze";
        const msg = data.error || `HTTP ${res.status}`;
        _setUpgBanner(`✕ ${esc(msg)}`, true);
        toast(msg);
      } catch (err) {
        _newsUpgradeBtn.disabled = false;
        _newsUpgradeBtn.textContent = "✨ Sintetizza bozze";
        _setUpgBanner(`✕ Errore rete: ${esc(err.message || err)}`, true);
      }
    };
    _newsUpgradeBtn.addEventListener("click", () => {
      openModal(`
        <h3 style="margin-top:0;">Sintetizza bozze algoritmo</h3>
        <div class="muted" style="font-size:12px;margin-bottom:10px;">Scegli quante notizie convertire con LLM.</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
          <button type="button" class="btn" data-upg-lim="5">5 bozze</button>
          <button type="button" class="btn" data-upg-lim="10">10 bozze</button>
          <button type="button" class="btn" data-upg-lim="25">25 bozze</button>
          <button type="button" class="btn primary" data-upg-lim="all">Tutte</button>
        </div>
        <div style="display:flex;gap:6px;margin-top:6px;">
          <input id="upgCustomN" type="number" min="1" placeholder="Numero personalizzato" style="flex:1;" />
          <button type="button" class="btn" id="upgCustomGo">Avvia</button>
        </div>
        <button type="button" class="btn ghost block" id="upgCancelBtn" style="margin-top:10px;">Annulla</button>
      `);
      document.querySelectorAll("[data-upg-lim]").forEach((b) => {
        b.addEventListener("click", () => {
          const lv = b.dataset.upgLim === "all" ? "all" : Number(b.dataset.upgLim);
          closeModal();
          _launchUpgrade(lv);
        });
      });
      $("upgCustomGo").addEventListener("click", () => {
        const n = Number(($("upgCustomN").value || "").trim());
        closeModal();
        _launchUpgrade(Number.isFinite(n) && n > 0 ? Math.floor(n) : "all");
      });
      $("upgCancelBtn").addEventListener("click", closeModal);
    });
    const _newsBack = $("newsBackBtn");
    if (_newsBack) _newsBack.addEventListener("click", () => switchTab("oggi"));
    document.querySelectorAll("[data-news-tab]").forEach((btn) => {
      btn.addEventListener("click", () => _setNewsBottomTab(btn.dataset.newsTab));
    });
    const _moreBtn = $("newsMoreMenuBtn");
    if (_moreBtn) {
      _moreBtn.addEventListener("click", () => {
        if (!window.AppHubSheet) return;
        window.AppHubSheet.open({
          title: "Opzioni Notizie",
          subtitle: "Feed, sintesi e manutenzione",
          sheetClass: "nf-sheet-theme",
          contentHtml: `
            <div class="nf-sheet-list">
              <button type="button" class="nf-sheet-row is-accent" id="nfActFetch">
                <span>↓ Scarica feed (Algoritmo)</span>
                <span class="nf-sheet-sub">Veloce</span>
              </button>
              <button type="button" class="nf-sheet-row" id="nfActSynth">
                <span>Sintetizza bozze LLM</span>
                <span class="nf-sheet-sub">Auto</span>
              </button>
              <button type="button" class="nf-sheet-row" id="nfActSources">
                <span>+ Fonti</span>
                <span class="nf-sheet-sub">Catalogo</span>
              </button>
              <button type="button" class="nf-sheet-row" id="nfActCircle">
                <span>Cerchia &amp; Condividi</span>
                <span class="nf-sheet-sub">Amici</span>
              </button>
              <button type="button" class="nf-sheet-row" id="nfActAuto">
                <span>Automazione</span>
                <span class="nf-sheet-sub">Oraria</span>
              </button>
              <button type="button" class="nf-sheet-row is-danger" id="nfActClean">
                <span>Pulisci articoli test</span>
                <span class="nf-sheet-sub">Manutenzione</span>
              </button>
            </div>`,
          onMount: () => {
            const af = $("nfActFetch"); if (af) af.onclick = () => { window.AppHubSheet.close(); if ($("newsFetchAlgoBtn")) $("newsFetchAlgoBtn").click(); };
            const as = $("nfActSynth"); if (as) as.onclick = () => { window.AppHubSheet.close(); if ($("newsUpgradeAlgoBtn")) $("newsUpgradeAlgoBtn").click(); };
            const asrc = $("nfActSources"); if (asrc) asrc.onclick = () => { window.AppHubSheet.close(); if ($("newsSourcesBtn")) $("newsSourcesBtn").click(); };
            const ac = $("nfActCircle"); if (ac) ac.onclick = () => { window.AppHubSheet.close(); if ($("newsCircleBtn")) $("newsCircleBtn").click(); };
            const acl = $("nfActClean"); if (acl) acl.onclick = () => { window.AppHubSheet.close(); if ($("newsClearMenuBtn")) $("newsClearMenuBtn").click(); };
            const aa = $("nfActAuto");
            if (aa) aa.onclick = async () => {
              const sc = await api(`/api/v1/news/upgrade-schedule?_t=${Date.now()}`, { cache: "no-store", noCircuitBreak: true }).catch(() => ({ enabled: false, time: "08:30", limit: "all", target_engine: "auto" }));
              window.AppHubSheet.open({
                title: "Automazione sintesi",
                subtitle: "Programmazione giornaliera",
                sheetClass: "nf-sheet-theme",
                contentHtml: `
                  <div class="nf-sheet-list" style="margin-bottom:12px;">
                    <label class="nf-sheet-row" style="cursor:pointer;">
                      <span>Attiva ogni giorno</span>
                      <input type="checkbox" id="mSchedEn" ${sc.enabled ? "checked" : ""} />
                    </label>
                    <div class="nf-sheet-row">
                      <span>Orario</span>
                      <input type="time" id="mSchedTime" value="${esc(sc.time || "08:30")}" style="width:auto;font-variant-numeric:tabular-nums;" />
                    </div>
                    <div class="nf-sheet-row">
                      <span>Limite</span>
                      <input type="text" id="mSchedLim" value="${esc(String(sc.limit ?? "all"))}" placeholder="all o numero" style="width:110px;text-align:right;font-variant-numeric:tabular-nums;" />
                    </div>
                    <div class="nf-sheet-row">
                      <span>Motore</span>
                      <select id="mSchedEng" style="width:auto;">
                        <option value="auto" ${sc.target_engine === "auto" ? "selected" : ""}>Auto</option>
                        <option value="pc_local" ${sc.target_engine === "pc_local" ? "selected" : ""}>PC Locale</option>
                        <option value="android_phone" ${sc.target_engine === "android_phone" ? "selected" : ""}>Telefono</option>
                      </select>
                    </div>
                  </div>
                  <button type="button" class="btn sm primary block" id="mSchedSave" style="background:#17413F;color:#F3EDE2;border:0;border-radius:999px;padding:10px;">Salva automazione</button>`,
                onMount: () => {
                  const sv = $("mSchedSave");
                  if (sv) sv.onclick = async () => {
                    try {
                      await api("/api/v1/news/upgrade-schedule", {
                        method: "PATCH",
                        body: JSON.stringify({
                          enabled: Boolean($("mSchedEn").checked),
                          time: $("mSchedTime").value || "08:30",
                          limit: ($("mSchedLim").value || "all").trim(),
                          target_engine: $("mSchedEng").value || "auto",
                        }),
                      });
                      toast("Automazione salvata");
                      window.AppHubSheet.close();
                    } catch (err) {
                      toast(`Errore salvataggio: ${err.message || err}`);
                    }
                  };
                },
              });
            };
          },
        });
      });
    }
  }

  const newsFetchAlgoBtn = $("newsFetchAlgoBtn");
  if (newsFetchAlgoBtn) {
    let _algoPollTimer = null;
    let _algoTickTimer = null;
    let _algoLocalStartMs = 0;
    let _algoLastSnap = null;
    const _stopAlgoTimers = () => {
      if (_algoPollTimer) { clearInterval(_algoPollTimer); _algoPollTimer = null; }
      if (_algoTickTimer) { clearInterval(_algoTickTimer); _algoTickTimer = null; }
    };
    const _setAlgoBanner = (html, isErr = false) => {
      const b = $("newsAlgoBanner");
      if (!b) return;
      b.classList.remove("hidden");
      b.style.borderLeftColor = isErr ? "#D52B1E" : "var(--accent, #D52B1E)";
      b.innerHTML = html;
    };
    const _renderAlgoRunning = (snap) => {
      const elapsed = snap && typeof snap.elapsed_sec === "number"
        ? Math.max(snap.elapsed_sec, _algoLocalStartMs ? Math.floor((Date.now() - _algoLocalStartMs) / 1000) : 0)
        : (_algoLocalStartMs ? Math.floor((Date.now() - _algoLocalStartMs) / 1000) : 0);
      const ft = (snap && snap.feeds_total) || 0;
      const fd = (snap && snap.feeds_done) || 0;
      const src = (snap && snap.current_source) ? ` (${esc(snap.current_source)})` : "";
      const ins = (snap && snap.inserted_count) || 0;
      const progressTxt = ft > 0 ? `Feed ${fd}/${ft}${src}` : ((snap && snap.last_message) ? esc(snap.last_message) : "Avvio…");
      const rawPct = snap && typeof snap.progress_pct === "number"
        ? snap.progress_pct
        : (ft > 0 ? Math.round((fd / ft) * 100) : 2);
      const pct = Math.max(4, Math.min(99, rawPct));
      const catHtml = window.FocusMascot ? `<span class="nf-prog-cat">${window.FocusMascot.render("working", { size: 32 })}</span>` : "";
      _setAlgoBanner(
        `<div class="nf-prog-row">${catHtml}<div style="flex:1;min-width:0;">` +
        `<div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">` +
        `<span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"><strong>${progressTxt}</strong> · +${ins}</span>` +
        `<span style="color:var(--nf-muted);flex-shrink:0;">${pct}% · ${_fmtMMSS(elapsed)}</span></div>` +
        `<div class="nf-prog-track"><div class="nf-prog-fill" style="width:${pct}%;"></div></div>` +
        `</div></div>`,
        false
      );
    };
    const _pollAlgoStatus = async () => {
      try {
        const st = await api(`/api/v1/news/fetch-algo/status?_t=${Date.now()}`, { cache: "no-store", timeoutMs: 8000 });
        _algoLastSnap = st;
        if (st.status === "running") {
          _renderAlgoRunning(st);
          return;
        }
        _stopAlgoTimers();
        newsFetchAlgoBtn.disabled = false;
        newsFetchAlgoBtn.textContent = "↓ Scarica (Algoritmo)";
        if (st.status === "done") {
          const tStr = _fmtMMSS(st.elapsed_sec || 0);
          const fetched = st.fetched_count || 0;
          const ins = st.inserted_count || 0;
          const errs = Array.isArray(st.errors) ? st.errors : [];
          const errNote = errs.length ? ` · <span class="muted">${errs.length} feed non raggiungibili</span>` : "";
          _setAlgoBanner(`✓ Completato in ${tStr} · ${fetched} analizzate, +${ins} nuove${errNote}`, false);
          toast(`Algoritmo: +${ins} nuove in ${tStr}`);
          await loadNews(state.newsFilter);
        } else if (st.status === "error") {
          const msg = st.last_message || (Array.isArray(st.errors) && st.errors[0]) || "Errore sconosciuto";
          _setAlgoBanner(`✕ Errore: ${esc(msg)}`, true);
          toast(`Errore fetch algoritmo: ${msg}`);
        }
      } catch (err) {
        _stopAlgoTimers();
        newsFetchAlgoBtn.disabled = false;
        newsFetchAlgoBtn.textContent = "↓ Scarica (Algoritmo)";
        _setAlgoBanner(`✕ Errore controllo stato: ${esc(err.message || String(err))}`, true);
      }
    };
    const _startAlgoPolling = () => {
      _stopAlgoTimers();
      _algoTickTimer = setInterval(() => _renderAlgoRunning(_algoLastSnap), 1000);
      _algoPollTimer = setInterval(_pollAlgoStatus, 1000);
    };
    newsFetchAlgoBtn.addEventListener("click", async () => {
      _stopAlgoTimers();
      _algoLocalStartMs = Date.now();
      _algoLastSnap = null;
      newsFetchAlgoBtn.disabled = true;
      newsFetchAlgoBtn.textContent = "⏳ Avvio...";
      _setAlgoBanner(`<span><strong>⏳ Avvio...</strong> preparazione scansione feed algoritmica</span>`, false);
      try {
        const res = await fetch("/api/v1/news/fetch-algo", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
          body: "{}",
          cache: "no-store",
        });
        const data = await res.json().catch(() => ({}));
        if (res.status === 202 || res.status === 409) {
          _algoLastSnap = data.progress || null;
          _renderAlgoRunning(_algoLastSnap);
          _startAlgoPolling();
          return;
        }
        newsFetchAlgoBtn.disabled = false;
        newsFetchAlgoBtn.textContent = "↓ Scarica (Algoritmo)";
        const msg = data.error || data.last_message || `HTTP ${res.status}`;
        _setAlgoBanner(`✕ Errore avvio: ${esc(msg)}`, true);
        toast(`Errore fetch algoritmo: ${msg}`);
      } catch (err) {
        newsFetchAlgoBtn.disabled = false;
        newsFetchAlgoBtn.textContent = "↓ Scarica (Algoritmo)";
        _setAlgoBanner(`✕ Errore rete: ${esc(err.message || String(err))}`, true);
        toast(`Errore fetch algoritmo: ${err.message}`);
      }
    });
  }

  const newsForceBtn = $("newsForceBatchBtn");
  if (newsForceBtn) {
    newsForceBtn.addEventListener("click", async () => {
      newsForceBtn.disabled = true;
      newsForceBtn.textContent = "In corso…";
      try {
        const r = await api("/api/v1/batch/run", { method: "POST", body: "{}" });
        if (r.ok) {
          toast("Raccolta notizie avviata in background");
          for (let i = 0; i < 40; i++) {
            await new Promise((res) => setTimeout(res, 2000));
            const st = await api(`/api/v1/batch/status?_t=${Date.now()}`, { cache: "no-store" }).catch(() => null);
            if (!st || st.status !== "running") break;
          }
          await loadNews(state.newsFilter);
          toast("Notizie aggiornate");
        } else {
          toast(r.status === "already_running" ? "Batch già in corso…" : (r.error || "Errore avvio batch"));
        }
      } catch (err) {
        toast(`Errore batch: ${err.message}`);
      } finally {
        newsForceBtn.disabled = false;
        newsForceBtn.textContent = "↻ Forza notizie";
      }
    });
  }

  const sumPendBtn = $("summarizePendingBtn");
  if (sumPendBtn) {
    sumPendBtn.addEventListener("click", async () => {
      try {
        const r = await api("/api/v1/news/summarize-pending", { method: "POST", body: "{}" });
        toast(r.worker_spawned ? `Worker sintesi avviato (${r.pending_count} in coda)` : "Worker già attivo o semaforo occupato");
      } catch (e) { toast(e.message); }
    });
  }

  document.querySelectorAll("#newsTabs [data-news-filter]").forEach((b) => {
    b.addEventListener("click", () => {
      _newsSubFilter = "";
      _newsBottomTab = "oggi";
      const titleEl = $("newsPageTitle");
      if (titleEl) titleEl.textContent = "Oggi";
      document.querySelectorAll("[data-news-tab]").forEach((tb) => tb.classList.toggle("active", tb.dataset.newsTab === "oggi"));
      const expPane = $("newsExplorePane");
      const listPane = $("newsListPane");
      if (expPane) expPane.classList.add("hidden");
      if (listPane) listPane.classList.remove("hidden");
      loadNews(b.dataset.newsFilter);
    });
  });

  // ------------------------------------------------------------------
  // Progetti Attivi con recap cliccabile a 4 blocchi
  // ------------------------------------------------------------------
  async function loadActiveProjects() {
    try {
      const res = await api("/api/v1/projects/active");
      const list = res.projects || [];
      const pinnedId = res.pinned_id || "";
      $("activeProjectsList").innerHTML = list.length
        ? list.map((p) => `
          <div class="list-item" style="cursor:pointer;" data-ap-open="${esc(p.id)}">
            <div class="card-badges" style="margin-bottom:3px;">
              <span class="badge ${p.status === "attivo" ? "ok" : "warn"}">${esc(p.status)}</span>
              ${p.id === pinnedId ? '<span class="badge utile">Piatto di oggi</span>' : ""}
              <span class="muted" style="margin-left:auto;">${esc((p.updated_at || "").slice(0, 10))}</span>
            </div>
            <strong>${esc(p.title)}</strong>
            <div class="muted">${esc(p.current_progress || p.original_idea || "Tocca per aprire il recap")}</div>
          </div>`).join("")
        : `<span class="muted">Nessun progetto attivo. Premi "+ Nuovo" per aggiungerne uno.</span>`;

      $("activeProjectsList").querySelectorAll("[data-ap-open]").forEach((el) => {
        el.addEventListener("click", () => {
          const proj = list.find((x) => x.id === el.dataset.apOpen);
          if (proj) openProjectRecapModal(proj);
        });
      });
    } catch (e) {
      $("activeProjectsList").textContent = e.message;
    }
  }

  function openProjectRecapModal(p) {
    openModal(`
      <h3 style="margin:0 0 6px 0;">${esc(p.title)}</h3>
      <div class="proj-block">
        <label>1. Idea originale</label>
        <textarea id="apIdea">${esc(p.original_idea || "")}</textarea>
      </div>
      <div class="proj-block">
        <label>2. A che punto ero</label>
        <textarea id="apProg">${esc(p.current_progress || "")}</textarea>
      </div>
      <div class="proj-block">
        <label>3. Eventuali problemi</label>
        <textarea id="apIssues">${esc(p.open_issues || "")}</textarea>
      </div>
      <div class="proj-block">
        <label>4. Cosa manca</label>
        <textarea id="apMissing">${esc(p.whats_missing || "")}</textarea>
      </div>
      <div class="row" style="margin-top:10px;">
        <button class="btn primary" id="apSaveBtn">Salva modifiche</button>
        <button class="btn ok" id="apPinBtn">Metti come Piatto oggi</button>
      </div>
      <div class="row" style="margin-top:6px;">
        <button class="btn sm warn" id="apPauseBtn">Parcheggia (Pausa)</button>
        <button class="btn sm" id="apTrophyBtn">Chiudi → Trofeo</button>
        <button class="btn sm danger" id="apCemBtn">Chiudi → Cimitero</button>
      </div>
      <button class="btn ghost block" id="mCancel" style="margin-top:8px;">Chiudi finestra</button>
    `);

    $("apSaveBtn").addEventListener("click", async () => {
      try {
        await api(`/api/v1/projects/active/${encodeURIComponent(p.id)}`, {
          method: "PATCH",
          body: JSON.stringify({
            original_idea: $("apIdea").value.trim(),
            current_progress: $("apProg").value.trim(),
            open_issues: $("apIssues").value.trim(),
            whats_missing: $("apMissing").value.trim(),
          }),
        });
        toast("Recap progetto salvato");
        closeModal();
        loadActiveProjects();
      } catch (e) { toast(e.message); }
    });
    $("apPinBtn").addEventListener("click", async () => {
      try {
        await api(`/api/v1/projects/active/${encodeURIComponent(p.id)}/pin_today`, { method: "POST", body: "{}" });
        toast("Impostato come Piatto principale di oggi");
        closeModal();
        loadActiveProjects();
      } catch (e) { toast(e.message); }
    });
    $("apPauseBtn").addEventListener("click", async () => {
      await api(`/api/v1/projects/active/${encodeURIComponent(p.id)}`, { method: "PATCH", body: JSON.stringify({ status: "in_pausa" }) });
      toast("Progetto messo in pausa");
      closeModal();
      loadActiveProjects();
    });
    $("apTrophyBtn").addEventListener("click", async () => {
      await api(`/api/v1/projects/active/${encodeURIComponent(p.id)}?archive_to=trofeo`, { method: "DELETE" });
      toast("Archiviato nei Trofei");
      closeModal();
      loadActiveProjects();
    });
    $("apCemBtn").addEventListener("click", async () => {
      await api(`/api/v1/projects/active/${encodeURIComponent(p.id)}?archive_to=cimitero`, { method: "DELETE" });
      toast("Archiviato nel Cimitero Utile");
      closeModal();
      loadActiveProjects();
    });
    $("mCancel").addEventListener("click", closeModal);
  }

  $("newActiveProjBtn").addEventListener("click", () => {
    openModal(`
      <h3 style="margin:0 0 8px 0;">Nuovo Progetto Attivo</h3>
      <input id="npTitle" type="text" placeholder="Titolo progetto">
      <div class="proj-block"><label>1. Idea originale</label><textarea id="npIdea" placeholder="Obiettivo e perché ti interessa…"></textarea></div>
      <div class="proj-block"><label>2. A che punto sei</label><textarea id="npProg" placeholder="Cosa hai già fatto…"></textarea></div>
      <div class="proj-block"><label>3. Eventuali problemi</label><textarea id="npIssues" placeholder="Blocchi o dubbi…"></textarea></div>
      <div class="proj-block"><label>4. Cosa manca</label><textarea id="npMissing" placeholder="Prossimo passo concreto…"></textarea></div>
      <div class="row" style="margin-top:10px;">
        <button class="btn primary" id="npCreateBtn">Crea progetto</button>
        <button class="btn ghost" id="mCancel">Annulla</button>
      </div>
    `);
    $("npCreateBtn").addEventListener("click", async () => {
      const title = $("npTitle").value.trim();
      if (!title) return;
      try {
        await api("/api/v1/projects/active", {
          method: "POST",
          body: JSON.stringify({
            title,
            original_idea: $("npIdea").value.trim(),
            current_progress: $("npProg").value.trim(),
            open_issues: $("npIssues").value.trim(),
            whats_missing: $("npMissing").value.trim(),
          }),
        });
        toast("Progetto attivo creato");
        closeModal();
        loadActiveProjects();
      } catch (e) { toast(e.message); }
    });
    $("mCancel").addEventListener("click", closeModal);
  });

  // ------------------------------------------------------------------
  // Libreria & Skill helpers
  // ------------------------------------------------------------------
  async function loadLibrarySection(section) {
    state.libSection = section;
    document.querySelectorAll("#libTabs .chip-tab").forEach((t) => t.classList.toggle("active", t.dataset.lib === section));
    try {
      const res = await api(`/api/v1/library?section=${encodeURIComponent(section)}&_t=${Date.now()}`, { cache: "no-store" });
      const sp = res.spare_parts || [];
      $("sparePartsBox").innerHTML = sp.length
        ? `<div class="nudge-box" style="margin-bottom:8px;"><strong>Pezzi di ricambio</strong>${sp.map((p) => `<div>• <b>${esc(p.title)}:</b> ${esc(p.reusable)}</div>`).join("")}</div>`
        : "";
      const items = res.items || [];
      $("libraryList").innerHTML = items.length
        ? items.map((it) => `<div class="list-item"><strong>${esc(it.title)}</strong><span class="muted">${esc(it.hook || it.summary || it.source || "")}</span></div>`).join("")
        : `<span class="muted">Nessun elemento in '${esc(section)}'.</span>`;
    } catch (e) {
      $("libraryList").textContent = e.message;
    }
  }

  document.querySelectorAll("#libTabs .chip-tab").forEach((b) => {
    b.addEventListener("click", () => loadLibrarySection(b.dataset.lib));
  });

  function renderSkillsList() {
    const filtered = state.skillsCache.filter((s) => s.status === state.skillFilter);
    const nextOrder = { da_imparare: "da_approfondire", da_approfondire: "assimilata", assimilata: "da_imparare" };
    $("skillsList").innerHTML = filtered.length
      ? filtered.map((s) => `
        <div class="list-item">
          <strong>${esc(s.name)} <span class="badge">${esc(s.category)}</span></strong>
          <span class="muted">${esc(s.next_step || s.notes || "")}</span>
          <div class="row">
            <button class="btn sm ok" data-sk-next="${esc(s.id)}" data-sk-to="${nextOrder[s.status]}">→ ${nextOrder[s.status]}</button>
          </div>
        </div>`).join("")
      : `<span class="muted">Nessuna skill in questo stato.</span>`;
    $("skillsList").querySelectorAll("[data-sk-next]").forEach((b) => {
      b.addEventListener("click", async () => {
        await api(`/api/v1/skills/${encodeURIComponent(b.dataset.skNext)}`, { method: "PATCH", body: JSON.stringify({ status: b.dataset.skTo }) });
        await loadSkills();
      });
    });
  }

  async function loadSkills() {
    const res = await api("/api/v1/skills");
    state.skillsCache = res.skills || [];
    renderSkillsList();
  }

  document.querySelectorAll("#skillTabs .chip-tab").forEach((b) => {
    b.addEventListener("click", () => {
      state.skillFilter = b.dataset.sk;
      document.querySelectorAll("#skillTabs .chip-tab").forEach((t) => t.classList.toggle("active", t.dataset.sk === state.skillFilter));
      renderSkillsList();
    });
  });

  // ------------------------------------------------------------------
  // Altro tab
  // ------------------------------------------------------------------
  async function loadMemoryPanel() {
    const box = $("memoryList");
    if (!box) return;
    try {
      const res = await api("/api/v1/memory");
      const items = res.insights || [];
      box.innerHTML = items.length
        ? items.map((m) => `
          <div class="list-item" style="${m.active ? "" : "opacity:0.5;"}">
            <div class="card-badges" style="margin-bottom:4px;">
              <span class="badge utile">${esc(m.category)}</span>
              <span class="badge">${esc(m.source)}</span>
              <span class="badge ${m.active ? "ok" : ""}">${m.active ? "attiva" : "spenta"}</span>
            </div>
            <div style="font-size:13px;color:var(--text);">${esc(m.insight_text)}</div>
            ${m.evidence_summary ? `<div class="muted" style="margin-top:2px;">Evidenza: ${esc(m.evidence_summary)}</div>` : ""}
            <div class="row" style="margin-top:6px;">
              <button class="btn sm" data-mem-toggle="${esc(m.id)}" data-mem-act="${m.active ? "0" : "1"}">${m.active ? "Disattiva" : "Attiva"}</button>
              <button class="btn sm" data-mem-edit="${esc(m.id)}" data-mem-txt="${esc(m.insight_text)}">Modifica</button>
              <button class="btn sm danger" data-mem-del="${esc(m.id)}">Elimina</button>
            </div>
          </div>`).join("")
        : `<span class="muted">Nessuna deduzione salvata. Premi "↻ Ricostruisci" per generarla dai tuoi dati.</span>`;

      box.querySelectorAll("[data-mem-toggle]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/v1/memory/${encodeURIComponent(b.dataset.memToggle)}`, {
            method: "PATCH",
            body: JSON.stringify({ active: b.dataset.memAct === "1" }),
          });
          loadMemoryPanel();
        });
      });
      box.querySelectorAll("[data-mem-edit]").forEach((b) => {
        b.addEventListener("click", async () => {
          const txt = prompt("Modifica deduzione IA:", b.dataset.memTxt || "");
          if (!txt || !txt.trim()) return;
          await api(`/api/v1/memory/${encodeURIComponent(b.dataset.memEdit)}`, {
            method: "PATCH",
            body: JSON.stringify({ insight_text: txt.trim() }),
          });
          toast("Memoria aggiornata");
          loadMemoryPanel();
        });
      });
      box.querySelectorAll("[data-mem-del]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/v1/memory/${encodeURIComponent(b.dataset.memDel)}`, { method: "DELETE" });
          toast("Deduzione eliminata");
          loadMemoryPanel();
        });
      });
    } catch (e) {
      box.textContent = e.message;
    }
  }

  if ($("memRebuildBtn")) {
    $("memRebuildBtn").addEventListener("click", async () => {
      const r = await api("/api/v1/memory/rebuild", { method: "POST", body: "{}" });
      toast(`Memoria ricostruita (${r.rebuilt_auto} deduzioni)`);
      loadMemoryPanel();
    });
  }
  if ($("memAddBtn")) {
    $("memAddBtn").addEventListener("click", async () => {
      const inp = $("memNewText");
      const txt = (inp && inp.value.trim()) || "";
      if (!txt) return;
      await api("/api/v1/memory", { method: "POST", body: JSON.stringify({ insight_text: txt, category: "stile_lavoro" }) });
      inp.value = "";
      toast("Preferenza aggiunta alla Memoria IA");
      loadMemoryPanel();
    });
  }
  if ($("resetSelectAllBtn")) {
    $("resetSelectAllBtn").addEventListener("click", () => {
      const boxes = [...document.querySelectorAll("[data-reset-scope]")];
      const allChecked = boxes.every((b) => b.checked);
      boxes.forEach((b) => { b.checked = !allChecked; });
    });
  }
  if ($("resetRunBtn")) {
    $("resetRunBtn").addEventListener("click", async () => {
      const scopes = [...document.querySelectorAll("[data-reset-scope]:checked")].map((b) => b.dataset.resetScope);
      const confirm_text = ($("resetConfirmInput").value || "").trim();
      const out = $("resetResultBox");
      if (!scopes.length) { toast("Seleziona almeno uno scope"); return; }
      if (confirm_text !== "RESET") { toast("Scrivi RESET per confermare"); return; }
      try {
        const res = await api("/api/v1/system/reset", {
          method: "POST",
          body: JSON.stringify({ confirm_text, scopes }),
        });
        $("resetConfirmInput").value = "";
        out.innerHTML = `<div class="example-box"><strong>Reset completato</strong>\nBackup salvato in: <code>${esc(res.backup_dir)}</code>\nScope puliti: ${esc(res.scopes.join(", "))}</div>`;
        toast("Reset selettivo completato con backup");
        refreshMoreTab();
      } catch (e) {
        out.innerHTML = `<span style="color:var(--danger);">${esc(e.message)}</span>`;
      }
    });
  }

  async function loadCoreSystemCharts() {
    const vBox = $("coreVisionStatusBox");
    if (vBox) {
      try {
        const vs = await api("/api/v1/vision/status");
        vBox.innerHTML = `Stato: <strong style="color:${vs.files_found ? "var(--ok)" : "var(--accent-text)"};">${vs.files_found ? "pronto offline" : "non configurato"}</strong> · modello: <strong>${esc(vs.model_label || "—")}</strong> · ctx: ${vs.ctx_size || 4096}${vs.last_run_sec ? ` · ultimo: ${vs.last_run_sec}s` : ""}${vs.last_error ? ` · err: <span style="color:var(--accent-text);">${esc(vs.last_error)}</span>` : ""}`;
      } catch (_) {
        vBox.textContent = "Stato Vision non disponibile.";
      }
    }
    const dBox = $("coreDeepStatsBox");
    if (!dBox) return;
    try {
      const ds = await api("/api/v1/stats/deep");
      const kvd = ds.kept_vs_done || [];
      const kvdSvg = kvd.length ? (() => {
        const maxV = Math.max(1, ...kvd.flatMap((x) => [x.kept || 0, x.done || 0]));
        const step = kvd.length > 1 ? 250 / (kvd.length - 1) : 0;
        const pK = kvd.map((x, i) => `${16 + i * step},${66 - Math.round(((x.kept || 0) / maxV) * 52)}`).join(" ");
        const pD = kvd.map((x, i) => `${16 + i * step},${66 - Math.round(((x.done || 0) / maxV) * 52)}`).join(" ");
        return `<svg viewBox="0 0 282 80" style="width:100%;height:80px;display:block;">
          <line x1="14" y1="66" x2="268" y2="66" stroke="var(--line-strong)" stroke-width="1"/>
          <polyline fill="none" stroke="var(--text-muted)" stroke-width="2" stroke-dasharray="4 2" points="${pK}"/>
          <polyline fill="none" stroke="var(--accent)" stroke-width="2.2" points="${pD}"/>
          <text x="16" y="12" fill="var(--text-muted)" font-size="8.5">tratteggiato: tenuti · rosso: fatti davvero</text>
          <text x="16" y="77" fill="var(--text-muted)" font-size="8">${esc(kvd[0].month)}</text>
          <text x="266" y="77" text-anchor="end" fill="var(--text-muted)" font-size="8">${esc(kvd[kvd.length - 1].month)}</text>
        </svg>`;
      })() : `<div class="muted" style="font-size:12px;">Ancora nessun dato mensile tenuti/fatti.</div>`;

      const cem = ds.cemetery_reasons || [];
      const cemHtml = cem.length ? cem.map((r) => `
        <div style="margin:4px 0;font-size:12px;font-variant-numeric:tabular-nums;">
          <div style="display:flex;justify-content:space-between;"><span>${esc(r.reason)}</span><strong>${r.count} (${r.pct}%)</strong></div>
          <div style="height:6px;background:var(--bg-elevated);margin-top:2px;"><div style="height:100%;width:${r.pct}%;background:var(--accent);"></div></div>
        </div>`).join("") : `<div class="muted" style="font-size:12px;">Cimitero vuoto (0 progetti chiusi).</div>`;

      const hrs = ds.capture_hours || [];
      const maxH = Math.max(1, ...hrs.map((h) => h.count || 0));
      const hSvg = `<svg viewBox="0 0 288 70" style="width:100%;height:70px;display:block;">
        ${hrs.map((h, i) => {
          const x = 4 + i * 11.7;
          const bh = Math.max(2, Math.round(((h.count || 0) / maxH) * 44));
          return `<rect x="${x.toFixed(1)}" y="${52 - bh}" width="9" height="${bh}" fill="${h.count ? "var(--accent)" : "var(--line)"}"><title>${h.hour}:00 → ${h.count} catture</title></rect>`
            + (i % 4 === 0 ? `<text x="${(x + 4.5).toFixed(1)}" y="65" text-anchor="middle" fill="var(--text-muted)" font-size="7.5">${h.hour}</text>` : "");
        }).join("")}
      </svg>`;

      dBox.innerHTML = `
        <div style="margin-bottom:10px;"><div class="label" style="font-size:11px;margin-bottom:4px;">Tenuti vs Fatti davvero (mensile)</div>${kvdSvg}</div>
        <div style="margin-bottom:10px;"><div class="label" style="font-size:11px;margin-bottom:4px;">Motivi Cimitero (${ds.cemetery_total || 0})</div>${cemHtml}</div>
        <div><div class="label" style="font-size:11px;margin-bottom:4px;">Orari di cattura Secchio (00–23)</div>${hSvg}</div>`;
    } catch (err) {
      dBox.textContent = `Errore statistiche profonde: ${err.message || err}`;
    }
  }

  async function refreshMoreTab() {
    loadMemoryPanel();
    loadCoreSystemCharts();
    const q = await MorningOffline.listQueue();
    $("queueSummary").textContent = `Eventi in coda offline: ${q.length}`;

    try {
      const [ovRes, connRes, jobsRes, chRes, audRes, monRes, brRes, prefRes] = await Promise.all([
        api("/api/v1/stats/overview"),
        api("/api/v1/projects/connections"),
        api("/api/v1/jobs"),
        api("/api/v1/chiacchiere/report"),
        api("/api/v1/audit"),
        api("/api/v1/monthly"),
        api("/api/v1/briefings"),
        api("/api/v1/preferences"),
      ]);

      $("overviewCharts").innerHTML =
        svgBarChart("Progetti", [
          ["Attivi", ovRes.projects.attivi],
          ["Trofei", ovRes.projects.trofei],
          ["Cimitero", ovRes.projects.cimitero],
          ["Idee pensate", ovRes.projects.idee_pensate],
        ], "#A6332D") +
        svgBarChart("Skill", [
          ["Da imparare", ovRes.skills.da_imparare],
          ["Approfondire", ovRes.skills.da_approfondire],
          ["Assimilate", ovRes.skills.assimilata],
        ], "#2dd4bf") +
        svgBarChart("Decisioni (30 gg)", [
          ["Promossi", ovRes.decisions_30d.promossi],
          ["Scartati", ovRes.decisions_30d.scartati],
          ["Snooze/Trib.", ovRes.decisions_30d.snooze_tribunale],
        ], "#71717A") +
        `<div class="muted">Tempo Menu tracciato: <b>${ovRes.menu_time.total_minutes} min</b> (${ovRes.menu_time.entries} sessioni)</div>` +
        svgLlamaSpark(ovRes.llama_runs);

      const links = connRes.links || [];
      const fusions = connRes.fusion_ideas || [];
      $("connectionsBox").innerHTML = [
        ...links.map((l) => `<div class="list-item"><strong>${esc(l.a.title)} × ${esc(l.b.title)}</strong><span class="muted">In comune: ${esc((l.shared_terms || []).join(", "))}</span></div>`),
        ...fusions.map((f) => `<div class="list-item"><strong>💡 ${esc(f.title)}</strong><span class="muted">${esc(f.why)}</span></div>`),
      ].join("") || `<span class="muted">Nessuna connessione ancora rilevata.</span>`;

      await Promise.all([loadLibrarySection(state.libSection), loadSkills()]);

      const jobs = (jobsRes.jobs || []).slice(0, 8);
      $("jobsList").innerHTML = jobs.length
        ? jobs.map((j) => {
            const fullText = (j.result && j.result.text) ? String(j.result.text) : "";
            const isLong = fullText.length > 260;
            return `
          <div class="list-item">
            <strong>#${j.id} ${esc(j.job_type)} <span class="badge ${j.status === "failed" ? "danger" : (j.status === "done" ? "ok" : "warn")}">${esc(j.status)}</span></strong>
            <span class="muted">${esc(j.lane)}/${esc(j.profile)}</span>
            ${j.error ? `<div style="font-size:11px;color:var(--danger);margin-top:3px;">${esc(j.error)}</div>` : ""}
            ${fullText ? `
              <div class="muted" style="margin-top:4px;white-space:pre-wrap;">
                ${isLong ? `<details><summary style="cursor:pointer;color:var(--accent);">Mostra/nascondi testo completo</summary><div style="margin-top:4px;">${renderSafeMd(fullText)}</div></details>` : renderSafeMd(fullText)}
              </div>` : ""}
          </div>`;
          }).join("")
        : `<span class="muted">Nessun job in coda.</span>`;

      const chItems = chRes.items || [];
      $("chiacchiereList").innerHTML = chItems.length
        ? chItems.map((c) => `
          <div class="list-item">
            <strong>${c.diverges_from_phone ? '<span class="badge danger">Divergenza 4B/PC</span> ' : ""}${esc(c.original_text)}</strong>
            <span class="muted">PC: ${esc(c.bucket)}${c.phone_draft_bucket ? ` · 4B: ${esc(c.phone_draft_bucket)}` : ""}</span>
            <div class="row">
              <button class="btn sm ok" data-ch-ok="${esc(c.id)}" data-ch-bucket="${esc(c.bucket)}">Conferma</button>
              <button class="btn sm danger" data-ch-drop="${esc(c.id)}">Sfogo/Butta</button>
            </div>
          </div>`).join("")
        : `<span class="muted">Tutto verificato.</span>`;
      $("chiacchiereList").querySelectorAll("[data-ch-ok]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api("/api/v1/chiacchiere/correct", { method: "POST", body: JSON.stringify({ id: b.dataset.chOk, bucket: b.dataset.chBucket }) });
          refreshMoreTab();
        });
      });
      $("chiacchiereList").querySelectorAll("[data-ch-drop]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api("/api/v1/chiacchiere/correct", { method: "POST", body: JSON.stringify({ id: b.dataset.chDrop, discard: true }) });
          refreshMoreTab();
        });
      });

      const audit = audRes.audit;
      if (audit) {
        const feeds = audit.weekly_feed_suggestions || audit.feed_suggestions || [];
        const deriveSite = (u) => { try { const p = new URL(u); return `${p.protocol}//${p.host}`; } catch (_) { return ""; } };
        $("auditBox").innerHTML = `
          <div><strong>${esc(audit.week_key)}</strong></div>
          ${feeds.map((f, i) => {
            const site = f.site_url || deriveSite(f.url || "");
            const added = !!f.already_added;
            return `
            <div class="list-item">
              <strong>${esc(f.name)} (${esc(f.group)})</strong>
              <span class="muted">${esc(f.why)}</span>
              <div style="margin-top:4px;font-size:12px;">
                ${site ? `<a class="card-link" href="${esc(site)}" target="_blank" rel="noopener">Apri sito</a> · ` : ""}
                ${f.url ? `<a class="card-link" href="${esc(f.url)}" target="_blank" rel="noopener">Feed RSS/XML</a>` : ""}
              </div>
              <button class="btn sm ${added ? "ghost" : "primary"}" style="margin-top:6px;" data-add-feed="${i}">${added ? "− Rimuovi feed" : "+ Aggiungi feed"}</button>
            </div>`;
          }).join("") || '<span class="muted">Nessun nuovo feed proposto.</span>'}
        `;
        $("auditBox").querySelectorAll("[data-add-feed]").forEach((b) => {
          b.addEventListener("click", async () => {
            const feed = feeds[Number(b.dataset.addFeed)];
            try {
              if (feed.already_added) {
                await api("/api/v1/audit/feed/remove", { method: "POST", body: JSON.stringify({ url: feed.url }) });
                toast(`Feed rimosso: ${feed.name}`);
              } else {
                await api("/api/v1/audit/apply", { method: "POST", body: JSON.stringify({ add_feed: feed }) });
                toast(`Feed aggiunto: ${feed.name}`);
              }
              refreshMoreTab();
            } catch (e) { toast(e.message); }
          });
        });
      } else {
        $("auditBox").textContent = "Nessun Meta-Audit ancora eseguito.";
      }

      const mr = monRes.monthly_report;
      $("monthlyBox").innerHTML = mr
        ? `<div class="muted"><strong>Report mensile ${esc(mr.month_key)}:</strong> Trofei ${mr.trofei_chiusi} · Autopsie ${mr.autopsie_cimitero} · Fuffa evitata ${mr.fuffa_evitata}</div>`
        : "";

      const brs = brRes.briefings || [];
      $("briefingsBox").innerHTML = brs.length
        ? `<a class="card-link" href="/api/v1/briefings/latest.pdf" target="_blank">Apri ultimo PDF (${esc(brs[0].name)})</a>`
        : `<span class="muted">Nessun PDF ancora generato.</span>`;

      $("prefMinScore").value = prefRes.min_score != null ? prefRes.min_score : 6.0;
    } catch (_) {
      $("auditBox").textContent = "PC offline: disponibili solo pacchetti in cache.";
    }

    const waiting = (state.digest && state.digest.waiting_room_candidates) || [];
    $("waitingRoomList").innerHTML = waiting.length
      ? waiting.map((w) => `<div class="list-item"><strong>${esc(w.title)}</strong><span class="muted">${esc((w.excerpt || "").slice(0, 120))}</span></div>`).join("")
      : "Nessuna lettura in sala d'attesa.";

    const qp = (state.digest && state.digest.tutor_quiz_pack) || null;
    const lp = (state.digest && state.digest.lang_sparring_pack) || null;
    $("offlinePacksBox").innerHTML = `
      ${qp ? `<div class="list-item"><strong>Quiz offline: ${esc(qp.source_title || "")}</strong><span class="muted">${(qp.flashcards || []).length} flashcard pronte</span></div>` : ""}
      ${lp ? `<div class="list-item"><strong>Lingue offline (${esc(lp.target_lang || "en")})</strong><span class="muted">${esc(lp.starter_prompt || "")}</span></div>` : ""}
    `;
  }

  $("copyLanBtn").addEventListener("click", async () => {
    const url = location.origin;
    try {
      await navigator.clipboard.writeText(url);
      toast(`URL copiato: ${url}`);
    } catch (_) {
      prompt("Copia URL LAN:", url);
    }
  });

  $("syncNowBtn").addEventListener("click", async () => {
    try {
      const res = await MorningOffline.flushQueue(api);
      toast(`Sync completato (${res.flushed} inviati, ${res.skipped} duplicati saltati)`);
      refreshMoreTab();
    } catch (_) {
      toast("PC non raggiungibile ora");
    }
  });

  $("absentResetBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/v1/reset/absent", { method: "POST", body: "{}" });
      toast(`Arretrati azzerati (${res.moved_to_tribunale} spostati al Tribunale)`);
      await loadDigest();
    } catch (e) { toast(e.message); }
  });

  $("savePrefsBtn").addEventListener("click", async () => {
    const minScore = parseFloat($("prefMinScore").value);
    if (Number.isNaN(minScore)) return;
    try {
      await api("/api/v1/preferences", { method: "PATCH", body: JSON.stringify({ min_score: minScore }) });
      toast("Preferenze salvate");
    } catch (e) { toast(e.message); }
  });

  function loadPhone4BSettingsUI() {
    const cfg = MorningPhone4B.getConfig();
    $("p4bEnabled").checked = !!cfg.enabled;
    $("p4bUrl").value = cfg.baseUrl;
    $("p4bModel").value = cfg.model;
    refreshPhone4BVisibility();
  }
  ["p4bEnabled", "p4bUrl", "p4bModel"].forEach((id) => {
    $(id).addEventListener("change", () => {
      MorningPhone4B.saveConfig({
        enabled: $("p4bEnabled").checked,
        baseUrl: $("p4bUrl").value.trim() || "http://127.0.0.1:11434",
        model: $("p4bModel").value.trim() || "qwen2.5:3b",
      });
      refreshPhone4BVisibility();
    });
  });
  $("p4bTestBtn").addEventListener("click", async () => {
    $("p4bTestOut").textContent = "Test in corso…";
    const res = await MorningPhone4B.testConnection();
    $("p4bTestOut").textContent = res.ok
      ? `Connesso. Modelli trovati: ${(res.models || []).join(", ") || "nessuno"}`
      : res.reason;
  });

  function handleShareTarget() {
    const qs = new URLSearchParams(window.location.search);
    const action = (qs.get("action") || "").toLowerCase();
    const mode = (qs.get("mode") || "").toLowerCase();
    const sText = qs.get("share_text") || qs.get("share_title") || "";
    const sUrl = qs.get("share_url") || "";

    if (action === "secchio") {
      switchTab("bucket");
      window.history.replaceState({}, "", "/");
      setTimeout(() => {
        if (mode === "voice") {
          const mb = $("micBtn");
          if (mb) {
            mb.focus();
            mb.classList.add("primary");
            toast("Pronto: tocca Registra vocale");
          }
        } else {
          const ct = $("capText");
          if (ct) ct.focus();
        }
      }, 80);
      return true;
    }

    if (sText || sUrl) {
      $("capText").value = [sText, sUrl].filter(Boolean).join("\n");
      switchTab("bucket");
      window.history.replaceState({}, "", "/");
      return true;
    }
    return false;
  }

  function initServiceWorker() {
    const isSecure = window.isSecureContext || location.hostname === "localhost" || location.hostname === "127.0.0.1";
    if (!isSecure) {
      $("httpsNote").textContent = "Nota HTTP LAN: HTTPS/Tailscale Serve consigliato per PWA completa, microfono e Share Sheet.";
      return;
    }
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }

  async function bootData() {
    const savedEnergy = localStorage.getItem("mai_energy");
    if (savedEnergy && ["scarico", "normale", "carico"].includes(savedEnergy)) {
      state.selectedEnergy = savedEnergy;
    }
    // Mostra subito la Shell (mai schermo nero bloccato offline)
    showApp();
    const savedTab = localStorage.getItem("mai_active_tab") || "oggi";
    if (!location.hash) {
      switchTab(["oggi", "news", "menu", "hub"].includes(savedTab) ? savedTab : "oggi", true);
    }
    await checkHealth();
    await loadDigest();
    await loadMenuProgress();
    loadPhone4BSettingsUI();
    showApp();
    const handledDeepLink = handleShareTarget();
    if (handledDeepLink) return;
    if (location.hash && (location.hash.startsWith("#/app/") || location.hash.startsWith("#/notizia/") || /^#\/(oggi|news|menu|hub)$/.test(location.hash))) {
      await handleRouteFromHash();
      return;
    }
    switchTab(["oggi", "news", "menu", "hub"].includes(savedTab) ? savedTab : "oggi", true);
    setTimeout(() => { maybeShowChangelog(false); }, 600);
  }

  initServiceWorker();
  bootData();
  window.addEventListener("online", checkHealth);
})();
