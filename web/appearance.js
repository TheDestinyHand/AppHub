/* MorningAI — Sincronizzazione Aspetto pre-paint tra Shell e App Studio */
(() => {
  const STORAGE_KEY = "morningai_appearance_v1";
  const LEGACY_THEME_KEY = "morningai_theme";
  const VALID_STYLES = ["modular", "swiss", "graphite", "paper", "bento"];
  const VALID_THEMES = ["dark", "light", "auto"];
  const VALID_FONTS = ["sans", "serif", "mono"];
  const VALID_DENSITY = ["compact", "balanced", "airy"];
  const VALID_ACCENTS = ["swiss_red", "signal_blue", "forest_green", "indigo", "terracotta", "mono", "custom"];
  const DEFAULT_HOME_GRID = [
    "meteo_outfit",
    "cucina_dispensa",
    "palestra",
    "armadio",
    "calendario_agenda",
    "spese_budget",
    "film_serie",
  ];
  const VALID_COMPUTE_MODES = ["algo_only", "llm_only", "best", "both"];
  const DEFAULT_STATE = {
    style: "modular",
    theme: "dark",
    accent: "swiss_red",
    custom_hex: "#D52B1E",
    font_family: "sans",
    density: "compact",
    ai_tone: "asciutto",
    compute_mode: "best",
    home_grid_plugins: [...DEFAULT_HOME_GRID],
  };
  const BG_META = {
    modular: { dark: "#0C0D10", light: "#F2F3F5" },
    swiss: { dark: "#0A0A0A", light: "#F4F4F0" },
    graphite: { dark: "#0D0D0F", light: "#F3F4F6" },
    paper: { dark: "#151311", light: "#F7F4EE" },
    bento: { dark: "#0B0C0E", light: "#ECEFF3" },
  };

  function normHex(hex) {
    const s = String(hex || "").trim();
    if (/^#[0-9a-fA-F]{6}$/.test(s)) return s.toUpperCase();
    return DEFAULT_STATE.custom_hex;
  }

  function hexToRgb(hex) {
    const h = normHex(hex).slice(1);
    return {
      r: parseInt(h.slice(0, 2), 16),
      g: parseInt(h.slice(2, 4), 16),
      b: parseInt(h.slice(4, 6), 16),
    };
  }

  function relLuminance({ r, g, b }) {
    const f = (c) => {
      const v = c / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  }

  function adjustRgb(rgb, factor) {
    const cl = (v) => Math.max(0, Math.min(255, Math.round(v)));
    return { r: cl(rgb.r * factor), g: cl(rgb.g * factor), b: cl(rgb.b * factor) };
  }

  function mixRgb(a, b, t) {
    const cl = (v) => Math.max(0, Math.min(255, Math.round(v)));
    return {
      r: cl(a.r + (b.r - a.r) * t),
      g: cl(a.g + (b.g - a.g) * t),
      b: cl(a.b + (b.b - a.b) * t),
    };
  }

  function rgbHex({ r, g, b }) {
    return "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("").toUpperCase();
  }

  function computeCustomVars(hex, theme) {
    const base = hexToRgb(hex);
    const lum = relLuminance(base);
    const onAccent = lum > 0.45 ? "#111111" : "#FFFFFF";
    const hover = rgbHex(adjustRgb(base, lum > 0.45 ? 0.86 : 0.84));
    const soft = `rgba(${base.r}, ${base.g}, ${base.b}, ${theme === "light" ? 0.11 : 0.17})`;
    const textRgb = theme === "light"
      ? (lum > 0.35 ? adjustRgb(base, 0.62) : base)
      : (lum < 0.32 ? mixRgb(base, { r: 255, g: 255, b: 255 }, 0.38) : base);
    return {
      "--accent": normHex(hex),
      "--accent-hover": hover,
      "--accent-text": rgbHex(textRgb),
      "--accent-soft": soft,
      "--on-accent": onAccent,
    };
  }

  function normalize(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    return {
      style: VALID_STYLES.includes(src.style) ? src.style : DEFAULT_STATE.style,
      theme: VALID_THEMES.includes(src.theme) ? src.theme : DEFAULT_STATE.theme,
      accent: VALID_ACCENTS.includes(src.accent) ? src.accent : DEFAULT_STATE.accent,
      custom_hex: normHex(src.custom_hex),
      font_family: VALID_FONTS.includes(src.font_family) ? src.font_family : DEFAULT_STATE.font_family,
      density: VALID_DENSITY.includes(src.density) ? src.density : DEFAULT_STATE.density,
      ai_tone: typeof src.ai_tone === "string" && src.ai_tone ? src.ai_tone : DEFAULT_STATE.ai_tone,
      compute_mode: VALID_COMPUTE_MODES.includes(src.compute_mode) ? src.compute_mode : DEFAULT_STATE.compute_mode,
      home_grid_plugins: Array.isArray(src.home_grid_plugins) && src.home_grid_plugins.length
        ? src.home_grid_plugins.map((x) => String(x || "").trim()).filter(Boolean).slice(0, 7)
        : [...DEFAULT_HOME_GRID],
    };
  }

  function readLocal() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) return normalize(JSON.parse(raw));
      const legacy = localStorage.getItem(LEGACY_THEME_KEY);
      if (legacy === "light" || legacy === "dark") {
        return normalize({ ...DEFAULT_STATE, theme: legacy });
      }
    } catch (_) {}
    return { ...DEFAULT_STATE };
  }

  function applyDom(state) {
    const s = normalize(state);
    const root = document.documentElement;
    const effTheme = s.theme === "auto"
      ? (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark")
      : s.theme;
    root.dataset.style = s.style;
    root.dataset.theme = effTheme;
    root.dataset.accent = s.accent;
    root.dataset.font = s.font_family;
    root.dataset.density = s.density;

    const ACCENT_HEX = {
      swiss_red: "#D52B1E",
      signal_blue: "#2563EB",
      forest_green: "#15803D",
      indigo: "#6366F1",
      terracotta: "#C25E3A",
      mono: effTheme === "light" ? "#18181B" : "#E4E4E7",
    };
    const customKeys = ["--accent", "--accent-hover", "--accent-text", "--accent-soft", "--on-accent", "--mascot-accent", "--mascot-eye"];
    const targetHex = s.accent === "custom" ? s.custom_hex : ACCENT_HEX[s.accent];
    if (targetHex) {
      const vars = computeCustomVars(targetHex, effTheme);
      Object.entries(vars).forEach(([k, v]) => root.style.setProperty(k, v));
      root.style.setProperty("--mascot-accent", vars["--accent"]);
      root.style.setProperty("--mascot-eye", vars["--accent-text"]);
    } else {
      customKeys.forEach((k) => root.style.removeProperty(k));
    }

    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute("content", (BG_META[s.style] && BG_META[s.style][s.theme]) || "#0A0A0A");
    }
    return s;
  }

  function saveLocal(state) {
    const s = normalize(state);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
      localStorage.setItem(LEGACY_THEME_KEY, s.theme);
    } catch (_) {}
    return s;
  }

  async function patchServer(state) {
    try {
      await fetch("/api/v1/appearance", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-MorningAI-CSRF": "1",
        },
        body: JSON.stringify(state),
      });
    } catch (_) {}
  }

  async function syncFromServer() {
    try {
      const resp = await fetch("/api/v1/appearance", { cache: "no-store" });
      if (!resp.ok) return null;
      const data = await resp.json();
      const s = saveLocal(data);
      applyDom(s);
      window.dispatchEvent(new CustomEvent("morningai:appearance", { detail: s }));
      return s;
    } catch (_) {
      return null;
    }
  }

  const initial = applyDom(readLocal());

  window.MorningAppearance = {
    DEFAULTS: { ...DEFAULT_STATE },
    STYLES: [
      { id: "swiss", label: "Svizzera / Tecnica", desc: "Piatto, bordi 1px, mono tecnico" },
      { id: "graphite", label: "Grafite Neutro", desc: "Stile Linear/Raycast, raggio 8px" },
      { id: "paper", label: "Carta Calda", desc: "Editoriale morbido, righe ariose" },
      { id: "bento", label: "Bento Modulare", desc: "Card raggio 18px, icone soft" },
    ],
    ACCENTS: [
      { id: "swiss_red", label: "Rosso Svizzero", hex: "#D52B1E" },
      { id: "signal_blue", label: "Blu Segnale", hex: "#2563EB" },
      { id: "forest_green", label: "Verde Foresta", hex: "#15803D" },
      { id: "indigo", label: "Indaco", hex: "#6366F1" },
      { id: "terracotta", label: "Terracotta", hex: "#C25E3A" },
      { id: "mono", label: "Monocromatico", hex: "#71717A" },
    ],
    get() {
      return readLocal();
    },
    set(partial, opts = {}) {
      const merged = normalize({ ...readLocal(), ...(partial || {}) });
      saveLocal(merged);
      applyDom(merged);
      window.dispatchEvent(new CustomEvent("morningai:appearance", { detail: merged }));
      if (opts.sync !== false) patchServer(merged);
      return merged;
    },
    reset(opts = {}) {
      return this.set({ ...DEFAULT_STATE }, opts);
    },
    syncFromServer,
    computeCustomVars,
    _themePacks: [],
    _pluginThemes: {},
    _globalPack: "originale",
    _dayNight: { enabled: false },
    async loadThemePacks() {
      try {
        const res = await fetch(`/api/v1/themes?_t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" });
        if (!res.ok) return null;
        const data = await res.json();
        this._themePacks = Array.isArray(data.themes) ? data.themes : [];
        this._pluginThemes = data.plugin_themes || {};
        this._globalPack = data.global_theme_pack || "originale";
        this._dayNight = data.day_night_themes || { enabled: false };
        this.injectThemePackCSS(this._themePacks);
        let eff = this._globalPack;
        if (!this._themePacks.some((t) => t.id === eff)) eff = "originale";
        if (this._dayNight.enabled) {
          const hm = new Date().toTimeString().slice(0, 5);
          const ds = this._dayNight.day_start || "07:00";
          const ns = this._dayNight.night_start || "19:00";
          eff = (hm >= ds && hm < ns) ? (this._dayNight.day_theme || eff) : (this._dayNight.night_theme || eff);
        }
        // Non sovrascrivere MAI il data-theme scelto dall'utente (light/dark)!
        document.documentElement.dataset.themePack = eff;
        applyDom(readLocal());
        return data;
      } catch (_) {
        return null;
      }
    },
    injectThemePackCSS(themes) {
      let styleEl = document.getElementById("apphub-theme-packs");
      if (!styleEl) {
        styleEl = document.createElement("style");
        styleEl.id = "apphub-theme-packs";
        document.head.appendChild(styleEl);
      }
      const rules = [];
      const _normToks = (raw, mode) => {
        const tokens = { ...(raw || {}) };
        if (tokens["--accent"] && /^#[0-9a-fA-F]{6}$/.test(tokens["--accent"])) {
          const d = computeCustomVars(tokens["--accent"], mode || "dark");
          if (!tokens["--accent-hover"]) tokens["--accent-hover"] = d["--accent-hover"];
          if (!tokens["--accent-text"]) tokens["--accent-text"] = d["--accent-text"];
          if (!tokens["--accent-soft"]) tokens["--accent-soft"] = d["--accent-soft"];
          if (!tokens["--on-accent"]) tokens["--on-accent"] = d["--on-accent"];
        }
        if (tokens["--muted"] && !tokens["--text-muted"]) tokens["--text-muted"] = tokens["--muted"];
        return tokens;
      };
      (themes || []).forEach((t) => {
        if (!t || !t.id || !t.tokens) return;
        const baseToks = _normToks(t.tokens, t.mode || "dark");
        const darkToks = _normToks(t.dark_tokens || (t.mode === "dark" ? t.tokens : { ...t.tokens, "--bg": "#0D0E12", "--surface": "#171921", "--surface-high": "#212430", "--text": "#F4F4F6", "--text-muted": "#9FA5B5", "--line": "rgba(255,255,255,0.10)", "--mascot-rim": "rgba(244,244,246,0.24)" }), "dark");
        const lightToks = _normToks(t.light_tokens || (t.mode === "light" ? t.tokens : { "--bg": "#F4F5F8", "--surface-lowest": "#ECEEF3", "--surface-low": "#F8F9FC", "--surface": "#FFFFFF", "--surface-high": "#E8EBF1", "--surface-highest": "#DCE0E8", "--text": "#111318", "--muted": "#525866", "--text-muted": "#525866", "--line": "rgba(17,19,24,0.12)", "--mascot-rim": "rgba(17,19,24,0.26)" }), "light");
        const toDecls = (o) => Object.entries(o).map(([k, v]) => `${k}: ${v};`).join(" ");
        rules.push(`html[data-theme-pack="${t.id}"][data-theme="dark"], [data-theme-pack="${t.id}"][data-theme="dark"] { ${toDecls({ ...baseToks, ...darkToks })} }`);
        rules.push(`html[data-theme-pack="${t.id}"][data-theme="light"], [data-theme-pack="${t.id}"][data-theme="light"] { ${toDecls({ ...baseToks, ...lightToks })} }`);
        const bw = baseToks["--border-width"];
        const bs = baseToks["--border-style"];
        const r = baseToks["--radius"] || baseToks["--radius-md"];
        if (bw || bs || r) {
          const cardDecls = [];
          if (bw) cardDecls.push(`border-width: ${bw};`);
          if (bs) cardDecls.push(`border-style: ${bs};`);
          if (r) cardDecls.push(`border-radius: ${r};`);
          rules.push(`html[data-theme-pack="${t.id}"] .panel, html[data-theme-pack="${t.id}"] .card, [data-theme-pack="${t.id}"] .panel, [data-theme-pack="${t.id}"] .card { ${cardDecls.join(" ")} }`);
        }
      });
      styleEl.textContent = rules.join("\n");
    },
    async activateThemePack(id, modeOverride) {
      const cur = readLocal();
      const patch = { global_theme_pack: id };
      if (modeOverride === "dark" || modeOverride === "light") {
        patch.theme = modeOverride;
        saveLocal({ ...cur, theme: modeOverride });
      }
      await patchServer(patch);
      await this.loadThemePacks();
      applyDom(readLocal());
      window.dispatchEvent(new CustomEvent("morningai:appearance", { detail: this.get() }));
    },
    async setPluginTheme(pluginId, themeId) {
      const next = { ...(this._pluginThemes || {}) };
      if (themeId) next[pluginId] = themeId;
      else delete next[pluginId];
      this._pluginThemes = next;
      await patchServer({ plugin_themes: next, scope_themes: next });
    },
    applyPluginTheme(el, pluginId) {
      if (!el) return;
      const pid = String(pluginId || "").toLowerCase();
      const assigned = pid && this._pluginThemes ? this._pluginThemes[pid] : "";
      if (assigned) {
        el.dataset.themePack = assigned;
      } else {
        delete el.dataset.themePack;
      }
    },
  };

  window.addEventListener("storage", (ev) => {
    if (ev.key === STORAGE_KEY || ev.key === LEGACY_THEME_KEY) {
      const s = applyDom(readLocal());
      window.dispatchEvent(new CustomEvent("morningai:appearance", { detail: s }));
    }
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      applyDom(initial);
      syncFromServer();
      window.MorningAppearance.loadThemePacks();
    }, { once: true });
  } else {
    syncFromServer();
    window.MorningAppearance.loadThemePacks();
  }
})();
