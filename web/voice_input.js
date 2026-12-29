// MorningAI — Dettatura vocale universale su tutti i campi di testo (POST /api/v1/audio/transcribe)
(function () {
  if (window.__maiVoiceInit) return;
  window.__maiVoiceInit = true;

  const EXCLUDED_TYPES = new Set([
    "password", "number", "date", "time", "datetime-local", "month", "week",
    "color", "range", "file", "checkbox", "radio", "hidden", "email", "url",
    "submit", "button", "reset", "image"
  ]);

  const MIC_SVG = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="11" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 17v5M9 22h6"/></svg>`;
  const STOP_SVG = `<svg viewBox="0 0 16 16" width="10" height="10" fill="currentColor" aria-hidden="true"><rect x="2" y="2" width="12" height="12" rx="1"/></svg>`;

  let activeSession = null; // { btn, el, recorder, stream, timerId, stopNow }
  let toastEl = null;
  let toastTimer = null;

  function showToast(msg) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "mai-voice-toast";
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 4000);
  }

  function isEligible(el) {
    if (!el || el.nodeType !== 1) return false;
    if (el.dataset.voiceAttached === "1") return false;
    if (el.getAttribute("data-no-voice") === "true") return false;
    if (el.disabled || el.readOnly) return false;
    if (el.closest(".mai-voice-wrap")) return false;
    const tag = el.tagName;
    if (tag === "TEXTAREA") return true;
    if (tag === "INPUT") {
      const t = (el.getAttribute("type") || "text").trim().toLowerCase();
      if (EXCLUDED_TYPES.has(t)) return false;
      return t === "text" || t === "search" || t === "";
    }
    return false;
  }

  function pickMimeType() {
    if (typeof MediaRecorder === "undefined") return "";
    const prefs = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
    for (const m of prefs) {
      try {
        if (MediaRecorder.isTypeSupported(m)) return m;
      } catch (_) {}
    }
    return "";
  }

  function voiceModeFor(el) {
    if (el.tagName === "TEXTAREA") return "text";
    const t = (el.getAttribute("type") || "text").toLowerCase();
    return t === "search" ? "search" : "short";
  }

  function insertText(el, text) {
    const clean = String(text || "").trim();
    if (!clean) return;
    const isSearch = el.tagName === "INPUT" && (el.getAttribute("type") || "").toLowerCase() === "search";
    const cur = el.value || "";
    if (!cur.trim() || isSearch) {
      el.value = clean;
    } else if (el.tagName === "TEXTAREA") {
      el.value = cur.replace(/\s+$/, "") + "\n" + clean;
    } else {
      el.value = cur.replace(/\s+$/, "") + " " + clean;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    try { el.focus(); } catch (_) {}
  }

  function formatSec(sec) {
    const m = Math.floor(sec / 60);
    const s = String(sec % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  function setBtnState(btn, state, timerText = "") {
    btn.classList.remove("is-recording", "is-busy");
    if (state === "recording") {
      btn.classList.add("is-recording");
      btn.title = "Ferma dettatura";
      btn.setAttribute("aria-label", "Ferma dettatura");
      btn.innerHTML = `${STOP_SVG}<span class="mai-voice-timer">${timerText || "0:00"}</span>`;
    } else if (state === "busy") {
      btn.classList.add("is-busy");
      btn.title = "Trascrizione in corso…";
      btn.setAttribute("aria-label", "Trascrizione in corso");
      btn.innerHTML = `<span class="mai-voice-dots">…</span>`;
    } else {
      btn.title = "Dettatura vocale locale";
      btn.setAttribute("aria-label", "Dettatura vocale locale");
      btn.innerHTML = MIC_SVG;
    }
  }

  async function toggleDictation(el, btn) {
    // Se questo stesso bottone sta registrando, ferma e trascrivi
    if (activeSession && activeSession.btn === btn) {
      activeSession.stopNow();
      return;
    }
    // Guardia singola: ferma eventuale altra registrazione attiva
    if (activeSession) {
      activeSession.stopNow();
    }

    if (!navigator.onLine) {
      showToast("Offline: la dettatura locale richiede il PC — puoi usare il microfono della tastiera");
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      showToast("Microfono non disponibile: verifica HTTPS o permessi del browser.");
      return;
    }

    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      const name = (err && err.name) || "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        showToast("Permesso microfono negato. Abilitalo dalle impostazioni del browser.");
      } else {
        showToast("Microfono bloccato o non trovato (richiede HTTPS o localhost).");
      }
      return;
    }

    const mime = pickMimeType();
    let recorder;
    try {
      recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
    } catch (_) {
      recorder = new MediaRecorder(stream);
    }

    const chunks = [];
    let seconds = 0;
    const mode = voiceModeFor(el);

    recorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) chunks.push(ev.data);
    };

    const session = {
      btn,
      el,
      recorder,
      stream,
      timerId: null,
      stopNow() {
        clearInterval(session.timerId);
        if (recorder.state !== "inactive") {
          try { recorder.stop(); } catch (_) {}
        }
      },
    };
    activeSession = session;
    setBtnState(btn, "recording", "0:00");
    session.timerId = setInterval(() => {
      seconds += 1;
      const tSpan = btn.querySelector(".mai-voice-timer");
      if (tSpan) tSpan.textContent = formatSec(seconds);
    }, 1000);

    recorder.onstop = async () => {
      clearInterval(session.timerId);
      try { stream.getTracks().forEach((tr) => tr.stop()); } catch (_) {}
      if (activeSession === session) activeSession = null;

      const realMime = recorder.mimeType || mime || "audio/webm";
      const blob = new Blob(chunks, { type: realMime });
      if (!blob || blob.size === 0) {
        setBtnState(btn, "idle");
        showToast("Audio vuoto: riprova parlando vicino al microfono.");
        return;
      }

      setBtnState(btn, "busy");
      try {
        const res = await fetch("/api/v1/audio/transcribe", {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": realMime,
            "X-Audio-Mime": realMime,
            "X-Voice-Mode": mode,
            "X-MorningAI-CSRF": "1",
          },
          body: blob,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          showToast(data.error || `Errore trascrizione (HTTP ${res.status})`);
        } else if (data.text) {
          insertText(el, data.text);
        } else {
          showToast(data.error || "Nessuna parola rilevata.");
        }
      } catch (_) {
        showToast("Offline: la dettatura locale richiede il PC — puoi usare il microfono della tastiera");
      } finally {
        setBtnState(btn, "idle");
      }
    };

    recorder.start();
  }

  function attachField(el) {
    if (!isEligible(el)) return;
    el.dataset.voiceAttached = "1";

    const parent = el.parentNode;
    if (!parent) return;

    const wrap = document.createElement("span");
    wrap.className = "mai-voice-wrap" + (el.tagName === "TEXTAREA" ? " is-textarea" : "");

    // Preserva il comportamento layout inline (flex, width, min/max-width, margin) sul wrapper
    const s = el.style;
    if (s.flex) { wrap.style.flex = s.flex; s.flex = ""; }
    if (s.flexGrow) { wrap.style.flexGrow = s.flexGrow; s.flexGrow = ""; }
    if (s.width) { wrap.style.width = s.width; s.width = "100%"; }
    if (s.minWidth) { wrap.style.minWidth = s.minWidth; s.minWidth = ""; }
    if (s.maxWidth) { wrap.style.maxWidth = s.maxWidth; s.maxWidth = ""; }
    if (s.marginTop) { wrap.style.marginTop = s.marginTop; s.marginTop = ""; }
    if (s.marginBottom) { wrap.style.marginBottom = s.marginBottom; s.marginBottom = ""; }

    parent.insertBefore(wrap, el);
    wrap.appendChild(el);
    el.classList.add("mai-voice-field");

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "mai-voice-btn";
    setBtnState(btn, "idle");
    btn.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      toggleDictation(el, btn);
    });
    wrap.appendChild(btn);
  }

  function scan(root) {
    const scope = root && root.querySelectorAll ? root : document;
    const nodes = scope.querySelectorAll("input, textarea");
    for (let i = 0; i < nodes.length; i++) {
      attachField(nodes[i]);
    }
  }

  let debounceId = null;
  function scheduleScan() {
    clearTimeout(debounceId);
    debounceId = setTimeout(() => scan(document), 80);
  }

  function boot() {
    scan(document);
    const obs = new MutationObserver((mutations) => {
      for (const m of mutations) {
        if (m.addedNodes && m.addedNodes.length) {
          scheduleScan();
          break;
        }
      }
    });
    obs.observe(document.body, { childList: true, subtree: true });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
