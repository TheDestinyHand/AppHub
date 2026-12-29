/* MorningAI — Barra condivisa ciclo di vita cataloghi (↻ Aggiorna novità + Eliminati/Bloccati) */
(() => {
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function mountToolbar(el, host, pluginId, onChanged) {
    if (!el || !host || !pluginId) return;
    let dismissed = [];
    try {
      const res = await host.api(`/api/p/${pluginId}/catalog/dismissed`);
      dismissed = (res && res.items) || [];
    } catch (_) {}

    el.innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:6px 0;">
        <button type="button" class="btn sm ghost" data-cat-refresh="1">↻ Aggiorna novità</button>
        <button type="button" class="btn sm ghost" data-cat-dismissed-toggle="1">Eliminati / Bloccati (${dismissed.length})</button>
        <span data-cat-status="1" class="muted" style="font-size:11.5px;font-variant-numeric:tabular-nums;"></span>
      </div>
      <div data-cat-dismissed-box="1" class="panel hidden" style="margin-top:6px;">
        <div style="font-size:12px;font-weight:700;margin-bottom:6px;">Voci eliminate / bloccate</div>
        ${dismissed.length
          ? dismissed.map((it) => `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 0;border-top:1px solid var(--line);font-size:12px;">
              <span>${esc(it.title)} <span class="muted">(${esc(it.item_key)})</span></span>
              <button type="button" class="btn sm ghost" data-cat-restore="${esc(it.item_key)}">Ripristina</button>
            </div>`).join("")
          : `<div class="muted" style="font-size:12px;">Nessuna voce bloccata.</div>`}
      </div>`;

    const statusEl = el.querySelector("[data-cat-status]");
    const boxEl = el.querySelector("[data-cat-dismissed-box]");
    el.querySelector("[data-cat-refresh]").onclick = async () => {
      statusEl.textContent = "Aggiornamento in corso…";
      try {
        const res = await host.api(`/api/p/${pluginId}/catalog/refresh`, { method: "POST", body: "{}" });
        statusEl.style.color = "var(--ok)";
        statusEl.textContent = `+${res.added || 0} nuovi · -${res.pruned || 0} puliti`;
        if (typeof onChanged === "function") onChanged(res);
      } catch (err) {
        statusEl.style.color = "var(--accent-text)";
        statusEl.textContent = "Errore aggiornamento: " + (err.message || err);
      }
    };
    el.querySelector("[data-cat-dismissed-toggle]").onclick = () => {
      boxEl.classList.toggle("hidden");
    };
    el.querySelectorAll("[data-cat-restore]").forEach((btn) => {
      btn.onclick = async () => {
        const key = btn.dataset.catRestore;
        try {
          await host.api(`/api/p/${pluginId}/catalog/dismissed/restore`, {
            method: "POST",
            body: JSON.stringify({ item_key: key }),
          });
          if (typeof onChanged === "function") onChanged({ restored: key });
          mountToolbar(el, host, pluginId, onChanged);
        } catch (err) {
          statusEl.style.color = "var(--accent-text)";
          statusEl.textContent = "Errore ripristino: " + (err.message || err);
        }
      };
    });
  }

  async function dismissItem(host, pluginId, payload) {
    return host.api(`/api/p/${pluginId}/catalog/dismiss`, {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  function renderSynopsisBlock(text, lang) {
    const t = String(text || "").trim();
    if (!t) return "";
    const isEn = String(lang || "").toLowerCase() === "en";
    const badge = isEn ? `<span class="badge" style="font-size:9px;margin-right:5px;">EN</span>` : "";
    return `<div style="font-size:12.5px;line-height:1.48;margin-top:6px;color:var(--text-muted);">${badge}${esc(t)}</div>`;
  }

  window.MorningCatalogUI = { mountToolbar, dismissItem, renderSynopsisBlock };
})();
