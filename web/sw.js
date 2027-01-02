const CACHE_NAME = "morningai-shell-v184";
const NAV_TIMEOUT_MS = 800;

const SHELL_FILES = [
  "/",
  "/index.html",
  "/platform.js",
  "/mascot.js",
  "/assets/mascots/focus_cat/main.png?v=2.2.0-beta.10",
  "/assets/mascots/focus_cat/tail.png?v=2.2.0-beta.10",
  "/assets/mascots/focus_cat/sleep.png?v=2.2.0-beta.10",
  "/assets/bg_dawn.jpg",
  "/assets/bg_day.jpg",
  "/assets/bg_sunset.jpg",
  "/assets/bg_night.jpg",
  "/theme.css",
  "/appearance.js",
  "/catalog_ui.js",
  "/i18n.js",
  "/onboarding.js",
  "/app.css",
  "/app.js",
  "/voice_input.js",
  "/offline.js",
  "/phone4b.js",
  "/vision_client.js",
  "/manifest.json",
  "/changelog.json",
  "/icon.svg",
  "/plugins/morning_ai/view.js",
  "/plugins/palestra/view.js",
  "/plugins/palestra/diagrams.js",
  "/plugins/github_portfolio/view.js",
  "/plugins/cucina_dispensa/view.js",
  "/plugins/umore_mente/view.js",
  "/plugins/benchmark_ai/view.js",
  "/plugins/spese_budget/view.js",
  "/plugins/calendario_agenda/view.js",
  "/plugins/data_lab/view.js",
  "/plugins/film_serie/view.js",
  "/plugins/libri/view.js",
  "/plugins/orto/view.js",
  "/plugins/backlog_giochi/view.js",
  "/plugins/manutenzione_casa_auto/view.js",
  "/plugins/meteo_outfit/view.js",
  "/plugins/armadio/view.js",
  "/apps/cucina/",
  "/apps/cucina/index.html",
  "/apps/cucina/manifest.json",
  "/apps/cucina/icon.svg",
  "/apps/cucina/app.js",
  "/apps/cucina/step_diagrams.js",
  "/apps/spese/",
  "/apps/spese/index.html",
  "/apps/spese/manifest.json",
  "/apps/spese/icon.svg",
  "/apps/spese/app.js",
  "/apps/umore/",
  "/apps/umore/index.html",
  "/apps/umore/manifest.json",
  "/apps/umore/icon.svg",
  "/apps/umore/app.js",
  "/apps/palestra/",
  "/apps/palestra/index.html",
  "/apps/palestra/manifest.json",
  "/apps/palestra/icon.svg",
  "/apps/palestra/app.js"
];

function fetchWithTimeout(req, ms) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  return fetch(req, { signal: ctrl.signal }).finally(() => clearTimeout(timer));
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) =>
        Promise.allSettled(
          SHELL_FILES.map((u) =>
            cache.add(u).catch((err) => {
              console.warn("[sw] precache fallito:", u, err && err.message ? err.message : err);
            })
          )
        )
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith("morningai-shell-") && k !== CACHE_NAME)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Chiamate API rigorosamente network-only
  if (req.method !== "GET" || url.pathname.startsWith("/api/")) {
    return;
  }

  // Navigazioni HTML: network-first con timeout breve 800ms + fallback shell immediato
  if (req.mode === "navigate") {
    event.respondWith(
      fetchWithTimeout(req, NAV_TIMEOUT_MS)
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(url.pathname, clone)).catch(() => {});
          }
          return res;
        })
        .catch(async () => {
          const exact = await caches.match(url.pathname, { ignoreSearch: true });
          if (exact) return exact;
          const mApp = url.pathname.match(/^\/apps\/([^/]+)\//);
          if (mApp) {
            const appShell =
              (await caches.match(`/apps/${mApp[1]}/index.html`, { ignoreSearch: true })) ||
              (await caches.match(`/apps/${mApp[1]}/`, { ignoreSearch: true }));
            if (appShell) return appShell;
          }
          return (
            (await caches.match("/index.html", { ignoreSearch: true })) ||
            (await caches.match("/", { ignoreSearch: true }))
          );
        })
    );
    return;
  }

  // Asset statici: stale-while-revalidate (risposta istantanea ~0ms da cache + aggiornamento in background)
  event.respondWith(
    caches.match(url.pathname, { ignoreSearch: true }).then((cached) => {
      const netPromise = fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(url.pathname, clone)).catch(() => {});
          }
          return res;
        })
        .catch(() => cached || new Response("Offline asset unavailable", { status: 503, statusText: "Offline" }));
      return cached || netPromise;
    })
  );
});
