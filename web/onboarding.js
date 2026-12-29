/* MorningAI — Wizard di Onboarding guidato a 6 step (saltabile) */
(() => {
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function openWizard(profile = {}, onDone = null) {
    let step = 0;
    const data = {
      app_name: profile.app_name || "Personal Hub",
      display_name: profile.display_name || "",
      locale: profile.locale || "it",
      currency: profile.currency || "EUR",
      location_name: profile.location_name || "",
      active_preset: profile.active_preset || "essential",
      rss_preset: profile.rss_preset || "neutral_tech",
      ai_mode: "zero_ai",
      load_demo: false,
    };

    let overlay = document.getElementById("maiOnboardOverlay");
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.id = "maiOnboardOverlay";
      overlay.style.cssText = "position:fixed;inset:0;z-index:9998;background:rgba(0,0,0,0.72);display:flex;align-items:center;justify-content:center;padding:16px;";
      document.body.appendChild(overlay);
    }

    const total = 6;
    const devMem = navigator.deviceMemory || "";
    const cores = navigator.hardwareConcurrency || "";
    const hasGpu = !!navigator.gpu;

    function renderStep() {
      const ap = window.MorningAppearance ? window.MorningAppearance.get() : { style: "swiss", theme: "dark", accent: "swiss_red" };
      let body = "";
      if (step === 0) {
        body = `
          <h3>1. Benvenuto &amp; Località</h3>
          <p class="muted" style="font-size:12.5px;margin:4px 0 10px;">I prezzi base di Cucina sono stime editabili finché non carichi scontrini reali.</p>
          <div style="display:grid;gap:8px;">
            <input id="obAppName" placeholder="Nome Hub" value="${esc(data.app_name)}" data-no-voice="true" />
            <input id="obDisplayName" placeholder="Il tuo nome (opzionale)" value="${esc(data.display_name)}" data-no-voice="true" />
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <select id="obLocale" style="flex:1;">
                <option value="it" ${data.locale === "it" ? "selected" : ""}>Italiano</option>
                <option value="en" ${data.locale === "en" ? "selected" : ""}>English</option>
              </select>
              <select id="obCurrency" style="flex:1;">
                ${["EUR", "USD", "GBP", "CHF"].map((c) => `<option value="${c}" ${data.currency === c ? "selected" : ""}>${c}</option>`).join("")}
              </select>
            </div>
            <input id="obLoc" placeholder="Città meteo opzionale (es. Milano)" value="${esc(data.location_name)}" data-no-voice="true" />
          </div>`;
      } else if (step === 1) {
        body = `
          <h3>2. Stile Grafico</h3>
          <div class="mai-style-grid" style="margin:8px 0;">
            ${(window.MorningAppearance ? window.MorningAppearance.STYLES : []).map((s) => `
              <button type="button" class="mai-style-card ${ap.style === s.id ? "active" : ""}" data-ob-style="${s.id}">
                <div style="font-weight:700;font-size:12.5px;">${esc(s.label)}</div>
                <div class="muted" style="font-size:11px;">${esc(s.desc)}</div>
              </button>`).join("")}
          </div>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <button type="button" class="btn sm ${ap.theme === "dark" ? "primary" : ""}" data-ob-theme="dark">Scura</button>
            <button type="button" class="btn sm ${ap.theme === "light" ? "primary" : ""}" data-ob-theme="light">Chiara</button>
          </div>
          <div class="mai-swatch-row" style="margin-top:10px;">
            ${(window.MorningAppearance ? window.MorningAppearance.ACCENTS : []).map((a) => `
              <button type="button" class="mai-swatch ${ap.accent === a.id ? "active" : ""}" data-ob-accent="${a.id}" title="${esc(a.label)}" style="background:${a.hex};"></button>`).join("")}
          </div>`;
      } else if (step === 2) {
        const presets = [
          ["essential", "Essenziale", "Giornata, agenda e meteo"],
          ["dev_portfolio", "Dev & Portfolio", "MorningAI, GitHub, Benchmark LLM, Data Lab"],
          ["home_kitchen", "Casa & Cucina", "Ricettario, spese, orto, manutenzione, meteo, armadio"],
          ["fitness_wellness", "Fitness & Benessere", "Palestra, cucina, umore, meteo, armadio"],
          ["leisure", "Tempo libero", "Film & serie, libri, giochi, orto"],
          ["all", "Tutti i moduli", "Attiva l'intero catalogo"],
        ];
        body = `
          <h3>3. Preset Moduli</h3>
          <div style="display:grid;gap:6px;margin-top:8px;">
            ${presets.map(([id, lbl, dsc]) => `
              <button type="button" class="mai-style-card ${data.active_preset === id ? "active" : ""}" data-ob-preset="${id}">
                <div style="font-weight:700;font-size:13px;">${lbl}</div>
                <div class="muted" style="font-size:11.5px;">${dsc}</div>
              </button>`).join("")}
          </div>`;
      } else if (step === 3) {
        body = `
          <h3>4. Motore IA</h3>
          <div style="display:grid;gap:6px;margin:8px 0;">
            ${[
              ["zero_ai", "Zero-IA (consigliato per iniziare)", "Tutti i moduli funzionano offline senza modelli."],
              ["phone_standalone", "Solo Telefono (Termux)", `1 modello compatto on-demand (RAM rilevata: ${devMem ? `~${devMem} GB` : "n/d"} · CPU ${cores || "n/d"} core).`],
              ["pc_local", "PC Locale", "Modelli completi su PC (llama.cpp / Ollama / LM Studio)."],
              ["hybrid_auto", "Ibrido Auto (PC → Telefono → Zero-IA)", `Usa il PC se online, altrimenti ripiega sul telefono o solo regole. WebGPU: ${hasGpu ? "sì" : "no"}.`],
            ].map(([m, l, d]) => `
              <button type="button" class="mai-style-card ${data.ai_mode === m ? "active" : ""}" data-ob-ai="${m}">
                <div style="font-weight:700;font-size:13px;">${l}</div>
                <div class="muted" style="font-size:11.5px;">${d}</div>
              </button>`).join("")}
          </div>`;
      } else if (step === 4) {
        body = `
          <h3>5. Feed Notizie</h3>
          <div style="display:grid;gap:6px;margin-top:8px;">
            ${[
              ["neutral_tech", "Tech & Programmazione", "Hacker News, Ars Technica, Python Insider"],
              ["general_curiosity", "Curiosità & Scienza", "Il Post, Aeon, Quanta Magazine"],
              ["data_ai", "Data & AI", "Simon Willison, Hugging Face, DuckDB"],
              ["empty", "Parti vuoto", "Aggiungi i tuoi feed più tardi"],
            ].map(([id, l, d]) => `
              <button type="button" class="mai-style-card ${data.rss_preset === id ? "active" : ""}" data-ob-rss="${id}">
                <div style="font-weight:700;font-size:13px;">${l}</div>
                <div class="muted" style="font-size:11.5px;">${d}</div>
              </button>`).join("")}
          </div>`;
      } else {
        body = `
          <h3>6. Dati iniziali</h3>
          <div style="display:grid;gap:8px;margin-top:8px;">
            <button type="button" class="mai-style-card ${!data.load_demo ? "active" : ""}" data-ob-demo="0">
              <div style="font-weight:700;font-size:13px;">Parti pulito</div>
              <div class="muted" style="font-size:11.5px;">Cataloghi seed pronti, nessuna voce personale finta.</div>
            </button>
            <button type="button" class="mai-style-card ${data.load_demo ? "active" : ""}" data-ob-demo="1">
              <div style="font-weight:700;font-size:13px;">Carica dati demo ([DEMO])</div>
              <div class="muted" style="font-size:11.5px;">Rimovibili in 1 click da Impostazioni senza toccare dati reali.</div>
            </button>
          </div>`;
      }

      overlay.innerHTML = `
        <div class="panel" style="width:100%;max-width:520px;max-height:92vh;overflow:auto;padding:18px;border:1px solid var(--line-strong);">
          <div style="height:4px;background:var(--bg-elevated);margin-bottom:12px;">
            <div style="height:100%;width:${Math.round(((step + 1) / total) * 100)}%;background:var(--accent);"></div>
          </div>
          ${body}
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:16px;padding-top:10px;border-top:1px solid var(--line);">
            <button type="button" class="btn sm ghost" id="obSkip">Salta</button>
            <div style="display:flex;gap:8px;">
              ${step > 0 ? `<button type="button" class="btn sm" id="obBack">Indietro</button>` : ""}
              <button type="button" class="btn sm primary" id="obNext">${step === total - 1 ? "Completa setup" : "Avanti"}</button>
            </div>
          </div>
        </div>`;

      function captureStep0() {
        const an = document.getElementById("obAppName");
        if (an) data.app_name = an.value.trim() || "Personal Hub";
        const dn = document.getElementById("obDisplayName");
        if (dn) data.display_name = dn.value.trim();
        const lc = document.getElementById("obLocale");
        if (lc) data.locale = lc.value;
        const cr = document.getElementById("obCurrency");
        if (cr) data.currency = cr.value;
        const lo = document.getElementById("obLoc");
        if (lo) data.location_name = lo.value.trim();
      }

      overlay.querySelectorAll("[data-ob-style]").forEach((b) => b.onclick = () => {
        if (window.MorningAppearance) window.MorningAppearance.set({ style: b.dataset.obStyle });
        renderStep();
      });
      overlay.querySelectorAll("[data-ob-theme]").forEach((b) => b.onclick = () => {
        if (window.MorningAppearance) window.MorningAppearance.set({ theme: b.dataset.obTheme });
        renderStep();
      });
      overlay.querySelectorAll("[data-ob-accent]").forEach((b) => b.onclick = () => {
        if (window.MorningAppearance) window.MorningAppearance.set({ accent: b.dataset.obAccent });
        renderStep();
      });
      overlay.querySelectorAll("[data-ob-preset]").forEach((b) => b.onclick = () => { data.active_preset = b.dataset.obPreset; renderStep(); });
      overlay.querySelectorAll("[data-ob-ai]").forEach((b) => b.onclick = () => { data.ai_mode = b.dataset.obAi; renderStep(); });
      overlay.querySelectorAll("[data-ob-rss]").forEach((b) => b.onclick = () => { data.rss_preset = b.dataset.obRss; renderStep(); });
      overlay.querySelectorAll("[data-ob-demo]").forEach((b) => b.onclick = () => { data.load_demo = b.dataset.obDemo === "1"; renderStep(); });

      const finish = async () => {
        if (step === 0) captureStep0();
        try {
          await fetch("/api/v1/onboarding/complete", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
            body: JSON.stringify(data),
          });
        } catch (_) {}
        overlay.remove();
        if (typeof onDone === "function") onDone(data);
      };

      document.getElementById("obSkip").onclick = finish;
      const bb = document.getElementById("obBack");
      if (bb) bb.onclick = () => { if (step === 0) captureStep0(); step = Math.max(0, step - 1); renderStep(); };
      document.getElementById("obNext").onclick = () => {
        if (step === 0) captureStep0();
        if (step < total - 1) { step += 1; renderStep(); }
        else finish();
      };
    }

    renderStep();
  }

  window.MorningOnboarding = { openWizard };
})();
