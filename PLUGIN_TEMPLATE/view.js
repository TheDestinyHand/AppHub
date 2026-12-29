// Skeleton UI minimo per un plugin Personal Hub
export function mount(container, host) {
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  async function load() {
    const res = await host.api("/api/p/esempio_plugin/notes");
    container.innerHTML = `
      <div class="panel">
        <h3>Plugin Esempio</h3>
        <div style="display:flex;gap:8px;margin-bottom:10px;">
          <input id="epText" type="text" placeholder="Scrivi una nota…" style="flex:1;" />
          <button id="epAdd" class="btn sm primary">Aggiungi</button>
        </div>
        ${(res.notes || []).map((n) => `<div style="padding:6px 0;border-top:var(--border);">${esc(n.text)}</div>`).join("") || `<div class="muted">Nessuna nota.</div>`}
      </div>`;
    container.querySelector("#epAdd").onclick = async () => {
      const val = container.querySelector("#epText").value.trim();
      if (!val) return;
      await host.api("/api/p/esempio_plugin/notes", { method: "POST", body: JSON.stringify({ text: val }) });
      load();
    };
  }
  load();
  return () => {};
}
