/* MorningAI — Adattatore opzionale phone_4b (Termux llama-server on-demand / PocketPal / Ollama legacy).
 * Default spento (`enabled: false`, `mode: "none"`).
 * Zero banner rossi quando disattivato o offline: fallisce in modo silenzioso e pulito.
 */

const MorningPhone4B = (() => {
  const KEY = "mai_phone4b_cfg";

  const PRESETS = [
    {
      id: "disabled",
      label: "Disattivato (default)",
      patch: { mode: "none", enabled: false, preset: "disabled" },
    },
    {
      id: "termux_text",
      label: "Termux on-demand (testo — 127.0.0.1:8082)",
      patch: {
        mode: "phone_4b",
        enabled: true,
        preset: "termux_text",
        protocol: "openai",
        baseUrl: "http://127.0.0.1:8082",
        model: "local-gguf",
        useMobileVisionDraft: false,
      },
    },
    {
      id: "termux_vision",
      label: "Termux on-demand (testo + Vision — 127.0.0.1:8082)",
      patch: {
        mode: "phone_4b",
        enabled: true,
        preset: "termux_vision",
        protocol: "openai",
        baseUrl: "http://127.0.0.1:8082",
        model: "local-vlm-gguf",
        useMobileVisionDraft: true,
      },
    },
    {
      id: "pocketpal",
      label: "PocketPal AI (Local Server)",
      patch: {
        mode: "phone_4b",
        enabled: true,
        preset: "pocketpal",
        protocol: "openai",
        baseUrl: "http://127.0.0.1:8080",
        model: "pocketpal-local",
        useMobileVisionDraft: false,
      },
    },
  ];

  const DEFAULTS = {
    mode: "none", // "none" | "pc_local" | "phone_4b"
    enabled: false,
    preset: "disabled",
    protocol: "openai", // "openai" | "ollama"
    baseUrl: "http://127.0.0.1:8082",
    model: "local-gguf",
    apiKey: "", // salvato SOLO in localStorage del telefono, mai inviato al PC
    useMobileVisionDraft: false,
    timeoutMs: 25000,
    maxCharsForPhone: 600,
  };

  function getConfig() {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) || "{}");
      return { ...DEFAULTS, ...saved };
    } catch (_) {
      return { ...DEFAULTS };
    }
  }

  function saveConfig(patch) {
    const next = { ...getConfig(), ...patch };
    localStorage.setItem(KEY, JSON.stringify(next));
    return next;
  }

  function getPresets() {
    return PRESETS.slice();
  }

  function applyPreset(presetId) {
    const found = PRESETS.find((p) => p.id === presetId);
    if (!found) return getConfig();
    return saveConfig(found.patch);
  }

  function _cleanBase(url) {
    return String(url || "").trim().replace(/\/+$/, "");
  }

  function _authHeaders(cfg, extra = {}) {
    const h = { ...extra };
    if (cfg && cfg.apiKey && String(cfg.apiKey).trim()) {
      h["Authorization"] = `Bearer ${String(cfg.apiKey).trim()}`;
    }
    return h;
  }

  function _isMixedContent(baseUrl) {
    try {
      return (
        typeof window !== "undefined" &&
        window.location &&
        window.location.protocol === "https:" &&
        String(baseUrl || "").startsWith("http://")
      );
    } catch (_) {
      return false;
    }
  }

  function shouldBypassPhone(text) {
    const cfg = getConfig();
    if (!cfg.enabled || cfg.mode === "none") return true;
    if (!text) return true;
    if (/https?:\/\/\S+/i.test(text)) return true;
    if (text.trim().length > cfg.maxCharsForPhone) return true;
    return false;
  }

  async function _fetchWithTimeout(url, options, timeoutMs) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      return await fetch(url, { ...options, signal: ctrl.signal });
    } finally {
      clearTimeout(timer);
    }
  }

  async function testConnection() {
    const cfg = getConfig();
    const base = _cleanBase(cfg.baseUrl);
    if (!base) return { ok: false, reason: "URL locale non configurato." };
    if (_isMixedContent(base)) {
      return {
        ok: false,
        reason: "Mixed Content: PWA in HTTPS e endpoint locale HTTP. Apri l'Hub in HTTP loopback o usa un endpoint HTTPS.",
      };
    }

    if (cfg.protocol === "ollama") {
      try {
        const res = await _fetchWithTimeout(
          `${base}/api/tags`,
          { method: "GET", headers: _authHeaders(cfg) },
          Math.min(cfg.timeoutMs, 6000)
        );
        if (!res.ok) return { ok: false, reason: `HTTP ${res.status} da Ollama locale.` };
        const data = await res.json();
        const models = (data.models || []).map((m) => m.name);
        return { ok: true, status: "running", models, supportsVision: false };
      } catch (_) {
        return { ok: false, reason: "Endpoint Ollama locale non raggiungibile." };
      }
    }

    // OpenAI-compatible (Termux on-demand / PocketPal / llama-server)
    let supportsVision = false;
    let status = "unknown";
    try {
      const hRes = await _fetchWithTimeout(`${base}/health`, { method: "GET" }, Math.min(cfg.timeoutMs, 5000));
      if (hRes.ok) {
        const hData = await hRes.json();
        status = hData.status || "ok";
        supportsVision = Boolean(hData.supports_vision);
        if (hData.model && (!cfg.model || cfg.model === "local-gguf")) {
          // non sovrascrive se l'utente ha scelto altro
        }
      }
    } catch (_) {
      // Alcuni server OpenAI-compat non espongono /health
    }

    try {
      const res = await _fetchWithTimeout(
        `${base}/v1/models`,
        { method: "GET", headers: _authHeaders(cfg) },
        Math.min(cfg.timeoutMs, 6000)
      );
      if (!res.ok) {
        return { ok: false, reason: `HTTP ${res.status} da ${base}/v1/models.` };
      }
      const data = await res.json();
      const models = (data.data || []).map((m) => m.id).filter(Boolean);
      const firstVision = (data.data || []).some((m) => Boolean(m.supports_vision));
      return {
        ok: true,
        status,
        models,
        supportsVision: supportsVision || firstVision,
      };
    } catch (_) {
      return {
        ok: false,
        reason: "Server AI locale sul telefono non raggiungibile (avvia Termux o PocketPal e controlla CORS).",
      };
    }
  }

  async function unloadModel() {
    const cfg = getConfig();
    const base = _cleanBase(cfg.baseUrl);
    if (!base) return { ok: false, reason: "URL non configurato." };
    try {
      const res = await _fetchWithTimeout(
        `${base}/unload`,
        { method: "POST", headers: _authHeaders(cfg) },
        8000
      );
      if (!res.ok) return { ok: false, status: res.status, reason: `HTTP ${res.status}` };
      const data = await res.json();
      return { ok: Boolean(data.ok), ...data };
    } catch (err) {
      return { ok: false, reason: String(err && err.message ? err.message : err) };
    }
  }

  async function ask(system, prompt, opts = {}) {
    const cfg = getConfig();
    if (!cfg.enabled || cfg.mode === "none") return null;
    const base = _cleanBase(cfg.baseUrl);
    if (!base || _isMixedContent(base)) return null;

    const messages = [];
    if (system) messages.push({ role: "system", content: system });
    messages.push({ role: "user", content: prompt });

    try {
      if (cfg.protocol === "ollama") {
        const res = await _fetchWithTimeout(
          `${base}/api/chat`,
          {
            method: "POST",
            headers: _authHeaders(cfg, { "Content-Type": "application/json" }),
            body: JSON.stringify({ model: cfg.model, stream: false, messages }),
          },
          opts.timeoutMs || cfg.timeoutMs
        );
        if (!res.ok) return null;
        const data = await res.json();
        return data.message && data.message.content ? String(data.message.content).trim() : null;
      }

      const body = {
        model: cfg.model || "local-gguf",
        stream: false,
        messages,
        temperature: typeof opts.temperature === "number" ? opts.temperature : 0.2,
      };
      if (opts.response_format) body.response_format = opts.response_format;
      if (opts.logprobs) body.logprobs = true;
      if (opts.max_tokens) body.max_tokens = opts.max_tokens;

      const res = await _fetchWithTimeout(
        `${base}/v1/chat/completions`,
        {
          method: "POST",
          headers: _authHeaders(cfg, { "Content-Type": "application/json" }),
          body: JSON.stringify(body),
        },
        opts.timeoutMs || cfg.timeoutMs
      );
      if (!res.ok) return null;
      const data = await res.json();
      const content = data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content;
      return content ? String(content).trim() : null;
    } catch (_) {
      return null;
    }
  }

  async function analyzeImageDraft(dataUrl, domain, promptHint) {
    const cfg = getConfig();
    if (!cfg.enabled || cfg.mode === "none" || !cfg.useMobileVisionDraft) {
      return { ok: false, reason: "no_mobile_vision" };
    }
    const base = _cleanBase(cfg.baseUrl);
    if (!base || _isMixedContent(base) || cfg.protocol === "ollama") {
      return { ok: false, reason: "no_mobile_vision" };
    }

    // Verifica supporto Vision prima di inviare l'immagine
    try {
      const hRes = await _fetchWithTimeout(`${base}/health`, { method: "GET" }, 4000);
      if (!hRes.ok) return { ok: false, reason: "no_mobile_vision" };
      const hData = await hRes.json();
      if (!hData.supports_vision) return { ok: false, reason: "no_mobile_vision" };
    } catch (_) {
      return { ok: false, reason: "no_mobile_vision" };
    }

    const sysPrompt =
      promptHint ||
      `Analizza questa immagine per il modulo "${domain || "generico"}" e restituisci una bozza sintetica in JSON in italiano.`;

    try {
      const res = await _fetchWithTimeout(
        `${base}/v1/chat/completions`,
        {
          method: "POST",
          headers: _authHeaders(cfg, { "Content-Type": "application/json" }),
          body: JSON.stringify({
            model: cfg.model || "local-vlm-gguf",
            stream: false,
            temperature: 0.1,
            messages: [
              {
                role: "user",
                content: [
                  { type: "text", text: sysPrompt },
                  { type: "image_url", image_url: { url: String(dataUrl || "") } },
                ],
              },
            ],
          }),
        },
        Math.max(cfg.timeoutMs, 45000)
      );
      if (!res.ok) return { ok: false, reason: `http_${res.status}` };
      const data = await res.json();
      const content = data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content;
      return { ok: true, draft: content ? String(content).trim() : "", source: "phone_vision" };
    } catch (err) {
      return { ok: false, reason: String(err && err.message ? err.message : "network_error") };
    }
  }

  async function preSort(rawText) {
    if (shouldBypassPhone(rawText)) return null;
    const out = await ask(
      'Classifica brevemente in italiano. Rispondi SOLO JSON: {"bucket":"idea_progetto|ricerca_link|task_veloce|sfogo_da_buttare|briciola_pane|incerte_mistone","tone":"carico|stufo|curioso|stanco","hook":"max 1 riga"}',
      rawText
    );
    if (!out) return null;
    try {
      const m = out.match(/\{[\s\S]*\}/);
      return m ? JSON.parse(m[0]) : null;
    } catch (_) {
      return null;
    }
  }

  async function devilAdvocate(rawText) {
    if (shouldBypassPhone(rawText)) return null;
    return await ask(
      "Fai 2 domande-freno brevi e concrete in italiano per capire se vale la pena iniziare questa idea. Max 3 righe.",
      rawText
    );
  }

  async function shortenText(text) {
    return await ask(
      "Riassumi in massimo 4 punti ultra-brevi in italiano senza inventare nulla.",
      String(text || "").slice(0, 2000)
    );
  }

  async function shrinkMenuTask(taskTitle) {
    return await ask(
      "Riduci questo compito a un primo micro-passo fattibile in massimo 5 minuti. Rispondi in italiano con max 2 righe concrete.",
      String(taskTitle || "").slice(0, 400)
    );
  }

  async function renderOfflinePanel(container, opts = {}) {
    if (!container) return;
    const cfg = getConfig();
    if (!cfg.enabled || cfg.mode === "none") {
      container.innerHTML = "";
      return;
    }

    const escapeHtml = (s) =>
      String(s || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");

    const hasOffline = typeof window !== "undefined" && window.MorningOffline;
    const cachedDigest = hasOffline ? await window.MorningOffline.loadCache("latest_digest") : null;
    const cachedQuiz = hasOffline ? await window.MorningOffline.loadCache("tutor_quiz_pack") : null;
    const cachedLang = hasOffline ? await window.MorningOffline.loadCache("lang_sparring_pack") : null;
    const menuItems = [];
    if (cachedDigest && cachedDigest.menu) {
      ["piatto", "contorno", "dessert", "bonus"].forEach((k) => {
        const it = cachedDigest.menu[k];
        if (it && it.title) menuItems.push(String(it.title));
      });
    }

    container.innerHTML = `
      <div class="card" style="padding:12px;border:1px solid var(--line);margin-top:10px">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
          <strong style="font-size:0.9rem">Modalità Offline · AI Telefono</strong>
          <button type="button" class="btn btn-sm" data-p4b-unload="1">Scarica modello dalla RAM</button>
        </div>
        <p class="muted" style="font-size:0.78rem;margin:4px 0 8px">PC non raggiungibile: le note vengono salvate in coda IndexedDB e sincronizzate appena torni online.</p>
        <textarea data-p4b-input="1" rows="3" placeholder="Scrivi un'idea, una nota o incolla del testo..." style="width:100%;margin-bottom:8px"></textarea>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button type="button" class="btn btn-sm" data-p4b-action="presort">Pre-smista + 2 domande</button>
          <button type="button" class="btn btn-sm" data-p4b-action="summary">Riassumi breve</button>
          ${menuItems.length ? `<button type="button" class="btn btn-sm" data-p4b-action="shrink">Riduci a 5 min (Menu)</button>` : ""}
          ${(cachedQuiz || cachedLang) ? `<button type="button" class="btn btn-sm" data-p4b-action="quiz">Mini-quiz / Ripasso</button>` : ""}
        </div>
        <div data-p4b-out="1" style="margin-top:8px;font-size:0.84rem;white-space:pre-wrap"></div>
      </div>
    `;

    const outEl = container.querySelector("[data-p4b-out]");
    const inEl = container.querySelector("[data-p4b-input]");
    const unloadBtn = container.querySelector("[data-p4b-unload]");
    if (unloadBtn) {
      unloadBtn.onclick = async () => {
        unloadBtn.disabled = true;
        const res = await unloadModel();
        outEl.textContent = res.ok ? "Modello scaricato dalla RAM." : `Nessuno scaricamento: ${res.reason || "non disponibile"}`;
        unloadBtn.disabled = false;
      };
    }

    container.querySelectorAll("[data-p4b-action]").forEach((btn) => {
      btn.onclick = async () => {
        const action = btn.getAttribute("data-p4b-action");
        const text = (inEl && inEl.value ? inEl.value.trim() : "");
        btn.disabled = true;
        outEl.textContent = "Elaborazione locale sul telefono...";
        try {
          if (action === "presort") {
            if (!text) {
              outEl.textContent = "Inserisci prima un testo.";
              return;
            }
            const [sort, brake] = await Promise.all([preSort(text), devilAdvocate(text)]);
            if (hasOffline) {
              await window.MorningOffline.enqueue("capture", {
                raw_text: text,
                phone4b_presort: sort,
                phone4b_devil_advocate: brake,
                source: "phone4b_offline",
              });
            }
            outEl.innerHTML =
              `<strong>Salvato in coda offline.</strong>\n` +
              (sort ? `Bucket: <code>${escapeHtml(sort.bucket || "")}</code> · Tono: ${escapeHtml(sort.tone || "")}\n${escapeHtml(sort.hook || "")}\n` : "") +
              (brake ? `\n${escapeHtml(brake)}` : "");
          } else if (action === "summary") {
            if (!text) {
              outEl.textContent = "Incolla prima un testo da riassumere.";
              return;
            }
            const res = await shortenText(text);
            outEl.textContent = res || "Nessuna risposta dal modello locale.";
          } else if (action === "shrink") {
            const target = text || menuItems[0] || "";
            const res = await shrinkMenuTask(target);
            outEl.textContent = res ? `Micro-passo 5 min:\n${res}` : "Impossibile ridurre ora.";
          } else if (action === "quiz") {
            const pack = cachedQuiz || cachedLang;
            const rawPack = JSON.stringify(pack).slice(0, 1200);
            const res = await ask(
              "Crea 1 mini-domanda di ripasso rapida in italiano basata sui dati seguenti.",
              rawPack
            );
            outEl.textContent = res || "Nessun pack pronto o modello spento.";
          }
          if (typeof opts.onDone === "function") opts.onDone(action);
        } finally {
          btn.disabled = false;
        }
      };
    });
  }

  return {
    getConfig,
    saveConfig,
    getPresets,
    applyPreset,
    shouldBypassPhone,
    testConnection,
    unloadModel,
    ask,
    analyzeImageDraft,
    preSort,
    devilAdvocate,
    shortenText,
    shrinkMenuTask,
    renderOfflinePanel,
  };
})();

if (typeof window !== "undefined") {
  window.Phone4B = MorningPhone4B;
  window.MorningPhone4B = MorningPhone4B;
}
