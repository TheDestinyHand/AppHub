// Sub-app a schermo intero: Libri & Lettura (Scopri · Libreria · Dati & Grafici · Citazioni)
export async function mount(container, host) {
  const TABS = [
    { id: "scopri", label: "Scopri" },
    { id: "libreria", label: "Libreria" },
    { id: "dati", label: "Dati & Grafici" },
    { id: "citazioni", label: "Citazioni" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  const MOOD_CHIPS = ["Comico", "Giallo", "Sci-Fi", "Leggero", "Saggio pratico", "Classico"];
  const STATUS_LABELS = { to_read: "Da leggere", reading: "In lettura", read: "Letto", dropped: "Abbandonato" };

  const st = {
    tab: validIds.has(host.initialTab) ? host.initialTab : "scopri",
    recKind: "tutti",
    recLen: "", // "" | "short" | "mid" | "long"
    recMood: "",
    recUseLlm: true,
    recExcluded: [],
    recData: null,
    recLoading: false,
    books: [],
    filtStatus: "",
    filtSearch: "",
    showAdd: false,
    extResults: [],
    extNote: "",
    umoreBooks: [],
    umoreLoaded: false,
    openQuotesBookId: null,
    editBookId: null,
    bookQuotes: [],
    allQuotes: [],
    quotesSearch: "",
    analytics: null,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function loadBooks() {
    const qs = new URLSearchParams();
    if (st.filtStatus) qs.set("status", st.filtStatus);
    if (st.filtSearch) qs.set("q", st.filtSearch);
    const res = await host.api(`/api/p/libri/books?${qs.toString()}`);
    st.books = res.books || [];
  }

  async function loadBookQuotes(bid) {
    st.openQuotesBookId = bid;
    const res = await host.api(`/api/p/libri/books/${bid}/quotes`);
    st.bookQuotes = res.quotes || [];
  }

  async function loadAllQuotes() {
    const qs = st.quotesSearch ? `?q=${encodeURIComponent(st.quotesSearch)}` : "";
    const res = await host.api(`/api/p/libri/quotes${qs}`);
    st.allQuotes = res.quotes || [];
  }

  async function loadAnalytics() {
    st.analytics = await host.api("/api/p/libri/analytics");
  }

  async function runRecommend(appendExclude = false) {
    if (!appendExclude) st.recExcluded = [];
    else if (st.recData) {
      const prev = [...(st.recData.to_read_picks || []), ...(st.recData.discoveries || [])].map((x) => x.title);
      st.recExcluded = Array.from(new Set([...st.recExcluded, ...prev]));
    }
    const body = {
      kind: st.recKind,
      mood_override: st.recMood,
      use_llm: st.recUseLlm,
      exclude_titles: st.recExcluded,
    };
    if (st.recLen === "short") body.max_pages = 200;
    else if (st.recLen === "mid") { body.min_pages = 200; body.max_pages = 400; }
    else if (st.recLen === "long") body.min_pages = 400;

    st.recLoading = true;
    render();
    try {
      st.recData = await host.api("/api/p/libri/recommend", { method: "POST", body: JSON.stringify(body) });
    } catch (err) {
      host.toast(`Errore suggerimenti: ${err.message || err}`);
    } finally {
      st.recLoading = false;
      render();
    }
  }

  function renderStars(bookId, rating) {
    const r = Number(rating || 0);
    const stars = [1, 2, 3, 4, 5].map((n) => `
      <button type="button" class="mai-star-btn ${n <= r ? "is-on" : ""}" data-rate-id="${bookId}" data-rate-val="${n === r ? 0 : n}"
        title="${n === r ? "Clicca per azzerare" : `${n}/5 stelle`}">★</button>`).join("");
    const clearBtn = r > 0 ? `<button type="button" class="mai-rating-clear" data-rate-id="${bookId}" data-rate-val="0">× Azzera voto</button>` : "";
    return `<div class="mai-rating-bar"><span class="mai-stars">${stars}</span>${clearBtn}</div>`;
  }

  function renderScopri() {
    const picks = (st.recData && st.recData.to_read_picks) || [];
    const discs = (st.recData && st.recData.discoveries) || [];

    const renderCard = (p, isDisc) => `
      <div style="padding:10px;border:var(--border);background:var(--bg-elevated);margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div>
            <strong>${esc(p.title)}</strong>
            ${p.is_auto_fresh ? `<span class="badge" style="font-size:9px;margin-left:4px;border-color:var(--accent);color:var(--accent-text);">NUOVO</span>` : ""}
            ${p.author ? `<span class="muted" style="font-size:12px;"> — ${esc(p.author)}</span>` : ""}
            <div class="muted" style="font-size:11.5px;margin-top:2px;font-variant-numeric:tabular-nums;">
              ${(p.genres || []).join(" · ")} ${p.pages ? `· ${p.pages} pag` : ""} ${p.year ? `· ${p.year}` : ""}
            </div>
          </div>
          <div style="display:flex;gap:4px;">
            <button class="btn sm ghost" data-fb-log="${p.log_id}" data-fb-val="1">👍</button>
            <button class="btn sm ghost" data-fb-log="${p.log_id}" data-fb-val="-1">👎</button>
          </div>
        </div>
        ${p.synopsis_it ? (window.MorningCatalogUI ? window.MorningCatalogUI.renderSynopsisBlock(p.synopsis_it, p.synopsis_lang) : `<div style="font-size:12.5px;margin:6px 0;color:var(--text-muted);">${esc(p.synopsis_it)}</div>`) : ""}
        ${p.reason_it ? `<div class="muted" style="font-size:11.5px;margin:6px 0;"><em>${esc(p.reason_it)}</em></div>` : ""}
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
          ${isDisc
            ? `<button class="btn sm primary" data-add-disc='${esc(JSON.stringify(p))}' data-add-st="to_read">+ Da leggere</button>
               <button class="btn sm" data-add-disc='${esc(JSON.stringify(p))}' data-add-st="read">Già letto</button>`
            : `<button class="btn sm primary" data-quick-st="${p.book_id}" data-new-st="reading">Inizia ora</button>
               <button class="btn sm" data-quick-st="${p.book_id}" data-new-st="read">Già letto</button>`
          }
        </div>
        <div class="mai-card-danger-action">
          <button type="button" class="btn sm ghost" style="color:var(--danger);" data-lb-dismiss='${esc(JSON.stringify(isDisc ? { title: p.title, genres: p.genres || [] } : { id: p.book_id }))}'>✕ Elimina</button>
        </div>
      </div>`;

    return `
      <div id="lbCatalogToolbar"></div>
      <div class="card">
        <span class="label">Tipo &amp; Lunghezza</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 10px;">
          ${[["tutti", "Tutti"], ["narrativa", "Narrativa"], ["saggistica", "Saggistica"]].map(([v, l]) =>
            `<button class="btn sm ${st.recKind === v ? "primary" : ""}" data-rec-kind="${v}">${l}</button>`
          ).join("")}
          <span style="width:1px;background:var(--line);margin:0 4px;"></span>
          ${[["", "Qualsiasi"], ["short", "≤200 pag"], ["mid", "200–400"], ["long", "400+"]].map(([v, l]) =>
            `<button class="btn sm ${st.recLen === v ? "primary" : "ghost"}" data-rec-len="${v}">${l}</button>`
          ).join("")}
        </div>

        <span class="label">Voglia del momento (priorità assoluta)</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 8px;">
          ${MOOD_CHIPS.map((c) => `
            <button class="btn sm ${st.recMood.toLowerCase() === c.toLowerCase() ? "primary" : "ghost"}" data-mood-chip="${esc(c)}">${esc(c)}</button>
          `).join("")}
          ${st.recMood ? `<button class="btn sm ghost" id="lbClearMood">× Reset</button>` : ""}
        </div>

        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <input id="lbMoodInp" type="text" class="input" style="flex:1;min-width:200px;"
            placeholder="Es. comico leggero, breve ≤200 pag, giallo classico…" value="${esc(st.recMood)}" />
          <label style="font-size:12px;display:flex;align-items:center;gap:4px;">
            <input type="checkbox" id="lbUseLlm" ${st.recUseLlm ? "checked" : ""} /> Scoperte IA
          </label>
          <button class="btn sm primary" id="lbRecGo" ${st.recLoading ? "disabled" : ""}>${st.recLoading ? "Cerco…" : "Consigliami"}</button>
          ${st.recData ? `<button class="btn sm" id="lbRecMore" ${st.recLoading ? "disabled" : ""}>Rigenera</button>` : ""}
        </div>
      </div>

      ${st.recData ? `
        <div class="card">
          <span class="label">Dalla tua lista Da leggere (${picks.length})</span>
          <div style="margin-top:8px;">
            ${picks.length ? picks.map((p) => renderCard(p, false)).join("") : `<div class="muted" style="font-size:12.5px;">Nessun libro compatibile nella lista Da leggere.</div>`}
          </div>
        </div>
        ${discs.length ? `
          <div class="card">
            <span class="label">Nuove proposte IA (${discs.length})</span>
            <div style="margin-top:8px;">${discs.map((p) => renderCard(p, true)).join("")}</div>
          </div>` : ""}
      ` : `<div class="card muted">Scegli tipo, lunghezza o voglia del momento e premi <strong>Consigliami</strong>.</div>`}`;
  }

  function renderLibreria() {
    return `
      <div class="card">
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <select id="lbFiltStatus" class="input" style="max-width:140px;">
            <option value="">Tutti gli stati</option>
            ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${st.filtStatus === k ? "selected" : ""}>${l}</option>`).join("")}
          </select>
          <input id="lbSearchInp" type="search" class="input" style="flex:1;min-width:160px;" placeholder="Cerca titolo o autore…" value="${esc(st.filtSearch)}" />
          <button class="btn sm ghost" id="lbLoadUmoreBtn">Da Umore &amp; Mente</button>
          <button class="btn sm primary" id="lbToggleAdd">${st.showAdd ? "Chiudi" : "+ Aggiungi"}</button>
        </div>

        ${st.umoreLoaded ? `
          <div style="margin-top:10px;padding:10px;border:var(--border);background:var(--bg-elevated);">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <span class="label" style="margin:0;">Libri consigliati da Umore &amp; Mente (${st.umoreBooks.length})</span>
              <button class="btn sm ghost" id="lbCloseUmore">×</button>
            </div>
            ${st.umoreBooks.length ? st.umoreBooks.map((u, i) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:5px 0;border-bottom:1px solid var(--line);font-size:12px;">
                <span><strong>${esc(u.title)}</strong> ${u.author ? `— ${esc(u.author)}` : ""}</span>
                <button class="btn sm primary" data-imp-umore="${i}">+ Da leggere</button>
              </div>`).join("") : `<div class="muted" style="font-size:12px;">Nessun libro disponibile da Umore &amp; Mente.</div>`}
          </div>` : ""}

        ${st.showAdd ? `
          <div style="padding:10px;border:1px solid var(--accent);margin-top:10px;">
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
              <input id="lbExtQ" type="search" class="input" style="flex:1;min-width:180px;" placeholder="Cerca su Open Library (titolo/autore/ISBN)…" />
              <button class="btn sm" id="lbExtGo">Cerca Open Library</button>
            </div>
            ${st.extNote ? `<div class="muted" style="font-size:11.5px;margin-bottom:6px;">${esc(st.extNote)}</div>` : ""}
            ${st.extResults.length ? `
              <div style="margin-bottom:10px;max-height:170px;overflow-y:auto;border:var(--border);padding:6px;">
                ${st.extResults.map((r, i) => `
                  <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px solid var(--line);font-size:12px;">
                    <span><strong>${esc(r.title)}</strong> — ${esc(r.author)} (${r.year || "?"}, ${r.pages}p)</span>
                    <button class="btn sm primary" data-imp-ol="${i}">+ Importa</button>
                  </div>`).join("")}
              </div>` : ""}
            <span class="label">Inserimento manuale</span>
            <div class="grid-2" style="gap:6px;margin-top:6px;">
              <input id="lbAddTitle" type="text" class="input" placeholder="Titolo *" />
              <input id="lbAddAuthor" type="text" class="input" placeholder="Autore" />
              <input id="lbAddYear" type="number" class="input" placeholder="Anno" />
              <input id="lbAddPages" type="number" class="input" placeholder="Pagine" />
              <input id="lbAddGenres" type="text" class="input" placeholder="Generi (es. narrativa, giallo)" />
              <select id="lbAddFormat" class="input">
                <option value="cartaceo">Cartaceo</option>
                <option value="ebook">Ebook</option>
                <option value="audiolibro">Audiolibro</option>
              </select>
            </div>
            <button class="btn sm primary" id="lbSaveManual" style="margin-top:8px;">Salva libro</button>
          </div>` : ""}
      </div>

      <div class="card">
        <span class="label">I tuoi libri (${st.books.length})</span>
        ${st.books.map((b) => `
          <div style="padding:10px 0;border-bottom:1px solid var(--line);">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
              <div style="flex:1;min-width:200px;">
                <div style="font-weight:700;">${esc(b.title)} <span class="muted" style="font-weight:400;">— ${esc(b.author)}</span></div>
                <div class="muted" style="font-size:11.5px;margin-top:2px;font-variant-numeric:tabular-nums;">
                  ${(b.genres || []).join(" · ")} · ${b.pages} pag · ${esc(b.format)} ${b.year ? `· ${b.year}` : ""}
                </div>
                ${b.status === "reading" ? `
                  <div style="margin-top:6px;max-width:340px;">
                    <div style="display:flex;justify-content:space-between;font-size:11px;font-variant-numeric:tabular-nums;margin-bottom:2px;">
                      <span>Pag ${b.current_page} / ${b.pages || "?"}</span>
                      <strong>${b.progress_pct}%</strong>
                    </div>
                    <div style="height:6px;background:var(--bg-elevated);border:1px solid var(--line);">
                      <div style="height:100%;width:${b.progress_pct}%;background:var(--accent);"></div>
                    </div>
                    <div style="display:flex;gap:4px;margin-top:4px;align-items:center;">
                      <input type="number" min="0" max="${b.pages || 9999}" class="input" data-pg-inp="${b.id}" value="${b.current_page}" style="width:74px;padding:2px 6px;font-size:11.5px;" />
                      <button class="btn sm" data-pg-save="${b.id}">Aggiorna pag</button>
                      <button class="btn sm primary" data-pg-plus="${b.id}">+20p</button>
                    </div>
                  </div>` : ""}
              </div>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <select class="input" data-ch-st="${b.id}" style="width:auto;padding:3px 6px;font-size:11.5px;">
                  ${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${b.status === k ? "selected" : ""}>${l}</option>`).join("")}
                </select>
                <button class="btn sm ghost" data-edit-book="${b.id}">Modifica</button>
                <button class="btn sm ghost" data-open-quotes="${b.id}">Citazioni</button>
              </div>
            </div>
            ${renderStars(b.id, b.rating)}
            ${st.editBookId === b.id ? `
              <div style="margin-top:8px;padding:10px;border:1px solid var(--accent);background:var(--bg-elevated);">
                <div class="grid-2" style="gap:6px;">
                  <input id="ebTitle" type="text" class="input" value="${esc(b.title)}" placeholder="Titolo" />
                  <input id="ebAuthor" type="text" class="input" value="${esc(b.author)}" placeholder="Autore" />
                  <input id="ebYear" type="number" class="input" value="${b.year || ""}" placeholder="Anno" />
                  <input id="ebPages" type="number" class="input" value="${b.pages || 0}" placeholder="Pagine" />
                  <input id="ebGenres" type="text" class="input" value="${esc((b.genres || []).join(", "))}" placeholder="Generi" />
                  <select id="ebFormat" class="input">${["cartaceo", "ebook", "audiolibro"].map((f) => `<option value="${f}" ${b.format === f ? "selected" : ""}>${f}</option>`).join("")}</select>
                  <input id="ebLang" type="text" class="input" value="${esc(b.language || "it")}" placeholder="Lingua" />
                  <input id="ebIsbn" type="text" class="input" value="${esc(b.isbn || "")}" placeholder="ISBN" />
                </div>
                <textarea id="ebSyn" class="input" style="margin-top:6px;min-height:54px;" placeholder="Sinossi">${esc(b.synopsis_it || "")}</textarea>
                <div style="display:flex;justify-content:flex-end;gap:6px;margin-top:6px;">
                  <button class="btn sm ghost" id="ebCancel">Annulla</button>
                  <button class="btn sm primary" data-save-edit-book="${b.id}">Salva</button>
                </div>
              </div>` : ""}
            <div class="mai-card-danger-action">
              <button class="btn sm ghost" data-del-book="${b.id}">Elimina</button>
            </div>
            ${st.openQuotesBookId === b.id ? `
              <div style="margin-top:8px;padding:8px;border:var(--border);background:var(--bg-elevated);">
                <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
                  <input id="lbNewQuoteTxt" type="text" class="input" style="flex:1;min-width:180px;" placeholder="Frase o passaggio da salvare…" />
                  <input id="lbNewQuotePg" type="number" class="input" style="width:68px;" placeholder="Pag" />
                  <button class="btn sm primary" data-add-quote="${b.id}">+ Salva</button>
                </div>
                ${st.bookQuotes.map((q) => `
                  <div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--line);font-size:12px;">
                    <span>“${esc(q.quote_text)}” ${q.page_num ? `<span class="muted">(p. ${q.page_num})</span>` : ""}</span>
                    <button class="btn sm ghost" data-del-quote="${q.id}">×</button>
                  </div>`).join("") || `<div class="muted" style="font-size:11.5px;">Nessuna citazione salvata per questo libro.</div>`}
              </div>` : ""}
          </div>`).join("") || `<div class="muted">Nessun libro trovato.</div>`}
      </div>`;
  }

  function renderBars(rows, lk, vk) {
    if (!rows || !rows.length) return `<div class="muted" style="font-size:12px;">Nessun dato ancora.</div>`;
    const maxV = Math.max(1, ...rows.map((r) => Number(r[vk] || 0)));
    return rows.map((r) => `
      <div style="margin:5px 0;font-size:12px;font-variant-numeric:tabular-nums;">
        <div style="display:flex;justify-content:space-between;"><span>${esc(r[lk])}</span><strong>${r[vk]}</strong></div>
        <div style="height:6px;background:var(--bg-elevated);margin-top:2px;">
          <div style="height:100%;width:${Math.round((Number(r[vk] || 0) / maxV) * 100)}%;background:var(--accent);"></div>
        </div>
      </div>`).join("");
  }

  function renderMonthlySvg(months) {
    if (!months || !months.length) return `<div class="muted" style="font-size:12px;">Nessun dato.</div>`;
    const maxP = Math.max(100, ...months.map((m) => m.pages));
    const bars = months.map((m, i) => {
      const x = 10 + i * 24;
      const h = Math.max(2, Math.round((m.pages / maxP) * 52));
      const y = 66 - h;
      return `
        <rect x="${x}" y="${y}" width="16" height="${h}" fill="${m.pages ? "var(--accent)" : "var(--line)"}"><title>${m.month}: ${m.books} libri (${m.pages} pag)</title></rect>
        <text x="${x + 8}" y="79" text-anchor="middle" fill="var(--text-muted)" font-size="7.5">${m.month.slice(5)}</text>`;
    }).join("");
    return `<svg class="svg-chart" viewBox="0 0 304 86"><line x1="8" y1="66" x2="298" y2="66" stroke="var(--line-strong)" stroke-width="1"/>${bars}</svg>`;
  }

  function renderDati() {
    const a = st.analytics;
    if (!a) return `<div class="card muted">Caricamento statistiche…</div>`;
    const goal = a.goal || { year: new Date().getFullYear(), target_books: 12 };
    const pct = Math.min(100, Math.round((a.read_this_year / Math.max(1, goal.target_books)) * 100));
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
          <span class="label" style="margin:0;">Obiettivo ${goal.year}: <strong style="color:var(--accent-text);font-variant-numeric:tabular-nums;">${a.read_this_year} / ${goal.target_books} libri (${pct}%)</strong></span>
          <div style="display:flex;gap:6px;align-items:center;">
            <input id="lbGoalInp" type="number" min="1" class="input" value="${goal.target_books}" style="width:68px;padding:3px 6px;font-size:12px;" />
            <button class="btn sm" id="lbSaveGoal">Aggiorna obiettivo</button>
          </div>
        </div>
        <div style="height:8px;background:var(--bg-elevated);border:1px solid var(--line);">
          <div style="height:100%;width:${pct}%;background:var(--accent);"></div>
        </div>
      </div>

      <div class="grid-3" style="gap:8px;margin-bottom:10px;font-variant-numeric:tabular-nums;">
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">PAGINE TOTALI</div>
          <div style="font-size:22px;font-weight:800;color:var(--accent-text);">${a.pages_total}</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">MEDIA PAG / GIORNI</div>
          <div style="font-size:18px;font-weight:700;">${a.avg_pages_per_book}p · ${a.avg_days_per_book}g</div>
        </div>
        <div class="card" style="margin:0;padding:10px 12px;">
          <div class="muted" style="font-size:11px;">MEDIA VOTI · CITAZIONI</div>
          <div style="font-size:18px;font-weight:700;">${a.avg_rating || "—"}★ · ${a.quotes_count}</div>
        </div>
      </div>

      <div class="grid-2" style="gap:10px;margin-bottom:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Pagine lette per mese (12 mesi)</span>
          ${renderMonthlySvg(a.monthly_trend)}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Generi letti</span>
          ${renderBars(a.by_genre, "genre", "count")}
        </div>
      </div>

      <div class="grid-2" style="gap:10px;">
        <div class="card" style="margin:0;">
          <span class="label">Distribuzione voti (1–5★)</span>
          ${renderBars((a.rating_distribution || []).map((x) => ({ lbl: `${x.stars}★`, count: x.count })), "lbl", "count")}
        </div>
        <div class="card" style="margin:0;">
          <span class="label">Formati &amp; Top Autori</span>
          ${renderBars(a.by_format, "format", "count")}
          <div style="margin-top:8px;">${renderBars(a.top_authors, "author", "count")}</div>
        </div>
      </div>`;
  }

  function renderCitazioni() {
    return `
      <div class="card">
        <div style="display:flex;gap:8px;align-items:center;">
          <input id="lbQSearch" type="search" class="input" style="flex:1;" placeholder="Cerca tra tutte le citazioni salvate…" value="${esc(st.quotesSearch)}" />
        </div>
      </div>
      <div class="card">
        <span class="label">Bacheca Citazioni (${st.allQuotes.length})</span>
        ${st.allQuotes.map((q) => `
          <div style="padding:10px 0;border-bottom:1px solid var(--line);">
            <div style="font-size:14px;font-style:italic;">“${esc(q.quote_text)}”</div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-top:4px;">
              <span class="muted" style="font-size:11.5px;"><strong>${esc(q.book_title)}</strong> — ${esc(q.book_author)} ${q.page_num ? `· pag. ${q.page_num}` : ""}</span>
              <button class="btn sm ghost" data-del-quote-global="${q.id}">×</button>
            </div>
          </div>`).join("") || `<div class="muted">Nessuna citazione salvata. Apri un libro in Libreria e clicca "Citazioni".</div>`}
      </div>`;
  }

  function render() {
    if (st.tab === "scopri") container.innerHTML = renderScopri();
    else if (st.tab === "libreria") container.innerHTML = renderLibreria();
    else if (st.tab === "dati") container.innerHTML = renderDati();
    else container.innerHTML = renderCitazioni();
    bind();
  }

  function bind() {
    // Scopri
    const catTb = container.querySelector("#lbCatalogToolbar");
    if (catTb && window.MorningCatalogUI) {
      window.MorningCatalogUI.mountToolbar(catTb, host, "libri", () => loadBooks());
    }
    container.querySelectorAll("[data-lb-dismiss]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await window.MorningCatalogUI.dismissItem(host, "libri", JSON.parse(b.dataset.lbDismiss));
        host.toast("Eliminato e bloccato dai futuri consigli.");
        await loadBooks();
        if (st.recData) { await runRecommend(false); }
      } catch (err) {
        host.toast(err.message || "Impossibile eliminare");
      }
    }));
    container.querySelectorAll("[data-rec-kind]").forEach((b) => b.addEventListener("click", () => { st.recKind = b.dataset.recKind; render(); }));
    container.querySelectorAll("[data-rec-len]").forEach((b) => b.addEventListener("click", () => { st.recLen = b.dataset.recLen; render(); }));
    container.querySelectorAll("[data-mood-chip]").forEach((b) => b.addEventListener("click", () => {
      st.recMood = st.recMood.toLowerCase() === b.dataset.moodChip.toLowerCase() ? "" : b.dataset.moodChip;
      render();
    }));
    const clM = container.querySelector("#lbClearMood");
    if (clM) clM.addEventListener("click", () => { st.recMood = ""; render(); });
    const mInp = container.querySelector("#lbMoodInp");
    if (mInp) mInp.addEventListener("input", (e) => { st.recMood = e.target.value; });
    const uLlm = container.querySelector("#lbUseLlm");
    if (uLlm) uLlm.addEventListener("change", (e) => { st.recUseLlm = e.target.checked; });
    const rGo = container.querySelector("#lbRecGo");
    if (rGo) rGo.addEventListener("click", () => runRecommend(false));
    const rMore = container.querySelector("#lbRecMore");
    if (rMore) rMore.addEventListener("click", () => runRecommend(true));

    container.querySelectorAll("[data-fb-log]").forEach((b) => b.addEventListener("click", async () => {
      await host.api("/api/p/libri/recommend/feedback", { method: "POST", body: JSON.stringify({ log_id: Number(b.dataset.fbLog), feedback: Number(b.dataset.fbVal) }) });
      host.toast(Number(b.dataset.fbVal) > 0 ? "Preferenza salvata 👍" : "Escluso dai futuri consigli 👎");
    }));
    container.querySelectorAll("[data-quick-st]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/libri/books/${Number(b.dataset.quickSt)}`, { method: "PATCH", body: JSON.stringify({ status: b.dataset.newSt }) });
      host.toast("Stato aggiornato");
      await loadBooks();
    }));
    container.querySelectorAll("[data-add-disc]").forEach((b) => b.addEventListener("click", async () => {
      const obj = JSON.parse(b.dataset.addDisc);
      obj.status = b.dataset.addSt;
      obj.external_source = "llm";
      await host.api("/api/p/libri/books", { method: "POST", body: JSON.stringify(obj) });
      host.toast("Libro salvato");
      await loadBooks();
    }));

    // Libreria
    const fSt = container.querySelector("#lbFiltStatus");
    if (fSt) fSt.addEventListener("change", async (e) => { st.filtStatus = e.target.value; await loadBooks(); render(); });
    const fSr = container.querySelector("#lbSearchInp");
    if (fSr) fSr.addEventListener("input", async (e) => { st.filtSearch = e.target.value; await loadBooks(); render(); });
    const tAdd = container.querySelector("#lbToggleAdd");
    if (tAdd) tAdd.addEventListener("click", () => { st.showAdd = !st.showAdd; render(); });

    const umBtn = container.querySelector("#lbLoadUmoreBtn");
    if (umBtn) umBtn.addEventListener("click", async () => {
      const res = await host.api("/api/p/libri/books/from-umore");
      st.umoreBooks = res.books || [];
      st.umoreLoaded = true;
      render();
    });
    const clUm = container.querySelector("#lbCloseUmore");
    if (clUm) clUm.addEventListener("click", () => { st.umoreLoaded = false; render(); });
    container.querySelectorAll("[data-imp-umore]").forEach((b) => b.addEventListener("click", async () => {
      const u = st.umoreBooks[Number(b.dataset.impUmore)];
      if (!u) return;
      await host.api("/api/p/libri/books", {
        method: "POST",
        body: JSON.stringify({ title: u.title, author: u.author, synopsis_it: u.synopsis_it, genres: ["psicologia", "saggistica"], status: "to_read" }),
      });
      host.toast(`Aggiunto: ${u.title}`);
      await loadBooks();
      render();
    }));

    const extGo = container.querySelector("#lbExtGo");
    if (extGo) extGo.addEventListener("click", async () => {
      const q = (container.querySelector("#lbExtQ").value || "").trim();
      if (!q) return;
      const res = await host.api(`/api/p/libri/search-external?q=${encodeURIComponent(q)}`);
      st.extResults = res.results || [];
      st.extNote = res.note || "";
      render();
    });
    container.querySelectorAll("[data-imp-ol]").forEach((b) => b.addEventListener("click", async () => {
      const r = st.extResults[Number(b.dataset.impOl)];
      if (!r) return;
      await host.api("/api/p/libri/books", { method: "POST", body: JSON.stringify(r) });
      host.toast(`Importato: ${r.title}`);
      st.extResults = [];
      st.showAdd = false;
      await loadBooks();
      render();
    }));

    const saveM = container.querySelector("#lbSaveManual");
    if (saveM) saveM.addEventListener("click", async () => {
      const title = (container.querySelector("#lbAddTitle").value || "").trim();
      if (!title) { host.toast("Titolo obbligatorio"); return; }
      await host.api("/api/p/libri/books", {
        method: "POST",
        body: JSON.stringify({
          title,
          author: container.querySelector("#lbAddAuthor").value,
          year: Number(container.querySelector("#lbAddYear").value || 0),
          pages: Number(container.querySelector("#lbAddPages").value || 0),
          genres: container.querySelector("#lbAddGenres").value,
          format: container.querySelector("#lbAddFormat").value,
        }),
      });
      st.showAdd = false;
      host.toast("Libro salvato");
      await loadBooks();
      render();
    });

    container.querySelectorAll("[data-ch-st]").forEach((sel) => sel.addEventListener("change", async () => {
      await host.api(`/api/p/libri/books/${Number(sel.dataset.chSt)}`, { method: "PATCH", body: JSON.stringify({ status: sel.value }) });
      host.toast("Stato aggiornato");
      await loadBooks();
      render();
    }));
    container.querySelectorAll("[data-rate-id]").forEach((b) => b.addEventListener("click", async () => {
      const v = Number(b.dataset.rateVal);
      await host.api(`/api/p/libri/books/${Number(b.dataset.rateId)}/rate`, { method: "POST", body: JSON.stringify({ rating: v === 0 ? null : v }) });
      host.toast(v === 0 ? "Voto rimosso" : `Voto: ${v}★`);
      await loadBooks();
      render();
    }));
    container.querySelectorAll("[data-pg-save]").forEach((b) => b.addEventListener("click", async () => {
      const bid = Number(b.dataset.pgSave);
      const inp = container.querySelector(`[data-pg-inp="${bid}"]`);
      const res = await host.api(`/api/p/libri/books/${bid}/progress`, { method: "POST", body: JSON.stringify({ current_page: Number(inp.value || 0) }) });
      host.toast(res.completed ? "Libro completato!" : `Progresso: ${res.book.progress_pct}%`);
      await loadBooks();
      render();
    }));
    container.querySelectorAll("[data-pg-plus]").forEach((b) => b.addEventListener("click", async () => {
      const bid = Number(b.dataset.pgPlus);
      const res = await host.api(`/api/p/libri/books/${bid}/progress`, { method: "POST", body: JSON.stringify({ delta: 20 }) });
      host.toast(res.completed ? "Libro completato!" : `Progresso: ${res.book.progress_pct}%`);
      await loadBooks();
      render();
    }));
    container.querySelectorAll("[data-open-quotes]").forEach((b) => b.addEventListener("click", async () => {
      const bid = Number(b.dataset.openQuotes);
      if (st.openQuotesBookId === bid) { st.openQuotesBookId = null; render(); return; }
      await loadBookQuotes(bid);
      render();
    }));
    container.querySelectorAll("[data-add-quote]").forEach((b) => b.addEventListener("click", async () => {
      const bid = Number(b.dataset.addQuote);
      const txt = (container.querySelector("#lbNewQuoteTxt").value || "").trim();
      if (!txt) return;
      const pg = container.querySelector("#lbNewQuotePg").value || null;
      await host.api(`/api/p/libri/books/${bid}/quotes`, { method: "POST", body: JSON.stringify({ quote_text: txt, page_num: pg }) });
      host.toast("Citazione salvata");
      await loadBookQuotes(bid);
      render();
    }));
    container.querySelectorAll("[data-del-quote]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/libri/quotes/${Number(b.dataset.delQuote)}`, { method: "DELETE" });
      await loadBookQuotes(st.openQuotesBookId);
      render();
    }));
    container.querySelectorAll("[data-edit-book]").forEach((b) => b.addEventListener("click", () => {
      const bid = Number(b.dataset.editBook);
      st.editBookId = st.editBookId === bid ? null : bid;
      render();
    }));
    const ebC = container.querySelector("#ebCancel");
    if (ebC) ebC.addEventListener("click", () => { st.editBookId = null; render(); });
    container.querySelectorAll("[data-save-edit-book]").forEach((b) => b.addEventListener("click", async () => {
      const bid = Number(b.dataset.saveEditBook);
      await host.api(`/api/p/libri/books/${bid}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: container.querySelector("#ebTitle").value,
          author: container.querySelector("#ebAuthor").value,
          year: Number(container.querySelector("#ebYear").value || 0),
          pages: Number(container.querySelector("#ebPages").value || 0),
          genres: container.querySelector("#ebGenres").value,
          format: container.querySelector("#ebFormat").value,
          language: container.querySelector("#ebLang").value,
          isbn: container.querySelector("#ebIsbn").value,
          synopsis_it: container.querySelector("#ebSyn").value,
        }),
      });
      st.editBookId = null;
      host.toast("Libro aggiornato");
      await loadBooks();
      render();
    }));
    container.querySelectorAll("[data-del-book]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Eliminare definitivamente questo libro?")) return;
      await host.api(`/api/p/libri/books/${Number(b.dataset.delBook)}`, { method: "DELETE" });
      host.toast("Libro eliminato");
      await loadBooks();
      render();
    }));

    // Dati
    const svG = container.querySelector("#lbSaveGoal");
    if (svG) svG.addEventListener("click", async () => {
      const tb = Number(container.querySelector("#lbGoalInp").value || 12);
      await host.api("/api/p/libri/goals", { method: "POST", body: JSON.stringify({ target_books: tb }) });
      host.toast("Obiettivo annuale aggiornato");
      await loadAnalytics();
      render();
    });

    // Citazioni globali
    const qSr = container.querySelector("#lbQSearch");
    if (qSr) qSr.addEventListener("input", async (e) => { st.quotesSearch = e.target.value; await loadAllQuotes(); render(); });
    container.querySelectorAll("[data-del-quote-global]").forEach((b) => b.addEventListener("click", async () => {
      await host.api(`/api/p/libri/quotes/${Number(b.dataset.delQuoteGlobal)}`, { method: "DELETE" });
      await loadAllQuotes();
      render();
    }));
  }

  function setTab(tabId, fromRouter = false) {
    st.tab = validIds.has(tabId) ? tabId : "scopri";
    if (!fromRouter) host.syncTabUrl(st.tab, false);
    host.setNav(TABS, st.tab, (next) => setTab(next, false));
    (async () => {
      if (st.tab === "libreria") await loadBooks();
      if (st.tab === "dati") await loadAnalytics();
      if (st.tab === "citazioni") await loadAllQuotes();
      render();
      window.scrollTo(0, 0);
    })();
  }

  host.setHeaderAction(`<a class="btn sm ghost" style="text-decoration:none;" href="/api/p/libri/export.csv" target="_blank">⬇ CSV</a>`);
  host.registerTabHandler(async (tabId) => setTab(tabId, true));
  host.syncTabUrl(st.tab, true);
  host.setNav(TABS, st.tab, (next) => setTab(next, false));
  await loadBooks();
  if (st.tab === "dati") await loadAnalytics();
  if (st.tab === "citazioni") await loadAllQuotes();
  render();
}
