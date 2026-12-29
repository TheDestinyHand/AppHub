/* MorningAI — Helper browser condiviso Vision 2-passaggi (zero dipendenze).
 * - Compressione JPEG su <canvas>
 * - dHash 64-bit hex (griglia 9x8 in scala di grigi)
 * - Palette 3 colori RGB dominanti (griglia 8x8)
 * - Match capi/prodotti già noti (online o via cache locale)
 * - Coda offline IndexedDB con bozza opzionale Phone4B + correzioni locali
 */

const MorningVisionClient = (() => {
  const FP_CACHE_KEY = "mai_visual_fingerprints_cache";
  const CORR_CACHE_KEY = "mai_vision_corrections_cache";

  function _hammingHex(h1, h2) {
    const a = String(h1 || "").toLowerCase();
    const b = String(h2 || "").toLowerCase();
    if (!a || !b || a.length !== b.length) return 64;
    let dist = 0;
    for (let i = 0; i < a.length; i++) {
      const x = (parseInt(a[i], 16) ^ parseInt(b[i], 16)) & 0xf;
      dist += ((x >> 0) & 1) + ((x >> 1) & 1) + ((x >> 2) & 1) + ((x >> 3) & 1);
    }
    return dist;
  }

  function _paletteSim(p1, p2) {
    if (!Array.isArray(p1) || !Array.isArray(p2) || !p1.length || !p2.length) return 0;
    const maxD = Math.sqrt(255 * 255 * 3);
    const sims = [];
    for (const c1 of p1.slice(0, 3)) {
      let best = 0;
      for (const c2 of p2.slice(0, 3)) {
        const d = Math.sqrt(
          Math.pow((c1[0] || 0) - (c2[0] || 0), 2) +
          Math.pow((c1[1] || 0) - (c2[1] || 0), 2) +
          Math.pow((c1[2] || 0) - (c2[2] || 0), 2)
        );
        best = Math.max(best, Math.max(0, 1 - d / maxD));
      }
      sims.push(best);
    }
    return sims.length ? sims.reduce((a, b) => a + b, 0) / sims.length : 0;
  }

  function _loadImage(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = (e) => reject(e);
        img.src = reader.result;
      };
      reader.onerror = (e) => reject(e);
      reader.readAsDataURL(file);
    });
  }

  async function compressAndFingerprint(file, maxDim = 960, quality = 0.8) {
    const img = await _loadImage(file);
    let w = img.naturalWidth || img.width;
    let h = img.naturalHeight || img.height;
    if (w > maxDim || h > maxDim) {
      if (w >= h) {
        h = Math.round((h * maxDim) / w);
        w = maxDim;
      } else {
        w = Math.round((w * maxDim) / h);
        h = maxDim;
      }
    }

    // 1. JPEG compresso
    const c = document.createElement("canvas");
    c.width = Math.max(1, w);
    c.height = Math.max(1, h);
    const ctx = c.getContext("2d");
    ctx.drawImage(img, 0, 0, c.width, c.height);
    const dataUrl = c.toDataURL("image/jpeg", quality);

    // 2. dHash 64-bit (griglia 9x8 in scala di grigi)
    const dh = document.createElement("canvas");
    dh.width = 9;
    dh.height = 8;
    const dctx = dh.getContext("2d");
    dctx.drawImage(img, 0, 0, 9, 8);
    const dpix = dctx.getImageData(0, 0, 9, 8).data;
    const gray = [];
    for (let i = 0; i < dpix.length; i += 4) {
      gray.push(0.299 * dpix[i] + 0.587 * dpix[i + 1] + 0.114 * dpix[i + 2]);
    }
    let bits = "";
    for (let y = 0; y < 8; y++) {
      for (let x = 0; x < 8; x++) {
        bits += gray[y * 9 + x] > gray[y * 9 + x + 1] ? "1" : "0";
      }
    }
    let dhashHex = "";
    for (let i = 0; i < 64; i += 4) {
      dhashHex += parseInt(bits.slice(i, i + 4), 2).toString(16);
    }

    // 3. Palette top 3 colori RGB (griglia 8x8 -> bucket 32)
    const pc = document.createElement("canvas");
    pc.width = 8;
    pc.height = 8;
    const pctx = pc.getContext("2d");
    pctx.drawImage(img, 0, 0, 8, 8);
    const ppix = pctx.getImageData(0, 0, 8, 8).data;
    const buckets = new Map();
    for (let i = 0; i < ppix.length; i += 4) {
      const r = ppix[i], g = ppix[i + 1], b = ppix[i + 2];
      const key = `${r >> 5}_${g >> 5}_${b >> 5}`;
      const cur = buckets.get(key) || { r: 0, g: 0, b: 0, n: 0 };
      cur.r += r; cur.g += g; cur.b += b; cur.n += 1;
      buckets.set(key, cur);
    }
    const palette = Array.from(buckets.values())
      .sort((a, b) => b.n - a.n)
      .slice(0, 3)
      .map((b) => [Math.round(b.r / b.n), Math.round(b.g / b.n), Math.round(b.b / b.n)]);

    return { dataUrl, dhash_hex: dhashHex, palette, width: c.width, height: c.height };
  }

  function _localMatch(domain, dhashHex, palette) {
    try {
      const dom = String(domain || "").startsWith("armadio") ? "armadio" : "dispensa";
      const fps = JSON.parse(localStorage.getItem(FP_CACHE_KEY) || "[]");
      const out = [];
      for (const fp of fps) {
        if (fp.domain !== dom) continue;
        const dist = _hammingHex(dhashHex, fp.dhash_hex);
        const dhSim = Math.max(0, 1 - dist / 64);
        const pSim = _paletteSim(palette, fp.palette || []);
        const score = Number((0.65 * dhSim + 0.35 * pSim).toFixed(4));
        if (score >= 0.72 || dist <= 10) {
          out.push({ ...fp, hamming_distance: dist, palette_similarity: pSim, similarity_score: score, possible_known: true });
        }
      }
      out.sort((a, b) => b.similarity_score - a.similarity_score);
      return out.slice(0, 3);
    } catch (_) {
      return [];
    }
  }

  async function matchKnown(domain, dhashHex, palette) {
    try {
      const res = await fetch("/api/v1/vision/match-known", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
        body: JSON.stringify({ domain, dhash_hex: dhashHex, palette }),
      });
      if (res.ok) {
        const data = await res.json();
        return Array.isArray(data.matches) ? data.matches : [];
      }
    } catch (_) {
      // Offline fallback
    }
    return _localMatch(domain, dhashHex, palette);
  }

  function _applyLocalCorrections(domain, draftObj) {
    if (!draftObj || typeof draftObj !== "object") return draftObj;
    try {
      const corrs = JSON.parse(localStorage.getItem(CORR_CACHE_KEY) || "[]").filter((c) => c.domain === domain);
      if (!corrs.length) return draftObj;
      const out = JSON.parse(JSON.stringify(draftObj));
      for (const c of corrs) {
        if (Array.isArray(out.items)) {
          out.items = out.items.map((it) => {
            if (it && typeof it === "object" && typeof it.name === "string" && it.name.toLowerCase() === String(c.raw_text).toLowerCase()) {
              return { ...it, name: c.corrected_text };
            }
            return it;
          });
        }
      }
      return out;
    } catch (_) {
      return draftObj;
    }
  }

  async function refreshClientCache() {
    try {
      const res = await fetch("/api/v1/vision/client-cache");
      if (!res.ok) return false;
      const data = await res.json();
      if (Array.isArray(data.fingerprints)) {
        localStorage.setItem(FP_CACHE_KEY, JSON.stringify(data.fingerprints));
      }
      if (Array.isArray(data.corrections)) {
        localStorage.setItem(CORR_CACHE_KEY, JSON.stringify(data.corrections));
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  async function submitSmartScan({ domain, file, storeHint = "", keepImage = false, context = "" }) {
    const fp = await compressAndFingerprint(file);
    const matches = await matchKnown(domain, fp.dhash_hex, fp.palette);
    const clientEventId =
      typeof window !== "undefined" && window.MorningOffline
        ? window.MorningOffline.makeEventId("vis")
        : `vis_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`;

    // 1. Verifica se PC è raggiungibile
    let pcOnline = false;
    try {
      const hr = await fetch("/api/v1/health", { method: "GET" });
      pcOnline = hr.ok;
    } catch (_) {
      pcOnline = false;
    }

    if (pcOnline) {
      const res = await fetch("/api/v1/vision/draft", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-MorningAI-CSRF": "1" },
        body: JSON.stringify({
          client_event_id: clientEventId,
          domain,
          store_name: storeHint,
          keep_image: Boolean(keepImage),
          image_b64: fp.dataUrl,
          dhash_hex: fp.dhash_hex,
          palette: fp.palette,
          phone_draft: {},
          model_mobile: "",
        }),
      });
      if (res.ok) {
        const data = await res.json();
        return { ok: true, mode: "pc_queued", badge: "In coda rifinitura PC", matches, item: data.item, fingerprint: fp };
      }
    }

    // 2. Fallback offline: bozza veloce su telefono (se abilitata) + coda IndexedDB
    let draft = {};
    let modelMobile = "";
    if (typeof window !== "undefined" && window.Phone4B && typeof window.Phone4B.analyzeImageDraft === "function") {
      const mRes = await window.Phone4B.analyzeImageDraft(fp.dataUrl, domain, context);
      if (mRes && mRes.ok && mRes.draft) {
        modelMobile = "phone_vision";
        try {
          const m = mRes.draft.match(/\{[\s\S]*\}/);
          draft = m ? JSON.parse(m[0]) : { raw_text: mRes.draft };
        } catch (_) {
          draft = { raw_text: mRes.draft };
        }
        draft = _applyLocalCorrections(domain, draft);
      }
    }

    if (typeof window !== "undefined" && window.MorningOffline && typeof window.MorningOffline.enqueueVision === "function") {
      const qRes = await window.MorningOffline.enqueueVision({
        client_event_id: clientEventId,
        domain,
        store_name: storeHint,
        keep_image: Boolean(keepImage),
        image_b64: fp.dataUrl,
        dhash_hex: fp.dhash_hex,
        palette: fp.palette,
        phone_draft: draft,
        model_mobile: modelMobile,
      });
      if (!qRes.ok) {
        return { ok: false, mode: "queue_full", reason: qRes.reason, matches, fingerprint: fp };
      }
    }

    return {
      ok: true,
      mode: "offline_queued",
      badge: "Bozza telefono — in attesa rifinitura PC",
      matches,
      draft,
      fingerprint: fp,
    };
  }

  async function extractVideoKeyframes(file, opts = {}) {
    const stepSec = Number(opts.stepSec || 1.5);
    const maxFrames = Number(opts.maxFrames || 12);
    const maxDim = Number(opts.maxDim || 768);
    const onProgress = typeof opts.onProgress === "function" ? opts.onProgress : null;

    const url = URL.createObjectURL(file);
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.src = url;
    try {
      await new Promise((resolve, reject) => {
        video.onloadedmetadata = resolve;
        video.onerror = () => reject(new Error("Video non leggibile dal browser."));
      });
      const dur = Math.max(0.5, video.duration || 0);
      const frames = [];
      let lastHash = "";
      let t = 0.2;
      while (t < dur && frames.length < maxFrames) {
        video.currentTime = t;
        await new Promise((resolve) => { video.onseeked = resolve; });
        const scale = Math.min(1, maxDim / Math.max(video.videoWidth || 1, video.videoHeight || 1));
        const c = document.createElement("canvas");
        c.width = Math.max(1, Math.round((video.videoWidth || 320) * scale));
        c.height = Math.max(1, Math.round((video.videoHeight || 240) * scale));
        const ctx = c.getContext("2d");
        ctx.drawImage(video, 0, 0, c.width, c.height);

        // Calcola dHash 9x8 e luminanza media per scartare frame scuri/duplicati
        const dh = document.createElement("canvas");
        dh.width = 9; dh.height = 8;
        const dctx = dh.getContext("2d");
        dctx.drawImage(video, 0, 0, 9, 8);
        const px = dctx.getImageData(0, 0, 9, 8).data;
        const gray = [];
        let sumL = 0;
        for (let i = 0; i < px.length; i += 4) {
          const g = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2];
          gray.push(g); sumL += g;
        }
        const avgL = sumL / Math.max(1, gray.length);
        if (avgL >= 18) {
          let bits = "";
          for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) bits += gray[y * 9 + x] > gray[y * 9 + x + 1] ? "1" : "0";
          let hex = "";
          for (let i = 0; i < 64; i += 4) hex += parseInt(bits.slice(i, i + 4), 2).toString(16);
          if (!lastHash || _hammingHex(lastHash, hex) > 6) {
            frames.push({ dataUrl: c.toDataURL("image/jpeg", 0.78), dhash_hex: hex, timeSec: Number(t.toFixed(1)) });
            lastHash = hex;
          }
        }
        if (onProgress) onProgress(Math.min(100, Math.round((t / dur) * 100)), frames.length);
        t += stepSec;
      }
      return frames;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  return { compressAndFingerprint, matchKnown, refreshClientCache, submitSmartScan, extractVideoKeyframes };
})();

if (typeof window !== "undefined") {
  window.MorningVisionClient = MorningVisionClient;
}
