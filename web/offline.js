/* MorningAI — Cache offline e coda persistente IndexedDB con client_event_id univoco */

const MorningOffline = (() => {
  const DB_NAME = "morningai_offline_v1";
  const DB_VER = 2;
  const MAX_VISION_ITEMS = 15;
  const MAX_VISION_BYTES = 20 * 1024 * 1024;
  let _db = null;

  function openDb() {
    if (_db) return Promise.resolve(_db);
    return new Promise((resolve, reject) => {
      if (!("indexedDB" in window)) {
        resolve(null);
        return;
      }
      const req = indexedDB.open(DB_NAME, DB_VER);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains("queue")) {
          db.createObjectStore("queue", { keyPath: "client_event_id" });
        }
        if (!db.objectStoreNames.contains("kv")) {
          db.createObjectStore("kv", { keyPath: "key" });
        }
        if (!db.objectStoreNames.contains("offline_vision_queue")) {
          db.createObjectStore("offline_vision_queue", { keyPath: "client_event_id" });
        }
      };
      req.onsuccess = () => {
        _db = req.result;
        resolve(_db);
      };
      req.onerror = () => reject(req.error);
    });
  }

  function makeEventId(prefix = "ev") {
    if (window.crypto && crypto.randomUUID) return `${prefix}_${crypto.randomUUID()}`;
    return `${prefix}_${Date.now()}_${Math.random().toString(16).slice(2, 10)}`;
  }

  async function saveCache(key, value) {
    try {
      localStorage.setItem(`mai_cache_${key}`, JSON.stringify(value));
    } catch (_) {}
    const db = await openDb();
    if (!db) return;
    return new Promise((resolve) => {
      const tx = db.transaction("kv", "readwrite");
      tx.objectStore("kv").put({ key, value, saved_at: new Date().toISOString() });
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  }

  async function loadCache(key) {
    const db = await openDb();
    if (db) {
      const fromDb = await new Promise((resolve) => {
        const tx = db.transaction("kv", "readonly");
        const req = tx.objectStore("kv").get(key);
        req.onsuccess = () => resolve(req.result ? req.result.value : null);
        req.onerror = () => resolve(null);
      });
      if (fromDb !== null) return fromDb;
    }
    try {
      const raw = localStorage.getItem(`mai_cache_${key}`);
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  }

  async function enqueue(kind, payload) {
    const ev = {
      client_event_id: makeEventId(kind),
      kind,
      payload,
      created_at: new Date().toISOString(),
    };
    const db = await openDb();
    if (!db) {
      const arr = JSON.parse(localStorage.getItem("mai_queue") || "[]");
      arr.push(ev);
      localStorage.setItem("mai_queue", JSON.stringify(arr));
      return ev;
    }
    return new Promise((resolve) => {
      const tx = db.transaction("queue", "readwrite");
      tx.objectStore("queue").put(ev);
      tx.oncomplete = () => resolve(ev);
      tx.onerror = () => resolve(ev);
    });
  }

  async function listQueue() {
    const db = await openDb();
    if (!db) {
      try { return JSON.parse(localStorage.getItem("mai_queue") || "[]"); } catch (_) { return []; }
    }
    return new Promise((resolve) => {
      const tx = db.transaction("queue", "readonly");
      const req = tx.objectStore("queue").getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => resolve([]);
    });
  }

  async function clearQueue(ids) {
    const db = await openDb();
    if (!db) {
      const arr = JSON.parse(localStorage.getItem("mai_queue") || "[]").filter(e => !ids.includes(e.client_event_id));
      localStorage.setItem("mai_queue", JSON.stringify(arr));
      return;
    }
    return new Promise((resolve) => {
      const tx = db.transaction("queue", "readwrite");
      const store = tx.objectStore("queue");
      ids.forEach((id) => store.delete(id));
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  }

  async function listVisionQueue() {
    const db = await openDb();
    if (!db || !db.objectStoreNames.contains("offline_vision_queue")) return [];
    return new Promise((resolve) => {
      const tx = db.transaction("offline_vision_queue", "readonly");
      const req = tx.objectStore("offline_vision_queue").getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => resolve([]);
    });
  }

  async function enqueueVision(item) {
    const db = await openDb();
    if (!db || !db.objectStoreNames.contains("offline_vision_queue")) {
      return { ok: false, reason: "IndexedDB non disponibile" };
    }
    const existing = await listVisionQueue();
    const curBytes = existing.reduce((s, it) => s + String(it.image_b64 || "").length, 0);
    const addBytes = String((item && item.image_b64) || "").length;
    if (existing.length >= MAX_VISION_ITEMS || curBytes + addBytes > MAX_VISION_BYTES) {
      return { ok: false, reason: `Coda foto offline piena (max ${MAX_VISION_ITEMS} foto / 20 MB). Sincronizza prima con il PC.` };
    }
    const rec = {
      ...item,
      client_event_id: (item && item.client_event_id) || makeEventId("vis"),
      created_at: new Date().toISOString(),
    };
    return new Promise((resolve) => {
      const tx = db.transaction("offline_vision_queue", "readwrite");
      tx.objectStore("offline_vision_queue").put(rec);
      tx.oncomplete = () => resolve({ ok: true, item: rec });
      tx.onerror = () => resolve({ ok: false, reason: "Errore scrittura coda foto" });
    });
  }

  async function clearVisionQueue(ids) {
    const db = await openDb();
    if (!db || !db.objectStoreNames.contains("offline_vision_queue")) return;
    return new Promise((resolve) => {
      const tx = db.transaction("offline_vision_queue", "readwrite");
      const store = tx.objectStore("offline_vision_queue");
      (ids || []).forEach((id) => store.delete(id));
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  }

  async function flushVisionQueue(apiFn) {
    const items = await listVisionQueue();
    if (!items.length) return { flushed: 0 };
    const sent = [];
    for (const it of items) {
      try {
        const res = await apiFn("/api/v1/vision/draft", {
          method: "POST",
          body: JSON.stringify(it),
        });
        if (res && res.ok) sent.push(it.client_event_id);
      } catch (_) {}
    }
    if (sent.length) await clearVisionQueue(sent);
    return { flushed: sent.length };
  }

  async function flushQueue(apiFn) {
    const items = await listQueue();
    let flushed = 0, skipped = 0;
    if (items.length) {
      const res = await apiFn("/api/v1/sync", {
        method: "POST",
        body: JSON.stringify({ events: items }),
      });
      if (res && res.ok) {
        await clearQueue(items.map((i) => i.client_event_id));
        flushed = res.applied || 0;
        skipped = res.skipped_duplicates || 0;
      }
    }
    const vis = await flushVisionQueue(apiFn);
    return { flushed, skipped, vision_flushed: vis.flushed || 0 };
  }

  return { saveCache, loadCache, enqueue, listQueue, flushQueue, enqueueVision, listVisionQueue, clearVisionQueue, flushVisionQueue, makeEventId };
})();
